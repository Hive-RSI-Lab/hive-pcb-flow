"""emboard.py - a board's copper as an openEMS N-port deck (#455).

`extract` cuts a region of a .kicad_pcb into plain data (JSON-able):
every copper layer of the board's stackup with its z, each layer's copper
per net (tracks, pads as drawn, vias, zone fill), the drilled barrels
(vias and plated pads) and, when asked, 2-pad parts as lumped resistors.
`deck` turns that and a list of ports into a CSXCAD/openEMS deck (lib/
emsolve.Csx) and the probe map its readers need; `waves` and `sparams`
read a finished run; `study` does extract -> deck -> openEMS -> S.

The model:
  - every copper layer is a zero-thickness PEC sheet at its own z (the
    dielectric heights from the board's stackup; bottom layer at z = 0).
    Every sheet plane is a pinned mesh line and the deck refuses to write
    when one is not (emsolve.Csx.sheets_off_mesh: CSXCAD drops such a
    sheet silently, which read a 50 ohm CPWG as 65 ohm on vna-verify);
  - the dielectric is each gap's slab (er from the stackup), lossless: a
    conductivity is a loss tangent at one frequency only, which makes a
    frequency-flat loss (0.3 dB on 50 mm at 100 MHz on vna-verify). Add
    dielectric and conductor loss with lib/emloss (`sim_solve board` does), not
    here, or pass deck(dielectric=) for wideband poles in the deck;
  - barrels are PEC posts between the layers they span: square, and sized to
    act on the grid like the round barrel (`barrel_half`), each face on a mesh
    line (`_barrel_pins`, `_barrels_on_lines`);
  - a port sits on the region's edge (the region is cut at its plane): the
    copper of every layer that crosses the edge near it is carried straight
    out as a feed (`feed_len`, half a wavelength), the coplanar ground on
    the port's layer is stitched to the reference layer along the feed,
    and the feed ends in a 50 ohm lumped port (the source on the excited
    one). Three voltage probes and two current probes on the feed give its
    own Z and gamma exactly (the telegrapher relations emsolve's
    microstrip_line uses), so V and I are moved to the port's plane and
    the waves are referenced to 50 ohm there, whatever the feed's own
    impedance: a line drawn at the wrong width reads as mismatched;
  - the deck has no solder mask and no copper thickness, so an outer line
    reads higher than the board's: a 100 ohm pair (0.2718 mm, 0.20 mm gap)
    is 117 ohm here (#2101). `as_built` solves each port's cross-section both
    ways. S stays in 50 ohm (100 ohm for a pair); to judge the match on the
    real board, renormalise it to as_built's `z_ref` first;
  - a derivative-of-Gaussian pulse (no DC; emsolve.Csx.dgauss) and MUR
    absorbing walls (PML_8 grew without bound on vna-verify's deck); the
    floor is a PEC wall at the bottom layer unless a port, or copper of a
    port's net, is on it: a metal floor would short that copper.

Building blocks for 3D studies (#479 via/launch, #481 antenna): `Stack`,
`extract`, `mesh_axis` and `deck(..., extra=fn)`, where fn(csx, ctx) adds
primitives and mesh lines before the mesh is smoothed.

Closed forms for the known answers: `line_s` (S of a uniform line from its
Z0 and eps_eff), `line_from_s` (Z0 and eps_eff back from a measured 2-port),
`open_end_dl` (Hammerstad-Bekkadal open-end extension), `notch_f`.

Lengths mm, frequencies Hz.
"""
from __future__ import annotations

import bisect
import cmath
import itertools
import math
from dataclasses import dataclass, field
from pathlib import Path

from . import emsolve as em

C0 = em.C0
ZREF = 50.0
_DIRS = {"+x": (1, 0), "-x": (-1, 0), "+y": (0, 1), "-y": (0, -1)}

# How long a run lasts. openEMS tests endCriteria only at its progress report,
# every 4 s of wall clock, so a small deck stops at the first report and its
# record is as long as the machine's load allowed (#585: 1.2 to 3.6 ns on one
# deck, and a record cut at 1.2 ns reads sigma_max 1.007). So the energy never
# ends a run here (a 0 would mean openEMS's default, and Csx rounds a float to
# 12 places, hence the string): the deck sets the steps, and study() doubles
# them until the probes have rung down.
RUN_ALL_STEPS = "1e-300"
RECORD_TRANSITS = 6     # corner-to-corner trips of the domain after the pulse
TAIL_MAX = 1e-3         # the last tenth of a record against its peak voltage
STEPS_MAX = 200000
FEED_FIT_DEG = 5        # Z(f) and eps_eff(f) of a feed, across the band; lowered to stay physical
FEED_KEEP = (3e-3, 6e-3)  # fit_feed's outlier cut never drops a point this close to the fit (Z, eps_eff)
FEED_FIT_PASSES = 6
FEED_SIGNAL = 0.1       # feed_lines: a run carries the line where its fit weight is this much of the feed's peak
FEED_COVER = 0.5        # and it can name the line alone if it does so over this much of the band
# Mesh convergence (study_converged): two runs a mesh step apart must agree this
# well. notch_pct is half the 1 % rf-kit's filters are tuned to; ds is the largest
# |dS| (compare).
CONV_TOL = {"ds": 0.05, "notch_pct": 0.5}
REFINE_STEP = 1.5
REFINE_MAX = 2.25


# ================================================================ stack

@dataclass
class Stack:
    """Copper layers top to bottom, their z (bottom layer at 0) and the
    dielectric slab under each but the last: [(z0, z1, er)]."""
    layers: list[str]
    z: dict[str, float]
    slabs: list[tuple[float, float, float]]

    @classmethod
    def from_stackup(cls, st) -> "Stack":
        layers = list(st.copper_layers)
        hs = [d["height"] for d in st.dielectrics]
        z, acc = {}, 0.0
        for i in range(len(layers) - 1, -1, -1):
            z[layers[i]] = round(acc, 6)
            if i > 0:
                acc += hs[i - 1]
        slabs = [(z[layers[i + 1]], z[layers[i]], float(st.dielectrics[i]["epsilon_r"]))
                 for i in range(len(layers) - 1)]
        return cls(layers, z, slabs)

    @classmethod
    def from_dict(cls, d: dict) -> "Stack":
        return cls(list(d["layers"]), dict(d["z"]), [tuple(s) for s in d["slabs"]])

    def as_dict(self) -> dict:
        return {"layers": self.layers, "z": self.z, "slabs": [list(s) for s in self.slabs]}

    def er_max(self) -> float:
        return max([s[2] for s in self.slabs] or [1.0])

    def gap(self, a: str, b: str) -> float:
        return abs(self.z[a] - self.z[b])

    def er_between(self, a: str, b: str) -> float:
        lo, hi = sorted((self.z[a], self.z[b]))
        ss = [s for s in self.slabs if s[0] >= lo - 1e-9 and s[1] <= hi + 1e-9]
        h = sum(s[1] - s[0] for s in ss)
        return sum((s[1] - s[0]) * s[2] for s in ss) / h if h else 1.0


# ================================================================ extract

def no_holes(poly) -> list:
    """A shapely polygon as hole-free pieces (CSXCAD's Polygon has none):
    cut along x at each hole's centre, recursively."""
    from shapely.geometry import LineString
    from shapely.ops import split
    if not poly.interiors:
        return [poly]
    cx = poly.interiors[0].centroid.x
    x0, y0, x1, y1 = poly.bounds
    out = []
    for piece in split(poly, LineString([(cx, y0 - 1), (cx, y1 + 1)])).geoms:
        out += no_holes(piece)
    return out


def _polys(geom, simplify=0.005) -> list[list[list[float]]]:
    out = []
    for g in (geom.geoms if hasattr(geom, "geoms") else [geom]):
        if g.geom_type != "Polygon" or g.area < 1e-4:
            continue
        for piece in no_holes(g.simplify(simplify)):
            out.append([[round(x, 4), round(y, 4)] for x, y in list(piece.exterior.coords)[:-1]])
    return out


def lumped_from_part(bg, ref: str, r: float) -> dict:
    """A 2-pad part (0402 resistor ...) as a lumped resistor between its
    pads' inner edges, as wide as the narrower pad, on the pads' layer."""
    pads = [p for p in bg.pads_of(ref=ref) if p.kind != "np_thru_hole"]
    if len(pads) != 2:
        raise ValueError(f"{ref}: a lumped part needs exactly 2 pads, has {len(pads)}")
    a, b = pads
    (ax, ay), (bx, by) = a.copper_center, b.copper_center
    axis = 0 if abs(bx - ax) >= abs(by - ay) else 1
    if min(abs(bx - ax), abs(by - ay)) > 1e-3:
        raise ValueError(f"{ref}: pads are not on one axis (rotate it to 0/90)")
    ba, bb = a.poly.bounds, b.poly.bounds
    if (a.copper_center[axis] > b.copper_center[axis]):
        ba, bb = bb, ba
    lo, hi = ba[2 + axis], bb[axis]
    o = 1 - axis
    w = min(ba[2 + o] - ba[o], bb[2 + o] - bb[o])
    c = (a.copper_center[o] + b.copper_center[o]) / 2
    layer = next(l for l in a.layers if l.endswith(".Cu"))
    return {"ref": ref, "axis": "xy"[axis], "lo": round(lo, 4), "hi": round(hi, 4),
            "c": round(c, 4), "w": round(w, 4), "layer": layer, "r": float(r)}


def extract(pcb, region, parts: dict | None = None, layers: list[str] | None = None) -> dict:
    """The copper of every layer (or `layers`) of a board inside region
    (x0, y0, x1, y1), per net, plus barrels, as plain data. parts:
    {ref: ohms} turns 2-pad footprints into lumped resistors."""
    from shapely.geometry import box as sbox
    from shapely.ops import unary_union
    from . import geom as G
    bg = G.load_board(pcb)
    stack = Stack.from_stackup(bg.stackup)
    want = layers or stack.layers
    clip = sbox(*region)
    copper = []
    for layer in want:
        per_net: dict[str, list] = {}
        for t in bg.tracks_of(layer=layer):
            per_net.setdefault(t.net or "", []).append(t.poly)
        for p in bg.pads_of(layer=layer):
            if p.kind != "np_thru_hole":
                per_net.setdefault(p.net or f"~{p.ref}.{p.number}", []).append(p.poly)
        for v in bg.vias_of(layer=layer):
            per_net.setdefault(v.net or "", []).append(v.poly)
        for z in bg.zones_of(layer=layer):
            per_net.setdefault(z.net or "", []).append(z.fill_on(layer))
        for net, items in sorted(per_net.items()):
            cu = unary_union([g for g in items if g is not None and not g.is_empty])
            cut = cu.intersection(clip)
            for pts in _polys(cut):
                copper.append({"layer": layer, "net": net, "pts": pts})
    drills = []
    x0, y0, x1, y1 = region
    inside = lambda x, y: x0 < x < x1 and y0 < y < y1
    for v in bg.vias_of():
        span = [l for l in v.layers if l in want]
        if len(span) >= 2 and inside(*v.at):
            drills.append({"x": v.at[0], "y": v.at[1], "d": v.drill, "net": v.net or "",
                           "top": span[0], "bot": span[-1]})
    for p in bg.pads_of():
        if p.drill and p.kind == "thru_hole" and inside(*p.center):
            span = [l for l in stack.layers if l in want and (p.on(l) or "*.Cu" in p.layers)]
            if len(span) >= 2:
                drills.append({"x": p.center[0], "y": p.center[1], "d": min(p.drill),
                               "net": p.net or "", "top": span[0], "bot": span[-1]})
    lumped = [lumped_from_part(bg, ref, r) for ref, r in (parts or {}).items()]
    return {"source": str(pcb), "region": list(region), "stack": stack.as_dict(),
            "copper": copper, "drills": drills, "lumped": lumped}


# ================================================================ mesh

def barrel_half(d: float, fine: float) -> float:
    """Half the side of the square post that acts like a round barrel of
    diameter d on a grid of `fine` cells. Seen from outside a conductor is its
    logarithmic-capacity radius: d/2 for the round one, 0.59017 times the side
    for a square, and a square on a grid acts about 0.07 cell wider on each side
    than drawn (0.09 at 2 cells a side, 0.05 at 12: the 5-point grid's own
    Green's function, solved exactly). The square of the drill's area, used
    before, acts 4.6 % too wide before the grid adds its share. fine = 0 is the
    square for a mesh that follows it (Palace)."""
    return 0.5 * d / (2 * 0.59017) - 0.07 * fine


def barrel_faces(d: float, fine: float) -> float | None:
    """`barrel_half`, or None for a barrel under about a cell: a wire on one line."""
    return barrel_half(d, fine) if d * math.sqrt(math.pi) / 2 > fine else None


def _barrel_pins(ctx, drills) -> None:
    """Pin the faces of the barrels' posts. Unpinned, `merge_lines` drops a face
    that lands within fine/3 above another line, and the post, which fills only
    the cells whole inside it, shrinks by up to a cell a side: 0.51 of its width
    in the worst of 600 decks of random vias, and that one's stub notch 8 % low.
    A face too near a pinned line, a conductor edge's thirds cell or a barrel's
    face pinned before it stays off the list, and `_barrels_on_lines` moves it."""
    for a in "xy":
        held = list(ctx.pinned[a]) + [v for ab in ctx.edges[a] for v in ab]
        for d in drills:
            h = barrel_faces(d["d"], ctx.fine)
            for v in (d[a] - h, d[a] + h) if h else ():
                if (all(abs(v - q) >= ctx.fine / 3 for q in held)
                        and not any(p < v < q for p, q in ctx.edges[a])):
                    ctx.pinned[a].append(v)
                    held.append(v)


def _barrels_on_lines(csx, drills, lines, fine: float) -> None:
    """Put every post's faces on mesh lines: a face between two lines is a face
    at the inner one. Of the two lines nearest each face, the four that keep the
    post's mean side (what sets its acting radius) and its centre, so an axis
    held narrow by a conductor's edge is made up on the other. The side counts
    most: in a 1 mm clearance hole a 0.25 mm barrel 9 % too thin is 6 % low in
    capacitance, one 0.016 mm off its centre 0.1 % high."""
    boxes = next((b for _, a, _, b in csx.props if a["Name"] == "barrels"), [])
    for d in drills:
        h = barrel_faces(d["d"], fine)
        if not h:
            continue
        spans = []
        for a in "xy":
            lo, hi = (sorted(lines[a], key=lambda q: abs(q - d[a] - s * h))[:2] for s in (-1, 1))
            spans.append([(p - d[a], q - d[a]) for p in lo for q in hi if p < q])
        if not all(spans):
            continue
        (x0, x1), (y0, y1) = min(itertools.product(*spans), key=lambda f: (
            abs(sum(q - p for p, q in f) / 2 - 2 * h) + sum(abs(p + q) / 2 for p, q in f)
            + 0.1 * sum(abs(p + h) + abs(q - h) for p, q in f)))
        for i, b in enumerate(boxes):
            if all(abs(b[1][k] - d[a] + h) < 1e-9 and abs(b[2][k] - d[a] - h) < 1e-9 for k, a in enumerate("xy")):
                boxes[i] = (b[0], (d["x"] + x0, d["y"] + y0, b[1][2]), (d["x"] + x1, d["y"] + y1, b[2][2]))


def merge_lines(vals, min_step: float, pinned=(), first=()) -> list[float]:
    """Sorted lines at least min_step apart; a pinned line never moves and
    wins over an unpinned neighbour. A `first` line (a port's feed) is pinned
    and wins over a pinned neighbour too: between two plain pinned lines the
    later one is dropped, and a feed dropped that way drives nothing."""
    top = {round(float(v), 6) for v in first}
    pin = sorted({round(float(v), 6) for v in pinned} | top)
    allv = sorted({round(float(v), 6) for v in vals} | set(pin))
    pset = set(pin)

    def rank(v):
        return 2 if v in top else 1 if v in pset else 0
    out: list[float] = []
    for v in allv:
        if out and v - out[-1] < min_step:
            if rank(v) > rank(out[-1]):
                out[-1] = v
            continue
        out.append(v)
    return out


def _fill_gap(a, b, sl, sr, max_step, ratio):
    """Lines strictly inside (a, b): cells growing by `ratio` from the
    neighbour cells sl (left) and sr (right) up to max_step."""
    L, R, inner_l, inner_r = a, b, [], []
    for _ in range(100000):
        g = R - L
        if g <= min(max_step, ratio * sl, ratio * sr) * 1.1:     # slack: no sliver cells
            break
        nl, nr = min(max_step, ratio * sl), min(max_step, ratio * sr)
        if g < nl + nr:                      # two more would overshoot: split the rest
            k = max(2, math.ceil(g / max(nl, nr)))
            inner_l += [L + g * j / k for j in range(1, k)]
            break
        if sl <= sr:
            L += nl
            sl = nl
            inner_l.append(L)
        else:
            R -= nr
            sr = nr
            inner_r.append(R)
    return inner_l + inner_r[::-1]


def smooth_lines(lines, max_step: float, ratio: float = 1.4) -> list[float]:
    """Insert lines until no cell exceeds max_step nor grows faster than
    `ratio` from its neighbours (CSXCAD's SmoothMeshLines in spirit)."""
    ls = sorted(lines)
    if len(ls) < 2:
        return ls
    d = [b - a for a, b in zip(ls[:-1], ls[1:])]
    out = [ls[0]]
    for i, g in enumerate(d):
        sl = min([d[i - 1]] if i > 0 else [g]) if i > 0 else max_step
        sr = d[i + 1] if i + 1 < len(d) else max_step
        sl, sr = min(sl, g), min(sr, g)
        out += _fill_gap(ls[i], ls[i + 1], sl, sr, max_step, ratio)
        out.append(ls[i + 1])
    return [round(v, 6) for v in out]


def mesh_axis(fixed, fine_zones, lo, hi, fine, coarse, pinned=(), edges=(), min_step=None, cu_edges=(),
              first=()) -> list[float]:
    """One axis: the fixed lines, uniform `fine` lines inside each fine
    zone (a, b), the domain ends, merged at min_step (default fine/3; pinned
    lines kept, `first` lines over any other: see merge_lines) and smoothed
    out to `coarse`. `edges` are the (a, b) cells of the thirds
    rule: a line inside one would put the conductor's edge in a cell of the
    wrong size, and the sheet takes the whole cell it starts in, so nothing
    is added there. `cu_edges` are the conductor edges themselves. Where two
    cells overlap (a width step closer than one cell), each one's lines fall
    inside the other, and clearing both leaves one wide cell holding both
    edges: a straight 50 ohm line on that mesh read eps_eff 3.9 instead of
    2.9. So a cell's own line survives another cell unless it sits within
    fine/6 of a conductor edge, and a cell still wider than `fine` with edges
    in it is split at the middle of its widest stretch free of edges, if that
    leaves min_step (fine/4 when None, the floor emvia.mesh_stats holds) each
    side: the least cell sets the time step. Last, an edge whose metal still
    fills half or more of its cell (crowded cells, #1555: eps_eff 4.90 for
    4.36) gets a line on its metal side that brings it back to about a third,
    if every cell keeps the floor and the line stays fine/6 off other edges."""
    vals = list(fixed) + [lo, hi]
    for a, b in fine_zones:
        a, b = max(a, lo), min(b, hi)
        n = max(1, math.ceil((b - a) / fine))
        vals += [a + (b - a) * i / n for i in range(n + 1)]
    vals = [v for v in vals if lo - 1e-9 <= v <= hi + 1e-9]
    tops = [p for p in first if lo - 1e-9 <= p <= hi + 1e-9]
    pins = [p for p in pinned if lo - 1e-9 <= p <= hi + 1e-9] + tops
    keep = sorted({round(v, 6) for ab in edges for v in ab if lo - 1e-9 <= v <= hi + 1e-9})
    ls = merge_lines(vals, min_step or fine / 3, pins + keep, tops)
    floor = min_step or fine / 4

    def clear(lines):
        pset = {round(p, 6) for p in pins}
        spared = {v for v in keep if all(abs(v - e) >= fine / 6 for e in cu_edges)}
        return [v for v in lines if round(v, 6) in pset or round(v, 6) in spared
                or not any(a + 1e-6 < v < b - 1e-6 for a, b in edges)]

    def split(lines):
        out = sorted(lines)
        for _ in range(1000):
            for a, b in zip(out[:-1], out[1:]):
                inside = sorted(e for e in cu_edges if a < e < b)
                if not inside or b - a <= 1.1 * fine:
                    continue
                stops = [a] + inside + [b]
                p, q = max(zip(stops[:-1], stops[1:]), key=lambda s: s[1] - s[0])
                if q - p >= 2 * floor:
                    out = sorted(out + [round((p + q) / 2, 6)])
                    break
            else:
                return out
        return out
    def side(e):
        """+1 when the metal at edge e lies above it, -1 below, 0 unknown: a
        thirds cell puts a third of itself on the metal side, so the short
        side of the cell around e is the metal."""
        for a, b in edges:
            if a + 1e-6 < e < b - 1e-6 and abs((b - e) - (e - a)) > 1e-6:
                return 1 if b - e < e - a else -1
        return 0

    def worst(lines, es):
        w = 0.0
        for e in es:
            s = side(e)
            j = bisect.bisect_right(lines, e)
            if not s or j == 0 or j >= len(lines) or lines[j - 1] >= e:
                continue
            l, r = lines[j - 1], lines[j]
            w = max(w, ((r - e) if s > 0 else (e - l)) / (r - l))
        return w

    def settle(lines):
        out = sorted(lines)
        for e in cu_edges:
            s = side(e)
            j = bisect.bisect_right(out, e)
            if not s or j == 0 or j >= len(out) or out[j - 1] >= e:
                continue
            l, r = out[j - 1], out[j]
            if worst(out, [e]) < 0.5:
                continue
            # a line on the metal side half the free side's width from e puts a
            # third of the cell on the metal; held fine/4 off its neighbours
            x = e + (e - l) / 2 if s > 0 else e - (r - e) / 2
            x = min(max(x, l + floor), r - floor)
            if (x - l < floor - 1e-9 or r - x < floor - 1e-9
                    or any(abs(x - c) < fine / 6 - 1e-9 for c in cu_edges if c != e)):
                continue
            near = [c for c in cu_edges if l - 1e-6 <= c <= r + 1e-6]
            new = sorted(out + [round(x, 6)])
            if worst(new, near) < worst(out, near):
                out = new
        return out

    return settle(split(clear(smooth_lines(clear(ls), coarse))))


def _zones(vals, half) -> list[tuple[float, float]]:
    out = []
    for v in sorted(vals):
        a, b = v - half, v + half
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


# ================================================================ ports

@dataclass
class Port:
    """A port on the region's edge: its plane through (x, y), the line
    leaving the circuit toward dir on `layer`. w (the line's width) and
    ref (the reference layer) are found from the copper when not given."""
    x: float
    y: float
    dir: str
    layer: str = "F.Cu"
    w: float | None = None
    ref: str | None = None
    net: str | None = None
    lo: float = 0.0          # filled: the strip's edges across the port
    hi: float = 0.0

    @classmethod
    def parse(cls, s: str) -> "Port":
        """X,Y,DIR[,LAYER[,W]]"""
        f = s.split(",")
        if len(f) < 3 or f[2] not in _DIRS:
            raise ValueError(f"port {s!r}: X,Y,DIR[,LAYER[,W]] with DIR +x|-x|+y|-y")
        return cls(float(f[0]), float(f[1]), f[2], f[3] if len(f) > 3 and f[3] else "F.Cu",
                   float(f[4]) if len(f) > 4 and f[4] else None)

    @property
    def axis(self) -> int:
        return 0 if self.dir[1] == "x" else 1

    @property
    def sign(self) -> int:
        return 1 if self.dir[0] == "+" else -1

    @property
    def plane(self) -> float:
        return self.x if self.axis == 0 else self.y

    @property
    def across(self) -> float:
        return self.y if self.axis == 0 else self.x


def _cut_region(region, ports):
    x0, y0, x1, y1 = region
    for p in ports:
        if p.dir == "-x":
            x0 = p.x
        elif p.dir == "+x":
            x1 = p.x
        elif p.dir == "-y":
            y0 = p.y
        else:
            y1 = p.y
    if not (x0 < x1 and y0 < y1):
        raise ValueError(f"ports cut the region {region} to nothing")
    return (x0, y0, x1, y1)


def _edge_intervals(geom, port: Port, window: float) -> list[tuple[float, float]]:
    """Where `geom` crosses the port's plane, within +-window of the port,
    as intervals along the plane (from a strip a hair inside the edge)."""
    from shapely.geometry import box as sbox
    e, s, c = port.plane, port.sign, port.across
    a, b = sorted((e, e - s * 0.002))
    strip = sbox(a, c - window, b, c + window) if port.axis == 0 else sbox(c - window, a, c + window, b)
    cut = geom.intersection(strip)
    out = []
    for g in (cut.geoms if hasattr(cut, "geoms") else [cut]):
        if g.is_empty or g.area <= 0:
            continue
        bx = g.bounds
        out.append((bx[1], bx[3]) if port.axis == 0 else (bx[0], bx[2]))
    out.sort()
    merged = []
    for lo, hi in out:
        if merged and lo <= merged[-1][1] + 1e-6:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


def record_steps(lines: dict, f_max: float, er_max: float) -> int:
    """Timesteps for the pulse (10 tau, emsolve.Csx.dgauss) and
    RECORD_TRANSITS trips across the mesh. The step is the vacuum Courant
    limit of the smallest cells, at or under the one openEMS picks, so the
    record is at least this long."""
    span = [max(lines[a]) - min(lines[a]) for a in "xyz"]
    least = [min(q - p for p, q in zip(lines[a], lines[a][1:])) for a in "xyz"]
    dt = 1e-3 / (C0 * math.sqrt(sum(1 / d ** 2 for d in least)))
    pulse = 10 * 2.5 / (2 * math.pi * f_max)
    trip = math.hypot(*span[:2]) * 1e-3 * math.sqrt(er_max) / C0
    return min(STEPS_MAX, math.ceil((pulse + RECORD_TRANSITS * trip) / dt))


def _thirds(g, fine, region, near=None):
    """Mesh lines for a signal conductor's edges by openEMS's thirds rule:
    no line on an axis-aligned edge, one fine/3 inside it and one 2 fine/3
    outside (a line on the edge overstates a sheet's width: a 50 ohm line
    read 48 ohm). Edges on the region's boundary (the port planes) are not
    edges. With `near`, an edge outside that area is left out. Returns (x
    cells, y cells, vertices of the other edges, (x edges, y edges)), a cell
    being the (low, high) lines around one edge."""
    from shapely.geometry import LineString, Point
    ex, ey, other, kx, ky = [], [], [], [], []
    rx, ry = (region[0], region[2]), (region[1], region[3])
    rings = []
    for part in (g.geoms if hasattr(g, "geoms") else [g]):
        if hasattr(part, "exterior"):
            rings += [list(part.exterior.coords)] + [list(h.coords) for h in part.interiors]
    d = min(fine / 10, 1e-3)
    for ring in rings:
        for (x0, y0), (x1, y1) in zip(ring[:-1], ring[1:]):
            if near is not None and not near.intersects(LineString([(x0, y0), (x1, y1)])):
                continue
            if abs(x1 - x0) < 1e-6 and abs(y1 - y0) > fine / 2:
                if any(abs(x0 - r) < 1e-6 for r in rx):
                    continue
                s_in = 1 if g.contains(Point(x0 + d, (y0 + y1) / 2)) else -1
                ex.append(tuple(sorted((x0 + s_in * fine / 3, x0 - s_in * 2 * fine / 3))))
                kx.append(x0)
            elif abs(y1 - y0) < 1e-6 and abs(x1 - x0) > fine / 2:
                if any(abs(y0 - r) < 1e-6 for r in ry):
                    continue
                s_in = 1 if g.contains(Point((x0 + x1) / 2, y0 + d)) else -1
                ey.append(tuple(sorted((y0 + s_in * fine / 3, y0 - s_in * 2 * fine / 3))))
                ky.append(y0)
            elif abs(x1 - x0) > 1e-6 and abs(y1 - y0) > 1e-6:
                other += [(x0, y0), (x1, y1)]
    return ex, ey, other, (kx, ky)


@dataclass
class _Ctx:
    """What `deck` knows while it builds; handed to an `extra` hook."""
    stack: Stack
    region: tuple
    ports: list
    fine: float
    coarse: float
    lam_min: float
    feed_spans: dict = field(default_factory=dict)  # (port, layer) -> copper interval covering the strip
    fixed: dict = field(default_factory=lambda: {"x": [], "y": [], "z": []})
    zones: dict = field(default_factory=lambda: {"x": [], "y": []})
    pinned: dict = field(default_factory=lambda: {"x": [], "y": [], "z": []})
    edges: dict = field(default_factory=lambda: {"x": [], "y": []})  # thirds-rule cells
    cu_edges: dict = field(default_factory=lambda: {"x": [], "y": []})  # the edges they hold


def _feed_section(stack: Stack, p) -> dict:
    """{er_max, z0} of a port's drawn line: the largest permittivity beside or
    under it, and the field-solved impedance of its cross-section (1 oz copper;
    fit_feed only uses it to a factor of 2)."""
    from . import impedance
    z = stack.z[p.layer]
    lo, hi = sorted((z, stack.z[p.ref]))
    near = [s for s in stack.slabs
            if abs(s[0] - z) < 1e-9 or abs(s[1] - z) < 1e-9 or (s[0] >= lo - 1e-9 and s[1] <= hi + 1e-9)]
    under = [s for s in near if s[1] <= z + 1e-9]
    over = [s for s in near if s[0] >= z - 1e-9]
    h, er, t = stack.gap(p.layer, p.ref), stack.er_between(p.layer, p.ref), 0.035
    if under and over:  # an inner layer
        other = (over if stack.z[p.ref] < z else under)
        other = min(other, key=lambda s: abs((s[0] + s[1]) / 2 - z))
        z0 = impedance.field_stripline(p.w, h, max(other[1] - other[0], 2 * t), t, er, other[2])["z0"]
    else:
        z0 = impedance.microstrip_z0(p.w, h, t, er)
    return {"er_max": max(s[2] for s in near), "z0": round(z0, 2)}


def shorts(cu: dict, drills, stack: Stack, nets, joined=()) -> list[dict]:
    """Where a net of `nets` touches another net's copper or barrel in the
    region: [{net, other, layer, at}], one row per net pair and layer (#2170).
    cu: {layer: {net: shape}}. joined: pairs of nets that are meant to touch;
    what is joined to a signal is then held clear of the rest as well. Copper
    with no net is not judged."""
    from shapely.geometry import Point
    near: dict[str, set] = {}
    for a, b in joined:
        near.setdefault(a, set()).add(b)
        near.setdefault(b, set()).add(a)
    reach = {}                      # a net -> all it is joined to, itself too
    for net in nets:
        todo, got = [net], {net}
        while todo:
            new = near.get(todo.pop(), set()) - got
            got |= new
            todo += new
        for n in got:
            reach.setdefault(n, set()).update(got)
    names = list(stack.layers)
    pieces: dict[str, list] = {}    # layer -> [(net, shape)], a barrel on every layer it passes
    for layer, d in cu.items():
        pieces[layer] = list(d.items())
    for h in drills:
        i, j = sorted((names.index(h["top"]), names.index(h["bot"])))
        for layer in names[i:j + 1]:
            pieces.setdefault(layer, []).append((h["net"], Point(h["x"], h["y"]).buffer(h["d"] / 2)))
    out, seen = [], set()
    for layer in names:
        row = [(n, g) for n, g in pieces.get(layer, []) if n and not n.startswith("~")]
        for net, g in row:
            if net not in reach:
                continue
            for other, o in row:
                key = (layer, *sorted((net, other)))
                if other in reach[net] or key in seen or not g.intersects(o):
                    continue
                seen.add(key)
                at = g.intersection(o).representative_point()
                out.append({"net": net, "other": other, "layer": layer,
                            "at": [round(at.x, 3), round(at.y, 3)]})
    return out


def deck(geo: dict, ports, f_max: float, excite: int = 0, *, fine: float | None = None,
         feed_len: float | None = None, pad: float | None = None, floor: str | None = None,
         thirds: bool = True, zcells: int = 6, air: float | None = None, extra=None, refine: float = 1.0,
         coarse: float | None = None, dielectric=None):
    """(Csx, where) for the region of `geo` (from `extract`) with `ports`
    (Port or "X,Y,DIR[,LAYER[,W]]"), the source on port `excite`. refine
    divides every cell of the mesh, in all three axes, by that factor: it
    is the knob a convergence study turns, where `fine` only moves the cells
    at the signal's edges. dielectric(csx, i, er) -> a material name for slab
    i (lib/emloss dielectric_props), in place of the lossless one. A port's net
    that touches another net's copper is refused (`shorts`), unless
    geo["joined"] pairs them."""
    from shapely.geometry import Polygon, box as sbox
    from shapely.ops import unary_union
    ports = [p if isinstance(p, Port) else Port.parse(p) for p in ports]
    ports = [Port(**{k: getattr(p, k) for k in ("x", "y", "dir", "layer", "w", "ref")}) for p in ports]
    stack = Stack.from_dict(geo["stack"])
    region = _cut_region(geo["region"], ports)
    clip = sbox(*region)
    lam_min = C0 / f_max * 1e3 / math.sqrt(stack.er_max())
    # copper per layer per net, cut at the port planes
    cu: dict[str, dict[str, object]] = {}
    for item in geo["copper"]:
        if item["layer"] not in stack.z:
            continue
        g = Polygon(item["pts"]).buffer(0).intersection(clip)
        if g.is_empty:
            continue
        d = cu.setdefault(item["layer"], {})
        d[item["net"]] = unary_union([d[item["net"]], g]) if item["net"] in d else g
    layer_all = {l: unary_union(list(d.values())) for l, d in cu.items()}

    # each port's net, width, reference layer
    for k, p in enumerate(ports):
        if p.layer not in cu:
            raise ValueError(f"port {k}: no copper on {p.layer} in the region")
        found = None
        for net, g in cu[p.layer].items():
            for lo, hi in _edge_intervals(g, p, 50.0):
                if lo - 1e-6 <= p.across <= hi + 1e-6:
                    found = (net, lo, hi)
        if found is None:
            raise ValueError(f"port {k}: no copper on {p.layer} crosses the region edge at "
                             f"({p.x}, {p.y})")
        p.net = found[0]
        if p.w is None:
            p.lo, p.hi = found[1], found[2]
            p.w = round(p.hi - p.lo, 6)
        else:
            p.lo, p.hi = p.across - p.w / 2, p.across + p.w / 2
        if p.ref is None:
            inner = p.plane - p.sign * 0.01
            pt = (inner, p.across) if p.axis == 0 else (p.across, inner)
            from shapely.geometry import Point
            cands = [l for l in stack.layers if l != p.layer and l in layer_all
                     and layer_all[l].buffer(1e-6).contains(Point(pt))]
            if not cands:
                raise ValueError(f"port {k}: no reference copper under ({p.x}, {p.y}) on any layer")
            p.ref = min(cands, key=lambda l: stack.gap(l, p.layer))
    found = shorts(cu, geo.get("drills", ()), stack, {p.net for p in ports}, geo.get("joined", ()))
    if found:
        raise ValueError("a port's net is shorted in this region: " + "; ".join(
            f"{s['net']} touches {s['other']} on {s['layer']} at ({s['at'][0]}, {s['at'][1]})"
            for s in found[:8]) + (f"; and {len(found) - 8} more" if len(found) > 8 else "")
            + ". If a pair of nets is joined on purpose, say so with --join NETA,NETB")
    h_sig = min(stack.gap(p.layer, p.ref) for p in ports)
    w_min = min(p.w for p in ports)
    fine = (fine or min(w_min / 5, h_sig / 2.5, lam_min / 40)) / refine
    coarse = (coarse or min(lam_min / 20, 3.0)) / refine
    zcells = math.ceil(zcells * refine - 1e-9)
    feed_len = feed_len or max(lam_min / 2, 12 * h_sig)
    ctx = _Ctx(stack, region, ports, fine, coarse, lam_min)

    # feeds: every layer's copper crossing each port's edge, carried out
    opposite = {}
    feeds = []          # (layer, rect polygon) added copper
    stitch = []         # (x, y, top, bot) PEC posts along the feed's coplanar ground
    port_nets = {p.net for p in ports}
    dfeed = min(coarse, lam_min / 30 / refine, feed_len / 24 / refine)
    loose = {}          # (dir, plane, layer, lo, hi) -> a strip beside a feed that no port reads
    for k, p in enumerate(ports):
        window = max(6 * p.w, 10 * stack.gap(p.layer, p.ref), 3.0)
        e, s = p.plane, p.sign
        a, b = sorted((e, e + s * feed_len))
        for layer, nets in cu.items():
            for net, g in nets.items():
                for lo, hi in _edge_intervals(g, p, window):
                    if layer == p.layer and net == p.net:
                        lo, hi = p.lo, p.hi
                    r = sbox(a, lo, b, hi) if p.axis == 0 else sbox(lo, a, hi, b)
                    feeds.append((layer, r))
                    # Only count copper actually extended across the strip.
                    if lo <= p.lo and hi >= p.hi:
                        ctx.feed_spans[k, layer] = (lo, hi)
                    dz = stack.z[layer] - stack.z[p.layer]
                    if (dz * (stack.z[p.ref] - stack.z[p.layer]) < 0
                            and lo <= p.lo and hi >= p.hi
                            and (k not in opposite or abs(dz) < stack.gap(p.layer, opposite[k]))):
                        opposite[k] = layer
                    grounded = layer == p.layer and net not in port_nets and hi - lo > 0.2
                    if layer == p.layer and not grounded and not any(
                            q.dir == p.dir and q.layer == layer and abs(q.plane - e) < 1e-6
                            and lo - 1e-6 <= q.across <= hi + 1e-6 for q in ports):
                        gap = max(lo - p.hi, p.lo - hi)
                        at = (p.dir, round(e, 6), layer, round(lo, 6), round(hi, 6))
                        if at not in loose or gap < loose[at]["gap"]:
                            loose[at] = {"net": net, "layer": layer, "w": round(hi - lo, 4), "port": k,
                                         "gap": round(gap, 4),
                                         **dict(zip("xy", (e, round((lo + hi) / 2, 4)) if p.axis == 0
                                                    else (round((lo + hi) / 2, 4), e)))}
                    # Coplanar ground only: another port's net (a pair's
                    # partner, the next lane) is a signal, and a post on it
                    # shorts that line to the plane.
                    if grounded:
                        near = hi if hi <= p.lo else lo
                        cpos = (near - min(0.4, (hi - lo) / 2) if near == hi
                                else near + min(0.4, (hi - lo) / 2))
                        n = max(2, int(feed_len / max(lam_min / 10, 1.0)))
                        for j in range(n):
                            # on a pinned feed line: a post between two lines has
                            # no vertical edge, and openEMS says nothing about it
                            k_line = min(round(feed_len * (j + 0.5) / n / dfeed), int(feed_len / dfeed))
                            along = e + s * dfeed * k_line
                            stitch.append(((along, cpos) if p.axis == 0 else (cpos, along),
                                           p.layer, p.ref, k))
                    if not (layer == p.layer and net == p.net):
                        ctx.fixed["xy"[1 - p.axis]] += [lo, hi]
        ctx.pinned["xy"[p.axis]] += [e + s * dfeed * j for j in range(0, int(feed_len / dfeed) + 1)]
        if thirds:
            ctx.edges["xy"[1 - p.axis]] += [(p.lo - 2 * fine / 3, p.lo + fine / 3),
                                            (p.hi - fine / 3, p.hi + 2 * fine / 3)]
            ctx.cu_edges["xy"[1 - p.axis]] += [p.lo, p.hi]
        else:
            ctx.pinned["xy"[1 - p.axis]] += [p.lo, p.hi]
        ctx.zones["xy"[1 - p.axis]] += _zones([p.lo, p.hi], 2.5 * fine)

    # A port's net that goes on along the other outer layer (through a via) is
    # the same line: that layer is meshed and left open like the port's own.
    outer = {stack.layers[0], stack.layers[-1]}
    sig_cu = {(l, p.net) for p in ports for l, d in cu.items()
              if p.net in d and (l == p.layer or l in outer)}
    sig_layers = {l for l, _ in sig_cu}

    # mesh: copper edges near the signal nets, fine around them
    sig = unary_union([cu[l][n] for l, n in sorted(sig_cu)])
    near = sig.buffer(max(1.0, 4 * h_sig))
    for layer, nets in cu.items():
        for net, g in nets.items():
            is_sig = (layer, net) in sig_cu
            gg = g if is_sig else g.boundary.intersection(near)
            if gg.is_empty:
                continue
            pts = []
            for part in (gg.geoms if hasattr(gg, "geoms") else [gg]):
                if hasattr(part, "exterior"):
                    pts += list(part.exterior.coords)
                    for hole in part.interiors:
                        pts += list(hole.coords)
                elif hasattr(part, "coords"):
                    pts += list(part.coords)
            ex, ey = [], []
            # floating copper on a signal layer (a coupled resonator) gets the
            # same rule: a line on its edge overstates its width and closes its gap
            if thirds and (is_sig or (layer in sig_layers and sum(net in d for d in cu.values()) == 1)):
                cx, cy, pts, (kx, ky) = _thirds(g, fine, region, None if is_sig else near)
                ctx.edges["x"] += cx
                ctx.edges["y"] += cy
                ctx.cu_edges["x"] += kx
                ctx.cu_edges["y"] += ky
                ex += [v for c in cx for v in c]
                ey += [v for c in cy for v in c]
            ex += [q[0] for q in pts]
            ey += [q[1] for q in pts]
            ctx.fixed["x"] += ex
            ctx.fixed["y"] += ey
            if is_sig:
                ctx.zones["x"] += _zones(ex, 2 * fine)
                ctx.zones["y"] += _zones(ey, 2 * fine)
    for d in geo.get("drills", []):
        if d["top"] in stack.z and d["bot"] in stack.z:
            a = barrel_faces(d["d"], fine)
            ctx.fixed["x"] += [d["x"] - a, d["x"] + a] if a else [d["x"]]
            ctx.fixed["y"] += [d["y"] - a, d["y"] + a] if a else [d["y"]]
    for (xy, top, bot, k) in stitch:
        ctx.fixed["xy"[1 - ports[k].axis]].append(xy[1 - ports[k].axis])
    for lp in geo.get("lumped", []):
        ax = 0 if lp["axis"] == "x" else 1
        ctx.fixed["xy"[ax]] += [lp["lo"], lp["hi"]]
        ctx.fixed["xy"[1 - ax]] += [lp["c"] - lp["w"] / 2, lp["c"] + lp["w"] / 2]
        ctx.zones["xy"[ax]] += [(lp["lo"] - fine, lp["hi"] + fine)]

    # z: every copper plane pinned; cells per slab; air above (and below)
    floor = floor or ("open" if stack.layers[-1] in sig_layers else "pec")
    zs = sorted(stack.z.values())
    zl = list(zs)
    for z0, z1, er in stack.slabs:
        h = z1 - z0
        touches = any(abs(stack.z[l] - z0) < 1e-9 or abs(stack.z[l] - z1) < 1e-9 for l in sig_layers)
        n = zcells if touches else max(2, min(math.ceil(5 * refine), math.ceil(h / (2 * fine))))
        zl += [z0 + h * i / n for i in range(n + 1)]
    air = air or max(lam_min / 6, 10 * h_sig)
    fz = h_sig / zcells
    ztop = zs[-1] + air
    zl += em.graded(zs[-1], ztop, fz, coarse)
    zbot = zs[0]
    if floor == "open":
        zbot = zs[0] - air
        zl += [-v for v in em.graded(-zs[0], -zbot, fz, coarse)]
    ctx.pinned["z"] += zs

    pad = pad if pad is not None else max(lam_min / 8, 5 * (zs[-1] - zs[0]), 3.0)
    ext = list(region)
    for p in ports:
        i = p.axis + (2 if p.sign > 0 else 0)
        ext[i] = p.plane + p.sign * feed_len
    dom = (ext[0] - pad, ext[1] - pad, ext[2] + pad, ext[3] + pad)

    csx = em.Csx(1e-3)
    csx.dgauss(f_max)
    csx.bc = ["MUR", "MUR", "MUR", "MUR", "PEC" if floor == "pec" else "MUR", "MUR"]
    csx.fdtd["endCriteria"] = RUN_ALL_STEPS
    for i, (z0, z1, er) in enumerate(stack.slabs):
        m = dielectric(csx, i, er) if dielectric else csx.material(f"slab{i}", er)
        csx.box(m, (dom[0], dom[1], z0), (dom[2], dom[3], z1))
    cuprop = csx.metal("copper")
    added: dict[str, list] = {}
    for layer, g in layer_all.items():
        added.setdefault(layer, []).append(g)
    for layer, r in feeds:
        added.setdefault(layer, []).append(r)
    for layer, gs in added.items():
        for pts in _polys(unary_union(gs), simplify=0.001):
            csx.polygon(cuprop, pts, stack.z[layer], prio=10)
    post = csx.metal("barrels") if (geo.get("drills") or stitch) else None
    for d in geo.get("drills", []):
        if d["top"] in stack.z and d["bot"] in stack.z:
            a = barrel_faces(d["d"], fine) or d["d"] * math.sqrt(math.pi) / 4
            za, zb = sorted((stack.z[d["top"]], stack.z[d["bot"]]))
            csx.box(post, (d["x"] - a, d["y"] - a, za), (d["x"] + a, d["y"] + a, zb), prio=20)
    for (xy, top, bot, k) in stitch:
        za, zb = sorted((stack.z[top], stack.z[bot]))
        csx.box(post, (xy[0] - 0.15, xy[1] - 0.15, za), (xy[0] + 0.15, xy[1] + 0.15, zb), prio=20)
    for lp in geo.get("lumped", []):
        ax = 0 if lp["axis"] == "x" else 1
        z = stack.z[lp["layer"]]
        p1, p2 = [0.0, 0.0, z], [0.0, 0.0, z]
        p1[ax], p2[ax] = lp["lo"], lp["hi"]
        p1[1 - ax], p2[1 - ax] = lp["c"] - lp["w"] / 2, lp["c"] + lp["w"] / 2
        r = csx.lumped(f"R_{lp['ref']}", ax, lp["r"])
        csx.box(r, p1, p2, prio=30)
    if extra:
        extra(csx, ctx)

    posts = [d for d in geo.get("drills", []) if d["top"] in stack.z and d["bot"] in stack.z]
    _barrel_pins(ctx, posts)
    lines = {}
    for a, (lo, hi) in (("x", (dom[0], dom[2])), ("y", (dom[1], dom[3]))):
        lines[a] = mesh_axis(ctx.fixed[a] + list(region[0::2] if a == "x" else region[1::2]),
                             ctx.zones[a], lo, hi, fine, coarse, ctx.pinned[a], ctx.edges[a],
                             cu_edges=sorted({round(e, 6) for e in ctx.cu_edges[a]}))
    zfix = [v for v in zl + ctx.fixed["z"] if zbot - 1e-9 <= v <= ztop + 1e-9]
    lines["z"] = smooth_lines(merge_lines(zfix + [zbot, ztop], fz / 1.6, ctx.pinned["z"]), coarse)
    for a in "xyz":
        csx.add_lines(a, lines[a])
    _barrels_on_lines(csx, posts, lines, fine)

    # ports: a 50 ohm end one cell in from each feed's end, the probes
    csx.fdtd["NumberOfTimesteps"] = record_steps(lines, f_max, stack.er_max())
    where = {"ports": [], "loose": list(loose.values()), "excite": excite, "region": list(region),
             "fine": fine, "feed_len": feed_len, "floor": floor,
             "mesh": [len(lines["x"]), len(lines["y"]), len(lines["z"])],
             "cells": len(lines["x"]) * len(lines["y"]) * len(lines["z"])}
    for k, p in enumerate(ports):
        al = lines["xy"[p.axis]]
        tl = lines["xy"[1 - p.axis]]
        zsig, zref = stack.z[p.layer], stack.z[p.ref]
        e, s = p.plane, p.sign
        end = em._snap(al, e + s * (feed_len - dfeed))

        def pt(along, acr, z):
            return (along, acr, z) if p.axis == 0 else (acr, along, z)
        pa, pb = pt(end, p.lo, min(zsig, zref)), pt(end, p.hi, max(zsig, zref))
        if k == excite:
            v = [0, 0, -1 if zsig > zref else 1]
            csx.box(csx.excitation(f"src{k}", v), pa, pb, prio=5)
        csx.box(csx.lumped(f"port{k}", 2, ZREF), pa, pb, prio=5)
        # the voltage at the end's own terminals (`terminal_s`): a probe on each
        # line across it, weighted by the width of sheet that line stands for
        tls = sorted(tl)
        on = [i for i, q in enumerate(tls) if p.lo - 1e-6 <= q <= p.hi + 1e-6]
        share = [(tls[min(i + 1, len(tls) - 1)] - tls[max(i - 1, 0)]) / 2 for i in on]
        for j, i in enumerate(on):
            csx.probe(f"p{k}t{j}", 0, (1.0 if zsig > zref else -1.0) * share[j] / sum(share))
            csx.box(f"p{k}t{j}", pt(end, tls[i], min(zsig, zref)), pt(end, tls[i], max(zsig, zref)))
        # voltage probes on three feed lines `span` cells apart around the
        # feed's middle; current probes on the dual lines between them
        feed_ls = [q for q in al if (q - e) * s > 3 * dfeed and (e + s * (feed_len - 3 * dfeed) - q) * s > 0]
        feed_ls.sort(key=lambda q: (q - e) * s)
        mid = len(feed_ls) // 2
        span = max(1, min(len(feed_ls) // 6, mid - 1)) | 1
        u = [feed_ls[mid - span], feed_ls[mid], feed_ls[mid + span]]
        steps = [b - a for a, b in zip(sorted(al), sorted(al)[1:])
                 if min(u) - 1e-9 <= a and b <= max(u) + 1e-9]
        if max(steps) - min(steps) > 1e-5:
            raise ValueError(f"port {k}: feed mesh is not uniform where the probes sit: {u} {steps}")
        dist = [abs(q - e) for q in u]
        uz0, uz1 = sorted((zsig, zref))
        voltage = {}
        if k in opposite:
            zother = stack.z[opposite[k]]
            # Inverse capacitance per area, omitting the common vacuum factor.
            def thickness(zplane):
                lo, hi = sorted((zsig, zplane))
                return sum(max(0, min(b, hi) - max(a, lo)) / er for a, b, er in stack.slabs)

            dr, do = thickness(zref), thickness(zother)
            voltage = {"other_ref": opposite[k], "other_weight": dr / (dr + do)}
        for j, q in enumerate(u):
            csx.probe(f"p{k}u{j}", 0, 1.0 if zsig > zref else -1.0)
            csx.box(f"p{k}u{j}", pt(q, p.across, uz0), pt(q, p.across, uz1))
            if k in opposite:
                csx.probe(f"p{k}v{j}", 0, 1.0 if zsig > zother else -1.0)
                csx.box(f"p{k}v{j}", pt(q, p.across, min(zsig, zother)), pt(q, p.across, max(zsig, zother)))
        # the loop around the strip: half a cell outside each edge, half a
        # cell above and below the sheet
        ia = max(q for q in tl if q <= p.lo + 1e-9)
        ib = min(q for q in tl if q >= p.hi - 1e-9)
        lo_d = ia - (ia - max(q for q in tl if q < ia - 1e-9)) / 2
        hi_d = ib + (min(q for q in tl if q > ib + 1e-9) - ib) / 2
        zl_ = lines["z"]
        jz = min(range(len(zl_)), key=lambda i: abs(zl_[i] - zsig))
        z_lo = zl_[jz] - (zl_[jz] - zl_[jz - 1]) / 2
        z_hi = zl_[jz] + (zl_[jz + 1] - zl_[jz]) / 2
        ipos = [(u[0] + u[1]) / 2, (u[1] + u[2]) / 2]
        for j, q in enumerate(ipos):
            csx.probe(f"p{k}i{j}", 1)
            csx.box(f"p{k}i{j}", pt(q, lo_d, z_lo), pt(q, hi_d, z_hi))
        where["ports"].append({"x": p.x, "y": p.y, "dir": p.dir, "layer": p.layer, "ref": p.ref,
                               "net": p.net, "w": p.w, "dist": dist, "terminal_probes": len(on),
                               "h": round(stack.gap(p.layer, p.ref), 6),
                               "er": round(stack.er_between(p.layer, p.ref), 4),
                               **voltage, **_feed_section(stack, p)})
    return csx, where


# ================================================================ readers

def read_feed(sim: Path, k: int, freqs, port=None) -> tuple[list, list]:
    """Combine strip-to-plane voltages by capacitance to reject plane-pair pickup."""
    def read(kind, j):
        return em.dft(*em.read_probe(sim / f"p{k}{kind}{j}"), freqs)

    us = [read("u", j) for j in range(3)]
    w = (port or {}).get("other_weight", 0)
    if w:
        us = [[(1 - w) * a + w * b for a, b in zip(u, read("v", j))] for j, u in enumerate(us)]
    return us, [read("i", j) for j in range(2)]


def read_terminal(sim: Path, where: dict, k: int, freqs):
    """The voltage across port k's own 50 ohm end, or None where the run has no
    probes on it (a deck written before it had them)."""
    n = where["ports"][k].get("terminal_probes", 0)
    if not n or not all((sim / f"p{k}t{j}").exists() for j in range(n)):
        return None
    return [sum(v) for v in zip(*(em.dft(*em.read_probe(sim / f"p{k}t{j}"), freqs) for j in range(n)))]


def terminal_s(volts, S):
    """The transmission terms of S (per frequency, n x n) as the ports' own
    terminals have them, its diagonal zero, to read reciprocity from.

    volts[e][k]: the voltage across port k's 50 ohm end with port e driven. The
    ends are part of the solved structure, so between them a reciprocal solve
    is reciprocal whatever the feeds do: volts[a][b] / K_a = volts[b][a] / K_b,
    K_e a real constant, the strength of port e's source in its cells. The K
    are fitted over all pairs and the band. The size of each term is S's own, so a
    miss here is on the scale of S's. It says nothing about match or loss."""
    import numpy as np
    v, S = np.asarray(volts, dtype=complex), np.asarray(S, dtype=complex)
    n = len(v)
    own = np.abs(v[range(n), range(n)])
    v = v / np.maximum(own.mean(axis=0), 1e-300)    # the pulse's spectrum
    eye = np.eye(n)
    # A pair that barely couples says little about its K: the weak rows hold it
    # near its own terminal's level.
    rows, rhs = list(1e-3 * eye), list(1e-3 * np.log(np.abs(v[range(n), range(n)]).mean(axis=1)))
    for a in range(n):
        for b in range(a + 1, n):
            x, y = v[a, b], v[b, a]
            c = abs((x * y.conj()).real.sum()) / max((np.abs(y) ** 2).sum(), 1e-300)
            w = (np.abs(x) * np.abs(y)).sum() if c > 0 else 0.0
            rows.append(w * (eye[a] - eye[b]))
            rhs.append(w * np.log(c) if c > 0 else 0.0)
    K = np.exp(np.linalg.lstsq(np.array(rows), np.array(rhs), rcond=None)[0])
    out = np.zeros_like(S)
    for a in range(n):
        for b in range(a + 1, n):
            x, y = v[a, b] / K[a], v[b, a] / K[b]
            size = (np.abs(S[:, b, a]) + np.abs(S[:, a, b])) / 2
            scale = size / np.maximum((np.abs(x) + np.abs(y)) / 2, 1e-300)
            out[:, b, a], out[:, a, b] = x * scale, y * scale
    return out


def reciprocity(volts, S, loose=()) -> dict | None:
    """P370 reciprocity (%) of S as read on the feed strips and of the solve at
    the ports' own terminals, the worst |S_ij - S_ji| of each, and where a miss
    `sparam.check` fails comes from: `source` "reading" (the terminals agree, so
    the solve is sound and V and I on the strips miss power that passes beside
    them) or "solve". None without every port driven and its terminal read."""
    import numpy as np

    from . import sparam
    S = np.asarray(S, dtype=complex)
    n = S.shape[1]
    if n < 2 or len(volts) != n or any(v is None for row in volts for v in row):
        return None

    def read(s):
        return (sparam.p370_metrics(s)["reciprocity"], float(np.abs(s - s.transpose(0, 2, 1)).max()))
    need = next(v for v, name in sparam.LEVELS_PR if name == "acceptable")
    tol = sparam.DEFAULT_TOLS["reciprocity_tol"]
    (strips, worst), (ends, worst_ends) = read(S), read(terminal_s(volts, S))
    out = {"strips": round(float(strips), 4), "terminals": round(float(ends), 4),
           "worst_strips": round(worst, 6), "worst_terminals": round(worst_ends, 6), "source": None}
    if strips > need and worst <= tol:
        return out
    said = (f"reciprocity is {strips:.2f}% read on the feed strips and {ends:.2f}% at the ports' own terminals "
            f"(worst |S_ij - S_ji| {worst:.4f} and {worst_ends:.4f}): ")
    if ends > need and worst_ends <= tol and worst_ends < worst / 2:
        out["source"] = "reading"
        out["message"] = said + ("the solve is sound, and V and I on the strips miss power that passes beside "
                                 "them. S is off by about that much")
        if loose:
            out["message"] += ". Give a port to " + loose_text(loose)
    else:
        out["source"] = "solve"
        out["message"] = said + ("the reading does not explain it, so look at the solve (the record's length, "
                                 "the mesh)")
    return out


def loose_text(loose) -> str:
    """The strips beside the feeds that have no port, nearest first."""
    return "; ".join(f"{s['net'] or 'no net'} ({s['w']:g} mm on {s['layer']} at {s['x']:g},{s['y']:g}, "
                     f"{s['gap']:g} mm from port {s['port']})" for s in sorted(loose, key=lambda s: s["gap"]))


def _feed_weight(read):
    """Per frequency, the smallest term fit_feed's ratios divide by."""
    import numpy as np
    us, ii = read
    u1, u2, u3 = (np.asarray(v) for v in us)
    i1, i2 = (np.asarray(v) for v in ii)
    return np.minimum.reduce([np.abs(u2), np.abs(u1 - u3), ZREF * np.abs(i1 - i2), ZREF * np.abs(i1 + i2)])


def fit_feed(reads, dist, freqs, f_max: float, deg: int = FEED_FIT_DEG, *,
             er: float | None = None, z0: float | None = None) -> dict:
    """One port's feed as a line: Z(f) and eps_eff(f) over the band, from the
    probes of every run (`reads`: read_feed's per run), for `feed_vi`.

    The telegrapher ratios give Z and gamma at each frequency, but a feed is
    only that line where its probes see a wave well above whatever else is
    there. On the far side of a notch, or at a standing-wave null, the ratios
    divide noise by noise: an rf-kit stub read 3.30 for a 3.65 eps_eff, 58 ohm
    for 51, and a real gamma of 1.3 Np/m on a lossless line, and moving V and I
    back to the plane through those read as sigma_max 1.006. A uniform lossless
    line's Z and eps_eff are smooth in f and its gamma has no real part, so
    they are fitted across the band, each frequency weighted by the smallest
    term its ratios divide by.

    The polynomial is only read between the first and last frequency that
    carried the line (final weight at least FEED_SIGNAL of its peak; never
    under f_max/8, where the pulse has little energy) and holds its end values
    outside, where a polynomial runs away: a via fitted a negative eps_eff
    (#1648). A line that leaves 1 <= eps_eff <= 1.05 er or z0/2 <= Z <= 2 z0
    is refitted one degree lower, and at degree 0 clipped. `er` is the largest
    permittivity the line's field sees, `z0` the drawn cross-section's
    impedance; without one, that bound is off."""
    import numpy as np
    f = np.asarray(freqs, dtype=float)
    d = (dist[2] - dist[0]) * 1e-3 / 2
    fz, fe, fw, fx = [], [], [], []
    for us, ii in reads:
        u1, u2, u3 = (np.asarray(v) for v in us)
        i1, i2 = (np.asarray(v) for v in ii)
        with np.errstate(divide="ignore", invalid="ignore"):
            z = np.sqrt(u2 * (u1 - u3) / (i1 * i1 - i2 * i2))
            g = 2 * np.arcsinh(np.sqrt((u1 - u3) * (i1 - i2) / ((i1 + i2) * u2)) / 2) / d
        fz.append(np.abs(z.real))
        fe.append((np.abs(g.imag) * C0 / (2 * np.pi * f)) ** 2)
        fw.append(_feed_weight((us, ii)))
        fx.append(f / f_max)
    x, z, e, w0 = (np.concatenate(v) for v in (fx, fz, fe, fw))
    ok = np.isfinite(z) & np.isfinite(e) & (x >= 1 / 8)
    w0 = np.where(ok, w0, 0.0)
    z, e = np.where(ok, z, 0.0), np.where(ok, e, 0.0)
    lo_z, hi_z = (z0 / 2, 2 * z0) if z0 else (0.0, np.inf)
    hi_e = 1.05 * er if er else np.inf
    for n in range(deg, -1, -1):
        w = w0 / w0.max()
        for _ in range(FEED_FIT_PASSES):   # what is far from the line isn't the line
            pz, pe = np.polyfit(x, z, n, w=w), np.polyfit(x, e, n, w=w)
            vz, ve = np.polyval(pz, x), np.polyval(pe, x)
            rz, re_ = np.abs(z - vz), np.abs(e - ve)
            w = w0 / w0.max() * ((rz <= np.maximum(3 * np.median(rz[ok]), FEED_KEEP[0] * np.abs(vz)) + 1e-9)
                                 & (re_ <= np.maximum(3 * np.median(re_[ok]), FEED_KEEP[1] * np.abs(ve)) + 1e-9))
        carried = x[ok & (w >= FEED_SIGNAL * w.max())]
        xh = np.clip(f / f_max, carried.min(), carried.max())
        hz, he = np.polyval(pz, xh), np.polyval(pe, xh)
        if np.all((hz >= lo_z) & (hz <= hi_z) & (he >= 1.0) & (he <= hi_e)):
            break
    hz, he = np.clip(hz, lo_z, hi_z), np.clip(he, 1.0, hi_e)
    return {"z": hz.tolist(), "eps_eff": he.tolist(),
            "z_rms": float(np.sqrt(np.average((z - np.polyval(pz, x)) ** 2, weights=w))),
            "eps_rms": float(np.sqrt(np.average((e - np.polyval(pe, x)) ** 2, weights=w)))}


def feed_bounds(ports) -> list[dict]:
    """fit_feed's er and z0 per port of a deck's `where` (absent: no bound)."""
    return [{"er": p.get("er_max", p.get("er")), "z0": p.get("z0")} for p in ports]


def feed_lines(reads: dict, dists, freqs, f_max: float, symmetric: bool = False,
               bounds: list[dict] | None = None) -> list[dict]:
    """Each port's line from `reads` ({excited port: read_feed per port}).

    A driven feed carries a standing wave, and its large terms near a stopband
    pull the fit: on rf-kit F5, openEMS's driven feed fitted 52.1 ohm at 0.6 GHz
    against 51.4 undriven, and Palace's 41 against 50. So a port's line comes
    from the runs that don't drive it, but only where they carry the line over
    most of the band: the far feed of a filter or an isolated port is noise or
    a sliver, and a cubic through that says nothing about the rest, so there
    every run's probes go in. A mirror 2-port excited once has one line, and
    port 0's undriven read is its mirror's (two different lines read sigma_max
    1.003 on F5, one 1.0006)."""
    n = len(dists)
    mirror = symmetric and n == 2 and len(reads) == 1
    lines = []
    for k in range(n):
        driven = [r[k] for e, r in reads.items() if e == k]
        quiet = [r[k] for e, r in reads.items() if e != k]
        if mirror:
            quiet = [r[1 - e] for e, r in reads.items()]
            driven = [r[e] for e, r in reads.items()]
        lines.append(_fit_quiet_first(quiet, driven, dists[k], freqs, f_max,
                                      bounds[k] if bounds else {}))
    return lines


def _fit_quiet_first(quiet, driven, dist, freqs, f_max, bound) -> dict:
    """feed_lines' rule: the undriven reads alone when they carry the line
    over FEED_COVER of the band, else every read."""
    import numpy as np
    band = np.asarray(freqs, dtype=float) / f_max >= 1 / 8
    peak = max(float(_feed_weight(r)[band].max(initial=0.0)) for r in quiet + driven)
    cover = (np.mean(np.max([_feed_weight(r)[band] for r in quiet], axis=0) >= FEED_SIGNAL * peak)
             if quiet else 0.0)
    use = quiet if cover >= FEED_COVER else quiet + driven
    return fit_feed(use, dist, freqs, f_max, **bound)


def pair_modes(read_a, read_b) -> tuple:
    """(even, odd) probe reads of two coupled feeds from each feed's own:
    even = (a + b) / 2, odd = (a - b) / 2, voltages and currents alike.

    Two feeds side by side are not two lines. Driving one launches the
    pair's even and odd modes, which differ in Z and speed, and a one-line fit
    of either feed reads a blend that changes with what drives it. On a
    0.27/0.20 mm bare pair over 0.24 mm (odd 54 ohm eps 2.43, even 79 ohm
    3.00 by field solve) the two feeds of one mirror pair fitted 67.7 ohm /
    3.18 and 71.1 ohm / 2.89, and the 2-port's SDD11 read 3 to 7 dB worse in
    band than the same probes read in modes. Each mode alone is one line."""
    import numpy as np
    (ua, ia), (ub, ib) = read_a, read_b
    return tuple(([(np.asarray(x) + sg * np.asarray(y)) / 2 for x, y in zip(ua, ub)],
                  [(np.asarray(x) + sg * np.asarray(y)) / 2 for x, y in zip(ia, ib)])
                 for sg in (1, -1))


def pair_lines(reads: dict, pairs, dists, freqs, f_max: float, bounds: list[dict] | None = None) -> dict:
    """{(a, b): (even line, odd line)} for each coupled pair of ports, by
    feed_lines' rule: from the runs that drive neither feed when they carry
    the modes, else from every run. The pair's feeds must share dist."""
    out = {}
    for a, b in pairs:
        if list(dists[a]) != list(dists[b]):
            raise ValueError(f"pair ({a}, {b}): the feeds' probes differ ({dists[a]} vs {dists[b]})")
        bound = dict(bounds[a]) if bounds else {}
        modes = {e: pair_modes(r[a], r[b]) for e, r in reads.items()}
        out[(a, b)] = tuple(
            _fit_quiet_first([m[j] for e, m in modes.items() if e not in (a, b)],
                             [m[j] for e, m in modes.items() if e in (a, b)],
                             dists[a], freqs, f_max, bound)
            for j in (0, 1))
    return out


def _check_pairs(pairs, n: int, symmetric: bool) -> list[tuple[int, int]]:
    pairs = [tuple(int(k) for k in p) for p in pairs]
    paired = [k for p in pairs for k in p]
    if any(len(p) != 2 for p in pairs) or len(set(paired)) != len(paired) \
            or any(not 0 <= k < n for k in paired):
        raise ValueError(f"pairs {pairs}: two ports each, each port in at most one pair, of the {n} ports")
    if pairs and symmetric:
        raise ValueError("pairs read each mode from the runs; a mirror excited once has no pair rule")
    return pairs


def pair_vi(read_a, read_b, dist, freqs, even: dict, odd: dict) -> tuple[list[dict], list[dict]]:
    """feed_vi for two coupled feeds: each mode moved to the plane on its own
    line, then V and I of each feed back from the modes (a = e + o, b = e - o)."""
    ev, od = pair_modes(read_a, read_b)
    ve, vo = feed_vi(ev, dist, freqs, even), feed_vi(od, dist, freqs, odd)
    return ([{"v": x["v"] + y["v"], "i": x["i"] + y["i"]} for x, y in zip(ve, vo)],
            [{"v": x["v"] - y["v"], "i": x["i"] - y["i"]} for x, y in zip(ve, vo)])


def feed_vi(read, dist, freqs, line: dict) -> list[dict]:
    """V and I (into the circuit) at the port's plane, from one run's probes
    on a feed that `fit_feed` has named: (a, b) by least squares over all
    five probes. The current probes' sign is read from the probes, which takes
    dist rising out from the plane: backwards, every term still fits nearly as
    well, since the voltages barely see which way a wave runs over a short
    span, and a launch's coax port read that way for 10 mm of false line and a
    |S21/S12| of .98."""
    import numpy as np
    if dist[0] >= dist[2]:
        raise ValueError(f"feed_vi: dist must rise out from the plane, got {dist}")
    us, ii = read
    s = [q * 1e-3 for q in dist]
    si = [(s[0] + s[1]) / 2, (s[1] + s[2]) / 2]
    u = [np.asarray(v) for v in us]
    i = [np.asarray(v) for v in ii]
    with np.errstate(divide="ignore", invalid="ignore"):
        q = ((u[0] - u[2]) / (i[0] + i[1])).imag
    sg = -1.0 if np.nanmedian(q) > 0 else 1.0     # + j beta d Z on a current going out
    out = []
    for n, f in enumerate(freqs):
        alpha = line["alpha"][n] if line.get("alpha") is not None else 0.0
        g = complex(alpha, 2 * math.pi * f * math.sqrt(line["eps_eff"][n]) / C0)
        z = line["z"][n]
        A = [[cmath.exp(g * q), cmath.exp(-g * q)] for q in s]
        A += [[sg * ZREF / z * cmath.exp(g * q), -sg * ZREF / z * cmath.exp(-g * q)] for q in si]
        y = [u[0][n], u[1][n], u[2][n], ZREF * i[0][n], ZREF * i[1][n]]
        (a, b), *_ = np.linalg.lstsq(np.array(A), np.array(y), rcond=None)
        out.append({"v": complex(a + b), "i": complex((a - b) / z), "z": complex(z), "gamma": g})
    return out


def port_vi(sim: Path, where: dict, k: int, freqs) -> list[dict]:
    """V and I (into the circuit) at port k's plane, and the feed's own Z
    and gamma, per frequency. With s the distance out from the plane,
    V(s) = a e^(gamma s) + b e^(-gamma s) and I = (a e^(gamma s) - b
    e^(-gamma s)) / Z. On a uniform line, with t = 2 sinh(gamma d / 2),
    (u1 - u3) / (i1 + i2) = t Z and (i1 - i2) / u2 = t / Z, so Z is the
    square root of their ratio (emsolve's microstrip_z0_from_probes) and t
    of their product; (a, b) from the three voltages. Not cosh(gamma d) =
    (u1 + u3) / (2 u2): that is a second difference, so it multiplies the
    probes' noise by 1 / (beta d)^2 (about 1000 at 600 MHz over 1.5 mm, and
    a -130 dB tail then read as sigma_max 1.002 on a lossless thru, #585)
    where this multiplies it by 1 / (beta d)."""
    import numpy as np
    us, ii = read_feed(sim, k, freqs, where["ports"][k])
    s = [d * 1e-3 for d in where["ports"][k]["dist"]]
    d = (s[2] - s[0]) / 2
    out = []
    for n in range(len(freqs)):
        u1, u2, u3 = (us[j][n] for j in range(3))
        i1, i2 = ii[0][n], ii[1][n]
        z = cmath.sqrt(u2 * (u1 - u3) / (i1 * i1 - i2 * i2))
        if z.real < 0:
            z = -z
        g = 2 * cmath.asinh(cmath.sqrt((u1 - u3) * (i1 - i2) / ((i1 + i2) * u2)) / 2) / d
        if g.imag < 0:
            g = -g
        A = np.array([[cmath.exp(g * sj), cmath.exp(-g * sj)] for sj in s])
        (a, b), *_ = np.linalg.lstsq(A, np.array([u1, u2, u3]), rcond=None)
        out.append({"v": complex(a + b), "i": complex((a - b) / z), "z": z, "gamma": g})
    return out


def record_tail(sim: Path, where: dict) -> float:
    """The largest voltage on any port's probes in the record's last tenth,
    over the largest anywhere in it."""
    import numpy as np
    peak = tail = 0.0
    for k in range(len(where["ports"])):
        for j in range(3):
            v = np.abs(em.read_probe(sim / f"p{k}u{j}")[1])
            peak = max(peak, float(v.max()))
            tail = max(tail, float(v[-max(1, v.size // 10):].max()))
    return tail / peak if peak else 0.0


def waves(sim: Path, where: dict, freqs, zref: float = ZREF) -> list[list[tuple[complex, complex]]]:
    """[(a, b) per port] per frequency: the 50 ohm waves at each port's
    plane, a = (V + Zref I)/2 going in, b = (V - Zref I)/2 coming out."""
    vi = [port_vi(sim, where, k, freqs) for k in range(len(where["ports"]))]
    return [[((r[n]["v"] + zref * r[n]["i"]) / 2, (r[n]["v"] - zref * r[n]["i"]) / 2) for r in vi]
            for n in range(len(freqs))]


def sparams(runs: dict, n: int, symmetric: bool = False) -> list[list[list[complex]]]:
    """S per frequency from the waves of each run ({excite: waves(...)}).
    With every port excited, S = B A^-1 (exact whatever the 50 ohm ends
    reflect). A 2-port excited once and symmetric=True (a mirror-symmetric
    reciprocal circuit: S22 = S11, S12 = S21) solves b1 = S11 a1 + S21 a2,
    b2 = S21 a1 + S11 a2."""
    import numpy as np
    nf = len(next(iter(runs.values())))
    out = []
    for m in range(nf):
        if len(runs) == n:
            A = np.array([[runs[e][m][k][0] for e in range(n)] for k in range(n)])
            B = np.array([[runs[e][m][k][1] for e in range(n)] for k in range(n)])
            out.append(np.asarray(B @ np.linalg.inv(A)).tolist())
        elif n == 2 and symmetric and len(runs) == 1:
            (a1, b1), (a2, b2) = next(iter(runs.values()))[m]
            s11, s21 = np.linalg.solve(np.array([[a1, a2], [a2, a1]]), np.array([b1, b2]))
            out.append([[complex(s11), complex(s21)], [complex(s21), complex(s11)]])
        elif n == 1:
            (a1, b1), = next(iter(runs.values()))[m]
            out.append([[b1 / a1]])
        else:
            raise ValueError(f"{len(runs)} run(s) for {n} ports: excite every port, "
                             "or a 2-port once with symmetric=True")
    return out


def touchstone(freqs, S, comments=()) -> str:
    """Touchstone v1 (Hz S RI R 50) from full S matrices per frequency."""
    n = len(S[0])
    lines = [f"! {c}" for c in comments] + ["# Hz S RI R 50"]
    order = ([(0, 0), (1, 0), (0, 1), (1, 1)] if n == 2
             else [(i, j) for i in range(n) for j in range(n)])
    for f, s in zip(freqs, S):
        row = [f"{f:.6e}"]
        for i, j in order:
            v = complex(s[i][j])
            row += [f"{v.real:.6e}", f"{v.imag:.6e}"]
        lines.append(" ".join(row))
    return "\n".join(lines) + "\n"


# ================================================================ run

def run_until_quiet(csx, where: dict, work: Path, limit: int) -> float:
    """Run the deck, doubling its record until the probes rang down (TAIL_MAX)
    or it is `limit` steps long. Returns the record's tail."""
    from . import solvers
    while True:
        (work / "deck.xml").write_text(csx.xml())
        r = solvers.run("openems", ["deck.xml"], cwd=work, timeout=4 * 3600)
        if not (work / "p0u0").exists():
            raise solvers.SolverError(f"openEMS wrote no probes: {(r.stdout + r.stderr)[-400:]}")
        tail = record_tail(work, where)
        steps = csx.fdtd["NumberOfTimesteps"]
        if tail <= TAIL_MAX or steps >= limit:
            return tail
        csx.fdtd["NumberOfTimesteps"] = min(limit, 2 * steps)


def study(geo: dict, ports, f_max: float, f_min: float | None = None, points: int = 201,
          symmetric: bool = False, excites=None, keep=None, run=None, feed_alpha=None,
          pairs=(), steps_max: int | None = None, **kw) -> dict:
    """extract'ed geometry -> openEMS run(s) -> S. run(csx, where, work)
    is the runner (default lib/solvers openEMS); keep=DIR keeps each run.
    pairs: (a, b) port indices whose feeds run side by side as a coupled
    pair; their feeds are read as even and odd modes (pair_modes), not as
    two lines. Single-ended S as before, now true for the pair.
    feed_alpha(ports, freqs) -> each port's alpha (Np/m per frequency) for a
    lossy deck: the feed fit holds gamma imaginary, so without it each feed's
    length between plane and probes stays in S as extra loss (#553).
    steps_max: where the record stops growing (default STEPS_MAX). A run still
    ringing there is marked rang_down False: its S carries the cut as a ripple
    that can read as gain."""
    import tempfile
    import time
    n = len(ports)
    excites = excites if excites is not None else ([0] if (symmetric and n == 2) or n == 1
                                                   else list(range(n)))
    f_min = f_min or f_max / 20
    freqs = [f_min + (f_max - f_min) * i / (points - 1) for i in range(points)]
    runs, info, where, reads, volts = {}, [], None, {}, {}
    for e in excites:
        csx, where = deck(geo, ports, f_max, e, **kw)
        ctx = tempfile.TemporaryDirectory(prefix="hwde-emboard-") if not keep else None
        work = Path(keep) / f"port{e}" if keep else Path(ctx.name)
        work.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        if run:
            (work / "deck.xml").write_text(csx.xml())
            run(csx, where, work)
            tail = None
        else:
            tail = run_until_quiet(csx, where, work, steps_max or STEPS_MAX)
        reads[e] = [read_feed(work, k, freqs, where["ports"][k]) for k in range(n)]
        volts[e] = [read_terminal(work, where, k, freqs) for k in range(n)]
        info.append({"excite": e, "cells": where["cells"], "mesh": where["mesh"],
                     "steps": csx.fdtd["NumberOfTimesteps"], "tail": tail,
                     "rang_down": tail is None or tail <= TAIL_MAX,
                     "seconds": round(time.time() - t0, 1)})
        if ctx:
            ctx.cleanup()
    lines = feed_lines(reads, [p["dist"] for p in where["ports"]], freqs, f_max, symmetric,
                       feed_bounds(where["ports"]))
    if feed_alpha:
        for ln, a in zip(lines, feed_alpha(where["ports"], freqs)):
            ln["alpha"] = [float(v) for v in a]
    pairs = _check_pairs(pairs, n, symmetric)
    modal = pair_lines(reads, pairs, [p["dist"] for p in where["ports"]], freqs, f_max,
                       feed_bounds(where["ports"]))
    vi = {e: [feed_vi(reads[e][k], where["ports"][k]["dist"], freqs, lines[k]) for k in range(n)]
          for e in excites}
    for (a, b), (even, odd) in modal.items():
        if feed_alpha:   # each mode's alpha: the pair's own, as a feed's
            even["alpha"] = odd["alpha"] = lines[a].get("alpha")
        for e in excites:
            vi[e][a], vi[e][b] = pair_vi(reads[e][a], reads[e][b], where["ports"][a]["dist"],
                                         freqs, even, odd)
    runs = {e: [[((vi[e][k][m]["v"] + ZREF * vi[e][k][m]["i"]) / 2,
                  (vi[e][k][m]["v"] - ZREF * vi[e][k][m]["i"]) / 2) for k in range(n)]
                for m in range(len(freqs))] for e in excites}
    mid = min(range(len(freqs)), key=lambda m: abs(freqs[m] - f_max / 2))
    for r in info:
        r["z_feed"] = [round(ln["z"][mid], 2) for ln in lines]
        r["eps_eff_feed"] = [round(ln["eps_eff"][mid], 3) for ln in lines]
        if modal:
            r["pairs"] = [{"ports": list(p), "z_even": round(ev["z"][mid], 2), "z_odd": round(od["z"][mid], 2),
                           "eps_eff_even": round(ev["eps_eff"][mid], 3),
                           "eps_eff_odd": round(od["eps_eff"][mid], 3)} for p, (ev, od) in modal.items()]
            # z_feed stays each feed's single-line fit (the Palace cross-check compares
            # those); a paired port's S comes from its pair's modes, not from it.
            r["z_feed_unused"] = sorted(k for p in modal for k in p)
    S = sparams(runs, n, symmetric)
    return {"freqs": freqs, "S": S, "ports": where["ports"], "runs": info,
            "region": where["region"], "fine": where["fine"], "floor": where["floor"],
            "loose": where["loose"],
            "reciprocity": reciprocity([volts[e] for e in sorted(volts)], S, where["loose"]),
            "feeds": [{"z_rms": round(ln["z_rms"], 3), "eps_rms": round(ln["eps_rms"], 4)}
                      for ln in lines]}

# ================================================================ drawn and built

Z_DIFF_MAX = 5.0        # %, drawn against built, before as_built warns


def as_built(geo: dict, ports, stackup, pairs=(), openings=None) -> list[dict]:
    """The impedance of each port's line twice from the 2D field solver: as the
    deck draws it (zero-thickness copper, no mask) and as the board is built
    (the stackup's copper, and impedance.JLC_MASK, the coating the design
    rules' widths are solved with, on an outer layer).

    ports: the study's `ports`; stackup: geom's. pairs: (a, b) port indices
    solved as one odd-mode pair. openings: {outer layer: mask opening}; a line
    inside one is built bare. One row per line: `ports`, `kind`, `z_drawn`,
    `z_built`, `diff_pct`, `z_ref` (the impedance in the deck that stands for
    50 ohm, or 100 ohm of a pair, on the board), `mask`, and `warning` or
    `note`. An outer line whose stackup names no mask has z_built None."""
    paired = {k: tuple(p) for p in pairs for k in p}
    rows = []
    for k, p in enumerate(ports):
        both = paired.get(k, (k,))
        if k != both[0]:
            continue
        try:
            rows.append(_line_twice(geo, ports, both, stackup, (openings or {}).get(p["layer"])))
        except (ValueError, RuntimeError) as e:     # never lose a finished run over this
            rows.append({"ports": list(both), "layer": p["layer"], "kind": None, "z_drawn": None,
                         "z_built": None, "diff_pct": None, "z_ref": None, "mask": None,
                         "note": f"not solved: {e}"})
    return rows


def _line_twice(geo, ports, both, stackup, opening) -> dict:
    from shapely.geometry import Point

    from . import emloss, impedance
    p, layer = ports[both[0]], ports[both[0]]["layer"]
    row = {"ports": list(both), "layer": layer, "kind": None, "z_drawn": None, "z_built": None,
           "diff_pct": None, "z_ref": None, "mask": None}
    w, gap, key = p["w"], None, "z0"
    if len(both) == 2:
        q, across = ports[both[1]], "y" if p["dir"][1] == "x" else "x"
        gap = abs(p[across] - q[across]) - (p["w"] + q["w"]) / 2
        if (q["layer"], q["dir"]) != (layer, p["dir"]) or gap <= 0:
            return {**row, "note": "not solved: the pair's two ports are not side by side on one layer"}
        w, key = (p["w"] + q["w"]) / 2, "zdiff"
    t0, t = 1e-4, stackup.copper_thickness.get(layer, 0.035)
    notes = []

    if stackup.is_outer(layer):
        cu = {**geo, "copper": [c for c in geo["copper"] if c["net"] not in {q["net"] for q in ports}]}
        g = min((v for v in (emloss.gap_at_port(cu, ports[k], max(5 * w, 5 * p["h"])) for k in both)
                 if v is not None), default=None)
        if g is not None and g >= 3 * p["h"]:
            g = None
        if g is not None and gap is not None:
            notes.append(f"the coplanar ground {g:.3f} mm away is left out of both figures")
            g = None
        row["kind"] = "microstrip pair" if gap else "cpwg" if g else "microstrip"

        def z(thick, mask):
            if g:
                return impedance.field_cpwg(w, g, p["h"], thick, p["er"], mask=mask)[key]
            return impedance.field_microstrip(w, p["h"], thick, p["er"], gap, mask)[key]
        drawn = z(t0, None)
        d = 0.02 * (1 if p["dir"][0] == "-" else -1)
        at = Point(p["x"] + d, p["y"]) if p["dir"][1] == "x" else Point(p["x"], p["y"] + d)
        if layer not in stackup.masked:
            return {**row, "z_drawn": round(drawn, 2),
                    "note": "; ".join(["built not solved: the board's stackup names no solder mask on "
                                       + layer] + notes)}
        bare = opening is not None and opening.intersects(at)
        row["mask"] = "open over the line" if bare else "JLC coating"
        built = z(t, None if bare else impedance.JLC_MASK)
    else:
        above, below = stackup.adjacent(layer)
        have = {c["layer"] for c in geo["copper"]}
        if not {above, below} <= have:
            return {**row, "note": "not solved: an inner line with copper on one side only"}
        row["kind"], row["mask"] = "stripline pair" if gap else "stripline", "none on an inner layer"
        (hb, eb), (hf, ef) = impedance.stripline_sides(stackup.side(layer, above), stackup.side(layer, below))
        drawn, built = (impedance.field_stripline(w, hb, hf, v, eb, ef, gap)[key] for v in (t0, t))
    diff = 100 * (drawn / built - 1)
    row.update(z_drawn=round(drawn, 2), z_built=round(built, 2), diff_pct=round(diff, 1),
               z_ref=round((2 if gap else 1) * ZREF * drawn / built, 2))
    if abs(diff) > Z_DIFF_MAX:
        row["warning"] = (f"the deck's line is {row['z_drawn']} ohm and the board's is {row['z_built']} "
                          f"({diff:+.1f} %): renormalise S to {row['z_ref']} ohm to read its match")
    if notes:
        row["note"] = "; ".join(notes)
    return row


# ================================================================ convergence

def notches(freqs, s, prominence: float = 10.0) -> list[float]:
    """Frequencies of the dips of a response (complex per frequency) at least
    `prominence` dB below the higher of the two shoulders around them."""
    db = [20 * math.log10(max(abs(v), 1e-12)) for v in s]
    out = []
    for i in range(1, len(db) - 1):
        if db[i] > db[i - 1] or db[i] >= db[i + 1]:
            continue
        left, right = db[i], db[i]
        for v in db[i - 1::-1]:
            if v < db[i]:
                break
            left = max(left, v)
        for v in db[i + 1:]:
            if v < db[i]:
                break
            right = max(right, v)
        if min(left, right) - db[i] >= prominence:
            out.append(freqs[i])
    return out


def compare(freqs, a, b, f_low: float = 0.0) -> dict:
    """How far S `a` is from S `b` (finer) over f >= f_low: the largest
    |a_ij - b_ij| (a vector difference: 0.05 is 0.4 dB or 2.9 deg on a thru,
    and it doesn't blow up on a notch's skirt the way dB and degrees do), and
    the largest shift of a transmission dip (reflection on a one-port), as a
    percentage of b's frequency. A dip that only one of them has counts as
    100 %."""
    n = len(b[0])
    idx = [m for m, f in enumerate(freqs) if f >= f_low]
    fs = [freqs[m] for m in idx]
    worst, where = 0.0, None
    for i in range(n):
        for j in range(n):
            for m in idx:
                d = abs(complex(a[m][i][j]) - complex(b[m][i][j]))
                if d > worst:
                    worst, where = d, freqs[m]
    pick = (lambda S, m: S[m][1][0]) if n > 1 else (lambda S, m: S[m][0][0])
    na = notches(fs, [pick(a, m) for m in idx])
    nb = notches(fs, [pick(b, m) for m in idx])
    shifts = []
    for f in nb:
        near = min(na, key=lambda q: abs(q - f)) if na else None
        shifts.append({"f": f, "was": near, "pct": 100.0 if near is None else abs(near - f) / f * 100})
    for f in na:
        if not nb or min(abs(f - q) for q in nb) > 0.1 * f:
            shifts.append({"f": None, "was": f, "pct": 100.0})
    return {"ds": round(worst, 5), "ds_at": where,
            "notch_pct": round(max([x["pct"] for x in shifts] or [0.0]), 4), "notches": shifts}


def study_converged(geo: dict, ports, f_max: float, f_min: float | None = None, points: int = 201,
                    refine: float = 1.0, refine_max: float = REFINE_MAX, step: float = REFINE_STEP,
                    tol: dict | None = None, keep=None, **kw) -> dict:
    """`study` on a mesh refined by `step` until two runs in a row agree within
    `tol` (CONV_TOL) or the next would pass refine_max. Returns the finest
    run with res["convergence"] = {ok, tol, steps: [...]}; each step past the
    first carries `compare` against the one before. A run costs about step^4
    of the one before it."""
    tol = {**CONV_TOL, **(tol or {})}
    steps, prev, res, r = [], None, None, refine
    while True:
        k = {"keep": str(Path(keep) / f"refine{r:g}")} if keep else {}
        res = study(geo, ports, f_max, f_min, points, refine=r, **k, **kw)
        row = {"refine": r, "cells": res["runs"][0]["cells"], "mesh": res["runs"][0]["mesh"],
               "seconds": round(sum(x["seconds"] for x in res["runs"]), 1)}
        ok = False
        if prev is not None:
            c = compare(res["freqs"], prev, res["S"], f_max / 8)
            ok = c["ds"] <= tol["ds"] and c["notch_pct"] <= tol["notch_pct"]
            row["compare"] = c
        steps.append(row)
        prev = res["S"]
        if ok or r * step > refine_max * (1 + 1e-9):
            break
        r = round(r * step, 6)
    res["convergence"] = {"ok": ok, "tol": tol, "steps": steps, "refine": r}
    return res


# ================================================================ closed forms

def line_s(freqs, z0: float, eps_eff: float, length: float, zref: float = ZREF,
           alpha_np_per_m=0.0) -> list[list[list[complex]]]:
    """S of a uniform line (Z0, eps_eff, length mm) between zref ports,
    from its ABCD matrix; alpha_np_per_m(f) adds a loss."""
    out = []
    for f in freqs:
        a = alpha_np_per_m(f) if callable(alpha_np_per_m) else alpha_np_per_m
        g = complex(a, 2 * math.pi * f * math.sqrt(eps_eff) / C0) * length * 1e-3
        A, B, C, D = cmath.cosh(g), z0 * cmath.sinh(g), cmath.sinh(g) / z0, cmath.cosh(g)
        den = A + B / zref + C * zref + D
        s11 = (A + B / zref - C * zref - D) / den
        s21 = 2 / den
        out.append([[s11, s21], [s21, s11]])
    return out


def abcd_from_s(s, zref: float = ZREF):
    s11, s12, s21, s22 = s[0][0], s[0][1], s[1][0], s[1][1]
    A = ((1 + s11) * (1 - s22) + s12 * s21) / (2 * s21)
    B = zref * ((1 + s11) * (1 + s22) - s12 * s21) / (2 * s21)
    C = ((1 - s11) * (1 - s22) - s12 * s21) / (2 * s21 * zref)
    D = ((1 - s11) * (1 + s22) + s12 * s21) / (2 * s21)
    return A, B, C, D


def line_from_s(freqs, S, length: float, zref: float = ZREF) -> list[dict]:
    """Z0 and eps_eff of a uniform line back from its measured 2-port:
    Z0 = sqrt(B/C), e^(-gamma l) = 1/(A + B/Z0), the phase unwrapped
    across the band (start low enough that the first step is under pi)."""
    out, prev = [], 0.0
    for f, s in zip(freqs, S):
        A, B, C, D = abcd_from_s(s, zref)
        z = cmath.sqrt(B / C)
        if z.real < 0:
            z = -z
        t = 1 / (A + B / z)
        ph = -cmath.phase(t)
        while ph < prev - math.pi:
            ph += 2 * math.pi
        prev = ph
        beta = ph / (length * 1e-3)
        out.append({"f": f, "z0": z.real, "eps_eff": (beta * C0 / (2 * math.pi * f)) ** 2,
                    "loss_db": -20 * math.log10(abs(t))})
    return out


def open_end_dl(w: float, h: float, eps_eff: float) -> float:
    """Open-end length extension of a microstrip (Hammerstad-Bekkadal)."""
    return 0.412 * h * (eps_eff + 0.3) * (w / h + 0.264) / ((eps_eff - 0.258) * (w / h + 0.8))


def notch_f(length: float, eps_eff: float) -> float:
    """First notch of an open quarter-wave stub length mm long."""
    return C0 / (4 * length * 1e-3 * math.sqrt(eps_eff))

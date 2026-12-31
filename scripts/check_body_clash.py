"""check_body_clash.py - the parts' 3D bodies fit together on the board
(P8 verify suite, #608).

The hit: hifi core's RCA jack has a side ear 11-16 mm above the board reaching
12 mm from its centre. Its hand-drawn courtyard stopped at 8 mm, so the
courtyard check passed while J4's ear ran 2.0 mm into banana socket J27 and
J5's ran 0.4 mm into J4. Every gate passed; the person saw it in a render.
Courtyards are 2D and only as good as whoever drew them; this reads the bodies.

Each footprint's shown models (VRML first, a STEP's .wrl twin before the STEP:
lib/modelgeom.py reads a STEP's curved faces only roughly; a .wrl that isn't
there is read from the .step or .stp of its name, `read_from_step` in the
report) are placed in board
coordinates, with z = 0 at the top face and the back side below -thickness, so
a through-hole part's pin tails meet the parts on the far side. The surfaces
are rasterised on a shared lattice of VOX_MM (coarser for a very large part,
VOX_MAX_CELLS) and closed shells are filled, so a part wholly inside another
still overlaps it. A model that isn't closed (`open_shells` in the report; a
STEP's curved faces, read roughly) is filled by scanning along each axis instead.

Findings, one per pair or part, kind:
  body_clash        error: two bodies share material at least CLASH_MM thick.
  body_contact      warning: open shells cross but share under CLASH_MM, too thin
                    to measure, over at least 1 mm.
  body_tight        warning: two bodies both taller than TALL_MM stand under
                    TIGHT_MM apart. Through-hole parts lean as they're soldered
                    and a jack that touches its neighbour takes plug force.
  body_past_courtyard  warning: the model's silhouette above its seat stands
                    more than COURTYARD_SLACK_MM outside its own courtyard. This
                    is the cause, and placement can't see it. A connector's
                    overhang past the board edge doesn't count: that's its mouth.
  body_over_hole    error: a body stands in a mounting hole's screw column
                    (the drill's width at any height, a screw head's width up
                    to HEAD_HEIGHT_MM).
  body_off_board    warning: a part that isn't a connector has a body past the
                    outline by more than OFF_BOARD_MM. Parts meant to overhang
                    are exempt by class (an IR receiver, an ESP32 module with
                    its antenna end: EDGE_PART, matched on the footprint name or
                    value) or by a declared intent, constraints
                    `mechanical.allow_off_board`: [{refs: [A], why: "..."}].
                    With --parts, a part whose drawing puts its front past the
                    PCB edge (its extraction's `mechanical.edge.overhang_mm`
                    > 0, <parts>/<LCSC>.json as check_connector_fit reads it)
                    may stand out that far plus OFF_BOARD_MM (or the drawing's
                    tol_mm if larger), and that overhang isn't counted against
                    its courtyard; farther still warns. check_connector_fit
                    judges where the front stands against the drawing.
  body_unjudged     warning, one per board: connectors (J, CN, X, P) with no
                    readable model, so nothing here judged them.
  body_under_module error: a module plugged into 2.54 mm female headers (or
                    given a standoff) and a part that reaches its underside
                    share material: a neighbour or a part under it is taller
                    than the gap (#1187).
  body_blocks_iron  warning: a pad soldered by hand that no soldering iron gets
                    to past the bodies round it. An ordinary long conical tip
                    is tried from every side and tilt with 0.5 mm of room
                    round it (lib/iron_reach.py). check_iron_room says which
                    parts are soldered by hand and measures pad to pad; two
                    tall parts with a chip in the slot between them pass that.
                    With --parts, a part with no model stands as high as its
                    record's `mechanical.height.max_mm`.
  body_over_height  error: a body passes a height limit the enclosure, a shim
                    or a heatsink sets, stated in constraints
                    `mechanical.height_limits` (#1622), one per part and side.

Board stacks (#2105). `mechanical.board_stack` holds the spacers against the
mated height of the connector pair between two boards: stack_height_mismatch
(error when shorter, warning when over the contacts' lift), and warnings for a
height with no source or a model whose plastic differs from the stated body.

Height limits (#1622). `mechanical.height_limits`: [{side: top|bottom,
max_mm: 8.0, rect: [x1, y1, x2, y2], why: "..."}]. max_mm is measured outward
from that side's board face. Every body is held to both sides' limits, so a
top-side part's pin tails count against the bottom one (a library model's
tails can be longer than trimmed leads). With no rect the limit covers the
whole side; a rect (board mm) sets its own limit inside it, in place of the
side's: a lower shim, or a pocket in the lid with a larger max_mm. Where
rects overlap, or a side has two whole-side limits, the lowest holds. A part
partly inside a rect is held to the rect's limit only by the part of its body
over the rect. The height_limits report lists each limit's tallest part and
margin; height_not_judged lists parts with no model, and a module drawn as a
slab, whose own top isn't known. With no limits declared nothing is judged.

Raised parts (#1187). KiCad draws a socketed DIP and a module on female
headers as if they sat on the board; reference/socket_heights.yaml holds the
cited heights.
  A DIP-n_W..._Socket footprint: a chip model (its file name doesn't say
  socket) is lifted so its underside sits on the socket's top (the socket
  model's, else dip_socket_seat_mm). With no socket model a socket body is
  drawn: the insulator width (dip_socket_width_300_mm, wider by the row
  spacing past 7.62 mm), the pad rows plus a pitch long, seat-high. A socket
  model with no chip in it is not_judged (not_judged_why says so).
  A module: a footprint (not itself a pin strip) with SOCKET_MIN_PINS or more
  through-hole pins within SOCKET_PIN_MM of a PinSocket_*_P2.54mm_Vertical
  footprint's pins on the same side. Its PCB's underside stands at the socket
  model's top (else female_header_mm) plus male_header_base_mm. A model drawn
  with its PCB below half that height is lifted; one drawn already raised is
  left. With no model, its courtyard is drawn as an underside slab
  MODULE_SLAB_MM thick at that height (not checked against its own courtyard,
  the outline or holes). The module and its sockets aren't compared.
  constraints `mechanical.module_standoff`: [{refs: [U1], height_mm: 11.0,
  why: "..."}] states the underside's height above the board and overrides
  the sockets; 0 says it is soldered flat.
  A plug-in looking footprint (PLUG_IN: Module: library, Arduino, Pico, ...)
  with through-hole pins, no socket and no stated standoff is judged as drawn
  and listed in standoff_unstated. Report: raised, raised_dips.

A part with no readable model is judged by the body its footprint draws: the
largest closed outline on its own side's Fab layer, as a slab OUTLINE_SLAB_MM
thick on the board. Only body_clash and body_over_hole read it, at the board:
how tall the part is and what sticks out higher up aren't known. Those parts
are in judged_by_outline (`bodies` counts models only) and a connector among
them still gets body_unjudged. An outline that doesn't close, or that is under
OUTLINE_MIN_SHARE of the pads' box, isn't used. Neither is a plug-in module's
with no stated standoff. A part with no model and no such outline can't be
judged, and the report's not_judged says which.
Deliberate nesting (a battery in its holder, a part under a shield) goes in
constraints `mechanical.allow_body_overlap`: [{refs: [A, B], why: "..."}].
A library model that is wider than the datasheet body (an overlong ear) adds
`up_to_mm`: the overlap is allowed only while it is no deeper than that excess,
so a real clash deeper than the model's error still fails. The why cites the
datasheet dimension.
This check doesn't judge whether the model is the real part: that's
check_model_fit (model on its pads) and the drawing.

CLI: --pcb board.kicad_pcb [--constraints constraints.json]
     [--parts DIR] [--model-dir DIR ...] [--hand-built] [--out report.json]
     exit 0 pass / 1 violations / 2 error, per SPEC section 6.
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import sexpdata
from scipy import ndimage

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import check_courtyard  # noqa: E402
import check_model_fit as cmf  # noqa: E402
import checklib  # noqa: E402
import geom  # noqa: E402
import iron_reach  # noqa: E402
import kc  # noqa: E402
import modelgeom  # noqa: E402
import part_records  # noqa: E402
import placelib  # noqa: E402
from geom import _kid, _kids, _nums, _strs  # noqa: E402

SCRIPT = "check_body_clash"
VOX_MM = 0.1               # the lattice; finer sees nothing a model is good to
VOX_MAX_CELLS = 30_000_000  # a part bigger than this drops to 2x, 4x the pitch
CLASH_MM = 0.25            # thinner shared material is two faces touching
TALL_MM = 5.0              # both bodies this tall: body_tight applies
STACK_LIFT_MM = 0.5      # spacers this much over the mated height still mate
STACK_MODEL_TOL_MM = 0.2
TIGHT_MM = 0.3             # hand-placed tall parts closer than this
COURTYARD_SLACK_MM = 0.25  # a lead's toe or a model's rounding
SEAT_MM = 0.3              # z above the part's own side that is leads, not body
OFF_BOARD_MM = 0.5         # a body this far past the outline
HEAD_RADIUS_X = 1.8        # screw head width, as a share of the drill
HEAD_HEIGHT_MM = 3.0       # how high a screw head and driver bit need it clear
LIMIT_TOL_MM = 0.02         # a model's rounding against a stated height limit
ZONE_EDGE_MM = 0.01        # a body flush with a limit's rect isn't in it
BOARD_BAND_MM = 0.05       # inside the board's material nothing is a clash
# parts whose job is to overhang the edge: an IR receiver's lens, a Wi-Fi
# module's antenna end (matched on footprint name or value, never on ref)
EDGE_PART = re.compile(
    r"(IRM-\d|TSOP\d|VS1838|SFH ?5110|IR[_ -]?RECEIVER"
    r"|ESP32-(WROOM|WROVER)|ESP32-S\d-WROOM)", re.I)
EDGE_REFS = re.compile(r"^(J|CN|X|P|USB|ANT|SW|S)\d", re.I)
CONNECTOR_REFS = re.compile(r"^(J|CN|X|P)\d", re.I)
SKIP_UNJUDGED = re.compile(r"^(TP|FID|H|MH|LOGO|NT|REF|G)\d*$", re.I)
# raised parts (#1187): a DIP in a socket, a module on 2.54 mm female headers
HEIGHTS_YAML = HERE.parent / "reference" / "socket_heights.yaml"
DIP_SOCKET = re.compile(r"DIP-\d+_W(\d+(?:\.\d+)?)mm.*Socket", re.I)
PIN_SOCKET = re.compile(r"PinSocket_\d+x\d+_P2\.54mm_Vertical", re.I)
PIN_STRIP = re.compile(r"Pin(Socket|Header)_", re.I)
# a footprint that looks like a plug-in board: its standoff matters
PLUG_IN = re.compile(r"(^Module:|Arduino|Pico|DevKit|NodeMCU|Wemos|Teensy"
                     r"|Feather|Daisy|Maple_Mini|Pro_?Micro|Breakout)", re.I)
SOCKET_PIN_MM = 0.3        # a module pin this close to a socket pin is in it
SOCKET_MIN_PINS = 4        # pins in sockets that make it plugged in
DRAWN_LOW = 0.5            # PCB found below half the standoff: drawn at the board
MODULE_SLAB_MM = 0.5       # a module with no model: its underside, this thick
OUTLINE_SLAB_MM = 0.5      # a part with no model: its Fab outline, this thick
OUTLINE_MIN_SHARE = 0.25   # of the pads' box; less is a pin mark, not a body
LIFT_MIN_MM = 0.3          # a lift smaller than this is the model's own error
PITCH_MM = 2.54            # 0.1" pin pitch: a socket body is one pitch past its end pins


def socket_heights(path: Path = HEIGHTS_YAML) -> dict[str, float]:
    """name -> value (mm) from reference/socket_heights.yaml, each cited."""
    import yaml
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    out = {}
    for k, row in doc.items():
        if not (isinstance(row, dict) and row.get("source") and row.get("url")):
            raise checklib.CheckError(f"{path.name}: {k} needs a value, "
                                      "source and url")
        out[k] = float(row["value"])
    return out


def _triangles(faces) -> np.ndarray:
    """Nx3x3 float32: each face (a vertex loop) as a fan."""
    tris = []
    for face in faces:
        for k in range(1, len(face) - 1):
            tris.append((face[0], face[k], face[k + 1]))
    return np.asarray(tris, dtype=np.float32).reshape(-1, 3, 3)


@dataclass
class Body:
    """A part's bodies in board coordinates (mm, Y down, Z up from the top
    face). `tris` is dropped after rasterising; `cells` holds the filled solid
    from lattice cell `org`, at pitch `vox`."""
    ref: str
    back: bool
    pos: tuple
    tris: np.ndarray
    box: tuple
    sealed: bool = True
    vox: float = VOX_MM
    org: tuple = (0, 0, 0)
    cells: np.ndarray | None = None
    synthetic: bool = False     # drawn here from a cited height, not a model
    outline: bool = False       # the footprint's Fab outline, not a model

    def height(self, thickness: float) -> float:
        """Standing height from the part's own side."""
        return (-thickness - self.box[2]) if self.back else self.box[5]


def _pitch(box) -> float:
    """VOX_MM, doubled until this part's lattice fits VOX_MAX_CELLS."""
    vox = VOX_MM
    size = [box[i + 3] - box[i] for i in range(3)]
    while math.prod(s / vox + 5 for s in size) > VOX_MAX_CELLS:
        vox *= 2
    return vox


def _mark(tris: np.ndarray, grid: np.ndarray, org, vox: float) -> None:
    """Set every cell the triangles cross: scan each along its dominant
    normal, so one column holds one depth and neighbours differ by at most a
    cell. A column counts when its centre is within half a cell of the
    triangle, so meeting triangles leave no leak; a face reads a cell fat at
    most, so an overlap's extent is right to about 0.1 mm and two faces touching
    share less than CLASH_MM."""
    p = tris.astype(np.float64) - np.array(org, dtype=np.float64) * vox
    p /= vox
    # corners always count: a degenerate triangle has no normal to scan along
    top = np.array(grid.shape) - 1
    c = np.clip(np.floor(p.reshape(-1, 3)).astype(np.int32), 0, top)
    grid[c[:, 0], c[:, 1], c[:, 2]] = True
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    keep = (n * n).sum(axis=1) > 1e-12
    p, n = p[keep], n[keep]
    axis = np.abs(n).argmax(axis=1)
    for w in range(3):
        sel = axis == w
        if sel.any():
            u, v = [k for k in range(3) if k != w]
            _scan(p[sel], n[sel], (u, v, w), grid, top)


def _scan(p, n, axes, grid, top, chunk=4_000_000) -> None:
    """_mark's columns for triangles whose normal is mostly along axes[2]."""
    u, v, w = axes
    margin = 0.5
    u0 = np.floor(p[:, :, u].min(axis=1) - margin).astype(np.int64)
    v0 = np.floor(p[:, :, v].min(axis=1) - margin).astype(np.int64)
    nu = np.floor(p[:, :, u].max(axis=1) + margin).astype(np.int64) - u0 + 1
    nv = np.floor(p[:, :, v].max(axis=1) + margin).astype(np.int64) - v0 + 1
    cost = np.cumsum(nu * nv)
    start = 0
    while start < len(p):
        base = cost[start - 1] if start else 0
        end = int(np.searchsorted(cost, base + chunk, side="right"))
        end = max(end, start + 1)
        _scan_chunk(p[start:end], n[start:end], axes, grid, top,
                    u0[start:end], v0[start:end], nu[start:end], nv[start:end],
                    margin)
        start = end


def _scan_chunk(p, n, axes, grid, top, u0, v0, nu, nv, margin) -> None:
    u, v, w = axes
    counts = nu * nv
    t = np.repeat(np.arange(len(p)), counts)
    first = np.repeat(np.cumsum(counts) - counts, counts)
    k = np.arange(len(t)) - first
    iu = u0[t] + k % nu[t]
    iv = v0[t] + k // nu[t]
    cu, cv = iu + 0.5, iv + 0.5
    pu, pv = p[:, :, u], p[:, :, v]
    area = (pu[:, 1] - pu[:, 0]) * (pv[:, 2] - pv[:, 0]) \
        - (pu[:, 2] - pu[:, 0]) * (pv[:, 1] - pv[:, 0])
    sign = np.where(area >= 0, 1.0, -1.0)[t]
    inside = np.ones(len(t), dtype=bool)
    for a, b in ((0, 1), (1, 2), (2, 0)):
        eu, ev = pu[:, b] - pu[:, a], pv[:, b] - pv[:, a]
        ln = np.hypot(eu, ev)
        ln[ln == 0] = 1.0
        d = ((eu / ln)[t] * (cv - pv[:, a][t])
             - (ev / ln)[t] * (cu - pu[:, a][t])) * sign
        inside &= d >= -margin
    t, iu, iv, cu, cv = t[inside], iu[inside], iv[inside], cu[inside], cv[inside]
    pw = p[:, :, w]
    depth = pw[:, 0][t] - (n[:, u][t] * (cu - pu[:, 0][t])
                           + n[:, v][t] * (cv - pv[:, 0][t])) / n[:, w][t]
    depth = np.clip(depth, pw.min(axis=1)[t], pw.max(axis=1)[t])
    iw = np.floor(depth).astype(np.int64)
    ok = ((iu >= 0) & (iu <= top[u]) & (iv >= 0) & (iv <= top[v])
          & (iw >= 0) & (iw <= top[w]))
    idx = [None, None, None]
    idx[u], idx[v], idx[w] = iu[ok], iv[ok], iw[ok]
    grid[idx[0], idx[1], idx[2]] = True


def rasterise(body: Body, vox: float | None = None) -> None:
    """Fill body.cells at `vox` (or its own pitch): whatever the outside can't
    reach through face-joined empty cells is inside. The grid has an empty
    rim, so its corner is outside."""
    vox = vox or _pitch(body.box)
    if body.cells is not None and body.vox == vox:
        return
    lo = [math.floor(body.box[i] / vox) - 2 for i in range(3)]
    hi = [math.floor(body.box[i + 3] / vox) + 3 for i in range(3)]
    grid = np.zeros([h - l for l, h in zip(lo, hi)], dtype=bool)
    _mark(body.tris, grid, lo, vox)
    surface = int(grid.sum())
    labels, _ = ndimage.label(~grid)
    grid = labels != labels[0, 0, 0]
    # a thin part has no inside at this pitch: only a real volume says "open"
    size = sorted(body.box[i + 3] - body.box[i] for i in range(3))
    body.sealed = int(grid.sum()) > surface or size[0] < 4 * vox
    if not body.sealed:
        grid = _scan_fill(grid)
    body.cells, body.org, body.vox = grid, tuple(lo), vox


def _scan_fill(grid: np.ndarray) -> np.ndarray:
    """A shell with gaps (lib/modelgeom reads a STEP's curved faces as their
    vertex loops): a cell is inside when surface lies both ways along all three
    axes. A notch or the space under an ear has an open side, so it stays out."""
    out = np.ones_like(grid)
    for axis in range(3):
        out &= np.logical_or.accumulate(grid, axis=axis)
        out &= np.flip(np.logical_or.accumulate(np.flip(grid, axis), axis=axis), axis)
    return out | grid


def overlap(a: Body, b: Body):
    """(shared cells, lattice cell of their first corner), or None."""
    lo = [max(a.org[i], b.org[i]) for i in range(3)]
    hi = [min(a.org[i] + a.cells.shape[i], b.org[i] + b.cells.shape[i])
          for i in range(3)]
    if any(h <= l for l, h in zip(lo, hi)):
        return None
    sa = tuple(slice(l - a.org[i], h - a.org[i])
               for i, (l, h) in enumerate(zip(lo, hi)))
    sb = tuple(slice(l - b.org[i], h - b.org[i])
               for i, (l, h) in enumerate(zip(lo, hi)))
    return a.cells[sa] & b.cells[sb], lo


def thickness_mm(shared: np.ndarray, vox: float) -> float:
    """The thickest ball of shared material, across (its inscribed width)."""
    pad = np.pad(shared, 1)
    return round(float(2 * ndimage.distance_transform_edt(pad).max() - 1) * vox, 2)


def gap_mm(a: Body, b: Body, reach: float) -> float | None:
    """The surfaces' nearest approach within `reach` mm, None if farther."""
    vox = a.vox
    n = int(reach / vox) + 2
    lo = [max(a.org[i], b.org[i]) - n for i in range(3)]
    hi = [min(a.org[i] + a.cells.shape[i], b.org[i] + b.cells.shape[i]) + n
          for i in range(3)]
    if any(h <= l for l, h in zip(lo, hi)):
        return None

    def crop(body: Body):
        out = np.zeros([h - l for l, h in zip(lo, hi)], dtype=bool)
        src, dst = [], []
        for i in range(3):
            s0 = max(lo[i], body.org[i])
            s1 = min(hi[i], body.org[i] + body.cells.shape[i])
            if s1 <= s0:
                return out
            src.append(slice(s0 - body.org[i], s1 - body.org[i]))
            dst.append(slice(s0 - lo[i], s1 - lo[i]))
        out[tuple(dst)] = body.cells[tuple(src)]
        return out

    ca, cb = crop(a), crop(b)
    if not ca.any() or not cb.any():
        return None
    d = ndimage.distance_transform_edt(~ca)[cb].min()
    gap = float(d) * vox     # cell centres: right to about one cell
    return round(gap, 2) if gap <= reach else None


def silhouette(body: Body, z_lo: float, z_hi: float) -> np.ndarray:
    """Mx2 cell centres of the body between two world heights."""
    lo = int(math.floor(z_lo / body.vox)) - body.org[2]
    hi = int(math.ceil(z_hi / body.vox)) - body.org[2]
    lo, hi = max(lo, 0), min(hi, body.cells.shape[2])
    if hi <= lo:
        return np.empty((0, 2))
    cols = body.cells[:, :, lo:hi].any(axis=2)
    ix, iy = np.nonzero(cols)
    return np.column_stack(((ix + body.org[0] + 0.5) * body.vox,
                            (iy + body.org[1] + 0.5) * body.vox))


def _past(points: np.ndarray, region):
    """(farthest distance past region, that point), or (0, None)."""
    import shapely
    if not len(points):
        return 0.0, None
    out = points[~shapely.contains_xy(region, points[:, 0], points[:, 1])]
    if not len(out):
        return 0.0, None
    d = shapely.distance(region, shapely.points(out))
    k = int(np.argmax(d))
    return float(d[k]), out[k]


# ------------------------------------------------------------ the board

def _box_tris(x0, y0, z0, x1, y1, z1) -> np.ndarray:
    """A closed box as 12 triangles (footprint frame)."""
    p = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
    quads = [(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6),
             (0, 2, 6, 4), (1, 3, 7, 5)]
    return _triangles([[p[i] for i in q] for q in quads])


def _underside(t: np.ndarray) -> float | None:
    """The lowest height at which the model covers more than
    half its own silhouette: a module's PCB. None for an empty model."""
    lo, hi = t.reshape(-1, 3).min(0), t.reshape(-1, 3).max(0)
    b = Body("?", False, (0, 0), t.astype(np.float32),
             tuple(float(v) for v in (*lo, *hi)))
    rasterise(b, 0.4)
    full = b.cells.any(axis=2).sum()
    if not full:
        return None
    for k in range(b.cells.shape[2]):
        z = (k + b.org[2]) * b.vox
        if b.cells[:, :, k].sum() > full / 2:
            return z
    return None


def _step_named_like(f: Path, path: str, libs) -> Path | None:
    """The STEP named like the missing .wrl `f`: beside it, else in `libs`."""
    for ext in (".step", ".stp"):
        if f.with_suffix(ext).is_file():
            return f.with_suffix(ext)
        hit = kc.model_lib_file(str(Path(path).with_suffix(ext)), libs)
        if hit:
            return hit
    return None


def _over_pads(tris: np.ndarray, pads) -> bool:
    """Whether the model's box meets the pads' box. The offset was set for the
    .wrl, and an LCSC part's STEP can stand up to 35 mm from it
    (check_model_fit's model_step_off), so a STEP off its pads isn't used."""
    if not pads:
        return True
    pts = tris.reshape(-1, 3)
    (x0, y0), (x1, y1) = pts[:, :2].min(0), pts[:, :2].max(0)
    b = np.array([pl.bounds for _, _, pl in pads])
    return bool(x0 <= b[:, 2].max() and x1 >= b[:, 0].min()
                and y0 <= b[:, 3].max() and y1 >= b[:, 1].min())


def _models_local(pcb: Path, model_dirs=()):
    """ref -> (pos, angle, back, pads, [(model file name, tris in the
    footprint frame)]), and facts. A path that doesn't resolve is looked up by
    name in the workspace's lib/*.3dshapes, as render does, then in
    `model_dirs`. A .wrl found nowhere is read from the STEP of its name:
    KiCad 10's library ships only those, and older boards name the .wrl."""
    resolve = cmf.resolver(pcb)
    libs = [*kc.model_libs(pcb.resolve().parent), *map(Path, model_dirs)]
    facts = {"models_missing": {}, "unreadable": {}, "hidden_only": [],
             "read_from_step": {}}
    out, mesh_tris, seen = {}, {}, {}
    for ref, pos, angle, back, pads, models in cmf.footprints(pcb):
        parts, shown = [], False
        for path, offset, scale, rotate, hidden in models:
            if hidden:
                continue
            shown = True
            f = resolve(path)
            twin = f.with_suffix(".wrl")
            if f.suffix.lower() in (".step", ".stp") and twin.is_file():
                f = twin
            if not f.is_file():
                f = kc.model_lib_file(path, libs) or \
                    kc.model_lib_file(str(Path(path).with_suffix(".wrl")), libs) \
                    or f
            stand_in = None
            if not f.is_file() and f.suffix.lower() == ".wrl":
                stand_in = _step_named_like(f, path, libs)
                f = stand_in or f
            if not f.is_file():
                facts["models_missing"][ref] = path
                continue
            key = (str(f), offset, scale, rotate, back)
            if key not in mesh_tris:
                try:
                    mesh = modelgeom.load(f)
                except (OSError, ValueError) as exc:
                    facts["unreadable"][ref] = f"{type(exc).__name__}: {exc}"
                    mesh = None
                mesh_tris[key] = None if mesh is None else _triangles(
                    modelgeom.place(mesh, offset, scale, rotate, back))
            if mesh_tris[key] is not None and len(mesh_tris[key]):
                if stand_in is not None:
                    if not _over_pads(mesh_tris[key], pads):
                        facts["models_missing"][ref] = path
                        continue
                    facts["read_from_step"][ref] = stand_in.name
                parts.append((Path(path).name, mesh_tris[key]))
        if not parts and models and not shown:
            facts["hidden_only"].append(ref)
        seen[ref] = seen.get(ref, 0) + 1
        out[(ref, seen[ref])] = (pos, angle, back, pads, parts)
    # a reference several footprints share (KiCad's REF** on logos and
    # holes) keeps each body, keyed ref#n, and none is matched to a courtyard
    # or a constraint by that reference, since it can't say whose it is
    return {(r if seen[r] == 1 else f"{r}#{n}"): v
            for (r, n), v in out.items()}, facts


def _placed(ref, pos, angle, back, t, thickness, synthetic=False) -> Body:
    """Footprint-frame triangles (Z up from the part's own side) placed on
    the board."""
    t = t.astype(np.float64)
    a = math.radians(angle)
    c, s = math.cos(a), math.sin(a)
    x = pos[0] + t[..., 0] * c + t[..., 1] * s
    y = pos[1] - t[..., 0] * s + t[..., 1] * c
    z = (-thickness - t[..., 2]) if back else t[..., 2]
    w = np.stack([x, y, z], axis=-1).astype(np.float32)
    box = tuple(float(v) for v in (*w.reshape(-1, 3).min(0),
                                   *w.reshape(-1, 3).max(0)))
    return Body(ref, back, pos, w, box, synthetic=synthetic)


def bodies(pcb: Path, thickness: float, model_dirs=(), local=None):
    """(Body per footprint with a readable shown model, facts)."""
    if local is None:
        local, facts = _models_local(pcb, model_dirs)
    else:
        local, facts = local
    out = []
    for ref, (pos, angle, back, _pads, parts) in local.items():
        if parts:
            t = np.concatenate([p for _, p in parts])
            out.append(_placed(ref, pos, angle, back, t, thickness))
    return out, facts


def _slab(poly, z0: float, z1: float) -> np.ndarray:
    """A closed slab over a polygon with no holes in it."""
    import shapely
    flat = [list(t.exterior.coords)[:3]
            for t in shapely.constrained_delaunay_triangles(poly).geoms]
    faces = [[(x, y, z) for x, y in t] for t in flat for z in (z0, z1)]
    ring = list(poly.exterior.coords)
    faces += [[(*a, z0), (*b, z0), (*b, z1), (*a, z1)]
              for a, b in zip(ring, ring[1:])]
    return _triangles(faces)


def outline_bodies(pcb: Path, thickness: float, refs, place) -> list[Body]:
    """A thin Body for each of `refs` whose footprint draws a closed body
    outline on its own side's Fab layer."""
    from shapely.geometry import Polygon
    if not refs:
        return []
    out = []
    tree = sexpdata.loads(pcb.read_text(encoding="utf-8"))
    for node in _kids(tree, "footprint"):
        ref = geom.fp_field(node, "Reference")
        if ref not in refs:
            continue
        fp = place.footprints[ref]
        back = fp.side == "back"
        # only what closes: a stray line must not grow the body
        drawn = placelib._courtyard_read(node, "B.Fab" if back else "F.Fab")[1]
        if drawn is None:
            continue
        body = Polygon(max(getattr(drawn, "geoms", [drawn]),
                           key=lambda g: g.area).exterior)
        pads = [q for p in fp.pads for q in (
            (p.local[0] - p.size[0] / 2, p.local[1] - p.size[1] / 2),
            (p.local[0] + p.size[0] / 2, p.local[1] + p.size[1] / 2))]
        xs, ys = zip(*pads)
        if body.area < OUTLINE_MIN_SHARE * (max(xs) - min(xs)) * (
                max(ys) - min(ys)):
            continue
        b = _placed(ref, fp.pos, fp.angle, back,
                    _slab(body, 0.0, OUTLINE_SLAB_MM), thickness)
        b.outline = True
        out.append(b)
    return out


def _standoffs(constraints: dict | None) -> dict[str, tuple[float, str]]:
    """ref -> (module_standoff height_mm, why) from constraints."""
    out = {}
    mech = (constraints or {}).get("mechanical") or {}
    for e in mech.get("module_standoff") or []:
        refs, why, h = e.get("refs") or [], e.get("why") or "", e.get("height_mm")
        if not refs or not why or not (
                isinstance(h, (int, float)) and not isinstance(h, bool)
                and h >= 0):
            raise checklib.CheckError(
                "mechanical.module_standoff entries need refs, height_mm >= 0"
                f" and a why: {e}")
        for r in refs:
            out[r] = (float(h), why)
    return out


def board_stack(constraints: dict | None) -> list[dict]:
    """mechanical.board_stack, checked (#2105)."""
    entries = ((constraints or {}).get("mechanical") or {}).get(
        "board_stack") or []
    if not isinstance(entries, list):
        raise checklib.CheckError(
            f"mechanical.board_stack is a list of connector pairs, not {entries}")
    for e in entries:
        if not (isinstance(e, dict) and e.get("ref") and e.get("mate")
                and _num(e.get("mated_height_mm")) and e["mated_height_mm"] > 0
                and _num(e.get("spacer_mm")) and e["spacer_mm"] > 0
                and all(_num(e.get(k, 0)) and e.get(k, 0) >= 0
                        for k in ("body_mm", "lift_mm"))):
            raise checklib.CheckError(
                "mechanical.board_stack entries need ref, mate, "
                f"mated_height_mm > 0 and spacer_mm > 0: {e}")
    return entries


def plastic_height(tris: np.ndarray) -> float | None:
    """How high a connector's moulded body stands above its board face: the
    highest level whose flat faces cover half the model's plan. Pin tips
    cover a few percent of it, the body's top most of it. Faces of either
    winding count: a model's frame can mirror them."""
    pts = tris.reshape(-1, 3)
    span = np.ptp(pts[:, :2], axis=0)
    plan = float(span[0] * span[1])
    cross = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    flat = (np.ptp(tris[:, :, 2], axis=1) < 0.02) & (cross[:, 2] != 0)
    if plan <= 0 or not flat.any():
        return None
    levels: dict[float, float] = {}
    for z, area in zip(tris[flat, 0, 2], np.abs(cross[flat, 2]) / 2):
        key = round(float(z), 1)
        levels[key] = levels.get(key, 0.0) + float(area)
    top = [z for z, a in levels.items() if z > 0 and a >= plan / 2]
    return max(top) if top else None


def stacked(entries: list[dict], footprints, local: dict):
    """(violations, fact rows): spacers against the mated connectors' height."""
    viols, rows = [], []
    for e in entries:
        ref = e["ref"]
        if ref not in footprints:
            raise checklib.CheckError(
                f"mechanical.board_stack: {ref} is not on this board")
        high, spacer = float(e["mated_height_mm"]), float(e["spacer_mm"])
        lift = float(e.get("lift_mm", STACK_LIFT_MM))
        pair = f"{ref} mated with {e['mate']} stands {high:g} mm"

        def add(sev, kind, msg, **extra):
            viols.append(checklib.violation(
                SCRIPT, sev, None, None, None, [ref], msg, SCRIPT,
                kind=kind, **extra))

        if spacer < high - 1e-6:
            add("error", "stack_height_mismatch",
                f"{pair} and the spacers are {spacer:g} mm: the screws pull the "
                "boards together and load the solder joints. Fix: spacers at "
                "least as long as the mated pair, or a lower pair",
                mated_height_mm=high, spacer_mm=spacer)
        elif spacer > high + lift + 1e-6:
            add("warning", "stack_height_mismatch",
                f"{pair} and the spacers are {spacer:g} mm: the contacts can "
                f"lift {lift:g} mm and still mate, not {spacer - high:.2f} mm",
                mated_height_mm=high, spacer_mm=spacer)
        if not str(e.get("source") or "").strip():
            add("warning", "stack_height_unsourced",
                f"{pair}, with no source. Fix: give board_stack a source (the "
                "datasheet page, or what was measured)")
        parts = local[ref][4] if ref in local else []
        seen = plastic_height(np.concatenate([p for _, p in parts])) \
            if parts else None
        body = e.get("body_mm")
        if body is not None and seen is not None \
                and abs(seen - body) > STACK_MODEL_TOL_MM:
            add("warning", "stack_height_model",
                f"{ref}'s 3D model has {seen:g} mm of plastic and board_stack "
                f"states {body:g} mm. Fix: check the datasheet, then correct "
                "the figure or the model", model_mm=seen, body_mm=float(body))
        rows.append({"ref": ref, "mate": e["mate"], "mated_height_mm": high,
                     "spacer_mm": spacer, "model_body_mm": seen})
    return viols, rows


def _num(v) -> bool:
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(v))


def height_limits(constraints: dict | None) -> list[dict]:
    """mechanical.height_limits, checked: [{side, max_mm, why, rect|None}],
    each rect with its lower corner first."""
    mech = (constraints or {}).get("mechanical") or {}
    entries = mech.get("height_limits") or []
    if not isinstance(entries, list):
        raise checklib.CheckError(
            f"mechanical.height_limits is a list of limits, not {entries}")
    out = []
    for e in entries:
        ok = (isinstance(e, dict)
              and set(e) <= {"side", "max_mm", "rect", "why"}
              and e.get("side") in ("top", "bottom")
              and _num(e.get("max_mm")) and e["max_mm"] >= 0
              and isinstance(e.get("why"), str) and e["why"].strip())
        r = e.get("rect") if ok else None
        if ok and r is not None:
            ok = (isinstance(r, list) and len(r) == 4 and all(map(_num, r))
                  and r[0] != r[2] and r[1] != r[3])
        if not ok:
            raise checklib.CheckError(
                "mechanical.height_limits entries need side top|bottom, "
                "max_mm >= 0 and a why, and may have a rect "
                f"[x1, y1, x2, y2]: {e}")
        if r is not None:
            r = [float(min(r[0], r[2])), float(min(r[1], r[3])),
                 float(max(r[0], r[2])), float(max(r[1], r[3]))]
        out.append({"side": e["side"], "max_mm": float(e["max_mm"]),
                    "why": e["why"], "rect": r})
    return out


def _outside(rects: list) -> list[list[float]]:
    """The plane minus the rects, as rectangles (infinite at the rim)."""
    if not rects:
        return [[-math.inf, -math.inf, math.inf, math.inf]]
    xs = [-math.inf, *sorted({v for r in rects for v in (r[0], r[2])}),
          math.inf]
    ys = [-math.inf, *sorted({v for r in rects for v in (r[1], r[3])}),
          math.inf]
    out = []
    for y0, y1 in zip(ys, ys[1:]):
        run = None
        for x0, x1 in zip(xs, xs[1:]):
            if any(r[0] <= x0 and x1 <= r[2] and r[1] <= y0 and y1 <= r[3]
                   for r in rects):
                run = None
            elif run is None:
                run = [x0, y0, x1, y1]
                out.append(run)
            else:
                run[2] = x1
    return out


def _clip(poly: list, axis: int, at: float, keep: int) -> list:
    """The part of a 3D polygon where keep * (v[axis] - at) >= 0."""
    out = []
    for a, b in zip(poly, poly[1:] + poly[:1]):
        da, db = keep * (a[axis] - at), keep * (b[axis] - at)
        if da >= 0:
            out.append(a)
        if (da > 0 > db) or (da < 0 < db):
            t = da / (da - db)
            out.append(tuple(p + t * (q - p) for p, q in zip(a, b)))
    return out


def _highest(tris: np.ndarray, rect, over: float):
    """(height, x, y) of the highest point of `tris` (z = height) over the
    rect if it is more than `over`, else None. Triangles are cut at the
    rect's sides, so a big face only partly over it counts where it is."""
    x0, y0 = rect[0] + ZONE_EDGE_MM, rect[1] + ZONE_EDGE_MM
    x1, y1 = rect[2] - ZONE_EDGE_MM, rect[3] - ZONE_EDGE_MM
    lo, hi = tris.min(axis=1), tris.max(axis=1)
    near = ((hi[:, 2] > over) & (hi[:, 0] >= x0) & (lo[:, 0] <= x1)
            & (hi[:, 1] >= y0) & (lo[:, 1] <= y1))
    t, lo, hi = tris[near], lo[near], hi[near]
    whole = ((lo[:, 0] >= x0) & (hi[:, 0] <= x1)
             & (lo[:, 1] >= y0) & (hi[:, 1] <= y1))
    best = None
    if whole.any():
        pts = t[whole].reshape(-1, 3)
        p = pts[int(pts[:, 2].argmax())]
        best = (float(p[2]), float(p[0]), float(p[1]))
    cut, tops = t[~whole], hi[~whole][:, 2]
    for i in np.argsort(-tops):
        if best is not None and tops[i] <= best[0]:
            break
        poly = [tuple(map(float, v)) for v in cut[i]]
        for axis, at, keep in ((0, x0, 1), (0, x1, -1), (1, y0, 1),
                               (1, y1, -1)):
            if math.isfinite(at) and poly:
                poly = _clip(poly, axis, at, keep)
        if poly:
            p = max(poly, key=lambda v: v[2])
            if p[2] > over and (best is None or p[2] > best[0]):
                best = (p[2], p[0], p[1])
    return best


def over_height(parts: list[Body], limits: list[dict], thickness: float,
                raised: dict) -> tuple[list[dict], list[dict]]:
    """(body_over_height violations, one row per limit) (#1622)."""
    worst: dict[tuple[str, str], tuple] = {}
    bodies_by = {b.ref: b for b in parts}
    rows = []
    for lim in limits:
        side, cap = lim["side"], lim["max_mm"]
        regions = [lim["rect"]] if lim["rect"] else _outside(
            [o["rect"] for o in limits if o["side"] == side and o["rect"]])
        tallest = None
        for b in parts:
            reach = b.box[5] if side == "top" else -thickness - b.box[2]
            if reach <= max(0.0, min(cap, tallest[0] if tallest else 0.0)):
                continue
            h = b.tris.astype(float)
            if side == "bottom":
                h[..., 2] = -thickness - h[..., 2]
            got = [g for g in (_highest(h, r, 0.0) for r in regions) if g]
            if not got:
                continue
            top = max(got)
            if tallest is None or top[0] > tallest[0]:
                tallest = (top[0], b.ref)
            past = top[0] - cap
            key = (b.ref, side)
            if past > LIMIT_TOL_MM and (key not in worst
                                        or past > worst[key][0]):
                worst[key] = (past, top, lim)
        rows.append({"side": side, "max_mm": cap,
                     **({"rect": lim["rect"]} if lim["rect"] else {}),
                     "why": lim["why"],
                     **({"tallest": tallest[1],
                         "tallest_mm": round(tallest[0], 2),
                         "margin_mm": round(cap - tallest[0], 2)}
                        if tallest else {})})
    viols = []
    for (ref, side), (past, (z, x, y), lim) in sorted(worst.items()):
        b = bodies_by[ref]
        r = lim["rect"]
        where = (f" in x {r[0]:g} to {r[2]:g}, y {r[1]:g} to {r[3]:g}"
                 if r else "")
        tail = b.back != (side == "bottom")
        up = f" ({ref} {raised[ref]})" if ref in raised else ""
        what = "leads or body reach" if tail else "3D body stands"
        fix = ("trim the leads and state the trimmed length in the model, or "
               "use a part with shorter pins" if tail else
               "use a lower part, or move it to where there is room")
        viols.append(checklib.violation(
            SCRIPT, "error", (x, y), "F.Cu" if side == "top" else "B.Cu",
            None, [ref],
            f"{ref}: the {what} {z:.2f} mm out from the {side} face{up}, "
            f"{past:.2f} mm past the {lim['max_mm']:g} mm limit{where} "
            f"({lim['why']}). Fix: {fix}; or correct "
            "constraints mechanical.height_limits if the enclosure has the "
            "room",
            SCRIPT, kind="body_over_height", side=side, height_mm=round(z, 2),
            limit_mm=lim["max_mm"], over_mm=round(past, 2),
            **({"rect": r} if r else {})))
    return viols, rows


def _pad_xy(fp) -> list[tuple[float, float]]:
    """Board positions of a placelib footprint's through-hole pads."""
    return [fp.to_abs(p.local) for p in fp.pads if p.through]


def raise_parts(local: dict, place, constraints: dict | None,
                heights: dict[str, float]):
    """Lift what KiCad draws at the board but stands higher (#1187), in
    `local` (footprint frame, before placing). (synthetic refs, raised
    {ref: why}, exempt pairs, facts)."""
    stated = _standoffs(constraints)
    raised, synthetic, exempt = {}, set(), set()
    dip_facts, mod_facts, why_not, unstated = {}, {}, {}, []

    def top(ref) -> float | None:
        parts = (local.get(ref) or (None,) * 5)[4]
        if not parts:
            return None
        return float(max(p.reshape(-1, 3)[:, 2].max() for _, p in parts))

    # a DIP in a socket footprint
    for ref, fp in place.footprints.items():
        m = DIP_SOCKET.search(fp.fpid)
        if not m or ref not in local:
            continue
        pos, angle, back, pads, parts = local[ref]
        sock = [(n, p) for n, p in parts if "socket" in n.lower()]
        chip = [(n, p) for n, p in parts if "socket" not in n.lower()]
        if sock and not chip:
            why_not[ref] = ("a socket footprint whose model is the socket "
                            "alone: the chip in it isn't drawn")
            continue
        if not chip:
            continue
        seat = max(float(p.reshape(-1, 3)[:, 2].max()) for _, p in sock) \
            if sock else heights["dip_socket_seat_mm"]
        # the chip's underside (its body, not its leads) goes to the seat
        low = _underside(np.concatenate([p for _, p in chip]))
        lift = seat - low if low is not None and low < seat - LIFT_MIN_MM \
            else 0.0
        new = list(sock)
        if not sock:
            xy = [pl.centroid.coords[0] for _, th, pl in pads if th]
            if len(xy) >= 4:
                xs, ys = [a for a, _ in xy], [b for _, b in xy]
                w = float(m.group(1))
                across = heights["dip_socket_width_300_mm"] + (w - 7.62)
                cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
                sx, sy = max(xs) - min(xs), max(ys) - min(ys)
                if abs(sx - w) <= abs(sy - w):      # rows apart along x
                    hx, hy = across / 2, (sy + PITCH_MM) / 2
                else:
                    hx, hy = (sx + PITCH_MM) / 2, across / 2
                new.append(("(socket)", _box_tris(cx - hx, cy - hy, 0.0,
                                                  cx + hx, cy + hy, seat)))
        for n, p in chip:
            q = p.copy()
            q[..., 2] += lift
            new.append((n, q))
        local[ref] = (pos, angle, back, pads, new)
        dip_facts[ref] = {"seat_mm": round(seat, 2), "lift_mm": round(lift, 2),
                          "socket": "model" if sock else "drawn from "
                          "socket_heights.yaml"}

    # a module on 2.54 mm female headers
    sockets = {r: f for r, f in place.footprints.items()
               if PIN_SOCKET.search(f.fpid)}
    sock_pads = {r: _pad_xy(f) for r, f in sockets.items()}
    for ref, fp in place.footprints.items():
        if PIN_STRIP.search(fp.fpid) or DIP_SOCKET.search(fp.fpid):
            continue
        mine = _pad_xy(fp)
        if len(mine) < SOCKET_MIN_PINS and ref not in stated:
            continue
        under, n_in = [], 0
        for sr, pts in sock_pads.items():
            if sockets[sr].side != fp.side:
                continue
            k = sum(1 for x, y in mine if any(
                math.hypot(x - a, y - b) <= SOCKET_PIN_MM for a, b in pts))
            if k:
                under.append(sr)
                n_in += k
        if ref in stated:
            dz, src = stated[ref][0], "constraints mechanical.module_standoff"
            if dz == 0:
                continue
        elif n_in >= SOCKET_MIN_PINS:
            tops = [t for t in (top(r) for r in under) if t is not None]
            sock_top = max(tops) if tops else heights["female_header_mm"]
            dz = sock_top + heights["male_header_base_mm"]
            src = ("socket model" if tops else "socket_heights.yaml "
                   "female_header_mm") + " + male_header_base_mm"
        else:
            if PLUG_IN.search(fp.fpid) and mine:
                unstated.append(ref)
            continue
        exempt.update(frozenset((ref, r)) for r in under)
        pos, angle, back, pads, parts = local.get(
            ref, (fp.pos, fp.angle, fp.side == "back", [], []))
        if parts:
            t = np.concatenate([p for _, p in parts])
            low = _underside(t)
            lift = dz - low if low is not None and low < dz * DRAWN_LOW \
                else 0.0
            if lift > LIFT_MIN_MM:
                parts = [(n, p.copy()) for n, p in parts]
                for _, p in parts:
                    p[..., 2] += lift
            mod_facts[ref] = {"standoff_mm": round(dz, 2),
                              "lift_mm": round(max(lift, 0.0), 2),
                              "sockets": sorted(under), "from": src}
        else:
            cy = fp.courtyard_local
            b = cy.bounds if cy is not None else fp.extents_local().bounds
            parts = [("(module underside)", _box_tris(
                b[0], b[1], dz, b[2], b[3], dz + MODULE_SLAB_MM))]
            synthetic.add(ref)
            mod_facts[ref] = {"standoff_mm": round(dz, 2), "lift_mm": 0.0,
                              "sockets": sorted(under), "from": src,
                              "drawn": "its courtyard, at the standoff "
                              "(no model)"}
        local[ref] = (pos, angle, back, pads, parts)
        raised[ref] = f"stands {dz:.2f} mm up ({src})"
    facts = {"raised_dips": dip_facts, "raised": mod_facts,
             "standoff_unstated": sorted(unstated)}
    return synthetic, raised, exempt, why_not, facts


def holes(pcb: Path) -> list[tuple]:
    """(ref, x, y, drill) of each footprint that is only a mounting hole: all
    its holes unconnected, a footprint name or reference that says so."""
    tree = sexpdata.loads(pcb.read_text(encoding="utf-8"))
    found = []
    for fp in _kids(tree, "footprint"):
        name = _strs(fp)[0] if _strs(fp) else ""
        ref = next((_strs(p)[1] for p in _kids(fp, "property")
                    if len(_strs(p)) >= 2 and _strs(p)[0] == "Reference"), "?")
        if not (re.search(r"mount|standoff|screw.?hole", name, re.I)
                or re.match(r"^(H|MH)\d+$", ref)):
            continue
        at = _nums(_kid(fp, "at"))
        best = 0.0
        for pad in _kids(fp, "pad"):
            d = _kid(pad, "drill")
            if d is not None and _nums(d):
                best = max(best, _nums(d)[0])
        if best > 0:
            found.append((ref, at[0], at[1], best))
    return found


def allowed_pairs(constraints: dict | None) -> dict[frozenset, str]:
    out = {}
    mech = (constraints or {}).get("mechanical") or {}
    for e in mech.get("allow_body_overlap") or []:
        refs, why = e.get("refs") or [], e.get("why") or ""
        if len(refs) != 2 or not why:
            raise checklib.CheckError(
                "mechanical.allow_body_overlap entries need two refs and a why:"
                f" {e}")
        up = e.get("up_to_mm")
        if up is not None and not (isinstance(up, (int, float)) and up > 0):
            raise checklib.CheckError(
                "mechanical.allow_body_overlap up_to_mm must be a number > 0:"
                f" {e}")
        out[frozenset(refs)] = (why, up)
    return out


def _values(pcb: Path) -> dict[str, str]:
    """ref -> Value property, read from the file text."""
    out = {}
    for fp in re.split(r"\n\s*\(footprint ", Path(pcb).read_text(
            encoding="utf-8", errors="replace"))[1:]:
        r = re.search(r'\(property "Reference" "([^"]*)"', fp)
        v = re.search(r'\(property "Value" "([^"]*)"', fp)
        if r and v:
            out[r.group(1)] = v.group(1)
    return out


def drawn_edges(pcb: Path, parts: Path | None) -> dict[str, dict]:
    """ref -> {overhang_mm, tol_mm, record} for each part whose datasheet
    extraction (<parts>/<LCSC>.json or <MPN>.json, found as
    check_connector_fit finds it, lib/part_records.py) draws its front past the PCB edge line:
    `mechanical.edge.overhang_mm` > 0. Such a part overhangs on purpose. A
    parts.json path stands for its folder. Empty without --parts."""
    if parts is None:
        return {}
    if parts.is_file():
        parts = parts.parent
    if not parts.is_dir():
        raise checklib.CheckError(f"parts dir not found: {parts}")
    out, lines = {}, part_records.bom_lines(parts)
    for fp in re.split(r"\n\s*\(footprint ", Path(pcb).read_text(
            encoding="utf-8", errors="replace"))[1:]:
        props = dict(re.findall(r'\(property "([^"]*)" "([^"]*)"', fp))
        ref = props.get("Reference")
        f = part_records.record_file(parts, props, lines.get(ref))
        if not ref or f is None:
            continue
        ext = checklib.load_json(f, f"extraction {f.name}")
        mech = ext.get("mechanical") if isinstance(ext, dict) else None
        edge = mech.get("edge") if isinstance(mech, dict) else None
        if edge is None:
            continue
        try:
            over = float(edge["overhang_mm"])
            tol = float(edge.get("tol_mm") or 0.0)
        except (KeyError, TypeError, ValueError) as exc:
            raise checklib.CheckError(
                f"{f.name}: mechanical.edge needs a numeric overhang_mm "
                f"(and tol_mm, if given): {edge}") from exc
        if over > 0:
            out[ref] = {"overhang_mm": over, "tol_mm": tol,
                        "record": f.stem}
    return out


def drawn_heights(pcb: Path, parts: Path | None) -> dict[str, float]:
    """ref -> how high the part stands, from its record's
    `mechanical.height.max_mm`. Empty without --parts."""
    if parts is None:
        return {}
    parts = parts.parent if parts.is_file() else parts
    out, lines = {}, part_records.bom_lines(parts)
    for fp in re.split(r"\n\s*\(footprint ", Path(pcb).read_text(
            encoding="utf-8", errors="replace"))[1:]:
        props = dict(re.findall(r'\(property "([^"]*)" "([^"]*)"', fp))
        f = part_records.record_file(parts, props,
                                     lines.get(props.get("Reference")))
        if f is None:
            continue
        ext = checklib.load_json(f, f"extraction {f.name}")
        mech = ext.get("mechanical") if isinstance(ext, dict) else None
        high = mech.get("height") if isinstance(mech, dict) else None
        high = high.get("max_mm") if isinstance(high, dict) else None
        if _num(high) and high > 0:
            out[props["Reference"]] = float(high)
    return out


def _columns(b: Body, thickness: float, back: bool,
             flat: float | None) -> tuple:
    """(x0, y0, heights) of a body over one face of the board, on iron_reach's
    lattice. `flat`: the height to give an outline that is only a slab."""
    rasterise(b, iron_reach.CELL)
    top = b.cells.any(axis=2)
    n = b.cells.shape[2]
    if back:
        z = (np.argmax(b.cells, axis=2) + b.org[2]) * iron_reach.CELL
        high = -thickness - z
    else:
        z = (n - np.argmax(b.cells[:, :, ::-1], axis=2) + b.org[2]) * iron_reach.CELL
        high = z
    if flat is not None:
        high = np.full(top.shape, flat)
    return b.org[0], b.org[1], np.where(top, high, 0.0)


def _parts_json(parts: Path | None) -> Path | None:
    """parts.json, which says who solders a part, if it is there."""
    if parts is None or parts.is_file():
        return parts
    f = parts / "parts.json"
    return f if f.is_file() else None


def iron_blocked(pcb: Path, bg, solids, thickness: float, heights: dict,
                 hand_built: bool = False, parts_json: Path | None = None
                 ) -> tuple[list[dict], dict]:
    """body_blocks_iron: the pads soldered by hand that no iron gets to past
    the bodies round them. The parts soldered by hand are check_iron_room's."""
    import check_iron_room
    import tht_solder
    classes, _ = tht_solder.parts_of(pcb, bg, parts_json)
    hand = check_iron_room.by_hand(bg, classes, tht_solder.papers(pcb),
                                   hand_built)[0]
    pads = check_iron_room.iron_pads(bg, hand)
    if not pads:
        return [], {}
    grounds, unknown = {}, set()
    for side, back in (("F.Cu", False), ("B.Cu", True)):
        at = np.array([p.center for _, s, p in pads if s == side])
        cols = {}
        for b in solids:
            high = heights.get(b.ref) if b.outline else (
                -thickness - b.box[2] if back else b.box[5])
            if b.outline and (b.back != back or high is None):
                if b.back == back:
                    unknown.add(b.ref)
                continue
            box = (b.box[0], b.box[1], b.box[3], b.box[4])
            if iron_reach.near_enough(box, high, at):
                cols[b.ref] = _columns(b, thickness, back,
                                       high if b.outline else None)
        if cols:
            grounds[side] = iron_reach.Ground(cols)
    rows, facts = iron_reach.judge(pads, grounds)
    viols = []
    for r in rows:
        ref, by, n = r["ref"], r["by"][:3], len(r["pads"])
        viols.append(checklib.violation(
            SCRIPT, "warning", r["at"], r["side"], None, [ref, *by],
            f"{ref}: too little room for a soldering iron at pad{'s' if n > 1 else ''} "
            f"{', '.join(r['pads'])}: {' and '.join(by)} "
            f"stand{'s' if len(by) == 1 else ''} too close and too high. An "
            f"ordinary long conical tip ({iron_reach.TIP_MM:g} mm on a "
            f"{2 * iron_reach.SHANK_R:g} mm shank) was tried from every side "
            f"and tilt, with {iron_reach.ROOM_MM:g} mm of room round it from "
            f"{iron_reach.SLIM_MM:g} mm up the tip. Fix: move {ref} out of the "
            "slot or leave more room beside it",
            SCRIPT, kind="body_blocks_iron"))
    return viols, {"iron": {"hand_parts": len(hand), **facts,
                            "blocked": len(rows),
                            "height_unknown": sorted(unknown)}}


def allowed_off_board(constraints: dict | None) -> set[str]:
    out = set()
    mech = (constraints or {}).get("mechanical") or {}
    for e in mech.get("allow_off_board") or []:
        refs, why = e.get("refs") or [], e.get("why") or ""
        if not refs or not why:
            raise checklib.CheckError(
                "mechanical.allow_off_board entries need refs and a why:"
                f" {e}")
        out.update(refs)
    return out


def check(pcb: Path, constraints: dict | None = None, model_dirs=(),
          parts_dir: Path | None = None, hand_built: bool = False):
    bg = geom.load_board(pcb)
    thickness = float(bg.thickness or 1.6)
    allow = allowed_pairs(constraints)
    off_ok = allowed_off_board(constraints)
    limits = height_limits(constraints)
    stack = board_stack(constraints)
    values = _values(pcb)
    drawn = drawn_edges(pcb, parts_dir)
    place = placelib.PlaceModel(pcb)
    local = _models_local(pcb, model_dirs)
    synthetic, raised, exempt, why_not, raise_facts = raise_parts(
        local[0], place, constraints, socket_heights())
    parts, facts = bodies(pcb, thickness, model_dirs, local)
    for b in parts:
        b.synthetic = b.ref in synthetic
    modelled = {b.ref for b in parts}
    no_model = [r for r, f in sorted(place.footprints.items())
                if r not in modelled and not SKIP_UNJUDGED.match(r)
                and "board_only" not in f.attrs and f.pads]
    outlines = outline_bodies(
        pcb, thickness, {*no_model} - {*why_not} - place.dup_refs
        - {*raise_facts["standoff_unstated"]}, place)
    solids = [*parts, *outlines]
    viols: list[dict] = []

    def tall(b: Body) -> bool:
        return b.height(thickness) >= TALL_MM

    used_allow = {}

    # pairs whose boxes come within reach
    order = sorted(solids, key=lambda b: b.box[0])
    pairs = []
    for i, a in enumerate(order):
        for b in order[i + 1:]:
            if b.box[0] > a.box[3] + TIGHT_MM:
                break
            if all(a.box[k] <= b.box[k + 3] + TIGHT_MM
                   and b.box[k] <= a.box[k + 3] + TIGHT_MM for k in (1, 2)) \
                    and frozenset((a.ref, b.ref)) not in exempt:
                pairs.append((a, b))
    for b in solids:
        rasterise(b)
    for a, b in pairs:
        if a.vox != b.vox:             # the finer part follows the coarser
            fine, coarse = (a, b) if a.vox < b.vox else (b, a)
            keep = (fine.cells, fine.org, fine.vox, fine.sealed)
            rasterise(fine, coarse.vox)
            _pair(a, b, thickness, allow, used_allow, tall, viols, raised)
            fine.cells, fine.org, fine.vox, fine.sealed = keep
        else:
            _pair(a, b, thickness, allow, used_allow, tall, viols, raised)

    # own courtyard, the outline, the holes
    import shapely
    outline = bg.outline
    screw = holes(pcb)
    for b in solids:
        if b.synthetic:            # drawn from a height, not the part's shape
            continue
        _over_holes(b, screw, thickness, viols)
        if b.outline:              # the courtyard is drawn round it already
            continue
        lo, hi = (b.box[2], -thickness - SEAT_MM) if b.back \
            else (SEAT_MM, b.box[5])
        pts = silhouette(b, lo, hi)
        fp = place.footprints.get(b.ref)
        cy = check_courtyard.courtyard_abs(fp) if fp is not None else None
        if cy is not None:
            own = pts
            if (outline is not None and len(pts)
                    and (EDGE_REFS.match(b.ref) or b.ref in drawn)):
                on = shapely.contains_xy(outline, pts[:, 0], pts[:, 1])
                own = pts[on]
            d, at = _past(own, cy)
            if d > COURTYARD_SLACK_MM + b.vox:
                viols.append(checklib.violation(
                    SCRIPT, "warning", (float(at[0]), float(at[1])),
                    "B.Cu" if b.back else "F.Cu", None, [b.ref],
                    f"{b.ref}: the 3D body stands {d:.2f} mm outside its own "
                    "courtyard, so nothing placing a part beside it can see "
                    "that much of it. Fix: draw the courtyard to the part's "
                    "real outline in the library, or fix the model if the "
                    "drawing disagrees",
                    SCRIPT, kind="body_past_courtyard", past_mm=round(d, 2)))
        fpid = fp.fpid if fp is not None else ""
        if (outline is not None and not EDGE_REFS.match(b.ref)
                and b.ref not in off_ok
                and not EDGE_PART.search(f"{fpid} {values.get(b.ref, '')}")):
            d, at = _past(pts, outline)
            dr = drawn.get(b.ref)
            if dr is None and d > OFF_BOARD_MM:
                viols.append(checklib.violation(
                    SCRIPT, "warning", (float(at[0]), float(at[1])),
                    "B.Cu" if b.back else "F.Cu", None, [b.ref],
                    f"{b.ref}: the 3D body overhangs the board edge by "
                    f"{d:.2f} mm and isn't a connector",
                    SCRIPT, kind="body_off_board", past_mm=round(d, 2)))
            elif dr is not None and d > dr["overhang_mm"] + max(
                    OFF_BOARD_MM, dr["tol_mm"]):
                viols.append(checklib.violation(
                    SCRIPT, "warning", (float(at[0]), float(at[1])),
                    "B.Cu" if b.back else "F.Cu", None, [b.ref],
                    f"{b.ref}: the 3D body overhangs the board edge by "
                    f"{d:.2f} mm; its drawing ({dr['record']}.json "
                    f"mechanical.edge) puts its front "
                    f"{dr['overhang_mm']:.2f} mm past the edge",
                    SCRIPT, kind="body_off_board", past_mm=round(d, 2),
                    drawing_overhang_mm=dr["overhang_mm"]))

    stack_viols, stack_rows = stacked(stack, place.footprints, local[0])
    viols += stack_viols

    over, limit_rows = over_height(parts, limits, thickness, raised)
    viols += over

    blocked, iron = iron_blocked(
        pcb, bg, solids, thickness, drawn_heights(pcb, parts_dir),
        hand_built, _parts_json(parts_dir))
    viols += blocked

    no_model = sorted({*no_model, *why_not})
    by_outline = {b.ref for b in outlines}
    connectors = [r for r in no_model if CONNECTOR_REFS.match(r)]
    if connectors:
        flat = [r for r in connectors if r in by_outline]
        none = [r for r in connectors if r not in by_outline]
        said = []
        if none:
            said.append(f"{' '.join(none)}: these connectors' bodies were "
                        "checked against nothing.")
        if flat:
            said.append(f"{' '.join(flat)}: only the body outline drawn on "
                        "the board was checked, so a part that sticks out "
                        "higher up isn't seen.")
        viols.append(checklib.violation(
            SCRIPT, "warning", None, None, None, connectors,
            f"No readable 3D model. {' '.join(said)} A connector is where a "
            "body clash costs most. Fix: add the models",
            SCRIPT, kind="body_unjudged"))
    # after the warning above: these models were read, only not their plastic
    for e, row in zip(stack, stack_rows):
        if e.get("body_mm") is not None and row["model_body_mm"] is None:
            why_not.setdefault(
                e["ref"], "board_stack body_mm was not compared: no plastic "
                "height could be read from the 3D model")
    no_model = sorted({*no_model, *why_not})
    facts = {k: v for k, v in facts.items() if v}
    return viols, {
        **facts, **iron, "bodies": len(parts), "pairs_compared": len(pairs),
        "open_shells": sorted(b.ref for b in parts if not b.sealed),
        "allowed_overlaps": used_allow,
        "tallest_mm": round(max((b.height(thickness) for b in parts),
                                default=0.0), 2),
        "not_judged": [r for r in no_model if r not in by_outline],
        **({"judged_by_outline": sorted(by_outline)} if by_outline else {}),
        **({"board_stack": stack_rows} if stack else {}),
        **({"height_limits": limit_rows,
            "height_not_judged": sorted({*no_model, *synthetic})}
           if limits else {}),
        **({"not_judged_why": why_not} if why_not else {}),
        **{k: v for k, v in raise_facts.items() if v},
        **({"drawn_edges": {r: d["overhang_mm"] for r, d in drawn.items()}}
           if parts_dir is not None else {}),
    }


def _what(b: Body) -> str:
    return "drawn outline (it has no 3D model)" if b.outline else "3D body"


def _over_holes(b: Body, screw, thickness: float, viols: list) -> None:
    """body_over_hole for one body against every mounting hole."""
    for ref, x, y, drill in screw:
        if ref == b.ref:
            continue
        r = drill * HEAD_RADIUS_X / 2
        if (x + r < b.box[0] or x - r > b.box[3]
                or y + r < b.box[1] or y - r > b.box[4]):
            continue
        c0 = silhouette(b, -1e3, 1e3)          # the drill, any height
        d0 = np.hypot(c0[:, 0] - x, c0[:, 1] - y) if len(c0) else np.empty(0)
        near = (-thickness - HEAD_HEIGHT_MM, -thickness) if b.back \
            else (0.0, HEAD_HEIGHT_MM)
        c1 = silhouette(b, *near)              # the head, up to its height
        d1 = np.hypot(c1[:, 0] - x, c1[:, 1] - y) if len(c1) else np.empty(0)
        if (len(d0) and d0.min() < drill / 2) or (len(d1) and d1.min() < r):
            viols.append(checklib.violation(
                SCRIPT, "error", (x, y), "B.Cu" if b.back else "F.Cu",
                None, [ref, b.ref],
                f"{b.ref}'s {_what(b)} stands in mounting hole {ref}'s screw "
                f"column (a {drill:g} mm hole wants {r * 2:.1f} mm clear "
                f"up to {HEAD_HEIGHT_MM:g} mm). Fix: move the part or the "
                "hole", SCRIPT, kind="body_over_hole"))


def _pair(a, b, thickness, allow, used_allow, tall, viols,
          raised=None) -> None:
    got = overlap(a, b)
    key = frozenset((a.ref, b.ref))
    layer = "B.Cu" if a.back and b.back else "F.Cu"
    if got is not None and got[0].any():
        shared, lo = got
        vox = a.vox
        # the board's own material is no clash: pins pass through holes there
        k0 = int(math.ceil((-thickness + BOARD_BAND_MM) / vox)) - lo[2]
        k1 = int(math.floor(-BOARD_BAND_MM / vox)) - lo[2]
        if k1 > k0:
            shared = shared.copy()
            shared[:, :, max(k0, 0):max(k1, 0)] = False
        if shared.any():
            depth = thickness_mm(shared, vox)
            cells = np.argwhere(shared)
            c0 = (cells.min(0) + lo) * vox
            c1 = (cells.max(0) + lo + 1) * vox
            span = (c1 - c0).round(2).tolist()
            where = {"x": [round(float(c0[0]), 2), round(float(c1[0]), 2)],
                     "y": [round(float(c0[1]), 2), round(float(c1[1]), 2)],
                     "z": [round(float(c0[2]), 2), round(float(c1[2]), 2)]}
            pos = (float(c0[0] + c1[0]) / 2, float(c0[1] + c1[1]) / 2)
            if depth >= max(CLASH_MM, 2.5 * vox):
                if key in allow and (allow[key][1] is None
                                     or depth <= allow[key][1] + vox):
                    used_allow[f"{a.ref}+{b.ref}"] = allow[key][0]
                    return
                up = [r for r in (a.ref, b.ref) if r in (raised or {})]
                if up:
                    m, other = up[0], b.ref if up[0] == a.ref else a.ref
                    viols.append(checklib.violation(
                        SCRIPT, "error", pos, layer, None, [a.ref, b.ref],
                        f"{m} {raised[m]}, and {other} reaches into it: they "
                        f"share material {depth:.2f} mm thick at x "
                        f"{where['x']}, y {where['y']}, z {where['z']} above "
                        "the board. KiCad draws a plugged-in module at the "
                        "board, so its courtyard can't show this. Fix: move "
                        f"{other} out from under {m}, use a lower part, or "
                        "taller sockets",
                        SCRIPT, kind="body_under_module", depth_mm=depth,
                        overlap=where))
                    return
                flat = [r.ref for r in (a, b) if r.outline]
                if flat:
                    viols.append(checklib.violation(
                        SCRIPT, "error", pos, layer, None, [a.ref, b.ref],
                        f"{a.ref} and {b.ref} stand in the same place: "
                        f"{depth:.2f} mm of overlap at x {where['x']}, y "
                        f"{where['y']}. {' and '.join(flat)} "
                        f"{'has' if len(flat) == 1 else 'have'} no 3D model, "
                        "so this reads the body outline the footprint draws. "
                        "Fix: move a part, or correct the outline from the "
                        "drawing. Deliberate nesting goes in constraints "
                        "mechanical.allow_body_overlap with a why",
                        SCRIPT, kind="body_clash", depth_mm=depth,
                        overlap=where, by_outline=flat))
                    return
                viols.append(checklib.violation(
                    SCRIPT, "error", pos, layer, None, [a.ref, b.ref],
                    f"{a.ref} and {b.ref}: the 3D bodies share material "
                    f"{depth:.2f} mm thick at x {where['x']}, y {where['y']}, "
                    f"z {where['z']} above the board. Check the drawings; if "
                    "the models are right the parts don't fit. Fix: move a "
                    "part. Deliberate nesting goes in constraints "
                    "mechanical.allow_body_overlap with a why",
                    SCRIPT, kind="body_clash", depth_mm=depth, overlap=where))
                return
            if (not a.sealed or not b.sealed) and sorted(span)[1] >= 1.0 \
                    and key not in allow:
                viols.append(checklib.violation(
                    SCRIPT, "warning", pos, layer, None, [a.ref, b.ref],
                    f"{a.ref} and {b.ref}: surfaces of a model that isn't a "
                    f"closed solid cross at x {where['x']}, y {where['y']}, "
                    f"z {where['z']}; the depth can't be measured. Look at it",
                    SCRIPT, kind="body_contact", overlap=where))
                return
    if tall(a) and tall(b) and a.back == b.back and key not in allow:
        gap = gap_mm(a, b, TIGHT_MM)
        if gap is not None and gap < TIGHT_MM:
            pos = ((a.pos[0] + b.pos[0]) / 2, (a.pos[1] + b.pos[1]) / 2)
            viols.append(checklib.violation(
                SCRIPT, "warning", pos, layer, None, [a.ref, b.ref],
                f"{a.ref} and {b.ref}: two tall bodies stand {gap:.2f} mm "
                f"apart (under {TIGHT_MM} mm). Through-hole parts lean as "
                "they're soldered, and a jack touching its neighbour takes "
                "plug force", SCRIPT, kind="body_tight", gap_mm=gap))


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--constraints")
    ap.add_argument("--parts", help="the workspace parts dir (extractions): "
                    "a part whose drawing puts its front past the PCB edge "
                    "may overhang that far")
    ap.add_argument("--model-dir", action="append", default=[],
                    help="more *.3dshapes dirs to look a missing model up in")
    ap.add_argument("--hand-built", action="store_true",
                    help="every part is soldered by hand, whatever the papers "
                    "say (body_blocks_iron)")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    cons = checklib.load_json(args.constraints, "constraints") \
        if args.constraints else None
    viols, facts = check(pcb, cons, args.model_dir,
                         Path(args.parts) if args.parts else None,
                         args.hand_built)
    return checklib.report(SCRIPT, pcb, viols, **facts,
                           nothing_to_judge=None if facts.get("bodies")
                           or facts.get("judged_by_outline") else
                           "no 3D model could be read"), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

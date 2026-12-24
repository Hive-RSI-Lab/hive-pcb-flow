"""power_corridor.py - is there room on the placement for each power path's
copper?

check_current and check_power_path measure copper that is already drawn, so a
placement that leaves no way through for a wide net is found out at P8, when
the parts can no longer move (hive-pcb-flow #1874: a three-phase motor drive
reached P8 with 52 check_current errors, its bus and phase necks a third to a
half of the width they needed, and a late rework took it from 61 to 59). This
asks the question from the pads alone, before any track is drawn.

For each planned power path (check_power_path.planned_paths: declared
"power_paths", else each "power" budget from its source to the other power
parts) the width is check_current's own IPC-2152 number. The free copper of a
layer is what is inside the outline less the edge margin, and outside every
other net's pad (a through pad on all layers), every unplated hole, every
no-track or no-pour rule area, and any inner layer region the plane plan gives
to another net; each of those is grown by the board's clearance. Tracks and
fills already on the board are not looked at: they can be redrawn, a part's
place cannot. The first PAD_EXIT_MM round a pad may be narrower, as in
check_current.

Each path is asked from both sides:

  enough     a corridor of the full width, on one layer or shared out over
             several, is found and drawn on the grid
  too little the narrowest cut through ALL the free copper on ALL layers (max
             flow = min cut) is under what the path needs. That is an upper
             bound: every free square millimetre given to this one net, with
             free stitching between layers, still would not carry it. No route
             can fix it; a part has to move.

Then the paths are reserved together, the widest first, each on what the others
left (and in other orders when one does not fit). A path that fits alone but in
no order fits with the rest is reported with the nets that took the room. That
one is a search and not a proof: another order or shape may still fit.

Both answers lean to the generous side: a lane may land anywhere on a pad's
exit area, stitching between layers costs nothing, and pours of GND on the
outer layers are taken to give way.

Narrow paths (under MIN_NEED_MM on an outer layer) are left to the router.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

MIN_NEED_MM = 1.0       # narrower than this is ordinary routing
PAD_EXIT_MM = 1.0       # check_current.PAD_EXIT_MAX_MM
EDGE_MM = 0.3           # copper to board edge
CELL_MIN_MM = 0.2
CELLS_MAX = 60000       # per layer: a 120 x 100 mm board comes to 0.45 mm
NEED_CELLS = 6          # aim for this many cells across the narrowest path
ORDERS_MAX = 8
#: 8-neighbour edge weights (Cauchy-Crofton) so a cut costs its length at any
#: angle, and not the staircase a 4-neighbour grid counts; NORM lifts the
#: weakest angle to 1, which keeps the cut an upper bound (within 9%)
_W_AXIS, _W_DIAG = math.pi / 8, math.pi / 8 / math.sqrt(2)
_NORM = 1.0 / (_W_AXIS + 2 * _W_DIAG)
_FLOW_SCALE = 2000      # integer capacities, per cell width of 1 oz copper


class Field:
    """The free copper of a placement on a grid, net by net."""

    def __init__(self, bg, constraints: dict, clearance: float,
                 cell_mm: float | None = None, need_mm: float = 2.0):
        self.bg, self.clr = bg, clearance
        x0, y0, x1, y1 = bg.outline.bounds
        area = (x1 - x0) * (y1 - y0)
        self.cell = cell_mm or max(CELL_MIN_MM, min(need_mm / NEED_CELLS, 0.5),
                                   math.sqrt(area / CELLS_MAX))
        c = self.cell
        self.x0, self.y0 = x0, y0
        self.nx = max(3, int(math.ceil((x1 - x0) / c)))
        self.ny = max(3, int(math.ceil((y1 - y0) / c)))
        xs = x0 + (np.arange(self.nx) + 0.5) * c
        ys = y0 + (np.arange(self.ny) + 0.5) * c
        self.gx, self.gy = np.meshgrid(xs, ys)
        self.layers = list(bg.copper_layers)
        self.cu = {ly: float(bg.stackup.copper_thickness[ly])
                   for ly in self.layers}
        self.planes = self._plane_regions(constraints)
        self.common = {ly: self._common(ly) for ly in self.layers}
        #: per layer: (net, ref, mask window) of every pad grown by clearance
        self.pads = {ly: [] for ly in self.layers}
        for pad in bg.pads_of():
            grown = pad.poly.buffer(clearance)
            for ly in self.layers:
                if pad.kind == "thru_hole" or pad.on(ly):
                    self.pads[ly].append((pad.net, pad.ref, self._win(grown)))
        self._free: dict = {}

    # -- rasters ----------------------------------------------------------
    def _slice(self, bounds):
        c = self.cell
        i0 = max(0, int((bounds[1] - self.y0) / c) - 1)
        i1 = min(self.ny, int((bounds[3] - self.y0) / c) + 2)
        j0 = max(0, int((bounds[0] - self.x0) / c) - 1)
        j1 = min(self.nx, int((bounds[2] - self.x0) / c) + 2)
        return slice(i0, max(i0, i1)), slice(j0, max(j0, j1))

    def _win(self, poly):
        """(slices, mask) of the cells whose centre is in `poly`."""
        sl = self._slice(poly.bounds)
        shapely.prepare(poly)
        return sl, shapely.contains_xy(poly, self.gx[sl], self.gy[sl])

    def mask(self, poly):
        m = np.zeros((self.ny, self.nx), bool)
        if not poly.is_empty:
            sl, w = self._win(poly)
            m[sl] |= w
        return m

    def _plane_regions(self, constraints):
        """{inner layer: [(net, region)]} from the plane plan, or the zones."""
        inner = [ly for ly in self.layers if not self.bg.stackup.is_outer(ly)]
        if not inner:
            return {}
        import checklib
        import planes_gen
        out: dict = {}
        try:
            plan, _meta = planes_gen.build_plan(self.bg, constraints)
        except checklib.CheckError:
            return out      # planes_gen reports its own plan's faults
        for p in plan:
            if p["layer"] in inner:
                out.setdefault(p["layer"], []).append(
                    (p["net"], planes_gen._shape(p)))
        return out

    def _common(self, ly):
        """Free of everything that blocks every net."""
        m = self.mask(self.bg.outline.buffer(-EDGE_MM))
        for pad in self.bg.npth:
            if not (pad.net and pad.on(ly)):
                sl, w = self._win((pad.drill_poly or pad.poly)
                                  .buffer(self.clr))
                m[sl] &= ~w
        for area in self.bg.rule_areas + self.bg.footprint_rule_areas:
            if ly in area["layers"] and "not_allowed" in (
                    area["flags"].get("tracks"),
                    area["flags"].get("copperpour")):
                sl, w = self._win(area["outline"])
                m[sl] &= ~w
        return m

    def free(self, net: str):
        """{layer: mask} of the copper `net` could have, alone."""
        if net in self._free:
            return self._free[net]
        out = {}
        for ly in self.layers:
            m = self.common[ly].copy()
            others = [r for n, r in self.planes.get(ly, []) if n != net]
            mine = [r for n, r in self.planes.get(ly, []) if n == net]
            for r in others:
                m &= ~self.mask(r)
            for r in mine:          # an own plane set into another net's
                m |= self.common[ly] & self.mask(r)
            for n, _ref, (sl, w) in self.pads[ly]:
                if n != net or not n:
                    m[sl] &= ~w
            out[ly] = m
        self._free[net] = out
        return out

    def terminal(self, net: str, ref: str):
        """{layer: mask} of the pads of `ref` on `net`, grown by the exit."""
        polys: dict = {ly: [] for ly in self.layers}
        for pad in self.bg.pads_of(net=net, ref=ref):
            for ly in self.layers:
                # a stitching via beside an SMD pad reaches every layer
                polys[ly].append(pad.poly.buffer(PAD_EXIT_MM))
        return {ly: self.mask(shapely.union_all(ps)) if ps
                else np.zeros((self.ny, self.nx), bool)
                for ly, ps in polys.items()}

    def at(self, i, j):
        return (round(self.x0 + (j + 0.5) * self.cell, 2),
                round(self.y0 + (i + 0.5) * self.cell, 2))


def disc(mask, r_mm: float, cell: float):
    """`mask` grown by r_mm."""
    from scipy import ndimage
    if r_mm <= 0 or not mask.any():
        return mask.copy()
    return ndimage.distance_transform_edt(~mask) * cell <= r_mm


def lane(field: Field, ly: str, free, src, dst, width: float):
    """A corridor `width` wide on layer `ly` from src to dst through `free`:
    the mask of its copper, or None."""
    from scipy import ndimage
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    c = field.cell
    ok = free[ly] | ((src[ly] | dst[ly]) & field.common[ly])
    pad = np.pad(ok, 1)
    # a centre cell's distance to the nearest blocked cell's edge
    dist = ndimage.distance_transform_edt(pad)[1:-1, 1:-1] * c - c / 2
    spine = dist >= width / 2 - c / 2
    # the corridor ends where its copper covers the pad's exit area
    a = spine & disc(src[ly], width / 2, c)
    b = spine & disc(dst[ly], width / 2, c)
    if not a.any() or not b.any():
        return None
    lab, _n = ndimage.label(spine, structure=np.ones((3, 3)))
    both = set(np.unique(lab[a])) & set(np.unique(lab[b])) - {0}
    if not both:
        return None
    keep = np.isin(lab, list(both))
    a, b = a & keep, b & keep
    idx = -np.ones(keep.shape, int)
    n = int(keep.sum())
    idx[keep] = np.arange(n)
    rows, cols, w = [], [], []
    for (p, q), cost in _neighbours(idx, 1.0, math.sqrt(2)):
        rows.append(p)
        cols.append(q)
        w.append(np.full(len(p), cost))
    # a super source beside every start cell
    sa = idx[a]
    rows.append(np.full(len(sa), n))
    cols.append(sa)
    w.append(np.full(len(sa), 1e-6))
    g = coo_matrix((np.concatenate(w),
                    (np.concatenate(rows), np.concatenate(cols))),
                   shape=(n + 1, n + 1)).tocsr()
    d, pred = dijkstra(g, directed=False, indices=n, return_predecessors=True)
    ends = idx[b]
    k = ends[np.argmin(d[ends])]
    if not np.isfinite(d[k]):
        return None
    path = np.zeros(n + 1, bool)
    while k != n and k >= 0:
        path[k] = True
        k = pred[k]
    line = np.zeros(keep.shape, bool)
    line[keep] = path[:n]
    return disc(line, width / 2, c) & ok


def _neighbours(idx, axis, diag):
    """Pairs of live grid cells with the weight of their edge."""
    for (di, dj), wt in (((0, 1), axis), ((1, 0), axis),
                         ((1, 1), diag), ((1, -1), diag)):
        i1 = idx[:idx.shape[0] - di, :]
        i2 = idx[di:, :]
        if dj == 1:
            i1, i2 = i1[:, :-1], i2[:, 1:]
        elif dj == -1:
            i1, i2 = i1[:, 1:], i2[:, :-1]
        ok = (i1 >= 0) & (i2 >= 0)
        yield (i1[ok], i2[ok]), wt


def corridor(field: Field, free, src, dst, area_mm2: float):
    """The full cross-section on as few layers as it takes: [(layer, width,
    mask)], or None. A share per layer is that layer's part of the area."""
    order = sorted(field.layers, key=lambda ly: -field.cu[ly])
    for k in range(1, len(order) + 1):
        if k == 1:
            for ly in order:
                w = area_mm2 / field.cu[ly]
                m = lane(field, ly, free, src, dst, w)
                if m is not None:
                    return [(ly, w, m)]
            continue
        # widest lane each layer can give, found by halving
        got, left = [], area_mm2
        for ly in order:
            best = _widest(field, ly, free, src, dst, left / field.cu[ly])
            if best:
                got.append((ly, best[0], best[1]))
                left -= best[0] * field.cu[ly]
                if left <= 1e-9:
                    return got
        return None
    return None


def _widest(field, ly, free, src, dst, top: float):
    """The widest lane up to `top` on this layer: (width, mask) or None."""
    m = lane(field, ly, free, src, dst, top)
    if m is not None:
        return top, m
    lo, hi, best = 0.0, top, None
    while hi - lo > max(field.cell / 2, top / 32):
        mid = (lo + hi) / 2
        m = lane(field, ly, free, src, dst, mid)
        if m is None:
            hi = mid
        else:
            lo, best = mid, (mid, m)
    return best


def widest_cut(field: Field, net: str, free, src, dst):
    """(area_mm2, layer -> width_mm of the narrowest cut, (x, y, layer) of its
    middle): the most copper cross-section `free` can offer from src to dst."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import breadth_first_order, maximum_flow
    from scipy import ndimage
    live = {ly: free[ly] | ((src[ly] | dst[ly]) & field.common[ly])
            for ly in field.layers}
    n, idx = 0, {}
    for ly in field.layers:
        m = live[ly]
        ix = -np.ones(m.shape, int)
        ix[m] = np.arange(n, n + int(m.sum()))
        idx[ly] = ix
        n += int(m.sum())
    s, t = n, n + 1
    big = 2 ** 29
    rows, cols, caps = [], [], []
    for ly in field.layers:
        scale = _FLOW_SCALE * _NORM * field.cu[ly] / 0.035
        for (p, q), wt in _neighbours(idx[ly], _W_AXIS, _W_DIAG):
            cap = np.full(len(p), int(math.ceil(wt * scale)))
            rows += [p, q]
            cols += [q, p]
            caps += [cap, cap]
        for end, node, out in ((src, s, True), (dst, t, False)):
            k = idx[ly][end[ly] & live[ly]]
            nn = np.full(len(k), node)
            rows.append(nn if out else k)
            cols.append(k if out else nn)
            caps.append(np.full(len(k), big))
    for up, dn in zip(field.layers, field.layers[1:]):
        # free stitching wherever both layers are free (any two layers with a
        # free cell between them; a blocked layer in between is skipped below)
        ok = (idx[up] >= 0) & (idx[dn] >= 0)
        p, q = idx[up][ok], idx[dn][ok]
        rows += [p, q]
        cols += [q, p]
        caps += [np.full(len(p), big)] * 2
    for a in range(len(field.layers)):
        for b in range(a + 2, len(field.layers)):
            ok = (idx[field.layers[a]] >= 0) & (idx[field.layers[b]] >= 0)
            for mid in field.layers[a + 1:b]:
                ok &= idx[mid] < 0
            p, q = idx[field.layers[a]][ok], idx[field.layers[b]][ok]
            rows += [p, q]
            cols += [q, p]
            caps += [np.full(len(p), big)] * 2
    g = coo_matrix((np.concatenate(caps).astype(np.int32),
                    (np.concatenate(rows).astype(np.int32),
                     np.concatenate(cols).astype(np.int32))),
                   shape=(n + 2, n + 2)).tocsr()
    res = maximum_flow(g, s, t)
    per_mm2 = _FLOW_SCALE / 0.035 / field.cell      # capacity per mm2
    area = res.flow_value / per_mm2
    if res.flow_value >= big:
        return math.inf, {}, None
    left = (g - res.flow).tocsr()
    left.data[left.data < 0] = 0
    left.eliminate_zeros()
    seen = np.zeros(n + 2, bool)
    seen[breadth_first_order(left, s, directed=True,
                             return_predecessors=False)] = True
    widths, spots = {}, []
    for ly in field.layers:
        ix = idx[ly]
        near = (ix >= 0) & seen[np.maximum(ix, 0)]
        rim = near & ndimage.binary_dilation((ix >= 0) & ~near)
        if rim.any():
            part = rim.sum() * field.cell
            widths[ly] = round(float(part), 2)
            ii, jj = np.nonzero(rim)
            k = np.argmin((ii - ii.mean()) ** 2 + (jj - jj.mean()) ** 2)
            spots.append((part * field.cu[ly], ly, field.at(ii[k], jj[k])))
    if not spots:
        # nothing to cut: the two ends share no free copper at all
        ii, jj = np.nonzero(np.any([src[ly] for ly in field.layers], axis=0))
        k = len(ii) // 2
        return area, {}, (*field.at(ii[k], jj[k]), field.layers[0])
    _c, ly, (x, y) = max(spots)
    return area, widths, (x, y, ly)


def paths(bg, constraints: dict, dt: float = 10.0,
          whole_rails: bool = False,
          open_loads: dict | None = None) -> list[dict]:
    """The planned power paths worth a corridor, widest first, one per (net,
    pair): each with need_mm (outer layer) and area_mm2. With `whole_rails`,
    also the rails whose loads' draws are not known: from the sources to those
    loads taken together (`sources` and `rest`), at the rail's current, and
    to each of `open_loads` ({net: refs}) by itself: room to the nearest load
    says nothing about one behind a narrow gap."""
    import check_current
    import check_power_path
    outer = bg.copper_layers[0]
    cu = float(bg.stackup.copper_thickness[outer])
    best: dict = {}
    budget = {e.get("net"): e for e in constraints.get("power") or []}
    groups: list = []
    for row in check_power_path.planned_paths(bg, constraints, [], dt,
                                              groups=groups):
        entry = budget.get(row["net"]) or {}
        # an IC on a rail with a tap budget draws the tap, not the rail
        row["to_ic"] = check_power_path._kind(row["to"]) in \
            check_power_path.IC_KINDS
        if row["to_ic"] and entry.get("tap_current_a") and \
                row["origin"] == "constraints power budget":
            row = {**row, "current_a": float(entry["tap_current_a"])}
        need = check_current.required_width_mm(row["current_a"], row["dt_c"],
                                               cu)
        if need < MIN_NEED_MM or row["from"] == row["to"]:
            continue
        key = (row["net"], *sorted((row["from"], row["to"])))
        if key not in best or need > best[key]["need_mm"]:
            best[key] = {**row, "need_mm": round(float(need), 3),
                         "area_mm2": need * cu}
    for g in groups if whole_rails else ():
        need = check_current.required_width_mm(g["rail_a"], g["dt_c"], cu)
        if g["rest"] and need >= MIN_NEED_MM:
            ends = {"from": " + ".join(g["sources"]),
                    "to": " + ".join(g["rest"])}
            best[(g["net"], "rail")] = {
                "net": g["net"], **ends, "sources": g["sources"],
                "rest": g["rest"], "current_a": g["rail_a"],
                "dt_c": g["dt_c"], "origin": "constraints power budget",
                "need_mm": round(float(need), 3), "area_mm2": need * cu}
            for ref in (open_loads or {}).get(g["net"], ()):
                if ref in g["rest"] and len(g["rest"]) > 1:
                    best[(g["net"], "rail", ref)] = {
                        **best[(g["net"], "rail")], "to": ref, "rest": [ref],
                        "one_of_rail": True}
    return sorted(best.values(), key=lambda r: (-r["need_mm"], r["net"],
                                                r["from"], r["to"]))


def judge(bg, constraints: dict, clearance: float,
          cell_mm: float | None = None, whole_rails: bool = False,
          open_loads: dict | None = None) -> dict:
    """Every power path's room: {cell_mm, clearance_mm, paths: [row]}. A row's
    `room` is "ok", "shared" (fits alone, not with the others), "none" (the
    placement cannot carry it) or "unproven" (the narrowest cut is wide enough
    but no drawn corridor was found, e.g. a pin field crossed by many thin
    strands) or "unplaced" (an end is not on the board yet), with room_mm, at, layer, and lanes."""
    rows = paths(bg, constraints, whole_rails=whole_rails,
                 open_loads=open_loads)
    if not rows:
        return {"cell_mm": None, "clearance_mm": clearance, "paths": []}
    field = Field(bg, constraints, clearance, cell_mm,
                  need_mm=min(r["need_mm"] for r in rows))
    cu0 = field.cu[field.layers[0]]
    for r in rows:
        free = field.free(r["net"])
        r["_src"], r["_dst"] = (
            _either(field.terminal(r["net"], ref) for ref in refs)
            for refs in (r.get("sources") or [r["from"]],
                         r.get("rest") or [r["to"]]))
        if not (_any(r["_src"]) and _any(r["_dst"])):
            # a part still off the board: legality reports that
            r["room"], r["room_mm"] = "unplaced", None
            continue
        got = corridor(field, free, r["_src"], r["_dst"], r["area_mm2"])
        r["room"], r["room_mm"] = "ok", r["need_mm"]
        if got is None:
            area, widths, spot = widest_cut(field, r["net"], free,
                                            r["_src"], r["_dst"])
            r["cut_mm"] = widths
            if spot:
                r["at"], r["layer"] = [float(spot[0]), float(spot[1])], spot[2]
            r["room_mm"] = round(min(float(area) / cu0, 999.0), 2)
            # one cell of doubt on each layer the cut crosses
            slack = sum(field.cell * field.cu[ly] for ly in widths) \
                if widths else 0.0
            r["room"] = "none" if area + slack < r["area_mm2"] \
                else "unproven"
    # the rail's own row stands for it: its parts share one current
    _share(field, [r for r in rows if r["room"] == "ok"
                   and not r.get("one_of_rail")])
    for r in rows:
        r.pop("_src")
        r.pop("_dst")
        r["area_mm2"] = round(float(r["area_mm2"]), 4)
    return {"cell_mm": round(field.cell, 3), "clearance_mm": clearance,
            "paths": rows}


def _either(terminals) -> dict:
    """Several parts' terminals taken as one."""
    first, *more = terminals
    out = dict(first)
    for masks in more:
        for ly, m in masks.items():
            out[ly] = out[ly] | m
    return out


def _any(masks: dict) -> bool:
    return any(m.any() for m in masks.values())


def _reserve(field: Field, rows: list[dict]):
    """Lay the rows' corridors in this order: [(row, lanes or None)]."""
    taken: dict = {}            # net -> {layer: mask}
    out = []
    for r in rows:
        free = {ly: m.copy() for ly, m in field.free(r["net"]).items()}
        for net, by in taken.items():
            if net != r["net"]:
                for ly, m in by.items():
                    free[ly] &= ~disc(m, field.clr, field.cell)
        got = corridor(field, free, r["_src"], r["_dst"], r["area_mm2"])
        out.append((r, got))
        for ly, _w, m in got or []:
            by = taken.setdefault(r["net"], {})
            by[ly] = by[ly] | m if ly in by else m
    return out


def _share(field: Field, rows: list[dict]):
    order, best, tried = list(rows), None, set()
    while order and len(tried) < ORDERS_MAX:
        key = tuple(id(r) for r in order)
        if key in tried:
            break
        tried.add(key)
        laid = _reserve(field, order)
        bad = [r for r, got in laid if got is None]
        if best is None or len(bad) < len(best[1]):
            best = (laid, bad)
        if not bad:
            break
        order = bad + [r for r in order if r not in bad]
    if not best:
        return
    laid, bad = best
    for r, got in laid:
        if got is None:
            r["room"] = "shared"
            r["with"] = _rivals(field, r, laid)
        else:
            r["lanes"] = [{"layer": ly, "width_mm": round(w, 2)}
                          for ly, w, _m in got]


def _rivals(field, r, laid) -> list[str]:
    """The nets whose lanes stand on the corridor this row has alone."""
    got = corridor(field, field.free(r["net"]), r["_src"], r["_dst"],
                   r["area_mm2"]) or []
    out = set()
    for other, lanes in laid:
        if other["net"] == r["net"]:
            continue
        for ly, _w, m in lanes or []:
            if any(ly == l2 and (m & m2).any() for l2, _w2, m2 in got):
                out.add(other["net"])
    return sorted(out)

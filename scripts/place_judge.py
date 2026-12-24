#!/usr/bin/env python3
"""place_judge.py - is this placement good enough to route? A verdict from
numbers, so that nobody has to judge the arrangement by eye.

Each judge gives {verdict: pass|fail|unjudged, value, limit, unit, why, worst,
basis}. `basis` says what kind of evidence it is: `rule` (geometry against a
stated limit), `calculated` (a model, never measured) or `calibrated` (a limit
read off boards that were routed). A judge without its inputs is `unjudged`
and names what is missing; the board's verdict is then `unjudged`, never pass.

  legal      parts, connectors, balls and supply capacitors against the rules
             (place_metrics)
  wiring     track area the unrouted nets ask for against what the signal
             layers have, per window of the board
  escape     signals leaving each BGA side against the tracks that fit there
  fast       length and loss of every pair with a loss budget, and clashes:
             pairs whose straight paths still cross on one layer after sharing
             them over two. With `swap_groups` it also looks for a lane order
             with fewer
  power      the widest copper path left between the parts against each
             supply's current (place_metrics' corridors); a board whose every
             declared supply fits an ordinary track passes
  heat       board and junction temperature with every declared part running

Wiring: each net's minimum spanning tree, every branch spread over both its
L-shaped paths, charged (width + clearance) x length. Nets with a zone, a
plane-fed supply and ground are left out: they are poured. A window's supply is
the signal layers times its area, less the pads on it. Routers never fill the
whole of that: `--wiring-limit` (default WIRING_LIMIT, or WIRING_LIMIT_TWO on
a board with at most two signal layers) is the highest value seen on routed
boards (`--calibrate`), so under it is known to be possible, and
over it has not been seen to route. It does not see vias, layer changes or
length matching.

Power asks for width, not length: a path that only fits the long way round
still passes.

Inputs: constraints.placement.judge
  {"signal_layers": ["F.Cu", ...],        # needed for wiring and escape
   "via_mm": 0.45,                        # pad of the vias under a BGA
   "loss": {"db_per_mm": 0.068, "max_db": 7.3, "fixed_db": 1.5,
            "min_rate_mbps": 20000, "source": "...",
            "swap_groups": [["TX1", "TX2"], ...]},  # lanes free to trade
   "ambient_c": 45, "h_w_m2k": 20,        # both faces together
   "airflow_lfm": 400, "airflow_source": "...",   # past sinks with ref_lfm
   "heat_source": "..."}
and constraints.thermal (check_thermal's entries). A heatsink (or a module's
cage) that names the airflow its figure holds at, `ref_lfm`, is scaled to
airflow_lfm, and the judge reports the airflow each such part needs. A
required airflow is a condition of the pass, listed in `conditions`: somebody
has to provide it and measure it.

CLI: place_judge.py BOARD.kicad_pcb [--constraints F] [--decoupling F]
       [--out report.json] [--map map.png]
     place_judge.py --calibrate ROUTED.kicad_pcb ... [--out F]
Exit: 0 pass, 1 fail or unjudged, 2 error. Pure Python, no pcbnew.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import checklib  # noqa: E402
import geom  # noqa: E402
import placelib  # noqa: E402

CELL_MM = 1.0        # demand grid
VIA_MM = 0.45        # pad of a via under a BGA, unless via_mm says otherwise
WINDOW_MM = 5.0      # a crowded spot narrower than this can be routed around
# Finished boards measured with `--calibrate` (2026-12-23 and 24). Four signal
# layers: Glasgow revD1 0.65, ButterStick 0.59, ULX3S 0.46, OrangeCrab 0.28.
# Two: HackRF One 1.00, LumenPnP motherboard 0.81, then 0.65, 0.56, 0.34, 0.11
# (and 0.86 on a board this tool judged itself, so it proves nothing here).
# Boards with two layers for tracks are filled further, so they have a limit of
# their own: the fullest board of each kind that people sell. More is not
# proven impossible, only not seen there.
WIRING_LIMIT = 0.65
WIRING_LIMIT_TWO = 1.00
WIRING_NEXT_TWO = 0.81    # over this only one sold board shows it can be done
# a net this wide (track + clearance) is laid as a shape on one layer, and the
# power judge looks for its room; charged as a track it filled its own spot
SHAPE_MM = 1.0
# a part with a heatsink still warms the board; charged on top of the sink's
# share, so neither the part nor its neighbours are flattered
BOARD_SHARE = 0.2
GND_NAMES = {"GND", "AGND", "DGND", "PGND", "GNDA", "GNDD"}


def result(verdict, value, limit, unit, why, basis, worst=None, **extra):
    return {"verdict": verdict, "value": checklib.rnd(value, 3)
            if isinstance(value, float) else value, "limit": limit,
            "unit": unit, "why": why, "basis": basis,
            "worst": worst or [], **extra}


def unjudged(why: str):
    return result("unjudged", None, None, None, why, None)


# ------------------------------------------------------------------ inputs
def poured_nets(model, constraints: dict) -> set[str]:
    """Nets a plane or pour carries: zones, plane-fed supplies, ground."""
    nets = {z.net for z in model.bg.zones_of() if z.net}
    for row in constraints.get("power") or []:
        if row.get("plane_fed"):
            nets.add(row.get("net"))
    for net in model.nets_with_pads():
        if net and net.rsplit("/", 1)[-1].upper() in GND_NAMES:
            nets.add(net)
    return nets


def pitches(pcb: Path, nets) -> dict[str, float]:
    """{net: track width + clearance, mm}: the Default class's, times
    place_anneal's per-net factor."""
    import json
    import place_anneal
    base = 0.4
    try:
        ns = json.loads(pcb.with_suffix(".kicad_pro").read_text(
            encoding="utf-8")).get("net_settings") or {}
        d = next(c for c in ns.get("classes") or []
                 if c.get("name") == "Default")
        base = float(d.get("track_width") or 0.2) + \
            float(d.get("clearance") or 0.2)
    except (OSError, ValueError, StopIteration, TypeError):
        pass
    units = place_anneal.net_pitch_units(pcb, nets)
    return {n: base * units.get(n, 1.0) for n in nets}


def shapes(pitch: dict[str, float]) -> set[str]:
    return {n for n, mm in pitch.items() if mm >= SHAPE_MM}


# ------------------------------------------------------------------ wiring
def _box_mean(a: np.ndarray, k: int) -> np.ndarray:
    """Mean over a k x k window, windows wholly on the grid only."""
    k = min(k, *a.shape)
    c = np.pad(a, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    return (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]) / (k * k)


def _strip(grid, a, b, fixed, along_x, x0, y0, weight):
    """Add weight x length of one axis-parallel run to the grid's cells."""
    lo, hi = sorted((a, b))
    o, p = (x0, y0) if along_x else (y0, x0)
    ny, nx = grid.shape
    n, m = (nx, ny) if along_x else (ny, nx)
    j = min(m - 1, max(0, int((fixed - p) / CELL_MM)))
    i0 = min(n - 1, max(0, int((lo - o) / CELL_MM)))
    i1 = min(n - 1, max(0, int((hi - o) / CELL_MM)))
    for i in range(i0, i1 + 1):
        run = min(hi, o + (i + 1) * CELL_MM) - max(lo, o + i * CELL_MM)
        if run > 0:
            grid[(j, i) if along_x else (i, j)] += weight * run


def wiring_grid(model, lines, pitch, nets_out, signal_layers):
    """(used fraction per window, window origin index, x0, y0)."""
    from shapely.geometry import box
    from shapely.prepared import prep
    if model.outline.is_empty:
        raise checklib.CheckError("the board has no closed outline: how much "
                                  "room its tracks have is not known")
    x0, y0, x1, y1 = model.outline.bounds
    nx = max(1, math.ceil((x1 - x0) / CELL_MM))
    ny = max(1, math.ceil((y1 - y0) / CELL_MM))
    demand = np.zeros((ny, nx))
    for net, edges in lines.items():
        if net in nets_out:
            continue
        w = pitch.get(net, 0.4) / 2       # half to each L
        for (ax, ay), (bx, by) in edges:
            _strip(demand, ax, bx, ay, True, x0, y0, w)
            _strip(demand, ay, by, bx, False, x0, y0, w)
            _strip(demand, ay, by, ax, False, x0, y0, w)
            _strip(demand, ax, bx, by, True, x0, y0, w)
    inside = prep(model.outline)
    on = np.zeros((ny, nx))
    for j in range(ny):
        for i in range(nx):
            c = box(x0 + i * CELL_MM, y0 + j * CELL_MM,
                    x0 + (i + 1) * CELL_MM, y0 + (j + 1) * CELL_MM)
            if inside.contains(c):
                on[j, i] = 1.0
            elif inside.intersects(c):
                on[j, i] = model.outline.intersection(c).area / CELL_MM ** 2
    supply = on * CELL_MM ** 2 * len(signal_layers)
    sig = set(signal_layers)
    for p in model.bg.pads_of():
        n = len(sig & set(p.layers))
        if not n:
            continue
        area = p.size[0] * p.size[1]
        hw, hh = p.poly.bounds[2] - p.poly.bounds[0], \
            p.poly.bounds[3] - p.poly.bounds[1]
        i0 = int((p.center[0] - hw / 2 - x0) / CELL_MM)
        i1 = int((p.center[0] + hw / 2 - x0) / CELL_MM)
        j0 = int((p.center[1] - hh / 2 - y0) / CELL_MM)
        j1 = int((p.center[1] + hh / 2 - y0) / CELL_MM)
        cells = [(j, i) for j in range(max(0, j0), min(ny, j1 + 1))
                 for i in range(max(0, i0), min(nx, i1 + 1))]
        for c in cells:
            supply[c] -= n * area / len(cells)
    supply = np.maximum(supply, 0.0)
    k = max(1, round(WINDOW_MM / CELL_MM))
    d, s = _box_mean(demand, k), _box_mean(supply, k)
    full = len(signal_layers) * CELL_MM ** 2
    # a sliver of board at a corner is not a window
    ratio = np.where(s > 0.15 * full, d / np.maximum(s, 1e-9), 0.0)
    return ratio, k, x0, y0


def _spots(ratio, k, x0, y0, n=5):
    """The n fullest windows, no two overlapping."""
    left = ratio.copy()
    out = []
    for _ in range(n):
        j, i = np.unravel_index(int(left.argmax()), left.shape)
        v = float(left[j, i])
        if v <= 0:
            break
        out.append({"at": [checklib.rnd(x0 + (i + k / 2) * CELL_MM),
                           checklib.rnd(y0 + (j + k / 2) * CELL_MM)],
                    "value": checklib.rnd(v, 3)})
        left[max(0, j - k + 1):j + k, max(0, i - k + 1):i + k] = 0
    return out


def parts_at(model, at, half) -> list[str]:
    from shapely.geometry import box
    b = box(at[0] - half, at[1] - half, at[0] + half, at[1] + half)
    hits = [(f.extents_abs().intersection(b).area, f.ref)
            for f in model.footprints.values()]
    return [r for a, r in sorted(hits, reverse=True) if a > 0][:8]


def judge_wiring(model, lines, pitch, poured, signal_layers, limit):
    if not signal_layers:
        return unjudged("constraints.placement.judge.signal_layers is missing"
                        ": how many layers carry tracks is not known"), None
    grid = wiring_grid(model, lines, pitch, poured | shapes(pitch),
                       signal_layers)
    if limit is None:
        limit = WIRING_LIMIT_TWO if len(set(signal_layers)) <= 2 \
            else WIRING_LIMIT
    worst = _spots(*grid)
    for w in worst:
        w["parts"] = parts_at(model, w["at"], WINDOW_MM / 2)
    top = worst[0]["value"] if worst else 0.0
    over = int((grid[0] > limit).sum())
    why = (f"the fullest {WINDOW_MM:g} mm window needs {top:.0%} of its track "
           f"area; {limit:.0%} is known to route on {len(set(signal_layers))} "
           "signal layers (see WIRING_LIMIT)")
    if limit == WIRING_LIMIT_TWO and WIRING_NEXT_TWO < top <= limit:
        why += (f"; over {WIRING_NEXT_TWO:.0%} only one sold two-layer board, "
                "the HackRF One, shows it can be done")
    return result("pass" if top <= limit else "fail", float(top), limit,
                  "of the track area", why, "calibrated", worst,
                  windows_over=over,
                  signal_layers=list(signal_layers)), grid


# ------------------------------------------------------------------ escape
def judge_escape(model, lines, pitch, poured, signal_layers, via=VIA_MM):
    """Signals leaving each side of a BGA against the tracks that fit between
    the vias of its outermost row, on every signal layer. Under balls too
    close for a track between vias of that size it cannot tell."""
    import bgalib
    if not signal_layers:
        return unjudged("constraints.placement.judge.signal_layers is missing")
    bgas = bgalib.find_bgas(model.bg)
    rows = []
    for b in bgas:
        pads = [p for p in model.bg.pads_of() if p.ref == b.ref]
        xs, ys = [p.center[0] for p in pads], [p.center[1] for p in pads]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        need = dict.fromkeys(("left", "right", "top", "bottom"), 0.0)
        for net in {p.net for p in pads if p.net and p.net not in poured}:
            for a, c in lines.get(net, ()):
                ins = [x0 <= q[0] <= x1 and y0 <= q[1] <= y1 for q in (a, c)]
                if ins[0] == ins[1]:
                    continue
                q = c if ins[0] else a
                dx = (q[0] - cx) / max(x1 - x0, 1e-6)
                dy = (q[1] - cy) / max(y1 - y0, 1e-6)
                side = ("right" if dx > 0 else "left") if abs(dx) > abs(dy) \
                    else ("bottom" if dy > 0 else "top")
                need[side] += pitch.get(net, 0.4)
        gap = b.pitch - via
        track = min((pitch[n] for n in {p.net for p in pads}
                     if n in pitch and n not in poured), default=0.4)
        # whole tracks between two vias; half a pitch stands for the
        # clearance on the far side of the last one
        fit = max(int((gap - track / 2) / track + 1e-6), 0)
        if not fit and any(need.values()):
            return unjudged(
                f"{b.ref}: {via:g} mm vias under {b.pitch:g} mm balls leave "
                f"{max(gap, 0):.2f} mm, too little for a {track:.2f} mm "
                "track and clearance; state the via it will use in "
                "constraints.placement.judge.via_mm, or prove the escape "
                "with route_escape.py")
        for side, mm in need.items():
            span = (y1 - y0) if side in ("left", "right") else (x1 - x0)
            n = max(1, round(span / b.pitch))
            room = n * fit * track * len(signal_layers)
            rows.append({"part": b.ref, "side": side,
                         "need_mm": checklib.rnd(mm),
                         "room_mm": checklib.rnd(room),
                         "value": checklib.rnd(mm / room, 3) if mm else 0.0})
    if not rows:
        return result("pass", 0, 1.0, "of the tracks that fit", "no BGA",
                      "calculated")
    rows.sort(key=lambda r: -r["value"])
    top = rows[0]
    return result("pass" if top["value"] <= 1 else "fail", top["value"], 1.0,
                  "of the tracks that fit",
                  f"{top['part']}'s {top['side']} side is the fullest",
                  "calculated", rows[:4])


# -------------------------------------------------------------------- fast
def _pair_path(lines, dp):
    """(length, segment) of the longer leg, the pair's own pads only."""
    legs = []
    for net in (dp["p"], dp["n"]):
        edges = lines.get(net) or []
        legs.append(sum(abs(a[0] - b[0]) + abs(a[1] - b[1])
                        for a, b in edges))
    edges = max((lines.get(dp["p"]) or [()]), key=lambda e: math.dist(*e)
                if e else 0)
    return max(legs), edges


def clashes(cross, names) -> tuple[int, dict]:
    """(fewest crossings left on one layer, {name: 0|1}) with every pair on
    one of two layers. Exact to 14 crossing pairs, greedy flips above."""
    adj = {n: set() for n in names}
    for a, b in cross:
        adj[a].add(b)
        adj[b].add(a)
    busy = [n for n in names if adj[n]]
    if not busy:
        return 0, {}
    ix = {n: i for i, n in enumerate(busy)}
    pairs = [(ix[a], ix[b]) for a, b in cross]
    if len(busy) <= 14:
        k = np.arange(2 ** (len(busy) - 1))
        left = sum(((k >> a) & 1) == ((k >> b) & 1) for a, b in pairs)
        best = int(np.argmin(left))
        return int(left[best]), {n: (best >> i) & 1 for n, i in ix.items()}
    side = dict.fromkeys(busy, 0)
    moved = True
    while moved:
        moved = False
        for n in busy:
            same = sum(side[m] == side[n] for m in adj[n])
            if 2 * same > len(adj[n]):
                side[n] ^= 1
                moved = True
    return sum(side[a] == side[b] for a, b in cross), side


def _crossing(segs) -> list:
    from shapely.geometry import LineString
    ls = [(n, LineString(s)) for n, s in segs]
    return [[a, b] for i, (a, sa) in enumerate(ls) for b, sb in ls[i + 1:]
            if sa.crosses(sb)]


def better_order(segs: dict, groups) -> dict | None:
    """The swap of far ends inside `swap_groups` that leaves the fewest
    clashes, or None when the order is already as good. One group at a time,
    twice round; groups of at most 5."""
    import itertools
    now = dict(segs)
    first = clashes(_crossing(now.items()), list(now))[0]
    best, taken = (first, len(_crossing(now.items()))), {n: n for n in now}
    for _ in range(2):
        for g in groups:
            g = [n for n in g if n in now]
            if not 2 <= len(g) <= 5:
                continue
            base, was = dict(now), dict(taken)
            for perm in itertools.permutations(g):
                t = dict(base)
                for n, m in zip(g, perm):
                    t[n] = (base[m][0], base[n][1])
                x = _crossing(t.items())
                c = (clashes(x, list(t))[0], len(x))
                if c < best:
                    best, now = c, t
                    taken = {**was, **{n: was[m] for n, m in zip(g, perm)}}
    if best[0] >= first:
        return None
    return {"clashes": best[0], "crossings": best[1],
            "take_ball_of": {n: m for n, m in taken.items() if n != m}}


def _bga_first(model, seg):
    """The segment with its busier part's end first (a swap moves balls)."""
    def pins(q):
        return max((len(model.footprints[p.ref].pads)
                    for p in model.bg.pads_of()
                    if p.ref in model.footprints
                    and math.dist(p.center, q) < 0.05), default=0)
    return seg if pins(seg[0]) >= pins(seg[1]) else (seg[1], seg[0])


def judge_fast(model, lines, constraints, cfg):
    loss = cfg.get("loss")
    if not loss:
        if not constraints.get("diff_pairs"):
            return result("pass", 0, None, "dB", "no declared pairs",
                          "calculated")
        return unjudged("constraints.placement.judge.loss is missing: no loss "
                        "per mm and no budget to hold the pairs to")
    room = loss["max_db"] - loss.get("fixed_db", 0.0)
    rows, segs = [], []
    for dp in constraints.get("diff_pairs") or []:
        if (dp.get("data_rate_mbps") or 0) < loss.get("min_rate_mbps", 0):
            continue
        mm, seg = _pair_path(lines, dp)
        db = mm * loss["db_per_mm"]
        rows.append({"pair": dp["base"], "length_mm": checklib.rnd(mm),
                     "loss_db": checklib.rnd(db), "value": checklib.rnd(
                         db / room if room > 0 else 999.0, 3)})
        if seg:
            segs.append((dp["base"], _bga_first(model, seg)))
    if not rows:
        return result("pass", 0, None, "dB", "no pair is that fast",
                      "calculated")
    cross = _crossing(segs)
    left, side = clashes(cross, [n for n, _ in segs])
    order = better_order(dict(segs), loss.get("swap_groups") or []) \
        if left else None
    rows.sort(key=lambda r: -r["value"])
    top = rows[0]
    bad = top["value"] > 1 or left > 0
    why = (f"{top['pair']} is the longest at {top['length_mm']} mm; "
           f"{len(cross)} crossings, {left} of them left on one layer after "
           "the pairs are shared over two")
    if order:
        why += (f"; swapping {len(order['take_ball_of'])} lanes leaves "
                f"{order['clashes']}")
    return result("fail" if bad else "pass", top["loss_db"],
                  checklib.rnd(room), "dB", why, "calculated", rows[:4],
                  clashes=left, crossing=cross,
                  second_layer=sorted(n for n, v in side.items() if v),
                  better_order=order, source=loss.get("source"))


# -------------------------------------------------------------------- heat
def scaled(theta, ref, lfm):
    """A sink's C/W at another airflow. Forced convection goes with speed to
    the power 0.5 (smooth) to 0.8 (turbulent); take the pessimistic one."""
    return theta * (ref / lfm) ** (0.8 if lfm < ref else 0.5)


def needed_lfm(theta, ref, other, power, room):
    """The airflow at which power x (scaled theta + other) equals room."""
    want = room / power - other if power else math.inf
    if want <= 0:
        return None
    x = theta / want
    return ref * (x ** (1 / 0.8) if x < 1 else x ** (1 / 0.5))


def sink_row(row, e, cfg):
    """Fill a heatsink part's temperature; the reason it can't, or None."""
    hs, amb, p = e["heatsink"], cfg["ambient_c"], row["power_w"]
    theta = float(hs.get("theta_sa_c_w") or 0)
    other = sum(float(hs.get(key) or 0) for key in (
        "theta_jc_c_w", "interface_c_w", "spreading_c_w"))
    ref = hs.get("ref_lfm")
    if ref:
        need = needed_lfm(theta, float(ref), other, p,
                          float(e.get("tj_max_c", 105)) - amb)
        row["needs_lfm"] = None if need is None else math.ceil(need)
        lfm = cfg.get("airflow_lfm")
        if not lfm:
            return (f"{e['ref']} needs {row['needs_lfm']} LFM of air at "
                    f"{amb} C; placement.judge.airflow_lfm is not stated")
        if not cfg.get("airflow_source"):
            return "placement.judge.airflow_lfm has no airflow_source"
        theta = scaled(theta, float(ref), float(lfm))
    row["sink_c_w"] = checklib.rnd(theta + other, 2)
    row["t_c"] = amb + p * (theta + other)
    return None


def judge_heat(model, constraints, cfg):
    entries = constraints.get("thermal")
    if not entries:
        return unjudged("constraints.thermal is missing: no part's heat is "
                        "stated"), None
    if cfg.get("ambient_c") is None or cfg.get("h_w_m2k") is None:
        return unjudged("constraints.placement.judge needs ambient_c and "
                        "h_w_m2k (the air at the board)"), None
    import thermalfv
    x0, y0, x1, y1 = model.outline.bounds
    nx = max(2, math.ceil((x1 - x0) / CELL_MM))
    ny = max(2, math.ceil((y1 - y0) / CELL_MM))
    cu = model.bg.stackup.copper_thickness
    layers = model.bg.copper_layers
    sig = set(cfg.get("signal_layers") or [])
    # a signal layer is mostly bare: its ground fill is not laid yet
    k = sum(float(cu[ly]) * 1e-3 * thermalfv.K_CU *
            (0.3 if ly in sig else 0.8) for ly in layers) + \
        1.6e-3 * thermalfv.K_FR4
    q = np.zeros((ny, nx))
    rows, missing = [], []
    for e in entries:
        f = model.footprints.get(e["ref"])
        if f is None:
            missing.append(e["ref"])
            continue
        p = float(e["power_w"])
        row = {"part": e["ref"], "power_w": p}
        if e.get("heatsink"):
            why = sink_row(row, e, cfg)
            if why:
                return unjudged(why), None
        bx = f.extents_abs().bounds
        i0, i1 = sorted((int((bx[0] - x0) / CELL_MM),
                         int((bx[2] - x0) / CELL_MM)))
        j0, j1 = sorted((int((bx[1] - y0) / CELL_MM),
                         int((bx[3] - y0) / CELL_MM)))
        s = np.s_[max(0, j0):min(ny, j1 + 1), max(0, i0):min(nx, i1 + 1)]
        q[s] += (BOARD_SHARE if "sink_c_w" in row else 1) * p / q[s].size
        if "sink_c_w" not in row:
            row["cells"] = s
        rows.append(row)
    if missing:
        return unjudged("constraints.thermal names parts that are not on the "
                        f"board: {', '.join(missing)}"), None
    t = thermalfv.solve_plane(np.full((ny, nx), k), cfg["h_w_m2k"], q,
                              CELL_MM * 1e-3, t_amb=cfg["ambient_c"])
    by = {e["ref"]: e for e in entries}
    for r in rows:
        e = by[r["part"]]
        s = r.pop("cells", None)
        if s is not None:
            # board to junction: the entry's own figure, else 5 C/W
            r["t_c"] = float(t[s].max()) + r["power_w"] * \
                float(e.get("theta_jb_c_w", 5.0))
        r["limit_c"] = float(e.get("tj_max_c", 105))
        r["margin_c"] = checklib.rnd(r["limit_c"] - r["t_c"], 1)
        r["t_c"] = checklib.rnd(r["t_c"], 1)
    rows.sort(key=lambda r: r["margin_c"])
    top = rows[0]
    blown = [r["part"] for r in rows if "needs_lfm" in r]
    conditions = [f"{cfg['airflow_lfm']} LFM past {', '.join(blown)} "
                  f"({cfg['airflow_source']})"] if blown else []
    return result("pass" if top["margin_c"] >= 0 else "fail", top["t_c"],
                  top["limit_c"], "C", f"{top['part']} has the least margin, "
                  f"{top['margin_c']} C" + "".join(
                      f"; holds only with {c}" for c in conditions),
                  "calculated", rows[:5], conditions=conditions,
                  board_max_c=checklib.rnd(float(t.max()), 1),
                  source=cfg.get("heat_source")), (t, x0, y0)


# ------------------------------------------------------- legality and power
def no_width_needed(bg, constraints: dict) -> dict | None:
    """The pass for a board whose every declared supply fits an ordinary
    track (under MIN_NEED_MM) even at the whole rail's current, or None.
    The thinnest layer that carries tracks counts: inner copper is often half
    as thick. Without a declared current there is nothing to say it of."""
    import check_current
    import power_corridor
    judge = (constraints.get("placement") or {}).get("judge") or {}
    layer = min(judge.get("signal_layers") or bg.copper_layers,
                key=lambda n: bg.stackup.copper_thickness[n])
    cu = float(bg.stackup.copper_thickness[layer])
    entries = [*(constraints.get("power") or []),
               *(constraints.get("power_paths") or [])]
    if not entries or any(not e.get("current_a") for e in entries):
        return None
    need, net = max((check_current.required_width_mm(
        float(e["current_a"]), float(e.get("dt_c") or 10.0), cu),
        str(e.get("net"))) for e in entries)
    if need >= power_corridor.MIN_NEED_MM:
        return None
    return result("pass", 0, 0, "supply paths too narrow",
                  f"no declared supply needs a {power_corridor.MIN_NEED_MM:g} "
                  f"mm path: the widest, {net}, needs {need:.2f} mm on "
                  f"{layer} at its whole current", "calculated")


def judge_metrics(pcb, cpath, dpath, bg, constraints):
    import place_metrics
    violations, metrics = place_metrics.collect(pcb, cpath, dpath, 2.0)
    bad = [v for v in place_metrics.illegal(violations)
           if v.get("kind") != "courtyard_missing"]
    legal = result("fail" if bad else "pass", len(bad), 0, "faults",
                   "parts, connectors, balls and supply capacitors",
                   "rule", [{"what": v.get("msg", "")[:160],
                             "parts": v.get("refs", [])} for v in bad[:8]])
    if not dpath:
        legal["why"] += "; no decoupling file, so capacitors not judged"
        if legal["verdict"] == "pass":
            legal["verdict"] = "unjudged"
    paths = (metrics.get("power_corridors") or {}).get("paths") or []
    if not paths:
        return legal, no_width_needed(bg, constraints) or unjudged(
            "no supply path with a known source and load was found: declare "
            "each supply's current_a in constraints.power"), metrics
    rows = [{"net": p["net"], "from": p["from"], "to": p["to"],
             "need_mm": p["need_mm"], "room_mm": p.get("room_mm"),
             "value": checklib.rnd(p["need_mm"] / p["room_mm"], 3)
             if p.get("room_mm") else None, "room": p.get("room")}
            for p in paths]
    tight = [r for r in rows if r["room"] != "ok"]
    unknown = [r for r in tight if r["room_mm"] is None]
    verdict = "pass" if not tight else (
        "unjudged" if len(unknown) == len(tight) else "fail")
    power = result(verdict, len(tight), 0, "supply paths too narrow",
                   f"{len(rows)} paths carry enough current to need width",
                   "calculated", (tight or rows)[:6])
    return legal, power, metrics


def overall(judges: dict) -> str:
    v = {j["verdict"] for j in judges.values()}
    return "fail" if "fail" in v else "unjudged" if "unjudged" in v else "pass"


def judge_board(pcb: Path, cpath: Path | None, dpath: Path | None,
                wiring_limit: float | None = None):
    constraints = checklib.load_json(cpath, "constraints") if cpath else {}
    cfg = (constraints.get("placement") or {}).get("judge") or {}
    model = placelib.PlaceModel(pcb)
    layers = cfg.get("signal_layers") or []
    unknown = set(layers) - set(model.bg.copper_layers)
    if unknown:
        raise checklib.CheckError("placement.judge.signal_layers names layers "
                                  f"the board has not: {sorted(unknown)}")
    lines = placelib.flight_lines(model)
    poured = poured_nets(model, constraints)
    pitch = pitches(pcb, list(lines))
    legal, power, metrics = judge_metrics(pcb, cpath, dpath, model.bg,
                                          constraints)
    wiring, grid = judge_wiring(model, lines, pitch, poured, layers,
                                wiring_limit)
    heat, tmap = judge_heat(model, constraints, cfg)
    judges = {"legal": legal, "wiring": wiring,
              "escape": judge_escape(model, lines, pitch, poured, layers,
                                     cfg.get("via_mm") or VIA_MM),
              "fast": judge_fast(model, lines, constraints, cfg),
              "power": power, "heat": heat}
    signal = {n: e for n, e in lines.items() if n not in poured}
    facts = {"wire_mm": checklib.rnd(sum(math.dist(a, b)
                                         for e in signal.values()
                                         for a, b in e)),
             "crossings_signal": metrics["crossings_signal"]["count"]}
    return judges, facts, (model, grid, tmap)


def calibrate(pcb: Path) -> dict:
    """The wiring value of a routed board: its signal layers are the ones that
    carry at least 5 % of its track length."""
    model = placelib.PlaceModel(pcb)
    if model.outline.is_empty:      # an edge that does not close: the tracks'
        from shapely.geometry import box        # own extent stands in for it
        from shapely.ops import unary_union
        tracks = unary_union([t.shape for t in model.bg.tracks_of()])
        if not tracks.is_empty:
            model.outline = box(*tracks.bounds)
    on: dict[str, float] = {}
    for t in model.bg.tracks_of():
        on[t.layer] = on.get(t.layer, 0.0) + t.shape.length
    total = sum(on.values())
    if not total:
        raise checklib.CheckError(f"{pcb} has no tracks to calibrate on")
    layers = [ly for ly in model.bg.copper_layers
              if on.get(ly, 0) >= 0.05 * total]
    lines = placelib.flight_lines(model)
    poured = poured_nets(model, {})
    pitch = pitches(pcb, list(lines))
    ratio, k, x0, y0 = wiring_grid(model, lines, pitch,
                                   poured | shapes(pitch), layers)
    return {"board": str(pcb), "signal_layers": layers,
            "track_mm": checklib.rnd(total),
            "value": checklib.rnd(float(ratio.max()), 3),
            "worst": _spots(ratio, k, x0, y0, 3)}


def draw(path: Path, model, grid, tmap, limit):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    n = (grid is not None) + (tmap is not None)
    if not n:
        return
    fig, axes = plt.subplots(n, 1, figsize=(11, 5.2 * n), squeeze=False)
    axes = list(axes[:, 0])

    def base(ax, title):
        for f in model.footprints.values():
            x, y = f.extents_abs().exterior.xy
            ax.plot(x, y, color="0.25", lw=0.4)
        x, y = model.outline.exterior.xy
        ax.plot(x, y, color="k", lw=1.2)
        ax.set_aspect("equal")
        ax.set_title(title)

    if grid is not None:
        ratio, k, x0, y0 = grid
        ax = axes.pop(0)
        ny, nx = ratio.shape
        o = (k - 1) / 2 * CELL_MM
        im = ax.imshow(100 * ratio, origin="upper", cmap="YlOrRd", vmin=0,
                       vmax=100 * limit, extent=(
                           x0 + o, x0 + o + nx * CELL_MM,
                           y0 + o + ny * CELL_MM, y0 + o))
        fig.colorbar(im, ax=ax, label="% of track area needed")
        base(ax, "Wiring: how full each spot would be "
                 f"(limit {limit:.0%})")
    if tmap is not None:
        t, x0, y0 = tmap
        ax = axes.pop(0)
        ny, nx = t.shape
        im = ax.imshow(t, origin="upper", cmap="inferno", extent=(
            x0, x0 + nx * CELL_MM, y0 + ny * CELL_MM, y0))
        fig.colorbar(im, ax=ax, label="board temperature, C (calculated)")
        base(ax, "Heat")
    fig.tight_layout()
    fig.savefig(path, dpi=110)


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("pcb", type=Path, nargs="+")
    ap.add_argument("--constraints")
    ap.add_argument("--decoupling")
    ap.add_argument("--wiring-limit", type=float)
    ap.add_argument("--calibrate", action="store_true")
    ap.add_argument("--map", type=Path)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    for p in a.pcb:
        if not p.is_file():
            raise checklib.CheckError(f"no board {p}")
    if a.calibrate:
        rows = [calibrate(p) for p in a.pcb]
        return {"script": "place_judge", "status": "pass",
                "calibration": rows,
                "highest": max(r["value"] for r in rows)}, a.out
    if len(a.pcb) != 1:
        raise checklib.CheckError("one board at a time, or --calibrate")
    import place_metrics
    pcb = a.pcb[0]
    cpath = place_metrics._sidecar(pcb, a.constraints, "constraints.json")
    dpath = place_metrics._sidecar(pcb, a.decoupling, "decoupling.json")
    judges, facts, pics = judge_board(pcb, cpath, dpath, a.wiring_limit)
    if a.map:
        draw(a.map, *pics, judges["wiring"].get("limit"))
    verdict = overall(judges)
    return {"script": "place_judge",
            "status": "pass" if verdict == "pass" else "violations",
            "verdict": verdict, "board": str(pcb), "judges": judges,
            "facts": facts}, a.out


def main(argv=None) -> int:
    return checklib.cli_wrap("place_judge", lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

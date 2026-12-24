"""Join a BGA's supply balls to their inner planes with dog-bone vias.

    supply_balls.py --pcb B [--ref U1,U2] [--nets GND,+1V8] [--dry-run]
                    [--width +0V85=0.25 ...] [--time-limit 50]
                    [--out-report R.json]

route_escape leaves the power and ground balls alone and stitch_vias skips
ball grids, so after the signals have fanned out these balls have no via.
Placing them one at a time runs out of holes: the vias share one lattice (at
1.0 mm pitch and 0.5 mm hole to hole every site is taken or lost whole). This
picks all of them at once, as one integer program (scipy's HiGHS):

- a ball is OPEN when none of its net's copper it is joined to is a fill on
  an inner layer. Its net must have such a fill under the field;
- a via may sit half a pitch from the balls (or up to 0.2 mm off that spot),
  clear of every other net's copper, holes and via keep-outs, off the net's
  own SMD pads, and inside the net's inner fill;
- a ball gets a straight wire on its own layer to such a via, to a via of its
  net that already reaches the plane, or to the next ball of its net;
- at most BALLS_PER_WIRE balls feed through one wire, and a power via shared
  by balls costs more than a ground one, so vias are shared only when short;
- a power ball left open costs twice a ground ball (a part has many grounds).

Existing copper is never moved. The vias and wires are added to a copy, the
zones refilled and DRC run there. The board is replaced only if every planned
ball now reaches its plane, no ball that did has lost it (a row of new holes
can cut a plane), and no DRC error type grew.

A ball it can't place is a supply_ball_open warning that says what stands in
its four nearest spots, nets named: move those (a slow signal's via, mostly)
and run it again. A 0.5 mm field has no room for a via between balls: use
route_escape --plane-balls (filled vias in the pads, a paid fab option).

Run it after route_escape and the planes' pours, before the slow signals take
the spots. Then run power_width: it judges what each via and wire carries.

Exit 0 clean, 1 balls left open or a check failed, 2 error.
"""
from __future__ import annotations

import argparse
import collections
import math
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union
from shapely.strtree import STRtree

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import bgalib  # noqa: E402
import check_ratings  # noqa: E402
import checklib  # noqa: E402
import env  # noqa: E402
import geom  # noqa: E402
import plane_repair  # noqa: E402
import route_escape  # noqa: E402
import stitch_vias  # noqa: E402
from checklib import CheckError  # noqa: E402

SLACK_MM = 0.002           # over the rule: a coordinate rounds to 1 um
WIRE_MM = 0.2              # a ball's wire, unless --width or the land is less
OFFSETS_MM = (0.0, 0.1, 0.2)
REACH = 1.2                # longest ball to via wire, in pitches
BALLS_PER_WIRE = 6
COST_OPEN = {"ground": 20.0, "power": 40.0}
# a new via beats a wire to an old one: nobody counted what that one carries
COST_VIA, COST_MM, COST_OLD_VIA = 0.3, 0.1, 0.4
COST_LINK, COST_OLD_BALL = 1.0, 1.5
COST_FEED = {"ground": 0.4, "power": 1.5}
COST_SHARE = {"ground": 0.5, "power": 3.0}


def kind_of(net: str) -> str:
    return "ground" if check_ratings.is_ground(net) else "power"


def _key(p) -> tuple[float, float]:
    return round(p[0], 3), round(p[1], 3)


def inner_fill(bg, net: str, field):
    """The net's fill on the inner layers, inside the field."""
    fills = [z.fill_on(ly) for ly in bg.copper_layers[1:-1]
             for z in bg.zones_of(net=net, layer=ly)]
    return unary_union([f.intersection(field) for f in fills
                        if f is not None and not f.is_empty])


def ball_state(bg, bga: bgalib.Bga, nets) -> dict:
    """{net: {"open": [pads], "joined": [pads], "vias": [vias]}}: the balls
    with and without a way to the net's inner fill, and the vias with one."""
    out = {}
    for net in nets:
        comps, groups = plane_repair.net_groups(bg, net)
        fed = set()
        for ly in bg.copper_layers[1:-1]:
            fills = [f for z in bg.zones_of(net=net, layer=ly)
                     if (f := z.fill_on(ly)) is not None and not f.is_empty]
            fed |= {groups[(ly, i)] for i, c in enumerate(comps.get(ly, []))
                    if any(c.intersects(f) for f in fills)}
        st = {"open": [], "joined": [], "vias": []}
        for p in bg.pads_of(ref=bga.ref, net=net):
            root = plane_repair.group_of(p.poly, bga.layer, comps, groups)
            st["joined" if root in fed else "open"].append(p)
        for v in bg.vias_of(net):
            if bga.layer in v.layers and plane_repair.group_of(
                    v.poly, bga.layer, comps, groups) in fed:
                st["vias"].append(v)
        out[net] = st
    return out


class Field:
    """One ball field's copper and rules, cropped so a check stays fast."""

    def __init__(self, bg, bga, pcb: Path, floors: dict, clearance: float):
        self.bg, self.bga = bg, bga
        geo = bgalib.escape_params(bga, floors)
        self.via_d, self.drill = geo["via_size"], geo["via_drill"]
        ring = (self.via_d - self.drill) / 2
        self.hole_clr = float(floors["hole_clearance"])
        self.track_floor = float(floors["track_width"])
        self.edge = float(floors["edge_clearance"])
        self.clr = max(clearance, self.hole_clr - ring) + SLACK_MM
        x0, y0, x1, y1 = bga.bbox
        m = REACH * bga.pitch
        self.area = box(x0 - m, y0 - m, x1 + m, y1 + m)
        crop = box(x0 - m - 2, y0 - m - 2, x1 + m + 2, y1 + m + 2)
        rules = stitch_vias.pair_clearances(pcb, bg)
        over = stitch_vias._pair_over(rules, self.clr)
        items = [(k, p) for k, ps in (("track", bg.tracks_of()),
                                      ("pad", bg.pads_of()),
                                      ("via", bg.vias_of()))
                 for p in ps if p.poly.intersects(crop)]
        self.items = items
        self.tree = STRtree([p.poly for _, p in items])

        def foreign_of(layer, net):
            return unary_union([
                p.poly.buffer(over(net, p.net, k, layer))
                if over(net, p.net, k, layer) > 0 else p.poly
                for k, p in items
                if p.net != net and layer in _layers(p)])

        def smd_of(net):
            return unary_union([p.poly for k, p in items if k == "pad"
                                and p.net == net and len(p.layers) == 1])

        self.sc = stitch_vias.Scene(
            bg.copper_layers, foreign_of, bg.outline, self.clr,
            new_drill=self.drill, hole_gap=float(floors["hole_to_hole"]),
            smd_of=smd_of, over=over)
        self.sc.keepouts = [k for k in stitch_vias.via_keepouts(bg.rule_areas)
                            if k.intersects(crop)]
        self.no_track = [
            r["outline"] for r in bg.rule_areas
            if bga.layer in (r.get("layers") or [])
            and r.get("outline") is not None
            and str((r.get("flags") or {}).get("tracks")) == "not_allowed"
            and r["outline"].intersects(crop)]
        holes = [(Point(v.at).buffer(v.drill / 2), v.net) for v in bg.vias_of()]
        for p in [p for p in bg.pads_of() if len(p.layers) > 1] + [
                p for p in bg.npth if len(p.layers) <= 1]:
            d = p.drill_poly
            holes.append((d if not d.is_empty
                          else Point(p.center).buffer(0.15), p.net))
        self.holes = [h for h in holes if h[0].intersects(crop)]
        self.sc.holes = [h for h, _ in self.holes]
        self.hole_tree = STRtree(self.sc.holes) if self.holes else None

    def near_hole(self, pt, gap: float) -> list[int]:
        if self.hole_tree is None:
            return []
        return list(self.hole_tree.query(pt, predicate="dwithin",
                                         distance=gap - 1e-9))

    def via_fault(self, x, y, net, fill) -> str | None:
        """Why no via of net fits here. no_plane comes last: a foreign via
        cuts the fill round it, and it is the via that has to move."""
        pt = Point(x, y)
        if self.near_hole(pt, self.sc.edge_gap + self.drill / 2):
            return "hole_to_hole"
        return (self.sc.via_check(x, y, self.via_d / 2, net,
                                  self.edge + self.via_d / 2)
                or ("no_plane" if fill.distance(pt) > self.via_d / 4
                    else None))

    def wire_ok(self, a, b, width: float, net: str) -> bool:
        line = LineString([a, b])
        if not self.sc.track_ok(a, b, width, net, self.bga.layer, wide=True):
            return False
        if any(self.holes[i][1] != net
               for i in self.near_hole(line, self.hole_clr + width / 2)):
            return False
        return not any(k.intersects(line.buffer(width / 2))
                       for k in self.no_track)

    def blockers(self, x, y, net) -> list[str]:
        """The other nets whose copper or hole refuses a via of net here."""
        pt = Point(x, y)
        near = self.tree.query(pt, predicate="dwithin",
                               distance=self.via_d / 2 + self.clr)
        out = {self.items[i][1].net for i in near} - {net}
        out |= {self.holes[i][1] for i in self.near_hole(
            pt, self.sc.edge_gap + self.drill / 2)}
        return sorted(n or "(no net)" for n in out)


def _layers(p):
    return p.layers if hasattr(p, "layers") else (p.layer,)


def lattice(bga, balls, angle: float) -> list[tuple[float, float]]:
    """Every spot half a pitch from one of these balls, each once."""
    seen = {}
    for p in balls:
        for s in bgalib.via_sites(bga, p.center, angle)[1:]:
            seen.setdefault((round(s[0], 2), round(s[1], 2)), s)
    return list(seen.values())


def offsets() -> list[tuple[float, float]]:
    out = [(dx * r, dy * r) for r in OFFSETS_MM[1:]
           for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]
    return [(0.0, 0.0)] + sorted(out, key=lambda o: math.hypot(*o))


class _Model:
    """The integer program: columns with a cost, rows with bounds."""

    def __init__(self):
        self.cost, self.ub, self.whole = [], [], []
        self.r, self.c, self.v, self.lo, self.hi = [], [], [], [], []

    def var(self, cost: float, ub: float = 1, whole: bool = True) -> int:
        self.cost.append(cost)
        self.ub.append(ub)
        self.whole.append(int(whole))
        return len(self.cost) - 1

    def row(self, terms, lo, hi) -> None:
        n = len(self.lo)
        for k, v in terms:
            self.r.append(n)
            self.c.append(k)
            self.v.append(v)
        self.lo.append(lo)
        self.hi.append(hi)

    def solve(self, seconds: float):
        from scipy.optimize import Bounds, LinearConstraint, milp
        from scipy.sparse import coo_matrix
        m = coo_matrix((self.v, (self.r, self.c)),
                       shape=(len(self.lo), len(self.cost))).tocsr()
        got = milp(np.array(self.cost), integrality=np.array(self.whole),
                   bounds=Bounds(0, np.array(self.ub, dtype=float)),
                   constraints=LinearConstraint(m, self.lo, self.hi),
                   options={"time_limit": seconds, "mip_rel_gap": 0.01})
        if got.x is None:
            raise CheckError(f"no plan within {seconds:g} s "
                             f"({got.message}): raise --time-limit")
        return got


def plan(field: Field, state: dict, widths: dict, seconds: float) -> dict:
    """{"vias": [(x, y, net)], "wires": [(a, b, width, net)], "left": [pad]}"""
    bga, m = field.bga, _Model()
    angle = (field.bg.footprints.get(bga.ref) or {}).get("angle") or 0.0
    reach = REACH * bga.pitch
    balls = [(p, net) for net, st in state.items() for p in st["open"]]

    def width(net):
        return widths.get(net) or max(field.track_floor,
                                      min(WIRE_MM, bga.pad_d))

    # what can go on the ball layer: [shape, net, column], to keep apart
    copper = []

    def wire(a, b, net, cost):
        if not field.wire_ok(a, b, width(net), net):
            return None
        k = m.var(cost)
        copper.append((LineString([a, b]).buffer(width(net) / 2), net, k))
        wires[k] = (a, b, width(net), net)
        return k

    wires, spots = {}, []                    # spots: (x, y, net, column)
    for net, st in state.items():
        if not st["open"]:
            continue
        fill = inner_fill(field.bg, net, field.area)
        for cx, cy in lattice(bga, st["open"], angle):
            for dx, dy in offsets():
                x, y = round(cx + dx, 3), round(cy + dy, 3)
                if field.via_fault(x, y, net, fill) is None:
                    k = m.var(COST_VIA)
                    spots.append((x, y, net, k))
                    copper.append((Point(x, y).buffer(field.via_d / 2),
                                   net, k))
                    break
    gap = field.sc.edge_gap + field.drill
    if spots:
        pts = STRtree([Point(s[0], s[1]) for s in spots])
        for i, s in enumerate(spots):
            for j in pts.query(Point(s[0], s[1]), predicate="dwithin",
                               distance=gap - 1e-6):
                if j > i:
                    m.row([(s[3], 1), (spots[j][3], 1)], 0, 1)

    left = [m.var(COST_OPEN[kind_of(net)]) for _, net in balls]
    at = {_key(p.center): i for i, (p, _) in enumerate(balls)}
    ways = [[] for _ in balls]               # each ball's wires, one is used
    out = [[] for _ in balls]                # balls' worth of feed it sends
    into = [[] for _ in balls]               # and is sent
    shared = collections.defaultdict(list)

    def feed(i, k, cost):
        f = m.var(cost, BALLS_PER_WIRE, whole=False)
        m.row([(f, 1), (k, -BALLS_PER_WIRE)], -np.inf, 0)
        ways[i].append(k)
        out[i].append(f)
        return f

    for i, (p, net) in enumerate(balls):
        a, st = p.center, state[net]
        for n, (x, y, other, col) in enumerate(spots):
            if other != net or math.dist(a, (x, y)) > reach:
                continue
            k = wire(a, (x, y), net, COST_MM * math.dist(a, (x, y)))
            if k is not None:
                m.row([(k, 1), (col, -1)], -1, 0)
                shared[n].append(k)
                feed(i, k, 0.05)
        for v in st["vias"]:
            if math.dist(a, v.at) <= reach:
                k = wire(a, tuple(v.at), net, COST_OLD_VIA)
                if k is not None:
                    feed(i, k, 0.05)
        for q in st["joined"]:
            if math.dist(a, q.center) <= 1.1 * bga.pitch:
                k = wire(a, q.center, net, COST_OLD_BALL)
                if k is not None:
                    feed(i, k, 0.05)
        for q in st["open"]:
            if q is not p and math.dist(a, q.center) <= 1.1 * bga.pitch:
                k = wire(a, q.center, net, COST_LINK)
                if k is not None:
                    into[at[_key(q.center)]].append(
                        feed(i, k, COST_FEED[kind_of(net)]))
    for i in range(len(balls)):
        m.row([(k, 1) for k in ways[i]] + [(left[i], 1)], 1, 1)
        m.row([(f, 1) for f in out[i]] + [(f, -1) for f in into[i]]
              + [(left[i], 1)], 1, 1)
    for n, ks in shared.items():
        if len(ks) > 1:
            extra = m.var(COST_SHARE[kind_of(spots[n][2])], len(ks))
            m.row([(k, 1) for k in ks] + [(extra, -1)], -np.inf, 1)
    # new copper of two nets keeps its distance on the ball layer
    if copper:
        tree = STRtree([g for g, _, _ in copper])
        for i, (g, net, k) in enumerate(copper):
            for j in tree.query(g, predicate="dwithin",
                                distance=field.clr - 1e-6):
                if j > i and copper[j][1] != net:
                    m.row([(k, 1), (copper[j][2], 1)], 0, 1)
    if not balls:
        return {"vias": [], "wires": [], "left": [], "solver": "nothing open"}
    got = m.solve(seconds)
    on = np.round(got.x).astype(int)
    return {"vias": [(x, y, net) for x, y, net, k in spots if on[k]],
            "wires": [w for k, w in wires.items() if on[k]],
            "left": [balls[i] for i, k in enumerate(left) if on[k]],
            "solver": str(got.message).strip()}


def why_open(field: Field, pad, net: str) -> dict:
    """What stands in the four spots round a ball: {fault: count}, nets."""
    angle = (field.bg.footprints.get(field.bga.ref) or {}).get("angle") or 0.0
    fill = inner_fill(field.bg, net, field.area)
    faults, nets = collections.Counter(), collections.Counter()
    for x, y in bgalib.via_sites(field.bga, pad.center, angle)[1:]:
        f = field.via_fault(x, y, net, fill)
        if f is None and not field.wire_ok(
                pad.center, (x, y), field.track_floor, net):
            f = "no_wire"
        faults[f or "taken_by_another_ball"] += 1
        if f in ("hole_to_hole", "foreign_copper"):
            nets.update(field.blockers(x, y, net))
    return {"faults": dict(faults), "nets": [n for n, _ in nets.most_common()],
            "plane_mm": round(fill.distance(Point(pad.center)), 2)}


def ops_of(got: dict, field: Field) -> list[dict]:
    return [{"op": "add_via", "at": [x, y], "size": field.via_d,
             "drill": field.drill, "net": net} for x, y, net in got["vias"]
            ] + [{"op": "add_track", "start": [round(v, 4) for v in a],
                  "end": [round(v, 4) for v in b], "width": w,
                  "layer": field.bga.layer, "net": net}
                 for a, b, w, net in got["wires"]]


def error_counts(rep: dict) -> collections.Counter:
    return collections.Counter(
        v["check"] for v in rep["violations"] if v.get("severity") == "error"
        and v.get("source") != "unconnected")


def apply(pcb: Path, ops: list[dict], bgas, before: dict, left: set) -> list:
    """Put ops on the board if the refilled copy passes; else the faults."""
    cli = env.find_kicad_cli()
    if cli is None or env.find_kicad_python(cli) is None:
        raise CheckError("KiCad not found (env.py)")
    import kc
    import route_edit
    import zone_patch
    work = Path(tempfile.mkdtemp(prefix=".aiee_balls_", dir=pcb.parent))
    try:
        staged = zone_patch._stage(pcb, work)
        was = error_counts(kc.run_drc(cli, staged, refill=True))
        route_edit.apply_ops(staged, ops)
        now = error_counts(kc.run_drc(cli, staged, refill=True,
                                      save_board=True))
        faults = [f"{now[c] - was[c]} new {c} error(s)"
                  for c in sorted(now) if now[c] > was[c]]
        after = geom.BoardGeom.from_file(staged)
        for bga in bgas:
            for net, st in ball_state(after, bga, before[bga.ref]).items():
                for p in st["open"]:
                    if (bga.ref, p.number) in left:
                        continue
                    old = {q.number for q in before[bga.ref][net]["joined"]}
                    faults.append(f"{bga.ref}.{p.number} ({net}) " + (
                        "lost its plane" if p.number in old
                        else "still doesn't reach its plane"))
        if not faults:
            os.replace(staged, pcb)
        return faults
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--ref", default=None, help="U1,U2 (default: every BGA)")
    ap.add_argument("--nets", default=None,
                    help="default: every ball net with an inner fill")
    ap.add_argument("--width", action="append", default=[], metavar="NET=MM")
    ap.add_argument("--clearance", type=float, default=None)
    ap.add_argument("--time-limit", type=float, default=50.0,
                    help="solver seconds for each part")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out-report", default=None)
    args = ap.parse_args(argv)
    pcb = Path(args.pcb).resolve()
    if not pcb.is_file():
        raise CheckError(f"board not found: {pcb}")
    t0 = time.time()
    bg = geom.load_board(pcb, refresh=True)
    refs = args.ref.split(",") if args.ref else None
    bgas = bgalib.find_bgas(bg, refs)
    if refs and (miss := set(refs) - {b.ref for b in bgas}):
        raise CheckError(f"no ball grid on {', '.join(sorted(miss))}")
    widths = {}
    for w in args.width:
        net, _, mm = w.rpartition("=")
        try:
            widths[net] = float(mm)
        except ValueError:
            net = ""
        if net not in bg.nets or not widths[net] > 0:
            raise CheckError(f"--width {w!r}: want NET=MM, a net of the board")
    asked = args.nets.split(",") if args.nets else None
    if asked and (miss := [n for n in asked if n not in bg.nets]):
        raise CheckError(f"not on the board: {', '.join(miss)}")
    floors = route_escape.escape_floors(pcb.with_suffix(".kicad_pro"))
    clearance = args.clearance or stitch_vias.board_clearance(pcb)
    ops, facts, violations, before, left = [], {}, [], {}, set()
    for bga in bgas:
        f = Field(bg, bga, pcb, floors, clearance)
        nets = [n for n in sorted(set(bga.nets.values()))
                if (asked is None or n in asked)
                and not inner_fill(bg, n, f.area).is_empty]
        before[bga.ref] = st = ball_state(bg, bga, nets)
        got = plan(f, st, widths, args.time_limit)
        ops += ops_of(got, f)
        n_left = collections.Counter(net for _, net in got["left"])
        facts[bga.ref] = {
            "via": [f.via_d, f.drill], "clearance": round(f.clr, 4),
            "vias": len(got["vias"]), "wires": len(got["wires"]),
            "solver": got["solver"],
            "nets": {n: {"balls": len(s["open"]) + len(s["joined"]),
                         "open_before": len(s["open"]),
                         "open_after": n_left[n]} for n, s in st.items()}}
        for p, net in got["left"]:
            left.add((bga.ref, p.number))
            why = why_open(f, p, net)
            msg = (f"{bga.ref}.{p.number} ({net}) has no way to its plane: "
                   + ", ".join(f"{n} {k}" for k, n in why["faults"].items()))
            if why["nets"]:
                msg += "; in the way: " + ", ".join(why["nets"])
            if why["plane_mm"] > bga.pitch:
                msg += f"; its plane is {why['plane_mm']:g} mm away"
            violations.append(checklib.violation(
                "supply_ball_open", "warning", p.center, bga.layer, net,
                [bga.ref], msg, "supply_balls", pad=p.number, **why))
    facts = {"bgas": facts, "ops": ops, "written": False}
    if args.dry_run:
        facts["dry_run"] = True
    elif ops:
        faults = apply(pcb, ops, bgas, before, left)
        facts["written"] = not faults
        violations += [checklib.violation(
            "supply_balls_verify", "error", None, None, None, [],
            f"{t}: the board is unchanged", "supply_balls") for t in faults]
    facts["seconds"] = round(time.time() - t0, 1)
    return checklib.report("supply_balls", str(pcb), violations,
                           **facts), args.out_report


def main(argv: list[str] | None = None) -> int:
    return checklib.cli_wrap("supply_balls", lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

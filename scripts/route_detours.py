#!/usr/bin/env python3
"""route_detours - clear the crowd out of a long trace's way and wire the area again.

check_detours fails a net that runs far past its shortest route. Such a net is
mostly long because finished tracks fill the short way, and route_improve,
which never moves another net, finds the same long way back. Here the net and
the tracks in its short way are searched together (route_spot's negotiated
congestion), so the neighbours shift and the net goes through.

For each net check_detours reports, worst first:

  1. Take the box round its pads, grown by each of MARGINS mm in turn. The net's
     own tracks may move anywhere; another net's only when they lie wholly in
     the box. Pour, power, paired, matched, rule-sized, declared, kept and
     locked copper stays.
  2. Route them together, once from the net alone and once from every long net
     with a pad in the box at the same time: cleared one by one, the first
     takes the way the next one needs. A neighbour that still crosses gets
     its old copper back; if the net itself still crosses, the try is dropped.
  3. Read the tries that shorten the net and make no other net a finding,
     best first, on a copy: KiCad's DRC with the zones refilled.
     One is kept only when nothing comes unconnected, no DRC type grows, the
     net's finding is gone or milder, no other net has a new or worse one, and
     the board's route_quality score rises.

route_improve runs this before its rounds, so a routed board gets it without a
step of its own. Exit: 0 (the report lists what is `left`), 2 bad input.

  route_detours.py --pcb B.kicad_pcb [--constraints C] [--keep-net N]
                   [--seconds 600] [--jobs 3] [--dry-run] [--out-report R]
"""
from __future__ import annotations

import argparse
import math
import multiprocessing
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

from shapely.geometry import MultiPoint, Point, box
from shapely.ops import unary_union

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import check_detours  # noqa: E402
import checklib  # noqa: E402
import env  # noqa: E402
import geom  # noqa: E402
import kc  # noqa: E402
import route_finish as rf  # noqa: E402
import route_quality as rq  # noqa: E402
import route_spot  # noqa: E402
import routelib  # noqa: E402
from checklib import CheckError  # noqa: E402

SCRIPT = "route_detours"
CLASSES = ("signal", "high_speed")
MARGINS = (4.0, 6.0, 10.0, 14.0)      # mm round the net's pads
GRIDS = (0.1, 0.05)             # mm; the fine one for what the coarse one left
TRY_S = 40.0                    # for one box, so one net can't use all the time
EDGE = 0.35                     # mm a moving piece stays inside its box
ROUNDS = 40                     # of negotiation in one try
JOBS = 3                        # boxes searched side by side (as place_improve)
TRIES = 3                       # tries read with KiCad, per net
RANK = {None: 0, "warning": 1, "error": 2}


def findings(bg, cons, pro) -> dict[str, dict]:
    """The nets check_detours reports, by name."""
    return {v["net"]: v for v in check_detours.check_board(bg, cons, pro)[0]
            if v["kind"] == check_detours.KIND}


def worst_first(found: dict, classes, keep) -> list[str]:
    return sorted((n for n, v in found.items()
                   if v["net_class"] in classes and n not in keep),
                  key=lambda n: (-RANK[found[n]["severity"]],
                                 found[n]["ideal_mm"] - found[n]["length_mm"], n))


def fixed_nets(pcb: Path, bg, rules, q: dict, classes, keep) -> set[str]:
    """The nets whose copper no try may move. One route_quality has no shortest
    route for (a lone pad's antenna or guard track) could only be lost."""
    scored = {n for n, f in q.items() if f.get("ideal_mm")}
    return ({""} | set(keep) | (set(bg.nets) - scored) | rf.pour_nets(bg) | rf.pair_nets(pcb)
            | set(rules.net_width) | rules.sized_nets
            | {n for n, f in q.items()
               if f["class"] not in classes or f.get("group")})


def movable(bg, nets: set[str], region, fixed: set[str]) -> set[str]:
    """uuids: all of these nets' own copper, and others' wholly in the region."""
    inner = region.buffer(-EDGE, join_style="mitre")
    return {it.uuid
            for its, shape in ((bg.tracks_of(), lambda t: t.shape),
                               (bg.vias_of(), lambda v: Point(v.at)))
            for it in its
            if not it.locked and (it.net in nets or (
                it.net not in fixed and inner.contains(shape(it))))}


def _track_mm(ops) -> float:
    return sum(math.dist(o["start"], o["end"]) for o in ops
               if o["op"] == "add_track")


def attempt(bg, rules, layers, net: str, margin: float, grid: float,
            fixed: set[str], q: dict, deadline: float,
            mates=()) -> dict | None:
    """One box: {ops, grades, gain} with the net joined and nothing crossing,
    or None. `grades` is each rerouted net's check_detours severity. `mates`
    are other long nets: one with a pad in the box is searched from the start
    too, and its copper may move anywhere (None when there is no such net)."""
    pads = [p.copper_center for p in bg.pads_of(net=net)]
    if not pads:
        return None
    x0, y0, x1, y1 = MultiPoint(pads).bounds
    region = box(x0 - margin, y0 - margin, x1 + margin, y1 + margin)
    nets = {net} | {m for m in mates if m not in fixed and any(
        region.contains(Point(p.copper_center)) for p in bg.pads_of(net=m))}
    if mates and nets == {net}:
        return None
    free = movable(bg, nets, region, fixed)
    own = [t.shape for n in nets for t in bg.tracks_of(net=n)]
    window = box(*unary_union([region, *own]).bounds).buffer(
        1.0, join_style="mitre")
    sp = route_spot.Spot(bg, rules, window.bounds, layers, grid, free, {},
                         log=lambda s: None)
    conf = sp.solve(sorted(nets, key=lambda n: (n != net, n)), ROUNDS, deadline)
    for other in [n for n in sp.failed if n != net]:
        route_spot._put_back(sp, other)
        conf = sp.conflicts()
    while conf:
        hit = Counter(x.net for a, b, _ in conf for x in (a, b)
                      if x.net in sp.ops and x.net != net)
        if not hit:
            return None
        route_spot._put_back(sp, max(hit, key=lambda n: (hit[n], n)))
        conf = sp.conflicts()
    if net in sp.failed or not sp.ops.get(net):
        return None
    route_spot.tighten(sp, bg, free, {net}, deadline)
    lifted: Counter = Counter()
    for t in bg.tracks_of():
        if t.uuid in free and t.net in sp.ops:
            lifted[t.net] += t.length
    grades, gain = {}, 0.0
    for n, ops in sp.ops.items():
        grown = _track_mm(ops) - lifted[n]
        gain -= grown
        ideal = q[n]["ideal_mm"]
        grades[n] = check_detours.grade(q[n]["length_mm"] + grown, ideal) \
            if ideal else None
    return {"grades": grades, "gain": gain, "margin": margin, "grid": grid,
            "ops": [o for ops in sp.ops.values() for o in ops]
            + [{"op": "remove", "uuid": u}
               for n in sp.ops for u in sp.moved.get(n, [])]}


_JOB: tuple = ()                # one net's search, read by the forked workers


def _one(spec: tuple) -> dict | None:
    margin, mates = spec
    bg, rules, layers, net, grid, fixed, q, deadline = _JOB
    now = time.monotonic()
    return attempt(bg, rules, layers, net, margin, grid, fixed, q,
                   min(deadline, now + TRY_S), mates) if now < deadline else None


def tries(bg, rules, layers, net, grid, fixed, q, found, deadline,
          jobs: int = 1) -> list[dict]:
    """The tries worth a DRC, best first."""
    global _JOB
    was = {n: v["severity"] for n, v in found.items()}
    _JOB = (bg, rules, layers, net, grid, fixed, q, deadline)
    others = tuple(n for n in sorted(found) if n != net)
    specs = [(m, mates) for m in MARGINS
             for mates in ((others, ()) if others else ((),))]
    if jobs > 1:
        with multiprocessing.get_context("fork").Pool(jobs) as pool:
            got = pool.map(_one, specs, chunksize=1)
    else:
        got = [_one(x) for x in specs]
    out = []
    for t in got:
        if t and t["gain"] > 0 and RANK[t["grades"][net]] < RANK[was[net]] \
                and all(RANK[g] <= RANK[was.get(n)]
                        for n, g in t["grades"].items()):
            out.append(t)
    return sorted(out, key=lambda t: (
        sum(RANK[g] - RANK[was.get(n)] for n, g in t["grades"].items()),
        -t["gain"]))[:TRIES]


def why_not(net: str, before: dict, after: dict) -> str | None:
    """None when the reroute of `net` is kept. Each side: {drc, score, found}."""
    from route_improve import judge_round  # it imports this module
    rank = {side: {n: RANK[v["severity"]] for n, v in s["found"].items()}
            for side, s in (("was", before), ("now", after))}
    if rank["now"].get(net, 0) >= rank["was"].get(net, 0):
        return f"{net} is still as long"
    worse = sorted(n for n, r in rank["now"].items()
                   if r > rank["was"].get(n, 0))
    if worse:
        return "made long: " + ", ".join(worse)
    return judge_round(before["drc"], after["drc"], before["score"] or 0.0,
                       after["score"] or 0.0)


def clear_staged(cli: Path, staged: Path, cons, pro, *, classes=CLASSES,
                 keep=(), seconds: float = 600.0, parity: bool = False,
                 refill: bool = True, layers: str = "auto", drc=None,
                 jobs: int = JOBS, log=None) -> dict:
    """The pass on a staged board, in place."""
    import route_edit
    t0 = time.monotonic()
    log = log or (lambda s: None)

    def read(known=None) -> tuple:
        if known is None:
            if refill:
                kc.run_drc(cli, staged, refill=True, save_board=True)
            known = kc.run_drc(cli, staged, parity=parity,
                               all_track_errors=True)
        bg = geom.BoardGeom.from_file(staged)
        q = rq.score_board(bg, cons, pro)
        return bg, q["nets"], {"drc": known, "score": q["score"],
                               "found": findings(bg, cons, pro)}

    bg = geom.BoardGeom.from_file(staged)
    todo = worst_first(findings(bg, cons, pro), classes, set(keep))
    facts: dict = {"tried": len(todo), "cleared": [], "left": []}
    if not todo:
        return {**facts, "drc": drc}
    bg, q, now = read(drc)
    backup = staged.with_name("predetour_" + staged.name)
    left: dict[str, dict] = {}

    def clear(net: str, grid: float) -> bool:
        nonlocal bg, q, now
        old = now["found"][net]
        row = {"net": net, "before_mm": old["length_mm"],
               "ideal_mm": old["ideal_mm"]}
        rules = rf.board_rules(staged, bg, min_width=0.127, margin=0.01)
        fixed = fixed_nets(staged, bg, rules, q, classes, keep)
        reason = "no box found a short way"
        try:
            found = tries(bg, rules, rf.routable_layers(bg, layers), net, grid,
                          fixed, q, now["found"], t0 + seconds, jobs)
        except CheckError as exc:
            found, reason = [], str(exc)[:200]
        shutil.copy2(staged, backup)
        for t in found:
            try:
                route_edit.apply_ops(staged, t["ops"])
                bg2, q2, after = read()
                reason = why_not(net, now, after)
            except CheckError as exc:
                reason = f"edit refused: {str(exc)[:200]}"
            if reason is None:
                bg, q, now = bg2, q2, after
                row.update(after_mm=q[net]["length_mm"], margin_mm=t["margin"],
                           moved=sorted(n for n in t["grades"] if n != net))
                facts["cleared"].append(row)
                log(f"{net}: {row['before_mm']:.1f} -> {row['after_mm']:.1f} mm"
                    f" ({len(row['moved'])} neighbours moved)")
                return True
            shutil.copy2(backup, staged)
        left[net] = {**row, "reason": reason}
        log(f"{net}: still {row['before_mm']:.1f} mm at a {grid:g} mm grid "
            f"({reason})")
        return False

    # A net that found no way is tried again once another one has moved.
    for grid in GRIDS:
        moved = True
        while moved:
            moved = False
            for net in worst_first(now["found"], classes, set(keep)):
                if time.monotonic() - t0 > seconds:
                    left.setdefault(net, {
                        "net": net, "before_mm": now["found"][net]["length_mm"],
                        "ideal_mm": now["found"][net]["ideal_mm"],
                        "reason": "out of time"})
                elif net in now["found"] and clear(net, grid):
                    moved = True
    facts["left"] = [r for n, r in left.items() if n in now["found"]]
    backup.unlink(missing_ok=True)
    return {**facts, "drc": now["drc"],
            "seconds": round(time.monotonic() - t0, 1)}


def run(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--constraints", default=None)
    ap.add_argument("--classes", default=",".join(CLASSES),
                    help="net classes it may move (route_quality's names)")
    ap.add_argument("--keep-net", action="append", default=[],
                    help="never move this net (repeatable)")
    ap.add_argument("--layers", default="auto")
    ap.add_argument("--seconds", type=float, default=600.0,
                    help="start no new try after this long")
    ap.add_argument("--jobs", type=int, default=JOBS,
                    help="boxes searched side by side")
    ap.add_argument("--dry-run", action="store_true",
                    help="work on the staged copy, leave the board")
    ap.add_argument("--work-dir", default=None)
    ap.add_argument("--out-report", default=None)
    args = ap.parse_args(argv)
    pcb = Path(args.pcb).resolve()
    if not pcb.is_file():
        raise CheckError(f"board not found: {pcb}")
    cli = env.find_kicad_cli()
    if cli is None:
        raise CheckError("kicad-cli not found (check_env.py)")
    import route_auto
    cons, pro = rq.load_context(pcb, args.constraints)
    work = routelib.fresh_work_dir(Path(args.work_dir).resolve()
                                   if args.work_dir
                                   else pcb.parent / SCRIPT)
    staged = route_auto._stage_board(pcb, work)
    bg = geom.BoardGeom.from_file(staged)
    facts = clear_staged(
        cli, staged, cons, pro,
        classes=[c for c in args.classes.split(",") if c],
        keep=[*args.keep_net, *check_detours.declared_nets(cons, bg.nets)],
        seconds=args.seconds, layers=args.layers, jobs=args.jobs,
        parity=staged.with_suffix(".kicad_sch").is_file(),
        refill=bool(bg.zones_of()),
        log=lambda s: print(s, file=sys.stderr, flush=True))
    final = facts.pop("drc") or {"counts": {"total": 0}}
    swapped = bool(facts["cleared"]) and not args.dry_run
    if swapped:
        routelib.swap_in(staged, pcb)
    return ({"script": SCRIPT, "status": "pass", "board": str(pcb),
             "counts": final["counts"], "violations": [],
             "facts": {**facts, "swapped": swapped, "work_dir": str(work)}},
            args.out_report)


def main(argv: list[str] | None = None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

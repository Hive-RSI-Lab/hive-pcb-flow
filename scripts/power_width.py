#!/usr/bin/env python3
"""power_width.py - the width of the power copper, judged as soon as it is
drawn: the `power_route` gate (P7, right after the power route).

check_current and check_power_path run at P8, on the finished board. A bus
drawn at half its width is found there only after every other net is routed
round it (hive-pcb-flow #1874: 52 check_current errors on a motor drive's bus
and phases at P8, and a late rework took 61 to 59). The same two checks can
judge the board the moment route_critical (and stitch_vias, where the chain
runs it before route_auto) has laid the power nets.

  power_width.py --pcb B [--constraints C] [--out R] [--time-budget S]

Two things differ from the P8 run:

  * Only findings on how much copper a power path has are kept (WIDTH_KINDS).
    What else check_current finds is counted in `other_findings`, for the
    verify gate to report. A path narrow enough to be ordinary routing
    (power_corridor.MIN_NEED_MM) that is still open is listed in
    `left_for_later` (`laid_by` route_auto), and so is a poured net with an
    end no via has joined to the pour yet (`laid_by` stitch_vias). A pour in
    pieces between a source and a load that both stand on it is a finding,
    whatever other part still waits for its via.
  * Each finding says what to do next. lib/power_corridor.py asks the
    placement whether the net's width fits between the parts at all:
      placement-adjust   it does not, or not beside the other power paths. No
                         rip or reroute will fix it: move the parts named,
                         with the `corridor` given as a placement.corridors
                         entry, then route the power again
      re-route           the room is there: widen, pour or stitch this net
    `domain` carries the same to fix_dispatch (placement or router), and
    `next` is the board's: placement-adjust when any net needs it.

Refuses (exit 2) a board with an unfilled zone: a pour that is not filled
carries nothing, so every path through it would read as open. Refill with
`kc.py drc --refill --save-board` first. Refuses too when nothing failed but
check_current ran out of its time budget, the constraints name no net of this
board, or a rail has no part known to feed it: that is not a pass.
Exit 0 clean / 1 findings / 2 error.
Never writes the board.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS / "lib"))
sys.path.insert(0, str(SCRIPTS))

from shapely.ops import unary_union  # noqa: E402

import checklib  # noqa: E402
import geom  # noqa: E402
import power_corridor  # noqa: E402

SCRIPT = "power_width"
#: the findings that are about how much copper a power path has
WIDTH_KINDS = ("path_open", "path_capacity", "path_shared", "undersized_track",
               "pour_neckdown", "pour_neck_pad",
               "insufficient_transition_vias", "plane_missing")
PLACE, ROUTE = "placement-adjust", "re-route"


def net_verdicts(rows: list[dict], nets) -> dict:
    """{net: {next, why, corridors?}} from the placement's room for each."""
    out = {}
    for net in sorted(n for n in nets if n):
        tight = [r for r in rows if r["net"] == net
                 and r["room"] in ("none", "shared")]
        if not tight:
            known = [r for r in rows if r["net"] == net]
            out[net] = {"next": ROUTE, "why": (
                "the placement has room for the full width"
                if known and all(r["room"] == "ok" for r in known) else
                "nothing shows the placement is short of room")}
            continue
        why = []
        for r in tight:
            who = f"{r['from']} -> {r['to']} needs {r['need_mm']:g} mm"
            why.append(
                f"{who}, the free copper of every layer comes to "
                f"{r['room_mm']:g} mm near {r.get('at')}"
                if r["room"] == "none" else
                f"{who}, and no way was found to fit it beside "
                f"{', '.join(r['with']) or 'the other power paths'}")
            if r.get("one_of_rail"):
                why[-1] += (f" (the whole rail's width: if {r['to']} draws "
                            "less, give its draw in the entry's \"loads\")")
        out[net] = {"next": PLACE, "why": "; ".join(why), "corridors": [
            {"a": r["from"], "b": r["to"], "width_mm": r["need_mm"],
             "net": net} for r in tight
            # a corridor runs between two parts; `why` names a rail's several
            if len(r.get("sources", "1")) == len(r.get("rest", "1")) == 1]}
    return out


def _touches(bg, net: str):
    """ref -> does any of its pads touch copper laid on the net?"""
    laid = {ly: unary_union([bg.zone_fill(net, ly)]
                            + [t.poly for t in bg.tracks_of(net, ly)]
                            + [v.poly for v in bg.vias_of(net, ly)])
            for ly in bg.copper_layers}

    def joined(ref) -> bool:
        return any(p.poly.intersects(laid[ly])
                   for p in bg.pads_of(net=net, ref=ref)
                   for ly in laid if p.on(ly))
    return joined


def _pad_mm(bg, net: str, ref: str) -> float:
    """The widest track the part's pads on the net take, all together."""
    return sum(min(p.size) for p in bg.pads_of(net=net, ref=ref))


def awaits_stitching(bg, net: str, sources, loads) -> bool:
    """A poured net on which every source, or every load they do not reach,
    touches none of its copper yet: the vias stitch_vias adds are what joins
    it (on a 2-layer board, after route_auto). A source and a load that both
    stand on copper and are still open is a pour in pieces, whatever other
    part waits for its via."""
    if not any(z.filled for z in bg.zones_of(net=net)):
        return False
    joined = _touches(bg, net)
    return not any(map(joined, sources)) or not any(map(joined, loads))


def split_loads(bg, v: dict) -> tuple[list[str], list[dict]]:
    """A rail that feeds some of its parts and not these: (the loads that are
    a finding now, a `left_for_later` row for each of the others). How much
    each takes is not known, but pads that hold no wide track, on a part
    nothing has been drawn to yet, are route_auto's."""
    net, src = v["net"], v["refs"]
    joined, stay, later = _touches(bg, net), [], []
    for ref in v["loads"]:
        who = {"net": net, "from": ", ".join(src), "to": ref}
        if awaits_stitching(bg, net, src, [ref]):
            later.append({**who, "need_mm": None, "laid_by": "stitch_vias"})
        elif not joined(ref) and \
                _pad_mm(bg, net, ref) < power_corridor.MIN_NEED_MM:
            later.append({**who, "need_mm": None, "laid_by": "route_auto",
                          "why": "its draw is not known (give it in the power "
                                 "entry's \"loads\"); its pads take only a "
                                 "narrow track"})
        else:
            stay.append(ref)
    return stay, later


def judge(pcb: Path, constraints: Path | None,
          time_budget: float | None = None) -> dict:
    import check_current
    import check_power_path
    import stitch_vias
    bg = geom.load_board(pcb)
    try:
        bg.assert_fresh()
    except geom.StaleFillError as exc:
        raise checklib.CheckError(
            "a zone is not filled, so its power paths cannot be judged - "
            f"refill via kc.py drc --refill --save-board ({exc})") from exc
    argv = ["--pcb", str(pcb)]
    if constraints:
        argv += ["--constraints", str(constraints)]
    path_rep, _ = check_power_path.run(argv)
    if time_budget is not None:
        argv += ["--time-budget", str(time_budget)]
    cur_rep, _ = check_current.run(argv)
    cons = checklib.load_json(constraints, "constraints") \
        if constraints else {}
    # an open path of ordinary width is route_auto's, not the power route's
    outer = bg.copper_layers[0]
    cu = float(bg.stackup.copper_thickness[outer])

    def width(amps, dt_c) -> float:
        return float(check_current.required_width_mm(amps, dt_c, cu))

    kept, other, later, open_loads = [], {}, [], {}
    for v in path_rep["violations"] + cur_rep["violations"]:
        kind = v.get("kind")
        if kind not in WIDTH_KINDS:
            other[kind] = other.get(kind, 0) + 1
            continue
        if v.get("others_fed"):
            w = width(v["current_a"], v["dt_c"])
            if w < power_corridor.MIN_NEED_MM:
                later.append({"net": v["net"], "from": ", ".join(v["refs"]),
                              "to": ", ".join(v["loads"]),
                              "need_mm": round(w, 3),
                              "laid_by": "route_auto"})
                continue
            stay, rows = split_loads(bg, v)
            later += rows
            if not stay:
                continue
            if rows:
                msg = (v["msg"] + ". Left for later: "
                       + ", ".join(r["to"] for r in rows))
                v = {**v, "loads": stay, "msg": msg,
                     "items": [{**i, "msg": msg} for i in v["items"]]}
        elif kind == "path_open":
            # one path names its two ends in order (`refs` is sorted); a whole
            # rail its source(s) in `refs` and what they do not reach in
            # `loads`. Its need is its own: the net can have other paths
            # between the same two parts
            if "ends" in v:
                src, dst = v["ends"][:1], v["ends"][1:]
            else:
                src, dst = v["refs"], v["loads"]
            who = {"net": v["net"], "from": ", ".join(src),
                   "to": ", ".join(dst)}
            w = width(v["current_a"], v["dt_c"])
            if w < power_corridor.MIN_NEED_MM:
                later.append({**who, "need_mm": round(w, 3),
                              "laid_by": "route_auto"})
                continue
            if awaits_stitching(bg, v["net"], src, dst):
                later.append({**who, "need_mm": round(w, 3),
                              "laid_by": "stitch_vias"})
                continue
        if kind == "path_open" and v.get("loads"):
            open_loads.setdefault(v["net"], []).extend(
                x for x in v["loads"] if _pad_mm(bg, v["net"], x)
                >= power_corridor.MIN_NEED_MM)
        kept.append(v)
    room = power_corridor.judge(bg, cons, stitch_vias.board_clearance(pcb),
                                whole_rails=True, open_loads=open_loads)
    nets = net_verdicts(room["paths"], {v.get("net") for v in kept})
    for v in kept:
        verdict = nets.get(v.get("net"), {"next": ROUTE})
        v["next_step"] = verdict["next"]
        v["domain"] = "placement" if verdict["next"] == PLACE else "router"
    bad = [v for v in kept if v["severity"] == "error"]
    steps = {v["next_step"] for v in bad}
    timed_out = cur_rep.get("timed_out_nets") or []
    no_source = [v for v in path_rep["violations"]
                 if v.get("kind") == "source_unknown"]
    unfed = [v["msg"] for v in no_source]
    said = {(v["net"], *(v["refs"] or [None])) for v in no_source}
    if not bad and (timed_out or cur_rep.get("constraints_mismatch") or unfed):
        # nothing failed, but only because nothing was looked at: no pass
        raise checklib.CheckError("; ".join(
            [*(cur_rep.get("not_judged") or []), *unfed]))
    return checklib.report(
        SCRIPT, str(pcb), kept,
        next=PLACE if PLACE in steps else ROUTE if steps else None,
        nets=nets, power_corridors=room["paths"],
        paths=path_rep.get("paths") or [], left_for_later=later,
        other_findings=other,
        nothing_to_judge=(path_rep.get("nothing_to_judge")
                          if not cons.get("power") else None),
        not_judged=[*(cur_rep.get("not_judged") or []), *unfed,
                    *(" ".join(filter(None, (r["net"], r.get("ref"))))
                      + f": {r['why']}"
                      for r in path_rep.get("not_judged") or []
                      # said in `unfed`, or judged above by check_current
                      if (r["net"], r.get("ref")) not in said
                      and not r["why"].startswith("ground:"))] or None,
        timed_out_nets=timed_out)


def run(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--constraints", default=None,
                    help="constraints.json (default: next to the board)")
    ap.add_argument("--out", default=None)
    ap.add_argument("--time-budget", type=float, default=None, metavar="S",
                    help="wall seconds check_current may take (0: no limit; "
                         "default: its own)")
    a = ap.parse_args(argv)
    pcb = Path(a.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    cand = Path(a.constraints) if a.constraints \
        else pcb.parent / "constraints.json"
    if a.constraints and not cand.is_file():
        raise checklib.CheckError(f"constraints not found: {cand}")
    return judge(pcb, cand if cand.is_file() else None,
                 a.time_budget), a.out


def main(argv: list[str] | None = None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

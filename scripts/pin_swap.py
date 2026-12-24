"""Trade a part's swappable pins between open lines, so they stop crossing.

    pin_swap.py --pcb B --ref U1 --group A14,E13,A13 [--group Y13,W15 ...]
                [--dry-run] [--out-report R.json]

An FPGA's general I/O pins can carry any slow signal of their bank. The
schematic picked them before the placement was known, so near the end of
routing the lines still open often cross right under the part, and no router
can close them all. This picks, for each group, which open line takes which
pin, for the least total length left to route (scipy's linear_sum_assignment).

A group is a list of pins YOU say are interchangeable: one bank, one I/O
voltage. Leave out clock-capable, configuration, strap and analog pins the
design relies on; the board can't tell this tool which those are. Inside a
group a pin stays where it is, with the reason in the report, when:

- it is connected already: its copper reaches another pad, or a pour (a
  teardrop counts: take them off first, teardrops go on last);
- its net has nothing else on the board to reach;
- its net is one side of a differential pair;
- its copper is locked;
and it only trades with pins whose nets are in the same net classes.

Copper stays in place: a pin's own stub and via go to the line that gets the
pin. Pads and copper change net together on a copy, zones are refilled and DRC
run there. The board is replaced only if no DRC error type grew, no more
connections are open and each line is in as many pieces as before.

The board is then ahead of the schematic. `swaps` in the report is the list
{net, from, to} to make there; do it before anything reads the netlist, then
board_update must find nothing to change.

Exit 0 clean, 1 a check failed (board unchanged), 2 error.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
from shapely.geometry import LineString
from shapely.ops import nearest_points, unary_union

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import checklib  # noqa: E402
import env  # noqa: E402
import geom  # noqa: E402
import netlist_audit  # noqa: E402
import route_finish  # noqa: E402
import routelib  # noqa: E402
from checklib import CheckError  # noqa: E402

STAY = 1e-3     # mm a swap must save, so that ties leave a pin where it is


def _touches(isl: dict, item, layers) -> bool:
    return any(item.poly.intersects(p) for ly in layers
               for p in isl.get(ly, ()))


def _flat(islands) -> object:
    return unary_union([p for isl in islands for ps in isl.values()
                        for p in ps])


def pin_state(bg, ref: str, num: str) -> dict:
    """{"net", "items", "here", "rest"} of a pin whose line is open, or
    {"net", "fixed": why it can't trade}."""
    pads = [p for p in bg.pads_of(ref=ref) if p.number == num]
    if not pads:
        raise CheckError(f"no pad {ref}.{num} on the board")
    net = pads[0].net
    others = [p for p in bg.pads_of(net=net)
              if (p.ref, p.number) != (ref, num)] if net else []
    if not others:
        return {"net": net, "fixed": "nothing else to reach"}
    mate = netlist_audit._suffix_partner(net)
    if mate in bg.nets:
        return {"net": net, "fixed": f"a pair with {mate}"}
    islands = route_finish.net_islands(bg, net)
    mine = [i for i in islands if any(_touches(i, p, p.layers) for p in pads)]
    rest = [i for i in islands if not any(i is m for m in mine)]
    tracks = [t for t in bg.tracks_of(net=net)
              if any(_touches(i, t, [t.layer]) for i in mine)]
    vias = [v for v in bg.vias_of(net=net)
            if any(_touches(i, v, v.layers) for i in mine)]
    if any(_touches(i, p, p.layers) for i in mine for p in others):
        return {"net": net, "fixed": "connected already"}
    if any(z.fill_on(ly).intersects(p) for z in bg.zones_of(net=net)
           for i in mine for ly, ps in i.items() for p in ps):
        return {"net": net, "fixed": "its copper meets a pour or teardrop"}
    if any(it.locked for it in tracks + vias):
        return {"net": net, "fixed": "locked copper"}
    if any(it.uuid is None for it in tracks + vias):
        raise CheckError(f"copper on {ref}.{num} has no uuid: open and save "
                         "the board in KiCad once")
    return {"net": net, "items": [it.uuid for it in tracks + vias],
            "here": _flat(mine), "rest": _flat(rest)}


def choose(pins: dict, classes: dict) -> dict:
    """{old pin: pin its line gets}, pins of one group, least length left."""
    from scipy.optimize import linear_sum_assignment

    out = {}
    for cls in sorted({classes.get(s["net"], ()) for s in pins.values()}):
        nums = [n for n, s in pins.items()
                if classes.get(s["net"], ()) == cls]
        cost = np.array([[pins[to]["here"].distance(pins[old]["rest"])
                          - (STAY if to == old else 0.0)
                          for to in nums] for old in nums])
        for i, j in zip(*linear_sum_assignment(cost)):
            out[nums[i]] = nums[j]
    return out


def left_to_route(pins: dict, takes: dict) -> tuple[float, int]:
    """(total mm, crossings) of the straight lines still to route."""
    lines = []
    for old, to in takes.items():
        a, b = nearest_points(pins[to]["here"], pins[old]["rest"])
        lines.append(LineString([a, b]))
    return (round(sum(ln.length for ln in lines), 3),
            sum(a.crosses(b) for i, a in enumerate(lines)
                for b in lines[:i]))


def ops_of(ref: str, pins: dict, takes: dict) -> list[dict]:
    ops = []
    for old, to in takes.items():
        if old != to:
            net = pins[old]["net"]
            ops.append({"op": "set_pad_net", "ref": ref, "pad": to,
                        "net": net})
            ops += [{"op": "set_net", "uuid": u, "net": net}
                    for u in pins[to]["items"]]
    return ops


def _counts(rep: dict) -> dict:
    """DRC errors by type, and the open connections as one of them."""
    out: dict[str, int] = {}
    for v in rep["violations"]:
        if v.get("source") == "unconnected":
            out["unconnected"] = out.get("unconnected", 0) + 1
        elif v.get("severity") == "error":
            out[v["check"]] = out.get(v["check"], 0) + 1
    return out


def apply(pcb: Path, ops: list[dict]) -> list[str]:
    """Put ops on the board if the refilled copy passes; else the faults."""
    cli = env.find_kicad_cli()
    if cli is None or env.find_kicad_python(cli) is None:
        raise CheckError("KiCad not found (env.py)")
    import kc
    import route_edit
    import zone_patch
    nets = sorted({op["net"] for op in ops})
    before = geom.load_board(pcb)
    work = Path(tempfile.mkdtemp(prefix=".aiee_pins_", dir=pcb.parent))
    try:
        staged = zone_patch._stage(pcb, work)
        was = _counts(kc.run_drc(cli, staged, refill=True))
        route_edit.apply_ops(staged, ops)
        now = _counts(kc.run_drc(cli, staged, refill=True, save_board=True))
        faults = [f"{now[c] - was.get(c, 0)} new {c}"
                  for c in sorted(now) if now[c] > was.get(c, 0)]
        after = geom.BoardGeom.from_file(staged)
        for net in nets:
            a, b = (len(route_finish.net_islands(g, net))
                    for g in (before, after))
            if b > a:
                faults.append(f"{net} is in {b} pieces, was {a}")
        if not faults:
            os.replace(staged, pcb)
        return faults
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--group", action="append", required=True,
                    metavar="PIN,PIN,...",
                    help="pins that may trade with each other (repeat)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out-report", default=None)
    args = ap.parse_args(argv)
    pcb = Path(args.pcb).resolve()
    if not pcb.is_file():
        raise CheckError(f"board not found: {pcb}")
    groups = [[p.strip() for p in g.split(",") if p.strip()]
              for g in args.group]
    named = [p for g in groups for p in g]
    if twice := sorted({p for p in named if named.count(p) > 1}):
        raise CheckError(f"named twice: {', '.join(twice)}")
    bg = geom.load_board(pcb, refresh=True)
    state = {p: pin_state(bg, args.ref, p) for p in named}
    pro = pcb.with_suffix(".kicad_pro")
    classes = routelib.pro_net_classes(
        json.loads(pro.read_text(encoding="utf-8")) if pro.is_file() else None,
        {s["net"] for s in state.values() if s["net"]})
    pins, takes = {}, {}
    for g in groups:
        free = {p: state[p] for p in g if "fixed" not in state[p]}
        pins |= free
        takes |= choose(free, classes)
    ops = ops_of(args.ref, pins, takes)
    (mm0, x0), (mm1, x1) = (left_to_route(pins, t)
                            for t in ({p: p for p in pins}, takes))
    facts = {
        "swaps": [{"net": pins[a]["net"], "from": a, "to": b}
                  for a, b in takes.items() if a != b],
        "fixed": {p: s["fixed"] for p, s in state.items() if "fixed" in s},
        "open_lines": len(pins),
        "left_mm": {"before": mm0, "after": mm1},
        "crossings": {"before": x0, "after": x1},
        "ops": ops, "written": False}
    violations = []
    if args.dry_run:
        facts["dry_run"] = True
    elif ops:
        faults = apply(pcb, ops)
        facts["written"] = not faults
        violations = [checklib.violation(
            "pin_swap_verify", "error", None, None, None, [args.ref],
            f"{t}: the board is unchanged", "pin_swap") for t in faults]
    return checklib.report("pin_swap", str(pcb), violations,
                           **facts), args.out_report


def main(argv: list[str] | None = None) -> int:
    return checklib.cli_wrap("pin_swap", lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

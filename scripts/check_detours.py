"""Traces that take the long way round: each net's track against its shortest route.

DRC, check_route_style and the gates pass a net that runs across the board and
back to join two pads 20 mm apart. route_quality scores it, but a score nobody
reads stops nothing: a network switch passed every gate with 79 mm of track on
a net that needed 22 mm. This check fails it.

A net is judged when its tracks carry it (route_quality.judge: at least two
pads, no zone of its own, tracks over half the shortest route). Its track
length is held to the shortest 45-degree tree over its pads; a member of a
matched set (a pair, a length_match or length_groups group) is held to the
set's longest member, so tuning to length is not a detour.

  - error    over FAIL_RATIO times the shortest route AND FAIL_MM or more
             longer than it
  - warning  over FAIL_RATIO and WARN_MM or more, or over WARN_RATIO and
             FAIL_MM or more
  - a power net is no finding, only a line in the report's `rails_long`: a
    rail's second path in parallel adds length on purpose, and check_current
    and check_irdrop judge what the length costs it

A net that is long on purpose (a printed heater, a test coupon, a tamper loop,
a line that must go round a shield) is declared in constraints.json, with why:

  "detours_ok": [{"net": "/monitor/LOOP*", "reason": "open-circuit loop
                  round the flex"}]

`net` is a net name or a glob, `max_mm` (optional) still caps its length. A
declared net is listed in the report's `declared`; an entry that matches no
net on the board, or no net that is long, is a warning (stale). route_improve
leaves declared nets as routed.

Output: SPEC section 6. kind: trace_detour (net, `length_mm`, `ideal_mm`,
`ratio`), pos: the piece of track farthest from the net's own pads;
detour_entry_stale. Remediation: reference/remediations/trace_detour.md.
Exit: 0 pass, 1 violations, 2 cannot judge (a missing board, a bad entry).

CLI: --pcb board.kicad_pcb [--constraints c.json] [--out F]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from shapely.geometry import MultiPoint

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import checklib  # noqa: E402
import geom  # noqa: E402
import route_quality as rq  # noqa: E402
from check_length_groups import match_nets  # noqa: E402
from check_testpoints import is_power  # noqa: E402
from checklib import CheckError, violation  # noqa: E402

SCRIPT = "check_detours"
KIND = "trace_detour"
STALE = "detour_entry_stale"
FAIL_RATIO = 2.0
FAIL_MM = 20.0
WARN_RATIO = 1.5
WARN_MM = 10.0
ENTRY_KEYS = {"net", "reason", "max_mm", "note", "notes"}


def grade(length: float, ideal: float) -> str | None:
    """error, warning or None for a track of this length."""
    waste, ratio = length - ideal, length / ideal
    if ratio > FAIL_RATIO and waste >= FAIL_MM:
        return "error"
    if (ratio > FAIL_RATIO and waste >= WARN_MM) or \
            (ratio > WARN_RATIO and waste >= FAIL_MM):
        return "warning"
    return None


def entries(constraints: dict | None) -> list[dict]:
    """constraints detours_ok, each entry validated: an entry that gives no
    reason, or that carries a key this check does not read, excuses nothing."""
    rows = (constraints or {}).get("detours_ok")
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise CheckError("constraints detours_ok is not a list")
    for i, e in enumerate(rows):
        where = f"constraints detours_ok[{i}]"
        if not isinstance(e, dict):
            raise CheckError(f"{where} is not an object")
        for key in ("net", "reason"):
            if not isinstance(e.get(key), str) or not e[key].strip():
                raise CheckError(f"{where} needs a {key}")
        if not e["net"].strip("/*?[]!. "):
            raise CheckError(f"{where}: net {e['net']!r} names every net")
        cap = e.get("max_mm")
        if cap is not None and (isinstance(cap, bool) or
                                not isinstance(cap, (int, float)) or cap <= 0):
            raise CheckError(f"{where}: max_mm must be a length above 0")
        extra = {k for k in e if not k.startswith("_")} - ENTRY_KEYS
        if extra:
            raise CheckError(f"{where}: unknown keys {sorted(extra)}")
    return rows


def declared_nets(constraints: dict | None, nets) -> dict[str, dict]:
    """net -> the detours_ok entry that covers it (the first one)."""
    out: dict[str, dict] = {}
    for e in entries(constraints):
        for n in match_nets(e["net"], nets)[0]:
            out.setdefault(n, e)
    return out


def _far_piece(bg, net: str):
    """The piece of the net's track farthest from its own pads."""
    pads = MultiPoint([p.copper_center for p in bg.pads_of(net=net)])
    hull = pads.convex_hull

    def key(t):
        mid = t.shape.interpolate(0.5, normalized=True)
        return (round(mid.distance(hull), 3), round(mid.distance(pads), 3),
                round(t.length, 3), t.layer, mid.x, mid.y)
    t = max(bg.tracks_of(net=net), key=key)
    mid = t.shape.interpolate(0.5, normalized=True)
    return (mid.x, mid.y), t.layer


def check_board(bg, constraints: dict | None = None,
                pro: dict | None = None) -> tuple[list[dict], dict]:
    nets = rq.score_board(bg, constraints, pro)["nets"]
    ok = declared_nets(constraints, bg.nets)
    violations, declared, rails, used = [], [], [], set()
    judged = 0
    for n, f in nets.items():
        if f["quality"] is None:
            continue
        judged += 1
        length, ideal = f["length_mm"], f["ideal_mm"]
        sev = grade(length, ideal)
        entry = ok.get(n)
        cap = (entry or {}).get("max_mm")
        over_cap = cap is not None and length > cap
        if entry is not None:
            if sev:
                used.add(id(entry))
                declared.append({"net": n, "length_mm": length,
                                 "ideal_mm": ideal,
                                 "reason": entry["reason"]})
            if not over_cap:
                continue
            sev = "error"
        if sev is None:
            continue
        if not over_cap and (f["class"] == "power" or is_power(n)):
            rails.append({"net": n, "length_mm": length, "ideal_mm": ideal})
            continue
        pos, layer = _far_piece(bg, n)
        held = (f"over the {cap:g} mm its detours_ok entry allows"
                if over_cap else
                f"{length / ideal:.1f} times the {ideal:.1f} mm its "
                f"{'matched set needs' if f.get('group') else 'pads need'}")
        violations.append(violation(
            SCRIPT, sev, pos, layer, n,
            {p.ref for p in bg.pads_of(net=n)},
            f"{n}: {length:.1f} mm of track, {held}", SCRIPT, kind=KIND,
            length_mm=length, ideal_mm=ideal,
            ratio=checklib.rnd(length / ideal, 2), net_class=f["class"]))
    for e in entries(constraints):
        if id(e) not in used:
            violations.append(violation(
                SCRIPT, "warning", None, None, e["net"], [],
                f"detours_ok {e['net']}: no net it names is long, "
                f"so the entry excuses nothing", SCRIPT, kind=STALE))
    violations.sort(key=lambda v: (v["severity"] != "error", v["kind"],
                                   -(v.get("length_mm") or 0), v["net"]))
    return violations, {"judged": judged, "declared": declared,
                        "rails_long": rails,
                        "limits": {"fail_ratio": FAIL_RATIO, "fail_mm": FAIL_MM,
                                   "warn_ratio": WARN_RATIO,
                                   "warn_mm": WARN_MM}}


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True, help="path to .kicad_pcb")
    ap.add_argument("--constraints", default=None,
                    help="constraints.json (default: beside the board)")
    ap.add_argument("--out", help="write the report JSON here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.exists():
        raise CheckError(f"board not found: {pcb}")
    cons, pro = rq.load_context(pcb, args.constraints)
    bg = geom.load_board(pcb)
    violations, facts = check_board(bg, cons, pro)
    return checklib.report(
        SCRIPT, pcb, violations, **facts,
        nothing_to_judge=None if facts["judged"] else
        "no net is carried by tracks"), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    raise SystemExit(main())

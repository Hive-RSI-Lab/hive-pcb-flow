#!/usr/bin/env python
"""routed.py - may this exact board file be called routed?

Zero open connections is not "routed". A board is routed when the two gates
that judge finished copper have both PASSED on this version of it:

  drc_routed   KiCad's DRC, schematic parity, no unconnected pad
  verify       every design check: power paths, trace shapes, pairs,
               connectors, and the rest of verify_all

The answer comes from the workspace's state.json, where gate.py records each
run with the hashes of the files it read. So an edit after the last run turns
the answer back to NOT ROUTED by itself, and so does a verify run that had to
skip a check (a missing input), because nobody has seen what it would say.
A check that ran but could not judge some part or net doesn't block the
answer; the sentence says how many such checks there were, since "routed" is
silent about what they left out. A verify recorded from a saved report
(gate.py --report) is tied to the board file only: nothing shows which
constraints.json that report read.

It is a status, not a wall: it stops nothing. Quote its line wherever a
report, a picture or a message says how far the routing is.

  routed.py --pcb kicad/<board>.kicad_pcb [--run] [--out routed.json]

--run runs both gates first (gate.py, recorded as always), then answers.

Report: status pass (routed) | violations (not routed), `routed` true/false,
`line` (one sentence to quote) and `gates`: per gate {ok, why}.
Exit 0 routed, 1 not routed, 2 could not tell (no such board file).
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS / "lib"))

import checklib  # noqa: E402
import statelib  # noqa: E402

SCRIPT = "routed"
GATES = ("drc_routed", "verify")
SHOWN = 4       # skipped checks named in the sentence before "and N more"


def _names(items) -> str:
    items = list(items)
    more = len(items) - SHOWN
    return ", ".join(items[:SHOWN]) + (f" and {more} more" if more > 0 else "")


def judge(name: str, entry: dict | None, current: dict) -> dict:
    """{ok, why} for one gate: did it pass, on these files, in full?"""
    def no(why: str) -> dict:
        return {"ok": False, "why": why}

    if not isinstance(entry or {}, dict) or not isinstance(
            (entry or {}).get("last") or {}, dict):
        return no("has a damaged record; run it again")
    last = (entry or {}).get("last") or {}
    if not last:
        return no("has never been run")
    fresh = statelib.gate_freshness(entry, current)
    when = last.get("ts") or "an unknown time"
    if fresh["changed_inputs"]:
        return no(f"last run ({when}) was on another version: "
                  f"{', '.join(fresh['changed_inputs'])} changed since")
    if fresh["unrecorded_inputs"]:
        return no(f"last run ({when}) did not record these files it depends "
                  f"on: {', '.join(fresh['unrecorded_inputs'])}; run it again")
    if fresh["hash_valid"] is None:
        return no(f"last run ({when}) did not record which files it read")
    if fresh["stale_marks"]:
        return no(f"was marked out of date by an edit after its last run "
                  f"({when})")
    if entry.get("status") != "pass":
        return no(f"failed with {last.get('failing_count', '?')} finding(s) "
                  f"({when})")
    if name == "verify":
        if not isinstance(last.get("not_run"), list):
            return no(f"last run ({when}) did not record whether any check "
                      "was skipped; run it again")
        if not all(isinstance(n, str) for n in last["not_run"]):
            return no(f"last run ({when}) has a damaged list of skipped "
                      "checks; run it again")
        if last["not_run"]:
            return no(f"passed but {len(last['not_run'])} check(s) could not "
                      f"run: {_names(last['not_run'])}")
    if name == "drc_routed" and not (last.get("inputs") or {}).get("sch"):
        return no("passed, but there was no schematic to compare the board "
                  "with")
    why = f"passed on this version ({when})"
    part, idle = last.get("partly_judged") or {}, last.get("nothing_to_judge")
    if not isinstance(part, dict) or not isinstance(idle or [], (list, dict)):
        return no(f"last run ({when}) has a damaged record; run it again")
    if part:
        why += (f", but {len(part)} check(s) could not judge everything: "
                f"{_names(f'{n} ({k})' for n, k in part.items())}")
    if idle:
        why += f"; {len(idle)} check(s) found nothing to judge"
    return {"ok": True, "why": why}


def status(pcb: Path) -> dict:
    """{routed, line, gates, workspace} for one board file."""
    def answer(gates: dict, ws: Path | None, why: str | None = None) -> dict:
        ok = why is None and all(g["ok"] for g in gates.values())
        text = why or "; ".join(f"{n} {g['why']}" for n, g in gates.items()
                                if ok or not g["ok"])
        return {"routed": ok, "gates": gates,
                "workspace": str(ws) if ws else None,
                "line": f"{'ROUTED' if ok else 'NOT ROUTED'}: {text}"}

    ws = statelib.find_workspace(pcb)
    if ws is None:
        return answer({}, None, "no state.json above this file, so no check "
                                "is on record for it")
    data = checklib.load_json(ws / "state.json", "state")
    board, reg = data.get("board") or "", data.get("artifacts") or {}
    imap = statelib.load_map()
    mine = ws / statelib.kind_path("pcb", board, imap, reg, ws)
    if mine.resolve() != pcb.resolve():
        return answer({}, ws, "this is not the workspace's own board file "
                              f"({mine.relative_to(ws).as_posix()}), so its "
                              "checks do not cover it")
    recorded = data.get("gates") or {}
    return answer({g: judge(g, recorded.get(g), statelib.gate_input_hashes(
        ws, board, g, imap, reg)) for g in GATES}, ws)


def run_gates(pcb: Path) -> list[str]:
    """Run both gates on the board; the ones that could not run at all."""
    broken = []
    for g in GATES:
        r = subprocess.run([sys.executable, str(SCRIPTS / "gate.py"), "--gate",
                            g, str(pcb), "--summary"],
                           stdout=subprocess.DEVNULL)
        if r.returncode not in (0, 1):
            broken.append(g)
    return broken


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="routed.py", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--run", action="store_true",
                    help="run drc_routed and verify first")
    ap.add_argument("--out")
    args = ap.parse_args(argv)

    def run():
        pcb = Path(args.pcb)
        if not pcb.is_file():
            raise checklib.CheckError(f"no such board: {pcb}")
        broken = run_gates(pcb) if args.run else []
        st = status(pcb)
        if broken:
            st["routed"] = False
            st["line"] = (f"NOT ROUTED: {', '.join(broken)} could not run "
                          "(see its message above)")
        print(st["line"], file=sys.stderr)
        payload = {"script": SCRIPT, "board": pcb.name,
                   "status": "pass" if st["routed"] else "violations",
                   "could_not_run": broken, **st}
        return checklib.stamp(payload, pcb), args.out

    return checklib.cli_wrap(SCRIPT, run)


if __name__ == "__main__":
    raise SystemExit(main())

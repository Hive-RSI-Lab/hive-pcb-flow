#!/usr/bin/env python3
"""The Hive connectors a board job's steps need, and when (goal-to-board G5c).

A connector here is an account or channel the person sets up for the Hive
(the JLCPCB sign-in, a reach channel), not a part on the board. Each step
names the ones it needs in reference/step-connectors.json, keyed by the
state.py phase the step runs in, and a run asks for one, through a setup card
(`h2 approve ask --setup KIND`), only when it enters that step: a job that
stops before the quote has asked for none. `state.py set-phase` lists a step's
connectors under connectors_needed as the run enters it; this prints the table.

    pcb-flow connectors [--phase P] [--json]

stdlib only, no venv.
"""
import argparse
import json
import sys
from pathlib import Path

TABLE = Path(__file__).resolve().parent.parent / "reference" / "step-connectors.json"


def load(path=TABLE):
    """{phase: [{kind, at, why, test?}]} from the table; a missing or broken
    table reads as no connectors anywhere, never as a crash in set-phase."""
    try:
        steps = json.loads(Path(path).read_text(encoding="utf-8"))["steps"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    if not isinstance(steps, dict):
        return {}
    return {str(k): [c for c in v if isinstance(c, dict) and c.get("kind")]
            for k, v in steps.items() if isinstance(v, list)}


def needed(phase, path=TABLE):
    """The connectors the step run in `phase` needs, in table order."""
    return load(path).get(str(phase), [])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pcb-flow connectors", description=__doc__.split("\n")[0])
    ap.add_argument("--phase", help="only this step (P0..P10, done)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--table", default=str(TABLE), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    t = load(a.table)
    if a.phase:
        t = {a.phase: t.get(a.phase, [])}
    if a.json:
        print(json.dumps(t, indent=1))
        return 0
    for ph, cs in t.items():
        if not cs:
            print(f"{ph}: none")
        for c in cs:
            print(f"{ph}: {c['kind']} at {c.get('at', ph)}: {c.get('why', '')}"
                  + (f" (check: {c['test']})" if c.get("test") else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())

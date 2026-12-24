"""check_crystal.py - does each crystal sit close to the chip it clocks? (P8)

The rule and its source live in lib/crystallib.py. The P6 place gate
(place_metrics.py) runs it too, so this re-check catches a part moved after
placement.

 - crystal_far (warning): the crystal's longest line to its chip is over 12 mm,
   pad to pad in a straight line.

`crystals` gives every crystal measured, with each line's distance and whether
the crystal is on its chip's side of the board. `not_judged` names one whose
two lines don't both reach one U or IC part, and one whose designator is used
twice. An oscillator is not measured.

CLI: --pcb board.kicad_pcb [--out report.json]; exit 0/1/2 per SPEC section 6.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import checklib  # noqa: E402
import crystallib  # noqa: E402
import geom  # noqa: E402

SCRIPT = "check_crystal"


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    violations, facts, not_judged = crystallib.judge(geom.load_board(pcb))
    for v in violations:
        v["check"] = "crystal"
        v["source"] = SCRIPT
    return checklib.report(
        SCRIPT, str(pcb), violations, crystals=facts, not_judged=not_judged,
        nothing_to_judge=None if facts else
        "no crystal with both lines on one chip"), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

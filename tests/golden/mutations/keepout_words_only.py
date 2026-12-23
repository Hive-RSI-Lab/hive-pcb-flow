"""Mutant: keepout-words-only (blinky2).

Declaration fault: constraints.json keeps a 6 x 4 mm antenna area clear in
words ("no copper on any layer") but leaves out "copper": true, so keepout_gen
draws no rule area and the B.Cu GND pour runs straight over it. The board is
the golden's own; KiCad's DRC can't know of the area. Must be caught by
check_keepout (kind "keepout_uncovered" at the area's middle).
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = json.loads((mutlib.GOLDEN / "blinky2" / "constraints.json")
                      .read_text(encoding="utf-8"))
    cons.setdefault("placement", {})["keepouts"] = [
        {"rect": [126, 114, 132, 118], "side": "front",
         "reason": "module antenna end: no copper on any layer"}]
    return text, {"rect": [126, 114, 132, 118],
                  "sidecars": {"constraints.json": json.dumps(cons, indent=1)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("keepout-words-only", "blinky2", surgery))

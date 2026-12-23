"""Mutant: body-over-height (blinky2).

CONSTRAINTS fault (issue #1622): the enclosure's lid sits 8 mm above the
board and nothing compared the parts with it. constraints.json declares the
lid (mechanical.height_limits, top, 8 mm); the copper doesn't change. J1 and
J2 are 2.54 mm vertical pin headers whose pins reach 8.54 mm, so the lid can't
close. Must be caught by check_body_clash (kind "body_over_height", refs J1
and J2, one finding each).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["mechanical"] = {"height_limits": [
        {"side": "top", "max_mm": 8.0, "why": "inside face of the lid"}]}
    return text, {"refs": ["J1", "J2"],
                  "sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("body-over-height", "blinky2", surgery))

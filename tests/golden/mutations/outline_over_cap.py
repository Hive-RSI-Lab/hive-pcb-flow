"""Mutant: outline-over-cap (blinky2).

CONSTRAINTS fault (issue #1593): the brief caps the board at 48 x 40 mm and
the outline was drawn 50 x 40. constraints.json declares the cap
(mechanical.outline_max_mm); the copper doesn't change. Must be caught by
check_mounting (kind "outline_over_cap" at the outline's centre). Quiet twin:
a 40 x 50 cap, the same room turned (tests/test_check_mounting.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["mechanical"] = {"outline_max_mm": [48, 40]}
    return text, {"outline_mm": [50, 40],
                  "sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("outline-over-cap", "blinky2", surgery))

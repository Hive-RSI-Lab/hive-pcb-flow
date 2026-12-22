"""Mutant: mounting-hole-off-pattern (blinky2).

MECHANICAL fault (issue #1593): the case has its boss 5 mm in and 34 mm down
from the board's top left corner, and the M3 hole was placed 36 mm down, so
the screw misses the boss by 2 mm. constraints.json declares the case's
pattern (mechanical.mounting_holes). KiCad's DRC doesn't know the case. Must
be caught by check_mounting (kind "mounting_pattern_mismatch" at the declared
spot).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (105, 136)


def surgery(text):
    text = mutlib.append_items(text, mutlib.m3_hole_sexpr(
        "H1", AT, "a9e7a000-0000-4000-8000-00000000159"), "H1")
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["mechanical"] = {"mounting_holes": {
        "holes": [{"x": 5, "y": 34, "drill_mm": 3.2}]}}
    return text, {"ref": "H1", "at": list(AT),
                  "sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("mounting-hole-off-pattern", "blinky2", surgery))

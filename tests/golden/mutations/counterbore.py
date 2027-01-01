"""Mutant: counterbore (blinky2).

FAB fault: an M3 hole with a flat-bottomed recess for a cap screw, 6 mm wide and
0.8 mm deep. JLC makes cone-shaped countersinks only ("the cylindrical type is
not supported"). KiCad's DRC passes it. Must be caught by dfm_check (kind
"dfm_counterbore" on H1). Quiet twin: the plain hole
(tests/test_dfm_board_shape.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (144.0, 135.0)


def surgery(text, sink="counterbore (size 6) (depth 0.8)"):
    hole = mutlib.m3_hole_sexpr("H1", AT, "a9e7a000-0000-4000-8000-00000000075")
    old = "(drill 3.2) "
    if hole.count(old) != 1:
        raise mutlib.SurgeryError("the hole's drill not found")
    return mutlib.append_items(text, hole.replace(
        old, old + f"(front_post_machining {sink}) "), "the hole"), {
            "ref": "H1", "sink": sink}


if __name__ == "__main__":
    sys.exit(mutlib.run("counterbore", "blinky2", surgery))

"""Mutant: countersink-too-deep (blinky2).

FAB fault: an M3 hole countersunk 6.5 mm wide at 90 degrees. The cone is
1.65 mm deep and the board 1.6 mm thick, so no straight hole wall is left and
the screw pulls through. JLC wants more than 0.2 mm left. KiCad's DRC passes it.
Must be caught by dfm_check (kind "dfm_countersink_depth" on H1). Quiet twin: a
countersink 5.6 mm wide, which leaves 0.4 mm (tests/test_dfm_board_shape.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (144.0, 135.0)


def surgery(text, sink="countersink (size 6.5) (angle 90)"):
    hole = mutlib.m3_hole_sexpr("H1", AT, "a9e7a000-0000-4000-8000-00000000075")
    old = "(drill 3.2) "
    if hole.count(old) != 1:
        raise mutlib.SurgeryError("the hole's drill not found")
    return mutlib.append_items(text, hole.replace(
        old, old + f"(front_post_machining {sink}) "), "the hole"), {
            "ref": "H1", "sink": sink}


if __name__ == "__main__":
    sys.exit(mutlib.run("countersink-too-deep", "blinky2", surgery))

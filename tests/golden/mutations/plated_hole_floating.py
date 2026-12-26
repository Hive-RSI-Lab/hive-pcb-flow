"""Mutant: plated-hole-floating (blinky2).

MECHANICAL fault (issue #1775): an M3 mounting hole is plated and its pad is on
no net, so the screw, the washer and the case metal they touch float beside the
circuit. DRC has nothing to say about a pad with no net. Must be caught by
check_mounting (kind "plated_hole_no_net" at the hole). Quiet twin: the same
hole on GND (tests/test_check_mounting.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (105, 136)


def surgery(text):
    hole = mutlib.m3_hole_sexpr("H1", AT,
                                "a9e7a000-0000-4000-8000-00000000177")
    for old, new, what in (('"" np_thru_hole', '"1" thru_hole', "plate it"),
                           ("(size 3.2 3.2)", "(size 6.4 6.4)", "its ring")):
        hole = mutlib.replace_once(hole, old, new, what)
    return mutlib.append_items(text, hole, "H1"), {"ref": "H1",
                                                   "at": list(AT)}


if __name__ == "__main__":
    sys.exit(mutlib.run("plated-hole-floating", "blinky2", surgery))

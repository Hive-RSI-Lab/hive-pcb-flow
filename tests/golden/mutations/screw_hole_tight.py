"""Mutant: screw-hole-tight (blinky2).

MECHANICAL fault: a mounting hole named for an M3 screw is drilled 3.0 mm, the
screw's own diameter. ISO 273 gives M3 at least 3.2 mm, so the screw binds or
doesn't go in. KiCad's DRC doesn't know the screw. Must be caught by
check_mounting (kind "screw_hole_tight" at the hole). Quiet twin: the same hole
at 3.2 mm (tests/test_check_mounting.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (105, 136)


def surgery(text):
    hole = mutlib.m3_hole_sexpr("H1", AT,
                                "a9e7a000-0000-4000-8000-00000000233")
    for old, new, what in (("(size 3.2 3.2)", "(size 3 3)", "its size"),
                           ("(drill 3.2)", "(drill 3)", "its drill")):
        hole = mutlib.replace_once(hole, old, new, what)
    return mutlib.append_items(text, hole, "H1"), {"ref": "H1",
                                                   "at": list(AT)}


if __name__ == "__main__":
    sys.exit(mutlib.run("screw-hole-tight", "blinky2", surgery))

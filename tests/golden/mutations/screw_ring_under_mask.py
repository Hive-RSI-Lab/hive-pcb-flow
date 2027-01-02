"""Mutant: screw-ring-under-mask (blinky2).

MECHANICAL fault: a plated M3 mounting hole has a 6.4 mm ground ring, and its pad
has no mask layer, so solder mask covers the ring on both sides. The screw head
sits on mask and the case isn't joined to ground. KiCad's DRC passes it. Must be
caught by check_mounting (kind "screw_ring_masked" at the hole). Quiet twin: the
ring open on one side (tests/test_check_mounting.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (105, 136)


def surgery(text, layers='"*.Cu"'):
    hole = mutlib.m3_hole_sexpr("H1", AT,
                                "a9e7a000-0000-4000-8000-00000000751")
    for old, new, what in (
            ('"" np_thru_hole', '"1" thru_hole', "plate it"),
            ("(size 3.2 3.2)", "(size 6.4 6.4)", "its ring"),
            ('(layers "*.Cu" "*.Mask")', f'(layers {layers}) (net "GND")',
             "its mask and net")):
        hole = mutlib.replace_once(hole, old, new, what)
    return mutlib.append_items(text, hole, "H1"), {"ref": "H1",
                                                   "at": list(AT)}


if __name__ == "__main__":
    sys.exit(mutlib.run("screw-ring-under-mask", "blinky2", surgery))

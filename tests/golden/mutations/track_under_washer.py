"""Mutant: track-under-washer (blinky2).

MECHANICAL fault (issue #1593): an M3 hole placed with a +5V track 2.8 mm
from its centre. The copper clears the drill, so KiCad's DRC passes it, but an
M3 washer is 7 mm across: tightened, it cuts the mask over the track and puts
5 V on the case. Must be caught by check_mounting (kind
"copper_under_washer", ref H1, net +5V).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (105, 114.5)


def surgery(text):
    text = mutlib.append_items(text, mutlib.m3_hole_sexpr(
        "H1", AT, "a9e7a000-0000-4000-8000-00000000158"), "H1")
    return text, {"ref": "H1", "at": list(AT)}


if __name__ == "__main__":
    sys.exit(mutlib.run("track-under-washer", "blinky2", surgery))

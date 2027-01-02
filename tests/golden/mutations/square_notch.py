"""Mutant: square-notch (blinky2).

FAB fault: a 3 x 6 mm notch in the left edge, drawn with square inside corners
for a rib of the case. JLC's smallest cutter is 0.8 mm wide, so each corner
comes out with a radius of 0.4 mm or more and the rib doesn't go in. KiCad's
DRC passes it. Must be caught by dfm_check (kind "dfm_square_corner" at the
notch). Quiet twin: the same notch with a relief in both corners
(tests/test_dfm_board_shape.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

Y = (114.0, 120.0)
DEEP = 3.0
RELIEF = 0.6                    # how far a relief reaches past the corner


def surgery(text, relief=False):
    x, (y0, y1), r = 100 + DEEP, Y, RELIEF
    if relief:                  # a slot 1.2 mm wide, run on past each corner
        notch = [(100, y0), (x - 2 * r, y0), (x - 2 * r, y0 - r), (x, y0 - r),
                 (x, y1 + r), (x - 2 * r, y1 + r), (x - 2 * r, y1), (100, y1)]
    else:
        notch = [(100, y0), (x, y0), (x, y1), (100, y1)]
    return mutlib.redraw_edge(text, [
        (100, 100), *notch, (100, 140), (150, 140), (150, 100)],
        "a9e7a000-0000-4000-8000-000000000732"), {"notch": notch}


if __name__ == "__main__":
    sys.exit(mutlib.run("square-notch", "blinky2", surgery))

"""Mutant: second-board-outline (blinky2).

FAB fault: the outline of a second small board, 20 x 10 mm, lies under the
first in the same file. The fab takes one design per order, so it stops the
order or charges for two. KiCad's DRC passes it. Must be caught by dfm_check
(kind "dfm_second_outline" at the second outline). Quiet twin: the same shape
inside the board, where it is a cutout (tests/test_dfm_board_shape.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

BELOW = (104.0, 146.0, 124.0, 156.0)


def surgery(text, at=BELOW):
    x0, y0, x1, y1 = at
    return mutlib.append_items(text, mutlib.edge_poly_sexpr(
        [(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
        "a9e7a000-0000-4000-8000-000000000772"), "the second outline"), {
            "second": list(at)}


if __name__ == "__main__":
    sys.exit(mutlib.run("second-board-outline", "blinky2", surgery))

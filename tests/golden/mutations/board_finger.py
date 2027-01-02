"""Mutant: board-finger (blinky2).

FAB fault: two notches for case ribs in the left edge, 3 mm deep, leave a
finger of board 1.2 mm wide between them. JLC wants no part of a board under
2 mm wide after milling: the finger snaps off. KiCad's DRC passes it. Must be
caught by dfm_check (kind "dfm_narrow_board" at the finger). Quiet twin: the
same notches 3 mm apart (tests/test_dfm_board_shape.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

MIDDLE = 117.0
DEEP = 3.0
LONG = 2.0                      # up to panel_gap_mm: no square-corner finding


def surgery(text, finger=1.2):
    x, y0, y1 = 100 + DEEP, MIDDLE - finger / 2, MIDDLE + finger / 2
    notches = [(100, y0 - LONG), (x, y0 - LONG), (x, y0), (100, y0),
               (100, y1), (x, y1), (x, y1 + LONG), (100, y1 + LONG)]
    return mutlib.redraw_edge(text, [
        (100, 100), *notches, (100, 140), (150, 140), (150, 100)],
        "a9e7a000-0000-4000-8000-000000000771"), {"finger_mm": finger}


if __name__ == "__main__":
    sys.exit(mutlib.run("board-finger", "blinky2", surgery))

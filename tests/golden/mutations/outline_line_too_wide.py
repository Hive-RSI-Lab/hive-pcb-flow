"""Mutant: outline-line-too-wide (blinky2).

FAB fault: the board's outline is drawn with a line 1 mm wide, so the board is
51 x 41 mm over the outer side of the line and 49 x 39 mm over its inner side.
JLC cuts along the middle and asks for a line of 0.15 to 0.2 mm. KiCad's DRC
passes it. Must be caught by dfm_check (kind "dfm_outline_width" on the
outline). Quiet twin: a line 0.2 mm wide (tests/test_dfm_board_shape.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text, width=1.0):
    text = mutlib.redraw_edge(
        text, [(100, 100), (100, 140), (150, 140), (150, 100)],
        "a9e7a000-0000-4000-8000-000000000773")
    at = text.index("(width 0.1)", text.index("\t(gr_poly\n"))
    return text[:at] + f"(width {width:g})" + text[at + 11:], {
        "width_mm": width}


if __name__ == "__main__":
    sys.exit(mutlib.run("outline-line-too-wide", "blinky2", surgery))

"""Mutant: vcut-round-corners (blinky2).

FAB fault: the board's corners get a 4 mm radius, and a note asks for V-cuts on
all four sides with no gap between the boards. A V-cut is a straight line, so
the corners come out square, 1.66 mm past the outline. KiCad's DRC passes it.
Must be caught by dfm_check (kind "vcut_round_corner"). Quiet twins: the cuts on
two opposite sides, and the same note on square corners
(tests/test_vcut_lines.py).
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

NOTE = "NO GAP BETWEEN BOARDS. PART THEM BY V-CUT ON ALL FOUR SIDES"
LINE = ('\t(gr_line\n\t\t(start {:g} {:g})\n\t\t(end {:g} {:g})\n'
        '\t\t(stroke\n\t\t\t(width 0.15)\n\t\t\t(type default)\n\t\t)\n'
        '\t\t(layer "Dwgs.User")\n'
        '\t\t(uuid "a9e7a000-0000-4000-8000-0000008201{:02d}")\n\t)\n')
LINES = {"left": (100, 95, 100, 145), "right": (150, 95, 150, 145),
         "top": (95, 100, 155, 100), "bottom": (95, 140, 155, 140)}


def outline(r, x0=100.0, y0=100.0, x1=150.0, y1=140.0):
    pts = []
    for cx, cy, a in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0),
                      (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
        for i in range(13 if r else 1):
            t = math.radians(a + i * 7.5)
            pts.append((cx + r * math.cos(t), cy + r * math.sin(t)))
    return pts


def surgery(text, r=4.0, note=NOTE, sides=()):
    """`sides`: V-cut lines drawn along these sides of the board."""
    text = mutlib.redraw_edge(text, outline(r),
                              "a9e7a000-0000-4000-8000-000000820001")
    lines = "".join(LINE.format(*LINES[s], i) for i, s in enumerate(sides))
    return mutlib.append_items(text, lines + mutlib.note_sexpr(
        note, (100, 148), "a9e7a000-0000-4000-8000-000000820002"),
        "the V-cut note"), {"radius_mm": r}


if __name__ == "__main__":
    sys.exit(mutlib.run("vcut-round-corners", "blinky2", surgery))

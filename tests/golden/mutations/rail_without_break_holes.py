"""Mutant: rail-without-break-holes (blinky2).

FAB fault: a 5 mm break-off rail below the board hangs on two solid 6 mm tabs.
They have no row of break holes and no V-score, so the rail has to be sawn off.
KiCad's DRC passes it. Must be caught by dfm_check (kind "dfm_solid_rail").
Quiet twin: a row of 0.6 mm unplated holes across both tabs
(tests/test_dfm_board_shape.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

RAIL = (105.0, 145.0, 142.0, 147.0)         # x0, x1, top, bottom
TAB = 6.0


def surgery(text, holes=False):
    x0, x1, top, low = RAIL
    gap = [(x0 + TAB, 140), (x1 - TAB, 140), (x1 - TAB, top), (x0 + TAB, top)]
    text = mutlib.redraw_edge(text, [
        (100, 100), (150, 100), (150, 140), (x1, 140), (x1, low), (x0, low),
        (x0, 140), (100, 140)], "a9e7a000-0000-4000-8000-000000000733")
    items = mutlib.edge_poly_sexpr(gap, "a9e7a000-0000-4000-8000-000000000734")
    if holes:
        n = 0
        for left in (x0, x1 - TAB):
            for i in range(6):
                x, n = left + 0.9 + 0.85 * i, n + 1
                items += (f"\t(gr_circle\n\t\t(center {x:g} 140.3)\n"
                          f"\t\t(end {x + 0.3:g} 140.3)\n\t\t(stroke\n"
                          "\t\t\t(width 0.1)\n\t\t\t(type default)\n\t\t)\n"
                          "\t\t(fill no)\n\t\t(layer \"Edge.Cuts\")\n\t\t(uuid "
                          f"\"a9e7a000-0000-4000-8000-0000000007{40 + n}\")\n\t)\n")
    return mutlib.append_items(text, items, "the gap"), {"rail": list(RAIL)}


if __name__ == "__main__":
    sys.exit(mutlib.run("rail-without-break-holes", "blinky2", surgery))

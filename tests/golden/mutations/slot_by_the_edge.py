"""Mutant: slot-by-the-edge (blinky2).

FAB fault: a slot for a cable tie, 1.5 x 5.5 mm, leaves a strip of board 0.5 mm
wide along the left edge. It breaks off in milling or when the tie is pulled.
JLC's support gives 0.3 mm as the least from a slot to the edge, and the cutter
is off by up to 0.2 mm on each side. KiCad's DRC passes it. Must be caught by
dfm_check (kind "dfm_thin_strip" at the strip). Quiet twin: the slot 1.5 mm
from the edge (tests/test_dfm_board_shape.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

Y = (114.0, 119.5)
WIDE = 1.5


def surgery(text, strip=0.5):
    x0, x1 = 100 + strip, 100 + strip + WIDE
    slot = [(x0, Y[0]), (x1, Y[0]), (x1, Y[1]), (x0, Y[1])]
    return mutlib.append_items(text, mutlib.edge_poly_sexpr(
        slot, "a9e7a000-0000-4000-8000-000000000731"), "the slot"), {
            "slot": slot, "strip_mm": strip}


if __name__ == "__main__":
    sys.exit(mutlib.run("slot-by-the-edge", "blinky2", surgery))

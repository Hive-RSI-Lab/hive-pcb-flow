"""Mutant: slot-too-narrow (blinky2).

FAB fault: a slot is drawn on Edge.Cuts, 0.3 mm wide and 3 mm long. JLC's
capabilities page gives 1.0 mm as the minimum non-plated slot width (it is
milled), so the slot can't be made as drawn. KiCad's DRC passes it: the board
outline is closed and the copper keeps its distance. Must be caught by
dfm_check (kind "dfm_cutout_width" at the slot). Quiet twin: the same slot
1.0 mm wide (tests/test_dfm_cutouts.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (105, 130)


def slot_sexpr(width: float) -> str:
    x, y = AT
    return (f"\t(gr_rect\n\t\t(start {x - width / 2:g} {y - 1.5:g})\n"
            f"\t\t(end {x + width / 2:g} {y + 1.5:g})\n"
            "\t\t(stroke\n\t\t\t(width 0.1)\n\t\t\t(type default)\n\t\t)\n"
            "\t\t(fill no)\n\t\t(layer \"Edge.Cuts\")\n"
            "\t\t(uuid \"a9e7a000-0000-4000-8000-000000000701\")\n\t)\n")


def surgery(text, width=0.3):
    return mutlib.append_items(text, slot_sexpr(width), "the slot"), {
        "at": list(AT), "width_mm": width}


if __name__ == "__main__":
    sys.exit(mutlib.run("slot-too-narrow", "blinky2", surgery))

"""Mutant: cut-line-off-bar (blinky2).

FOOTPRINT fault: JP1, a 2-pad solder link that ships closed (/BOOT0 to GND),
prints its dashed cut line 1.9 mm to the right of the gap, past pad 2, and not
over the copper bar. Whoever cuts on the line leaves the link closed. Nothing
in KiCad ties a printed line to the copper it speaks of.
Must be caught by check_net_tie (kind "cut_line_off_bar", ref JP1, F.SilkS).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from link_bar_past_pads import link


def surgery(text):
    text = mutlib.append_items(text, link(0.6, 1.9), "closed solder link, cut line beside it")
    return text, {"ref": "JP1", "cut_line_x_mm": 1.9, "layer": "F.SilkS"}


if __name__ == "__main__":
    sys.exit(mutlib.run("cut-line-off-bar", "blinky2", surgery))

"""Mutant: plane-drawn-as-a-grid (blinky2).

The GND plane on B.Cu is set to KiCad's hatched fill, 0.25 mm lines with 1 mm
gaps, which leaves 36% of the copper. Must be caught by dfm_check (kind
"dfm_hatched_plane", net GND).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

GRID = ("(fill yes\n\t\t\t(mode hatch)\n\t\t\t(hatch_thickness 0.25)\n"
        "\t\t\t(hatch_gap 1)\n\t\t\t(hatch_orientation 0)")


def surgery(text):
    i = text.index('(layer "B.Cu")', text.index("\t(zone\n"))
    j = text.index("(fill yes", i)
    return text[:j] + GRID + text[j + len("(fill yes"):], {"net": "GND"}


if __name__ == "__main__":
    sys.exit(mutlib.run("plane-drawn-as-a-grid", "blinky2", surgery))

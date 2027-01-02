"""Mutant: via-hole-too-big (blinky2).

FAB fault: the GND via at (117.5, 122) becomes 1.2 mm with a 0.7 mm hole and
stays tented like the rest. JLC covers via holes up to 0.5 mm; over this one
the mask breaks, and flux and wash water stay in the half-shut hole. KiCad's
DRC passes it. Must be caught by check_wicking (kind
"via_hole_too_big_for_mask" at the via).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

OLD = "\t\t(at 117.5 122)\n\t\t(size 0.6)\n\t\t(drill 0.3)\n"


def surgery(text, size: float = 1.2, hole: float = 0.7):
    new = OLD.replace("0.6", f"{size:g}").replace("0.3", f"{hole:g}")
    text = mutlib.replace_once(text, OLD, new, "via at (117.5, 122)")
    return text, {"via": [117.5, 122.0], "hole_mm": hole}


if __name__ == "__main__":
    sys.exit(mutlib.run("via-hole-too-big", "blinky2", surgery))

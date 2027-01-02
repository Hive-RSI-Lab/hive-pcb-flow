"""Mutant: mask-webs-left-out (blinky2).

FAB fault: blinky2's thinnest web of solder mask is set to 0.4 mm, so KiCad leaves out
each thinner strip between pads. KiCad's DRC passes it. Must be caught by dfm_check
(kind "setting_not_usual"). Quiet twin: 0.1 mm (tests/test_dfm_file_settings.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text, line="solder_mask_min_width 0.4"):
    old = "(pad_to_mask_clearance 0)"
    return mutlib.replace_once(text, old, f"{old}\n\t\t({line})",
                               "mask web"), {"line": line}


if __name__ == "__main__":
    sys.exit(mutlib.run("mask-webs-left-out", "blinky2", surgery))

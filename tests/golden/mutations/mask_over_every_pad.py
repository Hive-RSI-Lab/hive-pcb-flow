"""Mutant: mask-over-every-pad (blinky2).

FAB fault: blinky2's solder mask expansion is -0.15 mm, so mask lies on the edges of
every pad. KiCad's DRC passes it. Must be caught by dfm_check (kind
"mask_covers_pads"). Quiet twin: an expansion of 0.05
(tests/test_dfm_file_settings.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text, mm="-0.15"):
    text = mutlib.replace_once(text, "(pad_to_mask_clearance 0)",
                               f"(pad_to_mask_clearance {mm})", "mask expansion")
    return text, {"mm": mm}


if __name__ == "__main__":
    sys.exit(mutlib.run("mask-over-every-pad", "blinky2", surgery))

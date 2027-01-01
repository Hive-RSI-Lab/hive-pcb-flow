"""Mutant: fp-cap-pads-wide (blinky2).

LIBRARY fault: both pads of C5, an 0805 ceramic capacitor 1.25 mm wide, are
2.2 mm wide instead of the stock 1.45. The pads' places, count and gap are
unchanged, and the extra solder passes more of a board bend into the chip.
Must be caught by check_fp_geometry (kind "fp_cap_pads_wide", ref C5, at
C5's origin).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    s, e = mutlib.footprint_block(text, "C5")
    block = text[s:e]
    for x in ("-0.95", "0.95"):
        block = mutlib.replace_once(block, f"(at {x} 0 90)\n\t\t\t(size 1 1.45)",
                                    f"(at {x} 0 90)\n\t\t\t(size 1 2.2)", f"C5's pad at {x}")
    return text[:s] + block + text[e:], {"ref": "C5", "pad_width_mm": [1.45, 2.2]}


if __name__ == "__main__":
    sys.exit(mutlib.run("fp-cap-pads-wide", "blinky2", surgery))

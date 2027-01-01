"""Mutant: fp-slot-turned-usb (usbbuck4).

LIBRARY fault: one of the four shell legs of the USB receptacle J1 (the pad
"SH" at 3.5, 1.3 in the footprint) is turned a quarter, slot and copper
both. The slot keeps its 0.5 x 1.15 mm, so its two sides still match KiCad's
stock footprint, and the flat leg meets its narrow side. Must be caught by
check_fp_geometry (kind "fp_slot_turned_vs_stock", ref J1, at J1's origin).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    s, e = mutlib.footprint_block(text, "J1")
    block = mutlib.replace_once(text[s:e], "thru_hole oval\n\t\t\t(at 3.5 1.3 270)",
                                "thru_hole oval\n\t\t\t(at 3.5 1.3 180)", "J1's leg")
    return text[:s] + block + text[e:], {"ref": "J1", "pad": "SH", "turned_deg": 90}


if __name__ == "__main__":
    sys.exit(mutlib.run("fp-slot-turned-usb", "usbbuck4", surgery))

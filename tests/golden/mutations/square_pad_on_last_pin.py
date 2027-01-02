"""Mutant: square-pad-on-last-pin (blinky2).

LIBRARY fault: the square pad of the header J2 is pad 4, and pad 1 is round. Number,
place, size, hole and net of each pad are unchanged, and KiCad's DRC passes it. Builders
take the square pad for pin 1. Must be caught by check_fp_geometry (kind
"fp_square_pad_not_pin1", ref J2, at J2's origin).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text, ref="J2", one="1", last="4"):
    s, e = mutlib.footprint_block(text, ref)
    block = text[s:e]
    for pad, old, new in ((one, "rect", "circle"), (last, "circle", "rect")):
        block = mutlib.replace_once(block, f'(pad "{pad}" thru_hole {old}',
                                    f'(pad "{pad}" thru_hole {new}', f"{ref} pad {pad}")
    return text[:s] + block + text[e:], {"ref": ref, "square_pad": [one, last]}


if __name__ == "__main__":
    sys.exit(mutlib.run("square-pad-on-last-pin", "blinky2", surgery))

"""Mutant: print-fuse-too-big (blinky2).

SILK fault: R1 becomes F1, a 500 mA fuse, and "FUSE 2A" is printed on the board.
Must be caught by check_silk (kind "print_fuse_size", ref F1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (125, 136.5)


def surgery(text):
    text = mutlib.edit_footprint(text, "R1", '(property "Value" "10k"', '(property "Value" "500mA"',
                                 "the fuse's size")
    text = mutlib.edit_footprint(text, "R1", '(property "Reference" "R1"', '(property "Reference" "F1"',
                                 "the fuse's name")
    label = mutlib.silk_text_sexpr("FUSE 2A", AT, "a9e7a000-0000-4000-8000-000000790002")
    return mutlib.append_items(text, label, "FUSE 2A"), {"ref": "F1", "at": list(AT)}


if __name__ == "__main__":
    sys.exit(mutlib.run("print-fuse-too-big", "blinky2", surgery))

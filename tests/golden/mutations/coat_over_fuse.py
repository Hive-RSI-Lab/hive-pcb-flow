"""Mutant: coat-over-fuse (blinky2).

SILK fault: R1 becomes F1, a resettable fuse, and "SPRAY BOTH SIDES WITH SILICONE COAT" is
printed on the board.
Must be caught by check_silk (kind "coat_over_part").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (125, 136.5)


def surgery(text):
    text = mutlib.edit_footprint(text, "R1", '(property "Value" "10k"', '(property "Value" "PTC 500mA"',
                                 "the fuse's kind")
    text = mutlib.edit_footprint(text, "R1", '(property "Reference" "R1"', '(property "Reference" "F1"',
                                 "the fuse's name")
    words = "SPRAY BOTH SIDES WITH SILICONE COAT"
    label = mutlib.silk_text_sexpr(words, AT, "a9e7a000-0000-4000-8000-000000800001")
    return mutlib.append_items(text, label, words), {"ref": "F1", "at": list(AT)}


if __name__ == "__main__":
    sys.exit(mutlib.run("coat-over-fuse", "blinky2", surgery))

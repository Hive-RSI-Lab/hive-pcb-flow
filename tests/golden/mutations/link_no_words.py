"""Mutant: link-no-words (blinky2).

SILK fault: R1 becomes JP1, a solder link that is closed as made, and nothing printed by it
says what it joins or that it is there to be cut.
Must be caught by check_silk (kind "link_words_missing").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    text = mutlib.edit_footprint(text, "R1", '(footprint "Resistor_SMD:R_0603_1608Metric"',
                                 '(footprint "Jumper:SolderJumper-2_P1.3mm_Bridged_RoundedPad1.0x1.5mm"', "the part")
    text = mutlib.edit_footprint(text, "R1", '(property "Reference" "R1"', '(property "Reference" "JP1"',
                                 "the link's name")
    return text, {"ref": "JP1", "at": [130.5, 106.5]}


if __name__ == "__main__":
    sys.exit(mutlib.run("link-no-words", "blinky2", surgery))

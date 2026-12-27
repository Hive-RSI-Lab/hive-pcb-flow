"""Mutant: pin1-dot-under-header (blinky2).

J2 (1x04 header) loses the bracket its footprint draws round pin 1 and gets a
dot inside its own outline instead, which the header covers once it is
soldered. Must be caught by check_silk (kind "pin1_cue_hidden", ref J2).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

BRACKET = ("51f3482f-6f19-4a95-a5ef-2df38c79c1aa",
           "9aa3d9e4-2100-4b2a-96c5-0df758e7b0d2")
DOT = ('(fp_circle\n\t\t\t(center 1.06 -1.06)\n\t\t\t(end 1.16 -1.06)\n'
       '\t\t\t(stroke (width 0.1) (type solid))\n\t\t\t(fill yes)\n'
       '\t\t\t(layer "F.SilkS")\n'
       '\t\t\t(uuid "aaaa0010-dead-beef-1599-000000000001")\n\t\t)')


def surgery(text):
    for uuid in BRACKET:
        i = text.index(f'(uuid "{uuid}")')
        start = text.rindex("(fp_line", 0, i)
        end = text.index("\n\t\t)", i) + len("\n\t\t)")
        text = text[:start] + (DOT if uuid == BRACKET[0] else "") + text[end:]
    return text, {"ref": "J2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("pin1-dot-under-header", "blinky2", surgery))

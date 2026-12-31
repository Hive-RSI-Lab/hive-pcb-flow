"""Mutant: diode-mark-missing (usbbuck4).

D1 (an 0805 LED) loses the silk bar at its cathode and keeps the two lines along its
sides. They run further at the cathode than at the anode, and that is no mark.
Must be caught by check_silk (kind "polarity_mark_missing", ref D1).
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

LINE = re.compile(r'\n\t\t\(fp_line\n\t\t\t\(start (\S+) \S+\)\n\t\t\t\(end (\S+) '
                  r'\S+\)(?:(?!\n\t\t\)).)*?"F\.SilkS".*?\n\t\t\)', re.S)


def surgery(text):
    start, end = mutlib.footprint_block(text, "D1")
    block, gone = text[start:end], 0
    for m in list(LINE.finditer(block)):
        if m[1] == m[2]:                 # a line across the part: its bar
            block, gone = block.replace(m[0], "", 1), gone + 1
    if gone != 1:
        raise mutlib.SurgeryError(f"D1: expected one bar, found {gone}")
    return text[:start] + block + text[end:], {"ref": "D1"}


if __name__ == "__main__":
    sys.exit(mutlib.run("diode-mark-missing", "usbbuck4", surgery))

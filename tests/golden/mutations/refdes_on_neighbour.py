"""Mutant: refdes-on-neighbour (rf4).

C14's reference is moved onto C2, 0.3 mm from C14's own pads: near enough to
pass for C14's, and printed where C2 goes. Must be caught by check_silk (kind
"silk_misattributed", form "over", ref C14, at the new place; the golden has
the same reference beside C1 instead).
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

OFFSET = "(at 2.7 0.9 0)"       # in C14's own frame, turned 90 degrees


def surgery(text):
    start, end = mutlib.footprint_block(text, "C14")
    block, n = re.subn(r'("Reference" "C14"\s*)\(at [^)]*\)',
                       lambda m: m.group(1) + OFFSET, text[start:end])
    if n != 1:
        raise mutlib.SurgeryError("C14's reference not found")
    return text[:start] + block + text[end:], {"ref": "C14"}


if __name__ == "__main__":
    sys.exit(mutlib.run("refdes-on-neighbour", "rf4", surgery))

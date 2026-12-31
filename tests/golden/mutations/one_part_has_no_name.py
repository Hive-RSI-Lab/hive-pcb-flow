"""Mutant: one-part-has-no-name (blinky2).

R1's reference is hidden on a board that prints all the others: whoever builds
it can't tell which part goes there. Must be caught by check_silk (kind
"refdes_missing", ref R1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    start, end = mutlib.footprint_block(text, "R1")
    block = text[start:end]
    i = block.index("(layer", block.index('(property "Reference"'))
    return (text[:start] + block[:i] + "(hide yes) " + block[i:] + text[end:],
            {"ref": "R1"})


if __name__ == "__main__":
    sys.exit(mutlib.run("one-part-has-no-name", "blinky2", surgery))

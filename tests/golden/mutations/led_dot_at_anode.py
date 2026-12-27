"""Mutant: led-dot-at-anode (blinky2).

D1's silk keeps its bar at the cathode (pad 1) and gains a dot beside its
anode (pad 2), so its two marks point at opposite ends. Must be caught by
check_silk (kind "silk_polarity_conflict", ref D1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

DOT = ('(fp_circle\n\t\t\t(center 1.95 0)\n\t\t\t(end 2.1 0)\n'
       '\t\t\t(stroke (width 0.1) (type solid))\n\t\t\t(fill yes)\n'
       '\t\t\t(layer "F.SilkS")\n'
       '\t\t\t(uuid "aaaa0010-dead-beef-1599-000000000002")\n\t\t)\n\t\t')


def surgery(text):
    start, end = mutlib.footprint_block(text, "D1")
    block = text[start:end].replace("(fp_line", DOT + "(fp_line", 1)
    return text[:start] + block + text[end:], {"ref": "D1"}


if __name__ == "__main__":
    sys.exit(mutlib.run("led-dot-at-anode", "blinky2", surgery))

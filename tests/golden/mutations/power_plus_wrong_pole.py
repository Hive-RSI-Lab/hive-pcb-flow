"""Mutant: power-plus-wrong-pole (blinky2).

A "+" is printed beside J1's ground pad and a "-" beside its +5V pad. Must be
caught by check_silk (kind "silk_polarity_wrong", ref J1; #1595).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

INK = (("-", (102.8, 106.3)), ("+", (105.34, 106.3)))


def surgery(text):
    ink = "".join(mutlib.silk_text_sexpr(w, at, f"aaaa0034-dead-beef-1595-{i:012d}")
                  for i, (w, at) in enumerate(INK))
    return mutlib.append_items(text, ink, "the two signs"), {"ref": "J1"}


if __name__ == "__main__":
    sys.exit(mutlib.run("power-plus-wrong-pole", "blinky2", surgery))

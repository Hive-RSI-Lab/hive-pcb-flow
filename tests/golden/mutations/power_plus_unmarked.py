"""Mutant: power-plus-unmarked (blinky2).

J1, the +5V input, has "1" and "2" printed beside its two pads and nothing
that says which one is +. Must be caught by check_silk (kind
"power_polarity_unmarked", ref J1; #1595).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

INK = (("1", (102.8, 106.3)), ("2", (105.34, 106.3)))


def surgery(text):
    ink = "".join(mutlib.silk_text_sexpr(w, at, f"aaaa0033-dead-beef-1595-{i:012d}")
                  for i, (w, at) in enumerate(INK))
    return mutlib.append_items(text, ink, "the pole numbers"), {"ref": "J1"}


if __name__ == "__main__":
    sys.exit(mutlib.run("power-plus-unmarked", "blinky2", surgery))

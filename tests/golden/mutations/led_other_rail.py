"""Mutant: led-other-rail (blinky2).

D1 is lit from -5V through R2, and "+5V", the board's other supply, is printed
nearer it than its own "-5V": a person at the bench reads the wrong supply off
the light. Must be caught by check_silk (kind "led_legend_other_rail", ref D1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

WORDS = (("+5V", (131.5, 131.4)), ("-5V", (131.5, 132.8)))


def surgery(text):
    if text.count('(net "/LED")') < 2:
        raise SystemExit("led-other-rail: blinky2 has no net /LED")
    text = text.replace('(net "/LED")', '(net "-5V")')
    ink = "".join(mutlib.silk_text_sexpr(w, at, f"aaaa0032-dead-beef-1599-{i:012d}")
                  for i, (w, at) in enumerate(WORDS))
    return mutlib.append_items(text, ink, "the two words"), {"ref": "D1"}


if __name__ == "__main__":
    sys.exit(mutlib.run("led-other-rail", "blinky2", surgery))

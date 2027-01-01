"""Mutant: via-through-minus (blinky2).

Prints "-5V" so that the GND via already at (117.5, 116.5) is drilled through
its minus: on the made board it reads 5V. Must be caught by check_silk (kind
"silk_cut_by_hole").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

UUID = "aaaa0010-dead-beef-0066-000000000001"
VIA = (117.5, 116.5)


def surgery(text):
    text = mutlib.append_items(
        text, mutlib.silk_text_sexpr("-5V", (118.4, 116.45), UUID),
        "label over a via")
    return text, {"at": list(VIA)}


if __name__ == "__main__":
    sys.exit(mutlib.run("via-through-minus", "blinky2", surgery))

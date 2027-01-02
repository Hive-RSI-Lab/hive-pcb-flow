"""Mutant: print-input-too-few-amps (blinky2).

SILK fault: "IN 5V 0.2A" is printed on a board that also prints "OUT 3.3V 1A".
The output alone takes more than three times what the input is said to take.
Must be caught by check_silk (kind "print_input_current").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (125, 136.5)
OUT_AT = (140, 136.5)


def surgery(text):
    ink = mutlib.silk_text_sexpr("IN 5V 0.2A", AT, "a9e7a000-0000-4000-8000-000000790003") \
        + mutlib.silk_text_sexpr("OUT 3.3V 1A", OUT_AT, "a9e7a000-0000-4000-8000-000000790004")
    return mutlib.append_items(text, ink, "the amps in and out"), {"at": list(AT)}


if __name__ == "__main__":
    sys.exit(mutlib.run("print-input-too-few-amps", "blinky2", surgery))

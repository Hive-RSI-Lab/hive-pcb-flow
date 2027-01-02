"""Mutant: input-without-a-word (blinky2).

FAB fault: the brief says that people wire J1 by hand and that only 5 V may go
there, and nothing printed at J1 says so. Must be caught by check_words (kind
"words_missing"). The verdict in the sidecar is what the reader said of this board.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

BRIEF = """# Blinky

J1 is the board's power input: 5 V, by two loose wires from a bench supply. The
people who use the board didn't make it, and their supply also gives 12 V and
24 V. They have to put 5 V on pin 1 and ground on pin 2.
"""
WHY = (
    "Users who didn't make the board must connect two loose wires with "
    "5 V on pin 1 and ground on pin 2, from a supply that also gives 12 "
    "V and 24 V, but no text gives the voltage or which pin is which.")
MISSING = {"ref": "J1", "why": WHY}


def surgery(text):
    return text, {"sidecars": mutlib.words_sidecars(
        "blinky2", text, {}, [MISSING], BRIEF)}


if __name__ == "__main__":
    sys.exit(mutlib.run("input-without-a-word", "blinky2", surgery))

"""Mutant: coil-reversed (blinky2).

An RP2354A and its power coil join the board, with the coil's dot printed at
the end on VREG_LX. Raspberry Pi puts it at the other end, where the current
leaves the coil. Must be caught by check_inductor_polarity (kind
"inductor_reversed", ref L1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _coil
import mutlib


def surgery(text):
    return _coil.add(text, _coil.SWITCH_END), {"ref": "L1"}


if __name__ == "__main__":
    sys.exit(mutlib.run("coil-reversed", "blinky2", surgery))

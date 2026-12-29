"""Mutant: coil-unmarked (blinky2).

An RP2354A and its power coil join the board, and nothing printed there says
which way round the coil goes, though it works one way only. Must be caught by
check_inductor_polarity (kind "inductor_unmarked", ref L1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _coil
import mutlib


def surgery(text):
    return _coil.add(text), {"ref": "L1"}


if __name__ == "__main__":
    sys.exit(mutlib.run("coil-unmarked", "blinky2", surgery))

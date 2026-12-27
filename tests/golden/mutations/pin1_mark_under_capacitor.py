"""Mutant: pin1-mark-under-capacitor (blinky2).

C6 is moved to sit across the pin 1 triangle U2 (SOT-223) has on its silk, the
only mark that shows U2's pin 1. No pad touches another. Must be caught by
check_silk (kind "pin1_cue_hidden", refs U2 and C6).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

FROM = "\n\t\t(at 106 111)\n"
ON_THE_MARK = (108.47, 102.0)


def surgery(text, at=ON_THE_MARK):
    text = mutlib.edit_footprint(text, "C6", FROM,
                                 f"\n\t\t(at {at[0]} {at[1]})\n", "C6's place")
    return text, {"ref": "U2", "over": "C6"}


if __name__ == "__main__":
    sys.exit(mutlib.run("pin1-mark-under-capacitor", "blinky2", surgery))

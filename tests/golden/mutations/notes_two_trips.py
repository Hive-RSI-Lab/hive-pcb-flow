"""Mutant: notes-two-trips (blinky2).

SIDECAR fault (copper is the golden's): the design notes give the hardware trip
point as 1290 C in one place and 1250 C in another.
Must be caught by check_brief (kind "notes_two_values").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

NOTES = """# Design notes

Trip point: **1290 C**, set by the divider.

## Test

Heat the probe and check that the output trips at 1250 C.
"""


def surgery(text):
    return text, {"sidecars": {"DESIGN-NOTES.md": NOTES}}


if __name__ == "__main__":
    sys.exit(mutlib.run("notes-two-trips", "blinky2", surgery))

"""Mutant: notes-open-wrong (blinky2).

SIDECAR fault (copper is the golden's): the design notes say 20 connections are
still open, and every net on the board is joined.
Must be caught by check_brief (kind "notes_count_off").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

NOTES = """# Design notes

20 connections are still open, so the board is not ready for the fab.
"""


def surgery(text):
    return text, {"sidecars": {"DESIGN-NOTES.md": NOTES}}


if __name__ == "__main__":
    sys.exit(mutlib.run("notes-open-wrong", "blinky2", surgery))

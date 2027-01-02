"""Mutant: note-other-thickness (blinky2).

FAB fault: a note for the maker asks for a 1.0 mm board, and the file says 1.6.
KiCad's DRC passes it. Must be caught by dfm_check (kind "note_stack_differs").
Quiet twin: the same note with 1.6 mm (tests/test_dfm_board_notes.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text, mm="1.0"):
    return mutlib.append_items(text, mutlib.note_sexpr(
        f"FR4, {mm} mm THICK, 2 LAYERS", (100, 145),
        "a9e7a000-0000-4000-8000-000000000740"), "the note"), {"mm": mm}


if __name__ == "__main__":
    sys.exit(mutlib.run("note-other-thickness", "blinky2", surgery))

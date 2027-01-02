"""Mutant: note-other-hole-distance (blinky2).

FAB fault: a note gives 32.0 mm between two M3 holes that are 30.0 mm apart, so
a case drilled from it doesn't fit. KiCad's DRC passes it. Must be caught by
dfm_check (kind "note_holes_differ" on H1 and H2). Quiet twin: the same note
with 30.0 mm (tests/test_dfm_board_notes.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

HOLES = ((112.0, 135.0), (142.0, 135.0))


def surgery(text, mm="32.0"):
    holes = "".join(mutlib.m3_hole_sexpr(
        f"H{i}", at, f"a9e7a000-0000-4000-8000-00000000{74 + i}0")
        for i, at in enumerate(HOLES, 1))
    return mutlib.append_items(text, holes + mutlib.note_sexpr(
        f"2 x M3 HOLES, {mm} mm BETWEEN CENTRES", (100, 145),
        "a9e7a000-0000-4000-8000-000000000741"), "the note"), {"mm": mm}


if __name__ == "__main__":
    sys.exit(mutlib.run("note-other-hole-distance", "blinky2", surgery))

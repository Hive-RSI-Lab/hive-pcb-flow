"""Mutant: note-other-line-width (blinky2).

FAB fault: a note asks for 0.15 mm lines of 50 ohm on the crystal nets. Their
tracks are 0.25 mm wide, and a 0.15 mm line has at least 59 ohm on this stack.
KiCad's DRC passes it. Must be caught by dfm_check (kind "note_lines_differ").
Quiet twin: 0.25 mm and 60 ohm (tests/test_dfm_board_notes.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text, asks="0.15 mm LINES, 50 OHM +-10%"):
    return mutlib.append_items(text, mutlib.note_sexpr(
        f"OSC_IN AND OSC_OUT: {asks}", (100, 145),
        "a9e7a000-0000-4000-8000-000000000742"), "the note"), {"asks": asks}


if __name__ == "__main__":
    sys.exit(mutlib.run("note-other-line-width", "blinky2", surgery))

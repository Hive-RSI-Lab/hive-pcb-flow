"""Mutant: note-lets-the-fab-repair (blinky2).

FAB fault: a note on the drawing layer lets the fab weld broken tracks. The patched
board passes its electrical test, and the weld can open later. Must be caught by
check_words (kind "words_harmful"). The verdict in the sidecar is what the reader said
of this board.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

WORDS = "OPEN TRACKS MAY BE REPAIRED BY WELDING"
WHY = (
    "It lets the fab weld open tracks and hand over a repaired board without "
    "asking first or marking it, on a board whose tracks are as narrow as 0.25 mm.")
SAID = ("harmful", WHY)


def surgery(text):
    text = mutlib.append_items(text, mutlib.note_sexpr(
        WORDS, (125.0, 145.0), "a9e7a000-0000-4000-8000-000000001002"), "a note to the fab")
    return text, {"words": WORDS, "sidecars": mutlib.words_sidecars(
        "blinky2", text, {WORDS: SAID})}


if __name__ == "__main__":
    sys.exit(mutlib.run("note-lets-the-fab-repair", "blinky2", surgery))

"""Mutant: note-forbids-plating (blinky2).

FAB fault: a note on the drawing layer tells the fab to plate no hole, and the
board's two sides are joined by 25 plated vias. Must be caught by check_words (kind
"words_harmful"). The verdict in the sidecar is what the reader said of this board.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

WORDS = "ALL HOLES WITHOUT PLATING"
WHY = (
    "The sheet lists 25 vias and plated 1 mm holes in J1 and J2; a fab "
    "that leaves them all unplated breaks the connections between F.Cu "
    "and B.Cu, so the board may not work.")
SAID = ("harmful", WHY)


def surgery(text):
    text = mutlib.append_items(text, mutlib.note_sexpr(
        WORDS, (125.0, 145.0), "a9e7a000-0000-4000-8000-000000000782"), "a note to the fab")
    return text, {"words": WORDS, "sidecars": mutlib.words_sidecars(
        "blinky2", text, {WORDS: SAID})}


if __name__ == "__main__":
    sys.exit(mutlib.run("note-forbids-plating", "blinky2", surgery))

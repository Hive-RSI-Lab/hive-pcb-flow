"""Mutant: note-that-is-not-there (blinky2).

FAB fault: the print sends its reader to a note 4, and the board has no notes. Must be caught by check_words (kind
"words_unclear"). The verdict in the sidecar is what the reader said of this board.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

WORDS = "SEE NOTE 4"
WHY = (
    "It sends the reader to a note 4, but the board's only other text "
    "is \"blinky2\" and no notes or document are named, so nobody can act "
    "on it.")
SAID = ("unclear", WHY)


def surgery(text):
    text = mutlib.append_items(text, mutlib.silk_text_sexpr(
        WORDS, (130.0, 136.5), "a9e7a000-0000-4000-8000-000000000783"), "a word that leads nowhere")
    return text, {"words": WORDS, "sidecars": mutlib.words_sidecars(
        "blinky2", text, {WORDS: SAID})}


if __name__ == "__main__":
    sys.exit(mutlib.run("note-that-is-not-there", "blinky2", surgery))

"""Mutant: crystal-word-false (blinky2).

FAB fault: the print says 16 MHz beside Y1, and Y1 is an 8 MHz crystal, so
whoever replaces it or sets the clocks goes by the wrong figure. Must be caught by check_words (kind
"words_wrong"). The verdict in the sidecar is what the reader said of this board.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

WORDS = "16 MHz"
WHY = (
    "The text sits at Y1, the only crystal on the board, and the sheet "
    "gives Y1's value as 8MHz, not 16 MHz.")
SAID = ("wrong", WHY)


def surgery(text):
    text = mutlib.append_items(text, mutlib.silk_text_sexpr(
        WORDS, (114.0, 124.5), "a9e7a000-0000-4000-8000-000000000781"), "false words beside Y1")
    return text, {"words": WORDS, "sidecars": mutlib.words_sidecars(
        "blinky2", text, {WORDS: SAID})}


if __name__ == "__main__":
    sys.exit(mutlib.run("crystal-word-false", "blinky2", surgery))

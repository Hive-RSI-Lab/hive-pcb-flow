"""Mutant: board-has-no-name (rf4).

The board's name is taken off the silk, so neither its name nor its revision
is printed anywhere. Must be caught by check_silk (kind
"board_marking_missing"). The golden prints a name and no revision, which is
the same kind; tests/test_silk_words.py tells the two apart.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    text = mutlib.remove_block(text, '(uuid "a25f68b0-06ac-42c9-9a8c-8215018e8712")',
                               "(gr_text", "the board's name")
    return text, {}


if __name__ == "__main__":
    sys.exit(mutlib.run("board-has-no-name", "rf4", surgery))

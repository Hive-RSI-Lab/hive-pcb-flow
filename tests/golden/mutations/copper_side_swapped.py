"""Mutant: copper-side-swapped (blinky2).

COPPER fault: the front copper says BOT, so whoever goes by it takes the layers the wrong
way round.
Must be caught by check_silk (kind "side_word_wrong").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (125, 136.5)


def surgery(text):
    label = mutlib.silk_text_sexpr("BOT", AT, "a9e7a000-0000-4000-8000-000000800002", size=1.5)
    label = mutlib.replace_once(label, '"F.SilkS"', '"F.Cu"', "the word's layer")
    return mutlib.append_items(text, label, "BOT"), {"at": list(AT)}


if __name__ == "__main__":
    sys.exit(mutlib.run("copper-side-swapped", "blinky2", surgery))

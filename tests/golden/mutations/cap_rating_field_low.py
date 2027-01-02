"""Mutant: cap-rating-field-low (blinky2).

SIDECAR (an empty parts list) + one board property. C6 (10 uF on the 5 V input rail) gets a `Rating` field that
says 4 V. Nothing else on the board rates it, and whoever buys by the field gets
a part its rail breaks.
Must be caught by check_ratings (kind "rating_over_voltage").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

PROP = ('(property "Rating" "4V"\n'
        '\t\t\t(at 0 0 0)\n'
        '\t\t\t(layer "F.Fab")\n'
        '\t\t\t(hide yes)\n'
        '\t\t\t(uuid "a9e7a000-0000-4000-8000-000000810001")\n'
        '\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1 1)\n'
        '\t\t\t\t\t(thickness 0.15)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t\t')


def surgery(text):
    text = mutlib.edit_footprint(
        text, "C6", '(property "Reference" "C6"',
        PROP + '(property "Reference" "C6"', "cap-rating-field-low")
    return text, {"sidecars": {"parts/parts.json": mutlib.dump_json({"parts": []})},
                  "ref": "C6", "net": "+5V", "rated_v": 4}


if __name__ == "__main__":
    sys.exit(mutlib.run("cap-rating-field-low", "blinky2", surgery))

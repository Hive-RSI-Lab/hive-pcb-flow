"""Mutant: copper-names-swapped (blinky2).

FAB fault: the board's own name for the front copper is "Bottom" and for the back copper
"Top". KiCad names the Gerbers after them, and its DRC passes it. Must be caught by
dfm_check (kind "layer_name_wrong_side"). Quiet twin: the two names the right way round
(tests/test_dfm_file_settings.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text, front="Bottom", back="Top"):
    for layer, own in (('0 "F.Cu"', front), ('2 "B.Cu"', back)):
        text = mutlib.replace_once(text, f"({layer} signal)", f'({layer} signal "{own}")',
                                   layer)
    return text, {"F.Cu": front, "B.Cu": back}


if __name__ == "__main__":
    sys.exit(mutlib.run("copper-names-swapped", "blinky2", surgery))

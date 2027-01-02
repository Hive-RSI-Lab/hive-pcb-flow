"""Mutant: plated-edges-without-copper (blinky2).

FAB fault: blinky2 gains a stack that orders plated board edges, and no copper reaches
its outline. KiCad's DRC passes it. Must be caught by dfm_check (kind
"stack_option_without_use"). Quiet twin: a track that runs to the outline
(tests/test_dfm_file_settings.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
import white_print_on_white


def surgery(text, option="edge_plating yes"):
    text, _ = white_print_on_white.surgery(text, mask="Green")
    old = "(dielectric_constraints no)"
    return mutlib.replace_once(text, old, f"{old}\n\t\t\t({option})",
                               "stack option"), {"option": option}


if __name__ == "__main__":
    sys.exit(mutlib.run("plated-edges-without-copper", "blinky2", surgery))

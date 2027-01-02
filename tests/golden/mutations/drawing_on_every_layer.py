"""Mutant: drawing-on-every-layer (blinky2).

FAB fault: the plot settings saved in blinky2 add F.Fab to every layer's
file, so the parts' outlines land in the copper files. KiCad's DRC passes it.
Must be caught by dfm_check (kind "plot_layer_on_all"). Quiet twin: Edge.Cuts
added the same way (tests/test_dfm_plot_settings.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from plot_without_back_mask import ON_ALL


def surgery(text, number=35):
    digits = f"{1 << number:032x}"
    return mutlib.replace_once(
        text, ON_ALL, "(plot_on_all_layers_selection 0x" + "_".join(
            digits[k:k + 8] for k in range(0, 32, 8)) + ")", "plot on all"), {
        "number": number}


if __name__ == "__main__":
    sys.exit(mutlib.run("drawing-on-every-layer", "blinky2", surgery))

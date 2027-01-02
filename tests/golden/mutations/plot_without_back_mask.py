"""Mutant: plot-without-back-mask (blinky2).

FAB fault: the plot settings saved in blinky2 don't tick B.Mask, so the
Gerbers plotted with them come without the back solder mask. KiCad's DRC passes
it. Must be caught by dfm_check (kind "plot_layer_left_out"). Quiet twin: the
paste layers left out (tests/test_dfm_plot_settings.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

TICKED = "(layerselection 0x00000000_00000000_55555555_5755f5ff)"
ON_ALL = "(plot_on_all_layers_selection 0x00000000_00000000_00000000_00000000)"


def untick(text, *numbers):
    """The board with these layers out of the plot selection."""
    bits = 0x55555555_5755f5ff
    for n in numbers:
        bits &= ~(1 << n)
    digits = f"{bits:032x}"
    return mutlib.replace_once(text, TICKED, "(layerselection 0x" + "_".join(
        digits[k:k + 8] for k in range(0, 32, 8)) + ")", "plot selection")


def surgery(text, numbers=(3,)):
    return untick(text, *numbers), {"numbers": list(numbers)}


if __name__ == "__main__":
    sys.exit(mutlib.run("plot-without-back-mask", "blinky2", surgery))

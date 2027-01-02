"""Mutant: gerbers-from-another-origin (blinky2).

FAB fault: the plot settings saved in blinky2 count the Gerbers from the
drill/place origin, which stands on the board's corner. The drill file counts
from the page's. KiCad's DRC passes it. Must be caught by dfm_check (kind
"plot_origin_moved"). Quiet twin: that origin left on the page's corner
(tests/test_dfm_plot_settings.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text, at=(100, 150), use="yes"):
    text = mutlib.replace_once(text, "(useauxorigin no)",
                               f"(useauxorigin {use})", "plot origin")
    if at:
        text = mutlib.replace_once(
            text, "\t\t(pcbplotparams",
            f"\t\t(aux_axis_origin {at[0]} {at[1]})\n\t\t(pcbplotparams", "origin")
    return text, {"at": at}


if __name__ == "__main__":
    sys.exit(mutlib.run("gerbers-from-another-origin", "blinky2", surgery))

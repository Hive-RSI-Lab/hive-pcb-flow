"""Mutant: gerbers-with-drawing-sheet (blinky2).

FAB fault: the plot settings saved in blinky2 draw KiCad's drawing sheet into every
file, so its frame and title block land in the copper. KiCad's DRC passes it. Must be
caught by dfm_check (kind "plot_setting_spoils_files"). Quiet twin: settings that only
change how the same picture is written (tests/test_dfm_file_settings.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text, key="plotframeref", old="no", new="yes"):
    text = mutlib.replace_once(text, f"({key} {old})", f"({key} {new})", key)
    return text, {"setting": key, "value": new}


if __name__ == "__main__":
    sys.exit(mutlib.run("gerbers-with-drawing-sheet", "blinky2", surgery))

"""Mutant: brief-part-short (blinky2).

SIDECAR fault (copper is the golden's): requirements.md asks for two AMS1117-3.3
regulators and the board has one. The netlist and the board agree with each
other, so no other check sees it.
Must be caught by check_brief (kind "brief_part_count").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

BRIEF = """# Requirements

## 2. Power

- Rails: two AMS1117-3.3 regulators, one for the MCU and one for the sensor.
"""


def surgery(text):
    return text, {"ref": "U2", "sidecars": {"requirements.md": BRIEF}}


if __name__ == "__main__":
    sys.exit(mutlib.run("brief-part-short", "blinky2", surgery))

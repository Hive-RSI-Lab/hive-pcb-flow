"""Mutant: brief-corners-square (blinky2).

MECHANICAL fault (board unchanged): requirements.md asks for 3 mm round corners
and the outline has four square ones.
Must be caught by check_brief (kind "brief_fact_off").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

BRIEF = """# Requirements

## 5. Size & mounting

- Outline 50 x 40 mm HARD, 2 layers, 1.6 mm FR-4, 3 mm corner radius.
"""


def surgery(text):
    return text, {"sidecars": {"requirements.md": BRIEF}}



if __name__ == "__main__":
    sys.exit(mutlib.run("brief-corners-square", "blinky2", surgery))

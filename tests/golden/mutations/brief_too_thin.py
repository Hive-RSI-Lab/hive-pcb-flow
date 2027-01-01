"""Mutant: brief-too-thin (blinky2).

MECHANICAL fault (copper unchanged): the board file says 0.8 mm thick and
requirements.md asks for 1.6 mm.
Must be caught by check_brief (kind "brief_fact_off").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

BRIEF = """# Requirements

## 5. Size & mounting

- Outline 50 x 40 mm HARD, 2 layers, 1.6 mm FR-4.
"""


def surgery(text):
    was = "(thickness 1.6)"
    assert text.count(was) == 1
    return (text.replace(was, "(thickness 0.8)"),
            {"sidecars": {"requirements.md": BRIEF}})



if __name__ == "__main__":
    sys.exit(mutlib.run("brief-too-thin", "blinky2", surgery))

"""Mutant: brief-wrong-finish (blinky2).

MECHANICAL fault (copper unchanged): the board file's stackup orders a tin
finish and requirements.md asks for ENIG.
Must be caught by check_brief (kind "brief_fact_off").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

BRIEF = """# Requirements

## 5. Size & mounting

- Outline 50 x 40 mm HARD, 2 layers, 1.6 mm FR-4, 1 oz copper, ENIG.
"""
STACKUP = """(setup
\t\t(stackup
\t\t\t(layer "F.Cu" (type "copper") (thickness 0.035))
\t\t\t(layer "dielectric 1" (type "core") (thickness 1.51) (material "FR4"))
\t\t\t(layer "B.Cu" (type "copper") (thickness 0.035))
\t\t\t(copper_finish "HAL lead-free")
\t\t)"""


def surgery(text):
    assert text.count("(setup") == 1 and "(stackup" not in text
    return (text.replace("(setup", STACKUP),
            {"sidecars": {"requirements.md": BRIEF}})


if __name__ == "__main__":
    sys.exit(mutlib.run("brief-wrong-finish", "blinky2", surgery))

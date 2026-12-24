"""Mutant: brief-outline-off (blinky2).

SIDECAR fault (copper is the golden's): requirements.md section 5 says 54 x 44 mm
HARD and the board is 50 x 40 mm.
Must be caught by check_brief (kind "brief_fact_off").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

BRIEF = """# Requirements

## 5. Size & mounting

- Outline 54 x 44 mm HARD, 2 layers.
"""


def surgery(text):
    return text, {"sidecars": {"requirements.md": BRIEF}}


if __name__ == "__main__":
    sys.exit(mutlib.run("brief-outline-off", "blinky2", surgery))

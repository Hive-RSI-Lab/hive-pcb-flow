"""Mutant: brief-hole-off-corner (blinky2).

MECHANICAL fault: requirements.md asks for four M3 corner holes. The board has
four, and the bottom right one sits 21 x 19 mm in from its corner. KiCad's DRC
doesn't read the brief.
Must be caught by check_brief (kind "brief_hole_missing").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

BRIEF = """# Requirements

## 5. Size & mounting

- Outline 50 x 40 mm HARD, 2 layers.
- 4 x M3 corner holes, 3.5 mm from each edge.
"""
HOLES = [(103.5, 103.5), (146.5, 103.5), (103.5, 136.5), (129, 121)]


def surgery(text):
    for i, at in enumerate(HOLES, 1):
        text = mutlib.append_items(text, mutlib.m3_hole_sexpr(
            f"H{i}", at, f"a9e7a000-0000-4000-8000-0000001706{i}"), f"H{i}")
    return text, {"ref": "H4", "at": list(HOLES[-1]),
                  "sidecars": {"requirements.md": BRIEF}}


if __name__ == "__main__":
    sys.exit(mutlib.run("brief-hole-off-corner", "blinky2", surgery))

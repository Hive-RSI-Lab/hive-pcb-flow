"""Mutant: brief-hole-off-place (blinky2).

MECHANICAL fault: requirements.md puts the four holes 3.5 mm from each edge, and
the top right one is 0.5 mm nearer to the side. KiCad's DRC doesn't read the
brief, and a hole that near its corner is no missing hole.
Must be caught by check_brief (kind "brief_hole_off").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

BRIEF = """# Requirements

## 5. Size & mounting

- Four M3 mounting holes (H1 to H4) 3.5 mm in from each edge: 43 x 33 mm apart.
"""
HOLES = [(103.5, 103.5), (147, 103.5), (103.5, 136.5), (146.5, 136.5)]


def surgery(text):
    for i, at in enumerate(HOLES, 1):
        text = mutlib.append_items(text, mutlib.m3_hole_sexpr(
            f"H{i}", at, f"a9e7a000-0000-4000-8000-0000005400{i}"), f"H{i}")
    return text, {"ref": "H2", "at": list(HOLES[1]),
                  "sidecars": {"requirements.md": BRIEF}}


if __name__ == "__main__":
    sys.exit(mutlib.run("brief-hole-off-place", "blinky2", surgery))

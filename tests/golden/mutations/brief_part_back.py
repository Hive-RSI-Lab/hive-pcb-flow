"""Mutant: brief-part-back (blinky2).

PLACEMENT fault: requirements.md wants every part on the front, and the LED D1
is on the back.
Must be caught by check_brief (kind "brief_part_side").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

BRIEF = """# Requirements

## 7. Assembly

- Every part on the front.
"""


def surgery(text):
    s, e = mutlib.footprint_block(text, "D1")
    block = text[s:e]
    if '"F.Cu"' not in block or '"B.' in block:
        raise mutlib.SurgeryError("D1: not a part of the front alone")
    return text[:s] + block.replace('"F.', '"B.') + text[e:], {
        "ref": "D1", "sidecars": {"requirements.md": BRIEF}}


if __name__ == "__main__":
    sys.exit(mutlib.run("brief-part-back", "blinky2", surgery))

"""Mutant: brief-ac-label (blinky2).

SILK fault: the print by the input says AC/DC and requirements.md gives the input
as DC.
Must be caught by check_brief (kind "brief_ac_label").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

BRIEF = """# Requirements

## 3. Inputs

- Input: 5 V DC from a bench supply.

## 4. Outputs

- Output: 3.3 V at 0.5 A.
"""
AT = (125, 136.5)


def surgery(text):
    label = mutlib.silk_text_sexpr("IN 5V AC/DC", AT, "a9e7a000-0000-4000-8000-000000790005")
    return (mutlib.append_items(text, label, "IN 5V AC/DC"),
            {"at": list(AT), "sidecars": {"requirements.md": BRIEF}})


if __name__ == "__main__":
    sys.exit(mutlib.run("brief-ac-label", "blinky2", surgery))

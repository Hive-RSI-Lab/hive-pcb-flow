"""Mutant: brief-volts-label (blinky2).

SILK fault: the print by the input promises up to 30 V and requirements.md gives
the input as 15 to 20 V.
Must be caught by check_brief (kind "brief_volts_label").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

BRIEF = """# Requirements

## 3. Inputs

- Input: 15-20 V DC.

## 5. Size & mounting

- Outline 50 x 40 mm HARD, 2 layers, 1.6 mm FR-4.
"""
AT = (125, 136.5)


def surgery(text):
    label = mutlib.silk_text_sexpr("15-30V IN", AT, "a9e7a000-0000-4000-8000-000000640001")
    return (mutlib.append_items(text, label, "15-30V IN"),
            {"at": list(AT), "sidecars": {"requirements.md": BRIEF}})



if __name__ == "__main__":
    sys.exit(mutlib.run("brief-volts-label", "blinky2", surgery))

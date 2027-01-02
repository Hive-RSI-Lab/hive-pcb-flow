"""Mutant: brief-current-label (blinky2).

SILK fault: the print promises 2 A at 3.3 V and requirements.md asks for 0.5 A.
Must be caught by check_brief (kind "brief_current_label").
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
    label = mutlib.silk_text_sexpr("3.3V 2A OUT", AT, "a9e7a000-0000-4000-8000-000000790006")
    return (mutlib.append_items(text, label, "3.3V 2A OUT"),
            {"at": list(AT), "sidecars": {"requirements.md": BRIEF}})


if __name__ == "__main__":
    sys.exit(mutlib.run("brief-current-label", "blinky2", surgery))

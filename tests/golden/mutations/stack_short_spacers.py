"""Mutant: stack-short-spacers (blinky2).

CONSTRAINTS fault (issue #2105): constraints.json declares J1 and its mate standing 11 mm, held apart by 10 mm
spacers, so the screws pull the boards together.
The copper doesn't change. Must be caught by check_body_clash
(kind "stack_height_mismatch", ref J1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["mechanical"] = {"board_stack": [
        {"ref": "J1", "mate": "a 1x02 socket", "mated_height_mm": 11.0,
         "spacer_mm": 10.0, "source": "datasheet p.2"}]}
    return text, {"refs": ["J1"],
                  "sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("stack-short-spacers", "blinky2", surgery))

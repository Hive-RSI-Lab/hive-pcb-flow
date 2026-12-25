"""Mutant: stack-height-unsourced (blinky2).

CONSTRAINTS fault (issue #2105): constraints.json gives a mated height with no source for it.
The copper doesn't change. Must be caught by check_body_clash
(kind "stack_height_unsourced", ref J1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["mechanical"] = {"board_stack": [
        {"ref": "J1", "mate": "a 1x02 socket", "mated_height_mm": 11.0,
         "spacer_mm": 11.0}]}
    return text, {"refs": ["J1"],
                  "sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("stack-height-unsourced", "blinky2", surgery))

"""Mutant: stack-model-body (blinky2).

CONSTRAINTS fault (issue #2105): constraints.json states 8.5 mm of plastic for J1 and its 3D model, a 2.54 mm
pin header, has about 2.5 mm.
The copper doesn't change. Must be caught by check_body_clash
(kind "stack_height_model", ref J1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["mechanical"] = {"board_stack": [
        {"ref": "J1", "mate": "a 1x02 socket", "mated_height_mm": 11.0,
         "spacer_mm": 11.0, "body_mm": 8.5, "source": "datasheet p.2"}]}
    return text, {"refs": ["J1"],
                  "sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("stack-model-body", "blinky2", surgery))

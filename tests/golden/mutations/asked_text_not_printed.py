"""Mutant: asked-text-not-printed (blinky2).

SIDECAR fault (copper and silk unchanged): constraints.json `silk.required`
asks for "5V ONLY" beside J1, and the board doesn't print it. Must be caught
by check_silk (kind "silk_required_missing", ref J1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["silk"] = {"required": [{"text": "5V ONLY", "ref": "J1",
                                  "why": "12 V destroys U2"}]}
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "ref": "J1"}


if __name__ == "__main__":
    sys.exit(mutlib.run("asked-text-not-printed", "blinky2", surgery))

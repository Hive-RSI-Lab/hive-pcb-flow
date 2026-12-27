"""Mutant: hv-terminal-unmarked (blinky2).

SIDECAR fault (copper and silk unchanged): constraints.json puts +5V at 90 V
and names J1, the header that carries it, in `silk.hazard_refs`. No warning is
printed near J1. Must be caught by check_silk (kind "hazard_marking_missing",
ref J1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["voltages"] = [*cons.get("voltages", []),
                        {"net": "+5V", "voltage": 90}]
    cons["silk"] = {"hazard_refs": ["J1"]}
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "ref": "J1", "net": "+5V"}


if __name__ == "__main__":
    sys.exit(mutlib.run("hv-terminal-unmarked", "blinky2", surgery))

"""Mutant: thermal-hot-unmarked (blinky2).

SIDECAR fault (copper is the golden's, copied unchanged): U2 is allowed 120 C
of rise and runs far past the 60 C that burns, with no HOT legend near it.
Must be caught by check_thermal (kind "thermal_hot_unmarked").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["thermal"] = [{
        "ref": "U2", "power_w": 0.68, "net": "+3V3", "dt_c": 120}]
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "ref": "U2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("thermal-hot-unmarked", "blinky2", surgery))

"""Mutant: thermal-vias-switched-off (blinky2).

SIDECAR fault (copper is the golden's, copied unchanged): U2 at 0.68 W with
20 C allowed is under what copper alone can reach, but min_vias 0 switches
the via check off and no waiver says why.
Must be caught by check_thermal (kind "thermal_vias_suppressed").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["thermal"] = [{
        "ref": "U2", "power_w": 0.68, "net": "+3V3", "dt_c": 20,
        "min_vias": 0}]
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "ref": "U2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("thermal-vias-switched-off", "blinky2", surgery))

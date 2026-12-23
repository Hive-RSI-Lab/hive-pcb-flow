"""Mutant: thermal-vias-to-nothing (blinky2).

SIDECAR fault (copper is the golden's, copied unchanged): U2 asks for 4
thermal vias to +3V3, which is poured or planned on no other layer.
Must be caught by check_thermal (kind "thermal_vias_no_copper").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["thermal"] = [{
        "ref": "U2", "power_w": 0.2, "net": "+3V3", "dt_c": 40,
        "min_vias": 4}]
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "ref": "U2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("thermal-vias-to-nothing", "blinky2", surgery))

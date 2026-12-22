"""Mutant: thermal-vias-beside-pad (blinky2).

SIDECAR fault (copper is the golden's, copied unchanged): the datasheet asks
for 4 thermal vias inside U2's tab, and the board has none in it.
Must be caught by check_thermal (kind "thermal_vias_in_pad").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["thermal"] = [{
        "ref": "U2", "power_w": 0.2, "net": "+3V3", "dt_c": 40,
        "min_vias_in_pad": 4}]
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "ref": "U2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("thermal-vias-beside-pad", "blinky2", surgery))

"""Mutant: heatsink-land-masked (blinky2).

SIDECAR fault (copper is the golden's, copied unchanged): the constraints say
U2's heatsink is glued to a 6 x 8 mm land on the bottom, under the part, but
the board leaves that land under solder mask (nothing opens B.Mask there), so
the heatsink would sit on mask.
Must be caught by check_thermal (kind "thermal_heatsink_land").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["thermal"] = [{
        "ref": "U2", "power_w": 0.68, "net": "+3V3", "dt_c": 40,
        "heatsink": {
            "part": "14 x 14 mm fin", "theta_sa_c_w": 20, "source": "datasheet", "theta_jc_c_w": 15,
            "interface_c_w": 1, "hold": "adhesive", "side": "bottom",
            "rect": [108.6, 102, 114.6, 110]}}]
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "ref": "U2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("heatsink-land-masked", "blinky2", surgery))

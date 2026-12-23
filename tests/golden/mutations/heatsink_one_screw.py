"""Mutant: heatsink-one-screw (blinky2).

BOARD and SIDECAR fault: U2's heatsink is held by one M3 screw (H9, added
beside the part), so it can turn and tilt off the part.
Must be caught by check_thermal (kind "thermal_heatsink_mount").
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
            "interface_c_w": 1, "hold": "screw", "mount_refs": "H9",
            "side": "top", "rect": [104, 96, 118, 111]}}]
    text = mutlib.append_items(
        text, mutlib.m3_hole_sexpr("H9", (111.6, 98.5), "9601"), "H9")
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "ref": "U2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("heatsink-one-screw", "blinky2", surgery))

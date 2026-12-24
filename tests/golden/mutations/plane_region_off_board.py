"""Mutant: plane-region-off-board (usbbuck4).

SIDECAR fault (#1623). The constraints plan the VBUS pour on In2.Cu with a
rectangle written against an outline at (0, 0); the board's outline starts at
(100, 100), so the whole rectangle lies off the board. The pour on the board is
untouched: only comparing the plan with the outline can see it.
Must be caught by check_current (kind "plane_region_off_board", net VBUS).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

REGION = [0.6, 0.6, 6.8, 44.4]


def surgery(text):
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    if cons.get("planes"):
        raise mutlib.SurgeryError("golden constraints already plan a plane")
    cons["planes"] = [{"net": "VBUS", "layer": "In2.Cu", "region": REGION}]
    return text, {"net": "VBUS", "layer": "In2.Cu", "region": REGION,
                  "sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("plane-region-off-board", "usbbuck4", surgery))

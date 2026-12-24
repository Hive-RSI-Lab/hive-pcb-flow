"""Mutant: plane-pour-short (usbbuck4).

SIDECAR + copper fault (#1623). The constraints plan VBUS on In2.Cu along the
whole connector edge, y 100.6 to 144.4; the zone on the board stops at y 125,
as when the board grew and the pour was not run again.
Must be caught by check_current (kind "plane_pour_short", net VBUS).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

OLD = "(xy 100.6 100.6) (xy 106.8 100.6) (xy 106.8 144.4) (xy 100.6 144.4)"
NEW = "(xy 100.6 100.6) (xy 106.8 100.6) (xy 106.8 125) (xy 100.6 125)"
FULL = [100.6, 100.6, 159.4, 144.4]
REGION = [100.6, 100.6, 106.8, 144.4]


def surgery(text):
    text = mutlib.replace_once(text, OLD, NEW, "plane-pour-short")
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    if cons.get("planes"):
        raise mutlib.SurgeryError("golden constraints already plan a plane")
    cons["planes"] = [
        {"net": "+3V3", "layer": "In2.Cu", "region": FULL},
        {"net": "VBUS", "layer": "In2.Cu", "region": REGION}]
    return text, {"net": "VBUS", "layer": "In2.Cu", "region": REGION,
                  "sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("plane-pour-short", "usbbuck4", surgery))

"""Mutant: plane-not-poured (usbbuck4).

SIDECAR + copper fault (#1623). The constraints plan VBUS on In2.Cu along the
connector edge, and that zone is gone from the board. The larger +3V3 plane on
the same layer fills the space, so the layer looks poured.
Must be caught by check_current (kind "plane_not_poured", net VBUS).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

HEAD = '\t(zone\n\t\t(net "VBUS")\n\t\t(layer "In2.Cu")\n'
END = "\n\t)\n"
FULL = [100.6, 100.6, 159.4, 144.4]
REGION = [100.6, 100.6, 106.8, 144.4]


def surgery(text):
    if text.count(HEAD) != 1:
        raise mutlib.SurgeryError("expected one VBUS zone on In2.Cu")
    a = text.index(HEAD)
    text = text[:a] + text[text.index(END, a) + len(END):]
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    if cons.get("planes"):
        raise mutlib.SurgeryError("golden constraints already plan a plane")
    cons["planes"] = [
        {"net": "+3V3", "layer": "In2.Cu", "region": FULL},
        {"net": "VBUS", "layer": "In2.Cu", "region": REGION}]
    return text, {"net": "VBUS", "layer": "In2.Cu", "region": REGION,
                  "sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("plane-not-poured", "usbbuck4", surgery))

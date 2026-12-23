"""Mutant: power-path-source-unknown (usbbuck4).

BOARD fault: the micro-USB input J1 is renamed X1, a reference that says
nothing about what the part is, and VBUS is given a 1.8 A budget its 0.5 mm
track cannot carry. With J1 the 1.8 A is judged from it; without, U2 is the
only power part left on VBUS, so there is no path to judge and the check used
to pass. Must be caught by check_power_path (kind "source_unknown", net VBUS).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    text = mutlib.edit_footprint(text, "J1", '"Reference" "J1"',
                                 '"Reference" "X1"', "rename J1")
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    (rail,) = [p for p in cons["power"] if p["net"] == "VBUS"]
    rail.update(current_a=1.8)
    return text, {"net": "VBUS", "renamed": {"J1": "X1"},
                  "sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("power-path-source-unknown", "usbbuck4", surgery))

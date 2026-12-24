"""Mutant: reset-threshold-over-rail (blinky2).

SIDECAR + board edit (#1628). U1 is extracted as an MCU whose brown-out reset
can release as high as 3.25 V. Its VDD pins sit on +3V3, which U2, an
AMS1117-3.3, can hold as low as 3.201 V: a board with a low regulator and a
high threshold sits in reset. Each part is inside its own datasheet, and most
boards start on the bench.
Must be caught by check_rail_budget (kind "reset_threshold_in_range", on U1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

LCSC = "C991628"


def record(rising="3.05 / 3.15 / 3.25"):
    return {
        "mpn": "SEEDED-MCU", "lcsc": LCSC,
        "description": "microcontroller with brown-out reset",
        "pinout": [*({"pin": p, "name": "VDD", "type": "power_in"}
                     for p in ("1", "9", "24", "36", "48")),
                   *({"pin": p, "name": "GND", "type": "ground"}
                     for p in ("8", "23", "35", "47"))],
        "abs_max": [
            {"param": "ELEC: VDD brown-out reset threshold, rising "
                      "(min/typ/max)", "value": rising, "unit": "V"}]}


def constraints():
    cons = mutlib.golden_json("blinky2", "constraints.json")
    if "rail_budget" in cons:
        raise mutlib.SurgeryError("golden constraints already hold rail_budget")
    # U2's output pin: the golden board's pads carry no pin names
    cons["rail_budget"] = {"sources": {"U2": {"pins": "2"}}}
    return cons


def surgery(text):
    what = "reset-threshold-over-rail"
    lcsc = (f'(property "LCSC" "{LCSC}"\n'
            '\t\t\t(at 0 0 0)\n'
            '\t\t\t(layer "F.Fab")\n'
            '\t\t\t(hide yes)\n'
            '\t\t\t(uuid "aaaa0010-dead-beef-1628-000000000001")\n'
            '\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1 1)\n'
            '\t\t\t\t\t(thickness 0.15)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t\t')
    text = mutlib.edit_footprint(text, "U1", '(property "Reference" "U1"',
                                 lcsc + '(property "Reference" "U1"', what)
    return text, {"sidecars": {
        f"parts/{LCSC}.json": mutlib.dump_json(record()),
        "constraints.json": mutlib.dump_json(constraints())},
        "ref": "U1", "net": "+3V3"}


if __name__ == "__main__":
    sys.exit(mutlib.run("reset-threshold-over-rail", "blinky2", surgery))

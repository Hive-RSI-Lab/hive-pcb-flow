"""Mutant: reversed-plug-electrolytic (blinky2).

SIDECAR + board surgery. C6 (+5V to GND, right at the 2-pin input J1) gets an
`LCSC` property and this mutant's parts/ dir lists that code as an aluminium
electrolytic. Plugged in normally every rating holds; plugged in reversed, J1
puts -5 V on +5V with nothing between it and C6 (#1595).
Must be caught by check_ratings (kind "reversed_input_damage").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

LCSC = "C134722"
PROP = (f'(property "LCSC" "{LCSC}"\n'
        '\t\t\t(at 0 0 0)\n'
        '\t\t\t(layer "F.Fab")\n'
        '\t\t\t(hide yes)\n'
        '\t\t\t(uuid "aaaa0010-dead-beef-1595-000000000001")\n'
        '\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1 1)\n'
        '\t\t\t\t\t(thickness 0.15)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t\t')
PARTS = {"parts": [{
    "ref_prefix_hint": "C", "mpn": "TEST-10U-16V", "lcsc": LCSC,
    "value": "10uF 16V", "category": "Aluminum Electrolytic Capacitors - SMD",
    "attributes": [{"name": "Rated Voltage", "value": "16V"}],
    "role": "C6 input bulk"}]}


def surgery(text):
    text = mutlib.edit_footprint(
        text, "C6", '(property "Reference" "C6"',
        PROP + '(property "Reference" "C6"', "reversed-plug-electrolytic")
    return text, {"sidecars": {"parts/parts.json": mutlib.dump_json(PARTS)},
                  "ref": "J1", "net": "+5V"}


if __name__ == "__main__":
    sys.exit(mutlib.run("reversed-plug-electrolytic", "blinky2", surgery))

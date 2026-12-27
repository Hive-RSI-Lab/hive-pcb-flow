"""Mutant: value-below-minimum (blinky2).

SIDECAR + one board property (#1595). C6 is 10 uF at 10 %, and its parts.json
line says the regulator needs 9.5 uF there. The nominal clears it; a part at
the low end of its tolerance is 9 uF.
Must be caught by check_ratings (kind "value_below_minimum", on C6).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

LCSC = "C991597"
PROP = (f'(property "LCSC" "{LCSC}"\n'
        '\t\t\t(at 0 0 0)\n'
        '\t\t\t(layer "F.Fab")\n'
        '\t\t\t(hide yes)\n'
        '\t\t\t(uuid "aaaa0010-dead-beef-1595-000000000003")\n'
        '\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1 1)\n'
        '\t\t\t\t\t(thickness 0.15)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t\t')
PARTS = {"parts": [{
    "ref_prefix_hint": "C", "mpn": "SEEDED-CAP", "lcsc": LCSC,
    "value": "10uF", "value_min": "9.5uF", "package": "0805",
    "attributes": [{"name": "Capacitance", "value": "10uF"},
                   {"name": "Tolerance", "value": "\u00b110%"},
                   {"name": "Voltage Rated", "value": "25V"}],
    "role": "U2 input capacitor"}]}


def surgery(text):
    text = mutlib.edit_footprint(
        text, "C6", '(property "Reference" "C6"',
        PROP + '(property "Reference" "C6"', "value-below-minimum")
    return text, {"sidecars": {"parts/parts.json": mutlib.dump_json(PARTS)},
                  "ref": "C6", "net": "+5V"}


if __name__ == "__main__":
    sys.exit(mutlib.run("value-below-minimum", "blinky2", surgery))

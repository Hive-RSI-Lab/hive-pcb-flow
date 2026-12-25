"""Mutant: ldo-output-cap-no-diode (blinky2).

SIDECAR + two board properties. U2 (the LDO) gets an `LCSC` property, this
mutant's parts/ dir holds an extraction whose VOUT limit is VIN+0.3 V, and the
input capacitor C6 drops from 10 uF to 100 nF, so the 10.5 uF on +3V3 holds the
output up after the input has fallen. No diode goes from OUT to IN (#2098).
Must be caught by check_ratings (kind "ldo_reverse_path").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

LCSC = "C6187"
PROP = (f'(property "LCSC" "{LCSC}"\n'
        '\t\t\t(at 0 0 0)\n'
        '\t\t\t(layer "F.Fab")\n'
        '\t\t\t(hide yes)\n'
        '\t\t\t(uuid "aaaa0010-dead-beef-2098-000000000002")\n'
        '\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1 1)\n'
        '\t\t\t\t\t(thickness 0.15)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t\t')
EXTRACTION = {
    "mpn": "AMS1117-3.3", "description": "3.3V LDO regulator",
    "pinout": [{"pin": "1", "name": "GND", "type": "ground"},
               {"pin": "2", "name": "VOUT", "type": "power_out"},
               {"pin": "3", "name": "VIN", "type": "power_in"}],
    "pin_ratings": [{"pins": ["VOUT"], "kind": "voltage", "level": "abs_max",
                     "min": -0.3, "max": "VIN+0.3",
                     "source": "datasheet p.4"}]}


def surgery(text):
    what = "ldo-output-cap-no-diode"
    text = mutlib.edit_footprint(
        text, "U2", '(property "Reference" "U2"',
        PROP + '(property "Reference" "U2"', what)
    text = mutlib.edit_footprint(
        text, "C6", '(property "Value" "10uF"',
        '(property "Value" "100nF"', what)
    return text, {"sidecars": {f"parts/{LCSC}.json": mutlib.dump_json(EXTRACTION)},
                  "ref": "U2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("ldo-output-cap-no-diode", "blinky2", surgery))

"""Mutant: harness-short-unprotected (blinky2).

SIDECAR + board edit (#1595). J2 is the debug header. Its pin 1 carries +5V in
place of +3V3, and U1 is extracted with a 4 V absolute maximum on SWDIO, which
goes from J2.2 to the chip with nothing between. A short from pin 1 to pin 2 puts
5 V on it. blinky2's own constraints keep J2 on the bench (esd.internal), so the
mutant carries a copy that leaves only J1 there.
Must be caught by check_ratings (kind "harness_short_unprotected", on U1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

WHAT = "harness-short-unprotected"
LCSC = "C991598"
PROP = (f'(property "LCSC" "{LCSC}"\n'
        '\t\t\t(at 0 0 0)\n'
        '\t\t\t(layer "F.Fab")\n'
        '\t\t\t(hide yes)\n'
        '\t\t\t(uuid "aaaa0010-dead-beef-1595-000000000004")\n'
        '\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1 1)\n'
        '\t\t\t\t\t(thickness 0.15)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t\t')
MCU = {
    "mpn": "SEEDED-MCU", "lcsc": LCSC, "description": "microcontroller",
    "pinout": [{"pin": "34", "name": "SWDIO", "type": "bidirectional"},
               *({"pin": p, "name": "VDD", "type": "power_in"}
                 for p in ("24", "36", "48")),
               *({"pin": p, "name": "VSS", "type": "ground"}
                 for p in ("8", "23", "35", "47"))],
    "abs_max": [{"param": "Voltage on SWDIO", "value": "-0.3 to 4.0",
                 "unit": "V", "source": "seeded p.1"}]}


def surgery(text):
    text = mutlib.edit_footprint(
        text, "U1", '(property "Reference" "U1"',
        PROP + '(property "Reference" "U1"', WHAT)
    text = mutlib.edit_footprint(text, "J2", '(net "+3V3")', '(net "+5V")',
                                 WHAT)
    con = mutlib.golden_json("blinky2", "constraints.json")
    con["esd"] = {"internal": ["J1"]}
    return text, {"sidecars": {f"parts/{LCSC}.json": mutlib.dump_json(MCU),
                               "constraints.json": mutlib.dump_json(con)},
                  "ref": "U1", "net": "/SWDIO"}


if __name__ == "__main__":
    sys.exit(mutlib.run(WHAT, "blinky2", surgery))

"""Mutant: driver-uvlo-over-supply (blinky2).

SIDECAR + board edit (#1629). U1 is extracted as a gate driver whose
undervoltage lockout can need 3.2 V to release. Its VDD pins sit on +3V3, so
the rail clears the threshold by 3 %, under the 10 % the rule asks: a dip as
the driver charges a gate can lock it out.
Must be caught by check_ratings (kind "driver_uvlo_margin", on U1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

DRIVER = {
    "mpn": "SEEDED-DRV", "lcsc": "C991629",
    "description": "dual low-side gate driver",
    "pinout": [*({"pin": p, "name": "VDD", "type": "power_in"}
                 for p in ("1", "9", "24", "36", "48")),
               *({"pin": p, "name": "GND", "type": "ground"}
                 for p in ("8", "23", "35", "47"))],
    "uvlo": [{"pins": ["VDD"], "rising_max_v": 3.2, "source": "seeded p.1"}]}


def surgery(text):
    what = "driver-uvlo-over-supply"
    lcsc = ('(property "LCSC" "C991629"\n'
            '\t\t\t(at 0 0 0)\n'
            '\t\t\t(layer "F.Fab")\n'
            '\t\t\t(hide yes)\n'
            '\t\t\t(uuid "aaaa0010-dead-beef-1629-000000000001")\n'
            '\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1 1)\n'
            '\t\t\t\t\t(thickness 0.15)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t\t')
    text = mutlib.edit_footprint(text, "U1", '(property "Reference" "U1"',
                                 lcsc + '(property "Reference" "U1"', what)
    return text, {"sidecars": {"parts/C991629.json": mutlib.dump_json(DRIVER)},
                  "ref": "U1", "net": "+3V3"}


if __name__ == "__main__":
    sys.exit(mutlib.run("driver-uvlo-over-supply", "blinky2", surgery))

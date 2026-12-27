"""Mutant: cap-claim-unbacked (blinky2).

SIDECAR + one board property (#1595). C6 is an electrolytic whose parts.json
line says "ESR 30mOhm@100kHz" in its role, and no attribute carries an ESR.
Must be caught by check_ratings (kind "cap_claim_unbacked", on C6).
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
        '\t\t\t(uuid "aaaa0010-dead-beef-1595-000000000009")\n'
        '\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1 1)\n'
        '\t\t\t\t\t(thickness 0.15)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t\t')
PARTS = {"parts": [{
    "ref_prefix_hint": "C", "mpn": "SEEDED-CAP", "lcsc": LCSC,
    "value": "10uF", "package": "0805",
    "attributes": [{"name": "Capacitance", "value": "10uF"},
                   {"name": "Tolerance", "value": "\u00b110%"},
                   {"name": "Voltage Rated", "value": "25V"}],
    "role": "U2 input capacitor, ESR 30mOhm@100kHz"}]}


def surgery(text):
    text = mutlib.edit_footprint(
        text, "C6", '(property "Reference" "C6"',
        PROP + '(property "Reference" "C6"', "cap-claim-unbacked")
    return text, {"sidecars": {"parts/parts.json": mutlib.dump_json(PARTS)},
                  "ref": "C6", "net": "+5V"}


if __name__ == "__main__":
    sys.exit(mutlib.run("cap-claim-unbacked", "blinky2", surgery))

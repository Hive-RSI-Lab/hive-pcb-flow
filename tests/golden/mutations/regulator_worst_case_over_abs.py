"""Mutant: regulator-worst-case-over-abs (blinky2).

SIDECAR + board edits (#1595). U2 becomes the adjustable AP63200 with 5 %
feedback resistors R2 (31.6k, +3V3 to FB) and R1 (10k, FB to GND): 3.33 V
nominal, so +3V3 is right and every stated figure passes, but the corners of
Vref and the resistors reach 3.63 V, over the 3.6 V absolute maximum of the
part fitted as U1.
Must be caught by check_ratings (kind "rating_over_voltage", on U1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def prop(lcsc, n):
    return (f'(property "LCSC" "{lcsc}"\n'
            '\t\t\t(at 0 0 0)\n'
            '\t\t\t(layer "F.Fab")\n'
            '\t\t\t(hide yes)\n'
            f'\t\t\t(uuid "aaaa0010-dead-beef-1595-00000000001{n}")\n'
            '\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1 1)\n'
            '\t\t\t\t\t(thickness 0.15)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t\t')


MCU = {
    "mpn": "SEEDED-MCU-3V6", "lcsc": "C991595",
    "pinout": [*({"pin": p, "name": "VDD", "type": "power_in"}
                 for p in ("1", "9", "24", "36", "48")),
               *({"pin": p, "name": "VSS", "type": "ground"}
                 for p in ("8", "23", "35", "47"))],
    "abs_max": [{"param": "Supply voltage VDD", "value": 3.6, "unit": "V"}]}
BUCK = {
    "mpn": "AP63200WU-7", "lcsc": "C2071058",
    "description": "2 A synchronous buck, adjustable output",
    "pinout": [{"pin": "1", "name": "GND", "type": "ground"},
               {"pin": "2", "name": "FB", "type": "input"},
               {"pin": "3", "name": "VIN", "type": "power_in"}],
    "abs_max": [{"param": "Input voltage VIN", "value": 32, "unit": "V"}]}


def surgery(text):
    what = "regulator-worst-case-over-abs"
    s, e = mutlib.footprint_block(text, "U2")   # pad 2 and its tab, both FB
    text = text[:s] + text[s:e].replace('(net "+3V3")', '(net "/FB")') + text[e:]
    for ref, old, new in (
            ("U1", '(property "Reference" "U1"',
             prop("C991595", 1) + '(property "Reference" "U1"'),
            ("U2", '(property "Reference" "U2"',
             prop("C2071058", 2) + '(property "Reference" "U2"'),
            ("R1", '(property "Value" "10k"', '(property "Value" "10k 5%"'),
            ("R1", '(net "/BOOT0")', '(net "/FB")'),
            ("R2", '(property "Value" "470"', '(property "Value" "31.6k 5%"'),
            ("R2", '(net "/LED")', '(net "+3V3")'),
            ("R2", '(net "/LED_A")', '(net "/FB")')):
        text = mutlib.edit_footprint(text, ref, old, new, what)
    return text, {"sidecars": {"parts/C991595.json": mutlib.dump_json(MCU),
                               "parts/C2071058.json": mutlib.dump_json(BUCK)},
                  "ref": "U1", "net": "+3V3"}


if __name__ == "__main__":
    sys.exit(mutlib.run("regulator-worst-case-over-abs", "blinky2", surgery))

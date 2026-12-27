"""Mutant: gate-r-below-floor (blinky2).

SIDECAR + board edit (#1595). U1 is extracted as a gate driver that asks for at
least 2 ohm at its output, and D1 becomes the FET Q1 it drives. R2 and R1 are
both 3.3 ohm and both sit between the output and the gate, so each clears the
2 ohm on its own and the output sees 1.65.
Must be caught by check_ratings (kind "gate_r_below_floor", on U1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

WHAT = "gate-r-below-floor"
GND = [str(p) for p in (8, 23, 35, 47)]


def _lcsc(code: str, n: int) -> str:
    return (f'(property "LCSC" "{code}"\n'
            '\t\t\t(at 0 0 0)\n'
            '\t\t\t(layer "F.Fab")\n'
            '\t\t\t(hide yes)\n'
            f'\t\t\t(uuid "aaaa0010-dead-beef-1595-00000000000{n}")\n'
            '\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1 1)\n'
            '\t\t\t\t\t(thickness 0.15)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t\t')


def surgery(text):
    out = None
    a, z = mutlib.footprint_block(text, "U1")
    pads = text[a:z].split('(pad "')[1:]
    out = next(p.split('"')[0] for p in pads if '"/LED"' in p)
    driver = {
        "mpn": "SEEDED-DRV", "lcsc": "C991595",
        "description": "low-side gate driver",
        "pinout": [{"pin": out, "name": "OUTH", "type": "output"},
                   *({"pin": p, "name": "GND", "type": "ground"} for p in GND)],
        "gate_r_min": [{"pins": ["OUTH"], "min_ohm": 2,
                        "source": "seeded p.1"}]}
    fet = {"mpn": "SEEDED-FET", "lcsc": "C991596",
           "pinout": [{"pin": "1", "name": "S", "type": "passive"},
                      {"pin": "2", "name": "G", "type": "input"}]}
    ref = '(property "Reference" "%s"'
    for old, new, n, code in (("U1", "U1", 1, "C991595"),
                              ("D1", "Q1", 2, "C991596")):
        text = mutlib.edit_footprint(text, old, ref % old,
                                     _lcsc(code, n) + ref % new, WHAT)
    for r, was in (("R1", "10k"), ("R2", "470")):
        text = mutlib.edit_footprint(text, r, f'(property "Value" "{was}"',
                                     '(property "Value" "3.3"', WHAT)
    for was, now in (("/BOOT0", "/LED"), ("GND", "/LED_A")):
        text = mutlib.edit_footprint(text, "R1", f'(net "{was}")',
                                     f'(net "{now}")', WHAT)
    return text, {"sidecars": {"parts/C991595.json": mutlib.dump_json(driver),
                               "parts/C991596.json": mutlib.dump_json(fet)},
                  "ref": "U1", "net": "/LED"}


if __name__ == "__main__":
    sys.exit(mutlib.run(WHAT, "blinky2", surgery))

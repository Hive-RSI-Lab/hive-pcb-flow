"""Mutant: coff-never-trips (blinky2).

SIDECAR + board edit (#1595). U1 is extracted as a constant-off-time LED driver
whose COFF pin trips at up to 1.05 V, and U2 becomes the FET Q1 that shorts the
LED net to ground to dim it. R2 is the only resistor on COFF and it runs from
that net, so with Q1 on nothing charges the pin.
Must be caught by check_ratings (kind "coff_never_trips", on U1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

WHAT = "coff-never-trips"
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
    a, z = mutlib.footprint_block(text, "U1")
    pads = text[a:z].split('(pad "')[1:]
    coff = next(p.split('"')[0] for p in pads if '"/LED"' in p)
    driver = {
        "mpn": "SEEDED-LED-DRV", "lcsc": "C991599",
        "description": "constant off-time LED driver",
        "pinout": [{"pin": coff, "name": "COFF", "type": "input"},
                   *({"pin": p, "name": "GND", "type": "ground"} for p in GND)],
        "off_timer": [{"pins": ["COFF"], "trip_max_v": 1.05,
                       "source": "seeded p.1"}]}
    fet = {"mpn": "SEEDED-FET", "lcsc": "C991600",
           "pinout": [{"pin": "1", "name": "S", "type": "passive"},
                      {"pin": "2", "name": "D", "type": "passive"},
                      {"pin": "3", "name": "G", "type": "input"}]}
    # U2's drain is two pads (pin 2 and the tab), so both move together
    a, z = mutlib.footprint_block(text, "U2")
    block = text[a:z]
    if block.count('(net "+3V3")') != 2:
        raise mutlib.SurgeryError(f"{WHAT}: U2 no longer has two +3V3 pads")
    text = text[:a] + block.replace('(net "+3V3")', '(net "/LED_A")') + text[z:]
    text = mutlib.edit_footprint(text, "U2", '(net "+5V")', '(net "/BOOT0")',
                                 WHAT)
    ref = '(property "Reference" "%s"'
    for old, new, n, code in (("U1", "U1", 5, "C991599"),
                              ("U2", "Q1", 6, "C991600")):
        text = mutlib.edit_footprint(text, old, ref % old,
                                     _lcsc(code, n) + ref % new, WHAT)
    return text, {"sidecars": {"parts/C991599.json": mutlib.dump_json(driver),
                               "parts/C991600.json": mutlib.dump_json(fet)},
                  "ref": "U1", "net": "/LED"}


if __name__ == "__main__":
    sys.exit(mutlib.run(WHAT, "blinky2", surgery))

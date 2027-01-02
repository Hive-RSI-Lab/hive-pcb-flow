"""Mutant: mpn-of-another-value (blinky2).

BOM fault: C3 is a 100 nF capacitor by its Value and by its schematic, and the part
number in its MPN field, CL10A106MP8NNNC, is a 10 uF one in the same 0603 case. Copper
and footprint are untouched. Must be caught by check_fp_package (kind
"mpn_value_mismatch", ref C3, at C3's origin) without a network.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

MPN = "CL10A106MP8NNNC"


def surgery(text):
    s, e = mutlib.footprint_block(text, "C3")
    block = mutlib.replace_once(
        text[s:e], '\t\t(property "Value" "100nF"',
        f'\t\t(property "MPN" "{MPN}"\n\t\t\t(at 0 0 0)\n\t\t\t(layer "F.Fab")'
        '\n\t\t\t(hide yes)\n\t\t\t(uuid "a9e7a000-0000-4000-8000-000000001001")'
        '\n\t\t\t(effects\n\t\t\t\t(font\n\t\t\t\t\t(size 1 1)\n\t\t\t\t)\n'
        '\t\t\t)\n\t\t)\n\t\t(property "Value" "100nF"', "C3 MPN")
    return text[:s] + block + text[e:], {"ref": "C3", "mpn": MPN}


if __name__ == "__main__":
    sys.exit(mutlib.run("mpn-of-another-value", "blinky2", surgery))

"""Mutant: print-centre-turned (blinky2).

SILK fault: J1, the +5V input, is given KiCad's barrel jack name, so pad 1 is the
plug's centre and on +5V, and "CENTRE -" is printed by it.
Must be caught by check_silk (kind "print_centre_sign", ref J1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (104, 108)


def surgery(text):
    text = mutlib.edit_footprint(
        text, "J1", '"Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"',
        '"Connector_BarrelJack:BarrelJack_Horizontal"', "J1 as a barrel jack")
    label = mutlib.silk_text_sexpr("CENTRE -", AT, "a9e7a000-0000-4000-8000-000000790001")
    return mutlib.append_items(text, label, "CENTRE -"), {"ref": "J1", "at": list(AT)}


if __name__ == "__main__":
    sys.exit(mutlib.run("print-centre-turned", "blinky2", surgery))

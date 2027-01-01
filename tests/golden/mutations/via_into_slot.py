"""Mutant: via-into-slot (blinky2).

FAB fault: J1 pad 2 (GND) has a 1.5 x 1.0 mm slotted hole and a GND via whose
0.3 mm hole starts 0.05 mm inside the slot's end. The drill breaks out into
the slot; JLC's design notes say "Ensure that drills do not overlap with
slots". KiCad's hole_to_hole rule leaves slots out and both are one net, so
its DRC passes it. Must be caught by dfm_check (kind "dfm_hole_to_slot" at the
via). Quiet twin: the via 0.5 mm from the slot (tests/test_dfm_cutouts.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

PAD = (105.34, 103.5)
SLOT = (1.5, 1.0)
VIA = 0.3
INTO = 0.05                     # how far the via's hole reaches into the slot

OLD = ("\t\t\t(at 0 2.54 90)\n\t\t\t(size 1.7 1.7)\n\t\t\t(drill 1)\n")
NEW = ("\t\t\t(at 0 2.54 90)\n\t\t\t(size 2.2 1.7)\n"
       f"\t\t\t(drill oval {SLOT[0]:g} {SLOT[1]:g})\n")


def surgery(text, into=INTO):
    text = mutlib.edit_footprint(text, "J1", '(pad "2" thru_hole circle',
                                 '(pad "2" thru_hole oval', "J1.2 shape")
    text = mutlib.edit_footprint(text, "J1", OLD, NEW, "J1.2 slot")
    at = (PAD[0], round(PAD[1] + SLOT[0] / 2 + VIA / 2 - into, 3))
    return mutlib.append_items(text, mutlib.via_sexpr(
        at, "GND", "a9e7a000-0000-4000-8000-000000000702"), "the via"), {
            "ref": "J1", "via": list(at)}


if __name__ == "__main__":
    sys.exit(mutlib.run("via-into-slot", "blinky2", surgery))

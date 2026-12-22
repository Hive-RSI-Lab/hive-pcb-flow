"""Mutant: mlcc-by-mounting-hole (blinky2).

MECHANICAL fault (issue #1644): a 1206 ceramic capacitor placed 1.5 mm from
the wall of an M3 hole, and well clear of the board's edge. KiCad's DRC passes
it; the screw bends the board there and the ceramic cracks. Must be caught by
check_mounting (kind "mlcc_flex_zone", ref C90).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

HOLE = (105, 133)
CAP = (110.15, 133)      # pad 1's near side at 108.1, the hole's wall at 106.6
UUID = "a9e7a000-0000-4000-8000-00000000164"
STEM = "a9e7a000-0000-4000-8000-00000001644"


def cap_1206(ref: str, at, uuid_stem: str) -> str:
    """A bare 1206 ceramic capacitor on no net, with fixed UUIDs."""
    font = "(effects (font (size 1 1) (thickness 0.15)))"
    pads = "".join(
        f'\t\t(pad "{n}" smd roundrect (at {x} 0) (size 1.15 1.8) '
        '(layers "F.Cu" "F.Mask" "F.Paste") (roundrect_rratio 0.217391) '
        f'(uuid "{uuid_stem}{n + 4}"))\n' for n, x in ((1, -1.475), (2, 1.475)))
    return (
        '\t(footprint "Capacitor_SMD:C_1206_3216Metric"\n'
        '\t\t(layer "F.Cu")\n'
        f'\t\t(uuid "{uuid_stem}2")\n'
        f'\t\t(at {at[0]} {at[1]})\n'
        f'\t\t(property "Reference" "{ref}" (at 0 -1.85 0) (layer "F.Fab") '
        f'(uuid "{uuid_stem}3") {font})\n'
        '\t\t(property "Value" "10uF 25V X7R" (at 0 1.85 0) (layer "F.Fab") '
        f'(uuid "{uuid_stem}4") {font})\n'
        + mutlib.footprint_fields(uuid_stem) +
        '\t\t(attr smd)\n' + pads + '\t)\n')


def surgery(text):
    text = mutlib.append_items(
        text, mutlib.m3_hole_sexpr("H1", HOLE, UUID)
        + cap_1206("C90", CAP, STEM), "H1 and C90")
    return text, {"ref": "C90", "at": list(CAP)}


if __name__ == "__main__":
    sys.exit(mutlib.run("mlcc-by-mounting-hole", "blinky2", surgery))

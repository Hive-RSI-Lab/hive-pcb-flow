"""Mutant: jacks-plugs-collide (usbbuck4).

PLACEMENT fault (the hit: a power board whose two PJ-102AH jacks stand
12.2 mm apart; two reviewers marked it down and no check looked). Two barrel
jacks, J4 and J5, are added side by side on the free bottom edge, 12.2 mm
middle to middle, both facing out. Each takes its plug alone, but two 14.2 mm
moulded plugs don't fit next to each other. Their pads carry no net and stand
clear of every track. Must be caught by check_mating (kind
"mating_plugs_collide", refs J4 and J5, midway between them).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

Y = 139.7
JACKS = {"J4": 114.0, "J5": 126.2}
UUID = "3ac5d1e0-0000-4000-8000-0000000{n}00{i}"
FONT = "(effects (font (size 1 1) (thickness 0.15)))"


def jack_sexpr(ref: str, x: float) -> str:
    """Three pads at the back (local y -2.5), a 9 mm wide body, mouth at +y."""
    def uid(i: int) -> str:
        return UUID.format(n=ref[1:].zfill(2), i=i)
    pads = "".join(
        f'\t\t(pad "{i + 1}" thru_hole circle (at {3 * (i - 1)} -2.5) '
        f'(size 1.6 1.6) (drill 1) (layers "*.Cu" "*.Mask") '
        f'(uuid "{uid(5 + i)}"))\n' for i in range(3))
    return (
        '\t(footprint "Connector_BarrelJack:BarrelJack_TEST"\n'
        '\t\t(layer "F.Cu")\n'
        f'\t\t(uuid "{uid(2)}")\n'
        f'\t\t(at {x} {Y})\n'
        f'\t\t(property "Reference" "{ref}" (at 0 0 0) (layer "F.Fab") '
        f'(uuid "{uid(3)}") {FONT})\n'
        f'\t\t(property "Value" "BarrelJack" (at 0 2 0) (layer "F.Fab") '
        f'(uuid "{uid(4)}") {FONT})\n'
        + mutlib.footprint_fields(uid(0)[:-1]) +
        '\t\t(attr through_hole)\n'
        '\t\t(fp_rect (start -4.5 -3.5) (end 4.5 5) '
        '(stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd") '
        f'(uuid "{uid(8)}"))\n'
        + pads + '\t)\n')


def surgery(text):
    text = mutlib.append_items(
        text, "".join(jack_sexpr(r, x) for r, x in JACKS.items()), "two jacks")
    return text, {"refs": list(JACKS), "pitch_mm": 12.2}


if __name__ == "__main__":
    sys.exit(mutlib.run("jacks-plugs-collide", "usbbuck4", surgery))

"""Mutant: pads-hidden-under-a-coil (blinky2).

LIBRARY fault: blinky2 gains a 3.2 x 2.5 mm coil L90, on no net, on the pads its maker gives
for an oven, which show 0.1 mm past the body, and the sidecar requirements.md
says the board is soldered by hand. An iron can't heat the pad and the part's
end together. KiCad's DRC passes it. Must be caught by dfm_check (kind
"iron_pad_hidden", ref L90). Quiet twins: longer pads, a machine-built board
(tests/test_iron_room.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from header_off_its_line import FONT, STEM

AT = (125, 137.5)
STEM = f"{STEM}7631"


def coil(ref="L90", at=AT, show=0.1, wide=2.5, layer="F.Cu") -> str:
    """A two-pad part with a 3.2 x 2.5 mm body; each pad ends SHOW mm past it."""
    s = layer[0]
    end, inner = 1.6 + show, 0.85
    x, w = (end + inner) / 2, end - inner
    return (
        f'\t(footprint "Inductor_SMD:L_Oven_3.2x2.5mm"\n\t\t(layer "{layer}")\n'
        f'\t\t(uuid "{STEM}2")\n\t\t(at {at[0]} {at[1]})\n'
        f'\t\t(property "Reference" "{ref}" (at 0 -3 0) (layer "{s}.Fab") '
        f'(uuid "{STEM}3") {FONT})\n'
        f'\t\t(property "Value" "10uH" (at 0 3 0) (layer "{s}.Fab") '
        f'(uuid "{STEM}4") {FONT})\n'
        + mutlib.footprint_fields(STEM) + "\t\t(attr smd)\n"
        f'\t\t(fp_rect (start -1.6 -1.25) (end 1.6 1.25) (stroke (width 0.1) '
        f'(type solid)) (fill no) (layer "{s}.Fab") (uuid "{STEM}5"))\n'
        + "".join(f'\t\t(pad "{n}" smd rect (at {sign * x:g} 0) '
                  f'(size {w:g} {wide:g}) (layers "{s}.Cu" "{s}.Mask" '
                  f'"{s}.Paste") (uuid "{STEM}{5 + n}"))\n'
                  for n, sign in ((1, -1), (2, 1))) + "\t)\n")


def surgery(text):
    return mutlib.append_items(text, coil(), "L90"), {
        "ref": "L90", "at": list(AT), "sidecars": {
            "requirements.md": "# blinky2\n\n- Hand-soldered: keep room for an "
                               "iron.\n"}}


if __name__ == "__main__":
    sys.exit(mutlib.run("pads-hidden-under-a-coil", "blinky2", surgery))

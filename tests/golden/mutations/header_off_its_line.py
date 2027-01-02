"""Mutant: header-off-its-line (blinky2).

LIBRARY fault: blinky2 gains a 1x06 pin header J90 whose holes stand 0.254 mm
to each side of their line by turns, meant to hold the header for soldering. A
0.64 mm square pin has 0.07 mm in the 1 mm hole, so a straight header can't go
in. KiCad's DRC passes it. Must be caught by dfm_check (kind
"pin_row_off_line", ref J90). Quiet twin: 0.127 mm (tests/test_dfm_pin_rows.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (118, 137.5)
STEM = "a9e7a000-0000-4000-8000-0000000"
FONT = "(effects (font (size 1 1) (thickness 0.15)))"


def header(ref, lib, at, pins, drawn="", n=7601, hole=1.0) -> str:
    """A bare through-hole header on GND with fixed UUIDs; pins are
    (number, x, y), drawn its graphics."""
    stem = f"{STEM}{n}"
    return (
        f'\t(footprint "{lib}"\n\t\t(layer "F.Cu")\n'
        f'\t\t(uuid "{stem}2")\n\t\t(at {" ".join(map(str, at))})\n'
        f'\t\t(property "Reference" "{ref}" (at 0 -3 0) (layer "F.Fab") '
        f'(uuid "{stem}3") {FONT})\n'
        f'\t\t(property "Value" "GND" (at 0 3 0) (layer "F.Fab") '
        f'(uuid "{stem}4") {FONT})\n'
        + mutlib.footprint_fields(stem) + "\t\t(attr through_hole)\n" + drawn
        + "".join(f'\t\t(pad "{num}" thru_hole circle (at {x:g} {y:g}) '
                  f'(size 1.7 1.7) (drill {hole:g}) (layers "*.Cu" "*.Mask") '
                  f'(net "GND") (uuid "{STEM}{n + 1 + k // 10}{k % 10}"))\n'
                  for k, (num, x, y) in enumerate(pins)) + "\t)\n")


def surgery(text, shift=0.254, hole=1.0,
            lib="Connector_PinHeader_2.54mm:PinHeader_1x06_P2.54mm_Vertical"):
    pins = [(str(k + 1), 2.54 * k, shift if k % 2 else -shift)
            for k in range(6)]
    return (mutlib.append_items(
        text, header("J90", lib, AT, pins, hole=hole), "J90"),
        {"ref": "J90", "at": list(AT)})


if __name__ == "__main__":
    sys.exit(mutlib.run("header-off-its-line", "blinky2", surgery))

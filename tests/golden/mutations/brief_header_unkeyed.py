"""Mutant: brief-header-unkeyed (blinky2).

PARTS fault: requirements.md asks for a keyed 10-pin header at J9, and J9 is a
strip of bare pins, 2 x 5, whose plug also goes in turned round: +5V then meets
ground.
Must be caught by check_brief (kind "brief_header_unkeyed").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

BRIEF = """# Requirements

## 1. What it is

A blinking board. A ribbon leaves on a keyed 10-pin header (J9).

## 5. Size & mounting

- Outline 50 x 40 mm HARD, 2 layers, 1.6 mm FR-4.
"""
AT = (107, 118)
STEM = "a9e7a000-0000-4000-8000-0000008100"
NETS = ("+5V", "GND", "GND", "GND", "+3V3", "GND", "GND", "GND", "GND", "GND")


def header() -> str:
    """A 1.27 mm 2 x 5 surface-mount pin header, pin 1 at its top left."""
    ids = (f"{STEM}{k:02d}" for k in range(10, 99))
    font = "(effects (font (size 1 1) (thickness 0.15)))"
    pads = "".join(
        f'\t\t(pad "{k + 1}" smd rect (at {-1.95 if k % 2 == 0 else 1.95} '
        f'{(k // 2 - 2) * 1.27:.2f}) (size 2.4 0.74) '
        f'(layers "F.Cu" "F.Mask" "F.Paste") (net "{net}") (uuid "{next(ids)}"))\n'
        for k, net in enumerate(NETS))
    return (
        '\t(footprint "Connector_PinHeader_1.27mm:PinHeader_2x05_P1.27mm_Vertical_SMD"\n'
        f'\t\t(layer "F.Cu")\n\t\t(uuid "{next(ids)}")\n\t\t(at {AT[0]} {AT[1]})\n'
        '\t\t(descr "surface-mounted straight pin header, 2x05, 1.27mm pitch, double rows")\n'
        f'\t\t(property "Reference" "J9" (at 0 -4.2 0) (layer "F.Fab") (uuid "{next(ids)}") {font})\n'
        f'\t\t(property "Value" "RIBBON" (at 0 4.2 0) (layer "F.Fab") (uuid "{next(ids)}") {font})\n'
        + mutlib.footprint_fields(f"{STEM}0") +
        '\t\t(attr smd)\n'
        '\t\t(fp_rect (start -1.7 -3.175) (end 1.7 3.175) (stroke (width 0.1) (type solid)) '
        f'(fill no) (layer "F.Fab") (uuid "{next(ids)}"))\n'
        + pads + '\t)\n')


def surgery(text):
    return (mutlib.append_items(text, header(), "J9"),
            {"at": list(AT), "ref": "J9", "sidecars": {"requirements.md": BRIEF}})


if __name__ == "__main__":
    sys.exit(mutlib.run("brief-header-unkeyed", "blinky2", surgery))

"""Mutant: crystal-far (blinky2).

Y2, a 32.768 kHz watch crystal, joins blinky2 on the STM32F103's free PC14 and
PC15 pins (U1 pins 3 and 4, OSC32_IN and OSC32_OUT), 13.9 mm away and wired
legally, so DRC stays clean. Microchip's limit is 12 mm. The board's own Y1 is
too far as well (15.9 mm), so the fault is a crystal of its own. Must be caught
by check_crystal (kind "crystal_far", ref Y2).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (110, 116.5)
# line: (Y2 pad, pad y, U1 pad's old net, U1 pad y, new net)
LINES = (("1", 115.25, "unconnected-(U1-PC14-Pad3)", 116.25, "/LSE_IN"),
         ("2", 117.75, "unconnected-(U1-PC15-Pad4)", 116.75, "/LSE_OUT"))


def _u(k):
    return f"aaaa0010-dead-beef-0010-{k:012d}"


def _prop(name, value, k):
    return (f'\t\t(property "{name}" "{value}"\n\t\t\t(at 0 0 0)\n'
            f'\t\t\t(layer "F.Fab")\n\t\t\t(hide yes)\n'
            f'\t\t\t(uuid "{_u(k)}")\n\t\t)\n')


def footprint():
    return (
        '\t(footprint "t:Y2"\n\t\t(layer "F.Cu")\n'
        f'\t\t(uuid "{_u(100)}")\n\t\t(at {AT[0]} {AT[1]})\n'
        + _prop("Reference", "Y2", 101) + _prop("Value", "32.768kHz", 102)
        + mutlib.footprint_fields(_u(190)[:35])
        + "".join(
            f'\t\t(pad "{num}" smd rect\n\t\t\t(at 0 {y - AT[1]})\n'
            '\t\t\t(size 1.8 1)\n\t\t\t(layers "F.Cu" "F.Mask" "F.Paste")\n'
            f'\t\t\t(net "{net}")\n\t\t\t(uuid "{_u(110 + i)}")\n\t\t)\n'
            for i, (num, y, _, _, net) in enumerate(LINES))
        + '\t)\n')


def surgery(text):
    seg = mutlib.segment_sexpr
    tracks = []
    for i, (_, pad_y, old, pin_y, net) in enumerate(LINES):
        text = mutlib.replace_once(text, f'(net "{old}")', f'(net "{net}")',
                                   f"U1 {net}")
        path = ((123.838, pin_y), (119, pin_y), (118, pad_y), (AT[0], pad_y))
        tracks += [seg(a, b, 0.25, "F.Cu", net, _u(10 * i + j))
                   for j, (a, b) in enumerate(zip(path, path[1:]), 1)]
    return mutlib.append_items(text, footprint() + "".join(tracks), "Y2"), {
        "ref": "Y2", "target_pin": "U1.3", "new_at": list(AT)}


if __name__ == "__main__":
    sys.exit(mutlib.run("crystal-far", "blinky2", surgery))

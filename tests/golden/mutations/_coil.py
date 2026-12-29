"""The parts coil_reversed.py and coil_unmarked.py add to blinky2: U3, an
RP2354A cut down to its switching pin, and L1, the coil on it, in the board's
empty lower right corner, wired legally so DRC stays clean. Raspberry Pi wants
the coil's mark at the end away from VREG_LX, which is L1's pad 2
(reference/polarized_inductors.yaml)."""
import mutlib

CHIP, COIL, PAD_X = (139.0, 132.0), (142.0, 132.0), 0.8
OUTPUT_END, SWITCH_END = 1.55, -1.55    # where a dot sits, from L1's middle


def _u(k):
    return f"aaaa0044-dead-beef-0030-{k:012d}"


def _part(ref, value, at, k, pads, silk=""):
    props = "".join(
        f'\t\t(property "{name}" "{text}"\n\t\t\t(at 0 0 0)\n'
        f'\t\t\t(layer "F.Fab")\n\t\t\t(hide yes)\n\t\t\t(uuid "{_u(k + i)}")\n\t\t)\n'
        for i, (name, text) in enumerate((("Reference", ref), ("Value", value))))
    return (f'\t(footprint "t:{ref}"\n\t\t(layer "F.Cu")\n\t\t(uuid "{_u(k + 2)}")\n'
            f'\t\t(at {at[0]} {at[1]})\n' + props
            + mutlib.footprint_fields(_u(k + 90)[:35]) + silk + "".join(
                f'\t\t(pad "{num}" smd rect\n\t\t\t(at {x} 0)\n'
                f'\t\t\t(size {w} 0.8)\n\t\t\t(layers "F.Cu" "F.Mask" "F.Paste")\n'
                f'\t\t\t(net "{net}")\n{func}\t\t\t(uuid "{_u(k + 10 + i)}")\n\t\t)\n'
                for i, (num, x, w, net, func) in enumerate(pads)) + '\t)\n')


def add(text, dot_x=None):
    """blinky2 with U3 and L1. The coil's dot is drawn `dot_x` from L1's
    middle, or not at all."""
    dot = "" if dot_x is None else (
        f'\t\t(fp_circle\n\t\t\t(center {dot_x} 0)\n\t\t\t(end {dot_x + 0.1:g} 0)\n'
        '\t\t\t(stroke\n\t\t\t\t(width 0.12)\n\t\t\t\t(type solid)\n\t\t\t)\n'
        f'\t\t\t(fill yes)\n\t\t\t(layer "F.SilkS")\n\t\t\t(uuid "{_u(50)}")\n\t\t)\n')
    chip = _part("U3", "RP2354A", CHIP, 100, [
        ("48", 0, 0.6, "/VREG_LX", '\t\t\t(pinfunction "VREG_LX")\n')])
    coil = _part("L1", "3.3uH", COIL, 300, [
        ("1", -PAD_X, 0.8, "/VREG_LX", ""), ("2", PAD_X, 0.8, "/DVDD", "")], dot)
    track = mutlib.segment_sexpr(CHIP, (COIL[0] - PAD_X, COIL[1]), 0.3, "F.Cu",
                                 "/VREG_LX", _u(1))
    return mutlib.append_items(text, chip + coil + track, "U3 and L1")

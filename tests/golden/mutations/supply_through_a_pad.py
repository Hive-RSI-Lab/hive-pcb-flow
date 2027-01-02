"""Mutant: supply-through-a-pad (blinky2).

LAYOUT fault: blinky2 gains a +12V line from wire pad J90 to wire pad J91, with
capacitor C90 on it. The two 1 mm tracks end on opposite sides of C90's pad and
don't touch each other, so J91 loses its supply when C90 cracks or is taken off.
KiCad's DRC passes it. Must be caught by dfm_check (kind "supply_through_pad",
ref C90). Quiet twins: the tracks meet, or a track goes past the pad
(tests/test_dfm_pad_chain.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

NET = "+12V"
Y = 137.5
X_IN, X_CAP, X_OUT = 112, 125, 138
STEM = "a9e7a000-0000-4000-8000-0000000"


def part(ref, lib, value, at, pads, n) -> str:
    """A bare part with fixed UUIDs; pads are (number, x, y, w, h, net)."""
    font = "(effects (font (size 1 1) (thickness 0.15)))"
    stem = f"{STEM}{n:04d}"
    return (
        f'\t(footprint "{lib}"\n\t\t(layer "F.Cu")\n'
        f'\t\t(uuid "{stem}2")\n\t\t(at {at[0]} {at[1]})\n'
        f'\t\t(property "Reference" "{ref}" (at 0 -3 0) (layer "F.Fab") '
        f'(uuid "{stem}3") {font})\n'
        f'\t\t(property "Value" "{value}" (at 0 3 0) (layer "F.Fab") '
        f'(uuid "{stem}4") {font})\n'
        + mutlib.footprint_fields(stem) + "\t\t(attr smd)\n"
        + "".join(f'\t\t(pad "{num}" smd rect (at {x} {y}) (size {w} {h}) '
                  f'(layers "F.Cu" "F.Mask" "F.Paste") (net "{net}") '
                  f'(uuid "{stem}{5 + k}"))\n'
                  for k, (num, x, y, w, h, net) in enumerate(pads)) + "\t)\n")


def surgery(text, ref="C90", value="1uF 25V X7R", width=1, gap=0.8, past=False,
            out="J91"):
    """The tracks stop GAP short of the pad's middle on both sides; PAST adds
    one that goes round the pad."""
    lib = ("Resistor_SMD:R_0805_2012Metric" if ref[0] == "R"
           else "Capacitor_SMD:C_0805_2012Metric")
    wire = "TestPoint:TestPoint_Pad_2.0x2.0mm"
    items = (
        part("J90", wire, "IN", (X_IN, Y), [("1", 0, 0, 2, 2, NET)], 7521)
        + part(out, wire, "OUT", (X_OUT, Y), [("1", 0, 0, 2, 2, NET)], 7522)
        + part(ref, lib, value, (X_CAP, Y - 0.95),
               [("1", 0, 0.95, 1.45, 1, NET), ("2", 0, -0.95, 1.45, 1, "GND")],
               7523)
        + mutlib.segment_sexpr((X_CAP, Y - 1.9), (X_CAP + 1.6, Y - 1.9), 0.5,
                               "F.Cu", "GND", f"{STEM}75241")
        + mutlib.via_sexpr((X_CAP + 1.6, Y - 1.9), "GND", f"{STEM}75242"))
    runs = [((X_IN, Y), (X_CAP - gap, Y)), ((X_CAP + gap, Y), (X_OUT, Y))]
    if past:
        a, b, low = X_CAP - 3, X_CAP + 3, Y + 1.5
        runs += [((a, Y), (a, low)), ((a, low), (b, low)), ((b, low), (b, Y))]
    items += "".join(mutlib.segment_sexpr(p, q, width, "F.Cu", NET,
                                          f"{STEM}7525{k}")
                     for k, (p, q) in enumerate(runs))
    return (mutlib.append_items(text, items, ref),
            {"ref": ref, "at": [X_CAP, Y]})


if __name__ == "__main__":
    sys.exit(mutlib.run("supply-through-a-pad", "blinky2", surgery))

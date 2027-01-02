"""Mutant: link-bar-past-pads (blinky2).

FOOTPRINT fault: JP1, a 2-pad solder link that ships closed (/BOOT0 to GND),
has a copper bar 4.2 mm long across the gap between pads 1.5 mm long. Whoever
cuts from pad end to pad end leaves 1.35 mm of bar at each side, and the two
nets stay joined. KiCad's DRC passes it: the bar is a declared net tie.
Must be caught by check_net_tie (kind "link_bar_past_pads", ref JP1, F.Cu).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

U = "4e71e300-0000-4000-8000-0000000000"   # + two digits


def link(bar_mm: float, cut_x: float | None = None) -> str:
    """JP1 at (143, 134): pads 1.0 x 1.5 mm, 1.3 mm apart, a bar between them
    `bar_mm` long, and a printed cut line of three dashes at x = cut_x."""
    half = bar_mm / 2
    dashes = [] if cut_x is None else [(-1.25, -0.75), (-0.25, 0.25), (0.75, 1.25)]
    return (
        '\t(footprint "Jumper:SolderJumper-2_P1.3mm_Bridged_Pad1.0x1.5mm"\n'
        '\t\t(layer "F.Cu")\n'
        f'\t\t(uuid "{U}01")\n'
        '\t\t(at 143 134)\n'
        '\t\t(property "Reference" "JP1"\n'
        '\t\t\t(at 0 -3 0)\n'
        '\t\t\t(layer "F.SilkS")\n'
        f'\t\t\t(uuid "{U}02")\n'
        '\t\t\t(effects (font (size 1 1) (thickness 0.15)))\n'
        '\t\t)\n'
        '\t\t(property "Value" "BOOT0"\n'
        '\t\t\t(at 0 3 0)\n'
        '\t\t\t(layer "F.Fab")\n'
        f'\t\t\t(uuid "{U}03")\n'
        '\t\t\t(effects (font (size 1 1) (thickness 0.15)))\n'
        '\t\t)\n'
        + mutlib.footprint_fields(f"{U}1") +
        '\t\t(attr exclude_from_pos_files exclude_from_bom allow_soldermask_bridges)\n'
        '\t\t(net_tie_pad_groups "1, 2")\n'
        '\t\t(fp_poly\n'
        f'\t\t\t(pts (xy -0.25 {-half:g}) (xy 0.25 {-half:g}) (xy 0.25 {half:g}) (xy -0.25 {half:g}))\n'
        '\t\t\t(stroke (width 0) (type solid))\n'
        '\t\t\t(fill yes)\n'
        '\t\t\t(layer "F.Cu")\n'
        f'\t\t\t(uuid "{U}04")\n'
        '\t\t)\n'
        '\t\t(fp_rect\n'
        f'\t\t\t(start -1.65 {-half - 0.5:g})\n'
        f'\t\t\t(end 1.65 {half + 0.5:g})\n'
        '\t\t\t(stroke (width 0.05) (type solid))\n'
        '\t\t\t(fill no)\n'
        '\t\t\t(layer "F.CrtYd")\n'
        f'\t\t\t(uuid "{U}06")\n'
        '\t\t)\n'
        + "".join(
            '\t\t(fp_line\n'
            f'\t\t\t(start {cut_x:g} {a:g})\n'
            f'\t\t\t(end {cut_x:g} {b:g})\n'
            '\t\t\t(stroke (width 0.15) (type solid))\n'
            '\t\t\t(layer "F.SilkS")\n'
            f'\t\t\t(uuid "{U}2{i}")\n'
            '\t\t)\n' for i, (a, b) in enumerate(dashes))
        + "".join(
            f'\t\t(pad "{n}" smd rect\n'
            f'\t\t\t(at {x} 0)\n'
            '\t\t\t(size 1 1.5)\n'
            '\t\t\t(layers "F.Cu" "F.Mask")\n'
            f'\t\t\t(net "{net}")\n'
            f'\t\t\t(uuid "{U}0{6 + int(n)}")\n'
            '\t\t)\n'
            for n, x, net in (("1", -0.65, "GND"), ("2", 0.65, "/BOOT0")))
        + '\t)\n')


def surgery(text):
    text = mutlib.append_items(text, link(4.2), "closed solder link, bar too long")
    return text, {"ref": "JP1", "bar_mm": 4.2, "pads_mm": 1.5, "layer": "F.Cu"}


if __name__ == "__main__":
    sys.exit(mutlib.run("link-bar-past-pads", "blinky2", surgery))

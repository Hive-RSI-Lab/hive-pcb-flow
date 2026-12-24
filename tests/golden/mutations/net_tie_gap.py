"""Mutant: net-tie-gap (blinky2).

FOOTPRINT fault: L1, a printed hairpin (a net tie: net_tie_pad_groups "1, 2")
from /BOOT0 to GND, has a 0.10 mm slot between its two legs on a 2-layer 1 oz
board, where the fab needs 0.127 mm (#1645). Etching can leave the slot
closed, which shorts the turn. The legs are one piece of one footprint's
copper, so neither KiCad's DRC nor the gerber clearance check measures it.
Must be caught by check_net_tie (kind "net_tie_gap", ref L1, on F.Cu).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

U = "4e71e200-0000-4000-8000-0000000000"   # + two digits

COIL = ('\t(footprint "Inductor_Printed:Hairpin_3.6x1.1mm_Slot0.10mm"\n'
        '\t\t(layer "F.Cu")\n'
        f'\t\t(uuid "{U}01")\n'
        '\t\t(at 144 134)\n'
        '\t\t(property "Reference" "L1"\n'
        '\t\t\t(at 0 -1.8 0)\n'
        '\t\t\t(layer "F.SilkS")\n'
        f'\t\t\t(uuid "{U}02")\n'
        '\t\t\t(effects (font (size 1 1) (thickness 0.15)))\n'
        '\t\t)\n'
        '\t\t(property "Value" "hairpin"\n'
        '\t\t\t(at 0 2 0)\n'
        '\t\t\t(layer "F.Fab")\n'
        f'\t\t\t(uuid "{U}03")\n'
        '\t\t\t(effects (font (size 1 1) (thickness 0.15)))\n'
        '\t\t)\n'
        + mutlib.footprint_fields(f"{U}1") +
        '\t\t(attr exclude_from_pos_files exclude_from_bom)\n'
        '\t\t(net_tie_pad_groups "1, 2")\n'
        # two 0.5 mm legs, 0.10 mm apart, joined over x 1.3..1.8
        '\t\t(fp_poly\n'
        '\t\t\t(pts (xy -1.8 -0.55) (xy 1.8 -0.55) (xy 1.8 0.55) (xy -1.8 0.55)'
        ' (xy -1.8 0.05) (xy 1.3 0.05) (xy 1.3 -0.05) (xy -1.8 -0.05))\n'
        '\t\t\t(stroke (width 0) (type solid))\n'
        '\t\t\t(fill yes)\n'
        '\t\t\t(layer "F.Cu")\n'
        f'\t\t\t(uuid "{U}04")\n'
        '\t\t)\n'
        '\t\t(fp_rect\n'
        '\t\t\t(start -2.3 -1.25)\n'
        '\t\t\t(end 2.3 1.25)\n'
        '\t\t\t(stroke (width 0.05) (type solid))\n'
        '\t\t\t(fill no)\n'
        '\t\t\t(layer "F.CrtYd")\n'
        f'\t\t\t(uuid "{U}06")\n'
        '\t\t)\n'
        + "".join(
            f'\t\t(pad "{n}" smd rect\n'
            f'\t\t\t(at -1.6 {y})\n'
            '\t\t\t(size 0.8 0.8)\n'
            '\t\t\t(layers "F.Cu" "F.Mask")\n'
            f'\t\t\t(net "{net}")\n'
            f'\t\t\t(uuid "{U}0{6 + int(n)}")\n'
            '\t\t)\n'
            for n, y, net in (("1", -0.6, "GND"), ("2", 0.6, "/BOOT0")))
        + '\t)\n')


def surgery(text):
    text = mutlib.append_items(text, COIL, "printed hairpin, slot too fine")
    return text, {"ref": "L1", "gap_mm": 0.1, "layer": "F.Cu"}


if __name__ == "__main__":
    sys.exit(mutlib.run("net-tie-gap", "blinky2", surgery))

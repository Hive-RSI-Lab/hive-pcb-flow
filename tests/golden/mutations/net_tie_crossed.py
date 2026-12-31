"""Mutant: net-tie-crossed (blinky2).

ROUTER fault: NT1, a 12 x 2 mm copper bar (a net tie: net_tie_pad_groups
"1, 2") from /BOOT0 to GND, has a /BOOT0 track running along inside the bar
from its own pad to within 2 mm of the GND pad. The two nets join there and not
at pad 1: on hc-power a sense trace did this to its shunt bar, so the amplifier
read 6 % of the drop. DRC lets every net of a tie touch the tie's copper.
Must be caught by check_tie_path (kind "net_tie_crossed", ref NT1, on F.Cu).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

U = "4e71e300-0000-4000-8000-0000000000"   # + two digits

BAR = ('\t(footprint "NetTie:Bar_12x2mm"\n'
       '\t\t(layer "F.Cu")\n'
       f'\t\t(uuid "{U}01")\n'
       '\t\t(at 141 135)\n'
       '\t\t(property "Reference" "NT1"\n'
       '\t\t\t(at 0 -2 0)\n'
       '\t\t\t(layer "F.SilkS")\n'
       f'\t\t\t(uuid "{U}02")\n'
       '\t\t\t(effects (font (size 1 1) (thickness 0.15)))\n'
       '\t\t)\n'
       '\t\t(property "Value" "bar"\n'
       '\t\t\t(at 0 2 0)\n'
       '\t\t\t(layer "F.Fab")\n'
       f'\t\t\t(uuid "{U}03")\n'
       '\t\t\t(effects (font (size 1 1) (thickness 0.15)))\n'
       '\t\t)\n'
       + mutlib.footprint_fields(f"{U}1") +
       '\t\t(attr exclude_from_pos_files exclude_from_bom)\n'
       '\t\t(net_tie_pad_groups "1, 2")\n'
       '\t\t(fp_poly\n'
       '\t\t\t(pts (xy -6 -1) (xy 6 -1) (xy 6 1) (xy -6 1))\n'
       '\t\t\t(stroke (width 0) (type solid))\n'
       '\t\t\t(fill yes)\n'
       '\t\t\t(layer "F.Cu")\n'
       f'\t\t\t(uuid "{U}04")\n'
       '\t\t)\n'
       '\t\t(fp_rect\n'
       '\t\t\t(start -6.25 -1.25)\n'
       '\t\t\t(end 6.25 1.25)\n'
       '\t\t\t(stroke (width 0.05) (type solid))\n'
       '\t\t\t(fill no)\n'
       '\t\t\t(layer "F.CrtYd")\n'
       f'\t\t\t(uuid "{U}06")\n'
       '\t\t)\n'
       + "".join(
           f'\t\t(pad "{n}" smd rect\n'
           f'\t\t\t(at {x} 0)\n'
           '\t\t\t(size 1 1.6)\n'
           '\t\t\t(layers "F.Cu" "F.Mask")\n'
           f'\t\t\t(net "{net}")\n'
           f'\t\t\t(uuid "{U}0{6 + int(n)}")\n'
           '\t\t)\n'
           for n, x, net in (("1", -5.4, "/BOOT0"), ("2", 5.4, "GND")))
       + '\t)\n')

TRACKS = "".join(
    '\t(segment\n'
    f'\t\t(start {x0} {y0})\n\t\t(end {x1} {y1})\n'
    '\t\t(width 0.2)\n\t\t(layer "F.Cu")\n\t\t(net "/BOOT0")\n'
    f'\t\t(uuid "{U}{n}")\n\t)\n'
    for n, x0, y0, x1, y1 in ((21, 135.6, 135, 136.1, 135.5),
                              (22, 136.1, 135.5, 145, 135.5)))


def surgery(text):
    text = mutlib.append_items(text, BAR + TRACKS, "sense trace along its bar")
    return text, {"ref": "NT1", "net": "/BOOT0", "layer": "F.Cu"}


if __name__ == "__main__":
    sys.exit(mutlib.run("net-tie-crossed", "blinky2", surgery))

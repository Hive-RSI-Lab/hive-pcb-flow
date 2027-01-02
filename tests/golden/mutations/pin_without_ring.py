"""Mutant: pin-without-ring (blinky2).

FOOTPRINT fault: J9, a 2-pin header, has pad 2 on no net and set to leave out
its copper on every layer where nothing joins it (remove_unused_layers yes,
keep_end_layers no). The board file still shows a 1.7 mm pad, and the gerbers
ship a bare sleeve with no ring on either side: the pin tears out with the
first pull. KiCad's DRC passes it.
Must be caught by dfm_check (kind "dfm_ring_missing", ref J9).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

U = "4e71e500-0000-4000-8000-0000000000"   # + two digits


def _pad(n: str, y: float, net: str, unused: str) -> str:
    return (f'\t\t(pad "{n}" thru_hole circle\n'
            f'\t\t\t(at 0 {y:g})\n'
            '\t\t\t(size 1.7 1.7)\n'
            '\t\t\t(drill 1)\n'
            '\t\t\t(layers "*.Cu" "*.Mask")\n'
            + unused + net +
            f'\t\t\t(uuid "{U}0{6 + int(n)}")\n'
            '\t\t)\n')


HEADER = ('\t(footprint "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"\n'
          '\t\t(layer "F.Cu")\n'
          f'\t\t(uuid "{U}01")\n'
          '\t\t(at 144 132.7)\n'
          '\t\t(property "Reference" "J9"\n'
          '\t\t\t(at 0 -2 0)\n'
          '\t\t\t(layer "F.SilkS")\n'
          f'\t\t\t(uuid "{U}02")\n'
          '\t\t\t(effects (font (size 1 1) (thickness 0.15)))\n'
          '\t\t)\n'
          '\t\t(property "Value" "SPARE"\n'
          '\t\t\t(at 0 4.5 0)\n'
          '\t\t\t(layer "F.Fab")\n'
          f'\t\t\t(uuid "{U}03")\n'
          '\t\t\t(effects (font (size 1 1) (thickness 0.15)))\n'
          '\t\t)\n'
          + mutlib.footprint_fields(f"{U}1") +
          '\t\t(attr through_hole exclude_from_pos_files exclude_from_bom)\n'
          '\t\t(fp_rect\n'
          '\t\t\t(start -1.3 -1.3)\n'
          '\t\t\t(end 1.3 3.84)\n'
          '\t\t\t(stroke (width 0.05) (type solid))\n'
          '\t\t\t(fill no)\n'
          '\t\t\t(layer "F.CrtYd")\n'
          f'\t\t\t(uuid "{U}06")\n'
          '\t\t)\n'
          + _pad("1", 0, '\t\t\t(net "GND")\n', '\t\t\t(remove_unused_layers no)\n')
          + _pad("2", 2.54, "", '\t\t\t(remove_unused_layers yes)\n\t\t\t(keep_end_layers no)\n')
          + '\t)\n')


def surgery(text):
    text = mutlib.append_items(text, HEADER, "header with a ringless pin")
    return text, {"ref": "J9", "pad": "2", "layers": ["F.Cu", "B.Cu"]}


if __name__ == "__main__":
    sys.exit(mutlib.run("pin-without-ring", "blinky2", surgery))

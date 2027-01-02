"""Mutant: track-barely-joins (blinky2).

ROUTER fault: two test pads of /BOOT0, TP1 and TP2, are joined by one 0.25 mm
track that starts in the middle of TP1 and ends 0.115 mm short of TP2's rim, so
only the tip of its round end lies on TP2: a neck 0.1 mm wide. Etching thins it
or opens it. KiCad's DRC passes it, because the copper touches, and every width
rule reads 0.25 mm.
Must be caught by dfm_check (kind "track_barely_joins", ref TP2, on F.Cu).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

U = "4e71e400-0000-4000-8000-000000000"   # + three digits


def test_pad(ref: str, x: float, k: int) -> str:
    return ('\t(footprint "TestPoint:TestPoint_Pad_1.0x1.0mm"\n'
            '\t\t(layer "F.Cu")\n'
            f'\t\t(uuid "{U}{k}01")\n'
            f'\t\t(at {x:g} 134)\n'
            f'\t\t(property "Reference" "{ref}"\n'
            '\t\t\t(at 0 -1.45 0)\n'
            '\t\t\t(layer "F.SilkS")\n'
            f'\t\t\t(uuid "{U}{k}02")\n'
            '\t\t\t(effects (font (size 1 1) (thickness 0.15)))\n'
            '\t\t)\n'
            '\t\t(property "Value" "BOOT0"\n'
            '\t\t\t(at 0 1.5 0)\n'
            '\t\t\t(layer "F.Fab")\n'
            f'\t\t\t(uuid "{U}{k}03")\n'
            '\t\t\t(effects (font (size 1 1) (thickness 0.15)))\n'
            '\t\t)\n'
            + mutlib.footprint_fields(f"{U}{k}1") +
            '\t\t(attr exclude_from_pos_files exclude_from_bom)\n'
            '\t\t(fp_rect\n'
            '\t\t\t(start -0.75 -0.75)\n'
            '\t\t\t(end 0.75 0.75)\n'
            '\t\t\t(stroke (width 0.05) (type solid))\n'
            '\t\t\t(fill no)\n'
            '\t\t\t(layer "F.CrtYd")\n'
            f'\t\t\t(uuid "{U}{k}04")\n'
            '\t\t)\n'
            '\t\t(pad "1" smd rect\n'
            '\t\t\t(at 0 0)\n'
            '\t\t\t(size 1 1)\n'
            '\t\t\t(layers "F.Cu" "F.Mask")\n'
            '\t\t\t(net "/BOOT0")\n'
            f'\t\t\t(uuid "{U}{k}05")\n'
            '\t\t)\n'
            '\t)\n')


def surgery(text):
    text = mutlib.append_items(
        text, test_pad("TP1", 142.5, 1) + test_pad("TP2", 145.5, 2)
        + mutlib.segment_sexpr((142.5, 134), (144.885, 134), 0.25, "F.Cu",
                               "/BOOT0", f"{U}301"),
        "a track that stops at TP2's rim")
    return text, {"ref": "TP2", "track_mm": 0.25, "neck_mm": 0.1, "layer": "F.Cu"}


if __name__ == "__main__":
    sys.exit(mutlib.run("track-barely-joins", "blinky2", surgery))

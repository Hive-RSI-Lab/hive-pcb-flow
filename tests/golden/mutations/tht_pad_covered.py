"""Mutant: tht-pad-covered (blinky2).

ASSEMBLY fault: J1 pad 2 (GND) keeps its hole and copper on both sides but
loses `*.Mask`, so solder mask covers it top and bottom and the header's lead
can't be soldered. It has no paste aperture, so dfm_pad_tented can't see it,
and KiCad's DRC passes it. Must be caught by dfm_check (kind
"dfm_pad_covered", ref J1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

PAD = '''\t\t(pad "2" thru_hole circle
\t\t\t(at 0 2.54 90)
\t\t\t(size 1.7 1.7)
\t\t\t(drill 1)
\t\t\t(layers "*.Cu"%s)
\t\t\t(remove_unused_layers no)
\t\t\t(net "GND")
\t\t\t(uuid "e8e3eff4-dc36-4f01-9ccb-73104b1816cf")'''


def surgery(text):
    text = mutlib.replace_once(text, PAD % ' "*.Mask"', PAD % "",
                               "J1 pad 2 loses its mask openings")
    return text, {"pad": "J1.2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("tht-pad-covered", "blinky2", surgery))

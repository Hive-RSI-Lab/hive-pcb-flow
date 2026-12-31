"""Mutant: pin-hole-not-plated (blinky2).

FOOTPRINT fault: pin 4 (GND) of header J2 is an np_thru_hole pad with its
1.7 mm copper rings left on, on a pin that only the ground pour feeds (its
short track and via are taken out). No plating joins the two sides. KiCad writes such a
pad with no number and no net, so its DRC passes the board. Must be caught
by check_mounting (kind "pin_hole_not_plated", ref J2). Quiet twins: a peg's
hole with no ring, a one-sided pad (tests/test_check_mounting.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    i, j = mutlib.footprint_block(text, "J2")
    fp = text[i:j]
    k = fp.index('(pad "4" thru_hole')
    pad = mutlib.replace_once(fp[k:], '(pad "4" thru_hole',
                              '(pad "" np_thru_hole', "unplate it")
    pad = mutlib.replace_once(pad, '\t\t\t(net "GND")\n', "", "drop its net")
    text = text[:i] + fp[:k] + pad + text[j:]
    for anchor, opener in (("(end 138.88 111.7)", "\t(segment"),
                           ("(at 138.88 111.7)", "\t(via")):
        text = mutlib.remove_block(text, anchor, opener, "the pin's track")
    return text, {"ref": "J2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("pin-hole-not-plated", "blinky2", surgery))

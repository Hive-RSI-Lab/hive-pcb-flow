"""Mutant: tp-too-close (blinky2).

TEST fault: two bare 1.0 mm test pads, +3V3 and GND, 1.25 mm between their
middles. A meter tip that slips joins the supply to ground, and common spring
probes need 1.27 mm. KiCad's DRC passes it. Must be caught by check_testpoints
(kind "tp_too_close"). Quiet twin: 2.54 mm apart (tests/test_check_testpoints.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
import tp_tented


def surgery(text, apart=1.25):
    a = tp_tented.TP.replace('(layers "F.Cu")', '(layers "F.Cu" "F.Mask")')
    a = a.replace('(net "/NRST")', '(net "+3V3")').replace(
        "5c0de470-0000-4000-8000-0000000000", "a9e7a000-0000-4000-8000-0000008203")
    b = a.replace('"TP1"', '"TP2"').replace("(at 140 124)", f"(at 140 {124 + apart:g})")
    b = b.replace('"+3V3"', '"GND"').replace("-0000008203", "-0000008204")
    return mutlib.append_items(text, a + b, "two test pads"), {"apart_mm": apart}


if __name__ == "__main__":
    sys.exit(mutlib.run("tp-too-close", "blinky2", surgery))

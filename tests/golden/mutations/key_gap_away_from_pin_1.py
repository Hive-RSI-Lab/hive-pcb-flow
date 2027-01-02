"""Mutant: key-gap-away-from-pin-1 (blinky2).

LIBRARY fault: blinky2 gains a 2x05 box header J90 whose printed and Fab walls
have the opening for the cable's key on the side of pins 2 to 10. The part has
it on the side of pin 1, so who solders by the print turns the part half round
and the cable goes in reversed. KiCad's DRC passes it. Must be caught by
dfm_check (kind "key_gap_wrong_side", ref J90). Quiet twin: the opening on pin
1's side (tests/test_dfm_pin_rows.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from header_off_its_line import STEM, header

AT = (145.2, 122.8, 270)
LIB = "Connector_IDC:IDC-Header_2x05_P2.54mm_Vertical"


def surgery(text, away=("F.SilkS", "F.Fab"), lib=LIB):
    """AWAY: the layers whose wall opens away from pin 1's row."""
    x0, x1, mid = -5.1, 15.26, 5.08
    drawn, k = "", 0
    for layer, grow in (("F.SilkS", 0.11), ("F.Fab", 0.0)):
        top, low = -3.18 - grow, 5.72 + grow
        gap, whole = (low, top) if layer in away else (top, low)
        a, b = x0 - grow, x1 + grow
        for p, q in (((a, top), (a, low)), ((b, top), (b, low)),
                     ((a, whole), (b, whole)), ((a, gap), (mid - 2.05, gap)),
                     ((mid + 2.05, gap), (b, gap))):
            drawn += (f"\t\t(fp_line (start {p[0]:g} {p[1]:g}) "
                      f"(end {q[0]:g} {q[1]:g}) (stroke (width 0.12) "
                      f'(type solid)) (layer "{layer}") '
                      f'(uuid "{STEM}{7620 + k // 10}{k % 10}"))\n')
            k += 1
    pins = [(str(2 * c + r + 1), 2.54 * c, 2.54 * r)
            for c in range(5) for r in (0, 1)]
    return (mutlib.append_items(text, header("J90", lib, AT, pins, drawn, 7611),
                                "J90"),
            {"ref": "J90", "at": list(AT[:2])})


if __name__ == "__main__":
    sys.exit(mutlib.run("key-gap-away-from-pin-1", "blinky2", surgery))

"""Mutant: diffpair-uncut-lead (usbbuck4).

Redraws most of the USB pair 0.8 mm wide with a 0.2 mm gap over a keepout that
clears In1's GND, so the run is referenced to In2 and sits near 86 ohm. The
keepout stops 1 mm before the wide wires do at each end, where they are over
In1 at 67 ohm or less. Must be caught by check_diffpair.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

U = [f"aaaa0077-dead-beef-0077-0000000000{i:02d}" for i in range(1, 15)]
WIDE, LEAD = 0.8, 1.0
X0, Y1 = 108.0, 125.4          # where the wide wires start and end
DM = [(106.85, 134.5), (X0, 134.5), (142.75, 134.5), (142.75, Y1),
      (142.75, 116.75)]
DP = [(106.3, 135.15), (106.3, 135.5), (X0, 135.5), (143.75, 135.5),
      (143.75, Y1), (143.75, 125.175), (143.4, 124.825), (143.4, 116.25)]


def surgery(text):
    for a, b in (("106.85 134.5", "142.75 134.5"), ("142.75 134.5", "142.75 116.75"),
                 ("106.3 135.15", "143.4 135.15"), ("143.4 135.15", "143.4 116.25")):
        text = mutlib.remove_block(text, f"(start {a})\n\t\t(end {b})",
                                   "(segment", f"drop {a} to {b}")
    items, k = "", 0
    for net, pts in (("/USB_DM", DM), ("/USB_DP", DP)):
        for a, b in zip(pts, pts[1:]):
            wide = min(a[0], b[0]) >= X0 and min(a[1], b[1]) >= Y1 and a[1] != Y1
            items += mutlib.segment_sexpr(a, b, WIDE if wide else 0.25, "F.Cu",
                                          net, U[k])
            k += 1
    for rect in ((X0 + LEAD, 133.5, 144.75, 136.5), (141.75, Y1 + LEAD, 144.75, 136.5)):
        items += mutlib.keepout_zone_sexpr("In1.Cu", rect, "pair_cut", U[k])
        k += 1
    text = mutlib.append_items(text, items, "wide pair over a short cut")
    return text, {"pair": ["/USB_DP", "/USB_DM"], "uncut_lead_mm": LEAD}


if __name__ == "__main__":
    sys.exit(mutlib.run("diffpair-uncut-lead", "usbbuck4", surgery))

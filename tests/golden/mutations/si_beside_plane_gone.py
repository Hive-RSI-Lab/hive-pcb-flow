"""Mutant: si-beside-plane-gone (usbbuck4).

A 0.5 ns clock and a data track run 18 mm side by side on F.Cu, 0.6 mm apart, over
In1's ground, and pass. Then a pour keepout on In1 takes the ground from under
them: their return is In2, five times deeper, and the data track picks up more
than its budget. No track moved, and DRC sees a legal board. Must be caught by
check_si (si_crosstalk on /LANE_DATA).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (101.0, 108.6)
W, GAP, RUN = 0.2, 0.6, 18.0
U = "aaaa2484-dead-beef-2484-00000000000"


def surgery(text, cut=True):
    x, y = AT
    items = "".join(
        mutlib.segment_sexpr((x, y + i * (W + GAP)), (x + RUN, y + i * (W + GAP)), W,
                             "F.Cu", net, f"{U}{i + 1}")
        for i, net in enumerate(("/LANE_CLK", "/LANE_DATA")))
    if cut:
        items += mutlib.keepout_zone_sexpr(
            "In1.Cu", (x - 1.0, y - 2.0, x + RUN + 1.0, y + 3.0), "no ground here", f"{U}9")
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    cons.setdefault("si", {}).setdefault("nets", {})["/LANE_CLK"] = {
        "class": "osc_clock", "t_rise_ns": 0.5}
    return mutlib.append_items(text, items, "two tracks with the ground cut away"), {
        "sidecars": {"constraints.json": mutlib.dump_json(cons)},
        "target_net": "/LANE_DATA", "beside_mm": RUN}


if __name__ == "__main__":
    sys.exit(mutlib.run("si-beside-plane-gone", "usbbuck4", surgery))

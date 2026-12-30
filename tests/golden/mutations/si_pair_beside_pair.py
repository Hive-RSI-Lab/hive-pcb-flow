"""Mutant: si-pair-beside-pair (usbbuck4).

Two 25.78 Gb/s pairs run 18 mm side by side on F.Cu, 0.2 mm between their near
wires, and constraints.json declares both with their rate. No name rule knows
/LANE_A or /LANE_B, so no other rule looks at them. DRC sees four legal tracks.
Must be caught by check_si (si_pair_crosstalk on /LANE_A_P).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

AT = (101.0, 108.6)
W, GAP = 0.2, 0.2
WIRES = ("/LANE_A_P", "/LANE_A_N", "/LANE_B_P", "/LANE_B_N")


def surgery(text):
    x, y = AT
    items = "".join(
        mutlib.segment_sexpr((x, y + i * (W + GAP)), (x + 18.0, y + i * (W + GAP)), W,
                             "F.Cu", net, f"aaaa2485-dead-beef-2485-00000000000{i}")
        for i, net in enumerate(WIRES, 1))
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    cons["diff_pairs"] = (cons.get("diff_pairs") or []) + [
        {"p": f"/LANE_{k}_P", "n": f"/LANE_{k}_N", "z0_diff_ohm": 100,
         "data_rate_mbps": 25781} for k in "AB"]
    return mutlib.append_items(text, items, "two fast pairs side by side"), {
        "sidecars": {"constraints.json": mutlib.dump_json(cons)},
        "target_net": "/LANE_A_P", "beside_mm": 18.0}


if __name__ == "__main__":
    sys.exit(mutlib.run("si-pair-beside-pair", "usbbuck4", surgery))

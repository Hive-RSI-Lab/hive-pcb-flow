"""Mutant: cap-ground-long-way (usbbuck4).

A chip (U96) and its capacitor (C96) join usbbuck4 in an empty corner. C96's
ground pad goes to the ground pour through a 0.2 mm track that runs 8.5 mm
round to a via 2.5 mm from the pad. The straight line to that via is short and
DRC sees nothing wrong. Must be caught by check_decoupling (kind
"gnd_stub_long", ref C96).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import filter_cap_past_pin as parts
import mutlib

VDD, GND = "/STUB_VDD", "GND"
PARTS = {
    "U96": (126, "IC", [("1", 141, VDD), ("2", 143, GND)]),
    "C96": (128, "100nF", [("1", 141, VDD), ("2", 143, GND)]),
}


def _u(k):
    return f"aaaa0096-dead-beef-0096-{k:012d}"


def surgery(text):
    seg = mutlib.segment_sexpr
    items = seg((126, 141), (128, 141), 0.25, "F.Cu", VDD, _u(1))
    items += (seg((126, 143), (125, 143), 0.25, "F.Cu", GND, _u(2))
              + mutlib.via_sexpr((125, 143), GND, _u(3)))
    way = [(128, 143), (130.5, 143), (130.5, 139.5), (129.5, 139.5), (129.5, 141)]
    for k, (a, b) in enumerate(zip(way, way[1:]), 4):
        items += seg(a, b, 0.2, "F.Cu", GND, _u(k))
    items += mutlib.via_sexpr(way[-1], GND, _u(9))
    dec = mutlib.golden_json("usbbuck4", "decoupling.json")
    dec["associations"].append({"cap": "C96", "ic": "U96", "pin": "1",
                                "rail": VDD, "value": "100nF"})
    return mutlib.append_items(
        text, parts.footprints(PARTS, _u) + items, "long way to ground"), {
        "ref": "C96", "target_pin": "U96.1", "track_mm": 8.5,
        "sidecars": {"decoupling.json": mutlib.dump_json(dec)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("cap-ground-long-way", "usbbuck4", surgery))

"""Mutant: bst-cap-far (usbbuck4).

Moves C12, the AP63203's bootstrap capacitor (U2 pin 6, BST), from 4.3 mm to
11.9 mm from its pin, past L1, and rewires it legally, so DRC stays clean.
decoupling.json doesn't list C12, so check_decoupling measures nothing. Three
built boards have the same fault, at 9, 10 and 19 mm (issue #2124). The
netlist goes beside the board because the pin's name is read from it. Must be
caught by check_pin_caps (kind "pin_cap_far", ref C12).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

NETLIST = mutlib.GOLDEN / "netlist" / "usbbuck4.net"
U = "aaaa2124-dead-beef-2124-00000000000%d"


def surgery(text):
    text = mutlib.edit_footprint(text, "C12", "(at 110 102.2)",
                                 "(at 121.5 102.2)", "move C12")
    for start, what in (("(start 109.225 102.2)", "BST riser"),
                        ("(start 109.225 103.4)", "BST run"),
                        ("(start 112.6 102.2)", "SW stub to C12"),
                        ("(start 112.6 105.5)", "SW riser")):
        text = mutlib.remove_block(text, start, "(segment", what)
    seg = mutlib.segment_sexpr
    text = mutlib.append_items(text, (
        seg((112.6, 105.5), (112.6, 104.1), 0.5, "F.Cu", "/SW", U % 1)
        + seg((111.1375, 103.4), (111.1375, 102.2), 0.25, "F.Cu", "/BST", U % 2)
        + seg((111.1375, 102.2), (120.725, 102.2), 0.25, "F.Cu", "/BST", U % 3)
        + seg((122.275, 102.2), (122.275, 104.1), 0.5, "F.Cu", "/SW", U % 4)
        + seg((122.275, 104.1), (118.5, 104.1), 0.5, "F.Cu", "/SW", U % 5)
    ), "rewire C12")
    return text, {"ref": "C12", "target_pin": "U2.6",
                  "new_at": [121.5, 102.2], "pad_to_pin_mm": 11.9,
                  "sidecars": {"usbbuck4.net":
                               NETLIST.read_text(encoding="utf-8")}}


if __name__ == "__main__":
    sys.exit(mutlib.run("bst-cap-far", "usbbuck4", surgery))

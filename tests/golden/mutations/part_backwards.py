"""Mutant part-backwards - netlist fault, no copper.

A boost converter's output diode is drawn with its cathode on the switch node
and its anode on the output. netlist_audit must raise part_backwards; the
quiet twin has the diode the right way round (tests/test_reversed_parts.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    anode, cathode = ("1", "K"), ("2", "A")
    if not fault:
        anode, cathode = cathode, anode
    return build(
        {"U91": "TPS61040", "D91": "MBR0520", "L91": "10uH", "C91": "1uF",
         "R91": "1M", "R92": "100k", "J91": "Conn_01x02"},
        {"GND": [node("U91", "2", "GND", "power_in"), node("C91", "2", ""),
                 node("R92", "2", ""), node("J91", "2", "Pin_2")]},
        {"+5V_BST": [node("L91", "1", ""),
                     node("U91", "5", "VIN", "power_in")],
         "/BST_SW": [node("L91", "2", ""), node("U91", "1", "SW", "output"),
                     node("D91", *anode)],
         "/BST_OUT": [node("D91", *cathode), node("C91", "1", ""),
                      node("R91", "1", ""), node("J91", "1", "Pin_1")],
         "/BST_FB": [node("R91", "2", ""), node("R92", "1", ""),
                     node("U91", "3", "FB", "input")]})


def surgery(text):
    return text, {
        "ref": "D91",
        "fault": "a boost converter's output diode backwards",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("part-backwards", "usbbuck4", surgery))

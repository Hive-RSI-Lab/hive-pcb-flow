"""Mutant: input-unfused (usbbuck4).

NETLIST fault (#1627): usbbuck4's own netlist gains a bare lithium cell, BT1,
wired through inductor L9 to the switch node and straight to the supply pin of
a TPS61023 boost, U9, with no fuse, PTC, eFuse or cell protection IC. A short
past the cell is fed with tens of amps. ERC and DRC see a rail that is
connected. Must be caught by check_power_path (kind "input_unfused", net
/VCELL, ref BT1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from strap_mtdi_high import NETLIST, _node, _onto

COMPS = (("BT1", "18650 cell"), ("U9", "TPS61023DRLR"), ("L9", "1uH"))
NETS = {"/VCELL": [("BT1", "1", "+"), ("U9", "3", "VIN"), ("L9", "1", "")],
        "/BOOST_SW": [("U9", "5", "SW"), ("L9", "2", "")]}


def netlist():
    text = NETLIST.read_text(encoding="utf-8")
    text = mutlib.replace_once(
        text, "\t(components\n", "\t(components\n" + "".join(
            f'\t\t(comp (ref "{r}") (value "{v}"))\n' for r, v in COMPS),
        "components")
    text = _onto(text, "GND", [_node("U9", "4", "GND"),
                               _node("BT1", "2", "-")])
    return mutlib.replace_once(text, "\t(nets\n", "\t(nets\n" + "".join(
        f'\t\t(net (code "{900 + i}") (name "{n}") '
        + " ".join(_node(*p) for p in pins) + ")\n"
        for i, (n, pins) in enumerate(NETS.items())), "nets")


def surgery(text):
    return text, {"ref": "BT1", "net": "/VCELL", "reaches": "U9",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("input-unfused", "usbbuck4", surgery))

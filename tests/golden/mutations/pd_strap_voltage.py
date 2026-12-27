"""Mutant: pd-strap-voltage (usbbuck4).

NETLIST fault (#1639 item 14): usbbuck4's netlist gains a HUSB238 USB-PD
sink, U9, on a rail named VBUS_12V, with nothing on VSET. An open VSET asks a
charger for 20 V, and 12 V takes 10k to ground. ERC sees an open analog
input. Must be caught by check_straps (kind "pd_strap_voltage", ref U9).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from strap_mtdi_high import NETLIST, _node, _onto


def netlist():
    text = NETLIST.read_text(encoding="utf-8")
    text = mutlib.replace_once(
        text, "\t(components\n", "\t(components\n"
        '\t\t(comp (ref "U9") (value "HUSB238_002DD"))\n', "components")
    text = _onto(text, "GND", [_node("U9", "11", "GND")])
    nets = {"/VBUS_12V": ("U9", "1", "VIN"),
            "unconnected-(U9-VSET-Pad8)": ("U9", "8", "VSET")}
    return mutlib.replace_once(text, "\t(nets\n", "\t(nets\n" + "".join(
        f'\t\t(net (code "{900 + i}") (name "{n}") {_node(*p)})\n'
        for i, (n, p) in enumerate(nets.items())), "nets")


def surgery(text):
    return text, {"ref": "U9", "strap": "VSET open",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("pd-strap-voltage", "usbbuck4", surgery))

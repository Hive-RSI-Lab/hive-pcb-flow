"""Mutant: debug-vtref-open (usbbuck4).

NETLIST fault (#1626): a TC2030 debug connector J96 whose SWDIO and SWCLK
reach a 3.3 V STM32, U96, and whose supply pin is left open. Most probes read
no target voltage there and won't connect. ERC sees a passive pin marked
unconnected. Must be caught by check_pinouts (kind "debug_vtref_open", ref
J96).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
import pinout_nets as pn


def netlist():
    return pn.build(
        {"U96": "STM32G030C8T6", "J96": "TC2030-IDC"},
        {"+3V3": [pn.node("U96", "1", "VDD", "power_in")],
         "GND": [pn.node("U96", "2", "VSS", "power_in"), pn.node("J96", "5")]},
        {"unconnected-(J96-Pad1)": [pn.node("J96", "1")],
         "/DBG_SWDIO": [pn.node("J96", "2"),
                     pn.node("U96", "34", "PA13", "bidirectional")],
         "/DBG_SWCLK": [pn.node("J96", "4"),
                      pn.node("U96", "37", "PA14", "bidirectional")]})


def surgery(text):
    return text, {"ref": "J96", "want": "+3V3",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("debug-vtref-open", "usbbuck4", surgery))

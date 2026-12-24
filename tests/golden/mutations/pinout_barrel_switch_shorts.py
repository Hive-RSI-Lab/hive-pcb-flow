"""Mutant: pinout-barrel-switch-shorts (usbbuck4).

NETLIST fault: usbbuck4 gains an HRO DC-005-20A barrel jack, J92, with the
supply on its centre pin and on pin 3 too, as if pin 3 were a second supply
contact. Pin 3 is the switch: it rests on the grounded sleeve until a plug
lifts it off, so a board powered any other way has its supply shorted to
ground through the empty jack. ERC sees passive pins on two nets. Must be
caught by check_pinouts (kind "jack_contacts_joined", ref J92).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
import pinout_nets as pn


def netlist():
    return pn.build(
        {"J92": "DC-005-20A", "U92": "AP63205"},
        {"GND": [pn.node("J92", "2"),
                 pn.node("U92", "2", "GND", "power_in")]},
        {"/JACK_IN": [pn.node("J92", "1"), pn.node("J92", "3"),
                      pn.node("U92", "1", "VIN", "power_in")]})


def surgery(text):
    return text, {"ref": "J92", "swap": "switch contact on the supply",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("pinout-barrel-switch-shorts", "usbbuck4", surgery))

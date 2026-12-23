"""Mutant: pinout-barrel-switch-contact (usbbuck4).

NETLIST fault (the hit: a test rig's 12 V input). usbbuck4's own netlist
gains an HRO DC-005-20A barrel jack, J92, with ground on the centre pin, the
sleeve unwired and the supply on pin 3, the switch contact. Pin 3 rests on
the sleeve only while no plug is in, so the board never gets power through
the jack. ERC sees a connector on two nets and a pin marked no-connect. Must
be caught by check_pinouts (kind "jack_contact_open", ref J92).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
import pinout_nets as pn


def netlist():
    return pn.build(
        {"J92": "DC-005-20A", "U92": "AP63205"},
        {"GND": [pn.node("J92", "1"), pn.node("U92", "2", "GND", "power_in")]},
        {"/JACK_IN": [pn.node("J92", "3"),
                      pn.node("U92", "1", "VIN", "power_in")],
         "unconnected-(J92-Pad2)": [pn.node("J92", "2")]})


def surgery(text):
    return text, {"ref": "J92", "swap": "supply on the switch contact, "
                  "sleeve unwired",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("pinout-barrel-switch-contact", "usbbuck4", surgery))

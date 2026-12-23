"""Mutant: pinout-barrel-unread (usbbuck4).

NETLIST fault: usbbuck4 gains a barrel jack, J94, whose part has no row in
connector_pinouts.yaml and no stock footprint. Its supply is on pin 2, and
nothing on file says whether that pad is the centre, the sleeve or the
switch, so its wiring goes unchecked. Must be caught by check_pinouts (kind
"pinout_unknown", ref J94), which asks for the drawing to be read.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
import pinout_nets as pn


def netlist():
    return pn.build(
        {"J94": "DC jack 5.5x2.1", "U94": "AP63205"},
        {"GND": [pn.node("J94", "1"),
                 pn.node("U94", "2", "GND", "power_in")]},
        {"/JACK_IN": [pn.node("J94", "2"),
                      pn.node("U94", "1", "VIN", "power_in")],
         "unconnected-(J94-Pad3)": [pn.node("J94", "3")]})


def surgery(text):
    return text, {"ref": "J94", "swap": "a jack nobody read the drawing of",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("pinout-barrel-unread", "usbbuck4", surgery))

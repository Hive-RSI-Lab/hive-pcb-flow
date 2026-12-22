"""Mutant: pinout-connector-unrated (usbbuck4).

NETLIST and SIDECAR fault: usbbuck4 gains a two-pin supply plug, J93, on a
net constraints.json asks 2 A of, and nothing on file says what one of its
contacts may carry. A plug too small for the board heats at the contact, and
no check could say so. Must be caught by check_pinouts (kind
"connector_unrated", ref J93), which asks for the maker's figure.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
import pinout_nets as pn

AMPS = 2.0      # the least it asks a rating for


def netlist():
    return pn.build(
        {"J93": "SUPPLY_IN", "U93": "AP63205"},
        {"GND": [pn.node("J93", "2"),
                 pn.node("U93", "2", "GND", "power_in")]},
        {"/JACK_IN": [pn.node("J93", "1"),
                      pn.node("U93", "1", "VIN", "power_in")]})


def constraints():
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    cons["power"].append({"net": "/JACK_IN", "current_a": AMPS})
    return mutlib.dump_json(cons)


def surgery(text):
    return text, {"ref": "J93", "net": "/JACK_IN", "current_a": AMPS,
                  "sidecars": {"usbbuck4.net": netlist(),
                               "constraints.json": constraints()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("pinout-connector-unrated", "usbbuck4", surgery))

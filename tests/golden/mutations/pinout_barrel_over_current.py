"""Mutant: pinout-barrel-over-current (usbbuck4).

NETLIST and SIDECAR fault (the hit: a test rig whose 6.5 A input came in
through a 0.5 A barrel jack). usbbuck4 gains an HRO DC-005-20A jack, J92,
wired as its drawing says (centre pin to the supply, sleeve and switch to
ground), and constraints.json asks 0.6 A of its net. The "20A" in the part
number is a 2.0 mm pin; the maker rates the jack 0.5 A. The wiring is right
and no copper changes, so ERC and DRC have nothing to say. Must be caught by
check_pinouts (kind "connector_over_current", ref J92).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
import pinout_nets as pn

AMPS = 0.6      # a little over the rating, so a slack check misses it


def netlist():
    return pn.build(
        {"J92": "DC-005-20A", "U92": "AP63205"},
        {"GND": [pn.node("J92", "2"), pn.node("J92", "3"),
                 pn.node("U92", "2", "GND", "power_in")]},
        {"/JACK_IN": [pn.node("J92", "1"),
                      pn.node("U92", "1", "VIN", "power_in")]})


def constraints():
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    cons["power"].append({"net": "/JACK_IN", "current_a": AMPS})
    return mutlib.dump_json(cons)


def surgery(text):
    return text, {"ref": "J92", "net": "/JACK_IN", "current_a": AMPS,
                  "sidecars": {"usbbuck4.net": netlist(),
                               "constraints.json": constraints()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("pinout-barrel-over-current", "usbbuck4", surgery))

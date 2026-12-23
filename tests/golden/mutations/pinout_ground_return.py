"""Mutant: pinout-ground-return (usbbuck4).

NETLIST and SIDECAR fault: usbbuck4 gains a three-way supply plug, J91, with
one contact each for a 12 V and a 5 V supply and one for ground, and
constraints.json rates a contact 5 A and asks 3 A of each supply. Each supply
contact is fine; the ground contact carries both back, 6 A. Must be caught by
check_pinouts (kind "connector_over_current", ref J91, net GND).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
import pinout_nets as pn

AMPS = 3.0
RATED = 5.0


def netlist():
    return pn.build(
        {"J91": "SUPPLY_IN", "U91": "AP63205", "U90": "AP63205"},
        {"GND": [pn.node("J91", "3"),
                 pn.node("U90", "2", "GND", "power_in"),
                 pn.node("U91", "2", "GND", "power_in")]},
        {"/PLUG_12V": [pn.node("J91", "1"),
                       pn.node("U91", "1", "VIN", "power_in")],
         "/PLUG_5V": [pn.node("J91", "2"),
                      pn.node("U90", "1", "VIN", "power_in")]})


def constraints():
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    cons["power"] += [{"net": "/PLUG_12V", "current_a": AMPS,
                       "loads": {"U91": AMPS}},
                      {"net": "/PLUG_5V", "current_a": AMPS,
                       "loads": {"U90": AMPS}}]
    cons.setdefault("pinouts", []).append(
        {"ref": "J91", "rated_a": RATED, "source": "maker's drawing"})
    return mutlib.dump_json(cons)


def surgery(text):
    return text, {"ref": "J91", "net": "GND", "current_a": 2 * AMPS,
                  "sidecars": {"usbbuck4.net": netlist(),
                               "constraints.json": constraints()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("pinout-ground-return", "usbbuck4", surgery))

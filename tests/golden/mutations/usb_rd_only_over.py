"""Mutant usb-rd-only-over - netlist and constraints fault, no copper (#1662).

J99 is a USB-C socket with only its two 5.1k resistors, and constraints give
its supply 2 A. A port may offer 0.5 or 0.9 A, and nothing reads which.
netlist_audit's vbus_over must be raised as a warning; the quiet twin asks
for 0.8 A (tests/test_dac_and_bus.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402

POWER = [{"net": "/VBUS_C", "current_a": 2.0}]


def netlist(fault=True):
    return build(
        {"J99": "USB_C_Receptacle_USB2.0_16P", "U91": "TPS54302",
         "R91": "5.1k", "R92": "5.1k"},
        {"GND": [node("J99", "A1", "GND"), node("R91", "2", ""),
                 node("R92", "2", ""), node("U91", "1", "GND", "power_in")]},
        {"/VBUS_C": [node("J99", "A4", "VBUS"),
                     node("U91", "3", "VIN", "power_in")],
         "/CC1_C": [node("J99", "A5", "CC1"), node("R91", "1", "")],
         "/CC2_C": [node("J99", "B5", "CC2"), node("R92", "1", "")]})


def surgery(text):
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    cons["power"] = [*cons.get("power", []), *POWER]
    return text, {
        "ref": "J99",
        "fault": "a USB-C sink with only its CC resistors is given 2 A",
        "sidecars": {"usbbuck4.net": netlist(),
                     "constraints.json": mutlib.dump_json(cons)},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("usb-rd-only-over", "usbbuck4", surgery))

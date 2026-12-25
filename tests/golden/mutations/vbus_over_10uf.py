"""Mutant vbus-over-10uf - netlist fault, no copper.

A second USB-C sink port has 100 uF straight on VBUS, ten times what USB 2.0
lets a device put there. netlist_audit must raise vbus_bulk_cap; the quiet
twin has 4.7 uF (tests/test_prelayout_rules.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    return build(
        {"J91": "USB_C_Receptacle_USB2.0_16P", "R91": "5.1k", "R92": "5.1k",
         "C91": "100uF" if fault else "4.7uF", "U91": "AP2112K-3.3",
         "C92": "1uF"},
        {"GND": [node("J91", "A1", "GND"), node("R91", "2", ""),
                 node("R92", "2", ""), node("C91", "2", ""),
                 node("C92", "2", ""), node("U91", "2", "GND", "power_in")]},
        {"/VBUS_AUX": [node("J91", "A4", "VBUS"), node("J91", "B9", "VBUS"),
                       node("C91", "1", ""),
                       node("U91", "1", "VIN", "power_in"),
                       node("U91", "3", "EN", "input")],
         "/AUX_CC1": [node("J91", "A5", "CC1", "bidirectional"),
                      node("R91", "1", "")],
         "/AUX_CC2": [node("J91", "B5", "CC2", "bidirectional"),
                      node("R92", "1", "")],
         "+3V3_AUX": [node("U91", "5", "VOUT", "power_out"),
                      node("C92", "1", "")]})


def surgery(text):
    return text, {
        "ref": "J91",
        "fault": "100 uF straight on a USB device port's VBUS",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("vbus-over-10uf", "usbbuck4", surgery))

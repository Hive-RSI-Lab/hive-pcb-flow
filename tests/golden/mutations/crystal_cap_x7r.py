"""Mutant crystal-cap-x7r - netlist fault, no copper (#1639).

A crystal's load capacitor is X7R, which drifts with temperature and age.
netlist_audit's tuning_cap_dielectric must be raised; the quiet twin is C0G (tests/test_signal_pins.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    return build(
        {"U91": "ATmega328P", "Y91": "16MHz",
         "C91": "18pF X7R" if fault else "18pF C0G", "C92": "18pF C0G"},
        {"GND": [node("U91", "8", "GND", "power_in"), node("C91", "2", ""),
                 node("C92", "2", "")]},
        {"/XTAL1": [node("U91", "9", "XTAL1", "input"), node("Y91", "1", ""),
                    node("C91", "1", "")],
         "/XTAL2": [node("U91", "10", "XTAL2", "output"),
                    node("Y91", "2", ""), node("C92", "1", "")]})


def surgery(text):
    return text, {
        "ref": "C91",
        "fault": "a crystal's load capacitor is X7R",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("crystal-cap-x7r", "usbbuck4", surgery))

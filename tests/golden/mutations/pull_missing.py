"""Mutant pull-missing - netlist fault, no copper.

A regulator's open-drain power-good output goes to an MCU with no pull-up.
netlist_audit must raise pull_missing; the quiet twin has the resistor
(tests/test_missing_pull.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    good = [node("U92", "6", "PG", "output"),
            node("U91", "4", "PC14", "bidirectional")]
    rail = [node("U91", "1", "VDD", "power_in"), node("C91", "1", "")]
    parts = {"U91": "STM32L151C8", "U92": "LMR38010", "C91": "100nF"}
    if not fault:
        parts["R91"] = "22k"
        good.append(node("R91", "2", ""))
        rail.append(node("R91", "1", ""))
    return build(
        parts,
        {"GND": [node("U91", "8", "VSS", "power_in"),
                 node("U92", "1", "GND", "power_in"), node("C91", "2", "")]},
        {"+3V3_MCU": rail, "/PG_BUCK": good})


def surgery(text):
    return text, {
        "ref": "U92",
        "fault": "a power-good output with no pull-up",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("pull-missing", "usbbuck4", surgery))

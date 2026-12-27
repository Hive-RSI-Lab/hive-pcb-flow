"""Mutant irq-line-floating - netlist fault, no copper (#1639).

A fuel gauge's open-drain ALERT line runs to a microcontroller with no
pull-up. netlist_audit's irq_line_floating must be raised; the quiet twin has 10k to 3.3 V (tests/test_signal_pins.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    up = [] if fault else [node("R91", "1", "")]
    return build(
        {"U91": "ATmega328P", "U92": "MAX17048", "R91": "10k"},
        {"GND": [node("U91", "8", "GND", "power_in"),
                 node("U92", "4", "GND", "power_in")],
         "+3V3": [node("U91", "7", "VCC", "power_in"),
                  node("R91", "2", "")]},
        {"/GAUGE_ALERT": [node("U92", "5", "~{ALRT}", "open_collector"),
                          node("U91", "4", "PD2", "bidirectional"), *up]})


def surgery(text):
    return text, {
        "ref": "U92",
        "fault": "an open-drain ALERT line runs to a microcontroller with no pull-up",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("irq-line-floating", "usbbuck4", surgery))

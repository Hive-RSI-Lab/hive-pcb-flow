"""Mutant enable-held-off - netlist fault, no copper.

An ESP32 module's EN has its pull-up drawn to ground, with a reset button and
a capacitor on the line, so the module never starts. netlist_audit must raise
enable_held_off; the quiet twin has the resistor on the supply
(tests/test_signal_domains.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    ground = [node("U91", "1", "GND", "power_in"), node("C91", "2", ""),
              node("C92", "2", ""), node("SW91", "2", "2")]
    rail = [node("U91", "2", "3V3", "power_in"), node("C91", "1", "")]
    (ground if fault else rail).append(node("R91", "2", ""))
    return build(
        {"U91": "ESP32-S3-WROOM-1", "R91": "10k", "C91": "10uF",
         "C92": "1uF", "SW91": "SW_Push"},
        {"GND": ground},
        {"+3V3_ESP": rail,
         "/ESP_EN": [node("U91", "3", "EN", "input"), node("R91", "1", ""),
                     node("C92", "1", ""), node("SW91", "1", "1")]})


def surgery(text):
    return text, {
        "ref": "U91",
        "fault": "an enable pin's only pull goes to ground",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("enable-held-off", "usbbuck4", surgery))

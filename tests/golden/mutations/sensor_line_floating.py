"""Mutant sensor-line-floating - netlist fault, no copper.

An encoder's line comes in on a connector, through a series resistor, with no
pull-up. netlist_audit must raise offboard_input_floating; the quiet twin has
10 kohm to the supply (tests/test_part_wiring.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    pull = [] if fault else [node("R92", "1", "")]
    return build(
        {"U91": "SN74LVC1G17", "J91": "Conn_01x02", "R91": "100",
         "R92": "10k"},
        {"GND": [node("U91", "3", "GND", "power_in"), node("J91", "2", "")]},
        {"+3V3_AFE": [node("U91", "5", "VCC", "power_in"),
                      node("R92", "2", "")],
         "/ENC1_A": [node("J91", "1", ""), node("R91", "1", ""), *pull],
         "/ENC1_A_IN": [node("R91", "2", ""),
                        node("U91", "2", "A", "input")]})


def surgery(text):
    return text, {
        "ref": "U91",
        "fault": "an encoder line from a connector has no pull-up",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("sensor-line-floating", "usbbuck4", surgery))

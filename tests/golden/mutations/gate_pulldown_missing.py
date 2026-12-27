"""Mutant gate-pulldown-missing - netlist fault, no copper (#1639).

A TC4427 gate driver sets a transistor's gate through 10 ohms and no
resistor runs from the gate to the source, so the gate floats while the driver
has no supply. netlist_audit's gate_pulldown_missing must be raised; the quiet twin has 10k there (tests/test_signal_pins.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    held = [] if fault else [node("R92", "1", "")]
    return build(
        {"U91": "TC4427", "Q91": "AO3400A", "R91": "10", "R92": "10k",
         "J91": "Conn_01x02"},
        {"GND": [node("U91", "3", "GND", "power_in"),
                 node("Q91", "2", "S"), node("R92", "2", "")],
         "+3V3": [node("U91", "6", "VDD", "power_in"),
                  node("J91", "1", "Pin_1")]},
        {"/DRV_OUT": [node("U91", "7", "OUTA", "output"),
                      node("R91", "1", "")],
         "/FET_G": [node("R91", "2", ""), node("Q91", "1", "G", "input"),
                    *held],
         "/LOAD_K": [node("Q91", "3", "D"), node("J91", "2", "Pin_2")]})


def surgery(text):
    return text, {
        "ref": "Q91",
        "fault": "a gate driver sets a transistor's gate with no resistor to its source",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("gate-pulldown-missing", "usbbuck4", surgery))

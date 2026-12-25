"""Mutant transistor-pins-swapped - netlist fault, no copper.

A 2N7002 that should switch an LED to ground has its gate and source
exchanged: the gate is on ground and the drive is on the source.
netlist_audit must raise transistor_pins_swapped; the quiet twin has the two
the right way round (tests/test_transistor_pins.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    gate, source = ("2", "S"), ("1", "G")
    if not fault:
        gate, source = source, gate
    return build(
        {"D91": "LED red", "Q91": "2N7002", "R91": "100k", "R92": "1k",
         "J91": "Conn_01x02"},
        {"GND": [node("Q91", *source), node("R91", "2", "")]},
        {"+12V": [node("R92", "1", ""), node("J91", "1", "Pin_1")],
         "/LED_A": [node("R92", "2", ""), node("D91", "2", "A")],
         "/LED_K": [node("D91", "1", "K"), node("Q91", "3", "D")],
         "/LED_ON": [node("Q91", *gate), node("R91", "1", ""),
                     node("J91", "2", "Pin_2")]})


def surgery(text):
    return text, {
        "ref": "Q91",
        "fault": "a MOSFET's gate and source exchanged",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("transistor-pins-swapped", "usbbuck4", surgery))

"""Mutant analog-in-on-bus - netlist fault, no copper (#1662).

The ADC U91's negative input INM was given the label of its own SPI data
line. Every net is legal, so ERC and DRC pass. netlist_audit's
analog_input_on_digital_net must be raised; the quiet twin has INM on the
signal (tests/test_dac_and_bus.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    new = {"/ADC_DATA": [node("U91", "14", "SDATA"),
                         node("J99", "1", "DATA")],
           "/AIN_P": [node("U91", "15", "INP", "input"),
                      node("R91", "1", "")],
           "/AIN_N": [node("R92", "1", ""), node("R91", "2", "")]}
    new["/ADC_DATA" if fault else "/AIN_N"].append(
        node("U91", "16", "INM", "input"))
    return build({"U91": "ADS4142IRGZR", "R91": "49.9", "R92": "49.9",
                  "J99": "Conn_01x02"},
                 {"GND": [node("U91", "1", "GND", "power_in"),
                          node("R92", "2", ""), node("J99", "2", "GND")]},
                 new)


def surgery(text):
    return text, {"ref": "U91", "fault": "an ADC's negative input is on its "
                  "SPI data line", "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("analog-in-on-bus", "usbbuck4", surgery))

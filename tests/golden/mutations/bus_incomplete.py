"""Mutant bus-incomplete - netlist fault, no copper.

A temperature sensor's SCL pin is left off an I2C bus that two other chips
are on. netlist_audit must raise bus_incomplete; the quiet twin has the pin
on the bus (tests/test_bus_lines.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    scl = [node("U91", "1", "PB6", "bidirectional"),
           node("U92", "6", "SCL", "input"), node("R91", "2", "")]
    pin = node("U93", "2", "SCL", "input")
    nets = {"/SENS_SDA": [node("U91", "2", "PB7", "bidirectional"),
                          node("U92", "5", "SDA", "bidirectional"),
                          node("U93", "1", "SDA", "bidirectional"),
                          node("R92", "2", "")],
            "/SENS_SCL": scl if fault else [*scl, pin]}
    if fault:
        nets["unconnected-(U93-SCL-Pad2)"] = [pin]
    return build(
        {"U91": "STM32G031", "U92": "M24C64", "U93": "TMP102",
         "R91": "4.7k", "R92": "4.7k"},
        {"GND": [node("U91", "3", "VSS", "power_in"),
                 node("U92", "4", "VSS", "power_in"),
                 node("U93", "3", "GND", "power_in")]},
        {"+3V3_SENS": [node("U91", "4", "VDD", "power_in"),
                       node("U92", "8", "VCC", "power_in"),
                       node("U93", "4", "V+", "power_in"),
                       node("R91", "1", ""), node("R92", "1", "")],
         **nets})


def surgery(text):
    return text, {
        "ref": "U93",
        "fault": "a sensor's SCL pin left off the bus",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("bus-incomplete", "usbbuck4", surgery))

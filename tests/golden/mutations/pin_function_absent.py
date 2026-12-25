"""Mutant pin-function-absent - netlist fault, no copper.

An STM32G431's I2C clock is drawn on PA5, which has no I2C alternate function
(PA15, PB8 or PA13 do), so the sensor on the bus can't be reached by the
peripheral. netlist_audit must raise mcu_pin_function; the quiet twin has the
clock on PA15 (tests/test_prelayout_rules.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    pin, port = ("11", "PA5") if fault else ("38", "PA15")
    return build(
        {"U91": "STM32G431CBTx", "U92": "TMP117", "R91": "4.7k",
         "R92": "4.7k"},
        {"+3V3": [node("R91", "2", ""), node("R92", "2", ""),
                  node("U92", "5", "V+", "power_in"),
                  node("U91", "1", "VBAT", "power_in")],
         "GND": [node("U92", "2", "GND", "power_in"),
                 node("U91", "23", "VSS", "power_in")]},
        {"/SENS_SCL": [node("U91", pin, port, "bidirectional"),
                       node("U92", "1", "SCL", "input"),
                       node("R91", "1", "")],
         "/SENS_SDA": [node("U91", "45", "PB7", "bidirectional"),
                       node("U92", "6", "SDA", "bidirectional"),
                       node("R92", "1", "")]})


def surgery(text):
    return text, {
        "ref": "U91",
        "fault": "the I2C clock is on PA5, which has no I2C function",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("pin-function-absent", "usbbuck4", surgery))

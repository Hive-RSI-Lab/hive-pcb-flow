"""Mutant periph-split - netlist fault, no copper (#1639).

An STM32G431's I2C clock is on PA15 (I2C1) and its data on PA8 (I2C2),
so no one block drives the bus. netlist_audit's mcu_periph_split must be raised; the quiet twin has the
data on PB7 (I2C1) (tests/test_signal_pins.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    pin, port = ("30", "PA8") if fault else ("45", "PB7")
    return build(
        {"U91": "STM32G431CBTx", "U92": "TMP117", "R91": "4.7k",
         "R92": "4.7k"},
        {"+3V3": [node("R91", "2", ""), node("R92", "2", ""),
                  node("U92", "5", "V+", "power_in"),
                  node("U91", "1", "VBAT", "power_in")],
         "GND": [node("U92", "2", "GND", "power_in"),
                 node("U91", "23", "VSS", "power_in")]},
        {"/SENS_SCL": [node("U91", "39", "PA15", "bidirectional"),
                       node("U92", "1", "SCL", "input"), node("R91", "1", "")],
         "/SENS_SDA": [node("U91", pin, port, "bidirectional"),
                       node("U92", "6", "SDA", "bidirectional"),
                       node("R92", "1", "")]})


def surgery(text):
    return text, {
        "ref": "U91",
        "fault": "an STM32's I2C clock and data are on pins of two different blocks",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("periph-split", "usbbuck4", surgery))

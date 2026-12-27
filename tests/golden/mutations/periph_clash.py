"""Mutant periph-clash - netlist fault, no copper (#1639).

An STM32G431's GPS and radio are on PA9/PA10 and PB6/PB7. Both pairs are
USART1 only, so the two can't run at once. netlist_audit's mcu_periph_clash must be raised; the quiet
twin has the radio on PA2 and PA3 (USART2) (tests/test_signal_pins.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    tx, rx = (("44", "PB6"), ("45", "PB7")) if fault else (
        ("10", "PA2"), ("11", "PA3"))
    return build(
        {"U91": "STM32G431CBTx", "J91": "Conn_01x02", "J92": "Conn_01x02"},
        {"GND": [node("U91", "23", "VSS", "power_in")],
         "+3V3": [node("U91", "1", "VBAT", "power_in")]},
        {"/GPS_TX": [node("U91", "31", "PA9", "bidirectional"),
                     node("J91", "1", "Pin_1")],
         "/GPS_RX": [node("U91", "32", "PA10", "bidirectional"),
                     node("J91", "2", "Pin_2")],
         "/RADIO_TX": [node("U91", *tx, "bidirectional"),
                       node("J92", "1", "Pin_1")],
         "/RADIO_RX": [node("U91", *rx, "bidirectional"),
                       node("J92", "2", "Pin_2")]})


def surgery(text):
    return text, {
        "ref": "U91",
        "fault": "two serial links are on pins that only USART1 reaches",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("periph-clash", "usbbuck4", surgery))

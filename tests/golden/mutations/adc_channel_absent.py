"""Mutant adc-channel-absent - netlist fault, no copper (#1639).

A battery divider's middle is on an STM32G431's PB3, which has no ADC
channel. netlist_audit's mcu_adc_channel must be raised; the quiet twin has it on PA0 (tests/test_signal_pins.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    pin, port = ("40", "PB3") if fault else ("8", "PA0")
    return build(
        {"U91": "STM32G431CBTx", "R91": "100k", "R92": "100k"},
        {"GND": [node("U91", "23", "VSS", "power_in"), node("R92", "2", "")],
         "+3V3": [node("U91", "1", "VBAT", "power_in"), node("R91", "1", "")]},
        {"/VBAT_SENSE": [node("U91", pin, port, "bidirectional"),
                         node("R91", "2", ""), node("R92", "1", "")]})


def surgery(text):
    return text, {
        "ref": "U91",
        "fault": "a battery divider is on an STM32 pin with no ADC channel",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("adc-channel-absent", "usbbuck4", surgery))

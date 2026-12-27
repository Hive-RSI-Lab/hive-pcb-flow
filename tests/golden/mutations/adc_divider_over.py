"""Mutant adc-divider-over - netlist fault, no copper (#1639).

A 12 V supply is divided by 2 into an STM32G431's PA0, 6 V into a 3.3 V ADC.
netlist_audit's adc_divider_range must be raised; the quiet twin divides by
5.7 (tests/test_analog_range.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    return build(
        {"U91": "STM32G431CBTx", "R91": "47k" if not fault else "10k",
         "R92": "10k"},
        {"GND": [node("U91", "23", "VSS", "power_in"), node("R92", "2", "")],
         "+3V3": [node("U91", "1", "VDD", "power_in")]},
        {"+12V_AUX": [node("R91", "1", "")],
         "/V12_SENSE": [node("U91", "8", "PA0", "bidirectional"),
                        node("R91", "2", ""), node("R92", "1", "")]})


def surgery(text):
    return text, {
        "ref": "U91",
        "fault": "a divider puts 6 V on a 3.3 V ADC pin",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("adc-divider-over", "usbbuck4", surgery))

"""Mutant debug-access-missing - netlist fault, no copper (#1639).

An STM32's SWDIO and SWCLK go nowhere, so no debugger can attach.
netlist_audit's debug_access_missing must be raised; the quiet twin has both on a test point (tests/test_signal_pins.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    ends = [[], []] if fault else [[node("TP91", "1", "1")],
                                   [node("TP92", "1", "1")]]
    names = ("unconnected-(U91-PA13-Pad37)", "unconnected-(U91-PA14-Pad38)"
             ) if fault else ("/AUX_SWDIO", "/AUX_SWCLK")
    return build(
        {"U91": "STM32G431CBTx", "TP91": "TestPoint", "TP92": "TestPoint"},
        {"GND": [node("U91", "23", "VSS", "power_in")],
         "+3V3": [node("U91", "1", "VBAT", "power_in")]},
        {names[0]: [node("U91", "37", "PA13", "bidirectional"), *ends[0]],
         names[1]: [node("U91", "38", "PA14", "bidirectional"), *ends[1]]})


def surgery(text):
    return text, {
        "ref": "U91",
        "fault": "an STM32's SWDIO and SWCLK reach no connector or test point",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("debug-access-missing", "usbbuck4", surgery))

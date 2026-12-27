"""Mutant reset-cap-missing - netlist fault, no copper.

An STM32's reset pin runs to a debug connector with no capacitor to ground.
netlist_audit must raise reset_cap_missing; the quiet twin has 100 nF there
(tests/test_part_wiring.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    pins = {f"/P{i}": [node("U91", str(i), f"PA{i}", "bidirectional")]
            for i in range(10, 16)}
    return build(
        {"U91": "STM32G431KBT6", "J91": "Conn_01x02",
         "C91": "100pF" if fault else "100nF"},
        {"GND": [node("U91", "2", "VSS", "power_in"), node("J91", "2", ""),
                 node("C91", "2", "")]},
        {"+3V3_AFE": [node("U91", "1", "VDD", "power_in")],
         "/MCU_NRST": [node("U91", "4", "PG10-NRST", "input"),
                   node("J91", "1", ""), node("C91", "1", "")], **pins})


def surgery(text):
    return text, {
        "ref": "U91",
        "fault": "a microcontroller's reset pin has only 100 pF to ground",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("reset-cap-missing", "usbbuck4", surgery))

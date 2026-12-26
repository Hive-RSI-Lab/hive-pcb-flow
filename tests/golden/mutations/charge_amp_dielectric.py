"""Mutant charge-amp-dielectric - netlist fault, no copper.

A charge amplifier's input coupling capacitor is Y5P, a piezoelectric
ceramic. netlist_audit must raise charge_amp_dielectric; the quiet twin has a
C0G part there (tests/test_charge_amp.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    return build(
        {"U91": "OPA657", "J91": "Conn_01x02", "R91": "100M",
         "C91": "1nF 3kV Y5P" if fault else "1nF 3kV C0G", "C92": "1pF C0G"},
        {"GND": [node("U91", "2", "V-", "power_in"), node("J91", "2", ""),
                 node("U91", "3", "+", "input")]},
        {"+3V3_AFE": [node("U91", "5", "V+", "power_in")],
         "/DET": [node("J91", "1", ""), node("C91", "1", "")],
         "/QIN": [node("C91", "2", ""), node("U91", "4", "-", "input"),
                  node("R91", "1", ""), node("C92", "1", "")],
         "/QOUT": [node("U91", "1", "", "output"), node("R91", "2", ""),
                   node("C92", "2", "")]})


def surgery(text):
    return text, {
        "ref": "C91",
        "fault": "a piezoelectric capacitor on a charge amplifier's input",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("charge-amp-dielectric", "usbbuck4", surgery))

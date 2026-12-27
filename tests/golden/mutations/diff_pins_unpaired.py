"""Mutant diff-pins-unpaired - netlist fault, no copper (#1639).

A USB bridge's D+ and D- run to a connector on nets named /HOST_A and
/HOST_B, so nothing takes them as a pair. netlist_audit's diffpair_pins_unpaired must be raised; the quiet
twin names them /HOST_DP and /HOST_DM (tests/test_signal_pins.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    p, n = ("/HOST_A", "/HOST_B") if fault else ("/HOST_DP", "/HOST_DM")
    return build(
        {"U91": "CP2102N", "J91": "Conn_01x04"},
        {"GND": [node("U91", "3", "GND", "power_in"),
                 node("J91", "4", "Pin_4")]},
        {p: [node("U91", "4", "D+", "bidirectional"),
             node("J91", "3", "Pin_3")],
         n: [node("U91", "5", "D-", "bidirectional"),
             node("J91", "2", "Pin_2")]})


def surgery(text):
    return text, {
        "ref": "U91",
        "fault": "a USB chip's D+ and D- are on nets whose names don't match as a pair",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("diff-pins-unpaired", "usbbuck4", surgery))

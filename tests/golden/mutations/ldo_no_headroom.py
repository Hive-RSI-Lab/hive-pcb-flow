"""Mutant ldo-no-headroom - netlist fault, no copper.

An AMS1117-3.3 is fed from a 3.7 V rail. The part needs 1 V from input to
output (reference/ldo_dropout.yaml), so its output is near 2.7 V.
netlist_audit must raise ldo_dropout; the quiet twin feeds it from 5 V
(tests/test_prelayout_rules.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    return build(
        {"U91": "AMS1117-3.3", "J91": "Conn_01x02", "C91": "10uF",
         "C92": "22uF", "J92": "Conn_01x02"},
        {"GND": [node("U91", "1", "GND", "power_in"), node("C91", "2", ""),
                 node("C92", "2", ""), node("J91", "2", "Pin_2"),
                 node("J92", "2", "Pin_2")]},
        {"+3V7" if fault else "+5V_AUX": [
            node("J91", "1", "Pin_1"), node("U91", "3", "VI", "power_in"),
            node("C91", "1", "")],
         "+3V3_AUX": [node("U91", "2", "VO", "power_out"),
                      node("C92", "1", ""), node("J92", "1", "Pin_1")]})


def surgery(text):
    return text, {
        "ref": "U91",
        "fault": "a 1 V dropout regulator makes 3.3 V from 3.7 V",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("ldo-no-headroom", "usbbuck4", surgery))

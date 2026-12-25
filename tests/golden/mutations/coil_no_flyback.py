"""Mutant coil-no-flyback - netlist fault, no copper.

A MOSFET switches a relay coil to ground and nothing takes the coil's current
when it turns off. netlist_audit must raise flyback_missing; the quiet twin
has a diode across the coil (tests/test_prelayout_rules.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    comps = {"K91": "Relay G5LE-1", "Q91": "2N7002", "R91": "100k",
             "J91": "Conn_01x02"}
    supply = [node("K91", "2", ""), node("J91", "1", "Pin_1")]
    coil = [node("K91", "5", ""), node("Q91", "3", "D")]
    if not fault:
        comps["D91"] = "1N4148W"
        supply.append(node("D91", "1", "K"))
        coil.append(node("D91", "2", "A"))
    return build(
        comps,
        {"GND": [node("Q91", "2", "S"), node("R91", "2", "")]},
        {"+12V": supply, "/COIL": coil,
         "/RELAY_ON": [node("Q91", "1", "G", "input"), node("R91", "1", ""),
                       node("J91", "2", "Pin_2")]})


def surgery(text):
    return text, {
        "ref": "K91",
        "fault": "no diode across a relay coil a MOSFET switches",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("coil-no-flyback", "usbbuck4", surgery))

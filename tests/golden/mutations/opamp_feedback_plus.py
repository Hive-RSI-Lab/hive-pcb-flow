"""Mutant opamp-feedback-plus - netlist fault, no copper.

An op-amp amplifier's two inputs are swapped: the feedback divider goes to
the + input and the signal to the - input, so the output sticks at a rail.
netlist_audit must raise opamp_feedback_to_plus; the quiet twin has them the
right way round (tests/test_prelayout_rules.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    plus, minus = node("U91", "3", "+", "input"), node("U91", "2", "-",
                                                       "input")
    fb, sig = (plus, minus) if fault else (minus, plus)
    return build(
        {"U91": "MCP6001", "R91": "10k", "R92": "90k", "R93": "100k",
         "J91": "Conn_01x02"},
        {"+3V3": [node("U91", "5", "V+", "power_in")],
         "GND": [node("U91", "4", "V-", "power_in"), node("R91", "2", ""),
                 node("R93", "2", "")]},
        {"/AMP_IN": [sig, node("R93", "1", ""), node("J91", "1", "Pin_1")],
         "/AMP_FB": [fb, node("R91", "1", ""), node("R92", "1", "")],
         "/AMP_OUT": [node("U91", "1", "", "output"), node("R92", "2", ""),
                      node("J91", "2", "Pin_2")]})


def surgery(text):
    return text, {
        "ref": "U91",
        "fault": "the feedback divider goes to the + input",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("opamp-feedback-plus", "usbbuck4", surgery))

"""Mutant switch-terminal-pairing - netlist fault, no copper.

A push switch is wired across two pads that are joined inside it, so the
button is pressed for good. netlist_audit must raise switch_terminal_pairing;
the quiet twin has one net on each terminal (tests/test_part_wiring.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402

VALUE = "TS-1187A-B-A-B"


def netlist(fault=True):
    low, high = ("2", "4") if fault else ("3", "4")
    text = build(
        {"SW91": VALUE, "U91": "SN74LVC1G17"},
        {"GND": [node("SW91", low, ""), node("SW91", high, ""),
                 node("U91", "3", "GND", "power_in")]},
        {"+3V3_AFE": [node("U91", "5", "VCC", "power_in")],
         "/BTN": [node("SW91", p, "") for p in "1234" if p not in (low, high)]
         + [node("U91", "2", "A", "input")]})
    return mutlib.replace_once(
        text, f'(value "{VALUE}")',
        f'(value "{VALUE}") (footprint "l:SW-SMD_4P-L5.1-W5.1-P3.70-LS6.5")',
        "the switch")


def surgery(text):
    return text, {
        "ref": "SW91",
        "fault": "a push switch wired across two pads joined inside it",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("switch-terminal-pairing", "usbbuck4", surgery))

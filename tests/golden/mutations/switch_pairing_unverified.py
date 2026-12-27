"""Mutant switch-pairing-unverified - netlist fault, no copper.

A four-pad push switch with no row in reference/switch_pairs.yaml: which pads
are joined inside it is not on file, so nobody has checked the wiring.
netlist_audit must raise switch_pairing_unverified; the quiet twin is a part
with a row (tests/test_part_wiring.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
import switch_terminal_pairing as pairing  # noqa: E402

VALUE = "PTS645SM43SMTR92"


def netlist(fault=True):
    text = pairing.netlist(fault=False)
    if not fault:
        return text
    return mutlib.replace_once(
        text, f'(value "{pairing.VALUE}") (footprint "l:SW-SMD_4P-L5.1-W5.1-'
        'P3.70-LS6.5")', f'(value "{VALUE}") (footprint "l:SW_PTS645")',
        "the switch")


def surgery(text):
    return text, {
        "ref": "SW91",
        "fault": "a push switch whose joined pads are on no file",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("switch-pairing-unverified", "usbbuck4", surgery))

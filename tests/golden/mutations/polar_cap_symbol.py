"""Mutant polar-cap-symbol - netlist fault, no copper.

A tantalum capacitor is drawn with the plain capacitor symbol, so the sheet
shows no + end. netlist_audit must raise polar_cap_symbol; the quiet twin has
C_Polarized (tests/test_part_wiring.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402

VALUE = "22uF 16V tantalum"


def netlist(fault=True):
    text = build({"C91": VALUE},
                 {"GND": [node("C91", "2", "")]},
                 {"+3V3_AFE": [node("C91", "1", "")]})
    part = "C" if fault else "C_Polarized"
    return mutlib.replace_once(
        text, f'(value "{VALUE}")',
        f'(value "{VALUE}") (libsource (lib "Device") (part "{part}") '
        '(description ""))', "the capacitor")


def surgery(text):
    return text, {
        "ref": "C91",
        "fault": "a tantalum capacitor on the plain capacitor symbol",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("polar-cap-symbol", "usbbuck4", surgery))

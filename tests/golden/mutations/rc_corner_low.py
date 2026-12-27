"""Mutant rc-corner-low - netlist and constraints fault, no copper (#1639).

A current-sense amplifier's output, whose signal goes up to 10 kHz, reaches an
STM32G431's PA0 through 10k and 100 nF: 3 dB down at 159 Hz. netlist_audit's
rc_corner_vs_band must be raised; the quiet twin has 470 pF, 33.9 kHz
(tests/test_analog_range.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402

ANALOG = [{"net": "/ISENSE", "band_hz": 10000}]


def netlist(fault=True):
    return build(
        {"U91": "STM32G431CBTx", "U92": "INA240A1", "R91": "10k",
         "C91": "100nF" if fault else "470pF"},
        {"GND": [node("U91", "23", "VSS", "power_in"), node("C91", "2", ""),
                 node("U92", "2", "GND", "power_in")],
         "+3V3": [node("U91", "1", "VBAT", "power_in"),
                  node("U92", "6", "VS", "power_in")]},
        {"/ISENSE": [node("U92", "5", "OUT", "output"),
                     node("R91", "1", "")],
         "/ISENSE_ADC": [node("U91", "8", "PA0", "bidirectional"),
                         node("R91", "2", ""), node("C91", "1", "")]})


def surgery(text):
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    cons["analog"] = ANALOG
    return text, {
        "ref": "U91",
        "fault": "the RC before the ADC pin cuts a 10 kHz signal at 159 Hz",
        "sidecars": {"usbbuck4.net": netlist(),
                     "constraints.json": mutlib.dump_json(cons)},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("rc-corner-low", "usbbuck4", surgery))

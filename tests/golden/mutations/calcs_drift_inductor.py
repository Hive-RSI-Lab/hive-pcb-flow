"""Mutant: calcs-drift-inductor (usbbuck4).

LEDGER fault (D3, the calc gate): the board's design/calcs.yaml sizes the
AP63203 buck's inductor at 10 uH from the buck calc, but the schematic
still carries L1 = 4.7 uH, so the value drifted from the calc that backs
it. Must be caught by check_calcs (kind "value_drift", ref L1). The
golden netlist ships beside the board unchanged; every other part that
needs a calc has a fixed entry with its value and a why. Quiet twin: the
same ledger with L1 at 4.7 uH (tests/test_check_calcs.py).
"""
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

NETLIST = mutlib.GOLDEN / "netlist" / "usbbuck4.net"

LEDGER = {
    "schema": "eng-ledger/1",
    "subject": "usbbuck4",
    "entries": [
        {"id": "l-buck", "req": "3.3 V 2 A from USB 5.25 V, ripple <= 40 %",
         "calc": "buck",
         "args": {"vin_max": 5.25, "vout": 3.3, "iout": 2, "fsw": "1.1M",
                  "l": "@L1"},
         "sets": {"L1": "10u"},
         "limits": [{"key": "ripple_frac", "max": 0.4}]},
        {"id": "buck-caps", "fixed": {"C5": "10u", "C10": "10u",
                                      "C11": "22u", "C13": "4.7u"},
         "why": "the AP63203 data sheet's typical application: 10 uF in, "
                "22 uF out"},
        {"id": "mcu-parts", "fixed": {"C7": "22p", "C8": "22p", "C9": "100n",
                                      "C12": "100n", "R1": "10k",
                                      "R3": "1.5k", "R4": "1k"},
         "why": "the STM32F103 data sheet's crystal, reset and BOOT0 "
                "parts; R4 the LED's 1 k"},
    ],
}


def surgery(text):
    return text, {"ref": "L1", "fault": "the ledger sets L1 to 10 uH; the "
                  "schematic still has 4.7 uH",
                  "sidecars": {
                      "usbbuck4.net": NETLIST.read_text(encoding="utf-8"),
                      "design/calcs.yaml": yaml.safe_dump(LEDGER,
                                                          sort_keys=False)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("calcs-drift-inductor", "usbbuck4", surgery))

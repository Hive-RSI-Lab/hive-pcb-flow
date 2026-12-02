"""Mutant: calcs-drift-inductor (usbbuck4).

LEDGER fault (D3, the calc gate): the board's design/calcs.yaml sizes the
AP63203 buck's inductor at 10 uH from the buck calc, but the schematic
still carries L1 = 4.7 uH, so the value drifted from the calc that backs
it. Must be caught by check_calcs (kind "value_drift", ref L1). The
golden netlist ships beside the board unchanged; every other part that
needs a calc has a fixed entry with a why. Quiet twin: the clean ledger
in tests/test_check_calcs.py.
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
        {"id": "rest", "fixed": ["C5", "C7", "C8", "C9", "C10", "C11",
                                 "C12", "C13", "R1", "R3", "R4"],
         "why": "values from the AP63203 and STM32 data sheets' "
                "typical applications"},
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

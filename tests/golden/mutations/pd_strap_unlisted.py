"""Mutant: pd-strap-unlisted (usbbuck4).

NETLIST fault (#1659): pd-strap-eeprom's TPS25751 with the two resistors of
its ADCIN2 divider swapped, 23.7k up and 100k down. ADCIN1 and ADCIN2 then
read 7 and 6, a pair the datasheet's table doesn't list, so the mode it
starts in is not known. Must be caught by check_straps (kind
"pd_strap_unlisted", ref U9).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from pd_strap_eeprom import netlist


def surgery(text):
    return text, {"ref": "U9", "strap": "ADCIN1/ADCIN2 = 7, 6",
                  "sidecars": {"usbbuck4.net": netlist(("R99", "R98"))}}


if __name__ == "__main__":
    sys.exit(mutlib.run("pd-strap-unlisted", "usbbuck4", surgery))

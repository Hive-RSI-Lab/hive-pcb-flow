"""Mutant: pd-strap-eeprom (usbbuck4).

NETLIST fault (the hit: #1659, a power bank whose TPS25751 loads its
configuration from an EEPROM). usbbuck4's own netlist gains a TPS25751, U9,
with an EEPROM, U10, on its controller bus, ADCIN1 tied to LDO_3V3 and
ADCIN2 on a 100k over 23.7k divider. That reads 7 and 3, NegotiateHighVoltage,
the mode the datasheet rules out with an EEPROM. ERC sees two resistors.
Must be caught by check_straps (kind "pd_strap_mode", ref U9).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from strap_mtdi_high import NETLIST, _node, _onto

COMPS = (("U9", "TPS25751DREFR"), ("U10", "24LC256"), ("R98", "100k"),
         ("R99", "23.7k"))


def netlist(two=("R98", "R99")):
    """`two`: the resistors on ADCIN2, to LDO_3V3 and to ground."""
    text = NETLIST.read_text(encoding="utf-8")
    text = mutlib.replace_once(
        text, "\t(components\n", "\t(components\n" + "".join(
            f'\t\t(comp (ref "{r}") (value "{v}"))\n' for r, v in COMPS),
        "components")
    text = _onto(text, "GND", [_node("U9", "1", "GND"),
                               _node("U10", "4", "VSS"),
                               _node(two[1], "2", "")])
    nets = {"/PD_LDO3": [("U9", "10", "LDO_3V3"), ("U9", "2", "ADCIN1"),
                         ("U10", "8", "VCC"), (two[0], "2", "")],
            "/PD_AD2": [("U9", "3", "ADCIN2"), ("R98", "1", ""),
                        ("R99", "1", "")],
            "/PD_SDA": [("U9", "20", "I2CC_SDA"), ("U10", "5", "SDA")],
            "/PD_SCL": [("U9", "21", "I2CC_SCL"), ("U10", "6", "SCL")]}
    return mutlib.replace_once(text, "\t(nets\n", "\t(nets\n" + "".join(
        f'\t\t(net (code "{900 + i}") (name "{n}") '
        + " ".join(_node(*p) for p in pins) + ")\n"
        for i, (n, pins) in enumerate(nets.items())), "nets")


def surgery(text):
    return text, {"ref": "U9", "strap": "ADCIN1/ADCIN2 = 7, 3",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("pd-strap-eeprom", "usbbuck4", surgery))

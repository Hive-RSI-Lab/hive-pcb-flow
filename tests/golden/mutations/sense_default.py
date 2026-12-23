"""Mutant: sense-default (usbbuck4).

NETLIST fault (the hit: #1659, a power bank with 10 mOhm sense resistors on
a BQ25731). usbbuck4's own netlist gains a BQ25731, U9, with 10 mOhm R98
across ACP/ACN and 5 mOhm R99 across SRP/SRN. The chip assumes 5 mOhm on
both until firmware writes RSNS_RAC, so its input limits act at half what
the registers say. Must be caught by check_straps (kind "sense_default",
ref U9).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from strap_mtdi_high import NETLIST, _node, _onto

COMPS = (("U9", "BQ25731RSNR"), ("R98", "10m"), ("R99", "5m"))
NETS = {"/CH_ACP": [("U9", "2", "ACP"), ("R98", "1", "")],
        "/CH_ACN": [("U9", "3", "ACN"), ("R98", "2", "")],
        "/CH_SRP": [("U9", "20", "SRP"), ("R99", "1", "")],
        "/CH_SRN": [("U9", "19", "SRN"), ("R99", "2", "")]}


def netlist():
    text = NETLIST.read_text(encoding="utf-8")
    text = mutlib.replace_once(
        text, "\t(components\n", "\t(components\n" + "".join(
            f'\t\t(comp (ref "{r}") (value "{v}"))\n' for r, v in COMPS),
        "components")
    text = _onto(text, "GND", [_node("U9", "27", "PGND")])
    return mutlib.replace_once(text, "\t(nets\n", "\t(nets\n" + "".join(
        f'\t\t(net (code "{900 + i}") (name "{n}") '
        + " ".join(_node(*p) for p in pins) + ")\n"
        for i, (n, pins) in enumerate(NETS.items())), "nets")


def surgery(text):
    return text, {"ref": "U9", "sense": "R98 10 mOhm, register assumes 5",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("sense-default", "usbbuck4", surgery))

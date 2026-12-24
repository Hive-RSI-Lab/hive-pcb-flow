"""Mutant: usb-pair-swapped (usbbuck4).

NETLIST fault (issue #1636): usbbuck4's STM32F103 has its two USB pins traded,
pin 33 (PA12, D+) on /USB_DM and pin 32 (PA11, D-) on /USB_DP. The connector
and the D+ pull-up R3 are right, so ERC, DRC and every resistor rule pass, and
the host never sees the device. The board's copper is untouched (the check
reads the netlist beside it). Must be caught by check_usb_phy (kind
"usb_dp_dm_swapped", ref U1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

NETLIST = mutlib.GOLDEN / "netlist" / "usbbuck4.net"


def node(pin, name):
    return (f'(ref "U1")\n\t\t\t\t(pin "{pin}")\n'
            f'\t\t\t\t(pinfunction "{name}_{pin}")')


def surgery(text):
    net = NETLIST.read_text(encoding="utf-8")
    dm, dp = node("32", "PA11"), node("33", "PA12")
    net = mutlib.replace_once(net, dm, "@DM@", "U1 PA11 node")
    net = mutlib.replace_once(net, dp, dm, "U1 PA12 node")
    net = mutlib.replace_once(net, "@DM@", dp, "U1 PA11 node")
    return text, {"ref": "U1", "swap": "PA12 on /USB_DM, PA11 on /USB_DP",
                  "sidecars": {"usbbuck4.net": net}}


if __name__ == "__main__":
    sys.exit(mutlib.run("usb-pair-swapped", "usbbuck4", surgery))

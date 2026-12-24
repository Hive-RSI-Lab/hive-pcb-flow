"""Mutant: boot-entry-unreachable (usbbuck4).

NETLIST fault (#1633: boards reviewed with no way into the bootloader).
usbbuck4's own netlist gains an ESP32-WROVER-E, U9, whose EN has a reset
button, SW9, and its RC, but whose GPIO0 goes to a 10 k pull-up, R99, and nowhere else.
The straps read right, so the first image runs, and once one doesn't there
is no pin to hold low to load the next. ERC and DRC see a pulled-up input.
The board's copper is untouched (the check reads the netlist beside it).
Must be caught by check_straps (kind "boot_entry_unreachable", ref U9).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

NETLIST = mutlib.GOLDEN / "netlist" / "usbbuck4.net"

COMPS = (
    '\t\t(comp (ref "U9") (value "ESP32-WROVER-E-N8R8"))\n'
    '\t\t(comp (ref "R98") (value "10k"))\n'
    '\t\t(comp (ref "C98") (value "1uF"))\n'
    '\t\t(comp (ref "R99") (value "10k"))\n'
    '\t\t(comp (ref "SW9") (value "SW_Push"))\n'
)


def _node(ref, pin, fn):
    return (f'(node (ref "{ref}") (pin "{pin}") (pinfunction "{fn}") '
            '(pintype "passive"))')


def _onto(text, net, nodes):
    """nodes added to net `net` (the (nets ...) section only: a component's
    fields carry names too)."""
    comps, sep, nets = text.partition("\t(nets\n")
    head = f'(name "{net}")'
    if not sep or nets.count(head) != 1:
        raise mutlib.SurgeryError(f"net {net} not found once in {NETLIST.name}")
    return comps + sep + nets.replace(head, head + " " + " ".join(nodes), 1)


def _net(code, name, *nodes):
    return (f'\t\t(net (code "{code}") (name "{name}") ' + " ".join(nodes)
            + ")\n")


def netlist():
    text = NETLIST.read_text(encoding="utf-8")
    text = mutlib.replace_once(text, "\t(components\n",
                               "\t(components\n" + COMPS, "components")
    text = _onto(text, "+3V3", [_node("U9", "2", "3V3_2"),
                                _node("R98", "2", ""), _node("R99", "2", "")])
    text = _onto(text, "GND", [_node("U9", "1", "GND_1"),
                               _node("C98", "2", ""), _node("SW9", "2", "")])
    text = mutlib.replace_once(
        text, "\t(nets\n",
        "\t(nets\n"
        + _net(900, "/ESP_EN", _node("U9", "3", "EN_3"),
               _node("R98", "1", ""), _node("C98", "1", ""),
               _node("SW9", "1", ""))
        + _net(901, "/ESP_IO0", _node("U9", "25", "IO0_25"),
               _node("R99", "1", "")),
        "nets")
    return text


def surgery(text):
    return text, {"ref": "U9", "pin": "IO0 to R99 only",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("boot-entry-unreachable", "usbbuck4", surgery))

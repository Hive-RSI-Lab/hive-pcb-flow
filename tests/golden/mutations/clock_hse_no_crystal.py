"""Mutant: clock-hse-no-crystal (usbbuck4).

NETLIST + CONSTRAINTS fault (hive-pcb-flow #1643): usbbuck4's own netlist gains
an STM32F103C8T6, U9, on +3V3 and GND with its OSC_IN pin on a net that holds
only a test point, and constraints.json says the firmware runs U9 from an HSE
crystal. ERC and DRC see a microcontroller on its rails. The board's copper is
untouched. Must be caught by check_fw (kind "clock_source_absent", ref U9).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

NETLIST = mutlib.GOLDEN / "netlist" / "usbbuck4.net"

COMPS = ('\t\t(comp (ref "U9") (value "STM32F103C8T6"))\n'
         '\t\t(comp (ref "TP90") (value "TestPoint"))\n')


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


def netlist():
    text = NETLIST.read_text(encoding="utf-8")
    text = mutlib.replace_once(text, "\t(components\n",
                               "\t(components\n" + COMPS, "components")
    text = _onto(text, "+3V3", [_node("U9", "24", "VDD_1")])
    text = _onto(text, "GND", [_node("U9", "23", "VSS_1")])
    osc = ('\t\t(net (code "9001") (name "/HSE_IN") '
           + _node("U9", "5", "PD0-OSC_IN") + " " + _node("TP90", "1", "1") + ")\n")
    return mutlib.replace_once(text, "\t(nets\n", "\t(nets\n" + osc, "nets")


def surgery(text):
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    cons["mcu_clocks"] = [{"ref": "U9", "clock": "hse"}]
    return text, {"ref": "U9", "fault": "HSE crystal selected, OSC_IN on a test point only",
                  "sidecars": {"usbbuck4.net": netlist(),
                               "constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("clock-hse-no-crystal", "usbbuck4", surgery))

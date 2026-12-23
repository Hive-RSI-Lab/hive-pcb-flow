"""Mutant: amp-input-slow-cap (usbbuck4).

NETLIST fault (#1612): a TPA3118 with input coupling capacitors too big for
its DC detect. usbbuck4's own netlist gains U98, a TPA3118D2 on a new +12V
rail with 5.6 kohm from GAIN/SLV to GND (20 dB, 60 kohm inputs) and 2.2 uF
+/-20 % on LINP and LINN. Unplug the source and one input takes up to 465 ms
to clear the DC-detect threshold; the part shuts down after 420 ms. ERC and
DRC see a capacitor on an input. The board's copper is untouched (the check
reads the netlist beside it). Must be caught by check_amp_input (kind
"dc_detect_slow_input", ref U98).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

NETLIST = mutlib.GOLDEN / "netlist" / "usbbuck4.net"

COMPS = (
    '\t\t(comp (ref "U98") (value "TPA3118D2DAPR"))\n'
    '\t\t(comp (ref "R98") (value "5.6k"))\n'
    '\t\t(comp (ref "C98") (value "2.2uF 20%"))\n'
    '\t\t(comp (ref "C97") (value "2.2uF 20%"))\n'
    '\t\t(comp (ref "J98") (value "AudioJack2"))\n'
)


def _node(ref, pin, fn):
    return (f'(node (ref "{ref}") (pin "{pin}") (pinfunction "{fn}") '
            '(pintype "passive"))')


def _onto(text, net, nodes):
    """nodes added to net `net` (the (nets ...) section only)."""
    comps, sep, nets = text.partition("\t(nets\n")
    head = f'(name "{net}")'
    if not sep or nets.count(head) != 1:
        raise mutlib.SurgeryError(f"net {net} not found once in {NETLIST.name}")
    return comps + sep + nets.replace(head, head + " " + " ".join(nodes), 1)


def _net(code, name, nodes):
    return (f'\t\t(net (code "{code}") (name "{name}") '
            + " ".join(nodes) + ")\n")


def netlist():
    text = NETLIST.read_text(encoding="utf-8")
    text = mutlib.replace_once(text, "\t(components\n",
                               "\t(components\n" + COMPS, "components")
    text = _onto(text, "GND", [_node("U98", "9", "GND"),
                               _node("R98", "2", "")])
    nets = (_net(910, "+12V", [_node("U98", "31", "PVCC")])
            + _net(911, "/AMP_GAIN", [_node("U98", "8", "GAIN/SLV"),
                                      _node("R98", "1", "")])
            + _net(912, "/AMP_LP", [_node("U98", "10", "LINP"),
                                    _node("C98", "1", "")])
            + _net(913, "/AMP_LN", [_node("U98", "11", "LINN"),
                                    _node("C97", "1", "")])
            + _net(914, "/LINE_P", [_node("C98", "2", ""),
                                    _node("J98", "1", "T")])
            + _net(915, "/LINE_N", [_node("C97", "2", ""),
                                    _node("J98", "2", "S")]))
    return mutlib.replace_once(text, "\t(nets\n", "\t(nets\n" + nets, "nets")


def surgery(text):
    return text, {"ref": "U98", "input": "2.2 uF +/-20 % at 20 dB, 12 V",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("amp-input-slow-cap", "usbbuck4", surgery))

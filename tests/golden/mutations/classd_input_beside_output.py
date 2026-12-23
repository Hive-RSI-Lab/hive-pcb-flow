"""Mutant: classd-input-beside-output (usbbuck4).

The netlist beside the board gains U98, a TPA3118D2 on a new +12V rail at
20 dB (5.6 kohm from GAIN/SLV to GND), and the board gains two F.Cu tracks
that run 18 mm side by side 0.2 mm apart: its output /AMP_OUTP and its input
/AMP_LP. The output swings 12 V in ~10 ns, so tens of millivolts land on an
input whose whole signal is 1.2 V. ERC and DRC see two legal tracks. Must be
caught by check_si (classd_aggressor on /AMP_LP).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from amp_input_slow_cap import _net, _node, _onto

NETLIST = mutlib.GOLDEN / "netlist" / "usbbuck4.net"
COMPS = ('\t\t(comp (ref "U98") (value "TPA3118D2DAPR"))\n'
         '\t\t(comp (ref "R98") (value "5.6k"))\n')
AT = (101.0, 109.0)


def netlist():
    text = NETLIST.read_text(encoding="utf-8")
    text = mutlib.replace_once(text, "\t(components\n",
                               "\t(components\n" + COMPS, "components")
    text = _onto(text, "GND", [_node("U98", "9", "GND"), _node("R98", "2", "")])
    nets = (_net(910, "+12V", [_node("U98", "31", "PVCC")])
            + _net(911, "/AMP_GAIN", [_node("U98", "8", "GAIN/SLV"),
                                      _node("R98", "1", "")])
            + _net(912, "/AMP_LP", [_node("U98", "10", "LINP")])
            + _net(913, "/AMP_OUTP", [_node("U98", "27", "OUTPL")])
            + _net(914, "/AMP_OUTN", [_node("U98", "23", "OUTNL")]))
    return mutlib.replace_once(text, "\t(nets\n", "\t(nets\n" + nets, "nets")


def surgery(text):
    x, y = AT
    items = "".join(
        mutlib.segment_sexpr((x, y + dy), (x + 18.0, y + dy), 0.25, "F.Cu", net,
                             f"aaaa1632-dead-beef-0098-00000000000{i}")
        for i, (net, dy) in enumerate((("/AMP_OUTP", 0.0), ("/AMP_LP", 0.45)), 1))
    text = mutlib.append_items(text, items, "amplifier output and input tracks")
    return text, {"target_net": "/AMP_LP", "beside_mm": 18.0,
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("classd-input-beside-output", "usbbuck4", surgery))

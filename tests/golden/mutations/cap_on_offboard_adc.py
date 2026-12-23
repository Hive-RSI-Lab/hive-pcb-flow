"""Mutant: cap-on-offboard-adc (usbbuck4).

NETLIST fault: an analog output to a host board (J92 pin 2, fed through
R92) has its 4.7 uF filter capacitor C92 straight on the connector pin.
When the host's 3.3 V falls, C92 discharges through the host ADC pin's
clamp diode. ERC sees nothing. Must be caught by netlist_audit (kind
"cap_on_analog_pin", ref C92). The quiet twin puts 1k R93 between C92 and
the pin.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from _sigfault import build, node


def netlist(fault=True):
    comps = {"J92": "Conn_01x03", "R91": "10k", "R92": "10k", "C92": "4.7uF"}
    out = [node("R92", "2", ""), node("C92", "1", "")]
    nets = {"/SENSE": [node("R91", "2", ""), node("R92", "1", "")],
            "/AOUT": out}
    if fault:
        out.append(node("J92", "2", "2"))
    else:
        comps["R93"] = "1k"
        out.append(node("R93", "1", ""))
        nets["/AOUT_HOST"] = [node("R93", "2", ""), node("J92", "2", "2")]
    return build(comps,
                 {"+3V3": [node("J92", "1", "1"), node("R91", "1", "")],
                  "GND": [node("J92", "3", "3"), node("C92", "2", "")]},
                 nets)


def surgery(text):
    return text, {"ref": "C92", "fault": "4.7 uF straight on a host ADC pin",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("cap-on-offboard-adc", "usbbuck4", surgery))

"""Mutant: regulator-output-on-header (usbbuck4).

NETLIST fault (#1659, a regulator output on a connector pin): a second LDO,
U97, makes +3V3_AUX from VBUS and sends it straight to pin 1 of header J97,
beside an SDA line from U1's bus. A host board that has its own 3.3 V on that
pin drives current back into the LDO's output. Must be caught by
check_backfeed (kind "regulator_output_on_connector", net +3V3_AUX). The
quiet twin puts a Schottky diode, D97, between the LDO and the header.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from _sigfault import build, node


def netlist(fault=True):
    comps = {"U97": "AP2112K-3.3", "U96": "BME280", "J97": "Conn_01x03"}
    rails = {"VBUS": [node("U97", "1", "VIN", "power_in"),
                      node("U97", "3", "EN", "input")],
             "GND": [node("U97", "2", "GND", "power_in"),
                     node("U96", "2", "GND", "power_in"),
                     node("J97", "3", "GND", "passive")]}
    aux = [node("U97", "5", "VOUT", "power_out"),
           node("U96", "1", "VDD", "power_in")]
    pin = node("J97", "1", "Pin_1", "passive")
    new = {"+3V3_AUX": aux,
           "/AUX_SDA": [node("U96", "3", "SDA", "bidirectional"),
                        node("J97", "2", "Pin_2", "passive")]}
    if fault:
        aux.append(pin)
    else:
        comps["D97"] = "SS14"
        aux.append(node("D97", "2", "A", "passive"))
        new["+3V3_HDR"] = [node("D97", "1", "K", "passive"), pin]
    return build(comps, rails, new)


def surgery(text):
    return text, {"ref": "J97", "fault": "a bare LDO output on a header that "
                  "also carries a bus line",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("regulator-output-on-header", "usbbuck4", surgery))

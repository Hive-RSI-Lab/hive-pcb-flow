"""Mutant analog-supply-shared - netlist fault, no copper (#1639).

An audio converter's AVDD is on the 3.3 V its own microcontroller switches
on, with a microphone on the converter. netlist_audit's analog_supply_unfiltered must be raised; the quiet
twin feeds AVDD through a ferrite bead with 1 uF after it (tests/test_signal_pins.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    avdd = node("U91", "24", "AVDD", "power_in")
    nets = {"/MIC_IN": [node("U91", "10", "MIC1P", "input"),
                        node("J91", "1", "Pin_1")]}
    rail = [node("U92", "1", "VDD", "power_in")]
    for i in range(4):
        nets[f"/PORT{i}"] = [node("U92", str(10 + i), f"PA{i}",
                                  "bidirectional")]
    if fault:
        rail.append(avdd)
    else:
        rail.append(node("FB91", "1", ""))
        nets["/AVDD_CODEC"] = [avdd, node("FB91", "2", ""),
                               node("C91", "1", "")]
    return build(
        {"U91": "TLV320AIC3104", "U92": "STM32G431CBTx", "J91": "Conn_01x02",
         "FB91": "600R", "C91": "1uF"},
        {"+3V3": rail,
         "GND": [node("U91", "25", "AVSS", "power_in"),
                 node("U92", "2", "VSS", "power_in"),
                 node("J91", "2", "Pin_2"), node("C91", "2", "")]}, nets)


def surgery(text):
    return text, {
        "ref": "U91",
        "fault": "an audio converter's AVDD is straight on a microcontroller's 3.3 V",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("analog-supply-shared", "usbbuck4", surgery))

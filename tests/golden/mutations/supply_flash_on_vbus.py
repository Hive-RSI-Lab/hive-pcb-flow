"""Mutant: supply-flash-on-vbus (usbbuck4).

NETLIST fault (class 15, a supply pin against its rating): a W25Q128JV
SPI flash, U91, is added with its VCC (pin 8) on VBUS (5 V). Its absolute
maximum is 4.6 V (datasheet 9.1, reference/supply_ratings.yaml), so the
part can fail at power-up. ERC sees a power input on a power net. Must be
caught by netlist_audit (kind "abs_max", ref U91). The quiet twin powers
U91 from +3V3.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from _sigfault import build, node


def netlist(fault=True):
    return build({"U91": "W25Q128JVSIQ"},
                 {"VBUS" if fault else "+3V3": [
                     node("U91", "8", "VCC", "power_in")],
                  "GND": [node("U91", "4", "GND", "power_in")]}, {})


def surgery(text):
    return text, {"ref": "U91", "fault": "W25Q128JV VCC on VBUS",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("supply-flash-on-vbus", "usbbuck4", surgery))

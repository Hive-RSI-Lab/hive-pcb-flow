"""Mutant: backfeed-unpowered (usbbuck4).

NETLIST fault (#1639): U93, a load switch enabled from header J98, feeds
+3V3_MOD to a hot-plug module on J99. The module's MOD_RST line on J99 is
pulled up by R98 (4.7 k) to the always-on +3V3, so about 0.6 mA runs into the
module while its supply is off. Must be caught by check_backfeed (kind
"backfeed_unpowered", ref J99). The quiet twin pulls it up to +3V3_MOD.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from _sigfault import build, node


def netlist(fault=True):
    rails = {"+3V3": [node("U93", "1", "VIN", "power_in")],
             "GND": [node("U93", "2", "GND", "power_in"),
                     node("J98", "2", "GND", "passive"),
                     node("J99", "3", "GND", "passive")]}
    new = {"+3V3_MOD": [node("U93", "5", "VOUT", "power_out"),
                        node("J99", "1", "VCC", "passive")],
           "/MOD_EN": [node("U93", "3", "EN", "input"),
                       node("J98", "1", "MOD_EN", "passive")],
           "/MOD_RST": [node("J99", "2", "RST", "passive"),
                        node("R98", "1", "", "passive")]}
    (rails["+3V3"] if fault else new["+3V3_MOD"]).append(
        node("R98", "2", "", "passive"))
    return build({"U93": "TPS22918", "R98": "4.7k", "J98": "Conn_01x02",
                  "J99": "Conn_01x03"}, rails, new)


def surgery(text):
    return text, {"ref": "J99", "fault": "a module's reset pulled up to the "
                  "live +3V3 while its supply is switched off",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("backfeed-unpowered", "usbbuck4", surgery))

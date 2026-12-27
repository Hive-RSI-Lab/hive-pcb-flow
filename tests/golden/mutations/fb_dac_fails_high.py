"""Mutant fb-dac-fails-high - netlist fault, no copper (#1662).

A TPS54302 makes a supply on J99 that the DAC U92 sets through R93 into the
feedback pin. With the DAC at 0 V the output is 0.596 x (1 + 100/13 + 100/27)
= 7.4 V, and nothing says the load takes that. netlist_audit's
fb_dac_fails_high must be raised; the quiet twin has a divider that gives
3.5 V at most and a load that takes 3.6 V (tests/test_dac_and_bus.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402

POWER = [{"net": "/VADJ", "current_a": 1.0, "max_v": 3.6}]


def netlist(fault=True):
    return build(
        {"U91": "TPS54302", "U92": "MCP4725A0T-E/CH", "L91": "10uH",
         "R91": "100k", "R92": "13k" if fault else "27k",
         "R93": "27k" if fault else "82k", "J98": "Conn_01x02",
         "J99": "Conn_01x02"},
        {"GND": [node("U91", "1", "GND", "power_in"), node("R92", "2", ""),
                 node("U92", "2", "VSS", "power_in"),
                 node("J98", "2", "GND"), node("J99", "2", "GND")]},
        {"+12V": [node("J98", "1", "+12V"),
                  node("U91", "3", "VIN", "power_in")],
         "/MOD_SW": [node("U91", "2", "SW", "output"), node("L91", "1", "")],
         "/MOD_FB": [node("U91", "4", "FB", "input"), node("R91", "2", ""),
                     node("R92", "1", ""), node("R93", "1", "")],
         "/SET": [node("U92", "1", "VOUT", "output"), node("R93", "2", "")],
         "/VADJ": [node("L91", "2", ""), node("R91", "1", ""),
                   node("J99", "1", "VOUT")]})


def surgery(text):
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    cons["power"] = [*cons.get("power", []), *POWER]
    return text, {
        "ref": "U91",
        "fault": "a dead DAC sends the supply it sets to 7.4 V, where the "
                 "load takes 3.6 V",
        "sidecars": {"usbbuck4.net": netlist(),
                     "constraints.json": mutlib.dump_json(cons)},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("fb-dac-fails-high", "usbbuck4", surgery))

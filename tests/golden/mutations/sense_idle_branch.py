"""Mutant sense-idle-branch - netlist and constraints fault, no copper (#1639).

A TPS54302 feeds two modules through 20 mohm shunts R93 and R94 and senses
past R93, set to 3.36 V. At 3 A its own output is 60 mV higher, so the idle
module on J98 can get 3.57 V where it takes 3.465 V. netlist_audit's
sense_idle_branch_high must be raised; the quiet twin is set to 3.18 V
(tests/test_rail_faults.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402

POWER = [{"net": "/MOD_A", "current_a": 3.0, "irdrop_mv_max": 5},
         {"net": "/MOD_B", "current_a": 3.0, "max_v": 3.465}]


def netlist(fault=True):
    return build(
        {"U91": "TPS54302", "L91": "10uH", "R91": "102k" if fault else "95.3k",
         "R92": "22k", "R93": "20m", "R94": "20m", "J98": "Conn_01x02",
         "J99": "Conn_01x02"},
        {"VBUS": [node("U91", "3", "VIN", "power_in")],
         "GND": [node("U91", "1", "GND", "power_in"), node("R92", "2", ""),
                 node("J98", "2", "GND"), node("J99", "2", "GND")]},
        {"/MOD_SW": [node("U91", "2", "SW", "output"), node("L91", "1", "")],
         "/MOD_FB": [node("U91", "4", "FB", "input"), node("R91", "2", ""),
                     node("R92", "1", "")],
         "/MOD_OUT": [node("L91", "2", ""), node("R93", "1", ""),
                      node("R94", "1", "")],
         "/MOD_A": [node("R93", "2", ""), node("R91", "1", ""),
                    node("J99", "1", "VCC")],
         "/MOD_B": [node("R94", "2", ""), node("J98", "1", "VCC")]})


def surgery(text):
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    cons["power"] = [*cons.get("power", []), *POWER]
    return text, {
        "ref": "U91",
        "fault": "remote sense on one module lifts the idle one over its "
                 "limit",
        "sidecars": {"usbbuck4.net": netlist(),
                     "constraints.json": mutlib.dump_json(cons)},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("sense-idle-branch", "usbbuck4", surgery))

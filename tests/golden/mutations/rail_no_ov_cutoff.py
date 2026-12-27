"""Mutant rail-no-ov-cutoff - netlist fault, no copper (#1639).

A TPS54302 makes +3V3_MOD for the module on J99 from +12V, with its output
set by R91/R92. If R91 opens, the module gets 12 V. netlist_audit's
rail_no_ov_cutoff must be raised; the quiet twin feeds J99 through a TPS25921
whose OVP pin has its own divider (tests/test_rail_faults.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    comps = {"U91": "TPS54302", "L91": "10uH", "R91": "100k", "R92": "22k",
             "J98": "Conn_01x02", "J99": "Conn_01x02"}
    gnd = [node("U91", "1", "GND", "power_in"), node("R92", "2", ""),
           node("J98", "2", "GND"), node("J99", "2", "GND")]
    new = {"+12V": [node("J98", "1", "+12V"),
                    node("U91", "3", "VIN", "power_in")],
           "/MOD_SW": [node("U91", "2", "SW", "output"),
                       node("L91", "1", "")],
           "/MOD_FB": [node("U91", "4", "FB", "input"),
                       node("R91", "2", ""), node("R92", "1", "")],
           "+3V3_MOD": [node("L91", "2", ""), node("R91", "1", "")]}
    if fault:
        new["+3V3_MOD"].append(node("J99", "1", "VCC"))
    else:
        comps |= {"U92": "TPS25921A", "R93": "20k", "R94": "10k"}
        new["+3V3_MOD"] += [node("U92", "1", "IN", "power_in"),
                            node("R93", "1", "")]
        new["/MOD_OVP"] = [node("U92", "3", "OVP", "input"),
                           node("R93", "2", ""), node("R94", "1", "")]
        new["+3V3_J99"] = [node("U92", "8", "OUT", "power_out"),
                           node("J99", "1", "VCC")]
        gnd += [node("U92", "4", "GND", "power_in"), node("R94", "2", "")]
    return build(comps, {"GND": gnd}, new)


def surgery(text):
    return text, {"ref": "U91", "fault": "a buck's failed feedback puts 12 V "
                  "on a 3.3 V module", "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("rail-no-ov-cutoff", "usbbuck4", surgery))

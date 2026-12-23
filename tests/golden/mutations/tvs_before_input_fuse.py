"""Mutant: tvs-before-input-fuse (usbbuck4).

NETLIST fault: a second 5 V input is added, connector J91 through fuse F91
to a regulator U91, with TVS D91 (SMAJ5.0A) on the connector's side of the
fuse. A wrong supply burns D91 with current F91 never carries. ERC sees
nothing. Must be caught by netlist_audit (kind "clamp_before_fuse", ref
D91). The quiet twin has D91 on the fuse's far side.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from _sigfault import build, node


def netlist(fault=True):
    near = [node("J91", "1", "1"), node("F91", "1", "")]
    far = [node("F91", "2", ""), node("U91", "1", "VIN", "power_in")]
    (near if fault else far).append(node("D91", "1", "K"))
    return build({"J91": "Conn_01x02", "F91": "1A", "D91": "SMAJ5.0A",
                  "U91": "AMS1117-3.3"},
                 {"GND": [node("J91", "2", "2"), node("D91", "2", "A"),
                          node("U91", "2", "GND", "power_in")]},
                 {"/DC_IN": near, "/DC_FUSED": far})


def surgery(text):
    return text, {"ref": "D91", "fault": "TVS ahead of the input fuse",
                  "sidecars": {"usbbuck4.net": netlist()}}


if __name__ == "__main__":
    sys.exit(mutlib.run("tvs-before-input-fuse", "usbbuck4", surgery))

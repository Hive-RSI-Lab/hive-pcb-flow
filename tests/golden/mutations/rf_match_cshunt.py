"""Mutant: rf-match-cshunt (rf4).

SUM fault: rf4's sidecar treats /RF1 as a switch node, with 2 pF of device
capacitance at U1 and a 7.7-9.5 pF band for the whole node. The golden node
holds 8.6 pF: 2 pF at U1, 5.6 pF in C14 and 1.0 pF from its own copper over
the ground plane. C14 is populated as 6.8 pF, one E12 step up, which looks
in the band until the copper is added (8.8 against 9.8 pF). Must be caught by
check_rf_match (kind "rf_match_c_shunt", refs include C14).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

RF_MATCH = [{"c_shunt": {"net": "/RF1", "fets": ["U1"], "coss_pf": 2,
                         "band_pf": [7.7, 9.5],
                         "basis": "TEST figure: rf4 has no switch pair"}}]


def surgery(text):
    text = mutlib.edit_footprint(text, "C14", '"Value" "5.6pF"',
                                 '"Value" "6.8pF"', "C14 value")
    cons = mutlib.golden_json("rf4", "constraints.json")
    cons["rf_match"] = RF_MATCH
    return text, {"ref": "C14", "value": "5.6pF -> 6.8pF",
                  "sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("rf-match-cshunt", "rf4", surgery))

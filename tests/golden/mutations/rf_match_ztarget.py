"""Mutant: rf-match-ztarget (rf4).

VALUE fault a return-loss check passes: rf4's sidecar asks the pi match to
present 40-j14 ohm at the RFM95W's pin (/RF1) within 3 ohm, as a power stage
asks for its load, and the golden network presents that to 0.15 ohm. C15 is
populated as 10 pF instead of 8.2 pF, one E12 step up: the pin then sees
50-j5 ohm, 14 ohm away, while the return loss into 50 ohm rises from 19 to
20 dB. Must be caught by check_rf_match (kind "rf_match_z_target", refs
include C15).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

RF_MATCH = [{"load": "J1", "zin": "25+j12@868M", "band_hz": [863e6, 870e6],
             "rl_db": 10, "z_target": "40-j14@868M", "z_tol_ohm": 3,
             "note": "TEST target: what rf4's golden pi presents at the "
                     "radio's pin"}]


def surgery(text):
    text = mutlib.edit_footprint(text, "C15", '"Value" "8.2pF"',
                                 '"Value" "10pF"', "C15 value")
    cons = mutlib.golden_json("rf4", "constraints.json")
    cons["rf_match"] = RF_MATCH
    return text, {"ref": "C15", "value": "8.2pF -> 10pF",
                  "sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("rf-match-ztarget", "rf4", surgery))

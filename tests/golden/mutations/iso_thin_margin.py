"""Mutant: iso-thin-margin (blinky2).

SIDECAR fault (copper is the golden's): the barrier between the 5 V input and
the LED is declared at 2600 V rms, which takes 26 mm of creepage, and the copper
is 27.18 mm apart: it passes with 4.5 % to spare, which etching and a shifted
part can use up. Must be caught by check_isolation (kind "iso_thin_margin").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["isolation"] = {
        "domains": {"IN": {"nets": ["+5V"]}, "LED": {"nets": ["/LED_A"]}},
        "barriers": [{"name": "in_led", "between": ["IN", "LED"],
                      "standard": "iec60664-1", "grade": "basic",
                      "working_v_rms": 2600, "impulse_v": 2500,
                      "pollution_degree": 2, "material_group": "IIIa",
                      "altitude_m": 2000}]}
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("iso-thin-margin", "blinky2", surgery))

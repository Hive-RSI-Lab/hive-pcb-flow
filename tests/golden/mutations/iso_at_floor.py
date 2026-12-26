"""Mutant: iso-at-floor (blinky2).

SIDECAR fault (copper is the golden's, issue #1775): a functional barrier
between the crystal's input and the LED is declared with a 7.5 mm floor. The
copper is 7.916 mm apart, so it passes, but the parts of the two nets stand
12.05 mm apart: the track was drawn close with room to go wider. Must be caught
by check_isolation (kind "iso_at_floor"). Quiet twins in
tests/test_check_isolation.py.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["isolation"] = {
        "domains": {"OSC": {"nets": ["/OSC_IN"]}, "LED": {"nets": ["/LED_A"]}},
        "barriers": [{"name": "osc_led", "between": ["OSC", "LED"],
                      "standard": "iec60664-1", "grade": "functional",
                      "working_v_rms": 5, "impulse_v": 330,
                      "pollution_degree": 2, "material_group": "IIIa",
                      "altitude_m": 2000, "min_clearance_mm": 7.5}]}
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("iso-at-floor", "blinky2", surgery))

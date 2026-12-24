"""Mutant: iso-grade-low (blinky2).

SIDECAR fault (copper is the golden's): constraints.json grades the barrier
between the 5 V input and the LED `functional` at 250 V rms. Functional
insulation protects no one from shock, and its spacing rules are met by copper
that a mains barrier is not. Must be caught by check_isolation (kind
"iso_grade_low").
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
                      "standard": "iec60664-1", "grade": "functional",
                      "working_v_rms": 250, "impulse_v": 2500,
                      "pollution_degree": 2, "material_group": "IIIa",
                      "altitude_m": 2000}]}
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("iso-grade-low", "blinky2", surgery))

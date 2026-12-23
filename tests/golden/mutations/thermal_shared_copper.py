"""Mutant: thermal-shared-copper (blinky2).

SIDECAR fault (copper is the golden's, copied unchanged): U2 loses 0.2 W and
C5, 6 mm away on the same +3V3 copper, 0.12 W of ripple loss. Each is within
its 40 C alone; the copper they share is not.
Must be caught by check_thermal (kind "thermal_shared_copper").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["thermal"] = [
        {"ref": "U2", "power_w": 0.2, "net": "+3V3", "dt_c": 40},
        {"ref": "C5", "power_w": 0.12, "net": "+3V3", "dt_c": 40}]
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "ref": "U2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("thermal-shared-copper", "blinky2", surgery))

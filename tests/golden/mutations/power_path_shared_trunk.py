"""Mutant: power-path-shared-trunk (usbbuck4).

SIDECAR fault (the hit: a test rig's 5.8 A rail through copper good for
3.4 A). usbbuck4's +3V3 is given two loads, 1 A at U1 and 0.8 A at the
debug header J2. The copper is the golden's and carries either load alone:
all of it leaves L1 through one 0.8 mm F.Cu track good for about 1.5 A at
dT 10 C, and the two draw 1.8 A through it. Must be caught by
check_power_path (kind "path_shared", net +3V3, at that track).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


LOADS = {"U1": 1.0, "J2": 0.8}


def surgery(text):
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    (rail,) = [p for p in cons["power"] if p["net"] == "+3V3"]
    rail.update(current_a=sum(LOADS.values()), loads=LOADS)
    return text, {"net": "+3V3", "loads": LOADS,
                  "sidecars": {"constraints.json": mutlib.dump_json(cons)}}


if __name__ == "__main__":
    sys.exit(mutlib.run("power-path-shared-trunk", "usbbuck4", surgery))

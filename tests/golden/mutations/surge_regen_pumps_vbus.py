"""Mutant: surge-regen-pumps-vbus (usbbuck4).

SIDECAR fault (copper is the golden's, copied unchanged): constraints.json
declares a motor on VBUS that returns 20 mJ when it brakes. C10 and C13
(14.7 uF) take that to sqrt(5^2 + 2 x 20 mJ / 14.7 uF) = 52 V, over U2's 35 V
absolute maximum. Must be caught by check_surge (kind
"regen_bus_overvoltage", net VBUS).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    cons["surge"] = {"abs_max": {"U2": 35},
                     "regen": [{"net": "VBUS", "v_bus": 5, "energy_j": 0.02}]}
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "group": "U2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("surge-regen-pumps-vbus", "usbbuck4", surgery))

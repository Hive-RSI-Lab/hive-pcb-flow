"""THERM-08: blinky2's U1 is given 0.6 W to lose, with the crystal Y1 8.5 mm
from it. Its own copper can carry that; the crystal's frequency drifts.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["thermal"] = [{"ref": "U1", "power_w": 0.6, "net": "GND",
                        "dt_c": 120}]
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "ref": "U1"}


if __name__ == "__main__":
    sys.exit(mutlib.run("thermal-crystal-by-hot-part", "blinky2", surgery))

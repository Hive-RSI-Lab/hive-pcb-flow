"""THERM-14: blinky2's U2 is judged at 0.6 W, and loses 2.1 W at the 5 W the
product is rated for (70 % efficient).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["thermal"] = [{"ref": "U2", "power_w": 0.6, "net": "+3V3",
                        "dt_c": 120, "rated": {
                            "output_w": 5, "efficiency": 0.7,
                            "source": "planted: the product's rating"}}]
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "ref": "U2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("thermal-below-rated-output", "blinky2", surgery))

"""EMC-08: usbbuck4's ground vias were placed for a 2 ns clock.  The clock is
now a 0.5 ns one, and the vias are too far apart for it.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402

T_RISE_NS = 0.5


def surgery(text):
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    row = next(r for r in cons["high_speed"] if r["net"] == "/MCO")
    row["t_rise_ns"] = T_RISE_NS
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "net": "/MCO", "t_rise_ns": T_RISE_NS}


if __name__ == "__main__":
    sys.exit(mutlib.run("stitching-too-sparse", "usbbuck4", surgery))

"""PI-16: a rule area keeps In1's ground out from under usbbuck4's buck
inductor L1, so its field has no plane to return in.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402

RECT = (116.0, 102.4, 121.0, 108.6)


def surgery(text):
    text = mutlib.append_items(text, mutlib.keepout_zone_sexpr(
        "In1.Cu", RECT, "no_plane_under_l1",
        "1631a000-0000-4000-8000-000000000001"), "plane-cut-under-inductor")
    return text, {"ref": "L1", "rect": list(RECT)}


if __name__ == "__main__":
    sys.exit(mutlib.run("plane-cut-under-inductor", "usbbuck4", surgery))

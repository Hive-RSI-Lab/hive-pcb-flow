"""EMC-04: a rule area takes In1's ground away from the lower right of rf4,
so /RF_FEED runs along the edge of its own reference plane.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402

#: From 2.5 mm beside the feed (y 122) to past the board's lower and right
#: edges, so the pour ends there and does not just have a hole in it.
RECT = (126.0, 124.5, 146.0, 136.0)


def surgery(text):
    text = mutlib.append_items(text, mutlib.keepout_zone_sexpr(
        "In1.Cu", RECT, "no_plane_beside_feed",
        "1631a000-0000-4000-8000-000000000002"), "plane-edge-beside-feed")
    return text, {"net": "/RF_FEED", "rect": list(RECT)}


if __name__ == "__main__":
    sys.exit(mutlib.run("plane-edge-beside-feed", "rf4", surgery))

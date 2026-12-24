"""Mutant: connector-rate-low (usbbuck4).

SIDECAR + board edit (#2153). constraints.json runs the USB pair at 10 Gb/s
and J1, the connector on it, is extracted as rated 5 Gb/s per lane.
Must be caught by check_ratings (kind "connector_rate_low", on J1).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib
from connector_rate_unread import CONN, extracted, fast_lane

SLOW = {**CONN, "lane_rating": {"rated_gbps_per_lane": 5, "modulation": "nrz",
                                "source": "seeded p.1"}}


def surgery(text):
    return extracted(text, "connector-rate-low"), {"sidecars": {
        "parts/C992153.json": mutlib.dump_json(SLOW),
        "constraints.json": mutlib.dump_json(fast_lane())},
        "ref": "J1", "net": "/USB_DP"}


if __name__ == "__main__":
    sys.exit(mutlib.run("connector-rate-low", "usbbuck4", surgery))

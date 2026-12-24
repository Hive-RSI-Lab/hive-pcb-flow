"""Mutant: esd-header-unclamped (usbbuck4).

SIDECAR fault (copper is the golden's, copied unchanged): constraints.json no
longer lists J3 (the MCO_OUT probe header) as an internal, bench-only
connector. Its pin-header footprint still reads as internal, so only the
header rule (#1659) sees that /MCO runs from the pin straight to the MCU with
no clamp. Must be caught by check_esd (kind "esd_header_unclamped", net /MCO).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    esd = cons["esd"]
    esd["internal"] = [ref for ref in esd["internal"] if ref != "J3"]
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "group": "J3"}


if __name__ == "__main__":
    sys.exit(mutlib.run("esd-header-unclamped", "usbbuck4", surgery))

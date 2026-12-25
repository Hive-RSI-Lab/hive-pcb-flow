"""Mutant: detour-entry-stale (blinky2, constraints only).

constraints.json excuses /SWCLK as long on purpose (detours_ok), and the board
routes it 1.2 times its shortest route: the entry excuses nothing today and
would hide a real detour on that net later. Only check_detours can catch it
(kind "detour_entry_stale").
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["detours_ok"] = [{"net": "/SWCLK", "max_mm": 60,
                           "reason": "goes round the old shield frame"}]
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons)},
                  "net": "/SWCLK"}


if __name__ == "__main__":
    sys.exit(mutlib.run("detour-entry-stale", "blinky2", surgery))

"""THERM-10: blinky2's U2 is relabelled AO4485, a FET fet_power.yaml has
figures for, and switched at 24 V, 6 A and 400 kHz: ~2.6 W x 75 C/W.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402


def surgery(text):
    old = '"AMS1117-3.3"'
    if old not in text:
        raise SystemExit(f"{old} is not on the board")
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["fet_switching"] = [{"refs": ["U2"], "vds_v": 24, "current_a": 6,
                              "fsw_khz": 400, "vg_v": 10, "dead_ns": 30}]
    return text.replace(old, '"AO4485"'), {
        "sidecars": {"constraints.json": mutlib.dump_json(cons)}, "ref": "U2"}


if __name__ == "__main__":
    sys.exit(mutlib.run("fet-loss-past-tj", "blinky2", surgery))

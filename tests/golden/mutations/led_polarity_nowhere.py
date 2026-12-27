"""Mutant: led-polarity-nowhere (blinky2).

D1 loses the silk bar at its cathode, and parts.json lists it with no
datasheet: nothing says which way it goes on. Must be caught by check_silk
(kind "polarity_unverified", ref D1).
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

PARTS = {"parts": [{"ref_prefix_hint": "D", "mpn": "", "lcsc": "",
                    "value": "GREEN", "package": "0805", "attributes": [],
                    "role": "D1", "refs": ["D1"]}]}


def surgery(text):
    start, end = mutlib.footprint_block(text, "D1")
    block = re.sub(r'\n\t\t\(fp_line(?:(?!\n\t\t\)).)*?"F\.SilkS".*?\n\t\t\)', "",
                   text[start:end], flags=re.S)
    text = text[:start] + block + text[end:]
    return text, {"sidecars": {"parts/parts.json": mutlib.dump_json(PARTS)},
                  "ref": "D1"}


if __name__ == "__main__":
    sys.exit(mutlib.run("led-polarity-nowhere", "blinky2", surgery))

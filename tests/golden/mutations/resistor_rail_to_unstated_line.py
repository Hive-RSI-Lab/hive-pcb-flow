"""Mutant: resistor-rail-to-unstated-line (blinky2).

SIDECAR + board edits (#1595). constraints.json puts the +5V input at 72 V and
R2 (0603, 75 V limit) becomes 47k from that rail to the LED line, whose
voltage nothing states: with the line held near ground R2 has 96 % of its
limit across it, and it was not judged at all.
Must be caught by check_ratings (kind "rating_over_voltage", on R2).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    what = "resistor-rail-to-unstated-line"
    text = mutlib.edit_footprint(text, "R2", '(property "Value" "470"',
                                 '(property "Value" "47k"', what)
    text = mutlib.edit_footprint(text, "R2", '(net "/LED")', '(net "+5V")', what)
    cons = mutlib.golden_json("blinky2", "constraints.json")
    cons["voltages"] = [{"net": "+5V", "voltage": 72.0}]
    return text, {"sidecars": {"constraints.json": mutlib.dump_json(cons),
                               # check_ratings needs a parts dir to run at all
                               "parts/parts.json": mutlib.dump_json({"parts": []})},
                  "ref": "R2", "net": "+5V"}


if __name__ == "__main__":
    sys.exit(mutlib.run("resistor-rail-to-unstated-line", "blinky2", surgery))

"""Mutant: si-layer-below-clock (usbbuck4).

A /NRST run is laid on In2, right over MCO's 15.6 mm B.Cu run, and
constraints.json gives MCO a 0.5 ns edge. In2's ground pour steps back around
the new track, so nothing is left between it and the clock on the next layer.
DRC sees a legal track. Must be caught by check_si (si_crosstalk on /NRST).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

U = "aaaa4729-dead-beef-4729-000000000001"


def surgery(text):
    item = mutlib.segment_sexpr((140.4, 123.3), (140.4, 138.3), 0.25, "In2.Cu", "/NRST", U)
    cons = mutlib.golden_json("usbbuck4", "constraints.json")
    cons.setdefault("si", {}).setdefault("nets", {})["/MCO"] = {
        "class": "osc_clock", "t_rise_ns": 0.5}
    return mutlib.append_items(text, item, "NRST under the clock"), {
        "sidecars": {"constraints.json": mutlib.dump_json(cons)}, "target_net": "/NRST"}


if __name__ == "__main__":
    sys.exit(mutlib.run("si-layer-below-clock", "usbbuck4", surgery))

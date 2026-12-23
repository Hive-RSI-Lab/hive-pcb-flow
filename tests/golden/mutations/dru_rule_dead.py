"""Mutant: dru-rule-dead (blinky2).

RULES fault (#2003). The board ships a .kicad_dru whose second rule is
scoped with `A.Reference == 'U1'` on a track. A track has no reference, so
the condition is never true and the 0.25 mm clearance it was written to
hold near U1 is never checked: DRC passes on a rule that cannot fire. The
first rule (a width floor on every track) is live. Copper is untouched; the
fault is only in the rules file. Must be caught by check_dru_probe (kind
"rule_cannot_fire", a warning naming the dead rule).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

DRU = (
    '(version 1)\n'
    '(rule "all_tracks"\n'
    '  (constraint track_width (min 0.1mm))\n'
    "  (condition \"A.Type == 'track'\"))\n"
    '(rule "u1_track_clearance"\n'
    '  (constraint clearance (min 0.25mm))\n'
    "  (condition \"A.Type == 'track' && A.Reference == 'U1'\"))\n"
)


def surgery(text):
    return text, {"sidecars": {"blinky2.kicad_dru": DRU},
                  "rule": "u1_track_clearance"}


if __name__ == "__main__":
    sys.exit(mutlib.run("dru-rule-dead", "blinky2", surgery))

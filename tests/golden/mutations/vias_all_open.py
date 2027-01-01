"""Mutant: vias-all-open (blinky2).

ASSEMBLY fault: every via of the board gets its own `(tenting (front no)
(back no))` while the board's setup still says tented, as a bulk edit in
KiCad's via properties leaves it. All rings are bare metal. KiCad's DRC
passes it. Must be caught by check_wicking as one finding for the board
(kind "vias_all_open"), first in its report.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

VIA = re.compile(r"^\t\(via\n(?:\t\t.*\n)+?(?=\t\t\(net )", re.M)
OPEN = "\t\t(tenting\n\t\t\t(front no)\n\t\t\t(back no)\n\t\t)\n"


def surgery(text, share: float = 1.0):
    """`share` under 1 opens only that part of the vias (the quiet twin)."""
    total = len(VIA.findall(text))
    some = round(total * share)
    text, n = VIA.subn(lambda m: m.group(0) + OPEN, text, count=some)
    if not total or n != some:
        raise mutlib.SurgeryError("vias not found")
    return text, {"vias": total, "opened": n}


if __name__ == "__main__":
    sys.exit(mutlib.run("vias-all-open", "blinky2", surgery))

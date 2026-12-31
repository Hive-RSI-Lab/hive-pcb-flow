"""Mutant: clamp-after-load (usbbuck4).

PLACEMENT fault: VBUS gets a surge clamp, D10 (SMAJ5.0A), at the top of the
board, 29 mm away from the USB socket J1 with the converter U2 on the way.
Netlist, DRC and ERC are clean. Must be caught by check_esd (kind
"esd_clamp_after_load", refs D10 and U2). Quiet twin: the clamp ahead of the
converter (tests/test_check_esd.py).
"""
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text):
    i, j = mutlib.footprint_block(text, "C10")
    fp = text[i:j]
    fp = mutlib.replace_once(fp, "(at 104.8 105.5 90)", "(at 103.3 101.3 0)",
                             "the clamp's place")
    fp = mutlib.replace_once(fp, '"C10"', '"D10"', "its name")
    fp = mutlib.replace_once(fp, '"10uF"', '"SMAJ5.0A"', "its value")
    fp = re.sub(r"\(at (\S+) (\S+) 90\)", r"(at \1 \2 0)", fp)
    n = iter(range(10 ** 6))
    fp = re.sub(r'\(uuid "[^"]*"\)', lambda _: '(uuid "%s")' % uuid.uuid5(
        uuid.NAMESPACE_URL, f"clamp-after-load-{next(n)}"), fp)
    ids = [str(uuid.uuid5(uuid.NAMESPACE_URL, f"clamp-after-load-c{k}"))
           for k in range(4)]
    text = text[:j] + "\n\t" + fp.strip() + text[j:]
    text = mutlib.append_items(
        text, mutlib.segment_sexpr((102.35, 101.3), (101.3, 101.3), 0.5,
                                   "F.Cu", "VBUS", ids[0])
        + mutlib.via_sexpr((101.3, 101.3), "VBUS", ids[1])
        + mutlib.segment_sexpr((104.25, 101.3), (105.4, 101.3), 0.5,
                               "F.Cu", "GND", ids[2])
        + mutlib.via_sexpr((105.4, 101.3), "GND", ids[3]), "its copper")
    return text, {"refs": ["D10", "U2"]}


if __name__ == "__main__":
    sys.exit(mutlib.run("clamp-after-load", "usbbuck4", surgery))

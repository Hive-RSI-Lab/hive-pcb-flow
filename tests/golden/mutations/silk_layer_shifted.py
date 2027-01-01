"""Mutant: silk-layer-shifted (blinky2).

SILK fault: everything on F.SilkS, drawings and texts, sits 1.27 mm too far
right and 2.54 mm too low, as a print moved by hand or converted with the
wrong origin does. Every single piece looks like a small fault of its own.
Must be caught by check_silk as one finding for the side (kind
"silk_layer_shifted", with the offset), first in its report.
"""
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

MOVE = (1.27, 2.54)
ITEM = re.compile(r"^(\t+)\((?:gr_|fp_|property )[\s\S]*?^\1\)", re.M)
POINT = re.compile(r"\((start|end|mid|center|xy|at) (-?[\d.]+) (-?[\d.]+)")
FP = re.compile(r"^\t\(footprint [\s\S]*?^\t\)", re.M)
AT = re.compile(r"^\t\t\(at \S+ \S+?(?: (-?[\d.]+))?\)", re.M)


def _move(block: str, rot: float, move) -> str:
    """The silk drawings and texts of a block moved by `move` (board mm)."""
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    dx, dy = c * move[0] - s * move[1], s * move[0] + c * move[1]

    def item(m):
        if '(layer "F.SilkS")' not in m.group(0):
            return m.group(0)
        return POINT.sub(lambda p: f"({p[1]} {float(p[2]) + dx:.6g} "
                         f"{float(p[3]) + dy:.6g}", m.group(0))
    return ITEM.sub(item, block)


def surgery(text, move=MOVE):
    out, last = [], 0
    for m in FP.finditer(text):
        out.append(_move(text[last:m.start()], 0.0, move))
        out.append(m.group(0)[:1] + _move(
            m.group(0)[1:], float(AT.search(m.group(0)).group(1) or 0), move))
        last = m.end()
    out.append(_move(text[last:], 0.0, move))
    return "".join(out), {"side": "F", "move_mm": list(move)}


if __name__ == "__main__":
    sys.exit(mutlib.run("silk-layer-shifted", "blinky2", surgery))

"""Does each converter's inductor saturate above the IC's current limit?

At start-up into the bulk capacitors, in an overload or into a short, a
converter runs to its peak current limit whatever the load is in normal use.
An inductor that saturates below the limit loses its inductance on the way
and the current spikes past it before the switch turns off.

The limit comes from reference/doubts/converter_limits.yaml, the saturation
current from parts.json's distributor attributes. Only an inductor straight
on a switch pin (SW, LX, PH) is asked about.
"""
import re

import doubtlib

QUESTION = ("Does every converter's inductor saturate above the converter's "
            "peak current limit?")
DOMAIN = "power"
WHY = ("at start-up or into a short the switch runs to its current limit, and "
       "a saturated inductor lets the current spike past it")

TABLE = doubtlib.facts_dir() / "converter_limits.yaml"
SW_RE = re.compile(r"^(SW|LX|PH|PHASE)\d*$")


def pairs(board):
    """[(IC, inductor, switch net)]"""
    out = []
    for ref in board.ics():
        nets = {p["net"] for p in board.pins[ref].values()
                if SW_RE.match(p["name"])}
        out += [(ref, r, net) for net in sorted(nets)
                for r in sorted({r for r, _ in board.nets[net]})
                if doubtlib.prefix(r) == "L"]
    return out


def applies(board):
    return bool(pairs(board))


def _amps(text):
    m = re.match(r"\s*([0-9.]+)\s*(m?)A\b", text or "")
    return float(m.group(1)) * (1e-3 if m.group(2) else 1) if m else None


def answer(board):
    rows = doubtlib.part_rows(TABLE)
    fails, unknowns, ev = [], [], []
    for ic, ind, net in pairs(board):
        row = doubtlib.part_row(board, ic, rows)
        isat = _amps(board.attribute(ind, r"saturation"))
        if row is None:
            unknowns.append(f"{ic} ({board.mpn(ic)}): its peak current limit "
                            "(converter_limits.yaml)")
        if isat is None:
            unknowns.append(f"{ind} ({board.mpn(ind)}): its saturation "
                            "current (parts.json)")
        if row is None or isat is None:
            continue
        lo, hi = float(row["ilim_min"]), float(row["ilim_max"])
        src = " ".join(row["source"].split())
        line = (f"{ind} ({board.mpn(ind)}) saturates at {isat:g} A, {ic} "
                f"({board.mpn(ic)}) limits at {lo:g} to {hi:g} A")
        ev.append(f"{line} ({src})")
        if isat < lo:
            fails.append({"refs": [ind, ic], "nets": [net],
                          "msg": f"{line}: it saturates before the "
                                 "switch can turn off"})
        elif isat < hi:
            unknowns.append(f"{line}: whether it saturates softly enough for "
                            f"an {ic} at the top of its range")
    return doubtlib.combine(fails, unknowns, ev,
                            f"{len(pairs(board))} converter inductor(s)")

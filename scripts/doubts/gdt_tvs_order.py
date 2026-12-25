"""Does each gas discharge tube fire before the TVS beside it clamps?

A GDT carries kiloamps but waits for its sparkover voltage, 90 V at the least
and hundreds on a fast edge; a TVS clamps at once and carries tens of amps.
With both straight across one line, the TVS holds the line under the
sparkover and the GDT never fires: the TVS takes the whole surge. The usual
cure is impedance between them (a resistor, PTC or inductor the surge current
drops the difference across), GDT on the connector side.

Only a TVS with no part but a 0 R link, net tie or jumper between it and the
GDT counts as beside it; two TVS in series (back to back) are followed. The
sparkover and clamp come from reference/doubts/surge_parts.yaml, then from
parts.json's distributor attributes.
"""
import re

import doubtlib
import engcalc

QUESTION = ("Does every gas discharge tube spark over below what a TVS "
            "straight across the same line clamps to?")
DOMAIN = "safety"
WHY = ("a TVS that clamps under the GDT's sparkover keeps it from ever "
       "firing, and takes the whole surge itself")

TABLE = doubtlib.facts_dir() / "surge_parts.yaml"
GDT_RE = re.compile(r"\bGDTs?\b|gas discharge", re.I)
TVS_RE = re.compile(r"\bTVS\b|^(SM[ABCF]J|SMF|P[46]S?MB|P[46]KE|1\.5KE|5KP|"
                    r"SM6T|SM15T)", re.I)
VF = 3.5        # a TVS's forward drop at rated surge current, at most


def _is(board, ref, pat):
    row = board.parts.get(ref) or {}
    return any(pat.search(str(t or "")) for t in
               (board.value(ref), board.mpn(ref), row.get("category"),
                row.get("description")))


def gdts(board):
    return [r for r in sorted(board.pins) if doubtlib.prefix(r) not in ("U", "J")
            and _is(board, r, GDT_RE)]


def applies(board):
    return bool(gdts(board))


def _volts(row, board, ref, key, attr):
    """(volts, where it comes from) for one figure, or (None, None)."""
    if row and row.get(key) is not None:
        return float(row[key]), " ".join(row["source"].split())
    v = engcalc.parse_volts(board.attribute(ref, attr) or "")
    return (v, "parts.json") if v is not None else (None, None)


def _solid(board):
    """net -> its group through links with no impedance to speak of: 0 R,
    net ties and jumpers. Inductors, ferrites and fuses drop surge voltage."""
    root = {n: n for n in board.nets}

    def find(n):
        while root[n] != n:
            n = root[n]
        return n
    for ref in board.joins:
        if doubtlib.prefix(ref) in ("R", "NT", "JP"):
            a, b = (p["net"] for p in board.pins[ref].values())
            root[find(a)] = find(b)
    return {n: find(n) for n in root}


def _tvs(board, group, rows):
    """{ref: (cathode net, anode net, clamp volts, source, both ways)}; None
    for a figure the files don't give."""
    out = {}
    for ref in board.refs("D", "TVS", "Z"):
        pins = list(board.pins[ref].values())
        if len(pins) != 2 or not _is(board, ref, TVS_RE):
            continue
        row = doubtlib.part_row(board, ref, rows)
        vc, where = _volts(row, board, ref, "vc", r"clamping")
        both = bool(re.search(r"\d+CA\b", board.mpn(ref) or "")) or \
            bool(re.match(r"bi", board.attribute(ref, r"^polarity") or "",
                          re.I))
        k = [p for p in pins if p["name"] in ("K", "C", "CATHODE")]
        if len(k) == 1:
            a = next(p for p in pins if p is not k[0])
            nets = (group[k[0]["net"]], group[a["net"]])
        else:
            nets = (group[pins[0]["net"]], group[pins[1]["net"]])
            if not both:
                vc, where = None, "which pin is its cathode"
        out[ref] = (*nets, vc, where, both)
    return out


def _paths(tvs, a, b):
    """TVS chains from a to b, in that order: one part, or two in series."""
    for r1, (k1, a1, *_) in tvs.items():
        if {k1, a1} == {a, b}:
            yield [r1]
        elif a in (k1, a1) and k1 != a1:
            mid = a1 if a == k1 else k1
            for r2, (k2, a2, *_) in tvs.items():
                if r2 != r1 and {k2, a2} == {mid, b}:
                    yield [r1, r2]


def _clamp(tvs, path, a):
    """Most volts the chain lets stand with `a` the positive end, or None
    when it only conducts forward that way."""
    total, at, avalanche = 0.0, a, False
    for ref in path:
        k, an, vc, _, both = tvs[ref]
        if both or at == k:
            total, avalanche = total + vc, True
        else:
            total += VF
        at = an if at == k else k
    return total if avalanche else None


def answer(board):
    rows = doubtlib.part_rows(TABLE)
    group = _solid(board)
    tvs = _tvs(board, group, rows)
    fails, unknowns, ev = [], [], []
    for ref in gdts(board):
        row = doubtlib.part_row(board, ref, rows)
        low, low_src = _volts(row, board, ref, "sparkover_min", r"$^")
        nom, nom_src = _volts(row, board, ref, "sparkover", r"spark ?over")
        imp, imp_src = _volts(row, board, ref, "impulse_max", r"impulse.*volt")
        nets = {group[p["net"]]: p["net"] for p in board.pins[ref].values()}
        ends, found = sorted(nets), False
        for i, a in enumerate(ends):
            for b in ends[i + 1:]:
                for path in _paths(tvs, a, b):
                    found = True
                    name = " + ".join(path)
                    miss = [r for r in path if tvs[r][2] is None]
                    if miss or (low is None and nom is None):
                        unknowns += [f"{r} ({board.mpn(r)}): its "
                                     f"{tvs[r][3] or 'clamping voltage'}"
                                     for r in miss]
                        if low is None and nom is None:
                            unknowns.append(f"{ref} ({board.mpn(ref)}): its "
                                            "sparkover voltage")
                        continue
                    for pos, neg, chain in ((a, b, path), (b, a, path[::-1])):
                        vc = _clamp(tvs, chain, pos)
                        if vc is None:
                            continue
                        line = (f"{name} holds {nets[pos]} under {vc:.0f} V "
                                f"over {nets[neg]}")
                        src = "; ".join(dict.fromkeys(
                            f"{r} {tvs[r][3]}" for r in path))
                        least = low if low is not None else nom
                        what = (f"{ref} sparks at {least:g} V "
                                f"{'at the least' if low is not None else 'nominal'}"
                                f" ({low_src if low is not None else nom_src})")
                        ev.append(f"{line} ({src}); {what}")
                        if low is not None and vc < low:
                            fails.append({
                                "refs": [ref, *path],
                                "nets": [nets[pos], nets[neg]],
                                "msg": f"{line} and {ref} needs {low:g} V to "
                                       f"spark: it never fires, and {name} "
                                       "takes the whole surge"})
                        elif low is None:
                            unknowns.append(
                                f"{ref} ({board.mpn(ref)}): its minimum "
                                f"sparkover (surge_parts.yaml); {line}, "
                                f"{nom:g} V is nominal")
                        elif imp is None or vc < imp:
                            unknowns.append(
                                f"{line}, {ref} can wait for "
                                f"{f'{imp:g} V' if imp else 'its impulse sparkover'}"
                                f" on a fast edge: whether {name} rides the "
                                "surge until it fires")
                        else:
                            ev.append(f"{ref} fires by {imp:g} V even on a "
                                      f"fast edge ({imp_src})")
        if not found:
            ev.append(f"{ref} ({'/'.join(sorted(nets.values()))}): no TVS "
                      "straight across it")
    return doubtlib.combine(fails, list(dict.fromkeys(unknowns)), ev,
                            f"{len(gdts(board))} GDT(s)")

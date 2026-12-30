"""pairxtalk.py - crosstalk between declared differential pairs, for check_si
rule 11 (#2485).

check_si's rule 6 takes a net's class from its name and asks what share of its
swing lands on one other wire. A multi-gigabit lane has no such class, and most
of what its two wires do to a neighbour cancels, so its limit is in dB at the
lane's own top frequency, pair to pair.

WHICH PAIRS. Every constraints `diff_pairs` entry with a data rate of 1 Gb/s or
more, a t_rise_ns / rise_ps or an f_max_ghz drives; every routed entry listens.
The frequency is half the symbol rate (lib/lanerate.py knows when a rate is
PAM4), 0.35 / t_r of an edge, or f_max_ghz: the highest one stated.

THE NUMBER. Walk one pair in 0.25 mm steps. At each step take where all four
wires lie across the run, and solve that section (impedance.pair_coupling)
between the pours really above and below. NEXT = min(w sum(|kn| dx), its
saturation), FEXT = w |sum(kf dx e^(j w t))|, the worst up to that frequency.
t is how far the two lanes' signals have slipped apart by there: the outer of
two nested bends is longer, and its noise falls out of step. Both are in dB of
the driving pair's swing. Which way each lane sends is not known here, so the
larger one counts, except between two lanes of one TX or RX bus (same_way),
where FEXT alone does.

HOW FAR TO TRUST IT. It is the copper of the runs only. Against full-wave
solves of 53 Gbaud loopback lanes, NEXT read about 3 dB high (loss is left
out) and FEXT 3 to 6 dB low: pads, vias and connectors couple too and are not
in it. So a lane within 6 dB of its limit still wants a full-wave solve of the
launch. Copper poured between two pairs is left out, which reads high.
"""
from __future__ import annotations

import cmath
import math
import re

import lanerate
from shapely.geometry import Point

FAST_MBPS = 1000.0             # a slower lane's edge says more than its rate
EACH_DB = -30.0                # one neighbour
SUM_OVER_EACH_DB = 4.0         # all of them, power sum: -26 dB
SENSE_KINDS = ("sense", "kelvin", "dc_sense", "low_frequency")   # they drive nothing fast
FLOOR_DB = -60.0               # quieter neighbours are left out of the report
BAND_STEPS = 24                # FEXT is read at this many frequencies up to the top
MATE_MM = 3.0                  # a wire's other half is looked for this far off
PITCH_STEP = 1.15              # pitches are solved on this ratio
WIDE_PITCH_MM = 1.0
GAP_NODES = (0.075, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.8, 1.0, 1.25,
             1.5, 2.0, 2.5, 3.0, 4.0, 6.0)
OFFSET_NODES = (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.8, 1.0, 1.25, 1.5, 2.0,
                2.5, 3.0, 4.0, 6.0)


def _num(v) -> float | None:
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
    return float(v) if ok else None


def declared(cons: dict) -> list[dict]:
    """[{p, n, name, f_ghz, basis, limit_db}] of the diff_pairs entries; f_ghz
    is None when the entry states nothing to take a frequency from."""
    symbols = {(ln["p"], ln["n"]): ln for ln in lanerate.lanes(cons)}
    out = []
    for e in cons.get("diff_pairs") or []:
        if not isinstance(e, dict) or not e.get("p") or not e.get("n"):
            continue
        said = []
        rate = _num(e.get("data_rate_mbps"))
        if rate and rate >= FAST_MBPS:
            bits = symbols[(e["p"], e["n"])]["bits"] or 1
            said.append((rate / 2000.0 / bits,
                         f"{rate / 1000.0:g} Gb/s{' PAM4' if bits == 2 else ''}"))
        t_ns = _num(e.get("t_rise_ns")) or (_num(e.get("rise_ps")) or 0.0) / 1000.0
        if t_ns:
            said.append((0.35 / t_ns, f"{t_ns:g} ns edge"))
        if _num(e.get("f_max_ghz")):
            said.append((float(e["f_max_ghz"]), "f_max_ghz"))
        f, basis = max(said) if said else (None, None)
        limit = e.get("crosstalk_db")
        if e.get("kind") in SENSE_KINDS:
            f = basis = None
        out.append({"p": e["p"], "n": e["n"], "name": e.get("base") or e["p"],
                    "f_ghz": f, "basis": basis, "rate_mbps": rate, "sense": e.get("kind") in SENSE_KINDS,
                    "limit_db": float(limit) if limit is not None else EACH_DB})
    return out


def same_way(a: dict, b: dict) -> bool:
    """Two lanes of one bus sent the same way: names alike but for their
    numbers, with TX or RX in them (PCIE_RX1, PCIE_RX2). The near-end noise of
    one then runs back to the other's transmitter, away from its receiver."""
    stem = [re.sub(r"\d+", "#", q["p"]) for q in (a, b)]
    return stem[0] == stem[1] and re.search(r"(?i)(?<![a-z])[TR]X", stem[0]) is not None


def db(x: float) -> float:
    return 20.0 * math.log10(x) if x > 1e-9 else -180.0


def _pitch(v: float) -> float:
    """A pitch on a geometric grid, so near-equal sections share one solve; the
    grid is coarser where the two wires are too far apart to act as a pair."""
    step = PITCH_STEP if v < WIDE_PITCH_MM else PITCH_STEP ** 3
    return round(step ** round(math.log(v) / math.log(step)), 4)


class Sections:
    """kn, kf and the saturation of two pairs at any separation, interpolated
    between solves at fixed ones."""

    def __init__(self, lm, solve):
        self.lm, self.solve, self._at, self._sec = lm, solve, {}, {}

    def _section(self, planes):
        if planes not in self._sec:
            self._sec[planes] = self.lm.section(*planes)
        return self._sec[planes]

    def has_plane(self, planes) -> bool:
        return self._section(planes) is not None

    def _node(self, planes, a, b, x) -> tuple | None:
        a, b = sorted((a, b))          # seen from the other side it is one section
        key = (planes, a, b, x)
        if key not in self._at:
            self._at[key] = self._solve(planes, a, b, x)
        return self._at[key]

    def _solve(self, planes, a, b, x):
        (la, wa, pa), (lb, wb, pb) = a, b
        under, slabs, top, mask = self._section(planes)
        (ya, ta), (yb, tb) = under(la), under(lb)
        d = x if la != lb else x + (pa + wa + pb + wb) / 2.0
        lines = ((-pa / 2, wa, ya, ta), (pa / 2, wa, ya, ta),
                 (d - pb / 2, wb, yb, tb), (d + pb / 2, wb, yb, tb))
        try:
            r = self.solve(tuple((round(c, 4), w, y, t) for c, w, y, t in lines),
                           slabs, top, mask, False)
        except (ValueError, RuntimeError, ZeroDivisionError):
            return None
        return r["kn"], r["kf"], r["sat"], r["tpd"]

    def at(self, planes, a, b, flip, x) -> tuple | None:
        """x is the edge gap between the pairs on one layer, the distance
        between their middles on two. a, b: (layer, width, pitch). Turning one
        pair's polarity round turns both couplings' sign."""
        nodes = GAP_NODES if a[0] == b[0] else OFFSET_NODES
        a, b = ((ly, round(w, 3), max(_pitch(p), round(w, 3) + 0.05))
                for ly, w, p in (a, b))
        x = min(max(x, nodes[0]), nodes[-1])
        i = max(1, next(i for i, v in enumerate(nodes) if v >= x))
        lo = self._node(planes, a, b, nodes[i - 1])
        hi = self._node(planes, a, b, nodes[i])
        lo, hi = lo or hi, hi or lo
        if lo is None:
            return None
        u = (x - nodes[i - 1]) / (nodes[i] - nodes[i - 1])
        kn, kf, sat, tpd = (p + (q - p) * u for p, q in zip(lo, hi))
        return (-kn, -kf, sat, tpd) if flip else (kn, kf, sat, tpd)


def along(bg, net) -> dict:
    """id(track) -> (mm of copper from one end of the net to the track's near
    end, whether the track is drawn from that end). A piece not joined to the
    rest, or past a branch already walked, starts from 0 on its own."""
    tracks = [t for t in bg.tracks_of(net) if t.length > 0]
    ends: dict = {}
    def key(c):
        return round(c[0], 2), round(c[1], 2)
    for t in tracks:
        for c in (t.shape.coords[0], t.shape.coords[-1]):
            ends.setdefault(key(c), []).append(t)
    out: dict = {}
    for start in sorted(ends, key=lambda k: len(ends[k])):      # loose ends first
        stack = [(start, 0.0)]
        while stack:
            at, mm = stack.pop()
            for t in ends[at]:
                if id(t) in out:
                    continue
                first, last = key(t.shape.coords[0]), key(t.shape.coords[-1])
                out[id(t)] = (mm, first == at)
                stack.append((last if first == at else first, mm + t.length))
    return out


def _forward(steps, w: float) -> float:
    """The most w |sum kf dx e^(j w t)| comes to up to w, so a null at the top
    frequency hides nothing. steps: (kf dx, place on A mm, place on B mm, s/mm,
    whether B is walked the same way there)."""
    turn = 1.0 if sum(abs(k) if same else -abs(k) for k, _, _, _, same in steps) >= 0 \
        else -1.0
    slip = [(k, tpd * (sa - turn * sb)) for k, sa, sb, tpd, _ in steps]
    return max(v * abs(sum(k * cmath.exp(1j * v * t) for k, t in slip))
               for v in (w * i / BAND_STEPS for i in range(1, BAND_STEPS + 1)))


def _nearest(tree, items, net, pt, h, reach) -> tuple | None:
    """(signed distance across the heading h, track) of the net's nearest
    track that passes beside pt, not one that ended before it."""
    best = None
    for j in tree.query(pt.buffer(reach)) if tree is not None else ():
        t = items[int(j)]
        if t.net != net:
            continue
        foot = t.shape.interpolate(t.shape.project(pt))
        dx, dy = foot.x - pt.x, foot.y - pt.y
        d = math.hypot(dx, dy)
        if d > reach or (best and d >= abs(best[0])):
            continue
        across = dy * math.cos(h) - dx * math.sin(h)
        if abs(across) < 0.7 * d:      # its end lies ahead or behind
            continue
        best = (math.copysign(d, across), t)
    return best


def coupling(bg, lm, sections: Sections, a: dict, pairs: list[dict], index,
             heading, reach_h: float, step_mm: float, blind: dict) -> dict:
    """Index in pairs -> the coupling of pair a's run beside that pair: the sum
    of |kn| dx (s), the steps of kf dx for _forward, the saturation,
    coupled_mm and the closest place."""
    of = {}
    for i, q in enumerate(pairs):
        of[q["p"]] = of[q["n"]] = i
    me = of[a["p"]]
    acc: dict = {}
    places = {a["p"]: along(bg, a["p"])}
    for tr in bg.tracks_of(a["p"]):
        if tr.length <= 0:
            continue
        n = max(1, int(tr.length / step_mm))
        dx = tr.length / n
        tree, items = index.get(tr.layer, (None, []))
        for i in range(n):
            s = (i + 0.5) * dx
            pt, h = tr.shape.interpolate(s), heading(tr.shape, s)
            mate = _nearest(tree, items, a["n"], pt, h, MATE_MM)
            um = mate[0] if mate else None
            seen: dict = {}
            above, below, others = lm.window(tr.layer, pt.x, pt.y)
            planes = (above, below)
            reach = reach_h * lm.height(tr.layer, planes)
            near = pt.buffer(reach + MATE_MM + tr.width)
            for ly in (tr.layer, *others):
                vt, vi = index.get(ly, (None, []))
                for j in vt.query(near) if vt is not None else ():
                    q = of.get(vi[int(j)].net)
                    if q is not None and q != me:
                        seen.setdefault(q, set()).add(ly)
            for q, on in seen.items():
                for ly in sorted(on):
                    vt, vi = index[ly]
                    far = reach + MATE_MM + tr.width
                    bp = _nearest(vt, vi, pairs[q]["p"], pt, h, far)
                    bn = _nearest(vt, vi, pairs[q]["n"], pt, h, far)
                    hit = _place(tr, um, bp, bn, ly != tr.layer)
                    if hit is None or hit["x"] > reach:
                        continue
                    if ly != tr.layer and lm.screened(tr.layer, ly, *hit["foot"](pt, h)):
                        continue
                    if not sections.has_plane(planes):
                        blind[q] = blind.get(q, 0.0) + dx
                        continue
                    k = sections.at(planes, (tr.layer, tr.width, hit["pa"]),
                                    (ly, hit["wb"], hit["pb"]), hit["flip"], hit["x"])
                    if k is None:
                        blind[q] = blind.get(q, 0.0) + dx
                        continue
                    r = acc.setdefault(q, {"kn": 0.0, "steps": [], "sat": 0.0,
                                           "coupled_mm": 0.0, "x": math.inf})
                    r["kn"] += abs(k[0]) * dx / 1000.0
                    tb = (bp or bn)[1]
                    if tb.net not in places:
                        places[tb.net] = along(bg, tb.net)
                    mm_a, on_a = places[tr.net][id(tr)]
                    mm_b, on_b = places[tb.net][id(tb)]
                    sb = tb.shape.project(pt)
                    alike = math.cos(h - heading(tb.shape, sb)) >= 0
                    r["steps"].append((
                        k[1] * dx / 1000.0, mm_a + (s if on_a else tr.length - s),
                        mm_b + (sb if on_b else tb.length - sb), k[3] / 1000.0,
                        alike == (on_a == on_b)))
                    r["sat"] = max(r["sat"], k[2])
                    r["coupled_mm"] += dx
                    if hit["x"] < r["x"]:
                        r.update(x=hit["x"], layer=tr.layer, other_layer=ly,
                                 min_gap_mm=hit["edge"], pos=(pt.x, pt.y))
    return acc


def _place(tr, um, bp, bn, two_layers) -> dict | None:
    """Where the four wires lie across the run, A+ at 0: both pitches, the
    separation x of Sections.at and whether B's polarity faces the other way.
    A wire whose other half is out of sight is given one MATE_MM off, on the
    side away from the other pair."""
    if bp is None and bn is None:
        return None
    side = math.copysign(1.0, (bp or bn)[0])
    if um is None:
        um = -side * MATE_MM
    up = bp[0] if bp else bn[0] + side * MATE_MM
    un = bn[0] if bn else bp[0] + side * MATE_MM
    pa, pb = abs(um), abs(un - up)
    if pa < tr.width or pb < 1e-3:
        return None
    wb = (bp or bn)[1].width
    ca, cb = um / 2.0, (up + un) / 2.0
    x = abs(cb - ca)
    edge = x - (pa + tr.width + pb + wb) / 2.0
    if not two_layers:
        x = edge
        if x <= -0.5 * (pa + pb):      # one inside the other: not two runs side by side
            return None
        x = edge = max(x, 0.0)
    # A runs from + to -, B the same way when the signs agree
    return {"pa": pa, "pb": pb, "wb": wb, "x": x, "edge": edge, "flip": (um > 0) != (un > up),
            "foot": lambda pt, h, u=cb: (pt.x - u * math.sin(h), pt.y + u * math.cos(h))}


def judge(bg, lm, cons, skip, index, heading, solve, reach_h, step_mm) -> tuple:
    """(rows, findings, not_judged). A row is a routed pair with its worst
    neighbours; skip(net) is true for a net another rule already judges."""
    ignore = set((cons.get("si") or {}).get("ignore") or [])
    pairs = [q for q in declared(cons) if not {q["p"], q["n"]} & ignore]
    not_judged, live = [], []
    for q in pairs:
        if skip(q["p"]) and skip(q["n"]):
            q = {**q, "f_ghz": None}   # its class drives rule 6; it still listens
        elif q["f_ghz"] is None and not q["sense"] and len(pairs) > 1:   # one alone has no other
            why = f"{q['rate_mbps']:g} Mb/s says nothing of its edge" if q["rate_mbps"] \
                else "no data_rate_mbps, t_rise_ns or f_max_ghz"
            not_judged.append(f"{q['p']} and {q['n']}: a declared pair with {why}, so "
                              "what it couples into others was not judged; give it a "
                              "t_rise_ns, or list both in si.ignore")
        if not bg.tracks_of(q["p"]) or not bg.tracks_of(q["n"]):
            if q["f_ghz"]:
                not_judged.append(f"{q['p']} and {q['n']}: not routed, so their "
                                  "crosstalk was not judged")
            continue
        live.append(q)
    drivers = [i for i, q in enumerate(live) if q["f_ghz"]]
    if not drivers or len(live) < 2:
        return [_row(live[i], []) for i in drivers], [], not_judged
    if not lm.planar:
        return [], [], not_judged + [
            f"crosstalk between {len(live)} declared pairs: no stackup with a plane to "
            "solve them on"]
    sections = Sections(lm, solve)
    near: dict = {i: [] for i in range(len(live))}
    done = set()
    for i in drivers:
        blind: dict = {}
        for j, r in coupling(bg, lm, sections, live[i], live, index, heading, reach_h,
                             step_mm, blind).items():
            if (i, j) in done:
                continue
            done |= {(i, j), (j, i)}
            for drive, hear in ((i, j), (j, i)):
                f = live[drive]["f_ghz"]
                if not f:
                    continue
                w = 2e9 * math.pi * f
                nxt, fxt = min(w * r["kn"], r["sat"]), _forward(r["steps"], w)
                one_way = same_way(live[i], live[j])
                near[hear].append({**r, "from": drive, "next": nxt, "fext": fxt,
                                   "noise": fxt if one_way else max(nxt, fxt),
                                   "one_way": one_way, "f_ghz": f})
        for j, mm in sorted(blind.items()):
            if mm >= 1.0 and (min(i, j), max(i, j), "b") not in done:
                done.add((min(i, j), max(i, j), "b"))
                not_judged.append(
                    f"{live[i]['name']} beside {live[j]['name']}: {mm:.1f} mm with no "
                    "plane above or below to solve against, so their crosstalk there "
                    "was not judged")
    rows, findings, told = [], [], set()
    for i, q in enumerate(live):
        got = sorted(near[i], key=lambda r: -r["noise"])
        total = math.sqrt(sum(r["noise"] ** 2 for r in got))
        rows.append(_row(q, [_said(r, live) for r in got if db(r["noise"]) > FLOOR_DB][:5],
                         total if got else None))
        over = [r for r in got if db(r["noise"]) > q["limit_db"]]
        for r in over:
            both = frozenset((i, r["from"]))
            if both not in told:
                told.add(both)
                findings.append({"victim": q, "worst": r, "from": live[r["from"]],
                                 "limit_db": q["limit_db"], "sum_db": None})
        if not over and got and db(total) > q["limit_db"] + SUM_OVER_EACH_DB:
            findings.append({"victim": q, "worst": got[0], "from": live[got[0]["from"]],
                             "limit_db": q["limit_db"] + SUM_OVER_EACH_DB,
                             "sum_db": db(total), "count": len(got)})
    return rows, findings, not_judged


def _said(r, live) -> dict:
    return {"from": live[r["from"]]["name"], "next_db": round(db(r["next"]), 1),
            "fext_db": round(db(r["fext"]), 1), "at_ghz": round(r["f_ghz"], 2),
            "coupled_mm": round(r["coupled_mm"], 1), "gap_mm": round(r["min_gap_mm"], 3),
            "layer": r["layer"], "other_layer": r["other_layer"],
            "same_way": r["one_way"]}


def _row(q, neighbours, total=None) -> dict:
    return {"pair": [q["p"], q["n"]], "at_ghz": q["f_ghz"] and round(q["f_ghz"], 2),
            "from": q["basis"], "limit_db": q["limit_db"],
            "sum_db": round(db(total), 1) if total else None, "neighbours": neighbours}

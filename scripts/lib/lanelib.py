"""lanelib - does the lane order make differential pairs cross? (#2104)

A loopback tester tied each receive lane to the transmit lane of the same
number. On its connectors those pads sit in opposite rows and at opposite
ends, so every loop had to cross the others, and it showed only once the
board was routed. The lane order was free.

The pads' order is known as soon as the parts are placed. Take the pairs that
run between the same two parts (or from a part back to itself) and read their
ends in order round each part:

  a part to itself   the ends lie on one ring, and two loops cross when
                     their ends alternate along it
  part to part       two pairs cross when the two rings, one read the other
                     way round, list them in a different order. Where the
                     ring is cut is free: copper may go round a part. The
                     cut with the fewest crossings counts.

That is the count for pairs drawn side by side on one layer. Two pairs are
only held against each other when both ends leave the same layer and the same
depth of pad rows: the inner rows of a four-row connector take another layer
from the outer ones. A ball grid is not judged, as its escape vias can put the
pairs in another order.

An end that has a series capacitor or resistor in it is followed through it.
"""
from __future__ import annotations

import math
import re
from functools import lru_cache
from types import SimpleNamespace

import bgalib
import checklib

ROW_TOL = 0.3        # mm: pads this close across a part's rows are one row
ROW_PADS = 4         # pads that make a row
ROW_SHARE = 0.8      # of a part's pads in such rows: it has rows, not a ring
MAX_PAIRS = 32       # per group: past it the search for a better order is slow
_POLARITY = re.compile(r"[_\-+ ]*(?:[PN]|DP|DN)?[+\-]?$", re.I)


def lane_name(pads) -> str:
    """'RX1' from the pin names of a pair's two pads, else the pad numbers."""
    names = [(p.pinfunction or "").strip() for p in pads]
    cut = [_POLARITY.sub("", n) for n in names]
    if all(names) and cut[0] and cut[0] == cut[1]:
        return cut[0]
    return "/".join(str(p.number) for p in pads)


def _role(name: str) -> str | None:
    """The kind of lane: its name without the number. Only lanes of one kind
    may trade places."""
    r = re.sub(r"\d+", "", name).strip("_-/ ").upper()
    return r or None


class _End:
    """One end of a pair: its two pads on one part."""

    def __init__(self, ref: str, p, n):
        self.ref, self.pads = ref, (p, n)
        self.at = tuple((p.center[i] + n.center[i]) / 2 for i in (0, 1))
        self.name = lane_name(self.pads)
        self.role = _role(self.name)
        self.angle = self.turn = 0.0      # set by _place_ends
        self.key: tuple = ()


def _ends(p_net, n_net, bynet, npads) -> list[_End] | None:
    """The pair's ends on parts of more than two pads, or None when it does
    not run between exactly two."""
    out = []
    for net in (p_net, n_net):
        pads = [q for q in bynet.get(net, []) if npads[q.ref] > 2]
        out.append(sorted(pads, key=lambda q: (q.ref, str(q.number))))
    ps, ns = out
    if not ps or [q.ref for q in ps] != [q.ref for q in ns]:
        return None
    if len(ps) == 1:
        return [_End(ps[0].ref, ps[0], ns[0])]
    if len(ps) != 2:
        return None
    if ps[0].ref != ps[1].ref:
        return [_End(p.ref, p, n) for p, n in zip(ps, ns)]
    # both ends on one part: a p pad goes with the n pad next to it
    d = [math.dist(ps[0].center, n.center) for n in ns]
    if d[1] < d[0]:
        ns.reverse()
    return [_End(p.ref, p, n) for p, n in zip(ps, ns)]


def _through(net, bynet, npads, rails) -> str | None:
    """The net past the one two-pad part in series with `net`."""
    far = set()
    for q in bynet.get(net, []):
        if npads[q.ref] == 2:
            far |= {o for o in npads.nets[q.ref] if o != net}
    far -= rails
    return far.pop() if len(far) == 1 else None


class _PadCount(dict):
    def __init__(self, pads):
        super().__init__()
        self.nets: dict[str, set] = {}
        seen = set()
        for q in pads:
            self.nets.setdefault(q.ref, set()).add(q.net)
            if (q.ref, q.number, q.center) not in seen:
                seen.add((q.ref, q.number, q.center))
                self[q.ref] = self.get(q.ref, 0) + 1


def find_groups(bg, pairs: list[dict], rails) -> dict[tuple, list[dict]]:
    """{(ref, ref): [{base, ends}]} for pairs that share both parts."""
    pads = [q for q in bg.pads_of() if q.net]
    npads = _PadCount(bg.pads_of())
    bynet: dict[str, list] = {}
    for q in pads:
        bynet.setdefault(q.net, []).append(q)
    groups: dict[tuple, list[dict]] = {}
    done: set[str] = set()
    for dp in pairs:
        p, n = dp["p"], dp["n"]
        if p in done or n in done:
            continue
        ends = _ends(p, n, bynet, npads)
        if ends and len(ends) == 1:
            fp, fn = (_through(x, bynet, npads, rails) for x in (p, n))
            more = _ends(fp, fn, bynet, npads) if fp and fn else None
            if not more or len(more) != 1:
                continue
            ends += more
            done |= {fp, fn}       # the far side may be declared too
        if not ends:
            continue
        ends.sort(key=lambda e: e.ref)
        groups.setdefault((ends[0].ref, ends[1].ref), []).append(
            {"base": dp.get("base") or p, "ends": ends})
    return {k: v for k, v in groups.items() if len(v) > 1}


def _rows(values: list[float]) -> list[list[int]]:
    """Indices of `values` grouped into rows, in order."""
    rows: list[list[int]] = []
    for i in sorted(range(len(values)), key=values.__getitem__):
        if rows and values[i] - values[rows[-1][-1]] <= ROW_TOL:
            rows[-1].append(i)
        else:
            rows.append([i])
    return rows


def _row_axis(local: list[tuple[float, float]]) -> int | None:
    """The axis a part's pad rows are stacked along (1: rows run along x), or
    None for pads that go round all four sides."""
    best = None
    for axis in (0, 1):
        rows = [r for r in _rows([q[axis] for q in local])
                if len(r) >= ROW_PADS]
        held = sum(map(len, rows))
        if held >= ROW_SHARE * len(local):
            size = held / len(rows)
            if best is None or size > best[0]:
                best = (size, axis)
    return best[1] if best else None


def _place_ends(bg, ref: str, ends: list[_End], toward=None) -> None:
    """Where each end comes in order round the part, its layer and depth of
    row, and whether its p pad comes before its n pad.

    A part with pad rows (a connector) is read along them: the near half one
    way, the far half back. A single row leaves on the side `toward` lies
    (the other part's middle). Any other part is read by angle round its
    middle."""
    fp = bg.footprints.get(ref, {})
    at, angle = fp.get("at") or (0.0, 0.0), fp.get("angle") or 0.0

    def loc(pt):
        return bgalib._local(SimpleNamespace(center=pt), at, angle)

    local = [loc(q.center) for q in bg.pads_of(ref=ref)]
    xs, ys = [x for x, _ in local], [y for _, y in local]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    mid = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
    axis = _row_axis(local)
    pos = [loc(e.at) for e in ends]
    rows = _rows([q[axis] for q in pos]) if axis is not None else []
    row_of = {i: r for r, row in enumerate(rows) for i in row}

    for i, e in enumerate(ends):
        if axis is None:
            def order(pt):
                return math.atan2(pt[1] - mid[1], pt[0] - mid[0])
            depth = 0
        else:
            r, last = row_of[i], len(rows) - 1
            depth = min(r, last - r)
            near = 2 * r <= last
            if last == 0 and toward is not None:
                near = loc(toward)[axis] < pos[i][axis]
            # the same turning sense as the angle has: along x on the side of
            # small y, against y on the side of small x
            sign = 1 if near == (axis == 1) else -1
            base = 0.0 if near else 4 * (w + h)

            def order(pt, sign=sign, base=base):
                return base + sign * (pt[1 - axis] - mid[1 - axis])
        e.angle = order(pos[i])
        d = order(loc(e.pads[1].center)) - order(loc(e.pads[0].center))
        if axis is None:            # the short way round
            d = math.sin(d)
        e.turn = 1.0 if d >= 0 else -1.0
        layers = e.pads[0].layers or ()
        e.key = (tuple(sorted(layers)) if len(layers) == 1 else "through",
                 depth)


def _loop_crossings(loops) -> list[tuple[int, int]]:
    """Loops on one part whose ends alternate round it."""
    out = []
    for i, (a, b) in enumerate(loops):
        lo, hi = sorted((a.angle, b.angle))
        for j in range(i + 1, len(loops)):
            c, d = loops[j]
            if sorted((a.key, b.key), key=str) != \
                    sorted((c.key, d.key), key=str):
                continue
            if (lo < c.angle < hi) != (lo < d.angle < hi):
                out.append((i, j))
    return out


def _link_crossings(links) -> list[tuple[int, int]]:
    """Pairs between two parts that swap order, at the kindest cut."""
    n = len(links)
    a = sorted(range(n), key=lambda i: links[i][0].angle)
    b = sorted(range(n), key=lambda i: -links[i][1].angle)
    best = None
    for cut in range(n):
        rank = {i: r for r, i in enumerate(b[cut:] + b[:cut])}
        hit = [(min(i, j), max(i, j)) for k, i in enumerate(a)
               for j in a[k + 1:]
               if rank[i] > rank[j]
               and (links[i][0].key, links[i][1].key)
               == (links[j][0].key, links[j][1].key)]
        if best is None or len(hit) < len(best):
            best = hit
    return sorted(best or [])


def _twisted(a: _End, b: _End) -> bool:
    """p and n come in the same turning sense at both ends, so the pair has
    to cross itself."""
    return a.turn == b.turn


def _match_ring(ends: list[_End], role_a: str):
    """Loops between the two kinds of end on one ring, none crossing: the
    fewest that cross themselves, then the shortest."""
    ring = sorted(ends, key=lambda e: e.angle)

    @lru_cache(maxsize=None)
    def solve(i: int, j: int):
        if i > j:
            return (0, 0.0, ())
        best = None
        for k in range(i + 1, j + 1, 2):
            a, b = ring[i], ring[k]
            if a.role == b.role:
                continue
            inner, rest = solve(i + 1, k - 1), solve(k + 1, j)
            if inner is None or rest is None:
                continue
            cost = (_twisted(a, b) + inner[0] + rest[0],
                    math.dist(a.at, b.at) + inner[1] + rest[1],
                    ((i, k),) + inner[2] + rest[2])
            if best is None or cost[:2] < best[:2]:
                best = cost
        return best

    got = solve(0, len(ring) - 1)
    if got is None:
        return None
    return [(ring[i], ring[k]) if ring[i].role == role_a
            else (ring[k], ring[i]) for i, k in got[2]]


def best_loops(loops):
    """The order of a part's loops with the fewest crossings, or None when
    the pin names do not say which ends may be tied."""
    ends = [e for lp in loops for e in lp]
    roles = {e.role for e in ends}
    if len(roles) != 2 or None in roles \
            or any(a.role == b.role for a, b in loops):
        return None
    role_a = min(roles)
    buckets: dict[tuple, list[_End]] = {}
    for e in ends:
        buckets.setdefault(e.key, []).append(e)
    if any(2 * sum(e.role == role_a for e in b) != len(b)
           for b in buckets.values()):
        buckets = {(): ends}
    out = []
    for b in buckets.values():
        got = _match_ring(b, role_a)
        if got is None:
            return None
        out += got
    return out


def best_links(links):
    """The same for pairs between two parts: at each cut, lanes of one kind
    are tied in order."""
    kinds: dict[tuple, list[int]] = {}
    for i, (a, b) in enumerate(links):
        if a.role is None or b.role is None:
            return None
        kinds.setdefault((a.role, b.role), []).append(i)
    n = len(links)
    ring = sorted(range(n), key=lambda i: -links[i][1].angle)
    best = None
    for cut in range(n):
        rank = {i: r for r, i in enumerate(ring[cut:] + ring[:cut])}
        new = []
        for idx in kinds.values():
            a = sorted((links[i][0] for i in idx), key=lambda e: e.angle)
            b = [links[i][1] for i in sorted(idx, key=rank.get)]
            new += list(zip(a, b))
        hits = len(_link_crossings(new))
        if best is None or hits < best[0]:
            best = (hits, new)
    return best[1]


def judge(bg, pairs: list[dict], rails=frozenset(),
          fixed: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
    """(violations, facts) over the groups of `pairs` (rules_gen's
    detect_diff_pairs). `fixed` is constraints placement.lane_order_fixed."""
    out, facts = [], []
    held = {tuple(sorted(f["refs"] * (2 if len(f["refs"]) == 1 else 1))):
            f.get("reason") or "" for f in fixed or []}
    groups = find_groups(bg, pairs, set(rails))
    grids = {b.ref for b in bgalib.find_bgas(
        bg, sorted({r for k in groups for r in k}))} if groups else set()
    for (ra, rb), rows in sorted(groups.items()):
        fact = {"refs": sorted({ra, rb}), "pairs": len(rows)}
        facts.append(fact)
        if grids & {ra, rb}:
            fact["not_judged"] = "ball grid"
            continue
        loop = ra == rb
        for ref, other in {(ra, rb), (rb, ra)}:
            on = [e for r in rows for e in r["ends"] if e.ref == ref]
            far = [e.at for r in rows for e in r["ends"] if e.ref == other]
            _place_ends(bg, ref, on, None if loop else tuple(
                sum(c) / len(far) for c in zip(*far)))
        count = _loop_crossings if loop else _link_crossings
        lanes = [tuple(r["ends"]) for r in rows]
        hits = count(lanes)
        crossed = sorted({i for h in hits for i in h})
        fact.update(crossings=len(hits),
                    crossed=[rows[i]["base"] for i in crossed])
        if loop:
            fact["cross_themselves"] = sum(_twisted(*ln) for ln in lanes)
        if not hits:
            continue
        better = None
        if len(rows) <= MAX_PAIRS:
            better = (best_loops if loop else best_links)(lanes)
        left = len(count(better)) if better else len(hits)
        if left < len(hits):
            fact["best"] = {"crossings": left,
                            "order": [[a.name, b.name] for a, b in better]}
        where = ra if loop else f"{ra} and {rb}"
        msg = (f"{len(crossed)} of the {len(rows)} pairs "
               + (f"looped on {where}" if loop else f"between {where}")
               + f" cross another in this lane order ({len(hits)} crossings "
               "drawn side by side on one layer)")
        if fact.get("cross_themselves"):
            msg += (f"; {fact['cross_themselves']} also swap p and n on the "
                    "way")
        reason = held.get(tuple(sorted((ra, rb))))
        if reason is not None:
            sev = "info"
            msg += "; the order is stated as fixed" + (
                f": {reason}" if reason else "")
        elif "best" in fact:
            sev = "warning"
            msg += (f"; {left} with "
                    + ", ".join(f"{a}-{b}" for a, b in fact["best"]["order"])
                    + ". Change the lane map in the schematic if the protocol "
                    "or the software allows it, or state it in "
                    "placement.lane_order_fixed")
        elif better:
            sev = "info"
            msg += "; no other lane order has fewer"
        else:
            sev = "warning"
            msg += ("; the pin names do not say which lanes may trade places, "
                    "so no better order is given. Look at the lane map in the "
                    "schematic, or state it in placement.lane_order_fixed")
        at = [sum(e.at[k] for ln in lanes for e in ln) / (2 * len(lanes))
              for k in (0, 1)]
        out.append(checklib.violation(
            "place", sev, at, None, None, fact["refs"], msg, "lanelib",
            kind="lane_order_crosses", crossings=len(hits),
            pairs=fact["crossed"], best=fact.get("best")))
    return out, facts

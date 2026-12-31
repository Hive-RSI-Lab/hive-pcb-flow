"""clamp_order.py - on a supply net fed from outside, does the surge reach the
clamp before it reaches the converters? (check_esd's esd_clamp_after_load)

check_esd's other rules look at the net the connector itself is on. A supply
input usually runs on through a fuse, a reverse-polarity diode or a switch, and
the clamp stands on the net behind them, with the parts it protects. A clamp at
the far end of that net, past the converters, still conducts, but the front of
the surge has gone past the converters' pins by then. The clamp belongs ahead of
what it protects (TI SLVA680 2.3 asks the same of an ESD clamp on a line).

The walk starts at every external connector's supply pins and crosses what
passes the supply's current: fuses, beads, resistors up to SERIES_OHM, diodes
from anode to cathode, two-pin switches and jumpers, and, onto another supply
net only, inductors and transistors (drain to source or back). Where it comes
out on a net is that net's entrance.

On each supply net with a clamp to ground and an IC, two lengths are compared
along the copper, pours included, from an entrance:
  - to the clamp, the shortest it could be (copperpath's floor: a straight
    line over a pour, slots ignored);
  - to the IC, a length that stays on the copper.
The clamp is behind when its shortest is more than MARGIN_MM over the IC's. So
the finding is proof of the order, and a near tie says nothing. With several
clamps the best placed one counts, and with several entrances the clamp has to
be behind from every one of them.

An ESD array for data lines (USBLC6, SRV05-4) has its supply pin on such a net
too. It stands by its own connector for those lines, so it counts where it is
ahead, and it is never the one to move.

A supply that is made on the board (a converter's inductor or a regulator's
output pin is on the net) and only leaves by the connector is passed over: the
clamp there may guard the load against the converter, and then it stands right
where it is.

Not judged: a net made on the board, a net with only such arrays, a net no walk
reaches, an IC or a clamp not joined to the entrance yet, a transistor or a
capacitor on the net (only ICs count), and a clamp that is meant for something
on the board (a motor's or a coil's kick) on a net that also comes in from
outside: waive that one.
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import copperpath  # noqa: E402
import engcalc  # noqa: E402

SERIES_OHM = 1.0      # above this it is a filter or a sense part, not the feed
MAX_PARTS = 6
MARGIN_MM = 2.0       # judgement: under a small part's own length it is a tie
IC_RE = re.compile(r"^(U|IC|PS|VR)\d", re.I)
ANY_NET = re.compile(r"^(F|FB|FU|PTC|SW|S|JP|SJ)\d", re.I)
SUPPLY_NET_ONLY = re.compile(r"^L\d", re.I)


def _ways_through(bg, pad, esd, supply) -> list:
    """The pads where a supply current that enters part `pad.ref` at `pad`
    comes out again."""
    ref, net = pad.ref, pad.net
    mine = [p for p in bg.pads_of(ref=ref) if p.net]
    out = [p for p in mine if p.net != net and not esd.is_ground(p.net)]
    if not out:
        return []
    if re.match(r"^Q\d", ref, re.I):
        pin = {"D": "S", "S": "D"}.get((pad.pinfunction or "").upper()[:1])
        return [p for p in out if supply(p.net) and pin
                and (p.pinfunction or "").upper()[:1] == pin]
    if len({p.net for p in mine}) != 2:
        return []
    if re.match(r"^D\d", ref, re.I):
        k = esd.blocking_diode(bg, pad, net)
        return [k] if k is not None else []
    if ANY_NET.match(ref):
        return out
    if SUPPLY_NET_ONLY.match(ref):
        return [p for p in out if supply(p.net)]
    if re.match(r"^R\d", ref, re.I):
        ohm = engcalc.parse_value((bg.footprints.get(ref) or {}).get("value"))
        return out if ohm is not None and ohm <= SERIES_OHM else []
    return []


def entrances(bg, conns, esd, supply, stop=()) -> dict:
    """net -> [(pad where the supply comes onto it, [connector, parts...])]."""
    got: dict = {}
    todo = []
    for ref in conns:
        for p in bg.pads_of(ref=ref):
            if p.net and not esd.is_ground(p.net) and supply(p.net):
                todo.append((p, [ref]))
    seen = set()
    while todo:
        pad, via = todo.pop(0)
        if (pad.ref, pad.number) in seen:
            continue
        seen.add((pad.ref, pad.number))
        got.setdefault(pad.net, []).append((pad, via))
        if len(via) > MAX_PARTS:
            continue
        for p in bg.pads_of(pad.net):
            if p.ref in via or p.ref in stop or p.ref in conns:
                continue
            todo += [(q, [*via, p.ref])
                     for q in _ways_through(bg, p, esd, supply)]
    return got


def _node(p) -> tuple:
    return ("pad", p.ref, p.number)


def _on_one_layer(bg, a, b) -> float | None:
    """The shortest way from a to b that stays on the copper of one layer."""
    ways = [copperpath.geodesic_mm(bg.net_copper(a.net, layer),
                                   a.copper_center, b.copper_center)
            for layer in sorted(set(a.layers) & set(b.layers))]
    return min((mm for mm in ways if mm is not None), default=None)


def _reach_mm(bg, paths, a, b) -> float | None:
    """A length from a to b that stays on the copper: the shorter of a line on
    one layer and copperpath's walk over all of them. None when not joined."""
    walk = paths.between(_node(a), _node(b))
    if walk and math.dist(a.copper_center, b.copper_center) >= walk["mm"] - 0.05:
        return walk["mm"]
    flat = _on_one_layer(bg, a, b)
    if walk is None:
        return flat
    return walk["mm"] if flat is None else min(walk["mm"], flat)


def _floor_mm(bg, paths, a, b) -> float | None:
    """The least the copper from a to b can be. The walk doesn't see a pad in
    the middle of a track; joined on one layer, the straight line is a floor."""
    walk = paths.between(_node(a), _node(b), slots=False)
    if walk is not None:
        return walk["mm"]
    if _on_one_layer(bg, a, b) is None:
        return None
    return math.dist(a.copper_center, b.copper_center)


def _filtered(bg, net, esd) -> bool:
    """Whether a capacitor goes straight from the net to ground. A switching
    node has none; the far side of a filter coil always does."""
    return any(esd.is_ground(q.net)
               for p in bg.pads_of(net) if re.match(r"^C\d", p.ref, re.I)
               for q in bg.pads_of(ref=p.ref))


def made_here(bg, net, esd, supply) -> str | None:
    """The part on the board that makes this supply, if one does: an inductor
    whose other end is a converter's switching node, or a part with a power
    output pin on the net. An inductor with a capacitor to ground behind it
    filters this supply for the next part, it doesn't make it."""
    for p in bg.pads_of(net):
        if (p.pintype or "").startswith("power_out") and IC_RE.match(p.ref):
            return p.ref
        if not SUPPLY_NET_ONLY.match(p.ref):
            continue
        for q in bg.pads_of(ref=p.ref):
            if q.net and q.net != net and not esd.is_ground(q.net) \
                    and not supply(q.net) \
                    and not _filtered(bg, q.net, esd) \
                    and any(re.match(r"^(U|IC|PS|VR|Q)\d", o.ref, re.I)
                            for o in bg.pads_of(q.net)):
                return p.ref
    return None


def judge(bg, conns, clamps, esd, supply) -> tuple[list[dict], list[dict]]:
    """(findings, facts), one of each at most per supply net. `esd` is the
    check_esd module, `supply(net)` says whether a net is a supply."""
    found, facts = [], []
    ways = entrances(bg, conns, esd, supply, stop=clamps)
    for net in sorted(ways):
        if not supply(net):
            continue
        cl = [p for p in bg.pads_of(net) if p.ref in clamps
              and any(esd.is_ground(q.net) for q in bg.pads_of(ref=p.ref))]
        ics = [p for p in bg.pads_of(net)
               if IC_RE.match(p.ref) and p.ref not in clamps]
        if not cl or not ics:
            continue
        maker = made_here(bg, net, esd, supply)
        if maker:
            facts.append({"net": net, "clamps": sorted({p.ref for p in cl}),
                          "not_judged": f"made on the board ({maker})"})
            continue
        arrays = {p.ref for p in cl
                  if any(q.net and q.net != net and not esd.is_ground(q.net)
                         and bg.pads_of(q.net)[1:]
                         for q in bg.pads_of(ref=p.ref))}
        if arrays == {p.ref for p in cl}:
            facts.append({"net": net, "clamps": sorted(arrays),
                          "not_judged": "only the supply pin of an array for "
                                        "data lines"})
            continue
        paths = copperpath.CopperPaths(bg, net)
        rows = []
        for pad, via in ways[net]:
            near = []
            for c in cl:
                mm = _floor_mm(bg, paths, pad, c)
                if mm is not None:
                    near.append((mm, c.ref, c))
            to_ic = []
            for p in ics:
                mm = _reach_mm(bg, paths, pad, p)
                if mm is not None:
                    to_ic.append((mm, p.ref, p))
            if near and to_ic:
                near.sort(key=lambda r: r[:2])
                # an array that is ahead settles it; one that is behind isn't
                # there for this supply
                if near[0][1] in arrays \
                        and min(d for d, *_ in to_ic) + MARGIN_MM < near[0][0]:
                    near = [n for n in near if n[1] not in arrays]
                to_ic.sort(key=lambda r: r[:2])
                rows.append({"pad": pad, "via": via, "clamp": near[0],
                             "ics": to_ic})
        if not rows:
            facts.append({"net": net, "clamps": sorted({p.ref for p in cl}),
                          "not_judged": "not joined to the entrance"})
            continue
        # the entrance the clamp looks best from
        r = max(rows, key=lambda r: r["ics"][0][0] - r["clamp"][0])
        mm, ref, clamp = r["clamp"]
        first: dict = {}
        for d, ic, _p in r["ics"]:
            if d + MARGIN_MM < mm:
                first.setdefault(ic, round(d, 1))
        facts.append({"net": net, "entrance": r["pad"].ref, "via": r["via"],
                      "clamp": ref, "clamp_mm": round(mm, 1),
                      "ics_mm": {ic: round(d, 1)
                                 for d, ic, _p in reversed(r["ics"])},
                      "ics_before": sorted(first)})
        if first:
            found.append({"net": net, "clamp": clamp, "clamp_mm": round(mm, 1),
                          "entrance": r["pad"], "via": r["via"],
                          "before": first})
    return found, facts

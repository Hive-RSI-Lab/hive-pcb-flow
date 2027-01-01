#!/usr/bin/env python3
"""route_detours - clear the crowd out of a long trace's way and wire the area again.

check_detours fails a net that runs far past its shortest route. Such a net is
mostly long because finished tracks fill the short way, and route_improve,
which never moves another net, finds the same long way back. Here the net and
the tracks in its short way are searched together (route_spot's negotiated
congestion), so the neighbours shift and the net goes through.

For each net check_detours reports, worst first, the net alone, then strips,
then boxes. Alone: the whole net is laid again and nothing else moves. The
strip is for a crowd that has to make way, with no room to lay whole tracks
again:

  a. Find the net's way as if every track that may move would yield, at each
     price of PUSH for one it crosses. If the net is no better even then, the
     copper that stays shuts its way and nothing more is tried.
  b. Cut its neighbours' tracks REACH mm either side of that way. Only the
     pieces inside move; it grows where the search is stuck.
  c. A neighbour that still can't be laid, or comes out a finding, is a wall
     and the way is looked for again, up to FREEZES times.

A net check_detours gives as an error gets both with an inner `power` layer
opened too, when that layer carries track already and the constraints' `planes`
list doesn't name it. Such a try is kept only when check_return_path finds
nothing new or worse either.

The errors get all of that before the warnings, and the boxes come after:

  1. Take the box round its pads, grown by each of MARGINS mm in turn. The net's
     own tracks may move anywhere; another net's only when they lie wholly in
     the box. Pour, power, paired, matched, rule-sized, declared, kept and
     locked copper stays, and so does a net with track that joins no pads: a
     loop, a test via (a dead branch route_cleanup would take off holds no
     net). A moved net keeps the width most of
     it has, and its via size.
  2. Route them together, once from the net alone and once from every long net
     with a pad in the box at the same time: cleared one by one, the first
     takes the way the next one needs. A neighbour that still crosses gets
     its old copper back; if the net itself still crosses, the try is dropped.
  3. Read the tries that shorten the net and make no other net a finding,
     best first, on a copy: KiCad's DRC with the zones refilled.
     One is kept only when no net comes unconnected, no DRC type grows, the
     net's finding is gone or milder, no other net has a new or worse one, the
     board's route_quality score rises.
     When a try cuts a pad off a thermal spoke, the net is searched again with
     that pad's spokes kept clear, up to HOLDS times.

check_current reads the board last: it takes minutes on a big power board. When
a net with a declared current has a new or worse error, the reroute that did it
and those after it are undone, and the search goes on while there is time.

route_improve runs this before its rounds, so a routed board gets it without a
step of its own. Exit: 0 (the report lists what is `left`), 2 bad input.

  route_detours.py --pcb B.kicad_pcb [--constraints C] [--keep-net N]
                   [--seconds 600] [--jobs 3] [--dry-run] [--out-report R]
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import dataclasses
import json
import math
import multiprocessing
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

from shapely.geometry import LineString, MultiPoint, Point, box
from shapely.ops import unary_union

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import check_current  # noqa: E402
import check_detours  # noqa: E402
import check_return_path  # noqa: E402
import checklib  # noqa: E402
import env  # noqa: E402
import geom  # noqa: E402
import kc  # noqa: E402
import route_finish as rf  # noqa: E402
import route_quality as rq  # noqa: E402
import route_spot  # noqa: E402
import routelib  # noqa: E402
from checklib import CheckError  # noqa: E402

SCRIPT = "route_detours"
CLASSES = ("signal", "high_speed")
MARGINS = (4.0, 6.0, 10.0, 14.0)      # mm round the net's pads
GRIDS = (0.1, 0.05)             # mm; the fine one for what the coarse one left
TRY_S = 40.0                    # for one box, so one net can't use all the time
EDGE = 0.35                     # mm a moving piece stays inside its box
ROUNDS = 40                     # of negotiation in one try
PUSH = (0.3, 1.0, 4.0, 15.0)    # times the price of crossing a track, for a strip
REACH = 2.0                     # mm either side of the new way, for a strip
STAGES = 8                      # times a strip grows where it is stuck
STAGE_ROUNDS = 10
ISLAND = 30.0                   # mm round a piece a strip may grow about
SPREADS = 60                    # crossings in a grown strip: it won't settle
FREEZES = 3                     # times neighbours that can't yield are walls
JOBS = 3                        # boxes searched side by side (as place_improve)
TRIES = 3                       # tries read with KiCad, per net
SPARE_MM = 1.0                  # of track that joins no pads, for a net to stay
PATIENCE = 20                   # rounds a box goes on without a better one
LATE = "out of time"
STUB = "leaves track or a via that joins no pads: "
SHUT = "copper that has to stay shuts its short way"
THIN = "too little copper for the current: "
CUTS = "cuts a return path: "
ALONE, STRIP, BOX = "alone", "strip", "box"     # the kinds of search
NAMES = {ALONE: "searches of the net alone", STRIP: "strips", BOX: "boxes"}
CURRENT_S = 300.0               # for one check_current run (its own cap is 600)
HOLDS = 3                       # searches of one net, more pads held each time
SPARE = "it has a loop, a stub or a test via (--free-net moves it anyway)"
RANK = {None: 0, "warning": 1, "error": 2}


def findings(bg, cons, pro) -> dict[str, dict]:
    """The nets check_detours reports, by name."""
    return {v["net"]: v for v in check_detours.check_board(bg, cons, pro)[0]
            if v["kind"] == check_detours.KIND}


def worst_first(found: dict, classes, keep) -> list[str]:
    return sorted((n for n, v in found.items()
                   if v["net_class"] in classes and n not in keep),
                  key=lambda n: (-RANK[found[n]["severity"]],
                                 found[n]["ideal_mm"] - found[n]["length_mm"], n))


def known(bg, nets) -> list[str]:
    """The nets named on the command line; one not on the board is a typo."""
    bad = sorted(set(nets) - set(bg.nets))
    if bad:
        raise CheckError(f"net(s) not on the board: {', '.join(bad)}")
    return list(nets)


def currents(staged: Path, cons) -> tuple[dict, dict]:
    """check_current's errors, {(net, kind): (how many, the worst one's share
    of what it needs)}, and {net: why} for the nets it couldn't judge. DRC
    passes a rail laid too thin, or a pour cut narrow by another net's track."""
    entries = [e for e in (cons or {}).get("power") or []
               if isinstance(e, dict) and e.get("net")]
    unread: dict[str, str] = {}
    side = staged.with_name("constraints_" + staged.stem + ".json")
    while entries:
        side.write_text(json.dumps({**cons, "power": entries}),
                        encoding="utf-8")
        try:
            found = check_current.run([
                "--pcb", str(staged), "--constraints", str(side),
                "--time-budget", str(CURRENT_S)])[0]
            break
        except CheckError as exc:       # one entry it can't read ends its run
            bad = {e["net"] for e in entries
                   if f"power entry {e['net']!r}" in str(exc)} \
                or {e["net"] for e in entries}
            unread.update(dict.fromkeys(bad, str(exc)[:200]))
            entries = [e for e in entries if e["net"] not in bad]
        finally:
            side.unlink(missing_ok=True)
    else:
        return {}, unread
    unread.update(dict.fromkeys(
        found.get("timed_out_nets") or (),
        f"check_current ran past {CURRENT_S:g} s"))
    out: dict = {}
    for v in found["violations"]:
        if v.get("severity") != "error":
            continue
        have = next((v[k] for k in ("neck_mm", "width_mm", "vias")
                     if v.get(k) is not None), 0.0)
        need = v.get("required_mm") or v.get("required")
        key = v.get("net"), v.get("kind")
        n, share = out.get(key, (0, 1.0))
        out[key] = n + 1, min(share, have / need if need else 0.0)
    return out, unread


def thinner(before: tuple, after: tuple) -> set[str]:
    """The nets with less copper for their current than before (`currents` of
    each side): more errors of a kind, or a worse one."""
    (was, unread), (now, unread2) = before, after
    worse = {str(net) for (net, kind), (n, share) in now.items()
             if net not in unread and (
                 n > was.get((net, kind), (0, 0))[0]
                 or share < was[net, kind][1] - .01)}
    return worse | {str(n) for n in set(unread2) - set(unread)}


def returns(staged: Path, cons) -> Counter:
    """check_return_path's findings, {(net, kind): how many}; an error counts
    twice, so one that got worse shows. DRC says nothing of a plane that a
    track cuts under another net."""
    side = staged.with_name("constraints_" + staged.stem + ".json")
    side.write_text(json.dumps(cons or {}), encoding="utf-8")
    try:
        found = check_return_path.run(
            ["--pcb", str(staged), "--constraints", str(side)])[0]
    finally:
        side.unlink(missing_ok=True)
    return Counter(key for v in found["violations"]
                   for key in [(str(v.get("net")), str(v.get("kind")))] * (
                       2 if v.get("severity") == "error" else 1))


def spare_on(pcb: Path, bg):
    """`spare_mm` of this board's nets. A dead branch that ends in a via with
    a nub of track inside its pad isn't counted: only a router leaves one."""
    from route_cleanup import dead_branches
    dead = dead_branches(pcb, bg)
    return lambda net: spare_mm(bg, net, dead)


def spare_mm(bg, net: str, dead=None) -> float:
    """Track that joins no pads: a dead end, or a loop. Moving the net would
    lose it, and neither KiCad nor the score would object. inf for a via the
    net doesn't need: one that joins no two layers (a test point), or a
    second one next to another. `dead`: route_cleanup.DeadBranches to leave
    out."""
    tracks, vias = bg.tracks_of(net=net), bg.vias_of(net=net)
    spent = frozenset()
    if dead:
        tracks = [dataclasses.replace(t, shape=LineString(dead.cut[t.uuid]))
                  if t.uuid in dead.cut else t
                  for t in tracks if t.uuid not in dead.gone]
        vias = [v for v in vias if v.uuid not in dead.gone]
        spent = dead.spent
    pads = [(p.layers, p.poly) for p in bg.pads_of(net=net)]
    for i, v in enumerate(vias):
        on = {t.layer for t in tracks if t.poly.intersects(v.poly)}
        for layers, poly in pads:
            on |= set(layers) if poly.intersects(v.poly) else set()
        if (len(on & set(v.layers)) < 2 and v.uuid not in spent) or any(
                w.poly.intersects(v.poly) for w in vias[:i]):
            return math.inf
    spots = [(t.layer, c, t.width / 2 + .001) for t in tracks
             for c in (t.shape.coords[0], t.shape.coords[-1])]
    up: dict = {}

    def find(a):
        while up.setdefault(a, a) != a:
            a = up[a]
        return a

    def at(layer, pt, tol) -> tuple:
        """The node a track has at a point: its pad, its via, else the point."""
        xy = (pt.x, pt.y)
        for i, (layers, poly) in enumerate(pads):
            if layer in layers and poly.distance(pt) < tol:
                return ("pad", i)
        for i, v in enumerate(vias):
            if layer in v.layers and v.poly.distance(pt) < tol:
                return ("via", i)
        for i, (ly, q, r) in enumerate(spots):
            if ly == layer and math.dist(q, xy) < max(tol, r):
                return ("end", i)
        return ("at", layer, round(pt.x, 3), round(pt.y, 3))

    edges = []
    for t in tracks:
        cuts = {0.0, t.length}
        x0, y0, x1, y1 = t.poly.bounds
        near = [Point(q) for ly, q, r in spots if ly == t.layer
                and x0 <= q[0] <= x1 and y0 <= q[1] <= y1] + [
            Point(v.at) for v in vias if t.layer in v.layers] + [
            poly.centroid for layers, poly in pads if t.layer in layers]
        for q in near:
            if t.shape.distance(q) < t.width / 2 + .001:
                cuts.add(t.shape.project(q))
        for o in tracks:        # two that cross without an end there
            if o is not t and o.layer == t.layer and o.shape.crosses(t.shape):
                x = o.shape.intersection(t.shape)
                cuts |= {t.shape.project(g) for g in getattr(x, "geoms", [x])
                         if g.geom_type == "Point"}
        cuts = sorted(cuts)
        ends = [at(t.layer, t.shape.interpolate(c), t.width / 2 + .001)
                for c in cuts]
        edges += [(m, n, c1 - c0) for m, n, c0, c1
                  in zip(ends, ends[1:], cuts, cuts[1:])]
    for i, v in enumerate(vias):
        for j, (layers, poly) in enumerate(pads):
            if set(layers) & set(v.layers) and poly.intersects(v.poly):
                up[find(("via", i))] = find(("pad", j))
        for j, w in enumerate(vias[:i]):
            if set(w.layers) & set(v.layers) and w.poly.intersects(v.poly):
                up[find(("via", i))] = find(("via", j))
    for i, (ly, q, r) in enumerate(spots):
        up[find(("end", i))] = find(at(ly, Point(q), r))   # it may be in a pad or via
        for j, (ly2, q2, r2) in enumerate(spots[:i]):
            if ly == ly2 and math.dist(q, q2) < max(r, r2):
                up[find(("end", i))] = find(("end", j))
    edges = [(find(a), find(b), mm) for a, b, mm in edges]
    edges = [e for e in edges if e[0] != e[1]]
    ends = {find(("pad", i)) for i in range(len(pads))}
    deg = Counter(n for a, b, _ in edges for n in (a, b))
    if any(deg[find(("via", i))] < 2 and find(("via", i)) not in ends
           for i in range(len(vias))):
        return math.inf
    spare = 0.0
    while True:                             # take the dead ends off
        dead = [e for e in edges if any(
            deg[n] == 1 and n not in ends for n in e[:2])]
        if not dead:
            break
        spare += sum(e[2] for e in dead)
        edges = [e for e in edges if e not in dead]
        deg = Counter(n for a, b, _ in edges for n in (a, b))
    joints, looped = {find(("via", i)) for i in range(len(vias))} - ends, set()
    for e in edges if len(edges) >= len(deg) else ():   # else no loop
        up2: dict = {}

        def root(a):
            while up2.setdefault(a, a) != a:
                a = up2[a]
            return a
        for a, b, _ in (o for o in edges if o is not e):
            up2[root(a)] = root(b)
        if root(e[0]) == root(e[1]):        # its ends are joined without it
            spare += e[2]
            looped |= {n for n in e[:2] if n in joints}
    return math.inf if len(looped) > 1 else spare   # two vias share the current


def fixed_nets(pcb: Path, bg, rules, q: dict, classes, keep,
               layers=(), spare=()) -> dict[str, str]:
    """The nets whose copper no try may move, and why."""
    out = {"": "no net"}

    def add(nets, why):
        for n in nets:
            out.setdefault(n, why)
    add(keep, "named to keep, or its length is declared")
    # a lone pad's antenna or guard track could only be lost
    add(set(bg.nets) - {n for n, f in q.items() if f.get("ideal_mm")},
        "it has no shortest route")
    add(rf.pour_nets(bg), "it has a pour")
    add(rf.pair_nets(pcb), "it is half of a pair")
    add(set(rules.net_width) | rules.sized_nets, "a rule sets its width or gap")
    add((n for n, f in q.items() if f["class"] not in classes),
        "its class stays")
    add((n for n, f in q.items() if f.get("group")), "its length is matched")
    add((n for n in q if n not in out
         and check_detours.is_rail(bg, n, q[n]["class"])), "it is a power rail")
    add((n for n in q if n not in out
         and rules.net_layers(n, list(layers)) != list(layers)),
        "a rule keeps it off a layer")
    add((v.net for v in bg.vias_of() if v.kind != "through"),
        "it has a blind or micro via")
    add(spare, SPARE)
    return out


def movable(bg, nets: set[str], region, fixed) -> set[str]:
    """uuids: all of these nets' own copper, and others' wholly in the region."""
    inner = region.buffer(-EDGE, join_style="mitre")
    return {it.uuid
            for its, shape in ((bg.tracks_of(), lambda t: t.shape),
                               (bg.vias_of(), lambda v: Point(v.at)))
            for it in its
            if not it.locked and (it.net in nets or (
                it.net not in fixed and inner.contains(shape(it))))}


def _track_mm(ops) -> float:
    return sum(math.dist(o["start"], o["end"]) for o in ops
               if o["op"] == "add_track")


def attempt(bg, rules, layers, net: str, margin: float, grid: float,
            fixed, q: dict, deadline: float,
            mates=(), spokes=()) -> dict | None:
    """One box: {ops, grades, gain} with the net joined and nothing crossing,
    or None. `grades` is each rerouted net's check_detours severity. `mates`
    are other long nets: one with a pad in the box is searched from the start
    too, and its copper may move anywhere (None when there is no such net).
    `spokes`: route_spot's, the pads no track may starve."""
    pads = [p.copper_center for p in bg.pads_of(net=net)]
    if not pads:
        return None
    x0, y0, x1, y1 = MultiPoint(pads).bounds
    region = box(x0 - margin, y0 - margin, x1 + margin, y1 + margin)
    nets = {net} | {m for m in mates if m not in fixed and any(
        region.contains(Point(p.copper_center)) for p in bg.pads_of(net=m))}
    if mates and nets == {net}:
        return None
    free = movable(bg, nets, region, fixed)
    own = [t.shape for n in nets for t in bg.tracks_of(net=n)]
    window = box(*unary_union([region, *own]).bounds).buffer(
        1.0, join_style="mitre")
    sp = route_spot.Spot(bg, rules, window.bounds, layers, grid, free, {},
                         log=lambda s: None, same=True, spokes=spokes)
    conf = sp.solve(sorted(nets, key=lambda n: (n != net, n)), ROUNDS, deadline,
                    patience=PATIENCE)
    got = _settle(sp, bg, free, net, conf, q, deadline)
    return got and {**got, "margin": margin, "grid": grid, "ops": [
        o for ops in sp.ops.values() for o in ops] + [
            {"op": "remove", "uuid": u}
            for n in sp.ops for u in sp.moved.get(n, [])]}


def _settle(sp, bg, free, net: str, conf, q: dict, deadline) -> dict | None:
    """What a search is worth once every neighbour it couldn't lay is back as
    it was: {grades, gain}, or None when the net itself isn't through."""
    for other in [n for n in sp.failed if n != net]:
        route_spot._put_back(sp, other)
        conf = sp.conflicts()
    while conf:
        hit = Counter(x.net for a, b, _ in conf for x in (a, b)
                      if x.net in sp.ops and x.net != net)
        if not hit:
            return None
        route_spot._put_back(sp, max(hit, key=lambda n: (hit[n], n)))
        conf = sp.conflicts()
    if net in sp.failed or not sp.ops.get(net):
        return None
    route_spot.tighten(sp, bg, free, {net}, deadline)
    lifted: Counter = Counter()
    for t in bg.tracks_of():
        if t.uuid in free and t.net in sp.ops:
            lifted[t.net] += t.length
    grades, gain = {}, 0.0
    for n, ops in sp.ops.items():
        grown = _track_mm(ops) - lifted[n]
        gain -= grown
        ideal = q[n]["ideal_mm"]
        grades[n] = check_detours.grade(q[n]["length_mm"] + grown, ideal) \
            if ideal else None
    return {"grades": grades, "gain": gain}


def cut(bg, strip, net: str, fixed, scrap: float) -> tuple:
    """The board with its movable neighbours' tracks cut at the strip's edge:
    (board, uuids that may move, {track uuid: its pieces that stay}). A piece
    under `scrap` mm outside is too short to join again, so it moves too."""
    out, free, stay = [], set(), {}
    for t in bg._tracks:
        if t.net == net and not t.locked:
            free.add(t.uuid)
        if (t.locked or t.net == net or t.net in fixed
                or not t.shape.intersects(strip)):
            out.append(t)
            continue
        if len(t.shape.coords) > 2:         # an arc moves whole or not at all
            out.append(t)
            if strip.contains(t.shape):
                free.add(t.uuid)
            continue
        pieces = [(g, ins) for part, ins in (
            (t.shape.intersection(strip), True),
            (t.shape.difference(strip), False))
            for g in getattr(part, "geoms", [part])
            if g.geom_type == "LineString" and g.length > 1e-6]
        if len(pieces) == 1 and not pieces[0][1]:
            out.append(t)
            continue
        stay[t.uuid] = []
        for i, (g, ins) in enumerate(pieces):
            one = dataclasses.replace(t, shape=g, uuid=f"{t.uuid}#{i}")
            out.append(one)
            if ins or g.length < scrap:
                free.add(one.uuid)
            else:
                stay[t.uuid].append(one)
    inner = strip.buffer(-EDGE)
    free |= {v.uuid for v in bg._vias if not v.locked and (
        v.net == net or v.net not in fixed and inner.contains(Point(v.at)))}
    new = copy.copy(bg)
    new._tracks, new._union_cache = out, {}
    return new, free, stay


def strip_ops(sp, bg, stay: dict) -> list[dict]:
    """The edit a strip's search made, on the uncut board: a track it cut goes
    whole, and its pieces outside the strip come back."""
    ops = [o for new in sp.ops.values() for o in new]
    for u in sorted({u.split("#")[0] for n in sp.ops
                     for u in sp.moved.get(n, [])}):
        ops.append({"op": "remove", "uuid": u})
        ops += [{"op": "add_track", "start": list(p.shape.coords[0]),
                 "end": list(p.shape.coords[-1]), "width": p.width,
                 "layer": p.layer, "net": p.net} for p in stay.get(u, ())]
    return ops


def open_way(bg, rules, layers, net: str, push: float, grid: float,
             fixed, spokes=()) -> list[dict]:
    """The net's way when every track that may move yields, at `push` for each
    one crossed: its ops, or [] when the copper that stays leaves none."""
    pads = [p.copper_center for p in bg.pads_of(net=net)]
    if not pads:
        return []
    window = box(*MultiPoint(pads).bounds).buffer(MARGINS[-1],
                                                  join_style="mitre")
    loose = {it.uuid for it in [*bg._tracks, *bg._vias] if not it.locked
             and (it.net == net or it.net not in fixed)}
    sp = route_spot.Spot(bg, rules, window.bounds, layers, grid, loose, {},
                         log=lambda s: None, same=True, spokes=spokes)
    sp.route(net, push)
    return [] if net in sp.failed else sp.ops[net]


def shut(bg, rules, layers, net: str, grid: float, fixed, q: dict) -> bool:
    """No search can help: even with every movable track gone the net is no
    better than now."""
    way = open_way(bg, rules, layers, net, 0.0, grid, fixed)
    kept = sum(t.length for t in bg.tracks_of(net=net) if t.locked)
    ideal = q[net]["ideal_mm"]
    return not way or RANK[check_detours.grade(_track_mm(way) + kept, ideal)] \
        >= RANK[check_detours.grade(q[net]["length_mm"], ideal)]


def squeeze(bg, rules, layers, net: str, push: float, grid: float, fixed,
            q: dict, deadline: float, found=(), spokes=()) -> dict | None:
    """As `attempt`, for a crowd with no room to lay a whole track again: find
    the net's way as if every movable track would yield, then move only the
    pieces of its neighbours beside that way. A neighbour that can't be laid
    again, or comes out a worse finding than in `found`, is a wall next time."""
    best = None
    walls = set(fixed)
    own = sum(t.length for t in bg.tracks_of(net=net) if not t.locked)
    for _ in range(FREEZES):
        way = open_way(bg, rules, layers, net, push, GRIDS[0], walls, spokes)
        if not way or _track_mm(way) >= own:
            return best
        strip = unary_union([
            LineString([o["start"], o["end"]]) if o["op"] == "add_track"
            else Point(o["at"]) for o in way]).buffer(REACH)
        seen: list = []
        for _ in range(STAGES):
            part, free, stay = cut(bg, strip, net, walls, 2 * grid)
            sp = route_spot.Spot(part, rules, strip.buffer(.5).bounds, layers,
                                 grid, free, {}, log=lambda s: None, same=True,
                                 spokes=spokes)
            conf = sp.solve([net], STAGE_ROUNDS, deadline, push, even=True)
            if time.monotonic() > deadline or not conf and not sp.failed:
                break
            crossing, unreached = sp.last
            if seen and len(crossing) > SPREADS:
                return best
            seen.append((len(conf), {x.net for a, b, _ in conf
                                     for x in (a, b)} | set(sp.failed)))
            if len(seen) > 2 and seen[-1] == seen[-2] == seen[-3]:
                break
            # more room, but only at the spots where it is stuck
            at = [a.shape.intersection(b.shape.buffer(need))
                  for a, b, need in crossing]
            for n in unreached:
                for group in sp.terminals(n):
                    small = min(group, key=lambda o: sum(
                        p.area for ps in o.values() for p in ps))
                    at += [p for ps in small.values() for p in ps
                           if p.length < ISLAND]
            strip = unary_union([strip, *(g.buffer(REACH) for g in at
                                          if not g.is_empty)])
        stuck = set(sp.failed) | {x.net for a, b, _ in conf for x in (a, b)}
        got = _settle(sp, part, free, net, conf, q, deadline)
        if got:
            stuck = {n for n, g in got["grades"].items() if n != net
                     and RANK[g] > RANK[dict(found).get(n)]}
            if best is None or not stuck:
                best = {**got, "margin": REACH, "grid": grid,
                        "ops": strip_ops(sp, bg, stay)}
        if stuck <= {net} or time.monotonic() > deadline:
            return best
        walls |= stuck - {net}
    return best


_JOB: tuple = ()                # one net's search, read by the forked workers


def _one(spec: tuple) -> dict | str | None:
    kind, size, mates = spec
    bg, rules, layers, net, grid, fixed, q, deadline, was, spokes = _JOB
    end = min(deadline, time.monotonic() + TRY_S)
    if time.monotonic() >= deadline:
        got = None
    elif kind == STRIP:
        got = squeeze(bg, rules, layers, net, size, grid, fixed, q, end,
                      was, spokes)
    else:
        if kind == ALONE:
            fixed = {it.net for it in [*bg._tracks, *bg._vias]} - {net}
        got = attempt(bg, rules, layers, net, size, grid, fixed, q, end, mates,
                      spokes)
    return got or (LATE if time.monotonic() > end else None)


def tries(bg, rules, layers, net, grid, fixed, q, found, deadline,
          jobs: int = 1, kind: str = BOX,
          spokes=()) -> tuple[list[dict], str]:
    """The tries worth a DRC, best first, and why there is none. `kind`: the
    net ALONE, squeezed through (STRIP) or in boxes. `spokes`: as `attempt`."""
    global _JOB
    was = {n: v["severity"] for n, v in found.items()}
    _JOB = (bg, rules, layers, net, grid, fixed, q, deadline, was, spokes)
    others = tuple(n for n in sorted(found) if n != net and n not in fixed)
    specs = {ALONE: [(ALONE, MARGINS[-1], ())],
             STRIP: [(STRIP, p, ()) for p in PUSH],
             BOX: [(BOX, m, mates) for m in MARGINS
                   for mates in ((others, ()) if others else ((),))]}[kind]
    if jobs > 1:    # a lone one too: the kernel may kill it for its memory
        # not a Pool: its map() waits for ever for a worker the kernel killed
        with ProcessPoolExecutor(
                jobs, multiprocessing.get_context("fork")) as pool:
            got = list(pool.map(_one, specs))
    else:
        got = [_one(x) for x in specs]
    late = got.count(LATE)
    why = "no short way with its neighbours held still" if kind == ALONE \
        else f"no {kind} found a short way"
    if late:
        why = LATE if time.monotonic() > deadline else \
            f"{late} of {len(specs)} {NAMES[kind]} ran past {TRY_S:g} s"
    got = [t for t in got if t != LATE]
    out = []
    for t in got:
        if t and t["gain"] > 0 and RANK[t["grades"][net]] < RANK[was[net]] \
                and all(RANK[g] <= RANK[was.get(n)]
                        for n, g in t["grades"].items()):
            out.append(t)
    return sorted(out, key=lambda t: (
        sum(RANK[g] - RANK[was.get(n)] for n, g in t["grades"].items()),
        -t["gain"]))[:TRIES], why


def loose_ends(before: dict, after: dict) -> set[str]:
    """The nets with more dangling tracks or vias than before."""
    was, now = (Counter(v.get("net") for v in d.get("violations", [])
                        if v["check"] in ("track_dangling", "via_dangling"))
                for d in (before, after))
    return {n for n, k in now.items() if n and k > was[n]}


def why_not(net: str, before: dict, after: dict) -> str | None:
    """None when the reroute of `net` is kept, as far as DRC and the score
    say. Each side: {drc, score, found}."""
    from route_improve import judge_round  # it imports this module
    rank = {side: {n: RANK[v["severity"]] for n, v in s["found"].items()}
            for side, s in (("was", before), ("now", after))}
    if rank["now"].get(net, 0) >= rank["was"].get(net, 0):
        return f"{net} is still as long"
    worse = sorted(n for n, r in rank["now"].items()
                   if r > rank["was"].get(n, 0))
    if worse:
        return "made long: " + ", ".join(worse)
    return judge_round(before["drc"], after["drc"], before["score"] or 0.0,
                       after["score"] or 0.0)


def clear_staged(cli: Path, staged: Path, cons, pro, *, classes=CLASSES,
                 keep=(), free=(), seconds: float = 600.0, parity: bool = False,
                 refill: bool = True, layers: str = "auto", drc=None,
                 jobs: int = JOBS, log=None) -> dict:
    """The pass on a staged board, in place."""
    t0 = time.monotonic()
    log = log or (lambda s: None)

    def read(known=None) -> tuple:
        if known is None:
            if refill:
                kc.run_drc(cli, staged, refill=True, save_board=True)
            known = kc.run_drc(cli, staged, parity=parity,
                               all_track_errors=True)
        bg = geom.BoardGeom.from_file(staged)
        q = rq.score_board(bg, cons, pro)
        return bg, q["nets"], {"drc": known, "score": q["score"],
                               "found": findings(bg, cons, pro)}

    from route_improve import stopped_counting  # it imports this module
    bg = geom.BoardGeom.from_file(staged)
    todo = worst_first(findings(bg, cons, pro), classes, set(keep))
    facts: dict = {"tried": len(todo), "cleared": [], "left": []}
    if not todo:
        return {**facts, "drc": drc}
    bg, q, now = read(drc)
    full = stopped_counting(now["drc"])
    if full:        # no try could be judged
        return {**facts, "drc": now["drc"], "left": [
            {"net": n, "before_mm": now["found"][n]["length_mm"],
             "ideal_mm": now["found"][n]["ideal_mm"], "reason": full}
            for n in todo]}
    # minutes on a board with big pours, so it runs beside the first searches
    with first_currents(staged, cons) as first, tempfile.TemporaryDirectory(
            prefix="detours_", dir=staged.parent) as tmp:
        return _clear(cli, staged, cons, facts, read, (bg, q, now), first,
                      Path(tmp), classes, keep, free, t0, seconds, parity, refill,
                      layers, jobs, log)


@contextlib.contextmanager
def first_currents(staged: Path, cons):
    """A call that gives `currents` of the board as it is now, read on a copy
    of its own in another process."""
    if not (cons or {}).get("power"):
        yield lambda: ({}, {})
        return
    own = staged.parent / "first_currents"
    own.mkdir(exist_ok=True)
    for f in staged.parent.glob(staged.stem + ".*"):
        if f.is_file():
            shutil.copy2(f, own / f.name)
    # a bare process and a pipe: an executor's threads and the forks that the
    # searches make don't go together
    fork = multiprocessing.get_context("fork")
    out, back = fork.Pipe(duplex=False)
    job = fork.Process(daemon=True, target=lambda: back.send(
        currents(own / staged.name, cons)))
    job.start()
    back.close()

    def first() -> tuple:
        try:
            return out.recv()
        except EOFError:                # killed: out of memory, most likely
            return currents(own / staged.name, cons)
    try:
        yield first
    finally:
        job.terminate()                 # nothing asked for it, or it is done
        job.join()
        out.close()
        shutil.rmtree(own, ignore_errors=True)


def tracked_planes(bg, layers: str) -> dict[str, float]:
    """Inner layers this run keeps off though they carry track already, with
    the mm on each: the board file calls them power, and someone routed there."""
    on = set(rf.routable_layers(bg, layers))
    mm = {layer: sum(t.length for t in bg.tracks_of(layer=layer))
          for layer in bg.copper_layers[1:-1] if layer not in on}
    return {layer: round(n, 1) for layer, n in mm.items() if n >= 1}


def spare_layers(cons, tracked) -> list[str]:
    """Those of `tracked_planes` a long net may still use: the constraints say
    which layers are planes, and this isn't one. No list says nothing."""
    planes = (cons or {}).get("planes")
    if not isinstance(planes, list):
        return []
    named = {p.get("layer") for p in planes if isinstance(p, dict)}
    return [layer for layer in tracked if layer not in named]


def _clear(cli, staged, cons, facts: dict, read, start: tuple, first, tmp,
           classes, keep, free, t0: float, seconds: float, parity: bool,
           refill: bool, layers: str, jobs: int, log) -> dict:
    """clear_staged's searches. `start`: what `read` gave; `first`: see
    first_currents. `tmp`: a directory for its copies of the board."""
    import route_edit
    bg, q, now = start
    amps = None
    # read once: a search never adds any
    spare_of = spare_on(staged, bg)
    spare = {n for n in q if n not in free and spare_of(n) > SPARE_MM}
    from part_repair import layer_names, starved_pads  # as route_improve
    backup = tmp / "backup.kicad_pcb"
    # for each reroute in facts["cleared"]: the board before it, the net, the
    # way it was found and the try. check_current has passed the first `sure`
    kept: list[tuple] = []
    sure = 0
    refused: dict[str, str] = {}    # a try it didn't pass, and why
    off = tracked_planes(bg, layers)
    extra = spare_layers(cons, off) if layers in ("", "auto") else []
    legs: Counter | None = None     # `returns` of the board as it is
    if off := {k: mm for k, mm in off.items() if k not in extra}:
        facts["layers_left_out"] = off
        log("not routed on, though tracked: " + ", ".join(
            f"{layer} ({n:g} mm)" for layer, n in off.items())
            + "; route_detours --layers can open them")
    left: dict[str, dict] = {}
    closed: set[tuple] = set()
    held: set[tuple] = set()    # (ref, pad, layer) a try left short of spokes

    def key(t: dict) -> str:
        return json.dumps(t["ops"], sort_keys=True, default=str)

    def settle() -> bool:
        """check_current on the board as it is. It takes minutes on a big
        power board, so it reads the reroutes together, and only when one of
        them left a net too little copper looks for which. True: that one and
        those after it are undone."""
        nonlocal bg, q, now, amps, legs, sure
        cleared = facts["cleared"]
        if len(cleared) == sure:
            return False
        amps = amps or first()
        facts["current_not_judged"] = amps[1]

        def thin(n: int) -> list[str]:
            if n < len(kept):
                shutil.copy2(kept[n][0], staged)
            return sorted(thinner(amps, currents(staged, cons)))
        bad = len(cleared)
        if not (worse := thin(bad)):
            sure = bad
            return False
        while bad - sure > 1:
            mid = (sure + bad) // 2
            if w := thin(mid):
                bad, worse = mid, w
            else:
                sure = mid
        before, net, way, tried = kept[sure]
        shutil.copy2(before, staged)
        bg, q, now = read()
        legs = None
        refused[tried] = reason = THIN + ", ".join(worse)
        left[net] = {**{k: cleared[sure][k] for k in (
            "net", "before_mm", "ideal_mm")}, "reason": reason, "judged": True}
        log(f"{net}: put back, with {len(cleared) - sure - 1} after it "
            f"({reason})")
        del cleared[sure:], kept[sure:]
        # what was tried on a board that is gone is tried again
        for k in [k for k, n in seen.items() if n > sure or k == (net, way)]:
            del seen[k]
        return True

    def judge(net: str, t: dict, row: dict, way: tuple) -> str | None:
        """Read a try on the staged board. None: it is kept."""
        nonlocal bg, q, now, legs
        legs2 = None
        try:
            route_edit.apply_ops(staged, t["ops"])
            bg2, q2, after = read()
            loose = loose_ends(now["drc"], after["drc"]) & set(t["grades"])
            if loose:
                # joined on its body, a kept track leaves its old tail
                n, swept = rf.sweep_dangling(
                    cli, staged, loose, after["drc"], parity=parity,
                    refill=refill, facts={})
                if n:
                    bg2, q2, after = read(swept)
            reason = why_not(net, now, after)
            # a project may ignore KiCad's dangling checks
            if reason is None:
                was, is_ = spare_on(backup, bg), spare_on(staged, bg2)
                if ends := sorted(n for n in t["grades"]
                                  if is_(n) > max(SPARE_MM, was(n))):
                    reason = STUB + ", ".join(ends)
            held.update(p[:3] for p in starved_pads(
                now["drc"], after["drc"], layer_names(bg2)) if p[2])
            if reason is None and way[2]:
                legs2 = returns(staged, cons)
                if new := sorted(f"{kind} on {n}" for n, kind in legs2 - legs):
                    reason = CUTS + ", ".join(new)
        except CheckError as exc:
            reason = f"edit refused: {str(exc)[:200]}"
        if reason is None:
            bg, q, now, legs = bg2, q2, after, legs2
            if way[2] and (used := sorted({o["layer"] for o in t["ops"]
                               if o["op"] == "add_track"} & set(extra))):
                row["opened"] = used
            row.update(after_mm=q[net]["length_mm"], margin_mm=t["margin"],
                       moved=sorted(n for n in t["grades"] if n != net))
            before = tmp / f"before{len(kept)}.kicad_pcb"
            shutil.copy2(backup, before)
            kept.append((before, net, way, key(t)))
            facts["cleared"].append(row)
            log(f"{net}: {row['before_mm']:.1f} -> {row['after_mm']:.1f} mm"
                f" ({len(row['moved'])} neighbours moved)")
            return None
        return reason

    def clear(net: str, way: tuple) -> bool:
        nonlocal legs
        kind, grid, opened = way
        old = now["found"][net]
        row = {"net": net, "before_mm": old["length_mm"],
               "ideal_mm": old["ideal_mm"]}
        rules = rf.board_rules(staged, bg, min_width=0.127, margin=0.01)
        on = rf.routable_layers(bg, layers)
        if opened:
            on = [x for x in bg.copper_layers if x in on or x in extra]
        fixed = fixed_nets(staged, bg, rules, q, classes, keep, on, spare)
        if net in fixed:
            left[net] = {**row, "reason": f"it stays: {fixed[net]}"}
            return False
        try:
            if (net, grid, opened) not in closed and shut(
                    bg, rules, on, net, grid, fixed, q):
                closed.add((net, grid, opened))
                log(f"{net}: {SHUT} at a {grid:g} mm grid")
        except (CheckError, OSError, MemoryError,
                subprocess.SubprocessError):
            pass                            # the tries below say why
        if (net, grid, opened) in closed:
            left.setdefault(net, {**row, "reason": SHUT})
            return False
        if opened and legs is None:
            legs = returns(staged, cons)
        shutil.copy2(staged, backup)
        said = None
        for _ in range(HOLDS):
            hold = frozenset(held)
            try:
                found, reason = tries(bg, rules, on, net, grid, fixed, q,
                                      now["found"], t0 + seconds, jobs, kind,
                                      hold)
            except (CheckError, OSError, MemoryError, BrokenProcessPool,
                    subprocess.SubprocessError) as exc:
                # the search couldn't run (no C compiler, out of memory): the
                # board is as it was, and route_improve's rounds still can
                found, reason = [], f"{type(exc).__name__}: {exc}"[:200]
            for t in found:
                reason = said = refused.get(key(t)) or judge(net, t, row, way)
                if reason is None:
                    return True
                shutil.copy2(backup, staged)
            # a pad KiCad found starved keeps its spokes in the next search
            if held == hold or time.monotonic() - t0 > seconds:
                break
        if said:
            reason, found = said, [None]
        # what KiCad or a check said of a try beats "no box found ..."
        if net in left and not found and left[net].get("judged"):
            reason = left[net]["reason"]
            found = [None]
        left[net] = {**row, "reason": reason, "judged": bool(found)}
        log(f"{net}: still {row['before_mm']:.1f} mm at a {grid:g} mm grid "
            f"({reason})")
        return False

    # The net alone takes seconds, a strip up to a minute, and on a crowded
    # board the boxes take all the time there is. An error gets the first two,
    # inner layers too, before a warning gets anything. A net that found no
    # way is tried again once another has moved.
    turns = [("error", (kind, g, o)) for kind in (ALONE, STRIP)
             for o in ((False, True) if extra else (False,)) for g in GRIDS]
    turns += [("warning", w) for _, w in turns if not w[2]]
    turns += [(None, (BOX, g, False)) for g in GRIDS]
    seen: dict[tuple, int] = {}
    again = True
    while again:
        again = False
        for severity, way in turns:
            for net in worst_first(now["found"], classes, set(keep)):
                n = len(facts["cleared"])
                if net not in now["found"] or seen.get((net, way)) == n:
                    continue    # cleared with another, or nothing is new
                if severity not in (None, now["found"][net]["severity"]):
                    continue
                seen[net, way] = n
                if time.monotonic() - t0 > seconds:
                    if not left.get(net, {}).get("reason", "").startswith(
                            ("it stays", THIN)):
                        left[net] = {
                            "net": net, "reason": LATE,
                            "before_mm": now["found"][net]["length_mm"],
                            "ideal_mm": now["found"][net]["ideal_mm"]}
                elif clear(net, way):
                    again = True
        again = again or settle()
    facts["left"] = [{k: v for k, v in r.items() if k != "judged"}
                     for n, r in left.items() if n in now["found"]]
    if used := {k for r in facts["cleared"] for k in r.get("opened", ())}:
        facts["layers_opened"] = {
            k: round(sum(t.length for t in bg.tracks_of(layer=k)), 1)
            for k in sorted(used)}
    return {**facts, "drc": now["drc"],
            "seconds": round(time.monotonic() - t0, 1)}


def run(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--constraints", default=None)
    ap.add_argument("--classes", default=",".join(CLASSES),
                    help="net classes it may move (route_quality's names)")
    ap.add_argument("--keep-net", action="append", default=[],
                    help="never move this net (repeatable)")
    ap.add_argument("--free-net", action="append", default=[],
                    help="move this net though it has a loop, a stub or a "
                         "test via, which are lost (repeatable)")
    ap.add_argument("--layers", default="auto")
    ap.add_argument("--seconds", type=float, default=600.0,
                    help="start no new search after this long; the up to "
                         "three tries it found are still read with KiCad, and "
                         "check_current reads the board at the end, minutes "
                         "more on a big power board")
    ap.add_argument("--jobs", type=int, default=JOBS,
                    help="boxes searched side by side")
    ap.add_argument("--dry-run", action="store_true",
                    help="work on the staged copy, leave the board")
    ap.add_argument("--work-dir", default=None)
    ap.add_argument("--out-report", default=None)
    args = ap.parse_args(argv)
    pcb = Path(args.pcb).resolve()
    if not pcb.is_file():
        raise CheckError(f"board not found: {pcb}")
    cli = env.find_kicad_cli()
    if cli is None:
        raise CheckError("kicad-cli not found (check_env.py)")
    import route_auto
    cons, pro = rq.load_context(pcb, args.constraints)
    work = routelib.fresh_work_dir(Path(args.work_dir).resolve()
                                   if args.work_dir
                                   else pcb.parent / SCRIPT)
    staged = route_auto._stage_board(pcb, work)
    bg = geom.BoardGeom.from_file(staged)
    facts = clear_staged(
        cli, staged, cons, pro,
        classes=[c for c in args.classes.split(",") if c],
        keep=[*known(bg, args.keep_net),
              *check_detours.declared_nets(cons, bg.nets)],
        free=known(bg, args.free_net), seconds=args.seconds, layers=args.layers, jobs=args.jobs,
        parity=staged.with_suffix(".kicad_sch").is_file(),
        refill=bool(bg.zones_of()),
        log=lambda s: print(s, file=sys.stderr, flush=True))
    final = facts.pop("drc") or {"counts": {"total": 0}}
    swapped = bool(facts["cleared"]) and not args.dry_run
    if swapped:
        routelib.swap_in(staged, pcb)
    return ({"script": SCRIPT, "status": "pass", "board": str(pcb),
             "counts": final["counts"], "violations": [],
             "facts": {**facts, "swapped": swapped, "work_dir": str(work)}},
            args.out_report)


def main(argv: list[str] | None = None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

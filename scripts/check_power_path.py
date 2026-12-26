#!/usr/bin/env python
"""check_power_path.py - how much current each power path can carry, from
the copper itself: pad -> track -> via -> pour -> pad.

check_current judges every segment and via cluster against the net's
budget one at a time. That answers "is this piece wide enough for the
budget", not "what does the chain from the connector to the switch carry",
and a budget written low (0.5 A on a 5 A VBUS) passes 0.25 mm tracks and
two vias at every layer change. This builds the net's copper as a flow
network and computes the maximum current from the source part's pads to
each power part's pads (max-flow = min-cut), so parallel tracks and vias
add up and the narrowest cross-section anywhere on the way is found:

  track segment   an edge of capacity I(width, layer copper, dT) - the
                  IPC-2152 width table check_current uses, inverted
  via             an edge per layer it lands on, from that layer's copper
                  to its barrel, of capacity --via-amps or I(barrel): the
                  plated barrel's cross-section (pi x drill x plating) read
                  as a track of the same section, so a current crossing
                  layers passes one barrel and a current staying on a
                  layer does not
  pad, pour fill  no limit (pour necks are check_current's pour-neck
                  rule; a thermal-relief spoke is not modelled here)
  joins           a track end in a pad, via or fill, a track end on
                  another track's body (a T-junction), a via in a pad or
                  fill, a via on a track's body (its centre in the
                  track's copper, or the track's centreline through its
                  pad), a track passing through a pad (its centreline
                  through the pad, or the pad's centre in its copper),
                  a pad in a fill, two track ends overlapping, a track drawn
                  over another. Copper drawn twice is one piece of copper:
                  where two tracks run over one another they carry what their
                  joint outline does. A track end that covers part of a pad
                  with its centre outside it, or that only grazes another
                  track's end, joins through the overlap's width only

The min cut is reported as the bottleneck: the tracks (width, layer) and
via barrels that together carry the whole path's capacity. A path is
judged against the current it must carry: constraints.json's
"power_paths" [{net, from, to, current_a, dt_c?}], or each power net's
budget (constraints "power" current_a; below 0 is refused) from the net's
source (below) to every other power part on it (those kinds, ICs with two or
more pads on the net, a regulator, eFuse or load switch fed through one pin,
and any part in the entry's "loads"). A part is judged at less than the whole
budget where its own draw is known: the entry's "loads", its other net's budget
(a bead, a shunt), or its output's current (an eFuse; a buck's scaled by the
two "voltages"). Current sense taps are skipped, and ground is check_current's.

Loads with a known draw are then judged together, all drawing at once: two
2.44 A parts that each pass alone may share a join that carries 3.7 A. Copper
two or more of them share must carry their sum, or the rail's budget if that
is less. Where no part is judged at the whole budget and some part's draw is
not known, the copper leaving the source must carry the budget. `--path NET:FROM:TO:A` adds one from the command line.
A USB PD input is judged at its contract too: every VBUS-named net a
connector feeds, from the connector to each power part, at
constraints.json's "pd_source": {"contract_a": 5} - or, when the board
carries a PD sink controller (CH224, IP2721, HUSB238, STUSB4500...) and
declares no contract, at 3 A (USB-C's ceiling without an e-marked 5 A
cable), as a derived warning. A budget written low (0.5 A on a 5 A VBUS)
is exactly what this is for.

A declared power_paths current also flows through the series part at the
path's end: a shunt, inductor, fuse or bead has the same current on its other
net, whether or not the list names that net (hc-power: "+12V from R104", and
IL_A from L10 to R104 was 0.2 mm at 12.5 A). So the path carries on to the next
part while the other net has exactly one more power part, and each hop is
judged as a declared path (origin "series from ..."). Parts in parallel between
the same two nets split the current. Where the net fans out to several power
parts the walk stops: the share of each is not known. Pass --no-series to judge the
list alone.

A budget in "power" is the whole rail's, not what one branch passes, so it
crosses a series part to a net the list leaves out only where all of it must:
the far side is a regulator's, eFuse's or load switch's output, or the rail's
other parts are all connectors (origin "... budget through R1"). An eFuse's
output net before its shunt was on no list and carried 7.5 A in 0.2 mm.
"unlisted_nets" names the power-looking nets nothing judges, "not_judged" the
parts left out and why.

Findings (kind; severity):
  path_capacity   the path carries less than its current (error; a warning
                  when the current was derived, not declared), or less than
                  --margin x its current (warning, default 1.25; a current
                  from a "power" budget is already the rail's largest and is
                  judged as it stands, with no margin)
  path_shared     the copper several loads share, or all that leaves the
                  source, carries less than they draw together (error)
  path_open       no copper path from the source to the part (error)
  source_unknown  nothing on the rail is known to feed it, so the current was
                  judged from a guess or not at all (error). Not raised where
                  every track and via of the net carries the budget by itself:
                  then it does not matter where the current comes in
  input_unfused   a power input connector or a battery reaches a load with no
                  fuse, PTC, eFuse or current-limited switch on the way
                  (warning; lib/input_fuse.py has the rules). Read from the
                  netlist: "inputs" lists each input, what protects it and
                  what it reaches bare, or why nothing was judged
A rail's source is the part its power entry names ("source": "J1", or a list),
else the regulator, eFuse or load switch whose output pin is on it (or the
inductor or shunt after one), else the likeliest part by its kind: an inductor,
a transistor, a fuse, then a connector, battery or supply module, a low-ohm
resistor. With none of those it is the diode or bead that brings another
supplied net's current here. A part in the entry's "loads" is not taken as the
source unless nothing else can be. An IC with no known output is a guess:
"not_judged" says so, and source_unknown asks for the name.

CLI: --pcb board.kicad_pcb [--constraints constraints.json]
     [--netlist board.net]
     [--path VBUS:J1:Q1:5] [--via-amps 1.0] [--plating-mm 0.020]
     [--dt 10] [--margin 1.25] [--out report.json]
Exit 0 pass / 1 violations / 2 error.
"""
from __future__ import annotations

import argparse
import dataclasses
import functools
import heapq
import math
import re
import sys
from collections import deque
from pathlib import Path

from shapely import STRtree
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import check_current  # noqa: E402
import check_ratings  # noqa: E402
import checklib  # noqa: E402
import engcalc  # noqa: E402
import geom  # noqa: E402
import input_fuse  # noqa: E402
import power_corridor  # noqa: E402

SCRIPT = "check_power_path"
INF = 1e9
TOL = 0.05
SNAP = 3
PLATING_MM = check_current.PLATING_MM
amps_for_width = check_current.amps_for_width
via_amps = check_current.barrel_amps
DT_DEFAULT = 10.0
MARGIN = 1.25
PARALLEL = 0.2           # sine of the angle two overlapping tracks may make
IN_LINE = 0.005          # mm off a straight line and still on it
JOINED = 0.95            # of the narrower track: two ends joined in full
MAX_CUTS = 50            # necks one behind the other, looked for on a rail
SUPPLIES = ("BT", "BAT", "PS")
CONNECTORS = ("J", "CN", "P", "USB", "TB", "CON", "DC")
# the likeliest source of a rail first; connectors and batteries rank alike
SOURCE_RANK = {"L": 0, "Q": 1, "F": 2, **dict.fromkeys(SUPPLIES, 3),
               **dict.fromkeys(CONNECTORS, 3), "R": 4}
IC_KINDS = ("U", "IC")
PASSIVE = ("C", "TP", "H", "MH")
SHUNT_OHMS = 0.1
DEFAULT_PD_A = 3.0       # USB-C's ceiling without a 5 A e-marked cable
PD_SINK_RE = re.compile(r"CH22[1-4]|IP27\d\d|HUSB23\d|STUSB4500|TPS2575|"
                        r"FUSB302|AP3377\d|CYPD3177|WT2003|PD.?SINK", re.I)


# ------------------------------------------------------------------ graph

class Flow:
    """Dinic max-flow on an undirected capacity graph."""

    def __init__(self):
        self.idx: dict = {}
        self.adj: list[list[int]] = []
        self.to: list[int] = []
        self.cap: list[float] = []
        self.tag: list = []

    def node(self, n) -> int:
        if n not in self.idx:
            self.idx[n] = len(self.adj)
            self.adj.append([])
        return self.idx[n]

    def edge(self, a, b, cap: float, tag=None, back=None) -> None:
        """Copper carries both ways; `back` is the capacity from b to a
        where it is not the same (0 for a one-way edge)."""
        u, v = self.node(a), self.node(b)
        if u == v:
            return
        for x, y, c in ((u, v, cap), (v, u, cap if back is None else back)):
            self.adj[x].append(len(self.to))
            self.to.append(y)
            self.cap.append(c)
            self.tag.append(tag)

    def drop_edges(self, mark: int) -> None:
        """Remove every edge added since len(self.to) was `mark`."""
        for e in range(len(self.to) - 1, mark - 1, -1):
            self.adj[self.to[e ^ 1]].pop()
        del self.to[mark:], self.cap[mark:], self.tag[mark:]

    def maxflow(self, s, t) -> tuple[float, list]:
        sys.setrecursionlimit(max(sys.getrecursionlimit(), 4 * len(self.adj) + 1000))
        """(flow, min-cut tags) from node s to node t; caps are consumed."""
        if s not in self.idx or t not in self.idx:
            return 0.0, []
        S, T = self.idx[s], self.idx[t]
        cap = list(self.cap)
        total = 0.0
        n = len(self.adj)
        while True:
            level = [-1] * n
            level[S] = 0
            q = deque([S])
            while q:
                u = q.popleft()
                for e in self.adj[u]:
                    if cap[e] > 1e-12 and level[self.to[e]] < 0:
                        level[self.to[e]] = level[u] + 1
                        q.append(self.to[e])
            if level[T] < 0:
                break
            it = [0] * n

            def push(u, f):
                if u == T:
                    return f
                while it[u] < len(self.adj[u]):
                    e = self.adj[u][it[u]]
                    v = self.to[e]
                    if cap[e] > 1e-12 and level[v] == level[u] + 1:
                        d = push(v, min(f, cap[e]))
                        if d > 0:
                            cap[e] -= d
                            cap[e ^ 1] += d
                            return d
                    it[u] += 1
                return 0.0

            while True:
                f = push(S, INF * 10)
                if f <= 1e-12:
                    break
                total += f
        seen = [False] * n
        seen[S] = True
        q = deque([S])
        while q:
            u = q.popleft()
            for e in self.adj[u]:
                if cap[e] > 1e-12 and not seen[self.to[e]]:
                    seen[self.to[e]] = True
                    q.append(self.to[e])
        self.seen = seen          # the source's side of the cut
        cut = []
        for u in range(n):
            if not seen[u]:
                continue
            for e in self.adj[u]:
                if not seen[self.to[e]] and self.tag[e] is not None \
                        and self.cap[e] < INF:
                    cut.append(self.tag[e])
        return total, cut


def overlap_width(ra: float, rb: float, d: float) -> float:
    """How wide two discs overlap, across the line between their centres."""
    if d >= ra + rb:
        return 0.0
    if d * d <= abs(ra * ra - rb * rb):      # the small one's middle is inside
        return 2 * min(ra, rb)
    x = (d * d + ra * ra - rb * rb) / (2 * d)
    return 2 * math.sqrt(max(ra * ra - x * x, 0.0))


def _chained(near: dict, a, b, wide: float, limit: float) -> bool:
    """Is `b` within `limit` mm of `a` along copper at least `wide` wide?
    `near` holds {node: [(node, length, width)]}."""
    best, todo = {a: 0.0}, [(0.0, 0, a)]
    while todo:
        far, _k, n = heapq.heappop(todo)
        if n == b:
            return True
        for m, length, width in near.get(n, ()) if far <= best[n] else ():
            to = far + length
            if width >= wide and to <= limit and to < best.get(m, INF):
                best[m] = to
                heapq.heappush(todo, (to, len(best), m))
    return False


def _snap(xy):
    return (round(xy[0], SNAP), round(xy[1], SNAP))


def _curves(arcs) -> list:
    """The curved tracks without those that others already cover: an arc drawn
    twice, from either end, or as its two halves as well, is one arc's copper.
    The widest is kept, then the longest. An arc is held here as a run of
    points, so one on another strays from it by a hair."""
    kept: list = []
    for t in sorted(arcs, key=lambda t: (-t.width, -t.length)):
        under = [k.shape for k in kept if k.layer == t.layer]
        if not under or t.shape.difference(unary_union(under).buffer(
                t.width / 10)).length > TOL:
            kept.append(t)
    return kept


def _merged(tracks) -> tuple[list, list]:
    """The tracks with the pieces of one straight line as one track, and for
    each the distances along it where a piece ended. A router may draw a line
    as short pieces that each cover half of the next, or draw it twice: that
    is one track's copper, and the pieces are not ways past one another.
    Same layer, same width, on one line and touching; a gap stays a gap.
    Curves: see _curves."""
    out = _curves([t for t in tracks if len(t.shape.coords) != 2])
    joints, groups = [[] for _t in out], {}
    for t in tracks:
        if len(t.shape.coords) == 2:
            groups.setdefault((t.layer, t.width), []).append(t)
    for group in groups.values():
        group.sort(key=lambda t: -t.length)
        tree, used = STRtree([t.shape for t in group]), set()
        for i, t in enumerate(group):
            if i in used:
                continue
            used.add(i)
            (ax, ay), (bx, by) = t.shape.coords
            ux, uy = (bx - ax) / t.length, (by - ay) / t.length
            # the ends on the line so far, as {distance along it: point}
            on = {0.0: (ax, ay), t.length: (bx, by)}
            grown = True
            while grown:
                grown = False
                lo, hi = min(on), max(on)
                line = LineString([on[lo], on[hi]])
                # only pieces that touch the line, so a gap stays a gap
                for j in map(int, tree.query(line.buffer(IN_LINE))):
                    if j in used:
                        continue
                    at = [((x - ax) * ux + (y - ay) * uy,
                           (y - ay) * ux - (x - ax) * uy, (x, y))
                          for x, y in group[j].shape.coords]
                    if any(abs(off) > IN_LINE for _d, off, _xy in at):
                        continue
                    used.add(j)
                    on.update((d, xy) for d, _off, xy in at)
                    lo, hi, grown = min(on), max(on), True
            lo, hi = min(on), max(on)
            out.append(t if len(on) == 2 else dataclasses.replace(
                t, shape=LineString([on[lo], on[hi]])))
            joints.append([d - lo for d in sorted(on)[1:-1]])
    return out, joints


def _over(t, u):
    """Where track `u` lies along `t` with their copper overlapping: (start,
    end) as distances along t, or None. Straight tracks within about 11
    degrees of each other; for curves see _curves."""
    a, b = list(t.shape.coords), list(u.shape.coords)
    if len(a) != 2 or len(b) != 2:
        return None
    if min(t.length, u.length) <= TOL:
        return None
    (ax, ay), (bx, by) = a
    ux, uy = (bx - ax) / t.length, (by - ay) / t.length
    (cx, cy), (dx, dy) = b
    if abs(ux * (dy - cy) - uy * (dx - cx)) > PARALLEL * u.length:
        return None
    (s0, o0), (s1, o1) = (((x - ax) * ux + (y - ay) * uy,
                           (y - ay) * ux - (x - ax) * uy) for x, y in b)
    lo, hi = max(0.0, min(s0, s1)), min(t.length, max(s0, s1))
    slope, reach = (o1 - o0) / (s1 - s0), (t.width + u.width) / 2 - TOL
    if abs(slope) > 1e-9:  # only as far as the two still overlap
        ends = [s0 + (off - o0) / slope for off in (-reach, reach)]
        lo, hi = max(lo, min(ends)), min(hi, max(ends))
    if hi - lo <= TOL:
        return None
    mid = abs(o0 + ((lo + hi) / 2 - s0) * slope)
    return (lo, hi) if mid < reach else None


def doubled(tracks) -> dict:
    """{track index: {other's index: (start, end) along the first}} for the
    tracks of a net drawn over one another."""
    out = {}
    if len(tracks) < 2:
        return out
    tree = STRtree([t.shape for t in tracks])
    widest = max(t.width for t in tracks)
    for i, t in enumerate(tracks):
        for j in map(int, tree.query(t.shape.buffer((t.width + widest) / 2))):
            if j != i and tracks[j].layer == t.layer:
                span = _over(t, tracks[j])
                if span and _over(tracks[j], t):
                    out.setdefault(i, {})[j] = span
    return out


def _heap(over, i) -> set:
    """Every track that lies over track i, or over one that does."""
    seen, todo = {i}, [i]
    while todo:
        for j in over.get(todo.pop(), ()):
            if j not in seen:
                seen.add(j)
                todo.append(j)
    return seen


def _added_amps(tracks, heap, i, at, amps) -> float:
    """What track i adds at the point `at` of it to the copper of the tracks
    drawn over it: two 0.3 mm tracks on one line are 0.3 mm of copper, and
    0.1 mm apart they are 0.4 mm. The widest counts first, whole; each other
    adds the current of the wider strip less that of the strips it joins.
    `amps` is the current a width carries."""
    t = tracks[i]
    (ax, ay), (bx, by) = t.shape.coords
    ux, uy = (bx - ax) / t.length, (by - ay) / t.length
    strips = []
    for j in heap:
        o = tracks[j]
        if j == i or (-o.width, j) > (-t.width, i):
            continue
        ends = [((x - at[0]) * ux + (y - at[1]) * uy,
                 (y - at[1]) * ux - (x - at[0]) * uy)
                for x, y in o.shape.coords]
        (s0, o0), (s1, o1) = ends
        if min(s0, s1) <= 0 <= max(s0, s1) and s0 != s1:
            mid = o0 - s0 / (s1 - s0) * (o1 - o0)
            strips.append((mid - o.width / 2, mid + o.width / 2))
    before = []  # the earlier strips, overlapping ones as one
    for lo, hi in sorted(strips):
        if before and lo <= before[-1][1]:
            before[-1][1] = max(before[-1][1], hi)
        else:
            before.append([lo, hi])
    lo, hi = -t.width / 2, t.width / 2
    met = [b for b in before if b[0] <= hi and b[1] >= lo]
    whole = max([hi] + [b[1] for b in met]) - min([lo] + [b[0] for b in met])
    return max(0.0, amps(whole) - sum(amps(b[1] - b[0]) for b in met))


def build_graph(bg: geom.BoardGeom, net: str, dt_c: float,
                via_a: float | None, plating: float) -> Flow:
    g = Flow()
    cu = bg.stackup.copper_thickness
    tracks, joints = _merged([t for t in bg.tracks_of(net) if t.length > 0])
    vias = bg.vias_of(net)
    pads = bg.pads_of(net=net)
    fills = [(layer, poly) for z in bg.zones_of(net)
             for layer, polys in z.fills.items() for poly in polys]
    ends = []  # (node, xy, layer, half width)
    for t in tracks:
        for xy in (t.shape.coords[0], t.shape.coords[-1]):
            ends.append((("pt", t.layer, _snap(xy)), xy, t.layer, t.width / 2))
    line_of = [i for i in range(len(tracks)) for _end in (0, 1)]
    # a track end on another track's body (a T-junction) is copper joined
    # there, and so is a via on its body (its centre in the track's copper,
    # or the track's centreline through its pad): the track is split at the
    # end's or the via's foot
    on_track = {}  # via index -> the track nodes at its feet
    via_pts = [Point(v.at) for v in vias]
    pad_tree = STRtree([p.poly for p in pads]) if pads else None
    pad_mid = [p.poly.centroid for p in pads]
    pad_feet = []  # (track node, pad): a track passing through a pad
    over, stops = doubled(tracks), []
    near = {}  # the tracks as {node: [(node, length, width)]}, for _chained

    def link(a, b, length, width):
        near.setdefault(a, []).append((b, length, width))
        near.setdefault(b, []).append((a, length, width))

    for i, t in enumerate(tracks):
        cuts = {0.0, t.length}
        cuts.update(d for d in joints[i] if TOL < d < t.length - TOL)
        for node, xy, layer, _hw in ends:
            if layer != t.layer:
                continue
            pt = Point(xy)
            if t.shape.distance(pt) <= t.width / 2 + TOL:
                d = t.shape.project(pt)
                if TOL < d < t.length - TOL:
                    cuts.add(d)
        for span in over.get(i, {}).values():
            cuts.update(d for d in span if TOL < d < t.length - TOL)
        feet = []
        x0, y0, x1, y1 = t.shape.bounds
        for vi, v in enumerate(vias):
            reach = max(t.width, v.diameter) / 2 + TOL
            x, y = v.at
            if not v.spans(t.layer) or x < x0 - reach or x > x1 + reach \
                    or y < y0 - reach or y > y1 + reach:
                continue  # off the track's box: the exact test can't pass
            if t.shape.distance(via_pts[vi]) <= reach:
                d = t.shape.project(via_pts[vi])
                if TOL < d < t.length - TOL:
                    cuts.add(d)
                feet.append((vi, d))
        # a pad the track passes through, neither end in it (#785): its
        # centreline crosses the pad, or the pad's centre is in its copper
        through = []
        if pad_tree is not None:
            hw = t.width / 2 + TOL
            a, b = Point(t.shape.coords[0]), Point(t.shape.coords[-1])
            for pi in pad_tree.query(t.shape.buffer(hw)):
                pd = pads[pi]
                if t.layer not in pd.layers or pd.poly.distance(a) <= TOL \
                        or pd.poly.distance(b) <= TOL:
                    continue  # an end in the pad is joined below
                if t.shape.distance(pd.poly) <= TOL or \
                        t.shape.distance(pad_mid[pi]) <= hw:
                    d = t.shape.project(pad_mid[pi])
                    if TOL < d < t.length - TOL:
                        cuts.add(d)
                    through.append((pd, d))
        # a pour the centreline crosses, neither end in it: joined in the
        # middle of the crossing (an end in the pour is joined below)
        for layer, poly in fills:
            if layer != t.layer or not t.shape.intersects(poly):
                continue
            cross = t.shape.intersection(poly)
            for piece in getattr(cross, "geoms", [cross]):
                if piece.length > TOL:
                    d = t.shape.project(
                        piece.interpolate(0.5, normalized=True))
                    if TOL < d < t.length - TOL:
                        cuts.add(d)
        amps = functools.partial(
            amps_for_width, dt_c=dt_c,
            cu_mm=cu.get(t.layer, check_current.OZ1_MM))
        cap, heap = amps(t.width), _heap(over, i)
        pts = sorted(cuts)
        nodes = [("pt", t.layer, _snap(t.shape.interpolate(d).coords[0]))
                 for d in pts]
        stops.append((pts, nodes))
        for k in range(len(pts) - 1):
            link(nodes[k], nodes[k + 1], pts[k + 1] - pts[k], t.width)
        for k in range(len(pts) - 1):
            if len(heap) > 1:
                at = t.shape.interpolate((pts[k] + pts[k + 1]) / 2).coords[0]
                cap = _added_amps(tracks, heap, i, at, amps)
            if cap > 1e-6:
                g.edge(nodes[k], nodes[k + 1], cap, ("track", i))
        for vi, d in feet:
            k = min(range(len(pts)), key=lambda k: abs(pts[k] - d))
            on_track.setdefault(vi, []).append(nodes[k])
        for pd, d in through:
            k = min(range(len(pts)), key=lambda k: abs(pts[k] - d))
            pad_feet.append((nodes[k], pd))
        for d, n in zip(pts[1:-1], nodes[1:-1]):
            ends.append((n, t.shape.interpolate(d).coords[0], t.layer,
                         t.width / 2))
            line_of.append(i)
    # two tracks drawn over one another are one copper all along: joined where
    # the shared stretch starts and where it ends, on the one and on the other
    for i, others in over.items():
        for j, span in others.items():
            for d in span:
                x = Point(tracks[i].shape.interpolate(d).coords[0])
                e = tracks[j].shape.project(x)
                two = [nodes[min(range(len(pts)),
                                 key=lambda k: abs(pts[k] - at))]
                       for (pts, nodes), at in ((stops[i], d),
                                                (stops[j], e))]
                g.edge(*two, INF)
                link(*two, 0.0, min(tracks[i].width, tracks[j].width))
    # end-to-end overlap on a layer: two round ends that only graze pass what
    # the width of the overlap carries. A foot is on its track's body, so an
    # end whose centre is in that copper is joined there in full. Pieces
    # shorter than they are wide overlap the next but one as well: that is the
    # chain's own copper again, not a second way past the piece between, so a
    # pair counts only where no chain as wide already joins it close by.
    laps, n_ends, pairs = [], 2 * len(tracks), []
    for k, (na, pa, la, ha) in enumerate(ends):
        for m, (nb, pb, lb, hb) in enumerate(ends[k + 1:], k + 1):
            if la != lb or na == nb:
                continue
            d = math.dist(pa, pb)
            if d > ha + hb + TOL:
                continue
            wide, full = overlap_width(ha, hb, d), 2 * min(ha, hb)
            if wide >= JOINED * full or (
                    m >= n_ends and d <= max(ha, hb) + TOL):
                wide = full
            pairs.append((d, -wide, k, m))
    for d, wide, k, m in sorted(pairs):
        (na, pa, la, ha), (nb, pb, _l, hb) = ends[k], ends[m]
        wide, full = -wide, 2 * min(ha, hb)
        if _chained(near, na, nb, JOINED * wide, 2 * (ha + hb + TOL)):
            continue
        link(na, nb, d, wide)
        if wide >= full:
            g.edge(na, nb, INF)
            continue
        g.edge(na, nb, amps_for_width(
            wide, cu.get(la, check_current.OZ1_MM), dt_c),
            ("lap", len(laps)))
        laps.append({"layer": la, "width_mm": checklib.rnd(wide, 3),
                     "at": [checklib.rnd((a + b) / 2, 3)
                            for a, b in zip(pa, pb)],
                     "overlaps_track": True})
    fill_tree = STRtree([f for _l, f in fills]) if fills else None

    def lap(pt, hw, layer):
        """(pad, neck mm) for each pad the end's round cap overlaps although
        its centre is outside the pad: a 4 mm track that stops short of a
        1 mm pad still covers it. The neck is the shorter of the two outlines
        inside the overlap, what the current has to cross."""
        if pad_tree is None or hw <= TOL:
            return []
        cap_ = pt.buffer(hw)
        out = []
        for i in pad_tree.query(cap_):
            p = pads[i]
            if layer not in p.layers or p.poly.distance(pt) <= TOL:
                continue
            both = [x for x in (p.poly.exterior.intersection(cap_).length,
                                cap_.exterior.intersection(p.poly).length)
                    if x > TOL]
            if both:
                out.append((p, min(both)))
        return out

    def pads_at(geom_, layer):
        if pad_tree is None:
            return []
        return [pads[i] for i in pad_tree.query(geom_.buffer(TOL))
                if layer in pads[i].layers
                and pads[i].poly.distance(geom_) <= TOL]

    def fills_at(geom_, layer, reach=TOL):
        if fill_tree is None:
            return []
        return [i for i in fill_tree.query(geom_.buffer(reach))
                if fills[i][0] == layer
                and fills[i][1].distance(geom_) <= reach]

    necks = {}  # (track, pad): its widest neck there; the next cut's is the
    for (node, xy, layer, hw), i in zip(ends, line_of):  # same copper again
        pt = Point(xy)
        for p in pads_at(pt, layer):
            g.edge(node, ("pad", p.ref, p.number), INF)
        for p, neck in lap(pt, hw, layer):
            if neck > necks.get((i, id(p)), (0.0,))[0]:
                necks[i, id(p)] = neck, node, xy, layer, p
        for j in fills_at(pt, layer):
            g.edge(node, ("fill", j), INF)
    for neck, node, xy, layer, p in necks.values():
        g.edge(node, ("pad", p.ref, p.number), amps_for_width(
            neck, cu.get(layer, check_current.OZ1_MM), dt_c),
            ("lap", len(laps)))
        laps.append({"layer": layer, "width_mm": checklib.rnd(neck, 3),
                     "at": [checklib.rnd(c, 3) for c in xy],
                     "overlaps_pad": f"{p.ref}.{p.number}"})
    for node, pd in pad_feet:
        g.edge(node, ("pad", pd.ref, pd.number), INF)
    for vi, v in enumerate(vias):
        disc = v.poly
        for node, xy, layer, _hw in ends:
            if v.spans(layer) and math.dist(xy, v.at) <= \
                    v.diameter / 2 + TOL:
                g.edge(node, ("via", vi, layer), INF)
        for node in on_track.get(vi, ()):
            g.edge(node, ("via", vi, node[1]), INF)
        for layer in v.layers:
            for p in pads_at(disc, layer):
                g.edge(("via", vi, layer), ("pad", p.ref, p.number), INF)
            for j in fills_at(Point(v.at), layer, v.diameter / 2):
                g.edge(("via", vi, layer), ("fill", j), INF)
    # a microvia stacked on a buried or through via: one's centre is in the
    # other's pad on a layer both reach, and no track need join them (HDI
    # via-in-pad stacks). Pads that only graze are not joined, as for a track.
    via_tree = STRtree([v.poly for v in vias]) if vias else None
    for vi, v in enumerate(vias):
        for vj in via_tree.query(v.poly):
            u = vias[vj]
            if vj > vi and math.dist(u.at, v.at) <= \
                    max(u.diameter, v.diameter) / 2 + TOL:
                for layer in set(u.layers) & set(v.layers):
                    g.edge(("via", vi, layer), ("via", int(vj), layer), INF)
    # last: a barrel reaches only the layers some copper meets the via on
    for vi, v in enumerate(vias):
        cap = via_a if via_a else via_amps(v.drill, plating, dt_c)
        for layer in v.layers:
            if ("via", vi, layer) in g.idx:
                g.edge(("via", vi, layer), ("barrel", vi), cap, ("via", vi))
    for p in pads:
        for layer in p.layers:
            for j in fills_at(p.poly, layer):
                g.edge(("pad", p.ref, p.number), ("fill", j), INF)
    # two zones of the net on one layer that overlap are one copper
    for j, (layer, poly) in enumerate(fills):
        for k in fills_at(poly, layer):
            if k > j:
                g.edge(("fill", j), ("fill", int(k)), INF)
    g.meta = {"tracks": tracks, "vias": vias, "laps": laps}
    return g


def path_flow(bg, net, src_ref, dst_ref, dt_c, via_a, plating,
              graphs: dict | None = None) -> dict:
    """The path's capacity and its min cut; either end is a ref or a list of
    refs taken together. `graphs` keeps a net's copper
    graph between calls: a rail with 36 paths is built once."""
    key = (net, dt_c, via_a, plating)
    g = (graphs or {}).get(key) or build_graph(bg, net, dt_c, via_a, plating)
    if graphs is not None:
        graphs[key] = g
    src, dst = ([p for p in bg.pads_of(net=net) if p.ref in
                 ({r} if isinstance(r, str) else set(r))]
                for r in (src_ref, dst_ref))
    if not src or not dst:
        return {"amps": None, "why": f"{src_ref if not src else dst_ref} "
                                     f"has no pad on {net}"}
    mark = len(g.to)
    for p in src:
        g.edge(("S",), ("pad", p.ref, p.number), INF)
    for p in dst:
        g.edge(("pad", p.ref, p.number), ("T",), INF)
    flow, cut = g.maxflow(("S",), ("T",))
    g.drop_edges(mark)
    if flow >= INF / 2:
        return {"amps": None, "pour_only": True, "neck_tracks": [],
                "neck_vias": [], "why": "pour and pads all the way: no "
                "track or via limits it (pour necks are check_current's)"}
    neck_t, neck_v = _necks(g, cut)
    return {"amps": flow, "neck_tracks": neck_t, "neck_vias": neck_v}


def _necks(g: Flow, cut) -> tuple[list[dict], list[dict]]:
    """The tracks and the vias of a min cut, for the report."""
    tracks, vias = g.meta["tracks"], g.meta["vias"]
    neck_t, neck_v = [], []
    for kind, i in sorted(set(cut)):
        if kind == "track":
            t = tracks[i]
            neck_t.append({"layer": t.layer, "width_mm": checklib.rnd(
                t.width, 3), "at": [checklib.rnd(c, 3) for c in
                                    t.shape.interpolate(0.5, normalized=True).coords[0]]})
        elif kind == "lap":
            neck_t.append(g.meta["laps"][i])
        else:
            v = vias[i]
            neck_v.append({"at": [checklib.rnd(c, 3) for c in v.at],
                           "drill_mm": v.drill})
    return neck_t, neck_v


def shared_flow(bg, group: dict, via_a, plating,
                graphs: dict | None = None) -> list[dict]:
    """Can the copper feed all of a rail's loads at once? Each load alone may
    pass where the piece two of them share can't carry both.

    `group` is budget_paths' {net, sources, loads {ref: A}, rail_a, dt_c}.
    All loads draw together in one flow; where it falls short, each piece of
    copper past the min cut is a set of loads and what reaches them. A set
    needs the sum of its loads, or the rail's budget where that is less. Sets
    that get it have their cut opened up and the flow runs again, so a neck
    further on is found too. Returns [{loads, amps, need, neck_tracks,
    neck_vias}] for the sets of two or more that come up short."""
    net, loads = group["net"], group["loads"]
    key = (net, group["dt_c"], via_a, plating)
    graphs = {} if graphs is None else graphs
    g = graphs.get(key) or build_graph(bg, net, group["dt_c"], via_a, plating)
    graphs[key] = g
    mark, kept, out = len(g.to), list(g.cap), []
    for p in bg.pads_of(net=net):
        pad = ("pad", p.ref, p.number)
        if p.ref in group["sources"]:
            g.edge(("S",), pad, INF, back=0.0)
        elif p.ref in loads:
            # one way: copper is not joined through a part
            g.edge(pad, ("L", p.ref), INF, back=0.0)
    for ref, a in loads.items():
        g.edge(("L", ref), ("T",), a, back=0.0)
    want = sum(loads.values())
    ends = {g.node(("S",)), g.node(("T",))}
    load_at = {g.node(("L", r)): r for r in loads}
    for _ in range(MAX_CUTS):
        flow, _cut = g.maxflow(("S",), ("T",))
        if flow >= want - 1e-6:
            break
        seen, done, opened = g.seen, set(), False
        for start in load_at:
            if seen[start] or start in done:
                continue
            piece, todo = {start}, [start]
            while todo:
                for e in g.adj[todo.pop()]:
                    v = g.to[e]
                    if v not in piece and v not in ends and not seen[v]:
                        piece.add(v)
                        todo.append(v)
            done |= piece
            refs = sorted(load_at[n] for n in piece if n in load_at)
            # adj holds both directions: e ^ 1 is the one into the piece
            cut = [e ^ 1 for n in piece for e in g.adj[n]
                   if seen[g.to[e]] and g.cap[e ^ 1] > 0]
            amps = sum(g.cap[e] for e in cut)
            need = min(sum(loads[r] for r in refs), group["rail_a"])
            if len(refs) > 1 and 1e-9 < amps < need - 1e-6 and not any(
                    set(refs) <= set(o["loads"]) for o in out):
                neck_t, neck_v = _necks(g, [g.tag[e] for e in cut])
                out.append({"loads": refs, "amps": amps, "need": need,
                            "neck_tracks": neck_t, "neck_vias": neck_v})
            for e in cut:
                g.cap[e] = g.cap[e ^ 1] = INF
                opened = True
        if not opened:
            break
    g.drop_edges(mark)
    g.cap[:] = kept
    return out


# ------------------------------------------------------------------ paths

def _kind(ref: str) -> str:
    m = re.match(r"[A-Za-z]+", ref)
    return m.group(0).upper() if m else ""


def power_parts(bg: geom.BoardGeom, net: str) -> list[str]:
    """Power parts on a net, the likely source first: an inductor (a
    regulator's output), a transistor (a switch's output), a fuse, a
    connector, battery or supply module, a shunt (<= 0.1 ohm); then ICs with two or more pads on it
    (a regulator's VIN, an amplifier's PVDD - its power pins, not a logic
    VDD's single pad)."""
    pads = bg.pads_of(net=net)
    refs = sorted({p.ref for p in pads})
    out = []
    for ref in refs:
        k = _kind(ref)
        if k == "R":
            v = engcalc.parse_value((bg.footprints.get(ref) or {})
                                    .get("value") or "")
            if v is None or v > SHUNT_OHMS:
                continue
        elif k in IC_KINDS:
            if sum(1 for p in pads if p.ref == ref) < 2:
                continue
        elif k not in SOURCE_RANK:
            continue
        out.append(ref)

    def key(r):
        m = re.match(r"([A-Za-z]+)(\d*)", r)
        return (SOURCE_RANK.get(_kind(r), len(SOURCE_RANK)),
                int(m.group(2) or 0), r)
    return sorted(out, key=key)


SUPPLY_IN = re.compile(r"P?V?IN\d*|PVCC\d*|VS")
SUPPLY_OUT = re.compile(r"P?V?OUT\d*|VO|SW\d*|LX\d*|PH\d*")
SWITCH_OUT = re.compile(r"SW\d*|LX\d*|PH\d*")
MONITOR_IN = re.compile(r"V?IN[+-]|VBUS|(?:RS|VS|S|SENSE)[+-]")
BUCK_EFF = 0.8           # a buck's input current is bounded at this
VIN_LOW = 0.75           # a rail with no "min" in voltages may run this low


def _pins(bg, ref: str, net: str | None = None) -> list[tuple[str, str]]:
    """(pin name, net) of a part's connected pads, only `net`'s if given."""
    return [(check_current.pin_name(p) or "", p.net) for p in bg.pads_of(ref=ref)
            if p.net and (net is None or p.net == net)]


def is_sense_tap(bg, ref: str, net: str) -> bool:
    """An IC that only measures `net`: every pin it has there is a sense pin,
    or it is a current monitor (it has both a + and a - input, INA226) and
    the pins are its inputs or its bus-voltage tap. It draws microamps."""
    if _kind(ref) not in IC_KINDS:
        return False
    names = [n for n, _ in _pins(bg, ref, net)]
    if not names or not all(names):
        return False
    every = {n for n, _ in _pins(bg, ref)}
    monitor = any(re.fullmatch(r"(?:V?IN|RS|VS|S|SENSE)\+", n) for n in every) \
        and any(re.fullmatch(r"(?:V?IN|RS|VS|S|SENSE)-", n) for n in every)
    return all(check_current.SENSE_PIN.search(n)
               or (monitor and MONITOR_IN.fullmatch(n)) for n in names)


def rail_parts(bg, net: str) -> list[str]:
    """power_parts without the sense taps, plus the regulators, eFuses and
    load switches with a single supply or output pin on the net (a TPS25947
    takes its 5 A in through one pad): ICs that have both an input and an
    output pin, one of them here."""
    parts = [r for r in power_parts(bg, net) if not is_sense_tap(bg, r, net)]
    for ref in sorted({p.ref for p in bg.pads_of(net=net)} - set(parts)):
        if _kind(ref) in IC_KINDS and _io(bg, ref, net):
            parts.append(ref)
    return parts


def _io(bg, ref: str, net: str) -> str | None:
    """"in" or "out": which side of a regulator, eFuse or load switch `net`
    is on, by its pin names; None for any other part."""
    here = {n for n, _ in _pins(bg, ref, net)}
    away = {n for n, m in _pins(bg, ref) if m != net}
    if any(SUPPLY_OUT.fullmatch(n) for n in here):
        return "out" if any(SUPPLY_IN.fullmatch(n) for n in away) else None
    if any(SUPPLY_IN.fullmatch(n) for n in here):
        return "in" if any(SUPPLY_OUT.fullmatch(n) for n in away) else None
    return None


def _budgets(cons: dict) -> dict:
    """net -> the largest current its power entries give it (A)."""
    out: dict = {}
    for e in cons.get("power") or []:
        a = check_current._amps(e.get("current_a"))
        if e.get("net") and a:
            out[e["net"]] = max(a, out.get(e["net"], 0.0))
    return out


def derived_budgets(bg, cons: dict) -> list[dict]:
    """Power nets the list leaves out, whose current the list still fixes.
    Two cases, both by Kirchhoff's law through a two-net series part (shunt,
    inductor, bead, fuse) of a listed net:

      fed        the far net's only other power part is a regulator's, eFuse's
                 or load switch's output: what the listed rail draws comes out
                 of that pin (an eFuse's OUT net before its current shunt)
      sole way   every other power part on the listed net is a connector, so
                 all that comes in leaves through the part (the net past an
                 input fuse)

    Returns [{net, current_a, dt_c, from, to, via, listed}]. Two or more such
    feeders of one net share its current equally (a two-phase converter)."""
    listed = _budgets(cons)
    dts = {e.get("net"): e.get("dt_c") for e in cons.get("power") or []}
    out, todo, seen = [], sorted(listed), set(listed)
    known = dict(listed)
    while todo:
        net = todo.pop(0)
        if net not in bg.nets or check_ratings.is_ground(net):
            continue
        parts = rail_parts(bg, net)
        feeders = []
        for ref in sorted({p.ref for p in bg.pads_of(net=net)}):
            if not _is_series(bg, ref):
                continue
            (far,) = {p.net for p in bg.pads_of(ref=ref)} - {None, net}
            if check_ratings.is_ground(far):
                continue
            twins = [r for r in rail_parts(bg, far) if _is_series(bg, r)
                     and {p.net for p in bg.pads_of(ref=r)} - {None}
                     == {net, far}]
            past = [r for r in rail_parts(bg, far) if r != ref
                    and r not in twins]
            if len(past) != 1:
                continue
            others = [r for r in parts if r != ref and r not in twins]
            if _io(bg, past[0], far) == "out":
                why = "fed"
            elif others and all(_kind(r) in CONNECTORS + SUPPLIES
                                for r in others):
                why = "sole way"
            else:
                continue
            feeders.append((far, ref, past[0], max(len(twins), 1), why))
        fed = {f[0] for f in feeders if f[4] == "fed"}
        for far, ref, past, n, why in feeders:
            if far in seen and far in listed:
                continue
            amps = known[net] / (n * (len(fed) if why == "fed" else 1))
            if any(o["net"] == far and o["from"] == ref for o in out):
                continue
            out.append({"net": far, "from": ref, "to": past,
                        "current_a": amps, "dt_c": dts.get(net),
                        "via": ref, "listed": net, "why": why})
            if far not in seen:
                seen.add(far)
                known[far] = known[net] / (len(fed) if why == "fed" else 1)
                dts[far] = dts.get(net)
                todo.append(far)
    return out


def drawn(bg, net: str, ref: str, known: dict, volts: dict,
          loads: dict) -> float | None:
    """The most `ref` draws from (or puts into) `net` where something other
    than the rail's own budget says so, else None: the entry's "loads"; a
    two-net series part's other net; a regulator's or eFuse's output current,
    scaled by the two voltages through a switching converter."""
    if ref in loads:
        return loads[ref]
    if _is_series(bg, ref):
        (far,) = {p.net for p in bg.pads_of(ref=ref)} - {None, net}
        return None if check_ratings.is_ground(far) else known.get(far)
    if _io(bg, ref, net) != "in":
        return None
    amps = 0.0
    for name, far in sorted(set(_pins(bg, ref))):
        if far == net or not SUPPLY_OUT.fullmatch(name):
            continue
        a = known.get(far)
        if a is None:
            return None
        if SWITCH_OUT.fullmatch(name):
            # the rail past the switch node's inductor, for its voltage
            rails = {q.net for r in {p.ref for p in bg.pads_of(net=far)}
                     if _kind(r) == "L" and _is_series(bg, r)
                     for q in bg.pads_of(ref=r)} - {None, far}
            amp = check_current._amps       # a finite figure over 0, or None
            v_out = max((amp((volts.get(n) or {}).get("voltage")) or 0
                         for n in rails), default=0)
            row = volts.get(net) or {}
            v_in = amp(row.get("min")) or VIN_LOW * (
                amp(row.get("voltage")) or 0)
            if len(rails) != 1 or not v_out or not v_in:
                return None
            a = a * v_out / (BUCK_EFF * v_in)
        amps += a
    return amps or None


def pd_contract(bg: geom.BoardGeom, cons: dict) -> tuple[float, str] | None:
    """(amps, why) a USB PD input carries: constraints' pd_source, else
    DEFAULT_PD_A when a PD sink controller is on the board."""
    pd = cons.get("pd_source") or {}
    if pd.get("contract_a"):
        return float(pd["contract_a"]), "constraints pd_source"
    for ref, fp in sorted(bg.footprints.items()):
        if _kind(ref) in IC_KINDS and PD_SINK_RE.search(fp.get("value") or ""):
            return DEFAULT_PD_A, (f"{ref} {fp['value']} is a PD sink: "
                                  f"{DEFAULT_PD_A:g} A assumed")
    return None


def vbus_entries(bg: geom.BoardGeom) -> list[tuple[str, str]]:
    """(net, source ref) for every VBUS-named net a connector feeds, and the
    nets the same current reaches through a series two-pad part on the way
    (a shunt of <= 0.1 ohm, a ferrite or inductor; not a fuse, which
    usually guards a branch rated below the input): the one it arrived
    through is that net's source. The first connector on a net is its
    entry."""
    out, todo, seen = [], [], set()
    for net in sorted(bg.nets):
        if "VBUS" not in net.upper():
            continue
        js = sorted({p.ref for p in bg.pads_of(net=net) if _kind(p.ref) in
                     CONNECTORS})
        if js:
            todo.append((net, js[0]))
            seen.add(net)
    while todo:
        net, src = todo.pop(0)
        out.append((net, src))
        series = [r for r in power_parts(bg, net) if r != src
                  and _kind(r) in ("R", "L")] + sorted(
            {p.ref for p in bg.pads_of(net=net) if _kind(p.ref) == "FB"})
        for ref in series:
            others = {p.net for p in bg.pads_of(ref=ref)} - {net, None}
            if len(others) == 1:
                nxt = others.pop()
                if nxt not in seen:
                    seen.add(nxt)
                    todo.append((nxt, ref))
    return out


def _is_series(bg, ref: str) -> bool:
    """A part whose current on one net is its current on the other: two
    nets, and an inductor, bead, fuse or shunt (<= SHUNT_OHMS)."""
    k = _kind(ref)
    if k == "R":
        v = engcalc.parse_value((bg.footprints.get(ref) or {})
                                .get("value") or "")
        if v is None or v > SHUNT_OHMS:
            return False
    elif k not in ("L", "FB", "F"):
        return False
    return len({p.net for p in bg.pads_of(ref=ref)} - {None}) == 2


def _leads_on(bg, ref: str, net: str) -> bool:
    """Is there a power part past `ref` on its other net?"""
    far = {p.net for p in bg.pads_of(ref=ref)} - {None, net}
    return any(r != ref for n in far for r in power_parts(bg, n))


def series_paths(bg, declared: list[dict]) -> list[dict]:
    """The hops a declared current must also pass, past the series part at
    either end of a declared path. Nets the list already names are left to
    the list; a fan-out ends the walk (see the module docstring)."""
    named = {p["net"] for p in declared}
    out, seen = [], set()
    todo = [(p, end) for p in declared for end in (p["from"], p["to"])]
    while todo:
        p, ref = todo.pop(0)
        if ref not in bg.footprints or not _is_series(bg, ref):
            continue
        nets = {q.net for q in bg.pads_of(ref=ref)} - {None}
        for net in sorted(nets - {p["net"]}):
            if net in named or net in seen:
                continue
            seen.add(net)
            parts = power_parts(bg, net)
            twins = [r for r in parts if _is_series(bg, r) and {
                q.net for q in bg.pads_of(ref=r)} - {None} == nets]
            # a 0R out to a net with no other power part is a sense tap
            # (hc-power R105), not the path
            nxt = [r for r in parts if r not in twins and not (
                _kind(r) == "R" and not _leads_on(bg, r, net))]
            if len(nxt) != 1:
                continue
            amps = p["current_a"] / max(len(twins), 1)
            hop = {"net": net, "from": ref, "to": nxt[0], "current_a": amps,
                   "dt_c": p["dt_c"], "derived": False,
                   "origin": f"series from {p['net']} {p['from']} -> "
                             f"{p['to']} through {ref}"}
            out.append(hop)
            todo.append((hop, nxt[0]))
    return out


def feeders(bg, net: str, derived: list[dict]) -> set[str]:
    """Parts that put current into `net`: a regulator's, eFuse's or load
    switch's output pin, or a series part (an inductor, a shunt) with one of
    those on its far side."""
    out = {d["via"] for d in derived
           if d["listed"] == net and d["why"] == "fed"}
    for ref in {p.ref for p in bg.pads_of(net=net)}:
        if _kind(ref) in IC_KINDS:
            if _io(bg, ref, net) == "out":
                out.add(ref)
        elif _is_series(bg, ref):
            (far,) = {p.net for p in bg.pads_of(ref=ref)} - {None, net}
            if any(_io(bg, r, far) == "out" for r in rail_parts(bg, far)
                   if r != ref):
                out.add(ref)
    return out


def _named_sources(bg, net: str, entry: dict) -> set[str]:
    """The parts a power entry's "source" names, all of them on the net."""
    named = entry.get("source")
    refs = {str(r) for r in ([named] if isinstance(named, str)
                             else named or [])}
    missing = sorted(refs - {p.ref for p in bg.pads_of(net=net)})
    if missing:
        raise checklib.CheckError(f"power entry {net!r}: source {missing} has "
                                  "no pad on the net")
    return refs


def _supplied(bg, net: str) -> bool:
    """Does something put current into `net`: a connector, battery, fuse or
    inductor on it, or a regulator's, eFuse's or load switch's output? A
    transistor or a shunt alone does not say so (a relay's coil end)."""
    return any(_kind(r) in ("L", "F") + SUPPLIES + CONNECTORS
               or _io(bg, r, net) == "out" for r in rail_parts(bg, net))


def _cathode_on(bg, ref: str, net: str) -> bool:
    """Is a diode's or bridge's cathode on `net`: a pin named K or +, or,
    where a two-pad part's pins have no names, pad 1 (KiCad's cathode)."""
    pads = [p for p in bg.pads_of(ref=ref) if p.net]
    names = [check_current.pin_name(p) or "" for p in pads]
    if any(names):
        return any(p.net == net and re.fullmatch(r"K\d*|CATHODE|\+", n)
                   for p, n in zip(pads, names))
    return len({p.number for p in pads}) == 2 and any(
        p.net == net and p.number in ("1", "K") for p in pads)


def series_sources(bg, net: str) -> set[str]:
    """Diodes whose cathode is on `net`, and beads, that bring it another
    supplied net's current: an OR-ing or reverse-polarity diode, a boost's
    rectifier, a bridge, an input bead. A flyback diode's anode is on a
    switched coil end nothing here is known to supply."""
    out = set()
    for ref in {p.ref for p in bg.pads_of(net=net)}:
        k = _kind(ref)
        if not (k == "D" and _cathode_on(bg, ref, net)
                or k == "FB" and _is_series(bg, ref)):
            continue
        far = {p.net for p in bg.pads_of(ref=ref)} - {None, net}
        if any(not check_ratings.is_ground(n) and _supplied(bg, n)
               for n in far):
            out.add(ref)
    return out


def _any_route_does(bg, net: str, amps: float, dt: float, via_a, plating
                    ) -> bool:
    """Does every track and via of the net carry `amps` by itself? Then it
    does not matter which part feeds the net."""
    cu = bg.stackup.copper_thickness
    return all(amps_for_width(t.width, cu.get(t.layer, check_current.OZ1_MM),
                              dt) >= amps - 1e-6
               for t in bg.tracks_of(net)) and \
        all((via_a or via_amps(v.drill, plating, dt)) >= amps - 1e-6
            for v in bg.vias_of(net))


def _all_joined(bg, net: str, dt: float, via_a, plating, graphs: dict) -> bool:
    """Does copper join every part of the net that is not a passive? A net
    with nothing drawn has no track too thin for it either."""
    refs = _active_parts(bg, net)
    return all(f["amps"] is None or f["amps"] > 1e-9 for f in (
        path_flow(bg, net, refs[0], r, dt, via_a, plating, graphs)
        for r in refs[1:]))


def _active_parts(bg, net: str) -> list[str]:
    """The net's parts that can feed it or draw from it."""
    return sorted(r for r in {p.ref for p in bg.pads_of(net=net)}
                  if _kind(r) not in PASSIVE
                  and (_kind(r) != "R" or _is_series(bg, r)))


def feeds_listed(bg, cons: dict, ref: str, net: str, known: dict,
                 derived: list[dict]) -> str | None:
    """The net `ref` brings current to from `net`, where a budget or a declared
    path says that net carries some, else None. Such a part cannot draw nothing
    from `net`, whatever its entry's "loads" says. Where the far net's entries
    name its source, only the parts they name feed it: a link nobody uses, a
    backup switch and a protection diode do draw nothing."""
    far = {p.net for p in bg.pads_of(ref=ref)} - {None, net}
    says = {p["net"] for p in cons.get("power_paths") or []
            if p.get("from") == ref and p.get("current_a")}
    named: dict[str, set] = {}
    for e in cons.get("power") or []:
        src = e.get("source") or []
        named.setdefault(e.get("net"), set()).update(
            [src] if isinstance(src, str) else src)
    for n in sorted(far):
        if check_ratings.is_ground(n):
            continue
        if n in says:
            return n
        if known.get(n) and (ref in named[n] if named.get(n) else
                             _is_series(bg, ref)
                             or ref in feeders(bg, n, derived)
                             or ref in series_sources(bg, n)):
            return n
    return None


def budget_paths(bg, cons: dict, named: set, dt: float,
                 left: list | None = None,
                 groups: list | None = None) -> list[dict]:
    """The paths the "power" budgets imply: on each listed net from its
    likely source to every other power part, and on each net derived_budgets
    finds. A part whose own draw is known (drawn) is judged at that, not at
    the rail's whole budget. Nets in `named` have declared paths; ground is
    left to check_current, which knows where its return current crosses.
    What is not judged is appended to `left` as {net, ref?, why}, with
    "no_source" (the budget and dT) where the rail's source is missing or a
    guess, and each rail's loads together to `groups`, for shared_flow."""
    left = [] if left is None else left
    groups = [] if groups is None else groups
    out = []
    derived = derived_budgets(bg, cons)
    known = _budgets(cons)
    for d in derived:
        known.setdefault(d["net"], 0.0)
        known[d["net"]] += d["current_a"]
    volts = {v.get("net"): v for v in cons.get("voltages") or []
             if isinstance(v, dict)}
    for e in cons.get("power") or []:
        net = e.get("net")
        if not net or net in named:
            continue
        if not _number(e.get("current_a")):
            if e.get("loads"):
                left.append({"net": net, "why": "its entry has loads but no "
                             "current_a, so nothing was judged"})
            continue
        if net not in bg.nets:
            left.append({"net": net, "why": "no such net on the board: its "
                         "power entry judged nothing"})
            continue
        if check_ratings.is_ground(net):
            left.append({"net": net, "why": "ground: check_current judges it"})
            continue
        for ref in power_parts(bg, net):
            if is_sense_tap(bg, ref, net):
                left.append({"net": net, "ref": ref, "why": "sense tap"})
        refs = rail_parts(bg, net)
        loads = {k: float(v) for k, v in (e.get("loads") or {}).items()}
        full = float(e["current_a"])
        wide = set(power_parts(bg, net))
        here = {p.ref for p in bg.pads_of(net=net)}
        for ref in sorted(set(loads) - here):
            left.append({"net": net, "ref": ref, "why":
                         "in the entry's loads but not on the net"})
        # a listed load is judged whatever kind of part it is
        listed = sorted(ref for ref in set(loads) & here if ref not in refs)
        dt_c = float(e.get("dt_c") or dt)
        # a part in the entry's loads draws from the rail: it is taken as the
        # source only where nothing else can be
        fed = feeders(bg, net, derived)
        named_src = _named_sources(bg, net, e)
        for ref in sorted(named_src & set(loads)):
            left.append({"net": net, "ref": ref, "why": "named as the rail's "
                         "source and as a load of it: taken as the source"})
        feed, assumed = named_src or fed - set(loads), None
        guess = next((r for r in refs if r not in loads), None)
        if not feed:
            brought = series_sources(bg, net) - set(loads)
            if guess is None or _kind(guess) in IC_KINDS:
                feed = brought or fed
                assumed = ", ".join(sorted(brought)) or None
            elif brought:
                left.append({"net": net, "ref": guess, "why": "taken as the "
                             "rail's source, though " + ", ".join(sorted(
                                 brought)) + " can feed it too: judged from "
                             "the first only"})
        if not refs and not feed:
            left.append({"net": net, "why": "no part here looks like the "
                         "rail's source", "no_source": [full, dt_c]})
            continue
        # a guess is source_unknown's: "all the copper leaving U1" would name it
        known_feed = bool(feed) or (
            guess is not None and _kind(guess) not in IC_KINDS)
        if not feed and guess:
            refs = [guess] + [r for r in refs if r != guess]
        if feed:
            # power_parts ranks by kind of part, so a load can stand first
            refs = [r for r in refs if r in feed] + sorted(
                feed - set(refs)) + [r for r in refs if r not in feed]
            listed = [r for r in listed if r not in feed]
        elif not known_feed:
            left.append({"net": net, "ref": refs[0], "why": "taken as the "
                         "rail's source: no part here is known to feed it"
                         + ("" if guess else ", and every power part here is "
                            "in the entry's loads"),
                         "no_source": [full, dt_c]})
        sources = feed or {refs[0]}
        for ref in sorted(r for r in here - sources if loads.get(r) == 0):
            n = feeds_listed(bg, cons, ref, net, known, derived)
            if n:
                del loads[ref]
                left.append({"net": net, "ref": ref, "why": "given as drawing "
                             f"0 A, but it feeds {n}: judged as if its draw "
                             "was not given"})
        together, n_out = {}, len(out)
        for dst in refs[1:] + listed:
            own = drawn(bg, net, dst, known, volts, loads)
            if own is None and dst not in wide:
                if dst not in sources:
                    left.append({"net": net, "ref": dst, "why":
                                 "one supply pin and its current is not "
                                 "known"})
                continue
            need = full if own is None else min(own, full)
            if own is not None and need > 0 and dst not in sources:
                together[dst] = need
            if need <= 0:
                continue
            out.append({"net": net, "from": refs[0], "to": dst,
                        "current_a": need, "dt_c": dt_c,
                        "origin": "constraints power budget",
                        "derived": False})
            if need < full:
                out[-1]["rail_a"] = full
            if assumed:
                out[-1]["assumed_source"] = assumed
            if own is None and len(refs) > 2:
                out[-1]["unbounded"] = True
        # a part whose draw nothing says: only the rail's total is known
        # (a draw given as 0 says it: that part takes nothing from this rail)
        rest = [r for r in _active_parts(bg, net)
                if r not in sources and loads.get(r) != 0]
        if not known_feed or set(rest) <= set(together) or any(
                p["net"] == net and p["current_a"] >= full for p in out):
            rest = []
        if len(together) > 1 or rest:
            groups.append({"net": net, "sources": sorted(sources),
                           "loads": together, "rest": rest, "rail_a": full,
                           "dt_c": dt_c,
                           **({"assumed_source": assumed} if assumed else {})})
        elif len(out) == n_out and any(
                loads.get(r) == 0 for r in here - sources):
            left.append({"net": net, "why": "every load in its entry that is "
                         "on the net is given as 0 A, so no path was judged"})
        elif len(out) == n_out and len(here) > 1:
            left.append({"net": net, "why": "only the source was found here "
                         f"({', '.join(sorted(sources))}), so no path was "
                         "judged: list what the rail feeds in the entry's "
                         "\"loads\""})
    for d in derived:
        if d["net"] in named:
            continue
        out.append({"net": d["net"], "from": d["from"], "to": d["to"],
                    "current_a": d["current_a"],
                    "dt_c": float(d["dt_c"] or dt),
                    "origin": f"{d['listed']} budget through {d['via']}",
                    "derived": False})
    return out


def _number(v) -> float | None:
    """A stated current or temperature rise: a finite number of 0 or more (0
    is a real load, a part that draws none), or None."""
    try:
        a = None if isinstance(v, bool) else float(v)
    except (TypeError, ValueError):
        return None
    return a if a is not None and math.isfinite(a) and a >= 0 else None


def refuse_unreadable(cons: dict) -> None:
    """Stop at a power entry or a declared path with a value nobody can read.
    Passed over, it would leave its rail unjudged, or make a load the rail's
    source, and the board would still pass. A current_a that is missing, null or 0 is an
    entry not filled in yet and is left alone."""
    power = cons.get("power") or []
    if not isinstance(power, list):
        raise checklib.CheckError(
            f"constraints \"power\" must be a list of entries, not {power!r}")
    for i, e in enumerate(power):
        if not isinstance(e, dict):
            raise checklib.CheckError(f"power[{i}]: {e!r} is not an entry "
                                      "{\"net\": ..., \"current_a\": ...}")
        net, bad = e.get("net"), None
        if not isinstance(net, str) or not net:
            raise checklib.CheckError(f"power[{i}]: net {net!r} is not a "
                                      "net's name")
        loads, source = e.get("loads"), e.get("source")
        if e.get("current_a") is not None and \
                _number(e["current_a"]) is None:
            bad = (f"current_a {e['current_a']!r} is not a current in amps "
                   "(a negative rail's is given as its size)")
        elif e.get("dt_c") is not None and not _number(e["dt_c"]):
            bad = f"dt_c {e['dt_c']!r} is not a temperature rise above 0"
        elif loads is not None and not isinstance(loads, dict):
            bad = f"loads must be {{\"U1\": amps}}, not {loads!r}"
        elif source is not None and not (isinstance(source, str) or isinstance(
                source, list) and all(isinstance(r, str) for r in source)):
            bad = f"source {source!r} is not a part or a list of parts"
        else:
            for ref, a in (loads or {}).items():
                if _number(a) is None:
                    bad = f"loads: {ref} {a!r} is not a current in amps"
        if bad:
            raise checklib.CheckError(f"power entry {net!r}: {bad}")
    paths = cons.get("power_paths") or []
    if not isinstance(paths, list):
        raise checklib.CheckError("constraints \"power_paths\" must be a list "
                                  f"of paths, not {paths!r}")
    for i, p in enumerate(paths):
        if not isinstance(p, dict):
            raise checklib.CheckError(
                f"power_paths[{i}]: {p!r} is not a path {{\"net\": ..., "
                "\"from\": ..., \"to\": ..., \"current_a\": ...}")
        for key in ("net", "from", "to"):
            if not isinstance(p.get(key), str) or not p[key]:
                raise checklib.CheckError(f"power_paths[{i}]: {key} "
                                          f"{p.get(key)!r} is not a name")
        if not _number(p.get("current_a")):
            raise checklib.CheckError(
                f"power_paths[{i}] ({p['net']}): current_a "
                f"{p.get('current_a')!r} is not a current above 0 A")
        if p.get("dt_c") is not None and not _number(p["dt_c"]):
            raise checklib.CheckError(
                f"power_paths[{i}] ({p['net']}): dt_c {p['dt_c']!r} is not a "
                "temperature rise above 0")


def unlisted_nets(bg, judged: set) -> list[dict]:
    """Nets that look like power (a regulator's, eFuse's or load switch's
    output or input pin and one more power part) and that no path judges:
    the current they carry is written nowhere."""
    out = []
    for net in sorted(n for n in bg.nets if n):
        if net in judged or check_ratings.is_ground(net):
            continue
        parts = rail_parts(bg, net)
        if len(parts) >= 2 and any(_io(bg, r, net) for r in parts):
            out.append({"net": net, "parts": parts})
    return out


def planned_paths(bg, cons: dict, extra: list[str], dt: float,
                  series: bool = True, left: list | None = None,
                  groups: list | None = None) -> list[dict]:
    refuse_unreadable(cons)
    out = []
    for p in cons.get("power_paths") or []:
        out.append({"net": p["net"], "from": p["from"], "to": p["to"],
                    "current_a": float(p["current_a"]),
                    "dt_c": float(p.get("dt_c") or dt), "origin":
                    "constraints power_paths", "derived": False})
    for item in extra:
        parts = item.split(":")
        if len(parts) != 4:
            raise checklib.CheckError(f"--path {item!r}: want NET:FROM:TO:A")
        if not _number(parts[3]):
            raise checklib.CheckError(f"--path {item!r}: {parts[3]!r} is not "
                                      "a current above 0 A")
        out.append({"net": parts[0], "from": parts[1], "to": parts[2],
                    "current_a": float(parts[3]), "dt_c": dt,
                    "origin": "--path", "derived": False})
    if series:
        out += series_paths(bg, out)
    out += budget_paths(bg, cons, {p["net"] for p in out}, dt, left,
                        groups)
    pd = pd_contract(bg, cons)
    if pd:
        amps, why = pd
        declared = why == "constraints pd_source"
        have = {(p["net"], p["from"], p["to"]): p for p in out}
        for net, j in vbus_entries(bg):
            if any(e.get("net") == net and float(e.get("current_a") or 0)
                   >= amps for e in cons.get("power") or []):
                continue
            parts = power_parts(bg, net)
            series = [r for r in parts if _kind(r) not in IC_KINDS]
            # the contract flows on to the series parts; an IC (the PD
            # controller, a buck's VIN) draws only its share of it
            for dst in [r for r in (series if len(series) > 1 else parts)
                        if r != j]:
                row = have.get((net, j, dst))
                if row is not None and row["current_a"] >= amps:
                    continue
                if row is not None and row["origin"] != \
                        "constraints power budget":
                    continue
                if row is not None:
                    out.remove(row)
                out.append({"net": net, "from": j, "to": dst,
                            "current_a": amps, "dt_c": dt,
                            "origin": f"USB PD input ({why})",
                            "derived": not declared})
    return out


def _neck_text(r: dict) -> tuple[str, list | None]:
    """(the bottleneck in words, where to look)."""
    words = [f"{t['width_mm']} mm on {t['layer']} at {t['at']}"
             + (f" where the track end only overlaps {t['overlaps_pad']}"
                if t.get("overlaps_pad") else
                " where two track ends only overlap"
                if t.get("overlaps_track") else "")
             for t in r["neck_tracks"][:6]]
    if r["neck_vias"]:
        words.append(f"{len(r['neck_vias'])} via(s) "
                     f"{sorted({v['drill_mm'] for v in r['neck_vias']})} mm")
    first = (r["neck_tracks"] or r["neck_vias"] or [{"at": None}])[0]
    return "; ".join(words), first["at"]


def _assumed_text(row: dict) -> str:
    src = row.get("assumed_source")
    return (f". {src} was taken as the rail's source because it links to "
            "another supplied net; if something else feeds this rail, name it "
            "in the power entry: \"source\": \"<its ref>\"") if src else ""


def judge_shared(bg, group: dict, via_a, plating, graphs) -> list[dict]:
    """The violations of one rail's loads taken together (see shared_flow),
    and of what leaves its source where some part's draw is not known."""
    net, src = group["net"], " + ".join(group["sources"])
    out = []
    for r in shared_flow(bg, group, via_a, plating, graphs) \
            if len(group["loads"]) > 1 else []:
        neck, pos = _neck_text(r)
        total = sum(group["loads"][x] for x in r["loads"])
        each = ", ".join(f"{x} {group['loads'][x]:.3g} A" for x in r["loads"])
        out.append(checklib.violation(
            SCRIPT, "error", pos, None, net, r["loads"],
            f"{net} {src} -> {' + '.join(r['loads'])}: the copper they share "
            f"carries {r['amps']:.3g} A at dT {group['dt_c']:g} C against "
            f"{r['need']:.3g} A together ({each}"
            + (f"; the rail's budget is {r['need']:.3g} A"
               if r["need"] < total - 1e-6 else "")
            + f"); bottleneck: {neck}" + _assumed_text(group),
            SCRIPT, kind="path_shared", amps=r["amps"], current_a=r["need"],
            loads=r["loads"], neck_tracks=r["neck_tracks"],
            neck_vias=r["neck_vias"]))
    if group["rest"] and not out:
        r = path_flow(bg, net, group["sources"], group["rest"],
                      group["dt_c"], via_a, plating, graphs)
        amps, full = r["amps"], group["rail_a"]
        # a load whose draw is given has a path of its own, reported there
        unknown = [x for x in group["rest"] if x not in group["loads"]]
        if amps is not None and amps <= 1e-9:
            out.append(checklib.violation(
                SCRIPT, "error", None, None, net, group["sources"],
                f"{net} {src}: no copper path from it to "
                f"{' or '.join(unknown[:6])}" + _assumed_text(group),
                SCRIPT, kind="path_open", current_a=full, dt_c=group["dt_c"],
                loads=unknown))
        elif amps is not None and 1e-9 < amps < full - 1e-6:
            neck, pos = _neck_text(r)
            out.append(checklib.violation(
                SCRIPT, "error", pos, None, net, group["sources"],
                f"{net} {src}: all the copper leaving it carries {amps:.3g} A "
                f"at dT {group['dt_c']:g} C against the rail's {full:.3g} A; "
                f"bottleneck: {neck}. If the rail draws less, lower its "
                "current_a or give every part's draw in \"loads\""
                + _assumed_text(group),
                SCRIPT, kind="path_shared", amps=amps, current_a=full,
                loads=group["rest"], neck_tracks=r["neck_tracks"],
                neck_vias=r["neck_vias"]))
        else:
            # enough leaves the source, for the parts it reaches
            cut = [x for x in unknown if _open_between(
                bg, group, x, via_a, plating, graphs)]
            if cut:
                out.append(checklib.violation(
                    SCRIPT, "error", None, None, net, group["sources"],
                    f"{net} {src}: no copper path from it to "
                    f"{' or '.join(cut[:6])}"
                    + (f" and {len(cut) - 6} more" if len(cut) > 6 else "")
                    + ", though it feeds the rail's other parts. A part "
                    "that draws little: give its draw in the power entry's "
                    "\"loads\"" + _assumed_text(group), SCRIPT,
                    kind="path_open", current_a=full, dt_c=group["dt_c"],
                    loads=cut, others_fed=True))
    return out


def _open_between(bg, group: dict, ref: str, via_a, plating, graphs) -> bool:
    amps = path_flow(bg, group["net"], group["sources"], ref, group["dt_c"],
                     via_a, plating, graphs)["amps"]
    return amps is not None and amps <= 1e-9


def _unfused(hit: dict) -> dict:
    """The input_unfused warning for one input_fuse hit."""
    ref, net = hit["ref"], hit["net"]
    load, at, via = hit["first"]
    others = len(set(hit["unprotected"])) - 1
    return checklib.violation(
        SCRIPT, "warning", None, None, net, [ref, load],
        f"{ref} ({'battery' if hit['why'] == 'battery' else 'power input'}, "
        f"{net}) reaches {load}"
        + (f" (and {others} more)" if others else "")
        + (f" on {at} through {', '.join(via)}" if via else "")
        + " with no fuse, PTC, eFuse or current-limited switch in series: a "
        "short is fed with all the source can give. Put one next to "
        f"{ref}, or waive it with the limit the source has",
        SCRIPT, kind="input_unfused", why=hit["why"],
        unprotected=sorted(set(hit["unprotected"])),
        protectors=hit["protectors"])


def run(argv=None):
    a = _parser().parse_args(argv)
    bg = geom.load_board(Path(a.pcb))
    cons = checklib.load_json(a.constraints, "constraints") \
        if a.constraints else {}
    left: list = []
    groups: list = []
    paths = planned_paths(bg, cons, a.path, a.dt, series=a.series, left=left,
                          groups=groups)
    unlisted = unlisted_nets(bg, {p["net"] for p in paths}
                             | set(_budgets(cons)))
    vios, facts, graphs = [], [], {}
    for p in paths:
        if p["net"] not in bg.nets:
            raise checklib.CheckError(f"path net {p['net']} not on board")
        r = path_flow(bg, p["net"], p["from"], p["to"], p["dt_c"],
                      a.via_amps, a.plating_mm, graphs)
        row = {**p, **{k: (checklib.rnd(v, 3) if isinstance(v, float) else v)
                       for k, v in r.items()}}
        facts.append(row)
        need = p["current_a"]
        where = f"{p['net']} {p['from']} -> {p['to']}"
        if r.get("pour_only"):
            continue
        if r["amps"] is None or r["amps"] <= 1e-9:
            vios.append(checklib.violation(
                SCRIPT, "error", None, None, p["net"], [p["from"], p["to"]],
                f"{where}: no copper path ({r.get('why', 'open')})", SCRIPT,
                kind="path_open", current_a=need, dt_c=p["dt_c"],
                ends=[p["from"], p["to"]]))
            continue
        margin = 1.0 if "budget" in p["origin"] else a.margin
        if r["amps"] < margin * need:
            neck, pos = _neck_text(r)
            sev = "error" if r["amps"] < need and not p["derived"] \
                else "warning"
            vios.append(checklib.violation(
                SCRIPT, sev, pos, None, p["net"], [p["from"], p["to"]],
                f"{where} carries {r['amps']:.3g} A at dT {p['dt_c']:g} C "
                f"against {need:.3g} A ({p['origin']}); bottleneck: {neck}"
                + (f". {p['to']} is judged at the whole rail's current: if "
                   "it draws less, give the entry \"loads\": "
                   f"{{\"{p['to']}\": A}}" if p.get("unbounded") else "")
                + _assumed_text(p),
                SCRIPT, kind="path_capacity", amps=r["amps"],
                current_a=need, neck_tracks=r["neck_tracks"],
                neck_vias=r["neck_vias"]))
    for row in left:
        full, dt_c = row.pop("no_source", (0.0, a.dt))
        # a narrow rail nobody has drawn yet is route_auto's
        wide = check_current.required_width_mm(
            full, dt_c, bg.stackup.copper_thickness[bg.copper_layers[0]]
            ) >= power_corridor.MIN_NEED_MM if full else False
        if full and not (
                _any_route_does(bg, row["net"], full, dt_c, a.via_amps,
                                a.plating_mm)
                and (not wide or _all_joined(bg, row["net"], dt_c, a.via_amps,
                                             a.plating_mm, graphs))):
            vios.append(checklib.violation(
                SCRIPT, "error", None, None, row["net"],
                [row["ref"]] if row.get("ref") else [],
                f"{row['net']}: no part on it is known to feed it, so its "
                f"copper was not judged at {full:.3g} A from where the "
                "current comes in"
                + (f" ({row['ref']} was taken, a guess)"
                   if row.get("ref") else "")
                + "; name that part in the power entry: \"source\": \"<its ref>\"",
                SCRIPT, kind="source_unknown", current_a=full))
    for group in groups:
        vios += judge_shared(bg, group, a.via_amps, a.plating_mm, graphs)
    unfused, fuse_facts = input_fuse.judge(Path(a.pcb), cons, a.netlist)
    vios += [_unfused(h) for h in unfused]
    return checklib.report(SCRIPT, a.pcb, vios, paths=facts, shared=groups,
                           inputs=fuse_facts,
                           not_judged=left, unlisted_nets=unlisted,
                           via_amps=a.via_amps or
                           f"barrel, {a.plating_mm} mm plating",
                           stackup_assumed=bg.stackup.assumed,
                           nothing_to_judge=None if facts or unfused else
                           "no power path found to judge"), a.out


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--constraints")
    ap.add_argument("--netlist", help="the board's .net (default: the one "
                                      "beside it)")
    ap.add_argument("--path", action="append", default=[],
                    help="NET:FROM:TO:AMPS")
    ap.add_argument("--via-amps", type=float, default=None,
                    help="per-via current (default: from the barrel)")
    ap.add_argument("--plating-mm", type=float, default=PLATING_MM)
    ap.add_argument("--dt", type=float, default=DT_DEFAULT)
    ap.add_argument("--margin", type=float, default=MARGIN)
    ap.add_argument("--no-series", dest="series", action="store_false",
                    help="judge the declared paths only, not the hops past "
                         "their series parts")
    ap.add_argument("--out")
    return ap


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    raise SystemExit(main())

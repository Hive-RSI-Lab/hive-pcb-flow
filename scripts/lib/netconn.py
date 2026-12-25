"""netconn.py - per-net copper connectivity graph (tracks + vias + pads + zones).

Provenance: LEARNINGS.md 2026-07-29 [check_diffpair][gates]. An endpoint-snap-
only track graph ignores vias and pad copper, so sub-0.3 mm endpoint mismatches
(machine-measured 0.1414 / 0.2229 / 0.2530 mm on lumina-carrier's MDI pairs)
split a net into components and silently turn "trunk skew" into total-copper-
length. Joined here per the machine-verified KiCad connectivity rules
(LEARNINGS 2026-07-30 [kicad][connectivity]): an endpoint landing inside a VIA
or PAD is connected; two overlapping same-layer round END CAPS are connected
(DRC and netlist were clean on all three lumina cases); an endpoint inside
another track's BODY is NOT connected and is deliberately not joined here.

Shared by check_diffpair (trunk/skew) and check_current (bridge = cut-edge
detection, LEARNINGS 2026-07-29 [check_current][gates] "no bridge awareness").

Node ids (hashable tuples):
    ("pt", (x, y))         track endpoint snapped to `snap` decimals
    ("via", i)             i-th via of the net (bg.vias_of(net) order)
    ("pad", ref, number)   a Pad's copper
    ("zone", j)            j-th zone-fill polygon (include_zones=True only)

Edges: every track segment contributes one edge (edge_id = its index in
bg.tracks_of(net), or in its cut list with cut_vias, recorded in
NetGraph.tracks); join edges carry distinct
("join", k) ids so bridge finding can tell parallel edges apart, and are
absent from NetGraph.tracks - bridge_tracks() reports SEGMENT edges only.
"""
from __future__ import annotations

import heapq
import itertools
import math
from dataclasses import replace

from shapely.geometry import Point
from shapely.ops import substring

# Default connect slop (mm): covers float dust between "touching" copper items
# without bridging real DRC-visible gaps (smallest corpus clearance 0.1 mm).
TOL = 0.05
SNAP = 3            # decimal places for endpoint-node identity (geom convention)
AT_END = 10.0 ** -SNAP   # a point this near a track's end is that end's node
TIE = 1e-9          # two path lengths this close are equal


class NetGraph:
    """Undirected weighted multigraph of one net's copper connectivity.

    adj:    {node: [(other_node, weight_mm, edge_id), ...]}
    tracks: {edge_id: Track} for segment edges (join edges are absent)
    """

    def __init__(self):
        self.adj: dict = {}
        self.tracks: dict = {}

    @property
    def nodes(self):
        return self.adj.keys()

    def add_node(self, n) -> None:
        self.adj.setdefault(n, [])

    def add_edge(self, a, b, weight: float, edge_id) -> None:
        self.adj.setdefault(a, []).append((b, weight, edge_id))
        self.adj.setdefault(b, []).append((a, weight, edge_id))


def _snap(pt, snap: int):
    return (round(pt[0], snap), round(pt[1], snap))


def _overlap_reach(track, via, tol: float) -> float:
    """How far a via's centre can be from a track's centreline with their
    copper still touching, which is as far as KiCad joins them."""
    return via.diameter / 2.0 + max(tol, track.width / 2.0)


def cut_at_vias(tracks, vias, tol: float = TOL) -> list:
    """`tracks` with each one cut where a via of the net sits on its body.

    KiCad joins a via to a track wherever their copper overlaps, so a via in
    the middle of one long segment is wired. Join rule c only looks at track
    ends, so everything behind such a via read as unreachable. A cut is made at
    the point of the centreline nearest the via, when the two overlap there
    and neither end of the track is in rule c's reach already. The pieces are
    new Track objects with the track's own uuid; an uncut track is returned as
    it is."""
    out = []
    for t in tracks:
        cuts = set()
        if t.length > 0:
            ends = [Point(t.shape.coords[0]), Point(t.shape.coords[-1])]
            for v in vias:
                at = Point(v.at)
                if (not v.spans(t.layer)
                        or t.shape.distance(at) > _overlap_reach(t, v, tol)
                        or any(e.distance(at) <= v.diameter / 2.0 + tol
                               for e in ends)):
                    continue
                s = t.shape.project(at)
                if AT_END < s < t.length - AT_END:   # else rule c joins the end
                    cuts.add(s)
        if not cuts:
            out.append(t)
            continue
        stops = [0.0, *sorted(cuts), t.length]
        out += [replace(t, shape=substring(t.shape, a, b))
                for a, b in itertools.pairwise(stops)]
    return out


def build(bg, net: str, include_zones: bool = False, snap: int = SNAP,
          tol: float = TOL, cut_vias: bool = False) -> NetGraph:
    """Connectivity graph of `net`. Join rules (all weights in mm):

    a) coincident snap: endpoints rounding to the same (x, y) are ONE node,
       layer-agnostic (preserves the pre-netconn behavior where exactly
       coincident cross-layer endpoints connect).
    b) same-layer cap overlap: endpoints of two DIFFERENT tracks on the SAME
       layer within (w1 + w2)/2 + tol are joined (round end caps overlap;
       weight = endpoint distance), except that an end in reach of both end
       nodes of one track (its own included) drops the farther: a T-tap
       reaching both caps of a short trunk joins the nearer only (#1336, no
       false loop beside the trunk). Two ends join only when each keeps the
       other's node.
    c) via join: an endpoint within via.diameter/2 + tol of the via center,
       with the via spanning the track's layer (weight = distance to center).
    d) pad join: an endpoint inside pad.poly buffered by tol, with the
       track's layer in pad.layers (weight = distance to pad.center). A via
       whose centre is inside the pad and that spans a pad layer joins the
       pad too: a via-in-pad has no track on the pad's layer (#546).
    e) include_zones=True: each zone-fill polygon becomes a ("zone", j) node
       joined at weight 0 to any endpoint within tol of the fill (same layer)
       and any via within its own radius of the fill (via must span the fill
       layer). check_current passes this so a pour-paralleled segment is not
       called a bridge; check_diffpair does not.
    f) cut_vias=True: a track with a via on its body is cut there first
       (cut_at_vias), and rule c also joins the track end nearest a via as
       far out as their copper overlaps. For callers that walk a path. The
       pieces are not the board's own Track objects and one uuid can be on
       several, so a caller that labels or removes whole tracks leaves it off.
    """
    g = NetGraph()
    tracks = bg.tracks_of(net)
    vias = bg.vias_of(net)
    if cut_vias:
        tracks = cut_at_vias(tracks, vias, tol)
    pads = bg.pads_of(net=net)
    join_ids = itertools.count()
    joined: set = set()          # {frozenset({a, b})} - dedupe join edges only

    def join(a, b, w: float) -> None:
        if a == b:
            return
        key = frozenset((a, b))
        if key in joined:
            return
        joined.add(key)
        g.add_edge(a, b, w, ("join", next(join_ids)))

    # segment edges + endpoint inventory: (node, raw_pt, layer, half_w, track_i)
    ends: list[tuple] = []
    for i, t in enumerate(tracks):
        if t.length <= 0:
            continue                       # zero-length segment: no edge
        p0, p1 = t.shape.coords[0], t.shape.coords[-1]
        a = ("pt", _snap(p0, snap))
        b = ("pt", _snap(p1, snap))
        g.add_edge(a, b, t.length, i)
        g.tracks[i] = t
        ends.append((a, (p0[0], p0[1]), t.layer, t.width / 2.0, i))
        ends.append((b, (p1[0], p1[1]), t.layer, t.width / 2.0, i))

    # b) same-layer cap overlap, via a uniform grid (cell >= max join reach)
    if ends:
        cell = max(max(2.0 * hw for _, _, _, hw, _ in ends) + tol, 0.1)
        grid: dict[tuple[int, int], list[int]] = {}
        # end k -> {node: distance} of the ends in cap reach of it, its own
        # node at 0. A short track can have both its end nodes in reach of
        # one end (a T-tap on its body, #1336): joining both makes a loop
        # beside the track that isn't in the copper, also when other tracks
        # carry those nodes on. So of any track's two end nodes in reach,
        # the farther is dropped, and two ends join only when each keeps
        # the other's node.
        reach: list[dict] = [{e[0]: 0.0} for e in ends]
        pairs: list[tuple[int, int, float]] = []
        for k, (_, pt, _, _, _) in enumerate(ends):
            grid.setdefault((int(pt[0] // cell), int(pt[1] // cell)), []).append(k)
        for (cx, cy), members in grid.items():
            neigh = [k for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                     for k in grid.get((cx + dx, cy + dy), ())]
            for ka in members:
                na, pa, la, ha, ta = ends[ka]
                for kb in neigh:
                    if kb <= ka:
                        continue
                    nb, pb, lb, hb, tb = ends[kb]
                    if ta == tb or la != lb:
                        continue
                    d = math.hypot(pa[0] - pb[0], pa[1] - pb[1])
                    if d <= ha + hb + tol:
                        pairs.append((ka, kb, d))
                        for k, o in ((ka, nb), (kb, na)):
                            if d < reach[k].get(o, math.inf):
                                reach[k][o] = d
        span = {(ends[k][0], ends[k + 1][0]): (ends[k][1], ends[k + 1][1])
                for k in range(0, len(ends), 2)}

        def on_body(p, a, b):
            # p projects strictly between a and b
            dx, dy = b[0] - a[0], b[1] - a[1]
            ll = dx * dx + dy * dy
            if ll <= 0:
                return False
            t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ll
            return 0.0 < t < 1.0

        kept = []
        for k, r in enumerate(reach):
            # only where the end sits on that track: at one of its end nodes
            # or on its body (a T-tap). Elsewhere, as on a router's staircase
            # of short steps, the caps' reach is real copper and stays joined.
            # A stub folded back over a track it starts on (its far node one
            # of the track's) is in that track's copper: it drops nothing.
            own, far, at = ends[k][0], ends[k ^ 1][0], ends[k][1]
            drop = {(x if r[x] > r[y] else y) for (x, y), (pa, pb) in span.items()
                    if x != y and x in r and y in r
                    and (own in (x, y) or (far not in (x, y)
                                           and on_body(at, pa, pb)))}
            kept.append(r.keys() - drop)
        for ka, kb, d in pairs:
            if ends[kb][0] in kept[ka] and ends[ka][0] in kept[kb]:
                join(ends[ka][0], ends[kb][0], d)

    # c) via joins
    for vi, v in enumerate(vias):
        vnode = ("via", vi)
        g.add_node(vnode)
        reach = v.diameter / 2.0 + tol
        for node, pt, layer, _, ti in ends:
            if not v.spans(layer):
                continue
            d = math.hypot(pt[0] - v.at[0], pt[1] - v.at[1])
            if d <= reach or (
                    cut_vias and d <= _overlap_reach(tracks[ti], v, tol)
                    and d <= tracks[ti].shape.distance(Point(v.at)) + AT_END):
                join(node, vnode, d)

    # d) pad joins
    for p in pads:
        pnode = ("pad", p.ref, p.number)
        g.add_node(pnode)
        poly = p.poly
        minx, miny, maxx, maxy = poly.bounds
        for node, pt, layer, _, _ in ends:
            if layer not in p.layers:
                continue
            if not (minx - tol <= pt[0] <= maxx + tol
                    and miny - tol <= pt[1] <= maxy + tol):
                continue
            if poly.distance(Point(pt)) <= tol:
                join(node, pnode,
                     math.hypot(pt[0] - p.center[0], pt[1] - p.center[1]))
        for vi, v in enumerate(vias):
            if any(v.spans(ly) for ly in p.layers) \
                    and poly.distance(Point(v.at)) <= tol:
                join(("via", vi), pnode,
                     math.hypot(v.at[0] - p.center[0], v.at[1] - p.center[1]))

    # e) zone-fill joins
    if include_zones:
        j = 0
        for z in bg.zones_of(net):
            for layer, polys in z.fills.items():
                for poly in polys:
                    znode = ("zone", j)
                    j += 1
                    g.add_node(znode)
                    for node, pt, elayer, _, _ in ends:
                        if elayer == layer and poly.distance(Point(pt)) <= tol:
                            join(node, znode, 0.0)
                    for vi, v in enumerate(vias):
                        if (v.spans(layer)
                                and poly.distance(Point(v.at)) <= v.diameter / 2.0):
                            join(("via", vi), znode, 0.0)
    return g


def shortest_path_len(g: NetGraph, a, b) -> float | None:
    """Dijkstra a -> b over edge weights; None if either node is absent or
    unreachable. Heap entries carry a counter so mixed-type nodes never get
    compared on distance ties."""
    if a is None or b is None or a not in g.adj or b not in g.adj:
        return None
    if a == b:
        return 0.0
    tie = itertools.count()
    dist = {a: 0.0}
    pq = [(0.0, next(tie), a)]
    while pq:
        d, _, u = heapq.heappop(pq)
        if u == b:
            return d
        if d > dist.get(u, math.inf):
            continue
        for v, w, _eid in g.adj[u]:
            nd = d + w
            if nd < dist.get(v, math.inf):
                dist[v] = nd
                heapq.heappush(pq, (nd, next(tie), v))
    return dist.get(b)


def shortest_path(g: NetGraph, a, b):
    """Dijkstra a -> b returning (length, [(u, v, weight, edge_id), ...]) in
    path order, or None when either node is absent or b is unreachable. Same
    weights as shortest_path_len, so the two agree on length. Where a track and
    a join (two end caps overlapping past a short track) are equally long, the
    path takes the track, so its tracks add up to the copper it runs on."""
    if a is None or b is None or a not in g.adj or b not in g.adj:
        return None
    tie = itertools.count()
    dist = {a: 0.0}
    prev: dict = {}
    pq = [(0.0, next(tie), a)]
    while pq:
        d, _, u = heapq.heappop(pq)
        if u == b:
            break
        if d > dist.get(u, math.inf):
            continue
        for v, w, eid in g.adj[u]:
            nd = d + w
            old = dist.get(v, math.inf)
            if nd < old - TIE:
                dist[v] = nd
                prev[v] = (u, w, eid)
                heapq.heappush(pq, (nd, next(tie), v))
            elif (nd <= old + TIE and v in prev and eid in g.tracks
                    and prev[v][2] not in g.tracks and w > AT_END):
                prev[v] = (u, w, eid)
    if b not in dist:
        return None
    steps = []
    node = b
    while node != a:
        u, w, eid = prev[node]
        steps.append((u, node, w, eid))
        node = u
    steps.reverse()
    return dist[b], steps


def pad_node(g: NetGraph, pad):
    """The graph node for a Pad object, or None if the pad is not in this
    graph (pad on another net, or graph built for a different net)."""
    n = ("pad", pad.ref, pad.number)
    return n if n in g.adj else None


def bridge_tracks(g: NetGraph) -> set:
    """Edge_ids of SEGMENT edges that are bridges (cut edges) of the graph.

    Tarjan low-link on the multigraph, iterative (nets can chain hundreds of
    segments). Multi-edges are told apart by edge_id - only the specific edge
    used to enter a node is skipped, so a parallel edge between the same node
    pair acts as a back edge and neither copy is a bridge. Self-loops are
    never bridges. Join edges are excluded from the result by construction
    (their ids are not in g.tracks)."""
    disc: dict = {}
    low: dict = {}
    bridges: set = set()
    timer = 0
    for root in g.adj:
        if root in disc:
            continue
        disc[root] = low[root] = timer
        timer += 1
        stack = [(root, None, iter(g.adj[root]))]
        while stack:
            u, in_eid, it = stack[-1]
            pushed = False
            for v, _w, eid in it:
                if v == u or eid == in_eid:
                    continue             # self-loop / the edge we arrived by
                if v in disc:
                    if disc[v] < low[u]:
                        low[u] = disc[v]
                else:
                    disc[v] = low[v] = timer
                    timer += 1
                    stack.append((v, eid, iter(g.adj[v])))
                    pushed = True
                    break
            if not pushed:
                stack.pop()
                if stack:
                    pu = stack[-1][0]
                    if low[u] < low[pu]:
                        low[pu] = low[u]
                    if low[u] > disc[pu] and in_eid in g.tracks:
                        bridges.add(in_eid)
    return bridges


def dead_ends(g: NetGraph, main, cost) -> list[dict]:
    """The branches of a net that leave `main` (a set of nodes, one path's)
    and do not come back: [{foot, tip, cost, length_mm}], one per node of
    `main` that has any, its costliest, costliest first. `cost(track, mm)` is
    a segment's cost. Only cut edges count: copper that rejoins the path, or
    a loop on the way out, is not a dead end."""
    bridges = bridge_tracks(g)
    tie = itertools.count()
    dist = {n: (0.0, 0.0, n) for n in main if n in g.adj}
    pq = [(0.0, next(tie), n) for n in dist]
    heapq.heapify(pq)
    while pq:
        d, _, u = heapq.heappop(pq)
        if d > dist[u][0]:
            continue
        for v, w, eid in g.adj[u]:
            step = cost(g.tracks[eid], w) if eid in bridges else 0.0
            if v not in dist or d + step < dist[v][0]:
                dist[v] = (d + step, dist[u][1] + (w if eid in bridges else 0.0),
                           dist[u][2])
                heapq.heappush(pq, (d + step, next(tie), v))
    best: dict = {}
    for n, (d, mm, foot) in dist.items():
        if d > 0 and (foot not in best or (d, n[0] == "pad") > (
                best[foot]["cost"], best[foot]["tip"][0] == "pad")):
            best[foot] = {"foot": foot, "tip": n, "cost": d, "length_mm": mm}
    return sorted(best.values(), key=lambda b: -b["cost"])

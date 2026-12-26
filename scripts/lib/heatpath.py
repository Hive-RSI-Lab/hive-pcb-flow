"""heatpath.py - what a net's copper is worth to a part that reaches some of
it only through a narrow strip (check_thermal, #2095).

check_thermal's area curve theta(A) takes copper that touches the part. Here
the net's copper within reach is cut into nodes: on each layer the pieces at
least NECK_MM wide, plus the pads of the part and of the net's other heat
sources. What is left between nodes is a neck, with the series resistance

    R = integral of dl / (k * w(l) * t),   k = 380 W/m-K, t the layer's copper

Vias and plated holes join the nodes of two layers through their barrels.
Nodes that touch the part sit at R = 0. Every node gives its copper's share
of the area curve to ambient, g_i = G(A so far + A_i) - G(A so far) with
G = 1/theta, nearest node (least R) first, so with no neck the sum is
1/theta(A), today's figure, and it is lower with one. The node equations are
solved as a resistor network; a second source's loss goes in at its own node.

Left out, all small beside the curve's +/-30 %: spreading inside a node, the
perforation of a pour by holes under HOLE_MM2 (via antipads), and heat that
crosses the FR4. Copper the part can't reach through copper counts for
nothing, unless it lies under the part's pads and no via is near (the screen
credits that plane; see check_thermal on VIA_CREDIT_MIN).
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import nearest_points, unary_union

K_CU_W_MMK = 0.380            # W/(mm K)
NECK_MM = 3.0                 # copper narrower than this between wider pieces
HOLE_MM2 = math.pi * (NECK_MM / 2) ** 2   # a hole this small is no barrier
MIN_NODE_MM2 = 0.05
TOUCH_MM = 0.02               # two polygons this close are one copper
R_TOUCH = 1e-6                # K/W: joined, but keeps the matrix regular
STEPS = 9                     # width samples along a neck


@dataclass
class Node:
    layer: str
    poly: object
    area: float
    home: bool = False
    r_cw: float = math.inf    # least series resistance from the part
    via: int | None = None    # the edge that least path ends with


@dataclass
class Edge:
    a: int
    b: int
    r_cw: float
    neck: dict | None = None  # {width_mm, length_mm, at, layer}; None: vias


@dataclass
class HeatPath:
    theta: float              # part's rise per watt of its own
    far_mm2: float            # copper reached only through a neck
    neck: dict | None         # the neck that holds back the most copper
    # ref -> rise at the part per watt, for a source past a neck
    shared: dict = field(default_factory=dict)


def _polys(shape):
    return [g for g in getattr(shape, "geoms", [shape])
            if g.geom_type == "Polygon" and g.area > 1e-6]


def _fill_holes(poly, pads):
    """The piece without its small holes. One that touches a pad stays: the
    gaps of a thermal relief are what makes its spokes necks."""
    return Polygon(poly.exterior, [
        h for h in poly.interiors if Polygon(h).area > HOLE_MM2
        or any(p.distance(h) < TOUCH_MM for p in pads)])


def _width_at(strip, p, direction, span):
    """Width of `strip` across `direction` at point p; 0 when p is off it."""
    nx, ny = -direction[1], direction[0]
    cut = LineString([(p.x - nx * span, p.y - ny * span),
                      (p.x + nx * span, p.y + ny * span)]).intersection(strip)
    return next((g.length for g in getattr(cut, "geoms", [cut])
                 if g.geom_type == "LineString" and g.distance(p) < 1e-3), 0.0)


def _run_on(solid, p, direction, span, width):
    """How far a neck `width` wide runs on past p into a node: cutting a node
    out of the copper leaves it bulging into the neck's mouth."""
    stop = min(NECK_MM, 1.5 * width)
    lo, hi = 0.0, NECK_MM / 2
    for _ in range(8):
        mid = (lo + hi) / 2
        w = _width_at(solid, Point(p.x + direction[0] * mid,
                                   p.y + direction[1] * mid), direction, span)
        lo, hi = (mid, hi) if 0 < w < stop else (lo, mid)
    return lo


def neck_between(strip, a, b, solid=None):
    """(sum of dl/w, narrowest width, length, its place) of the copper
    `strip` between nodes a and b, both cut from `solid`."""
    pa, pb = nearest_points(a, b)
    # nearest_points may pick a corner of the mouth: aim for the middle of it
    mouths = [strip.buffer(TOUCH_MM).intersection(n) for n in (a, b)]
    if all(not m.is_empty for m in mouths):
        ca, cb = (m.centroid for m in mouths)
        line = LineString([ca, cb])
        if strip.union(a).union(b).buffer(TOUCH_MM).covers(line):
            inside = line.difference(a).difference(b)
            if inside.geom_type == "LineString" and inside.length > 1e-3:
                pa, pb = (Point(inside.coords[0]), Point(inside.coords[-1]))
    length = pa.distance(pb)
    minx, miny, maxx, maxy = strip.bounds
    span = math.hypot(maxx - minx, maxy - miny) + 1.0
    if length > 1e-3:
        direction = ((pb.x - pa.x) / length, (pb.y - pa.y) / length)
        pts = [Point(pa.x + (pb.x - pa.x) * f, pa.y + (pb.y - pa.y) * f)
               for f in ((i + 0.5) / STEPS for i in range(STEPS))]
        widths = [_width_at(strip, p, direction, span) for p in pts]
        if min(widths) > 1e-3:
            i = widths.index(min(widths))
            squares = sum(length / STEPS / w for w in widths)
            if solid is not None:
                near = solid.intersection(strip.buffer(NECK_MM))
                back = (-direction[0], -direction[1])
                for p, way, w in ((pa, back, widths[0]),
                                  (pb, direction, widths[-1])):
                    more = _run_on(near, p, way, span + NECK_MM, w)
                    squares, length = squares + more / w, length + more
            return squares, widths[i], length, (pts[i].x, pts[i].y)
    # a bent strip: the rectangle with its area and perimeter
    half, area = strip.exterior.length / 2, strip.area
    root = math.sqrt(max(0.0, half * half / 4 - area))
    width, run = half / 2 - root, half / 2 + root
    if run < length:
        width, run = area / length, length
    p = strip.representative_point()
    return run / max(width, 1e-3), width, run, (p.x, p.y)


def _layer_nodes(copper, pads):
    """(node polygons, [(strip, the piece it is cut from)]) of one layer."""
    nodes, strips = [], []
    for piece in _polys(copper):
        solid = _fill_holes(piece, pads)
        r = NECK_MM / 2
        wide = solid.buffer(-r).buffer(r * 1.001).intersection(solid)
        wide = [g for g in _polys(wide) if g.area > MIN_NODE_MM2]
        own = [p for p in pads if p.intersects(solid)]
        found = _polys(unary_union(wide + [p.intersection(solid)
                                           for p in own]))
        if not found:
            found = [solid]
        nodes += found
        strips += [(s, solid) for s in _polys(solid.difference(unary_union(found)))
                   if s.area > 1e-4]
    return nodes, strips


def _join(nodes, strip, solid, first, layer, t_mm):
    """Edges through one strip. Three or more nodes on it are chained along
    the shortest links; its copper is split between the nodes it touches."""
    touch = [i for i in range(first, len(nodes))
             if nodes[i].poly.distance(strip) < TOUCH_MM]
    for i in touch:
        nodes[i].area += strip.area / len(touch)
    links = sorted((nodes[i].poly.distance(nodes[j].poly), i, j)
                   for k, i in enumerate(touch) for j in touch[k + 1:])
    group = {i: i for i in touch}
    edges = []
    for _, i, j in links:
        if group[i] == group[j]:
            continue
        old = group[j]
        group = {k: group[i] if g == old else g for k, g in group.items()}
        squares, width, length, at = neck_between(strip, nodes[i].poly,
                                                  nodes[j].poly, solid)
        edges.append(Edge(i, j, max(R_TOUCH, squares / (K_CU_W_MMK * t_mm)),
                          {"width_mm": width, "length_mm": length, "at": at,
                           "layer": layer}))
    return edges


def _nearest(nodes, layer, shape):
    """The node of `layer` a via's land touches, or the one next to the strip
    it lands on; None when it reaches no copper there."""
    best = min(((n.poly.distance(shape), i) for i, n in enumerate(nodes)
                if n.layer == layer), default=(math.inf, -1))
    return best[1] if best[0] < NECK_MM else None


def _reach(nodes, edges):
    """Least resistance from the part to every node, and the edge it ends in."""
    by = {}
    for k, e in enumerate(edges):
        by.setdefault(e.a, []).append((e.b, k))
        by.setdefault(e.b, []).append((e.a, k))
    heap = [(0.0, i) for i, n in enumerate(nodes) if n.home]
    for _, i in heap:
        nodes[i].r_cw = 0.0
    while heap:
        r, i = heapq.heappop(heap)
        if r > nodes[i].r_cw:
            continue
        for j, k in by.get(i, ()):
            if r + edges[k].r_cw < nodes[j].r_cw - 1e-12:
                nodes[j].r_cw, nodes[j].via = r + edges[k].r_cw, k
                heapq.heappush(heap, (nodes[j].r_cw, j))


def _necks_to(nodes, edges, i):
    """The necks on node i's least path from the part."""
    seen, held = set(), []
    while nodes[i].via is not None and i not in seen:
        seen.add(i)
        e = edges[nodes[i].via]
        if e.neck:
            held.append(nodes[i].via)
        i = e.a if e.b == i else e.b
    return held


def _worst_neck(nodes, edges):
    """(copper behind a neck, the neck with the most of it behind it)."""
    far, behind = 0.0, {}
    for i, n in enumerate(nodes):
        if n.home or math.isinf(n.r_cw):
            continue
        held = _necks_to(nodes, edges, i)
        if held:
            far += n.area
        for k in held:
            behind[k] = behind.get(k, 0.0) + n.area
    if not behind:
        return 0.0, None
    k = max(behind, key=lambda k: behind[k] * edges[k].r_cw)
    return far, dict(edges[k].neck, r_cw=edges[k].r_cw, held_mm2=behind[k])


def solve(copper, thickness, pads, theta_of, *, home=None, drills=(),
          barrel_r=None, sources=None) -> HeatPath | None:
    """The part's thermal resistance over a net's copper within reach.

    copper     {layer: polygon}, clipped to the reach
    thickness  {layer: copper mm}
    pads       {layer: [polygon]}, the part's own pads
    theta_of   the area curve, C/W for a copper area in mm2
    home       {layer: [polygon]}: copper these touch counts as touching the
               part (default: its pads)
    drills     [(land polygon, drill mm, layers)] of the net's vias and
               plated holes
    barrel_r   f(drill mm, layer, layer) -> C/W
    sources    {ref: {layer: [polygon]}} of the other heat sources on the net

    None when nothing in `home` touches the copper."""
    home = pads if home is None else home
    sources = sources or {}
    nodes: list[Node] = []
    edges: list[Edge] = []
    for layer, shape in copper.items():
        own = list(pads.get(layer, ()))
        for polys in sources.values():
            own += polys.get(layer, ())
        first = len(nodes)
        found, strips = _layer_nodes(shape, own)
        nodes += [Node(layer, p, p.intersection(shape).area) for p in found]
        for s, solid in strips:
            edges += _join(nodes, s, solid, first, layer, thickness[layer])
    for n in nodes:
        n.home = any(n.poly.intersects(s) for s in home.get(n.layer, ()))
    if not any(n.home for n in nodes):
        return None
    barrels: dict[tuple, float] = {}
    for land, drill, layers in drills:
        at = [i for i in (_nearest(nodes, lyr, land)
                          for lyr in copper if lyr in layers) if i is not None]
        for i, j in zip(at, at[1:]):
            r = barrel_r(drill, nodes[i].layer, nodes[j].layer)
            if not math.isinf(r):
                barrels[(i, j)] = barrels.get((i, j), 0.0) + 1.0 / r
    edges += [Edge(i, j, 1.0 / g) for (i, j), g in barrels.items()]
    _reach(nodes, edges)

    live = sorted((i for i, n in enumerate(nodes) if not math.isinf(n.r_cw)),
                  key=lambda i: nodes[i].r_cw)
    index = {i: 0 if nodes[i].home else None for i in live}
    size = 1
    for i in live:
        if index[i] is None:
            index[i], size = size, size + 1
    m = np.zeros((size, size))
    area = sum(nodes[i].area for i in live if nodes[i].home)
    g = 1.0 / theta_of(area)
    m[0, 0] = g
    for i in live:
        if nodes[i].home:
            continue
        area += nodes[i].area
        more = 1.0 / theta_of(area)
        m[index[i], index[i]] += more - g
        g = more
    for e in edges:
        if e.a in index and e.b in index and index[e.a] != index[e.b]:
            a, b, c = index[e.a], index[e.b], 1.0 / e.r_cw
            m[a, a] += c
            m[b, b] += c
            m[a, b] -= c
            m[b, a] -= c
    watt = np.zeros(size)
    watt[0] = 1.0
    rise = np.linalg.solve(m, watt)      # symmetric: rise at i per watt here
    far, neck = _worst_neck(nodes, edges)      # = rise here per watt at i
    shared = {}
    for ref, polys in sources.items():
        # the loss goes in where most of the source's pad is
        hit = {k: sum(nodes[k].poly.intersection(p).area
                      for p in polys.get(nodes[k].layer, ())) for k in live}
        k = max(hit, key=hit.get, default=None)
        if k is not None and hit[k] > 0 and _necks_to(nodes, edges, k):
            shared[ref] = float(rise[index[k]])
    return HeatPath(float(rise[0]), far, neck, shared)

"""pour_edge.py - a whole-board pour that stops short of one board side.

When a board grows, the pour drawn for the old outline stays where it was
and fills as well as before: DRC has nothing to say, and the new strip has
no ground under it. So a pour whose drawn outline covers most of the board
is held to every side of it: one that ends more than the fab's
copper-to-edge distance and MARGIN_MM short along a whole side is a
warning, `dfm_zone_short_of_edge`.

What is judged is the zone's drawn outline, not its fill: a fill pulled
back around a connector is the board's own doing. Zones of one net on one
layer count as one pour. A side another net's zone fills, or a rule area
keeps clear (an antenna), isn't short, nor one another net's track runs
along in the strip left over (a sense loop, a guard); nor is a stretch
shorter than SIDE_FRAC of the side. A side runs MIN_SIDE_MM and at least
SPAN_FRAC of the board's extent along it: the shoulders beside a connector
tongue are drawn round on purpose. A board with no such side (a disc) is
judged on its whole edge. One warning per net and side names the layers.

dfm_check.py runs it as the `pour_edge` family. Millimetres, board frame.
"""
from __future__ import annotations

from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

import checklib

CHECK = "dfm"
SOURCE = "check.dfm"
KIND = "dfm_zone_short_of_edge"
COVER_FRAC = 0.8    # a pour over this much of the board is a board-wide one
MARGIN_MM = 0.5     # room past the fab's copper-to-edge before it is short
SPAN_FRAC = 0.5     # of the board's extent along it a side must run
SIDE_FRAC = 0.8     # of a side the pour must miss to count as short of it
MIN_SIDE_MM = 5.0   # a shorter edge is a notch or a corner, not a side
PROBE_MM = 0.05     # how far inside the reach a side is sampled


def sides(outline) -> list[LineString]:
    """The board's long straight sides, or its whole edge when it has none."""
    ring = outline.exterior.simplify(0.02)
    pts = list(ring.coords)[:-1]
    # a ring may start mid-side: turn it to start at a corner
    for i in range(len(pts)):
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
        if abs((b[0] - a[0]) * (c[1] - b[1])
               - (b[1] - a[1]) * (c[0] - b[0])) > 1e-3:
            pts = pts[i:] + pts[:i]
            break
    ring = LineString([*pts, pts[0]]).simplify(0.02)
    pts = list(ring.coords)
    out = [LineString(s) for s in zip(pts, pts[1:], strict=False)]
    return [s for s in out if s.length >= max(
        MIN_SIDE_MM, SPAN_FRAC * _extent(s, pts))] or [ring]


def _extent(side: LineString, pts: list) -> float:
    """How far the board reaches in the direction of `side`."""
    (ax, ay), (bx, by) = side.coords
    at = [(x * (bx - ax) + y * (by - ay)) / (side.length or 1.0)
          for x, y in pts]
    return max(at) - min(at)


def _inner(side: LineString, outline, reach: float):
    """The line `reach` inside the board along `side`, its ends cut back."""
    ends = min(reach, side.length / 4)
    if len(side.coords) > 2:
        return outline.buffer(-reach).boundary
    a = side.interpolate(ends)
    b = side.interpolate(side.length - ends)
    dx, dy = (b.x - a.x) / (side.length - 2 * ends), \
        (b.y - a.y) / (side.length - 2 * ends)
    for sx, sy in ((-dy, dx), (dy, -dx)):
        line = LineString([(a.x + sx * reach, a.y + sy * reach),
                           (b.x + sx * reach, b.y + sy * reach)])
        if outline.contains(line.centroid):
            return line
    return None


def check(bg, to_edge_mm: float) -> tuple[list[dict], dict]:
    """-> (violations, {"pour_edge": {...}})."""
    vios: list[dict] = []
    board = bg.outline
    if board is None or board.is_empty:
        return vios, {"pour_edge": {"pours": 0}}
    reach = to_edge_mm + MARGIN_MM
    by: dict = {}
    for z in bg.zones_of():
        if z.teardrop or len(z.outline or ()) < 3:
            continue
        for layer in z.layers:
            by.setdefault(layer, {}).setdefault(z.net or "", []).append(
                Polygon(z.outline).buffer(0))
    areas = list(bg.rule_areas) + list(getattr(bg, "footprint_rule_areas", []))
    lines = sides(board)
    n = 0
    found: dict = {}        # (net, side) -> [(layer, gap, cover, at)]
    for layer, nets in sorted(by.items()):
        clear = [ra["outline"].buffer(reach) for ra in areas
                 if layer in ra["layers"]]
        for net, polys in sorted(nets.items()):
            pour = unary_union(polys)
            if not net or pour.intersection(board).area \
                    < COVER_FRAC * board.area:
                continue
            n += 1
            other = [p for m, ps in nets.items() if m != net for p in ps]
            have = unary_union([pour.buffer(PROBE_MM), *other, *clear])
            for i, side in enumerate(lines):
                line = _inner(side, board, reach)
                if line is None or line.is_empty:
                    continue
                miss = line.difference(have)
                if miss.length < SIDE_FRAC * line.length:
                    continue
                # the strip from the side to where the pour starts
                strip = LineString(line.coords).buffer(
                    max(reach, pour.distance(line)), cap_style="flat")
                if sum(t.shape.intersection(strip).length
                       for t in bg.tracks_of(layer=layer) if t.net != net) \
                        >= SIDE_FRAC * line.length:
                    continue
                at = miss.interpolate(miss.length / 2) \
                    if miss.geom_type == "LineString" else \
                    miss.representative_point()
                cover = pour.intersection(board).area / board.area
                found.setdefault((net, i), []).append(
                    (layer, reach + pour.distance(at), cover, at))
    for (net, i), hits in sorted(found.items()):
        side = lines[i]
        layer, gap, cover, at = max(hits, key=lambda h: h[1])
        vios.append(checklib.violation(
            CHECK, "warning", (at.x, at.y), layer, net, [],
            f"{net} pour on {', '.join(h[0] for h in hits)} covers "
            f"{cover * 100:.0f}% of the board and stops {gap:.2f} mm short of "
            f"this {side.length:.1f} mm side (a pour reaches to within "
            f"{reach:.2f}): was it drawn for a smaller board? Drag its "
            "outline out to the edge and refill",
            SOURCE, kind=KIND, gap_mm=checklib.rnd(gap),
            side_mm=checklib.rnd(side.length), layers=[h[0] for h in hits]))
    return vios, {"pour_edge": {"pours": n}}

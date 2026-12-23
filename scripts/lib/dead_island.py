"""dead_island.py - filled zone islands that no pad, via or track holds.

A filled piece of a net's zone with no pad, via or track of that net on it is
copper joined to nothing: it carries no current, shields nothing, and floats
beside whatever runs past it. KiCad drops such pieces when it fills, unless
the zone's island removal is off or keeps the larger ones, so one in the file
usually marks a lost stitching via or a pour cut off by a later track.

Pieces of the same net that touch on a layer (two zones side by side, a
teardrop) are one piece here: an anchor on any of them holds them all. A zone
with no net is copper meant to float (thieving) and isn't judged; nor is an
unfilled zone, which has no copper to look at.

dfm_check.py runs it as the `dead_island` family. Millimetres, board frame.
"""
from __future__ import annotations

from shapely.geometry import Point
from shapely.strtree import STRtree

import checklib

CHECK = "dfm"
SOURCE = "check.dfm"
KIND = "dfm_dead_island"
TOUCH_MM = 0.01  # copper this close is joined (coordinate rounding)


def _anchors(bg, net: str, layer: str) -> list:
    """The copper of `net`'s pads, vias and tracks on `layer`."""
    out = [p.poly for p in bg.pads_of(net=net, layer=layer)]
    out += [t.poly for t in bg.tracks_of(net=net) if t.layer == layer]
    out += [v.poly for v in bg.vias_of(net=net) if layer in v.layers]
    return [g for g in out if g is not None and not g.is_empty]


def _groups(polys: list) -> list[list[int]]:
    """Indexes of `polys` in groups that touch each other."""
    tree = STRtree(polys)
    left, out = set(range(len(polys))), []
    while left:
        todo, grp = [left.pop()], []
        while todo:
            i = todo.pop()
            grp.append(i)
            near = {int(j) for j in tree.query(polys[i], predicate="dwithin",
                                               distance=TOUCH_MM)} & left
            left -= near
            todo += near
        out.append(sorted(grp))
    return out


def _nearest_pad(bg, net: str, piece) -> tuple:
    """-> (pad, distance) of the net's pad nearest `piece`, any layer."""
    return min(((p, p.poly.distance(piece)) for p in bg.pads_of(net=net)
                if p.poly is not None), key=lambda t: t[1], default=(None, None))


def check(bg) -> tuple[list[dict], dict]:
    """-> (violations, facts): one warning per dead piece."""
    vios, seen = [], 0
    fills: dict = {}
    for z in bg.zones_of():
        for layer, polys in z.fills.items():
            if z.net:
                fills.setdefault((z.net, layer), []).extend(
                    (q, z) for q in polys if not q.is_empty)
    for (net, layer), items in sorted(fills.items()):
        polys = [q for q, _ in items]
        anchors = _anchors(bg, net, layer)
        tree = STRtree(anchors) if anchors else None
        for grp in _groups(polys):
            if all(items[i][1].teardrop for i in grp):
                continue
            seen += 1
            if tree is not None and any(
                    len(tree.query(polys[i], predicate="dwithin",
                                   distance=TOUCH_MM)) for i in grp):
                continue
            big = max((polys[i] for i in grp), key=lambda q: q.area)
            area = sum(polys[i].area for i in grp)
            at: Point = big.representative_point()
            pad, dist = _nearest_pad(bg, net, big)
            near = (f"the nearest {net} pad is {pad.ref}.{pad.number}, "
                    f"{dist:.2f} mm away" if pad is not None
                    else f"the board has no {net} pad")
            vios.append(checklib.violation(
                CHECK, "warning", (at.x, at.y), layer, net,
                [pad.ref] if pad is not None else [],
                f"{area:.2f} mm2 piece of the {net} zone on {layer} touches "
                f"no pad, via or track of {net}: dead copper; {near}. Stitch "
                "it with a via, or let KiCad remove it (zone island removal)",
                SOURCE, kind=KIND, area_mm2=checklib.rnd(area),
                nearest_pad=f"{pad.ref}.{pad.number}" if pad else None,
                nearest_mm=checklib.rnd(dist) if pad else None))
    return vios, {"zone_pieces": seen}

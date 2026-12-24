"""plane_region - was each planned plane poured where the constraints put it?

planes_gen pours constraints.json["planes"]; after it a board can be resized,
its origin moved, a pour deleted or cut back by hand, and nothing compared the
plan with the copper again (#1623). check_current calls judge() on the filled
board. Per planes[] entry (net, layer, region; no region = the whole board):

 plane_region_off_board  error when REGION_OFF_ERROR of the region or more lies
    outside Edge.Cuts: the rectangle was written against another origin or an
    older outline, so nothing of it can be poured. A warning when half of it
    does, or when it reaches more than PAST_BOX_MM past the outline's bounding
    box. A region that covers the whole board is a full pour drawn oversize:
    never reported.
 plane_not_poured  the net has no zone fill inside the region. An error when
    the net has a pad, via or track there to feed, or no pour on that layer at
    all; otherwise a warning (a rectangle left in the plan after the pour was
    given to another net).
 plane_pour_short  a warning: the net's filled zones, by their outlines, leave
    more than 1 - COVER_MIN of the region's usable area out, or fill less than
    FILL_MIN of it.

The usable area is the region inside Edge.Cuts less EDGE_MM, less rule areas
that forbid pours, and less other nets' copper with the zone's clearance; gaps
too narrow for the zone's own minimum width and pieces that hold no pad, via or
track of the net (KiCad removes such an island) don't count. Another net's pour
is taken off only when it is not the larger planned plane around this one: a
supply island nobody poured is full of the ground plane it should have cut.

Outlines carry the 90 % rule, not the fill, because thermal gaps and netclass
clearances wider than the zone's own take up to 15 % of a crowded outer layer
(PCB-0020-A F.Cu GND, whole and correct, fills 86 % of its usable area).

plane_pour_short is a warning because a cut-back can be meant (PCB-0024-A gave
part of its In2.Cu BANK plane to signals). The plan is still wrong then: the
next planes_gen run reads it.
"""
from __future__ import annotations

from shapely.geometry import Polygon, box
from shapely.ops import unary_union

import checklib

REGION_OFF_ERROR = 0.90   # share of the region outside Edge.Cuts: error
REGION_OFF_WARN = 0.50    # ... warning
PAST_BOX_MM = 1.0         # region past the outline's bounding box: warning
WHOLE_BOARD = 0.98        # a region holding this much of the board is full
COVER_MIN = 0.90          # zone outlines over the usable area
FILL_MIN = 0.60           # zone fill over the usable area
EDGE_MM = 0.5             # copper pulled back from the edge (planes_gen inset)
CLEARANCE_MM = 0.2        # a zone that states none
MIN_WIDTH_MM = 0.25       # a zone that states none
REACH_MM = 0.6            # pad to fill across a thermal gap
EPS_MM2 = 0.05


def _polys(g) -> list:
    return [p for p in getattr(g, "geoms", [g])
            if p.geom_type == "Polygon" and p.area > EPS_MM2]


def _rect(entry: dict):
    r = entry.get("region")
    if r is None:
        return None
    if not (isinstance(r, (list, tuple)) and len(r) == 4
            and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                    for v in r) and r[2] > r[0] and r[3] > r[1]):
        raise ValueError("region is not [x1, y1, x2, y2] in mm")
    return box(*r)


def _pours(bg, net: str, layer: str) -> list:
    return [z for z in bg.zones_of(net, layer) if not z.teardrop]


def _items(bg, net, layer: str, area) -> list:
    """Pads, vias and tracks (net None: of every net) touching `area`."""
    out = (bg.pads_of(net, layer) + bg.vias_of(net, layer)
           + bg.tracks_of(net, layer))
    return [i for i in out if i.poly.intersects(area)]


def _yields(planned: dict, net: str, layer: str, size: float) -> set:
    """Nets whose planned plane on the layer is larger than this one: their
    pour goes around it, so their fill inside it doesn't excuse it."""
    return {n for (n, la), a in planned.items()
            if la == layer and n != net and a > size}


def _usable(bg, net: str, layer: str, target, clr: float, width: float,
            ignore: set):
    """The part of `target` a pour of `net` could and should fill."""
    near = target.buffer(clr + 1.0)
    block = [i.poly for i in _items(bg, None, layer, near) if i.net != net]
    for z in bg.zones_of(None, layer):
        if z.net == net or z.net in ignore:
            continue
        fill = z.fill_on(layer)
        if fill.intersects(near):
            block.append(fill.intersection(near))
    free = target
    if block:
        free = free.difference(unary_union(block).buffer(clr))
    for ra in list(bg.rule_areas) + list(bg.footprint_rule_areas):
        if layer in ra["layers"] \
                and ra["flags"].get("copperpour") == "not_allowed":
            free = free.difference(ra["outline"].buffer(0))
    half = width / 2.0
    free = free.buffer(-half).buffer(half)
    own = [i.poly for i in _items(bg, net, layer, target)]
    if not own:
        return Polygon()
    own = unary_union(own).buffer(REACH_MM)
    return unary_union([p for p in _polys(free) if p.intersects(own)])


def _finding(script, sev, area, entry, msg, kind, **facts):
    at = area.representative_point() if not area.is_empty else None
    return checklib.violation(
        script, sev, (at.x, at.y) if at else None, entry["layer"],
        entry["net"], [], msg, script, kind=kind,
        region=list(entry["region"]) if entry.get("region") else None, **facts)


def _off_board(script: str, bg, entry: dict, i: int, region):
    """(finding or None, True when nothing is left to judge)."""
    if region.intersection(bg.outline).area >= WHOLE_BOARD * bg.outline.area:
        return None, False
    off = region.difference(bg.outline).area / region.area
    bx, rx = bg.outline.bounds, region.bounds
    past = max(bx[0] - rx[0], bx[1] - rx[1], rx[2] - bx[2], rx[3] - bx[3])
    if off < REGION_OFF_WARN and past <= PAST_BOX_MM:
        return None, False
    gone = off >= REGION_OFF_ERROR
    where = ", ".join(f"{v:g}" for v in bx)
    return _finding(
        script, "error" if gone else "warning", region, entry,
        f"planes[{i}]: {off:.0%} of the region planned for {entry['net']} on "
        f"{entry['layer']} lies outside the board outline ({where}): check "
        f"the origin it was written against, or the resized outline",
        "plane_region_off_board", outside=checklib.rnd(off),
        past_mm=checklib.rnd(max(past, 0.0))), gone


def _judge(script: str, bg, entry: dict, i: int, planned: dict):
    net, layer = entry["net"], entry["layer"]
    rect = _rect(entry)
    out, fact = [], {"net": net, "layer": layer, "region": entry.get("region")}
    region = rect if rect is not None else box(*bg.outline.bounds)
    if rect is not None:
        v, gone = _off_board(script, bg, entry, i, rect)
        if v:
            out.append(v)
        if gone:
            return out, fact
    target = region.intersection(bg.outline.buffer(-EDGE_MM))
    if target.area <= EPS_MM2:
        return out, fact
    pours = _pours(bg, net, layer)
    fill = unary_union([z.fill_on(layer) for z in pours]) \
        .intersection(target) if pours else Polygon()
    if fill.area <= EPS_MM2:
        feeds = _items(bg, net, layer, target)
        sev = "error" if feeds or not pours else "warning"
        there: dict = {}
        for z in bg.zones_of(None, layer):
            if z.net and z.net != net and not z.teardrop:
                a = z.fill_on(layer).intersection(target).area
                if a > EPS_MM2:
                    there[z.net] = there.get(z.net, 0.0) + a
        others = sorted(there, key=lambda n: (-there[n], n))
        out.append(_finding(
            script, sev, target, entry,
            f"planes[{i}]: the {net} pour planned on {layer} has no copper in "
            f"its region" + (f"; {', '.join(others[:3])} is poured there"
                             if others else "")
            + (": run planes_gen, or fix the plan" if sev == "error" else
               ", and nothing of that net is there to feed: take the "
               "rectangle out of the plan"),
            "plane_not_poured", others=others))
        return out, fact
    clr = max([z.clearance or 0.0 for z in pours]) or CLEARANCE_MM
    width = max([z.min_thickness or 0.0 for z in pours]) or MIN_WIDTH_MM
    use = _usable(bg, net, layer, target, clr, width,
                  _yields(planned, net, layer, region.area))
    if use.area <= EPS_MM2:
        return out, fact
    drawn = unary_union([Polygon(z.outline).buffer(0) for z in pours
                         if len(z.outline) >= 3 and z.fill_on(layer).area > 0])
    cover = use.intersection(drawn).area / use.area
    filled = use.intersection(
        bg.net_copper(net, layer).buffer(0.02)).area / use.area
    fact.update(outline_cover=checklib.rnd(cover),
                fill_cover=checklib.rnd(filled))
    if cover < COVER_MIN or filled < FILL_MIN:
        short = cover < COVER_MIN
        bare = use.difference(drawn if short else fill)
        big = max(_polys(bare), key=lambda p: p.area, default=bare)
        out.append(_finding(
            script, "warning", big, entry,
            f"planes[{i}]: the {net} pour on {layer} "
            + (f"is drawn over {cover:.0%}" if short else
               f"fills {filled:.0%}")
            + f" of the area planned for it ({bare.area:.0f} mm2 left out): "
            "run planes_gen, or put the cut-back in the plan, which the next "
            "planes_gen run reads",
            "plane_pour_short", outline_cover=checklib.rnd(cover),
            fill_cover=checklib.rnd(filled), bare_mm2=checklib.rnd(bare.area),
            bare_box=[checklib.rnd(v, 2) for v in big.bounds]))
    return out, fact


def judge(script: str, bg, cons: dict) -> tuple[list, list, list]:
    """(violations, facts per judged entry, not_judged lines)."""
    entries = cons.get("planes") or []
    if not entries:
        return [], [], []
    if bg.outline.is_empty:
        return [], [], ["planes: the board has no closed outline, so its "
                        "planned pours were not compared with it"]
    planned: dict = {}
    for e in entries:
        try:
            r = _rect(e)
        except (ValueError, AttributeError):
            continue
        key = (e.get("net"), e.get("layer"))
        planned[key] = max(planned.get(key, 0.0),
                           (r if r is not None else bg.outline).area)
    out, facts, skipped = [], [], []
    for i, e in enumerate(entries):
        try:
            net, layer = e.get("net"), e.get("layer")
            if net not in bg.nets or layer not in bg.copper_layers:
                raise ValueError(f"{net} on {layer} isn't on this board")
            vs, fact = _judge(script, bg, e, i, planned)
        except (ValueError, AttributeError) as err:
            skipped.append(f"planes[{i}]: not compared with the board: {err}")
            continue
        out += vs
        facts.append(fact)
    return out, facts, skipped

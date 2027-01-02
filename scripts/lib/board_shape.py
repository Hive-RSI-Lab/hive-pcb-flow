"""board_shape.py - faults in the shape of the board that DRC passes.

KiCad asks that the outline is closed and the copper stays off it. It doesn't
ask whether the board that is left is strong enough, or whether the fab's
round cutter can make the shape. Eight findings, from the outline Gerber, the
drill files and the BOARD file, held to the `board_shape` block of
reference/jlc_capabilities.yaml (a fab whose file has no such block isn't
judged):

- `dfm_thin_strip`: under 0.7 mm of board left between a cutout and the edge
  of the board (an error under 0.3 mm) or the next cutout. A round hole drawn
  on Edge.Cuts counts from MAX_BITE_MM up: smaller ones are break holes, which
  sit close together on purpose. Holes in the drill files are dfm_hole_to_edge.
- `dfm_square_corner`: a square opening or notch something may have to fit
  into, drawn with sharp inside corners. The cutter is round and leaves a
  fillet in each. Sharp corners are common and mostly harmless, so an opening
  counts only when it is wider than the 2 mm gap left between the boards of a
  panel, or when a note on the board asks for square corners or names a
  tongue. An opening beside break holes is such a gap and never counts.
  Corner relief ("dog bones") keeps it quiet. One warning per board.
- `dfm_solid_rail`: a strip with no part on it, held on by tabs, that is
  meant to be broken off and can't be: a tab has no row of break holes and no
  note says V-score.
- `dfm_countersink_depth`: a countersink that leaves 0.2 mm of straight hole
  wall or less. The screw head then pulls through, and the hole's size is no
  longer set by the drill.
- `dfm_counterbore`: a flat-bottomed recess, which the fab doesn't make.
- `dfm_narrow_board`: a finger or neck of the outline itself under 2 mm wide.
  A disc of 2 mm is rolled round inside the outline and what it can't reach is
  measured. A finger counts when it is at least as long as it is wide, a neck
  always. A corner isn't a finger, and a tab with break holes is meant to be
  narrow. One warning per board.
- `dfm_second_outline`: another closed shape outside the board's outline (an
  error), or one that overlaps it or shares a side with it (a warning, and
  quiet when a note says V-score). Every check here judges the largest only.
- `dfm_outline_width`: the outline drawn with a line so wide that its inner and
  outer side differ from its middle by more than the fab's milling tolerance.

Not seen: a strip of 0.7 to 2 mm between a cutout and the edge, a panel whose
pieces all carry parts, a countersink that is only asked for in a note, and one
in a via.

dfm_check.py runs it as the `board_shape` family. Millimetres, board frame.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import nearest_points

import checklib

CHECK = "dfm"
SOURCE = "check.dfm"
KINDS = ("dfm_thin_strip", "dfm_square_corner", "dfm_solid_rail",
         "dfm_countersink_depth", "dfm_counterbore", "dfm_narrow_board",
         "dfm_second_outline", "dfm_outline_width")
TOL_MM = 0.0005
MAX_BITE_MM = 1.05      # the largest hole taken for a break hole (JLC 0.5-0.8)
RAIL_GAP_MM = 3.2       # the widest gap between a board and its rail
RAIL_GAP_LENGTH_MM = 10.0
RAIL_MIN_AREA_MM2 = 20.0
RAIL_WIDE_MM = 15.0     # a wider piece is half of a board, not a rail
SHOWN = 4               # places named in one finding

_NOTE = re.compile(r'\((?:gr_text|gr_text_box|fp_text\s+\w+)\s+(?:locked\s+)?'
                   r'"((?:[^"\\]|\\.)*)"')
_SQUARE = re.compile(r"\b(?:square|sharp|90 ?deg\w*)[ -]+(?:inside |inner |"
                     r"internal )?corners?\b|\btongue\b", re.I)
_SCORE = re.compile(r"\bv[ -]?(?:cut|scor|groov)", re.I)


def notes_of(pcb) -> str:
    """Every text drawn on the board, on any layer."""
    return "\n".join(_NOTE.findall(
        Path(pcb).read_text(encoding="utf-8", errors="replace")))


def _polys(g) -> list:
    return [p for p in getattr(g, "geoms", [g])
            if p.geom_type == "Polygon" and not p.is_empty]


def _sides(poly) -> tuple[float, float, list]:
    """(short side, long side, corners) of the smallest box around it."""
    q = poly.minimum_rotated_rectangle
    if q.geom_type != "Polygon":
        return 0.0, q.length, []
    c = list(q.exterior.coords)
    a, b = math.dist(c[0], c[1]), math.dist(c[1], c[2])
    return min(a, b), max(a, b), c


def _bite(p) -> bool:
    """A round cutout small enough to be a break hole."""
    r = shapely.minimum_bounding_radius(p)
    return 2 * r <= MAX_BITE_MM and p.area > 0.9 * math.pi * r * r


def thin_strips(outline, lo: float) -> list:
    """[(width, (x, y), "edge" | "cutout")] of every strip under `lo`."""
    voids = [v for v in map(Polygon, outline.interiors) if not _bite(v)]
    out = []
    for i, v in enumerate(voids):
        for what, o in [("edge", outline.exterior),
                        *(("cutout", w) for w in voids[i + 1:])]:
            d = v.distance(o)
            if d < lo - TOL_MM:
                a, b = nearest_points(v, o)
                out.append((d, ((a.x + b.x) / 2, (a.y + b.y) / 2), what))
    return out


def sharp_corners(outline, r: float) -> list:
    """[(opening, [(x, y), ...])]: the corners of each cutout and edge notch
    in which a round cutter of radius r leaves board standing."""
    solid = Polygon(outline.exterior)
    around = solid.envelope.buffer(4 * r + 2, join_style="mitre")
    left = []
    # a square corner loses r2(1 - pi/4): half of that is a corner already
    # rounded to about 0.7 r, which is left alone
    least = 0.5 * r * r * (1 - math.pi / 4)
    for void in [*map(Polygon, outline.interiors),
                 *_polys(around.difference(solid))]:
        reached = void.buffer(-r + TOL_MM).buffer(r, quad_segs=32)
        left += [p for p in _polys(void.difference(reached))
                 if p.area > least and p.distance(solid) < 0.01]
    out = []
    for v in [*map(Polygon, outline.interiors),
              *_polys(solid.convex_hull.difference(solid))]:
        at = [(p.centroid.x, p.centroid.y) for p in left
              if v.distance(p.centroid) < r / 4]
        if at:
            out.append((v, at))
    return out


def square_openings(outline, r: float, gap: float, bites, noted: bool) -> list:
    """The sharp-cornered openings something may have to fit into:
    [(opening, short side, long side, [corner, ...])]."""
    out = []
    for v, at in sharp_corners(outline, r):
        short, long_, _ = _sides(v)
        if len(at) < 2 or v.area < 0.95 * short * long_:
            continue
        if short <= gap + 0.01 and not noted:
            continue
        if any(v.distance(b) < 1.5 for b in bites):
            continue                    # the gap beside a breakaway tab
        out.append((v, short, long_, at))
    return out


def solid_rails(outline, parts, bites) -> list:
    """[(piece, [width of a tab with no break holes, ...], (x, y) of one)]:
    strips with no part on them, held on by tabs across a narrow gap."""
    wide = outline.buffer(RAIL_GAP_MM / 2, join_style="mitre").buffer(
        -RAIL_GAP_MM / 2, join_style="mitre")
    out, seen = [], []
    for g in _polys(wide.difference(outline).buffer(-0.05).buffer(0.05)):
        w, length, c = _sides(g)
        if length < RAIL_GAP_LENGTH_MM or w > RAIL_GAP_MM + 0.1:
            continue
        a, b = max(((c[i], c[i + 1]) for i in range(2)),
                   key=lambda s: math.dist(*s))
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        m, far = g.centroid, math.dist(outline.bounds[:2], outline.bounds[2:])
        if any(s.distance(m) < 0.5 for s in seen):
            continue
        line = LineString([(m.x - ux * far, m.y - uy * far),
                           (m.x + ux * far, m.y + uy * far)])
        seen.append(line)
        cut = line.intersection(outline)
        tabs = [t for t in getattr(cut, "geoms", [cut]) if t.length > 0.1]
        span = line.intersection(outline.envelope).length
        if not tabs or sum(t.length for t in tabs) > 0.5 * span:
            continue                    # a slot in a board, not a gap
        # break holes sit on the edge of the tab, in or beside the gap
        solid = [t for t in tabs if sum(
            b.distance(t) < w / 2 + MAX_BITE_MM for b in bites) < 2]
        if not solid:
            continue
        pieces = _polys(outline.difference(
            line.buffer(w / 2, cap_style="flat")))
        big = max(pieces, key=lambda p: p.area)
        for p in pieces:
            if p is big or p.area < RAIL_MIN_AREA_MM2 \
                    or _sides(p)[0] > RAIL_WIDE_MM \
                    or any(p.contains(q) for q in parts):
                continue
            own = [t for t in solid if p.distance(t) < w]
            if own:
                at = own[0].centroid
                out.append((p, [t.length for t in own], (at.x, at.y)))
    return out


def _least(passes, hi: float) -> float:
    """The widest disc, up to `hi`, for which `passes` holds."""
    lo = 0.0
    for _ in range(8):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if passes(m) else (lo, m)
    return hi


def _fingers(solid, w: float, near=None) -> list:
    """The parts of `solid` a disc of diameter `w` can't reach. Corners and
    small bumps are left out, and so is a neck between two parts it does."""
    opened = solid.buffer(-w / 2 + TOL_MM).buffer(w / 2 - TOL_MM, quad_segs=32)
    reached = _polys(opened)
    return [p for p in _polys(solid.difference(opened))
            if p.area > 0.25 * w * w and (near is None or p.intersects(near))
            and (near is not None
                 or sum(q.distance(p) < 0.01 for q in reached) < 2)]


def narrow_places(outline, lo: float, bites=()) -> list:
    """[(width, (x, y), "neck" | "finger")] of every part of the outline under
    `lo` wide, the narrowest first."""
    solid = Polygon(outline.exterior)
    out = []

    def add(w, place, what):
        # two break holes beside it: a tab that is meant to break
        if sum(b.distance(place) < 1.0 for b in bites) < 2:
            at = place.representative_point()
            out.append((w, (at.x, at.y), what))

    # shrunk by lo / 2 on every side, a board falls apart at each neck
    parts = sorted(_polys(solid.buffer(-lo / 2 + TOL_MM)), key=lambda p: -p.area)
    for i, p in enumerate(parts[1:], 1):
        q = min(parts[:i], key=p.distance)
        a, b = p.representative_point(), q.representative_point()
        w = _least(lambda m, a=a, b=b: any(
            s.contains(a) and s.contains(b)
            for s in _polys(solid.buffer(-m / 2))), lo)
        add(w, LineString(nearest_points(p, q)), "neck")
    for p in _fingers(solid, lo):
        w = _least(lambda m, p=p: not _fingers(solid, m, p), lo)
        # a point tapers to nothing, so no disc gets in: not a finger. Nor is
        # a bump shorter than it is wide
        if w > 0.05 and p.area > w * w:
            add(w, p, "finger")
    return sorted(out)


def other_outlines(outline, pieces) -> tuple[list, list]:
    """(apart, touching): the closed shapes of the outline file that aren't
    inside the board, by whether they touch it."""
    solid = Polygon(outline.exterior)
    more = [p for p in pieces if p.area > 0.05
            and p.difference(solid.buffer(0.01)).area > 0.05]
    return ([p for p in more if p.distance(solid) > 0.01],
            [p for p in more if p.distance(solid) <= 0.01])


def sink_depth(drill: float, size: float, depth: float, angle: float):
    """How deep a countersink goes: its cone, or the depth the pad gives when
    that is more. None when the pad gives neither."""
    cone = ((size - drill) / 2 / math.tan(math.radians(angle) / 2)
            if 0 < angle < 180 and size > drill else 0.0)
    return max(cone, depth) or None


def _check_sinks(bg, lim: dict, fab: str, vios: list) -> list:
    """Countersunk and counterbored pads, one finding per size."""
    thick = bg.stackup.total_thickness or 0.0
    notes, deep, bored = [], {}, {}
    pads = {id(p): p for p in [*bg.pads_of(), *bg.npth] if p.drill and p.sunk}
    for p in pads.values():
        d = max(p.drill)
        bores = [s for s in p.sunk if s[1] == "counterbore"]
        for side, _mode, size, _depth, _angle in bores:
            bored.setdefault((side, size), []).append(p)
        cones = [s for s in p.sunk if s[1] == "countersink"]
        depths = [sink_depth(d, *s[2:]) for s in cones]
        if not cones:
            continue
        if None in depths or not thick:
            notes.append(f"{p.ref}: the countersink gives no angle or depth, "
                         "or the board no thickness")
            continue
        left = thick - sum(depths)
        if left <= lim["min_countersink_wall_mm"] + TOL_MM:
            deep.setdefault((round(left, 3), d, cones[0][2], cones[0][4],
                             round(sum(depths), 3)), []).append(p)
    for (left, d, size, angle, depth), ps in sorted(
            deep.items(), key=lambda t: t[0][0]):
        vios.append(checklib.violation(
            CHECK, "error", ps[0].center, None, None, [p.ref for p in ps],
            f"countersink {size:g} mm wide at {angle:g} degrees on a {d:g} mm "
            f"hole is {depth:.2f} mm deep in a {thick:g} mm board: "
            + (f"only {left:.2f} mm of straight hole wall is left"
               if left > 0 else "no straight hole wall is left")
            + f", and {fab} wants more than "
            f"{lim['min_countersink_wall_mm']:g} mm. Use a smaller "
            "countersink, a thicker board or a pan-head screw", SOURCE,
            kind="dfm_countersink_depth", depth_mm=checklib.rnd(depth),
            left_mm=checklib.rnd(left), count=len(ps)))
    if not lim.get("counterbore", True):
        for (side, size), ps in sorted(bored.items()):
            vios.append(checklib.violation(
                CHECK, "error", ps[0].center, None, None, [p.ref for p in ps],
                f"counterbore {size:g} mm wide on the {side}: {fab} makes "
                "cone-shaped countersinks only. Use a countersink, or a "
                "screw whose head sits on the board", SOURCE,
                kind="dfm_counterbore", count=len(ps)))
    return notes


def _size(bounds, grow: float = 0.0) -> str:
    x0, y0, x1, y1 = bounds
    return f"{x1 - x0 + grow:.4g} x {y1 - y0 + grow:.4g} mm"


def _check_outline_itself(outline, pieces, lines, lim, fab, bites, scored,
                          vios: list) -> None:
    """The narrow places, the other outlines and the line's width."""
    lo = lim["min_board_width_mm"]
    found = narrow_places(outline, lo, bites)
    if found:
        items = [{"msg": f"a {what} {w:.2f} mm wide",
                  "pos": [checklib.rnd(c) for c in at]}
                 for w, at, what in found]
        where = ", ".join(f"{i['msg']} at ({i['pos'][0]:g}, {i['pos'][1]:g})"
                          for i in items[:SHOWN])
        v = checklib.violation(
            CHECK, "warning", items[0]["pos"], "Edge.Cuts", None, [],
            f"the board itself is under {lo:g} mm wide: {where}"
            + (f" and {len(items) - SHOWN} more" if len(items) > SHOWN else "")
            + f". It can snap off in milling or in use. {fab} wants no part of "
            f"a board narrower than {lo:g} mm after milling, and more on a "
            "large one. Make it wider, or take it away", SOURCE,
            kind="dfm_narrow_board", width_mm=checklib.rnd(found[0][0]),
            min_mm=lo)
        v["items"] = items
        vios.append(v)

    apart, touching = other_outlines(outline, pieces)
    for more, error in ((apart, True), (touching, False)):
        if not more or not error and scored:
            continue
        more = sorted(more, key=lambda p: -p.area)
        at = more[0].representative_point()
        every = shapely.union_all([outline, *more]).bounds
        n = f"{len(more)} more closed shape{'s' * (len(more) != 1)}"
        vios.append(checklib.violation(
            CHECK, "error" if error else "warning", (at.x, at.y), "Edge.Cuts",
            None, [],
            f"{n} on Edge.Cuts outside the board: " + ", ".join(
                f"{_size(p.bounds)} at ({p.centroid.x:.1f}, "
                f"{p.centroid.y:.1f})" for p in more[:SHOWN])
            + f". The board is {_size(outline.bounds)}, the whole file "
            f"{_size(every)}. "
            + ("The fab reads a second board in the order and stops it or "
               "charges for two, and no check here looks at it. Give it a "
               "file of its own, or move a drawing to another layer" if error
               else "It overlaps the outline or shares a side with it, so the "
               "fab can't tell where to cut. Draw one closed outline, or add "
               "a V-score note if the board is to be snapped apart there"),
            SOURCE, kind="dfm_second_outline", count=len(more)))

    tol = lim["rout_tolerance_mm"]
    wide = [(w, ls) for ls, w in lines if w / 2 > tol + TOL_MM]
    if wide:
        w, ls = max(wide, key=lambda t: (t[0], t[1].length))
        at = ls.interpolate(0.5, normalized=True)
        b = outline.bounds
        vios.append(checklib.violation(
            CHECK, "warning", (at.x, at.y), "Edge.Cuts", None, [],
            f"the outline is drawn with a line {w:g} mm wide, so the board's "
            f"size is unclear: {_size(b)} along the middle of the line, "
            f"{_size(b, w)} over its outer side, {_size(b, -w)} over its inner "
            f"side. {fab} cuts along the middle and is off by up to {tol:g} "
            "mm. Draw Edge.Cuts with a line of 0.1 to 0.2 mm", SOURCE,
            kind="dfm_outline_width", width_mm=checklib.rnd(w),
            max_mm=checklib.rnd(2 * tol), count=len(wide)))


def check(bg, outline, holes, lim: dict | None, pcb=None,
          fab: str = "JLC", notes: str | None = None, pieces=(),
          lines=()) -> tuple[list, dict]:
    """(violations, facts). `outline` is the outline Gerber's polygon, `holes`
    the drill files' round holes, `lim` the fab's `board_shape` limits,
    `pieces` every closed shape of the outline Gerber and `lines` its
    [(line, width)]."""
    vios: list = []
    if not lim:
        return vios, {}
    facts = {"not_judged": _check_sinks(bg, lim, fab, vios)}
    if outline is None or outline.is_empty:
        return vios, facts
    text = notes if notes is not None else notes_of(pcb) if pcb else ""
    bites = [Point(h.x, h.y).buffer(h.diameter / 2) for h in holes
             if h.diameter <= MAX_BITE_MM and not h.plated]
    bites += [v for v in map(Polygon, outline.interiors) if _bite(v)]

    _check_outline_itself(outline, pieces, lines, lim, fab, bites,
                          bool(_SCORE.search(text)), vios)

    lo, hard = lim["min_slot_to_edge_mm"], lim["abs_min_slot_to_edge_mm"]
    for d, at, what in thin_strips(outline, lo):
        error = what == "edge" and d < hard - TOL_MM
        vios.append(checklib.violation(
            CHECK, "error" if error else "warning", at, "Edge.Cuts", None, [],
            f"a strip of board only {d:.2f} mm wide is left between a slot or "
            "cutout and " + ("the edge of the board" if what == "edge" else
                             "the next cutout")
            + f", below {hard if error else lo:g} mm: it breaks off in "
            f"milling or at the first pull. {fab} asks for {hard:g} mm from a "
            f"slot to the edge and mills to +-{lim['rout_tolerance_mm']:g} mm "
            "on each side. Move the cutout in, or open it to the edge",
            SOURCE, kind="dfm_thin_strip", width_mm=checklib.rnd(d),
            min_mm=hard if error else lo))

    r = lim["min_inside_radius_mm"]
    found = square_openings(outline, r, lim["panel_gap_mm"], bites,
                            bool(_SQUARE.search(text)))
    if found:
        found.sort(key=lambda t: t[1] * t[2])
        items = [{"msg": f"{s:.2f} x {n:.2f} mm, {len(at)} sharp corners",
                  "pos": [checklib.rnd(c) for c in v.centroid.coords[0]]}
                 for v, s, n, at in found]
        where = ", ".join(f"{i['msg']} at ({i['pos'][0]:g}, {i['pos'][1]:g})"
                          for i in items[:SHOWN])
        v = checklib.violation(
            CHECK, "warning", items[0]["pos"], "Edge.Cuts", None, [],
            f"square inside corners a round cutter can't make: {where}"
            + (f" and {len(items) - SHOWN} more" if len(items) > SHOWN else "")
            + f". {fab}'s smallest cutter is {2 * r:g} mm, so each corner comes "
            f"out with a radius of {r:g} mm or more and a square-cornered part "
            "doesn't go in all the way. Draw a relief (a dog bone) in the "
            "corners, or round them if nothing square goes there", SOURCE,
            kind="dfm_square_corner", count=sum(len(f[3]) for f in found),
            min_radius_mm=r)
        v["items"] = items
        vios.append(v)

    if not _SCORE.search(text):
        parts = [Point(p.center) for p in bg.pads_of() if p.net]
        for piece, tabs, at in solid_rails(outline, parts, bites):
            x0, y0, x1, y1 = piece.bounds
            vios.append(checklib.violation(
                CHECK, "warning", at, "Edge.Cuts", None, [],
                f"the rail or strip at x {x0:.1f} to {x1:.1f}, y {y0:.1f} to "
                f"{y1:.1f} has no part on it and hangs on {len(tabs)} solid "
                f"tab{'s' * (len(tabs) != 1)} ("
                + ", ".join(f"{t:.1f}" for t in tabs[:SHOWN])
                + " mm) with no break holes and no V-score: it has to be sawn "
                "off. Put a row of unplated holes across each tab "
                f"({fab}: {lim['break_hole_mm'][0]:g} to "
                f"{lim['break_hole_mm'][1]:g} mm, {lim['break_hole_gap_mm'][0]:g}"
                f" to {lim['break_hole_gap_mm'][1]:g} mm apart, tab at least "
                f"{lim['min_break_tab_mm']:g} mm wide)", SOURCE,
                kind="dfm_solid_rail", tabs_mm=[checklib.rnd(t) for t in tabs]))
    return vios, facts

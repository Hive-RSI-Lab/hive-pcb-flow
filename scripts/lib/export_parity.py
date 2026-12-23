"""export_parity.py - the Gerber outline and drill files against the board.

A fab package can be complete, sized right and still draw another board: an
arc written as its chord, an outline from before the board grew, a mounting
hole that must stay bare listed in the plated drill file. Each file reads
well by itself, so only the .kicad_pcb they came from can show it.

Two faults, both errors, both of kind `export_parity`:

- `outline`: the outline Gerber encloses an area more than AREA_FRAC off the
  board's own Edge.Cuts, or its edge runs more than EDGE_MM from the
  board's. The second is there because a corner arc flattened to its chord
  moves the edge 1.5 mm (r = 5) and a 100 x 100 mm board's area only 0.3%,
  and because a cutout that is missing from the file can be as small.
- `npth_plated`: an unplated pad's hole is in a drill file as a plated hit.
  Only a file that says which it is counts (KiCad's X2 comments, or PTH/NPTH
  in its name): one that says nothing about such a hole is named in
  `not_judged`.

A package with no outline at all is dfm_open_outline's (check_outline). A
package plotted from another origin has the same shape elsewhere, so the
two outlines are also compared with their corners laid together.

dfm_check.py runs it as the `parity` family. Millimetres, board frame.
"""
from __future__ import annotations

import re

from shapely import set_precision
from shapely.affinity import translate
from shapely.geometry import Point
from shapely.ops import polygonize, unary_union

import checklib
import gerblib

CHECK = "dfm"
SOURCE = "check.dfm"
KIND = "export_parity"
AREA_FRAC = 0.01   # enclosed area this far off is another outline
EDGE_MM = 0.25     # past JLC's +-0.2 routing tolerance: the edge has moved
HOLE_AT_MM = 0.05  # a drill hit this near a pad's centre is that pad's
STEP_MM = 0.25     # spacing of the points an edge is compared at


def _rings(poly) -> list:
    return [poly.exterior, *poly.interiors]


def board_outline(bg):
    """The board as its outline Gerber shows it: every closed shape and line
    on Edge.Cuts, a footprint's milled slot too, put together the way
    gerblib reads the Gerber. `bg.outline` leaves out a cutout drawn as a
    circle or a rectangle, and anything a footprint cuts."""
    faces = list(getattr(bg, "edge_faces", None) or [])
    if not faces:
        return bg.outline
    polys = list(polygonize(set_precision(
        unary_union([f.boundary for f in faces]), gerblib.OUTLINE_SNAP_MM)))
    return max(polys, key=lambda p: p.area) if polys else bg.outline


def _farthest(a, b) -> tuple:
    """-> (distance, point): the point of outline `a`'s edges, its cutouts'
    included, farthest from any edge of outline `b`."""
    pts = []
    for ring in _rings(a):
        n = max(4, int(ring.length / STEP_MM))
        pts += [Point(c) for c in ring.coords]
        pts += [ring.interpolate(i / n, normalized=True) for i in range(n)]
    edge = b.boundary
    p = max(pts, key=edge.distance)
    return p.distance(edge), p


def _edge_gap(want, got) -> tuple:
    """-> (distance, point on or near the board's edge) where the two
    outlines run farthest apart, either way round."""
    return max(_farthest(want, got), _farthest(got, want),
               key=lambda t: t[0])


def outline_fault(want, got) -> dict | None:
    """How the outline `got` differs from the board's `want`, or None."""
    frac = abs(got.area - want.area) / want.area
    gap, at = _edge_gap(want, got)
    if frac <= AREA_FRAC and gap > EDGE_MM:
        w, g = want.bounds, got.bounds
        gap2, at2 = _edge_gap(want, translate(got, w[0] - g[0], w[1] - g[1]))
        if gap2 < gap:
            gap, at = gap2, at2
    if frac <= AREA_FRAC and gap <= EDGE_MM:
        return None
    return {"area_frac": frac, "gap_mm": gap, "at": (at.x, at.y)}


def _named_plating(name: str) -> bool | None:
    """What a drill file's name says: NPTH False, PTH True, else None."""
    words = re.split(r"[^A-Z]+", name.upper())
    return False if "NPTH" in words else True if "PTH" in words else None


def _by_tool(text: str) -> dict[tuple, bool]:
    """{(x, y): plated} read tool by tool, for a size the file drills both
    ways (a mixed KiCad file has a 0.6 mm plated tool and a 0.6 mm unplated
    one for a USB-C peg). KiCad's own form only: millimetres with a decimal
    point; anything else gives nothing."""
    out: dict[tuple, bool] = {}
    said: dict[str, bool] = {}
    pending = plated = None
    if "METRIC" not in text:
        return out
    for line in map(str.strip, text.splitlines()):
        if m := re.search(r"TA\.AperFunction,(NonPlated|Plated)", line):
            pending = m.group(1) == "Plated"
        elif m := re.match(r"T(\d+)C", line):
            if pending is not None:
                said[m.group(1)] = pending
            pending = None
        elif m := re.fullmatch(r"T(\d+)", line):
            plated = said.get(m.group(1))
        elif plated is not None and (m := re.match(
                r"X(-?\d+\.\d+)Y(-?\d+\.\d+)$", line)):
            out[(round(float(m.group(1)), 3),
                 round(-float(m.group(2)), 3))] = plated
    return out


def drill_hits(fab) -> list[tuple]:
    """[(point, diameter, file name, plated)] of every hole and slot in the
    drill files, `plated` None where the file never says. A slot's point is
    the middle of its line."""
    out = []
    for p in fab.drill_files:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
            tools, default = gerblib.drill_plating(text)
            at_tool = _by_tool(text)
            found = [(Point(h.x, h.y), h.diameter)
                     for h in gerblib.read_drill(p)]
            found += [(s.line.centroid, s.diameter)
                      for s in gerblib.read_slots(p)]
        except Exception:  # noqa: BLE001 - check_release reports a bad file
            continue
        if default is None:
            default = _named_plating(p.name)
        for at, dia in found:
            plated = tools.get(round(float(dia), 4))
            if plated is None:
                plated = at_tool.get((round(at.x, 3), round(at.y, 3)), default)
            out.append((at, dia, p.name, plated))
    return out


def check(bg, fab) -> tuple[list[dict], dict]:
    """-> (violations, {"parity": {...}, "not_judged": [...]})."""
    vios, notes, fact = [], [], {}
    want, got = board_outline(bg), fab.outline
    if want is not None and not want.is_empty and not got.is_empty \
            and got.geom_type == "Polygon":
        fact["board_area_mm2"] = checklib.rnd(want.area, 2)
        fact["gerber_area_mm2"] = checklib.rnd(got.area, 2)
        bad = outline_fault(want, got)
        if bad:
            vios.append(checklib.violation(
                CHECK, "error", bad["at"], "Edge.Cuts", None, [],
                f"the outline Gerber encloses {got.area:.1f} mm2 and the "
                f"board's Edge.Cuts {want.area:.1f} mm2 "
                f"({bad['area_frac'] * 100:.1f}% apart), and their edges run "
                f"up to {bad['gap_mm']:.2f} mm apart (here): an arc "
                "flattened to a line, a cutout only one of them has, or a "
                "package made before the board changed. Export the fab files "
                "again from this board",
                SOURCE, kind=KIND, what="outline",
                area_frac=checklib.rnd(bad["area_frac"]),
                gap_mm=checklib.rnd(bad["gap_mm"])))
    npth = [p for p in bg.pads_of() if p.kind == "np_thru_hole"]
    if npth:
        hits = drill_hits(fab)
        barrels = [Point(b.center) for b in bg.pads_of()
                   if b.kind == "thru_hole"]
        barrels += [Point(v.at) for v in bg.vias_of()]
        unsaid: dict = {}
        for pad in npth:
            at = Point(pad.drill_poly.centroid if pad.drill_poly is not None
                       and not pad.drill_poly.is_empty else pad.center)
            here = [h for h in hits if h[0].distance(at) <= HOLE_AT_MM]
            if any(b.distance(at) <= HOLE_AT_MM for b in barrels):
                continue    # a plated pad or via shares the hole
            for h in here:
                if h[3] is None:
                    unsaid[h[2]] = unsaid.get(h[2], 0) + 1
            hit = next((h for h in here if h[3]), None)
            if hit is None:
                continue
            name = f"{pad.ref} pad {pad.number}" if pad.number else pad.ref
            vios.append(checklib.violation(
                CHECK, "error", (at.x, at.y), None, None, [pad.ref],
                f"{name} is an unplated hole on the board and a plated "
                f"{hit[1]:.2f} mm hit in {hit[2]}: it comes back with copper "
                "in the barrel, smaller, and able to short what is bolted "
                "through it. Export the drill files again with unplated "
                "holes kept apart",
                SOURCE, kind=KIND, what="npth_plated", file=hit[2]))
        notes += [f"plating of {n} unplated hole(s): {f} doesn't say whether "
                  "they are plated" for f, n in sorted(unsaid.items())]
    fact["npth_pads"] = len(npth)
    out: dict = {"parity": fact}
    if notes:
        out["not_judged"] = notes
    return vios, out

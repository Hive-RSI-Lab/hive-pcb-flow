#!/usr/bin/env python
"""flex_zone.py - big ceramic capacitors and BGAs where a board bends
(check_mounting's mlcc_flex_zone, #1644).

A board bends most beside a line it is broken along (a V-score, a mouse-bite
tab) and beside a screw that pulls it onto a boss. A ceramic capacitor cracks
there, often without a sign until it shorts in the field, and the longer the
chip the less bend it takes; a BGA's corner balls tear the same way.

  find(bg, holes, texts) -> {"parts": [...], "near": [...]}

parts: every part judged (`mlcc`: a ceramic chip of FLEX_CHIPS; `bga`: a ball
field, lib/bgalib.py). near: the ones whose nearest pad is under FLEX_ZONE_MM
from the board's outer edge or from a mounting hole's wall, with the two gaps,
the nearest point and the chip's lie to the edge.

The outer edge stands for the panel's break lines too: a score or a tab runs
along it (lib/panel_lint.py: panel.json names both by the board's own sides).
An edge behind a cut-out isn't near: a slot between the part and the edge is
the usual relief. A capacitor whose value or part text names a soft (flexible)
termination is judged as safe.

FLEX_ZONE_MM: Vishay's flex-crack paper says design standards "usually require
a 5-mm space between a board's edge and a ceramic capacitor", lying parallel to
the edge, with routed reliefs along the parting line
(vishay.com/docs/49088/49088_technicalpaper.pdf, read 2026-12-22). The same
5 mm round a hole and for a BGA is #1644's starting point. Tried on 41 saved
boards: 36 capacitors on 12 of them, no BGA. Not a CLI - library only.
"""
from __future__ import annotations

import re

import bgalib
import mlcc

FLEX_ZONE_MM = 5.0
# 0805 and longer: metric 2012 up
FLEX_CHIPS = ("0805", "1206", "1210", "1806", "1808", "1812", "1825", "2010",
              "2220", "2225", "2512")
SOFT_RE = re.compile(r"soft[\s-]?term|flex(?:ible)?[\s-]?term|flexiterm|"
                     r"polymer[\s-]?term|resin[\s-]?(?:electrode|external)|"
                     r"open[\s-]?mode", re.I)
_CAP_REF = re.compile(r"^C\d")


def part_kind(ref: str, fp: dict, text: str = "") -> tuple[str, str] | None:
    """("mlcc", chip code) for a ceramic chip this rule judges, else None."""
    lib = fp.get("lib") or ""
    if not _CAP_REF.match(ref):
        return None
    chip = mlcc.package(lib)
    if chip not in FLEX_CHIPS:
        return None
    kind = mlcc.classify(fp.get("value") or "", lib, text)["kind"]
    return ("mlcc", chip) if kind in ("class1", "class2") else None


def _edge_gap(pads, outline, slots):
    """(gap, pad point, edge point) to the outer edge, not counting an edge
    seen only across a cut-out; None when every pad is behind one."""
    from shapely.geometry import LineString  # noqa: PLC0415
    from shapely.ops import nearest_points  # noqa: PLC0415
    best = None
    ring = outline.exterior
    for p in pads:
        gap = p.poly.distance(ring)
        if best is not None and gap >= best[0]:
            continue
        a, b = nearest_points(p.poly, ring)
        if any(LineString([a, b]).intersects(s) for s in slots):
            continue
        best = (gap, (a.x, a.y), (b.x, b.y))
    return best


def _hole_gap(pads, holes):
    """(gap, pad point, hole) to the nearest hole's wall."""
    from shapely.ops import nearest_points  # noqa: PLC0415
    best = None
    for h in holes:
        for p in pads:
            a, b = nearest_points(p.poly, _pt(h["at"]))
            gap = max(0.0, a.distance(b) - h["drill_mm"] / 2)
            if best is None or gap < best[0]:
                best = (gap, (a.x, a.y), h)
    return best


def _lie(pads, edge) -> str | None:
    """How a two-pad chip lies to the edge: along (its length parallel, the
    safer way), across, or None when it is neither."""
    if len(pads) != 2 or edge is None or edge[0] <= 0:
        return None
    (x0, y0), (x1, y1) = pads[0].center, pads[1].center
    ex, ey = edge[2][0] - edge[1][0], edge[2][1] - edge[1][1]
    n = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 * (ex * ex + ey * ey) ** 0.5
    if not n:
        return None
    c = abs((x1 - x0) * ex + (y1 - y0) * ey) / n
    return "along" if c < 0.26 else "across" if c > 0.97 else None


def find(bg, holes: list[dict], texts: dict[str, str] | None = None) -> dict:
    texts = texts or {}
    outline = bg.outline
    walls = [h["at"] for h in holes]
    slots = [f for f in getattr(bg, "outline_faces", [])[1:]
             if outline.contains(f.representative_point())
             and not any(f.centroid.distance(_pt(w)) < 0.1 for w in walls)]
    judged = {b.ref: ("bga", None) for b in bgalib.find_bgas(bg)}
    for ref, fp in bg.footprints.items():
        got = part_kind(ref, fp, texts.get(ref, ""))
        if got:
            judged[ref] = got
    parts, near = [], []
    for ref in sorted(judged):
        what, chip = judged[ref]
        pads = [p for p in bg.pads_of(ref=ref) if p.kind == "smd"]
        if not pads:
            continue
        said = " ".join([str((bg.footprints.get(ref) or {}).get("value") or ""),
                         texts.get(ref, "")])
        soft = what == "mlcc" and bool(SOFT_RE.search(said))
        edge, hole = _edge_gap(pads, outline, slots), _hole_gap(pads, holes)
        first = min((g for g in (edge, hole) if g), default=None,
                    key=lambda g: g[0])
        row = {"ref": ref, "what": what, "chip": chip, "soft": soft,
               "edge_mm": edge and round(edge[0], 3),
               "hole_mm": hole and round(hole[0], 3),
               "hole": hole and hole[2], "layer": pads[0].layers[0],
               "at": first[1] if first else pads[0].center,
               "lie": _lie(pads, edge) if what == "mlcc" else None}
        parts.append(row)
        gaps = [g for g in (row["edge_mm"], row["hole_mm"]) if g is not None]
        if not soft and gaps and min(gaps) < FLEX_ZONE_MM - 1e-6:
            near.append(row)
    return {"parts": parts, "near": near}


def _pt(at):
    from shapely.geometry import Point  # noqa: PLC0415
    return Point(at)

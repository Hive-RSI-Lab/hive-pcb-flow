"""vcut_lines.py - V-cuts asked for along a board with rounded corners.

A V-cut is one straight horizontal or vertical line over the whole panel
(jlcpcb.com/help/article/pcb-panelization). Where the cuts along two sides
meet, they leave a square corner. An outline that is rounded there is not what
comes out of the panel: the corner sticks out past the arc, by r x 0.414 for a
radius r, and a case made to the outline doesn't take the board.

One warning of kind `vcut_round_corner` per board. A side is taken as cut when

- a note asks for V-cuts on all four sides ("V-CUT ALL SIDES", "ON ALL FOUR
  EDGES"), or
- a straight line lies on it, runs its whole length with both corners, and is
  on a drawing layer that also carries a V-cut text, as KiKit and most panel
  drawings have it.

A corner counts when both its sides are cut and the outline stays CORNER_MM or
more away from it. Quiet: cuts on two opposite sides only (the corners are
milled with the other two), a note that has the corners milled, routed or
drilled, and a note that refuses the V-cut ("NO V-CUT"). Not seen: V-cuts
inside a panel drawn as one board, cuts named by side in words alone ("V-CUT
LEFT AND RIGHT"), and a board file where no word says V-cut.

board_notes.check runs it, so dfm_check has it in its `board_notes` family.
panel_lint.py reads the sides a panel.json scores. Millimetres, board frame.
"""
from __future__ import annotations

import re
from pathlib import Path

from shapely.geometry import Point

import checklib

KIND = "vcut_round_corner"
CORNER_MM = 0.3      # a 0.7 mm radius; less than that fits any case
ON_SIDE_MM = 0.2     # a line this near a side is drawn for it

VCUT = re.compile(r"\bv[\s_-]?(?:cut|scor|groov)", re.I)
_REFUSED = re.compile(r"\b(?:no|not|without|never|don'?t)\b[^.;,\n]{0,12}"
                      r"\bv[\s_-]?(?:cut|scor|groov)", re.I)
_ALL = re.compile(r"\b(?:all|four|4|every)\s+(?:(?:four|4|the|board|outer)\s+)*"
                  r"(?:sides?|edges?)\b|\ball[\s-](?:a)?round\b", re.I)
_MILLED = re.compile(r"\bcorners?\b[^.;\n]{0,40}\b(?:mill|rout|drill|nibbl|punch)"
                     r"|\b(?:mill|rout|drill|nibbl|punch)\w*\b[^.;\n]{0,40}"
                     r"\bcorners?\b", re.I)
_LINE = re.compile(r"\(gr_line\s+\(start\s+(-?[\d.]+)\s+(-?[\d.]+)\)\s*"
                   r"\(end\s+(-?[\d.]+)\s+(-?[\d.]+)\)")
_LAYER = re.compile(r'\(layer\s+"?([^\s")]+)')
_BOARD = re.compile(r"Edge\.Cuts$|\.Cu$|\.Mask$|\.Paste$")


def lines_of(pcb) -> list[tuple[str, tuple, tuple]]:
    """[(layer, (x, y), (x, y))] of every straight line drawn on the board."""
    raw = Path(pcb).read_text(encoding="utf-8", errors="replace")
    out = []
    for m in _LINE.finditer(raw):
        if layer := _LAYER.search(raw, m.end(), m.end() + 400):
            a, b, c, d = map(float, m.groups())
            out.append((layer[1], (a, b), (c, d)))
    return out


def sides_cut(texts: list, lines: list, bounds: tuple) -> tuple[set, tuple | None]:
    """-> ({"left", "top", ...}, the (text, place, layer) that asks for it)."""
    asks = [t for t in texts if VCUT.search(t[0]) and not _REFUSED.search(t[0])]
    if not asks or any(_REFUSED.search(t[0]) for t in texts):
        return set(), None
    for t in asks:
        if _ALL.search(t[0]):
            return {"left", "right", "top", "bottom"}, t
    layers = {t[2] for t in asks if not _BOARD.search(t[2])}
    x0, y0, x1, y1 = bounds
    cut = set()
    for layer, a, b in lines:
        if layer not in layers:
            continue
        for i, names, lo, hi, ends in (
                (0, ("left", "right"), x0, x1, (y0, y1)),
                (1, ("top", "bottom"), y0, y1, (x0, x1))):
            if abs(a[i] - b[i]) > ON_SIDE_MM:
                continue
            s, e = sorted((a[1 - i], b[1 - i]))
            if s > ends[0] + ON_SIDE_MM or e < ends[1] - ON_SIDE_MM:
                continue
            cut |= {n for n, v in zip(names, (lo, hi))
                    if abs(a[i] - v) <= ON_SIDE_MM}
    return cut, next(t for t in asks if t[2] in layers) if cut else None


def round_corners(outline, cut: set) -> list[tuple[tuple, float]]:
    """[(corner, mm from it to the outline)] where two cut sides meet and the
    board doesn't reach the corner."""
    x0, y0, x1, y1 = outline.bounds
    out = []
    for h, x in (("left", x0), ("right", x1)):
        for v, y in (("top", y0), ("bottom", y1)):
            if h in cut and v in cut:
                gap = outline.distance(Point(x, y))
                if gap >= CORNER_MM:
                    out.append(((x, y), gap))
    return out


def check(outline, texts: list, pcb, name: str, source: str) -> list[dict]:
    """texts: board_notes.texts_of's rows. -> at most one violation."""
    if outline is None or outline.is_empty or \
            not any(VCUT.search(t[0]) for t in texts) or \
            any(_MILLED.search(t[0]) for t in texts):
        return []
    cut, ask = sides_cut(texts, lines_of(pcb), outline.bounds)
    hit = round_corners(outline, cut)
    if not hit:
        return []
    gap = max(g for _, g in hit)
    what = "all four sides" if len(cut) == 4 else \
        f"the {' and '.join(s for s in ('left', 'right', 'top', 'bottom') if s in cut)} sides"
    words = " ".join(ask[0].split())
    n = len(hit)
    return [checklib.violation(
        name, "warning", hit[0][0], ask[2], None, [],
        f'"{words[:90]}{"..." if len(words) > 90 else ""}" on {ask[2]} asks for '
        f"V-cuts along {what}, and {n} of the board's corners "
        f"{'is' if n == 1 else 'are'} rounded or cut off. A V-cut is one straight "
        f"line and can't follow an arc: {'that corner stays' if n == 1 else 'those corners stay'} "
        f"square and stick{'s' if n == 1 else ''} out {gap:.2f} mm past the outline, "
        "so the board won't fit a case made to it. Have the panel milled there "
        "(tabs with mouse bites, or corners milled before the V-cut, with a gap "
        "between the boards), or draw the corners square",
        source, kind=KIND, sides=sorted(cut),
        corners=[[round(c, 3) for c in p] for p, _ in hit],
        past_mm=checklib.rnd(gap, 3))]

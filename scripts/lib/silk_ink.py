"""silk_ink.py - the ink of a silk text, letter by letter, and the letters a
drilled hole takes out of it.

KiCad draws board text with the Newstroke stroke font; gerbonara ships the
same font file, so a text's strokes can be laid out here without KiCad. The
layout numbers below were fitted to KiCad 10.0.6's own
PCB_TEXT.GetEffectiveTextShape (every justification, mirrored, turned, one and
three lines) and are held by tests/test_silk_ink.py.

A hole takes the ink in it and HOLE_CLEAR_MM around it. Eurocircuits clips the
legend 0.100 mm from holes and cutouts
(https://www.eurocircuits.com/technical-guidelines/pcb-design-guidelines/legend-print/);
JLCPCB clips it at an open via like at a pad, usually keeps it over a tented
one, and advises against large via holes there
(https://jlcpcb.com/blog/character-design-specifications). Both read
2026-12-31.

Not judged: a text in a TrueType font, one with a sub- or superscript or a
text variable; a via that is filled or capped (its top is flat); a plated pad's hole
(silk_over_pad); the wider mask opening of an untented via (KiCad's own
silk_over_copper).
"""
from __future__ import annotations

import re
from functools import lru_cache

from shapely import affinity
from shapely.geometry import MultiLineString, Point
from shapely.ops import unary_union

HOLE_CLEAR_MM = 0.1
# A letter that loses this share of its ink is called gone. The fabs give no
# number: a 0.3 mm hole in the middle of a 1 mm minus takes two thirds of it,
# and through the stem of a 1 mm "1" a quarter, which still reads.
LOST_FRAC = 0.5
LINE_PITCH = 1.61       # of the text height
HALF_BOX = 0.585        # of the text height: anchor to the middle of a line
BASELINE = 0.5102       # of the text height, below the middle of a line
SIDE_GAP = 0.658        # of the stroke width, left and right of a line
TILT = 1 / 8            # italic: a letter leans by this much of its height
LEAN = 0.0119           # ... about a line this far under the font's zero

_MARKUP = re.compile(r"[_^]\{|\$\{")


@lru_cache(maxsize=1)
def _font() -> dict:
    from gerbonara.newstroke import Newstroke
    return Newstroke.load().glyphs


def letters(s) -> list[tuple[str, object]] | None:
    """[(letter, its ink as a shape)] of a check_silk.Silk text in board
    coordinates, spaces left out. None when this can't draw it."""
    if s.kind != "text" or s.face or _MARKUP.search(s.text):
        return None
    font, (sx, sy), th = _font(), s.size, s.thickness
    lines = re.sub(r"~\{([^{}]*)\}", r"\1", s.text).split("\n")
    hj, vj = (-s.just[0] if s.mirror else s.just[0]), s.just[1]
    mid = -vj * HALF_BOX * sy - (1 + vj) * (len(lines) - 1) * LINE_PITCH * sy / 2
    out = []
    for i, line in enumerate(lines):
        glyphs = [(c, *font.get(c, font["?"])) for c in line]
        x = (-hj - 1) / 2 * (sum(w for _, w, _ in glyphs) * sx
                             + 2 * SIDE_GAP * th) + SIDE_GAP * th
        y = mid + i * LINE_PITCH * sy + BASELINE * sy - 0.052 * th
        for c, w, strokes in glyphs:
            pts = [[(x + px * sx - ((py * TILT + LEAN) * sy if s.italic else 0),
                     y + py * sy)
                    for px, py in st] for st in strokes if st]
            x += w * sx
            if not pts:
                continue
            # a dot is one point, or a stroke of no length
            g = unary_union([Point(p[0]).buffer(th / 2) if len(set(p)) == 1
                             else MultiLineString([p]).buffer(th / 2) for p in pts])
            if s.mirror:
                g = affinity.scale(g, -1, 1, origin=(0, 0))
            g = affinity.rotate(g, -s.drawn, origin=(0, 0))
            out.append((c, affinity.translate(g, *s.pos)))
    return out


def letters_lost(s, holes: list[dict]) -> list[dict]:
    """[{letter, index, lost, holes}] for each letter of the text that loses
    LOST_FRAC of its ink or more to `holes` (dicts with their outline as
    `shape`)."""
    reach = s.geom.buffer(s.height)     # the box is a fit, not a bound
    near = [(h, h["shape"].buffer(HOLE_CLEAR_MM)) for h in holes
            if reach.intersects(h["shape"])]
    if not near or not (ink := letters(s)):
        return []
    out = []
    for i, (c, g) in enumerate(ink):
        hit = [(h, d) for h, d in near if d.intersects(g)]
        if not hit:
            continue
        lost = g.intersection(unary_union([d for _, d in hit])).area / g.area
        if lost >= LOST_FRAC:
            out.append({"letter": c, "index": i, "lost": lost,
                        "holes": [h for h, _ in hit]})
    return out

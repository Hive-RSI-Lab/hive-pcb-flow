"""cut_link.py - a closed solder link that can't be cut where it says.

A solder link that leaves the fab closed (KiCad's `SolderJumper ... Bridged`) is
there to be cut. One stroke of a knife between its pads has to part them.

- `link_bar_past_pads` (warning): the copper bar between two pads of the link
  reaches past their ends, measured along the gap where a cut would go. A cut
  from pad end to pad end leaves the rest of the bar, and under the green mask
  nobody sees it. Left alone where a printed cut line runs over all of the bar.
- `cut_line_off_bar` (warning): the link prints a cut line (two or more dashes in
  one line, along the gap) and none of it stands over the gap. Whoever cuts
  there leaves the bar whole.

Judged: the links of two or more pads that a net tie joins, by their name
(SolderJumper, Jumper, JP, SJ and so on), never a NetTie, which is there to stay.

Not read: a cut line drawn in one stroke, a line drawn on the board and not in
the link's own footprint, and mask over the bar.

check_net_tie.py runs it. Millimetres, board frame.
"""
from __future__ import annotations

import math

import builder_words
import checklib
from shapely import affinity
from shapely.geometry import LineString
from shapely.ops import unary_union

SCRIPT = "check_net_tie"
PAST_MM = 0.1      # a bar this little past the pads is cut with them
SAMPLES = 9        # places across the gap where the bar is measured
ALONG_DEG = 15.0   # a dash this near the gap's direction runs along it
DASH_MM = (0.1, 1.5)
LINE_MM = 0.05     # dashes this near one line are one line
NEAR_MM = 1.0      # a cut line ends this near the bar or runs over it


def is_link(tie: dict) -> bool:
    name = tie["lib"].split(":")[-1]
    return not name.upper().startswith("NETTIE") and bool(
        builder_words._LINK.search(name) or builder_words._LINK_REF.match(tie["ref"]))


def _turned(shape, angle: float, at):
    """`shape` in the gap's own frame: x across the gap, y along it."""
    return affinity.translate(affinity.rotate(shape, -angle, origin=at), -at[0], -at[1])


def _back(x: float, y: float, angle: float, at) -> tuple[float, float]:
    a = math.radians(angle)
    return (at[0] + x * math.cos(a) - y * math.sin(a), at[1] + x * math.sin(a) + y * math.cos(a))


def _dash(shape):
    """(x, y from, y to) of a printed stroke that runs along the gap, or None."""
    rect = shape.minimum_rotated_rectangle
    if rect.geom_type != "Polygon":
        return None
    c = list(rect.exterior.coords)
    sides = sorted(((math.dist(p, q), p, q) for p, q in zip(c[:2], c[1:3], strict=True)),
                   key=lambda s: s[0])
    (short, *_), (long_, p, q) = sides
    if not DASH_MM[0] <= long_ <= DASH_MM[1] or short > 0.7 * long_:
        return None
    if abs(math.degrees(math.atan2(abs(q[0] - p[0]), abs(q[1] - p[1])))) > ALONG_DEG:
        return None
    x0, y0, x1, y1 = shape.bounds
    return (x0 + x1) / 2, y0, y1


def cut_lines(shapes) -> list[tuple[float, float, float]]:
    """(x, y from, y to) of each row of two or more dashes along the gap. The
    shapes are printed strokes in the gap's frame."""
    rows: list[list] = []
    for d in sorted(d for d in map(_dash, shapes) if d):
        row = next((r for r in rows if abs(r[0][0] - d[0]) <= LINE_MM), None)
        rows.append([d]) if row is None else row.append(d)
    out = []
    for row in rows:
        row.sort(key=lambda d: d[1])
        if any(b[1] > a[2] + 0.02 for a, b in zip(row, row[1:], strict=False)):
            out.append((row[0][0], row[0][1], max(d[2] for d in row)))
    return out


def gaps(tie: dict) -> list[dict]:
    """The gaps between neighbouring pads of two nets that the link's own copper
    bridges: {"pads", "layer", "angle", "at", "room", "ends", "bar"}."""
    out = []
    for group in tie["groups"]:
        pads = [p for p in tie["pads"] if p.number in group and p.net and p.layers]
        for i, a in enumerate(pads):
            for b in pads[i + 1:]:
                if a.net == b.net or a.number == b.number or not set(a.layers) & set(b.layers):
                    continue
                layer = next(ln for ln in a.layers if b.on(ln))
                ca, cb = a.poly.centroid, b.poly.centroid
                at = ((ca.x + cb.x) / 2, (ca.y + cb.y) / 2)
                angle = math.degrees(math.atan2(cb.y - ca.y, cb.x - ca.x))
                line = LineString([ca, cb])
                if any(p is not a and p is not b and p.on(layer) and p.poly.intersects(line)
                       for p in pads):
                    continue    # another pad stands between: not neighbours
                pa, pb = _turned(a.poly, angle, at), _turned(b.poly, angle, at)
                room = (pa.bounds[2], pb.bounds[0])
                if room[1] - room[0] <= 0.02:
                    continue
                drawn = [_turned(g["shape"], angle, at) for g in tie["graphics"] if g["layer"] == layer]
                if not drawn:
                    continue
                copper, best = unary_union(drawn), None
                ends = (min(pa.bounds[1], pb.bounds[1]), max(pa.bounds[3], pb.bounds[3]))
                for k in range(1, SAMPLES + 1):
                    x = room[0] + (room[1] - room[0]) * k / (SAMPLES + 1)
                    cut = copper.intersection(LineString([(x, -1e3), (x, 1e3)]))
                    if cut.is_empty:
                        best = None
                        break
                    lo, hi = cut.bounds[1], cut.bounds[3]
                    if best is None or hi - lo < best[1] - best[0]:
                        best = (lo, hi)
                if best:
                    out.append({"pads": (a, b), "layer": layer, "angle": angle, "at": at,
                                "room": room, "ends": ends, "bar": best})
    return out


def check(bg) -> tuple[list[dict], int]:
    """(findings, gaps judged) of the board's closed solder links."""
    vios, judged = [], 0
    for tie in bg.net_ties:
        if not is_link(tie):
            continue
        for g in gaps(tie):
            judged += 1
            silk = ("B" if g["layer"].startswith("B") else "F") + ".SilkS"
            lines = cut_lines(_turned(s["shape"], g["angle"], g["at"])
                              for s in tie["graphics"] if s["layer"] == silk)
            (lo, hi), (e0, e1), (x0, x1) = g["bar"], g["ends"], g["room"]
            over = [ln for ln in lines if x0 <= ln[0] <= x1
                    and ln[1] <= hi + NEAR_MM and ln[2] >= lo - NEAR_MM]
            a, b = g["pads"]
            what = f"{tie['ref']} ({tie['lib']})"
            nets = sorted({a.net, b.net})
            past = max(e0 - lo, hi - e1)
            if past > PAST_MM and not any(ln[1] <= lo + PAST_MM and ln[2] >= hi - PAST_MM
                                          for ln in over):
                y = lo if e0 - lo >= hi - e1 else hi
                x = (x0 + x1) / 2
                vios.append(checklib.violation(
                    SCRIPT, "warning", _back(x, y, g["angle"], g["at"]), g["layer"], None, [tie["ref"]],
                    f"{what}: the copper bar to cut is {hi - lo:.1f} mm long along the gap, and its pads "
                    f"only {e1 - e0:.1f} mm, so it runs {past:.1f} mm past their end. A cut between the pads "
                    f"leaves the rest of the bar, and {nets[0]} and {nets[1]} stay joined. Keep the bar "
                    f"between the pads, narrow enough for one stroke of a knife", SCRIPT,
                    kind="link_bar_past_pads", footprint=tie["lib"], pads=[a.number, b.number], nets=nets,
                    bar_mm=checklib.rnd(hi - lo), pads_mm=checklib.rnd(e1 - e0), past_mm=checklib.rnd(past)))
            if lines and not over:
                ln = min(lines, key=lambda n: abs(n[0]))
                off = max(x0 - ln[0], ln[0] - x1, 0.0)
                by = (f"{off:.1f} mm beside the gap" if off else "past the end of the bar")
                vios.append(checklib.violation(
                    SCRIPT, "warning", _back(ln[0], (ln[1] + ln[2]) / 2, g["angle"], g["at"]), silk, None,
                    [tie["ref"]],
                    f"{what}: the printed cut line stands {by} between pads {a.number} and {b.number}, not over "
                    f"the copper bar. Whoever cuts there leaves the bar whole, and {nets[0]} and {nets[1]} "
                    f"stay joined. Move the line over the bar", SCRIPT,
                    kind="cut_line_off_bar", footprint=tie["lib"], pads=[a.number, b.number], nets=nets,
                    off_mm=checklib.rnd(off)))
    return vios, judged

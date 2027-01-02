"""panel_lint.py - how a panel.json holds its boards together (#1637).

JLC's assembly line grips a panel by its edge rails, and the boards leave it
by hand at the joints. A rail that is too narrow is refused or slips; a
panel with nothing holding the boards falls apart on the line; a V-score
across an edge that isn't straight cuts into the board. Nothing read the
panel file for that: #375 is about generating one.

All warnings of kind `dfm_panel`, with `what` saying which:

- `rail`: no rail at all, or one between 0 and RAIL_MIN_MM wide.
- `joint`: no V-score and no tabs named, so nothing says what joins the
  boards.
- `tab`: a tab with `mouse_bites` false and under PLAIN_TAB_MM, or with
  them and under BITE_TAB_MM. A tab whose file doesn't say is held only to
  the smaller, PLAIN_TAB_MM.
- `vscore`: a V-scored side of the board that isn't one straight run. A
  score is a straight line over the whole panel. Rounded or cut corners
  pass here, because the panel's own file may mill them; vcut_lines.py reads
  the notes on the board for that.

What it reads (boards/*/kicad/gen/panel.py writes all but `vscore`):

    rail_mm    5.0 | {"sides": 5.0, "top_bottom": 10.25}
    tabs       {"min": [{"x0": 39, "x1": 44, "mouse_bites": true}], ...}
    tabs_x_mm  [[7.7, 12.7], ...]   (tabs_y_mm the same)
    vscore     true (all four sides) | ["left", "right", "top", "bottom"]

A panel.json with neither `rail_mm` nor `width_mm` is another tool's file
and is left alone. Sources, read 2026-12-22: jlcpcb.com/capabilities/
pcb-capabilities (breakaway tab 4 mm at least, 5 mm with mouse bites) and
jlcpcb.com/help/article/pcb-panelization (a V-cut is a vertical or
horizontal straight line). Rails: castellated_assembly in
reference/jlc_capabilities.yaml.

dfm_check.py runs it as the `panel` family. Millimetres, board frame.
"""
from __future__ import annotations

import json
from pathlib import Path

from shapely.geometry import LineString, box

import checklib

CHECK = "dfm"
SOURCE = "check.dfm"
KIND = "dfm_panel"
RAIL_MIN_MM = 5.0
PLAIN_TAB_MM = 4.0
BITE_TAB_MM = 5.0
STRAIGHT_FRAC = 0.8   # one run this much of a side's length is straight
ON_SIDE_MM = 0.05     # an edge this near the side's line lies on it
TOL_MM = 0.001
SIDES = ("left", "right", "top", "bottom")


def find(*dirs) -> list[Path]:
    """The panel.json files in these folders and their panel/ folders."""
    out: list[Path] = []
    for d in dirs:
        if d is None:
            continue
        for p in (Path(d) / "panel" / "panel.json", Path(d) / "panel.json"):
            if p.is_file() and p.resolve() not in [q.resolve() for q in out]:
                out.append(p)
    return out


def _rails(d: dict) -> list[tuple[str, float]]:
    rail = d.get("rail_mm")
    if isinstance(rail, dict):
        return [(f"{k.replace('_', ' and ')} rail", float(v or 0))
                for k, v in rail.items()]
    return [("rail", float(rail or 0))]


def _tabs(d: dict) -> list[tuple[float, bool | None]]:
    """[(width, mouse bites or None where the file doesn't say)]"""
    tabs = d.get("tabs") or []
    rows = [t for v in tabs.values() for t in v] if isinstance(tabs, dict) \
        else list(tabs)
    out = []
    for t in rows:
        lo, hi = ("x0", "x1") if "x0" in t else ("y0", "y1")
        out.append((abs(float(t[hi]) - float(t[lo])), t.get("mouse_bites")))
    for key in ("tabs_x_mm", "tabs_y_mm"):
        out += [(abs(float(b) - float(a)), None) for a, b in d.get(key) or []]
    return out


def straight(outline, side: str) -> bool:
    """Is this side of the board one straight run along its bounding box?"""
    x0, y0, x1, y1 = outline.bounds
    line = {"left": LineString([(x0, y0), (x0, y1)]),
            "right": LineString([(x1, y0), (x1, y1)]),
            "top": LineString([(x0, y0), (x1, y0)]),
            "bottom": LineString([(x0, y1), (x1, y1)])}[side]
    a, b, c, e = line.bounds
    strip = box(a - ON_SIDE_MM, b - ON_SIDE_MM, c + ON_SIDE_MM, e + ON_SIDE_MM)
    touch = outline.exterior.intersection(strip)
    runs = []
    for g in getattr(touch, "geoms", [touch]):
        if not g.is_empty:
            gx0, gy0, gx1, gy1 = g.bounds
            runs.append((gx0, gx1) if side in ("top", "bottom")
                        else (gy0, gy1))
    runs.sort()
    best = 0.0
    lo = hi = None
    for s, f in runs:   # the ring's start point splits a run in two
        if hi is None or s > hi + TOL_MM:
            lo, hi = s, f
        else:
            hi = max(hi, f)
        best = max(best, hi - lo)
    return best >= STRAIGHT_FRAC * line.length


def faults(d: dict, outline=None) -> list[tuple[str, str]]:
    """[(what, sentence)] for one panel.json's contents."""
    out = []
    rails = _rails(d)
    if not any(w > 0 for _, w in rails):
        out.append(("rail", "it has no edge rails: the assembly line has "
                    f"nothing to grip. Add rails of {RAIL_MIN_MM:g} mm"))
    for name, w in rails:
        if 0 < w < RAIL_MIN_MM - TOL_MM:
            out.append(("rail", f"its {name} is {w:g} mm wide, under the "
                        f"{RAIL_MIN_MM:g} mm assembly needs"))
    score = d.get("vscore")
    tabs = _tabs(d)
    if not score and not tabs:
        out.append(("joint", "it names no V-score and no tabs, so nothing "
                    "says what joins the boards to the rails"))
    for bites, need, how in ((False, PLAIN_TAB_MM, "without mouse bites"),
                             (True, BITE_TAB_MM, "with mouse bites"),
                             (None, PLAIN_TAB_MM, "in it")):
        thin = [w for w, b in tabs if b is bites and w < need - TOL_MM]
        if thin:
            out.append(("tab", f"{len(thin)} tab(s) {how} are down to "
                        f"{min(thin):g} mm wide, under JLC's {need:g} mm: "
                        "they can snap on the line"))
    if score and outline is not None and not outline.is_empty:
        sides = SIDES if score is True else \
            [score] if isinstance(score, str) else score
        bent = [s for s in sides if s in SIDES and not straight(outline, s)]
        if bent:
            out.append(("vscore", f"it V-scores the {' and '.join(bent)} "
                        "side, which isn't straight: a score is one straight "
                        "line across the panel and would cut into the board. "
                        "Use tabs with mouse bites there"))
    return out


def check(bg, panels: list[Path]) -> tuple[list[dict], dict]:
    """-> (violations, {"panel": {"files": n}, "not_judged": [...]})."""
    vios, notes, read = [], [], []
    outline = bg.outline if bg is not None else None
    at = tuple(outline.bounds[:2]) if outline is not None \
        and not outline.is_empty else (0.0, 0.0)
    for p in panels:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(d, dict) or not {"rail_mm", "width_mm"} & set(d):
                continue
            found = faults(d, outline)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
            notes.append(f"panel: {p.name} can't be read ({e})")
            continue
        read.append(p.name)
        for what, msg in found:
            vios.append(checklib.violation(
                CHECK, "warning", at, None, None, [],
                f"{p.parent.name}/{p.name}: {msg}", SOURCE, kind=KIND,
                what=what))
    out: dict = {"panel": {"files": len(read)}}
    if notes:
        out["not_judged"] = notes
    return vios, out

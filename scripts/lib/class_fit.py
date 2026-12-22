"""class_fit.py - net-class clearances and widths a part's pads can meet.

A class that gives every power net 0.5 mm of clearance, or a 0.6 mm track,
asks something no track or pad can do at a 0.5 mm pitch: the next pad
is 0.2 mm away before anything is routed. The router then stops, or its
result fails DRC at every such pad, and the cause is the class table.

Per pad with a net, against the other nets' pads of its own part
(`dfm_class_unmeetable`, error):

- `clearance`: the clearance held between the two pads is more than the gap
  the footprint leaves. It is read as KiCad 10 reads it: the last
  .kicad_dru clearance rule that holds for the pair, else the larger of the
  two nets' class clearances (.kicad_pro). A pad with a clearance of its
  own is held to that and skipped, as is a net tie.
- `width`: a track of the width the net is held to leaves the pad in none of
  the four directions without coming closer to the next pad than the
  clearance. The width is the last .kicad_dru track_width rule that holds
  there (a neck rule at the part's courtyard is one), else the net's class
  width. The class width is where a track starts, and KiCad lets one be
  drawn narrower, so it counts only at a pad nothing reaches yet.

A rule condition this reader can't settle only ever lowers what is asked.
Nets the .kicad_pro can't be read for are named in `not_judged`.

dfm_check.py runs it as the `class_fit` family. Millimetres, board frame.
"""
from __future__ import annotations

import functools
import json
import math
import re
import sys
from pathlib import Path

from shapely.geometry import LineString, Polygon

import checklib
import geom

CHECK = "dfm"
SOURCE = "check.dfm"
KIND = "dfm_class_unmeetable"
TOL_MM = 0.002      # file rounding: a gap this near the clearance meets it
NEAR_MM = 3.0       # pads farther apart than this are no neighbours
EXIT_MM = 0.3       # how far past the pad's edge a track must get
SHOWN = 4           # pads named in one finding
_CLASS_TERM = re.compile(
    r"(!?)\s*([AB])\.(hasNetclass\(\s*'([^']*)'\s*\)|"
    r"NetClass\s*(==|!=)\s*'([^']*)')", re.I)


def _rc():
    scripts_dir = Path(__file__).resolve().parents[1]
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import route_critical  # noqa: PLC0415 - heavy, only where a board needs it
    return route_critical


class _Rules:
    """What the .kicad_pro and .kicad_dru ask of a pad and of a track."""

    def __init__(self, pcb: Path, nets):
        rc = self.rc = _rc()
        import routelib  # noqa: PLC0415
        self.unread = None
        self.pro: dict = {}
        try:
            self.pro = json.loads(pcb.with_suffix(".kicad_pro").read_text(
                encoding="utf-8"))
        except OSError:
            pass
        except ValueError:
            self.unread = "the .kicad_pro is not JSON"
        if self.pro and rc._net_settings_unread(self.pro):
            self.unread = "the .kicad_pro's net classes can't be read"
        if self.unread:
            self.pro = {}
        ns = self.pro.get("net_settings") or {}
        self.table = {c["name"]: c for c in ns.get("classes") or []}
        self.classes = {n: (*c, "Default") for n, c in
                        routelib.pro_net_classes(self.pro, nets).items()}
        try:
            text = pcb.with_suffix(".kicad_dru").read_text(encoding="utf-8")
        except OSError:
            text = ""
        self.rows = [(r, rc.parse_dru_condition(r["condition"]))
                     for r in reversed(rc.parse_dru_rules(text))
                     if r["constraint"] in ("clearance", "track_width")]

    def of_class(self, net: str, key: str) -> tuple[float, str] | None:
        """The first of the net's classes that sets `key`, as (mm, name)."""
        for name in self.classes.get(net, ("Default",)):
            v = (self.table.get(name) or {}).get(key)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return float(v), name
        return None

    def _eval(self, tree, a, b):
        rc = self.rc
        if tree[0] in ("and", "or"):
            join = rc._and3 if tree[0] == "and" else rc._or3
            return join(self._eval(t, a, b) for t in tree[1])
        if tree[0] == "other":
            m = _CLASS_TERM.fullmatch(tree[1].strip())
            if m is None:
                return None
            item = a if m.group(2).upper() == "A" else b
            have = [c for c in self.classes.get(item.net or "", ("Default",))]
            if len(have) > 1:
                have = have[:-1]
            name = m.group(4) if m.group(5) is None else m.group(6)
            hit = any(self.rc._dru_str_eq(c, name) for c in have)
            if m.group(5) and len(have) > 1:
                return None     # a composite class has a name of its own
            return hit != (bool(m.group(1)) or m.group(5) == "!=")
        return rc.dru_condition_eval(tree, a, b, self._scope)

    def _scope(self, fn, selector, item):
        """Footprint tests, for a pad or the track leaving it (self.at)."""
        hit = self.rc.dru_selector_matches(selector, self.at.ref)
        if fn == "member":
            return hit if isinstance(item, geom.Pad) else False
        # the pad stands in its own part's courtyard; another part's
        # courtyard may reach over it too
        return True if hit else None

    def held(self, constraint: str, a, b, pad) -> tuple[float, str] | None:
        """(mm, rule name) of the rule KiCad holds a, b to, the least it can
        be; None when no rule reaches them."""
        self.at = pad
        least = None
        layers = [ly for ly in ("F.Cu", "B.Cu") if ly in pad.layers]
        for r, tree in self.rows:
            if r["constraint"] != constraint:
                continue
            if r["layer"] not in (None, "outer", *layers):
                continue
            hit = self.rc._or3((self._eval(tree, a, b),
                                self._eval(tree, b, a)))
            if hit is False:
                continue
            if least is None or r["min_mm"] < least[0]:
                least = (r["min_mm"], f"rule {r['name']}")
            if hit:
                return least
        # rules that may not hold leave the class: the lower of the two
        cls = self._class_floor(constraint, a, b)
        return cls if least is None else min(least, cls or least)

    def _class_floor(self, constraint, a, b):
        key = "clearance" if constraint == "clearance" else "track_width"
        got = [self.of_class(x.net or "", key) for x in
               ((a, b) if constraint == "clearance" else (a,))]
        got = [g for g in got if g]
        if not got:
            return None
        mm, name = max(got)
        return mm, f"class {name}"


def _exits(pad, width: float):
    """A track of `width` leaving the pad's centre along each pad axis."""
    ring = pad.poly.minimum_rotated_rectangle
    pts = list(ring.exterior.coords) if ring.geom_type == "Polygon" else []
    if len(pts) < 4:
        return
    cx, cy = pad.poly.centroid.x, pad.poly.centroid.y
    for i in (0, 1):
        dx, dy = pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]
        n = math.hypot(dx, dy)
        if n < 1e-6:
            continue
        reach = n / 2 + EXIT_MM
        for s in (1, -1):
            yield LineString([(cx, cy), (cx + s * dx / n * reach,
                                         cy + s * dy / n * reach)]).buffer(
                width / 2, cap_style="flat")


def _drawn(pcb: Path) -> list[tuple]:
    """[(layer, Polygon)] of the copper drawn on the board as graphics: a
    power shape under a driver is often a filled polygon, not a zone."""
    import sexpdata  # noqa: PLC0415 - only for a pad nothing else reaches
    out = []
    for g in geom._kids(sexpdata.loads(pcb.read_text(encoding="utf-8")),
                        "gr_poly"):
        pts = geom._pts(geom._kid(g, "pts") or g)
        layer = geom._layer_name(g)
        if len(pts) >= 3 and str(layer).endswith(".Cu"):
            out.append((layer, Polygon(pts).buffer(0)))
    return out


def _reached(bg, pad, drawn) -> list[float] | None:
    """Widths of the tracks that end on the pad; None when a via, a pour of
    its net or a drawn copper shape joins it instead."""
    got = [t.width for t in bg.tracks_of(net=pad.net)
           if t.layer in pad.layers and t.poly.intersects(pad.poly)]
    if got:
        return got
    if any(v.poly.intersects(pad.poly) for v in bg.vias_of(net=pad.net)):
        return None
    for z in bg.zones_of(net=pad.net):
        for ly in z.layers:
            if ly in pad.layers and any(
                    f.buffer(0.01).intersects(pad.poly)
                    for f in [z.fill_on(ly)] if f is not None):
                return None
    if any(ly in pad.layers and s.intersects(pad.poly) for ly, s in drawn()):
        return None
    return []


def _named(pads: list) -> str:
    out = ", ".join(f"{p.ref}.{p.number}" for p in pads[:SHOWN])
    return out + (f" and {len(pads) - SHOWN} more"
                  if len(pads) > SHOWN else "")


def check(bg, pcb: Path) -> tuple[list[dict], dict]:
    """-> (violations, {"class_fit": {...}, "not_judged": [...]})."""
    pads = [p for p in bg.pads_of() if p.net and p.ref
            and p.kind in ("smd", "thru_hole", "connect")
            and ("F.Cu" in p.layers or "B.Cu" in p.layers)]
    fact = {"pads": len(pads)}
    if not pads:
        return [], {"class_fit": fact}
    rules = _Rules(Path(pcb), sorted({p.net for p in pads}))
    out: dict = {"class_fit": fact}
    if rules.unread:
        out["not_judged"] = [f"net-class clearance and width at {len(pads)} "
                             f"pads: {rules.unread}"]
    ties = {t["ref"] for t in bg.net_ties}
    by_ref: dict = {}
    for p in pads:
        if p.ref not in ties:
            by_ref.setdefault(p.ref, []).append(p)
    clr_bad: dict = {}      # (ref, source, mm) -> [(gap, pad)]
    wid_bad: dict = {}
    drawn = functools.lru_cache(maxsize=1)(lambda: _drawn(Path(pcb)))
    for ref, own in sorted(by_ref.items()):
        for p in own:
            near = []
            for q in own:
                if q.net == p.net or not set(q.layers) & set(p.layers) \
                        or math.dist(p.center, q.center) > NEAR_MM + max(
                            *p.size, *q.size):
                    continue
                gap = p.poly.distance(q.poly)
                if gap < 1e-4:
                    continue    # touching pads are a short, not a class
                if p.clearance is not None or q.clearance is not None:
                    need = (max(p.clearance or 0, q.clearance or 0), "pad")
                else:
                    need = rules.held("clearance", p, q, p)
                    if need and gap < need[0] - TOL_MM:
                        clr_bad.setdefault((ref, need[1], need[0]),
                                           []).append((gap, p))
                near.append((q, need[0] if need else 0.0))
            if not near:
                continue
            stub = geom.Track(net=p.net, layer=next(
                ly for ly in ("F.Cu", "B.Cu") if ly in p.layers), width=0.1,
                shape=LineString([p.center, (p.center[0] + 0.01,
                                             p.center[1])]))
            want = rules.held("track_width", stub, stub, p)
            if want is None or want[0] <= min(p.size):
                continue        # no wider than the pad: what fits it, fits
            if any(all(e.distance(q.poly) >= min(c, p.poly.distance(q.poly))
                       - TOL_MM for q, c in near)
                   for e in _exits(p, want[0])):
                continue
            got = _reached(bg, p, drawn)
            if got is None or (got and (want[1].startswith("class ")
                                        or max(got) >= want[0] - TOL_MM)):
                continue
            wid_bad.setdefault((ref, want[1], want[0]), []).append(
                (min(p.size), p))
    vios = []
    for (ref, src, mm), bad in sorted(clr_bad.items()):
        gap, p = min(bad, key=lambda t: t[0])
        hit = list(dict.fromkeys(q for _, q in bad))
        vios.append(checklib.violation(
            CHECK, "error", p.center, p.layers[0] if len(p.layers) == 1
            else None, p.net, [ref],
            f"{src} asks {mm:.3f} mm of clearance and {ref}'s own pads are "
            f"{gap:.3f} mm apart at {_named(hit)}: no routing meets it. Give "
            "the part's nets a class that fits the pitch, or a rule at this "
            "part", SOURCE, kind=KIND, what="clearance",
            need_mm=checklib.rnd(mm), have_mm=checklib.rnd(gap),
            nets=sorted({q.net for q in hit})))
    for (ref, src, mm), bad in sorted(wid_bad.items()):
        w, p = min(bad, key=lambda t: t[0])
        hit = [q for _, q in bad]
        vios.append(checklib.violation(
            CHECK, "error", p.center, p.layers[0] if len(p.layers) == 1
            else None, p.net, [ref],
            f"{src} asks a {mm:.3f} mm track and {ref}'s pads {_named(hit)} "
            f"are {w:.3f} mm wide with the next pad too near for one to "
            "leave: no track that wide reaches them. Add a neck rule at this "
            "part, or a narrower class for these nets",
            SOURCE, kind=KIND, what="width",
            need_mm=checklib.rnd(mm), have_mm=checklib.rnd(w),
            nets=sorted({q.net for q in hit})))
    return vios, out

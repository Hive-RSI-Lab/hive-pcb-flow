"""thin_join.py - a track that holds to its pad by next to nothing.

A track drawn up to a pad's rim, and not into it, touches the pad with the tip
of its round end only. The two are joined by a neck far thinner than the track.
Etching eats at a copper edge from both sides, so the neck comes out thinner
still or not at all: the net is open, or opens later. DRC passes it, because
the copper touches, and every width rule measures the track.

`track_barely_joins` (warning, one per joint): a track meets a pad, a via or
another track of its net by a neck narrower than half the track (half the other
piece, where that is the slimmer one), or narrower than the fab's least track.
On a track at or near that least width, 80% of the track is enough. Found only
where the neck is what holds the two together: when other copper of the net
joins them well, nothing hangs on it.

A neck is the longest side of the patch two pieces share. What looks thin that
way is then checked on all of the net's copper there: shrunk by half the limit,
it must fall apart between the two.

Copper drawn on the board by hand (a patch at a pad) counts there too, as far as
it is wide enough to hold.

Left alone: how a pour meets a pad or a via (dead_island, check_current's necks
and KiCad's own thermal rules), and a net with an unfilled zone, which is named
in `not_judged` where it has a thin joint.

dfm_check.py runs it as the `thin_join` family. Millimetres, board frame.
"""
from __future__ import annotations

from collections import defaultdict

from shapely.geometry import box
from shapely.ops import unary_union
from shapely.strtree import STRtree

import checklib
from wide_track import narrow_mm

CHECK = "dfm"
SOURCE = "check.dfm"
KIND = "track_barely_joins"
SHARE = 0.5        # of the slimmer piece's width
WHOLE = 0.8        # a fab holds a track's width to 20%, so this much is a full joint
TOL_MM = 0.003     # arcs are sampled, so a neck this near its limit meets it
ROOM_MM = 1.0      # copper this far round the joint is looked at


def _long_side(shape) -> float:
    """The long side of the smallest box round a patch of shared copper."""
    rect = shape.minimum_rotated_rectangle
    if rect.geom_type != "Polygon":
        return rect.length
    c = list(rect.exterior.coords)
    return max(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
               for a, b in zip(c[:2], c[1:3], strict=True))


class _Joined:
    def __init__(self):
        self.up: dict = {}

    def find(self, i):
        self.up.setdefault(i, i)
        while self.up[i] != i:
            self.up[i] = self.up[self.up[i]]
            i = self.up[i]
        return i

    def union(self, a, b):
        self.up[self.find(a)] = self.find(b)


def _pieces(bg) -> dict[str, list[dict]]:
    """{net: its copper, one entry per track, pad, via, filled patch and
    shape drawn on the board}."""
    out: dict[str, list[dict]] = defaultdict(list)
    for t in bg.tracks_of():
        if t.net:
            out[t.net].append({"kind": "track", "of": t, "poly": t.poly,
                               "width": t.width, "layers": (t.layer,)})
    for p in bg.pads_of():
        if p.net and p.layers:
            out[p.net].append({"kind": "pad", "of": p, "poly": p.poly,
                               "width": narrow_mm(p), "layers": p.layers})
    for v in bg.vias_of():
        if v.net:
            out[v.net].append({"kind": "via", "of": v, "poly": v.poly,
                               "width": v.diameter, "layers": v.layers})
    for z in bg.zones_of():
        for layer, polys in z.fills.items() if z.net else ():
            out[z.net] += [{"kind": "pour", "of": z, "poly": p, "width": None,
                            "layers": (layer,)} for p in polys if not p.is_empty]
    for d in bg.drawn_copper:
        out[d["net"]].append({"kind": "drawn", "of": None, "poly": d["shape"],
                              "width": None, "layers": (d["layer"],)})
    return out


def _holds(pieces: list[dict], a: dict, b: dict, at, need: float) -> bool:
    """Does the net's copper round the joint still hold a and b together when
    it is shrunk by half the limit?"""
    reach = ROOM_MM + need
    x, y = at
    window = box(x - reach, y - reach, x + reach, y + reach)
    layers = set(a["layers"]) & set(b["layers"])
    for layer in layers:
        all_of_it = unary_union([p["poly"] for p in pieces if layer in p["layers"]
                                 and p["poly"].intersects(window)])
        left = all_of_it.intersection(window).buffer(-(need / 2 - TOL_MM))
        for part in getattr(left, "geoms", [left]):
            if not part.is_empty and all(
                    part.intersection(p["poly"]).area > 0.1 * min(
                        p["poly"].intersection(window).area, need * need)
                    for p in (a, b)) and _reaches_both(part, a, b):
                return True
    return False


def _reaches_both(part, a, b) -> bool:
    """Each piece has copper of its own, outside the other, in this part."""
    return all(part.intersection(p["poly"].difference(o["poly"])).area > 1e-4
               or p["poly"].within(o["poly"].buffer(1e-6))
               for p, o in ((a, b), (b, a)))


def _name(p: dict) -> str:
    if p["kind"] == "pad":
        return f"{p['of'].ref} pad {p['of'].number}"
    if p["kind"] == "via":
        return "a via"
    return f"the {p['of'].width:g} mm track it should join"


def joints(pieces: list[dict], least_mm: float) -> list[dict]:
    """The thin joints that hold one net together: {"a", "b", "neck", "need",
    "at", "deep"}; a is always a track."""
    dsu, thin = _Joined(), []
    by_layer: dict[str, list[int]] = defaultdict(list)
    for i, p in enumerate(pieces):
        dsu.find(i)
        for layer in p["layers"]:
            by_layer[layer].append(i)
    seen: set = set()
    for ids in by_layer.values():
        tree = STRtree([pieces[i]["poly"] for i in ids])
        left, right = tree.query([pieces[i]["poly"] for i in ids], "intersects")
        for x, y in zip(left, right, strict=True):
            i, j = ids[x], ids[y]
            if i >= j or (i, j) in seen:
                continue
            seen.add((i, j))
            a, b = pieces[i], pieces[j]
            if "drawn" in (a["kind"], b["kind"]):
                continue    # a sliver holds nothing: _holds measures it
            if "track" not in (a["kind"], b["kind"]) or "pour" in (a["kind"], b["kind"]):
                dsu.union(i, j)
                continue
            slim = min(a["width"], b["width"])
            need = max(SHARE * slim, min(WHOLE * slim, least_mm))
            patch = a["poly"].intersection(b["poly"])
            neck = _long_side(patch)
            if neck >= need - TOL_MM:
                dsu.union(i, j)
                continue
            if a["kind"] != "track":
                i, j, a, b = j, i, b, a
            thin.append((i, j, neck, need, patch))
    out = []
    for i, j, neck, need, patch in thin:
        if dsu.find(i) == dsu.find(j):
            continue    # other copper of the net holds the two together
        c = patch.centroid if not patch.is_empty else patch
        at = (c.x, c.y)
        if _holds(pieces, pieces[i], pieces[j], at, need):
            continue
        out.append({"a": pieces[i], "b": pieces[j], "neck": neck, "need": need,
                    "at": at, "deep": patch.area / neck if neck else 0.0})
    return out


def check(bg, least_mm: float = 0.0) -> tuple[list[dict], dict]:
    """-> (violations, {"thin_join": {"nets": n}, "not_judged": [...]})."""
    vios, unfilled = [], []
    empty = {z.net for z in bg.zones_of() if z.net and not z.filled}
    nets = _pieces(bg)
    for net, pieces in sorted(nets.items()):
        if not any(p["kind"] == "track" for p in pieces):
            continue
        found = joints(pieces, least_mm)
        if found and net in empty:
            unfilled.append(f"track_barely_joins: {net} has a zone that isn't filled")
            continue
        for f in sorted(found, key=lambda f: f["at"]):
            t, other = f["a"]["of"], f["b"]
            refs = [other["of"].ref] if other["kind"] == "pad" else []
            vios.append(checklib.violation(
                CHECK, "warning", f["at"], t.layer, net, refs,
                f"{net}: a {t.width:g} mm track only just touches {_name(other)}: "
                f"the neck between them is {f['neck']:.2f} mm wide, and nothing "
                f"else joins them. Etching thins it further, so {net} can come "
                f"out open there, or open later. Run the track on to the "
                f"{'middle of the ' + other['kind'] if other['kind'] != 'track' else 'end of the other track'}",
                SOURCE, kind=KIND, track_mm=checklib.rnd(t.width),
                neck_mm=checklib.rnd(f["neck"]), min_mm=checklib.rnd(f["need"]),
                **({"pad": other["of"].number} if refs else {})))
    facts: dict = {"thin_join": {"nets": len(nets)}}
    if unfilled:
        facts["not_judged"] = unfilled
    return vios, facts

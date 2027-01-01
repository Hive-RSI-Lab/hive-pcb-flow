"""route_cleanup - post-route hygiene: dangling copper, loops, off-angle snap,
90-deg corners (S11, SPEC P7.4).

Runs AFTER route_auto / stitch_vias / plane_repair and BEFORE the drc_routed
gate. Four ordered passes, each a pure analysis over the parsed board that
emits route_edit ops:

  1. DANGLING: iteratively (fixpoint, cap 1000) remove track segments and vias
     with a free end - an endpoint touching NO other same-net item (segment,
     via, pad copper, or same-net zone fill on that layer). "Touches" is
     COPPER-BODY overlap, not centerline proximity (T6/V13 root cause: two
     VBUS stubs ending 1.0 mm from a 3.0 mm trunk's centerline sit 0.5 mm
     INSIDE its copper - KiCad-connected, DRC 0 unconnected - and the old
     centerline test called them free and cut the net). On a DRC-clean board
     real gaps keep centerline distance >= (w1+w2)/2 + clearance, so the
     widened test cannot join across a legal gap. As in KiCad's own test, a
     track touching BOTH ends of a segment counts for the nearer end only,
     so a short jog or spur lying across a track is free (DRC flags it).
     A free end in same-net fill is a legal pour termination (kept); a via
     is kept when it joins 2+ same-net items or its copper meets same-net
     fill on any layer it spans. A via with only a short track or two beside
     it that reach nothing else is a dead end too, and goes with them. A
     track whose far part is dead but whose body the route joins is cut back
     to that joint (fact `dangling_cut_back`), and a via that only the dead
     branch needed for its second layer goes with it. Our own graph analysis is the source of truth; DRC's
     track_dangling/via_dangling warnings are reported as a cross-check only.
  2. LOOPS: per net, graph of rounded endpoints (vias merge nodes across their
     spanned layers); cycles made ONLY of track segments lose their single
     longest segment (connectivity preserved); fixpoint, cap 10. Paths through
     zone fill or pad copper never form edges, so parallel drops to a plane
     are NOT treated as loops. Guard (T6): a victim whose netconn edge is a
     BRIDGE of the net's full copper graph (tracks+vias+pads+zones) is load-
     bearing by definition and is vetoed, never removed. After loop removal
     the dangling sweep re-runs once (a broken loop can orphan a stub).
     Left whole: a loop on a net --constraints says carries real current (its
     `power` and `power_paths` nets and every net check_power_path derives
     from them), where the second track is there to share the current and the
     test above sees connections, not amps; and a loop on a kept net (pass
     3). Both are counted in `loops_kept`. Without --constraints no current
     is known, so a widened rail loses its second track: pass it.
  3. SNAP (skip with --no-snap): every straight segment check_route_style
     calls off-angle (its own `off_grid` helper, so a bend drawn as short
     chords is left alone) is rerouted between the same endpoints on 0/90
     and 45-degree legs. A segment is first cut at
     its joints: KiCad joins two items when an anchor of one (track or arc
     end, via centre, pad centre) lies inside the other's copper, so a
     same-net anchor on the segment's centreline, away from its end caps,
     is a joint the legs must pass through. Copper that only overlaps the
     segment, with no anchor on it, is not a joint. Each piece tries the
     two doglegs first (diagonal-first, axis-first), then, only when both
     fail, the two Z routes (axis-45-axis, 45-axis-45), which swing half as
     far off the line. A route is legal when its legs keep width/2 + the
     pair's clearance (max of the two nets' netclass and .kicad_dru
     clearance, never below the board floor) from every foreign track, via,
     pad and drill (a drill - NPTH, pad or via hole - also keeps the board's
     min_hole_clearance, default 0.25 mm), width/2 + the copper-to-edge rule
     from the board edge, and stay out of track keepouts. Where the router
     already left the replaced copper closer than that, a route is also
     legal when it comes no closer to each foreign net than the old copper
     did and still keeps what DRC enforces: an unconditioned .kicad_dru
     clearance rule overrides the netclass in KiCad's DRC. That fallback is
     off when the .kicad_dru has any conditioned or layer-scoped clearance
     rule, since its value then depends on the pair. Legs accepted this run count as foreign copper for the
     next, and a foreign segment already replaced stops blocking (sweeps
     repeat, cap 5). Foreign zone FILL is not an obstacle: the refill after
     apply moves it. Of the legal routes the one that makes the fewest
     needless jogs wins, then the one with more spare clearance
     (diagonal-first on a tie). Then each needless jog that contains a
     snapped leg is merged: its three segments become one straight or
     dogleg between the outer ends, when legal and the net ends with fewer
     jogs (fact `jogs_merged`). --dejog merges every needless jog on the
     board the same way, snapped leg or not (a grid router's 0.1 mm
     staircases: 1392 on hifi-receiver-2 core, a third of them legal to
     merge), on every net the snap would touch - and joins the pieces of every
     straight trace (fact `splits_joined`), on kept nets too, since no copper
     moves. Left alone: a piece with no legal route,
     every diff-pair member (check_diffpair.discover_pairs by name, unless
     --constraints declares diff_pairs - then that list, even [], is the
     whole set, so speaker A+/A- nets get snapped), every net
     named with --keep-net and, with --constraints, every net that
     constraints.json gives intended geometry (diff_pairs members,
     length_match groups, rf entries, high_speed entries with an
     impedance_ohm), since bending one side alone breaks a pair's coupling
     and a matched net's length. Each one left is listed in `off_angle_left` with
     its reason (blocked + the limiting net, kept_net or locked: no pass
     changes a locked track or via; null with --no-snap: not looked at); check_route_style
     fails verify on it until it is fixed by hand or waived for that net.
  4. CORNERS (skip with --no-smooth): same-net/layer/width segment pairs
     meeting at 88-92 deg with both legs >= 3*width get a 45-deg chamfer:
     both legs shortened by c = min(min_leg/3, 2*width, 1.0 mm) plus the
     connecting diagonal - only when the diagonal's corridor (width/2 +
     0.2 mm) is clear of foreign copper and of pad copper of ANY net, and the
     corner is not at a pad center/via (0.05 mm) or near other attachments.
     Segments the snap pass replaced are not chamfered, nor is any net pass 3
     leaves alone: a chamfer shortens a matched net and bends one side of a
     pair.

--snap-only runs pass 3 alone (no dangling/loop/corner edits). It is the
routing stage's mandatory step after plane_repair; the full cleanup stays
optional.

The full op list is generated from the parse BEFORE anything is applied
(--dry-run stops there and needs no toolchain). Otherwise: DRC before,
route_edit.apply_ops (atomic), zone refill iff an op touched a layer carrying
fill, DRC after. The cleanup never leaves a board worse than it found it:
when DRC after finds an error, an open connection or a loose end that was
not there before (counted per check and net), that try is thrown away, the
pieces the plan took out beside that finding are held as they were (a
second time: every piece of its nets), and the rest is planned and applied
again (fact `held`, at most PUT_BACK_ROUNDS tries). When no try is clean the
board stays exactly as it was found and the report says so (violation kind
"cleanup_regression", exit 1, `put_back` true): go on without the cleanup.
new_findings() says what this comparison does not see. Every edit, refill and
DRC runs on a copy in a temp folder (staged()); the board itself is replaced
once, whole, by a copy DRC found clean. So a run stopped at any point, by an
error, Ctrl-C, SIGTERM or kill -9, leaves the board as it was, and a board
somebody saved in the meantime is not overwritten (exit 2).

Contract (SPEC section 6):
  route_cleanup.py --pcb B.kicad_pcb [--dry-run] [--no-smooth] [--no-snap]
                   [--snap-only] [--keep-net NET ...]
                   [--constraints constraints.json] [--out-report r.json]
  JSON to stdout or --out-report; exit 0 pass / 1 violations / 2 error.
  Deterministic: stable sorts (uuid order) everywhere, no RNG.
"""
from __future__ import annotations

import argparse
import contextlib
import math
import os
import re
import shutil
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NamedTuple

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import sexpdata  # noqa: E402
from shapely.geometry import LineString, Point  # noqa: E402

import check_route_style as crs  # noqa: E402  (off_grid: one definition)
import checklib  # noqa: E402
import geom  # noqa: E402
import kc  # noqa: E402
import netconn  # noqa: E402
import route_edit  # noqa: E402
from checklib import CheckError  # noqa: E402

TOL = 0.01              # mm: "touches" tolerance for connectivity
PAD_VIA_KEEPOUT = 0.05  # mm: corners this close to a pad center/via stay
SMOOTH_MIN_LEG = 3.0    # legs must be >= 3*width to chamfer
SMOOTH_MAX_C = 1.0      # mm: chamfer cut ceiling
SMOOTH_CLEAR = 0.2      # mm: clearance margin around the chamfer corridor
DANGLING_CAP = 1000     # rounds: a dead branch goes one or two pieces a round
LOOP_CAP = 10
PULL_MM = 3.0           # mm: how far --dejog may move a run sideways: past
                        # that it is a new route, over other copper
SNAP_MARGIN = 0.005     # mm: kept beyond the clearance rule (rounding)
SNAP_PROBE = 0.05       # mm: spatial-query slack around the snapped legs
KICAD_CLEARANCE = 0.2   # mm: KiCad defaults when the project sets none
KICAD_EDGE = 0.5
KICAD_HOLE_CLEARANCE = 0.25  # mm: board-setup min_hole_clearance default
DRILL = "<drill>"       # SnapEnv obstacle uuid of a hole (NPTH, pad, via)


# ============================================================ data model

@dataclass(frozen=True)
class Seg:
    uuid: str
    net: str
    layer: str
    width: float
    a: tuple[float, float]
    b: tuple[float, float]

    @property
    def length(self) -> float:
        return math.dist(self.a, self.b)


@dataclass(frozen=True)
class ViaItem:
    uuid: str
    net: str
    at: tuple[float, float]
    size: float
    drill: float
    layers: tuple[str, ...]  # spanned copper layers (inclusive)


@dataclass(frozen=True)
class PadItem:
    net: str | None
    layers: tuple[str, ...]
    center: tuple[float, float]
    poly: object  # shapely polygon


# ============================================================ local parser
# geom.py deliberately hides uuids; op generation needs them, so this small
# sexpdata walk extracts JUST (segment ...) and (via ...) nodes + uuids.

def parse_items(pcb: Path, copper_layers: list[str]) -> tuple[list[Seg],
                                                              list[ViaItem]]:
    try:
        root = sexpdata.loads(Path(pcb).read_text(encoding="utf-8"))
    except Exception as exc:
        raise CheckError(f"cannot parse {pcb}: {exc}") from exc

    def tok(x):
        return x.value() if isinstance(x, sexpdata.Symbol) else x

    def kid(node, name):
        for c in node[1:]:
            if isinstance(c, list) and c and tok(c[0]) == name:
                return c
        return None

    def nums(node):
        return [float(x) for x in node[1:] if isinstance(x, (int, float))]

    def first_str(node):
        for x in node[1:]:
            v = tok(x)
            if isinstance(v, str):
                return v
        return None

    net_table = {}
    for c in root[1:]:
        if isinstance(c, list) and c and tok(c[0]) == "net":
            n = nums(c)
            if n:
                net_table[int(n[0])] = first_str(c) or ""

    def net_of(item):
        node = kid(item, "net")
        if node is None:
            return ""
        s = first_str(node)
        if s is not None:
            return s
        n = nums(node)
        return net_table.get(int(n[0]), "") if n else ""

    def uuid_of(item):
        node = kid(item, "uuid") or kid(item, "tstamp")
        return (first_str(node) or "") if node is not None else ""

    cu = set(copper_layers)
    segs: list[Seg] = []
    vias: list[ViaItem] = []
    for c in root[1:]:
        if not (isinstance(c, list) and c):
            continue
        h = tok(c[0])
        if h == "segment":
            s, e = kid(c, "start"), kid(c, "end")
            w, l = kid(c, "width"), kid(c, "layer")
            if not (s and e and w and l) or first_str(l) not in cu:
                continue
            a, b = nums(s), nums(e)
            segs.append(Seg(uuid_of(c), net_of(c), first_str(l), nums(w)[0],
                            (a[0], a[1]), (b[0], b[1])))
        elif h == "via":
            at, size = kid(c, "at"), kid(c, "size")
            if not (at and size):
                continue
            lnode = kid(c, "layers")
            names = [tok(x) for x in lnode[1:]] if lnode is not None else []
            names = [n for n in names if isinstance(n, str) and n in cu]
            if len(names) >= 2:  # from/to SPAN, expanded like geom does
                i, j = sorted((copper_layers.index(names[0]),
                               copper_layers.index(names[-1])))
                span = tuple(copper_layers[i:j + 1])
            elif names:
                span = (names[0],)
            else:
                span = tuple(copper_layers)  # default through-via
            p = nums(at)
            d = kid(c, "drill")
            vias.append(ViaItem(uuid_of(c), net_of(c), (p[0], p[1]),
                                nums(size)[0],
                                nums(d)[0] if d and nums(d) else 0.0, span))
    return segs, vias


# ============================================================ geometry helpers

def _pt_seg_dist(p, a, b) -> float:
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    l2 = dx * dx + dy * dy
    if l2 <= 1e-18:
        return math.dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / l2))
    return math.dist(p, (ax + t * dx, ay + t * dy))


def _node(layer: str, p) -> tuple:
    """Snap a point to the TOL grid; node identity for graph passes."""
    return (layer, round(p[0] * 100), round(p[1] * 100))


def _fill_touches(fillfn, net, layer, p, tol) -> bool:
    g = fillfn(net, layer)
    return (g is not None and not g.is_empty
            and g.distance(Point(p)) <= tol)


# ============================================================ pass 1: dangling

def _seg_free(seg: Seg, segs, vias, pads, fillfn, arcs, tol,
              bridges: bool = True) -> bool:
    """True if `seg` dangles: one of its ends touches no other same-net item.

    This is KiCad 10's rule (CONNECTIVITY_DATA::TestTrackEndpointDangling,
    which DRC's track_dangling calls with aIgnoreTracksInPads=true): each
    item counts for the end it touches. A track or arc that touches BOTH
    ends counts only for the end nearer one of its own ends (KiCad's
    getMinDist; a tie goes to `b`, KiCad's end), so a short jog or spur
    lying across a track still dangles. A pad or via that touches both ends
    counts for both (that is what aIgnoreTracksInPads=true does), and so
    does a fill.

    One exception keeps the safe side: when that one-end rule is all that
    makes `seg` dangle, and the same-net copper `seg` meets falls into two
    or more pieces that do not touch each other (`_bridges`), `seg` stays.
    It is then the only local link between, say, the track it lies across
    and a pad or track at its other end, and dropping it could split the
    net. DRC may still flag it; route_cleanup leaves it rather than raise
    an island count. bridges=False skips that exception, for a caller
    that checks the net's connectivity itself (part_repair).

    "Touches" is COPPER overlap, not centerline proximity (T6/V13 fix): the
    end's round cap (radius seg.width/2) overlapping another item's body
    counts as connected, as in KiCad's connectivity model. KiCad's test has
    no tolerance and neither has the both-ends case here; every other
    contact gets `tol` more, so this never drops a segment KiCad would keep.
    On a DRC-clean board that cannot join across a real gap (centerline
    distance of legally separated copper >= (w1+w2)/2 + clearance > every
    reach used here)."""
    hit_a, hit_b, both = _seg_ends(seg, segs, vias, pads, fillfn, arcs, tol)
    if hit_a and hit_b:
        return False
    return not (both and bridges
                and _bridges(seg, segs, vias, pads, fillfn, arcs, tol))


def _seg_ends(seg: Seg, segs, vias, pads, fillfn, arcs, tol):
    """(hit_a, hit_b, both) under _seg_free's rule: whether each end of
    `seg` touches other same-net copper, and whether a track or arc
    touched both ends (KiCad's nearer-end case)."""
    half = seg.width / 2.0
    pa, pb = Point(seg.a), Point(seg.b)
    hit_a = _fill_touches(fillfn, seg.net, seg.layer, seg.a, half + tol)
    hit_b = _fill_touches(fillfn, seg.net, seg.layer, seg.b, half + tol)
    if hit_a and hit_b:
        return True, True, False
    both = False                           # a track/arc touched both ends

    def track(da, db, reach, ends) -> bool:
        nonlocal hit_a, hit_b, both
        if da < reach and db < reach:      # KiCad's hit at both ends
            both = True
            ma = min(math.dist(seg.a, e) for e in ends)
            mb = min(math.dist(seg.b, e) for e in ends)
            if ma < mb - 1e-6:
                hit_a = True
            else:
                hit_b = True
        elif min(da, db) < reach and abs(max(da, db) - reach) < 1e-6:
            # exactly the reach away is no hit to KiCad: the near end only
            both = True
            hit_a, hit_b = hit_a or da < db, hit_b or db < da
        else:
            hit_a = hit_a or da <= reach + tol
            hit_b = hit_b or db <= reach + tol
        return hit_a and hit_b

    for o in segs:
        if o is seg or o.net != seg.net or o.layer != seg.layer:
            continue
        if track(_pt_seg_dist(seg.a, o.a, o.b), _pt_seg_dist(seg.b, o.a, o.b),
                 (seg.width + o.width) / 2.0, (o.a, o.b)):
            return True, True, both
    for net, layer, line, aw in arcs:
        if net == seg.net and layer == seg.layer and track(
                line.distance(pa), line.distance(pb), (seg.width + aw) / 2.0,
                (line.coords[0], line.coords[-1])):
            return True, True, both
    for v in vias:
        if v.net == seg.net and seg.layer in v.layers:
            r = v.size / 2.0 + half + tol
            hit_a = hit_a or math.dist(seg.a, v.at) <= r
            hit_b = hit_b or math.dist(seg.b, v.at) <= r
    for pd in pads:
        if pd.net == seg.net and seg.layer in pd.layers:
            hit_a = hit_a or pd.poly.distance(pa) <= half + tol
            hit_b = hit_b or pd.poly.distance(pb) <= half + tol
    return hit_a, hit_b, both


TRIM_MIN = 0.02     # mm: a cut-back stub shorter than this goes whole


def _trim_span(seg: Seg, segs, vias, pads, arcs, tol, hit_a, hit_b):
    """The part of a free-ended `seg` that still carries current, as new
    (a, b) end points, or None when nothing on it is worth keeping.

    A maze route that ends on the middle of an old track makes a T: the
    old track's far end then dangles past the joint, and removing the whole
    track cuts the new route off (#1531). KiCad joins two items when an
    anchor of one (a track or arc end, a via or pad centre) lies in the
    other's copper, so each same-net anchor inside `seg`'s copper, away
    from its ends, is a joint on its body. The span kept runs from the
    touching end (or the first joint, when neither end touches) to the
    farthest joint. Fill is not a joint here: a zone joins a track only
    through the track's own ends."""
    half = seg.width / 2.0
    length = seg.length
    if length <= TRIM_MIN:
        return None
    dx, dy = seg.b[0] - seg.a[0], seg.b[1] - seg.a[1]
    ts: list[float] = []

    def anchor(p, reach):
        t = ((p[0] - seg.a[0]) * dx + (p[1] - seg.a[1]) * dy) / length ** 2
        if 0.0 <= t <= 1.0 and _pt_seg_dist(p, seg.a, seg.b) <= reach:
            ts.append(t)

    for o in segs:
        if o is not seg and o.net == seg.net and o.layer == seg.layer \
                and o.uuid != seg.uuid:
            for e in (o.a, o.b):
                anchor(e, half + tol)
    for net, layer, line, aw in arcs:
        if net == seg.net and layer == seg.layer:
            for e in (line.coords[0], line.coords[-1]):
                anchor(e, half + tol)
    for v in vias:
        if v.net == seg.net and seg.layer in v.layers:
            anchor(v.at, half + tol)
    for pd in pads:
        if pd.net == seg.net and seg.layer in pd.layers:
            anchor(pd.center, half + tol)
    if hit_a:
        ts.append(0.0)
    if hit_b:
        ts.append(1.0)
    if not ts:
        return None
    lo, hi = min(ts), max(ts)
    if (hi - lo) * length < TRIM_MIN:
        return None
    if lo * length <= tol and (1.0 - hi) * length <= tol:
        return None                 # nothing to cut: the old rule decides

    def at(t):
        if t <= 0.0:
            return seg.a
        if t >= 1.0:
            return seg.b
        return (round(seg.a[0] + t * dx, 6), round(seg.a[1] + t * dy, 6))
    return at(lo if lo * length > tol else 0.0), \
        at(hi if (1.0 - hi) * length > tol else 1.0)


def _body(a, b):
    """Centerline of a track as a shapely geometry (a point if it has no
    length, which LineString would reject)."""
    return LineString([a, b]) if tuple(a) != tuple(b) else Point(a)


def _bridges(seg: Seg, segs, vias, pads, fillfn, arcs, tol) -> bool:
    """True if the same-net copper meeting `seg` (within seg.width/2 + tol
    of its centerline, on its layer) falls into 2+ pieces that do not
    overlap one another: `seg` is then the only local link between them.

    The pieces are the other tracks and arcs, the vias that span the layer,
    the pads, and each polygon of the fill, grouped by real overlap. Copper
    that joins further away still counts as two pieces here, so this errs
    towards keeping `seg`."""
    reach = seg.width / 2.0 + tol
    body = _body(seg.a, seg.b)
    shapes = []

    def add(g):
        if g is not None and not g.is_empty and g.distance(body) <= reach:
            shapes.append(g)

    for o in segs:
        if o is not seg and o.net == seg.net and o.layer == seg.layer:
            add(_body(o.a, o.b).buffer(o.width / 2.0))
    for net, layer, line, aw in arcs:
        if net == seg.net and layer == seg.layer:
            add(line.buffer(aw / 2.0))
    for v in vias:
        if v.net == seg.net and seg.layer in v.layers:
            add(Point(v.at).buffer(v.size / 2.0))
    for pd in pads:
        if pd.net == seg.net and seg.layer in pd.layers:
            add(pd.poly)
    fill = fillfn(seg.net, seg.layer)
    if fill is not None and not fill.is_empty:
        for piece in getattr(fill, "geoms", [fill]):
            add(piece)
    parent = list(range(len(shapes)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(shapes)):
        for j in range(i + 1, len(shapes)):
            if find(i) != find(j) and shapes[i].intersects(shapes[j]):
                parent[find(i)] = find(j)
    return len({find(i) for i in range(len(shapes))}) > 1


def _via_keep(v: ViaItem, segs, pads, fillfn, tol, vias=()) -> bool:
    """Keep a via if its copper meets same-net fill on any spanned layer (its
    ring is enough, as in KiCad; the centre need not be inside) or it joins
    2+ same-net items (tracks/pads/vias); otherwise it has a free end. Track
    contact is copper overlap (barrel + track half-width, T6/V13 fix). An
    HDI stack is several vias at one spot, each touching one track at most,
    so a via sharing a layer with this one counts as an item it joins."""
    for layer in v.layers:
        if _fill_touches(fillfn, v.net, layer, v.at, v.size / 2.0 + tol):
            return True
    r = v.size / 2.0 + tol
    contacts = 0
    for s in segs:
        if (s.net == v.net and s.layer in v.layers
                and _pt_seg_dist(v.at, s.a, s.b) <= r + s.width / 2.0):
            contacts += 1
            if contacts >= 2:
                return True
    pt = Point(v.at)
    for pd in pads:
        if (pd.net == v.net and set(pd.layers) & set(v.layers)
                and pd.poly.distance(pt) <= r):
            contacts += 1
            if contacts >= 2:
                return True
    for o in vias:
        if (o is not v and o.net == v.net and set(o.layers) & set(v.layers)
                and math.dist(o.at, v.at) <= r + o.size / 2.0):
            contacts += 1
            if contacts >= 2:
                return True
    return False


def find_one_layer_vias(segs, vias, pads, fillfn, tol=TOL
                        ) -> tuple[list[str], list[dict]]:
    """Vias whose copper joins only on one layer (KiCad's via_dangling:
    "connected on only one layer"), each with the route_edit add_track ops
    that keep what it joined together once it goes (#1709). Such a via is
    an escape's dog-bone whose inner route was never made, while a later
    route met its pad on the escape's own layer (/A1_3 on the polarity
    board). Every same-net track on that layer that meets the via's pad
    gets a short track from its nearest point to the via's centre, at its
    own width: copper inside the via's pad, so no clearance gets smaller.
    Left alone: a via that meets a fill, another via (an HDI stack), a pad,
    or fewer than two tracks, and one without a uuid (an anchor). Returns
    (via uuids, add_track ops)."""
    gone: list[str] = []
    ops: list[dict] = []
    for v in vias:
        if not v.uuid or any(_fill_touches(fillfn, v.net, ly, v.at,
                                             v.size / 2.0 + tol)
                             for ly in v.layers):
            continue
        r = v.size / 2.0 + tol
        pt = Point(v.at)
        if any(pd.net == v.net and set(pd.layers) & set(v.layers)
               and pd.poly.distance(pt) <= r for pd in pads):
            continue
        if any(o is not v and o.net == v.net and set(o.layers) & set(v.layers)
               and math.dist(o.at, v.at) <= r + o.size / 2.0 for o in vias):
            continue
        hits = [s for s in segs if s.net == v.net and s.layer in v.layers
                and _pt_seg_dist(v.at, s.a, s.b) <= r + s.width / 2.0]
        if len(hits) < 2 or len({s.layer for s in hits}) != 1:
            continue
        near = [_nearest_on(v.at, s.a, s.b) for s in hits]
        inside = _joined_inside(hits, [math.dist(q, v.at) <= v.size / 2.0
                                       for q in near])
        add = []
        for s, q, ok in zip(hits, near, inside):
            if math.dist(q, v.at) > 1e-4:
                if math.dist(q, v.at) > v.size / 2.0:
                    if ok:
                        continue   # joined to a track that reaches in
                    break          # the track meets the pad only by its width
                add.append({"op": "add_track",
                            "start": [round(q[0], 6), round(q[1], 6)],
                            "end": [v.at[0], v.at[1]], "width": s.width,
                            "layer": s.layer, "net": v.net})
        else:
            gone.append(v.uuid)
            ops += add
    return gone, ops


def _with_nub(segs, vias) -> list[ViaItem]:
    """The vias with a track of their net that meets their pad at both ends."""
    top = max((v.size for v in vias), default=0.0) + 2 * TOL
    short: dict = {}
    for s in segs:
        if math.dist(s.a, s.b) <= top + s.width:
            short.setdefault(s.net, []).append(s)
    return [v for v in vias if any(
        s.layer in v.layers and _on_pad(s, v) for s in short.get(v.net, ()))]


def _on_pad(s: Seg, v: ViaItem) -> bool:
    """Both ends of the track touch the via's pad."""
    return (max(math.dist(s.a, v.at), math.dist(s.b, v.at))
            <= (v.size + s.width) / 2.0 + TOL)


def _dead_end_nubs(v: ViaItem, segs, vias, pads, fillfn, arcs, tol
                   ) -> list[Seg] | None:
    """The nubs of a via a router left at the end of a dead branch, [] for
    such a via without any, None for a via that is no such end.
    A nub is a track that touches the via's pad with both ends and meets
    nothing else on its layer, so it joins the via to nothing. KiCad counts
    it as connected at both ends, and the via as joined on two layers, so
    neither is ever reported and the branch behind them looks used. The via
    is such an end when all its other tracks are on one layer and hold together
    without it. Left alone: a via that meets a pad, a fill, an arc or another
    via, and one that is locked or has a locked nub (no uuid)."""
    r = v.size / 2.0
    near = [s for s in segs if s.net == v.net and s.layer in v.layers
            and _pt_seg_dist(v.at, s.a, s.b) <= r + s.width / 2.0 + tol]
    nubs, rest = [], []
    for ly in {s.layer for s in near}:
        here = [s for s in near if s.layer == ly]
        (nubs if all(_on_pad(s, v) for s in here) else rest).extend(here)
    if (not v.uuid or any(not s.uuid for s in nubs)
            or len({s.layer for s in rest}) > 1):
        return None

    def meets(layers, body, half) -> bool:
        """A pad, a fill, an arc or another via of the net is there."""
        for ly in layers:
            fill = fillfn(v.net, ly)
            if fill is not None and not fill.is_empty \
                    and fill.distance(body) <= half:
                return True
        return (any(p.net == v.net and set(p.layers) & set(layers)
                    and p.poly.distance(body) <= half for p in pads)
                or any(o is not v and o.net == v.net
                       and set(o.layers) & set(layers)
                       and body.distance(Point(o.at)) <= half + o.size / 2.0
                       for o in vias)
                or any(net == v.net and ly in layers
                       and line.distance(body) <= half + w / 2.0
                       for net, ly, line, w in arcs))
    if meets(v.layers, Point(v.at), r + tol):
        return None
    for n in nubs:          # it may reach past the pad and meet something
        body, half = _body(n.a, n.b), n.width / 2.0 + tol
        if meets((n.layer,), body, half) or any(
                s.net == v.net and s.layer == n.layer and s not in nubs
                and body.distance(_body(s.a, s.b)) <= half + s.width / 2.0
                for s in segs):
            return None
    if rest and not all(_joined_inside(
            rest, [i == 0 for i in range(len(rest))])):
        return None
    return nubs


def _joined_inside(hits, inside) -> list[bool]:
    """For each of a via's tracks: whether it, or a track its copper joins
    among them (centrelines no further apart than their half-widths), reaches
    into the via's pad. A bend's next segment often meets the pad only by its
    width while the segment before it ends inside; the pair is one contact."""
    grp = list(range(len(hits)))

    def root(i):
        while grp[i] != i:
            grp[i] = grp[grp[i]]
            i = grp[i]
        return i
    lines = [LineString([s.a, s.b]) if s.a != s.b else Point(s.a)
             for s in hits]
    for i in range(len(hits)):
        for j in range(i + 1, len(hits)):
            if (lines[i].distance(lines[j])
                    <= (hits[i].width + hits[j].width) / 2.0):
                grp[root(i)] = root(j)
    reach = {root(i) for i, ok in enumerate(inside) if ok}
    return [root(i) in reach for i in range(len(hits))]


def _nearest_on(p, a, b) -> tuple[float, float]:
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    l2 = dx * dx + dy * dy
    if l2 <= 1e-18:
        return (ax, ay)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / l2))
    return (ax + t * dx, ay + t * dy)


def find_dangling(segs, vias, pads, fillfn, arcs=(), tol=TOL,
                  cap=DANGLING_CAP, trims: dict | None = None,
                  nubs: bool = True) -> tuple[list[str], list[str]]:
    """Fixpoint removal of free-ended segments/vias. Returns uuid lists
    (segments, vias) in removal order. Items without a uuid are anchors only
    (they can never be removed).

    With a `trims` dict, a free segment that other copper joins on its body
    (a T: `_trim_span`) is cut back to its last joint instead of removed;
    trims[uuid] = (a, b), its new start and end. Without one (the default)
    every free segment goes whole, as before.

    A via whose other side has only a nub of track inside its own pad goes
    too (`_dead_end_nubs`), and then the dead branch that led to it;
    nubs=False leaves those."""
    alive_s = list(segs)
    alive_v = list(vias)
    gone_s: list[str] = []
    gone_v: list[str] = []
    nets = {x.net for x in [*alive_s, *alive_v]}    # changed last round
    cleared: set[str] = set()       # lost a branch that ended at a nub
    for _ in range(cap):
        drop_s, cut = [], {}
        for s in alive_s:
            if not s.uuid or s.net not in nets:
                continue
            hit_a, hit_b, both = _seg_ends(s, alive_s, alive_v, pads, fillfn,
                                           arcs, tol)
            if hit_a and hit_b or (both and _bridges(
                    s, alive_s, alive_v, pads, fillfn, arcs, tol)):
                continue
            span = None if trims is None or both else _trim_span(
                s, alive_s, alive_v, pads, arcs, tol, hit_a, hit_b)
            if span is None:
                drop_s.append(s)
            else:
                cut[id(s)] = span
        drop_v = [v for v in alive_v
                  if v.uuid and v.net in nets and not _via_keep(
                      v, alive_s, pads, fillfn, tol, alive_v)]
        if not drop_s and not drop_v and not cut:
            # nothing hangs free: look for dead ends that only seem joined
            for v in _with_nub(alive_s, alive_v) if nubs else ():
                ends = _dead_end_nubs(v, alive_s, alive_v, pads, fillfn,
                                      arcs, tol)
                drop_s += ends or []
                drop_v += [v] if ends else []
            # and for a via on the way, whose other layer went with a branch
            for v in alive_v if not drop_v else ():
                if v.net in cleared and _dead_end_nubs(
                        v, alive_s, alive_v, pads, fillfn, arcs, tol) == []:
                    if _dead_end_nubs(v, segs, vias, pads, fillfn, arcs,
                                      tol) != []:       # a test point stays
                        drop_v.append(v)
            cleared |= {v.net for v in drop_v}
        if not drop_s and not drop_v and not cut:
            break
        ds = {id(x) for x in drop_s}
        dv = {id(x) for x in drop_v}
        nets = {x.net for x in [*drop_s, *drop_v]} | {
            s.net for s in alive_s if id(s) in cut}
        nxt = []
        for s in alive_s:
            if id(s) in ds:
                continue
            if id(s) in cut:
                a, b = cut[id(s)]
                s = Seg(s.uuid, s.net, s.layer, s.width, a, b)
                trims[s.uuid] = (a, b)
            nxt.append(s)
        alive_s = nxt
        alive_v = [v for v in alive_v if id(v) not in dv]
        gone_s += sorted(s.uuid for s in drop_s)
        gone_v += sorted(v.uuid for v in drop_v)
        if trims is not None:
            for s in drop_s:
                trims.pop(s.uuid, None)
    return gone_s, gone_v


def cut_back(segs, gone, trims: dict) -> list[Seg]:
    """`segs` without the uuids in `gone`, each in `trims` at its new ends."""
    return [replace(s, a=tuple(trims[s.uuid][0]), b=tuple(trims[s.uuid][1]))
            if s.uuid in trims else s for s in segs
            if not s.uuid or s.uuid not in gone]


def dead_ends(segs, vias, pads, fillfn, arcs=(), tol=TOL, nubs: bool = True
              ) -> tuple[list[str], list[str], dict, list[str], list[dict]]:
    """find_dangling with trims, and then the vias it leaves with tracks on
    one layer only: where a dead branch left the real route through a via,
    the via has no second layer to join once the branch is gone. A via that
    was like that before (a test point) stays. Returns (segment uuids, via
    uuids, trims, those one-layer vias, the add_track ops that keep what
    each of them joined: `find_one_layer_vias`)."""
    trims: dict = {}
    gone_s, gone_v = find_dangling(segs, vias, pads, fillfn, arcs, tol,
                                   trims=trims, nubs=nubs)
    out_s, out_v = set(gone_s), set(gone_v)
    nets = {s.net for s in segs if s.uuid in out_s or s.uuid in trims}
    if not nets:
        return gone_s, gone_v, trims, [], []
    segs = [s for s in segs if s.net in nets]
    vias = [v for v in vias if v.net in nets]
    was = set(find_one_layer_vias(segs, vias, pads, fillfn, tol)[0])
    # an arc is no joint to find_one_layer_vias, so a via on one stays
    was |= {v.uuid for v in vias for net, ly, line, w in arcs
            if net == v.net and ly in v.layers
            and line.distance(Point(v.at)) <= (v.size + w) / 2.0 + tol}
    left, joins = find_one_layer_vias(
        cut_back(segs, out_s, trims),
        [replace(v, uuid="") if v.uuid in was else v
         for v in vias if v.uuid not in out_v], pads, fillfn, tol)
    return gone_s, gone_v, trims, left, joins


class DeadBranches(NamedTuple):
    gone: frozenset = frozenset()    # uuids that lead nowhere
    cut: dict = {}                   # uuid -> (a, b): the part in use
    spent: frozenset = frozenset()   # vias that only the branch needed


def dead_branches(pcb: Path, bg: geom.BoardGeom) -> DeadBranches:
    """The copper that only leads to a via with a nub (`_dead_end_nubs`):
    what dead_ends takes for that reason alone."""
    segs, vias = parse_items(pcb, bg.copper_layers)[:2]
    locked = {x.uuid for x in [*bg.tracks_of(), *bg.vias_of()] if x.locked}
    nets = {v.net for v in _with_nub(segs, vias)}
    segs = [replace(s, uuid="") if s.uuid in locked else s
            for s in segs if s.net in nets]
    vias = [replace(v, uuid="") if v.uuid in locked else v
            for v in vias if v.net in nets]
    pads = [PadItem(p.net, tuple(p.layers), p.center, p.poly)
            for p in bg.pads_of() if p.net in nets]
    arcs = tuple((t.net, t.layer, t.shape, t.width) for t in bg.tracks_of()
                 if t.net in nets and len(t.shape.coords) > 2)
    fills: dict = {}

    def fillfn(net, layer):
        if (net, layer) not in fills:
            fills[net, layer] = bg.zone_fill(net, layer)
        return fills[net, layer]
    s1, v1, cut1, left1, _ = dead_ends(segs, vias, pads, fillfn, arcs)
    s0, v0, cut0, left0, _ = dead_ends(segs, vias, pads, fillfn, arcs,
                                       nubs=False)
    return DeadBranches(
        frozenset({*s1, *v1} - {*s0, *v0}),
        {u: ab for u, ab in cut1.items() if u not in cut0},
        frozenset(set(left1) - set(left0)))


def trim_ops(segs, trims: dict) -> list[dict]:
    """route_edit set_point ops for find_dangling's `trims`: each moved end
    of each cut-back segment (#1531)."""
    by = {s.uuid: s for s in segs if s.uuid}
    ops = []
    for u in sorted(trims):
        a, b = trims[u]
        s = by[u]
        if tuple(a) != tuple(s.a):
            ops.append({"op": "set_point", "uuid": u, "which": "start",
                        "to": [a[0], a[1]]})
        if tuple(b) != tuple(s.b):
            ops.append({"op": "set_point", "uuid": u, "which": "end",
                        "to": [b[0], b[1]]})
    return ops


# ============================================================ pass 2: loops

def _via_canon(vias):
    """Canonical-node mapper: vias merge (layer, pos) nodes across their
    span. Finalized before segment processing, so lookups are stable."""
    parent: dict = {}

    def find(k):
        parent.setdefault(k, k)
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for v in sorted(vias, key=lambda v: (v.uuid, v.at)):
        keys = [_node(l, v.at) for l in v.layers]
        for k in keys[1:]:
            ra, rb = find(keys[0]), find(k)
            if ra != rb:
                parent[ra] = rb
    return lambda k: find(k) if k in parent else k


def _bfs_path(adj, src, dst):
    """Edge path src->dst in the (segment-only) adjacency, or None."""
    if src == dst:
        return []
    prev = {src: None}
    queue = [src]
    while queue:
        nxt = []
        for n in queue:
            for m, e in adj.get(n, ()):
                if m in prev:
                    continue
                prev[m] = (n, e)
                if m == dst:
                    path, cur = [], m
                    while prev[cur] is not None:
                        n2, e2 = prev[cur]
                        path.append(e2)
                        cur = n2
                    return path
                nxt.append(m)
        queue = nxt
    return None


def _loop_sweep(segs, canon) -> list[Seg]:
    """One sweep: the longest segment of each independent pure-track cycle.
    Cycles touching a segment already picked this sweep are deferred to the
    next fixpoint iteration."""
    parent: dict = {}

    def find(k):
        parent.setdefault(k, k)
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    adj: dict = {}
    victims: list[Seg] = []
    tainted: set[int] = set()
    for s in sorted(segs, key=lambda s: (s.uuid, s.layer, s.a, s.b)):
        ka = canon(_node(s.layer, s.a))
        kb = canon(_node(s.layer, s.b))
        ra, rb = find(ka), find(kb)
        closes = ra == rb
        if not closes:
            parent[ra] = rb
        if closes:
            path = _bfs_path(adj, ka, kb)
            if path is None:  # connected through a dropped edge only
                continue
            cycle = path + [s]
            if any(id(e) in tainted for e in cycle):
                continue
            with_uuid = [e for e in cycle if e.uuid]
            if not with_uuid:
                continue
            victim = max(with_uuid, key=lambda e: (e.length, e.uuid))
            victims.append(victim)
            tainted.add(id(victim))
            if victim is s:
                continue  # s dropped; keep it out of the adjacency
        adj.setdefault(ka, []).append((kb, s))
        adj.setdefault(kb, []).append((ka, s))
    return victims


def find_loops(segs, vias, cap=LOOP_CAP) -> tuple[list[str], int]:
    """Break pure track-segment cycles (vias merge nodes across layers; pads
    and zone fill never form edges). Returns (uuids removed, loops broken)."""
    alive = list(segs)
    canon = _via_canon(vias)
    removed: list[str] = []
    loops = 0
    for _ in range(cap):
        victims = _loop_sweep(alive, canon)
        if not victims:
            break
        ids = {id(v) for v in victims}
        alive = [s for s in alive if id(s) not in ids]
        removed += sorted(v.uuid for v in victims)
        loops += len(victims)
    return removed, loops


def loop_bridge_veto(bg: geom.BoardGeom, victims: list[Seg]
                     ) -> tuple[list[str], list[str]]:
    """Split loop victims into (removable_uuids, vetoed_uuids).

    A victim whose netconn edge is a BRIDGE (cut edge) of the net's FULL
    copper connectivity graph (tracks + vias + pads + zones) is load-bearing
    by definition - the loop model disagreed with real connectivity, so the
    removal is vetoed (T6/V13 guard; the veto can only prevent removals).
    Victims that cannot be matched to a netconn edge are vetoed too (never
    remove what cannot be verified)."""
    removable: list[str] = []
    vetoed: list[str] = []
    by_net: dict[str, list[Seg]] = {}
    for s in victims:
        by_net.setdefault(s.net, []).append(s)
    for net in sorted(by_net):
        g = netconn.build(bg, net, include_zones=True)
        bridges = netconn.bridge_tracks(g)
        tracks = bg.tracks_of(net)

        def edge_of(s: Seg):
            for i, t in enumerate(tracks):
                if t.layer != s.layer or len(t.shape.coords) != 2:
                    continue
                c0 = t.shape.coords[0]
                c1 = t.shape.coords[-1]
                if ((math.dist(c0, s.a) <= 1e-3 and math.dist(c1, s.b) <= 1e-3)
                        or (math.dist(c0, s.b) <= 1e-3
                            and math.dist(c1, s.a) <= 1e-3)):
                    return i
            return None

        for s in by_net[net]:
            eid = edge_of(s)
            if eid is None or eid in bridges:
                vetoed.append(s.uuid)
            else:
                removable.append(s.uuid)
    return sorted(removable), sorted(vetoed)


# ============================================================ pass 3: snap

class PairRules:
    """A .kicad_dru's clearance rules that do not hold everywhere: a part's
    package rating, a high-voltage net's gap, a layer's floor. Each is asked
    for the two items at hand (route_critical.dru_rule_holds). As in KiCad
    the last rule in the file that holds decides, so a later rule may waive
    an earlier one; where it can't be told whether a rule holds, the largest
    of it and the ones before it counts. Taken board-wide, one
    capacitor's 0.5 mm rating made nearly every track on a 0.15 mm board
    count as too close, so nothing could be straightened."""

    def __init__(self, rows, items, pcb: Path):
        # clearance and physical_clearance apart: one never waives the other
        self.rows = [[], []]     # (mm, layer, tree, largest mm so far)
        for mm, on, tree, physical in rows:
            kind = self.rows[physical]
            kind.append((mm, on, tree, max([mm, *(r[3] for r in kind[-1:])])))
        self.most = max((k[-1][3] for k in self.rows if k), default=0.0)
        self._items = {id(it.poly): it for it in items}
        self._pcb, self._parts, self._courts = pcb, None, {}
        self._plans: dict = {}

    def need(self, route, net: str, geom_, layer: str, least: float) -> float:
        """The clearance the rules ask between `route` (a geom.Track) and the
        copper `geom_` of `net` on `layer`, where it is above `least`."""
        import route_critical as rc  # noqa: PLC0415 - heavy, lazy
        it, ask = self._items.get(id(geom_)), least
        for kind in self._asked(route, net, it, layer):
            for mm, here, tree, most, holds in kind:
                if most <= ask:
                    break
                if holds is None:
                    it = it or _piece(net, layer, geom_)
                    holds = rc.dru_rule_holds(tree, route, it, self._scope)
                if holds is not False:
                    ask = max(ask, mm)
                if holds and here:
                    break
        return ask

    def _asked(self, route, net: str, it, layer: str) -> list:
        """The rules to ask of a pair, last in the file first, as (mm, layer
        fits, tree, largest mm so far, holds). `holds` is True where the two
        nets and the kinds of item settle it, None where it takes the copper's
        place too; a rule they rule out is left out. Kept per pair of nets: a
        big board asks the same few rules millions of times."""
        import route_critical as rc  # noqa: PLC0415 - heavy, lazy
        it = it or _piece(net, layer, None)
        key = (route.net, it.net, type(it), layer)
        if key not in self._plans:
            self._plans[key] = [
                [(mm, here, tree, most, holds)
                 for mm, on, tree, most in reversed(kind)
                 if (here := _layer_ok(on, layer)) is not False
                 and (holds := rc.dru_rule_holds(tree, route, it, _placeless))
                 is not False]
                for kind in self.rows]
        return self._plans[key]

    def _named(self, sel: str) -> list:
        """[(courtyards, sure)] of the parts a footprint selector may name; a
        courtyard is None where it can't be read."""
        import placelib  # noqa: PLC0415 - heavy, lazy
        import route_critical as rc  # noqa: PLC0415 - heavy, lazy
        from shapely import affinity  # noqa: PLC0415
        if self._parts is None:
            m = placelib.PlaceModel(self._pcb)
            self._parts = {**m.footprints, **dict.fromkeys(m.dup_refs)}
        out = []
        for ref, fp in self._parts.items():
            hit = rc.dru_selector_matches(sel, ref, fp.fpid if fp else None)
            if hit is False:
                continue
            out.append(([None] if fp is None else [
                None if bad else affinity.translate(affinity.rotate(
                    g, -fp.angle, origin=(0, 0)), *fp.pos)
                for g, bad in zip(fp.courtyard_exact, fp.courtyard_unreadable)
                if bad or g is not None], hit is True))
        return out

    def _scope(self, fn: str, sel: str, item):
        """A footprint test for one item: True, False or None (can't tell).
        A test of one side's courtyard is read as either side's: stricter."""
        import route_critical as rc  # noqa: PLC0415 - heavy, lazy
        if fn == "member":
            if not isinstance(item, geom.Pad):
                return False      # a drill or a via is asked as its own item
            fp = None
            if ":" in sel:
                self._named(sel)
                fp = self._parts.get(item.ref)
            return rc.dru_selector_matches(sel, item.ref,
                                           fp.fpid if fp else None)
        if sel in ("A", "B"):
            return False
        # kept on the item, which is asked about again for each piece near it
        seen = item.__dict__.setdefault("_in_courts", {})
        key = (self, fn, sel)
        if key not in seen:
            seen[key] = self._in_court(fn, sel, item)
        return seen[key]

    def _in_court(self, fn: str, sel: str, item):
        """Whether an item meets a courtyard of the parts `sel` names."""
        if sel not in self._courts:
            self._courts[sel] = self._named(sel)
        out = False
        for courts, sure in self._courts[sel]:
            for g in courts:
                if g is None or g.intersects(item.poly):
                    if sure and g is not None and fn == "court":
                        return True
                    out = None
        return out


def _placeless(fn: str, sel: str, item) -> bool | None:
    """PairRules._scope without the item's place or part: only what its kind
    settles, else None (can't tell yet)."""
    if fn == "member" and not isinstance(item, geom.Pad):
        return False
    return False if fn != "member" and sel in ("A", "B") else None


def _layer_ok(rule_layer: str | None, layer: str) -> bool | None:
    """Whether a .kicad_dru (layer ...) clause takes in a copper layer; None
    for a wildcard, which isn't read."""
    if not rule_layer:
        return True
    outer = layer in ("F.Cu", "B.Cu")
    if "*" in rule_layer or "?" in rule_layer:
        return None
    return {"outer": outer, "inner": not outer}.get(
        rule_layer, rule_layer == layer)


def _piece(net, layer, poly) -> geom.Track:
    """A track known by its copper alone."""
    t = geom.Track(net, layer, 0.0, None)
    t.__dict__["poly"] = poly     # a cached_property: filled in, not drawn
    return t


@dataclass
class SnapEnv:
    """What a snapped leg must clear. obstacles: layer -> [(net, geom, uuid)]
    of every track, via, pad and drill on that layer (zone fill excluded:
    the refill moves it; a drill's uuid is DRILL). clearance: net -> netclass/DRU clearance; floor: the
    board minimum any pair keeps; edge: copper-to-edge rule (None = no
    outline check); keepouts: [(layers, polygon)] areas tracks may not enter.
    hard / hard_floor: the clearance KiCad's DRC actually enforces, when the
    .kicad_dru has a clearance rule for every pair (hard_floor = the largest
    of them) - a custom rule overrides
    the netclass value, so a board can pass DRC with gaps under its netclass
    clearance (None: DRC enforces the netclass model, same as clr).
    hole: the board's min_hole_clearance, kept from every foreign drill in
    both models.
    rules: the .kicad_dru clearance rules with a condition or a layer, asked
    pair by pair and kept in both models.
    """
    obstacles: dict
    clearance: dict
    floor: float
    edge: float | None = None
    outline: object = None
    keepouts: tuple = ()
    hard: dict | None = None
    hard_floor: float = 0.0
    hole: float = KICAD_HOLE_CLEARANCE
    rules: PairRules | None = None

    def clr(self, a: str, b: str) -> float:
        return max(self.floor, self.clearance.get(a, 0.0),
                   self.clearance.get(b, 0.0))

    def clr_hard(self, a: str, b: str) -> float:
        if self.hard is None:
            return self.clr(a, b)
        return max(self.hard_floor, self.hard.get(a, 0.0),
                   self.hard.get(b, 0.0))


def snap_paths(a, b) -> list[tuple[str, list[tuple[float, float]]]]:
    """The 0/90 + 45 routes from a to b as [(name, interior points)]: the
    two one-bend doglegs (diagonal-first, axis-first), then the two Z routes
    that put the bend run in the middle (axis_z: axis-45-axis, diagonal_z:
    45-axis-45). A Z swings half as far off the a-b line as a dogleg, so it
    fits a gap a dogleg does not, at the cost of one more leg."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    m = min(abs(dx), abs(dy))
    d = (math.copysign(m, dx), math.copysign(m, dy))   # the 45 run
    r = (dx - d[0], dy - d[1])                         # the 0/90 run

    def at(*steps):
        x, y = a
        out = []
        for sx, sy in steps:
            x, y = x + sx, y + sy
            out.append((round(x, 6), round(y, 6)))
        return out

    hd, hr = (d[0] / 2, d[1] / 2), (r[0] / 2, r[1] / 2)
    return [("diagonal_first", at(d)), ("axis_first", at(r)),
            ("axis_z", at(hr, d)), ("diagonal_z", at(hd, r))]


def _tee_joints(s: Seg, segs, vias, pads, arcs, tol=TOL) -> list:
    """Where same-net copper joins s away from both end caps, ordered from a
    to b ([] when nothing does). KiCad joins two items when an anchor of one
    lies inside the other's copper: track and arc ends, via centres, pad
    centres. So a joint is such an anchor within half-width + tol of s's
    centreline and more than half-width from both ends; the snapped legs bend
    through it. Copper that only overlaps s, with no anchor on it, is not
    joined through s and does not stop the snap."""
    half = s.width / 2.0
    reach = half + tol
    cands: list = []
    for o in segs:
        if o is not s and o.net == s.net and o.layer == s.layer:
            cands += [o.a, o.b]
    for net, layer, aline, _aw in arcs:
        if net == s.net and layer == s.layer:
            cands += [aline.coords[0], aline.coords[-1]]
    cands += [v.at for v in vias if v.net == s.net and s.layer in v.layers]
    cands += [pd.center for pd in pads
              if pd.net == s.net and s.layer in pd.layers]
    joints = {}
    for p in cands:
        p = (float(p[0]), float(p[1]))
        if _pt_seg_dist(p, s.a, s.b) <= reach \
                and min(math.dist(p, s.a), math.dist(p, s.b)) > half:
            joints[crs._key(p)] = p
    return sorted(joints.values(), key=lambda p: math.dist(s.a, p))


def _path_margin(s: Seg, pts, env: SnapEnv, trees: dict, added: list,
                 gone: set) -> tuple[float, str, float, dict]:
    """(spare clearance of the route s.a -> pts -> s.b in mm against the
    netclass/DRU model, what limits it, spare against what DRC enforces,
    the netclass spare per foreign net). A negative spare breaks that rule;
    -inf means the route leaves the board or enters a keepout. A drill
    keeps max(rule, hole clearance). The per-net map keys the board edge as
    EDGE. `gone`: uuids of tracks already replaced this run."""
    legs = LineString([s.a, *pts, s.b])
    half = s.width / 2.0
    worst, why, hard = math.inf, "", math.inf
    per: dict[str, float] = {}
    if env.outline is not None and env.edge is not None:
        if not env.outline.covers(legs):
            return -math.inf, "board edge", -math.inf, {EDGE: -math.inf}
        worst = hard = env.outline.boundary.distance(legs) - (
            half + env.edge + SNAP_MARGIN)
        why = "board edge"
        per[EDGE] = worst
    copper = legs.buffer(half + SNAP_MARGIN) if env.keepouts else legs
    for layers, poly in env.keepouts:
        if s.layer in layers and poly.intersects(copper):
            return -math.inf, "keepout", -math.inf, {EDGE: -math.inf}
    tree, items = trees.get(s.layer, (None, []))
    rules = env.rules
    route = geom.Track(s.net, s.layer, s.width, legs) if rules else None
    reach = half + max([env.floor, env.hole, rules.most if rules else 0.0]
                       + list(env.clearance.values())) \
        + SNAP_MARGIN + SNAP_PROBE
    near = tree.query(legs.buffer(reach)) if tree is not None else ()
    cands = [items[i] for i in near if items[i][2] not in gone]
    cands += [(net, g, "") for layer, net, g in added if layer == s.layer]
    for net, geom_, uid in cands:
        if net == s.net:
            continue
        dist = geom_.distance(legs) - half - SNAP_MARGIN
        hole = env.hole if uid == DRILL else 0.0
        clr, enforced = env.clr(s.net, net), env.clr_hard(s.net, net)
        if rules:
            asked = rules.need(route, net, geom_, s.layer, min(clr, enforced))
            clr, enforced = max(clr, asked), max(enforced, asked)
        gap = dist - max(clr, hole)
        name = net or "<no net>"
        if gap < worst:
            worst, why = gap, name
        per[name] = min(per.get(name, math.inf), gap)
        hard = min(hard, dist - max(enforced, hole))
    return worst, why, hard, per


EDGE = "<board edge>"


def _legal(m: float, hard: float, per: dict, before: dict) -> bool:
    """A route is legal when it keeps the full netclass/DRU clearance, or -
    where the router already left the copper it replaces closer than that -
    when it still keeps what DRC enforces and comes no closer to EACH
    foreign net (and the edge) under the netclass than the replaced copper
    did. `per` / `before`: _path_margin's per-net spares of the route and of
    the replaced copper; a net absent from `before` was out of reach."""
    if m >= 0:
        return True
    if hard < 0:
        return False
    return all(g >= 0 or g >= before.get(k, 0.0) - 1e-6
               for k, g in per.items())


def _chain(a, pts, b) -> list:
    """a, pts..., b without zero-length steps."""
    out = [tuple(a)]
    for p in [*pts, tuple(b)]:
        if math.dist(out[-1], p) > 1e-6:
            out.append(tuple(p))
    return out


def find_snaps(segs, vias, pads, arcs, env: SnapEnv,
               skip_nets=frozenset(), cap: int = 5, dejog: bool = False,
               fillfn=None
               ) -> tuple[list[dict], list[dict], list[dict], int, int]:
    """Plans for off-angle segments -> (ops, snaps, left, jogs_merged,
    splits_joined).

    Each off-angle segment (cut at its tee joints, if any) gets the legal
    route that makes the fewest needless jogs, then has the most spare
    clearance - a dogleg when one fits, else a Z. Sweeps until no blocked
    segment frees up (a foreign segment replaced in one sweep no longer
    blocks in the next), cap sweeps. Then every needless jog that has a
    snapped leg in it is merged: its three segments become one dogleg (or
    one straight) between the outer ends when that is legal and leaves the
    net with fewer jogs; with `dejog`, every needless jog on a net not in
    `skip_nets` is, snapped leg or not, and the pieces of a straight trace
    are joined on every net (_join_splits). `fillfn(net, layer)` is the
    net's own poured copper there, which a snap, a merge or a join has to
    go on touching. The ops are the difference between the board and the final
    copper: removes for replaced segments, add_track for legs."""
    from shapely.strtree import STRtree  # noqa: PLC0415
    trees = {}
    for layer, items in env.obstacles.items():
        items = list(items)
        trees[layer] = (STRtree([g for _n, g, _u in items]) if items
                        else None, items)
    added: list[tuple] = []   # (layer, net, copper) of accepted legs
    gone: set[str] = set()    # uuids replaced so far
    snaps: list[dict] = []
    left: dict[str, dict] = {}
    todo = []
    anchors: dict[tuple, list] = {}
    for v in vias:
        for layer in v.layers:
            anchors.setdefault((v.net, layer), []).append(
                Point(v.at).buffer(v.size / 2.0))
    for pd in pads:
        for layer in pd.layers:
            anchors.setdefault((pd.net, layer), []).append(pd.poly)
    for net, layer, aline, _aw in arcs:      # a joint an arc shares is taken
        for e in (aline.coords[0], aline.coords[-1]):
            anchors.setdefault((net, layer), []).append(
                Point(e[0], e[1]).buffer(1e-3))
    lines: dict[tuple, list] = {}
    for s in segs:
        lines.setdefault((s.net, s.layer), []).append(s)
    # what the checker calls off-angle: not a bend drawn as short chords
    off = {id(group[n]) for key, group in lines.items()
           for n in crs.off_grid([(s.a, s.b, s.width, s.uuid) for s in group],
                                 anchors.get(key, []))}
    for s in sorted(segs, key=lambda s: (s.uuid, s.layer, s.a, s.b)):
        if not s.uuid or id(s) not in off:
            continue
        item = {"uuid": s.uuid, "net": s.net, "layer": s.layer,
                "pos": _r4(((s.a[0] + s.b[0]) / 2, (s.a[1] + s.b[1]) / 2))}
        if s.net in skip_nets:
            left[s.uuid] = {**item, "reason": "kept_net"}
        else:
            stops = [s.a, *_tee_joints(s, segs, vias, pads, arcs), s.b]
            todo.append((s, item, list(zip(stops, stops[1:]))))
    # live copper per (net, layer): {id: (a, b, width, id)}; ids are the
    # board uuid (or id() for a uuid-less track) and "<uuid>:<n>" for legs
    live: dict[tuple, dict] = {}
    for s in segs:
        k = s.uuid or id(s)
        live.setdefault((s.net, s.layer), {})[k] = (s.a, s.b, s.width, k)
    board = {s.uuid for s in segs if s.uuid}
    legs: dict[str, tuple] = {}    # leg id -> (net, layer)
    was: dict = {}    # joined track id -> the joints it has swallowed

    def pours(net, layer) -> list:
        g = fillfn(net, layer) if fillfn else None
        return [] if g is None else [p for p in getattr(g, "geoms", [g])
                                     if not p.is_empty]

    def jogs_made(s: Seg, path) -> int:
        """Needless jogs the legs of `path` form with the tracks at its ends."""
        ends = {crs._key(path[0]), crs._key(path[-1])}
        local = [t for k, t in live.get((s.net, s.layer), {}).items()
                 if k != s.uuid and (crs._key(t[0]) in ends
                                     or crs._key(t[1]) in ends)]
        local += [(p, q, s.width, f"leg{i}")
                  for i, (p, q) in enumerate(zip(path, path[1:]))]
        return len(crs.find_jogs(local, anchors.get((s.net, s.layer), [])))

    def best_route(s: Seg, a, b):
        """(name, path, spare) of the best legal route a -> b, or (None,
        limiting item, None)."""
        piece = Seg(s.uuid, s.net, s.layer, s.width, a, b)
        if not crs.off_angle(a, b):
            return "kept", [tuple(a), tuple(b)], math.inf
        limit = ""
        before = _path_margin(piece, [], env, trees, added, gone)[3]
        routes = snap_paths(a, b)
        for tier in (routes[:2], routes[2:]):
            best = None
            for name, pts in tier:
                m, why, hard, per = _path_margin(piece, pts, env, trees,
                                                 added, gone)
                if not _legal(m, hard, per, before):
                    limit = limit or why
                    continue
                path = _chain(a, pts, b)
                if not _pours_kept(LineString([a, b]), LineString(path),
                                   s.width / 2.0, pours(s.net, s.layer)):
                    limit = limit or "its own pour"
                    continue
                rank = (-jogs_made(s, path), m)
                if best is None or rank > best[0]:
                    best = (rank, name, path)
            if best is not None:
                return best[1], best[2], best[0][1]
        return None, limit, None

    def put(key, base: str, path, width) -> None:
        cur = live.setdefault(key, {})
        for p, q in zip(path, path[1:]):
            lid = f"{base}:{len(legs) + 1}"
            legs[lid] = key
            cur[lid] = (p, q, width, lid)
        added.append((key[1], key[0], LineString(path).buffer(
            width / 2.0, quad_segs=8)))

    for _ in range(cap):
        progress = False
        for s, item, pieces in todo:
            if s.uuid in gone:
                continue
            routes, limit = [], ""
            for a, b in pieces:
                name, path, spare = best_route(s, a, b)
                if name is None:
                    limit = path
                    break
                routes.append((name, path, spare))
            if len(routes) < len(pieces):
                left[s.uuid] = {**item, "reason": "blocked", "by": limit}
                continue
            left.pop(s.uuid, None)
            gone.add(s.uuid)
            progress = True
            key = (s.net, s.layer)
            live[key].pop(s.uuid, None)
            for _name, path, _spare in routes:
                put(key, s.uuid, path, s.width)
            spare = min(r[2] for r in routes)
            snaps.append({
                **item, "bend": "+".join(r[0] for r in routes),
                "path": [_r4(p) for r in routes for p in r[1][:-1]]
                + [_r4(s.b)],
                "spare_mm": round(spare, 4) if math.isfinite(spare)
                else None})
        if not progress:
            break
    every = (sorted((k for k in live if k[0] not in skip_nets), key=str)
             if dejog else None)

    def join() -> int:
        return sum(_join_splits(live, key, legs, board, gone,
                                anchors.get(key, []), vias, pads, arcs, put,
                                pours(*key), was)
                   for key in sorted(live, key=str)) if dejog else 0

    joined = join()       # first, so a slide sees whole runs
    merged = 0
    while True:
        n = _merge_jogs(live, legs, board, gone, anchors, env, trees,
                        added, vias, pads, arcs, put, keys=every,
                        pours=pours)
        if dejog:
            n += _pull_runs(live, legs, board, gone, anchors, env, trees,
                            added, vias, pads, arcs, put, every, pours)
        joined += join()
        merged += n
        # A net straightened late in the round may have been what blocked one
        # tried before it. Every merge leaves its net with fewer jogs and a
        # join adds none, so this ends.
        if not n or not dejog:
            break
    ops = [{"op": "remove", "uuid": u} for u in sorted(gone & board)]
    for (net, layer), cur in sorted(live.items(), key=lambda kv: kv[0]):
        for lid in sorted(k for k in cur if k in legs):
            a, b, w, _k = cur[lid]
            ops.append({"op": "add_track", "start": _r6(a), "end": _r6(b),
                        "width": round(w, 6), "layer": layer, "net": net})
    return (ops, snaps, sorted(left.values(), key=lambda x: x["uuid"]),
            merged, joined)


def _merge_jogs(live, legs, board, gone, anchors, env, trees, added,
                vias, pads, arcs, put, cap: int = 50, keys=None,
                pours=lambda _net, _layer: []) -> int:
    """Merge the needless jogs (check_route_style.find_jogs) that have a
    snapped leg in them, or every one on the (net, layer) `keys` when
    given (--dejog): s1-s2-s3 through two bare joints becomes one route
    from s1's far end to s3's far end - straight when that is on the grid,
    else a dogleg or a slide - when every piece it replaces is the same
    width, no other track is left behind, the route is legal, and the net
    ends with fewer jogs. The route that leaves the fewest jogs wins, then
    the fewest pieces, then the most spare clearance. Returns how many
    merged."""
    merged = 0
    every = keys is not None
    if keys is None:
        keys = sorted({k for k in legs.values()}, key=str)
    for key in keys:
        net, layer = key
        anch = anchors.get(key, [])
        fills = pours(net, layer)
        # a merge takes out at least one segment, so a net's own length
        # bounds the merges --dejog can make on it
        for _ in range(max(cap, len(live[key])) if every else cap):
            cur = live[key]
            vals = list(cur.values())
            jogs = crs.find_jogs(vals, anch)
            done = False
            for _pos, _side, mid in jogs:
                best = None
                for ids, old, new in _jog_routes(cur, mid, legs, board,
                                                 anch, every):
                    if not _joins_kept(cur, ids, old, new, net, layer, vias,
                                       pads, arcs, fills):
                        continue
                    w = cur[mid][2]
                    pseudo = Seg("", net, layer, w, old[0], old[-1])
                    before = _path_margin(pseudo, old[1:-1], env, trees,
                                          added, gone)[3]
                    m, _why, hard, per = _path_margin(
                        pseudo, new[1:-1], env, trees, added, gone)
                    if not _legal(m, hard, per, before):
                        continue
                    trial = [t for k, t in cur.items() if k not in ids]
                    trial += [(p, q, w, f"t{i}")
                              for i, (p, q) in enumerate(zip(new, new[1:]))]
                    n = len(crs.find_jogs(trial, anch))
                    rank = (n, len(trial), -m)
                    if n < len(jogs) and (best is None or rank < best[0]):
                        best = (rank, new, ids, w)
                if best is None:
                    continue
                _rank, path, ids, w = best
                for k in ids:
                    del cur[k]
                    if k in board:
                        gone.add(k)
                base = next((str(k).split(":")[0] for k in ids
                             if k in legs), str(mid))
                put(key, base, path, w)
                merged += 1
                done = True
                break
            if not done:
                break
    return merged


def _pull_runs(live, legs, board, gone, anchors, env, trees, added,
               vias, pads, arcs, put, keys, pours) -> int:
    """--dejog, after the single merges: a staircase of many small steps,
    where taking out any one of them runs into the next track. For every two
    pieces of one bare run (`_runs`), replace all that lies between them with
    the shortest legal route (`_run_routes`), the longest stretch first. Same
    rules as a merge: one width, nothing left behind, legal, fewer jogs.
    Returns how many jogs went."""
    fewer = 0
    for key in keys:
        net, layer = key
        anch, fills = anchors.get(key, []), pours(net, layer)
        stuck: set = set()        # runs with nothing left to take out
        while True:
            cur = live[key]
            n0 = len(crs.find_jogs(list(cur.values()), anch))
            if not n0:
                break
            hit = None
            for ids, pts in _runs(cur, legs, board, anch):
                if len(ids) < 3 or ids in stuck:
                    continue
                w = cur[ids[0]][2]
                for i, j, new in _run_routes(pts):
                    old, sub = pts[i:j + 1], ids[i:j]
                    pseudo = Seg("", net, layer, w, old[0], old[-1])
                    m, _why, hard, per = _path_margin(
                        pseudo, new[1:-1], env, trees, added, gone)
                    if m < 0 and (hard < 0 or not _legal(
                            m, hard, per, _path_margin(
                                pseudo, old[1:-1], env, trees, added,
                                gone)[3])):
                        continue
                    trial = [t for k, t in cur.items() if k not in sub]
                    trial += [(p, q, w, f"t{x}")
                              for x, (p, q) in enumerate(zip(new, new[1:]))]
                    n = len(crs.find_jogs(trial, anch))
                    if n < n0 and _joins_kept(cur, sub, old, new, net, layer,
                                              vias, pads, arcs, fills):
                        hit = (sub, new, w, n0 - n)
                        break
                if hit:
                    break
                stuck.add(ids)
            if not hit:
                break
            sub, new, w, less = hit
            for k in sub:
                del cur[k]
                if k in board:
                    gone.add(k)
            put(key, next((str(k).split(":")[0] for k in sub if k in legs),
                          str(sub[0])), new, w)
            fewer += less
    return fewer


def _runs(cur, legs, board, anch) -> list[tuple]:
    """The bare runs of one net on one layer: [(ids in order, their points)]
    of tracks this run may touch, joined end to end with nothing else at the
    joints, all of one width."""
    ends: dict = {}
    for k, t in cur.items():
        for e in {crs._key(t[0]), crs._key(t[1])}:
            ends.setdefault(e, []).append(k)

    def on(k, joint):
        """The next track past `joint`, or None where the run ends."""
        ks = ends[joint]
        if len(ks) != 2 or any(g.covers(Point(joint)) for g in anch):
            return None
        o = ks[0] if ks[1] == k else ks[1]
        same = round(cur[o][2], 4) == round(cur[k][2], 4)
        return o if same and (o in legs or o in board) else None

    out, seen = [], set()
    for k in sorted(cur, key=str):
        if k in seen or not (k in legs or k in board):
            continue
        ids, pts = [k], [cur[k][0], cur[k][1]]
        for _side in range(2):
            while (o := on(ids[-1], crs._key(pts[-1]))) and o not in ids:
                pts.append(_far_end(cur, o, crs._key(pts[-1])))
                ids.append(o)
            ids.reverse()
            pts.reverse()
        seen |= set(ids)
        out.append((tuple(ids), pts))
    return out


def _run_routes(pts):
    """Shorter routes along the run `pts`, the most pieces saved first:
    (i, j, new points) replaces pts[i..j]. Between two corners: straight, or
    the four `snap_paths`. Between two pieces that keep their line: to where
    the lines meet, or by one 45 step at either end or the middle of their
    overlap when they run side by side. None may leave the old line by more
    than PULL_MM."""
    n = len(pts)
    found = []
    for i in range(n - 2):
        for j in range(i + 2, n):
            a, b, old = pts[i], pts[j], j - i
            ways = ([[]] if _on_heading(a, b)
                    else [p for _name, p in snap_paths(a, b)])
            x = _meet(a, pts[i + 1], pts[j - 1], b)
            if x is not None:
                ways.append([x])
            else:
                ways += _side_step(a, pts[i + 1], pts[j - 1], b)
            was = LineString(pts[i:j + 1])
            for way in ways:
                new = _chain(a, way, b)
                if len(new) < 2:
                    continue        # the run comes back to where it began
                line = LineString(new)
                if len(new) - 1 < old and line.length <= was.length + 0.1 \
                        and line.hausdorff_distance(was) <= PULL_MM:
                    found.append((len(new) - 1 - old, i, j, new))
    found.sort(key=lambda f: f[0])
    return [f[1:] for f in found]


def _side_step(a, a2, b1, b) -> list:
    """Two pieces a->a2 and b1->b with one heading, side by side: the ways to
    cross from the first line to the second by a single 45 step."""
    h = crs._heading(a, a2)
    if not crs._same_heading(h, crs._heading(b1, b)):
        return []
    ux, uy = math.cos(math.radians(h)), math.sin(math.radians(h))
    k = max(abs(ux), abs(uy))
    if k > 0.99:
        ux, uy = round(ux), round(uy)
    dx, dy = b[0] - a[0], b[1] - a[1]
    along, side = dx * ux + dy * uy, dy * ux - dx * uy
    room = along - abs(side)
    if room < 0 or abs(side) < TOL:
        return []
    out = []
    for f in (0.1, 0.25, 0.5, 0.75, 0.9):
        t = room * f
        p = (round(a[0] + ux * t, 6), round(a[1] + uy * t, 6))
        t = room * (1 - f)
        out.append([p, (round(b[0] - ux * t, 6), round(b[1] - uy * t, 6))])
    return out


def _join_splits(live, key, legs, board, gone, anch, vias, pads, arcs, put,
                 fills=(), was=None) -> int:
    """Turn two pieces of one straight trace into one track, wherever the
    joint between them is bare, they are as wide as each other and the joint
    lies on the line between their far ends. The copper stays where it is, so
    this needs no clearance check and holds for a diff pair or a matched net
    too. For that every joint swallowed on the way has to lie on the final
    line, not just the last one: a curve cut fine enough looks straight at
    each joint. `was` carries those joints from one call to the next.
    Returns how many joints went."""
    net, layer = key
    was = {} if was is None else was
    joined = 0
    kept: set = set()         # joints that have to stay
    while True:
        cur = live[key]
        ends: dict = {}
        for k, t in cur.items():
            for e in {crs._key(t[0]), crs._key(t[1])}:
                ends.setdefault(e, []).append(k)
        for pos, _why, _uuid in crs.find_splits(list(cur.values()), anch)[0]:
            if pos in kept:
                continue
            ids = tuple(ends[pos])
            old = [_far_end(cur, ids[0], pos), _joint(cur, ids[0], pos),
                   _far_end(cur, ids[1], pos)]
            new = [old[0], old[2]]
            past = [*was.get(ids[0], ()), old[1], *was.get(ids[1], ())]
            line = LineString(new)
            if (not all(k in legs or k in board for k in ids)
                    or any(line.distance(Point(j)) > 1e-3 for j in past)
                    or not _joins_kept(cur, ids, old, new, net, layer, vias,
                                       pads, arcs, fills)):
                kept.add(pos)
                continue
            w = cur[ids[0]][2]
            for k in ids:
                del cur[k]
                if k in board:
                    gone.add(k)
            base = next((str(k).split(":")[0] for k in ids if k in legs),
                        str(ids[0]))
            put(key, base, new, w)
            was[f"{base}:{len(legs)}"] = past
            joined += 1
            break
        else:
            return joined


def _joint(cur, sid, joint) -> tuple:
    a, b = cur[sid][:2]
    return a if crs._key(a) == joint else b


def _far_end(cur, sid, joint) -> tuple:
    a, b = cur[sid][:2]
    return b if crs._key(a) == joint else a


def _jog_routes(cur, mid, legs, board, anch, every) -> list[tuple]:
    """Routes without the jog s1-s2-s3 (s2 = `mid`): [(ids it replaces, the
    old points, the new points)]. Two kinds:
      * end to end: s1's far end to s3's, straight or as a dogleg;
      * a slide (--dejog): s1 moves sideways onto s3's line, and the track
        s0 before it is cut or grown to where it meets that line (or the
        same from the other end). Both runs keep their heading, so nothing
        but the small sidestep goes.
    Every track replaced is one this run may touch and as wide as s2."""
    ends: dict = {}
    for k, t in cur.items():
        for e in {crs._key(t[0]), crs._key(t[1])}:
            ends.setdefault(e, []).append(k)
    a, b, w, _ = cur[mid]
    ka, kb = crs._key(a), crs._key(b)
    i1 = next(k for k in ends[ka] if k != mid)
    i3 = next(k for k in ends[kb] if k != mid)
    trio = (i1, mid, i3)

    def ours(ids) -> bool:
        return (all(k in legs or k in board for k in ids)
                and len({round(cur[k][2], 4) for k in ids}) == 1)

    if not (every or any(k in legs for k in trio)) or not ours(trio):
        return []
    p0, p3 = _far_end(cur, i1, ka), _far_end(cur, i3, kb)
    routes = [(trio, [p0, a, b, p3], _chain(p0, pts, p3))
              for _name, pts in ([("straight", [])]
                                 if _on_heading(p0, p3)
                                 else snap_paths(p0, p3)[:2])]
    if not every:
        return routes
    for near, far, j1, j2, p, q in ((i1, i3, a, b, p0, p3),
                                    (i3, i1, b, a, p3, p0)):
        # slide `near` onto the line of `far` (it runs j2 -> q)
        kp = crs._key(p)
        if len(ends[kp]) != 2 or any(g.covers(Point(kp)) for g in anch):
            continue
        i0 = next(k for k in ends[kp] if k != near)
        ids = (i0, near, mid, far)
        if len(set(ids)) != 4 or not ours(ids):
            continue
        o = _far_end(cur, i0, kp)
        x = _meet(o, p, j2, q)
        if x is not None:
            routes.append((ids, [o, p, j1, j2, q], _chain(o, [x], q)))
    return routes


def _on_heading(a, b) -> bool:
    """Whether a-b is a true 0/45/90 line, to TOL at its far end. Stricter
    than off_angle, whose 1 degree lets a 12 mm run drift 0.2 mm: a merge
    may not trade a jog for a slanted track."""
    dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
    return min(dx, dy, abs(dx - dy) / math.sqrt(2)) <= TOL


def _meet(o, p, j, q):
    """Where the line o->p meets the line j->q, or None when they run
    parallel or either run would have to turn back to get there."""
    d, e = (p[0] - o[0], p[1] - o[1]), (q[0] - j[0], q[1] - j[1])
    cross = d[0] * e[1] - d[1] * e[0]
    if abs(cross) < 0.5 * math.hypot(*d) * math.hypot(*e):
        return None               # parallel (45 degrees gives 0.707)
    t = ((j[0] - o[0]) * e[1] - (j[1] - o[1]) * e[0]) / cross
    x = (round(o[0] + t * d[0], 6), round(o[1] + t * d[1], 6))
    if t < 0 or (q[0] - x[0]) * e[0] + (q[1] - x[1]) * e[1] < 0:
        return None
    return x


def _pours_kept(was, now, half, fills) -> bool:
    """Whether every pour in `fills` that a track along `was` touches is
    still touched by one as wide along `now`."""
    return not any(was.distance(g) <= half
                   and now.distance(g) > max(half - 1e-3, was.distance(g))
                   for g in fills)


def _joins_kept(cur, ids, old, new, net, layer, vias, pads, arcs,
                fills=()) -> bool:
    """Whether all own-net copper joined to the tracks `ids` (along the
    points `old`) is still joined once they run along `new`. KiCad joins two
    items when an anchor of one (track and arc ends, via and pad centres)
    lies in the other's copper, so both ways count: an anchor on the old
    copper may end up no further off the new centreline, and a joint of the
    old tracks that lies on another track may not go away. A pour (`fills`)
    joins a track wherever their copper meets, anchor or not, and may be fed
    by nothing else, so each one the old tracks touch stays touched."""
    half = cur[ids[0]][2] / 2.0
    others = [(LineString([t[0], t[1]]), t[2] / 2.0)
              for k, t in cur.items() if k not in ids]
    others += [(aline, aw / 2.0) for n, ly, aline, aw in arcs
               if n == net and ly == layer]
    marks = [e for line, _h in others
             for e in (line.coords[0], line.coords[-1])]
    marks += [v.at for v in vias if v.net == net and layer in v.layers]
    marks += [pd.center for pd in pads if pd.net == net and layer in pd.layers]
    was, now = LineString(old), LineString(new)
    if not _pours_kept(was, now, half, fills):
        return False
    for e in marks:
        d = was.distance(Point(e))
        if d <= half + TOL and now.distance(Point(e)) > max(1e-3, d):
            return False
    ends = [Point(old[0]), Point(old[-1])]
    return not any(line.distance(Point(j)) <= h
                   and all(line.distance(e) > h for e in ends)
                   for j in old[1:-1] for line, h in others)


def _snap_legs(ops):
    """(layer, net, copper) of every add_track in a snap op list."""
    return [(op["layer"], op["net"],
             LineString([op["start"], op["end"]]).buffer(op["width"] / 2.0,
                                                         quad_segs=8))
            for op in ops if op["op"] == "add_track"]


def _rules_clearance(pcb: Path, nets, *, scoped: bool = True,
                     paired: bool = False
                     ) -> tuple[dict, float, float, dict | None, float,
                                float]:
    """(per-net clearance, board floor, copper-to-edge, hard per-net, hard
    floor, hole clearance) from the .kicad_pro netclasses and the .kicad_dru
    beside the board. hard is None unless the .kicad_dru carries a
    clearance rule: KiCad then enforces such rules instead of the netclass
    clearance. hard_floor is the LARGEST clearance min over all clearance
    rules, conditioned, layer-scoped or per-net included: what DRC enforces
    depends on the pair there, so the fallback takes the conservative
    maximum and a scoped rule can only make it stricter. Hole
    clearance: the board setup's min_hole_clearance (KiCad's 0.25 mm when
    unset), raised by any .kicad_dru hole_clearance rule. scoped=False
    keeps a clearance rule held to a footprint (a courtyard or
    memberOfFootprint test, route_critical.dru_condition_scoped) out of
    the floor, for a caller that weighs such rules per pair itself
    (board_update.swap_clash_details, #1146), which counts a rule it
    cannot answer for a pair as holding there. Netclass clearances that
    can't be read (route_critical.build_net_clearances' NOT_JUDGED) hold
    every net to the largest clearance any class sets (#1274). paired=True
    leaves every clearance rule with a condition or a layer out of the
    per-net clearances and the floor: PairRules asks those."""
    import json  # noqa: PLC0415
    import route_critical as rc  # noqa: PLC0415 - heavy, lazy
    pro, dru = pcb.with_suffix(".kicad_pro"), pcb.with_suffix(".kicad_dru")
    floor, edge = KICAD_CLEARANCE, KICAD_EDGE
    try:
        raw = pro.read_text(encoding="utf-8")
    except OSError:
        raw = ""
    try:
        proj = json.loads(raw)
    except ValueError:
        proj = {}

    def obj(v) -> dict:
        return v if isinstance(v, dict) else {}

    def lst(v) -> list:
        return [x for x in v if isinstance(x, dict)] \
            if isinstance(v, list) else []

    proj = obj(proj)
    rules = obj(obj(obj(proj.get("board")).get("design_settings")).get(
        "rules"))
    classes = lst(obj(proj.get("net_settings")).get("classes"))
    for c in classes:
        if c.get("name") == "Default" and \
                isinstance(c.get("clearance"), (int, float)):
            floor = float(c["clearance"])
    if isinstance(rules.get("min_clearance"), (int, float)):
        floor = max(floor, float(rules["min_clearance"]))
    if isinstance(rules.get("min_copper_edge_clearance"), (int, float)):
        edge = float(rules["min_copper_edge_clearance"])
    hole = KICAD_HOLE_CLEARANCE
    if isinstance(rules.get("min_hole_clearance"), (int, float)):
        hole = float(rules["min_hole_clearance"])
    try:
        text = dru.read_text(encoding="utf-8")
    except OSError:
        text = ""
    hard, hard_floor = None, 0.0
    for r in rc.parse_dru_rules(text):
        if r["constraint"] == "hole_clearance":
            hole = max(hole, r["min_mm"])
        if r["constraint"] == "clearance":
            # conservative: the largest clearance of ANY rule, scoped or
            # not, so a conditioned rule can only make the fallback stricter
            hard_floor = max(hard_floor, r["min_mm"])
            hard = {}
        if r["nets"]:
            continue
        if r["constraint"] == "clearance":
            if paired and (r["condition"] or r["layer"]):
                continue
            if scoped or not rc.dru_condition_scoped(
                    rc.parse_dru_condition(r["condition"])):
                floor = max(floor, r["min_mm"])
        elif r["constraint"] == "edge_clearance":
            edge = max(edge, r["min_mm"])
    if hard is not None and isinstance(rules.get("min_clearance"),
                                       (int, float)):
        hard_floor = max(hard_floor, float(rules["min_clearance"]))
    per_net = rc.build_net_clearances(pro if pro.is_file() else None,
                                      None if paired else dru, nets)
    if per_net == rc.NOT_JUDGED:
        # the netclasses can't be read (#1274): hold every net to the
        # largest clearance a class sets, and its .kicad_dru rules on top
        # (from the text where it isn't JSON: only a netclass has a key
        # named just "clearance")
        held = max([floor] + [
            float(c["clearance"]) for c in classes
            if isinstance(c.get("clearance"), (int, float))] + [
            float(m) for m in re.findall(
                r'"clearance"\s*:\s*([0-9]+(?:\.[0-9]+)?)', raw)])
        dru_nets = rc.dru_net_floors(None if paired else dru, "clearance")
        per_net = {n: round(max(held, dru_nets.get(n, 0.0)), 4)
                   for n in nets}
    return per_net, floor, edge, hard, hard_floor, hole


def snap_env(bg: geom.BoardGeom) -> SnapEnv:
    """The SnapEnv of a parsed board."""
    obstacles: dict = {l: [] for l in bg.copper_layers}
    for t in bg.tracks_of():
        obstacles[t.layer].append((t.net or "", t.poly, t.uuid or ""))
    for v in bg.vias_of():
        hole = Point(v.at).buffer(v.drill / 2.0, quad_segs=8) \
            if v.drill > 0 else None
        for layer in bg.copper_layers:
            if v.spans(layer):
                obstacles[layer].append((v.net or "", v.poly, ""))
                if hole is not None:
                    obstacles[layer].append((v.net or "", hole, DRILL))
    for p in bg.pads_of():
        for layer in bg.copper_layers:
            if p.on(layer):
                obstacles[layer].append((p.net or "", p.poly, ""))
            if not p.drill_poly.is_empty:
                obstacles[layer].append((p.net or "", p.drill_poly, DRILL))
    per_net, floor, edge, hard, hard_floor, hole_clr = _rules_clearance(
        bg.path, sorted(bg.nets), paired=True)
    rules = None
    if hard is not None:
        hard, hard_floor, rows = _hard_rules(bg.path)
        rules = PairRules(rows, [*bg.tracks_of(), *bg.vias_of(),
                                 *bg.pads_of()], Path(bg.path))
    keepouts = tuple(
        (tuple(ra["layers"]), ra["outline"])
        for ra in [*bg.rule_areas, *bg.footprint_rule_areas]
        if ra.get("flags", {}).get("tracks") == "not_allowed"
        and not ra["outline"].is_empty)
    outline = bg.outline if bg.outline is not None \
        and not bg.outline.is_empty else None
    return SnapEnv(obstacles, per_net, floor, edge if outline else None,
                   outline, keepouts, hard, hard_floor, hole_clr, rules)


def _hard_rules(pcb) -> tuple[dict | None, float, list]:
    """(hard, hard_floor, rows) of the .kicad_dru's clearance rules, for a
    SnapEnv: the floor that holds for every pair, and (min mm, layer, parsed
    condition, physical) of each rule that does not, in file order. With no rule for every pair,
    KiCad holds the pairs no rule names to their netclass: hard is None."""
    import json  # noqa: PLC0415
    import route_critical as rc  # noqa: PLC0415 - heavy, lazy
    pcb = Path(pcb)
    every, rows = [], []
    for r in rc.parse_dru_rules(
            pcb.with_suffix(".kicad_dru").read_text(encoding="utf-8")):
        if r["constraint"] not in ("clearance", "physical_clearance"):
            continue
        if r["layer"] or r["condition"] or r["constraint"] != "clearance":
            rows.append((r["min_mm"], r["layer"],
                         rc.parse_dru_condition(r["condition"]),
                         r["constraint"] != "clearance"))
        else:
            every.append(r["min_mm"])
    if not every:
        return None, 0.0, rows
    try:
        least = json.loads(pcb.with_suffix(".kicad_pro").read_text(
            encoding="utf-8"))["board"]["design_settings"]["rules"][
                "min_clearance"]
        every.append(float(least))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}, max(every), rows


# ============================================================ pass 4: corners

def _r6(p) -> list[float]:
    return [round(p[0], 6), round(p[1], 6)]


def _r4(p) -> list[float]:
    return [round(p[0], 4), round(p[1], 4)]


def find_corners(segs, vias, pads, foreign_fn, tol=TOL,
                 attach=()) -> tuple[list[dict], list[dict]]:
    """45-deg chamfer plans for clean ~90-deg corners. foreign_fn(layer, net)
    -> copper of every OTHER net on that layer. attach: tracks planned by an
    earlier pass (snap legs); never chamfered, but they still join a corner,
    so an elbow they land on is a tee and stays. Returns (ops, corners)."""
    ends: dict = {}
    for s in sorted(segs, key=lambda s: s.uuid):
        if not s.uuid or not s.net:
            continue
        ends.setdefault(_node(s.layer, s.a), []).append((s, 0))
        ends.setdefault(_node(s.layer, s.b), []).append((s, 1))
    for s in attach:
        for k in (_node(s.layer, s.a), _node(s.layer, s.b)):
            if k in ends:
                ends[k].append((s, None))
    ops: list[dict] = []
    corners: list[dict] = []
    consumed: set[str] = set()
    for key in sorted(ends):
        pair = ends[key]
        if len(pair) != 2 or any(e is None for _, e in pair):
            continue  # only clean 2-segment elbows are smoothable
        (s1, e1), (s2, e2) = pair
        if (s1 is s2 or s1.net != s2.net
                or abs(s1.width - s2.width) > 1e-3
                or s1.uuid in consumed or s2.uuid in consumed):
            continue
        w = s1.width
        c1, f1 = ((s1.a, s1.b)[e1], (s1.a, s1.b)[1 - e1])
        c2, f2 = ((s2.a, s2.b)[e2], (s2.a, s2.b)[1 - e2])
        v1 = (f1[0] - c1[0], f1[1] - c1[1])
        v2 = (f2[0] - c2[0], f2[1] - c2[1])
        la, lb = math.hypot(*v1), math.hypot(*v2)
        if min(la, lb) < SMOOTH_MIN_LEG * w:
            continue
        cosang = (v1[0] * v2[0] + v1[1] * v2[1]) / (la * lb)
        ang = math.degrees(math.acos(max(-1.0, min(1.0, cosang))))
        if not (88.0 <= ang <= 92.0):
            continue
        c = min(min(la, lb) / 3.0, 2.0 * w, SMOOTH_MAX_C)
        corner = c1
        # corners at pad centers / vias stay
        if any(math.dist(corner, pd.center) <= PAD_VIA_KEEPOUT
               for pd in pads):
            continue
        if any(math.dist(corner, v.at)
               <= max(PAD_VIA_KEEPOUT, c + v.size / 2.0 + tol)
               for v in vias):
            continue
        # nothing else may attach inside the region the chamfer removes
        if any(s1.layer in pd.layers
               and pd.poly.distance(Point(corner)) <= c + tol
               for pd in pads):
            continue
        if any(o is not s1 and o is not s2
               and o.net == s1.net and o.layer == s1.layer
               and _pt_seg_dist(corner, o.a, o.b) <= c + tol
               for o in (*segs, *attach)):
            continue
        p1 = (c1[0] + v1[0] / la * c, c1[1] + v1[1] / la * c)
        p2 = (c2[0] + v2[0] / lb * c, c2[1] + v2[1] / lb * c)
        corridor = LineString([p1, p2]).buffer(w / 2.0 + SMOOTH_CLEAR,
                                               quad_segs=8)
        foreign = foreign_fn(s1.layer, s1.net)
        if (foreign is not None and not foreign.is_empty
                and corridor.intersects(foreign)):
            continue
        if any(s1.layer in pd.layers and corridor.intersects(pd.poly)
               for pd in pads):  # pad copper of ANY net blocks the chamfer
            continue
        consumed.update((s1.uuid, s2.uuid))
        wid = round(w, 4)
        ops += [
            {"op": "remove", "uuid": s1.uuid},
            {"op": "remove", "uuid": s2.uuid},
            {"op": "add_track", "start": _r4(f1), "end": _r4(p1),
             "width": wid, "layer": s1.layer, "net": s1.net},
            {"op": "add_track", "start": _r4(f2), "end": _r4(p2),
             "width": wid, "layer": s1.layer, "net": s1.net},
            {"op": "add_track", "start": _r4(p1), "end": _r4(p2),
             "width": wid, "layer": s1.layer, "net": s1.net},
        ]
        corners.append({"corner": _r4(corner), "layer": s1.layer,
                        "net": s1.net, "chamfer_mm": round(c, 4),
                        "uuids": [s1.uuid, s2.uuid]})
    return ops, corners


# ============================================================ plan + driver

def build_plan(bg: geom.BoardGeom, segs, vias, smooth: bool = True,
               snap: bool = True, hygiene: bool = True,
               keep_nets=(), discover: bool = True,
               dejog: bool = False, power_nets=(), hold=()) -> dict:
    """All four passes over one parse -> {ops, op_layers, facts...}.
    hygiene=False (--snap-only) skips dangling, loops and corners.
    discover=False leaves name-paired nets (X_P/X_N, A+/A-) to the snap
    too: constraints that declare diff_pairs, even as [], name them all.
    dejog=True has pass 3 merge every needless jog, not only snapped ones.
    keep_nets keep their shape (no loop broken, no snap, no chamfer);
    power_nets only keep their loops.
    Locked copper stays as it is: with no uuid it is an anchor only. So do
    the uuids in `hold`, the pieces an earlier try of run() had to put back."""
    held = set(hold)
    locked = held | {x.uuid for x in [*bg.tracks_of(), *bg.vias_of()]
                     if x.locked and x.uuid}
    fixed = [s for s in segs if s.uuid in locked
             and crs.off_angle(s.a, s.b)]
    segs = [replace(s, uuid="") if s.uuid in locked else s for s in segs]
    vias = [replace(v, uuid="") if v.uuid in locked else v for v in vias]
    pads = [PadItem(p.net, tuple(p.layers), p.center, p.poly)
            for p in bg.pads_of()]
    arcs = tuple((t.net, t.layer, t.shape, t.width) for t in bg.tracks_of()
                 if len(t.shape.coords) > 2)  # arcs anchor, never removed
    cache: dict = {}

    def fillfn(net, layer):
        key = (net, layer)
        if key not in cache:
            cache[key] = bg.zone_fill(net, layer)
        return cache[key]

    def free(ss, vv):
        """The dead ends of what is left go: -> (tracks, vias, what stays)."""
        g_s, g_v, cut, one, add = dead_ends(ss, vv, pads, fillfn, arcs)
        trims.update(cut)
        joins.extend(add)
        out = {*g_v, *one}
        return g_s, [*g_v, *one], [
            *cut_back(ss, set(g_s), cut),
            *(Seg("", o["net"], o["layer"], o["width"], tuple(o["start"]),
                  tuple(o["end"])) for o in add)], [
            v for v in vv if not v.uuid or v.uuid not in out]

    trims: dict = {}
    joins: list[dict] = []
    gone_s, gone_v, alive_s, alive_v = (
        free(segs, vias) if hygiene else ([], [], segs, vias))
    dead = set(gone_s) | set(gone_v)
    skip = set(keep_nets)
    if discover:
        import check_diffpair  # noqa: PLC0415 - lazy
        skip |= {n for pair in check_diffpair.discover_pairs(bg.nets)
                 for n in pair}
    whole = skip | set(power_nets)
    loop_uuids, loops_kept = [], {}
    if hygiene:
        victims, _loops = find_loops(alive_s, alive_v)
        net_of = {s.uuid: s.net for s in alive_s}
        for u in victims:
            if net_of[u] in whole:
                loops_kept[net_of[u]] = loops_kept.get(net_of[u], 0) + 1
            else:
                loop_uuids.append(u)
    # T6/V13 guard: a victim that is a bridge of the net's FULL connectivity
    # graph is load-bearing - veto its removal (the loop stays, warning-level
    # outcome; the veto can only PREVENT copper loss).
    victim_segs = [s for s in alive_s if s.uuid in set(loop_uuids)]
    loop_uuids, loop_vetoed = loop_bridge_veto(bg, victim_segs)
    dead |= set(loop_uuids)
    alive_s = [s for s in alive_s if s.uuid not in dead]
    # a broken loop can orphan a stub: one more dangling sweep on the
    # remainder (counted separately - orphaned_after_loops)
    orphan_s: list[str] = []
    orphan_v: list[str] = []
    if loop_uuids:
        orphan_s, orphan_v, alive_s, alive_v = free(alive_s, alive_v)
    snap_ops: list[dict] = []
    snaps: list[dict] = []
    left: list[dict] = []
    merged = joined = 0
    env = None
    if snap:
        env = snap_env(bg)
        snap_ops, snaps, left, merged, joined = find_snaps(
            alive_s, alive_v, pads, arcs, env, frozenset(skip),
            dejog=dejog, fillfn=fillfn)
        left += [{"uuid": s.uuid, "net": s.net, "layer": s.layer,
                  "pos": _r4(((s.a[0] + s.b[0]) / 2, (s.a[1] + s.b[1]) / 2)),
                  "reason": "put_back" if s.uuid in held else "locked"}
                 for s in fixed]
    corner_ops: list[dict] = []
    corners: list[dict] = []
    if smooth and hygiene:
        # every track the snap replaced (snapped, or merged into a jog fix)
        snapped = {o["uuid"] for o in snap_ops if o["op"] == "remove"}

        def foreign(layer, net):
            # snapped legs of other nets are foreign copper for a chamfer
            legs = [g for (l, n, g) in _snap_legs(snap_ops) if l == layer
                    and n != net]
            base = bg.layer_copper(layer, exclude=net)
            return geom._union([base] + legs) if legs else base

        planned = [Seg("", o["net"], o["layer"], o["width"],
                       tuple(o["start"]), tuple(o["end"]))
                   for o in snap_ops if o["op"] == "add_track"]
        corner_ops, corners = find_corners(
            [s for s in alive_s
             if s.uuid not in snapped and s.net not in skip],
            alive_v, pads, foreign, attach=planned)
    ops = ([{"op": "remove", "uuid": u} for u in gone_s]
           + [{"op": "remove", "uuid": u} for u in gone_v]
           + [{"op": "remove", "uuid": u} for u in loop_uuids]
           + [{"op": "remove", "uuid": u} for u in orphan_s]
           + [{"op": "remove", "uuid": u} for u in orphan_v])
    replaced = {o["uuid"] for o in [*ops, *snap_ops, *corner_ops]
                if o["op"] == "remove"}
    trims = {u: ab for u, ab in trims.items() if u not in replaced}
    ops += trim_ops(segs, trims) + joins + snap_ops + corner_ops
    layer_of = {s.uuid: (s.layer,) for s in segs}
    layer_of.update({v.uuid: v.layers for v in vias})
    op_layers: set[str] = set()
    for op in ops:
        if "uuid" in op:
            op_layers.update(layer_of.get(op["uuid"], ()))
        else:
            op_layers.add(op["layer"])
    return {
        "ops": ops, "op_layers": op_layers,
        "dangling_segments": len(gone_s), "dangling_vias": len(gone_v),
        "dangling_removed": len(gone_s) + len(gone_v),
        "dangling_cut_back": len(trims),
        "loops_broken": len(loop_uuids), "loop_bridge_vetoed": len(loop_vetoed),
        "loops_kept": dict(sorted(loops_kept.items())),
        "off_angle_snapped": len(snaps), "snaps": snaps,
        "off_angle_left": left if snap else None,
        "jogs_merged": merged,
        "splits_joined": joined,
        "orphaned_after_loops": len(orphan_s) + len(orphan_v),
        "corners_smoothed": len(corners),
        "corners": corners,
    }


def _length_group_nets(e: dict, board_nets) -> set[str]:
    """Every net a length_groups entry names (members, references, caps):
    globs are matched against the board's nets when given, else taken as
    exact names."""
    pats = []
    for key in ("nets", "ref_nets", "not_longer_than"):
        v = e.get(key) or []
        pats.extend([v] if isinstance(v, str) else v)
    if e.get("ref_net"):
        pats.append(e["ref_net"])
    pats = [p for p in pats if isinstance(p, str) and p]
    if board_nets is None:
        return set(pats)
    import check_length_groups  # noqa: PLC0415 - lazy
    return set(check_length_groups.match_nets(pats, board_nets)[0])


def constraint_keep_nets(cons: dict, board_nets=None) -> set[str]:
    """Nets constraints.json gives intended geometry, which the snap must
    leave: both members of every declared diff pair (check_diffpair takes
    diff_pairs as authoritative), every net of a length_match group
    ({"nets": [...]}) and of a length_groups entry (globs resolved against
    board_nets when given), every rf entry and every high_speed entry carrying an
    impedance_ohm target (route_critical routes both at impedance width)."""
    def entries(key):
        return [e for e in (cons.get(key) or []) if isinstance(e, dict)]
    out: set[str] = set()
    for e in entries("diff_pairs"):
        out.update(n for n in (e.get("p"), e.get("n")) if n)
    for e in entries("length_match"):
        out.update(n for n in (e.get("nets") or []) if isinstance(n, str) and n)
    for e in entries("length_groups"):
        out.update(_length_group_nets(e, board_nets))
    for e in entries("rf"):
        if e.get("net"):
            out.add(e["net"])
    for e in entries("high_speed"):
        if e.get("net") and e.get("impedance_ohm") is not None:
            out.add(e["net"])
    return out


def constraint_power_nets(bg: geom.BoardGeom, cons: dict) -> set[str]:
    """Nets whose copper is sized for a current: every `power` and
    `power_paths` entry, and every net check_power_path derives from them
    (past a fuse or a shunt, a USB PD input). Parallel tracks there share the
    load, so the loop pass must not break them."""
    import check_power_path  # noqa: PLC0415 - lazy
    # the temperature rise sizes copper; it does not change which nets count.
    # First, because it refuses a power entry nobody can read.
    out = {p["net"] for p in
           check_power_path.planned_paths(bg, cons, [], 10.0)}
    return out | {e["net"] for key in ("power", "power_paths")
                  for e in cons.get(key) or []
                  if isinstance(e, dict) and e.get("net")}


def _drc_facts(report: dict) -> dict:
    counts = report["counts"]
    return {
        "unconnected": counts["by_source"].get("unconnected", 0),
        "errors": counts["by_severity"].get("error", 0),
        "warnings": counts["by_severity"].get("warning", 0),
        "dangling_flagged": sum(
            1 for v in report["violations"]
            if v.get("check") in ("track_dangling", "via_dangling")),
    }


PUT_BACK_ROUNDS = 4   # tries at a plan DRC finds nothing new in
PUT_BACK_MM = 2.0     # a removed piece this near a new finding is held first


def _finding_nets(v: dict) -> tuple[str, ...]:
    return tuple(sorted({n for n in (kc._extract_net(it.get("msg") or "")
                                     for it in v.get("items") or []) if n}
                        or ({v["net"]} if v.get("net") else set())))


def new_findings(before: dict, after: dict) -> list[dict]:
    """The findings the cleanup made: errors, open connections and loose
    ends that DRC counts more of after than before, per check and nets. A
    total would hide one new error behind one the cleanup took away. Where
    KiCad may have stopped listing a check (kc.PROBE_CAP_HINT hits), which
    nets it names is chance, so that check is counted as a whole. Of a count
    that grew, the findings at places DRC did not name before come first.

    Not seen here: a finding that takes the place of another of the same check
    and nets, one that takes the place of any other of a check KiCad stopped
    listing, and a warning of any other check (a rule set to warn)."""
    def kept(rep):
        return [v for v in rep["violations"]
                if v.get("severity") == "error"
                or v.get("source") == "unconnected"
                or v.get("check") in ("track_dangling", "via_dangling")]
    was, now = kept(before), kept(after)
    hits = [Counter(v.get("check") for v in side) for side in (was, now)]
    capped = {c for side in hits for c, n in side.items()
              if n >= kc.PROBE_CAP_HINT}

    def key(v):
        c = v.get("check")
        return (c, () if c in capped else _finding_nets(v))

    def places(v):
        return {tuple(round(x, 2) for x in it["pos"])
                for it in v.get("items") or [] if it.get("pos")}
    had = Counter(key(v) for v in was)
    seen: dict = {}
    for v in was:
        seen.setdefault(key(v), set()).update(places(v))
    out = []
    for k, n in Counter(key(v) for v in now).items():
        if n <= had[k]:
            continue
        rows = sorted((v for v in now if key(v) == k),
                      key=lambda v: places(v) <= seen.get(k, set()))
        out += rows[:n - had[k]]
    return out


def pieces_to_hold(found: list[dict], ops: list[dict], items: dict,
                   whole: bool) -> set[str]:
    """uuids of the pieces `ops` took out or cut back that the findings point
    at: those of a finding's nets within PUT_BACK_MM of it, else all of its nets, else
    any net's beside it. whole=True (the near ones did not settle it) takes
    all of its nets and everything beside it. items: uuid -> Seg | ViaItem."""
    gone = [items[o["uuid"]] for o in ops
            if o["op"] in ("remove", "set_point") and o["uuid"] in items]
    out: set[str] = set()
    for v in found:
        spots = [Point(it["pos"]) for it in v.get("items") or []
                 if it.get("pos")]

        def beside(x):
            shape = (LineString([x.a, x.b]) if isinstance(x, Seg)
                     else Point(x.at))
            return any(shape.distance(p) <= PUT_BACK_MM for p in spots)
        nets = set(_finding_nets(v))
        on_net = {x.uuid for x in gone if x.net in nets}
        near = {x.uuid for x in gone if beside(x)}
        out |= (on_net | near) if whole else (near & on_net or on_net or near)
    return out


def _all_removed(ops: list[dict], results: list[dict]) -> None:
    """Raise when a piece the plan replaces is still there. route_edit takes a
    remove whose id KiCad does not know as already done; here that would leave
    the old track lying beside the new one. KiCad gives a track a new id on
    load when the one in the file is malformed."""
    left = sorted({op["uuid"] for op in ops if op["op"] == "remove"}
                  - {op["uuid"] for op, r in zip(ops, results, strict=True)
                     if op["op"] == "remove" and r["status"] == "removed"})
    if left:
        raise CheckError(
            f"KiCad knows no track or via by {len(left)} of the ids to be "
            f"removed, first {left[0]}: the id in the board file is malformed. "
            "Open and save the board in KiCad, then clean up")


def _folders_up(pcb: Path) -> int:
    """How many folders above the board's its library tables reach into."""
    up = 1
    for name in ("fp-lib-table", "sym-lib-table"):
        try:
            text = (pcb.parent / name).read_text("utf-8", "replace")
        except OSError:
            continue
        for dots in re.findall(r"\$\{KIPRJMOD\}/((?:\.\./)+)", text):
            up = max(up, dots.count("../"))
    return up


@contextlib.contextmanager
def staged(pcb: Path, raw: bytes):
    """A copy of the board (`raw`) in a temp folder, for KiCad to edit and
    judge there. Its same-name files (project, rules, schematic) are copied;
    everything else in its folder, and in the folders above that its library
    tables name (`${KIPRJMOD}/../../lib`), is linked, so that the copy finds
    the same libraries as the board."""
    with tempfile.TemporaryDirectory(prefix="aiee_cleanup_",
                                     ignore_cleanup_errors=True) as td:
        work = Path(td).resolve()
        # the board's folder last; "/" has no name and nothing above it
        for real in reversed([pcb.parent, *pcb.parent.parents][
                :_folders_up(pcb)]):
            if not real.name:
                continue
            try:
                beside = [p for p in real.parent.iterdir() if p != real]
            except OSError:      # a folder above that may not be listed
                beside = []
            for src in beside:
                (work / src.name).symlink_to(src)
            work /= real.name
            work.mkdir()
        for src in pcb.parent.iterdir():
            if src.name == pcb.name or src.name.endswith(".lck") \
                    or src.name == "fp-info-cache":   # KiCad writes this one
                continue
            if src.is_file() and src.name.startswith(pcb.stem + "."):
                shutil.copy2(src, work / src.name)
            else:
                (work / src.name).symlink_to(src)
        copy = work / pcb.name
        copy.write_bytes(raw)
        yield copy


def _swap_in(copy: Path, pcb: Path, raw: bytes) -> None:
    """Put the judged copy in the board's place, whole or not at all."""
    fd, name = tempfile.mkstemp(prefix=pcb.name + ".", suffix=".part",
                                dir=pcb.parent)
    os.close(fd)
    part = Path(name)
    try:
        shutil.copyfile(copy, part)
        shutil.copymode(pcb, part)
        with open(part, "rb+") as f:
            os.fsync(f.fileno())
        if pcb.read_bytes() != raw:
            raise CheckError(
                f"{pcb.name} was changed by somebody else while the cleanup "
                "ran, so the cleaned copy was thrown away. Run it again")
        os.replace(part, pcb)
    finally:
        part.unlink(missing_ok=True)


def run(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--dry-run", action="store_true",
                    help="generate + report ops only; board untouched, "
                         "no toolchain needed")
    ap.add_argument("--no-smooth", action="store_true",
                    help="skip pass 4 (corner smoothing)")
    ap.add_argument("--no-snap", action="store_true",
                    help="skip pass 3 (off-angle segments to 0/90 + 45)")
    ap.add_argument("--snap-only", action="store_true",
                    help="run pass 3 alone (no dangling/loop/corner edits)")
    ap.add_argument("--dejog", action="store_true",
                    help="pass 3 also merges every needless jog on the "
                         "board (check_route_style), not only the ones a "
                         "snap made")
    ap.add_argument("--keep-net", action="append", default=[],
                    metavar="NET",
                    help="leave this net's shape: no snap, loop break or "
                         "chamfer (an RF or length-matched net); repeatable")
    ap.add_argument("--constraints", default=None,
                    help="constraints.json: also leave its diff_pairs, "
                         "length_match, rf and impedance-controlled "
                         "high_speed nets, and the parallel tracks of its "
                         "power nets")
    ap.add_argument("--out-report", default=None)
    args = ap.parse_args(argv)
    if args.snap_only and args.no_snap:
        raise CheckError("--snap-only and --no-snap exclude each other")
    if args.dejog and args.no_snap:
        raise CheckError("--dejog is part of pass 3: drop --no-snap")

    pcb = Path(args.pcb).resolve()
    if not pcb.is_file():
        raise CheckError(f"board not found: {pcb}")
    raw = pcb.read_bytes()
    bg = geom.BoardGeom.from_file(pcb)
    # dangling detection reads zone fills as legal terminations - a stale/
    # unfilled pour would make live pour-terminated stubs look dangling
    # (S11 review finding; plane_repair has the same guard).
    bg.assert_fresh()
    keep = set(args.keep_net)
    power: set[str] = set()
    discover = True
    if args.constraints:
        cons = checklib.load_json(args.constraints, "constraints")
        if not isinstance(cons, dict):
            raise CheckError(f"constraints {args.constraints} is not an "
                             "object")
        keep |= constraint_keep_nets(cons, bg.nets)
        power = constraint_power_nets(bg, cons)
        # a declared diff_pairs list is the whole set: speaker A_SPK_L+/-
        # are not a pair just because their names end in +/-
        discover = not isinstance(cons.get("diff_pairs"), list)
    segs, vias = parse_items(pcb, bg.copper_layers)
    def planned(hold=()):
        return build_plan(bg, segs, vias, smooth=not args.no_smooth,
                          snap=not args.no_snap, hygiene=not args.snap_only,
                          dejog=args.dejog,
                          keep_nets=sorted(keep), discover=discover,
                          power_nets=sorted(power), hold=hold)

    def facts(plan):
        return {k: plan[k] for k in (
            "dangling_removed", "dangling_segments", "dangling_vias",
            "dangling_cut_back",
            "loops_broken", "loop_bridge_vetoed", "loops_kept",
            "orphaned_after_loops",
            "off_angle_snapped", "snaps", "off_angle_left", "jogs_merged",
            "splits_joined",
            "corners_smoothed", "corners")}

    plan = planned()
    could_not = {x["uuid"]: x for x in plan["off_angle_left"] or []}
    if args.dry_run:
        payload = checklib.report(
            "route_cleanup", pcb, [], dry_run=True, ops_applied=0,
            refilled=False, drc_before=None, drc_after=None,
            ops=plan["ops"], **facts(plan))
        return payload, args.out_report

    for p in (pcb, pcb.parent):
        if not os.access(p, os.W_OK):
            raise CheckError(f"{p} may not be written, so the cleaned board "
                             "could not be saved: nothing was done")
    cli = kc.resolve_cli()
    fill_layers = {l for z in bg.zones_of()
                   for l, polys in z.fills.items() if polys}
    items = {x.uuid: x for x in [*segs, *vias]}
    hold: set[str] = set()
    causes: list[dict] = []
    refilled = False
    found: list[dict] = []
    tries = 0
    # SIGTERM raises here, so that the temp folder goes and KiCad ends with us
    with checklib.term_raises(), staged(pcb, raw) as copy:
        def cause(exc):      # name the board, not a copy that is gone by then
            return str(exc).replace(str(copy), str(pcb))
        try:
            before = kc.run_drc(cli, copy, all_track_errors=True)
        except Exception as exc:
            raise CheckError("the DRC before the cleanup failed; the board is "
                             f"as it was. Cause: {cause(exc)}") from exc
        b = a = _drc_facts(before)
        while plan["ops"]:
            tries += 1
            refilled = bool(fill_layers & plan["op_layers"])
            try:
                copy.write_bytes(raw)
                _all_removed(plan["ops"],
                             route_edit.apply_ops(copy, plan["ops"]))
                after = kc.run_drc(cli, copy, all_track_errors=True,
                                   refill=refilled, save_board=refilled)
                a = _drc_facts(after)
                found = new_findings(before, after)
            except Exception as exc:
                raise CheckError(
                    "the cleanup's edit, refill or DRC failed; the board is "
                    f"as it was. Cause: {cause(exc)}") from exc
            if not found:
                _swap_in(copy, pcb, raw)
                break
            more = pieces_to_hold(found, plan["ops"], items, tries > 1) - hold
            if tries == PUT_BACK_ROUNDS or not more:
                break
            hold |= more
            causes += [{"try": tries, "check": v["check"], "pos": v["pos"],
                        "nets": list(_finding_nets(v)), "msg": v["msg"]}
                       for v in found]
            found = []
            a, refilled = b, False
            plan = planned(hold)

    violations = []
    applied = len(plan["ops"])
    if found:
        v = found[0]
        violations.append(checklib.violation(
            "cleanup_regression", "error", v["pos"], v["layer"], v["net"], [],
            f"every cleanup tried ({tries}) made the board worse; the last "
            f"left {len(found)} new DRC finding(s), first {v['check']}: "
            f"{v['msg']}. The board is as it was: nothing was "
            "cleaned. Go on without the cleanup.", "route_cleanup",
            kind="cleanup_regression", drc_before=b, drc_after=a))
        # what the report says must describe the board that is there
        plan = {**plan, "ops": [], **{
            k: type(plan[k])() for k in facts(plan)},
            # every slanted track is still there, those the plan had fixed too
            "off_angle_left": None if args.no_snap else [
                could_not.get(x["uuid"], x) for x in
                planned(set(items))["off_angle_left"]]}
        applied, refilled, a = 0, False, b
    payload = checklib.report(
        "route_cleanup", pcb, violations, dry_run=False, ops_applied=applied,
        refilled=refilled, drc_before=b, drc_after=a, ops=plan["ops"],
        tries=tries, put_back=bool(found), put_back_for=causes,
        held=[{"uuid": u, "net": items[u].net,
               "layers": list(items[u].layers) if isinstance(items[u], ViaItem)
               else [items[u].layer]} for u in sorted(hold)],
        **facts(plan))
    return payload, args.out_report


def main(argv: list[str] | None = None) -> int:
    return checklib.cli_wrap("route_cleanup", lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

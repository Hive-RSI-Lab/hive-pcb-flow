"""mazeroute - routes between named ends on route_finish's grid and search.

route_finish joins the islands DRC reports unconnected. A dense board also
needs routes nobody reported yet: from this pad to that point, three nets
through one channel together, a net through another net's stub. These were
scratch scripts on the voice board (#926 #927 #928); they are now this
library, and route_edit's `route`, `route_group` and `reroute` ops and
zone_patch's corridor mode call it. The obstacles, rules, grid and the C
search are route_finish's, so a route here keeps the clearances its routes
keep.

An END names where a route starts or stops:
    "U1.3"            pad 3 of U1, on its own copper layers
    "U1"              every pad of U1 on the route's net
    "12.5,3.2@F.Cu"   a point on a layer; "12.5,3.2" on every routable layer
    "U1.3|U1.4"       any one of several (a list of strings works too)

Router.route(net, a, b)          one route, as route_edit ops
Router.group(jobs)               PathFinder: every job routed together, the
                                 cells two nets want priced up each round
                                 until none is shared (#928)
Router.reroute(net, region, ...) rip other signal nets' copper in a box,
                                 route the net, route the ripped nets back,
                                 in another order when that fails; no
                                 ripped net may end with more islands than it
                                 had (#927)
Router.corridor(net, a, b, hw)   the route as a polygon, for a pour (#926)

A net's routes keep off the layers the board's .kicad_dru disallows its
tracks on, and take no via where it disallows those (#1140: Rules.bans);
a disallow rule whose condition the reader can't follow is named on stderr
and in Router.unread_rules, and left to DRC.
"""
from __future__ import annotations

import math
import random
import sys
from array import array
from pathlib import Path

import numpy as np
import shapely
import shapely.ops
from scipy import ndimage
from shapely.geometry import Point, box

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import route_finish as rf  # noqa: E402
from checklib import CheckError  # noqa: E402

GRID = 0.05          # mm: fine enough for a 0.4 mm pitch pad's 0.2 mm gap
MARGIN = 3.0         # mm: the window past both ends
VIA_COST_MM = 1.5    # a via costs this much track
GROUP_ITERS = 30     # PathFinder rounds before it gives up
PRES_START = 1.0    # PathFinder: the price of a cell another net uses...
PRES_GROW = 1.5     # ...grows this much each round
HIST_STEP = 0.5     # and a cell shared at the end of a round keeps this
WIDE_GRID = 0.1       # mm: the coarsest pitch of a whole-board search; past
#                       it the rules' margin no longer covers a diagonal step
WIDE_CELLS = 12_000_000    # cells (all layers) one whole-board search may have
WIDE_TOTAL = 48_000_000    # and all of one Router's together, so a reroute's
#                            many tries end; a count, so a run repeats
WIDE_SLOW = 20        # both are this many times less for the Python search
FRONTIER_POINTS = 400 # cells of a region's rim read to name what blocks it
REROUTE_TRIES = 6    # orders reroute tries before it gives up
_WARNED: set = set()   # unread DRU rules already named on stderr


def _side_union(side: dict):
    return shapely.union_all([p for ps in side.values() for p in ps])


def _merge(*sides: dict) -> dict:
    out: dict = {}
    for sd in sides:
        for layer, ps in sd.items():
            out.setdefault(layer, []).extend(ps)
    return out


def _bounds_area(poly) -> float:
    x0, y0, x1, y1 = poly.bounds
    return (x1 - x0) * (y1 - y0)


def _clip(side: dict, win) -> dict:
    """The side's polygons cut to box win, as polygons; a layer with none
    left in it is dropped."""
    out: dict = {}
    for layer, ps in side.items():
        for p in ps:
            if not p.intersects(win):
                continue
            for q in shapely.get_parts(p.intersection(win)):
                if q.geom_type == "Polygon" and q.area > 0:
                    out.setdefault(layer, []).append(q)
    return out


class Router:
    """Routes on one board, each route an obstacle to the next."""

    def __init__(self, bg, *, rules=None, layers=None, grid: float = GRID,
                 margin: float = MARGIN, via_cost_mm: float = VIA_COST_MM,
                 max_nodes: int = 3_000_000, spokes: bool = False):
        self.bg = bg
        self.rules = rules or rf.board_rules(Path(bg.path), bg)
        self.layers = list(layers) if layers else rf.routable_layers(bg)
        bad = [x for x in self.layers if x not in bg.copper_layers]
        if bad:
            raise CheckError(f"not copper layers of this board: {bad}")
        self.obs = rf.Obstacles(bg, spokes=spokes)
        self.g = grid
        self.margin = margin
        self.via_cost_mm = via_cost_mm
        self.max_nodes = max_nodes
        self._conn = 0
        self.wide_left = WIDE_TOTAL
        self.tried: list = []    # what each window of the last find came to
        self.shut: dict = {}     # and what shut its ends in (_shut)
        self.cuts: list = []     # (net, rf.pour_cuts) of kept routes
        # power, pour and rule-width nets are never ripped (route_finish's
        # keep_nets): their copper is sized by rule. A teardrop is no pour.
        self.keep_nets = (rf.pour_nets(bg) | set(self.rules.net_width)
                          | set(getattr(self.rules, "sized_nets", ()))
                          | {""})
        bans = getattr(self.rules, "bans", None)
        self.unread_rules = list(bans.unread) if bans else []
        new = [r for r in self.unread_rules if r not in _WARNED]
        if new:
            _WARNED.update(new)
            print("mazeroute: the .kicad_dru's disallow rule(s) "
                  f"{', '.join(new)} have a condition this router doesn't"
                  " read: routes may break them, and DRC will say",
                  file=sys.stderr)

    def net_layers(self, net: str) -> list:
        """The router's layers the net's tracks may use: the .kicad_dru's
        disallow rules keep some nets off some (#1140)."""
        return self.rules.net_layers(net, self.layers)

    def _on(self, net: str) -> str:
        """The net's layers, for an error."""
        on = self.net_layers(net)
        off = [ly for ly in self.layers if ly not in on]
        return (", ".join(on) or "no layer") + (
            f" (the .kicad_dru keeps {net} off {', '.join(off)})"
            if off else "")

    # ------------------------------------------------------------ ends

    def end(self, spec, net: str) -> dict:
        """An END (see the module doc) as a side: {layer: [polygons]}."""
        parts = spec if isinstance(spec, (list, tuple)) else str(spec).split("|")
        side: dict = {}
        for raw in parts:
            s = str(raw).strip()
            if not s:
                continue
            if "," in s:
                xy, _, layer = s.partition("@")
                try:
                    x, y = (float(v) for v in xy.split(","))
                except ValueError as e:
                    raise CheckError(f"end {s!r}: want x,y[@layer]") from e
                on = [layer] if layer else self.layers
                for ly in on:
                    if ly not in self.layers:
                        raise CheckError(f"end {s!r}: {ly} is not a routable"
                                         f" layer ({', '.join(self.layers)})")
                    if layer and ly not in self.net_layers(net):
                        raise CheckError(
                            f"end {s!r}: the .kicad_dru disallows {net}'s"
                            f" tracks on {ly}; name the point on one of"
                            f" {', '.join(self.net_layers(net)) or '-'},"
                            " or with no layer")
                    side.setdefault(ly, []).append(
                        Point(x, y).buffer(self.g * 0.75, quad_segs=4))
                continue
            ref, _, num = s.partition(".")
            pads = [p for p in self.bg.pads_of(ref=ref)
                    if not num or p.number == num]
            if not pads:
                raise CheckError(f"end {s!r}: no such pad on the board")
            if num and pads[0].net != net:
                raise CheckError(f"end {s!r} is on net {pads[0].net!r},"
                                 f" not {net!r}")
            pads = [p for p in pads if p.net == net]
            if not pads:
                raise CheckError(f"end {s!r}: no pad of {ref} on {net!r}")
            for p in pads:
                on = [ly for ly in p.layers if ly in self.layers]
                if not on:
                    raise CheckError(f"end {s!r}: the pad is on no routable"
                                     f" layer ({', '.join(self.layers)})")
                for ly in on:
                    side.setdefault(ly, []).append(p.poly)
        if not side:
            raise CheckError(f"end {spec!r} names nothing")
        return side

    # ---------------------------------------------------------- search

    def window(self, a: dict, b: dict, margin: float):
        x0, y0, x1, y1 = shapely.union_all(
            [_side_union(a), _side_union(b)]).bounds
        return (x0 - margin, y0 - margin, x1 + margin, y1 + margin)

    def grid(self, net, a, b, win, width=None):
        return rf.build_grid(self.obs, self.rules, net, a, b, self.layers,
                             win, self.g, width=width)

    @staticmethod
    def target(gr, a: dict, b: dict):
        """The cell of side B nearest side A: the search's estimate aims
        there."""
        _, pb = shapely.ops.nearest_points(_side_union(a), _side_union(b))
        return (min(gr.nx - 1, max(0, int(round((pb.x - gr.x0) / gr.g)))),
                min(gr.ny - 1, max(0, int(round((pb.y - gr.y0) / gr.g)))))

    def search(self, gr, a, b, max_nodes=None):
        """A path on the grid, with too-close vias searched away the way
        route_finish does, or None."""
        if rf.no_path(gr):
            return None
        tgt = self.target(gr, a, b)
        for _ in range(rf.VIA_RETRIES + 1):
            path = rf.astar(gr, tgt, via_cost=self.via_cost_mm / gr.g,
                            max_nodes=max_nodes or self.max_nodes)
            near = path and rf.too_close_via(gr, path, self.rules)
            if not near:
                return path
            k, c = near
            gr.blk[k] = gr.blk[k][:c] + b"\1" + gr.blk[k][c + 1:]
        return None

    def _windows(self, net, a, b, whole: bool):
        """(name, window, pitch, node limit) of each try, or (name, None,
        why it is left out, 0): the ends with the margin round them, 2.5
        times that, then the whole board (#1960: a way round that leaves
        both was never found), at WIDE_GRID when the router's own pitch makes
        too many cells, within WIDE_CELLS and WIDE_TOTAL."""
        edge = self.bg.outline
        board = None if edge is None or edge.is_empty else edge.bounds
        for m in (self.margin, self.margin * 2.5):
            win = self.window(a, b, m)
            yield f"{m:g} mm round the ends", win, self.g, self.max_nodes
        if not whole or board is None or box(*win).covers(box(*board)):
            return
        slow = 1 if rf._load_astar() and not getattr(
            self.rules, "spans", None) else WIDE_SLOW
        layers = len(self.rules.net_layers(net, self.layers))
        for g in dict.fromkeys((self.g, max(self.g, WIDE_GRID))):
            cells = layers * slow * int(
                ((board[2] - board[0]) / g + 1) * ((board[3] - board[1]) / g + 1))
            if cells <= WIDE_CELLS:
                break
        if cells > min(WIDE_CELLS, self.wide_left):
            yield ("the whole board", None,
                   "too many cells for one search" if cells > WIDE_CELLS else
                   "this run's share of whole-board searches is used up", 0)
            return
        self.wide_left -= cells
        yield f"the whole board at {g:g} mm", board, g, WIDE_CELLS

    def find(self, net, a, b, width=None, whole=True):
        """(ops, path, grid) for a route from side a to side b over a
        widening window (_windows; whole=False leaves the whole board out),
        or None, with what each window came to in self.tried and what shuts
        the ends in in self.shut. A window no way out of an end reaches the
        border of is the last: a larger one holds no more. A path that would cut a pour off a via or
        pad only the pour joins (rf.pour_cuts, #1311) is searched again
        round what it walled off, up to rf.LINK_ROUNDS times; one that still
        cuts is kept, and its cuts noted in self.cuts and on stderr."""
        w = width or self.rules.width(net)
        held = list(self.obs.guards)
        self.tried, self.shut = [], {}
        try:
            for name, win, g, nodes in self._windows(net, a, b, whole):
                if win is None:
                    self.tried.append(f"{name}: not searched, {g}")
                    break
                hit = None
                for _ in range(rf.LINK_ROUNDS + 1):
                    gr = self.grid(net, a, b, win, w) if g == self.g else \
                        rf.build_grid(self.obs, self.rules, net, a, b,
                                      self.layers, win, g, width=w)
                    path = self.search(gr, a, b, nodes)
                    if not path:
                        break
                    ops = rf.path_to_ops(gr, path, net, w, self.rules)
                    cuts = rf.pour_cuts(self.obs, ops, net, self.rules)
                    if hit is None or not cuts:
                        hit = (ops, path, gr, cuts)
                    if not cuts:
                        break
                    self.obs.guards += [
                        (zn, ly, pk, zc) for _, ly, pk, zn, zc in cuts]
                if hit:
                    ops, path, gr, cuts = hit
                    if cuts:
                        self.cuts.append((net, cuts))
                        print(f"mazeroute: {net}'s route {rf.cut_note(cuts)}",
                              file=sys.stderr)
                    return ops, path, gr
                self.tried.append(name + (
                    ": stopped at the node limit" if gr.gave_up
                    else ": no path"))
                if not gr.gave_up:
                    self.shut = self._shut(gr, net, a, b, w)
                    if any(s["closed"] for s in self.shut.values()):
                        break
            return None
        finally:
            self.obs.guards = held

    def _shut(self, gr, net, a, b, w) -> dict:
        """Where side a's and side b's free cells end on a grid with no path
        (#1960), as {"a": {...}, "b": {...}}:
        closed  no way out reaches the window's border
        held    nor gets past the margin round the side: it can't leave
        bare    the side has no free cell of its own at all
        by      {layer: what is along the rim, most of it first}
        no_via  the way out has fewer layers than the net may use
        A side with a plane is left out: it leaves by any via."""
        labels, find, at_a, at_b = rf.free_regions(gr)
        root = np.array([find(x) for x in range(
            max(int(lab.max()) for lab in labels) + 1)])
        out: dict = {}
        for key, side, plane, ins, at in (
                ("a", a, gr.a_plane, gr.in_a, at_a),
                ("b", b, gr.b_plane, gr.in_b, at_b)):
            if any(plane):
                continue
            region = [np.isin(root[lab], list(at)) & (lab > 0)
                      for lab in labels]
            bare = not any(r.any() for r in region)
            closed = not any(r[[0, -1]].any() or r[:, [0, -1]].any()
                             for r in region)
            x0, y0, x1, y1 = _side_union(side).bounds
            held = closed and max(x1 - x0, y1 - y0) < 10.0
            by: dict = {}
            for k, layer in enumerate(gr.layers):
                blk = np.frombuffer(gr.blk[k], np.uint8).reshape(
                    gr.ny, gr.nx) > 0
                rim = (np.frombuffer(ins[k], np.uint8).reshape(gr.ny, gr.nx)
                       > 0) if bare else blk & ndimage.binary_dilation(
                           region[k], np.ones((3, 3), bool))
                jj, ii = np.nonzero(region[k])
                if held and len(ii):
                    held = (gr.x0 + ii.min() * gr.g > x0 - self.margin
                            and gr.x0 + ii.max() * gr.g < x1 + self.margin
                            and gr.y0 + jj.min() * gr.g > y0 - self.margin
                            and gr.y0 + jj.max() * gr.g < y1 + self.margin)
                if rim.any():
                    by[layer] = self._along(gr, net, layer, rim, w)
            out[key] = {"closed": closed, "held": held, "bare": bare,
                        "by": by, "no_via": not bare and any(
                            not r.any() for r in region),
                        "cells": sum(int(r.sum()) for r in region)}
        return out

    def _along(self, gr, net, layer, rim, w) -> list:
        """What keeps the net's track off the rim's cells on layer: other
        nets, the board edge, a rule area; those by most of it first."""
        jj, ii = np.nonzero(rim)
        step = max(1, len(ii) // FRONTIER_POINTS)
        pts = shapely.points(gr.x0 + ii[::step] * gr.g,
                             gr.y0 + jj[::step] * gr.g)
        near = box(*shapely.total_bounds(pts)).buffer(1.0)
        slack = w / 2 + gr.g
        why: dict = {}

        def add(name, shape, reach):
            hit = shapely.dwithin(shape, pts, reach + slack)
            if hit.any():
                why[name] = why.get(name, False) | hit

        for it in self.obs.near(near):
            if it.net == net or net in it.tied:
                continue
            name = it.net or (f"{it.ref}'s copper" if it.ref
                              else "copper with no net")
            if layer in it.layers:
                add(name, it.shape, it.half + self.rules.clr(net, it.net))
            elif it.hole is not None:
                add(name if it.net else "a hole", it.hole,
                    self.rules.hole_clearance + self.rules.margin)
        for znet, ly, poly in self.obs.fills_near(near):
            if ly == layer and znet != net and self.obs.is_wall(znet):
                add(f"{znet}'s pour", poly, 0.0)
        for ra in self.bg.rule_areas + self.bg.footprint_rule_areas:
            if layer in ra["layers"] and not ra["outline"].is_empty:
                add("a rule area", ra["outline"], self.rules.margin)
        edge = self.bg.outline
        if edge is not None and not edge.is_empty:
            add("the board edge", edge.boundary,
                self.rules.edge_clearance + self.rules.margin)
        return sorted(why, key=lambda n: (-int(why[n].sum()), n))

    def why_not(self, net, a: str, b: str) -> str:
        """The last find's None in words: which end can't leave and what
        holds it, or what is in the way between, then the windows."""
        def names(by):
            return "; ".join(
                ", ".join(ns[:4]) + (f" and {len(ns) - 4} more"
                                     if len(ns) > 4 else "") + f" on {ly}"
                for ly, ns in by.items() if ns) or "nothing it can name"

        held = [(end, self.shut[k]) for k, end in (("a", a), ("b", b))
                if self.shut.get(k, {}).get("held")]
        said = []
        for end, s in held:
            said.append(f"{end} can't get out on any layer: " + (
                "no track fits on it" if s["bare"] else "held in") + " by "
                + names(s["by"]) + (", with no room for a via"
                                    if s["no_via"] else ""))
        if held:
            said.append("move the part or what holds it, or give the net"
                        " another layer")
        elif self.shut:
            s = min(self.shut.values(), key=lambda s: (not s["closed"],
                                                       s["cells"]))
            said.append("both ends get out and the way between them is"
                        " blocked: by " + names(s["by"]))
        return "; ".join(said + ["searched " + ", ".join(self.tried)])

    def commit(self, ops: list) -> None:
        """Later routes keep clear of these."""
        self._conn += 1
        self.obs.added.extend(rf.ops_items(ops, self._conn,
                                           self.bg.copper_layers))

    def route(self, net, a, b, width=None, pull=False) -> list:
        """One route from END a to END b, committed, as route_edit ops.
        pull: straighten the grid's staircase (pulled_ops)."""
        sa, sb = self.end(a, net), self.end(b, net)
        hit = self.find(net, sa, sb, width)
        if hit is None:
            raise CheckError(f"route {net} {a} -> {b}: no path on "
                             f"{self._on(net)} at the board's rules; "
                             + self.why_not(net, str(a), str(b)))
        ops = hit[0]
        if pull:
            ops = pulled_ops(hit[2], hit[1], ops,
                             width or self.rules.width(net))
        self.commit(ops)
        return ops

    def corridor(self, net, a, b, hw: float, width=None):
        """The route from a to b as a polygon: its centreline buffered by
        hw, and its vias' pads. zone_patch pours it (#926)."""
        sa, sb = self.end(a, net), self.end(b, net)
        hit = self.find(net, sa, sb, width or 2 * hw)
        if hit is None:
            raise CheckError(f"corridor {net} {a} -> {b}: no path; "
                             + self.why_not(net, str(a), str(b)))
        ops = hit[0]
        by_layer: dict = {}
        for op in ops:
            if op["op"] == "add_track":
                by_layer.setdefault(op["layer"], []).append(
                    shapely.LineString([op["start"], op["end"]]).buffer(hw))
        vias = [Point(op["at"]).buffer(op["size"] / 2) for op in ops
                if op["op"] == "add_via"]
        return ({ly: shapely.union_all(ps + vias) for ly, ps in by_layer.items()},
                ops)

    # --------------------------------------------------------- islands

    def islands(self, net: str, scraps: bool = True,
                ends: bool = False) -> list[dict]:
        """The net's copper as it stands in this router: the board's, less
        what is ripped (obs.hidden), plus what is routed (obs.added), as
        [{layer: [polygons]}]. Each island also lists its pads' count under
        the key None. scraps=False leaves out the islands of zone fill alone
        with no pad: fill a move cut off from its pads, which the refill
        redoes or KiCad's island removal drops, so no route need join it
        (#1140).
        ends=True gives what a route may end on: a via the rest of the net
        meets on one of its layers alone is left out of that layer's list
        (its other layers keep it). A route ending on it there would leave
        it met on one layer, which KiCad 10 calls dangling (via_dangling),
        and the prune can't take it while the route hangs on it; ending on
        the copper that meets it instead, the via goes (#1140: the R2A flip
        on pd_trigger, whose join ended on the disk of a via a rip had left
        on B.Cu alone). Meeting as part_repair._via_free counts it: copper
        that touches it, teardrops not; a pad or via meeting it on two or
        more layers keeps it whole. Teardrops are no end: a refill makes
        them again from the copper they flare, so a route ending in one
        alone is left hanging, or on the via the teardrop flares (#1140:
        with only the via left out, that join ended in the via's B.Cu
        teardrop, inside its disk and 0.26 mm off the track's centre line,
        so it held the via again). They still join their island, so
        islands and pad counts are as without."""
        cu = list(self.bg.copper_layers)
        pieces: list[tuple[frozenset, object, bool, bool]] = []
        vias: list[int] = []         # the pieces that are vias
        tear: set = set()            # teardrop fill: meets no via
        for it in self.obs.items + self.obs.added:
            if it.net != net or (it.uuid and it.uuid in self.obs.hidden):
                continue
            shape = it.shape.buffer(it.half, quad_segs=4) if it.half \
                else it.shape
            if it.hole is not None:
                shape = shapely.union(shape, it.hole)
            ly = frozenset(it.layers) & frozenset(cu)
            if ly and not shape.is_empty:
                is_pad = it.uuid is None and it.conn < 0 \
                    and it.shape.geom_type == "Polygon" and not it.tied
                if it.hole is not None and it.half > 0:
                    vias.append(len(pieces))
                pieces.append((ly, shape, is_pad, False))
        tds = getattr(self.obs, "fill_teardrop", ())
        for k, (znet, layer, poly) in enumerate(self.obs.fills):
            if znet == net:
                if k < len(tds) and tds[k]:
                    tear.add(len(pieces))
                pieces.append((frozenset({layer}), poly, False, True))
        parent = list(range(len(pieces)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        tree = shapely.STRtree([p[1] for p in pieces]) if pieces else None
        for i, (ly, shape, _, _) in enumerate(pieces):
            for j in tree.query(shape, predicate="intersects"):
                j = int(j)
                if j > i and ly & pieces[j][0]:
                    parent[find(j)] = find(i)
        alone: dict[int, str] = {}   # via -> the one layer it is met on
        for i in vias if ends else ():
            met: set = set()
            for j in tree.query(pieces[i][1], predicate="intersects"):
                both = pieces[i][0] & pieces[int(j)][0]
                if int(j) == i or int(j) in tear or not both:
                    continue
                if len(both) > 1:
                    break
                met |= both
            else:
                if len(met) == 1:
                    alone[i] = next(iter(met))
        groups: dict[int, dict] = {}
        live: set = set()
        for i, (ly, shape, is_pad, is_fill) in enumerate(pieces):
            r = find(i)
            g = groups.setdefault(r, {None: 0})
            g[None] += is_pad
            if not is_fill:
                live.add(r)
            if ends and i in tear:
                continue
            for layer in ly:
                if alone.get(i) != layer:
                    g.setdefault(layer, []).append(shape)
        return [g for r, g in groups.items() if scraps or r in live]

    def join_islands(self, net: str, want: int, near=None,
                     width=None) -> list:
        """Route between the net's islands until it has at most `want`,
        nearest pair first (to `near`'s centre when given); committed ops.
        Islands without a pad join too: a ripped track leaves stubs that
        would hang dead otherwise; an island of zone fill alone does not
        (islands scraps=False). Each pair is tried in a window round its
        smaller island first, the rest of the net cut to it, then over the
        whole of the net as before: a net with a plane spans the board, and
        a grid of the whole board for every try cost minutes (#1140)."""
        ops: list = []
        for _ in range(64):
            isl = self.islands(net, scraps=False, ends=True)
            if len(isl) <= want:
                return ops
            sides = [{k: v for k, v in i.items() if k is not None}
                     for i in isl]
            polys = [_side_union(s) for s in sides]
            best = None
            for i in range(len(isl)):
                for j in range(i + 1, len(isl)):
                    d = polys[i].distance(polys[j])
                    if near is not None:
                        d += polys[i].distance(near) + polys[j].distance(near)
                    if best is None or d < best[0]:
                        best = (d, i, j)
            _, i, j = best
            hit = self._join_near(net, sides, polys, i, j, width)
            if hit is None:
                others = _merge(*[s for k, s in enumerate(sides) if k != i])
                hit = self.find(net, sides[i], others, width)
            if hit is None:
                hit = self.find(net, sides[j], _merge(
                    *[s for k, s in enumerate(sides) if k != j]), width)
            if hit is None:
                x, y = polys[j].representative_point().coords[0]
                raise CheckError(f"{net}: {len(isl)} islands, no path joins"
                                 f" them on {self._on(net)}; " + self.why_not(
                                     net, f"the piece at ({x:.2f}, {y:.2f})",
                                     f"the rest of {net}"))
            self.commit(hit[0])
            ops += hit[0]
        raise CheckError(f"{net}: islands won't join")

    def _join_near(self, net, sides, polys, i, j, width):
        """join_islands' local try: from the smaller of islands i and j to
        the rest of the net cut to a box round it, wide enough to hold the
        other island's nearest copper and a margin past it; None when the
        box would hold the whole net (the full try is the same) or no path
        is found in it."""
        whole = shapely.union_all(polys).bounds
        gap = polys[i].distance(polys[j])
        for a in sorted((i, j), key=lambda k: _bounds_area(polys[k])):
            x0, y0, x1, y1 = polys[a].bounds
            r = gap + self.margin
            win = box(x0 - r, y0 - r, x1 + r, y1 + r)
            if win.covers(box(*whole)):
                continue
            rest = _clip(_merge(*[s for k, s in enumerate(sides) if k != a]),
                         win)
            if rest:
                hit = self.find(net, sides[a], rest, width, whole=False)
                if hit is not None:
                    return hit
        return None

    # --------------------------------------------------------- reroute

    def rippable(self, it, net: str, keep=()) -> bool:
        """A board track or via reroute may take up: another signal net's,
        at no more than its rule width. Power and pour nets, nets with a
        width rule, `keep`, and copper drawn wider than its net's width
        (someone sized it) stay."""
        from check_testpoints import is_power

        if not it.uuid or it.uuid in self.obs.hidden or it.net == net \
                or it.net in self.keep_nets or it.net in keep \
                or is_power(it.net):
            return False
        return it.hole is not None \
            or 2 * it.half <= self.rules.width(it.net) + 1e-3

    def ripped_by(self, region, net: str, keep=()) -> list:
        """Board tracks reroute may rip whose centreline crosses the box,
        and such vias with their centre in it."""
        win = box(*region)
        out = []
        for it in self.obs.items:
            if not self.rippable(it, net, keep):
                continue
            if it.hole is not None:          # a via: its centre
                if win.contains(it.shape) or win.touches(it.shape):
                    out.append(it)
            elif it.shape.intersects(win):
                out.append(it)
        return out

    def reroute(self, net, region, a=None, b=None, *, tries=REROUTE_TRIES,
                width=None, keep=(), seed: int = 0
                ) -> tuple[list, list, dict]:
        """Rip other signal nets' copper in region, route net (from END a to
        END b, or join its islands near the region), then route each ripped
        net back to as few islands as it had; in shuffled orders until one
        works (#927). Returns (removed uuids, added ops, {net: most islands
        it may end with}), with the router's state at that order's end."""
        # counted as join_islands counts them: fill scraps left out
        before = {net: len(self.islands(net, scraps=False))}
        rip = self.ripped_by(region, net, keep)
        if not rip:
            raise CheckError(
                f"reroute {net}: nothing in {list(region)} may be ripped"
                " (power, pour and width-rule nets, keep, and copper wider"
                " than its net's width stay)")
        victims = list(dict.fromkeys(it.net for it in rip))
        for v in victims:
            before[v] = len(self.islands(v, scraps=False))
        uuids = [it.uuid for it in rip]
        held_hidden, held_added, held_conn = set(self.obs.hidden), \
            list(self.obs.added), self._conn
        rng = random.Random(seed)
        order = list(victims)
        why = []
        near = box(*region)
        for t in range(max(1, tries)):
            self.obs.hidden = held_hidden | set(uuids)
            self.obs.added = list(held_added)
            self._conn = held_conn
            ops: list = []
            try:
                if a is not None and b is not None:
                    ops += self.route(net, a, b, width)
                else:
                    ops += self.join_islands(net, before[net] - 1, near,
                                             width)
                for v in order:
                    ops += self.join_islands(v, before[v], near)
                return uuids, ops, {**{v: before[v] for v in victims},
                                    net: max(1, before[net] - 1)}
            except CheckError as e:
                why.append(f"order {t + 1} ({', '.join(order) or '-'}): {e}")
                rng.shuffle(order)
        self.obs.hidden, self.obs.added, self._conn = \
            held_hidden, held_added, held_conn
        raise CheckError(f"reroute {net} in {list(region)}: no order routes"
                         f" it and every ripped net back: " + "; ".join(why))

    # ----------------------------------------------------------- group

    def group(self, jobs: list[dict], *, iterations: int = GROUP_ITERS,
              log=None) -> list:
        """PathFinder (#928): route every job ({net, from, to, [width]})
        on one shared grid; a cell another job's route keeps it out of
        costs more each round, and a cell shared at a round's end keeps a
        history price, until no two routes share a cell. A via keeps its
        own, wider distance from the others' vias and tracks (#2090).
        Committed ops, all jobs; CheckError (with the rounds' best) when no
        round is clean."""
        if not jobs:
            return []
        prepared = []
        for jb in jobs:
            net = jb["net"]
            sa, sb = self.end(jb["from"], net), self.end(jb["to"], net)
            w = jb.get("width") or self.rules.width(net)
            prepared.append((net, sa, sb, w))
        bounds = shapely.union_all(
            [shapely.union_all([_side_union(a), _side_union(b)])
             for _, a, b, _ in prepared]).bounds
        win = (bounds[0] - self.margin, bounds[1] - self.margin,
               bounds[2] + self.margin, bounds[3] + self.margin)
        grids = [self.grid(net, a, b, win, w) for net, a, b, w in prepared]
        gr0 = grids[0]
        K, ny, nx = len(self.layers), gr0.ny, gr0.nx
        # a grid has only the layers its net may use (#1140): its layer kk
        # is the router's lk[n][kk]
        lk = [[self.layers.index(ly) for ly in gr.layers] for gr in grids]
        base = [[np.frombuffer(c, np.float64).reshape(ny, nx).copy()
                 for c in gr.cost] for gr in grids]
        # search() blocks the spots of its own too-close vias in the grid; the
        # next round's prices give another route, so it starts without them
        blk = [list(gr.blk) for gr in grids]
        hist = [np.zeros((ny, nx)) for _ in range(K)]
        g = self.g
        size, drill = (max(gr.via[q] for gr in grids) for q in (0, 1))

        def reach(n, m):
            """How far, in cells, net n's copper centres stay from net m's:
            (track to track, n's track to m's via, n's via to m's track, via
            to via), at the pair's clearance and the board's hole rules."""
            (na, wa), (nb, wb) = [(prepared[q][0], prepared[q][3])
                                  for q in (n, m)]
            c = self.rules.clr(na, nb)
            barrel = max(size / 2 + c, drill / 2
                         + self.rules.hole_clearance + self.rules.margin)
            vias = max(size + c, drill + self.rules.margin
                       + self.rules.hole_to_hole)
            return tuple(max(1.0, d / g) for d in (
                (wa + wb) / 2 + c, barrel + wa / 2, barrel + wb / 2, vias))

        def near(m, d):
            """m with the cells nearer than d cells to it: two centres
            exactly d apart are legal."""
            if not m.any():
                return m
            r = int(math.ceil(d))
            yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
            return ndimage.binary_dilation(m, xx * xx + yy * yy < d * d - 1e-6)

        def cells(path, n):
            """The path's track cells on each of the router's layers, and its
            via cells."""
            line = [np.zeros((ny, nx), bool) for _ in range(K)]
            via = np.zeros((ny, nx), bool)
            for (i, j, k), nxt in zip(path, path[1:] + [None]):
                if k >= 0:
                    line[lk[n][k]][j, i] = True
                if k < 0 or (nxt is not None and nxt[2] != k):
                    via[j, i] = True
            return line, via

        kept: dict = {}      # m -> {reach: zones}, for m's present path

        def zones(n, m):
            """Where route m keeps net n out: per layer for n's tracks, and
            one map for n's vias, which join every layer."""
            d = reach(n, m)
            if d not in kept[m]:
                line, via = taken[m]
                at_via = near(via, d[1])
                kept[m][d] = (
                    [near(x, d[0]) | at_via for x in line],
                    near(np.logical_or.reduce(line), d[2]) | near(via, d[3]))
            return kept[m][d]

        paths: list = [None] * len(prepared)
        taken: list = [None] * len(prepared)     # their cells
        best = None
        pres = PRES_START
        for it in range(max(1, iterations)):
            for n, (net, a, b, w) in enumerate(prepared):
                occ = [np.zeros((ny, nx)) for _ in range(K)]
                no_via = np.zeros((ny, nx), bool)
                for m in range(len(prepared)):
                    if m != n and taken[m] is not None:
                        tracks, vias = zones(n, m)
                        no_via |= vias
                        for k in range(K):
                            occ[k] += tracks[k]
                gr = grids[n]
                gr.blk = list(blk[n])
                gr.cost = [array("d", (base[n][kk] * (1 + hist[k])
                                       * (1 + pres * occ[k])).tobytes())
                           for kk, k in enumerate(lk[n])]
                path = self.search(gr, a, b)
                if path is None:
                    raise CheckError(f"route_group {net}: no path even with"
                                     " the other nets ignored")
                if (cells(path, n)[1] & no_via).any():
                    # the search prices no via by its cell (#2090): ask for a
                    # path with every via clear of the others, and keep this
                    # one, counted as shared, when there is none
                    vblk = gr.vblk
                    gr.vblk = (np.frombuffer(vblk, np.uint8)
                               | no_via.ravel()).tobytes()
                    gr.blk = list(blk[n])
                    path = self.search(gr, a, b) or path
                    gr.vblk = vblk
                # as path_to_ops lays it, close vias merged
                path = rf._merged(gr, path, self.rules)
                paths[n], taken[n], kept[n] = path, cells(path, n), {}
            shared = 0
            for n in range(len(prepared)):
                line, via = taken[n]
                for m in range(len(prepared)):
                    if m == n:
                        continue
                    tracks, vias = zones(n, m)
                    for k in range(K):
                        hit = line[k] & tracks[k] | via & vias
                        if hit.any():
                            shared += int(hit.sum())
                            hist[k] += HIST_STEP * hit
            if log:
                log(f"route_group round {it + 1}: {shared} shared cells")
            if best is None or shared < best[0]:
                best = (shared, list(paths), it + 1)
            if shared == 0:
                break
            pres *= PRES_GROW
        shared, paths, rounds = best
        if shared:
            raise CheckError(
                f"route_group: {len(jobs)} nets still share {shared} cells"
                f" after {iterations} rounds (best round {rounds})")
        ops: list = []
        for n, (net, _, _, w) in enumerate(prepared):
            job_ops = rf.path_to_ops(grids[n], paths[n], net, w, self.rules)
            self.commit(job_ops)
            ops += job_ops
        self.rounds = rounds
        return ops


# --------------------------------------------------------- string pulling

def _sight(gr, k: int, c0, c1) -> bool:
    """True when a track centre may run straight from cell c0 to cell c1 on
    layer k: every cell round each sample along the way (a quarter cell
    apart) is free in the search grid, which already holds the width and
    clearance."""
    blk = gr.blk[k]
    n = max(1, int(math.ceil(4 * math.hypot(c1[0] - c0[0], c1[1] - c0[1]))))
    for s in range(n + 1):
        x = c0[0] + (c1[0] - c0[0]) * s / n
        y = c0[1] + (c1[1] - c0[1]) * s / n
        for i in {math.floor(x), math.ceil(x)}:
            for j in {math.floor(y), math.ceil(y)}:
                if not (0 <= i < gr.nx and 0 <= j < gr.ny) \
                        or blk[j * gr.nx + i]:
                    return False
    return True


def pulled_ops(gr, path, ops: list, width: float) -> list:
    """ops with each layer run's tracks redrawn as the fewest straight
    pieces the grid allows (#1042). A grid path that runs off the eight
    directions is a staircase of steps shorter than the track is wide; their
    end caps overlap, so check_current's netconn sees a loop where there is
    one line and can no longer call it a leaf branch. Run ends stay where
    they were (the vias and the pads), so ops' vias are kept as they are.
    A straight stretch of the path is always one piece. A run through a
    neck cell (gr.neck) is left alone."""
    neck = getattr(gr, "neck", None) or {}
    runs: list[list] = []
    for q in path:
        if q[2] == -1:
            runs.append([])
            continue
        if runs and runs[-1] and runs[-1][-1][2] == q[2]:
            runs[-1].append(q)
        else:
            runs.append([q])
    tracks = [op for op in ops if op["op"] == "add_track"]
    if not tracks:
        return ops
    net = tracks[0]["net"]
    out = []
    for run in (r for r in runs if len(r) > 1):
        k = run[0][2]
        if any((k, q[1] * gr.nx + q[0]) in neck for q in run):
            return ops
        step = [(b[0] - a[0], b[1] - a[1]) for a, b in zip(run, run[1:])]
        pts = [run[0]]
        i = 0
        while i < len(run) - 1:
            j = i + 1
            # a stretch the path itself runs straight along is clear by
            # construction; _sight's rounding may not see that hugging a
            # keepout edge
            while j + 1 < len(run) and (
                    all(d == step[i] for d in step[i:j + 1])
                    or _sight(gr, k, run[i], run[j + 1])):
                j += 1
            pts.append(run[j])
            i = j
        # the greedy pass bends where it first loses sight; a bend whose
        # neighbours see each other is not needed
        m = 1
        while m < len(pts) - 1:
            if _sight(gr, k, pts[m - 1], pts[m + 1]):
                del pts[m]
                m = max(1, m - 1)
            else:
                m += 1
        for q0, q1 in zip(pts, pts[1:]):
            if q0[:2] != q1[:2]:
                out.append({"op": "add_track", "start": list(gr.xy(*q0[:2])),
                            "end": list(gr.xy(*q1[:2])), "width": width,
                            "layer": gr.layers[k], "net": net})
    return out + [op for op in ops if op["op"] != "add_track"]

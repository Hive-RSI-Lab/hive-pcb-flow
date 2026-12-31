#!/usr/bin/env python3
"""Joint reroute of a small window: open connections and the routes in their
way are searched together (negotiated congestion), so a pin that several
finished tracks box in gets out when those tracks can move.

route_finish takes one connection at a time and rips a few nets for it. Here
every movable net in the window is a price, not a wall: a net crosses another
at a cost that rises each round, the crossed one looks for another way, and
the rounds end when none cross. Tracks and vias lying wholly inside the window
may move; protected, pour, rule-sized, paired and locked copper stays, and so
does everything that reaches outside it.

The board is swapped only when it ends with fewer open connections and no new
DRC error. Exit: 0 improved, 1 not improved (board untouched), 2 bad input.
"""
from __future__ import annotations

import argparse
import copy
import ctypes
import dataclasses
import hashlib
import json
import math
import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import Point, box
from shapely.strtree import STRtree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import route_finish as rf  # noqa: E402
from route_finish import (  # noqa: E402
    CheckError, checklib, env, geom, kc, routelib)

P = ctypes.c_void_p


def load_c():
    src = Path(__file__).with_name("route_spot.c")
    tag = hashlib.sha1(src.read_bytes()).hexdigest()[:12]
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "hwde"
    so = cache / f"route_spot-{tag}.so"
    if not so.exists():
        cache.mkdir(parents=True, exist_ok=True)
        tmp = so.with_suffix(f".{os.getpid()}.tmp")
        subprocess.run(["cc", "-O2", "-shared", "-fPIC", str(src), "-lm",
                        "-o", str(tmp)], check=True, capture_output=True)
        tmp.replace(so)
    lib = ctypes.CDLL(str(so))
    d, i, f = ctypes.c_double, ctypes.c_int, ctypes.c_float
    lib.spot_stamp.argtypes = [i, i, d, d, d, d, d, f, P, P, ctypes.c_int32]
    lib.spot_stamp.restype = None
    lib.spot_route.argtypes = [i, i, i, P, P, P, P, P, P, P, P, d, d, P, P,
                               P, P, P]
    return lib


def ptr(a):
    return None if a is None else a.ctypes.data


class Spot:
    def __init__(self, bg, rules, window, layers, grid, movable, opens,
                 wall_nets=(), via_cost_mm=1.5, log=print, same=False,
                 spokes=()):
        """`same`: a net is laid at the width most of its track has and at its
        largest via, over all of the net: the piece that moves may be its
        narrow one, or have no via. Else at its narrowest movable track and
        the via floor, which gets more of them through. `spokes`: the (ref, pad
        number, layer) whose thermal spokes no route may cut."""
        self.lib = load_c()
        self.rules, self.g, self.log = rules, grid, log
        self.win, self.layers = window, layers
        self.copper = bg.copper_layers
        self.via_steps = via_cost_mm / grid
        self.moved = {}                     # net -> uuids lifted if rerouted
        for it in [*bg.tracks_of(), *bg.vias_of()]:
            if it.uuid in movable:
                self.moved.setdefault(it.net, []).append(it.uuid)
        self.bg2 = copy.copy(bg)            # the board with those lifted
        self.bg2._tracks = [t for t in bg._tracks if t.uuid not in movable]
        self.bg2._vias = [v for v in bg._vias if v.uuid not in movable]
        self.bg2._union_cache = {}
        self.obs = rf.Obstacles(self.bg2, spokes=spokes)
        self.obs.cells = {}
        self.obs.wall_nets |= set(wall_nets)
        self.items = {}                     # net -> its movable Items now
        for it in rf.Obstacles(bg, links=False).items:
            if it.uuid in movable:
                self.items.setdefault(it.net, []).append(it)
        self.was = dict(self.items)         # and before anything moved
        self.ops = {}                       # net -> ops, once rerouted
        self.failed = {}
        self.grids, self.terms, self.ends = {}, {}, {}
        self.widths, self.vias = {}, {}
        had = {}                            # net -> {width: mm of it}
        for t in bg._tracks:
            if t.uuid in movable or same and t.net in self.moved:
                ws = had.setdefault(t.net, {})
                ws[t.width] = ws.get(t.width, 0.0) + t.length
        for net, ws in had.items():
            self.widths[net] = max(
                w for w in ws if 2 * sum(mm for x, mm in ws.items() if x >= w)
                >= sum(ws.values())) if same else min(ws)
        for v in bg._vias if same else ():
            if v.net in self.moved:
                self.vias[v.net] = tuple(map(max, (v.diameter, v.drill),
                                             self.via(v.net)))
        self.bg, self.opens = bg, opens
        self.hist = None
        self.ids = 0

    # ------------------------------------------------------- per-net data
    def width(self, net):
        """What the net has in the window now, or its floor."""
        return max(self.rules.width_floor(net), self.widths.get(net, 0.0))

    def via(self, net):
        """The via it is laid with: (size, drill)."""
        return self.vias.get(net, self.rules.via_floor)

    def grid(self, net):
        if net not in self.grids:
            gr = rf.build_grid(self.obs, self.rules, net, {}, {}, self.layers,
                               self.win, self.g, width=self.width(net),
                               via=self.via(net))
            K, N = len(gr.layers), gr.nx * gr.ny
            blk = np.frombuffer(b"".join(gr.blk), np.uint8).copy()
            cost = np.concatenate([np.frombuffer(c, np.float64)
                                   for c in gr.cost]).astype(np.float32)
            vblk = np.frombuffer(gr.vblk, np.uint8).copy()
            gr = dataclasses.replace(gr, cost=[], in_a=[], in_b=[])
            if gr.layers != self.layers:
                raise CheckError(f"{net}: layers banned; not handled here")
            self.grids[net] = gr, blk, vblk, cost
            if self.hist is None:
                self.hist = np.zeros(K * N, np.float32)
                self.vhist = np.zeros(N, np.float32)
                self.mark = np.zeros((K + 1, N), np.int32)
        return self.grids[net]

    def terminals(self, net):
        """Island groups to join: what was one island before the lift, plus
        the opens inside the window."""
        if net in self.terms:
            return self.terms[net]
        old = rf.net_islands(self.bg, net)
        new = rf.net_islands(self.bg2, net)
        up = list(range(len(old)))

        def find(i):
            while up[i] != i:
                i = up[i]
            return i
        for pr in self.opens.get(net, []):
            a, b = (rf.pick_island(old, pr[s].get("pos"), pr[s].get("msg", ""))
                    for s in "ab")
            if a is not None and b is not None:
                up[find(a)] = find(b)
        cu = [{ly: shapely.union_all(ps) for ly, ps in o.items()} for o in old]
        groups = {}
        for isl in new:
            ly, ps = next(iter(isl.items()))
            pt = ps[0].representative_point()
            for i, o in enumerate(cu):
                if ly in o and o[ly].distance(pt) < 1e-3:
                    groups.setdefault(find(i), []).append(isl)
                    break
        self.terms[net] = [v for v in groups.values() if len(v) > 1]
        return self.terms[net]

    def cells(self, gr, isl):
        N = gr.nx * gr.ny
        X, Y = np.meshgrid(gr.x0 + np.arange(gr.nx) * gr.g,
                           gr.y0 + np.arange(gr.ny) * gr.g)
        K = len(gr.layers)          # the last N cells: its copper on planes
        out = np.zeros((K + 1) * N, np.uint8)
        for ly, ps in isl.items():
            k = gr.layers.index(ly) if ly in gr.layers else K
            out[k * N:(k + 1) * N] |= shapely.contains_xy(
                shapely.union_all(ps), X, Y).ravel()
        return out

    def stamp(self, gr, it, r, val, arr, k, idn):
        c = it.shape.coords
        a, b = c[0], c[-1]
        N = gr.nx * gr.ny
        self.lib.spot_stamp(
            gr.nx, gr.ny, (a[0] - gr.x0) / gr.g, (a[1] - gr.y0) / gr.g,
            (b[0] - gr.x0) / gr.g, (b[1] - gr.y0) / gr.g, r / gr.g, val,
            ptr(arr) + (max(k, 0) * N * 4), ptr(self.mark[k]), idn)

    def reach(self, net, w, it):
        """(for a track centre, for a via centre) off another net's item."""
        ru = self.rules
        c = ru.clr(net, it.net)
        vs, vd = self.via(net)
        t = it.half + w / 2 + c
        v = it.half + max(vs / 2 + c, vd / 2 + ru.hole_clearance + ru.margin)
        if it.hole is not None:
            hr = (it.hole.bounds[2] - it.hole.bounds[0]) / 2
            t = max(t, hr + ru.hole_clearance + w / 2 + ru.margin)
            v = max(v, hr + ru.h2h(it) + vd / 2 + ru.margin)
        return t, v

    # -------------------------------------------------------------- search
    def route(self, net, pres):
        """Reroute the whole net against the others' present routes."""
        gr, blk, vblk0, base = self.grid(net)
        K, N, w = len(gr.layers), gr.nx * gr.ny, self.width(net)
        occ, vocc = np.zeros(K * N, np.float32), np.zeros(N, np.float32)
        for m, its in self.items.items():
            if m == net:
                continue
            self.ids += 1
            for it in its:
                t, v = self.reach(net, w, it)
                for k, ly in enumerate(gr.layers):
                    if ly in it.layers:
                        self.stamp(gr, it, t, 1.0, occ, k, self.ids)
                self._vstamp(gr, it, v, vocc)
        cost = (base + self.hist) * (1 + pres * occ)
        vcost = self.vhist + self.via_steps * pres * 0.5 * vocc
        vblk = vblk0.copy()
        view = dataclasses.replace(
            gr, cost=[cost[k * N:(k + 1) * N] for k in range(K)])
        ops, bad = [], 0
        hh = self.rules.h2h() + self.via(net)[1] + self.rules.margin
        if net not in self.ends:
            self.ends[net] = [[self.cells(gr, isl) for isl in group]
                              for group in self.terminals(net)]
        for left in self.ends[net]:
            left = list(left)
            left.sort(key=lambda a: -int(a.sum()))
            seen = [a for a in left if a.any()]
            bad += len(left) - len(seen)
            if len(seen) < 2:
                continue
            src, left = seen[0].copy(), seen[1:]
            while left:
                dst = np.zeros_like(src)
                for a in left:
                    dst |= a
                flat = dst.reshape(K + 1, gr.ny, gr.nx).any(0)
                js, iis = np.nonzero(flat)
                bx = np.array([iis.min(), js.min(), iis.max(), js.max()], np.int32)
                prev = np.zeros(K * N, np.int32)
                found, drop, tot = (ctypes.c_int32(), ctypes.c_int(),
                                    ctypes.c_double())
                rc = self.lib.spot_route(
                    gr.nx, gr.ny, K, ptr(blk), ptr(vblk), ptr(cost), ptr(vcost),
                    ptr(src), ptr(dst), ptr(src) + K * N, ptr(dst) + K * N,
                    self.via_steps, hh / gr.g,
                    ptr(bx), ptr(prev), ctypes.addressof(found),
                    ctypes.addressof(drop), ctypes.addressof(tot))
                if rc == 4:
                    raise MemoryError("route_spot")
                if rc:
                    bad += len(left)
                    break
                end = -2 - found.value if drop.value else found.value
                path = rf._walk_back(gr, end, prev.tolist())
                if end < 0:                 # through a via into its plane
                    end = K * N + (-2 - end) % N
                path = rf.unbend(view, path)
                new = rf.path_to_ops(gr, path, net, w, self.rules)
                ops += new
                for i, j, k in path:
                    if k >= 0:
                        src[k * N + j * gr.nx + i] = 1
                for op in new:
                    if op["op"] == "add_via":
                        i, j = (round((op["at"][0] - gr.x0) / gr.g),
                                round((op["at"][1] - gr.y0) / gr.g))
                        src[j * gr.nx + i:K * N:N] = 1
                        r = int(hh / gr.g) + 1
                        jj, ii = np.ogrid[-r:r + 1, -r:r + 1]
                        for dj, di in np.argwhere(
                                ii * ii + jj * jj < (hh / gr.g) ** 2) - r:
                            if 0 <= j + dj < gr.ny and 0 <= i + di < gr.nx:
                                vblk[(j + dj) * gr.nx + i + di] = 1
                still = []
                for a in left:
                    if a[end]:
                        src |= a
                    else:
                        still.append(a)
                left = still
        self.ops[net] = ops
        self.items[net] = rf.ops_items(ops, 0, self.copper)
        if bad:
            self.failed[net] = bad
        else:
            self.failed.pop(net, None)

    def boxed(self, net, reach=0.6):
        """The nets of the copper that stays, nearest the net's pieces that
        no route reached: what to free or move by hand."""
        out = Counter()
        for group in self.terminals(net):
            small = min(group, key=lambda o: sum(
                p.area for ps in o.values() for p in ps))
            for ly, ps in small.items():
                at = shapely.union_all(ps).buffer(reach)
                for it in self.obs.items:
                    if (it.net != net and ly in it.layers and it.kind != "pad"
                            and it.shape.intersects(at)):
                        out[f"{it.net} {it.kind}"] += 1
        return dict(out.most_common(6))

    def _vstamp(self, gr, it, r, arr):
        c = it.shape.coords
        a, b = c[0], c[-1]
        self.lib.spot_stamp(
            gr.nx, gr.ny, (a[0] - gr.x0) / gr.g, (a[1] - gr.y0) / gr.g,
            (b[0] - gr.x0) / gr.g, (b[1] - gr.y0) / gr.g, r / gr.g, 1.0,
            ptr(arr), ptr(self.mark[len(gr.layers)]), self.ids)

    # ----------------------------------------------------------- conflicts
    def conflicts(self, only=None):
        """[(item, item)] of two nets too close, at least one rerouted (and
        one of them `only`, when named)."""
        its = [it for v in self.items.values() for it in v]
        if not its:
            return []
        tree = STRtree([it.shape for it in its])
        ru, out = self.rules, []
        far = max(it.half for it in its) + 1.0
        for i, a in enumerate(its):
            if only is not None and a.net != only:
                continue
            for j in tree.query(a.shape.buffer(a.half + far)):
                b = its[j]
                if (j <= i and only is None) or a.net == b.net or not (
                        a.net in self.ops or b.net in self.ops):
                    continue
                d = a.shape.distance(b.shape)
                need = -1.0
                if a.layers & b.layers:
                    need = a.half + b.half + ru.clr(a.net, b.net)
                for p, q in ((a, b), (b, a)):
                    if p.hole is not None and p.layers & q.layers:
                        hr = (p.hole.bounds[2] - p.hole.bounds[0]) / 2
                        need = max(need, hr + q.half + ru.hole_clearance
                                   + ru.margin)
                if a.hole is not None and b.hole is not None:
                    need = max(need, sum(
                        (h.bounds[2] - h.bounds[0]) / 2
                        for h in (a.hole, b.hole)) + ru.h2h(a, b) + ru.margin)
                if d < need - 1e-4:
                    out.append((a, b, need))
        return out

    def note_history(self, conf, step):
        gr = next(iter(self.grids.values()))[0]
        for a, b, need in conf:
            for p, q in ((a, b), (b, a)):
                part = p.shape.intersection(q.shape.buffer(need))
                if part.is_empty:
                    continue
                self.ids += 1
                seg = (part if part.geom_type in ("Point", "LineString")
                       else p.shape)
                one = dataclasses.replace(p, shape=seg)
                if p.kind == "via":
                    self.lib.spot_stamp(
                        gr.nx, gr.ny, *(2 * [(seg.x - gr.x0) / gr.g,
                                             (seg.y - gr.y0) / gr.g]),
                        2.5, step * self.via_steps * 0.3, ptr(self.vhist),
                        ptr(self.mark[len(gr.layers)]), self.ids)
                    continue
                for k, ly in enumerate(gr.layers):
                    if ly in p.layers:
                        self.stamp(gr, one, 1.2 * gr.g, step, self.hist, k,
                                   self.ids)

    def solve(self, nets, rounds, deadline, pres=0.6, patience=None,
              even=False):
        """`pres`: what crossing another route costs in the first round.
        `patience`: give up after so many rounds without a better one, or
        once the crossings spread as no search that ended well has: past 4
        times the first round's from round 8, or past 300 and 3 times.
        `even`: a net left unreached counts no more than one still crossing.
        `last` is what the last round left, the best one or not."""
        todo, best, since, first = list(nets), None, 0, 0
        top = max(60.0, 20 * pres)
        for n in range(rounds):
            for net in todo:
                self.route(net, pres)
                if time.monotonic() > deadline:
                    break
            conf = self.conflicts()
            hit = Counter(x.net for a, b, _ in conf for x in (a, b))
            score = (len(self.failed) + len(hit), len(conf)) if even else (
                len(self.failed), len(hit), len(conf))
            self.last = conf, dict(self.failed)
            since += 1
            if best is None or score < best[0]:
                since = 0
                best = (score, dict(self.ops), dict(self.items),
                        dict(self.failed), conf)
            self.log(f"round {n + 1}: {len(conf)} crossings in {len(hit)} nets,"
                     f" {len(self.failed)} unreached, {len(self.ops)} rerouted")
            first = len(conf) if n == 0 else first
            if not conf or time.monotonic() > deadline or patience and (
                    since >= patience or len(conf) > max(300, 3 * first)
                    or n >= 7 and len(conf) > max(60, 4 * first)):
                break
            self.note_history(conf, 0.7)
            pres = min(pres * 1.35, top)
            todo = [x for x, _ in hit.most_common() if x not in ("",)]
            if n % 2:
                todo.reverse()
        _, self.ops, self.items, self.failed, conf = best
        return conf


def _ops_mm(ops, via_mm):
    """What a route costs: its track, and each via as so many mm."""
    return sum(math.dist(o["start"], o["end"]) if o["op"] == "add_track"
               else via_mm for o in ops)


def tighten(sp, bg, movable, keep, deadline, passes=3):
    """Shorten what a clean solve() left. A search ends as soon as nothing
    crosses, with neighbours pushed further than they had to be. Each rerouted
    net in turn takes its old copper back where that now fits, else a new
    route when it is shorter and still crosses nothing. `keep` nets never go
    back to the old copper."""
    via_mm = sp.via_steps * sp.g
    sp.hist[:] = 0
    sp.vhist[:] = 0
    lifted = {}
    for t in bg.tracks_of():
        if t.uuid in movable:
            lifted[t.net] = lifted.get(t.net, 0.0) + t.length
    for v in bg.vias_of():
        if v.uuid in movable:
            lifted[v.net] = lifted.get(v.net, 0.0) + via_mm
    for _ in range(passes):
        better = False
        for net in sorted(sp.ops, key=lambda n: (
                n not in keep, lifted.get(n, 0) - _ops_mm(sp.ops[n], via_mm))):
            if time.monotonic() > deadline:
                return
            ops, items = sp.ops[net], sp.items[net]
            mm = _ops_mm(ops, via_mm)
            if net not in keep and lifted.get(net, 0) <= mm + 0.01:
                _put_back(sp, net)
                sp.ops[net] = []        # conflicts() reads rerouted nets only
                clean = not sp.conflicts(net)
                del sp.ops[net]
                if clean:
                    better = True
                    continue
                sp.ops[net], sp.items[net] = ops, items
            sp.route(net, 1e3)
            if net in sp.failed or _ops_mm(sp.ops[net], via_mm) > mm - 0.05 \
                    or sp.conflicts(net):
                sp.failed.pop(net, None)
                sp.ops[net], sp.items[net] = ops, items
            else:
                better = True
        if not better:
            return


def window_opens(drc, window, nets):
    opens = {}
    for pr in rf.unconnected_pairs(drc, nets):
        if all(pr[s].get("pos") and window.contains(Point(pr[s]["pos"]))
               for s in "ab"):
            opens.setdefault(pr["net"], []).append(pr)
    return opens


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--window", required=True, help="x0,y0,x1,y1 in mm")
    rf.add_routing_args(ap)
    ap.add_argument("--protect-nets", default="")
    ap.add_argument("--free-nets", default="",
                    help="move these too, though protected or sized by a rule")
    ap.add_argument("--wall-pours", default="")
    ap.add_argument("--rounds", type=int, default=40)
    ap.add_argument("--seconds", type=float, default=600)
    ap.add_argument("--start-report", default=None)
    ap.add_argument("--work-dir", default=None)
    ap.add_argument("--out-report", default=None)
    ap.set_defaults(grid=0.05, clearance_margin=0.01, min_width=0.127)
    args = ap.parse_args(argv)
    pcb = Path(args.pcb).resolve()
    if not pcb.is_file():
        raise CheckError(f"board not found: {pcb}")
    t0 = time.monotonic()
    log = lambda s: print(f"{time.monotonic() - t0:6.1f}s {s}",  # noqa: E731
                          file=sys.stderr, flush=True)
    cli = env.find_kicad_cli()
    if cli is None:
        raise CheckError("kicad-cli not found (check_env.py)")
    import route_auto
    work = routelib.fresh_work_dir(Path(args.work_dir).resolve()
                                   if args.work_dir else pcb.parent / "route_spot")
    staged = route_auto._stage_board(pcb, work)
    if args.start_report:
        before = checklib.load_json(Path(args.start_report), "start report")
    else:
        kc.run_drc(cli, staged, refill=True, save_board=True)
        before = kc.run_drc(cli, staged, all_track_errors=True)
        (work / "start.json").write_text(json.dumps(before, default=str))
    split = lambda s: set(filter(None, (s or "").split(",")))  # noqa: E731
    bg = geom.BoardGeom.from_file(staged)
    rules = rf.board_rules(staged, bg, min_width=args.min_width,
                           margin=args.clearance_margin,
                           via_size=args.via_size, via_drill=args.via_drill)
    rules.via_in_pad_refs = frozenset(split(args.via_in_pad_refs))
    layers = rf.routable_layers(bg, args.layers)
    window = box(*map(float, args.window.split(",")))
    opens = window_opens(before, window, split(args.nets) or None)
    if not opens:
        raise CheckError("no open connection has both ends in the window")
    walls = split(args.wall_pours)
    keep = (rf.pour_nets(bg) | set(rules.net_width) | rules.sized_nets | {""}
            | rf.pair_nets(pcb) | (split(args.protect_nets) - set(opens))
            ) - split(args.free_nets)
    inner = window.buffer(-0.35, join_style="mitre")
    movable = {t.uuid for t in bg.tracks_of()
               if t.net not in keep and not t.locked and inner.contains(t.shape)}
    movable |= {v.uuid for v in bg.vias_of()
                if v.net not in keep and not v.locked
                and inner.contains(Point(v.at))}
    log(f"{len(opens)} nets open in the window, {len(movable)} movable pieces")
    sp = Spot(bg, rules, window.bounds, layers, args.grid, movable, opens,
              walls, log=log)
    stuck = {}
    order = sorted(opens, key=lambda n: min(
        Point(p["a"]["pos"]).distance(Point(p["b"]["pos"])) for p in opens[n]))
    conf = sp.solve(order, args.rounds, t0 + args.seconds)
    # what still crosses, or never got there, keeps its old copper
    for net, bad in list(sp.failed.items()):
        log(f"no way out: {net} ({bad} pieces), beside {sp.boxed(net)}")
        stuck[net] = bad
        if bad >= len(opens.get(net, [])):
            _put_back(sp, net)
    conf = sp.conflicts()
    while conf:
        hit = Counter(x.net for a, b, _ in conf for x in (a, b)
                      if x.net in sp.ops)
        net = max(hit, key=lambda n: (hit[n] + 100 * (n in opens), n))
        log(f"put back: {net} ({hit[net]} crossings)")
        _put_back(sp, net)
        conf = sp.conflicts()
    jobs = [{"net": n, "status": "routed", "ops": o, "a": None, "b": None}
            for n, o in sp.ops.items() if o]
    rip = [u for j in jobs for u in sp.moved.get(j["net"], [])]
    n0 = len(rf.unconnected_pairs(before))
    facts = {"open_before": n0, "rerouted": [j["net"] for j in jobs],
             "no_path": stuck, "kept": False}
    after, final = None, before
    if jobs:
        import route_edit
        res = route_edit.apply_ops(staged, [o for j in jobs for o in j["ops"]]
                                   + [{"op": "remove", "uuid": u} for u in rip])
        facts["laid"] = len(res)
        kc.run_drc(cli, staged, refill=True, save_board=True)
        after = kc.run_drc(cli, staged, all_track_errors=True)
        e0, e1 = rf.err_counts(before), rf.err_counts(after)
        n1 = len(rf.unconnected_pairs(after))
        new = {k: v - e0.get(k, 0) for k, v in e1.items()
               if v > e0.get(k, 0) and k != "unconnected_items"}
        facts.update(open_after=n1, new_errors=new)
        facts["kept"] = n1 < n0 and not new
        log(f"open {n0} -> {n1}, new errors {new or 'none'}")
        if facts["kept"]:
            routelib.swap_in(staged, pcb)
            final = after
    facts["seconds"] = round(time.monotonic() - t0, 1)
    return ({"script": "route_spot",
             "status": "pass" if facts["kept"] else "violations",
             "board": str(pcb), "counts": final["counts"],
             "violations": (after or before)["violations"],
             "facts": {**facts, "work_dir": str(work)}}, args.out_report)


def _put_back(sp, net):
    sp.ops.pop(net, None)
    sp.failed.pop(net, None)
    sp.items[net] = sp.was.get(net, [])


def main(argv=None) -> int:
    return checklib.cli_wrap("route_spot", lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

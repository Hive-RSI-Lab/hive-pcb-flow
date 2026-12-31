"""check_net_tie.py - copper a footprint draws itself: a net tie's joins its
pads, the rest carries a net, and no slot in it is too fine to etch (P8
verify suite).

A net-tie footprint (KiCad's net_tie_pad_groups: a Bridged solder jumper, a
NetTie, a package or antenna whose pads its copper ties) joins the pads of
each group with copper it draws itself, a graphic on a copper layer. KiCad's
connectivity ignores footprint graphics and each pad keeps its own net, so
DRC passes the board the same when that copper is gone, and the pads are
open on the board that gets built. The hit (#1008): KRT's writer moved every
net-less copper graphic to silkscreen, a footprint's included, and two
SolderJumper-3 Bridged12 boot straps on a 6-layer board lost their bridges
at the escape step; a later silk clean-up deleted them.

One error per net-tie group that the footprint's copper (its pads and its
copper graphics, layer by layer; a plated pad joins its layers) leaves in
more than one piece:
  net_tie_open   the footprint, the group's pads, the pieces they fall in
                 and the layer the bridge belongs on (the footprint's side
                 when every pad of the group is on it); `moved_to` names the
                 silkscreen layer of a drawing of the footprint's that spans
                 the pieces, a bridge moved off copper
A group with fewer than two of its pads on the board is not judged.

A footprint's copper graphic carries no net in KiCad (one written into the
file changes nothing in DRC, 10.0.6), so a spiral, a heatsink tab or an
antenna drawn that way is copper nobody owns (#1645). One finding per piece
of drawn copper beside the footprint's pads (pieces join where they touch and
through plated pads), unless one net-tie group holds every netted pad on it:
  etched_copper_no_net   error: it touches pads of two or more nets, a short
                 or an undeclared tie. warning: it touches pads of one net,
                 where DRC reports a clearance error against the very pad it
                 belongs to; or no netted pad, floating copper DRC is silent
                 about (left out of a net tie already reported open)
Footprints with no pads (logos, gauges) or no netted pad are not judged.

DRC and the gerber clearance check compare separate pieces of copper, so
neither sees a slot inside one net tie, between two turns of a spiral or
beside a jumper's bridge, which the fab can close (#1645):
  net_tie_gap    error: two edges of one piece of a net tie's copper (pads
                 and drawings, layer by layer) face each other across less
                 than the fab's clearance for the board's layer count and
                 copper weight, and the way between them along the edge is
                 over 3 times that clearance. One finding per slot, at its
                 narrowest

DRC lets every net of a tie touch the tie's drawn copper anywhere. The hit
(hc-power, 2026-12-31): the sense trace from one end of a 40 mm shunt bar ran
along inside the bar and left it by the other end, so the amplifier would have
read about 6 % of the drop, with DRC and check_kelvin clean:
  net_tie_crossed  a tied net's track, via or pour lands on the drawn copper
                 more than 1 mm from the net's own pad (geom.NET_TIE_REACH_MM).
                 error where it is nearer another net's pad than its own,
                 warning else. One finding per net of a tie, at its farthest

The repair puts the bridge back on copper: update the footprint from its
library, or move the drawing back to its copper layer. A jumper meant to be
open takes a footprint without net_tie_pad_groups (an Open variant). Copper
with no net becomes part of a pad (a custom pad's shape), or the footprint
gets net_tie_pad_groups when it joins pads of two nets on purpose.

CLI: --pcb board.kicad_pcb [--out report.json]
     exit 0 pass / 1 violations / 2 error, per SPEC section 6.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import checklib  # noqa: E402
import fabfloors  # noqa: E402
import geom  # noqa: E402
import jlcstack  # noqa: E402

SCRIPT = "check_net_tie"
SOURCE = SCRIPT  # verify_all, gate and the scorecard match a finding to its check by source
# copper this close (mm) touches: arcs and circles are sampled
TOUCH_MM = 1e-3
# net_tie_gap: the way along the edge, in clearances, past which two facing
# edges are a slot and not a corner; edge samples per clearance
GAP_PATH = 3.0
GAP_SAMPLES = 8


def _num_key(n: str):
    return (0, int(n), "") if n.isdigit() else (1, 0, n)


def pieces(pads, copper, group) -> list[list[str]]:
    """The pad numbers of `group` in the pieces the footprint's own copper
    leaves them in, one sorted list per piece. pads: the footprint's Pads;
    copper: its drawings on copper ({"layer", "shape"}). Pads of one number
    count as one pad: KiCad gives them one net, so DRC sees them apart."""
    n = len(pads)
    parent = list(range(n + len(copper)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first: dict[str, int] = {}
    for i, p in enumerate(pads):
        if p.number:
            parent[find(i)] = find(first.setdefault(p.number, i))
    layers = {ln for p in pads for ln in p.layers} | {c["layer"] for c in copper}
    for layer in layers:
        items = [(i, p.poly) for i, p in enumerate(pads) if p.on(layer)]
        items += [(n + k, c["shape"]) for k, c in enumerate(copper)
                  if c["layer"] == layer]
        for x, (i, a) in enumerate(items):
            for j, b in items[x + 1:]:
                if find(i) != find(j) and a.distance(b) <= TOUCH_MM:
                    parent[find(i)] = find(j)
    split: dict[int, set] = {}
    for i, p in enumerate(pads):
        if p.number in group:
            split.setdefault(find(i), set()).add(p.number)
    return sorted((sorted(s, key=_num_key) for s in split.values()),
                  key=lambda s: _num_key(s[0]))


def moved_to(tie: dict, split: list[list[str]]):
    """The layer of a silkscreen drawing of the footprint's that touches pads
    of two of the pieces (its bridge, moved off copper), or None."""
    by_piece = [[p for p in tie["pads"] if p.number in s] for s in split]
    for g in tie["graphics"]:
        if not g["layer"].endswith(".SilkS"):
            continue
        touched = sum(any(g["shape"].distance(p.poly) <= TOUCH_MM for p in piece)
                      for piece in by_piece)
        if touched >= 2:
            return g["layer"]
    return None


def drawn_pieces(part: dict) -> list[dict]:
    """The pieces of copper a footprint draws beside its pads, each with the
    pads it reaches: {"copper": [{"layer", "shape"}], "pads": [Pad]}. A
    drawing inside the pads' own copper is the pad's; a plated pad carries a
    piece on to its other layers, an unplated one doesn't."""
    from shapely.ops import unary_union  # noqa: PLC0415 - lazy, as elsewhere
    pads = part["pads"]
    copper = []
    for c in part["copper"]:
        own = [p.poly for p in pads if p.on(c["layer"])]
        if not own or not unary_union(own).buffer(TOUCH_MM).covers(c["shape"]):
            copper.append(c)
    # a node per pad, or per layer of an unplated one (nothing joins those)
    nodes = [(p, (ln,)) if p.kind == "np_thru_hole" else (p, p.layers)
             for p in pads for ln in
             (p.layers if p.kind == "np_thru_hole" else p.layers[:1])]
    parent = list(range(len(nodes) + len(copper)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for k, c in enumerate(copper, len(nodes)):
        near = [(i, p.poly) for i, (p, on) in enumerate(nodes) if c["layer"] in on]
        near += [(j, o["shape"]) for j, o in
                 enumerate(copper[:k - len(nodes)], len(nodes))
                 if o["layer"] == c["layer"]]
        for i, shape in near:
            if find(i) != find(k) and shape.distance(c["shape"]) <= TOUCH_MM:
                parent[find(i)] = find(k)
    out: dict[int, dict] = {}
    for k, c in enumerate(copper, len(nodes)):
        out.setdefault(find(k), {"copper": [], "pads": []})["copper"].append(c)
    for i, (p, _) in enumerate(nodes):
        if find(i) in out:
            out[find(i)]["pads"].append(p)
    return list(out.values())


def no_net(bg, open_ties: set) -> tuple[list[dict], int]:
    """(etched_copper_no_net findings, footprints judged). open_ties: the
    (ref, lib) of net ties already reported open."""
    viols, judged = [], 0
    for part in bg.fp_drawn:
        if not any(p.net for p in part["pads"]):
            continue
        judged += 1
        ref, lib = part["ref"], part["lib"]
        for piece in drawn_pieces(part):
            netted = [p for p in piece["pads"] if p.net]
            nets = sorted({p.net for p in netted})
            nums = sorted({p.number for p in netted}, key=_num_key)
            if nets and any(set(nums) <= set(g) for g in part["groups"]):
                continue
            if not nets and (ref, lib) in open_ties:
                continue
            big = max(piece["copper"], key=lambda c: c["shape"].area)
            at = big["shape"].representative_point()
            layers = [ln for ln in bg.copper_layers
                      if any(c["layer"] == ln for c in piece["copper"])]
            area = sum(c["shape"].area for c in piece["copper"])
            what = f"{ref} ({lib}): copper it draws on {', '.join(layers)}"
            if len(nets) > 1:
                sev = "error"
                msg = (f"{what} joins pads {', '.join(nums)} of {len(nets)} nets "
                       f"({', '.join(nets)}), and no net_tie_pad_groups says so: "
                       f"a short, or a tie the board doesn't declare. If the "
                       f"join is meant, give the footprint net_tie_pad_groups "
                       f"\"{', '.join(nums)}\"; if not, part the copper")
            elif nets:
                sev = "warning"
                msg = (f"{what} reaches pad {', '.join(nums)} ({nets[0]}) but "
                       f"carries no net, so DRC reports it against its own pad "
                       f"and against {nets[0]} tracks. Draw it as part of the "
                       f"pad (a custom pad's shape); a net written on the "
                       f"drawing changes nothing")
            else:
                sev = "warning"
                msg = (f"{what} ({area:.1f} mm2) touches no netted pad and "
                       f"carries no net: it floats on the built board, and DRC "
                       f"says nothing. Draw it as part of the pad it belongs to "
                       f"(a custom pad's shape), or take it out")
            viols.append(checklib.violation(
                SCRIPT, sev, (at.x, at.y), big["layer"],
                nets[0] if len(nets) == 1 else None, [ref], msg, SOURCE,
                kind="etched_copper_no_net", footprint=lib, pads=nums,
                nets=nets, layers=layers, area_mm2=checklib.rnd(area)))
    return viols, judged


def slots(copper, limit: float) -> list[dict]:
    """The slots narrower than `limit` (mm) inside the pieces of `copper` (a
    shapely shape), narrowest first: {"gap", "at", "length"}. A slot is two
    points of one outline closer than the limit, bare board between them,
    and over GAP_PATH limits apart along the outline; two outlines are two
    conductors, the clearance checks' to compare."""
    import numpy as np  # noqa: PLC0415 - lazy: most boards have no net tie
    import shapely  # noqa: PLC0415
    from scipy.sparse import coo_matrix  # noqa: PLC0415
    from scipy.sparse.csgraph import connected_components  # noqa: PLC0415
    from scipy.spatial import cKDTree  # noqa: PLC0415
    # drawings and pads a hair apart touch (TOUCH_MM): close the seam first
    copper = (copper.buffer(TOUCH_MM, join_style="mitre")
              .buffer(-TOUCH_MM, join_style="mitre"))
    shapely.prepare(copper)
    out = []
    for poly in getattr(copper, "geoms", [copper]):
        for ring in (poly.exterior, *poly.interiors) if not poly.is_empty else ():
            step = limit / GAP_SAMPLES
            pts = np.asarray(ring.segmentize(step).coords)[:-1]
            if len(pts) < 4:
                continue
            leg = np.hypot(*(np.roll(pts, -1, axis=0) - pts).T)
            along = np.concatenate(([0.0], np.cumsum(leg)[:-1]))
            pairs = cKDTree(pts).query_pairs(limit - TOUCH_MM, output_type="ndarray")
            if not len(pairs):
                continue
            path = np.abs(along[pairs[:, 0]] - along[pairs[:, 1]])
            path = np.minimum(path, leg.sum() - path)
            pairs = pairs[path > GAP_PATH * limit]
            a, b = pts[pairs[:, 0]], pts[pairs[:, 1]]
            bare = np.ones(len(pairs), bool)
            for f in (0.25, 0.5, 0.75):   # a thin neck is copper between
                m = a + f * (b - a)
                bare &= ~shapely.contains_xy(copper, m[:, 0], m[:, 1])
            pairs, a, b = pairs[bare], a[bare], b[bare]
            if not len(pairs):
                continue
            gap = np.hypot(*(b - a).T)
            # each edge point with its nearest facing one, then pool by place
            order = np.argsort(gap, kind="stable")
            ends = pairs[order].ravel()
            _, first = np.unique(ends, return_index=True)
            keep = order[np.unique(first // 2)]
            mid = (a[keep] + b[keep]) / 2
            near = cKDTree(mid).query_pairs(limit, output_type="ndarray")
            n, lab = connected_components(coo_matrix(
                (np.ones(len(near)), (near[:, 0], near[:, 1])),
                shape=(len(mid), len(mid))), directed=False)
            for k in range(n):
                mine = np.flatnonzero(lab == k)
                best = mine[np.argmin(gap[keep][mine])]
                span = mid[mine].max(axis=0) - mid[mine].min(axis=0)
                out.append({"gap": float(gap[keep][best]),
                            "at": tuple(float(v) for v in mid[best]),
                            "length": float(np.hypot(*span))})
    return sorted(out, key=lambda s: (s["gap"], s["at"]))


def fab_clearance(bg) -> tuple[str, dict]:
    """(capability class, {copper layer: the fab's clearance}) for the
    board's layer count and outer copper weight."""
    layers = bg.copper_layers
    oz = jlcstack.copper_oz(bg.stackup.copper_thickness.get("F.Cu", 0.035))
    cls, cap = fabfloors.profile(len(layers), oz)
    inner = float(cap["min_clearance_mm"])
    return cls, {ln: inner if ln.startswith("In") else fabfloors.outer_clearance(cap)
                 for ln in layers}


def gaps(bg) -> tuple[list[dict], list[str]]:
    """(net_tie_gap findings, what couldn't be judged)."""
    if not bg.net_ties:
        return [], []
    from shapely.ops import unary_union  # noqa: PLC0415
    try:
        cls, floor = fab_clearance(bg)
    except fabfloors.FabFloorError as exc:
        return [], [f"net_tie_gap: no fab clearance for this board: {exc}"]
    viols = []
    for tie in bg.net_ties:
        ref = tie["ref"]
        for layer in bg.copper_layers:
            shapes = [p.poly for p in tie["pads"] if p.on(layer)]
            shapes += [g["shape"] for g in tie["graphics"] if g["layer"] == layer]
            if not shapes:
                continue
            limit = floor[layer]
            for s in slots(unary_union(shapes), limit):
                viols.append(checklib.violation(
                    SCRIPT, "error", s["at"], layer, None, [ref],
                    f"{ref} ({tie['lib']}): a slot in its own copper on {layer} "
                    f"narrows to {s['gap']:.3f} mm, under the {limit:g} mm the fab "
                    f"needs ({cls}): etching can leave it closed and short the "
                    f"tie past its path. DRC doesn't measure inside one net tie. "
                    f"Widen the slot in the footprint", SOURCE,
                    kind="net_tie_gap", footprint=tie["lib"],
                    gap_mm=checklib.rnd(s["gap"]), min_mm=limit,
                    length_mm=checklib.rnd(s["length"]), profile=cls))
    return viols, []


def crossed(bg) -> list[dict]:
    """net_tie_crossed findings: a tied net's track, via or pour that lands on
    the tie's drawn copper away from the net's own pad. DRC lets every net of
    the group touch that copper anywhere, so it passes. The nets then join
    where the copper lands, not at the pad: a sense trace run along a shunt
    bar reads the end it leaves by."""
    from shapely.geometry import Point  # noqa: PLC0415
    from shapely.ops import unary_union  # noqa: PLC0415
    viols = []
    for tie in bg.net_ties:
        ref, pads = tie["ref"], tie["pads"]
        for group in tie["groups"]:
            mine = [p for p in pads if p.number in group and p.net]
            nets = sorted({p.net for p in mine})
            for net in nets if len(nets) > 1 else ():
                own = unary_union([p.poly for p in mine if p.net == net])
                other = unary_union([p.poly for p in mine if p.net != net])
                hits = []   # (mm past its own pad, nearer another's, point, layer)
                kinds: dict[str, int] = {}
                for layer in bg.copper_layers:
                    bar = [g["shape"] for g in tie["graphics"] if g["layer"] == layer]
                    if not bar:
                        continue
                    bar = unary_union(bar)
                    items = [("track", t.poly) for t in bg.tracks_of(net=net, layer=layer)]
                    items += [("via", v.poly) for v in bg.vias_of(net=net, layer=layer)]
                    items += [("pour", z.fill_on(layer))
                              for z in bg.zones_of(net=net, layer=layer) if z.filled]
                    for kind, shape in items:
                        on = shape.intersection(bar)
                        pts = [Point(c) for q in getattr(on, "geoms", [on])
                               if q.geom_type == "Polygon" and not q.is_empty
                               for c in q.exterior.coords]
                        far = [(own.distance(q), other.distance(q) < own.distance(q), q)
                               for q in pts if own.distance(q) > geom.NET_TIE_REACH_MM]
                        if far:
                            kinds[kind] = kinds.get(kind, 0) + 1
                            hits += [(*f, layer) for f in far]
                if not hits:
                    continue
                reach, _, at, layer = max(hits, key=lambda h: (h[0], h[3], h[2].x, h[2].y))
                past = any(h[1] for h in hits)
                nums = sorted({p.number for p in mine if p.net == net}, key=_num_key)
                what = ", ".join(f"{n} {k}{'s' if n > 1 else ''}"
                                 for k, n in sorted(kinds.items()))
                viols.append(checklib.violation(
                    SCRIPT, "error" if past else "warning", (at.x, at.y), layer, net, [ref],
                    f"{ref} ({tie['lib']}): {net} lands on the tie's own copper up to "
                    f"{reach:.1f} mm from its pad {', '.join(nums)} ({what})"
                    + (", nearer another net's pad than its own" if past else "")
                    + f". It joins the tie there and not at the pad, and DRC doesn't "
                    f"see it: every net of a tie may touch its copper. Take {net} off "
                    f"the copper beside its pad and run it round the tie, or past it "
                    f"on a layer the tie doesn't use", SOURCE,
                    kind="net_tie_crossed", footprint=tie["lib"], pads=nums,
                    reach_mm=checklib.rnd(reach), copper=kinds,
                    layers=[ln for ln in bg.copper_layers if any(h[3] == ln for h in hits)]))
    return viols


def check(pcb: Path) -> tuple[list[dict], dict, list[str]]:
    """(violations, what was seen, groups not judged)."""
    bg = geom.load_board(pcb)
    on_copper = set(bg.copper_layers)
    viols, not_judged = [], []
    seen = {"net_ties": len(bg.net_ties), "groups": 0}
    for tie in bg.net_ties:
        ref, pads = tie["ref"], tie["pads"]
        copper = [g for g in tie["graphics"] if g["layer"] in on_copper]
        for group in tie["groups"]:
            have = [n for n in dict.fromkeys(group)
                    if any(p.number == n for p in pads)]
            if len(have) < 2:
                not_judged.append(f"{ref} group {', '.join(group)}: "
                                  f"{len(have)} of its pads on the board")
                continue
            seen["groups"] += 1
            split = pieces(pads, copper, set(have))
            if len(split) < 2:
                continue
            members = [p for p in pads if p.number in have]
            shared = set(members[0].layers).intersection(
                *(p.layers for p in members[1:]))
            layer = tie["layer"] if tie["layer"] in shared else next(
                (ln for ln in bg.copper_layers if ln in shared), None)
            moved = moved_to(tie, split)
            where = f"on {layer}" if layer else "(no copper layer holds them all)"
            msg = (f"{ref} ({tie['lib']}): net-tie pads {', '.join(have)} are "
                   f"open {where}: the footprint's copper leaves them in "
                   f"{len(split)} pieces ("
                   + " | ".join(", ".join(s) for s in split) +
                   "), which DRC doesn't see (each pad keeps its own net and "
                   "footprint graphics aren't connectivity). ")
            if moved:
                msg += (f"A drawing of the footprint's on {moved} spans them: "
                        f"the bridge was moved off copper. ")
            msg += "Put the bridge back on copper (update the footprint from its library)"
            viols.append(checklib.violation(
                SCRIPT, "error",
                (sum(p.center[0] for p in members) / len(members),
                 sum(p.center[1] for p in members) / len(members)),
                layer, None, [ref], msg, SOURCE, kind="net_tie_open",
                footprint=tie["lib"], pads=have, pieces=split,
                nets=sorted({p.net for p in members if p.net}),
                moved_to=moved))
    open_ties = {(v["refs"][0], v["footprint"]) for v in viols}
    bare, seen["drawn"] = no_net(bg, open_ties)
    tight, unread = gaps(bg)
    return viols + bare + tight + crossed(bg), seen, not_judged + unread


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    viols, seen, not_judged = check(pcb)
    return checklib.report(
        SCRIPT, pcb, viols, checked=[seen],
        nothing_to_judge=None if seen["groups"] or seen["drawn"] else
        "no net tie (net_tie_pad_groups) with two of a group's pads on the "
        "board, and no footprint that draws copper beside its netted pads",
        not_judged=not_judged), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

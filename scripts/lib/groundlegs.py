"""groundlegs.py - three rules about ground copper for check_return_path
(#1631), each over the whole board rather than one net's corridor:

 power_loop_no_plane (error; warning on a 2-layer board): the ground copper
   on the layer next to an inductor, a transformer or a declared hot loop
   covers under LOOP_COVER_MIN of its courtyard. The magnetic's field and the
   loop's fast current induce their image in that copper; with a hole there
   the field goes on through the board. A hot loop is the power entry's
   "switch_node": {"hot_loop": [refs]}, its area the hull of those parts'
   pads. Left alone: a printed or air-core coil, an antenna and a common-mode
   choke (all want no plane under them), a transformer whose pads sit on two
   grounds or on none (the gap under it is the isolation), and one whose pads
   sit in two domains that a constraints.json isolation barrier separates: a
   push-pull converter's has one ground, the other centre tap being the supply.
 plane_edge_near (warning): a fast net runs over EDGE_RUN_MM within EDGE_H
   times its dielectric height (EDGE_CLAMP_MM) of the outer boundary of the
   ground plane it is referenced to. A stripline is judged on the better of
   its two planes; copper within the band of one of the net's own pads is
   left out (a line to an edge connector has to get there).
 stitch_pitch_sparse (warning): ground pour on two copper layers with a point
   farther than lambda/20 at the board's fastest knee frequency
   (stitch_vias.PITCH_CLAMP) from anything that joins the two.

Fast nets are the high_speed entries and the nets check_si takes for
transmission lines. All thresholds are starting points, set on some thirty
boards and not measured.
"""
from __future__ import annotations

import math
import re
import sys
from itertools import combinations
from pathlib import Path

from shapely.geometry import MultiPoint, Point, Polygon
from shapely.ops import unary_union

SCRIPTS = Path(__file__).resolve().parent.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import check_courtyard  # noqa: E402
import check_isolation  # noqa: E402
import check_ratings  # noqa: E402
import placelib  # noqa: E402
import stitch_vias  # noqa: E402
from checklib import CheckError, poly_coords, rnd, violation  # noqa: E402

LOOP_COVER_MIN = 0.90
LOOP_MIN_MM2 = 5.0              # an 0402/0603 chip inductor: its field is tiny
THT_KEEP_MM = 0.5               # antipad round the part's own through pads
MAGNETIC_RE = re.compile(r"^(L|T|TR|XFMR)\d+[A-Z]?$", re.I)
TRANSFORMER_RE = re.compile(r"^(T|TR|XFMR)\d", re.I)
TRANSFORMER_LIB_RE = re.compile(r"transformer|xfmr", re.I)
MAGNETIC_LIB_RE = re.compile(r"inductor|transformer|xfmr|(^|[:_-])L_", re.I)
BEAD_RE = re.compile(r"^(FB|FL)\d", re.I)       # a bead or filter on an inductor land
NO_PLANE_RE = re.compile(r"spiral|air.?core|air.?coil|antenna|(^|[:_-])ant([_-]|$)"
                         r"|nfc|rfid|loop.?coil|common.?mode|(^|[:_-])cmc([_-]|$)",
                         re.I)
EDGE_H = 20.0
EDGE_CLAMP_MM = (1.0, 5.0)      # 20 h of a 1.5 mm core is wider than most boards
EDGE_RUN_MM = 3.0
EDGE_CLOSE_MM = 2.5             # a channel under twice this is a slot, not an edge
C_FR4_MM_PER_NS = 299.792458 / math.sqrt(4.3)
STITCH_MIN_MM2 = 25.0           # far area under this is a sliver
CREEP_MM = 0.05                 # a polygon thinner than twice this is dropped


def polys(g) -> list[Polygon]:
    return [p for p in getattr(g, "geoms", [g])
            if not p.is_empty and p.geom_type == "Polygon"]


def ground_nets(bg) -> list[str]:
    return sorted(n for n in bg.nets if n and check_ratings.is_ground(n))


def ground_fill(bg, layer: str, nets=None):
    fills = [z.fill_on(layer) for n in (nets or ground_nets(bg))
             for z in bg.zones_of(net=n, layer=layer) if not z.teardrop]
    fills = [f for f in fills if f is not None and not f.is_empty]
    return unary_union(fills) if fills else Polygon()


def hot_loops(cons: dict) -> list[tuple[str, list[str]]]:
    """(net, refs) of each power entry that states its hot loop."""
    out = []
    for entry in cons.get("power") or []:
        node = entry.get("switch_node") if isinstance(entry, dict) else None
        refs = node.get("hot_loop") if isinstance(node, dict) else None
        if refs:
            out.append((entry.get("net"), [str(r) for r in refs]))
    return out


# ------------------------------------------------------ power_loop_no_plane

def barrier_parts(bg, cons: dict) -> set[str]:
    """Refs with pads on both sides of a declared isolation barrier. An isolation
    entry that can't be read gives none: check_isolation reports the entry."""
    iso = cons.get("isolation")
    if not isinstance(iso, dict):
        return set()
    try:
        netmap, _ = check_isolation.domain_map(iso, sorted(n for n in bg.nets if n))
    except CheckError:
        return set()
    pairs = [set(b["between"]) for b in iso.get("barriers") or []
             if isinstance(b, dict) and isinstance(b.get("between"), list)
             and len(b["between"]) == 2]
    return {ref for ref, doms in check_isolation.spanning_parts(bg, netmap).items()
            if any(pair <= set(doms) for pair in pairs)}


def _exempt(bg, ref: str, lib: str, value: str, across: set[str]) -> str | None:
    """Why a magnetic part wants no plane under it, or None."""
    if NO_PLANE_RE.search(lib) or NO_PLANE_RE.search(value):
        return "a printed or air-core coil, an antenna or a common-mode choke"
    if TRANSFORMER_RE.match(ref) or TRANSFORMER_LIB_RE.search(lib):
        grounds = {p.net for p in bg.pads_of(ref=ref)
                   if p.net and check_ratings.is_ground(p.net)}
        if len(grounds) != 1 or ref in across:
            return "a transformer across an isolation gap"
    return None


def _cover(bg, layer: str, area):
    """(share of the area over ground copper, the part that is not)."""
    ground = ground_fill(bg, layer)
    return ground.intersection(area).area / area.area, area.difference(ground)


def loop_ground(bg, pcb, cons: dict) -> tuple[list[dict], list[dict], list[str]]:
    model = placelib.PlaceModel(Path(pcb))
    facts, not_judged, targets = [], [], []
    across = barrier_parts(bg, cons)
    for ref, f in sorted(model.footprints.items()):
        info = bg.footprints.get(ref) or {}
        lib, value = str(info.get("lib") or ""), str(info.get("value") or "")
        if BEAD_RE.match(ref) or not (MAGNETIC_RE.match(ref)
                                      or MAGNETIC_LIB_RE.search(lib)):
            continue
        if ref in bg.dup_refs:
            not_judged.append(f"{ref}: two footprints carry this ref, so the ground "
                              "under it is not judged")
            continue
        area = check_courtyard.courtyard_abs(f)
        if area is None or area.is_empty:
            not_judged.append(f"{ref}: no courtyard, so the ground under it is not judged")
            continue
        if area.area < LOOP_MIN_MM2:
            continue
        why = _exempt(bg, ref, lib, value, across)
        if why:
            facts.append({"ref": ref, "exempt": why})
            continue
        side = "B.Cu" if f.side == "back" else "F.Cu"
        targets.append((ref, None, [ref], side, area, bg.pads_of(ref=ref)))
    for net, refs in hot_loops(cons):
        missing = [r for r in refs if r not in model.footprints]
        if missing:
            not_judged.append(f"{net}: hot_loop names {', '.join(missing)}, not on the board")
        refs = [r for r in refs if r in model.footprints]
        pads = [p for r in refs for p in bg.pads_of(ref=r)]
        sides = {model.footprints[r].side for r in refs}
        if len(sides) > 1:
            not_judged.append(f"{net}: the hot loop's parts sit on both sides, so the "
                              "ground under it is not judged")
            continue
        area = MultiPoint([c for p in pads for q in polys(p.poly)
                           for c in q.exterior.coords]).convex_hull if pads else Polygon()
        if area.geom_type != "Polygon" or area.is_empty:
            continue
        targets.append((f"the {net} hot loop", net, refs,
                        "B.Cu" if sides == {"back"} else "F.Cu", area, pads))

    violations = []
    severity = "error" if len(bg.copper_layers) > 2 else "warning"
    for name, net, refs, side, area, pads in targets:
        adjacent = next((x for x in bg.adjacent_copper(side) if x), None)
        if adjacent is None:
            continue
        own = [p.poly.buffer(THT_KEEP_MM) for p in pads if p.on(adjacent)]
        judged = area.difference(unary_union(own)) if own else area
        if judged.is_empty:
            continue
        cover, hole = _cover(bg, adjacent, judged)
        facts.append({"ref": name, "layer": adjacent, "ground_cover": rnd(cover)})
        if cover >= LOOP_COVER_MIN:
            continue
        worst = max(polys(hole), key=lambda p: p.area)
        at = worst.representative_point()
        violations.append(violation(
            "check_return_path", severity, (at.x, at.y), adjacent, net, refs,
            f"ground copper on {adjacent} covers {cover * 100:.0f}% of the area under "
            f"{name} ({area.area:.0f} mm2), under {LOOP_COVER_MIN * 100:.0f}%: its field "
            "has no plane to return in; pour ground there and move other copper out",
            "check_return_path", kind="power_loop_no_plane",
            ground_cover=rnd(cover), min_cover=LOOP_COVER_MIN,
            polygon=poly_coords(worst)))
    return violations, facts, not_judged


# ---------------------------------------------------------- plane_edge_near

def fast_nets(bg, cons: dict) -> dict[str, float | None]:
    """net -> rise time in ns (None: declared fast, and no rise time stated or
    known from its class)."""
    import check_si  # imports check_return_path, which imports this module
    out: dict[str, float | None] = {}
    for entry in cons.get("high_speed") or []:
        if isinstance(entry, dict) and entry.get("net"):
            out[entry["net"]] = entry.get("t_rise_ns")
    power = {p.get("net") for p in cons.get("power") or [] if isinstance(p, dict)}
    power |= {z.net for z in bg.zones_of() if z.net and not z.teardrop}
    lines = check_si.LineModel(bg)
    for net, spec in check_si.resolve(bg, cons, power).items():
        if net in out and out[net] is None and spec["class"] != "crystal":
            out[net] = spec["t_rise_ns"]
        if net in out or spec["class"] == "crystal" or not bg.tracks_of(net):
            continue
        parts = check_si.parts_of(bg, lines, net)
        total = sum(p["length_mm"] for p in parts)
        if not total:
            continue
        tpd = sum(p["tpd_ps_mm"] * p["length_mm"] for p in parts) / total
        length, _ = check_si.line_length(bg, net)
        if length > spec["t_rise_ns"] * 1000.0 / (check_si.LUMPED_FRACTION * tpd):
            out[net] = spec["t_rise_ns"]
    return out


def plane_outline(fill):
    """The plane's copper with its holes and slots closed: what is left as a
    boundary is where the plane really ends."""
    closed = fill.buffer(EDGE_CLOSE_MM).buffer(-EDGE_CLOSE_MM)
    return unary_union([Polygon(p.exterior) for p in polys(closed)])


def edge_runs(bg, fast) -> tuple[list[dict], list[dict]]:
    violations, facts, outlines = [], [], {}
    for net in fast:
        pads = [Point(p.copper_center) for p in bg.pads_of(net=net)]
        for layer in bg.copper_layers:
            tracks = [t.shape for t in bg.tracks_of(net, layer) if t.length > 0]
            if not tracks:
                continue
            copper = unary_union(tracks)
            best = None
            for ref in (x for x in bg.adjacent_copper(layer) if x):
                if ref not in outlines:
                    fill = ground_fill(bg, ref)
                    outlines[ref] = None if fill.is_empty else plane_outline(fill)
                if outlines[ref] is None or not outlines[ref].intersects(copper):
                    continue
                h = bg.stackup.height_between(layer, ref)
                if not h:
                    continue
                band = min(max(EDGE_H * h, EDGE_CLAMP_MM[0]), EDGE_CLAMP_MM[1])
                near = copper.intersection(outlines[ref]).difference(
                    outlines[ref].buffer(-band))
                if pads:
                    near = near.difference(unary_union([p.buffer(band) for p in pads]))
                if best is None or near.length < best[0]:
                    best = (near.length, near, ref, h, band)
            if best is None:
                continue
            run, near, ref, h, band = best
            facts.append({"net": net, "layer": layer, "reference_layer": ref,
                          "band_mm": rnd(band), "edge_run_mm": rnd(run)})
            if run <= EDGE_RUN_MM:
                continue
            edge = outlines[ref].boundary
            at = min((Point(c) for g in getattr(near, "geoms", [near]) for c in g.coords),
                     key=edge.distance)
            violations.append(violation(
                "check_return_path", "warning", (at.x, at.y), layer, net, [],
                f"{net} runs {run:.1f} mm on {layer} within {band:.1f} mm of the edge of "
                f"its {ref} ground plane ({edge.distance(at):.1f} mm at the closest; "
                f"{EDGE_H:.0f} x the {h:.2f} mm dielectric, at most "
                f"{EDGE_CLAMP_MM[1]:.0f} mm): its field spills round the edge; move it "
                "in or extend the plane",
                "check_return_path", kind="plane_edge_near",
                edge_run_mm=rnd(run), band_mm=rnd(band),
                closest_mm=rnd(edge.distance(at)), reference_layer=ref))
    return violations, facts


# ------------------------------------------------------ stitch_pitch_sparse

def stitch_limit(t_rise_ns: float) -> float:
    """lambda/20 in FR4 at the knee, 0.35 / t_rise, inside PITCH_CLAMP.
    stitch_vias lays them ten times closer than its own lambda/20: that is
    what to aim for, this is where the gap starts to resonate."""
    lo, hi = stitch_vias.PITCH_CLAMP
    return min(max(C_FR4_MM_PER_NS * t_rise_ns / 0.35 / 20.0, lo), hi)


def stitch_gaps(bg, fast) -> tuple[list[dict], list[dict]]:
    rises = {n: t for n, t in fast.items() if t}
    if not rises:
        why = "no fast net has a stated or known rise time"
        return [], [{"skipped": why}] if fast else []
    fastest = min(rises, key=lambda n: (rises[n], n))
    limit = stitch_limit(rises[fastest])
    violations, facts = [], []
    for net in ground_nets(bg):
        fills = {x: ground_fill(bg, x, [net]) for x in bg.copper_layers}
        layers = [x for x in bg.copper_layers if not fills[x].is_empty]
        for a, b in combinations(layers, 2):
            # ground between the two makes it two pairs, each judged alone
            both = fills[a].intersection(fills[b]).difference(unary_union(
                [fills[x] for x in layers[layers.index(a) + 1:layers.index(b)]]))
            if both.is_empty:
                continue
            joins = [Point(v.at) for v in bg.vias_of(net) if v.spans(a) and v.spans(b)]
            joins += [Point(p.copper_center) for p in bg.pads_of(net=net)
                      if p.on(a) and p.on(b)]
            far = both
            if joins:
                far = both.difference(unary_union([p.buffer(limit) for p in joins]))
            spots = [p for p in polys(far.buffer(-CREEP_MM).buffer(CREEP_MM))]
            area = sum(p.area for p in spots)
            facts.append({"net": net, "layers": [a, b], "limit_mm": rnd(limit),
                          "joins": len(joins), "far_mm2": rnd(area)})
            if area < STITCH_MIN_MM2:
                continue
            mesh = MultiPoint(joins) if joins else None
            corners = [Point(c) for p in spots for c in p.exterior.coords]
            at = max(corners, key=mesh.distance) if mesh else \
                max(spots, key=lambda p: p.area).representative_point()
            gap = f"up to {mesh.distance(at):.0f} mm from the nearest via" if mesh \
                else "with no via between them"
            violations.append(violation(
                "check_return_path", "warning", (at.x, at.y), a, net, [],
                f"{area:.0f} mm2 of {net} pour on both {a} and {b} is farther than "
                f"{limit:.1f} mm from a via joining them, {gap} (lambda/20 at the "
                f"{rises[fastest]:g} ns edge of {fastest}): the two planes can resonate "
                "there; run stitch_vias.py",
                "check_return_path", kind="stitch_pitch_sparse",
                layers=[a, b], limit_mm=rnd(limit), far_mm2=rnd(area),
                fastest_net=fastest,
                polygon=poly_coords(max(spots, key=lambda p: p.area))))
    return violations, facts


def judge(bg, pcb, cons: dict) -> tuple[list[dict], dict, list[str]]:
    """(violations, facts by rule, not_judged) of the three rules."""
    violations, loops, not_judged = loop_ground(bg, pcb, cons)
    fast = fast_nets(bg, cons)
    edge, edges = edge_runs(bg, fast)
    sparse, stitches = stitch_gaps(bg, fast)
    return (violations + edge + sparse,
            {"loops": loops, "plane_edges": edges, "stitching": stitches}, not_judged)

"""place_metrics - placement quality metrics + legality violations (S9, SPEC P6).

Read-only. Emits the S2 normalized-violation schema for placement LEGALITY
(courtyard overlaps, outline containment, declared-edge compliance, keepouts,
missing courtyards, connector mating - lib/matinglib.py: a mating connector's
mouth must face and reach a board edge with its insertion zone clear, and a
vertical one needs finger room; an edge connector no family knows is a
warning, mating_edge_unjudged, which the release gate makes an error, #954;
ball via sites - a far-side pad of another net over a BGA ball or its
dog-bone spots, pad_under_ball, an error when a ball that needs a via has no site
left, #994; room for each power path's copper at its IPC-2152 width,
lib/power_corridor.py: power_corridor_narrow when no route could carry it,
power_corridor_shared when two paths want the same room, #1874;
pair_parts_apart when the two parts in series with a differential pair do not
sit side by side, limit in placement.pair_gap_mm; pinned_side_wrong when a part is on
the other side of the board than placement.sides says; crystal_far when a crystal
sits over 12 mm from the chip it clocks, lib/crystallib.py; lane_order_crosses when
the lane order makes pairs between the same two parts cross, lib/lanelib.py;
pins_wrong_side when plain port pins leave a chip facing away from their parts, and
expander_far when an I/O expander sits far from its loads, lib/pinsidelib.py;
pair_balls_apart, pair_sides_apart and pair_side_crowded when a differential pair's
pins on a ball grid leave it no good way out, lib/pair_escape.py) plus decoupler DISTANCE violations (reusing S4
check_decoupling's association logic, filtered to kind=decoupler_distance -
loop/via inductance stays P8's job because it needs routing), and a `metrics`
facts block for the annealer/agent:

  metrics: {
    counts: {footprints, movable, nets},
    hpwl: {total_mm, by_net},                        # half-perimeter wirelength
    crossings: {count, pairs[:20]},                  # MST flight-line crossings
    crossings_signal: {count, pairs[:20]},           # gnd-class nets excluded
    congestion: {cell_mm, cols, rows, max, mean_nonzero, hotspots[:10]},
    congestion_signal_max: int,                      # gnd-class nets excluded
    decoupling: [check_association facts...],        # distances pre-route
    mating: [matinglib facts...],                    # per mating connector
    utilization: {component_mm2, board_mm2, ratio},
    power_corridors: {cell_mm, clearance_mm, paths}, # per power path: need_mm,
                                                     # room, lanes, corridor
    pair_parts: [{refs, base, dist_mm, limit_mm}],   # parts in series
    crystals: [crystallib facts...],                 # per crystal, to its chip
    lane_order: [{refs, pairs, crossings, best}],    # pairs sharing both parts
    port_pins: [{ref, ports, wrong_side, fixed,      # per chip with 8 or more
                 swaps, expander}],                  # port pins (pinsidelib)
    pair_escape: [{ref, pairs, sides, ...}],         # pairs per ball grid
    channel_symmetry: {score, channels: [...]}       # only with constraints
                                                     # `channels` (#482)
  }

The *_signal variants (T6 P6A-1) exclude gnd-class nets via
placelib.class_sets - the same partition the annealer optimizes with (gnd
rides planes and is never point-to-point routed), so they are the terms a
tuning loop should chase; the all-net fields stay for information.

constraints.json / decoupling.json default to the board's own directory (the
gate.py convention); pass --constraints/--decoupling to override. Exit 0 clean
/ 1 violations / 2 error. This is the P6 `place` gate's tool - the gate fails
on error-severity violations; the fast-route-completion gate term arrives with
S10/S11 route feedback.

U2 (codex C7): the payload carries a `coverage` matrix over the legality
families {courtyard, outline, edges, keepouts, decoupler_distance, mating,
ball_via_sites, power_corridor, pair_parts, sides, crystal, lane_order, port_pins,
pair_escape} (mating, ball_via_sites, crystal and port_pins need only
the board, so they always run). A missing
sidecar lands its families in coverage.skipped_error in BOTH modes (visible
coverage hole); --strict additionally makes that a status "error" (exit 2) -
release contexts must not read "pass" when the edge/keepout/decoupler legs
never ran. The sidecar FILE is the per-board declaration vehicle: present but
empty blocks are a declaration ("nothing constrained"), absence is a hole.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS / "lib"))
sys.path.insert(0, str(SCRIPTS))

import checklib  # noqa: E402
import crystallib  # noqa: E402
import geom  # noqa: E402
import lanelib  # noqa: E402
import matinglib  # noqa: E402
import pair_escape  # noqa: E402
import pinsidelib  # noqa: E402
import placelib  # noqa: E402
import power_corridor  # noqa: E402
import bgalib  # noqa: E402


def under_ball(pcb: Path) -> tuple[list[dict], list[dict]]:
    """A pad on the far side of a ball field over a ball of another net
    (#994, haos-voice U301 K10/L10/L17/L18 over C305/C306): the ball's via
    would short to the pad. An error when no via site is left for a ball
    that needs one (its own pad and, on a coarse field, the four
    dog-bones; bgalib.pads_under_balls says which balls need one). A pad
    over a ball with a dog-bone still free is no fault and is not
    reported. The via is the fab floor's smallest, at its clearance (the
    board's .kicad_pro), so a fault here holds at any via size. Fix: move
    or turn the part. Returns (violations, every pad-over-site hit)."""
    import route_escape

    bg = geom.load_board(pcb)
    bgas = bgalib.find_bgas(bg)
    if not bgas:
        return [], []
    fl = route_escape.escape_floors(pcb.with_suffix(".kicad_pro"))
    via_d = max(fl["via_diameter"], fl["via_drill"] + 2 * fl["annular"])
    hits = bgalib.pads_under_balls(bg, bgas, via_d, fl["clearance"],
                                   fl["track_width"])
    out = []
    for h in hits:
        if h["sites_free"]:
            continue
        out.append(checklib.violation(
            "place", "error", h["pos"], None, h["ball_net"],
            [h["bga"], h["pad_ref"]],
            f"{h['pad_ref']} pad {h['pad']} ({h['pad_net']}) sits under "
            f"{h['bga']} ball {h['ball']} ({h['ball_net']}): a {via_d:g} mm "
            f"via there would short to it and no via site is left for the "
            f"ball - move or turn {h['pad_ref']}", "place_metrics",
            kind="pad_under_ball",
            ball=f"{h['bga']}.{h['ball']}", pad=f"{h['pad_ref']}.{h['pad']}",
            pad_net=h["pad_net"], sites_free=h["sites_free"],
            sites=h["sites"]))
    return out, hits


def _sidecar(pcb: Path, explicit: str | None, name: str) -> Path | None:
    if explicit:
        return Path(explicit)
    cand = pcb.parent / name
    return cand if cand.is_file() else None


# Legality families -> the violation kinds they emit (coverage bookkeeping).
PLACE_FAMILIES = {
    "courtyard": ("courtyard_overlap", "courtyard_missing"),
    "outline": ("outside_outline",),
    "edges": ("edge_violation",),
    "keepouts": ("keepout_violation",),
    "decoupler_distance": ("decoupler_distance",),
    "mating": matinglib.KINDS + ("mating_edge_unjudged",),
    "ball_via_sites": ("pad_under_ball",),
    "power_corridor": ("power_corridor_narrow", "power_corridor_shared"),
    "pair_parts": ("pair_parts_apart",),
    "sides": ("pinned_side_wrong",),
    "crystal": crystallib.KINDS,
    "lane_order": ("lane_order_crosses",),
    "port_pins": pinsidelib.KINDS,
    "pair_escape": pair_escape.KINDS,
}


def coverage_matrix(violations: list[dict], have_constraints: bool,
                    have_decoupling: bool, strict: bool) -> dict:
    skipped: dict[str, str] = {}
    if not have_constraints:
        skipped["edges"] = skipped["keepouts"] = "no constraints.json"
        skipped["power_corridor"] = "no constraints.json"
        skipped["pair_parts"] = "no constraints.json"
        skipped["sides"] = "no constraints.json"
        skipped["lane_order"] = "no constraints.json"
        skipped["pair_escape"] = "no constraints.json"
    if not have_decoupling:
        skipped["decoupler_distance"] = "no decoupling.json"
    ran = [f for f in PLACE_FAMILIES if f not in skipped]
    fam_of = {k: f for f, ks in PLACE_FAMILIES.items() for k in ks}
    failing = {fam_of.get(v.get("kind")) for v in violations
               if v.get("severity") == "error"}
    return {
        "strict": strict,
        "required": list(PLACE_FAMILIES),
        "ran": ran,
        "passed": [f for f in ran if f not in failing],
        "failed": [f for f in ran if f in failing],
        "waived": [],
        "not_applicable": {},
        "skipped_error": skipped,
    }


# Kinds that say a rule had nothing to judge, not that the placement breaks
# one. Scores that count illegality (the bench's legality penalty, which the
# placement tuning chases) leave them out: counting them would pay a placer
# to pull a connector off the edge just to drop the note. A lane order, a pin
# table and a pair's balls are the schematic's, and wire length already scores
# the move.
NOTE_KINDS = ("mating_edge_unjudged", "lane_order_crosses", *pinsidelib.KINDS,
              *pair_escape.KINDS)
# Kinds that fault the library footprint, not where it sits: no move or turn
# clears them, so a placement score leaves them out too (#1591, silk entry
# arrows printed off a screw terminal's mouth face).
FOOTPRINT_KINDS = ("mating_silk_arrow_face",)


def illegal(violations: list[dict]) -> list[dict]:
    """The violations a placement score should count: all but NOTE_KINDS and
    FOOTPRINT_KINDS."""
    skip = NOTE_KINDS + FOOTPRINT_KINDS
    return [v for v in violations if v.get("kind") not in skip]


def edge_unjudged(model, mating_facts: list[dict]) -> list[dict]:
    """A warning per edge connector no family knows (#954): the release gate
    fails on these (verify_all's mating_edge_unjudged, #911), but by then the
    board is routed; here turning the part is still cheap. Only a warning, so
    placement is not held up on a family row still to come."""
    return [checklib.violation(
        "place", "warning", e["pos"], None, None, [e["ref"]],
        f"{e['ref']} ({e['footprint']}) sits {e['edge_gap_mm']} mm from the "
        "board edge but no connector_mating.yaml family knows it, so nothing "
        "shows its mating face points off the board - check its drawing and "
        "turn it now if it faces in; the release gate fails on it until a "
        "family row, a placement.mates entry or a waiver covers it",
        matinglib.SOURCE, kind="mating_edge_unjudged",
        footprint=e["footprint"], edge_gap_mm=e["edge_gap_mm"])
        for e in matinglib.edge_unjudged(model, mating_facts)]


def power_corridors(pcb: Path, constraints: dict) -> tuple[list[dict], dict]:
    """Room for each power path's copper, before any is drawn (#1874).

    Too narrow is an error where the constraints state the path or budget and
    a part has to move; a derived current, or a path into an IC (which seldom
    draws the whole rail), is a warning. Paths that only get in each other's
    way are a warning: that answer comes from a search, not a proof."""
    import stitch_vias
    facts = power_corridor.judge(geom.load_board(pcb), constraints,
                                 stitch_vias.board_clearance(pcb))
    out = []
    for r in facts["paths"]:
        r["corridor"] = {"a": r["from"], "b": r["to"],
                         "width_mm": r["need_mm"], "net": r["net"]}
        if r["room"] not in ("none", "shared"):
            continue
        who = f"{r['net']} {r['from']} -> {r['to']}"
        want = (f"{r['current_a']:g} A needs {r['need_mm']:g} mm of outer "
                f"copper ({r['dt_c']:g} C rise)")
        fix = (f"add placement.corridors {{a: {r['from']}, b: {r['to']}, "
               f"width_mm: {r['need_mm']:g}, net: {r['net']}}} and place again")
        extra = {k: r[k] for k in ("need_mm", "room_mm", "current_a",
                                   "corridor")}
        if r["room"] == "none":
            soft = r["derived"] or r["to_ic"]
            out.append(checklib.violation(
                "place", "warning" if soft else "error", r.get("at"),
                r.get("layer"), r["net"], [r["from"], r["to"]],
                f"{who}: {want}, but all the free copper of every layer at "
                f"the narrowest place comes to {r['room_mm']:g} mm: no route "
                f"can carry it. Move the parts there apart, or {fix}",
                "place_metrics", kind="power_corridor_narrow",
                cut_mm=r["cut_mm"], **extra))
        else:
            out.append(checklib.violation(
                "place", "warning", None, None, r["net"],
                [r["from"], r["to"]],
                f"{who}: {want}; there is room for it alone but none was "
                "found with "
                f"{', '.join(r['with']) or 'the other power paths'} laid "
                f"too. Give the paths separate ways, or {fix}",
                "place_metrics", kind="power_corridor_shared",
                shared_with=r["with"], **extra))
    return out, facts


def lane_order(bg, constraints: dict, meta: dict) -> tuple[list[dict], list]:
    """Pairs between the same two parts whose lane order makes them cross
    (#2104). Known from the pads, before any track is drawn."""
    import rules_gen
    return lanelib.judge(
        bg, rules_gen.detect_diff_pairs(constraints),
        frozenset().union(*placelib.class_sets(constraints, meta)),
        (constraints.get("placement") or {}).get("lane_order_fixed"))


def collect(pcb: Path, constraints_path: Path | None,
            decoupling_path: Path | None, cell_mm: float):
    model = placelib.PlaceModel(pcb)
    constraints = (checklib.load_json(constraints_path, "constraints")
                   if constraints_path else {})
    placement = constraints.get("placement")
    meta = (checklib.load_json(decoupling_path, "decoupling metadata")
            if decoupling_path else {})

    violations = placelib.legality_violations(model, placement)
    violations.extend(placelib.side_violations(model, placement))
    # the board's parts dir, as check_mating reads it, so a connector known
    # by its LCSC category or extraction is judged the same here (#953)
    parts = pcb.parent.parent / "parts"
    mating_v, mating_facts = matinglib.violations(
        model, pcb, placement, parts if parts.is_dir() else None)
    violations.extend(mating_v)
    violations.extend(edge_unjudged(model, mating_facts))
    ball_v, _ = under_ball(pcb)
    violations.extend(ball_v)
    corridor_v, corridor_facts = power_corridors(pcb, constraints)
    violations.extend(corridor_v)
    pair_v, pair_facts = placelib.pair_part_violations(model, constraints,
                                                       meta)
    violations.extend(pair_v)
    crystal_v, crystal_facts, _ = crystallib.judge(model.bg)
    violations.extend(crystal_v)
    lane_v, lane_facts = lane_order(model.bg, constraints, meta)
    violations.extend(lane_v)
    pin_v, pin_facts = pinsidelib.judge(
        model.bg, frozenset().union(*placelib.class_sets(constraints, meta)))
    violations.extend(pin_v)
    import rules_gen
    escape_v, escape_facts = pair_escape.judge(
        model.bg, rules_gen.detect_diff_pairs(constraints))
    violations.extend(escape_v)
    decoupling_facts: list[dict] = []
    if decoupling_path:
        import check_decoupling
        bg = geom.load_board(pcb)
        for a in meta.get("associations", []):
            vs, facts = check_decoupling.check_association(bg, a)
            violations.extend(v for v in vs
                              if v.get("kind") == "decoupler_distance")
            if facts:
                decoupling_facts.append(facts)

    gnd = frozenset(placelib.class_sets(constraints, meta)[0])
    comp = sum(f.extents_abs().area for f in model.footprints.values()
               if f.is_movable)
    metrics = {
        "counts": {"footprints": len(model.footprints),
                   "movable": len(model.movable()),
                   "nets": len(model.nets_with_pads())},
        "hpwl": placelib.hpwl(model),
        "crossings": placelib.crossings(model),
        "crossings_signal": placelib.crossings(model, exclude=gnd),
        "congestion": placelib.congestion(model, cell_mm),
        "congestion_signal_max": placelib.congestion(model, cell_mm,
                                                     exclude=gnd)["max"],
        "decoupling": decoupling_facts,
        "mating": mating_facts,
        "power_corridors": corridor_facts,
        "pair_parts": pair_facts,
        "crystals": crystal_facts,
        "lane_order": lane_facts,
        "port_pins": pin_facts,
        "pair_escape": escape_facts,
        "utilization": {"component_mm2": checklib.rnd(comp),
                        "board_mm2": checklib.rnd(model.outline.area),
                        "ratio": checklib.rnd(
                            comp / model.outline.area, 3)
                        if model.outline.area else None},
    }
    if constraints.get("channels"):
        import replicatelib
        try:
            metrics["channel_symmetry"] = replicatelib.symmetry(
                pcb, constraints, routing=False)
        except replicatelib.ReplicateError as e:
            metrics["channel_symmetry"] = {"error": str(e)}
    return violations, metrics


def run(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--constraints", default=None,
                    help="constraints.json (default: next to the board)")
    ap.add_argument("--decoupling", default=None,
                    help="decoupling.json (default: next to the board)")
    ap.add_argument("--cell-mm", type=float, default=2.0)
    ap.add_argument("--strict", action="store_true",
                    help="release mode (codex C7): a missing constraints/"
                         "decoupling sidecar is a coverage failure (status "
                         "error, exit 2), not a silent skip")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    cpath = _sidecar(pcb, args.constraints, "constraints.json")
    dpath = _sidecar(pcb, args.decoupling, "decoupling.json")
    violations, metrics = collect(pcb, cpath, dpath, args.cell_mm)
    payload = checklib.report("place_metrics", str(pcb), violations,
                              metrics=metrics)
    cov = coverage_matrix(violations, cpath is not None, dpath is not None,
                          args.strict)
    payload["coverage"] = cov
    if args.strict and cov["skipped_error"]:
        payload["status"] = "error"
        payload["error"] = ("strict coverage failure - families never ran: "
                            + "; ".join(f"{k} ({v})" for k, v
                                        in cov["skipped_error"].items()))
    return payload, args.out


def main(argv: list[str] | None = None) -> int:
    return checklib.cli_wrap("place_metrics", lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

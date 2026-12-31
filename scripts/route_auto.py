"""route_auto - autoroute the remainder via Freerouting (S11, SPEC P7.3).

Flow (all on a STAGED copy in the work dir; the real board is swapped only on
success): refill zones (a stale/unfilled pour exports wrong) -> Specctra DSN
export via the SWIG worker (wx-suppressed; plane layers marked LT_POWER so the
DSN carries "(type power)"; footprints by reference and nets by name, so the
board's file order does not steer Freerouting, _export_dsn, #1412) -> Freerouting CLI over an escalation ladder
(the DSN first carries each net's .kicad_dru width/clearance floor as its own
class, routelib.dsn_apply_net_rules, the board's hole rules the export
drops, _dsn_hole_rules, the layers a DRU `disallow track` rule bans a net
from as its class's use_layer, _dsn_track_bans, #1108, and each pre-routed
wire chain as one path,
routelib.dsn_merge_wires, as split wires overflow Freerouting's stack;
routelib.DEFAULT_LADDER; deterministic flags, per-rung process timeout, score
logging) -> import the best rung's SES (Freerouting's pin neckdowns in a
courtyard neck zone set to the neck width: it lays them a hair under the
pad's width, _snap_neckdowns, #998) -> refill (imported tracks stale every
pour they cross - S11-verified: 33 clearance violations before refill, 0
after) -> final `kicad-cli pcb drc --schematic-parity --all-track-errors`.

Existing copper is protected by construction: the DSN exporter emits existing
tracks/vias as guide wires which Freerouting echoes back "(type protect)" -
pre-routed critical nets (route_critical.py) survive without an explicit lock.
The maze finisher below works on the board itself, so it gets the same
copper (matched by geometry) as uuids it must not rip, and the run ends with
an audit: any via or track from before routing the routed board lacks is
listed by net and position (facts.preexisting.lost), with a warning and a
non-pass status (#655).
Zones export as "(plane NET ...)"; Freerouting connects pads to planes itself
(including dropping stitch vias to reach an inner/back plane).

After the ladder, KRT's mop-up (never on a net a filled zone carries, see
_plane_carried; its under-width tracks on power nets are
stripped, not kept; a power net with a courtyard neck rule goes to KRT at
the neck width and keeps it only inside its neck zone, #937), then route_finish's maze pass: it rips the tracks and
vias DRC names in a short/clearance/crossing error and routes them again,
then whatever DRC still reports unconnected - grid A* at the board's own
rules, pour pieces joined by a via, walled-in pads freed by ripping the
fewest signal nets in the way (at most 4; once more with 6 when a pad
needs that many, facts.maze_finish.wide_rip) - kept only if the board ends
better (--no-maze-finish skips it).

Both finishes run to a budget, so a dense board finishes inside
heavy's memory and time: KRT gets --krt-finish-s (default 600, or
--timeout-s when that is shorter) for all its batches together, and
more than KRT_BATCH nets go to it in batches, one process each, without
rip-up (--max-ripup 0); a batch that runs out of time is dropped and the
batches before it are kept (facts.krt_finish.batches), with a warning that
says how many ran and names the flag. The maze rounds
of one finish share --finish-s of wall clock (default 1800): a round's
search stops at the deadline, and a retry round after it is skipped
(facts.maze_finish.deadline_skipped, a list of the rounds skipped).

Before those finishes, a BGA ball the route left cut off on its own escape
dog-bone (its net unrouted, its island reaching no other pad) loses the
dog-bone, so the finishes route it from the bare pad (row 129); if the
finished board is worse than the routed one before the drop, the drop is
undone (facts.escape_drops; --keep-escapes skips it). When it is kept, a
dropped ball the finishes still left unrouted gets its escape back if the
DRC grade is no worse (escape_drops.given_back, #1374) - with --keep-stubs
only. By default, after the finishes every free-ended track and via of a
routed net (a failed escape stub, the old path a rip-up left, the tail past
a joint a later route made on its body) is trimmed back to its pad or joint,
kept only if the DRC holds (facts.stub_trim, #1531).

Freerouting's own success signal is NEVER trusted (LEARNINGS [freerouting]):
completion comes from the log's unrouted counts and the gate is kicad-cli DRC.

Contract:
  route_auto.py --pcb B.kicad_pcb [--exclude-classes Power,...]
      [--power-layers auto|"In1.Cu,In2.Cu"|none] [--max-rungs N]
      [--timeout-s S] [--work-dir DIR] [--out-report r.json] [--tries N]
      [--probe [--probe-passes N]] [--no-krt-finish] [--no-maze-finish]
      [--krt-finish-s S]
      [--keep-escapes] [--keep-stubs] [--finish-s S]
      [--constraints c.json] [--no-planes] [--second-jar freerouting-X.jar]
  Freerouting runs single-threaded and sequential, so one board file routes
  the same way every time; a rebuilt board (fresh uuids, another DSN order)
  may not. --tries N also routes N-1 shuffled-order DSNs at the best rung,
  imports each on its own copy, keeps the one DRC grades best and reports
  the spread (facts tries, graded, variance).
  --second-jar J routes the board as given once more with another Freerouting
  jar, finishes included, when the first run left nets unrouted, and keeps
  the better board: fewer unrouted nets, then fewer DRC errors, never one
  that lost more of the copper you placed. A tie keeps the first (facts
  second_try). It takes about as long again as the first run, or longer.
  Planes come first (#2102): a board whose planned planes (constraints
  planes, else planes_gen's defaults) aren't poured is refused before the
  DSN export, exit 2, with the net, the layer and the planes_gen command.
  Unpoured, the router draws every ground and power pad as a track and the
  boundary band and via costs come out wrong. --no-planes routes it anyway;
  planes: [] says the board has none.
  exit 0 = 100% routed AND DRC clean; 1 = incomplete or violations
  (board still updated - the fix loop owns the remainder); 2 = error
  (original board untouched).

--probe: capped-effort routability probe (S10 place_anneal feedback): stage,
export, ONE short Freerouting run; report {completion} and touch nothing.
route_probe() is the importable form.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import math
import os
import re
import shutil
import sys
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import checklib  # noqa: E402
import connkeep  # noqa: E402
import env  # noqa: E402
import geom  # noqa: E402
import hdilib  # noqa: E402
import kc  # noqa: E402
import necklib  # noqa: E402  (#937 neck zones)
import route_edit  # noqa: E402  (finish pass: rip sliver vias by uuid)
import routelib  # noqa: E402
import zrules  # noqa: E402  (#489 per-layer impedance widths)
from checklib import CheckError  # noqa: E402


def _tools():
    cli = env.find_kicad_cli()
    bp = env.find_kicad_python(cli) if cli else None
    java = env.find_java()
    jar = env.find_freerouting_jar()
    missing = [n for n, v in (("kicad-cli", cli), ("bundled python", bp),
                              ("java 25", java), ("freerouting jar", jar))
               if not v]
    if missing:
        raise CheckError("missing tools: " + ", ".join(missing)
                         + " (check_env.py --full has remediation)")
    return cli, bp, java[0], jar


def _stage_board(pcb: Path, work: Path) -> Path:
    """Copy the board + every same-stem sidecar (pro/prl/dru/sch) to work."""
    work.mkdir(parents=True, exist_ok=True)
    staged = work / pcb.name
    for src in pcb.parent.glob(pcb.stem + ".*"):
        if src.is_file() and not src.name.endswith(".lck"):
            shutil.copy2(src, work / src.name)
    if not staged.is_file():
        raise CheckError(f"staging failed: {staged}")
    return staged


def _export_dsn(bp: Path, staged: Path, dsn: Path, layer_types: dict,
                work: Path):
    """Specctra export of the staged board, in an order that depends on the
    design alone: footprints by reference (route_swig sort_refs) and nets
    by name (routelib.dsn_sort_nets), pre-routed wiring by text
    (routelib.dsn_sort_wiring). KiCad saves footprints sorted by
    UUID, and footprints written without one get a random UUID per load,
    so file order is arbitrary; Freerouting's result follows the DSN
    order, so without this the same board routed differently per save
    (#1412). --tries still shuffles from this base. layer_types comes from
    _closed_layers: every copper layer, so none keeps a board type the
    caller did not choose (#628)."""
    routelib.run_worker(bp, {
        "verb": "export_dsn", "board": str(staged), "dsn": str(dsn),
        "layer_types": layer_types, "sort_refs": True}, work)
    text = dsn.read_text(encoding="utf-8")
    dsn.write_text(routelib.dsn_sort_wiring(routelib.dsn_sort_nets(text)),
                   encoding="utf-8")


def _dsn_net_rules(staged: Path, dsn: Path) -> list[str]:
    """Write the staged board's per-net .kicad_dru track_width/clearance
    floors into the exported DSN; returns the nets given their own class."""
    import route_critical as rc
    dru = staged.with_suffix(".kicad_dru")
    text, moved = routelib.dsn_apply_net_rules(
        dsn.read_text(encoding="utf-8"),
        rc.dru_net_floors(dru, "track_width"),
        rc.dru_net_floors(dru, "clearance"))
    if moved:
        dsn.write_text(text, encoding="utf-8")
    return moved


def _dsn_barriers(staged: Path, dsn: Path) -> list[dict]:
    """Write the staged board's barrier rules (rules_gen's aiee_iso_*, #595)
    into the DSN as pair clearances, so Freerouting stays out of the gap; run
    last of the class edits, since it splits the classes they make."""
    ddru = staged.with_suffix(".kicad_dru")
    if not ddru.is_file():
        return []
    text, pairs = routelib.dsn_apply_barriers(
        dsn.read_text(encoding="utf-8"),
        routelib.dru_barriers(ddru.read_text(encoding="utf-8")))
    if pairs:
        dsn.write_text(text, encoding="utf-8")
    return pairs


def _dsn_layer_widths(staged: Path, dsn: Path) -> list[str]:
    """Write rules_gen's per-layer impedance widths (stripline layers, #489:
    zrules) into the DSN as class layer_rules, so Freerouting draws an inner
    run at the width DRC grades it against; returns the nets given them."""
    geo = zrules.board_layer_geometry(staged)
    text, done = routelib.dsn_apply_layer_widths(
        dsn.read_text(encoding="utf-8"),
        {net: zrules.layer_widths(geo, [net]) for net in geo})
    if done:
        dsn.write_text(text, encoding="utf-8")
    return done


def _dsn_track_bans(staged: Path, dsn: Path, bg: geom.BoardGeom) -> list[dict]:
    """Write the staged board's `disallow track` layer rules (rules_gen's
    aiee_diff_outer_only_* and aiee_z<Z>_outer_only*) into the DSN as class
    use_layer lists, so Freerouting keeps a net off the layers DRC bans it
    from (#1108)."""
    dru = staged.with_suffix(".kicad_dru")
    if not dru.is_file():
        return []
    text, done = routelib.dsn_apply_track_bans(
        dsn.read_text(encoding="utf-8"),
        routelib.dru_track_bans(
            dru.read_text(encoding="utf-8"), list(bg.copper_layers),
            layer_names=getattr(bg, "layer_user_names", None)))
    if done:
        dsn.write_text(text, encoding="utf-8")
    return done


_COURTYARD_COND_RE = re.compile(
    r"^\s*A\.intersectsCourtyard\('([^']+)'\)\s*\|\|\s*"
    r"B\.intersectsCourtyard\('\1'\)\s*$")


def _dsn_courtyards(staged: Path, dsn: Path) -> dict:
    """Carry each part's courtyard clearance rule (bgalib's
    aiee_bga_escape_<ref>: `A.intersectsCourtyard('U1') ||
    B.intersectsCourtyard('U1')`), which KiCad's DSN export drops, into the
    DSN: the part's pads are pulled in by the class clearance less the
    rule's (5 um kept), so Freerouting's class clearance from the smaller
    pad is the rule's from the real one (routelib.dsn_shrink_part_pads,
    #1512). Without it a 0.2 mm track never fits a 0.45 mm BGA street at
    the 0.125 mm class clearance. A pad on a net held wider than the class
    (its own class, a barrier) keeps its size. Returns {ref: facts}."""
    import route_critical as rc
    dru = staged.with_suffix(".kicad_dru")
    if not dru.is_file():
        return {}
    dru_text = dru.read_text(encoding="utf-8")
    want: dict[str, float] = {}
    for r in rc.parse_dru_rules(dru_text):
        m = _COURTYARD_COND_RE.match(r.get("condition") or "")
        if r["constraint"] == "clearance" and m and not r.get("layer"):
            want[m.group(1)] = r["min_mm"] * 1000.0
    if not want:
        return {}
    text = dsn.read_text(encoding="utf-8")
    clrs = routelib.dsn_class_clearances(text)
    if not clrs:
        return {}
    base = min(clrs)
    shrink = {ref: round(base - um - 5.0, 1) for ref, um in want.items()
              if base - um - 5.0 > 0}
    if not shrink:
        return {}
    net_clr = routelib.dsn_net_class_clearances(text)
    keep = {n for n, c in net_clr.items() if c > base}
    globs = [p.lower() for b in routelib.dru_barriers(dru_text)
             for side in ("a", "b") for p in b[side]]
    keep |= {n for n in net_clr
             if any(fnmatch.fnmatchcase(n.lower(), g) for g in globs)}
    text, facts = routelib.dsn_shrink_part_pads(text, shrink, keep)
    if facts:
        dsn.write_text(text, encoding="utf-8")
    return facts


def _dsn_merge_wires(dsn: Path) -> int:
    """Join the exported DSN's split pre-routed wires (Freerouting 2.2.4
    overflows its stack on them); returns the wires folded together. The
    joined wires are sorted again (routelib.dsn_sort_wiring): a joined
    wire takes the place of one of its pieces, so two exports of one board
    that list the pieces in other orders would list the same wires in
    other orders (#1412)."""
    text, merged = routelib.dsn_merge_wires(dsn.read_text(encoding="utf-8"))
    if merged:
        dsn.write_text(routelib.dsn_sort_wiring(text), encoding="utf-8")
    return merged


def _pro_rules(staged: Path) -> dict:
    """board.design_settings.rules of the staged board's .kicad_pro."""
    try:
        pro = json.loads(staged.with_suffix(".kicad_pro")
                         .read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dict(((pro.get("board") or {}).get("design_settings") or {})
                .get("rules") or {})


# --offer-spans (#477): give Freerouting the HDI build's spans. Off until a run
# shows Freerouting uses them and SES import restores their type.
OFFER_SPANS = False


def _dsn_hole_rules(staged: Path, dsn: Path, bg: geom.BoardGeom) -> dict:
    """Carry the board's hole rules, which KiCad's DSN export drops, into
    the DSN: via padstacks grown so copper clearance keeps different-net
    vias min_hole_to_hole apart (routelib.dsn_hole_floor; undone in the SES
    by _ses_restore before import), and a keepout over every NPTH hole
    grown by max(min_hole_clearance, min_copper_edge_clearance)
    (routelib.dsn_npth_keepouts), and a keepout band along every board
    edge as wide as min_copper_edge_clearance (routelib.dsn_edge_keepouts).
    Returns the facts, with "grown" (the padstack map _ses_restore
    needs)."""
    rules = _pro_rules(staged)
    h2h = float(rules.get("min_hole_to_hole") or 0.25)
    margin = max(float(rules.get("min_hole_clearance") or 0.25),
                 float(rules.get("min_copper_edge_clearance") or 0.0))
    text = dsn.read_text(encoding="utf-8")
    build, entry = hdilib.board_build(bg)
    added: list[str] = []
    if build:
        caps = hdilib.load_hdi_caps()
    if build and OFFER_SPANS:
        spans = hdilib.spans_of(entry, bg.copper_layers, caps=caps)
        text, added = routelib.dsn_add_spans(
            text, [(s.i, s.j, s.size, s.drill) for s in spans])
    text, grown = routelib.dsn_hole_floor(
        text, h2h, float(caps["hole_to_hole_diff_net_mm"]) if build else None)
    holes = [{"at": list(p.center), "drill": list(p.drill), "angle": p.angle}
             for p in bg.npth]
    text, kept_out = routelib.dsn_npth_keepouts(text, holes, margin)
    edge_m = float(rules.get("min_copper_edge_clearance") or 0.0)
    rings = []
    for face in bg.outline_faces:
        rings.append(list(face.exterior.coords))
        rings += [list(r.coords) for r in face.interiors]
    text, edge_out = routelib.dsn_edge_keepouts(
        text, routelib.edge_segments(rings), edge_m)
    dsn.write_text(text, encoding="utf-8")
    return {"hole_to_hole_mm": h2h, "grown": grown,
            "via_padstacks_grown": {k: list(v) for k, v in grown.items()},
            "npth_keepouts": kept_out, "npth_margin_mm": margin,
            "edge_keepouts": edge_out, "edge_margin_mm": edge_m,
            **({"hdi_build": build, "via_spans_offered": added} if build else {})}


def hdi_landing_sites(bg: geom.BoardGeom) -> list[tuple]:
    """(ref, net, layer, via size, x, y): the microvia landing of every
    netted ball of a fine BGA (<= bgalib.FINE_PITCH_MM) whose pad holds no
    via yet, on each layer an HDI build reaches from the ball's side by one
    blind, buried or micro span. Empty off an HDI build. Freerouting's DSN
    keepouts (_dsn_hdi_sites) and the maze finish (route_finish) both hold
    these free for the ball's own via (#1708, #823)."""
    import bgalib
    build, entry = hdilib.board_build(bg)
    if not build:
        return []
    cu = list(bg.copper_layers)
    spans = hdilib.spans_of(entry, cu, caps=hdilib.load_hdi_caps())
    vias = list(bg.vias_of())
    out: list[tuple] = []
    for b in bgalib.find_bgas(bg):
        if b.pitch > bgalib.FINE_PITCH_MM + 1e-6 or b.layer not in cu:
            continue
        start = cu.index(b.layer)
        reach = {}
        for k in range(len(cu)):
            st = None if k == start else hdilib.stack_to(spans, start, k)
            # the first span's layers only: where a ball's own via lands
            on = [s for s in (st or [])[:1] if s.touches(k)] \
                if st and len(st) == 1 else []
            if on:
                reach[cu[k]] = max(s.size for s in on)
        if not reach:
            continue
        r = b.pad_d / 2
        for pd in bg.pads_of():
            if pd.ref != b.ref or not pd.net or pd.number not in b.nets:
                continue
            x, y = pd.center
            if any(math.hypot(v.at[0] - x, v.at[1] - y) <= r for v in vias):
                continue
            out += [(b.ref, pd.net, ly, d, x, y) for ly, d in reach.items()]
    return out


def _hole_free(poly) -> list:
    """`poly` (a shapely Polygon) as hole-free pieces: split by a vertical
    line through each hole until none is left, since a DSN keepout polygon
    has no holes and dropping a hole would cover what sits in it."""
    from shapely.geometry import LineString
    from shapely.ops import split
    if not poly.interiors:
        return [poly]
    x = poly.interiors[0].centroid.x
    _, y0, _, y1 = poly.bounds
    out = []
    for part in split(poly, LineString([(x, y0 - 1), (x, y1 + 1)])).geoms:
        if part.geom_type == "Polygon":
            out += _hole_free(part)
    return out


def _dsn_fp_copper(dsn: Path, bg: geom.BoardGeom) -> dict:
    """Make every footprint copper graphic an obstacle to Freerouting.
    KiCad's DSN export gives a footprint's copper fp_poly / fp_rect /
    fp_circle / fp_line / fp_arc to its image only as an outline, which
    Freerouting doesn't route around; DRC sees the graphic as net-less
    copper, so a track across it is a short. On ulx3s a BTN_U track crossed
    RP1's bridge (a normally closed solder jumper, `*_Jumper_NC`). Each
    graphic, less its own footprint's pads on that layer so their nets
    still reach them, becomes a polygon keepout on its layer (Freerouting
    keeps its copper clearance from a keepout). Returns the facts."""
    from shapely.ops import unary_union
    if not bg.fp_copper:
        return {}
    text = dsn.read_text(encoding="utf-8")
    pads: dict[str, list] = {}
    for p in bg.pads_of():
        pads.setdefault(p.ref, []).append(p)
    polys, refs = [], set()
    for c in bg.fp_copper:
        g = c["shape"]
        own = [p.poly for p in pads.get(c["ref"], ()) if p.on(c["layer"])]
        if own:
            g = g.difference(unary_union(own))
        for part in getattr(g, "geoms", [g]):
            if part.geom_type != "Polygon" or part.area < 1e-4:
                continue
            for piece in _hole_free(part.simplify(0.005)):
                if piece.area >= 1e-4:
                    polys.append((c["layer"], list(piece.exterior.coords)))
                    refs.add(c["ref"])
    text, added = routelib.dsn_poly_keepouts(text, polys)
    if added:
        dsn.write_text(text, encoding="utf-8")
    return {"refs": sorted(refs), "keepouts": added} if added else {}


def _dsn_connector_areas(dsn: Path, bg: geom.BoardGeom) -> dict:
    """Hold Freerouting out of the areas under a pluggable cage where only
    ground may go (#2154, lib/connkeep.py). The board file can't bar them, so
    KiCad's DSN export leaves them out. Every net is held out, ground too: a
    DSN keepout has no nets, and ground reaches there by its pour. Pads are cut
    out of it. Returns the facts."""
    from shapely.ops import unary_union
    areas = connkeep.drawn(bg)
    if not areas:
        return {}
    pads = bg.pads_of()
    polys = []
    for ra in areas:
        for layer in ra["layers"]:
            own = [p.poly for p in pads if p.on(layer)
                   and p.poly.intersects(ra["outline"])]
            g = ra["outline"].difference(unary_union(own)) if own \
                else ra["outline"]
            for part in getattr(g, "geoms", [g]):
                if part.geom_type == "Polygon" and part.area >= 1e-4:
                    polys += [(layer, list(piece.exterior.coords))
                              for piece in _hole_free(part.simplify(0.005))
                              if piece.area >= 1e-4]
    text, added = routelib.dsn_poly_keepouts(
        dsn.read_text(encoding="utf-8"), polys, "aiee_connector")
    if added:
        dsn.write_text(text, encoding="utf-8")
    return {"areas": sorted(ra["name"] for ra in areas), "keepouts": added} \
        if added else {}


def _dsn_hdi_sites(dsn: Path, bg: geom.BoardGeom) -> dict:
    """On an HDI build whose spans Freerouting isn't offered (OFFER_SPANS),
    hold every fine BGA's microvia landing sites free (#1708). Freerouting
    can't drop a ball of a <= 0.5 mm field (bgalib.FINE_PITCH_MM) to an
    inner layer, so the finish does it with a microvia in the pad; but
    Freerouting sees an empty field on the inner layers and runs other
    nets' tracks across it, and on the HDI copy of the polarity board
    that left 4 balls with no landing. So each netted ball whose pad holds
    no via gets a round keepout on every layer the build reaches from the
    ball's side by one blind, buried or micro span (the landing of the
    ball's own via): the via's pad plus the class clearance each side. Standard builds, coarser fields
    and fields whose balls already hold their vias get none. Returns the
    facts."""
    found = [] if OFFER_SPANS else hdi_landing_sites(bg)
    if not found:
        return {}
    text = dsn.read_text(encoding="utf-8")
    clrs = routelib.dsn_class_clearances(text)
    clr = (min(clrs) / 1000.0) if clrs else 0.1
    sites = [(ly, size + 2 * clr, x, y) for _, _, ly, size, x, y in found]
    balls: dict[str, set] = {}
    for ref, _, _, _, x, y in found:
        balls.setdefault(ref, set()).add((x, y))
    refs = {r: len(v) for r, v in balls.items()}
    text, added = routelib.dsn_site_keepouts(text, sites)
    if added:
        dsn.write_text(text, encoding="utf-8")
    return {"balls": refs, "keepouts": added} if added else {}


def _ses_restore(ses: Path, grown: dict) -> None:
    """Put the real via diameters back into a session before import."""
    if grown and ses.is_file():
        text, n = routelib.ses_restore_vias(
            ses.read_text(encoding="utf-8"), grown)
        if n:
            ses.write_text(text, encoding="utf-8")


def _auto_power_layers(bg: geom.BoardGeom) -> list[str]:
    """Inner copper layers that carry a zone fill and no tracks -> planes."""
    out = []
    for layer in bg.copper_layers[1:-1]:
        has_fill = any(z.fills.get(layer) for z in bg.zones_of())
        has_tracks = bool(bg.tracks_of(layer=layer))
        if has_fill and not has_tracks:
            out.append(layer)
    return out


_LAYER_TYPE_RE = re.compile(
    r'\(\s*\d+\s+"([^"]+\.Cu)"\s+(signal|power|mixed|jumper)\b')


def _board_layer_types(text: str) -> dict[str, str]:
    """{copper layer: type} from the board file's (layers ...) section."""
    return dict(_LAYER_TYPE_RE.findall(text))


def _closed_layers(spec: str, bg: geom.BoardGeom, board_types: dict
                   ) -> tuple[list[str], dict[str, str], list[str]]:
    """--power-layers -> (layers closed to signals, the type each copper
    layer exports with, warnings). The DSN marks a power layer "(type
    power)" and Freerouting runs no signal on it; KRT and the maze finish
    get the other layers.

    An explicit list (or none) is the whole answer: a layer not named
    exports as signal even when the board types it power. Before #628 the
    list only added layers, so a board-typed power layer stayed closed
    while KRT and the maze finish routed on it.

    auto closes the inner layers with a fill and no tracks, and keeps the
    board's own power layers closed too (planes_gen types a layer power
    only when it is a plane, #925); a board-typed power layer that auto
    would not pick is named in a warning, since it may be routing space
    the board types wrong."""
    copper = list(bg.copper_layers)
    warns: list[str] = []
    if spec == "auto":
        picked = _auto_power_layers(bg)
        typed = [ly for ly in copper if board_types.get(ly) == "power"]
        odd = [ly for ly in typed if ly not in picked]
        closed = [ly for ly in copper if ly in picked or ly in typed]
        if odd:
            warns.append(
                f"{', '.join(odd)}: typed power on the board, so routing "
                "keeps it closed to signals, but it is not a filled plane "
                "without tracks; pass --power-layers with the plane layers "
                "to open it (facts.board_layer_types)")
    else:
        names = ([] if spec in ("none", "") else
                 [x.strip() for x in spec.split(",") if x.strip()])
        bad = [ly for ly in names if ly not in copper]
        if bad:
            raise CheckError(f"--power-layers: {', '.join(bad)} is not a "
                             f"copper layer of this board ({', '.join(copper)})")
        closed = [ly for ly in copper if ly in names]
    types = {ly: ("power" if ly in closed else "signal") for ly in copper}
    return closed, types, warns


def _routable_nets(bg: geom.BoardGeom) -> set[str]:
    """Nets with >= 2 pads (the autorouter's actual workload)."""
    counts: dict[str, int] = {}
    for p in bg.pads_of():
        if p.net:
            counts[p.net] = counts.get(p.net, 0) + 1
    return {n for n, c in counts.items() if c >= 2}


def _plane_carried(bg: geom.BoardGeom) -> set[str]:
    """Nets a filled zone carries. The KRT finish leaves them alone: the
    pour is their trunk, and the maze finish (a via per pour piece),
    stitch_vias and plane_repair join their pads. KRT joined such pads
    with traces across another net's
    thermal pour (bb-ldo: 25.6 mm of GND on F.Cu through the +3V3 pour,
    -2.6 % of the effective area)."""
    return {z.net for z in bg.zones_of()
            if z.net and z.filled and not z.teardrop}


def _finish_targets(unrouted: list[str], rip: list[tuple[str, str]],
                    skip: set[str]) -> tuple[list[str], list, list[str]]:
    """What the KRT finish works on: (nets, vias to rip, plane nets left
    for stitch_vias). A skipped net's vias stay: nothing would re-route
    what ripping them cut."""
    rip = [(u, n) for u, n in rip if n not in skip]
    every = set(unrouted) | {n for _, n in rip}
    left = sorted(n for n in unrouted if n in skip)
    return sorted(every - skip), rip, left


def _ses_import_check(fr_facts: dict | None, drc: dict) -> dict | None:
    """Nets the board shows unrouted right after the SES import although
    Freerouting reported none unrouted: the import dropped them (ultra-
    front: fr_completion 1.0, three connections missing)."""
    if not fr_facts or fr_facts.get("unrouted") != 0:
        return None
    lost = _drc_unrouted(drc)
    if not lost:
        return None
    return {"dropped_nets": lost,
            "note": "Freerouting reported every connection routed; these "
                    "were unrouted after the SES import"}


def _drc_unrouted(report: dict) -> list[str]:
    nets = {v.get("net") for v in report["violations"]
            if v.get("source") == "unconnected"}
    return sorted(n for n in nets if n)


_fresh_work_dir = routelib.fresh_work_dir
_swap_in = routelib.swap_in


def _placement_adjust_request(bg: geom.BoardGeom, unrouted: list[str],
                              rungs_tried: int) -> dict:
    """The P7 -> P6 backward edge (SPEC P7.5): a machine-readable placement
    micro-adjust request for the nets Freerouting could not complete. The
    orchestrator (S13) hands this to the placement agent, which may spread
    the named clusters / free the region and re-run P6 stage 3 - the ONLY
    sanctioned backward edge in the pipeline."""
    refs: set[str] = set()
    xs: list[float] = []
    ys: list[float] = []
    for net in unrouted:
        for p in bg.pads_of(net=net):
            refs.add(p.ref)
            xs.append(p.center[0])
            ys.append(p.center[1])
    region = [round(min(xs), 3), round(min(ys), 3),
              round(max(xs), 3), round(max(ys), 3)] if xs else None
    return {
        "request": "placement_adjust",
        "nets": unrouted,
        "refs": sorted(refs),
        "region": region,
        "reason": f"unrouted after {rungs_tried} freerouting rungs",
        "suggestions": [
            "spread the named clusters apart / off the congested region",
            "clear a ~3 mm escape ring around the anchor IC",
            "consider more board area or more layers if congestion persists",
        ],
    }


def _krt_finish(cli: Path, staged: Path, work: Path, drc: dict, *,
                power_layers: list[str] | None = None,
                skip_nets: set[str] = frozenset(),
                refill: bool, parity: bool, timeout_s: int) -> dict | None:
    """Deterministic post-Freerouting mop-up via the vendored
    KiCadRoutingTools (S11 acceptance: FR leaves 0.5 mm-pitch LQFP GND pins
    unconnected - no fanout capability - and drops the odd via a few 10s of
    microns inside the hole-clearance floor). Steps, all on the staged board
    with a backup for full revert:
      1. remove vias implicated in hole_clearance/clearance/hole_to_hole
         DRC ERRORS
         (route_edit remove by uuid from the report's raw items);
      2. run KRT route.py per affected net (grid 0.05, board floors,
         --no-fix-drc-settings) - KRT only routes what is disconnected;
      3. refill + re-DRC; keep only if strictly better (fewer errors +
         no new error types), else restore the backup.
    Nets in skip_nets (plane-carried, see _plane_carried) are left out.
    Returns facts (kept, nets, ripped_vias, drc) or None when KRT is absent
    or there is nothing to fix."""
    unrouted = _drc_unrouted(drc)
    via_re = re.compile(r"^Via \[([^\]]+)\]")
    rip = []            # (uuid, net)
    for v in drc["violations"]:
        if v.get("source") != "drc" or v.get("severity") != "error":
            continue
        if v.get("check") not in ("hole_clearance", "clearance",
                                  "hole_to_hole"):
            continue
        for item in v.get("items", []):
            m = via_re.match(item.get("msg", ""))
            if m and item.get("uuid"):
                rip.append((item["uuid"], m.group(1)))
    nets, rip, left = _finish_targets(unrouted, rip, set(skip_nets))
    if not nets:
        return {"kept": False, "nets": [], "plane_nets_left": left} \
            if left else None
    krt = env.find_krt()
    if krt is None:
        return {"kept": False, "nets": nets, "plane_nets_left": left,
                "note": "KRT not vendored; finish pass skipped"}
    import route_critical as rc

    backup = work / ("prefinish_" + staged.name)
    shutil.copy2(staged, backup)
    dru_widths = rc.dru_net_floors(staged.with_suffix(".kicad_dru"),
                                   "track_width")
    necks = necklib.read_necks(staged)
    before_uuids = {t.uuid for t in
                    geom.BoardGeom.from_file(staged).tracks_of()}
    narrow: list = []
    try:
        if rip:
            route_edit.apply_ops(staged, [
                {"op": "remove", "uuid": u} for u, _ in rip])
        pro = work / (staged.stem + ".kicad_pro")
        floors = rc.grading_floors(pro)
        # KRT lays the board's own via (netclass via, raised to the board's
        # annular ring and hole clearance), not the bare min-via floor, whose
        # ring is under the board's annular rule on linux-computer
        via = rc.board_via(pro, floors)
        floors = {**floors, "via_diameter": via["via_diameter"],
                  "via_drill": via["via_drill"]}
        fab = rc.write_fab_overrides(work, floors)
        # one batched invocation - KRT only routes what is disconnected, and
        # per-net runs pay the full startup/parse cost ~40x on a fallback
        out = work / "krt_finish.kicad_pcb"
        # a net with a .kicad_dru width floor (rules_gen's aiee_pwr_width_*)
        # is routed at it: KRT knows only netclass widths, and on lite-main
        # (hifi-receiver-2) it closed VBUS/PVDD taps at 0.2-0.3 mm against a
        # 0.37 mm rule, three track_width errors the gate failed on
        wide = {n: w for n, w in dru_widths.items()
                if n in nets and w > floors["track_width"] + 1e-6}
        # a necked power net (#937) goes to KRT at its neck width, so it can
        # leave a fine-pitch pad; _narrow_new_tracks then keeps the neck
        # only inside its zone and strips the rest, which the maze finish
        # lays at the full width
        wide = krt_widths(wide, necks)
        layers: list[str] = []
        if power_layers:
            # KRT defaults to every copper layer: without this it runs signals
            # across a plane the caller named (bldc-drive: 128 mm on In1 GND)
            all_layers = geom.BoardGeom.from_file(staged).copper_layers
            layers = ["--layers", *[ly for ly in all_layers
                                    if ly not in power_layers]]
        if via["hole_to_hole"]:
            layers += ["--hole-to-hole-clearance", f"{via['hole_to_hole']:g}"]
        # KRT 0.19 holds tracks off NPTH holes at its flat 0.20, under
        # linux-computer's 0.25 min_hole_clearance: 23 hole_clearance errors
        # and the batch thrown away. The launcher raises that floor to the
        # board's rule.
        npth = rc.hole_floor(pro)
        batches = _krt_batches(nets)
        ran = _krt_run_batches(
            lambda extra, t: rc.run_krt(krt, "route.py", staged, out, extra,
                                        floors, fab, 0.05, t,
                                        npth_clearance=npth),
            batches, layers, wide, timeout_s,
            on_done=lambda: os.replace(out, staged))
        # KRT lays every net at its own default width: a power net comes out
        # under its .kicad_dru width rule (50-199 track_width errors on a
        # dense board, and the whole pass discarded). Strip what it laid
        # below the floor; the maze finish routes those at the rule width.
        narrow = _narrow_new_tracks(staged, dru_widths, before_uuids,
                                    necks)
        if narrow:
            route_edit.apply_ops(staged, [{"op": "remove", "uuid": u}
                                          for u in narrow])
        # KRT can leave sub-grid crumbs (e.g. a 0.017 mm dangling stub) that
        # KiCad flags track_dangling but sit below route_cleanup's touch
        # tolerance. Removal is connectivity-safe: neighbouring round caps
        # overlap far beyond the crumb length.
        crumb_ops = [
            {"op": "remove", "uuid": m.group(1)}
            for m in rc._SEG_BLOCK_RE.finditer(
                staged.read_text(encoding="utf-8"))
            if _seg_len(m.group(0)) < 0.05]
        if crumb_ops:
            route_edit.apply_ops(staged, crumb_ops)
        if refill:
            kc.run_drc(cli, staged, refill=True, save_board=True)
        after = kc.run_drc(cli, staged, parity=parity, all_track_errors=True)
        b_err = {k: v for k, v in _err_counts(drc).items()}
        a_err = _err_counts(after)
        # KRT knows no barrier (net-wide clearances only): a finish that puts
        # copper into one isn't better, however many nets it connects
        better = (sum(a_err.values()) < sum(b_err.values())
                  and not (set(a_err) - set(b_err))
                  and _barrier_errors(after) <= _barrier_errors(drc))
        if not better:
            shutil.copy2(backup, staged)
            return {"kept": False, "nets": nets, "plane_nets_left": left,
                    "ripped_vias": len(rip), "narrow_stripped": len(narrow),
                    "errors_before": b_err, "errors_after": a_err,
                    **({"batches": ran} if len(batches) > 1 else {})}
        return {"kept": True, "nets": nets, "plane_nets_left": left,
                "ripped_vias": len(rip),
                "narrow_stripped": len(narrow),
                "errors_before": b_err, "errors_after": a_err, "drc": after,
                **({"batches": ran} if len(batches) > 1 else {})}
    except CheckError as exc:
        shutil.copy2(backup, staged)
        return {"kept": False, "nets": nets, "plane_nets_left": left,
                "error": str(exc)[:300]}


KRT_BATCH = 12
KRT_FINISH_S = 600


def _krt_time_warning(facts: dict | None, limit_s: int) -> str | None:
    """What the KRT finish left undone when its time ran out, and the flag
    that gives it more (#2100: 1 batch of 11 ran on a 248-net board, and no
    flag raised the cap). None when time wasn't what stopped it."""
    facts = facts or {}
    ran = facts.get("batches") or {}
    cut = str(ran.get("cut") or facts.get("error") or "")
    if "out of time" not in cut and "timed out" not in cut:
        return None
    n = len(facts.get("nets") or [])
    total = ran.get("total") or len(_krt_batches(facts.get("nets") or []))
    done, nets_done = ran.get("done", 0), ran.get("nets_done", 0)
    return (f"the KRT finish ran out of time after {done} of {total} "
            f"batch(es): {total - done} batch(es), {n - nets_done} of {n} "
            f"nets, left out; --krt-finish-s gives it more than {limit_s} s")


def _krt_batches(nets: list[str], size: int = KRT_BATCH) -> list[list[str]]:
    """The KRT finish's nets in runs of at most size, in their order. One
    KRT process for linux-computer's 151 finish nets grew to 3.2 GB and was
    still routing at its 600 s cap, so the whole pass was thrown away; a
    process per batch frees its memory when it exits, and the
    batches done before the time runs out are kept."""
    return [nets[i:i + size] for i in range(0, len(nets), size)] or [[]]


def _krt_run_batches(run, batches: list[list[str]], layers: list[str],
                     wide: dict[str, float], timeout_s: int,
                     on_done) -> dict:
    """run(extra, timeout_s) is one KRT route.py run on the board as it
    stands; on_done() adopts its output. One batch runs exactly as the
    single call always did; with several, each runs without rip-up
    (--max-ripup 0: KRT's tap rip-up retries took a 5-net run on
    linux-computer from 1.28 to 2.19 GB for the same result), all share
    timeout_s, and when one fails or no time is left the batches before it
    stand. A first batch that fails raises, as the single call did.
    Returns {"total", "done", "nets_done", "cut"}."""
    deadline = time.monotonic() + timeout_s
    ran: dict = {"total": len(batches), "done": 0, "nets_done": 0}
    for i, part in enumerate(batches):
        left = int(deadline - time.monotonic())
        if i and left < 30:
            ran["cut"] = "out of time"
            break
        extra = ["--nets", *part, *layers]
        pw = sorted(n for n in wide if n in part)
        if pw:
            extra += ["--power-nets", *pw, "--power-nets-widths",
                      *[f"{wide[n]:g}" for n in pw],
                      "--no-power-tap-neckdown"]
        if len(batches) > 1:
            extra += ["--max-ripup", "0"]
        try:
            run(extra, left if i else timeout_s)
        except CheckError as exc:
            if not i:
                raise
            ran["cut"] = str(exc)[:200]
            break
        on_done()
        ran["done"] += 1
        ran["nets_done"] += len(part)
    return ran


def krt_widths(wide: dict[str, float], necks: dict) -> dict[str, float]:
    """The width KRT routes each wide net at: its neck width where it has a
    neck zone (rules_gen's aiee_pwr_neck, #937; the narrowest, so it leaves
    every necked pad), else its .kicad_dru floor."""
    out = dict(wide)
    for n in wide:
        ws = [w for zs in (necks.get(n) or {}).values() for _, w in zs]
        if ws:
            out[n] = min(out[n], min(ws))
    return out


_narrow_new_tracks = necklib.narrow_new_tracks   # #1153: route_edit shares it


NECKDOWN_TOL_MM = 0.005   # #998: Freerouting's pin neckdown runs this far
#                           under the pad's width (0.2498 for a 0.25 pad)


def _snap_neckdowns(staged: Path, before: set) -> list[str]:
    """Widen Freerouting's pin neckdowns to their neck width (#998).

    Freerouting takes one width per net, but it necks a trace down where
    it meets a pin narrower than the trace (its own neckdown), so a
    fine-pitch power pad does get out. It lays that stub a hair under the
    pin's width, though, and a courtyard neck rule (necklib, rules_gen's
    aiee_pwr_neck) sized to the pad then fails DRC by 0.2 um. A new track
    wholly in its net's neck zone and under the neck width by no more than
    NECKDOWN_TOL_MM is set to the neck width. Returns the uuids it widened.
    """
    necks = necklib.read_necks(staged)
    if not necks:
        return []
    import route_critical as rc
    want = {}
    for t in geom.BoardGeom.from_file(staged).tracks_of():
        if t.uuid in before or not t.uuid or t.net not in necks:
            continue
        nw = necklib.neck_width(necks, t.net, t.layer, t.shape)
        if nw is not None and nw - NECKDOWN_TOL_MM <= t.width < nw - 1e-6:
            want[t.uuid] = nw
    if not want:
        return []
    # A text edit, not route_edit's set_width: that skips a change under
    # its 1 um position tolerance, and this one is 0.2 um.
    done = []

    def widen(m):
        nw = want.get(m.group(1))
        if nw is None:
            return m.group(0)
        done.append(m.group(1))
        return rc._SEG_FIELD_RES["width"].sub(f"(width {nw:g})", m.group(0),
                                              count=1)
    text = staged.read_text()
    staged.write_text(rc._SEG_BLOCK_RE.sub(widen, text))
    return done


def _board_min_width(staged: Path) -> float:
    """The .kicad_pro's rules.min_track_width beside `staged`, 0 when it
    names none (no stock default: a guessed floor would strip good copper)."""
    try:
        proj = json.loads(staged.with_suffix(".kicad_pro").read_text(
            encoding="utf-8"))
        rules = proj["board"]["design_settings"]["rules"]
        return float(rules.get("min_track_width") or 0.0)
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0


def _strip_sub_floor(staged: Path, before: set) -> list[str]:
    """Strip the tracks the SES import laid under their width floor (#1646).

    Freerouting 2.5/2.6 lay short segments a hair under the board's
    min_track_width (0.1874 against 0.2 mm) and report 0 violations; KiCad's
    DRC then fails the rung on track_width. The floor is the larger of the
    board minimum and the net's .kicad_dru width rule; a track wholly in its
    net's neck zone at no less than the neck width keeps (as for KRT's
    tracks, necklib.under_width_rules). Only tracks not on the board before
    the import go. The finishes relay the gap at the rule width. Returns the
    uuids stripped."""
    import route_critical as rc
    board_min = _board_min_width(staged)
    dru = rc.dru_net_floors(staged.with_suffix(".kicad_dru"), "track_width")
    bg = geom.BoardGeom.from_file(staged)
    new = {t.uuid for t in bg.tracks_of() if t.uuid and t.uuid not in before}
    if not new:
        return []
    floors = {t.net: max(board_min, dru.get(t.net, 0.0))
              for t in bg.tracks_of() if t.uuid in new}
    gone = [r["uuid"] for r in necklib.under_width_rules(
        bg, floors, necklib.read_necks(staged), new)]
    if gone:
        route_edit.apply_ops(staged, [{"op": "remove", "uuid": u}
                                      for u in gone])
    return gone


def _seg_len(block: str) -> float:
    import route_critical as rc
    try:
        sx, sy = map(float, rc._SEG_FIELD_RES["start"].search(block).groups())
        ex, ey = map(float, rc._SEG_FIELD_RES["end"].search(block).groups())
    except AttributeError:
        return float("inf")
    return ((ex - sx) ** 2 + (ey - sy) ** 2) ** 0.5


def _variance(graded: list[dict]) -> dict:
    """[min, max] of each grade over the candidates --tries imported."""
    return {k: [min(g[k] for g in graded), max(g[k] for g in graded)]
            for k in ("drc_unrouted_nets", "drc_errors", "drc_total")}


def _barrier_errors(report: dict) -> int:
    return sum("aiee_iso_" in str(v.get("description") or v.get("msg") or "")
               for v in report.get("violations", []))


def _err_counts(report: dict) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in report["violations"]:
        if v.get("severity") == "error":
            key = f"{v.get('source')}:{v.get('check')}"
            out[key] = out.get(key, 0) + 1
    return out


def _outline_meets(zone, want) -> bool:
    from shapely.geometry import Polygon  # noqa: PLC0415
    return Polygon(zone.outline).buffer(0).intersects(want)


def _planes_missing(bg, constraints: dict | None) -> tuple[list[dict], dict]:
    """-> (the planned planes with no fill, facts). The plan is planes_gen's
    own (#2102). A plan written in constraints is held to its net, layer and
    region. The defaults are only a guess at what the designer wanted, so a
    default plane also counts as there when its net is poured on another
    layer, or when another net's pour already has its layer."""
    import planes_gen  # noqa: PLC0415 (it pulls in shapely's plan code)
    written = isinstance((constraints or {}).get("planes"), list)
    if written and not constraints["planes"]:
        return [], {"plan": "none", "planned": 0}
    try:
        plan, meta = planes_gen.build_plan(bg, constraints)
    except CheckError as e:
        if written:
            raise CheckError(f"constraints planes can't be planned: {e}. Fix "
                             "the entry and run scripts/planes_gen.py, or "
                             "pass --no-planes to route without planes")
        return [], {"plan": "defaults", "planned": 0, "note": str(e)}
    # a teardrop is a zone too, but no pour
    pours = [z for z in bg.zones_of() if not z.teardrop]
    eps = planes_gen.FILL_EPS_MM2
    filled = {(z.net, la) for z in pours for la in z.fills
              if z.fill_on(la).area > eps}
    missing = []
    for z in plan:
        net, layer, want = z["net"], z["layer"], planes_gen._shape(z)
        own = [p for p in pours if p.net == net
               and (layer in p.layers or layer in p.fills)]
        if sum(p.fill_on(layer).intersection(want).area for p in own) > eps:
            continue
        if meta["source"] == "defaults" and any(
                n == net or la == layer for n, la in filled):
            continue
        drawn = any(len(p.outline) > 2 and _outline_meets(p, want)
                    for p in own)
        missing.append({"net": net, "layer": layer, "zone": drawn})
    return missing, {"plan": meta["source"], "planned": len(plan)}


def _planes_error(missing: list[dict], plan: str, pcb: Path) -> CheckError:
    rows = "; ".join(
        f"{m['net']} on {m['layer']} "
        + ("has a zone that needs a fill (it filled to nothing)"
           if m["zone"] else "has no zone") for m in missing)
    by = "constraints planes" if plan == "constraints" else \
        "planes_gen's defaults, this board has no planes list in constraints"
    return CheckError(
        f"planned planes aren't poured: {rows} (plan: {by}). Pour them "
        f"first: scripts/planes_gen.py --pcb {pcb}. A board that has no "
        'planes says so with "planes": [] in constraints.json; --no-planes '
        "routes this one without them")


def _oom_error(facts: dict, what: str, work: Path) -> CheckError:
    heap = facts.get("heap_mb")
    cap = f"its {heap} MB heap" if heap else "Java's default heap"
    return CheckError(
        f"Freerouting ran out of {cap} on {what}; give the job more memory "
        "(a bigger heavy budget) or set HWDE_FR_HEAP_MB, see routelib "
        f"FR_HEAP_SHARE; logs in {work} (board untouched)")


def route_probe(pcb: Path, *, passes: int = 4, timeout_s: int = 180,
                work_dir: Path | None = None) -> dict:
    """Capped-effort routability probe. Never modifies the board.

    Returns {"completion": float|None, "unrouted": int|None, ...}. For
    place_anneal wiring see place_anneal.anneal(route_probe=...) - S10.
    """
    pcb = Path(pcb).resolve()
    cli, bp, java, jar = _tools()
    # .resolve(): Freerouting runs with cwd=dsn.parent and KRT with
    # cwd=<plugins dir>, so relative work paths break silently
    # (LEARNINGS 1318; same fix as route_critical).
    work = _fresh_work_dir(Path(work_dir).resolve() if work_dir
                           else pcb.parent / "route_probe")
    staged = _stage_board(pcb, work)
    bg = geom.BoardGeom.from_file(staged)
    if bg.zones_of() and any(not z.filled for z in bg.zones_of()):
        kc.run_drc(cli, staged, refill=True, save_board=True)
        bg = geom.BoardGeom.from_file(staged)  # power layers need fresh fills
    dsn, ses = work / "probe.dsn", work / "probe.ses"
    _export_dsn(bp, staged, dsn, _closed_layers(
        "auto", bg, _board_layer_types(staged.read_text(encoding="utf-8")))[1],
        work)
    _dsn_net_rules(staged, dsn)
    _dsn_layer_widths(staged, dsn)
    _dsn_track_bans(staged, dsn, bg)
    _dsn_courtyards(staged, dsn)
    _dsn_hole_rules(staged, dsn, bg)
    _dsn_hdi_sites(dsn, bg)
    _dsn_fp_copper(dsn, bg)
    _dsn_connector_areas(dsn, bg)
    merged = _dsn_merge_wires(dsn)
    _dsn_barriers(staged, dsn)
    facts = routelib.run_freerouting(
        java, jar, dsn, ses, rung={"mp": passes}, timeout=timeout_s,
        log_file=work / "probe.log")
    if facts.get("oom"):
        raise _oom_error(facts, "the probe", work)
    facts["completion"] = routelib.completion_fraction(facts)
    facts["dsn_wires_merged"] = merged
    return facts


# copper on the board before routing (route_critical's nets, a BGA's via
# array) is the designer's: the maze finisher's error rip must leave it, and
# whatever still goes is reported by net and position (#655). Matched by
# geometry, not uuid: the SES round trip may give an echoed item a new one.
PRE_TOL = 0.005   # mm; Freerouting's SES coordinates round under this


def _preexisting(bg) -> dict:
    return {"vias": [(v.net, v.at, v.drill) for v in bg.vias_of()],
            "tracks": [(t.net, t.layer, t.shape) for t in bg.tracks_of()]}


def _teardrop_vias(pcb: Path) -> list[tuple]:
    """(net, at) of the vias with KiCad's teardrop setting on: the escape
    sets it on its inner-layer ring breakouts (route_escape
    enable_breakout_teardrops)."""
    import sexpdata
    import teardroplib as tdl
    root = sexpdata.loads(Path(pcb).read_text(encoding="utf-8"))
    out = []
    for v in tdl._kids(root, "via"):
        if not tdl._enabled(v):
            continue
        at, net = tdl._kid(v, "at"), tdl._kid(v, "net")
        if at is None or net is None:
            continue
        nn = tdl._strs(net) or [str(x) for x in tdl._nums(net)]
        out.append((nn[0] if nn else None, tuple(tdl._nums(at)[:2])))
    return out


def _restore_teardrops(bp, staged: Path, work: Path, td: list) -> int:
    """KiCad's SES import replaces every via, the teardrop setting with it:
    turn it back on for the vias that had it before routing (same net, same
    spot). Returns how many."""
    if not td:
        return 0
    import teardroplib as tdl

    def near(net, at, pts):
        return any(n == net and abs(at[0] - a[0]) <= PRE_TOL
                   and abs(at[1] - a[1]) <= PRE_TOL for n, a in pts)
    on = _teardrop_vias(staged)
    uu = [v.uuid for v in geom.BoardGeom.from_file(staged).vias_of()
          if v.uuid and near(v.net, v.at, td) and not near(v.net, v.at, on)]
    if not uu:
        return 0
    cfg = tdl.config(None)
    res = routelib.run_worker(bp, {
        "verb": "enable", "board": str(staged), "out": str(staged),
        "vias": uu, "pads": [],
        "params": {k: cfg[k] for k in (
            "length_ratio", "max_length_mm", "width_ratio", "max_width_mm",
            "filter_ratio", "curved")}},
        work, worker=SCRIPTS / "lib" / "teardrop_swig.py")
    return len(uu) - len(res.get("missing") or [])


def _neck_routed(bp, staged: Path, work: Path, pre: dict) -> list:
    """Neck the routed tracks too wide for a drop on a via with teardrops
    on (#1320): Freerouting and the maze pass lay a net at its width, and
    KiCad makes no drop for a track at or over filter_ratio x the via's
    size, so a track that ends on a via the run turned teardrops back on
    for narrows from it out past where the drop ends (teardroplib
    neck_board, route_finish neck_fns). Tracks there before routing stay
    as they are. Returns the necks."""
    import route_finish
    import teardroplib as tdl
    bg = geom.BoardGeom.from_file(staged)
    vias = route_finish.board_drop_vias(staged, bg)
    if not vias:
        return []
    keep = _protect_uuids(pre, bg)
    nets = {v["net"] for v in vias}
    tracks = [t for t in bg.tracks_of() if t.uuid and t.uuid not in keep
              and t.net in nets]
    if not tracks:
        return []
    rules = route_finish.board_rules(staged, bg)
    width_of, board_at = route_finish.neck_fns(
        bg, rules, vias, {t.uuid for t in tracks})
    ops, necks = tdl.neck_board(tracks, vias, width_of, board_at)
    if ops:
        route_edit.apply_ops(staged, ops)
    return necks


def _teardrops_back(bp, cli, staged: Path, work: Path, td: list, *,
                    parity: bool, pre: dict | None = None,
                    necks: list | None = None) -> tuple[int, dict | None]:
    """_restore_teardrops, then (with pre, the copper from before routing)
    the necks of the routed tracks too wide for those vias' drops
    (_neck_routed, listed in necks), then a refill and a fresh DRC when it
    turned any back on or necked any: the setting makes no copper, KiCad
    builds the teardrop zones on a refill, and the report's DRC has to see
    them (6-layer bench: 12 restored, then 0 drops and 12
    dfm_ring_breakout until refilled). Returns (restored, drc or None when
    nothing changed)."""
    n = _restore_teardrops(bp, staged, work, td)
    got = _neck_routed(bp, staged, work, pre) if td and pre else []
    if necks is not None:
        necks += got
    if not n and not got:
        return 0, None
    kc.run_drc(cli, staged, refill=True, save_board=True)
    return n, kc.run_drc(cli, staged, parity=parity, all_track_errors=True)


def _pre_index(pre: dict) -> dict:
    import shapely
    by: dict = {}
    for net, layer, line in pre["tracks"]:
        by.setdefault((net, layer), []).append(line)
    return {k: shapely.union_all(v).buffer(PRE_TOL) for k, v in by.items()}


def _protect_uuids(pre: dict, bg) -> set[str]:
    """uuids of the board's tracks and vias that were there before routing."""
    vias = {}
    for net, at, drill in pre["vias"]:
        vias.setdefault(net, []).append((at, drill))
    out = set()
    for v in bg.vias_of():
        if v.uuid and any(abs(v.at[0] - a[0]) <= PRE_TOL
                          and abs(v.at[1] - a[1]) <= PRE_TOL
                          and abs(v.drill - d) <= PRE_TOL
                          for a, d in vias.get(v.net, ())):
            out.add(v.uuid)
    idx = _pre_index(pre)
    for t in bg.tracks_of():
        area = idx.get((t.net, t.layer))
        if t.uuid and area is not None and area.covers(t.shape):
            out.add(t.uuid)
    return out


def _lost_preexisting(pre: dict, bg) -> list[dict]:
    """Copper from before routing the routed board no longer has: a via with
    no via of its net at its place, a track whose centreline its net's
    tracks on that layer no longer cover."""
    import shapely
    lost = []
    have: dict = {}
    for v in bg.vias_of():
        have.setdefault(v.net, []).append(v.at)
    for net, at, _drill in pre["vias"]:
        if not any(abs(a[0] - at[0]) <= PRE_TOL and abs(a[1] - at[1]) <= PRE_TOL
                   for a in have.get(net, ())):
            lost.append({"kind": "via", "net": net,
                         "at": [round(at[0], 4), round(at[1], 4)]})
    by: dict = {}
    for t in bg.tracks_of():
        by.setdefault((t.net, t.layer), []).append(t.shape)
    now = {k: shapely.union_all(v).buffer(PRE_TOL) for k, v in by.items()}
    for net, layer, line in pre["tracks"]:
        area = now.get((net, layer))
        if area is None or not area.covers(line):
            (x1, y1), (x2, y2) = line.coords[0], line.coords[-1]
            lost.append({"kind": "track", "net": net, "layer": layer,
                         "start": [round(x1, 4), round(y1, 4)],
                         "end": [round(x2, 4), round(y2, 4)]})
    return lost


def _item_block(text: str, uuid: str) -> str | None:
    """The whole `(segment|arc|via ...)` block of the board item with this
    uuid, as the file has it."""
    i = text.find(f'(uuid "{uuid}")')
    j = i
    while i > 0 and j > 0:
        j = text.rfind("(", 0, j)
        if j < 0:
            return None
        head = text[j + 1:j + 12].split(None, 1)[0] if text[j + 1:j + 12] \
            else ""
        if head not in ("segment", "arc", "via"):
            continue
        try:
            end = routelib._sexp_end(text, j)
        except CheckError:
            return None
        return text[j:end] if end > i else None
    return None


def _restore_fixed(pristine: Path, trial: Path, fixed: dict) -> list[dict]:
    """Put back the copper Freerouting was told to keep that the SES import
    took (#664): a locked track or via, or an unlocked one KiCad's export
    folded into a locked chain's `(type fix)` wire. KiCad's import deletes
    every unlocked track and Freerouting sends no fix wire back, so that
    one is gone. Each goes back as it was drawn (its own block from the
    board before the import, uuid and lock as they were). Returns them by
    net and position."""
    import route_finish
    before = geom.BoardGeom.from_file(pristine)
    segs = {(ly, tuple(round(c, 3) for c in a), tuple(round(c, 3) for c in b))
            for ly, a, b in fixed.get("segs", ())}
    vias = [tuple(round(c, 3) for c in at) for at in fixed.get("vias", ())]

    def on_fix(t) -> bool:
        if t.locked:
            return True
        a, b = (tuple(round(c, 3) for c in t.shape.coords[i]) for i in (0, -1))
        return (t.layer, a, b) in segs or (t.layer, b, a) in segs

    def via_fix(v) -> bool:
        return v.locked or any(abs(v.at[0] - x) <= PRE_TOL
                               and abs(v.at[1] - y) <= PRE_TOL
                               for x, y in vias)
    keep = [t for t in before.tracks_of() if t.uuid and on_fix(t)] + \
        [v for v in before.vias_of() if v.uuid and via_fix(v)]
    if not keep:
        return []
    after = geom.BoardGeom.from_file(trial)
    have = {x.uuid for x in list(after.tracks_of()) + list(after.vias_of())}
    lost_at = _lost_preexisting(_preexisting(before), after)
    gone = {(d["net"], tuple(d["at"])) for d in lost_at if d["kind"] == "via"}
    gone |= {(d["net"], d["layer"], tuple(d["start"]), tuple(d["end"]))
             for d in lost_at if d["kind"] == "track"}
    old = pristine.read_text(encoding="utf-8")
    back, blocks = [], []
    for x in keep:
        if isinstance(x, geom.Via):
            key = (x.net, (round(x.at[0], 4), round(x.at[1], 4)))
        else:
            (x1, y1), (x2, y2) = x.shape.coords[0], x.shape.coords[-1]
            key = (x.net, x.layer, (round(x1, 4), round(y1, 4)),
                   (round(x2, 4), round(y2, 4)))
        if key not in gone or x.uuid in have:
            continue
        blk = _item_block(old, x.uuid)
        if blk:
            blocks.append(blk)
            back.append(x.uuid)
    if not blocks:
        return []
    text = trial.read_text(encoding="utf-8").rstrip()
    trial.write_text(text[:-1].rstrip() + "\n\t" + "\n\t".join(blocks)
                     + "\n)\n", encoding="utf-8")
    return route_finish.describe_copper(before, back)


def _rung_rank(facts: dict) -> tuple | None:
    """Sort key of a rung that wrote a session, or None when it wrote none.
    A session saved at the job timeout before pass 1 ended has no unrouted
    count in the log. It still holds what the pass had joined, so it ranks
    behind every counted session instead of being dropped."""
    if not facts.get("ses_written"):
        return None
    left = facts.get("unrouted")
    return (math.inf if left is None else left,
            -(facts.get("final_score") or 0.0))


def _open_and_errors(drc: dict) -> tuple[int, int]:
    """Open connections, and the errors that aren't one, of a DRC report."""
    errors = {k: n for k, n in _err_counts(drc).items()
              if not k.startswith("unconnected:")}
    return (sum(v.get("source") == "unconnected" for v in drc["violations"]),
            sum(errors.values()))


def _all_timed_out(rungs: list[dict]) -> bool:
    """Every rung that ran was killed at the time limit (hard or stall)
    before Freerouting wrote its session."""
    return bool(rungs) and all(r.get("timed_out") and not r.get("ses_written")
                               for r in rungs)


def _timeout_report(pcb: Path, rungs: list[dict], limit: int, work: Path,
                    fallback: str, **facts) -> dict:
    """The report of a run whose every Freerouting rung hit the time limit
    with no session (an escaped board: passes of 30 s to 3.5 min on a
    6-layer BGA field). Not a crash and not a routed board: the board is
    untouched, the routing is NOT JUDGED, and the reason says why, with
    the last pass each rung reached so the caller can raise --timeout-s.
    When every rung's log says the session completed with Freerouting's own
    job timeout and still no SES came, the time limit was not the cause:
    the CLI missed writing it (#1565), more time would not help, and the
    kind is route_session_unwritten."""
    last = [{"rung": r["rung"], "passes": r.get("passes"),
             "unrouted_at_kill": r.get("unrouted"),
             "kill_reason": r.get("kill_reason"),
             "still_routing": r.get("still_routing"),
             "job_timeout_hit": r.get("job_timeout_hit")} for r in rungs]
    if all(r.get("job_timeout_hit") for r in rungs):
        kind = "route_session_unwritten"
        why = (f"{kind}: every Freerouting rung ({len(rungs)}) ended its "
               "session at Freerouting's job timeout but wrote no SES, and "
               f"{fallback}; the board is untouched and its routing not "
               "judged (a Freerouting CLI fault, #1565: more time will not "
               "help; check the overlay class is on the classpath)")
    else:
        kind = "route_timeout"
        why = (f"{kind}: every Freerouting rung ({len(rungs)}) hit the "
               f"{limit} s limit before writing a session and {fallback}; "
               "the board is untouched and its routing not judged (raise "
               "--timeout-s, or fewer passes per rung)")
    v = checklib.violation("route_auto", "error", None, None, None, [], why,
                           "route_auto", kind=kind,
                           rungs=last, limit_s=limit)
    return {"script": "route_auto", "status": "violations",
            "board": str(pcb), "counts": checklib.summarize([v]),
            "violations": [v],
            "facts": {"completion": None, "nothing_to_judge": why,
                      "timed_out": True, "rungs": rungs, "best_rung": None,
                      "work_dir": str(work), **facts}}


def _maze_no_rip_retry(maze, deadline: float | None = None) -> dict:
    """maze(rip_board) runs route_finish.finish_staged on the staged board.
    When a rip of another net's track left that net split, the island guard
    (#939) undoes every pass from the first rip on, the good joins with it
    (kept False, rip_split_undone). On an escaped BGA field the dog-bones
    crowd the channels, so the ripped net has no way back: the 6-layer
    bench's U1 ripped /A4_1 and kept nothing, 19 left where the same pass
    without ripping ends at 7. Once more without ripping the board's
    tracks keeps the joins that need no rip; the first try's numbers ride
    along as retry_no_rip_board. When finish_staged kept something all the
    same (joins laid again, rip_joins_back, or passes before the split,
    #2100), the retry goes on from there, and the first try's facts stand
    if it adds nothing. Past deadline (time.monotonic()) the retry is
    skipped (deadline_skipped)."""
    facts = maze(True)
    back = facts.get("kept")
    if not facts.get("rip_split_undone"):
        return facts
    if deadline is not None and time.monotonic() >= deadline:
        facts.setdefault("deadline_skipped", []).append("no_rip_retry")
        return facts
    first = {k: facts.get(k) for k in (
        "unconnected_before", "unconnected_after", "rip_split_undone")}
    again = maze(False)
    if back and not again.get("kept"):
        facts["retry_no_rip_board"] = {
            "added": 0, "unconnected_after": again.get("unconnected_after")}
        return facts
    again["retry_no_rip_board"] = first
    if back and "rip_joins_back" in facts:
        again["rip_joins_back"] = facts["rip_joins_back"]
    return again


WIDE_RIP_NETS = 6


def _maze_wide_rip(maze, facts: dict,
                   deadline: float | None = None) -> dict | None:
    """maze(rip_board, rip_nets) as in _maze_no_rip_retry. A connection
    walled in by more nets than route_finish rips at once (4) fails with
    rip_over_budget; when the maze's last pass leaves one that needs at
    most WIDE_RIP_NETS, the maze runs once more with that budget on the
    board as it stands (finish_staged keeps a pass only if fewer stay
    unconnected and no error type grows). The 6-layer bench's U2 /B5_2,
    an edge ball boxed in by six nets of the escaped field, routed with
    six and all six routed again: 3 unconnected to 2. None when no
    connection asks for it, and past deadline ("wide_rip" joins
    facts' deadline_skipped list, after a no_rip_retry skip if any)."""
    passes = facts.get("passes") or []
    need = [c["rip_over_budget"] for c in (passes[-1].get("connections")
                                           or [] if passes else [])
            if c.get("status") != "routed" and c.get("rip_over_budget")]
    if not need or min(need) > WIDE_RIP_NETS:
        return None
    if deadline is not None and time.monotonic() >= deadline:
        facts.setdefault("deadline_skipped", []).append("wide_rip")
        return None
    return maze(True, WIDE_RIP_NETS)


def _maze_rounds(finish, drc: dict, deadline: float | None = None
                 ) -> tuple[dict, dict]:
    """The maze finish with its no-rip retry and wide rip. Every round
    starts from the DRC of the board as the round before left it.
    finish(drc, rip_board, rip_nets) runs finish_staged. Returns (facts,
    the DRC of the board now)."""
    dropped: set = set()    # nets a round left out (#2100)

    def maze(rip_board, rip_nets=4):
        nonlocal drc
        f = finish(drc, rip_board, rip_nets)
        dropped.update(f.pop("dropped_nets", []))
        if f.get("kept"):
            drc = f["drc"]
        return f

    facts = _maze_no_rip_retry(maze, deadline)
    facts.pop("drc", None)
    wide = _maze_wide_rip(maze, facts, deadline) if _drc_unrouted(drc) \
        else None
    if wide is not None:
        facts["wide_rip"] = {"rip_nets": WIDE_RIP_NETS, **{
            k: wide.get(k) for k in ("kept", "unconnected_before",
                                     "unconnected_after",
                                     "rip_split_undone")}}
    dropped &= set(_drc_unrouted(drc))      # a later round's join
    if dropped:
        facts["dropped_nets"] = sorted(dropped)
    return facts, drc


def _grade(drc: dict) -> tuple[int, int]:
    return len(_drc_unrouted(drc)), sum(_err_counts(drc).values())


def _escapes_back(staged: Path, snap: Path, drops: list[dict], drc: dict,
                  regrade, spare: Path) -> tuple[list[dict], dict]:
    """#1374: the escape drop is kept or undone for the whole batch, so a
    ball the finishes still could not route lost its escape for good when
    the drop helped the others (the 6-layer bench's U2 /B5_2, 14 to 3
    unconnected). Each such ball's dropped copper is copied back from the
    snapshot taken before the drop, one ball at a time, and kept only if
    the DRC grade (unrouted nets, errors) is no worse: the ball keeps its
    stub for a later pass or a hand join. regrade() refills and re-runs
    the DRC of staged; spare holds staged while a ball is tried. Returns
    the balls given back and the DRC after."""
    back = []
    for d in drops:
        if d["net"] not in _drc_unrouted(drc):
            continue
        shutil.copy2(staged, spare)
        route_edit.apply_ops(staged, [{"op": "copy_from", "pcb": str(snap),
                                       "uuid_prefix": list(d["uuids"])}])
        after = regrade()
        if _grade(after) <= _grade(drc):
            drc = after
            back.append({k: d[k] for k in ("ref", "ball", "net")})
        else:
            shutil.copy2(spare, staged)
    return back, drc


def _ball_islands(bg, net: str) -> list[dict]:
    """The net's tracks, vias and pads grouped into copper islands (same
    layer and touching), each {"pads": [(ref, number)], "uuids": [...]}."""
    items: list[tuple[set, object, tuple | None, str | None]] = []
    for t in bg.tracks_of(net=net):
        items.append(({t.layer}, t.poly, None, t.uuid))
    for v in bg.vias_of(net=net):
        items.append((set(v.layers), v.poly, None, v.uuid))
    for p in bg.pads_of(net=net):
        items.append((set(p.layers), p.poly, (p.ref, p.number), None))
    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if items[i][0] & items[j][0] and \
                    items[i][1].distance(items[j][1]) < 1e-4:
                parent[find(j)] = find(i)
    groups: dict[int, dict] = {}
    for i, (_, _, pad, uuid) in enumerate(items):
        g = groups.setdefault(find(i), {"pads": [], "uuids": []})
        if pad:
            g["pads"].append(pad)
        elif uuid:
            g["uuids"].append(uuid)
    return list(groups.values())


def _enclosed_balls(bg, b) -> set[str]:
    """Pad numbers of b's balls two or more rings deep in a fine field
    (pitch <= bgalib.FINE_PITCH_MM): no track fits between two balls of
    the outer rings and their through vias block every layer, so such a
    ball gets out only by route_escape's way (a gate trade, row 139), never
    from its bare pad. The 6-layer bench's U2 /B3_2, escaped through a
    traded gate and unrouted after Freerouting, lost its escape to the drop
    and then had no path on the grid. Empty for a coarser or rotated
    field."""
    import bgalib
    if b.pitch > bgalib.FINE_PITCH_MM + 1e-6:
        return set()
    x0, y0, x1, y1 = b.bbox
    nr = round((y1 - y0) / b.pitch) + 1
    nc = round((x1 - x0) / b.pitch) + 1
    out = set()
    for pad in bg.pads_of(ref=b.ref):
        if pad.number not in b.nets:
            continue
        c = (pad.center[0] - x0) / b.pitch
        r = (pad.center[1] - y0) / b.pitch
        if abs(c - round(c)) > 0.05 or abs(r - round(r)) > 0.05:
            return set()
        r, c = round(r), round(c)
        if min(r, c, nr - 1 - r, nc - 1 - c) >= 2:
            out.add(pad.number)
    return out


def _needs_hdi(bg, pro: Path, unrouted: list[str]) -> list[dict]:
    """The unrouted nets no 2-layer-span via can get out (#1539): a ball
    one ring or more inside a field whose escape budget (bgalib.
    escape_params at route_escape's fab floors) fails street, gap and
    channel alike, on a stack with no HDI spans (hdilib.board_build) and
    no free filled via-in-pad (route_escape.free_filled_via_layers). Such
    a ball has no track between its outer neighbours and no via beside it,
    so the router could never finish it: it is not judged ("needs HDI"),
    not counted unrouted. An HDI build, a stack with free via-in-pad, an
    outer-ring ball, a field any budget fits and an off-grid field keep
    their unrouted nets."""
    import bgalib
    import route_escape as resc
    bad = set(unrouted)
    if not bad or hdilib.board_build(bg)[0]:
        return []
    if len(bg.copper_layers) in resc.free_filled_via_layers():
        return []
    floors = resc.escape_floors(pro)
    out = []
    for b in bgalib.find_bgas(bg):
        if not bad.intersection(b.nets.values()):
            continue
        ep = bgalib.escape_params(b, floors)
        if any(v["ok"] for v in ep["budget"].values()):
            continue
        x0, y0, x1, y1 = b.bbox
        nr = round((y1 - y0) / b.pitch) + 1
        nc = round((x1 - x0) / b.pitch) + 1
        hits = []
        for pad in bg.pads_of(ref=b.ref):
            if pad.number not in b.nets:
                continue
            c = (pad.center[0] - x0) / b.pitch
            r = (pad.center[1] - y0) / b.pitch
            if abs(c - round(c)) > 0.05 or abs(r - round(r)) > 0.05:
                hits = []
                break
            ring = min(round(r), round(c), nr - 1 - round(r),
                       nc - 1 - round(c))
            if ring >= 1 and pad.net in bad:
                hits.append({"net": pad.net, "ref": b.ref,
                             "ball": pad.number, "ring": ring})
        why = (f"pitch {b.pitch} mm, pad {b.pad_d} mm: "
               + ", ".join(f"{k} {v['have']}<{v['need']}"
                           for k, v in ep["budget"].items())
               + f" mm at {ep['via_size']}/{ep['via_drill']} vias")
        out += [dict(h, why=why) for h in hits]
    seen: set[str] = set()
    return [h for h in sorted(out, key=lambda h: (h["net"], h["ball"]))
            if not (h["net"] in seen or seen.add(h["net"]))]


def _escape_drops(bg, unrouted: list[str], protect: set[str]) -> list[dict]:
    """Escapes that leave their ball cut off after the route (row 129): a
    BGA ball whose net DRC still calls unrouted, sitting on an island that
    reaches no other pad of the net and holds copper laid before routing
    (route_escape's dog-bone). Its dog-bone took room the finish needs and
    joins nothing, so it goes before 5b/5c and the ball is routed from the
    bare pad. A routed ball, an island that reaches another pad, a net a
    zone carries and an island of the router's own copper are kept, and so
    is an enclosed ball's escape (_enclosed_balls): its bare pad has no way
    out, so a drop loses it for good."""
    import bgalib
    bad = set(unrouted)
    zoned = {z.net for z in bg.zones_of()}
    out = []
    for b in bgalib.find_bgas(bg):
        nets = sorted({n for n in b.nets.values()
                       if n in bad and n not in zoned})
        boxed = _enclosed_balls(bg, b) if nets else set()
        for net in nets:
            for isl in _ball_islands(bg, net):
                if len(isl["pads"]) != 1 or isl["pads"][0][0] != b.ref:
                    continue
                if not protect.intersection(isl["uuids"]):
                    continue
                if isl["pads"][0][1] in boxed:
                    continue
                out.append({"ref": b.ref, "ball": isl["pads"][0][1],
                            "net": net, "uuids": sorted(isl["uuids"])})
    return out


def _drop_pre(pre: dict, bg, uuids: set[str]) -> dict:
    """pre without the copper the escape drop removed, so the lost-copper
    audit does not count a drop it reports itself (facts.escape_drops)."""
    gone_v = {(v.net, v.at, v.drill) for v in bg.vias_of()
              if v.uuid in uuids}
    gone_t = [t for t in bg.tracks_of() if t.uuid in uuids]

    def dropped_track(net, layer, line):
        return any(t.net == net and t.layer == layer
                   and t.shape.buffer(PRE_TOL).covers(line) for t in gone_t)

    def dropped_via(net, at, drill):
        return any(n == net and abs(a[0] - at[0]) <= PRE_TOL
                   and abs(a[1] - at[1]) <= PRE_TOL and abs(d - drill) <= PRE_TOL
                   for n, a, d in gone_v)
    return {"vias": [v for v in pre["vias"] if not dropped_via(*v)],
            "tracks": [t for t in pre["tracks"] if not dropped_track(*t)]}


def _escape_pre(pre: dict, bg) -> dict:
    """The part of pre that is escape stub copper (#1531): the tracks and
    vias of an island that reaches one pad, a BGA ball (route_escape's
    dog-bone, before routing joins it to anything). 5d may trim it when the
    route leaves it dangling; copper on an island that reaches two pads or
    none (a hand route, a stitching via) stays protected. Same entries as
    pre (the same tuples), so the audit can drop what 5d removed."""
    import bgalib
    uu: set[str] = set()
    for b in bgalib.find_bgas(bg):
        for net in sorted(set(b.nets.values())):
            for isl in _ball_islands(bg, net):
                if len(isl["pads"]) == 1 and isl["pads"][0][0] == b.ref:
                    uu.update(isl["uuids"])
    if not uu:
        return {"vias": [], "tracks": []}
    keep = _drop_pre(pre, bg, uu)
    kv, kt = {id(v) for v in keep["vias"]}, {id(t) for t in keep["tracks"]}
    return {"vias": [v for v in pre["vias"] if id(v) not in kv],
            "tracks": [t for t in pre["tracks"] if id(t) not in kt]}


def _trimmed_pre(pre: dict, esc: dict, before, after) -> tuple[dict, int]:
    """pre without the escape copper 5d cut (lost on after, not on
    before), so the lost-copper audit does not count a trim the run
    reports itself (facts.stub_trim). Returns (pre, entries dropped)."""
    def keys(bg):
        lost = _lost_preexisting(esc, bg)
        return {(d["kind"], d["net"], d.get("layer"),
                 tuple(d.get("at") or d.get("start")),
                 tuple(d.get("end") or ())) for d in lost}
    cut = keys(after) - keys(before)
    if not cut:
        return pre, 0

    def key_v(net, at, _d):
        return ("via", net, None, (round(at[0], 4), round(at[1], 4)), ())

    def key_t(net, layer, line):
        (x1, y1), (x2, y2) = line.coords[0], line.coords[-1]
        return ("track", net, layer, (round(x1, 4), round(y1, 4)),
                (round(x2, 4), round(y2, 4)))
    gone = {id(v) for v in esc["vias"] if key_v(*v) in cut} \
        | {id(t) for t in esc["tracks"] if key_t(*t) in cut}
    out = {"vias": [v for v in pre["vias"] if id(v) not in gone],
           "tracks": [t for t in pre["tracks"] if id(t) not in gone]}
    return out, len(pre["vias"]) + len(pre["tracks"]) \
        - len(out["vias"]) - len(out["tracks"])


def _try_grade(payload: dict) -> tuple[int, int, int]:
    """What --second-jar compares: placed copper lost, unrouted nets, DRC
    errors other than the open connections the nets already count."""
    f = payload["facts"]
    errors = sum(n for k, n in _err_counts(payload).items()
                 if not k.startswith("unconnected:"))
    return len(f["preexisting"]["lost"]), len(f["unrouted_nets"]), errors


def _second_try(args, first: dict, given: Path, pcb: Path) -> dict:
    """Route `given` (the board before the first run) with --second-jar and
    swap it in when it grades better. Returns the payload of the board kept;
    a second run that fails leaves the first one's board and says why."""
    jar = args.second_jar
    a = _try_grade(first)
    facts = {"jar": jar.name, "kept": False,
             "first": dict(zip(("lost", "unrouted", "errors"), a))}
    args2 = argparse.Namespace(**vars(args))
    args2.work_dir = str(given.parent / "route")
    if args2.constraints is None and (pcb.parent / "constraints.json").is_file():
        args2.constraints = str(pcb.parent / "constraints.json")
    out = first
    try:
        second = _route(args2, given, jar)
        if "preexisting" not in second["facts"]:   # every rung timed out
            raise CheckError("no Freerouting rung finished in --timeout-s")
    except CheckError as e:
        facts["error"] = str(e)
        first.setdefault("warnings", []).append(
            f"the second try with {jar.name} failed, so the first route "
            f"stays: {e}")
    else:
        b = _try_grade(second)
        facts["second"] = dict(zip(("lost", "unrouted", "errors"), b))
        if b < a:
            _swap_in(given, pcb)
            facts["kept"] = True
            second["board"] = str(pcb)
            out = second
    out["facts"]["second_try"] = facts
    return out


def run(argv: list[str] | None = None):
    args = _parse(argv)
    pcb = Path(args.pcb).resolve()
    if not pcb.is_file():
        raise CheckError(f"board not found: {pcb}")
    if args.second_jar:
        args.second_jar = Path(args.second_jar).resolve()
        if not args.second_jar.is_file():
            raise CheckError(f"--second-jar not found: {args.second_jar}")

    if args.probe:
        facts = route_probe(pcb, passes=args.probe_passes,
                            timeout_s=min(args.timeout_s, 600),
                            work_dir=Path(args.work_dir) if args.work_dir else None)
        payload = {"script": "route_auto", "status": "pass", "board": str(pcb),
                   "probe": True,
                   "facts": {k: facts.get(k) for k in
                             ("completion", "unrouted", "started_unrouted",
                              "final_score", "session_completed", "timed_out")}}
        return payload, args.out_report

    if not args.second_jar:
        return _route(args, pcb), args.out_report
    # the board as given, kept outside the work dir the first run clears
    base = Path(args.work_dir).resolve() if args.work_dir \
        else pcb.parent / "route"
    given = _stage_board(pcb, _fresh_work_dir(base.with_name(
        base.name + "_second")))
    payload = _route(args, pcb)
    if payload["facts"].get("unrouted_nets"):
        payload = _second_try(args, payload, given, pcb)
    return payload, args.out_report


def _parse(argv: list[str] | None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--exclude-classes", default=None,
                    help="net classes Freerouting must not route (-inc)")
    ap.add_argument("--power-layers", default="auto",
                    help='"auto" | none | comma list, e.g. "In1.Cu,In2.Cu": the '
                         'layers closed to signals. A list or none is the '
                         'whole set (a board-typed power layer left out '
                         'opens); auto takes filled inner layers without '
                         'tracks plus the board\'s power layers')
    ap.add_argument("--max-rungs", type=int, default=len(routelib.DEFAULT_LADDER))
    ap.add_argument("--timeout-s", type=int, default=3600,
                    help="per-rung Freerouting HARD wall-clock cap")
    ap.add_argument("--stall-s", type=int, default=900,
                    help="kill a rung with no output/.ses growth this long, "
                         "unless its thread dump shows it routing (a pass is "
                         "logged only when it ends)")
    ap.add_argument("--work-dir", default=None)
    ap.add_argument("--out-report", default=None)
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--probe-passes", type=int, default=4)
    ap.add_argument("--tries", type=int, default=1,
                    help="also run the best rung on N-1 DSNs with shuffled "
                         "component/net order, import every result on its "
                         "own copy and keep the one DRC grades best (facts "
                         "tries, graded, variance); 1 = the ladder only")
    ap.add_argument("--offer-spans", action="store_true",
                    help="HDI build: offer Freerouting each via span (#477)")
    ap.add_argument("--no-krt-finish", action="store_true",
                    help="skip the KRT mop-up pass after the ladder")
    ap.add_argument("--krt-finish-s", type=int, default=None,
                    help="wall-clock budget all batches of the KRT finish "
                         "share (default 600, or --timeout-s when that is "
                         "shorter)")
    ap.add_argument("--no-maze-finish", action="store_true",
                    help="skip route_finish's maze pass after KRT")
    ap.add_argument("--finish-s", type=int, default=1800,
                    help="wall-clock budget the maze finish's rounds share "
                         "(0 = none): a round's search stops at it and a "
                         "retry round after it is skipped")
    ap.add_argument("--keep-escapes", action="store_true",
                    help="keep every BGA dog-bone, even one the route left "
                         "cut off (default: such a ball's escape is dropped "
                         "before the finishes, row 129)")
    ap.add_argument("--keep-stubs", action="store_true",
                    help="keep free-ended tracks and vias after the finishes "
                         "and give a dropped ball that stayed unrouted its "
                         "escape back (default: they are trimmed back to "
                         "the pad or joint, #1531)")
    ap.add_argument("--finish-plane-nets", action="store_true",
                    help="let the KRT finish route nets a filled zone "
                         "carries (default: left to the maze finish's "
                         "vias and to stitch_vias)")
    ap.add_argument("--constraints", default=None,
                    help="constraints.json with the planes plan (default: "
                         "next to the board)")
    ap.add_argument("--no-planes", action="store_true",
                    help="route although the planned planes aren't poured "
                         "(#2102)")
    ap.add_argument("--second-jar", default=None,
                    help="when nets stay unrouted, route the board as given "
                         "again with this Freerouting jar and keep the "
                         "better result (facts second_try)")
    args = ap.parse_args(argv)
    if args.krt_finish_s is None:
        args.krt_finish_s = min(args.timeout_s, KRT_FINISH_S)
    elif args.krt_finish_s <= 0:
        raise CheckError("--krt-finish-s must be over 0 (--no-krt-finish "
                         "skips the pass)")
    global OFFER_SPANS
    OFFER_SPANS = args.offer_spans
    return args


def _route(args, pcb: Path, jar: Path | None = None) -> dict:
    """One whole run on `pcb`: the ladder, the finishes and the swap. `jar`
    is another Freerouting than the one env finds (--second-jar)."""
    cli, bp, java, found = _tools()
    jar = jar or found
    # .resolve(): see route_probe - relative work paths break KRT/Freerouting
    work = _fresh_work_dir(Path(args.work_dir).resolve() if args.work_dir
                           else pcb.parent / "route")
    staged = _stage_board(pcb, work)

    # 1. fresh fills before export (unfilled/stale pours export wrong),
    #    THEN parse - power-layer auto-detection and routable-net counting
    #    must see the refilled state (review finding).
    has_zones = bool(geom.BoardGeom.from_file(staged).zones_of())
    if has_zones:
        kc.run_drc(cli, staged, refill=True, save_board=True)
    bg = geom.BoardGeom.from_file(staged)
    planes = {"plan": "skipped (--no-planes)"}
    if not args.no_planes:
        cpath = Path(args.constraints) if args.constraints \
            else pcb.parent / "constraints.json"
        cons = checklib.load_json(cpath, "constraints") \
            if args.constraints or cpath.is_file() else {}
        missing, planes = _planes_missing(bg, cons)
        if missing:
            raise _planes_error(missing, planes["plan"], pcb)
    routable = _routable_nets(bg)
    tracks_before = len(bg.tracks_of())
    pre = _preexisting(bg)
    esc_pre = _escape_pre(pre, bg)
    td_vias = _teardrop_vias(staged)

    # 2. DSN export (plane layers marked power)
    board_types = _board_layer_types(staged.read_text(encoding="utf-8"))
    power_layers, layer_types, layer_warns = _closed_layers(
        args.power_layers, bg, board_types)
    dsn = work / (pcb.stem + ".dsn")
    _export_dsn(bp, staged, dsn, layer_types, work)
    dsn_net_rules = _dsn_net_rules(staged, dsn)
    dsn_layer_widths = _dsn_layer_widths(staged, dsn)
    dsn_track_bans = _dsn_track_bans(staged, dsn, bg)
    dsn_courtyards = _dsn_courtyards(staged, dsn)
    hole_rules = _dsn_hole_rules(staged, dsn, bg)
    grown = hole_rules.pop("grown")
    dsn_hdi_sites = _dsn_hdi_sites(dsn, bg)
    dsn_fp_copper = _dsn_fp_copper(dsn, bg)
    dsn_connectors = _dsn_connector_areas(dsn, bg)
    dsn_wires_merged = _dsn_merge_wires(dsn)
    fixed = routelib.dsn_fixed_copper(dsn.read_text(encoding="utf-8"))
    dsn_barriers = _dsn_barriers(staged, dsn)

    # 3. Freerouting escalation ladder
    ladder = routelib.DEFAULT_LADDER[:max(1, args.max_rungs)]
    rungs = []
    candidates = []  # (sort key, rung index, ses_path, facts)
    for i, rung in enumerate(ladder, 1):
        rung = dict(rung)
        if args.exclude_classes:
            rung["inc"] = args.exclude_classes
        ses = work / f"rung{i}.ses"
        facts = routelib.run_freerouting(
            java, jar, dsn, ses, rung=rung, timeout=args.timeout_s,
            stall_s=args.stall_s,
            log_file=work / f"rung{i}.log")
        entry = {"rung": i, "options": rung,
                 "unrouted": facts.get("unrouted"),
                 "started_unrouted": facts.get("started_unrouted"),
                 "final_score": facts.get("final_score"),
                 "passes": len(facts.get("passes", [])),
                 "timed_out": facts.get("timed_out"),
                 "kill_reason": facts.get("kill_reason"),
                 "still_routing": facts.get("still_routing"),
                 "ses_written": facts.get("ses_written"),
                 "session_completed": facts.get("session_completed"),
                 "job_timeout_hit": facts.get("job_timeout_hit")}
        rungs.append(entry)
        if facts.get("oom"):
            # Out of its heap cap (#897): a later rung asks more of the same
            # DSN, so it would run out too. Keep what earlier rungs routed.
            entry["oom"] = True
            if not candidates:
                raise _oom_error(facts, f"rung {i}", work)
            break
        rank = _rung_rank(facts)
        if rank is not None:
            candidates.append((rank, i, ses, facts))
            if facts.get("unrouted") == 0:
                break
        if facts.get("timed_out") and not facts.get("passes"):
            # The DSN wedges Freerouting's reader (S11-verified: KRT guide
            # wires can drive PolylineTrace.combine into infinite recursion
            # before pass 1). Every rung parses the same DSN - skip the rest.
            # One still in pass 1 at the hard cap is slow, not wedged, but the
            # next rung's pass 1 is as slow.
            entry["wedged"] = not facts.get("still_routing")
            break

    sch = work / (pcb.stem + ".kicad_sch")
    imported = None
    best_i = None
    best_facts: dict = {}
    fr_ok = False
    # 3b. --tries: the same rung on DSNs whose component and net order is
    # shuffled (Freerouting's sequential router is deterministic for one
    # DSN, but its result turns on that order: lite-main routed 98-100 %
    # with 0-6 leftovers as its board was rebuilt)
    tries = []
    if args.tries > 1 and candidates:
        base_i = sorted(candidates)[0][1]
        base_rung = dict(ladder[base_i - 1])
        if args.exclude_classes:
            base_rung["inc"] = args.exclude_classes
        text = dsn.read_text(encoding="utf-8")
        for t in range(2, args.tries + 1):
            tdsn, tses = work / f"try{t}.dsn", work / f"try{t}.ses"
            tdsn.write_text(routelib.dsn_shuffle(text, seed=t),
                            encoding="utf-8")
            facts = routelib.run_freerouting(
                java, jar, tdsn, tses, rung=base_rung, timeout=args.timeout_s,
                stall_s=args.stall_s, log_file=work / f"try{t}.log")
            tries.append({"try": t, "seed": t, "rung": base_i,
                          "unrouted": facts.get("unrouted"),
                          "final_score": facts.get("final_score"),
                          "timed_out": facts.get("timed_out")})
            if facts.get("oom"):
                tries[-1]["oom"] = True
                break
            rank = _rung_rank(facts)
            if rank is not None:
                candidates.append((rank, f"try{t}", tses, facts))

    sch = work / (pcb.stem + ".kicad_sch")
    imported = None
    best_i = None
    best_facts: dict = {}
    fr_ok = False
    dedup_facts = {"removed": 0}
    drc = best_grade = None
    # 4. SES import - best rung first, next-best on a truncated/corrupt SES;
    # with --tries every candidate is imported on its own copy and graded by
    # DRC (unrouted nets, then errors), and the best board is kept.
    pristine = work / ("preimport_" + staged.name)
    shutil.copy2(staged, pristine)
    uuids_before = {t.uuid for t in bg.tracks_of() if t.uuid}
    graded = []
    unfinished: list[dict] = []
    start_grade = None
    for key, i, ses, facts in sorted(candidates, key=lambda c: c[0]):
        _ses_restore(ses, grown)
        mid_pass = facts.get("unrouted") is None
        if mid_pass and start_grade is None:
            # `staged` is still the board as given: nothing imported yet,
            # or put back below, or the tries import into their own copies
            start_grade = _open_and_errors(kc.run_drc(
                cli, staged, parity=sch.is_file(), all_track_errors=True))
        trial = staged
        if args.tries > 1:
            # its own dir, same file name: DRC and refill read the board's
            # .kicad_pro/.kicad_dru beside it by stem (a renamed copy was
            # graded at KiCad's defaults, hundreds of false clearance errors)
            cdir = work / f"cand_{i}"
            cdir.mkdir(exist_ok=True)
            for side in work.glob(staged.stem + ".*"):
                if side.is_file() and side != staged:
                    shutil.copy2(side, cdir / side.name)
            trial = cdir / staged.name
            shutil.copy2(pristine, trial)
        try:
            imp = routelib.run_worker(bp, {
                "verb": "import_ses", "board": str(trial), "ses": str(ses),
                "out": str(trial)}, work, timeout=600)
        except CheckError:
            for e in rungs:
                if e["rung"] == i:
                    e["ses_import_failed"] = True
            for e in tries:
                if f"try{e['try']}" == i:
                    e["ses_import_failed"] = True
            continue
        # 4a. KiCad's import calls every non-through via "buried"; an HDI
        # board's vias get their span's real type back (#477).
        hdi_build, hdi_entry = hdilib.board_build(bg)
        if hdi_build:
            spans = hdilib.spans_of(hdi_entry, bg.copper_layers,
                                    caps=hdilib.load_hdi_caps())
            routelib.run_worker(bp, {
                "verb": "retype_vias", "board": str(trial), "out": str(trial),
                "spans": [[s.top, s.bot, s.kind] for s in spans]},
                work, timeout=300)
        # 4b. dedup: the SES echoes pre-session guide-wire copper (critical-
        # net trunks) back through ImportSpecctraSES as EXACT same-net
        # duplicates - invisible to DRC/gerbers (S14: run (a) shipped 45
        # echoed segments).
        dd = routelib.run_worker(bp, {
            "verb": "dedup_copper", "board": str(trial),
            "out": str(trial)}, work, timeout=300)
        # 4c. what Freerouting was told to keep and the import took (#664)
        dd["fix_restored"] = _restore_fixed(pristine, trial, fixed)
        # 4d. Freerouting's pin neckdowns a hair under a neck rule (#998)
        dd["neckdowns_snapped"] = len(_snap_neckdowns(trial, uuids_before))
        # 4e. what is still under its width floor goes before the rung is
        # graded; the finishes relay it at the rule width (#1646)
        dd["sub_floor_stripped"] = len(_strip_sub_floor(trial, uuids_before))
        # 4f. nothing counted a session cut off mid-pass, and that pass may
        # have ripped more than it joined: DRC decides against the board as
        # given.
        if mid_pass:
            if has_zones:
                kc.run_drc(cli, trial, refill=True, save_board=True)
            d = kc.run_drc(cli, trial, parity=sch.is_file(),
                           all_track_errors=True)
            now = _open_and_errors(d)
            kept = now[0] < start_grade[0] and now[1] <= start_grade[1]
            unfinished.append({
                "candidate": i, "kept": kept,
                "open_before": start_grade[0], "open_after": now[0],
                "errors_before": start_grade[1], "errors_after": now[1]})
            if not kept:
                if trial == staged:
                    shutil.copy2(pristine, staged)
                continue
        if args.tries <= 1:
            imported, dedup_facts = imp, dd
            best_i, best_facts, fr_ok = i, facts, True
            if mid_pass:
                drc = d
            break
        # 5. (per candidate) refill + DRC
        if has_zones:
            kc.run_drc(cli, trial, refill=True, save_board=True)
        d = kc.run_drc(cli, trial, parity=sch.is_file(), all_track_errors=True)
        grade = (len(_drc_unrouted(d)), sum(_err_counts(d).values()),
                 d["counts"]["total"])
        graded.append({"candidate": i, "fr_unrouted": facts.get("unrouted"),
                       "drc_unrouted_nets": grade[0], "drc_errors": grade[1],
                       "drc_total": grade[2]})
        if drc is None or grade < best_grade:
            best_grade, drc = grade, d
            imported, dedup_facts = imp, dd
            best_i, best_facts, fr_ok, best_trial = i, facts, True, trial
    if fr_ok and args.tries > 1:
        shutil.copy2(best_trial, staged)
    if not fr_ok:
        shutil.copy2(pristine, staged)
    if not fr_ok and (args.no_krt_finish or env.find_krt() is None):
        if _all_timed_out(rungs):
            return _timeout_report(pcb, rungs, args.timeout_s, work,
                                   "the KRT fallback is off")
        if unfinished:
            raise CheckError("every Freerouting session was cut off mid-pass "
                             "and none left the board better than it came "
                             f"({unfinished}), and the KRT fallback is "
                             f"unavailable; raise --timeout-s; see {work} "
                             "logs (board untouched)")
        raise CheckError("no Freerouting rung produced an importable session "
                         f"and the KRT fallback is unavailable; see {work} "
                         "logs (board untouched)")

    # 5. refill (post-SES fills are stale) + DRC of the current state
    if drc is None:
        if has_zones:
            kc.run_drc(cli, staged, refill=True, save_board=True)
        drc = kc.run_drc(cli, staged, parity=sch.is_file(),
                         all_track_errors=True)

    ses_check = _ses_import_check(best_facts if fr_ok else None, drc)
    plane_skip = set() if args.finish_plane_nets else _plane_carried(bg)

    # 5a. per-ball escape keep-if-better (row 129): a ball the route left
    # cut off on its own dog-bone loses the dog-bone before the finishes,
    # which then route it from the bare pad. Guarded: if the board after
    # the finishes is worse than before the drop was made, the drop is
    # undone and the finishes run on the board as routed.
    escape_drops = None
    drops = [] if args.keep_escapes else _escape_drops(
        geom.BoardGeom.from_file(staged), _drc_unrouted(drc),
        _protect_uuids(pre, geom.BoardGeom.from_file(staged)))
    snap = snap_drc = snap_pre = None
    if drops:
        snap = work / "pre_escape_drop.kicad_pcb"
        shutil.copy2(staged, snap)
        snap_drc, snap_pre = drc, pre
        gone = {u for d in drops for u in d["uuids"]}
        pre = _drop_pre(pre, geom.BoardGeom.from_file(staged), gone)
        route_edit.apply_ops(staged, [{"op": "remove", "uuid": u}
                                      for u in sorted(gone)])
        if has_zones:
            kc.run_drc(cli, staged, refill=True, save_board=True)
        drc = kc.run_drc(cli, staged, parity=sch.is_file(),
                         all_track_errors=True)
        escape_drops = {"balls": [{k: d[k] for k in ("ref", "ball", "net")}
                                  for d in drops],
                        "items_removed": len(gone),
                        "unrouted_before": len(_drc_unrouted(snap_drc)),
                        "kept": True}

    def _finishes(drc):
        # 5b. KRT pass: with a Freerouting result this is the mop-up
        # (fine-pitch pads FR cannot fan out, sliver vias inside the
        # hole-clearance floor); with NO usable Freerouting result it is
        # the FALLBACK autorouter for the whole remainder. Kept only if the
        # DRC strictly improves.
        finish_facts = None
        if not args.no_krt_finish:
            finish_facts = _krt_finish(cli, staged, work, drc,
                                       power_layers=power_layers,
                                       skip_nets=plane_skip,
                                       refill=has_zones,
                                       parity=sch.is_file(),
                                       timeout_s=args.krt_finish_s)
            if finish_facts and finish_facts.get("kept"):
                drc = finish_facts.pop("drc")
        # 5c. maze finish: what the ladder and KRT left unconnected (pads
        # boxed in by neighbouring tracks, pour pieces with no via), routed
        # one connection at a time at the board's rules; kept only if it
        # helps.
        maze_facts = None
        if not args.no_maze_finish and (_drc_unrouted(drc)
                                        or _err_counts(drc)):
            import route_finish
            maze_deadline = (time.monotonic() + args.finish_s
                             if args.finish_s > 0 else None)

            def _maze(start, rip_board, rip_nets):
                sbg = geom.BoardGeom.from_file(staged)
                return route_finish.finish_staged(
                    cli, staged, start, parity=sch.is_file(),
                    refill=has_zones, rip_errors=True, rip_board=rip_board,
                    rip_board_nets=rip_nets, deadline=maze_deadline,
                    protect_uuids=_protect_uuids(pre, sbg),
                    layers=(",".join(ly for ly in bg.copper_layers
                                     if ly not in power_layers)
                            if power_layers else "auto"))
            maze_facts, drc = _maze_rounds(_maze, drc, maze_deadline)

        return drc, finish_facts, maze_facts

    drc, finish_facts, maze_facts = _finishes(drc)
    if snap is not None:
        grade = (len(_drc_unrouted(drc)), sum(_err_counts(drc).values()))
        base = (len(_drc_unrouted(snap_drc)),
                sum(_err_counts(snap_drc).values()))
        escape_drops["unrouted_after"] = grade[0]
        if grade > base:
            shutil.copy2(snap, staged)
            pre = snap_pre
            escape_drops["kept"] = False
            escape_drops["undone_at"] = {"unrouted": grade[0],
                                         "errors": grade[1]}
            drc, finish_facts, maze_facts = _finishes(snap_drc)
            escape_drops["unrouted_after_undo"] = len(_drc_unrouted(drc))
        else:
            def _regrade():
                if has_zones:
                    kc.run_drc(cli, staged, refill=True, save_board=True)
                return kc.run_drc(cli, staged, parity=sch.is_file(),
                                  all_track_errors=True)
            back = []
            if args.keep_stubs:
                back, drc = _escapes_back(staged, snap, drops, drc, _regrade,
                                          work / "pre_escape_back.kicad_pcb")
            if back:
                escape_drops["given_back"] = back
    # 5d. stub trim (#1531): a failed escape stub and its via, the old path
    # a rip-up left behind, the tail past a joint a later route made: cut
    # back to the pad or joint on every routed net, kept only if DRC holds.
    stub_trim = None
    if not args.keep_stubs:
        import route_finish
        stub_trim = {}
        sbg = geom.BoardGeom.from_file(staged)
        n, drc = route_finish.sweep_dangling(
            cli, staged, routable - plane_skip, drc, parity=sch.is_file(),
            refill=has_zones, facts=stub_trim,
            protect=_protect_uuids(pre, sbg) - _protect_uuids(esc_pre, sbg),
            key="stub")
        stub_trim["items"] = n
        if n:
            pre, k = _trimmed_pre(pre, esc_pre, sbg,
                                  geom.BoardGeom.from_file(staged))
            stub_trim["escape_copper_cut"] = k
    if not fr_ok and not (finish_facts and finish_facts.get("kept")):
        if _all_timed_out(rungs):
            return _timeout_report(
                pcb, rungs, args.timeout_s, work,
                "the KRT fallback did not improve the board",
                krt_finish=finish_facts)
        raise CheckError("Freerouting produced nothing usable and the KRT "
                         f"fallback did not improve the board; see {work} "
                         "(board untouched)")

    # 6. sanity + swap the routed board in
    td_necks: list = []
    teardrops_restored, td_drc = _teardrops_back(
        bp, cli, staged, work, td_vias, parity=sch.is_file(), pre=pre,
        necks=td_necks)
    if td_drc is not None:
        drc = td_drc
    bg2 = geom.BoardGeom.from_file(staged)
    tracks_after = len(bg2.tracks_of())
    if fr_ok and tracks_after <= tracks_before \
            and best_facts.get("started_unrouted"):
        raise CheckError("SES import added no tracks (board untouched); "
                         f"see {work}")
    _swap_in(staged, pcb)

    unrouted_nets = _drc_unrouted(drc)
    completion = (1.0 - len(unrouted_nets) / len(routable)) if routable else 1.0
    fully_routed = not unrouted_nets
    # balls no through via can get out of are not judged, not unrouted
    needs_hdi = _needs_hdi(bg2, pcb.with_suffix(".kicad_pro"), unrouted_nets)
    hdi_nets = {h["net"] for h in needs_hdi}
    unrouted_nets = [n for n in unrouted_nets if n not in hdi_nets]
    clean = drc["counts"]["total"] == 0
    lost = _lost_preexisting(pre, bg2)
    status = ("pass" if (fully_routed and clean and not lost)
              else "violations")
    adjust_request = None
    if unrouted_nets:
        adjust_request = _placement_adjust_request(bg2, unrouted_nets,
                                                   len(rungs))
    payload = {
        "script": "route_auto", "status": status, "board": str(pcb),
        "counts": drc["counts"], "violations": drc["violations"],
        "facts": {
            "completion": round(completion, 4),
            "routable_nets": len(routable),
            "unrouted_nets": unrouted_nets,
            "needs_hdi": needs_hdi,
            "planes": planes,
            "tracks_before": tracks_before, "tracks_after": tracks_after,
            "ses_items_added": (imported["tracks_after"]
                                - imported["tracks_before"])
            if imported else 0,
            "best_rung": best_i, "rungs": rungs,
            "tries": tries, "graded": graded,
            **({"unfinished_sessions": unfinished} if unfinished else {}),
            "variance": _variance(graded) if graded else None,
            "fr_completion": routelib.completion_fraction(best_facts)
            if fr_ok else None,
            "power_layers": power_layers,
            "board_layer_types": board_types,
            "dsn_net_rules": dsn_net_rules,
            "dsn_courtyards": dsn_courtyards,
            "dsn_layer_widths": dsn_layer_widths,
            "dsn_track_bans": dsn_track_bans,
            "dsn_barriers": dsn_barriers,
            **({"dsn_hdi_sites": dsn_hdi_sites} if dsn_hdi_sites else {}),
            **({"dsn_fp_copper": dsn_fp_copper} if dsn_fp_copper else {}),
            **({"dsn_connector_areas": dsn_connectors} if dsn_connectors
               else {}),
            "dsn_hole_rules": hole_rules,
            "dsn_wires_merged": dsn_wires_merged,
            "krt_finish": finish_facts,
            "ses_import_check": ses_check,
            "maze_finish": maze_facts,
            "escape_drops": escape_drops,
            "stub_trim": stub_trim,
            "teardrops_restored": teardrops_restored,
            "teardrop_necks": td_necks,
            "ses_echo_dups_removed": dedup_facts.get("removed", 0),
            "neckdowns_snapped": dedup_facts.get("neckdowns_snapped", 0),
            "sub_floor_stripped": dedup_facts.get("sub_floor_stripped", 0),
            "freerouting_jar": Path(jar).name,
            "fix_restored": dedup_facts.get("fix_restored", []),
            "work_dir": str(work),
        },
    }
    payload["facts"]["preexisting"] = {"vias": len(pre["vias"]),
                                       "tracks": len(pre["tracks"]),
                                       "lost": lost}
    krt_warn = _krt_time_warning(finish_facts, args.krt_finish_s)
    if krt_warn:
        payload.setdefault("warnings", []).append(krt_warn)
    if maze_facts and maze_facts.get("dropped_nets"):
        gone = maze_facts["dropped_nets"]
        payload.setdefault("warnings", []).append(
            f"the maze finish left out joins of {len(gone)} net(s) that "
            "ended with a new DRC error or split another net, and kept the "
            f"rest (facts.maze_finish.dropped_nets): {', '.join(gone[:10])}"
            + (", ..." if len(gone) > 10 else ""))
    if layer_warns:
        payload.setdefault("warnings", []).extend(layer_warns)
    if needs_hdi:
        by_ref: dict[str, list] = {}
        for h in needs_hdi:
            by_ref.setdefault(h["ref"], []).append(h)
        payload["not_judged"] = [
            f"needs HDI: {ref} {len(hs)} inner ball net(s) "
            f"({', '.join(h['net'] for h in hs)}) have no escape on this "
            f"stack ({hs[0]['why']}); put the board on an HDI build "
            "(stackups.yaml, microvia-in-pad) to route them"
            for ref, hs in sorted(by_ref.items())]
    if lost:
        nv = sum(it["kind"] == "via" for it in lost)
        payload.setdefault("warnings", []).extend([
            f"{nv} via(s) and {len(lost) - nv} track(s) placed before routing"
            " are gone from the routed board (facts.preexisting.lost); put "
            "them back or confirm they were meant to go"])
    if adjust_request:
        payload["facts"]["placement_adjust_request"] = adjust_request
    return payload


def main(argv: list[str] | None = None) -> int:
    return checklib.cli_wrap("route_auto", lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

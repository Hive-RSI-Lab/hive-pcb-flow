#!/usr/bin/env python
"""dfm_check.py - gerber-level DFM against jlc_capabilities.yaml (SPEC P9).

The INDEPENDENT second geometry path. Every other check in the pipeline reads
the .kicad_pcb through geom.py; this one reads the files we actually ship - the
exported gerbers and Excellon drill, through gerbonara (lib/gerblib.py). Two
parsers over two formats means an export-stage defect shows up as a
disagreement instead of being invisible to a board-file-only checker.

Checks (all thresholds from reference/jlc_capabilities.yaml, keyed
<layers>layer_<oz>oz):

  copper   min_trace_width (pour copper too: a neck of a zone narrower
           than the floor over 2 floors or more, dfm_pour_width, #890),
           min_clearance (gap between distinct copper
           islands - gerbers carry no nets, so "touching = one conductor",
           which is exactly what the fab's own DFM engine sees),
           min_copper_to_edge. The checks measure the gerbers alone; each
           finding is then looked up in the board by its `ends` (name_gaps):
           `net` is its one net or both as "A | B", `refs` the parts at it,
           `on` what each end lies on, `same_net` a sliver of one net.
           A pair of islands gets one clearance finding per distinct pinch,
           and a piece of copper one edge finding per place it nears the edge,
           at most PINCH_CAP_PER_PAIR each, the tightest first
  drill    min_hole_diameter, min_hole_to_hole, min_hole_to_edge,
           annular ring (hole vs the pad copper around it), a part's plated
           hole that ships with no ring on an outer side (dfm_ring_missing:
           error when neither side has one, warning for one side). Castellated
           holes (pad_prop_castellated) are exempt from hole/copper-to-edge
           and the ring check - they sit on the edge by design - and are
           checked by the castellation family instead. Only the pad and the
           copper within the edge floor of it is exempt from copper-to-edge,
           not the rest of its piece
  castellation  lib/castellation.py over the BOARD file against the
           castellated: block of jlc_capabilities.yaml: drill, hole-to-hole,
           ring, inward pad extension, hole centre on the outline, distance
           to other edges and corners, board size and thickness, and a
           plated hole the outline cuts without the castellated property
  tombstone  check_tombstone.py over the BOARD file: an 0603-or-smaller
           2-pad chip whose one end a plane (a pour on the pad, or a via
           in the pad down to one) ties to far more copper than its other
           (dfm_tombstone, warning, one per pour listing its parts); unequal
           by track width alone is info (dfm_tombstone_traces) (#328)
  iron_room  check_iron_room.py over the BOARD file, parts.json,
           requirements.md and the fab notes: pads of two parts under
           1.27 mm apart where one is soldered by hand (dfm_iron_room,
           warning, one per part listing its close neighbours), and pads
           that end under their own part there (iron_pad_hidden, warning).
           Quiet on a board a machine builds
  dead_island  lib/dead_island.py over the BOARD file: a piece of filled zone
           that touches no pad, via or track of its net (dfm_dead_island,
           warning, with its area and nearest pad) (#1602)
  tht_solder  lib/tht_solder.py over the BOARD file, parts.json,
           requirements.md and the fab notes, all warnings (#1602): a
           through-hole part on an SMT-only order that no class or
           note gives to anyone to solder (dfm_tht_unowned), a hand-fitted
           part with no LCSC or distributor number (dfm_hand_part_unsourced),
           and a through-hole pad its zone joins solid on a board that is
           soldered by hand or wave (dfm_tht_solid_pour), or that joins over
           100 mm2 of copper (dfm_tht_heavy_pour)
  pour_edge  lib/pour_edge.py over the BOARD file: a pour over 80% of the
           board that stops short of one whole side, as one drawn before the
           board grew does (dfm_zone_short_of_edge, warning) (#1637)
  class_fit  lib/class_fit.py over the BOARD file, .kicad_pro and .kicad_dru:
           a net-class clearance wider than the gap between two pads of one
           part, or a class width no track can leave a pad at
           (dfm_class_unmeetable, error) (#1637)
  parity   lib/export_parity.py, the package against the BOARD file: an
           outline Gerber of another shape or area, or an unplated hole
           listed as a plated hit (export_parity, error) (#1637)
  acid_trap  lib/acid_trap.py: a bare wedge under 35 degrees in one layer's
           copper Gerber, a zone's thermal spokes under the minimum trace, or
           a thermal relief gap under the minimum clearance (acid_trap,
           warning) (#1637)
  board_shape  lib/board_shape.py, the outline and the countersinks: under
           0.7 mm of board between a cutout and the edge (dfm_thin_strip), a
           square opening a round cutter can't make (dfm_square_corner), a
           break-off strip on tabs without break holes (dfm_solid_rail), a
           countersink with no straight wall left (dfm_countersink_depth,
           error), a counterbore (dfm_counterbore, error), a finger or neck of
           board under 2 mm (dfm_narrow_board), a second board in the file
           (dfm_second_outline, error) and an outline line over 0.4 mm wide
           (dfm_outline_width)
  board_notes  lib/board_notes.py, the words drawn on the BOARD file against the
           file: a thickness, copper, finish or layer count (note_stack_differs),
           a hole distance or size (note_holes_differ), a track width or ohms
           (note_lines_differ), and the printed revision
           (printed_revision_differs). All warnings
  pad_chain  lib/pad_chain.py over the BOARD file: a supply whose pours or wide
           tracks reach a connector only through a small capacitor's or
           resistor's pad (supply_through_pad, warning)
  pin_rows  lib/pin_rows.py over the BOARD file: a 2.54 mm header whose holes
           are too far off their line for a straight pin (pin_row_off_line), or
           whose key gap is drawn away from pin 1 (key_gap_wrong_side).
           Warnings
  plot_settings  lib/plot_settings.py over the BOARD file: saved plot settings
           that leave out a copper, mask or outline file (plot_layer_left_out),
           add a drawing to every file (plot_layer_on_all) or count from another
           origin (plot_origin_moved), and a print in its mask's colour
           (print_same_colour_as_mask). Warnings. With it lib/file_settings.py
           holds every saved setting to a list of good values: a drawing sheet, a
           negative or another format than Gerber (plot_setting_spoils_files), mask
           on the pads' edges (mask_covers_pads, error), edge plating, castellation
           or an edge connector with no copper for it (stack_option_without_use),
           and any other odd value (setting_not_usual)
  wide_track  lib/wide_track.py: a track over 1.2 times the narrow side of
           the pad it runs into, on a part of 0.5 mm pitch or finer
           (dfm_track_over_pad, warning, one per part) (#1659)
  thin_join  lib/thin_join.py: a track that only just touches its pad, a via or
           the next track, by a neck under half its width, with nothing else
           of its net holding the two together (track_barely_joins, warning)
  hatched_plane  lib/hatched_plane.py over the BOARD file: a plane filled as a
           grid on a rigid board (dfm_hatched_plane, warning)
  panel    lib/panel_lint.py over the package's panel.json, when it has one:
           rails under 5 mm, no V-score and no tabs, a tab under JLC's width,
           a V-score on a side that isn't straight (dfm_panel, warning)
           (#1637)
  mask     silk_over_pad (silk ink inside a mask opening = unprintable/
           unsolderable; one silk_layer_shifted when the side's whole print
           is off its parts, lib/print_shift.py), solder-mask dam between
           openings
  silk     min silk stroke width
           pads against the BOARD file: a lead's pad with no mask opening on
           either side (dfm_pad_covered, error), one closed on the side the
           iron comes from only, or a bare SMD pad with neither opening nor
           paste beside open ones (warning)
  paste    paste aperture with NO mask opening (tented SMD pad - the stencil
           deposits paste on mask and the part cannot be soldered; a classic
           wrong-layer/footprint export defect)
  assembly CPL polarity: board pad->net vs schematic pin->net. KiCad's own
           --schematic-parity is net-level and does NOT catch a polarized part
           mounted backwards (LEARNINGS/V9); comparing per PAD NUMBER does, and
           the pad geometry gives the apparent rotation delta. A resistor,
           fuse, bead, plain chip capacitor or coil turned end for end works
           the same and raises none (refs_turned_harmless lists it).
  placement CPL rotation per part vs its OWN LCSC footprint model
           (cpl_verify.py): pin 1 must land on pad 1 and a diode/LED/polar
           cap's cathode/+ on the board's, with the shipped CPL (fab dir's
           CPL.csv, else this run's). A wrong part, and a part with no model
           or no fit, is an ERROR (cpl_rotation / cpl_no_model); a model
           centre off the board's by > 0.5 mm is a warning (cpl_offset); over 0.4 x
           the pad pitch on a fine-pitch part (0.5 mm BGA: 0.2 mm) an ERROR. Parts
           on the bottom are fitted mirrored and read from below; the rule is
           the community exporters' plus the geometry, not JLC's, so any bottom
           part that passes also raises one warning for the run,
           cpl_bottom_preview: confirm them in JLC's order preview
           (reference/jlc_bottom_cpl.md). A part right either way round (an
           unpolarised two-pad part) is right under both readings and raises
           none. An unpolarised, unkeyed two-pad part with no model is checked
           against the shape every LCSC two-pad model has (pads along x,
           centred): turned across its pads or off them it fails as above,
           either way along them it passes. A ball grid with no model is checked
           against its footprint's own A1 corner: a turned CPL row is an ERROR
           (cpl_rotation), and a match raises one warning for the run,
           cpl_footprint_basis, because it rests on a convention JLC doesn't
           publish, so confirm it in the preview (reference/jlc_bga_cpl.md).
           An LED whose cathode pad is only assumed from its footprint's name
           (no pin function or A/K pad names) raises one warning for the run,
           cpl_polarity_assumed: check it by hand. A coil that works one way
           round only (reference/polarized_inductors.yaml) and goes in back to
           front is an ERROR (cpl_rotation); one whose mark LCSC doesn't draw
           raises one warning for the run, cpl_coil_unchecked: look at it in
           the preview.
           JLC places by the silkscreen when it disagrees with the CPL, so on
           ball grids and U/IC/Q parts a pin-1 dot or chamfer off pin 1's
           corner, and on two-pad diodes, LEDs and polarised caps a cathode
           bar or "+" by the A or - pad, is an ERROR (cpl_silk_mark); no mark
           at all raises one warning for the run (cpl_no_silk_mark), since
           JLC emails to confirm (a Q with none passes: its land shows pin 1).
           A model fetch that FAILED (EasyEDA 403/429 rate limit, other HTTP
           status, network) is one finding for the run, cpl_fetch_failed,
           listing the parts and the reason - never cpl_no_model. When it is
           the run's only error the run is UNVERIFIED, not failed: status
           error, exit 2, `unverified` naming the parts; rerun once EasyEDA
           answers. Models are cached in the board (<parts.json dir>/easyeda,
           env.easyeda_cache) as they are fetched - commit that dir and the
           board's dfm never asks EasyEDA again.
           Runs with --parts. The fab step's image pass (cpl_render.py + a
           vision agent -> cpl_visual.json beside the CPL, or --visual) sits
           beside it: a part the two disagree on, or one the image pass left
           out, is an ERROR (cpl_visual_disagree); no image pass at all is a
           coverage hole (family placement_visual) that --strict refuses.
           All of that is JLC's convention. Under --vendor (the gate passes
           the chosen one) the vendor profile's assembly.rotation decides
           (#1068, cpl_verify.convention): `kicad` (PCBWay, Aisler, Seeed,
           Eurocircuits) checks the vendor's own <vendor>/CPL.csv (vendor.py
           package; beside the CPL or in the fab dir) row by row against the
           board footprint: another side or position is an ERROR
           (cpl_position), another rotation one too (cpl_rotation), with no
           LCSC model or image pass; a `zero_orientation` (Eurocircuits' IEC
           zero) leaves the parts of three or more pads unjudged, one warning
           for the run (cpl_not_judged). No <vendor>/CPL.csv, or a fab with
           no assembly table (OSH Park), is placement status not_judged,
           never JLC's CPL judged the JLC way for another assembler.
           A CPL with rows on both sides at JLC only goes as Standard PCBA:
           under its rails, fiducials or 70 x 70 mm is a warning
           (both_sides_needs_panel, castellated_needs_panel for a castellated
           board, standard_only_needs_panel for a part JLC fits only as
           Standard PCBA, by the board's parts.json or stock report). A panel
           counts: panel.json in <CPL dir>/panel/ or beside the CPL, or a
           board file that has them itself.
  zone_fill  the BOARD's saved zone fills against a fresh refill: a board
           saved without a refill passes DRC (it checks the netclass floor,
           not the zone's rule) and the Gerbers carry the stale copper
           (FAB-27, hwde-led-test DFM-1: 0.1275 mm vs 0.5 mm).
           A gap under the zone's clearance is only a candidate (a project
           rule can set a smaller one): it is confirmed on a refilled copy
           (kicad-cli, ~10 s, only when there are candidates), stale where
           the fresh fill sits further from the item. NPTH holes are left
           out (KiCad clears them by hole clearance). ERROR
           (dfm_stale_zone_fill); refill before export. No refill possible
           = a coverage hole (zone_fill skipped), never a pass
  netlist  Valor/CAM350 netlist compare, what a fab's E-test does: the
           shipped copper's islands, joined through plated holes and slots
           (blind/buried by their drill file's span), against the IPC-D-356
           netlist (the package's `<name>.ipc`, else kicad-cli's from the
           board; lib/ipcd356.py). One island holding two nets = ERROR
           dfm_net_short (a net tie's island only while the netlist names
           its nets apart); one net in two islands, or a test point on no
           copper = ERROR dfm_net_open; a net tie whose nets the copper
           leaves in pieces = ERROR dfm_net_tie_open; a D-356 name that
           stands for two board nets (kicad-cli truncates to 14 chars) =
           WARNING dfm_netlist_name_clash (not for a net tie's one name)
  release  gerber layer completeness (against the BOARD's declared layer set,
           never the files being audited - a package that dropped a layer must
           read as incomplete, not as a smaller board), drill validity,
           closed Edge.Cuts outline, and the ASSEMBLY-CLASS legs: an
           `smt_placed`/`tht` part with no LCSC number, a part classed
           `smt_placed`/`tht` with no placement, a declared populate quantity the classes
           contradict, and a shipped BOM/CPL that lists a part the declared
           variant does not place (codex C9 - rf-de-20m's nine DNP sites)

The capability key (<layers>layer_<oz>oz) is derived from the BOARD: layer
count from its (layers ...) block, copper weight from its (stackup ...) block
(0.035 mm = 1 oz), unless --copper-oz pins it explicitly. With no stackup
thickness, or a weight the capability table has no rules for (kept as the
copper_oz_stackup fact), the 1 oz floors are used and not_judged says which.

Severity policy: a JLCPCB manufacturing minimum that is actually violated is an
ERROR. Where the row carries JLC's absolute floor apart from the value a design
is held to (abs_min_<key> vs min_<key>, #554: via drill/diameter/ring, hole
size, copper to edge, pad and via hole-to-hole), only a value under the
absolute floor is an error; one between the two is ONE warning per kind
(`<kind>_preferred`, listing every place), and a via size JLC builds for
more money is a warning `dfm_via_cost_tier` per size, naming the tier
(`via` family: board vias against min_via_drill/min_via_diameter). Advisory classes that legitimate boards routinely trip - silk stroke
width (KiCad's default 0.12 mm silk prints fine at JLC) and mask dams - are
WARNINGS, so they are reported without failing the gate (the fp_verify /
netlist_audit precedent).

Emits the S2 normalized violation schema via checklib; exit 0/1/2.

CLI:
  dfm_check.py --pcb board.kicad_pcb [--fab-dir DIR] [--copper-oz N]
               [--schematic s.kicad_sch | --netlist b.net | --no-polarity]
               [--parts parts.json] [--capabilities cap.yaml] [--out r.json]
               [--cpl CPL.csv] [--visual cpl_visual.json]
               [--easyeda-cache DIR] [--offline]
"""
from __future__ import annotations

import argparse
import json
import csv
import math
import re
import sys
import tempfile
import warnings
from collections import defaultdict
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import sexpdata  # noqa: E402
import yaml  # noqa: E402
import shapely  # noqa: E402
from shapely import affinity  # noqa: E402
from shapely.geometry import Point, Polygon, box  # noqa: E402
from shapely.ops import nearest_points, unary_union  # noqa: E402
from shapely.strtree import STRtree  # noqa: E402

import acid_trap  # noqa: E402
import board_notes  # noqa: E402
import board_shape  # noqa: E402
import castellation  # noqa: E402
import check_iron_room  # noqa: E402
import check_tombstone  # noqa: E402
import class_fit  # noqa: E402
import dead_island  # noqa: E402
import engcalc  # noqa: E402
import export_parity  # noqa: E402
import file_settings  # noqa: E402
import hatched_plane  # noqa: E402
import pad_chain  # noqa: E402
import panel_lint  # noqa: E402
import pin_rows  # noqa: E402
import plot_settings  # noqa: E402
import pour_edge  # noqa: E402
import print_shift  # noqa: E402
import thin_join  # noqa: E402
import tht_solder  # noqa: E402
import wide_track  # noqa: E402
import fabfloors  # noqa: E402
import fabmaterial  # noqa: E402
import checklib  # noqa: E402
import gerblib  # noqa: E402
import geom  # noqa: E402
import hdilib  # noqa: E402
from checklib import CheckError  # noqa: E402

SOURCE = "check.dfm"
CHECK = "dfm"
CAPABILITIES = SCRIPTS.parent / "reference" / "jlc_capabilities.yaml"

# Two copper features closer than this are numerically touching (one conductor),
# not a clearance violation. Far below any fab capability, far above float noise.
EPS_TOUCH = 1e-4
# Ignore silk/mask overlap smaller than this - antialiasing-scale slivers.
MIN_SILK_OVERLAP_MM2 = 1e-3
# Below this area a silk-over-opening sliver is a cosmetic the fab auto-clips
# (library body outlines kiss their own mask openings by microns on EasyEDA
# footprints - S14 run (a) measured 0.0036 mm2 slivers on a KiCad-DRC-clean
# board). At/above it, real ink lands on solder surface -> error (the S1
# silk-over-pad mutant measures 0.344 mm2 and must stay an error).
# A sliver that takes less than half a stroke's width leaves the line standing
# once the fab clips it, and is a note; a deeper bite cuts the line.
SILK_OVERLAP_ERROR_MM2 = 0.05
# Slack for measurements taken off tessellated arc geometry (gerblib flattens
# arcs to 1 um). A board built EXACTLY at a fab minimum - blinky2's 0.6 mm vias
# on a 0.3 mm drill are exactly the 0.15 mm annular floor - must not be failed
# by micron-scale flattening error. Two orders of magnitude below the smallest
# meaningful DFM delta (~0.01 mm), twice the flattening bound.
GEOM_TOL_MM = 2e-3


# KiCad's default arc error (Board Setup, 0.005 mm): a pour's knockout round
# a hole is a polygon inside the circle, so a pour held 0.2 mm off a hole
# reads 0.195 mm in the gerber (minuet's USB-C pegs). Hole-to-copper allows it.
KICAD_ARC_ERROR_MM = 0.005


def _below(value: float, limit: float, tol: float = GEOM_TOL_MM) -> bool:
    """Is `value` genuinely under `limit` (not just tessellation noise)?"""
    return value + tol < limit


# ------------------------------------------------------------------ rules

def load_capabilities(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise CheckError(f"cannot read capabilities {path}: {exc}") from exc
    if not isinstance(data, dict) or "design_rules" not in data:
        raise CheckError(f"{path} has no design_rules block")
    return data


def rule_key(layers: int, copper_oz: float, material: str | None = None) -> str:
    oz = f"{copper_oz:g}"
    suffix = ("" if not material or material == fabmaterial.FR4
              else f"_{material}")
    return f"{layers}layer_{oz}oz{suffix}"


def pick_rules(caps: dict, layers: int, copper_oz: float,
               material: str | None = None) -> tuple[str, dict]:
    key = rule_key(layers, copper_oz, material)
    rules = caps["design_rules"].get(key)
    if rules is None:
        avail = ", ".join(sorted(caps["design_rules"]))
        raise CheckError(f"no capability entry '{key}' (have: {avail})")
    return key, rules


def _sexp_block(text: str, start: int) -> str:
    """The balanced (...) block whose opening paren is at/after `start`."""
    depth = 0
    for j in range(start, len(text)):
        c = text[j]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return text[start:j + 1]
    return text[start:]


def derive_copper_oz(pcb: Path) -> tuple[float, str]:
    """Outer copper weight from the board's own (stackup ...) block.

    -> (oz, source) with source "stackup" (derived) or "default" (no stackup
    block / no copper-layer thickness: today's 1 oz behavior). The gate calls
    run() with no copper_oz, so without this every board was checked against
    the 1 oz floors - a 2 oz board (6 mil min trace) judged at 5 mil is a
    latent false-pass. 0.035 mm = 1 oz; rounded to the nearest half-oz so a
    nonstandard thickness still lands on a capability-table key.
    """
    try:
        text = pcb.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 1.0, "default"
    m = re.search(r"\(stackup\b", text)
    if m is None:
        return 1.0, "default"
    block = _sexp_block(text, m.start())
    coppers: list[tuple[str, float]] = []
    for lm in re.finditer(r'\(layer\s+"([^"]+)"', block):
        sub = _sexp_block(block, lm.start())
        if not re.search(r'\(type\s+"copper"\)', sub):
            continue
        tm = re.search(r"\(thickness\s+([0-9.]+)", sub)
        if tm:
            coppers.append((lm.group(1), float(tm.group(1))))
    if not coppers:
        return 1.0, "default"
    # F.Cu is the outer weight (capability keys are outer-copper keyed);
    # stackup blocks list layers top->bottom, so fall back to the first.
    outer = dict(coppers).get("F.Cu", coppers[0][1])
    oz = round(outer / 0.035 * 2) / 2
    if oz <= 0:
        return 1.0, "default"
    return oz, "stackup"


# ------------------------------------------------------------ copper checks

def _mid(ls):
    p = ls.interpolate(0.5, normalized=True)
    return (p.x, p.y)


def check_trace_width(fab, rules, vios: list) -> None:
    lo = rules.get("min_trace_width_mm")
    if lo is None:
        return
    for name in fab.copper_layer_names():
        lg = fab.copper(name)
        if lg is None:
            continue
        for ls, w in lg.trace_lines:
            if w + 1e-9 < lo:
                vios.append(checklib.violation(
                    CHECK, "error", _mid(ls), name, None, [],
                    f"trace width {w:.4f} mm below JLC minimum {lo} mm "
                    f"on {name}", SOURCE, kind="dfm_trace_width",
                    width_mm=checklib.rnd(w), min_mm=lo))


# A thin piece of pour at least this many trace floors long is a neck the
# fab cannot etch (#890); a shorter one is the chip off a corner that the
# floor's round tool leaves at every convex vertex.
POUR_NECK_FLOORS = 2.0


def _thin_pours(lg, lo: float) -> list:
    """[(piece, width)]: the copper that touches a pour and is narrower than
    lo: what an opening at lo (shrink then grow by lo / 2) takes off, kept
    when it runs POUR_NECK_FLOORS * lo or more. Its width is the widest
    circle that fits it, so the neck is that narrow or narrower."""
    if not lg.pours:
        return []
    pours = unary_union(lg.pours)
    r = lo / 2.0 - GEOM_TOL_MM
    out = []
    for comp in lg.components():
        if not comp.intersects(pours):
            continue
        kept = comp.buffer(-r).buffer(r).buffer(GEOM_TOL_MM)
        thin = comp.difference(kept)
        for piece in getattr(thin, "geoms", [thin]):
            if piece.is_empty or not piece.intersects(pours):
                continue
            rect = piece.minimum_rotated_rectangle
            xy = list(rect.exterior.coords) if rect.geom_type == "Polygon" \
                else list(rect.coords)
            run = max((Point(a).distance(Point(b))
                       for a, b in zip(xy, xy[1:])), default=0.0)
            if run < POUR_NECK_FLOORS * lo:
                continue
            circle = shapely.maximum_inscribed_circle(piece, 1e-4)
            width = 2.0 * circle.length
            if _below(width, lo):
                out.append((piece, width, circle.coords[0]))
    return out


def check_pour_width(fab, rules, vios: list) -> None:
    """Zone copper held to the trace floor (#890): a pour drawn or shaved
    narrower than min_trace_width_mm (zcoupon's pair zone at 0.1043 mm
    against 0.127) passes DRC, since the fill keeps its own clearance, and
    the gerber's trace widths never see it."""
    lo = rules.get("min_trace_width_mm")
    if lo is None:
        return
    for name in fab.copper_layer_names():
        lg = fab.copper(name)
        if lg is None:
            continue
        for piece, w, at in _thin_pours(lg, lo):
            pos = (checklib.rnd(at[0]), checklib.rnd(at[1]))
            vios.append(checklib.violation(
                CHECK, "error", pos, name, None, [],
                f"pour copper {w:.4f} mm wide, below JLC minimum trace "
                f"width {lo} mm on {name}, over {piece.length / 2:.2f} mm",
                SOURCE, kind="dfm_pour_width", width_mm=checklib.rnd(w),
                min_mm=lo, ends=[list(pos)]))


def _pairs_within(polys, limit):
    """Yield (i, j) index pairs whose geometries are within `limit`."""
    if len(polys) < 2:
        return
    tree = STRtree(polys)
    seen = set()
    for i, g in enumerate(polys):
        for j in tree.query(g.buffer(limit)):
            j = int(j)
            if j <= i:
                continue
            key = (i, j)
            if key in seen:
                continue
            seen.add(key)
            yield i, j


def _gap(a, b) -> tuple[tuple[float, float], list]:
    """Where two geometries come closest: the midpoint, and the point on each
    ([on a, on b]). On a pour a centroid can be many mm from the pinch (#672)."""
    p, q = nearest_points(a, b)
    return (((p.x + q.x) / 2.0, (p.y + q.y) / 2.0),
            [[checklib.rnd(p.x), checklib.rnd(p.y)],
             [checklib.rnd(q.x), checklib.rnd(q.y)]])


# One pair of copper pieces can pinch in several places (#732), and one piece
# can near the board edge in several (#737). Minima closer than the radius are
# one place to fix. The gap has to open by the rise between two minima, so an
# arc's facets don't read as a row of them. The cap holds one jagged pair or
# piece from flooding the report; the first finding says how many it left.
PINCH_RADIUS_MM = 1.0
PINCH_RISE_MM = 0.01
PINCH_CAP_PER_PAIR = 5


def _stretches(a, b, t: float, cuts=()) -> list:
    """The pieces of b that lie within t of a.

    cuts are shapes taken out of b, on the edge by design: pieces that all
    reach one are one stretch (#804), since the same run carries on past it.
    """
    near = b.intersection(a.buffer(t))
    parts = [p for p in getattr(near, "geoms", [near]) if not p.is_empty]
    for cut in cuts:
        at = [p for p in parts if p.distance(cut) <= EPS_TOUCH]
        if len(at) > 1:
            parts = [p for p in parts if p not in at] + [unary_union(at)]
    return parts


def _minima(a, part, t: float, cuts=()) -> list:
    """Split part, all within t of a, at each place the gap opens up again.

    Halves the limit until the pieces stop dividing. A piece only counts if
    the gap inside it closes PINCH_RISE_MM below the level that cut it, so the
    facets of an arc read as one curve and not as a row of minima.
    """
    d = part.distance(a)
    tighter = (d + t) / 2
    if tighter - d < PINCH_RISE_MM:
        return [part]
    parts = [p for p in _stretches(a, part, tighter, cuts)
             if p.distance(a) <= tighter - PINCH_RISE_MM]
    if not parts:
        return [part]
    return [m for p in parts for m in _minima(a, p, tighter, cuts)]


def _pinches(a, b, lo: float, cuts=()) -> list:
    """Each distinct place a and b come closer than lo.

    Returns [(d, pos, ends), ...], tightest first, with ends as [on a, on b].
    The first is always _gap(a, b), so a finding a pair already had keeps its
    position and a waiver pinned to it still matches. A parallel run ties along
    its whole length and is one pinch, because the gap never opens within it;
    cuts (see _stretches) don't open it either.
    """
    pos, ends = _gap(a, b)
    first = Point(ends[1])
    near = [first]
    others = []
    for stretch in _stretches(a, b, lo, cuts):
        for part in _minima(a, stretch, lo, cuts):
            if part.distance(first) <= EPS_TOUCH:
                near.append(part)
            elif _below(part.distance(a), lo):
                others.append(part)
    closest = a.distance(b)
    kept = [(closest, pos, ends)]
    for part in sorted(others, key=a.distance):
        # measured between the pieces of copper, not their reported points: a
        # flat tie reports a corner, which can sit its whole width further off
        if all(part.distance(n) > PINCH_RADIUS_MM for n in near):
            near.append(part)
            # never under the first by rounding: it has to stay the worst
            kept.append((max(part.distance(a), closest), *_gap(a, part)))
    return kept


def _capped(pinches: list) -> tuple[list, int]:
    """The first PINCH_CAP_PER_PAIR of a list of pinches, and how many it left."""
    return (pinches[:PINCH_CAP_PER_PAIR],
            max(0, len(pinches) - PINCH_CAP_PER_PAIR))


def check_clearance(fab, rules, vios: list) -> None:
    inner = rules.get("min_clearance_mm")
    if inner is None:
        return
    for name in fab.copper_layer_names():
        lg = fab.copper(name)
        if lg is None:
            continue
        # JLC's 2 oz spacing holds the 2 oz outer copper only (#627)
        lo = (rules.get("min_outer_clearance_mm", inner)
              if name in ("F.Cu", "B.Cu") else inner)
        comps = lg.components()
        for i, j in _pairs_within(comps, lo):
            d = comps[i].distance(comps[j])
            if d <= EPS_TOUCH or not _below(d, lo):
                continue
            pinches, not_shown = _capped(_pinches(comps[i], comps[j], lo))
            for n, (gap, pos, ends) in enumerate(pinches):
                more = {}
                msg = (f"copper clearance {gap:.4f} mm below JLC minimum "
                       f"{lo} mm on {name}")
                if n == 0 and not_shown:
                    msg += (f", and {not_shown} more between these two "
                            "not listed")
                    more["pinches_not_shown"] = not_shown
                vios.append(checklib.violation(
                    CHECK, "error", pos, name, None, [], msg, SOURCE,
                    kind="dfm_clearance", clearance_mm=checklib.rnd(gap),
                    min_mm=lo, ends=ends, **more))


# A refill that moves a fill this much further from an item (mm) means the
# saved fill was stale; a fill KiCad would leave where it is, is not.
ZONE_FILL_MOVE_MM = 0.01


_FRESH: dict = {}


def _refilled(pcb: Path):
    """A refilled copy's geometry, kept per process by the board's and its
    rules' content (a refill is a kicad-cli run, ~5-15 s)."""
    import hashlib
    h = hashlib.sha256()
    for ext in (".kicad_pcb", ".kicad_pro", ".kicad_dru"):
        side = pcb.with_suffix(ext)
        h.update(ext.encode() + (side.read_bytes() if side.exists() else b""))
    key = h.hexdigest()
    if key not in _FRESH:
        tmp = geom._refill_copy(pcb)
        try:
            _FRESH[key] = geom.BoardGeom.from_file(tmp)
        finally:
            geom._cleanup(tmp)
    return _FRESH[key]


def _zone_fill_candidates(bg) -> list:
    """Every other-net pad, track or via nearer a zone's saved fill than the
    zone's own clearance: (zone, layer, gap, what, refs, net, poly). Only a
    candidate: a project rule (.kicad_dru, netclass) can set a smaller one,
    and then a refill leaves the same gap (the hi-fi boards' 0.10 mm)."""
    out = []
    for z in bg.zones_of():
        if not z.clearance:
            continue
        for layer, polys in z.fills.items():
            if not polys:
                continue
            fill = geom._union(polys)
            items = [(f"{q.ref}.{q.number}", [q.ref], q.net, q.poly)
                     for q in bg.pads_of(layer=layer)
                     if q.kind != "np_thru_hole"]
            items += [("track", [], t.net, t.poly)
                      for t in bg.tracks_of(layer=layer)]
            items += [("via", [], v.net, v.poly)
                      for v in bg.vias_of(layer=layer)]
            for what, refs, net, poly in items:
                if z.net and net == z.net:
                    continue
                d = fill.distance(poly)
                if _below(d, z.clearance):
                    out.append((z, layer, d, what, refs, net, poly))
    return out


def check_zone_fill(bg, vios: list, fresh=None) -> str | None:
    """FAB-27: a saved zone fill that a refill would move. Candidates come
    from the zone's own clearance (cheap, no KiCad); each is confirmed
    against a refilled copy (kicad-cli, the board's .kicad_pro/.kicad_dru
    beside it) - stale where the fresh fill sits further from the item.
    `fresh`: the refilled board's BoardGeom (tests); else one is made.
    Returns why the check could not run, or None."""
    cands = _zone_fill_candidates(bg)
    if not cands:
        return None
    if fresh is None:
        try:
            fresh = _refilled(bg.path)
        except Exception as e:  # no kicad-cli, a refill that fails
            return f"could not refill a copy to confirm {len(cands)} " \
                   f"candidate(s): {e}"
    worst: dict = {}
    fills: dict = {}
    for z, layer, d, what, refs, net, poly in cands:
        if (z.net, layer) not in fills:
            fills[z.net, layer] = fresh.zone_fill(z.net, layer)
        f = fills[z.net, layer].distance(poly)
        if f - d < ZONE_FILL_MOVE_MM:
            continue
        key = (z.zone_id, layer)
        if key not in worst or d < worst[key][1]:
            worst[key] = (z, d, f, what, refs, net, poly, layer)
    for z, d, f, what, refs, net, poly, layer in worst.values():
        c = poly.centroid
        vios.append(checklib.violation(
            CHECK, "error", (c.x, c.y), layer, z.net, refs,
            f"{z.net or 'no-net'} zone fill on {layer} is {d:.4f} mm "
            f"from {what} ({net or 'no net'}) where a refill leaves "
            f"{f:.4f} mm (zone clearance {z.clearance} mm): the saved "
            f"fill is stale - refill zones (kicad-cli pcb drc "
            f"--refill-zones --save-board) and re-export the Gerbers",
            SOURCE, kind="dfm_stale_zone_fill",
            clearance_mm=checklib.rnd(d), min_mm=checklib.rnd(f)))
    return None


def _floors(rules, key: str) -> tuple[float | None, float | None]:
    """(fail-below, warn-below) for a capability key: JLC's absolute floor
    (abs_<key>) and the design value (<key>); no absolute floor = the design
    value is the fail line and there is no warning band."""
    lo = rules.get(key)
    hard = rules.get("abs_" + key, lo)
    return hard, lo


def _band_warning(vios: list, band: list, kind: str, what: str,
                  hard: float, lo: float, unit: str = "distance_mm",
                  not_shown: int = 0) -> None:
    """One warning for every value in [hard, lo): fab-buildable, under the
    floor a design is held to. band: [(value, pos, layer)]. not_shown: places
    the caller's cap left out of band."""
    if not band:
        return
    band.sort(key=lambda b: b[0])
    worst, pos, layer = band[0]
    msg = (f"{len(band)} {what} between JLC's minimum {hard} mm and the "
           f"{lo} mm a design is held to (worst {worst:.4f} mm): JLC builds "
           "it; keep it only on purpose")
    more = {}
    if not_shown:
        msg += f", and {not_shown} more not listed"
        more["pinches_not_shown"] = not_shown
    v = checklib.violation(CHECK, "warning", pos, layer, None, [], msg,
                           SOURCE, kind=kind + "_preferred", count=len(band),
                           min_mm=hard, preferred_mm=lo,
                           **{unit: checklib.rnd(worst)}, **more)
    v["items"] = [{"msg": f"{what} {b[0]:.4f} mm",
                   "pos": [checklib.rnd(b[1][0]), checklib.rnd(b[1][1])]}
                  for b in band]
    vios.append(v)


def _castellated_at(cast, x: float, y: float, r: float = 0.0) -> bool:
    """True when (x, y) is a castellated hole (cast: castellation.holes())."""
    return any(math.hypot(x - cx, y - cy) <= max(r, d / 2.0)
               for cx, cy, d in cast)


# A pour keeps its clearance around another net's castellated pad, so the pad
# splits the pour's run along the edge though the run goes on past it (#822).
# Parts of one piece that come this close (mm) to the same such pad are one
# run: above the usual pour clearances (0.2 to 0.5 mm), below a pad pitch.
CAST_BRIDGE_MM = 0.6


def check_copper_to_edge(fab, rules, vios: list, cast_pads=()) -> None:
    """cast_pads: castellation.edge_copper(). A castellated pad has to reach the
    edge, so a piece touching its drill loses the pad grown by the floor (the
    sides of a pad crossing the edge fall inside) before it is measured, and a
    run going on past that cut stays one place. So does a run going on past
    another net's castellated pad, which the piece keeps clear of (#822)."""
    hard, lo = _floors(rules, "min_copper_to_edge_mm")
    outline = fab.outline
    if lo is None or outline.is_empty:
        return
    band: list = []
    band_left = 0
    edge = outline.boundary    # a panel's routed slots are edges too
    areas = [(drill, pad.buffer(lo)) for drill, pad in cast_pads]
    for name in fab.copper_layer_names():
        lg = fab.copper(name)
        if lg is None:
            continue
        for comp in lg.components():
            mine = [comp.intersects(drill) for drill, _ in areas]
            at_holes = [area for (_, area), m in zip(areas, mine) if m]
            cuts = []
            if at_holes:
                cut = unary_union(at_holes)    # a close row is one cut
                cuts = list(getattr(cut, "geoms", [cut]))
                comp = comp.difference(cut)    # on the edge by design
            if comp.is_empty or not _below(comp.distance(edge), lo):
                continue
            # other nets' pads: nothing is cut, they only join the run
            cuts += [pad.buffer(CAST_BRIDGE_MM)
                     for (_, pad), m in zip(cast_pads, mine)
                     if not m and comp.distance(pad) <= CAST_BRIDGE_MM]
            # Copper crossing the outline reads as distance 0; both cases are
            # the same defect (copper too close to / past the board edge).
            pinches = _pinches(comp, edge, lo, cuts)
            errors, not_shown = _capped(
                [p for p in pinches if _below(p[0], hard)])
            for n, (gap, pos, ends) in enumerate(errors):
                more = {}
                msg = (f"copper {gap:.4f} mm from board edge, JLC minimum "
                       f"{hard} mm on {name}")
                if n == 0 and not_shown:
                    msg += f", and {not_shown} more on this piece not listed"
                    more["pinches_not_shown"] = not_shown
                vios.append(checklib.violation(
                    CHECK, "error", pos, name, None, [], msg, SOURCE,
                    kind="dfm_copper_to_edge", distance_mm=checklib.rnd(gap),
                    min_mm=hard, ends=ends, **more))
            places, left = _capped(
                [p for p in pinches if not _below(p[0], hard)])
            band += [(gap, pos, name) for gap, pos, _ in places]
            band_left += left
    _band_warning(vios, band, "dfm_copper_to_edge",
                  "copper features to the routed edge", hard, lo,
                  not_shown=band_left)


# ---------------------------------------------- whose copper a gap is between

# How far off a board item an end of a gap may lie and still be on it (mm): a
# gerber's aperture and its arcs differ from the board's by microns. Past this
# the gerbers and the board disagree, and the end stays unknown.
GAP_END_TOL_MM = 0.02
# A pour has no name of its own, so the pads closest to a pinch on one locate
# it, as far as this (mm) and this many for each end.
GAP_NEAR_PAD_MM = 0.5
GAP_NEAR_PADS = 2
# The two nets of one finding. Not "/": net names are full of them.
NET_JOIN = " | "
# The item an end is named for when it lies on several: a pad flooded into its
# own pour is the pad.
_GAP_ITEM_RANK = {"pad": 0, "via": 1, "track": 2, "footprint": 3, "zone": 4}


def _pad_name(pad) -> str:
    return f"{pad.ref}.{pad.number}"


class _LayerCopper:
    """One layer of a board's copper, for looking up the ends of a gap."""

    def __init__(self, bg, layer: str):
        self.pads = bg.pads_of(layer=layer)
        self.pad_tree = STRtree([p.poly for p in self.pads])
        items = [(p.poly, {"net": p.net, "item": "pad", "ref": p.ref,
                           "pad": str(p.number)}) for p in self.pads]
        items += [(v.poly, {"net": v.net, "item": "via"})
                  for v in bg.vias_of(layer=layer)]
        items += [(t.poly, {"net": t.net, "item": "track"})
                  for t in bg.tracks_of(layer=layer)]
        for c in bg.fp_copper:
            if c["layer"] == layer:
                nets = sorted(n for n in c["nets"] if n)
                items.append((c["shape"], {
                    "net": nets[0] if len(nets) == 1 else None,
                    "item": "footprint", "ref": c["ref"]}))
        items += [(poly, {"net": z.net, "item": "zone"})
                  for z in bg.zones_of(layer=layer)
                  for poly in z.fills.get(layer, [])]
        self.items = [i for i in items if not i[0].is_empty]
        self.tree = STRtree([i[0] for i in self.items])

    def _near_pads(self, pt) -> list[str]:
        found = []
        for i in self.pad_tree.query(pt, predicate="dwithin",
                                     distance=GAP_NEAR_PAD_MM):
            pad = self.pads[int(i)]
            if pad.ref:
                found.append((round(pad.poly.distance(pt), 3), _pad_name(pad)))
        return [name for _, name in sorted(found)[:GAP_NEAR_PADS]]

    def at(self, xy) -> dict:
        """What one end lies on: {net, item, ...}, both None when nothing is."""
        pt = Point(xy)
        hits = [(self.items[int(i)][0].distance(pt), self.items[int(i)][1])
                for i in self.tree.query(pt, predicate="dwithin",
                                         distance=GAP_END_TOL_MM)]
        if not hits:
            return {"net": None, "item": None}
        closest = min(d for d, _ in hits)
        item = min((h for h in hits if h[0] <= closest + GEOM_TOL_MM),
                   key=lambda h: (_GAP_ITEM_RANK[h[1]["item"]], h[0]))[1]
        out = {**item, "net": item["net"] or None}
        if out["item"] == "zone":
            near = self._near_pads(pt)
            if near:
                out["near"] = near
        return out


def _describe_end(end: dict) -> str:
    net, item = end["net"], end["item"]
    if item == "pad":
        return f"{end['ref']}.{end['pad']} ({net or 'no net'})"
    if item == "footprint":
        return f"{end['ref']} copper ({net or 'no net'})"
    return f"{net} {item}" if item else "unknown copper"


def name_gaps(bg, vios: list) -> None:
    """Name the copper at the ends of each clearance and edge finding, from
    the board: the gerbers the checks measure carry no nets (#722).

    Fills `net` (one net, or both joined by NET_JOIN in sorted order; None
    unless every end's net is known), `refs`, `on` (what each copper end lies
    on, in the order of `ends`), `same_net` on a clearance when both nets are
    known, and adds the names to the message. An edge finding's second end is
    the edge. An end no board item is at stays unknown rather than guessed: a
    fill the gerbers and the board disagree about reads as nothing here."""
    layers: dict = {}
    for v in vios:
        kind = v.get("kind")
        if kind not in ("dfm_clearance", "dfm_copper_to_edge",
                        "dfm_pour_width") or not v.get("ends"):
            continue
        layer = v["layer"]
        if layer not in layers:
            layers[layer] = _LayerCopper(bg, layer)
        copper_ends = v["ends"] if kind == "dfm_clearance" else v["ends"][:1]
        on = [layers[layer].at(xy) for xy in copper_ends]
        v["on"] = on
        nets = {e["net"] for e in on}
        if None not in nets:
            v["net"] = NET_JOIN.join(sorted(nets))
            if kind == "dfm_clearance":
                v["same_net"] = len(nets) == 1
        near = sorted({n for e in on for n in e.get("near", ())})
        v["refs"] = sorted({e["ref"] for e in on if e.get("ref")}
                           | {n.rsplit(".", 1)[0] for n in near})
        if not any(e["item"] for e in on):
            continue
        said = " to ".join(sorted(_describe_end(e) for e in on))
        if v.get("same_net"):
            said += ", same net"
        if near:
            said += ", near " + ", ".join(near)
        v["msg"] = f"{v['msg']}: {said}"
        v["items"][0]["msg"] = v["msg"]


# ------------------------------------------------------------- drill checks

def hdi_rules(rules: dict, hdi: dict) -> dict:
    """A capability row with the HDI line's floors in place of the standard
    line's (jlc_capabilities.yaml `hdi:`). The hole floor is the laser's: the
    through vias keep theirs in check_via_sizes, and check_vias holds each
    span to its own."""
    out = dict(rules)
    for key, value in (("min_trace_width_mm", hdi["min_trace_width_mm"]),
                       ("min_clearance_mm", hdi["min_clearance_mm"]),
                       ("min_hole_diameter_mm", hdi["laser_drill_mm"][0]),
                       ("min_annular_ring_mm", hdi["laser_pad_over_drill_mm"] / 2)):
        out[key] = float(value)
        out.pop("abs_" + key, None)
    return out


def check_holes(fab, rules, vios: list, cast=(), bg=None,
                cast_hh: float | None = None,
                cast_abs: float | None = None, spans=None) -> None:
    """spans: centres of the board's blind, buried and micro vias. Their
    holes are drilled at different stages, stacked ones on one centre, so a
    pair with one of them is check_vias' to judge (#477)."""
    is_via = _via_matcher(bg)
    holes = fab.holes
    hard_d, lo_d = _floors(rules, "min_hole_diameter_mm")
    if lo_d is not None:
        band: list = []
        for h in holes:
            if _below(h.diameter, hard_d):
                vios.append(checklib.violation(
                    CHECK, "error", (h.x, h.y), None, None, [],
                    f"drill {h.diameter:.4f} mm below JLC minimum {hard_d} "
                    "mm", SOURCE, kind="dfm_hole_size",
                    diameter_mm=checklib.rnd(h.diameter), min_mm=hard_d))
            elif _below(h.diameter, lo_d):
                band.append((h.diameter, (h.x, h.y), None))
        _band_warning(vios, band, "dfm_hole_size", "drills", hard_d, lo_d,
                      unit="diameter_mm")
    lo_np = rules.get("min_npth_diameter_mm")
    if lo_np is not None:
        for h in holes:
            if not h.plated and _below(h.diameter, lo_np):
                vios.append(checklib.violation(
                    CHECK, "error", (h.x, h.y), None, None, [],
                    f"non-plated drill {h.diameter:.4f} mm below JLC minimum "
                    f"{lo_np} mm", SOURCE, kind="dfm_hole_size",
                    diameter_mm=checklib.rnd(h.diameter), min_mm=lo_np,
                    plated=False))

    # JLC: 'Via hole-to-hole 0.2, pad hole-to-hole 0.45' (#554): a pair of
    # board vias gets the via figure, a pair with a pad hole the pad one, a
    # castellated hole and a plated hole the castellated block's (cast_hh);
    # two castellated holes are the castellation family's
    hard_hh, lo_hh = _floors(rules, "min_hole_to_hole_mm")
    hard_vv, lo_vv = _floors(rules, "min_via_hole_to_hole_mm")
    if lo_vv is None:
        hard_vv, lo_vv = hard_hh, lo_hh
    if lo_hh is not None and len(holes) > 1:
        disks = [Point(h.x, h.y).buffer(h.diameter / 2.0, quad_segs=16)
                 for h in holes]
        via = [is_via(h) for h in holes] if is_via else [False] * len(holes)
        band = {"via": [], "pad": [], "castellated": []}
        for i, j in _pairs_within(disks, max(lo_hh, lo_vv, cast_hh or 0.0)):
            ci = _castellated_at(cast, holes[i].x, holes[i].y)
            cj = _castellated_at(cast, holes[j].x, holes[j].y)
            if ci and cj:
                continue
            if spans and ((round(holes[i].x, 3), round(holes[i].y, 3)) in spans
                          or (round(holes[j].x, 3), round(holes[j].y, 3)) in spans):
                continue
            both = via[i] and via[j]
            hard, lo = (hard_vv, lo_vv) if both else (hard_hh, lo_hh)
            what = "via" if both else "pad"
            if (ci or cj) and cast_hh is not None:
                # capabilities page's figure fails, the blog's warns (#554)
                hard, lo = max(hard, cast_abs if cast_abs is not None else cast_hh), max(lo, cast_hh)
                what = "castellated"
            d = disks[i].distance(disks[j])
            if _mouse_bite_pair(holes[i], holes[j]) and d >= MOUSE_BITE_GAP[0] - GEOM_TOL_MM:
                continue
            if _below(d, hard):
                vios.append(checklib.violation(
                    CHECK, "error", (holes[i].x, holes[i].y), None, None, [],
                    f"{what} hole-to-hole {d:.4f} mm below JLC minimum "
                    f"{hard} mm", SOURCE, kind="dfm_hole_to_hole",
                    distance_mm=checklib.rnd(d), min_mm=hard, holes=what,
                    other=[checklib.rnd(holes[j].x), checklib.rnd(holes[j].y)]))
            elif _below(d, lo):
                band[what].append((d, (holes[i].x, holes[i].y), None))
        _band_warning(vios, band["via"], "dfm_via_hole_to_hole",
                      "via hole pairs", hard_vv, lo_vv)
        _band_warning(vios, band["pad"], "dfm_hole_to_hole",
                      "pad hole pairs", hard_hh, lo_hh)
        if cast_hh is not None:
            _band_warning(vios, band["castellated"], "dfm_hole_to_hole",
                          "castellated-to-plated hole pairs",
                          cast_abs if cast_abs is not None else cast_hh, cast_hh)

    check_hole_to_inner(fab, rules, vios)
    # a board with no vias: every plated hole is a pad hole
    check_hole_to_track(fab, rules, vios, is_via or (
        (lambda h: False) if bg is not None else None), cast,
        _npth_matcher(bg), _same_net_matcher(bg), _pour_matcher(bg))

    lo_he = rules.get("min_hole_to_edge_mm")
    outline = fab.outline
    if lo_he is not None and not outline.is_empty:
        # the boundary: a panel's routed slots are edges too
        edge = outline.boundary
        for h in holes:
            if _castellated_at(cast, h.x, h.y):
                continue
            d = Point(h.x, h.y).buffer(h.diameter / 2.0).distance(edge)
            if _below(d, lo_he):
                vios.append(checklib.violation(
                    CHECK, "error", (h.x, h.y), None, None, [],
                    f"hole {d:.4f} mm from board edge, JLC minimum {lo_he} mm",
                    SOURCE, kind="dfm_hole_to_edge",
                    distance_mm=checklib.rnd(d), min_mm=lo_he))


def check_hole_to_inner(fab, rules, vios: list) -> None:
    """A plated hole to inner-layer copper it isn't joined to (#700): OSH
    Park's 4 and 6 layer 'Plated Drill to Internal Layer Copper Clearance
    10mil', over their 5 mil copper clearance. The drill wanders and plates
    through every layer, so a plane's antipad sized for the copper clearance
    lets the barrel touch the plane. Copper the hole lands in (its own pad
    or a plane it is tied to) is its own conductor and not measured."""
    lo = rules.get("min_hole_to_inner_copper_mm")
    if lo is None:
        return
    holes = [h for h in fab.holes if h.plated]
    if not holes:
        return
    disks = [Point(h.x, h.y).buffer(h.diameter / 2.0, quad_segs=16)
             for h in holes]
    for name in fab.copper_layer_names():
        if not re.match(r"In\d+\.Cu$", name):
            continue
        lg = fab.copper(name)
        if lg is None:
            continue
        comps = lg.components()
        if not comps:
            continue
        tree = STRtree(comps)
        for h, disk in zip(holes, disks):
            near = [comps[int(i)] for i in tree.query(disk.buffer(lo))]
            gaps = [c.distance(disk) for c in near if not c.intersects(disk)]
            if not gaps or not _below(min(gaps), lo):
                continue
            d = min(gaps)
            vios.append(checklib.violation(
                CHECK, "error", (h.x, h.y), name, None, [],
                f"plated hole {d:.4f} mm from copper on {name}, fab minimum "
                f"{lo} mm", SOURCE, kind="dfm_hole_to_inner_copper",
                distance_mm=checklib.rnd(d), min_mm=lo))


def check_hole_to_track(fab, rules, vios: list, is_via=None,
                        cast=(), is_npth=None, same_net=None,
                        pour_at=None) -> None:
    """A drill or routed slot to outer copper it isn't joined to (#454),
    from JLC's capabilities page (read 2026-11-15): 'Via hole to Track
    0.2mm', 'PTH to Track 0.28mm 0.35mm is recommended', 'NPTH to Track
    0.2mm', 'Copper clearance from routed slots: >=0.2 mm'. The wall is the
    edge a fab measures to, so a track can be clear of a pad and still too
    near its drill. Copper the hole lands in (its pad, a plane tied to it)
    is its own conductor and not measured; castellated holes are the
    castellation family's. is_via: _via_matcher(bg); with no board every
    plated hole gets the via figure, the lowest, so nothing is called a pad
    hole that may be a via. is_npth: _npth_matcher(bg). KiCad's drill file
    is merged, and a non-plated hole the same size as a plated one shares
    its diameter, so the file alone reads it as plated (a USB-C peg at 0.65
    mm beside 0.65 mm pad holes); the board's np_thru_hole pads settle it.

    A via is only warned about, once per board (#454 follow-up). The page
    names the hole, but JLC's own smallest via (0.15 mm hole, 0.25 mm pad)
    with its 0.10 mm spacing sits 0.15 mm from the hole, so 0.2 mm from the
    drill can't be a floor JLC holds every via to. glasgow's 0.3/0.2 vias at
    0.11 mm copper spacing read 0.16 mm from the drill, about 1600 of them,
    on a board that was built. Via copper spacing is the clearance check's.
    same_net: _same_net_matcher(bg). Copper of the hole's own net that the
    gerber shows apart from its pad on this layer (a via with its unused
    outer pad left bare, beside its own pour) is the same conductor, so a
    drill that breaks into it shorts nothing.

    A non-plated hole near a pour (decided on the thread, 2026-11-15) is
    one warning per board with reason pour_pullback, not an error: the
    pour is refilled to its zone clearance and fab CAM pulls it back from
    a bare hole. bedlift was built at JLC with four such holes. A track or
    pad under the figure stays an error. pour_at: _pour_matcher(bg), is
    the copper nearest the hole pour only; with no board it stays an
    error."""
    hard_p, lo_p = _floors(rules, "min_pth_to_track_mm")
    lo_v = rules.get("min_via_to_track_mm")
    lo_n = rules.get("min_npth_to_track_mm")
    if lo_p is None and lo_v is None and lo_n is None:
        return
    lo_v = lo_v if lo_v is not None else lo_p
    drilled = []   # (shape, pos, what, hard, lo)
    for h in fab.holes:
        if _castellated_at(cast, h.x, h.y):
            continue
        if not h.plated or (is_npth is not None and is_npth(h)):
            what, hard, lo = "non-plated hole", lo_n, lo_n
        elif is_via is None or is_via(h):
            what, hard, lo = "via hole", None, lo_v
        else:
            what, hard, lo = "plated hole", hard_p, lo_p
        if lo is not None:
            drilled.append((Point(h.x, h.y).buffer(h.diameter / 2.0, quad_segs=16),
                            (h.x, h.y), what, hard, lo))
    for sl in getattr(fab, "slots", None) or []:
        c = sl.line.centroid
        if _castellated_at(cast, c.x, c.y, sl.line.length / 2.0):
            continue
        what, hard, lo = (("plated slot", hard_p, lo_p) if sl.plated
                          else ("non-plated slot", lo_n, lo_n))
        if lo is not None:
            drilled.append((sl.poly, (c.x, c.y), what, hard, lo))
    names = getattr(fab, "copper_layer_names", None)
    if not drilled or names is None:   # a drill-only fab: no copper to measure
        return
    reach = max(d[4] for d in drilled)
    tol = GEOM_TOL_MM + KICAD_ARC_ERROR_MM
    band: list = []
    vband: list = []
    pband: list = []
    for name in names():
        if name not in ("F.Cu", "B.Cu"):
            continue
        lg = fab.copper(name)
        if lg is None:
            continue
        comps = lg.components()
        if not comps:
            continue
        tree = STRtree(comps)
        for shape, pos, what, hard, lo in drilled:
            near = [comps[int(i)] for i in tree.query(shape.buffer(reach))]
            gaps = [(c.distance(shape), c) for c in near
                    if not c.intersects(shape)
                    and not (same_net is not None and same_net(pos, c, name))]
            if not gaps:
                continue
            if pour_at is not None and what.startswith("non-plated"):
                under = [(g, c) for g, c in gaps if _below(g, hard, tol)]
                pour = [(g, c) for g, c in under
                        if pour_at(nearest_points(c, shape)[0], name)]
                if pour and len(pour) == len(under):
                    pband.append((min(g for g, _ in pour), pos, name, what))
                    continue
                # a track or pad under the figure: judged by it alone
                poured = {id(c) for _, c in pour}
                gaps = [(g, c) for g, c in gaps if id(c) not in poured]
            d = min(g for g, _ in gaps)
            if hard is None:
                if _below(d, lo, tol):
                    vband.append((d, pos, name))
            elif _below(d, hard, tol):
                vios.append(checklib.violation(
                    CHECK, "error", pos, name, None, [],
                    f"{what} {d:.4f} mm from copper on {name}, JLC minimum "
                    f"{hard} mm", SOURCE, kind="dfm_hole_to_track",
                    distance_mm=checklib.rnd(d), min_mm=hard, hole=what))
            elif _below(d, lo, tol):
                band.append((d, pos, name))
    if lo_p is not None and hard_p is not None:
        _band_warning(vios, band, "dfm_hole_to_track",
                      "plated holes near copper", hard_p, lo_p)
    if vband:
        vband.sort(key=lambda b: b[0])
        worst, pos, layer = vband[0]
        v = checklib.violation(
            CHECK, "warning", pos, layer, None, [],
            f"{len(vband)} via holes under JLC's 'Via hole to Track' "
            f"{lo_v} mm from other copper (worst {worst:.4f} mm from the "
            "drill): JLC's own smallest via at its minimum spacing reads "
            "under it too, so this is advice, and copper spacing is judged "
            "by clearance", SOURCE, kind="dfm_via_hole_to_track",
            count=len(vband), preferred_mm=lo_v,
            distance_mm=checklib.rnd(worst), hole="via hole")
        v["items"] = [{"msg": f"via hole {b[0]:.4f} mm",
                       "pos": [checklib.rnd(b[1][0]), checklib.rnd(b[1][1])]}
                      for b in vband]
        vios.append(v)
    if pband:
        pband.sort(key=lambda b: b[0])
        worst, pos, layer, _ = pband[0]
        v = checklib.violation(
            CHECK, "warning", pos, layer, None, [],
            f"{len(pband)} non-plated holes under JLC's 'NPTH to Track' "
            f"{lo_n} mm from a copper pour (worst {worst:.4f} mm): the pour "
            "is refilled to its zone clearance and fab CAM pulls it back "
            "from a bare hole; set the zone clearance to clear it",
            SOURCE, kind="dfm_hole_to_track", reason="pour_pullback",
            count=len(pband), min_mm=lo_n,
            distance_mm=checklib.rnd(worst), hole="non-plated hole")
        v["items"] = [{"msg": f"{b[3]} {b[0]:.4f} mm",
                       "pos": [checklib.rnd(b[1][0]), checklib.rnd(b[1][1])]}
                      for b in pband]
        vios.append(v)


def check_slots(fab, rules, vios: list) -> None:
    """Routed slot sizes (#454), JLC's capabilities page (read 2026-11-15):
    'Min. Plated Slots Width 2-layer: 0.5mm Multi-layer: 0.35mm', 'Min.
    Non-Plated Slots 1.0mm' (errors) and 'The length of the slot should be
    at least 2 times of the width' (a warning: 'should'). A slot of no
    length is a round hole KiCad wrote as a route (gerblib.Slot), so it has
    no slot to judge."""
    lo_p = rules.get("min_plated_slot_width_mm")
    lo_n = rules.get("min_npth_slot_width_mm")
    ratio = rules.get("min_plated_slot_length_ratio")
    if lo_p is None and lo_n is None and ratio is None:
        return
    short = []
    for sl in getattr(fab, "slots", None) or []:
        run_mm = sl.line.length
        if run_mm < 0.01:
            continue
        c = sl.line.centroid
        w, length = sl.diameter, run_mm + sl.diameter
        lo = lo_p if sl.plated else lo_n
        what = "plated" if sl.plated else "non-plated"
        if lo is not None and _below(w, lo):
            vios.append(checklib.violation(
                CHECK, "error", (c.x, c.y), None, None, [],
                f"{what} slot {w:.4f} mm wide, JLC minimum {lo} mm",
                SOURCE, kind="dfm_slot_size", width_mm=checklib.rnd(w),
                length_mm=checklib.rnd(length), min_mm=lo,
                plated=sl.plated))
        elif sl.plated and ratio is not None and _below(length, ratio * w):
            short.append((length, w, c))
    if short:
        length, w, c = min(short, key=lambda t: t[0] / t[1])
        v = checklib.violation(
            CHECK, "warning", (c.x, c.y), None, None, [],
            f"{len(short)} plated slots shorter than {ratio:g}x their width "
            f"(shortest {length:.4f} x {w:.4f} mm): JLC asks for at least "
            f"{ratio:g}x", SOURCE, kind="dfm_slot_size_preferred",
            count=len(short), length_mm=checklib.rnd(length),
            width_mm=checklib.rnd(w), ratio=ratio)
        v["items"] = [{"msg": f"slot {t[0]:.4f} x {t[1]:.4f} mm",
                       "pos": [checklib.rnd(t[2].x), checklib.rnd(t[2].y)]}
                      for t in short]
        vios.append(v)


# A round cutter leaves a chip in every sharp inner corner; a cutout's neck or
# a notch is only judged when it runs this many slot widths or more past what
# the cutter reaches.
CUTOUT_NECK_WIDTHS = 1.0


def _unreached(void, w: float) -> list:
    """The parts of a cut-out area that a round cutter w wide can't enter
    (the whole area when it fits nowhere), corner chips left out."""
    r = w / 2.0 - GEOM_TOL_MM
    cut = void.buffer(-r)
    if cut.is_empty:
        return [void]
    reached = cut.buffer(r)
    left = void.difference(reached.buffer(GEOM_TOL_MM))
    return [p for p in getattr(left, "geoms", [left])
            if not p.is_empty and p.geom_type == "Polygon"
            and max(Point(c).distance(reached)
                    for c in p.exterior.segmentize(w / 4).coords)
            >= CUTOUT_NECK_WIDTHS * w]


def _narrow_cutouts(outline, lo: float) -> list:
    """[(piece, width, (x, y), whole)]: what the fab mills out of the board
    (the cutouts inside the outline and the notches in its edge) and a cutter
    lo wide can't enter. The width is the piece's narrowest. `whole`: the
    cutout is too narrow all over."""
    solid = Polygon(outline.exterior)
    x0, y0, x1, y1 = solid.bounds
    around = box(x0 - 2 * lo, y0 - 2 * lo, x1 + 2 * lo, y1 + 2 * lo)
    out = []
    for void in [*(Polygon(ring) for ring in outline.interiors),
                 around.difference(solid)]:
        for piece in _unreached(void, lo):
            at = shapely.maximum_inscribed_circle(piece, 1e-3).coords[0]
            fits, width = 2.5 * GEOM_TOL_MM, lo
            while width - fits > 1e-3:
                mid = (fits + width) / 2.0
                if any(p.intersects(piece) for p in _unreached(void, mid)):
                    width = mid
                else:
                    fits = mid
            if _below(width, lo):
                out.append((piece, width, at, piece is void))
    return out


def check_cutouts(fab, rules, vios: list) -> None:
    """Cutouts drawn on Edge.Cuts (layout-test L70), JLC's capabilities page
    (read 2026-12-31): 'The minimum Non-Plated Slot Width is 1.0mm, please
    draw the slot outline in the mechanical layer', 'Non-plated slot is made
    by CNC'. A round cutout is a non-plated hole ('Min. Non-plated holes
    0.50mm'), held to that figure. check_slots judges the slots in the drill
    files."""
    lo_slot = rules.get("min_npth_slot_width_mm")
    lo_hole = rules.get("min_npth_diameter_mm")
    if lo_slot is None or fab.outline.is_empty:
        return
    for piece, w, at, whole in _narrow_cutouts(fab.outline, lo_slot):
        lo, what = lo_slot, "cutout" if whole else "notch or neck of a cutout"
        # how much of its circumscribed circle a round hole fills: all of it
        if whole and piece.area > 0.95 * math.pi * (
                shapely.minimum_bounding_radius(piece) ** 2):
            if lo_hole is None or not _below(w, lo_hole):
                continue
            lo, what = lo_hole, "round cutout"
        pos = (checklib.rnd(at[0]), checklib.rnd(at[1]))
        x0, y0, x1, y1 = piece.bounds
        vios.append(checklib.violation(
            CHECK, "error", pos, "Edge.Cuts", None, [],
            f"{what} {w:.4f} mm wide on Edge.Cuts, below JLC minimum {lo} mm "
            f"for a milled slot (it spans {x1 - x0:.2f} x {y1 - y0:.2f} mm): "
            f"widen it to {lo} mm", SOURCE, kind="dfm_cutout_width",
            width_mm=checklib.rnd(w), min_mm=lo))


def check_hole_to_slot(fab, rules, vios: list, cast=(), bg=None,
                       spans=None) -> None:
    """A round hole that runs into a slot, or two slots into each other,
    whatever their nets (layout-test L70). JLC (blog, 'Common PCB Design
    Issues & Recommendations', read 2026-12-31): 'Overlapping drills and
    slots can cause production issues. Recommendation: Ensure that drills do
    not overlap with slots'. JLC gives no gap from a hole to a slot, only
    between holes, and a slot is made 'by drill tools': under its smallest
    gap (via to via) is an error, under the pad hole one a warning. So is
    one pad drawn with two holes: 'if both of them are in the drill layer, we
    will use the bigger one'. check_holes judges round hole against round
    hole; KiCad's DRC says nothing of a hole in a slot on one net."""
    lo = _floors(rules, "min_hole_to_hole_mm")[0]
    hard = _floors(rules, "min_via_hole_to_hole_mm")[0]
    hard = lo if hard is None else hard
    slots = getattr(fab, "slots", None) or []
    if lo is None or not slots:
        return
    is_via = _via_matcher(bg)
    items = []                      # (poly, centre, what, size)
    for h in fab.holes:
        if spans and (round(h.x, 3), round(h.y, 3)) in spans:
            continue
        items.append((Point(h.x, h.y).buffer(h.diameter / 2.0, quad_segs=16),
                      (h.x, h.y), "via hole" if is_via and is_via(h) else "hole",
                      f"{h.diameter:.2f} mm"))
    first = len(items)
    for sl in slots:
        c, run_mm = sl.line.centroid, sl.line.length
        round_hole = run_mm < 0.01
        items.append((sl.poly, (c.x, c.y), "hole" if round_hole else "slot",
                      f"{sl.diameter:.2f} mm" if round_hole else
                      f"{run_mm + sl.diameter:.2f} x {sl.diameter:.2f} mm"))
    for i, j in _pairs_within([it[0] for it in items], lo):
        if max(i, j) < first:
            continue
        i, j = min(i, j), max(i, j)
        (pa, ca, wa, sa), (pb, cb, wb, sb) = items[i], items[j]
        if _castellated_at(cast, *ca) or _castellated_at(cast, *cb):
            continue
        d = pa.distance(pb)
        into = d < GEOM_TOL_MM
        # two round holes, one written as a route: a stock USB-C socket's
        # pins are 0.44 mm apart, so only an overlap counts
        if not _below(d, lo) or not (into or "slot" in (wa, wb)):
            continue
        pads = [(_pad_at(bg, *c, "F") or _pad_at(bg, *c, "B"))
                if bg is not None else None for c in (ca, cb)]
        refs = sorted({pad.ref for pad in pads if pad is not None})
        one_pad = (into and None not in pads and "via hole" not in (wa, wb)
                   and len({(pad.ref, pad.number) for pad in pads}) == 1)
        if one_pad:
            why = ("overlap: the fab drills the bigger one, so draw only the "
                   "one you want")
        elif into:
            why = ("run into each other: the drill breaks out into the other "
                   "hole; move one of them")
        else:
            why = (f"are {d:.4f} mm apart, below the {lo} mm JLC asks between "
                   "pad holes; move one of them")
        of = f" of {', '.join(refs)}" if refs else ""
        vios.append(checklib.violation(
            CHECK, "error" if _below(d, hard) and not one_pad else "warning",
            ca, None, None, refs,
            f"{wa} ({sa}) and {wb} ({sb}){of} {why}", SOURCE,
            kind="dfm_hole_to_slot", distance_mm=checklib.rnd(d), min_mm=lo,
            other=[checklib.rnd(cb[0]), checklib.rnd(cb[1])]))


def _via_holes(bg) -> list[tuple[float, float, float]]:
    """(x, y, drill) of every via on the board: the drill file has no
    via/component split gerbonara reads, the board does."""
    if bg is None:
        return []
    return [(v.at[0], v.at[1], v.drill) for v in bg.vias_of()]


def _via_matcher(bg):
    """-> is_via(hole) for the drill file's holes (None with no board)."""
    vias = _via_holes(bg)
    if not vias:
        return None
    vtree = STRtree([Point(x, y) for x, y, _ in vias])

    def is_via(h) -> bool:
        for idx in vtree.query(Point(h.x, h.y).buffer(0.01)):
            x, y, d = vias[int(idx)]
            if abs(x - h.x) < 0.01 and abs(y - h.y) < 0.01 \
                    and abs(d - h.diameter) < 0.02:
                return True
        return False
    return is_via


def _same_net_matcher(bg):
    """-> same_net(pos, comp, layer): is gerber copper `comp` on `layer` the
    net of the via or pad hole at `pos`? None with no board. The gerber
    has no nets; the board's tracks, pads, vias and zone fills give them."""
    if bg is None or not all(hasattr(bg, f) for f in
                             ("vias_of", "pads_of", "tracks_of", "zones_of")):
        return None
    holes = [(v.at, v.net) for v in bg.vias_of()]
    holes += [(p.center, p.net) for p in bg.pads_of() if p.drill]
    holes = [(at, n) for at, n in holes if n]
    if not holes:
        return None
    htree = STRtree([Point(at) for at, _ in holes])
    trees: dict = {}

    def layer_tree(layer):
        if layer not in trees:
            items = [(t.poly, t.net) for t in bg.tracks_of(layer=layer)]
            items += [(p.poly, p.net) for p in bg.pads_of(layer=layer)]
            items += [(v.poly, v.net) for v in bg.vias_of(layer=layer)]
            for z in bg.zones_of(layer=layer):
                if z.filled:
                    items.append((z.fill_on(layer), z.net))
            items = [(g, n) for g, n in items if n and not g.is_empty]
            trees[layer] = (STRtree([g for g, _ in items]) if items else None,
                            items)
        return trees[layer]

    def same_net(pos, comp, layer) -> bool:
        p = Point(pos)
        nets = {holes[int(i)][1] for i in htree.query(p.buffer(0.01))
                if Point(holes[int(i)][0]).distance(p) < 0.01}
        if len(nets) != 1:
            return False
        net = nets.pop()
        tree, items = layer_tree(layer)
        if tree is None:
            return False
        probe = comp.buffer(-GEOM_TOL_MM) if comp.area > 1e-4 else comp
        if probe.is_empty:
            probe = comp
        return any(items[int(i)][1] == net and items[int(i)][0].intersects(probe)
                   for i in tree.query(probe))
    return same_net


def _pour_matcher(bg):
    """-> pour_at(pt, layer): is the copper at point `pt` on `layer` a zone
    fill and nothing else (no track, pad or via there)? None with no board.
    The gerber flattens a pour and the tracks it swallows into one shape,
    so the board settles which one comes nearest a hole."""
    if bg is None or not all(hasattr(bg, f) for f in
                             ("vias_of", "pads_of", "tracks_of", "zones_of")):
        return None
    trees: dict = {}
    near = GEOM_TOL_MM + KICAD_ARC_ERROR_MM

    def layer_trees(layer):
        if layer not in trees:
            drawn = [t.poly for t in bg.tracks_of(layer=layer)]
            drawn += [p.poly for p in bg.pads_of(layer=layer)]
            drawn += [v.poly for v in bg.vias_of(layer=layer)]
            drawn = [g for g in drawn if g is not None and not g.is_empty]
            fills = [z.fill_on(layer) for z in bg.zones_of(layer=layer)
                     if z.filled]
            fills = [g for g in fills if g is not None and not g.is_empty]
            trees[layer] = (STRtree(drawn) if drawn else None, drawn,
                            STRtree(fills) if fills else None, fills)
        return trees[layer]

    def pour_at(pt, layer) -> bool:
        dt, drawn, ft, fills = layer_trees(layer)
        if ft is None:
            return False
        probe = pt.buffer(near)
        if dt is not None and any(drawn[int(i)].intersects(probe)
                                  for i in dt.query(probe)):
            return False
        return any(fills[int(i)].intersects(probe) for i in ft.query(probe))
    return pour_at


def _npth_matcher(bg):
    """-> is_npth(hole): a drill hit on a board np_thru_hole pad's hole,
    same centre and size (None with no board or no such pad). bg.npth,
    not pads_of(): a non-plated pad with no copper layers (a mask-only
    0.4 mm peg) is only there."""
    npth = getattr(bg, "npth", None)
    if npth is None:
        return None
    pads = [(p.center[0], p.center[1], p.drill[0]) for p in npth
            if p.drill and abs(p.drill[0] - p.drill[1]) < 1e-3]
    if not pads:
        return None
    tree = STRtree([Point(x, y) for x, y, _ in pads])

    def is_npth(h) -> bool:
        for idx in tree.query(Point(h.x, h.y).buffer(0.01)):
            x, y, d = pads[int(idx)]
            if abs(x - h.x) < 0.01 and abs(y - h.y) < 0.01 \
                    and abs(d - h.diameter) < 0.02:
                return True
        return False
    return is_npth


# A breakaway tab's row of holes, as JLC asks for it: 0.5-0.8 mm, 0.2-0.3 mm
# apart ("Mouse bites Panel", pcb-capabilities, 2026-11-01). Unplated and the
# same size, or it's an ordinary hole pair.
MOUSE_BITE_DRILL = (0.5, 0.8)
MOUSE_BITE_GAP = (0.2, 0.3)


def _mouse_bite_pair(a, b) -> bool:
    return (not a.plated and not b.plated
            and abs(a.diameter - b.diameter) < GEOM_TOL_MM
            and MOUSE_BITE_DRILL[0] - GEOM_TOL_MM <= a.diameter
            <= MOUSE_BITE_DRILL[1] + GEOM_TOL_MM)


def _cpl_column(cpl: Path, name: str) -> set[str]:
    with Path(cpl).open(newline="", encoding="utf-8") as fh:
        return {(r.get(name) or "").strip() for r in csv.DictReader(fh)}


def _cpl_sides(cpl: Path) -> set[str]:
    """The sides a CPL places parts on: {"top", "bottom"} or part of it."""
    return {s.lower() for s in _cpl_column(cpl, "Layer")} & {"top", "bottom"}


def _standard_only_refs(pcb: Path, parts: Path | None,
                        parts_report: dict | None) -> dict[str, str]:
    """{ref: LCSC code} of the parts JLC fits only as Standard PCBA."""
    import ledgerlib
    import stocklib
    codes = stocklib.standard_only(parts, ledgerlib.workspace_of(pcb))
    return {ref: row["LCSC"] for row in (parts_report or {}).get("bom_rows", [])
            if row["LCSC"] in codes for ref in row["Designator"].split(",")}


def _panel_gaps(need: dict, width: float, height: float, rails: bool,
                n_fiducials: int) -> list[str]:
    """What a board or panel lacks for Standard PCBA."""
    gaps = []
    if min(width, height) < need["min_panel_mm"] - 1e-6:
        gaps.append(f"{width:.1f} x {height:.1f} mm is under "
                    f"{need['min_panel_mm']:g} mm a side")
    if not rails:
        gaps.append(f"no {need['rail_min_mm']:g} mm edge rails")
    if n_fiducials < need["min_fiducials"]:
        gaps.append(f"{n_fiducials} fiducials, wants {need['min_fiducials']}")
    return gaps


def _board_pcba_gaps(bg, need: dict) -> list[str]:
    """The board file taken as what gets assembled. Rails are read from the
    copper: two opposite edges with nothing but fiducials within a rail's width
    (so a panel board passes, and a board that merely has room passes too)."""
    x0, y0, x1, y1 = bg.outline.bounds
    fids = {r for r, f in bg.footprints.items()
            if geom.is_fiducial(r, f["lib"])}
    pads = [p.center for p in bg.pads_of() if p.ref not in fids]
    rail = need["rail_min_mm"]
    if pads:
        xs, ys = [c[0] for c in pads], [c[1] for c in pads]
        rails = (min(xs) - x0 >= rail and x1 - max(xs) >= rail) \
            or (min(ys) - y0 >= rail and y1 - max(ys) >= rail)
    else:
        rails = False
    return _panel_gaps(need, x1 - x0, y1 - y0, rails, len(fids))


def _declared_panel_gaps(panel: Path, need: dict) -> list[str]:
    """A panel generated beside the CPL (panel.json: width_mm, height_mm,
    rail_mm, fiducials), as boards/*/kicad/gen/panel.py writes it."""
    d = json.loads(panel.read_text(encoding="utf-8"))
    rail = d.get("rail_mm") or {}
    widths = rail.values() if isinstance(rail, dict) else [rail]
    return _panel_gaps(need, float(d.get("width_mm") or 0),
                       float(d.get("height_mm") or 0),
                       any(float(w or 0) >= need["rail_min_mm"] for w in widths),
                       len(d.get("fiducials") or []))


def _standard_pcba(bg, cpl: Path | None, vios: list, castellated: bool = True,
                   both_sides: bool = True,
                   standard_only: dict[str, str] | None = None) -> None:
    """A castellated board, parts on both sides, or a part JLC fits only on that
    line (`standard_only`, {ref: LCSC code}) go only as Standard PCBA at JLC,
    with rails and fiducials, at least 70 x 70 mm: anything less needs a
    panel. A warning: the board itself is fine, and a bare-board order is too
    (so it needs a CPL)."""
    if bg is None or bg.outline.is_empty or cpl is None \
            or not Path(cpl).exists():
        return
    castellated = castellated and bool(castellation.pads(bg))
    both_sides = both_sides and len(_cpl_sides(Path(cpl))) == 2
    placed = _cpl_column(Path(cpl), "Designator") if standard_only else set()
    only = {r: c for r, c in (standard_only or {}).items() if r in placed}
    if not (castellated or both_sides or only):
        return
    x0, y0, x1, y1 = bg.outline.bounds
    need = castellation.needs_standard_pcba(x1 - x0, y1 - y0)
    panels = [p for d in (Path(cpl).parent / "panel", Path(cpl).parent)
              if (p := d / "panel.json").is_file()]
    gaps = (_declared_panel_gaps(panels[0], need) if panels
            else _board_pcba_gaps(bg, need))
    if not gaps:
        return
    what = (f"{panels[0]}: " if panels else "")
    if castellated:
        vios.append(checklib.violation(
            CHECK, "warning", (x0, y0), None, None, [],
            f"castellated board with a CPL, {what}{'; '.join(gaps)}: JLC's "
            "Economic PCBA doesn't build castellated holes, and Standard PCBA "
            f"needs rails, fiducials and {need['min_panel_mm']:g} mm a side, "
            "so assembly needs a panel", "castellation",
            kind="castellated_needs_panel"))
    elif both_sides:
        vios.append(checklib.violation(
            CHECK, "warning", (x0, y0), None, None, [],
            f"CPL places parts on both sides, {what}{'; '.join(gaps)}: JLC's "
            "Economic PCBA is single sided, and Standard PCBA needs rails, "
            f"fiducials and {need['min_panel_mm']:g} mm a side, so assembly "
            "needs a panel", need.get("source") or SOURCE,
            kind="both_sides_needs_panel"))
    else:
        refs = sorted(only)
        vios.append(checklib.violation(
            CHECK, "warning", (x0, y0), None, None, refs,
            f"JLC fits {', '.join(f'{r} ({only[r]})' for r in refs)} only as "
            f"Standard PCBA, {what}{'; '.join(gaps)}: Standard PCBA needs "
            f"rails, fiducials and {need['min_panel_mm']:g} mm a side, so "
            "assembly needs a panel", need.get("source") or SOURCE,
            kind="standard_only_needs_panel"))


# JLC's via price tiers (pcb-capabilities, 2026-11-01): a hole under 0.2
# costs more; a 0.2/0.25 hole with a via diameter under 0.45 costs more
JLC_VIA_TIER = (0.2, 0.25, 0.45)


def check_via_sizes(rules, vios: list, bg) -> None:
    """Board vias against JLC's via floors and its price tiers (#554):
    under abs_min_via_drill/diameter is an error; '0.1/0.15 mm hole with any
    via diameter, and 0.2/0.25 mm hole with via diameter < 0.45 cost more'
    is one warning per via size naming the tier (the order needs that via
    option). Rows with no abs_ floor (other fabs) are not checked here."""
    if bg is None or "abs_min_via_drill_mm" not in rules:
        return
    hard_dr, lo_dr = _floors(rules, "min_via_drill_mm")
    hard_di, lo_di = _floors(rules, "min_via_diameter_mm")
    tier: dict = {}
    for v in bg.vias_of():
        if v.kind not in ("through", None, ""):
            continue
        dr, di = v.drill, v.diameter
        if not dr or dr <= 0:
            continue    # no hole (an import's drill-less via): not a via
        if _below(dr, hard_dr) or _below(di, hard_di):
            vios.append(checklib.violation(
                CHECK, "error", v.at, None, v.net, [],
                f"via {di:.3f}/{dr:.3f} mm under JLC's minimum via "
                f"{hard_di}/{hard_dr} mm", SOURCE, kind="dfm_via_size",
                diameter_mm=checklib.rnd(di), drill_mm=checklib.rnd(dr),
                min_mm=[hard_di, hard_dr]))
            continue
        t_drill, t_small, t_dia = JLC_VIA_TIER
        if _below(dr, t_drill):
            kind, why = "dfm_via_cost_tier", (
                f"a hole under {t_drill} mm costs more at JLC - pick the "
                "matching via option when ordering, or grow them")
        elif dr < t_small + GEOM_TOL_MM and _below(di, t_dia):
            kind, why = "dfm_via_cost_tier", (
                f"a {t_drill}/{t_small} mm hole with a via diameter under "
                f"{t_dia} mm costs more at JLC - pick the matching via "
                "option when ordering, or grow them")
        elif _below(dr, lo_dr) or _below(di, lo_di):
            kind, why = "dfm_via_size_preferred", (
                f"under the {lo_di}/{lo_dr} mm via a design is held to; "
                "JLC builds it at its standard price")
        else:
            continue
        tier.setdefault((kind, round(di, 3), round(dr, 3), why),
                        []).append(v)
    for (kind, di, dr, why), vs in sorted(tier.items()):
        v = checklib.violation(
            CHECK, "warning", vs[0].at, None, None, [],
            f"{len(vs)} via(s) {di}/{dr} mm: {why}", SOURCE,
            kind=kind, count=len(vs), diameter_mm=di, drill_mm=dr)
        v["items"] = [{"msg": f"via {di}/{dr} mm",
                       "pos": [checklib.rnd(x.at[0]), checklib.rnd(x.at[1])]}
                      for x in vs]
        vios.append(v)


def check_annular_ring(fab, rules, vios: list, cast=(), bg=None,
                       spans=None) -> None:
    """Radial copper around each plated hole, on every copper layer that has
    a pad on it: the thinnest ring counts. A via is held to the via ring
    (min_annular_ring_mm), every other plated hole to the PTH component ring
    (min_pth_annular_ring_mm; the via value when the vendor publishes only
    one) - JLC: 0.18 2-layer / 0.15 multilayer (#326).

    Inner layers count (#590): a footprint with an SMD pad over its hole on
    both outer layers reads a wide ring there while the barrel's inner pads
    keep the thin one (eda-crossover J3/J4: 0.35 mm outer, 0.083 mm inner).
    An inner pad sitting in a pour wide enough to carry the ring is fine.

    spans (#477): {centre: {drill: copper layers}} of the blind, buried and
    micro vias. Their holes count only on the layers they cross: a 0.15 mm
    buried hole under a stacked 0.25 mm microvia has no ring on the microvia's
    layer, because it doesn't reach it."""
    hard_via, lo_via = _floors(rules, "min_annular_ring_mm")
    lo_pth = rules.get("min_pth_annular_ring_mm", lo_via)
    if lo_via is None and lo_pth is None:
        return
    is_via = _via_matcher(bg) or (lambda h: False)
    band: list = []
    outer = ("F.Cu", "B.Cu")
    pads_by_layer = {}
    pours_by_layer = {}
    for name in fab.copper_layer_names():
        lg = fab.copper(name)
        if lg is None:
            continue
        # Flashes ONLY. A zone fill is a keyhole ring whose exterior runs right
        # past each via's antipad, so counting pours as "the pad around the
        # hole" measures the antipad gap and invents a ~1 mil ring shortfall.
        polys = lg.pads
        pads_by_layer[name] = (polys, STRtree(polys) if polys else None)
        if name not in outer and lg.pours:
            pours_by_layer[name] = (lg.pours, STRtree(lg.pours))

    for h in fab.holes:
        if not h.plated or _castellated_at(cast, h.x, h.y):
            continue  # a half-hole's ring is castellation's to measure
        c = Point(h.x, h.y)
        r = h.diameter / 2.0
        via = is_via(h)
        need = (lo_via if via else lo_pth) or 0.0
        best = None
        crosses = ((spans or {}).get((round(h.x, 3), round(h.y, 3))) or {}
                   ).get(round(h.diameter, 3))
        for name, (polys, tree) in pads_by_layer.items():
            if tree is None or (crosses and name not in crosses):
                continue
            # ALL flashes containing the hole center, UNIONED: overlapping
            # copper only ever ADDS ring. Measuring against each flash alone
            # false-positived on vias deliberately tangent to the SMD pad
            # they stitch (S14: hole 0.055 mm inside a neighbour pad's edge
            # -> phantom -0.095 ring while the via's own pad gave 0.15).
            containing = [polys[int(idx)] for idx in tree.query(c)
                          if polys[int(idx)].contains(c)]
            if not containing:
                continue
            merged = containing[0] if len(containing) == 1 \
                else unary_union(containing)
            ring = merged.exterior.distance(c) - r
            if name in pours_by_layer and _below(ring, need):
                # the pad's own flash is short, but a pour may carry the ring
                pours, ptree = pours_by_layer[name]
                disk = c.buffer(r + need - 1e-3)
                near = [pours[int(i)] for i in ptree.query(disk)]
                if near and unary_union([merged, *near]).covers(disk):
                    continue
            if best is None or ring < best[0]:
                best = (ring, name)
        if best is None:
            continue  # no pad around it on an outer layer (NPTH / inner-only)
        ring, name = best
        lo = hard_via if via else lo_pth
        if via and lo is not None and not _below(ring, lo) \
                and _below(ring, lo_via):
            band.append((ring, (h.x, h.y), name))
            continue
        if lo is not None and _below(ring, lo):
            what = "via" if via else "PTH pad"
            vios.append(checklib.violation(
                CHECK, "error", (h.x, h.y), name, None, [],
                f"{what} annular ring {ring:.4f} mm on {name} below JLC "
                f"minimum {lo} mm", SOURCE, kind="dfm_annular_ring",
                ring_mm=checklib.rnd(ring), min_mm=lo, hole=what,
                drill_mm=checklib.rnd(h.diameter)))
    _band_warning(vios, band, "dfm_annular_ring", "via rings", hard_via,
                  lo_via, unit="ring_mm")


RING_BAND_MM = 0.1   # a ring's copper is looked for this close to its hole
RING_GONE = 0.25   # of the ring drawn: less copper than this is no ring


def check_ring_missing(fab, bg, vios: list) -> None:
    """A part's plated hole that ships without its copper ring on an outer side.

    KiCad can leave out a pad's copper on the layers where nothing joins it
    (`remove_unused_layers`), the outer two as well unless the pad keeps its
    end layers. A pin of no net then sits in a bare sleeve: the solder has no
    ring to hold, and the sleeve pulls out with the pin. The board file still
    shows the pad's full size, so the ring is looked for in the gerbers.
    One finding per part. Vias aren't judged: nothing is soldered to them."""
    sides = [ln for ln in ("F.Cu", "B.Cu") if fab.copper(ln) is not None]
    copper = {}
    for ln in sides:
        polys = fab.copper(ln).components()
        copper[ln] = (polys, STRtree(polys) if polys else None)
    gone: dict[tuple, list] = defaultdict(list)
    for p in bg.pads_of():
        if p.drill is None or p.kind != "thru_hole" or p.castellated:
            continue
        # only at the hole's edge: a pour may fill in where the ring was
        ring = p.drill_poly.buffer(RING_BAND_MM).difference(
            p.drill_poly).intersection(p.poly)
        drawn = [ln for ln in sides if p.on(ln)]
        if ring.is_empty or ring.area < 1e-4 or not drawn:
            continue    # a pad no larger than its hole is check_holes' to judge
        bare = []
        for ln in drawn:
            polys, tree = copper[ln]
            there = 0.0 if tree is None else sum(
                polys[int(i)].intersection(ring).area for i in tree.query(ring))
            if there < RING_GONE * ring.area:
                bare.append(ln)
        if bare:
            gone[(p.ref, tuple(bare), len(bare) == len(drawn))].append(p)
    for (ref, bare, all_of_it), pads in sorted(gone.items()):
        nums = ", ".join(sorted({p.number for p in pads}))
        where = " or ".join(bare)
        vios.append(checklib.violation(
            CHECK, "error" if all_of_it else "warning", pads[0].center, bare[0],
            pads[0].net, [ref],
            f"{ref} pad {nums}: the plated hole ships with no copper ring on "
            f"{where}. " + (
                "The pin is soldered to the thin sleeve in the hole and to "
                "nothing else, so a pull on the part tears it out"
                if all_of_it else
                "On that side the solder has nothing to hold, so the joint is "
                "weaker")
            + ". The pad leaves out copper where nothing joins it "
            "(remove_unused_layers): let it keep its outer layers "
            "(keep_end_layers), or turn that off", SOURCE,
            kind="dfm_ring_missing", pads=sorted({p.number for p in pads}),
            layers=list(bare)))


def check_teardrops(pcb: Path, caps: dict, vios: list) -> dict:
    """Ring breakout vs teardrops, on the BOARD file (#480,
    lib/teardroplib.py): gerbers can't tell a teardrop zone from a pour.
    A via / PTH ring under the fab's absolute ring + drill wander
    (jlc_capabilities board: min_ring_abs_mm + drill_wander_mm, JLC 0.05 +
    0.075) with a track join that has no teardrop and no same-net pour is
    dfm_ring_breakout (warning; error where teardrops are required). On a
    board that requires them (a FLEX_* rule area, or constraints
    teardrops.required in the constraints.json beside the board) every such
    join is dfm_teardrop_missing (error)."""
    import teardroplib as tdl
    board_caps = caps.get("board") or {}
    wander = float(board_caps.get("drill_wander_mm", tdl.DRILL_WANDER_MM))
    abs_min = float(board_caps.get("min_ring_abs_mm", tdl.MIN_RING_ABS_MM))
    cfg = tdl.config(tdl.load_constraints(pcb.parent / "constraints.json"))
    board = tdl.read(pcb, cfg)
    req = tdl.required(cfg, board.flex)
    found = tdl.ring_findings(board, req=req, wander=wander, abs_min=abs_min)
    for f in found:
        vios.append(checklib.violation(
            CHECK, f["severity"], f["pos"], f["layers"][0], f["net"], [],
            f["msg"], SOURCE, kind=f["kind"], item=f["item"],
            ring_mm=f["ring_mm"], limit_mm=f["limit_mm"], layers=f["layers"]))
    holes = [it for it in board.items if it.kind != "smd"]
    return {"required": req, "flex_areas": board.flex,
            "drops": board.drop_count,
            "items_with_drops": sum(1 for it in holes if it.drops),
            "ring_limit_mm": round(abs_min + wander, 4),
            "below_limit": sum(1 for it in holes if it.ring_mm is not None
                               and it.ring_mm < abs_min + wander - 1e-9)}


# -------------------------------------------------------- silk / mask checks

def check_silk(fab, rules, vios: list, bg=None, pcb: Path | None = None
               ) -> None:
    shifts = None        # the board's whole-print shifts, read when asked for
    lo_w = rules.get("min_silk_width_mm")
    for side in ("F", "B"):
        lg = fab.silk(side)
        if lg is None:
            continue
        name = f"{side}.Silkscreen"
        if lo_w is not None:
            thin = [(ls, w) for ls, w in lg.trace_lines if w + 1e-9 < lo_w]
            if thin:
                narrowest = min(w for _, w in thin)
                vios.append(checklib.violation(
                    CHECK, "warning", _mid(thin[0][0]), name, None, [],
                    f"{len(thin)} silk strokes below JLC minimum width "
                    f"{lo_w} mm (narrowest {narrowest:.4f} mm) on {name}",
                    SOURCE, kind="dfm_silk_width",
                    width_mm=checklib.rnd(narrowest), min_mm=lo_w,
                    count=len(thin)))

        mask = fab.mask(side)
        if mask is None:
            continue
        openings = mask.union()
        silk = lg.union()
        if openings.is_empty or silk.is_empty:
            continue
        inter = silk.intersection(openings)
        if inter.is_empty:
            continue
        parts = list(inter.geoms) if inter.geom_type.startswith("Multi") \
            else [inter]
        over = []
        for part in parts:
            if part.area < MIN_SILK_OVERLAP_MM2:
                continue
            p = part.representative_point()
            pos, refs = (p.x, p.y), []
            if bg is not None:
                hit = _pad_at(bg, p.x, p.y, side)
                if hit is not None:
                    refs = [hit.ref]
                    pos = hit.center
            if part.area >= SILK_OVERLAP_ERROR_MM2:
                sev, note = "error", ""
            elif _shaved(part, lg):
                sev, note = "info", (" (sliver; the fab clips it and the "
                                     "line still prints)")
            else:
                sev, note = "warning", (" (sliver; the fab clips it, and it "
                                        "takes half the line's width or more)")
            over.append(checklib.violation(
                CHECK, sev, pos, name, None, refs,
                f"silkscreen printed over a solder-mask opening "
                f"({part.area:.4f} mm2) on {name}"
                + (f" - pad of {refs[0]}" if refs else "") + note,
                SOURCE, kind="dfm_silk_over_pad",
                overlap_mm2=checklib.rnd(part.area),
                at=[checklib.rnd(p.x), checklib.rnd(p.y)]))
        if pcb is not None and len(over) >= print_shift.MIN_PARTS:
            if shifts is None:
                shifts = print_shift.find(sexpdata.loads(
                    pcb.read_text(encoding="utf-8")))
            if side in shifts:
                over = _without_shift(over, side, shifts[side], silk, openings)
        vios.extend(over)


def _without_shift(over: list[dict], side: str, s: dict, silk, openings
                   ) -> list[dict]:
    """One finding for a print that is off as a whole (lib/print_shift.py),
    then the pieces that still lie over an opening with it moved back."""
    back = affinity.translate(silk, -s["dx"], -s["dy"]).intersection(openings)
    still = [g for g in getattr(back, "geoms", [back])
             if g.area >= MIN_SILK_OVERLAP_MM2]
    left = [v for v in over if any(
        g.distance(Point(v["at"])) <= print_shift.NEAR_MM for g in still)]
    if len(left) == len(over):
        return over      # the gerbers' print isn't the one that is off
    return [print_shift.finding(CHECK, SOURCE, side, s,
                                len(over) - len(left))] + left


def _shaved(part, lg) -> bool:
    """Is a sliver of silk thinner than half the thinnest stroke it is cut
    from? Ink with no stroke under it (a filled shape) is never `shaved`."""
    widths = [w for ls, w in lg.trace_lines
              if ls.distance(part) < w / 2.0 - 1e-6]
    return bool(widths) and part.buffer(-min(widths) / 4.0).is_empty


def _pad_at(bg, x: float, y: float, side: str):
    """The board pad whose copper covers (x, y) on that side, if any."""
    layer = "F.Cu" if side == "F" else "B.Cu"
    pt = Point(x, y)
    best = None
    for pad in bg.pads_of(layer=layer):
        try:
            poly = pad.poly
        except Exception:
            continue
        if poly.contains(pt) or poly.distance(pt) < 0.05:
            d = poly.distance(pt)
            if best is None or d < best[0]:
                best = (d, pad)
    return best[1] if best else None


def mask_dam_floor(rules, by_color: dict | None,
                   color: str | None) -> float | None:
    """The mask dam floor for a mask colour (#454): the row's figure, or
    the colour's if higher. JLC's capabilities page (read 2026-11-15):
    'Min. pad spacing: 0.10 mm (green, red, yellow, blue, purple) ... 0.13
    mm (black, white) 2oz: ... 0.20 mm (any color)'; the 2 oz figure is the
    2 oz rows' own. No colour or one the table doesn't name: green's."""
    lo = rules.get("min_solder_mask_dam_mm")
    if lo is None:
        return None
    by = {str(k).strip().lower(): float(v) for k, v in (by_color or {}).items()}
    return max(lo, by.get(str(color or "").strip().lower(), lo))


def check_mask_dam(fab, rules, vios: list, by_color: dict | None = None,
                   color: str | None = None) -> None:
    """by_color: the board section's solder_mask_dam_by_color_mm; color: the
    board's F.Mask colour (fabmaterial.board_stackup_facts)."""
    lo = mask_dam_floor(rules, by_color, color)
    if lo is None:
        return
    shade = {"mask_color": str(color).lower()} if color else {}
    for side in ("F", "B"):
        mask = fab.mask(side)
        if mask is None:
            continue
        comps = mask.components()
        thin = []
        for i, j in _pairs_within(comps, lo):
            d = comps[i].distance(comps[j])
            if EPS_TOUCH < d and _below(d, lo):
                thin.append((d, comps[i].centroid))
        if thin:
            d, c = min(thin, key=lambda t: t[0])
            vios.append(checklib.violation(
                CHECK, "warning", (c.x, c.y), f"{side}.Mask", None, [],
                f"{len(thin)} solder-mask dams below {lo} mm "
                f"(narrowest {d:.4f} mm) on {side}.Mask", SOURCE,
                kind="dfm_mask_dam", dam_mm=checklib.rnd(d), min_mm=lo,
                count=len(thin), **shade))


def check_pad_tented(fab, vios: list, bg=None) -> None:
    """A solder-PASTE aperture whose pad has no solder-mask opening: the pad
    is tented under mask, the stencil deposits paste ON the mask, and the
    part cannot be soldered (JLCDFM's 'pad covered by solder mask' class -
    previously only discoverable at P10's API audit / human browser step).

    Gating on paste flashes (stencil aperture = assembly intent) keeps tented
    vias, paste-less test points and fiducials out of scope by construction:
    they have no paste aperture. Registration slop is irrelevant - the test
    is intersection-empty, not a clearance."""
    for side in ("F", "B"):
        paste = fab.paste(side)
        mask = fab.mask(side)
        if paste is None or mask is None:
            continue
        openings = mask.union()
        # One aperture per connected component: KiCad's RoundRect macro
        # decomposes into several primitives per flash, and reporting each
        # would turn one tented pad into nine violations.
        for comp in paste.components():
            if not comp.intersection(openings).is_empty:
                continue
            pt = comp.representative_point()
            hit = _pad_at(bg, pt.x, pt.y, side) if bg is not None else None
            vios.append(checklib.violation(
                CHECK, "error", (pt.x, pt.y), f"{side}.Paste",
                hit.net if hit else None, [hit.ref] if hit else [],
                (f"{hit.ref} pad {hit.number}: " if hit else "")
                + f"solder-paste aperture ({comp.area:.4f} mm2) with no "
                f"solder-mask opening on {side} - pad is tented and cannot "
                f"be assembled", SOURCE, kind="dfm_pad_tented",
                paste_mm2=checklib.rnd(comp.area)))


def check_pad_covered(bg, fab, vios: list) -> str | None:
    """A pad that takes solder with none of its copper open in the mask, where
    check_pad_tented sees nothing because the pad has no paste.

    Through-hole: a lead's pad open on neither side is an error; open only on
    the side its part's body covers is a warning, the iron or the wave comes
    from the other side. SMD: a pad with no opening and no paste, on a part
    whose other pads are open, is a warning: its paste was taken off too.

    Left alone: holes, test points and fiducials by name, net ties, pads with
    no net, a pad whose number has another open pad on the part (a second
    land, a heatsink's vias), custom shapes (printed antennas) and a part with
    no open pad at all when it is all SMD (copper art).

    Returns why it judged nothing, or None. Openings that miss most of the
    board's pads are a package drawn from another origin, not a board of
    covered pads."""
    if fab.mask("F") is None and fab.mask("B") is None:
        return "pad_covered: no solder-mask layer in the package"
    import ledgerlib
    opened = {s: (fab.mask(s).union() if fab.mask(s) else Point().buffer(0))
              for s in ("F", "B")}
    pasted = {s: (fab.paste(s).union() if fab.paste(s) else Point().buffer(0))
              for s in ("F", "B")}
    layer = {"F": "F.Cu", "B": "B.Cu"}

    def bare(pad, side) -> bool:
        ring = pad.poly
        if pad.drill:
            ring = ring.difference(pad.drill_poly)
        return (pad.on(layer[side]) and not ring.is_empty and
                ring.intersection(opened[side]).area >= 0.05 * ring.area)

    pads = [p for p in bg.pads_of() if p.kind in ("smd", "thru_hole")]
    sides = {id(p): [s for s in ("F", "B") if bare(p, s)] for p in pads}
    if sum(1 for p in pads if sides[id(p)]) < 0.5 * len(pads):
        return ("pad_covered: over half of the board's pads have no mask "
                "opening on them, so the package may be drawn from another "
                "origin")
    by_ref: dict[str, list] = {}
    for p in pads:
        by_ref.setdefault(p.ref, []).append(p)
    leads = tht_solder.tht_pads(bg)
    back = {pl["ref"] for pl in bg.placements if pl["side"] == "back"}
    for ref, own in sorted(by_ref.items()):
        fp = bg.footprints.get(ref) or {}
        if (not ref or ledgerlib.NO_CODE_REF.match(ref)
                or "nettie" in str(fp.get("lib", "")).lower()):
            continue
        body, far = ("B", "F") if ref in back else ("F", "B")
        lead_ids = {id(p) for p in leads.get(ref, ())}
        for p in own:
            if not p.net or p.custom is not None:
                continue
            twin = [q for q in own if q is not p and q.number == p.number]
            if id(p) in lead_ids:
                if far in sides[id(p)]:
                    continue
                if sides[id(p)]:
                    sev, what = "warning", (
                        f"is open in the solder mask only on {layer[body]}, "
                        f"under its own part: the solder has to go in from "
                        f"{layer[far]}")
                else:
                    sev, what = "error", ("has solder mask over it on both "
                                          "sides, so its lead can't be "
                                          "soldered")
            elif p.kind == "smd":
                side = next((s for s in ("F", "B") if p.on(layer[s])), None)
                if (side is None or sides[id(p)]
                        or p.poly.intersects(pasted[side])
                        or any(sides[id(q)] for q in twin)
                        or not any(sides[id(q)] for q in own)):
                    continue
                sev, what = "warning", (
                    "has solder mask over it and no paste, and the part's "
                    "other pads are open: it can't be soldered")
            else:
                continue
            vios.append(checklib.violation(
                CHECK, sev, p.center, None, p.net, [ref],
                f"{ref} pad {p.number} ({p.net}) {what}", SOURCE,
                kind="dfm_pad_covered", pad=str(p.number)))
    return None


# ----------------------------------------------------------- CPL polarity

def _angle(cx, cy, x, y) -> float:
    return math.degrees(math.atan2(y - cy, x - cx)) % 360.0


# parts with two like ends, unless their footprint or text says otherwise
_LIKE_ENDS = re.compile(r"^(?:R|C|L|FB|F|FU)\d")
_CERAMIC_TH = re.compile(r"^C_(?:Disc|Rect)_")


def _works_either_way(ref: str, fps: dict) -> bool:
    """Whether a two-pad part does the same turned end for end: a resistor, a
    fuse, a bead, a capacitor on a chip or disc footprint that nothing calls
    polarised, and a coil on a board with no chip that needs its coil one way
    round (reference/polarized_inductors.yaml). Anything unclear is False."""
    import check_ratings
    import cpl_verify
    fp = fps.get(ref)
    if not fp or not _LIKE_ENDS.match(ref) or cpl_verify.is_polar(fp) \
            or sorted(p.number for p in fp.pads) != ["1", "2"]:
        return False
    if ref.startswith("L"):
        return not any(cpl_verify.one_way_row(f) for f in fps.values())
    if ref.startswith("C"):
        text = " ".join((fp.name, *map(str, fp.fields.values())))
        return not (check_ratings.POLCAP_TEXT_RE.search(text)
                    or check_ratings.POLCAP_FP_RE.search(fp.name)) and bool(
            engcalc.package_code(fp.name) or _CERAMIC_TH.match(fp.name))
    return True


def check_polarity(bg, netlist: dict, vios: list) -> dict:
    """Board pad->net vs schematic pin->net, PER PAD NUMBER.

    kicad's --schematic-parity compares net membership, so a polarized part
    rotated 180 deg with its pad nets swapped stays invisible to it (V9). Here
    a swap is a per-pad mismatch, and when the mismatched nets form a clean
    permutation of the expected ones the pad geometry yields the rotation the
    part is off by - which is what the CPL would ship. A resistor or another
    part that works either way round is no fault turned end for end: it is
    listed in refs_turned_harmless.
    """
    expected: dict[tuple[str, str], str] = {}
    for name, members in netlist.get("nets", {}).items():
        for m in members:
            expected[(m["ref"], str(m["pin"]))] = name

    by_ref: dict[str, list] = {}
    for pad in bg.pads_of():
        if pad.net is None:
            continue
        by_ref.setdefault(pad.ref, []).append(pad)

    checked = 0
    no_common: list[str] = []
    harmless: list[str] = []
    fps = None  # the board's footprints, read when a turned part needs them
    for ref, pads in sorted(by_ref.items()):
        want = {p: n for (r, p), n in expected.items() if r == ref}
        if not want:
            continue  # not an assembled part (mounting hole, board_only)
        got = {}
        for pad in pads:
            got.setdefault(pad.number, set()).add(pad.net)
        if not set(got) & set(want):
            no_common.append(ref)  # compared nothing: not a checked part
            continue
        checked += 1
        mism = [(num, sorted(nets)[0], want[num])
                for num, nets in sorted(got.items())
                if num in want and want[num] not in nets]
        if not mism:
            continue

        # Where does each expected net actually sit? A consistent non-identity
        # mapping = the part is rotated/mounted wrong, not miswired.
        pos = {}
        for pad in pads:
            pos.setdefault(pad.number, pad.center)
        cx = sum(p[0] for p in pos.values()) / len(pos)
        cy = sum(p[1] for p in pos.values()) / len(pos)
        deltas, permuted = [], True
        for num, _actual, wanted in mism:
            holder = [p for p in pads if p.net == wanted]
            if len(holder) != 1 or num not in pos:
                permuted = False
                break
            a = _angle(cx, cy, *pos[num])
            b = _angle(cx, cy, holder[0].center[0], holder[0].center[1])
            deltas.append((b - a) % 360.0)
        rot = None
        if permuted and deltas:
            spread = max(deltas) - min(deltas)
            if spread < 5.0 or spread > 355.0:
                rot = round(sum(deltas) / len(deltas), 1)

        detail = ", ".join(f"pad {n}: board '{a}' vs schematic '{w}'"
                           for n, a, w in mism)
        if rot is not None and len(mism) == 2 and abs(rot - 180.0) < 5.0:
            if fps is None:
                import cpl_verify
                fps = cpl_verify.board_footprints(bg.path)
            if _works_either_way(ref, fps):
                harmless.append(ref)
                continue
        if rot is not None:
            msg = (f"{ref} pad nets are rotated {rot:g} deg from the schematic "
                   f"- the part would be assembled backwards ({detail})")
            kind = "cpl_polarity"
        else:
            msg = f"{ref} pad nets disagree with the schematic ({detail})"
            kind = "pad_net_mismatch"
        vios.append(checklib.violation(
            CHECK, "error", (cx, cy), None, None, [ref], msg, SOURCE,
            kind=kind, rotation_delta_deg=rot,
            mismatches=[{"pad": n, "board": a, "schematic": w}
                        for n, a, w in mism]))
    in_netlist = {r for r, _p in expected}
    return {"refs_checked": checked, "refs_no_common_pads": no_common,
            "refs_turned_harmless": harmless,
            "refs_only_in_netlist": sorted(in_netlist - set(by_ref))}


# ------------------------------------------------------------ placement

def _shipped_file(fab_dir: Path | None, name: str) -> Path | None:
    """`name` in the fab dir (or its parent when --fab-dir is gerbers/)."""
    if fab_dir is None:
        return None
    for d in (fab_dir, fab_dir.parent):
        if (d / name).is_file():
            return d / name
    return None


def _placement_cache(cpl: Path, parts: Path | None, shipped: bool) -> Path:
    """The model cache: a shipped CPL's models where its pin keeps them
    (fab/easyeda), only if that dir is there - a shipped package checked in
    place (a bench fixture, a fab/ dir) is never written into - else the
    board's cache beside parts.json, else the shared one."""
    import cpl_verify
    if shipped:
        kept = Path(cpl).parent / "easyeda"
        if kept.is_dir():
            return kept
        return cpl_verify.default_cache(None)
    return cpl_verify.default_cache(parts)


def vendor_cpl(vid: str, cpl: Path | None,
               fab_dir: Path | None) -> Path | None:
    """The CPL `vendor.py package` wrote for this vendor: <dir>/<vid>/CPL.csv
    beside the shipped (JLC) CPL or in the fab dir (or its parent), or the
    --cpl itself when it sits in a <vid>/ dir. Never JLC's own CPL: its
    rotations are JLC's, not this vendor's (#1068)."""
    if cpl is not None and Path(cpl).parent.name == vid:
        return Path(cpl)
    dirs = [Path(cpl).parent] if cpl is not None else []
    if fab_dir is not None:
        dirs += [fab_dir, fab_dir.parent]
    for d in dirs:
        if (d / vid / "CPL.csv").is_file():
            return d / vid / "CPL.csv"
    return None


def check_placement(pcb: Path, cpl: Path, parts: Path | None,
                    visual: Path | None, cache: Path | None, fetch: bool,
                    vios: list, shipped: bool = False,
                    conv: dict | None = None) -> dict:
    """shipped: the CPL is the one a foreign board sent its assembler (no
    parts.json): its models are kept beside it (fab/easyeda) and a row the
    board gives no LCSC number is a part JLC did not place. conv: the
    assembler's rotation convention (cpl_verify.convention); not JLC's, the
    CPL is judged by it (verify_vendor) and the image pass, drawn the JLC
    way, is not read."""
    import cpl_verify
    if conv is not None and conv["rotation"] != "jlc":
        rep = cpl_verify.verify_vendor(
            pcb, cpl_verify.read_vendor_cpl(cpl) if conv["rotation"]
            else cpl_verify.read_placement(cpl)[1], conv)
        visual = None
    else:
        rep = cpl_verify.verify(
            pcb, cpl_verify.read_cpl(cpl), cpl_verify.lcsc_map(pcb, parts),
            cache or _placement_cache(cpl, parts, shipped),
            fetch=fetch, unsourced_placed=not shipped)
    vis = (json.loads(visual.read_text(encoding="utf-8"))
           if visual is not None else None)
    rows = cpl_verify.merge_visual(rep["parts"], vis)
    unfetched = [r for r in rows if r["verdict"] == "fetch_failed"]
    if unfetched:
        # One finding for the run, not one per part: the cause is the
        # network or EasyEDA's rate limit, and so is the remedy.
        import easyeda
        why = easyeda.rate_limited() or "; ".join(sorted(
            {r.get("fetch_error", "") for r in unfetched} - {""}))
        refs = [r["ref"] for r in unfetched]
        remedy = (f"run dfm once online (HWDE_EASYEDA_OFFLINE unset) to "
                  f"fill {rep['cache_dir']} and commit it" if not fetch
                  else f"rerun once EasyEDA answers (a rate limit clears in "
                       f"minutes) to fill {rep['cache_dir']}")
        vios.append(checklib.violation(
            CHECK, "error", None, None, None, refs,
            f"could not get the EasyEDA footprint model (the LCSC model "
            f"fetch of the CPL pin-1 check) for {len(refs)} part(s) "
            f"({why}), so their CPL rotation is unverified - not a pin-1 "
            f"result; {remedy}", SOURCE,
            kind="cpl_fetch_failed", reason=why,
            rate_limited=bool(easyeda.rate_limited())))
    if rep.get("bottom_preview"):
        refs = rep["bottom_preview"]["refs"]
        vios.append(checklib.violation(
            CHECK, "warning", None, None, None, refs,
            f"{len(refs)} bottom part(s): {rep['bottom_preview']['note']}",
            SOURCE, kind="cpl_bottom_preview"))
    if rep.get("footprint_basis"):
        refs = rep["footprint_basis"]["refs"]
        vios.append(checklib.violation(
            CHECK, "warning", None, None, None, refs,
            f"{len(refs)} ball grid part(s): {rep['footprint_basis']['note']}",
            SOURCE, kind="cpl_footprint_basis"))
    if rep.get("not_judged") and conv and conv["rotation"]:
        refs = rep["not_judged"]["refs"]
        vios.append(checklib.violation(
            CHECK, "warning", None, None, None, refs,
            f"{len(refs)} part(s): {rep['not_judged']['note']}",
            SOURCE, kind="cpl_not_judged", vendor=conv["vendor"]))
    if rep.get("pin_numbers_differ"):
        refs = rep["pin_numbers_differ"]["refs"]
        vios.append(checklib.violation(
            CHECK, "warning", None, None, None, refs,
            f"{len(refs)} part(s) ({', '.join(refs)}): "
            f"{rep['pin_numbers_differ']['note']}",
            SOURCE, kind="cpl_pin_map"))
    if rep.get("polarity_assumed"):
        refs = rep["polarity_assumed"]["refs"]
        vios.append(checklib.violation(
            CHECK, "warning", None, None, None, refs,
            f"{len(refs)} LED(s) ({', '.join(refs)}): "
            f"{rep['polarity_assumed']['note']}",
            SOURCE, kind="cpl_polarity_assumed"))
    if rep.get("coil_unchecked"):
        refs = rep["coil_unchecked"]["refs"]
        vios.append(checklib.violation(
            CHECK, "warning", None, None, None, refs,
            f"{len(refs)} coil(s) ({', '.join(refs)}): "
            f"{rep['coil_unchecked']['note']}",
            SOURCE, kind="cpl_coil_unchecked"))
    if rep.get("silk_mark_missing"):
        refs = rep["silk_mark_missing"]["refs"]
        vios.append(checklib.violation(
            CHECK, "warning", None, None, None, refs,
            f"{len(refs)} part(s): {rep['silk_mark_missing']['note']}",
            SOURCE, kind="cpl_no_silk_mark"))
    for r in rows:
        where = None
        if r.get("silk_mark") == "wrong":
            said = r.get("silk_why") or (
                f"the pin-1 silk mark at "
                f"{', '.join(f'({x:g}, {y:g})' for x, y in r['silk_off'])} sits "
                f"nearest a corner other than pin {r['silk_pin']}'s")
            vios.append(checklib.violation(
                CHECK, "error", where, None, None, [r["ref"]],
                f"{r['ref']}: {said}. JLC places "
                f"by the silkscreen when it disagrees with the CPL, so this "
                f"part would go on turned: fix the footprint's mark",
                SOURCE, kind="cpl_silk_mark", pin=r["silk_pin"],
                marks=r["silk_off"]))
        if r["verdict"] == "fetch_failed":
            pass
        elif r["verdict"] in cpl_verify.FAIL_VERDICTS:
            kind = ("cpl_no_model" if r["verdict"] in ("no_model", "no_fit")
                    else "cpl_offset" if r["verdict"] == "wrong_offset"
                    else "cpl_position" if r["verdict"] in ("wrong_side",
                                                            "wrong_position")
                    else "cpl_rotation")
            vios.append(checklib.violation(
                CHECK, "error", where, None, None, [r["ref"]],
                f"{r['ref']} {r['verdict']}: {r.get('why', '')}", SOURCE,
                kind=kind, verdict=r["verdict"], lcsc=r.get("lcsc"),
                cpl_rot=r.get("cpl_rot"), expected_rot=r.get("expected_rot")))
        elif r.get("offset_mm", 0) > r.get("offset_limit_mm", cpl_verify.OFFSET_WARN_MM):
            vios.append(checklib.violation(
                CHECK, "warning", where, None, None, [r["ref"]],
                f"{r['ref']}: the LCSC model's pad centre sits "
                f"{r['offset_mm']} mm from the board's at the CPL position",
                SOURCE, kind="cpl_offset", offset_mm=r["offset_mm"]))
        if r["agreement"] in ("disagree", "missing", "unclear"):
            sev = "warning" if r["agreement"] == "unclear" else "error"
            vios.append(checklib.violation(
                CHECK, sev, where, None, None, [r["ref"]],
                f"{r['ref']}: script says {r['verdict']}, image pass says "
                f"{r['visual'] or 'nothing'} ({r['agreement']})", SOURCE,
                kind="cpl_visual_disagree", agreement=r["agreement"]))
    return {"cpl": str(cpl), "visual": str(visual) if visual else None,
            "vendor": rep.get("vendor") or "jlcpcb",
            "basis": rep.get("basis") or "jlc",
            "status": rep["status"],
            "not_judged": (rep.get("not_judged") or {}).get("refs", []),
            "n_checked": rep["n_checked"], "failed": rep["failed"],
            "fetch_failed": [r["ref"] for r in unfetched],
            "rate_limited": rep.get("rate_limited"),
            "parts": [{k: r.get(k) for k in
                       ("ref", "lcsc", "verdict", "basis", "board_rot",
                        "cpl_rot", "expected_rot", "offset_mm", "why",
                        "fetch_error", "silk_mark",
                        "visual", "agreement")} for r in rows]}


# ------------------------------------------------------------ release gate

def check_outline(fab, vios: list) -> None:
    """An Edge.Cuts file that does not polygonize (open contour) silently
    yields an EMPTY outline, and both edge-distance checks early-return on
    it - so an unclosable outline used to disable copper-to-edge AND
    hole-to-edge without a trace. Make the silence an error."""
    if fab.edge_file is not None and fab.outline.is_empty:
        vios.append(checklib.violation(
            CHECK, "error", None, "Edge.Cuts", None, [],
            "Edge.Cuts present but does not form a closed outline - "
            "copper/hole edge-distance checks cannot run",
            SOURCE, kind="dfm_open_outline"))


def _shipped_designators(fab_dir: Path) -> dict[str, set[str]]:
    """{'BOM.csv': {refs}, 'CPL.csv': {refs}} for the files actually in the
    package (as opposed to the ones this run would generate)."""
    out: dict[str, set[str]] = {}
    for fname in ("BOM.csv", "CPL.csv"):
        path = fab_dir / fname
        if not path.is_file():
            continue
        refs: set[str] = set()
        try:
            with path.open(newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    cell = (row.get("Designator") or "")
                    refs |= {d.strip() for d in cell.split(",") if d.strip()}
        except (OSError, csv.Error):
            continue
        out[fname] = refs
    return out


def check_release(fab, expected_cu: list[str], vios: list,
                  parts_report: dict | None, fab_dir: Path | None = None) -> dict:
    """Fab-release completeness (SPEC P8 table): every layer present, drill
    valid, BOM complete, and the shipped population equal to the declared one.

    `expected_cu` is the BOARD's declared copper layer set (fab_export.
    copper_layers, pure text scan) - never derived from the files being
    audited. Counting the package's own files was circular: a 4-layer export
    that dropped both inner gerbers read as a valid 2-layer package, no
    missing-layer error, and the 2-layer capability table applied."""
    facts = {}
    missing = []
    have = set(fab.copper_files)
    want_cu = set(expected_cu)
    for lyr in sorted(want_cu - have):
        missing.append(lyr)
    for side in ("F", "B"):
        if side not in fab.mask_files:
            missing.append(f"{side}.Mask")
        if side not in fab.silk_files:
            missing.append(f"{side}.Silkscreen")
    if fab.edge_file is None:
        missing.append("Edge.Cuts")
    if missing:
        msg = f"fab package is missing layer(s): {', '.join(missing)}"
        cu_missing = sorted(want_cu - have)
        if cu_missing:
            # Name both sets so a deliberately curated --layers export can be
            # recognized (and waived) by a human instead of guessed at.
            msg += (f" - board declares copper [{', '.join(expected_cu)}], "
                    f"package has [{', '.join(sorted(have))}]")
        vios.append(checklib.violation(
            CHECK, "error", None, None, None, [], msg,
            SOURCE, kind="dfm_missing_layer", layers=missing,
            expected_copper=list(expected_cu), found_copper=sorted(have)))
    facts["layers_present"] = sorted(have) + \
        [f"{s}.Mask" for s in sorted(fab.mask_files)] + \
        [f"{s}.Silkscreen" for s in sorted(fab.silk_files)]

    if not fab.drill_files:
        vios.append(checklib.violation(
            CHECK, "error", None, None, None, [],
            "fab package has no drill file", SOURCE, kind="dfm_no_drill"))
    facts["n_holes"] = len(fab.holes)

    if parts_report is not None:
        # Class-aware (U3/codex H1): a machine-placed part nobody can BUY is an
        # ERROR. A machine-placed part that is sourced but not from LCSC is a
        # WARNING - JLC cannot fit it, which only bites on a PCBA build (a
        # hand-built board legitimately buys from DigiKey). An off-board,
        # hand-installed, customer-supplied or DNP part needs no number at all:
        # recorded, not reported.
        missing_lcsc = parts_report.get("missing_lcsc") or []
        unsourced = parts_report.get("unsourced") or missing_lcsc
        off_lcsc = parts_report.get("off_lcsc") or []
        facts["missing_lcsc"] = missing_lcsc
        facts["unsourced"] = unsourced
        facts["off_lcsc"] = off_lcsc
        facts["missing_lcsc_unplaced"] = \
            parts_report.get("missing_lcsc_unplaced") or []
        facts["assembly_class_counts"] = parts_report.get("class_counts") or {}
        facts["not_placed"] = parts_report.get("not_placed") or []
        if unsourced:
            vios.append(checklib.violation(
                CHECK, "error", None, None, None, sorted(unsourced),
                f"{len(unsourced)} machine-placed part(s) have no LCSC number "
                f"and no distributor line in the BOM", SOURCE,
                kind="dfm_bom_incomplete", refs_missing=sorted(unsourced)))
        if off_lcsc:
            vios.append(checklib.violation(
                CHECK, "warning", None, None, None, sorted(off_lcsc),
                f"{len(off_lcsc)} machine-placed part(s) are sourced off LCSC "
                f"- JLC cannot fit them; supply them, substitute an LCSC part "
                f"or reclassify as hand_install", SOURCE,
                kind="dfm_bom_off_lcsc", refs_off_lcsc=sorted(off_lcsc)))
        for kind in ("unplaced_smt", "qty_mismatch"):
            for item in parts_report.get(kind) or []:
                refs = [item] if isinstance(item, str) else item.get("refs", [])
                vios.append(checklib.violation(
                    CHECK, "error", None, None, None, sorted(refs),
                    (f"{item} is classed for assembly (smt_placed/tht) "
                     f"but has no placement"
                     if kind == "unplaced_smt" else
                     f"{item.get('lcsc') or item.get('mpn')}: parts.json "
                     f"declares {item.get('declared_populated')} populated, "
                     f"the assembly classes give "
                     f"{item.get('derived_populated')}"),
                    SOURCE, kind=f"dfm_assembly_{kind}"))

        # C9: the shipped package must not tell the assembler to fit a part the
        # declared variant leaves out. rf-de-20m's nine DNP sites are the
        # known-answer - three of them undo the ZVS fix if populated.
        unplaced = {e["ref"] for e in (parts_report.get("not_placed") or [])}
        if unplaced and fab_dir is not None:
            for fname, refs in _shipped_designators(Path(fab_dir)).items():
                leaked = sorted(refs & unplaced)
                if leaked:
                    vios.append(checklib.violation(
                        CHECK, "error", None, None, None, leaked,
                        f"shipped {fname} lists {len(leaked)} part(s) the "
                        f"assembly classes exclude from placement: "
                        f"{', '.join(leaked)}", SOURCE,
                        kind="dfm_unplaced_in_package", file=fname))
    return facts


def check_via_fill_note(pcb: Path, fab_dir: Path, vios: list) -> dict:
    """The gerber job file has no via-fill field, so a board that asks for
    filled/capped vias, or lands vias in SMD pads, needs a note in the shipped
    package naming the via process (fab_export writes VIA-FILL.md) (#684).
    Missing note: error when the board requests filling/capping, else warning
    (unfilled via-in-pad: paste drains, check_wicking has the detail)."""
    import fab_export
    f = fab_export.via_fill_facts(pcb)
    facts = {"via_fill": {"filled_vias": f["filled_vias"],
                          "in_pad": fab_export.count_vias(f["in_pad"])}}
    if not f["filled_vias"] and not f["in_pad"]:
        return facts
    fab_dir = Path(fab_dir)
    notes = [fab_dir / "VIA-FILL.md", fab_dir / "ORDER-NOTES.md",
             fab_dir.parent / "fab" / "VIA-FILL.md"]
    ok = any(n.is_file() and re.search(r"fill|epoxy|plug|cap",
                                       n.read_text(errors="replace"), re.I)
             for n in notes)
    facts["via_fill"]["note_found"] = ok
    if not ok:
        what = (f"{f['filled_vias']} via(s) ask for filling/capping"
                if f["filled_vias"] else "")
        if f["in_pad"]:
            what += (" and " if what else "") + \
                f"{fab_export.count_vias(f['in_pad'])} via(s) sit inside SMD pads"
        vios.append(checklib.violation(
            CHECK, "error" if f["filled_vias"] else "warning",
            None, None, None, sorted({e["ref"] for e in f["in_pad"]}),
            f"{what}, but the fab package has no via-fill order note "
            f"(fab/VIA-FILL.md or ORDER-NOTES.md naming the via process): "
            f"the gerber job carries no via-fill field, so the request is "
            f"lost at order time", SOURCE, kind="dfm_via_fill_note_missing",
            filled_vias=f["filled_vias"],
            in_pad=fab_export.count_vias(f["in_pad"])))
    return facts


# ------------------------------------------------------------- netlist

def _shipped_netlist(gdir: Path) -> Path | None:
    for d in (gdir, gdir.parent):
        hits = sorted(p for p in d.glob("*") if p.is_file()
                      and p.suffix.lower() in (".ipc", ".d356"))
        if hits:
            return hits[0]
    return None


def check_netlist(fab, pcb: Path, bg, gdir: Path, tmp: Path,
                  vios: list) -> tuple[dict, str | None]:
    """Netlist compare (Valor/CAM350, a fab's E-test): the shipped copper's
    connectivity against the IPC-D-356 netlist, the package's own when it
    ships one, else kicad-cli's from the board. -> (facts, skip reason)."""
    import ipcd356
    src = _shipped_netlist(gdir)
    origin = "package"
    rename_error = tie_error = None
    if src is None:
        origin = "board"
        try:
            import fab_export
            import kc
            src = tmp / f"{pcb.stem}.ipc"
            res = fab_export.export_ipc_absolute(kc.resolve_cli(), pcb, src,
                                                 gdir, bg)
            if res.get("status") != "pass":
                return {}, ("kicad-cli ipcd356 export failed: "
                            f"{res.get('stderr_tail')}")
            rename_error = res.get("jumper_rename_error")
            tie_error = res.get("tie_rename_error")
        except Exception as exc:  # noqa: BLE001 (no kicad-cli = coverage hole)
            return {}, f"no IPC-D-356 netlist ({type(exc).__name__}: {exc})"
    try:
        d356 = ipcd356.parse(src.read_text(encoding="utf-8", errors="replace"))
    except ipcd356.D356Error as exc:
        return {}, f"IPC-D-356 netlist unreadable: {exc}"
    clashes = ipcd356.resolve(d356, bg)
    pcb_text = pcb.read_text(encoding="utf-8", errors="replace")
    ties = ipcd356.net_tie_classes(pcb_text, bg)
    res = ipcd356.compare(fab, d356, ties, ipcd356.jumper_groups(pcb_text),
                          ipcd356.net_tie_refs(pcb_text))
    # One name for the nets a tie's copper joins is what the tester needs
    # (fab_export's name_net_ties), not a clash.
    clashes = [c for c in clashes if not any(
        set(c["board_nets"]) <= set(j["nets"]) and c["d356_net"] in j["d356_names"]
        for j in res["tie_joins"])]
    for c in clashes:
        vios.append(checklib.violation(
            CHECK, "warning", None, None, None, [],
            f"IPC-D-356 net name {c['d356_net']!r} stands for "
            f"{len(c['board_nets'])} board nets ({', '.join(c['board_nets'])})"
            " - kicad-cli keeps the last 14 characters, so a tester reads "
            "them as one net and fails a good board; rename the nets",
            SOURCE, kind="dfm_netlist_name_clash", **c))
    for sh in res["shorts"]:
        x, y = sh["at"]
        near = " / ".join(f"{p['ref']}-{p['pin']}".rstrip("-")
                          for p in sh["near"])
        vios.append(checklib.violation(
            CHECK, "error", (x, y), sh["island"]["layer"], None,
            sorted({p["ref"] for p in sh["near"]} - {"VIA"}),
            f"short in the shipped copper: nets {', '.join(sh['nets'])} are "
            f"one conductor (nearest test points {near})"
            + (" - the IPC-D-356 names these islands apart (jumper pads), "
               "but the copper joins them: re-export the netlist with the "
               "gerbers, or fix the copper" if sh.get("jumper") else "")
            + (_tie_short_note(sh, tie_error) if sh.get("tie") else ""),
            SOURCE,
            kind="dfm_net_short", nets=sh["nets"], points=sh["points"],
            island=sh["island"], tie=bool(sh.get("tie"))))
    for op in res["opens"]:
        x, y = op["at"]
        if "no_copper" in op:
            tp = op["no_copper"]
            msg = (f"open in the shipped copper: net {op['net']} test point "
                   f"{tp['ref']}-{tp['pin']} lands on no copper")
            refs = [tp["ref"]]
        else:
            msg = (f"open in the shipped copper: net {op['net']} is "
                   f"{op['n_fragments']} pieces "
                   f"({'; '.join(', '.join(f[:4]) for f in op['fragments'][:4])})")
            if op.get("jumper"):
                msg = (f"net {op['net']} is {op['n_fragments']} copper islands "
                       "joined only inside a part (jumper pads), but the "
                       "IPC-D-356 netlist does not name each island apart "
                       f"({', '.join(op['shared_names'])}): a bare-board "
                       "tester reads that as an open and fails a good board. "
                       "Re-export with fab_export, which names each island "
                       "apart ("
                       f"{'; '.join(', '.join(f[:4]) for f in op['fragments'][:4])})")
                if rename_error:
                    msg += (" - here the island naming itself failed "
                            f"({rename_error}): fix that first")
            refs = sorted({lbl.split("-")[0] for f in op["fragments"]
                           for lbl in f} - {"VIA"})
        vios.append(checklib.violation(
            CHECK, "error", (x, y), None, op["net"], refs, msg, SOURCE,
            kind="dfm_net_open", fragments=op["fragments"],
            jumper=bool(op.get("jumper"))))
    for to in res["tie_opens"]:
        x, y = to["at"]
        near = " / ".join(f"{p['ref']}-{p['pin']}".rstrip("-")
                          for p in to["near"])
        vios.append(checklib.violation(
            CHECK, "error", (x, y), None, None,
            sorted({p["ref"] for p in to["near"]} - {"VIA"}),
            f"net tie open in the shipped copper: the board ties nets "
            f"{', '.join(to['nets'])} (net_tie_pad_groups), but the "
            f"package's copper leaves them in {len(to['groups'])} pieces "
            f"({'; '.join(', '.join(g) for g in to['groups'])}; nearest test "
            f"points {near}). The IPC-D-356 names these nets apart, so a "
            "bare-board tester can't see it: re-export the package from the "
            "board, and if check_net_tie fails, put the bridge back first",
            SOURCE, kind="dfm_net_tie_open", nets=to["nets"],
            groups=to["groups"]))
    return {"netlist": {
        "source": origin, "file": src.name, "test_points": res["n_points"],
        "nets": res["n_nets"], "plated_holes": res["n_plated_holes"],
        "islands": res["n_islands"], "shorts": len(res["shorts"]),
        "opens": len(res["opens"]), "name_clashes": len(clashes),
        "jumper_splits": len(res["jumper_splits"]),
        "net_ties": len(res["tie_joins"]),
        "net_tie_opens": len(res["tie_opens"])}}, None


def _tie_short_note(sh: dict, tie_error: str | None) -> str:
    names = ", ".join(sh.get("d356_names") or ())
    if not sh.get("mergeable", True):
        return (f" - a net tie joins these nets, but the IPC-D-356 names them "
                f"apart ({names}) and one of those names also stands for a "
                "net outside the tie (kicad-cli keeps the last 14 "
                "characters): rename the nets, then re-export")
    note = (f" - a net tie joins these nets on purpose, but the IPC-D-356 "
            f"names them apart ({names}), so a bare-board tester fails a good "
            "board: re-export with fab_export, which gives each tie one name")
    if tie_error:
        note += f" - here the naming itself failed ({tie_error}): fix that first"
    return note


# ------------------------------------------------------------------ driver

# Coverage families (U2, codex C7) -> the violation kinds they emit. A family
# that never ran lands in coverage.skipped_error; --strict turns any such
# hole into status "error" (the carrier's P9 "dfm pass with edge checks
# silently skipped" must read as a refusal, not a pass).
DFM_FAMILIES = {
    "copper": ("dfm_trace_width", "dfm_clearance"),
    "copper_to_edge": ("dfm_copper_to_edge",),
    "zone_fill": ("dfm_stale_zone_fill",),
    "drill": ("dfm_hole_size", "dfm_hole_to_hole", "dfm_annular_ring",
              "dfm_ring_missing",
              "dfm_hole_to_inner_copper", "dfm_hole_to_track",
              "dfm_slot_size", "dfm_cutout_width", "dfm_hole_to_slot"),
    "hole_to_edge": ("dfm_hole_to_edge",),
    "silk": ("dfm_silk_width", "dfm_silk_over_pad", print_shift.KIND,
             "dfm_mask_dam",
             "dfm_pad_tented", "dfm_pad_covered"),
    "polarity": ("cpl_polarity",),
    "placement": ("cpl_rotation", "cpl_no_model", "cpl_fetch_failed",
                  "cpl_offset", "cpl_bottom_preview", "cpl_footprint_basis",
                  "cpl_coil_unchecked", "cpl_silk_mark", "cpl_no_silk_mark",
                  "both_sides_needs_panel", "standard_only_needs_panel"),
    "placement_visual": ("cpl_visual_disagree",),
    "bom": ("dfm_bom_incomplete", "dfm_assembly_unplaced_smt",
            "dfm_assembly_qty_mismatch", "dfm_unplaced_in_package"),
    "release": ("dfm_open_outline", "dfm_missing_layer", "dfm_no_drill"),
    "castellation": castellation.KINDS + ("castellated_rules_unknown",),
    "netlist": ("dfm_net_short", "dfm_net_open", "dfm_net_tie_open",
                "dfm_netlist_name_clash"),
    "teardrop": ("dfm_ring_breakout", "dfm_teardrop_missing"),
    "tombstone": (check_tombstone.KIND, check_tombstone.KIND_TRACES),
    "iron_room": check_iron_room.KINDS,
    "dead_island": (dead_island.KIND,),
    "tht_solder": tht_solder.KINDS,
    "pour_edge": (pour_edge.KIND,),
    "class_fit": (class_fit.KIND,),
    "parity": (export_parity.KIND,),
    "acid_trap": (acid_trap.KIND,),
    "board_shape": board_shape.KINDS,
    "board_notes": board_notes.KINDS,
    "pad_chain": pad_chain.KINDS,
    "pin_rows": pin_rows.KINDS,
    "plot_settings": plot_settings.KINDS + file_settings.KINDS,
    "wide_track": (wide_track.KIND,),
    "thin_join": (thin_join.KIND,),
    "hatched_plane": (hatched_plane.KIND,),
    "panel": (panel_lint.KIND,),
}


def _add(vios: list, facts: dict, found: tuple[list, dict]) -> None:
    """Take in one lib's (violations, facts), keeping what the ones before it
    couldn't judge."""
    more, new = found
    vios.extend(more)
    notes = list(facts.get("not_judged") or []) + new.pop("not_judged", [])
    facts.update(new)
    if notes:
        facts["not_judged"] = notes


def _resolve_netlist(pcb: Path, schematic: Path | None,
                     netlist: Path | None, tmp: Path):
    """-> (parsed netlist dict | None, reason-if-skipped)."""
    import netlist_audit
    if netlist is not None:
        return netlist_audit.parse_netlist(netlist), None
    sch = schematic
    if sch is None:
        cand = pcb.with_suffix(".kicad_sch")
        sch = cand if cand.exists() else None
    if sch is None:
        return None, "no schematic or netlist available"
    import kc
    out = tmp / "polarity.net"
    res = kc.export_netlist(kc.resolve_cli(), Path(sch), out)
    if res.get("status") != "pass":
        return None, f"netlist export failed: {res.get('stderr') or ''}"[:200]
    return netlist_audit.parse_netlist(out), None


def run(pcb: Path, fab_dir: Path | None = None, copper_oz: float | None = None,
        capabilities: Path | None = None, schematic: Path | None = None,
        netlist: Path | None = None, polarity: bool = True,
        parts: Path | None = None, skip: tuple[str, ...] = (),
        strict: bool = False, cpl: Path | None = None,
        visual: Path | None = None, easyeda_cache: Path | None = None,
        fetch_models: bool | None = None,
        vendor: str | None = None) -> dict:
    if not pcb.exists():
        raise CheckError(f"board not found: {pcb}")
    fab_name = "JLC"
    if vendor:
        # a vendor profile (reference/vendors/<id>.yaml, docs/vendors.md):
        # its minimums replace JLC's; --capabilities still wins if both given
        import vendors
        try:
            prof = vendors.load(vendor)
        except vendors.VendorError as exc:
            raise CheckError(str(exc)) from exc
        capabilities = capabilities or Path(prof["capabilities_file"])
        if vendor != vendors.DEFAULT:
            fab_name = prof["meta"].get("name") or vendor
    caps = load_capabilities(capabilities or CAPABILITIES)
    if copper_oz is None:
        oz, oz_source = derive_copper_oz(pcb)
    else:
        oz, oz_source = float(copper_oz), "cli"
    stackup_oz = None  # a stackup weight the table has no rules for

    # The BOARD's declared copper set (pure text scan) is the truth the
    # package is audited AGAINST - both for completeness and for the
    # capability key. Never count the files being checked.
    import fab_export
    expected_cu = fab_export.copper_layers(pcb)
    n_layers = len(expected_cu)

    with tempfile.TemporaryDirectory(prefix="aiee_dfm_") as td:
        tmp = Path(td)
        if fab_dir is None:
            # A scratch package to audit, not a release: the gates that want
            # this board fresh are the ones running this check.
            man = fab_export.run(pcb, tmp / "fab", make_zip=False, allow_stale=True)
            gdir = Path(man["gerber_dir"])
        else:
            gdir = Path(fab_dir)
            if (gdir / "gerbers").is_dir():
                gdir = gdir / "gerbers"
        fab = gerblib.open_fab(gdir)
        if not fab.copper_files:
            raise CheckError(f"no copper gerbers found in {gdir}")
        # The laminate, from the board's own stackup block: a Rogers board
        # is checked against JLC's high-frequency floors, and a material
        # JLC doesn't build (RO4003C, a Rogers + FR-4 hybrid) is an error
        # here, at the package, not at the quote page.
        vios: list = []
        material = fabmaterial.board_family(pcb)
        mat_refusal = fabmaterial.not_offered(material)
        if mat_refusal:
            vios.append(checklib.violation(
                CHECK, "error", None, None, None, [],
                f"board laminate {material}: {mat_refusal}", SOURCE,
                kind="dfm_material_not_offered", material=material))
            rules_material = fabmaterial.FR4
        else:
            rules_material = material
        if oz_source == "stackup" and rule_key(
                n_layers, oz, rules_material) not in caps["design_rules"]:
            # unknown key: today's behavior, but the report says why (#892)
            stackup_oz, oz, oz_source = oz, 1.0, "default"
        key, rules = pick_rules(caps, n_layers, oz, rules_material)

        bg = geom.load_board(pcb)
        facts: dict = {}
        # a board on an HDI build goes down JLC's HDI line (#477): its own
        # floors, which check_vias already holds each via span to
        build, hdi_stack = None, {}
        if caps.get("hdi"):
            build = hdilib.board_build(bg)[0]
        if build:
            rules = hdi_rules(rules, caps["hdi"])
            for v in bg.vias_of():
                if v.kind != "through":
                    hdi_stack.setdefault((round(v.at[0], 3), round(v.at[1], 3)),
                                         {})[round(v.drill, 3)] = set(v.layers)
            facts["hdi_build"] = build
        if not mat_refusal and material != fabmaterial.FR4:
            # what the material's product allows, from the board alone
            # (finish/colour/thickness are order options: order_submit)
            spec = {"layers": n_layers, "copper_weight_oz": oz}
            if bg.outline is not None and not bg.outline.is_empty:
                x0, y0, x1, y1 = bg.outline.bounds
                spec.update(width_mm=x1 - x0, height_mm=y1 - y0)
            for msg in fabmaterial.order_problems(material, spec):
                vios.append(checklib.violation(
                    CHECK, "error", None, None, None, [], msg, SOURCE,
                    kind="dfm_material_option", material=material))
        cast = castellation.holes(bg)

        check_outline(fab, vios)
        if "copper" not in skip:
            check_trace_width(fab, rules, vios)
            check_pour_width(fab, rules, vios)
            check_clearance(fab, rules, vios)
            check_copper_to_edge(fab, rules, vios,
                                 castellation.edge_copper(bg))
            name_gaps(bg, vios)
        zone_fill_skipped = None
        if "zone_fill" not in skip:
            zone_fill_skipped = check_zone_fill(bg, vios)
        if "drill" not in skip:
            check_holes(fab, rules, vios, cast, bg=bg, spans=hdi_stack,
                        cast_hh=(caps.get("castellated") or {}).get(
                            "min_hole_to_hole_mm"),
                        cast_abs=(caps.get("castellated") or {}).get(
                            "abs_min_hole_to_hole_mm"))
            check_annular_ring(fab, rules, vios, cast, bg=bg, spans=hdi_stack)
            check_ring_missing(fab, bg, vios)
            check_via_sizes(rules, vios, bg)
            check_slots(fab, rules, vios)
            check_cutouts(fab, rules, vios)
            check_hole_to_slot(fab, rules, vios, cast, bg=bg, spans=hdi_stack)
        if "teardrop" not in skip:
            facts["teardrop"] = check_teardrops(pcb, caps, vios)
        if "tombstone" not in skip:
            tvios, tfacts = check_tombstone.check(bg, CHECK, SOURCE)
            vios.extend(tvios)
            facts.update(tfacts)
        if "dead_island" not in skip:
            dvios, dfacts = dead_island.check(bg)
            vios.extend(dvios)
            facts.update(dfacts)
        if "pour_edge" not in skip:
            _add(vios, facts, pour_edge.check(
                bg, _floors(rules, "min_copper_to_edge_mm")[1] or 0.0))
        if "class_fit" not in skip:
            _add(vios, facts, class_fit.check(bg, pcb))
        if "parity" not in skip:
            _add(vios, facts, export_parity.check(bg, fab))
        if "acid_trap" not in skip:
            _add(vios, facts, acid_trap.check(
                bg, fab, _floors(rules, "min_trace_width_mm")[0] or 0.0,
                (fabfloors.outer_clearance(rules),
                 float(rules["min_clearance_mm"]))))
        if "board_shape" not in skip:
            _add(vios, facts, board_shape.check(
                bg, fab.outline, fab.holes, caps.get("board_shape"), pcb,
                fab_name, pieces=fab.outline_pieces, lines=fab.outline_lines))
        if "board_notes" not in skip:
            _add(vios, facts, board_notes.check(bg, pcb))
        if "pad_chain" not in skip:
            more, seen = pad_chain.check(bg)
            _add(vios, facts, (more, {"not_judged": seen["not_judged"],
                                      "supply_through_pad_thin": seen["thin"]}))
        if "pin_rows" not in skip:
            _add(vios, facts, pin_rows.check(pcb))
        if "plot_settings" not in skip:
            _add(vios, facts, plot_settings.check(pcb))
            _add(vios, facts, file_settings.check(pcb, bg))
        if "wide_track" not in skip:
            _add(vios, facts, wide_track.check(bg))
        if "thin_join" not in skip:
            _add(vios, facts, thin_join.check(
                bg, _floors(rules, "min_trace_width_mm")[0] or 0.0))
        if "hatched_plane" not in skip:
            _add(vios, facts, hatched_plane.check(bg))
        if "castellation" not in skip and "castellated" not in caps:
            # a vendor that publishes no castellation rules: nothing to
            # measure against, so a castellated board can't pass there
            if cast:
                vios.append(checklib.violation(
                    CHECK, "error", None, None, None,
                    sorted(castellation.refs(pcb)),
                    f"the board has castellated pads and {fab_name} "
                    "publishes no castellation rules: ask them, or pick a "
                    "fab that does", SOURCE,
                    kind="castellated_rules_unknown"))
        elif "castellation" not in skip:
            cvios, cfacts = castellation.check(
                bg, castellation.load_rules(capabilities or CAPABILITIES),
                bg.stackup.total_thickness or None)
            vios.extend(cvios)
            facts.update(cfacts)
        if "silk" not in skip:
            check_silk(fab, rules, vios, bg=bg, pcb=pcb)
            mask_color = fabmaterial.board_stackup_facts(pcb)["mask_color"]
            facts["mask_color"] = mask_color
            check_mask_dam(fab, rules, vios,
                           (caps.get("board") or {}).get(
                               "solder_mask_dam_by_color_mm"), mask_color)
            check_pad_tented(fab, vios, bg)
            why = check_pad_covered(bg, fab, vios)
            if why:
                facts.setdefault("not_judged", []).append(why)

        netlist_skipped = None
        if "netlist" in skip:
            netlist_skipped = "skipped via --skip"
        else:
            nfacts, netlist_skipped = check_netlist(fab, pcb, bg, gdir, tmp,
                                                    vios)
            facts.update(nfacts)

        parts_report = None
        if parts is not None:
            import bom_cpl
            parts_report = bom_cpl.run(pcb, tmp / "bom", parts_json=parts,
                                       stock=False)
        facts.update(check_release(fab, expected_cu, vios, parts_report,
                                   fab_dir=Path(fab_dir) if fab_dir else None))
        if fab_dir is not None:
            facts.update(check_via_fill_note(pcb, Path(fab_dir), vios))

        fd = Path(fab_dir) if fab_dir else None
        shipped_cpl = cpl or _shipped_file(fd, "CPL.csv")
        # A foreign board has no parts.json but its pin keeps the CPL it
        # shipped with that CPL's models beside it (pinned oasis-v0-2/fab/
        # CPL.csv + fab/easyeda): its LCSC numbers then come off the board.
        # A CPL with no models kept beside it and no parts.json (our own fab
        # package checked alone) is left as before: its verdicts would hang
        # on whatever models this machine happens to have cached.
        foreign = (parts_report is None and shipped_cpl is not None
                   and (shipped_cpl.parent / "easyeda").is_dir())
        import cpl_verify
        conv = cpl_verify.convention(vendor)
        if conv["rotation"] != "jlc" and "placement" not in skip:
            # not JLC: its own CPL, judged by its own convention (#1068)
            vcpl = vendor_cpl(conv["vendor"], cpl, fd)
            if vcpl is None:
                facts["placement"] = {
                    "status": cpl_verify.NOT_JUDGED, "vendor": conv["vendor"],
                    "reason": f"no {conv['vendor']}/CPL.csv (hwde vendor "
                              f"package writes it): JLC's CPL carries JLC's "
                              f"rotations, not {conv['name']}'s"}
            else:
                facts["placement"] = check_placement(
                    pcb, vcpl, parts, None, None, False, vios, conv=conv)
        elif (parts_report is not None or foreign) \
                and "placement" not in skip:
            cpl_path = shipped_cpl or Path(parts_report["cpl"])
            vis = visual or _shipped_file(fd, "cpl_visual.json")
            facts["placement"] = check_placement(
                pcb, Path(cpl_path), parts, vis, easyeda_cache,
                (not cpl_verify.offline()) if fetch_models is None
                else fetch_models, vios, shipped=parts_report is None)

        # JLC's Standard PCBA rule, on the CPL that ships
        pcba_cpl = (cpl or _shipped_file(Path(fab_dir) if fab_dir else None,
                                         "CPL.csv")
                    or (parts_report or {}).get("cpl"))
        jlc_places = "placement" not in skip and fab_name == "JLC"
        _standard_pcba(bg, pcba_cpl, vios,
                       castellated=("castellation" not in skip
                                    and "castellated" in caps),
                       both_sides=jlc_places,
                       standard_only=_standard_only_refs(
                           pcb, parts, parts_report) if jlc_places else None)
        if "panel" not in skip:
            _add(vios, facts, panel_lint.check(bg, panel_lint.find(
                fd, Path(pcba_cpl).parent if pcba_cpl else None)))
        if not {"tht_solder", "iron_room"} <= set(skip):
            classes, records = tht_solder.parts_of(pcb, bg, parts)
            papers = tht_solder.papers(pcb, fd)
        if "iron_room" not in skip:
            _add(vios, facts, check_iron_room.check(
                bg, classes, papers, check="dfm", source=SOURCE))
        if "tht_solder" not in skip:
            svios, sfacts = tht_solder.check(bg, classes, records, papers)
            vios.extend(svios)
            facts["not_judged"] = (list(facts.get("not_judged") or [])
                                   + sfacts.pop("not_judged", []))
            facts["tht_solder"] = sfacts

        if polarity:
            nl, reason = _resolve_netlist(pcb, schematic, netlist, tmp)
            if nl is None:
                facts["polarity"] = {"status": "skipped", "reason": reason}
            else:
                facts["polarity"] = {"status": "checked",
                                     **check_polarity(bg, nl, vios)}
        else:
            facts["polarity"] = {"status": "disabled"}

        facts.update({
            "capability_key": key,
            "material": material,
            "layer_count": n_layers,
            "copper_oz": oz,
            "copper_oz_source": oz_source,
            "gerber_dir": str(gdir),
            "min_trace_width_mm": min(
                (w for n in fab.copper_layer_names()
                 if (lg := fab.copper(n)) and lg.trace_widths
                 for w in lg.trace_widths), default=None),
            "min_hole_mm": min((h.diameter for h in fab.holes), default=None),
        })
        if stackup_oz is not None:
            facts["copper_oz_stackup"] = stackup_oz

        # U2 coverage (codex C7): record which families never ran and why.
        skipped_cov: dict[str, str] = {}
        for fam in ("copper", "drill", "silk", "castellation", "zone_fill",
                    "teardrop", "tombstone", "iron_room", "dead_island",
                    "tht_solder", "pour_edge", "class_fit", "parity", "acid_trap",
                    "board_shape", "board_notes", "pad_chain", "pin_rows",
                    "plot_settings", "wide_track", "thin_join",
                    "hatched_plane", "panel"):
            if fam in skip:
                skipped_cov[fam] = "skipped via --skip"
        if zone_fill_skipped:
            skipped_cov["zone_fill"] = zone_fill_skipped
        if netlist_skipped:
            skipped_cov["netlist"] = netlist_skipped
        no_outline = fab.edge_file is None or fab.outline.is_empty
        edge_reason = ("no Edge.Cuts Gerber recognised in the set"
                       if fab.edge_file is None else
                       f"Edge.Cuts ({fab.edge_file.name}) does not form "
                       "a closed outline")
        if no_outline or "copper" in skip:
            skipped_cov["copper_to_edge"] = (
                edge_reason if no_outline else "skipped via --skip")
        if no_outline or "drill" in skip:
            skipped_cov["hole_to_edge"] = (
                edge_reason if no_outline else "skipped via --skip")
        if facts["polarity"]["status"] != "checked":
            skipped_cov["polarity"] = (facts["polarity"].get("reason")
                                       or facts["polarity"]["status"])
        if parts_report is None:
            skipped_cov["bom"] = "no parts.json"
        if "placement" not in facts:
            skipped_cov["placement"] = ("skipped via --skip" if parts_report
                                        else "no parts.json")
        if not (facts.get("placement") or {}).get("visual"):
            skipped_cov["placement_visual"] = (
                "no cpl_visual.json - the fab step's image pass has not run")

    if fab_name != "JLC":
        for v in vios:
            msg = str(v.get("msg", ""))
            if "JLC minimum" in msg or "JLC's" in msg:
                v["msg"] = msg.replace("JLC minimum", f"{fab_name} minimum") \
                    .replace("JLC's", f"{fab_name}'s")
        facts["vendor"] = vendor
    left = list(facts.get("not_judged") or [])
    pol = facts.get("polarity") or {}
    if pol.get("refs_no_common_pads"):
        left.append("polarity: no pad number in common with the schematic: "
                    + ", ".join(pol["refs_no_common_pads"]))
    if pol.get("refs_only_in_netlist"):
        left.append("polarity: in the schematic, no connected pad on the "
                    "board: " + ", ".join(pol["refs_only_in_netlist"]))
    if pol.get("status") == "checked" and not pol.get("refs_checked"):
        left.append("polarity: no part could be compared")
    if facts.get("copper_oz_stackup") is not None:
        left.append(f"copper weight: the stackup gives "
                    f"{facts['copper_oz_stackup']:g} oz, which the "
                    f"capability table has no {facts.get('layer_count')}-layer "
                    "rules for, so the 1 oz floors were used")
    elif facts.get("copper_oz_source") == "default":
        left.append("copper weight: no thickness in a (stackup) block, so "
                    "the 1 oz floors were used")
    facts["not_judged"] = left
    payload = checklib.report("dfm_check", pcb, vios, **facts)
    # Warnings alone do not fail the gate (netlist_audit / fp_verify precedent):
    # KiCad's stock 0.12 mm silk and tight mask dams are advisory, not defects.
    payload.update(grade(vios))
    fam_of = {k: f for f, ks in DFM_FAMILIES.items() for k in ks}
    ran = [f for f in DFM_FAMILIES if f not in skipped_cov]
    failing = {fam_of.get(v.get("kind")) for v in vios
               if v.get("severity") == "error"}
    payload["coverage"] = {
        "strict": strict,
        "required": list(DFM_FAMILIES),
        "ran": ran,
        "passed": [f for f in ran if f not in failing],
        "failed": [f for f in ran if f in failing],
        "waived": [],
        "not_applicable": {},
        "skipped_error": skipped_cov,
    }
    if not ran and not vios:
        payload["nothing_to_judge"] = ("no DFM family could run: "
                                       + ", ".join(skipped_cov)[:160])
    if strict and skipped_cov:
        # A release DFM must not read "pass" (or even a graded "fail") when
        # sub-checks silently never ran - refuse instead (codex C7).
        payload["status"] = "error"
        payload["error"] = ("strict coverage failure - families never ran: "
                            + "; ".join(f"{k} ({v})"
                                        for k, v in skipped_cov.items()))
    return payload


def grade(vios: list) -> dict:
    """The run's status from its findings: pass, violations (an error), or
    error with `unverified` when the only errors are CPL models EasyEDA did
    not hand over (cpl_fetch_failed). Nothing failed then, some placements
    are unknown: a run that could not finish (exit 2), never a fail verdict
    on the board. Any real error alongside it is still `violations`."""
    errors = [v for v in vios if v["severity"] == "error"]
    if not errors:
        return {"status": "pass"}
    if any(v.get("kind") != "cpl_fetch_failed" for v in errors):
        return {"status": "violations"}
    v = errors[0]
    return {"status": "error",
            "unverified": {"family": "placement", "refs": v["refs"],
                           "reason": v.get("reason")},
            "error": f"placement unverified, not failed: {v['msg']}"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True, help="input .kicad_pcb")
    ap.add_argument("--fab-dir", help="pre-exported fab dir (else export to a "
                                      "temp dir)")
    ap.add_argument("--copper-oz", type=float, default=None,
                    help="outer copper weight (capability table key); default: "
                         "auto from the board's stackup block, 1 oz if absent")
    ap.add_argument("--capabilities", help="override jlc_capabilities.yaml")
    ap.add_argument("--vendor", help="check against this vendor's minimums "
                    "(reference/vendors/<id>.yaml; default JLC's)")
    ap.add_argument("--schematic", help="schematic for the polarity oracle")
    ap.add_argument("--netlist", help="netlist for the polarity oracle")
    ap.add_argument("--no-polarity", action="store_true",
                    help="skip the CPL polarity check")
    ap.add_argument("--parts", help="parts.json (BOM completeness)")
    ap.add_argument("--cpl", help="CPL.csv to verify (default: the fab dir's, "
                    "else this run's)")
    ap.add_argument("--visual", help="cpl_visual.json from the image pass "
                    "(default: beside the CPL in the fab dir)")
    ap.add_argument("--easyeda-cache", help="LCSC footprint model cache")
    ap.add_argument("--offline", action="store_true",
                    help="never fetch LCSC models (uncached = cpl_no_model)")
    ap.add_argument("--skip", default="",
                    help="comma list of groups to skip: "
                         "copper,drill,silk,castellation,zone_fill,"
                         "netlist,placement,teardrop,tombstone,"
                         "iron_room,dead_island,tht_solder,pour_edge,class_fit,"
                         "parity,acid_trap,board_shape,board_notes,pad_chain,"
                         "pin_rows,plot_settings,wide_track,thin_join,"
                         "hatched_plane,panel")
    ap.add_argument("--strict", action="store_true",
                    help="release mode (codex C7): any sub-check family that "
                         "could not run (open outline, no netlist, no "
                         "parts.json, --skip) is a coverage failure - status "
                         "error / exit 2, never a pass")
    ap.add_argument("--out", help="write JSON report here instead of stdout")
    args = ap.parse_args(argv)

    def _go():
        with warnings.catch_warnings():
            # gerbonara warns about kicad's G90-after-header drill dialect.
            warnings.simplefilter("ignore")
            rep = run(Path(args.pcb),
                      fab_dir=Path(args.fab_dir) if args.fab_dir else None,
                      copper_oz=args.copper_oz,
                      capabilities=Path(args.capabilities)
                      if args.capabilities else None,
                      schematic=Path(args.schematic) if args.schematic else None,
                      netlist=Path(args.netlist) if args.netlist else None,
                      polarity=not args.no_polarity,
                      parts=Path(args.parts) if args.parts else None,
                      skip=tuple(s for s in args.skip.split(",") if s),
                      strict=args.strict,
                      cpl=Path(args.cpl) if args.cpl else None,
                      visual=Path(args.visual) if args.visual else None,
                      easyeda_cache=Path(args.easyeda_cache)
                      if args.easyeda_cache else None,
                      fetch_models=False if args.offline else None,
                      vendor=args.vendor)
        return rep, args.out

    return checklib.cli_wrap("dfm_check", _go)


if __name__ == "__main__":
    raise SystemExit(main())

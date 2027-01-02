#!/usr/bin/env python
"""check_mounting.py - a board big enough to need screws has a place for one,
and fits the case it was drawn for (P8 verify; hive-pcb-flow #1088, #1593,
#1644).

The hit: CMM2-JLC Rev.A, a 150 x 95 mm main board, shipped with no mounting
hole at all ("Missing mounting holes", fixed in Rev.B). Nothing in KiCad's
DRC or a fab's DFM asks for one, because a board can mount many ways; the
gap is only seen when the board meets its case.

Findings:

  no_mounting_holes  (warning, one per board) the board outline is at least MIN_AREA_MM2 (or its long
                     side at least MIN_SIDE_MM) and it has no mounting hole:
                     no footprint that is only a hole (MountingHole, standoff,
                     a reference H/MH n), no lone plated or bare hole of
                     M2-M5 screw clearance (HOLE_MIN_MM-HOLE_MAX_MM) that is
                     not a part's own pin or peg, and no round window of that
                     size cut in Edge.Cuts. Fix: add M2.5/M3 holes (KiCad's
                     MountingHole library) at the corners, or say how it
                     mounts.
  outline_over_cap   (warning) the outline's bounding box, turned either way,
                     is more than OUTLINE_TOL_MM over constraints
                     `mechanical.outline_max_mm` [W, H] on a side.
  mounting_pattern_mismatch
                     (error, one per declared hole) constraints
                     `mechanical.mounting_holes` {holes: [{x, y, drill_mm}],
                     origin} names a hole the board doesn't have: no round
                     hole (a part's own screw hole counts, a via doesn't)
                     within HOLE_POS_TOL_MM of its centre and HOLE_DRILL_TOL_MM
                     of its drill. x and y are measured from the outline's
                     bounding box: origin top_left (the default, y down as
                     KiCad draws it) or bottom_left (y up, as most mechanical
                     drawings), or file (KiCad's own coordinates). The message
                     says so when the whole pattern fits with y turned over.
  copper_under_washer
                     (warning, one per hole and net) F.Cu or B.Cu copper
                     (track, via, pad or filled zone) under a mounting hole's
                     screw head or washer, on a net that is neither ground nor
                     the hole's own: a screw through the mask shorts it to
                     the case. The washer's radius is half the short side of
                     a placement.keepouts rect that names the hole or is
                     centred on it, else a plain washer's (ISO 7089, an M3's
                     is 7 mm wide) when the hole's screw is known as for
                     screw_hole_tight and that is more, else one drill
                     diameter.
  screw_hole_tight   (warning, one per screw size and drill) a mounting hole
                     smaller than ISO 273's fine series gives its screw (M2
                     2.2, M2.5 2.7, M3 3.2, M4 4.3, M5 5.3 mm): the screw
                     binds or won't go in. The screw is the one constraints
                     `mechanical.screws` gives the hole, else the one the
                     brief gives it by name ("Four M3 mounting holes (H1 to
                     H4)"), else the M size in the footprint's name or value
                     ("MountingHole_3.2mm_M3"), else the brief's, when it
                     gives all its mounting holes one size. A hole nobody names a
                     screw for isn't judged: 4.0 mm may be a button's pivot.
                     The brief is requirements.md beside the board or above
                     kicad/, or --requirements.
  screw_ring_masked  (warning, one for all such holes) a mounting hole's plated
                     ring is on a ground or case net and the solder mask
                     covers it on both sides: the screw head touches mask, so
                     the ring doesn't join that net to the case. A mask
                     opening of any pad, via or drawing over the ring counts
                     as open, and a ring under RING_MIN_MM wide isn't judged.
  mlcc_flex_zone     (warning, one per part) a ceramic capacitor of 0805 or
                     longer, or a BGA, with a pad under 5 mm from the board's
                     outer edge or from a mounting hole's wall: the board
                     bends there when it is broken from its panel or screwed
                     down, and the ceramic or a corner ball cracks. A part
                     behind a relief slot, or a capacitor whose value or
                     parts.json text names a soft termination, passes
                     (lib/flex_zone.py). Judged on a board of any size.

outline_over_cap and mounting_pattern_mismatch need the constraints; without
them they aren't judged. Their thresholds are starting points, tried on seeded
faults only. copper_under_washer was also run over 37 saved boards: 12 findings
on 3 of them, their layouts not opened. mlcc_flex_zone was run over 41 saved
boards: 36 capacitors on 12 of them, each inside the 5 mm by its own pad.
An unfilled zone can't be measured: its net is in the facts (`unfilled`).

no_mounting_holes is exempt, said in the report's facts (`mounts_by`):
  castellated  the board carries castellated edge pads: a module soldered
               onto a carrier (lib/castellation.py).
  edge_card    a row of EDGE_FINGERS or more plated fingers on one copper
               side whose pads run to the board edge (a card that plugs into
               an edge connector: PCIe, M.2, a cartridge), or an edge-card
               footprint (Connector_PCBEdge, a "CardEdge" name).
  rail         tabs on two opposite edges that stand out of the outline,
               short and shallow and mirrored across the board (the board
               slides into a case's slots or a rail by them; icE1usb's
               four 4 mm x 1 mm corner tabs): on each of the two edges, two
               or more runs touch the outline's bounding line, each at most
               TAB_MAX_FRAC of the edge, the edge between them recessed by
               TAB_MIN_DEPTH_MM-TAB_MAX_DEPTH_MM, and the runs of one edge
               the other's within TAB_MIRROR_MM. Seen on one corpus board
               only: a board with mirrored edge tabs that is screwed down
               should declare it.
  declared     constraints `mechanical.mounting`: {by: "clip" | "adhesive" |
               "stack" | "rail" | "edge_card" | "castellated" | "cable" |
               "none", why: "..."} says it mounts another way.

A plated hole whose pad is on no net floats: a plated_hole_no_net warning, one
per part with every such pad named (#1775). It counts for a part with no
connected pad at all (a mounting hole, a standoff) and for a connected part's
mechanical pads: no number, or one like MP, SH1, S2, TAB. A numbered pin left
open is the schematic's business and is only counted in the facts, as
`open_pins`. Constraints `mechanical.floating_holes`: {refs: [...], why:
"..."} says those parts' holes are meant to float.

A part's pin whose hole has a copper ring on both sides and no plating
(np_thru_hole) is a pin_hole_not_plated error, one per part: KiCad drops such
a pad's number and net, so its DRC has nothing to miss. A locating peg's hole
has no ring. 1014 saved boards have no such pad, mounting holes included.

Board size is the outline's bounding box and area (the largest Edge.Cuts
face). Thresholds: MIN_AREA_MM2 2500 (a 50 x 50 mm board) or a long side of
MIN_SIDE_MM 80; smaller boards (breakouts, sensor tabs, wearables) are often
held by their connector, a header or tape, and are not judged.

CLI: --pcb board.kicad_pcb [--constraints c.json] [--requirements brief.md]
     [--out report.json]
     exit 0 pass / 1 violations / 2 error, per SPEC section 6.
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import bom_cpl  # noqa: E402
import castellation  # noqa: E402
import check_wicking  # noqa: E402
import checklib  # noqa: E402
import flex_zone  # noqa: E402
import geom  # noqa: E402

SCRIPT = "check_mounting"
SOURCE = SCRIPT

MIN_AREA_MM2 = 2500.0   # 50 x 50 mm
MIN_SIDE_MM = 80.0
HOLE_MIN_MM = 2.0       # M1.6 close fit is 1.7; M2 clearance is 2.2-2.4
HOLE_MAX_MM = 5.6       # M5 clearance is 5.3-5.5
EDGE_FINGERS = 5
EDGE_TOUCH_MM = 0.5     # a finger's pad within this of the outline edge
EDGE_CARD_MM = 2.0       # a library edge connector's fingers, bevel included
MOUNTS_BY = ("clip", "adhesive", "stack", "rail", "edge_card", "castellated",
             "cable", "none")
_HOLE_FP = re.compile(r"mount|standoff|screw.?hole|spacer", re.I)
_HOLE_REF = re.compile(r"^(H|MH|MTG|HOLE)\d+$", re.I)
_EDGE_FP = re.compile(r"Connector_PCBEdge|CardEdge|Card_Edge|EdgeConn|Edge_Conn|"
                      r"_Bus_Edge|_EDGE$|PCIe_x|M\.2_Key|BUS_PCIe|MiniPCIe|"
                      r"_Bus_(Pin_)?Header", re.I)
_CONNECT_PAD = re.compile(r'\(pad\s+"[^"]*"\s+connect\b')
TAB_MAX_FRAC = 0.15      # a tab's run along its edge, of the edge's length
TAB_MIN_DEPTH_MM = 0.3   # how far the edge between tabs sits back
TAB_MAX_DEPTH_MM = 3.0
TAB_MIRROR_MM = 0.5      # one edge's tab runs against the other edge's
EDGE_CONNECT_MM = 1.0   # a KiCad "connect" (edge connector) pad this near
OUTLINE_TOL_MM = 0.1     # over the declared cap by more than this
HOLE_POS_TOL_MM = 0.2    # a declared hole's centre
HOLE_DRILL_TOL_MM = 0.1  # and its drill
# a pad that holds the part or its shell, not a signal: unnumbered, or named so
_MECH_PAD = re.compile(r"^((MP|MH|MNT|SH|SHELL|SHIELD|S|TAB|PEG|CASE)[_-]?\d*)?$",
                       re.I)
ORIGINS = ("top_left", "bottom_left", "file")
WASHER_TOL_MM = 0.01     # copper that only touches the washer's edge
KEEPOUT_CENTRE_MM = 0.5  # a keepout rect centred this near is the hole's
# ISO 273:1979, fine series: the smallest clearance hole for each screw, mm
ISO273_FINE_MM = {"M2": 2.2, "M2.5": 2.7, "M3": 3.2, "M3.5": 3.7, "M4": 4.3,
                  "M5": 5.3}
# ISO 7089 (plain washer, normal series): its outer diameter for each screw, mm
ISO7089_OD_MM = {"M2": 5.0, "M2.5": 6.0, "M3": 7.0, "M3.5": 8.0, "M4": 9.0,
                 "M5": 10.0}
RING_MIN_MM = 0.5       # a narrower ring is a plated wall, not a screw's seat
RING_OPEN_MM2 = 0.5     # this much bare copper of a ring touches a screw head
PIN_RING_MM = 0.1       # copper round an unplated hole: a pin's pad, not a peg
SCREW_TOL_MM = 0.05     # a drill this much under the table still passes
_SCREW = re.compile(r"(?<![A-Za-z0-9])M(2\.5|3\.5|[2-5])(?:\.0)?"
                    r"(?=$|[^A-Za-z0-9.]|x\d)", re.I)
KEEPOUT_MAX_DRILLS = 2.0  # a wider keepout (a heatsink's) is not a washer's
# ground and case nets: a screw on these is meant, or harmless
_GROUND = re.compile(r"(^|[^A-Z])[ADPS]?GND|GROUND|SHIELD|SHLD|CHASSIS|EARTH|"
                     r"^VSS|^0V$|^(PE|FG)$", re.I)


def declared(constraints: dict | None) -> dict | None:
    m = ((constraints or {}).get("mechanical") or {}).get("mounting")
    if m is None:
        return None
    if not (isinstance(m, dict) and m.get("by") in MOUNTS_BY
            and isinstance(m.get("why"), str) and m["why"].strip()):
        raise checklib.CheckError(
            "constraints mechanical.mounting must be {by: one of "
            f"{', '.join(MOUNTS_BY)}, why: text}}")
    return m


def floating_declared(constraints: dict | None) -> dict | None:
    """constraints mechanical.floating_holes, checked, or None."""
    m = _mechanical(constraints).get("floating_holes")
    if m is None:
        return None
    if not (isinstance(m, dict) and isinstance(m.get("refs"), list)
            and m["refs"] and all(isinstance(r, str) and r for r in m["refs"])
            and isinstance(m.get("why"), str) and m["why"].strip()):
        raise checklib.CheckError("constraints mechanical.floating_holes must "
                                  "be {refs: [ref, ...], why: text}")
    return m


def plated_no_net(bg, constraints: dict | None
                  ) -> tuple[list[dict], dict]:
    """(a warning per part whose plated mechanical hole is on no net,
    {plated_pads read, open_pins left out})."""
    dec = floating_declared(constraints)
    meant = set(dec["refs"]) if dec else set()
    loose: dict[str, list] = {}
    n = opened = 0
    connected = {p.ref for p in bg.pads_of() if p.net}
    for p in bg.pads_of():
        if p.drill is None or p.kind != "thru_hole":
            continue
        n += 1
        if p.net:
            continue
        if p.ref in connected and not _MECH_PAD.match(str(p.number or "")):
            opened += 1
        elif p.ref not in meant:
            loose.setdefault(p.ref, []).append(p)
    out = []
    for ref in sorted(loose):
        pads = loose[ref]
        names = sorted({str(p.number) for p in pads if str(p.number)})
        out.append(checklib.violation(
            SCRIPT, "warning", tuple(checklib.rnd(c) for c in pads[0].center),
            None, None, [ref],
            f"{ref}: {len(pads)} plated hole(s) on no net"
            + (f" (pad {', '.join(names[:8])}"
               f"{', ...' if len(names) > 8 else ''})" if names else "")
            + ", so the metal floats. Tie it to ground or the case net in the "
            "schematic, use an unplated hole, or say it is meant in "
            "constraints mechanical.floating_holes {refs, why}",
            SOURCE, kind="plated_hole_no_net", pads=names, holes=len(pads)))
    return out, {"plated_pads": n, "open_pins": opened}


def pins_not_plated(bg, holes: list[dict]) -> list[dict]:
    """pin_hole_not_plated: one per part with such pins."""
    screws = {h["ref"] for h in holes if h["ref"]}
    wired = {p.ref for p in bg.pads_of() if p.net}
    bare: dict[str, list] = {}
    for p in bg.pads_of():
        if p.kind != "np_thru_hole" or p.drill is None or p.ref in screws \
                or p.ref not in wired \
                or not {"F.Cu", "B.Cu"} <= set(p.layers):
            continue
        # a slot's long side lies along the pad's
        if min(a - b for a, b in zip(sorted(p.size), sorted(p.drill))) / 2 \
                >= PIN_RING_MM - 1e-6:
            bare.setdefault(p.ref, []).append(p)
    return [checklib.violation(
        SCRIPT, "error", tuple(checklib.rnd(c) for c in pads[0].center), None,
        None, [ref],
        f"{ref}: {len(pads)} pin hole(s) with a copper ring on both sides and "
        "no plating, so the two sides aren't joined and the pin is on no net. "
        "Make it a plated through-hole pad with its number and net back, or, "
        "if it is a locating peg, take the copper ring off", SOURCE,
        kind="pin_hole_not_plated", holes=[
            [checklib.rnd(c) for c in p.center] for p in pads])
        for ref, pads in sorted(bare.items())]


def declared_screws(constraints: dict | None) -> dict[str, str]:
    """constraints mechanical.screws, checked: {ref: "M3"}."""
    rows = _mechanical(constraints).get("screws")
    if rows is None:
        return {}
    if not (isinstance(rows, list) and rows and all(
            isinstance(r, dict) and r.get("size") in ISO273_FINE_MM
            and isinstance(r.get("refs"), list) and r["refs"]
            and all(isinstance(x, str) and x for x in r["refs"])
            for r in rows)):
        raise checklib.CheckError(
            "constraints mechanical.screws must be [{size: one of "
            f"{', '.join(ISO273_FINE_MM)}, refs: [ref, ...]}}, ...]")
    return {ref: r["size"] for r in rows for ref in r["refs"]}


def brief_screws(brief: Path | None) -> list[dict]:
    """The screws the brief's mounting holes are for: {size, refs, n, line}."""
    if brief is None:
        return []
    import check_brief  # noqa: PLC0415  (it imports this module)
    text = brief.read_text(encoding="utf-8", errors="replace")
    return [s for s in check_brief.hole_screws(text)
            if s["size"] in ISO273_FINE_MM]


def screw_of(bg, hole: dict, said: dict[str, str], brief: list[dict] = ()
             ) -> tuple[str, str] | None:
    """(size, where it was read) of the screw HOLE is for, or None."""
    ref = hole["ref"]
    if ref in said:
        return said[ref], "constraints mechanical.screws"
    for row in brief:
        if ref in row["refs"]:
            return row["size"], f"the brief, line {row['line']}"
    fp = bg.footprints.get(ref, {}) if ref else {}
    for text, where in ((fp.get("lib", "").rpartition(":")[2], "footprint"),
                        (fp.get("value") or "", "value")):
        sizes = {f"M{m[1]}" for m in _SCREW.finditer(text)}
        if len(sizes) == 1:
            return sizes.pop(), f"its {where} {text}"
    if len({row["size"] for row in brief}) == 1 and not brief[0]["refs"] \
            and hole["how"] == "footprint":
        # a hole under the screw's own diameter is some other screw's
        size = brief[0]["size"]
        if hole["drill_mm"] >= float(size[1:]) - SCREW_TOL_MM:
            return size, f"the brief, line {brief[0]['line']}"
    return None


def tight_holes(bg, holes: list[dict], constraints: dict | None,
                brief: Path | None = None) -> list[dict]:
    """screw_hole_tight: one per screw size, drill and source."""
    said, asked = declared_screws(constraints), brief_screws(brief)
    tight: dict[tuple, list[dict]] = {}
    for hole in holes:
        screw = screw_of(bg, hole, said, asked)
        if screw and hole["drill_mm"] < \
                ISO273_FINE_MM[screw[0]] - SCREW_TOL_MM - 1e-6:
            tight.setdefault((*screw, hole["drill_mm"]), []).append(hole)
    out = []
    for (size, where, drill), rows in sorted(tight.items()):
        refs = sorted({h["ref"] for h in rows}, key=lambda r: (len(r), r))
        need = ISO273_FINE_MM[size]
        why = (f"drilled {drill:g} mm for an {size} screw ({where}), which "
               f"needs {need:g} mm or more (ISO 273, fine series): it binds "
               "or won't go in. Drill it wider, or name the screw it does "
               "take in constraints mechanical.screws [{size, refs}]")
        out.append(checklib.violation(
            SCRIPT, "warning", rows[0]["at"], None, None, refs,
            f"{', '.join(refs)}: {why}", SOURCE, kind="screw_hole_tight",
            screw=size, screw_from=where, drill_mm=drill, needs_mm=need,
            holes=[h["at"] for h in rows]))
    return out


def mounting_holes(bg) -> list[dict]:
    """Every place a screw can go: a hole-only footprint, a lone screw-sized
    hole, a round Edge.Cuts window of screw size."""
    out = []
    by_ref: dict[str, list] = {}
    for p in bg.pads_of():
        by_ref.setdefault(p.ref, []).append(p)
    for ref, pads in by_ref.items():
        lib = bg.footprints.get(ref, {}).get("lib", "")
        drilled = [p for p in pads if p.drill is not None]
        if not drilled:
            continue
        big = [p for p in drilled if HOLE_MIN_MM - 1e-6 <= min(p.drill)
               <= HOLE_MAX_MM + 1e-6 and abs(p.drill[0] - p.drill[1]) < 1e-6]
        named = bool(_HOLE_FP.search(lib.rpartition(":")[2])
                     or lib.startswith("MountingHole:")
                     or _HOLE_REF.match(ref))
        # a footprint that is only a hole: screw-sized holes, and around
        # them nothing but vias or copper on the hole's own net (a
        # MountingHole_..._Pad_Via ring). A part with its own screw holes
        # (a D-sub's "MountingHoles", a jack's pegs) has signal pins too.
        hole_only = bool(big) and all(
            p in big or (p.net == big[0].net and (
                p.drill is None or min(p.drill) < 1.0))
            for p in pads)
        lone = hole_only and len(big) == 1
        if (named and hole_only) or lone:
            # several under one reference: a footprint of holes, or holes
            # that were never annotated (REF**)
            out.extend({"ref": ref, "at": [checklib.rnd(c) for c in p.center],
                        "drill_mm": checklib.rnd(min(p.drill)),
                        "how": "footprint" if named else "lone hole"}
                       for p in big)
    out.extend({"ref": None, "at": [checklib.rnd(x), checklib.rnd(y)],
                "drill_mm": checklib.rnd(d), "how": "Edge.Cuts window"}
               for x, y, d in round_windows(bg)
               if HOLE_MIN_MM - 1e-6 <= d <= HOLE_MAX_MM + 0.3)
    return out


def round_windows(bg) -> list[tuple[float, float, float]]:
    """(x, y, diameter) of every round cut-out inside the outline."""
    outline = bg.outline
    out = []
    for face in getattr(bg, "outline_faces", [])[1:]:
        if outline.is_empty or not outline.contains(face.representative_point()):
            continue
        minx, miny, maxx, maxy = face.bounds
        w, h = maxx - minx, maxy - miny
        if abs(w - h) < 0.1 * max(w, h):
            c = face.centroid
            out.append((c.x, c.y, 2.0 * math.sqrt(face.area / math.pi)))
    return out


def _num(v) -> bool:
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(v))


def _mechanical(constraints: dict | None) -> dict:
    m = (constraints or {}).get("mechanical")
    return m if isinstance(m, dict) else {}


def outline_cap(constraints: dict | None) -> list[float] | None:
    cap = _mechanical(constraints).get("outline_max_mm")
    if cap is None:
        return None
    if not (isinstance(cap, list) and len(cap) == 2
            and all(_num(v) and v > 0 for v in cap)):
        raise checklib.CheckError("constraints mechanical.outline_max_mm must "
                                  "be [W, H], two numbers > 0")
    return cap


def hole_pattern(constraints: dict | None) -> dict | None:
    m = _mechanical(constraints).get("mounting_holes")
    if m is None:
        return None
    if not (isinstance(m, dict) and m.get("origin", "top_left") in ORIGINS
            and isinstance(m.get("holes"), list) and m["holes"]
            and all(isinstance(h, dict) and _num(h.get("x"))
                    and _num(h.get("y")) and _num(h.get("drill_mm"))
                    and h["drill_mm"] > 0 for h in m["holes"])):
        raise checklib.CheckError(
            "constraints mechanical.mounting_holes must be {holes: [{x, y, "
            f"drill_mm}}, ...], origin?: one of {', '.join(ORIGINS)}}}")
    return m


def over_cap(bg, cap: list[float]) -> list[dict]:
    """outline_over_cap: long side against long side, short against short."""
    minx, miny, maxx, maxy = bg.outline.bounds
    w, h = maxx - minx, maxy - miny
    over = [max(0.0, side - lim) for side, lim in
            zip(sorted((w, h)), sorted(cap))]
    if max(over) <= OUTLINE_TOL_MM + 1e-6:
        return []
    return [checklib.violation(
        SCRIPT, "warning", ((minx + maxx) / 2, (miny + maxy) / 2),
        "Edge.Cuts", None, [],
        f"{w:.2f} x {h:.2f} mm board is over its {cap[0]:g} x {cap[1]:g} mm "
        f"cap by {over[1]:.2f} mm on the long side and {over[0]:.2f} mm on "
        "the short one, turned either way. Shrink the outline, or change "
        "constraints mechanical.outline_max_mm if the case has the room",
        SOURCE, kind="outline_over_cap",
        outline_mm=[checklib.rnd(w), checklib.rnd(h)], cap_mm=cap,
        over_mm=checklib.rnd(max(over)))]


def _fits(want, holes) -> bool:
    x, y, d = want
    return any(math.dist((x, y), h[:2]) <= HOLE_POS_TOL_MM + 1e-6
               and abs(d - h[2]) <= HOLE_DRILL_TOL_MM + 1e-6 for h in holes)


def pattern_mismatch(bg, pattern: dict) -> list[dict]:
    """mounting_pattern_mismatch: one per declared hole the board lacks."""
    minx, miny, maxx, maxy = bg.outline.bounds
    have = [(*p.center, p.drill[0], p.ref) for p in bg.pads_of()
            if p.drill is not None and abs(p.drill[0] - p.drill[1]) < 1e-6]
    have += [(x, y, d, None) for x, y, d in round_windows(bg)]
    origin = pattern.get("origin", "top_left")

    def place(h, frm):
        if frm == "file":
            return (h["x"], h["y"], h["drill_mm"])
        y = miny + h["y"] if frm == "top_left" else maxy - h["y"]
        return (minx + h["x"], y, h["drill_mm"])

    lost = [h for h in pattern["holes"] if not _fits(place(h, origin), have)]
    if not lost:
        return []
    hint = ""
    for other in ORIGINS:
        if other != origin and all(_fits(place(h, other), have)
                                   for h in pattern["holes"]):
            hint = (f". The whole pattern fits with origin {other}: check "
                    "which way the drawing measures y")
            break
    out = []
    for h in lost:
        x, y, d = place(h, origin)
        near = min(have, key=lambda q: math.dist((x, y), q[:2]), default=None)
        if near is None:
            got = "the board has no round hole"
        else:
            what = near[3] or "an Edge.Cuts window"
            got = (f"the nearest is {what}, {near[2]:.2f} mm, "
                   f"{math.dist((x, y), near[:2]):.2f} mm away")
        out.append(checklib.violation(
            SCRIPT, "error", (x, y), None, None,
            [near[3]] if near and near[3] else [],
            f"declared {d:g} mm mounting hole at ({h['x']:g}, {h['y']:g}) "
            f"from {origin} is not on the board: {got}{hint}",
            SOURCE, kind="mounting_pattern_mismatch",
            declared={"x": h["x"], "y": h["y"], "drill_mm": h["drill_mm"],
                      "origin": origin}))
    return out


def washer_radius(hole: dict, constraints: dict | None,
                  screw: str | None = None) -> tuple[float, str]:
    """(radius mm, where it came from) of the metal round a hole's SCREW."""
    d = hole["drill_mm"]
    placement = (constraints or {}).get("placement")
    kos = placement.get("keepouts") if isinstance(placement, dict) else None
    for ko in kos if isinstance(kos, list) else []:
        rect = ko.get("rect") if isinstance(ko, dict) else None
        if not (isinstance(rect, list) and len(rect) == 4
                and all(_num(v) for v in rect)):
            continue
        text = " ".join(v for v in ko.values() if isinstance(v, str))
        # by name first: some boards write keepouts in a frame of their own
        named = bool(hole["ref"]) and re.search(
            rf"(?<!\w){re.escape(hole['ref'])}(?!\w)", text) is not None
        mid = ((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2)
        r = min(abs(rect[2] - rect[0]), abs(rect[3] - rect[1])) / 2
        if (named or math.dist(mid, hole["at"]) <= KEEPOUT_CENTRE_MM) \
                and d / 2 < r <= KEEPOUT_MAX_DRILLS * d:
            return r, "keepout"
    if screw and ISO7089_OD_MM[screw] / 2 > d:
        return ISO7089_OD_MM[screw] / 2, f"an {screw} washer, ISO 7089"
    return d, "one drill diameter"


def under_washers(bg, holes: list[dict], constraints: dict | None,
                  brief: Path | None = None) -> list[dict]:
    """copper_under_washer: one per hole and net, the deeper side's."""
    from shapely.geometry import Point  # noqa: PLC0415
    said, asked = declared_screws(constraints), brief_screws(brief)
    out = []
    for hole in holes:
        screw = screw_of(bg, hole, said, asked)
        r, how = washer_radius(hole, constraints, screw and screw[0])
        at = Point(hole["at"])
        # a hole's own nets: its pad's, wherever under the washer it is
        own = {p.net for p in bg.pads_of(ref=hole["ref"]) if p.net} \
            if hole["ref"] else set()
        worst: dict[str, tuple] = {}
        for net in sorted(n for n in bg.nets if n):
            if net in own or _GROUND.search(net.rsplit("/", 1)[-1]):
                continue
            for layer in ("F.Cu", "B.Cu"):
                cu = bg.net_copper(net, layer)
                if cu.is_empty:
                    continue
                gap = cu.distance(at)
                if gap < r - WASHER_TOL_MM and (
                        net not in worst or gap < worst[net][0]):
                    worst[net] = (gap, layer)
        for net, (gap, layer) in worst.items():
            name = hole["ref"] or "an Edge.Cuts hole"
            out.append(checklib.violation(
                SCRIPT, "warning", hole["at"], layer, net,
                [hole["ref"]] if hole["ref"] else [],
                f"{net} copper on {layer} comes {gap:.2f} mm from the centre "
                f"of {name} ({hole['drill_mm']:g} mm), under its screw head "
                f"or washer ({r:.2f} mm radius, {how}): a screw through the "
                "mask shorts it to the case. Move it out, or keep only "
                "ground there",
                SOURCE, kind="copper_under_washer",
                washer_radius_mm=checklib.rnd(r), radius_from=how,
                centre_gap_mm=checklib.rnd(gap)))
    return out


def _mask_drawn(root) -> dict[str, list]:
    """{side: [shape]} of what is drawn on the mask layers. A zone counts by
    its outline."""
    from shapely.geometry import Polygon
    out: dict[str, list] = {"F": [], "B": []}
    names = {"F.Mask": ("F",), "B.Mask": ("B",), "*.Mask": ("F", "B"),
             "F&B.Mask": ("F", "B")}
    for n in root:
        head = geom._head(n)
        if head == "footprint":
            at = geom._nums(geom._kid(n, "at") or []) or [0.0, 0.0]
            for layer, g in geom.BoardGeom._fp_graphics(
                    None, n, at[0], at[1], at[2] if len(at) > 2 else 0.0,
                    set(names)):
                for s in names[layer]:
                    out[s].append(g)
        elif head in ("gr_poly", "gr_rect", "gr_circle", "gr_line", "gr_arc",
                      "zone"):
            on = [q for k in ("layer", "layers") if geom._kid(n, k) is not None
                  for q in geom._strs(geom._kid(n, k))]
            sides = {s for q in on for s in names.get(q, ())}
            if not sides:
                continue
            if head == "zone":
                poly = geom._kid(n, "polygon")
                pts = geom._pts(geom._kid(poly, "pts")) if poly is not None \
                    else []
                g = Polygon(pts).buffer(0) if len(pts) >= 3 else None
            else:
                g = geom._copper_prim(n)
            if g is not None and not g.is_empty:
                for s in sides:
                    out[s].append(g)
    return out


def masked_rings(bg, holes: list[dict], pcb: Path) -> tuple[list[dict], list]:
    """screw_ring_masked -> (violations, the holes judged)."""
    import sexpdata
    from shapely.geometry import Point
    from shapely.ops import unary_union
    judged = []
    for hole in holes:
        for p in bg.pads_of(ref=hole["ref"]) if hole["ref"] else ():
            if (p.drill is None or not p.net
                    or math.dist(p.center, hole["at"]) > 0.01
                    or not _GROUND.search(p.net.rsplit("/", 1)[-1])
                    or min(p.size) - max(p.drill) < 2 * RING_MIN_MM):
                continue
            judged.append((hole, p, p.poly.difference(p.drill_poly)))
    if not judged:
        return [], []
    root = sexpdata.loads(pcb.read_text(encoding="utf-8"))
    dflt = check_wicking.board_defaults(root)
    opened = _mask_drawn(root)
    for pads in check_wicking.read_pads(root, dflt).values():
        for q in pads:
            for s, g in q["mask"].items():
                opened[s].append(g)
    for v in check_wicking.read_vias(root, dflt, list(bg.copper_layers)):
        for s in v["sides"]:
            if not v["tent"].get(s, True):
                opened[s].append(Point(v["at"]).buffer(v["diameter"] / 2.0))
    shut = []
    for hole, p, ring in judged:
        bare = max(unary_union([g for g in opened[s] if g.intersects(ring)])
                   .intersection(ring).area for s in ("F", "B"))
        if bare < RING_OPEN_MM2:
            shut.append((hole, p))
    out = []
    if shut:
        refs = sorted({h["ref"] for h, _p in shut})
        nets = sorted({p.net for _h, p in shut})
        one = len(shut) == 1
        out.append(checklib.violation(
            SCRIPT, "warning", shut[0][0]["at"], "F.Mask",
            nets[0] if len(nets) == 1 else None, refs,
            f"solder mask covers the {'/'.join(nets)} ring"
            f"{'' if one else 's'} of {', '.join(refs)} on both sides: the "
            "screw head sits on mask, so the ring doesn't join that net to the "
            "case. Put F.Mask and B.Mask back on the pad's layers, or take the "
            "ring off if the case isn't meant to be joined",
            SOURCE, kind="screw_ring_masked", holes=len(shut)))
    return out, [h["ref"] for h, _p, _r in judged]


def edge_hull(pcb: Path):
    """Convex hull of every point drawn on Edge.Cuts (board and footprint
    graphics), or None when there are fewer than three."""
    import sexpdata
    from shapely.geometry import MultiPoint
    root = sexpdata.loads(pcb.read_text(encoding="utf-8"))
    pts: list[tuple[float, float]] = []

    def walk(n):
        if not geom._is_node(n):
            return
        head = str(geom._tok(n[0])) if n else ""
        if head.startswith(("gr_", "fp_")) and any(
                geom._is_node(k) and str(geom._tok(k[0])) == "layer"
                and any(str(geom._tok(x)) == "Edge.Cuts" for x in k[1:])
                for k in n[1:]):
            for k in n[1:]:
                if geom._is_node(k) and str(geom._tok(k[0])) in (
                        "start", "end", "mid", "center", "xy"):
                    v = geom._nums(k)
                    if len(v) >= 2:
                        pts.append((v[0], v[1]))
                elif geom._is_node(k) and str(geom._tok(k[0])) == "pts":
                    # (xy ..) points, and KiCad 8+'s (arc (start)(mid)(end))
                    for q in k[1:]:
                        if not geom._is_node(q):
                            continue
                        if str(geom._tok(q[0])) == "xy":
                            v = geom._nums(q)
                            pts.append((v[0], v[1]))
                        elif str(geom._tok(q[0])) == "arc":
                            for e in q[1:]:
                                v = geom._nums(e) if geom._is_node(e) else []
                                if len(v) >= 2:
                                    pts.append((v[0], v[1]))
            return
        for k in n[1:]:
            walk(k)
    walk(root)
    if len(pts) < 3:
        return None
    hull = MultiPoint(pts).convex_hull
    return hull if hull.area > 0 else None


def _fp_libs(pcb: Path) -> list[str]:
    """Every footprint's lib id, read from the file: BoardGeom keys parts by
    reference, and a board whose references it can't read ("?") keeps one."""
    return re.findall(r'^\s*\((?:footprint|module) "?([^"\s)]+)',
                      pcb.read_text(encoding="utf-8", errors="replace"), re.M)


def finger_rows(bg) -> dict[tuple[str, str], list]:
    """{(ref, layer): the pads that read as plated fingers at the board edge},
    of any length: the caller says how many make a row."""
    drilled = [p.center for p in bg.pads_of() if p.drill is not None]
    ring = bg.outline.exterior if not bg.outline.is_empty else None
    rows: dict[tuple[str, str], list] = {}
    if ring is None:
        return rows
    pads = {layer: [p for p in bg.pads_of(layer=layer)
                    if p.kind in ("smd", "connect") and not p.castellated]
            for layer in ("F.Cu", "B.Cu")}
    for layer, other in (("F.Cu", "B.Cu"), ("B.Cu", "F.Cu")):
        for p in pads[layer]:
            d = p.poly.distance(ring)
            if p.kind == "connect":
                # KiCad's edge-connector pad type: no paste, no doubt
                ok = d <= EDGE_CONNECT_MM
            else:
                # a plain SMD pad at the edge is a finger only with its twin
                # on the other side (a module soldered at the edge, a Pico,
                # has pads on one side)
                ok = d <= EDGE_TOUCH_MM and any(
                    math.dist(p.center, q.center) < 0.3 for q in pads[other]) \
                    and not any(math.dist(p.center, c) < 0.3 for c in drilled)
            if ok:
                rows.setdefault((p.ref, layer), []).append(p)
    return rows


def edge_finger_sets(bg) -> list[tuple[str, list]]:
    """(ref, its finger pads on both sides) of every edge connector the board
    itself is. An edge-card footprint's fingers may stop short of the edge
    (PCIe: 1.3 mm, for the bevel); a socket under such a name has no
    "connect" pads."""
    out: dict[str, list] = {}
    for ref, fp in bg.footprints.items():
        if _EDGE_FP.search(str(fp.get("lib") or "")):
            pads = [p for p in bg.pads_of(ref=ref) if p.kind == "connect"
                    and p.drill is None and not p.castellated]
            if len(pads) >= 2 and min(p.poly.distance(bg.outline.exterior)
                                      for p in pads) <= EDGE_CARD_MM:
                out[ref] = pads
    rows = finger_rows(bg)
    for ref in {r for (r, _), pads in rows.items()
                if len(pads) >= EDGE_FINGERS} - set(out):
        out[ref] = [p for (r, _), pads in rows.items() if r == ref
                    for p in pads]
    return sorted(out.items())


def finger_pads(pcb: Path) -> int:
    """How many gold-finger pads the board file has. A board geom cannot load
    is counted from its text: its edge-connector ("connect") pads."""
    try:
        return sum(len(p) for _, p in edge_finger_sets(geom.load_board(pcb)))
    except Exception:  # noqa: BLE001 - the order leg reads any board file
        return len(_CONNECT_PAD.findall(
            Path(pcb).read_text(encoding="utf-8", errors="replace")))


def edge_fingers(bg, pcb: Path) -> dict | None:
    """The longest row of plated fingers running to the board edge, per copper
    side, when one reaches EDGE_FINGERS; or an edge-card footprint."""
    for lib in _fp_libs(pcb):
        if _EDGE_FP.search(lib):
            ref = next((r for r, fp in bg.footprints.items()
                        if fp.get("lib") == lib), None)
            return {"ref": ref, "lib": lib, "fingers": None}
    best = None
    for (ref, layer), pads in finger_rows(bg).items():
        n = len(pads)
        if n >= EDGE_FINGERS and (best is None or n > best["fingers"]):
            best = {"ref": ref, "lib": bg.footprints.get(ref, {}).get("lib"),
                    "fingers": n, "layer": layer}
    return best


def _runs(outline, band, along_x: bool) -> list[tuple[float, float]]:
    """The runs (lo, hi) along an edge where OUTLINE fills BAND."""
    hit = outline.intersection(band)
    out = []
    for g in getattr(hit, "geoms", [hit]):
        if g.is_empty or g.area <= 0:
            continue
        x0, y0, x1, y1 = g.bounds
        out.append((x0, x1) if along_x else (y0, y1))
    out.sort()
    merged: list[list[float]] = []
    for lo, hi in out:
        if merged and lo <= merged[-1][1] + 0.05:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    return [(lo, hi) for lo, hi in merged]


def rail_tabs(outline) -> dict | None:
    """Mirrored tabs on two opposite edges (the docstring's `rail`), or
    None."""
    from shapely.geometry import box  # noqa: PLC0415
    if outline.is_empty:
        return None
    minx, miny, maxx, maxy = outline.bounds
    e = 0.05
    for along_x, lo_band, hi_band, length, edge_lo, edge_hi in (
            (True, lambda d: box(minx, miny + d, maxx, miny + d + e),
             lambda d: box(minx, maxy - d - e, maxx, maxy - d), maxx - minx,
             "bottom", "top"),
            (False, lambda d: box(minx + d, miny, minx + d + e, maxy),
             lambda d: box(maxx - d - e, miny, maxx - d, maxy), maxy - miny,
             "left", "right")):
        sides = []
        for band in (lo_band, hi_band):
            runs = _runs(outline, band(0.0), along_x)
            if len(runs) < 2 or any(hi - lo > TAB_MAX_FRAC * length
                                    for lo, hi in runs):
                break
            # the edge between the outer runs sits back by a tab's depth:
            # gone at TAB_MIN_DEPTH_MM, whole by TAB_MAX_DEPTH_MM
            span = (runs[0][1], runs[-1][0])
            def covered(d, band=band):
                return any(lo <= span[0] + 0.05 and hi >= span[1] - 0.05
                           for lo, hi in _runs(outline, band(d), along_x))
            if covered(TAB_MIN_DEPTH_MM) or not covered(TAB_MAX_DEPTH_MM):
                break
            sides.append(runs)
        else:
            a, b = sides
            if len(a) == len(b) and all(
                    abs(p[0] - q[0]) <= TAB_MIRROR_MM
                    and abs(p[1] - q[1]) <= TAB_MIRROR_MM
                    for p, q in zip(a, b)):
                return {"edges": [edge_lo, edge_hi], "tabs": len(a) * 2,
                        "runs_mm": [[checklib.rnd(lo), checklib.rnd(hi)]
                                    for lo, hi in a]}
    return None


def part_texts(bg, parts: Path | None) -> dict[str, str]:
    """ref -> its parts.json line's MPN and description, by the line's refs or
    by the footprint's LCSC number."""
    if parts is None:
        return {}
    path = parts / "parts.json" if parts.is_dir() else parts
    if not path.is_file():
        return {}
    by_ref, by_lcsc = {}, {}
    for line in bom_cpl._iter_part_lines(checklib.load_json(path, "parts")):
        text = " ".join(str(line.get(k) or "") for k in ("mpn", "description"))
        by_ref.update((ref, text) for ref in bom_cpl._line_refs(line))
        if line.get("lcsc"):
            by_lcsc[str(line["lcsc"])] = text
    out = {}
    for ref, fp in bg.footprints.items():
        lcsc = (fp.get("props") or {}).get("LCSC")
        text = by_ref.get(ref) or by_lcsc.get(str(lcsc))
        if text:
            out[ref] = text
    return out


def in_flex_zone(row: dict) -> dict:
    """The mlcc_flex_zone finding for one flex_zone.find row."""
    zone = flex_zone.FLEX_ZONE_MM
    where = []
    if row["edge_mm"] is not None and row["edge_mm"] < zone:
        where.append(f"{row['edge_mm']:.1f} mm from the board edge")
    if row["hole_mm"] is not None and row["hole_mm"] < zone:
        hole = row["hole"]
        where.append(f"{row['hole_mm']:.1f} mm from the wall of mounting hole "
                     + (hole["ref"] or "cut in Edge.Cuts at "
                        f"({hole['at'][0]:g}, {hole['at'][1]:g})"))
    if row["what"] == "mlcc":
        what, fix = f"ceramic capacitor ({row['chip']})", (
            "Move it out, cut a slot between them, or fit a smaller or "
            "soft-termination part")
        if row["lie"] == "across" and row["edge_mm"] < zone:
            fix += ("; it lies end-on to the edge, and turned a quarter it "
                    "takes less of the bend")
    else:
        what, fix = "BGA", "Move it out, or cut a slot between them"
    return checklib.violation(
        SCRIPT, "warning", [checklib.rnd(c) for c in row["at"]], row["layer"],
        None, [row["ref"]],
        f"{row['ref']}, a {what}, has a pad {' and '.join(where)}, inside the "
        f"{zone:g} mm where a board bends when it is broken from its panel or "
        f"screwed down: it can crack there. {fix}",
        SOURCE, kind="mlcc_flex_zone", edge_mm=row["edge_mm"],
        hole_mm=row["hole_mm"], zone_mm=zone)


def check(pcb: Path, constraints: dict | None = None,
          parts: Path | None = None, brief: Path | None = None
          ) -> tuple[list[dict], dict]:
    bg = geom.BoardGeom.from_file(pcb)
    estimated = bg.outline.is_empty
    if estimated:
        # an outline that doesn't close (a KiCad 5 arc geom can't read, a
        # hairline gap): the hull of every Edge.Cuts point stands in for it
        hull = edge_hull(pcb)
        if hull is None:
            raise checklib.CheckError(f"{pcb}: no Edge.Cuts outline")
        bg.outline = hull
    minx, miny, maxx, maxy = bg.outline.bounds
    w, h = maxx - minx, maxy - miny
    area = bg.outline.area
    holes = mounting_holes(bg)
    seen = {"outline_mm": [checklib.rnd(w), checklib.rnd(h)],
            "outline_estimated": estimated,
            "outline_area_mm2": checklib.rnd(area),
            "min_area_mm2": MIN_AREA_MM2, "min_side_mm": MIN_SIDE_MM,
            "mounting_holes": holes, "mounts_by": None}
    big = area >= MIN_AREA_MM2 or max(w, h) >= MIN_SIDE_MM
    seen["judged"] = big
    cap, pattern = outline_cap(constraints), hole_pattern(constraints)
    seen["outline_max_mm"] = cap
    seen["pattern_holes"] = len(pattern["holes"]) if pattern else None
    seen["washers"] = len(holes)
    seen["unfilled"] = sorted({z.net for z in bg.unfilled_zones() if z.net}) \
        if holes else []
    out = over_cap(bg, cap) if cap else []
    if pattern:
        out += pattern_mismatch(bg, pattern)
    out += under_washers(bg, holes, constraints, brief)
    out += tight_holes(bg, holes, constraints, brief)
    shut, seen["ground_rings"] = masked_rings(bg, holes, pcb)
    out += shut
    loose, plated = plated_no_net(bg, constraints)
    seen.update(plated)
    out += loose
    out += pins_not_plated(bg, holes)
    flex = flex_zone.find(bg, holes, part_texts(bg, parts))
    seen["flex_parts"] = [
        {k: row[k] for k in ("ref", "what", "chip", "soft", "edge_mm",
                             "hole_mm")} for row in flex["parts"]]
    out += [in_flex_zone(row) for row in flex["near"]]
    if big and not holes:
        out += no_holes(bg, pcb, constraints, seen)
    return out, seen


def no_holes(bg, pcb: Path, constraints: dict | None, seen: dict
             ) -> list[dict]:
    """no_mounting_holes, or [] and `mounts_by` in SEEN when the board is
    held another way."""
    minx, miny, maxx, maxy = bg.outline.bounds
    w, h, area = maxx - minx, maxy - miny, bg.outline.area
    dec = declared(constraints)
    if dec is not None:
        seen["mounts_by"] = {"by": dec["by"], "why": dec["why"],
                             "from": "constraints"}
        return []
    n_cast = castellation.count(pcb)
    if n_cast:
        seen["mounts_by"] = {"by": "castellated", "pads": n_cast,
                             "refs": castellation.refs(pcb)}
        return []
    if not seen["outline_estimated"]:
        tabs = rail_tabs(bg.outline)
        if tabs is not None:
            seen["mounts_by"] = {"by": "rail", "from": "edge tabs", **tabs}
            return []
    edge = edge_fingers(bg, pcb)
    if edge is not None:
        seen["mounts_by"] = {"by": "edge_card", **edge}
        return []
    return [checklib.violation(
        SCRIPT, "warning", (checklib.rnd((minx + maxx) / 2),
                            checklib.rnd((miny + maxy) / 2)),
        "Edge.Cuts", None, [],
        f"{w:.0f} x {h:.0f} mm board ({area:.0f} mm2) with no mounting hole: "
        "no MountingHole footprint, no lone M2-M5 hole and no round "
        "Edge.Cuts window. Add M2.5/M3 holes at the corners, or say how it "
        "mounts in constraints mechanical.mounting {by, why}",
        SOURCE, kind="no_mounting_holes", outline_mm=[checklib.rnd(w),
                                                      checklib.rnd(h)])]


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--constraints")
    ap.add_argument("--parts", help="parts dir or parts.json: a capacitor its "
                    "text calls soft-termination passes mlcc_flex_zone")
    ap.add_argument("--requirements", help="the brief, read for the screw "
                    "its mounting holes take (default: requirements.md beside "
                    "the board or above kicad/)")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    cons = checklib.load_json(args.constraints, "constraints") \
        if args.constraints else None
    brief = Path(args.requirements) if args.requirements else next(
        (d / "requirements.md" for d in (pcb.resolve().parent,
                                         pcb.resolve().parent.parent)
         if (d / "requirements.md").is_file()), None)
    if brief and not brief.is_file():
        raise checklib.CheckError(f"requirements not found: {brief}")
    vios, seen = check(pcb, cons, Path(args.parts) if args.parts else None,
                       brief)
    return checklib.report(
        SCRIPT, pcb, vios, checked=[seen],
        nothing_to_judge=None if vios or seen["judged"] or seen["washers"]
        or seen["outline_max_mm"] or seen["pattern_holes"]
        or seen["flex_parts"] or seen["plated_pads"] else
        f"the board is under {MIN_AREA_MM2:g} mm2 and {MIN_SIDE_MM:g} mm a "
        "side, too small to need mounting holes, and has no plated "
        "hole"), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python
"""rules_gen.py - constraints.json -> KiCad custom design rules + net classes (SPEC P5).

KiCad custom DRC rules (`.kicad_dru`) are the enforcement backbone: anything
expressible as a rule becomes a named DRC violation, so the standard DRC gate
(gate.py drc) carries it for free. This script emits:

  1. A `<board>.kicad_dru` = fab-floor BASELINE (from reference/jlc_capabilities.yaml
     for the board's layer count / copper weight - the weight is DERIVED from the
     stackup's own outer copper unless --copper-oz overrides, and an explicit
     mismatch against a named stackup is refused, T6 P5-1) + DESIGN rules from
     constraints:
       - power nets  -> minimum track width (IPC-2152 via check_current) per net,
         floored at the entry's min_width_mm; a "switch_node" entry also gets
         no-via, one-layer and keep-away rules, and (with --pcb) an undeclared
         regulator switch pin's net gets a width at its rating (#924, #923)
       - diff pairs  -> diff_pair_gap rule (and a clearance rule between the
         two nets when KiCad can't pair their names, as USB's _DP/_DM: #2047)
         + differential width (impedance.py +
         stackup); on an inner STRIPLINE layer (a pour on the layers above and
         below, from constraints planes) a layer-scoped width/gap solved with
         impedance.field_stripline (#323); any other inner layer keeps the
         `disallow track` guard (T6 P5-4)
       - high_speed impedance_ohm (single-ended) -> outer microstrip width as
         a fact, and a layer-scoped track_width rule per stripline layer
       - voltages / voltage_pairs -> named HV clearance rules from the IPC-2221
         table in check_creepage (T6 P5-3; carrier hand-authored these before)
       - net classes wider than the fab floor, Default included (the ones
         --pro writes, else those in the .kicad_pro beside the board) -> one
         `A.hasNetclass` clearance rule each, right after the baseline: the
         unconditioned floor would otherwise win over every class clearance
         in KiCad (#1563)
       - pours set wider than the fab floor -> one rule per net, name and
         layer, in ascending order with the class rules, so the wider of pour
         and class wins (#2358). KiCad's own 0.5 mm default counts only when
         constraints planes asks for it. With a filled board, KiCad refills a
         scratch copy with the new rules, and each connection that opens is a
         warning and a row in refill_opens
       - layout_limits -> the brief's own smallest gap and track replace the
         fab's in the floor rules, the .kicad_pro and --check-dru (#2358)
     Baseline rules are emitted FIRST and per-net rules LAST: when two rules of the
     same constraint type match one item, the LATER rule wins (LEARNINGS [drc]), so
     the specific per-net rule overrides the generic floor.
     Rules already in the --out-dru file whose names don't start with aiee_
     (hand-added, or an import's) are kept and reported as kept_rules: last
     again if they were last, else after the fab floors. An edit to an aiee_
     rule is lost.
     `--check-dru PATH` instead ASSERTS an existing DRU still carries the aiee_*
     fab-floor baseline (T6 P5-5, ladder row 160 - DRUs do get hand-edited).
     With --pro, a Default class raised by hand above what the last run wrote
     (noted at the top of the .kicad_dru) keeps its clearance (#2358).
  2. (optional, --pro) net classes written into `<board>.kicad_pro` net_settings:
     ONE POWER CLASS PER REQUIRED WIDTH (never one class at the widest - that put
     pd-trigger's 20 mA /VDD in the same 1.75 mm class as its 5 A VBUS and would
     have had Freerouting drive 1.75 mm traces into 0.6 mm pads; LEARNINGS
     2026-07-28 [routing][rules_gen][freerouting]; a plane_fed rail's class is
     sized for its taps, power_rules) and one class per differential
     impedance, assigned by netclass_patterns; plus board.design_settings.rules
     minimums and the fab-floor severities from lib/fabfloors.py - the same single
     source board_init writes, so the two files cannot disagree. These drive the
     router (S11) and placement; DRU is the DRC enforcer.
     Every net with an aiee_hv_* clearance rule is ALSO moved into a class carrying
     that clearance (a `_HV_<c>mm` variant of its power/diff class, or `HV_<c>mm`),
     and every class clearance is floored at the board's min_hole_clearance minus
     the class's via ring: the DSN export hands Freerouting netclasses only, so a
     DRU-only clearance cost PCB-0018 a 1 h route with 406 clearance errors.

With the board (--pcb, default the .kicad_pcb beside --pro), its pads add
neck-down rules where a power net meets pads narrower than its width
(neck_rules), and an HV clearance rule that a part's own pads break is a
warning and a row in hv_unmeetable_at_pads (#1641): DRC would fail on it
after routing, and no routing can fix it.

Conditions use `A.NetName == 'NET'` (NOT `A.Net`, which silently matches nothing -
LEARNINGS [drc]). kicad-cli auto-loads the .kicad_dru sitting next to the board.

I/O: SPEC section 6 - argparse, JSON to stdout or --out, exit 0/1/2, no interactivity.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import math
import re
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

import yaml

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import check_current  # noqa: E402  (required_width_mm)
import connkeep  # noqa: E402  (pluggable connectors' keep-outs, #2154)
import fabfloors  # noqa: E402  (the single source of fab minimums)
import fabmaterial  # noqa: E402  (which laminate: floors + order)
import fpwaivers  # noqa: E402  (vendor-geometry floors, #813)
import impedance as imp  # noqa: E402

REFERENCE = SCRIPTS.parent / "reference"
CAP_FILE = REFERENCE / "jlc_capabilities.yaml"
STACKUP_FILE = REFERENCE / "stackups.yaml"

# Copper finished thickness (mm) by weight, for IPC-2152 width scaling.
CU_OZ_MM = {1.0: 0.035, 0.5: 0.0175, 2.0: 0.070}


# --------------------------------------------------------------- reference data

def load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


# capability lookup lives in lib/fabfloors.py (board_init uses the same one)
capability_class = fabfloors.capability_class


# --------------------------------------------------------------- DRU rules

class Rule:
    """One .kicad_dru rule."""
    def __init__(self, name: str, constraint: str, minv: float | None = None,
                 condition: str | None = None, layer: str | None = None,
                 severity: str | None = None, extra: str | None = None,
                 comment: str | None = None):
        self.comment = comment
        self.name = name
        self.constraint = constraint
        self.minv = minv
        self.condition = condition
        self.layer = layer
        self.severity = severity
        self.extra = extra

    def render(self) -> str:
        lines = [f'# {ln}' for ln in (self.comment or "").splitlines()]
        lines.append(f'(rule "{self.name}"')
        if self.severity:
            lines.append(f'\t(severity {self.severity})')
        if self.layer:
            lines.append(f'\t(layer {self.layer})')
        if self.minv is not None:
            lines.append(f'\t(constraint {self.constraint} (min {self.minv:.4f}mm))')
        elif self.extra is not None:
            lines.append(f'\t(constraint {self.constraint} {self.extra})')
        else:
            lines.append(f'\t(constraint {self.constraint})')
        if self.condition:
            lines.append(f'\t(condition "{self.condition}")')
        lines.append(')')
        return "\n".join(lines)


class TextRule(Rule):
    """A rule another module renders whole (several constraints)."""
    def __init__(self, name: str, text: str):
        super().__init__(name, "")
        self.text = text

    def render(self) -> str:
        return self.text.rstrip("\n")


def baseline_rules(cap: dict) -> list[Rule]:
    """Fab-floor rules from a jlc_capabilities.yaml design-rule row.

    Minimums come from fabfloors.DRU_FLOOR_KEYS - the same map
    fabfloors.check_dru asserts against - so the writer and the checker
    cannot drift (T6 P5-5)."""
    def floor(name: str) -> float:
        return cap[fabfloors.DRU_FLOOR_KEYS[name]]

    r: list[Rule] = []
    r.append(Rule("aiee_track_width_floor", "track_width", floor("aiee_track_width_floor"),
                  condition="A.Type == 'track'"))
    r.append(Rule("aiee_clearance_floor", "clearance", floor("aiee_clearance_floor")))
    r.append(Rule("aiee_via_drill_floor", "hole_size", floor("aiee_via_drill_floor"),
                  condition="A.Type == 'via'"))
    r.append(Rule("aiee_via_diameter_floor", "via_diameter", floor("aiee_via_diameter_floor"),
                  condition="A.Type == 'via'"))
    r.append(Rule("aiee_annular_floor", "annular_width", floor("aiee_annular_floor"),
                  condition="A.Type == 'via'"))
    r.append(Rule("aiee_edge_clearance_floor", "edge_clearance", floor("aiee_edge_clearance_floor")))
    r.append(Rule("aiee_hole_to_hole_floor", "hole_to_hole", floor("aiee_hole_to_hole_floor")))
    r.append(Rule("aiee_silk_width_floor", "text_thickness", floor("aiee_silk_width_floor"),
                  condition="A.Type == 'text' && (A.Layer == 'F.Silkscreen' || A.Layer == 'B.Silkscreen')"))
    assert {x.name for x in r} == set(fabfloors.DRU_FLOOR_KEYS)
    if fabfloors.OUTER_CLEARANCE_KEY in cap:
        r.append(Rule(fabfloors.OUTER_CLEARANCE_RULE, "clearance",
                      fabfloors.outer_clearance(cap), layer="outer"))
    if fabfloors.INNER_HOLE_KEY in cap:
        r.append(Rule(fabfloors.INNER_HOLE_RULE, "hole_clearance",
                      float(cap[fabfloors.INNER_HOLE_KEY]), layer="inner"))
    return r


def tap_current_a(entry: dict) -> float:
    """What one track of a plane-fed rail carries: its declared
    tap_current_a, else the entry's per-via ampacity (check_current's
    default 0.5 A) - a tap feeds its pad through one via or the pour edge -
    and never more than the rail."""
    tap = entry.get("tap_current_a", entry.get("via_amps",
                                               check_current.VIA_AMPS_DEFAULT))
    return min(float(tap), float(entry["current_a"]))


def power_rules(constraints: dict, cu_mm: float) -> tuple[list[Rule], list[dict]]:
    """Per-power-net minimum track width from IPC-2152 (check_current).

    A plane_fed rail's trunk is its pour (constraints "planes"), so its
    tracks are taps: they are sized for tap_current_a, not the rail's
    current. One width per net at the full 5 A (2.38 mm on 1 oz) would sit
    on every stub into a 0.34 mm HTSSOP pin and is unmeetable; lite-main
    (hifi-receiver-2) declared its 5 A rails at 0.4-0.8 A to get the taps
    through, which hid the real current from every other check."""
    rules: list[Rule] = []
    facts: list[dict] = []
    plane_nets = {pl.get("net") for pl in constraints.get("planes", []) or []}
    for entry in constraints.get("power", []):
        net = entry["net"]
        cur = float(entry["current_a"])
        dt = float(entry.get("dt_c", 10.0))
        fact = {"net": net, "current_a": cur, "dt_c": dt}
        if entry.get("pulse"):
            # the width check_current asks of a pulsed rail (#2093), not the
            # width for its peak held for ever
            check_current.check_pulse(net, "pulse", entry)
            cur = fact["pulse_judged_a"] = round(
                check_current.judged_amps(entry, dt), 4)
        sized = cur
        if entry.get("plane_fed"):
            sized = min(tap_current_a(entry), cur)
            fact.update({"plane_fed": True, "tap_current_a": sized,
                         "trunk_width_mm": round(check_current.required_width_mm(
                             cur, dt, cu_mm), 4),
                         "plane_declared": net in plane_nets})
        w = check_current.required_width_mm(sized, dt, cu_mm)
        if entry.get("min_width_mm") is not None:
            # a stated floor (a switch node's 0.5 mm at 0.6 A): never under
            # the current's own width, and no dt_c to pick to reach it (#923)
            fact["declared_min_width_mm"] = float(entry["min_width_mm"])
            w = max(w, float(entry["min_width_mm"]))
        safe = re.sub(r"[^A-Za-z0-9]", "_", net).strip("_")
        rules.append(Rule(f"aiee_pwr_width_{safe}", "track_width", round(w, 4),
                          condition=f"A.NetName == '{net}' && A.Type == 'track'"))
        fact["min_width_mm"] = round(w, 4)
        facts.append(fact)
    return rules, facts


# --------------------------------------------------------------- board pads

def board_pads(pcb: Path | None):
    """geom.BoardGeom of the board rules_gen sizes for, or None."""
    if pcb is None or not Path(pcb).is_file():
        return None
    sys.path.insert(0, str(SCRIPTS / "lib"))
    import geom
    return geom.BoardGeom.from_file(pcb)


def neck_rules(bg, power_facts: list[dict], cap: dict
               ) -> tuple[list[Rule], list[dict]]:
    """A neck-down allowance where a power net meets pads narrower than its
    width rule: inside the courtyard of each footprint with such a pad, the
    net's tracks may narrow to the narrowest such pad's short side (floored
    at the fab's track width) - check_current's own pad-exit bound, a track
    no narrower than the copper it leaves. Emitted after the per-net width
    rules (the later rule wins). check_current still judges every neck: one
    longer than its 1 mm pad exit must carry the full width. Returns
    (rules, facts)."""
    rules: list[Rule] = []
    facts: list[dict] = []
    floor = float(cap["min_trace_width_mm"])
    for f in power_facts:
        net, w = f["net"], float(f["min_width_mm"])
        narrow: dict[str, float] = {}
        for p in bg.pads_of(net=net):
            short = min(p.size)
            if short < w - 1e-6:
                narrow[p.ref] = min(narrow.get(p.ref, short), short)
        for ref in sorted(narrow):
            neck = round(max(floor, min(narrow[ref], w)), 4)
            name = f"aiee_pwr_neck_{_safe(net)}_{_safe(ref)}"
            rules.append(Rule(name, "track_width", neck, condition=(
                f"A.NetName == '{net}' && A.Type == 'track' "
                f"&& A.intersectsCourtyard('{ref}')")))
            facts.append({"net": net, "ref": ref, "pad_short_mm":
                          round(narrow[ref], 4), "neck_mm": neck,
                          "width_mm": w, "rule": name})
    return rules, facts


SENSE_MARK = "aiee_sensew"  # route_critical.SENSE_MARK: its sense lines' marks


def sense_width_rules(constraints: dict, cap: dict, bg=None
                      ) -> tuple[list[Rule], list[dict]]:
    """The sense-line width rule (#1042). A power entry's sense_pads lines
    (route_critical lays each from its sense pad to its declared tap) carry
    a feedback divider's or SENSE pin's microamps, not the rail's current:
    the regulator notes ask for a short, thin trace (TI SNVA721A section
    2.5; LMR33630 SNVSAN3F section 10.1, a 100 kOhm RFBT; knowledge record
    buck-fb-route-rules). So the line's tracks, and only them, may run at
    the fab's minimum width: the rule holds a track of the net that lies
    wholly inside an aiee_sensew_* rule area, the mark route_critical draws
    a hair round each line it lays. A wider rail track is never enclosed.
    A line routed by hand that no entry declares (#1077: a shunt's lines
    into an amplifier) gets the rule too once sense_mark.py has marked it:
    with the board, a power net with a track inside a mark is a sense net.
    Emitted after the power width and neck rules (the later rule wins).
    check_current still judges the rail: it skips only the declared sense
    pads' own path. Returns (rules, facts)."""
    rules: list[Rule] = []
    facts: list[dict] = []
    floor = round(float(cap["min_trace_width_mm"]), 4)
    marked = set()
    if bg is not None:
        marks = [ra for ra in bg.rule_areas
                 if str(ra.get("name") or "").startswith(SENSE_MARK + "_")
                 and not ra["outline"].is_empty]
        for entry in constraints.get("power", []) or []:
            net = entry.get("net")
            if net and any(ly in ra["layers"] and ra["outline"].covers(t.poly)
                           for t in bg.tracks_of(net=net)
                           for ly in [t.layer] for ra in marks):
                marked.add(net)
    for entry in constraints.get("power", []) or []:
        if not entry.get("sense_pads") and entry.get("net") not in marked:
            continue
        net = entry["net"]
        name = f"aiee_sense_width_{_safe(net)}"
        rules.append(Rule(name, "track_width", floor, condition=(
            f"A.NetName == '{net}' && A.Type == 'track' "
            f"&& A.enclosedByArea('{SENSE_MARK}_*')"), comment=(
            f"{net}: its sense lines (route_critical's {SENSE_MARK}_* marks)"
            " carry microamps; a thin trace at the fab minimum")))
        facts.append({"net": net, "width_mm": floor, "rule": name,
                      "sense_pads": sorted(entry.get("sense_pads") or {}),
                      "marked": net in marked})
    return rules, facts


SWITCH_KEEP_AWAY_MM = 1.0   # switch_node.keep_away_mm default


def switch_node_rules(constraints: dict, bg, power_facts: list[dict],
                      cu_mm: float) -> tuple[list[Rule], list[dict], list[str]]:
    """Switch-node rules (#924, #923 point 6). A power entry with
    "switch_node" ({ref?, layer?, keep_away?, keep_away_mm?} or true) is a
    regulator's SW/LX net: one short run on the regulator's side, so
    rules_gen forbids vias on it and tracks on every other layer, and keeps
    its copper keep_away_mm from the pads of each keep_away ref (mic,
    antenna, crystal). Its width is the entry's own power rule (current_a,
    min_width_mm) and its neck stays the courtyard neck rule.

    With a board, a switch pin's net that no power entry names gets a width
    rule too, at the regulator's rated current at check_current's screen dT
    (the same entry check_current judges it by), so the router no longer
    lays it at signal width: inferred, warned, no via/layer rules - those
    need the designer's word. A switch pin on a part the table doesn't know
    is only warned. Returns (rules, facts, warnings); inferred facts are
    appended to power_facts so they get a net class."""
    rules: list[Rule] = []
    facts: list[dict] = []
    warnings: list[str] = []
    width_of = {f["net"]: f["min_width_mm"] for f in power_facts}
    rows = check_current.switch_rows()
    for entry in constraints.get("power", []) or []:
        sw = entry.get("switch_node")
        if not sw:
            continue
        sw = sw if isinstance(sw, dict) else {}
        net = entry["net"]
        pins = []
        if bg is not None:
            pins = [p for p in bg.pads_of(net=net)
                    if (p.ref == sw["ref"] if sw.get("ref") else
                        check_current.is_switch_pin(p, bg, rows))]
        ref = sw.get("ref") or (pins[0].ref if pins else None)
        layer = sw.get("layer") or next(
            (ly for p in pins for ly in p.layers if ly in ("F.Cu", "B.Cu")),
            "F.Cu")
        cond = f"A.NetName == '{net}'"
        safe = _safe(net)
        rules.append(Rule(f"aiee_sw_novia_{safe}", "disallow via",
                          condition=cond, comment=(
                              f"{net}: switch node{f' of {ref}' if ref else ''}"
                              f" - one run on {layer}, no vias, no other layer")))
        rules.append(Rule(f"aiee_sw_layer_{safe}", "disallow track",
                          condition=f"{cond} && A.Layer != '{layer}'"))
        away = float(sw.get("keep_away_mm", SWITCH_KEEP_AWAY_MM))
        keep = list(sw.get("keep_away") or [])
        for r in keep:
            if any(ch in r for ch in "*?"):
                raise SystemExit(f"power {net}: switch_node keep_away {r!r} "
                                 "is a wildcard; name each part")
            rules.append(Rule(f"aiee_sw_away_{safe}_{_safe(r)}", "clearance",
                              round(away, 4), condition=(
                                  f"{cond} && B.memberOfFootprint('{r}')")))
        if bg is not None and ref is None:
            warnings.append(f"{net} is declared a switch node but no pad on "
                            "it is a switch pin (SW/LX/PH or switch_nodes.yaml); name the "
                            "regulator in switch_node.ref")
        facts.append({"net": net, "ref": ref, "layer": layer,
                      "width_mm": width_of.get(net), "keep_away": keep,
                      "keep_away_mm": away if keep else None})
    if bg is None:
        return rules, facts, warnings
    entries = constraints.get("power", []) or []
    inferred, unrated = check_current.inferred_switch_entries(
        entries, bg, rows)
    for e in inferred:
        net = e["net"]
        w = round(check_current.required_width_mm(e["current_a"], e["dt_c"],
                                                  cu_mm), 4)
        rules.append(Rule(f"aiee_pwr_width_{_safe(net)}", "track_width", w,
                          condition=f"A.NetName == '{net}' && A.Type == 'track'",
                          comment=(f"{net}: {e['from_part']} ({e['part']})'s "
                                   f"switch node, inferred at its rated "
                                   f"{e['current_a']:g} A")))
        power_facts.append({"net": net, "current_a": e["current_a"],
                            "dt_c": e["dt_c"], "min_width_mm": w,
                            "inferred_switch_node": True,
                            "from_part": e["from_part"]})
        facts.append({"net": net, "ref": e["from_part"], "inferred": True,
                      "width_mm": w})
        warnings.append(f"{net} is {e['from_part']} ({e['part']})'s switch "
                        f"node and no power entry names it: sized for its "
                        f"rated {e['current_a']:g} A; declare it in power "
                        "with this board's current and switch_node")
    for u in unrated:
        warnings.append(f"{u['net']} is on {u['ref']}'s {u['pin']} pin, a "
                        "switch node with no power entry and a part "
                        "switch_nodes.yaml doesn't rate: declare it in power "
                        "with switch_node")
    return rules, facts, warnings


def _bga_refs(bg) -> list[str]:
    """Refs of the board's ball grids (none without a board)."""
    if bg is None:
        return []
    sys.path.insert(0, str(SCRIPTS / "lib"))
    import bgalib
    return [b.ref.replace("'", "") for b in bgalib.find_bgas(bg)]


def _pair_pad_refs(bg, pairs: list[dict]) -> dict[tuple[str, str], list[str]]:
    """Per diff pair (p, n), the refs of the parts its two nets' pads sit on
    (none without a board): the pair fans out to its pads there. Keyed by the
    nets: a board's pairs may share a base (three pairs called USB)."""
    if bg is None:
        return {}
    return {(dp["p"], dp["n"]): sorted({pd.ref.replace("'", "")
                                        for net in (dp["p"], dp["n"])
                                        for pd in bg.pads_of(net=net) if pd.ref})
            for dp in pairs}


def class_via_diameter(cap: dict) -> float:
    """Netclass via pad: the fab's minimum pad, raised so the minimum drill
    keeps the minimum annular ring. The shipped vendor rows already agree
    (test_fab #443); a workspace vendor file copied from a capability sheet
    may not (a 0.2032 pad on a 0.127 drill leaves 0.038, under a 0.0635
    ring floor)."""
    ring = float(cap.get("min_annular_ring_mm", 0.0))
    return round(max(float(cap["min_via_diameter_mm"]),
                     float(cap["min_via_drill_mm"]) + 2 * ring), 4)


def bga_rules(bg, cap: dict, stackup: dict | None = None
              ) -> tuple[list[Rule], list[dict]]:
    """The escape clearance inside each ball grid's courtyard (#325): the
    netclass clearance (hole clearance less the class via's ring) is wider
    than a 0.8 mm field's streets allow. Same geometry and rule text as
    route_escape (lib/bgalib) - one writer's rule is the other's. On an HDI
    build (#477) the via types' own floors come too, and each field gets the
    HDI line's track and clearance (lib/hdilib)."""
    sys.path.insert(0, str(SCRIPTS / "lib"))
    import bgalib
    import hdilib
    floors = {"track_width": cap["min_trace_width_mm"],
              "clearance": fabfloors.outer_clearance(cap),
              "via_diameter": cap["min_via_diameter_mm"],
              "via_drill": cap["min_via_drill_mm"],
              "annular": cap.get("min_annular_ring_mm", 0.0),
              "hole_clearance": float(cap.get("min_copper_to_hole_mm",
                                              KICAD_HOLE_CLEARANCE_MM))}
    rules: list[Rule] = []
    facts: list[dict] = []
    hdi = hdilib.is_hdi(stackup)
    caps = hdilib.load_hdi_caps() if hdi else {}

    def add_hdi(rows):
        for nm, constraint, value, cond in rows:
            rules.append(Rule(hdilib.HDI_RULE_PREFIX + nm, constraint, value,
                              condition=cond))

    if hdi:
        add_hdi(hdilib.via_type_rules(stackup, caps))
    bgas = bgalib.find_bgas(bg)
    free = set()
    if bgas and not hdi:
        import order_quote
        free = bgalib.free_fill_layers(
            order_quote.load_pricing(order_quote.PRICING))
    for b in bgas:
        fv = None if hdi else bgalib.fine_via(b, len(bg.copper_layers),
                                              cap, free)
        ep = bgalib.escape_params(b, {**floors, **fv} if fv else floors)
        pv = None
        if not fv and not hdi:      # route_escape's shrunk in-pad vias (#552)
            pv = bgalib.pad_via(b, len(bg.copper_layers), cap, free,
                                ep["via_size"])
            if pv and not bgalib.holds_pad_vias(bg, b, pv):
                pv = None
        name = bgalib.rule_name(b.ref)
        clr = float(caps["min_clearance_mm"]) if hdi else ep["clearance"]
        rules.append(Rule(name, "clearance", clr,
                          condition=bgalib.rule_condition(b.ref)))
        if fv or pv:    # route_escape's fine via (#1252): the same text
            rules.append(TextRule(bgalib.fine_rule_name(b.ref),
                                  bgalib.fine_rule(b.ref, fv or pv)))
        if hdi:
            add_hdi(hdilib.field_rules(b.ref, float(caps["min_trace_width_mm"]),
                                       clr, bgalib.rule_condition(b.ref)))
        facts.append({"ref": b.ref, "pitch_mm": b.pitch,
                      "clearance_mm": ep["clearance"],
                      "via_mm": [ep["via_size"], ep["via_drill"]],
                      "method": "underpad" if fv else ep["method"],
                      "rule": name,
                      **({"fine_via_rule": bgalib.fine_rule_name(b.ref)}
                         if fv or pv else {}),
                      **({"pad_via_mm": [pv["via_diameter"],
                                         pv["via_drill"]]} if pv else {})})
    return rules, facts


DIFF_SUFFIXES = [("_P", "_N"), ("_DP", "_DM"), ("+", "-"), ("_H", "_L")]


def detect_diff_pairs(constraints: dict) -> list[dict]:
    """Pair high_speed nets by name suffix. Returns [{p, n, base, impedance_ohm}]."""
    nets = [e["net"] for e in constraints.get("high_speed", [])]
    imp_of = {e["net"]: e.get("impedance_ohm") for e in constraints.get("high_speed", [])}
    pairs: list[dict] = []
    used: set[str] = set()
    # explicit diff_pairs section wins
    for dp in constraints.get("diff_pairs", []):
        if str(dp.get("kind", "")).lower() in ("sense", "kelvin", "dc_sense", "low_frequency"):
            # a DC shunt-sense pair: check_diffpair judges it as "routed
            # together"; it has no impedance, so no width or gap rule either
            used.update([dp["p"], dp["n"]])
            continue
        pairs.append({"p": dp["p"], "n": dp["n"], "base": dp.get("base", dp["p"]),
                      "impedance_ohm": dp.get("impedance_ohm", 90)})
        used.update([dp["p"], dp["n"]])
    for net in nets:
        if net in used:
            continue
        for pa, nb in DIFF_SUFFIXES:
            if net.endswith(pa):
                base = net[:-len(pa)]
                mate = base + nb
                if mate in nets and mate not in used:
                    z = imp_of.get(net) or imp_of.get(mate)
                    if z is None:
                        z = 90 if "USB" in base.upper() else 100
                    pairs.append({"p": net, "n": mate, "base": base,
                                  "impedance_ohm": int(z)})
                    used.update([net, mate])
                break
    return pairs


def _series_dielectric(stack: list[dict], a: int, b: int) -> tuple[float, float]:
    """(height, epsilon_r) of the dielectrics between stack rows a and b: the
    heights summed, epsilon_r as plies in series (h / sum(h_i / er_i))."""
    plies = [ly for ly in stack[a + 1:b] if ly["type"] != "copper"]
    h = sum(float(ly["thickness_mm"]) for ly in plies)
    if h <= 0:
        return 0.0, 4.5
    inv = sum(float(ly["thickness_mm"]) / float(ly.get("epsilon_r", 4.5))
              for ly in plies)
    return h, h / inv


def _gap_kind(stack: list[dict], a: int, b: int) -> str:
    """core | prepreg | "" for the gap between stack rows a and b, as
    geom.Stackup reads a board's: core only when every ply is core."""
    kinds = {ly["type"] for ly in stack[a + 1:b] if ly["type"] in ("core", "prepreg")}
    return "core" if kinds == {"core"} else "prepreg" if kinds else ""


def plane_layers(stackup: dict, constraints: dict) -> set[str]:
    """Copper layers that carry a pour: constraints planes' layers, else
    planes_gen's defaults (the 2nd and 3rd copper on 4+ layers)."""
    names = [ly["name"] for ly in stackup.get("stack", []) if ly["type"] == "copper"]
    planes = constraints.get("planes")
    if planes is None:
        return set(names[1:3]) if len(names) >= 4 else set()
    return {e.get("layer") for e in planes if e.get("layer")}


def stripline_layers(stackup: dict, constraints: dict) -> dict[str, dict]:
    """Inner signal layers that are stripline: a pour on the copper layer
    above AND below, none on the layer itself. Each maps to the geometry
    impedance.field_stripline takes: the trace sits on the dielectric it was
    etched on (h_base, the core; impedance.stripline_sides) and is embedded
    in the other (h_fill) - the same rule check_diffpair solves with."""
    stack = stackup.get("stack") or []
    rows = [i for i, ly in enumerate(stack) if ly["type"] == "copper"]
    names = [stack[i]["name"] for i in rows]
    pours = plane_layers(stackup, constraints)
    out: dict[str, dict] = {}
    for k in range(1, len(rows) - 1):
        name = names[k]
        if name in pours or names[k - 1] not in pours or names[k + 1] not in pours:
            continue
        up = (*_series_dielectric(stack, rows[k - 1], rows[k]),
              _gap_kind(stack, rows[k - 1], rows[k]))
        dn = (*_series_dielectric(stack, rows[k], rows[k + 1]),
              _gap_kind(stack, rows[k], rows[k + 1]))
        (hb, eb), (hf, ef) = imp.stripline_sides(up, dn)
        t = float(stack[rows[k]].get("thickness_mm")
                  or CU_OZ_MM.get(stack[rows[k]].get("copper_oz", 0.5), 0.0175))
        out[name] = {"h_base": round(hb, 4), "er_base": round(eb, 3),
                     "h_fill": round(hf, 4), "er_fill": round(ef, 3),
                     "t": t, "planes": [names[k - 1], names[k + 1]]}
    return out


def pair_gap(h: float, gap_floor: float = 0.0) -> float:
    """The gap a pair is drawn at before its width is solved: clamp(h, 0.13,
    0.30) (tight coupling), never under the fab's clearance `gap_floor`. A
    gap under the clearance is no pair a fab builds: on a board drawn in
    zones the fill shaves one side to the clearance, and the pair is
    unbalanced (issue #741, PCBWay 8L's 0.13 mm against 6 mil)."""
    return max(min(max(h, 0.13), 0.30), gap_floor)


def stripline_geometry(z_target: float, geo: dict, diff: bool,
                       floor: float = 0.0, gap_floor: float = 0.0) -> dict:
    """Width (and, for a pair, the gap) whose stripline impedance on `geo` is
    z_target. A pair's gap is pinned at clamp(h, 0.13, 0.30), h the thinner
    of the two dielectrics (h_base or h_fill, #663), the outer
    pairs' convention (tight coupling, a gap the fab draws; pair_gap: never
    under `gap_floor`, the fab's clearance, #741), and the width
    solved; when that width is under the fab floor the width is pinned at
    the floor and the gap solved instead (a thin prepreg makes a 100 ohm
    pair narrow: JLC's 6-layer L3 wants 0.078 mm at 0.13 mm)."""
    hb, hf, t = geo["h_base"], geo["h_fill"], geo["t"]
    eb, ef = geo["er_base"], geo["er_fill"]
    h_near = min(hb, hf)
    s = pair_gap(h_near, gap_floor) if diff else None
    key = "zdiff" if diff else "z0"

    def z_of(w: float, gap: float | None = s) -> float:
        return imp.field_stripline(w, hb, hf, t, eb, ef, gap)[key]

    # Z falls with width; a guess from the thinner side's height
    w = imp._secant_log(z_of, float(z_target), max(0.05, 0.8 * h_near), 0.02, 2.0)
    out = {"model": "stripline"}
    if w < floor:
        w = floor
        if diff:   # Zdiff grows with the gap: solve 1/Z, which falls
            s = imp._secant_log(lambda g: 1.0 / z_of(w, g), 1.0 / float(z_target),
                                s, 0.05, 1.0)
            out["gap_solved"] = True
        else:
            out["below_fab_floor"] = True
    out.update({"width_mm": round(w, 4),
                "zdiff_ohm" if diff else "z0_ohm": round(z_of(w, s), 2)})
    if diff:
        out["gap_mm"] = round(s, 4)
    return out


def _layer_tag(layer: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", layer.replace(".Cu", ""))


def _neckdown(cond: str, bga_refs: list[str] | None) -> str:
    """An impedance width rule's condition, minus the inside of every ball
    grid's courtyard: escape stubs neck down to the fab floor there (#325's
    dog-bones), as every BGA fan-out does, and the stripline width applies
    from the field's edge on."""
    if not bga_refs:
        return cond
    inside = " || ".join(f"A.intersectsCourtyard('{r}')" for r in bga_refs)
    return f"({cond}) && !({inside})"


def _width_window(w: float, floor: float, widest: float = 0.0) -> str:
    """track_width (min/opt/max) for an impedance-sized width: +-10 % (about
    +-6 % in Z), the minimum never under the fab floor, the maximum never
    under `widest`."""
    lo = max(floor, w * 0.9)
    hi = max(lo, w * 1.1, widest)
    return f"(min {lo:.4f}mm) (opt {w:.4f}mm) (max {hi:.4f}mm)"


def widest_outer_width(dp: dict, w: float, gap: float, strip: dict,
                       h: float, t: float, er: float) -> float:
    """The outer width that meets the pair's impedance at the widest centre
    pitch it is drawn at. A router holds one pitch on every layer: the widest
    of the outer one, the stripline layers' (`strip`, their solved geometry)
    and the pair's own gap_mm (route_critical.pair_layer_plan). Past the
    outer's own pitch the right track is wider than `w`. 1 um is added for
    rounding; 0.0 when no pitch is wider."""
    pitches = [g["width_mm"] + g["gap_mm"] for g in strip.values()
               if "width_mm" in g]
    own = dp.get("gap_mm")
    if own is not None and not imp.is_edge_gap(float(own), w):
        pitches.append(float(own))
    pitch = max(pitches, default=0.0)
    if pitch <= w + gap + 1e-4:
        return 0.0
    return imp.diff_pair_at_pitch(float(dp["impedance_ohm"]), h, t, er,
                                  pitch)[0] + 0.001


def kicad_pairs(p: str, n: str) -> bool:
    """Whether KiCad takes two nets as a differential pair. It goes by name
    only: past any trailing digits and underscores the last character is P
    in one and N in the other, or + and -, and the rest is the same. So
    USB's D_DP/D_DM (and CAN's _H/_L) are two plain nets to it, and no
    diff_pair_gap rule on them ever fires (#2047)."""
    def split(name: str) -> tuple[str, str, str]:
        body = name.rstrip("0123456789_")
        return body[:-1], body[-1:], name[len(body):]
    a, b = split(p), split(n)
    return (a[0], a[2]) == (b[0], b[2]) and {a[1], b[1]} in ({"P", "N"}, {"+", "-"})


# Centre-to-centre pitch above which a pair is wider than the pins it fans out
# to (0.4 to 0.8 mm), so it has to neck down to reach them.
NECK_PITCH_MM = 0.8


def pair_clearance_rule(name: str, dp: dict, gap: float,
                        fan_refs: list[str] | None, layer: str | None = None,
                        neck_w: float | None = None) -> Rule:
    """A pair's least gap as a clearance between its two nets' tracks, for a
    pair KiCad does not pair. Pads and vias are left out, as diff_pair_gap
    leaves them. A clearance rule is tried with its two items either way
    round, so a fan-out courtyard is left out for both. intersectsCourtyard
    takes in the whole track that touches the courtyard, so a long main run
    ending at a part would go unchecked end to end: with neck_w only a track
    narrower than it is left out there. The name matters:
    route_critical.parse_dru_rules skips aiee_diff_clr_*, since its readers
    would keep all copper this far from each of the two nets."""
    cond = (f"A.NetName == '{dp['p']}' && B.NetName == '{dp['n']}' && "
            "A.Type != 'Pad' && B.Type != 'Pad' && "
            "A.Type != 'Via' && B.Type != 'Via'")
    if fan_refs:
        for i in "AB":
            fan = " || ".join(f"{i}.intersectsCourtyard('{r}')" for r in fan_refs)
            cond += (f" && !(({fan}) && {i}.Width < {neck_w:.4f}mm)"
                     if neck_w else f" && !({fan})")
    return Rule(name, "clearance", round(gap, 4), condition=cond, layer=layer)


def diff_pair_rules(pairs: list[dict], stackup: dict, constraints: dict | None = None,
                    floor: float = 0.0, bga_refs: list[str] | None = None,
                    gap_floor: tuple[float, float] = (0.0, 0.0),
                    pad_refs: dict[tuple[str, str], list[str]] | None = None
                    ) -> tuple[list[Rule], list[dict]]:
    """diff_pair_gap rule + computed width/gap per pair (impedance.py).

    Outer layers: the solved gap is the rule's opt, its min 10 % under
    (never under the outer clearance), as on the stripline layers: a min
    of exactly the solved gap failed a router's grid rounding by 0.001 mm.
    The courtyards of the parts the pair's own pads sit on (pad_refs, by
    the pair's two nets) and of every ball grid are left out: the two tracks
    split to reach their pads there, as every fan-out does, and the pair's
    uncoupled-length budget is what bounds that split. Without the
    exclusion route_critical's DRC rollback ripped a routed USB pair at
    its two fan-outs (0.18 and 0.21 mm against 0.24).

    Inner layers: a stripline layer (stripline_layers: a pour above and
    below) gets its own solved width/gap as layer-scoped track_width and
    diff_pair_gap rules; any other inner layer keeps the guard (a named
    disallow-track), since nothing there is a reference to size against.
    A pair KiCad cannot pair by name (kicad_pairs: USB's _DP/_DM) also gets
    each gap's min as a clearance rule between its two nets, aiee_diff_clr_*
    (pair_clearance_rule): its diff_pair_gap rules never fire (#2047).
    The outer width gets a track_width rule too, aiee_diff_w_*_outer, left out
    in the same courtyards as the outer gap (#2107), and wide enough for the
    pair's widest pitch (widest_outer_width). intersectsCourtyard takes
    in the whole track that touches the courtyard, so a run with no joint
    between the pair's two parts is measured by check_diffpair only.
    gap_floor: (outer, inner) clearance no pair gap is drawn under."""
    rules: list[Rule] = []
    facts: list[dict] = []
    # outer microstrip: dielectric gap to the nearest inner plane + its er
    h, er, cu_oz = outer_microstrip_params(stackup)
    strip = stripline_layers(stackup, constraints or {})
    inner = [ly["name"] for ly in stackup.get("stack", [])
             if ly["type"] == "copper"][1:-1]
    for dp in pairs:
        w, gap = imp.diff_pair(float(dp["impedance_ohm"]), h,
                               imp.CU_OZ_MM.get(cu_oz, 0.035), er,
                               gap=pair_gap(h, gap_floor[0]))
        pinned = w < floor
        if pinned:   # under the fab's min trace: pin the width, solve the gap
            w, gap = imp.diff_pair(float(dp["impedance_ohm"]), h,
                                   imp.CU_OZ_MM.get(cu_oz, 0.035), er,
                                   width=floor)
        safe = re.sub(r"[^A-Za-z0-9]", "_", dp["base"]).strip("_")
        cond = f"A.NetName == '{dp['p']}' || A.NetName == '{dp['n']}'"
        # gap floor: a differential gap smaller than this is a skew/coupling
        # defect, outside the fan-outs at the pair's own pads
        fan = sorted(set((pad_refs or {}).get((dp["p"], dp["n"]), []))
                     | set(bga_refs or []))
        unpaired = not kicad_pairs(dp["p"], dp["n"])
        lo = max(gap_floor[0], gap * 0.9)
        rules.append(Rule(f"aiee_diff_gap_{safe}", "diff_pair_gap",
                          condition=_neckdown(cond, fan),
                          extra=f"(min {lo:.4f}mm) (opt {gap:.4f}mm)"))
        if unpaired:
            rules.append(pair_clearance_rule(
                f"aiee_diff_clr_{safe}", dp, lo, fan,
                layer="outer" if inner else None,
                neck_w=w * 0.9 if w + gap > NECK_PITCH_MM else None))
        # the solved width on F.Cu and B.Cu (#2107): a pair drawn at another
        # net's width there is off its impedance with DRC clean
        outer_w = Rule(f"aiee_diff_w_{safe}_outer", "track_width",
                       layer="outer", condition=_neckdown(cond, fan))
        rules.append(outer_w)
        layers: dict[str, dict] = {}
        for lname, geo in strip.items():
            try:
                g = stripline_geometry(float(dp["impedance_ohm"]), geo, diff=True,
                                       floor=floor, gap_floor=gap_floor[1])
            except (ValueError, RuntimeError, ZeroDivisionError) as e:
                layers[lname] = {"note": f"stripline not solved: {e}"}
                continue
            layers[lname] = g
            tag = _layer_tag(lname)
            rules.append(Rule(f"aiee_diff_w_{safe}_{tag}", "track_width",
                              layer=f'"{lname}"', condition=_neckdown(cond, bga_refs),
                              extra=_width_window(g["width_mm"], floor)))
            rules.append(Rule(f"aiee_diff_gap_{safe}_{tag}", "diff_pair_gap",
                              layer=f'"{lname}"', condition=_neckdown(cond, bga_refs),
                              extra=f"(min {g['gap_mm'] * 0.9:.4f}mm) "
                                    f"(opt {g['gap_mm']:.4f}mm)"))
            if unpaired:
                rules.append(pair_clearance_rule(
                    f"aiee_diff_clr_{safe}_{tag}", dp, g["gap_mm"] * 0.9,
                    bga_refs, layer=f'"{lname}"'))
        outer_w.extra = _width_window(w, floor, widest_outer_width(
            dp, w, gap, layers, h, imp.CU_OZ_MM.get(cu_oz, 0.035), er))
        # Inner-layer guard (T6 P5-4): an inner layer with no pour on both
        # sides has no geometry to solve, so a pair segment there is a NAMED
        # DRC violation instead of a silent impedance error. Layer
        # transitions via vias remain legal (vias are not tracks).
        unsized = [n for n in inner if n not in layers or "width_mm" not in layers[n]]
        if unsized and len(unsized) == len(inner):
            rules.append(Rule(f"aiee_diff_outer_only_{safe}", "disallow track",
                              layer="inner", condition=cond))
        else:
            for n in unsized:
                rules.append(Rule(f"aiee_diff_outer_only_{safe}_{_layer_tag(n)}",
                                  "disallow track", layer=f'"{n}"', condition=cond))
        f = {"pair": [dp["p"], dp["n"]], "impedance_ohm": dp["impedance_ohm"],
             "width_mm": w, "gap_mm": gap}
        if pinned:
            f["gap_solved"] = True
        if layers:
            f["layers"] = layers
        facts.append(f)
    return rules, facts


def pair_pitch_warnings(constraints: dict, facts: list[dict]) -> list[str]:
    """A diff_pairs `gap_mm` too small for the width and gap solved for that
    pair (impedance.pitch_problem, #1986). `facts` are diff_pair_rules'."""
    solved = {tuple(f["pair"]): f for f in facts}
    out = []
    for dp in constraints.get("diff_pairs") or []:
        f = solved.get((dp.get("p"), dp.get("n")))
        msg = f and imp.pitch_problem(dp, f["width_mm"], f["gap_mm"])
        if msg:
            out.append(msg)
    return out


def impedance_rules(constraints: dict, stackup: dict, pairs: list[dict],
                    floor: float = 0.0, bga_refs: list[str] | None = None
                    ) -> tuple[list[Rule], list[dict]]:
    """Single-ended high_speed nets with impedance_ohm: the outer microstrip
    width (a fact: the router's class is left to the board, RF boards draw
    their own) and, per stripline layer, a layer-scoped track_width rule.
    An inner layer with no solved stripline gets the same named guard as a
    diff pair (a disallow-track), so a run there is a DRC error instead of a
    silent impedance miss at the default width (#1108)."""
    in_pair = {n for dp in pairs for n in (dp["p"], dp["n"])}
    nets = [e for e in constraints.get("high_speed", [])
            if e.get("impedance_ohm") and e.get("net") not in in_pair]
    if not nets:
        return [], []
    h, er, cu_oz = outer_microstrip_params(stackup)
    t = imp.CU_OZ_MM.get(cu_oz, 0.035)
    strip = stripline_layers(stackup, constraints)
    inner = [ly["name"] for ly in stackup.get("stack", [])
             if ly["type"] == "copper"][1:-1]
    rules: list[Rule] = []
    facts: list[dict] = []
    by_z: dict[float, dict] = {}
    for e in nets:
        z = float(e["impedance_ohm"])
        if z not in by_z:
            w_out = imp.solve_width(z, h, t, er)
            sol = {"outer_width_mm": round(max(w_out, floor), 4), "layers": {}}
            if w_out < floor:   # a single line can't trade gap for width
                sol["outer_below_fab_floor"] = True
            for lname, geo in strip.items():
                try:
                    g = stripline_geometry(z, geo, diff=False, floor=floor)
                except (ValueError, RuntimeError, ZeroDivisionError) as ex:
                    sol["layers"][lname] = {"note": f"stripline not solved: {ex}"}
                    continue
                sol["layers"][lname] = g
            by_z[z] = sol
        facts.append({"net": e["net"], "impedance_ohm": z, **by_z[z]})
    # one rule per (impedance, layer): its nets ORed in the condition
    for z, sol in by_z.items():
        members = [f["net"] for f in facts if f["impedance_ohm"] == z]
        cond = " || ".join(f"A.NetName == '{n}'" for n in members)
        for lname, g in sol["layers"].items():
            if "width_mm" not in g:
                continue
            rules.append(Rule(f"aiee_z{_mm_tag(z)}_w_{_layer_tag(lname)}", "track_width",
                              layer=f'"{lname}"', condition=_neckdown(cond, bga_refs),
                              extra=_width_window(g["width_mm"], floor)))
        unsized = [n for n in inner if "width_mm" not in sol["layers"].get(n, {})]
        if unsized and len(unsized) == len(inner):
            rules.append(Rule(f"aiee_z{_mm_tag(z)}_outer_only", "disallow track",
                              layer="inner", condition=cond))
        else:
            for n in unsized:
                rules.append(Rule(f"aiee_z{_mm_tag(z)}_outer_only_{_layer_tag(n)}",
                                  "disallow track", layer=f'"{n}"', condition=cond))
    return rules, facts


# --------------------------------------------------------------- HV clearance

def _vtag(volts: float) -> str:
    """48.0 -> '48', 12.5 -> '12p5' (for rule names)."""
    return ("%g" % abs(volts)).replace(".", "p")


def _safe(net: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "_", net).strip("_")


def hv_clearance_mm(dv: float, coating: str) -> float:
    """Worst-case OUTER-layer IPC-2221 spacing for a dv-volt pair under
    `coating`: max over the track/via/zone row and the exposed-land row -
    the largest requirement check_creepage can adjudicate for any item
    pair, so one net-wide DRU value covers every combination. Table lives
    in check_creepage (single source - no numbers duplicated here)."""
    import check_creepage as cc
    rows = {cc.item_row("track", True, coating), cc.item_row("pad", True, coating)}
    return max(cc.row_clearance_mm(dv, r) for r in rows)


def hv_row_split_mm(dv: float, coating: str) -> tuple[float, float]:
    """(track/via/zone row, exposed-land row) outer IPC-2221 spacing for a
    dv-volt difference under `coating` - the two values check_creepage
    picks between per item pair. Inner layers use B1, never larger than
    either outer row, so the outer track row covers them."""
    import check_creepage as cc
    return (cc.row_clearance_mm(dv, cc.item_row("track", True, coating)),
            cc.row_clearance_mm(dv, cc.item_row("pad", True, coating)))


def voltage_rules(constraints: dict, cap: dict) -> tuple[list[Rule], list[dict]]:
    """HV clearance DRU rules from constraints voltages/voltage_pairs (T6
    P5-3 == P2-4, ladder rows 117/118 context).

    rules_gen previously never read `voltages`, so 48 V spacing on
    lumina-carrier was hand-authored into the DRU at P5 (L0 prose in P2
    recipes). Emits, AFTER the baseline (later-wins ordering):
      - one `aiee_hv_<V>v_<net>` clearance rule per net with |V| above the
        IPC-2221 threshold, conditioned on A.NetName only (clearance is
        pairwise, so a single-net condition enforces the net against
        everything - the shape carrier hand-wrote as HV_48V_clearance);
        sorted ascending by clearance so a pair matching two HV rules
        resolves to the LARGER value (later rule wins). When the
        exposed-land row is the larger one (soldermask: B4 tracks vs A6
        lands) the net rule carries the track row (fab floor at least)
        and an outer-layer `<rule>_land` carries the land row for gaps
        with a pad on either side - check_creepage's per-item split, so
        tented track gaps are not held to a pad's spacing.
      - one pair-scoped rule per explicit voltage_pairs entry (emitted
        last: an explicit pair OVERRIDES the derived per-net value, same
        semantics as check_creepage). A pair declared at or under the
        threshold between nets that carry a derived HV rule restores the
        baseline clearance for that pair - the check_creepage waiver,
        mirrored in the DRU (`aiee_hv_waived_*`).
    Severity stays error; the voltage is encoded in the rule name so P8
    triage can waive consciously. The pad-escape pre-check remains ladder
    row 117's separate item - not folded in here."""
    import check_creepage as cc
    coating = constraints.get("coating", "none")
    if coating not in cc.COATINGS:
        raise ValueError(f"unknown coating {coating!r} (use one of {cc.COATINGS})")
    vmap = cc.voltage_map(constraints)
    threshold = cc.HV_THRESHOLD_V
    rules: list[Rule] = []
    facts: list[dict] = []

    net_rules: list[tuple[float, Rule, dict]] = []
    hv_nets: set[str] = set()
    for net in sorted(n for n, v in vmap.items() if abs(v) > threshold):
        dv = abs(vmap[net])
        clr = hv_clearance_mm(dv, coating)
        name = f"aiee_hv_{_vtag(dv)}v_{_safe(net)}"
        track_clr, land_clr = hv_row_split_mm(dv, coating)
        fact = {"net": net, "voltage": vmap[net],
                "clearance_mm": round(clr, 4),
                "coating": coating, "rule": name}
        if land_clr > track_clr:
            # the exposed-land row (A6) is the larger one, so the net-wide
            # value would hold every tented track/via/zone gap to a pad's
            # number. Split it the way check_creepage adjudicates: the
            # net-wide rule at the track row (never under the fab floor),
            # plus an outer-layer rule at the land row for any gap with a
            # pad on either side.
            base = max(track_clr, fabfloors.outer_clearance(cap))
            land = f"{name}_land"
            net_rules.append((base, Rule(name, "clearance", round(base, 4),
                                         condition=f"A.NetName == '{net}'"),
                              {**fact, "track_clearance_mm": round(base, 4),
                               "land_rule": land}))
            net_rules.append((land_clr, Rule(
                land, "clearance", round(land_clr, 4), layer="outer",
                condition=(f"A.NetName == '{net}' && "
                           "(A.Type == 'Pad' || B.Type == 'Pad')")), None))
        else:
            net_rules.append((clr, Rule(name, "clearance", round(clr, 4),
                                        condition=f"A.NetName == '{net}'"),
                              fact))
        hv_nets.add(net)
    for clr, rule, fact in sorted(net_rules, key=lambda t: (t[0], t[1].name)):
        rules.append(rule)
        if fact is not None:
            facts.append(fact)

    for a, b, pv in cc.voltage_pair_list(constraints):
        if pv > threshold:
            clr = hv_clearance_mm(pv, coating)
            name = f"aiee_hv_{_vtag(pv)}v_{_safe(a)}__{_safe(b)}"
            waiver = False
        elif a in hv_nets or b in hv_nets:
            # explicit sub-threshold pair between derived-HV nets = waiver:
            # restore the fab-floor clearance for exactly this pair
            clr = fabfloors.outer_clearance(cap)
            name = f"aiee_hv_waived_{_safe(a)}__{_safe(b)}"
            waiver = True
        else:
            continue  # sub-threshold pair with no derived rule to override
        rules.append(Rule(name, "clearance", round(clr, 4),
                          condition=f"A.NetName == '{a}' && B.NetName == '{b}'"))
        facts.append({"pair": [a, b], "voltage": pv,
                      "clearance_mm": round(clr, 4), "coating": coating,
                      "rule": name, "waiver": waiver})
    return rules, facts


def package_rules(constraints: dict) -> tuple[list[Rule], list[dict]]:
    """Footprint-scoped clearance from constraints["package_ratings"]:
    [{"ref": "U2", "clearance_mm": 0.1, "why": "...", "layer": "F.Cu"}].

    The owner's statement that a part is rated for its nets at its own pin
    pitch (an LM5069's 48 V pin 0.2 mm from its neighbour, a 100 V 0402's
    0.4 mm pad gap). Emitted after the HV rules, so inside that one
    courtyard it wins over the net-wide IPC value; the condition has
    exactly the shape check_creepage honours as waiver_class
    "dru_footprint_scope" (pairs stay visible as warnings at P8). The
    courtyard form leaves zones out (#649): a pour under the part keeps
    the net-wide clearance."""
    rules: list[Rule] = []
    facts: list[dict] = []
    for e in constraints.get("package_ratings", []) or []:
        ref = str(e["ref"])
        if not re.fullmatch(r"[A-Za-z_]+[0-9]+", ref):
            raise ValueError(f"package_ratings: bad ref {ref!r}")
        clr = float(e["clearance_mm"])
        name = f"aiee_pkg_rating_{_safe(ref)}"
        # pads_only: just the part's own pads. A courtyard term also matches a
        # long track that starts inside it, and every fill it passes.
        term = "memberOfFootprint" if e.get("pads_only") else "intersectsCourtyard"
        # layer: the part's own copper side. The courtyard term is layer-blind,
        # so without it the rating also lowers the other outer layer under the
        # part, below the fab's outer floor (2 oz JLC: 0.15 mm on B.Cu).
        layer = e.get("layer")
        if layer is not None and layer not in ("F.Cu", "B.Cu"):
            raise ValueError(f"package_ratings {ref}: layer {layer!r} is not "
                             "F.Cu or B.Cu")
        cond = f"A.{term}('{ref}') && B.{term}('{ref}')"
        if term == "intersectsCourtyard":
            # #649: the courtyard also holds every pour under the part (a
            # PGND fill 0.2 mm from a 600 V drain patch passed DRC). The
            # rating is for the part's own pins and fanout, not for fills.
            cond += " && A.Type != 'Zone' && B.Type != 'Zone'"
        rules.append(Rule(name, "clearance", round(clr, 4),
                          condition=cond,
                          layer=f'"{layer}"' if layer else None))
        fact = {"ref": ref, "clearance_mm": round(clr, 4),
                "why": e.get("why", ""), "rule": name}
        if layer:
            fact["layer"] = layer
        facts.append(fact)
    return rules, facts


# the clearance rules this script writes from a voltage or a part's rating
PAD_GAP_RULES = ("aiee_hv_", "aiee_pkg_rating_")
DRC_EPSILON_MM = 0.0005         # KiCad's DRC lets a clearance miss by this


def _winning_clearance(rules: list[dict], a, b, gap: float) -> dict | None:
    """The clearance rule KiCad holds pads a and b of one footprint to: the
    last one in the file that matches. None when no rule does, or when a later
    rule this reader can't judge would let `gap` through."""
    import route_critical as rc

    def scope(fn, selector, pad):
        side = {"front": "F.Cu", "back": "B.Cu"}.get(fn)
        if side and not pad.on(side):
            return False
        return rc.dru_selector_matches(selector, pad.ref)

    for r in reversed(rules):
        layer = (r["layer"] or "").strip('"')
        if layer == "inner" or (layer.endswith(".Cu")
                                and not (a.on(layer) and b.on(layer))):
            continue
        holds = rc.dru_rule_holds(r["tree"], a, b, scope)
        if holds:
            return r
        if holds is None and r["min_mm"] <= gap + DRC_EPSILON_MM:
            return None
    return None


def hv_unmeetable_at_pads(bg, dru_text: str) -> list[dict]:
    """HV clearance rules that a part's own pads break (#1641): the rule asks
    for more than the gap between two pads of one footprint, so DRC fails
    however the board is placed and routed. One row per (part, rule), at its
    tightest pair. A package_ratings entry, a hand-added rule or a pad's own
    clearance that lets the gap through leaves nothing to say; a rating
    larger than the pads' gap is a row of its own."""
    import route_critical as rc
    rules = [{**r, "tree": rc.parse_dru_condition(r["condition"])}
             for r in rc.parse_dru_rules(dru_text)
             if r["constraint"] == "clearance"]
    limits = [r["min_mm"] for r in rules if r["name"].startswith(PAD_GAP_RULES)]
    if bg is None or not limits:
        return []
    # KiCad holds no clearance between the pads a net tie joins on purpose
    tied = [(t["ref"], set(g)) for t in bg.net_ties for g in t["groups"]]
    by_ref: dict[str, list] = {}
    for p in bg.pads_of():
        if p.ref and p.kind != "np_thru_hole" and p.clearance is None:
            by_ref.setdefault(p.ref, []).append(p)
    worst: dict[tuple[str, str], dict] = {}
    for ref, pads in by_ref.items():
        for i, a in enumerate(pads):
            for b in pads[i + 1:]:
                if (a.net or "") == (b.net or "") or \
                        not any(a.on(ly) and b.on(ly) for ly in ("F.Cu", "B.Cu")):
                    continue
                if any(ref == t and {a.number, b.number} <= g for t, g in tied):
                    continue
                gap = a.poly.distance(b.poly)
                if gap + DRC_EPSILON_MM >= max(limits):
                    continue
                r = _winning_clearance(rules, a, b, gap)
                if r is None or not r["name"].startswith(PAD_GAP_RULES) \
                        or gap + DRC_EPSILON_MM >= r["min_mm"]:
                    continue
                row = worst.setdefault((ref, r["name"]), {
                    "ref": ref, "rule": r["name"], "clearance_mm": r["min_mm"],
                    "gap_mm": math.inf, "pair_count": 0})
                row["pair_count"] += 1
                if gap < row["gap_mm"]:
                    row.update(gap_mm=gap, pads=[a.number, b.number],
                               nets=[a.net or "", b.net or ""])
    return [{**w, "gap_mm": round(w["gap_mm"], 4)}
            for _, w in sorted(worst.items())]


def unmeetable_words(rows: list[dict]) -> list[str]:
    """hv_unmeetable_at_pads as one warning a row."""
    out = []
    for w in rows:
        (pa, pb), (na, nb) = w["pads"], w["nets"]
        more = f" ({w['pair_count']} pad pairs in all)" if w["pair_count"] > 1 else ""
        fix = ("its package_ratings clearance_mm is larger than its pads allow"
               if w["rule"].startswith("aiee_pkg_rating_") else
               "rate the part in package_ratings if its datasheet allows this "
               "voltage at its pins, or pick a package with wider pads")
        out.append(f"{w['ref']}: rule {w['rule']} asks for {w['clearance_mm']:g} "
                   f"mm, and pads {pa} ({na or 'no net'}) and {pb} "
                   f"({nb or 'no net'}) are {w['gap_mm']:g} mm apart{more}, so "
                   f"DRC fails wherever it is placed: {fix}")
    return out


def _domain_expr(side: str, pats: list[str]) -> str:
    """(A.NetName == 'x' || A.NetName == '/usb/*'). KiCad's == takes * and ?
    (checked live), case-insensitively, so a glob can only catch more than
    check_isolation's, never less. It has no [..] set: refused, not misread."""
    for p in pats:
        if "[" in p or "'" in p:
            raise ValueError(f"isolation net pattern {p!r}: a DRU condition has "
                             "no [..] set and no quote; list the nets")
    return "(" + " || ".join(f"{side}.NetName == '{p}'" for p in pats) + ")"


def _mm_up(mm: float) -> float:
    """To the rule's 4 decimals, upward: a rule never sits under its table."""
    return math.ceil(round(mm * 1e4, 6)) / 1e4


def _hv_floor(hv_facts: list[dict], nets_a: list[str], nets_b: list[str]) -> float:
    """The largest HV clearance a barrier rule would override (the later rule
    wins, so it must carry it): a net-wide rule on a net of either domain, or
    a pair rule across the barrier. A waiver lowers nothing."""
    def hit(net, pats):
        return any(fnmatch.fnmatchcase(net, p) for p in pats)
    floor = 0.0
    for f in hv_facts:
        if f.get("waiver"):
            continue
        if "net" in f:
            on = hit(f["net"], nets_a + nets_b)
        else:
            a, b = f["pair"]
            on = (hit(a, nets_a) and hit(b, nets_b)) or (hit(a, nets_b) and hit(b, nets_a))
        if on:
            floor = max(floor, float(f["clearance_mm"]))
    return floor


def isolation_rules(constraints: dict, cap: dict, stackup: dict | None,
                    hv_facts: list[dict], bg=None) -> tuple[list[Rule], list[dict]]:
    """Barrier clearance from constraints `isolation` (#595), from the same
    isotables.requirement() numbers check_isolation judges with.

    One rule per barrier and layer class, scoped to the pair of domains, so a
    domain's own nets keep their ordinary spacing:
      aiee_iso_<barrier>_outer   the creepage requirement as a straight distance
      aiee_iso_<barrier>_inner   the inner rule (only with inner copper)
      aiee_iso_part_<ref>_<barrier>   a rated part's own pads, pad to pad only

    Slots: a DRU clearance is a straight distance and can't see a path round a
    slot, so the outer rule never takes slot credit: it's the full creepage
    number, which also keeps the gap honest for a slot that doesn't run past the
    copper. A board whose slot does earn the creepage declares
    slot_earns_creepage on the barrier; its rule drops to the clearance
    requirement, and check_isolation alone judges the creepage round the slot.

    The part exception goes only to a part whose declared rating covers the
    barrier: an unrated or short part stays flagged by DRC, as it is by
    check_isolation. It's memberOfFootprint, not the courtyard: a track through
    the courtyard is still a crossing. These rules follow the HV and package
    rules, so neither can lower a barrier inside a courtyard."""
    iso = constraints.get("isolation")
    if not iso:
        return [], []
    import check_isolation as ci
    import isotables
    domains = iso.get("domains") or {}
    barriers = iso.get("barriers") or []
    try:
        if not barriers:
            raise ci.CheckError("isolation.barriers must list at least one barrier")
        netmap = ci.domain_map(iso, sorted(bg.nets))[0] if bg is not None else None
        for b in barriers:
            ci._check_barrier(b, domains)
            for d in b["between"]:
                if not (domains[d] or {}).get("nets"):
                    raise ci.CheckError(f"isolation domain {d!r} needs nets")
        reqs = [isotables.requirement(b) for b in barriers]
    except (ci.CheckError, isotables.IsoTableError) as exc:
        raise ValueError(f"isolation: {exc}") from exc
    has_inner = bool(stackup) and sum(
        1 for ly in stackup["stack"] if ly["type"] == "copper") > 2
    span = ci.spanning_parts(bg, netmap) if bg is not None else None
    rated = iso.get("parts") or {}
    rules: list[Rule] = []
    part_rules: list[Rule] = []
    facts: list[dict] = []
    for b, req in zip(barriers, reqs):
        da, db = b["between"]
        nets_a, nets_b = domains[da]["nets"], domains[db]["nets"]
        cond = f"{_domain_expr('A', nets_a)} && {_domain_expr('B', nets_b)}"
        tag = _safe(str(b["name"]))
        hv = _hv_floor(hv_facts, nets_a, nets_b)
        cl, cr = req["clearance"], req["creepage"]
        slotted = bool(b.get("slot_earns_creepage"))
        table = cl if slotted else cr
        outer = _mm_up(max(table["mm"], hv))
        why = (f"barrier {b['name']} {da}/{db}, outer layers: "
               + (f"clearance {cl['mm']:.3f} mm, because slot_earns_creepage says a "
                  f"slot earns the creepage ({cr['mm']:.3f} mm); check_isolation "
                  "judges that path, DRC can't"
                  if slotted else
                  f"creepage {cr['mm']:.3f} mm as a straight distance, no slot credit; "
                  "a DRU clearance can't see a path round a slot")
               + f"\nbasis: {table['basis']}"
               + ("" if table["verified"] else "; table row or rule not read from a document")
               + (f"\nraised to the net's HV clearance {hv:.3f} mm" if hv > table["mm"] else ""))
        name = f"aiee_iso_{tag}_outer"
        rules.append(Rule(name, "clearance", outer, condition=cond, layer="outer",
                          comment=why))
        fact = {"barrier": b["name"], "between": [da, db], "rule": name,
                "layers": "outer", "clearance_mm": outer,
                "basis": table["basis"], "verified": bool(table["verified"]),
                "slot_earns_creepage": slotted, "hv_floor_mm": hv or None}
        facts.append(fact)
        if has_inner:
            r = req["inner"]
            inner = _mm_up(max(r["mm"], hv))
            name = f"aiee_iso_{tag}_inner"
            rules.append(Rule(
                name, "clearance", inner, condition=cond, layer="inner",
                # undeclared, the number is from memory and check_isolation only
                # warns on it; DRC says the same, and pours still keep it
                severity=None if r["declared"] or hv > r["mm"] else "warning",
                comment=f"barrier {b['name']} {da}/{db}, inner layers: solid "
                        f"insulation {r['mm']:.3f} mm\nbasis: {r['basis']}"))
            facts.append({"barrier": b["name"], "between": [da, db], "rule": name,
                          "layers": "inner", "clearance_mm": inner,
                          "basis": r["basis"], "verified": bool(r["verified"]),
                          "hv_floor_mm": hv or None})
        for ref, rating in sorted(rated.items()):
            if not re.fullmatch(r"[A-Za-z_]+[0-9]+", str(ref)):
                raise ValueError(f"isolation.parts: bad ref {ref!r}")
            if span is not None and not {da, db} <= set(span.get(ref, ())):
                continue
            short = ci.rating_shortfalls(rating, b, req)
            if short:
                fact.setdefault("parts_refused", []).append({"ref": ref, "shortfalls": short})
                continue
            floor = _mm_up(fabfloors.outer_clearance(cap))
            name = f"aiee_iso_part_{_safe(ref)}_{tag}"
            part_rules.append(Rule(
                name, "clearance", floor,
                condition=f"A.memberOfFootprint('{ref}') && B.memberOfFootprint('{ref}')"
                          f" && {cond}",
                comment=f"{ref}'s own pads across barrier {b['name']}: its declared "
                        f"rating covers it; source: {rating.get('source', 'none given')}"))
            fact.setdefault("parts_excepted", []).append({"ref": ref, "rule": name})
    return rules + part_rules, facts


def outer_microstrip_params(stackup: dict) -> tuple[float, float, float]:
    """(h, epsilon_r, outer_copper_oz) for outer-layer microstrip from a stackup.

    h = thickness of the dielectric between the outer copper and the next
    (reference) copper; er = its epsilon_r; oz = outer copper weight.
    """
    stack = stackup["stack"]
    outer_oz = stack[0].get("copper_oz", 1.0)
    # first dielectric after the top copper
    for layer in stack[1:]:
        if layer["type"] != "copper":
            return float(layer["thickness_mm"]), float(layer.get("epsilon_r", 4.5)), outer_oz
    return 0.2104, 4.05, outer_oz  # fallback (should not happen for >=2 copper)


# --------------------------------------------------------------- net classes

def _mm_tag(mm: float) -> str:
    """0.4 -> '0p4' (for class names)."""
    return ("%g" % round(mm, 4)).replace(".", "p")


def power_class_name(width_mm: float) -> str:
    """Class name for a power width: 1.75 -> 'Pwr_1p75mm'."""
    return f"Pwr_{_mm_tag(width_mm)}mm"


def net_classes(constraints: dict, power_facts: list[dict],
                diff_facts: list[dict], cap: dict,
                hv_facts: list[dict] | None = None
                ) -> tuple[list[dict], list[dict]]:
    """Build net_settings classes + netclass_patterns for the .kicad_pro.

    Power nets are bucketed BY THEIR OWN required width (one class per
    distinct width); a net whose IPC-2152 width is at or under the Default
    class width simply joins Default. Flattening every power net into one
    class at the widest width is a routing defect, not a conservatism: the
    netclass width is what the DSN export hands Freerouting, so a 20 mA rail
    inherited the 5 A trunk's 1.75 mm and could not enter its own pads.

    HV nets (voltage_rules facts) get the same treatment for clearance: each
    moves into a variant of the class it would otherwise have, at
    max(class clearance, its HV clearance). A pair-scoped HV rule raises both
    nets against everything - stricter than the DRU, never looser - and a
    waiver lowers nothing (a netclass cannot hold a per-pair value). The two
    nets of a diff pair take the same value so they stay in one class.
    """
    classes: list[dict] = []
    patterns: list[dict] = []

    def base_class(name: str, track: float, clearance: float,
                   dpw: float = 0.2, dpg: float = 0.25) -> dict:
        return {
            "name": name, "clearance": round(clearance, 4), "track_width": round(track, 4),
            "via_diameter": class_via_diameter(cap), "via_drill": cap["min_via_drill_mm"],
            "diff_pair_width": round(dpw, 4), "diff_pair_gap": round(dpg, 4),
            "diff_pair_via_gap": round(dpg, 4),
            "microvia_diameter": 0.3, "microvia_drill": 0.1, "line_style": 0,
            "bus_width": 12, "wire_width": 6,
            "pcb_color": "rgba(0, 0, 0, 0.000)",
            "schematic_color": "rgba(0, 0, 0, 0.000)",
        }

    default_track = default_class(cap)["track_width"]
    buckets: dict[float, list[dict]] = {}
    for f in power_facts:
        w = round(max(float(f["min_width_mm"]), default_track), 4)
        buckets.setdefault(w, []).append(f)
    for w in sorted(buckets):
        if w <= default_track + 1e-9:
            cname = "Default"          # thin rails need no wider class
        else:
            cname = power_class_name(w)
            # the fab floor, not a blanket 0.2: a power net that lands on a
            # fine-pitch part (CH224Q VBUS, 0.176 mm between pads) cannot
            # meet 0.2 at its own pads. Spacing a voltage needs comes from
            # voltages/voltage_pairs (the _HV_ variants below).
            classes.append(base_class(cname, w, fabfloors.outer_clearance(cap)))
        for f in buckets[w]:
            f["netclass"] = cname       # traceability in the JSON report
            f["class_width_mm"] = w
            patterns.append({"netclass": cname, "pattern": f["net"]})
    for f in diff_facts:
        cname = f"Diff{f['impedance_ohm']}"
        if not any(c["name"] == cname for c in classes):
            classes.append(base_class(cname, f["width_mm"], fabfloors.outer_clearance(cap),
                                      dpw=f["width_mm"], dpg=f["gap_mm"]))
        for n in f["pair"]:
            patterns.append({"netclass": cname, "pattern": n})

    hv: dict[str, float] = {}
    for f in hv_facts or []:
        if f.get("waiver"):
            continue
        for n in ([f["net"]] if "net" in f else f["pair"]):
            hv[n] = max(hv.get(n, 0.0), float(f["clearance_mm"]))
    for f in diff_facts:
        clr = max(hv.get(n, 0.0) for n in f["pair"])
        if clr:
            hv.update({n: clr for n in f["pair"]})
    by_name = {c["name"]: c for c in classes}
    by_name["Default"] = default_class(cap)
    assigned = {p["pattern"]: p for p in patterns}
    for net in sorted(hv):
        p = assigned.get(net)
        if p is None:
            p = assigned[net] = {"netclass": "Default", "pattern": net}
            patterns.append(p)
        base = by_name[p["netclass"]]
        clr = round(hv[net], 4)
        if clr <= base["clearance"] + 1e-9:
            continue
        prefix = "HV" if base["name"] == "Default" else base["name"] + "_HV"
        cname = f"{prefix}_{_mm_tag(clr)}mm"
        if cname not in by_name:
            by_name[cname] = {**base, "name": cname, "clearance": clr}
            classes.append(by_name[cname])
        p["netclass"] = cname
    for f in power_facts:
        f["netclass"] = assigned[f["net"]]["netclass"]
    used = {p["netclass"] for p in patterns}
    return [c for c in classes if c["name"] in used], patterns


# KiCad's own board-setup min_hole_clearance, which a project file carries
# unless someone sets it; hwde does not set it.
KICAD_HOLE_CLEARANCE_MM = 0.25


def hole_clearance_floor(cls: dict, hole_clearance: float) -> float:
    """Least class clearance that keeps a track laid at it outside the
    board's hole clearance of the class's own via: hole clearance minus the
    via ring. On 4layer_1oz (0.1016 clearance, 0.45/0.2 via) that is 0.125,
    not 0.1016, and Freerouting knows nothing of hole clearance."""
    ring = (cls["via_diameter"] - cls["via_drill"]) / 2
    return round(hole_clearance - ring, 4)


def default_class(cap: dict) -> dict:
    return {
        "name": "Default", "clearance": fabfloors.outer_clearance(cap),
        "track_width": max(cap["min_trace_width_mm"], 0.2),
        "via_diameter": class_via_diameter(cap), "via_drill": cap["min_via_drill_mm"],
        "diff_pair_width": 0.2, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25,
        "microvia_diameter": 0.3, "microvia_drill": 0.1, "line_style": 0,
        "bus_width": 12, "wire_width": 6,
        "pcb_color": "rgba(0, 0, 0, 0.000)", "schematic_color": "rgba(0, 0, 0, 0.000)",
    }


def pro_classes(pro: dict, classes: list[dict], cap: dict,
                default_mm: float | None = None) -> list[dict]:
    """The net classes update_pro writes into `pro`: Default and `classes`,
    each clearance raised to hole_clearance_floor (the floors being
    written win: the class floor must see this run's min_hole_clearance,
    not the one left in the file by the previous run); a Diff class no
    higher than its pair gap. default_mm: a Default raised by hand."""
    ds = (pro.get("board") or {}).get("design_settings") or {}
    hole_clr = float({**(ds.get("rules") or {}), **fabfloors.pro_rules(cap)}
                     .get("min_hole_clearance", KICAD_HOLE_CLEARANCE_MM))
    out = []
    for c in [default_class(cap)] + classes:
        floor = hole_clearance_floor(c, hole_clr)
        if c["name"].startswith("Diff"):
            # the pair's own gap is a clearance between its two nets
            floor = min(floor, c["diff_pair_gap"])
        out.append({**c, "clearance": max(c["clearance"], floor)})
    if default_mm is not None:
        out[0]["clearance"] = max(out[0]["clearance"], default_mm)
    return out


_HV_CLASS_RE = re.compile(r"(^|_)HV_[0-9p]+mm$")


def class_clearance_rules(classes: list[dict], cap: dict
                          ) -> tuple[list[Rule], list[dict]]:
    """One clearance rule per net class wider than the fab floor, Default
    included (#1563). aiee_clearance_floor has no condition, and in KiCad a
    matching custom rule wins outright: without these, every net class
    clearance in the .kicad_pro (0.2 mm on an LDO board's +5V/+3V3/GND
    over a 0.127 mm Default) was graded at the floor. `A.hasNetclass('X')`
    is the 9.0 manual's own net-class rule; sorted by ascending clearance
    so the widest matching class wins, as KiCad resolves net classes.
    Inserted right after the baseline, so every design rule after it (a
    footprint waiver, an HV pair, a package rating) still wins.

    Default counts as wider only above the clearance --pro itself gives it
    (the row's own, raised for the router), which no designer asked for.
    When it is, every other class above the floor needs its rule too, even
    one at or under Default: hasNetclass('Default') does not match a net
    in another class, so two such nets would still be graded at the floor.
    When it is not, a class at or under Default adds nothing.

    rules_gen's own HV classes (HV_<c>mm, <class>_HV_<c>mm) are carried
    by their aiee_hv_* rules, which know the pair and land splits. A
    class only above the inner floor (the outer floor already covers it)
    gets a `(layer inner)` rule. A zone's own connect_pads clearance gets
    its rule from zone_clearance_rules."""
    if not classes:
        return [], []
    inner = float(cap[fabfloors.DRU_FLOOR_KEYS["aiee_clearance_floor"]])
    outer = (fabfloors.outer_clearance(cap)
             if fabfloors.OUTER_CLEARANCE_KEY in cap else inner)
    default = next((float(c.get("clearance") or 0.0) for c in classes
                    if c.get("name") == "Default"), 0.0)
    bar = max(inner, round(pro_classes({}, [], cap)[0]["clearance"], 4))
    if default <= bar + 1e-9:
        bar = max(default, inner)
    rows = []
    for c in classes:
        name = str(c.get("name") or "")
        try:
            clr = round(float(c.get("clearance") or 0.0), 4)
        except (TypeError, ValueError):
            continue
        if (not name or _HV_CLASS_RE.search(name)
                or "'" in name or '"' in name or "\\" in name):
            continue
        if clr <= bar + 1e-9:
            continue
        layer = None if clr > outer + 1e-9 else "inner"
        rows.append((clr, name, layer))
    rules, facts = [], []
    seen: set[str] = set()
    for clr, name, layer in sorted(
            rows, key=lambda r: (r[0], r[1] != "Default", r[1])):
        rname = base = f"aiee_netclass_clr_{_safe(name) or 'class'}"
        k = 2
        while rname in seen:
            rname, k = f"{base}_{k}", k + 1
        seen.add(rname)
        rules.append(Rule(rname, "clearance", clr, layer=layer,
                          condition=f"A.hasNetclass('{name}')"))
        facts.append({"netclass": name, "clearance_mm": clr,
                      "layer": layer, "rule": rname})
    return rules, facts


# What KiCad gives a zone nobody set a clearance on (ZONE_SETTINGS): planes_gen
# leaves it there when the plan has no clearance, so 0.5 is no request.
KICAD_ZONE_CLEARANCE_MM = 0.5


def zone_clearance_rules(zones: list, planes: list[dict], floor: float
                         ) -> tuple[list[Rule], list[dict], list[dict]]:
    """One clearance rule per pour that asks for more than the fab floor
    (#2358) -> (rules, facts, zones still overridden). A zone's own
    connect_pads clearance counts in KiCad only when no custom rule matches,
    and aiee_clearance_floor always does, so a pour set to 0.3 mm filled at
    0.127. Keyed by net, name and layer; zones that share all three get the
    widest of their gaps. main sorts these in with the net class rules, so
    the wider of pour and class wins, and the design rules after them (HV, a
    footprint waiver, a package rating) still win over both.

    A zone at KiCad's own 0.5 mm default is left out and reported, unless a
    constraints `planes` entry for its net and layer says 0.5: a routed
    board's pours nearly all carry that number and nobody chose it."""
    said = {(p.get("net"), p.get("layer")) for p in planes
            if isinstance(p, dict) and p.get("clearance") is not None
            and abs(float(p["clearance"]) - KICAD_ZONE_CLEARANCE_MM) < 1e-9}
    want: dict[tuple[str, str, str], float] = {}
    over: list[dict] = []
    for z in zones:
        if z.clearance is None or z.teardrop or z.clearance <= floor + 1e-9:
            continue
        clr = round(z.clearance, 4)
        default = abs(clr - KICAD_ZONE_CLEARANCE_MM) < 1e-9
        plain = z.net and not re.search(r"""['"\\*?]""", z.net + z.name)
        left = [ln for ln in z.layers
                if not plain or (default and (z.net, ln) not in said)]
        for ln in z.layers:
            if ln not in left:
                key = (z.net, z.name, ln)
                want[key] = max(want.get(key, 0.0), clr)
        if left:
            over.append({"net": z.net, "name": z.name, "layers": left,
                         "clearance_mm": clr})
    rules, facts = [], []
    for (net, name, ln), clr in sorted(want.items(),
                                       key=lambda kv: (kv[1], kv[0])):
        rules.append(Rule(
            f"aiee_zone_clr_{_safe(name or net)}_{_safe(ln)}", "clearance",
            clr, layer=f'"{ln}"',
            condition=f"A.Type == 'Zone' && A.NetName == '{net}' "
                      f"&& A.Name == '{name}'"))
        facts.append({"net": net, "name": name, "layer": ln,
                      "clearance_mm": clr})
    return rules, facts, over


def copper_pieces(bg, net: str) -> list[dict]:
    """The net's copper as joined pieces, most parts first: members (pads,
    tracks and vias, by their place in the board file, so a refill keeps
    them), pads ("C202.2"), layers and at (a point on it)."""
    import shapely
    items = [(("pad", i), p.poly, set(p.layers), f"{p.ref}.{p.number}")
             for i, p in enumerate(bg.pads_of(net=net))]
    items += [(("track", i), k.poly, {k.layer}, None)
              for i, k in enumerate(bg.tracks_of(net))]
    items += [(("via", i), v.poly, set(v.layers), None)
              for i, v in enumerate(bg.vias_of(net))]
    items += [(None, poly, {ln}, None) for z in bg.zones_of(net)
              for ln, polys in z.fills.items() for poly in polys]
    top = list(range(len(items)))

    def find(i: int) -> int:
        while top[i] != i:
            top[i] = top[top[i]]
            i = top[i]
        return i

    tree = shapely.STRtree([it[1] for it in items])
    for i, it in enumerate(items):
        for j in tree.query(it[1], predicate="intersects"):
            if j > i and it[2] & items[j][2]:
                top[find(int(j))] = find(i)
    pieces: dict[int, dict] = {}
    for i, (member, poly, layers, pad) in enumerate(items):
        c = pieces.setdefault(find(i), {"members": set(), "pads": [],
                                        "layers": set(), "at": None})
        if c["at"] is None:            # its first pad, else track, via, fill
            pt = poly.representative_point()
            c["at"] = [round(pt.x, 3), round(pt.y, 3)]
        c["layers"] |= layers
        if member:
            c["members"].add(member)
        if pad and pad not in c["pads"]:
            c["pads"].append(pad)
    return sorted(pieces.values(), key=lambda c: -len(c["members"]))


def cut_off(saved, fresh, net: str) -> list[dict]:
    """Pieces of the net a refill leaves on their own: every piece but the
    largest that the saved copper joined to more than it holds now."""
    was = {m: c["members"] for c in copper_pieces(saved, net) for m in c["members"]}
    return [{"at": c["at"], "layers": sorted(c["layers"]), "pads": c["pads"]}
            for c in copper_pieces(fresh, net)[1:]
            if not c["members"]
            or any(was[m] - c["members"] for m in c["members"])]


def refill_opens(pcb: Path, pro: Path | None, dru_text: str) -> list[dict]:
    """Connections the board's saved copper has and a refill with dru_text
    loses, one row per net: a wider gap can cut a pour off a pad or split it
    (PCB-0007-A lost 4 ground connections at 0.33 mm). KiCad fills and counts
    on a scratch copy; the board is not touched. A connection open before the
    refill is not counted. Row: net, opened (how many more are open), pieces
    (cut_off: where the net came apart, with its pads), items (the two ends
    KiCad names for each)."""
    import kc
    counts: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="rules_gen_refill_") as td:
        copy = Path(td) / pcb.name
        shutil.copy2(pcb, copy)
        if pro is not None and pro.is_file():
            shutil.copy2(pro, copy.with_suffix(".kicad_pro"))
        copy.with_suffix(".kicad_dru").write_text(dru_text, encoding="utf-8")
        cli = kc.resolve_cli()
        for refill in (False, True):
            by_net: dict[str, list] = {}
            for v in kc.run_drc(cli, copy, refill=refill,
                                save_board=refill)["violations"]:
                if v.get("source") == "unconnected":
                    by_net.setdefault(v.get("net") or "", []).append(v)
            counts.append(by_net)
        before, after = counts
        nets = [n for n in sorted(after)
                if len(after[n]) > len(before.get(n, []))]
        boards = [board_pads(p) for p in (pcb, copy)] if nets else []

    def ends(v: dict) -> frozenset:
        return frozenset(i.get("uuid") for i in v.get("items") or [])

    out = []
    for net in nets:
        had = {ends(v) for v in before.get(net, [])}
        out.append({"net": net,
                    "opened": len(after[net]) - len(before.get(net, [])),
                    "pieces": cut_off(*boards, net),
                    "items": [[{"msg": i.get("msg"), "pos": i.get("pos")}
                               for i in v.get("items") or []]
                              for v in after[net] if ends(v) not in had]})
    return out


def refill_words(rows: list[dict], zone_facts: list[dict]) -> list[str]:
    """One warning per net of refill_opens."""
    words = []
    for r in rows:
        ends = [
            (", ".join(c["pads"][:6])
             + (f" and {len(c['pads']) - 6} more pads" if len(c["pads"]) > 6 else "")
             or "copper with no pad")
            + f" at {c['at'][0]:.2f}, {c['at'][1]:.2f} on {'/'.join(c['layers'])}"
            for c in r["pieces"]] or [
            " to ".join(str(i["msg"]) for i in v) for v in r["items"]]
        gaps = sorted({(f["layer"], f["clearance_mm"]) for f in zone_facts
                       if f["net"] == r["net"]})
        words.append(
            f"{r['net']}: a refill with these rules opens {r['opened']} "
            "connection(s) the saved copper has. Cut off: " + "; ".join(ends)
            + (". Its pours now keep "
               + ", ".join(f"{g:g} mm on {ln}" for ln, g in gaps)
               if gaps else "")
            + ". Join them with a track or via, or give the pour a smaller "
            "gap; kc.py drc --refill shows what is still open")
    return words


def brief_limits(cap: dict, limits: dict | None) -> tuple[dict, list[str]]:
    """The capability row with the brief's own smallest gap and track
    (constraints `layout_limits`) as its floors, and a warning for each one
    under the fab's, which stays (#2358)."""
    out, warn, limits = dict(cap), [], limits or {}
    for key, v, cap_keys in (
            ("clearance_mm", limits.get("clearance_mm"),
             ("min_clearance_mm", fabfloors.OUTER_CLEARANCE_KEY)),
            ("track_width_mm", limits.get("track_width_mm"),
             ("min_trace_width_mm",))):
        if v is None:
            continue
        for ck in cap_keys:
            if ck not in cap:
                continue
            if float(v) < float(cap[ck]) - 1e-9:
                warn.append(f"layout_limits {key} {float(v):g} mm is under the "
                            f"fab's {float(cap[ck]):g} mm ({ck}): the fab's "
                            "stays")
            out[ck] = max(float(cap[ck]), float(v))
    return out, warn


# A Default class raised by hand, told apart by what the last run wrote
_DEFAULT_NOTE = "# Default class clearance rules_gen wrote: "


def default_written(dru_text: str) -> float | None:
    """The Default clearance the last --pro run noted in the .kicad_dru."""
    m = re.search(rf"^{re.escape(_DEFAULT_NOTE)}([0-9.]+) mm$", dru_text, re.M)
    return float(m.group(1)) if m else None


def raised_default(pro: dict, wrote: float | None, now: float
                   ) -> tuple[float | None, str | None]:
    """-> (the Default clearance to keep, a warning). A Default over what the
    last run wrote was raised by hand and stays (#2358). With no note of that
    (the first run, an older file) the number may be KiCad's own 0.2 mm or
    another stackup's floor, so it is reset, and said."""
    cl = next((c for c in (pro.get("net_settings") or {}).get("classes") or []
               if isinstance(c, dict) and c.get("name") == "Default"), {})
    have = round(float(cl.get("clearance") or 0.0), 4)
    if have <= now + 1e-9:
        return None, None
    if wrote is None:
        return None, (f"the Default net class was at {have:g} mm and is now "
                      f"{now:g} mm. If {have:g} was meant, set it again: later "
                      "runs keep it")
    return (have, None) if have > wrote + 1e-9 else (None, None)


def pro_file_classes(pro_path: Path | None) -> list[dict]:
    """net_settings.classes of an existing .kicad_pro ([] when none)."""
    if pro_path is None or not Path(pro_path).is_file():
        return []
    try:
        pro = json.loads(Path(pro_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    cl = ((pro if isinstance(pro, dict) else {}).get("net_settings")
          or {}).get("classes") or []
    return [c for c in cl if isinstance(c, dict)]


def update_pro(pro_path: Path, classes: list[dict], patterns: list[dict],
               cap: dict, default_mm: float | None = None) -> None:
    """Read-modify-write the .kicad_pro: net_settings + design-rule minimums.

    Every class clearance is raised to hole_clearance_floor (the pro's own
    min_hole_clearance, else KiCad's 0.25 mm); a Diff class no higher than
    its pair gap. Keeps the rest of the (minimal, hand-rolled) pro intact -
    only touches net_settings, board.design_settings.rules and the fab-floor
    severities (LEARNINGS [kicad]: a minimal pro is the DRC authority; do not paste a
    full default blob). Floors + severities come from lib/fabfloors.py, the
    same source board_init writes, and are asserted after the merge."""
    pro = json.loads(pro_path.read_text(encoding="utf-8")) if pro_path.exists() else {}
    board = pro.setdefault("board", {})
    ds = board.setdefault("design_settings", {})
    # The floors being written win: the class floor below must see this run's
    # min_hole_clearance, not the one left in the file by the previous run.
    all_classes = pro_classes(pro, classes, cap, default_mm)
    pro["net_settings"] = {
        "classes": all_classes,
        "meta": {"version": 3},
        "net_colors": None,
        "netclass_assignments": None,
        "netclass_patterns": patterns,
    }
    ds["rules"] = {**(ds.get("rules") or {}), **fabfloors.pro_rules(cap)}
    ds["rule_severities"] = {**(ds.get("rule_severities") or {}),
                             **fabfloors.pro_rule_severities()}
    bad = fabfloors.check_pro(pro, cap)
    if bad:
        raise RuntimeError("project file would ship sub-fab floors: "
                           + "; ".join(bad))
    pro_path.write_text(json.dumps(pro, indent=2), encoding="utf-8")


# --------------------------------------------------------------- render / main

DRU_HEADER = ("(version 1)\n"
              "# Generated by hwde rules_gen.py from constraints + jlc_capabilities.\n"
              "# Baseline (fab floor) first, per-net design rules last (later rule wins).\n")


def unique_rule_names(rules: list[Rule]) -> list[dict]:
    """Give every rule its own name, in place. _safe folds every
    non-alphanumeric to '_', so A_SPK_L+ and A_SPK_L- both become
    aiee_pwr_width_A_SPK_L; the second and later of a name get _2, _3.
    Returns [{from, to}] for the report."""
    seen: set[str] = {r.name for r in rules}
    count: dict[str, int] = {}
    renamed: list[dict] = []
    for r in rules:
        n = count[r.name] = count.get(r.name, 0) + 1
        if n == 1:
            continue
        k = n
        while f"{r.name}_{k}" in seen:
            k += 1
        new = f"{r.name}_{k}"
        seen.add(new)
        renamed.append({"from": r.name, "to": new})
        r.name = new
    return renamed


def render_dru(rules: list[Rule]) -> str:
    return DRU_HEADER + "\n".join(r.render() for r in rules) + "\n"


def custom_rules(text: str) -> list[tuple[str, str, bool]]:
    """(name, text, trailing) of each rule in an existing DRU that rules_gen
    did not write (no aiee_ prefix): added by hand or by an import. text keeps
    the comment lines just above the rule. trailing: it sat after the last
    generated rule, so it won over all of them."""
    found: list[tuple[str, str, int]] = []  # name, text, position
    depth, pos, start, above, generated = 0, 0, 0, [], []
    for line in text.splitlines(keepends=True):
        bare = line.strip()
        if depth == 0 and (not bare or bare.startswith("#")):
            if bare.startswith(_DEFAULT_NOTE.strip()):
                pass
            elif bare and line not in DRU_HEADER.splitlines(keepends=True):
                above.append(line)
            elif not bare:
                above = []
            pos += len(line)
            continue
        if not bare.startswith("#"):
            quote = ""
            for i, ch in enumerate(line):
                if quote:
                    if ch == quote and line[i - 1] != "\\":
                        quote = ""
                elif ch in "\"'":
                    quote = ch
                elif ch == "(":
                    if depth == 0:
                        start = pos + i
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        form = text[start:pos + i + 1]
                        m = re.match(r"""\(rule\s+(?:"([^"]*)"|'([^']*)'|([^\s()]+))""", form)
                        if m:
                            name = next(g for g in m.groups() if g is not None)
                            if name.startswith("aiee_"):
                                generated.append(start)
                            else:
                                found.append((name, "".join(above) + form, start))
                        above = []
        pos += len(line)
    if depth:
        raise SystemExit(
            "the existing .kicad_dru has unbalanced parentheses or quotes, so "
            "its hand-added rules can't be read: fix it, or delete it")
    first, last = min(generated, default=None), max(generated, default=None)
    return [(n, t, first is not None and at > last) for n, t, at in found]


def keep_custom(dru_text: str, custom: list[tuple[str, str, bool]]) -> str:
    """dru_text with custom_rules() put back. A trailing rule goes last again;
    any other goes after the fab floors, so every design rule still wins."""
    early = "".join(t + "\n" for _, t, trailing in custom if not trailing)
    if early:
        at = max(end for _, end, name in fpwaivers._blocks(dru_text)
                 if name.startswith("aiee_") and name.endswith("_floor"))
        dru_text = dru_text[:at] + early + dru_text[at:]
    return dru_text + "".join(t + "\n" for _, t, trailing in custom if trailing)


def connector_rules(constraints: dict, bg) -> list[Rule]:
    """The rule that keeps every net but ground out of the areas a pluggable
    connector's standard hatches (lib/connkeep.py). keepout_gen draws them; a
    KiCad rule area can't let one net in, so the ban is here."""
    if bg is None or not (constraints.get("placement") or {}).get(
            "connector_keepouts", True):
        return []
    planned = connkeep.plan(bg)
    if not any(a["ground"] for a in planned["areas"]):
        return []
    nets = sorted(connkeep.let_in(bg, planned))
    refs = sorted({a["ref"] for a in planned["areas"] if a["ground"]})
    return [Rule(
        connkeep.RULE, "disallow track via zone",
        condition=" && ".join(
            [f"A.intersectsArea('{connkeep.GROUND}*')"]
            + [f"A.NetName != '{n}'" for n in nets]
            # KiCad 10.0.9 holds `zone` to rule areas too, and these overlap
            # one another: a pour has a net, a rule area has none
            + ["(A.Type != 'Zone' || A.NetName != '')"]),
        comment=f"only ground under {', '.join(refs)}: the areas keepout_gen "
                "draws from each connector's standard")]


def build(constraints: dict, cap: dict, stackup: dict, baseline_only: bool,
          bg=None) -> tuple[list[Rule], dict]:
    """bg: the board (geom.BoardGeom), when there is one: its pads give the
    neck-down rules and the power classes' clearance."""
    outer_oz = cap.get("outer_copper_oz", 1.0)
    cu_mm = CU_OZ_MM.get(outer_oz, 0.035)
    rules = baseline_rules(cap)
    # a vendor footprint's own pads to its own pegs (#813): after the fab
    # floors, before every design rule, so an HV or class rule still wins
    # only for the parts placed: a rule for a socket the board has not got
    # matches nothing, and check_dru_probe reports it. Read from placements,
    # which keeps every part where several share one ref.
    waivers = fpwaivers.rules(footprints=None if bg is None else
                              [p["lib"] for p in bg.placements])
    rules += [Rule(w["name"], w["constraint"], w["min_mm"], condition=w["condition"],
                   comment=w["comment"]) for w in waivers]
    report: dict = {"power": [], "diff_pairs": [], "classes": [], "patterns": [],
                    "hv_rules": [], "necks": [],
                    "footprint_waivers": [{k: w[k] for k in ("name", "footprint",
                                                             "min_mm", "issue")}
                                          for w in waivers]}
    if not baseline_only:
        pr, pf = power_rules(constraints, cu_mm)
        sr, sf, sw_warn = switch_node_rules(constraints, bg, pf, cu_mm)
        nr, nf = neck_rules(bg, pf, cap) if bg is not None else ([], [])
        snr, snf = sense_width_rules(constraints, cap, bg)
        pairs = detect_diff_pairs(constraints)
        floor = float(cap.get("min_trace_width_mm", 0.0) or 0.0)
        bga_refs = _bga_refs(bg)
        gap_floor = ((fabfloors.outer_clearance(cap), float(cap["min_clearance_mm"]))
                     if "min_clearance_mm" in cap else (0.0, 0.0))
        dr, df = diff_pair_rules(pairs, stackup, constraints, floor, bga_refs,
                                 gap_floor, _pair_pad_refs(bg, pairs))
        zr, zf = impedance_rules(constraints, stackup, pairs, floor, bga_refs)
        hr, hf = voltage_rules(constraints, cap)
        kr, kf = package_rules(constraints)
        br, bf = bga_rules(bg, cap, stackup) if bg is not None else ([], [])
        # HV and package-rating clearances stay last: KiCad's later rule
        # wins, and a courtyard's escape clearance must never undercut them
        ir, if_ = isolation_rules(constraints, cap, stackup, hf, bg)
        # switch-node width rules ride with the power widths (the necks
        # after them win in the courtyard); their via/layer/keep-away
        # rules come after the necks, before HV and isolation
        sw_width = [r for r in sr if r.constraint == 'track_width']
        sw_other = [r for r in sr if r.constraint != 'track_width']
        # the sense-line widths (#1042) come after the necks: they win
        # on the line's own tracks, inside its aiee_sensew_* marks
        rules += pr + sw_width + nr + snr + sw_other + dr + zr + br + hr + kr + ir
        rules += connector_rules(constraints, bg)
        report["package_rules"] = kf
        report["isolation_rules"] = if_
        report["necks"] = nf
        report["sense_widths"] = snf
        report["switch_nodes"] = sf
        report["switch_warnings"] = sw_warn
        report["pitch_warnings"] = pair_pitch_warnings(constraints, df)
        report["bga_escape"] = bf
        report["renamed_rules"] = unique_rule_names(rules)
        classes, patterns = net_classes(constraints, pf, df, cap, hf)
        report["power"] = pf
        report["diff_pairs"] = df
        report["impedance"] = zf
        report["stripline_layers"] = stripline_layers(stackup, constraints)
        report["classes"] = classes
        report["patterns"] = patterns
        report["hv_rules"] = hf
    return rules, report


_CU_LAYER_RE = re.compile(
    r'\(\s*\d+\s+"([A-Za-z0-9_.]+\.Cu)"\s+(?:signal|power|mixed|jumper)\b')


def _layer_count(args, stacks: dict) -> int:
    """Copper layers when --layers is not given. A fixed 4 wrote 4-layer
    impedance widths onto a 10-layer card without a word."""
    named = (stacks["stackups"].get(args.stackup) or {}).get("layers")
    if named:
        return int(named)
    pcb = Path(args.pcb) if args.pcb else (
        Path(args.pro).with_suffix(".kicad_pcb") if args.pro else None)
    if pcb is not None and pcb.is_file():
        n = len(set(_CU_LAYER_RE.findall(
            pcb.read_text(encoding="utf-8", errors="replace"))))
        if n:
            return n
    return 4


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--constraints", help="constraints.json (high_speed/power/diff_pairs)")
    ap.add_argument("--layers", type=int, default=None,
                    help="copper layers (default: the named stackup's, else "
                         "the board's own count, else 4)")
    ap.add_argument("--copper-oz", type=float, default=None,
                    help="outer copper weight (default: derived from the "
                         "stackup's own outer copper, like board_init; an "
                         "explicit value contradicting an explicitly named "
                         "stackup is refused)")
    ap.add_argument("--stackup", help="stackup name from stackups.yaml "
                    "(default: defaults[<layers>])")
    ap.add_argument("--out-dru", help="write the .kicad_dru here")
    ap.add_argument("--pro", help="also update this .kicad_pro (net classes + minimums)")
    ap.add_argument("--pcb", help="the board, for its pads: neck-down rules "
                    "where a power net meets pads narrower than its width "
                    "(default: the .kicad_pcb beside --pro, when there is one)")
    ap.add_argument("--baseline-only", action="store_true",
                    help="emit only the fab-floor baseline (for template generation)")
    ap.add_argument("--check-dru", metavar="PATH",
                    help="check an EXISTING .kicad_dru for the aiee_* fab-floor "
                         "baseline instead of generating (exit 1 on failures); "
                         "resolves the capability row from --layers/--stackup/"
                         "--copper-oz like generation does")
    ap.add_argument("--out", help="write the JSON report here instead of stdout")
    args = ap.parse_args(argv)

    try:
        # Stackup resolution FIRST: the copper weight (-> capability row and
        # every fab floor) is derived from it (T6 P5-1). rules_gen previously
        # defaulted --copper-oz to 1.0 REGARDLESS of --stackup, silently
        # selecting sub-fab 1-oz floors and double-width IPC-2152 power
        # classes on every 2-oz board - the exact defect family T1 killed in
        # board_init (board-setup.md's own step-3 command omits the flag).
        stacks = load_yaml(STACKUP_FILE)
        args.layers = args.layers or _layer_count(args, stacks)
        stk_name = args.stackup or stacks["defaults"].get(args.layers)
        stackup = stacks["stackups"].get(stk_name) if stk_name else None
        if stackup is not None and stackup.get("available") is False \
                and not args.baseline_only:
            ret = stackup.get("retired") or {}
            raise SystemExit(
                f"stackup {stk_name} is marked available: false in "
                f"stackups.yaml - {ret.get('reason', 'not offered by JLC')}; "
                f"use one of: {', '.join(ret.get('replacements') or []) or 'see stackups.yaml'}")

        derived_oz = None
        if stackup is not None:
            coppers = [ly for ly in stackup["stack"] if ly["type"] == "copper"]
            if coppers:
                derived_oz = float(coppers[0].get("copper_oz", 1.0))
        if args.copper_oz is not None and args.stackup and derived_oz is not None \
                and abs(args.copper_oz - derived_oz) > 1e-9:
            raise SystemExit(
                f"--copper-oz {args.copper_oz:g} contradicts stackup "
                f"{stk_name} (outer copper {derived_oz:g} oz). Drop the flag "
                f"- it is derived from the stackup - or pick the matching "
                f"stackup; a board must never quietly get another copper "
                f"weight's fab floors (T1)")
        outer_oz = args.copper_oz if args.copper_oz is not None else \
            (derived_oz if derived_oz is not None else 1.0)

        # Laminate: the named stackup's, checked against the board's own
        # stackup block when there is a board - a Rogers board must not get
        # FR-4 floors or FR-4 diff-pair geometry (SI-09 at design time).
        if stk_name and stackup is None and not args.baseline_only:
            why = fabmaterial.not_offered(fabmaterial.family_of_name(stk_name))
            raise SystemExit(f"stackup {stk_name!r} not in stackups.yaml"
                             + (f" - {why}" if why else ""))
        try:
            material = (fabmaterial.stackup_family(stackup)
                        if stackup is not None else fabmaterial.FR4)
        except fabmaterial.MaterialError as exc:
            raise SystemExit(f"stackup {stk_name}: {exc}") from exc
        board_pcb = Path(args.pcb) if args.pcb else (
            Path(args.pro).with_suffix(".kicad_pcb") if args.pro else None)
        if board_pcb is not None and board_pcb.is_file() \
                and fabmaterial.board_materials(board_pcb):
            board_mat = fabmaterial.board_family(board_pcb)
            if board_mat != material:
                hint = ""
                if not args.stackup:
                    same = [n for n, s in stacks["stackups"].items()
                            if s.get("available") is not False
                            and s.get("layers") == args.layers
                            and s.get("material_family") == board_mat]
                    hint = (f"; pass --stackup ({', '.join(same)})" if same
                            else "")
                raise SystemExit(
                    f"{board_pcb.name} is built on {board_mat} (its stackup "
                    f"block) but rules_gen resolved stackup {stk_name} "
                    f"({material}){hint}. Fab floors and impedance geometry "
                    "would be the wrong laminate's")
        try:
            cls, cap = fabfloors.profile(args.layers, outer_oz,
                                         material=material,
                                         vendor=fabfloors.vendor_of(stackup))
        except fabfloors.FabFloorError as exc:
            raise SystemExit(str(exc)) from exc

        constraints = {}
        if args.constraints:
            constraints = json.loads(Path(args.constraints).read_text(encoding="utf-8"))

        cap, limit_warnings = brief_limits(cap, constraints.get("layout_limits"))

        if args.check_dru:
            # T6 P5-5 (ladder row 160): assert a (possibly hand-edited) DRU
            # still carries the aiee_* fab floors. Read-only; exit 1 = the
            # named failures below, for the fix-loop / a later gate wiring.
            failures = fabfloors.check_dru(
                Path(args.check_dru).read_text(encoding="utf-8"), cap)
            result = {
                "script": "rules_gen", "mode": "check_dru",
                "status": "pass" if not failures else "fail",
                "dru": args.check_dru, "capability_class": cls,
                "copper_oz": outer_oz, "failures": failures,
                "warnings": limit_warnings,
            }
            out = json.dumps(result, indent=2)
            if args.out:
                Path(args.out).write_text(out, encoding="utf-8")
            else:
                print(out)
            return 0 if not failures else 1

        if stackup is None and not args.baseline_only:
            # only needed for diff pairs; fall back to the first AVAILABLE
            # stackup with a matching layer count, else the first available
            stackup = next(
                (s for s in stacks["stackups"].values()
                 if s.get("available") is not False
                 and s.get("layers") == args.layers),
                next(s for s in stacks["stackups"].values()
                     if s.get("available") is not False))

        pcb = Path(args.pcb) if args.pcb else (
            Path(args.pro).with_suffix(".kicad_pcb") if args.pro else None)
        if args.pcb and not pcb.is_file():
            raise SystemExit(f"--pcb not found: {pcb}")
        bg = None if args.baseline_only else board_pads(pcb)
        rules, report = build(constraints, cap, stackup or {}, args.baseline_only,
                              bg)
        # #1563: the net classes DRC grades must survive the fab floor: the
        # classes update_pro writes with --pro, else the ones already in the
        # .kicad_pro beside the board
        nc_facts: list[dict] = []
        zones_over: list[dict] = []
        zone_facts: list[dict] = []
        old_dru = (Path(args.out_dru).read_text(encoding="utf-8")
                   if args.out_dru and Path(args.out_dru).is_file() else "")
        wrote, kept_default, default_warning = default_written(old_dru), None, None
        if not args.baseline_only:
            if args.pro:
                pro_path = Path(args.pro)
                pro_now = (json.loads(pro_path.read_text(encoding="utf-8"))
                           if pro_path.is_file() else {})
                own = pro_classes(pro_now, [], cap)[0]["clearance"]
                kept_default, default_warning = raised_default(
                    pro_now, wrote, own)
                wrote = own
                pro_cls = pro_classes(pro_now, report["classes"], cap,
                                      kept_default)
            else:
                pro_cls = pro_file_classes(
                    pcb.with_suffix(".kicad_pro") if pcb is not None else None)
            ncr, nc_facts = class_clearance_rules(pro_cls, cap)
            floor_clr = max(
                float(cap[fabfloors.DRU_FLOOR_KEYS["aiee_clearance_floor"]]),
                fabfloors.outer_clearance(cap)
                if fabfloors.OUTER_CLEARANCE_KEY in cap else 0.0)
            zcr, zone_facts, zones_over = zone_clearance_rules(
                bg.zones_of() if bg is not None else [],
                constraints.get("planes") or [], floor_clr)
            n = len(baseline_rules(cap))
            # the last matching rule wins: ascending, so the widest does
            rules[n:n] = sorted(ncr + zcr, key=lambda r: r.minv)
            unique_rule_names(rules)
        dru_text = render_dru(rules)
        if wrote is not None:
            dru_text = dru_text.replace(
                DRU_HEADER, f"{DRU_HEADER}{_DEFAULT_NOTE}{wrote:g} mm\n", 1)
        custom = []
        if old_dru:
            custom = custom_rules(old_dru)
            dru_text = keep_custom(dru_text, custom)
        unmeetable = hv_unmeetable_at_pads(bg, dru_text)

        if args.out_dru:
            Path(args.out_dru).write_text(dru_text, encoding="utf-8")
        if args.pro and not args.baseline_only:
            update_pro(Path(args.pro), report["classes"], report["patterns"], cap,
                       kept_default)

        # a wider gap can cut a pour off a pad: ask KiCad before anyone
        # refills. Only a board whose pours are filled has copper to lose.
        opens, opens_note = [], None
        if (nc_facts or zone_facts) and any(z.filled for z in bg.zones_of()
                                            if not z.teardrop):
            try:
                opens = refill_opens(pcb, Path(args.pro) if args.pro
                                     else pcb.with_suffix(".kicad_pro"), dru_text)
            except Exception as exc:  # no kicad-cli, or a refill that fails
                opens_note = ("not checked whether a refill with these rules "
                              f"opens a connection: {str(exc)[:300]}")

        result = {
            "script": "rules_gen", "status": "pass",
            "capability_class": cls, "stackup": stk_name,
            "copper_oz": outer_oz, "material": material,
            "rule_count": len(rules),
            "rule_names": [r.name for r in rules],
            "renamed_rules": report.get("renamed_rules", []),
            "kept_rules": [n for n, _, _ in custom],
            "power": report["power"], "diff_pairs": report["diff_pairs"],
            "impedance": report.get("impedance", []),
            "stripline_layers": report.get("stripline_layers", {}),
            "hv_rules": report["hv_rules"],
            "footprint_waivers": report["footprint_waivers"],
            "isolation_rules": report.get("isolation_rules", []),
            "package_rules": report.get("package_rules", []),
            "hv_unmeetable_at_pads": unmeetable,
            "necks": report["necks"],
            "sense_widths": report.get("sense_widths", []),
            "switch_nodes": report.get("switch_nodes", []),
            "class_clearance_rules": nc_facts,
            "zone_clearance_rules": zone_facts,
            "zone_clearance_overridden": zones_over,
            "refill_opens": opens,
            "default_clearance_kept": kept_default,
            "warnings": limit_warnings
            + ([default_warning] if default_warning else [])
            + [
                f"{f['net']} is plane_fed but constraints planes has no pour "
                "for it: its taps are sized for the plane that isn't there"
                for f in report["power"]
                if f.get("plane_fed") and not f.get("plane_declared")]
            + report.get("switch_warnings", [])
            + report.get("pitch_warnings", [])
            + unmeetable_words(unmeetable)
            + refill_words(opens, zone_facts)
            + ([opens_note] if opens_note else []),
            "pcb": str(pcb) if bg is not None else None,
            "classes": [c["name"] for c in report["classes"]],
            "class_clearances": {c["name"]: c["clearance"]
                                 for c in report["classes"]},
            "out_dru": args.out_dru, "pro": args.pro if not args.baseline_only else None,
        }
        if not args.out_dru:
            result["dru"] = dru_text
        out = json.dumps(result, indent=2)
        if args.out:
            Path(args.out).write_text(out, encoding="utf-8")
        else:
            print(out)
        return 0
    except SystemExit as e:
        print(json.dumps({"script": "rules_gen", "status": "error", "error": str(e)}))
        return 2
    except Exception:
        print(json.dumps({"script": "rules_gen", "status": "error",
                          "error": traceback.format_exc()}))
        return 2


if __name__ == "__main__":
    sys.exit(main())

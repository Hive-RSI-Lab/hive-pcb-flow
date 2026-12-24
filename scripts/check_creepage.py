"""check_creepage.py - same-layer clearance for high-voltage nets (SPEC 6.3, P8).

One concern: IPC-2221 electrical conductor spacing. For every net pair sitting
more than 30 V apart - derived from constraints.json `voltages`, or declared
explicitly via `voltage_pairs` - every same-layer copper item pair (track
segment, via, pad, zone fill) must meet the IPC-2221 Table 6-1 clearance for
that voltage difference, with the table ROW adjudicated per item type and the
board's coating (see T2; LEARNINGS 2026-07-29 check_creepage entries).

Row adjudication (IPC-2221 6.3.4 - exposed lands do NOT fall back to B2):
    inner layer item                    -> B1 (always)
    outer, coating none:  track/via/zone-> B2   pad -> A6
    outer, soldermask:    track/via/zone-> B4   pad -> A6 (mask relief exposes lands)
    outer, conformal:     track/via/zone-> A5   pad -> A7
    outer, conformal, gap under a bottom-terminated body (below)
                          track/via/zone-> B4   pad -> A6
Pair requirement = max(row(item_a), row(item_b)). Every violating item pair is
reported (not just the worst per net pair - LEARNINGS 2026-07-29: worst-only
hid 216 siblings), spatially deduped at 0.1 mm and capped at 500 per
(net pair, layer).

Under the body (#1554): conformal coat does not flow under a QFN, DFN,
SON or LGA body, which stands about 0.05 mm off the board, so on a
conformal board a gap that runs under such a body is scored as uncoated
copper under soldermask (pad A6, track/via/zone B4), not A7/A5. The body
is check_wicking's: the hull of the part's Fab drawing, else its courtyard
less 0.25 mm; the package is told by check_wicking.body_class. Only a body
that both items reach under is judged; then a gap counts as under it when
either (a) the copper of both items under the body (each item clipped to
the hull) is closer than the uncoated requirement - the clipped path is
straight inside a convex hull, so it lies wholly under the body - or (b)
the gap's nearest path itself crosses the hull. Such a
finding carries under_body (the part's reference) and body_source; the
report lists the bodies it judged under under_bodies. A path that leaves
the body is scored whole on the uncoated row: no length weighting. Pins of
one footprint keep the land_pattern_pitch warning, now at the A6 figure.

Waiver class (T6, follows check_return_path's precedent): a violating PAD pair
whose two pads belong to ONE footprint is the vendor land pattern - unfixable
at layout (the P8 lumina-carrier digest hand-adjudicated exactly this class:
"0.200 mm is the inter-lead gap of the SOIC-8 that TI ships"). Emitted at
severity "warning" with waiver_class="land_pattern_pitch" and
same_footprint=true - never silently dropped; part-selection (P3) scope.

Board-rule class (the board's own .kicad_dru, read from the .kicad_pcb's
stem sibling the way kicad-cli loads it): a custom clearance rule scoped to
ONE footprint - e.g. `(condition "A.intersectsCourtyard('U301') &&
B.intersectsCourtyard('U301')")` - says the owner accepts that package's
rating for copper at its own pins (a 0.5 mm-pitch gate driver whose
switch-node pin sits 0.3 mm from its grounded pad). A violating item pair
is demoted to severity "warning" with waiver_class="dru_footprint_scope",
dru_rule and scope_ref - again never dropped - only when ALL of these hold:
  - the rule is a `clearance` rule with no (layer ...) clause, or one
    naming F.Cu or B.Cu (then it is honoured on that layer only), and its
    condition is nothing but `&&`-joined A./B. insideCourtyard,
    intersectsCourtyard, intersectsFrontCourtyard, intersectsBackCourtyard
    or memberOfFootprint terms naming one literal reference, plus optional
    `A.Type != 'Zone'` / `B.Type != 'Zone'` terms (then no zone is governed:
    rules_gen's package_ratings rules carry them, #649). Any other term
    (net names, ||, other !, wildcards) makes the rule unreadable here, so it
    is not honoured and the IPC verdict stands;
  - one item is a pad of that footprint, and the other is that
    footprint's pad or a track, via or zone - never another footprint's
    pad, so part-to-part spacing keeps the full IPC requirement;
  - for courtyard terms, both ends of the gap lie inside that footprint's
    declared courtyard (a missing courtyard honours nothing); for
    memberOfFootprint on both A and B, both items are its pads;
  - the gap still meets the rule's own minimum.
What the demotion trusts: the owner's statement that the package is rated
for these nets at its own pitch. It does not model KiCad's rule precedence:
a later, differently-conditioned clearance rule that KiCad would apply to the
same pair is not consulted.

Netless copper (#1585): copper on no net - a mounting pad, an orphaned
track or via, a stub left by a deleted net, a zone with no net - is still
copper, and it floats somewhere between the nets around it. Each listed net
above 30 V is swept against it as against a 0 V net (non-plated holes are
not copper and are skipped). A finding against it has other_net "" and
netless=true; its message says "netless copper".

Rule coverage (hv_net_unruled, #1585, warning): this check measures gaps
against IPC-2221, but routing is held by KiCad DRC, which only knows what
the board's .kicad_dru says. A net declared above 30 V that no net-wide
clearance rule holds to its own IPC figure can be routed at the default
clearance and pass DRC. For each listed net above 30 V on the board, the
rules read are clearance rules with no condition (they hold every net) or
whose condition is only `A.NetName == 'N'` or `B.NetName == 'N'` (KiCad
tries both orders), optionally `||`-joined over the same net, optionally
`&&`-joined with `(A.Type == 'Pad' || B.Type == 'Pad')` (a land rule).
The net name may carry KiCad's * and ? wildcards. On F.Cu and on B.Cu the
rule that holds is the last such rule in the file whose (layer ...) clause,
if any, reaches that layer (KiCad applies the last matching custom rule);
the smaller of the two must meet the net's outer track row (B2, B4 or A5
per coating) and, counting land rules too, its land row (A6 or A7); a
figure short of either, or a layer no rule reaches, names the gap. What
this does not read: netclass clearances in .kicad_pro, rules with any
other term (NetClass, Type == 'track', a footprint), which are skipped even
when KiCad would apply them after, and pair rules, which hold only that
pair. rules_gen.py's voltage_rules output always passes. With no .kicad_dru
beside the board, not_judged says so once instead.

Thin margin (hv_margin_thin, #1585, warning): a gap that meets its
requirement by less than the etch tolerance (--etch-tolerance, default
0.05 mm; 0 turns it off) passes today and fails once copper etches that
much wide. The requirement is the binding figure: the IPC row the sweep
already uses, or the board's DRU rule when that is larger. The DRU rule is
the last rule in the file, read the way hv_net_unruled reads them plus
pair rules (`A.NetName == 'a' && B.NetName == 'b'`, or that written out
both ways round), that holds the two nets on that layer; land rules count
only when one item is a pad. A gap under the IPC figure is a creepage
error and is not reported again here; a gap under a larger DRU figure but
over IPC is reported here as already under (KiCad DRC flags it too). Outer
layers only (inner copper is not exposed to etch spread the same way), and
pins of one footprint are skipped: that is the vendor's land pattern. One
warning per (net pair, layer), at the gap with the least margin: fields
required_mm (binding figure), ipc_mm, margin_mm, etch_tolerance_mm,
thin_count (thin gaps on that layer), thin_at (the first 20 gap
positions, thinnest first), dru_rule when the board rule binds, and
rule_within_tolerance naming a board rule that itself sits less than the
tolerance over IPC (rules_gen writes its HV rules at exactly the IPC
figure, so every gap routed to them is thin; the message says to raise
the rule). The per-pair summary counts margin_thin; min_gap_mm still
looks only as far as the largest IPC requirement.

Negative returns (creepage_return_negative, #1585, warning): a listed net
declared below 0 V that is in fact a return makes every 0 V/negative
difference wrong. It is flagged when its name reads as a ground or return
(check_ratings' ground names, plus a signed rail's return such as
-48V_RTN; VSS* is not one, it names a real negative rail), or when it
joins such a net at DC through up to four two-pin links: a 0 ohm
resistor, an inductor, ferrite bead, fuse or net tie (refs L, FB, F, NT),
or a jumper (JP, SJ, SB) whose footprint or value says bridged or closed.
The finding names the parts in via.

The corpus carries no >30 V nets, so this check is clean on all goldens; supply
voltages via constraints.json to exercise it (synthetic HV fixtures are tested).

What it can't judge it says (#601). A net outside `voltages` is read as 0 V, so
an unlisted 48 V net is never swept against its neighbours: not_judged names
any unlisted net whose name reads above 30 V, any unlisted supply (a RAIL_RE
name, a power[] entry, a pour) whose voltage nothing states, and any listed
>30 V net or voltage_pairs net not on the board. With no pair over 30 V at all
the report says nothing_to_judge. None of this is a finding: the name is a
reason to declare the voltage, not evidence of a gap.

CLI: --pcb board.kicad_pcb --constraints constraints.json
     [--coating {none,soldermask,conformal}] [--etch-tolerance MM]
     [--out report.json]
     exit 0/1/2 per SPEC section 6.

constraints.json inputs:
    {"voltages": [{"net": "HV+", "voltage": 400}, ...],
     "voltage_pairs": [{"a": "/TAP_A1", "b": "/TAP_A2", "voltage": 114}, ...],
     "coating": "none" | "soldermask" | "conformal"}
Nets not listed in `voltages` are treated as 0 V. `voltage_pairs` declares a
DIFFERENTIAL requirement between two named nets regardless of their node
voltages (a bridge/AC input that node voltages cannot express); an explicit
pair overrides the `voltages`-derived difference for that net pair - INCLUDING
a pair declared <= 30 V, which WAIVES the derived check for that pair (the
waiver is recorded in skipped_low_voltage_pairs).
A pair declared BELOW the larger declared node voltage of its own two nets
(pair-scoped or waived alike) raises a `creepage_pair_understated` warning
unless the entry carries a `"why"` string (#651): the override would
otherwise relax the spacing with nothing on record to say it is safe.
`--coating` overrides the constraints key; default "none".
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from shapely import affinity
from shapely.geometry import LineString
from shapely.ops import nearest_points
from shapely.strtree import STRtree

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import checklib  # noqa: E402
import geom  # noqa: E402
from check_mate_pins import RAIL_RE  # noqa: E402
from check_ratings import (  # noqa: E402
    SIGNAL_WORDS, base_net, is_ground, volts_from_name)
from checklib import CheckError, violation  # noqa: E402

SCRIPT = "check_creepage"
HV_THRESHOLD_V = 30.0          # IPC-2221 only regulates spacing above this
BAND_UPPER_V = [15, 30, 50, 100, 150, 170, 250, 300, 500]

# IPC-2221B Table 6-1, all seven rows (mm), band upper bounds as above.
# 51-100 / 101-150 V cells machine-verified 2026-07-29 (ema-eda, Altair Pollex
# quoting 6.3.4, protoexpress - LEARNINGS entry); full grid re-verified
# 2026-08-06 against ema-eda.com/ema-resources/blog/
# pcb-clearance-and-creepage-distance-table/ (agrees on every shared cell).
#   B1 internal conductors
#   B2 external, uncoated, <= 3050 m elevation
#   B3 external, uncoated, > 3050 m elevation
#   B4 external, permanent polymer coating (any elevation)
#   A5 external, conformal coating over the assembly
#   A6 external component lead/termination, uncoated
#   A7 external component lead/termination, conformal coated
ROW_TABLE = {
    "B1": [0.05, 0.05, 0.10, 0.10, 0.20, 0.20, 0.20, 0.20, 0.25],
    "B2": [0.10, 0.10, 0.60, 0.60, 0.60, 1.25, 1.25, 1.25, 2.50],
    "B3": [0.10, 0.10, 0.60, 1.50, 3.20, 3.20, 6.40, 12.5, 12.5],
    "B4": [0.05, 0.05, 0.13, 0.13, 0.40, 0.40, 0.40, 0.40, 0.80],
    "A5": [0.13, 0.13, 0.13, 0.13, 0.40, 0.40, 0.40, 0.40, 0.80],
    "A6": [0.13, 0.25, 0.40, 0.50, 0.80, 0.80, 0.80, 0.80, 1.50],
    "A7": [0.13, 0.13, 0.13, 0.13, 0.40, 0.40, 0.40, 0.80, 0.80],
}
# > 500 V: value at 500 V + slope * (V - 500), per the same sources.
ROW_SLOPE_MM_PER_V = {
    "B1": 0.0025, "B2": 0.005, "B3": 0.025, "B4": 0.00305,
    "A5": 0.00305, "A6": 0.00305, "A7": 0.00305,
}
COATINGS = ("none", "soldermask", "conformal")

MAX_EMIT_PER_PAIR_LAYER = 500  # safeguard against pathological pair counts
DEDUP_MM = 0.1                 # gap midpoints closer than this = same gap
ETCH_TOLERANCE_MM = 0.05       # hv_margin_thin default (--etch-tolerance)


def row_clearance_mm(dv: float, row: str) -> float:
    """IPC-2221 Table 6-1 minimum spacing for `dv` volts in the given row."""
    v = abs(dv)
    for ub, val in zip(BAND_UPPER_V, ROW_TABLE[row]):
        if v <= ub:
            return val
    return ROW_TABLE[row][-1] + ROW_SLOPE_MM_PER_V[row] * (v - 500)


def clearance_mm(dv: float, outer: bool) -> float:
    """IPC-2221 minimum spacing for a `dv`-volt difference, outer/inner layer.
    Pinned S5 API: outer -> B2 (external uncoated), inner -> B1."""
    return row_clearance_mm(dv, "B2" if outer else "B1")


def item_row(item_type: str, outer: bool, coating: str) -> str:
    """Table 6-1 row for one copper item (IPC-2221 6.3.4 adjudication)."""
    if not outer:
        return "B1"
    if item_type == "pad":
        # component lands: mask relief exposes them, so soldermask does NOT
        # move them off A6; only conformal coating over the assembly does.
        return "A7" if coating == "conformal" else "A6"
    # track / via / zone fill (vias treated as tented under soldermask)
    return {"none": "B2", "soldermask": "B4", "conformal": "A5"}[coating]


def voltage_map(cons: dict) -> dict[str, float]:
    vmap: dict[str, float] = {}
    for entry in cons.get("voltages", []):
        net = entry.get("net")
        if net is None or "voltage" not in entry:
            raise CheckError(f"voltages entry needs net+voltage: {entry}")
        vmap[net] = float(entry["voltage"])
    for entry in cons.get("nets", []):
        if entry.get("net") and "voltage" in entry:
            vmap[entry["net"]] = float(entry["voltage"])
    return vmap


# supply names RAIL_RE (connector rails) has no reason to know
HV_NAME_RE = re.compile(r"^(HV|VHV|VMOT|VPWR|VSUP|VPP|PWR)(_|\d|$)")


def undeclared_nets(bg: geom.BoardGeom, vmap: dict, cons: dict,
                    vpairs: list) -> list[str]:
    """Module doc: the nets this run read as 0 V for want of a voltage, worth
    naming because the 0 may be wrong: their names or their use say supply."""
    known = set(vmap) | {n for a, b, _v in vpairs for n in (a, b)}
    powered = {e.get("net") for e in cons.get("power") or []
               if isinstance(e, dict)}
    poured = {z.net for z in bg.zones_of() if z.net and not z.teardrop}
    out: list[str] = []
    for net in sorted(n for n in bg.nets if n and n not in known):
        named = volts_from_name(net)
        if named is not None and abs(named) > HV_THRESHOLD_V:
            out.append(f"{net}: its name reads {named:g} V but it has no "
                       "voltages entry, so it was read as 0 V")
        elif named is None and not SIGNAL_WORDS & set(base_net(net).split("_")) \
                and (net in powered or net in poured
                     or RAIL_RE.search(base_net(net))
                     or HV_NAME_RE.search(base_net(net))):
            out.append(f"{net}: a supply with no stated voltage, read as 0 V")
    return out


def voltage_pair_list(cons: dict) -> list[tuple[str, str, float]]:
    """Parse `voltage_pairs`: explicit differential requirements (a, b, |V|)."""
    out: list[tuple[str, str, float]] = []
    for entry in cons.get("voltage_pairs", []):
        a, b = entry.get("a"), entry.get("b")
        if not a or not b or "voltage" not in entry:
            raise CheckError(f"voltage_pairs entry needs a+b+voltage: {entry}")
        if a == b:
            raise CheckError(f"voltage_pairs entry names the same net twice: {a!r}")
        out.append((a, b, abs(float(entry["voltage"]))))
    return out


def understated_pairs(cons: dict, vmap: dict) -> list[dict]:
    """voltage_pairs entries declared below the larger declared node voltage
    of their own two nets, with no `why` (#651).

    An explicit pair OVERRIDES the voltages-derived difference, so a pair
    written too low silently relaxes the spacing: hw-lab mains-psu declared
    HV_BULK-DRAIN at 219 V while 375 V sits across it with the FET on, and
    1.25 mm passed where 2.5 mm was needed. The node voltages bound the
    worst case (the other net at 0 V), so a pair below max(|V_a|, |V_b|)
    needs a stated reason. Only declared node voltages count: a pair whose
    nets are both absent from `voltages` (a bridge input) is never flagged.
    """
    out = []
    for entry in cons.get("voltage_pairs", []):
        a, b = entry["a"], entry["b"]
        v = abs(float(entry["voltage"]))
        known = [n for n in (a, b) if n in vmap]
        if not known or str(entry.get("why") or "").strip():
            continue
        node = max(known, key=lambda n: abs(vmap[n]))
        if v >= abs(vmap[node]):
            continue
        out.append({"a": a, "b": b, "voltage": v, "node_net": node,
                    "node_voltage": abs(vmap[node])})
    return out


# one condition term: A./B. + a footprint-scoping function + one literal ref
_SCOPE_TERM_RE = re.compile(
    r"^([AB])\.(insideCourtyard|intersectsCourtyard|intersectsFrontCourtyard|"
    r"intersectsBackCourtyard|memberOfFootprint)\(\s*'([^'*?]+)'\s*\)$")
_SCOPE_SIDE = {"intersectsFrontCourtyard": "front",
               "intersectsBackCourtyard": "back"}


def _strip_parens(s: str) -> str:
    """Drop outer parens that wrap the WHOLE expression, repeatedly."""
    s = s.strip()
    while s.startswith("(") and s.endswith(")"):
        depth = 0
        for i, ch in enumerate(s):
            depth += ch == "("
            depth -= ch == ")"
            if depth == 0 and i < len(s) - 1:
                return s       # the first paren closes early: not a wrapper
        s = s[1:-1].strip()
    return s


_NO_ZONE_RE = re.compile(r"^[AB]\.Type\s*!=\s*'Zone'$")


def parse_footprint_scope(condition: str | None) -> dict | None:
    """A DRU condition that ONLY scopes to one footprint -> {ref, sides,
    courtyard, both_member, no_zone}; anything else -> None (not honoured).
    `A.Type != 'Zone'` / `B.Type != 'Zone'` terms (rules_gen's
    package_ratings, #649) are read as "this rule governs no zone"."""
    if not condition or "||" in condition:
        return None
    refs, sides, fns, member_ab = set(), set(), set(), set()
    no_zone = False
    for term in _strip_parens(condition).split("&&"):
        term = _strip_parens(term)
        if _NO_ZONE_RE.match(term):
            no_zone = True
            continue
        m = None if "!" in term else _SCOPE_TERM_RE.match(term)
        if not m:
            return None
        ab, fn, ref = m.groups()
        refs.add(ref.strip())
        fns.add(fn)
        if fn in _SCOPE_SIDE:
            sides.add(_SCOPE_SIDE[fn])
        if fn == "memberOfFootprint":
            member_ab.add(ab)
    if len(refs) != 1 or len(sides) > 1:
        return None
    return {"ref": refs.pop(), "side": sides.pop() if sides else None,
            "courtyard": any(f != "memberOfFootprint" for f in fns),
            "both_member": member_ab == {"A", "B"}, "no_zone": no_zone}


def read_dru(pcb: Path) -> list[dict] | None:
    """The board's .kicad_dru sibling as route_critical.parse_dru_rules rows
    (the one DRU reader); None when the board has no .kicad_dru."""
    dru = Path(pcb).with_suffix(".kicad_dru")
    if not dru.is_file():
        return None
    import route_critical as rc  # noqa: PLC0415 - lazy, heavy imports
    return rc.parse_dru_rules(dru.read_text(encoding="utf-8"))


def dru_footprint_scopes(pcb: Path, rules: list[dict] | None = None
                         ) -> list[dict]:
    """Footprint-scoped clearance rules from the board's .kicad_dru sibling,
    each with its footprint's courtyard in the board frame. `rules` are
    read_dru() rows, read here when not given. Missing DRU -> []."""
    if rules is None:
        rules = read_dru(pcb) or []
    scopes = []
    for rule in rules:
        if rule["constraint"] != "clearance" or \
                rule["layer"] not in (None, "F.Cu", "B.Cu"):
            continue
        sc = parse_footprint_scope(rule["condition"])
        if sc is not None:
            scopes.append({**sc, "rule": rule["name"],
                           "min_mm": rule["min_mm"], "layer": rule["layer"]})
    if not scopes:
        return []
    import placelib  # noqa: PLC0415 - only boards with a scoped rule pay
    fps = placelib.PlaceModel(pcb).footprints
    for sc in scopes:
        fp = fps.get(sc["ref"])
        sc["courtyard_poly"] = None
        if fp is None or fp.courtyard_local is None:
            continue
        if sc["side"] and fp.side != sc["side"]:
            continue
        p = affinity.rotate(fp.courtyard_local, -fp.angle, origin=(0, 0))
        sc["courtyard_poly"] = affinity.translate(p, fp.pos[0], fp.pos[1])
    return scopes


def _split_top(expr: str, op: str) -> list[str]:
    """`expr` split on `op` (&& or ||) outside parentheses and quotes, each
    part with its wrapping parens dropped."""
    parts, depth, start, i, quoted = [], 0, 0, 0, False
    while i < len(expr):
        ch = expr[i]
        if ch == "'":
            quoted = not quoted
        elif not quoted and ch in "()":
            depth += 1 if ch == "(" else -1
        elif not quoted and depth == 0 and expr.startswith(op, i):
            parts.append(expr[start:i])
            i += len(op)
            start = i
            continue
        i += 1
    parts.append(expr[start:])
    return [_strip_parens(t) for t in parts]


_NETNAME_TERM_RE = re.compile(r"^([AB])\.NetName\s*==\s*'([^']*)'$")
_PAD_TERM_RE = re.compile(r"^([AB])\.Type\s*==\s*'(?i:pad)'$")


def parse_net_scope(condition: str | None) -> dict | None:
    """A DRU condition that scopes a rule by net name only -> {kind: "net",
    net} (one net, against anything) or {kind: "pair", a, b} (between two
    nets), each with pad=True when a `(A.Type == 'Pad' || B.Type == 'Pad')`
    term limits it to gaps with a pad in them; anything else -> None. Read:
    `&&`-joined `A.NetName == 'X'` / `B.NetName == 'X'` terms, and
    `(A.NetName == 'X' || B.NetName == 'X')` as one net-wide term. KiCad
    tries a clearance condition both ways round, so `A.NetName == 'X'`
    alone holds X against every net. The written-out symmetric pair
    `(A.NetName == 'a' && B.NetName == 'b') || (A.NetName == 'b' &&
    B.NetName == 'a')` is the pair a-b. Patterns keep KiCad's * and ?."""
    if not condition:
        return None
    sides: dict[str, str] = {}
    either = None
    pad = False
    for term in _split_top(_strip_parens(condition), "&&"):
        alts = _split_top(term, "||")
        ms = [_NETNAME_TERM_RE.match(t) for t in alts]
        sym = [parse_net_scope(t) if "&&" in t else None for t in alts] \
            if len(alts) == 2 else []
        if len(sym) == 2 and all(x and x["kind"] == "pair" and not x["pad"]
                                 for x in sym) and \
                (sym[0]["a"], sym[0]["b"]) == (sym[1]["b"], sym[1]["a"]):
            if sides or either is not None:
                return None
            sides = {"A": sym[0]["a"], "B": sym[0]["b"]}
        elif len(alts) == 1 and ms[0]:
            if ms[0].group(1) in sides:
                return None
            sides[ms[0].group(1)] = ms[0].group(2)
        elif len(alts) == 2 and all(ms) and \
                {m.group(1) for m in ms} == {"A", "B"} and \
                ms[0].group(2) == ms[1].group(2) and either is None:
            either = ms[0].group(2)
        elif len(alts) == 2 and not pad and \
                {(m.group(1) if m else None) for m in
                 (_PAD_TERM_RE.match(t) for t in alts)} == {"A", "B"}:
            pad = True
        else:
            return None
    if either is not None:
        return {"kind": "net", "net": either, "pad": pad} if not sides else None
    if len(sides) == 1:
        return {"kind": "net", "net": next(iter(sides.values())), "pad": pad}
    if len(sides) == 2:
        return {"kind": "pair", "a": sides["A"], "b": sides["B"], "pad": pad}
    return None


def net_rules(rules: list[dict] | None) -> list[dict]:
    """The clearance rows of read_dru() whose condition parse_net_scope
    reads, in file order, each with its scope merged in. A rule with no
    condition (rules_gen's aiee_clearance_floor) holds every net: net "*"."""
    out = []
    for rule in rules or []:
        if rule["constraint"] != "clearance":
            continue
        sc = ({"kind": "net", "net": "*", "pad": False}
              if not (rule["condition"] or "").strip()
              else parse_net_scope(rule["condition"]))
        if sc is not None:
            out.append({**sc, "rule": rule["name"], "min_mm": rule["min_mm"],
                        "layer": rule["layer"]})
    return out


def _wild_re(pattern: str) -> re.Pattern:
    """KiCad's NetName == pattern (* and ? wildcards) as a full-match regex."""
    return re.compile("".join(".*" if c == "*" else "." if c == "?"
                              else re.escape(c) for c in pattern) + r"\Z")


def _net_match(pattern: str, net: str) -> bool:
    return bool(_wild_re(pattern).match(net))


def _layer_holds(rule_layer: str | None, layer: str | None, outer: bool) -> bool:
    """Does a rule with (layer `rule_layer`) govern gaps on `layer`? A None
    `layer` asks about every outer layer at once."""
    if rule_layer is None:
        return True
    if rule_layer == "outer":
        return outer
    if rule_layer == "inner":
        return not outer
    return layer is not None and rule_layer == layer


def unruled_nets(bg: geom.BoardGeom, vmap: dict, coating: str,
                 nrules: list[dict]) -> list[dict]:
    """hv_net_unruled (#1585): listed nets above 30 V on the board that no
    net-wide DRU clearance rule holds to their own IPC-2221 figure, on outer
    tracks (track/via/zone row) or at lands (pad row). On each outer layer
    the rule KiCad applies is the last one in the file that holds the net
    against any net (its own net rules and unconditioned ones); a figure
    counts only when it holds on both outer layers. Module docstring."""
    outers = ("F.Cu", "B.Cu")
    out = []
    for net, v in sorted(vmap.items()):
        if abs(v) <= HV_THRESHOLD_V or net not in bg.nets:
            continue
        rows = (item_row("track", True, coating), item_row("pad", True, coating))
        need = [row_clearance_mm(v, r) for r in rows]
        mine = [r for r in nrules if r["kind"] == "net"
                and _net_match(r["net"], net)]
        have: list = []
        used = set()
        for land in (False, True):
            got = []
            for layer in outers:
                last = None
                for r in mine:
                    if (land or not r["pad"]) and \
                            _layer_holds(r["layer"], layer, True):
                        last = r
                got.append(last)
            used |= {r["rule"] for r in got if r}
            have.append(None if None in got
                        else min(r["min_mm"] for r in got))
        short = [i for i in (0, 1)
                 if have[i] is None or have[i] + 1e-6 < need[i]]
        if short:
            out.append({"net": net, "voltage": v, "rows": list(rows),
                        "need": need, "have": have, "short": short,
                        "rules": sorted(used)})
    return out


def dru_binding(nrules: list[dict], prim: str, sec: str, layer: str,
                outer: bool, pad: bool) -> dict | None:
    """The net-scoped DRU rule KiCad DRC holds a `prim`-`sec` item pair to
    on `layer` (`pad`: one item is a pad), or None: the last matching rule
    in the file, as KiCad resolves custom rules. Module docstring."""
    last = None
    for r in nrules:
        if (r["pad"] and not pad) or not _layer_holds(r["layer"], layer, outer):
            continue
        if r["kind"] == "pair":
            if (_net_match(r["a"], prim) and _net_match(r["b"], sec)) or \
                    (_net_match(r["a"], sec) and _net_match(r["b"], prim)):
                last = r
        elif _net_match(r["net"], prim) or _net_match(r["net"], sec):
            last = r
    return last


# two-pin parts that join their nets at DC (check_backfeed's aliases)
_DC_LINK_RE = re.compile(r"^(L|FB|F|NT)\d")
_JUMPER_RE = re.compile(r"^(JP|SJ|SB)\d")
# pin_contracts' _CLOSED without its NC: on a jumper NC is as often "not
# connected" as "normally closed", and an open jumper joins nothing
_BRIDGED_RE = re.compile(r"bridged|closed", re.I)


def _dc_links(bg: geom.BoardGeom) -> dict[str, list[tuple[str, str]]]:
    """net -> [(other net, ref)] across every part that joins two nets at
    DC: a 0 ohm resistor, an inductor or ferrite bead, a fuse, a net tie,
    a jumper whose footprint or value says bridged or closed."""
    from pin_contracts import _zero_ohm  # noqa: PLC0415
    ties = {t["ref"] for t in bg.net_ties}
    links: dict[str, list[tuple[str, str]]] = {}
    for ref, fp in bg.footprints.items():
        if not (ref in ties or _DC_LINK_RE.match(ref)
                or (re.match(r"^R\d", ref) and _zero_ohm(fp.get("value")))
                or (_JUMPER_RE.match(ref) and _BRIDGED_RE.search(
                    f"{fp.get('lib') or ''} {fp.get('value') or ''}"))):
            continue
        nets = sorted({p.net for p in bg.pads_of(ref=ref) if p.net})
        if len(nets) == 2:
            links.setdefault(nets[0], []).append((nets[1], ref))
            links.setdefault(nets[1], []).append((nets[0], ref))
    return links


_SIGNED_RTN_RE = re.compile(r"^[-+][A-Z0-9_]*_RTN$")


def _return_net(net: str) -> bool:
    """A return/ground name (check_ratings GROUND_RE, plus a signed rail's
    return such as -48V_RTN) other than VSS*, which names a real negative
    rail on a split supply."""
    base = base_net(net)
    return (is_ground(net) or bool(_SIGNED_RTN_RE.match(base))) and \
        not base.startswith("VSS")


def negative_returns(bg: geom.BoardGeom, vmap: dict) -> list[dict]:
    """Listed nets declared below 0 V that are returns (#1585): named as
    one, or joined to one at DC through two-pin links (up to four deep).
    A net not on the board is not judged."""
    links = None
    out = []
    for net, v in sorted(vmap.items()):
        if v >= 0 or net not in bg.nets:
            continue
        if _return_net(net):
            out.append({"net": net, "voltage": v, "ground": net, "via": []})
            continue
        links = _dc_links(bg) if links is None else links
        seen, frontier = {net}, [(net, [])]
        for _ in range(4):
            nxt = []
            for n, path in frontier:
                for other, ref in links.get(n, []):
                    if other in seen:
                        continue
                    seen.add(other)
                    nxt.append((other, path + [ref]))
            hit = next(((o, p) for o, p in nxt if _return_net(o)), None)
            if hit:
                out.append({"net": net, "voltage": v, "ground": hit[0],
                            "via": hit[1]})
                break
            frontier = nxt
    return out


def scope_for(a, b, pa, pb, scopes, layer=None) -> dict | None:
    """The LAST (KiCad: later rule wins) footprint scope that governs this
    item pair, per the module docstring's conditions; None if none does.
    The caller still holds the gap to the scope's own min_mm. A scope whose
    rule names a layer governs only gaps on that `layer`."""
    hit = None
    for sc in scopes:
        if sc.get("layer") and sc["layer"] != layer:
            continue
        ref = sc["ref"]
        own = [it[0] == "pad" and it[3] == ref for it in (a, b)]
        foreign = any(it[0] == "pad" and it[3] != ref for it in (a, b))
        if not any(own) or foreign:
            continue
        if sc["both_member"] and not all(own):
            continue
        if sc.get("no_zone") and any(it[0] == "zone" for it in (a, b)):
            continue
        if sc["courtyard"]:
            cy = sc.get("courtyard_poly")
            if cy is None or cy.distance(pa) > 1e-6 or cy.distance(pb) > 1e-6:
                continue
        hit = sc
    return hit


def _layer_items(bg: geom.BoardGeom, net: str, layer: str, cache: dict) -> list:
    """Copper items of `net` on `layer` as (type, geometry, descriptor, ref).
    Net "" is the netless copper: tracks, vias and fills with no net, and
    pads with none (not an NPTH hole's pad, which carries no copper)."""
    key = (net, layer)
    if key not in cache:
        items = []
        for t in bg.tracks_of(net, layer):
            c0, c1 = t.shape.coords[0], t.shape.coords[-1]
            items.append(("track", t.poly, {
                "type": "track",
                "ends": [[checklib.rnd(c0[0]), checklib.rnd(c0[1])],
                         [checklib.rnd(c1[0]), checklib.rnd(c1[1])]]}, None))
        for v in bg.vias_of(net, layer):
            items.append(("via", v.poly, {
                "type": "via",
                "at": [checklib.rnd(v.at[0]), checklib.rnd(v.at[1])]}, None))
        pads = [p for p in bg.pads_of(layer=layer)
                if not p.net and p.kind != "np_thru_hole"] \
            if net == "" else bg.pads_of(net, layer)
        for p in pads:
            items.append(("pad", p.poly, {
                "type": "pad", "ref": p.ref, "pad": p.number}, p.ref))
        for z in bg.zones_of(net, layer):
            for poly in z.fills.get(layer, []):
                items.append(("zone", poly, {"type": "zone", "net": z.net}, None))
        cache[key] = items
    return cache[key]


def read_bellies(pcb: Path) -> list[dict]:
    """Bottom-terminated bodies (check_wicking.read_bodies class 'belly'):
    where conformal coat cannot reach (#1554)."""
    import sexpdata
    import check_wicking
    root = sexpdata.loads(Path(pcb).read_text(encoding="utf-8"))
    return [b for b in check_wicking.read_bodies(root)
            if b["class"] == "belly"]


def _under_body(a, b, dist, pa, pb, bodies):
    """Worst gap of items a, b that runs under one of `bodies`:
    (dist, pa, pb, body) or None. Module docstring: Under the body."""
    best = None
    seg = None
    for bd in bodies:
        hull = bd["body"]
        if not (hull.intersects(a[1]) and hull.intersects(b[1])):
            continue
        if seg is None:
            seg = LineString([pa, pb]) if dist > 0 else pa
        if dist > 0 and seg.intersection(hull).length > 1e-6:
            cand = (dist, pa, pb, bd)
        else:
            ca, cb = a[1].intersection(hull), b[1].intersection(hull)
            if ca.is_empty or cb.is_empty:
                continue
            qa, qb = nearest_points(ca, cb)
            cand = (ca.distance(cb), qa, qb, bd)
        if best is None or cand[0] < best[0]:
            best = cand
    return best


def _same_fp(a, b) -> bool:
    return (a[0] == "pad" and b[0] == "pad"
            and bool(a[3]) and a[3] == b[3])


def _waiver(a, b, pa, pb, dist: float, scopes, layer=None):
    """(waiver_class, extras, msg suffix) for one violating item pair, or
    (None, {}, "") when it stays an error. Module docstring: both classes."""
    if _same_fp(a, b):
        # both pads of ONE footprint: the land pattern itself - not
        # fixable by placement/routing; named waiver class, visible.
        return ("land_pattern_pitch",
                {"same_footprint": True, "waiver_class": "land_pattern_pitch"},
                f"; land-pattern pitch (same footprint {a[3]}) - "
                "part-selection scope, not layout")
    sc = scope_for(a, b, pa, pb, scopes, layer) if scopes else None
    if sc is not None and dist + 1e-6 >= sc["min_mm"]:
        return ("dru_footprint_scope",
                {"waiver_class": "dru_footprint_scope",
                 "dru_rule": sc["rule"], "scope_ref": sc["ref"],
                 "dru_min_mm": sc["min_mm"]},
                f"; at {sc['ref']}'s own pins, where board rule "
                f"'{sc['rule']}' sets {sc['min_mm']:.2f} mm (package rating)")
    return None, {}, ""


THIN_POSITIONS = 20             # hv_margin_thin: gap positions listed


def _thin_warning(thin, prim, prim_label, sec, sec_label, layer, dv, tol):
    """One hv_margin_thin warning for a (net pair, layer): placed at the
    gap with the least margin over what it must hold, counting the rest.
    `thin` rows are (dist, mid, item_a, item_b, rows, req, bind, rule)."""
    thin = sorted(thin, key=lambda h: (h[0] - h[6], h[0]))
    dist, mid, a, b, rows, req, bind, rule = thin[0]
    own = rule if rule and bind > req else None    # the rule sets `bind`
    src = (f"board rule '{own['rule']}'" if own else
           f"IPC-2221 {rows[0]}/{rows[1]} for {abs(dv):.0f} V")
    how = (f"leaves {dist - bind:.3f} mm over" if dist >= bind else
           f"is already {bind - dist:.3f} mm under (KiCad DRC flags it)")
    more = (f" ({len(thin)} such gaps on this layer, this the closest)"
            if len(thin) > 1 else "")
    msg = (f"{prim_label} to {sec_label} on {layer}: {dist:.3f} mm copper "
           f"spacing {how} the {bind:.2f} mm it must hold ({src}), within "
           f"the {tol:.2f} mm etch tolerance{more}: copper etched that much "
           f"wide puts the gap under it. Widen it by {bind + tol - dist:.3f} mm")
    # the board rule itself leaves under `tol` over IPC: DRC passes every
    # gap routed at the rule, so the margin is the rule's to carry
    if rule and rule["min_mm"] < req + tol - 1e-6:
        msg += (f"; board rule '{rule['rule']}' ({rule['min_mm']:.2f} mm) "
                f"sits within {tol:.2f} mm of IPC-2221 {req:.2f} mm, so DRC "
                "passes every gap routed to it: raise the rule to "
                f"{req + tol:.2f} mm and reroute")
    return violation(
        SCRIPT, "warning", mid, layer, prim, [r for r in (a[3], b[3]) if r],
        msg, SCRIPT, kind="hv_margin_thin", other_net=sec,
        delta_v=checklib.rnd(abs(dv)), spacing_mm=checklib.rnd(dist),
        required_mm=checklib.rnd(bind), ipc_mm=req, rows=rows,
        etch_tolerance_mm=tol, margin_mm=checklib.rnd(dist - bind),
        item=a[2], other_item=b[2], thin_count=len(thin),
        thin_at=[[checklib.rnd(h[1][0]), checklib.rnd(h[1][1])]
                 for h in thin[:THIN_POSITIONS]],
        **({"dru_rule": own["rule"]} if own else {}),
        **({"rule_within_tolerance": rule["rule"]}
           if rule and rule["min_mm"] < req + tol - 1e-6 else {}),
        **({"netless": True} if not sec else {}))


def sweep_pair(bg: geom.BoardGeom, prim: str, sec: str, dv: float,
               coating: str, cache: dict, prim_label: str, scopes=(),
               bellies=(), nrules=(), tol: float = ETCH_TOLERANCE_MM):
    """Item-level sweep of one net pair across all copper layers.

    Emits one violation PER violating item pair at the actual gap location
    (midpoint of the nearest points), spatially deduped within DEDUP_MM and
    capped at MAX_EMIT_PER_PAIR_LAYER per (net pair, layer); a waived gap
    never dedups away an error beside it. `bellies` are read_bellies() rows,
    judged on a conformal board only. On outer layers a gap that passes but
    sits within `tol` of its binding clearance (the net_rules() rule
    dru_binding picks, else the IPC row) is thin: one hv_margin_thin
    warning per (net pair, layer), at the thinnest, with the count.
    `sec` "" is the netless copper. Returns (violations, per-(pair,layer)
    summaries)."""
    sec_label = sec if sec else "netless copper"
    violations: list[dict] = []
    summaries: list[dict] = []
    for layer in bg.copper_layers:
        ia = _layer_items(bg, prim, layer, cache)
        ib = _layer_items(bg, sec, layer, cache)
        if not ia or not ib:
            continue
        outer = bg.stackup.is_outer(layer)
        types = {it[0] for it in ia} | {it[0] for it in ib}
        side = "F" if layer == bg.copper_layers[0] else "B"
        bodies = [bd for bd in bellies if bd["side"] == side] \
            if outer and coating == "conformal" else []
        # under a body the coat does not reach: rows as uncoated under mask
        coats = (coating, "soldermask") if bodies else (coating,)
        # prefilter bound: the largest requirement any item-type pair can carry
        req_max = max(row_clearance_mm(dv, item_row(t, outer, c))
                      for t in types for c in coats)
        # hv_margin_thin (outer only): the board's own rule for this pair,
        # with and without a pad in it, and the bound widened by `tol`
        thin_on = outer and tol > 0
        dru = {pad: dru_binding(nrules, prim, sec, layer, outer, pad)
               for pad in (False, True)} if thin_on else {}
        bound = req_max
        if thin_on:
            bound = max([req_max] + [r["min_mm"] for r in dru.values() if r])
            bound += tol
        tree = STRtree([it[1] for it in ib])
        hits = []      # (dist, midpoint, item_a, item_b, [row_a,row_b], req)
        thin = []      # (dist, midpoint, item_a, item_b, rows, req, bind, rule)
        min_gap = None
        for a in ia:
            row_a = item_row(a[0], outer, coating)
            req_a = row_clearance_mm(dv, row_a)
            for j in tree.query(a[1], predicate="dwithin",
                                distance=bound + 1e-6):
                b = ib[int(j)]
                dist = a[1].distance(b[1])
                if dist <= req_max + 1e-6 and (min_gap is None
                                               or dist < min_gap):
                    min_gap = dist
                row_b = item_row(b[0], outer, coating)
                req = max(req_a, row_clearance_mm(dv, row_b))
                pa = pb = None
                if bodies:
                    rows_u = [item_row(a[0], outer, "soldermask"),
                              item_row(b[0], outer, "soldermask")]
                    req_u = max(row_clearance_mm(dv, r) for r in rows_u)
                    if dist + 1e-6 < req_u:
                        pa, pb = nearest_points(a[1], b[1])
                        ub = _under_body(a, b, dist, pa, pb, bodies)
                        if ub is not None and ub[0] + 1e-6 < req_u:
                            d_u, qa, qb, bd = ub
                            mid = ((qa.x + qb.x) / 2.0, (qa.y + qb.y) / 2.0)
                            wv = _waiver(a, b, qa, qb, d_u, scopes, layer)
                            ext = {**wv[1], "under_body": bd["ref"],
                                   "body_source": bd["source"]}
                            sfx = (f"; under {bd['ref']}'s body, where "
                                   "conformal coat does not reach "
                                   "(scored uncoated)")
                            hits.append((d_u, mid, a, b, rows_u, req_u,
                                         (wv[0], ext, sfx + wv[2])))
                            continue
                if dist + 1e-6 < req:
                    if pa is None:
                        pa, pb = nearest_points(a[1], b[1])
                    mid = ((pa.x + pb.x) / 2.0, (pa.y + pb.y) / 2.0)
                    hits.append((dist, mid, a, b, [row_a, row_b], req,
                                 _waiver(a, b, pa, pb, dist, scopes, layer)))
                elif thin_on and not _same_fp(a, b):
                    rule = dru["pad" in (a[0], b[0])]
                    bind = max(req, rule["min_mm"] if rule else 0.0)
                    if dist + 1e-6 < bind + tol:
                        if pa is None:
                            pa, pb = nearest_points(a[1], b[1])
                        mid = ((pa.x + pb.x) / 2.0, (pa.y + pb.y) / 2.0)
                        thin.append((dist, mid, a, b, [row_a, row_b], req,
                                     bind, rule))
        n_under = len(hits)
        # dedup: tightest pair wins within DEDUP_MM (a track inside its own
        # net's zone must not double-report the same physical gap). A kept
        # error shadows anything; a kept waived hit shadows only its own
        # class, so a waiver never hides an error beside it.
        hits.sort(key=lambda h: h[0])
        kept = []
        for h in hits:
            if any(k[6][0] in (None, h[6][0])
                   and (h[1][0] - k[1][0]) ** 2 + (h[1][1] - k[1][1]) ** 2
                   <= DEDUP_MM ** 2 for k in kept):
                continue
            kept.append(h)
        truncated = len(kept) > MAX_EMIT_PER_PAIR_LAYER
        # thin margins: dedup the same way; a gap already reported shadows
        thin.sort(key=lambda h: h[0])
        thin_kept = []
        for h in thin:
            if not any((h[1][0] - k[1][0]) ** 2 + (h[1][1] - k[1][1]) ** 2
                       <= DEDUP_MM ** 2 for k in kept + thin_kept):
                thin_kept.append(h)

        sf_under = sum(1 for h in hits if h[6][0] == "land_pattern_pitch")
        dru_under = sum(1 for h in hits if h[6][0] == "dru_footprint_scope")
        body_under = sum(1 for h in hits if "under_body" in h[6][1])
        for dist, mid, a, b, rows, req, wv in kept[:MAX_EMIT_PER_PAIR_LAYER]:
            refs = [r for r in (a[3], b[3]) if r]
            msg = (f"{prim_label} to {sec_label} on {layer}: {dist:.3f} mm copper "
                   f"spacing < IPC-2221 {req:.2f} mm ({rows[0]}/{rows[1]}) "
                   f"for {abs(dv):.0f} V") + wv[2]
            violations.append(violation(
                SCRIPT, "warning" if wv[0] else "error", mid, layer, prim,
                refs, msg, SCRIPT, kind="creepage", other_net=sec,
                delta_v=checklib.rnd(abs(dv)), spacing_mm=checklib.rnd(dist),
                required_mm=req, rows=rows, item=a[2], other_item=b[2],
                **({"netless": True} if not sec else {}), **wv[1]))
        if thin_kept:
            violations.append(_thin_warning(thin_kept, prim, prim_label, sec,
                                            sec_label, layer, dv, tol))
        summaries.append({
            "other_net": sec, "layer": layer, "delta_v": checklib.rnd(abs(dv)),
            "pairs_checked": len(ia) * len(ib),
            "pairs_under_requirement": n_under,
            "same_footprint_under": sf_under,
            "dru_footprint_scope_under": dru_under,
            "under_body_under": body_under,
            "margin_thin": len(thin_kept),
            # min gap among prefiltered candidates; None = all pairs on this
            # layer are farther apart than the largest possible requirement
            "min_gap_mm": checklib.rnd(min_gap) if min_gap is not None else None,
            "truncated": truncated})
    return violations, summaries


def check_net(bg: geom.BoardGeom, hv: str, v_hv: float, vmap: dict,
              coating: str = "none", overrides: frozenset = frozenset(),
              cache: dict | None = None, scopes=(), bellies=(), nrules=(),
              tol: float = ETCH_TOLERANCE_MM):
    """Check the primary net `hv` against every other net that sits >30 V away.
    The violation is attributed to whichever net of the pair has the higher
    magnitude voltage (the one a fixer should move). Net pairs listed in
    `overrides` (frozensets of two net names) are owned by voltage_pairs;
    `scopes` are dru_footprint_scopes() rows, `bellies` read_bellies() rows,
    `nrules` net_rules() rows. Netless copper is swept too, as a 0 V net."""
    if hv not in bg.nets:
        raise CheckError(f"voltage net {hv!r} not on board")
    cache = {} if cache is None else cache
    violations: list[dict] = []
    pair_summaries: list[dict] = []
    checked = 0
    for other in sorted(bg.nets) + [""]:
        if other == hv:
            continue
        v_other = vmap.get(other, 0.0)
        dv = v_hv - v_other
        if abs(dv) <= HV_THRESHOLD_V:
            continue
        # own each pair once: the LISTED net with the larger |V| emits it
        # (tie -> larger name, per tuple compare). Unlisted nets (0 V) are never
        # owners, so a listed HV net always owns its pair with a signal/gnd net.
        if other in vmap and (abs(v_other), other) > (abs(v_hv), hv):
            continue
        if frozenset((hv, other)) in overrides:
            continue           # explicit voltage_pairs entry owns this pair
        vs, summ = sweep_pair(bg, hv, other, dv, coating, cache,
                              f"{hv} ({v_hv:.0f} V)", scopes, bellies,
                              nrules, tol)
        violations.extend(vs)
        pair_summaries.extend(summ)
        checked += len(summ)   # (other_net, layer) combos with copper on both
    return violations, {"net": hv, "voltage": v_hv, "pairs_checked": checked,
                        "pairs": pair_summaries}


def run(argv=None):
    ap = argparse.ArgumentParser(
        description="IPC-2221 same-layer clearance for >30 V net pairs.")
    ap.add_argument("--pcb", required=True, help="path to .kicad_pcb")
    ap.add_argument("--constraints", required=True,
                    help="constraints.json with voltages/voltage_pairs/coating")
    ap.add_argument("--coating", choices=list(COATINGS),
                    help="board coating; overrides the constraints.json key "
                         "(default none)")
    ap.add_argument("--etch-tolerance", type=float, default=ETCH_TOLERANCE_MM,
                    metavar="MM",
                    help="hv_margin_thin: warn when an outer-layer gap clears "
                         "its binding clearance by less than this (default "
                         f"{ETCH_TOLERANCE_MM}; 0 turns it off)")
    ap.add_argument("--out", help="write JSON report here instead of stdout")
    args = ap.parse_args(argv)
    if args.etch_tolerance < 0:
        raise CheckError("--etch-tolerance must be 0 or more")
    tol = args.etch_tolerance

    cons = checklib.load_json(args.constraints, "constraints")
    coating = args.coating or cons.get("coating", "none")
    if coating not in COATINGS:
        raise CheckError(f"coating must be one of {COATINGS}, got {coating!r}")
    vmap = voltage_map(cons)
    vpairs = voltage_pair_list(cons)
    bg = geom.load_board(Path(args.pcb))
    bg.assert_fresh()
    rules = read_dru(Path(args.pcb))
    scopes = dru_footprint_scopes(Path(args.pcb), rules or [])
    nrules = net_rules(rules or [])
    bellies = read_bellies(Path(args.pcb)) if coating == "conformal" else []

    overrides = frozenset(frozenset((a, b)) for a, b, _v in vpairs)
    cache: dict = {}
    violations: list[dict] = []
    checked: list[dict] = []
    skipped: list[str] = []
    skipped_lv_pairs: list[dict] = []
    for net, v in sorted(vmap.items()):
        # a listed voltage net absent from the board (renamed / not placed) is
        # skipped, not fatal - other nets still get checked. It is still honored
        # as the reference voltage for other nets that DO have copper nearby.
        if net not in bg.nets:
            skipped.append(net)
            continue
        vs, facts = check_net(bg, net, v, vmap, coating=coating,
                              overrides=overrides, cache=cache,
                              scopes=scopes, bellies=bellies, nrules=nrules,
                              tol=tol)
        violations.extend(vs)
        if facts["pairs_checked"] or vs:
            checked.append(facts)
    for a, b, v in vpairs:
        if v <= HV_THRESHOLD_V:
            skipped_lv_pairs.append({"a": a, "b": b, "voltage": v})
            continue
        absent = [n for n in (a, b) if n not in bg.nets]
        if absent:
            skipped.extend(n for n in absent if n not in skipped)
            continue
        vs, summ = sweep_pair(bg, a, b, v, coating, cache,
                              f"{a} (pair {v:.0f} V)", scopes, bellies,
                              nrules, tol)
        violations.extend(vs)
        checked.append({"net": a, "other_net": b, "voltage": v,
                        "voltage_pair": True, "pairs_checked": len(summ),
                        "pairs": summ})

    for u in understated_pairs(cons, vmap):
        violations.append(violation(
            SCRIPT, "warning", None, None, u["a"], [],
            (f"voltage_pairs {u['a']}-{u['b']} declares {u['voltage']:.0f} V, "
             f"below {u['node_net']}'s own {u['node_voltage']:.0f} V; the pair "
             f"overrides the derived difference, so spacing is judged at the "
             f"lower figure. Raise it, or add a \"why\" saying why the nets "
             f"never see more"),
            SCRIPT, kind="creepage_pair_understated", other_net=u["b"],
            pair_voltage=checklib.rnd(u["voltage"]),
            node_net=u["node_net"],
            node_voltage=checklib.rnd(u["node_voltage"])))

    if rules is not None:
        for u in unruled_nets(bg, vmap, coating, nrules):
            parts = [f"{('outer tracks', 'lands')[i]} need {u['need'][i]:.2f} mm "
                     f"(IPC-2221 {u['rows'][i]}), "
                     + ("no rule covers them" if u["have"][i] is None else
                        f"the rules give {u['have'][i]:.2f} mm")
                     for i in u["short"]]
            violations.append(violation(
                SCRIPT, "warning", None, None, u["net"], [],
                (f"{u['net']} is declared {u['voltage']:.0f} V but no "
                 f"net-wide .kicad_dru clearance rule holds it to its "
                 f"IPC-2221 spacing: {'; '.join(parts)}. KiCad DRC will "
                 "pass copper routed at the default clearance; run "
                 "rules_gen.py or add the rule"),
                SCRIPT, kind="hv_net_unruled",
                voltage=checklib.rnd(u["voltage"]), rows=u["rows"],
                required_mm=[checklib.rnd(x) for x in u["need"]],
                dru_mm=[None if x is None else checklib.rnd(x)
                        for x in u["have"]],
                dru_rules=u["rules"]))
    for r in negative_returns(bg, vmap):
        how = ("its name reads as a return" if not r["via"] else
               f"it joins {r['ground']} at DC through "
               f"{', '.join(r['via'])}")
        violations.append(violation(
            SCRIPT, "warning", None, None, r["net"], list(r["via"]),
            (f"{r['net']} is declared {r['voltage']:.0f} V in voltages but "
             f"{how}: a return sits at 0 V, so spacing to it is judged at "
             "the wrong difference. Fix the sign or the name, or declare the "
             "rail that net is the return of"),
            SCRIPT, kind="creepage_return_negative",
            voltage=checklib.rnd(r["voltage"]), joined_to=r["ground"],
            via=r["via"]))

    not_judged = undeclared_nets(bg, vmap, cons, vpairs)
    if rules is None and any(abs(v) > HV_THRESHOLD_V and n in bg.nets
                             for n, v in vmap.items()):
        not_judged.append(
            "no .kicad_dru beside the board, so whether DRC holds the nets "
            f"declared above {HV_THRESHOLD_V:.0f} V to their IPC-2221 "
            "clearance was not judged (hv_net_unruled)")
    not_judged += [f"{n}: listed above {HV_THRESHOLD_V:.0f} V but not on the "
                   "board (renamed?)" for n in skipped
                   if abs(vmap.get(n, HV_THRESHOLD_V + 1)) > HV_THRESHOLD_V]
    swept = any(c["pairs_checked"] for c in checked)
    nothing = None
    if not swept and not violations:
        nothing = ("no voltages or voltage_pairs in constraints: every net "
                   "reads as 0 V" if not vmap and not vpairs else
                   f"no two nets with copper on one layer are declared more "
                   f"than {HV_THRESHOLD_V:.0f} V apart")

    # sidecar-adoption lint (T6, facts only - never a violation): when no
    # coating is declared and findings were adjudicated on the uncoated
    # B2/B3 rows, a "coating" constraints key would change those verdicts.
    # The carrier run burned 2 fixer attempts on exactly this gap.
    hint: dict = {}
    if coating == "none":
        n = sum(1 for v in violations
                if v.get("kind") not in ("hv_margin_thin", "hv_net_unruled")
                and {"B2", "B3"} & set(v.get("rows") or []))
        if n:
            hint = {"coating_undeclared_hint": True,
                    "coating_undeclared_count": n}

    payload = checklib.report(SCRIPT, args.pcb, violations, checked=checked,
                              skipped_absent_nets=skipped,
                              skipped_low_voltage_pairs=skipped_lv_pairs,
                              coating=coating, etch_tolerance_mm=tol,
                              dru_footprint_scopes=[
                                  {"rule": s["rule"], "ref": s["ref"],
                                   "min_mm": s["min_mm"],
                                   "courtyard_found":
                                       s["courtyard_poly"] is not None,
                                   **({"layer": s["layer"]}
                                      if s["layer"] else {})}
                                  for s in scopes],
                              nothing_to_judge=nothing, not_judged=not_judged,
                              **({"under_bodies": [
                                  {"ref": b["ref"], "side": b["side"],
                                   "source": b["source"]} for b in bellies]}
                                 if coating == "conformal" else {}),
                              **hint)
    return payload, args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    raise SystemExit(main())

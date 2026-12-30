"""check_converter.py - a buck's or boost's inductor and switch against its
IC's current limits and minimum on-time (P8 verify suite; #355).

Each inductor with one end on a switch node that one switcher IC drives is a
converter. check_current's ripple readers (#798, #816) give its input and
output voltages, L and fsw, from the rail voltages below, the inductor's
Value, and reference/converter_fsw.yaml or a block's fsw_khz. A part whose
frequency one resistor sets has an `rt` row: fsw = k / (R + offset) from its
datasheet, R the one fitted resistor from the IC's RT pin to ground, inside
the datasheet's range only, else not judged (#1458). The load is the output
rail's power entry current_a. The inductor's saturation current is the
block's operating_point inductor_isat_a, else the lowest Isat of the
reference/inductor_ratings.yaml rows that its Value or an MPN-like property
matches (#1497); the record's isat_source says which.

Rail voltages (#1433), strongest first; each record's vin_source and
vout_source say which, and vin_inferred / vout_inferred say how:
  declared  constraints `voltages`.
  divider   the switcher's plain two-resistor FB divider, both resistors read
            from the board: Vout = Vref * (1 + Rtop / Rbottom), Vref from a
            cited reference/regulator_vref.yaml row (check_ratings.
            fb_divider), with the parts and the window over Vref and
            resistor tolerance. It sets the divider's top net and the nets
            tied to it by net ties and 0 ohm parts.
  net name  a name like 3V3 or +12V (check_ratings.volts_from_name): weaker,
            so an error that rests on it is a warning and says so.
A net with none of the three takes the voltage of a net that a net tie or a
fitted 0 ohm part joins it to, the strongest of them, with its basis kept
and the ties named ("carried from +5V across NT3"): a converter whose input
is another converter's output, or a rail tied in (#1459). Ferrites, load
switches and diodes are not crossed, nor ground nets. Tied nets whose
voltages disagree, or that are tied to a net whose voltage is unknown, get
none.
A net whose name disagrees with its divider (outside the window and more
than 5 % off the nominal) gets no voltage, and a converter on it is not
judged, with both readings. An IC whose ground pins (GND, AGND, PGND) are all
on a net that isn't board ground is an inverter: its FB is referred to its
negative output, so its divider sets no rail voltage and its nets get none
(#1458). A converter whose input has none of the three is not judged and
names the input pin's net.

Which way a converter runs is read from the board: a diode from the switch
node, or the IC's output pin, on a rail above the inductor's makes it a boost;
else it is a buck. A net that holds only the IC and a capacitor to the switch
node is its bootstrap supply, not an input. An IC whose pads carry no pin
names in the board file takes them from its verified
reference/part_pinouts.yaml row for that footprint.
With no row either, and a boost block at the higher rail but no buck block at
the lower one, it is not judged (check_current._maybe_boost). Then:

  buck   dI = (Vin - Vout) * Vout / (Vin * fsw * L)        TI SLVA477C eq. 1, 2
         Ipeak = Iout + dI / 2                             SLVA477C eq. 4
         Iout max = Ilim(min) - dI / 2                     SLVA477C eq. 3
         with only a DC load limit (load_limit_a, a valley-limited part):
         Iout max = Iload(min) - dI(its test circuit) / 2 + dI / 2
         ton = Vout / (Vin * fsw)
  boost  D = 1 - Vin / Vout (lossless; losses raise D a little, so Ipeak
         here is a lower bound)
         dI = Vin * D / (fsw * L)                          TI SLVA372D eq. 2
         Ipeak = dI / 2 + Iout / (1 - D)                   SLVA372D eq. 4
         Iout max = (Ilim(min) - dI / 2) * (1 - D)         SLVA372D eq. 3
         with only a valley limit (a valley-mode boost):
         Iout max = (Ivalley(min) + dI / 2) * (1 - D)      TI SLVSGK6B eq. 1
         RHP zero = Vout * (1 - D)^2 / (2 pi L Iout)

Findings, all on the inductor and its IC. With no load stated, the ones
that need none still run (#1497): ripple against Isat, the ripple alone
against the switch limit, and Isat against the limit; the record keeps the
load the switch limit allows (iout_max_a) and, for a buck, the output cap's
RMS ripple current dI / sqrt(12) (cout_ripple_rms_a, recorded only: no cap
ripple ratings are read). For these two no-load findings a buck's dI is
taken at its highest input (operating_point vin_max_v, else the stated
input); the load checks keep the stated input's dI.
A boost works hardest at its lowest input: the inductor carries Iout / (1 - D)
and the switch limit allows less load. So where constraints `voltages` gives
its input net a `min` below the stated voltage, the peak, Isat and load checks
run there too, a finding is raised at the harder of the two inputs, and the
record holds the figures at the lowest input under low_input. With no `min` the
record says it was judged at the stated input only. A boost's no-load dI is the
most in that range (it peaks at Vin = Vout / 2).
  converter_ripple_over_isat
                          error: half the ripple alone, at no load, reaches
                          the inductor's Isat.
  converter_no_headroom   error: half the ripple alone, at no load, reaches
                          the IC's minimum peak switch limit.
  converter_isat_low      error: the inductor's stated saturation current
                          (block operating_point inductor_isat_a) is below
                          the peak current at the stated load.
  converter_overload      error: the stated load is more than the IC's
                          minimum switch current limit allows: the peak
                          limit, less half the ripple (and, for a buck, the
                          valley limit plus half the ripple); with a valley
                          limit only, the valley limit plus half the ripple.
  converter_isat_below_limit
                          warning: Isat is below the current limit the
                          datasheet names for it (reference/converter_
                          limits.yaml isat_floor), else below the peak
                          limit's typical. A short drives the switch to its
                          limit. Part-dependent, so never an error.
  converter_min_on_time   warning: a buck's on-time at its highest input
                          (operating_point vin_max_v, else the stated input)
                          is under the IC's minimum: it folds back fsw or
                          skips pulses.
  converter_snubber_overpower
                          error: an R in series with a C from the switch
                          node to ground or the input (DNP parts included)
                          burns P = C * V^2 * fsw, V the node's swing (a
                          buck's highest input, a boost's output), over the
                          R's rating (a Power property, a wattage in its
                          Value, else its chip size's thick-film default)
                          derated to constraints ambient_c (else 25 C, said
                          so; full to 70 C, nothing at 155 C) (#1584).
  converter_cout_low      error: the rated capacitance on the output net,
                          the summed Values of the fitted capacitors from it
                          to ground (DNP ones named, not counted), is below
                          the C_OUT the IC's datasheet table lists for the
                          board's fsw and Vout (reference/converter_cout.yaml,
                          a row within 10 % of fsw and 5 % of Vout; with two,
                          the larger) (#1584 item 2). An IC with no row there
                          is not judged for it, recorded only; one with a
                          table but no row near the board's fsw and Vout is
                          not judged and says which rows there are.
  converter_fb_ripple_low error: a constant on-time buck (its
                          converter_limits.yaml row has control: cot) whose
                          FB has no injection network (a cap from FB to a
                          net other than ground) and whose ripple at FB,
                          dI x the output bank's ESR / the divider's lowest
                          Vout/Vfb, is below the row's fb_ripple_min_mv
                          (#1584 item 3). ESR comes from constraints
                          ldo_caps esr_ohm, else a ceramic's class default
                          by capacitance (pdnlib), plus any series R; a
                          non-ceramic with no stated ESR is not judged. An
                          injection network found is recorded, not judged.
The ripple ratio, dI against the datasheet's band of the IC's rated current
(or SLVA477C's 20 to 40 % of the load, eq. 6, with no row), goes in each
converter's record (ripple_ratio, ripple_in_band) and is not a finding: it is
design guidance, and a ratio outside it is not a fault by itself. A boost's
right-half-plane zero goes there too.

The block for a converter is the buck or boost block whose vout_v is the
output's voltage (operating_point "inductor" names it when two share one).
A check that needs an input the board doesn't state goes to not_judged and
names it; a pass that needs vin_max_v is not judged without it. A row of
converter_limits.yaml or converter_fsw.yaml not `verified: true` sends its
findings to not_judged, and so does an inductor_ratings.yaml row not
`verified: true` for the findings that use its Isat, and a
converter_cout.yaml row not `verified: true` for converter_cout_low.

Layout is not judged here (#1581 item 3), so a converter that passes passed on
its parts alone. The switch node's size is judged by check_current, only when
its power entry sets max_length_mm / max_area_mm2; the input hot loop by
check_decoupling, only for caps declared role reg_input. Each record says
layout "not judged", and the report's layout fact says the same.

CLI: --pcb board.kicad_pcb [--constraints c.json] [--table limits.yaml]
     [--out report.json]; exit 0 pass / 1 violations / 2 error (SPEC 6).
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import checklib  # noqa: E402
import geom  # noqa: E402
import check_current as cc  # noqa: E402
import check_ratings as cr  # noqa: E402
import check_ldo_esr as le  # noqa: E402
import engcalc  # noqa: E402

SCRIPT = "check_converter"
SOURCE = SCRIPT
TABLE = HERE.parent / "reference" / "converter_limits.yaml"
INDUCTORS = HERE.parent / "reference" / "inductor_ratings.yaml"
COUT = HERE.parent / "reference" / "converter_cout.yaml"
COUT_FSW_TOL = 0.10   # a converter_cout.yaml row's fsw against the board's
COUT_VOUT_TOL = 0.05  # and its Vout
BUCK = "TI SLVA477C"
BOOST = "TI SLVA372D"
GENERIC_BAND = (0.2, 0.4)          # SLVA477C eq. 6, of the load
DECLARED, DIVIDER, NAME = "declared", "divider", "net name"
NAME_TOL = 0.05     # a net name's nominal against a divider's (rail_volts)


def load_table(path: Path = TABLE) -> list[dict]:
    try:
        doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise checklib.CheckError(f"converter limits table {path}: {exc}") from exc
    return [dict(r, rx=re.compile(r["match"], re.I))
            for r in doc.get("regulators") or []]


def load_inductors(path: Path = INDUCTORS) -> list[dict]:
    """The rows of reference/inductor_ratings.yaml, each with its regex."""
    try:
        doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise checklib.CheckError(f"inductor ratings table {path}: {exc}") from exc
    return [dict(r, rx=re.compile(r["match"], re.I))
            for r in doc.get("inductors") or []]


def load_cout(path: Path = COUT) -> list[dict]:
    """The rows of reference/converter_cout.yaml, each with its regex."""
    try:
        doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise checklib.CheckError(f"output capacitance table {path}: {exc}") from exc
    return [dict(r, rx=re.compile(r["match"], re.I))
            for r in doc.get("regulators") or []]


# fields that are prose or links, never a part number
_NOT_MPN = {"datasheet", "description", "ki_fp_filters", "footprint",
            "reference", "type", "rating", "package"}


def _inductor_rating(bg: geom.BoardGeom, ind: str, irows: list[dict]):
    """(Isat, [rows]) for an inductor whose Value or an MPN-like field
    matches reference/inductor_ratings.yaml, the lowest Isat where fields
    match rows that differ; None with no match."""
    fp = bg.footprints.get(ind) or {}
    fields = [fp.get("value") or ""] + [
        str(v) for k, v in (fp.get("props") or {}).items()
        if k.lower() not in _NOT_MPN and k.lower().split("#")[0].strip()
        not in _NOT_MPN]
    fields = [re.sub(r"\s+", "", f).upper() for f in fields if f]
    hits = [r for r in irows if any(r["rx"].match(f) for f in fields)]
    if not hits:
        return None
    return min(float(r["isat_a"]) for r in hits), hits


def _num(op: dict, key: str) -> float | None:
    v = op.get(key)
    return float(v) if isinstance(v, (int, float)) and not isinstance(
        v, bool) else None


def _refs(block: dict) -> set:
    """The parts a block names in its `ref` or `refs`."""
    v = [block.get("ref"), *(block["refs"] if isinstance(block.get("refs"), list)
                             else [block.get("refs")])]
    return {r for r in v if isinstance(r, str)}


def _block(blocks: list, topology: str, vout: float, ind: str, ic: str):
    """The operating point of the block for this converter, {} with none.
    A block that names the inductor or the IC may state its design output
    (12 V) where the rail is declared at the top of its tolerance (12.4 V),
    so it matches within NAME_TOL; any other must state the rail's volts."""
    ours = [(b, b.get("operating_point") or {}) for b in blocks
            if topology in str(b.get("topology", ""))]
    found = [op for _, op in ours if _num(op, "vout_v") == vout]
    named = [op for op in found if op.get("inductor") == ind]
    if named:
        return named[0]
    near = [op for b, op in ours
            if (op.get("inductor") == ind
                or (ic in _refs(b) and not op.get("inductor")))
            and (v := _num(op, "vout_v")) is not None
            and abs(v - vout) <= NAME_TOL * vout]
    if len(near) == 1:
        return near[0]
    return found[0] if len(found) == 1 else {}


def _inductor_nodes(bg: geom.BoardGeom):
    """(inductor, switch node, rail) for each 2-net inductor with one end on
    a switch node."""
    for ind in sorted(r for r in bg.footprints if re.fullmatch(r"L\d+", r)):
        nets = sorted({p.net for p in bg.pads_of(ref=ind) if p.net})
        nodes = [n for n in nets if cc._switchers_on(bg, n)]
        if len(nodes) != 1 or len(nets) != 2:
            continue
        yield ind, nodes[0], next(n for n in nets if n != nodes[0])


def _two_pin(bg: geom.BoardGeom, ref: str) -> list[str] | None:
    """A part's two distinct nets, or None."""
    nets = sorted({p.net for p in bg.pads_of(ref=ref) if p.net})
    return nets if len(nets) == 2 else None


def _r_rating(bg: geom.BoardGeom, ref: str) -> tuple[float | None, str]:
    """A resistor's power rating at 70 C: a Power property or a wattage in
    its Value, else its package's thick-film default (engcalc)."""
    fp = bg.footprints[ref]
    for k, v in sorted((fp.get("props") or {}).items()):
        if re.match(r"power", k, re.I) and engcalc.parse_watts(v):
            return engcalc.parse_watts(v), f"its {k} property"
    w = engcalc.parse_watts(fp.get("value"))
    if w:
        return w, "its Value"
    w = engcalc.resistor_rating_w(fp.get("lib"))
    return (w, f"{engcalc.package_code(fp.get('lib'))} package default") \
        if w else (None, "unknown")


def snubbers(bg: geom.BoardGeom, node: str, ends: set[str]):
    """(R, C, middle net, end net) for each R in series with a C from the
    switch node to one of `ends` (ground, the input), in either order, DNP
    parts included: the middle net carries nothing else (#1584 item 1)."""
    out = []
    for first in sorted(r for r in bg.footprints if re.fullmatch(r"[RC]\d+", r)):
        nets = _two_pin(bg, first)
        if not nets or node not in nets:
            continue
        mid = next(n for n in nets if n != node)
        if mid in ends or cr.is_ground(mid):
            continue
        on_mid = {p.ref for p in bg.pads_of(net=mid)} - {first}
        if len(on_mid) != 1:
            continue
        second, = on_mid
        if second[0] == first[0] or not re.fullmatch(r"[RC]\d+", second):
            continue
        nets2 = _two_pin(bg, second)
        if not nets2 or mid not in nets2:
            continue
        end = next(n for n in nets2 if n != mid)
        if end in ends or cr.is_ground(end):
            r, c = (first, second) if first[0] == "R" else (second, first)
            out.append((r, c, mid, end))
    return out


def output_caps(bg: geom.BoardGeom, net: str):
    """([(ref, farads or None)], [dnp refs]): the capacitors with one pad on
    `net` and the other on ground, fitted and DNP apart (#1584 item 2)."""
    fitted, dnp = [], []
    caps = [r for r in bg.footprints if re.fullmatch(r"C\d+", r)]
    for ref in sorted(caps, key=lambda r: int(r[1:])):
        nets = _two_pin(bg, ref)
        if not nets or net not in nets:
            continue
        if not cr.is_ground(next(n for n in nets if n != net)):
            continue
        fp = bg.footprints[ref]
        if cr._is_dnp({"dnp": "dnp" in fp.get("attrs", ()),
                       "value": fp.get("value")}):
            dnp.append(ref)
            continue
        fitted.append((ref, engcalc.part_value(fp.get("value"), "C")))
    return fitted, dnp


def _fb_names(part: dict) -> dict:
    """pad -> pin name ('~{FB}' -> 'FB', 'FB_3' on pad 3 -> 'FB')."""
    out = {}
    for pad, fn in (part.get("fns") or {}).items():
        name = str(fn).strip()
        if name.endswith(f"_{pad}"):
            name = name[: -len(pad) - 1]
        out[pad] = re.sub(r"~\{([^}]*)\}", r"\1", name)
    return out


def _floating_ground(part: dict) -> str | None:
    """The net of a part's ground pins (GND, AGND, PGND) when none of them is
    on board ground: an inverting converter whose ground is its negative
    output. None when one is on board ground, or the part names no ground
    pin."""
    nets = sorted({part["pads"][pad] for pad, name in _fb_names(part).items()
                   if pad in part.get("pads", {}) and part["pads"][pad]
                   and cr.GROUND_RE.match(name.upper())})
    if not nets or any(cr.is_ground(n) for n in nets):
        return None
    return ", ".join(nets)


def _link_nets(r: dict) -> list[str] | None:
    """The two nets a fitted net tie or 0 ohm part joins, else None."""
    nets = sorted(set((r.get("pads") or {}).values()))
    if len(nets) != 2 or cr._is_dnp(r):
        return None
    kind = cr._fb_kind(r)
    if kind == "tie" or (kind == "res" and
                         engcalc.parse_value(r["value"]) == 0 and
                         re.match(r"^\s*0", str(r["value"]))):
        return nets
    return None


def _tie_path(edges: list[tuple[str, str, str]], src: str, dst: str) -> str:
    """The refs of the net ties and 0 ohm parts on the shortest path from
    net src to net dst, in order."""
    prev: dict[str, tuple[str, str] | None] = {src: None}
    todo = [src]
    while todo and dst not in prev:
        n = todo.pop(0)
        for ref, a, c in edges:
            for x, y in ((a, c), (c, a)):
                if x == n and y not in prev:
                    prev[y] = (n, ref)
                    todo.append(y)
    refs: list[str] = []
    while prev.get(dst):
        dst, ref = prev[dst]
        refs.append(ref)
    return ", ".join(reversed(refs))


def _carry_ties(same: dict, edges: list, volts: dict, basis: dict,
                conflicts: dict) -> None:
    """A net with no voltage of its own takes the one of the nets a net tie
    or 0 ohm part joins it to (#1459): a converter's input tied to +5V, or
    to another converter's output, reads that rail. The strongest source
    goes (declared, then divider, then name) and keeps its basis, so a
    voltage read from a name only is still weak. Tied nets whose voltages
    disagree, or that are tied to a net whose voltage is unknown, get none.
    Ground nets are not carried, and ferrites, load switches and diodes are
    not crossed."""
    rank = {DECLARED: 0, DIVIDER: 1, NAME: 2}
    for group in sorted({tuple(g) for g in same.values()}):
        group = [n for n in group if not cr.is_ground(n)]
        bad = [n for n in group if n in conflicts]
        if bad:
            for n in group:
                if n not in conflicts and (n not in volts
                                           or "tied_from" in basis[n]):
                    conflicts[n] = (
                        f"{n} is tied across {_tie_path(edges, bad[0], n)} "
                        f"to {bad[0]}, whose voltage is unknown: "
                        f"{conflicts[bad[0]]}")
                    volts.pop(n, None)
                    basis.pop(n, None)
            continue
        have = [n for n in group if n in volts]
        empty = [n for n in group if n not in volts]
        if not have or not empty:
            continue
        vals = [volts[n] for n in have]
        if max(vals) - min(vals) > NAME_TOL * max(abs(v) for v in vals):
            for n in empty:
                conflicts[n] = (
                    f"{n} is tied to nets that disagree: " + ", ".join(
                        f"{h} {volts[h]:.3g} V ({basis[h]['source']}, across "
                        f"{_tie_path(edges, h, n)})" for h in sorted(have))
                    + ", so its voltage is unknown")
            continue
        src = min(have, key=lambda n: (rank[basis[n]["source"]], n))
        origin = basis[src].get("tied_from", src)
        how = basis[src]["how"].split(", carried from ")[0]
        for n in empty:
            path = _tie_path(edges, origin, n)
            volts[n] = volts[src]
            basis[n] = dict(basis[src], tied_from=origin, ties=path,
                            how=f"{how}, carried from {origin} across {path}")


def _tied_nets(board: list[dict]) -> dict[str, list[str]]:
    """net -> every net joined to it by net ties and fitted 0 ohm parts, as
    check_ratings._fb_network merges them: a divider on one sets them all."""
    parent: dict[str, str] = {}

    def find(n: str) -> str:
        while parent.get(n, n) != n:
            n = parent[n]
        return n

    for r in board:
        nets = _link_nets(r)
        if nets:
            a, c = find(nets[0]), find(nets[1])
            if a != c:
                parent[max(a, c)] = min(a, c)
    groups: dict[str, list[str]] = {}
    for n in list(parent) + list(parent.values()):
        groups.setdefault(find(n), [])
        if n not in groups[find(n)]:
            groups[find(n)].append(n)
    return {n: sorted(g) for g in groups.values() for n in g}


def _name_agrees(v: float, nom: float, lo: float, hi: float) -> bool:
    """A net name is a nominal label: it agrees with a divider when it is
    inside the divider's window or within NAME_TOL of its nominal."""
    return lo - cr.EPS <= v <= hi + cr.EPS or abs(v - nom) <= NAME_TOL * nom


def rail_volts(bg: geom.BoardGeom, cons: dict):
    """(volts, basis, conflicts) for every net: the declared voltage
    (constraints `voltages`), else the voltage a switcher's plain two-resistor
    FB divider sets (Vref from a cited reference/regulator_vref.yaml row times
    1 + Rtop/Rbottom, check_ratings.fb_divider), else the one its name gives
    (check_ratings.volts_from_name). basis[net] says which, with the parts.
    A net whose name and divider disagree gets no voltage: conflicts[net]
    says why."""
    volts: dict[str, float] = {}
    basis: dict[str, dict] = {}
    conflicts: dict[str, str] = {}
    for net, v in cc._declared_volts(cons).items():
        volts[net] = v
        basis[net] = {"source": DECLARED, "how": "constraints voltages"}
    nets = {p.net for p in bg.pads_of() if p.net}
    named = {n: v for n in nets if (v := cr.volts_from_name(n)) is not None}
    ics = sorted({ic for _, node, _ in _inductor_nodes(bg)
                  for ic in cc._switchers_on(bg, node)})
    if ics:
        board = [b for b in cr.load_parts_on_board(bg.path) if b["in_bom"]]
        vsrc = {n: "net name" for n in named}
        vsrc.update({n: "constraints" for n in volts})
        ctx = {"board": board, "bom_by_lcsc": {}, "volts": {**named, **volts},
               "vsrc": vsrc, "blocks": {}, "vrefs": cr.load_vrefs(),
               "not_judged": []}
        by_ref = {b["ref"]: b for b in board}
        same = _tied_nets(board)
        edges = [(r["ref"], *ns) for r in board if (ns := _link_nets(r))]
        for ic in ics:
            b = by_ref.get(ic)
            if b is None:
                continue
            texts = [t for t in (b.get("value"), b.get("mpn")) if t]
            mpn = b.get("mpn") or b.get("value") or ""
            fb = cr.fb_pins_unextracted(b, _fb_names(b), mpn)
            div = cr.fb_divider(b, fb, ctx) if fb else None
            vr = cr.find_vref(texts, ctx["vrefs"])
            if not div or not div.get("out") or not div.get("plain") \
                    or div.get("pots") or vr is None:
                continue
            vref, vtol, src, verified = vr
            floating = _floating_ground(b)
            if floating:
                # an inverter's FB is referred to its own ground, the
                # negative rail: the divider gives no voltage to board ground
                why = (f"{ic}'s ground pin is on {floating}, not board "
                       f"ground, so its divider {div['how']} sets no rail "
                       f"voltage (an inverting converter)")
                for net in dict.fromkeys(n for n in (
                        div["out"], div.get("rail"),
                        *same.get(div["out"], ())) if n):
                    if not (net in basis and basis[net]["source"] == DECLARED):
                        conflicts.setdefault(net, why)
                        volts.pop(net, None)
                        basis.pop(net, None)
                continue
            nom = vref * div["ratio_nom"]
            lo = vref * (1 - vtol) * div["ratio_lo"]
            hi = vref * (1 + vtol) * div["ratio_hi"]
            how = (f"inferred from {ic}'s divider {div['how']}: Vref "
                   f"{vref:g} V x (1 + Rtop/Rbottom) = {nom:.3g} V "
                   f"({lo:.3g}-{hi:.3g} V; Vref from {src.split(',')[0]}"
                   + ("" if verified else "; unverified") + ")")
            for net in dict.fromkeys(n for n in (div["out"], div.get("rail"),
                                                 *same.get(div["out"], ()))
                                     if n):
                if net in volts and basis[net]["source"] == DECLARED:
                    continue    # check_ratings judges a declared rail (#832)
                if net in named and not _name_agrees(named[net], nom, lo, hi):
                    conflicts[net] = (
                        f"{net}'s name says {named[net]:g} V but {ic}'s "
                        f"divider {div['how']} sets {nom:.3g} V ({lo:.3g}-"
                        f"{hi:.3g} V at Vref {vref:g} V), so its voltage is "
                        f"unknown")
                    volts.pop(net, None)
                    basis.pop(net, None)
                    continue
                if net in conflicts:
                    continue
                if net in basis and basis[net]["source"] == DIVIDER:
                    if abs(volts[net] - nom) > NAME_TOL * nom:
                        conflicts[net] = (f"two dividers set {net}: "
                                          f"{basis[net]['how']}; {how}")
                        volts.pop(net)
                        basis.pop(net)
                    continue
                volts[net] = nom
                basis[net] = {"source": DIVIDER, "how": how,
                              "parts": div["top"], "ic": ic,
                              "vref_verified": verified,
                              "window_v": [checklib.rnd(lo, 4),
                                           checklib.rnd(hi, 4)]}
                # the net Rtop lands on; the others are reached across ties
                top = [n for n in (by_ref.get(div["top"][0]) or {}).get(
                    "pads", {}).values() if n == div["out"]
                    or n in same.get(div["out"], ())]
                if top and net not in (top[0], div.get("rail")):
                    path = _tie_path(edges, top[0], net)
                    basis[net].update(
                        tied_from=top[0], ties=path,
                        how=f"{how}, carried from {top[0]} across {path}")
    for net, v in named.items():
        if net not in volts and net not in conflicts:
            volts[net] = v
            basis[net] = {"source": NAME,
                          "how": f"read from the net name {net} only"}
    if ics:
        _carry_ties(same, edges, volts, basis, conflicts)
    return volts, basis, conflicts


VIN_PIN = re.compile(r"[PA]?V?IN\d?", re.I)


def _pin(pad) -> str:
    """A pad's pin name as VIN_PIN reads it: a trailing _<pad number> cut,
    then KiCad's overbar, subscript and superscript markup dropped
    (check_current.unmarked): '~{VIN}', 'VIN_3' on pad 3, 'V_{IN}_6' on pad
    6 and 'V^{IN}' -> 'VIN' (#1458, #1460)."""
    name = str(pad.pinfunction or "").strip()
    if name.endswith(f"_{pad.number}"):
        name = name[: -len(pad.number) - 1]
    return cc.unmarked(name).strip()


def _no_volts(net: str, conflicts: dict) -> str:
    return conflicts.get(net) or (
        f"{net} has no voltage: none declared, no feedback divider sets it, "
        f"and its name gives none")


def converters(bg: geom.BoardGeom, cons: dict):
    """(inductor, node, rail, reading) for each inductor on a switch node,
    the reading a dict of the converter's inputs or a string naming what
    can't be read. Each reading's vin_basis and vout_basis say where its
    voltages came from (rail_volts)."""
    volts, basis, conflicts = rail_volts(bg, cons)
    blocks = cons.get("blocks") or []
    out = []
    for ind, node, rail in _inductor_nodes(bg):
        if rail not in volts:
            out.append((ind, node, rail, _no_volts(rail, conflicts)))
            continue
        outs = cc._boost_rails(bg, rail, node, volts)
        if len(outs) > 1:
            out.append((ind, node, rail, f"{node} lifts {rail} to {len(outs)} "
                                         f"rails; can't tell its output"))
        elif outs:
            vin, vout = volts[rail], volts[outs[0]]
            got = cc._boost_inputs(bg, ind, node, vin, vout,
                                   _blocks_at(blocks, vout, basis[outs[0]]))
            if isinstance(got, str):
                out.append((ind, node, rail, got))
                continue
            ic, henries, fsw, where = got
            out.append((ind, node, rail, {
                "topology": "boost", "ic": ic, "L_h": henries, "fsw_hz": fsw,
                "fsw_source": where, "vin_v": vin, "vout_v": vout,
                "out_net": outs[0], "vin_net": rail,
                "vin_basis": basis[rail], "vout_basis": basis[outs[0]]}))
        else:
            term = cc._buck_output(bg, rail, ind, node, volts,
                                   _blocks_at(blocks, volts[rail],
                                              basis[rail]))
            if isinstance(term, str):
                why = [conflicts[p.net] for ic in cc._switchers_on(bg, node)
                       for p in bg.pads_of(ref=ic) if p.net in conflicts]
                if "rails above" in term:
                    # name the IC's input pin net that has no voltage
                    why += [f"{ic}'s {_pin(p)} pin: "
                            + _no_volts(p.net, conflicts)
                            for ic in cc._switchers_on(bg, node)
                            for p in bg.pads_of(ref=ic)
                            if p.net and p.net not in volts
                            and VIN_PIN.fullmatch(_pin(p))]
                out.append((ind, node, rail, "; ".join(
                    [term] + list(dict.fromkeys(why)))))
                continue
            got = dict(term["inputs"])
            vin_net = next(p.net for p in bg.pads_of(ref=term["from"])
                           if p.net and p.net != node
                           and volts.get(p.net) == got["vin_v"])
            out.append((ind, node, rail, {
                "topology": "buck", "ic": term["from"], "L_h": got["L_h"],
                "fsw_hz": got["fsw_hz"], "fsw_source": got["fsw_source"],
                "vin_v": got["vin_v"], "vout_v": got["vout_v"],
                "out_net": rail, "vin_net": vin_net,
                "vin_basis": basis[vin_net], "vout_basis": basis[rail]}))
    return out


def _blocks_at(blocks: list, vout: float, basis: dict) -> list:
    """The blocks, with an inferred output's vout_v snapped to it: a block
    whose vout_v sits within NAME_TOL of a voltage the board doesn't declare
    is that output's block."""
    if basis["source"] == DECLARED:
        return blocks
    out = []
    for b in blocks:
        op = b.get("operating_point") or {}
        v = _num(op, "vout_v")
        if v is not None and v != vout and abs(v - vout) <= NAME_TOL * vout:
            b = dict(b, operating_point=dict(op, vout_v=vout))
        out.append(b)
    return out


def _row(bg: geom.BoardGeom, ic: str, rows: list[dict]) -> dict | None:
    return cc._fsw_row(bg, ic, rows)


def _fmt(a: float) -> str:
    return f"{a:.3g} A"


def _boost_ripple(vin: float, vout: float, fsw: float, henries: float) -> float:
    """A boost's dI at this input (SLVA372D eq. 2)."""
    return vin * (1 - vin / vout) / (fsw * henries)


def _lowest_input(cons: dict, rd: dict) -> float | None:
    """The input net's declared minimum (constraints voltages[].min), when it
    lies above 0 V and below the input the converter is read at. A voltage
    carried across a tie takes the minimum of the net it came from."""
    net = rd["vin_basis"].get("tied_from") or rd["vin_net"]
    for e in cons.get("voltages") or []:
        if e.get("net") == net:
            low = _num(e, "min")
            if low is not None and 0 < low < rd["vin_v"]:
                return low
    return None


def _ceiling(row: dict, topo: str, ripple: float, duty: float, ref: str):
    """(amps, why, cite): the load the row's minimum switch limit allows at
    this ripple and duty, amps None when the row states no minimum."""
    pk, vl = row.get("peak_limit_a") or {}, row.get("valley_limit_a") or {}
    if pk.get("min") is not None:
        cap = pk["min"] - ripple / 2
        why, cite = f"peak limit {pk['min']:g} A min less dI/2", f"{ref} eq. 3"
        if cap <= 0:
            return 0.0, why, cite
        if topo != "boost" and vl.get("min") is not None \
                and vl["min"] + ripple / 2 < cap:
            cap = vl["min"] + ripple / 2
            why = f"valley limit {vl['min']:g} A min plus dI/2"
    elif vl.get("min") is not None:
        # A valley-mode part states no peak limit: the switch current at the
        # valley is Ilim, so the inductor's average is Ilim + dI/2 (TI
        # SLVSGK6B eq. 1 for a boost).
        cap = vl["min"] + ripple / 2
        why = f"valley limit {vl['min']:g} A min plus dI/2"
        cite = "TI SLVSGK6B eq. 1" if topo == "boost" else f"{ref} eq. 3"
    elif topo == "buck" and (row.get("load_limit_a") or {}).get("min") is not None:
        # The valley threshold is the stated DC limit less half the ripple of
        # the datasheet's own test circuit.
        dc, at = row["load_limit_a"]["min"], row["load_limit_at"]
        di = ((at["vin_v"] - at["vout_v"]) * at["vout_v"]
              / (at["vin_v"] * at["fsw_hz"] * at["L_h"]))
        cap = dc - di / 2 + ripple / 2
        why = (f"DC limit {dc:g} A min, stated at dI {_fmt(di)}, moved to this "
               f"dI")
        cite = f"{ref} eq. 3"
    else:
        return None, "", ""
    if topo == "boost":
        cap *= 1 - duty
        why = f"({why}) * (1 - D)"
    return cap, why, cite


LAYOUT_NOT_JUDGED = ("layout not judged (switch-node copper area: check_current "
                     "with max_area_mm2 / max_length_mm; input hot loop: "
                     "check_decoupling with role reg_input)")


def judge(bg: geom.BoardGeom, cons: dict | None, rows: list[dict],
          inductors: list[dict] | None = None,
          couts: list[dict] | None = None):
    """(violations, records, not_judged) over every converter on the board.
    `inductors` is reference/inductor_ratings.yaml (load_inductors) and
    `couts` reference/converter_cout.yaml (load_cout), each read when not
    given."""
    cons = cons or {}
    if inductors is None:
        inductors = load_inductors()
    if couts is None:
        couts = load_cout()
    blocks = cons.get("blocks") or []
    power = {e.get("net"): e.get("current_a") for e in cons.get("power") or []}
    fsw_unverified = {r["match"] for r in cc.fsw_rows()
                      if r.get("verified") is not True}
    viols, records, not_judged = [], [], []
    for ind, node, rail, rd in converters(bg, cons):
        if isinstance(rd, str):
            not_judged.append(f"{ind} on {node}: {rd}")
            continue
        ic, topo = rd["ic"], rd["topology"]
        vin, vout, henries, fsw = rd["vin_v"], rd["vout_v"], rd["L_h"], rd["fsw_hz"]
        op = _block(_blocks_at(blocks, vout, rd["vout_basis"]), topo, vout,
                    ind, ic)
        row = _row(bg, ic, rows)
        unverified = [r for r in ([row] if row else []) if r.get("verified") is not True]
        fsw_row = cc._fsw_row(bg, ic, cc.fsw_rows())
        if fsw_row and fsw_row["match"] in fsw_unverified:
            unverified.append(fsw_row)
        if topo == "buck":
            duty = vout / vin
            ripple = (vin - vout) * vout / (vin * fsw * henries)
            ref = BUCK
        else:
            duty = 1 - vin / vout
            ripple = _boost_ripple(vin, vout, fsw, henries)
            ref = BOOST
        vb, ob = rd["vin_basis"], rd["vout_basis"]
        rec = {"inductor": ind, "ic": ic, "topology": topo, "node": node,
               "vin_v": checklib.rnd(vin, 4), "vout_v": checklib.rnd(vout, 4),
               "vin_net": rd["vin_net"], "vout_net": rd["out_net"],
               "vin_source": vb["source"], "vout_source": ob["source"],
               "L_h": henries, "fsw_hz": fsw,
               "fsw_source": rd["fsw_source"], "duty": checklib.rnd(duty, 4),
               "ripple_a": checklib.rnd(ripple, 4),
               "limits_row": row["mpn"] if row else None,
               "layout": "not judged"}
        for side, bs in (("vin", vb), ("vout", ob)):
            if bs["source"] != DECLARED:
                rec[f"{side}_inferred"] = {k: v for k, v in bs.items()
                                           if k != "source"}
        # a boost's lowest declared input, where it works hardest
        low = None
        if topo == "boost":
            v_low = _lowest_input(cons, rd)
            if v_low is None:
                rec["low_input"] = (f"not judged: {rd['vin_net']} has no "
                                    f"declared min below {vin:g} V")
            else:
                low = {"vin_v": v_low, "duty": 1 - v_low / vout,
                       "ripple_a": _boost_ripple(v_low, vout, fsw, henries)}
                rec["low_input"] = {k: checklib.rnd(v, 4)
                                    for k, v in low.items()}
        records.append(rec)
        where = (f"{ind} ({topo}, {ic}, {vin:.3g} V to {vout:.3g} V, "
                 f"{henries * 1e6:.3g} uH at {fsw / 1e3:.4g} kHz)")
        # where an undeclared voltage came from, said on every finding
        said = "".join(
            f"; {lab} {v:.3g} V on {net} {bs['how']}"
            for lab, v, net, bs in (("Vin", vin, rd["vin_net"], vb),
                                    ("Vout", vout, rd["out_net"], ob))
            if bs["source"] != DECLARED)
        weak = [net for net, bs in ((rd["vin_net"], vb), (rd["out_net"], ob))
                if bs["source"] == NAME]
        found, missing = [], []

        isat_unverified = []

        def add(kind, sev, msg, uses_isat=False, **extra):
            if weak and sev == "error":
                # a name is weaker evidence than a declared or divider volt
                sev = "warning"
                msg += (f" (a warning, not an error: it rests on "
                        f"{' and '.join(weak)} read from the net name only)")
            found.append((checklib.violation(
                SCRIPT, sev, None, None, node, [ind, ic],
                f"{where}: {msg}{said}", SOURCE, kind=kind,
                voltage_basis={"vin": vb["source"], "vout": ob["source"]},
                **extra), uses_isat))

        iout = power.get(rd["out_net"])
        iout = float(iout) if isinstance(iout, (int, float)) else None
        isat = _num(op, "inductor_isat_a")
        if isat is not None:
            rec.update(isat_a=isat, isat_source="block operating_point "
                                                "inductor_isat_a")
        else:
            got = _inductor_rating(bg, ind, inductors)
            if got:
                isat, irows = got
                rec.update(isat_a=isat, isat_source="; ".join(
                    f"{r['mpn']}{'' if r.get('verified') is True else ' (unverified)'}"
                    for r in irows) + " (reference/inductor_ratings.yaml)")
                isat_unverified = [r for r in irows
                                   if r.get("verified") is not True]
            else:
                missing.append(
                    f"{ind} states no saturation current: no {topo} block for "
                    f"{vout:g} V gives inductor_isat_a and no part number on it "
                    f"has a row in reference/inductor_ratings.yaml, so Isat "
                    f"can't be judged against the switch limit or the ripple "
                    f"peak")
        vmax = _num(op, "vin_max_v")
        # the most ripple: a buck's grows with Vin, so at its highest input
        top = ripple
        if topo == "buck" and vmax is not None and vmax > vin:
            top = (vmax - vout) * vout / (vmax * fsw * henries)
            rec["ripple_max_a"] = checklib.rnd(top, 4)
        at_top = f" at {vmax:g} V in" if "ripple_max_a" in rec else ""
        if low:
            v_top = min(max(vout / 2, low["vin_v"]), vin)
            top = _boost_ripple(v_top, vout, fsw, henries)
            if v_top < vin:
                rec["ripple_max_a"] = checklib.rnd(top, 4)
                at_top = f" at {v_top:g} V in"
        if topo == "buck":
            # the output cap's RMS ripple current, the triangle's dI / sqrt(12)
            # (SLVA477C eq. 7's basis); recorded: no cap here states a rating
            rec["cout_ripple_rms_a"] = checklib.rnd(top / math.sqrt(12), 4)
        if isat is not None and top / 2 >= isat:
            add("converter_ripple_over_isat", "error",
                f"half the ripple, {_fmt(top / 2)}"
                f"{at_top}, reaches "
                f"Isat {_fmt(isat)} with no load at all: the inductor "
                f"saturates at every load ({rec['isat_source']})",
                uses_isat=True, isat_a=isat, ripple_peak_a=checklib.rnd(top / 2, 4))
        peak = None
        if iout is not None:
            peak = (iout + ripple / 2 if topo == "buck"
                    else ripple / 2 + iout / (1 - duty))
            rec.update(iout_a=iout, peak_a=checklib.rnd(peak, 4))
            if topo == "boost":
                rec["rhp_zero_hz"] = checklib.rnd(
                    vout * (1 - duty) ** 2 / (2 * math.pi * henries * iout), 1)
            worst, di, at = peak, ripple, ""
            if low:
                p_low = low["ripple_a"] / 2 + iout / (1 - low["duty"])
                rec["low_input"].update(
                    peak_a=checklib.rnd(p_low, 4),
                    rhp_zero_hz=checklib.rnd(
                        vout * (1 - low["duty"]) ** 2
                        / (2 * math.pi * henries * iout), 1))
                if p_low > peak:
                    worst, di = p_low, low["ripple_a"]
                    at = (f" with {rd['vin_net']} at its declared minimum "
                          f"{low['vin_v']:g} V ({_fmt(peak)} at {vin:.3g} V)")
            if isat is not None and isat < worst:
                add("converter_isat_low", "error",
                    f"Isat {_fmt(isat)} is below the peak current {_fmt(worst)} "
                    f"at {_fmt(iout)} out{at} (dI {_fmt(di)}; {ref} "
                    "eq. 4)", uses_isat=True,
                    isat_a=isat, peak_a=checklib.rnd(worst, 4),
                    **({"at_vin_v": low["vin_v"]} if at else {}))
        cap = None
        if row is None:
            missing.append(f"{ic} has no row in reference/converter_limits.yaml "
                           f"for its current limits and minimum on-time")
        else:
            pk, vl = row.get("peak_limit_a") or {}, row.get("valley_limit_a") or {}
            cap, why, cite = _ceiling(row, topo, ripple, duty, ref)
            if pk.get("min") is not None and top / 2 >= pk["min"]:
                # the worst case: a buck's ripple at its highest input
                add("converter_no_headroom", "error",
                    f"half the ripple, {_fmt(top / 2)}{at_top}"
                    f", already reaches the {_fmt(pk['min'])} minimum peak "
                    f"current limit: the switch hits its limit with no "
                    f"load ({cite})",
                    ripple_peak_a=checklib.rnd(top / 2, 4),
                    limit_a=pk["min"])
            if cap is not None:
                # the load the switch limit allows, read with no load stated
                rec["iout_max_a"] = checklib.rnd(cap, 4)
                at = ""
                if low:
                    c_low, w_low, _ = _ceiling(row, topo, low["ripple_a"],
                                               low["duty"], ref)
                    rec["low_input"]["iout_max_a"] = checklib.rnd(c_low, 4)
                    if c_low < cap:
                        at = (f" with {rd['vin_net']} at its declared minimum "
                              f"{low['vin_v']:g} V ({_fmt(cap)} at "
                              f"{vin:.3g} V)")
                        cap, why = c_low, w_low
                if iout is not None and cap > 0 and iout > cap:
                    add("converter_overload", "error",
                        f"the load {_fmt(iout)} is over the {_fmt(cap)} its "
                        f"switch limit allows{at} ({why}; {cite})",
                        iout_a=iout, iout_max_a=checklib.rnd(cap, 4),
                        **({"at_vin_v": low["vin_v"]} if at else {}))
            else:
                missing.append(f"{row['mpn']}'s row in reference/converter_"
                               f"limits.yaml has no minimum current limit, so "
                               f"the load can't be judged against what the "
                               f"switch allows")
            floor = row.get("isat_floor") or {}
            lim = (vl if floor.get("limit") == "valley" else pk)
            lim_a = lim.get("min") if floor else pk.get("typ")
            if isat is not None and lim_a is not None and isat < lim_a:
                basis = (f"{row['mpn']}'s datasheet: {floor['quote'].strip()}"
                        if floor else
                        f"below {row['mpn']}'s typical peak limit; a short "
                        f"drives the switch to its limit (part-dependent)")
                add("converter_isat_below_limit", "warning",
                    f"Isat {_fmt(isat)} ({rec['isat_source']}) is below "
                    f"{_fmt(lim_a)}, {basis}", uses_isat=True,
                    isat_a=isat, limit_a=lim_a)
            ton = row.get("ton_min_s") or {}
            if topo == "buck" and ton.get("value"):
                v_at = vmax if vmax is not None else vin
                t_on = vout / (v_at * fsw)
                rec.update(ton_s=t_on, ton_min_s=ton["value"])
                kind_s = "typical" if ton.get("kind") == "typ" else "maximum"
                if t_on < ton["value"]:
                    add("converter_min_on_time", "warning",
                        f"on-time {t_on * 1e9:.0f} ns at {v_at:g} V in is under "
                        f"the {ton['value'] * 1e9:.0f} ns minimum ({kind_s}): "
                        f"the IC folds back its frequency or skips pulses",
                        ton_ns=checklib.rnd(t_on * 1e9, 1),
                        ton_min_ns=checklib.rnd(ton["value"] * 1e9, 1))
                elif vmax is None:
                    missing.append(f"no {topo} block for {vout:g} V states "
                                   f"vin_max_v, so its on-time at the highest "
                                   f"input can't be read")
        if iout is None:
            allows = (f" (its switch limit allows up to {_fmt(cap)})"
                      if cap else "")
            missing.append(
                f"{rd['out_net']} has no power entry current_a, so the "
                f"full-load checks can't run: Isat against the peak at load, "
                f"the load against what the switch limit allows{allows}, and "
                f"ripple against the load")
        band = (row or {}).get("ripple_band")
        if band and band.get("of") == "rated" and row.get("iout_rated_a"):
            base, lo, hi = float(row["iout_rated_a"]), band["lo"], band["hi"]
            of = f"{row['mpn']}'s rated {base:g} A"
        elif iout:
            base, (lo, hi) = iout, GENERIC_BAND
            of = f"the {iout:g} A load ({BUCK} eq. 6)"
        else:
            base = None
        if base:
            ratio = ripple / base
            rec.update(ripple_ratio=checklib.rnd(ratio, 3),
                       ripple_band=[lo, hi], ripple_in_band=lo <= ratio <= hi,
                       ripple_note=f"dI {_fmt(ripple)} is {ratio:.0%} of {of}; "
                                   f"guidance {lo:.0%} to {hi:.0%}")
        rec["missing"] = missing
        held, kept = [], []
        for v, uses_isat in found:
            why = unverified + (isat_unverified if uses_isat else [])
            if why:
                names = ", ".join(r.get("mpn") or r["match"] for r in why)
                held.append(f"{v['msg']} [unverified: {names}]")
            else:
                kept.append(v)
        not_judged.extend(held)
        viols.extend(kept)
        if held and not kept:
            rec["status"] = "not_judged"
        else:
            rec["status"] = "fail" if any(
                v["severity"] == "error" for v in kept) else "checked"
        if missing:
            not_judged.extend(f"{where}: {m}" for m in missing)
        _judge_snubbers(bg, cons, rd, node, ind, op, where, said, weak,
                        fsw_row if fsw_row and fsw_row["match"]
                        in fsw_unverified else None, rec, viols, not_judged)
        _judge_cout(bg, rd, ind, where, said, weak,
                    fsw_row if fsw_row and fsw_row["match"]
                    in fsw_unverified else None, couts, rec, viols,
                    not_judged)
        _judge_fb_ripple(bg, cons, rd, ind, row, ripple, where, said, weak,
                         fsw_row if fsw_row and fsw_row["match"]
                         in fsw_unverified else None, rec, viols, not_judged)
    return viols, records, not_judged


def _judge_cout(bg, rd, ind, where, said, weak, fsw_unverified, couts, rec,
                viols, not_judged):
    """converter_cout_low: the rated capacitance from the output net to
    ground against the C_OUT the IC's datasheet lists for the board's fsw
    and Vout (reference/converter_cout.yaml; #1584 item 2). The table and the
    board are both read as rated (nameplate) capacitance."""
    row = _row(bg, rd["ic"], couts)
    if row is None:
        rec["cout"] = "not judged: no row in reference/converter_cout.yaml"
        return
    out, fsw, vout = rd["out_net"], rd["fsw_hz"], rd["vout_v"]
    fitted, dnp = output_caps(bg, out)
    known = [f for _, f in fitted if f is not None]
    total = sum(known)
    got = {"net": out, "caps": [r for r, _ in fitted], "dnp": dnp,
           "rated_f": checklib.rnd(total, 12), "row": row["mpn"]}
    rec["cout"] = got
    near = [p for p in row.get("rows") or []
            if abs(p["fsw_khz"] * 1e3 - fsw) <= COUT_FSW_TOL * p["fsw_khz"] * 1e3
            and abs(p["vout_v"] - vout) <= COUT_VOUT_TOL * p["vout_v"]]
    if not near:
        listed = ", ".join(f"{p['fsw_khz']:g} kHz {p['vout_v']:g} V"
                           for p in row.get("rows") or [])
        not_judged.append(
            f"{where}: {row['mpn']}'s output capacitor table ({row['table']}) "
            f"has no row within {COUT_FSW_TOL:.0%} of {fsw / 1e3:.4g} kHz and "
            f"{COUT_VOUT_TOL:.0%} of {vout:.3g} V (it lists {listed}), so "
            f"the capacitance on {out} isn't judged")
        return
    # two rows near the board: the one asking for more
    p = max(near, key=lambda q: q["cout"]["count"] * q["cout"]["uf"])
    n, uf = p["cout"]["count"], p["cout"]["uf"]
    need = n * uf * 1e-6
    got["need_f"] = checklib.rnd(need, 12)
    unread = [r for r, f in fitted if f is None]
    if unread:
        not_judged.append(
            f"{where}: {' and '.join(unread)} on {out}: value can't be read, "
            f"so the {n} x {uf:g} uF C_OUT {row['table']} lists isn't judged")
        return
    if total >= need:
        return
    caps = (" + ".join(f"{bg.footprints[r].get('value')} ({r})"
                       for r, _ in fitted) or "no capacitor to ground")
    msg = (f"{where}: {total * 1e6:.3g} uF rated on {out} ({caps}) is below "
           f"the {n} x {uf:g} uF = {need * 1e6:.3g} uF {row['table']} lists "
           f"for {p['fsw_khz']:g} kHz and {p['vout_v']:g} V out: the "
           f"compensation is designed around that bank, so the loop and the "
           f"load-step response are off"
           + (f"; {' and '.join(dnp)} marked DNP, not counted" if dnp else ""))
    sev = "error"
    if weak:
        sev = "warning"
        msg += (f" (a warning, not an error: it rests on "
                f"{' and '.join(weak)} read from the net name only)")
    msg += said
    held = [r for r in (row, fsw_unverified)
            if r and r.get("verified") is not True]
    if held:
        not_judged.append(f"{msg} [unverified: "
                          f"{', '.join(r.get('mpn') or r['match'] for r in held)}]")
        return
    viols.append(checklib.violation(
        SCRIPT, sev, None, None, out, [ind, rd["ic"]] + got["caps"], msg,
        SOURCE, kind="converter_cout_low", cout_f=checklib.rnd(total, 12),
        need_f=checklib.rnd(need, 12), fsw_hz=fsw, vout_v=vout))
    if rec.get("status") == "checked" and sev == "error":
        rec["status"] = "fail"


def _fb_ctx(bg: geom.BoardGeom, cons: dict):
    """(board parts by ref, the context check_ratings.fb_divider reads), as
    rail_volts builds it: net-name and declared voltages."""
    board = [b for b in cr.load_parts_on_board(bg.path) if b["in_bom"]]
    nets = {p.net for p in bg.pads_of() if p.net}
    named = {n: v for n in nets if (v := cr.volts_from_name(n)) is not None}
    declared = cc._declared_volts(cons)
    vsrc = {n: "net name" for n in named}
    vsrc.update({n: "constraints" for n in declared})
    ctx = {"board": board, "bom_by_lcsc": {}, "volts": {**named, **declared},
           "vsrc": vsrc, "blocks": {}, "vrefs": cr.load_vrefs(),
           "not_judged": []}
    return {b["ref"]: b for b in board}, ctx


def _injection(bg: geom.BoardGeom, fb: str) -> list[str]:
    """Fitted capacitors from the FB net to a net other than ground: a cap
    across Rtop, or the Cac of an RC from the switch node. Either feeds
    ripple to FB the output bank's ESR doesn't account for."""
    found = []
    for ref in sorted((r for r in bg.footprints if re.fullmatch(r"C\d+", r)),
                      key=lambda r: int(r[1:])):
        nets = _two_pin(bg, ref)
        if not nets or fb not in nets:
            continue
        if cr.is_ground(next(n for n in nets if n != fb)):
            continue
        fp = bg.footprints[ref]
        if not cr._is_dnp({"dnp": "dnp" in fp.get("attrs", ()),
                           "value": fp.get("value")}):
            found.append(ref)
    return found


def _bank_esr(bg: geom.BoardGeom, out: str, declared: dict):
    """(ohms, [what each cap's ESR rests on]) of the output bank, or
    (None, why): each fitted cap from `out` to ground, direct or through one
    series R (check_ldo_esr.bank), at its ESR from constraints ldo_caps, else
    a ceramic's class default by capacitance (pdnlib.ESR_CERAMIC, makers'
    curves near the SRF). A series R adds to its branch; branches are in
    parallel. A non-ceramic with no declared ESR leaves the bank unread."""
    import pdnlib  # noqa: PLC0415  (numpy, only for a COT row)
    caps = le.bank(bg, out, declared)
    if not caps:
        return None, f"no fitted capacitor from {out} to ground"
    branches: dict[str | None, list[float]] = {}
    said = []
    for c in caps:
        ref, via = c["ref"], c["via"]
        if c.get("esr_from") == "constraints ldo_caps":
            own, how = c["esr_ohm"], "constraints ldo_caps"
        elif c["dielectric"] == "ceramic" and c.get("uf"):
            own = pdnlib.esr_default(c["uf"] * 1e-6)
            how = "ceramic class default"
        else:
            return None, (f"{ref}'s ESR isn't stated ({c['dielectric']}, "
                          f"{c['read_from']}; give esr_ohm in constraints "
                          f"ldo_caps)")
        branches.setdefault(via, []).append(own)
        said.append(f"{ref} {bg.footprints[ref].get('value')} "
                    f"{own * 1e3:.3g} mOhm ({how})")
    total_g = 0.0
    for via, owns in branches.items():
        series = 0.0
        if via:
            series = cr._ohms(bg.footprints[via].get("value"))
            if series is None:
                return None, f"series {via}'s value can't be read"
            said.append(f"series {via} {series:g} ohm")
        g = sum(1 / o for o in owns if o > 0)
        if g == 0 and not series:
            return None, f"a zero ESR on {out}"
        total_g += 1 / (series + (1 / g if g else 0))
    return 1 / total_g, said


def _judge_fb_ripple(bg, cons, rd, ind, row, ripple, where, said, weak,
                     fsw_unverified, rec, viols, not_judged):
    """converter_fb_ripple_low: a constant on-time regulator (limits row
    control: cot) regulates on the ripple at its FB pin, and its datasheet
    asks for at least fb_ripple_min_mv there. With no injection network on
    FB (a cap from FB to a net other than ground: across Rtop, or an RC from
    the switch node), that ripple is dI x the output bank's ESR x
    Rbot/(Rtop+Rbot); below the minimum is an error (#1584 item 3). An
    injection network found is recorded, not judged."""
    if not row or row.get("control") != "cot" \
            or not row.get("fb_ripple_min_mv") or rd["topology"] != "buck":
        return
    need = float(row["fb_ripple_min_mv"])
    ic, out = rd["ic"], rd["out_net"]
    got: dict = {"need_mv": need}
    rec["fb_ripple"] = got

    def skip(why):
        got["not_judged"] = why
        not_judged.append(f"{where}: {why}, so the {need:g} mV of ripple "
                          f"{row['mpn']} needs at FB isn't judged")

    by_ref, ctx = _fb_ctx(bg, cons)
    b = by_ref.get(ic)
    if b is None:
        return skip(f"{ic} isn't on the BOM")
    mpn = b.get("mpn") or b.get("value") or ""
    names = _fb_names(b) or cc.ic_pin_names(bg, ic)
    if not any(names.values()):
        return skip(f"{ic}'s pads carry no pin names in the board file and "
                    f"its part has no verified row for this footprint in "
                    f"reference/part_pinouts.yaml, so its FB pad can't be told")
    pads = cr.fb_pins_unextracted(b, names, mpn)
    div = cr.fb_divider(b, pads, ctx) if pads else None
    if not div or not div.get("out"):
        return skip((div or {}).get("reason")
                    or f"{ic}'s FB has no resistor divider")
    fb = div["fb"]
    got.update(fb=fb, divider=div["how"])
    inj = _injection(bg, fb)
    if inj:
        got["injection"] = inj
        return
    esr, basis = _bank_esr(bg, out, cons.get("ldo_caps") or {})
    if esr is None:
        return skip(basis)
    # the divider's lowest ratio leaves the most ripple at FB: an error holds
    # over the resistors' whole band
    ratio = div["ratio_lo"]
    mv = ripple * esr / ratio * 1e3
    got.update(esr_ohm=checklib.rnd(esr, 6), esr_basis=basis,
               ratio=checklib.rnd(ratio, 4), ripple_mv=checklib.rnd(mv, 4))
    if mv >= need:
        return
    msg = (f"{where}: about {mv:.3g} mV of ripple reaches FB ({fb}), below "
           f"the {need:g} mV {row['mpn']} needs: dI {_fmt(ripple)} x "
           f"{esr * 1e3:.3g} mOhm on {out} ({'; '.join(basis)}) / "
           f"{ratio:.3g} ({div['how']}), and FB has no injection network. "
           f"The part regulates on that ripple; add series R with the "
           f"output cap, a cap across the top resistor, or an RC from the "
           f"switch node")
    sev = "error"
    if weak:
        sev = "warning"
        msg += (f" (a warning, not an error: it rests on "
                f"{' and '.join(weak)} read from the net name only)")
    msg += said
    held = [r for r in (row, fsw_unverified)
            if r and r.get("verified") is not True]
    if held:
        not_judged.append(f"{msg} [unverified: "
                          f"{', '.join(r.get('mpn') or r['match'] for r in held)}]")
        return
    viols.append(checklib.violation(
        SCRIPT, sev, None, None, fb, [ind, ic], msg, SOURCE,
        kind="converter_fb_ripple_low", ripple_mv=checklib.rnd(mv, 4),
        need_mv=need, esr_ohm=checklib.rnd(esr, 6)))
    if rec.get("status") == "checked" and sev == "error":
        rec["status"] = "fail"


def _judge_snubbers(bg, cons, rd, node, ind, op, where, said, weak,
                    fsw_unverified, rec, viols, not_judged):
    """converter_snubber_overpower: an RC snubber's R charges and discharges
    C across the node's whole swing every cycle, so it dissipates
    P = C * V^2 * fsw whatever the load (#1584 item 1). V is the swing: a
    buck's highest input (operating_point vin_max_v, else the stated input),
    a boost's output. Error when P is over the R's rating derated to the
    ambient (constraints ambient_c, else 25 C, said so)."""
    found = snubbers(bg, node, {rd["vin_net"]})
    if not found:
        return
    fsw = rd["fsw_hz"]
    if rd["topology"] == "buck":
        vmax = _num(op, "vin_max_v")
        v = vmax if vmax is not None and vmax > rd["vin_v"] else rd["vin_v"]
        vsay = f"{v:g} V in" + ("" if vmax is not None else
                                " (the stated input: no vin_max_v)")
    else:
        v = rd["vout_v"]
        vsay = f"{v:g} V out (a boost's node swings to its output)"
    amb = (cons or {}).get("ambient_c")
    t_amb = float(amb) if isinstance(amb, (int, float)) else None
    derate = engcalc.resistor_derate(t_amb)
    asay = (f"derated to {t_amb:g} C ambient (x{derate:.2f})"
            if t_amb is not None else "at 25 C: constraints state no ambient_c")
    rows = []
    for r, c, mid, end in found:
        farads = engcalc.part_value(bg.footprints[c].get("value"), "C")
        rating, rsrc = _r_rating(bg, r)
        dnp = [x for x in (r, c) if "dnp" in bg.footprints[x].get("attrs", ())]
        row = {"r": r, "c": c, "to": end, "dnp": dnp}
        rows.append(row)
        if farads is None:
            not_judged.append(f"{where}: snubber {r}+{c} to {end}: {c}'s "
                              f"value can't be read, so its R's power isn't "
                              f"judged")
            continue
        watts = farads * v * v * fsw
        row.update(c_f=farads, swing_v=v, p_w=checklib.rnd(watts, 4))
        if rating is None:
            not_judged.append(f"{where}: snubber {r}+{c} to {end} burns "
                              f"{watts:.3g} W in {r}, whose power rating "
                              f"can't be read (no Power property, wattage in "
                              f"its Value or chip size in its footprint)")
            continue
        allowed = rating * derate
        row.update(rating_w=rating, rating_source=rsrc,
                   allowed_w=checklib.rnd(allowed, 4))
        if watts <= allowed:
            continue
        sev = "error"
        msg = (f"{where}: snubber {r} in series with {c} "
               f"({farads * 1e12:.4g} pF) from {node} to {end} burns "
               f"C*V^2*fsw = {watts:.3g} W in {r} at {vsay}, over its "
               f"{allowed:.3g} W ({rating:g} W from {rsrc}, {asay})"
               + (f"; {' and '.join(dnp)} marked DNP: fitting it would "
                  f"overheat {r}" if dnp else ""))
        if weak:
            sev = "warning"
            msg += (f" (a warning, not an error: it rests on "
                    f"{' and '.join(weak)} read from the net name only)")
        msg += said
        if fsw_unverified:
            not_judged.append(f"{msg} [unverified: "
                              f"{fsw_unverified.get('mpn') or fsw_unverified['match']}]")
            continue
        viols.append(checklib.violation(
            SCRIPT, sev, None, None, node, [r, c, ind], msg, SOURCE,
            kind="converter_snubber_overpower", p_w=checklib.rnd(watts, 4),
            allowed_w=checklib.rnd(allowed, 4), swing_v=v, fsw_hz=fsw))
        if rec.get("status") == "checked" and sev == "error":
            rec["status"] = "fail"
    rec["snubbers"] = rows


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--constraints")
    ap.add_argument("--table", default=str(TABLE),
                    help="the IC limits table (reference/converter_limits.yaml)")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    cons = None
    if args.constraints:
        cons = json.loads(Path(args.constraints).read_text(encoding="utf-8"))
    bg = geom.load_board(pcb)
    viols, records, not_judged = judge(bg, cons, load_table(Path(args.table)))
    return checklib.report(
        SCRIPT, pcb, viols, checked=[{"converters": len(records)}],
        converters=records,
        **({"layout": f"{LAYOUT_NOT_JUDGED}: a pass judges the parts only"}
           if records else {}),
        nothing_to_judge=None if records or not_judged else
        "no inductor on a switch node driven by one switcher IC",
        not_judged=not_judged), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

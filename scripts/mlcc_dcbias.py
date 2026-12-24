#!/usr/bin/env python
"""mlcc_dcbias.py - what a board's ceramic capacitors are worth at their DC.

A 22 uF 0805 on a 5 V rail is about 11 uF; a buck's loop, an LDO's
stability floor and a hold-up time are all set by the derated value. This
lists every capacitor with its DC across it, its effective capacitance
(lib/mlcc.py: the part's own curve from reference/mlcc_dcbias.yaml by MPN,
else the generic class-II curve, typical and low), and each rail's total
nominal against effective.

  one part:  mlcc_dcbias.py --c 22u --package 0805 --rated 25 --vdc 5.2
             [--dielectric X5R] [--mpn GRM21BR61E226] [--temp 85]
  a board:   mlcc_dcbias.py --workspace boards/<b> [--temp 60]
             mlcc_dcbias.py --net x.net [--constraints c.json] [--parts p/]
             [--rail NET=V] [--min-c NET=22u] [--max-c NET=10u]
  verify:    mlcc_dcbias.py --pcb b.kicad_pcb [--netlist b.net] (checks.d)

The DC across a board capacitor comes from the rails sim_board resolves
(constraints.json voltages, power tree, regulator outputs, net names): a cap
between two known rails (ground included) sits at their difference; one on
any other net is listed as unknown.

A rail's floor, the effective capacitance it must keep (#1067), comes from
what the design states, first match wins:
  1. `--min-c NET=F` on the command line (an override);
  2. constraints.json `power[].min_cout` (farads, effective) on that net;
  3. the regulator's own row in reference/pin_requirements.yaml: a
     verified requirement with `effective: true` (its cited quote says
     effective, as TPS7A20's "Effective output capacitance of 0.47 uF
     minimum") between the regulator's output pin and ground; the net that
     pin is on gets the row's `min`. Several regulators on one net: the
     largest. A `bulk: true` row does the same for a supply pin's
     reservoir (TPA3116D2 PVCC, 100 uF or greater, #1567): the charge a
     ceramic standing in for it stores is its derated value, and an
     electrolytic's is its nominal.
A rail's ceiling, the effective capacitance it must not pass (gap 10: an
LDO past its maximum output C can ring or start slowly), comes the same way:
  1. `--max-c NET=F`;
  2. constraints.json `power[].max_cout` (farads, effective) on that net;
  3. a verified pin_requirements row with `effective: true` and a `max`
     from the regulator's output pin to ground (LP5907 "0.7 uF to 10 uF",
     TPS7A20 "200 uF maximum"). A row without `effective` may state a
     part's range, not the rail's, and is not judged here. Several
     regulators on one net: the smallest.
The ceiling counts the rail's capacitors and those reached from it through
a ferrite bead (FB/E/FL ref), an inductor not on a switcher's SW node (a
bead, RF choke or LC post-filter) or a resistor of 1 ohm or less, followed
on. The walk stops at another regulator's output, at the input of the
regulator driving the rail (a 0R bypass of it), at a SW node and at a net
whose known DC differs. A far capacitor whose own DC is unknown is derated
at the rail's; with the rail's own DC unknown, a nominal total over the
ceiling is a warning (the effective total is not judged).
A rail a regulator feeds (an LDO's OUT/VOUT/VO pin, or a switcher's
inductor off its SW/LX/PH pin) with capacitors on it and no floor from any
of these goes under `not_judged`: it is not a pass.

Findings:
  rail_c_below_min  error when the rail's typical effective capacitance is
                    under its floor, warning when only the low curve is
  cap_dc_bias_low   per part. On a rail under its floor: warning for each
                    part keeping (low curve) less than floor / the rail's
                    nominal total, the fraction every part must keep for
                    the rail to hold it, so the floor's own citation sets
                    the line and names the parts to change.
                    Anywhere else: info under the generic 50 % screen
                    (lib/mlcc.py's curve is a +-25 % screen, not a
                    datasheet limit, so it never warns on its own).
  rail_c_above_max  error when the rail's typical effective capacitance
                    (joined nets included) is over its ceiling, warning
                    when only its nominal is
  pin_cap_dc_bias_low  warning when a verified part's pin_requirements
                    row asks a plain capacitor value from a pin to ground
                    (LM5017 VCC 1 uF, no `effective`) and the capacitors
                    there keep, summed on the low curve at their DC, under
                    70 % of it (#1610). A nominal short is pin_part_missing's.
  cap_overvoltage   error: DC over the rating.
Exit 0 pass / 1 violations / 2 error.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import checklib  # noqa: E402
import engcalc  # noqa: E402
import mlcc  # noqa: E402
import sim_board  # noqa: E402

SCRIPT = "mlcc_dcbias"
# the info screen only: a part under half its nominal is worth a look, not
# a fault (no datasheet sets it; the warning line is the rail's margin)
LOW_FRACTION = 0.5
PIN_REQUIREMENTS = SCRIPTS.parent / "reference" / "pin_requirements.yaml"
# a pin's capacitor given as a plain datasheet value (LM5017 VCC "1 uF"): a
# part keeping less than this of it at its DC, on the low curve, is no
# longer the part the datasheet asked for (#1610)
PIN_KEEP = 0.7
OUT_FNS = {"OUT", "VOUT", "VO"}
SW_FNS = {"SW", "LX", "PH", "SW1", "SW2", "LX1", "LX2"}
GND_PINS = re.compile(r"^(P|A|D)?GND\d*$|^VSS$|^EP$|^PAD$")


def _vio(kind, sev, refs, net, msg, **extra):
    return checklib.violation(SCRIPT, sev, None, None, net, refs, msg,
                              SCRIPT, kind=kind, **extra)


def _f(x: float) -> str:
    return sim_board._f(x, "F")


def part_text(part: dict | None) -> str:
    if not part:
        return ""
    return " ".join([part.get("description") or ""] +
                    list((part.get("attrs") or {}).values()))


def board_caps(board: dict, parts: dict, rails: dict, temp_c: float,
               table: list[dict]) -> list[dict]:
    grounds = {n for n in board["nets"] if sim_board.check_ratings.is_ground(n)}
    out = []
    for ref in sorted(board["comps"], key=sim_board._natural):
        c = board["comps"][ref]
        if c["kind"] != "C" or len(c["pins"]) != 2:
            continue
        nets = sorted({p["net"] for p in c["pins"].values()})
        if len(nets) != 2:
            continue
        part = parts.get(ref)
        cval = engcalc.parse_value(c["value"]) or engcalc.parse_value(
            sim_board.attr(part, r"^Capacit") or "")
        if cval is None:
            continue
        volts = [0.0 if n in grounds else rails[n][0] if n in rails else None
                 for n in nets]
        rated, _src = sim_board.cap_rating(c, part)
        row = {"ref": ref, "nets": nets, "value": c["value"],
               "footprint": c["footprint"], "rated_v": rated}
        if None in volts:
            row.update(vdc=None, c_nom=cval)
            out.append(row)
            continue
        vdc = abs(volts[0] - volts[1])
        r = mlcc.c_eff(cval, vdc, footprint=c["footprint"], value=c["value"],
                       text=part_text(part), mpn=(part or {}).get("mpn", ""),
                       rated_v=rated, temp_c=temp_c, table=table)
        row.update(r)
        row["rail"] = next((n for n in nets if n not in grounds), None) \
            if any(n in grounds for n in nets) else None
        out.append(row)
    return out


def load_pin_requirements(path: Path = PIN_REQUIREMENTS) -> list[dict]:
    import yaml  # noqa: PLC0415
    try:
        doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise checklib.CheckError(f"pin requirements {path}: {exc}") from exc
    return doc.get("parts") or []


def _pin_fns(pin: dict, aliases: dict) -> set[str]:
    return {aliases.get(f, f) for f in pin["fn"]}


def regulator_floors(board: dict, parts: dict, reqs: list[dict]
                     ) -> dict[str, dict]:
    """{net: {min_c, source, refs}} from pin_requirements rows: a verified
    part's `effective: true` capacitor requirement from an output pin to
    ground, or its `bulk: true` one from a supply pin (a class-D amp's
    PVCC reservoir, #1567). A row with neither states a nominal part (the
    pin_part_missing rule's business), never a derated floor."""
    out: dict[str, dict] = {}
    for c in sorted(board["comps"].values(), key=lambda c: c["ref"]):
        if c["kind"] != "U":
            continue
        names = [c["value"], (parts.get(c["ref"]) or {}).get("mpn") or ""]
        for row in reqs:
            if not row.get("verified") or not any(
                    n and re.search(row.get("match") or "^$", n, re.I)
                    for n in names):
                continue
            aliases = {k.upper(): v.upper()
                       for k, v in (row.get("aliases") or {}).items()}
            for req in row.get("requires") or []:
                if not (req.get("effective") or req.get("bulk")) or \
                        req.get("min") is None or \
                        "C" not in (req.get("kinds") or []) or \
                        not GND_PINS.match(str(req.get("to", "")).upper()):
                    continue
                pin = str(req.get("pin", "")).upper()
                for p in c["pins"].values():
                    if pin not in _pin_fns(p, aliases):
                        continue
                    if sim_board.check_ratings.is_ground(p["net"]):
                        continue
                    floor = float(req["min"])
                    cur = out.get(p["net"])
                    if cur is None or floor > cur["min_c"]:
                        out[p["net"]] = {
                            "min_c": floor, "refs": [c["ref"]],
                            "source": f"{c['ref']} {row.get('mpn')} "
                                      f"{req.get('id')}: "
                                      f"{req.get('source', '')}".strip()}
    return out


def pin_cap_rows(board: dict, parts: dict, reqs: list[dict]
                 ) -> dict[str, dict]:
    """{net: {nominal, ground, refs, source}} from pin_requirements rows a
    verified part matches whose capacitor requirement is a plain value (no
    `effective`, no `bulk`): `value`, or `min` without either, from `pin`
    to a pin of the same part on a ground net (RTN, PGND, ...). The pin's
    net, not a rail floor: those rows are regulator_floors' (#1610)."""
    out: dict[str, dict] = {}
    is_ground = sim_board.check_ratings.is_ground
    for c in sorted(board["comps"].values(), key=lambda c: c["ref"]):
        if c["kind"] != "U":
            continue
        names = [c["value"], (parts.get(c["ref"]) or {}).get("mpn") or ""]
        for row in reqs:
            if not row.get("verified") or not any(
                    n and re.search(row.get("match") or "^$", n, re.I)
                    for n in names):
                continue
            aliases = {k.upper(): v.upper()
                       for k, v in (row.get("aliases") or {}).items()}
            for req in row.get("requires") or []:
                if req.get("effective") or req.get("bulk") or \
                        "C" not in (req.get("kinds") or []):
                    continue
                raw = req.get("value") if req.get("value") is not None \
                    else req.get("min")
                nominal = engcalc.parse_value(str(raw)) \
                    if raw is not None else None
                if not nominal:
                    continue
                pin = str(req.get("pin", "")).upper()
                to = str(req.get("to", "")).upper()
                grounds = {p["net"] for p in c["pins"].values()
                           if to in _pin_fns(p, aliases)
                           and is_ground(p["net"])}
                if not grounds:
                    continue
                for p in c["pins"].values():
                    if pin not in _pin_fns(p, aliases) or \
                            is_ground(p["net"]):
                        continue
                    cur = out.get(p["net"])
                    if cur is None or nominal > cur["nominal"]:
                        out[p["net"]] = {
                            "nominal": nominal, "grounds": sorted(grounds),
                            "refs": [c["ref"]],
                            "source": f"{c['ref']} {row.get('mpn')} "
                                      f"{req.get('id')}: "
                                      f"{req.get('source', '')}".strip()}
    return out


def pin_cap_findings(caps: list[dict], rows: dict[str, dict],
                     floors: dict, skipped: list) -> list[dict]:
    """pin_cap_dc_bias_low: the capacitors straight from the pin's net to
    its ground keep, summed on the low curve at their DC, under PIN_KEEP of
    the row's value while their nominal sum reaches it (a nominal short is
    pin_part_missing's). A net with a floor is judged as a rail instead;
    a pin whose DC is unknown goes under not_judged."""
    vios = []
    for net, row in sorted(rows.items()):
        if net in floors:
            continue
        on = [r for r in caps if net in r["nets"]
              and set(r["nets"]) - {net} <= set(row["grounds"])]
        if not on:
            continue
        need = PIN_KEEP * row["nominal"]
        if sum(r["c_nom"] for r in on) < need:
            continue
        if any(r.get("vdc") is None for r in on):
            skipped.append(
                f"{net}: {row['source']} asks for {_f(row['nominal'])}, but "
                f"its DC is unknown so {', '.join(r['ref'] for r in on)} "
                "cannot be derated (name it: --rail NET=V or constraints "
                "voltages[])")
            continue
        low = sum(r["c_eff_low"] for r in on)
        if low >= need:
            continue
        losing = [r for r in on if r.get("kind") == "class2"] or on
        vios.append(_vio(
            "pin_cap_dc_bias_low", "warning",
            [r["ref"] for r in losing] + row["refs"], net,
            "; ".join(_part_line(r) for r in losing)
            + f"; {net} keeps {_f(low)} low against the "
            f"{_f(row['nominal'])} the datasheet asks ({row['source']}), "
            f"under {PIN_KEEP:.0%} of it: pick a larger package, a higher "
            "rating or X7R",
            nominal_c=row["nominal"], need_c=checklib.rnd(need, 12),
            c_nom=sum(r["c_nom"] for r in on),
            c_eff=sum(r["c_eff"] for r in on), c_eff_low=low,
            vdc=max(r["vdc"] for r in on), req_source=row["source"]))
    return vios


def floors_for(board: dict, parts: dict, cons: dict | None,
               overrides: dict[str, float], reqs: list[dict]
               ) -> dict[str, dict]:
    """{net: {min_c, source, refs}}: --min-c, then constraints
    power[].min_cout, then the regulator rows."""
    out: dict[str, dict] = {}
    for net, v in overrides.items():
        out[net] = {"min_c": v, "source": "--min-c", "refs": []}
    for e in (cons or {}).get("power") or []:
        v = e.get("min_cout")
        if e.get("net") and isinstance(v, (int, float)) and \
                not isinstance(v, bool) and e["net"] not in out:
            out[e["net"]] = {"min_c": float(v), "refs": [],
                             "source": "constraints power[].min_cout"}
    for net, f in regulator_floors(board, parts, reqs).items():
        out.setdefault(net, f)
    return out


def regulator_ceilings(board: dict, parts: dict, reqs: list[dict]
                       ) -> dict[str, dict]:
    """{net: {max_c, source, refs}} from verified pin_requirements rows: an
    `effective: true` capacitor requirement with a `max`, from an output pin
    to ground. Smallest wins on a net."""
    out: dict[str, dict] = {}
    for c in sorted(board["comps"].values(), key=lambda c: c["ref"]):
        if c["kind"] != "U":
            continue
        names = [c["value"], (parts.get(c["ref"]) or {}).get("mpn") or ""]
        for row in reqs:
            if not row.get("verified") or not any(
                    n and re.search(row.get("match") or "^$", n, re.I)
                    for n in names):
                continue
            aliases = {k.upper(): v.upper()
                       for k, v in (row.get("aliases") or {}).items()}
            for req in row.get("requires") or []:
                if not req.get("effective") or req.get("max") is None or \
                        "C" not in (req.get("kinds") or []) or \
                        not GND_PINS.match(str(req.get("to", "")).upper()):
                    continue
                pin = str(req.get("pin", "")).upper()
                for p in c["pins"].values():
                    if pin not in _pin_fns(p, aliases) or \
                            sim_board.check_ratings.is_ground(p["net"]):
                        continue
                    ceil = float(req["max"])
                    cur = out.get(p["net"])
                    if cur is None or ceil < cur["max_c"]:
                        out[p["net"]] = {
                            "max_c": ceil, "refs": [c["ref"]],
                            "source": f"{c['ref']} {row.get('mpn')} "
                                      f"{req.get('id')}: "
                                      f"{req.get('source', '')}".strip()}
    return out


def ceilings_for(board: dict, parts: dict, cons: dict | None,
                 overrides: dict[str, float], reqs: list[dict]
                 ) -> dict[str, dict]:
    """{net: {max_c, source, refs}}: --max-c, then constraints
    power[].max_cout, then the regulator rows."""
    out: dict[str, dict] = {}
    for net, v in overrides.items():
        out[net] = {"max_c": v, "source": "--max-c", "refs": []}
    for e in (cons or {}).get("power") or []:
        v = e.get("max_cout")
        if e.get("net") and isinstance(v, (int, float)) and \
                not isinstance(v, bool) and e["net"] not in out:
            out[e["net"]] = {"max_c": float(v), "refs": [],
                             "source": "constraints power[].max_cout"}
    for net, f in regulator_ceilings(board, parts, reqs).items():
        out.setdefault(net, f)
    return out


IN_FNS = {"IN", "VIN", "VI", "PVIN", "AVIN"}
LINK_KINDS = {"FB", "E", "FL"}


def _sw_nets(board: dict) -> set[str]:
    return {p["net"] for c in board["comps"].values() if c["kind"] == "U"
            for p in c["pins"].values() if set(p["fn"]) & SW_FNS}


def _is_link(c: dict, sw: set[str]) -> bool:
    """A DC short a rail's capacitance reaches across: a ferrite bead
    (FB/E/FL ref), any inductor not on a switcher's SW node (a bead, an RF
    choke or an LC post-filter; a buck's power inductor touches SW), or a
    resistor of 1 ohm or less."""
    if c["kind"] in LINK_KINDS:
        return True
    if c["kind"] == "L":
        return not any(p["net"] in sw for p in c["pins"].values())
    if c["kind"] == "R":
        v = engcalc.parse_value(c["value"] or "")
        return v is not None and v <= 1.0
    return False


def _walk_stops(board: dict, net: str, rails: dict) -> set[str]:
    """Nets the walk from `net` does not enter: another regulator's output,
    any other pin net of the regulator that drives `net` (its input: a 0R
    bypass of it), a SW
    node, and a net whose known DC differs from `net`'s by over 0.1 V."""
    own = set(regulator_fed(board).get(net, []))
    stops = set(_sw_nets(board))
    for c in board["comps"].values():
        if c["kind"] != "U":
            continue
        for p in c["pins"].values():
            fns = set(p["fn"])
            if fns & OUT_FNS and c["ref"] not in own:
                stops.add(p["net"])
            # every other pin of the driving regulator (IN, VCC, VBAT, EN
            # tied to IN ...): a 0R from there bypasses it
            if c["ref"] in own and not fns & OUT_FNS and \
                    not sim_board.check_ratings.is_ground(p["net"]):
                stops.add(p["net"])
    if net in rails:
        stops |= {n for n, (v, _s) in rails.items()
                  if abs(v - rails[net][0]) > 0.1}
    stops.discard(net)
    return stops


def joined_nets(board: dict, parts: dict, net: str,
                rails: dict | None = None) -> dict[str, list[str]]:
    """{far net: [link refs on the way]} for nets reached from `net` through
    links (_is_link), followed on; grounds and _walk_stops nets excluded."""
    sw = _sw_nets(board)
    stops = _walk_stops(board, net, rails or {})
    links: dict[str, list[tuple[str, str]]] = {}
    for c in board["comps"].values():
        nets = sorted({p["net"] for p in c["pins"].values()})
        if len(c["pins"]) != 2 or len(nets) != 2 or not _is_link(c, sw):
            continue
        a, b = nets
        links.setdefault(a, []).append((b, c["ref"]))
        links.setdefault(b, []).append((a, c["ref"]))
    seen: dict[str, list[str]] = {net: []}
    todo = [net]
    while todo:
        n = todo.pop()
        for m, ref in sorted(links.get(n, [])):
            if m in seen or m in stops or \
                    sim_board.check_ratings.is_ground(m):
                continue
            seen[m] = seen[n] + [ref]
            todo.append(m)
    del seen[net]
    return seen


def ceiling_totals(board: dict, parts: dict, caps: list[dict],
                   ceilings: dict[str, dict], rails: dict, temp_c: float,
                   table: list[dict]) -> dict[str, dict]:
    """{net: {c_nom, c_eff, c_eff_low, refs, via}} for each ceiling net: its
    own capacitors to ground with those on joined nets; a far capacitor with
    no known DC is derated at the rail's (a bead or 0R drops ~nothing)."""
    grounds = {n for n in board["nets"]
               if sim_board.check_ratings.is_ground(n)}
    out: dict[str, dict] = {}
    for net in ceilings:
        far = joined_nets(board, parts, net, rails)
        t = {"c_nom": 0.0, "c_eff": 0.0, "c_eff_low": 0.0, "refs": [],
             "via": {}, "dc_unknown": []}
        for r in caps:
            nets = r.get("nets") or []
            hot = [n for n in nets if n not in grounds]
            if len(hot) != 1 or len(nets) != 2 or \
                    (hot[0] != net and hot[0] not in far):
                continue
            if r.get("vdc") is None:
                if net not in rails:
                    t["c_nom"] += r["c_nom"]
                    t["refs"].append(r["ref"])
                    t["dc_unknown"].append(r["ref"])
                    if hot[0] != net:
                        t["via"][r["ref"]] = far[hot[0]]
                    continue
                c = board["comps"][r["ref"]]
                part = parts.get(r["ref"])
                r = dict(r, **mlcc.c_eff(
                    r["c_nom"], rails[net][0], footprint=c["footprint"],
                    value=c["value"], text=part_text(part),
                    mpn=(part or {}).get("mpn", ""), rated_v=r.get("rated_v"),
                    temp_c=temp_c, table=table))
            t["c_nom"] += r["c_nom"]
            t["c_eff"] += r["c_eff"]
            t["c_eff_low"] += r["c_eff_low"]
            t["refs"].append(r["ref"])
            if hot[0] != net:
                t["via"][r["ref"]] = far[hot[0]]
        if t["refs"]:
            out[net] = t
    return out


def ceiling_findings(totals: dict[str, dict], ceilings: dict[str, dict]
                     ) -> list[dict]:
    """rail_c_above_max: error when the effective total is over the ceiling
    by more than 0.1% (curve rounding), warning when only the nominal is
    (near 0 V bias, or no known DC)."""
    vios = []
    for net, cl in sorted(ceilings.items()):
        t = totals.get(net)
        if t is None or t["c_nom"] <= cl["max_c"]:
            continue
        unknown = t.get("dc_unknown") or []
        # at the ceiling to 0.1% (curve rounding) is not over it
        sev = "error" if not unknown and t["c_eff"] > cl["max_c"] * 1.001 \
            else "warning"
        via = "; ".join(f"{r} via {'+'.join(v)}"
                        for r, v in sorted(t["via"].items()))
        if unknown:
            body = (f"{net}: {_f(t['c_nom'])} nominal, over a "
                    f"{_f(cl['max_c'])} effective ceiling ({cl['source']}); "
                    f"no known DC for {', '.join(unknown)}, so the effective "
                    "total is not judged (give the rail with --rail or "
                    "constraints)")
        else:
            over = t["c_eff"] / cl["max_c"] - 1
            body = (f"{net}: {_f(t['c_nom'])} nominal is {_f(t['c_eff'])} "
                    f"typical / {_f(t['c_eff_low'])} low at its DC, over a "
                    f"{_f(cl['max_c'])} effective ceiling ({cl['source']})"
                    + (f", {over:.2%} over at the typical curve"
                       if sev == "error" else ""))
        vios.append(_vio(
            "rail_c_above_max", sev, t["refs"] + cl["refs"], net,
            body + (f"; counted across links: {via}" if via else "")
            + ("" if sev == "error" or unknown else
               "; at it to 0.1% at the typical curve, over it near 0 V bias"
               if t["c_eff"] > cl["max_c"] else
               "; under it at the typical curve, over it near 0 V bias"),
            max_c=cl["max_c"], ceiling_source=cl["source"],
            via=t["via"], dc_unknown=unknown,
            **{k: checklib.rnd(t[k], 9)
               for k in ("c_nom", "c_eff", "c_eff_low")}))
    return vios


def regulator_fed(board: dict) -> dict[str, list[str]]:
    """{net: [regulator refs]}: nets on an IC's OUT/VOUT/VO pin, and the far
    end of an inductor from an IC's SW/LX/PH pin."""
    out: dict[str, set[str]] = {}
    sw_nets: dict[str, set[str]] = {}
    for c in board["comps"].values():
        if c["kind"] != "U":
            continue
        for p in c["pins"].values():
            fns = set(p["fn"])
            if fns & OUT_FNS:
                out.setdefault(p["net"], set()).add(c["ref"])
            if fns & SW_FNS:
                sw_nets.setdefault(p["net"], set()).add(c["ref"])
    for c in board["comps"].values():
        if c["kind"] != "L" or len(c["pins"]) != 2:
            continue
        nets = [p["net"] for p in c["pins"].values()]
        for a, b in (nets, nets[::-1]):
            if a in sw_nets and b not in sw_nets:
                out.setdefault(b, set()).update(sw_nets[a])
    return {n: sorted(r) for n, r in out.items()
            if not sim_board.check_ratings.is_ground(n)}


def _part_line(r: dict) -> str:
    return (f"{r['ref']} ({r['value']}, {r['package'] or '?'} "
            f"{r['dielectric']}{' assumed' if r['dielectric_assumed'] else ''}"
            f") at {r['vdc']:.3g} V keeps about {r['fraction']:.0%}: "
            f"{_f(r['c_eff'])} typical, {_f(r['c_eff_low'])} low "
            f"({r['curve']} curve)")


def findings(caps: list[dict], floors: dict[str, dict] | dict[str, float],
             skipped: list | None = None) -> tuple[list, dict]:
    floors = {n: (f if isinstance(f, dict) else
                  {"min_c": float(f), "source": "--min-c", "refs": []})
              for n, f in floors.items()}
    vios = []
    totals: dict[str, dict] = {}
    for r in caps:
        if r.get("vdc") is None:
            continue
        if r.get("rated_v") and r["vdc"] > r["rated_v"]:
            vios.append(_vio(
                "cap_overvoltage", "error", [r["ref"]], r["nets"][0],
                f"{r['ref']} sees {r['vdc']:.3g} V DC over its "
                f"{r['rated_v']:g} V rating", vdc=r["vdc"],
                rating_v=r["rated_v"]))
        if r.get("rail"):
            t = totals.setdefault(r["rail"], {"c_nom": 0.0, "c_eff": 0.0,
                                              "c_eff_low": 0.0, "refs": []})
            t["c_nom"] += r["c_nom"]
            t["c_eff"] += r["c_eff"]
            t["c_eff_low"] += r["c_eff_low"]
            t["refs"].append(r["ref"])
    for r in caps:
        if r.get("vdc") is None or r["kind"] != "class2":
            continue
        fl = floors.get(r.get("rail"))
        t = totals.get(r.get("rail"))
        need = fl["min_c"] / t["c_nom"] if fl and t and t["c_nom"] else None
        common = dict(c_nom=r["c_nom"], c_eff=r["c_eff"],
                      c_eff_low=r["c_eff_low"], vdc=r["vdc"])
        keeps_low = r["c_eff_low"] / r["c_nom"] if r["c_nom"] else 1.0
        if need is not None and keeps_low < need and \
                t["c_eff_low"] < fl["min_c"]:
            vios.append(_vio(
                "cap_dc_bias_low", "warning", [r["ref"]], r["nets"][0],
                _part_line(r) + f"; {r['rail']} holds its {_f(fl['min_c'])} "
                f"floor ({fl['source']}) "
                + (f"only if every part keeps {need:.0%} of its "
                   f"{_f(t['c_nom'])} nominal" if need < 1 else
                   f"only with more than its {_f(t['c_nom'])} nominal"),
                need_fraction=checklib.rnd(need, 4), floor_source=fl["source"],
                **common))
        elif r["fraction"] < LOW_FRACTION:
            vios.append(_vio(
                "cap_dc_bias_low", "info", [r["ref"]], r["nets"][0],
                _part_line(r) + " (generic 50 % screen, no floor judged "
                "here)", **common))
    for net, fl in sorted(floors.items()):
        floor = fl["min_c"]
        t = totals.get(net)
        if t is None:
            on_net = sorted(r["ref"] for r in caps if net in r.get("nets", ())
                            and r.get("vdc") is None)
            if on_net and skipped is not None:
                skipped.append(
                    f"{net}: {fl['source']} asks for {_f(floor)} effective, "
                    f"but its DC is unknown so {', '.join(on_net)} cannot be "
                    "derated (name the rail voltage: --rail NET=V or "
                    "constraints power[])")
                continue
            vios.append(_vio(
                "rail_c_below_min", "error", fl["refs"], net,
                f"{net} has no capacitor to ground with a known DC; "
                f"{fl['source']} asks for {_f(floor)}", min_c=floor,
                floor_source=fl["source"]))
            continue
        if t["c_eff_low"] < floor:
            sev = "error" if t["c_eff"] < floor else "warning"
            vios.append(_vio(
                "rail_c_below_min", sev, t["refs"] + fl["refs"], net,
                f"{net}: {_f(t['c_nom'])} nominal is {_f(t['c_eff'])} "
                f"typical / {_f(t['c_eff_low'])} low at its DC, against a "
                f"{_f(floor)} effective floor ({fl['source']})",
                min_c=floor, floor_source=fl["source"], **{
                    k: t[k] for k in ("c_nom", "c_eff", "c_eff_low")}))
    return vios, totals


def judge(a) -> dict:
    table = mlcc.load_table()
    if a.c:
        c = engcalc.parse_value(a.c)
        if c is None:
            raise checklib.CheckError(f"--c {a.c!r} does not read as a value")
        fp = f"C_{a.package}" if a.package else ""
        r = mlcc.c_eff(c, a.vdc, footprint=fp, value=a.c,
                       text=a.dielectric or "", mpn=a.mpn or "",
                       rated_v=a.rated, temp_c=a.temp, table=table)
        return checklib.report(SCRIPT, "cli", [], part=r)
    a.rail = a.rail or []
    if a.netlist and not a.net:
        a.net = a.netlist
    if a.pcb and not a.net and not a.workspace:
        pcb = Path(a.pcb)
        beside = pcb.with_suffix(".net")
        if not beside.is_file():
            nets = sorted(pcb.parent.glob("*.net"))
            beside = nets[0] if len(nets) == 1 else beside
        if not beside.is_file():
            return checklib.report(
                SCRIPT, pcb, [], nothing_to_judge="no netlist beside "
                f"{pcb.name}: export it (kicad-cli sch export netlist)")
        a.net = str(beside)
    inp = sim_board.resolve_inputs(a)
    board = sim_board.load_board(inp["net"])
    unmatched: list[dict] = []
    parts = sim_board.load_parts(inp["parts"], board, unmatched)
    cons = checklib.load_json(inp["constraints"], "constraints") \
        if inp["constraints"] else None
    rails = sim_board.resolve_rails(board, parts, cons, inp["power_tree"],
                                    sim_board._pairs(a.rail, "--rail"))
    caps = board_caps(board, parts, rails, a.temp, table)
    min_c: dict[str, float] = {}
    for item in a.min_c:
        net, _, v = item.partition("=")
        fv = engcalc.parse_value(v)
        if not net or fv is None:
            raise checklib.CheckError(f"--min-c {item!r}: want NET=value")
        min_c[net] = fv
    floors = floors_for(board, parts, cons, min_c,
                        load_pin_requirements(Path(a.pin_requirements)))
    max_c: dict[str, float] = {}
    for item in a.max_c:
        net, _, v = item.partition("=")
        fv = engcalc.parse_value(v)
        if not net or fv is None:
            raise checklib.CheckError(f"--max-c {item!r}: want NET=value")
        max_c[net] = fv
    ceilings = ceilings_for(board, parts, cons, max_c,
                            load_pin_requirements(Path(a.pin_requirements)))
    skipped: list[str] = []
    vios, totals = findings(caps, floors, skipped)
    vios += pin_cap_findings(
        caps, pin_cap_rows(board, parts,
                           load_pin_requirements(Path(a.pin_requirements))),
        floors, skipped)
    ctot = ceiling_totals(board, parts, caps, ceilings, rails, a.temp, table)
    vios += ceiling_findings(ctot, ceilings)
    fed = regulator_fed(board)
    not_judged = skipped + [f"{net}: fed by {', '.join(refs)}, no effective-"
                  "capacitance floor stated (constraints power[].min_cout or "
                  "the regulator's pin_requirements row)"
                  for net, refs in sorted(fed.items())
                  if net in totals and net not in floors]
    unknown = [r["ref"] for r in caps if r.get("vdc") is None]
    assumed = sorted(r["ref"] for r in caps if r.get("dielectric_assumed")
                     and r.get("kind") == "class2" and r.get("fraction", 1)
                     < 0.8)
    return checklib.report(
        SCRIPT, inp["net"], vios, temp_c=a.temp,
        rails={n: {"volts": v, "source": s} for n, (v, s) in
               sorted(rails.items())},
        rail_totals={n: {k: (checklib.rnd(x, 9) if isinstance(x, float)
                             else x) for k, x in t.items()}
                     for n, t in sorted(totals.items())},
        floors={n: {"min_c": f["min_c"], "source": f["source"]}
                for n, f in sorted(floors.items())},
        ceilings={n: {"max_c": f["max_c"], "source": f["source"],
                      **({k: (checklib.rnd(x, 9) if isinstance(x, float)
                              else x) for k, x in ctot[n].items()}
                         if n in ctot else {})}
                  for n, f in sorted(ceilings.items())},
        not_judged=not_judged,
        nothing_to_judge=None if totals else
        "no capacitor to ground on a rail with a known DC",
        capacitors=caps, dc_unknown=unknown,
        known_unknowns=[{"ref": r, "what": "dielectric",
                         "why": "not named in value or parts.json: X5R "
                                "assumed for >= 1 uF"} for r in assumed]
        + [{"ref": "", "what": f"parts.json row {u['mpn']}", "why": u["why"]}
           for u in unmatched])


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--c", help="one part: nominal capacitance (22u)")
    ap.add_argument("--package", help="one part: 0402/0603/0805/1206...")
    ap.add_argument("--rated", type=float, help="rated volts")
    ap.add_argument("--vdc", type=float, default=0.0)
    ap.add_argument("--dielectric", help="X5R/X7R/... (one part)")
    ap.add_argument("--mpn")
    ap.add_argument("--temp", type=float, default=25.0,
                    help="part temperature, C (default 25)")
    ap.add_argument("--workspace")
    ap.add_argument("--net")
    ap.add_argument("--netlist", help="alias of --net (checks.d)")
    ap.add_argument("--pcb", help="the board; its netlist beside it is read "
                    "when no --net/--netlist is given")
    ap.add_argument("--pin-requirements", default=str(PIN_REQUIREMENTS))
    ap.add_argument("--constraints")
    ap.add_argument("--parts")
    ap.add_argument("--power-tree")
    ap.add_argument("--rail", action="append", default=[])
    ap.add_argument("--min-c", action="append", default=[],
                    help="NET=value: a rail's effective-capacitance floor")
    ap.add_argument("--max-c", action="append", default=[],
                    help="NET=value: a rail's effective-capacitance ceiling")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    if not (a.c or a.workspace or a.net or a.netlist or a.pcb):
        ap.error("give --c (one part) or --workspace/--net/--pcb (a board)")
    return a


def run(argv: list[str] | None = None) -> tuple[dict, str | None]:
    """checks.d contract: (payload, out)."""
    a = parse(argv)
    return judge(a), a.out


def main(argv: list[str] | None = None) -> int:
    checklib.utf8_stdout()
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

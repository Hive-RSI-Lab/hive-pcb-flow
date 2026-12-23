"""Crystal load and gate-driver voltage checks for sim_board (#1642).

 - crystal_load_mismatch: the load capacitance a crystal's two caps give it,
   C1*C2/(C1+C2) plus the board's and the chip's stray, is more than 10%
   off the load it is cut for. The stray is assumed: an error when no stray
   from 2 to 5 pF brings the load inside 10%, a warning when only the
   4 pF nominal is outside.
 - gate_driver_vgs_over: a gate driver's output swings to its own supply
   (a high side to its bootstrap supply), and that puts more across a FET's
   gate and source than the FET is rated for. Error over the rating,
   warning above 85% of it.

Both read the netlist alone (no operating point): `ctx` is what
sim_board.limits_context() builds.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[1]
for _p in (_SCRIPTS, _SCRIPTS / "lib"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import check_ratings  # noqa: E402
import engcalc  # noqa: E402

# ---------------------------------------------------------------- crystal

CL_TOL = 0.10
STRAY_LO_PF, STRAY_HI_PF = 2.0, 5.0
_PF_RE = re.compile(r"(\d+(?:\.\d+)?)\s*pF", re.I)
_CL_NAME_RE = re.compile(r"load.?cap|^C_?L$", re.I)


def _rows(ext):
    """Every {param/name, value} row anywhere in an extraction."""
    todo = [ext]
    while todo:
        x = todo.pop()
        if isinstance(x, dict):
            if x.get("value") is not None and \
                    isinstance(x.get("param") or x.get("name"), str):
                yield x
            todo += list(x.values())
        elif isinstance(x, list):
            todo += x


def rated_load_pf(part, value, ext) -> tuple[float, str] | None:
    """(rated load in pF, where it was read)."""
    for name, v in ((part or {}).get("attrs") or {}).items():
        m = _PF_RE.search(str(v)) if _CL_NAME_RE.search(name) else None
        if m and float(m.group(1)) > 0:
            return float(m.group(1)), f"parts.json {name}"
    for r in _rows(ext):
        if not _CL_NAME_RE.search(r.get("param") or r.get("name")):
            continue
        m = _PF_RE.search(f"{r['value']} {r.get('unit') or ''}")
        if m and float(m.group(1)) > 0:
            return float(m.group(1)), "its extraction"
    m = _PF_RE.search(value or "")
    if m and float(m.group(1)) > 0:
        return float(m.group(1)), "its value"
    return None


def crystal_load(ctx) -> None:
    for x in ctx.facts.get("crystals") or []:
        ref = x["ref"]
        got = rated_load_pf(ctx.parts.get(ref), x["value"], ctx.ext(ref))
        if got is None:
            ctx.unknowns.append({
                "ref": ref, "what": "crystal load capacitance",
                "why": "no rated load in parts.json, its extraction or its "
                       "value: the load caps are not judged"})
            continue
        cl, src = got
        x["rated_cl_pf"] = cl
        c1, c2 = x["c1_pf"], x["c2_pf"]
        series = c1 * c2 / (c1 + c2)
        lo, hi = series + STRAY_LO_PF, series + STRAY_HI_PF
        eps = 1e-9
        if hi < cl * (1 - CL_TOL) - eps or lo > cl * (1 + CL_TOL) + eps:
            sev = "error"
        elif abs(x["cl_pf"] - cl) > cl * CL_TOL + 0.005:
            sev = "warning"
        else:
            continue
        # equal caps that give the rated load at the assumed stray
        fit = 2 * (cl - x["stray_pf_assumed"])
        fix = (f"two {fit:.3g} pF caps give {cl:g} pF" if fit > 0 else
               "the stray alone is already over its rated load: fit no caps "
               "or a crystal cut for more")
        ctx.vio("crystal_load_mismatch", sev, [ref], None,
                f"{ref} is cut for a {cl:g} pF load ({src}) and its caps "
                f"({c1:.3g} pF and {c2:.3g} pF) give it "
                f"{x['cl_pf']:.3g} pF with {x['stray_pf_assumed']:g} pF of "
                f"stray, {100 * (x['cl_pf'] / cl - 1):+.0f}%: it runs "
                f"{'fast' if x['cl_pf'] < cl else 'slow'}"
                f"{'' if x['cl_pf'] < cl else ' and may not start'}; {fix}",
                rated_cl_pf=cl, cl_pf=x["cl_pf"],
                cl_range_pf=[round(lo, 2), round(hi, 2)])


# ------------------------------------------------------------ gate drivers

VGS_WARN = 0.85
MAX_HOPS = 3
CH = r"([A-D1-4])?"
OUT_RE = re.compile(
    rf"^(?:(?:HO|LO|HG|LG|GH|GL|UG|DH|DL|VO|HOUT|LOUT|OUT|OUTPUT|HDRV|LDRV"
    rf"|UGATE|LGATE|HGATE|LGATE|GATE|DRV)_?{CH}(?:_?(?:[HL+-]|SRC|SNK))?"
    rf"|OUT_?[HL]{CH})$")
BOOT_RE = re.compile(rf"^(?:VB|VBS|VBST|VBOOT|BST|BOOT|HB|CB){CH}$")
RETURN_RE = re.compile(
    rf"^(?:HS|SH|VS|SW|PH|PHASE|LX|VSS|VEE|GND|COM|SL){CH}$")
SWITCH_RE = re.compile(rf"^(?:HS|SH|VS|SW|PH|PHASE|LX){CH}$")
NEG_RE = re.compile(rf"^(?:VEE|VSS|COM|PGND|GND|AGND){CH}2?$")
# the output stage's supply, best name first
SUPPLY_TIERS = (re.compile(r"^(?:GVDD|VDRV|PVCC|PVDD|DRVCC|VCC2|VDD2)$"),
                re.compile(r"^(?:VDD|VCC|V\+|VS\+)$"))

_NUM = r"(\d+(?:\.\d+)?)"
_VGS_NAME_RE = re.compile(
    r"^V_?\(?GSS?\)?(?:\s*\(?(?:max|rating)\.?\)?)?$"
    r"|gate.{0,4}(?:to)?.{0,3}source.{0,4}volt|\bV_?GSS\b"
    r"|^V_?GS\s*,?\s*gate", re.I)
_VGS_NOT_RE = re.compile(
    r"thres|\(?th\)?\b|leak|charge|\bat\b|@|=|plateau|capac|drain.{0,6}volt",
    re.I)


def vgs_range(text) -> tuple[float, float] | None:
    """(lowest, highest) allowed gate-source volts from a rating's text."""
    s = str(text).replace("±", "+/-").replace("−", "-")
    s = re.sub(r"\s*V\b", "", s).strip()
    m = re.search(rf"(?:\+\s*/\s*-|\+-)\s*{_NUM}", s)
    if m:
        v = float(m.group(1))
        return -v, v
    m = re.search(rf"-\s*{_NUM}\s*(?:~|to|/|\.\.+|,)\s*\+?\s*{_NUM}", s)
    if m:
        return -float(m.group(1)), float(m.group(2))
    m = re.search(rf"\+?{_NUM}\s*(?:~|to|/|\.\.+|,)\s*-\s*{_NUM}", s)
    if m:
        return -float(m.group(2)), float(m.group(1))
    m = re.search(_NUM, s)
    if m and float(m.group(1)) > 0:
        return -float(m.group(1)), float(m.group(1))
    return None


def fet_rating(part, ext) -> tuple[float, float] | None:
    rows = list(((part or {}).get("attrs") or {}).items())
    rows += [(r.get("param") or "", r.get("value"))
             for r in (ext or {}).get("abs_max") or []
             if isinstance(r, dict)]
    for name, v in rows:
        name = str(name).strip()
        if _VGS_NAME_RE.search(name) and not _VGS_NOT_RE.search(name):
            got = vgs_range(v)
            if got:
                return got
    return None


def _chan(fn: str) -> str:
    m = re.search(r"([A-D1-4])$", fn)
    return m.group(1) if m else ""


def _pins(c, rx):
    """[(pin function, net)] of the pins whose function matches."""
    return [(f, p["net"]) for _, p in sorted(c["pins"].items())
            for f in p["fn"] if rx.match(f)]


def _has_bootstrap_pair(c) -> bool:
    fns = {f for p in c["pins"].values() for f in p["fn"]}
    return any(re.match(r"^(?:HO|HG|GH|DH|UGATE|HDRV)", f) for f in fns) \
        and any(re.match(r"^(?:LO|LG|GL|DL|LGATE|LDRV)", f) for f in fns) \
        and any(BOOT_RE.match(f) for f in fns)


def _diode_feed(net, ctx) -> str | None:
    """The known rail that charges NET through a diode (and a resistor)."""
    seen, todo = {net}, [net]
    while todo and len(seen) < 6:
        n = todo.pop()
        for e in ctx.by_net.get(n, ()):
            if e["kind"] == "D" and e["k"] == n:
                if e["a"] in ctx.volts and e["a"] not in ctx.grounds:
                    return e["a"]
                other = e["a"]
            elif e["kind"] in ("R", "L") and e["value"] <= 100:
                other = next(x for x in e["nets"] if x != n)
                if other in ctx.volts and other not in ctx.grounds:
                    continue
            else:
                continue
            if other not in seen and other not in ctx.volts:
                seen.add(other)
                todo.append(other)
    return None


def _drive_supply(c, ch, ctx) -> tuple[float, str] | None:
    """(highest volts, net) the output stage of channel CH runs from."""
    tiers = []
    if ch:
        tiers.append(re.compile(rf"^(?:VDD|VCC|VDDO|VCCO){ch}$"))
    tiers += SUPPLY_TIERS
    for rx in tiers:
        nets = {n for _, n in _pins(c, rx)}
        if not nets:
            continue
        got = []
        for n in nets:
            src = n if n in ctx.volts else _diode_feed(n, ctx)
            if src is None:
                return None
            got.append((ctx.vmax(src), src))
        # IR2110: VDD is the logic's, VCC the outputs': the higher drives
        return max(got)
    return None


def _source_level(net, ctx) -> float | None:
    """Volts of a FET's source: a known net, or ground through a shunt."""
    if net in ctx.volts:
        return ctx.volts[net]
    for e in ctx.by_net.get(net, ()):
        if e["kind"] in ("R", "L") and (e["kind"] == "L" or e["value"] <= 1):
            o = next(x for x in e["nets"] if x != net)
            if o in ctx.grounds:
                return 0.0
    return None


def _gates_from(out_net, stop, gates, ctx) -> dict[str, float]:
    """{gate net: least series ohms} reached from a driver output through
    resistors, beads and diodes (a diode counts as 0 ohms)."""
    best = {out_net: 0.0}
    todo = [(out_net, 0)]
    while todo:
        n, hops = todo.pop(0)
        if hops >= MAX_HOPS:
            continue
        for e in ctx.by_net.get(n, ()):
            if e["kind"] not in ("R", "L", "D"):
                continue
            r = e["value"] if e["kind"] == "R" else 0.0
            for o in e["nets"]:
                if o == n or o in ctx.grounds or (
                        o not in gates and (o in ctx.volts or o in stop)):
                    continue
                if best[n] + r < best.get(o, float("inf")):
                    best[o] = best[n] + r
                    todo.append((o, hops + 1))
    return {n: r for n, r in best.items() if n in gates}


_NOT_MOSFET_RE = re.compile(r"\bJ-?FET|junction field|IGBT", re.I)


def _fets(ctx) -> list[dict]:
    """The model's MOSFETs, plus each transistor it left out because the
    channel type is unknown but whose pins name a gate, source and drain."""
    fets = [e for e in ctx.elems
            if e["kind"] == "Q" and e.get("type") in ("nmos", "pmos")]
    have = {e.get("comp") or e["ref"] for e in ctx.elems}
    for ref in ctx.refs:
        c = ctx.comps[ref]
        part = ctx.parts.get(ref) or {}
        if c["kind"] != "Q" or ref in have or _NOT_MOSFET_RE.search(
                f"{part.get('category')} {part.get('description')}"):
            continue
        nets: dict[str, set] = {}
        for p in c["pins"].values():
            for f in p["fn"]:
                r = {"GATE": "G", "SOURCE": "S", "DRAIN": "D"}.get(f, f)
                nets.setdefault(r, set()).add(p["net"])
        if all(len(nets.get(r, ())) == 1 for r in "GSD"):
            fets.append({"ref": ref, "kind": "Q",
                         "roles": {r: next(iter(nets[r])) for r in "GSD"}})
    return fets


def gate_drivers(ctx) -> None:
    fets = _fets(ctx)
    gates: dict[str, list] = {}
    for q in fets:
        gates.setdefault(q["roles"]["G"], []).append(q)
    ends = {q["roles"][x] for q in fets for x in ("S", "D")}
    rows, judged, said = [], set(), set()
    for ref in ctx.refs:
        c = ctx.comps[ref]
        if not re.match(r"^(?:U|IC)\d", ref):
            continue
        if not (check_ratings.is_gate_driver(c, ctx.ext(ref),
                                             ctx.parts.get(ref))
                or _has_bootstrap_pair(c)):
            continue
        boots = _pins(c, BOOT_RE)
        # constraints voltages may give a switch node its peak volts: that
        # is no fixed level, its FET's source moves with the driver's return
        returns = {n for f, n in _pins(c, RETURN_RE) if n not in ctx.volts
                   or (boots and SWITCH_RE.match(f) and n not in ctx.grounds)}
        neg = [ctx.volts[n] for _, n in _pins(c, NEG_RE) if n in ctx.volts]
        for fn, onet in _pins(c, OUT_RE):
            if onet in ctx.grounds:
                continue
            ch = _chan(fn)
            for gnet, rs in sorted(_gates_from(
                    onet, ends | returns, set(gates), ctx).items()):
                for q in gates[gnet]:
                    if (ref, gnet, q["ref"]) in said:
                        continue
                    said.add((ref, gnet, q["ref"]))
                    row = _judge(ref, c, fn, ch, q, gnet, rs, returns,
                                 neg, boots, ctx)
                    if row:
                        judged.add(q["ref"])
                        rows.append(row)
    ctx.facts["gate_drives"] = rows[:60]
    if judged:
        ctx.unknowns[:] = [u for u in ctx.unknowns
                           if not (u["ref"] in judged
                                   and u["what"] == "gate drive")]


def _judge(ref, c, fn, ch, q, gnet, rs, returns, neg, boots, ctx):
    qref, qcomp = q["ref"], q.get("comp") or q["ref"]
    snet = q["roles"]["S"]

    def unknown(why):
        ctx.unknowns.append({"ref": qref, "what": "gate drive swing",
                             "why": f"{ref} {fn} drives its gate and {why}"})

    supply = _drive_supply(c, ch, ctx)
    vs = None if snet in returns else _source_level(snet, ctx)
    if vs is not None:
        if supply is None:
            return unknown(f"{ref}'s output supply volts are not known "
                           "(name its net in constraints voltages)")
        lo_rail = min(neg) if neg else 0.0
        hi, lo, frm = supply[0] - vs, lo_rail - vs, supply[1]
    elif snet in returns:
        frm = None
        for bfn, bnet in boots:
            if _chan(bfn) in ("", ch) or not ch:
                frm = _diode_feed(bnet, ctx)
                if frm:
                    break
        if frm:
            hi = ctx.vmax(frm)
        elif supply and boots:
            hi, frm = supply
        else:
            return unknown("the supply of that floating output is not known")
        lo = 0.0
    else:
        return unknown(f"the volts of its source ({snet}) are not known")

    rgs = 0.0
    for e in ctx.by_net.get(gnet, ()):
        if snet not in e["nets"]:
            continue
        if e["kind"] == "R":
            rgs = 1 / ((1 / rgs if rgs else 0) + 1 / max(e["value"], 1e-3))
        elif e["kind"] == "D" and e["type"] in ("zener", "tvs"):
            ctx.not_judged.append(
                f"gate_driver_vgs_over on {qref}: {e['ref']} clamps its gate "
                "to its source")
            return {"ref": qref, "driver": ref, "output": fn,
                    "clamped_by": e["ref"]}
    k = rgs / (rgs + rs) if rgs else 1.0
    hi, lo = hi * k, lo * k
    rating = fet_rating(ctx.parts.get(qcomp), ctx.ext(qcomp))
    row = {"ref": qref, "driver": ref, "output": fn, "supply": frm,
           "vgs": [round(lo, 3), round(hi, 3)],
           "vgs_max": list(rating) if rating else None}
    if rating is None:
        if not any(u["ref"] in (qref, qcomp) and "Vgs" in u["what"]
                   for u in ctx.unknowns):
            ctx.unknowns.append({
                "ref": qref, "what": "Vgs rating",
                "why": f"{ref} {fn} drives its gate to {hi:.3g} V and no "
                       "gate-source rating is in parts.json or its "
                       "extraction"})
        return row
    over = [(v, lim, abs(v / lim)) for v, lim in
            ((hi, rating[1]), (lo, rating[0])) if v * lim > 0]
    if not over:
        return row
    v, lim, frac = max(over, key=lambda x: x[2])
    if frac <= VGS_WARN + 1e-9:
        return row
    err = frac > 1 + 1e-9
    through = f" through {rs:.3g} ohm" if rs else ""
    ctx.vio("gate_driver_vgs_over", "error" if err else "warning",
            sorted({qcomp, ref}, key=lambda r: (r != qcomp, r)), gnet,
            f"{ref} {fn} swings {qref}'s gate to {v:.3g} V from its source "
            f"(supply {frm} at {ctx.vmax(frm):g} V{through}) and {qref} is "
            f"rated {lim:+g} V gate to source: {100 * frac:.0f}% of the "
            f"rating"
            + ("; run the driver from a lower supply or fit a FET rated "
               "for it" if err else ", little room for ringing"),
            vgs=round(v, 3), vgs_max=lim)
    return row

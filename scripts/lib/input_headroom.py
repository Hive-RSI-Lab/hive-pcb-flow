"""input_headroom.py - netlist_audit's line-input headroom rule (#1572).

 - line_input_headroom: an off-board line input (a connector constraints
   `line_inputs` names, with the highest level its source sends) reaches an
   ADC or codec input through passives only, and that level arrives above
   the converter's full scale, so the converter clips. A PCM1808 takes
   0.6 x VCC peak to peak, 3 Vp-p or about 1.06 Vrms at 5 V (SLES177B 6.3
   and 6.5); a DJ controller's master out or a CD player's line out sends
   2 Vrms, 5.7 Vp-p, 5.5 dB over.

The level is the entry's `vrms`, or `dbv` (dB re 1 Vrms) or `dbu` (dB re
0.7746 Vrms). The path is every net a 2-pin resistor, capacitor, inductor
or bead joins to the connector pin's net, stopping at grounds and
supplies. Its gain is solved at 1 kHz by nodal analysis with the connector
pin as an ideal source (a real source's impedance only lowers the level, so
this is the worst case): series parts between path nets, parts to a ground
or supply as shunts to AC ground, and each table converter input's own
input impedance as a shunt. The converter's full scale and input impedance
come from reference/adc_inputs.yaml; a supply-scaled full scale takes the
volts of the converter's supply pin, else the row's nominal (said in the
finding).

Not judged, with the reason: an entry with no level; a path an IC output
is on (an active stage, its gain isn't read); a part on the path whose
value doesn't parse; a declared pin that reaches no converter in the
table.
"""
from __future__ import annotations

import cmath
import math
import re

FREQ_HZ = 1000.0
MAX_NETS = 60
MARGIN_DB = 1.0          # the suggested divider leaves this much headroom
_IC_REF = re.compile(r"^(U|IC)\d")
# a converter-like analog input the table doesn't hold (for not_judged)
_ADC_LIKE = re.compile(r"^(VIN[LR]\d?|AIN[LR]?\d*[PN]?|LIN(PUT)?\d*|"
                       r"RIN(PUT)?\d*|IN[LR]\d?[PN+-]?)$")
_OUT_TYPES = {"output", "power_out", "tri_state"}


def level_vrms(entry: dict) -> tuple[float | None, str]:
    """(Vrms, how it was stated) from a line_inputs entry."""
    if entry.get("vrms") is not None:
        v = float(entry["vrms"])
        return v, f"{v:g} Vrms"
    if entry.get("dbv") is not None:
        d = float(entry["dbv"])
        return 10 ** (d / 20), f"{d:+g} dBV ({10 ** (d / 20):.3g} Vrms)"
    if entry.get("dbu") is not None:
        d = float(entry["dbu"])
        v = 0.7746 * 10 ** (d / 20)
        return v, f"{d:+g} dBu ({v:.3g} Vrms)"
    return None, ""


def _func(m, h):
    return re.sub(r"[\s/]", "", h["norm_pin"](m.get("pinfunction")))


def _row(rows, comp, h):
    return next((r for r in rows if h["spec_matches"](r, comp)), None)


def _path(net, nets, comp_pins, h, skip):
    """The nets 2-pin R/C/L parts join to NET (grounds and supplies stop
    it), and those parts as (ref, kind, a, b) with b None for a shunt to
    AC ground."""
    seen, todo, parts = [net], [net], {}
    while todo and len(seen) < MAX_NETS:
        n = todo.pop()
        for m in nets.get(n, []):
            ref = m["ref"]
            xp = comp_pins.get(ref, {})
            kind = h["part_kind"](ref)
            if ref == skip or kind is None or len(xp) != 2 or ref in parts:
                continue
            far = next((x for p, x in xp.items() if p != m["pin"]), None)
            if far is None or far == n:
                continue
            if h["is_ground"](far) or h["supply"](far):
                parts[ref] = (ref, kind, n, None)
                continue
            parts[ref] = (ref, kind, n, far)
            if far not in seen:
                seen.append(far)
                todo.append(far)
    return seen, list(parts.values())


def _admittance(ref, kind, comps, h):
    if kind == "L":
        return 1e3 + 0j          # a bead or inductor is a short at 1 kHz
    val = h["parse_value"](comps.get(ref, {}).get("value"))
    if val is None or val <= 0:
        return None
    if kind == "R":
        return 1 / val + 0j
    return 2j * math.pi * FREQ_HZ * val


def _solve(nodes, src, elems, shunts):
    """|V| at every node with src held at 1 V. elems: (a, b, y); shunts:
    {node: y to AC ground}."""
    idx = {n: i for i, n in enumerate(n for n in nodes if n != src)}
    size = len(idx)
    if not size:
        return {src: 1.0}
    a = [[0j] * (size + 1) for _ in range(size)]
    for n, y in shunts.items():
        if n in idx:
            a[idx[n]][idx[n]] += y
    for p, q, y in elems:
        for u, w in ((p, q), (q, p)):
            if u not in idx:
                continue
            a[idx[u]][idx[u]] += y
            if w in idx:
                a[idx[u]][idx[w]] -= y
            elif w == src:
                a[idx[u]][size] += y
    for c in range(size):            # Gaussian elimination, partial pivot
        piv = max(range(c, size), key=lambda r: abs(a[r][c]))
        if abs(a[piv][c]) < 1e-18:
            continue                 # a floating node: left at 0 V
        a[c], a[piv] = a[piv], a[c]
        for r in range(size):
            if r != c and a[r][c]:
                f = a[r][c] / a[c][c]
                a[r] = [x - f * y for x, y in zip(a[r], a[c])]
    out = {src: 1.0}
    for n, i in idx.items():
        out[n] = abs(a[i][size] / a[i][i]) if abs(a[i][i]) > 1e-18 else 0.0
    return out


def _full_scale(row, ref, nets, h):
    """(Vp-p, how) of ROW's full scale on converter REF."""
    fs = row["full_scale_vpp"]
    if "value" in fs:
        return float(fs["value"]), f"{float(fs['value']):g} Vp-p"
    k, sup = float(fs["per_supply"]), fs["supply"]
    net = next((n for n, ms in nets.items() for m in ms
                if m["ref"] == ref and _func(m, h) == sup), None)
    volts = h["rail_volts"].get(net) if net else None
    if volts:
        return k * volts, f"{k:g} x {sup} = {k * volts:.3g} Vp-p at {volts:g} V"
    nom = float(fs["nominal_v"])
    return k * nom, (f"{k:g} x {sup} = {k * nom:.3g} Vp-p at its nominal "
                     f"{nom:g} V ({sup}'s rail volts aren't known)")


def _divider(g):
    """A series/shunt pair that gives gain G or less with the converter's
    load already in the shunt: (series ohms, shunt ohms or None)."""
    rs = 10e3
    rp = g * rs / (1 - g)
    return rs, rp


def findings(nets, comps, comp_pins, entries, rows, h):
    """Yield hits ({'kind': 'line_input_headroom', ...} or {'kind':
    'not_judged', 'msg': ...}), then {'checked': n}: connector pin to
    converter input paths judged."""
    checked = 0
    for e in entries or []:
        jref = e.get("ref")
        if jref not in comps:
            continue
        vrms, said = level_vrms(e)
        if vrms is None:
            yield {"kind": "not_judged",
                   "msg": (f"line_input_headroom on {jref}: its line_inputs "
                           f"entry states no level (vrms, dbv or dbu)")}
            continue
        want = {str(p) for p in e.get("pins") or []}
        for m in sorted((m | {"net": n} for n, ms in nets.items() for m in ms
                         if m["ref"] == jref),
                        key=lambda m: str(m["pin"])):
            net = m["net"]
            if want and str(m["pin"]) not in want and _func(m, h) not in want:
                continue
            if net.startswith("unconnected-") or h["is_ground"](net) \
                    or h["supply"](net):
                continue
            counter = [0]
            yield from _judge_pin(jref, m, net, vrms, said, nets, comps,
                                  comp_pins, rows, h, counter)
            checked += counter[0]
    yield {"checked": checked}


def _judge_pin(jref, jm, net, vrms, said, nets, comps, comp_pins, rows, h,
               counter):
    where = f"{jref} pin {jm['pin']} ('{net}')"
    nodes, parts = _path(net, nets, comp_pins, h, jref)
    targets, shunts, others = [], {}, set()
    for n in nodes:
        for m in nets.get(n, []):
            ref = m["ref"]
            if ref == jref or len(comp_pins.get(ref, {})) == 2:
                continue
            row = _row(rows, comps.get(ref, {}), h)
            f = _func(m, h)
            if row and re.search(row["inputs"], f, re.I):
                targets.append((ref, m["pin"], f, n, row))
                shunts[n] = shunts.get(n, 0j) + 1 / float(row["input_ohm"])
            elif _IC_REF.match(ref or "") and \
                    h["base_type"](m.get("pintype")) in _OUT_TYPES:
                others.add(f"{ref} pin {m['pin']} ({f or 'output'})")
            elif _IC_REF.match(ref or "") and _ADC_LIKE.match(f):
                others.add(f"{ref} {f}?")
    if not targets:
        if any(o.endswith("?") for o in others):
            yield {"kind": "not_judged",
                   "msg": (f"line_input_headroom on {where}: it reaches "
                           f"{', '.join(sorted(others))}, an analog input "
                           f"whose full scale isn't in "
                           f"reference/adc_inputs.yaml")}
        return
    outs = sorted(o for o in others if not o.endswith("?"))
    if outs:
        yield {"kind": "not_judged",
               "msg": (f"line_input_headroom on {where}: an IC output is on "
                       f"the path to {targets[0][0]} ({', '.join(outs)}), "
                       f"so its gain isn't read")}
        return
    elems, bad = [], []
    for ref, kind, a, b in parts:
        y = _admittance(ref, kind, comps, h)
        if y is None:
            bad.append(ref)
        elif b is None:
            shunts[a] = shunts.get(a, 0j) + y
        else:
            elems.append((a, b, y))
    if bad:
        yield {"kind": "not_judged",
               "msg": (f"line_input_headroom on {where}: the value of "
                       f"{', '.join(sorted(bad))} on the path doesn't parse")}
        return
    volts = _solve(nodes, net, elems, shunts)
    for ref, pin, f, n, row in targets:
        counter[0] += 1
        gain = volts.get(n, 0.0)
        fs, fs_how = _full_scale(row, ref, nets, h)
        vpp = vrms * 2 * math.sqrt(2) * gain
        if vpp <= 0:
            continue
        margin = 20 * math.log10(fs / vpp)
        if margin >= 0:
            continue
        g_need = fs / (vrms * 2 * math.sqrt(2)) / 10 ** (MARGIN_DB / 20)
        rs, rpe = _divider(g_need)
        zin = float(row["input_ohm"])
        rp = 1 / (1 / rpe - 1 / zin) if rpe < zin else None
        yield {"kind": "line_input_headroom", "conn": jref,
               "conn_pin": jm["pin"], "net": net, "ref": ref, "pin": pin,
               "func": f, "adc_net": n, "level": said, "vrms": vrms,
               "gain": gain, "vpp": vpp, "fs": fs, "fs_how": fs_how,
               "margin_db": margin, "g_need": g_need, "rs": rs, "rp": rp,
               "zin": zin, "row": row}

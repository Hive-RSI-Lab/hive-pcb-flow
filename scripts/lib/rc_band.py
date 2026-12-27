"""rc_band.py - netlist_audit's rule for an RC filter that cuts into the
signal it should pass (#1639).

A resistor in series and a capacitor to ground before an ADC, op-amp or
comparator pin drop 3 dB at their corner, 1/(2 pi R C). At a third of the
corner they already take 5%. constraints `analog` names a net and the highest
frequency its signal has (band_hz); the rule warns when the corner the
reading pin sees is under 3 x band_hz.

The parts are every 2-pin resistor, capacitor, inductor and bead joined to
the net, solved together, so two RC stages or a divider's two resistors
count as they act. A net an IC output, a supply or ground holds is where the
walk ends.

- The net is upstream of the reading pin: the net is the source.
- The net is the reading pin's own: the source is whatever holds the far end
  of the resistors on it (an output, a connector, a supply). With nothing
  there the rule knows, the resistors' far ends are taken as the source.

Not judged, with the reason: a supply or ground; a net that reaches no input
through these parts; a pin with no resistor before it, whose corner the
source's own resistance sets; a part whose value doesn't parse.
"""
from __future__ import annotations

import math

import pin_contracts

MIN_RATIO = 3.0
MAX_NETS = 40
_IN = {"input", "bidirectional", "passive", "unspecified"}
_OUT = {"output", "power_out", "tri_state", "open_collector", "open_emitter"}
_KINDS = ("R", "C", "L", "FB")


def _solve(nodes, elems, shunts, hold):
    """{net: |V|} for a source HOLD (1 V on that net), or for 1 A into
    nodes[0] when HOLD is None."""
    idx = {n: i for i, n in enumerate(x for x in nodes if x != hold)}
    size = len(idx)
    a = [[0j] * (size + 1) for _ in range(size)]
    for n, y in shunts.items():
        if n in idx:
            a[idx[n]][idx[n]] += y
    for p, q, y in elems:
        for u, w in ((p, q), (q, p)):
            if u in idx:
                a[idx[u]][idx[u]] += y
                if w in idx:
                    a[idx[u]][idx[w]] -= y
                else:
                    a[idx[u]][size] += y
    if hold is None:
        a[idx[nodes[0]]][size] += 1
    for c in range(size):
        piv = max(range(c, size), key=lambda r: abs(a[r][c]))
        if abs(a[piv][c]) < 1e-18:
            continue
        a[c], a[piv] = a[piv], a[c]
        for r in range(size):
            if r != c and a[r][c]:
                f = a[r][c] / a[c][c]
                a[r] = [x - f * y for x, y in zip(a[r], a[c])]
    out = {hold: 1.0} if hold else {}
    for n, i in idx.items():
        out[n] = abs(a[i][size] / a[i][i]) if abs(a[i][i]) > 1e-18 else 0.0
    return out


def _corner(level, band):
    """The lowest frequency above its peak where LEVEL(f) is 3 dB down, up
    to 100 x BAND; None when it stays up."""
    steps = [band * 10 ** (k / 8) for k in range(-64, 17)]
    got = [level(f) for f in steps]
    peak = max(got)
    if peak <= 0:
        return None
    top = got.index(peak)
    for k in range(top + 1, len(steps)):
        if got[k] < peak / math.sqrt(2):
            lo, hi = steps[k - 1], steps[k]
            for _ in range(40):
                mid = math.sqrt(lo * hi)
                lo, hi = (lo, mid) if level(mid) < peak / math.sqrt(2) \
                    else (mid, hi)
            return hi
    return None


def _walk(net, nets, comps, comp_pins, h, held):
    seen, todo, parts = [net], [net], {}
    while todo and len(seen) < MAX_NETS:
        n = todo.pop(0)
        for m in nets[n]:
            ref = m["ref"]
            pins = comp_pins.get(ref, {})
            if ref in parts or len(pins) != 2 or (comps.get(ref) or
                                                  {}).get("dnp") \
                    or h["part_kind"](ref) not in _KINDS:
                continue
            far = next((x for p, x in pins.items() if p != m["pin"]), n)
            if far == n:
                continue
            stop = h["is_ground"](far) or h["supply"](far) or held(far)
            parts[ref] = (ref, h["part_kind"](ref), n, None if stop else far)
            if not stop and far not in seen:
                seen.append(far)
                todo.append(far)
    return seen, list(parts.values())


def findings(nets, comps, comp_pins, entries, h):
    """Yield hits ({'kind': 'rc_corner_vs_band'} or {'kind': 'not_judged',
    'msg'}), then {'checked': n}, reading pins judged."""
    checked = 0

    def of(net, types):
        return [(m["ref"], m["pin"], m.get("pinfunction") or "")
                for m in nets[net] if pin_contracts.is_ic(m["ref"])
                and not (comps.get(m["ref"]) or {}).get("dnp")
                and (m.get("pintype") or "").split("+")[0] in types]

    def outside(net):
        return any(not m["ref"].startswith(("#", "TP"))
                   and not pin_contracts.is_ic(m["ref"])
                   and h["part_kind"](m["ref"]) not in (*_KINDS, "D")
                   for m in nets[net])

    for e in entries or []:
        net, band = e.get("net"), e.get("band_hz")
        if net not in nets or not isinstance(band, (int, float)) \
                or isinstance(band, bool) or band <= 0:
            continue
        if h["is_ground"](net) or h["supply"](net):
            yield {"kind": "not_judged",
                   "msg": (f"rc_corner_vs_band on '{net}': it is a supply or "
                           f"ground, not a signal")}
            continue
        own = {r for r, _, _ in of(net, _OUT)}
        here = [r for r in of(net, _IN) if r[0] not in own] \
            if not own else []

        def held(n):
            return bool(of(n, _OUT)) or bool(here) and outside(n)
        nodes, parts = _walk(net, nets, comps, comp_pins, h, held)
        if here and not any(k == "R" and b is None for _, k, _, b in parts):
            # no known source: the far ends of the pin's own resistors
            first = {b for _, k, a, b in parts if k == "R" and a == net}
            if not first:
                yield {"kind": "not_judged",
                       "msg": (f"rc_corner_vs_band on '{net}': no resistor "
                               f"is before {here[0][0]} pin {here[0][1]}, so "
                               f"the source's own resistance sets the "
                               f"corner. Name the net on the source's side")}
                continue
            nodes, parts = _walk(net, nets, comps, comp_pins, h,
                                 lambda n: n in first)
        reads = [(n, r) for n in (nodes[:1] if here else nodes[1:])
                 for r in of(n, _IN) if r[0] not in own]
        if not reads:
            yield {"kind": "not_judged",
                   "msg": (f"rc_corner_vs_band on '{net}': it reaches no "
                           f"IC input through resistors and capacitors")}
            continue
        vals, bad = {}, []
        for ref, kind, _, _ in parts:
            x = {"R": h["ohms"], "C": h["farads"]}.get(kind, h["henries"])(ref)
            if x is None and kind in ("L", "FB"):
                x = 0.0
            if x is None or x < 0:
                bad.append(ref)
            vals[ref] = x
        if bad:
            yield {"kind": "not_judged",
                   "msg": (f"rc_corner_vs_band on '{net}': can't read the "
                           f"value of {', '.join(sorted(bad))}")}
            continue

        def level(f, at):
            elems, shunts = [], {}
            for ref, kind, a, b in parts:
                x = vals[ref]
                if kind == "C":
                    y = 2j * math.pi * f * x
                elif kind == "R":
                    y = 1 / max(x, 1e-3) + 0j
                else:
                    y = 1 / (0.01 + 2j * math.pi * f * x)
                if b is None:
                    shunts[a] = shunts.get(a, 0j) + y
                else:
                    elems.append((a, b, y))
            return _solve(nodes, elems, shunts,
                          None if here else net).get(at, 0.0)
        told = set()
        for at, (ref, pin, func) in reads:
            if at in told:
                continue
            told.add(at)
            checked += 1
            fc = _corner(lambda f, n=at: level(f, n), float(band))
            if fc is None or fc >= MIN_RATIO * band * 0.995:
                continue
            peak = max(level(band * 10 ** (k / 4), at) for k in range(-32, 1))
            caps = [r for r, k, a, b in parts if k == "C" and b is None
                    and (here or a != net)]
            res = [r for r, k, a, b in parts
                   if k == "R" and (b is not None or here)]
            yield {"kind": "rc_corner_vs_band", "net": net, "at": at,
                   "ref": ref, "pin": pin, "func": func, "band": band,
                   "corner": fc, "left": level(band, at) / peak,
                   "caps": sorted(caps, key=lambda r: -vals[r]),
                   "res": sorted(res, key=lambda r: -vals[r]),
                   "farads": max((vals[r] for r in caps), default=None)}
    yield {"checked": checked}


def _hz(f):
    for k, u in ((1e6, "MHz"), (1e3, "kHz")):
        if f >= k:
            return f"{f / k:.3g} {u}"
    return f"{f:.3g} Hz"


def _cap(c):
    for k, u in ((1e-6, "uF"), (1e-9, "nF")):
        if c >= k:
            return f"{c / k:.3g} {u}"
    return f"{c / 1e-12:.3g} pF"


def message(hit, comps):
    def names(refs):
        return ", ".join(f"{r} ({comps[r].get('value')})" for r in refs[:3])
    parts = " and ".join(x for x in (names(hit["res"]), names(hit["caps"]))
                         if x)
    pin = f"{hit['ref']} pin {hit['pin']}" + (
        f" ({hit['func']})" if hit["func"] else "")
    fix = f"Move the corner to {_hz(MIN_RATIO * hit['band'])} or higher"
    if len(hit["caps"]) == 1 and hit["farads"]:
        most = hit["farads"] * hit["corner"] / (MIN_RATIO * hit["band"])
        as_is = "resistor as it is" if len(hit["res"]) == 1 else \
            "resistors as they are"
        fix += f": {hit['caps'][0]} at {_cap(most)} or less with the {as_is}"
    return (f"'{hit['net']}' carries a signal up to {_hz(hit['band'])} "
            f"(constraints `analog`), but {parts} before {pin} are 3 dB down "
            f"at {_hz(hit['corner'])}. At {_hz(hit['band'])} the pin gets "
            f"{hit['left'] * 100:.0f}% of the signal. {fix}")

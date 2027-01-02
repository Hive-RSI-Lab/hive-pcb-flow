"""Sequencing testbench: rails that enable each other, from the input ramp.

Parent: a timed dependency graph of threshold-gated sources
Domains: power

In full: a set of rate-limited sources whose starts are gated by
thresholds on one another's outputs, a timed dependency graph. Power-up
order, enable chains through RC delays, power-good daisy chains, a load
switch behind a regulator and an LDO that drops out on a slow input are all
instances. The bench knows no part, only rails, their gates and their
timing, so it runs in milliseconds and sweeps every timing tolerance.

Each rail is an averaged source: after its enable passes threshold (and an
optional fixed delay) its output ramps linearly over tss to vout, limited
to its input less the dropout (a boost is not), into its output capacitance
and a resistive load; its input draws the output power over the efficiency or, for a linear
part (an LDO, a load switch, an eFuse), the output current itself, so the
input ramp and its source resistance see every rail's inrush. Power-good is the
output above pg_th vout for pg_delay. Not modelled: power-down order, the
regulator's own loop (the regulator block covers start-up overshoot),
enable hysteresis, and the first charge-up of a boost that cuts its output off:
the chip brings the output to about the input level before its ramp, and that
surge can be the larger one (TPS61178: 3.7 A against 1.4 A on the ramp).

p keys (SI units; * = required):
    vin*        input volts; input (net name, "VIN"), vin_ramp (1 ms, 0 to
                vin), rsrc (0.05 ohm), cin (10 uF)
    rails*      [{"name"* (its net), "vout"*, "ref", "input" (the net it is
                  fed from: vin's or another rail's), "tss" (1 ms soft
                  start), "tss_tol" (0.2), "en": {"node" (a net, or
                  "PG:<rail>" for a rail's power good; default its input),
                  "th" (volts at that node: the pin threshold times the
                  divider ratio; default 0.7 of the input's level as a
                  UVLO), "th_tol" (0.05), "rc" (an RC delay on the pin, s),
                  "delay" (enable to first switching, s; 0 with a warning)}, "dropout" (0.1),
                  "cout" (10 uF), "iout" (load at vout; 0 = none), "eff"
                  (0.9), "linear" (true for an LDO, load switch or
                  eFuse: input current is output current, eff unused),
                  "pg_th" (0.9), "pg_delay" (rising;
                  0 with a warning), "boost": for a rail made above its
                  input, "sync" (the chip's own switch cuts the output off
                  until it starts) or "diode" (a rectifier of its own:
                  the rail follows its input less "dropout", 0.3, before
                  that)}]
    order       [[a, b] or [a, b, gap_min]]: rail a is at its pg_th level
                before rail b reaches 10 % (gap_min s, default 0)
                Passes only when b's en.node is "PG:<a>" and no gap_min
                is asked: else the gap is given without a verdict (GAP)
    dv_max      [[a, b, volts]]: v(a) - v(b) stays at or under volts all
                through power-up (a core rail never above its I/O rail by
                more than the datasheet allows)
    t_max       every rail's power good within t_max of time zero
    iin_max     the input's peak current (inrush) bound
    tolerance   eng.sim.bench "tolerance" (default {"analysis": "wca"})

Measures: <rail>_t10, <rail>_t90 (its 10 % and pg_th crossings, s from
the input's ramp start), <rail>_rise = t90 - t10, <rail>_tpg (power good),
gap_<a>_<b> =
b_t10 - a_t90, dv_<a>_<b> (the maximum of v(a) - v(b)), t_all (the last
power good), iin_pk.
"""
from __future__ import annotations

from eng.sim import margins
from eng.sim.blocks._common import Defaults, Net, ident, tol_entry

_GATE_W = 0.01  # a comparator's transition width, fraction of its threshold
# MEASURED.md, "How often a pass is wrong"
BOOST_START = ("a boost's input current at start is not to be relied on: on "
               "one of three measured the real one was 2.9 times this, as "
               "the chip first charged its output up to the input. Use the "
               "start-up plot in the part's data sheet, and measure it")

GAP = ("a gap between two rails is not to be relied on: on one board of three "
       "a gap of 12 ms was not there and another was a third shorter. Let the "
       "first rail's power good enable the second, and measure a gap that "
       "must have a length")


def _gate(v: str, th: str) -> str:
    return f"0.5*(1+tanh(({v}-{th})/max({th}*{_GATE_W},1e-3)))"


def _ramp(name: str, gate: str, tau: str, top: float = 1.0) -> list[str]:
    """A node that integrates from 0 at 1/tau while gate is on and stops at
    top: a linear soft start (top 1) or, with top 2 and a threshold at 1, a
    delay of exactly tau."""
    return [f"B{name} 0 {name} I={{({gate})/{tau}*min(1,max(0,"
            f"({top}-v({name}))*50))}}",
            f"C{name} {name} 0 1", f"R{name} {name} 0 1e12"]


def _waits(k: str, rails: dict, known: set) -> tuple[set, set]:
    """The delays rail k's start waits for, as ("en" | "pg", rail): those
    its enable chain adds, and those that only reach it through the rail it
    is fed from (which count when that rail comes up last)."""
    sure, maybe, todo, done = set(), set(), [(k, True)], set()
    while todo:
        x, direct = todo.pop()
        if (x, direct) in done:
            continue
        done.add((x, direct))
        (sure if direct else maybe).add(("en", x))
        r = rails[x]
        src = str((r.get("en") or {}).get("node") or r.get("input") or "")
        if src.upper().startswith("PG:"):
            (sure if direct else maybe).add(("pg", ident(src[3:])))
            src = src[3:]
        if ident(src) in known:
            todo.append((ident(src), direct))
        if ident(str(r.get("input") or "")) in known:
            todo.append((ident(r["input"]), False))
    return sure, maybe - sure


def _missing_delays(p: dict, by: dict) -> list[dict]:
    """bench "missing" entries: the enable and power-good delays left out.
    A delay moves its own rail and every rail after it, so a gap reads low
    when only its later rail waits longer, high when only its first does.
    A boost with its own diode starts with its input, not its enable."""
    waits = {k: _waits(k, by, set(by)) for k in by}

    def first_volts(k):
        while k in by and by[k].get("boost") == "diode":
            k = ident(str(by[k].get("input") or ""))
        return waits.get(k, (set(), set()))
    out = []
    for kind, what, gone in (
            ("en", "enable delay", {k for k, r in by.items() if
                                    (r.get("en") or {}).get("delay") is None}),
            ("pg", "pg_delay", {k for k, r in by.items()
                                if r.get("pg_delay") is None})):
        if not gone:
            continue
        lost = {(kind, k) for k in gone}

        def moved(name, a, b):
            (sa, ma), (sb, mb) = waits[a], (
                first_volts(b) if name == "gap" else waits[b])
            sa, sb, ma, mb = (s & lost for s in (sa, sb, ma, mb))
            if ma - sb != mb - sa and (ma or mb):
                return "either"
            if sa == sb:
                return None
            return "low" if sa < sb else "high" if sb < sa else "either"
        eff = {"t_all": "low"}
        for name, pairs in (("gap", p.get("order")), ("dv", p.get("dv_max"))):
            for pair in pairs or []:
                a, b = ident(pair[0]), ident(pair[1])
                eff[f"{name}_{a}_{b}"] = moved(name, a, b)
        if len(by) > 1 and any(lost & (s | m) for s, m in waits.values()):
            eff["iin_pk"] = "either"
        names = ", ".join(str(r["name"]) for k, r in by.items() if k in gone)
        out.append({
            "input": f"{what} of {names}", "taken": "0 s",
            "say": "from enable to the first switching, on the data sheet or "
                   "a scope" if kind == "en" else
                   "power good's rising delay, not the falling one",
            "effects": {m: v for m, v in eff.items() if v}})
    return out


def bench(p: dict) -> dict:
    dd = Defaults(p)
    net = Net()
    nd = net.node
    rails = list(p.get("rails") or [])
    if not rails:
        raise ValueError("a sequence bench needs rails")
    by = {ident(r["name"]): r for r in rails}
    vin = float(p["vin"])
    n_in = nd(p.get("input", "VIN"))
    params = {"vin": vin,
              "vin_ramp": float(dd.get("vin_ramp", 1e-3, "input 0 to vin")),
              "rsrc": float(dd.get("rsrc", 0.05, "input source")),
              "cin": float(dd.get("cin", 10e-6, "input bulk"))}
    tol: dict = {}
    lines = ["Vsrc vsrc 0 PWL(0 0 {vin_ramp} {vin})",
             "Vim vsrc vsrc_m 0", f"Rsrc vsrc_m {n_in} {{rsrc}}",
             f"Cin {n_in} 0 {{cin}}"]
    level = {n_in: vin}
    for r in rails:
        level[nd(r["name"])] = float(r["vout"])
    meas = [".meas tran iin_pk MAX i(vim)"]
    t_end = params["vin_ramp"]
    for r in rails:
        k = ident(r["name"])
        o = nd(r["name"])
        n_src = nd(r.get("input") or p.get("input", "VIN"))
        if n_src not in level:
            raise ValueError(f"{r['name']}: input {r.get('input')!r} is "
                             "neither vin nor a rail")
        vout = float(r["vout"])

        def get(key, default, why=""):
            v = r.get(key)
            if v is not None:
                return float(v)
            dd.assumed.append(f"{r['name']} {key} = {default:g}"
                              + (f" ({why})" if why else ""))
            return float(default)
        tss = get("tss", 1e-3, "soft start")
        boost = r.get("boost")
        if boost not in (None, "sync", "diode"):
            raise ValueError(f"{r['name']}: boost {boost!r}: sync or diode")
        if boost == "sync":
            dd.assumed.append(f"{r['name']} is cut off from its input until "
                              "it starts (a boost that is not lets the input "
                              "through before that)")
        else:
            params[f"drop_{k}"] = get("dropout", 0.3, "the boost's diode") \
                if boost else get("dropout", 0.1)
        params.update({f"vo_{k}": vout, f"tss_{k}": tss,
                       f"co_{k}": get("cout", 10e-6),
                       f"pgth_{k}": float(r.get("pg_th") or 0.9) * vout})
        # a pass element carries its output current; a switcher's input
        # current is its output power over the input voltage
        i_in = f"max(i(vo{k}),0)"
        if not r.get("linear"):
            params[f"eff_{k}"] = get("eff", 0.9)
            i_in += f"*v(o_{k}_s)/max(v({n_src}),0.2)/eff_{k}"
        tol[f"tss_{k}"] = tol_entry(r.get("tss_tol") or 0.2,
                                    "soft-start current", not r.get("tss_tol"))
        tol[f"co_{k}"] = tol_entry(0.2, "output capacitance", True)
        en = dict(r.get("en") or {})
        src = en.get("node") or r.get("input") or p.get("input", "VIN")
        if str(src).upper().startswith("PG:"):
            pk = ident(src[3:])
            if pk not in by:
                raise ValueError(f"{r['name']}: enable from unknown {src}")
            n_en, th = f"pg_{pk}", en.get("th") or 0.5
        else:
            n_en = nd(src)
            th = en.get("th")
            if th is None:
                if n_en not in level:
                    raise ValueError(f"{r['name']}: enable node {src!r} "
                                     "needs th")
                th = 0.7 * level[n_en]
                dd.assumed.append(f"{r['name']} enables at 0.7 of {src} "
                                  f"({th:g} V, a UVLO; no EN threshold "
                                  "given)")
        params[f"enth_{k}"] = float(th)
        tol[f"enth_{k}"] = tol_entry(en.get("th_tol") or 0.05,
                                     "enable threshold",
                                     not en.get("th_tol"))
        lines.append(f"* {r['name']}: {r.get('ref', '')} from "
                     f"{r.get('input') or 'input'}, enable {src}")
        if en.get("rc"):
            params[f"enrc_{k}"] = float(en["rc"])
            tol[f"enrc_{k}"] = tol_entry(0.15, "EN RC: R 1 %, C 10 % and "
                                         "X7R bias", True)
            # buffered: the RC is a time constant, not a load on the rail
            lines += [f"Ber{k} enb_{k} 0 V={{v({n_en})}}",
                      f"Rer{k} enb_{k} en_{k} {{enrc_{k}}}",
                      f"Cer{k} en_{k} 0 1"]
            n_en = f"en_{k}"
        gate = _gate(f"v({n_en})", f"enth_{k}")
        t_ramp = tss + 3 * float(en.get("rc") or 0)
        if en.get("delay"):
            params[f"endly_{k}"] = float(en["delay"])
            tol[f"endly_{k}"] = tol_entry(0.2, "enable delay", True)
            lines += _ramp(f"ed_{k}", gate, f"endly_{k}", 2.0)
            gate = _gate(f"v(ed_{k})", "1")
            t_ramp += float(en["delay"])
        lines += _ramp(f"ss_{k}", gate, f"tss_{k}")
        ramp = f"vo_{k}*v(ss_{k})"
        if boost != "sync":
            # a step-down stays under its input, a diode's boost over it
            ramp = (f"{'max' if boost else 'min'}({ramp},"
                    f"max(v({n_src})-drop_{k},0))")
        lines += [f"Bo{k} o_{k}_s 0 V={{{ramp}}}",
                  f"Vo{k} o_{k}_s o_{k}_m 0", f"Ro{k} o_{k}_m {o} 0.01",
                  f"Co{k} {o} 0 {{co_{k}}}",
                  f"Bp{k} {n_src} 0 I={{{i_in}}}"]
        if r.get("iout"):
            params[f"rl_{k}"] = vout / float(r["iout"])
            lines.append(f"Rl{k} {o} 0 {{rl_{k}}}")
        pgd = float(r.get("pg_delay") or 0)
        pg_gate = _gate(f"v({o})", f"pgth_{k}")
        if pgd > 0:
            params[f"pgd_{k}"] = pgd
            tol[f"pgd_{k}"] = tol_entry(0.2, "PG delay", True)
            lines += _ramp(f"pd_{k}", pg_gate, f"pgd_{k}", 2.0)
            pg_gate = _gate(f"v(pd_{k})", "1")
        lines.append(f"Bpg{k} pg_{k} 0 V={{{pg_gate}}}")
        meas += [f".meas tran {k}_t10 WHEN v({o})={{0.1*vo_{k}}} RISE=1",
                 f".meas tran {k}_t90 WHEN v({o})={{pgth_{k}}} RISE=1",
                 f".meas tran {k}_tpg WHEN v(pg_{k})=0.5 RISE=1"]
        t_end += 1.3 * t_ramp + pgd
    post = [{"expr": f"{k}_t90 - {k}_t10", "name": f"{k}_rise"} for k in by]
    bounds = []
    for pair in p.get("order") or []:
        a, b = ident(pair[0]), ident(pair[1])
        for x in (a, b):
            if x not in by:
                raise ValueError(f"order names unknown rail {x}")
        gmin = float(pair[2]) if len(pair) > 2 else 0.0
        post.append({"expr": f"{b}_t10 - {a}_t90", "name": f"gap_{a}_{b}"})
        # the first rail's power good starting the second keeps the order
        # itself; no model is needed for that
        chained = gmin <= 0 and str((by[b].get("en") or {}).get(
            "node")).upper() == f"PG:{pair[0]}".upper()
        bounds.append({"measure": f"gap_{a}_{b}", "min": gmin,
                       "why": f"{pair[0]} up before {pair[1]} starts",
                       **({} if chained else {"no_pass": GAP})})
    for a0, b0, lim in p.get("dv_max") or []:
        a, b = ident(a0), ident(b0)
        lines.append(f"Bdv_{a}_{b} dv_{a}_{b} 0 V={{v({nd(a0)})-v({nd(b0)})}}")
        meas.append(f".meas tran dv_{a}_{b} MAX v(dv_{a}_{b})")
        bounds.append({"measure": f"dv_{a}_{b}", "max": float(lim),
                       "why": f"{a0} never more than {lim} V above {b0}"})
    t_all = "max(" * (len(rails) - 1) + f"{ident(rails[0]['name'])}_tpg" + \
        "".join(f", {ident(r['name'])}_tpg)" for r in rails[1:])
    post.append({"expr": t_all, "name": "t_all"})
    if p.get("t_max") is not None:
        bounds.append({"measure": "t_all", "max": float(p["t_max"]),
                       "why": "every rail good in time"})
        t_end = max(t_end, 1.2 * float(p["t_max"]))
    if p.get("iin_max") is not None:
        inrush = max((("switch_inrush" if r.get("linear") else "buck_inrush")
                      for r in rails), key=margins.room)
        bounds.append({"measure": "iin_pk", "max": float(p["iin_max"]),
                       "why": "input inrush under the source's limit",
                       **({"no_pass": BOOST_START} if any(
                           r.get("boost") for r in rails) else
                          {"want": {"max": margins.want(
                              inrush, float(p["iin_max"]))}})})
    for r in rails:
        k = ident(r["name"])
        bounds.append({"measure": f"{k}_tpg", "min": 0,
                       "why": f"{r['name']} reaches power good"})
    step = t_end / 4000
    deck = "\n".join(lines + [f".tran {step:.4g} {t_end:.4g} 0 {step:.4g}"]
                     + meas)
    return {
        "id": p.get("id", "power:sequence"), "kind": "sequence",
        "analyses": [{"name": "seq", "deck": deck, "vectors": [],
                      "post": post, "timeout": 60}],
        "params": params, "tol": tol, "tc": {}, "temps": p.get("temps"),
        "tolerance": p.get("tolerance", {"analysis": "wca"}),
        "bounds": bounds, "models": [], "assumed": dd.assumed,
        "missing": _missing_delays(p, by),
    }

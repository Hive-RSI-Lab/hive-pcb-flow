"""Stage testbench: an op-amp stage or passive filter, small signal.

Parent: a linear R, C, L and op-amp network, driven and read at nodes
Domains: analog

In full: a linear network of R, C, L and voltage-feedback op-amps,
driven at one node and read at another. Any amplifier, active or passive
filter, transimpedance or difference stage, integrator or anti-alias
network is an instance; nothing here knows the topology, so a Sallen-Key,
an MFB or a three-op-amp instrumentation amp take the same path.

What it measures, at every tolerance and temperature point:
    ac      the response H(f) = v(out) / source: ac_gain_db at f_ref,
            ac_f_lo_hz / ac_f_hi_hz (the -3 dB edges), ac_peak_db; and
            g_<name> (dB) at each listed frequency
    noise   noise_rms: total output noise over the noise band, V rms
            (every resistor's thermal noise, each op-amp's en and in, and
            the source resistance's)
    loop    <u>_loop_pm_deg / _fc_hz / _gm_db for each op-amp: its own
            feedback loop broken at its output (series injection behind
            the output resistance, exact for the generic model), with
            every other loop closed
    swing   out_pk = vin_pk times the peak gain, when vin_pk is given

The generic op-amp is linear: gain a0 with one pole at gbw/a0, an optional
second pole fp2, output resistance ro, input voltage noise en (a resistor
of en^2/4kT at 27 C in series with the + input) and current noise in (a
shorted resistor's noise current mirrored into each input). It has no
rails, slew or offset: those are large-signal and belong to a transient
bench. A vendor model (p["opamps"][i]["model"]) replaces it with the
vendor subcircuit, its rails from p["rails"]; the deck then moves the
board's ground so the first vendor op-amp's mid-supply sits at SPICE 0 V
(vendor models fail to find, or misfind, a single-supply operating point
that floats volts above it) and starts its signal nodes there.

p keys (SI units; * = required):
    parts*      [{"ref", "kind": "R"|"C"|"L", "nodes": [a, b], "value",
                  "tol"?, "tc_ppm"?, "dielectric"?: "C0G"|"X7R"|"X5R"}]
                tol defaults: R 1%, C 10%, L 20%; tc: R 100 ppm/K, C0G
                30 ppm/K; X7R / X5R add 15% to the tolerance (their
                temperature swing is not linear)
    opamps      [{"ref", "inp", "inn", "out", "gbw_hz"*, "a0_db" (100),
                  "ro_ohm" (50), "en" (V/rtHz, 10n), "in" (A/rtHz, 1p),
                  "en_lf_pp"? (the sheet's 0.1 to 10 Hz noise, V p-p:
                  adds 1/f noise; without it en is flat),
                  "fp2_hz"?, "gbw_tol" (0.3), "mpn"?,
                  "model"?: {"lib": path, "subckt", "pins": [names in
                  the subckt's pin order, using inp/inn/out/vcc/vee],
                  "dialect"?: "pspice"} (eng.sim.models resolves one)}]
    in*, out*   the driven and the read node
    in_n        a second driven node for a balanced source: in gets
                +1/2 and in_n -1/2 of the drive (each behind rs), so the
                gain is per volt of differential input (a DAC's
                differential output into a difference amplifier)
    drive       "voltage" (default) or "current" (a TIA: gain in dB ohm)
    rs          source resistance in ohm (0); its noise counts
    ac_ground   nodes that are AC ground (supply rails, a mid-rail
                reference); gnd / agnd / 0 always are
    rails       {node: volts} DC levels for a vendor model's supplies
                (they stay AC ground); "vcc" / "vee" name an op-amp's pins
    f_ref       where the pass-band gain is read (default: the flat end of
                the sweep, see eng.sim.post.band_edges)
    f_start, f_stop, ppd   the sweep (1 Hz; 10 x the largest gbw capped
                at 1 GHz, or 100 MHz with no op-amp; 40 points per decade)
    noise_band  [f_lo, f_hi] for noise_rms (the sweep)
    points      [{"f", "name", "min_db"?, "max_db"?}]
    bounds      {"gain_db": [lo, hi], "f_hi_hz": [lo, hi], "f_lo_hz":
                 [lo, hi], "peak_db_max", "noise_max_v", "pm_min",
                 "swing_v"}; any end may be None
    vin_pk      input amplitude (V or A peak) for out_pk
    temps       [t_min, t_max] (default [-40, 85])
    tolerance   eng.sim.bench "tolerance" ({"analysis": "wca", "mc": 200})

Default bounds when the caller gives none: gain within 1 dB of its own
nominal over tolerance (a spread check, not a target), peaking under 3 dB,
op-amp phase margin over 45 degrees. Each default is listed in "assumed".
"""
from __future__ import annotations

import math

from eng.sim.blocks._common import (Defaults, K_B, T_27, Net,
                                    ident as _ident, passives, tol_entry)


def _flicker(r, node, en, lf_pp):
    """Lines adding 1/f noise in series with node, giving {r}_q.

    lf_pp is the datasheet's 0.1 to 10 Hz noise, V peak to peak (6.6 rms).
    What the flat en does not account for in that band is the 1/f part:
    A ln(10 / 0.1) = rms^2 - en^2 (10 - 0.1). SPICE has 1/f noise only in
    devices, so a diode carrying 1 A makes it (KF / f), and a small mirror
    gain g reads it, which leaves the diode's own shot noise far below en.
    The capacitor is the noise current's return path round the bias source."""
    a = (lf_pp / 6.6) ** 2 - en * en * 9.9
    if a <= 0:
        return [f"V{r}q {node} {r}_q DC 0"]
    a /= math.log(100)
    g = 1e-3
    return [f"Ilf{r} 0 {r}_f DC 1",
            f"Clf{r} {r}_f 0 1e9",
            f"Dlf{r} {r}_f {r}_g dlf_{r}",
            f"Vlf{r} {r}_g 0 DC 0",
            f".model dlf_{r} D(IS=1e-12 N=1 KF={a / g ** 2:.6g} AF=1)",
            f"Hlf{r} {node} {r}_h Vlf{r} {g:g}",
            f"Vlo{r} {r}_h {r}_q DC {-g:g}"]


def _opamp_generic(o, r, nd, params, tol, d, assumed_tol):
    """Lines for the generic op-amp; r is its sanitized ref."""
    gbw = float(o["gbw_hz"])
    a0 = 10 ** (float(d(o, "a0_db", 100, "open-loop gain")) / 20)
    params[f"gbw_{r}"] = gbw
    params[f"a0_{r}"] = a0
    params[f"ro_{r}"] = float(d(o, "ro_ohm", 50, "output resistance"))
    gt = o.get("gbw_tol")
    tol[f"gbw_{r}"] = tol_entry(gt if gt is not None else 0.3,
                                "GBW spread" if gt is not None else
                                "typical-only GBW: process spread",
                                gt is None)
    if gt is None:
        assumed_tol.append(f"{o['ref']} gbw_tol = 0.3 (datasheets give "
                           "GBW typical only)")
    en = float(d(o, "en", 10e-9, "input voltage noise V/rtHz"))
    inn = float(d(o, "in", 1e-12, "input current noise A/rtHz"))
    p, n, out = nd(o["inp"]), nd(o["inn"]), nd(o["out"])
    lines = [f"* {o['ref']}: generic op-amp"]
    pin = p
    if en > 0:
        params[f"rn_{r}"] = en * en / (4 * K_B * T_27)
        lines.append(f"Rn{r} {p} {r}_p {{rn_{r}}} dtemp={{27-t_amb}}")
        pin = f"{r}_p"
        lf = o.get("en_lf_pp")
        if lf is None:
            d(o, "en_lf_pp", 0, "no 1/f noise: V p-p, 0.1 to 10 Hz")
        else:
            lines += _flicker(r, pin, en, float(lf))
            pin = f"{r}_q"
    lines += [f"G{r} 0 {r}_a {pin} {n} 1",
              f"Ra{r} {r}_a 0 {{a0_{r}}} noisy=0",
              f"Ca{r} {r}_a 0 {{1/(6.283185307179586*gbw_{r})}}"]
    last = f"{r}_a"
    if o.get("fp2_hz"):
        params[f"fp2_{r}"] = float(o["fp2_hz"])
        lines += [f"G{r}b 0 {r}_b {r}_a 0 1",
                  f"Rb{r} {r}_b 0 1 noisy=0",
                  f"Cb{r} {r}_b 0 {{1/(6.283185307179586*fp2_{r})}}"]
        last = f"{r}_b"
    lines += [f"E{r} {r}_x 0 {last} 0 1",
              f"Vi{r} {r}_x {r}_y DC 0 AC {{inj_{r}}}",
              f"Ro{r} {r}_y {out} {{ro_{r}}} noisy=0"]
    if inn > 0:
        params[f"ri_{r}"] = 4 * K_B * T_27 / (inn * inn)
        for side, node in (("p", p), ("n", n)):
            if node == "0":
                continue
            lines += [f"Ri{side}{r} {r}_i{side} 0 {{ri_{r}}} "
                      "dtemp={27-t_amb}",
                      f"Vx{side}{r} {r}_i{side} 0 0",
                      f"F{side}{r} 0 {node} Vx{side}{r} 1"]
    return lines


def _opamp_vendor(o, r, nd):
    m = o["model"]
    pins = []
    for pin in m["pins"]:
        pl = str(pin).lower()
        if pl == "out":
            pins.append(f"{r}_x")
        elif pl in ("inp", "inn"):
            pins.append(nd(o[pl]))
        elif pl in ("vcc", "vee", "v+", "v-"):
            key = {"v+": "vcc", "v-": "vee"}.get(pl, pl)
            pins.append(nd(o.get(key, key)))
        else:
            pins.append(nd(o.get(pl, f"{r}_{_ident(pl)}")))
    return [f"* {o['ref']}: vendor model {m.get('subckt')}",
            f".include \"{m['lib']}\"",
            f"X{r} {' '.join(pins)} {m['subckt']}",
            f"Vi{r} {r}_x {r}_y DC 0 AC {{inj_{r}}}",
            f"Ro{r} {r}_y {nd(o['out'])} 1e-3 noisy=0"]


def _vendor_mid(p: dict, net, nd):
    """(op-amp, volts midway between its supplies, low supply, high
    supply) for the first vendor op-amp, or None (no vendor op-amp, or a
    supply with no known level). A missing vcc/vee key names the node the
    model's pin is wired to, as in _opamp_vendor. Call it before net.gnd
    moves."""
    o = next((o for o in p.get("opamps", []) if o.get("model")), None)
    if o is None:
        return None

    def level(key):
        n = nd(o.get(key, key))
        if n == "0":
            return 0.0
        v = net.rails.get(n.removeprefix("r_"))
        return None if v is None else float(v)
    hi, lo = level("vcc"), level("vee")
    if hi is None or lo is None:
        return None
    return o, (hi + lo) / 2, lo, hi


def _bias_input(p: dict, vm, dd) -> dict:
    """A vendor model has rails, so its operating point matters: with no
    vin_dc given, the source sits midway between the first vendor op-amp's
    supplies (a single-supply stage's input at 0 V would park the output on
    a rail and read as no gain). The generic model is linear and needs
    none."""
    if p.get("vin_dc") is not None or vm is None:
        return p
    o, mid = vm[:2]
    if mid:
        dd.assumed.append(f"input DC = {mid:g} V, midway between "
                          f"{o['ref']}'s supplies (no vin_dc given)")
    return {**p, "vin_dc": mid}


def _ground_shift(p: dict, vm, net, nd) -> tuple[list[str], list]:
    """(deck lines, fallback edits) that put the first vendor op-amp's
    mid-supply at SPICE's 0 V: the board's ground moves to g_s at -mid,
    and every op-amp signal node starts its operating-point search at 0 V
    (.nodeset). Vendor models (OPAx134, OPA161x) find no operating
    point, or a false one with the output hundreds of volts past its
    rail, when a single-supply stage floats mid-rail volts above SPICE's
    ground; split around 0 V they solve. Only the DC levels move, so AC,
    noise and loop results are the same. Some models solve unshifted and
    not shifted at a corner (OPA1678 at 5 V, one temperature), so the
    edits undo both lines for the bench's last try (spec "fallback"),
    which _guard checks for a false point. The deck's Vgs line shows the
    shift. Call it before any deck line is built."""
    if vm is None:
        return [], []
    mid = vm[1]
    lines = []
    if mid:
        net.gnd = "g_s"
        lines.append(f"Vgs g_s 0 DC {-mid:.12g}")
    seen = []
    for o in p.get("opamps", []):
        if not o.get("model"):
            continue
        r = _ident(o["ref"])
        for n in (nd(o["inp"]), nd(o["inn"]), nd(o["out"]), f"{r}_x",
                  f"{r}_y"):
            if n not in seen and n not in ("0", net.gnd) \
                    and not n.startswith("r_"):
                seen.append(n)
    if seen:
        lines.append(".nodeset " + " ".join(f"v({n})=0" for n in seen))
    edits = [[ln, "Vgs g_s 0 DC 0" if ln.startswith("Vgs ") else "*"]
             for ln in lines]
    return lines, edits


def _guard(vm) -> list[dict]:
    """The fallback's check that an unshifted deck did not converge to a
    false point: the first vendor op-amp's output inside its rails, with
    0.5 V for a model's output stage (OPA134 unshifted converges with its
    output at 496 V and no error)."""
    o, _, lo, hi = vm
    return [{"vector": f"v({_ident(o['ref'])}_x)", "min": lo - 0.5,
             "max": hi + 0.5}]


def _op_guard(p: dict, nd) -> list[dict]:
    """Each vendor op-amp's input pair within 50 mV at the operating
    point: in linear operation they sit an offset apart (a few mV; TL07x
    is 13 mV at most over temperature), while a vendor model's false DC
    point leaves them 0.1-0.5 V apart (OPA1678, #1699). A stage the
    design itself saturates fails it too, and reads as an error rather
    than as gain."""
    out = []
    for o in p.get("opamps", []):
        if o.get("model"):
            a, b = nd(o["inp"]), nd(o["inn"])
            out.append({"vector": "0" if a == "0" else f"v({a})",
                        "minus": "0" if b == "0" else f"v({b})",
                        "min": -0.05, "max": 0.05,
                        "why": f"{o['ref']} inputs (+ less -)"})
    return out


def bench(p: dict) -> dict:
    dd = Defaults(p)

    def d(obj, key, default, why):
        if obj.get(key) is not None:
            return obj[key]
        dd.assumed.append(f"{obj.get('ref', '?')} {key} = {default:g} "
                          f"({why})")
        return default

    net = Net(p.get("ac_ground"), p.get("rails"))
    nd = net.node
    params: dict = {}
    tol: dict = {}
    tc: dict = {}
    vm = _vendor_mid(p, net, nd)
    shift, unshift = _ground_shift(p, vm, net, nd)
    g = net.gnd
    lines: list[str] = []
    lines += passives(p.get("parts", []), nd, dd, params, tol, tc)
    if not lines:
        raise ValueError("a stage needs parts")
    models = []
    for o in p.get("opamps", []):
        r = _ident(o["ref"])
        params[f"inj_{r}"] = 0.0
        if o.get("model"):
            lines += _opamp_vendor(o, r, nd)
            models.append({"ref": o["ref"], "mpn": o.get("mpn", ""),
                           "source": "vendor",
                           "model": o["model"].get("subckt"),
                           "lib": str(o["model"].get("lib")),
                           "sha256": o["model"].get("sha256")})
        else:
            if o.get("gbw_hz") is None:
                raise ValueError(f"{o['ref']}: gbw_hz (or a vendor model)")
            assumed_tol: list = []
            lines += _opamp_generic(o, r, nd, params, tol, d, assumed_tol)
            dd.assumed += assumed_tol
            models.append({"ref": o["ref"], "mpn": o.get("mpn", ""),
                           "source": "generic",
                           "model": "linear op-amp: gbw, a0, ro, en, in"})
    for rail, v in net.rails.items():
        lines.append(f"Vr_{rail} r_{rail} {g} DC {v:.12g}")
    lines += shift
    n_in, n_out = nd(p["in"]), nd(p["out"])
    if n_in in ("0", g) or n_out in ("0", g):
        raise ValueError("in and out must not be ground")
    current = p.get("drive", "voltage") == "current"
    rs = float(p.get("rs") or 0)
    p = _bias_input(p, vm, dd)
    params["ac_in"] = 1.0
    if p.get("in_n") is not None and not current:
        n_inn = nd(p["in_n"])
        if n_inn in ("0", g, n_in):
            raise ValueError("in_n must be another node, not ground")
        params["ac_in"] = 0.5
        src = []
        for nm, node, ph in (("Vsrc", n_in, ""), ("Vsrcn", n_inn, " 180")):
            tgt = f"n_{nm}_" if rs else node
            src.append(f"{nm} {tgt} {g} DC {p.get('vin_dc', 0):.12g} "
                       f"AC {{ac_in}}{ph}")
            if rs:
                src.append(f"R{nm} {tgt} {node} {rs:.12g}")
    elif current:
        src = [f"Isrc {g} {n_in} DC 0 AC {{ac_in}}"]
        if rs:
            src.append(f"Rsrc {n_in} {g} {rs:.12g}")
    elif rs:
        src = [f"Vsrc n_src_ {g} DC {p.get('vin_dc', 0):.12g} AC {{ac_in}}",
               f"Rsrc n_src_ {n_in} {rs:.12g}"]
    else:
        src = [f"Vsrc {n_in} {g} DC {p.get('vin_dc', 0):.12g} AC {{ac_in}}"]
    srcname = "Isrc" if current else "Vsrc"
    gbws = [float(o["gbw_hz"]) for o in p.get("opamps", [])
            if o.get("gbw_hz")]
    f0 = float(dd.get("f_start", 1.0, "sweep start"))
    f1 = float(dd.get("f_stop", min(1e9, 10 * max(gbws)) if gbws else 1e8,
                      "sweep stop"))
    ppd = int(p.get("ppd", 40))
    nb = p.get("noise_band") or [f0, f1]
    if not p.get("noise_band"):
        dd.assumed.append(f"noise band = the sweep, {f0:g} to {f1:g} Hz")
    body = "\n".join(src + lines)
    ac = [body, f".ac dec {ppd} {f0:.12g} {f1:.12g}"]
    for pt in p.get("points", []):
        ac.append(f".meas ac g_{_ident(pt['name'])} find vdb({n_out}) "
                  f"at={float(pt['f']):.12g}")
    noise = [body, f".noise v({n_out}) {srcname} dec {ppd} "
                   f"{float(nb[0]):.12g} {float(nb[1]):.12g}"]
    band = {"vector": f"v({n_out})", "drop_db": 3.0}
    if p.get("f_ref") is not None:
        band["f_ref"] = float(p["f_ref"])
    analyses = [
        {"name": "ac", "deck": "\n".join(ac),
         "vectors": ["frequency", f"v({n_out})"],
         "post": [{"band": band, "name": "ac"}]
         + ([{"expr": f"{float(p['vin_pk']):.12g} * "
                      "10**((ac_gain_db + ac_peak_db)/20)",
              "name": "out_pk"}] if p.get("vin_pk") else [])},
        {"name": "noise", "deck": "\n".join(noise),
         "vectors": ["onoise_total"],
         "post": [{"value": {"vector": "onoise_total"},
                   "name": "noise_rms"}]}]
    for o in p.get("opamps", []):
        r = _ident(o["ref"])
        loop = [body.replace("AC {ac_in}", "AC 0").replace(
            f"AC {{inj_{r}}}", "AC 1"),
            f".ac dec {ppd} {f0:.12g} {f1:.12g}"]
        analyses.append(
            {"name": f"loop_{r}", "deck": "\n".join(loop),
             "vectors": ["frequency", f"v({r}_x)", f"v({r}_y)"],
             "post": [{"loop": {"ret": f"v({r}_x)", "inj": f"v({r}_y)"},
                       "name": f"{r}_loop"}]})
    bounds = _bounds(p, dd)
    if any((o.get("model") or {}).get("dialect") == "pspice"
           for o in p.get("opamps", [])):
        for an in analyses:
            an["ngbehavior"] = "psa"
    return {
        "id": p.get("id", f"{p.get('ref', 'stage')}:stage"),
        "kind": "stage", "analyses": analyses, "params": params,
        "tol": tol, "tc": tc,
        "temps": p.get("temps", [-40, 85]),
        "tolerance": p.get("tolerance", {"analysis": "wca", "mc": 200}),
        "bounds": bounds, "models": models, "assumed": dd.assumed,
        **({"op_guard": guard} if (guard := _op_guard(p, nd)) else {}),
        **({"fallback": {"edits": unshift, "guard": _guard(vm),
                         "why": "deck ground back at SPICE 0 V, no "
                         ".nodeset"}} if unshift else {}),
    }


def _bounds(p, dd) -> list[dict]:
    b = p.get("bounds") or {}
    out = []

    def rng(key, measure, why):
        lo, hi = (b.get(key) or [None, None])
        if lo is not None or hi is not None:
            out.append({"measure": measure, "min": lo, "max": hi,
                        "why": why})

    if b.get("gain_db") is None:
        dd.assumed.append("gain bound = nominal +- 1 dB (no target given: "
                          "a spread check)")
        out.append({"measure": "ac_gain_db", "min": "ac_gain_db - 1",
                    "max": "ac_gain_db + 1",
                    "why": "gain within 1 dB of nominal over tolerance"})
    else:
        rng("gain_db", "ac_gain_db", "pass-band gain")
    rng("f_hi_hz", "ac_f_hi_hz", "upper -3 dB edge")
    rng("f_lo_hz", "ac_f_lo_hz", "lower -3 dB edge")
    pk = b.get("peak_db_max")
    if pk is None:
        pk = 3.0
        dd.assumed.append("peak_db_max = 3 (more peaking means Q over 1.6 "
                          "or a marginal op-amp loop; give it for a "
                          "designed peak)")
    out.append({"measure": "ac_peak_db", "max": pk,
                "why": "peaking above the pass band"})
    if b.get("noise_max_v") is not None:
        out.append({"measure": "noise_rms", "max": b["noise_max_v"],
                    "why": "output noise over the band"})
    if b.get("swing_v") is not None and p.get("vin_pk"):
        out.append({"measure": "out_pk", "max": b["swing_v"],
                    "why": "output peak inside the op-amp's swing"})
    pm = b.get("pm_min", 45.0)
    for o in p.get("opamps", []):
        r = _ident(o["ref"])
        out.append({"measure": f"{r}_loop_pm_deg", "min": pm,
                    "why": f"{o['ref']} loop phase margin"})
    for pt in p.get("points", []):
        if pt.get("min_db") is not None or pt.get("max_db") is not None:
            out.append({"measure": f"g_{_ident(pt['name'])}",
                        "min": pt.get("min_db"), "max": pt.get("max_db"),
                        "why": f"gain at {pt['f']:g} Hz"})
    return out

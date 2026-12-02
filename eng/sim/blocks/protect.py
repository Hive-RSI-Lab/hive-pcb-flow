"""Protection testbench: a clamp network under IEC surge and ESD pulses.

Parent: a nonlinear shunt network driven by a standard current pulse
Domains: safety

In full: a nonlinear shunt network driven by a standard current
pulse, read at the node it protects. A TVS diode, an ESD array, a zener,
a series resistor or ferrite and the protected pin's own internal diodes
are all instances; the bench knows none of their topologies, only the
parts list, the stimulus, the line node and the protected node.

Stimuli (each run at + and - polarity, its own analysis):
    esd     IEC 61000-4-2 contact discharge: the standard's two-Heidler
            current (Ed.2 Annex B: 3.75 A/kV peak at 0.8 ns, 2 A/kV at
            30 ns, 1 A/kV at 60 ns) with the generator's 330 ohm in
            parallel; the level in kV
    surge   IEC 61000-4-5 combination wave as a Norton source: the
            standard's analytic 8/20 us short-circuit current (Ed.3
            Annex A), peak kV / z, with z in parallel. Exact for the
            short-circuit current the clamp sees when it clamps well below
            the open-circuit voltage; a clamp near the open-circuit
            voltage sees an 8/20 voltage instead of 1.2/50 (the real
            generator's open-circuit shape), which overstates the energy
            it turns away. z: 2 ohm (power line to line), 12 ohm (line to
            earth), 42 ohm (unshielded signal line, through the 40 ohm
            coupling resistor)

A clamp is a SPICE diode fitted to its datasheet: breakdown vbr at it,
dynamic resistance from the clamp voltage at the rated pulse current,
(vc - vbr_max) / ipp, and junction capacitance cj. At ipp the model's
clamp sits about n Vt ln(ipp / it) above the datasheet's vc (the diode's
own knee on top of the line), a few tenths of a volt: a little
pessimistic, never optimistic. Bidirectional parts are
two such diodes in anti-series. Each sits behind l_pkg (package plus the
trace and via to ground), which sets the ESD overshoot: L di/dt at 30 A per
ns is volts per nH.

The protected pin is a capacitance plus, when it has a rail, the IC's own
ESD diodes to the rail and to ground, with on-resistance r_on; the rail is
held at its DC level, so supply pumping is not modelled. Under ESD the
pin's share of the current is set by r_on against the clamp's dynamic
resistance and the trace inductance between them (give it as an L in
parts), so without the IC's own r_on (from its TLP curve) the pin's ESD
voltage and current are reported, not judged: a guessed r_on fails every
directly connected array whose breakdown is above rail + 0.7 V. A DC
absolute maximum is not an ESD limit either, so under ESD the pin is judged
by its current against its HBM rating, and its voltage only by vmax_esd.

p keys (SI units; * = required):
    line*       the node the pulse enters (the connector pin)
    protected*  {"node"*, "rail" (volts; None for a supply input), "vmax",
                 "vmin" (absolute maxima: default rail + 0.3 / -0.3),
                 "c" (5 pF), "r_on" (the pin diodes' on-resistance, ohm,
                 from the IC's TLP curve; 1 ohm and ESD not judged when
                 absent), "vmax_esd" (the pin's ESD voltage limit, TLP
                 failure voltage), "i_max" (0.1 A, the JESD78 latch-up current
                 the pin's diodes may carry through a surge), "hbm_kv" (2:
                 the pin's HBM rating, whose 1.5 kohm peak current, kV / 1.5
                 A, bounds the pin's diode current under ESD), "ref"}
    clamps*     [{"ref", "nodes": [cathode, anode], "vbr" (nominal at it)
                  or "vbr_min" / "vbr_max", "it" (1 mA), "vc", "ipp"
                  (the 8/20 rating vc is given at), "cj", "bidir", "vrwm",
                  "l_pkg" (1 nH), "esd_kv" (its rated contact level),
                  "tc_ppm" (1000: breakdown rises about 0.1 %/K)}]
    parts       R / C / L between nodes (series resistors, ferrites as L,
                filter caps), as in eng.sim.blocks.stage
    esd         {"kv": 8} or None to skip; surge {"kv": 0.5, "z": 2} or None
    v_work      the line's highest working voltage: the clamp's vrwm must
                stand it off
    temps       [t_min, t_max] (default [-40, 85])
    tolerance   eng.sim.bench "tolerance" (default {"analysis": "wca"})

Measures (s = esd or surge): s_vpin_max and s_vpin_min (the protected
node, + and - pulse), s_vline_max, s_<clamp>_ipk (the larger of either
polarity's peak), s_iic_pk (the protected pin's diodes), and
<clamp>_esd_margin_kv (its rated level less the test level) and
<clamp>_standoff = vrwm - v_work. Bounds: under surge vpin within [vmin,
vmax] and the pin's diode current under i_max; under ESD, with r_on given,
the pin's diode current under its HBM current and vpin under vmax_esd when
given; each clamp's surge current under its ipp, both margins at or above
0.
"""
from __future__ import annotations

import math

from eng.sim.blocks._common import Defaults, Net, ident, passives, tol_entry

# IEC 61000-4-2 Ed.2 Annex B, at 4 kV: i(t) = I1/k1 h(t/t1) e^(-t/t2) +
# I2/k2 h(t/t3) e^(-t/t4), h(x) = x^n / (1 + x^n)
_ESD = dict(t1=1.1e-9, t2=2e-9, t3=12e-9, t4=37e-9, i1=16.6, i2=9.3, n=1.8)
# IEC 61000-4-5 Ed.3 Annex A short-circuit current: (t/t1)^3 e^(-t/t2),
# normalised here to a peak of 1 (the peak is at t = 3 t2)
_SURGE = dict(t1=3.911e-6, t2=3.913e-6)


def _esd_expr() -> str:
    e = _ESD
    k1 = math.exp(-e["t1"] / e["t2"] * (e["n"] * e["t2"] / e["t1"])
                  ** (1 / e["n"]))
    k2 = math.exp(-e["t3"] / e["t4"] * (e["n"] * e["t4"] / e["t3"])
                  ** (1 / e["n"]))

    def term(i, k, ta, tb):
        x = f"pwr(time/{ta:.6g},{e['n']})"
        return f"{i / k:.8g}*{x}/(1+{x})*exp(-time/{tb:.6g})"
    return (f"{term(e['i1'], k1, e['t1'], e['t2'])}+"
            f"{term(e['i2'], k2, e['t3'], e['t4'])}")


def _surge_expr() -> str:
    t1, t2 = _SURGE["t1"], _SURGE["t2"]
    norm = (3 * t2 / t1) ** 3 * math.exp(-3)
    x = f"(time/{t1:.6g})"
    return f"{x}*{x}*{x}*exp(-time/{t2:.6g})/{norm:.8g}"


_DIODE_VF = 0.54  # a diode at 1 mA with IS 1e-12: vt ln(1e-3 / 1e-12)


def _clamp(c, nd, dd, params, tol, tc) -> tuple[list[str], dict]:
    r = ident(c["ref"])
    k, a = (nd(x) for x in c["nodes"])
    lo, hi = c.get("vbr_min"), c.get("vbr_max")
    if c.get("vbr") is not None:
        vbr = float(c["vbr"])
    elif lo is not None and hi is not None:
        vbr = (float(lo) + float(hi)) / 2
    elif lo is not None:
        vbr = float(lo) * 1.05
        dd.assumed.append(f"{c['ref']} vbr = 1.05 vbr_min (no max given)")
    else:
        raise ValueError(f"{c['ref']}: vbr or vbr_min")
    vbr_max = float(hi) if hi is not None else vbr
    if lo is not None and hi is not None:
        tol[f"vbr_{r}"] = {"lo": float(lo), "hi": float(hi),
                           "source": "datasheet VBR min / max"}
    elif lo is not None:
        tol[f"vbr_{r}"] = {"lo": float(lo), "hi": vbr,
                           "source": "datasheet VBR min, max assumed"}
    if c.get("vc") is not None and c.get("ipp"):
        rd = max(1e-3, (float(c["vc"]) - vbr_max) / float(c["ipp"]))
    else:
        rd = 0.5
        dd.assumed.append(f"{c['ref']} dynamic resistance = 0.5 ohm "
                          "(no vc at ipp)")
    it = float(c.get("it") or 1e-3)
    bidir = bool(c.get("bidir"))
    cj = float(c.get("cj") or 0)
    if not c.get("cj"):
        dd.assumed.append(f"{c['ref']} cj = 0 (none given)")
    lpk = c.get("l_pkg")
    if lpk is None:
        lpk = 1e-9
        dd.assumed.append(f"{c['ref']} l_pkg = 1 nH (package, trace and "
                          "via to ground)")
    ppm = c.get("tc_ppm")
    if ppm is None:
        ppm = 1000.0
        dd.assumed.append(f"{c['ref']} breakdown tc = 1000 ppm/K")
    params[f"vbr_{r}"] = vbr
    params[f"rd_{r}"] = rd
    params[f"lpk_{r}"] = float(lpk)
    tc[f"vbr_{r}"] = float(ppm)
    # each diode of a bidirectional pair carries vbr less the other's vf
    bv = f"{{vbr_{r}-{_DIODE_VF}}}" if bidir else f"{{vbr_{r}}}"
    rs = f"{{rd_{r}/2}}" if bidir else f"{{rd_{r}}}"
    model = (f".model dc_{r} D(IS=1e-12 N=1 BV={bv} IBV={it:.6g} RS={rs} "
             f"CJO={cj:.6g} TT=0)")
    lines = [f"* {c['ref']}: clamp, {'bi' if bidir else 'uni'}directional",
             model,
             f"Lp{r} {k} {r}_l {{lpk_{r}}}",
             f"Vs{r} {r}_l {r}_s 0"]
    if bidir:
        lines += [f"D{r}a {r}_m {r}_s dc_{r}", f"D{r}b {r}_m {a} dc_{r}"]
    else:
        lines.append(f"D{r} {a} {r}_s dc_{r}")
    info = {"ref": c["ref"], "r": r, "bidir": bidir, "vbr": vbr, "rd": rd}
    return lines, info


def bench(p: dict) -> dict:
    dd = Defaults(p)
    prot = dict(p["protected"])
    rail = prot.get("rail")
    net = Net(p.get("ac_ground"))
    nd = net.node
    params: dict = {}
    tol: dict = {}
    tc: dict = {}
    lines = passives(p.get("parts", []), nd, dd, params, tol, tc)
    infos = []
    for c in p.get("clamps") or []:
        cl, info = _clamp(c, nd, dd, params, tol, tc)
        lines += cl
        infos.append((c, info))
    if not infos:
        raise ValueError("a protection bench needs clamps")
    n_line, n_pin = nd(p["line"]), nd(prot["node"])
    if "0" in (n_line, n_pin):
        raise ValueError("line and protected node must not be ground")
    cin = prot.get("c")
    if cin is None:
        cin = 5e-12
        dd.assumed.append("protected pin c = 5 pF")
    lines.append(f"Cpin {n_pin} 0 {float(cin):.6g}")
    r_on = prot.get("r_on")
    if rail is not None:
        params["vrail"] = float(rail)
        lines += [f".model dic D(IS=1e-14 N=1 RS={float(r_on or 1):g})",
                  f"Vic {n_pin} pin_s 0",
                  "Dichi pin_s pin_r dic", "Diclo 0 pin_s dic",
                  "Vrail pin_r 0 DC {vrail}"]
        if r_on is None:
            dd.assumed.append("protected pin's ESD diodes: generic, IS "
                              "1e-14, RS 1 ohm, rail held at its level; "
                              "its ESD voltage and current are reported, "
                              "not judged (give r_on from its TLP curve)")
    vmax, vmin = prot.get("vmax"), prot.get("vmin")
    if vmax is None and rail is not None:
        vmax = float(rail) + 0.3
        dd.assumed.append(f"protected vmax = rail + 0.3 = {vmax:g} V")
    if vmin is None:
        vmin = -0.3 if rail is not None else None
        if vmin is not None:
            dd.assumed.append("protected vmin = -0.3 V")
    body = "\n".join(lines)
    stims = {}
    esd = p.get("esd", {"kv": 8})
    if "esd" not in p:
        dd.assumed.append("esd = 8 kV contact (IEC 61000-4-2 level 4)")
    if esd:
        params["esd_kv"] = float(esd["kv"])
        tol["esd_kv"] = tol_entry([0.0, 0.15], "61000-4-2 generator: "
                                  "peak current +-15%")
        stims["esd"] = (f"Bstim 0 {n_line} I={{pol*esd_kv/4*("
                        f"{_esd_expr()})}}\nRgen {n_line} 0 330",
                        ".tran 20p 150n 0 20p")
    surge = p.get("surge", {"kv": 0.5, "z": 2})
    if "surge" not in p:
        dd.assumed.append("surge = 0.5 kV into 2 ohm (IEC 61000-4-5 "
                          "level 1; set it from the product standard)")
    if surge:
        z = float(surge.get("z", 2))
        params["surge_kv"] = float(surge["kv"])
        params["surge_z"] = z
        tol["surge_kv"] = tol_entry([0.0, 0.10], "61000-4-5 generator: "
                                    "peak +-10%")
        stims["surge"] = (f"Bstim 0 {n_line} I={{pol*surge_kv*1000/surge_z"
                          f"*({_surge_expr()})}}\nRgen {n_line} 0 "
                          "{surge_z}", ".tran 20n 80u 0 20n")
    if not stims:
        raise ValueError("no stimulus: give esd or surge")
    analyses = []
    bounds = []
    for s, (src, tran) in stims.items():
        for pol, sign in (("p", 1), ("n", -1)):
            m = [f".param pol={sign}", src, body, tran]
            agg = "MAX" if sign > 0 else "MIN"
            m.append(f".meas tran {s}_vpin_{pol} {agg} v({n_pin})")
            if sign > 0:
                m.append(f".meas tran {s}_vline_max MAX v({n_line})")
            for _, info in infos:
                r = info["r"]
                m.append(f".meas tran {s}_{r}_i{pol} {agg} i(vs{r})")
            if rail is not None:
                m.append(f".meas tran {s}_iic_{pol} {agg} i(vic)")
            post = []
            if sign < 0:
                post = [{"expr": f"max({s}_{i['r']}_ip, -{s}_{i['r']}_in)",
                         "name": f"{s}_{i['r']}_ipk"} for _, i in infos]
                if rail is not None:
                    post.append({"expr": f"max({s}_iic_p, -{s}_iic_n)",
                                 "name": f"{s}_iic_pk"})
            analyses.append({"name": f"{s}_{pol}", "deck": "\n".join(m),
                             "vectors": [], "post": post, "timeout": 60})
        judged = s == "surge" or (rail is not None and r_on is not None)
        if s == "esd":
            vhi = prot.get("vmax_esd") if judged else None
            vlo = -float(prot["vmax_esd"]) if vhi is not None else None
        else:
            vhi, vlo = vmax, vmin
        if vhi is not None:
            bounds.append({"measure": f"{s}_vpin_p", "max": float(vhi),
                           "why": f"{s}: protected node under its "
                                  + ("ESD limit" if s == "esd" else
                                     "absolute maximum")})
        elif s == "surge":
            dd.assumed.append("protected vmax not given: the clamp voltage "
                              "is reported, not judged")
        if vlo is not None:
            bounds.append({"measure": f"{s}_vpin_n", "min": float(vlo),
                           "why": f"{s}: protected node above its "
                                  + ("ESD limit" if s == "esd" else
                                     "absolute minimum")})
        if rail is not None and judged:
            if s == "esd":
                hbm = prot.get("hbm_kv")
                if hbm is None:
                    hbm = 2.0
                    dd.assumed.append("protected pin HBM 2 kV: its diodes "
                                      "carry 1.33 A of ESD")
                imax = float(hbm) / 1.5
            else:
                imax = prot.get("i_max")
                if imax is None:
                    imax = 0.1
                    dd.assumed.append("protected i_max = 0.1 A through a "
                                      "surge (JESD78 latch-up current)")
            bounds.append({"measure": f"{s}_iic_pk", "max": imax,
                           "why": f"{s}: current into the protected pin's "
                                  "own diodes"})
        for c, info in infos:
            if s == "surge" and c.get("ipp"):
                bounds.append({"measure": f"surge_{info['r']}_ipk",
                               "max": float(c["ipp"]),
                               "why": f"{c['ref']} 8/20 current under its "
                                      "rated ipp"})
    for c, info in infos:
        r = info["r"]
        if c.get("esd_kv") is not None and esd:
            # against the nominal test level: the generator's tolerance
            # is inside the part's rating test too
            params[f"esdm_{r}"] = float(c["esd_kv"]) - float(esd["kv"])
            analyses[0]["post"].append({"expr": f"esdm_{r}",
                                        "name": f"{r}_esd_margin_kv"})
            bounds.append({"measure": f"{r}_esd_margin_kv", "min": 0,
                           "why": f"{c['ref']} rated for the ESD level"})
        if c.get("vrwm") is not None and p.get("v_work") is not None:
            params[f"vrwm_{r}"] = float(c["vrwm"])
            params["v_work"] = float(p["v_work"])
            analyses[0]["post"].append({"expr": f"vrwm_{r} - v_work",
                                        "name": f"{r}_standoff"})
            bounds.append({"measure": f"{r}_standoff", "min": 0,
                           "why": f"{c['ref']} stands off the working "
                                  "voltage (else it leaks or conducts)"})
    models = [{"ref": c["ref"], "mpn": c.get("mpn", ""), "source": "generic",
               "model": f"diode fit: vbr {i['vbr']:.4g} V, rd "
                        f"{i['rd']:.3g} ohm"
                        + (", bidirectional" if i["bidir"] else "")}
              for c, i in infos]
    return {
        "id": p.get("id", f"{p.get('ref') or infos[0][0]['ref']}:protect"),
        "kind": "protect", "analyses": analyses, "params": params,
        "tol": tol, "tc": tc, "temps": p.get("temps", [-40, 85]),
        "tolerance": p.get("tolerance", {"analysis": "wca"}),
        "bounds": bounds, "models": models, "assumed": dd.assumed,
    }

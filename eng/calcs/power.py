"""Power calcs: converters, regulators, rails, start-up, energy storage.

Worked examples the tests pin: TI TPS54331 data sheet SLVS839H (Oct 2023)
section 8.2 (28 V -> 3.3 V, 3 A, 570 kHz buck: Lmin 5.7 uH, IL rms 3.01 A,
IL pk 3.47 A, dVin 143 mV, Cout(min) 5.8 uF, Rz 29.2 k, Cz 928 pF,
Cp 51 pF, R5/R6 10.2 k / 3.24 k -> 3.31 V).
"""
from __future__ import annotations

import math

from eng.calcs._registry import calc
from eng.units import e_nearest


def _pos(**kw) -> None:
    for k, v in kw.items():
        if v is None or v <= 0:
            raise ValueError(f"{k} must be positive")


@calc("buck", parent="volt-second balance of a switched inductor",
      source="TI SLVA477C eq 1-9; TPS54331 SLVS839H eq 6-12, 8.2.2")
def buck(vin_max, vout, iout, fsw, l=None, ripple=0.3, l_derate=1.0,
         vin_min=None, eff=1.0, cin=None, cin_esr=0.0, cout=None, esr=0.0,
         fco=None):
    """Buck power stage, worst case at Vin_max.

    D = Vout / (Vin eff). Inductor ripple dIL = Vout (Vin_max - Vout) /
    (Vin_max fsw L l_derate) (l_derate: the fraction of L left at current,
    TPS54331 eq 9 uses 0.8); with no L, l_for_ripple_h is the L that gives
    dIL = ripple * Iout (eq 8). IL rms = sqrt(Iout^2 + dIL^2/12), pk = Iout
    + dIL/2. Input: rms ripple current Iout sqrt(D(1-D)) at the D nearest
    0.5 in the input range; with cin, dVin = Iout 0.25 / (Cin fsw) +
    Iout ESR (eq 6). Output: dVout = dIL (ESR + 1/(8 fsw Cout)); with fco,
    the Cout that keeps the load pole below crossover 1/(2 pi Ro fco)
    (eq 12)."""
    _pos(vin_max=vin_max, vout=vout, iout=iout, fsw=fsw)
    if vout >= vin_max:
        raise ValueError("a buck needs vout < vin_max")
    vin_min = vin_min or vin_max
    d_max = min(1.0, vout / (vin_min * eff))
    d_min = vout / (vin_max * eff)
    l_min = vout * (vin_max - vout) / (vin_max * fsw * ripple * iout)
    l_use = l or l_min
    dil = vout * (vin_max - vout) / (vin_max * fsw * l_use * l_derate)
    d_w = min(max(0.5, d_min), d_max)
    out = {"d_min": d_min, "d_max": d_max, "l_for_ripple_h": l_min,
           "l_h": l_use, "dil_a": dil, "ripple_frac": dil / iout,
           "il_peak_a": iout + dil / 2,
           "il_rms_a": math.sqrt(iout ** 2 + dil ** 2 / 12),
           "cin_irms_a": iout * math.sqrt(d_w * (1 - d_w)),
           "cout_irms_a": dil / math.sqrt(12)}
    if cin:
        out["dv_in_v"] = iout * 0.25 / (cin * fsw) + iout * cin_esr
    if cout:
        out["dv_out_v"] = dil * (esr + 1.0 / (8 * fsw * cout))
    if fco:
        out["cout_min_fco_f"] = 1 / (2 * math.pi * (vout / iout) * fco)
    return out


@calc("boost", parent="volt-second balance of a switched inductor",
      source="TI SLVA372D eq 1-9")
def boost(vin_min, vout, iout, fsw, l=None, ripple=0.3, eff=0.9,
          ilim=None, cout=None, esr=0.0):
    """Boost power stage, worst case at Vin_min.

    D = 1 - Vin eff / Vout; inductor average current Iout / (1 - D);
    dIL = Vin D / (fsw L); with no L, the L that gives dIL = ripple * IL_avg.
    Switch limit: Iout_max = (Ilim - dIL/2)(1 - D). Output ripple
    dV = Iout D / (fsw Cout) + ESR (IL_avg + dIL/2)."""
    _pos(vin_min=vin_min, vout=vout, iout=iout, fsw=fsw)
    if vout <= vin_min:
        raise ValueError("a boost needs vout > vin_min")
    d = 1 - vin_min * eff / vout
    il_avg = iout / (1 - d)
    l_min = vin_min * d / (fsw * ripple * il_avg)
    l_use = l or l_min
    dil = vin_min * d / (fsw * l_use)
    out = {"d": d, "il_avg_a": il_avg, "l_for_ripple_h": l_min, "l_h": l_use,
           "dil_a": dil, "il_peak_a": il_avg + dil / 2}
    if ilim:
        out["iout_max_a"] = (ilim - dil / 2) * (1 - d)
        out["ilim_headroom"] = out["iout_max_a"] / iout - 1
    if cout:
        out["dv_out_v"] = iout * d / (fsw * cout) + esr * (il_avg + dil / 2)
    return out


@calc("pfm_boost", parent="energy balance of a switched inductor, one pulse "
      "at a time", source="TI TPS61040 SLVS413L eq 2, 3 and 7")
def pfm_boost(vin, vout, iout, l, cout, ipk, i_lo=None, t_delay=100e-9,
              t_off_min=400e-9, t_on_max=6e-6, vd=0.4, rds=0.0, dcr=0.0,
              esr=0.0, r1=None, r2=None, cff=0.0):
    """A boost without a clock (TPS61040 style), pulse by pulse.

    The switch closes when the divider's node falls under the reference, opens
    t_delay after the coil reaches ipk (or after t_on_max) and stays open at
    least t_off_min. The coil then empties through a diode of vd into cout.
    cff sits across the divider's upper resistor r1. The comparator has no
    delay and no hysteresis. Gives the ripple, the pulse rate and the coil's
    peak at iout; with i_lo, also how far the output leaves its average when
    the load jumps i_lo -> iout (step_dip_v) and back (step_ovs_v)."""
    _pos(vin=vin, vout=vout, iout=iout, l=l, cout=cout, ipk=ipk)
    if vout <= vin:
        raise ValueError("a boost needs vout > vin")
    r2 = r2 or 100e3
    r1 = r1 or 9 * r2
    div = r2 / (r1 + r2)
    vref, tau = vout * div, cff * r1 * r2 / (r1 + r2)
    s = {"v": vout, "x": 0.0, "i": 0.0, "on": False, "t": 0.0, "edge": -1.0,
         "trip": None}

    def run(load, pulses):
        """[(t, vout, dt)] over that many pulses, and the coil's peak."""
        trace, n, top = [], 0, 0.0
        while n < pulses:
            i = s["i"]
            dt = 5e-9 if s["on"] or i > 0 else 20e-9
            out = 0.0
            if s["on"]:
                i += (vin - i * (rds + dcr)) / l * dt
                if s["trip"] is None and i >= ipk:
                    s["trip"] = s["t"] + t_delay
                if (s["trip"] is not None and s["t"] >= s["trip"]
                        or s["t"] - s["edge"] >= t_on_max):
                    s.update(on=False, edge=s["t"], trip=None)
            elif i > 0:
                out = i
                i = max(i + (vin - i * dcr - vd - s["v"]) / l * dt, 0.0)
            s["i"], top = i, max(top, i)
            s["v"] += (out - load) / cout * dt
            pin = s["v"] + (out - load) * esr
            # x is the voltage on cff; the divider's node is what is left
            if tau:
                s["x"] += (pin * (1 - div) - s["x"]) / tau * dt
                node = pin - s["x"]
            else:
                node = pin * div
            s["t"] += dt
            trace.append((s["t"], pin, dt))
            if (not s["on"] and node < vref
                    and s["t"] - s["edge"] >= t_off_min):
                s.update(on=True, edge=s["t"], trip=None)
                n += 1
        return trace, top

    def mean(tr):
        return sum(v * d for _, v, d in tr) / sum(d for *_, d in tr)

    s["x"] = vout * (1 - div)
    out = {}
    if i_lo:
        run(i_lo, 10)
        before = mean(run(i_lo, 10)[0])
        out["step_dip_v"] = before - min(v for _, v, _ in run(iout, 60)[0])
    else:
        run(iout, 60)
    tr, top = run(iout, 40)
    vs = [v for _, v, _ in tr]
    out.update(ripple_pp_v=max(vs) - min(vs), il_peak_a=top,
               fsw_hz=40 / sum(d for *_, d in tr), vout_avg_v=mean(tr))
    if i_lo:
        out["step_ovs_v"] = (max(v for _, v, _ in run(i_lo, 10)[0])
                             - out["vout_avg_v"])
    return out


@calc("comp_type2", parent="type II compensator placed symmetrically about "
      "crossover (k factor)",
      source="TPS54331 SLVS839H eq 16-31")
def comp_type2(fco, vout, cout, pm, gm_ps, a_ea, roa, vref,
               esr=0.0, iout=None, pl_deg=None):
    """Type II compensation of a current-mode buck with a transconductance
    error amplifier (TPS54331 style).

    Phase loss of the output stage PL = atan(2 pi fco ESR Co) -
    atan(2 pi fco Ro Co), Ro = Vout / Iout (or give pl_deg); boost needed
    PB = PM - 90 - PL; k = tan(PB/2 + 45); Fz = fco / k, Fp = fco k;
    Rz = 2 pi fco Vout Co Roa / (gm_ps a_ea Vref) (gm_ps the power stage
    transconductance in A/V, a_ea the amplifier DC gain, Roa its output
    resistance); Cz = 1 / (2 pi Fz Rz), Cp = 1 / (2 pi Fp Rz)."""
    _pos(fco=fco, vout=vout, cout=cout, gm_ps=gm_ps, a_ea=a_ea, roa=roa,
         vref=vref)
    if pl_deg is None:
        if not iout:
            raise ValueError("give iout (for Ro) or pl_deg")
        ro = vout / iout
        pl_deg = math.degrees(math.atan(2 * math.pi * fco * esr * cout)
                              - math.atan(2 * math.pi * fco * ro * cout))
    pb = pm - 90 - pl_deg
    if not 0 < pb < 180:
        raise ValueError(f"phase boost {pb:.1f} deg is outside what a type "
                         "II network gives (0..180)")
    k = math.tan(math.radians(pb / 2 + 45))
    fz, fp = fco / k, fco * k
    rz = 2 * math.pi * fco * vout * cout * roa / (gm_ps * a_ea * vref)
    return {"pl_deg": pl_deg, "pb_deg": pb, "k": k, "fz_hz": fz, "fp_hz": fp,
            "rz_ohm": rz, "cz_f": 1 / (2 * math.pi * fz * rz),
            "cp_f": 1 / (2 * math.pi * fp * rz)}


@calc("fb", parent="voltage divider at a regulated reference node",
      source="TPS54331 SLVS839H eq 4-5, 8.2.2.3")
def fb(vref, r_top, r_bot=None, vout=None, r_tol=0.01, vref_tol=0.02,
       series=96):
    """Feedback divider: Vout = Vref (1 + Rtop/Rbot) and its worst-case
    corners with R and Vref at their tolerance edges. With vout and no
    r_bot, the exact r_bot_for_vout = Rtop Vref / (Vout - Vref) and its
    nearest E-series value."""
    _pos(vref=vref, r_top=r_top)
    out = {}
    if vout is not None:
        if vout <= vref:
            raise ValueError("vout must exceed vref")
        out["r_bot_for_vout_ohm"] = r_top * vref / (vout - vref)
        out["r_bot_e_ohm"] = e_nearest(out["r_bot_for_vout_ohm"], series)
        if r_bot is None:
            r_bot = out["r_bot_e_ohm"]
    if not r_bot:
        raise ValueError("give r_bot or vout")
    out["vout_v"] = vref * (1 + r_top / r_bot)
    out["vout_min_v"] = vref * (1 - vref_tol) * (
        1 + r_top * (1 - r_tol) / (r_bot * (1 + r_tol)))
    out["vout_max_v"] = vref * (1 + vref_tol) * (
        1 + r_top * (1 + r_tol) / (r_bot * (1 - r_tol)))
    if vout is not None:
        out["vout_err"] = out["vout_v"] / vout - 1
    return out


@calc("uvlo", parent="current balance at a comparator node with switched "
      "hysteresis current", source="TPS54331 SLVS839H eq 1-2, fig 7-1")
def uvlo(ven, i_pull, i_hys, vstart=None, vstop=None, r_top=None,
         r_bot=None):
    """Enable-pin UVLO with a pull-up current i_pull below threshold and
    i_pull + i_hys above it (TPS54331: 1 uA, 3 uA, 1.25 V).

    From thresholds: Rtop = (Vstart - Vstop) / i_hys,
    Rbot = Ven / ((Vstop - Ven)/Rtop + i_pull + i_hys). From resistors:
    Vstart = Ven + Rtop (Ven/Rbot - i_pull),
    Vstop = Vstart - Rtop i_hys."""
    _pos(ven=ven, i_hys=i_hys)
    out = {}
    if vstart is not None and vstop is not None and r_top is None:
        if vstart <= vstop or vstop <= ven:
            raise ValueError("need vstart > vstop > ven")
        r_top = (vstart - vstop) / i_hys
        r_bot = ven / ((vstop - ven) / r_top + i_pull + i_hys)
        out.update({"r_top_ohm": r_top, "r_bot_ohm": r_bot})
    if not (r_top and r_bot):
        raise ValueError("give vstart and vstop, or r_top and r_bot")
    out["vstart_v"] = ven + r_top * (ven / r_bot - i_pull)
    out["vstop_v"] = out["vstart_v"] - r_top * i_hys
    return out


@calc("softstart", parent="constant-current charge of a capacitor",
      source="TPS54331 SLVS839H eq 3")
def softstart(css, iss, vref, cout=None, vout=None, iload=0.0):
    """t_ss = Css Vref / Iss; the output caps then take Cout Vout / t_ss on
    top of the load while the rail ramps."""
    _pos(css=css, iss=iss, vref=vref)
    t = css * vref / iss
    out = {"t_ss_s": t}
    if cout and vout:
        out["i_inrush_a"] = cout * vout / t + iload
    return out


@calc("inrush", parent="charging a capacitor (energy and C dV/dt)",
      source="textbook RC charge")
def inrush(c, v, r=None, t_rise=None):
    """Through a resistance the peak is V/R and the resistor takes 1/2 C V^2
    again; with a controlled ramp t_rise it is C V / t_rise."""
    _pos(c=c, v=v)
    out = {"energy_j": 0.5 * c * v * v}
    if r:
        out.update({"i_peak_a": v / r, "tau_s": r * c})
    elif t_rise:
        out["i_peak_a"] = c * v / t_rise
    return out


@calc("rail_input", parent="power balance", source="energy conservation")
def rail_input(vout, iout, vin, eff=None, iq=0.0):
    """What a rail draws from the one above: a switcher Pin = Pout / eff, a
    linear regulator (no eff) Iin = Iout + Iq and drops the rest."""
    _pos(vout=vout, vin=vin)
    pout = vout * iout
    if eff:
        pin = pout / eff
        return {"pout_w": pout, "pin_w": pin, "iin_a": pin / vin,
                "ploss_w": pin - pout}
    iin = iout + iq
    return {"pout_w": pout, "pin_w": vin * iin, "iin_a": iin,
            "ploss_w": vin * iin - pout}


@calc("ldo", parent="power balance plus a thermal resistance",
      source="textbook; theta_ja from the part's data sheet")
def ldo(vin, vout, iout, theta_ja, t_amb=25.0, iq=0.0, tj_max=125.0,
        vdrop=None):
    """Pd = (Vin - Vout) Iout + Vin Iq, Tj = Ta + Pd theta_ja, and the
    headroom to tj_max; with the dropout vdrop, the input headroom
    Vin - Vout - Vdrop."""
    pd = (vin - vout) * iout + vin * iq
    out = {"pd_w": pd, "tj_c": t_amb + pd * theta_ja,
           "tj_headroom_c": tj_max - (t_amb + pd * theta_ja)}
    if vdrop is not None:
        out["dropout_headroom_v"] = vin - vout - vdrop
    return out


@calc("holdup", parent="discharge of a capacitor into a load",
      source="i_load: t = C dV / I; p_load: t = C (Vstart^2 - Vmin^2) / (2 P)")
def holdup(c, v_start, v_min, i_load=None, t_need=None, p_load=None):
    """Time a capacitor alone holds a load above v_min; with t_need, the
    headroom t / t_need - 1 and the C it takes. Give p_load, the power at the
    converter's input, for a switching converter (its current rises as the
    capacitor falls, so i_load at v_start reads too long); i_load for a
    linear regulator or another constant-current load."""
    if (i_load is None) == (p_load is None):
        raise ValueError("give i_load (a constant current, as a linear "
                         "regulator draws) or p_load (the input power of a "
                         "switching converter), not both")
    _pos(c=c)
    if p_load is None:
        _pos(i_load=i_load)
        per_f = (v_start - v_min) / i_load          # seconds per farad
    else:
        _pos(p_load=p_load, v_start=v_start)
        if v_min < 0:
            raise ValueError("v_min must not be negative with p_load")
        per_f = (v_start ** 2 - v_min ** 2) / (2 * p_load)
    t = c * per_f
    out = {"t_s": t}
    if t_need:
        out.update({"headroom": t / t_need - 1,
                    "c_needed_f": t_need / per_f})
    return out


@calc("battery", parent="charge balance", source="capacity / mean current")
def battery(capacity_ah, i_avg=None, i_active=None, t_active=0.0,
            i_sleep=0.0, period=None, derate=0.8, hours_need=None):
    """Run time of a cell: the duty-weighted mean current against the usable
    capacity (capacity * derate for temperature, age, cut-off)."""
    _pos(capacity_ah=capacity_ah)
    if i_avg is None:
        if i_active is None or not period:
            raise ValueError("give i_avg, or i_active t_active i_sleep "
                             "period")
        i_avg = (i_active * t_active + i_sleep * (period - t_active)) / period
    _pos(i_avg=i_avg)
    hours = capacity_ah * derate / i_avg
    out = {"i_avg_a": i_avg, "hours": hours, "days": hours / 24}
    if hours_need:
        out["headroom"] = hours / hours_need - 1
    return out


@calc("bootstrap", parent="charge sharing between capacitors",
      source="TI SLUA887 (bootstrap circuitry selection), eq 1-2")
def bootstrap(qg, dv_max, i_leak=0.0, fsw=None, cboot=None, d_max=None):
    """Bootstrap capacitor: it must give Qg plus the leakage over the
    on-time without drooping more than dv_max: Cboot_min = (Qg + I_leak
    t_on) / dV, t_on = d_max / fsw (or 1/fsw). With cboot, the droop it
    gives and the margin Cboot / Cboot_min - 1."""
    _pos(qg=qg, dv_max=dv_max)
    t_on = (d_max or 1.0) / fsw if fsw else 0.0
    q = qg + i_leak * t_on
    out = {"cboot_min_f": q / dv_max}
    if cboot:
        out.update({"dv_v": q / cboot, "headroom": cboot / out["cboot_min_f"]
                    - 1})
    return out


def ldo_tj(vin: float, vout: float, iout: float, theta_ja: float,
           t_amb: float = 25.0, iq: float = 0.0) -> dict:
    """ldo() as scripts/lib/engcalc.py's older callers read it."""
    r = ldo(vin, vout, iout, theta_ja, t_amb, iq)
    return {"pd_w": r["pd_w"], "tj_c": r["tj_c"]}


def holdup_s(c: float, v_start: float, v_min: float,
             i_load: float | None = None,
             p_load: float | None = None) -> float:
    """holdup()'s t_s, for engcalc.py's older callers."""
    return holdup(c, v_start, v_min, i_load, p_load=p_load)["t_s"]

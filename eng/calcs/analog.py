"""Analog calcs: dividers, RC networks, sensors, switches, amplifiers.

The plain helpers (divider_out, rc_corner_hz, rc_cross_s) are re-exported
by pcb-flow's scripts/lib/engcalc.py for the checks that used them first.
"""
from __future__ import annotations

import math

from eng.calcs._registry import calc


def _pos(**kw) -> None:
    for k, v in kw.items():
        if v is None or v <= 0:
            raise ValueError(f"{k} must be positive")


def divider_out(vin: float, r_top: float, r_bot: float) -> float:
    return vin * r_bot / (r_top + r_bot)


def rc_corner_hz(r: float, c: float) -> float:
    return 1.0 / (2 * math.pi * r * c)


def rc_cross_s(tau: float, fraction: float) -> float:
    """Time for a first-order RC step to cover `fraction` of its swing."""
    return -tau * math.log(1.0 - fraction)


@calc("divider", parent="series impedances (Ohm's law)",
      source="textbook voltage divider")
def divider(vin, r_top, r_bot=None, vout=None, r_tol=0.0, i_max=None):
    """Vout = Vin Rbot / (Rtop + Rbot), its corners with both resistors at
    r_tol, the current it draws and the Thevenin resistance it shows the
    next stage. With vout and no r_bot, the r_bot that gives it."""
    _pos(vin=vin, r_top=r_top)
    out = {}
    if r_bot is None:
        if vout is None or not 0 < vout < vin:
            raise ValueError("give r_bot, or vout between 0 and vin")
        r_bot = r_top * vout / (vin - vout)
        out["r_bot_ohm"] = r_bot
    v = divider_out(vin, r_top, r_bot)
    out.update({"vout_v": v,
                "vout_min_v": divider_out(vin, r_top * (1 + r_tol),
                                          r_bot * (1 - r_tol)),
                "vout_max_v": divider_out(vin, r_top * (1 - r_tol),
                                          r_bot * (1 + r_tol)),
                "i_a": vin / (r_top + r_bot),
                "r_thevenin_ohm": r_top * r_bot / (r_top + r_bot)})
    if i_max:
        out["i_headroom"] = i_max / out["i_a"] - 1
    return out


@calc("rc", parent="first-order linear system (one time constant)",
      source="textbook RC low-pass")
def rc(r, c, fraction=None, f=None):
    """tau = R C, corner 1/(2 pi R C); with fraction, the time to cover that
    part of a step (-tau ln(1 - fraction)); with f, the gain there."""
    _pos(r=r, c=c)
    out = {"tau_s": r * c, "fc_hz": rc_corner_hz(r, c)}
    if fraction is not None:
        out["t_s"] = rc_cross_s(r * c, fraction)
    if f:
        g = 1 / math.sqrt(1 + (f / out["fc_hz"]) ** 2)
        out.update({"gain": g, "gain_db": 20 * math.log10(g)})
    return out


@calc("antialias", parent="first-order linear system (one time constant)",
      source="textbook; settling to 1/2 LSB of an N-bit SAR")
def antialias(r, c, fs, bits=None, t_acq=None):
    """First-order RC ahead of an ADC: corner 1/(2 pi R C), its gain at
    Nyquist 1/sqrt(1 + (fs/2/fc)^2), and the time to settle a full step to
    1/2 LSB, tau ln(2^(bits+1)), against the acquisition time."""
    _pos(r=r, c=c, fs=fs)
    fc = rc_corner_hz(r, c)
    att = 1 / math.sqrt(1 + (fs / 2 / fc) ** 2)
    out = {"fc_hz": fc, "nyquist_hz": fs / 2,
           "atten_nyquist_db": 20 * math.log10(att),
           "fc_over_nyquist": fc / (fs / 2)}
    if bits:
        out["t_settle_s"] = r * c * math.log(2 ** (int(bits) + 1))
        if t_acq:
            out["settle_headroom"] = t_acq / out["t_settle_s"] - 1
    return out


@calc("shunt", parent="Ohm's law and Joule heating",
      source="textbook current sense")
def shunt(r, imax, vfs=None, gain=1.0, rating_w=None):
    """Current shunt: drop I R, dissipation I^2 R; with an amplifier gain
    into a full scale vfs, Ifs = vfs / (gain R) and headroom Ifs/Imax - 1."""
    _pos(r=r, imax=imax)
    p = imax * imax * r
    out = {"v_drop_v": imax * r, "p_w": p, "v_amp_out_v": imax * r * gain}
    if vfs:
        ifs = vfs / (gain * r)
        out.update({"ifs_a": ifs, "headroom": ifs / imax - 1,
                    "r_for_fs_ohm": vfs / (gain * imax)})
    if rating_w:
        out.update({"load": p / rating_w, "p_headroom": rating_w / p - 1})
    return out


@calc("led_r", parent="Ohm's law across a fixed drop",
      source="textbook series resistor")
def led_r(vs, vf, i, r=None, rating_w=None):
    """Series resistor for a diode at current i: R = (Vs - Vf) / I; with
    r, the current it gives and the resistor's dissipation."""
    _pos(i=i)
    if vs <= vf:
        raise ValueError("supply below the forward drop")
    out = {"r_for_i_ohm": (vs - vf) / i}
    if r:
        ia = (vs - vf) / r
        out.update({"i_a": ia, "p_r_w": ia * ia * r, "i_err": ia / i - 1})
        if rating_w:
            out["p_headroom"] = rating_w / out["p_r_w"] - 1
    return out


def ntc_r(r25: float, beta: float, t_c: float) -> float:
    return r25 * math.exp(beta * (1 / (t_c + 273.15) - 1 / 298.15))


@calc("ntc", parent="voltage divider with a resistance that follows the "
      "Beta law", source="textbook Beta model; Vishay NTCLE100E3 R(T)")
def ntc(r25, beta, rbias, vref, t_lo, t_hi, bits=None, high_side=False):
    """NTC (Beta model) in a divider from vref: the node voltage at t_lo,
    25 C and t_hi, its slope at each end, and with an ADC the counts per
    degree at the flattest end. The NTC sits low unless high_side. A bias
    equal to R(T) at mid-range gives the most even slope."""
    _pos(r25=r25, beta=beta, rbias=rbias, vref=vref)

    def v(t):
        rn = ntc_r(r25, beta, t)
        return vref * (rbias / (rn + rbias) if high_side
                       else rn / (rn + rbias))

    def slope(t):
        return abs(v(t + 0.5) - v(t - 0.5))
    t_mid = (t_lo + t_hi) / 2
    out = {"r_lo_ohm": ntc_r(r25, beta, t_lo),
           "r_hi_ohm": ntc_r(r25, beta, t_hi),
           "v_lo_v": v(t_lo), "v_25_v": v(25.0), "v_hi_v": v(t_hi),
           "slope_lo_v_per_c": slope(t_lo), "slope_hi_v_per_c": slope(t_hi),
           "rbias_best_ohm": ntc_r(r25, beta, t_mid),
           "i_max_a": vref / (rbias + min(ntc_r(r25, beta, t_hi),
                                          ntc_r(r25, beta, t_lo)))}
    if bits:
        lsb = vref / 2 ** int(bits)
        out["counts_per_c_min"] = min(out["slope_lo_v_per_c"],
                                      out["slope_hi_v_per_c"]) / lsb
    return out


@calc("bjt_switch", parent="current gain of a saturated transistor",
      source="textbook; forced beta Ic/Ib <= hFE_min / overdrive")
def bjt_switch(vdrive, ic, hfe_min, rb, vbe=0.7, overdrive=2.0, rbe=None):
    """Base current (Vdrive - Vbe)/Rb less what a base-emitter resistor
    takes, against Ic / hFE_min times an overdrive factor (2-10 for a hard
    switch). headroom >= 0 is a pass."""
    _pos(ic=ic, hfe_min=hfe_min, rb=rb)
    i_rbe = vbe / rbe if rbe else 0.0
    ib = (vdrive - vbe) / rb - i_rbe
    need = ic / hfe_min * overdrive
    return {"ib_a": ib, "ib_needed_a": need,
            "forced_beta": ic / ib if ib > 0 else 1e12,
            "headroom": ib / need - 1,
            "rb_max_ohm": (vdrive - vbe) / (need + i_rbe)}


@calc("opamp", parent="negative feedback around a finite-GBW amplifier",
      source="textbook; closed-loop BW = GBW / noise gain")
def opamp(rf, rg=None, inverting=False, gbw=None, vin_pk=None,
          vout_swing=None, f_need=None, slew=None):
    """Gain from the resistors (non-inverting 1 + Rf/Rg, inverting -Rf/Rg,
    no Rg a follower), closed-loop bandwidth GBW / noise gain, output
    headroom to the swing limit, and the full-power bandwidth
    SR / (2 pi Vpk)."""
    ng = 1.0 + (rf / rg if rg else 0.0)
    g = -rf / rg if inverting and rg else ng
    out = {"gain": g, "noise_gain": ng}
    if gbw:
        out["bw_hz"] = gbw / ng
        if f_need:
            out["bw_headroom"] = out["bw_hz"] / f_need - 1
    if vin_pk is not None:
        out["vout_pk_v"] = abs(g) * vin_pk
        if vout_swing is not None:
            out["swing_headroom_v"] = vout_swing - out["vout_pk_v"]
        if slew and out["vout_pk_v"] > 0:
            out["fpbw_hz"] = slew / (2 * math.pi * out["vout_pk_v"])
    return out


@calc("gate_drive", parent="charging a capacitance through a resistance",
      source="TI SLUA618A 2.1-2.4")
def gate_drive(qg, vdrive, rg, r_drv=0.0, rg_int=0.0, fsw=0.0,
               i_drv_max=None):
    """MOSFET gate drive: peak current Vdrive / (Rdrv + Rg + Rg_int); a
    first-order switching time Qg / (Ipk/2); driver power Qg Vdrive fsw,
    shared by the resistances in proportion."""
    _pos(qg=qg, vdrive=vdrive)
    rtot = r_drv + rg + rg_int
    if rtot <= 0:
        raise ValueError("give a gate resistance")
    ipk = vdrive / rtot
    out = {"i_peak_a": ipk, "t_sw_s": qg / (ipk / 2), "r_total_ohm": rtot}
    if fsw:
        p = qg * vdrive * fsw
        out.update({"p_drive_w": p, "p_rg_w": p * rg / rtot})
    if i_drv_max:
        out["i_headroom"] = i_drv_max / ipk - 1
    return out

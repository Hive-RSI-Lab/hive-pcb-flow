"""Digital-interface calcs: I2C pull-ups, crystal load and start-up margin.

Worked examples the tests pin: NXP UM10204 Rev 7.0 (Oct 2021) 7.1
(Rp(min) = (5.5 - 0.4)/3 mA = 1.7 k), ST AN2867 Rev 25 3.3-3.4
(CL 15 pF, Cs 5 pF -> CL1 = CL2 = 20 pF; gain margin gm/gmcrit > 5).
i2c_pullup and crystal_load_pf are re-exported by scripts/lib/engcalc.py.
"""
from __future__ import annotations

import math

from eng.calcs._registry import calc

# I2C (NXP UM10204 rev 7, 7.1): Rp(min) = (VDD - VOL) / IOL with VOL 0.4 V
# at IOL 3 mA (Sm/Fm) or 20 mA (Fm+); Rp(max) = tr / (0.8473 Cb), the 30-70%
# rise of an RC; tr max 1000 ns (Sm 100 kHz), 300 ns (Fm 400 kHz), 120 ns
# (Fm+ 1 MHz); Cb max 400 pF (Sm/Fm), 550 pF (Fm+).
I2C_MODES = {100: {"tr_ns": 1000.0, "iol_a": 3e-3, "cb_max_pf": 400.0},
             400: {"tr_ns": 300.0, "iol_a": 3e-3, "cb_max_pf": 400.0},
             1000: {"tr_ns": 120.0, "iol_a": 20e-3, "cb_max_pf": 550.0}}
I2C_PIN_PF = 10.0     # UM10204 Ci max per I/O pin
I2C_TRACE_PF = 10.0   # a short on-board trace, a guess
CRYSTAL_STRAY_PF = 4.0  # pin + trace, the usual 2-5 pF guess


def i2c_pullup(vdd: float, rp: float, cb_pf: float, khz: int = 400) -> dict:
    mode = I2C_MODES.get(khz) or I2C_MODES[400]
    rmin = (vdd - 0.4) / mode["iol_a"]
    rmax = mode["tr_ns"] * 1e-9 / (0.8473 * cb_pf * 1e-12)
    tr_ns = 0.8473 * rp * cb_pf * 1e-12 * 1e9
    return {"rmin": rmin, "rmax": rmax, "tr_ns": tr_ns,
            "tr_max_ns": mode["tr_ns"], "sink_ma": (vdd - 0.4) / rp * 1e3,
            "ok": rmin <= rp <= rmax}


def crystal_load_pf(c1_pf: float, c2_pf: float,
                    stray_pf: float = CRYSTAL_STRAY_PF) -> float:
    return c1_pf * c2_pf / (c1_pf + c2_pf) + stray_pf


@calc("i2c", parent="RC rise time between logic thresholds plus a sink "
      "current limit", source="NXP UM10204 Rev 7.0 7.1 eq 1-2")
def i2c(vdd, cb, khz=400, rp=None, vol=0.4, iol=None):
    """Pull-up window: Rp(min) = (VDD - VOL)/IOL, Rp(max) = tr / (0.8473
    Cb) (Cb in farads). With rp, the rise time it gives and the headroom
    to each end (rmin_headroom = Rp/Rp(min) - 1, rmax_headroom =
    Rp(max)/Rp - 1)."""
    if khz not in I2C_MODES:
        raise ValueError("khz is 100, 400 or 1000")
    mode = I2C_MODES[int(khz)]
    if cb <= 0 or vdd <= vol:
        raise ValueError("need cb > 0 and vdd > vol")
    iol = iol or mode["iol_a"]
    out = {"rp_min_ohm": (vdd - vol) / iol,
           "rp_max_ohm": mode["tr_ns"] * 1e-9 / (0.8473 * cb),
           "tr_max_s": mode["tr_ns"] * 1e-9,
           "cb_headroom": mode["cb_max_pf"] * 1e-12 / cb - 1}
    if rp:
        out.update({"tr_s": 0.8473 * rp * cb,
                    "rmin_headroom": rp / out["rp_min_ohm"] - 1,
                    "rmax_headroom": out["rp_max_ohm"] / rp - 1})
    return out


@calc("crystal", parent="series capacitors plus stray; negative-resistance "
      "oscillator start-up", source="ST AN2867 Rev 25 3.3 eq 4, 3.4 eq 5")
def crystal(cl, cs=CRYSTAL_STRAY_PF * 1e-12, c1=None, c2=None, f=None,
            esr=None, c0=None, gm=None):
    """Pierce load caps: CL = C1 C2/(C1 + C2) + Cs, so equal caps are
    C = 2 (CL - Cs). With c1 and c2, the load they give and its error.
    With f, esr, c0 and the oscillator's gm, the critical
    gm_crit = 4 ESR (2 pi f)^2 (C0 + CL)^2 and the gain margin gm/gm_crit,
    which AN2867 wants above 5."""
    if cl <= cs:
        raise ValueError("cl must exceed the stray cs")
    out = {"c_each_f": 2 * (cl - cs)}
    if c1 and c2:
        cl_got = c1 * c2 / (c1 + c2) + cs
        out.update({"cl_got_f": cl_got, "cl_err": cl_got / cl - 1})
    if f and esr and c0 is not None:
        gmc = 4 * esr * (2 * math.pi * f) ** 2 * (c0 + cl) ** 2
        out["gm_crit_a_v"] = gmc
        if gm:
            out["gain_margin"] = gm / gmc
            out["gain_margin_headroom"] = gm / gmc / 5 - 1
    return out

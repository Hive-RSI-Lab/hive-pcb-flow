"""Protection and thermal calcs: fuses, PPTCs, TVS, hot plug, junction
temperature.

The rerating tables are re-exported by scripts/lib/engcalc.py.
"""
from __future__ import annotations

import math

from eng.calcs._registry import calc


def _interp(table: list[tuple[float, float]], t: float) -> float:
    if t <= table[0][0]:
        return table[0][1]
    for (t0, k0), (t1, k1) in zip(table, table[1:]):
        if t <= t1:
            return k0 + (k1 - k0) * (t - t0) / (t1 - t0)
    return table[-1][1]


# A fuse's current rerate with ambient: Littelfuse 881 / chip-fuse curves
# (0.90 at 70 C); no credit below 25 C. On top of it the fuse runs at no more
# than 75 % of its rating (Littelfuse Fuseology guide; R-RAT-3).
FUSE_RERATE = [(25.0, 1.0), (70.0, 0.90), (85.0, 0.85), (100.0, 0.80),
               (125.0, 0.70)]
FUSE_LOAD_FRACTION = 0.75
# A PPTC's hold current against ambient, as a fraction of Ihold at 23 C: the
# typical table of Bourns Multifuse MF-MSMF/MF-NSMF and Littelfuse
# PolySwitch chip devices (S8, S9). The part's own table wins; Ihold(T)
# should clear the operating current by 10 % (R-RAT-4).
PPTC_HOLD = [(-40.0, 1.48), (-20.0, 1.33), (0.0, 1.17), (23.0, 1.0),
             (40.0, 0.87), (50.0, 0.80), (60.0, 0.73), (70.0, 0.68),
             (85.0, 0.56)]
PPTC_MARGIN = 1.1


def fuse_rerate(t_amb: float | None) -> float:
    return 1.0 if t_amb is None else _interp(FUSE_RERATE, t_amb)


def pptc_hold_factor(t_amb: float | None) -> float:
    return 1.0 if t_amb is None else _interp(PPTC_HOLD, t_amb)


@calc("fuse", parent="thermal rerating of a current limit",
      source="Littelfuse Fuseology (75 % rule, rerate curve); Bourns "
      "Multifuse hold-current table")
def fuse(rating, iload, t_amb=None, kind="fuse"):
    """A fuse runs at no more than 75 % of its rerated rating; a PPTC's
    hold current at the ambient clears the load by 10 %. headroom >= 0 is
    a pass."""
    if rating is None or rating <= 0 or iload is None or iload <= 0:
        raise ValueError("rating and iload must be positive")
    if str(kind).lower() == "pptc":
        ihold = rating * pptc_hold_factor(t_amb)
        return {"i_allowed_a": ihold / PPTC_MARGIN, "ihold_at_ta_a": ihold,
                "headroom": ihold / (PPTC_MARGIN * iload) - 1}
    allowed = rating * fuse_rerate(t_amb) * FUSE_LOAD_FRACTION
    return {"i_allowed_a": allowed, "headroom": allowed / iload - 1}


@calc("tvs", parent="ordering of voltage levels (standoff < clamp < "
      "withstand)", source="Littelfuse TVS selection guide")
def tvs(vwm, v_rail_max, vc=None, v_abs_max=None, vbr_min=None):
    """Standoff Vwm at or above the rail's highest normal voltage (else it
    leaks); clamp Vc at the test current below what the protected pin
    survives; breakdown above the rail."""
    out = {"standoff_headroom_v": vwm - v_rail_max}
    if vc is not None and v_abs_max is not None:
        out["clamp_headroom_v"] = v_abs_max - vc
    if vbr_min is not None:
        out["breakdown_headroom_v"] = vbr_min - v_rail_max
    return out


# Hot plug: 1 m of USB-C (scripts/lib/pdsource.py, the cable sim_inrush
# drives); a live source steps the input ceramic through it at once.
HOTPLUG_CABLE_L = 0.6e-6
HOTPLUG_CABLE_R = 0.1


@calc("hotplug", parent="step response of a series RLC circuit",
      source="Linear Technology AN88 (ceramic input capacitors can cause "
      "overvoltage transients)")
def hotplug(v, c, l=HOTPLUG_CABLE_L, r=HOTPLUG_CABLE_R, esr=0.0,
            v_abs_max=None, zeta_target=0.5):
    """A cable plugged into a live source steps the input ceramic through
    the cable's L and R: zeta = (R/2) sqrt(C/L) with R = cable + ESR; below
    1 the input rings to v (1 + exp(-pi zeta / sqrt(1 - zeta^2))), up to
    twice the source voltage. c is the ceramic's DC-bias value at v.
    headroom_v >= 0 against the pin's abs-max is a pass; r_damp_ohm is the
    series resistance (an electrolytic's ESR or a resistor in series with a
    bulk capacitor) that would bring zeta to zeta_target."""
    if v is None or v <= 0 or c is None or c <= 0 or l is None or l <= 0:
        raise ValueError("v, c and l must be positive")
    if r < 0 or esr < 0:
        raise ValueError("r and esr must not be negative")
    rt = r + esr
    zeta = rt / 2 * math.sqrt(c / l)
    w0 = 1 / math.sqrt(l * c)
    if zeta < 1:
        overshoot = math.exp(-math.pi * zeta / math.sqrt(1 - zeta * zeta))
        t_peak = math.pi / (w0 * math.sqrt(1 - zeta * zeta))
    else:
        overshoot, t_peak = 0.0, 0.0
    out = {"zeta": zeta, "v_peak_v": v * (1 + overshoot),
           "overshoot": overshoot, "f_ring_hz": w0 / (2 * math.pi),
           "t_peak_s": t_peak,
           "r_damp_ohm": max(0.0, 2 * zeta_target * math.sqrt(l / c) - rt)}
    if v_abs_max is not None:
        out["headroom_v"] = v_abs_max - out["v_peak_v"]
    return out


@calc("thermal", parent="steady-state heat flow through a thermal "
      "resistance", source="JEDEC JESD51 theta-ja")
def thermal(p, theta, t_amb=25.0, t_max=125.0):
    """Junction rise P theta over the ambient, the headroom to the part's
    limit, and the power that limit allows."""
    tj = t_amb + p * theta
    return {"tj_c": tj, "headroom_c": t_max - tj,
            "p_max_w": (t_max - t_amb) / theta if theta else 0.0}

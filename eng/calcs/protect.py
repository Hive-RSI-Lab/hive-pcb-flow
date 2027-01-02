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


def _hotplug_peak(v, c, l, r, esr, cb=None, rb=None, vh=None):
    """(peak pin voltage, peak cable current) of a step v through L and R into
    the ceramic C (its own ESR in series), with a bulk leg Cb + Rb beside it when given, by RK4.
    With vh the ceramic is C / (1 + (u / vh)^2) at its own voltage u, C being
    the value at 0 V."""
    if esr * c < 1e-3 * math.sqrt(l * c):
        esr = 0.0
    t_end = 6 * 2 * math.pi * math.sqrt(l * (c + (cb or 0.0)))
    # the smallest the ceramic gets: 4 v is past any peak it can reach before
    # its curve stops being one
    c_min = c / (1 + (4 * v / vh) ** 2) if vh else c
    taus = [2 * math.pi * math.sqrt(l * c_min) / 200]
    if cb:
        taus.append(rb * c_min * cb / (c_min + cb) / 4)
    if esr:
        taus.append(esr * c_min / 4)
    dt = max(min(taus), t_end / 400000)
    gb = 1 / rb if cb else 0.0

    def node(il, vc, vb):
        if esr:
            return (il + vc / esr + vb * gb) / (1 / esr + gb)
        return vc

    def f(st):
        il, vc, vb = st
        vn = node(il, vc, vb)
        ib = (vn - vb) * gb
        cv = c / (1 + (vc / vh) ** 2) if vh else c
        return ((v - r * il - vn) / l, (il - ib) / cv, ib / cb if cb else 0.0)

    st, peak, ipk, t = (0.0, 0.0, 0.0), 0.0, 0.0, 0.0
    while t < t_end:
        k1 = f(st)
        k2 = f(tuple(x + dt / 2 * k for x, k in zip(st, k1)))
        k3 = f(tuple(x + dt / 2 * k for x, k in zip(st, k2)))
        k4 = f(tuple(x + dt * k for x, k in zip(st, k3)))
        st = tuple(x + dt / 6 * (a + 2 * b + 2 * cc + d)
                   for x, a, b, cc, d in zip(st, k1, k2, k3, k4))
        peak = max(peak, node(*st))
        ipk = max(ipk, st[0])
        t += dt
    return max(peak, v), ipk


@calc("hotplug", parent="step response of a series RLC circuit",
      source="Linear Technology AN88 (ceramic input capacitors can cause "
      "overvoltage transients); Erickson and Maksimovic, Fundamentals of "
      "Power Electronics 10.4.2 (parallel R-Cb damping)")
def hotplug(v, c, l=HOTPLUG_CABLE_L, r=HOTPLUG_CABLE_R, esr=0.0,
            v_abs_max=None, zeta_target=0.5, c_bulk=None, esr_bulk=None,
            c_nom=None):
    """A cable plugged into a live source steps the input ceramic through
    the cable's L and R: zeta = (R/2) sqrt(C/L) with R = cable + ESR; below
    1 the input rings to v (1 + exp(-pi zeta / sqrt(1 - zeta^2))), up to
    twice the source voltage for a capacitor that keeps its value. An X5R or
    X7R does not: it shrinks as the ring lifts it, and the ring goes higher
    (TI SLLY019 measured three times the source). Always give c_nom, its
    value at 0 V, beside c: the peak is then solved in time with
    C(u) = c_nom / (1 + (u / v_half)^2) through both values; zeta and the
    ring frequency stay those of c. Without c_nom the peak read up to 44 %
    low on sixteen published plots, with it 24 % low at worst and often
    high (eng/sim/MEASURED.md). Real rings lose about a tenth of critical
    damping, often several times what the cable's r gives: when a part
    fails, run again with r = 0.2 sqrt(l / c). A fail there too is real; a
    pass only there is not a pass, so measure the board. c is the ceramic's DC-bias value at v and esr the
    ceramic's OWN ESR (milliohms); a bulk capacitor beside it is not
    esr: give it as c_bulk with its ESR esr_bulk, and the peak is then
    solved in time for the cable, the ceramic and the bulk leg together.
    headroom_v >= 0 against the pin's abs-max is a pass. i_peak_a is the
    cable's first current peak, which a switch, diode or fuse in the line
    carries: v sqrt(c / l) with no loss, solved in time with c_nom or
    c_bulk. On 13 published plots the real one, with c_nom given, was 3.4
    times lower to 24 % higher, and over it by more than 5 % once: keep the
    part's pulsed rating 5 % over, and more when it costs nothing. r_damp_ohm is a
    resistance in series with the ceramic path (a resistor in the input
    line) that brings zeta to zeta_target. r_bulk_opt_ohm is the bulk ESR
    that damps the ring best for a bulk of c_bulk_f (c_bulk, else 4 x c),
    Erickson's optimum; confirm it by running again with c_bulk and
    esr_bulk."""
    if v is None or v <= 0 or c is None or c <= 0 or l is None or l <= 0:
        raise ValueError("v, c and l must be positive")
    if r < 0 or esr < 0:
        raise ValueError("r and esr must not be negative")
    if (c_bulk is None) != (esr_bulk is None):
        raise ValueError("c_bulk and esr_bulk go together")
    if c_bulk is not None and (c_bulk <= 0 or esr_bulk <= 0):
        raise ValueError("c_bulk and esr_bulk must be positive")
    if c_nom is not None and c_nom < c:
        raise ValueError("c_nom is the value at 0 V: not below c")
    rt = r + esr
    zeta = rt / 2 * math.sqrt(c / l)
    w0 = 1 / math.sqrt(l * c)
    if zeta < 1:
        overshoot = math.exp(-math.pi * zeta / math.sqrt(1 - zeta * zeta))
        t_peak = math.pi / (w0 * math.sqrt(1 - zeta * zeta))
    else:
        overshoot, t_peak = 0.0, 0.0
    # the current peaks where di/dt = 0: w_d t = acos(zeta) below critical
    # damping, acosh above it
    if abs(zeta - 1) < 1e-6:
        droop = math.exp(-1)
    elif zeta < 1:
        droop = math.exp(-zeta / math.sqrt(1 - zeta * zeta)
                         * math.acos(zeta))
    else:
        droop = math.exp(-zeta / math.sqrt(zeta * zeta - 1)
                         * math.acosh(zeta))
    cb = c_bulk if c_bulk is not None else 4 * c
    n = cb / c
    r_opt = math.sqrt(l / c) * math.sqrt(
        (2 + n) * (4 + 3 * n) / (2 * n * n * (4 + n)))
    out = {"zeta": zeta, "v_peak_v": v * (1 + overshoot),
           "overshoot": overshoot,
           "i_peak_a": v * math.sqrt(c / l) * droop, "f_ring_hz": w0 / (2 * math.pi),
           "t_peak_s": t_peak,
           "r_damp_ohm": max(0.0, 2 * zeta_target * math.sqrt(l / c) - rt),
           "c_bulk_f": cb, "r_bulk_opt_ohm": r_opt}
    vh = v / math.sqrt(c_nom / c - 1) if c_nom and c_nom > c else None
    if c_bulk is not None or vh:
        peak, ipk = _hotplug_peak(v, c_nom if vh else c, l, r, esr, c_bulk,
                                  esr_bulk, vh)
        out.update({"v_peak_v": peak, "overshoot": peak / v - 1,
                    "i_peak_a": ipk, "t_peak_s": None})
        if c_bulk is not None:
            out["zeta"] = None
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

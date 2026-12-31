"""Post-processing of solver vectors: loop margins, settling, band rms.

Parent: measurements on sampled responses (loop margins, settling, rms)
Domains: analog, power

In full: measurements on sampled responses. Loop margins apply to any
feedback loop broken at one point (a regulator, a PLL, a servo, a thermal
controller); settling applies to any step response; band rms to any noise
density. Pure Python, no numpy, so it runs anywhere eng/ does.

    loop_margins(freq, v_ret, v_inj)  T = -v_ret / v_inj (series voltage
                                      injection, Middlebrook) -> crossover,
                                      phase margin, gain margin
    margins_from_T(freq, T)           the same from a complex loop gain
    settle_time(t, y, final, band, t0, t1)
                                      time after t0 that y last left
                                      final +- band (window t0..t1)
    band_edges(freq, H, f_ref, drop_db)
                                      gain at f_ref, the -drop_db edges on
                                      each side of it, and the peaking
    band_rms(freq, density)           sqrt(integral density^2 df), trapezoid

Conventions: complex values come as (re, im) pairs or complex numbers;
phases are in degrees; T's low-frequency phase is unwrapped to start in
(-180, 180], so a loop with net negative feedback starts near 0 deg and
PM = 180 + angle(T) at the first |T| = 1 crossing from above. A T that
starts more than 135 deg from 0 (positive feedback, or a double
integrator, which T alone cannot tell apart) has no phase margin: it is
None with a note, so a bound on it fails rather than reading 180 + 90.
"""
from __future__ import annotations

import cmath
import math

import numpy as np


LF_PHASE_MAX = 135.0   # deg: |angle T| at the sweep's start for a margin


def _c(v) -> complex:
    if isinstance(v, complex):
        return v
    if isinstance(v, (list, tuple)):
        return complex(v[0], v[1])
    return complex(v)


def _unwrap(ph: list[float]) -> list[float]:
    out = [ph[0]]
    for p in ph[1:]:
        d = p - out[-1]
        d -= 360.0 * round(d / 360.0)
        out.append(out[-1] + d)
    shift = -360.0 * math.floor((out[0] + 180.0) / 360.0) if out else 0
    if out and out[0] + shift <= -180.0:
        shift += 360.0
    return [p + shift for p in out]


def _interp_x(x0, x1, y0, y1, y, log_x=True):
    if y1 == y0:
        return x0
    f = (y - y0) / (y1 - y0)
    if log_x and x0 > 0 and x1 > 0:
        return math.exp(math.log(x0) + f * (math.log(x1) - math.log(x0)))
    return x0 + f * (x1 - x0)


def margins_from_T(freq: list[float], T: list) -> dict:
    """Loop gain samples -> {"t_lf_db", "crossover_hz", "phase_margin_deg",
    "phase_cross_hz", "gain_margin_db", "crossings"}. A missing crossover is
    None, not 0: the sweep did not reach it (or the loop never has gain)."""
    T = [_c(v) for v in T]
    mag = [20 * math.log10(max(abs(v), 1e-300)) for v in T]
    ph = _unwrap([math.degrees(cmath.phase(v)) for v in T])
    out = {"t_lf_db": mag[0], "crossover_hz": None, "phase_margin_deg": None,
           "phase_cross_hz": None, "gain_margin_db": None, "crossings": 0,
           "t_lf_phase_deg": ph[0]}
    if abs(ph[0]) > LF_PHASE_MAX:
        out["note"] = (f"T starts at {ph[0]:.0f} deg, not near 0: positive "
                       "feedback (check the loop's sign) or a double "
                       "integrator; no phase or gain margin is read")
        return out
    for i in range(len(freq) - 1):
        if (mag[i] >= 0) != (mag[i + 1] >= 0):
            out["crossings"] += 1
            if out["crossover_hz"] is None and mag[i] >= 0:
                fc = _interp_x(freq[i], freq[i + 1], mag[i], mag[i + 1], 0.0)
                pc = _interp_x(ph[i], ph[i + 1], mag[i], mag[i + 1], 0.0,
                               log_x=False)
                out["crossover_hz"] = fc
                out["phase_margin_deg"] = 180.0 + pc
    for i in range(len(freq) - 1):
        # the first time the phase reaches -180 (mod 360 from the start)
        if (ph[i] > -180.0) != (ph[i + 1] > -180.0):
            f180 = _interp_x(freq[i], freq[i + 1], ph[i], ph[i + 1], -180.0)
            m = _interp_x(mag[i], mag[i + 1], ph[i], ph[i + 1], -180.0,
                          log_x=False)
            out["phase_cross_hz"] = f180
            out["gain_margin_db"] = -m
            break
    return out


def loop_margins(freq: list[float], v_ret: list, v_inj: list) -> dict:
    """Series voltage injection between the loop's driven node (v_ret, the
    return side) and the node it feeds (v_inj): T = -v_ret / v_inj."""
    T = []
    for a, b in zip(v_ret, v_inj):
        b = _c(b)
        T.append(-_c(a) / b if b != 0 else complex(1e300, 0))
    return margins_from_T([_c(f).real for f in freq], T)


def settle_time(t: list[float], y: list[float], final: float, band: float,
                t0: float = 0.0, t1: float | None = None) -> float | None:
    """Time from t0 until y last enters final +- band and stays, looking
    only up to t1 (default: the end of the record). None when y is still
    outside the band at t1."""
    last_out, last_y = None, None
    for ti, yi in zip(t, y):
        if ti < t0:
            continue
        if t1 is not None and ti > t1:
            break
        last_y = yi
        if abs(yi - final) > band:
            last_out = ti
    if last_y is None:
        return None
    if last_out is None:
        return 0.0
    if abs(last_y - final) > band:
        return None
    return last_out - t0


def band_edges(freq: list, H: list, f_ref: float | None = None,
               drop_db: float = 3.0) -> dict:
    """Pass band of a sampled response H(f): {"gain_db" at f_ref, "f_ref_hz",
    "f_lo_hz", "f_hi_hz" (the nearest frequencies on each side of f_ref
    where |H| is drop_db below gain_db; None when the sweep ends first),
    "peak_db" (max |H| over the sweep minus gain_db)}. With no f_ref the
    reference is the end of the sweep that is within 2 drop_db of the
    maximum (a low or high pass, read in its flat band, so a designed
    resonant peak shows as peak_db), else the maximum (a band pass). Exact
    for any response shape the sweep resolves."""
    f = [_c(x).real for x in freq]
    db = [20 * math.log10(max(abs(_c(h)), 1e-300)) for h in H]
    top = max(db)
    if f_ref is None:
        if db[0] >= top - 2 * drop_db:
            i0 = 0
        elif db[-1] >= top - 2 * drop_db:
            i0 = len(db) - 1
        else:
            i0 = max(range(len(db)), key=db.__getitem__)
        g, f_ref = db[i0], f[i0]
    else:
        i0 = min(range(len(f)), key=lambda i: abs(math.log(f[i] / f_ref)))
        j = i0 + 1 if f[i0] < f_ref and i0 + 1 < len(f) else i0
        k = j - 1 if j > 0 and f[j] >= f_ref else j
        g = db[i0] if j == k else db[k] + (db[j] - db[k]) * (
            math.log(f_ref / f[k]) / math.log(f[j] / f[k]))
    lvl = g - drop_db
    out = {"gain_db": g, "f_ref_hz": f_ref, "f_lo_hz": None,
           "f_hi_hz": None, "peak_db": top - g}
    for i in range(i0, len(f) - 1):
        if db[i] >= lvl > db[i + 1]:
            out["f_hi_hz"] = _interp_x(f[i], f[i + 1], db[i], db[i + 1], lvl)
            break
    for i in range(i0, 0, -1):
        if db[i] >= lvl > db[i - 1]:
            out["f_lo_hz"] = _interp_x(f[i - 1], f[i], db[i - 1], db[i], lvl)
            break
    return out


def band_rms(freq: list[float], density: list[float]) -> float:
    """rms of a density (unit/sqrt(Hz)) over the sampled band, trapezoid
    rule on density^2 in linear frequency."""
    s = 0.0
    for i in range(len(freq) - 1):
        df = freq[i + 1] - freq[i]
        s += 0.5 * (density[i] ** 2 + density[i + 1] ** 2) * df
    return math.sqrt(s)


def ripple_pp(top: str, vin: float, vout: float, iout: float, l: float,
              fsw: float, cout: float, esr: float, cfast: float = 0.0,
              esr_fast: float = 0.0, n: int = 2048, esl: float = 0.0,
              esl_fast: float = 0.0) -> float | None:
    """Peak-to-peak output ripple of a buck or boost in volts: the steady
    current into the output capacitors over one cycle, times their impedance
    at each harmonic. Ideal switches, so no switching spikes (they come from
    layout inductance). `esl` and `esl_fast` are the banks' own inductance:
    it adds a step wherever the current's slope changes, and the impulse it
    makes where the current itself jumps (a boost) is a spike, left out. The
    regulator block passes none. None when the inductor current reaches zero, where
    the duty is no longer the one used here."""
    boost = top == "boost"
    duty = 1 - vin / vout if boost else vout / vin
    if not 0 < duty < 1:
        return None
    il = iout / (1 - duty) if boost else iout
    di = (vin if boost else vin - vout) * duty / (l * fsw)
    if il <= di / 2:
        return None
    # samples sit mid-step, so none falls on a switching edge at n * duty
    t = (np.arange(n) + 0.5) / n
    on = t < duty
    i = il + di * np.where(on, t / duty - 0.5,
                           0.5 - (t - duty) / (1 - duty))
    if boost:
        i = np.where(on, 0.0, i)
    s = 2j * np.pi * fsw * np.arange(1, n // 2 + 1)
    y = 1 / (1 / (s * cout) + esr + s * esl)
    par = 1 / esl if esl else np.inf
    if cfast:
        y = y + 1 / (1 / (s * cfast) + esr_fast + s * esl_fast)
        par += 1 / esl_fast if esl_fast else np.inf
    # the inductance left at high frequency is taken out of the impedance and
    # put back as L di/dt between the edges, so a jump makes no spike
    lhf = 1 / par
    ac = np.fft.rfft(i)
    v = np.fft.irfft(np.concatenate([[0], ac[1:] * (1 / y - s * lhf)]), n)
    if lhf:
        fall = -di * fsw / (1 - duty)
        v = v + lhf * np.where(on, 0.0 if boost else di * fsw / duty, fall)
    return float(np.ptp(v))

"""A buck converter stepped cycle by cycle, to check the averaged model.

Parent: validation of a numerical model against a finer one
Domains: power

The regulator block averages the switching away. This module keeps it: the
switch turns on at the clock, off when the sensed inductor current plus the
slope ramp meets COMP, and the loop gain is read the way a bench analyser
reads it, from a small tone injected between the output and the divider. Same
circuit values, no averaging and no sampling term, so a difference between the
two is the averaged model's own error and what is left against a measured
board is not.

    loop_gain(specs, esr)     [(f, T)] per spec, T complex
    margins(f, T)             {fc, pm, gm}; None where the sweep has none
    at_crossover(f, T, fc)    T scaled so that it crosses 0 dB at fc

    python -m eng.sim.switched     the measured bucks of cases/: board,
                                   switched, averaged (about 10 s)

The last row of a board, "at its fc", is the switched circuit with its gain
raised to the crossover the board really had. What still separates it from the
measured row is phase lag, not gain.

Not modelled: comparator and driver delay, minimum on-time, the error amp's
own bandwidth, switch resistance. The slope ramp is the one that gives the
sampling Q asked for (Ridley 1991), since data sheets rarely state it, so both
models share that input and neither tests it.
"""
from __future__ import annotations

import math

import numpy as np

# Body ESR of one ceramic of 10 uF or more, and how many are fitted on each
# board: scripts/lib/pdnlib.py ESR_CERAMIC, which predates these comparisons.
ESR_ONE = 4e-3
BOARDS = {"tps54331-evm": 2, "tps54360-evm": 2, "tps54424-evm": 1,
          "tps54620-evm": 2}


def loop_gain(specs: list[dict], esr: list[float], q: float | None = None,
              points: int = 20, steps: int = 200, settle: int = 250,
              cycles: int = 1500, amp: float = 7e-4) -> list:
    """Every board and tone is one column, so all step together."""
    from eng.sim.blocks.regulator import Q_SAMPLE
    q = q or Q_SAMPLE

    def col(vals):
        return np.repeat(np.array(vals, float), points)

    def key(k):
        return col([s[k] for s in specs])
    vin, vout, iout, l = key("vin"), key("vout"), key("iout"), key("l")
    cout, dcr, gm, ro = key("cout"), key("dcr"), key("gm"), key("ro_ea")
    rc, cc, chf, ri = key("rc"), key("cc"), key("chf"), key("ri")
    vref, fsw, re = key("vref"), key("fsw"), col(esr)
    beta, duty, dt = vref / vout, vout / vin, 1 / fsw / steps
    # Tones sit on the window's own grid (whole periods), 0.02 to 0.48 fsw.
    f = np.tile(np.geomspace(0.02, 0.48, points), len(specs))
    f = np.round(f * cycles) / cycles * fsw
    w = 2 * np.pi * f
    ramp = np.maximum(0, ((1 / (math.pi * q) + 0.5) / (1 - duty) - 1)
                      * (vin - vout) / l * ri)
    half = (vin - vout) * duty / fsw / 2 / l
    il, vc = iout - half, vout.copy()
    comp = (iout + half) * ri + ramp * duty / fsw
    cz = comp.copy()
    a, b = np.zeros(len(f), complex), np.zeros(len(f), complex)
    for k in range(settle + cycles):
        on = np.ones(len(f), bool)
        for j in range(steps):
            t = (k * steps + j) * dt
            vo = vc + re * (il - iout)
            fb = vo + amp * vout * np.sin(w * t)
            up = il + dt * (vin - vo - dcr * il) / l
            e0 = il * ri + ramp * j * dt - comp
            e1 = up * ri + ramp * (j + 1) * dt - comp
            trip = e1 >= 0
            # the part of this step the switch is still on
            x = on * np.where(trip, np.clip(
                -e0 / np.where(e1 == e0, 1, e1 - e0), 0, 1), 1.0)
            on &= ~trip
            iz = (comp - cz) / rc
            il = il + dt * (x * vin - vo - dcr * il) / l
            vc = vc + dt * (il - iout) / cout
            comp = comp + dt * (gm * (vref - fb * beta) - comp / ro - iz) / chf
            cz = cz + dt * iz / cc
            if k >= settle:
                e = np.exp(-1j * w * t)
                a += vo * e
                b += fb * e
    f, tt = f.reshape(-1, points), (-a / b).reshape(-1, points)
    return list(zip(f, tt))


def margins(f, t) -> dict:
    """t is the loop gain with the sign that makes -180 deg the limit."""
    db = 20 * np.log10(np.abs(t))
    ph = np.degrees(np.unwrap(np.angle(t)))
    ph -= 360 * math.ceil(ph[0] / 360) if ph[0] > 0 else 0
    lf = np.log10(f)

    def at(y, level, z):
        for i in range(len(y) - 1):
            if y[i] >= level > y[i + 1]:
                r = (level - y[i]) / (y[i + 1] - y[i])
                return float(z[i] + r * (z[i + 1] - z[i]))
        return None
    fc, pm, gm = at(db, 0, lf), at(db, 0, ph), at(ph, -180, -db)
    return {"fc": fc and 10 ** fc, "pm": None if pm is None else 180 + pm,
            "gm": gm}


def at_crossover(f, t, fc: float):
    return t / np.exp(np.interp(np.log(fc), np.log(f), np.log(np.abs(t))))


def main() -> int:
    from eng.sim import measured
    cases = [measured.load_case(c) for c in BOARDS]
    esr = [ESR_ONE / n for n in BOARDS.values()]
    ref = loop_gain([c["spec"] for c in cases], esr)
    print(f"{'board':14}{'':10}{'fc kHz':>8}{'pm deg':>8}{'gm dB':>8}")
    for c, e, (f, t) in zip(cases, esr, ref):
        c["rows"] = [r for r in c["rows"] if r["key"] in ("fc", "pm", "gm")]
        block = measured.predict(c)
        c["spec"]["esr"] = e
        meas = {r["key"]: r["meas"] for r in c["rows"]}
        for name, m in (("measured", meas),
                        ("switched", margins(f, t)),
                        ("averaged", measured.predict(c)),
                        ("  ESR 5m", block),
                        ("at its fc", margins(
                            f, at_crossover(f, t, meas["fc"])))):
            v = [m["fc"] and m["fc"] / 1e3, m["pm"], m["gm"]]
            print(f"{c['id']:14}{name:10}" + "".join(
                f"{'none' if x is None else format(x, '.1f'):>8}"
                for x in v))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

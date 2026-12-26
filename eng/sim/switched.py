"""A buck or boost stepped cycle by cycle, to check the averaged model.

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
    load_step(specs, esr)     [{dip, ovs}] per spec, volts
    ripple(specs, esr)        [volts peak to peak] per spec
    margins(f, T)             {fc, pm, gm}; None where the sweep has none
    at_crossover(f, T, fc)    T scaled so that it crosses 0 dB at fc

    python -m eng.sim.switched     the measured bucks of cases/: board,
                                   switched, averaged (about 10 s)
    python -m eng.sim.switched boost   the same for the two boosts, with
                                   their load steps (about 20 s)
    python -m eng.sim.switched ramp    every measured buck's phase margin
                                   error with the assumed slope ramp and
                                   with the ones in TI's own models (20 s)

The last row of a board, "at its fc", is the switched circuit with its gain
raised to the crossover the board really had. What still separates it from the
measured row is phase lag, not gain.

Not modelled: comparator and driver delay, minimum on-time, the error amp's
own bandwidth, switch resistance. The slope ramp is the block's (the chip's in
RAMP_A, else the one that gives the assumed sampling Q, Ridley 1991), so both
models share that input and neither tests it; `ramp` does. A boost's diode has
no drop.
"""
from __future__ import annotations

import math
import sys

import numpy as np

from eng.sim.blocks.regulator import (Q_SAMPLE, RAMP_A, q_of_ramp,
                                      sampling_q)

# Body ESR of one ceramic of 10 uF or more, and how many are fitted on each
# board: scripts/lib/pdnlib.py ESR_CERAMIC, which predates these comparisons.
ESR_ONE = 4e-3
BOARDS = {"tps54331-evm": 2, "tps54360-evm": 2, "tps54424-evm": 1,
          "tps54620-evm": 2}
BOOSTS = {"tps55340-evm": 3, "lm3478-boost": 3}
DCR = 0.03            # the block's own default
ESR = 5e-3            # likewise
# Slope ramp in A of switch current per whole cycle, as TI's own models of the
# chip have it: (average model, switching model), None where there is no
# readable one. The block takes the average model's (RAMP_A). Files and
# stand-ins: MEASURED.md, "Buck phase margin". They were looked up after the
# plots were read, but none is chosen by its own board's result; the TPS54319
# was predicted with its average model's ramp before that. The TPS54318 has no
# plot of its own: it checks the block against this circuit only.
RAMPS = {f"{chip.lower()}-evm": (RAMP_A.get(chip[:8], (None,))[0], switching)
         for chip, switching in {
             "TPS54218": None, "TPS54618": 5.76, "TPS54388": 5.82,
             "TPS57114": 5.82, "TPS54424": None, "TPS54620": 3.75,
             "TPS54331": 6.1, "TPS54360": None, "TPS54340Q": None,
             "TPS54361": None, "TPS54561": None, "TPS54622": 3.75,
             "TPS54318": 5.25, "TPS54319": None}.items()}


class _Cell:
    """The power stage and its type II compensation, one column per run,
    stepped together. start: each column's load current at t = 0."""

    def __init__(self, specs, esr, n: int, q, steps: int, start=None):
        def col(vals):
            return np.repeat(np.array(vals, float), n)

        def key(k):
            return col([s[k] for s in specs])
        self.boost = col([s["topology"] == "boost" for s in specs]) > 0
        self.vin, self.vout, self.iout = key("vin"), key("vout"), key("iout")
        self.l, self.cout, self.gm = key("l"), key("cout"), key("gm")
        self.ro, self.rc, self.cc = key("ro_ea"), key("rc"), key("cc")
        self.chf, self.ri, self.vref = key("chf"), key("ri"), key("vref")
        self.fsw, self.re = key("fsw"), col(esr)
        self.dcr = col([s.get("dcr", DCR) for s in specs])
        q = col([q or s.get("q_sample") or sampling_q(s)[0] for s in specs])
        self.beta, self.steps = self.vref / self.vout, steps
        self.dt = 1 / self.fsw / steps
        load = self.iout if start is None else col(start)
        # inductor current, the slope it is sensed with, and the duty
        mid = np.where(self.boost, load * self.vout / self.vin, load)
        drop = self.dcr * mid
        duty = np.where(self.boost, 1 - (self.vin - drop) / self.vout,
                        self.vout / self.vin)
        rise = np.where(self.boost, self.vin - drop,
                        self.vin - self.vout) / self.l
        self.ramp = np.maximum(0, ((1 / (math.pi * q) + 0.5) / (1 - duty)
                                   - 1) * rise * self.ri)
        half = rise * duty / self.fsw / 2
        self.il, self.vc = mid - half, self.vout.copy()
        self.comp = (mid + half) * self.ri + self.ramp * duty / self.fsw
        self.cz = self.comp.copy()
        self.feed = np.ones(len(mid))  # share of the step L feeds the output

    def vo(self, load):
        return self.vc + self.re * (self.feed * self.il - load)

    def step(self, j: int, vo, fb, load) -> None:
        """Step j of a cycle: vo is the output, fb what the divider sees."""
        if j == 0:
            self.on = np.ones(len(vo), bool)
        dt, il, comp = self.dt, self.il, self.comp
        up = il + dt * (self.vin - np.where(self.boost, 0, vo)
                        - self.dcr * il) / self.l
        iz = (comp - self.cz) / self.rc
        # COMP at the end of the step too: held still, it left a dead band
        # where the switch turns off on a step's edge
        self.comp = comp + dt * (self.gm * (self.vref - fb * self.beta)
                                 - comp / self.ro - iz) / self.chf
        e0 = il * self.ri + self.ramp * j * dt - comp
        e1 = up * self.ri + self.ramp * (j + 1) * dt - self.comp
        trip = e1 >= 0
        # the part of this step the switch is still on
        x = self.on * np.where(trip, np.clip(
            -e0 / np.where(e1 == e0, 1, e1 - e0), 0, 1), 1.0)
        self.on &= ~trip
        self.feed = np.where(self.boost, 1 - x, 1.0)
        drive = np.where(self.boost, self.vin, x * self.vin)
        il = il + dt * (drive - self.feed * vo - self.dcr * il) / self.l
        # a boost's diode does not conduct backwards
        self.il = np.where(self.boost, np.maximum(il, 0), il)
        self.vc = self.vc + dt * (self.feed * self.il - load) / self.cout
        self.cz = self.cz + dt * iz / self.cc


def loop_gain(specs: list[dict], esr: list[float], q: float | None = None,
              points: int = 20, steps: int = 200, settle: int = 250,
              cycles: int = 1500, amp: float = 7e-4,
              low: float = 0.02, tones=None) -> list:
    """Every board and tone is one column, so all step together. q: the
    sampling Q for all of them, else each spec's own q_sample. tones: each
    board's own list of `points` frequencies in Hz, else low to 0.48 fsw."""
    c = _Cell(specs, esr, points, q, steps)
    f = (np.tile(np.geomspace(low, 0.48, points), len(specs))
         if tones is None else np.ravel(tones) / c.fsw)
    # Tones sit on the window's own grid (whole periods).
    f = np.round(f * cycles) / cycles * c.fsw
    w = 2 * np.pi * f
    a, b = np.zeros(len(f), complex), np.zeros(len(f), complex)
    for k in range(settle + cycles):
        for j in range(steps):
            t = (k * steps + j) * c.dt
            vo = c.vo(c.iout)
            fb = vo + amp * c.vout * np.sin(w * t)
            c.step(j, vo, fb, c.iout)
            if k >= settle:
                e = np.exp(-1j * w * t)
                a += vo * e
                b += fb * e
    f, tt = f.reshape(-1, points), (-a / b).reshape(-1, points)
    return list(zip(f, tt))


def load_step(specs: list[dict], esr: list[float], steps: int = 60,
              settle: int = 1200, hold: int = 1500) -> list[dict]:
    """Each spec's load from i_lo to iout and back, at its slew (A/s):
    [{dip, ovs}] in volts, both from the full-load level, on the output
    averaged over each cycle (no ripple), as the block reads them."""
    lo = np.array([s["i_lo"] for s in specs], float)
    c = _Cell(specs, esr, 1, None, steps, start=lo)
    slew = np.array([s.get("slew", 1e6) for s in specs], float)
    mean = np.zeros((settle + 2 * hold, len(specs)))
    for k in range(len(mean)):
        for j in range(steps):
            t = (k * steps + j) * c.dt
            on = np.minimum(slew * np.maximum(0, t - settle / c.fsw),
                            c.iout - lo)
            off = np.minimum(slew * np.maximum(
                0, t - (settle + hold) / c.fsw), c.iout - lo)
            load = lo + on - off
            vo = c.vo(load)
            c.step(j, vo, vo, load)
            mean[k] += vo / steps
    full = mean[settle + hold - hold // 4:settle + hold].mean(axis=0)
    return [{"dip": float(d), "ovs": float(o)} for d, o in zip(
        full - mean[settle:settle + hold].min(axis=0),
        mean[settle + hold:].max(axis=0) - full)]


def ripple(specs: list[dict], esr: list[float], steps: int = 300,
           settle: int = 900) -> list[float]:
    """Each spec's steady output ripple at iout, volts peak to peak."""
    c = _Cell(specs, esr, 1, None, steps)
    last = np.zeros((steps, len(specs)))
    for _ in range(settle):
        for j in range(steps):
            last[j] = vo = c.vo(c.iout)
            c.step(j, vo, vo, c.iout)
    return [float(x) for x in np.ptp(last, axis=0)]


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


def boosts() -> int:
    """Both boosts: every measured number, beside the two circuits."""
    from eng.sim import measured
    todo = []  # (board, row, spec with the row's own changes)
    for cid in BOOSTS:
        c = measured.load_case(cid)
        c["spec"]["esr"] = ESR_ONE / BOOSTS[cid]
        got = measured.predict(c)
        for r in c["rows"]:
            todo.append((cid, r, {**c["spec"], **r.get("with", {})},
                         got[r["key"]]))
    print(f"{'board':14}{'number':9}{'measured':>10}{'switched':>10}"
          f"{'averaged':>10}")
    for keys, run in ((("fc", "pm", "gm"), lambda s, e: [
            margins(*x) for x in loop_gain(s, e, points=24, steps=150,
                                           settle=900, low=0.003)]),
                      (("dip", "ovs"), load_step)):
        rows = [t for t in todo if t[1]["key"].split("_")[0] in keys]
        ref = run([t[2] for t in rows], [t[2]["esr"] for t in rows])
        for (cid, r, _, avg), m in zip(rows, ref):
            v = [r["meas"], m[r["key"].split("_")[0]], avg]
            print(f"{cid:14}{r['key']:9}" + "".join(
                f"{'none' if x is None else format(x, '.4g'):>10}"
                for x in v))
    return 0


def every_ramp(points: int = 20, steps: int = 200, cycles: int = 1500,
               ) -> dict:
    """{(board, i): (block, switched)}, each {fc, pm, gm}, for every measured
    buck with the assumed slope ramp (i = 0) and its own in RAMPS (1, 2),
    whichever of them the block takes by itself."""
    from eng.sim import measured
    runs, want = {}, {"fc": "loop_fc_hz", "pm": "loop_pm_deg",
                      "gm": "loop_gm_db"}
    for cid, amps in RAMPS.items():
        c = measured.load_case(cid)
        row = next(r for r in c["rows"] if r["key"] == "pm")
        s = {**c["spec"], **row.get("with", {})}
        s = {"esr": ESR, "ro_ea": 10e6,
             "chf": 1 / (math.pi * s["rc"] * s["fsw"]), **s}
        for i, a in enumerate((0, *amps)):
            if a is not None:
                spec = {**s, "q_sample": q_of_ramp(s, a) if a else Q_SAMPLE}
                runs[cid, i] = spec, measured.predict(
                    {**c, "spec": spec, "rows": [
                        {"key": k, "metric": m} for k, m in want.items()]})
    ref = loop_gain([s for s, _ in runs.values()],
                    [s["esr"] for s, _ in runs.values()],
                    points=points, steps=steps, cycles=cycles)
    return {k: (block, margins(*x))
            for (k, (_, block)), x in zip(runs.items(), ref)}


def ramps() -> int:
    """Every measured buck: phase margin error with the assumed slope ramp,
    then with TI's own, in the averaged block and in this circuit."""
    from eng.sim import measured
    meas = {cid: r["meas"] for cid in RAMPS
            for r in measured.load_case(cid)["rows"]
            if r["key"] == "pm" and "meas" in r}
    got = {k: [m["pm"] - meas[k[0]] for m in v]
           for k, v in every_ramp().items() if k[0] in meas}
    print("phase margin error, simulated less measured, deg: "
          "averaged block / switched")
    print(f"{'board':14}{'measured':>9}{'assumed ramp':>16}"
          f"{'average model':>16}{'switching model':>17}")
    for cid in meas:
        print(f"{cid:14}{meas[cid]:9.1f}" + "".join(
            format("{:+.1f} / {:+.1f}".format(*got[cid, i])
                   if (cid, i) in got else "-", f">{w}")
            for i, w in enumerate((16, 16, 17))))
    return 0


def main(argv: list[str] | None = None) -> int:
    what = sys.argv[1:] if argv is None else argv
    if what in (["boost"], ["ramp"]):
        return boosts() if what == ["boost"] else ramps()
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

"""Can two load-step plots in a small linear regulator's sheet give its others?

Parent: validation of a numerical model against measured plots

The regulator block drives the pass transistor as a current source with a linear
loop. A real gate has to be moved first, and at no load it is parked well off, so
a small regulator dips 2 to 4 times deeper from no load than from 1 mA
(MEASURED.md, "LDO load step on five small parts"). This is a trial of a gate
that moves at a limited speed. No report uses it unless it passes the test below.

Result: it fails, 17 of 27 within 30 % where 18 were needed, and 7 under 60 % of the
real one (MEASURED.md, "LDO load step: a gate that moves at a limited speed"). The
block keeps its linear loop.

The rule, written before any load-step plot of the three chips was opened:

1. The model. The pass transistor is a square law: its current is x^2 times the
   chip's largest step, where x is the gate's drive over its threshold. The gate moves at
   `up` volts of drive per second for each volt the output is too low, and at
   `down` for each volt it is too high. A lead of 1.2 over the loop's own crossover at
   full load keeps the loop steady (about 50 deg). When x is 0 (no load) the
   gate does not move until the output is `wait` volts low.
2. Setting it. Two plots of the sheet are read first: a step from a light load and
   one from no load, to the same full load with the same edge. Of several such pairs take
   the middle full load, then the slowest edge. `up` comes from the light-load plot's dip,
   `wait` from the no-load plot's dip, `down` from both overshoots (the mean of
   the two misses, as ratios, is none; an overshoot that isn't there is left out).
   Those two plots are never scored.
3. The chips: TPS7A02 (read first: 1 to 100 mA and 0 to 100 mA), TPS7A05 (the same
   two steps, 100 mA/us) and TPS7A21 (1 to 500 mA and 0 to 500 mA in 1 us). None is
   in the set. Picked from the captions: they plot both kinds of step. The TPS7A02's
   front page prints the undershoot of its 1 to 50 mA step (100 mV), and that was
   read while picking: the dip is marked `seen` and not scored.
4. The other plots are predicted, committed and pushed. Then a second agent, who is
   told neither the rule nor the predictions, reads them.
5. A report may use it if two thirds of the scored numbers come within 30 %, more
   than the block gets at 300 kHz, and none is predicted at under 60 % of the
   real one. Otherwise it stays out. MEASURED.md gets the table either way.

Tried first on plots already in the set, so that is no test: KNOWN below, 3 of 6
inside and none under 60 %. (The TLV767 has no pair to the same full load, so its two
outer plots stand in.) The form of the rule (the square law, the wait, two speeds)
was picked on them and on the TPS7A94, LP2985 and LP5907.
"""
import math

LEAD = 1.2          # w * tz at the crossover: atan(1.2) = 50 deg
NS = 1e-9


def step(iref, esr, c, a, b, tr, up, down, wait):
    """Largest departure of the output, V, for a load going from a to b (A) in tr
    (s). Positive: a dip when the load rises, an overshoot when it falls."""
    def lead(k):
        w = math.sqrt(2 * iref * k * math.hypot(1, LEAD) / c)
        return LEAD / w, w
    tu, wu = lead(up)
    td, wd = lead(down)
    dt = min(tr / 200, 0.01 / (wu if b > a else wd), 20e-9)
    sign = 1 if b > a else -1
    x = math.sqrt(a / iref)
    waiting = a == 0
    err = t = worst = 0.0       # err: the capacitor's volts under the target
    for _ in range(2_000_000):
        load = a + (b - a) * min(1.0, t / tr)
        d_i = load - iref * x * x
        now = sign * (err + esr * d_i)
        worst = max(worst, now)
        if t > tr and (now < worst / 2 or (x == 0 and sign < 0)):
            break
        if waiting and err > wait:
            waiting = False
        if not waiting:
            drive = err + tu * d_i / c
            move = up * drive if drive > 0 else down * (err + td * d_i / c)
            x = max(0.0, x + dt * move)
        err += dt * d_i / c
        t += dt
    return worst


def _solve(f, lo, hi, n=40):
    """Where f, which falls as its argument grows, crosses 0 (log scale)."""
    for _ in range(n):
        mid = math.sqrt(lo * hi)
        if f(mid) > 0:
            lo = mid
        else:
            hi = mid
        if hi / lo < 1.001:
            break
    return math.sqrt(lo * hi)


def setting(iref, esr, light, none):
    """(up, down, wait) from two plots, each (a, b, tr, c, dip, overshoot)."""
    def dip(p, up, wait=0.0):
        return step(iref, esr, p[3], p[0], p[1], p[2], up, up, wait)
    up = _solve(lambda k: dip(light, k) - light[4], 1e3, 1e10)
    seen = [p for p in (light, none) if p[5]]
    down = _solve(lambda k: sum(math.log(max(step(
        iref, esr, p[3], p[1], p[0], p[2], up, k, 0.0), 1e-9) / p[5])
        for p in seen), 1e3, 1e10) if seen else up
    wait = 0.0
    if dip(none, up) < none[4]:
        wait = _solve(lambda w: none[4] - dip(none, up, w), 1e-4, none[4])
    return up, down, wait


def predict(iref, esr, light, none, others):
    """[(dip, overshoot)] in V for others, each (a, b, tr, c)."""
    up, down, wait = setting(iref, esr, light, none)
    return (up, down, wait), [
        (step(iref, esr, c, a, b, tr, up, down, wait),
         step(iref, esr, c, b, a, tr, up, down, wait))
        for a, b, tr, c in (p[:4] for p in others)]


# Plots already in eng/sim/cases and reference/ldo_load_step.yaml:
# name: (largest step A, esr, [read first: light, none], [the others]), each plot
# (from A, to A, edge s, effective cout F, dip V, overshoot V).
KNOWN = {
    "TPS7A20": (0.3, 0.015,
                [(1e-3, 0.3, 1e-6, 0.965e-6, 0.039, 0.0065),
                 (0, 0.3, 1e-6, 0.965e-6, 0.169, None)],
                [(1e-3, 0.3, 0.2e-6, 0.965e-6, 0.079, 0.020),
                 (0, 0.3, 0.2e-6, 0.965e-6, 0.168, 0.0098)]),
    "TLV767": (1.0, 0.015,
               [(1e-3, 1.0, 2e-6, 0.93e-6, 0.375, 0.260),
                (0, 0.1, 0.25e-6, 0.93e-6, 0.150, 0.105)],
               [(0.25, 0.85, 0.75e-6, 0.93e-6, 0.113, 0.115)]),
}


def known():
    """(inside, under 60 %, of) on the held-out plots of KNOWN."""
    got = []
    for iref, esr, first, others in KNOWN.values():
        _, out = predict(iref, esr, *first, others)
        got += [m / r for p, o in zip(others, out)
                for m, r in zip(o, p[4:]) if r]
    return (sum(abs(g - 1) <= 0.3 for g in got), sum(g < 0.6 for g in got),
            len(got))


CASES = ("tps7a02-ds", "tps7a05-ds", "tps7a21-ds")


def table(cases=CASES):
    """One row per scored number: the reading, the block's blind number and the
    rule's, as written in the cases before the plots were read."""
    from eng.sim import measured
    out = []
    for cid in cases:
        c = measured.load_case(cid)
        out += [{"case": cid, "row": r["key"], "meas": r["meas"],
                 "block": r["blind"], "gate": float(c["gate"][r["key"]])}
                for r in c["rows"] if r.get("blind") is not None
                and r.get("meas")]
    return out


def score(rows, who):
    """(within 30 %, under 60 % of the real one, of)."""
    got = [r[who] / r["meas"] for r in rows]
    return (sum(abs(g - 1) <= 0.3 for g in got), sum(g < 0.6 for g in got),
            len(got))


def passes(rows):
    """The rule's own bar, point 5 above."""
    (k, low, n), block = score(rows, "gate"), score(rows, "block")[0]
    return 3 * k >= 2 * n and k > block and low == 0


if __name__ == "__main__":
    for name, (iref, esr, first, others) in KNOWN.items():
        s, out = predict(iref, esr, *first, others)
        print(name, "up %.3g down %.3g wait %.3g" % s)
        for p, o in zip(others, out):
            print("  ", p[:3], "real", p[4:], "model %.3f %.3f" % o)
    print("inside, under 60 %, of:", known())

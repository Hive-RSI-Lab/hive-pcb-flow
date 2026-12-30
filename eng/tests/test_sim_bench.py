"""eng.sim.bench and the ledger runner, on a fake solver (no ngspice).

The fake reads a deck's .param and .temp lines and returns measures a
Python function computes from them, so every worst case below is exact.
The corners, Monte Carlo and lost points come from eng.tolerance.
"""
import math
import re

import pytest

from eng import sim
from eng.sim import bench as B
from eng.sim import blocks
from eng.sim.blocks import protect


class Fake:
    name, kind = "fake", "circuit"

    def __init__(self, fn, up=True):
        self.fn, self.up, self.decks = fn, up, 0

    def available(self):
        return self.up

    def run(self, deck, **kw):
        return self.run_many([deck], **kw)[0]

    def run_many(self, decks, **kw):
        out = []
        for d in decks:
            self.decks += 1
            p = {m.group(1): float(m.group(2)) for m in
                 re.finditer(r"(?m)^\.param (\w+)=(\S+)$", d)}
            t = re.search(r"(?m)^\.temp (\S+)$", d)
            p["temp"] = float(t.group(1)) if t else 25.0
            try:
                out.append({"status": "ok", "measures": self.fn(p)})
            except ZeroDivisionError as e:
                out.append({"status": "error", "error": str(e)})
        return out


def divider(p):
    return {"vout": p["vin"] * p["rb"] / (p["rt"] + p["rb"])}


def spec(**kw):
    s = {"id": "div", "kind": "test",
         "analyses": [{"name": "op", "deck": ".meas op vout FIND v(o)"}],
         "params": {"vin": 10.0, "rt": 1000.0, "rb": 1000.0},
         "tol": {"rt": 0.01, "rb": 0.01},
         "tolerance": {"analysis": "wca"},
         "bounds": [{"measure": "vout", "min": "0.98*vin/2",
                     "max": "1.02*vin/2"}]}
    s.update(kw)
    return s


def test_wca_finds_the_exact_extremes_and_passes():
    r = B.run_bench(spec(), solver=Fake(divider), workers=1)
    assert r["status"] == "pass"
    c = r["checks"][0]
    lo = 10 * 990 / (1010 + 990)              # rb low, rt high
    assert c["min"] == pytest.approx(lo, rel=1e-9)
    assert c["max"] == pytest.approx(10 - lo, rel=1e-9)
    assert c["margin"] == pytest.approx(lo - 4.9, rel=1e-9)
    assert set(r["top3"]["vout"][0]) == {"param", "norm"}


def test_a_broken_bound_is_a_finding_with_its_margin_not_an_error():
    s = spec(bounds=[{"measure": "vout", "min": "0.999*vin/2"}])
    r = B.run_bench(s, solver=Fake(divider), workers=1)
    assert r["status"] == "finding"
    c = r["checks"][0]
    assert not c["ok"] and c["margin"] < 0 and c["worst_at"]


def test_a_pass_inside_the_models_own_error_is_marked_thin():
    """`want` never fails a check; it says a pass leaves too little."""
    def check(**b):
        r = B.run_bench(spec(bounds=[{"measure": "vout", **b}]),
                        solver=Fake(divider), workers=1)
        return r["status"], r["checks"][0].get("thin")
    # vout is 4.95 to 5.05
    assert check(max=6, want={"max": 5.02}) == ("pass", 5.02)
    assert check(min=4, want={"min": "0.5*vin"}) == ("pass", 5.0)
    assert check(max=6, want={"max": 5.5}) == ("pass", None)
    assert check(min=5.2, want={"min": 7}) == ("finding", None)


@pytest.mark.parametrize("bound, reads, flips", [
    # vout is 4.95 to 5.05. A pass turns over toward its bound ...
    ({"max": 6}, "low", True), ({"max": 6}, "high", False),
    ({"min": 4}, "low", False), ({"min": 4}, "high", True),
    ({"max": 6}, "either", True), ({"min": 4}, "either", True),
    # ... and a finding turns over back inside it
    ({"max": 4}, "low", False), ({"max": 4}, "high", True),
    ({"min": 6}, "low", True), ({"min": 6}, "high", False)])
def test_a_missing_input_warns_and_names_the_verdict_it_could_change(
        bound, reads, flips):
    gap = {"input": "edge", "taken": "1 us", "effects": {"vout": reads}}
    s = spec(bounds=[{"measure": "vout", **bound}])
    plain = B.run_bench(s, solver=Fake(divider), workers=1)
    r = B.run_bench({**s, "missing": [gap]}, solver=Fake(divider), workers=1)
    assert "missing_inputs" not in plain and plain["warnings"] == []
    assert (r["status"], r["checks"]) == (plain["status"], plain["checks"])
    assert len(r["warnings"]) == 1
    assert "edge not given, 1 us taken" in r["warnings"][0]
    assert ("It decides" in r["warnings"][0]) is flips
    assert bool(r["missing_inputs"][0]["flips"]) is flips


def test_a_missing_input_off_the_bounds_is_silent_and_a_typo_is_refused():
    gap = {"input": "edge", "taken": "1 us", "effects": {"vout": "low"}}
    r = B.run_bench(spec(bounds=[], missing=[gap]), solver=Fake(divider),
                    workers=1)
    assert r["warnings"] == [] and "missing_inputs" not in r
    for bad in ({"nope": "low"}, {"vout": "lower"}):
        with pytest.raises(ValueError, match="missing input"):
            B.validate(spec(missing=[{**gap, "effects": bad}]))


def test_no_bounds_is_reported_not_pass():
    r = B.run_bench(spec(bounds=[]), solver=Fake(divider), workers=1)
    assert r["status"] == "reported" and r["checks"] == []
    assert r["nominal"]["vout"] == pytest.approx(5.0)


def test_what_a_model_cannot_check_is_said_and_is_never_a_pass():
    left = [{"what": "loop", "why": "not checked, the block has no such mode"}]
    r = B.run_bench(spec(not_checked=left), solver=Fake(divider), workers=1)
    assert r["status"] == "reported" and r["not_checked"] == left
    assert r["checks"][0]["ok"] and "reported_checks" not in r
    worse = spec(not_checked=left, bounds=[{"measure": "vout", "min": 6}])
    assert B.run_bench(worse, solver=Fake(divider),
                       workers=1)["status"] == "finding"


def test_temperature_and_tc_vary_the_value():
    s = spec(tol={}, temps=[-40, 85], tc={"rb": 1000.0}, bounds=[])
    r = B.run_bench(s, solver=Fake(divider), workers=1)
    hot = 1000 * (1 + 1e-3 * 60)
    assert r["spread"]["vout"]["max"] == pytest.approx(
        10 * hot / (1000 + hot), rel=1e-9)


@pytest.mark.parametrize("temps, t", [([85], 85), ([-40], -40), ([40, 85], 40),
                                     ([-40, 85], 25), (None, 25)])
def test_the_nominal_run_is_at_the_temperature_asked_for(temps, t):
    """temps: [85] used to run at 25 C and say nothing."""
    s = spec(tol={}, temps=temps, tc={"rb": 1000.0}, bounds=[],
             tolerance={"analysis": None})
    rb = 1000 * (1 + 1e-3 * (t - 25))
    r = B.run_bench(s, solver=Fake(divider), workers=1)
    assert r["nominal"]["vout"] == pytest.approx(10 * rb / (1000 + rb))
    n = B.run_bench(s, solver=Fake(lambda p: {"vout": p["temp"]}), workers=1)
    assert n["nominal"]["vout"] == t


def test_monte_carlo_beside_wca_gives_yield():
    s = spec(tolerance={"analysis": "wca", "mc": 50, "seed": 3})
    r = B.run_bench(s, solver=Fake(divider), workers=2)
    assert r["mc"]["n"] == 50 and r["mc"]["yield"]["all"] == 1.0


def test_monte_carlo_yield_reads_a_spread_bound_against_nominal():
    """A bound written over the nominal measure (the stage's "gain within
    1 dB of nominal") holds in MC too: a draw outside it is not a yield."""
    s = spec(tol={"rt": 0.2, "rb": 0.2},
             tolerance={"analysis": "wca", "mc": 200, "seed": 3},
             bounds=[{"measure": "vout", "min": "vout - 0.5",
                      "max": "vout + 0.5"}])
    r = B.run_bench(s, solver=Fake(divider), workers=2)
    assert 0 < r["mc"]["yield"]["per_measure"]["vout"] < 1


def test_unavailable_solver_and_bad_spec():
    r = B.run_bench(spec(), solver=Fake(divider, up=False))
    assert r["status"] == "error" and "unavailable" in r["error"]
    with pytest.raises(ValueError, match="no analysis measures"):
        B.validate(spec(bounds=[{"measure": "nope", "max": 1}]))
    with pytest.raises(ValueError, match="parameter name"):
        B.validate(spec(params={"temp": 1.0}))
    out = B.run_benches([spec(), {"id": "bad"}], solver=Fake(divider))
    assert [o["status"] for o in out] == ["pass", "error"]


def test_a_missing_measure_fails_its_check():
    def half(p):
        return {} if p["rt"] > 1000 else divider(p)
    r = B.run_bench(spec(), solver=Fake(half), workers=1)
    c = r["checks"][0]
    assert not c["ok"] and "missing" in c["note"]


def test_expr_is_arithmetic_only():
    assert B.expr("2*x+min(1,y)", {"x": 3, "y": 0.5}) == 6.5
    assert B.expr(None, {}) is None
    for bad in ("__import__('os')", "x.real", "[1]"):
        with pytest.raises(ValueError):
            B.expr(bad, {"x": 1})


def test_run_parallel_keeps_order():
    f = Fake(lambda p: {"k": p["k"]})
    decks = [f".param k={i}\n" for i in range(7)]
    got = sim.run_parallel(f, decks, workers=3)
    assert [g["measures"]["k"] for g in got] == list(range(7))


def test_flat_result_and_ledger_runner(monkeypatch):
    r = B.run_bench(spec(), solver=Fake(divider), workers=1)
    flat = blocks.flat_result(r)
    assert flat["status"] == "pass" and flat["vout"] == pytest.approx(5.0)
    assert flat["vout_headroom"] == pytest.approx(r["checks"][0]["margin"])
    with pytest.raises(RuntimeError):
        blocks.flat_result({"status": "error", "error": "x"})

    seen = {}

    def fake_bench(kind, p):
        seen.update(kind=kind, p=p)
        return spec(params={"vin": p["vin"], "rt": p["rt"], "rb": 1000.0})
    monkeypatch.setattr(blocks, "bench", fake_bench)
    run = blocks.ledger_runner(solver=Fake(divider), workers=1,
                               num=lambda s: {"1k": 1000.0}[s] if s in
                               ("1k",) else float(s))
    res = run("stage", {"vin": 10, "rt": "1k", "input": "1k"})
    assert seen["kind"] == "stage" and seen["p"]["rt"] == 1000.0
    assert seen["p"]["input"] == "1k"          # a name key stays a string
    assert res["vout_headroom"] > 0 and math.isfinite(res["vout_min"])


class Stubborn(Fake):
    """Fails to converge unless the deck carries a gear option, as a vendor
    model's operating point does at an unlucky corner."""

    def run_many(self, decks, **kw):
        out = super().run_many(decks, **kw)
        return [{"status": "error", "error": "no convergence: gmin stepping "
                 "failed"} if "method=gear" not in d else r
                for d, r in zip(decks, out)]


def test_a_run_that_does_not_converge_is_run_again_with_other_options():
    r = B.run_bench(spec(), solver=Stubborn(divider), workers=1)
    assert r["status"] == "pass" and "run_errors" not in r
    assert r["converge"]["retried"] == r["converge"]["rescued"] > 0
    assert r["checks"][0]["min"] == pytest.approx(10 * 990 / 2000, rel=1e-9)


def test_a_run_no_option_rescues_is_a_run_error():
    class Never(Fake):
        def run_many(self, decks, **kw):
            return [{"status": "error", "error": "no convergence: x"}
                    for _ in decks]
    r = B.run_bench(spec(), solver=Never(divider), workers=1)
    assert r["status"] == "error" and "no convergence" in r["error"]
    assert r["converge"]["rescued"] == 0


class Shifted(Fake):
    """Fails to converge, whatever the options, while the deck still has
    its shifted ground: a vendor model that solves only unshifted."""

    def run_many(self, decks, **kw):
        out = super().run_many(decks, **kw)
        return [{"status": "error", "error": "no convergence: x"}
                if "Vgs g_s 0 DC -5" in d else r for d, r in zip(decks, out)]


def test_a_run_the_ladder_cannot_rescue_gets_the_spec_fallback_edits():
    an = [{"name": "op", "deck": ".meas op vout FIND v(o)\n"
           "Vgs g_s 0 DC -5\n.nodeset v(o)=0"}]
    fb = {"edits": [["Vgs g_s 0 DC -5", "Vgs g_s 0 DC 0"],
                    [".nodeset v(o)=0", "*"]], "why": "unshift"}
    r = B.run_bench(spec(analyses=an, fallback=fb),
                    solver=Shifted(divider), workers=1)
    assert r["status"] == "pass" and "run_errors" not in r
    c = r["converge"]
    assert c["retried"] == c["rescued"] == c["fallback"] > 0
    r = B.run_bench(spec(analyses=an), solver=Shifted(divider), workers=1)
    assert r["status"] == "error" and "fallback" not in r["converge"]


class Guarded(Shifted):
    """Shifted, and answers the guard's .op decks with v(o) = `vo`; keeps
    every deck it ran, in order."""

    def __init__(self, fn, vo):
        super().__init__(fn)
        self.vo, self.seen = vo, []

    def run_many(self, decks, **kw):
        self.seen += decks
        out = super().run_many(decks, **kw)
        return [{"status": "ok", "measures": {},
                 "vectors": {"v(o)": [self.vo]}}
                if d.rstrip().endswith(".op\n.end") else r
                for d, r in zip(decks, out)]


def test_the_fallback_is_checked_against_its_guard():
    an = [{"name": "op", "deck": ".meas op vout FIND v(o)\n"
           "Vgs g_s 0 DC -5\n.nodeset v(o)=0"}]
    fb = {"edits": [["Vgs g_s 0 DC -5", "Vgs g_s 0 DC 0"],
                    [".nodeset v(o)=0", "*"]], "why": "unshift",
          "guard": [{"vector": "v(o)", "min": -1, "max": 6}]}
    sol = Guarded(divider, 2.5)
    r = B.run_bench(spec(analyses=an, fallback=fb), solver=sol, workers=1)
    assert r["status"] == "pass" and "false_point" not in r["converge"]
    assert any("fallback" in w for w in r.get("warnings", []))
    edited = [d for d in sol.seen if "Vgs g_s 0 DC 0" in d]
    assert edited and all(".nodeset" not in d for d in edited)
    first = next(i for i, d in enumerate(sol.seen) if d in edited)
    assert any("Vgs g_s 0 DC -5" in d for d in sol.seen[:first])
    op = [d for d in edited if d.rstrip().endswith(".op\n.end")]
    assert op and all(".meas" not in d for d in op)
    sol = Guarded(divider, 496.0)
    r = B.run_bench(spec(analyses=an, fallback=fb), solver=sol, workers=1)
    c = r["converge"]
    assert r["status"] == "error" and c["false_point"] == c["retried"] > 0
    assert "false point" in str(r.get("run_errors") or r)


def test_the_op_deck_drops_continued_measures_and_control_blocks():
    deck = ("* t\nR1 a 0 1k\n.meas ac g FIND vdb(o)\n+ AT=1k\n"
            ".control\nrun\n.endc\n.options gmin=1e-12\n.ac dec 10 1 1e6\n.end\n")
    op = B._op_deck(deck)
    assert op == "* t\nR1 a 0 1k\n.options gmin=1e-12\n.op\n.end\n"
    # ngspice joins a + line to the last real line, past comments and
    # blanks: the continuation of a dropped .meas must not land on R1
    deck = "t\nR1 a 0 1k\n.meas ac g FIND vdb(o)\n* at 1k\n\n+ AT=1k\n.end\n"
    assert B._op_deck(deck) == "t\nR1 a 0 1k\n* at 1k\n\n.op\n.end\n"


class GearOnly(Guarded):
    """The guard's .op reads a false v(o) unless the deck runs gear."""

    def run_many(self, decks, **kw):
        out = super().run_many(decks, **kw)
        return [{**r, "vectors": {"v(o)": [496.0]}}
                if d.rstrip().endswith(".op\n.end") and "method=gear" not in d
                else r for d, r in zip(decks, out)]


def test_a_point_turned_away_then_solved_later_is_not_a_false_point():
    an = [{"name": "op", "deck": ".meas op vout FIND v(o)\n"
           "Vgs g_s 0 DC -5\n.nodeset v(o)=0"}]
    fb = {"edits": [["Vgs g_s 0 DC -5", "Vgs g_s 0 DC 0"],
                    [".nodeset v(o)=0", "*"]], "why": "unshift",
          "guard": [{"vector": "v(o)", "min": -1, "max": 6}]}
    r = B.run_bench(spec(analyses=an, fallback=fb),
                    solver=GearOnly(divider, 2.5), workers=1)
    c = r["converge"]
    assert r["status"] == "pass" and c["fallback"] > 0
    assert "false_point" not in c


class Hangs(Fake):
    """Times out wherever `when(params)` holds: a point that never ran."""

    def __init__(self, fn, when):
        super().__init__(fn)
        self.when = when

    def run_many(self, decks, **kw):
        out = super().run_many(decks, **kw)
        for i, d in enumerate(decks):
            p = {m.group(1): float(m.group(2)) for m in
                 re.finditer(r"(?m)^\.param (\w+)=(\S+)$", d)}
            if self.when(p):
                out[i] = {"status": "error", "error": "timeout after 60 s"}
        return out


def product(**kw):
    return spec(**{"id": "xy", "params": {"x": 1.0, "y": 1.0},
                   "analyses": [{"name": "op",
                                 "deck": ".meas op m FIND v(o)"}],
                   "tol": {"x": 0.1, "y": 0.1},
                   "bounds": [{"measure": "m", "max": 1.15}], **kw})


def xy(p):
    return {"m": p["x"] * p["y"]}


@pytest.mark.parametrize("analysis", ["corners", "wca", "mc"])
def test_a_worst_point_that_did_not_run_is_not_a_pass(analysis):
    """m = x*y, each +-10 %, max 1.15: the only failing corner (both high,
    1.21) times out. Dropping it would read 0.99..1.0 or so and pass."""
    s = product(tolerance={"analysis": analysis, "n": 50})
    r = B.run_bench(s, solver=Hangs(xy, lambda p: p["x"] > 1.05
                                    and p["y"] > 1.05), workers=1)
    assert r["status"] == "unjudged", r["checks"]
    c = r["checks"][0]
    assert c["ok"] is None and c["note"].startswith("not judged")
    assert any("timeout" in e for e in r["run_errors"])


def test_an_unknown_sensitivity_is_not_zero():
    """The +h point for x (1.01, DEFAULT_STEP) fails: x's sensitivity is unknown, so EVA cannot
    know which edge of x is worst and the bound is not judged."""
    s = product(bounds=[{"measure": "m", "max": 1.5}])
    r = B.run_bench(s, solver=Hangs(xy, lambda p: 1.0 < p["x"] < 1.02),
                    workers=1)
    c = r["checks"][0]
    assert r["status"] == "unjudged" and c["ok"] is None
    assert "sensitivity unknown for x" in c["note"]


def test_a_failed_bound_beside_an_unjudged_one_is_a_finding():
    s = product(bounds=[{"measure": "m", "max": 1.15},
                        {"measure": "m", "min": 1.5}])
    r = B.run_bench(s, solver=Hangs(xy, lambda p: p["x"] > 1.05
                                    and p["y"] > 1.05), workers=1)
    assert r["status"] == "finding"


class FalseDC(Fake):
    """Every run converges, but where `when(params)` holds the operating
    point is false (inputs 0.49 V apart, as OPA1678's at -40/85 C) unless
    the deck carries a fix: "seed" (a .nodeset from a good operating point)
    or "gmin" (gmin stepping); fix None means nothing moves it. Its .op
    decks answer with bare node names, as ngspice does for vectors "all"."""

    def __init__(self, fn, when, fix):
        super().__init__(fn)
        self.when, self.fix, self.seen = when, fix, []

    def run_many(self, decks, **kw):
        self.seen += decks
        out = super().run_many(decks, **kw)
        for i, d in enumerate(decks):
            if not d.rstrip().endswith(".op\n.end"):
                continue
            p = {m.group(1): float(m.group(2)) for m in
                 re.finditer(r"(?m)^\.param (\w+)=(\S+)$", d)}
            # a seed of both inputs from the good point (4.9, 4.902)
            fixed = (self.fix == "seed" and "v(inp)=4.9" in d
                     and "v(inn)=4.902" in d
                     or self.fix == "gmin" and "gminsteps" in d)
            gap = 0.49 if self.when(p) and not fixed else 0.002
            out[i] = {"status": "ok", "measures": {},
                      "vectors": {"inp": [4.9], "inn": [4.9 + gap],
                                  "vgs#branch": [1e-3]}}
        return out


GUARD = [{"vector": "v(inp)", "minus": "v(inn)", "min": -0.05, "max": 0.05,
          "why": "U1 inputs"}]


def test_a_false_operating_point_is_run_again_from_a_seeded_nodeset():
    sol = FalseDC(divider, lambda p: p["rt"] > 1000, "seed")
    r = B.run_bench(spec(op_guard=GUARD), solver=sol, workers=1)
    c = r["converge"]
    assert r["status"] == "pass" and "run_errors" not in r
    assert c["op_retried"] == c["op_rescued"] > 0 and "false_point" not in c
    seeded = [d for d in sol.seen if "v(inp)=4.9" in d]
    # the seed is node volts only, and replaces the deck's own .nodeset
    assert seeded and all("#" not in d and d.count(".nodeset") == 1
                          for d in seeded)
    # the worst point (rt high) was false, and is measured once rescued
    assert r["checks"][0]["min"] == pytest.approx(10 * 990 / 2000,
                                                  rel=1e-9)


def test_gmin_stepping_is_tried_when_there_is_no_seed():
    sol = FalseDC(divider, lambda p: True, "gmin")
    r = B.run_bench(spec(op_guard=GUARD), solver=sol, workers=1)
    c = r["converge"]
    assert r["status"] == "pass" and c["op_retried"] == c["op_rescued"] > 0
    assert not any("v(inp)=4.9" in d for d in sol.seen)


def test_a_point_that_stays_false_is_not_judged_and_left_out_of_mc():
    s = spec(op_guard=GUARD,
             tolerance={"analysis": "wca", "mc": 40, "seed": 3})
    sol = FalseDC(divider, lambda p: p["rt"] > 1000, None)
    r = B.run_bench(s, solver=sol, workers=1)
    c, mc = r["converge"], r["mc"]
    assert r["status"] == "unjudged" and c["op_rescued"] == 0
    assert c["false_point"] == c["op_retried"] > 0
    assert "false operating point" in r["checks"][0]["note"]
    assert any("op_guard: false point: U1 inputs = -0.49 V" in e
               and "after the seed and gminsteps" in e
               and "saturation on purpose" in e for e in r["run_errors"])
    fp = mc["false_point"]
    assert 0 < fp < 40
    # no measure from a false draw, and the draw counts failed: a stage
    # the design saturates reads the same, and must not lift the yield
    assert mc["measures"]["vout"]["n"] == 40 - fp
    assert mc["yield"]["all"] == pytest.approx((40 - fp) / 40)


def test_a_false_point_with_no_seed_says_no_seed_was_tried():
    """Every point false: no seed exists, so the error says only the
    gminsteps retries ran (#1717's review)."""
    sol = FalseDC(divider, lambda p: True, None)
    r = B.run_bench(spec(op_guard=GUARD), solver=sol, workers=1)
    assert r["status"] == "error" and r["converge"]["op_rescued"] == 0
    e = r["error"]
    assert "op_guard: false point" in e and "no seed to retry with" in e
    assert "the seed and" not in e
    assert not any("v(inp)=4.9" in d for d in sol.seen)


def test_a_linear_operating_point_is_not_flagged():
    sol = FalseDC(divider, lambda p: False, None)
    r = B.run_bench(spec(op_guard=GUARD), solver=sol, workers=1)
    assert r["status"] == "pass" and "converge" not in r
    assert any(d.rstrip().endswith(".op\n.end") for d in sol.seen)
    assert not any("gminsteps" in d for d in sol.seen)


def test_the_guard_reads_ground_as_zero_and_names_a_missing_vector():
    ok = {"status": "ok"}
    g = [{"vector": "0", "minus": "v(inn)", "min": -0.05, "max": 0.05}]
    assert B._guard_why(ok, {"inn": [0.01]}, g) == ""
    assert "false point" in B._guard_why(ok, {"v(inn)": [0.2]}, g)
    assert B._guard_why(ok, {}, g) == "operating point has no 0 - v(inn)"
    assert "has no" in B._guard_why({"status": "error"}, {"inn": [0]}, g)


class NoOp(FalseDC):
    """Every run converges, but no .op deck answers (a timeout)."""

    def run_many(self, decks, **kw):
        out = super().run_many(decks, **kw)
        return [{"status": "error", "error": "timeout"}
                if d.rstrip().endswith(".op\n.end") else r
                for d, r in zip(decks, out)]


def test_a_guard_op_that_fails_is_a_warning_not_a_false_point():
    r = B.run_bench(spec(op_guard=GUARD),
                    solver=NoOp(divider, lambda p: True, None), workers=1)
    assert r["status"] == "pass" and "converge" not in r
    assert any(w.startswith("op_guard not checked at") for w in
               r["warnings"])


def test_analyses_that_share_an_operating_point_run_one_op():
    """ac, noise and loop decks of one point differ in their titles and
    source AC values only: one .op checks them all."""
    two = [{"name": "ac", "deck": "Vs in 0 DC 1 AC {a}\n"
            ".meas op vout FIND v(o)"},
           {"name": "loop", "deck": "Vs in 0 DC 1 AC 0\n"
            ".meas op vb FIND v(o)"}]
    sol = FalseDC(divider, lambda p: False, None)
    r = B.run_bench(spec(op_guard=GUARD, analyses=two,
                         params={"vin": 10.0, "rt": 1000.0, "rb": 1000.0,
                                 "a": 1.0},
                         tolerance={"analysis": None}), solver=sol,
                    workers=1)
    ops = [d for d in sol.seen if d.rstrip().endswith(".op\n.end")]
    assert r["status"] == "pass" and len(ops) == 1 and r["runs"] == 3


@pytest.mark.parametrize("g", [{"vector": "v(a)", "min": 0.1, "max": -0.1},
                               {"vector": "v(a)", "max": 0.1},
                               {"min": -0.1, "max": 0.1}])
def test_a_bad_op_guard_is_a_spec_error(g):
    with pytest.raises(ValueError, match="op_guard"):
        B.validate(spec(op_guard=[g]))


@pytest.mark.parametrize("a,b,same", [
    ("Vs in 0 DC 1 AC {a}", "Vs in 0 DC 1 AC 0", True),
    ("Vs in 0 DC 1 AC 1", "Vs in 0 DC 2 AC 1", False),
    ("V1 a 0\nac 5 b", "V1 a 0\nac 6 b", False),
    ("V1 a 0 ac sin(0 1 1k)", "V1 a 0 ac sin(2 1 1k)", False)])
def test_the_op_key_leaves_out_only_ac_values(a, b, same):
    k = [B._op_key(f"* t\n{d}\n.op\n.end\n") for d in (a, b)]
    assert (k[0] == k[1]) is same


def two_ends(k, lo, hi_lost=False, extra=()):
    """vout at one end of a range and vhi = k vout at the other, both
    bounded below by lo * vin / 2 (vhi never comes back with hi_lost)."""
    def fn(p):
        v = divider(p)["vout"]
        return {"vout": v} if hi_lost else {"vout": v, "vhi": k * v}
    s = spec(analyses=[{"name": "op", "deck": ".meas op vout FIND v(o)"},
                       {"name": "hi", "deck": ".meas op vhi FIND v(h)"}],
             bounds=[{"measure": "vout", "min": f"{lo}*vin/2", "why": "w",
                      "ends": {"measure": "vhi", "what": "k 1..k (src)",
                               "at": ["k 1", f"k {k}"]}}, *extra])
    return B.run_bench(s, solver=Fake(fn), workers=1)


def test_ends_that_both_pass_pass_with_the_worse_margin():
    r = two_ends(1.5, 0.9)
    assert r["status"] == "pass" and "reported_checks" not in r
    c = r["checks"][0]
    lo = 10 * 990 / (1010 + 990)
    assert c["margin"] == pytest.approx(lo - 4.5, rel=1e-9)
    assert c["min"] == pytest.approx(lo, rel=1e-9)  # the same end's
    e = c["ends"]
    assert e["measure"] == "vhi" and e["judged_at"] == "k 1"
    assert [x["ok"] for x in e["each"]] == [True, True]
    assert e["what"] == "k 1..k (src)" and "note" not in c
    assert blocks.flat_result(r)["vout_headroom"] == c["margin"]


def test_ends_that_both_fail_are_a_finding_shown_at_the_worse_end():
    r = two_ends(0.5, 1.1)
    assert r["status"] == "finding"
    c = r["checks"][0]
    e = c["ends"]
    assert c["ok"] is False and [x["ok"] for x in e["each"]] == [False] * 2
    # every number is the worse end's (vhi = vout / 2), not a mix
    assert e["judged_at"] == "k 0.5" and c["measure"] == "vout"
    assert c["margin"] == pytest.approx(e["each"][1]["margin"])
    assert c["nom"] == pytest.approx(e["each"][1]["nom"])
    assert c["min"] - c["lo_bound"] == pytest.approx(c["margin"])


def test_ends_that_straddle_the_bound_are_reported_naming_the_failed_end():
    r = two_ends(0.5, 0.9)           # vout passes, vhi = vout / 2 fails
    assert r["status"] == "reported" and r["checks"] == []
    c, = r["reported_checks"]
    assert c["ok"] is None and c["straddle"]
    assert c["ends"]["judged_at"] == "k 0.5"
    assert c["note"].startswith("reported, not judged: fails at k 0.5, "
                                "passes at k 1 (k 1..k (src))")


def test_a_straddle_keeps_the_result_from_passing():
    """Another bound passing does not make a straddled result a pass: it
    is reported, and a finding elsewhere still makes it a finding."""
    ok = {"measure": "vout", "max": "vin", "why": "w2"}
    r = two_ends(0.5, 0.9, extra=[ok])
    assert [c["ok"] for c in r["checks"]] == [True]
    assert r["status"] == "reported" and len(r["reported_checks"]) == 1
    r = two_ends(0.5, 0.9, extra=[{**ok, "max": "0.1*vin"}])
    assert r["status"] == "finding"


def test_an_end_that_did_not_come_back_is_a_finding_not_a_straddle():
    """The high end's run lost its measure: not "fails at" that end, and
    not reported, but a finding naming the lost end, as a lost measure
    is (a point that did not run is not a pass)."""
    r = two_ends(1.5, 0.9, hi_lost=True)
    assert r["status"] == "finding" and "reported_checks" not in r
    c, = r["checks"]
    assert c["ok"] is False and not c.get("straddle")
    assert c["ends"]["judged_at"] == "k 1.5"
    assert c["note"].endswith("at k 1.5") and "fails at" not in c["note"]


def test_a_report_bound_passes_or_is_reported_never_a_finding():
    """#1725: a bound with "report" passes when met; failed, it is
    reported, not judged, with its why and how far past its bound its
    worst is in the note, and keeps the result from passing. With ends,
    both failing is reported too; a lost measure is still a finding."""
    r = B.run_bench(spec(bounds=[{"measure": "vout", "max": "vin",
                                  "report": "why not"}]),
                    solver=Fake(divider), workers=1)
    assert r["status"] == "pass" and r["checks"][0]["ok"] is True
    r = B.run_bench(spec(bounds=[{"measure": "vout", "max": "0.1*vin",
                                  "report": "why not"}]),
                    solver=Fake(divider), workers=1)
    assert r["status"] == "reported" and r["checks"] == []
    c, = r["reported_checks"]
    assert c["ok"] is None and c["reported"]
    # worst vout 10 * 1010 / 2000 = 5.05 V against 1 V
    assert c["note"] == ("reported, not judged: why not; "
                         "at worst 5.05x its bound")
    def ends(fn):
        s = spec(analyses=[{"name": "op", "deck": ".meas op vout FIND v(o)"},
                           {"name": "hi", "deck": ".meas op vhi FIND v(h)"}],
                 bounds=[{"measure": "vout", "min": "1.1*vin/2",
                          "report": "why not",
                          "ends": {"measure": "vhi", "what": "k",
                                   "at": ["a", "b"]}}])
        return B.run_bench(s, solver=Fake(fn), workers=1)
    r = ends(lambda p: {**divider(p), "vhi": divider(p)["vout"] / 2})
    assert r["status"] == "reported" and r["checks"] == []
    assert r["reported_checks"][0]["reported"]
    r = ends(divider)  # vhi lost
    assert r["status"] == "finding" and "reported_checks" not in r


def test_a_no_pass_bound_is_reported_when_met_and_a_finding_when_not():
    """The other way round from "report": the model is known to be wrong
    here, so its good number proves nothing and its bad one still counts."""
    def run(limit):
        return B.run_bench(spec(bounds=[
            {"measure": "vout", "max": limit, "no_pass": "not proven",
             "want": {"max": 5.02}}]), solver=Fake(divider), workers=1)
    r = run("vin")
    assert r["status"] == "reported" and r["checks"] == []
    c, = r["reported_checks"]
    assert c["ok"] is None and c["reported"] and "thin" not in c
    assert c["note"] == "reported, not judged: not proven"
    r = run("0.1*vin")
    assert r["status"] == "finding" and "reported_checks" not in r
    assert r["checks"][0]["ok"] is False


def test_ends_with_an_unknown_measure_is_a_spec_error():
    s = spec(bounds=[{"measure": "vout", "min": 1,
                      "ends": {"measure": "nope"}}])
    with pytest.raises(ValueError, match="nope"):
        B.validate(s)


def _broken(p):
    return {"vout": 0.0}     # the output collapsed: a broken circuit


@pytest.mark.parametrize("lo", ["0.98*vin_nom/2", "0.98*vin/(rt-rt)"])
def test_a_bound_that_does_not_evaluate_fails(lo):
    """A typo in a bound's name, or a bound that divides by zero, used to
    give None and so no limit: a dead circuit passed."""
    r = B.run_bench(spec(bounds=[{"measure": "vout", "min": lo}]),
                    solver=Fake(_broken), workers=1)
    c = r["checks"][0]
    assert c["ok"] is False and "did not evaluate" in c["note"]
    assert r["status"] != "pass"


def test_a_bound_with_no_limit_is_refused():
    with pytest.raises(ValueError, match="no min and no max"):
        B.validate(spec(bounds=[{"measure": "vout"}]))


def test_monte_carlo_yield_of_a_bound_that_does_not_evaluate_is_zero():
    s = spec(bounds=[{"measure": "vout", "min": "0.98*vin_nom/2"}],
             tolerance={"analysis": "wca", "mc": 20, "seed": 3})
    r = B.run_bench(s, solver=Fake(_broken), workers=1)
    assert r["mc"]["yield"]["all"] == 0.0


def test_a_pin_with_no_current_has_a_t100_current_of_zero():
    """bms-4s D405: ngspice's INTEG of i(vic)**2 rounded to -6e-29 in both
    polarities, and the root of that is no number, so a pin that carried
    2 nA read as a measure that never came back. A real missing I2t still
    gives none."""
    (t100,) = [p for p in protect._tlp_post("esd", 1.33)
               if p["name"] == "esd_iic_t100"]
    i2t = {"esd_iic_i2t_p": -6.5e-29, "esd_iic_i2t_n": -6.2e-29}
    assert B.expr(t100["expr"], i2t) == 0
    assert B.expr(t100["expr"], {**i2t, "esd_iic_i2t_n": 1e-7}) \
        == pytest.approx(1.0)
    assert B.expr(t100["expr"], {"esd_iic_i2t_p": 1e-7}) is None

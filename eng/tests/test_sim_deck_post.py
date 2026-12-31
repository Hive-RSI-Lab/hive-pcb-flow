"""eng.sim.deck and eng.sim.post against closed forms."""
import cmath
import math

import pytest

from eng.sim import deck, post


def logspace(a, b, n):
    return [10 ** (a + (b - a) * i / (n - 1)) for i in range(n)]


def test_fmt_never_writes_spice_suffixes():
    assert deck.fmt(1e6) == "1000000" and deck.fmt(0) == "0"
    assert deck.fmt(4.7e-9) == "4.7e-09" and deck.fmt(1e15) == "1e+15"
    with pytest.raises(ValueError):
        deck.fmt(float("nan"))


def test_render_params_temp_and_end():
    d = deck.render("*TITLE x\nR1 a 0 {r}\n.end\n", {"r": 1e3}, temp=85)
    lines = d.splitlines()
    assert lines[1:4] == [".param r=1000", ".param t_amb=85", ".temp 85"]
    assert "*TITLE x" not in d and d.count(".end") == 1
    assert lines[-1] == ".end"
    for bad in ("temp", "1r", "r-1", "PI"):
        with pytest.raises(ValueError):
            deck.render("", {bad: 1})


def test_measure_names_and_check():
    body = ".meas tran Vpk MAX v(o)\n.measure ac f3 WHEN vdb(o)=-3\n" \
           ".meas tran vpk MIN v(o)\n"
    assert deck.measure_names(body) == ["vpk", "f3"]
    assert deck.check_measures(body, {"measures": {"vpk": 1}}) == \
        {"asked": 2, "got": 1, "missing": ["f3"]}


def test_phase_margin_of_an_integrator_with_one_pole():
    # T = wp/s / (1 + s/wp): |T| = 1 at x^2 = (sqrt5 - 1)/2, PM = 90 - atan x
    wp = 2 * math.pi * 1e4
    f = logspace(1, 7, 1200)
    T = [wp / (2j * math.pi * x) / (1 + 2j * math.pi * x / wp) for x in f]
    m = post.margins_from_T(f, T)
    x = math.sqrt((math.sqrt(5) - 1) / 2)
    assert m["crossover_hz"] == pytest.approx(x * 1e4, rel=2e-3)
    assert m["phase_margin_deg"] == pytest.approx(
        90 - math.degrees(math.atan(x)), abs=0.2)
    assert m["gain_margin_db"] is None and m["crossings"] == 1


def test_gain_margin_of_three_poles():
    # T = 4 / (1 + s/p)^3: -180 deg at sqrt3 p where |T| = 4/8
    f = logspace(1, 7, 1500)
    T = [4 / (1 + 1j * x / 1e4) ** 3 for x in f]
    m = post.margins_from_T(f, T)
    assert m["phase_cross_hz"] == pytest.approx(math.sqrt(3) * 1e4, rel=2e-3)
    assert m["gain_margin_db"] == pytest.approx(20 * math.log10(2), abs=0.05)
    x = math.sqrt(4 ** (2 / 3) - 1)
    assert m["phase_margin_deg"] == pytest.approx(
        180 - 3 * math.degrees(math.atan(x)), abs=0.3)
    # the same loop measured by injection: v_ret = -T * v_inj
    inj = [complex(1, 0)] * len(f)
    m2 = post.loop_margins(f, [-t for t in T], inj)
    assert m2["phase_margin_deg"] == pytest.approx(m["phase_margin_deg"])


def test_band_edges_of_rc_low_and_high_pass():
    fc, half = 1591.55, 10 * math.log10(2)   # half power is -3.0103 dB
    f = logspace(0, 6, 900)
    lp = [1 / (1 + 1j * x / fc) for x in f]
    e = post.band_edges(f, lp, drop_db=half)
    assert e["f_hi_hz"] == pytest.approx(fc, rel=2e-3)
    assert e["f_lo_hz"] is None and e["peak_db"] == pytest.approx(0, abs=1e-6)
    hp = [(1j * x / fc) / (1 + 1j * x / fc) for x in f]
    e = post.band_edges(f, hp, drop_db=half)
    assert e["f_lo_hz"] == pytest.approx(fc, rel=2e-3)
    assert e["f_hi_hz"] is None
    e = post.band_edges(f, lp, f_ref=10)
    assert e["gain_db"] == pytest.approx(0, abs=1e-3)


def test_band_edges_reads_peaking_from_the_flat_band():
    # a 2nd-order low pass, Q = 1.2: peak 20log10(Q / sqrt(1 - 1/4Q^2));
    # a peak over 2 drop_db reads as a band pass, its reference the peak
    f0, q = 1e3, 1.2
    f = logspace(0, 5, 2000)
    H = [1 / (1 - (x / f0) ** 2 + 1j * x / (q * f0)) for x in f]
    e = post.band_edges(f, H)
    assert e["peak_db"] == pytest.approx(
        20 * math.log10(q / math.sqrt(1 - 1 / (4 * q * q))), abs=0.01)
    H2 = [1 / (1 - (x / f0) ** 2 + 1j * x / (4 * f0)) for x in f]
    e = post.band_edges(f, H2)
    assert e["peak_db"] == 0 and e["f_ref_hz"] == pytest.approx(
        f0 * math.sqrt(1 - 1 / 32), rel=6e-3)  # Q = 4; 0.6 % per sample


def test_settle_time_of_a_first_order_step():
    tau = 1e-4
    t = [i * 1e-7 for i in range(20000)]
    y = [1 - math.exp(-x / tau) for x in t]
    assert post.settle_time(t, y, 1.0, 0.02) == pytest.approx(
        tau * math.log(50), rel=1e-3)
    assert post.settle_time(t, y, 1.0, 0.02, t1=2e-4) is None
    assert post.settle_time(t, y, 1.0, 0.02, t0=1.0) is None


def test_band_rms_of_a_flat_density():
    f = [i * 10.0 for i in range(1001)]
    assert post.band_rms(f, [4e-9] * len(f)) == pytest.approx(
        4e-9 * math.sqrt(1e4))
    assert cmath.isclose(post._c((1, 2)), 1 + 2j)


def test_positive_feedback_has_no_phase_margin():
    """A loop whose sign is flipped starts at 180 deg: 180 + angle there
    would read a 270 deg margin that passes any bound. It reads None, with
    a note naming the sign."""
    f = logspace(1, 7, 1200)
    T = [-1000 / (1 + 1j * x / 100) for x in f]
    m = post.margins_from_T(f, T)
    assert m["phase_margin_deg"] is None and m["gain_margin_db"] is None
    assert abs(m["t_lf_phase_deg"]) > 170   # 180 less the pole at 10 Hz
    assert "sign" in m["note"]
    # the same loop measured by injection with the sign the bench expects
    m2 = post.loop_margins(f, [-t for t in T], [complex(1, 0)] * len(f))
    assert m2["phase_margin_deg"] is None


@pytest.mark.parametrize("esr", [0.0, 2e-3, 20e-3, 0.2])
def test_ripple_of_a_buck_is_the_closed_form(esr):
    vin, vout, l, fsw, c = 12.0, 3.3, 3.3e-6, 500e3, 100e-6
    d, x, want = vout / vin, esr * c, 0.0
    dil = vout * (1 - d) / (l * fsw)
    for h in (d / fsw, (1 - d) / fsw):
        want += dil / c * (h / 8 + x * x / (2 * h) if x < h / 2 else x / 2)
    got = post.ripple_pp("buck", vin, vout, 5, l, fsw, c, esr)
    assert got == pytest.approx(want, rel=0.01)


def test_a_capacitors_inductance_adds_the_step_it_makes():
    # a big capacitor with no ESR: what is left is esl * vin / l, square
    a = ("buck", 12, 3.3, 5, 3.3e-6, 500e3, 1.0, 0.0)
    assert post.ripple_pp(*a, esl=1e-9) == pytest.approx(12e-9 / 3.3e-6, rel=0.01)
    # two banks alike are one bank of twice the capacitance, half the rest
    got = post.ripple_pp(*a[:6], 20e-6, 4e-3, 20e-6, 4e-3, esl=2e-9, esl_fast=2e-9)
    assert got == pytest.approx(
        post.ripple_pp(*a[:6], 40e-6, 2e-3, esl=1e-9), rel=1e-6)


def test_a_boosts_current_jump_makes_no_spike():
    a = ("boost", 5, 12, 1, 4.7e-6, 600e3, 20e-6, 2e-3)
    # the jump is over 2 A: a spike would be many times the 1 nH slope step
    assert post.ripple_pp(*a, esl=1e-9) == pytest.approx(
        post.ripple_pp(*a), abs=1.1e-9 * 7 / 4.7e-6)


def test_ripple_falls_with_ceramics_and_is_none_without_steady_current():
    a = ("buck", 12, 3.3, 5, 3.3e-6, 500e3, 100e-6, 0.02)
    assert post.ripple_pp(*a, 50e-6, 2e-3) < 0.5 * post.ripple_pp(*a)
    assert post.ripple_pp("buck", 12, 3.3, 0.1, *a[4:]) is None

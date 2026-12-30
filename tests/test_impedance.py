"""lib/impedance.py's 2D field solver against exact results and JLC's own
calculator (V12, V18).

The JLC figures are raw request/response pairs from the public calculator
behind https://jlcpcb.com/pcb-impedance-calculator (POST
/api/jlcTools/impedance/calc, Polar SI9000 models; the result arrives over the
page's websocket), fetched 2026-09-27 for JLC's own templates JLC04161H-1080B
and JLC04162H-7628A. All their inputs are mil.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
import impedance as imp  # noqa: E402

JLC = ROOT / "tests" / "fixtures" / "jlc_impedance"
MIL = 0.0254
JLC_TOL_PCT = 1.5      # measured +0.59..+0.91% on every case below


def _jlc_cases():
    for p in sorted(JLC.glob("*_L*.json")):
        d = json.loads(p.read_text("utf-8"))
        yield pytest.param(d, id=p.stem)


def _solve(d: dict) -> float:
    a = d["request"]["impedance_calc_arg"]
    mark = d["request"]["impedance_calc_mark"]
    mm = {k: float(v) * MIL for k, v in a.items()
          if k in ("H1", "H2", "W1", "S1", "T1", "C1", "C2")}
    if mark.startswith("OffsetStripline"):
        # SI9000 offset stripline: the trace sits on H1 and is embedded in H2
        return imp.field_stripline(mm["W1"], mm["H1"], mm["H2"], mm["T1"],
                                   float(a["Er1"]), float(a["Er2"]))["z0"]
    mask = {"c1": mm["C1"], "c2": mm["C2"], "er": float(a["CEr"])}
    r = imp.field_microstrip(mm["W1"], mm["H1"], mm["T1"], float(a["Er1"]),
                             mm.get("S1"), mask)
    return r["zdiff"] if "S1" in mm else r["z0"]


@pytest.mark.parametrize("d", list(_jlc_cases()))
def test_field_solver_matches_jlc_calculator(d):
    jlc = float(d["response"]["impedance_calc_result"]["dImpedance"])
    got = _solve(d)
    assert abs(got - jlc) / jlc * 100 < JLC_TOL_PCT, (got, jlc)


def test_jlc_fixtures_present():
    """Nine outer-layer cases (SE + diff, both stackups) and one stripline."""
    assert len(list(_jlc_cases())) == 10


def test_field_beats_closed_form_on_jlc():
    """The reason the solver exists: the IPC-2141A fallback misses JLC by
    more than 3% on at least one case; the solver misses none by 1.5%."""
    worst_cf = 0.0
    for p in _jlc_cases():
        d = p.values[0]
        a = {k: float(v) * MIL for k, v in d["request"]["impedance_calc_arg"].items()
             if k in ("H1", "W1", "S1", "T1")}
        if d["request"]["impedance_calc_mark"].startswith("OffsetStripline"):
            continue
        er = float(d["request"]["impedance_calc_arg"]["Er1"])
        jlc = float(d["response"]["impedance_calc_result"]["dImpedance"])
        cf = (imp._zdiff(a["W1"], a["S1"], a["H1"], a["T1"], er) if "S1" in a
              else imp.microstrip_z0_closed_form(a["W1"], a["H1"], a["T1"], er))
        worst_cf = max(worst_cf, abs(cf - jlc) / jlc * 100)
    assert worst_cf > 3.0


def test_stripline_matches_cohn_exact():
    st = imp.solver_status()
    assert st["ok"] and st["err_pct"] < 1.0


def test_microstrip_matches_hammerstad_jensen():
    """Bare thin microstrip vs Hammerstad-Jensen (itself good to ~0.2%)."""
    h, er = 0.2444, 4.05
    for w in (0.1, 0.43, 1.0):
        u = w / h
        a = 1 + math.log((u**4 + (u / 52)**2) / (u**4 + 0.432)) / 49 \
            + math.log(1 + (u / 18.1)**3) / 18.7
        b = 0.564 * ((er - 0.9) / (er + 3))**0.053
        ee = (er + 1) / 2 + (er - 1) / 2 * (1 + 10 / u)**(-a * b)
        f = 6 + (2 * math.pi - 6) * math.exp(-(30.666 / u)**0.7528)
        hj = 60 / math.sqrt(ee) * math.log(f / u + math.sqrt(1 + 4 / u**2))
        got = imp.field_microstrip(w, h, 0.002, er, mask=None)["z0"]
        assert abs(got - hj) / hj < 0.01, (w, got, hj)


def test_mask_lowers_impedance():
    bare = imp.field_microstrip(0.4, 0.2444, 0.035, 3.91, mask=None)["z0"]
    coated = imp.field_microstrip(0.4, 0.2444, 0.035, 3.91)["z0"]
    assert 0.5 < bare - coated < 5.0


def test_diff_modes_consistent():
    r = imp.field_microstrip(0.3, 0.2444, 0.035, 3.91, 0.2444, even=True)
    assert r["zdiff"] == pytest.approx(2 * r["zodd"])
    assert r["zeven"] > r["zodd"]          # coupling splits the modes
    assert r["zcommon"] == pytest.approx(r["zeven"] / 2)


def test_solve_width_roundtrip_field_and_closed_form():
    for method in ("field", "closed_form"):
        w = imp.solve_width(50, 0.2444, 0.035, 3.91, method=method)
        assert abs(imp.microstrip_z0(w, 0.2444, 0.035, 3.91, method) - 50) < 0.05
        w, s = imp.diff_pair(90, 0.2444, 0.035, 3.91, method=method)
        assert abs(imp.zdiff(w, s, 0.2444, 0.035, 3.91, method) - 90) < 0.1
        w, s = imp.diff_pair(100, 0.2444, 0.035, 3.91, width=0.3, method=method)
        assert w == 0.3 and abs(imp.zdiff(w, s, 0.2444, 0.035, 3.91, method) - 100) < 0.2


def test_default_method_is_field():
    assert imp.SOLVER_OK and imp.default_method() == "field"


def test_stripline_sides_puts_the_trace_on_the_core():
    """#663: the inner trace sits on the core (etched on it), whichever side
    is thicker; two cores take the thinner, no core the thicker."""
    core, pp = (0.10, 3.66, "core"), (0.30, 3.23, "prepreg")
    assert imp.stripline_sides(core, pp) == ((0.10, 3.66), (0.30, 3.23))
    assert imp.stripline_sides(pp, core) == ((0.10, 3.66), (0.30, 3.23))
    thin, thick = (0.1016, 3.66, "core"), (0.9431, 3.66, "core")
    assert imp.stripline_sides(thick, thin) == ((0.1016, 3.66), (0.9431, 3.66))
    a, b = (0.2, 4.1, "prepreg"), (0.5, 4.3, "")
    assert imp.stripline_sides(a, b) == ((0.5, 4.3), (0.2, 4.1))
    assert imp.stripline_sides(b, a) == ((0.5, 4.3), (0.2, 4.1))


# ------------------------------------------------ two lines on two layers

def _modes(lc):
    c, el = lc["C"], lc["L"]
    return (math.sqrt((el[0][0] + el[0][1]) / (c[0][0] + c[0][1])),
            math.sqrt((el[0][0] - el[0][1]) / (c[0][0] - c[0][1])))


def _cohn_broadside(w, b, s, er):
    """S. B. Cohn, "Characteristic Impedances of Broadside-Coupled Strip
    Transmission Lines", IRE Trans. MTT-8, 1960: strips of no thickness, w wide
    and s apart, midway between planes b apart. (Zeven, Zodd)."""
    from scipy.optimize import brentq
    from scipy.special import ellipk

    def f(k):
        r = math.sqrt((k * b / s - 1) / (b / (s * k) - 1))
        return 2 / math.pi * (math.atanh(r) - s / b * math.atanh(r / k)) - w / b
    k = brentq(f, s / b + 1e-9, 1 - 1e-12)
    return (60 * math.pi / math.sqrt(er) * ellipk(1 - k * k) / ellipk(k * k),
            293.9 * s / b / math.sqrt(er) / math.atanh(k))


@pytest.mark.parametrize("b, s, w", [(1.0, 0.2, 0.3), (1.0, 0.4, 0.5), (0.8, 0.1, 0.12)])
def test_broadside_lines_against_cohn(b, s, w):
    t = 0.0005
    lc = imp.lc_layers(w, (b - s) / 2 - t, w, (b + s) / 2, 0.0, t, t, ((0.0, b, 4.0),), b)
    ze, zo = _modes(lc)
    want_e, want_o = _cohn_broadside(w, b, s, 4.0)
    assert ze == pytest.approx(want_e, rel=0.003)
    assert zo == pytest.approx(want_o, rel=0.012)


def test_broadside_odd_mode_is_a_line_over_the_midplane():
    """In the odd mode the midplane is a ground, so each strip is the ordinary
    stripline between its plane and that one."""
    b, s, w, t = 1.0, 0.3, 0.25, 0.018
    lc = imp.lc_layers(w, (b - s) / 2 - t, w, (b + s) / 2, 0.0, t, t, ((0.0, b, 4.2),), b)
    one = imp.field_stripline(w, (b - s) / 2 - t, s / 2 + t, t, 4.2, 4.2)["z0"]
    assert _modes(lc)[1] == pytest.approx(one, rel=0.01)


def test_layer_coupling_falls_with_offset_and_is_reciprocal():
    slabs = ((0.0, 0.2, 4.2), (0.2, 0.4, 4.4))
    kb = []
    for off in (0.0, 0.2, 0.5, 1.0, 2.0):
        a = imp.lc_layers(0.2, 0.2, 0.15, 0.4, off, 0.018, 0.035, slabs, None)
        b = imp.lc_layers(0.15, 0.4, 0.2, 0.2, off, 0.035, 0.018, slabs, None)
        assert a["C"][0][1] == pytest.approx(b["C"][0][1], rel=1e-3)
        assert a["L"][0][0] == pytest.approx(b["L"][1][1], rel=1e-3)
        kb.append(imp.coupling_lc(a)["kb"])
    assert kb == sorted(kb, reverse=True) and kb[-1] < 0.05 * kb[0]


@pytest.mark.parametrize("res", [
    lambda: imp.field_microstrip(0.2, 0.2, 0.035, 4.2, 0.2, even=True),
    lambda: imp.field_stripline(0.2, 0.3, 0.2, 0.018, 4.2, 4.4, 0.2, even=True)])
def test_unlike_line_coefficients_reduce_to_the_equal_ones(res):
    res = res()
    a, b = imp.coupling(res), imp.coupling_lc(imp.lc_from_modes(res))
    assert b["kb"] == pytest.approx(a["kb"], rel=1e-9)
    assert b["kf"] == pytest.approx(a["kf"], rel=1e-6, abs=1e-9)


def test_layers_solver_reads_one_layer_as_the_microstrip_solver_does():
    """Side by side at one height, and one line alone."""
    w, s, h, t, er = 0.2, 0.3, 0.25, 0.035, 4.2
    args = (((0.0, h, er),), None, tuple(imp.JLC_MASK[k] for k in ("c1", "c2", "er")))
    one, ref = imp.line_layers(w, h, t, *args), imp.field_microstrip(w, h, t, er)
    assert one["z0"] == pytest.approx(ref["z0"], rel=1e-3)
    assert one["eps_eff"] == pytest.approx(ref["eps_eff"], rel=1e-3)
    a = imp.coupling_lc(imp.lc_layers(w, h, w, h, w + s, t, t, *args))
    b = imp.coupling_lc(imp.lc_microstrip(w, w, s, h, t, er))
    for k in ("kb", "kf"):
        assert a[k] == pytest.approx(b[k], rel=0.01)


def test_two_lines_on_one_layer_that_touch_are_refused():
    slabs = ((0.0, 0.25, 4.2),)
    with pytest.raises(ValueError, match="touch"):
        imp.lc_layers(0.2, 0.25, 0.2, 0.25, 0.2, 0.035, 0.035, slabs, None)
    with pytest.raises(ValueError, match="stand clear"):
        imp.line_layers(0.2, 0.25, 0.035, slabs, 0.28)


def test_touching_layers_are_refused():
    with pytest.raises(ValueError):
        imp.lc_layers(0.2, 0.2, 0.2, 0.21, 0.0, 0.035, 0.035, ((0.0, 0.4, 4.2),), None)


# ------------------------------------------------------------ pair to pair

def _four(p, w, gap, y=0.2, t=0.035, turned=False):
    """A+, A-, B+, B- side by side, `gap` between the two pairs' near edges."""
    d = p + w + gap
    b = (d + p / 2, d - p / 2) if turned else (d - p / 2, d + p / 2)
    return tuple((round(x, 4), w, y, t) for x in (-p / 2, p / 2, *b))


ONE_SLAB = ((0.0, 0.2, 4.2),)


def test_pair_coupling_is_two_wire_coupling_when_the_mates_are_far_off():
    """Only the near wires couple then. Each carries half its pair's swing, so
    the pair reads half of what coupling_lc says of the two alone."""
    w, gap, y, t = 0.2, 0.2, 0.2, 0.035
    r = imp.pair_coupling(_four(6.0, w, gap), ONE_SLAB, None)
    two = imp.field_microstrip(w, y, t, 4.2, gap, None, even=True)
    one = imp.coupling_lc(imp.lc_from_modes(two))
    assert abs(r["sat"]) == pytest.approx(one["kb"], rel=0.02)      # 2 kb, halved
    assert abs(r["kf"]) / r["tpd"] == pytest.approx(abs(one["kf"]) / 2, rel=0.08)


def test_a_pair_between_two_like_planes_has_no_far_end_noise():
    r = imp.pair_coupling(_four(0.35, 0.15, 0.2, 0.2, 0.018), ((0.0, 0.4, 4.2),), 0.4)
    assert abs(r["kf"]) < 0.02 * abs(r["kn"])


def test_turning_a_pair_over_turns_the_sign_and_nothing_else():
    a = imp.pair_coupling(_four(0.4, 0.2, 0.2), ONE_SLAB, None)
    b = imp.pair_coupling(_four(0.4, 0.2, 0.2, turned=True), ONE_SLAB, None)
    for k in ("kn", "kf"):
        assert b[k] == pytest.approx(-a[k], rel=1e-6)
    assert b["za"] == pytest.approx(a["za"], rel=1e-6)


def test_most_of_it_cancels_and_it_falls_with_the_gap():
    far = [abs(imp.pair_coupling(_four(0.4, 0.2, g), ONE_SLAB, None)["kn"])
           for g in (0.2, 0.4, 0.8, 1.6)]
    assert far == sorted(far, reverse=True) and far[-1] < 0.03 * far[0]
    lone = imp.pair_coupling(_four(6.0, 0.2, 0.2), ONE_SLAB, None)
    assert far[0] < 0.75 * abs(lone["kn"])


def test_one_grid_is_near_enough_to_two():
    for g in (0.2, 0.8):
        a, b = (imp.pair_coupling(_four(0.4, 0.2, g), ONE_SLAB, None, None, f)
                for f in (True, False))
        assert 20 * math.log10(b["sat"] / a["sat"]) == pytest.approx(0, abs=0.7)


def test_pair_wires_that_touch_are_refused():
    with pytest.raises(ValueError):
        imp.pair_coupling(_four(0.15, 0.2, 0.2), ONE_SLAB, None)

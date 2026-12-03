"""eng_calc's copper and trace subcommands give the P8 checks' own figures.

They call check_thermal's theta_ja / via network and check_current's
IPC-2152 width, so an architect sizing a heatsink pour or a rail trace
gets the number the layout will be judged by, not a second model.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import check_current  # noqa: E402
import check_thermal  # noqa: E402
import eng_calc  # noqa: E402


def run(capsys, *argv):
    code = eng_calc.main(list(argv))
    out = json.loads(capsys.readouterr().out)
    return code, out


def test_copper_area_matches_check_thermal(capsys):
    code, out = run(capsys, "copper", "--power", "0.6", "--area", "300")
    assert code == 0
    th = check_thermal.theta_ja(300.0, False)
    assert out["result"]["theta_cw"] == pytest.approx(th)
    assert out["result"]["rise_c"] == pytest.approx(0.6 * th)
    assert out["result"]["meets_dt"] is (0.6 * th <= 40.0)


def test_copper_solves_the_smallest_area(capsys):
    code, out = run(capsys, "copper", "--power", "0.6", "--layers", "4")
    r = out["result"]
    assert code == 0 and r["meets_dt"]
    # theta_ja(A) = 40 / 0.6 inverted by hand on the 4-layer curve
    t0, tf, tau = check_thermal.MODEL_ML
    a = -tau * math.log((40.0 / 0.6 - tf) / (t0 - tf))
    assert r["area_mm2"] == pytest.approx(a, abs=0.05)
    assert r["rise_c"] <= 40.0 + 1e-6


def test_copper_past_saturation_points_to_vias(capsys):
    code, out = run(capsys, "copper", "--power", "0.6")
    r = out["result"]
    assert code == 0 and not r["meets_dt"] and r["area_mm2"] is None
    assert r["theta_at_sat_cw"] == pytest.approx(
        check_thermal.theta_ja(check_thermal.A_SAT_MM2, False))
    n = r["vias_needed_at_sat"]
    assert n is not None
    net = check_thermal.theta_2l_network(
        check_thermal.A_SAT_MM2, check_thermal.A_SAT_MM2,
        check_thermal.via_array_r_cw([0.3] * n))
    assert 0.6 * net <= 40.0


def test_copper_counts_only_up_to_a_sat(capsys):
    _, out = run(capsys, "copper", "--power", "0.2", "--area", "2000")
    assert out["result"]["counted_mm2"] == check_thermal.A_SAT_MM2
    assert "note" in out["result"]


def test_trace_matches_check_current(capsys):
    code, out = run(capsys, "trace", "--current", "3", "--dt", "20",
                    "--oz", "2")
    assert code == 0
    assert out["result"]["width_mm"] == pytest.approx(
        check_current.required_width_mm(3.0, 20.0, 2 * check_current.OZ1_MM))


def test_bad_input_is_an_error(capsys):
    code, out = run(capsys, "copper", "--power", "0")
    assert code == 2 and out["status"] == "error"
    code, out = run(capsys, "trace", "--current", "1", "--dt", "0")
    assert code == 2 and out["status"] == "error"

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
import geom  # noqa: E402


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


# --- parity with check_part on a synthetic 2-layer board --------------------
# U1's 2 x 2 mm pad (pad hull 4 mm2) on F.Cu at (20, 20); a GND pour of
# top x top mm on F.Cu and bot x bot mm on B.Cu, both centred on it (inside
# REACH_MM), and n 0.3 mm vias in the pad.
PART = ('  (footprint "t:QFN" (at 20 20) (layer "F.Cu")\n'
        '    (property "Reference" "U1" (at 0 0 0) (layer "F.SilkS"))\n'
        '    (pad "1" smd rect (at 0 0) (size 2 2) (layers "F.Cu") '
        '(net "GND")))\n')
GRID = [(20 + dx, 20 + dy) for dy in (-0.7, 0, 0.7) for dx in (-0.7, 0, 0.7)]


def _square(layer, side):
    lo, hi = 20 - side / 2, 20 + side / 2
    pts = f"(xy {lo:g} {lo:g}) (xy {hi:g} {lo:g}) (xy {hi:g} {hi:g}) " \
          f"(xy {lo:g} {hi:g})"
    return (f'  (zone (net "GND") (layer "{layer}") (polygon (pts {pts}))\n'
            f'    (filled_polygon (layer "{layer}") (pts {pts})))\n')


def _check_theta(tmp_path, top, bot, n):
    vias = "".join(f'  (via (at {x:g} {y:g}) (size 0.6) (drill 0.3) '
                   f'(layers "F.Cu" "B.Cu") (net "GND"))\n'
                   for x, y in GRID[:n])
    pours = _square("F.Cu", top) + (_square("B.Cu", bot) if bot else "")
    text = f"""(kicad_pcb (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user)) (setup)
  (gr_rect (start 0 0) (end 40 40) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{PART}{vias}{pours})
"""
    p = tmp_path / f"b{top}_{bot}_{n}.kicad_pcb"
    p.write_text(text, encoding="utf-8")
    _, facts = check_thermal.check_part(
        geom.load_board(p), {"ref": "U1", "net": "GND", "power_w": 0.5})
    return facts["theta_ja"]


@pytest.mark.parametrize("top,bot,n", [
    (10, 0, 0),        # top pour alone
    (10, 10, 0),       # a back pour with no via: the area term reads both
    (10, 10, 9),       # vias into a back pour
    (6, 1.6, 9),       # back pour under the pad hull: no via path
    (6, 3, 4),
])
def test_copper_agrees_with_check_part(tmp_path, capsys, top, bot, n):
    want = _check_theta(tmp_path, top, bot, n)
    argv = ["copper", "--power", "0.5", "--area", str(top * top),
            "--bottom", str(bot * bot)]
    if n:
        argv += ["--vias", str(n), "--fp", "4"]
    _, out = run(capsys, *argv)
    assert out["result"]["theta_cw"] == pytest.approx(want, rel=0.02)


def test_copper_vias_need_the_pad_hull(capsys):
    """A back pour no bigger than the pad hull carries no via path, so a
    tiny 'area' can't pass on the network (the review's 0.4 W case)."""
    code, out = run(capsys, "copper", "--power", "0.4", "--vias", "9")
    assert code == 2 and "--fp" in out["error"]
    _, out = run(capsys, "copper", "--power", "0.4", "--area", "0.5",
                 "--vias", "9", "--fp", "6")
    assert out["result"]["meets_dt"] is False
    _, out = run(capsys, "copper", "--power", "0.4", "--vias", "9",
                 "--fp", "6")
    r = out["result"]
    assert r["area_mm2"] >= 6 and r["bottom_mm2_assumed"]


def test_copper_one_via_fewer_than_needed_fails(capsys):
    _, out = run(capsys, "copper", "--power", "0.6", "--fp", "9")
    r = out["result"]
    n, sat = r["vias_needed_at_sat"], str(check_thermal.A_SAT_MM2)
    assert r["vias_check_asks"] == 8     # ceil(9 / 1.1^2)
    base = ["copper", "--power", "0.6", "--area", sat, "--bottom", sat,
            "--fp", "9", "--vias"]
    _, out = run(capsys, *base, str(n))
    assert out["result"]["meets_dt"]
    if n > 1:
        _, out = run(capsys, *base, str(n - 1))
        assert not out["result"]["meets_dt"]


def test_copper_four_layers_has_no_via_lever(capsys):
    _, out = run(capsys, "copper", "--power", "2", "--layers", "4")
    r = out["result"]
    assert not r["meets_dt"] and "vias_needed_at_sat" not in r
    assert "no via lever" in r["note"]
    assert r["planes_credit_vias"] == check_thermal.VIA_CREDIT_MIN


def test_copper_defaults_follow_the_checks(capsys):
    _, out = run(capsys, "copper", "--power", "1", "--area", "100")
    assert out["result"]["theta_budget_cw"] == check_thermal.DEFAULT_DT_C
    _, out = run(capsys, "trace", "--current", "1.2")
    assert out["result"]["dt_c"] == 10.0      # check_current's dt_c default
    assert out["result"]["vias_at_layer_change"] == math.ceil(
        1.2 / check_current.VIA_AMPS_DEFAULT)


def test_copper_rejects_bad_counts(capsys):
    for argv in (["--vias", "-3", "--fp", "2"],
                 ["--layers", "1", "--vias", "2"]):
        code, _ = run(capsys, "copper", "--power", "0.4", *argv)
        assert code == 2

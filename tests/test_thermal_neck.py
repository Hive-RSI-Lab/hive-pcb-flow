"""check_thermal: copper a part reaches only through a narrow strip counts
through the strip's resistance, and carries the loss of a part on its far
side (#2095). Synthetic boards, no toolchain."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from shapely.geometry import LineString, Polygon, box

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import check_thermal  # noqa: E402
import geom  # noqa: E402
import heatpath  # noqa: E402

# 350 mm2 in all: one pour, or 60 mm2 + a 10 x 2.5 mm strip + 265 mm2
POUR = [(20, 20, 37.5, 40)]
NECKED = [(14, 25, 20, 35), (20, 28.75, 30, 31.25), (30, 23.375, 50, 36.625)]


def _pad(ref, x, y, size=2.0, layer="F.Cu", net="SW"):
    return (f'  (footprint "t:P" (at {x} {y}) (layer "{layer}")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) '
            f'(layer "F.SilkS"))\n'
            f'    (pad "1" smd rect (at 0 0) (size {size} {size}) '
            f'(layers "{layer}") (net "{net}")))\n')


def _fill(rects, layer="F.Cu"):
    out = ""
    from shapely.ops import unary_union
    shape = unary_union([box(*r) for r in rects])
    for g in getattr(shape, "geoms", [shape]):
        pts = " ".join(f"(xy {x} {y})" for x, y in g.exterior.coords[:-1])
        out += (f'  (zone (net "SW") (layer "{layer}") (polygon (pts {pts}))\n'
                f'    (filled_polygon (layer "{layer}") (pts {pts})))\n')
    return out


def _board(tmp_path, body, layers=2):
    table = ('(0 "F.Cu" signal) (1 "In1.Cu" signal) (2 "In2.Cu" signal) '
             '(3 "B.Cu" signal)' if layers == 4 else
             '(0 "F.Cu" signal) (2 "B.Cu" signal)')
    p = tmp_path / "b.kicad_pcb"
    p.write_text(f"""(kicad_pcb (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers {table} (25 "Edge.Cuts" user)) (setup)
  (gr_rect (start 0 0) (end 70 60) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body})
""", encoding="utf-8")
    return geom.load_board(p)


def _judge(bg, dt=40, power=0.4, others=()):
    entries = [{"ref": "U1", "net": "SW", "power_w": power, "dt_c": dt},
               *others]
    return check_thermal.check_part(bg, entries[0], others=entries)


D1 = {"ref": "D1", "net": "SW", "power_w": 0.36, "dt_c": 100}


@pytest.fixture
def wide_reach(monkeypatch):
    """All 350 mm2 within reach of the part, so the boards differ only in
    how the copper joins."""
    monkeypatch.setattr(check_thermal, "REACH_MM", 60.0)


def test_the_rise_goes_up_with_a_neck_and_again_with_a_far_source(
        tmp_path, wide_reach):
    today = 0.4 * check_thermal.theta_ja(350.0, False)
    _, pour = _judge(_board(tmp_path, _fill(POUR) + _pad("U1", 28, 30)))
    _, neck = _judge(_board(tmp_path, _fill(NECKED) + _pad("U1", 17, 30)))
    _, both = _judge(_board(tmp_path, _fill(NECKED) + _pad("U1", 17, 30)
                            + _pad("D1", 40, 30)), others=[D1])
    assert pour["area_raw_mm2"] == neck["area_raw_mm2"] == pytest.approx(350)
    assert pour["rise_c"] == pytest.approx(today, abs=0.02)
    assert "neck_at" not in pour
    assert neck["rise_c"] > today + 5
    assert both["rise_c"] > neck["rise_c"] + 5
    assert both["theta_ja"] == neck["theta_ja"]
    assert both["neck_loss_c"]["D1"] == pytest.approx(
        both["rise_c"] - neck["rise_c"], abs=0.02)


def test_the_strip_is_measured_and_named_in_the_error(tmp_path, wide_reach):
    vs, f = _judge(_board(tmp_path, _fill(NECKED) + _pad("U1", 17, 30)), dt=35)
    assert f["neck_width_mm"] == pytest.approx(2.5, abs=0.02)
    assert f["neck_length_mm"] == pytest.approx(10, abs=0.05)
    assert f["neck_r_cw"] == pytest.approx(10 / (0.380 * 2.5 * 0.035), rel=0.01)
    assert 20 < f["neck_at"][0] < 30 and f["neck_at"][1] == pytest.approx(
        30, abs=0.01)
    msg = next(v["msg"] for v in vs if v["kind"] == "thermal_area")
    assert "widen the 2.50 mm strip at" in msg and "past the 2.50 mm" in msg


def test_a_near_neighbour_stays_with_the_shared_copper_warning(
        tmp_path, wide_reach):
    bg = _board(tmp_path, _fill(POUR) + _pad("U1", 26, 30)
                + _pad("D1", 32, 30))
    _, f = _judge(bg, others=[D1])
    _, g = check_thermal.check_part(bg, D1, others=[D1])
    assert "neck_loss_c" not in f
    assert f["rise_c"] == pytest.approx(
        0.4 * check_thermal.theta_ja(350.0, False), abs=0.02)
    assert [v["kind"] for v in check_thermal.check_shared_copper(
        bg, [({}, f), (D1, g)])] == ["thermal_shared_copper"]


def test_a_far_neighbour_is_not_counted_twice(tmp_path, wide_reach):
    bg = _board(tmp_path, _fill(NECKED) + _pad("U1", 17, 30)
                + _pad("D1", 27, 30))
    _, f = _judge(bg, dt=100, others=[D1])
    _, g = check_thermal.check_part(bg, D1, others=[D1])
    check_thermal.check_shared_copper(bg, [({}, f), (D1, g)])
    assert "D1" in f["neck_loss_c"]
    assert f["rise_shared_c"] == pytest.approx(f["rise_c"])


def test_a_far_neighbour_that_takes_it_over_is_named_not_the_strip(
        tmp_path, wide_reach):
    """Alone the part passes, so a wider strip isn't the fix (#2095)."""
    bg = _board(tmp_path, _fill(NECKED) + _pad("U1", 17, 30)
                + _pad("D1", 40, 30))
    _, alone = _judge(bg, dt=100)
    dt = alone["rise_c"] + 2
    vs, f = _judge(bg, dt=dt, others=[D1])
    assert f["rise_c"] > dt and "thermal_area" not in [v["kind"] for v in vs]
    _, g = check_thermal.check_part(bg, D1, others=[D1])
    (v,) = check_thermal.check_shared_copper(bg, [({}, f), (D1, g)])
    assert v["kind"] == "thermal_shared_copper" and v["severity"] == "error"
    assert v["refs"] == ["D1", "U1"] and "widen" not in v["msg"]
    assert f"~{alone['rise_c']:.0f} C rise" in v["msg"]


def test_cutting_the_strip_never_lowers_the_reading(tmp_path, wide_reach):
    cut = [NECKED[0], NECKED[2]]
    _, neck = _judge(_board(tmp_path, _fill(NECKED) + _pad("U1", 17, 30)))
    _, f = _judge(_board(tmp_path, _fill(cut) + _pad("U1", 17, 30)))
    assert f["rise_c"] > neck["rise_c"]


def test_vias_carry_heat_past_a_neck(tmp_path, wide_reach):
    """A second path over the back copper shorts the strip out."""
    vias = "".join(f'  (via (at {x} {y}) (size 0.6) (drill 0.3) '
                   f'(layers "F.Cu" "B.Cu") (net "SW"))\n'
                   for x in (14.6, 48) for y in (26, 27, 28, 32, 33, 34))
    front = _fill(NECKED) + _pad("U1", 17, 30)
    _, alone = _judge(_board(tmp_path, front, layers=4))
    _, tied = _judge(_board(tmp_path, front + vias
                            + _fill([(14, 25, 50, 35)], "In1.Cu"), layers=4))
    assert tied["theta_ja"] < alone["theta_ja"]


def test_thermal_spokes_are_necks():
    pad = box(-1, -1, 1, 1)
    pour = box(-10, -10, 10, 10).difference(box(-1.3, -1.3, 1.3, 1.3))
    spokes = box(-1.5, -0.15, 1.5, 0.15).union(box(-0.15, -1.5, 0.15, 1.5))

    def theta(shape):
        return heatpath.solve({"F.Cu": shape}, {"F.Cu": 0.035},
                              {"F.Cu": [pad]},
                              lambda a: check_thermal.theta_ja(a, False))
    solid, relief = theta(box(-10, -10, 10, 10)), theta(
        pour.union(pad).union(spokes))
    assert solid.neck is None and relief.theta > solid.theta
    assert relief.neck["width_mm"] == pytest.approx(0.3, abs=0.01)
    assert relief.neck["length_mm"] == pytest.approx(0.3, abs=0.02)


def test_via_holes_in_a_pour_are_not_necks():
    pour = box(0, 0, 30, 30)
    for i in range(3, 28, 2):
        for j in range(3, 28, 2):
            pour = pour.difference(box(i - .5, j - .5, i + .5, j + .5))
    path = heatpath.solve({"F.Cu": pour}, {"F.Cu": 0.035},
                          {"F.Cu": [box(1, 1, 2, 2)]},
                          lambda a: check_thermal.theta_ja(a, False))
    assert path.neck is None
    assert path.theta == pytest.approx(
        check_thermal.theta_ja(pour.area, False), rel=1e-6)


def test_a_bent_strip_reads_its_run_and_width():
    bend = LineString([(0, 0), (8, 0), (8, 8)]).buffer(
        0.5, cap_style="flat", join_style="mitre")
    squares, width, length, _ = heatpath.neck_between(
        Polygon(bend.exterior), box(-5, -3, 0, 3), box(5, 8, 11, 12))
    assert width == pytest.approx(1.0, abs=0.05)
    assert 15 < length < 17 and squares == pytest.approx(length / width)

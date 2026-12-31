"""dfm family `hatched_plane`: a plane filled as a grid on a rigid board.

Known answers on the golden board blinky2, whose GND plane is on B.Cu: solid
as drawn; as 0.25 mm lines with 1 mm gaps it keeps 1 - (1 / 1.25)^2 = 36%.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "scripts"), str(REPO / "scripts" / "lib"),
                str(REPO / "tests" / "golden" / "mutations")]
import dfm_check  # noqa: E402
import geom  # noqa: E402
import hatched_plane as hp  # noqa: E402
import mutlib  # noqa: E402
import plane_drawn_as_a_grid as mutant  # noqa: E402


def _board(tmp_path, change=lambda t: t):
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text(change(mutlib.load_golden("blinky2")), encoding="utf-8")
    return pcb


def _grid(text):
    return mutant.surgery(text)[0]


def _found(pcb):
    return hp.check(geom.BoardGeom.from_file(pcb))


def test_a_solid_plane_is_quiet_and_a_grid_is_named(tmp_path):
    assert _found(_board(tmp_path)) == ([], {"hatched_plane": {"zones": 0}})
    [v], fact = _found(_board(tmp_path, _grid))
    assert (v["kind"], v["severity"]) == (hp.KIND, "warning")
    assert (v["net"], v["layer"], v["copper_share"]) == ("GND", "B.Cu", 0.36)
    assert fact == {"hatched_plane": {"zones": 1}}


def test_solid_fill_mode_written_out_is_solid(tmp_path):
    pcb = _board(tmp_path, lambda t: _grid(t).replace("(mode hatch)", "(mode polygon)"))
    assert _found(pcb)[0] == []


@pytest.mark.parametrize("name,n", [
    ("Polyimide", 0), ("PI", 0), ("FR4", 1), ("PP PIC-7", 1)])
def test_a_flex_keeps_its_grid(tmp_path, monkeypatch, name, n):
    monkeypatch.setattr(hp.fabmaterial, "board_materials", lambda p: ["FR4", name])
    vios, fact = _found(_board(tmp_path, _grid))
    assert len(vios) == n
    assert ("left_out" in fact["hatched_plane"]) is (n == 0)


def test_a_grid_behind_a_touch_pad_is_wanted(tmp_path):
    vios, fact = _found(_board(tmp_path, lambda t: _grid(t).replace(
        '"LED_SMD:LED_0805_2012Metric"', '"Sensor_Touch:Touch_Button_10mm"', 1)))
    assert vios == [] and "touch" in fact["hatched_plane"]["left_out"]


def test_a_small_patch_is_left_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(hp, "SHARE", 1.01)
    assert _found(_board(tmp_path, _grid))[0] == []


def test_dfm_check_runs_and_skips_it(tmp_path):
    assert dfm_check.DFM_FAMILIES["hatched_plane"] == (hp.KIND,)
    pcb = _board(tmp_path, _grid)
    kinds = [v["kind"] for v in dfm_check.run(pcb)["violations"]]
    assert kinds.count(hp.KIND) == 1
    kinds = [v["kind"] for v in dfm_check.run(
        pcb, skip={"hatched_plane"})["violations"]]
    assert hp.KIND not in kinds

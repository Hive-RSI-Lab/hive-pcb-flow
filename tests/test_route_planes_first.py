"""#2102: route_auto refuses a board whose planned planes aren't poured.

Routed without its planes, a board gets every ground and power pad drawn as
a track, and the vias and the boundary come out wrong. The plan is
planes_gen's own; run() is driven up to the DSN export with the KiCad steps
stubbed, so a board that gets past the check stops at the export.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests"))
import geom  # noqa: E402
import kc  # noqa: E402
import route_auto  # noqa: E402
import routelib  # noqa: E402
from checklib import CheckError  # noqa: E402
from test_planes_gen import _basic_body, _pcb  # noqa: E402

PLANES = [{"net": "GND", "layer": "In1.Cu"}, {"net": "VCC", "layer": "In2.Cu"}]


class _Exported(Exception):
    pass


def _zone(net, layer, fill=True, box=(0.5, 0.5, 59.5, 39.5), teardrop=False):
    x1, y1, x2, y2 = box
    pts = f"(pts (xy {x1} {y1}) (xy {x2} {y1}) (xy {x2} {y2}) (xy {x1} {y2}))"
    drop = "(attr (teardrop (type padvia))) " if teardrop else ""
    filled = f'(filled_polygon (layer "{layer}") {pts})' if fill else ""
    return (f'  (zone (net "{net}") (net_name "{net}") (layer "{layer}") '
            f"{drop}(polygon {pts}) {filled})\n")


def _route(tmp_path, monkeypatch, zones="", planes=None, *flags, layers=4):
    """-> True when run() reached the DSN export, else it raised."""
    d = tmp_path / "kicad"
    d.mkdir()
    pcb = _pcb(d, "b", _basic_body() + zones, layers=layers)
    if planes is not None:
        (d / "constraints.json").write_text(json.dumps({"planes": planes}))
    before = pcb.read_bytes()

    def export(*a, **k):
        raise _Exported
    monkeypatch.setattr(route_auto, "_tools", lambda: ("cli", "bp", "j", "jar"))
    monkeypatch.setattr(kc, "run_drc", lambda *a, **k: {})   # the refill
    monkeypatch.setattr(routelib, "run_worker", export)
    try:
        with pytest.raises(_Exported):
            route_auto.run(["--pcb", str(pcb), "--work-dir",
                            str(tmp_path / "w"), *flags])
    finally:
        assert pcb.read_bytes() == before
    return True


def test_no_zones_is_refused_with_net_layer_and_command(tmp_path, monkeypatch):
    with pytest.raises(CheckError) as e:
        _route(tmp_path, monkeypatch, "", PLANES)
    said = str(e.value)
    assert "GND on In1.Cu has no zone" in said
    assert "VCC on In2.Cu has no zone" in said
    assert "planes_gen.py --pcb" in said and "b.kicad_pcb" in said


def test_only_the_missing_plane_is_named(tmp_path, monkeypatch):
    with pytest.raises(CheckError) as e:
        _route(tmp_path, monkeypatch, _zone("GND", "In1.Cu"), PLANES)
    assert "VCC on In2.Cu" in str(e.value)
    assert "GND on In1.Cu" not in str(e.value)


def test_poured_planes_route(tmp_path, monkeypatch):
    assert _route(tmp_path, monkeypatch,
                  _zone("GND", "In1.Cu") + _zone("VCC", "In2.Cu"), PLANES)


def test_a_zone_without_fill_says_it_needs_one(tmp_path, monkeypatch):
    with pytest.raises(CheckError, match=r"VCC on In2\.Cu has a zone that "
                                         r"needs a fill"):
        _route(tmp_path, monkeypatch,
               _zone("GND", "In1.Cu") + _zone("VCC", "In2.Cu", fill=False),
               PLANES)


def test_a_pour_outside_the_planned_region_is_not_it(tmp_path, monkeypatch):
    plan = [{"net": "VCC", "layer": "In2.Cu", "region": [30, 5, 55, 35]}]
    with pytest.raises(CheckError, match=r"VCC on In2\.Cu has no zone"):
        _route(tmp_path, monkeypatch,
               _zone("VCC", "In2.Cu", box=(1, 1, 20, 20)), plan)


def test_a_teardrop_is_no_plane(tmp_path, monkeypatch):
    with pytest.raises(CheckError, match=r"GND on B\.Cu has no zone"):
        _route(tmp_path, monkeypatch,
               _zone("GND", "B.Cu", box=(10, 10, 12, 12), teardrop=True),
               [{"net": "GND", "layer": "B.Cu"}], layers=2)


def test_no_planes_goes_ahead(tmp_path, monkeypatch):
    assert _route(tmp_path, monkeypatch, "", PLANES, "--no-planes")


def test_an_empty_plan_is_not_stopped(tmp_path, monkeypatch):
    assert _route(tmp_path, monkeypatch, "", [], layers=2)


def test_a_plan_with_an_unknown_net_is_named(tmp_path, monkeypatch):
    with pytest.raises(CheckError, match=r"'GMD' not on board.*--no-planes"):
        _route(tmp_path, monkeypatch, "", [{"net": "GMD", "layer": "In1.Cu"}])


def test_constraints_from_another_folder(tmp_path, monkeypatch):
    c = tmp_path / "c.json"
    c.write_text(json.dumps({"planes": PLANES}))
    with pytest.raises(CheckError, match="GND on In1.Cu"):
        _route(tmp_path, monkeypatch, "", [], "--constraints", str(c))


# ------------------------------------------------- no plan written: defaults

def test_defaults_stop_a_board_with_no_pour(tmp_path, monkeypatch):
    with pytest.raises(CheckError, match=r"GND on In1\.Cu.*defaults"):
        _route(tmp_path, monkeypatch)


@pytest.mark.parametrize("zones", [
    # ground on both inner layers, power as tracks: the designer's choice
    _zone("GND", "In1.Cu") + _zone("GND", "In2.Cu"),
    # the two planes the other way round
    _zone("VCC", "In1.Cu") + _zone("GND", "In2.Cu"),
], ids=["two-grounds", "swapped"])
def test_defaults_are_a_guess_a_real_stackup_beats(tmp_path, monkeypatch,
                                                   zones):
    assert _route(tmp_path, monkeypatch, zones)


def test_defaults_that_do_not_fit_the_board_only_leave_a_note(tmp_path):
    body = _basic_body().replace("GND", "VSS")
    bg = geom.BoardGeom.from_file(_pcb(tmp_path, "b", body, layers=2))
    missing, facts = route_auto._planes_missing(bg, {})
    assert missing == [] and "GND" in facts["note"]

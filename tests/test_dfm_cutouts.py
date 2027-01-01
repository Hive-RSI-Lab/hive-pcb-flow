"""Cutouts the fab can't mill and holes drilled into a slot (layout-test L70,
the fourth planted list's slot_too_narrow_to_mill and
via_drilled_into_jack_slot). JLC figures: reference/jlc_capabilities.yaml."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from shapely.geometry import LineString, Point, Polygon, box

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests" / "golden" / "mutations"))

import dfm_check  # noqa: E402
import gerblib  # noqa: E402
import mutlib  # noqa: E402
import slot_too_narrow  # noqa: E402
import via_into_slot  # noqa: E402

CAPS = dfm_check.load_capabilities(dfm_check.CAPABILITIES)
R2 = CAPS["design_rules"]["2layer_1oz"]
BOARD = box(0, 0, 40, 30)


def _cutouts(outline, rules=R2):
    vios: list = []
    dfm_check.check_cutouts(SimpleNamespace(outline=outline), rules, vios)
    return vios


def _less(*voids):
    out = BOARD
    for v in voids:
        out = out.difference(v)
    return out


# ---------------------------------------------------------------- cutouts

def test_a_slot_narrower_than_the_cutter_is_an_error():
    (v,) = _cutouts(_less(box(10, 10, 10.3, 13)))
    assert (v["kind"], v["severity"], v["min_mm"], v["layer"]) == (
        "dfm_cutout_width", "error", 1.0, "Edge.Cuts")
    assert v["width_mm"] == pytest.approx(0.3, abs=0.01)
    assert v["pos"][0] == pytest.approx(10.15, abs=0.05)
    assert "dfm_cutout_width" in dfm_check.DFM_FAMILIES["drill"]


@pytest.mark.parametrize("void", [
    box(10, 10, 11, 20),                                  # the minimum itself
    LineString([(10, 10), (10, 20)]).buffer(0.5),         # round ends
    box(10, 10, 20, 20),                                  # sharp corners only
    box(10, 10, 20, 20).union(Point(10, 10).buffer(0.3)),  # corner relief
    Polygon([(10, 10), (20, 10), (15, 20)]),              # 53 degree corners
    Point(10, 10).buffer(0.25),                           # a round 0.5 mm hole
    box(39, 10, 40, 20),                                  # a 1 mm notch, open side
    Point(40, 10).buffer(0.25),                           # half a breakaway hole
], ids=["min", "round_ends", "square", "relief", "triangle", "round_hole",
        "notch", "bite"])
def test_what_the_fab_can_cut_is_quiet(void):
    assert _cutouts(_less(void)) == []


def test_a_round_cutout_is_held_to_the_non_plated_hole():
    (v,) = _cutouts(_less(Point(10, 10).buffer(0.2)))
    assert (v["kind"], v["min_mm"]) == ("dfm_cutout_width", 0.5)


def test_a_narrow_neck_and_a_narrow_notch_are_found_where_they_are():
    wide = box(10, 10, 14, 20).union(box(20, 10, 24, 20))
    (v,) = _cutouts(_less(wide.union(box(13, 14, 21, 14.6))))
    assert v["width_mm"] == pytest.approx(0.6, abs=0.05)
    assert 14 < v["pos"][0] < 20
    # an L of 0.8 mm legs: its corner is wider than its legs (ble-env-node)
    (v,) = _cutouts(_less(box(10, 10, 18, 10.8).union(box(17.2, 10, 18, 20))))
    assert v["width_mm"] == pytest.approx(0.8, abs=0.02)
    (v,) = _cutouts(_less(box(35, 10, 41, 10.5)))
    assert v["width_mm"] == pytest.approx(0.5, abs=0.05)
    assert 35 < v["pos"][0] < 40


def test_no_figure_or_no_outline_judges_nothing():
    narrow = _less(box(10, 10, 10.3, 13))
    assert _cutouts(narrow, {}) == []
    assert _cutouts(Polygon()) == []


# ------------------------------------------------------------ hole to slot

def _slot(x0, x1, y=10.0, w=1.0):
    return gerblib.Slot(line=LineString([(x0, y), (x1, y)]), diameter=w)


def _hole(x, y=10.0, d=0.3):
    return SimpleNamespace(x=x, y=y, diameter=d, plated=True)


def _hits(holes=(), slots=(), cast=(), bg=None, spans=None):
    vios: list = []
    dfm_check.check_hole_to_slot(
        SimpleNamespace(holes=list(holes), slots=list(slots)), R2, vios, cast,
        bg=bg, spans=spans)
    return vios


def test_a_hole_that_runs_into_a_slot_is_an_error_whatever_its_net():
    # J5 pad 2's slot ends at 113.2, the via's hole starts at 113.15
    (v,) = _hits([_hole(113.3)], [_slot(112.1, 112.7)])
    assert (v["kind"], v["severity"], v["distance_mm"]) == (
        "dfm_hole_to_slot", "error", 0.0)
    assert "run into each other" in v["msg"]
    assert "dfm_hole_to_slot" in dfm_check.DFM_FAMILIES["drill"]


def test_a_hole_beside_a_slot_is_an_error_then_a_warning_then_quiet():
    (v,) = _hits([_hole(113.47)], [_slot(112.1, 112.7)])      # 0.12 mm
    assert v["severity"] == "error"
    (v,) = _hits([_hole(113.65)], [_slot(112.1, 112.7)])      # 0.3 mm
    assert v["severity"] == "warning"
    assert v["min_mm"] == R2["abs_min_hole_to_hole_mm"]
    assert v["distance_mm"] == pytest.approx(0.3, abs=0.005)
    assert _hits([_hole(113.85)], [_slot(112.1, 112.7)]) == []  # 0.5 mm


def test_two_slots_and_a_round_hole_written_as_a_route_count_too():
    (v,) = _hits(slots=[_slot(10, 12), _slot(13.2, 15)])
    assert v["distance_mm"] == pytest.approx(0.2, abs=0.005)
    as_route = _slot(13.0, 13.000001, w=0.4)        # 0.3 mm from the slot
    (v,) = _hits(slots=[_slot(10, 12), as_route])
    assert "hole (0.40 mm)" in v["msg"]
    # a USB-C socket's own round pins, 0.44 mm apart (pinned core's J1)
    assert _hits(slots=[as_route, _slot(13.84, 13.840001, w=0.4)]) == []
    (v,) = _hits([_hole(13.3)], [as_route])
    assert "run into each other" in v["msg"]


def test_what_other_checks_judge_is_left_out():
    near = [_hole(113.3)], [_slot(112.1, 112.7)]
    assert _hits(*near, spans={(113.3, 10.0): {}}) == []
    assert _hits(*near, cast=[(113.3, 10.0, 0.3)]) == []
    assert _hits([_hole(1), _hole(1.35)]) == []        # round and round


def test_a_part_that_draws_a_hole_on_its_own_slot_only_warns():
    # LumenPnP's J7: one pad number with a 1.2 mm hole and a 3 x 1 mm slot
    pad = SimpleNamespace(ref="J7", number="2", poly=Point(112.4, 10).buffer(2))
    bg = SimpleNamespace(vias_of=lambda **k: [], pads_of=lambda layer: [pad])
    (v,) = _hits([_hole(112.4, d=1.2)], [_slot(111.4, 113.4)], bg=bg)
    assert (v["severity"], v["refs"]) == ("warning", ["J7"])
    # two pads of one part that run into each other stay an error
    other = SimpleNamespace(ref="J7", number="3", poly=Point(113.9, 10).buffer(.3))
    small = SimpleNamespace(ref="J7", number="2", poly=Point(112.4, 10).buffer(1))
    bg = SimpleNamespace(vias_of=lambda **k: [],
                         pads_of=lambda layer: [small, other])
    (v,) = _hits([_hole(113.9, d=1.2)], [_slot(111.4, 113.4)], bg=bg)
    assert (v["severity"], v["refs"]) == ("error", ["J7"])


# --------------------------------------------- whole boards, through run()

NEW = {"dfm_cutout_width", "dfm_hole_to_slot"}


@pytest.mark.parametrize("change, kind", [
    (lambda t: slot_too_narrow.surgery(t)[0], "dfm_cutout_width"),
    (lambda t: slot_too_narrow.surgery(t, width=1.0)[0], None),
    (lambda t: via_into_slot.surgery(t)[0], "dfm_hole_to_slot"),
    (lambda t: via_into_slot.surgery(t, into=-0.5)[0], None),
], ids=["narrow", "wide", "into", "beside"])
def test_dfm_check_finds_it_on_a_board(tmp_path, change, kind):
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text(change(mutlib.load_golden("blinky2")), encoding="utf-8")
    drop = tuple(f for f in dfm_check.DFM_FAMILIES if f != "drill")
    found = [v["kind"] for v in dfm_check.run(pcb, skip=drop)["violations"]
             if v["kind"] in NEW]
    assert found == ([kind] if kind else [])

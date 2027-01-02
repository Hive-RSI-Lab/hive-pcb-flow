"""dfm_check's board_shape family (scripts/lib/board_shape.py): a strip of
board too thin to last, square corners a round cutter can't make, a rail that
can't be broken off, machined screw holes the fab can't make, and the outline
itself: a finger or neck of it, a second one, a line too wide."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
for p in ("scripts", "scripts/lib", "tests/golden/mutations"):
    sys.path.insert(0, str(ROOT / p))

import board_finger  # noqa: E402
import board_shape  # noqa: E402
import counterbore  # noqa: E402
import countersink_too_deep  # noqa: E402
import dfm_check  # noqa: E402
import mutlib  # noqa: E402
import outline_line_too_wide  # noqa: E402
import rail_without_break_holes  # noqa: E402
import second_board_outline  # noqa: E402
import slot_by_the_edge  # noqa: E402
import square_notch  # noqa: E402
from geom import load_board  # noqa: E402

LIM = yaml.safe_load((ROOT / "reference" / "jlc_capabilities.yaml").read_text(
    encoding="utf-8"))["board_shape"]
BOARD = box(0, 0, 50, 40)


def _bg(*pads, thick=1.6):
    return SimpleNamespace(pads_of=lambda layer=None: list(pads), npth=[],
                           stackup=SimpleNamespace(total_thickness=thick))


def _pad(*sunk, ref="H1", drill=3.2, net="", at=(5, 5)):
    return SimpleNamespace(ref=ref, drill=(drill, drill), sunk=sunk, net=net,
                           center=at)


def _find(outline=BOARD, holes=(), bg=None, notes="", lim=LIM):
    return board_shape.check(bg or _bg(), outline, list(holes), lim,
                             notes=notes)[0]


def _said(*a, **k):
    return [(v["kind"], v["severity"]) for v in _find(*a, **k)]


def _bites(x0, x1, y, d=0.6, pitch=0.85):
    n = int((x1 - x0) / pitch)
    return [SimpleNamespace(x=x0 + 0.5 + pitch * i, y=y, diameter=d,
                            plated=False) for i in range(n)]


# ------------------------------------------------------------- a thin strip

def _slot(strip, wide=1.5):
    """A round-ended slot `strip` mm from the left edge."""
    x = strip + wide / 2
    return BOARD.difference(
        Polygon(box(x - .01, 10, x + .01, 15)).buffer(wide / 2 - .01))


@pytest.mark.parametrize("strip, want", [
    (0.2, [("dfm_thin_strip", "error")]),
    (0.3, [("dfm_thin_strip", "warning")]),
    (0.5, [("dfm_thin_strip", "warning")]),
    (0.7, []),
    (3.0, []),
])
def test_strip_between_a_slot_and_the_edge(strip, want):
    assert _said(_slot(strip)) == want


def test_strip_names_its_width_and_place():
    (v,) = _find(_slot(0.5))
    assert v["width_mm"] == 0.5 and v["pos"][0] == pytest.approx(0.25, abs=.01)
    assert "0.50 mm wide" in v["msg"] and "edge of the board" in v["msg"]


def test_strip_between_two_cutouts_only_warns():
    two = BOARD.difference(unary_union([Point(20, 20).buffer(2),
                                        Point(24.2, 20).buffer(2)]))
    assert _said(two) == [("dfm_thin_strip", "warning")]


def test_break_holes_drawn_on_the_outline_are_not_strips():
    row = [Point(10 + 0.85 * i, 0.3).buffer(0.25) for i in range(6)]
    assert _said(BOARD.difference(unary_union(row))) == []


# ------------------------------------------------------------ square corners

NOTCH = box(-1, 10, 3, 16)


def test_square_notch_warns_once():
    (v,) = _find(BOARD.difference(NOTCH))
    assert (v["kind"], v["severity"], v["count"]) == (
        "dfm_square_corner", "warning", 2)
    assert "3.00 x 6.00 mm" in v["msg"]


def test_two_openings_make_one_finding_with_both_places():
    (v,) = _find(BOARD.difference(unary_union([NOTCH, box(20, 20, 26, 24)])))
    assert len(v["items"]) == 2 and v["count"] == 6


@pytest.mark.parametrize("opening", [
    NOTCH.buffer(-0.5).buffer(0.5),                         # rounded, 0.5 mm
    unary_union([NOTCH, Point(3, 10).buffer(0.6),           # dog bones
                 Point(3, 16).buffer(0.6)]),
    box(20, 10, 21.2, 30),                                  # isolation slot
    Polygon([(-1, 10), (4, 13), (-1, 16)]),                 # one corner
], ids=["rounded", "relief", "narrow", "vee"])
def test_openings_that_are_fine(opening):
    assert _said(BOARD.difference(opening)) == []


@pytest.mark.parametrize("note, warns", [
    ("SQUARE CORNERS for the case rib", True),
    ("probe tongue in a slot", True),
    ("square pads", False),
    ("", False),
])
def test_a_note_makes_a_narrow_slot_count(note, warns):
    cut = BOARD.difference(box(20, 10, 21.8, 15))
    assert bool(_find(cut, notes=note)) is warns


def test_the_gap_beside_break_holes_is_not_an_opening():
    cut = BOARD.difference(box(10, 10, 30, 13))
    assert _said(cut) == [("dfm_square_corner", "warning")]
    assert _said(cut, _bites(5, 9.6, 10.3)) == []


# ------------------------------------------------------ a rail on solid tabs

GAP = box(6, 40, 44, 42)
RAILED = box(0, 0, 50, 47).difference(GAP)


def test_rail_on_two_solid_tabs():
    (v,) = _find(RAILED)
    assert (v["kind"], v["severity"]) == ("dfm_solid_rail", "warning")
    assert v["tabs_mm"] == [6.0, 6.0]


def test_rail_with_break_holes_or_a_score_line_is_fine():
    row = _bites(0, 6, 40.3) + _bites(44, 50, 40.3)
    assert _said(RAILED, row) == []
    assert _said(RAILED, notes="V-SCORE HERE") == []


def test_rail_with_holes_in_one_tab_only():
    (v,) = _find(RAILED, _bites(0, 6, 40.3))
    assert v["tabs_mm"] == [6.0]


def test_plated_holes_are_not_break_holes():
    row = _bites(0, 6, 40.3) + _bites(44, 50, 40.3)
    for h in row:
        h.plated = True
    assert _said(RAILED, row) == [("dfm_solid_rail", "warning")]


def test_a_strip_with_a_part_on_it_is_no_rail():
    bg = _bg(_pad(ref="J1", net="GND", at=(25, 44)))
    assert _said(RAILED, bg=bg) == []


def test_half_a_board_is_no_rail():
    halves = box(0, 0, 50, 62).difference(GAP)              # 20 mm wide
    assert _said(halves) == []


# ------------------------------------------------------ machined screw holes

def _sink(size=6.5, depth=0.0, angle=90.0, side="front", mode="countersink"):
    return (side, mode, size, depth, angle)


@pytest.mark.parametrize("sunk, left", [
    ([_sink()], -0.05),                                     # 1.65 mm cone
    ([_sink(size=6.0)], 0.2),                               # not over 0.2
    ([_sink(size=5.6)], None),                              # 0.4 mm left
    ([_sink(size=5.0), _sink(size=5.0, side="back")], -0.2),
    ([_sink(size=4.0, depth=1.5)], 0.1),                    # deeper than cone
    ([_sink(size=6.5, angle=120.0)], None),
], ids=["through", "limit", "fine", "both-sides", "depth", "flat"])
def test_countersink_depth(sunk, left):
    vs = _find(bg=_bg(_pad(*sunk)))
    if left is None:
        assert vs == []
    else:
        (v,) = vs
        assert (v["kind"], v["severity"]) == ("dfm_countersink_depth", "error")
        assert v["left_mm"] == pytest.approx(left, abs=1e-3)
        assert v["refs"] == ["H1"]


def test_equal_countersinks_are_one_finding():
    (v,) = _find(bg=_bg(*(_pad(_sink(), ref=f"H{i}") for i in range(1, 5))))
    assert v["refs"] == ["H1", "H2", "H3", "H4"] and v["count"] == 4


def test_a_countersink_without_angle_or_depth_is_not_judged():
    vios, facts = board_shape.check(
        _bg(_pad(_sink(angle=0.0))), BOARD, [], LIM, notes="")
    assert vios == [] and "H1" in facts["not_judged"][0]


def test_counterbore_is_an_error_where_the_fab_makes_none():
    bg = _bg(_pad(_sink(mode="counterbore", depth=0.8)))
    assert _said(bg=bg) == [("dfm_counterbore", "error")]
    assert _said(bg=bg, lim={**LIM, "counterbore": True}) == []


def test_a_fab_without_these_limits_is_not_judged():
    assert board_shape.check(_bg(_pad(_sink())), RAILED, [], None) == ([], {})


# ------------------------------------------- a finger or neck of the outline

def _notched(finger, deep=3.0):
    """Two round-cornered notches in the left edge, `finger` mm apart."""
    return BOARD.difference(unary_union([
        box(-5, y, deep, y + 5).buffer(-1).buffer(1)
        for y in (10, 15 + finger)]))


@pytest.mark.parametrize("finger, width", [
    (0.5, 0.5), (1.2, 1.2), (2.0, None), (3.0, None)])
def test_finger_between_two_notches(finger, width):
    found = _find(_notched(finger))
    if width is None:
        assert found == []
    else:
        (v,) = found
        assert (v["kind"], v["severity"]) == ("dfm_narrow_board", "warning")
        assert v["width_mm"] == pytest.approx(width, abs=0.02)
        assert v["pos"][1] == pytest.approx(15 + finger / 2, abs=0.5)
        assert f"finger {width:.1f}" in v["msg"]


def test_a_bump_shorter_than_it_is_wide_is_quiet():
    assert _find(_notched(1.2, deep=1.0)) == []


@pytest.mark.parametrize("neck, width", [(1.0, 1.0), (1.9, 1.9), (2.1, None)])
@pytest.mark.parametrize("shape", ["round", "long"])
def test_neck_between_two_halves(neck, width, shape):
    cut = ([Point(25, y).buffer(20 - neck / 2) for y in (0, 40)]
           if shape == "round" else
           [box(20, -1, 32, 20 - neck / 2).buffer(-1).buffer(1),
            box(20, 20 + neck / 2, 32, 41).buffer(-1).buffer(1)])
    found = _find(BOARD.difference(unary_union(cut)))
    if width is None:
        assert found == []
    else:
        (v,) = found
        assert "a neck" in v["msg"]
        assert v["width_mm"] == pytest.approx(width, abs=0.03)


@pytest.mark.parametrize("shape", [
    BOARD, Point(0, 0).buffer(20), BOARD.buffer(-3).buffer(3),
    Polygon([(0, 0), (40, 0), (30, 15)]),            # a pointed corner
    BOARD.difference(unary_union([Point(5 + 1.27 * i, 0).buffer(0.3)
                                  for i in range(20)])),    # half-holes
], ids=["square", "round", "rounded", "pointed", "half-holes"])
def test_usual_outlines_have_no_narrow_place(shape):
    assert board_shape.narrow_places(shape, 2.0) == []


def test_a_tab_with_break_holes_is_meant_to_be_narrow():
    board = unary_union([BOARD, box(49, 18, 54, 19.5), box(53, 0, 60, 40)])
    holes = [SimpleNamespace(x=50.5, y=18.3 + 0.8 * i, diameter=0.5,
                             plated=False) for i in range(2)]
    assert "dfm_narrow_board" in [k for k, _s in _said(board)]
    assert "dfm_narrow_board" not in [k for k, _s in _said(board, holes)]


# ----------------------------------------------------------- other outlines

def _others(*more, notes=""):
    found = board_shape.check(_bg(), BOARD, [], LIM, notes=notes,
                              pieces=[BOARD, *more])[0]
    return [(v["kind"], v["severity"]) for v in found]


def test_second_outline_beside_the_board_is_an_error():
    assert _others(box(0, 50, 20, 60)) == [("dfm_second_outline", "error")]
    (v,) = board_shape.check(_bg(), BOARD, [], LIM, notes="",
                             pieces=[BOARD, box(0, 50, 20, 60)])[0]
    assert "50 x 40 mm, the whole file 50 x 60 mm" in v["msg"]


def test_a_cutout_is_no_second_outline():
    assert _others(box(10, 10, 20, 20)) == []


def test_outlines_that_touch_warn_unless_they_are_scored():
    half = box(50, 0, 90, 40)
    assert _others(half) == [("dfm_second_outline", "warning")]
    assert _others(half, notes="V-SCORE HERE") == []


# ------------------------------------------------------ the outline's line

@pytest.mark.parametrize("width, said", [
    (0.05, 0), (0.1, 0), (0.4, 0), (0.45, 1), (1.0, 1)])
def test_width_of_the_outline_line(width, said):
    edge = BOARD.exterior
    found = board_shape.check(_bg(), BOARD, [], LIM, notes="",
                              pieces=[BOARD], lines=[(edge, width)])[0]
    assert [v["kind"] for v in found] == ["dfm_outline_width"] * said
    if width == 1.0:
        assert "51 x 41 mm over its outer" in found[0]["msg"]
        assert "49 x 39 mm over its inner" in found[0]["msg"]


# --------------------------------------------- whole boards, through run()

CASES = {
    "slot": (slot_by_the_edge, {}, "dfm_thin_strip"),
    "slot-in": (slot_by_the_edge, {"strip": 1.5}, None),
    "notch": (square_notch, {}, "dfm_square_corner"),
    "notch-relief": (square_notch, {"relief": True}, None),
    "rail": (rail_without_break_holes, {}, "dfm_solid_rail"),
    "rail-holes": (rail_without_break_holes, {"holes": True}, None),
    "sink": (countersink_too_deep, {}, "dfm_countersink_depth"),
    "sink-small": (countersink_too_deep,
                   {"sink": "countersink (size 5.6) (angle 90)"}, None),
    "bore": (counterbore, {}, "dfm_counterbore"),
    "finger": (board_finger, {}, "dfm_narrow_board"),
    "finger-wide": (board_finger, {"finger": 3.0}, None),
    "second": (second_board_outline, {}, "dfm_second_outline"),
    "second-inside": (second_board_outline, {"at": (134, 120, 140, 121.5)},
                      None),
    "line": (outline_line_too_wide, {}, "dfm_outline_width"),
    "line-thin": (outline_line_too_wide, {"width": 0.2}, None),
}


@pytest.mark.parametrize("script, how, kind", CASES.values(), ids=CASES)
def test_dfm_check_finds_it_on_a_board(tmp_path, script, how, kind):
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text(script.surgery(mutlib.load_golden("blinky2"), **how)[0],
                   encoding="utf-8")
    drop = tuple(f for f in dfm_check.DFM_FAMILIES if f != "board_shape")
    found = [v["kind"] for v in dfm_check.run(pcb, skip=drop)["violations"]
             if v["kind"] in board_shape.KINDS]
    assert found == ([kind] if kind else [])


@pytest.mark.parametrize("name, mode", [
    ("countersink-too-deep", ("front", "countersink", 6.5, 0.0, 90.0)),
    ("counterbore", ("front", "counterbore", 6.0, 0.8, 0.0))])
def test_geom_reads_the_machined_hole_as_kicad_saves_it(name, mode):
    bg = load_board(ROOT / "tests" / "golden" / "mutants" / name
                    / "blinky2.kicad_pcb")
    assert {p.sunk for p in [*bg.pads_of(), *bg.npth] if p.ref == "H1"} == {
        (mode,)}

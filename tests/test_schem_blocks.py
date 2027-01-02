"""Tests for scripts/schem_blocks.py, the block diagram that s.blocks() draws."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import schem_blocks as sb  # noqa: E402

SIG, SUP = (1, 1, 1), (2, 2, 2)


def text_w(s, size=1.27):
    return max((len(ln) for ln in s.split("\n")), default=0) * size * 0.85


def text_h(s, size=1.27):
    return (s.count("\n") + 1) * size * 1.6


def draw(grid, links, **more):
    what = {k: (k.upper(), "some words") for row in grid for k in row.split() if k != "-"} | more
    return sb.layout(grid, what, links, text_w, text_h, SIG, SUP)


def ends(grid, links, **more):
    """Every arrow as (box it leaves, side, box it meets, side), read off the drawing."""
    boxes, lines, _words, _w, _h = draw(grid, links, **more)

    def on(p):
        for b in boxes:
            x0, y0, x1, y1 = b[1:5]
            if y0 <= p[1] <= y1 and min(abs(p[0] - x0), abs(p[0] - x1)) < 1e-6:
                return b[0], "left" if abs(p[0] - x0) < 1e-6 else "right"
            if x0 <= p[0] <= x1 and min(abs(p[1] - y0), abs(p[1] - y1)) < 1e-6:
                return b[0], "top" if abs(p[1] - y0) < 1e-6 else "foot"
        raise AssertionError(f"an arrow ends at {p}, on no box")
    return [on(pts[0]) + on(pts[-1]) for pts, _c, _w in lines if on_path(pts)]


def on_path(pts):                                  # not an arrow's head, whose lines are slanted
    return all(a[0] == b[0] or a[1] == b[1] for a, b in zip(pts, pts[1:]))


@pytest.mark.parametrize("grid, links, want", [
    (["a b"], ["a > b"], [("a", "right", "b", "left")]),
    (["a b"], ["b > a"], [("b", "left", "a", "right")]),
    (["a", "b"], ["a > b"], [("a", "foot", "b", "top")]),
    (["a", "b"], ["b > a"], [("b", "top", "a", "foot")]),
    (["a -", "- b"], ["a > b"], [("a", "right", "b", "left")]),
    (["a - b"], ["a > b"], [("a", "right", "b", "left")]),                  # over an empty place
    (["a b c"], ["a > c"], [("a", "foot", "c", "foot")]),                   # under the one between
    (["a x b", "c y d"], ["a > d", "c > b"], [("a", "foot", "d", "top"), ("c", "top", "b", "foot")]),
    (["a b c", "- d -"], ["a > b > c", "c > d", "d > a"],                   # a loop that comes back
     [("a", "right", "b", "left"), ("b", "right", "c", "left"), ("c", "left", "d", "right"), ("d", "left", "a", "right")]),
])
def test_an_arrow_leaves_and_meets_the_boxes_it_names(grid, links, want):
    assert ends(grid, links) == want


def test_arrows_out_of_one_box_share_their_stem_and_two_signals_do_not():
    _b, lines, _w, _x, _y = draw(["a b", "- c", "- d"], ["a => c", "a => d"])
    c, d = [pts for pts, _c, _w in lines if on_path(pts)]
    assert c[:2] == d[:2]
    _b, lines, _w, _x, _y = draw(["a b"], ["a > b", "b > a"])
    there, back = [pts for pts, _c, _w in lines if on_path(pts)]
    assert abs(there[0][1] - back[0][1]) >= sb.STEP - 1e-6


def test_a_supply_has_its_own_colour_and_a_box_only_supplies_reach_is_marked():
    boxes, lines, _w, _x, _y = draw(["a b v"], ["a > b", "v => b"])
    assert {c for _p, c, w in lines if w > 0.3} == {SUP}
    assert {b[0]: b[7] for b in boxes} == {"a": False, "b": False, "v": True}


def test_both_ways_has_two_heads():
    heads = [sum(not on_path(p) for p, _c, _w in draw(["a b"], [s])[1]) for s in ("a > b", "a <> b", "a => b", "a <=> b")]
    assert heads == [1, 2, 1, 2]


def test_a_battery_arrow_is_a_supply_both_ways():
    _b, lines, _w, _x, _y = draw(["a b"], ["a <=> b: PACK"])
    assert {c for _p, c, _w in lines} == {SUP}
    assert [w > 0.3 for p, _c, w in lines if on_path(p)] == [True]


def test_the_gap_grows_with_the_words():
    short, long = (draw(["a b"], [f"a > b: {w}"])[3] for w in ("5 V", "a much longer set of words"))
    assert long > short + 15


@pytest.mark.parametrize("grid, links, more, says", [
    (["a b"], ["a > c"], {}, "names 'c', which is not in the grid"),
    (["a b"], ["a b"], {}, "joins nothing"),
    (["a b"], ["a > a"], {}, "joins a box to itself"),
    (["a a"], [], {}, "stands in the grid twice"),
    (["a b"], [], {"c": ("C",)}, "c is not in the grid"),
    (["a", "x", "b"], ["a > b"], {}, "has boxes in its way"),
])
def test_a_diagram_that_cannot_be_drawn_says_why(grid, links, more, says):
    with pytest.raises(sb.BlockError, match=says):
        draw(grid, links, **more)


def test_the_key_goes_in_a_free_corner_or_nowhere():
    boxes, lines, words, w, h = draw(["a b c", "- - d"], ["a > b > c", "c => d"])
    x, _y = sb.room(w, h, (10, 2), lines, boxes, words, text_w, text_h)
    assert x == 0
    boxes, lines, words, w, h = draw(["a b"], ["a > b"])
    assert sb.room(w, h, (10, 2), lines, boxes, words, text_w, text_h) is None

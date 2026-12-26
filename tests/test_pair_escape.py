"""Differential pairs that can't leave a ball grid together (issue #1775).

An 8 x 8 grid at 1 mm with its partner east of it. Each fault stands beside
its quiet twin."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests"))

import pair_escape  # noqa: E402
import place_metrics  # noqa: E402
from test_lane_order_2104 import _pad  # noqa: E402
from test_place import _fp  # noqa: E402

N = 8


def _bga(nets, angle=0.0, rows=N):
    """Balls A1..: `nets` is {(row, col): net}, row 0 at the top."""
    pads = "".join(
        _pad(f"{chr(65 + r)}{c + 1}", c - (N - 1) / 2, r - (rows - 1) / 2,
             nets.get((r, c)), size=0.4)
        for r in range(rows) for c in range(N))
    return _fp("U1", 20, 30, angle=angle, pads=pads, cy=(-5, -5, 5, 5))


def _far(ref, x, y, nets):
    return _fp(ref, x, y, pads="".join(
        _pad(str(i + 1), 0, 0.6 * i, n) for i, n in enumerate(nets)))


def _run(tmp_path, body, n, con=True):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text(f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 60 60) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body})
""", encoding="utf-8")
    args = ["--pcb", str(pcb)]
    if con:
        c = tmp_path / "constraints.json"
        c.write_text(json.dumps({"diff_pairs": [
            {"p": f"L{i}_P", "n": f"L{i}_N", "base": f"L{i}"}
            for i in range(n)]}))
        args += ["--constraints", str(c)]
    payload, _ = place_metrics.run(args)
    return ([v for v in payload["violations"]
             if v["kind"] in pair_escape.KINDS],
            payload["metrics"]["pair_escape"], payload)


def _one(p, n, **kw):
    return _bga({p: "L0_P", n: "L0_N"}, **kw)


EAST = _far("J1", 45, 30, ["L0_P", "L0_N"])


def test_a_pair_split_across_a_ball_row_warns(tmp_path):
    (v,), (fact,), _ = _run(tmp_path, _one((2, 6), (4, 6)) + EAST, 1)
    assert (v["kind"], v["severity"]) == ("pair_balls_apart", "warning")
    assert v["balls"] == ["C7", "E7"] and v["gap_mm"] == pytest.approx(2.0)
    assert fact["balls_apart"] == 1


@pytest.mark.parametrize("n", [(3, 6), (2, 7), (3, 7)])
def test_neighbouring_balls_are_quiet(tmp_path, n):
    vs, (fact,), _ = _run(tmp_path, _one((2, 6), n) + EAST, 1)
    assert vs == [] and fact["sides"] == {"right": {"pairs": 1, "rows": N}}


def test_halves_that_go_opposite_ways_warn(tmp_path):
    far = _far("R1", 45, 30, ["L0_P"]) + _far("R2", 3, 30, ["L0_N"])
    (v,), _, _ = _run(tmp_path, _one((3, 3), (3, 4)) + far, 1)
    assert v["kind"] == "pair_sides_apart"
    assert v["sides"] == [["right"], ["left"]]


def _many(k, cols=(7, 6)):
    """k pairs, side by side in a row, two rows' worth deep from the east."""
    nets, far = {}, []
    for i in range(k):
        r, c = i % N, N - 1 - 2 * (i // N)
        nets[(r, c)], nets[(r, c - 1)] = f"L{i}_P", f"L{i}_N"
        far += [f"L{i}_P", f"L{i}_N"]
    return _bga(nets) + _far("J1", 55, 30 - 0.3 * len(far), far)


def test_more_pairs_than_rows_on_a_side_warns_once(tmp_path):
    (v,), _, payload = _run(tmp_path, _many(N + 1), N + 1)
    assert (v["kind"], v["side"], v["pairs"], v["rows"]) == \
        ("pair_side_crowded", "right", N + 1, N)
    assert v["deepest"][0] == "L8_P / L8_N"          # the one in the third row
    # the pins are the schematic's, so a placement score leaves it out
    assert "pair_side_crowded" in place_metrics.NOTE_KINDS
    assert "pair_escape" in payload["coverage"]["ran"]


def test_a_pair_per_row_is_quiet(tmp_path):
    assert _run(tmp_path, _many(N), N)[0] == []


def test_a_grid_turned_45_degrees_is_judged_for_balls_only(tmp_path):
    vs, (fact,), _ = _run(
        tmp_path, _one((2, 6), (4, 6), angle=45.0) + EAST, 1)
    assert [v["kind"] for v in vs] == ["pair_balls_apart"]
    assert fact["sides_judged"] is False and fact["sides"] == {}


def test_without_constraints_the_family_is_a_hole(tmp_path):
    _, facts, payload = _run(tmp_path, _one((2, 6), (4, 6)) + EAST, 1, False)
    assert "pair_escape" in payload["coverage"]["skipped_error"]

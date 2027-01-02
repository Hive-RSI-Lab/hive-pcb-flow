"""dfm family `thin_join`: a track that touches its pad by next to nothing.

Known answers: P1 is a 1 x 1 mm pad at (10, 10), its left rim at x = 9.5. A
0.5 mm track from the left that ends at x has a round tip that reaches x + 0.25,
so at the rim its neck is 2 * sqrt(0.25^2 - (9.5 - x)^2) wide. Ended at 9.265 it
is 0.17 mm (found); ended at 9.35 it is 0.4 mm, and at 9.5 the whole 0.5 mm.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dfm_check  # noqa: E402
import geom  # noqa: E402
import thin_join as tj  # noqa: E402
from test_tombstone import _fill, _pcb, _seg  # noqa: E402

MUTANT = REPO / "tests" / "golden" / "mutants" / "track-barely-joins" / "blinky2.kicad_pcb"


def _pad(ref="P1", x=10.0, y=10.0, size=1.0, net="S"):
    return (f'  (footprint "t:TP" (at {x} {y}) (layer "F.Cu") (attr smd)\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS"))\n'
            f'    (pad "1" smd rect (at 0 0) (size {size} {size}) (layers "F.Cu") (net "{net}")))\n')


def _to(x, w=0.5, y=10, start=5):
    return _seg(start, y, x, y, "S", w, "F.Cu")


def _patch(net, pts=((9, 9.8), (9.7, 9.5), (10, 9.8), (9.7, 10.3), (9, 10.2)), layer="F.Cu"):
    return (f'  (gr_poly (pts {" ".join(f"(xy {x} {y})" for x, y in pts)})\n'
            f'    (stroke (width 0) (type solid)) (fill yes) (layer "{layer}") (net "{net}"))\n')


def _check(tmp_path, body, least=0.1):
    return tj.check(geom.load_board(_pcb(tmp_path, body)), least)


def test_a_track_that_stops_at_the_rim_is_found(tmp_path):
    [v], facts = _check(tmp_path, _pad() + _to(9.265))
    assert v["kind"] == tj.KIND and v["severity"] == "warning"
    assert (v["net"], v["refs"], v["layer"], v["pad"]) == ("S", ["P1"], "F.Cu", "1")
    assert v["neck_mm"] == pytest.approx(0.17, abs=0.01) and v["track_mm"] == 0.5
    assert facts == {"thin_join": {"nets": 1}}


def test_two_tracks_whose_tips_kiss_are_found(tmp_path):
    [v], _ = _check(tmp_path, _seg(5, 10, 8, 10, "S", 0.2, "F.Cu")
                    + _seg(8, 10.19, 8, 14, "S", 0.2, "F.Cu"))
    assert v["refs"] == [] and "track it should join" in v["msg"]


@pytest.mark.parametrize("body", [
    _pad() + _to(9.35),
    _pad() + _to(9.5),
    _pad() + _to(10),
    _pad() + _to(9.2),                          # never touches: an open, KiCad's own
    _pad() + _to(9.265) + _to(9.9, w=0.4),      # a second track holds the pad
    _pad() + _to(9.265) + _fill([(8, 8), (12, 8), (12, 12), (8, 12)], net="S"),
    _pad() + _to(9.265) + _patch("S"),          # copper drawn over the joint
    _pad(size=0.2) + _to(10, w=0.5),            # the pad is the slimmer one, and covered
], ids=["four-fifths", "half-round-in", "to-the-middle", "apart", "held-by-a-track",
        "held-by-a-pour", "held-by-a-drawing", "small-pad"])
def test_quiet_twins(tmp_path, body):
    assert _check(tmp_path, body)[0] == []


@pytest.mark.parametrize("patch", [
    _patch("S", layer="B.Cu"),
    _patch("S", pts=((9, 9.99), (10, 9.99), (10, 10.01), (9, 10.01))),
    _patch("S", layer="F.SilkS"),
], ids=["other-side", "a-sliver", "ink"])
def test_a_drawing_that_does_not_hold_the_joint_hides_nothing(tmp_path, patch):
    assert len(_check(tmp_path, _pad() + _to(9.265) + patch)[0]) == 1


def test_a_thin_track_that_keeps_four_fifths_of_its_width_is_joined(tmp_path):
    """A 0.1 mm track is the fab's least, so half of it is too little; the 20 %
    a fab may be off by is still a full joint."""
    def neck(mm):
        return 9.5 - (0.05 ** 2 - (mm / 2) ** 2) ** 0.5
    assert _check(tmp_path, _pad() + _to(neck(0.09), w=0.1))[0] == []
    [v], _ = _check(tmp_path, _pad() + _to(neck(0.06), w=0.1))
    assert v["min_mm"] == pytest.approx(0.08)


def test_a_net_with_an_unfilled_zone_is_named_not_judged(tmp_path):
    zone = ('  (zone (net "S") (layer "F.Cu") (hatch edge 0.5) (fill yes)\n'
            '    (polygon (pts (xy 8 8) (xy 12 8) (xy 12 12) (xy 8 12))))\n')
    vios, facts = _check(tmp_path, _pad() + _to(9.265) + zone)
    assert vios == [] and "S has a zone that isn't filled" in facts["not_judged"][0]


def test_dfm_check_runs_it_on_the_planted_board_and_skips_it():
    assert dfm_check.DFM_FAMILIES["thin_join"] == (tj.KIND,)
    found = [v for v in dfm_check.run(MUTANT)["violations"] if v["kind"] == tj.KIND]
    assert [v["refs"] for v in found] == [["TP2"]]
    vios = dfm_check.run(MUTANT, skip={"thin_join"})["violations"]
    assert tj.KIND not in [v["kind"] for v in vios]

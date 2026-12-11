"""geom.board_region and PlaceModel.outline: a board's interior Edge.Cuts
window is not board (#1558).

`bg.outline` is the largest Edge.Cuts face. A window drawn as a closed shape
is a face of its own beside the board, and a line-drawn frame whose window
outweighs its ring makes the window the largest face, so placement that read
`bg.outline` filled the window and the place gate passed it."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from shapely.geometry import Point, Polygon, box

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import geom  # noqa: E402
import placelib  # noqa: E402
import place_anneal  # noqa: E402
import place_seed  # noqa: E402


def _fp(ref: str, x: float, y: float, net: str) -> str:
    return (f'  (footprint "t:{ref}" (layer "F.Cu") (at {x} {y})\n'
            f'    (property "Reference" "{ref}" (at 0 0 0))\n'
            f'    (attr smd)\n'
            f'    (fp_rect (start -1 -1) (end 1 1) (stroke (width 0.05))'
            f' (fill no) (layer "F.CrtYd"))\n'
            f'    (pad "1" smd rect (at -0.5 0) (size 0.6 0.6)'
            f' (layers "F.Cu") (net "{net}"))\n'
            f'    (pad "2" smd rect (at 0.5 0) (size 0.6 0.6)'
            f' (layers "F.Cu") (net "GND")))\n')


def _rect(x0, y0, x1, y1) -> str:
    return (f'  (gr_rect (start {x0} {y0}) (end {x1} {y1})'
            f' (stroke (width 0.1)) (fill no) (layer "Edge.Cuts"))\n')


def _circle(cx, cy, r) -> str:
    return (f'  (gr_circle (center {cx} {cy}) (end {cx + r} {cy})'
            f' (stroke (width 0.1)) (fill no) (layer "Edge.Cuts"))\n')


def _lines(x0, y0, x1, y1) -> str:
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return "".join(
        f'  (gr_line (start {a[0]} {a[1]}) (end {b[0]} {b[1]})'
        f' (stroke (width 0.1)) (layer "Edge.Cuts"))\n'
        for a, b in zip(pts, pts[1:] + pts[:1]))


def _pcb(tmp_path, name: str, edges: str, body: str = "") -> Path:
    text = f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
{edges}{body})
"""
    p = tmp_path / f"{name}.kicad_pcb"
    p.write_text(text, encoding="utf-8")
    return p


# ---- the region itself ------------------------------------------------------

def test_ring_board_circle_window_is_a_hole(tmp_path):
    pcb = _pcb(tmp_path, "ring", _circle(40, 40, 30) + _circle(40, 40, 12))
    model = placelib.PlaceModel(pcb)
    assert len(model.outline.interiors) == 1
    assert not model.outline.contains(Point(40, 40))
    assert model.outline.contains(Point(40, 19))
    assert model.outline.area == pytest.approx(
        geom.load_board(pcb).outline.area - Point(0, 0).buffer(12).area,
        rel=0.01)


def test_line_frame_whose_window_outweighs_its_ring(tmp_path):
    # ring 1900 mm2, window 8100 mm2: the largest face is the window itself
    pcb = _pcb(tmp_path, "frame", _lines(0, 0, 100, 100) + _lines(5, 5, 95, 95))
    assert geom.load_board(pcb).outline.area == pytest.approx(8100.0)
    model = placelib.PlaceModel(pcb)
    assert model.outline.area == pytest.approx(1900.0)
    assert not model.outline.contains(Point(50, 50))
    assert model.outline.contains(Point(2, 50))


def test_window_drawn_twice_is_cut_once(tmp_path):
    # the same window as lines AND a gr_rect: two faces, one loop
    pcb = _pcb(tmp_path, "twice", _rect(0, 0, 60, 40)
               + _lines(20, 10, 40, 30) + _rect(20, 10, 40, 30))
    model = placelib.PlaceModel(pcb)
    assert model.outline.area == pytest.approx(60 * 40 - 20 * 20)
    assert not model.outline.contains(Point(30, 20))


def test_island_in_a_window_and_a_second_board():
    outer = box(0, 0, 100, 100)
    window = box(20, 20, 80, 80)
    island = box(40, 40, 60, 60)
    other = box(200, 0, 300, 100)          # a second board in the file
    got = geom.board_region([outer, other, window, island])
    assert isinstance(got, Polygon)
    # the ring outweighs the island; the island is board again but split
    # off, so only the larger piece stays (placement reads `.exterior`)
    assert got.area == pytest.approx(100 * 100 - 60 * 60)
    assert got.bounds == (0.0, 0.0, 100.0, 100.0)
    assert geom.board_region([]).is_empty


def test_plain_board_unchanged(tmp_path):
    pcb = _pcb(tmp_path, "plain", _rect(0, 0, 60, 40) + _circle(5, 5, 1.6))
    bg = geom.load_board(pcb)
    model = placelib.PlaceModel(pcb)
    # a mounting-hole circle is a hole too; the outer edge is untouched
    assert model.outline.exterior.bounds == bg.outline.exterior.bounds
    assert model.outline.area == pytest.approx(
        bg.outline.area - Point(0, 0).buffer(1.6).area, rel=0.01)


# ---- the place gate, seed and anneal ----------------------------------------

def test_gate_flags_a_part_in_the_window(tmp_path):
    pcb = _pcb(tmp_path, "gate", _circle(40, 40, 30) + _circle(40, 40, 12),
               _fp("R1", 40, 40, "A") + _fp("R2", 40, 20, "A"))
    model = placelib.PlaceModel(pcb)
    out = [v for v in placelib.legality_violations(model, {})
           if v["kind"] == "outside_outline"]
    assert [v["refs"] for v in out] == [["R1"]]


WINDOW = box(15, 8, 45, 32)


def _window_board(tmp_path, name, x=None):
    """60 x 40 board with a 30 x 24 window in its middle; R1..R4 share net A
    and sit on the ring (or, with x, all at one spot)."""
    spots = [(5, 5), (55, 5), (55, 35), (5, 35)]
    body = "".join(_fp(f"R{i + 1}", *(x or s), "A")
                   for i, s in enumerate(spots))
    return _pcb(tmp_path, name, _rect(0, 0, 60, 40) + _rect(15, 8, 45, 32),
                body)


def test_seed_keeps_parts_out_of_the_window(tmp_path):
    pcb = _window_board(tmp_path, "seed", x=(30, 20))
    ops, viol, _facts, model = place_seed.seed(pcb, {}, {}, 1.0, 0.8)
    assert not [v for v in viol if v["severity"] == "error"]
    for ref, fp in model.footprints.items():
        assert not fp.extents_abs().intersects(WINDOW), ref


def test_anneal_keep_in_region_excludes_the_window(tmp_path):
    pcb = _window_board(tmp_path, "anneal")
    model = placelib.PlaceModel(pcb)
    clusters, warns = placelib.build_clusters(model, {}, {})
    bodies = place_anneal._build_bodies(model, clusters, warns)
    eng = place_anneal.Engine(model, bodies, {}, {})
    assert eng._keep_in
    for region, _prep in eng._keep_in:
        assert not region.contains(Point(30, 20))
        assert region.intersection(WINDOW).area == pytest.approx(0.0, abs=1e-6)

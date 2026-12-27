"""lib/boardheat.py and thermalfv.LayerStack: how much one part warms another,
against answers known without them."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "lib"))
import boardheat  # noqa: E402
import geom  # noqa: E402
import thermalfv as fv  # noqa: E402


def board(tmp_path: Path, name: str = "b.kicad_pcb", x_far: float = 45.0,
          copper: str = "", outline: bool = True) -> Path:
    """60 x 40 mm, two layers of 35 um copper: D1 at x = 15, F1 at x = 21 and
    D2 at x_far, each two 2 x 3 mm pads on the front."""
    def part(ref, x, nets):
        return (f'(footprint "x" (layer "F.Cu") (at {x} 20) '
                f'(property "Reference" "{ref}") '
                + " ".join(f'(pad "{i}" smd rect (at {dx} 0) (size 2 3) '
                           f'(layers "F.Cu") (net {n} "{net}"))'
                           for i, (dx, (n, net)) in
                           enumerate(zip((-1.5, 1.5), nets), 1)) + ")")
    edge = ('(gr_rect (start 0 0) (end 60 40) (stroke (width 0.1) '
            '(type solid)) (fill no) (layer "Edge.Cuts"))') if outline else ""
    p = tmp_path / name
    p.write_text(f"""(kicad_pcb (version 20240108) (generator "t")
 (general (thickness 1.6))
 (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
 (setup (stackup (layer "F.Cu" (type "copper") (thickness 0.035))
  (layer "dielectric 1" (type "core") (thickness 1.51) (material "FR4") (epsilon_r 4.5))
  (layer "B.Cu" (type "copper") (thickness 0.035))))
 (net 0 "") (net 1 "/IN") (net 2 "/MID") (net 3 "/OUT") (net 4 "GND")
 {part("D1", 15, ((2, "/MID"), (1, "/IN")))}
 {part("F1", 21, ((2, "/MID"), (3, "/OUT")))}
 {part("D2", x_far, ((4, "GND"), (3, "/OUT")))}
 {copper} {edge})""")
    return p


def test_layers_tied_tightly_are_one_plane_of_their_summed_sheet():
    ny, nx, dx, h = 30, 40, 1e-3, 10.0
    rng = np.random.default_rng(1)
    a = rng.uniform(1e-3, 2e-2, (ny, nx))
    b = 0.3 * a
    q = np.zeros((ny, nx))
    q[10, 12] = 1.0
    one = fv.solve_plane(a + b, 2 * h, q, dx)
    two = fv.LayerStack([a, b], [1e9], h, dx).rise([10 * nx + 12])
    assert two[0] == pytest.approx(one, rel=1e-4)
    assert two[1] == pytest.approx(one, rel=1e-4)


def test_every_watt_leaves_through_the_two_faces():
    ny, nx, dx, h = 20, 25, 1e-3, 10.0
    s = np.full((ny, nx), 5e-3)
    s[:5, :8] = 0                       # a corner cut off the board
    st = fv.LayerStack([s, s / 10, s], [200.0, 300.0], h, dx,
                       [(0, 12, 12, 0.02), (1, 12, 12, 0.02)])
    t = st.rise([15 * nx + 20], 2.0)
    assert h * dx * dx * (t[0].sum() + t[2].sum()) == pytest.approx(2.0)
    assert t[:, :5, :8].max() == pytest.approx(0, abs=1e-9)


def test_an_unjoined_layer_stays_cold_and_a_barrel_warms_it():
    s = np.full((20, 20), 5e-3)
    src = [10 * 20 + 10]
    apart = fv.LayerStack([s, s], [0.0], 10.0, 1e-3).rise(src)
    assert apart[1].max() == pytest.approx(0, abs=1e-9)
    tied = fv.LayerStack([s, s], [0.0], 10.0, 1e-3,
                         [(0, 10, 10, 0.05)]).rise(src)
    assert tied[1, 10, 10] > 5 and tied[0, 10, 10] < apart[0, 10, 10]


def test_a_near_part_warms_the_fuse_more_than_a_far_one(tmp_path):
    bg = geom.fresh_board(board(tmp_path))[0]
    h = boardheat.BoardHeat(bg)
    w = h.per_watt("F1", ["D1", "D2", "X9"])
    assert set(w) == {"D1", "D2"}       # X9 is not on the board
    assert w["D1"] > 3 * w["D2"] > 0
    # the same path both ways, and a grid twice as fine agrees
    assert h.per_watt("D1", ["F1"])["F1"] == pytest.approx(w["D1"])
    fine = boardheat.BoardHeat(bg, grid_mm=0.25).per_watt("F1", ["D1"])
    assert fine["D1"] == pytest.approx(w["D1"], rel=0.10)


def test_a_bare_laminate_matches_the_closed_form_plate(tmp_path):
    # point source on a plate losing heat from both faces:
    # P/(2 pi G) K0(r sqrt(2h/G)), G the sheet; 1 mm board 200 mm across
    from scipy.special import k0
    s = np.full((400, 400), 0.8 * 1.0e-3)
    st = fv.LayerStack([s], [], 10.0, 0.5e-3)
    t = st.rise([200 * 400 + 200])[0]
    # one layer takes both faces' air
    for cells in (10, 20):
        want = k0(cells * 0.5e-3 * math.sqrt(20 / 0.8e-3)) / \
            (2 * math.pi * 0.8e-3)
        assert t[200, 200 + cells] == pytest.approx(want, rel=0.02)


def test_a_board_without_an_outline_says_so(tmp_path):
    with pytest.raises(ValueError, match="outline"):
        boardheat.BoardHeat(geom.fresh_board(
            board(tmp_path, outline=False))[0])

"""#1631: the three ground rules of check_return_path that look past one net's
corridor (lib/groundlegs.py): ground under a magnetic or a hot loop, a fast
net along its plane's edge, and ground pours joined too seldom.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import check_return_path  # noqa: E402
import groundlegs  # noqa: E402

FOUR = '(4 "In1.Cu" signal) (6 "In2.Cu" signal) '
W, H = 60, 40


def _zone(layer, *rect, net="GND", hole=None):
    """A filled pour; hole is cut as a slit so that it stays one outline."""
    x0, y0, x1, y1 = rect or (0, 0, W, H)
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if hole:
        a, b, c, d = hole
        pts += [(x0, b), (a, b), (a, d), (c, d), (c, b), (a, b), (x0, b)]
    xy = " ".join(f"(xy {x} {y})" for x, y in pts)
    return (f'  (zone (net "{net}") (layer "{layer}") (polygon (pts {xy}))\n'
            f'    (filled_polygon (layer "{layer}") (pts {xy})))\n')


def _part(ref, x, y, nets, *, lib="t:part", value="x", half=(3, 3), pitch=4,
          court=True, side="F.Cu"):
    yard = side.replace("Cu", "CrtYd")
    out = (f'  (footprint "{lib}" (layer "{side}") (at {x} {y})\n'
           f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS"))\n'
           f'    (property "Value" "{value}" (at 0 0 0) (layer "F.Fab"))\n')
    if court:
        a, b = half
        out += (f'    (fp_rect (start -{a} -{b}) (end {a} {b}) (stroke (width 0.05)'
                f' (type solid)) (fill no) (layer "{yard}"))\n')
    for i, net in enumerate(nets):
        dx = (i - (len(nets) - 1) / 2) * pitch
        out += (f'    (pad "{i + 1}" smd rect (at {dx} 0) (size 1 1) '
                f'(layers "{side}") (net "{net}"))\n')
    return out + "  )\n"


def _track(net, x0, y0, x1, y1, layer="F.Cu"):
    return (f'  (segment (start {x0} {y0}) (end {x1} {y1}) (width 0.2) '
            f'(layer "{layer}") (net "{net}"))\n')


def _via(x, y, net="GND"):
    return (f'  (via (at {x} {y}) (size 0.6) (drill 0.3) '
            f'(layers "F.Cu" "B.Cu") (net "{net}"))\n')


@pytest.fixture
def judge(tmp_path):
    def go(body, cons=None, inner=FOUR):
        pcb = tmp_path / "b.kicad_pcb"
        pcb.write_text(f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) {inner}(2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end {W} {H}) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body})
""", encoding="utf-8")
        cj = tmp_path / "c.json"
        cj.write_text(json.dumps(cons or {}), encoding="utf-8")
        out, _ = check_return_path.run(["--pcb", str(pcb), "--constraints", str(cj)])
        return out
    return go


def _of(out, kind):
    return [v for v in out["violations"] if v["kind"] == kind]


L1 = _part("L1", 20, 20, ["/SW", "+3V3"])


# ---------------------------------------------------- power_loop_no_plane

def test_a_hole_in_the_ground_under_an_inductor_is_an_error(judge):
    out = judge(L1 + _zone("In1.Cu", hole=(16, 16, 24, 24)))
    (v,) = _of(out, "power_loop_no_plane")
    assert v["severity"] == "error" and v["refs"] == ["L1"] and v["layer"] == "In1.Cu"
    assert v["ground_cover"] == 0
    assert 17 <= v["pos"][0] <= 23 and 17 <= v["pos"][1] <= 23


def test_an_inductor_over_whole_ground_is_silent_and_reported(judge):
    out = judge(L1 + _zone("In1.Cu"))
    assert not _of(out, "power_loop_no_plane")
    assert out["ground"]["loops"] == [
        {"ref": "L1", "layer": "In1.Cu", "ground_cover": 1.0}]
    assert not out.get("nothing_to_judge")


def test_a_supply_pour_under_an_inductor_is_not_ground(judge):
    out = judge(L1 + _zone("In1.Cu", net="+3V3") + _zone("In2.Cu"))
    assert _of(out, "power_loop_no_plane")


def test_two_layers_give_a_warning(judge):
    out = judge(L1 + _zone("B.Cu", hole=(16, 16, 24, 24)), inner="")
    (v,) = _of(out, "power_loop_no_plane")
    assert v["severity"] == "warning" and v["layer"] == "B.Cu"


def test_an_inductor_on_the_back_is_judged_against_the_layer_above_it(judge):
    back = _part("L1", 20, 20, ["/SW", "+3V3"], side="B.Cu")
    out = judge(back + _zone("In1.Cu") + _zone("In2.Cu", hole=(16, 16, 24, 24)))
    (v,) = _of(out, "power_loop_no_plane")
    assert v["layer"] == "In2.Cu"


@pytest.mark.parametrize("part, why", [
    (_part("L1", 20, 20, ["/A", "/B"], lib="t:L_Spiral_15mm"), "coil"),
    (_part("L1", 20, 20, ["/A", "/B"], value="CMC 90R common-mode"), "common-mode"),
    (_part("T1", 20, 20, ["GND", "/B", "GND_ISO", "/D"], pitch=1.5), "isolation"),
    (_part("T1", 20, 20, ["/A", "/B", "/C", "/D"], pitch=1.5), "isolation"),
])
def test_parts_that_want_no_plane_are_left_alone(judge, part, why):
    out = judge(part + _zone("In1.Cu", hole=(16, 16, 24, 24)))
    assert not _of(out, "power_loop_no_plane")
    assert why in out["ground"]["loops"][0]["exempt"]


def test_a_transformer_on_one_ground_is_judged(judge):
    out = judge(_part("T1", 20, 20, ["GND", "/B"])
                + _zone("In1.Cu", hole=(16, 16, 24, 24)))
    assert [v["refs"] for v in _of(out, "power_loop_no_plane")] == [["T1"]]


# A push-pull converter's transformer: the primary's centre tap is the supply, so
# only the secondary has a ground (iso-io's T1-T3).
PUSH_PULL = _part("T1", 20, 20, ["+5V", "/D1", "/S1", "GND_ISO"], pitch=1.5)
ISO = {"isolation": {"domains": {"D0": {"nets": ["+5V", "/D1"]},
                                 "D1": {"nets": ["GND_ISO", "/S1"]},
                                 "D2": {"nets": ["GND"]}},
                     "barriers": [{"name": "b", "between": ["D0", "D1"]}]}}


def _iso(**changes):
    return {"isolation": {**ISO["isolation"], **changes}}


def test_a_one_ground_transformer_across_a_declared_barrier_is_left_alone(judge):
    board = PUSH_PULL + _zone("In1.Cu", hole=(16, 16, 24, 24))
    out = judge(board, ISO)
    assert not _of(out, "power_loop_no_plane")
    assert "isolation" in out["ground"]["loops"][0]["exempt"]


@pytest.mark.parametrize("cons", [
    None,
    _iso(barriers=[]),
    _iso(barriers=[{"name": "b", "between": ["D0", "D2"]}]),
    _iso(domains={"D0": {"nets": ["+5V", "/*", "GND_ISO"]}, "D1": {"nets": ["GND"]}}),
    _iso(domains={"D0": {"nets": ["*"]}, "D1": {"nets": ["GND_ISO"]}}),
], ids=["no isolation", "no barrier", "another barrier", "one domain", "unreadable"])
def test_a_one_ground_transformer_no_barrier_crosses_is_judged(judge, cons):
    out = judge(PUSH_PULL + _zone("In1.Cu", hole=(16, 16, 24, 24)), cons)
    assert [v["refs"] for v in _of(out, "power_loop_no_plane")] == [["T1"]]


def test_an_inductor_is_judged_whatever_the_isolation_entry_says(judge):
    l9 = _part("L9", 20, 20, ["+5V", "GND_ISO"])
    out = judge(l9 + _zone("In1.Cu", hole=(16, 16, 24, 24)), ISO)
    assert [v["refs"] for v in _of(out, "power_loop_no_plane")] == [["L9"]]


def test_a_bead_and_a_chip_inductor_are_not_judged(judge):
    out = judge(_part("FB1", 20, 20, ["/A", "/B"], lib="t:L_0805")
                + _part("L2", 40, 20, ["/A", "/B"], half=(1, 0.5), pitch=1)
                + _zone("In1.Cu", 0, 0, 5, 5))
    assert out["ground"]["loops"] == []


def test_an_inductor_with_no_courtyard_is_named_not_passed(judge):
    out = judge(_part("L1", 20, 20, ["/A", "/B"], court=False) + _zone("In1.Cu"))
    assert any("L1: no courtyard" in why for why in out["not_judged"])


HOT = {"power": [{"net": "/SW", "current_a": 2,
                  "switch_node": {"hot_loop": ["C1", "U1"]}}]}
LOOP = (_part("U1", 20, 20, ["/SW", "GND"], half=(1, 1), pitch=2)
        + _part("C1", 20, 24, ["+12V", "GND"], half=(1, 1), pitch=2))


def test_a_hole_under_a_stated_hot_loop_is_an_error(judge):
    board = LOOP + _zone("In1.Cu", hole=(17, 18, 23, 26))
    (v,) = _of(judge(board, HOT), "power_loop_no_plane")
    assert v["net"] == "/SW" and v["refs"] == ["C1", "U1"]
    assert not _of(judge(board), "power_loop_no_plane")     # not stated
    assert not _of(judge(LOOP + _zone("In1.Cu"), HOT), "power_loop_no_plane")


def test_a_hot_loop_that_cannot_be_judged_says_so(judge):
    lost = {"power": [{"net": "/SW", "switch_node": {"hot_loop": ["C9", "U1"]}}]}
    out = judge(LOOP + _zone("In1.Cu"), lost)
    assert any("C9, not on the board" in why for why in out["not_judged"])
    both = (_part("U1", 20, 20, ["/SW", "GND"])
            + _part("C1", 20, 24, ["+12V", "GND"], side="B.Cu"))
    out = judge(both + _zone("In1.Cu"), HOT)
    assert any("both sides" in why for why in out["not_judged"])


# -------------------------------------------------------- plane_edge_near

FAST = {"high_speed": [{"net": "/CLK", "ref_plane": "GND", "t_rise_ns": 1.0}]}


def test_a_fast_net_along_its_planes_edge_is_a_warning(judge):
    out = judge(_track("/CLK", 10, 2, 50, 2) + _zone("In1.Cu"), FAST)
    (v,) = _of(out, "plane_edge_near")
    assert v["severity"] == "warning" and v["net"] == "/CLK"
    assert v["reference_layer"] == "In1.Cu"
    assert v["edge_run_mm"] == pytest.approx(40, abs=0.5)
    assert v["closest_mm"] == pytest.approx(2, abs=0.05)


def test_a_fast_net_inside_its_plane_is_silent(judge):
    out = judge(_track("/CLK", 10, 20, 50, 20) + _zone("In1.Cu"), FAST)
    assert not _of(out, "plane_edge_near")
    assert out["ground"]["plane_edges"][0]["edge_run_mm"] == 0


def test_a_hole_in_the_plane_is_not_its_edge(judge):
    board = _track("/CLK", 10, 20, 50, 20) + _zone("In1.Cu", hole=(20, 22, 40, 25))
    assert not _of(judge(board, FAST), "plane_edge_near")


def test_the_way_to_an_edge_connector_is_left_out(judge):
    board = (_part("J1", 30, 2, ["/CLK"], half=(1, 1))
             + _track("/CLK", 30, 2, 30, 20) + _zone("In1.Cu"))
    assert not _of(judge(board, FAST), "plane_edge_near")


def test_a_slow_net_along_the_edge_is_not_judged(judge):
    out = judge(_track("/LED", 10, 2, 50, 2) + _zone("In1.Cu"))
    assert out["ground"]["plane_edges"] == []


# ---------------------------------------------------- stitch_pitch_sparse

PLANES = _zone("In1.Cu") + _zone("B.Cu")
CLK = _track("/CLK", 10, 20, 50, 20)
GRID = "".join(_via(x, y) for x in range(5, W, 10) for y in range(5, H, 10))


def test_planes_with_one_via_are_too_sparse(judge):
    out = judge(CLK + PLANES + _via(5, 5), FAST)
    (v,) = _of(out, "stitch_pitch_sparse")
    assert v["severity"] == "warning" and v["net"] == "GND"
    assert v["layers"] == ["In1.Cu", "B.Cu"] and v["fastest_net"] == "/CLK"
    assert "from the nearest via" in v["msg"]


def test_planes_with_no_via_say_so(judge):
    (v,) = _of(judge(CLK + PLANES, FAST), "stitch_pitch_sparse")
    assert "no via between them" in v["msg"]


def test_a_grid_of_vias_is_silent(judge):
    out = judge(CLK + PLANES + GRID, FAST)
    assert not _of(out, "stitch_pitch_sparse")
    assert out["ground"]["stitching"][0]["far_mm2"] == 0


def test_a_faster_edge_needs_closer_vias(judge):
    quick = {"high_speed": [dict(FAST["high_speed"][0], t_rise_ns=0.2)]}
    assert _of(judge(CLK + PLANES + GRID, quick), "stitch_pitch_sparse")
    assert groundlegs.stitch_limit(0.2) < groundlegs.stitch_limit(1.0)


def test_a_ground_patch_between_two_planes_does_not_hide_them(judge):
    """In1 and B.Cu are a pair wherever In2 has no ground of its own."""
    patch = _zone("In2.Cu", 0, 0, 20, H)
    near = "".join(_via(x, y) for x in (5, 15) for y in (5, 15, 25, 35))
    out = judge(CLK + PLANES + patch + near, FAST)
    assert [v["layers"] for v in _of(out, "stitch_pitch_sparse")] == [["In1.Cu", "B.Cu"]]


def test_no_rise_time_is_reported_not_passed(judge):
    out = judge(_track("/RF", 10, 20, 50, 20) + PLANES,
                {"high_speed": [{"net": "/RF", "ref_plane": "GND"}]})
    assert not _of(out, "stitch_pitch_sparse")
    assert "no fast net has a stated or known rise time" in str(out["ground"]["stitching"])


def test_a_board_with_no_fast_net_needs_no_stitching(judge):
    out = judge(PLANES)
    assert out["ground"]["stitching"] == [] and not out["violations"]

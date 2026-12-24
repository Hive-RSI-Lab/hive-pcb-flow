"""keepout_gen: a placement keepout with "copper" becomes a KiCad rule area
(no tracks, vias or pours) - the ESP32 antenna keep-out lite-main
(hifi-receiver-2) drew with a board-local script."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest
from shapely.affinity import rotate
from shapely.geometry import Point, Polygon, box

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import check_mounting  # noqa: E402
import constraints_lint  # noqa: E402
import env  # noqa: E402
import geom  # noqa: E402
import keepout_gen  # noqa: E402
from checklib import CheckError  # noqa: E402

CU = ["F.Cu", "B.Cu"]


def test_plan_areas_from_copper_keepouts():
    cons = {"placement": {"keepouts": [
        {"rect": [7, 55, 0, 80], "reason": "ESP32 antenna", "copper": True},
        {"rect": [20, 20, 30, 30], "reason": "placement only"},
        {"poly": [[0, 0], [5, 0], [5, 5]], "side": "back", "name": "coil",
         "copper": {"tracks": True, "pours": False}},
    ]}}
    areas = keepout_gen.plan_areas(cons, CU)
    assert [a["name"] for a in areas] == ["aiee_keepout_ESP32_antenna",
                                          "aiee_keepout_coil"]
    ant, coil = areas
    assert ant["layers"] == CU and ant["rect"] == [0, 55, 7, 80]
    assert ant["tracks"] and ant["vias"] and ant["pours"]
    assert "pads" not in ant                      # pads stay allowed
    assert coil["layers"] == ["B.Cu"] and coil["poly"][2] == [5.0, 5.0]
    assert coil["tracks"] and not coil["vias"] and not coil["pours"]
    assert keepout_gen.plan_areas({}, CU) == []
    with pytest.raises(CheckError):
        keepout_gen.plan_areas({"placement": {"keepouts": [
            {"rect": [0, 0, 1, 1], "side": "top", "copper": True}]}}, CU)


def test_duplicate_names_are_made_unique():
    k = {"rect": [0, 0, 1, 1], "reason": "x", "copper": True}
    names = [a["name"] for a in keepout_gen.plan_areas(
        {"placement": {"keepouts": [k, dict(k)]}}, CU)]
    assert len(set(names)) == 2


def test_constraints_lint_knows_copper_keepouts(tmp_path):
    p = tmp_path / "constraints.json"
    p.write_text(json.dumps({"placement": {"keepouts": [
        {"rect": [0, 0, 1, 1], "copper": True, "name": "ant"},
        {"rect": [0, 0, 1, 1], "copper": {"tracks": True}}]},
        "power": [{"net": "VBUS", "current_a": 5, "plane_fed": True,
                   "tap_current_a": 0.5}]}))
    violations, _ = constraints_lint.lint_file(p)
    assert not violations, violations


@pytest.mark.smoke
def test_keepout_gen_draws_and_replaces(tmp_path):
    cli = env.find_kicad_cli()
    if cli is None or env.find_kicad_python(cli) is None:
        pytest.skip("KiCad not installed")
    src = REPO / "tests" / "golden" / "blinky2"
    pcbs = sorted(src.rglob("*.kicad_pcb"))
    if not pcbs:
        pytest.skip("no golden board")
    pcb = tmp_path / pcbs[0].name
    shutil.copy2(pcbs[0], pcb)
    (tmp_path / "constraints.json").write_text(json.dumps({"placement": {
        "keepouts": [{"rect": [1, 1, 4, 4], "reason": "ant",
                      "copper": True}]}}))
    for _ in range(2):                      # idempotent: replaced, not added
        payload, _ = keepout_gen.run(["--pcb", str(pcb)])
        assert payload["status"] == "pass"
    areas = [ra for ra in geom.BoardGeom.from_file(pcb).rule_areas
             if ra["name"].startswith("aiee_keepout")]
    assert [a["name"] for a in areas] == ["aiee_keepout_ant"]
    assert areas[0]["flags"].get("tracks") == "not_allowed"
    assert areas[0]["flags"].get("footprints") == "allowed"
    assert payload["facts"]["removed"] == 1


def test_layers_override_side_for_the_copper():
    cu4 = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
    cons = {"placement": {"keepouts": [
        {"rect": [0, 0, 10, 10], "side": "back", "name": "coupon",
         "layers": ["B.Cu", "In1.Cu"], "copper": True}]}}
    (a,) = keepout_gen.plan_areas(cons, cu4)
    assert a["layers"] == ["In1.Cu", "B.Cu"]     # board order
    with pytest.raises(CheckError):
        keepout_gen.plan_areas({"placement": {"keepouts": [
            {"rect": [0, 0, 1, 1], "layers": ["In3.Cu"], "copper": True}]}}, cu4)


# ------------------------------------------------ gold fingers

CU4 = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
# a 60 x 40 card with an 18 x 5 mm tab below it, and the tab's key slot
TAB = box(0, 0, 60, 40).union(box(20, 40, 38, 45)).difference(
    box(27.6, 41, 28.4, 45))


class _Pad:
    def __init__(self, poly):
        self.poly = poly
        c = poly.centroid
        self.center = (c.x, c.y)


def _fingers(angle=0.0):
    """Two short rows either side of the key, 1.3 mm short of the edge; the
    last finger is the short presence contact."""
    polys = [box(x - 0.35, 40.4 + (1 if x == 36 else 0), x + 0.35, 43.7)
             for x in (22, 23, 24, 25, 26, 30, 31, 32, 33, 34, 35, 36)]
    turn = [rotate(g, angle, origin=(0, 0)) for g in [TAB, *polys]]
    return turn[0], [_Pad(g) for g in turn[1:]]


@pytest.mark.parametrize("angle", [0, 90, 180, 270, 30])
def test_finger_strip_runs_from_the_fingers_to_the_card_edge(angle):
    board, pads = _fingers(angle)
    areas, rows = keepout_gen.plan_fingers(board, [("J1", pads)], CU4)
    assert [(a["name"], a["layers"], [k for k in keepout_gen.KEPT if a[k]])
            for a in areas] == [
        ("aiee_keepout__fingers_0_vias", ["F.Cu", "B.Cu"], ["vias"]),
        ("aiee_keepout__fingers_0_pours", ["F.Cu", "B.Cu"], ["pours"]),
        ("aiee_keepout__fingers_0_inner", ["In1.Cu", "In2.Cu"],
         ["tracks", "vias", "pours"])]
    vias, pours, inner = (Polygon(a["poly"]) for a in areas)

    def at(x, y):
        return rotate(Point(x, y), angle, origin=(0, 0))
    for strip in (vias, inner):
        assert strip.contains(at(22, 40.5)) and strip.contains(at(30, 44.9))
        assert not strip.contains(at(22, 40.3))      # the via row behind them
        assert not strip.contains(at(10, 42))        # past the tab
    assert not pours.contains(at(22, 40.8))          # a pour reaches a finger
    assert pours.contains(at(22, 41.0))
    assert rows == [{"ref": "J1", "pads": 12, "strip": areas[0]["poly"]}]


def test_two_layer_card_has_no_inner_area():
    board, pads = _fingers()
    areas, _ = keepout_gen.plan_fingers(board, [("J1", pads)], CU)
    assert [a["name"][-5:] for a in areas] == ["_vias", "pours"]


LAYERS = ('(layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal) '
          '(2 "B.Cu" signal) (5 "F.SilkS" user) (1 "F.Mask" user) '
          '(3 "B.Mask" user) (25 "Edge.Cuts" user))')


def _card(tmp_path, lib="Custom:Fingers", kind="connect", y=58.0, n=8,
          both=False):
    """A 100 x 60 board with n pads 3 mm long, centred at `y`."""
    pads = "".join(
        f' (pad "{s}{i}" {kind} rect (at {i} 0) (size 0.7 3) '
        f'(layers "{s}.Cu" "{s}.Mask") (net 1 "N1"))\n'
        for s in ("FB" if both else "F") for i in range(n))
    pcb = tmp_path / "card.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20241229) (generator "pcbnew")\n'
        f'(general (thickness 1.6)) (paper "A4")\n{LAYERS}\n(setup)\n'
        '(net 0 "") (net 1 "N1")\n'
        '(gr_rect (start 0 0) (end 100 60) (stroke (width 0.1) (type solid)) '
        '(fill no) (layer "Edge.Cuts"))\n'
        f'(footprint "{lib}" (layer "F.Cu") (at 40 {y})\n'
        ' (property "Reference" "J1" (at 0 -3 0) (layer "F.SilkS"))\n'
        + pads + "))\n", encoding="utf-8")
    return pcb


def _sets(pcb):
    return [(ref, len(pads)) for ref, pads in check_mounting.edge_finger_sets(
        geom.BoardGeom.from_file(pcb))]


@pytest.mark.parametrize("card, sets", [
    ({}, [("J1", 8)]),
    ({"both": True}, [("J1", 16)]),
    ({"kind": "smd", "both": True}, [("J1", 16)]),
    # a PCIe library footprint's fingers stop 1.3 mm short, for the bevel
    ({"lib": "Connector_PCBEdge:BUS_PCIexpress_x1", "y": 57.2}, [("J1", 8)]),
    # not fingers: a module soldered at the edge, a socket under an edge
    # card's name, pads in the middle of the board, a pair of test pads
    ({"kind": "smd"}, []),
    ({"lib": "Lib:M.2_Key_M_Socket", "kind": "smd"}, []),
    ({"lib": "Connector_PCBEdge:BUS_PCIexpress_x1", "y": 30}, []),
    ({"n": 2}, []),
])
def test_edge_finger_sets(tmp_path, card, sets):
    assert _sets(_card(tmp_path, **card)) == sets


def test_constraints_lint_knows_the_finger_strip(tmp_path):
    p = tmp_path / "constraints.json"
    p.write_text(json.dumps({"placement": {"finger_strip": False}}))
    assert not constraints_lint.lint_file(p)[0]
    p.write_text(json.dumps({"placement": {"finger_strip": "no"}}))
    assert constraints_lint.lint_file(p)[0]


@pytest.mark.smoke
def test_finger_strip_is_drawn_unasked_and_can_be_left_out(tmp_path):
    cli = env.find_kicad_cli()
    if cli is None or env.find_kicad_python(cli) is None:
        pytest.skip("KiCad not installed")
    pcb = _card(tmp_path)

    def drawn():
        return sorted(ra["name"][len(keepout_gen.FINGERS):]
                      for ra in geom.BoardGeom.from_file(pcb).rule_areas)
    for _ in range(2):                          # replaced, not added
        payload, _ = keepout_gen.run(["--pcb", str(pcb)])
        assert drawn() == ["_0_inner", "_0_pours", "_0_vias"]
    (row,) = payload["facts"]["edge_fingers"]
    assert row["ref"] == "J1" and row["inside"] == {"tracks": 0, "vias": 0}
    (tmp_path / "constraints.json").write_text(
        json.dumps({"placement": {"finger_strip": False}}))
    keepout_gen.run(["--pcb", str(pcb)])
    assert drawn() == []

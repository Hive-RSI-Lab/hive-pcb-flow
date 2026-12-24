"""check_current's planned planes (#1623, scripts/lib/plane_region.py): each
finding with its fault, and the correct boards that must stay quiet."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "scripts" / "lib")]

import check_current  # noqa: E402
import geom  # noqa: E402
import plane_region  # noqa: E402

FULL = (0.5, 0.5, 39.5, 19.5)
LEFT = (0.5, 0.5, 10.5, 19.5)


def _pts(r):
    x1, y1, x2, y2 = r
    return (f"(pts (xy {x1} {y1}) (xy {x2} {y1}) (xy {x2} {y2}) "
            f"(xy {x1} {y2}))")


def zone(net, rect, fill=None, layer="F.Cu"):
    """A zone drawn over `rect`, filled over the rectangles in `fill`."""
    fills = "".join(f'\n    (filled_polygon (layer "{layer}") {_pts(f)})'
                    for f in ([rect] if fill is None else fill))
    return (f'  (zone (net "{net}") (layer "{layer}")\n'
            f'    (connect_pads (clearance 0.2)) (min_thickness 0.25)\n'
            f'    (polygon {_pts(rect)}){fills})\n')


def via(x, y, net):
    return (f'  (via (at {x} {y}) (size 0.6) (drill 0.3) '
            f'(layers "F.Cu" "B.Cu") (net "{net}"))\n')


def track(net, x1, y1, x2, y2, w=0.3):
    return (f'  (segment (start {x1} {y1}) (end {x2} {y2}) (width {w}) '
            f'(layer "F.Cu") (net "{net}"))\n')


def keepout(rect):
    return ('  (zone (net 0) (net_name "") (layers "F.Cu") (hatch edge 0.5)\n'
            '    (connect_pads (clearance 0)) (min_thickness 0.25)\n'
            '    (keepout (tracks allowed) (vias allowed) (pads allowed)\n'
            '      (copperpour not_allowed) (footprints allowed))\n'
            f'    (polygon {_pts(rect)}))\n')


OUTLINE = ('  (gr_rect (start 0 0) (end 40 20) (stroke (width 0.1)) (fill no)\n'
           '    (layer "Edge.Cuts"))\n')


def board(tmp_path, body, outline=OUTLINE):
    p = tmp_path / "b.kicad_pcb"
    p.write_text(f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
{outline}{body})
""", encoding="utf-8")
    return p


def judge(tmp_path, body, *planes, outline=OUTLINE):
    bg = geom.load_board(board(tmp_path, body, outline))
    return plane_region.judge("check_current", bg, {"planes": [
        {"net": n, "layer": "F.Cu", "region": list(r) if r else None}
        for n, r in planes]})


def kinds(result):
    return [(v["severity"], v["kind"], v["net"]) for v in result[0]]


GND = via(30, 10, "GND")
VIN = via(5, 10, "VIN")


# ---- the region against the outline ----------------------------------------

@pytest.mark.parametrize("region, want", [
    ((100, 100, 110, 119), "error"),        # another origin
    ((-9.5, 1, 0.4, 19), "error"),          # 96 % off
    ((-6, 1, 4, 19), "warning"),            # 60 % off
    ((30, 1, 42, 19), "warning"),           # 17 % off, 2 mm past the edge
    ((30, 1, 40.8, 19), None),              # hand-drawn to just past the edge
    ((-5, -5, 45, 25), None),               # a full pour drawn oversize
])
def test_region_against_the_outline(tmp_path, region, want):
    x1, y1, x2, y2 = region
    on = (max(x1, 0.5), max(y1, 0.5), min(x2, 39.5), min(y2, 19.5))
    body = zone("VIN", on) if on[2] > on[0] and on[3] > on[1] else VIN
    got = [k for k in kinds(judge(tmp_path, body, ("VIN", region)))
           if k[1] == "plane_region_off_board"]
    assert got == ([(want, "plane_region_off_board", "VIN")] if want else [])


def test_a_region_off_the_board_is_reported_once(tmp_path):
    """Nothing of it can be poured: no second finding for the missing pour."""
    got = kinds(judge(tmp_path, VIN, ("VIN", (100, 100, 110, 119))))
    assert got == [("error", "plane_region_off_board", "VIN")]


# ---- the pour is missing ---------------------------------------------------

def test_missing_pour_with_a_via_to_feed_is_an_error(tmp_path):
    vs, _, _ = r = judge(tmp_path, GND + VIN + zone("GND", FULL),
                         ("GND", FULL), ("VIN", LEFT))
    assert kinds(r) == [("error", "plane_not_poured", "VIN")]
    assert vs[0]["others"] == ["GND"] and vs[0]["region"] == list(LEFT)


def test_missing_whole_board_plane_is_an_error(tmp_path):
    """No region = the whole board; no pour of the net on the layer at all."""
    assert kinds(judge(tmp_path, GND, ("GND", None))) == [
        ("error", "plane_not_poured", "GND")]


def test_an_unfilled_zone_is_not_poured(tmp_path):
    assert kinds(judge(tmp_path, GND + zone("GND", FULL, fill=[]),
                       ("GND", None))) == [
        ("error", "plane_not_poured", "GND")]


def test_a_stale_rectangle_with_nothing_to_feed_is_a_warning(tmp_path):
    """The net is poured elsewhere and has no copper here (PCB-0022-A VIN)."""
    body = zone("VIN", LEFT) + VIN + zone("OUT", (20.5, 0.5, 39.5, 19.5))
    assert kinds(judge(tmp_path, body, ("VIN", LEFT),
                       ("VIN", (25, 5, 35, 15)))) == [
        ("warning", "plane_not_poured", "VIN")]


# ---- the pour stops short --------------------------------------------------

def test_a_pour_not_regrown_after_a_resize(tmp_path):
    vs, facts, _ = r = judge(
        tmp_path, zone("GND", (0.5, 0.5, 20, 19.5)) + via(10, 10, "GND"),
        ("GND", None))
    assert kinds(r) == [("warning", "plane_pour_short", "GND")]
    assert vs[0]["outline_cover"] == pytest.approx(0.5, abs=0.01)
    assert vs[0]["bare_box"][0] == pytest.approx(20, abs=0.1)
    assert facts[0]["outline_cover"] == vs[0]["outline_cover"]


def test_a_drawn_zone_whose_fill_is_mostly_gone(tmp_path):
    r = judge(tmp_path, zone("GND", FULL, fill=[(0.5, 0.5, 15, 19.5)])
              + via(10, 10, "GND"), ("GND", None))
    assert kinds(r) == [("warning", "plane_pour_short", "GND")]
    assert r[0][0]["outline_cover"] == 1.0 and r[0][0]["fill_cover"] < 0.6


def test_a_half_poured_island_in_a_bigger_plane(tmp_path):
    """The ground plane holds the rest of the island: that must not excuse it."""
    body = (zone("GND", FULL, fill=[(10.7, 0.5, 39.5, 19.5),
                                    (0.5, 8.2, 10.5, 19.5)]) + GND
            + zone("VIN", (0.5, 0.5, 10.5, 8)) + via(5, 4, "VIN"))
    assert kinds(judge(tmp_path, body, ("GND", None), ("VIN", LEFT))) == [
        ("warning", "plane_pour_short", "VIN")]


# ---- correct boards stay quiet ---------------------------------------------

def test_a_plane_around_its_islands(tmp_path):
    """GND poured round a planned VIN island and an unplanned OUT one."""
    body = (zone("VIN", LEFT) + VIN + zone("OUT", (30, 0.5, 39.5, 19.5))
            + zone("GND", FULL, fill=[(10.7, 0.5, 29.8, 19.5)])
            + via(20, 10, "GND"))
    r = judge(tmp_path, body, ("GND", None), ("VIN", LEFT))
    assert kinds(r) == [] and len(r[1]) == 2


def test_an_island_kicad_removes_is_not_missing(tmp_path):
    """A track cuts off the right half, which holds no GND item."""
    body = (zone("GND", FULL, fill=[(0.5, 0.5, 19.5, 19.5)])
            + via(5, 10, "GND") + track("SIG", 20, 0, 20, 20))
    assert kinds(judge(tmp_path, body, ("GND", None))) == []
    # the same half with a GND via in it should have been poured
    r = judge(tmp_path, body + GND, ("GND", None))
    assert kinds(r) == [("warning", "plane_pour_short", "GND")]


def test_a_no_pour_area_is_not_missing(tmp_path):
    body = (zone("GND", (0.5, 0.5, 19.8, 19.5)) + via(5, 10, "GND")
            + via(30, 10, "GND"))
    assert kinds(judge(tmp_path, body, ("GND", None))) != []
    assert kinds(judge(tmp_path, body + keepout((20, 0, 40, 20)),
                       ("GND", None))) == []


def test_two_entries_of_one_net_poured_as_one_zone(tmp_path):
    body = zone("VIN", (0.5, 0.5, 20, 19.5)) + VIN + via(15, 10, "VIN")
    assert kinds(judge(tmp_path, body, ("VIN", LEFT),
                       ("VIN", (10, 0.5, 20, 19.5)))) == []


# ---- what it leaves out, and the hook --------------------------------------

def test_what_cannot_be_compared_is_said(tmp_path):
    bg = geom.load_board(board(tmp_path, GND + zone("GND", FULL)))
    vs, facts, skipped = plane_region.judge("check_current", bg, {"planes": [
        {"net": "NOPE", "layer": "F.Cu"},
        {"net": "GND", "layer": "In1.Cu"},
        {"net": "GND", "layer": "F.Cu", "region": [5, 5, 1, 1]}]})
    assert vs == [] and facts == []
    assert [s.split(":")[0] for s in skipped] == [
        "planes[0]", "planes[1]", "planes[2]"]
    assert plane_region.judge("check_current", bg, {}) == ([], [], [])


def test_no_outline_is_not_judged(tmp_path):
    vs, facts, skipped = judge(tmp_path, GND, ("GND", None), outline="")
    assert vs == [] and facts == [] and len(skipped) == 1


def test_check_current_reports_it_without_power_entries(tmp_path):
    """A board with planes and no power budget is still judged."""
    pcb = board(tmp_path, GND)
    cons = tmp_path / "constraints.json"
    cons.write_text(json.dumps({"planes": [
        {"net": "GND", "layer": "F.Cu", "region": None}]}), encoding="utf-8")
    rep, _ = check_current.run(["--pcb", str(pcb), "--constraints", str(cons)])
    assert [v["kind"] for v in rep["violations"]] == ["plane_not_poured"]
    assert "nothing_to_judge" not in rep and rep["planned_planes"]

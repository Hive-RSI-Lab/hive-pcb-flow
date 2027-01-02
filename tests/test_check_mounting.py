"""check_mounting: a big board with no mounting hole (#1088), an outline over
its cap, declared holes the board lacks and copper under a screw's washer
(#1593). Known answers on small planted-fault boards: each fault and its quiet
twins."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import check_mounting  # noqa: E402
import checklib  # noqa: E402
import constraints_lint  # noqa: E402

LAYERS = """(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (13 "F.Paste" user)
 (15 "B.Paste" user) (5 "F.SilkS" user) (7 "B.SilkS" user)
 (1 "F.Mask" user) (3 "B.Mask" user) (25 "Edge.Cuts" user))"""


def _board(tmp_path, w, h, *items, extra_edge="", name="b") -> Path:
    pcb = tmp_path / f"{name}.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20241229) (generator "pcbnew")\n'
        f'(general (thickness 1.6)) (paper "A4")\n{LAYERS}\n(setup)\n'
        '(net 0 "") (net 1 "N1") (net 2 "GND")\n'
        f'(gr_rect (start 0 0) (end {w} {h}) (stroke (width 0.1) '
        '(type solid)) (fill no) (layer "Edge.Cuts"))\n' + extra_edge
        + "".join(items) + ")\n", encoding="utf-8")
    return pcb


def _hole(x, y, ref="H1", lib="MountingHole:MountingHole_3.2mm_M3",
          drill=3.2, extra_pad="") -> str:
    return (f'(footprint "{lib}" (layer "F.Cu") (at {x} {y})\n'
            f' (property "Reference" "{ref}" (at 0 -3 0) (layer "F.SilkS"))\n'
            f' (pad "" np_thru_hole circle (at 0 0) (size {drill} {drill}) '
            f'(drill {drill}) (layers "*.Cu" "*.Mask")){extra_pad})\n')


def _part(x, y, ref="R1") -> str:
    return (f'(footprint "Resistor_SMD:R_0603_1608Metric" (layer "F.Cu") '
            f'(at {x} {y})\n (property "Reference" "{ref}" (at 0 -1.5 0) '
            '(layer "F.SilkS"))\n'
            ' (pad "1" smd rect (at -0.775 0) (size 0.8 0.95) '
            '(layers "F.Cu" "F.Paste" "F.Mask") (net "N1"))\n'
            ' (pad "2" smd rect (at 0.775 0) (size 0.8 0.95) '
            '(layers "F.Cu" "F.Paste" "F.Mask") (net "GND")))\n')


def _check(pcb, cons=None):
    vios, seen = check_mounting.check(pcb, cons)
    return [v["kind"] for v in vios], seen


def test_big_board_with_no_hole_warns(tmp_path):
    kinds, seen = _check(_board(tmp_path, 100, 60, _part(50, 30)))
    assert kinds == ["no_mounting_holes"] and seen["judged"]


def test_long_thin_board_is_judged_by_its_side(tmp_path):
    assert _check(_board(tmp_path, 90, 20, _part(50, 10)))[0] \
        == ["no_mounting_holes"]


def test_small_board_is_not_judged(tmp_path):
    kinds, seen = _check(_board(tmp_path, 45, 40, _part(20, 20)))
    assert kinds == [] and not seen["judged"]


def test_mounting_hole_footprints_pass(tmp_path):
    # the quiet twin of the planted fault: the same board with M3 holes
    pcb = _board(tmp_path, 100, 60, _part(50, 30), _hole(4, 4),
                 _hole(96, 56, ref="H2"))
    kinds, seen = _check(pcb)
    assert kinds == [] and len(seen["mounting_holes"]) == 2


def test_lone_unnamed_hole_and_edge_cuts_window_pass(tmp_path):
    lone = _board(tmp_path, 100, 60, _part(50, 30),
                  _hole(5, 5, ref="X9", lib="Misc:Hole"), name="l")
    win = _board(tmp_path, 100, 60, _part(50, 30), name="w", extra_edge=(
        '(gr_circle (center 5 5) (end 6.6 5) (stroke (width 0.1) '
        '(type solid)) (fill no) (layer "Edge.Cuts"))\n'))
    assert _check(lone)[0] == []
    kinds, seen = _check(win)
    assert kinds == [] and seen["mounting_holes"][0]["how"] == "Edge.Cuts window"


def test_a_part_with_its_own_screw_holes_is_not_a_mount(tmp_path):
    # a D-sub's "MountingHoles" pegs sit with its signal pins
    dsub = ('(footprint "Connector_Dsub:DSUB-9_Female_Horizontal_'
            'P2.77x2.84mm_EdgePinOffset7.70mm_Housed_MountingHolesOffset9.12mm" '
            '(layer "F.Cu") (at 50 30)\n (property "Reference" "J1" (at 0 -3 0) '
            '(layer "F.SilkS"))\n'
            ' (pad "0" thru_hole circle (at -12.5 0) (size 4 4) (drill 3.2) '
            '(layers "*.Cu" "*.Mask") (net "GND"))\n'
            ' (pad "1" thru_hole circle (at 0 0) (size 1.6 1.6) (drill 1) '
            '(layers "*.Cu" "*.Mask") (net "N1")))\n')
    assert _check(_board(tmp_path, 100, 60, dsub))[0] == ["no_mounting_holes"]


def test_declared_mounting_passes_and_bad_declaration_errors(tmp_path):
    pcb = _board(tmp_path, 100, 60, _part(50, 30))
    ok = {"mechanical": {"mounting": {"by": "rail", "why": "slides into "
                                      "the case's side tabs"}}}
    kinds, seen = _check(pcb, ok)
    assert kinds == [] and seen["mounts_by"]["by"] == "rail"
    with pytest.raises(checklib.CheckError):
        _check(pcb, {"mechanical": {"mounting": {"by": "glue"}}})


def test_edge_card_fingers_pass(tmp_path):
    fingers = "".join(
        f' (pad "{n}" connect rect (at {n * 1.0} 0) (size 0.7 3) '
        f'(layers "F.Cu" "F.Mask") (net "N1"))\n' for n in range(8))
    card = ('(footprint "Custom:Card_Fingers" (layer "F.Cu") (at 40 58)\n'
            ' (property "Reference" "J1" (at 0 -3 0) (layer "F.SilkS"))\n'
            + fingers + ")\n")
    kinds, seen = _check(_board(tmp_path, 100, 60, card))
    assert kinds == [] and seen["mounts_by"]["by"] == "edge_card"


def _tabbed(tmp_path, top, bottom, w=86.0, h=53.0, depth=1.0, name="t"):
    """A w x h board whose long edges sit back by `depth` except at the
    tabs: `top`/`bottom` are (x0, x1) runs that reach the outline's edge."""
    def edge(y_out, y_in, tabs, rev):
        pts = [(0.0, y_in)]
        for x0, x1 in tabs:
            pts += [(x0, y_in), (x0, y_out), (x1, y_out), (x1, y_in)]
        pts.append((w, y_in))
        return pts[::-1] if rev else pts
    pts = edge(0.0, depth, top, False) + edge(h, h - depth, bottom, True)
    segs = "".join(
        f'(gr_line (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) '
        '(stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))\n'
        for a, b in zip(pts, pts[1:] + pts[:1]))
    pcb = tmp_path / f"{name}.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20241229) (generator "pcbnew")\n'
        f'(general (thickness 1.6)) (paper "A4")\n{LAYERS}\n(setup)\n'
        '(net 0 "") (net 1 "N1") (net 2 "GND")\n' + segs
        + _part(40, 26) + ")\n", encoding="utf-8")
    return pcb


CORNER_TABS = [(2.0, 6.0), (80.0, 84.0)]   # icE1usb's: 4 x 1 mm at each end


def test_mirrored_edge_tabs_mount_by_rail(tmp_path):
    kinds, seen = _check(_tabbed(tmp_path, CORNER_TABS, CORNER_TABS))
    assert kinds == []
    assert seen["mounts_by"]["by"] == "rail" and seen["mounts_by"]["tabs"] == 4


@pytest.mark.parametrize("top,bottom,depth", [
    (CORNER_TABS, [], 1.0),                        # tabs on one edge only
    (CORNER_TABS, [(5.0, 9.0), (77.0, 81.0)], 1.0),  # not mirrored
    ([(2.0, 6.0)], [(2.0, 6.0)], 1.0),             # one tab per edge
    ([(2.0, 30.0), (56.0, 84.0)],) * 2 + (1.0,),   # wide feet, not tabs
    (CORNER_TABS, CORNER_TABS, 5.0),               # 5 mm deep: lugs, not tabs
])
def test_tabs_that_are_not_a_rail_still_warn(tmp_path, top, bottom, depth):
    # the quiet twins: the rail board with one thing about its tabs changed
    assert _check(_tabbed(tmp_path, top, bottom, depth=depth))[0] \
        == ["no_mounting_holes"]


def test_mounts_by_list_matches_the_lint():
    assert tuple(constraints_lint.MOUNTS_BY) == check_mounting.MOUNTS_BY
    assert tuple(constraints_lint.HOLE_ORIGINS) == check_mounting.ORIGINS


# ------------------------------------------------ the case it goes in (#1593)

def _mech(**fields) -> dict:
    return {"mechanical": fields}


def _track(x1, y1, x2, y2, net="N1", layer="F.Cu", width=0.2) -> str:
    return (f'(segment (start {x1} {y1}) (end {x2} {y2}) (width {width}) '
            f'(layer "{layer}") (net "{net}"))\n')


def _found(pcb, cons=None) -> list[dict]:
    return check_mounting.check(pcb, cons)[0]


def test_outline_over_its_cap_warns(tmp_path):
    pcb = _board(tmp_path, 40, 30)
    (v,) = _found(pcb, _mech(outline_max_mm=[38, 32]))
    assert v["kind"] == "outline_over_cap" and v["severity"] == "warning"
    assert v["outline_mm"] == [40, 30] and v["over_mm"] == 2


@pytest.mark.parametrize("cap", [
    [40, 30], [30, 40],     # exactly it, and turned a quarter
    [39.95, 30],            # over by less than the tolerance
    [100, 100], None,       # roomy, and not declared
])
def test_outline_within_its_cap_is_quiet(tmp_path, cap):
    kinds, seen = _check(_board(tmp_path, 40, 30), _mech(outline_max_mm=cap))
    assert kinds == [] and seen["outline_max_mm"] == cap


def test_a_short_side_over_is_not_hidden_by_a_roomy_long_one(tmp_path):
    assert _check(_board(tmp_path, 40, 30), _mech(outline_max_mm=[60, 25]))[0] \
        == ["outline_over_cap"]


H4 = {"x": 4, "y": 5, "drill_mm": 3.2}
H36 = {"x": 36, "y": 25, "drill_mm": 3.2}


def test_a_declared_hole_the_board_lacks_errors(tmp_path):
    # H2 sits 1 mm off its boss; H1 is right and stays unnamed
    pcb = _board(tmp_path, 40, 30, _hole(4, 5), _hole(35, 25, ref="H2"))
    (v,) = _found(pcb, _mech(mounting_holes={"holes": [H4, H36]}))
    assert v["kind"] == "mounting_pattern_mismatch"
    assert v["severity"] == "error" and v["refs"] == ["H2"]
    assert (v["declared"]["x"], v["declared"]["y"]) == (36, 25)
    assert "1.00 mm away" in v["msg"]


def test_a_declared_hole_of_the_wrong_drill_errors(tmp_path):
    pcb = _board(tmp_path, 40, 30, _hole(
        4, 5, lib="MountingHole:MountingHole_2.7mm_M2.5", drill=2.7))
    assert _check(pcb, _mech(mounting_holes={"holes": [H4]}))[0] \
        == ["mounting_pattern_mismatch"]


def test_declared_holes_on_a_board_with_none_error_once_each(tmp_path):
    vios = _found(_board(tmp_path, 40, 30),
                  _mech(mounting_holes={"holes": [H4, H36]}))
    assert [v["kind"] for v in vios] == ["mounting_pattern_mismatch"] * 2
    assert all("no round hole" in v["msg"] for v in vios)


def test_a_matching_pattern_is_quiet(tmp_path):
    # 0.1 mm off is within tolerance, and an extra hole is fine
    pcb = _board(tmp_path, 40, 30, _hole(4.1, 5), _hole(36, 25, ref="H2"),
                 _hole(20, 15, ref="H3"))
    for origin in ({}, {"origin": "top_left"}, {"origin": "file"}):
        pat = {"holes": [H4, H36], **origin}
        assert _check(pcb, _mech(mounting_holes=pat))[0] == []


def test_a_pattern_measured_from_the_bottom(tmp_path):
    pcb = _board(tmp_path, 40, 30, _hole(4, 25), _hole(30, 5, ref="H2"))
    holes = [{"x": 4, "y": 5, "drill_mm": 3.2},
             {"x": 30, "y": 25, "drill_mm": 3.2}]
    up = _mech(mounting_holes={"origin": "bottom_left", "holes": holes})
    assert _check(pcb, up)[0] == []
    # read as y down, both miss, and the message says why
    vios = _found(pcb, _mech(mounting_holes={"holes": holes}))
    assert len(vios) == 2
    assert all("fits with origin bottom_left" in v["msg"] for v in vios)


def test_a_parts_own_screw_hole_fills_the_pattern(tmp_path):
    jack = ('(footprint "Connector:Jack" (layer "F.Cu") (at 4 5)\n'
            ' (property "Reference" "J1" (at 0 -3 0) (layer "F.SilkS"))\n'
            ' (pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2) '
            '(layers "*.Cu" "*.Mask"))\n'
            ' (pad "1" thru_hole circle (at 6 0) (size 1.6 1.6) (drill 1) '
            '(layers "*.Cu" "*.Mask") (net "N1")))\n')
    assert _check(_board(tmp_path, 40, 30, jack),
                  _mech(mounting_holes={"holes": [H4]}))[0] == []


BAD = [
    {"outline_max_mm": 50}, {"outline_max_mm": [50]},
    {"outline_max_mm": [50, 0]}, {"outline_max_mm": [50, "40"]},
    {"outline_max_mm": [True, 40]},
    {"mounting_holes": [H4]}, {"mounting_holes": {"holes": []}},
    {"mounting_holes": {"holes": [{"x": 4, "y": 5}]}},
    {"mounting_holes": {"holes": [{**H4, "drill_mm": 0}]}},
    {"mounting_holes": {"holes": [H4], "origin": "centre"}},
]


@pytest.mark.parametrize("fields", BAD)
def test_the_check_and_the_lint_refuse_the_same_declarations(tmp_path, fields):
    with pytest.raises(checklib.CheckError):
        _found(_board(tmp_path, 40, 30), _mech(**fields))
    assert _lint_errors(tmp_path, _mech(**fields)) == ["bad_type"]


def test_the_lint_takes_what_the_check_takes(tmp_path):
    good = _mech(outline_max_mm=[50, 40.5],
                 floating_holes={"refs": ["H1"], "why": "nylon screw"},
                 mounting_holes={"origin": "file", "holes": [H4]})
    assert _lint_errors(tmp_path, good) == []


def _lint_errors(tmp_path, doc) -> list[str]:
    p = tmp_path / "constraints.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    return [v["kind"] for v in constraints_lint.lint_file(p)[0]
            if v["severity"] == "error"]


def test_copper_under_a_washer_warns(tmp_path):
    # its edge 2.4 mm from the centre: clear of the 1.6 mm drill radius,
    # inside the 3.2 mm washer
    pcb = _board(tmp_path, 40, 30, _hole(10, 10), _track(12.5, 5, 12.5, 15))
    (v,) = _found(pcb)
    assert v["kind"] == "copper_under_washer" and v["severity"] == "warning"
    assert v["net"] == "N1" and v["layer"] == "F.Cu" and v["refs"] == ["H1"]
    assert v["centre_gap_mm"] == pytest.approx(2.4, abs=0.01)


def test_copper_under_a_washer_on_the_back_warns(tmp_path):
    pcb = _board(tmp_path, 40, 30, _hole(10, 10),
                 _track(12.5, 5, 12.5, 15, layer="B.Cu"))
    (v,) = _found(pcb)
    assert v["kind"] == "copper_under_washer" and v["layer"] == "B.Cu"


def test_copper_that_a_washer_may_touch_is_quiet(tmp_path):
    ring = (' (pad "1" thru_hole circle (at 0 0) (size 5 5) (drill 3.2) '
            '(layers "*.Cu" "*.Mask") (net "N1"))')
    for name, items in {
        "ground": (_hole(10, 10), _track(12.5, 5, 12.5, 15, net="GND")),
        "own": (_hole(10, 10, extra_pad=ring), _track(10, 10, 30, 10)),
        "clear": (_hole(10, 10), _track(13.7, 5, 13.7, 15)),
        "part": (_hole(10, 10), _part(16, 10)),
    }.items():
        assert _check(_board(tmp_path, 40, 30, *items, name=name))[0] == [], \
            name


def test_the_screw_sets_the_washer(tmp_path):
    # the track's edge is 3.3 mm from the centre: outside one drill diameter,
    # under an M3 washer (7 mm wide, ISO 7089)
    track = _track(13.4, 5, 13.4, 15)
    (v,) = _found(_board(tmp_path, 40, 30, _hole(10, 10), track))
    assert v["kind"] == "copper_under_washer"
    assert v["washer_radius_mm"] == 3.5 and "M3 washer" in v["radius_from"]
    plain = _board(tmp_path, 40, 30, _hole(10, 10, lib="x:hole"), track)
    assert _check(plain)[0] == []        # nobody says which screw
    assert _check(plain, _mech(screws=[{"size": "M3", "refs": ["H1"]}]))[0] \
        == ["copper_under_washer"]
    brief = tmp_path / "requirements.md"
    brief.write_text("One M3 mounting hole (H1).\n")
    (v,) = check_mounting.check(plain, None, None, brief)[0]
    assert v["kind"] == "copper_under_washer"


def _terminal(kind="np_thru_hole", size=2.4, net="", layers='"*.Cu" "*.Mask"',
              ref="J3", other='(net "N1")') -> str:
    pad = '(pad "{}" {} circle (at {} 0) (size {} {}) (drill 1.35) (layers {}) {})'
    return (f'(footprint "x:Terminal" (layer "F.Cu") (at 20 15)\n'
            f' (property "Reference" "{ref}" (at 0 -3 0) (layer "F.SilkS"))\n '
            + pad.format("", kind, 0, size, size, layers, net) + "\n "
            + pad.format("2", "thru_hole", 5, 2.4, 2.4, '"*.Cu" "*.Mask"', other)
            + ")\n")


def test_a_pin_hole_with_no_plating_is_an_error(tmp_path):
    (v,) = _found(_board(tmp_path, 40, 30, _terminal()))
    assert v["kind"] == "pin_hole_not_plated" and v["severity"] == "error"
    assert v["refs"] == ["J3"] and v["pos"] == [20.0, 15.0]


@pytest.mark.parametrize("fields", [
    {"size": 1.35},                          # a locating peg: no copper ring
    {"kind": "thru_hole", "net": '(net "N1")'},
    {"layers": '"B.Cu" "B.Mask"'},           # a one-sided board's pad
    {"other": ""},                           # a part wired to nothing
])
def test_a_hole_that_needs_no_plating_is_quiet(tmp_path, fields):
    kinds, _ = _check(_board(tmp_path, 40, 30, _terminal(**fields)))
    assert "pin_hole_not_plated" not in kinds


def test_a_keepout_rect_sets_the_washer(tmp_path):
    pcb = _board(tmp_path, 40, 30, _hole(10, 10), _track(13.7, 5, 13.7, 15))

    def kinds(rect, **words):
        return _check(pcb, {"placement": {"keepouts": [
            {"rect": rect, **words}]}})[0]
    assert _check(pcb)[0] == []                             # 3.6 mm away
    assert kinds([6, 6, 14, 14]) == ["copper_under_washer"]  # centred, r 4
    # named, in a frame of its own
    assert kinds([106, 106, 114, 114], name="H1 screw head") \
        == ["copper_under_washer"]
    assert kinds([106, 106, 114, 114], name="H12 screw head") == []
    assert kinds([0, 0, 20, 20]) == []   # centred on it, but a heatsink's


def test_a_filled_zone_under_a_washer_warns_an_unfilled_one_is_listed(tmp_path):
    def zone(fill):
        poly = "(pts (xy 11 5) (xy 30 5) (xy 30 15) (xy 11 15))"
        return (f'(zone (net 1) (net_name "N1") (layer "F.Cu") (hatch edge 0.5)'
                f' (connect_pads (clearance 0.2)) (min_thickness 0.2)'
                f' (fill yes) (polygon {poly})'
                + (f' (filled_polygon (layer "F.Cu") {poly})' if fill else "")
                + ")\n")
    full = _board(tmp_path, 40, 30, _hole(10, 10), zone(True), name="f")
    bare = _board(tmp_path, 40, 30, _hole(10, 10), zone(False), name="u")
    assert _check(full)[0] == ["copper_under_washer"]
    kinds, seen = _check(bare)
    assert kinds == [] and "N1" in json.dumps(seen["unfilled"])


def test_cli_contract(tmp_path):
    pcb = _board(tmp_path, 100, 60, _part(50, 30))
    out = tmp_path / "r.json"
    assert check_mounting.main(["--pcb", str(pcb), "--out", str(out)]) == 1
    rep = json.loads(out.read_text())
    assert rep["script"] == "check_mounting" and rep["status"] == "violations"


# ------------------------------------------------ mlcc_flex_zone (#1644)

def _cap(x, y, ref="C1", lib="Capacitor_SMD:C_1206_3216Metric", rot=0,
         value="10uF", span=1.475, props="") -> str:
    pads = "".join(
        f' (pad "{n}" smd rect (at {s * span} 0 {rot}) (size 1.15 1.8) '
        f'(layers "F.Cu" "F.Paste" "F.Mask") (net "{net}"))\n'
        for n, s, net in (("1", -1, "N1"), ("2", 1, "GND")))
    return (f'(footprint "{lib}" (layer "F.Cu") (at {x} {y} {rot})\n'
            f' (property "Reference" "{ref}" (at 0 -2 0) (layer "F.SilkS"))\n'
            f' (property "Value" "{value}" (at 0 2 0) (layer "F.Fab"))\n'
            f'{props}{pads})\n')


def _bga(x, y, ref="U1", n=5, pitch=0.8) -> str:
    pads = "".join(
        f' (pad "{chr(65 + r)}{c + 1}" smd circle (at '
        f'{(c - (n - 1) / 2) * pitch:g} {(r - (n - 1) / 2) * pitch:g}) '
        '(size 0.4 0.4) (layers "F.Cu" "F.Paste" "F.Mask") (net "N1"))\n'
        for r in range(n) for c in range(n))
    return (f'(footprint "Package_BGA:BGA-25" (layer "F.Cu") (at {x} {y})\n'
            f' (property "Reference" "{ref}" (at 0 -4 0) (layer "F.SilkS"))\n'
            f'{pads})\n')


def _flex(tmp_path, *items, parts=None, extra_edge=""):
    """mlcc_flex_zone findings on a 45 x 40 mm board, too small for holes."""
    pcb = _board(tmp_path, 45, 40, *items, extra_edge=extra_edge)
    vios, seen = check_mounting.check(pcb, None, parts)
    assert {v["kind"] for v in vios} <= {"mlcc_flex_zone"}
    return vios, seen


def test_big_ceramic_near_the_edge_warns(tmp_path):
    # pad half-length 0.575 past its centre 1.475 out: 4 - 2.05 = 1.95 mm
    (v,), _ = _flex(tmp_path, _cap(4, 20))
    assert v["severity"] == "warning" and v["refs"] == ["C1"]
    assert v["edge_mm"] == pytest.approx(1.95) and v["hole_mm"] is None
    assert "end-on to the edge" in v["msg"]
    # turned along the edge it is still too near, with nothing to turn
    (v,), _ = _flex(tmp_path, _cap(4, 20, rot=90))
    assert v["edge_mm"] == pytest.approx(3.1)
    assert "end-on" not in v["msg"]


def test_the_five_millimetres_are_measured_from_the_pad(tmp_path):
    assert len(_flex(tmp_path, _cap(7.0, 20))[0]) == 1    # 4.95 mm
    assert _flex(tmp_path, _cap(7.1, 20))[0] == []        # 5.05 mm


@pytest.mark.parametrize("item", [
    _cap(4, 20, lib="Capacitor_SMD:C_0603_1608Metric"),          # small chip
    _cap(4, 20, ref="R1", lib="Resistor_SMD:R_1206_3216Metric"),  # resistor
    _cap(4, 20, lib="Capacitor_Tantalum_SMD:CP_EIA-3216-18_Kemet-A"),
    _cap(4, 20, value="10uF X7R soft termination"),
])
def test_parts_the_flex_rule_leaves_alone(tmp_path, item):
    assert _flex(tmp_path, item)[0] == []


def test_parts_json_names_a_soft_termination(tmp_path):
    item = _cap(4, 20, props=' (property "LCSC" "C77" (at 0 0 0) '
                             '(layer "F.Fab") (hide yes))\n')
    parts = tmp_path / "parts.json"
    parts.write_text(json.dumps({"parts": [
        {"lcsc": "C77", "mpn": "X", "description": "10uF X7R 1206"}]}))
    assert len(_flex(tmp_path, item, parts=parts)[0]) == 1
    parts.write_text(json.dumps({"parts": [
        {"lcsc": "C77", "mpn": "X",
         "description": "10uF X7R 1206 Soft Termination"}]}))
    vios, seen = _flex(tmp_path, item, parts=parts)
    assert vios == [] and seen["flex_parts"][0]["soft"]
    # the folder works too, and one with no parts.json says nothing
    assert _flex(tmp_path, item, parts=tmp_path)[0] == []
    parts.unlink()
    assert len(_flex(tmp_path, item, parts=tmp_path)[0]) == 1


def test_big_ceramic_beside_a_screw_warns(tmp_path):
    # hole wall at 22 + 1.6 = 23.6, pad end at 28 - 2.05 = 25.95
    pcb = _board(tmp_path, 100, 60, _hole(22, 30), _cap(28, 30))
    (v,), _ = check_mounting.check(pcb)
    assert v["kind"] == "mlcc_flex_zone" and "mounting hole H1" in v["msg"]
    assert v["hole_mm"] == pytest.approx(2.35)
    assert "board edge" not in v["msg"]
    far = _board(tmp_path, 100, 60, _hole(22, 30), _cap(31, 30))
    assert _check(far)[0] == []                            # 5.35 mm


def test_bga_near_the_edge_warns(tmp_path):
    (v,), _ = _flex(tmp_path, _bga(5, 20))
    assert "a BGA" in v["msg"] and v["edge_mm"] == pytest.approx(3.2)
    assert _flex(tmp_path, _bga(7, 20))[0] == []


def test_a_slot_between_the_part_and_the_edge_clears_it(tmp_path):
    slot = ('(gr_rect (start 0.8 {}) (end 1.6 {}) (stroke (width 0.1) (type '
            'solid)) (fill no) (layer "Edge.Cuts"))\n')
    assert _flex(tmp_path, _cap(4, 20),
                 extra_edge=slot.format(15, 25))[0] == []
    # a slot further along the edge relieves nothing
    assert len(_flex(tmp_path, _cap(4, 20),
                     extra_edge=slot.format(28, 38))[0]) == 1


def test_small_board_with_a_judged_capacitor_is_not_nothing(tmp_path):
    rep, _ = check_mounting.run(
        ["--pcb", str(_board(tmp_path, 45, 40, _cap(20, 20)))])
    assert not rep.get("nothing_to_judge") and rep["violations"] == []


def _plated(ref, *pads, x=20, y=20) -> str:
    """A footprint of plated holes: (number, net or None) for each pad."""
    out = "".join(
        f' (pad "{n}" thru_hole circle (at {3 * i} 0) (size 2 2) (drill 1) '
        f'(layers "*.Cu" "*.Mask"){f' (net "{net}")' if net else ''})\n'
        for i, (n, net) in enumerate(pads))
    return (f'(footprint "t:P" (layer "F.Cu") (at {x} {y})\n'
            f' (property "Reference" "{ref}" (at 0 -3 0) (layer "F.SilkS"))\n'
            f'{out})\n')


def _loose(tmp_path, item, cons=None):
    vios, seen = check_mounting.check(_board(tmp_path, 45, 40, item), cons)
    return [v for v in vios if v["kind"] == "plated_hole_no_net"], seen


def test_plated_mounting_hole_on_no_net_warns(tmp_path):
    (v,), seen = _loose(tmp_path, _plated("H1", ("1", None)))
    assert (v["severity"], v["refs"], v["holes"]) == ("warning", ["H1"], 1)
    assert seen["plated_pads"] == 1
    # the quiet twin: the same hole on ground
    assert _loose(tmp_path, _plated("H1", ("1", "GND")))[0] == []


def test_a_connectors_loose_shell_is_one_warning(tmp_path):
    (v,), _ = _loose(tmp_path, _plated(
        "J1", ("1", "N1"), ("SH", None), ("SH2", None), ("", None)))
    assert v["holes"] == 3 and v["pads"] == ["SH", "SH2"]


def test_an_open_signal_pin_is_counted_not_warned(tmp_path):
    vs, seen = _loose(tmp_path, _plated("J1", ("1", "N1"), ("2", None)))
    assert vs == [] and seen["open_pins"] == 1


def test_an_unplated_hole_has_no_metal_to_float(tmp_path):
    vs, seen = _loose(tmp_path, _hole(20, 20))
    assert vs == [] and seen["plated_pads"] == 0


def test_holes_meant_to_float_are_declared(tmp_path):
    item = _plated("H1", ("1", None)) + _plated("H2", ("1", None), y=30)
    cons = {"mechanical": {"floating_holes": {
        "refs": ["H1"], "why": "nylon screw"}}}
    (v,), _ = _loose(tmp_path, item, cons)
    assert v["refs"] == ["H2"]


@pytest.mark.parametrize("bad", [
    ["H1"], {"refs": ["H1"]}, {"refs": [], "why": "x"},
    {"refs": ["H1"], "why": " "}, {"refs": [1], "why": "x"}])
def test_a_floating_holes_entry_with_no_reason_is_refused(tmp_path, bad):
    cons = {"mechanical": {"floating_holes": bad}}
    with pytest.raises(checklib.CheckError):
        _loose(tmp_path, _plated("H1", ("1", None)), cons)
    assert _lint_errors(tmp_path, cons) == ["bad_type"]


# ---- screw_hole_tight: a hole no bigger than its screw
def _tight(tmp_path, *holes, cons=None, brief=None):
    path = None
    if brief:
        path = tmp_path / "requirements.md"
        path.write_text(brief, encoding="utf-8")
    vios, _ = check_mounting.check(_board(tmp_path, 40, 30, *holes), cons,
                                   brief=path)
    return [v for v in vios if v["kind"] == "screw_hole_tight"]


def _screws(size, *refs):
    return {"mechanical": {"screws": [{"size": size, "refs": list(refs)}]}}


# the board this came from: the brief says M3, the footprint says 3 mm
NAMED = "- Four M3 mounting holes (H1 to H4, tied to GND) 4 mm in from each edge."
PLAIN_3MM = "parts:MountingHole_3mm_Pad"


def _row(n, lib=PLAIN_3MM, drill=3.0):
    return [_hole(5 + 8 * i, 5, f"H{i + 1}", lib, drill) for i in range(n)]


def test_a_hole_no_bigger_than_the_screw_the_brief_names_warns_once(tmp_path):
    got = _tight(tmp_path, *_row(4), brief=NAMED)
    assert [(v["severity"], v["refs"], v["screw"], v["needs_mm"])
            for v in got] == [("warning", ["H1", "H2", "H3", "H4"], "M3", 3.2)]


@pytest.mark.parametrize("brief, refs", [
    ("Four M3 corner holes.", ["H1", "H2"]),
    ("4 mounting holes for M3 at the corners.", ["H1", "H2"]),
    ("Two M3 mounting holes (H2).", ["H2"]),
    ("Four mounting holes at the corners.", []),
    ("Two M3 heatsink holes.", []),
    ("Two M3 mounting holes for the fan.", []),
    ("Two M3 mounting holes and two M2 mounting holes.", []),
    ("Four M4 mounting holes at the corners.", [])])
def test_only_the_screw_the_brief_gives_these_holes_counts(tmp_path, brief,
                                                           refs):
    # M4 with no names: a 3.0 mm hole is under M4's own size, so not its hole
    got = _tight(tmp_path, *_row(2), brief=brief)
    assert [r for v in got for r in v["refs"]] == refs


@pytest.mark.parametrize("lib, drill, screw", [
    ("MountingHole:MountingHole_3.2mm_M3", 3.0, "M3"),
    ("MountingHole:MountingHole_3.2mm_M3", 3.1, "M3"),
    ("lib:standoff-M2.5x6", 2.5, "M2.5"), ("lib:MountingHole_M4", 4.2, "M4")])
def test_the_screw_in_the_footprints_name_is_used(tmp_path, lib, drill, screw):
    assert [v["screw"] for v in _tight(
        tmp_path, _hole(5, 5, "H1", lib, drill))] == [screw]


@pytest.mark.parametrize("lib, drill", [
    ("MountingHole:MountingHole_2.2mm_M2", 2.2),
    ("MountingHole:MountingHole_2.7mm_M2.5", 2.7),
    ("MountingHole:MountingHole_3.2mm_M3_Pad_Via", 3.2),
    ("MountingHole:MountingHole_4.3mm_M4", 4.3),
    ("MountingHole:MountingHole_5.3mm_M5", 5.3),
    ("lib:MountingHole_2.1mm_Pico", 2.1),
    ("MountingHole:MountingHole_4mm", 4.0)])
def test_a_clearance_hole_or_an_unknown_one_is_quiet(tmp_path, lib, drill):
    assert _tight(tmp_path, _hole(5, 5, "X1", lib, drill)) == []


def test_declared_screws_win_over_the_brief_and_the_name(tmp_path):
    assert _tight(tmp_path, *_row(1), cons=_screws("M2.5", "H1"),
                  brief=NAMED) == []
    named = _hole(5, 5, "H1", "MountingHole:MountingHole_3.2mm_M3", 3.2)
    assert [v["screw"] for v in _tight(
        tmp_path, named, cons=_screws("M4", "H1"))] == ["M4"]


@pytest.mark.parametrize("bad", [
    {}, [], ["M3"], [{"size": "M3"}], [{"size": "M9", "refs": ["H1"]}],
    [{"size": "M3", "refs": []}], [{"size": "M3", "refs": [1]}]])
def test_a_bad_screws_entry_is_refused(tmp_path, bad):
    cons = {"mechanical": {"screws": bad}}
    with pytest.raises(checklib.CheckError):
        _tight(tmp_path, cons=cons)
    assert _lint_errors(tmp_path, cons) == ["bad_type"]


def test_the_lint_knows_the_same_screws(tmp_path):
    assert constraints_lint.SCREW_SIZES == tuple(check_mounting.ISO273_FINE_MM)
    assert _lint_errors(tmp_path, _screws("M3", "H1")) == []


def test_the_cli_reads_requirements_md_above_kicad(tmp_path):
    (tmp_path / "kicad").mkdir()
    pcb = _board(tmp_path / "kicad", 40, 30, *_row(4))
    out = tmp_path / "r.json"
    args = ["--pcb", str(pcb), "--out", str(out)]
    check_mounting.main(args)
    assert json.loads(out.read_text())["violations"] == []
    (tmp_path / "requirements.md").write_text(NAMED, encoding="utf-8")
    check_mounting.main(args)
    assert [v["kind"] for v in json.loads(out.read_text())["violations"]] \
        == ["screw_hole_tight"]


# ---- screw_ring_masked: a ground ring that no screw head touches

def _ring(x=5, y=5, ref="H1", size=6.4, net="GND", layers='"*.Cu"', extra=""):
    return (f'(footprint "MountingHole:MountingHole_3.2mm_M3_Pad" (layer "F.Cu")'
            f' (at {x} {y})\n'
            f' (property "Reference" "{ref}" (at 0 -4 0) (layer "F.SilkS"))\n'
            f' (pad "1" thru_hole circle (at 0 0) (size {size} {size}) '
            f'(drill 3.2) (layers {layers}) (net "{net}")){extra})\n')


def _masked(tmp_path, *items):
    vios, seen = check_mounting.check(_board(tmp_path, 40, 30, *items))
    return [v for v in vios if v["kind"] == "screw_ring_masked"], seen


def test_ground_rings_under_mask_are_one_warning(tmp_path):
    (v,), seen = _masked(tmp_path, _ring(), _ring(35, 5, "H2"),
                         _ring(5, 25, "H3", layers='"*.Cu" "*.Mask"'))
    assert v["severity"] == "warning" and v["refs"] == ["H1", "H2"]
    assert v["net"] == "GND" and "mask" in v["msg"]
    assert sorted(seen["ground_rings"]) == ["H1", "H2", "H3"]


OPEN = {
    "one side": _ring(layers='"*.Cu" "F.Mask"'),
    "a second pad": _ring(extra='\n (pad "1" smd circle (at 0 0) (size 5 5) '
                          '(layers "B.Cu" "B.Mask") (net "GND"))'),
    "drawn in the footprint": _ring(
        extra='\n (fp_circle (center 0 0) (end 3 0) (stroke (width 0) '
        '(type solid)) (fill yes) (layer "B.Mask"))'),
    "drawn on the board": _ring() + '(gr_poly (pts (xy 2 2) (xy 8 2) (xy 8 8) '
    '(xy 2 8)) (stroke (width 0) (type solid)) (fill yes) (layer "F.Mask"))\n',
    "a mask zone": _ring() + '(zone (net 0) (net_name "") (layer "F.Mask") '
    '(hatch edge 0.5) (fill yes) (polygon (pts (xy 2 2) (xy 8 2) (xy 8 8) '
    '(xy 2 8))))\n',
    "a signal's ring": _ring(net="N1"),
    "no ring to speak of": _ring(size=3.8),
}


@pytest.mark.parametrize("item", OPEN.values(), ids=OPEN)
def test_a_ring_the_screw_can_touch_stays_quiet(tmp_path, item):
    assert _masked(tmp_path, item)[0] == []


def test_a_drawing_beside_the_ring_opens_nothing(tmp_path):
    away = ('(gr_rect (start 20 20) (end 25 25) (stroke (width 0) (type solid))'
            ' (fill yes) (layer "F.Mask"))\n')
    assert len(_masked(tmp_path, _ring(), away)[0]) == 1


@pytest.mark.parametrize("tented, hits", [("yes", 1), ("no", 0)])
def test_open_vias_in_the_ring_count(tmp_path, tented, hits):
    vias = "".join(
        f'(via (at {5 + dx} {5 + dy}) (size 0.8) (drill 0.4) (layers "F.Cu" '
        f'"B.Cu") (tenting (front {tented}) (back {tented})) (net "GND"))\n'
        for dx, dy in ((2.4, 0), (-2.4, 0), (0, 2.4), (0, -2.4)))
    assert len(_masked(tmp_path, _ring(), vias)[0]) == hits

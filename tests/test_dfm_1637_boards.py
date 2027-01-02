"""The five dfm families of #1637 on one 40 x 30 mm board: pour_edge,
class_fit, parity, acid_trap and panel, each with a planted fault and its
quiet twins.

Known answers, by hand:
  a pour drawn 0.5 mm in from every side covers 39 x 29 = 1131 of 1200 mm2
    (94%); drawn for a 34 mm wide board it covers 33.5 x 29 (81%) and stops
    6 mm short of the right side
  two pads 0.3 mm wide at a 0.5 mm pitch are 0.2 mm apart
  a 40 x 30 outline whose 5 mm corner arc is flattened to its chord loses
    (1/4)(pi - 2) 25 = 7.1 mm2 (0.6%) and its edge moves
    5 (1 - cos 45) = 1.46 mm
  a wedge between two 10 mm legs at 20 degrees is 20 degrees at any size
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import acid_trap  # noqa: E402
import class_fit  # noqa: E402
import dfm_check  # noqa: E402
import export_parity as ep  # noqa: E402
import geom  # noqa: E402
import panel_lint as pl  # noqa: E402
import pour_edge  # noqa: E402

RECT = ('(gr_rect (start 0 0) (end 40 30) (stroke (width 0.1)) (fill no) '
        '(layer "Edge.Cuts"))')


def _line(*pts):
    return "".join(
        f'(gr_line (start {a} {b}) (end {c} {d}) (stroke (width 0.1)) '
        '(layer "Edge.Cuts"))' for (a, b), (c, d) in zip(
            pts, [*pts[1:], pts[0]], strict=True))


def _board(tmp_path, body, edge=RECT, pro=None, dru=None):
    pcb = tmp_path / "t.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20260206) (generator "test") '
        '(general (thickness 1.6)) (layers (0 "F.Cu" signal) '
        '(2 "B.Cu" signal) (25 "Edge.Cuts" user)) (setup)\n'
        f'{edge}\n{body}\n)\n', encoding="utf-8")
    if pro is not None:
        pcb.with_suffix(".kicad_pro").write_text(json.dumps(pro))
    if dru is not None:
        pcb.with_suffix(".kicad_dru").write_text("(version 1)\n" + dru)
    return geom.load_board(pcb), pcb


def _zone(x0, y0, x1, y1, net="GND", layer="B.Cu", extra=""):
    pts = (f"(pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) "
           f"(xy {x0} {y1}))")
    return (f'(zone (net "{net}") (layer "{layer}") (hatch edge 0.5) '
            f'(connect_pads {extra} (clearance 0.2)) (polygon {pts}) '
            f'(filled_polygon (layer "{layer}") {pts}))\n')


# ------------------------------------------------------------- pour_edge
SHORT = _zone(0.5, 0.5, 34, 29.5)


@pytest.mark.smoke
def test_a_pour_left_behind_when_the_board_grew(tmp_path):
    vios, fact = pour_edge.check(_board(tmp_path, SHORT)[0], 0.3)
    assert [(v["kind"], v["severity"], v["layers"]) for v in vios] == [
        ("dfm_zone_short_of_edge", "warning", ["B.Cu"])]
    assert vios[0]["gap_mm"] == pytest.approx(6.0, abs=0.06)
    assert vios[0]["side_mm"] == pytest.approx(30.0)
    assert fact == {"pour_edge": {"pours": 1}}


@pytest.mark.parametrize("body", [
    _zone(0.5, 0.5, 39.5, 29.5),                    # to every edge
    _zone(0.5, 0.5, 25, 29.5),                      # 61%: no board-wide pour
    SHORT + _zone(34.5, 0.5, 39.5, 29.5, "VBUS"),   # another net has the strip
    SHORT + '(segment (start 37 0.6) (end 37 29.4) (width 0.3) '
            '(layer "B.Cu") (net "SENSE"))',        # a sense loop has it
    SHORT + '(zone (layers "B.Cu") (hatch edge 0.5) (keepout (tracks allowed)'
            ' (vias allowed) (pads allowed) (copperpour not_allowed) '
            '(footprints allowed)) (polygon (pts (xy 34 0) (xy 40 0) '
            '(xy 40 30) (xy 34 30))))',             # an antenna's rule area
])
def test_a_side_that_is_not_short(tmp_path, body):
    assert pour_edge.check(_board(tmp_path, body)[0], 0.3)[0] == []


def test_the_shoulders_beside_a_tongue_are_not_sides(tmp_path):
    """A 12 mm connector tongue 5 mm long stays out of the pour."""
    edge = _line((0, 0), (40, 0), (40, 30), (26, 30), (26, 35), (14, 35),
                 (14, 30), (0, 30))
    bg = _board(tmp_path, _zone(0.5, 0.5, 39.5, 29.5), edge)[0]
    assert pour_edge.check(bg, 0.3)[0] == []


# ------------------------------------------------------------- class_fit
def _pro(clearance=0.15, track=0.2):
    return {"net_settings": {
        "classes": [{"name": "Default", "clearance": 0.15,
                     "track_width": 0.2},
                    {"name": "PWR", "clearance": clearance,
                     "track_width": track}],
        "netclass_patterns": [{"netclass": "PWR", "pattern": n}
                              for n in ("A", "B", "C")]}}


def _part(n=3, extra=""):
    """U1 at (20, 15): n pads 0.3 x 1.2 mm in a row at 0.5 mm."""
    pads = "".join(
        f'(pad "{i + 1}" smd rect (at {(i - 1) * 0.5} 0) (size 0.3 1.2) '
        f'(layers "F.Cu" "F.Mask") (net "{"ABC"[i]}") {extra})'
        for i in range(n))
    return ('(footprint "t:U" (at 20 15) (layer "F.Cu") (attr smd) '
            '(property "Reference" "U1" (at 0 0 0) (layer "F.SilkS")) '
            f'(fp_rect (start -1.5 -1.5) (end 1.5 1.5) (stroke (width 0.05)) '
            f'(fill no) (layer "F.CrtYd")) {pads})\n')


def _fit(tmp_path, pro, body=None, dru=None):
    bg, pcb = _board(tmp_path, body or _part(), pro=pro, dru=dru)
    return class_fit.check(bg, pcb)


def test_a_clearance_wider_than_the_pitch_leaves(tmp_path):
    vios, _ = _fit(tmp_path, _pro(clearance=0.5))
    assert [(v["kind"], v["severity"], v["what"], v["need_mm"], v["have_mm"],
             v["nets"]) for v in vios] == [
        ("dfm_class_unmeetable", "error", "clearance", 0.5, 0.2,
         ["A", "B", "C"])]
    assert "class PWR" in vios[0]["msg"]


def test_a_clearance_the_pads_meet_or_a_rule_lowers(tmp_path):
    assert _fit(tmp_path, _pro(clearance=0.2))[0] == []
    rule = ('(rule fine (condition "A.memberOfFootprint(\'U1\') || '
            'A.intersectsCourtyard(\'U1\')") (constraint clearance '
            '(min 0.15mm)))')
    assert _fit(tmp_path, _pro(clearance=0.5), dru=rule)[0] == []
    own = _part(extra="(clearance 0.1)")
    assert _fit(tmp_path, _pro(clearance=0.5), own)[0] == []


def test_a_track_too_wide_to_leave_the_pad(tmp_path):
    """0.9 mm along the row's middle pad comes within 0 mm of the next."""
    vios, _ = _fit(tmp_path, _pro(track=0.9))
    assert {(v["kind"], v["what"], v["need_mm"], v["have_mm"])
            for v in vios} == {("dfm_class_unmeetable", "width", 0.9, 0.3)}
    assert "U1.2" in vios[0]["msg"]


def test_a_width_that_fits_a_neck_rule_or_a_routed_pad(tmp_path):
    assert _fit(tmp_path, _pro(track=0.3))[0] == []
    neck = ('(rule neck (condition "A.intersectsCourtyard(\'U1\')") '
            '(constraint track_width (min 0.2mm)))')
    assert _fit(tmp_path, _pro(track=0.9), dru=neck)[0] == []
    routed = _part() + "".join(
        f'(segment (start {x} 15) (end {x} 10) (width 0.25) (layer "F.Cu") '
        f'(net "{n}"))' for x, n in ((19.5, "A"), (20, "B"), (20.5, "C")))
    assert _fit(tmp_path, _pro(track=0.9), routed)[0] == []
    drawn = _part() + "".join(
        f'(gr_poly (pts (xy {x - .1} 14.6) (xy {x + .1} 14.6) '
        f'(xy {x + .1} 10) (xy {x - .1} 10)) (layer "F.Cu") (fill yes))'
        for x in (19.5, 20, 20.5))
    assert _fit(tmp_path, _pro(track=0.9), drawn)[0] == []


def test_a_project_file_that_cannot_be_read_is_named(tmp_path):
    bg, pcb = _board(tmp_path, _part())
    pcb.with_suffix(".kicad_pro").write_text("{not json")
    vios, out = class_fit.check(bg, pcb)
    assert vios == [] and "not JSON" in out["not_judged"][0]


# ---------------------------------------------------------------- parity
def _fab(outline=None, copper=None, drills=()):
    """A package: its outline, {layer: (polygons, pads)}, drill files."""
    def layer(name):
        polys, pads = copper[name]
        return SimpleNamespace(pads=pads, components=lambda: polys)
    return SimpleNamespace(
        outline=outline if outline is not None else box(0, 0, 40, 30),
        copper_layer_names=lambda: sorted(copper or {}), copper=layer,
        drill_files=list(drills))


def _corner(arc: bool):
    """The 40 x 30 board with one 5 mm corner, as an arc or as its chord."""
    n = 64 if arc else 1
    bend = [(35 + 5 * math.sin(i * math.pi / 2 / n),
             5 - 5 * math.cos(i * math.pi / 2 / n)) for i in range(n + 1)]
    return Polygon([(0, 0), *bend, (40, 30), (0, 30)])


ROUND = ('(gr_line (start 0 0) (end 35 0) (stroke (width 0.1)) '
         '(layer "Edge.Cuts"))'
         '(gr_arc (start 35 0) (mid 38.535534 1.464466) (end 40 5) '
         '(stroke (width 0.1)) (layer "Edge.Cuts"))'
         + "".join(f'(gr_line (start {a}) (end {b}) (stroke (width 0.1)) '
                   '(layer "Edge.Cuts"))' for a, b in (
                       ("40 5", "40 30"), ("40 30", "0 30"), ("0 30", "0 0"))))


def test_an_arc_flattened_to_its_chord(tmp_path):
    """0.6% of the area, so only the edge says so."""
    bg = _board(tmp_path, "", ROUND)[0]
    assert ep.check(bg, _fab(_corner(True)))[0] == []
    (v,), fact = ep.check(bg, _fab(_corner(False)))
    assert (v["kind"], v["severity"], v["what"]) == (
        "export_parity", "error", "outline")
    assert v["area_frac"] == pytest.approx(7.13 / 1194.6, abs=2e-4)
    assert v["gap_mm"] == pytest.approx(1.464, abs=0.02)
    assert fact["parity"]["npth_pads"] == 0


def test_an_outline_from_before_the_board_grew(tmp_path):
    bg = _board(tmp_path, "")[0]
    (v,), _ = ep.check(bg, _fab(box(0, 0, 34, 30)))
    assert v["area_frac"] == pytest.approx(0.15)
    assert v["gap_mm"] == pytest.approx(6.0)


def test_a_package_plotted_from_another_origin_is_the_same_board(tmp_path):
    bg = _board(tmp_path, "")[0]
    assert ep.check(bg, _fab(box(100, -30, 140, 0)))[0] == []


CUTS = [
    '(gr_circle (center 20 15) (end 23 15) (stroke (width 0.1)) (fill no) '
    '(layer "Edge.Cuts"))',
    '(footprint "t:S" (at 20 15) (layer "F.Cu") (property "Reference" "S1" '
    '(at 0 0 0) (layer "F.SilkS")) (fp_circle (center 0 0) (end 3 0) '
    '(stroke (width 0.1)) (fill no) (layer "Edge.Cuts")))',
]


@pytest.mark.parametrize("cut", CUTS)
def test_a_cutout_must_be_in_both(tmp_path, cut):
    """A 3 mm radius hole, drawn on the board or in a footprint: 28.3 mm2."""
    bg = _board(tmp_path, cut)[0]
    whole = box(0, 0, 40, 30)
    holed = whole.difference(Point(20, 15).buffer(3, 64))
    assert ep.check(bg, _fab(holed))[0] == []
    (v,), _ = ep.check(bg, _fab(whole))
    assert v["what"] == "outline"
    assert v["area_frac"] == pytest.approx(28.27 / 1171.7, abs=1e-3)


def _hole(kind="np_thru_hole", at="5 5", dia=3.2, ref="H1"):
    net = ' (net "GND")' if kind == "thru_hole" else ""
    size = dia if kind == "np_thru_hole" else dia + 1
    return (f'(footprint "t:H" (at {at}) (layer "F.Cu") (property "Reference" '
            f'"{ref}" (at 0 0 0) (layer "F.SilkS")) (pad "" {kind} circle '
            f'(at 0 0) (size {size} {size}) (drill {dia}) '
            f'(layers "*.Cu" "*.Mask"){net}))\n')


def _drill(tmp_path, name, said, at=((5, 5),), dia=3.2):
    """A KiCad Excellon file; `said` is its AperFunction word, or ""."""
    tag = f"; #@! TA.AperFunction,{said},PTH,ComponentDrill\n" if said else ""
    p = tmp_path / name
    p.write_text(
        f"M48\nFMAT,2\nMETRIC\n{tag}T1C{dia:.3f}\n%\nG90\nG05\nT1\n"
        + "".join(f"X{x:.3f}Y{-y:.3f}\n" for x, y in at) + "M30\n",
        encoding="utf-8")
    return p


def test_an_unplated_hole_listed_as_plated(tmp_path):
    bg = _board(tmp_path, _hole())[0]
    f = _drill(tmp_path, "t-PTH.drl", "Plated")
    (v,), fact = ep.check(bg, _fab(drills=[f]))
    assert (v["kind"], v["severity"], v["what"], v["file"], v["refs"]) == (
        "export_parity", "error", "npth_plated", "t-PTH.drl", ["H1"])
    assert fact["parity"]["npth_pads"] == 1


def test_unplated_holes_that_are_said_right(tmp_path):
    bg = _board(tmp_path, _hole())[0]
    f = _drill(tmp_path, "t-NPTH.drl", "NonPlated")
    assert ep.check(bg, _fab(drills=[f]))[0] == []
    # the name alone settles it, either way
    f = _drill(tmp_path, "u-NPTH.drl", "")
    assert ep.check(bg, _fab(drills=[f]))[0] == []
    f = _drill(tmp_path, "u-PTH.drl", "")
    assert len(ep.check(bg, _fab(drills=[f]))[0]) == 1
    # a file that never says is named, not guessed at
    vios, out = ep.check(bg, _fab(drills=[_drill(tmp_path, "u.drl", "")]))
    assert vios == [] and "u.drl" in out["not_judged"][0]


def test_an_unplated_ring_sharing_a_plated_hole(tmp_path):
    bg = _board(tmp_path, _hole() + _hole("thru_hole", ref="H2"))[0]
    f = _drill(tmp_path, "t-PTH.drl", "Plated")
    assert ep.check(bg, _fab(drills=[f]))[0] == []


def test_one_size_drilled_both_ways_in_one_file(tmp_path):
    """A USB-C peg: 0.6 mm unplated at (5, 5), 0.6 mm plated at (9, 5)."""
    f = tmp_path / "t.drl"

    def write(peg, via):
        f.write_text(
            "M48\nFMAT,2\nMETRIC\n"
            f"; #@! TA.AperFunction,{peg},X,ComponentDrill\nT1C0.600\n"
            f"; #@! TA.AperFunction,{via},X,ViaDrill\nT2C0.600\n%\nG90\nG05\n"
            "T1\nX5.000Y-5.000\nT2\nX9.000Y-5.000\nM30\n", encoding="utf-8")
    bg = _board(tmp_path, _hole(dia=0.6))[0]
    write("NonPlated", "Plated")
    assert ep.check(bg, _fab(drills=[f]))[0] == []
    write("Plated", "NonPlated")
    assert [v["what"] for v in ep.check(bg, _fab(drills=[f]))[0]] == [
        "npth_plated"]


# ------------------------------------------------------------- acid_trap
def _fork(deg, pad=True):
    """Two 0.2 mm tracks leaving one point `deg` apart, on a pad there or
    with nothing there."""
    a = math.radians(deg)
    legs = [LineString([(10, 10), (20, 10)]),
            LineString([(10, 10), (10 + 10 * math.cos(a),
                                   10 + 10 * math.sin(a))])]
    cu = unary_union([g.buffer(0.1) for g in legs])
    return _fab(copper={"F.Cu": ([cu], [Point(20, 10).buffer(0.4)]
                                 if pad else [])})


def test_a_track_leaving_another_at_20_degrees(tmp_path):
    bg = _board(tmp_path, "")[0]
    (v,), fact = acid_trap.check(bg, _fork(20), 0.1)
    assert (v["kind"], v["severity"], v["what"], v["layer"], v["count"]) == (
        "acid_trap", "warning", "notch", "F.Cu", 1)
    assert v["angle_deg"] == pytest.approx(20, abs=1)
    # the notch is where the two inner edges cross, 0.1 / sin(10) out
    assert math.dist(v["pos"], (10, 10)) == pytest.approx(0.576, abs=0.02)
    assert fact == {"acid_trap": {"layers": 1, "thermal_pads": 0}}


def test_wedges_that_trap_nothing(tmp_path):
    bg = _board(tmp_path, "")[0]
    for fab in (_fork(45), _fork(90), _fork(20, pad=False)):
        assert acid_trap.check(bg, fab, 0.1)[0] == []
    # a track running into a round pad: sharp at the corner, open at once
    pad = Point(10, 10).buffer(0.5, 32)
    cu = pad.union(LineString([(10, 10.45), (20, 10.45)]).buffer(0.1))
    assert acid_trap.check(
        bg, _fab(copper={"F.Cu": ([cu], [pad])}), 0.1)[0] == []


def test_a_wedge_inside_a_pour(tmp_path):
    """A bare triangle in a pour: 15 degrees at its far tip."""
    bg = _board(tmp_path, "")[0]
    h = 10 * math.tan(math.radians(7.5))
    cu = box(0, 0, 30, 30).difference(
        Polygon([(5, 15), (15, 15 - h), (15, 15 + h)]))
    (v,), _ = acid_trap.check(
        bg, _fab(copper={"B.Cu": ([cu], [box(1, 1, 2, 2)])}), 0.1)
    assert v["angle_deg"] == pytest.approx(15, abs=0.2)
    assert tuple(v["pos"]) == pytest.approx((5, 15))


@pytest.mark.parametrize("width,n", [(0.08, 1), (0.1, 0), (0.25, 0)])
def test_thermal_spokes_against_the_minimum_trace(tmp_path, width, n):
    therm = ('thermal_reliefs (clearance 0.2)) (fill yes (thermal_gap 0.3) '
             f'(thermal_bridge_width {width})')
    zone = _zone(0.5, 0.5, 39.5, 29.5).replace(
        "(connect_pads  (clearance 0.2))", f"(connect_pads {therm})")
    zone = zone.replace("(connect_pads thermal_reliefs", "(connect_pads")
    bg = _board(tmp_path, _hole("thru_hole", ref="J1", dia=1.0) + zone)[0]
    vios, fact = acid_trap.check(bg, _fab(copper={}), 0.1)
    assert fact["acid_trap"]["thermal_pads"] == 1
    assert [(v["kind"], v["what"], v["spoke_mm"], v["min_mm"], v["refs"])
            for v in vios] == [("acid_trap", "spoke", width, 0.1, ["J1"])] * n


@pytest.mark.parametrize("gap,pad_gap,least,n", [
    (0.1, None, 0.127, 1), (0.127, None, 0.127, 0), (0.3, None, 0.127, 0),
    (0.3, 0.1, 0.127, 1),      # the pad's own gap goes before the zone's
    (0.1, 0.3, 0.127, 0),
    (0.14, None, 0.15, 1)])    # 2 oz copper
def test_thermal_relief_gap_against_the_least_clearance(
        tmp_path, gap, pad_gap, least, n):
    zone = _zone(0.5, 0.5, 39.5, 29.5).replace(
        "(polygon", f"(fill yes (thermal_gap {gap}) "
        "(thermal_bridge_width 0.3)) (polygon", 1)
    pad = _hole("thru_hole", ref="J1", dia=1.0)
    if pad_gap:
        pad = pad.replace("(layers", f"(thermal_gap {pad_gap}) (layers", 1)
    bg = _board(tmp_path, pad + zone)[0]
    vios, fact = acid_trap.check(bg, _fab(copper={}), 0.1, (least, 0.09))
    assert fact["acid_trap"]["thermal_pads"] == 1
    assert [(v["kind"], v["what"], v["severity"], v["min_mm"], v["refs"])
            for v in vios] == [("acid_trap", "gap", "warning", least,
                                ["J1"])] * n
    for v in vios:
        assert v["gap_mm"] == (pad_gap or gap)
        assert f"a gap of {v['gap_mm']:g} mm, under the {least:g} mm" in v["msg"]


# ----------------------------------------------------------------- panel
GOOD = {"rail_mm": 5.0, "tabs": {"min": [
    {"x0": 10, "x1": 15, "mouse_bites": True}]}}
L_SHAPE = Polygon([(0, 0), (40, 0), (40, 15), (25, 15), (25, 30), (0, 30)])


@pytest.mark.parametrize("change,what", [
    ({}, []),
    ({"rail_mm": 4.0}, ["rail"]),
    ({"rail_mm": 0}, ["rail"]),
    ({"rail_mm": {"sides": 5, "top_bottom": 3}}, ["rail"]),
    ({"tabs": {}}, ["joint"]),
    ({"tabs": {}, "vscore": True}, []),
    ({"tabs": [{"y0": 10, "y1": 14, "mouse_bites": True}]}, ["tab"]),
    ({"tabs": [{"y0": 10, "y1": 14, "mouse_bites": False}]}, []),
    ({"tabs": [{"y0": 10, "y1": 13, "mouse_bites": False}]}, ["tab"]),
    ({"tabs": {}, "tabs_x_mm": [[7, 11]]}, []),
    ({"tabs": {}, "tabs_x_mm": [[7, 10]]}, ["tab"]),
])
def test_rails_and_joints(change, what):
    got = pl.faults({**GOOD, **change}, box(0, 0, 40, 30))
    assert [w for w, _ in got] == what


def test_a_vscore_needs_a_straight_side():
    score = {"rail_mm": 5, "vscore": True}
    (got,) = pl.faults(score, L_SHAPE)
    assert got[0] == "vscore" and "right and bottom" in got[1]
    assert pl.faults({"rail_mm": 5, "vscore": ["left", "top"]}, L_SHAPE) == []
    assert pl.faults(score, box(0, 0, 40, 30).buffer(-3).buffer(3)) == []


def test_the_panel_file_beside_the_package(tmp_path):
    bg = _board(tmp_path, "")[0]
    fab = tmp_path / "fab"
    (fab / "panel").mkdir(parents=True)
    f = fab / "panel" / "panel.json"
    f.write_text(json.dumps({**GOOD, "rail_mm": 3}))
    vios, fact = pl.check(bg, pl.find(fab, None))
    assert [(v["kind"], v["severity"], v["what"]) for v in vios] == [
        ("dfm_panel", "warning", "rail")]
    assert fact == {"panel": {"files": 1}}
    f.write_text('{"boards": 4}')       # another tool's file
    assert pl.check(bg, pl.find(fab)) == ([], {"panel": {"files": 0}})
    f.write_text("{")
    vios, out = pl.check(bg, pl.find(fab))
    assert vios == [] and "panel.json can't be read" in out["not_judged"][0]


# ------------------------------------------------------------ dfm_check
def test_dfm_check_names_the_five_families():
    for name, lib in (("pour_edge", pour_edge), ("class_fit", class_fit),
                      ("parity", ep), ("acid_trap", acid_trap),
                      ("panel", pl)):
        assert dfm_check.DFM_FAMILIES[name] == (lib.KIND,)


def test_what_one_family_cannot_judge_survives_the_next():
    vios, facts = [], {"not_judged": ["a"]}
    dfm_check._add(vios, facts, ([{"k": 1}], {"x": {}, "not_judged": ["b"]}))
    dfm_check._add(vios, facts, ([], {"y": {}}))
    assert vios == [{"k": 1}]
    assert facts == {"not_judged": ["a", "b"], "x": {}, "y": {}}


def test_dfm_check_runs_and_skips_them(tmp_path):
    """KiCad's own export of one board: a short pour, a class too wide for
    U1, two tracks 20 degrees apart, a thin rail; then the same package
    against the board after it lost 6 mm and H1 its plating."""
    import fab_export
    import kc
    try:
        kc.resolve_cli()
    except Exception:
        pytest.skip("no kicad-cli")
    y = 20 + 8 * math.tan(math.radians(20))
    fork = "".join(
        f'(segment (start 28 20) (end 36 {end:.4f}) (width 0.2) '
        '(layer "F.Cu") (net "A"))' for end in (20, y))
    fork += ('(footprint "t:P" (at 28 20) (layer "F.Cu") (attr smd) '
             '(property "Reference" "P1" (at 0 0 0) (layer "F.SilkS")) '
             '(pad "1" smd rect (at -0.3 0) (size 0.6 0.2) '
             '(layers "F.Cu" "F.Mask") (net "A")))')
    body = SHORT + _part() + fork
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    # a mounting hole, plated in the old board and bare in the new
    _, pcb = _board(old, body + _hole("thru_hole", at="5 25"),
                    pro=_pro(clearance=0.5))
    fab = tmp_path / "fab"
    fab_export.run(pcb, fab, make_zip=False, allow_stale=True)
    (fab / "panel").mkdir()
    (fab / "panel" / "panel.json").write_text(
        json.dumps({**GOOD, "rail_mm": 3}))
    skip = ("netlist", "zone_fill")
    fams = ("pour_edge", "class_fit", "parity", "acid_trap", "panel")

    def kinds(board, **kw):
        rep = dfm_check.run(board, fab_dir=fab, polarity=False, **kw)
        return rep, {v["kind"] for v in rep["violations"]}
    rep, got = kinds(pcb, skip=skip)
    assert {pour_edge.KIND, class_fit.KIND, acid_trap.KIND, pl.KIND} <= got
    assert ep.KIND not in got
    assert set(fams) <= set(rep["coverage"]["ran"])
    _, moved = _board(new, body + _hole(at="5 25"),
                      RECT.replace("40 30", "34 30"), pro=_pro())
    rep, got = kinds(moved, skip=skip)
    assert {v["what"] for v in rep["violations"] if v["kind"] == ep.KIND} \
        == {"outline", "npth_plated"}
    assert class_fit.KIND not in got
    _, got = kinds(pcb, skip=(*skip, *fams))
    assert not got & {pour_edge.KIND, class_fit.KIND, acid_trap.KIND,
                      pl.KIND, ep.KIND}

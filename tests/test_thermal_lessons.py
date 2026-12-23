"""check_thermal's rules from issue #1601: a heatsink's bare land and its
mounting holes, vias inside the pad, a via check switched off, vias that land
on no copper, parts sharing copper, and hot-surface marking.

Pure tests on synthetic boards; no toolchain. The seeded faults on a real
board are tests/golden/manifest.d/check_thermal.yaml.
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
import check_thermal  # noqa: E402
from checklib import CheckError  # noqa: E402

GRID = [(20 + dx, 20 + dy) for dy in (-0.7, 0, 0.7) for dx in (-0.7, 0, 0.7)]
SINK = {"part": "20 x 20 fin", "theta_sa_c_w": 10, "source": "datasheet",
        "theta_jc_c_w": 2, "interface_c_w": 0.5, "hold": "adhesive"}
LAND = {**SINK, "side": "bottom", "rect": [12, 12, 28, 28]}
SCREWS = {**SINK, "hold": "screw", "side": "top", "rect": [8, 8, 32, 32]}
MASK = ('  (gr_rect (start 11 11) (end 29 29) (stroke (width 0.1)) '
        '(fill {fill}) (layer "B.Mask"))\n')


def _smd(ref, x, y, size=2.0, net="GND", value="IC", lib="t:QFN"):
    return (f'  (footprint "{lib}" (at {x} {y}) (layer "F.Cu")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.Fab"))\n'
            f'    (property "Value" "{value}" (at 0 0 0) (layer "F.Fab"))\n'
            f'    (pad "33" smd rect (at 0 0) (size {size} {size}) '
            f'(layers "F.Cu" "F.Mask") (net "{net}")))\n')


def _hole(ref, x, y):
    return (f'  (footprint "MountingHole:M3" (at {x} {y}) (layer "F.Cu")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.Fab"))\n'
            '    (pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) '
            '(drill 3.2) (layers "*.Cu" "*.Mask")))\n')


def _pour(layer, net="GND", box=(0, 0, 40, 40)):
    x1, y1, x2, y2 = box
    pts = f"(xy {x1} {y1}) (xy {x2} {y1}) (xy {x2} {y2}) (xy {x1} {y2})"
    return (f'  (zone (net "{net}") (layer "{layer}") (polygon (pts {pts}))\n'
            f'    (filled_polygon (layer "{layer}") (pts {pts})))\n')


def _silk(text, x, y):
    return (f'  (gr_text "{text}" (at {x} {y} 0) (layer "F.SilkS")\n'
            '    (effects (font (size 1 1) (thickness 0.15))))\n')


def _run(tmp_path, entries, extra="", pour=None, vias=(), waivers=None,
         **cons):
    """(violations, facts) of the script itself on a 2-layer board with U1
    at (20, 20) on F.Cu."""
    pour = _pour("B.Cu") if pour is None else pour
    via_text = "".join(
        f'  (via (at {x:g} {y:g}) (size 0.6) (drill 0.3) '
        f'(layers "F.Cu" "B.Cu") (net "GND"))\n' for x, y in vias)
    ws = tmp_path / "ws"
    (ws / "kicad").mkdir(parents=True, exist_ok=True)
    (ws / "reports").mkdir(exist_ok=True)
    (ws / "state.json").write_text("{}", encoding="utf-8")
    pcb = ws / "kicad" / "b.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20260206) (generator "test")\n'
        '  (general (thickness 1.6))\n'
        '  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) '
        '(25 "Edge.Cuts" user)) (setup)\n'
        '  (gr_rect (start 0 0) (end 40 40) (stroke (width 0.1)) (fill no)'
        ' (layer "Edge.Cuts"))\n'
        + _smd("U1", 20, 20) + via_text + extra + pour + ")\n",
        encoding="utf-8")
    if waivers is not None:
        (ws / "reports" / "verify-waivers.json").write_text(
            json.dumps({"waivers": waivers}), encoding="utf-8")
    cj = ws / "constraints.json"
    cj.write_text(json.dumps({"thermal": [
        {"ref": "U1", "net": "GND", "power_w": 0.2, "dt_c": 40, **e}
        for e in entries], **cons}), encoding="utf-8")
    out = tmp_path / "out.json"
    check_thermal.main(["--pcb", str(pcb), "--constraints", str(cj),
                        "--out", str(out)])
    data = json.loads(out.read_text(encoding="utf-8"))
    assert "violations" in data, data
    return data["violations"], data


def _kind(vs, kind):
    return [v for v in vs if v["kind"] == kind]


# --- the heatsink's land -------------------------------------------------

@pytest.mark.parametrize("extra, short", [
    ("", True),                                  # masked over
    (MASK.format(fill="no"), True),              # an outline opens its stroke
    (MASK.format(fill="yes"), False),
])
def test_a_land_needs_the_mask_open(tmp_path, extra, short):
    vs, _ = _run(tmp_path, [{"heatsink": LAND}], extra)
    hits = _kind(vs, "thermal_heatsink_land")
    assert bool(hits) is short
    if short:
        assert hits[0]["severity"] == "error" and hits[0]["layer"] == "B.Cu"
        assert hits[0]["copper_cover"] == 1 and hits[0]["mask_cover"] < 0.9
        assert "B.Mask opening" in hits[0]["msg"]
        assert "B.Cu copper" not in hits[0]["msg"]


def test_a_land_needs_copper_under_all_of_it(tmp_path):
    vs, _ = _run(tmp_path, [{"heatsink": LAND}], MASK.format(fill="yes"),
                 pour=_pour("B.Cu", box=(0, 0, 20, 40)))
    (v,) = _kind(vs, "thermal_heatsink_land")
    assert v["copper_cover"] == pytest.approx(0.5, abs=0.01)
    assert "50 % B.Cu copper" in v["msg"]


def test_a_pad_opens_the_mask_as_well_as_a_graphic(tmp_path):
    land = ('  (footprint "t:LAND" (at 20 20) (layer "B.Cu")\n'
            '    (property "Reference" "HS1" (at 0 0 0) (layer "B.Fab"))\n'
            '    (pad "1" smd rect (at 0 0) (size 17 17) '
            '(layers "B.Cu" "B.Mask") (net "GND")))\n')
    vs, _ = _run(tmp_path, [{"heatsink": LAND}], land)
    assert not _kind(vs, "thermal_heatsink_land")


def test_a_heatsink_on_the_part_itself_needs_no_land(tmp_path):
    vs, _ = _run(tmp_path, [{"heatsink": {**LAND, "side": "top"}}])
    assert not _kind(vs, "thermal_heatsink_land")
    vs, _ = _run(tmp_path, [{"heatsink": SINK}])       # no place declared
    assert not _kind(vs, "thermal_heatsink_land")


@pytest.mark.parametrize("bad", [
    {"side": "bottom"}, {"rect": [12, 12, 28, 28]},
    {"side": "left", "rect": [12, 12, 28, 28]},
    {"side": "bottom", "rect": [12, 12, 12, 28]},
    {"side": "bottom", "rect": [12, 12, 28]},
    {"side": "bottom", "rect": [12, 12, "x", 28]},
])
def test_a_bad_place_is_an_input_error(bad):
    with pytest.raises(CheckError):
        check_thermal.heatsink_land({**SINK, **bad}, "thermal U1 heatsink")


# --- the heatsink's mounting ---------------------------------------------

@pytest.mark.parametrize("holes, why", [
    ([(12, 20)], "one can't stop it"),
    ([(12, 20), (38, 20)], "one can't stop it"),       # H2 is off the land
    ([(10, 10), (30, 10)], "misses U1"),
    ([(10, 10), (30, 10), (20, 14)], "not inside the outline"),
    ([(10, 20), (30, 20)], None),
    ([(10, 10), (30, 30)], None),
    ([(10, 10), (30, 10), (20, 30)], None),
])
def test_the_holes_must_hold_the_part_flat(tmp_path, holes, why):
    refs = [f"H{i}" for i in range(1, len(holes) + 1)]
    vs, _ = _run(tmp_path,
                 [{"heatsink": {**SCREWS, "mount_refs": ",".join(refs)}}],
                 "".join(_hole(r, *h) for r, h in zip(refs, holes)))
    hits = _kind(vs, "thermal_heatsink_mount")
    assert bool(hits) is (why is not None), vs
    if why:
        assert hits[0]["severity"] == "error" and why in hits[0]["msg"]


def test_a_missing_mount_ref_is_reported_once(tmp_path):
    vs, _ = _run(tmp_path, [{"heatsink": {**SCREWS, "mount_refs": "H7"}}])
    assert _kind(vs, "thermal_heatsink")
    assert not _kind(vs, "thermal_heatsink_mount")


# --- vias ----------------------------------------------------------------

def test_vias_beside_the_pad_do_not_count_as_inside(tmp_path):
    ring = [(20 + dx, 20 + dy) for dx in (-1.4, 1.4) for dy in (-1.4, 1.4)]
    vs, d = _run(tmp_path, [{"min_vias": 4, "min_vias_in_pad": 4}], vias=ring)
    assert not _kind(vs, "thermal_vias")            # near enough for that one
    (v,) = _kind(vs, "thermal_vias_in_pad")
    assert (v["severity"], v["vias"], v["required"]) == ("error", 0, 4)
    vs, _ = _run(tmp_path, [{"min_vias": 4, "min_vias_in_pad": 8.2}],
                 vias=GRID)
    assert not _kind(vs, "thermal_vias_in_pad")


def test_vias_that_reach_no_copper(tmp_path):
    entry = [{"min_vias": 4}]
    vs, _ = _run(tmp_path, entry, vias=GRID, pour=_pour("B.Cu", "VIN"),
                 extra=_smd("R1", 5, 5, net="VIN"))
    (v,) = _kind(vs, "thermal_vias_no_copper")
    assert v["severity"] == "error" and "B.Cu" in v["msg"]
    vs, _ = _run(tmp_path, entry, vias=GRID)
    assert not _kind(vs, "thermal_vias_no_copper")
    # before the fill: the plane is planned
    vs, _ = _run(tmp_path, entry, vias=GRID, pour="",
                 planes=[{"net": "GND", "layer": "B.Cu"}])
    assert not _kind(vs, "thermal_vias_no_copper")
    # it asks for none
    vs, _ = _run(tmp_path, [{"min_vias": 0}], pour="")
    assert not _kind(vs, "thermal_vias_no_copper")


OFF = [{"power_w": 1.0, "dt_c": 20, "min_vias": 0}]
WAIVER = {"check": "check_thermal", "kind": "thermal_vias", "refs": ["U1"],
          "reason": "coil", "approved_by": "x"}


def test_min_vias_zero_on_a_part_that_needs_vias_warns(tmp_path):
    vs, _ = _run(tmp_path, OFF)
    (v,) = _kind(vs, "thermal_vias_suppressed")
    assert v["severity"] == "warning" and v["refs"] == ["U1"]
    # copper alone is enough here, so the 0 hides nothing
    vs, _ = _run(tmp_path, [{"min_vias": 0}])
    assert not _kind(vs, "thermal_vias_suppressed")


@pytest.mark.parametrize("change, quiet", [
    ({}, True),
    ({"kind": "thermal_vias_suppressed"}, True),
    ({"expires": "2999-01-01"}, True),
    ({"expires": "2020-01-01"}, False),
    ({"expires": "someday"}, False),
    ({"refs": ["U2"]}, False),
    ({"kind": "thermal_area"}, False),
    ({"check": "check_silk"}, False),
])
def test_a_live_waiver_says_why_the_check_is_off(tmp_path, change, quiet):
    vs, _ = _run(tmp_path, OFF, waivers=[{**WAIVER, **change}])
    assert bool(_kind(vs, "thermal_vias_suppressed")) is not quiet


# --- shared copper -------------------------------------------------------

def _pair(tmp_path, x2=26, net2="GND", power=0.45, dt=40):
    extra = _smd("U2", x2, 20, net=net2)
    pour = _pour("B.Cu", box=(0, 0, 40, 20)) + _pour(
        "B.Cu", net2, (0, 20.5, 40, 40))
    return _run(tmp_path, [{"power_w": power, "dt_c": dt},
                           {"ref": "U2", "net": net2, "power_w": power,
                            "dt_c": dt}], extra, pour=pour)


def test_two_parts_that_pass_alone_fail_together(tmp_path):
    vs, d = _pair(tmp_path)
    assert not _kind(vs, "thermal_area")
    (v,) = _kind(vs, "thermal_shared_copper")        # one for the pair
    assert v["severity"] == "warning" and v["refs"] == ["U1", "U2"]
    assert v["power_sum_w"] == pytest.approx(0.9)
    assert v["rise_shared_c"] > 40


@pytest.mark.parametrize("change", [
    {"net2": "VIN"},             # its own copper
    {"x2": 38},                  # past the reach
    {"power": 0.2},              # the sum still passes
])
def test_shared_copper_stays_quiet(tmp_path, change):
    vs, _ = _pair(tmp_path, **change)
    assert not _kind(vs, "thermal_shared_copper")


# --- hot surfaces --------------------------------------------------------

HOT = [{"power_w": 1.0, "dt_c": 120}]


@pytest.mark.parametrize("extra, quiet", [
    ("", False),
    (_silk("HOT", 26, 20), True),
    (_silk("CAUTION HOT SURFACE", 20, 25), True),
    (_silk("HOT", 38, 38), False),                   # too far to belong to it
    (_silk("PHOTO", 26, 20), False),
    (_smd("LBL1", 26, 20, lib="Symbol:ISO7010_W017_HotSurface"), True),
])
def test_a_part_that_burns_needs_a_legend(tmp_path, extra, quiet):
    vs, _ = _run(tmp_path, HOT, extra)
    hits = _kind(vs, "thermal_hot_unmarked")
    assert bool(hits) is not quiet
    if hits:
        assert hits[0]["severity"] == "warning"
        assert hits[0]["surface_c"] > check_thermal.TOUCH_C


def test_a_cool_part_needs_no_legend(tmp_path):
    vs, _ = _run(tmp_path, [{"power_w": 0.2, "dt_c": 120}])
    assert not _kind(vs, "thermal_hot_unmarked")


# --- the screen itself ---------------------------------------------------

def test_copper_past_the_screens_ceiling_is_named(tmp_path):
    _, d = _run(tmp_path, [{}])
    text = json.dumps(d)
    assert '"copper_clamped": true' in text and '"area_raw_mm2"' in text


@pytest.mark.parametrize("hull_mm2", [9.0, 150.0, 645.16, 2000.0])
@pytest.mark.parametrize("multilayer", [False, True])
def test_a_part_bigger_than_the_ceiling_still_reads(hull_mm2, multilayer):
    """An etched coil's outline is past A_SAT; the fit divided by zero. The
    curve stays continuous at A_SAT and never rises with more copper."""
    sp = check_thermal.spread_model(hull_mm2, 0.035, multilayer)
    sat = check_thermal.A_SAT_MM2
    vals = [sp["theta"](a) for a in (sat, sat + 1e-3, 1000, 2500, 5000, 1e5)]
    assert vals[0] == pytest.approx(vals[1], abs=0.01)
    assert all(b <= a + 1e-9 for a, b in zip(vals, vals[1:]))
    assert vals[-1] > 0 and sp["sheet_cw"] > 0


@pytest.mark.parametrize("rect, ok", [
    ([12, 12, 28, 28], True), ([12, 12, 28], False), ("12,12", False)])
def test_the_linter_takes_a_heatsinks_rect(rect, ok):
    import constraints_lint
    hs = {**SINK, "side": "bottom", "rect": rect}
    assert constraints_lint._type_ok("heatsink", hs) is ok
    assert not constraints_lint._type_ok("heatsink", {**SINK, "part": [1]})

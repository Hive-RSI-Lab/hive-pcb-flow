"""Every footprint's 3D model sits on its own pads (check_model_fit.py and
lib/modelgeom.py). The hit: EasyEDA's TYPE-C-31-M-12 model sits 2.2 mm off
lite-main J1's footprint. Everything here runs on small synthetic models;
one test reads a stock KiCad STEP and skips without it.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import check_model_fit as cmf  # noqa: E402
import modelgeom  # noqa: E402

IN = 2.54  # mm per VRML unit


def _cube(x0, y0, z0, x1, y1, z1):
    """A box's 8 corners and 6 quads, model frame (mm, Y up)."""
    pts = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
    quads = [(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6),
             (0, 2, 6, 4), (1, 3, 7, 5)]
    return pts, quads


def _wrl(path: Path, boxes) -> Path:
    shapes = []
    for b in boxes:
        pts, quads = _cube(*b)
        p = ", ".join(" ".join(f"{v / IN:.6f}" for v in q) for q in pts)
        idx = ", ".join(",".join(str(i) for i in q) + ",-1" for q in quads)
        shapes.append("Shape { geometry IndexedFaceSet {\n coord Coordinate {"
                      f" point [ {p} ] }}\n coordIndex [ {idx} ]\n}} }}\n")
    path.write_text("#VRML V2.0 utf8\n" + "".join(shapes), encoding="utf-8")
    return path


# a 1206-ish chip: terminals on the board at x +-1.3..1.6, a raised body
CHIP = [(-1.6, -0.8, 0.0, -1.1, 0.8, 0.6), (1.1, -0.8, 0.0, 1.6, 0.8, 0.6),
        (-1.1, -0.8, 0.05, 1.1, 0.8, 0.6)]
# a SOT-23: two leads at y -1.1 (model frame, Y up), one at y +1.1
SOT = [(-1.2, -1.3, 0.0, -0.7, -0.9, 0.1), (0.7, -1.3, 0.0, 1.2, -0.9, 0.1),
       (-0.25, 0.9, 0.0, 0.25, 1.3, 0.1), (-1.45, -0.65, 0.1, 1.45, 0.65, 1.0)]
# a 1x3 header: pins 0.64 square to 3 mm under the board at y 0, 2.54, 5.08
# (file frame, Y down: model y 0, -2.54, -5.08)
HDR = [(-0.32, -y - 0.32, -3.0, 0.32, -y + 0.32, 8.5) for y in (0, 2.54, 5.08)] \
    + [(-1.27, -6.35, 0.0, 1.27, 1.27, 2.5)]


def _smd(*spec):
    from shapely.geometry import box
    return [(n, False, box(x - w / 2, y - h / 2, x + w / 2, y + h / 2))
            for n, x, y, w, h in spec]


def _tht(*spec):
    from shapely.geometry import Point
    return [(n, True, Point(x, y).buffer(d / 2)) for n, x, y, d in spec]


CHIP_PADS = _smd(("1", -1.45, 0, 0.9, 1.7), ("2", 1.45, 0, 0.9, 1.7))
SOT_PADS = _smd(("1", -0.95, 1.1, 0.6, 0.7), ("2", 0.95, 1.1, 0.6, 0.7),
                ("3", 0, -1.1, 0.6, 0.7))
HDR_PADS = _tht(("1", 0, 0, 1.0), ("2", 0, 2.54, 1.0), ("3", 0, 5.08, 1.0))

Z, ONE = (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)


def _kinds(found):
    return sorted(h["kind"] for h in found)


def _mesh(tmp_path, boxes, name="m.wrl"):
    return modelgeom.load(_wrl(tmp_path / name, boxes))


def test_vrml_reads_in_tenths_of_an_inch(tmp_path):
    m = _mesh(tmp_path, CHIP)
    assert m.kind == "vrml"
    assert m.box == pytest.approx((-1.6, -0.8, 0.0, 1.6, 0.8, 0.6), abs=1e-5)
    assert len(m.faces) == 18


def test_placed_model_follows_kicads_transform(tmp_path):
    m = _mesh(tmp_path, [(0, 0, 0, 2, 1, 1)])
    # offset is in the Y-up model frame: +1 in y is -1 in the file frame
    assert modelgeom.placed_box(m, (1, 1, 0)) == pytest.approx(
        (1, -2, 0, 3, -1, 1), abs=1e-5)
    # KiCad turns by MINUS rotate.z in its Y-up frame
    assert modelgeom.placed_box(m, rotate=(0, 0, 90)) == pytest.approx(
        (0, 0, 0, 1, 2, 1), abs=1e-5)
    # a back-side part's file frame is the library's with y negated
    assert modelgeom.placed_box(m, back=True) == pytest.approx((0, 0, 0, 2, 1, 1), abs=1e-5)


@pytest.mark.parametrize("model,pads", [(CHIP, CHIP_PADS), (SOT, SOT_PADS),
                                        (HDR, HDR_PADS)])
def test_a_model_on_its_pads_passes(tmp_path, model, pads):
    assert cmf.fit_model(_mesh(tmp_path, model), Z, ONE, Z, False, pads) == []


@pytest.mark.parametrize("model,pads,off", [
    (CHIP, CHIP_PADS, (0.6, 0.0, 0.0)),
    (SOT, SOT_PADS, (0.0, 1.0, 0.0)),
    (HDR, HDR_PADS, (0.0, 1.27, 0.0)),     # half a pitch: every pin off
    (HDR, HDR_PADS, (2.2, -0.4, 0.0))])
def test_an_offset_model_is_found_and_its_fit_passes(tmp_path, model, pads, off):
    m = _mesh(tmp_path, model)
    found = cmf.fit_model(m, off, ONE, Z, False, pads)
    assert _kinds(found) == ["model_offset"]
    fit = found[0]["fit"]
    assert fit["offset"][:2] == pytest.approx([0.0, 0.0], abs=0.13)
    assert cmf.fit_model(m, tuple(fit["offset"]), ONE, tuple(fit["rotate"]),
                         False, pads) == []


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_a_turned_model_is_found(tmp_path, turn):
    m = _mesh(tmp_path, SOT)
    found = cmf.fit_model(m, Z, ONE, (0, 0, turn), False, SOT_PADS)
    assert _kinds(found) == ["model_rotation"]
    assert found[0]["fit"]["rotate"][2] % 360 == 0


def test_a_back_side_part_is_read_mirrored(tmp_path):
    m = _mesh(tmp_path, SOT)
    back = [(n, t, __import__("shapely").affinity.scale(p, 1, -1, origin=(0, 0)))
            for n, t, p in SOT_PADS]
    assert cmf.fit_model(m, Z, ONE, Z, True, back) == []
    found = cmf.fit_model(m, (0.8, 0, 0), ONE, Z, True, back)
    assert _kinds(found) == ["model_offset"]
    assert cmf.fit_model(m, tuple(found[0]["fit"]["offset"]), ONE, Z, True,
                         back) == []


def test_scale_and_a_floating_model_are_found(tmp_path):
    m = _mesh(tmp_path, CHIP)
    assert "model_scale" in _kinds(cmf.fit_model(m, Z, (1, 1, 1.5), Z, False,
                                                 CHIP_PADS))
    found = cmf.fit_model(m, (0, 0, 0.5), ONE, Z, False, CHIP_PADS)
    assert _kinds(found) == ["model_floats"]
    assert found[0]["fit"]["offset"] == [0, 0, 0]


def test_a_wrong_model_is_unmatched(tmp_path):
    # a SOT-23's model on a big three-pad part: no slide or turn fits it
    found = cmf.fit_model(_mesh(tmp_path, SOT), Z, ONE, Z, False,
                          _smd(("1", -4, 0, 1.0, 1.2), ("2", 4, 0, 1.0, 1.2),
                               ("3", 0, 5, 1.0, 1.2)))
    assert _kinds(found) == ["model_unmatched"]


def test_a_triangulated_body_underside_is_no_lead(tmp_path):
    # EasyEDA cuts a body's underside into small triangles; merged, it is
    # the body, and sliding it over the pads must not look like a better fit
    pts = []
    for i in range(12):
        x = -3 + i * 0.5
        pts.append((x, -1.5, x + 0.5, 1.5))
    path = tmp_path / "tri.wrl"
    body = ", ".join(f"{a / IN:.6f} {b / IN:.6f} 0.05" for x0, y0, x1, y1 in pts
                     for a, b in ((x0, y0), (x1, y0), (x1, y1)))
    idx = ", ".join(f"{3 * k},{3 * k + 1},{3 * k + 2},-1" for k in range(12))
    _wrl(path, CHIP[:2])
    path.write_text(path.read_text() + "Shape { geometry IndexedFaceSet {\n"
                    f" coord Coordinate {{ point [ {body} ] }}\n"
                    f" coordIndex [ {idx} ]\n}} }}\n", encoding="utf-8")
    assert cmf.fit_model(modelgeom.load(path), Z, ONE, Z, False, CHIP_PADS) == []


STOCK = Path("/hive/tools/kicad-10.0.6/share/kicad/3dmodels/"
             "Resistor_SMD.3dshapes/R_0603_1608Metric.step")


@pytest.mark.skipif(not STOCK.is_file(), reason="no stock KiCad models here")
def test_a_stock_step_model_reads_to_size_and_fits():
    m = modelgeom.load(STOCK)
    assert m.kind == "step"
    assert m.box[:2] == pytest.approx((-0.8, -0.4), abs=0.01)
    assert m.box[3:5] == pytest.approx((0.8, 0.4), abs=0.01)
    pads = _smd(("1", -0.825, 0, 0.8, 0.95), ("2", 0.825, 0, 0.8, 0.95))
    assert cmf.fit_model(m, Z, ONE, Z, False, pads) == []
    assert _kinds(cmf.fit_model(m, Z, ONE, (0, 0, 90), False, pads)) \
        == ["model_rotation"]


def _board(tmp_path, model_path, offset="0 0 0", hide=""):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text(f"""(kicad_pcb (version 20241229) (generator "t")
 (general (thickness 1.6))
 (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
 (gr_rect (start 90 90) (end 110 110) (layer "Edge.Cuts") (stroke (width 0.1)))
 (footprint "t:HDR" (layer "F.Cu") (at 100 100 90)
  (property "Reference" "J1" (at 0 -2 0))
  (pad "1" thru_hole circle (at 0 0 90) (size 1.7 1.7) (drill 1.0) (layers "*.Cu"))
  (pad "2" thru_hole circle (at 0 2.54 90) (size 1.7 1.7) (drill 1.0) (layers "*.Cu"))
  (pad "3" thru_hole circle (at 0 5.08 90) (size 1.7 1.7) (drill 1.0) (layers "*.Cu"))
  (model "{model_path}" {hide}(offset (xyz {offset})) (scale (xyz 1 1 1))
   (rotate (xyz 0 0 0)))
 )
)
""", encoding="utf-8")
    return pcb


def test_check_reports_a_board_part(tmp_path):
    wrl = _wrl(tmp_path / "hdr.wrl", HDR)
    payload, _ = cmf.run(["--pcb", str(_board(tmp_path, wrl))])
    assert payload["status"] == "pass" and payload["checked"] == 1
    payload, _ = cmf.run(["--pcb", str(_board(tmp_path, wrl, "0 1.27 0"))])
    (v,) = payload["violations"]
    assert (v["kind"], v["refs"], v["pos"]) == ("model_offset", ["J1"], [100, 100])
    assert v["fit"]["offset"] == pytest.approx([0, 0, 0], abs=0.03)
    assert "(offset (xyz " in v["fix"]


def test_a_sunk_model_is_in_the_board(tmp_path):
    wrl = _wrl(tmp_path / "hdr.wrl", HDR)
    payload, _ = cmf.run(["--pcb", str(_board(tmp_path, wrl, "0 0 -1"))])
    assert [v["kind"] for v in payload["violations"]] == ["model_in_board"]


def test_hidden_and_missing_models_are_skipped(tmp_path):
    wrl = _wrl(tmp_path / "hdr.wrl", HDR)
    payload, _ = cmf.run(["--pcb", str(_board(tmp_path, wrl, "0 1.27 0",
                                              hide="(hide yes) "))])
    assert payload["status"] == "pass" and payload["hidden"] == 1
    payload, _ = cmf.run(["--pcb", str(_board(tmp_path, tmp_path / "gone.wrl"))])
    assert payload["status"] == "pass" and payload["missing"]


# ------------------------------------------- lib_pull's fit on import

# a SOT-23 footprint as easyeda2kicad writes it (legacy form), file frame
SOT_MOD = '''(module easyeda2kicad:SOT-23 (layer F.Cu) (tedit 5DC5F6A4)
\t(pad 1 smd rect (at -0.95 1.1 0) (size 0.6 0.7) (layers F.Cu F.Paste F.Mask))
\t(pad 2 smd rect (at 0.95 1.1 0) (size 0.6 0.7) (layers F.Cu F.Paste F.Mask))
\t(pad 3 smd rect (at 0 -1.1 0) (size 0.6 0.7) (layers F.Cu F.Paste F.Mask))
\t(model "{path}"
\t\t(offset (xyz {off}))
\t\t(scale (xyz {scale}))
\t\t(rotate (xyz {rot}))
\t)
)
'''


def _lib(tmp_path, off="0.000 0.000 0.000", rot="0 0 0", scale="1 1 1",
         path=None):
    """A library like lib_pull's: aiee.pretty with one footprint whose model
    is in aiee.3dshapes beside it."""
    pretty, shapes = tmp_path / "aiee.pretty", tmp_path / "aiee.3dshapes"
    pretty.mkdir()
    shapes.mkdir()
    wrl = _wrl(shapes / "SOT-23.wrl", SOT)
    fp = pretty / "SOT-23.kicad_mod"
    fp.write_text(SOT_MOD.format(path=path or wrl, off=off, rot=rot,
                                 scale=scale), encoding="utf-8")
    return fp, wrl


def _xf(fp):
    """(offset, scale, rotate) of the footprint's model as written."""
    import sexpdata
    (m,) = cmf._models(sexpdata.loads(fp.read_text(encoding="utf-8")))
    return m[1:4]


@pytest.mark.parametrize("off,rot", [("1.0 0.0 0.0", "0 0 0"),
                                     ("0 -0.8 0", "0 0 0"),
                                     ("0 0 0", "0 0 90"),
                                     ("0.6 0 0", "0 0 180")])
def test_an_imported_footprints_model_is_moved_onto_its_pads(tmp_path, off, rot):
    fp, wrl = _lib(tmp_path, off, rot)
    rep = cmf.fit_footprint(fp)
    assert rep["changed"]
    (row,) = rep["models"]
    assert row["fixed"] and not row.get("left")
    offset, scale, rotate = _xf(fp)
    assert offset[:2] == pytest.approx((0, 0), abs=0.13)
    assert rotate[2] % 360 == 0
    assert cmf.fit_model(modelgeom.load(wrl), offset, scale, rotate, False,
                         SOT_PADS) == []
    # the rest of the file is as it was, and a second run changes nothing
    text = fp.read_text(encoding="utf-8")
    assert text.count("(pad ") == 3 and "(tedit 5DC5F6A4)" in text
    assert not cmf.fit_footprint(fp)["changed"]
    assert fp.read_text(encoding="utf-8") == text


def test_a_model_on_its_pads_is_left_byte_for_byte(tmp_path):
    fp, _ = _lib(tmp_path)
    text = fp.read_text(encoding="utf-8")
    assert not cmf.fit_footprint(fp)["changed"]
    assert fp.read_text(encoding="utf-8") == text


def test_scale_and_float_are_fitted_too(tmp_path):
    fp, _ = _lib(tmp_path, off="0 0 0.5", scale="1 1 1.5")
    assert sorted(cmf.fit_footprint(fp)["models"][0]["fixed"]) == [
        "model_floats", "model_scale"]
    offset, scale, _ = _xf(fp)
    assert scale == (1, 1, 1) and offset[2] == pytest.approx(0, abs=0.01)


def test_a_portable_path_finds_the_model_beside_the_library(tmp_path):
    fp, _ = _lib(tmp_path, "1.0 0 0",
                 path="${KIPRJMOD}/../lib/aiee.3dshapes/SOT-23.wrl")
    assert cmf.fit_footprint(fp)["changed"]
    fp.write_text(fp.read_text(encoding="utf-8").replace("SOT-23.wrl",
                                                         "gone.wrl"))
    assert cmf.fit_footprint(fp)["models"][0]["skipped"] == "no model file"


def test_a_wrong_model_is_left_and_listed(tmp_path):
    fp, _ = _lib(tmp_path)
    # test_a_wrong_model_is_unmatched's big three-pad part
    text = fp.read_text(encoding="utf-8").replace("(size 0.6 0.7)", "(size 1 1.2)")
    for a, b in (("-0.95 1.1", "-4 0"), ("0.95 1.1", "4 0"), ("0 -1.1", "0 5")):
        text = text.replace(f"(at {a} 0)", f"(at {b} 0)")
    fp.write_text(text, encoding="utf-8")
    rep = cmf.fit_lib(fp.parent)
    assert rep["changed"] == 0
    assert [h["kind"] for h in rep["left"]] == ["model_unmatched"]
    assert fp.read_text(encoding="utf-8") == text


def test_lib_pull_fits_the_pulled_footprints_only(tmp_path):
    import lib_pull
    fp, _ = _lib(tmp_path, "1.0 0 0")
    other = fp.with_name("OTHER.kicad_mod")
    other.write_text(fp.read_text(encoding="utf-8"), encoding="utf-8")
    rep = lib_pull._model_fit(fp.parent, ["SOT-23"], dry_run=False)
    assert rep["changed"] == 1
    assert [f["footprint"] for f in rep["fixed"]] == ["SOT-23"]
    assert _xf(other)[0] == (1.0, 0.0, 0.0)


# ------------------------------------------- stated mounting height (#1191)

# the 1x3 header's body raised on its pins to 5 mm (a standoff part, minuet
# U1's shape): underside at z 5, lead tips 3 mm below the board top
RAISED = HDR[:3] + [(-1.27, -6.35, 5.0, 1.27, 1.27, 8.0)]


def _heights(tmp_path, **entry):
    import json
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"mechanical": {"mount_heights": {"J1": entry}}}))
    return str(f)


def test_a_model_off_its_stated_mount_height_is_found(tmp_path):
    pcb = _board(tmp_path, _wrl(tmp_path / "r.wrl", RAISED))
    payload, _ = cmf.run(["--pcb", str(pcb), "--constraints", _heights(
        tmp_path, height_mm=6.0, datum="body_underside", tol_mm=0.3,
        source="drawing: 6 mm spacer")])
    (v,) = payload["violations"]
    assert (v["kind"], v["severity"], v["refs"]) == \
        ("model_mount_height", "error", ["J1"])
    assert v["measured_mm"] == pytest.approx(5.0, abs=0.01)
    assert v["height_mm"] == 6.0 and v["datum"] == "body_underside"
    payload, _ = cmf.run(["--pcb", str(pcb), "--constraints", _heights(
        tmp_path, height_mm=0.8, datum="lead_protrusion", tol_mm=0.2,
        source="drawing")])
    (v,) = payload["violations"]
    assert v["kind"] == "model_mount_height"
    assert v["measured_mm"] == pytest.approx(1.4, abs=0.01)


def test_a_model_at_its_stated_mount_height_or_unstated_is_quiet(tmp_path):
    pcb = _board(tmp_path, _wrl(tmp_path / "r.wrl", RAISED))
    payload, _ = cmf.run(["--pcb", str(pcb)])
    assert payload["status"] == "pass" and "mount_heights_ok" not in payload
    for datum, h in (("body_underside", 5.2), ("lead_protrusion", 1.4)):
        payload, _ = cmf.run(["--pcb", str(pcb), "--constraints", _heights(
            tmp_path, height_mm=h, datum=datum, tol_mm=0.3, source="drawing")])
        assert payload["status"] == "pass", payload["violations"]
        assert payload["mount_heights_ok"] == ["J1"]
    # no model on the board for it, or a model with no flat underside: listed
    payload, _ = cmf.run(["--pcb", str(_board(tmp_path, tmp_path / "gone.wrl")),
                          "--constraints", _heights(
                              tmp_path, height_mm=5, source="drawing")])
    assert payload["status"] == "pass" and "J1" in payload[
        "mount_heights_not_judged"]
    # a body with no flat underside above the seating band (a sloped one)
    tri = [[(0, 0, 0.0), (4, 0, 3.0), (0, 4, 3.0)],
           [(4, 0, 3.0), (4, 4, 6.0), (0, 4, 3.0)]]
    assert cmf.body_underside(tri) is None


def test_a_malformed_mount_height_is_an_error(tmp_path):
    for bad in ({"height_mm": "tall", "source": "d"},
                {"height_mm": 5, "datum": "top", "source": "d"},
                {"height_mm": 5}):
        with pytest.raises(cmf.checklib.CheckError):
            cmf.mount_heights({"mechanical": {"mount_heights": {"J1": bad}}})


# ------------------------------------------- Kelvin sense tabs (#612)

def _kelvin_board(tmp_path, model_path, tab_layers='"F.Cu"'):
    """An 0805-ish Kelvin resistor: two soldered terminals and two sense
    tabs beside them. KiCad's R_0805_Kelvin draws the tabs as bare copper
    under the mask (layers F.Cu only): no lead lands there."""
    pcb = tmp_path / "k.kicad_pcb"
    pad = '(pad "{n}" smd rect (at {x} {y}) (size {w} {h}) (layers {L}))'
    pads = [pad.format(n=1, x=-1.45, y=0, w=0.9, h=1.7, L='"F.Cu" "F.Paste" "F.Mask"'),
            pad.format(n=2, x=1.45, y=0, w=0.9, h=1.7, L='"F.Cu" "F.Paste" "F.Mask"'),
            pad.format(n=3, x=-1.45, y=-1.1, w=0.5, h=0.4, L=tab_layers),
            pad.format(n=4, x=1.45, y=-1.1, w=0.5, h=0.4, L=tab_layers)]
    pcb.write_text(f"""(kicad_pcb (version 20241229) (generator "t")
 (general (thickness 1.6))
 (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
 (gr_rect (start 90 90) (end 110 110) (layer "Edge.Cuts") (stroke (width 0.1)))
 (footprint "t:R_Kelvin" (layer "F.Cu") (at 100 100)
  (property "Reference" "R1" (at 0 -3 0))
  {chr(10).join("  " + p for p in pads)}
  (model "{model_path}" (offset (xyz 0 0 0)) (scale (xyz 1 1 1))
   (rotate (xyz 0 0 0)))
 )
)
""", encoding="utf-8")
    return pcb


def _fp(pcb):
    return next(k for k in cmf.sexpdata.loads(pcb.read_text())
                if isinstance(k, list) and cmf._tok(k[0]) == "footprint")


def test_bare_copper_sense_tabs_are_not_fitted(tmp_path):
    """Planted: the chip's model sits on its two soldered terminals; the
    bare sense tabs beside them used to pull the fit off them and report a
    model_offset on a correct part (slid 0.45 mm onto the tabs)."""
    wrl = _wrl(tmp_path / "chip.wrl", CHIP)
    pcb = _kelvin_board(tmp_path, wrl)
    payload, _ = cmf.run(["--pcb", str(pcb)])
    assert payload["checked"] == 1 and payload["violations"] == []
    assert [n for n, _, _ in cmf._pads(_fp(pcb), 0.0)] == ["1", "2"]


def test_a_sense_tab_with_paste_is_still_a_pad(tmp_path):
    """Twin: tabs opened for paste and mask are pads a lead lands on; and
    with bare tabs a model off its terminals is still found."""
    wrl = _wrl(tmp_path / "chip.wrl", CHIP)
    pasted = _kelvin_board(tmp_path, wrl, '"F.Cu" "F.Paste" "F.Mask"')
    assert [n for n, _, _ in cmf._pads(_fp(pasted), 0.0)] == ["1", "2", "3", "4"]
    masked = _kelvin_board(tmp_path, wrl, '"F.Cu" "F.Mask"')
    assert [n for n, _, _ in cmf._pads(_fp(masked), 0.0)] == ["1", "2", "3", "4"]
    bare = cmf._pads(_fp(_kelvin_board(tmp_path, wrl)), 0.0)
    found = cmf.fit_model(_mesh(tmp_path, CHIP), (0.6, 0.0, 0.0), ONE, Z,
                          False, bare)
    assert _kinds(found) == ["model_offset"]


# ------------------------------------------- a custom pad's drawn shape

# a TO-263: two leads and a tab whose pad EasyEDA draws as a polygon round a
# 0.005 mm anchor
DPAK = [(-2.9, -8.0, 0.0, -2.1, -5.0, 0.2), (2.1, -8.0, 0.0, 2.9, -5.0, 0.2),
        (-5.0, 0.0, 0.0, 5.0, 8.0, 0.2), (-5.0, -2.0, 0.3, 5.0, 7.0, 4.5)]


def _dpak_board(tmp_path, off=0.0, angle=0):
    # a pad's polygon turns with the pad's own angle, which includes `angle`
    poly = " ".join(f"(xy {x} {y})" for x, y in
                    ((-4.2, -5.1), (4.2, -5.1), (4.2, 5.1), (-4.2, 5.1)))
    lay = '(layers "F.Cu" "F.Paste" "F.Mask")'
    pcb = tmp_path / "d.kicad_pcb"
    pcb.write_text(f"""(kicad_pcb (version 20241229) (generator "t")
 (general (thickness 1.6))
 (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
 (gr_rect (start 80 80) (end 120 120) (layer "Edge.Cuts") (stroke (width 0.1)))
 (footprint "t:TO-263" (layer "F.Cu") (at 100 100 {angle})
  (property "Reference" "Q1" (at 0 -3 0))
  (pad "1" smd rect (at -2.5 6.5 {angle}) (size 1.6 4) {lay})
  (pad "3" smd rect (at 2.5 6.5 {angle}) (size 1.6 4) {lay})
  (pad "2" smd custom (at 0 -4 {angle + 90}) (size 0.005 0.005) {lay}
   (options (clearance outline) (anchor circle))
   (primitives (gr_poly (pts {poly}) (width 0.1) (fill yes))))
  (model "{_wrl(tmp_path / 'dpak.wrl', DPAK)}" (offset (xyz {off} 0 0))
   (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))
 )
)
""", encoding="utf-8")
    return pcb


@pytest.mark.parametrize("angle", [0, 90])
def test_a_custom_pad_is_its_drawn_shape(tmp_path, angle):
    """Planted: hc-power Q1 sits on its pads, and the check read its tab pad
    as the 0.005 mm anchor and asked for a 4.2 mm slide."""
    pcb = _dpak_board(tmp_path, angle=angle)
    payload, _ = cmf.run(["--pcb", str(pcb)])
    assert payload["checked"] == 1 and payload["violations"] == []
    tab = {n: p for n, _, p in cmf._pads(_fp(pcb), angle)}["2"].bounds
    assert tab == pytest.approx((-5.15, -8.25, 5.15, 0.25), abs=0.01)


# a SOT-89: three leads, the middle one's tab under and past the body
SOT89 = [(-2.25, y - 0.2, 0.0, -0.75, y + 0.2, 0.2) for y in (-1.5, 0.0, 1.5)] \
    + [(-0.75, -0.65, 0.0, 1.25, 0.65, 0.2), (1.25, -0.8, 0.0, 1.75, 0.8, 0.2),
       (-1.25, -2.25, 0.05, 1.25, 2.25, 1.5)]


@pytest.mark.parametrize("off, kinds", [(0.0, []), (1.0, ["model_offset"])])
def test_a_body_over_a_drawn_tab_pad_is_no_lead(tmp_path, off, kinds):
    """Planted: KiCad's SOT-89-3, right on its pads. Its tab pad's drawn size
    let the body's underside count as a lead, and a half turn then won."""
    import shapely
    tab = shapely.union_all([shapely.box(-2.6, -0.45, -1.125, 0.45),
                             shapely.box(-1.125, -0.8665, 2.0, 0.8665)])
    pads = [cmf._Pad((n, False, p)) for n, p in (
        ("1", shapely.box(-2.6, -1.95, -1.3, -1.05)), ("2", tab),
        ("3", shapely.box(-2.6, 1.05, -1.3, 1.95)))]
    pads[1].anchor = shapely.box(-2.6, -0.45, -1.125, 0.45)
    found = cmf.fit_model(_mesh(tmp_path, SOT89), (off, 0, 0), ONE, Z, False, pads)
    assert _kinds(found) == kinds


def test_a_model_off_a_custom_pad_is_still_found(tmp_path):
    payload, _ = cmf.run(["--pcb", str(_dpak_board(tmp_path, off=2.0))])
    assert [v["kind"] for v in payload["violations"]] == ["model_offset"]


# ------------------------------- the ordered part's height and case (#1592)

def _parts(tmp_path, height=None, package="Plugin,P=2.54mm", attr="Height",
           refdes=("J1",), lcsc="C1234"):
    import json
    attrs = [{"name": "Pitch", "value": "2.54mm"}]
    if height is not None:
        attrs.append({"name": attr, "value": height})
    row = {"lcsc": lcsc, "mpn": "HDR-3", "package": package,
           "attributes": attrs}
    if refdes:
        row["refdes"] = list(refdes)
    f = tmp_path / "parts.json"
    f.write_text(json.dumps({"parts": [row]}), encoding="utf-8")
    return f


def test_a_model_taller_than_the_ordered_part_is_warned(tmp_path):
    # HDR's top stands 8.5 mm above the board
    pcb = _board(tmp_path, _wrl(tmp_path / "hdr.wrl", HDR))
    _parts(tmp_path, "11.5mm", attr="Height Above Board")
    payload, _ = cmf.run(["--pcb", str(pcb)])
    (v,) = payload["violations"]
    assert (v["kind"], v["severity"], v["refs"]) == \
        ("model_height_mismatch", "warning", ["J1"])
    assert v["measured_mm"] == pytest.approx(8.5, abs=0.01)
    assert v["height_mm"] == 11.5 and v["height_attr"] == "Height Above Board"
    assert "11.5 mm" in v["msg"] and "as ordered" in v["fix"]
    assert payload["part_heights_judged"] == 1


@pytest.mark.parametrize("height", ["8.5mm", "8.3mm", "8.0mm~8.7mm",
                                    "8.7mm(Max)"])
def test_a_model_at_the_ordered_height_is_quiet(tmp_path, height):
    pcb = _board(tmp_path, _wrl(tmp_path / "hdr.wrl", HDR))
    _parts(tmp_path, height)
    payload, _ = cmf.run(["--pcb", str(pcb)])
    assert payload["status"] == "pass", payload["violations"]
    assert payload["part_heights_judged"] == 1


def test_no_stated_height_or_no_parts_json_is_not_judged(tmp_path):
    pcb = _board(tmp_path, _wrl(tmp_path / "hdr.wrl", HDR))
    payload, _ = cmf.run(["--pcb", str(pcb)])
    assert payload["status"] == "pass" and "parts_json" not in payload
    # a header's insulation height is its plastic, not the part's top
    _parts(tmp_path, "2.5mm", attr="Insulation Height")
    payload, _ = cmf.run(["--pcb", str(pcb)])
    assert payload["status"] == "pass"
    assert payload["part_heights_unstated"] == 1


def test_the_row_is_found_by_the_footprints_lcsc_field(tmp_path):
    pcb = _board(tmp_path, _wrl(tmp_path / "hdr.wrl", HDR))
    text = pcb.read_text().replace(
        '(property "Reference" "J1" (at 0 -2 0))',
        '(property "Reference" "J1" (at 0 -2 0))\n'
        '  (property "LCSC" "C1234" (at 0 0 0))')
    pcb.write_text(text)
    (tmp_path / "parts").mkdir()
    parts = _parts(tmp_path / "parts", "12mm", refdes=())
    for given in ([], ["--parts", str(parts.parent)], ["--parts", str(parts)]):
        payload, _ = cmf.run(["--pcb", str(pcb)] + given)
        assert [v["kind"] for v in payload["violations"]] == \
            ["model_height_mismatch"]


def test_a_model_named_for_another_chip_case_is_warned(tmp_path):
    wrl = _wrl(tmp_path / "C_0402_1005Metric.wrl", HDR)
    pcb = _board(tmp_path, wrl)
    _parts(tmp_path, package="0603")
    payload, _ = cmf.run(["--pcb", str(pcb)])
    (v,) = payload["violations"]
    assert (v["kind"], v["model_case"], v["part_case"]) == \
        ("model_case_mismatch", "0402", "0603")
    _parts(tmp_path, package="0402")
    assert cmf.run(["--pcb", str(pcb)])[0]["status"] == "pass"


@pytest.mark.parametrize("text, case", [
    ("C_0201_0603Metric.wrl", "0201"), ("R_0603_1608Metric.step", "0603"),
    ("C0805.wrl", "0805"), ("0402", "0402"), ("SOT-23", None),
    ("CASE-A-3216-18(mm)", None), ("SMD,P=0.5mm", None),
    ("R_0402_0603.wrl", None), ("LQFP-48(7x7)", None)])
def test_chip_case_names_one_case_or_none(text, case):
    assert cmf.chip_case(text) == case


def test_a_parts_path_given_that_holds_none_judges_no_height(tmp_path):
    """verify_all passes ws/parts/parts.json before P2 writes it: the check
    runs as without --parts (the dryrun's verify gate errored, #1592)."""
    pcb = _board(tmp_path, _wrl(tmp_path / "hdr.wrl", HDR))
    for given in (tmp_path / "nope.json", tmp_path / "parts" / "parts.json"):
        rep, _ = cmf.run(["--pcb", str(pcb), "--parts", str(given)])
        assert "parts_json" not in rep
        assert not any(v.get("kind") in ("model_height_mismatch",
                                       "model_case_mismatch")
                       for v in rep["violations"])

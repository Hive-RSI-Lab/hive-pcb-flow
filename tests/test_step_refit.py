"""step_refit: a library part's STEP stands where its WRL stands (#1657).

The part drawn here is an L (its quarter turns all differ) with a round post
whose rim is one full-circle edge, so its one vertex says nothing of the
post's far side."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
for _p in (SCRIPTS, SCRIPTS / "lib"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import check_model_fit as cmf  # noqa: E402
import step_refit as sr  # noqa: E402

L = [(0, 0), (6, 0), (6, 2), (2, 2), (2, 3), (0, 3)]   # mm
POST = (4.5, 1.0, 3.0)      # centre and radius: it bulges past the L in y
TOP = 1.5


def _corners():
    return [(float(x), float(y), z) for z in (0.0, TOP) for x, y in L]


def _wrl(path: Path, size=1.0) -> Path:
    n = len(L)
    pts = _corners()
    rim = [(POST[0] + POST[2] * math.cos(t), POST[1] + POST[2] * math.sin(t), TOP)
           for t in np.linspace(0, math.tau, 48, endpoint=False)]
    faces = [range(n), range(n, 2 * n), range(2 * n, 2 * n + 48)] + [
        (i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
    p = ", ".join(" ".join(f"{v * size / 2.54:.6f}" for v in q) for q in pts + rim)
    f = ", ".join(",".join(map(str, q)) + ",-1" for q in faces)
    path.write_text("#VRML V2.0 utf8\nShape { geometry IndexedFaceSet {\n coord "
                    f"Coordinate {{ point [ {p} ] }}\n coordIndex [ {f} ]\n}} }}\n",
                    encoding="utf-8")
    return path


def _step(path: Path, turn=0, shift=(0, 0, 0), unit=1.0, extra="", origin="0., 0., 0.",
          rep_axis=3) -> Path:
    """The same part as a CAD tool writes it: CRLF, latin-1, and a top
    placement (#3) of its own in the shape representation."""
    c, s = [(1, 0), (0, 1), (-1, 0), (0, -1)][turn // 90]

    def put(p, by=shift):
        x, y, z = p
        return ", ".join(f"{v / unit:.9f}" for v in
                         (c * x - s * y + by[0], s * x + c * y + by[1], z + by[2]))
    rows = [f"#1 = CARTESIAN_POINT ( 'NONE',  ( {origin} ) ) ;",
            "#2 = DIRECTION ( 'NONE',  ( 0., 0., 1. ) ) ;",
            "#4 = DIRECTION ( 'NONE',  ( 1., 0., 0. ) ) ;",
            "#3 = AXIS2_PLACEMENT_3D ( 'NONE', #1, #2, #4 ) ;",
            f"#5 = ADVANCED_BREP_SHAPE_REPRESENTATION ( 'Gehäuse', ( #90, #{rep_axis} ), #6 ) ;",
            "#6 = ( LENGTH_UNIT ( ) NAMED_UNIT ( * ) SI_UNIT ( "
            + (".MILLI." if unit == 1 else "$") + ", .METRE. ) ) ;",
            "#7 = CARTESIAN_POINT ( 'uv',  ( 0.25, 0.5 ) ) ;"]
    for i, p in enumerate(_corners() + [(POST[0] + POST[2], POST[1], TOP)]):
        rows += [f"#{100 + i} = CARTESIAN_POINT ( 'NONE',  ( {put(p)} ) ) ;",
                 f"#{200 + i} = VERTEX_POINT ( 'NONE', #{100 + i} ) ;"]
    rows += [f"#300 = CARTESIAN_POINT ( 'NONE',  ( {put((POST[0], POST[1], TOP))} ) ) ;",
             "#301 = DIRECTION ( 'NONE',  ( 0., 0., 1. ) ) ;",
             f"#302 = DIRECTION ( 'NONE',  ( {float(c)}, {float(s)}, 0. ) ) ;",
             "#303 = AXIS2_PLACEMENT_3D ( 'NONE', #300, #301, #302 ) ;",
             f"#304 = CIRCLE ( 'NONE', #303, {POST[2] / unit} ) ;",
             "#305 = EDGE_CURVE ( 'NONE', #212, #212, #304, .T. ) ;"]
    path.write_bytes(("ISO-10303-21;\r\nDATA;\r\n" + "\r\n".join(rows) + extra
                      + "\r\nENDSEC;\r\nEND-ISO-10303-21;\r\n").encode("latin-1"))
    return path


def _pair(tmp_path, **kw):
    return _wrl(tmp_path / "p.wrl"), _step(tmp_path / "p.step", **kw)


def _line(step: Path, n: int) -> str:
    return next(x for x in step.read_text(encoding="latin-1").splitlines()
                if x.startswith(f"#{n} ="))


def test_the_box_takes_in_a_full_circles_far_side(tmp_path):
    pts, n = sr.step_points(sr._read(_step(tmp_path / "p.step")))
    assert n == 13
    assert pts.min(0) == pytest.approx([0, -2, 0]) and \
        pts.max(0) == pytest.approx([7.5, 4, 1.5])


def test_an_arcs_box_stops_at_its_ends():
    """A quarter arc from +x to +y reaches neither -x nor -y; the same edge
    against the circle's sense is the other three quarters."""
    head = ("#1=CARTESIAN_POINT('',(0.,0.,0.));#2=DIRECTION('',(0.,0.,1.));"
            "#3=DIRECTION('',(1.,0.,0.));#4=AXIS2_PLACEMENT_3D('',#1,#2,#3);"
            "#5=CIRCLE('',#4,2.);#6=CARTESIAN_POINT('',(2.,0.,0.));"
            "#7=CARTESIAN_POINT('',(0.,2.,0.));#8=VERTEX_POINT('',#6);"
            "#9=VERTEX_POINT('',#7);#10=EDGE_CURVE('',#8,#9,#5,.%s.);")
    low = {s: sr.step_points(head % s)[0].min(0).round(6).tolist() for s in "TF"}
    assert low == {"T": [0, 0, 0], "F": [-2, -2, 0]}


@pytest.mark.parametrize("kind", ["SURFACE_CURVE", "SEAM_CURVE", "INTERSECTION_CURVE"])
def test_a_circle_written_with_its_surfaces_is_still_a_circle(tmp_path, kind):
    """Planted: OpenCASCADE wraps an edge's circle this way, and a 12.5 mm
    disc measured 6.25 mm wide."""
    f = _step(tmp_path / "p.step")
    plain = sr.step_points(sr._read(f))[0]
    text = sr._read(f).replace(
        "#212, #212, #304, .T. ) ;",
        f"#212, #212, #306, .T. ) ;\r\n#306 = {kind} ( 'rim', #304, ( #307, #308 ), "
        ".PCURVE_S1. ) ;")
    assert kind in text
    assert np.allclose(sr.step_points(text)[0], plain)


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
@pytest.mark.parametrize("unit", [1.0, 1000.0])
def test_a_step_elsewhere_is_moved_onto_its_wrl(tmp_path, turn, unit):
    wrl, step = _pair(tmp_path, turn=turn, shift=(1.33, 4.96, -1.25), unit=unit)
    row = sr.refit(wrl, step)
    assert row["state"] == "off" and row["turn"] == -turn % 360
    want, _ = sr.step_points(sr._read(_step(tmp_path / "want.step")))
    got, _ = sr.step_points(sr._read(step))
    assert got[:13] == pytest.approx(want[:13], abs=1e-3)
    # the post's own axes turned with it
    x = [float(v) for v in _line(step, 302).split("( ")[-1].split(" )")[0].split(",")]
    assert x == pytest.approx([1, 0, 0], abs=1e-9)
    # a second run finds nothing and writes nothing
    raw = step.read_bytes()
    assert sr.refit(wrl, step) == {"state": "ok"} and step.read_bytes() == raw


def test_the_representations_own_placement_and_the_bytes_are_left_alone(tmp_path):
    wrl, step = _pair(tmp_path, turn=90, shift=(3, 0, 0))
    before = {n: _line(step, n) for n in (1, 2, 3, 4, 5, 6, 7)}
    sr.refit(wrl, step)
    assert {n: _line(step, n) for n in before} == before
    raw = step.read_bytes()
    assert raw.count(b"\r\n") == raw.count(b"\n") and "Gehäuse".encode("latin-1") in raw


def test_a_placement_shared_with_the_body_is_refused(tmp_path):
    """#303 places the post: moving it would move the placement too."""
    wrl, step = _pair(tmp_path, shift=(3, 0, 0), extra="\r\n#310 = "
                      "AXIS2_PLACEMENT_3D ( 'NONE', #1, #301, #302 ) ;")
    raw = step.read_bytes()
    with pytest.raises(sr.RefitError, match="shares a point"):
        sr.refit(wrl, step)
    assert step.read_bytes() == raw


def test_a_top_placement_off_the_origin_is_refused(tmp_path):
    wrl, step = _pair(tmp_path, origin="5., 0., 0.")
    with pytest.raises(sr.RefitError, match="isn't at the origin"):
        sr.compare(wrl, step)


def test_another_body_and_an_assembly_are_left(tmp_path):
    step = _step(tmp_path / "p.step", shift=(3, 0, 0))
    raw = step.read_bytes()
    big = _wrl(tmp_path / "big.wrl", size=1.2)
    assert sr.refit(big, step)["state"] == "other"
    wrl, asm = _pair(tmp_path, shift=(3, 0, 0),
                     extra="\r\n#400 = MAPPED_ITEM ( 'NONE', #401, #402 ) ;")
    got = sr.refit(wrl, asm)
    assert got["state"] == "other" and "assembly" in got["msg"]
    assert b"3.000000000" in raw and asm.read_bytes().count(b"MAPPED_ITEM") == 1


def test_a_dry_run_reports_and_writes_nothing(tmp_path):
    wrl, step = _pair(tmp_path, shift=(0, 0, -0.65))
    raw = step.read_bytes()
    row = sr.refit(wrl, step, dry_run=True)
    assert (row["off_mm"], row["shift_mm"]) == (0.65, [0, 0, 0.65])
    assert step.read_bytes() == raw


# ------------------------------------------------- a library, and lib_pull

def _lib(tmp_path, names=("A", "B"), **kw) -> Path:
    pretty, shapes = tmp_path / "aiee.pretty", tmp_path / "aiee.3dshapes"
    pretty.mkdir()
    shapes.mkdir()
    for n in names:
        _wrl(shapes / f"{n}.wrl")
        _step(shapes / f"{n}.step", **kw)
        (pretty / f"{n}.kicad_mod").write_text(
            f'(footprint "{n}" (layer "F.Cu")\n (model "${{KIPRJMOD}}/../lib/aiee.3dshapes/'
            f'{n}.wrl" (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0))))\n',
            encoding="utf-8")
    return pretty


def test_only_the_named_footprints_steps_are_moved(tmp_path):
    pretty = _lib(tmp_path, shift=(2, 0, 0))
    other = tmp_path / "aiee.3dshapes" / "B.step"
    raw = other.read_bytes()
    rep = sr.refit_lib(pretty, ["A"])
    assert (rep["checked"], [r["model"] for r in rep["refitted"]], rep["left"]) == \
        (1, ["A.step"], [])
    assert other.read_bytes() == raw


@pytest.mark.parametrize("lib", ["aiee", "stock"])  # its own library, or a sibling
def test_a_step_a_footprint_names_itself_is_left(tmp_path, lib):
    pretty = _lib(tmp_path, ("A",), shift=(2, 0, 0))
    a = pretty / "A.kicad_mod"
    (tmp_path / f"{lib}.pretty").mkdir(exist_ok=True)
    (tmp_path / f"{lib}.pretty" / "C.kicad_mod").write_text(
        a.read_text(encoding="utf-8").replace("A.wrl", "A.step"), encoding="utf-8")
    raw = (tmp_path / "aiee.3dshapes" / "A.step").read_bytes()
    rep = sr.refit_lib(pretty)
    assert not rep["refitted"] and "names the STEP itself" in rep["left"][0]["msg"]
    assert (tmp_path / "aiee.3dshapes" / "A.step").read_bytes() == raw


def test_the_cli_reports_moves_and_then_passes(tmp_path, capsys):
    pretty = _lib(tmp_path, shift=(2, 0, 0))
    assert sr.main(["--lib", str(pretty), "--dry-run"]) == 1
    assert sr.main(["--lib", str(pretty)]) == 0
    capsys.readouterr()
    assert sr.main(["--lib", str(pretty), "--dry-run"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert (rep["status"], rep["checked"], rep["refitted"]) == ("pass", 2, [])
    assert sr.main(["--lib", str(tmp_path / "none.pretty")]) == 2


def _pull(tmp_path, monkeypatch, *flags):
    """lib_pull's main on a part already in the library, no network."""
    import lib_pull
    lib = tmp_path / "lib"
    lib.mkdir()
    _lib(lib, ("A",), shift=(2, 0, 0))
    monkeypatch.setattr(lib_pull, "_pull_all", lambda *a, **k: (
        [{"lcsc": "C1", "status": "ok", "footprints": [{"name": "A"}]}], 0))
    monkeypatch.setattr(lib_pull, "_restore_models", lambda *a, **k: None)
    out = tmp_path / "r.json"
    lib_pull.main(["--lcsc", "C1", "--out-dir", str(lib), "--lib-name", "aiee",
                   "--no-model-fit", "--no-autofix", "--no-refdes-norm",
                   "--no-pin-types", "--out", str(out), *flags])
    return json.loads(out.read_text(encoding="utf-8"))["step_refit"]


def test_lib_pull_moves_the_step_unless_told_not_to(tmp_path, monkeypatch):
    rep = _pull(tmp_path, monkeypatch)
    assert [r["off_mm"] for r in rep["refitted"]] == [2.0]


def test_lib_pull_can_skip_it(tmp_path, monkeypatch):
    assert _pull(tmp_path, monkeypatch, "--no-step-refit") is None


# ------------------------------------------------- the board (check_model_fit)

def _twins(wrl, *refs):
    facts: dict = {}
    return cmf.step_twins({wrl: ["m/p.wrl", [1, 2], "F.Cu", list(refs)]}, facts), facts


def test_a_board_whose_step_stands_elsewhere_fails_once_per_model(tmp_path):
    wrl, _ = _pair(tmp_path, shift=(1.33, 4.96, 0))
    (v,), facts = _twins(wrl, "Q2", "Q1")
    assert (v["kind"], v["severity"], v["refs"]) == \
        ("model_step_off", "error", ["Q1", "Q2"])
    assert v["off_mm"] == pytest.approx(5.135, abs=0.01) and "step_refit.py" in v["fix"]
    assert facts["steps_checked"] == 1


def test_the_whole_check_reads_the_twin(tmp_path):
    wrl, _ = _pair(tmp_path, shift=(3, 0, 0))
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text(f"""(kicad_pcb (version 20241229) (generator "t")
 (general (thickness 1.6)) (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
 (gr_rect (start 90 90) (end 110 110) (layer "Edge.Cuts") (stroke (width 0.1)))
 (footprint "t:P" (layer "F.Cu") (at 100 100) (property "Reference" "U1" (at 0 -2 0))
  (pad "1" smd rect (at 3 -1) (size 6 6) (layers "F.Cu"))
  (model "{wrl}" (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))))
""", encoding="utf-8")
    payload, _ = cmf.run(["--pcb", str(pcb)])
    assert "model_step_off" in [v["kind"] for v in payload["violations"]]


def test_a_small_shift_a_missing_twin_and_the_stock_library_are_quiet(tmp_path, monkeypatch):
    wrl, step = _pair(tmp_path, shift=(0.1, 0, 0))
    assert _twins(wrl, "U1")[0] == []
    _step(step, shift=(3, 0, 0))
    assert _twins(wrl, "U1")[0]
    monkeypatch.setattr(cmf, "stock_dirs", lambda: [tmp_path])
    assert _twins(wrl, "U1")[0] == []
    monkeypatch.setattr(cmf, "stock_dirs", lambda: [])
    step.write_text("not a step", encoding="utf-8")
    got, facts = _twins(wrl, "U1")
    assert got == [] and "p.step" in facts["step_not_judged"]
    step.unlink()
    assert _twins(wrl, "U1") == ([], {})

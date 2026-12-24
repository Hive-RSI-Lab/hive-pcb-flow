"""`render.py --ray`: the ray-traced picture of each view (lib/raytrace.py).

A stand-in for KRB-Renderer's krbr answers `serve`'s protocol, so these need
neither the program nor a graphics card. What it was asked lands in FAKE_LOG.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import env  # noqa: E402
import kc  # noqa: E402
import raytrace  # noqa: E402
import render  # noqa: E402

FAKE = """#!{py}
import json, os, sys
from pathlib import Path
from PIL import Image

def log(**k):
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(json.dumps(k) + "\\n")

board = Path(sys.argv[2])
log(args=sys.argv[1:], cwd=os.getcwd(), path=os.environ["PATH"],
    board=board.read_text(), files=sorted(str(p.relative_to(board.parent))
    for p in board.parent.rglob("*") if p.is_file()))
how = os.environ.get("FAKE_HOW", "")
if how == "no card":
    sys.exit("no Vulkan 1.3 device")
if how == "grainy":
    print("[ 1.970] warn  serve: no noise removal (libX.so.2: cannot open)",
          file=sys.stderr, flush=True)
print('ready {{"missing":0}}', flush=True)
for line in sys.stdin:
    view, w, h, spp, fit, up, turn, fov, out = line.rstrip("\\n").split(" ", 8)
    log(view=view, size=[int(w), int(h)], spp=int(spp), at=[fit, int(up), int(turn)])
    if how == "dies" and view == "bottom":
        sys.exit("lost the card")
    if how == "refuses":
        print("fail", view, "out of memory", flush=True)
        continue
    im = Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))
    im.putpixel((1, 1), (200, 100, 50, 255))
    im.save(out)
    print("done", view, spp, 5, 1, out, flush=True)
log(ended=True)
"""


@pytest.fixture
def krbr(tmp_path, monkeypatch):
    """The stand-in, found through HWDE_KRBR; returns what it was asked."""
    if sys.platform == "win32":
        pytest.skip("the stand-in is a script with a #! line")
    exe = tmp_path / "krbr"
    exe.write_text(FAKE.format(py=sys.executable), encoding="utf-8")
    exe.chmod(0o755)
    log = tmp_path / "asked.jsonl"
    monkeypatch.setenv("HWDE_KRBR", str(exe))
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setattr(kc, "render_env", lambda cli: (None, ""))
    return lambda: [json.loads(s) for s in log.read_text().splitlines()]


def _board(folder: Path, *models: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    pcb = folder / "b.kicad_pcb"
    pcb.write_text("(kicad_pcb " + " ".join(
        f'(footprint "F" (model "{m}"))' for m in models) + ")",
        encoding="utf-8")
    return pcb


def _draw(pcb: Path, views: list[str], out: Path, **k) -> list[dict]:
    out.mkdir(exist_ok=True)
    k = {"width": 8, "height": 6, "quality": "basic", **k}
    return raytrace.render(pcb, views, out, cli=Path("/kicad/bin/kicad-cli"), **k)


def test_every_view_has_an_angle():
    assert set(raytrace.ANGLES) == set(render.VIEWS)


def test_one_krbr_draws_every_view_on_paper(krbr, tmp_path):
    from PIL import Image
    pcb = _board(tmp_path / "board")
    out = tmp_path / "out"
    got = _draw(pcb, ["top", "iso"], out)
    assert [(r["view"], r["status"]) for r in got] == [("top_ray", "pass"),
                                                       ("iso_ray", "pass")]
    # nothing but the pictures is left behind
    assert sorted(p.name for p in out.iterdir()) == ["b_iso_ray.png", "b_top_ray.png"]
    im = Image.open(got[0]["path"])
    assert (im.mode, im.size) == ("RGB", (8, 6))
    assert im.getpixel((0, 0)) == raytrace.PAPER
    assert im.getpixel((1, 1)) == (200, 100, 50)
    start, top, iso, end = krbr()
    assert start["args"][0] == "serve" and "--transparent" in start["args"]
    # KiCad leaves out the parts marked "do not populate", so this does too
    assert "--include-dnp" not in start["args"]
    # it asks kicad-cli for the lettering, and only looks on PATH
    assert start["path"].split(os.pathsep)[0] == "/kicad/bin"
    assert top["at"] == ["fit", 90, 0] and iso["at"] == ["fit", 45, -45]
    assert top["spp"] == raytrace.SAMPLES["basic"] and top["size"] == [8, 6]
    assert end == {"ended": True}


def test_any_other_quality_is_the_fine_one(krbr, tmp_path):
    _draw(_board(tmp_path / "board"), ["top"], tmp_path / "out", quality="high")
    assert krbr()[1]["spp"] == raytrace.FINE


def test_a_wrl_is_read_away_from_the_step_beside_it(krbr, tmp_path):
    """krbr opens a STEP that lies beside the .wrl a footprint names; KiCad
    opens the .wrl, and LCSC's two can sit 35 mm apart."""
    lib = tmp_path / "board" / "lib"
    lib.mkdir(parents=True)
    for n in ("cage.wrl", "cage.step", "chip.step"):
        (lib / n).write_text(n, encoding="utf-8")
    pcb = _board(tmp_path / "board", "${KIPRJMOD}/lib/cage.wrl",
                 "${KIPRJMOD}/lib/chip.step", "${KIPRJMOD}/lib/gone.step")
    pcb.with_suffix(".kicad_pro").write_text("{}", encoding="utf-8")
    before = pcb.read_text()
    _draw(pcb, ["top"], tmp_path / "out")
    start = krbr()[0]
    assert start["files"] == ["b.kicad_pcb", "b.kicad_pro", "krbr.log",
                              "models/0/cage.wrl"]
    assert f'"{start["cwd"]}/models/0/cage.wrl"' in start["board"]
    assert f'"{lib}/chip.step"' in start["board"]         # found where it is
    assert '"${KIPRJMOD}/lib/gone.step"' in start["board"]    # left as written
    assert pcb.read_text() == before


def test_a_krbr_that_stops_fails_the_views_it_did_not_draw(krbr, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_HOW", "dies")
    got = _draw(_board(tmp_path / "board"), ["top", "bottom", "iso"], tmp_path / "out")
    assert [r["status"] for r in got] == ["pass", "error", "error"]
    assert "lost the card" in got[1]["stderr_tail"]
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["b_top_ray.png"]


@pytest.mark.parametrize("how, says", [("no card", "no Vulkan 1.3 device"),
                                       ("refuses", "out of memory")])
def test_what_krbr_says_is_passed_on(krbr, tmp_path, monkeypatch, how, says):
    monkeypatch.setenv("FAKE_HOW", how)
    got = _draw(_board(tmp_path / "board"), ["top"], tmp_path / "out")
    assert got[0]["status"] == "error" and says in got[0]["stderr_tail"]


def test_a_picture_drawn_without_the_denoiser_says_so(krbr, tmp_path, monkeypatch):
    """krbr draws on when the denoiser won't load, and the picture is grainy."""
    pcb = _board(tmp_path / "board")
    assert _draw(pcb, ["top"], tmp_path / "out")[0]["stderr_tail"] == ""
    monkeypatch.setenv("FAKE_HOW", "grainy")
    got = _draw(pcb, ["top"], tmp_path / "out")[0]
    assert (got["status"], got["stderr_tail"]) == (
        "pass", "no noise removal (libX.so.2: cannot open)")


def _main(pcb, out, monkeypatch, *args):
    """render.main with KiCad's own pictures left out."""
    monkeypatch.setattr(kc, "resolve_cli", lambda: Path("/kicad/bin/kicad-cli"))
    monkeypatch.setattr(render, "render_views", lambda pcb, views, out_dir, **k: (
        out_dir.mkdir(exist_ok=True),
        {"script": "render", "status": "pass",
         "outputs": [{"view": v, "status": "pass"} for v in views]})[1])
    rep = out.with_suffix(".json")
    rc = render.main([str(pcb), "--out-dir", str(out), "--out", str(rep), *args])
    return rc, json.loads(rep.read_text()) if rep.exists() else None


def test_ray_adds_a_picture_per_view_but_edge(krbr, tmp_path, monkeypatch):
    pcb = _board(tmp_path / "board")
    rc, rep = _main(pcb, tmp_path / "out", monkeypatch, "--views", "top,edge", "--ray")
    assert (rc, rep["status"]) == (0, "pass")
    assert [o["view"] for o in rep["outputs"]] == ["top", "edge", "top_ray"]
    rc, rep = _main(pcb, tmp_path / "out", monkeypatch, "--views", "top")
    assert [o["view"] for o in rep["outputs"]] == ["top"]     # only when asked


def test_a_ray_picture_that_fails_fails_the_run(krbr, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_HOW", "refuses")
    rc, rep = _main(_board(tmp_path / "board"), tmp_path / "out", monkeypatch,
                    "--views", "top", "--ray")
    assert (rc, rep["status"]) == (2, "error")


def test_without_krbr_it_says_how_to_get_it(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("HWDE_KRBR", raising=False)
    monkeypatch.setattr(env, "find_krbr", lambda: None)
    rc, _ = _main(_board(tmp_path / "board"), tmp_path / "out", monkeypatch,
                  "--views", "top", "--ray")
    assert rc == 2 and "krb_renderer_0_2_3/build.sh" in capsys.readouterr().out

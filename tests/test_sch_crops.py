"""sch_crops: pictures of what an edit changed on the schematic (#1658)."""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "tests"))

import sch_crops as sc  # noqa: E402
import schem_layout as sl  # noqa: E402
from test_schem_layout import _fets  # noqa: E402

tools = pytest.mark.skipif(sl.env.find_kicad_cli() is None or shutil.which("pdftoppm") is None,
                           reason="no kicad-cli or pdftoppm")


def _covers(boxes, cells) -> bool:
    return all(any(b[0] <= x and x + 1 <= b[2] and b[1] <= y and y + 1 <= b[3] for b in boxes)
               for y, x in zip(*np.nonzero(cells)))


def test_a_change_is_found_to_the_square_and_faint_ink_is_not_one():
    old = np.full((300, 400), 255, dtype=np.int16)
    new = old.copy()
    new[105, 217] = 0
    new[20, 20] = 255 - sc.LEVEL
    assert list(zip(*np.nonzero(sc.changed_cells(new, old)))) == [(10, 21)]
    # a page that grew: what is on the new part counts, its white paper not
    big = np.full((500, 400), 255, dtype=np.int16)
    big[455, 5] = 0
    assert list(zip(*np.nonzero(sc.changed_cells(big, old)))) == [(45, 0)]


def test_a_small_change_is_one_box_with_its_margin():
    cells = np.zeros((200, 290), dtype=bool)
    assert sc.windows(cells) == []
    cells[50:53, 100:110] = True
    m = sc.MARGIN
    assert sc.windows(cells) == [(100 - m, 50 - m, 110 + m, 53 + m)]


def test_a_big_change_is_cut_where_nothing_is_drawn():
    cells = np.zeros((200, 290), dtype=bool)
    cells[20:60, 10:110] = cells[20:60, 130:230] = True      # nothing at x 110-130
    boxes = sc.windows(cells)
    assert [(b[0], b[2]) for b in boxes] == [(10 - sc.MARGIN, 110 + sc.MARGIN),
                                             (130 - sc.MARGIN, 230 + sc.MARGIN)]
    full = np.ones((200, 290), dtype=bool)
    boxes = sc.merged(sc.windows(full))
    assert _covers(boxes, full)
    assert all(b[2] - b[0] <= sc.TILE_W and b[3] - b[1] <= sc.TILE_H for b in boxes)


def test_slivers_that_fit_one_tile_are_joined():
    assert sc.merged([(0, 0, 20, 100), (22, 0, 42, 100), (400, 0, 420, 100)]) == \
        [(0, 0, 42, 100), (400, 0, 420, 100)]


def _run(capsys, *args) -> tuple[int, dict]:
    rc = sc.main([str(a) for a in args])
    return rc, json.loads(capsys.readouterr().out)


@tools
def test_only_what_an_edit_moved_is_drawn_again(tmp_path, capsys):
    path, out = _fets(tmp_path), tmp_path / "crops"
    args = ("--sch", path, "--out-dir", out)
    rc, first = _run(capsys, *args)
    assert rc == 0 and first["status"] == "pass" and first["unchanged"] == []
    assert {r for c in first["crops"] for r in c["refs"]} >= {"Q1", "Q2", "Q3", "R1", "R2", "R3"}
    # no edit: nothing to look at, and the last crops still stand
    _, same = _run(capsys, *args)
    assert same["crops"] == []
    assert same["unchanged"] == [{"sheet": path.name, "crops": [c["path"] for c in first["crops"]]}]

    text = path.read_text(encoding="utf-8")
    assert text.count('"AO3401"') == 1
    path.write_text(text.replace('"AO3401"', '"AO3401A"'), encoding="utf-8")
    _, edit = _run(capsys, *args)
    (crop,) = edit["crops"]
    assert crop["refs"] == ["Q2"]
    with Image.open(crop["path"]) as im:
        x0, y0, x1, y1 = crop["mm"]
        assert im.size == (round((x1 - x0) * sc.PX_PER_MM), round((y1 - y0) * sc.PX_PER_MM))
        assert np.asarray(im.convert("L")).min() < 100          # ink, not white paper
    # the old crops went, so the folder holds only what is listed
    assert [str(p) for p in out.glob("*.png")] == [crop["path"]]

    _, whole = _run(capsys, *args, "--all")
    assert len(whole["crops"]) == len(first["crops"])


@tools
def test_refs_draws_named_parts_and_leaves_the_next_look_alone(tmp_path, capsys):
    path, out = _fets(tmp_path), tmp_path / "crops"
    args = ("--sch", path, "--out-dir", out)
    _run(capsys, *args)
    kept = {p.name: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    rc, res = _run(capsys, *args, "--refs", "Q1,ZZ9")
    assert rc == 1 and res["missing"] == ["ZZ9"]
    (crop,) = res["crops"]
    assert crop["refs"] == ["Q1"] and Path(crop["path"]).name.startswith("refs-")
    now = {p.name: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    assert {k: now[k] for k in kept} == kept


@tools
def test_a_file_that_is_no_schematic_is_an_error(tmp_path, capsys):
    rc, res = _run(capsys, "--sch", tmp_path / "none.kicad_sch", "--out-dir", tmp_path / "o")
    assert rc == 2 and res["status"] == "error"
    bad = tmp_path / "bad.kicad_sch"
    bad.write_text("(kicad_pcb (version 1))", encoding="utf-8")
    assert _run(capsys, "--sch", bad, "--out-dir", tmp_path / "o")[0] == 2


def test_the_schematic_agent_is_told_to_look_with_flags_that_exist():
    text = (ROOT / "agents" / "schematic-block.md").read_text(encoding="utf-8")
    step = re.search(r"`scripts/sch_crops\.py ([^`]+)`", text)
    assert step, "schematic-block.md no longer runs sch_crops"
    src = (ROOT / "scripts" / "sch_crops.py").read_text(encoding="utf-8")
    for flag in re.findall(r"--[a-z-]+", step.group(1)):
        assert f'"{flag}"' in src

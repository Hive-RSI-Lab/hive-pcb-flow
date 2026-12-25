"""scripts/schem_compare.py: a layout change that makes a sheet worse is refused by name."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import schem_compare as sc  # noqa: E402
import schem_layout as sl  # noqa: E402

BLINKY = ROOT / "tests/golden/blinky2/blinky2.kicad_sch"
live = pytest.mark.skipif(sl.env.find_kicad_cli() is None or shutil.which("pdftotext") is None,
                          reason="needs kicad-cli and pdftotext")


def _sheets(**sheets) -> dict:
    got = {f"{k}.kicad_sch": {"words": 9, "text_wire": 0, "pair_split": 0, **v} for k, v in sheets.items()}
    return {"sheets": got, "pair_split": [],
            "total": {k: sum(m[k] for m in got.values()) for k in ("words", "text_wire", "pair_split")}}


def _rise(**kw) -> dict:
    return {"board": "b", "drawing": "site", "sheet": "mcu.kicad_sch", "count": "text_wire",
            "was": 1, "now": 2, "examples": [], **kw}


def _entry(**kw) -> dict:
    return {"board": "b", "drawing": "site", "sheet": "mcu.kicad_sch", "count": "text_wire",
            "to": 2, "why": "a shorter wire", **kw}


def test_a_rise_is_named_by_sheet_though_another_sheet_got_better():
    was = _sheets(mcu={"text_wire": 1, "examples": {"text_wire": [["SDA"]]}}, usb={"text_wire": 4})
    now = _sheets(mcu={"text_wire": 2, "examples": {"text_wire": [["SDA"], ["SCL"]]}}, usb={"words": 12})
    assert sc.rows("b", "site", was, now) == [_rise(examples=[["SCL"]])]


def test_a_new_sheet_counts_from_nothing_and_a_lost_one_is_an_error():
    was, now = _sheets(mcu={}), _sheets(mcu={}, usb={"text_wire": 1})
    assert [(r["sheet"], r["was"], r["now"]) for r in sc.rows("b", "site", was, now)] == [("usb.kicad_sch", 0, 1)]
    with pytest.raises(sc.CompareError, match="usb.kicad_sch is not in the new drawing"):
        sc.rows("b", "site", now, was)


def test_a_pair_split_over_two_sheets_counts_once():
    was, now = _sheets(a={}, b={}), _sheets(a={}, b={})
    now["pair_split"] = [["Q1", "Q2"]]
    assert [(r["sheet"], r["count"]) for r in sc.rows("b", "site", was, now)] == [(sc.ALL, "pair_split")]
    now["sheets"]["a.kicad_sch"]["pair_split"] = 1   # on one sheet: that sheet's own count has it
    assert [r["sheet"] for r in sc.rows("b", "site", was, now)] == ["a.kicad_sch"]


@pytest.mark.parametrize("entry, spent, kept", [
    ([_entry()], [], True),
    ([_entry(to=1)], [], False),                 # the count went past what was accepted
    ([_entry(drawing="board")], [], False),      # the other drawing
    ([_entry(drawing="both")], [], True),
    ([_entry()], [_entry()], False),             # merged with an earlier change
])
def test_accept_holds_for_one_rise_of_the_change_that_adds_it(entry, spent, kept):
    bad, ok, unused = sc.judge([_rise()], entry, spent)
    assert (len(ok), len(bad)) == ((1, 0) if kept else (0, 1))
    assert unused == ([] if kept or spent else entry)


def test_a_rise_in_both_drawings_takes_an_entry_for_each_or_one_for_both():
    rise, board, site = _rise(drawing="both"), _entry(drawing="board", why="a"), _entry(drawing="site", why="b")
    assert sc.judge([rise], [board], []) == ([rise], [], [board])
    assert sc.judge([rise], [board, site], []) == ([], [{**rise, "why": "a; b"}], [])


@pytest.mark.parametrize("entry", [_entry(why=" "), _entry(to=True), _entry(to="2"),
                                   {k: v for k, v in _entry().items() if k != "why"}])
def test_accept_needs_a_reason_and_a_number(entry):
    with pytest.raises(sc.CompareError, match=r"accept\[0\]"):
        sc.read_config(yaml.safe_dump({"boards": [], "accept": [entry]}))


def test_the_list_names_every_board_the_layout_draws():
    boards, _ = sc.read_config((ROOT / sc.CONFIG).read_text(encoding="utf-8"))
    assert boards and [b for b in boards if not (ROOT / b).is_file()] == []
    assert {f"pinned/{d.name}" for d in (ROOT / "pinned").iterdir() if any(d.glob("kicad/*.kicad_sch"))} \
        <= {"/".join(b.split("/")[:2]) for b in boards}


def test_imports_inside_a_function_count_as_the_layouts_code(tmp_path):
    (tmp_path / "scripts/lib").mkdir(parents=True)
    (tmp_path / sc.LAYOUT).write_text("import json\ndef f():\n    import helper\n")
    (tmp_path / "scripts/lib/helper.py").write_text("X = 1\n")
    (tmp_path / "scripts/other.py").write_text("X = 1\n")
    assert sorted(sc.imported(tmp_path)) == ["scripts/lib/helper.py", sc.LAYOUT]
    assert "scripts/schem_lint.py" in sc.imported(ROOT)


def test_a_board_that_would_not_draw_is_an_error_not_a_pass(monkeypatch, tmp_path):
    def broken(*_a):
        raise sc.CompareError("schem_layout.py (exit 2): boom")
    monkeypatch.setattr(sc, "draw", broken)
    (tmp_path / "b.kicad_sch").touch()
    rises, _sums, errors = sc.compare((tmp_path, tmp_path), {"b": tmp_path / "b.kicad_sch"}, tmp_path,
                                      jobs=1, limit=1)
    assert rises == [] and len(errors) == 2 and "boom" in errors[0]


def test_the_old_and_the_new_layout_draw_at_the_same_time(monkeypatch, tmp_path):
    met = threading.Barrier(2, timeout=30)     # breaks unless two drawings are under way at once

    def draw(tree, top, _drawing, dest, _limit):
        met.wait()
        if tree.name == "old":
            raise sc.CompareError("boom")
        return dest / top.name, []
    monkeypatch.setattr(sc, "draw", draw)
    (tmp_path / "b.kicad_sch").touch()
    rises, _sums, errors = sc.compare((tmp_path / "old", tmp_path / "new"), {"b": tmp_path / "b.kicad_sch"},
                                      tmp_path, jobs=2, limit=1)
    assert errors == [] and [(r["count"], r["drawing"], r["examples"]) for r in rises] == [("no_base", "both", ["boom"])]


def test_a_crash_on_one_board_keeps_the_other_boards_rises(monkeypatch, tmp_path):
    def pair(_trees, name, *_a):
        if name == "a":
            raise KeyError("x")
        return [_rise(drawing=_a[1])], {}
    monkeypatch.setattr(sc, "pair", pair)
    rises, _sums, errors = sc.compare((tmp_path, tmp_path), {"a": tmp_path, "b": tmp_path}, tmp_path,
                                      jobs=1, limit=1)
    assert rises == [_rise(drawing="both")]      # the same rise in both drawings is said once
    assert len(errors) == 2 and "KeyError" in errors[0]


def test_a_crash_is_exit_2_not_a_rise(monkeypatch, capsys):
    def boom(_args):
        raise KeyError("x")
    monkeypatch.setattr(sc, "run", boom)
    assert sc.main([]) == 2
    assert "KeyError" in capsys.readouterr().out


def test_a_board_taken_off_the_list_is_still_drawn(monkeypatch, tmp_path, capsys):
    root, cfg = tmp_path / "now", "boards: [{}]\n"
    for d in ("now", "base"):
        (tmp_path / d / "reference").mkdir(parents=True)
    for b in ("a", "b"):
        (root / f"{b}.kicad_sch").touch()
    (root / sc.CONFIG).write_text(cfg.format("a.kicad_sch"))
    (tmp_path / "base" / sc.CONFIG).write_text(cfg.format("a.kicad_sch, b.kicad_sch, deleted.kicad_sch"))
    drawn = []
    monkeypatch.setattr(sc, "ROOT", root)
    monkeypatch.setattr(sc, "commit", lambda *_a: "base")
    monkeypatch.setattr(sc, "unpack", lambda *_a: tmp_path / "base")
    monkeypatch.setattr(sc, "changed_files", lambda *_a: [sc.LAYOUT])
    monkeypatch.setattr(sc, "compare", lambda _t, boards, *_a, **_k: (drawn.extend(boards), ([], {}, []))[1])
    assert sc.main(["--base", "x"]) == 0
    assert drawn == ["a.kicad_sch", "b.kicad_sch"]
    assert "not compared: deleted.kicad_sch" in capsys.readouterr().err


def test_a_missing_sheet_and_two_of_one_name_are_errors(tmp_path):
    def sheet(path, *subs):
        path.parent.mkdir(exist_ok=True)
        path.write_text("".join(f'(property "Sheetfile" "{s}")' for s in subs))
    top = tmp_path / "top.kicad_sch"
    sheet(top, "a/x.kicad_sch", "a/x.kicad_sch")   # one file used twice is one sheet
    with pytest.raises(sc.CompareError, match="no sheet file .*x.kicad_sch"):
        sc.whole(top)
    sheet(tmp_path / "a/x.kicad_sch")
    sc.whole(top)
    sheet(top, "a/x.kicad_sch", "b/x.kicad_sch")
    sheet(tmp_path / "b/x.kicad_sch")
    with pytest.raises(sc.CompareError, match="two sheets are called x.kicad_sch"):
        sc.whole(top)


def test_before_takes_two_files_with_different_names(monkeypatch, tmp_path, capsys):
    old, new = tmp_path / "old.kicad_sch", tmp_path / "new.kicad_sch"
    old.touch(), new.touch()
    reports = {old: _sheets(old={}, usb={"text_wire": 1}), new: _sheets(new={"text_wire": 1}, usb={"text_wire": 1})}
    monkeypatch.setattr(sc, "lint", lambda top, _limit: reports[top])
    assert sc.main(["--before", str(old), "--sch", str(new)]) == 1
    assert "worse: new (given) new.kicad_sch: text_wire 0 -> 1" in capsys.readouterr().err


def test_the_workflow_compares_with_the_pr_s_base():
    wf = yaml.safe_load((ROOT / ".github/workflows/drawings.yml").read_text(encoding="utf-8"))
    steps = wf["jobs"]["drawings"]["steps"]
    assert steps[0]["with"]["fetch-depth"] == 2
    assert steps[-1]["run"].strip() == "bin/hwde schem_compare --base HEAD^1"
    assert not any("continue-on-error" in s for s in steps)


# A late step that sets one name on its own wire, checked by nobody: the word "LED" loses the
# half of its justify that lifts it off the line.
_PLANT = '''    rep = {"status": "redrawn", **rep}
    drawn = path.read_text(encoding="utf-8")
    at = drawn.index('(label "LED"')
    path.write_text(drawn[:at] + drawn[at:].replace(" bottom)", ")", 1), encoding="utf-8")
'''


@live
def test_a_planted_name_on_a_wire_fails_by_board_sheet_and_count(tmp_path):
    repo = tmp_path / "repo"
    for d in ("scripts", "reference", "eng"):
        shutil.copytree(ROOT / d, repo / d, ignore=shutil.ignore_patterns("__pycache__"))

    def run(*args):
        return subprocess.run([sys.executable, str(repo / "scripts/schem_compare.py"), "--base", "HEAD",
                               "--sch", str(BLINKY), *args], capture_output=True, text=True)
    for cmd in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@localhost",
                                              "commit", "-qm", "base"]):
        subprocess.run(["git", "-C", str(repo), *cmd], check=True)
    clean = run("--force")
    assert clean.returncode == 0, clean.stdout + clean.stderr
    assert json.loads(clean.stdout)["rises"] == []

    layout = repo / sc.LAYOUT
    code = layout.read_text(encoding="utf-8")
    line = _PLANT.splitlines(keepends=True)[0]
    assert code.count(line) == 1
    layout.write_text(code.replace(line, _PLANT), encoding="utf-8")
    bad = run()
    assert bad.returncode == 1, bad.stdout + bad.stderr
    got = [(r["board"], r["sheet"], r["count"], r["was"], r["now"]) for r in json.loads(bad.stdout)["rises"]]
    assert (str(BLINKY), "blinky2.kicad_sch", "text_wire", 0, 1) in got
    assert "blinky2.kicad_sch: text_wire 0 -> 1" in bad.stderr

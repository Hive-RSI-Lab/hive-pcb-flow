"""board_diff.py: what changed between two versions of a board.

A stand-in for Kelvin answers `pcb diff`, so these need no download. What it
was asked, and the boards it was given, land in FAKE_LOG.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import board_diff  # noqa: E402

FAKE = """#!{py}
import json, os, sys
from pathlib import Path
old, new = sys.argv[3:5]
Path(os.environ["FAKE_LOG"]).write_text(json.dumps(
    dict(args=sys.argv[1:], old=Path(old).read_text(), new=Path(new).read_text())))
if os.environ.get("FAKE_HOW") == "fails":
    sys.exit("bad.kicad_pcb: expected ')'")
if os.environ.get("FAKE_HOW") == "no driver":
    print("no GPU device for rendering: no GPU adapter; run without -o for the summary",
          file=sys.stderr)
    sys.exit(2)
if os.environ.get("FAKE_HOW") != "no picture":
    Path("out.png").write_bytes(b"png")
print("wrote out.png", file=sys.stderr)
rows = json.loads(os.environ.get("FAKE_ROWS", "[]"))
print(json.dumps(dict(changes=rows, summary=f"{{len(rows)}} changes", total=len(rows))))
"""


@pytest.fixture
def board(tmp_path, monkeypatch):
    """A board with two commits and an edit nobody committed; Kelvin stood in
    for through HWDE_KELVIN."""
    if sys.platform == "win32":
        pytest.skip("the stand-in is a script with a #! line")
    exe = tmp_path / "kelvin"
    exe.write_text(FAKE.format(py=sys.executable), encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setenv("HWDE_KELVIN", str(exe))
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "asked.json"))
    pcb = tmp_path / "repo" / "kicad" / "b.kicad_pcb"
    pcb.parent.mkdir(parents=True)

    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a],
                       cwd=tmp_path / "repo", check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    for text in ("first", "second"):
        pcb.write_text(text)
        git("add", ".")
        git("commit", "-q", "-m", text)
    git("branch", "try/this", "HEAD~1")
    pcb.write_text("now")
    return pcb


def _run(capsys, *args) -> tuple[int, dict]:
    rc = board_diff.main([str(a) for a in args])
    return rc, json.loads(capsys.readouterr().out)


def _asked(pcb: Path) -> dict:
    return json.loads((pcb.parents[2] / "asked.json").read_text())


@pytest.mark.parametrize("old, name, text", [
    ("HEAD", "b at HEAD", "second"),
    ("try/this", "b at try-this", "first"),                    # a file name has no /
    ("HEAD~1:kicad/b.kicad_pcb", "b at HEAD~1", "first"),
])
def test_an_earlier_commit_against_the_file_now(board, capsys, old, name, text):
    rc, got = _run(capsys, old, board)
    assert (rc, got["status"]) == (0, "pass")
    asked = _asked(board)
    assert asked["args"][:4] == ["pcb", "diff", f"{name}.kicad_pcb", "b.kicad_pcb"]
    assert (asked["old"], asked["new"]) == (text, "now")
    # the picture and the list, and nothing else, beside the board
    assert sorted(p.name for p in board.parent.iterdir()) == [
        "b.kicad_pcb", "b_diff.json", "b_diff.png"]
    assert board.read_text() == "now"


def test_two_files_of_one_name(board, tmp_path, capsys):
    other = tmp_path / "before" / "b.kicad_pcb"
    other.parent.mkdir()
    other.write_text("elsewhere")
    out = tmp_path / "pictures" / "new"
    rc, got = _run(capsys, other, board, "--out-dir", out, "--crops", 5)
    assert rc == 0 and got["picture"] == str(out / "b_diff.png")
    asked = _asked(board)
    assert asked["args"][2:4] == ["b before.kicad_pcb", "b.kicad_pcb"]
    assert asked["old"] == "elsewhere"
    assert asked["args"][asked["args"].index("--crops") + 1] == "5"


def test_the_same_change_is_one_row_and_the_file_has_them_all(board, capsys, monkeypatch):
    row = {"category": "Routing", "change": "1 via added", "area_mm": [0, 0, 1, 1]}
    parts = [{"category": "Parts", "name": f"R{i}", "change": f"moved {i} mm"}
             for i in range(1, board_diff.ROWS + 4)]
    rows = [*parts, *({**row, "name": f"GND #{i}"} for i in range(1, 41)),
            {**row, "name": "+3V3 near U3"}]
    monkeypatch.setenv("FAKE_ROWS", json.dumps(rows))
    _, got = _run(capsys, "HEAD", board)
    assert got["changes"]["Routing"] == [
        {"name": "GND", "change": "1 via added", "times": 40},
        {"name": "+3V3", "change": "1 via added", "times": 1}]
    assert len(got["changes"]["Parts"]) == board_diff.ROWS and got["more"] == {"Parts": 3}
    assert got["total"] == len(rows)
    assert json.loads(Path(got["list"]).read_text(encoding="utf-8"))["changes"] == rows


@pytest.mark.parametrize("old, words", [
    ("nosuch", "git show nosuch:./b.kicad_pcb"),
    ("gone.kicad_pcb", "no such board: gone.kicad_pcb"),
    ("HEAD:kicad/c.kicad_pcb", "c.kicad_pcb"),
])
def test_an_old_version_that_is_not_there(board, capsys, old, words):
    rc, got = _run(capsys, old, board)
    assert (rc, got["status"]) == (2, "error") and words in got["error"]


@pytest.mark.parametrize("how, words", [("fails", "expected ')'"), ("no picture", "exit 0"),
                                        ("no driver", "install Mesa's software driver")])
def test_kelvin_s_own_words_when_it_fails(board, capsys, monkeypatch, how, words):
    monkeypatch.setenv("FAKE_HOW", how)
    rc, got = _run(capsys, "HEAD", board)
    assert rc == 2 and words in got["error"]
    assert [p.name for p in board.parent.iterdir()] == ["b.kicad_pcb"]


def test_without_kelvin_it_says_how_to_get_it(board, capsys, monkeypatch, tmp_path):
    monkeypatch.delenv("HWDE_KELVIN")
    monkeypatch.setenv("HWDE_TOOLS_DIR", str(tmp_path))      # no kelvin/kelvin in it
    rc, got = _run(capsys, "HEAD", board)
    assert rc == 2 and "kelvin_0_2_3/fetch.sh" in got["error"]
    fetch = REPO / "scripts" / "lib" / "kelvin_0_2_3" / "fetch.sh"
    assert fetch.is_file() and fetch.stat().st_mode & 0o100

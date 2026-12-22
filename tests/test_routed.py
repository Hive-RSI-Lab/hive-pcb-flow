"""routed.py: a board is called routed only when drc_routed AND verify have
passed, in full, on this exact version of its files (k4710: a board with zero
open connections was shown as routed while its checks had never run)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import routed  # noqa: E402
import state as state_mod  # noqa: E402
from test_gate_record import BOARD, _err, make_ws, run_gate, verify_report  # noqa: E402

COV = {"strict": False, "skipped_error": {}}


def board_of(ws: Path) -> Path:
    return ws / "kicad" / f"{BOARD}.kicad_pcb"


def record(ws: Path, gate: str, state: str = "pass", failing: int = 0, **extra):
    st = state_mod.State.load(ws / "state.json")
    st.record_gate(gate, {"status": state, "failing_count": failing,
                          "counts": {"total": failing}, **extra}, "P7")
    st.save()


@pytest.fixture
def ws(tmp_path):
    """Both gates recorded as passed, in full, on the current files."""
    w = make_ws(tmp_path)
    record(w, "drc_routed")
    record(w, "verify", coverage=COV)
    return w


def test_both_passed_on_this_version_is_routed(ws):
    st = routed.status(board_of(ws))
    assert st["routed"] is True and st["line"].startswith("ROUTED: ")


def test_nothing_recorded_is_not_routed(tmp_path):
    st = routed.status(board_of(make_ws(tmp_path)))
    assert st["routed"] is False
    assert "drc_routed has never been run" in st["line"]
    assert "verify has never been run" in st["line"]


def test_drc_alone_is_not_routed(tmp_path):
    w = make_ws(tmp_path)
    record(w, "drc_routed")
    st = routed.status(board_of(w))
    assert st["routed"] is False and st["gates"]["drc_routed"]["ok"]
    assert "drc_routed" not in st["line"]       # only what stands in the way


@pytest.mark.parametrize("name,kind", [
    (f"{BOARD}.kicad_pcb", "pcb"), ("constraints.json", "constraints")])
def test_an_edit_after_the_run_takes_it_back(ws, name, kind):
    f = ws / "kicad" / name
    f.write_text('{"edited": 1}' if name.endswith("json") else
                 '(kicad_pcb (version 20260101) (generator "edited"))',
                 encoding="utf-8")
    st = routed.status(board_of(ws))
    assert st["routed"] is False
    assert f"another version: {kind} changed since" in st["line"]


def test_a_failed_gate_says_how_many(ws):
    record(ws, "verify", "fail", 7, coverage=COV)
    assert "verify failed with 7 finding(s)" in \
        routed.status(board_of(ws))["line"]


def test_a_skipped_check_is_not_routed(ws):
    record(ws, "verify", coverage={"skipped_error": {
        "check_power_path": "no constraints"}})
    st = routed.status(board_of(ws))
    assert st["routed"] is False
    assert "1 check(s) could not run: check_power_path" in st["line"]


def test_an_old_record_without_coverage_is_not_routed(ws):
    record(ws, "verify")
    assert "did not record whether any check was skipped" in \
        routed.status(board_of(ws))["line"]


def test_an_edit_mark_is_not_routed(ws):
    data = json.loads((ws / "state.json").read_text(encoding="utf-8"))
    data["gates"]["verify"]["stale"] = [{"edit": "x"}]
    (ws / "state.json").write_text(json.dumps(data), encoding="utf-8")
    assert "marked out of date" in routed.status(board_of(ws))["line"]


def test_another_file_in_the_workspace_is_not_covered(ws):
    other = ws / "kicad" / "copy.kicad_pcb"
    other.write_bytes(board_of(ws).read_bytes())
    st = routed.status(other)
    assert st["routed"] is False and "not the workspace's own" in st["line"]


def test_a_board_with_no_workspace(tmp_path):
    p = tmp_path / "a" / "b" / "c" / "d" / "e" / "x.kicad_pcb"
    p.parent.mkdir(parents=True)
    p.write_text("(kicad_pcb)", encoding="utf-8")
    assert routed.status(p)["routed"] is False


def test_gate_records_the_skipped_checks(tmp_path):
    """Through gate.py itself, so the two ends cannot drift apart."""
    w = make_ws(tmp_path)
    record(w, "drc_routed")
    rep = verify_report(board_of(w))
    rep["coverage"] = {"strict": False, "required": [], "ran": [],
                       "passed": [], "failed": [],
                       "skipped_error": {"check_x": "input missing"}}
    assert run_gate(w, rep) == 0
    assert "could not run: check_x" in routed.status(board_of(w))["line"]
    rep["coverage"]["skipped_error"] = {}
    assert run_gate(w, rep) == 0
    assert routed.status(board_of(w))["routed"] is True
    assert run_gate(w, verify_report(board_of(w), [_err()])) == 1
    assert "failed with 1 finding(s)" in routed.status(board_of(w))["line"]


def test_exit_codes(ws, tmp_path, capsys):
    assert routed.main(["--pcb", str(board_of(ws))]) == 0
    assert json.loads(capsys.readouterr().out)["routed"] is True
    record(ws, "verify", "fail", 1, coverage=COV)
    assert routed.main(["--pcb", str(board_of(ws))]) == 1
    capsys.readouterr()
    assert routed.main(["--pcb", str(tmp_path / "no.kicad_pcb")]) == 2


def test_run_reports_a_gate_that_could_not_run(ws, monkeypatch, capsys):
    class R:
        returncode = 2
    monkeypatch.setattr(routed.subprocess, "run", lambda *a, **k: R())
    assert routed.main(["--pcb", str(board_of(ws)), "--run"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["could_not_run"] == ["drc_routed", "verify"]
    assert out["line"].startswith("NOT ROUTED")

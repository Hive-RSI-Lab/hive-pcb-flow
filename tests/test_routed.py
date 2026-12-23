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
import gate as gate_mod  # noqa: E402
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


def with_sch(w: Path) -> Path:
    (w / "kicad" / f"{BOARD}.kicad_sch").write_text("(kicad_sch)",
                                                    encoding="utf-8")
    return w


@pytest.fixture
def ws(tmp_path):
    """Both gates recorded as passed, in full, on the current files."""
    w = with_sch(make_ws(tmp_path))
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
    w = with_sch(make_ws(tmp_path))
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


def _child(name: str) -> str:
    return ('(kicad_sch (version 20260101) (generator "eeschema")\n'
            f'  (sheet (property "Sheetname" "a")\n'
            f'    (property "Sheetfile" "{name}")))\n')


@pytest.mark.parametrize("rel,kind,before,after", [
    (f"kicad/{BOARD}.net", "netlist", None, "(export (version E))"),
    (f"kicad/{BOARD}.kicad_dru", "dru", "(version 1)", "(version 1)(rule a)"),
    (f"kicad/{BOARD}.kicad_pro", "pro", '{"a": 1}', '{"a": 2}'),
    ("parts/C1.json", "parts_dir", '{"pins": 1}', '{"pins": 2}'),
    ("parts/C2.json", "parts_dir", None, "{}"),
    ("kicad/parts.json", "parts", '{"R1": 1}', '{"R1": 2}'),
    ("architecture/power_tree.md", "power_tree", "3V3 1 A", "3V3 3 A"),
    ("fab/BOM.csv", "bom", "Designator\nR1\nR2\n", "Designator\nR1\n"),
    ("fab/BOM-full.csv", "bom_full", "Designator\nR1\n", "Designator\n"),
    ("fab/CPL.csv", "cpl", None, "Designator\nR1\n"),
])
def test_verify_covers_the_other_files_its_checks_read(
        ws, rel, kind, before, after):
    f = ws / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    if before is not None:
        f.write_text(before, encoding="utf-8")
    record(ws, "drc_routed")
    record(ws, "verify", coverage=COV)
    assert routed.status(board_of(ws))["routed"] is True
    f.write_text(after, encoding="utf-8")
    record(ws, "drc_routed")            # only DRC is run again
    st = routed.status(board_of(ws))
    assert st["routed"] is False and st["gates"]["drc_routed"]["ok"]
    assert f"another version: {kind} changed since" in st["line"]


def test_a_schematic_edit_needs_verify_again_not_only_drc(ws):
    sch = ws / "kicad" / f"{BOARD}.kicad_sch"
    sch.write_text(_child("psu.kicad_sch"), encoding="utf-8")
    child = ws / "kicad" / "psu.kicad_sch"
    child.write_text("(kicad_sch (version 20260101) (wire 1))",
                     encoding="utf-8")
    record(ws, "drc_routed")
    record(ws, "verify", coverage=COV)
    assert routed.status(board_of(ws))["routed"] is True
    child.write_text("(kicad_sch (version 20260101) (wire 2))",
                     encoding="utf-8")
    assert "sch changed since" in routed.status(board_of(ws))["line"]
    record(ws, "drc_routed")
    st = routed.status(board_of(ws))
    assert st["routed"] is False and st["gates"]["drc_routed"]["ok"]


def test_a_record_from_before_a_file_was_tracked_is_run_again(ws):
    p = ws / "state.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    del data["gates"]["verify"]["last"]["inputs"]["sch"]
    p.write_text(json.dumps(data), encoding="utf-8")
    line = routed.status(board_of(ws))["line"]
    assert "did not record these files it depends on: sch; run it again" \
        in line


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


@pytest.mark.parametrize("value", [None, 0, "", {}])
def test_a_damaged_list_of_skipped_checks_is_not_an_empty_one(ws, value):
    record(ws, "verify", coverage=COV)
    data = json.loads((ws / "state.json").read_text(encoding="utf-8"))
    assert data["gates"]["verify"]["last"]["not_run"] == []
    data["gates"]["verify"]["last"]["not_run"] = value
    (ws / "state.json").write_text(json.dumps(data), encoding="utf-8")
    st = routed.status(board_of(ws))
    assert st["routed"] is False
    assert "did not record whether any check was skipped" in st["line"]


@pytest.mark.parametrize("key,value", [
    ("not_run", [None]), ("not_run", [{"a": 1}]), ("partly_judged", ["x"]),
    ("partly_judged", 3), ("nothing_to_judge", 3)])
def test_a_damaged_record_is_run_again(ws, key, value):
    record(ws, "verify", coverage=COV)
    data = json.loads((ws / "state.json").read_text(encoding="utf-8"))
    data["gates"]["verify"]["last"][key] = value
    (ws / "state.json").write_text(json.dumps(data), encoding="utf-8")
    st = routed.status(board_of(ws))
    assert st["routed"] is False
    assert "damaged" in st["line"] and "run it again" in st["line"]


@pytest.mark.parametrize("entry", [[], [1], "x", 3, {"last": [1]},
                                   {"last": "pass"}])
def test_a_gate_record_of_the_wrong_shape_is_run_again(ws, entry):
    record(ws, "verify", coverage=COV)
    data = json.loads((ws / "state.json").read_text(encoding="utf-8"))
    data["gates"]["verify"] = entry
    (ws / "state.json").write_text(json.dumps(data), encoding="utf-8")
    st = routed.status(board_of(ws))
    assert st["routed"] is False and "run" in st["line"]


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
    w = with_sch(make_ws(tmp_path))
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


@pytest.mark.parametrize("name", [f"{BOARD}.kicad_pcb", "constraints.json"])
def test_a_file_edited_during_the_run_is_not_recorded(ws, monkeypatch, name,
                                                      capsys):
    """The run read the old file; recording it would pass the new one."""
    def slow_verify(_gate, board):
        (ws / "kicad" / name).write_text(
            "(kicad_pcb (net 1))" if name.endswith("pcb") else '{"new": 1}',
            encoding="utf-8")
        return {**verify_report(Path(board)), "coverage": COV}
    monkeypatch.setattr(gate_mod, "run_report_for_gate", slow_verify)
    assert gate_mod.main(["--gate", "verify", str(board_of(ws))]) == 2
    assert "changed while the gate was running" in capsys.readouterr().out
    assert routed.status(board_of(ws))["routed"] is False


def test_a_run_with_no_edit_is_recorded(ws, monkeypatch, capsys):
    monkeypatch.setattr(gate_mod, "run_report_for_gate", lambda _g, b: {
        **verify_report(Path(b)), "coverage": COV})
    assert gate_mod.main(["--gate", "verify", str(board_of(ws))]) == 0
    assert routed.status(board_of(ws))["routed"] is True


def test_the_line_says_what_was_left_out(ws):
    record(ws, "verify", coverage={
        "skipped_error": {}, "not_judged": {"check_power_path": ["V1", "V2"]},
        "nothing_to_judge": {"check_antenna": "no antenna"}})
    st = routed.status(board_of(ws))
    assert st["routed"] is True
    assert "could not judge everything: check_power_path (2)" in st["line"]
    assert "1 check(s) found nothing to judge" in st["line"]


def test_drc_without_a_schematic_is_not_routed(ws):
    (ws / "kicad" / f"{BOARD}.kicad_sch").unlink()
    record(ws, "drc_routed")
    assert "no schematic to compare" in routed.status(board_of(ws))["line"]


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

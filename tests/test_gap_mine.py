"""scripts/gap_mine.py gathers (never ranks) the signs of a missing tool."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import gap_mine  # noqa: E402


def _put(root: Path, rel: str, text) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text if isinstance(text, str) else json.dumps(text))


def test_gather_boards(tmp_path):
    b = tmp_path / "bench"
    _put(b, "motor/calc/calcs.py", '"""Design calculations for the motor board.\n\nMore."""\n'
                                   "def shunt():\n    pass\n")
    _put(b, "motor/tools/mk.py", "import subprocess\nsubprocess.run(['pcb-flow'])\n")
    _put(b, "motor/.venv/lib/x.py", "print(1)\n")
    review = {"domain": "power", "findings": [
        {"id": "P-1", "severity": "major", "finding": "pull-ups too weak for 400 kHz"},
        {"id": "P-2", "severity": "major", "finding": "caught", "caught_by": "check_si"},
        {"id": "P-3", "severity": "minor", "finding": "minor one"}],
        "tools_wanted": ["I2C rise-time calc", {"tool": "i2c rise-time calc",
                                                "checks": "tr vs Cb", "why": "by hand"}]}
    _put(b, "motor/reports/first-spin/power.json", review)
    _put(b, "copy/reports/first-spin/power.json", review)
    _put(b, "motor/reports/checks/summary.json", {"checks": {
        "check_si": {"status": "error", "error": "no stackup"},
        "check_vias": {"status": "ok"}}})
    _put(b, "motor/state.json", {"phase": "P4", "board": "motor", "open_issues": [],
                                 "history": [{"event": "init"},
                                             {"event": "report_gen_degraded", "ts": "t"}]})
    _put(b, "motor/log/upkeep.json", {"wished": [{"tool": "x", "status": "filed"}]})
    _put(b, "motor/LEARNINGS.md", "# L\n\n## 2026-12-02 [P4] a lesson\n")
    out = gap_mine.gather_boards([b])
    paths = [s["path"] for s in out["standins"]]
    assert len(paths) == 2 and not any(".venv" in p for p in paths)
    calcs = next(s for s in out["standins"] if s["path"].endswith("calcs.py"))
    assert calcs["doc"] == "Design calculations for the motor board."
    assert calcs["defs"] == ["shunt"] and not calcs["calls_pcb_flow"]
    assert calcs["board"] == "bench/motor"
    assert next(s for s in out["standins"] if s["path"].endswith("mk.py"))["calls_pcb_flow"]
    assert len(out["wanted"]) == 1 and len(out["wanted"][0]["sources"]) == 2
    assert [u["id"] for u in out["uncaught"]] == ["P-1"]
    assert len(out["uncaught"][0]["sources"]) == 2
    assert out["failed_checks"] == [{"check": "check_si", "status": "error", "count": None,
                                     "waived": False, "workspace": "bench/motor",
                                     "error": "no stackup", "copies": 1,
                                     "seen_in": ["bench/motor"],
                                     "path": out["failed_checks"][0]["path"]}]
    assert [e["event"] for e in out["state"][0]["events"]] == ["report_gen_degraded"]
    assert out["upkeep"][0]["tool"] == "x"
    assert out["board_lessons"][0]["headings"] == ["2026-12-02 [P4] a lesson"]


def test_cli_rejects_a_missing_dir(tmp_path):
    assert gap_mine.main(["--boards", str(tmp_path / "nope"), "--no-issues"]) == 2


def test_odd_tree_is_gathered_not_crashed(tmp_path):
    b = tmp_path / "lab"
    # a pcb-flow checkout and a virtualenv: tools, not stand-ins
    _put(b, "flow/bin/pcb-flow", "#!/bin/sh\n")
    _put(b, "flow/scripts/check_x.py", "def run():\n    pass\n")
    _put(b, "env/pyvenv.cfg", "home = /usr\n")
    _put(b, "env/lib/y.py", "print(1)\n")
    # odd shapes in every source
    _put(b, "w/state.json", {"phase": "P2", "history": "not a list", "open_issues": None})
    _put(b, "w/log/upkeep.json", {"wished": ["a bare string", 3, {"tool": "t"}]})
    _put(b, "w/reports/checks/summary.json", {"checks": [
        {"name": "check_a", "status": "violations", "counts": {"total": 2}},
        "a string entry", {"name": "check_b", "status": "pass"},
        {"name": "check_c", "status": "skipped_error", "reason": "no input"},
        {"name": "check_d", "status": "skipped"}]})
    _put(b, "w/reports/first-spin/si.json", {"domain": "si", "findings": [],
                                            "tools_wanted": "one string"})
    _put(b, "w/sub/deep/calc.py", "x = 1\n")
    (b / "w" / "LEARNINGS.md").mkdir()          # a directory named like the file
    _put(b, "w/bad.json", "{not json")
    _put(b, "x/LEARNINGS.md", "## locked\n")
    (b / "x" / "LEARNINGS.md").chmod(0)
    for i in range(gap_mine.MAX_STANDINS + 3):
        _put(b, f"many/s{i:02d}.py", "x = 1\n")
    out = gap_mine.gather_boards([b])
    paths = [s["path"] for s in out["standins"]]
    assert not any("/flow/" in p or "/env/" in p for p in paths)
    deep = next(s for s in out["standins"] if s["path"].endswith("calc.py"))
    assert deep["board"] == "lab/w"
    assert out["state"][0]["events"] == [] and out["state"][0]["board"] == "lab/w"
    assert [w["tool"] for w in out["upkeep"]] == ["a bare string", "3", "t"]
    assert sorted((c["check"], c["status"]) for c in out["failed_checks"]) == [
        ("check_a", "violations"), ("check_c", "skipped_error")]
    assert next(c for c in out["failed_checks"] if c["check"] == "check_c")["error"] == "no input"
    assert out["wanted"][0]["tool"] == "one string"
    assert out["standins_dropped"] == {"lab/many": 3}
    assert sum(s["board"] == "lab/many" for s in out["standins"]) == gap_mine.MAX_STANDINS
    if os.access(b / "x" / "LEARNINGS.md", os.R_OK):   # running as root
        return
    assert [Path(s["path"]).parent.name for s in out["skipped"]] == ["x"]
    assert "PermissionError" in out["skipped"][0]["error"]


def test_issues_per_label(monkeypatch):
    import subprocess

    def fake(cmd, **kw):
        label = cmd[cmd.index("--label") + 1]
        if label == "lesson":
            return subprocess.CompletedProcess(cmd, 1, "", "no such label")
        if label == "gap":
            return subprocess.CompletedProcess(cmd, 0, "{oops", "")
        return subprocess.CompletedProcess(cmd, 0, json.dumps([
            {"number": 7, "title": "t", "labels": [{"name": label}],
             "createdAt": "2026-12-01T00:00:00Z", "body": "b"}]), "")
    monkeypatch.setattr(gap_mine.subprocess, "run", fake)
    rows, errs = gap_mine.gather_issues("o/r")
    assert [r["number"] for r in rows] == [7]
    assert len(errs) == 2 and any("[lesson]" in e for e in errs) and any("[gap]" in e for e in errs)


def test_real_shapes_gates_waivers_generators_copies(tmp_path):
    """The shapes real workspaces have: gate events failing by status, gates
    passed only on retry, waivers in the summary's coverage, generator
    scripts, a copied review tree, and a board dir that is itself a
    workspace."""
    ws = tmp_path / "hifi"
    st = {"phase": "P5", "board": "hifi", "open_issues": [],
          "history": [{"event": "gate", "gate": "erc", "status": "fail"},
                      {"event": "gate", "gate": "erc", "status": "pass"},
                      {"event": "phase", "to": "P5", "status": ["odd"]}],
          "gates": {"erc": {"status": "pass", "attempts": 3},
                    "drc": {"status": "pass", "attempts": 1},
                    "si": {"status": "fail", "attempts": 1}}}
    _put(ws, "state.json", st)
    _put(ws, "review-2/state.json", st)                    # a copied tree
    _put(ws, "reports/checks/summary.json", {
        "checks": {"check_a": {"status": "violations"},
                   "check_b": {"status": "violations"},
                   "check_c": {"status": ["violations"]}},
        "coverage": {"waived": [{"check": "check_a", "why": "known"}]}})
    _put(ws, "gen/build_sch.py", "x = 1\n")
    _put(ws, "tools/gen_layout.py", "x = 1\n")
    _put(ws, "calc/rise.py", "x = 1\n")
    _put(ws, "log/upkeep.json", "{cut off")
    out = gap_mine.gather_boards([ws])
    assert [s["path"].rsplit("/", 2)[-2:] for s in out["standins"]] == [["calc", "rise.py"]]
    assert out["standins"][0]["board"] == "hifi"           # the dir is the workspace
    assert out["generators"] == {"hifi": 2}
    top = next(s for s in out["state"] if s["workspace"] == "hifi")
    assert [(e["event"], "fail" in e["data"]) for e in top["events"]] == [("gate", True)]
    assert top["gates"] == {"erc": {"status": "pass", "attempts": 3},
                            "si": {"status": "fail", "attempts": 1}}
    assert {s["board"] for s in out["state"]} == {"hifi"}  # two trees, one board
    assert top["copies"] == 2 and top["seen_in"] == ["hifi", "hifi/review-2"]
    assert {c["check"]: c["waived"] for c in out["failed_checks"]} == {
        "check_a": True, "check_b": False}
    assert [Path(s["path"]).name for s in out["skipped"]] == ["upkeep.json"]


def test_two_labs_boards_dirs_are_told_apart(tmp_path):
    for lab in ("lab-a", "lab-b"):
        _put(tmp_path, f"{lab}/boards/motor/state.json", {"phase": "P3", "board": "motor"})
        _put(tmp_path, f"{lab}/boards/motor/calc/x.py", "x = 1\n")
    out = gap_mine.gather_boards([tmp_path / "lab-a" / "boards", tmp_path / "lab-b" / "boards"])
    assert sorted(s["board"] for s in out["standins"]) == [
        "lab-a/boards/motor", "lab-b/boards/motor"]
    assert len(out["state"]) == 1 and out["state"][0]["copies"] == 2

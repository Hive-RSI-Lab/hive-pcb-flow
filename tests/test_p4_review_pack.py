"""D6o: the schematic-reviewer reads a prebuilt review pack.

Replay of usbc_ldo cohorts d6fl/d6fm/d6fn put the fresh schematic-reviewer
on P4's critical path (3 to 10 min). The long reviews spent most of it on
discovery (`ls -R`, `--help`, ad hoc netlist parsing, looking up the JSON
shape) and on re-running deterministic inputs (sch-pdf, netlist_audit,
check_calcs, pdftotext). `scripts/review_pack.py` builds those in about a
second before the spawn; these tests pin the prose that routes the reviewer
to it and the pack's own helpers.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
import review_pack as rp  # noqa: E402

NET = ROOT / "tests" / "s7_regen" / "blinky2" / "golden.net"


def _flat(path: str) -> str:
    return re.sub(r"\s+", " ", (ROOT / path).read_text(encoding="utf-8"))


def test_playbook_runs_pack_before_reviewer():
    text = _flat("docs/playbook.md")
    assert "Before the fresh `schematic-reviewer`, run `scripts/review_pack.py <board dir>`" in text
    assert "spawn the reviewer as soon as it exits, never in the same message" in text
    assert "The reviewer reads the pack and does not re-run it" in text


def test_recipe_p4_runs_pack_then_spawns():
    text = _flat("reference/recipes/full-run.md")
    assert ("then at once `review_pack.py` (~1 s; wait), and as it exits a fresh "
            "`schematic-reviewer` (BACKGROUND) reading `reports/review-pack/INDEX.md`, "
            "BESIDE the sim legs") in text
    assert "never behind a sim fix loop" in text
    assert "briefed `DELTA: <changed refs>`" in text


def test_reviewer_brief_reads_pack_not_reruns():
    text = _flat("agents/schematic-reviewer.md")
    assert "FIRST read `reports/review-pack/INDEX.md`" in text
    assert "read them, do not re-run them" in text
    assert "No `--help` discovery" in text
    assert "Do not re-run `sim-analyst`'s sims" in text
    assert "A doubt only a new sim could settle is a finding or an OPEN line" in text
    assert "never poll for one" in text
    assert "`DELTA: <refs>` in your brief" in text
    assert "reports/review-pack/netlist.txt" in text
    assert "reports/review-pack/failure-modes.txt" in text
    # the old self-render line is gone
    assert "render it yourself" not in text


def test_reviewer_holds_the_netlist_to_the_boards_brief():
    # PCB-0018-A: brief/ asked for an NTC, requirements.md left it out, and the
    # reviewer was never told to open brief/
    text = _flat("agents/schematic-reviewer.md")
    assert "each file in `brief/` (INDEX.md lists them), then `requirements.md`" in text
    assert "go through `brief/` line by line" in text
    assert "or recorded as dropped or changed" in text
    assert "severity error, `fault_class` CONC-09" in text
    assert "A `requirements.md` that never names the thing is not a record" in text
    assert "What the scope tier excludes stays excused" in text
    assert "something the brief asks for is missing with no record" in text
    assert "anything `brief/` asks for that the board lacks" in _flat("agents/verify-reviewer.md")
    assert "each file in `brief/` and `requirements.md`" in _flat("docs/playbook.md")


def test_finding_shape_matches_brief():
    brief = _flat("agents/schematic-reviewer.md")
    for key in ('"check": "schematic-review"', '"source": "review.schematic"',
                '"fault_class"', '"class_mode"'):
        assert key in rp.FINDING_SHAPE and key in brief


def test_netlist_text_lists_parts_and_nets():
    pytest.importorskip("simlib")
    text = rp.netlist_text(NET)
    assert text.startswith("# Parts:")
    assert "# Nets:" in text
    parts, nets = text.split("# Nets:")
    # every part line is followed by pin lines that name a net
    assert re.search(r"^\S+ .* \| .* \| \S+$", parts, re.M)
    assert re.search(r"^  \S+\(.*\) -> \S+", parts, re.M)
    assert re.search(r"^GND: ", nets, re.M) or re.search(r"^\S*GND\S*: ", nets, re.M)


def test_failure_modes_text_has_ids():
    pytest.importorskip("yaml")
    lines = rp.failure_modes_text().splitlines()
    assert lines[0].startswith("# id | category | mode")
    assert any(ln.startswith("MECH-01 | MECH | ") for ln in lines)


def test_find_schematic(tmp_path):
    ws = tmp_path / "brd"
    (ws / "kicad").mkdir(parents=True)
    (ws / "kicad" / "other.kicad_sch").write_text("")
    assert rp.find_schematic(ws) == (ws.resolve(), (ws / "kicad" / "other.kicad_sch").resolve())
    (ws / "kicad" / "brd.kicad_sch").write_text("")
    assert rp.find_schematic(ws)[1] == (ws / "kicad" / "brd.kicad_sch").resolve()
    assert rp.find_schematic(ws / "kicad" / "other.kicad_sch")[0] == ws.resolve()
    (ws / "kicad" / "brd.kicad_sch").unlink()
    (ws / "kicad" / "third.kicad_sch").write_text("")
    with pytest.raises(rp.checklib.CheckError):
        rp.find_schematic(ws)


def test_index_marks_failed_step(tmp_path):
    out = tmp_path / "reports" / "review-pack"
    steps = {
        "netlist": {"cmd": "kc.py netlist", "rc": 0, "s": 0.4, "stderr_tail": []},
        "schematic_pdf": {"cmd": "kc.py sch-pdf", "rc": 2, "s": 0.1,
                          "stderr_tail": ["kicad-cli: not found"]},
        "check_calcs": {"cmd": "check_calcs.py", "rc": 0, "s": 0.3, "stderr_tail": [],
                        "counts": "pass, 0 error / 0 warning"},
    }
    md = rp.index_md(tmp_path, out, "brd", steps, ["schematic_pdf"], ["gate-erc.json"])
    assert "FAILED rc 2: kicad-cli: not found" in md
    assert "ok, pass, 0 error / 0 warning (0.3 s)" in md
    assert "not run (no netlist)" in md  # netlist_audit had no step
    assert "`reports/review-pack/netlist.txt`" in md
    assert "`gate-erc.json`" in md
    assert md.rstrip().endswith("FAILED steps: schematic_pdf")
    assert rp.FINDING_SHAPE in md


def test_index_lists_what_was_asked_for(tmp_path):
    out = tmp_path / "reports" / "review-pack"
    (tmp_path / "brief" / "drawings").mkdir(parents=True)
    for n in ("00-context.md", "01-board.md", "drawings/box.pdf", ".DS_Store"):
        (tmp_path / "brief" / n).write_text("")
    (tmp_path / "requirements.md").write_text("")
    md = rp.index_md(tmp_path, out, "brd", {}, [], [])
    names = ["- `brief/00-context.md`", "- `brief/01-board.md`",
             "- `brief/drawings/box.pdf`"]
    assert [ln for ln in md.splitlines() if ln.startswith("- `brief/")] == names
    assert "`requirements.md` is what P0 made of it" in md
    # asked for first, then the netlist and the checks on it
    assert md.index("brief/01-board.md") < md.index("netlist.txt")


def test_index_says_when_there_is_no_brief(tmp_path):
    out = tmp_path / "reports" / "review-pack"
    md = rp.index_md(tmp_path, out, "brd", {}, [], [])
    assert "No file in `brief/`. Say so in OPEN" in md
    assert "No `requirements.md`. Say so in OPEN" in md


def test_index_counts_the_brief_files_it_does_not_name(tmp_path):
    (tmp_path / "brief").mkdir()
    for i in range(rp.MAX_BRIEF + 3):
        (tmp_path / "brief" / f"{i:03}.md").write_text("")
    md = rp.index_md(tmp_path, tmp_path / "o", "brd", {}, [], [])
    assert md.count("- `brief/") == rp.MAX_BRIEF
    assert "- and 3 more under `brief/`" in md


def test_report_counts(tmp_path):
    p = tmp_path / "r.json"
    p.write_text('{"status": "fail", "violations": [{"severity": "error"}, '
                 '{"severity": "warning"}, {"severity": "warning"}]}')
    assert rp.report_counts(p) == "fail, 1 error / 2 warning"
    assert rp.report_counts(tmp_path / "missing.json") == ""


def test_find_schematic_from_project(tmp_path):
    # a hierarchical or numbered board: several sheets, top named by the .kicad_pro
    ws = tmp_path / "copy-of-board"
    (ws / "kicad").mkdir(parents=True)
    for n in ("minuet", "power", "audio"):
        (ws / "kicad" / f"{n}.kicad_sch").write_text("")
    (ws / "kicad" / "minuet.kicad_pro").write_text("{}")
    assert rp.find_schematic(ws)[1] == (ws / "kicad" / "minuet.kicad_sch").resolve()


def test_safe_out_refuses_a_non_pack_dir(tmp_path):
    rp.safe_out(tmp_path / "new")
    (tmp_path / "empty").mkdir()
    rp.safe_out(tmp_path / "empty")
    old = tmp_path / "old-pack"
    old.mkdir()
    (old / "INDEX.md").write_text("")
    rp.safe_out(old)
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "gate-erc.json").write_text("{}")
    with pytest.raises(rp.checklib.CheckError):
        rp.safe_out(reports)


def _board(tmp_path):
    ws = tmp_path / "brd"
    for d in ("kicad", "reports", "parts/datasheets"):
        (ws / d).mkdir(parents=True)
    (ws / "kicad" / "brd.kicad_sch").write_text("")
    # last run's report: must not be read as this run's
    (ws / "reports" / "check_calcs.json").write_text('{"status": "pass", "violations": []}')
    return ws


def _fake_run(calls):
    def run(cmd, cwd, timeout=600):
        calls.append(cmd)
        out = Path(cmd[cmd.index("--out") + 1]) if "--out" in cmd else None
        rc = 0
        if "netlist" in cmd:
            out.write_text(NET.read_text(encoding="utf-8"), encoding="utf-8")
        elif "sch-pdf" in cmd:
            rc = 2  # no kicad-cli
        elif cmd[1].endswith("netlist_audit.py"):
            out.write_text('{"status": "fail", "violations": [{"severity": "error"}]}')
            rc = 1  # found something: a result, not a failure
        elif cmd[1].endswith("check_calcs.py"):
            rc = 1  # died before writing its report: a failure
        return {"cmd": " ".join(cmd), "rc": rc, "s": 0.0,
                "stderr_tail": ["boom"] if rc else []}
    return run


def test_build_lists_failures_and_keeps_findings(tmp_path, monkeypatch, capsys):
    pytest.importorskip("simlib")
    pytest.importorskip("yaml")
    ws = _board(tmp_path)
    calls = []
    monkeypatch.setattr(rp, "run", _fake_run(calls))
    rc = rp.main([str(ws)])
    out = ws / "reports" / "review-pack"
    assert rc == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["failed"] == ["check_calcs", "schematic_pdf"]
    assert payload["steps"]["netlist_audit"]["rc"] == 0
    assert "schematic_pages" not in payload["steps"]
    assert not (ws / "reports" / "check_calcs.json").exists()
    md = (out / "INDEX.md").read_text()
    assert "fail, 1 error / 0 warning" in md
    assert "not run (no schematic PDF)" in md
    assert (out / "netlist.txt").read_text().startswith("# Parts:")
    assert (out / "failure-modes.txt").is_file()
    # built beside the pack and swapped in: no temp dir left behind
    assert [p.name for p in (ws / "reports").iterdir() if p.name.startswith(".")] == []


def test_build_rebuilds_an_old_pack(tmp_path, monkeypatch, capsys):
    pytest.importorskip("simlib")
    pytest.importorskip("yaml")
    ws = _board(tmp_path)
    old = ws / "reports" / "review-pack"
    old.mkdir()
    (old / "stale.txt").write_text("x")
    monkeypatch.setattr(rp, "run", _fake_run([]))
    rp.main([str(ws)])
    assert not (old / "stale.txt").exists()
    assert (old / "INDEX.md").is_file()


def test_main_refuses_reports_as_out(tmp_path, monkeypatch, capsys):
    ws = _board(tmp_path)
    monkeypatch.setattr(rp, "run", _fake_run([]))
    assert rp.main([str(ws), "--out", str(ws / "reports")]) == 2
    assert (ws / "reports" / "check_calcs.json").is_file()


def test_failed_netlist_keeps_last_reports(tmp_path, monkeypatch, capsys):
    pytest.importorskip("simlib")
    pytest.importorskip("yaml")
    ws = _board(tmp_path)
    inner = _fake_run([])

    def run(cmd, cwd, timeout=600):
        if "netlist" in cmd:
            return {"cmd": " ".join(cmd), "rc": 2, "s": 0.0, "stderr_tail": ["bad sheet"]}
        return inner(cmd, cwd, timeout)
    monkeypatch.setattr(rp, "run", run)
    assert rp.main([str(ws)]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert {"netlist", "netlist_audit", "check_calcs"} <= set(payload["failed"])
    # the checks never ran, so last run's report is not deleted
    assert (ws / "reports" / "check_calcs.json").is_file()
    assert [p.name for p in (ws / "reports").iterdir() if p.name.startswith(".")] == []


def test_exception_leaves_no_temp_dir(tmp_path, monkeypatch):
    ws = _board(tmp_path)

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(rp, "_build", boom)
    with pytest.raises(RuntimeError):
        rp.build(ws, None, 2)
    assert [p.name for p in (ws / "reports").iterdir() if p.name.startswith(".")] == []

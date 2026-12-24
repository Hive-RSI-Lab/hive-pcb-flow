"""scripts/upkeep.py: the run-closing upkeep record and its check."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import upkeep  # noqa: E402

HEAD = "2026-12-02 [P4] pull-ups sized by hand"
GOOD = {
    "tools_used": ["check_irdrop", "my_board_script"],
    "improved": [{"tool": "check_irdrop", "what": "reads plane splits as separate nets",
                  "ref": "https://github.com/Hive-RSI-Lab/hive-pcb-flow/pull/12"}],
    "wished": [{"tool": "I2C bus rise-time calc", "why": "sized the pull-ups by hand",
                "status": "filed", "ref": "#1700"}],
    "lessons": [HEAD],
    "learnings_at_draft": ["2026-11-30 an older lesson"],
    "ts": "2026-12-02T18:00:00",
}
MISSING = {"repos/Hive-RSI-Lab/hive-pcb-flow/issues/999999"}
ISSUES = {"repos/Hive-RSI-Lab/hive-pcb-flow/issues/1700",
          "repos/Hive-RSI-Lab/hive-pcb-flow/issues/1"}
OLD = {"repos/Hive-RSI-Lab/hive-pcb-flow/issues/1"}


@pytest.fixture(autouse=True)
def fake_gh(monkeypatch):
    """No network in tests: refs in MISSING do not exist, the rest do."""
    calls = []

    def lookup(path):
        calls.append(path)
        if path in MISSING:
            return "missing", None
        made = "2025-01-01T00:00:00Z" if path in OLD else "2026-12-02T20:00:00Z"
        return "found", {"created": made, "pr": path not in ISSUES}
    monkeypatch.setattr(upkeep, "gh_lookup", lookup)
    return calls


def _ws(tmp_path: Path, rec=None,
        learnings=f"## 2026-11-30 an older lesson\n\n## {HEAD}\n") -> Path:
    (tmp_path / "log").mkdir()
    (tmp_path / "LEARNINGS.md").write_text("# Learnings\n\n" + learnings)
    if rec is not None:
        (tmp_path / "log" / "upkeep.json").write_text(json.dumps(rec))
    return tmp_path


def test_missing_record_fails(tmp_path):
    res, rc = upkeep.do_check(_ws(tmp_path))
    assert rc == 1 and res["status"] == "missing"


def test_complete_record_passes_and_warns_on_unmapped_tool(tmp_path, fake_gh):
    res, rc = upkeep.do_check(_ws(tmp_path, GOOD))
    assert rc == 0, res["problems"]
    assert any("my_board_script" in w for w in res["warnings"])
    assert not any("check_irdrop" in w for w in res["warnings"])
    # a bare #N is looked up in pcb-flow's repo; a PR URL by its number
    assert fake_gh == ["repos/Hive-RSI-Lab/hive-pcb-flow/issues/12",
                       "repos/Hive-RSI-Lab/hive-pcb-flow/issues/1700"]


def test_gamed_record_fails(tmp_path):
    """The shortcuts: an old lesson, a substring of a heading, a made-up ref,
    a bare sha, a tool this run never used, a shrug for a reason."""
    rec = {**GOOD,
           "improved": [{"tool": "check_made_up", "what": "tidied",
                         "ref": "0123abcd"}],
           "wished": [{"tool": "a calc", "why": "would help", "status": "filed",
                       "ref": "#999999"}],
           "lessons": ["an older lesson"]}
    ws = _ws(tmp_path, rec)
    probs = " ".join(upkeep.do_check(ws)[0]["problems"])
    assert "'0123abcd' is not a GitHub issue or PR" in probs
    assert "'check_made_up' is neither in tools_used" in probs
    assert "what is 6 characters" in probs and "why is 10 characters" in probs
    assert "'#999999' does not exist" in probs
    assert "'an older lesson' is not a `## ` heading" in probs
    rec["lessons"] = ["2026-11-30 an older lesson"]       # there before the draft
    (ws / "log" / "upkeep.json").write_text(json.dumps(rec))
    probs = " ".join(upkeep.do_check(ws)[0]["problems"])
    assert "already in LEARNINGS.md when the record was drafted" in probs


def test_unreachable_gh_and_hand_written_record_warn(tmp_path, monkeypatch):
    monkeypatch.setattr(upkeep, "gh_lookup", lambda path: ("unknown", None))
    rec = {k: v for k, v in GOOD.items() if k != "ts"}
    res, rc = upkeep.do_check(_ws(tmp_path, rec))
    assert rc == 0, res["problems"]
    warns = " ".join(res["warnings"])
    assert "could not be looked up" in warns and "age is not checked" in warns
    res, rc = upkeep.do_check(tmp_path, offline=True)
    assert rc == 0 and "--offline" in " ".join(res["warnings"])


def test_unreadable_record(tmp_path):
    ws = _ws(tmp_path)
    (ws / "log" / "upkeep.json").mkdir()
    res, rc = upkeep.do_check(ws)
    assert rc == 1 and res["status"] == "invalid"


def test_gh_paths():
    assert upkeep.gh_path("https://github.com/o/r/issues/5#x") == "repos/o/r/issues/5"
    assert upkeep.gh_path("https://github.com/o/r/pull/6/files") == "repos/o/r/issues/6"
    assert upkeep.gh_path("o/r#7") == "repos/o/r/issues/7"
    for bad in ("https://github.com/o/r/commit/abc1234", "https://github.com/o/r",
                "https://example.invalid/pr/1", "0123abcd"):
        assert upkeep.gh_path(bad) is None, bad


def test_ref_must_be_this_runs_pr_or_issue(tmp_path):
    """Any URL, a repo page, an ancient issue, the wrong kind, or a record
    stripped of learnings_at_draft: each fails."""
    rec = {**GOOD,
           "improved": [{"tool": "check_irdrop", "what": "reads plane splits as nets",
                         "ref": "https://example.com/x"},
                        {"tool": "check_irdrop", "what": "reads plane splits as nets",
                         "ref": "https://github.com/Hive-RSI-Lab/hive-pcb-flow"},
                        {"tool": "check_irdrop", "what": "reads plane splits as nets",
                         "ref": "#1700"}],
           "wished": [{"tool": "a bus calc", "why": "sized the pull-ups by hand",
                       "status": "filed", "ref": "#1"},
                      {"tool": "a bus calc", "why": "sized the pull-ups by hand",
                       "status": "filed", "ref": "#12"}]}
    del rec["learnings_at_draft"]
    probs = " ".join(upkeep.do_check(_ws(tmp_path, rec))[0]["problems"])
    assert "'https://example.com/x' is not a GitHub issue or PR" in probs
    assert "hive-pcb-flow' is not a GitHub issue or PR" in probs
    assert "'#1700' is an issue; this entry needs the PR" in probs
    assert "'#1' was opened 2025-01-01, long before" in probs
    assert "'#12' is a PR; a filed gap needs the issue" in probs
    assert "no learnings_at_draft" in probs


def test_nothing_improved_and_nothing_wished_fails_even_with_reasons(tmp_path):
    rec = {**GOOD, "improved": [], "wished": [],
           "improved_none": "every tool did its job on this board",
           "wished_none": "nothing was done by hand on this board"}
    res, rc = upkeep.do_check(_ws(tmp_path, rec))
    assert rc == 1
    assert any("both empty" in p for p in res["problems"])


def test_one_side_empty_needs_a_reason(tmp_path):
    rec = {**GOOD, "improved": []}
    res, rc = upkeep.do_check(_ws(tmp_path, rec))
    assert rc == 1 and any("improved_none" in p for p in res["problems"])
    rec["improved_none"] = "the checks this board ran all did their job"
    (tmp_path / "log" / "upkeep.json").write_text(json.dumps(rec))
    assert upkeep.do_check(tmp_path)[1] == 0


def test_bad_entries_and_lessons(tmp_path):
    rec = {**GOOD,
           "wished": [{"tool": "x", "why": "a reason long enough to pass",
                       "status": "later", "ref": "soon"}],
           "lessons": ["a lesson nobody wrote"]}
    res, rc = upkeep.do_check(_ws(tmp_path, rec))
    probs = " ".join(res["problems"])
    assert rc == 1
    assert "built or filed" in probs and "'soon'" in probs and "nobody wrote" in probs


def test_draft_fills_tools_from_reports_and_never_overwrites(tmp_path):
    ws = _ws(tmp_path)
    (ws / "reports" / "checks").mkdir(parents=True)
    (ws / "reports" / "gate-erc.json").write_text(json.dumps({"script": "gate"}))
    (ws / "reports" / "checks" / "summary.json").write_text(json.dumps(
        {"script": "verify_all", "checks": {"check_si": {}, "check_vias": {}}}))
    (ws / "reports" / "dfm.json").write_text(json.dumps({"script": "dfm_check"}))
    res, rc = upkeep.do_draft(ws)
    assert rc == 0 and res["tools_used"] == ["check_si", "check_vias", "dfm_check"]
    rec = json.loads((ws / "log" / "upkeep.json").read_text())
    assert rec["improved"] == [] and upkeep.do_check(ws)[1] == 1
    assert rec["learnings_at_draft"] == ["2026-11-30 an older lesson", HEAD]
    assert upkeep.do_draft(ws)[0]["status"] == "exists"


def test_cli_exit_codes(tmp_path):
    assert upkeep.main(["check", "--workspace", str(tmp_path / "nope")]) == 2
    ws = _ws(tmp_path, GOOD)
    assert upkeep.main(["check", "--workspace", str(ws), "--out", str(tmp_path / "o.json")]) == 0
    assert json.loads((tmp_path / "o.json").read_text())["status"] == "ok"

"""waiver_prune: only the entries a current gate result calls unmatched go."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import checklib  # noqa: E402
import gate  # noqa: E402
import state as state_mod  # noqa: E402
import waiver_prune  # noqa: E402

BOARD = "wb"
CHECKS = ("check_creepage", "check_current", "check_pdn")


def _finding(net, check="check_creepage", severity="error"):
    return {"check": check, "kind": "k", "severity": severity, "net": net,
            "refs": ["U1"], "pos": [1.0, 1.0], "msg": "x", "source": check}


def _wv(net, check="check_creepage", **over):
    return {"check": check, "kind": "k", "net": net,
            "reason": "3.1 mm at 48 V, 90 \u00b0C", "approved": "kim 2026-12-01",
            **over}


class Case:
    """A workspace whose verify gate runs for real on a made-up report."""

    def __init__(self, tmp: Path, monkeypatch):
        self.ws = tmp / "boards" / BOARD
        (self.ws / "kicad").mkdir(parents=True)
        self.board = self.ws / "kicad" / f"{BOARD}.kicad_pcb"
        self.board.write_text('(kicad_pcb (version 20260101) '
                              '(generator "test"))', encoding="utf-8")
        for name in ("constraints.json", "decoupling.json"):
            (self.ws / "kicad" / name).write_text("{}", encoding="utf-8")
        state_mod.State.init(self.ws, BOARD, "P8", force=True)
        self.report = self.ws / "reports" / "gate-verify.json"
        self.file = self.ws / "reports" / "verify-waivers.json"
        self.report.parent.mkdir(exist_ok=True)
        self.findings = [_finding("SW")]
        self.coverage = {"required": list(CHECKS), "ran": list(CHECKS)}
        monkeypatch.setattr(gate, "run_report_for_gate", self._verify)

    def _verify(self, _gate, board):
        return checklib.stamp(
            {"script": "verify_all", "board": BOARD, "status": "violations",
             "counts": checklib.summarize(self.findings), "checks": {},
             "coverage": self.coverage, "violations": self.findings}, board)

    def put(self, *entries, **dump):
        self.file.write_text(
            json.dumps({"_note": "\u00b0C", "waivers": entries},
                       **{"indent": 2, "ensure_ascii": False, **dump}) + "\n",
            encoding="utf-8")

    def nets(self):
        return [w["net"] for w in json.loads(
            self.file.read_text(encoding="utf-8"))["waivers"]]

    def gate(self, *argv):
        return gate.main(["--gate", "verify", str(self.board), "--out",
                          str(self.report), *argv])

    def prune(self, *argv):
        return waiver_prune.main(["--report", str(self.report), *argv])


@pytest.fixture
def case(tmp_path, monkeypatch):
    return Case(tmp_path, monkeypatch)


def _out(capsys):
    return json.loads(capsys.readouterr().out)


def test_stale_entries_go_and_the_gate_then_names_none(case, capsys):
    case.put(_wv("A"), _wv("SW"), _wv("B", "check_pdn"))
    assert case.gate() == 0
    assert "waiver_prune.py" in capsys.readouterr().err
    assert case.prune("--dry-run") == 0
    dry = _out(capsys)
    assert [r["index"] for r in dry["removed"]] == [0, 2]
    assert dry["removed"][0]["approved"] == "kim 2026-12-01"
    assert not dry["written"] and case.nets() == ["A", "SW", "B"]
    assert case.prune() == 0
    res = _out(capsys)
    assert res["written"] and res["kept"] == 1 and case.nets() == ["SW"]
    assert case.gate() == 0
    assert "waiver_prune.py" not in capsys.readouterr().err
    new = json.loads(case.report.read_text(encoding="utf-8"))
    assert new["waived_count"] == 1 and "waivers_unmatched" not in new


@pytest.mark.parametrize("gone", [{0}, {1}, {2}, {0, 1}, {1, 2}, {0, 1, 2}])
@pytest.mark.parametrize("nl", ["\n", "\r\n"])
def test_what_stays_keeps_its_own_text(gone, nl):
    kept = ['{"net": "A",  "refs": ["U1","U2"], "x": 1.50}',
            '{\n   "net": "], {\\"waivers\\": [", "reason": "\\u00b0C \u00b0C"\n  }',
            '{ "net": "C" }']
    raw = ('{ "_note": {"waivers": [1, 2]},\n "waivers": [\n  '
           + ",\n  ".join(kept) + '\n ],\n "after": [ 3 ]}\n').replace("\n", nl)
    new = waiver_prune.without(raw, gone)
    for i, text in enumerate(kept):
        assert (text.replace("\n", nl) in new) is (i not in gone)
    head, tail = raw.split('"waivers": [' + nl)[0], raw[raw.index(nl + ' ],'):]
    assert new.startswith(head)
    assert new.endswith(tail if len(gone) < 3 else tail.split("]", 1)[1])


@pytest.mark.parametrize("cov, says", [
    ({"ran": ["check_current", "check_pdn"]}, "did not run"),
    ({"nothing_to_judge": {"check_creepage": "no voltages"}}, "no voltages"),
    ({"not_judged": {"check_creepage": ["/A: read as 0 V"]}}, "read as 0 V"),
])
def test_nobody_looked_so_the_entry_stays(case, capsys, cov, says):
    case.coverage.update(cov)
    case.put(_wv("/A"), _wv("/A/B", "check_pdn"), _wv("SW"))
    case.gate()
    capsys.readouterr()
    assert case.prune() == 1
    res = _out(capsys)
    assert [(s["index"], says in s["problem"]) for s in res["skipped"]] \
        == [(0, True)]
    assert case.nets() == ["/A", "SW"]


def test_an_entry_naming_only_a_kind_needs_every_check(case, capsys):
    w = {k: v for k, v in _wv("A").items() if k != "check"}
    case.put(w)
    case.coverage["ran"] = ["check_current"]
    case.gate()
    assert case.prune() == 1 and case.nets() == ["A"]
    case.coverage["ran"] = list(CHECKS)
    case.gate()
    assert case.prune() == 0 and case.nets() == []


def test_a_fault_that_moved_keeps_its_reason(case, capsys):
    case.put(_wv("SW", pos=[9.0, 9.0]), _wv("GND", pos=[9.0, 9.0]))
    assert case.gate() == 1
    capsys.readouterr()
    assert case.prune() == 1
    assert "may have moved" in _out(capsys)["skipped"][0]["problem"]
    assert case.nets() == ["SW"]


def _edit_board(case):
    case.board.write_text('(kicad_pcb (version 20260102))', encoding="utf-8")


def _edit_waivers(case):
    case.put(_wv("SW"), _wv("A"))


def _old(case):
    p = case.ws / "state.json"
    p.write_text(re.sub(r'"ts": "20\d\d', '"ts": "2020',
                        p.read_text(encoding="utf-8")), encoding="utf-8")


def _newer_run(case):
    keep = case.report.read_text(encoding="utf-8")
    (case.ws / "kicad" / "constraints.json").write_text('{"a": 1}')
    case.gate()
    case.report.write_text(keep, encoding="utf-8")


def _raw_report(case):
    case.report.write_text(json.dumps(case._verify(None, case.board)))


def _no_hashes(case):
    res = json.loads(case.report.read_text(encoding="utf-8"))
    del res["input_hashes"]
    case.report.write_text(json.dumps(res), encoding="utf-8")


@pytest.mark.parametrize("change, says", [
    (_edit_board, "stale, run the gate again: changed or never recorded: pcb"),
    (_edit_waivers, "waivers"),
    (_old, "h ago"),
    (_newer_run, "not the last verify result"),
    (_raw_report, "not a gate.py result"),
    (_no_hashes, "which files it read"),
])
def test_a_result_that_is_not_current_is_refused(case, capsys, change, says):
    case.put(_wv("A"), _wv("SW"))
    case.gate()
    change(case)
    before = case.file.read_bytes()
    capsys.readouterr()
    assert case.prune() == 2
    assert says in _out(capsys)["error"]
    assert case.file.read_bytes() == before


def test_indexes_from_another_waiver_file_are_refused(case, tmp_path, capsys):
    case.put(_wv("SW"), _wv("SW"))
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"waivers": [_wv("A")]}), encoding="utf-8")
    case.gate("--waivers", str(other))
    capsys.readouterr()
    assert case.prune() == 2
    assert "another waiver file" in _out(capsys)["error"]
    assert case.nets() == ["SW", "SW"]


def test_nothing_stale_writes_nothing(case, capsys):
    case.put(_wv("SW"))
    case.gate()
    capsys.readouterr()
    assert case.prune() == 0
    res = _out(capsys)
    assert not res["written"] and not res["removed"]

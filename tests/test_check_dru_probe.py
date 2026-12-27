"""check_dru_probe: every rule in the board's .kicad_dru can fire (#2003).

The probe itself (kc.run_drc_probe) is tested in test_kc_gate.py; here the
check's own paths: nothing to judge, the ignored-file error, the row shape
the scorer matches on, and the planted fault on real kicad-cli.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import check_dru_probe as cdp  # noqa: E402
import checklib  # noqa: E402
import env  # noqa: E402
import kc  # noqa: E402

MUTANT = ROOT / "tests" / "golden" / "mutants" / "dru-rule-dead"
LIVE_AND_DEAD = ('(version 1)\n(rule "live" (constraint track_width '
                 '(min 0.1mm)))\n(rule "dead" (constraint clearance '
                 '(min 0.2mm))\n  (condition "A.NetName == \'NO_NET\'"))\n')


def _board(tmp_path, dru=None):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text("(kicad_pcb)\n", encoding="utf-8")
    if dru is not None:
        (tmp_path / "b.kicad_dru").write_text(dru, encoding="utf-8")
    return pcb


def test_no_rules_file_is_nothing_to_judge(tmp_path):
    rep, _ = cdp.run(["--pcb", str(_board(tmp_path))])
    assert rep["status"] == "pass" and rep["violations"] == []
    assert "no b.kicad_dru" in rep["nothing_to_judge"]


def test_no_kicad_cli_is_nothing_to_judge(monkeypatch, tmp_path):
    monkeypatch.setattr(env, "find_kicad_cli", lambda: None)
    rep, _ = cdp.run(["--pcb", str(_board(tmp_path, LIVE_AND_DEAD))])
    assert rep["violations"] == [] and "no kicad-cli" in rep["nothing_to_judge"]


def test_a_file_kicad_ignores_is_an_error_without_a_drc_run(monkeypatch,
                                                            tmp_path):
    """Unit errors drop the whole file (#1273): the check says so without
    running DRC, so it holds on a host with no kicad-cli too."""
    monkeypatch.setattr(env, "find_kicad_cli", lambda: None)
    pcb = _board(tmp_path, LIVE_AND_DEAD.replace("0.1mm", "0.1MM"))
    rep, _ = cdp.run(["--pcb", str(pcb)])
    assert [(v["kind"], v["severity"]) for v in rep["violations"]] == [
        ("rules_file_ignored", "error")]
    assert rep["violations"][0]["errors"]


def test_dead_rule_row_is_a_warning_the_scorer_matches(monkeypatch, tmp_path):
    """kc's rule_cannot_fire row becomes this check's finding: check and
    source are the script (score_checks keeps a finding by those), kind is
    kc's name and the rule is a field of its own."""
    seen = {}

    def fake(cli, pcb, *, gap_mm=1.0, keep=None):
        seen["gap"] = gap_mm
        return {"status": "violations", "fired": 1, "kicad_version": "10",
                "runs": [{"raised": 2, "fired": 1, "checks_at_cap": []}],
                "skipped": [],
                "rules": [{"rule": "live", "hits": 3, "kinds": {"Track": 3},
                           "run": 1},
                          {"rule": "dead", "hits": 0, "kinds": {},
                           "run": None},
                          {"rule": "floor", "hits": 0, "kinds": {},
                           "covered_by": ["live"]}],
                "violations": [{
                    "check": "rule_cannot_fire", "severity": "warning",
                    "pos": None, "layer": None, "net": None, "refs": [],
                    "msg": 'b.kicad_dru: rule "dead" gave no DRC hit',
                    "source": "drc"}]}
    monkeypatch.setattr(env, "find_kicad_cli", lambda: Path("kicad-cli"))
    monkeypatch.setattr(kc, "run_drc_probe", fake)
    rep, _ = cdp.run(["--pcb", str(_board(tmp_path, LIVE_AND_DEAD)),
                      "--gap-mm", "0.5"])
    assert seen["gap"] == 0.5 and rep["status"] == "violations"
    (v,) = rep["violations"]
    assert (v["check"], v["source"], v["kind"], v["rule"], v["severity"]) == (
        cdp.SCRIPT, cdp.SCRIPT, "rule_cannot_fire", "dead", "warning")
    assert [(r["rule"], r["hits"]) for r in rep["rules"]] == [
        ("live", 3), ("dead", 0), ("floor", 0)]
    assert [r.get("covered_by") for r in rep["rules"]] == [
        None, None, ["live"]]


def test_a_probe_error_is_a_check_error(monkeypatch, tmp_path):
    monkeypatch.setattr(env, "find_kicad_cli", lambda: Path("kicad-cli"))
    monkeypatch.setattr(kc, "run_drc_probe",
                        lambda *a, **k: {"status": "error", "error": "boom"})
    with pytest.raises(checklib.CheckError, match="boom"):
        cdp.run(["--pcb", str(_board(tmp_path, LIVE_AND_DEAD))])


@pytest.mark.smoke
def test_planted_dead_rule_on_real_kicad(tmp_path):
    """dru-rule-dead on real kicad-cli: the width floor on every track
    fires once raised; the A.Reference clearance rule can't, and is the one
    warning. The committed mutant is never written."""
    if env.find_kicad_cli() is None:
        pytest.skip("kicad-cli not installed")
    for f in MUTANT.iterdir():
        shutil.copy(f, tmp_path / f.name)
    rep, _ = cdp.run(["--pcb", str(tmp_path / "blinky2.kicad_pcb")])
    hits = {r["rule"]: r["hits"] for r in rep["rules"]}
    assert hits["all_tracks"] > 0 and hits["u1_track_clearance"] == 0, hits
    assert [(v["kind"], v.get("rule")) for v in rep["violations"]] == [
        ("rule_cannot_fire", "u1_track_clearance")]

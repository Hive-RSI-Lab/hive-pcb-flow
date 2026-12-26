"""A run that could not judge leaves no older verdict at its --out (#1934).

check_calcs met a YAML error, gate a missing input, and each printed its error
and left the last run's PASS on disk, where the next gate read it."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import checklib  # noqa: E402


def _run(script, *args):
    return subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)],
                          capture_output=True, text=True, timeout=120)


def _pass(path, script):
    path.write_text(json.dumps({"script": script, "status": "pass",
                                "violations": []}), encoding="utf-8")
    return path


def test_a_failed_check_takes_its_old_pass_back(tmp_path):
    calcs = tmp_path / "calcs.yaml"
    calcs.write_text("a: [1\nb: }\n", encoding="utf-8")
    rep = _pass(tmp_path / "calcs.json", "check_calcs")
    r = _run("check_calcs.py", "--ledger", calcs, "--out", rep)
    assert r.returncode == 2, r.stdout + r.stderr
    got = json.loads(rep.read_text("utf-8"))
    assert got["status"] == "error" and got["replaced_status"] == "pass"
    assert got["error"] and got["error"] in json.loads(r.stdout)["error"]


def test_gate_with_a_missing_input_takes_its_old_pass_back(tmp_path):
    rep = _pass(tmp_path / "gate.json", "gate")
    r = _run("gate.py", "--gate", "erc", tmp_path / "none.kicad_sch",
             "--out", rep)
    assert r.returncode == 2, r.stdout + r.stderr
    assert json.loads(rep.read_text("utf-8"))["status"] == "error"


def test_a_bad_argument_takes_it_back_too(tmp_path):
    rep = _pass(tmp_path / "calcs.json", "check_calcs")
    r = _run("check_calcs.py", "--no-such-flag", f"--out={rep}")
    assert r.returncode == 2
    assert json.loads(rep.read_text("utf-8"))["status"] == "error"


@pytest.mark.parametrize("text", [
    json.dumps({"script": "gate", "status": "pass"}),   # another script's
    json.dumps({"script": "check_calcs"}),              # no verdict in it
    json.dumps([1, 2]), "(kicad_pcb)", ""])
def test_any_other_file_is_left_alone(tmp_path, text):
    f = tmp_path / "x"
    f.write_text(text, encoding="utf-8")
    assert checklib.retire_report("check_calcs", str(f), "boom") is False
    assert f.read_text("utf-8") == text


def test_nothing_there_and_no_out_are_quiet(tmp_path):
    for out in (None, str(tmp_path), str(tmp_path / "none.json")):
        assert checklib.retire_report("check_calcs", out, "boom") is False
    assert list(tmp_path.iterdir()) == []


def test_a_script_called_inside_another_leaves_the_callers_report(
        tmp_path, monkeypatch, capsys):
    rep = _pass(tmp_path / "r.json", "check_calcs")

    def boom():
        raise ValueError("no")

    monkeypatch.setattr(sys, "argv", ["gate.py", "--out", str(rep)])
    assert checklib.cli_wrap("check_calcs", boom) == 2
    assert json.loads(rep.read_text("utf-8"))["status"] == "pass"
    monkeypatch.setattr(sys, "argv", ["check_calcs.py", "--out", str(rep)])
    assert checklib.cli_wrap("check_calcs", boom) == 2
    assert json.loads(rep.read_text("utf-8"))["error"] == "ValueError: no"

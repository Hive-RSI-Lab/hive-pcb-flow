""".github/report-failure.sh: a failed smoke or slow run names its tests, in an annotation and an issue."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / ".github/report-failure.sh"
WORKFLOWS = REPO / ".github/workflows"
pytestmark = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs bash")


def _report(tmp_path, *logs, issue="1", open_issue=""):
    """The run's output, and what a stand-in gh was asked to do (its arguments, then the body it was given)."""
    gh = tmp_path / "bin/gh"
    gh.parent.mkdir()
    gh.write_text('#!/bin/sh\necho "$*" >> "$ASKED"\n[ "$2" = list ] && { echo "$OPEN"; exit 0; }\n'
                  'for a; do last=$a; done\ncat "$last" >> "$ASKED"\n')
    gh.chmod(0o755)
    asked = tmp_path / "asked"
    asked.write_text("")
    r = subprocess.run(["bash", str(SCRIPT), "slow tests", *map(str, logs)], capture_output=True, text=True,
                       env={**os.environ, "PATH": f"{gh.parent}:{os.environ['PATH']}", "ASKED": str(asked),
                            "OPEN": open_issue, "OPEN_ISSUE": issue, "REPO": "o/r", "RUN": "https://run/1"})
    assert r.returncode == 0, r.stderr
    return r.stdout, asked.read_text()


def _log(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text)
    return p


def test_a_scheduled_failure_opens_an_issue_that_names_the_tests(tmp_path):
    a = _log(tmp_path, "a.log", "FAILED tests/test_a.py::test_one - assert 90% == 1\n1 failed\n")
    b = _log(tmp_path, "b.log", "3 passed\n")
    c = _log(tmp_path, "c.log", "ERROR tests/test_c.py::test_three - boom\n")
    out, asked = _report(tmp_path, a, b, c)
    assert out.startswith("::error title=slow tests failed::FAILED tests/test_a.py::test_one - assert 90%25 == 1%0AERROR")
    assert out.count("\n") == 1  # an annotation is one line
    assert "issue create -R o/r --title Scheduled slow tests failed on main" in asked
    assert "https://run/1" in asked and "ERROR tests/test_c.py::test_three - boom" in asked


def test_an_open_issue_gets_a_comment(tmp_path):
    _, asked = _report(tmp_path, _log(tmp_path, "a.log", "FAILED tests/test_a.py::test_one\n"), open_issue="917")
    assert "issue comment 917" in asked and "issue create" not in asked


def test_only_a_scheduled_run_touches_issues(tmp_path):
    out, asked = _report(tmp_path, _log(tmp_path, "a.log", "FAILED tests/test_a.py::test_one\n"), issue="0")
    assert "test_one" in out and asked == ""


def test_a_run_cut_off_before_its_summary_still_says_something(tmp_path):
    out, asked = _report(tmp_path, _log(tmp_path, "a.log", "tests/test_a.py ..\nTerminated\n"), tmp_path / "none.log")
    assert "No test is named as failed" in out and "Terminated" in asked


def test_no_log_at_all(tmp_path):
    out, asked = _report(tmp_path, tmp_path / "none.log")
    assert "No log" in out and "No log" in asked


@pytest.mark.parametrize("flow", ["smoke.yml", "slow.yml"])
def test_the_workflow_asks_pytest_for_the_lines_the_report_reads(flow, tmp_path):
    """-rs alone replaces pytest.ini's -rfEX, and a failure then has no FAILED line (#917)."""
    flags = re.search(r"bin/hwde test-\w+ (-r\w+)", (WORKFLOWS / flow).read_text()).group(1)
    (tmp_path / "test_x.py").write_text("def test_bad():\n    assert 0\n")
    r = subprocess.run([sys.executable, "-m", "pytest", "-c", str(REPO / "pytest.ini"), f"--rootdir={tmp_path}", flags,
                        f"--basetemp={tmp_path / 'b'}", "test_x.py"], cwd=tmp_path, capture_output=True, text=True)
    assert re.search(r"^FAILED .*test_bad", r.stdout, re.M), r.stdout + r.stderr

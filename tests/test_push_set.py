"""`pcb-flow test-push` (bin/push_set.py): every test it names is there and is one
the per-PR test runs too, one red group fails it, and on H2 only its big
groups wait for a slot in heavy's quick lane. bin/git-pre-push stops a push on
a red test and on nothing else, and logs what each push was told."""
from __future__ import annotations

import ast
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests import conftest, test_heavy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import push_set  # noqa: E402

NAMED = [t for tests in push_set.PUSH.values() for t in tests]


@pytest.mark.parametrize("nodeid", NAMED)
def test_a_named_test_exists_and_the_per_pr_test_runs_it(nodeid):
    file, _, name = nodeid.partition("::")
    tree = ast.parse((ROOT / file).read_text(encoding="utf-8"))
    tests = {f.name: f for f in tree.body
             if isinstance(f, ast.FunctionDef) and f.name.startswith("test_")}
    picked = [name] if name else list(tests)
    assert picked and set(picked) <= set(tests), f"{nodeid}: renamed or gone; fix PUSH in bin/push_set.py"
    for n in picked:
        assert f"{file}::{n}" not in conftest.SLOW, f"{n} is slow: not for test-push"
        marks = " ".join(ast.unparse(d) for d in tests[n].decorator_list)
        assert not any(m in marks for m in ("mark.smoke", "mark.net", "mark.slow", "mark.em")), marks


def test_one_red_job_fails_the_run_and_shows_its_output(capfd):
    py = sys.executable
    good, bad = [py, "-c", "print('quiet')"], [py, "-c", "print('the reason'); raise SystemExit(1)"]
    assert push_set.run({"a": good, "b": bad}) == 1
    out = capfd.readouterr().out
    assert "the reason" in out and "FAILED  b" in out and "ok  a" in out and "quiet" not in out
    assert push_set.run({"a": good}) == 0


def test_a_job_killed_from_outside_is_no_verdict(capfd):
    killed = [sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"]
    assert push_set.run({"a": killed}) == 75
    assert " failed: " not in capfd.readouterr().out


SLEEP = [sys.executable, "-c", "import time; print('queued', flush=True); time.sleep(60)"]


def test_what_is_late_is_stopped_and_the_rest_still_counts(capfd):
    good = [sys.executable, "-c", "pass"]
    t0 = time.monotonic()
    assert push_set.run({"a": good, "b": SLEEP}, by=3) == 75
    assert "test-push: 1 of 2 passed. No answer from: b" in capfd.readouterr().out
    bad = [sys.executable, "-c", "raise SystemExit(1)"]
    assert push_set.run({"a": bad, "b": SLEEP}, by=3) == 1
    assert "test-push: 1 failed: a. CI would be red too. No answer from: b" in capfd.readouterr().out
    assert time.monotonic() - t0 < 40


def test_a_stopped_job_leaves_nothing_running(tmp_path):
    """heavy runs a job under `timeout`, which puts it in a group of its own."""
    pid = tmp_path / "pid"
    job = ["sh", "-c", f"timeout 60 sh -c 'echo $$ >{pid}; exec sleep 60'; true"]
    assert push_set.run({"big": job}, by=2) == 75
    for _ in range(50):
        try:
            os.kill(int(pid.read_text()), 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    pytest.fail("the job under timeout still runs")


def test_a_red_light_group_does_not_wait_for_the_queue(capfd):
    good, bad = [sys.executable, "-c", "pass"], [sys.executable, "-c", "raise SystemExit(1)"]
    t0 = time.monotonic()
    assert push_set.run({"a": bad, "b": good, "big": SLEEP}, waits={"big"}) == 1
    assert time.monotonic() - t0 < 40
    assert "1 failed: a." in capfd.readouterr().out


def _push(tmp_path, monkeypatch, says, rc, *args):
    """git push through bin/git-pre-push with a stand-in for test-push; (rc, stderr, pushed)."""
    for k in [k for k in os.environ if k.startswith("GIT_")]:
        monkeypatch.delenv(k)
    repo, far = tmp_path / "repo", tmp_path / "far.git"
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
           "-c", f"core.hooksPath={repo / 'hooks'}"]
    subprocess.run(["git", "init", "-q", "--bare", str(far)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "b", str(repo)], check=True)
    for d in ("bin", "hooks"):
        (repo / d).mkdir()
    shutil.copy(ROOT / "bin" / "git-pre-push", repo / "hooks" / "pre-push")
    fake = repo / "bin" / "pcb-flow"
    fake.write_text(f"#!/bin/sh\n[ -z \"$GIT_DIR\" ] || echo 'test-push: 1 failed: GIT_DIR leaked'\n{says}\nexit {rc}\n")
    fake.chmod(0o755)
    subprocess.run([*git, "add", "bin"], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)
    r = subprocess.run([*git, "push", "-q", *args, str(far), "b"], capture_output=True, text=True, timeout=60)
    there = subprocess.run(["git", "-C", str(far), "rev-parse", "-q", "--verify", "b"], capture_output=True)
    return r.returncode, r.stderr, there.returncode == 0


@pytest.mark.parametrize("says,rc,args,pushed,logged", [
    ("echo 'test-push: all passed'", 0, [], True, "passed"),
    ("echo the reason; echo 'test-push: 1 failed: lists. CI would be red too'", 1, [], False, "red"),
    ("echo 'test-push: 1 failed: lists. CI would be red too'", 1, ["--no-verify"], True, None),
    ("echo 'test-push: 4 of 5 passed. No answer from: lists'", 75, [], True, "partly"),
    ("echo 'test-push: 0 of 5 passed. No answer from: lists'", 75, [], True, "none"),
    ("sleep 20", 0, [], True, "none"),
])
def test_only_a_red_test_stops_a_push(tmp_path, monkeypatch, says, rc, args, pushed, logged):
    monkeypatch.setenv("HWDE_PUSH_WAIT", "2")
    monkeypatch.setenv("HWDE_HOME", str(tmp_path / "state"))
    got, err, there = _push(tmp_path, monkeypatch, says, rc, *args)
    assert (got == 0, there) == (pushed, pushed), err
    assert pushed or "the reason" in err, err
    log = tmp_path / "state" / "pushes.tsv"
    lines = [ln.split("\t") for ln in log.read_text().splitlines()] if log.exists() else []
    assert [ln[1] for ln in lines] == ([logged] if logged else []), lines
    assert all(len(ln) == 6 for ln in lines), lines


def test_a_log_that_cannot_be_written_stops_no_push(tmp_path, monkeypatch):
    (tmp_path / "file").write_text("")
    monkeypatch.setenv("HWDE_HOME", str(tmp_path / "file"))
    got, err, there = _push(tmp_path, monkeypatch, "echo 'test-push: all passed'", 0)
    assert (got, there) == (0, True), err


def test_a_group_whose_test_is_gone_is_red(tmp_path, monkeypatch, capfd):
    monkeypatch.setattr(push_set, "PUSH", {"g": ["tests/test_push_set.py::test_not_there"]})
    job = push_set.jobs(tmp_path)["g"]
    assert push_set.run({"g": job}) == 1


def test_on_h2_only_the_big_groups_wait_for_a_slot(tmp_path):
    lines = test_heavy._run(tmp_path, ["test-push"], heavy_op=False)
    assert not [ln for ln in lines if ln.startswith("heavy ")], lines
    ran = [ln for ln in lines if ln.startswith("python held=1 ")]
    assert len(ran) == 1 and ran[0].endswith("bin/push_set.py --lane"), lines
    asks = {name for name, cmd in push_set.jobs(tmp_path, lane=True).items() if "heavy" in cmd}
    assert asks == push_set.HEAVY and asks < set(push_set.PUSH)
    assert not [cmd for cmd in push_set.jobs(tmp_path).values() if "heavy" in cmd]


def test_the_suite_still_takes_the_long_queue(tmp_path):
    lines = test_heavy._run(tmp_path, ["test"], heavy_op=False)
    assert lines[0].startswith("heavy ") and "--quick" not in lines[0], lines
    ran = [ln for ln in lines if ln.startswith("python held=1 ")]
    assert len(ran) == 1 and " -m pytest -m not smoke" in ran[0], lines

"""`pcb-flow test-push` (bin/push_set.py): every test it names is there and is one
the per-PR test runs too, one red group fails it, and on H2 it goes to heavy's
quick lane and not behind the hours-long runs. bin/git-pre-push stops a push on
a red test and on nothing else."""
from __future__ import annotations

import ast
import os
import shutil
import subprocess
import sys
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


@pytest.mark.parametrize("says,rc,args,pushed", [
    ("echo 'test-push: all passed'", 0, [], True),
    ("echo the reason; echo 'test-push: 1 failed: lists. CI would be red too'", 1, [], False),
    ("echo 'test-push: 1 failed: lists. CI would be red too'", 1, ["--no-verify"], True),
    ("echo 'test-push: no answer, stopped before the end: lists'", 75, [], True),
    ("sleep 20", 0, [], True),
])
def test_only_a_red_test_stops_a_push(tmp_path, monkeypatch, says, rc, args, pushed):
    monkeypatch.setenv("HWDE_PUSH_WAIT", "2")
    got, err, there = _push(tmp_path, monkeypatch, says, rc, *args)
    assert (got == 0, there) == (pushed, pushed), err
    assert pushed or "the reason" in err, err


def test_a_group_whose_test_is_gone_is_red(tmp_path, monkeypatch, capfd):
    monkeypatch.setattr(push_set, "PUSH", {"g": ["tests/test_push_set.py::test_not_there"]})
    job = push_set.jobs(tmp_path)["g"]
    assert push_set.run({"g": job}) == 1


def test_on_h2_it_takes_the_quick_lane(tmp_path):
    lines = test_heavy._run(tmp_path, ["test-push"], heavy_op=False)
    assert lines[0].startswith("heavy --quick "), lines
    ran = [ln for ln in lines if ln.startswith("python held=1 ")]
    assert len(ran) == 1 and "bin/push_set.py" in ran[0], lines


def test_the_suite_still_takes_the_long_queue(tmp_path):
    lines = test_heavy._run(tmp_path, ["test"], heavy_op=False)
    assert lines[0].startswith("heavy ") and "--quick" not in lines[0], lines
    ran = [ln for ln in lines if ln.startswith("python held=1 ")]
    assert len(ran) == 1 and " -m pytest -m not smoke" in ran[0], lines

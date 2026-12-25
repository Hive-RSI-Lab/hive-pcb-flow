"""pcb-flow test-push: the quick checks to run before a push.

    pcb-flow test-push          lint, the capability map and the tests in PUSH
    pcb-flow test-push --list   only name them

Most red CI runs come from a few tests that hold a list against the code (every
check has a planted fault, every constraint key is in the fixture), and the
author learned of it 40 to 60 minutes after the push. Of the 45 red `ci` runs of
2026-12-21 to 25, 31 had one of these tests red. They run side by side, in about
a minute. This is not the per-PR test: CI still runs the whole suite.

On H2 (`--lane`, which bin/pcb-flow adds) only the groups in HEAVY wait for a
slot in heavy's quick lane; the light ones start at once. Until 2026-12-25 the
whole run waited, over 50 s for half of that lane's jobs, and the pre-push hook
gave up unanswered. The light groups catch 27 of the 32 red runs any group does.
HWDE_PUSH_BY=SECONDS (the hook sets it) stops what is still going by then.

Add a test here when it goes red in CI on changes that never touched its file,
needs no KiCad and takes seconds. tests/test_push_set.py holds the names.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The groups run at the same time, so the slowest one sets the time.
PUSH = {
    "constraint keys": [
        "tests/test_constraints_consumer_keys.py",
    ],
    "planted faults": [
        "tests/test_strength.py::test_a_check_with_no_planted_fault_is_a_miss",
        "tests/test_strength.py::test_a_finding_kind_with_no_planted_fault_is_a_miss",
    ],
    "lists": [
        "tests/test_errata_corpus.py::test_every_registered_check_runs_in_the_sweep_or_is_left_out_by_issue",
        "tests/test_finding_kinds.py::test_the_table_holds_for_every_verify_check",
        "tests/test_gate_record.py::test_full_run_recipe_and_skill_state_the_gate_form",
        "tests/test_golden.py::test_manifest_complete",
        "tests/test_learnlib_root.py::test_module_triage_passes_with_real_sources",
        "tests/test_named_commands.py::test_every_command_a_script_names_is_runnable",
        "tests/test_scripts_isolated_imports.py::test_every_script_puts_the_folders_it_imports_from_on_sys_path",
        "tests/test_step_connectors.py::test_set_phase_lists_on_entry_only",
        "tests/test_strength.py::test_every_check_and_finding_kind_has_a_planted_fault",
    ],
}

# Groups too big to start unasked on a shared machine: one reads every script
# (840 MB), one runs the checks on every planted fault, four at a time (770 MB).
HEAVY = {"constraint keys", "planted faults"}
# A slot nobody waits for any more is given back, not kept for later.
LANE = ["env", "H2_HEAVY_KEEP_WAIT=0", "heavy", "--quick"]


def jobs(scratch: Path, lane: bool = False) -> dict[str, list[str]]:
    """What runs, by name: CI's lint job, then a pytest for each group. With
    `lane` the HEAVY ones ask heavy's quick lane for a slot."""
    wrapper = str(ROOT / "bin" / "pcb-flow")
    out = {"lint": [wrapper, "lint"], "capability map": [wrapper, "capmap", "--check"]}
    for i, (name, tests) in enumerate(PUSH.items()):
        ask = LANE if lane and name in HEAVY else []
        out[name] = [*ask, sys.executable, "-m", "pytest", f"--basetemp={scratch / f'g{i}'}", *tests]
    return out


def _tree(pid: int) -> list[int]:
    """pid and every process under it. Its group isn't enough: the `timeout`
    that heavy starts a job with makes a group of its own."""
    kids: dict[int, list[int]] = {}
    for line in subprocess.run(["ps", "-eo", "ppid=,pid="], capture_output=True,
                               text=True).stdout.splitlines():
        up, one = map(int, line.split())
        kids.setdefault(up, []).append(one)
    out = [pid]
    for p in out:
        out += kids.get(p, [])
    return out


def _stop(p: subprocess.Popen) -> None:
    pids = _tree(p.pid)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in pids:
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        try:
            p.wait(5)
            return
        except subprocess.TimeoutExpired:
            pass


def run(todo: dict[str, list[str]], by: float | None = None, waits: set[str] = frozenset()) -> int:
    """Run them side by side; print each one that failed whole, the rest in a line.
    Whatever still runs after `by` seconds is stopped, unanswered; so is a job in
    `waits` once the others are through and one of them is red."""
    t0 = time.monotonic()
    failed, no_answer = [], []
    going = {}
    with tempfile.TemporaryDirectory(prefix="push-out-") as tmp:
        try:
            for i, (name, cmd) in enumerate(todo.items()):
                out = Path(tmp) / str(i)
                with out.open("wb") as f:
                    going[name] = (subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=f,
                                                    stderr=subprocess.STDOUT), out)
            while going:
                took = time.monotonic() - t0
                late = by is not None and took > by
                enough = bool(failed) and set(going) <= set(waits)
                for name, (p, out) in list(going.items()):
                    rc = p.poll()
                    if rc is None and not (late or enough):
                        continue
                    if rc is None:
                        _stop(p)
                    del going[name]
                    if rc is None or rc < 0 or rc in (124, 137, 143):  # stopped: no verdict
                        no_answer.append(name)
                    elif rc:
                        failed.append(name)
                    if rc:
                        print(out.read_text(encoding="utf-8", errors="replace").rstrip())
                    word = "stopped" if name in no_answer else "FAILED" if rc else "ok"
                    print(f"{word}  {name} ({took:.0f} s, rc {rc})", flush=True)
                time.sleep(0.1)
        finally:
            for p, _ in going.values():
                _stop(p)
    left = f" No answer from: {', '.join(no_answer)}" if no_answer else ""
    if failed:
        print(f"test-push: {len(failed)} failed: {', '.join(failed)}. CI would be red too.{left}")
        return 1
    if no_answer:
        passed = len(todo) - len(no_answer)
        print(f"test-push: {passed} of {len(todo)} passed.{left}")
        return 75
    print("test-push: all passed. CI still runs the whole suite")
    return 0


def main(argv: list[str]) -> int:
    if argv == ["--list"]:
        for name, tests in PUSH.items():
            print(f"{name}:", *tests, sep="\n  ")
        return 0
    lane = argv == ["--lane"]
    if argv and not lane:
        print("usage: pcb-flow test-push [--list]", file=sys.stderr)
        return 2
    by = os.environ.get("HWDE_PUSH_BY")
    # Stopped from outside (the hook's own limit): stop the groups too.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    with tempfile.TemporaryDirectory(prefix="push-", dir=os.environ.get("TMPDIR")) as tmp:
        return run(jobs(Path(tmp), lane), float(by) if by else None, HEAVY if lane else set())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

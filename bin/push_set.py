"""pcb-flow test-push: the quick checks to run before a push.

    pcb-flow test-push          lint, the capability map and the tests in PUSH
    pcb-flow test-push --list   only name them

Most red CI runs come from a few tests that hold a list against the code (every
check has a planted fault, every constraint key is in the fixture), and the
author learned of it 40 to 60 minutes after the push. Of the 45 red `ci` runs of
2026-12-21 to 25, 31 had one of these tests red. They run side by side, in about
a minute. This is not the per-PR test: CI still runs the whole suite.

Add a test here when it goes red in CI on changes that never touched its file,
needs no KiCad and takes seconds. tests/test_push_set.py holds the names.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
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
    ],
}


def jobs(scratch: Path) -> dict[str, list[str]]:
    """What runs, by name: CI's lint job, then a pytest for each group."""
    wrapper = str(ROOT / "bin" / "pcb-flow")
    out = {"lint": [wrapper, "lint"], "capability map": [wrapper, "capmap", "--check"]}
    for i, (name, tests) in enumerate(PUSH.items()):
        out[name] = [sys.executable, "-m", "pytest", f"--basetemp={scratch / f'g{i}'}", *tests]
    return out


def run(todo: dict[str, list[str]]) -> int:
    """Run them side by side; print each one that failed whole, the rest in a line."""
    def one(item):
        name, cmd = item
        t0 = time.monotonic()
        r = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, errors="replace")
        return name, r.returncode, r.stdout, time.monotonic() - t0

    failed, killed = [], []
    with ThreadPoolExecutor(len(todo)) as pool:
        for name, rc, text, took in pool.map(one, todo.items()):
            if rc < 0 or rc in (124, 137, 143):  # stopped from outside: no verdict
                killed.append(name)
            elif rc:
                failed.append(name)
            if rc:
                print(text.rstrip())
            print(f"{'FAILED' if rc else 'ok'}  {name} ({took:.0f} s, rc {rc})", flush=True)
    if failed:
        print(f"test-push: {len(failed)} failed: {', '.join(failed)}. CI would be red too")
        return 1
    if killed:
        print(f"test-push: no answer, stopped before the end: {', '.join(killed)}")
        return 75
    print("test-push: all passed. CI still runs the whole suite")
    return 0


def main(argv: list[str]) -> int:
    if argv == ["--list"]:
        for name, tests in PUSH.items():
            print(f"{name}:", *tests, sep="\n  ")
        return 0
    if argv:
        print("usage: pcb-flow test-push [--list]", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="push-", dir=os.environ.get("TMPDIR")) as tmp:
        return run(jobs(Path(tmp)))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

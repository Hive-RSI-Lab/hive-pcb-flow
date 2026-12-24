"""The usage estimate a board job posts before its first design step
(bin/usage_estimate.py, goal-to-board G5a): the table from a stub step list
and a stub usage log, "no data yet" for a step with no past run, the
derivation from a run log and the boards' phase marks, and the marks
state.py now writes. Stdlib only, no KiCad."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "bin"))
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import usage_estimate as ue  # noqa: E402


def _stub(tmp_path):
    steps = tmp_path / "steps.md"
    steps.write_text("P0 Intake\nP1 Research\nP4 Schematic\n")
    usage = tmp_path / "usage.jsonl"
    usage.write_text("\n".join(json.dumps(r) for r in [
        {"job": "a", "step": "P0", "model": "opus", "cost_usd": 1.0},
        {"job": "a", "step": "P0", "model": "opus", "cost_usd": 0.5},
        {"job": "b", "step": "P0", "model": "sonnet", "cost_usd": 3.0},
        {"job": "c", "step": "P0", "model": "opus", "cost_usd": 2.0},
        {"job": "a", "step": "P1", "model": "sonnet", "cost_usd": 0.25},
    ]) + "\n")
    return steps, usage


def test_stub_table(tmp_path):
    steps, usage = _stub(tmp_path)
    out = subprocess.run([sys.executable, "-I", str(REPO / "bin" / "usage_estimate.py"),
                          "--steps", str(steps), "--usage", str(usage)],
                         capture_output=True, text=True, check=True).stdout
    rows = {ln.split("|")[1].strip(): [c.strip() for c in ln.split("|")[2:-1]]
            for ln in out.splitlines() if ln.startswith("| P")}
    assert list(rows) == ["P0 Intake", "P1 Research", "P4 Schematic"]
    # P0: job a spent 1.5 over two runs, b 3.0, c 2.0 -> median 2.0, range 1.5 to 3.0
    assert rows["P0 Intake"][1:] == ["3", "$2.00", "$1.50 to $3.00"]
    assert "opus, sonnet" in rows["P0 Intake"][0]
    assert rows["P1 Research"][1:] == ["1", "$0.25", "$0.25 to $0.25"]
    # a step no past job reached is said so, never a number
    assert rows["P4 Schematic"][1:] == ["0", "no data yet", ""]
    assert "1 step (P4) has no data yet" in out
    assert "Typical total $2.25" in out


def test_no_data_at_all(tmp_path):
    steps, _ = _stub(tmp_path)
    empty = tmp_path / "none.jsonl"
    empty.write_text("")
    est = ue.estimate(ue.read_steps(steps), {}, [])
    assert [r["jobs"] for r in est["rows"]] == [0, 0, 0]
    assert est["total_typical"] is None and est["steps_without_data"] == ["P0", "P1", "P4"]
    out = ue.table(est)
    # a new owner reads one sentence, not a table of empty steps
    assert out == ue.FIRST_JOB and "|" not in out and "\n" not in out and "$" not in out


def test_recipe_steps_and_plan_models():
    """The default step list is the full-run recipe, P0 to P10, and each
    step's model comes from the playbook's tiers for the roles it names."""
    steps = ue.read_steps(ue.RECIPE)
    assert [s["id"] for s in steps] == [f"P{i}" for i in range(11)]
    tiers = ue.read_tiers(ue.PLAYBOOK)
    assert tiers, "the playbook's spawn-tier table was not found"
    plans = {s["id"]: ue.plan_models(s, tiers) for s in steps}
    assert all(p for p in plans.values())
    named = {m for p in plans.values() for m in p.split(", ")}
    # lookups go to a small model and design judgment to a large one
    assert named & set(ue.SMALL) and named - set(ue.SMALL) - {"the job's own run"}


def test_derived_from_run_log_and_marks(tmp_path):
    """A run's cost is how far its session's end passed the session's highest
    earlier figure, split over the phases its agent set on that run's thread,
    by time; a mark on another thread, and a run with no mark, count nowhere."""
    log = tmp_path / "log.jsonl"
    ev = [
        # session s1: two runs; the second's end says 5.0, so it spent 3.0
        {"event": "start", "name": "a1", "session": "s1", "thread": "kiln", "model": "opus", "at": "2026-12-01T10:00:00Z"},
        {"event": "end", "name": "a1", "session": "s1", "cost": 2.0, "at": "2026-12-01T10:10:00Z"},
        {"event": "start", "name": "a1", "session": "s1", "thread": "kiln", "model": "opus", "at": "2026-12-01T11:00:00Z"},
        {"event": "end", "name": "a1", "session": "s1", "cost": 5.0, "at": "2026-12-01T11:10:00Z"},
        # same agent on another thread: not this board's
        {"event": "start", "name": "a1", "session": "s2", "thread": "other", "model": "opus", "at": "2026-12-01T12:00:00Z"},
        {"event": "end", "name": "a1", "session": "s2", "cost": 9.0, "at": "2026-12-01T12:10:00Z"},
        # an agent that set no phase
        {"event": "start", "name": "b2", "session": "s3", "thread": "kiln", "model": "sonnet", "at": "2026-12-01T10:00:00Z"},
        {"event": "end", "name": "b2", "session": "s3", "cost": 7.0, "at": "2026-12-01T10:10:00Z"},
    ]
    log.write_text("\n".join(json.dumps(e) for e in ev) + "\nnot json\n")
    ws = tmp_path / "boards" / "kiln"
    ws.mkdir(parents=True)
    (ws / "state.json").write_text(json.dumps({"history": [
        {"event": "init", "phase": "P0", "agent": "a1", "thread": "kiln", "utc": "2026-12-01T10:00:00Z"},
        # P1 set halfway through the first run
        {"event": "phase", "phase": "P1", "agent": "a1", "thread": "kiln", "utc": "2026-12-01T10:05:00Z"},
        {"event": "phase", "phase": "P2", "agent": "a1", "thread": "elsewhere", "utc": "2026-12-01T11:05:00Z"},
        # an old mark with no agent counts nowhere
        {"event": "phase", "phase": "P3", "utc": "2026-12-01T11:06:00Z"},
    ]}))
    runs = ue.read_runs(log)
    assert [r["cost"] for r in runs] == [2.0, 3.0, 9.0, 7.0]
    usage = ue.attribute(runs, ue.read_marks([ws / "state.json"]))
    got = {}
    for u in usage:
        got[u["step"]] = got.get(u["step"], 0.0) + u["cost_usd"]
    assert got == {"P0": 1.0, "P1": 4.0}
    est = ue.estimate(ue.read_steps(ue.RECIPE), {}, usage)
    by = {r["step"]: r for r in est["rows"]}
    assert by["P1"]["typical"] == 4.0 and by["P2"]["jobs"] == 0


def test_state_marks_the_run(tmp_path, monkeypatch):
    import state as state_mod
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("H2_NAME", "a1b2c")
    monkeypatch.delenv("H2_THREAD", raising=False)
    monkeypatch.delenv("HIVE_THREAD", raising=False)
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "a1b2c.json").write_text(json.dumps({"thread": "kiln"}))
    st = state_mod.State.init(tmp_path / "ws", "kiln")
    st.set_phase("P1")
    st.save()
    h = json.loads((tmp_path / "ws" / "state.json").read_text())["history"]
    assert {(x["event"], x.get("agent"), x.get("thread")) for x in h if x["event"] in ("init", "phase")} == {
        ("init", "a1b2c", "kiln"), ("phase", "a1b2c", "kiln")}
    assert all(x["utc"].endswith("Z") for x in h if x["event"] in ("init", "phase"))
    monkeypatch.setenv("H2_THREAD", "forge")
    assert state_mod.run_mark()["thread"] == "forge"
    monkeypatch.delenv("H2_NAME")
    monkeypatch.delenv("HIVE_NAME", raising=False)
    assert state_mod.run_mark() == {}

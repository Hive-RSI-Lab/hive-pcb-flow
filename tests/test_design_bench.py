"""design_bench.py: the design-stage bench driver's bookkeeping.

A fake agent stands in for claude, so these tests check the copy the agent
gets (no tests/, no holdout/), the stream timing and the four numbers, not a
real design run.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import design_bench as db  # noqa: E402


def _ev(t, msg):
    return json.dumps({"t": t, "line": json.dumps(msg)}) + "\n"


def _tool(tid, name, inp, parent=None):
    return {"type": "assistant", "parent_tool_use_id": parent,
            "message": {"content": [{"type": "tool_use", "id": tid, "name": name,
                                     "input": inp}]}}


def _res(tid, parent=None):
    return {"type": "user", "parent_tool_use_id": parent,
            "message": {"content": [{"type": "tool_result", "tool_use_id": tid}]}}


def test_label_names_pcb_flow_scripts_and_roles():
    assert db.label({"name": "Bash", "input": {"command": "pcb-flow gate --gate erc x"}}) == "Bash:gate"
    assert db.label({"name": "Bash", "input": {"command": "python scripts/knowledge.py -x"}}) == "Bash:knowledge"
    assert db.label({"name": "Bash", "input": {"command": "ls"}}) == "Bash"
    assert db.label({"name": "Agent", "input": {"subagent_type": "architect"}}) == "Agent:architect"


def test_time_breakdown_merges_parallel_calls(tmp_path):
    lines = [
        _ev(1, _tool("a", "Agent", {"subagent_type": "researcher"})),
        _ev(2, _tool("b", "Agent", {"subagent_type": "researcher"})),
        _ev(3, _tool("s1", "Bash", {"command": "pcb-flow lcsc x"}, parent="a")),
        _ev(5, _res("s1", parent="a")),
        _ev(10, _res("a")),
        _ev(12, _res("b")),
        _ev(20, _tool("c", "Bash", {"command": "pcb-flow gate --gate erc"})),
        _ev(25, _res("c")),
        _ev(30, {"type": "result", "num_turns": 7, "total_cost_usd": 1.5,
                 "usage": {"output_tokens": 900}, "result": "P4 done"}),
    ]
    (tmp_path / "events.jsonl").write_text("".join(lines))
    t = db.time_breakdown(tmp_path, wall=30)
    assert t["tool_s"] == 16          # 1..12 merged, plus 20..25
    assert t["model_s"] == 14
    assert t["by_tool"]["Agent:researcher"] == 19
    assert t["by_tool"]["sub:Bash:lcsc"] == 2
    assert t["by_tool"]["Bash:gate"] == 5
    assert t["turns"] == 7 and t["cost_usd"] == 1.5


def test_time_breakdown_skips_lines_that_are_not_objects(tmp_path):
    lines = [
        _ev(1, "a bare string line"),
        _ev(2, {"type": "system", "message": "a string message"}),
        _ev(3, {"type": "assistant", "message": {"content": ["text", None]}}),
        _ev(4, _tool("c", "Bash", {"command": "pcb-flow gate --gate erc"})),
        _ev(6, _res("c")),
    ]
    (tmp_path / "events.jsonl").write_text("".join(lines))
    t = db.time_breakdown(tmp_path, wall=6)
    assert t["by_tool"]["Bash:gate"] == 2


def _ws(tmp_path, ledger=None):
    ws = tmp_path / "boards" / "b"
    (ws / "kicad").mkdir(parents=True)
    (ws / "state.json").write_text(json.dumps({"phase": "P5", "history": []}))
    (ws / "kicad" / "b.net").write_text(
        '(export (components (comp (ref "R1")) (comp (ref "R2")) (comp (ref "C1"))'
        ' (comp (ref "C2")) (comp (ref "U1")) (comp (ref "L1"))))')
    (ws / "kicad" / "decoupling.json").write_text(json.dumps([{"ref": "C2"}]))
    if ledger is not None:
        (ws / "design").mkdir()
        (ws / "design" / "calcs.yaml").write_text(ledger)
    return ws


def test_calc_share_counts_rlcf_minus_decoupling(tmp_path):
    ws = _ws(tmp_path, ledger="""schema: eng-ledger/1
entries:
  - id: fb
    calc: divider
    sets: {R1.value: 10k, R2.value: 3.3k}
  - id: guess
    fixed: true
    sets: {L1.value: 4.7u}
""")
    c = db.calc_share(ws)
    assert c == {"required": 4, "backed": 2, "share": 0.5, "ledger": True}


def test_calc_share_without_ledger_is_zero_in_table(tmp_path):
    ws = _ws(tmp_path)
    assert db.calc_share(ws)["backed"] == 0
    assert db.row({"brief": "x", "status": "ok", "wall_s": 60,
                   "calc": db.calc_share(ws)})["calc_share"] == 0.0


def test_calc_share_without_netlist_or_workspace_is_null(tmp_path):
    ws = _ws(tmp_path)
    (ws / "kicad" / "b.net").unlink()
    c = db.calc_share(ws)
    assert c["share"] is None and c["error"] == "no netlist"
    assert db.row({"brief": "x", "status": "ok", "wall_s": 60, "calc": c})["calc_share"] is None
    r = db.row({"brief": "x", "status": "timeout", "wall_s": 60})   # no workspace
    assert r["calc_share"] is None and r["sim_blocks"] is None


def test_prepare_hides_tests_and_holdout(tmp_path):
    flow = tmp_path / "flow"
    for d in ("scripts", "tests/fixtures", "holdout", "bin"):
        (flow / d).mkdir(parents=True)
    (flow / "holdout" / "round-3.yaml").write_text("secret")
    (flow / "scripts" / "x.py").write_text("")
    brief = tmp_path / "brief.md"
    brief.write_text("A 3.3 V buck.")
    run = tmp_path / "run"
    db.prepare(run, flow, brief)
    assert (run / "flow" / "scripts" / "x.py").is_file()
    assert not (run / "flow" / "tests").exists()
    assert not (run / "flow" / "holdout").exists()
    assert (run / "boards" / ".git").is_dir()
    assert (run / "brief.md").read_text() == "A 3.3 V buck."


def test_run_with_fake_agent_scores_and_tabulates(tmp_path, capsys):
    flow = tmp_path / "flow"
    (flow / "bin").mkdir(parents=True)
    brief = tmp_path / "mybrief" / "brief.md"
    brief.parent.mkdir()
    brief.write_text("A board.")
    fake = tmp_path / "fake-claude"
    fake.write_text("""#!/usr/bin/env python3
import json, os, pathlib
assert os.environ["CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"] == "0"
ws = pathlib.Path(os.environ["HWDE_BOARDS_ROOT"]) / "mybrief"
ws.mkdir(parents=True)
(ws / "state.json").write_text(json.dumps({"phase": "P5", "history": [
    {"ts": "2026-12-02T00:00:00Z", "event": "phase", "phase": "P1"}]}))
print(json.dumps({"type": "assistant", "message": {"content": [
    {"type": "tool_use", "id": "x", "name": "Bash", "input": {"command": "pcb-flow erc"}}]}}))
print(json.dumps({"type": "user", "message": {"content": [
    {"type": "tool_result", "tool_use_id": "x"}]}}))
print(json.dumps({"type": "result", "num_turns": 2, "total_cost_usd": 0.1, "usage": {}}))
""")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    out = tmp_path / "out"
    assert db.main(["run", str(brief), "--out", str(out), "--flow", str(flow),
                    "--no-sandbox", "--claude", str(fake)]) == 0
    s = json.loads((out / "mybrief" / "score.json").read_text())
    assert s["status"] == "ok" and s["reached"] == "P5"
    assert s["calc"]["ledger"] is False
    assert s["sim"] == {"blocks": None, "benches": 0, "pass": None}
    assert s["calc"]["share"] is None                    # no netlist: not measured
    assert s["seeded"] is None
    assert s["quality"] == {"skipped": "not an E2E brief"}
    assert s["time"]["by_tool"] == {"Bash:erc": s["time"]["tool_s"]}
    md = capsys.readouterr().out
    assert "| brief |" in md and "| mybrief | ok | P5 |" in md
    assert os.environ.get("HWDE_BOARDS_ROOT") != str(out / "mybrief" / "boards")


def test_sim_blocks_reads_eng_sim_report(tmp_path):
    ws = _ws(tmp_path)
    (ws / "reports").mkdir()
    (ws / "reports" / "sim_blocks.json").write_text(json.dumps({
        "schema": "pcb-flow/sim-blocks/1", "coverage": {"blocks": 4},
        "blocks": [{"id": "U1:regulator", "status": "pass"},
                   {"id": "U1:regulator", "status": "finding"},
                   {"id": "D1:protect", "status": "finding"},
                   {"id": "U2:stage", "status": "skipped"},
                   {"id": "board:sequence", "status": "error"}]}))
    s = db.sim_blocks(ws, tmp_path)          # no adapter to re-run: unverified
    assert s["blocks"] is None and s["claimed"] == 2 and s["of"] == 4 and s["benches"] == 0
    flow = tmp_path / "flow"
    (flow / "scripts").mkdir(parents=True)
    (flow / "scripts" / "sim_blocks.py").write_text("")
    (flow / "bin").mkdir()
    cli = flow / "bin" / "pcb-flow"             # the re-run sees only U1 run
    cli.write_text("#!/usr/bin/env python3\nimport json, sys\n"
                   "out = sys.argv[sys.argv.index('--out') + 1]\n"
                   "assert '--no-fetch' in sys.argv and sys.argv[1] == 'sim_blocks'\n"
                   "json.dump({'coverage': {'blocks': 4}, 'blocks': ["
                   "{'id': 'U1:regulator', 'status': 'pass'},"
                   "{'id': 'D1:protect', 'status': 'skipped'}]}, open(out, 'w'))\n")
    cli.chmod(cli.stat().st_mode | stat.S_IEXEC)
    s = db.sim_blocks(ws, flow)
    assert s["blocks"] == 1 and s["claimed"] == 2 and s["of"] == 4
    r = db.row({"brief": "x", "status": "ok", "wall_s": 6, "sim": s})
    assert r["sim_blocks"] == 1 and r["sim_of"] == 4 and r["sim_benches"] == 0
    (ws / "reports" / "sim_blocks.json").unlink()
    r = db.row({"brief": "x", "status": "ok", "wall_s": 6, "sim": db.sim_blocks(ws, tmp_path)})
    assert r["sim_blocks"] is None and r["sim_benches"] == 0   # testbenches are their own column


def test_seeded_auto_runs_checkout_bench_once(tmp_path, monkeypatch):
    flow = tmp_path / "flow"
    (flow / "scripts").mkdir(parents=True)
    assert db.seeded_rate(tmp_path, flow) is None        # no seeded bench in this checkout
    (flow / "scripts" / "seeded_bench.py").write_text("")
    calls = []

    def fake_run(cmd, timeout, shell=False, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, 'log line\n{"caught":3,"seeded":12,"false":5,"info":2}\n', "")
    monkeypatch.setattr(db, "run_cmd", fake_run)
    monkeypatch.setattr(db, "_seeded_memo", {})
    a = db.seeded_rate(tmp_path / "ws1", flow)
    b = db.seeded_rate(tmp_path / "ws2", flow)
    assert a == b == {"rate": 0.25, "caught": 3, "seeded": 12, "false": 5, "info": 2}
    assert len(calls) == 1 and "seeded_bench run" in calls[0] and str(flow) in calls[0]

    def boom(cmd, timeout, shell=False, **kw):   # a failure is memoized too
        calls.append(cmd)
        raise subprocess.TimeoutExpired(cmd, timeout)
    monkeypatch.setattr(db, "run_cmd", boom)
    monkeypatch.setattr(db, "_seeded_memo", {})
    calls.clear()
    a = db.seeded_rate(tmp_path / "ws1", flow)
    assert a["rate"] is None and "TimeoutExpired" in a["error"]
    assert db.seeded_rate(tmp_path / "ws2", flow) == a and len(calls) == 1


def test_calc_share_reads_decoupling_associations(tmp_path):
    ws = _ws(tmp_path)
    (ws / "kicad" / "decoupling.json").write_text(json.dumps(
        {"associations": [{"cap": "C1", "ic": "U1"}, {"cap": "C2", "ic": "U1"}]}))
    assert db.calc_share(ws)["required"] == 3          # R1 R2 L1


def test_calc_share_uses_checkout_gate_when_present(tmp_path):
    ws = _ws(tmp_path, ledger="schema: eng-ledger/1\nentries: []\n")
    flow = tmp_path / "flow"
    (flow / "scripts").mkdir(parents=True)
    (flow / "scripts" / "check_calcs.py").write_text("")
    (flow / "bin").mkdir()
    fake = flow / "bin" / "pcb-flow"
    fake.write_text('#!/bin/sh\nwhile [ "$1" != "--out" ]; do shift; done\n'
                    'echo \'{"summary": {"required": 8, "backed_by_calc": 6, '
                    '"backed_by_sim": 2}}\' > "$2"\n')
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    c = db.calc_share(ws, flow)
    assert c["via"] == "check_calcs" and c["share"] == 0.75 and c["by_sim"] == 2
    assert db.calc_share(ws, tmp_path / "noflow")["share"] == 0.0   # fallback parser


def test_calc_share_joins_split_ledger(tmp_path):
    ws = _ws(tmp_path)
    (ws / "design" / "calcs.d").mkdir(parents=True)
    (ws / "design" / "calcs.d" / "power.yaml").write_text(
        "schema: eng-ledger/1\nentries:\n  - {id: L, calc: buck, sets: {L1: 10uH}}\n")
    (ws / "design" / "calcs.d" / "fb.yaml").write_text(
        "schema: eng-ledger/1\nentries:\n  - {id: fb, calc: divider, sets: {R1: 10k}}\n")
    c = db.calc_share(ws)
    assert c["backed"] == 2 and c["ledger"] is True
    flow = tmp_path / "flow"
    (flow / "scripts").mkdir(parents=True)
    (flow / "scripts" / "check_calcs.py").write_text("")
    (flow / "bin").mkdir()
    fake = flow / "bin" / "pcb-flow"
    fake.write_text('#!/bin/sh\necho "$@" > "$(dirname "$0")/args"\n'
                    'while [ "$1" != "--out" ]; do shift; done\n'
                    'echo \'{"summary": {"required": 4, "backed_by_calc": 2}}\' > "$2"\n')
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    g = db.calc_share(ws, flow)
    args = (flow / "bin" / "args").read_text()
    assert g["share"] == 0.5 and f"--ledger {ws / 'design'} " in args and "--pcb" not in args


def test_nonzero_exit_is_not_ok_and_table_skips_logs(tmp_path, capsys):
    flow = tmp_path / "flow"
    (flow / "bin").mkdir(parents=True)
    brief = tmp_path / "b2" / "brief.md"
    brief.parent.mkdir()
    brief.write_text("A board.")
    fake = tmp_path / "fake-claude"
    fake.write_text("#!/bin/sh\nexit 3\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    out = tmp_path / "out"
    db.main(["run", str(brief), "--out", str(out), "--flow", str(flow),
             "--no-sandbox", "--claude", str(fake)])
    assert json.loads((out / "b2" / "run.json").read_text())["status"] == "exit 3"
    (out / "b2.log").write_text("heavy: got slot")
    capsys.readouterr()
    db.main(["table", str(out / "b2"), str(out / "b2.log"), "--md"])
    assert "| b2 | exit 3 |" in capsys.readouterr().out


def test_sigterm_after_a_success_result_is_ok(tmp_path):
    flow = tmp_path / "flow"
    (flow / "bin").mkdir(parents=True)
    out = tmp_path / "out"
    for name, last in (("b3", "success"), ("b4", "error_during_execution")):
        brief = tmp_path / name / "brief.md"
        brief.parent.mkdir()
        brief.write_text("A board.")
        fake = tmp_path / f"fake-{name}"
        fake.write_text("#!/bin/sh\n"
                        f"echo '{{\"type\":\"result\",\"subtype\":\"{last}\",\"is_error\":false}}'\n"
                        "kill -TERM $$\n")
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        db.main(["run", str(brief), "--out", str(out), "--flow", str(flow),
                 "--no-sandbox", "--claude", str(fake)])
    meta = json.loads((out / "b3" / "run.json").read_text())
    assert meta["status"] == "ok" and meta["exit"] == -15
    assert json.loads((out / "b4" / "run.json").read_text())["status"] == "exit -15"


def test_sandbox_sigterm_exit_143_after_success_is_ok(tmp_path):
    flow = tmp_path / "flow"
    (flow / "bin").mkdir(parents=True)
    brief = tmp_path / "b5" / "brief.md"
    brief.parent.mkdir()
    brief.write_text("A board.")
    fake = tmp_path / "fake"
    fake.write_text("#!/bin/sh\necho '{\"type\":\"result\",\"subtype\":\"success\"}'\nexit 143\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    out = tmp_path / "out"
    db.main(["run", str(brief), "--out", str(out), "--flow", str(flow),
             "--no-sandbox", "--claude", str(fake)])
    meta = json.loads((out / "b5" / "run.json").read_text())
    assert meta["status"] == "ok" and meta["exit"] == 143


def _gone(pid):
    try:
        st = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return True
    return st.rsplit(")", 1)[1].split()[0] in ("Z", "X")


def test_timeout_holds_while_the_agent_is_silent_and_kills_its_group(tmp_path):
    flow = tmp_path / "flow"
    (flow / "bin").mkdir(parents=True)
    brief = tmp_path / "b6" / "brief.md"
    brief.parent.mkdir()
    brief.write_text("A board.")
    fake = tmp_path / "fake"
    pidf = tmp_path / "child.pid"
    fake.write_text("#!/bin/sh\necho '{\"type\":\"system\"}'\n"
                    f"sleep 60 & echo $! > {pidf}\nsleep 60\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    out = tmp_path / "out"
    db.main(["run", str(brief), "--out", str(out), "--flow", str(flow),
             "--no-sandbox", "--claude", str(fake), "--timeout", "2"])
    meta = json.loads((out / "b6" / "run.json").read_text())
    assert meta["status"] == "timeout" and meta["wall_s"] < 15
    import time
    for _ in range(50):
        if _gone(int(pidf.read_text())):
            break
        time.sleep(0.1)
    assert _gone(int(pidf.read_text()))         # the agent's own child went too


def test_a_bad_brief_stops_before_any_run(tmp_path):
    flow = tmp_path / "flow"
    (flow / "bin").mkdir(parents=True)
    good = tmp_path / "g1" / "brief.md"
    good.parent.mkdir()
    good.write_text("A board.")
    out = tmp_path / "out"
    try:
        db.main(["run", str(good), str(tmp_path / "missing" / "brief.md"), "--out", str(out),
                 "--flow", str(flow), "--no-sandbox", "--claude", "/bin/false"])
    except SystemExit as e:
        assert e.code == 2
    else:
        raise AssertionError("a missing brief must stop the run")
    assert not (out / "g1").exists()
    (out / "g1").mkdir()                       # an earlier run's folder is never reused
    try:
        db.main(["run", str(good), "--out", str(out), "--flow", str(flow),
                 "--no-sandbox", "--claude", "/bin/false"])
    except SystemExit:
        pass
    else:
        raise AssertionError("an existing run folder must stop the run")


def test_a_scoring_error_still_writes_score_json(tmp_path, capsys):
    flow = tmp_path / "flow"
    (flow / "bin").mkdir(parents=True)
    brief = tmp_path / "b7" / "brief.md"
    brief.parent.mkdir()
    brief.write_text("A board.")
    fake = tmp_path / "fake"
    fake.write_text("#!/bin/sh\nmkdir -p \"$HWDE_BOARDS_ROOT/b7\"\n"
                    "echo 'not json' > \"$HWDE_BOARDS_ROOT/b7/state.json\"\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    out = tmp_path / "out"
    assert db.main(["run", str(brief), "--out", str(out), "--flow", str(flow),
                    "--no-sandbox", "--claude", str(fake)]) == 0
    s = json.loads((out / "b7" / "score.json").read_text())
    # One measure's failure is its own error; the others still report.
    assert s["status"] == "ok" and s["reached"] is None and "score_error" not in s
    assert s["sim"] == {"blocks": None, "benches": 0, "pass": None}
    assert "| b7 | ok |" in capsys.readouterr().out


def test_a_crash_in_the_run_still_writes_run_and_score_json(tmp_path, monkeypatch, capsys):
    flow = tmp_path / "flow"
    (flow / "bin").mkdir(parents=True)
    brief = tmp_path / "b8" / "brief.md"
    brief.parent.mkdir()
    brief.write_text("A board.")

    def crash(*a, **k):
        raise RuntimeError("scorer blew up")
    monkeypatch.setattr(db, "score", crash)
    out = tmp_path / "out"
    db.main(["run", str(brief), "--out", str(out), "--flow", str(flow),
             "--no-sandbox", "--claude", "/bin/true"])
    meta = json.loads((out / "b8" / "run.json").read_text())
    s = json.loads((out / "b8" / "score.json").read_text())
    assert meta["brief"] == "b8" and "scorer blew up" in json.dumps(s)
    assert "| b8 |" in capsys.readouterr().out


def test_a_tool_shell_that_left_the_session_dies_with_the_run(tmp_path):
    """--no-sandbox has no pid namespace: the HWDE_BOARDS_ROOT marker finds a
    setsid'd child in neither the agent's group nor its tree (its parent
    subshell exits at once, so it is reparented away)."""
    flow = tmp_path / "flow"
    (flow / "bin").mkdir(parents=True)
    brief = tmp_path / "b9" / "brief.md"
    brief.parent.mkdir()
    brief.write_text("A board.")
    fake = tmp_path / "fake"
    pidf = tmp_path / "child.pid"
    fake.write_text("#!/bin/sh\necho '{\"type\":\"system\"}'\n"
                    f"(setsid sh -c 'echo $$ > {pidf}; exec sleep 60' &)\nsleep 60\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    out = tmp_path / "out"
    db.main(["run", str(brief), "--out", str(out), "--flow", str(flow),
             "--no-sandbox", "--claude", str(fake), "--timeout", "2"])
    import time
    for _ in range(50):
        if pidf.is_file() and pidf.read_text().strip() and _gone(int(pidf.read_text())):
            break
        time.sleep(0.1)
    assert _gone(int(pidf.read_text()))


def test_time_breakdown_closes_calls_open_at_the_end(tmp_path):
    (tmp_path / "events.jsonl").write_text("".join([
        _ev(0, _tool("a", "Bash", {"command": "pcb-flow erc"})),
        _ev(10, _res("a")),
        _ev(12, _tool("b", "Bash", {"command": "pcb-flow drc"}))]))   # killed mid-call
    t = db.time_breakdown(tmp_path, wall=30)
    assert t["by_tool"]["Bash:drc"] == 18 and t["tool_s"] == 28 and t["model_s"] == 2


def test_row_leaves_unmeasured_minutes_empty():
    r = db.row({"brief": "x", "status": "error", "wall_s": None, "time": {"error": "x"}})
    assert r["model_min"] is None and r["tool_min"] is None


def test_score_uses_the_original_checkout(tmp_path, monkeypatch):
    orig = tmp_path / "orig"
    orig.mkdir()
    run = tmp_path / "run"
    ws = _ws(run)
    (run / "flow").mkdir()
    (run / "run.json").write_text(json.dumps({
        "brief": "b", "board": "b", "status": "ok", "model": "m", "wall_s": 1,
        "start": 0, "flow": str(orig)}))
    seen = []
    monkeypatch.setattr(db, "calc_share", lambda w, f, sb: seen.append(f) or {})
    monkeypatch.setattr(db, "sim_blocks", lambda w, f, sb: seen.append(f) or {})
    monkeypatch.setattr(db, "seeded_rate", lambda w, f, c: seen.append(f))
    monkeypatch.setattr(db, "quality", lambda w, b, sb: {})
    s = db.score(run)
    assert s["workspace"] == str(ws) and "error" not in s["calc"]
    assert seen == [orig] * 3
    seen.clear()
    meta = json.loads((run / "run.json").read_text())
    del meta["flow"]                            # an older run: its copy
    (run / "run.json").write_text(json.dumps(meta))
    db.score(run)
    assert seen == [run / "flow"] * 3


def test_background_call_lasts_until_its_task_notification(tmp_path):
    lines = [
        _ev(1, _tool("a", "Agent", {"subagent_type": "researcher", "run_in_background": True})),
        _ev(2, _res("a")),                       # "started in the background"
        _ev(3, _tool("b", "Bash", {"command": "sleep 9", "run_in_background": True})),
        _ev(4, {"type": "system", "subtype": "task_notification", "tool_use_id": "b"}),
        _ev(5, _res("b")),                       # notification before the ack
        _ev(40, {"type": "system", "subtype": "task_notification", "tool_use_id": "a"}),
        _ev(50, {"type": "result", "num_turns": 3}),
    ]
    (tmp_path / "events.jsonl").write_text("".join(lines))
    t = db.time_breakdown(tmp_path, wall=50)
    assert t["by_tool"]["Agent:researcher"] == 39
    assert t["by_tool"]["Bash"] == 2
    assert t["tool_s"] == 39 and t["model_s"] == 11


def _netlist(ws, comps, nets):
    """A kicadsexpr netlist: comps {ref: value}, nets {name: [(ref, pin name)]}."""
    cs = " ".join(f'(comp (ref "{r}") (value "{v}"))' for r, v in comps.items())
    ns = " ".join(
        f'(net (code "{i}") (name "{n}") ' + " ".join(
            f'(node (ref "{r}") (pin "{k}") (pinfunction "{f}"))'
            for k, (r, f) in enumerate(members, 1)) + ")"
        for i, (n, members) in enumerate(nets.items(), 1))
    (ws / "kicad" / "b.net").write_text(
        f'(export (version "E") (components {cs}) (nets {ns}))')


def test_sim_guard_due_on_regulator_amplifier_and_analog_input(tmp_path):
    ws = _ws(tmp_path)
    _netlist(ws, {"U1": "LDL1117", "U2": "TPD2E2U06", "U3": "MCP6001", "R1": "10k",
                  "C1": "100n", "J1": "USB-C", "D1": "SMAJ6"},
             {"VBUS": [("U1", "VIN"), ("J1", "VBUS"), ("D1", "K")],
              "+3V3": [("U1", "VOUT"), ("U3", "V+")],
              "DP": [("U2", "IO1"), ("J1", "DP1")],
              "/NTC_SIG": [("R1", "2"), ("C1", "1"), ("U3", "+IN")],
              "FBK": [("U3", "-IN"), ("U3", "OUT")]})
    due = db.analog_content(ws)
    assert due["regulator"] == ["U1"] and due["amplifier"] == ["U3"]
    assert due["analog_input"] == ["NTC_SIG(C1,R1)"]
    assert "U2" not in str(due) and "J1" not in str(due)    # ESD array, connector
    sim = {"benches": 0, "claimed": None}
    g = db.sim_guard(ws, sim, ["architect", "schematic-block"])
    assert g["status"] == "miss" and g["spawned"] is False
    g = db.sim_guard(ws, {"benches": 2}, ["sim-analyst"])
    assert g["status"] == "ok"
    assert db.sim_guard(ws, {"benches": 2}, None)["status"] == "ok"   # no stream
    assert db.sim_guard(ws, {"benches": 0}, ["sim-analyst"])["status"] == "miss"


def test_sim_guard_na_without_analog_parts_and_null_without_netlist(tmp_path):
    ws = _ws(tmp_path)
    _netlist(ws, {"U1": "ESP32", "R1": "10k"},
             {"EN": [("U1", "EN"), ("R1", "1")], "+3V3": [("U1", "3V3"), ("R1", "2")]})
    assert db.sim_guard(ws, {}, [])["status"] == "n/a"
    (ws / "kicad" / "b.net").unlink()
    assert db.sim_guard(ws, {}, [])["status"] is None


def test_time_breakdown_lists_the_roles_spawned(tmp_path):
    lines = [
        _ev(1, _tool("a", "Agent", {"subagent_type": "general-purpose", "prompt":
                                    "You are the pcb-flow `sim-analyst` role agent (P4)."})),
        _ev(2, _res("a")),
        _ev(3, _tool("b", "Task", {"prompt": "Read and follow /x/agents/fixer.md"})),
        _ev(4, _res("b")),
        _ev(5, _tool("c", "Agent", {"subagent_type": "architect"})),
        _ev(6, _res("c")),
        _ev(7, _tool("d", "Agent", {"subagent_type": "general-purpose", "prompt": "look"})),
        _ev(8, _res("d")),
    ]
    (tmp_path / "events.jsonl").write_text("".join(lines))
    assert db.time_breakdown(tmp_path, wall=8)["roles"] == ["architect", "fixer", "sim-analyst"]
    r = db.row({"brief": "x", "status": "ok", "wall_s": 6, "sim_guard": {"status": "miss"}})
    assert r["sim_guard"] == "miss"


def test_agent_env_keeps_the_hives_model_alias_pins(tmp_path, monkeypatch):
    # The Hive's alias routing reaches the bench's claude and its helpers;
    # other ANTHROPIC_ names and secrets stay out.
    for k in [k for k in os.environ if k.startswith("ANTHROPIC_")]:
        monkeypatch.delenv(k)   # the pins of the agent running the tests
    monkeypatch.setenv("ANTHROPIC_DEFAULT_FABLE_MODEL", "claude-opus-5-5")
    monkeypatch.setenv("ANTHROPIC_DEFAULT_OPUS_MODEL", "claude-opus-5-5")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    monkeypatch.setenv("GH_TOKEN", "secret")
    # Near misses: the default-model name and look-alikes are not alias pins.
    for k in ("ANTHROPIC_DEFAULT_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL_NAME",
              "ANTHROPIC_DEFAULT_X_API_KEY_MODEL"):
        monkeypatch.setenv(k, "x")
    env = db.agent_env(tmp_path)
    assert env["ANTHROPIC_DEFAULT_FABLE_MODEL"] == "claude-opus-5-5"
    assert env["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "claude-opus-5-5"
    assert not [k for k in env if k.startswith("ANTHROPIC_") and k not in
                ("ANTHROPIC_DEFAULT_FABLE_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL")]
    assert "GH_TOKEN" not in env
    assert env["CLAUDE_CONFIG_DIR"] == str(tmp_path / "login")


def test_a_block_with_a_reported_check_still_ran(tmp_path):
    """An LDO's load step is never a pass, so its block is "reported"; its
    voltage was judged. One with nothing judged does not count."""
    rep = tmp_path / "r.json"
    rep.write_text(json.dumps({"coverage": {"blocks": 4}, "blocks": [
        {"id": "a", "status": "pass"},
        {"id": "b", "status": "reported", "checks": [{"ok": True}]},
        {"id": "c", "status": "reported", "checks": []},
        {"id": "d", "status": "error"}]}))
    assert db._ran_blocks(rep) == ({"a", "b"}, 4)
def test_a_login_ending_inside_the_run_stops_it_before_any_agent(tmp_path):
    import time
    lg = tmp_path / "login"
    lg.mkdir()
    db.check_login(lg, 5400)                    # no credentials file: an API key, passes
    (lg / ".credentials.json").write_text(json.dumps(
        {"claudeAiOauth": {"expiresAt": (time.time() + 1800) * 1000}}))
    try:
        db.check_login(lg, 5400)
    except SystemExit as e:
        assert e.code == 2
    else:
        raise AssertionError("a token with 0.5 h left must stop a 1.5 h run")
    db.check_login(lg, 900)                     # enough left for a short run

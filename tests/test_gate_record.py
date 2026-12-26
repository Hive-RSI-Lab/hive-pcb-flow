"""U16 acceptance tests: a gate result that never reached state.json.

The defect this closes (bb-buck, 2026-08-16): the board reached P9 with a
complete fab package and six PASSING gate reports on disk while state.json
recorded NONE of them - 114 history events, zero gate events, `gates: {}`,
`gates_passed: []`, `resume` still naming P4 erc as the next gate. The
orchestrator ran `gate.py --gate <g> <input> --commit` at every phase but
never `state.py record-gate`, which SKILL rule 3 requires and nothing
enforced. With no input hashes, freshness, invalidation and attestation were
all unavailable on a board that had otherwise passed everything.

Two mechanical teeth, tested here:
  1. `gate.py` RECORDS the result itself when the input sits in a workspace
     (--workspace, or the first parent holding a state.json). Corpus inputs
     with no workspace are untouched, so the golden/mutant suite is unaffected.
  2. `state.py set-phase` WARNS when it advances past a gate phase whose gate
     has no recorded result, and writes `phase_ungated` into history (it once
     refused; the person, 10-28: rules are judgment, not walls).

Hermetic except test_bb_buck_*, which read the committed live workspace.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
SKILL = SCRIPTS.parent
GOLDEN = REPO / "tests" / "golden" / "blinky2"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import checklib  # noqa: E402
import gate  # noqa: E402
import state as state_mod  # noqa: E402
import statelib  # noqa: E402
import task_router  # noqa: E402
from checklib import CheckError  # noqa: E402
from _boards import board_path, need_board, need_shipped_checks  # noqa: E402

BOARD = "wb"


# --------------------------------------------------------------- helpers

def make_ws(tmp_path: Path, phase: str = "P8") -> Path:
    """A minimal but REAL workspace: state.json v2 + the kicad/ files the
    verify gate's inputs resolve to."""
    ws = tmp_path / "boards" / BOARD
    (ws / "kicad").mkdir(parents=True)
    (ws / "kicad" / f"{BOARD}.kicad_pcb").write_text(
        '(kicad_pcb (version 20260101) (generator "test"))', encoding="utf-8")
    for name in ("constraints.json", "decoupling.json"):
        (ws / "kicad" / name).write_text("{}", encoding="utf-8")
    state_mod.State.init(ws, BOARD, phase, force=True)
    return ws


def verify_report(board: Path, violations=None) -> dict:
    vios = violations or []
    return checklib.stamp(
        {"script": "verify_all", "board": board.name,
         "status": "violations" if vios else "pass",
         "counts": checklib.summarize(vios), "checks": {},
         "violations": vios}, board)


def run_gate(ws: Path, report: dict, extra=(), gate_name="verify") -> int:
    rp = ws / "reports" / "r.json"
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(json.dumps(report), encoding="utf-8")
    return gate.main(["--gate", gate_name, "--report", str(rp), *extra])


def load(ws: Path) -> dict:
    return json.loads((ws / "state.json").read_text(encoding="utf-8"))


def _err(net="V48"):
    return {"check": "check_creepage", "kind": "creepage", "severity": "error",
            "net": net, "refs": ["U1"], "pos": [1.0, 1.0], "msg": "x",
            "source": "check_creepage"}


# ------------------------------------------------- 1. the gate records itself

def test_gate_records_itself_with_input_hashes(tmp_path):
    """The whole point: no separate record step, and the recorded entry
    carries the freshness key (input hashes), not just a status."""
    ws = make_ws(tmp_path)
    board = ws / "kicad" / f"{BOARD}.kicad_pcb"
    assert run_gate(ws, verify_report(board)) == 0

    g = load(ws)["gates"]["verify"]
    assert g["status"] == "pass" and g["attempts"] == 1 and g["phase"] == "P8"
    inputs = g["last"]["inputs"]
    assert set(inputs) == {"pcb", "sch", "pro", "dru", "netlist",
                           "constraints", "decoupling", "parts_dir",
                           "power_tree", "waivers", "parts", "bom",
                           "bom_full", "cpl"}
    assert inputs["pcb"] == statelib.hash_artifact(board, "sexpr_no_uuid")
    # the gate result is now hash-fresh evidence, not just a status
    assert state_mod.State.load(ws / "state.json") \
        .freshness()["gates"]["verify"]["fresh"] is True


def test_strict_gate_records_invalid_waiver_as_fail(tmp_path, capsys):
    """#725: a broken durable waiver is a recorded fail with the finding it
    no longer covers (the old refusal left no result and no state.json entry)."""
    ws = make_ws(tmp_path)
    board = ws / "kicad" / f"{BOARD}.kicad_pcb"
    rep = verify_report(board, [_err()])
    (ws / "reports" / "verify-waivers.json").write_text(json.dumps(
        {"waivers": [{"check": "check_creepage", "net": "V48",
                      "artifact": rep["input_digest"],
                      "checker_version": rep["checker_version"],
                      "expires": "2000-01-01", "reason": "r",
                      "approved": "test 2026-11-05"}]}), encoding="utf-8")
    assert run_gate(ws, rep, gate_name="verify_release",
                    extra=["--workspace", str(ws), str(board)]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["record_result"]["ok"] and out["waivers_invalid"]
    assert load(ws)["gates"]["verify_release"]["status"] == "fail"


def test_explicit_workspace_flag_records(tmp_path, capsys):
    ws = make_ws(tmp_path)
    board = ws / "kicad" / f"{BOARD}.kicad_pcb"
    assert run_gate(ws, verify_report(board),
                    extra=["--workspace", str(ws)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["record_result"]["recorded"] is True
    assert out["record_result"]["inputs"]["pcb"]
    assert load(ws)["gates"]["verify"]["status"] == "pass"


def test_workspace_flag_without_state_json_refuses(tmp_path):
    """A --workspace typo that silently records nowhere is the bug, not the
    fix: an explicit workspace with no state.json is exit 2."""
    ws = make_ws(tmp_path)
    board = ws / "kicad" / f"{BOARD}.kicad_pcb"
    assert run_gate(ws, verify_report(board),
                    extra=["--workspace", str(tmp_path / "nope")]) == 2


def test_failing_gate_is_recorded_too(tmp_path):
    """The fix loop's evidence is EVERY attempt - a fail records, then the
    repaired re-run records attempt 2 over it."""
    ws = make_ws(tmp_path)
    board = ws / "kicad" / f"{BOARD}.kicad_pcb"
    assert run_gate(ws, verify_report(board, [_err()])) == 1
    g = load(ws)["gates"]["verify"]
    assert g["status"] == "fail" and g["attempts"] == 1

    assert run_gate(ws, verify_report(board)) == 0
    g = load(ws)["gates"]["verify"]
    assert g["status"] == "pass" and g["attempts"] == 2
    assert [h["status"] for h in g["history"]] == ["fail", "pass"]


def test_no_record_opts_out(tmp_path):
    ws = make_ws(tmp_path)
    board = ws / "kicad" / f"{BOARD}.kicad_pcb"
    assert run_gate(ws, verify_report(board), extra=["--no-record"]) == 0
    assert load(ws)["gates"] == {}


def test_corpus_input_without_a_workspace_still_gates(tmp_path, capsys):
    """A golden/mutant input has no state.json above it: the gate grades it
    exactly as before, says it recorded nothing, and keeps its exit code."""
    board = tmp_path / "b.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    rp = tmp_path / "r.json"
    rp.write_text(json.dumps(verify_report(board)), encoding="utf-8")
    assert gate.main(["--gate", "verify", "--report", str(rp)]) == 0
    rr = json.loads(capsys.readouterr().out)["record_result"]
    assert rr == {"ok": True, "recorded": False,
                  "reason": "no state.json above the input - nothing to record "
                            "(corpus/scratch input)"}


def test_golden_board_gate_records_nothing(tmp_path, capsys):
    """The committed corpus itself: gating tests/golden/blinky2 in place must
    not try to write state anywhere (the suite would dirty the tree)."""
    rp = tmp_path / "r.json"
    rp.write_text(json.dumps(verify_report(GOLDEN / "blinky2.kicad_pcb")),
                  encoding="utf-8")
    assert gate.main(["--gate", "verify", "--report", str(rp)]) == 0
    assert json.loads(capsys.readouterr().out)["record_result"]["ok"] is True


def test_unrecordable_state_is_an_operational_error(tmp_path, capsys):
    """A record that SHOULD have happened and did not is exit 2 - a caller
    keying on exit 0 must not believe the evidence was preserved. Here the
    workspace still carries a v1 state.json (State.load refuses it)."""
    ws = make_ws(tmp_path)
    board = ws / "kicad" / f"{BOARD}.kicad_pcb"
    data = load(ws)
    data["version"] = 1
    (ws / "state.json").write_text(json.dumps(data), encoding="utf-8")
    assert run_gate(ws, verify_report(board)) == 2
    rr = json.loads(capsys.readouterr().out)["record_result"]
    assert rr["ok"] is False and "state_migrate.py" in rr["reason"]


def test_place_gate_records_on_a_real_board(tmp_path, capsys):
    """End to end through the real tool (place_metrics, pure venv): a golden
    board copied into a workspace records a fresh pass."""
    ws = tmp_path / "boards" / "blinky2"
    (ws / "kicad").mkdir(parents=True)
    import shutil
    for f in ("blinky2.kicad_pcb", "blinky2.kicad_sch", "constraints.json",
              "decoupling.json"):
        shutil.copy2(GOLDEN / f, ws / "kicad" / f)
    state_mod.State.init(ws, "blinky2", "P6", force=True)
    rc = gate.main(["--gate", "place", str(ws / "kicad" / "blinky2.kicad_pcb")])
    assert rc == 0, capsys.readouterr().out
    st = state_mod.State.load(ws / "state.json")
    fresh = st.freshness()["gates"]["place"]
    assert fresh["fresh"] is True and fresh["hash_valid"] is True


def _place_report(board: Path, violations) -> dict:
    return checklib.stamp(
        {"script": "place_metrics", "board": board.name,
         "status": "violations" if violations else "pass",
         "counts": checklib.summarize(violations), "violations": violations},
        board)


def _overlap():
    return {"check": "place", "source": "check.place",
            "kind": "courtyard_overlap", "severity": "error", "net": None,
            "refs": ["C301", "U301"], "pos": [60.135, 41.6875], "msg": "x"}


def test_place_gate_applies_and_hashes_place_waivers(tmp_path, capsys):
    """PCB-0018-A (2026-10-02): every place finding had an entry in
    reports/place-waivers.json, yet the place gate failed all 14 and its
    recorded inputs carried no waivers hash - only the verify tool looked
    for a sidecar. The place gate now applies <ws>/reports/place-waivers.json
    and hashes it into its inputs; verify-waivers.json stays verify's."""
    ws = make_ws(tmp_path, phase="P6")
    board = ws / "kicad" / f"{BOARD}.kicad_pcb"
    waiver = {"check": "place", "kind": "courtyard_overlap", "net": None,
              "refs": ["C301", "U301"], "pos": [60.135, 41.6875],
              "reason": "pads 0.225 mm apart, legal under the scoped rule",
              "approved": "test"}
    (ws / "reports").mkdir(parents=True, exist_ok=True)
    # the verify sidecar alone does not waive a place finding
    (ws / "reports" / "verify-waivers.json").write_text(
        json.dumps({"waivers": [waiver]}), encoding="utf-8")
    report = _place_report(board, [_overlap()])
    assert run_gate(ws, report, gate_name="place") == 1
    out = json.loads(capsys.readouterr().out)
    assert out["failing_count"] == 1 and "waived" not in out
    assert load(ws)["gates"]["place"]["last"]["inputs"]["place_waivers"] \
        is None

    (ws / "reports" / "place-waivers.json").write_text(
        json.dumps({"waivers": [waiver]}), encoding="utf-8")
    assert run_gate(ws, report, gate_name="place") == 0
    out = json.loads(capsys.readouterr().out)
    assert out["failing_count"] == 0 and out["waived_count"] == 1
    inputs = load(ws)["gates"]["place"]["last"]["inputs"]
    assert set(inputs) == {"pcb", "constraints", "decoupling",
                           "place_waivers"}
    assert inputs["place_waivers"] == statelib.hash_artifact(
        ws / "reports" / "place-waivers.json", "json_canonical")
    # editing the waiver file makes the recorded pass stale
    (ws / "reports" / "place-waivers.json").write_text(
        json.dumps({"waivers": [dict(waiver, reason="reworded")]}),
        encoding="utf-8")
    fresh = state_mod.State.load(ws / "state.json").freshness()
    assert fresh["gates"]["place"]["changed_inputs"] == ["place_waivers"]


@pytest.mark.parametrize("gate_name", ["dfm", "dfm_release"])
def test_dfm_gates_apply_and_hash_dfm_waivers(tmp_path, capsys, gate_name):
    """#1772: the dfm gates had no default waiver file. The release gate says
    that attest does not count what it waived (#625)."""
    ws = make_ws(tmp_path, phase="P9")
    board = ws / "kicad" / f"{BOARD}.kicad_pcb"
    bad = {"check": "dfm", "source": "dfm.cpl", "kind": "cpl_no_model",
           "severity": "error", "net": None, "refs": ["J3"], "pos": None,
           "msg": "x"}
    report = checklib.stamp(
        {"script": "dfm_check", "board": board.name, "status": "violations",
         "counts": checklib.summarize([bad]), "violations": [bad]}, board)
    assert run_gate(ws, report, gate_name=gate_name) == 1
    capsys.readouterr()
    side = ws / "reports" / "dfm-waivers.json"
    side.write_text(json.dumps({"waivers": [
        {"check": "dfm", "kind": "cpl_no_model", "net": None, "refs": ["J3"],
         "artifact": report["input_digest"], "expires": "2099-01-01",
         "checker_version": checklib.CHECKER_VERSION,
         "reason": "pin 1 read from the placement preview",
         "approved": "test 2026-12-26"}]}), encoding="utf-8")
    assert run_gate(ws, report, gate_name=gate_name) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["waived_count"] == 1
    assert any("#625" in str(w) for w in out.get("warnings", [])) \
        is (gate_name == "dfm_release")
    assert load(ws)["gates"][gate_name]["last"]["inputs"]["dfm_waivers"] \
        == statelib.hash_artifact(side, "json_canonical")
    side.unlink()
    fresh = state_mod.State.load(ws / "state.json").freshness()
    assert fresh["gates"][gate_name]["changed_inputs"] == ["dfm_waivers"]


# ------------------------------------------ 2. set-phase names the gap

def test_set_phase_warns_when_leaving_an_unrecorded_gate_phase(tmp_path):
    """bb-buck's exact walk: P4 -> P5 with no erc result recorded. It goes,
    and the gap is said and kept, never silent."""
    ws = make_ws(tmp_path, phase="P4")
    st = state_mod.State.load(ws / "state.json")
    warns = st.set_phase("P5")
    cov = [w for w in warns if w["kind"] == "gate_coverage"]
    assert cov and "erc (P4)" in cov[0]["msg"]
    assert "gate.py --workspace" in cov[0]["msg"]
    assert st.data["phase"] == "P5"
    ungated = [e for e in st.data["history"] if e["event"] == "phase_ungated"]
    # a board with no kicad/sims also owes the P4 sim_due gate
    assert ungated and ungated[0]["missing"] == ["erc (P4)", "sim_due (P4)"]


def test_set_phase_allows_the_recorded_walk(tmp_path):
    ws = make_ws(tmp_path, phase="P4")
    st = state_mod.State.load(ws / "state.json")
    ok = {"status": "pass", "failing_count": 0, "counts": {"total": 0}}
    st.record_gate("erc", ok, "P4")
    st.record_gate("sim_due", ok, "P4")
    assert [w["kind"] for w in st.set_phase("P5")] == ["digest_discipline"]
    assert st.set_phase("P6", require_gates=True) is not None
    st.record_gate("place", ok, "P6")
    st.record_human("3", "skipped", "test: nobody to ask")
    assert not [w for w in st.set_phase("P7")
                if w["kind"] == "gate_coverage"]
    assert st.data["phase"] == "P7"
    assert not [e for e in st.data["history"]
                if e["event"] == "phase_ungated"]


def test_force_is_accepted_and_changes_nothing(tmp_path, capsys):
    ws = make_ws(tmp_path, phase="P4")
    rc = state_mod.main(["set-phase", "--workspace", str(ws), "--phase", "P5",
                         "--force"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    kinds = [w["kind"] for w in out["warnings"]]
    assert "gate_coverage" in kinds
    ungated = [e for e in load(ws)["history"]
               if e["event"] == "phase_ungated"]
    assert ungated and ungated[0]["missing"] == ["erc (P4)", "sim_due (P4)"]


def test_cli_set_phase_past_a_missing_gate_is_exit_0(tmp_path, capsys):
    ws = make_ws(tmp_path, phase="P4")
    assert state_mod.main(["set-phase", "--workspace", str(ws),
                           "--phase", "P5"]) == 0
    assert "no recorded result for erc" in capsys.readouterr().out
    assert load(ws)["phase"] == "P5"


def test_advancing_past_a_recorded_fail_warns(tmp_path):
    ws = make_ws(tmp_path, phase="P4")
    st = state_mod.State.load(ws / "state.json")
    st.record_gate("erc", {"status": "fail", "failing_count": 2,
                           "counts": {"total": 2}}, "P4")
    warns = st.set_phase("P5")
    assert any(w["kind"] == "gate_coverage" and "recorded FAIL" in w["msg"]
               for w in warns)


def test_going_backwards_is_never_gated(tmp_path):
    """A fix loop rewinds the phase all the time - only ADVANCING needs
    evidence."""
    ws = make_ws(tmp_path, phase="P8")
    st = state_mod.State.load(ws / "state.json")
    st.set_phase("P6")
    assert st.data["phase"] == "P6"


# ------------------------------------------- 3. the owed set has ONE source

def test_sim_joins_the_owed_set_when_the_board_ships_testbenches(tmp_path):
    ws = make_ws(tmp_path, phase="P8")
    assert ("P8", "sim") not in state_mod.applicable_gate_order(ws, BOARD, {})
    (ws / "kicad" / "sims").mkdir()
    order = state_mod.applicable_gate_order(ws, BOARD, {})
    assert order[1] == ("P4", "sim_due")       # still owed with testbenches
    assert order[4:6] == [("P8", "verify"), ("P8", "sim")]

    st = state_mod.State.load(ws / "state.json")
    ok = {"status": "pass", "failing_count": 0, "counts": {"total": 0}}
    for ph, g in (("P4", "erc"), ("P4", "sim_due"), ("P6", "place"),
                  ("P7", "drc_routed"), ("P8", "verify")):
        st.record_gate(g, ok, ph)
    assert st.resume_summary()["next_gate"] == {"phase": "P8", "gate": "sim"}
    warns = st.set_phase("P9")
    assert any("sim (P8)" in w["msg"] for w in warns
               if w["kind"] == "gate_coverage")


def test_releaselib_required_gates_uses_the_same_definition(tmp_path):
    import releaselib
    ws = make_ws(tmp_path)
    imap = statelib.load_map()
    assert releaselib.required_gates(ws, BOARD, imap, {}) == [
        g for _, g in state_mod.applicable_gate_order(ws, BOARD, {})]
    (ws / "kicad" / "sims").mkdir()
    assert "sim" in releaselib.required_gates(ws, BOARD, imap, {})


# ------------------------------------------- 4. the recipes carry --workspace

@pytest.mark.parametrize("verb", sorted(task_router.load_tasks()["verbs"]))
def test_every_planned_gate_step_carries_the_workspace(verb):
    """The plan the router hands the orchestrator is the surface that
    actually gets copied - every gate step in it records."""
    payload, _ = task_router.run(["--verb", verb])
    steps = [s for s in payload["recipe"]["steps"] if s.get("kind") == "gate"]
    for s in steps:
        assert "--workspace" in s["command"], (verb, s["command"])


def test_full_run_recipe_and_skill_state_the_gate_form():
    recipe = (SKILL / "reference" / "recipes"
              / "full-run.md").read_text(encoding="utf-8")
    skill = (SKILL / "docs" / "playbook.md").read_text(encoding="utf-8")
    for name, text in (("full-run.md", recipe), ("playbook.md", skill)):
        for line in text.splitlines():
            if "gate.py --gate" in line:
                assert "--workspace" in line, f"{name}: {line}"
        assert "--workspace" in text, name
    assert "set-phase" in recipe and "recorded result" in recipe


# ------------------------------------------- 5. the board that found the hole

BB = board_path("bb-buck")


def test_bb_buck_gates_are_recorded():
    """Back-recorded from its committed reports (five digest-matched, place
    re-run against the routed board). Six gates, each with input hashes -
    the board keeps honest provenance instead of an empty `gates: {}`."""
    need_board("bb-buck")
    st = state_mod.State.load(BB / "state.json")
    summary = st.resume_summary()
    assert summary["gates_passed"] == ["erc", "place", "drc_routed", "verify",
                                       "sim", "dfm"]
    for g, entry in st.data["gates"].items():
        assert entry["last"]["inputs"], g
        assert all(v for v in entry["last"]["inputs"].values()), g


def test_bb_buck_gates_are_fresh():
    """Whether the live board's gates are fresh depends on what the boards
    repo did to the board since, not on hwde (a model-path repair there
    staled four of them, 2026-10-08), so it is the boards repo's check and
    runs here only when asked."""
    need_shipped_checks()
    need_board("bb-buck")
    summary = state_mod.State.load(BB / "state.json").resume_summary()
    assert summary["gates_passed_fresh"] == summary["gates_passed"]
    assert summary["gates_stale"] == [] and summary["next_gate"] is None


def test_bb_buck_gerbers_artifact_is_hashed_and_unmarked():
    """The P6 move_fp / P7 reroute_net marks on `gerbers` outlived the
    re-export: the zip was regenerated at P9 and never re-hashed, so the
    registry still carried sha256 null plus two stale marks."""
    need_board("bb-buck")
    st = state_mod.State.load(BB / "state.json")
    entry = st.data["artifacts"]["gerbers"]
    assert entry["sha256"] and entry["sha256"].startswith("gerber_design:")
    assert not entry.get("stale")
    assert st.freshness()["summary"]["human_hold_pending"] == 0


# ---- #1605: the workspace around a verify gate

def _plan(ws: Path, text: str = "3V3 at TP1: 3.2 to 3.4 V\n") -> None:
    (ws / "bringup").mkdir(exist_ok=True)
    (ws / "bringup" / "plan.md").write_text(text, encoding="utf-8")


def _release(ws: Path, capsys) -> tuple[int, dict]:
    board = ws / "kicad" / f"{BOARD}.kicad_pcb"
    rc = run_gate(ws, verify_report(board), gate_name="verify_release",
                  extra=["--workspace", str(ws), str(board)])
    return rc, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("text", [None, " \n"])
def test_release_fails_without_a_bringup_plan(tmp_path, capsys, text):
    ws = make_ws(tmp_path)
    if text is not None:
        _plan(ws, text)
    rc, out = _release(ws, capsys)
    assert rc == 1 and out["status"] == "fail" and out["failing_count"] == 1
    assert out["failing"][0]["kind"] == "bringup_plan_missing"
    assert load(ws)["gates"]["verify_release"]["status"] == "fail"


def test_release_passes_with_a_bringup_plan(tmp_path, capsys):
    ws = make_ws(tmp_path)
    _plan(ws)
    rc, out = _release(ws, capsys)
    assert rc == 0 and out["failing"] == []


def test_the_plain_verify_gate_does_not_ask_for_a_plan(tmp_path):
    ws = make_ws(tmp_path)
    board = ws / "kicad" / f"{BOARD}.kicad_pcb"
    assert run_gate(ws, verify_report(board),
                    extra=["--workspace", str(ws), str(board)]) == 0


def _with_checks(board: Path, **status) -> dict:
    rep = verify_report(board)
    rep["checks"] = {n: {"status": s} for n, s in status.items()}
    return rep


def test_a_stored_report_with_checks_that_did_not_run_warns(tmp_path, capsys):
    """The gate judged creepage and esd; the file people read says neither ran."""
    ws = make_ws(tmp_path)
    board = ws / "kicad" / f"{BOARD}.kicad_pcb"
    (ws / "reports").mkdir(exist_ok=True)
    (ws / "reports" / "verify_all.json").write_text(json.dumps(
        _with_checks(board, check_creepage="skipped", check_silk="pass")),
        encoding="utf-8")
    now = _with_checks(board, check_creepage="pass", check_esd="violations",
                       check_silk="pass", check_thermal="skipped")
    assert run_gate(ws, now, extra=["--workspace", str(ws), str(board)]) == 0
    warned = [w for w in json.loads(capsys.readouterr().out)["warnings"]
              if w.startswith("verify_report_disagrees")]
    assert len(warned) == 1
    assert "check_creepage (skipped), check_esd (not in it)" in warned[0]
    assert "check_silk" not in warned[0] and "check_thermal" not in warned[0]


def test_agreeing_or_foreign_stored_reports_are_quiet(tmp_path):
    board = tmp_path / f"{BOARD}.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    now = _with_checks(board, check_creepage="violations")
    assert gate.verify_report_gap(now, now) is None
    other = _with_checks(board, check_creepage="skipped")
    assert gate.verify_report_gap(now, other)
    assert gate.verify_report_gap(now, {**other, "board": "x.kicad_pcb"}) is None
    assert gate.verify_report_gap(now, {**other, "checks": None}) is None

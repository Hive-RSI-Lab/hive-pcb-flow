"""U5 acceptance tests: release attestation, durable waivers, derived
disposition (codex C1 + H9).

The plan's acceptance criteria, verbatim:
 - order REFUSES lumina-carrier and rf-de-20m in their current recorded
   states even with fresh dfm (here: attest build lists every miss, exit 1;
   order_submit refuses a governed workspace without a valid attestation);
 - a one-coordinate board nudge, a waiver edit, or a copper-weight change
   each invalidate the attestation;
 - the two reference boards attest green end-to-end (pinned in
   test_reference_attestations_verify_valid once the migration commits
   their attestations).

Hermetic: pure venv, synthetic workspaces under tmp_path, real boards read
READ-ONLY (attest verify/disposition/build-refusal never write). The
JLCPCB session is mocked test_jlcapi-style; no network, no kicad-cli.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import zipfile
from pathlib import Path
import sys

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import attest  # noqa: E402
import attestcause  # noqa: E402
import checklib  # noqa: E402
import gate  # noqa: E402
import order_submit  # noqa: E402
import releaselib  # noqa: E402
import state as state_mod  # noqa: E402
import statelib  # noqa: E402
from _boards import copy_board, real_board  # noqa: E402
from _stops import show_board  # noqa: E402

BOARD = "attboard"
PCB_TEXT = """(kicad_pcb (version 20260101) (generator "test")
  (general (thickness 1.6))
  (layers
    (0 "F.Cu" signal)
    (2 "B.Cu" signal)
    (25 "Edge.Cuts" user)
  )
  (net 0 "")
  (gr_rect (start 0 0) (end 20 25) (layer "Edge.Cuts"))
  (segment (start 1 1) (end 2 2) (width 0.25) (layer "F.Cu") (net 0))
)
"""


# --------------------------------------------------------------- fixtures

def _creep(net="V48", refs=("U1",), sev="error", pos=(1.0, 2.0)):
    return {"check": "check_creepage", "kind": "creepage", "severity": sev,
            "net": net, "refs": list(refs), "pos": list(pos),
            "msg": "gap", "source": "check_creepage"}


def _write_report(ws: Path, name: str, script: str, pcb: Path,
                  violations=None, coverage=None) -> Path:
    vios = violations or []
    rep = {"script": script, "board": pcb.name,
           "status": "violations" if vios else "pass",
           "counts": checklib.summarize(vios),
           "checks": {}, "violations": vios}
    if coverage is not None:
        rep["coverage"] = coverage
    checklib.stamp(rep, pcb)
    out = ws / "reports" / name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, indent=1), encoding="utf-8")
    return out


def _durable_waiver(pcb_hash: str, **over) -> dict:
    w = {"check": "check_creepage", "kind": "creepage", "net": "V48",
         "refs": ["U1"], "pos": [1.0, 2.0],
         "artifact": pcb_hash, "checker_version": checklib.CHECKER_VERSION,
         "expires": "2030-01-01",
         "reason": "prototype spacing accepted",
         "approved": "Test Owner 2026-08-14"}
    w.update(over)
    return w


def green_ws(tmp_path: Path, waived_violation=True) -> Path:
    """A synthetic workspace that satisfies every attest build precondition.
    Lives under a boards/ dir so workspace-relative resolution (waiver
    fallback, commit scoping) behaves like the real tree."""
    ws = tmp_path / "boards" / BOARD
    st = state_mod.State.init(ws, BOARD)

    kicad = ws / "kicad"
    pcb = kicad / f"{BOARD}.kicad_pcb"
    pcb.write_text(PCB_TEXT, encoding="utf-8")
    (kicad / f"{BOARD}.kicad_sch").write_text(
        '(kicad_sch (version 20260101))', encoding="utf-8")
    (kicad / f"{BOARD}.net").write_text(
        '(export (version "E"))', encoding="utf-8")
    (kicad / "constraints.json").write_text("{}", encoding="utf-8")
    (kicad / "decoupling.json").write_text("{}", encoding="utf-8")

    (ws / "architecture").mkdir(exist_ok=True)
    (ws / "architecture" / "stackup.md").write_text(
        "# Stackup\n\n## Chosen: `JLC2313_1.6` (2-layer)\n", encoding="utf-8")

    fab = ws / "fab"
    with zipfile.ZipFile(fab / f"{BOARD}_gerbers.zip", "w") as z:
        z.writestr(f"{BOARD}-F_Cu.gbr", "G04 test*\nM02*\n")
    (fab / "BOM.csv").write_text("Comment\n", encoding="utf-8")
    (fab / "CPL.csv").write_text("Designator\n", encoding="utf-8")
    (fab / "BOM-full.csv").write_text("Comment\n", encoding="utf-8")
    (fab / "quote.json").write_text(json.dumps({
        "spec": {"layers": 2, "width_mm": 20.0, "height_mm": 25.0,
                 "thickness_mm": 1.6},
        "estimated": True,
        "matrix": [{"qty": 5, "surface_finish": "HASL",
                    "solder_mask_color": "green", "total": 4.0}],
    }), encoding="utf-8")

    pcb_hash = statelib.hash_artifact(pcb, "sexpr_no_uuid")
    vios = []
    if waived_violation:
        (ws / "reports").mkdir(exist_ok=True)
        (ws / "reports" / "verify-waivers.json").write_text(json.dumps(
            {"waivers": [_durable_waiver(pcb_hash)]}), encoding="utf-8")
        vios = [_creep()]
    _write_report(ws, "verify_release.json", "verify_all", pcb,
                  violations=vios,
                  coverage={"strict": True, "required": ["check_creepage"],
                            "ran": ["check_creepage"],
                            "passed": [], "failed": ["check_creepage"] if vios
                            else [], "waived": [], "not_applicable": {},
                            "skipped_error": {}})
    _write_report(ws, "dfm_release.json", "dfm_check", pcb)

    for g in ("erc", "sim_due", "place", "drc_routed", "verify", "dfm"):
        st.record_gate(g, {"status": "pass", "failing_count": 0,
                           "counts": {"total": 0}})
    shown = show_board(ws, BOARD, "4")
    st.record_human("4", "approved", "test approval", shown=shown)
    st.save()
    _pass_upkeep(ws)
    return ws


UPKEEP_LESSON = "2026-12-02 [P9] the test board's lesson"


def _pass_upkeep(ws: Path) -> None:
    """The run-closing upkeep record a finished full run leaves, passing
    `upkeep.py check --offline` (the form order_submit checks; #1675)."""
    (ws / "LEARNINGS.md").write_text(
        f"# Learnings\n\n## {UPKEEP_LESSON}\n", encoding="utf-8")
    (ws / "log").mkdir(exist_ok=True)
    (ws / "log" / "upkeep.json").write_text(json.dumps({
        "tools_used": ["check_creepage"],
        "improved": [{"tool": "check_creepage",
                      "what": "reads slot cut-outs as creepage paths",
                      "ref": "#1700"}],
        "wished": [{"tool": "creepage across a conformal coat",
                    "why": "worked the coated distance out by hand",
                    "status": "filed", "ref": "#1701"}],
        "lessons": [UPKEEP_LESSON], "learnings_at_draft": [],
        "ts": "2026-12-02T18:00:00"}), encoding="utf-8")


def _nudge_pcb(ws: Path) -> None:
    pcb = ws / "kicad" / f"{BOARD}.kicad_pcb"
    pcb.write_text(pcb.read_text(encoding="utf-8").replace(
        "(start 1 1)", "(start 1.1 1)"), encoding="utf-8")


# ------------------------------------------- waiver matching (H9 hardening)

def test_empty_ref_subset_match_killed():
    """The rf-de footgun: a refs-scoped waiver must NEVER match a refs-less
    finding (the empty set is a subset of everything)."""
    w = {"kind": "creepage", "net": "V48", "refs": ["U1", "U2"],
         "reason": "r", "approved": "a"}
    assert not gate.waiver_matches(w, _creep(refs=()))
    assert gate.waiver_matches(w, _creep(refs=("U1",)))     # subset survives


def test_pos_scoped_waiver_matching():
    w = {"kind": "creepage", "net": "V48", "pos": [1.0, 2.0],
         "reason": "r", "approved": "a"}
    assert gate.waiver_matches(w, _creep(pos=(1.005, 2.0)))   # within 0.01
    assert not gate.waiver_matches(w, _creep(pos=(1.05, 2.0)))
    assert not gate.waiver_matches(w, {**_creep(), "pos": None})


def test_invalid_durable_waiver_matches_nothing(tmp_path):
    """A waiver whose artifact binding no longer holds is excluded and
    surfaced, never silently applied."""
    board = tmp_path / "b.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    rep = checklib.stamp({"script": "verify_all", "status": "violations",
                          "checks": {}, "violations": [_creep()],
                          "counts": checklib.summarize([_creep()])}, board)
    g = {"tool": "verify", "fail_severities": ["error"], "max_count": 0}
    stale = _durable_waiver("sexpr_no_uuid:" + "0" * 64)
    res = gate.evaluate("verify", g, rep, waivers=[stale])
    assert res["status"] == "fail" and res["waived_count"] == 0
    assert res["waivers_invalid"][0]["problems"]
    # same waiver bound to the real artifact hash: waives
    good = _durable_waiver(rep["input_digest"])
    res = gate.evaluate("verify", g, rep, waivers=[good])
    assert res["status"] == "pass" and res["waived_count"] == 1


def test_checker_bump_invalidates_waiver(tmp_path, monkeypatch):
    board = tmp_path / "b.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    monkeypatch.setattr(checklib, "CHECKER_VERSION", 2)
    rep = checklib.stamp({"script": "verify_all", "status": "violations",
                          "checks": {}, "violations": [_creep()],
                          "counts": checklib.summarize([_creep()])}, board)
    w = _durable_waiver(rep["input_digest"], checker_version=1)
    g = {"tool": "verify", "fail_severities": ["error"], "max_count": 0}
    res = gate.evaluate("verify", g, rep, waivers=[w])
    assert res["status"] == "fail"
    assert "checker_version" in res["waivers_invalid"][0]["problems"][0]


def test_expired_waiver_invalid(tmp_path):
    board = tmp_path / "b.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    rep = checklib.stamp({"script": "verify_all", "status": "violations",
                          "checks": {}, "violations": [_creep()],
                          "counts": checklib.summarize([_creep()])}, board)
    w = _durable_waiver(rep["input_digest"], expires="2020-01-01")
    g = {"tool": "verify", "fail_severities": ["error"], "max_count": 0}
    res = gate.evaluate("verify", g, rep, waivers=[w])
    assert res["status"] == "fail"
    assert "expired" in res["waivers_invalid"][0]["problems"][0]


def test_strict_gate_requires_durable_waivers(tmp_path):
    """verify_release fails (exit 1, #725) on a legacy reason+approved-only
    waiver; the lenient verify gate still accepts it (mid-pipeline compat)."""
    board = tmp_path / "b.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    rep = checklib.stamp({"script": "verify_all", "status": "violations",
                          "checks": {}, "violations": [_creep()],
                          "counts": checklib.summarize([_creep()])}, board)
    rp = tmp_path / "r.json"
    rp.write_text(json.dumps(rep), encoding="utf-8")
    wv = tmp_path / "w.json"
    wv.write_text(json.dumps({"waivers": [
        {"kind": "creepage", "net": "V48", "refs": ["U1"],
         "reason": "r", "approved": "H4"}]}), encoding="utf-8")
    assert gate.main(["--gate", "verify_release", "--report", str(rp),
                      "--waivers", str(wv)]) == 1
    assert gate.main(["--gate", "verify", "--report", str(rp),
                      "--waivers", str(wv)]) == 0


def test_gate_default_sidecar_falls_back_to_workspace(tmp_path):
    """LEARNINGS 2026-08-08: a waiver file in the workspace reports/ dir was
    silently ignored because the default resolved beside the BOARD. The
    shared resolution now finds it."""
    ws = tmp_path / "boards" / "wb"
    (ws / "kicad").mkdir(parents=True)
    (ws / "reports").mkdir()
    board = ws / "kicad" / "wb.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    rep = checklib.stamp({"script": "verify_all", "status": "violations",
                          "checks": {}, "violations": [_creep()],
                          "counts": checklib.summarize([_creep()])}, board)
    rp = tmp_path / "r.json"
    rp.write_text(json.dumps(rep), encoding="utf-8")
    (ws / "reports" / "verify-waivers.json").write_text(json.dumps(
        {"waivers": [{"kind": "creepage", "net": "V48", "refs": ["U1"],
                      "reason": "r", "approved": "H4"}]}), encoding="utf-8")
    assert gate.main(["--gate", "verify", "--report", str(rp)]) == 0


# ------------------------------------------------------- attestation build

def test_build_green_workspace(tmp_path, capsys):
    ws = green_ws(tmp_path)
    assert attest.main(["build", "--workspace", str(ws)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["action"] == "issued" and out["rev"] == 1
    att = releaselib.load_attestation(ws)
    assert releaselib.check_seal(att)
    assert att["board"] == BOARD
    assert att["manufacturing"]["layers"] == 2
    assert att["manufacturing"]["copper_weight_oz"] == 1.0
    assert att["waivers"]["count"] == 1
    assert len(att["waivers"]["waived_fingerprints"]) == 1
    assert att["inputs"]["pcb"] and att["inputs"]["stackup_md"]
    assert att["fab"]["gerber_zip"]["design_sha256"]
    v = releaselib.verify(ws)
    assert v["valid"], v["problems"]
    assert releaselib.disposition(ws)["disposition"] == "order-ready"


def test_release_does_not_wait_on_an_unanswered_h4(tmp_path):
    """The person's sign-off is not a precondition (10-28): checkpoint 4
    never answered still releases; only their rejection vetoes."""
    ws = green_ws(tmp_path)
    st = state_mod.State.load(ws / "state.json")
    st.data["human"].pop("4")
    st.save()
    att, problems = releaselib.build(ws)
    assert not problems, problems
    releaselib.write_attestation(ws, att)
    v = releaselib.verify(ws)
    assert v["valid"], v["problems"]


def test_build_lists_every_miss_and_writes_nothing(tmp_path, capsys):
    ws = green_ws(tmp_path)
    st = state_mod.State.load(ws / "state.json")
    st.data["gates"]["verify"]["status"] = "fail"
    st.data["human"]["4"]["status"] = "rejected"
    st.save()
    (ws / "reports" / "dfm_release.json").unlink()
    assert attest.main(["build", "--workspace", str(ws)]) == 1
    out = json.loads(capsys.readouterr().out)
    text = " | ".join(out["problems"])
    assert "gate verify" in text
    assert "checkpoint 4" in text
    assert "dfm_release.json" in text
    assert not (ws / "fab" / "attestation.json").exists()


def test_build_idempotent_then_force_reissues(tmp_path, capsys):
    ws = green_ws(tmp_path)
    assert attest.main(["build", "--workspace", str(ws)]) == 0
    first = json.loads(capsys.readouterr().out)["attestation_sha256"]
    assert attest.main(["build", "--workspace", str(ws)]) == 0
    again = json.loads(capsys.readouterr().out)
    assert again["action"] == "unchanged"
    assert again["attestation_sha256"] == first
    assert attest.main(["build", "--workspace", str(ws), "--force"]) == 0
    forced = json.loads(capsys.readouterr().out)
    assert forced["action"] == "reissued" and forced["rev"] == 2
    att = releaselib.load_attestation(ws)
    assert att["supersedes"] == first


def test_unchanged_says_when_the_attested_commit_is_not_head(
        tmp_path, capsys, monkeypatch):
    """A kept attestation names the commit it was built on; after a commit
    that touches no attested input, `unchanged` must say it is not HEAD."""
    ws = green_ws(tmp_path)
    monkeypatch.setattr(releaselib, "_git_head", lambda ws: "a" * 40)
    assert attest.main(["build", "--workspace", str(ws)]) == 0
    capsys.readouterr()
    assert attest.main(["build", "--workspace", str(ws)]) == 0
    same = json.loads(capsys.readouterr().out)
    assert same["action"] == "unchanged" and "note" not in same
    assert same["git_head"] == same["head"] == "a" * 40
    monkeypatch.setattr(releaselib, "_git_head", lambda ws: "b" * 40)
    assert attest.main(["build", "--workspace", str(ws)]) == 0
    moved = json.loads(capsys.readouterr().out)
    assert moved["action"] == "unchanged"
    assert moved["git_head"] == "a" * 40 and moved["head"] == "b" * 40
    assert "--force" in moved["note"]


def test_sim_gate_required_when_sims_exist(tmp_path, capsys):
    ws = green_ws(tmp_path)
    sims = ws / "kicad" / "sims"
    sims.mkdir()
    (sims / "t.cir").write_text("* tb\n.end\n", encoding="utf-8")
    assert attest.main(["build", "--workspace", str(ws), "--force"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert any("gate sim: never recorded" in p for p in out["problems"])
    # declared NA with reason+approved: excused and recorded. The
    # constraints edit stales place/verify (constraints is their input) -
    # re-record them, exactly what a real operator must do.
    (ws / "kicad" / "constraints.json").write_text(json.dumps({
        "release": {"not_applicable": {"sim": {
            "reason": "no active devices to simulate",
            "approved": "Test Owner 2026-08-14"}}}}), encoding="utf-8")
    st = state_mod.State.load(ws / "state.json")
    # sim_due stays owed beside testbenches (a bench must name each due
    # part): record it like the rest
    for g in ("sim_due", "place", "verify"):
        st.record_gate(g, {"status": "pass", "failing_count": 0,
                           "counts": {"total": 0}})
    st.save()
    assert attest.main(["build", "--workspace", str(ws), "--force"]) == 0
    att = releaselib.load_attestation(ws)
    assert att["gates"]["sim"]["status"] == "not_applicable"


def test_na_only_allowed_for_sim(tmp_path, capsys):
    ws = green_ws(tmp_path)
    (ws / "kicad" / "constraints.json").write_text(json.dumps({
        "release": {"not_applicable": {"verify": {
            "reason": "nah", "approved": "x"}}}}), encoding="utf-8")
    assert attest.main(["build", "--workspace", str(ws), "--force"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert any("not_applicable.verify" in p for p in out["problems"])


def test_na_pending_approver_refused(tmp_path, capsys):
    """Issue #27: release.not_applicable with approved PENDING is no
    approval; the sim gate is not excused."""
    ws = green_ws(tmp_path)
    (ws / "kicad" / "constraints.json").write_text(json.dumps({
        "release": {"not_applicable": {"sim": {
            "reason": "no sim model", "approved": "PENDING"}}}}),
        encoding="utf-8")
    assert attest.main(["build", "--workspace", str(ws), "--force"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert any("not_applicable.sim" in p and "placeholder" in p
               for p in out["problems"])


# --------------------------------------------------- invalidation (plan)

def test_board_nudge_invalidates(tmp_path):
    """A one-coordinate nudge invalidates: the normalized pcb hash is bound."""
    ws = green_ws(tmp_path)
    att, problems = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    assert releaselib.verify(ws)["valid"]
    _nudge_pcb(ws)
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any("input pcb" in p for p in v["problems"])


# ------------------------------------- stale stamped reports (#1609)

def _stale(ws: Path) -> dict:
    return {s["report"]: s["why"] for s in releaselib.stale_reports(ws)}


def test_stale_reports_none_on_a_green_board(tmp_path, capsys):
    ws = green_ws(tmp_path)
    _write_report(ws, "kc_extra.json", "kc", ws / "kicad" / f"{BOARD}.kicad_pcb")
    assert _stale(ws) == {}
    assert attest.main(["build", "--workspace", str(ws)]) == 0
    assert "stale_reports" not in json.loads(capsys.readouterr().out)


def test_old_checker_report_is_named_not_refused(tmp_path, capsys):
    """A kept report from an older checker is named at build; the build
    still issues (a warning: only the two release reports are bound)."""
    ws = green_ws(tmp_path)
    p = _write_report(ws, "kc_extra.json", "kc",
                      ws / "kicad" / f"{BOARD}.kicad_pcb")
    rep = json.loads(p.read_text(encoding="utf-8"))
    rep["checker_version"] = checklib.CHECKER_VERSION - 1
    p.write_text(json.dumps(rep), encoding="utf-8")
    assert attest.main(["build", "--workspace", str(ws)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["action"] == "issued"
    [entry] = out["stale_reports"]
    assert entry["report"] == "reports/kc_extra.json"
    assert "checker_version" in entry["why"][0]
    assert attest.main(["verify", "--workspace", str(ws)]) == 0
    assert json.loads(capsys.readouterr().out)["stale_reports"] == [entry]


def test_board_edit_names_every_report_made_before_it(tmp_path, capsys):
    ws = green_ws(tmp_path)
    _write_report(ws, "kc_extra.json", "kc", ws / "kicad" / f"{BOARD}.kicad_pcb")
    _nudge_pcb(ws)
    stale = _stale(ws)
    assert set(stale) == {"reports/kc_extra.json",
                          "reports/verify_release.json",
                          "reports/dfm_release.json"}
    assert stale["reports/kc_extra.json"] == [
        f"input_digest does not match kicad/{BOARD}.kicad_pcb as it reads now"]
    assert attest.main(["build", "--workspace", str(ws)]) == 1
    assert len(json.loads(capsys.readouterr().out)["stale_reports"]) == 3


def test_constraints_edit_names_the_board_reports(tmp_path):
    """stamp records the governing constraints.json's digest on a board
    report; editing the constraints afterwards names the report."""
    ws = green_ws(tmp_path)
    pcb = ws / "kicad" / f"{BOARD}.kicad_pcb"
    p = _write_report(ws, "kc_extra.json", "kc", pcb)
    cons = ws / "kicad" / "constraints.json"
    assert json.loads(p.read_text(encoding="utf-8"))["constraints_digest"] \
        == statelib.hash_artifact(cons, "json_canonical")
    cons.write_text('{"nets": {}}', encoding="utf-8")
    stale = _stale(ws)
    assert stale["reports/kc_extra.json"] == [
        f"the constraints.json governing kicad/{BOARD}.kicad_pcb changed "
        "since the report"]
    # an older report with no constraints_digest is not judged on it
    rep = json.loads(p.read_text(encoding="utf-8"))
    del rep["constraints_digest"]
    p.write_text(json.dumps(rep), encoding="utf-8")
    assert "reports/kc_extra.json" not in _stale(ws)


def test_report_input_found_by_name_or_named_missing(tmp_path):
    """A report made in another checkout (its input path is not here) is
    matched to the tree's one file of that name; an input the tree no
    longer has is named; unstamped JSON under reports/ is not judged."""
    ws = green_ws(tmp_path)
    pcb = ws / "kicad" / f"{BOARD}.kicad_pcb"
    p = _write_report(ws, "kc_extra.json", "kc", pcb)
    rep = json.loads(p.read_text(encoding="utf-8"))
    rep["input"] = f"/elsewhere/checkout/kicad/{BOARD}.kicad_pcb"
    p.write_text(json.dumps(rep), encoding="utf-8")
    gone = ws / "kicad" / "gone.kicad_sch"
    gone.write_text("(kicad_sch (version 20260101))", encoding="utf-8")
    _write_report(ws, "erc_extra.json", "erc", gone)
    gone.unlink()
    (ws / "reports" / "notes.json").write_text('{"x": 1}', encoding="utf-8")
    assert _stale(ws) == {"reports/erc_extra.json": [
        f"input {gone} is not in the tree"]}


@pytest.mark.parametrize("entry", [1, "expires", {"refs": 5}])
def test_badly_shaped_waiver_is_a_problem_not_a_crash(tmp_path, entry):
    """#731: build and verify list a bad waiver entry as a problem."""
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    wf = ws / "reports" / "verify-waivers.json"
    doc = json.loads(wf.read_text(encoding="utf-8"))
    if isinstance(entry, dict):
        doc["waivers"][0].update(entry)
        says = "refs must be a list"
    else:
        doc["waivers"].append(entry)
        says = "must be an object"
    wf.write_text(json.dumps(doc), encoding="utf-8")
    _, problems = releaselib.build(ws)
    assert any(says in p for p in problems)
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any(says in p for p in v["problems"])


@pytest.mark.parametrize("over, says", [
    ({"reason": ""}, "lacks reason/approved"),
    ({"approved": "PENDING"}, "placeholder"),
    ({"check": None, "kind": None}, "needs check and/or kind"),
    ({"pos": [1]}, "pos must be")])
def test_refused_waiver_blocks_attest(tmp_path, over, says):
    """#736: load_waivers no longer raises on these, so durable_problems is
    what stops them."""
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    wf = ws / "reports" / "verify-waivers.json"
    doc = json.loads(wf.read_text(encoding="utf-8"))
    doc["waivers"][0].update(over)
    wf.write_text(json.dumps(doc), encoding="utf-8")
    _, problems = releaselib.build(ws)
    assert any(says in p for p in problems)
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any(says in p for p in v["problems"])


def test_unparsable_waiver_file_blocks_attest(tmp_path):
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    (ws / "reports" / "verify-waivers.json").write_text("{broken",
                                                        encoding="utf-8")
    _, problems = releaselib.build(ws)
    assert any("not valid JSON" in p for p in problems)
    assert not releaselib.verify(ws)["valid"]


def test_waiver_edit_invalidates(tmp_path):
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    wf = ws / "reports" / "verify-waivers.json"
    doc = json.loads(wf.read_text(encoding="utf-8"))
    doc["waivers"][0]["reason"] = "edited after attestation"
    wf.write_text(json.dumps(doc), encoding="utf-8")
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any("waiver" in p.lower() for p in v["problems"])


def test_copper_weight_change_invalidates(tmp_path):
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    (ws / "architecture" / "stackup.md").write_text(
        "# Stackup\n\n## Chosen: `JLC2313_1.6_2oz` (2-layer, 2 oz)\n",
        encoding="utf-8")
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any("copper weight" in p for p in v["problems"])
    assert any("stackup_md" in p for p in v["problems"])


def test_tampered_attestation_refused(tmp_path):
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    path = ws / "fab" / "attestation.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["manufacturing"]["copper_weight_oz"] = 2.0
    path.write_text(json.dumps(doc), encoding="utf-8")
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any("seal" in p for p in v["problems"])


def test_null_hash_is_binding(tmp_path):
    """A kind absent at attestation time (recorded null) appearing later is
    a change - the attestation must not survive it."""
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    assert att["inputs"]["parts"] is None
    (ws / "kicad" / "parts.json").write_text("{}", encoding="utf-8")
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any("input parts" in p for p in v["problems"])


@pytest.mark.parametrize("kind", ["place_waivers", "dfm_waivers"])
def test_attestation_predating_a_waiver_kind(tmp_path, kind):
    """place_waivers joined invalidation.yaml after boards were attested
    (2026-10-05), and so did dfm_waivers (2026-12-26). An attestation that
    does not bind it stays valid while the board has no such file, and is
    invalid once one appears."""
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    assert kind in att["inputs"]
    att = {k: v for k, v in att.items() if k != "attestation_sha256"}
    att["inputs"] = {k: v for k, v in att["inputs"].items()
                     if k != kind}
    att["input_paths"] = {k: v for k, v in att["input_paths"].items()
                          if k != kind}
    att["attestation_sha256"] = releaselib.seal(att)
    releaselib.write_attestation(ws, att)
    assert releaselib.verify(ws)["valid"], releaselib.verify(ws)["problems"]
    (ws / "reports" / f"{kind.replace('_', '-')}.json").write_text(
        '{"waivers": []}', encoding="utf-8")
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert f"input {kind}: not bound by the attestation" \
        in v["problems"]


def test_gate_regression_and_revoked_approval_invalidate(tmp_path):
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    st = state_mod.State.load(ws / "state.json")
    st.data["gates"]["dfm"]["status"] = "fail"
    st.data["human"]["4"]["status"] = "rejected"
    st.save()
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any("gate dfm" in p for p in v["problems"])
    assert any("checkpoint 4" in p for p in v["problems"])


def test_waiver_expiry_passing_invalidates(tmp_path, monkeypatch):
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    assert releaselib.verify(ws)["valid"]
    future = _dt.datetime(2031, 1, 1, tzinfo=_dt.timezone.utc)
    monkeypatch.setattr(releaselib, "_utcnow", lambda: future)
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any("expired" in p for p in v["problems"])


# ------------------------------------------------------------ disposition

def test_disposition_ladder(tmp_path):
    ws = green_ws(tmp_path)
    # engineering-validated: gates green+fresh, strict reports removed
    (ws / "reports" / "verify_release.json").unlink()
    (ws / "reports" / "dfm_release.json").unlink()
    assert releaselib.disposition(ws)["disposition"] == "engineering-validated"
    # draft: a gate loses freshness (pcb nudge) - but re-green via re-record
    _nudge_pcb(ws)
    assert releaselib.disposition(ws)["disposition"] == "draft"


def test_disposition_release_candidate_then_order_ready(tmp_path):
    ws = green_ws(tmp_path)
    assert releaselib.disposition(ws)["disposition"] == "release-candidate"
    att, problems = releaselib.build(ws)
    assert not problems, problems
    releaselib.write_attestation(ws, att)
    assert releaselib.disposition(ws)["disposition"] == "order-ready"


BRINGUP_DOC = {"schema": "hwde-bringup/1", "board": BOARD,
               "date": "2026-11-05", "items": [
                   {"name": "+3V3 at idle", "measured": 3.31, "unit": "V",
                    "limit": {"min": 3.2, "max": 3.4}, "verdict": "pass"},
                   {"name": "power into 4 ohm at 1% THD+N", "measured": 47,
                    "unit": "W", "limit": {"min": 45}, "verdict": "pass"}]}


def test_disposition_ordered_built_bringup(tmp_path):
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    (ws / "fab" / "order.json").write_text(json.dumps(
        {"order_number": "W123", "api": {}, "human_steps": []}),
        encoding="utf-8")
    assert releaselib.disposition(ws)["disposition"] == "ordered"
    st = state_mod.State.load(ws / "state.json")
    st._log("boards_received", note="arrived")
    st.save()
    assert releaselib.disposition(ws)["disposition"] == "built"
    # a bare event is not evidence: the board reads built, with the reason
    st._log("bringup_passed", note="bench ok")
    st.save()
    d = releaselib.disposition(ws)
    assert d["disposition"] == "built" and "names no results file" in d["basis"]
    assert state_mod.main(["log", "--workspace", str(ws), "--event",
                           "bringup_passed"]) == 2      # refused bare
    results = ws / "bringup" / "results.json"
    results.parent.mkdir()
    results.write_text(json.dumps(BRINGUP_DOC), encoding="utf-8")
    assert state_mod.main(["bringup", "--workspace", str(ws)]) == 0
    d = releaselib.disposition(ws)
    assert d["disposition"] == "bring-up-passed", d
    assert d["bringup"]["results"] == "bringup/results.json"
    # the file changed after it was recorded: not evidence any more
    results.write_text(json.dumps(dict(BRINGUP_DOC, unit="other")),
                       encoding="utf-8")
    assert releaselib.disposition(ws)["disposition"] == "built"
    # a derated item gives derated, a failed one rework-required
    doc = json.loads(json.dumps(BRINGUP_DOC))
    doc["items"][1].update(verdict="derated", measured=38,
                           note="governed to 38 W by the charger")
    results.write_text(json.dumps(doc), encoding="utf-8")
    assert state_mod.main(["bringup", "--workspace", str(ws)]) == 0
    assert releaselib.disposition(ws)["disposition"] == "derated"
    doc["items"][0].update(verdict="fail", measured=2.9)
    results.write_text(json.dumps(doc), encoding="utf-8")
    assert state_mod.main(["log", "--workspace", str(ws), "--event",
                           "bringup_passed", "--data",
                           '{"results": "bringup/results.json"}']) == 2
    assert state_mod.main(["bringup", "--workspace", str(ws)]) == 0
    d = releaselib.disposition(ws)
    assert d["disposition"] == "rework-required" and "+3V3" in d["basis"]


def test_disposition_derated_blocked_rework(tmp_path):
    ws = green_ws(tmp_path)
    (ws / "fab" / "order.json").write_text(json.dumps(
        {"order_number": "W1", "api": {},
         "human_steps": ["COPPER WAIVER: ordered at 1 oz despite ..."]}),
        encoding="utf-8")
    assert releaselib.disposition(ws)["disposition"] == "derated"
    (ws / "fab" / "restrictions.json").write_text(json.dumps(
        {"restrictions": [{"kind": "hold", "note": "admin hold",
                           "approved": "owner"}]}), encoding="utf-8")
    assert releaselib.disposition(ws)["disposition"] == "blocked"
    (ws / "fab" / "restrictions.json").unlink()
    st = state_mod.State.load(ws / "state.json")
    st.data["gates"]["verify"]["status"] = "fail"
    st.save()
    assert releaselib.disposition(ws)["disposition"] == "rework-required"


def test_resume_surfaces_disposition(tmp_path):
    ws = green_ws(tmp_path)
    st = state_mod.State.load(ws / "state.json")
    assert st.resume_summary()["release_disposition"] == "release-candidate"


def test_record_gate_refuses_stale_result_digest(tmp_path):
    """U5 tooth (hit live in this session's migration): a gate result whose
    stamped input_digest does not match the CURRENT primary input must
    refuse - recording a stale or foreign result file would bless a gate
    that never ran against this board. Legacy results without the field
    keep recording (compat)."""
    ws = green_ws(tmp_path)
    st = state_mod.State.load(ws / "state.json")
    pcb_hash = statelib.hash_artifact(ws / "kicad" / f"{BOARD}.kicad_pcb",
                                      "sexpr_no_uuid")
    ok = {"status": "pass", "failing_count": 0, "counts": {"total": 0},
          "input_digest": pcb_hash}
    st.record_gate("verify", ok)                       # current: records
    stale = {**ok, "input_digest": "sexpr_no_uuid:" + "0" * 64}
    with pytest.raises(Exception, match="input_digest"):
        st.record_gate("verify", stale)
    st.record_gate("verify", {"status": "pass", "failing_count": 0,
                              "counts": {"total": 0}})  # legacy: no field


# ------------------------------------------ real boards (read-only pins)

def test_carrier_and_rfde_refused_in_current_state(capsys, tmp_path):
    """Codex C1 acceptance: order must refuse lumina-carrier and rf-de-20m
    in their CURRENT recorded states even with fresh dfm. attest build is
    the order verb's release step: it must exit 1 with the gaps named, and
    write nothing. (These pins read the committed board records; update
    them only when the boards' recorded states genuinely change. Each board
    is copied first, so a regression that does write lands in tmp_path.)"""
    for board, expect in (("lumina-carrier", "verify"),
                          ("rf-de-20m", "drc_routed")):
        ws = copy_board(board, tmp_path, skip=("work", "state_snapshots"))
        before = (ws / "fab" / "attestation.json").exists()
        assert attest.main(["disposition", "--workspace", str(ws)]) == 0
        d = json.loads(capsys.readouterr().out)
        assert d["disposition"] == "rework-required"
        assert attest.main(["build", "--workspace", str(ws)]) == 1
        out = json.loads(capsys.readouterr().out)
        assert any(f"gate {expect}" in p for p in out["problems"])
        assert (ws / "fab" / "attestation.json").exists() == before


def test_pd_trigger_disposition_derated(capsys):
    """The shipped 1 oz override (codex C2) reads back as derated."""
    ws = real_board("pd-trigger")
    assert attest.main(["disposition", "--workspace", str(ws)]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["disposition"] == "derated"
    assert "COPPER WAIVER" in d["basis"]


# ------------------------------------------------- order_submit (consume)

class FakeSession:
    def __init__(self, **responses):
        self.responses = responses
        self.calls = []

    def _hit(self, name, arg):
        self.calls.append((name, arg))
        return self.responses[name]

    def upload_gerber(self, p):
        return self._hit("upload_gerber", str(p))

    def audit(self, key, language=0):
        return self._hit("audit", key)

    def calculate(self, payload):
        return self._hit("calculate", payload)

    def create_order(self, payload):
        return self._hit("create_order", payload)

    def names(self):
        return [n for n, _ in self.calls]


def _ok(data):
    return {"ok": True, "code": 200, "message": "SUCCESS", "data": data,
            "http_status": 200, "trace_id": "T-1"}


@pytest.fixture
def api_env(monkeypatch):
    monkeypatch.setenv("HWDE_JLCPCB_APPID", "APP")
    monkeypatch.setenv("HWDE_JLCPCB_KEY", "KEY")
    monkeypatch.setenv("HWDE_JLCPCB_SECRET", "SECRET")


def _submit_argv(ws: Path, *extra):
    return ["--pcb", str(ws / "kicad" / f"{BOARD}.kicad_pcb"),
            "--fab-dir", str(ws / "fab"),
            "--quote", str(ws / "fab" / "quote.json"), "--qty", "5", *extra]


def test_order_submit_governed_without_attestation(tmp_path, capsys):
    """Plain run on a governed workspace with no valid attestation:
    manifest carries the release verdict, status not_order_ready, exit 1."""
    ws = green_ws(tmp_path)                      # green but NOT attested
    code = order_submit.main(_submit_argv(ws))
    assert code == 1
    man = json.loads((ws / "fab" / "order.json").read_text(encoding="utf-8"))
    assert man["status"] == "not_order_ready"
    assert man["release"]["governed"] and not man["release"]["valid"]


def test_order_submit_api_refuses_unattested_before_network(
        tmp_path, monkeypatch, api_env, capsys):
    ws = green_ws(tmp_path)
    fake = FakeSession()
    monkeypatch.setattr(order_submit, "_make_session", lambda: fake)
    assert order_submit.main(_submit_argv(ws, "--api")) == 2
    assert fake.calls == []                      # zero transport calls
    man = json.loads((ws / "fab" / "order.json").read_text(encoding="utf-8"))
    assert man["api"]["verdict"] == "refused"
    assert "attestation" in man["api"]["note"]


def test_order_submit_attested_api_quote_and_override_refusal(
        tmp_path, monkeypatch, api_env, capsys):
    """Valid attestation: the quote goes out at the ATTESTED copper weight;
    a --copper-oz contradicting it refuses (the pd-trigger case) with zero
    network traffic; a matching one is redundant and allowed."""
    ws = green_ws(tmp_path)
    att, problems = releaselib.build(ws)
    assert not problems, problems
    releaselib.write_attestation(ws, att)
    fake = FakeSession()
    monkeypatch.setattr(order_submit, "_make_session", lambda: fake)
    assert order_submit.main(_submit_argv(ws, "--api", "--copper-oz", "2")) \
        == 2
    assert fake.calls == []
    capsys.readouterr()
    fake = FakeSession(
        upload_gerber=_ok("FKEY1"),
        audit=_ok({"minLineWidth": 0.2}),
        calculate=_ok({"priceWithoutFreight": 9.9,
                       "achieveDateList": ["2026-09-01"],
                       "pcbCostInfo": {"totalFee": 9.9}}))
    monkeypatch.setattr(order_submit, "_make_session", lambda: fake)
    assert order_submit.main(_submit_argv(ws, "--api")) == 0
    assert fake.names() == ["upload_gerber", "audit", "calculate"]
    aq = json.loads((ws / "fab" / "api_quote.json").read_text(
        encoding="utf-8"))
    assert aq["copper_weight_oz"] == 1.0
    assert aq["copper_weight_source"] == "release attestation"
    assert aq["calculate_request"]["pcbParam"]["copperWeight"] == "1"


def test_order_submit_bare_fab_dir_stays_legacy(tmp_path, capsys):
    """No state.json beside the fab dir: ungoverned - the legacy manifest
    flow is preserved (fixture-style dirs, external one-off packages)."""
    fab = tmp_path / "fab"
    fab.mkdir()
    (fab / "b1_gerbers.zip").write_bytes(b"PK\x03\x04zip")
    (fab / "BOM.csv").write_text("Comment\n", encoding="utf-8")
    (fab / "CPL.csv").write_text("Designator\n", encoding="utf-8")
    pcb = tmp_path / "b1.kicad_pcb"
    pcb.write_text("(kicad_pcb)", encoding="utf-8")
    code = order_submit.main(["--pcb", str(pcb), "--fab-dir", str(fab)])
    assert code == 0
    man = json.loads((fab / "order.json").read_text(encoding="utf-8"))
    assert man["status"] == "ready_for_human"
    assert man["release"]["governed"] is False


# ----------------------------- adversarial-review fixes (T8 5-lens, U5)

def test_forged_minimal_attestation_refused(tmp_path):
    """Review CRITICAL: the seal is a checksum, so a forged attestation
    could omit sections and verify() used to skip their checks. verify now
    RE-DERIVES the required set - empty sections are named problems."""
    ws = green_ws(tmp_path)
    forged = {"script": "attest", "kind": "release_attestation",
              "attest_schema": releaselib.ATTEST_SCHEMA, "board": BOARD,
              "rev": 1, "supersedes": None, "created": "2026-08-14T00:00:00",
              "git_head": None,
              "checker_version": checklib.CHECKER_VERSION,
              "inputs": {}, "input_paths": {}, "gates": {}, "reports": {},
              "waivers": {}, "fab": {},
              "manufacturing": {"copper_weight_oz": 1.0, "layers": 2},
              "human_approvals": {}, "known_restrictions": []}
    forged["attestation_sha256"] = releaselib.seal(forged)
    assert releaselib.check_seal(forged)           # the seal is forgeable...
    v = releaselib.verify(ws, forged)
    assert not v["valid"]                          # ...the verify is not
    text = " | ".join(v["problems"])
    assert "input pcb: not bound" in text
    assert "gate erc: required but not bound" in text
    assert "report verify_release: not bound" in text
    assert "fab gerber_zip: not bound" in text


def test_doctored_criteria_cannot_survive_verify(tmp_path):
    """Review CRITICAL: build criteria are canonical-only now, and verify
    RE-EVALUATES the bound reports - an attestation binding a failing
    strict report (however it got sealed) is invalid."""
    ws = green_ws(tmp_path)
    att, problems = releaselib.build(ws)
    assert not problems, problems
    bad = _write_report(
        ws, "verify_release.json", "verify_all",
        ws / "kicad" / f"{BOARD}.kicad_pcb",
        violations=[{"check": "check_current", "kind": "undersized_track",
                     "severity": "error", "net": "V48", "refs": [],
                     "pos": [3.0, 3.0], "msg": "x",
                     "source": "check_current"}])
    att["reports"]["verify_release"]["digest"] = statelib.hash_artifact(
        bad, "json_canonical")
    att["attestation_sha256"] = releaselib.seal(att)
    releaselib.write_attestation(ws, att)
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any("re-evaluates to 1 failing" in p for p in v["problems"])


def test_dead_waiver_blocks_build_and_names_the_entry(tmp_path):
    """#677: a durable waiver that matches no finding is a release problem,
    reported as one rather than as a crash, and named."""
    ws = green_ws(tmp_path)
    side = ws / "reports" / "verify-waivers.json"
    data = json.loads(side.read_text(encoding="utf-8"))
    data["waivers"].append({**data["waivers"][0], "net": "VBUS_TYPO"})
    side.write_text(json.dumps(data), encoding="utf-8")
    _, problems = releaselib.build(ws)
    assert any("waiver 1" in p and "VBUS_TYPO" in p for p in problems), problems


def test_hold_restriction_after_attestation_blocks(tmp_path):
    """Review CRITICAL: a fab/restrictions.json HOLD recorded after the
    attestation must invalidate it and block ordering."""
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    assert releaselib.verify(ws)["valid"]
    (ws / "fab" / "restrictions.json").write_text(json.dumps(
        {"restrictions": [{"kind": "hold", "note": "stop-ship",
                           "approved": "owner"}]}), encoding="utf-8")
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any("HOLD" in p for p in v["problems"])
    assert releaselib.disposition(ws)["disposition"] == "blocked"


def test_corrupt_order_json_fails_closed(tmp_path, capsys):
    """Review CRITICAL: a present-but-unparsable fab/order.json used to
    read as 'no order', disarming the created-latch and reading
    order-ready. Now: disposition blocked; order_submit refuses (exit 2)
    WITHOUT rewriting the corrupt record."""
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    (ws / "fab" / "order.json").write_text("{corrupt", encoding="utf-8")
    d = releaselib.disposition(ws)
    assert d["disposition"] == "blocked" and "order.json" in d["basis"]
    code = order_submit.main(_submit_argv(ws))
    assert code == 2
    assert (ws / "fab" / "order.json").read_text(
        encoding="utf-8") == "{corrupt"          # record left untouched


def test_ambiguous_create_attempt_blocks(tmp_path):
    ws = green_ws(tmp_path)
    (ws / "fab" / "order.json").write_text(json.dumps(
        {"api": {"create_attempt": {"state": "in_flight",
                                    "at": "2026-08-14T00:00:00"}},
         "human_steps": []}), encoding="utf-8")
    d = releaselib.disposition(ws)
    assert d["disposition"] == "blocked" and "create attempt" in d["basis"]


def test_artifact_stale_mark_blocks_build_and_verify(tmp_path, capsys):
    """Review CRITICAL: an artifact-level stale mark (declared edit whose
    derived artifact was never regenerated) must block release."""
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    st = state_mod.State.load(ws / "state.json")
    st.set_artifact("gerbers", f"fab/{BOARD}_gerbers.zip")
    st.data["artifacts"]["gerbers"].setdefault("stale", []).append(
        {"ts": "2026-08-14T00:00:00", "edit_class": "reroute_net",
         "refs": [], "human_hold": 1})
    st.save()
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any("artifact gerbers" in p for p in v["problems"])
    assert attest.main(["build", "--workspace", str(ws), "--force"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert any("artifact gerbers" in p for p in out["problems"])


def test_rejection_after_attestation_is_veto(tmp_path):
    """Review: a checkpoint recorded REJECTED after attestation (e.g. H5
    veto at order review) must invalidate even though it was never bound."""
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    st = state_mod.State.load(ws / "state.json")
    st.record_human("5", "rejected", "owner said no")
    st.save()
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any("REJECTED after" in p for p in v["problems"])


def test_quote_option_edit_invalidates(tmp_path):
    """Review: thickness/finish/mask come from quote.json's spec - editing
    them after attestation must invalidate (quote PRICES may churn; its
    option values may not)."""
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    qp = ws / "fab" / "quote.json"
    doc = json.loads(qp.read_text(encoding="utf-8"))
    doc["spec"]["surface_finish"] = "ENIG"
    qp.write_text(json.dumps(doc), encoding="utf-8")
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any("surface_finish" in p for p in v["problems"])


def test_registry_redirect_invalidates(tmp_path):
    """Review: a state.json artifact-registry redirect (same kind, other
    file) must not re-anchor verification - the attested PATH binds."""
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    import shutil
    shutil.copy2(ws / "kicad" / f"{BOARD}.kicad_pcb",
                 ws / "kicad" / "other.kicad_pcb")
    st = state_mod.State.load(ws / "state.json")
    st.data["artifacts"]["pcb"]["path"] = "kicad/other.kicad_pcb"
    st.save()
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any("resolution moved" in p for p in v["problems"])


def test_checker_bump_invalidates_attestation(tmp_path, monkeypatch):
    ws = green_ws(tmp_path)
    att, _ = releaselib.build(ws)
    releaselib.write_attestation(ws, att)
    assert releaselib.verify(ws)["valid"]
    monkeypatch.setattr(checklib, "CHECKER_VERSION",
                        checklib.CHECKER_VERSION + 1)
    v = releaselib.verify(ws)
    assert not v["valid"]
    assert any("checker_version" in p for p in v["problems"])


def test_create_payload_manufacturing_binding(tmp_path, monkeypatch,
                                              api_env, capsys):
    """Review CRITICAL: --api-create must check the PAYLOAD's pcbParam (the
    fields JLC receives), not the quote file's advisory top-level copy."""
    ws = green_ws(tmp_path)
    att, problems = releaselib.build(ws)
    assert not problems, problems
    releaselib.write_attestation(ws, att)
    fake = FakeSession(
        upload_gerber=_ok("FKEY1"), audit=_ok({}),
        calculate=_ok({"priceWithoutFreight": 9.9,
                       "pcbCostInfo": {"totalFee": 9.9}}))
    monkeypatch.setattr(order_submit, "_make_session", lambda: fake)
    assert order_submit.main(_submit_argv(ws, "--api")) == 0
    capsys.readouterr()
    aq = ws / "fab" / "api_quote.json"
    doc = json.loads(aq.read_text(encoding="utf-8"))
    doc["calculate_request"]["pcbParam"]["copperWeight"] = "2"  # doctored
    aq.write_text(json.dumps(doc), encoding="utf-8")
    confirm = f"{BOARD} {doc['qty']}pcs {doc['grand_total']}"
    fake2 = FakeSession()
    monkeypatch.setattr(order_submit, "_make_session", lambda: fake2)
    code = order_submit.main(_submit_argv(
        ws, "--api-create", "--api-quote-file", str(aq),
        "--confirm", confirm))
    assert code == 2
    assert fake2.calls == []                     # refused before transport
    man = json.loads((ws / "fab" / "order.json").read_text(encoding="utf-8"))
    # the board compare (#716) sees the doctored weight first
    assert "copperWeight: quote '2', board 1" in man["api"]["note"]
    # the attestation binding still holds behind it
    monkeypatch.setattr(order_submit, "_quote_fab_mismatches", lambda m, q: [])
    code = order_submit.main(_submit_argv(
        ws, "--api-create", "--api-quote-file", str(aq),
        "--confirm", confirm))
    assert code == 2
    assert fake2.calls == []
    man = json.loads((ws / "fab" / "order.json").read_text(encoding="utf-8"))
    assert "pcbParam.copperWeight" in man["api"]["note"]


# --------------------------------------- reference attestations (migrated)

REFERENCE_BOARDS = ("stm32-blinky", "usb-buck")


def test_reference_attestations_verify_valid():
    """The two reference boards (codex: 'migrate into the new release
    manifest, issue final attestation') must carry attestations that verify
    VALID against the committed tree."""
    for board in REFERENCE_BOARDS:
        ws = real_board(board)
        att = releaselib.load_attestation(ws)
        assert att is not None, f"{board}: no attestation recorded"
        assert releaselib.check_seal(att), f"{board}: seal mismatch"
        v = releaselib.verify(ws)
        assert v["valid"], f"{board}: {v['problems']}"


def test_waivers_found_in_a_workspace_outside_any_boards_dir(tmp_path):
    """A board checked out in a worktree (~/.cc/worktrees/boards/<track>/<b>)
    has no boards dir above it; the workspace is recognised by state.json."""
    ws = tmp_path / "wt" / "track" / "myboard"
    (ws / "kicad").mkdir(parents=True)
    (ws / "reports").mkdir()
    (ws / "state.json").write_text("{}", encoding="utf-8")
    side = ws / "reports" / "verify-waivers.json"
    side.write_text("{}", encoding="utf-8")
    pcb = ws / "kicad" / "myboard.kicad_pcb"
    pcb.write_text("", encoding="utf-8")
    assert releaselib.waivers_for_input(pcb) == side
    # the place gate asks for its own sidecar by name, never verify's
    assert releaselib.waivers_for_input(pcb, "place-waivers.json") is None
    place = ws / "reports" / "place-waivers.json"
    place.write_text("{}", encoding="utf-8")
    assert releaselib.waivers_for_input(pcb, "place-waivers.json") == place
    # no sidecar anywhere -> None, as before
    side.unlink()
    assert releaselib.waivers_for_input(pcb) is None


# ------------------------------------------- upkeep latch (#1675, consume)

def _attested_ws(tmp_path: Path) -> Path:
    ws = green_ws(tmp_path)
    att, problems = releaselib.build(ws)
    assert not problems, problems
    releaselib.write_attestation(ws, att)
    return ws


def test_order_refused_without_the_upkeep_record(tmp_path, monkeypatch,
                                                 api_env, capsys):
    """A board created after the upkeep step existed orders only with a
    passing log/upkeep.json: missing or failing, the package is not
    order-ready and --api-create refuses before any network call."""
    monkeypatch.setattr(order_submit, "UPKEEP_SINCE", "2000-01-01")
    ws = _attested_ws(tmp_path)
    order = ws / "fab" / "order.json"
    assert order_submit.main(_submit_argv(ws)) == 0      # record passes
    assert json.loads(order.read_text(encoding="utf-8"))["status"] \
        == "ready_for_human"
    rec = ws / "log" / "upkeep.json"
    good = rec.read_text(encoding="utf-8")
    rec.unlink()
    assert order_submit.main(_submit_argv(ws)) == 1
    man = json.loads(order.read_text(encoding="utf-8"))
    assert man["status"] == "not_order_ready"
    assert man["upkeep_problems"][0].startswith("UPKEEP MISSING:")
    assert man["human_steps"][0].startswith("UPKEEP MISSING:")
    assert any(r.startswith("UPKEEP MISSING:")
               for r in order_submit.order_readiness(man))
    aq = ws / "fab" / "api_quote.json"       # readiness refuses first
    aq.write_text("{}", encoding="utf-8")
    fake = FakeSession()
    monkeypatch.setattr(order_submit, "_make_session", lambda: fake)
    assert order_submit.main(_submit_argv(
        ws, "--api-create", "--api-quote-file", str(aq),
        "--confirm", f"{BOARD} 5pcs 4.0")) == 2
    assert fake.calls == []                              # no transport
    man = json.loads(order.read_text(encoding="utf-8"))
    assert "UPKEEP MISSING" in man["api"]["note"]
    # a record that fails its check (no lesson) refuses the same way
    rec.write_text(json.dumps({**json.loads(good), "lessons": []}),
                   encoding="utf-8")
    assert order_submit.main(_submit_argv(ws)) == 1
    man = json.loads(order.read_text(encoding="utf-8"))
    assert man["upkeep_problems"][0].startswith("UPKEEP INCOMPLETE:")
    # put the record back: order-ready again, the old step lines gone
    rec.write_text(good, encoding="utf-8")
    assert order_submit.main(_submit_argv(ws)) == 0
    man = json.loads(order.read_text(encoding="utf-8"))
    assert "upkeep_problems" not in man
    assert not any(h.startswith("UPKEEP") for h in man["human_steps"])


def test_order_waits_for_the_persons_look_at_the_routing(tmp_path, monkeypatch,
                                                         api_env, capsys):
    """An attested package whose stop 4 is unanswered is not order-ready, and
    --api-create refuses before any network call; a skip with a reason goes
    through once the board is attested again."""
    ws = green_ws(tmp_path)
    sp = ws / "state.json"
    st = json.loads(sp.read_text(encoding="utf-8"))
    st["human"].pop("4")
    sp.write_text(json.dumps(st), encoding="utf-8")
    att, problems = releaselib.build(ws)
    assert not problems, problems             # the release does not wait
    releaselib.write_attestation(ws, att)
    order = ws / "fab" / "order.json"
    assert order_submit.main(_submit_argv(ws)) == 1
    man = json.loads(order.read_text(encoding="utf-8"))
    assert man["release"]["valid"] and man["status"] == "not_order_ready"
    assert man["human_steps"][0].startswith("LAYOUT NOT SEEN:")
    aq = ws / "fab" / "api_quote.json"
    aq.write_text("{}", encoding="utf-8")
    fake = FakeSession()
    monkeypatch.setattr(order_submit, "_make_session", lambda: fake)
    assert order_submit.main(_submit_argv(
        ws, "--api-create", "--api-quote-file", str(aq),
        "--confirm", f"{BOARD} 5pcs 4.0")) == 2
    assert fake.calls == []
    assert state_mod.main(["human", "--workspace", str(ws), "--checkpoint",
                           "4", "--status", "skipped", "--note",
                           "a reorder of a board they have in hand"]) == 0
    att, problems = releaselib.build(ws)
    assert not problems, problems
    releaselib.write_attestation(ws, att)
    assert order_submit.main(_submit_argv(ws)) == 0
    man = json.loads(order.read_text(encoding="utf-8"))
    assert "picture_problems" not in man
    assert not any(h.startswith("LAYOUT") for h in man["human_steps"])


def test_a_mark_still_open_holds_the_release(tmp_path):
    ws = green_ws(tmp_path)
    assert state_mod.main(["human", "--workspace", str(ws), "--checkpoint",
                           "4", "--status", "rejected", "--note", "no",
                           "--mark", "B2: zig zags"]) == 0
    _att, problems = releaselib.build(ws)
    assert any("issue" in str(p) for p in problems), problems


def test_board_older_than_the_upkeep_step_reorders_unchanged(tmp_path,
                                                             capsys):
    """A board created before UPKEEP_SINCE never had the step: no record,
    still order-ready. An ungoverned fab dir is never asked for one."""
    ws = _attested_ws(tmp_path)
    (ws / "log" / "upkeep.json").unlink()
    created = json.loads((ws / "state.json").read_text(
        encoding="utf-8"))["created"]
    assert created[:10] < order_submit.UPKEEP_SINCE or pytest.skip(
        "clock past the cutoff: the armed test covers this board")
    assert order_submit.main(_submit_argv(ws)) == 0
    assert order_submit.upkeep_problems(tmp_path / "no-ws" / "fab") == []


# ------------------------------------- why a refusal: board or checker

SCH = f"kicad/{BOARD}.kicad_sch"
NET = f"kicad/{BOARD}.net"
PCB = f"kicad/{BOARD}.kicad_pcb"
NET_TEXT = ('(export (version "E") (nets (net (code "1") (name "GND")'
            ' (node (ref "U1") (pin "2") (pinfunction "VSS")'
            ' (pintype "power_in")))))')


def _sheeted_ws(tmp_path: Path) -> Path:
    """green_ws with a child sheet, a pin name and a part record: the three
    things pcb-flow began to hash after boards had been released."""
    ws = green_ws(tmp_path)
    (ws / SCH).write_text('(kicad_sch (version 20260101) (sheet '
                          '(property "Sheetfile" "power.kicad_sch")))',
                          encoding="utf-8")
    (ws / "kicad" / "power.kicad_sch").write_text(
        '(kicad_sch (version 20260101) (symbol "R1"))', encoding="utf-8")
    (ws / NET).write_text(NET_TEXT, encoding="utf-8")
    (ws / "parts").mkdir(exist_ok=True)
    (ws / "parts" / "C1.json").write_text("{}", encoding="utf-8")
    st = state_mod.State.load(ws / "state.json")
    for g in ("erc", "sim_due", "place", "drc_routed", "verify", "dfm"):
        st.record_gate(g, {"status": "pass", "failing_count": 0,
                           "counts": {"total": 0}})
    st.save()
    return ws


def _attest(ws: Path, before_december: bool = False) -> dict:
    """Release `ws`; `before_december` leaves the record as pcb-flow wrote
    them until 2026-12-21: no parts_dir, no per-file hashes, the schematic
    and netlist in their past forms."""
    att, problems = releaselib.build(ws)
    assert not problems, problems
    if before_december:
        for key in ("attestation_sha256", "input_files", "checker_files"):
            att.pop(key)
        att["inputs"].pop("parts_dir")
        att["input_paths"].pop("parts_dir")
        for kind, rel, norm in (("sch", SCH, "sexpr_no_uuid"),
                                ("netlist", NET, "netlist_canonical")):
            past = statelib.PAST_FORMS[norm][-1]["fn"](ws / rel)
            att["inputs"][kind] = \
                f"{norm}:{hashlib.sha256(past).hexdigest()}"
        att["attestation_sha256"] = releaselib.seal(att)
    releaselib.write_attestation(ws, att)
    return att


def _verify(ws: Path, capsys) -> dict:
    """attest.py verify as a caller sees it. The refusal is verify's own,
    whatever the cause says."""
    capsys.readouterr()
    rc = attest.main(["verify", "--workspace", str(ws)])
    out = json.loads(capsys.readouterr().out)
    v = releaselib.verify(ws)
    assert (rc, out["valid"], out["problems"]) == (
        0 if v["valid"] else 1, v["valid"], v["problems"])
    assert ("cause" in out) is (not v["valid"])
    return out


def _board_files(cause: dict) -> dict:
    return {f["path"]: f["change"] for f in cause.get("board_files", [])}


def test_a_valid_record_carries_no_cause(tmp_path, capsys):
    ws = _sheeted_ws(tmp_path)
    att = _attest(ws)
    assert _verify(ws, capsys)["valid"]
    assert set(att["input_files"]["sch"]) == {SCH, "kicad/power.kicad_sch"}
    assert set(att["input_files"]["parts_dir"]) == {"parts/C1.json"}
    assert set(att["checker_files"]) == set(attestcause.CHECKER_FILES)


def test_an_undecodable_schematic_still_builds(tmp_path):
    """Its hash falls back to raw bytes; listing its sheets must not turn a
    release that passed into a crash."""
    ws = green_ws(tmp_path)
    (ws / SCH).write_bytes(b"(kicad_sch \xff\xfe)")
    files = attestcause.input_files(ws, {"sch": SCH})
    assert set(files["sch"]) == {SCH}


def test_a_changed_board_file_is_named(tmp_path, capsys):
    ws = _sheeted_ws(tmp_path)
    _attest(ws)
    (ws / "kicad" / "power.kicad_sch").write_text(
        '(kicad_sch (version 20260101) (symbol "R2"))', encoding="utf-8")
    (ws / "parts" / "C2.json").write_text("{}", encoding="utf-8")
    _nudge_pcb(ws)
    cause = _verify(ws, capsys)["cause"]
    assert cause["verdict"] == "board"
    # the sheet and the part, not only the root schematic and the folder
    assert _board_files(cause) == {"kicad/power.kicad_sch": "changed",
                                   "parts/C2.json": "added", PCB: "changed"}
    assert "kicad/power.kicad_sch" in cause["summary"]
    assert not cause.keys() & {"checker_changes", "checker_files_changed",
                               "cannot_tell"}


def test_a_changed_checker_is_named(tmp_path, capsys, monkeypatch):
    """The board's files are as released; pcb-flow hashes netlists another
    way, and nobody wrote the old form down."""
    ws = _sheeted_ws(tmp_path)
    _attest(ws)
    monkeypatch.setitem(statelib.NORMALIZERS, "netlist_canonical",
                        lambda p: b"v3" + p.read_bytes())
    real = attestcause.checker_files
    monkeypatch.setattr(attestcause, "checker_files", lambda: {
        **real(), "scripts/lib/statelib.py": "text_eol:other"})
    cause = _verify(ws, capsys)["cause"]
    assert cause["verdict"] == "checker"
    assert cause["checker_files_changed"] == ["scripts/lib/statelib.py"]
    assert NET in cause["checker_changes"][0]
    assert "board_files" not in cause and "record_needs" not in cause


def test_a_new_checker_version_is_the_checker(tmp_path, capsys, monkeypatch):
    ws = green_ws(tmp_path)
    _attest(ws)
    monkeypatch.setattr(checklib, "CHECKER_VERSION", 99)
    cause = _verify(ws, capsys)["cause"]
    assert cause["verdict"] == "checker", cause
    assert "board_files" not in cause


def test_board_and_checker_both_named(tmp_path, capsys, monkeypatch):
    ws = _sheeted_ws(tmp_path)
    _attest(ws)
    monkeypatch.setitem(statelib.NORMALIZERS, "netlist_canonical",
                        lambda p: b"v3" + p.read_bytes())
    _nudge_pcb(ws)
    cause = _verify(ws, capsys)["cause"]
    assert cause["verdict"] == "both"
    assert _board_files(cause) == {PCB: "changed"}
    assert any(NET in c for c in cause["checker_changes"])


def test_old_record_refused_by_the_checker_alone(tmp_path, capsys):
    """The 2026-12-21 case: every record refused at once, no board touched.
    The cause is the checker, and it says what the record can't speak for."""
    ws = _sheeted_ws(tmp_path)
    _attest(ws, before_december=True)
    cause = _verify(ws, capsys)["cause"]
    assert cause["verdict"] == "checker", cause
    assert "board_files" not in cause
    assert {e["input"]: e["files"] for e in cause["not_covered"]} == {
        "netlist": [NET], "parts_dir": ["parts/"],
        "sch": ["kicad/power.kicad_sch"]}
    assert "can't be ruled out" in cause["summary"]
    assert "input_files" in cause["record_needs"]


def test_old_record_edited_child_sheet_is_not_vouched_for(tmp_path, capsys):
    """An old record hashed only the root sheet, so an edited child can't be
    found from it: it must be listed as not covered, never as unchanged."""
    ws = _sheeted_ws(tmp_path)
    _attest(ws, before_december=True)
    (ws / "kicad" / "power.kicad_sch").write_text(
        '(kicad_sch (version 20260101) (symbol "R9"))', encoding="utf-8")
    cause = _verify(ws, capsys)["cause"]
    assert cause["verdict"] == "checker"
    assert "kicad/power.kicad_sch" in cause["summary"]
    # a real edit to a file the record did hash is still the board's
    (ws / NET).write_text(NET_TEXT.replace('"GND"', '"VCC"'),
                          encoding="utf-8")
    cause = _verify(ws, capsys)["cause"]
    assert cause["verdict"] == "both"
    assert _board_files(cause) == {NET: "changed"}


def test_neither_board_nor_checker(tmp_path, capsys):
    ws = green_ws(tmp_path)
    _attest(ws)
    st = state_mod.State.load(ws / "state.json")
    st.record_gate("verify", {"status": "fail", "failing_count": 1,
                              "counts": {"total": 1}})
    st.save()
    cause = _verify(ws, capsys)["cause"]
    assert cause["verdict"] == "neither"
    assert any("gate verify" in p for p in cause["other"])


def test_a_problem_no_rule_knows_is_not_guessed_at(tmp_path):
    ws = green_ws(tmp_path)
    att = _attest(ws)
    cause = attestcause.explain(ws, att, ["a message from next year"])
    assert cause["verdict"] == "cannot_tell"
    assert cause["cannot_tell"] == ["a message from next year"]


def test_a_fault_in_the_cause_leaves_the_refusal(tmp_path, capsys,
                                                 monkeypatch):
    ws = green_ws(tmp_path)
    _attest(ws)
    _nudge_pcb(ws)
    monkeypatch.setattr(attestcause, "explain",
                        lambda *a: {}["no such key"])
    cause = _verify(ws, capsys)["cause"]
    assert cause["verdict"] == "cannot_tell"
    assert "KeyError" in cause["summary"]


@pytest.mark.parametrize("norm, form, want", [
    ("text_eol", None, "911169ddaaf146af"),
    ("sexpr_no_uuid", None, "6893d2b52419a079"),
    ("sexpr_no_uuid", 0, "f0f8dfe746c11895"),
    ("json_canonical", None, "63c9663de90ee828"),
    ("netlist_canonical", None, "8da6d16f4d696048"),
    ("netlist_canonical", 0, "2e68b03583b4fffa"),
    ("gerber_design", None, "f72253c73b159e9f"),
    ("dir_text", None, "e3eb1914d74609b9"),
])
def test_a_changed_hash_form_keeps_its_past_form(tmp_path, norm, form, want):
    """A release record holds hashes in these forms. If this fails you
    changed what a normalizer returns: every record made before now stops
    matching, on boards nobody touched. Add the form as it was to
    statelib.PAST_FORMS with a row here, then update the current row; without
    it attest.py verify blames the board."""
    assert _hash_forms(tmp_path, norm, form)[:16] == want
    assert {n: len(f) for n, f in statelib.PAST_FORMS.items()} == {
        "sexpr_no_uuid": 1, "netlist_canonical": 1}
    assert len(statelib.NORMALIZERS) == 6


def _hash_forms(tmp_path: Path, norm: str, form: int | None) -> str:
    ws = _sheeted_ws(tmp_path)
    (ws / "d").mkdir()
    (ws / "d" / "a.txt").write_text("a\r\nb\n", encoding="utf-8")
    (ws / "kicad" / "x.json").write_text('{"b": 1, "a": [2]}',
                                         encoding="utf-8")
    path = ws / {"text_eol": "d/a.txt", "sexpr_no_uuid": SCH,
                 "json_canonical": "kicad/x.json", "netlist_canonical": NET,
                 "gerber_design": f"fab/{BOARD}_gerbers.zip",
                 "dir_text": "d"}[norm]
    if form is None:
        got = statelib.hash_artifact(path, norm)
        assert got.startswith(norm + ":"), got
        return got.split(":", 1)[1]
    return hashlib.sha256(
        statelib.PAST_FORMS[norm][form]["fn"](path)).hexdigest()

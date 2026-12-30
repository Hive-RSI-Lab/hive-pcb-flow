"""#684: fab_export refuses a board that changed after its release gates
passed; #1604: and an upload zip while a release gate is recorded failing;
and dfm_check wants a via-fill note for filled / via-in-pad boards."""
from __future__ import annotations

import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import fab_export  # noqa: E402
import dfm_check  # noqa: E402
import statelib  # noqa: E402

GOLD = REPO / "tests" / "golden" / "blinky2" / "blinky2.kicad_pcb"


def _workspace(tmp_path: Path, gates=("drc_routed", "verify", "dfm")) -> Path:
    ws = tmp_path / "ws"
    (ws / "kicad").mkdir(parents=True)
    pcb = ws / "kicad" / "b.kicad_pcb"
    shutil.copy(GOLD, pcb)
    dig = statelib.hash_artifact(pcb, statelib.norm_for_path(pcb))
    st = {"version": 2, "board": "b",
          "gates": {g: {"status": "pass", "last": {"inputs": {"pcb": dig}}}
                    for g in gates}}
    (ws / "state.json").write_text(json.dumps(st))
    return pcb


def test_untouched_board_not_stale(tmp_path):
    pcb = _workspace(tmp_path)
    r = fab_export.stale_gates(pcb)
    assert r["stale"] == {} and sorted(r["checked"]) == ["dfm", "drc_routed", "verify"]


def test_edited_board_is_refused(tmp_path):
    pcb = _workspace(tmp_path)
    pcb.write_text(pcb.read_text().replace("(segment", "(segment", 1)
                   .replace("(width 0.25)", "(width 0.3)", 1))
    assert pcb.read_text() != GOLD.read_text()
    with pytest.raises(fab_export.StaleBoardError, match="changed after gate"):
        fab_export.run(pcb, tmp_path / "out")


def test_dfm_check_audits_an_edited_board(tmp_path):
    """Its scratch export isn't a release: refusing it would stop the dfm gate
    from ever re-running on a board that changed since its last pass."""
    pcb = _workspace(tmp_path)
    pcb.write_text(pcb.read_text().replace("(width 0.25)", "(width 0.3)", 1))
    assert fab_export.stale_gates(pcb)["stale"]
    assert dfm_check.run(pcb)["status"]


def _fail(pcb: Path, gate: str = "verify") -> None:
    st_path = pcb.parent.parent / "state.json"
    st = json.loads(st_path.read_text())
    st["gates"][gate]["status"] = "fail"
    st_path.write_text(json.dumps(st))


def test_failing_release_gate_refuses_the_zip(tmp_path):
    """#1604: a release gate recorded 'fail' was never read (the stale check
    reads only passes), so the upload zip was written as if released."""
    pcb = _workspace(tmp_path)
    _fail(pcb)
    assert fab_export.stale_gates(pcb)["failing"] == {"verify": "fail"}
    out = tmp_path / "out"
    with pytest.raises(fab_export.ReleaseGateFailing, match=r"verify \(fail\)"):
        fab_export.run(pcb, out)
    assert not list(out.glob("*.zip"))
    rc = fab_export.main(["--pcb", str(pcb), "--out-dir", str(out),
                          "--out", str(tmp_path / "m.json")])
    err = json.loads((tmp_path / "m.json").read_text())
    assert rc == 2 and "ReleaseGateFailing" in err["error"]


@pytest.mark.parametrize("gate", ["erc", "sim_due", "sim"])
def test_failing_design_gate_refuses_the_zip(tmp_path, gate):
    """#2257: order files were made while sim_due was recorded 'fail': only
    the board's own gates were read, so a part nobody simulated shipped."""
    pcb = _workspace(tmp_path, gates=("drc_routed", "verify", "dfm", gate))
    assert fab_export.stale_gates(pcb)["failing"] == {}
    _fail(pcb, gate)
    out = tmp_path / "out"
    with pytest.raises(fab_export.ReleaseGateFailing, match=rf"{gate} \(fail\)"):
        fab_export.run(pcb, out)
    assert not list(out.glob("*.zip"))


def test_design_gate_digest_is_not_read_as_a_stale_board(tmp_path):
    """A passing design gate never makes the board stale, whatever it recorded."""
    pcb = _workspace(tmp_path, gates=("verify", "sim_due"))
    st_path = pcb.parent.parent / "state.json"
    st = json.loads(st_path.read_text())
    st["gates"]["sim_due"]["last"]["inputs"]["pcb"] = "sha256:other"
    st_path.write_text(json.dumps(st))
    r = fab_export.stale_gates(pcb)
    assert r["stale"] == {} and r["failing"] == {} and r["checked"] == ["verify"]


def test_earlier_board_gates_do_not_block(tmp_path):
    """A routed board outgrows place and drc: their old fails stay quiet."""
    pcb = _workspace(tmp_path, gates=("verify", "place", "drc"))
    _fail(pcb, "place")
    _fail(pcb, "drc")
    assert fab_export.stale_gates(pcb)["failing"] == {}


def test_allow_unreleased_zips_and_is_recorded(tmp_path):
    pcb = _workspace(tmp_path)
    _fail(pcb, "dfm")
    rc = fab_export.main(["--pcb", str(pcb), "--out-dir", str(tmp_path / "out"),
                          "--allow-unreleased", "--out", str(tmp_path / "m.json")])
    man = json.loads((tmp_path / "m.json").read_text())
    assert rc == 0 and man["gerber_zip"]
    assert man["failing_gates"] == {"dfm": "fail"}
    assert man["allow_unreleased"] is True


def test_scratch_export_of_a_failing_board_is_not_refused(tmp_path):
    """dfm_check and vendor export with make_zip=False: refusing them would
    stop the failing gate from ever re-running."""
    pcb = _workspace(tmp_path)
    _fail(pcb, "dfm")
    man = fab_export.run(pcb, tmp_path / "out", make_zip=False)
    assert man["gerber_zip"] is None and "allow_unreleased" not in man
    assert man["failing_gates"] == {"dfm": "fail"}


def test_passing_board_records_no_override(tmp_path):
    pcb = _workspace(tmp_path)
    assert fab_export.stale_gates(pcb)["failing"] == {}


def _review(pcb: Path, name: str, data) -> None:
    f = pcb.parent.parent / "reports" / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data))


@pytest.mark.parametrize("severity", ["error", "blocker", "MAJOR"])
def test_unanswered_review_finding_refuses_the_zip(tmp_path, severity):
    """#2257: order files were made with a serious review finding open."""
    pcb = _workspace(tmp_path)
    finding = {"severity": severity, "kind": "loop-unstable"}
    _review(pcb, "review-board.json", {"violations": [finding]})
    out = tmp_path / "out"
    with pytest.raises(fab_export.ReleaseGateFailing, match="loop-unstable"):
        fab_export.run(pcb, out)
    assert not list(out.glob("*.zip"))
    finding["answer"] = {"disposition": "fixed", "how": "snubber added"}
    _review(pcb, "review-board.json", {"violations": [finding]})
    man = fab_export.run(pcb, out)
    assert man["gerber_zip"] and "open_findings" not in man


def test_open_findings_reads_both_review_shapes(tmp_path):
    pcb = _workspace(tmp_path)
    ws = pcb.parent.parent
    _review(pcb, "review-schematic.json", {"violations": [
        {"severity": "warning"},
        {"severity": "error", "kind": "no-how", "answer": {
            "disposition": "fixed", "how": " "}}]})
    _review(pcb, "review-board.json", {"note": "clean"})
    _review(pcb, "first-spin/power.json", {"findings": [
        {"id": "POWER-1", "severity": "major"},
        {"id": "POWER-2", "severity": "blocker"},
        {"id": "POWER-3", "severity": "minor"}]})
    _review(pcb, "first-spin/dispositions.json",
            {"POWER-2": ["justified", "20 % margin"]})
    assert fab_export.open_findings(ws) == [
        "review-board.json: findings not readable",
        "review-schematic.json #2 (no-how)",
        "reports/first-spin POWER-1 (major)"]


def test_allow_unreleased_records_open_findings(tmp_path):
    pcb = _workspace(tmp_path)
    _review(pcb, "review-board.json", {"violations": [{"severity": "error"}]})
    man = fab_export.run(pcb, tmp_path / "out", allow_unreleased=True)
    assert man["gerber_zip"] and man["allow_unreleased"]
    assert man["open_findings"] == ["review-board.json #1 (None)"]


def test_no_workspace_is_not_checked(tmp_path):
    pcb = tmp_path / "x.kicad_pcb"
    shutil.copy(GOLD, pcb)
    assert fab_export.stale_gates(pcb)["stale"] == {}


def test_via_in_pad_board_is_flagged_without_note(tmp_path):
    pcb = tmp_path / "v.kicad_pcb"
    text = GOLD.read_text()
    # plant a filled via at the first SMD pad centre
    import check_wicking as cw
    import sexpdata
    root = sexpdata.loads(text)
    d = cw.board_defaults(root)
    pad = next(p for ps in cw.read_pads(root, d).values() for p in ps
               if p["kind"] == "smd")
    x, y = pad["center"]
    via = (f'\n  (via (at {x} {y}) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu")'
           f' (filling yes) (net 0) (uuid "00000000-0000-0000-0000-000000000684"))\n')
    pcb.write_text(text.rstrip()[:-1] + via + ")\n")
    facts = fab_export.via_fill_facts(pcb)
    assert facts["filled_vias"] >= 1 and facts["in_pad"]
    fab = tmp_path / "fab"
    fab.mkdir()
    vios: list = []
    dfm_check.check_via_fill_note(pcb, fab, vios)
    assert [v["kind"] for v in vios] == ["dfm_via_fill_note_missing"]
    assert vios[0]["severity"] == "error"
    fab_export.write_via_fill_note(pcb, fab)
    vios = []
    dfm_check.check_via_fill_note(pcb, fab, vios)
    assert vios == []


def test_plain_board_needs_no_note(tmp_path):
    vios: list = []
    dfm_check.check_via_fill_note(GOLD, tmp_path, vios)
    assert vios == []


def test_an_earlier_exports_files_stay_out_of_the_zip(tmp_path, capsys):
    """A renamed board's old Gerbers sat in fab/gerbers and went to the fab
    beside the new ones (PCB-0002-A, 2026-12-30)."""
    pcb = _workspace(tmp_path)
    out = tmp_path / "fab"
    first = fab_export.run(pcb, out)
    assert "left_out" not in first
    ger = out / "gerbers"
    old = ["old-F_Cu.gtl", "old-job.gbrjob", "old.drl", "old.ipc", "b-In1_Cu.g1"]
    for n in old:
        (ger / n).write_text("G04 old*\n")
    (ger / "README-FAB.txt").write_text("panel note\n")
    m = fab_export.run(pcb, out)
    names = zipfile.ZipFile(m["gerber_zip"]).namelist()
    assert m["left_out"] == sorted(old)
    assert sorted(names) == sorted([f["name"] for f in first["files"]]
                                   + ["README-FAB.txt"])
    assert [f["name"] for f in m["files"]] == names
    assert "old-F_Cu.gtl" in capsys.readouterr().err
    assert (ger / "old-F_Cu.gtl").exists()          # reported, never deleted

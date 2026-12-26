"""#1771: a pass that needed waivers says so everywhere it is quoted. A
builder waived its own 22 verify errors and reported "all gates pass"; one of
those waivers named the wrong connector."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import fab_export  # noqa: E402
import gate  # noqa: E402
import releaselib  # noqa: E402
import state as statemod  # noqa: E402
import statelib  # noqa: E402

GOLD = REPO / "tests" / "golden" / "blinky2" / "blinky2.kicad_pcb"
GATE = {"tool": "verify", "fail_severities": ["error"], "max_count": 0}


def finding(*refs, net="VBUS"):
    return {"check": "check_edge", "kind": "hole_edge", "severity": "error",
            "net": net, "refs": list(refs), "msg": "m"}


def waiver(net="VBUS", reason="the shell leg is meant to be open", **over):
    return {"check": "check_edge", "kind": "hole_edge", "net": net,
            "reason": reason, "approved": "a1111 2026-12-01", **over}


def judge(violations, waivers):
    rep = {"violations": violations, "counts": {"total": len(violations)}}
    return gate.evaluate("verify", GATE, rep, waivers=waivers)


@pytest.mark.parametrize("reviewer, alone", [
    (None, 1),                       # nobody
    ("A1111, 2026-12-02", 1),        # the same person again
    ("PENDING", 1),                  # a placeholder
    ("a2222 2026-12-02", 0),
])
def test_a_waived_error_counts_its_second_reader(reviewer, alone):
    w = waiver(**({"reviewer": reviewer} if reviewer else {}))
    res = judge([finding("J1")], [w])
    assert res["status"] == "pass" and res["waived_count"] == 1
    assert res.get("waived_one_reader", 0) == alone


def test_the_status_lines_say_waived():
    vs = [finding("J1"), finding("J2", net="GND")]
    res = judge(vs, [waiver(), waiver(net="GND", reviewer="a2222 2026-12-02")])
    assert gate.waived_note(res) == "2 waived, 1 with no second reader"
    assert gate.summary_lines(res, None, "page")[-1] == \
        "  (2 waived, 1 with no second reader)"
    res = judge(vs, [waiver(), waiver(net="GND")])
    assert gate.waived_note(res) == "2 waived, none with a second reader"
    clean = judge([], [])
    assert gate.waived_note(clean) == ""
    assert "waived_one_reader" not in clean


@pytest.mark.parametrize("reason, named", [
    ("J2's shell legs hang over the edge", ["J2"]),    # the wrong connector
    ("J1's shell legs hang over the edge", []),
    ("same line as J2, and J1 has the clamp", []),     # both: fine
    ("clamped by D2 behind F1", []),                   # other kinds of part
    ("CC1 ends in 5.1k and reaches no IC", []),        # a net
    ("the footprint has open legs", []),
])
def test_a_reason_about_another_part_is_named(reason, named):
    assert releaselib.waiver_names_other_part(
        waiver(reason=reason), finding("J1")) == named
    res = judge([finding("J1")], [waiver(net="GND"), waiver(reason=reason)])
    assert res["status"] == "pass"                     # a warning, not a grade
    got = res.get("waivers_other_part", [])
    assert [g["index"] for g in got] == ([1] if named else [])
    if named:
        assert "J2" in got[0]["problem"] and "J1" in got[0]["problem"]


def test_a_finding_with_no_part_is_never_another_part():
    assert releaselib.waiver_names_other_part(
        waiver(reason="J2 is fine"), finding()) == []


def test_the_record_and_resume_keep_the_count(tmp_path):
    st = statemod.State.init(tmp_path, "b")
    st.record_gate("verify", judge([finding("J1")], [waiver()]), phase="P8")
    last = st.data["gates"]["verify"]["last"]
    assert (last["waived_count"], last["waived_one_reader"]) == (1, 1)
    assert st.resume_summary()["gates_passed_on_waivers"] == {"verify": 1}
    st.record_gate("verify", judge([], []), phase="P8")
    assert "waived_count" not in st.data["gates"]["verify"]["last"]
    assert "gates_passed_on_waivers" not in st.resume_summary()


def test_only_a_pass_is_a_pass_on_waivers():
    gates = {"verify": {"status": "pass", "last": {"waived_count": 22}},
             "dfm": {"status": "fail", "last": {"waived_count": 3}},
             "erc": {"status": "pass", "last": None}}
    assert statelib.passed_on_waivers(gates) == {"verify": 22}
    assert statelib.waived_words({"verify": 22, "dfm": 3}) == "verify 22, dfm 3"


def test_the_fab_export_reads_the_count(tmp_path):
    ws = tmp_path / "ws"
    (ws / "kicad").mkdir(parents=True)
    pcb = ws / "kicad" / "b.kicad_pcb"
    shutil.copy(GOLD, pcb)
    (ws / "state.json").write_text(json.dumps({"version": 2, "board": "b", "gates": {
        "verify": {"status": "pass", "last": {"waived_count": 22}},
        "drc_routed": {"status": "pass", "last": {}}}}), encoding="utf-8")
    assert fab_export.stale_gates(pcb)["waived"] == {"verify": 22}

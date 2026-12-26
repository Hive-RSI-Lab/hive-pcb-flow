"""#910: the release gate fails when a connector check judged nothing.

The laptop board shipped with its microSD socket (J6, SIM-SMD_8P-1040310811)
facing backwards: no connector_mating.yaml family knew the part, so
check_mating judged no connector at all, check_connector_fit had no
extraction for any of J1-J10, and both read as a pass. Now verify_all adds a
connector_check_unjudged error that names the connectors under --strict (the
release gate); mid-pipeline runs keep it in coverage only. Only a waiver
naming every connector lets it through.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests"))
import gate  # noqa: E402
import verify_all  # noqa: E402
from test_mating import _board, _fp, _pad, small, usbc  # noqa: E402

KIND = "connector_check_unjudged"
# The laptop board's J6 pad layout under a name no family row knows (the
# real SIM-SMD_8P-1040310811 has a card_slot row since #911).
SD_PADS = "".join(_pad(str(i + 1), -3.3 + 1.1 * i, 5.0, 0.7, 1.4)
                  for i in range(8))
SD_CY = (-7.0, -6.0, 7.0, 6.5)


def _check(name):
    return next(c for c in verify_all.CHECKS if c["name"] == name)


def _planted(tmp_path):
    """An unrecognised edge connector at the board edge, nothing else."""
    return _board(tmp_path, _fp("J6", "SOCKET-SMD_8P-UNLISTED", 15.0, 13.0,
                                pads=SD_PADS, cy=SD_CY)
                  + small("R1", 5.0, 5.0), w=30.0, h=20.0)


def _run(pcb, tmp_path, strict):
    rd = tmp_path / ("strict" if strict else "lenient")
    rd.mkdir()
    res = [verify_all.run_one(_check(n), {"pcb": str(pcb)}, rd, {}, strict)
           for n in verify_all.CONNECTOR_CHECKS]
    return res, verify_all.merge(pcb, res, {}, strict)


def _holes(m):
    return [v for v in m["violations"] if v.get("kind") == KIND]


def test_planted_unknown_edge_connector_fails_the_release_gate(tmp_path):
    pcb = _planted(tmp_path)
    res, m = _run(pcb, tmp_path, strict=True)
    by = {r["name"]: r for r in res}
    for name in verify_all.CONNECTOR_CHECKS:
        assert by[name]["nothing_to_judge"], name
        assert any(x.startswith("J6") for x in by[name]["not_judged"]), name
    holes = _holes(m)
    assert sorted(h["unjudged_by"] for h in holes) == \
        sorted(verify_all.CONNECTOR_CHECKS)
    assert all(h["severity"] == "error" and h["refs"] == ["J6"]
               for h in holes)
    assert "J6" in holes[0]["msg"] and "verify-waivers.json" in holes[0]["msg"]
    assert m["status"] == "violations"
    assert m["counts"]["by_check"]["verify_all"] == 2
    g = {"strict": False, "fail_severities": ["error"], "max_count": 0}
    assert gate.evaluate("verify", g, m)["status"] == "fail"


def test_outside_release_it_stays_in_coverage(tmp_path):
    _, m = _run(_planted(tmp_path), tmp_path, strict=False)
    assert _holes(m) == []
    cov = m["coverage"]
    assert set(verify_all.CONNECTOR_CHECKS) <= set(cov["nothing_to_judge"])
    g = {"strict": False, "fail_severities": ["error"], "max_count": 0}
    assert gate.evaluate("verify", g, m)["status"] == "pass"


def test_a_waiver_must_name_every_connector(tmp_path):
    _, m = _run(_planted(tmp_path), tmp_path, strict=True)
    g = {"strict": False, "fail_severities": ["error"], "max_count": 0}
    base = {"check": "verify_all", "kind": KIND, "net": None,
            "reason": "J6 microSD mouth checked by hand against the Molex "
                      "104031 drawing", "approved": "test 2026-11-13"}
    # it sits at the edge, so #911's mating_edge_unjudged needs its own
    edge = {**base, "check": "mating", "kind": "mating_edge_unjudged",
            "refs": ["J6"]}
    assert gate.evaluate("verify", g, m, [{**base, "refs": ["J6"]}, edge])[
        "status"] != "fail"
    # naming some other part does not cover J6
    assert gate.evaluate("verify", g, m, [{**base, "refs": ["J1"]}])[
        "status"] == "fail"


def test_a_judged_connector_raises_nothing(tmp_path):
    """check_mating judges a known USB-C at the edge: no hole from it."""
    pcb = _board(tmp_path, usbc("J1", 15.0, 16.0) + small("R1", 5.0, 5.0))
    res, m = _run(pcb, tmp_path, strict=True)
    assert not [h for h in _holes(m) if h["unjudged_by"] == "check_mating"]


def test_a_board_without_connectors_is_not_flagged(tmp_path):
    pcb = _board(tmp_path, small("R1", 5.0, 5.0) + small("U1", 9.0, 5.0))
    _, m = _run(pcb, tmp_path, strict=True)
    assert _holes(m) == [] and m["status"] == "pass"


def test_merge_rule_on_results():
    def r(name, **kw):
        return {"name": name, "status": "pass", "counts": {"total": 0},
                "report": None, "violations": [], **kw}
    res = [r("check_mating", nothing_to_judge="no family",
             not_judged=["J2 (X)", "P3 (Y)"]),
           r("check_mate_pins", nothing_to_judge="no pairs",
             not_judged=["J9 (Z)"]),
           r("check_connector_fit", nothing_to_judge="none",
             not_judged=[]),
           r("check_straps", nothing_to_judge="no MCU")]
    m = verify_all.merge("b.kicad_pcb", res, strict=True)
    holes = _holes(m)
    assert len(holes) == 1 and holes[0]["refs"] == ["J2", "P3"]
    assert holes[0]["severity"] == "error"
    assert _holes(verify_all.merge("b.kicad_pcb", res)) == []


# A castellated module (tests/fixtures/castellated: J1 and J2, six half-holes
# each on opposite edges). SparkFun's Pro Micro RP2040 could only pass the
# release gate on waivers for its two rows, which have no mouth to turn.
CASTELLATED = REPO / "tests" / "fixtures" / "castellated" / \
    "castellated_edge.kicad_pcb"


def _edge(m):
    return sorted(v["refs"][0] for v in m["violations"]
                  if v["kind"] == "mating_edge_unjudged")


def _castellated(tmp_path, edit=lambda t: t):
    out = tmp_path / "b.kicad_pcb"
    out.write_text(edit(CASTELLATED.read_text(encoding="utf-8")),
                   encoding="utf-8")
    return out


def test_castellated_rows_are_soldered_not_plugged_in(tmp_path):
    res, m = _run(_castellated(tmp_path), tmp_path, strict=True)
    assert _edge(m) == [] and _holes(m) == []
    assert not any(r["not_judged"] for r in res)


def test_planted_plain_holes_at_the_edge_still_fail_the_release_gate(tmp_path):
    """The planted fault: the same rows without the castellated property are
    connectors at the edge nobody judged, as before."""
    pcb = _castellated(
        tmp_path, lambda t: t.replace("(property pad_prop_castellated)", ""))
    _, m = _run(pcb, tmp_path, strict=True)
    assert _edge(m) == ["J1", "J2"]
    assert len(_holes(m)) == 2


def test_header_holes_beside_half_holes_still_need_a_drawing(tmp_path):
    """J1 with one plain pad, as a Pro Micro's row has header holes: no mouth
    to turn, but pins go into it, so the fit check still names it."""
    pcb = _castellated(
        tmp_path, lambda t: t.replace("(property pad_prop_castellated)", "", 1))
    res, m = _run(pcb, tmp_path, strict=True)
    assert _edge(m) == []
    left = {r["name"]: r["not_judged"] for r in res}
    assert not left["check_mating"]
    assert left["check_connector_fit"] == ["J1: no extraction"]

"""T6 req-lint tests: check_requirements.py pins the P0 artifact's location
and section schema deterministically.

Criteria -> tests:
  - all five root-level real requirements.md pass (lint starts green)
                                     -> test_real_boards_pass
  - the shipped carrier escape (file under architecture/) fails req_misplaced
    naming the stray path             -> test_carrier_misplaced
  - hermetic misplaced workspace      -> test_misplaced_tmp_workspace
  - no file anywhere -> req_missing   -> test_missing_entirely
  - section 8 deleted -> req_sections -> test_section_deleted
  - section 9 'none' ok; unnumbered prose -> req_oq_format warning, exit 0
                                     -> test_open_question_format
  - #1596: a document that puts a part on the wrong side of the placed board
    -> doc_part_side_drift warning, exit 0
                                     -> test_part_side_drift_warns
    a claim that agrees, or isn't about the part -> silent
                                     -> test_part_side_silent
    no board, or a refdes on both sides -> nothing to compare
                                     -> test_part_side_needs_one_answer
    the shipped escape (J5 in lumina-par's design doc) and nothing else
                                     -> test_part_side_real_board
  - SPEC 6 plumbing: --out file, missing workspace exit 2
                                     -> test_out_and_bad_workspace
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import check_requirements  # noqa: E402
from _boards import real_board  # noqa: E402

ROOT_BOARDS = ["stm32-blinky", "usb-buck", "pd-trigger", "lumina-par",
               "lumina-strobe"]

CONFORMING = "\n".join(
    [f"## {n}. {name}\n\nbody {n}" + (n == 4) * "\n\nAir: 0 to 25 C."
     for n, name in check_requirements.SECTION_NAMES.items() if n != 9]
    + ["## 9. Open questions", "", "1. A numbered question? (default: yes)"]
) + "\n"


def run(ws, tmp_path=None, capsys=None, *extra):
    code = check_requirements.main(["--workspace", str(ws), *extra])
    out = capsys.readouterr().out
    return code, (json.loads(out) if out.strip() else None)


def kinds(payload):
    return [v["kind"] for v in payload["violations"]]


@pytest.mark.parametrize("board", ROOT_BOARDS)
def test_real_boards_pass(board, capsys):
    code, payload = run(real_board(board), None, capsys)
    assert code == 0, payload["violations"]
    assert payload["status"] == "pass"
    assert set(range(1, 10)) <= set(payload["sections_found"])


def test_carrier_misplaced(capsys):
    """The one live escape: lumina-carrier wrote to architecture/ and the
    design-doc PDF shipped a 'not found' stub."""
    code, payload = run(real_board("lumina-carrier"), None, capsys)
    assert code == 1
    assert kinds(payload) == ["req_misplaced"]
    v = payload["violations"][0]
    assert v["stray_path"] == "architecture/requirements.md"
    assert "workspace root" in v["remediation"]


def test_misplaced_tmp_workspace(tmp_path, capsys):
    ws = tmp_path / "ws"
    (ws / "architecture").mkdir(parents=True)
    (ws / "architecture" / "requirements.md").write_text(CONFORMING,
                                                         encoding="utf-8")
    code, payload = run(ws, tmp_path, capsys)
    assert code == 1
    assert kinds(payload) == ["req_misplaced"]


def test_missing_entirely(tmp_path, capsys):
    ws = tmp_path / "ws"
    ws.mkdir()
    code, payload = run(ws, tmp_path, capsys)
    assert code == 1
    assert kinds(payload) == ["req_missing"]


def test_section_deleted(tmp_path, capsys):
    ws = tmp_path / "ws"
    ws.mkdir()
    mutant = CONFORMING.replace("## 8. Compliance/safety flags", "## mutant")
    (ws / "requirements.md").write_text(mutant, encoding="utf-8")
    code, payload = run(ws, tmp_path, capsys)
    assert code == 1
    assert kinds(payload) == ["req_sections"]
    assert payload["violations"][0]["section"] == 8
    # conforming doc passes as-is
    (ws / "requirements.md").write_text(CONFORMING, encoding="utf-8")
    code, payload = run(ws, tmp_path, capsys)
    assert code == 0, payload["violations"]


def test_open_question_format(tmp_path, capsys):
    ws = tmp_path / "ws"
    ws.mkdir()
    # literal 'none' is fine
    doc = CONFORMING.replace("1. A numbered question? (default: yes)", "None.")
    (ws / "requirements.md").write_text(doc, encoding="utf-8")
    code, payload = run(ws, tmp_path, capsys)
    assert code == 0 and not payload["violations"]
    # bold '**1.' questions (lumina style) are fine
    doc = CONFORMING.replace("1. A numbered question?",
                             "**1. A bold question?**")
    (ws / "requirements.md").write_text(doc, encoding="utf-8")
    code, payload = run(ws, tmp_path, capsys)
    assert code == 0 and not payload["violations"]
    # unnumbered prose warns but stays exit 0 (advisory)
    doc = CONFORMING.replace("1. A numbered question? (default: yes)",
                             "what about the enclosure, and the budget?")
    (ws / "requirements.md").write_text(doc, encoding="utf-8")
    code, payload = run(ws, tmp_path, capsys)
    assert code == 0
    assert kinds(payload) == ["req_oq_format"]
    assert payload["violations"][0]["severity"] == "warning"
    assert payload["status"] == "pass"


def test_out_and_bad_workspace(tmp_path, capsys):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "requirements.md").write_text(CONFORMING, encoding="utf-8")
    out = tmp_path / "req.json"
    code = check_requirements.main(["--workspace", str(ws),
                                    "--out", str(out)])
    capsys.readouterr()
    assert code == 0
    assert json.loads(out.read_text(encoding="utf-8"))["status"] == "pass"
    code = check_requirements.main(["--workspace", str(tmp_path / "nope")])
    err = json.loads(capsys.readouterr().out)
    assert code == 2 and err["status"] == "error"


def fp(ref, layer):
    return (f'  (footprint "x:y" (layer "{layer}") (at 10 10)\n'
            f'    (property "Reference" "{ref}" (at 0 0) (layer "F.SilkS")))\n')


def side_ws(tmp_path, sentence, tex=None, **boards):
    """J1, C1-C3 on the front, J3 and J4 on the back."""
    ws = tmp_path / "ws"
    (ws / "kicad").mkdir(parents=True)
    boards = boards or {"b": "".join(
        fp(r, "B.Cu" if r in ("J3", "J4") else "F.Cu")
        for r in ("J1", "C1", "C2", "C3", "J3", "J4"))}
    for name, body in boards.items():
        (ws / "kicad" / f"{name}.kicad_pcb").write_text(
            f"(kicad_pcb (version 20240108)\n{body})\n", encoding="utf-8")
    (ws / "requirements.md").write_text(
        CONFORMING.replace("body 4", sentence), encoding="utf-8")
    if tex is not None:
        d = ws / "reports" / "design_doc"
        d.mkdir(parents=True)
        (d / "b-design-doc.tex").write_text(tex, encoding="utf-8")
    return ws


@pytest.mark.parametrize("sentence, refs, side", [
    ("J1 is on B.Cu.", ["J1"], "back"),
    ("J1 (the input header) is mounted on the bottom side.", ["J1"], "back"),
    ("**J3** must sit on the top side of the board.", ["J3"], "front"),
    ("J3/J4 are placed on `F.Cu`.", ["J3", "J4"], "front"),
    ("C1-C3 and J3 go on the underside.", ["C1", "C2", "C3"], "back"),
    ("Mount J1 on the back of the board.", ["J1"], "back"),
    ("J1 is a bottom-side part.", ["J1"], "back"),
    ("| ref | part |\n|---|---|\n| J1 | header, bottom side |", ["J1"], "back"),
    ("The harness leaves downward, so J1\nis on\nB.Cu.", ["J1"], "back"),
])
def test_part_side_drift_warns(sentence, refs, side, tmp_path, capsys):
    ws = side_ws(tmp_path, sentence)
    code, payload = run(ws, tmp_path, capsys)
    assert code == 0 and payload["status"] == "pass"
    assert kinds(payload) == ["doc_part_side_drift"]
    v = payload["violations"][0]
    assert v["severity"] == "warning"
    assert (v["part_refs"], v["doc_side"]) == (refs, side)
    # the line named is the one the parts are written on
    text = (ws / "requirements.md").read_text(encoding="utf-8").splitlines()
    assert refs[0] in text[v["line"] - 1]


@pytest.mark.parametrize("sentence", [
    # agrees with the board
    "J3 is on B.Cu, and J1 is on the top side.",
    "J3/J4 are reverse-mounted on the bottom side.",
    "| J4 | reverse-mounted, bottom side |",
    # a part the board doesn't have
    "J9 is on B.Cu.",
    # an edge, or a cell that may mean one
    "J1 is on the bottom edge.",
    "J1 is on the back edge of the board.",
    "| J1 | bottom |",
    # its copper, pins or neighbours
    "J1's shield is on B.Cu.",
    "J1.2 is on B.Cu.",
    "The pour under J1 is on B.Cu.",
    "J1 is tied to the pour on B.Cu.",
    "J1 is on the B.Cu ground pour.",
    "J1 is opposite the connector on the bottom side.",
    # not said to be so
    "J1 is not on B.Cu.",
    "If J1 is on B.Cu the case won't close.",
    "In rev A J1 was on the bottom side.",
    'The brief says "J1 is on B.Cu".',
])
def test_part_side_silent(sentence, tmp_path, capsys):
    code, payload = run(side_ws(tmp_path, sentence), tmp_path, capsys)
    assert code == 0
    assert payload["violations"] == []
    assert payload["part_side_docs"] == ["requirements.md"]


def test_part_side_design_doc(tmp_path, capsys):
    """The .tex is read through its markup, once per part and side; an order in
    it is often the option turned down, so only statements count."""
    tex = (r"\section{Layout}" "\n"
           r"\textbf{J1} is on \texttt{B.Cu}. J1 sits on the bottom side." "\n\n"
           r"Alternative: put C1--C3 on B.Cu." "\n\n"
           r"J1 & header \\ \hline" "\n" r"J4 & header, top side \\" "\n")
    code, payload = run(side_ws(tmp_path, "body", tex), tmp_path, capsys)
    assert code == 0
    got = [(v["doc"], v["line"], v["part_refs"], v["doc_side"])
           for v in payload["violations"]]
    doc = "reports/design_doc/b-design-doc.tex"
    assert got == [(doc, 2, ["J1"], "back"), (doc, 7, ["J4"], "front")]


def test_part_side_needs_one_answer(tmp_path, capsys):
    both = side_ws(tmp_path / "two", "J1 is on B.Cu.",
                   main=fp("J1", "F.Cu"), panel=fp("J1", "B.Cu"))
    assert run(both, tmp_path, capsys)[1]["violations"] == []
    none = tmp_path / "none"
    none.mkdir()
    (none / "requirements.md").write_text(
        CONFORMING.replace("body 4", "J1 is on B.Cu."), encoding="utf-8")
    code, payload = run(none, tmp_path, capsys)
    assert code == 0 and payload["violations"] == []
    assert payload["part_side_docs"] == []


def test_part_side_real_board(capsys):
    """The live escape: J3 and J4 were moved to the back and the doc says so
    correctly, but it also puts J5 there, which is on the front."""
    code, payload = run(real_board("lumina-par"), None, capsys)
    assert code == 0
    assert [(v["kind"], v["part_refs"], v["doc_side"])
            for v in payload["violations"]] \
        == [("doc_part_side_drift", ["J5"], "back")]

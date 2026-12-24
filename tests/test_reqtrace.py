"""check_requirements content legs (#1630): what requirements.md says against
the constraints, the architecture docs, the netlist and the calculations."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import check_requirements  # noqa: E402
import reqtrace  # noqa: E402

BODY = {1: "A small sensor board.", 2: "One header.", 3: "Fed from the header.",
        4: "Air: 0 to 25 C.", 5: "Any size.", 6: "Five boards.", 7: "Fab.",
        8: "None.", 9: "none"}


def board(tmp_path, sections=None, *, cons=None, parts=None, nets=(),
          docs=None):
    """A workspace; parts is {ref: value}, docs {path: text or object}."""
    ws = tmp_path / "ws"
    ws.mkdir()
    body = {**BODY, **(sections or {})}
    (ws / "requirements.md").write_text("".join(
        f"## {n}. {check_requirements.SECTION_NAMES[n]}\n\n{t}\n\n"
        for n, t in body.items()), encoding="utf-8")
    docs = dict(docs or {})
    if cons is not None:
        docs["architecture/constraints.json"] = cons
    if parts is not None:
        docs["kicad/ws.net"] = (
            '(export (version "E") (components '
            + " ".join(f'(comp (ref "{r}") (value "{v}") (footprint "x:y"))'
                       for r, v in parts.items())
            + ") (nets " + " ".join(
                f'(net (code "{i}") (name "{n}") (node (ref "R1") (pin "1")))'
                for i, n in enumerate(nets, 1)) + "))")
    for name, text in docs.items():
        p = ws / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text if isinstance(text, str) else json.dumps(text),
                     encoding="utf-8")
    return ws


def lint(ws, kind=None):
    payload, _ = check_requirements.run(["--workspace", str(ws)])
    assert payload["status"] == "pass"          # warnings only
    return payload, [v for v in payload["violations"]
                     if kind in (None, v["kind"])]


def test_a_plain_brief_is_silent(tmp_path):
    assert lint(board(tmp_path))[1] == []


# ------------------------------------------------ req_environment_unstated

@pytest.mark.parametrize("text, why", [
    ("Indoor use.", "no temperature"),
    ("Room air, 25 C.", "one temperature (25 C)"),
    ("Max ambient 50 C.", "only a hot end (50 C)"),
    ("Laminate Tg 130-150 C.", "not an operating range"),
])
def test_range_unstated(text, why, tmp_path):
    _, hits = lint(board(tmp_path, {4: text}))
    assert [(v["kind"], v["why"]) for v in hits] == [
        ("req_environment_unstated", "unstated")]
    assert why in hits[0]["msg"]
    assert hits[0]["severity"] == "warning" and hits[0]["section"] == 4


@pytest.mark.parametrize("text, want", [
    ("Operating ambient 0 to 40 C.", [0, 40]),
    ("Outdoor, -20°C to +60°C.", [-20, 60]),
    ("Max ambient 50 C. Minimum not stated. ASSUMED: 0 C.", [0, 50]),
    ("Industrial temperature grade.", [-40, 85]),
])
def test_range_stated(text, want, tmp_path):
    payload, hits = lint(board(tmp_path, {4: text}))
    assert hits == [] and payload["operating_range_c"] == want


@pytest.mark.parametrize("cons, said", [
    ({"ambient_c": 60}, "ambient_c is 60 C"),
    ({}, "no ambient_c"),
    ({"ambient_c": 40, "ambient_min_c": 0}, "ambient_min_c is 0 C"),
    ({"ambient_c": 40}, "no ambient_min_c"),
    ({"ambient_c": 40, "ambient_min_c": -10}, None),
])
def test_range_against_constraints(cons, said, tmp_path):
    _, hits = lint(board(tmp_path, {4: "Air: -10 to 40 C."}, cons=cons))
    if said is None:
        assert hits == []
    else:
        assert [v["why"] for v in hits] == ["differs"]
        assert said in hits[0]["msg"]


def test_air_in_the_box_may_be_the_ambient(tmp_path):
    text = "Room 0 to 40 C. Air inside the housing reaches 60 C."
    assert lint(board(tmp_path, {4: text}, cons={"ambient_c": 60}))[1] == []


# ---------------------------------------------------------- req_fact_drift

@pytest.mark.parametrize("five, doc, fact, found", [
    ("40 x 30 mm.", "- Outline: 45 x 30 mm.", "outline", "45 x 30 mm"),
    ("4 layers.", "Stackup: 2-layer FR-4.", "layers", "2 layers"),
    ("4 layers.", "Chosen: JLC2313.", "layers", "2 layers"),
    ("2 layers, 1.6 mm thick.", "| Thickness | 0.80 mm |", "thickness",
     "0.8 mm"),
    ("Castellated edge, 2.54 mm pitch.", "Castellations: 1.27 mm pitch.",
     "castellation pitch", "1.27 mm"),
    ("Mounting hole rectangle 30 x 20 mm.",
     "Hole pattern: mounting hole rectangle 32 x 20 mm.", "hole pattern",
     "32 x 20 mm"),
    ("At most 25 x 15 mm.", "Board grows 25 x 15 -> 25 x 21 mm.", "outline",
     "25 x 21 mm"),
])
def test_fact_drift(five, doc, fact, found, tmp_path):
    _, hits = lint(board(tmp_path, {5: five},
                         docs={"architecture/stackup.md": f"# Notes\n\n{doc}\n"}))
    assert [(v["kind"], v["fact"], v["found"]) for v in hits] == [
        ("req_fact_drift", fact, found)]
    assert hits[0]["at"] == ["architecture/stackup.md:3"]


def test_fact_drift_reads_an_icd_table(tmp_path):
    _, hits = lint(board(tmp_path, {5: "40 x 30 mm."}, docs={
        "brief/module-icd.md": "| Outline | 50 x 30 mm |\n"}))
    assert [v["at"] for v in hits] == [["brief/module-icd.md:1"]]


@pytest.mark.parametrize("five, doc", [
    ("40 x 30 mm.", "Outline: 40.0 x 30.0 mm."),
    ("At most 40 x 30 mm.", "Outline: 35 x 28 mm."),     # a cap, and smaller
    ("2 layers, or 4 if the heat asks.", "Stackup: 4-layer."),
    ("40 x 30 mm.", "The antenna module is 18 x 25 mm."),
    ("Any size.", "Outline: 40 x 30 mm."),               # nothing to differ
    ("4 layers.", "A 2-layer board was tried and rejected."),
])
def test_fact_drift_silent(five, doc, tmp_path):
    assert lint(board(tmp_path, {5: five},
                      docs={"architecture/a.md": doc}))[1] == []


# ------------------------------------------------------- req_block_missing

@pytest.mark.parametrize("text, function", [
    ("USB-C input for power.", "USB connector"),
    ("SWD header for programming.", "debug or programming port"),
    ("The board charges the cell from USB.", "battery charger"),
])
def test_block_missing(text, function, tmp_path):
    _, hits = lint(board(tmp_path, {2: text}, parts={"R1": "10k"}),
                   "req_block_missing")
    assert function in [v["function"] for v in hits]
    assert all(v["said"] in v["msg"] for v in hits)


@pytest.mark.parametrize("text, parts, nets", [
    ("USB-C input for power.", {"J1": "TYPE-C-31-M-12"}, ()),
    ("SWD for programming.", {"R1": "10k"}, ("SWDIO", "SWCLK")),
    ("No USB connector.", {"R1": "10k"}, ()),
    ("USB-C is on the carrier board.", {"R1": "10k"}, ()),
])
def test_block_present_or_denied(text, parts, nets, tmp_path):
    assert lint(board(tmp_path, {2: text}, parts=parts, nets=nets))[1] == []


def test_block_waits_for_a_readable_netlist(tmp_path):
    ws = board(tmp_path, {2: "USB-C input."})
    assert lint(ws)[1] == []
    (ws / "kicad").mkdir()
    (ws / "kicad" / "ws.net").write_text("(broken", encoding="utf-8")
    assert lint(ws)[1] == []


def test_every_function_row_is_whole():
    rows = reqtrace.functions()
    assert len({r["name"] for r in rows}) == len(rows) >= 10
    for r in rows:
        assert set(r) - {"nets"} == {"name", "words", "parts", "looks_for"}


# ------------------------------------------------------------ req_untraced

R1 = {"R1": "10k"}


def test_untraced_number(tmp_path):
    ws = board(tmp_path, {3: "Rail 3.3 V.\nLoad 600 mA peak."},
               cons={"rails": [{"net": "+3V3"}], "notes": "3.3 V rail"},
               parts=R1)
    payload, hits = lint(ws)
    assert [(v["kind"], v["section"], v["numbers"]) for v in hits] == [
        ("req_untraced", 3, ["600 mA"])]
    assert payload["numbers_traced"] == 2


@pytest.mark.parametrize("name, doc", [
    ("architecture/constraints.json", {"rails": [{"max_a": 0.6}]}),
    ("architecture/constraints.json", {"rails": [{"current_ma": 600}]}),
    ("reports/calc.json", {"load": "0.6 A at the output"}),
    ("sims/load.bounds.json", {"bounds": [
        {"measure": "iout", "min": 0.55, "max": 0.65, "msg": "load"}]}),
])
def test_traced_by_each_source(name, doc, tmp_path):
    docs = {"architecture/constraints.json": {}, name: doc}
    ws = board(tmp_path, {3: "Load 600 mA peak."}, parts=R1, docs=docs)
    assert lint(ws)[1] == []


def test_traced_by_requirement_id(tmp_path):
    ws = board(tmp_path, {3: "- PWR-01: load 600 mA peak."}, parts=R1,
               cons={"notes": "PWR-01 is met by the regulator's rating"})
    assert lint(ws)[1] == []


def test_its_own_report_is_no_evidence(tmp_path):
    ws = board(tmp_path, {3: "Load 600 mA peak."}, cons={}, parts=R1)
    payload, first = lint(ws)
    (ws / "reports").mkdir()
    (ws / "reports" / "req.json").write_text(json.dumps(payload),
                                             encoding="utf-8")
    (ws / "reports" / "all.json").write_text(json.dumps(
        {"violations": payload["violations"]}), encoding="utf-8")
    assert len(first) == 1 and lint(ws)[1] == first


@pytest.mark.parametrize("text", [
    "ASSUMED: load 600 mA.",
    "Loss 3.3 V * 0.5 A = 1.65 W.",
    "Charge at 0.5C.",
    "Tolerance +/-10 ohm.",
    "Load 0 W when off.",
])
def test_numbers_nobody_has_to_trace(text, tmp_path):
    assert lint(board(tmp_path, {3: text}, cons={}, parts=R1))[1] == []


def test_untraced_waits_for_a_design(tmp_path):
    assert lint(board(tmp_path, {3: "Load 600 mA."}))[1] == []

"""check_crystal and the place gate's `crystal` family (ANA-10): a crystal sits
within 12 mm of the chip it clocks, and an oscillator is left alone."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import check_crystal  # noqa: E402
import cluster_violations  # noqa: E402
import place_judge  # noqa: E402
import place_metrics  # noqa: E402

GOLDEN = REPO / "tests" / "golden"
BLINKY2 = GOLDEN / "blinky2" / "blinky2.kicad_pcb"
MUTANT = GOLDEN / "mutants" / "crystal-far" / "blinky2.kicad_pcb"


def _board(tmp_path, parts, name="b"):
    """A board from {ref: (attributes, [(number, net, x, y, more)])}: a side
    ("B.Cu"), a value, a library name and whether the part is left off are the
    attributes, `more` is text for inside the pad."""
    body = []
    for ref, (attr, pads) in parts.items():
        side = attr.get("side", "F.Cu")
        body.append(
            f'(footprint "{attr.get("lib", "t:x")}" (layer "{side}") (at 0 0) '
            f'(property "Reference" "{attr.get("ref", ref)}" (at 0 0) '
            f'(layer "F.SilkS")) '
            f'(property "Value" "{attr.get("value", "x")}" (at 0 0) '
            f'(layer "F.Fab")) '
            + ("(attr smd dnp) " if attr.get("dnp") else "")
            + " ".join(
                f'(pad "{n}" smd rect (at {x} {y}) (size 0.5 0.5) '
                f'(layers "{side}") (net "{net}") {" ".join(more)})'
                for n, net, x, y, *more in pads) + ")")
    pcb = tmp_path / f"{name}.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20241229) (generator "t")\n'
        '(layers (0 "F.Cu" signal) (2 "B.Cu" signal))\n'
        + "\n".join(body) + ")\n", encoding="utf-8")
    return pcb


def _chip(ref="U1", x=0, nets=("/IN", "/OUT"), **attr):
    return {ref: (attr, [("1", nets[0], x, 0), ("2", nets[1], x, 1)])}


def _xtal(gap, ref="Y1", nets=("/IN", "/OUT"), more=(), **attr):
    """A crystal whose first line is `gap` mm long and the other shorter."""
    return {ref: (attr, [("1", nets[0], gap, 0), ("2", "GND", gap, 3),
                         ("3", nets[1], gap - 1, 1), *more])}


def _run(tmp_path, parts, name="b"):
    return check_crystal.run(["--pcb", str(_board(tmp_path, parts, name))])[0]


def _far(payload):
    """{crystal: distance} of the findings; U1 is the other part in each."""
    return {next(r for r in v["refs"] if r != "U1"): v["dist_mm"]
            for v in payload["violations"] if v["kind"] == "crystal_far"}


def _found(payload):
    return [(v["severity"], v["kind"], v["pin"], v["dist_mm"])
            for v in payload["violations"]]


@pytest.mark.parametrize("gap,want", [
    (3, []), (12, []),
    (12.1, [("warning", "crystal_far", "U1.1", 12.1)]),
    (30, [("warning", "crystal_far", "U1.1", 30.0)])])
def test_the_longer_line_is_held_to_12_mm(tmp_path, gap, want):
    p = _run(tmp_path, {**_chip(), **_xtal(gap)})
    assert _found(p) == want
    fact, = p["crystals"]
    assert (fact["ref"], fact["chip"], fact["gap_mm"]) == ("Y1", "U1", gap)
    assert [ln["gap_mm"] for ln in fact["lines"]] == [gap, gap - 1]


def test_the_finding_names_what_to_move(tmp_path):
    v, = _run(tmp_path, {**_chip(), **_xtal(20)})["violations"]
    assert v["refs"] == ["U1", "Y1"] and v["net"] == "/IN"
    assert v["pos"] == [20, 0] and v["limit_mm"] == 12
    assert "Move Y1 and its load capacitors" in v["msg"]
    assert cluster_violations.FIXER_HINTS[v["kind"]] == "placement"


def test_a_line_is_followed_through_one_series_resistor(tmp_path):
    r1 = {"R1": ({}, [("1", "/OUT", 19, 2), ("2", "/OUT_R", 18, 2)])}
    chip = _chip(nets=("/IN", "/OUT_R"))
    assert _found(_run(tmp_path, {**chip, **r1, **_xtal(20)}, "a")) \
        == [("warning", "crystal_far", "U1.1", 20.0)]
    # its own two resistors in a row are not a drive limiter
    r2 = {"R1": ({}, [("1", "/OUT", 19, 2), ("2", "/MID", 18, 2)]),
          "R2": ({}, [("1", "/MID", 17, 2), ("2", "/OUT_R", 16, 2)])}
    p = _run(tmp_path, {**chip, **r2, **_xtal(20)}, "b")
    assert p["crystals"] == [] and p["not_judged"][0].startswith("Y1:")


def test_a_resistor_across_the_crystal_does_not_carry_a_line_over(tmp_path):
    # 1 M feedback across the crystal: each line already has its own chip pin
    rf = {"R1": ({}, [("1", "/IN", 5, 5), ("2", "/OUT", 6, 5)])}
    fact, = _run(tmp_path, {**_chip(), **rf, **_xtal(4)})["crystals"]
    assert [ln["pin"] for ln in fact["lines"]] == ["U1.1", "U1.2"]


def test_a_resistor_to_ground_is_not_a_way_to_the_chip(tmp_path):
    chip = {"U1": ({}, [("1", "/IN", 0, 0), ("2", "GND", 0, 1)])}
    r = {"R1": ({}, [("1", "/OUT", 5, 5), ("2", "GND", 6, 5)])}
    p = _run(tmp_path, {**chip, **r, **_xtal(20)})
    assert p["crystals"] == [] and p["violations"] == []


def test_the_nearest_chip_both_lines_reach_is_the_one(tmp_path):
    # a clock buffer taps one line: it isn't what the crystal clocks
    tap = {"U2": ({}, [("1", "/IN", 21, 0)])}
    assert _found(_run(tmp_path, {**_chip(), **tap, **_xtal(20)}, "a")) \
        == [("warning", "crystal_far", "U1.1", 20.0)]
    near = _chip("U3", x=18)
    assert _run(tmp_path, {**_chip(), **near, **_xtal(20)},
                "b")["crystals"][0]["chip"] == "U3"


@pytest.mark.parametrize("name,more", [
    ("by its pin type", ("9", "/X", 40, 4, '(pintype "power_in")')),
    ("by its rail", ("9", "+3V3", 40, 4)),
    ("by its net's name", ("9", "/rf/OSC_VDD", 40, 4)),
    ("by its pin's name", ("9", "/X", 40, 4, '(pinfunction "VCC_9")'))])
def test_an_oscillator_is_left_alone(tmp_path, name, more):
    p = _run(tmp_path, {**_chip(), **_xtal(40, more=[more])})
    assert p["crystals"] == [] and p["violations"] == []
    assert "not_judged" not in p and p["nothing_to_judge"]


@pytest.mark.parametrize("ref,attr,judged", [
    ("Y1", {}, True), ("XTAL1", {}, True),
    ("X1", {"value": "16MHz crystal"}, True),
    ("X1", {"lib": "Crystal:Crystal_SMD_3225-4Pin"}, True),
    ("X1", {"value": "JST-2"}, False), ("J1", {}, False)])
def test_what_counts_as_a_crystal(tmp_path, ref, attr, judged):
    p = _run(tmp_path, {**_chip(), **_xtal(20, ref=ref, **attr)})
    assert _far(p) == ({ref: 20} if judged else {})


def test_a_part_left_off_the_board_is_not_judged(tmp_path):
    p = _run(tmp_path, {**_chip(), **_xtal(20, dnp=True)})
    assert p["crystals"] == [] and p["violations"] == []


def test_a_name_used_twice_is_listed_not_judged(tmp_path):
    twin = {"twin": _xtal(3)["Y1"]}
    twin["twin"][0]["ref"] = "Y1"
    p = _run(tmp_path, {**_chip(), **_xtal(20), **twin})
    assert p["violations"] == []
    assert p["not_judged"] == ["Y1: more than one part has this name"]


def test_the_other_side_is_told_not_judged(tmp_path):
    p = _run(tmp_path, {**_chip(), **_xtal(5, side="B.Cu")})
    assert p["violations"] == [] and p["crystals"][0]["same_side"] is False


def test_the_planted_fault_and_its_quiet_twin():
    """blinky2's own Y1 is a real finding; the mutant adds Y2."""
    own = _far(check_crystal.run(["--pcb", str(BLINKY2)])[0])
    far = _far(check_crystal.run(["--pcb", str(MUTANT)])[0])
    assert set(own) == {"Y1"}
    assert far == {**own, "Y2": 13.87}


def test_the_place_gate_reports_it_and_the_judge_fails_on_it():
    """A warning, so the gate passes; place_judge's legal score counts it."""
    payload, _ = place_metrics.run(["--pcb", str(MUTANT)])
    assert set(_far(payload)) == {"Y1", "Y2"}
    assert {v["severity"] for v in payload["violations"]} == {"warning"}
    assert [c["ref"] for c in payload["metrics"]["crystals"]] == ["Y1", "Y2"]
    bg = place_judge.placelib.PlaceModel(MUTANT).bg
    legal = place_judge.judge_metrics(MUTANT, None, None, bg, {})[0]
    assert legal["verdict"] == "fail" and legal["value"] == 2
    assert [w["parts"] for w in legal["worst"]] == [["U1", "Y1"], ["U1", "Y2"]]

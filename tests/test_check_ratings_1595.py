"""#1595: gate resistors in parallel against the driver's floor (item 4), and
a part's value less its tolerance against the least it may be (item 8)."""
import json
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT / "scripts", ROOT / "tests"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import check_ratings as cr  # noqa: E402
import datasheet_extract  # noqa: E402
from test_check_ratings import _run, _ws  # noqa: E402

pytestmark = pytest.mark.smoke

DRV = {"mpn": "DRV", "description": "low-side gate driver", "pinout": [
    {"pin": "1", "name": "VDD", "type": "power_in"},
    {"pin": "2", "name": "GND", "type": "ground"},
    {"pin": "3", "name": "OUTH", "type": "output"},
    {"pin": "4", "name": "OUTL", "type": "output"}]}
FLOOR = [{"pins": ["OUTH", "OUTL"], "min_ohm": 2, "source": "p.10"}]
FET = {"mpn": "FET", "pinout": [
    {"pin": "1", "name": "G", "type": "input"},
    {"pin": "2", "name": "D", "type": "passive"},
    {"pin": "3", "name": "S", "type": "passive"}]}


def _r(ref, a, b, value="3.3"):
    return (ref, "", {"1": a, "2": b}, "R_0402", value)


def _q(ref, gate, lcsc="C2"):
    return (ref, lcsc, {"1": gate, "2": "/SW", "3": "GND"})


def _gate(tmp_path, *parts, floor=FLOOR, fet=FET):
    ext = dict(DRV) if floor is None else {**DRV, "gate_r_min": floor}
    ws = _ws(tmp_path, [
        ("U1", "C1", {"1": "+5V", "2": "GND", "3": "/OH", "4": "/OL"}),
        *parts], {"C1": ext, **({"C2": fet} if fet else {})})
    con = tmp_path / "constraints.json"
    con.write_text(json.dumps({"voltages": [{"net": "+5V", "voltage": 5}]}))
    p = _run(ws, con)
    return ([v for v in p["violations"] if v["kind"] == "gate_r_below_floor"],
            {j["net"]: j for j in p["gate_resistance"]},
            [s for s in p.get("not_judged", []) if "gate resistance" in str(s)])


def test_two_resistors_that_each_pass_fail_together(tmp_path):
    hits, judged, _ = _gate(tmp_path, _r("R1", "/OH", "/G1"), _q("Q1", "/G1"),
                            _r("R2", "/OH", "/G2"), _q("Q2", "/G2"))
    assert [(h["severity"], h["refs"], h["pin"], h["net"]) for h in hits] == \
        [("error", ["U1"], "U1.3", "/OH")]
    assert hits[0]["ohms"] == pytest.approx(1.65)
    assert "R1, R2" in hits[0]["msg"] and "at least 2 ohm" in hits[0]["msg"]
    assert judged["/OH"]["gates"] == ["Q1.1", "Q2.1"]


def test_one_of_them_alone_passes(tmp_path):
    hits, judged, _ = _gate(tmp_path, _r("R1", "/OH", "/G1"), _q("Q1", "/G1"))
    assert not hits and judged["/OH"]["ok"] and judged["/OH"]["ohms"] == 3.3


def test_exactly_the_floor_passes(tmp_path):
    hits, judged, _ = _gate(tmp_path, _r("R1", "/OH", "/G1", "4"),
                            _r("R2", "/OH", "/G1", "4"), _q("Q1", "/G1"))
    assert not hits and judged["/OH"]["ohms"] == 2


def test_resistors_in_a_row_add_and_a_shared_one_counts_once(tmp_path):
    hits, judged, _ = _gate(
        tmp_path, _r("R0", "/OH", "/M", "1"), _r("R1", "/M", "/G1", "3"),
        _r("R2", "/M", "/G2", "3"), _q("Q1", "/G1"), _q("Q2", "/G2"))
    assert not hits and judged["/OH"]["ohms"] == 2.5


def test_a_pull_down_and_an_unfitted_resistor_are_not_paths(tmp_path):
    hits, judged, _ = _gate(
        tmp_path, _r("R1", "/OH", "/G1"), _r("R3", "/OH", "GND", "1"),
        _r("R4", "/OH", "/G1", "DNP"), _q("Q1", "/G1"))
    assert not hits and judged["/OH"]["parts"] == ["R1"]


@pytest.mark.parametrize("optional", [False, True])
def test_a_gate_straight_on_the_output(tmp_path, optional):
    floor = [{**FLOOR[0], "optional": optional}]
    hits, judged, _ = _gate(tmp_path, _q("Q1", "/OH"), floor=floor)
    assert len(hits) == (0 if optional else 1)
    assert judged["/OH"]["ohms"] == 0
    if hits:
        assert "no resistor between" in hits[0]["msg"]


def test_optional_still_holds_a_resistor_that_is_fitted(tmp_path):
    hits, _, _ = _gate(tmp_path, _r("R1", "/OH", "/G1", "1"), _q("Q1", "/G1"),
                       floor=[{**FLOOR[0], "optional": True}])
    assert [h["ohms"] for h in hits] == [1]


@pytest.mark.parametrize("why, parts, kw", [
    ("add `gate_r_min`", [_r("R1", "/OH", "/G1"), _q("Q1", "/G1")],
     {"floor": None}),
    ("no value to read", [_r("R1", "/OH", "/G1", "x"), _q("Q1", "/G1")], {}),
    ("no FET gate found", [_r("R1", "/OH", "/G1")], {}),
    ("Q1 is the gate is not known", [_r("R1", "/OH", "/G1"), _q("Q1", "/G1")],
     {"fet": None}),
    ("the path through D1", [_r("R1", "/OH", "/G1"), _q("Q1", "/G1"),
                             ("D1", "", {"1": "/OH", "2": "/G1"})], {}),
])
def test_what_cannot_be_judged_is_named(tmp_path, why, parts, kw):
    hits, _, skipped = _gate(tmp_path, *parts, **kw)
    assert not hits and any(why in s for s in skipped), skipped


def test_an_empty_list_is_read_as_no_minimum_stated(tmp_path):
    hits, judged, skipped = _gate(tmp_path, _q("Q1", "/OH"), floor=[])
    assert (hits, judged, skipped) == ([], {}, [])


def test_the_schema_takes_the_floor_and_its_number_must_be_quoted():
    row = {"pins": ["OUTH"], "min_ohm": 2}
    jsonschema.validate([row], datasheet_extract.DATASHEET_SCHEMA["properties"]["gate_r_min"])
    good = {**row, "source": 'p.10 "at least a 2-\u03a9 resistor at each OUTH"'}
    bad = {**good, "min_ohm": 3}
    assert datasheet_extract.unquoted_limits({"gate_r_min": [good]}) == ([], [])
    assert len(datasheet_extract.unquoted_limits({"gate_r_min": [bad]})[0]) == 1


# --- item 8 ---------------------------------------------------------------

def _vmin(tmp_path, value, ref="C1", **row):
    ws = _ws(tmp_path, [(ref, "C9", {"1": "+3V3", "2": "GND"}, "C_0603", value)],
             {}, bom=[{"lcsc": "C9", "refdes": [ref], "value": value, **row}])
    p = _run(ws)
    return ([v for v in p["violations"] if v["kind"] == "value_below_minimum"],
            p["value_minimums"],
            [s for s in p.get("not_judged", []) if "value_min" in str(s)])


def test_a_1u_ten_percent_part_is_under_a_1u_minimum(tmp_path):
    hits, judged, _ = _vmin(tmp_path, "1uF", value_min="1uF",
                            attributes=[{"name": "Tolerance",
                                             "value": "±10%"}])
    assert [(h["severity"], h["refs"]) for h in hits] == [("error", ["C1"])]
    assert "900 nF" in hits[0]["msg"] and "1 uF" in hits[0]["msg"]
    assert judged[0]["ok"] is False


def test_a_part_that_clears_it_passes_with_number_or_text(tmp_path):
    for i, need in enumerate(["1uF", 1e-6]):
        hits, judged, _ = _vmin(tmp_path / str(i), "2.2uF", value_min=need,
                                attributes=[{"name": "Tolerance",
                                             "value": "±20%"}])
        assert not hits and judged[0]["ok"]


def test_the_part_number_gives_the_tolerance_only_beside_its_own_value(tmp_path):
    k, _, _ = _vmin(tmp_path / "k", "1uF", value_min=0.85e-6,
                    mpn="CL10B105MO8NNNC")
    assert "part number CL10B105MO8NNNC" in k[0]["msg"]
    assert k[0]["low"] == pytest.approx(0.8e-6)
    other, judged, _ = _vmin(tmp_path / "o", "1uF", value_min=0.85e-6,
                             mpn="CL10B104MO8NNNC")
    assert not other and "assumed" in judged[0]["tolerance_from"]


def test_a_resistor_part_number(tmp_path):
    _, judged, _ = _vmin(tmp_path, "10k", ref="R1", value_min=9000,
                         mpn="RC0603JR-0710KL")
    assert judged[0]["low"] == pytest.approx(9500)


@pytest.mark.parametrize("ref, value, need", [
    ("C1", "seen on site", "1uF"), ("U1", "1uF", "1uF"), ("C1", "1uF", "lots")])
def test_a_minimum_it_cannot_judge_is_named(tmp_path, ref, value, need):
    hits, judged, skipped = _vmin(tmp_path, value, ref=ref, value_min=need)
    assert not hits and not judged and len(skipped) == 1


def test_a_row_without_a_minimum_says_nothing(tmp_path):
    assert _vmin(tmp_path, "1uF") == ([], [], [])


def test_both_kinds_have_a_page_and_a_cluster():
    import cluster_violations as cv
    for kind in ("gate_r_below_floor", "value_below_minimum"):
        assert (ROOT / "reference" / "remediations" / f"{kind}.md").is_file()
        assert kind in Path(cv.__file__).read_text()
    assert cr.gate_r_findings and cr.value_min_findings

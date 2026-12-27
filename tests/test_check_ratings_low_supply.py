"""check_ratings: a supply at its stated lowest against the parts it feeds. A
15 to 20 V input fed a converter that needs 16 V, and at the rail's one stated
figure, 20 V, nothing was said."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_check_ratings import OUTSIDE, _cons, _load, _run, _ws  # noqa: E402


def _low(tmp_path, load, *, at="+15V", more=(), gnd="GND", cons=None, **rail):
    """A 15 to 20 V input on +15V feeding U5 on net `at`."""
    c = _cons(tmp_path, **(cons or {"voltages": [
        {"net": "+15V", "voltage": 20, "min": 15, **rail}]}))
    fps = [("U5", "C7", {"1": at, "2": gnd}), *more]
    return _run(_ws(tmp_path, fps, {"C7": load}), c)


def _lows(p):
    return [(v["severity"], v["pin"], v["net_v"], v["limit_v"])
            for v in p["violations"] if v["kind"] == OUTSIDE
            and v.get("scenario") == "supply at its lowest"]


@pytest.mark.parametrize("load,want", [
    (_load(40.0, "16 to 36"), [("warning", "U5.1", 15, 16)]),
    (_load(40.0, "15 to 36"), []),          # exactly its minimum
    (_load(40.0, "8 to 36"), []),
    (_load(40.0), []),                      # no recommended row
    # a level on an input pin is not a supply it needs
    (_load(40.0, "16 to 36", ptype="input"), []),
], ids=["under", "at", "above", "no-row", "input"])
def test_a_supplys_lowest_volts_are_held_to_what_a_part_needs(tmp_path, load,
                                                              want):
    """A 15 to 20 V input and a converter that needs 16 V: 20 V passes, 15 V
    does not."""
    assert _lows(_low(tmp_path, load)) == want


def test_the_lowest_supply_message_names_both_figures_and_where_from(tmp_path):
    p = _low(tmp_path, _load(40.0, "16 to 36"))
    v, = [v for v in p["violations"] if v.get("scenario")]
    assert v["refs"] == ["U5"] and v["net"] == "+15V"
    assert "15 V" in v["msg"] and "16 V" in v["msg"]
    assert "constraints voltages min" in v["msg"]
    assert p["supply_minimums"] == [
        {"ref": "U5", "pin": "1", "net": "+15V", "supply_v": 15.0,
         "supply_from": "constraints voltages min", "need_v": 16.0,
         "ok": False}]


def test_a_rail_with_no_stated_low_end_is_not_judged_at_one(tmp_path):
    p = _low(tmp_path, _load(40.0, "16 to 36"),
             cons={"voltages": [{"net": "+15V", "voltage": 20}]})
    assert _lows(p) == [] and p["supply_minimums"] == []


def test_a_low_supply_the_stated_volts_already_break_is_told_once(tmp_path):
    p = _low(tmp_path, _load(40.0, "24 to 36"))
    assert [v["pin"] for v in p["violations"] if v["kind"] == OUTSIDE] == \
        ["U5.1"]
    assert _lows(p) == []


@pytest.mark.parametrize("ref,fp", [("FB1", "L_0603"), ("F1", "Fuse_1812")])
def test_the_lowest_supply_reaches_a_part_past_a_bead_or_fuse(tmp_path, ref,
                                                              fp):
    p = _low(tmp_path, _load(40.0, "16 to 36"), at="VIN_F",
             more=[(ref, "C6", {"1": "+15V", "2": "VIN_F"}, fp, "")])
    assert _lows(p) == [("warning", "U5.1", 15, 16)]


def test_a_part_with_a_lifted_ground_is_not_judged_at_the_low_end(tmp_path):
    p = _low(tmp_path, _load(40.0, "16 to 36"), gnd="-12V")
    assert _lows(p) == [] and p["supply_minimums"] == []


def test_a_rail_budget_sources_lowest_output_is_a_low_end_too(tmp_path):
    p = _low(tmp_path, _load(40.0, "16 to 36"),
             more=[("J1", "C8", {"1": "+15V", "2": "GND"})],
             cons={"voltages": [{"net": "+15V", "voltage": 20}],
                   "rail_budget": {"sources": {
                       "J1": {"vout_min_v": 15, "pins": "1"}}}})
    assert _lows(p) == [("warning", "U5.1", 15, 16)]


def test_a_rail_too_high_at_its_stated_volts_can_still_run_too_low(tmp_path):
    p = _low(tmp_path, _load(40.0, "16 to 18"))
    assert _lows(p) == [("warning", "U5.1", 15, 16)]
    assert len([v for v in p["violations"] if v["kind"] == OUTSIDE]) == 2

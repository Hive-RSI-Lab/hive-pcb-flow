"""check_ratings: a plus 12 V converter wired to make minus 12 V. Its ground
pin is on -12V and its output pin on GND, as its datasheet draws it, and the
check said its output "sits on GND = 0 V, which it can't make"."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_check_ratings import (AMS5, OUTSIDE, _cons, _errors,  # noqa: E402
                                _out_errs, _reg_ws, _run, _ws)

VIN = "+15V"
NAMES = {"1": "VIN", "2": "GND", "3": "VOUT"}


def _converter(out=12.0):
    return {"mpn": "P78E12-1000", "description": "switching regulator",
            "output_voltage": out, "pinout": [
                {"pin": "1", "name": "Vin", "type": "power_in"},
                {"pin": "2", "name": "GND", "type": "ground"},
                {"pin": "3", "name": "Vo", "type": "power_out"}],
            "abs_max": [
                {"param": "Input voltage Vin", "value": 40, "unit": "V"},
                {"param": "Recommended input voltage Vin",
                 "value": "16 to 36", "unit": "V"}]}


def _board(tmp_path, gnd, out, vin=VIN, volts=(), made=12.0):
    cons = _cons(tmp_path, voltages=[{"net": VIN, "voltage": 20, "min": 15},
                                     *volts])
    ws = _ws(tmp_path, [("U3", "C9", {"1": vin, "2": gnd, "3": out})],
             {"C9": _converter(made)})
    return _run(ws, cons)


@pytest.mark.parametrize("gnd,out,errs", [
    ("-12V", "GND", 0),       # its datasheet's hookup for -12 V
    ("GND", "+12V", 0),
    ("-5V", "GND", 1),        # 5 V between its pins: a 12 V part can't
    ("GND", "GND", 1),        # output shorted to its own ground
    ("-12V", "-12V", 1),
    ("-12V", "+12V", 1),      # 24 V between its pins
    ("GND", "-12V", 1),       # the two pins swapped
    ("VNEG", "GND", 1),       # nothing says what its ground pin sits at
], ids=["minus-12", "plus-12", "wrong-rail", "both-ground", "both-minus",
        "across-both", "swapped", "unstated"])
def test_a_positive_converter_is_judged_between_its_own_two_pins(
        tmp_path, gnd, out, errs):
    assert len(_out_errs(_board(tmp_path, gnd, out))) == errs


def test_the_message_names_both_pins_and_the_volts_between(tmp_path):
    v, = _out_errs(_board(tmp_path, "-5V", "GND"))
    assert (v["refs"], v["net"], v["pin"], v["net_v"]) == \
        (["U3"], "GND", "U3.3", 0)
    assert "5 V above its ground pin on -5V" in v["msg"]


def test_an_unstated_ground_rail_is_named_as_what_to_state(tmp_path):
    v, = _out_errs(_board(tmp_path, "VNEG", "GND"))
    assert "VNEG" in v["msg"] and "constraints voltages" in v["msg"]
    (tmp_path / "b").mkdir()
    p = _board(tmp_path / "b", "VNEG", "GND",
               volts=[{"net": "VNEG", "voltage": -12}])
    assert _out_errs(p) == []


@pytest.mark.parametrize("vin_v,errs", [(27, 0), (29, 1)])
def test_its_input_is_judged_to_its_ground_pin(tmp_path, vin_v, errs):
    """40 V at most between Vin and GND: 27 V over -12V is 39 V."""
    p = _board(tmp_path, "-12V", "GND", vin="VX",
               volts=[{"net": "VX", "voltage": vin_v}])
    assert len(_errors(p)) == errs


@pytest.mark.parametrize("gnd,out,made,supply,ok", [
    ("-12V", "GND", 12.0, 27, True),     # 15 V over -12V
    ("GND", "+12V", 12.0, 15, False),
], ids=["minus-12", "plus-12"])
def test_the_lowest_supply_is_judged_to_its_ground_pin(tmp_path, gnd, out,
                                                       made, supply, ok):
    p = _board(tmp_path, gnd, out, made=made)
    row, = p["supply_minimums"]
    assert (row["ref"], row["supply_v"], row["ok"]) == ("U3", supply, ok)
    lows = [v for v in p["violations"] if v["kind"] == OUTSIDE
            and v.get("scenario")]
    assert bool(lows) is not ok


def test_a_low_supply_over_a_negative_ground_still_warns(tmp_path):
    """5 V over -5V is 10 V, under the 16 V it needs."""
    p = _board(tmp_path, "-5V", "GND", made=5.0, vin="VX",
               volts=[{"net": "VX", "voltage": 15, "min": 5}])
    v, = [v for v in p["violations"] if v.get("scenario")]
    assert v["net_v"] == 5 and v["limit_v"] == 16
    assert "10 V over its ground pin on -5V" in v["msg"]


@pytest.mark.parametrize("gnd,out,vin,kinds", [
    ("-5V", "GND", "+12V", ["rating_over_voltage"]),   # 17 V in, rated 15 V
    ("-5V", "GND", "+9V", []),
    ("-3V3", "GND", "+9V", ["rating_regulator_output"]),
], ids=["input-over", "right", "wrong-rail"])
def test_a_part_with_no_extraction_is_judged_the_same_way(tmp_path, gnd, out,
                                                          vin, kinds):
    ws = _reg_ws(tmp_path, {"Voltage - Supply": "15V"},
                 {"1": vin, "2": gnd, "3": out}, NAMES, mpn="AMS1117-5.0")
    assert [e["kind"] for e in _errors(_run(ws))] == kinds


@pytest.mark.parametrize("gnd,errs", [("-10V", 0), ("-12V", 1)])
def test_an_output_between_two_negative_rails(tmp_path, gnd, errs):
    """A 5 V part on -5V: right over -10V, 7 V over -12V."""
    ws = _ws(tmp_path, [("U4", "C9", {"1": gnd, "2": "-5V", "3": "+3V3"})],
             {"C9": AMS5})
    assert len(_out_errs(_run(ws))) == errs

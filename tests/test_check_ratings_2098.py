"""#2098: an LDO holding more capacitance after it than before it can be
back-fed from its own output."""
import pytest

from test_check_ratings import _run, _ws

pytestmark = pytest.mark.smoke


def _ldo(vout_max="IN+0.3"):
    return {"mpn": "TEST-LDO", "description": "3.3V LDO regulator",
            "pinout": [{"pin": "1", "name": "IN", "type": "power_in"},
                       {"pin": "2", "name": "GND", "type": "ground"},
                       {"pin": "3", "name": "OUT", "type": "power_out"}],
            "pin_ratings": [] if vout_max is None else [
                {"pins": ["OUT"], "kind": "voltage", "level": "abs_max",
                 "min": -0.3, "max": vout_max, "source": "datasheet p.4"}]}


def _board(tmp_path, ext, cin="1u", cout="100u", diode=None):
    fps = [("U1", "C1", {"1": "+5V", "2": "GND", "3": "+3V3"}, "x", "LDO"),
           ("C1", "C2", {"1": "+5V", "2": "GND"}, "x", cin),
           ("C2", "C3", {"1": "+3V3", "2": "GND"}, "x", cout)]
    if diode:  # (cathode net, anode net); KiCad's pad 1 is the cathode
        fps.append(("D1", "C4", {"1": diode[0], "2": diode[1]}, "x", "SS14"))
    p = _run(_ws(tmp_path, fps, {"C1": ext}))
    return ([v for v in p["violations"] if v["kind"] == "ldo_reverse_path"],
            str(p))


def test_big_output_cap_and_no_diode_warns(tmp_path):
    [v], _ = _board(tmp_path, _ldo())
    assert v["severity"] == "warning" and "VIN+0.3" in v["msg"]


def test_schottky_from_out_to_in_is_silent(tmp_path):
    assert _board(tmp_path, _ldo(), diode=("+5V", "+3V3"))[0] == []


def test_diode_the_wrong_way_round_still_warns(tmp_path):
    assert len(_board(tmp_path, _ldo(), diode=("+3V3", "+5V"))[0]) == 1


def test_ordinary_capacitors_are_silent(tmp_path):
    assert _board(tmp_path, _ldo(), cout="10u")[0] == []


def test_output_limit_that_does_not_follow_vin_is_silent(tmp_path):
    assert _board(tmp_path, _ldo(6))[0] == []


def test_no_rating_row_is_not_judged(tmp_path):
    found, payload = _board(tmp_path, _ldo(None))
    assert found == [] and "was not judged" in payload


def test_unrecognised_pin_names_are_not_judged(tmp_path):
    ext = _ldo()
    ext["pinout"][0]["name"], ext["pinout"][2]["name"] = "INPUT", "OUTPUT"
    found, payload = _board(tmp_path, ext)
    assert found == [] and "input or output pin not recognised" in payload

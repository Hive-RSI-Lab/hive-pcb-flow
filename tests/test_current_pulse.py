"""check_current on a rail whose current comes in pulses (#2093).

The board of the issue: a strobe light whose LED bank draws at most 17 A for
up to 25 ms, and whose charger holds the whole cycle's rms to 5.3 A. As a
steady 17 A the check asks for 6 mm of 2 oz copper, so its 2.2 mm necks could
only pass on a waiver.
"""
import copy
import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import check_current as cc  # noqa: E402
import constraints_lint  # noqa: E402
import geom  # noqa: E402
import rules_gen  # noqa: E402
from checklib import CheckError  # noqa: E402

PULSE = {"peak_a": 17, "width_s": 0.025, "rms_a": 5.3,
         "source": "charger current limit, LED driver ds"}
ENTRY = {"net": "LEDBUS", "current_a": 17, "dt_c": 20, "pulse": PULSE}
TRACK = """  (segment (start 3 5) (end 17 5) (width 2.2) (layer "F.Cu")
    (net "LEDBUS"))
"""


def _entry(pulse=None, **over):
    e = copy.deepcopy(ENTRY)
    e["pulse"].update(pulse or {})
    e.update(over)
    return e


def _board(tmp_path_factory, name, body, oz=2):
    text = f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 20 10) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body})
"""
    p = tmp_path_factory.mktemp(name) / f"{name}.kicad_pcb"
    p.write_text(text, encoding="utf-8")
    bg = geom.load_board(p)
    for layer in bg.stackup.copper_thickness:
        bg.stackup.copper_thickness[layer] = 0.035 * oz
    return bg


@pytest.fixture(scope="module")
def strobe(tmp_path_factory):
    return _board(tmp_path_factory, "strobe", TRACK)


def _errors(vs, kind):
    return [v for v in vs if v["kind"] == kind and v["severity"] == "error"]


def _thin(bg, entry):
    return _errors(cc.check_net(bg, entry)[0], "undersized_track")


def test_the_pulse_figure_matches_a_hand_calculation():
    # 17 A for 25 ms, 20 K: A = 17 * sqrt(2e-8 * 0.025 / (3.45e6 * 20)) m2
    assert cc.pulse_section_mm2(17, 0.025, 20) == pytest.approx(
        17e6 * math.sqrt(2e-8 * 0.025 / (3.45e6 * 20)))
    assert cc.pulse_section_mm2(17, 0.025, 20) == pytest.approx(0.0458,
                                                                abs=2e-4)
    # the steady current it turns into asks for that same section
    amps = cc.pulse_steady_amps(PULSE, 20)
    assert cc.required_width_mm(amps, 20, 0.07) * 0.07 == pytest.approx(
        0.0458, abs=5e-4)


def test_a_neck_that_carries_the_real_pulse_passes(strobe):
    assert _thin(strobe, _entry()) == []
    vs, facts = cc.check_net(strobe, _entry())
    assert facts["current_a"] == 17
    assert facts["pulse"]["reading"] == "rms"
    assert facts["pulse"]["judged_a"] == 5.3


def test_without_a_pulse_the_peak_is_steady(strobe):
    e = _entry()
    del e["pulse"]
    [v] = _thin(strobe, e)
    assert "pulsed current" not in v["msg"]


def test_a_long_pulse_fails_on_the_pulse(strobe):
    [v] = _thin(strobe, _entry({"width_s": 2}))
    assert v["pulse_reading"] == "pulse"
    assert "fails on the pulse reading (17 A for 2 s" in v["msg"]


def test_a_high_rms_fails_on_the_rms(strobe):
    [v] = _thin(strobe, _entry({"rms_a": 15}))
    assert v["pulse_reading"] == "rms"
    assert "fails on the rms reading" in v["msg"] and "rms 15 A" in v["msg"]


def test_a_very_long_pulse_asks_no_more_than_a_steady_peak():
    assert cc.pulse_steady_amps(dict(PULSE, width_s=1e6), 20) == 17
    assert cc.judged_amps(_entry({"width_s": 1e6}), 20) == 17


def test_a_pour_neck_is_judged_the_same_way(tmp_path_factory):
    body = """  (zone (net "LEDBUS") (layer "F.Cu")
    (polygon (pts (xy 1 1) (xy 19 1) (xy 19 9) (xy 1 9)))
    (filled_polygon (layer "F.Cu")
      (pts (xy 1 1) (xy 9 1) (xy 9 3.9) (xy 11 3.9) (xy 11 1) (xy 19 1)
        (xy 19 9) (xy 11 9) (xy 11 6.1) (xy 9 6.1) (xy 9 9) (xy 1 9))))
  (via (at 4 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "LEDBUS"))
  (via (at 16 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "LEDBUS"))
"""
    bg = _board(tmp_path_factory, "neck", body)

    def necks(entry):
        return [v for v in cc.check_net(bg, entry)[0]
                if v["kind"] == "pour_neckdown"]
    assert necks(_entry()) == []
    [v] = necks(_entry({"width_s": 2}))
    assert v["pulse_reading"] == "pulse"
    assert v["neck_mm"] == pytest.approx(2.2, abs=0.2)


VIAS = "".join(
    f'  (via (at {x} 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu")'
    f' (net "LEDBUS"))\n' for x in (9.4, 10, 10.6)) + """
  (segment (start 3 5) (end 10 5) (width 3) (layer "F.Cu") (net "LEDBUS"))
  (segment (start 10 5) (end 17 5) (width 3) (layer "B.Cu") (net "LEDBUS"))
"""


def _via_need(bg, entry):
    vs = [v for v in cc.check_net(bg, entry, plating_mm=0.02)[0]
          if v["kind"] == "insufficient_transition_vias"]
    return vs[0] if vs else None


def test_vias_are_held_to_both_readings(tmp_path_factory):
    bg = _board(tmp_path_factory, "vias", VIAS)
    # steady: 5.3 A at the default 0.5 A per via needs 11, not 34
    v = _via_need(bg, _entry())
    assert v["required"] == 11 and v["pulse_reading"] == "rms"
    # one 17 A pulse in three 0.3 mm barrels of 0.0188 mm2 each: 25 ms needs
    # 0.0458 mm2 (three), 100 ms twice that (five)
    low = {"rms_a": 0.4}
    assert _via_need(bg, _entry(low, via_amps=9)) is None
    v = _via_need(bg, _entry(dict(low, width_s=0.1), via_amps=9))
    assert v["required"] == 5 and v["pulse_reading"] == "pulse"
    assert "limit for one pulse" in v["msg"]


def test_an_override_has_its_own_pulse(strobe):
    there = {"near": [10, 5], "radius_mm": 3}
    row = dict(there, current_a=17, pulse=dict(PULSE, width_s=2))
    [v] = _thin(strobe, _entry(overrides=[row]))
    assert "17 A for 2 s" in v["msg"]
    # an override without one states a steady current, as it always did
    [v] = _thin(strobe, _entry(overrides=[dict(there, current_a=17)]))
    assert "pulsed current" not in v["msg"]
    assert _thin(strobe, _entry(overrides=[dict(there, current_a=2)])) == []


@pytest.mark.parametrize("change, says", [
    ({"source": " "}, "no source"),
    ({"rms_a": 18}, "above its peak_a"),
    ({"peak_a": 12}, "must equal its current_a"),
    ({"width_s": 0}, "must be above 0"),
    ({"width_s": None}, "width_s"),
])
def test_a_pulse_that_cannot_be_judged_is_refused(strobe, change, says):
    with pytest.raises(CheckError, match=says):
        cc.check_net(strobe, _entry(change))
    row = {"near": [10, 5], "current_a": 17, "pulse": dict(PULSE, **change)}
    with pytest.raises(CheckError, match=r"overrides\[0\]\.pulse"):
        cc.check_net(strobe, _entry(overrides=[row]))


def test_the_return_net_takes_the_rail_that_heats_it_most(tmp_path_factory):
    bg = _board(tmp_path_factory, "ret", TRACK + """
  (zone (net "GND") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10))))
""")
    got = cc.derived_return_entry([_entry()], bg)
    assert got["net"] == "GND" and got["pulse"] == PULSE
    steady = {"net": "+12V", "current_a": 8, "dt_c": 20}
    got = cc.derived_return_entry([_entry(), steady], bg)
    assert got["current_a"] == 8 and "pulse" not in got


def test_the_drc_width_is_the_width_the_check_asks():
    [rule], [fact] = rules_gen.power_rules({"power": [_entry()]}, 0.07)
    want = cc.required_width_mm(5.3, 20, 0.07)
    assert fact["min_width_mm"] == pytest.approx(want, abs=1e-3) and want < 2.2
    assert fact["current_a"] == 17 and fact["pulse_judged_a"] == 5.3
    with pytest.raises(CheckError, match="no source"):
        rules_gen.power_rules({"power": [_entry({"source": ""})]}, 0.07)


def _lint(tmp_path, entry):
    p = tmp_path / "constraints.json"
    p.write_text(json.dumps({"power": [entry]}), encoding="utf-8")
    return [(v["severity"], v["json_path"], v["msg"])
            for v in constraints_lint.lint_file(p)[0]
            if "pulse" in v["msg"]]


def test_the_lint_takes_a_good_pulse_and_names_a_bad_one(tmp_path):
    assert _lint(tmp_path, _entry()) == []
    for change, where in (({"source": ""}, "source"), ({"rms_a": 18}, "rms_a"),
                          ({"peak_a": 12}, "peak_a"), ({"width_s": 0},
                                                       "width_s")):
        [(sev, path, _)] = _lint(tmp_path, _entry(change))
        assert sev == "error" and path == f"$.power[0].pulse.{where}"
        row = {"near": [1, 1], "current_a": 17, "pulse": dict(PULSE, **change)}
        [(sev, path, _)] = _lint(tmp_path, _entry(overrides=[row]))
        assert path == f"$.power[0].overrides[0].pulse.{where}"
    e = _entry()
    del e["pulse"]["rms_a"]
    assert [x[0] for x in _lint(tmp_path, e)] == ["error"]

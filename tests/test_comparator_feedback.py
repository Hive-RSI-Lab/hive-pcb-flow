"""netlist_audit rule 66b (#1595, item 3): a comparator whose feedback
resistor sits on its sensor, or moves the wrong input. The planted fault, the
same circuit put right, a few levels worked out by hand, and the wirings that
look like the fault and aren't."""
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for d in ("scripts", "scripts/lib", "tests", "tests/golden/mutations"):
    sys.path.insert(0, str(ROOT / d))

import adc_range  # noqa: E402
import comparator_feedback as cf  # noqa: E402
import netlist_audit as na  # noqa: E402
from test_part_wiring import join, two  # noqa: E402
from test_signal_pins import audit  # noqa: E402

KIND = "comparator_feedback_on_sensor"


def comparator(ref="U1", plus="/P", minus="/M", out="/OUT", name=("+", "-")):
    return {plus: [(ref, "1", "input", name[0])],
            minus: [(ref, "3", "input", name[1])],
            out: [(ref, "4", "open_collector", "OUT")],
            "+3V3": [(ref, "5", "power_in", "V+")],
            "GND": [(ref, "2", "power_in", "V-")]}


# a thermistor on the bottom, a fixed reference, the output pulled up by 10k
VALUES = {"U1": "LMV331", "RT1": "10k B3950 NTC", "R1": "10k", "R2": "10k",
          "R3": "10k", "R4": "10k", "R5": "100k", "R6": "10k"}


def sensed(sensor, ref, **kw):
    """SENSOR and REF: the nets the thermistor and the divider sit on."""
    return join(comparator(**kw), two("R1", "+3V3", sensor),
                two("RT1", sensor, "GND"), two("R2", "+3V3", ref),
                two("R3", ref, "GND"), two("R4", "+3V3", "/OUT"))


def run(tmp_path, nets, values=None, cons=None):
    hits, facts = audit(tmp_path, nets, {**VALUES, **(values or {})}, KIND,
                        cons)
    said = [m for m in facts.get("not_judged", []) if KIND in m]
    return hits, facts["comparator_feedbacks_checked"], said


def test_the_planted_fault_is_caught_and_its_twin_is_judged_quiet(tmp_path):
    mod = importlib.import_module("comparator_feedback_on_sensor")
    for fault in (True, False):
        f = tmp_path / f"{fault}.net"
        f.write_text(mod.netlist(fault), encoding="utf-8")
        viol, facts = na.audit(na.parse_netlist(f), {}, None)[:2]
        hits = [v for v in viol if v["kind"] == KIND]
        assert [(v["severity"], v["case"], "U91" in v["refs"])
                for v in hits] == [("error", "sensor", True)] * int(fault)
        assert facts["comparator_feedbacks_checked"] == 1


def test_a_divider_and_a_loaded_divider_by_hand():
    got = cf.solve([("V", "a", 1e4), ("a", "0", 1e4), ("a", "b", 1e4),
                    ("b", "0", 1e4), ("x", "y", 1.0)], {"V": 3.0, "0": 0.0})
    # 10k over 10k || 20k: 3 V x 6667 / 16667 = 1.2 V, then halved
    assert got["a"] == pytest.approx(1.2) and got["b"] == pytest.approx(0.6)
    assert "x" not in got


def test_the_step_and_both_trip_points_by_hand(tmp_path):
    nets = join(sensed("/P", "/M"), two("R5", "/OUT", "/P"))
    hits, checked, _ = run(tmp_path, nets)
    assert checked == 1 and [h["case"] for h in hits] == ["sensor"]
    # the reference is 1.65 V. Output low: R5 is 100k to ground beside the
    # thermistor, so it trips at 10k || 100k -> RT = 11.11k (22.6 C).
    # Output high: R4 + R5 is 110k beside R1, so at 9.167k (27.0 C).
    # Step there: 1/R5 over 1/R1 + 1/R5 + 1/RT = 4.57%
    msg = hits[0]["msg"]
    assert "27.0 C with the output high and 22.6 C" in msg
    assert "steps by 4.6%" in msg and "has the thermistor RT1" in msg


def test_a_resistor_between_the_sensor_and_the_input_cures_it(tmp_path):
    nets = join(sensed("/NTC", "/M"), two("R6", "/NTC", "/P"),
                two("R5", "/OUT", "/P"))
    assert run(tmp_path, nets, {"R5": "1M"}) == ([], 1, [])


def test_feedback_that_moves_minus_more_is_backwards(tmp_path):
    nets = join(sensed("/M", "/P"), two("R5", "/OUT", "/M"))
    hits, checked, _ = run(tmp_path, nets)
    # one error for the resistor, not a second for the sensor it sits on
    assert checked == 1 and [h["case"] for h in hits] == ["inverted"]
    assert "(4.6% of its swing)" in hits[0]["msg"] or \
        "(4.5% of its swing)" in hits[0]["msg"]
    # the same resistor with a stronger one on + is ordinary hysteresis
    both = join(nets, two("R7", "/OUT", "/P"))
    cases = [h["case"] for h in run(tmp_path, both, {"R7": "20k"})[0]]
    assert "inverted" not in cases


def test_feedback_on_the_reference_is_the_normal_circuit(tmp_path):
    nets = join(sensed("/M", "/P"), two("R5", "/OUT", "/P"))
    assert run(tmp_path, nets) == ([], 1, [])


def test_an_rc_oscillator_is_meant_to_be_backwards(tmp_path):
    nets = join(comparator(), two("R4", "+3V3", "/OUT"),
                two("R2", "+3V3", "/P"), two("R3", "/P", "GND"),
                two("R5", "/OUT", "/P"), two("R6", "/OUT", "/M"),
                two("C1", "/M", "GND"))
    hits, checked, _ = run(tmp_path, nets, {"C1": "10nF"})
    assert not hits and checked == 1


def test_an_adc_reading_the_input_is_a_sensor_too(tmp_path):
    adc = {"/P": [("U2", "1", "input", "AIN0")],
           "+3V3": [("U2", "2", "power_in", "VDD")],
           "GND": [("U2", "3", "power_in", "GND")]}
    values = {"RT1": "10k", "U2": "ADS1115"}
    base = join(sensed("/P", "/M"), two("R5", "/OUT", "/P"))
    nets = {n: [(("R8" if r == "RT1" else r), *x) for r, *x in ms]
            for n, ms in base.items()}
    values["R8"] = "10k"
    assert run(tmp_path, nets, values)[0] == []
    hits, _, _ = run(tmp_path, join(nets, adc), values)
    assert [h["case"] for h in hits] == ["sensor"]
    assert "is read by U2 pin 1" in hits[0]["msg"]


def test_an_adc_that_reads_the_output_is_not_a_sensor(tmp_path):
    """The feedback passes a net that only copies the output."""
    nets = join(sensed("/M", "/P"), two("R7", "/OUT", "/COPY"),
                two("R5", "/COPY", "/P"),
                {"/COPY": [("U2", "1", "input", "AIN0")]})
    assert run(tmp_path, nets, {"R7": "1k", "U2": "ADS1115"}) == ([], 1, [])


@pytest.mark.parametrize("value", ["TBD", "sel."])
def test_an_unread_value_is_said(tmp_path, value):
    nets = join(sensed("/P", "/M"), two("R5", "/OUT", "/P"))
    hits, checked, said = run(tmp_path, nets, {"R2": value})
    assert not hits and not checked
    assert len(said) == 1 and "U1.4" in said[0]


def test_minus_signs_and_part_numbers_as_the_symbols_write_them(tmp_path):
    """Some boards' symbols use U+2212 for the - input, and a thermistor's
    value often opens with its part number."""
    nets = join(sensed("/P", "/M", name=("+", "\u2212")),
                two("R5", "/OUT", "/P"))
    hits, checked, said = run(tmp_path, nets,
                              {"RT1": "NCP18XH103F03RB 10k B3380"})
    assert checked == 1 and not said and len(hits) == 1


def test_a_stated_voltage_on_the_output_does_not_hide_it(tmp_path):
    nets = join(sensed("/P", "/M"), two("R5", "/OUT", "/P"))
    cons = {"voltages": [{"net": "/OUT", "voltage": 3.3}]}
    assert run(tmp_path, nets, cons=cons)[1] == 1


@pytest.mark.parametrize("value, is_one", [
    ("10k NTC B3950", True), ("10k (NTC 3950)", True), ("10k (NTC)", True),
    ("10k (NTC, B=3950K 1%)", True), ("10k NTC (board)", True),
    ("22k 1% (NTC top)", False), ("100k (NTC_E read)", False),
    ("10k (board NTC bias)", False), ("10k (" + "1" * 60 + "x)", False)])
def test_a_note_about_a_thermistor_does_not_make_one(value, is_one):
    ntc = adc_range.readers({}, {"R1": {"value": value}}, {}, None)[1]
    assert ntc("R1") is is_one


def test_the_thermistor_is_the_one_at_this_comparator(tmp_path):
    """Two sensors that share an open-collector output: each comparator's
    trip point comes from its own thermistor."""
    nets = join(sensed("/P", "/M"), two("R5", "/OUT", "/P"),
                comparator("U2", "/P2", "/M", "/OUT"),
                two("R9", "+3V3", "/P2"), two("RT2", "/P2", "GND"),
                two("R10", "/OUT", "/P2"))
    hits, checked, _ = run(tmp_path, nets, {
        "U2": "LMV331", "RT2": "47k B4050 NTC", "R9": "47k", "R10": "100k"})
    assert checked == 2
    assert {("U1" in h["refs"], "RT1" in h["msg"], "RT2" in h["msg"])
            for h in hits} == {(True, True, False), (False, False, True)}


@pytest.mark.parametrize("kind", ["output", "open_collector"])
def test_an_output_pin_with_no_name_is_found(tmp_path, kind):
    """A symbol may leave the output's name empty, open collector or not."""
    nets = join(sensed("/P", "/M"), two("R5", "/OUT", "/P"))
    nets["/OUT"] = [("U1", "4", kind, "") if m[0] == "U1" else m
                    for m in nets["/OUT"]]
    hits, checked, _ = run(tmp_path, nets)
    assert checked == 1 and len(hits) == 1

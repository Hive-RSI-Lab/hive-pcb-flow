"""netlist_audit rules 65 and 66 (#1639): an RC filter that cuts into the
signal constraints `analog` states, and a divider or thermistor that doesn't
fit the ADC pin reading it. Each has its planted fault, the same circuit put
right, and the wirings that look like the fault and aren't."""
import importlib
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for d in ("scripts", "scripts/lib", "tests", "tests/golden/mutations"):
    sys.path.insert(0, str(ROOT / d))

import adc_range  # noqa: E402
import env  # noqa: E402
import netlist_audit as na  # noqa: E402
from test_part_wiring import join, two  # noqa: E402
from test_signal_pins import audit  # noqa: E402


@pytest.mark.parametrize("script, kind, fact, stock", [
    ("rc_corner_low", "rc_corner_vs_band", "rc_corners_checked", False),
    ("adc_divider_over", "adc_divider_range", "adc_dividers_checked", True),
])
def test_the_planted_fault_is_caught_and_its_twin_is_judged_quiet(
        script, kind, fact, stock, tmp_path):
    if stock and env.kicad_symbol_dir() is None:
        pytest.skip("KiCad's stock symbols not installed")
    mod, facts = importlib.import_module(script), {}
    for fault in (True, False):
        f = tmp_path / f"{fault}.net"
        f.write_text(mod.netlist(fault), encoding="utf-8")
        viol, facts[fault] = na.audit(
            na.parse_netlist(f), {"analog": getattr(mod, "ANALOG", [])},
            None)[:2]
        hits = [v for v in viol if v["kind"] == kind]
        assert [(v["severity"], "U91" in v["refs"]) for v in hits] == [
            ("warning", True)] * int(fault)
    assert facts[True][fact] == facts[False][fact] == 1


# -------------------------------------------------------- 65: RC corners

AMP = {"/SIG": [("U2", "1", "output", "OUT")],
       "/ADC": [("U1", "8", "input", "AIN0")]}
RC = join(AMP, two("R1", "/SIG", "/ADC"), two("C1", "/ADC", "GND"))


def rc(tmp_path, band, nets=RC, values=None, net="/SIG"):
    hits, facts = audit(
        tmp_path, nets, {"U1": "ADS1115", "U2": "OPA333", "R1": "1k",
                         "C1": "10nF", **(values or {})},
        "rc_corner_vs_band", {"analog": [{"net": net, "band_hz": band}]})
    said = [m for m in facts.get("not_judged", []) if "rc_corner" in m]
    return hits, facts["rc_corners_checked"], said


@pytest.mark.parametrize("net", ["/SIG", "/ADC"])
def test_the_corner_is_the_same_from_either_side_of_the_resistor(
        tmp_path, net):
    hits, checked, _ = rc(tmp_path, 10e3, net=net)
    assert checked == 1 and len(hits) == 1
    assert hits[0]["corner_hz"] == pytest.approx(
        1 / (2 * math.pi * 1e3 * 10e-9), rel=1e-3)
    assert "C1 at 5.31 nF or less" in hits[0]["msg"]


def test_three_times_the_band_is_enough(tmp_path):
    corner = 1 / (2 * math.pi * 1e3 * 10e-9)
    assert not rc(tmp_path, corner / 3.02)[0]
    assert rc(tmp_path, corner / 2.95)[0]


def test_a_divider_counts_both_resistors_in_parallel(tmp_path):
    nets = join(RC, two("R2", "/ADC", "GND"))
    hits, _, _ = rc(tmp_path, 20e3, nets, {"R2": "1k"})
    assert hits[0]["corner_hz"] == pytest.approx(31831, rel=2e-3)


def test_two_stages_are_solved_together(tmp_path):
    nets = join({"/SIG": AMP["/SIG"], "/ADC": AMP["/ADC"]},
                two("R1", "/SIG", "/MID"), two("C1", "/MID", "GND"),
                two("R2", "/MID", "/ADC"), two("C2", "/ADC", "GND"))
    hits, _, _ = rc(tmp_path, 10e3, nets, {"R2": "1k", "C2": "10nF"})
    # two equal loaded stages: 0.3742 / (2 pi R C)
    assert hits[0]["corner_hz"] == pytest.approx(0.3742 * 15915.5, rel=2e-3)


def test_a_coupling_capacitor_is_not_a_low_pass(tmp_path):
    nets = join(AMP, two("C1", "/SIG", "/ADC"), two("R1", "/ADC", "GND"))
    hits, checked, _ = rc(tmp_path, 10e3, nets, {"C1": "1uF", "R1": "100k"})
    assert not hits and checked == 1


@pytest.mark.parametrize("nets, values, net, why", [
    (join(AMP, two("C1", "/ADC", "GND")), {}, "/ADC", "no resistor is before"),
    ({"/SIG": AMP["/SIG"], "/X": [("R1", "1", "passive", "")]}, {}, "/SIG",
     "reaches no IC input"),
    (RC, {"C1": "TBD"}, "/SIG", "can't read the value of C1"),
    (RC, {}, "GND", "a supply or ground"),
])
def test_what_cannot_be_judged_is_said(tmp_path, nets, values, net, why):
    hits, checked, said = rc(tmp_path, 10e3, nets, values, net)
    assert not hits and not checked and len(said) == 1 and why in said[0]


def test_a_misspelled_net_is_an_error(tmp_path):
    hits, _ = audit(tmp_path, RC, {"U1": "ADS1115"}, "missing_net",
                    {"analog": [{"net": "SIG", "band_hz": 1e3}]})
    assert [(h["severity"], h["net"]) for h in hits] == [("error", "SIG")]


def test_an_op_amps_own_feedback_input_is_not_the_reader(tmp_path):
    nets = join(RC, two("R3", "/SIG", "/FB"),
                {"/FB": [("U2", "2", "input", "-")]}, two("C3", "/FB", "GND"))
    hits, checked, _ = rc(tmp_path, 100, nets, {"R3": "1M", "C3": "1uF"})
    assert not hits and checked == 1


# --------------------------------------------------------- 66: ADC dividers

def mcu(func="GPIO4/ADC1_CH3"):
    return {"/VSENSE": [("U1", "4", "bidirectional", func)],
            "+3V3": [("U1", "2", "power_in", "3V3")],
            "GND": [("U1", "1", "power_in", "GND")],
            **{f"/IO{n}": [("U1", str(n), "bidirectional", f"GPIO{n}")]
               for n in range(5, 10)}}


def adc(tmp_path, values, top="+12V", nets=None, cons=None, low="R2",
        func="GPIO4/ADC1_CH3"):
    nets = nets or join(mcu(func), two("R1", top, "/VSENSE"),
                        two(low, "/VSENSE", "GND"))
    hits, facts = audit(tmp_path, nets, {"U1": "ESP32-S3", **values},
                        "adc_divider_range", cons)
    return hits, facts["adc_dividers_checked"]


def test_the_highest_input_sets_the_verdict(tmp_path):
    values = {"R1": "30k", "R2": "10k"}
    assert adc(tmp_path, values) == ([], 1)          # 12 V / 4 = 3 V
    hits, _ = adc(tmp_path, values, cons={
        "voltages": [{"net": "+12V", "voltage": 12, "max": 16}]})
    assert hits[0]["case"] == "over" and "4.00 V" in hits[0]["msg"]
    assert "everything above 13.2 V" in hits[0]["msg"]


def test_a_reading_under_a_fifth_of_full_scale_is_said(tmp_path):
    hits, _ = adc(tmp_path, {"R1": "240k", "R2": "10k"})
    assert [h["case"] for h in hits] == ["small"]
    assert "0.48 V" in hits[0]["msg"] and "15%" in hits[0]["msg"]


def test_a_halved_cell_is_an_ordinary_design(tmp_path):
    cons = {"voltages": [{"net": "VBAT", "voltage": 3.7, "min": 3.0,
                          "max": 4.2}]}
    assert adc(tmp_path, {"R1": "1M", "R2": "1M"}, "VBAT",
               cons=cons) == ([], 1)


def test_a_chain_and_a_series_resistor_are_followed(tmp_path):
    nets = join({k: v for k, v in mcu().items() if k != "/VSENSE"},
                {"/PIN": mcu()["/VSENSE"]}, two("R1", "+48V", "/A"),
                two("R3", "/A", "/VSENSE"), two("R2", "/VSENSE", "GND"),
                two("R4", "/VSENSE", "/PIN"), two("C1", "/PIN", "GND"))
    hits, checked = adc(tmp_path, {"R1": "47k", "R3": "47k", "R2": "10k",
                                   "R4": "1k", "C1": "100nF"}, nets=nets)
    assert checked == 1 and "4.62 V" in hits[0]["msg"]
    assert set(hits[0]["refs"]) == {"U1", "R1", "R2", "R3"}


def test_a_strap_a_digital_line_and_a_driven_net_are_left_alone(tmp_path):
    low = {"R1": "100k", "R2": "1k"}
    assert adc(tmp_path, low, "+3V3") == ([], 0)
    nets = {("/VBUS_DET" if k == "/VSENSE" else k): v for k, v in join(
        mcu(), two("R1", "+12V", "/VSENSE"),
        two("R2", "/VSENSE", "GND")).items()}
    assert adc(tmp_path, low, nets=nets) == ([], 0)
    nets = join(mcu(), two("R1", "+12V", "/VSENSE"),
                two("R2", "/VSENSE", "GND"),
                {"/VSENSE": [("U2", "1", "output", "OUT")]})
    assert adc(tmp_path, low, nets=nets) == ([], 0)


def test_thermistor_volts_by_hand():
    # 10k x exp(3380 x (1/273.15 - 1/298.15)) = 10k x exp(1.0376)
    assert adc_range.ntc_ohms(10e3, 3380, 0) == pytest.approx(28.22e3, rel=.002)
    assert adc_range.ntc_ohms(10e3, 3380, 25) == pytest.approx(10e3)


@pytest.mark.parametrize("fixed, case", [("10k", None), ("1M", "small"),
                                         ("100R", "small")])
def test_a_thermistor_needs_a_resistor_near_its_own(tmp_path, fixed, case):
    # the pin's name says nothing about an ADC: the thermistor does
    hits, checked = adc(tmp_path, {"R1": fixed, "TH1": "10k B3380"}, "+3V3",
                        low="TH1", func="GPIO4")
    assert checked == 1 and [h["case"] for h in hits] == [case] * bool(case)
    if case:
        assert "Assumed here: 0 to 85 C" in hits[0]["msg"]
        assert "B 3380" not in hits[0]["msg"].split("Assumed")[1]


def test_a_thermistor_from_a_higher_rail_goes_over_when_cold(tmp_path):
    cons = {"analog": [{"net": "/VSENSE", "temp_min_c": -20,
                        "temp_max_c": 60}]}
    hits, _ = adc(tmp_path, {"R1": "10k", "TH1": "10k NTC"}, "+5V",
                  low="TH1", cons=cons)
    assert hits[0]["case"] == "over" and "at -20 C" in hits[0]["msg"]
    assert "Assumed here: B 3950 K;" in hits[0]["msg"]

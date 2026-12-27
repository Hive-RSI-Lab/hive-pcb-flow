"""netlist_audit rules 67 and 68 (#1639, lib/rail_faults.py): a buck's rail
with nothing to cut it off when its feedback fails, and rails lifted by
remote sense on another branch. Each has its planted fault, the same circuit
put right, and the wirings that look like the fault and aren't."""
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for d in ("scripts", "scripts/lib", "tests", "tests/golden/mutations"):
    sys.path.insert(0, str(ROOT / d))

import netlist_audit as na  # noqa: E402
import rail_faults  # noqa: E402
from test_part_wiring import join, two  # noqa: E402
from test_signal_pins import audit  # noqa: E402


@pytest.mark.parametrize("script, kind, fact", [
    ("rail_no_ov_cutoff", "rail_no_ov_cutoff", "ov_cutoffs_checked"),
    ("sense_idle_branch", "sense_idle_branch_high", "remote_senses_checked"),
])
def test_the_planted_fault_is_caught_and_its_twin_is_quiet(
        script, kind, fact, tmp_path):
    mod, facts = importlib.import_module(script), {}
    for fault in (True, False):
        f = tmp_path / f"{fault}.net"
        f.write_text(mod.netlist(fault), encoding="utf-8")
        viol, facts[fault] = na.audit(
            na.parse_netlist(f), {"power": getattr(mod, "POWER", [])},
            None)[:2]
        hits = [v for v in viol if v["kind"] == kind]
        assert [(v["severity"], "U91" in v["refs"]) for v in hits] == [
            ("warning", True)] * int(fault)
    assert facts[True][fact] == ["U91"]
    # behind the eFuse no load is left to judge
    assert facts[False][fact] == (["U91"] if "sense" in script else [])


BUCK = join({"+12V": [("U1", "3", "power_in", "VIN")],
             "/SW": [("U1", "2", "output", "SW")],
             "/FB": [("U1", "4", "input", "FB")],
             "GND": [("U1", "1", "power_in", "GND")]},
            two("L1", "/SW", "+3V3"), two("R1", "+3V3", "/FB"),
            two("R2", "/FB", "GND"))
VALUES = {"U1": "TPS54302", "L1": "10uH", "R1": "100k", "R2": "22k"}


def pin(net, ref, num, kind="passive", name=""):
    return {net: [(ref, num, kind, name)]}


J = pin("+3V3", "J1", "1")


# ------------------------------------------------- 67: no overvoltage cut-off

def cutoff(tmp_path, *more, values=None, cons=None):
    hits, facts = audit(tmp_path, join(BUCK, *more),
                        {**VALUES, **(values or {})}, "rail_no_ov_cutoff",
                        cons or {})
    return [h["refs"] for h in hits], facts


def test_a_connector_and_a_microcontroller_are_named(tmp_path):
    hits, _ = cutoff(tmp_path, J, pin("+3V3", "U3", "1", "power_in", "VDD"),
                     values={"U3": "STM32G431CBTx"})
    assert hits == [["J1", "U1", "U3"]]


def test_a_rail_that_feeds_neither_is_not_judged(tmp_path):
    hits, facts = cutoff(tmp_path,
                         pin("+3V3", "U3", "1", "power_in", "VDD"),
                         values={"U3": "SN74LVC1G08"})
    assert not hits and facts["ov_cutoffs_checked"] == []


def switch(ref, *extra):
    return join(pin("+3V3", ref, "1", "power_in", "VIN"),
                pin("+3V3_J", ref, "2", "power_out", "VOUT"),
                pin("+3V3_J", "J1", "1"), *extra)


@pytest.mark.parametrize("value, extra, quiet", [
    ("TPS22918", {}, False),                        # a plain load switch
    ("TPS25921A", pin("/OVP", "U2", "3", "input", "OVP"), True),
    ("TPS25921A", pin("GND", "U2", "3", "input", "OVP"), False),  # not set
    ("STEF033", {}, True),                          # a clamp inside
    ("TLV1117LV33", {}, True),                      # its own regulator
])
def test_what_stands_between_the_buck_and_the_connector(
        value, extra, quiet, tmp_path):
    parts = [switch("U2", extra)]
    if value.startswith("TLV"):
        parts = [join(pin("+3V3", "U2", "1", "power_in", "VIN"),
                      pin("+1V8", "U2", "2", "power_out", "VOUT"),
                      pin("+1V8", "J1", "1"))]
    hits, _ = cutoff(tmp_path, *parts, values={"U2": value})
    assert bool(hits) is not quiet


@pytest.mark.parametrize("ref, value, quiet", [
    ("D1", "BZX84C3V6", True),      # 3.6 V zener
    ("D1", "SMBJ5.0A", False),      # an ESD clamp too high to help
    ("D1", "LED", False),
    ("Q1", "SCR crowbar", True),
])
def test_a_clamp_counts_by_its_own_volts(ref, value, quiet, tmp_path):
    hits, _ = cutoff(tmp_path, J, two(ref, "+3V3", "GND"),
                     values={ref: value})
    assert bool(hits) is not quiet


def test_an_input_the_load_can_take_is_quiet(tmp_path):
    for most, n in ((None, 1), (15, 0)):
        hits, facts = cutoff(tmp_path, J, cons={"power": [
            {"net": "+3V3", "current_a": 1,
             **({"max_v": most} if most else {})}]})
        assert len(hits) == n and facts["ov_cutoffs_checked"] == ["U1"]


def test_an_input_with_no_known_volts_is_said(tmp_path):
    nets = {("/RAW" if k == "+12V" else k): v
            for k, v in join(BUCK, J).items()}
    hits, facts = audit(tmp_path, nets, VALUES, "rail_no_ov_cutoff", {})
    assert not hits and any("U1's input has no known volts" in m
                            for m in facts["not_judged"])


# --------------------------------------------- 68: the idle branch, remote sense

def sense(tmp_path, tie="NT1", limit=3.465, drop=None, r1="100k", more=(),
          value="NetTie_2", line="/VS"):
    """The issue's rail: a sense line tied to +3V3 at the far connector."""
    nets = join({k: v for k, v in BUCK.items() if k != "+3V3"},
                two("L1", "/SW", "+3V3"), two("R1", line, "/FB"),
                two(tie, line, "+3V3"), J, pin("+3V3", "J2", "1"), *more)
    nets["/FB"] = [("U1", "4", "input", "FB"), ("R1", "2", "passive", ""),
                   ("R2", "1", "passive", "")]
    hits, facts = audit(
        tmp_path, nets, {**VALUES, "R1": r1, tie: value},
        "sense_idle_branch_high",
        {"power": [{"net": "+3V3", "current_a": 3,
                    **({"max_v": limit} if limit else {}),
                    **({"irdrop_mv_max": drop} if drop else {})}]})
    return hits, facts


def test_a_few_millivolts_left_for_the_copper_warns(tmp_path):
    """The board in #1639 had 7 mV between its set point and the limit."""
    (h,), facts = sense(tmp_path, r1="100k")
    top = rail_faults.engcalc.fb_vout(0.596, 100e3, 22e3, 0.01, 0.025)["max"]
    assert 0 < 3.465 - top < 0.03465
    assert h["left_mv"] == pytest.approx((3.465 - top) * 1000, abs=0.1)
    assert "has to cover the copper's drop" in h["msg"]
    assert facts["remote_senses_checked"] == ["U1"]


def test_a_stated_copper_drop_is_added(tmp_path):
    assert not sense(tmp_path, r1="100k", drop=2)[0]
    (h,), _ = sense(tmp_path, r1="100k", drop=40)
    assert h["left_mv"] < 0 and "40 mV of drop" in h["msg"]


def test_a_sense_line_through_a_resistor_reads_the_same(tmp_path):
    assert sense(tmp_path, tie="R3", value="10")[0]
    assert sense(tmp_path, tie="R3", value="1k")[1][
        "remote_senses_checked"] == []
    # the same resistor on a net that isn't named sense: a loop test's
    assert sense(tmp_path, tie="R3", value="10", line="/INJ")[1][
        "remote_senses_checked"] == []


def test_a_set_point_well_under_the_limit_is_quiet(tmp_path):
    hits, facts = sense(tmp_path, r1="93.1k")
    assert not hits and facts["remote_senses_checked"] == ["U1"]


def test_no_limit_stated_is_said_not_guessed(tmp_path):
    hits, facts = sense(tmp_path, limit=None)
    assert not hits and any("power max_v" in m for m in facts["not_judged"])


def test_a_divider_on_the_output_is_no_remote_sense(tmp_path):
    hits, facts = audit(
        tmp_path, join(BUCK, J, pin("+3V3", "J2", "1")),
        {**VALUES, "R1": "110k"}, "sense_idle_branch_high",
        {"power": [{"net": "+3V3", "current_a": 3, "max_v": 3.465}]})
    assert not hits and facts["remote_senses_checked"] == []


@pytest.mark.parametrize("vin_pin, diode", [("+5V", False), ("+3V3", True)])
def test_a_boost_is_no_buck(vin_pin, diode, tmp_path):
    """Its coil is on the input, so the walk from it would find the parts that
    feed the boost and judge them against its set point."""
    nets = join(pin(vin_pin, "U1", "3", "power_in", "VIN"),
                pin("/SW", "U1", "2", "output", "SW"),
                pin("/FB", "U1", "4", "input", "FB"), pin("GND", "U1", "1"),
                two("L1", "+5V", "/SW"), two("R1", "+12V", "/FB"),
                two("R2", "/FB", "GND"),
                two("D1", "/SW", "+12V") if diode else {},
                pin("+5V", "J3", "1"), pin("+12V", "J1", "1"))
    for rule in ("rail_no_ov_cutoff", "sense_idle_branch_high"):
        hits, facts = audit(tmp_path, nets, VALUES, rule, {"power": [
            {"net": "+5V", "current_a": 1, "max_v": 5.25}]})
        assert not hits and not facts["ov_cutoffs_checked"] \
            and not facts["remote_senses_checked"]

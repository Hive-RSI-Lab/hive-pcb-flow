"""netlist_audit rule 49, transistor_pins_swapped: a transistor with two of
its pins exchanged (lib/transistor_pins.py). Each case has its planted fault,
the same circuit put right, and the wirings that look like the fault and
aren't."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
for p in ("scripts", "scripts/lib", "tests/golden", "tests/golden/mutations"):
    sys.path.insert(0, str(REPO / p))

import netlist_audit  # noqa: E402
import transistor_pins_swapped  # noqa: E402

KIND = "transistor_pins_swapped"


def _audit(netlist):
    viol, facts = netlist_audit.audit(netlist, {}, None, stock_symbols="")[:2]
    return [v for v in viol if v["kind"] == KIND], facts


def _netlist(comps, nets, dnp=()):
    """nets {name: "Q1.G R1.1 U1.OUT:output"}: a pin's name is its number
    too, and :type is its electrical type."""
    rows = {r: {"value": v, "libsource": ("", ""), "dnp": r in dnp}
            for r, v in comps.items()}
    out = {}
    for net, pins in nets.items():
        out[net] = []
        for p in pins.split():
            ref, _, pin = p.partition(".")
            pin, _, ptype = pin.partition(":")
            out[net].append({"ref": ref, "pin": pin, "pinfunction": pin,
                             "pintype": ptype or "passive"})
    return {"components": rows, "nets": out}


def _run(comps, nets, dnp=()):
    return _audit(_netlist(comps, nets, dnp))


def _swap(nets, a, b):
    """The same nets with pins a and b exchanged."""
    return {n: " ".join({a: b, b: a}.get(p, p) for p in v.split())
            for n, v in nets.items()}


def test_the_planted_fault_is_caught_and_its_twin_is_judged_quiet(tmp_path):
    facts = {}
    for fault in (True, False):
        f = tmp_path / f"{fault}.net"
        f.write_text(transistor_pins_swapped.netlist(fault), encoding="utf-8")
        hits, facts[fault] = _audit(netlist_audit.parse_netlist(f))
        assert [v["refs"] for v in hits if "Q91" in v["refs"]] \
            == ([["Q91"]] if fault else [])
    assert facts[True]["transistor_pins_checked"] \
        == facts[False]["transistor_pins_checked"] >= 1, \
        "quiet because it was judged, not skipped"


# an IC pin drives an N-FET that sinks an LED
N_FET = ({"Q1": "2N7002", "D1": "LED red", "R1": "1k", "R2": "100k",
          "U1": "ATtiny85"},
         {"+3V3": "R1.1 U1.VCC:power_in", "/A": "R1.2 D1.A",
          "/K": "D1.K Q1.D", "GND": "Q1.S R2.2 U1.GND:power_in",
          "/ON": "Q1.G R2.1 U1.PB0:bidirectional"})
# the same with an NPN and its base resistor
NPN = ({"Q1": "MMBT3904", "D1": "LED red", "R1": "1k", "R2": "4.7k",
        "U1": "ATtiny85"},
       {"+3V3": "R1.1 U1.VCC:power_in", "/A": "R1.2 D1.A",
        "/K": "D1.K Q1.C", "GND": "Q1.E U1.GND:power_in",
        "/B": "Q1.B R2.1", "/ON": "R2.2 U1.PB0:bidirectional"})
# an NPN emitter follower
FOLLOWER = ({"Q1": "MMBT3904", "R1": "1k", "R2": "4.7k", "U1": "ATtiny85"},
            {"+5V": "Q1.C U1.VCC:power_in", "/B": "Q1.B R2.1",
             "/IN": "R2.2 U1.PB0:bidirectional", "/OUT": "Q1.E R1.1",
             "GND": "R1.2 U1.GND:power_in"})


@pytest.mark.parametrize("circuit, a, b, case", [
    (N_FET, "Q1.G", "Q1.S", "control_on_rail"),
    (N_FET, "Q1.G", "Q1.D", "control_and_output"),
    (NPN, "Q1.B", "Q1.E", "control_on_rail"),
    (NPN, "Q1.C", "Q1.E", "output_on_rail"),
    (NPN, "Q1.B", "Q1.C", "control_and_output"),
    (FOLLOWER, "Q1.C", "Q1.E", "follower_reversed"),
])
def test_a_swap_is_caught_and_the_right_way_round_is_quiet(circuit, a, b,
                                                           case):
    comps, nets = circuit
    hits, facts = _run(comps, nets)
    assert hits == [] and facts["transistor_pins_checked"] == 1
    hits, _ = _run(comps, _swap(nets, a, b))
    assert [(v["severity"], v["case"], v["refs"]) for v in hits] \
        == [("warning", case, ["Q1"])]


def test_a_fet_another_rule_already_names_is_not_named_twice():
    comps, nets = N_FET
    viol = netlist_audit.audit(
        _netlist(comps, _swap(nets, "Q1.D", "Q1.S")), {}, None,
        stock_symbols="")[0]
    assert [v["kind"] for v in viol if "Q1" in v["refs"]] \
        == ["power_switch_reversed"]


def test_a_base_straight_on_a_supply():
    comps = {"Q1": "MMBT3904", "R1": "1k", "R2": "4.7k"}
    nets = {"+5V": "Q1.B", "/IN": "Q1.C R2.1", "/OUT": "Q1.E R1.1",
            "GND": "R1.2 R2.2"}
    assert [v["case"] for v in _run(comps, nets)[0]] == ["base_on_rail"]
    # a cascode: its collector has a load to a supply
    nets.update({"+5V": "Q1.B R2.2", "GND": "R1.2"})
    assert _run(comps, nets)[0] == []


def test_a_level_shifter_is_quiet():
    hits, facts = _run(
        {"Q1": "BSS138", "R1": "10k", "R2": "10k"},
        {"+3V3": "Q1.G R1.1", "+5V": "R2.1", "/SDA_3V": "Q1.S R1.2",
         "/SDA_5V": "Q1.D R2.2"})
    assert hits == [] and facts["transistor_pins_checked"] == 1


def test_a_back_to_back_mute_switch_is_quiet():
    """Two FETs source to source from an audio line to ground."""
    comps = {"Q1": "2N7002", "Q2": "2N7002", "R1": "47k", "J1": "Conn"}
    nets = {"AUDIO": "Q1.D J1.1", "MUTE_S": "Q1.S Q2.S",
            "GND": "Q2.D J1.2", "MUTE": "Q1.G Q2.G R1.1", "CTL": "R1.2 J1.3"}
    assert _run(comps, nets)[0] == []
    # both turned round is still the fault
    comps["R2"] = "10k"
    nets = {"OUT": "Q1.S Q2.S R2.1", "+3V3": "R2.2 J1.4",
            "GND": "Q1.D Q2.D J1.2", "MUTE": "Q1.G Q2.G R1.1",
            "CTL": "R1.2 J1.3"}
    assert len(_run(comps, nets)[0]) == 2


def test_a_clamp_driven_by_another_transistor_is_quiet():
    """Q1 holds an op-amp's output low until Q2 lets go of its gate."""
    comps = {"Q1": "2N7002", "Q2": "2N7002", "R1": "100k", "R2": "1k",
             "R3": "10k", "U1": "OPA2188", "J1": "Conn"}
    nets = {"/CLAMP_G": "Q1.G Q2.D R1.1", "+12V": "R1.2 U1.V+:power_in",
            "/OUT": "U1.OUT:output R2.1", "/GATE": "R2.2 Q1.D J1.1",
            "/ARMED": "Q2.G R3.1 J1.2",
            "GND": "Q1.S Q2.S R3.2 J1.3 U1.V-:power_in"}
    hits, facts = _run(comps, nets)
    assert hits == [] and facts["transistor_pins_checked"] == 2


def test_reverse_supply_protection_is_quiet():
    """Both FETs sit drain to the supply on purpose."""
    n = _run({"Q1": "AO3400 N-Channel", "J1": "Conn_01x02", "R1": "100k",
              "U1": "ATtiny85"},
             {"/IN-": "Q1.D J1.2", "GND": "Q1.S U1.GND:power_in",
              "+5V": "J1.1 R1.1 U1.VCC:power_in", "/G": "Q1.G R1.2"})
    p = _run({"Q1": "AO3401 P-Channel", "J1": "Conn_01x02", "R1": "100k",
              "U1": "ATtiny85"},
             {"/VIN": "Q1.D J1.1", "+5V": "Q1.S U1.VCC:power_in",
              "/G": "Q1.G R1.1", "GND": "R1.2 J1.2 U1.GND:power_in"})
    for hits, facts in (n, p):
        assert hits == [] and facts["transistor_pins_checked"] == 1


@pytest.mark.parametrize("value", ["Q_SOT23", "MMBFJ201 JFET",
                                   "BSS126 depletion N-Channel"])
def test_a_part_it_cannot_judge_is_left_out(value):
    comps, nets = N_FET
    hits, facts = _run({**comps, "Q1": value}, _swap(nets, "Q1.G", "Q1.S"))
    assert hits == [] and facts["transistor_pins_checked"] == 0


def test_a_part_that_is_not_fitted_is_left_out():
    comps, nets = N_FET
    assert _run(comps, _swap(nets, "Q1.G", "Q1.S"), dnp=("Q1",))[0] == []

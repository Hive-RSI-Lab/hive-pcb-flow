"""netlist_audit rule 50, part_backwards: a diode or a polarized capacitor
drawn the wrong way round (lib/reversed_parts.py). Each case has the good
circuit, which must be quiet, and the same one with the part turned round."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
for p in ("scripts", "scripts/lib", "tests/golden", "tests/golden/mutations"):
    sys.path.insert(0, str(REPO / p))

import netlist_audit  # noqa: E402
import part_backwards  # noqa: E402

KIND = "part_backwards"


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
        f.write_text(part_backwards.netlist(fault), encoding="utf-8")
        hits, facts[fault] = _audit(netlist_audit.parse_netlist(f))
        assert [v["refs"] for v in hits if "D91" in v["refs"]] \
            == ([["D91"]] if fault else [])
    assert facts[True]["polarized_parts_checked"] \
        == facts[False]["polarized_parts_checked"] >= 1, \
        "quiet because it was judged, not skipped"


BOOST = ({"U1": "TPS61040", "D1": "MBR0520", "L1": "10uH", "C1": "1uF",
          "J1": "Conn"},
         {"+5V": "L1.1 U1.VIN:power_in", "GND": "U1.GND:power_in C1.2 J1.2",
          "/SW": "L1.2 U1.SW:output D1.A", "/OUT": "D1.K C1.1 J1.1"})
BUCK = ({"U1": "LM2596", "D1": "1N5822", "L1": "33uH", "C1": "220uF"},
        {"+12V": "U1.VIN:power_in", "GND": "U1.GND:power_in D1.A C1.2",
         "/SW": "U1.OUT:output L1.1 D1.K", "+5V": "L1.2 C1.1"})
BOOT = ({"U1": "TPS92515", "D1": "1N4148", "C1": "100nF", "L1": "47uH"},
        {"/VCC": "U1.VCC:power_out D1.A", "/BOOT": "U1.BOOT D1.K C1.1",
         "/SW": "U1.SW L1.1 C1.2", "/LED": "L1.2",
         "GND": "U1.GND:power_in"})
RAIL = ({"U1": "AP2112K", "D1": "SS14", "C1": "10uF", "J1": "Conn"},
        {"/IN": "J1.1 D1.A", "/VSYS": "D1.K U1.VIN:power_in C1.1",
         "GND": "J1.2 C1.2 U1.GND:power_in", "+3V3": "U1.VOUT:power_out"})
USB = ({"U1": "AP2112K", "D1": "1N5819", "J1": "USB_C_Receptacle",
        "J2": "Conn", "R1": "5.1k"},
       {"VBUS": "J1.VBUS D1.A", "/CC": "J1.CC1 R1.1",
        "+5V": "D1.K J2.1 U1.VIN:power_in",
        "GND": "J1.GND R1.2 J2.2 U1.GND:power_in",
        "+3V3": "U1.VOUT:power_out"})
CLAMP = ({"U1": "ATmega328", "D1": "1N4148", "D2": "1N4148", "R1": "1k",
          "J1": "Conn"},
         {"+3V3": "U1.VCC:power_in D1.K", "GND": "U1.GND:power_in D2.A J1.2",
          "/IN": "J1.1 R1.1",
          "/SIG": "R1.2 D1.A D2.K U1.PB0:bidirectional"})
SIGNAL = ({"U1": "AY-3-8910", "D1": "BAT85", "R1": "10k", "J1": "Conn"},
          {"+5V": "U1.VCC:power_in R1.1", "GND": "U1.GND:power_in D1.A J1.2",
           "/JOY": "R1.2 D1.K U1.IOA1:bidirectional J1.1"})
ROW = ({"J1": "Conn", "J2": "Conn", "D1": "1N4148", "D2": "1N4148",
        "D3": "1N4148", "D4": "1N4148"},
       {"/COL": "J1.1 D1.K D2.K D3.K D4.K", "/R1": "D1.A J2.1",
        "/R2": "D2.A J2.2", "/R3": "D3.A J2.3", "/R4": "D4.A J2.4"})


@pytest.mark.parametrize(("circuit", "ref", "case"), [
    (BOOST, "D1", "switch_node_from_output"),
    (BUCK, "D1", "switch_node_to_ground"),
    (BOOT, "D1", "boot_from_anode"),
    (RAIL, "D1", "rail_from_anode"),
    (USB, "D1", "usb_supply_from_cathode"),
    (CLAMP, "D1", "clamp"),
    (CLAMP, "D2", "clamp"),
    (SIGNAL, "D1", "signal_to_ground"),
    (ROW, "D3", "odd_one_out")])
def test_a_diode_turned_round(circuit, ref, case):
    comps, nets = circuit
    assert _run(comps, nets)[0] == []
    hits, _ = _run(comps, _swap(nets, f"{ref}.A", f"{ref}.K"))
    assert [(v["refs"], v["case"], v["severity"]) for v in hits] \
        == [([ref], case, "warning")]


def _cap(nets, plus="1", minus="2"):
    """The nets with C1's two ends on the pins given."""
    return {n: " ".join({"C1.+": f"C1.{plus}", "C1.-": f"C1.{minus}"}
                        .get(p, p) for p in v.split())
            for n, v in nets.items()}


def _polar(comps, nets):
    n = _netlist(comps, nets)
    n["components"]["C1"]["libsource"] = ("Device", "C_Polarized")
    return _audit(n)


BATT = ({"U1": "TP4056", "J1": "Conn", "C1": "100uF"},
        {"BATT+": "J1.1 C1.+", "GND": "J1.2 C1.- U1.GND:power_in"})
AUDIO = ({"U1": "LM386", "C1": "220uF", "J1": "Conn", "R1": "10k"},
         {"+9V": "U1.VCC:power_in", "GND": "U1.GND:power_in J1.2 R1.2",
          "/AMP": "U1.OUT:output C1.+", "/SPK": "C1.- J1.1 R1.1"})


@pytest.mark.parametrize(("circuit", "case"), [
    (BATT, "cap_plus_on_ground"), (AUDIO, "cap_plus_on_connector")])
def test_a_capacitor_turned_round(circuit, case):
    comps, nets = circuit
    assert _polar(comps, _cap(nets))[0] == []
    hits, _ = _polar(comps, _cap(nets, "2", "1"))
    assert [(v["refs"], v["case"]) for v in hits] == [(["C1"], case)]


def _edit(circuit, comps=(), **nets):
    return dict(circuit[0], **dict(comps)), dict(circuit[1], **nets)


@pytest.mark.parametrize("circuit", [
    # an inverting converter: the inductor ends on ground
    _edit(BUCK, **{"GND": "U1.GND:power_in L1.2 C1.1", "+5V": "",
                   "/VOUT": "D1.A C1.2"}),
    # a supply that comes in at one pin of a socket, and leaves by a diode
    ({"U1": "ROM socket", "D1": "1N5819", "J1": "Conn"},
     {"/VHOST": "U1.VCC:power_in D1.A", "+5V": "D1.K J1.1",
      "GND": "U1.GND:power_in J1.2"}),
    # a rail fed through a fuse, with a diode that carries on from it
    ({"U1": "AP2112K", "D1": "SS14", "F1": "500mA", "C1": "10uF",
      "J1": "Conn", "J2": "Conn"},
     {"/IN": "J1.1 F1.1", "/SYS": "F1.2 D1.A U1.VIN:power_in C1.1",
      "/AUX": "D1.K J2.1", "GND": "J1.2 J2.2 C1.2 U1.GND:power_in"}),
    # a buck's diode through a current-sense resistor
    _edit(BUCK, {"R1": "0.1"}, GND="U1.GND:power_in R1.2 C1.2",
          **{"/CS": "D1.A R1.1"}),
    # ground and a supply that each have an inductor and a transistor
    ({"D1": "PWR", "R1": "1k", "L1": "10uH", "Q1": "2N7002", "J1": "Conn"},
     {"+5V": "J1.1 R1.1", "/A": "R1.2 D1.A", "/AGND": "L1.2",
      "GND": "D1.K L1.1 Q1.S J1.2"}),
    ({"D1": "1N4148W", "L1": "10uH", "Q1": "AO3401A", "Q2": "2N7002",
      "J1": "Conn", "J2": "Conn"},
     {"+3V3": "J1.1 L1.2 Q1.D D1.K J2.1", "/BUZ": "D1.A Q2.D J2.2",
      "/SW": "L1.1", "GND": "Q2.S J1.2"}),
    # a driver whose BST pin is the source and whose HB pin has the capacitor
    ({"U1": "LMG1210", "D1": "BAT46", "C1": "100nF"},
     {"/BST": "U1.BST D1.A", "/HB": "D1.K C1.1 U1.HB",
      "/SW": "C1.2 U1.HS", "GND": "U1.GND:power_in"}),
    # a host port, which gives VBUS out through a diode
    ({"D1": "SS14", "J1": "USB_A", "J2": "Conn", "U1": "ATmega328"},
     {"+5V": "J2.1 D1.A U1.VCC:power_in", "VBUS": "D1.K J1.VBUS",
      "GND": "J1.GND J2.2 U1.GND:power_in"}),
])
def test_wirings_that_look_backwards_and_are_not(circuit):
    hits, facts = _run(*circuit)
    assert hits == []
    assert facts["polarized_parts_checked"] == 1


def test_a_supply_through_a_diode_with_one_to_ground_is_not_a_clamp():
    """The same two diodes as a clamp, but the net feeds a load."""
    hits, facts = _run(
        {"D1": "SS14", "D2": "SS14", "J1": "Conn", "J2": "Conn"},
        {"+12V": "J1.1 D1.A", "/MOTOR": "D1.K D2.K J2.1",
         "GND": "D2.A J1.2 J2.2"})
    assert hits == [] and facts["polarized_parts_checked"] == 2


@pytest.mark.parametrize("value", ["LED red", "SMBJ12A TVS", "BZT52C15"])
def test_parts_that_are_left_out(value):
    comps, nets = BOOST
    hits, facts = _run(dict(comps, D1=value), _swap(nets, "D1.A", "D1.K"))
    assert hits == [] and facts["polarized_parts_checked"] == 0


def test_a_part_an_older_rule_names_is_reported_once():
    comps, nets = ({"C1": "100uF 16V", "U1": "ATmega328"},
                   {"+5V": "C1.- U1.VCC:power_in",
                    "GND": "C1.+ U1.GND:power_in"})
    n = _netlist(comps, _cap(nets))
    n["components"]["C1"]["libsource"] = ("Device", "C_Polarized")
    viol = netlist_audit.audit(n, {}, None, stock_symbols="")[0]
    assert [v["kind"] for v in viol if "C1" in v["refs"]
            and v["kind"] in (KIND, "polarized_cap_reverse")] \
        == ["polarized_cap_reverse"]

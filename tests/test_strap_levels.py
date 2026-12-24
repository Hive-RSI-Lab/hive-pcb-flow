"""Strap and boot pin levels (#1690): reference/pin_states.yaml rows for
the pins whose level at reset picks a boot mode, and pin_contracts' level
rule on a pin tied straight to a rail.

Known answer: an ESP32 module's GPIO0 (high for a normal boot) with its
pull moved to ground is a finding at that pin; the board as drawn is
quiet. The same for an STM32's BOOT0 pulled up and an ESP32-C3's GPIO9."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import netlist_audit  # noqa: E402
import pin_contracts as pc  # noqa: E402


def _m(ref, pin, func="", ptype="passive"):
    return {"ref": ref, "pin": pin, "pintype": ptype, "pinfunction": func}


def _audit(comps, nets, libs=None):
    parsed = {"components": {r: {"value": v,
                                 "libsource": ("", (libs or {}).get(r, ""))}
                             for r, v in comps.items()},
              "nets": nets}
    viol, facts = netlist_audit.audit(parsed, {}, None, pin_requirements=[])
    return [x for x in viol if x["kind"] == "pin_state"], facts


def _strap(value, pin, func, pull_to, ptype="bidirectional"):
    """U1 on +3V3 and GND, its strap pin `func` (pin `pin`) on /STRAP with
    R1 from /STRAP to `pull_to`; U2 the regulator that makes +3V3."""
    comps = {"U1": value, "U2": "AP2112K-3.3", "R1": "10k", "C1": "100n"}
    nets = {"+5V": [_m("U2", "1", "VIN", "power_in")],
            "+3V3": [_m("U2", "5", "VOUT", "power_out"),
                     _m("U1", "2", "3V3", "power_in"), _m("C1", "1")],
            "GND": [_m("U2", "2", "GND", "power_in"),
                    _m("U1", "1", "GND", "power_in"), _m("C1", "2")],
            "/STRAP": [_m("U1", pin, func, ptype), _m("R1", "1")]}
    nets[pull_to].append(_m("R1", "2"))
    return comps, nets


@pytest.mark.parametrize("value,pin,func", [
    ("ESP32-S3-WROOM-1-N16R8", "27", "IO0"),
    ("ESP32-S3", "27", "GPIO0"),
    ("ESP32-WROOM-32E", "25", "IO0"),
    ("ESP32-D0WD-V3", "23", "GPIO0"),
    ("ESP32-C3-WROOM-02", "8", "IO9"),
    ("ESP32-C3", "15", "GPIO9"),
])
def test_esp32_boot_pin_pulled_down_is_found_and_pulled_up_is_quiet(
        value, pin, func):
    hits, _ = _audit(*_strap(value, pin, func, "GND"))
    assert [(h["refs"], h["pin"], h["severity"]) for h in hits] == [
        (["U1"], func.replace("IO", "GPIO") if func.startswith("IO")
         else func, "error")]
    assert "download mode" in hits[0]["msg"]
    assert _audit(*_strap(value, pin, func, "+3V3"))[0] == []


def test_esp32_gpio0_tied_straight_to_ground_is_found():
    comps, nets = _strap("ESP32-WROOM-32E", "25", "IO0", "GND")
    nets["GND"].append(nets.pop("/STRAP")[0])
    hits, _ = _audit(comps, nets)
    assert [h["pin"] for h in hits] == ["GPIO0"]
    assert "ground" in hits[0]["states"]


def test_esp32_gpio0_on_a_button_and_its_own_pull_up_is_quiet():
    # the usual BOOT button: GPIO0 to ground only while it is pressed
    comps, nets = _strap("ESP32-WROOM-32E", "25", "IO0", "+3V3")
    comps["SW1"] = "SW_Push"
    nets["/STRAP"].append(_m("SW1", "1"))
    nets["GND"].append(_m("SW1", "2"))
    assert _audit(comps, nets)[0] == []


def test_other_esp32_series_are_not_read_as_the_esp32():
    # the S2's strap is GPIO0 too, the C6's GPIO9, the H2's GPIO9: none
    # of them is judged by the ESP32 row (they have rows, or none, of
    # their own)
    for value in ("ESP32-S2-WROOM", "ESP32-C6-WROOM-1", "ESP32-H2-MINI-1",
                  "ESP32-P4"):
        hits, _ = _audit(*_strap(value, "25", "IO0", "GND"))
        assert hits == [], value


@pytest.mark.parametrize("value,lib", [
    ("ESP32-C3-MINI-1", ""), ("ESP32_C3", ""),
    # a Value of just "ESP32" on a C3 module's symbol: the symbol says
    # which series it is
    ("ESP32", "ESP32-C3-MINI-1"),
])
def test_c3_gpio0_pulled_down_is_quiet(value, lib):
    # GPIO0 is an ordinary pin on the C3: the ESP32 row must not read it
    comps, nets = _strap(value, "5", "GPIO0", "GND")
    assert _audit(comps, nets, {"U1": lib})[0] == [], value


def test_s3_gpio0_pulled_down_is_one_finding_from_its_own_row():
    hits, _ = _audit(*_strap("ESP32-S3-WROOM-1", "27", "GPIO0", "GND"))
    assert [h["pin"] for h in hits] == ["GPIO0"]
    assert "ESP32-S3" in hits[0]["msg"]


def test_esp32_row_reads_the_symbol_when_the_value_is_bare():
    comps, nets = _strap("", "25", "IO0", "GND")
    hits, _ = _audit(comps, nets, {"U1": "ESP32-WROOM-32E"})
    assert [h["pin"] for h in hits] == ["GPIO0"]


@pytest.mark.parametrize("value", ["STM32F401CBUx", "STM32L151C8T6A",
                                   "STM32H743IGTx"])
def test_stm32_boot0_pulled_up_is_found_and_pulled_down_is_quiet(value):
    hits, _ = _audit(*_strap(value, "44", "BOOT0", "+3V3", "input"))
    assert [(h["pin"], h["severity"]) for h in hits] == [("BOOT0", "error")]
    assert "system memory" in hits[0]["msg"]
    assert _audit(*_strap(value, "44", "BOOT0", "GND", "input"))[0] == []


def test_stm32_boot0_tied_high_or_floating_is_found():
    comps, nets = _strap("STM32F401CBUx", "44", "BOOT0", "+3V3", "input")
    nets["+3V3"].append(nets.pop("/STRAP")[0])
    nets["+3V3"] = [m for m in nets["+3V3"] if m["ref"] != "R1"]
    hits, _ = _audit(comps, nets)
    assert [h["pin"] for h in hits] == ["BOOT0"]
    comps, nets = _strap("STM32F401CBUx", "44", "BOOT0", "+3V3", "input")
    nets["/STRAP"] = nets["/STRAP"][:1]
    nets["+3V3"] = [m for m in nets["+3V3"] if m["ref"] != "R1"]
    hits, _ = _audit(comps, nets)
    assert [h["pin"] for h in hits] == ["BOOT0"]


def test_stm32_parts_without_a_row_are_not_judged_by_one():
    # the rows are the F401, the L151/L152 and the H743 only
    for value in ("STM32F411CEUx", "STM32F405RGTx", "STM32H750VBTx"):
        hits, _ = _audit(*_strap(value, "44", "BOOT0", "+3V3", "input"))
        assert not any("system memory" in h["msg"] for h in hits), value


def test_stm32_boot0_driven_by_a_programmer_mcu_is_quiet():
    # another IC's push-pull output holds BOOT0; the pull only loads it
    comps, nets = _strap("STM32F401CBUx", "44", "BOOT0", "+3V3", "input")
    comps["U3"] = "STM32F103C8T6"
    nets["/STRAP"].append(_m("U3", "10", "PA0", "output"))
    assert _audit(comps, nets)[0] == []


# pin_contracts' level rule: a pin tied straight to a rail

RAILS = {"+3V3": 3.3, "+5V": 5.0, "GND": 0.0}


def _find(nets, comps=None):
    refs = {m["ref"] for ms in nets.values() for m in ms}
    parsed = {"components": {r: {"value": (comps or {}).get(r, "x")}
                             for r in refs},
              "nets": nets}
    fs, _ = pc.findings(parsed, RAILS, lambda n: n.upper() in ("GND",))
    return [f for f in fs if f["kind"] == "pin_level"]


def _ldo(en_net):
    """U1 a regulator fed from the connector J1 on +5V; its EN on
    `en_net`. GND reaches J1 too, so a port is on every net here."""
    nets = {"+5V": [_m("J1", "1"), _m("U1", "1", "VIN", "power_in")],
            "GND": [_m("J1", "2"), _m("U1", "2", "GND", "power_in")],
            "+3V3": [_m("U1", "5", "VOUT", "power_out")]}
    nets[en_net].append(_m("U1", "3", "EN", "input"))
    return nets


def test_enable_tied_to_ground_is_found_though_a_port_is_on_it():
    fs = _find(_ldo("GND"))
    assert [(f["refs"], f["severity"]) for f in fs] == [(["U1"], "error")]


def test_enable_tied_to_its_input_rail_is_quiet():
    assert _find(_ldo("+5V")) == []


@pytest.mark.parametrize("func", ["SHDN", "STBY", "SD", "PD"])
@pytest.mark.parametrize("rail", ["GND", "+5V"])
def test_bare_shutdown_tied_to_a_rail_with_a_port_is_not_judged(func, rail):
    # active-high on some parts, active-low on others: tied to either
    # rail with a port on it, it keeps the old (quiet) reading
    nets = _ldo(rail)
    nets[rail][-1]["pinfunction"] = func
    assert _find(nets) == []


def test_bare_oe_pulled_down_is_not_judged():
    nets = {"+3V3": [_m("U1", "20", "VCC", "power_in"), _m("C1", "1")],
            "GND": [_m("U1", "10", "GND", "power_in"), _m("C1", "2"),
                    _m("R1", "2")],
            "/OE": [_m("U1", "19", "OE", "input"), _m("R1", "1")]}
    assert _find(nets, {"U1": "74LVC245AD", "R1": "10k"}) == []


def test_bare_oe_tied_to_ground_is_not_judged():
    # a '245's OE (pin 19) is active-low with or without the overbar on
    # the symbol: tied to GND is the usual always-on wiring
    nets = {"+3V3": [_m("U1", "20", "VCC", "power_in")],
            "GND": [_m("U1", "10", "GND", "power_in"),
                    _m("U1", "19", "OE", "input")]}
    assert _find(nets, {"U1": "74LVC245AD"}) == []
    nets["GND"][1]["pinfunction"] = "CE"
    assert _find(nets, {"U1": "SN74CB3T3245PW"}) == []
    # left floating, a bare CE/OE is still a finding (undriven)
    nets = {"+3V3": [_m("U1", "20", "VCC", "power_in"), _m("C1", "1")],
            "GND": [_m("U1", "10", "GND", "power_in"), _m("C1", "2")],
            "/OE": [_m("U1", "19", "OE", "input"),
                    _m("U2", "19", "OE", "input")]}
    parsed = {"components": {r: {"value": "74LVC245AD"}
                             for r in ("U1", "U2", "C1")},
              "nets": nets}
    fs, _ = pc.findings(parsed, RAILS, lambda n: n.upper() == "GND")
    assert sorted((f["kind"], f["at"][0]) for f in fs) == [
        ("pin_undriven", "U1.19"), ("pin_undriven", "U2.19")]


def _all(nets, comps=None):
    refs = {m["ref"] for ms in nets.values() for m in ms}
    parsed = {"components": {r: {"value": (comps or {}).get(r, "x")}
                             for r in refs},
              "nets": nets}
    return pc.findings(parsed, RAILS, lambda n: n.upper() in ("GND",))[0]


@pytest.mark.parametrize("func", ["CE", "OE"])
def test_bare_ce_tied_to_ground_is_named_as_info(func):
    # #1749: its level is not judged, but the report names it
    nets = _ldo("GND")
    nets["GND"][-1]["pinfunction"] = func
    fs = _all(nets, {"U1": "AP2112K-3.3"})
    assert [(f["kind"], f["severity"], f["at"]) for f in fs] == [
        ("pin_tied", "info", ["U1.3"])]
    assert "not judged" in fs[0]["msg"] and "'GND'" in fs[0]["msg"]
    assert _find(nets) == []


def test_bare_ce_on_a_rail_or_pulled_down_is_not_named():
    # tied to its input rail: the datasheet circuit of most regulators
    nets = _ldo("+5V")
    nets["+5V"][-1]["pinfunction"] = "CE"
    assert _all(nets) == []
    # pulled down through a resistor: a level chosen on purpose
    nets = {"+3V3": [_m("U1", "20", "VCC", "power_in")],
            "GND": [_m("U1", "10", "GND", "power_in"), _m("R1", "2")],
            "/OE": [_m("U1", "19", "OE", "input"), _m("R1", "1")]}
    assert [f for f in _all(nets, {"U1": "74LVC245AD", "R1": "10k"})
            if f["contract"] == "enable_bare"] == []


def test_bare_ce_joined_to_ground_names_the_ground_net():
    # a 0 R from the pin's own net to GND: the message says where it lands
    nets = {"+5V": [_m("J1", "1"), _m("U1", "1", "VIN", "power_in")],
            "GND": [_m("J1", "2"), _m("U1", "2", "GND", "power_in"),
                    _m("R1", "2")],
            "/CE": [_m("U1", "3", "CE", "input"), _m("R1", "1")]}
    fs = _all(nets, {"U1": "AP2112K-3.3", "R1": "0"})
    assert [(f["kind"], f["severity"], f["net"]) for f in fs] == [
        ("pin_tied", "info", "/CE")]
    assert "'/CE' (joined to 'GND')" in fs[0]["msg"]
    # on GND itself, a GND-AGND tie isn't named as a join
    nets = {"+5V": [_m("J1", "1"), _m("U1", "1", "VIN", "power_in")],
            "GND": [_m("J1", "2"), _m("U1", "2", "GND", "power_in"),
                    _m("U1", "3", "CE", "input"), _m("R1", "1")],
            "AGND": [_m("R1", "2"), _m("U2", "4", "AGND", "power_in")]}
    fs = [f for f in pc.findings(
        {"components": {"U1": {"value": "AP2112K-3.3"}, "J1": {"value": "x"},
                        "R1": {"value": "0"}, "U2": {"value": "x"}},
         "nets": nets},
        RAILS, lambda n: n.upper() in ("GND", "AGND"))[0]
        if f["contract"] == "enable_bare"]
    assert [(f["kind"], f["net"]) for f in fs] == [("pin_tied", "GND")]
    assert "joined" not in fs[0]["msg"], fs[0]["msg"]


def test_bare_ce_joined_to_ground_never_names_a_signal_net():
    # a chain /CE_EN -0R- /A -0R- VSS: the node takes the shortest name,
    # /A, which isn't ground; VSS is ground only as a 0 V rail. The message
    # names VSS, never /A
    rails = {**RAILS, "VSS": 0.0}
    nets = {"+5V": [_m("J1", "1"), _m("U1", "1", "VIN", "power_in")],
            "VSS": [_m("J1", "2"), _m("U1", "2", "GND", "power_in"),
                    _m("R2", "2")],
            "/A": [_m("R1", "2"), _m("R2", "1")],
            "/CE_EN": [_m("U1", "3", "CE", "input"), _m("R1", "1")]}
    comps = {"U1": {"value": "AP2112K-3.3"}, "J1": {"value": "x"},
             "R1": {"value": "0"}, "R2": {"value": "0"}}

    def run(nets):
        return [f for f in pc.findings({"components": comps, "nets": nets},
                                       rails, lambda n: n.upper() == "GND")[0]
                if f["contract"] == "enable_bare"]
    fs = run(nets)
    assert [(f["kind"], f["net"]) for f in fs] == [("pin_tied", "/CE_EN")]
    assert "(joined to 'VSS')" in fs[0]["msg"], fs[0]["msg"]
    # the pin on the 0 V rail itself, joined by a 0 R to /A: no join named
    nets = {"+5V": [_m("J1", "1"), _m("U1", "1", "VIN", "power_in")],
            "VSS": [_m("J1", "2"), _m("U1", "2", "GND", "power_in"),
                    _m("U1", "3", "CE", "input"), _m("R1", "1")],
            "/A": [_m("R1", "2"), _m("R2", "1")],
            "/B": [_m("R2", "2")]}
    fs = run(nets)
    assert [(f["kind"], f["net"]) for f in fs] == [("pin_tied", "VSS")]
    assert "joined" not in fs[0]["msg"], fs[0]["msg"]


def test_bare_oe_of_a_module_tied_to_ground_is_named_as_info():
    # a module keeps the not_tied info as it keeps the level rules
    nets = {"+3V3": [_m("U1", "1", "VCC", "power_in")],
            "GND": [_m("U1", "2", "GND", "power_in"),
                    _m("U1", "3", "OE", "input")]}
    parsed = {"components": {"U1": {"value": "x", "footprint": "",
                                    "libsource": ("", "breakout_level")}},
              "nets": nets}
    fs, _ = pc.findings(parsed, RAILS, lambda n: n.upper() == "GND")
    assert [(f["kind"], f["severity"], f["contract"]) for f in fs] == [
        ("pin_tied", "info", "enable_bare@module")]
    assert "not judged" in fs[0]["msg"]


def test_bare_ce_tied_to_ground_under_a_pin_states_row_is_left_to_it():
    # a pin a datasheet row judges is skipped, info note included
    nets = _ldo("GND")
    nets["GND"][-1]["pinfunction"] = "CE"
    refs = {m["ref"] for ms in nets.values() for m in ms}
    parsed = {"components": {r: {"value": "x"} for r in refs}, "nets": nets}
    fs, _ = pc.findings(parsed, RAILS, lambda n: n.upper() == "GND",
                        {("U1", "3")})
    assert fs == []


def test_bare_ce_is_its_own_contract_and_overbar_ce_stays_active_low():
    assert pc.classify("CE", "19")[0] == "enable_bare"
    assert pc.classify("OE", "1")[0] == "enable_bare"
    assert pc.classify("~{CE}", "22")[0] == "enable_low"
    assert pc.classify("EN", "3")[0] == "enable_high"


def test_stm32_boot0_through_a_resistor_to_a_jumper_is_external():
    # BOOT0 via 10k to the middle pin of a 3-pin header between +3V3 and
    # GND: the user picks the level with a jumper
    comps, nets = _strap("STM32H743IITx", "166", "BOOT0", "+3V3", "input")
    nets["+3V3"] = [m for m in nets["+3V3"] if m["ref"] != "R1"]
    comps["J9"] = "Conn_01x03"
    nets["/JMP"] = [_m("R1", "2"), _m("J9", "2")]
    nets["+3V3"].append(_m("J9", "1"))
    nets["GND"].append(_m("J9", "3"))
    assert _audit(comps, nets)[0] == []


def _boot0_to(far_members, comps_extra):
    comps, nets = _strap("STM32H743IITx", "166", "BOOT0", "+3V3", "input")
    nets["+3V3"] = [m for m in nets["+3V3"] if m["ref"] != "R1"]
    comps.update(comps_extra)
    nets["/FAR"] = [_m("R1", "2")] + far_members
    return comps, nets


def test_boot0_one_sided_jumper_pulled_jumper_or_crystal_is_found():
    # one-sided: a 2-pin jumper to +3V3, BOOT0 floats with it off
    comps, nets = _boot0_to([_m("J9", "1")], {"J9": "Conn_01x02"})
    nets["+3V3"].append(_m("J9", "2"))
    assert [h["pin"] for h in _audit(comps, nets)[0]] == ["BOOT0"]
    # a selector whose net has a pull-up of its own sits high
    comps, nets = _boot0_to([_m("J9", "2"), _m("R2", "1")],
                            {"J9": "Conn_01x03", "R2": "1k"})
    nets["+3V3"] += [_m("J9", "1"), _m("R2", "2")]
    nets["GND"].append(_m("J9", "3"))
    assert [h["pin"] for h in _audit(comps, nets)[0]] == ["BOOT0"]
    # X1 is a crystal here, not a header
    comps, nets = _boot0_to([_m("X1", "1")], {"X1": "8MHz"})
    nets["GND"].append(_m("X1", "2"))
    assert [h["pin"] for h in _audit(comps, nets)[0]] == ["BOOT0"]


def test_comparator_enable_on_another_rail_is_not_judged():
    # an LM66100-style CE compares against VIN: ~CE on the battery rail,
    # VIN on VBUS, picks VBUS when it is the higher one
    nets = {"VBUS": [_m("J1", "1"), _m("U1", "1", "VIN", "power_in")],
            "VBAT": [_m("J2", "1"), _m("U1", "3", "~{CE}", "input")],
            "GND": [_m("J1", "2"), _m("U1", "2", "GND", "power_in")],
            "+VSYS": [_m("U1", "6", "VOUT", "power_out")]}
    assert _find(nets, {"U1": "LM66100DCK"}) == []
    # on its own input rail it is off for good: a finding
    nets["VIN"] = nets.pop("VBUS")
    nets["VIN"].append(nets.pop("VBAT")[1])
    fs = _find(nets, {"U1": "LM66100DCK"})
    assert [(f["refs"], f["severity"]) for f in fs] == [(["U1"], "error")]


def test_active_low_enable_on_a_rail_not_its_own_is_not_judged():
    # deliberate: an ~EN on another rail may be a comparator enable, so
    # a load switch fed from +5V with ~EN on +3V3 goes unjudged too
    nets = {"+5V": [_m("J1", "1"), _m("U1", "1", "VIN", "power_in")],
            "+3V3": [_m("U2", "5", "VOUT", "power_out"),
                     _m("U1", "3", "~{EN}", "input")],
            "GND": [_m("J1", "2"), _m("U1", "2", "GND", "power_in")]}
    assert _find(nets) == []

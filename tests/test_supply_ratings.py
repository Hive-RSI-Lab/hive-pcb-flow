"""netlist_audit's rule 39 (#1691): each IC supply pin against the rating
reference/supply_ratings.yaml cites for it.

Known answer: a 3.3 V-only part's VCC moved to the +5V net is an abs_max
error naming that pin; the board as drawn gives none. Above the top of the
recommended range but within the absolute maximum is a warning; a row the
datasheet hasn't confirmed only reaches not_judged."""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import netlist_audit  # noqa: E402


def _m(ref, pin, func="", ptype="passive"):
    return {"ref": ref, "pin": pin, "pintype": ptype, "pinfunction": func}


def _audit(comps, nets, rows=None, constraints=None,
           kinds=("abs_max", "abs_max_margin")):
    parsed = {"components": {r: {"value": v, "footprint": "",
                                 "libsource": ("", lib)}
                             for r, (v, lib) in comps.items()},
              "nets": nets}
    kw = {} if rows is None else {"supply_ratings": rows}
    viol, facts = netlist_audit.audit(parsed, constraints or {}, None,
                                      pin_requirements=[], pin_states=[],
                                      **kw)
    return [x for x in viol if x["kind"] in kinds], facts


def _flash(vcc_net="+3V3", value="W25Q128JVSIQ", lib="W25Q128JVS"):
    """U1 an SPI flash, its VCC (pin 8) and HOLD (pin 7) on VCC_NET; U2
    the 3.3 V regulator; +5V from the USB connector's regulator input."""
    comps = {"U1": (value, lib), "U2": ("AP2112K-3.3", "AP2112K-3.3")}
    nets = {"+5V": [_m("U2", "1", "VIN", "power_in")],
            "+3V3": [_m("U2", "5", "VOUT", "power_out")],
            "GND": [_m("U1", "4", "GND", "power_in"),
                    _m("U2", "2", "GND", "power_in")]}
    nets[vcc_net] = nets[vcc_net] + [
        _m("U1", "8", "VCC", "power_in"),
        _m("U1", "7", "~{HOLD}/IO3", "bidirectional")]
    return comps, nets


def test_flash_on_its_rail_is_quiet():
    hits, facts = _audit(*_flash())
    assert hits == []
    assert facts["supply_pins_judged"] == 1


def test_flash_vcc_on_5v_is_an_error_naming_the_pin():
    hits, facts = _audit(*_flash("+5V"))
    assert len(hits) == 1
    h = hits[0]
    assert h["severity"] == "error" and h["refs"] == ["U1"]
    assert h["at"] == ["U1.8"] and h["net"] == "+5V"
    assert h["volts"] == 5.0 and h["limit_v"] == 4.6
    assert "4.6 V absolute maximum" in h["msg"] and "W25Q128JV" in h["msg"]
    assert facts["supply_pins_judged"] == 1


def test_symbol_alone_does_not_pick_the_row():
    # a part drawn on another part's symbol keeps its own Value: a 5 V
    # part on the W25Q128JV symbol is not judged as a W25Q128JV
    hits, facts = _audit(*_flash("+5V", value="AT25SF128A"))
    assert hits == [] and facts["supply_pins_judged"] == 0
    # with no Value the symbol name stands in
    hits, _ = _audit(*_flash("+5V", value=""))
    assert [h["at"] for h in hits] == [["U1.8"]]


def test_constraints_voltages_name_the_rail():
    comps, nets = _flash()
    nets["VMEM"] = nets.pop("+3V3")
    hits, facts = _audit(comps, nets, constraints={
        "voltages": [{"net": "VMEM", "voltage": 5.0}]})
    assert [h["severity"] for h in hits] == ["error"]
    hits, facts = _audit(comps, nets)
    assert hits == [] and facts["supply_pins_judged"] == 0


def _codec(dvdd="+1V8", iovdd="+3V3"):
    """A TLV320AIC3104: AVDD and both DRVDDs on +3V3, its core on DVDD,
    its I/O on IOVDD."""
    comps = {"U3": ("TLV320AIC3104IRHBR", "TLV320AIC3104")}
    nets = {"+3V3": [_m("U3", "9", "AVDD", "power_in"),
                     _m("U3", "10", "DRVDD_1", "power_in"),
                     _m("U3", "11", "DRVDD_2", "power_in")],
            "+1V8": [], "+2V2": [], "GND": [_m("U3", "1", "AVSS")]}
    nets[dvdd].append(_m("U3", "20", "DVDD", "power_in"))
    nets[iovdd].append(_m("U3", "21", "IOVDD", "power_in"))
    return comps, nets


def test_codec_as_drawn_is_quiet():
    hits, facts = _audit(*_codec())
    assert hits == [] and facts["supply_pins_judged"] == 5


def test_codec_core_on_3v3_is_an_error():
    hits, _ = _audit(*_codec(dvdd="+3V3"))
    assert [(h["severity"], h["at"], h["limit_v"]) for h in hits] == [
        ("error", ["U3.20"], 2.5)]


def test_codec_core_above_its_range_is_a_warning():
    hits, _ = _audit(*_codec(dvdd="+2V2"))
    assert [(h["severity"], h["at"], h["limit_v"]) for h in hits] == [
        ("warning", ["U3.20"], 1.95)]
    assert "recommended operating range" in hits[0]["msg"]
    assert "absolute maximum 2.5 V" in hits[0]["msg"]


def test_pins_of_one_row_on_one_rail_make_one_finding():
    comps, nets = _codec(iovdd="+1V8")
    nets["+5V"] = nets.pop("+3V3")
    hits, _ = _audit(comps, nets)
    assert len(hits) == 1
    assert hits[0]["at"] == ["U3.9", "U3.10", "U3.11"]
    assert "AVDD/DRVDD_1/DRVDD_2" in hits[0]["msg"]


def test_unverified_row_is_not_judged():
    rows = [{"mpn": "X", "match": "^W25Q128JV", "pins": "^VCC$",
             "abs_max": 4.6, "source": "drafted", "verified": False}]
    hits, facts = _audit(*_flash("+5V"), rows=rows)
    assert hits == []
    assert any(n.startswith("abs_max (error) on +5V")
               for n in facts["not_judged"])
    # a pin only a drafted row covers isn't counted as judged
    assert facts["supply_pins_judged"] == 0


def test_verified_row_wins_over_a_drafted_one_listed_first():
    good = {"mpn": "W25Q128JV", "match": "^W25Q128JV", "pins": "^VCC$",
            "abs_max": 4.6, "source": "ds", "verified": True}
    drafted = dict(good, mpn="draft", abs_max=6.0, verified=False)
    hits, facts = _audit(*_flash("+5V"), rows=[drafted, good])
    assert [(h["severity"], h["part"]) for h in hits] == [
        ("error", "W25Q128JV")]
    assert facts["supply_pins_judged"] == 1


def test_combined_pin_name_is_split():
    comps, nets = _flash("+5V")
    nets["+5V"][1]["pinfunction"] = "VDD/VCC"
    hits, _ = _audit(comps, nets)
    assert [h["at"] for h in hits] == [["U1.8"]]
    assert "pin 8" in hits[0]["msg"] and "VCC" in hits[0]["msg"]


def test_rail_named_with_two_voltages_is_not_judged():
    comps, nets = _flash()
    nets["VBAT_3V0_4V2"] = nets.pop("+3V3")
    hits, facts = _audit(comps, nets)
    assert hits == [] and facts["supply_pins_judged"] == 0
    assert any("VBAT_3V0_4V2" in n and "two voltages" in n
               for n in facts["not_judged"])
    # constraints that state the rail's volts settle it
    hits, facts = _audit(comps, nets, constraints={
        "voltages": [{"net": "VBAT_3V0_4V2", "voltage": 4.2}]})
    assert hits == [] and facts["supply_pins_judged"] == 1
    hits, _ = _audit(comps, nets, constraints={
        "voltages": [{"net": "VBAT_3V0_4V2", "voltage": 5.0}]})
    assert [h["severity"] for h in hits] == ["error"]


def test_part_with_ground_off_0v_is_not_judged():
    # U1's GND on a -5V rail: +5V is then 10 V across it, not 5 V; the
    # rule doesn't guess, it reports the part as not judged
    comps, nets = _flash("+5V")
    nets["GND"] = [m for m in nets["GND"] if m["ref"] != "U1"]
    nets["-5V"] = [_m("U1", "4", "GND", "power_in")]
    hits, facts = _audit(comps, nets)
    assert hits == [] and facts["supply_pins_judged"] == 0
    assert any("U1" in n and "GND (pin 4) on '-5V'" in n
               for n in facts["not_judged"])
    # an analog ground by its own name is still 0 V
    comps, nets = _flash("+5V")
    nets["AGND"] = [m for m in nets.pop("GND") if m["ref"] == "U1"]
    hits, _ = _audit(comps, nets)
    assert [h["severity"] for h in hits] == ["error"]


def test_heat_pad_off_ground_does_not_hide_the_part():
    # a floating heat pad beside a GND pin on 0 V: still judged
    comps, nets = _flash("+5V")
    nets["unconnected-(U1-EP-Pad9)"] = [_m("U1", "9", "EP")]
    hits, facts = _audit(comps, nets)
    assert [h["at"] for h in hits] == [["U1.8"]]
    assert not any("U1" in n for n in facts.get("not_judged", []))
    # on its own rail the same part is quiet
    comps, nets = _flash()
    nets["unconnected-(U1-EP-Pad9)"] = [_m("U1", "9", "EP")]
    assert _audit(comps, nets)[0] == []
    # the pad is the part's only ground pin: not judged
    comps, nets = _flash("+5V")
    nets["GND"] = [m for m in nets["GND"] if m["ref"] != "U1"]
    nets["-5V"] = [_m("U1", "9", "EP", "power_in")]
    hits, facts = _audit(comps, nets)
    assert hits == []
    assert any("EP (pin 9) on '-5V'" in n for n in facts["not_judged"])


def test_pin_with_no_absolute_maximum_is_judged_by_its_range():
    # the RP2040 datasheet gives DVDD a 1.16 V top of range and no
    # absolute maximum; IOVDD has both
    def mcu(dvdd):
        nets = {"+3V3": [_m("U1", "1", "IOVDD", "power_in")],
                "+1V1": [_m("U1", "45", "VREG_VOUT", "power_out")],
                "GND": [_m("U1", "57", "GND", "power_in")]}
        nets[dvdd].append(_m("U1", "23", "DVDD", "power_in"))
        return {"U1": ("RP2040", "RP2040")}, nets

    hits, facts = _audit(*mcu("+1V1"))
    assert hits == [] and facts["supply_pins_judged"] == 2
    hits, _ = _audit(*mcu("+3V3"))
    assert [(h["severity"], h["at"], h["limit_v"]) for h in hits] == [
        ("warning", ["U1.23"], 1.16)]
    assert "gives no absolute maximum" in hits[0]["msg"]


def test_max_iig_is_not_read_as_max_ii():
    # the MAX IIG/IIZ core is 1.8 V (2.4 V at most): the MAX II row's
    # 4.6 V must not pass one on 3V3 as fine, or fail a MAX II on 3V3
    rows = netlist_audit.load_supply_ratings()
    epm = [r for r in rows if r["match"].startswith("^EPM")]
    for val in ("EPM240T100C5N", "EPM1270T144C5", "EPM2210F324I5"):
        assert any(re.search(r["match"], val, re.I) for r in epm), val
    for val in ("EPM240GT100C5", "EPM570ZM100C7", "EPM1270GF256"):
        assert not any(re.search(r["match"], val, re.I) for r in epm), val


def test_codec_row_is_only_the_3104():
    rows = netlist_audit.load_supply_ratings()
    tlv = [r for r in rows if "TLV320" in r["match"]]
    assert tlv and all(re.search(r["match"], "TLV320AIC3104IRHBR")
                       for r in tlv)
    assert not any(re.search(r["match"], v) for r in tlv
                   for v in ("TLV320AIC3100IRHBR", "TLV320AIC3101IRHB"))


def test_every_row_is_cited_and_verified():
    rows = netlist_audit.load_supply_ratings()
    assert len(rows) >= 25
    for r in rows:
        assert r["verified"] is True and r["cite"], r["mpn"]
        # a datasheet may give a pin no absolute maximum (RP2040 DVDD)
        assert "abs_max" in r or "rec_max" in r, r["mpn"]
        if "abs_max" in r:
            assert float(r["abs_max"]) >= float(r.get("rec_max") or 0)
        cited = {f for c in r["cite"] for f in c["fields"]}
        assert ("abs_max" in cited) == ("abs_max" in r), r["mpn"]
        assert ("rec_max" in cited) == ("rec_max" in r), r["mpn"]


def test_golden_mutant_fires_and_its_twin_is_quiet(tmp_path):
    """netlist_audit_signal.yaml's supply-flash-on-vbus on usbbuck4: the
    planted netlist is caught, the twin with VCC on +3V3 and the board as
    it is are quiet."""
    import importlib
    sys.path.insert(0, str(REPO / "tests" / "golden" / "mutations"))
    mod = importlib.import_module("supply_flash_on_vbus")
    for fault in (True, False):
        p = tmp_path / f"m-{fault}.net"
        p.write_text(mod.netlist(fault), encoding="utf-8")
        payload, _ = netlist_audit.run_audit(p, None, None, None)
        hits = [(v["severity"], v["refs"]) for v in payload["violations"]
                if v["kind"] == "abs_max"]
        assert hits == ([("error", ["U91"])] if fault else []), fault
        assert payload["supply_pins_judged"] == 1
    base = REPO / "tests" / "golden" / "netlist" / "usbbuck4.net"
    payload, _ = netlist_audit.run_audit(base, None, None, None)
    assert [v for v in payload["violations"] if v["kind"] == "abs_max"] == []


def _row(abs_max, rec_max=None):
    r = {"mpn": "W25Q128JV", "match": "^W25Q128JV", "pins": "^VCC$",
         "abs_max": abs_max, "source": "ds", "verified": True}
    if rec_max is not None:
        r["rec_max"] = rec_max
    return [r]


def test_under_5pct_headroom_on_a_named_rail_is_a_warning():
    # #1748: 5.2 V absolute maximum on a +5V named for 5.0 V: 4 % headroom
    hits, facts = _audit(*_flash("+5V"), rows=_row(5.2))
    assert [(h["severity"], h["kind"], h["at"], h["limit_v"])
            for h in hits] == [("warning", "abs_max_margin", ["U1.8"], 5.2)]
    assert ("only 4.0% of the rail under the 5.2 V absolute maximum"
            in hits[0]["msg"])
    assert "above the volts its name gives" in hits[0]["msg"]
    assert facts["supply_pins_judged"] == 1
    # 10 % headroom (5.5 V on 5 V) is quiet
    hits, _ = _audit(*_flash("+5V"), rows=_row(5.5))
    assert hits == []


def test_headroom_is_not_judged_where_a_recommended_range_is_given():
    # the datasheet's recommended range says where the part may run
    hits, _ = _audit(*_flash("+5V"), rows=_row(5.2, rec_max=5.0))
    assert hits == []
    hits, _ = _audit(*_flash("+5V"), rows=_row(5.2, rec_max=4.9))
    assert [h["severity"] for h in hits] == ["warning"]
    assert "recommended operating range" in hits[0]["msg"]


def test_stated_worst_case_is_what_is_judged():
    # a constraints `voltages` figure is the rail's worst case
    # (reference/constraints_schema.md): a Type-C VBUS at 5.5 V
    comps, nets = _flash("+5V")
    nets["VBUS"] = nets.pop("+5V")
    vbus = {"voltages": [{"net": "VBUS", "voltage": 5.5}]}
    hits, _ = _audit(comps, nets, rows=_row(5.2), constraints=vbus)
    assert [h["severity"] for h in hits] == ["error"]
    hits, _ = _audit(comps, nets, rows=_row(5.6), constraints=vbus)
    assert [h["severity"] for h in hits] == ["warning"]
    assert "constraints `voltages` give it that" in hits[0]["msg"]
    assert "state that in its `max`" in hits[0]["msg"]
    assert "only 1.8% of the rail" in hits[0]["msg"]
    hits, _ = _audit(comps, nets, rows=_row(6.0), constraints=vbus)
    assert hits == []


def test_headroom_edges():
    # exactly 5 % of the rail is enough: 5.25 V on +5V, 3.465 V on +3V3
    assert _audit(*_flash("+5V"), rows=_row(5.25))[0] == []
    assert _audit(*_flash("+3V3"), rows=_row(3.465))[0] == []
    # an absolute maximum equal to the rail is a margin warning, not over
    hits, _ = _audit(*_flash("+3V3"), rows=_row(3.3))
    assert [(h["kind"], h["severity"]) for h in hits] == [
        ("abs_max_margin", "warning")]
    assert "only 0.0% of the rail" in hits[0]["msg"]
    # a row with a recommended range within 5 % of its maximum (an ECP5
    # VCCIO: 3.465 V recommended, 3.63 V absolute) on a rail stated at the
    # top of that range is quiet
    comps, nets = _flash("+3V3")
    stated = {"voltages": [{"net": "+3V3", "voltage": 3.465}]}
    assert _audit(comps, nets, rows=_row(3.63, rec_max=3.465),
                  constraints=stated)[0] == []


def test_headroom_from_an_unverified_row_is_not_judged():
    row = _row(5.2)
    row[0]["verified"] = False
    hits, facts = _audit(*_flash("+5V"), rows=row)
    assert hits == []
    assert any(n.startswith("abs_max_margin (warning) on +5V")
               for n in facts["not_judged"]), facts["not_judged"]


def test_margin_kind_is_not_the_seeded_bench_abs_max_catch():
    # a margin warning is its own kind, so the seeded bench's
    # supply_overvoltage class doesn't count it as a catch
    import seeded_bench
    hits, _ = _audit(*_flash("+5V"), rows=_row(5.2))
    assert hits[0]["kind"] == "abs_max_margin"
    assert "abs_max_margin" not in seeded_bench.CLASS_KINDS[
        "supply_overvoltage"]


def _on(net, comps_nets=None):
    """_flash with U1's VCC on NET in place of +5V."""
    comps, nets = comps_nets or _flash("+5V")
    nets[net] = nets.pop("+5V")
    return comps, nets


def test_unstated_usb_vbus_is_judged_at_5v5():
    # #1761: a USB VBUS nothing states is judged at the most USB allows at
    # the connector, 5.5 V: a 5.5 V absolute maximum has no room left
    for net in ("VBUS", "+VBUS", "USB_VBUS", "VBUS_J1", "VBUS_5V", "VUSB",
                "V_USB", "/power/VBUS"):
        hits, facts = _audit(*_on(net), rows=_row(5.5))
        assert [(h["kind"], h["volts"]) for h in hits] == [
            ("abs_max_margin", 5.5)], net
        assert ("the most a default 5 V USB 2.0/3.x VBUS reaches at the "
                "connector" in hits[0]["msg"])
        assert "too little is left for a power-up overshoot" in hits[0]["msg"]
        assert "state it in constraints `voltages`" in hits[0]["msg"]
        assert facts["supply_pins_judged"] == 1
    # a 6 V part has its 5 %, and a 5.2 V one is over
    assert _audit(*_on("VBUS"), rows=_row(6.0))[0] == []
    hits, _ = _audit(*_on("VBUS"), rows=_row(5.2))
    assert [(h["kind"], h["severity"]) for h in hits] == [("abs_max", "error")]


def test_usb_signal_and_other_volts_nets_are_not_vbus():
    # a signal about VBUS, a USB PD rail and a net that only contains the
    # letters are not judged at 5.5 V
    for net in ("VBUS_SENSE", "VBUS_DET", "VBUS_EN", "VBUS_20V", "VBUS1",
                "NVBUS_X", "VUSBX", "DRVVBUS", "NVBUS", "USB_DRVVBUS",
                "VBUS_OC", "VBUS_FLG", "VBUS_VALID", "VBUS_ON", "VBUS_N",
                "VBUS_GATE", "VBUS_DISCH", "VBUS_LED", "Net-(U3-VBUS_DET)",
                "Net-(J1-CC1)", "unconnected-(J6-VBUS-PadA4)",
                "unconnected-(U5-VBUS-Pad40)", "/usb/unconnected-(J2-VBUS-Pad1)"):
        assert not netlist_audit._usb_supply_net(net), net
    for net in ("VBUS", "VBUS_IN", "USB1_VBUS", "VUSB", "V_USB_IN", "+5V_VBUS",
                "VBUS_5.0V", "VBUS_5V0", "Net-(J1-VBUS)",
                "Net-(J1-VBUS-PadA4)", "/usb/Net-(J2-VBUS-PadB9)",
                "USB-VBUS"):
        assert netlist_audit._usb_supply_net(net), net
    hits, facts = _audit(*_on("VBUS_SENSE"), rows=_row(5.2))
    assert hits == [] and facts["supply_pins_judged"] == 0
    hits, facts = _audit(*_on("unconnected-(U1-VBUS-Pad1)"), rows=_row(5.2))
    assert hits == []


def test_stated_vbus_keeps_its_voltage_and_max_raises_it():
    comps, nets = _on("VBUS")
    # an entry is the board's word: 5.0 V leaves a 5.5 V part its room
    at5 = {"voltages": [{"net": "VBUS", "voltage": 5.0}]}
    assert _audit(comps, nets, rows=_row(5.5), constraints=at5)[0] == []
    # its `max` is what the rating rules judge
    top = {"voltages": [{"net": "VBUS", "voltage": 5.0, "max": 5.4}]}
    hits, _ = _audit(comps, nets, rows=_row(5.5), constraints=top)
    assert [(h["kind"], h["volts"]) for h in hits] == [("abs_max_margin", 5.4)]
    assert "its `max` in constraints `voltages`" in hits[0]["msg"]
    hits, _ = _audit(comps, nets, rows=_row(5.3), constraints=top)
    assert [h["kind"] for h in hits] == ["abs_max"]
    # a `max` under the entry's voltage changes nothing
    low = {"voltages": [{"net": "VBUS", "voltage": 5.0, "max": 4.0}]}
    assert _audit(comps, nets, rows=_row(5.5), constraints=low)[0] == []
    # a stated VBUS figure is what is judged, recommended range included
    hits, _ = _audit(comps, nets, rows=_row(6.0, rec_max=5.25),
                     constraints=at5)
    assert hits == []
    hits, _ = _audit(comps, nets, rows=_row(6.0, rec_max=5.25))
    assert [(h["severity"], h["volts"]) for h in hits] == [("warning", 5.5)]
    assert "recommended operating range" in hits[0]["msg"]
    # on any rail, not only USB
    comps, nets = _flash("+5V")
    p5 = {"voltages": [{"net": "+5V", "voltage": 5.0, "max": 5.25}]}
    hits, _ = _audit(comps, nets, rows=_row(5.25), constraints=p5)
    assert [(h["kind"], h["volts"]) for h in hits] == [("abs_max_margin", 5.25)]


def test_worst_case_is_for_the_rating_rules_only():
    # the sims and the other rules keep the nominal figure: _rail_volts
    # is unchanged, and _rating_rail_volts says why it raised each rail
    _, nets = _on("VBUS")
    cons = {"voltages": [{"net": "+3V3", "voltage": 3.3, "max": 3.6}]}
    rails = netlist_audit._rail_volts(cons, nets)
    assert (rails["VBUS"], rails["+3V3"]) == (5.0, 3.3)
    out, why = netlist_audit._rating_rail_volts(cons, nets, rails)
    assert (out["VBUS"], out["+3V3"]) == (5.5, 3.6)
    assert why == {"VBUS": "usb", "+3V3": "max"}
    # bool and text `max` are not numbers
    for bad in (True, "6"):
        c = {"voltages": [{"net": "+3V3", "voltage": 3.3, "max": bad}]}
        assert netlist_audit._rating_rail_volts(c, nets, rails)[0]["+3V3"] == 3.3

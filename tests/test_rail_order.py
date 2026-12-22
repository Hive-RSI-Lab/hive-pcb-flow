"""netlist_audit rules 42 and 43 (lib/rail_order.py): a power TVS ahead of
the input fuse, and a filter capacitor straight on an off-board analog
output. The four fixtures are two bench boards' netlists as they stood
before and after the fix their first schematic review asked for."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
for p in ("scripts", "scripts/lib", "tests/golden", "tests/golden/mutations"):
    sys.path.insert(0, str(REPO / p))

import netlist_audit  # noqa: E402

FIX = REPO / "tests" / "fixtures" / "netlist"
KINDS = ("clamp_before_fuse", "cap_on_analog_pin")


def _m(ref, pin, func="", ptype="passive"):
    return {"ref": ref, "pin": pin, "pintype": ptype, "pinfunction": func}


def _audit(comps, nets):
    rows = {r: ({"value": v} if isinstance(v, str) else dict(v))
            for r, v in comps.items()}
    for r in rows.values():
        r.setdefault("libsource", ("", ""))
    viol, facts = netlist_audit.audit({"components": rows, "nets": nets},
                                      {}, None)[:2]
    return [v for v in viol if v["kind"] in KINDS], facts


def _file(path):
    viol, facts = netlist_audit.audit(
        netlist_audit.parse_netlist(path),
        {}, None)[:2]
    return [v for v in viol if v["kind"] in KINDS], facts


@pytest.mark.parametrize("board, kind, refs, fact", [
    ("usbc_ldo_tvs", "clamp_before_fuse", {"D1", "F1", "J1"},
     "input_fuses_checked"),
    ("ntc_front_adc_cap", "cap_on_analog_pin", {"C2", "J2"},
     "offboard_analog_outputs_checked"),
])
def test_bench_boards_flag_before_the_fix_and_pass_after(board, kind, refs,
                                                         fact):
    before, _ = _file(FIX / f"{board}_before.net")
    assert [(v["kind"], set(v["refs"])) for v in before] == [(kind, refs)]
    assert before[0]["severity"] == "warning"
    after, facts = _file(FIX / f"{board}_after.net")
    assert after == []
    assert facts[fact] == 1, "quiet because it was judged, not skipped"


def _fused(tvs="near", part="SMAJ5.0A", name="/DC_IN", far=(), near=(),
           comps=None):
    c = {"J1": "Conn_01x02", "F1": "1A", "D1": part, "U1": "AMS1117-3.3"}
    c.update(comps or {})
    a = [_m("J1", "1"), _m("F1", "1"), *near]
    b = [_m("F1", "2"), _m("U1", "1", "VIN", "power_in"), *far]
    (a if tvs == "near" else b).append(_m("D1", "1", "K"))
    return c, {name: a, "/FUSED": b,
               "GND": [_m("J1", "2"), _m("D1", "2", "A"),
                       _m("U1", "2", "GND", "power_in")]}


def test_tvs_ahead_of_the_input_fuse_names_the_net_to_move_it_to():
    viol, facts = _audit(*_fused())
    assert [v["kind"] for v in viol] == ["clamp_before_fuse"]
    assert "'/FUSED'" in viol[0]["msg"]
    assert facts["input_fuses_checked"] == 1


def test_tvs_behind_the_fuse_is_quiet():
    viol, facts = _audit(*_fused("far"))
    assert viol == [] and facts["input_fuses_checked"] == 1


def test_an_esd_array_stays_at_the_connector():
    viol, facts = _audit(*_fused(part="PESD5V0S1BL TVS"))
    assert viol == [] and facts["input_fuses_checked"] == 1


def test_a_tvs_not_fitted_is_quiet():
    c, n = _fused()
    c["D1"] = {"value": "SMAJ5.0A", "dnp": True}
    assert _audit(c, n)[0] == []


def test_an_output_port_is_not_judged():
    """A regulator behind the fuse: the port is an output, and its TVS
    belongs at the connector."""
    viol, facts = _audit(*_fused(
        far=[_m("U2", "3", "VOUT", "power_out")], comps={"U2": "LM7805"}))
    assert viol == [] and facts["input_fuses_checked"] == 0


def test_a_pd_controller_fed_ahead_of_the_fuse_is_not_judged():
    """reference/interfaces/usbc-pd-sink.md's protection order."""
    viol, facts = _audit(*_fused(
        near=[_m("U3", "1", "VHV", "power_in")], comps={"U3": "CH224K"}))
    assert viol == [] and facts["input_fuses_checked"] == 0


@pytest.mark.parametrize("name, judged", [("/DC_IN", 1), ("/PORT_A", 0)])
def test_a_connector_on_both_sides_needs_an_input_name(name, judged):
    viol, facts = _audit(*_fused(name=name, far=[_m("J2", "1")],
                                 comps={"J2": "Conn_01x02"}))
    assert len(viol) == facts["input_fuses_checked"] == judged


def test_a_pd_controller_behind_a_dropper_is_not_judged():
    """The CH224K runs from VBUS through 1k."""
    c, n = _fused(name="VBUS", part="SMBJ24A", near=[_m("R1", "1")],
                  comps={"R1": "1k", "U3": "CH224K"})
    n["/PD_VDD"] = [_m("R1", "2"), _m("U3", "1", "VDD", "power_in")]
    viol, facts = _audit(c, n)
    assert viol == [] and facts["input_fuses_checked"] == 0


@pytest.mark.parametrize("on_cc, judged", [("R1", 1), ("U3", 0)])
def test_a_cc_pull_down_is_an_input_and_a_cc_controller_is_left_alone(
        on_cc, judged):
    """A CC pull-down settles it even with a connector on the far side."""
    c, n = _fused(name="VBUS", far=[_m("J2", "1")],
                  comps={"J2": "Conn", on_cc: "5.1k"})
    n["/CC1"] = [_m("J1", "A5", "CC1"), _m(on_cc, "1", "CC1")]
    n["GND"].append(_m(on_cc, "2"))
    viol, facts = _audit(c, n)
    assert len(viol) == facts["input_fuses_checked"] == judged


@pytest.mark.parametrize("case", ["no name", "host port", "output pin",
                                  "through a bead", "through a FET"])
def test_an_output_port_by_any_route_is_not_judged(case):
    name, far, comps, extra = "/VBUS", [], {}, {}
    if case == "no name":
        name = "/PORT_A"
    elif case == "host port":
        far, comps = [_m("J2", "1")], {"J2": "Conn_01x02"}
    elif case == "output pin":
        far, comps = [_m("U2", "1", "OUT", "output")], {"U2": "TPS2051"}
    else:
        ref = "FB1" if case == "through a bead" else "Q1"
        far, comps = [_m(ref, "1", "S")], {ref: "x", "U2": "LM7805"}
        extra = {"+5V": [_m(ref, "2", "D"),
                         _m("U2", "3", "VOUT", "power_out")]}
    c, n = _fused(name=name, far=far, comps=comps)
    viol, facts = _audit(c, {**n, **extra})
    assert viol == [] and facts["input_fuses_checked"] == 0


def _two_part(name, conn, ref, src, comps=None):
    """The fused net reaches `src` through `ref`; an LDO loads both."""
    c, n = _fused(name=name, far=[_m(ref, "1", "D")],
                  comps={"J1": conn, ref: "x", **(comps or {})})
    return c, {**n, "/SRC": [_m(ref, "2", "S"), *src]}


@pytest.mark.parametrize("name, conn, ref, src, comps, judged", [
    # a buck's output inductor, and a FET from the board's own input jack
    ("/PORT_A", "Barrel_Jack", "L1", [_m("U2", "2", "SW", "output")],
     {"U2": "TPS54331"}, 0),
    ("/VIN", "Conn", "L1", [_m("U2", "2", "SW", "passive")],
     {"U2": "TPS54331"}, 0),
    ("/PORT_A", "Barrel_Jack", "Q1", [_m("J2", "1")],
     {"J2": "Barrel_Jack"}, 0),
    ("/12V_OUT", "Barrel_Jack", "R9", [], {"R9": "10k"}, 0),
    # a USB host port one part away from the board's input
    ("/USB_VBUS", "USB_A", "FB1", [_m("J2", "1")], {"J2": "Conn"}, 0),
    ("/USB_VBUS", "USB_A", "Q1", [_m("J2", "1")], {"J2": "Conn"}, 0),
    # inputs: a boost and an LC filter, and a FET ahead of a load header
    ("/VIN", "Conn", "L1", [_m("U1", "5", "SW", "output")], {}, 1),
    ("/VIN", "Conn", "L1", [_m("U2", "1", "VIN", "power_in")],
     {"U2": "TPS54331"}, 1),
    ("/PORT_A", "Barrel_Jack", "Q1", [_m("J2", "1")], {"J2": "Conn"}, 1),
])
def test_what_lies_one_part_behind_the_fuse_gives_the_direction(
        name, conn, ref, src, comps, judged):
    viol, facts = _audit(*_two_part(name, conn, ref, src, comps))
    assert len(viol) == facts["input_fuses_checked"] == judged


@pytest.mark.parametrize("ptype", ["output", "power_out", "passive"])
@pytest.mark.parametrize("ref", ["FB1", "Q1"])
def test_a_host_port_fed_by_this_boards_buck_is_not_judged(ref, ptype):
    c, n = _two_part("/USB_VBUS", "USB_A", ref, [
        _m("L1", "2"), _m("U3", "1", "VIN", "power_in")],
        {"L1": "10uH", "U2": "TPS54331", "U3": "AMS1117-3.3"})
    n["/SW"] = [_m("L1", "1"), _m("U2", "8", "PH", ptype)]
    n["/VBAT"] = [_m("U2", "2", "VIN", "power_in")]
    viol, facts = _audit(c, n)
    assert viol == [] and facts["input_fuses_checked"] == 0


def test_a_host_port_fed_by_this_boards_boost_is_not_judged():
    c, n = _fused(name="/USB_VBUS", far=[_m("D3", "1", "K")],
                  comps={"J1": "USB_A", "D3": "SS34", "L1": "10uH",
                         "U2": "MT3608"})
    n["/SW"] = [_m("D3", "2", "A"), _m("L1", "2"), _m("U2", "1", "SW")]
    n["/BAT"] = [_m("L1", "1"), _m("U2", "5", "IN", "power_in")]
    viol, facts = _audit(c, n)
    assert viol == [] and facts["input_fuses_checked"] == 0


@pytest.mark.parametrize("coil", ["buck", "boost"])
def test_a_jack_a_fet_and_then_a_converter_is_an_input(coil):
    c, n = _two_part("/PORT_A", "Barrel_Jack", "Q1",
                     [_m("U2", "2", "VIN", "power_in")],
                     {"L1": "10uH", "U2": "converter"})
    n["/SW"] = [_m("L1", "1"), _m("U2", "8", "SW", "output")]
    n.setdefault("+3V3" if coil == "buck" else "/SRC", []).append(
        _m("L1", "2"))
    viol, facts = _audit(c, n)
    assert len(viol) == facts["input_fuses_checked"] == 1


@pytest.mark.parametrize("port,judged", [
    ("USB_A", 0), ("USB-AF-90", 0), ("USB A/F 90", 0), ("USB2.0_Type-A", 0),
    ("USB_A_Female", 0), ("USB_A_Plug", 1), ("USB-AM", 1), ("USB A/M", 1),
    ("USB_A_Male", 1), ("USB_B_Micro", 1), ("USB_C_Receptacle", 1)])
@pytest.mark.parametrize("ref", ["FB1", "Q1"])
def test_a_type_a_receptacle_is_an_output_and_a_plug_an_input(
        ref, port, judged):
    # the host port's 5 V comes from a jack two parts behind the fuse
    c, n = _two_part("/USB_VBUS", port, ref, [
        _m("U3", "3", "VIN", "power_in"), _m("Q2", "3", "S")],
        {"U3": "AMS1117-3.3", "Q2": "AO3401", "J2": "Barrel_Jack"})
    n["/JACK"] = [_m("Q2", "2", "D"), _m("J2", "1")]
    viol, facts = _audit(c, n)
    assert len(viol) == facts["input_fuses_checked"] == judged


def test_a_barrel_jack_and_a_regulator_past_a_bead_are_judged():
    c, n = _fused(name="/PORT_A", comps={"J1": "Barrel_Jack", "FB1": "600R"})
    vin = n["/FUSED"].pop(1)
    n["/FUSED"].append(_m("FB1", "1"))
    n["/VREG"] = [_m("FB1", "2"), vin]
    viol, facts = _audit(c, n)
    assert len(viol) == facts["input_fuses_checked"] == 1


def test_an_unfitted_controller_does_not_exempt_the_port():
    viol, _ = _audit(*_fused(near=[_m("U3", "1", "VHV", "power_in")],
                             comps={"U3": {"value": "CH224K", "dnp": True}}))
    assert len(viol) == 1


@pytest.mark.parametrize("part, hit", [
    *((p, 1) for p in ("D_TVS", "TVS_5V", "PTVS5V0S1UR", "1SMB5.0A",
                       "P4SMA6.8A", "SM8S24A", "SMLJ5.0A", "TDS2221PW")),
    ({"value": "SMAJ5.0A", "libsource": ("ESD_Protection", "SMAJ5.0A")}, 1),
    ("D_Schottky", 0)])
def test_tvs_names(part, hit):
    assert len(_audit(*_fused(part=part))[0]) == hit


def _aout(cap="4.7uF", feed="10k", series=False, extra=(), comps=None):
    c = {"J2": "Conn_01x03", "R1": "10k", "R2": feed, "C2": cap}
    c.update(comps or {})
    out = [_m("R2", "2"), _m("C2", "1"), *extra]
    nets = {"+3V3": [_m("J2", "1"), _m("R1", "1")],
            "GND": [_m("J2", "3"), _m("C2", "2")],
            "/SENSE": [_m("R1", "2"), _m("R2", "1")], "/AOUT": out}
    if series:
        c["R3"] = "1k"
        out.append(_m("R3", "1"))
        nets["/AOUT_HOST"] = [_m("R3", "2"), _m("J2", "2")]
    else:
        out.append(_m("J2", "2"))
    return c, nets


def test_cap_straight_on_the_host_pin_states_the_current():
    viol, facts = _audit(*_aout())
    assert [v["kind"] for v in viol] == ["cap_on_analog_pin"]
    assert viol[0]["injected_ma"] == pytest.approx(15.51)
    assert facts["offboard_analog_outputs_checked"] == 1


@pytest.mark.parametrize("kw", [{"cap": "1uF"}, {"cap": "100nF"},
                                {"series": True}])
def test_a_small_cap_or_a_series_resistor_is_quiet(kw):
    viol, facts = _audit(*_aout(**kw))
    assert viol == [] and facts["offboard_analog_outputs_checked"] == 1


def test_an_input_from_a_sensor_is_not_judged():
    """A pull to the rail (an NTC divider) or a reader on the net makes it
    this board's input."""
    c, n = _aout(comps={"R9": "10k"}, extra=[_m("R9", "1")])
    n["+3V3"].append(_m("R9", "2"))
    assert _audit(c, n)[1]["offboard_analog_outputs_checked"] == 0
    c, n = _aout(comps={"U5": "MCP3208"}, extra=[_m("U5", "1", "CH0",
                                                    "input")])
    assert _audit(c, n)[1]["offboard_analog_outputs_checked"] == 0


def _reader(ptype, rail_here=False):
    """The feed resistor ends at an IC pin instead of a divider."""
    c, n = _aout(comps={"U5": "MCP3208"})
    del c["R1"]
    n["+3V3"].pop()
    n["/SENSE"] = [_m("U5", "1", "CH0", ptype), _m("R2", "1")]
    if rail_here:
        c["U6"] = "AMS1117-3.3"
        n["+3V3"].append(_m("U6", "2", "VO", "power_out"))
    return c, n


@pytest.mark.parametrize("ptype, rail_here, judged", [
    ("input", False, 0), ("output", False, 1), ("output", True, 1),
    ("bidirectional", True, 0), ("bidirectional", False, 1)])
def test_a_signal_read_here_is_not_an_output(ptype, rail_here, judged):
    viol, facts = _audit(*_reader(ptype, rail_here))
    assert len(viol) == facts["offboard_analog_outputs_checked"] == judged
    if ptype == "bidirectional" and judged:
        assert "looks like" in viol[0]["msg"]


@pytest.mark.parametrize("ptype, judged", [("input", 0), ("output", 1)])
def test_a_two_stage_filter_is_followed_to_its_pin(ptype, judged):
    c, n = _reader(ptype)
    c.update(R4="1k", C4="100nF")
    n["/ADC"] = n["/SENSE"][:1] + [_m("R4", "2")]
    n["/SENSE"] = [_m("R2", "1"), _m("R4", "1"), _m("C4", "1")]
    n["GND"].append(_m("C4", "2"))
    viol, facts = _audit(c, n)
    assert len(viol) == facts["offboard_analog_outputs_checked"] == judged


def test_a_module_reader_is_unsure_and_a_sheet_named_bias_is_not_a_bias():
    c, n = _reader("bidirectional")
    c["A1"] = c.pop("U5")
    n["/BIASING/SENSE"] = [_m("A1", "1", "A0", "bidirectional"),
                           _m("R2", "1")]
    del n["/SENSE"]
    assert "looks like" in _audit(c, n)[0][0]["msg"]


def test_a_mic_bias_feed_is_not_judged():
    c, n = _reader("output")
    n["/MICBIAS"] = n.pop("/SENSE")
    assert _audit(c, n)[1]["offboard_analog_outputs_checked"] == 0


def test_a_test_point_and_an_esd_diode_do_not_hide_the_pin():
    c, n = _aout(comps={"TP1": "TestPoint", "D5": "PESD3V3S1BL"},
                 extra=[_m("TP1", "1"), _m("D5", "1", "K")])
    n["GND"].append(_m("D5", "2", "A"))
    assert len(_audit(c, n)[0]) == 1


@pytest.mark.parametrize("ohm", ["0", "10"])
def test_a_series_resistor_too_small_to_limit_is_seen_through(ohm):
    c, n = _aout(series=True)
    c["R3"] = ohm
    viol = _audit(c, n)[0]
    assert [v["kind"] for v in viol] == ["cap_on_analog_pin"]
    assert "Raise R3 to about 1k" in viol[0]["msg"]


def test_parallel_caps_add_up():
    c, n = _aout(cap="1uF", comps={"C3": "1uF"}, extra=[_m("C3", "1")])
    n["GND"].append(_m("C3", "2"))
    viol, _ = _audit(c, n)
    assert set(viol[0]["refs"]) == {"C2", "C3", "J2"}
    assert viol[0]["injected_ma"] == pytest.approx(6.6)


def test_a_negative_rail_on_the_connector_is_not_the_host_rail():
    c, n = _aout()
    n["-12V"] = [_m("J2", "4")]
    assert _audit(c, n)[0][0]["injected_ma"] == pytest.approx(15.51)


def test_a_part_with_no_component_row_does_not_crash():
    c, n = _aout()
    del c["C2"]
    assert _audit(c, n)[0] == []


@pytest.mark.parametrize("name, kind, ref", [
    ("tvs_before_input_fuse", "clamp_before_fuse", "D91"),
    ("cap_on_offboard_adc", "cap_on_analog_pin", "C92"),
])
def test_mutant_and_its_quiet_twin(tmp_path, name, kind, ref):
    mod = importlib.import_module(name)
    for fault in (True, False):
        p = tmp_path / f"{fault}.net"
        p.write_text(mod.netlist(fault), encoding="utf-8")
        hits = [v for v in _file(p)[0] if ref in v["refs"]]
        assert [v["kind"] for v in hits] == ([kind] if fault else [])

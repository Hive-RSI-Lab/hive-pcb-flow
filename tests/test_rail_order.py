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

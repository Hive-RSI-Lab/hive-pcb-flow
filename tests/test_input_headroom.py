"""netlist_audit rule 41, line_input_headroom (lib/input_headroom.py,
#1572): an off-board line input whose declared level reaches an ADC input
above the converter's full scale through passives only."""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import constraints_lint  # noqa: E402
import input_headroom  # noqa: E402
import netlist_audit  # noqa: E402


def _m(ref, pin, func="", ptype="passive"):
    return {"ref": ref, "pin": pin, "pintype": ptype, "pinfunction": func}


def _board(divider=False, adc="PCM1808PWR", vcc="+5V", buffer=False):
    """The amp of #1572: a 3.5 mm line-in jack J4 (T left, R right, S
    ground) through 1 uF C1/C2 straight into PCM1808 U5's VINL/VINR, VCC
    on VCC. divider: 10k series R1/R3 and 10k shunt R2/R4 before the caps.
    buffer: an op-amp U6 output drives VINL."""
    comps = {"J4": "AudioJack3", "U5": adc, "C1": "1uF", "C2": "1u"}
    nets = {
        vcc: [_m("U5", "13", "VCC", "power_in")],
        "+3V3": [_m("U5", "10", "VDD", "power_in")],
        "GND": [_m("J4", "S"), _m("U5", "14", "AGND", "power_in"),
                _m("U5", "9", "DGND", "power_in")],
        "/LIN_L": [_m("J4", "T")],
        "/LIN_R": [_m("J4", "R")],
        "/ADC_VINL": [_m("C1", "2"), _m("U5", "1", "VINL", "input")],
        "/ADC_VINR": [_m("C2", "2"), _m("U5", "2", "VINR", "input")],
    }
    if divider:
        comps.update({"R1": "10k", "R2": "10k", "R3": "10k", "R4": "10k"})
        nets["/LIN_L"].append(_m("R1", "1"))
        nets["/LIN_R"].append(_m("R3", "1"))
        nets["/DIV_L"] = [_m("R1", "2"), _m("R2", "1"), _m("C1", "1")]
        nets["/DIV_R"] = [_m("R3", "2"), _m("R4", "1"), _m("C2", "1")]
        nets["GND"] += [_m("R2", "2"), _m("R4", "2")]
    else:
        nets["/LIN_L"].append(_m("C1", "1"))
        nets["/LIN_R"].append(_m("C2", "1"))
    if buffer:
        comps["U6"] = "OPA1652"
        nets["/ADC_VINL"].append(_m("U6", "1", "OUTA", "output"))
    return comps, nets


def _audit(comps, nets, line_inputs=None, voltages=None):
    parsed = {"components": {r: {"value": v, "libsource": ("", "")}
                             for r, v in comps.items()},
              "nets": nets}
    constraints = {}
    if line_inputs is not None:
        constraints["line_inputs"] = line_inputs
    if voltages:
        constraints["voltages"] = voltages
    return netlist_audit.audit(parsed, constraints, None)


def _hits(viol):
    return [v for v in viol if v["kind"] == "line_input_headroom"]


def _nj(facts):
    return [n for n in facts.get("not_judged", [])
            if n.startswith("line_input_headroom")]


DJ = [{"ref": "J4", "vrms": 2.0, "why": "line in from a DJ controller"}]


def test_2vrms_straight_into_pcm1808_flagged():
    viol, facts = _audit(*_board(), DJ)
    hits = _hits(viol)
    assert len(hits) == 2, hits
    by_net = {h["net"]: h for h in hits}
    assert set(by_net) == {"/ADC_VINL", "/ADC_VINR"}
    h = by_net["/ADC_VINL"]
    assert h["severity"] == "warning"
    assert h["refs"] == ["J4", "U5"]
    assert "5.6" in h["msg"] and "3 Vp-p at 5 V" in h["msg"]
    assert "-5.5" not in h["msg"] and "5.5 dB over" in h["msg"]
    assert -5.6 < h["margin_db"] < -5.3
    assert "divider" in h["msg"] and "10k in series" in h["msg"]
    assert facts["line_inputs_checked"] == 2


def test_suggested_divider_clears_it():
    # the message's own divider, built, must pass
    viol, _ = _audit(*_board(), DJ)
    msg = _hits(viol)[0]["msg"]
    rp = float(msg.split("in series and ")[1].split("k to ground")[0]) * 1e3
    g = 10e3  # the series resistor it names
    zin = 60e3
    shunt = 1 / (1 / rp + 1 / zin)
    gain = shunt / (g + shunt)
    assert 2.0 * 2 * 2 ** 0.5 * gain < 3.0


def test_divider_on_board_passes():
    viol, facts = _audit(*_board(divider=True), DJ)
    assert not _hits(viol)
    assert facts["line_inputs_checked"] == 2
    assert not _nj(facts)


def test_no_declaration_is_silent():
    viol, facts = _audit(*_board())
    assert not _hits(viol)
    assert facts["line_inputs_checked"] == 0
    assert not _nj(facts)


def test_consumer_level_passes_pro_level_flagged():
    viol, facts = _audit(*_board(), [{"ref": "J4", "dbv": -10}])
    assert not _hits(viol) and facts["line_inputs_checked"] == 2
    viol, _ = _audit(*_board(), [{"ref": "J4", "dbu": 4}])
    hits = _hits(viol)
    assert len(hits) == 2 and "+4 dBu (1.23 Vrms)" in hits[0]["msg"]


def test_level_conversions():
    assert input_headroom.level_vrms({"vrms": 2})[0] == 2.0
    assert abs(input_headroom.level_vrms({"dbv": 0})[0] - 1.0) < 1e-9
    assert abs(input_headroom.level_vrms({"dbu": 0})[0] - 0.7746) < 1e-9
    assert abs(input_headroom.level_vrms({"dbv": -10})[0] - 0.3162) < 1e-3
    assert input_headroom.level_vrms({"why": "x"})[0] is None


def test_pins_filter():
    viol, facts = _audit(*_board(), [{"ref": "J4", "vrms": 2, "pins": ["T"]}])
    assert [h["net"] for h in _hits(viol)] == ["/ADC_VINL"]
    assert facts["line_inputs_checked"] == 1


def test_supply_volts_from_constraints_and_nominal():
    # VCC on an unnamed net: the 5 V nominal, said in the message
    viol, _ = _audit(*_board(vcc="/AVCC"), DJ)
    hits = _hits(viol)
    assert hits and "nominal 5 V" in hits[0]["msg"]
    # VCC stated at 4.5 V: full scale 2.7 Vp-p, a 1 Vrms source clips
    viol, _ = _audit(*_board(vcc="/AVCC"), [{"ref": "J4", "vrms": 1.0}],
                     [{"net": "/AVCC", "voltage": 4.5}])
    hits = _hits(viol)
    assert len(hits) == 2 and "2.7 Vp-p at 4.5 V" in hits[0]["msg"]
    # ... and passes at 5 V (3 Vp-p against 2.83)
    viol, _ = _audit(*_board(), [{"ref": "J4", "vrms": 1.0}])
    assert not _hits(viol)


def test_adc_not_in_table_not_judged():
    viol, facts = _audit(*_board(adc="WM8782"), DJ)
    assert not _hits(viol)
    nj = _nj(facts)
    assert len(nj) == 2 and "adc_inputs.yaml" in nj[0], nj


def test_entry_without_level_not_judged():
    viol, facts = _audit(*_board(), [{"ref": "J4", "why": "line in"}])
    assert not _hits(viol)
    assert any("states no level" in n for n in _nj(facts))


def test_active_stage_not_judged():
    viol, facts = _audit(*_board(buffer=True), DJ)
    assert [h["net"] for h in _hits(viol)] == ["/ADC_VINR"]
    assert any("IC output" in n and "U6" in n for n in _nj(facts))


def test_unparsed_value_not_judged():
    comps, nets = _board()
    comps["C1"] = "DNP?"
    viol, facts = _audit(comps, nets, DJ)
    assert [h["net"] for h in _hits(viol)] == ["/ADC_VINR"]
    assert any("C1" in n and "doesn't parse" in n for n in _nj(facts))


def test_missing_ref_flagged():
    viol, _ = _audit(*_board(), [{"ref": "J9", "vrms": 2}])
    assert any(v["kind"] == "missing_ref" and "line_inputs[0].ref" in v["msg"]
               for v in viol)


def test_constraints_lint_knows_line_inputs(tmp_path):
    good = tmp_path / "good.json"
    good.write_text('{"line_inputs": [{"ref": "J4", "dbu": 4, '
                    '"pins": ["T"], "why": "mixer"}]}', encoding="utf-8")
    viol, _ = constraints_lint.lint_file(good)
    assert not viol, viol
    bad = tmp_path / "bad.json"
    bad.write_text('{"line_inputs": [{"ref": "J4", "vrm": 2}]}',
                   encoding="utf-8")
    viol, _ = constraints_lint.lint_file(bad)
    assert any("vrm" in v["msg"] for v in viol), viol

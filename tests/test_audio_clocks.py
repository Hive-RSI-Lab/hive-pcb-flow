"""netlist_audit rule 40, i2s_mclk_domain (lib/audio_clocks.py, #1568):
an I2S converter clocked as the slave whose MCLK comes from a
free-running oscillator that doesn't clock its BCK/LRCK host."""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import netlist_audit  # noqa: E402


def _m(ref, pin, func="", ptype="passive"):
    return {"ref": ref, "pin": pin, "pintype": ptype, "pinfunction": func}


def _board(mclk="osc", md0="open", adc="PCM1808PWR", osc_to_host=False,
           ptype="input"):
    """The streaming amp of #1568: ESP32 U1 sends BCK/LRCK (through 33 ohm
    R1/R2) to ADC U5, whose SCKI comes from 12.288 MHz oscillator Y1
    (mclk='osc') or from U1's GPIO0 (mclk='host'). md0: 'open', 'gnd' or
    'vdd' (master, 512 fs)."""
    comps = {"U1": "ESP32-WROOM-32E", "U5": adc, "Y1": "12.288MHz",
             "R1": "33", "R2": "33", "R3": "10k"}
    nets = {
        "+3V3": [_m("U1", "2", "3V3", "power_in"),
                 _m("U5", "4", "VDD", "power_in"),
                 _m("Y1", "4", "VDD", "power_in")],
        "GND": [_m("U1", "1", "GND", "power_in"),
                _m("U5", "5", "DGND", "power_in"),
                _m("Y1", "2", "GND", "power_in")],
        "/I2S_BCK": [_m("U1", "10", "IO26", "bidirectional"), _m("R1", "1")],
        "/ADC_BCK": [_m("R1", "2"), _m("U5", "8", "BCK", ptype)],
        "/I2S_LRCK": [_m("U1", "11", "IO25", "bidirectional"), _m("R2", "1")],
        "/ADC_LRCK": [_m("R2", "2"), _m("U5", "7", "LRCK", ptype)],
        "/ADC_DOUT": [_m("U5", "9", "DOUT", "output"),
                      _m("U1", "12", "IO35", "input")],
        "/ADC_MD1": [_m("U5", "11", "MD1", "input"), _m("R3", "1")],
        "/MCLK": [_m("U5", "6", "SCKI", "input")],
    }
    nets["GND"].append(_m("R3", "2"))
    if mclk == "osc":
        nets["/MCLK"].append(_m("Y1", "3", "OUT", "output"))
        if osc_to_host:
            nets["/MCLK"].append(_m("U1", "5", "IO0", "bidirectional"))
    else:
        nets["/MCLK"].append(_m("U1", "5", "IO0", "bidirectional"))
        nets["/OSC_NC"] = [_m("Y1", "3", "OUT", "output")]
    if md0 == "gnd":
        nets["GND"].append(_m("U5", "10", "MD0", "input"))
    elif md0 == "vdd":
        nets["+3V3"].append(_m("U5", "10", "MD0", "input"))
    return comps, nets


def _audit(comps, nets):
    parsed = {"components": {r: {"value": v, "libsource": ("", "")}
                             for r, v in comps.items()},
              "nets": nets}
    return netlist_audit.audit(parsed, {}, None)


def _hits(viol):
    return [v for v in viol if v["kind"] == "i2s_mclk_domain"]


def test_slave_adc_on_own_oscillator_flagged():
    viol, facts = _audit(*_board())
    hits = _hits(viol)
    assert len(hits) == 1, hits
    h = hits[0]
    assert h["severity"] == "error"
    assert sorted(h["refs"]) == ["U1", "U5", "Y1"]
    assert h["net"] == "/MCLK"
    assert "SCKI" in h["msg"] and "MD0 low, MD1 low" in h["msg"]
    assert facts["i2s_converters_checked"] == 1


def test_md0_tied_low_still_slave():
    assert len(_hits(_audit(*_board(md0="gnd"))[0])) == 1


def test_mclk_from_host_passes():
    viol, facts = _audit(*_board(mclk="host"))
    assert not _hits(viol)
    assert facts["i2s_converters_checked"] == 1


def test_oscillator_shared_with_host_passes():
    assert not _hits(_audit(*_board(osc_to_host=True))[0])


def test_master_strap_passes():
    viol, facts = _audit(*_board(md0="vdd"))
    assert not _hits(viol)
    assert facts["i2s_converters_checked"] == 1


def test_pcm5102a_always_slave():
    comps, nets = _board(adc="PCM5102APWR", ptype="bidirectional")
    hits = _hits(_audit(comps, nets)[0])
    assert len(hits) == 1 and hits[0]["severity"] == "error"


def test_unlisted_part_by_pin_types_is_warning():
    hits = _hits(_audit(*_board(adc="XYZ1234"))[0])
    assert len(hits) == 1 and hits[0]["severity"] == "warning"


def test_unlisted_part_unknown_mode_not_judged():
    viol, facts = _audit(*_board(adc="XYZ1234", ptype="bidirectional"))
    assert not _hits(viol)
    assert any("i2s_mclk_domain on U5" in s
               for s in facts.get("not_judged", [])), facts.get("not_judged")


def test_tied_off_sck_on_other_ground_passes():
    # PCM5102A in BCK-PLL mode: SCK to AGND, which Y1's ground pin is also
    # on while U1 sits only on GND. A tied-off MCLK isn't an oscillator's
    # line (it was flagged as one before).
    comps, nets = _board(adc="PCM5102APWR")
    sck = [m for m in nets.pop("/MCLK") if m["ref"] == "U5"]
    nets["/OSC_NC"] = [_m("Y1", "3", "OUT", "output")]
    nets["AGND"] = sck + [m for m in nets["GND"] if m["ref"] == "Y1"]
    nets["GND"] = [m for m in nets["GND"] if m["ref"] != "Y1"]
    viol, facts = _audit(comps, nets)
    assert not _hits(viol), _hits(viol)
    assert facts["i2s_converters_checked"] == 1

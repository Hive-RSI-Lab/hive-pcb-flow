"""reference/i2c_addresses.yaml and netlist_audit's i2c_address_collision
rule (#1034). Seeded from glasgow-2: rev A plants the fault, rev B (the
fix) must stay quiet."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import netlist_audit  # noqa: E402


def _m(ref, pin, func="", ptype="passive"):
    return {"ref": ref, "pin": pin, "pintype": ptype, "pinfunction": func}


def _audit(comps, nets):
    parsed = {"components": {r: {"value": v, "libsource": ("", "")}
                             for r, v in comps.items()},
              "nets": nets}
    viol, facts = netlist_audit.audit(parsed, {}, None, pin_requirements=[],
                                      pin_states=[])
    return [x for x in viol if x["kind"] == "i2c_address_collision"], facts


def _glasgow(tmp_add0, dac_a0="GND", exp_addr=("GND", "+3V3")):
    """glasgow's bus: TMP112 U3 (ADD0 on `tmp_add0`), DAC43204 U21 (A0 on
    `dac_a0`) and two PCA6416As U24/U25 on /SCL, /SDA."""
    comps = {"U3": "TMP112xxDRL", "U21": "DAC43204",
             "U24": "PCA6416APW", "U25": "PCA6416APW"}
    nets = {"/SCL": [_m("U3", "1", "SCL", "input"),
                     _m("U21", "6", "SCL/~{SYNC}", "input"),
                     _m("U24", "22", "SCL", "input"),
                     _m("U25", "22", "SCL", "input")],
            "/SDA": [_m("U3", "6", "SDA", "bidirectional"),
                     _m("U21", "8", "SDA/SCLK", "bidirectional"),
                     _m("U24", "23", "SDA", "bidirectional"),
                     _m("U25", "23", "SDA", "bidirectional")],
            "+3V3": [_m("U3", "5", "V+", "power_in"),
                     _m("U24", "2", "VDD_I2C", "power_in"),
                     _m("U25", "2", "VDD_I2C", "power_in")],
            "VDDA": [_m("U21", "15", "VDD", "power_in")],
            "GND": [_m("U3", "2", "GND", "power_in"),
                    _m("U21", "14", "AGND", "power_in")]}
    nets.setdefault(tmp_add0, []).append(_m("U3", "4", "ADD0", "input"))
    nets.setdefault(dac_a0, []).append(_m("U21", "7", "A0/SDI", "input"))
    for u, n in zip(("U24", "U25"), exp_addr):
        nets.setdefault(n, []).append(_m(u, "21", "ADDR", "input"))
    return comps, nets


def test_glasgow_revc2_tmp112_and_dac_both_at_0x48_is_the_planted_fault():
    hits, facts = _audit(*_glasgow("GND"))
    assert [(h["refs"], h["net"], h["address"], h["severity"])
            for h in hits] == [(["U21", "U3"], "/SCL", "0x48", "error")]
    assert "SBOS473L" in hits[0]["msg"] and "SLASEX3A" in hits[0]["msg"]
    assert facts["i2c_buses_checked"] == 1
    assert facts["i2c_devices_placed"] == 4


def test_glasgow_tmp112_on_its_own_supply_is_quiet():
    # the fix: ADD0 to V+ (+3V3) puts the TMP112 at 0x49
    assert _audit(*_glasgow("+3V3"))[0] == []


@pytest.mark.parametrize("strap,clash", [("/SDA", "0x4A"), ("/SCL", "0x4B"),
                                         ("VDDA", "0x49")])
def test_sda_scl_and_supply_straps(strap, clash):
    # the TMP112 strapped to SDA/SCL/its V+ net, the DAC to the same kind
    tmp = {"VDDA": "+3V3"}.get(strap, strap)
    hits, _ = _audit(*_glasgow(tmp, dac_a0=strap))
    assert [h["address"] for h in hits] == [clash]


def test_two_expanders_both_low_collide():
    hits, _ = _audit(*_glasgow("+3V3", exp_addr=("GND", "GND")))
    assert [(h["refs"], h["address"]) for h in hits] == [
        (["U24", "U25"], "0x20")]


def test_a_strap_it_cannot_read_is_left_out():
    comps, nets = _glasgow("/ALERT_MCU")
    nets["/ALERT_MCU"].append(_m("U9", "3", "PA1", "bidirectional"))
    comps["U9"] = "STM32G0"
    hits, facts = _audit(comps, nets)
    assert hits == [] and facts["i2c_devices_placed"] == 3


def test_separate_buses_do_not_collide():
    comps, nets = _glasgow("GND")
    nets["/SCL2"] = [m for m in nets["/SCL"] if m["ref"] == "U21"]
    nets["/SCL"] = [m for m in nets["/SCL"] if m["ref"] != "U21"]
    hits, facts = _audit(comps, nets)
    assert hits == [] and facts["i2c_buses_checked"] == 2


def test_every_row_cites_its_datasheet():
    doc = yaml.safe_load(
        (REPO / "reference" / "i2c_addresses.yaml").read_text())
    for row in doc["devices"]:
        assert row["verified"] is True and row["match"], row["mpn"]
        assert row["source"].strip()
        if "pins" in row:   # several straps: base | codes by bit offset
            assert set(row["codes"]) <= {"ground", "supply", "high",
                                         "sda", "scl"}
            top = row["base"] | sum(
                max(row["codes"].values()) << row.get("bits", 1) * i
                for i in range(len(row["pins"])))
            assert 0x08 <= row["base"] and top <= 0x77, row["mpn"]
            continue
        if "pin" not in row:   # a fixed address, read only under `when`
            assert 0x08 <= row["address"] <= 0x77 and row["when"]["pins"]
            continue
        assert set(row["addresses"]) <= {"ground", "supply", "high",
                                         "sda", "scl"}
        assert all(0x08 <= a <= 0x77 for a in row["addresses"].values())


# ---------------------------------------- several strap pins per part

def _multi(parts, straps):
    """`parts` {ref: value} on one /SCL, /SDA; `straps` {ref: {pin: net}}.
    Every part has its supply (VS, VCC or VDD) on +3V3 and GND on GND."""
    comps = dict(parts)
    nets = {"/SCL": [], "/SDA": [], "+3V3": [], "GND": []}
    for ref, val in parts.items():
        pwr = "VS" if val.startswith("INA") else \
            "VCC" if val.startswith("TCA") else "VDD"
        nets["/SCL"].append(_m(ref, "1", "SCL", "input"))
        nets["/SDA"].append(_m(ref, "2", "SDA", "bidirectional"))
        nets["+3V3"].append(_m(ref, "3", pwr, "power_in"))
        nets["GND"].append(_m(ref, "4", "GND", "power_in"))
        for i, (pin, net) in enumerate(straps[ref].items()):
            nets.setdefault(net, []).append(_m(ref, str(10 + i), pin, "input"))
    return comps, nets


def test_ina226_straps_give_0x40_to_0x45_and_a_pca9555_sits_at_0x20(
        monkeypatch):
    parts = {"U1": "INA226", "U2": "INA226AIDGSR", "U3": "INA226",
             "U4": "INA226", "U5": "INA226", "U6": "PCA9555PW,118"}
    straps = {"U1": {"A1": "GND", "A0": "GND"},
              "U2": {"A1": "GND", "A0": "+3V3"},
              "U3": {"A1": "GND", "A0": "/SDA"},
              "U4": {"A1": "+3V3", "A0": "GND"},
              "U5": {"A1": "+3V3", "A0": "+3V3"},
              "U6": {"A0": "GND", "A1": "GND", "A2": "GND"}}
    seen = {}
    real = netlist_audit._i2c_buses

    def spy(*a):
        seen.update(real(*a))
        return seen
    monkeypatch.setattr(netlist_audit, "_i2c_buses", spy)
    hits, facts = _audit(*_multi(parts, straps))
    assert hits == []
    assert {d[1]: d[0] for d in seen["/SCL"]} == {
        "U1": 0x40, "U2": 0x41, "U3": 0x42, "U4": 0x44, "U5": 0x45,
        "U6": 0x20}
    assert facts["i2c_devices_placed"] == 6 and facts["i2c_buses_checked"] == 1


def test_two_ina226s_strapped_alike_collide():
    parts = {"U1": "INA226", "U2": "INA226AIDGSR"}
    straps = {"U1": {"A1": "GND", "A0": "/SCL"},
              "U2": {"A1": "GND", "A0": "/SCL"}}
    hits, _ = _audit(*_multi(parts, straps))
    assert [(h["refs"], h["address"]) for h in hits] == [
        (["U1", "U2"], "0x43")]
    assert "A1 to ground, A0 to scl" in hits[0]["msg"]


def test_tca9548a_all_low_is_0x70_and_collides_with_a_twin():
    parts = {"U1": "TCA9548APWR", "U2": "TCA9548APWR"}
    low = {"A2": "GND", "A1": "GND", "A0": "GND"}
    hits, facts = _audit(*_multi(parts, {"U1": low, "U2": dict(low)}))
    assert [h["address"] for h in hits] == ["0x70"]
    assert facts["i2c_devices_placed"] == 2


def test_a_floating_strap_leaves_a_multi_strap_part_out():
    parts = {"U1": "INA226", "U2": "INA226"}
    straps = {"U1": {"A1": "GND", "A0": "GND"},
              "U2": {"A1": "GND", "A0": "/FLOAT"}}   # U9's GPIO: unreadable
    comps, nets = _multi(parts, straps)
    comps["U9"] = "STM32G0"
    nets["/FLOAT"].append(_m("U9", "3", "PA1", "bidirectional"))
    hits, facts = _audit(comps, nets)
    assert hits == [] and facts["i2c_devices_placed"] == 1
    # the same part with the strap removed altogether is left out too
    comps, nets = _multi(parts, {"U1": {"A1": "GND", "A0": "GND"},
                                 "U2": {"A1": "GND"}})
    assert _audit(comps, nets)[1]["i2c_devices_placed"] == 1


# ---------------------------------------- fixed address under a strap (#1105)

def _hub(scl_pull="+3V3", cfg_sel1="GND"):
    """Two USB2514B hubs on one MCU's /SCL, /SDA. U8 is strapped as an
    SMBus slave (CFG_SEL1 low); U7 has HS_IND/CFG_SEL1 on `cfg_sel1`, and
    the bus's SCL pull-up R1 goes to `scl_pull`."""
    comps = {"U7": "USB2514B/M2", "U8": "USB2514B", "U1": "STM32G031",
             "R1": "10k", "R2": "10k"}
    nets = {"/SCL": [_m("U7", "24", "SMBCLK/CFG_SEL0", "input"),
                     _m("U8", "24", "SMBCLK/CFG_SEL0", "input"),
                     _m("U1", "12", "PB6", "bidirectional"), _m("R1", "1")],
            "/SDA": [_m("U7", "22", "SMBDATA/NON_REM1", "bidirectional"),
                     _m("U8", "22", "SMBDATA/NON_REM1", "bidirectional"),
                     _m("U1", "13", "PB7", "bidirectional"), _m("R2", "1")],
            "+3V3": [_m("R2", "2"), _m("U7", "5", "VDD33", "power_in"),
                     _m("U8", "5", "VDD33", "power_in")],
            "GND": [_m("U7", "0", "VSS", "power_in"),
                    _m("U8", "0", "VSS", "power_in"),
                    _m("U8", "25", "HS_IND/CFG_SEL1", "bidirectional")]}
    nets.setdefault(scl_pull, []).append(_m("R1", "2"))
    nets.setdefault(cfg_sel1, []).append(
        _m("U7", "25", "HS_IND/CFG_SEL1", "bidirectional"))
    return comps, nets


def test_two_smbus_slave_hubs_collide_at_0x2c():
    hits, facts = _audit(*_hub())
    assert [(h["refs"], h["address"]) for h in hits] == [
        (["U7", "U8"], "0x2C")]
    assert "fixed address" in hits[0]["msg"]


def test_a_hub_whose_scl_is_pulled_down_is_not_on_a_bus():
    # the voice board's U701: SCL_24 to GND through 100k, so no SMBus at all
    assert _audit(*_hub(scl_pull="GND"))[0] == []


def test_a_hub_strapped_for_eeprom_mode_answers_at_no_address():
    # CFG_SEL1 high: U7 masters an EEPROM and is no SMBus slave
    hits, facts = _audit(*_hub(cfg_sel1="+3V3"))
    assert hits == []

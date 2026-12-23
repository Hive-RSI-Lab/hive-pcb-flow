"""lib/power_on.py, run by check_straps (#1659): the dead-battery mode a
USB-PD controller's two ADCIN dividers pick, and the sense resistor value a
charger assumes until its register is written.

Known answers, from the datasheets' own tables:
  TPS25751 (SLVSH93A Table 8-2 and 8-6): GND reads 0, LDO_1V5 reads 5,
    LDO_3V3 reads 7; 5,5 is AlwaysEnableSink, 7,3 NegotiateHighVoltage
    (not with an EEPROM, not with a charger), 7,0 and 0,0 SafeMode; 7,7 is
    in no row. A 100k over 23.7k divider is 0.1916, value 3.
  BQ25731 assumes 5 mOhm from power-on, BQ25713 10 mOhm: 10 mOhm on a
    BQ25731 halves its limits, 5 mOhm on a BQ25713 doubles them.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_straps  # noqa: E402
import power_on  # noqa: E402
from test_straps_modules import _board, _kinds  # noqa: E402

KINDS = {"pd_strap_unlisted", "pd_strap_mode", "sense_default"}


def _mine(p) -> list[dict]:
    return [v for v in p["violations"] if v["kind"] in KINDS]


def _fact(p, key="pd_straps", i=0) -> dict:
    return p["checked"][0][key][i]


def _pd(tmp_path, one, two, eeprom=None, charger=None, host=None,
        part="TPS25751DREFR", series=None, dnp=()):
    """U5, a PD controller whose ADCIN1 and ADCIN2 are each wired as `one`
    and `two` say: a net name (tied to it), (up, down) divider values with
    None for a part not drawn, or None for a bare pin. An EEPROM and a
    charger sit on its controller bus, a host on its target bus; `series` is
    a resistor value between the EEPROM's SDA and the bus."""
    old = part.startswith("TPS25750")
    own, tgt = ("I2CM", "I2CS") if old else ("I2CC", "I2CT")
    comps = {"U5": part}
    nets = {"/LDO3": [("U5", "10", "LDO_3V3")],
            "/LDO15": [("U5", "11", "LDO_1V5")],
            "GND": [("U5", "1", "GND")],
            "/SDA": [("U5", "20", f"{own}_SDA")],
            "/SCL": [("U5", "21", f"{own}_SCL")],
            "/TSDA": [("U5", "22", f"{tgt}_SDA")],
            "/TSCL": [("U5", "23", f"{tgt}_SCL")]}
    for i, how in enumerate((one, two), 1):
        pin = ("U5", str(i + 1), f"ADCIN{i}")
        if isinstance(how, str):
            nets[how].append(pin)
            continue
        nets[f"/AD{i}"] = [pin]
        for ohm, to, r in zip(how or (), ("/LDO3", "GND"),
                              (f"R{i}1", f"R{i}2")):
            if ohm:
                comps[r] = ohm + (" DNP" if r in dnp else "")
                nets[f"/AD{i}"].append((r, "1", ""))
                nets[to].append((r, "2", ""))
    if eeprom:
        comps["U6"] = eeprom
        nets["/SCL"].append(("U6", "6", "SCL"))
        if series:
            comps["R9"] = series
            nets["/SDA"].append(("R9", "1", ""))
            nets["/SDA_E"] = [("R9", "2", ""), ("U6", "5", "SDA")]
        else:
            nets["/SDA"].append(("U6", "5", "SDA"))
    if charger:
        comps["U7"] = charger
        nets["/SDA"].append(("U7", "5", "SDA"))
        nets["/SCL"].append(("U7", "6", "SCL"))
    if host:
        comps[host] = "MCU" if host.startswith("U") else "Conn_01x04"
        nets["/TSDA"].append((host, "3", "SDA"))
        nets["/TSCL"].append((host, "4", "SCL"))
    return _board(tmp_path, comps, nets)


@pytest.mark.parametrize("one,two,codes,mode", [
    ("/LDO3", "GND", [7, 0], "SafeMode"),
    ("GND", "GND", [0, 0], "SafeMode"),
    ("/LDO15", "/LDO3", [5, 7], "SafeMode"),
    (("100k", "10k"), "/LDO3", [2, 7], None),
    (("100k", "5.1k"), "/LDO3", [1, 7], "AlwaysEnableSink"),
    (("100k", "12k"), (None, "10k"), [2, 0], "AlwaysEnableSink"),
    (("10k", None), ("100k", "23.7k"), [7, 3], "NegotiateHighVoltage"),
    (("100k", "43k"), "GND", [4, 0], "NegotiateHighVoltage"),
])
def test_each_divider_is_decoded_to_the_datasheets_number(tmp_path, one, two,
                                                          codes, mode):
    f = _fact(_pd(tmp_path, one, two))
    assert f["codes"] == codes and f.get("mode") == mode


def test_a_pair_the_table_does_not_list_is_named(tmp_path):
    [v] = _mine(_pd(tmp_path, "/LDO3", "/LDO3"))
    assert v["kind"] == "pd_strap_unlisted" and v["codes"] == [7, 7]
    assert v["refs"] == ["U5"] and v["severity"] == "warning"


@pytest.mark.parametrize("how", [None, ("10k", None)])
def test_a_pin_with_nothing_fitted_on_it_is_named(tmp_path, how):
    [v] = _mine(_pd(tmp_path, "GND", how, dnp=("R21",)))
    assert v["kind"] == "pd_strap_unlisted" and v["open"] == ["ADCIN2"]


@pytest.mark.parametrize("part", ["TPS25751DREFR", "TPS25750DRJKR"])
def test_negotiate_high_voltage_with_an_eeprom(tmp_path, part):
    """The issue's fault: the EEPROM loads the configuration, and the straps
    pick the mode the datasheet rules out with one."""
    hv = (("10k", None), ("100k", "23.7k"))
    [v] = _mine(_pd(tmp_path, *hv, eeprom="24LC256", part=part))
    assert v["kind"] == "pd_strap_mode"
    assert v["mode"] == "NegotiateHighVoltage" and "U6" in v["msg"]
    # the twin: SafeMode, which the datasheet recommends with an EEPROM
    (tmp_path / "ok").mkdir()
    p = _pd(tmp_path / "ok", "/LDO3", "GND", eeprom="24LC256", part=part)
    assert _mine(p) == [] and _fact(p)["eeprom"] == ["U6"]
    # and without an EEPROM or a charger the mode is a fair choice
    (tmp_path / "none").mkdir()
    assert _mine(_pd(tmp_path / "none", *hv, part=part)) == []


def test_negotiate_high_voltage_with_a_charger(tmp_path):
    hv = ("/LDO3", ("100k", "23.7k"))
    [v] = _mine(_pd(tmp_path, *hv, charger="BQ25731RSNR", host="U1"))
    assert v["kind"] == "pd_strap_mode" and "U7" in v["refs"]
    # the TPS25750's datasheet has no such sentence
    (tmp_path / "b").mkdir()
    assert _mine(_pd(tmp_path / "b", *hv, charger="BQ25731RSNR", host="U1",
                     part="TPS25750DRJKR")) == []


def test_always_enable_sink_wants_a_host_to_run_the_charger(tmp_path):
    on = ("/LDO15", "/LDO15")
    [v] = _mine(_pd(tmp_path, *on, charger="BQ25731RSNR"))
    assert v["mode"] == "AlwaysEnableSink" and "target bus" in v["msg"]
    for name, host in (("chip", "U1"), ("header", "J3")):
        (tmp_path / name).mkdir()
        p = _pd(tmp_path / name, *on, charger="BQ25731RSNR", host=host)
        assert _mine(p) == [] and _fact(p)["host"] == [host]


def test_always_enable_sink_before_an_eeprom_loads(tmp_path):
    [v] = _mine(_pd(tmp_path, "/LDO15", "/LDO15", eeprom="24LC256"))
    assert v["kind"] == "pd_strap_mode" and "SafeMode" in v["msg"]


def test_safe_mode_needs_something_to_load_a_configuration(tmp_path):
    [v] = _mine(_pd(tmp_path, "/LDO3", "GND"))
    assert v["mode"] == "SafeMode" and "no EEPROM" in v["msg"]
    (tmp_path / "h").mkdir()
    assert _mine(_pd(tmp_path / "h", "/LDO3", "GND", host="U1")) == []


def test_an_eeprom_is_seen_through_a_series_resistor(tmp_path):
    p = _pd(tmp_path, "/LDO3", "GND", eeprom="AT24C256C", series="33")
    assert _mine(p) == [] and _fact(p)["eeprom"] == ["U6"]


@pytest.mark.parametrize("one,why", [
    (("tbd", "10k"), "no value"), ("/TSDA", "is on its net")])
def test_a_divider_it_cannot_work_out_is_said_not_guessed(tmp_path, one, why):
    p = _pd(tmp_path, one, "GND", host="U1")
    assert _mine(p) == [] and why in _fact(p)["not_judged"]
    assert any("ADCIN1" in n for n in p["checked"][0]["not_judged"])


def _chg(tmp_path, part, rac, rsr, filt=None):
    """U7, a charger with rac across ACP/ACN and rsr across SRP/SRN; `filt`
    is a resistor in series with each of its input sense pins."""
    comps = {"U7": part, "R1": rac, "R2": rsr}
    nets = {"GND": [("U7", "1", "GND")],
            "/VIN": [("R1", "1", "")], "/VAC": [("R1", "2", "")],
            "/SRP": [("U7", "4", "SRP"), ("R2", "1", "")],
            "/SRN": [("U7", "5", "SRN"), ("R2", "2", "")]}
    for i, (net, pin, name) in enumerate((("/VIN", "2", "ACP"),
                                          ("/VAC", "3", "ACN")), 3):
        if filt:
            comps[f"R{i}"] = filt
            nets[net].append((f"R{i}", "1", ""))
            nets[f"/F{i}"] = [(f"R{i}", "2", ""), ("U7", pin, name)]
        else:
            nets[net].append(("U7", pin, name))
    return _board(tmp_path, comps, nets)


@pytest.mark.parametrize("part,fits,other,scale", [
    ("BQ25731RSNR", "5m", "10m", "0.5"), ("BQ25730RSNR", "5m", "10m", "0.5"),
    ("BQ25723RSNR", "10m", "5m", "2"), ("BQ25713RSNR", "10m", "20m", "0.5"),
    ("BQ25710RSNR", "10m", "20m", "0.5"),
    ("BQ25703ARSNR", "10m", "20m", "0.5")])
@pytest.mark.parametrize("filt", [None, "10"])
def test_a_sense_resistor_the_register_does_not_assume(tmp_path, part, fits,
                                                       other, scale, filt):
    assert _mine(_chg(tmp_path, part, fits, fits, filt)) == []
    (tmp_path / "bad").mkdir()
    p = _chg(tmp_path / "bad", part, other, fits, filt)
    [v] = _mine(p)
    assert v["kind"] == "sense_default" and v["refs"] == ["R1", "U7"]
    assert f"act at {scale} times" in v["msg"] and "RSNS_RAC" in v["msg"]


def test_the_charge_side_is_judged_by_itself(tmp_path):
    [v] = _mine(_chg(tmp_path, "BQ25731RSNR", "5m", "10m"))
    assert v["refs"] == ["R2", "U7"] and "RSNS_RSR" in v["msg"]


def test_a_value_the_register_does_not_offer(tmp_path):
    [v] = _mine(_chg(tmp_path, "BQ25731RSNR", "2m", "5m"))
    assert "only offers 5 or 10" in v["msg"]


@pytest.mark.parametrize("rac,why", [("tbd", "no value"),
                                     ("10k", "no sense resistor")])
def test_a_sense_resistor_it_cannot_read_is_said(tmp_path, rac, why):
    p = _chg(tmp_path, "BQ25731RSNR", rac, "5m")
    assert _mine(p) == [] and why in _fact(p, "sense_reset")["not_judged"]


def test_a_board_with_neither_part_has_no_facts(tmp_path):
    p = _board(tmp_path, {"U1": "LM358", "R1": "10m"},
               {"GND": [("U1", "4", "V-"), ("R1", "1", "")]})
    assert _fact(p, "pd_straps", slice(None)) == []
    assert _fact(p, "sense_reset", slice(None)) == []
    assert "nothing_to_judge" in p["checked"][0]


def test_every_row_has_its_table():
    kb = check_straps.load_kb()
    for row in kb["pd_straps"]:
        assert row["bands"] == sorted(row["bands"]) and len(row["bands"]) == 8
        pairs = [tuple(p) for m in row["modes"].values() for p in m["pairs"]]
        assert len(pairs) == len(set(pairs)) == 12
    for row in kb["sense_reset"]:
        assert row["default_mohm"] in row["settings_mohm"]
    assert power_on.SOURCE == "check_straps"

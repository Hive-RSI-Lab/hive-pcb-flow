"""check_straps' pd_strap_voltage (#1639 item 14): the voltage a USB-PD sink's
straps ask a charger for, against the one the board is designed for. Each
fault is beside a quiet twin."""
from __future__ import annotations

import json

import pytest
from test_straps_modules import _board, _kinds

import check_straps
import pd_request


def _pd(tmp_path, chip, strap, contract=20, more=None, nets=None,
        supply="VBUS", cons=None):
    """`chip` with strap {pin name: [(resistor or None, net)]}: a resistor
    to that net, or the pin's own net when None. contract: volts in
    pd_source, or None for constraints that state none."""
    comps = {"U1": chip, **(more or {})}
    vin = {"HUSB238": "VIN", "IP2721": "VIN"}.get(chip[:7], "VBUS")
    vin = "VIN" if chip.startswith("IP2721") else vin
    net = {"GND": [("U1", "11", "GND")], supply: [("U1", "8", vin)]}
    n = 0
    for i, (name, ties) in enumerate(strap.items()):
        node = ("U1", str(20 + i), name)
        here = next((to for ohm, to in ties if ohm is None), f"/S{i}")
        net.setdefault(here, []).append(node)
        for ohm, to in ties:
            if ohm is None:
                continue
            n += 1
            comps[f"R{n}"] = ohm
            net[here].append((f"R{n}", "1", ""))
            net.setdefault(to, []).append((f"R{n}", "2", ""))
    for name, nodes in (nets or {}).items():
        net.setdefault(name, []).extend(nodes)
    _board(tmp_path, comps, net)
    if cons is None:
        cons = {"pd_source": {"contract_v": contract}} if contract else {}
    (tmp_path / "constraints.json").write_text(json.dumps(cons))
    payload, _ = check_straps.run([
        "--pcb", str(tmp_path / "s.kicad_pcb"), "--netlist",
        str(tmp_path / "s.net"), "--constraints",
        str(tmp_path / "constraints.json")])
    return payload


def _asks(report):
    (fact,) = report["checked"][0]["pd_requests"]
    return fact["asks_v"]


LOW, OPEN = [(None, "GND")], []
HIGH = [("100k", "VBUS")]


@pytest.mark.parametrize("chip, strap, volts", [
    ("CH224A", {"CFG1": [("6.8k", "GND")]}, 9),
    ("CH224Q", {"CFG1": [("210k", "GND")]}, 28),
    ("CH224A", {"CFG1": HIGH}, 5),
    ("CH224A", {"CFG1": LOW, "CFG2/SCL": LOW, "CFG3/SDA": LOW}, 9),
    ("CH224A", {"CFG1": LOW, "CFG2": LOW, "CFG3": OPEN}, 12),
    ("CH224A", {"CFG1": LOW, "CFG2": OPEN, "CFG3": OPEN}, 20),
    ("CH224A", {"CFG1": LOW, "CFG2": OPEN, "CFG3": LOW}, 28),
    # the same three levels on the CH224K ask for other voltages
    ("CH224K", {"CFG1": LOW, "CFG2": HIGH, "CFG3": HIGH}, 15),
    ("CH224K", {"CFG1": LOW, "CFG2": HIGH, "CFG3": LOW}, 20),
    ("CH224D", {"CFG1": [("24k", "GND")]}, 12),
    ("CH221K", {"CFG": [("100k", "GND")]}, 15),
    ("HUSB238_002DD", {"VSET": LOW}, 5),
    ("HUSB238", {"VSET": [("6.04k", "GND")]}, 9),
    ("HUSB238", {"VSET": [("17.8k", "GND")]}, 18),
    ("HUSB238", {"VSET": OPEN}, 20),
    ("IP2721", {"SEL": HIGH}, 20),
    ("IP2721", {"SEL": OPEN}, 15),
    ("IP2721", {"SEL": LOW}, 5),
    ("IP2721_MAX12", {"SEL": HIGH}, 12),
])
def test_each_strap_reads_its_datasheets_voltage(tmp_path, chip, strap,
                                                 volts):
    good = _pd(tmp_path, chip, strap, contract=volts)
    assert _asks(good) == volts
    assert "pd_strap_voltage" not in _kinds(good)
    assert not good.get("not_judged")
    (v,) = _kinds(_pd(tmp_path, chip, strap, contract=48))[
        "pd_strap_voltage"]
    assert v["severity"] == "error"
    assert (v["asks_v"], v["designed_v"]) == (volts, 48)


def test_planted_ch224k_strap_kept_on_a_ch224a(tmp_path):
    """0, 1, 0 is 20 V on a CH224K and 28 V on the CH224A that replaces it."""
    strap = {"CFG1": LOW, "CFG2": HIGH, "CFG3": LOW}
    assert not _pd(tmp_path, "CH224K", strap)["violations"]
    (v,) = _kinds(_pd(tmp_path, "CH224A", strap))["pd_strap_voltage"]
    assert "asks a charger for 28 V as built" in v["msg"]
    assert "gets more than it was chosen for" in v["msg"]
    assert v["refs"] == ["U1"]


@pytest.mark.parametrize("supply, bad", [
    ("VBUS_20V", False), ("/pd/VBUS_12V", True), ("+20V", False),
    ("+5V", True)])
def test_the_supply_rails_name_stands_in_for_the_contract(tmp_path, supply,
                                                          bad):
    r = _pd(tmp_path, "HUSB238", {"VSET": OPEN}, contract=None,
            supply=supply)
    assert ("pd_strap_voltage" in _kinds(r)) is bad


def test_the_rail_past_the_chips_series_resistor_is_read(tmp_path):
    """A CH224K takes VBUS through 10 k."""
    r = _pd(tmp_path, "CH224K", {"CFG1": LOW, "CFG2": LOW, "CFG3": LOW},
            contract=None, supply="Net-(U1-VBUS)", more={"R9": "10k"},
            nets={"Net-(U1-VBUS)": [("R9", "1", "")],
                  "VBUS_12V": [("R9", "2", "")]})
    (v,) = _kinds(r)["pd_strap_voltage"]
    assert (v["asks_v"], v["designed_v"]) == (9, 12)


def test_nothing_stated_is_said_and_a_bare_vbus_states_nothing(tmp_path):
    r = _pd(tmp_path, "HUSB238", {"VSET": OPEN}, contract=None)
    assert not r["violations"]
    assert "asks for 20 V" in r["not_judged"][0]
    assert "pd_source.contract_v" in r["not_judged"][0]


def test_a_host_on_i2c_may_ask_for_more_but_the_strap_not(tmp_path):
    def with_mcu(ohm):
        return _pd(tmp_path, "CH224A",
                   {"CFG1": [(ohm, "GND")], "CFG2/SCL": OPEN,
                    "CFG3/SDA": OPEN}, contract=20,
                   more={"U2": "STM32G031"},
                   nets={"/S1": [("U2", "1", "PB6")],
                         "/S2": [("U2", "2", "PB7")]})
    low = with_mcu("6.8k")
    assert "pd_strap_voltage" not in _kinds(low)
    assert any("until U2 asks for more over I2C" in t
               for t in low["not_judged"])
    assert "pd_strap_voltage" in _kinds(with_mcu("210k"))


@pytest.mark.parametrize("chip, strap, more, nets", [
    # an MCU or a switch sets the level
    ("CH224K", {"CFG1": OPEN}, {"U2": "STM32G031"},
     {"/S0": [("U2", "1", "PA0")]}),
    ("IP2721", {"SEL": OPEN}, {"SW1": "SW_DIP_x01"},
     {"/S0": [("SW1", "1", "")]}),
    # pulled both ways, to a rail too low to be high, too weakly
    ("IP2721", {"SEL": [("100k", "VBUS"), ("100k", "GND")]}, {}, {}),
    ("IP2721", {"SEL": [("100k", "+1V8")]}, {}, {}),
    ("IP2721", {"SEL": [("1M", "VBUS")]}, {}, {}),
    ("IP2721", {"SEL": [("47k", "GND")]}, {}, {}),
    # a CH224K has no pull-ups of its own, and V2.1 lists no Rset for it
    ("CH224K", {"CFG1": LOW, "CFG2": OPEN, "CFG3": LOW}, {}, {}),
])
def test_what_it_cannot_tell_is_said(tmp_path, chip, strap, more, nets):
    r = _pd(tmp_path, chip, strap, more=more, nets=nets)
    assert "pd_strap_voltage" not in _kinds(r)
    assert any("voltage it asks for isn't known" in t
               for t in r["not_judged"])


def test_a_ch224k_on_one_resistor_is_left_alone(tmp_path):
    r = _pd(tmp_path, "CH224K", {"CFG1": [("24k", "GND")]})
    assert "pd_strap_voltage" not in _kinds(r) and _asks(r) is None
    assert "lists no values for its set resistor" in r["not_judged"][0]


def test_planted_resistor_the_datasheet_does_not_list(tmp_path):
    (v,) = _kinds(_pd(tmp_path, "HUSB238", {"VSET": [("8.2k", "GND")]},
                      contract=9))["pd_strap_voltage"]
    assert v["severity"] == "warning" and "8.2 kΩ from VSET" in v["msg"]


def test_a_named_volt_is_not_a_bare_vbus():
    assert pd_request.named_volts("/VBUS") is None
    assert pd_request.named_volts("VBUS_J1") is None
    assert pd_request.named_volts("/usb/VBUS_20V") == 20
    assert pd_request.named_volts("+12V") == 12
    assert pd_request.named_volts("GND") is None


def test_every_row_gives_a_voltage():
    kb = check_straps.load_kb()
    for row in kb["pd_levels"]:
        for s in row["states"]:
            assert len(s["levels"]) == len(row["pins"])
            assert pd_request.volts_of(s["gives"]), (row["part"], s)
    for row in kb["set_pins"]:
        for g in [b["gives"] for b in row["bands"]] + [
                row[k] for k in ("open", "short") if k in row]:
            assert pd_request.volts_of(g), (row["part"], g)

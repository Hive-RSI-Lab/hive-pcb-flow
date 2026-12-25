"""An MCU's boot and reset pins a person can reach (#1633): lib/way_in.py
through check_straps' Board, find_mcus and the shipped reset_states.yaml.

Known answers: an ESP32 with its two buttons, or the usual two transistors
from a USB-UART's DTR and RTS, is quiet; the same board with either pin on
its pull-up alone is one warning of that pin's kind."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import check_straps as cs  # noqa: E402
import way_in  # noqa: E402

KB = cs.load_kb()
BOOT, RESET = "boot_entry_unreachable", "reset_unreachable"


def board(comps, nets):
    """comps {ref: value or (value, lib_id)}; nets {name: "REF.pin.name ..."}"""
    return cs.Board({
        "components": {
            r: {"value": v} if isinstance(v, str)
            else {"value": v[0], "lib_id": v[1]} for r, v in comps.items()},
        "nets": {n: [dict(zip(("ref", "pin", "pinfunction"),
                              (t.split(".") + [""])[:3])) for t in s.split()]
                 for n, s in nets.items()}})


def judge(comps, nets):
    b = board(comps, nets)
    mcus = cs.find_mcus(b, KB)
    known = {m["ref"] for m in mcus}
    hosts = known | set(cs.unknown_mcus(b, KB, known=known))
    viols, facts = [], []
    for m in mcus:
        v, f = way_in.check(b, m, cs.mcu_pins(b, m), None,
                            lambda *a: None, hosts)
        viols += v
        facts += f
    return viols, facts


def kinds(comps, nets):
    return sorted(v["kind"] for v in judge(comps, nets)[0])


def esp(boot="", reset="", more=None, value="ESP32-WROOM-32E-N4", io="IO0",
        **nets):
    comps = {"U1": value, "R1": "10k", "R2": "10k", "C1": "1uF",
             "J9": "power", **(more or {})}
    base = {"+3V3": "U1.2.3V3 R1.2 R2.2 J9.1", "GND": "U1.1.GND C1.2 J9.2",
            "/EN": f"U1.3.EN R1.1 C1.1 {reset}",
            "/BOOT": f"U1.25.{io} R2.1 {boot}"}
    return comps, {**base, **nets}


def test_pins_on_their_pullups_alone_are_two_warnings():
    viols, facts = judge(*esp())
    assert sorted(v["kind"] for v in viols) == [BOOT, RESET]
    assert {v["severity"] for v in viols} == {"warning"}
    assert all(v["refs"] == ["U1"] for v in viols)
    assert [f["by"] for f in facts] == [None, None]


@pytest.mark.parametrize("part", [
    {"SW1": "x"}, {"JP1": "x"}, {"J1": "x"}, {"TP1": "x"},
    {"boot1": "SW_Push"}, {"Z1": ("", "Switch:SW_Push")},
    {"Z1": ("x", "Connector_Generic:Conn_01x02")},
])
def test_each_handle_reaches(part):
    ref = next(iter(part))
    assert kinds(*esp(boot=f"{ref}.1", more=part)) == [RESET]
    assert kinds(*esp(reset=f"{ref}.1", more=part)) == [BOOT]


@pytest.mark.parametrize("part", [
    {"X1": "50MHz"}, {"U5": "LAN8720A"}, {"C5": "100n"},
    {"U5": ("TS5A3159", "Analog_Switch:TS5A3159")}, {"D5": "LED"},
])
def test_other_parts_do_not(part):
    ref = next(iter(part))
    assert BOOT in kinds(*esp(boot=f"{ref}.1", more=part))


def test_a_pin_is_followed_through_one_resistor_or_diode_not_two():
    sw = {"SW1": "x", "R5": "470", "R6": "470", "D5": "1N4148"}
    assert BOOT not in kinds(*esp("R5.1", more=sw, N1="R5.2 SW1.1"))
    assert BOOT not in kinds(*esp("D5.1", more=sw, N1="D5.2 SW1.1"))
    assert BOOT in kinds(*esp("R5.1", more=sw, N1="R5.2 R6.1",
                              N2="R6.2 SW1.1"))


def test_the_rail_behind_a_pullup_is_not_a_way_in():
    # J9 sits on +3V3 and GND in every case here; a rail with no voltage in
    # its name, and a pin tied straight to one, are the same
    comps, nets = esp()
    nets["VCC"] = nets.pop("+3V3")
    assert kinds(comps, nets) == [BOOT, RESET]
    nets["/SUPPLY"] = nets.pop("VCC").replace("3V3", "VDD33")
    assert kinds(comps, nets) == [BOOT, RESET]
    comps, nets = esp()
    nets["+3V3"] += " U1.3.EN"
    del nets["/EN"]
    assert kinds(comps, nets) == [BOOT, RESET]


Q = {"Q1": "S8050", "Q2": "S8050", "R5": "10k", "R6": "10k", "U3": "CH340C"}


def test_the_usual_auto_reset_pair_reaches_both():
    nets = {"/DTR": "U3.1.DTR R5.1 Q2.2.E", "/RTS": "U3.2.RTS R6.1 Q1.2.E",
            "B1": "R5.2 Q1.1.B", "B2": "R6.2 Q2.1.B"}
    comps, n = esp("Q2.3.C", "Q1.3.C", more=Q, **nets)
    assert kinds(comps, n) == []
    # by the bridge's pin names alone
    n["N1"], n["N2"] = n.pop("/DTR"), n.pop("/RTS")
    assert kinds(comps, n) == []


def test_a_transistor_the_mcu_drives_itself_does_not():
    comps, nets = esp(reset="Q1.3.C", more=Q, B1="Q1.1.B U1.9.IO25")
    nets["GND"] += " Q1.2.E"
    assert RESET in kinds(comps, nets)


def test_an_arduino_style_capacitor_from_dtr():
    more = {"C5": "100n", "U3": "CH340C"}
    assert kinds(*esp(reset="C5.1", more=more, N1="C5.2 U3.1.DTR")) == [BOOT]
    # a capacitor to anything else isn't one
    assert kinds(*esp(reset="C5.1", more=more, N1="C5.2 J1.1")
                 ) == [BOOT, RESET]


def test_a_supervisor_with_a_button_on_its_manual_reset():
    more = {"U4": "TPS3823-33", "SW1": "x"}
    assert kinds(*esp(reset="U4.1.~{RESET}", more=more,
                      N1="U4.3.~{MR} SW1.1")) == [BOOT]
    assert kinds(*esp(reset="U4.1.~{RESET}", more={"U4": "TPS3823-33"},
                      N1="U4.3.~{MR}")) == [BOOT, RESET]


def test_another_mcu_on_the_pin_can_hold_it():
    more = {"U2": "STM32F103C8T6"}
    v = judge(*esp("U2.10.PA0", "U2.11.PA1", more=more))[0]
    assert [x for x in v if x["refs"] == ["U1"]] == []


def stm(**nets):
    return ({"U1": "STM32F103C8T6", "R1": "10k", "J2": "SWD", "C1": "100n"},
            {"+3V3": "U1.1.VBAT", "GND": "U1.8.VSS R1.2 C1.2",
             "/BOOT0": "U1.44.BOOT0 R1.1", "/NRST": "U1.7.NRST C1.1",
             "/SWDIO": "U1.34.PA13", "/SWCLK": "U1.37.PA14", **nets})


def test_a_debug_port_stands_in_for_boot0_and_not_for_reset():
    swd = {"/SWDIO": "U1.34.PA13 J2.2", "/SWCLK": "U1.37.PA14 J2.3"}
    assert kinds(*stm(**swd)) == [RESET]
    assert kinds(*stm(**swd, **{"/NRST": "U1.7.NRST C1.1 J2.4"})) == []
    # one of its two pins isn't a port
    swd["/SWCLK"] = "U1.37.PA14"
    assert kinds(*stm(**swd)) == [BOOT, RESET]


def test_native_usb_is_named_but_does_not_stand_in():
    usb = {"D+": "U1.14.IO19 J1.1", "D-": "U1.13.IO18 J1.2"}
    v = judge(*esp(value="ESP32-C3-MINI-1-N4", io="IO9", more={"J1": "USB"},
                   **usb))[0]
    msg = next(x["msg"] for x in v if x["kind"] == BOOT)
    assert "stops the chip's own USB" in msg
    v = judge(*esp(value="ESP32-C3-MINI-1-N4", io="IO9"))[0]
    assert "can't be entered" in next(x["msg"] for x in v
                                      if x["kind"] == BOOT)


def test_a_flash_chip_select_reaches_through_the_bootsel_resistor():
    nets = {"+3V3": "U1.1.IOVDD U2.8.VCC", "/CS": "U1.56.QSPI_SS U2.1.CS R1.1",
            "/RUN": "U1.26.RUN TP1.1"}
    comps = {"U1": "RP2040", "U2": "W25Q16JV", "R1": "1k", "TP1": "x",
             "SW1": "x"}
    assert kinds(comps, {**nets, "/SEL": "R1.2 SW1.1"}) == []
    assert kinds(comps, {**nets, "/SEL": "R1.2"}) == [BOOT]


@pytest.mark.parametrize("value", ["Raspberry_Pi_Pico", "ESP32-DevKitC",
                                   "Arduino Nano", "D1 mini"])
def test_a_module_with_its_own_buttons_is_not_judged(value):
    viols, facts = judge({"A1": value}, {"N1": "A1.1.EN", "N2": "A1.2.IO0"})
    assert viols == [] and facts == [{"mcu": "A1", "onboard": True}]


def test_every_way_in_names_pins_its_row_can_resolve():
    rows = [r for r in KB["mcus"] if isinstance(r.get("way_in"), dict)]
    assert len(rows) >= 11
    for row in rows:
        spec = row["way_in"]
        aliases = row.get("aliases") or {}
        assert set(spec) <= {"boot", "reset", "debug", "usb"}, row["family"]
        assert spec["reset"], row["family"]
        # a chip with no boot pin (CH32V003) is loaded over its debug port
        assert spec["boot"] in row["straps"] if "boot" in spec \
            else spec["debug"], row["family"]
        # a name the aliases map away would never be found
        for n in spec["reset"] + spec.get("debug", []) + spec.get("usb", []):
            assert aliases.get(n, n) in spec["reset"] + spec.get(
                "debug", []) + spec.get("usb", []), (row["family"], n)

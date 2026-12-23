"""debug_vtref (#1626): the supply pin of an SWD header against the MCU its
SWDIO and SWCLK reach."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import check_pinouts as cp  # noqa: E402
import debug_vtref as dv  # noqa: E402

STM = {"1": ("+3V3", "VDD"), "2": ("GND", "VSS"), "34": ("/SWDIO", "PA13"),
       "37": ("/SWCLK", "PA14")}


def board(vtref="+3V3", mcu=None, value="STM32G030C8T6", parts=(), extra=None,
          header=("TC2030-IDC", "Tag-Connect:TC2030-IDC_1x06")):
    """J1 is a TC2030; mcu: {pin: (net, function)} of U1; parts: two-pin
    parts [(ref, value, net, net)]; extra: {net: [(ref, pin, function)]}."""
    nets: dict = {}

    def on(net, ref, pin, fn=""):
        nets.setdefault(net, []).append(
            {"ref": ref, "pin": pin, "pinfunction": fn, "pintype": ""})
    if vtref:
        on(vtref, "J1", "1")
    on("/SWDIO", "J1", "2")
    on("/SWCLK", "J1", "4")
    on("GND", "J1", "5")
    for pin, (net, fn) in (mcu or STM).items():
        on(net, "U1", pin, fn)
    comps = {"J1": header, "U1": (value, "")}
    for ref, val, a, b in parts:
        comps[ref] = (val, "")
        on(a, ref, "1")
        on(b, ref, "2")
    for net, ms in (extra or {}).items():
        for m in ms:
            on(net, *m)
            comps.setdefault(m[0], ("", ""))
    return {"components": {r: {"value": v, "footprint": f, "libsource": ""}
                           for r, (v, f) in comps.items()}, "nets": nets}


def got(parsed, constraints=None):
    v, judged = cp.check(parsed, constraints or {})
    entry = next(j for j in judged if j["ref"] == "J1")
    return ([(x["kind"], x["severity"]) for x in v
             if x["kind"].startswith("debug_")], entry.get("vtref"))


OPEN = [("debug_vtref_open", "error")]
RAIL = [("debug_vtref_rail", "error")]


def test_the_mcus_own_rail_is_clean():
    assert got(board()) == ([], "U1 on +3V3")


@pytest.mark.parametrize("vtref", [None, "unconnected-(J1-Pad1)"])
def test_an_unwired_supply_pin_fires(vtref):
    assert got(board(vtref))[0] == OPEN


def test_a_net_that_reaches_only_a_test_point_fires():
    b = board("/VTREF", parts=[("C1", "100n", "/VTREF", "GND")],
              extra={"/VTREF": [("TP1", "1")]})
    assert got(b)[0] == OPEN


def test_another_rail_fires_and_names_both():
    v, _ = cp.check(board("+5V"), {})
    assert [x["kind"] for x in v] == ["debug_vtref_rail"]
    assert "+5V (5 V against 3.3 V)" in v[0]["msg"]
    assert v[0]["refs"] == ["J1", "U1"] and v[0]["net"] == "+5V"


@pytest.mark.parametrize("part", [("R1", "100R"), ("FB1", "600R"),
                                  ("JP1", "Jumper"), ("D1", "BAT54")])
def test_the_rail_through_a_series_part_is_clean(part):
    b = board("/VTREF", parts=[(*part, "/VTREF", "+3V3")])
    assert got(b) == ([], "U1 on +3V3")


def test_a_pull_up_is_no_supply():
    b = board("/VTREF", parts=[("R1", "10k", "/VTREF", "+3V3")])
    assert got(b)[0] == OPEN


def test_two_rails_at_the_same_volts_are_clean():
    v, said = got(board("+3.3V_AUX"))
    assert v == [] and "same 3.3 V" in said


def test_a_rail_whose_volts_are_not_known_only_warns():
    b = board("/VSYS", extra={"/VSYS": [("U2", "1", "OUT")]})
    assert got(b)[0] == [("debug_vtref_rail", "warning")]
    cons = {"voltages": [{"net": "/VSYS", "voltage": 5.0}]}
    assert got(b, cons)[0] == RAIL
    cons["voltages"][0]["voltage"] = 3.3
    assert got(b, cons)[0] == []


def test_the_io_supply_counts_not_the_core():
    """An RP2040's SWD swings to IOVDD, 3.3 V, not to DVDD, 1.1 V."""
    rp = {"1": ("+3V3", "IOVDD"), "23": ("+1V1", "DVDD"),
          "24": ("/SWCLK", "SWCLK"), "25": ("/SWDIO", "SWD")}
    assert got(board(mcu=rp, value="RP2040"))[0] == []
    assert got(board("+1V1", mcu=rp, value="RP2040"))[0] == RAIL


def test_the_battery_and_analog_pins_are_not_the_supply():
    mcu = dict(STM, **{"9": ("+BATT", "VBAT"), "13": ("+1V8", "VDDA")})
    assert got(board("+1V8", mcu=mcu))[0] == RAIL


@pytest.mark.parametrize("mcu, value, why", [
    ({"1": ("+3V3", "VCC"), "3": ("/SWDIO", "IO1"), "4": ("/SWCLK", "IO2")},
     "TPD4E05", "no IC with a pin named"),
    ({"34": ("/SWDIO", "SWDIO"), "37": ("/SWCLK", "SWCLK")}, "X",
     "no supply pin of U1")])
def test_what_it_cannot_judge_it_says(mcu, value, why):
    v, said = got(board(None, mcu=mcu, value=value))
    assert v == [] and why in said


def test_through_series_resistors_the_mcu_is_still_found():
    mcu = dict(STM, **{"34": ("/D", "PA13"), "37": ("/C", "PA14")})
    b = board("+5V", mcu=mcu, parts=[("R1", "22R", "/SWDIO", "/D"),
                                     ("R2", "22R", "/SWCLK", "/C")])
    assert got(b)[0] == RAIL


def test_on_ground_is_reported_once_as_a_mismatch():
    v, _ = cp.check(board("GND"), {})
    assert [x["kind"] for x in v] == ["pinout_mismatch"]


def test_a_stated_header_is_judged_too():
    b = board("+5V", header=("Conn_01x06", ""))
    v, _ = cp.check(b, {"pinouts": [{"ref": "J1", "standard": "tc2030-swd"}]})
    assert [x["kind"] for x in v] == ["debug_vtref_rail"]


def test_only_rows_with_swd_and_a_supply_take_part():
    rows = {k for k, r in cp.load_table().items()
            if r.get("kind") == "header" and dv.roles(r)}
    assert rows == {"cortex-swd-10", "tc2030-swd"}

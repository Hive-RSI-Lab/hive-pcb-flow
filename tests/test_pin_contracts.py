"""scripts/lib/pin_contracts.py: the PCB adapter of eng.contracts (pin
contracts on a netlist), as netlist_audit's rule 38 runs it."""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import pin_contracts as pc  # noqa: E402

RAILS = {"+3V3": 3.3, "+5V": 5.0, "GND": 0.0}


def _m(ref, pin, func="", ptype="passive"):
    return {"ref": ref, "pin": pin, "pintype": ptype, "pinfunction": func}


def _find(nets, comps=None, kinds=None):
    refs = {m["ref"] for ms in nets.values() for m in ms}
    parsed = {"components": {r: {"value": (comps or {}).get(r, "x")}
                             for r in refs},
              "nets": nets}
    fs, _ = pc.findings(parsed, RAILS, lambda n: n.upper() in ("GND", "/GND"))
    return [f for f in fs if kinds is None or f["kind"] in kinds]


def _mcu(rst_net_members, extra=None):
    nets = {"+3V3": [_m("U1", "1", "VDD", "power_in"), _m("C1", "1")],
            "GND": [_m("U1", "2", "VSS", "power_in"), _m("C1", "2")],
            "/NRST": [_m("U1", "3", "NRST", "input"), *rst_net_members]}
    nets.update(extra or {})
    return nets


def test_reset_pulled_high_is_quiet():
    nets = _mcu([_m("R1", "1")], {"+3V3": [_m("U1", "1", "VDD", "power_in"),
                                         _m("C1", "1"), _m("R1", "2")]})
    assert _find(nets, kinds={"pin_level", "pin_undriven"}) == []


def test_reset_pulled_low_holds_the_part_in_reset():
    nets = _mcu([_m("R1", "1")], {"GND": [_m("U1", "2", "VSS", "power_in"),
                                        _m("C1", "2"), _m("R1", "2")]})
    fs = _find(nets, kinds={"pin_level"})
    assert len(fs) == 1 and fs[0]["refs"] == ["U1"]
    assert "reset" in fs[0]["msg"].lower()


def test_reset_pull_to_a_supply_pin_net_without_a_rail_name():
    # the pull goes to a net whose only sign of being a rail is the IC's
    # VDD pin (typed passive) and its decoupling
    nets = {"GND": [_m("U1", "2", "GND", "power_in"), _m("C1", "2")],
            "Net-(C1-Pad1)": [_m("U1", "6", "VDD", "passive"), _m("C1", "1"),
                              _m("R1", "2")],
            "Net-(R1-Pad1)": [_m("U1", "9", "~RSTb", "input"), _m("R1", "1")]}
    assert _find(nets, kinds={"pin_undriven", "pin_level"}) == []


def test_enable_with_pulldown_and_diode_or_feed_is_quiet():
    # EN pulled low, raised through diodes from two sources (power latch)
    nets = {"+5V": [_m("U2", "1", "VIN", "power_in"), _m("D1", "2", "A")],
            "GND": [_m("U2", "2", "GND", "power_in"), _m("R1", "2")],
            "/BTN": [_m("D2", "2", "A"), _m("SW1", "1")],
            "/EN": [_m("U2", "3", "EN", "input"), _m("R1", "1"),
                    _m("D1", "1", "K"), _m("D2", "1", "K")]}
    assert _find(nets, kinds={"pin_level", "pin_undriven"}) == []


def test_enable_floating_is_found():
    nets = {"+5V": [_m("U2", "1", "VIN", "power_in"), _m("C1", "1")],
            "GND": [_m("U2", "2", "GND", "power_in"), _m("C1", "2")],
            "/EN": [_m("U2", "3", "EN", "input"), _m("C2", "1")],
            "GND2": [_m("C2", "2")]}
    fs = _find(nets, kinds={"pin_undriven"})
    assert [f["refs"] for f in fs] == [["U2"]]


def test_enable_only_from_a_connector_is_found():
    # unplugged, the header leaves EN floating: an enable needs its own pull
    nets = {"+5V": [_m("U2", "1", "VIN", "power_in"), _m("C1", "1")],
            "GND": [_m("U2", "2", "GND", "power_in"), _m("C1", "2")],
            "/EN": [_m("U2", "3", "EN", "input"), _m("J1", "1")]}
    assert [f["kind"] for f in _find(nets, kinds={"pin_undriven",
                                                  "pin_level"})] == ["pin_undriven"]


def test_name_direction_tx_pin_on_rx_net():
    nets = {"/CONSOLE_RX": [_m("U1", "10", "PA9/USART1_TX", "bidirectional"),
                            _m("J1", "2")],
            "/CONSOLE_TX": [_m("U1", "11", "PA10/USART1_RX", "bidirectional"),
                            _m("J1", "3")]}
    fs = _find(nets, kinds={"pin_net_direction"})
    assert {f["net"] for f in fs} == {"/CONSOLE_RX", "/CONSOLE_TX"}
    assert all(f["severity"] == "warning" for f in fs)


def test_name_direction_agreeing_names_are_quiet():
    nets = {"/UART_TX": [_m("U1", "10", "U0TXD", "output"), _m("J1", "2")],
            "/UART_RX": [_m("U1", "11", "U0RXD", "input"), _m("J1", "3")],
            "/TX_RX": [_m("U1", "12", "TXD1", "output"), _m("J1", "4")]}
    assert _find(nets, kinds={"pin_net_direction"}) == []


def test_name_direction_net_named_from_the_other_end_is_quiet():
    # U0RXD is named from the MCU: the bridge's TXD on it is right
    nets = {"/U0RXD": [_m("U1", "34", "U0RXD", "bidirectional"),
                       _m("U8", "2", "TXD", "output")],
            "/U0TXD": [_m("U1", "35", "U0TXD", "bidirectional"),
                       _m("U8", "3", "RXD", "input")]}
    assert _find(nets, kinds={"pin_net_direction"}) == []


def test_two_transmitters_on_one_net_are_found():
    # TX/RX swapped at the bridge: each net now joins TX to TX or RX to RX,
    # and the name agrees with the MCU end
    nets = {"/U0RXD": [_m("U1", "34", "U0RXD", "bidirectional"),
                       _m("U8", "3", "RXD", "input")],
            "/U0TXD": [_m("U1", "35", "U0TXD", "bidirectional"),
                       _m("U8", "2", "TXD", "output")]}
    fs = _find(nets, kinds={"pin_net_direction"})
    assert sorted((f["net"], tuple(f["refs"])) for f in fs) == [
        ("/U0RXD", ("U1", "U8")), ("/U0TXD", ("U1", "U8"))]
    assert {f["contract"] for f in fs} == {"same_direction"}


def test_can_transceiver_txd_is_not_a_transmitter():
    # a CAN transceiver's TXD is the controller's TX coming in
    nets = {"/CAN_TX": [_m("U1", "20", "CAN1_TX", "bidirectional"),
                        _m("U3", "1", "TXD", "input")],
            "/CAN_RX": [_m("U1", "21", "CAN1_RX", "bidirectional"),
                        _m("U3", "4", "RXD", "output")],
            "/CANH": [_m("U3", "7", "CANH", "bidirectional"), _m("J1", "1")],
            "/CANL": [_m("U3", "6", "CANL", "bidirectional"), _m("J1", "2")]}
    assert _find(nets, kinds={"pin_net_direction"}) == []


def test_dir_tokens():
    assert pc._dir_tokens("U0TXD/GPIO16") == {"TX"}
    assert pc._dir_tokens("/CONSOLE_RX") == {"RX"}
    assert pc._dir_tokens("TEXT") == set()


def test_diode_across_the_rail_forward_is_a_short():
    nets = {"+5V": [_m("D1", "2", "A"), _m("U1", "1", "VDD", "power_in")],
            "GND": [_m("D1", "1", "K"), _m("U1", "2", "VSS", "power_in")]}
    fs = _find(nets, kinds={"diode_forward_short"})
    assert [f["refs"] for f in fs] == [["D1"]]


def test_two_outputs_on_one_net_contend():
    nets = {"/LINK": [_m("U1", "10", "TXD", "output"),
                      _m("U3", "4", "TXD", "output")]}
    fs = _find(nets, kinds={"pin_contention"})
    assert len(fs) == 1 and set(fs[0]["refs"]) == {"U1", "U3"}


def _edge(footprint):
    # CE pulled low, and a bus edge connector named Z401 on the same net
    nets = {"+5V": [_m("U4", "20", "VCC", "power_in"), _m("C1", "1")],
            "GND": [_m("U4", "10", "GND", "power_in"), _m("C1", "2"),
                    _m("R1", "2")],
            "/ROMCS": [_m("U4", "19", "CE", "input"), _m("R1", "1"),
                       _m("Z401", "B25", "~{ROMCS}", "input")]}
    comps = {r: {"value": "x"} for r in ("U4", "C1", "R1")}
    comps["Z401"] = {"value": "Bus", "footprint": footprint,
                     "libsource": ("bus", "Bus")}
    fs, _ = pc.findings({"components": comps, "nets": nets}, RAILS,
                        lambda n: n.upper() == "GND")
    return [f for f in fs if f["kind"] == "pin_level"]


def test_a_connector_named_by_its_footprint_is_a_port():
    assert pc.is_port("Z401", {"footprint": "bus:Bus_Edge_Connector"})
    assert not pc.is_port("U1", {"footprint": "Socket:DIP-20"})
    assert _edge("bus:Bus_Edge_Connector") == []
    assert len(_edge("Package_DIP:DIP-40")) == 1


def _sev(fs):
    return sorted((f["kind"], f["severity"]) for f in fs)


def test_reset_severities():
    # open: many parts pull it up themselves (a note to check the
    # datasheet); on a net with no pull (warning); pulled low holds it in
    # reset (error)
    open_rst = _mcu([])
    open_rst["/NRST"] = [_m("U1", "3", "NRST", "input")]
    assert _sev(_find(open_rst, kinds={"pin_open"})) == [("pin_open",
                                                         "info")]
    rc = _mcu([_m("C2", "1")], {"GND": [
        _m("U1", "2", "VSS", "power_in"), _m("C1", "2"), _m("C2", "2")]})
    assert _find(rc, kinds={"pin_undriven"}) == []   # internal pull + cap
    header = _mcu([_m("J1", "3", "RST")])
    assert _sev(_find(header, kinds={"pin_undriven"})) == [
        ("pin_undriven", "warning")]
    low = _mcu([_m("R1", "1")], {"GND": [_m("U1", "2", "VSS", "power_in"),
                                       _m("C1", "2"), _m("R1", "2")]})
    assert _sev(_find(low, kinds={"pin_level"})) == [("pin_level", "error")]


def test_a_supply_pin_left_open_is_found():
    nets = {"+3V3": [_m("U1", "1", "VDD", "power_in"), _m("C1", "1")],
            "GND": [_m("U1", "2", "VSS", "power_in"), _m("C1", "2")],
            "unconnected-(U1-Pad5)": [_m("U1", "5", "VDDA", "power_in")]}
    fs = _find(nets, kinds={"pin_open"})
    assert [(f["refs"], f["pin_number"]) for f in fs] == [(["U1"], "5")]


def _en_via(jp_lib):
    nets = {"+3V3": [_m("U2", "1", "VIN", "power_in"), _m("JP1", "1"),
                     _m("C1", "1")],
            "GND": [_m("U2", "2", "GND", "power_in"), _m("C1", "2")],
            "/EN": [_m("U2", "3", "EN", "input"), _m("JP1", "2")]}
    refs = {m["ref"] for ms in nets.values() for m in ms}
    comps = {r: {"value": "x"} for r in refs}
    comps["JP1"] = {"value": "JP", "libsource": ("Jumper", jp_lib)}
    fs, _ = pc.findings({"components": comps, "nets": nets}, RAILS,
                        lambda n: n.upper() == "GND")
    return _sev(f for f in fs if f["kind"].startswith("pin_"))


def test_a_jumper_drawn_closed_ties_the_pin():
    assert _en_via("SolderJumper_2_Bridged") == []


def test_an_open_jumper_is_momentary_and_only_a_warning():
    assert _en_via("SolderJumper_2_Open") == [("pin_undriven", "warning")]


def test_a_colon_in_a_pin_number_keeps_the_contract():
    nets = {"+3V3": [_m("U1", "1", "VDD", "power_in"), _m("C1", "1")],
            "GND": [_m("U1", "2", "VSS", "power_in"), _m("C1", "2"),
                    _m("R1", "2")],
            "/NRST": [_m("U1", "A:3", "NRST", "input"), _m("R1", "1")]}
    fs = _find(nets, kinds={"pin_level"})
    assert [(f["pin_number"], f["contract"]) for f in fs] == [
        ("A:3", "reset_low")]


def test_supply_names_need_power_in_for_the_short_ones():
    # a pin called IN is a rail only when the symbol types it power_in
    for ptype, rail in (("power_in", True), ("input", False)):
        m = _m("U1", "4", "IN", ptype)
        assert pc._supply_in(m) is rail
    assert pc._supply_in(_m("U1", "4", "VDD", "passive"))


def test_pins_a_datasheet_row_judges_are_skipped():
    import netlist_audit as na
    nets = {"/EN": [_m("U1", "4", "EN", "input")],
            "/PG": [_m("U1", "5", "PG", "output")]}
    comps = {"U1": {"value": "TPS1"}}
    cp = {"U1": {"4": "/EN", "5": "/PG"}}
    specs = [{"match": "^TPS1$", "pins": [{"pin": "EN", "allow": ["high"]},
                                         {"pin": "PG", "note": "x"}]}]
    assert na._pin_states_covered(nets, comps, cp, specs) == {("U1", "4")}

"""scripts/lib/pin_contracts.py: the PCB adapter of eng.contracts (pin
contracts on a netlist), as netlist_audit's rule 38 runs it."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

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
    assert _sev(_find(nets, kinds={"pin_undriven", "pin_level"})) == [
        ("pin_undriven", "warning")]   # the board on the header may drive it


def test_name_direction_tx_pin_on_rx_net():
    nets = {"/CONSOLE_RX": [_m("U1", "10", "USART1_TX/PA9", "bidirectional"),
                            _m("J1", "2")],
            "/CONSOLE_TX": [_m("U1", "11", "USART1_RX/PA10", "bidirectional"),
                            _m("J1", "3")]}
    fs = _find(nets, kinds={"pin_net_direction"})
    assert {f["net"] for f in fs} == {"/CONSOLE_RX", "/CONSOLE_TX"}
    assert all(f["severity"] == "warning" for f in fs)
    assert sorted(a for f in fs for a in f["at"]) == ["U1.10", "U1.11"]


def test_name_direction_judges_the_primary_name_only():
    # PA9 is the pin; USART1_TX is one thing it can be, not what it is here
    nets = {"/CONSOLE_RX": [_m("U1", "10", "PA9/USART1_TX", "bidirectional"),
                            _m("J1", "2")],
            "/CONSOLE_TX": [_m("U1", "11", "PA10/USART1_RX", "bidirectional"),
                            _m("J1", "3")]}
    assert _find(nets, kinds={"pin_net_direction"}) == []


def test_an_ethernet_phy_names_txd_from_the_mac():
    # the PHY's TXD0 is an input from the MAC's TXD0: not two transmitters
    nets = {"/RMII_TXD0": [_m("U1", "30", "ETH_TXD0", "output"),
                           _m("U5", "17", "TXD0", "input")],
            "/RMII_TXEN": [_m("U1", "31", "ETH_TXEN", "output"),
                           _m("U5", "16", "TXEN", "input")],
            "/RMII_RXD0": [_m("U1", "32", "ETH_RXD0", "input"),
                           _m("U5", "8", "RXD0", "output")]}
    assert _find(nets, kinds={"pin_net_direction"}) == []
    # without the PHY's TXEN pin, nothing marks it a PHY: TX meets TX
    # and RX meets RX
    del nets["/RMII_TXEN"]
    assert sorted(f["net"] for f in _find(nets, kinds={"pin_net_direction"})
                  ) == ["/RMII_RXD0", "/RMII_TXD0"]


def test_an_rs485_transceiver_is_a_relay():
    nets = {"/TX": [_m("U1", "10", "TXD", "output"),
                    _m("U6", "4", "TXD", "input")],
            "/A": [_m("U6", "6", "A", "bidirectional"), _m("J1", "1")],
            "/B": [_m("U6", "7", "B", "bidirectional"), _m("J1", "2")],
            "/DE": [_m("U6", "3", "DE", "input"), _m("U1", "12", "PB1")],
            "/RE": [_m("U6", "2", "~{RE}", "input"), _m("U1", "13", "PB2")]}
    assert _find(nets, kinds={"pin_net_direction"}) == []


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
    assert fs[0]["at"] == ["D1"]


def test_a_diode_needs_named_pins_for_a_direction():
    # pins 1 and 2 (or A1/A2 of a bidirectional TVS) say no polarity
    assert pc._anode_cathode({"1": {"net": "a", "pinfunction": ""},
                              "2": {"net": "b", "pinfunction": ""}}) is None
    assert pc._anode_cathode({"1": {"net": "a", "pinfunction": "1"},
                              "2": {"net": "b", "pinfunction": "2"}}) is None
    assert pc._anode_cathode({"1": {"net": "a", "pinfunction": "A1"},
                              "2": {"net": "b", "pinfunction": "A2"}}) is None
    assert pc._anode_cathode({"1": {"net": "k", "pinfunction": "K"},
                              "2": {"net": "a", "pinfunction": "A"}}) == (
        "a", "k")


def test_two_outputs_on_one_net_contend():
    nets = {"/LINK": [_m("U1", "10", "TXD", "output"),
                      _m("U3", "4", "TXD", "output")]}
    fs = _find(nets, kinds={"pin_contention"})
    assert len(fs) == 1 and set(fs[0]["refs"]) == {"U1", "U3"}
    assert sorted(fs[0]["at"]) == ["U1.10", "U3.4"]


def _edge(footprint):
    # EN pulled low, and a bus edge connector named Z401 on the same net
    # (a bare CE's level isn't judged since #1690, so EN stands in)
    nets = {"+5V": [_m("U4", "20", "VCC", "power_in"), _m("C1", "1")],
            "GND": [_m("U4", "10", "GND", "power_in"), _m("C1", "2"),
                    _m("R1", "2")],
            "/ROMCS": [_m("U4", "19", "EN", "input"), _m("R1", "1"),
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
    assert [(f["refs"], f["pin_number"], f["at"], f["severity"])
            for f in fs] == [(["U1"], "5", ["U1.5"], "error")]


def test_a_supply_pin_flagged_no_connect_is_a_warning():
    nets = {"+3V3": [_m("U1", "1", "VDD", "power_in"), _m("C1", "1")],
            "GND": [_m("U1", "2", "VSS", "power_in"), _m("C1", "2")],
            "unconnected-(U1-Pad5)": [_m("U1", "5", "VDDA",
                                         "power_in+no_connect")]}
    assert _sev(_find(nets, kinds={"pin_open"})) == [("pin_open", "warning")]


def _open_ctl(func="EN", ptype="input", extra=None, comps=None, skip=()):
    nets = {"+5V": [_m("U2", "1", "VIN", "power_in"), _m("C1", "1")],
            "GND": [_m("U2", "2", "GND", "power_in"), _m("C1", "2")],
            "unconnected-(U2-Pad3)": [_m("U2", "3", func, ptype)]}
    for net, ms in (extra or {}).items():
        nets[net] = nets.get(net, []) + ms
    parsed = {"components": {"U2": {"value": "x", **(comps or {})},
                             "C1": {"value": "1u"}}, "nets": nets}
    return [(f["kind"], f["severity"], f["at"])
            for f in pc.open_controls(parsed, set(skip))]


def test_a_control_input_left_open_without_a_flag_is_a_warning():
    want = [("pin_open", "warning", ["U2.3"])]
    for func in ("EN", "~{CS}", "NSLEEP", "ON/~{OFF}", "~{ON}/OFF", "RUN",
                 "~OE"):
        assert _open_ctl(func) == want, func
    assert _open_ctl("EN", "passive") == want
    # findings() carries it
    nets = {"unconnected-(U2-Pad3)": [_m("U2", "3", "EN", "input")]}
    assert _sev(_find(nets, kinds={"pin_open"})) == [("pin_open", "warning")]


def test_a_control_input_open_on_purpose_is_quiet():
    # the designer's no-connect flag
    assert _open_ctl("EN", "input+no_connect") == []
    # not a control input, or an output that shares the name
    assert _open_ctl("INT") == [] and _open_ctl("RUN", "output") == []
    # a second EN pin of the part is wired
    assert _open_ctl(extra={"+5V": [_m("U2", "4", "EN", "input")]}) == []
    # not fitted, a module with its own pulls, or a pin a datasheet row
    # speaks for; a reset is the reset contracts' to say
    assert _open_ctl(comps={"dnp": True}) == []
    assert _open_ctl(comps={"footprint": "RF_Module:ESP32"}) == []
    assert _open_ctl(skip=[("U2", "3")]) == []
    assert _open_ctl("~{RESET}") == []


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


def _en_via3(jp_lib):
    # a 3-pad jumper picks EN's level: pad 1 to +3V3, 2 to EN, 3 to GND
    nets = {"+3V3": [_m("U2", "1", "VIN", "power_in"), _m("JP1", "1"),
                     _m("C1", "1")],
            "GND": [_m("U2", "2", "GND", "power_in"), _m("C1", "2"),
                    _m("JP1", "3")],
            "/EN": [_m("U2", "3", "EN", "input"), _m("JP1", "2")]}
    refs = {m["ref"] for ms in nets.values() for m in ms}
    comps = {r: {"value": "x"} for r in refs}
    comps["JP1"] = {"value": "JP", "libsource": ("Jumper", jp_lib)}
    fs, _ = pc.findings({"components": comps, "nets": nets}, RAILS,
                        lambda n: n.upper() == "GND")
    return _sev(f for f in fs if f["kind"].startswith("pin_"))


def test_a_3_pad_jumper_drawn_bridged_ties_its_named_pads():
    assert _en_via3("SolderJumper_3_Bridged12") == []
    # open, it picks EN's level from either rail at assembly: no finding
    assert _en_via3("SolderJumper_3_Open") == []
    assert pc._bridged({"libsource": ("Jumper", "SolderJumper_3_Bridged123")}
                       ) == {"1", "2", "3"}


def test_an_open_3_pad_jumper_to_one_rail_only_is_a_warning():
    # pad 3 goes nowhere: left open, EN floats
    nets = {"+3V3": [_m("U2", "1", "VIN", "power_in"), _m("JP1", "1"),
                     _m("C1", "1")],
            "GND": [_m("U2", "2", "GND", "power_in"), _m("C1", "2")],
            "/EN": [_m("U2", "3", "EN", "input"), _m("JP1", "2")],
            "/SPARE": [_m("JP1", "3"), _m("J1", "1")]}
    refs = {m["ref"] for ms in nets.values() for m in ms}
    comps = {r: {"value": "x"} for r in refs}
    comps["JP1"] = {"value": "JP",
                    "libsource": ("Jumper", "SolderJumper_3_Open")}
    fs, _ = pc.findings({"components": comps, "nets": nets}, RAILS,
                        lambda n: n.upper() == "GND")
    assert _sev(f for f in fs if f["kind"] == "pin_undriven") == [
        ("pin_undriven", "warning")]


def test_resistor_arrays_pair_their_pins():
    ps = {str(i): {"net": f"n{i}"} for i in range(1, 9)}
    assert sorted(pc._array_pairs(ps, {})) == [
        ("n1", "n8"), ("n2", "n7"), ("n3", "n6"), ("n4", "n5")]
    bussed = {str(i): {"net": f"n{i}"} for i in range(1, 6)}
    assert sorted(pc._array_pairs(bussed, {})) == [
        ("n1", "n2"), ("n1", "n3"), ("n1", "n4"), ("n1", "n5")]
    assert len(pc._array_pairs(ps, {"libsource": ("R", "R_Network08")})) == 7
    pot = {str(i): {"net": f"n{i}"} for i in range(1, 4)}
    assert len(pc._array_pairs(pot, {})) == 3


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
    # VINP/VINN are a differential input, VIN2 a second supply
    assert not pc._supply_in(_m("U1", "4", "VINP", "input"))
    assert not pc._supply_in(_m("U1", "4", "VINN", "input"))
    assert pc._supply_in(_m("U1", "4", "VIN2", "passive"))


def test_pins_a_datasheet_row_judges_are_skipped():
    import netlist_audit as na
    nets = {"/EN": [_m("U1", "4", "EN", "input")],
            "/PG": [_m("U1", "5", "PG", "output")]}
    comps = {"U1": {"value": "TPS1"}}
    cp = {"U1": {"4": "/EN", "5": "/PG"}}
    specs = [{"match": "^TPS1$", "pins": [{"pin": "EN", "allow": ["high"]},
                                         {"pin": "PG", "note": "x"}]}]
    assert na._pin_states_covered(nets, comps, cp, specs) == {("U1", "4")}


def test_an_alternate_bus_name_does_not_mute_the_part():
    # IO23 can be the Ethernet MDC; here it is a GPIO, and the part's TX
    # pin on an RX net is still judged
    nets = {"/CONSOLE_RX": [_m("U1", "10", "U0TXD/IO1", "bidirectional"),
                            _m("J1", "2")],
            "/MDIO_CLK": [_m("U1", "20", "IO23/MDC", "bidirectional"),
                          _m("J1", "4")]}
    assert [f["net"] for f in _find(nets, kinds={"pin_net_direction"})] == [
        "/CONSOLE_RX"]


def test_a_sip_pack_pairs_adjacent_pins():
    ps = {str(i): {"net": f"n{i}"} for i in range(1, 9)}
    assert sorted(pc._array_pairs(ps, {"libsource": ("R", "R_Pack04_SIP")})
                  ) == [("n1", "n2"), ("n3", "n4"), ("n5", "n6"), ("n7", "n8")]


def test_an_active_high_reset_with_only_a_cap_is_a_note():
    nets = {"+3V3": [_m("U1", "1", "VDD", "power_in"), _m("C1", "1")],
            "GND": [_m("U1", "2", "VSS", "power_in"), _m("C1", "2"),
                    _m("C2", "2")],
            "/RESET": [_m("U1", "3", "RESET", "input"), _m("C2", "1")]}
    assert _sev(_find(nets, kinds={"pin_undriven"})) == [
        ("pin_undriven", "info")]


def test_a_normally_closed_jumper_ties_the_pin():
    assert _en_via("Jumper_NC_Small") == []
    assert _en_via("Jumper_NO_Small") == [("pin_undriven", "warning")]


SLIDE = {"value": "POWER", "footprint": "lib:SW-TH_SS-12D07-X-X",
         "libsource": ("lib", "SS-12D07-6")}


def _switched_en(sw_ref, throw_net, pull_net, sw=SLIDE, en="EN",
                 extra=None, en_pad="2", throw_pad="1"):
    # EN on a switch's common, pulled to `pull_net` by R1; the switch's
    # throw goes to `throw_net`
    nets = {"+3V3": [_m("U2", "1", "VIN", "power_in"), _m("C1", "1")],
            "GND": [_m("U2", "2", "GND", "power_in"), _m("C1", "2")],
            "/EN": [_m("U2", "3", en, "input"), _m("R1", "1"),
                    _m(sw_ref, en_pad)],
            "/VOUT": [_m("U2", "4", "VOUT", "power_out"), _m("C2", "1")]}
    nets["GND"].append(_m("C2", "2"))
    nets.setdefault(pull_net, []).append(_m("R1", "2"))
    nets.setdefault(throw_net, []).append(_m(sw_ref, throw_pad))
    for net, ms in (extra or {}).items():
        nets.setdefault(net, []).extend(ms)
    refs = {m["ref"] for ms in nets.values() for m in ms}
    comps = {r: {"value": "x"} for r in refs}
    comps[sw_ref] = dict(sw)
    fs, _ = pc.findings({"components": comps, "nets": nets}, RAILS,
                        lambda n: n.upper() == "GND")
    fs = [f for f in fs if f["kind"].startswith("pin_")]
    return [(f["kind"], f["severity"]) for f in fs], fs


def test_a_slide_switch_to_the_rail_over_a_pulldown_is_a_switched_enable():
    # the usual power switch: off pulled low, on tied to the rail
    sev, fs = _switched_en("SW1", "+3V3", "GND")
    assert sev == [("pin_level", "warning")]
    assert "SW1" in fs[0]["msg"] and "runs only while" in fs[0]["msg"]
    assert fs[0]["refs"] == ["U2", "SW1"]


def test_a_slide_switch_to_ground_over_a_pullup_on_an_active_low_pin():
    sev, _ = _switched_en("SW1", "GND", "+3V3", en="~{EN}")
    assert sev == [("pin_level", "warning")]


def test_a_switch_to_ground_over_a_pulldown_is_still_an_error():
    # closed or open, EN sits low: the part never runs
    sev, _ = _switched_en("SW1", "GND", "GND")
    assert sev == [("pin_level", "error")]


def test_a_push_button_to_the_rail_is_still_an_error():
    # the part would run only while the button is held
    tact = {"value": "KEY 1", "libsource": ("lib", "TS-1187A-B-A-B"),
            "footprint": "lib:SW-SMD_4P-L5.1-W5.1"}
    assert _switched_en("BTN1", "+3V3", "GND", sw=SLIDE)[0] == [
        ("pin_level", "error")]
    assert _switched_en("SW1", "+3V3", "GND", sw=tact)[0] == [
        ("pin_level", "error")]


def test_a_switch_the_names_leave_unclear_is_still_an_error():
    assert _switched_en("SW1", "+3V3", "GND", sw={"value": "x"})[0] == [
        ("pin_level", "error")]


def test_a_switch_to_the_parts_own_output_is_still_an_error():
    sev, _ = _switched_en("SW1", "/VOUT", "GND")
    assert sev == [("pin_level", "error")]


def test_a_switch_to_a_net_that_is_only_pulled_up_is_still_an_error():
    sev, _ = _switched_en("SW1", "/PU", "GND",
                          extra={"/PU": [_m("R2", "1")],
                                 "+3V3": [_m("R2", "2")]})
    assert sev == [("pin_level", "error")]


def test_a_slide_switch_with_a_grounded_mounting_pad_is_a_switched_enable():
    sev, _ = _switched_en("SW1", "+3V3", "GND",
                          extra={"GND": [_m("SW1", "EH")],
                                 "unconnected-(SW1-Pad3)": [_m("SW1", "3")]})
    assert sev == [("pin_level", "warning")]


def test_a_mounting_pad_to_ground_does_not_set_an_active_low_pin():
    # the shell pad on GND is not a contact: ~EN only ever sits high
    sev, _ = _switched_en("SW1", "/NC", "+3V3", en="~{EN}",
                          extra={"GND": [_m("SW1", "EH")]})
    assert sev == [("pin_level", "error")]


KICAD_SPDT = {"value": "PWR", "libsource": ("Switch", "SW_SPDT"),
              "footprint": "Button_Switch_SMD:SW_SPDT_PCM12"}


def test_a_stock_kicad_slide_switch_is_a_switched_enable():
    sev, _ = _switched_en("SW1", "+3V3", "GND", sw=KICAD_SPDT,
                          extra={"/NC3": [_m("SW1", "3")]})
    assert sev == [("pin_level", "warning")]


def test_a_generic_spst_symbol_on_a_tact_part_is_still_an_error():
    tact = {"value": "EN", "libsource": ("Switch", "SW_SPST"),
            "footprint": "Button_Switch_SMD:SW_SPST_B3U-1000P"}
    sev, _ = _switched_en("SW1", "+3V3", "GND", sw=tact)
    assert sev == [("pin_level", "error")]
    bare = {"value": "EN", "libsource": ("Switch", "SW_SPST")}
    sev, _ = _switched_en("SW1", "+3V3", "GND", sw=bare)
    assert sev == [("pin_level", "error")]


def test_a_numbered_shell_pad_to_ground_does_not_set_an_active_low_pin():
    sev, _ = _switched_en("SW1", "/NC", "+3V3", en="~{EN}",
                          extra={"GND": [_m("SW1", "4")]})
    assert sev == [("pin_level", "error")]


MSK12 = {"value": "MSK12C02", "footprint": "lib:SW-SMD_MSK12C02",
         "libsource": ("lib", "MSK12C02")}


@pytest.mark.parametrize("sw", [MSK12, SLIDE, KICAD_SPDT])
def test_a_one_pole_switch_with_a_numbered_shell_is_a_switched_enable(sw):
    # #2000: MSK12C02's metal shell is pad 4, on ground
    sev, _ = _switched_en("SW1", "+3V3", "GND", sw=sw,
                          extra={"GND": [_m("SW1", "4")],
                                 "unconnected-(SW1-Pad3)": [_m("SW1", "3")]})
    assert sev == [("pin_level", "warning")]


@pytest.mark.parametrize("sw", [MSK12, SLIDE, KICAD_SPDT])
def test_a_one_pole_switchs_numbered_shell_is_not_a_contact(sw):
    sev, _ = _switched_en("SW1", "/NC", "+3V3", sw=sw, en="~{EN}",
                          extra={"GND": [_m("SW1", "4")]})
    assert sev == [("pin_level", "error")]


def test_throw_to_throw_on_a_slide_switch_is_still_an_error():
    # EN on throw 1, +3V3 on throw 3, common on an LED: EN never goes high
    sev, _ = _switched_en("SW1", "+3V3", "GND", en_pad="1", throw_pad="3",
                          extra={"/LED": [_m("SW1", "2"), _m("R3", "1")],
                                 "GND": [_m("R3", "2")]})
    assert sev == [("pin_level", "error")]


def test_a_multi_pole_switch_with_unused_pads_is_still_an_error():
    dpdt = {"value": "DPDT", "libsource": ("Switch", "SW_DPDT_x2")}
    sev, _ = _switched_en("SW1", "GND", "GND", sw=dpdt,
                          extra={"+3V3": [_m("SW1", "4")],
                                 "unconnected-(SW1-Pad5)": [_m("SW1", "5")],
                                 "unconnected-(SW1-Pad6)": [_m("SW1", "6")]})
    assert sev == [("pin_level", "error")]


def test_a_multi_pole_switch_is_still_an_error():
    # pole 1 joins EN and GND, pole 2 +3V3 and a load: EN never goes high
    dpdt = {"value": "DPDT", "libsource": ("Switch", "SW_DPDT_x2")}
    sev, _ = _switched_en("SW1", "GND", "GND", sw=dpdt,
                          extra={"+3V3": [_m("SW1", "4")],
                                 "/LOAD": [_m("SW1", "5"), _m("R3", "1")],
                                 "GND": [_m("R3", "2")]})
    assert sev == [("pin_level", "error")]


def test_control_names_without_a_contract_are_still_controls():
    """is_control (#2231) reads more names than the contracts do: a pin
    with no known active level is still a control that mustn't float."""
    for name in ("EN", "ON/OFF", "RUN", "INH", "EN1", "EN/UVLO", "~{SHDN}",
                 "NMUTE", "SDB", "SEL", "MODE", "NRST", "BOOT0"):
        assert pc.is_control(name, "5"), name
    for name in ("SS", "ID", "GPIO0", "PB3", "VOUT", "FB", "PG", "SCL", "NC",
                 "", "~"):
        assert not pc.is_control(name, "5"), name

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

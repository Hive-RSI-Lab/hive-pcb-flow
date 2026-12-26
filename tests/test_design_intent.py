"""netlist_audit rules 34-36, wiring against design intent (#1137), and
rule 8b, a CC or left/right pair crossed on purpose (#843), and rule 8c,
a parallel bus wired end for end (#1760).

Each rule gets a planted fault and a quiet twin that differs only in the
wiring the rule judges; the constraints key design_intent gets its lint.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import constraints_lint  # noqa: E402
import netlist_audit as na  # noqa: E402


def _netlist(nets: dict, comps=()) -> str:
    """Synthetic kicadsexpr netlist; a node is (ref, pin, pintype[, func])."""
    comp_s = "".join(f'(comp (ref "{r}") (value "{v}") (footprint "{f}"))'
                     for r, v, f in comps)
    net_s = ""
    for i, (name, nodes) in enumerate(nets.items(), 1):
        node_s = ""
        for node in nodes:
            r, p, t = node[:3]
            func = f' (pinfunction "{node[3]}")' if len(node) > 3 else ""
            node_s += f'(node (ref "{r}") (pin "{p}"){func} (pintype "{t}"))'
        net_s += f'(net (code "{i}") (name "{name}") {node_s})'
    return f'(export (version "E") (components {comp_s}) (nets {net_s}))'


def _audit(tmp_path, nets, comps, constraints=None, tag="a"):
    d = tmp_path / tag
    d.mkdir()
    (d / "board.net").write_text(_netlist(nets, comps), encoding="utf-8")
    (d / "constraints.json").write_text(json.dumps(constraints or {}),
                                        encoding="utf-8")
    payload, _ = na.run(["--constraints", str(d / "constraints.json"),
                         "--netlist", str(d / "board.net")])
    return payload


def _fired(payload, kind):
    return sorted(v.get("net") or "" for v in payload["violations"]
                  if v["kind"] == kind)


def _mcu_fill(ref="U1", start=10, n=20):
    """Enough other pins that REF counts as a bus master (20 or more)."""
    return {f"/IO{i}": [(ref, str(i), "bidirectional", f"GPIO{i}"),
                        ("R9", str(i), "passive")]
            for i in range(start, start + n)}


# ------------------------------------------------- 34 bus_member_dropped

def _z80(iorq_to=()):
    nets = {
        "/ZXMREQ": [("U1", "1", "input"), ("J1", "1", "passive")],
        "/ZXRD": [("U1", "2", "input"), ("J1", "2", "passive")],
        "/ZXWR": [("U1", "3", "input"), ("J1", "3", "passive")],
        "/ZXIORQ": [("J1", "4", "passive"), *iorq_to],
        "GND": [("J1", "5", "passive"), ("U1", "50", "power_in")],
    }
    nets.update(_mcu_fill())
    comps = [("U1", "Pico", "RPi_Pico"), ("J1", "ZXBus", "Edge"),
             ("R9", "R", "R0603"), ("U2", "74HC32", "SOIC-14")]
    return nets, comps


def test_bus_member_reaching_only_the_connector_fires(tmp_path):
    nets, comps = _z80()
    assert _fired(_audit(tmp_path, nets, comps),
                  "bus_member_dropped") == ["/ZXIORQ"]


def test_bus_member_read_by_the_master_is_quiet(tmp_path):
    nets, comps = _z80(iorq_to=[("U1", "4", "input")])
    assert _fired(_audit(tmp_path, nets, comps), "bus_member_dropped") == []


def test_bus_member_read_by_another_chip_is_quiet(tmp_path):
    # pico-if1 v1.3: a gate takes MREQ for the ROM, the I/O Pico needs none
    nets, comps = _z80(iorq_to=[("U2", "1", "input")])
    assert _fired(_audit(tmp_path, nets, comps), "bus_member_dropped") == []


def test_bus_member_stated_unread_is_quiet(tmp_path):
    nets, comps = _z80()
    cons = {"design_intent": {"bus_unread": [
        {"net": "/ZXIORQ", "why": "a memory-only device"}]}}
    assert _fired(_audit(tmp_path, nets, comps, cons),
                  "bus_member_dropped") == []


# ------------------------------------------------------ 35 uart_direction

def _uart(net, value="RP2040", func="GPIO0"):
    nets = {net: [("U1", "2", "bidirectional", func),
                  ("J1", "1", "passive")],
            "GND": [("U1", "1", "power_in", "GND"), ("J1", "2", "passive")]}
    comps = [("U1", value, "QFN-56"), ("J1", "Conn", "PinHeader_1x02")]
    return nets, comps


def test_uart_tx_on_a_receive_line_fires(tmp_path):
    # RP2040 GPIO0 is UART0 TX (pico-sdk io_bank0.h, function 2)
    nets, comps = _uart("/RX_FROM_AUX")
    assert _fired(_audit(tmp_path, nets, comps),
                  "uart_direction") == ["/RX_FROM_AUX"]


def test_uart_tx_on_a_transmit_line_is_quiet(tmp_path):
    nets, comps = _uart("/TX_TO_AUX")
    assert _fired(_audit(tmp_path, nets, comps), "uart_direction") == []


def test_stated_module_maps_its_header_pins(tmp_path):
    # smart-lcc: the Nano RP2040 Connect drawn with a Nano 33 IoT's value;
    # its D1 is GPIO0, UART0 TX
    cons = {"design_intent": {"modules": [
        {"ref": "U1", "is": "Arduino Nano RP2040 Connect",
         "why": "BOM names the RP2040 Connect"}]}}
    nets, comps = _uart("/RX_FROM_AUX", value="ABX00027", func="D1")
    assert _fired(_audit(tmp_path, nets, comps, cons, tag="a"),
                  "uart_direction") == ["/RX_FROM_AUX"]
    nets, comps = _uart("/TX_TO_AUX", value="ABX00027", func="D1")
    assert _fired(_audit(tmp_path, nets, comps, cons, tag="b"),
                  "uart_direction") == []


# ------------------------------------------- 35a a plain TX/RX pair crossed

def _pair(tx_net, rx_net, value, tx, rx, more=()):
    """An MCU whose TX and RX pins go to these nets, each to a header."""
    nets = {tx_net: [("U1", "2", "bidirectional", tx), ("J1", "1", "passive")],
            rx_net: [("U1", "3", "bidirectional", rx), ("J1", "2", "passive")],
            "GND": [("U1", "1", "power_in", "GND"), ("J1", "3", "passive")]}
    comps = [("U1", value, "QFN-48"), ("J1", "Conn", "PinHeader_1x03")]
    for net, ref, pin, func in more:
        nets[net].append((ref, pin, "passive", func))
        comps.append((ref, "CH340C", "SOIC-16"))
    return nets, comps


@pytest.mark.parametrize("value,tx,rx", [
    ("STM32L151C8T6A", "PA9", "PA10"),       # uart_fixed: the whole family
    ("STM32C051C8T6", "PA9", "PA10"),        # an mcus row with no uart table
    ("ATSAM4LC8A", "PA12", "PA11"),
    ("RP2040", "GPIO0", "GPIO1"),
    ("ESP32-C3-WROOM-02", "IO21/TXD", "IO20/RXD"),
    ("ESP32-C3-MINI-1", "GPIO21/U0TXD", "GPIO20/U0RXD"),
])
def test_crossed_uart_pair_fires_and_the_straight_one_is_quiet(
        tmp_path, value, tx, rx):
    nets, comps = _pair("/CONSOLE_RX", "/CONSOLE_TX", value, tx, rx)
    out = _audit(tmp_path, nets, comps, tag="a")
    hits = [v for v in out["violations"] if v["kind"] == "uart_direction"]
    assert [v["at"] for v in hits] == [["U1.2", "U1.3"]]
    nets, comps = _pair("/CONSOLE_TX", "/CONSOLE_RX", value, tx, rx)
    assert _fired(_audit(tmp_path, nets, comps, tag="b"),
                  "uart_direction") == []


def test_crossed_uart_pair_with_pull_ups_fires(tmp_path):
    # the pull-ups lead to the rail, and the rail to every chip
    nets, comps = _pair("/CONSOLE_RX", "/CONSOLE_TX", "RP2040",
                        "GPIO0", "GPIO1")
    nets["+3V3"] = [("U1", "4", "power_in", "VDD"),
                    ("U2", "1", "power_in", "VCC")]
    comps.append(("U2", "W25Q128", "SOIC-8"))
    for ref, net in (("R1", "/CONSOLE_RX"), ("R2", "/CONSOLE_TX")):
        nets[net].append((ref, "1", "passive"))
        nets["+3V3"].append((ref, "2", "passive"))
        comps.append((ref, "100k", "R_0402"))
    hits = [v for v in _audit(tmp_path, nets, comps)["violations"]
            if v["kind"] == "uart_direction"]
    assert [v["at"] for v in hits] == [["U1.2", "U1.3"]]


@pytest.mark.parametrize("tag,args", [
    # named from the far end
    ("far", ("/GPS_RX", "/GPS_TX", "RP2040", "GPIO0", "GPIO1")),
    # GPIO2 has no TX or RX: only one line is known to be crossed
    ("half", ("/RX", "/TX", "RP2040", "GPIO0", "GPIO2")),
    # a USB bridge isn't the board's MCU: the names are the MCU's
    ("bridge", ("/UART_RX", "/UART_TX", "CH340C", "TXD", "RXD")),
    # some STM32H5 pins run both ways
    ("h5", ("/RX", "/TX", "STM32H503CBT6", "PA2", "PA3")),
])
def test_uart_pair_that_may_be_right_is_quiet(tmp_path, tag, args):
    nets, comps = _pair(*args)
    assert _fired(_audit(tmp_path, nets, comps, tag=tag),
                  "uart_direction") == []


def test_uart_pair_that_meets_another_chip_is_quiet(tmp_path):
    # the names may be the bridge's
    nets, comps = _pair("/RX", "/TX", "RP2040", "GPIO0", "GPIO1",
                        more=[("/RX", "U2", "3", "RXD")])
    assert _fired(_audit(tmp_path, nets, comps), "uart_direction") == []


# ----------------------------------------------- 35b uart_flow_swap (#1734)

def _flow(b_func, a_type="output", b_type="output", b_value="CP2102N",
          extra=(), a_func="~{RTS}", a_value="FT231XS"):
    nets = {"/FLOW": [("U1", "3", a_type, a_func), ("U2", "7", b_type, b_func),
                      *extra],
            "GND": [("U1", "1", "power_in", "GND"),
                    ("U2", "1", "power_in", "GND")]}
    comps = [("U1", a_value, "SSOP-20"), ("U2", b_value, "QFN-24")]
    return nets, comps


def _judged(payload):
    return [n for n in payload.get("not_judged", [])
            if n.startswith("uart_flow_swap")]


def test_rts_on_rts_both_outputs_fires(tmp_path):
    nets, comps = _flow("RTS")
    p = _audit(tmp_path, nets, comps)
    assert _fired(p, "uart_flow_swap") == ["/FLOW"]
    assert p["uart_flow_pairs_checked"] == 1


def test_rts_on_cts_is_quiet(tmp_path):
    nets, comps = _flow("CTS", b_type="input")
    p = _audit(tmp_path, nets, comps)
    assert _fired(p, "uart_flow_swap") == []
    assert _judged(p) == []


def test_cts_on_cts_through_a_series_resistor_fires(tmp_path):
    nets = {"/CTS_A": [("U1", "3", "input", "~{CTS}"), ("R1", "1", "passive")],
            "/CTS_B": [("R1", "2", "passive"), ("U2", "7", "input", "CTS")]}
    comps = [("U1", "FT231XS", "SSOP-20"), ("U2", "CP2102N", "QFN-24"),
             ("R1", "100", "R_0402")]
    assert _fired(_audit(tmp_path, nets, comps), "uart_flow_swap") != []


def test_cts_on_cts_with_a_driver_on_the_line_is_not_judged(tmp_path):
    nets, comps = _flow("CTS", a_func="~{CTS}", a_type="input",
                        b_type="input", extra=[("U3", "5", "output", "Y")])
    p = _audit(tmp_path, nets, comps)
    assert _fired(p, "uart_flow_swap") == []
    assert len(_judged(p)) == 1


def test_passive_pins_on_two_dte_parts_warn(tmp_path):
    # STM32 USART2_RTS on an FT231X RTS#: both name from the DTE side
    nets, comps = _flow("PA1/USART2_RTS", a_type="passive", b_type="passive",
                        b_value="STM32F401CCUx")
    p = _audit(tmp_path, nets, comps)
    hits = [x for x in p["violations"] if x["kind"] == "uart_flow_swap"]
    assert [x["severity"] for x in hits] == ["warning"]


def test_passive_pins_on_a_modem_are_not_judged(tmp_path):
    # SIMCom and Quectel name RTS as their input: straight may be right
    nets, comps = _flow("RTS", a_type="passive", b_type="passive",
                        b_value="SIM7600G")
    p = _audit(tmp_path, nets, comps)
    assert _fired(p, "uart_flow_swap") == []
    assert len(_judged(p)) == 1


def test_muxed_gpio_is_not_read_as_a_flow_pin(tmp_path):
    nets, comps = _flow("GPIO15/U0RTS/ADC2_CH3/TOUCH3")
    p = _audit(tmp_path, nets, comps)
    assert _fired(p, "uart_flow_swap") == []
    assert p["uart_flow_pairs_checked"] == 0


def test_flow_role_reads_names():
    assert na._flow_role("~{RTS}") == "RTS"
    assert na._flow_role("PA12/USART1_RTS") == "RTS"
    assert na._flow_role("RTS#") == "RTS"
    assert na._flow_role("U1CTS") == "CTS"
    assert na._flow_role("~{DTR}") == "DTR"
    assert na._flow_role("GPIO15/U0RTS/ADC2_CH3") is None
    assert na._flow_role("RTS/CTS") is None
    assert na._flow_role("SRTS") is None


# ----------------------------------------- 36 transceiver_drives_host_bus

def _xcvr(dir_net, dir_extra=()):
    nets = {"GND": [("U4", "19", "input", "~{OE}"), ("U4", "10", "power_in",
                                                     "GND"),
                    ("J1", "20", "passive")],
            "+5V": [("U4", "20", "power_in", "VCC"), ("J1", "21", "passive")],
            dir_net: [("U4", "1", "input", "A->B"), *dir_extra]}
    for i in range(8):
        nets[f"/ZXD{i}"] = [("U4", str(2 + i), "tri_state", f"A{i}"),
                            ("J1", str(1 + i), "passive")]
        nets[f"/PD{i}"] = [("U4", str(18 - i), "tri_state", f"B{i}"),
                           ("U1", str(1 + i), "bidirectional")]
    comps = [("U4", "74LS245", "SOIC-20"), ("J1", "ZXBus", "Edge"),
             ("U1", "Pico", "RPi_Pico"), ("U3", "74HC32", "SOIC-14")]
    return nets, comps


def test_always_on_245_with_dir_on_a_raw_strobe_fires(tmp_path):
    nets, comps = _xcvr("/ZXRD", [("J1", "18", "passive")])
    assert _fired(_audit(tmp_path, nets, comps),
                  "transceiver_drives_host_bus") == ["/ZXRD"]


def test_dir_from_this_boards_decoder_is_quiet(tmp_path):
    nets, comps = _xcvr("/ROM_READ", [("U3", "3", "output")])
    assert _fired(_audit(tmp_path, nets, comps),
                  "transceiver_drives_host_bus") == []


def test_dir_tied_to_a_rail_is_quiet(tmp_path):
    # byte-hamr, gp8b: a one-way input buffer, DIR on +3V3 or GND
    nets, comps = _xcvr("+5V", [("J1", "21", "passive")])
    nets["+5V"] = nets["+5V"] + [("U4", "20", "power_in", "VCC")]
    assert _fired(_audit(tmp_path, nets, comps),
                  "transceiver_drives_host_bus") == []


# ------------------------------------------------- 8b symmetric_swap (#843)

def _ch224(cc1_pin="CC2", cc2_pin="CC1"):
    """hifi-receiver's sink: CC1 from the receptacle lands on the CH224's
    CC2 pin and CC2 on CC1, on purpose (Type-C CC is symmetric)."""
    return {"/USB_CC1": [("J1", "A5", "bidirectional", "CC1"),
                         ("U3", "7", "bidirectional", cc1_pin)],
            "/USB_CC2": [("J1", "B5", "bidirectional", "CC2"),
                         ("U3", "6", "bidirectional", cc2_pin)],
            "/LIN": [("U9", "1", "bidirectional", "RXD"),
                     ("U3", "1", "input", "LIN")]}


def _tpa3118(left_pins=("OUTPR", "OUTNR")):
    """lite-main's amp: the R channel drives the L speaker."""
    return {"/SPK_L+": [("U7", "21", "output", left_pins[0]),
                        ("J5", "1", "passive")],
            "/SPK_L-": [("U7", "22", "output", left_pins[1]),
                        ("J5", "2", "passive")],
            "/AUDIO_R": [("U7", "3", "input", "INPR"),
                         ("U2", "9", "output", "VOUTR")]}


_COMPS = [("U3", "CH224K", ""), ("U7", "TPA3118D2", ""), ("J1", "USB_C", "")]


def test_symmetric_swap_cc_is_info(tmp_path):
    p = _audit(tmp_path, _ch224(), _COMPS)
    hits = [v for v in p["violations"] if v["kind"] == "symmetric_swap"]
    assert [(v["severity"], v["refs"], v["pair"], sorted(v["pins"]))
            for v in hits] == [("info", ["U3"], "cc", ["6", "7"])]
    assert p["status"] != "fail"
    # quiet twin: straight through, and a LIN pin is not left in
    q = _audit(tmp_path, _ch224("CC1", "CC2"), _COMPS, tag="b")
    assert _fired(q, "symmetric_swap") == []


def test_cc_pins_tied_together_are_not_a_swap(tmp_path):
    # #2232: both CC pins of the sink on one net are joined, not crossed;
    # check_usb_phy usb_cc_tied is the finding for that
    nets = {"/CC1": [("J1", "A5", "bidirectional", "CC1"),
                     ("J1", "B5", "bidirectional", "CC2"),
                     ("U3", "7", "bidirectional", "CC1"),
                     ("U3", "6", "bidirectional", "CC2")]}
    assert _fired(_audit(tmp_path, nets, _COMPS), "symmetric_swap") == []
    # tied at the socket only: the sink's one crossed pin is still named
    nets = {"/CC1": [("J1", "A5", "bidirectional", "CC1"),
                     ("U3", "6", "bidirectional", "CC2")],
            "/CC2": [("J1", "B5", "bidirectional", "CC2"),
                     ("U3", "7", "bidirectional", "CC1")]}
    assert len(_fired(_audit(tmp_path, nets, _COMPS, tag="b"),
                      "symmetric_swap")) == 1


def test_symmetric_swap_left_right_is_info(tmp_path):
    p = _audit(tmp_path, _tpa3118(), _COMPS)
    hits = [v for v in p["violations"] if v["kind"] == "symmetric_swap"]
    assert [(v["refs"], v["pair"], v["nets"]) for v in hits] == [
        (["U7"], "lr", ["/SPK_L+", "/SPK_L-"])]
    q = _audit(tmp_path, _tpa3118(("OUTPL", "OUTNL")), _COMPS, tag="b")
    assert _fired(q, "symmetric_swap") == []


def test_symmetric_swap_stated_in_design_intent(tmp_path):
    cons = {"design_intent": {"swaps": [
        {"ref": "U3", "why": "CH224 datasheet: CC is symmetric for a sink"},
        {"ref": "U7", "pair": "lr", "why": "README: R drives the L speaker"}]}}
    nets = {**_ch224(), **_tpa3118()}
    p = _audit(tmp_path, nets, _COMPS, cons)
    assert _fired(p, "symmetric_swap") == []
    assert sorted(x.split(":")[0] for x in p["swaps_as_stated"]) \
        == ["U3 cc", "U7 lr"]
    # a statement for the other pair doesn't cover this one
    cons = {"design_intent": {"swaps": [
        {"ref": "U7", "pair": "cc", "why": "x"}]}}
    p = _audit(tmp_path, nets, _COMPS, cons, tag="b")
    assert sorted(v["refs"][0] for v in p["violations"]
                  if v["kind"] == "symmetric_swap") == ["U3", "U7"]


def test_sda_on_scl_is_still_an_error_with_swaps_stated(tmp_path):
    nets = {"/SDA": [("U3", "2", "bidirectional", "SCL")],
            "/SCL": [("U3", "3", "bidirectional", "SDA")]}
    cons = {"design_intent": {"swaps": [{"ref": "U3", "why": "x"}]}}
    p = _audit(tmp_path, nets, _COMPS, cons)
    assert {v["severity"] for v in p["violations"]
            if v["kind"] == "pin_net_swap"} == {"error"}


# -------------------------------------------------------- constraints lint

def _lint(tmp_path, doc):
    p = tmp_path / "c.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    vs, _ = constraints_lint.lint_file(p)
    return [v["kind"] for v in vs if v["severity"] == "error"]


def test_design_intent_shape(tmp_path):
    good = {"design_intent": {
        "modules": [{"ref": "U1", "is": "Arduino Nano RP2040 Connect",
                     "why": "BOM line 3"}],
        "bus_unread": [{"net": "/ZXIORQ", "why": "memory-only"}],
        "swaps": [{"ref": "U3", "why": "CC is symmetric"},
                  {"ref": "U7", "pair": "lr", "why": "README"},
                  {"ref": "U4", "pair": "bus", "why": "bits swapped in "
                                                     "firmware"}]}}
    assert _lint(tmp_path, good) == []
    for bad in ({"design_intent": {"modules": [{"ref": "U1", "why": "x"}]}},
                {"design_intent": {"bus_unread": [{"net": "/A"}]}},
                {"design_intent": {"bus_unread": [{"net": "/A",
                                                   "why": " "}]}},
                {"design_intent": {"jumpers": []}},
                {"design_intent": {"swaps": [{"ref": "U3"}]}},
                {"design_intent": {"swaps": [{"ref": "U3", "pair": "dp",
                                              "why": "x"}]}},
                {"design_intent": ["U1"]}):
        assert _lint(tmp_path, bad) == ["bad_type"], bad


# -------------------------------------------------- 8c bus_reversed (#1760)

def _lcd(order=range(8), pin_name="DB{}", net="/LCD_D{}", nets=range(8),
         ref="U4", other=None, first_pin=10):
    """An 8080 LCD's DB0..DB7 on nets LCD_D0..D7; ORDER gives, for each
    net, the pin index it lands on. OTHER adds a second part (a latch)
    that takes the same nets on its D0..D7 in order."""
    out = {}
    for i, (n, p) in enumerate(zip(nets, order)):
        out[net.format(n)] = [(ref, str(first_pin + i), "bidirectional",
                               pin_name.format(p))]
        if other:
            out[net.format(n)].append((other, str(2 + i), "input",
                                       f"D{n}"))
    out["/LCD_WR"] = [(ref, "5", "input", "WR")]
    return out


_LCD_COMPS = [("U4", "ILI9341", ""), ("U5", "74HC573", ""),
              ("U6", "ATmega328P-AU", ""), ("J2", "Conn_01x08", "")]


def test_bus_reversed_is_a_warning(tmp_path):
    p = _audit(tmp_path, _lcd(order=range(7, -1, -1)), _LCD_COMPS)
    hits = [v for v in p["violations"] if v["kind"] == "bus_reversed"]
    assert [(v["severity"], v["refs"], len(v["pins"])) for v in hits] \
        == [("warning", ["U4"], 8)]
    assert p["bus_orders_checked"] == 1
    # quiet twin: the same part, straight through
    q = _audit(tmp_path, _lcd(), _LCD_COMPS, tag="b")
    assert _fired(q, "bus_reversed") == []
    assert q["bus_orders_checked"] == 1


def test_bus_reversed_is_an_error_against_an_in_order_part(tmp_path):
    p = _audit(tmp_path, _lcd(order=range(7, -1, -1), other="U5"),
               _LCD_COMPS)
    hits = [v for v in p["violations"] if v["kind"] == "bus_reversed"]
    assert [(v["severity"], v["refs"]) for v in hits] \
        == [("error", ["U4", "U5"])]
    q = _audit(tmp_path, _lcd(other="U5"), _LCD_COMPS, tag="b")
    assert _fired(q, "bus_reversed") == []
    assert q["bus_orders_checked"] == 2


def test_bus_reversed_quiet_cases(tmp_path):
    rev = range(7, -1, -1)
    cases = {
        # the high byte lane of a 16-bit bus on an 8-bit part
        "lane": _lcd(nets=range(8, 16)),
        # memory DQ pins: bit order is free
        "dq": _lcd(order=rev, pin_name="DQ{}"),
        # a connector and an MCU aren't read
        "conn": _lcd(order=rev, ref="J2"),
        "mcu": _lcd(order=rev, ref="U6"),
        # three lines are too few to call
        "short": _lcd(order=(2, 1, 0), nets=range(3)),
    }
    for tag, nets in cases.items():
        p = _audit(tmp_path, nets, _LCD_COMPS, tag=tag)
        assert _fired(p, "bus_reversed") == [], tag


def test_bus_scrambled_goes_to_not_judged(tmp_path):
    p = _audit(tmp_path, _lcd(order=(1, 0, 3, 2, 5, 4, 7, 6)), _LCD_COMPS)
    assert _fired(p, "bus_reversed") == []
    assert [x for x in p["not_judged"] if x.startswith("bus_reversed")]


def test_bus_reversed_colour_lines_need_all_three(tmp_path):
    rev = range(5, -1, -1)
    rgb = {}
    for fam in "RGB":
        rgb.update(_lcd(order=rev if fam == "R" else range(6),
                        pin_name=fam + "{}", net=f"/LCD_{fam}{{}}",
                        nets=range(6), first_pin=10 + 10 * "RGB".index(fam)))
    p = _audit(tmp_path, rgb, _LCD_COMPS)
    assert [v["nets"][0] for v in p["violations"]
            if v["kind"] == "bus_reversed"] == ["/LCD_R0"]
    # R pins alone (resistor-like names on a part with no G or B) aren't read
    q = _audit(tmp_path, _lcd(order=rev, pin_name="R{}", net="/LCD_R{}",
                              nets=range(6)), _LCD_COMPS, tag="b")
    assert _fired(q, "bus_reversed") == []


def test_bus_reversed_stated_in_design_intent(tmp_path):
    cons = {"design_intent": {"swaps": [
        {"ref": "U4", "pair": "bus", "why": "bits swapped in firmware"}]}}
    p = _audit(tmp_path, _lcd(order=range(7, -1, -1)), _LCD_COMPS, cons)
    assert _fired(p, "bus_reversed") == []
    assert [x.split(":")[0] for x in p["swaps_as_stated"]] == ["U4 bus"]
    # a cc statement doesn't cover the bus
    cons = {"design_intent": {"swaps": [{"ref": "U4", "pair": "cc",
                                         "why": "x"}]}}
    p = _audit(tmp_path, _lcd(order=range(7, -1, -1)), _LCD_COMPS, cons,
               tag="b")
    assert _fired(p, "bus_reversed") == ["/LCD_D0"]

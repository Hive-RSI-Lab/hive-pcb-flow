"""netlist_audit rules 44 to 48 (#2236), the faults a schematic can carry
into layout: a bus net on an MCU pin without that function, a linear
regulator with too little headroom, an op-amp's feedback on its + input, a
coil with nothing to take its current, and too much capacitance on a USB
device's VBUS. Each has its planted fault, the same circuit put right, and
the wirings that look like the fault and aren't."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
for p in ("scripts", "scripts/lib", "tests/golden", "tests/golden/mutations"):
    sys.path.insert(0, str(REPO / p))

import env  # noqa: E402
import netlist_audit  # noqa: E402
import opamp_feedback  # noqa: E402
import pin_functions  # noqa: E402

KINDS = ("mcu_pin_function", "ldo_dropout", "opamp_feedback_to_plus",
         "flyback_missing", "vbus_bulk_cap")

# a cut-down STM32G431 in the form of KiCad's stock symbol
PINS = {"PA2": ["USART2_TX"], "PA3": ["USART2_RX"], "PA4": ["USART2_CK"],
        "PA5": ["SPI1_SCK", "TIM2_CH1"], "PA6": ["SPI1_MISO"],
        "PA7": ["SPI1_MOSI"], "PA15": ["I2C1_SCL"], "PB1": ["TIM3_CH4"],
        "PB7": ["I2C1_SDA"]}


@pytest.fixture(scope="module")
def symbols(tmp_path_factory):
    root = tmp_path_factory.mktemp("symbols")
    lib = root / "MCU_ST_STM32G4.kicad_symdir"
    lib.mkdir()
    rows = "".join(
        f'(pin bidirectional line (at 0 0 0) (name "{port}")\n'
        + "".join(f'(alternate "{a}" bidirectional line)\n' for a in alts)
        + ")\n" for port, alts in PINS.items())
    (lib / "STM32G431C_6-8-B_Tx.kicad_sym").write_text(
        f'(kicad_symbol_lib (symbol "STM32G431C_6-8-B_Tx"\n{rows}))',
        encoding="utf-8")
    return root


def _m(ref, pin, func="", ptype="passive"):
    return {"ref": ref, "pin": pin, "pintype": ptype, "pinfunction": func}


def _audit(comps, nets, constraints=None, symbols="", **kw):
    rows = {r: ({"value": v} if isinstance(v, str) else dict(v))
            for r, v in comps.items()}
    for r in rows.values():
        r.setdefault("libsource", ("", ""))
    viol, facts = netlist_audit.audit(
        {"components": rows, "nets": nets}, constraints or {}, None,
        stock_symbols=symbols, **kw)[:2]
    return [v for v in viol if v["kind"] in KINDS], facts


def _kinds(viol):
    return [(v["severity"], v["kind"]) for v in viol]


# ------------------------------------------------------------ golden twins

@pytest.mark.parametrize("script, kind, ref, fact", [
    ("ldo_no_headroom", "ldo_dropout", "U91", "ldo_dropouts_checked"),
    ("opamp_feedback_plus", "opamp_feedback_to_plus", "U91",
     "opamp_feedbacks_checked"),
    ("coil_no_flyback", "flyback_missing", "K91", "switched_coils_checked"),
    ("vbus_over_10uf", "vbus_bulk_cap", "J91", "usb_device_ports_checked"),
])
def test_the_planted_fault_is_caught_and_its_twin_is_judged_quiet(
        script, kind, ref, fact, tmp_path):
    mod = importlib.import_module(script)
    facts = {}
    for fault in (True, False):
        f = tmp_path / f"{fault}.net"
        f.write_text(mod.netlist(fault), encoding="utf-8")
        viol, facts[fault] = netlist_audit.audit(
            netlist_audit.parse_netlist(f), {}, None, stock_symbols="")[:2]
        hits = [v for v in viol if v["kind"] == kind and ref in v["refs"]]
        assert len(hits) == int(fault)
    assert facts[True][fact] == facts[False][fact] >= 1, \
        "quiet because it was judged, not skipped"


def test_the_pin_function_twins_on_the_real_symbols(tmp_path):
    if env.kicad_symbol_dir() is None:
        pytest.skip("KiCad's stock symbols not installed")
    mod = importlib.import_module("pin_function_absent")
    for fault in (True, False):
        f = tmp_path / f"{fault}.net"
        f.write_text(mod.netlist(fault), encoding="utf-8")
        viol, facts = netlist_audit.audit(
            netlist_audit.parse_netlist(f), {}, None)[:2]
        hits = [v for v in viol if v["kind"] == "mcu_pin_function"]
        assert [v["refs"] for v in hits] == ([["U91"]] if fault else [])
        assert facts["mcu_functions_checked"] == 2


# ----------------------------------------------- 44: MCU pin functions

def _mcu(port, net, extra=(), comps=None, value="STM32G431CBT6", **kw):
    parts = {"U1": value, "R1": "4.7k", **(comps or {})}
    nets = {net: [_m("U1", "11", port, "bidirectional"), *extra],
            "+3V3": [_m("U1", "1", "VDD", "power_in"), _m("R1", "2")],
            "GND": [_m("U1", "2", "VSS", "power_in")]}
    return _audit(parts, nets, **kw)


def test_a_clock_on_a_pin_without_i2c(symbols):
    viol, facts = _mcu("PA5", "/SCL", [_m("R1", "1")], symbols=symbols)
    assert _kinds(viol) == [("error", "mcu_pin_function")]
    assert viol[0]["at"] == ["U1.11"] and viol[0]["port"] == "PA5"
    assert facts["mcu_functions_checked"] == 1
    assert _mcu("PA15", "/SCL", [_m("R1", "1")], symbols=symbols)[0] == []


def test_an_spi_display_calls_its_lines_sda_and_scl(symbols):
    """No pull-up and the SPI clock's pin: a TFT module's SCL, no I2C."""
    assert _mcu("PA5", "/LCD_SCL", symbols=symbols)[0] == []
    assert _mcu("PA7", "/LCD_SDA", symbols=symbols)[0] == []
    assert len(_mcu("PB1", "/LCD_SDA", symbols=symbols)[0]) == 1


def test_a_bit_banged_line_is_declared_or_named(symbols):
    pull = [_m("R1", "1")]
    modes = {"pin_modes": {"U1": {"PA5": "io"}}}
    assert _mcu("PA5", "/SCL", pull, constraints=modes,
                symbols=symbols)[0] == []
    assert _mcu("PA5", "/SOFT_SCL", pull, symbols=symbols)[0] == []


def test_tx_and_rx_only_warn(symbols):
    viol, _ = _mcu("PB1", "/GPS_TX", symbols=symbols)
    assert _kinds(viol) == [("warning", "mcu_pin_function")]
    # what an LED or an infrared diode's net is called says nothing of a UART
    for net in ("/TX_LED", "/IR_TX", "/TX_EN"):
        assert _mcu("PB1", net, symbols=symbols)[0] == []


def test_tx_named_from_the_far_side_needs_two_outputs_to_be_a_fault(symbols):
    """GPS_TX on the MCU's receiver is the usual name for the GPS's line."""
    assert _mcu("PA3", "/GPS_TX", [_m("U2", "1", "TXD", "output")],
                {"U2": "NEO-M8N"}, symbols=symbols)[0] == []
    viol, _ = _mcu("PA3", "/GPS_TX", [_m("U2", "1", "RXD", "input")],
                   {"U2": "NEO-M8N"}, symbols=symbols)
    assert _kinds(viol) == [("warning", "mcu_pin_function")]
    assert "crossed" in viol[0]["msg"]


def test_a_usart_can_be_a_synchronous_spi_master(symbols):
    ck = {"/FLASH_SCK": [_m("U1", "10", "PA4", "bidirectional")]}
    nets = {"/FLASH_MOSI": [_m("U1", "8", "PA2", "bidirectional")], **ck}
    assert _audit({"U1": "STM32G431CBT6"}, nets, symbols=symbols)[0] == []
    del nets["/FLASH_SCK"]
    assert len(_audit({"U1": "STM32G431CBT6"}, nets,
                      symbols=symbols)[0]) == 1


def test_an_mcu_without_a_stock_symbol_is_not_judged(symbols):
    for value in ("STM32C051C8T6", "RP2040", "ATmega328P-AU"):
        viol, facts = _mcu("PA5", "/SCL", [_m("R1", "1")], value=value,
                           symbols=symbols)
        assert viol == [] and facts["mcu_functions_checked"] == 0


@pytest.mark.parametrize("net, want", [
    ("/I2C1_SCL", ("SCL", "I2C1")), ("/mcu/GPS_TXD_3V3", ("TX", "GPS")),
    ("/SPI1_MOSI", ("MOSI", "SPI1")), ("SDA2", ("SDA", "")),
    ("Net-(U1-SCL)", None), ("/SCLK", None), ("/TX_EN", None),
])
def test_the_line_a_net_name_says(net, want):
    assert pin_functions.net_role(net) == want


# --------------------------------------------------- 45: regulator headroom

def _ldo(vin="+3V7", value="AMS1117-3.3", vout="+3V3", constraints=None,
         lib="Regulator_Linear", **kw):
    return _audit(
        {"U1": {"value": value, "libsource": (lib, value)}, "U2": "Load"},
        {vin: [_m("U1", "3", "VI", "power_in")],
         vout: [_m("U1", "2", "VO", "power_out"),
                _m("U2", "1", "VDD", "power_in")],
         "GND": [_m("U1", "1", "GND", "power_in"),
                 _m("U2", "2", "GND", "power_in")]}, constraints, **kw)


def test_a_1117_from_a_battery_rail():
    viol, facts = _ldo()
    assert _kinds(viol) == [("error", "ldo_dropout")]
    assert viol[0]["headroom_v"] == pytest.approx(0.4)
    assert facts["ldo_dropouts_checked"] == 1
    viol, facts = _ldo("+5V")
    assert viol == [] and facts["ldo_dropouts_checked"] == 1


def test_the_stated_low_end_of_the_input_is_what_counts():
    """5 V nominal is enough; the 4 V the board says it sinks to isn't."""
    low = {"voltages": [{"net": "+5V", "voltage": 5.0, "min": 4.0}]}
    viol, _ = _ldo("+5V", constraints=low)
    assert _kinds(viol) == [("error", "ldo_dropout")]
    assert "stated low end" in viol[0]["msg"]


def test_a_stated_load_picks_the_row():
    """AP2112K-3.3: 5 mV typical at 10 mA, 250 mV at 600 mA."""
    volts = {"voltages": [{"net": "+BATT", "voltage": 3.5}]}
    heavy = dict(volts, power=[{"net": "+3V3", "current_a": 0.6,
                                "loads": {"U2": 0.6}}])
    assert _ldo("+BATT", "AP2112K-3.3", constraints=volts)[0] == []
    viol, _ = _ldo("+BATT", "AP2112K-3.3", constraints=heavy)
    assert _kinds(viol) == [("error", "ldo_dropout")]
    assert "600 mA" in viol[0]["msg"]


def test_no_regulator_makes_more_than_it_gets():
    """No row is needed for that."""
    viol, _ = _ldo("+3V3", "XC6206P332MR", "+3V3_A")
    assert _kinds(viol) == [("error", "ldo_dropout")]


def test_a_regulator_with_no_row_is_listed_and_not_guessed():
    viol, facts = _ldo("+3V7", "XC6206P332MR")
    assert viol == [] and facts["ldo_dropouts_unlisted"] == ["U1"]


def test_unknown_volts_are_not_judged():
    viol, facts = _ldo("/VSYS")
    assert viol == [] and facts["ldo_dropouts_checked"] == 0


def test_an_unverified_row_reports_nothing():
    row = {"mpn": "X1", "match": "^X1", "iout_a": 0.1, "vdo_typ_v": 1.0}
    viol, facts = _ldo(value="X1-3.3", ldo_dropouts=[dict(row,
                                                         verified=False)])
    assert viol == []
    assert any("X1" in str(n) or "U1" in str(n) for n in facts["not_judged"])
    assert len(_ldo(value="X1-3.3",
                    ldo_dropouts=[dict(row, verified=True)])[0]) == 1


def test_every_dropout_row_is_cited_and_in_order():
    for r in netlist_audit._dropout_table():
        assert r["verified"] is True and r["cite"], r["mpn"]
        assert all(c["quote"] and c["page"] and c["sha256"]
                   for c in r["cite"]), r["mpn"]
        lo, hi = r.get("vdo_typ_v"), r.get("vdo_max_v")
        assert lo or hi, r["mpn"]
        assert not (lo and hi) or lo <= hi, r["mpn"]


# --------------------------------------------------- 46: op-amp feedback

def _amp(nets, comps=None, value="MCP6001", lib="Amplifier_Operational"):
    base = {"+3V3": [_m("U1", "5", "V+", "power_in")],
            "GND": [_m("U1", "4", "V-", "power_in"), _m("R1", "2")],
            "/OUT": [_m("U1", "1", "", "output"), _m("R2", "2")]}
    for n, ms in nets.items():
        base[n] = base.get(n, []) + ms
    return _audit({"U1": {"value": value, "libsource": (lib, value)},
                   "R1": "10k", "R2": "90k", **(comps or {})}, base)


PLUS, MINUS = _m("U1", "3", "+", "input"), _m("U1", "2", "-", "input")
DIVIDER = [_m("R1", "1"), _m("R2", "1")]


def test_feedback_on_the_plus_input():
    viol, facts = _amp({"/FB": [PLUS, *DIVIDER], "/IN": [MINUS]})
    assert _kinds(viol) == [("warning", "opamp_feedback_to_plus")]
    assert set(viol[0]["refs"]) == {"R2", "U1"}
    assert "R2 leads from the output (pin 1, '/OUT')" in viol[0]["msg"]
    assert "hysteresis" in viol[0]["msg"]
    assert facts["opamp_feedbacks_checked"] == 1
    viol, facts = _amp({"/FB": [MINUS, *DIVIDER], "/IN": [PLUS]})
    assert viol == [] and facts["opamp_feedbacks_checked"] == 1


def test_a_buffer_with_its_inputs_swapped():
    viol, facts = _amp({"/OUT": [PLUS], "/IN": [MINUS]})
    assert _kinds(viol) == [("warning", "opamp_feedback_to_plus")]
    assert viol[0]["refs"] == ["U1"]
    assert "the output (pin 1, '/OUT') is wired straight to the + input" \
        in viol[0]["msg"]
    assert "hysteresis" not in viol[0]["msg"]
    viol, facts = _amp({"/OUT": [MINUS], "/IN": [PLUS]})
    assert viol == [] and facts["opamp_feedbacks_checked"] == 1


def test_a_loop_that_closes_on_minus_too_is_left_alone():
    """A Howland source or an active filter feeds both inputs."""
    fb = {"/FB": [PLUS, *DIVIDER], "/IN": [MINUS, _m("C1", "1")],
          "/OUT": [_m("C1", "2")]}
    assert _amp(fb, {"C1": "1nF"})[0] == []
    through_a_fet = {"/FB": [PLUS, *DIVIDER], "/OUT": [_m("Q1", "1", "G")],
                     "/SENSE": [_m("Q1", "2", "S"), MINUS]}
    assert _amp(through_a_fet, {"Q1": "2N7002"})[0] == []


def test_a_comparator_is_meant_to_have_hysteresis():
    nets = {"/FB": [PLUS, *DIVIDER], "/IN": [MINUS]}
    assert _amp(nets, value="LMV331", lib="Comparator")[0] == []
    # a comparator drawn with an op-amp's symbol
    assert _amp(nets, value="LM393")[0] == []


def test_comparators_and_op_amps_by_name():
    for n in ("LM393", "LM339", "LMV331", "TLV3201", "MCP6541"):
        assert opamp_feedback.is_comparator([n], ""), n
    for n in ("LM358", "LM324", "MCP6001", "OPA1641", "TLV9002", "TL072",
              "NE5532", "LMV321", "TLV6001"):
        assert not opamp_feedback.is_comparator([n], ""), n


# ------------------------------------------------------------ 47: flyback

def _coil(extra=None, comps=None, k="G5LE-1", lib="Relay", q="2N7002",
          source="GND", coil_rail="+12V"):
    nets = {coil_rail: [_m("K1", "2"), _m("J1", "1", "Pin_1")],
            "/COIL": [_m("K1", "5"), _m("Q1", "3", "D")],
            "/ON": [_m("Q1", "1", "G", "input")]}
    nets.setdefault(source, []).append(_m("Q1", "2", "S"))
    nets.setdefault("GND", []).append(_m("J1", "2", "Pin_2"))
    for n, ms in (extra or {}).items():
        nets[n] = nets.get(n, []) + ms
    return _audit({"K1": {"value": k, "libsource": (lib, k)}, "Q1": q,
                   "J1": "Conn_01x02", **(comps or {})}, nets)


def test_a_relay_coil_with_no_diode():
    viol, facts = _coil()
    assert _kinds(viol) == [("error", "flyback_missing")]
    assert "cathode on '+12V'" in viol[0]["msg"]
    assert facts["switched_coils_checked"] == 1


def test_a_high_side_switch_wants_the_diode_the_other_way():
    viol, _ = _coil(source="+12V", coil_rail="GND")
    assert _kinds(viol) == [("error", "flyback_missing")]
    assert "anode on 'GND'" in viol[0]["msg"]


@pytest.mark.parametrize("extra, comps", [
    ({"+12V": [_m("D1", "1", "K")], "/COIL": [_m("D1", "2", "A")]},
     {"D1": "1N4148W"}),
    ({"GND": [_m("D1", "2", "A")], "/COIL": [_m("D1", "1", "K")]},
     {"D1": "SMAJ24A"}),
    ({"/COIL": [_m("R1", "1")], "/SN": [_m("R1", "2"), _m("C1", "1")],
      "GND": [_m("C1", "2")]}, {"R1": "100", "C1": "100nF"}),
    ({"/COIL": [_m("U1", "16", "O1", "open_collector")]},
     {"U1": "ULN2003A"}),
    ({"+12V": [_m("Q2", "2", "S")], "/COIL": [_m("Q2", "3", "D")]},
     {"Q2": "AO3401A"}),
])
def test_whatever_takes_the_current_makes_it_quiet(extra, comps):
    viol, facts = _coil(extra, comps)
    assert viol == []


def test_an_indicator_led_does_not_take_the_coils_current():
    led = {"/COIL": [_m("R1", "1")], "/L": [_m("R1", "2"),
                                           _m("LED1", "1", "K")],
           "+12V": [_m("LED1", "2", "A")]}
    assert len(_coil(led, {"R1": "4.7k", "LED1": "LED"})[0]) == 1


def test_what_has_no_bare_winding_is_left_alone():
    assert _coil(k="G3VM-61A1 solid state relay")[0] == []
    assert _coil(q="VNS1NV04")[0] == [], "a clamp inside the switch"
    assert _coil(k="Fan", lib="Motor")[0] == [], "a fan has its electronics"
    assert _coil(k="SolderNut", lib="Mechanical")[0] == []


# ------------------------------------------------------- 48: bulk on VBUS

def _usb(cap="100uF", cc="GND", comps=None, extra=None,
         conn="USB_C_Receptacle_USB2.0_16P"):
    nets = {"VBUS": [_m("J1", "A4", "VBUS"), _m("C1", "1"),
                     _m("U1", "1", "VIN", "power_in")],
            "GND": [_m("J1", "A1", "GND"), _m("C1", "2"),
                    _m("U1", "2", "GND", "power_in")],
            "/CC1": [_m("J1", "A5", "CC1"), _m("R1", "1")]}
    nets.setdefault(cc, []).append(_m("R1", "2"))
    for n, ms in (extra or {}).items():
        nets[n] = nets.get(n, []) + ms
    return _audit({"J1": conn, "C1": cap, "R1": "5.1k", "U1": "AP63203",
                   **(comps or {})}, nets)


def test_a_hundred_microfarad_on_vbus():
    viol, facts = _usb()
    assert _kinds(viol) == [("warning", "vbus_bulk_cap")]
    assert viol[0]["total_uf"] == 100
    assert facts["usb_device_ports_checked"] == 1


@pytest.mark.parametrize("cap", ["10uF", "4.7 µF", "4u7", "100 nF",
                                 "10uF 25V X5R"])
def test_a_port_within_the_limit(cap):
    """A space before the unit is not 4.7 farad."""
    viol, facts = _usb(cap)
    assert viol == [] and facts["usb_device_ports_checked"] == 1


def test_a_fuse_or_a_bead_does_not_limit_the_inrush_a_switch_does():
    behind = {"VBUS": [_m("F1", "1")], "/5V_F": [_m("F1", "2"),
                                                 _m("C2", "1")],
              "GND": [_m("C2", "2")]}
    viol, _ = _usb("1uF", comps={"F1": "500mA", "C2": "47uF"}, extra=behind)
    assert viol[0]["total_uf"] == 48
    switched = {"VBUS": [_m("U2", "1", "IN", "power_in")],
                "/5V_SW": [_m("U2", "6", "OUT", "power_out"),
                           _m("C2", "1")], "GND": [_m("C2", "2")]}
    assert _usb("1uF", comps={"U2": "TPS22918", "C2": "47uF"},
                extra=switched)[0] == []


def test_ports_that_are_not_a_plain_device_are_left_alone():
    viol, facts = _usb(cc="+5V")
    assert viol == [] and facts["usb_device_ports_checked"] == 0
    assert _usb(conn="USB_A_Receptacle", cc="/x")[0] == []
    pd = {"VBUS": [_m("U9", "24", "VDD", "power_in")]}
    assert _usb(comps={"U9": "STUSB4500"}, extra=pd)[0] == []
    # a second connector feeds the rail: what charges it isn't known
    jack = {"VBUS": [_m("J2", "1", "Pin_1")]}
    assert _usb(comps={"J2": "Barrel_Jack"}, extra=jack)[0] == []

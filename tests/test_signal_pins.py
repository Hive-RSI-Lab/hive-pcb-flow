"""netlist_audit rules 58 to 64 (#1639): a gate only a driver chip holds, a
differential pin pair nothing takes as one, an analog supply on a digital one,
an X7R capacitor that sets a frequency, a debug port with no way in, an
interrupt line with no pull-up, and an STM32's ADC pins and serial blocks.
Each has its planted fault, the same circuit put right, and the wirings that
look like the fault and aren't."""
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for d in ("scripts", "scripts/lib", "tests", "tests/golden/mutations"):
    sys.path.insert(0, str(ROOT / d))

import env  # noqa: E402
import netlist_audit as na  # noqa: E402
from test_input_common_mode import netlist  # noqa: E402
from test_part_wiring import join, two  # noqa: E402

STM = "STM32G431CBTx"


def audit(tmp_path, nets, values, kind, constraints=None, dnp=()):
    parsed = netlist(tmp_path, nets, values)
    for ref in dnp:
        parsed["components"][ref]["dnp"] = True
    viol, facts = na.audit(parsed, constraints or {}, None)[:2]
    return [v for v in viol if v["kind"] == kind], facts


# ------------------------------------------------------------ golden twins

@pytest.mark.parametrize("script, kind, ref, fact, stock", [
    ("gate_pulldown_missing", "gate_pulldown_missing", "Q91",
     "driven_gates_checked", False),
    ("diff_pins_unpaired", "diffpair_pins_unpaired", "U91",
     "diff_pin_pairs_checked", False),
    ("analog_supply_shared", "analog_supply_unfiltered", "U91",
     "analog_supplies_checked", False),
    ("crystal_cap_x7r", "tuning_cap_dielectric", "C91",
     "tuning_caps_checked", False),
    ("irq_line_floating", "irq_line_floating", "U92",
     "irq_lines_checked", False),
    ("debug_access_missing", "debug_access_missing", "U91",
     "debug_access_checked", True),
    ("adc_channel_absent", "mcu_adc_channel", "U91",
     "mcu_blocks_checked", True),
    ("periph_split", "mcu_periph_split", "U91", "mcu_blocks_checked", True),
    ("periph_clash", "mcu_periph_clash", "U91", "mcu_blocks_checked", True),
])
def test_the_planted_fault_is_caught_and_its_twin_is_judged_quiet(
        script, kind, ref, fact, stock, tmp_path):
    if stock and env.kicad_symbol_dir() is None:
        pytest.skip("KiCad's stock symbols not installed")
    mod, facts = importlib.import_module(script), {}
    for fault in (True, False):
        f = tmp_path / f"{fault}.net"
        f.write_text(mod.netlist(fault), encoding="utf-8")
        viol, facts[fault] = na.audit(na.parse_netlist(f), {}, None)[:2]
        hits = [v for v in viol if v["kind"] == kind]
        assert [(v["severity"], ref in v["refs"]) for v in hits] == [
            ("warning", True)] * int(fault)
    assert facts[True][fact] == facts[False][fact] >= 1, \
        "quiet because it was judged, not skipped"


# --------------------------------------------------------- 58: driven gates

def gate(tmp_path, extra, values=None, driver="TC4427", dnp=()):
    nets = join({"/OUT": [("U1", "7", "output", "OUTA"),
                          ("R1", "1", "passive", "")],
                 "/G": [("R1", "2", "passive", ""),
                        ("Q1", "1", "input", "G")],
                 "GND": [("Q1", "2", "passive", "S"),
                         ("U1", "3", "power_in", "GND")],
                 "/LOAD": [("Q1", "3", "passive", "D"),
                           ("J1", "1", "passive", "Pin_1")]}, extra)
    return audit(tmp_path, nets, {"U1": driver, "R1": "10", "Q1": "AO3400A",
                                  "R2": "10k", **(values or {})},
                 "gate_pulldown_missing", dnp=dnp)


@pytest.mark.parametrize("net", ["/G", "/OUT"])
def test_a_resistor_on_either_side_of_the_gate_resistor_holds(tmp_path, net):
    hits, facts = gate(tmp_path, two("R2", net, "GND"))
    assert not hits and facts["driven_gates_checked"] == 1


def test_a_gate_resistor_too_big_or_not_fitted_does_not_hold(tmp_path):
    far = two("R2", "/G", "GND")
    big = gate(tmp_path, far, {"R2": "1M"})[0]
    assert len(big) == 1 and "only R2, over 100k" in big[0]["msg"]
    assert len(gate(tmp_path, far, dnp=["R2"])[0]) == 1


def test_a_gate_no_driver_chip_sets_is_left_alone(tmp_path):
    hits, facts = gate(tmp_path, {}, driver="TPS62130")
    assert not hits and facts["driven_gates_checked"] == 0


def test_one_finding_names_all_the_gates_of_a_driver(tmp_path):
    hits, _ = gate(tmp_path, {
        "/G2": [("U1", "5", "output", "OUTB"), ("Q2", "1", "input", "G")],
        "GND": [("Q2", "2", "passive", "S")],
        "/LOAD2": [("Q2", "3", "passive", "D"),
                   ("J1", "2", "passive", "Pin_2")]}, {"Q2": "AO3400A"})
    assert len(hits) == 1 and "The same goes for Q2 pin 1" in \
        hits[0]["msg"]


# ------------------------------------------------------ 59: pin pairs

def pair(tmp_path, p, n, constraints=None, fp="D+", fn="D-"):
    return audit(tmp_path, {
        p: [("U1", "4", "bidirectional", fp), ("J1", "3", "passive", "A")],
        n: [("U1", "5", "bidirectional", fn), ("J1", "2", "passive", "B")],
        "GND": [("U1", "3", "power_in", "GND"), ("J1", "4", "passive", "C")],
    }, {"U1": "CP2102N"}, "diffpair_pins_unpaired", constraints)


def test_a_pair_the_constraints_state_is_quiet(tmp_path):
    a, b = "Net-(J1-A)", "Net-(J1-B)"
    assert len(pair(tmp_path, a, b)[0]) == 1
    hits, facts = pair(tmp_path, a, b, {"diff_pairs": [
        {"name": "usb", "p": a, "n": b}]})
    assert not hits and facts["diff_pin_pairs_checked"] == 1


@pytest.mark.parametrize("fp, fn", [("IN+", "IN-"), ("CANH", "CANL"),
                                    ("GPIO20/USB_D+", "GPIO19/USB_D-")])
def test_pins_that_are_no_fast_pair_are_not_judged(tmp_path, fp, fn):
    hits, facts = pair(tmp_path, "/ONE", "/TWO", fp=fp, fn=fn)
    assert not hits and facts["diff_pin_pairs_checked"] == 0


# ------------------------------------------------- 60: analog supplies

def analog(tmp_path, signal="/ADC_IN", other="VDD", name="AVDD", ports=4):
    nets = {"+3V3": [("U1", "1", "power_in", name),
                     ("U2", "1", "power_in", other)],
            signal: [("U1", "2", "input", "CH0"),
                     ("J1", "1", "passive", "Pin_1")],
            "GND": [("U1", "3", "power_in", "GND"),
                    ("U2", "2", "power_in", "GND")]}
    for i in range(ports):
        nets[f"/P{i}"] = [("U2", str(10 + i), "bidirectional", f"PA{i}"),
                          ("J2", str(i), "passive", "")]
    return audit(tmp_path, nets, {"U1": "ADS1220", "U2": "ATSAMD21"},
                 "analog_supply_unfiltered")[0]


def test_an_analog_supply_is_judged_by_its_use_and_its_neighbour(tmp_path):
    hit, = analog(tmp_path)
    assert (hit["case"], hit["net"]) == ("shared", "+3V3")
    assert not analog(tmp_path, signal="/LED")         # no analog signal
    assert not analog(tmp_path, signal="/ADC_CS")      # its digital line
    assert not analog(tmp_path, ports=0)               # not a digital chip
    # a PLL's supply is judged with no analog signal at all
    pll, = analog(tmp_path, signal="/LED", name="VDDPLL")
    assert "jitter" in pll["msg"]


def test_a_bead_with_no_capacitor_after_it_is_named(tmp_path):
    nets = join({"/AVDD": [("U1", "1", "power_in", "AVDD")],
                 "GND": [("U1", "3", "power_in", "GND")],
                 "+3V3": [("J1", "1", "passive", "Pin_1")]},
                two("FB1", "+3V3", "/AVDD"))
    run = lambda n: audit(tmp_path, n, {"U1": "ADS1220", "C1": "1uF"},  # noqa: E731
                          "analog_supply_unfiltered")[0]
    hit, = run(nets)
    assert hit["case"] == "bare" and "FB1" in hit["msg"]
    assert not run(join(nets, two("C1", "/AVDD", "GND")))


# ----------------------------------------------- 61: tuning capacitors

@pytest.mark.parametrize("value, hits, checked", [
    ("2.2pF X7R", 1, 1), ("2.2pF C0G", 0, 1), ("2.2pF", 0, 0),
    ("100nF X7R", 0, 0)])          # a DC block, no part of the match
def test_a_capacitor_in_an_rf_match(tmp_path, value, hits, checked):
    got, facts = audit(tmp_path, join(
        {"/RF": [("U1", "1", "passive", "ANT"), ("AE1", "1", "input", "A")],
         "GND": [("U1", "2", "power_in", "GND")]}, two("C1", "/RF", "GND")),
        {"U1": "SX1262", "C1": value}, "tuning_cap_dielectric")
    assert len(got) == hits and facts["tuning_caps_checked"] == checked
    assert facts["tuning_caps_unread"] == (["C1"] if value == "2.2pF" else [])


# --------------------------------------------------- 62: debug access

def debug(tmp_path, dio, clk, value="nRF52840", extra=None):
    nets = join({"/DIO": [("U1", "1", "bidirectional", "SWDIO"), *dio],
                 "/CLK": [("U1", "2", "input", "SWDCLK"), *clk],
                 "GND": [("U1", "3", "power_in", "VSS")]}, extra or {})
    return audit(tmp_path, nets, {"U1": value, "R1": "33"},
                 "debug_access_missing")


def test_debug_pins_need_something_a_probe_can_touch(tmp_path):
    pad = [("TP1", "1", "passive", "1")]
    head = [("J1", "2", "passive", "Pin_2")]
    chip = [("U2", "7", "bidirectional", "IO1")]
    hit, = debug(tmp_path, [], [])[0]
    assert hit["at"] == ["U1.2", "U1.1"]
    hit, = debug(tmp_path, pad, [])[0]
    assert "SWCLK (pin 2) reaches no" in hit["msg"]
    assert not debug(tmp_path, pad, head)[0]
    # wired to another chip is debug_pins_reused's
    assert not debug(tmp_path, chip, chip)[0]
    # behind a series resistor
    assert not debug(tmp_path, [("R1", "1", "passive", "")], head,
                     extra={"/SWD": [("R1", "2", "passive", ""), *pad]})[0]


def test_a_module_with_its_own_debug_pads_is_not_judged(tmp_path):
    hits, facts = debug(tmp_path, [], [], "Raspberry Pi Pico")
    assert not hits and facts["debug_access_checked"] == 0


# ------------------------------------------------ 63: interrupt lines

def irq(tmp_path, name="~{ALRT}", ptype="open_collector", extra=None):
    nets = join({"/ALERT": [("U1", "5", ptype, name),
                            ("U2", "4", "bidirectional", "PD2")],
                 "GND": [("U1", "4", "power_in", "GND"),
                         ("U2", "8", "power_in", "GND")],
                 "+3V3": [("U2", "7", "power_in", "VCC")]}, extra or {})
    return audit(tmp_path, nets, {"U1": "MAX17048", "U2": "ATmega328P",
                                  "R1": "10k", "R2": "1k"},
                 "irq_line_floating")


def test_an_open_drain_line_needs_a_pull_up(tmp_path):
    assert len(irq(tmp_path)[0]) == 1
    # the name alone says active low, so open-drain on most parts
    hit, = irq(tmp_path, "~{INT}", "passive")[0]
    assert "on most parts" in hit["msg"]
    assert not irq(tmp_path, extra=two("R1", "/ALERT", "+3V3"))[0]
    # the pull-up is on the far side of a series resistor
    assert not irq(tmp_path, extra=join(
        two("R2", "/ALERT", "/ALERT_R"), two("R1", "/ALERT_R", "+3V3")))[0]


@pytest.mark.parametrize("name, ptype", [
    ("INT", "output"), ("INT", "passive"), ("~{DRDY}", "passive"),
    ("SDA", "open_collector")])
def test_a_line_that_may_drive_both_ways_is_not_judged(tmp_path, name, ptype):
    hits, facts = irq(tmp_path, name, ptype)
    assert not hits and facts["irq_lines_checked"] == 0


# ------------------------------------------ 64: STM32 pins and blocks

@pytest.fixture
def stock():
    if env.kicad_symbol_dir() is None:
        pytest.skip("KiCad's stock symbols not installed")


def mcu(tmp_path, kind, lines, extra=None, constraints=None):
    """LINES {net: port} on an STM32G431, each also on a connector."""
    nets = {net: [("U1", str(10 + i), "bidirectional", port),
                  ("J1", str(i), "passive", "")]
            for i, (net, port) in enumerate(lines.items())}
    nets["GND"] = [("U1", "2", "power_in", "VSS")]
    nets["+3V3"] = [("U1", "1", "power_in", "VDD")]
    return audit(tmp_path, join(nets, extra or {}),
                 {"U1": STM, "R1": "4.7k", "R2": "4.7k"}, kind,
                 constraints)[0]


def test_an_analog_net_needs_an_adc_pin(tmp_path, stock):
    kind = "mcu_adc_channel"
    # PA11 lists ADC1_EXTI11, which starts a conversion and reads nothing
    for port in ("PB3", "PA11"):
        assert len(mcu(tmp_path, kind, {"/VSENSE": port})) == 1
    assert not mcu(tmp_path, kind, {"/VSENSE": "PA0"})
    assert not mcu(tmp_path, kind, {"/ADC_CS": "PB3"})
    assert not mcu(tmp_path, kind, {"/VSENSE": "PB3"},
                   constraints={"pin_modes": {"U1": {"PB3": "io"}}})


def test_one_block_must_have_the_whole_bus(tmp_path, stock):
    kind = "mcu_periph_split"
    good = {"/SCK": "PA5", "/MISO": "PA6", "/MOSI": "PA7"}
    assert not mcu(tmp_path, kind, good)
    hit, = mcu(tmp_path, kind, {**good, "/MOSI": "PB15"})
    assert "SPI1" in hit["msg"] and "SPI2" in hit["msg"]
    # PB3 and PB5 are both on SPI1 and SPI3; PB4 fits either
    assert not mcu(tmp_path, kind, {"/SCK": "PB3", "/MISO": "PB4",
                                    "/MOSI": "PB5"})


def test_two_buses_that_can_share_the_blocks_out_are_quiet(tmp_path, stock):
    kind = "mcu_periph_clash"
    first = {"/A_SCK": "PA5", "/A_MOSI": "PA7"}                    # SPI1
    assert not mcu(tmp_path, kind, {**first, "/B_SCK": "PB3",
                                    "/B_MOSI": "PB5"})             # or SPI3
    hit, = mcu(tmp_path, kind, {"/GPS_TX": "PA9", "/GPS_RX": "PA10",
                                "/RADIO_TX": "PB6", "/RADIO_RX": "PB7"})
    assert "can't run at the same time" in hit["msg"]

"""netlist_audit rules 69 and 70 and rule 32's Type-C limit (#1662): a supply
that goes to full output when its DAC is dead, an analog input on a digital
bus, and a USB-C sink that draws more than a port must give. Each has its
planted fault, the same circuit put right, and the wirings that look like the
fault and aren't."""
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for d in ("scripts", "scripts/lib", "tests", "tests/golden/mutations"):
    sys.path.insert(0, str(ROOT / d))

import netlist_audit as na  # noqa: E402
from test_part_wiring import join, two  # noqa: E402
from test_signal_pins import audit  # noqa: E402


@pytest.mark.parametrize("script, kind, ref, sev", [
    ("fb_dac_fails_high", "fb_dac_fails_high", "U91", "warning"),
    ("analog_in_on_bus", "analog_input_on_digital_net", "U91", "error"),
    ("usb_rd_only_over", "vbus_over", "J99", "warning"),
])
def test_the_planted_fault_is_caught_and_its_twin_is_quiet(
        script, kind, ref, sev, tmp_path):
    mod = importlib.import_module(script)
    for fault in (True, False):
        f = tmp_path / f"{fault}.net"
        f.write_text(mod.netlist(fault), encoding="utf-8")
        power = getattr(mod, "POWER", [])
        if script == "usb_rd_only_over" and not fault:
            power = [{"net": "/VBUS_C", "current_a": 0.8}]
        viol = na.audit(na.parse_netlist(f), {"power": power}, None)[0]
        assert [(v["severity"], ref in v["refs"]) for v in viol
                if v["kind"] == kind] == [(sev, True)] * int(fault)


def pin(net, ref, num, kind="passive", name=""):
    return {net: [(ref, num, kind, name)]}


# ------------------------------------------------- 69: a DAC-set supply

SET = join({"+12V": [("U1", "3", "power_in", "VIN")],
            "/SW": [("U1", "2", "output", "SW")],
            "/FB": [("U1", "4", "input", "FB")],
            "GND": [("U1", "1", "power_in", "GND")],
            "/SET": [("U2", "1", "output", "VOUT")]},
           two("L1", "/SW", "/VADJ"), two("R1", "/VADJ", "/FB"),
           two("R2", "/FB", "GND"), two("R3", "/FB", "/SET"),
           pin("/VADJ", "J1", "1"))
VALUES = {"U1": "TPS54302", "U2": "MCP4725A0", "L1": "10uH", "R1": "100k",
          "R2": "13k", "R3": "27k"}


def dac(tmp_path, *more, nets=SET, values=None, power=()):
    hits, facts = audit(tmp_path, join(nets, *more),
                        {**VALUES, **(values or {})}, "fb_dac_fails_high",
                        {"power": list(power)})
    return hits, facts


def test_a_dead_dac_gives_the_top_voltage(tmp_path):
    (hit,), facts = dac(tmp_path)
    assert hit["case"] == "unstated"
    assert hit["top_v"] == pytest.approx(0.596 * (1 + 100 / 13 + 100 / 27),
                                         rel=0.01)
    assert facts["dac_set_supplies_checked"] == ["U1"]


@pytest.mark.parametrize("max_v, n", [(12.0, 0), (5.0, 1)])
def test_the_stated_limit_decides(tmp_path, max_v, n):
    hits, _ = dac(tmp_path, power=[{"net": "/VADJ", "max_v": max_v}])
    assert [h["case"] for h in hits] == ["stated"] * n


def test_a_small_trim_is_quiet(tmp_path):
    assert not dac(tmp_path, values={"R3": "2.2M"})[0]


def test_the_input_is_the_ceiling_unless_usb_pd_can_raise_it(tmp_path):
    nets = join({"+5V": SET["+12V"]},
                {n: p for n, p in SET.items() if n != "+12V"})
    power = [{"net": "/VADJ", "max_v": 6.0}]
    assert not dac(tmp_path, nets=nets, power=power)[0]
    assert dac(tmp_path, pin("+5V", "U9", "1", "power_in", "VBUS"),
               nets=nets, power=power, values={"U9": "CH224A"})[0]


def test_a_filtered_pwm_pin_is_a_dac_too(tmp_path):
    nets = join({n: p for n, p in SET.items() if n != "/SET"},
                two("R4", "/SET", "/PWM_VADJ"), two("C4", "/SET", "GND"),
                pin("/SET", "R3", "2"),
                pin("/PWM_VADJ", "U2", "7", "output", "PA8"))
    values = {"U2": "STM32G431CBTx", "R3": "22k", "R4": "4.7k", "C4": "1uF"}
    assert len(dac(tmp_path, nets=nets, values=values)[0]) == 1


def test_a_divider_with_no_dac_is_not_judged(tmp_path):
    hits, facts = dac(tmp_path, values={"U2": "TLV9062"})
    assert not hits and facts["dac_set_supplies_checked"] == []


def test_an_unknown_reference_is_not_judged(tmp_path):
    hits, facts = dac(tmp_path, values={"U1": "XYZ1234"})
    assert not hits
    assert any(n.startswith("fb_dac_fails_high") for n in facts["not_judged"])


# ------------------------------------------------- 70: analog on a bus

def bus(tmp_path, *nets, **values):
    return audit(tmp_path, join({}, *nets), values,
                 "analog_input_on_digital_net")


def test_another_chips_data_pin_is_enough(tmp_path):
    hits, facts = bus(tmp_path, pin("/N1", "U1", "3", "input", "IN+"),
                      pin("/N1", "U2", "5", "bidirectional", "SDA"),
                      U1="TLV9061", U2="TMP117")
    assert [(h["net"], h["refs"]) for h in hits] == [("/N1", ["U1"])]
    assert facts["analog_inputs_checked"] == 1


def test_a_bus_name_is_enough(tmp_path):
    hits, _ = bus(tmp_path, pin("/adc/SPI_MOSI", "U1", "3", "input", "AIN2"),
                  pin("/adc/SPI_MOSI", "R1", "1"), U1="ADS1115", R1="100")
    assert len(hits) == 1


@pytest.mark.parametrize("name, net, other, value", [
    ("AIN2", "/SENSE", "OUT", "ADS1115"),        # a plain signal
    ("SDI", "/MOSI", "MOSI", "ADS131M04"),       # the ADC's own bus pin
    ("AIN1", "/SDA", "SDA", "STM32G431CBTx"),    # a microcontroller
    ("IN+", "/UART_TX", "TX", "TLV3201"),        # a comparator as receiver
    ("AIN2", "/SCLAMP", "OUT", "ADS1115"),       # not a bus's name
])
def test_what_is_not_the_fault(tmp_path, name, net, other, value):
    assert not bus(tmp_path, pin(net, "U1", "3", "input", name),
                   pin(net, "U2", "5", "output", other), U1=value,
                   U2="XYZ")[0]


def test_a_motor_drivers_logic_input_is_quiet(tmp_path):
    assert not bus(tmp_path, pin("/SCK", "U1", "3", "input", "AIN1"),
                   pin("/B", "U1", "4", "input", "BIN1"),
                   U1="DRV8833")[0]


# ------------------------------------------------- 32: Type-C, Rd only

PORT = join({"/VBUS": [("J1", "A4", "passive", "VBUS")],
             "/CC1": [("J1", "A5", "passive", "CC1")],
             "/CC2": [("J1", "B5", "passive", "CC2")],
             "GND": [("J1", "A1", "passive", "GND")]},
            two("R1", "/CC1", "GND"), two("R2", "/CC2", "GND"))
LOAD = pin("/VBUS", "U1", "3", "power_in", "VIN")
FUSED = join(two("F1", "/VBUS", "/VIN"),
             pin("/VIN", "U1", "3", "power_in", "VIN"))


def usb(tmp_path, *more, amps=2.0, net="/VBUS", **values):
    return len(audit(tmp_path, join(PORT, *more), {
        "J1": "USB_C_Receptacle_USB2.0", "R1": "5.1k", "R2": "5.1k",
        "U1": "TPS54302", **values}, "vbus_over",
        {"power": [{"net": net, "current_a": amps}]})[0])


@pytest.mark.parametrize("amps, n", [(0.9, 0), (1.5, 1)])
def test_the_line_is_900_ma(tmp_path, amps, n):
    assert usb(tmp_path, LOAD, amps=amps) == n


@pytest.mark.parametrize("fuse, n", [
    ("PTC 750mA", 0), ("PTC 1.5A", 1), ("PTC 1.1A 6V", 1), ("3A fast", 1)])
def test_only_a_ptc_that_holds_less_caps_the_draw(tmp_path, fuse, n):
    assert usb(tmp_path, FUSED, net="/VIN", F1=fuse) == n


def test_a_ptc_beside_another_load_caps_nothing(tmp_path):
    assert usb(tmp_path, FUSED, pin("/VBUS", "U3", "1", "power_in", "VIN"),
               F1="PTC 750mA", U3="AP2112K") == 1


def test_a_chip_that_reads_cc_is_quiet_and_an_esd_part_is_not(tmp_path):
    cc = pin("/CC1", "U3", "9", "input", "PA4")
    assert usb(tmp_path, LOAD, cc, U3="STM32G031K8T") == 0
    assert usb(tmp_path, LOAD, cc, U3="TPD4E05U06") == 1


def test_other_cc_resistors_are_not_judged(tmp_path):
    assert usb(tmp_path, LOAD, R1="56k", R2="56k") == 0

"""netlist_audit's signal-level rules (lib/signal_domains.py): a control
signal's active level across a connection (class 14 of the gaps list),
and an I/O pin's supply domain against its net's level (class 15).

The planted faults are built from datasheets and general design
knowledge, each with a quiet twin that differs only in the fault:
- a supervisor's active-low reset output into an active-high reset input,
  directly, through a 0 ohm rename and through a TXB0104 channel;
- a regulator's power-good into a shutdown input that asserts high;
- a reset input asserting low with only a pull-down on it;
- an ESP32 module's EN (it turns on high) with only a pull-down on it;
- a 74HC573's LE (transparent while high, TI SCLS147) tied to ground, a
  74HC595's RCLK (storage clock, TI SCLS041) tied to a rail or held by a
  pull, a 74HC165's ~PL tied low; a latch pin on an unlisted part is
  not_judged;
- an active-low ~{CS} into a 74HC573's active-high LE (also with its LE
  drawn under an odd name and placed by the package's pin 11; quiet
  driven high-true; a package with no pin table or a logic part the
  table doesn't list is not_judged), and an active-low
  ~{ALERT} (TI TMP102, open drain) into a regulator's active-high EN,
  directly and through a buffer, quiet through a 74HC04;
- two power-goods through a NAND into an active-high enable (quiet
  through an AND), two fault flags through an AND where the shutdown
  needs an OR; the same through 3, 4 and 8-input NAND and NOR gates
  read by package pin (74HC10/27/20/30, CD4002B/4012B; quiet through a
  74HC21); a gate the table doesn't know is not_judged;
- a 5 V 74HC595 output into an RP2040 GPIO (IOVDD + 0.5 V abs max, RP2040
  datasheet 5.5.1, pin_abs_max.yaml);
- a 3.3 V RP2040 output into a 5 V 74HC input (VIH 3.15 V at 4.5 V, TI
  SN74HC245 recommended operating conditions);
- a two-bank MCU's 1.8 V port G (VDDIO2, ST DS11585 3.9.1,
  io_groups.yaml) into a 3.3 V 74HC input, quiet with the bank on 3.3 V;
  banks on several rails with no group row are not_judged;
- an I2C line pulled to 5 V into an RP2040."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests" / "golden" / "mutations"))

import enable_held_off  # noqa: E402
import netlist_audit  # noqa: E402
import signal_domains  # noqa: E402

KINDS = ("polarity_", "idle_pull_asserted", "enable_held_off", "io_domain_", "io_series_drop",
         "latch_enable_held", "latch_enable_polarity",
         "drive_level_mismatch")

HC_ROW = {"mpn": "SN74HC245", "match": r"^(SN)?74HC\d", "pintypes": "input",
          "vin_max_vdd": 0.0, "vih": 3.15, "vih_vdd": 4.5,
          "source": "TI SN74HC245 SCLS131 6.3", "verified": True}


def _m(ref, pin, func="", ptype="passive"):
    return {"ref": ref, "pin": pin, "pintype": ptype, "pinfunction": func}


def _audit(comps, nets, io_tolerance=None, pin_leakage=None):
    parsed = {"components": {r: {"value": v, "footprint": "",
                                 "libsource": ("", "")}
                             for r, v in comps.items()},
              "nets": nets}
    viol, facts = netlist_audit.audit(
        parsed, {}, None, pin_requirements=[], pin_states=[],
        stock_symbols="", io_tolerance=io_tolerance or [],
        pin_leakage=pin_leakage)
    return [x for x in viol if x["kind"].startswith(KINDS)], facts


def _rails(*parts):
    """+3V3, +5V and GND nets with each (ref, pin, rail, func) power pin."""
    nets = {"+3V3": [], "+5V": [], "GND": []}
    for ref, pin, rail, func in parts:
        nets[rail].append(_m(ref, pin, func, "power_in"))
    return nets


# ------------------------------------------------------------ name levels

def test_name_levels_read_every_active_low_marker():
    low = ["~{RESET}", "RST#", "nRST", "NRST", "RESET_N", "RESETB", "/RESET",
           "~RESET", "RST*", "PC6/~{RESET}", "RUN", "~{CS}", "CSN", "CSB"]
    for n in low:
        assert signal_domains.name_level(n)[1] == "low", n
    for n in ("RESET", "RST", "MR", "CS1", "CE2", "EN", "PG", "OE"):
        assert signal_domains.name_level(n)[1] == "high", n


def test_port_pins_and_plain_names_say_nothing():
    for n in ("PA3", "GPIO12", "PB2/~{SS}", "SCK", "D3", "ENB", "NC", "IO5"):
        assert signal_domains.name_level(n) is None, n


def test_inverted_stems_assert_their_kind_low():
    assert signal_domains.name_level("SHDN") == ("enable", "low")
    assert signal_domains.name_level("~{SHDN}") == ("enable", "high")
    assert signal_domains.name_level("FAULT") == ("good", "low")
    assert signal_domains.name_level("BUSY") == ("ready", "low")


# ------------------------------------------------------- polarity_mismatch

def _reset(active_high=True, via=None):
    """U1 TPS3839 supervisor (~{RESET} push-pull out) into U2's reset.
    via: None (one net), 'R' (a 0 ohm link), 'TXB' (a TXB0104 channel)."""
    comps = {"U1": "TPS3839", "U2": "FPGA_X"}
    nets = _rails(("U1", "3", "+3V3", "VDD"), ("U2", "9", "+3V3", "VCC"))
    rin = _m("U2", "5", "RESET" if active_high else "~{RESET}", "input")
    out = _m("U1", "1", "~{RESET}", "output")
    if via is None:
        nets["SYS_RST"] = [out, rin]
    elif via == "R":
        comps["R7"] = "0"
        nets["SV_RST"] = [out, _m("R7", "1")]
        nets["FPGA_RST"] = [_m("R7", "2"), rin]
    else:
        comps["U3"] = "TXB0104"
        nets["+3V3"] += [_m("U3", "1", "VCCA", "power_in"),
                         _m("U3", "14", "VCCB", "power_in")]
        nets["SV_RST"] = [out, _m("U3", "2", "A1", "bidirectional")]
        nets["FPGA_RST"] = [_m("U3", "13", "B1", "bidirectional"), rin]
    return comps, nets


def test_active_low_reset_into_active_high_input_is_an_error():
    hits, facts = _audit(*_reset())
    assert [(h["kind"], h["severity"], h["refs"]) for h in hits] == [
        ("polarity_mismatch", "error", ["U1", "U2"])]
    assert "~{RESET}" in hits[0]["msg"]
    assert facts["polarity_pins_checked"] >= 2


def test_matching_reset_levels_are_quiet():
    hits, _ = _audit(*_reset(active_high=False))
    assert hits == []


def test_mismatch_through_a_zero_ohm_rename():
    hits, _ = _audit(*_reset(via="R"))
    assert [h["kind"] for h in hits] == ["polarity_mismatch"]
    assert "R7" in hits[0]["msg"]
    assert _audit(*_reset(active_high=False, via="R"))[0] == []


def test_mismatch_through_a_translator_channel():
    hits, _ = _audit(*_reset(via="TXB"))
    assert [h["kind"] for h in hits] == ["polarity_mismatch"]
    assert "U3" in hits[0]["msg"]
    assert _audit(*_reset(active_high=False, via="TXB"))[0] == []


def test_an_inverter_is_never_joined():
    comps, nets = _reset()
    comps["U3"] = "74LVC1G04"
    nets["SV_RST"] = [nets.pop("SYS_RST")[0], _m("U3", "2", "A", "input")]
    nets["FPGA_RST"] = [_m("U3", "4", "Y", "output"),
                        _m("U2", "5", "RESET", "input")]
    assert _audit(comps, nets)[0] == []


def test_power_good_into_a_shutdown_input_is_flagged():
    comps = {"U1": "TPS62130", "U2": "LT3045"}
    nets = _rails(("U1", "1", "+5V", "PVIN"), ("U2", "1", "+5V", "IN"))
    nets["PG_3V3"] = [_m("U1", "3", "PG", "open_collector"),
                      _m("U2", "4", "SHDN", "input")]
    hits, _ = _audit(comps, nets)
    assert [(h["kind"], h["severity"]) for h in hits] == [
        ("polarity_mismatch", "warning")]
    nets["PG_3V3"][1] = _m("U2", "4", "~{SHDN}", "input")
    assert _audit(comps, nets)[0] == []


def test_irq_mismatch_is_only_a_warning():
    comps = {"U1": "SENSOR_X", "U2": "CPU_X"}
    nets = _rails(("U1", "1", "+3V3", "VDD"), ("U2", "1", "+3V3", "VDD"))
    nets["IRQ"] = [_m("U1", "2", "INT", "output"),
                   _m("U2", "7", "~{IRQ}", "input")]
    # U1's symbol marks its chip select, so its plain INT asserts high
    nets["SPI_CS"] = [_m("U1", "3", "~{CS}", "input"),
                      _m("U2", "8", "SPI_CS", "output")]
    hits, _ = _audit(comps, nets)
    assert [(h["kind"], h["severity"]) for h in hits] == [
        ("polarity_mismatch", "warning")]


def test_plain_strobes_on_a_part_with_no_bars_are_not_judged():
    # a YMF262-style symbol draws CS, RD and WR with no bars at all
    # (karabas-megabuzz U8): its plain names say nothing about level
    comps = {"U1": "FM_SYNTH", "U2": "CPLD_X"}
    nets = _rails(("U1", "1", "+5V", "VDD"), ("U2", "1", "+5V", "VCC"))
    nets["~{RD}"] = [_m("U1", "2", "RD", "input"),
                     _m("U2", "7", "~{RD}", "output")]
    nets["~{YM_CS}"] = [_m("U1", "3", "CS", "input"),
                        _m("U2", "8", "~{CS}", "output")]
    assert _audit(comps, nets)[0] == []


def test_pins_strapped_to_ground_are_not_a_polarity_line():
    # a ~{CS} and a CE tied to GND are straps (megabuzz U4, U9)
    comps = {"U1": "SWITCH_X", "U2": "SYNTH_X"}
    nets = _rails(("U1", "1", "+3V3", "VCC"), ("U2", "1", "+3V3", "VDD"))
    nets["GND"] += [_m("U1", "2", "CE", "input"),
                    _m("U1", "3", "~{OE}", "input"),
                    _m("U2", "2", "~{CS}", "input"),
                    _m("U2", "3", "OE", "input")]
    assert _audit(comps, nets)[0] == []


def test_multi_function_pin_names_are_not_judged():
    # CY7C68013A RDY0/SLRD meets an FPGA's BUSY (glasgow): firmware
    # picks the role
    assert signal_domains.name_level("RDY0/SLRD") is None
    assert signal_domains.name_level("PC6/~{RESET}") == ("reset", "low")
    comps = {"U1": "FX2_X", "U2": "FPGA_X"}
    nets = _rails(("U1", "1", "+3V3", "VCC"), ("U2", "1", "+3V3", "VCC"))
    nets["RD"] = [_m("U1", "2", "RDY0/SLRD", "input"),
                  _m("U2", "7", "BUSY", "bidirectional")]
    assert _audit(comps, nets)[0] == []


def test_b_suffix_on_a_net_is_not_a_bar():
    # PDLC_PG_B is channel B's power-good, not PG asserting low
    assert signal_domains.net_name_level("/PDLC_PG_B") is None
    assert signal_domains.net_name_level("/PG_N") == ("good", "low")


def test_an_enable_pulled_on_is_an_always_on_strap():
    comps = {"U1": "LDO_X", "R1": "100k"}
    nets = _rails(("U1", "1", "+5V", "VIN"))
    nets["EN"] = [_m("U1", "2", "EN", "input"), _m("R1", "1")]
    nets["+5V"].append(_m("R1", "2"))
    assert _audit(comps, nets)[0] == []


def test_one_parts_own_pins_are_not_compared():
    comps = {"U1": "SRAM_X"}
    nets = _rails(("U1", "28", "+5V", "VCC"))
    nets["SEL"] = [_m("U1", "20", "~{CE}", "input"),
                   _m("U1", "26", "CE2", "input")]
    assert _audit(comps, nets)[0] == []


# ------------------------------------------------------- polarity_net_name

def test_net_named_active_low_on_an_active_high_pin():
    comps = {"U1": "CPU_X", "U2": "PHY_X"}
    nets = _rails(("U1", "1", "+3V3", "VDD"), ("U2", "1", "+3V3", "VDD"))
    nets["~{PHY_RST}"] = [_m("U1", "4", "PA4", "bidirectional"),
                          _m("U2", "9", "RST", "input")]
    hits, _ = _audit(comps, nets)
    assert [h["kind"] for h in hits] == ["polarity_net_name"]
    nets["~{PHY_RST}"][1] = _m("U2", "9", "~{RST}", "input")
    assert _audit(comps, nets)[0] == []


def test_plain_net_names_say_nothing():
    comps = {"U1": "CPU_X", "U2": "PHY_X"}
    nets = _rails(("U1", "1", "+3V3", "VDD"), ("U2", "1", "+3V3", "VDD"))
    nets["PHY_RST"] = [_m("U1", "4", "PA4", "bidirectional"),
                       _m("U2", "9", "~{RST}", "input")]
    assert _audit(comps, nets)[0] == []


# ------------------------------------------------------ idle_pull_asserted

def _pulled(to):
    comps = {"U1": "CODEC_X", "R1": "10k"}
    nets = _rails(("U1", "1", "+3V3", "VDD"))
    nets[to].append(_m("R1", "2"))
    nets["CODEC_RST"] = [_m("U1", "5", "~{RESET}", "input"), _m("R1", "1")]
    return comps, nets


def test_reset_held_asserted_by_its_only_pull():
    hits, _ = _audit(*_pulled("GND"))
    assert [(h["kind"], h["severity"], h["refs"]) for h in hits] == [
        ("idle_pull_asserted", "error", ["U1"])]
    assert _audit(*_pulled("+3V3"))[0] == []


def test_a_driven_reset_is_not_judged_by_its_pull():
    comps, nets = _pulled("GND")
    comps["U2"] = "CPU_X"
    nets["CODEC_RST"].append(_m("U2", "7", "PB3", "bidirectional"))
    assert _audit(comps, nets)[0] == []


def test_a_header_on_the_line_can_drive_it():
    comps, nets = _pulled("GND")
    comps["J1"] = "Conn_01x02"
    nets["CODEC_RST"].append(_m("J1", "1"))
    assert _audit(comps, nets)[0] == []


def test_open_drain_reset_line_with_only_a_pull_down():
    comps, nets = _pulled("GND")
    comps["U2"] = "TPS3839"
    nets["CODEC_RST"].append(_m("U2", "1", "~{RESET}", "open_collector"))
    hits, _ = _audit(comps, nets)
    assert [h["kind"] for h in hits] == ["idle_pull_asserted"]
    assert "open-drain" in hits[0]["msg"]


def test_a_debug_probe_does_not_release_a_reset_pulled_down():
    comps, nets = _pulled("GND")
    comps["J1"] = "SWD"
    nets["CODEC_RST"].append(_m("J1", "1"))
    hits, _ = _audit(comps, nets)
    assert [h["kind"] for h in hits] == ["idle_pull_asserted"]
    assert "J1" in hits[0]["msg"]


# --------------------------------------------------------- enable_held_off

def _enable(to, func="EN", button=None):
    """U1's enable FUNC with one pull to TO, a capacitor, and a push button
    to BUTTON."""
    comps = {"U1": "ESP32-S3-WROOM-1", "R1": "10k", "C1": "100n"}
    nets = _rails(("U1", "2", "+3V3", "3V3"), ("U1", "1", "GND", "GND"))
    nets[to].append(_m("R1", "2"))
    nets["GND"].append(_m("C1", "2"))
    nets["CHIP_EN"] = [_m("U1", "3", func, "input"), _m("R1", "1"),
                       _m("C1", "1")]
    if button:
        comps["SW1"] = "SW_Push"
        nets["CHIP_EN"].append(_m("SW1", "1"))
        nets[button].append(_m("SW1", "2"))
    return comps, nets


def test_an_enable_pulled_to_ground_never_turns_the_part_on():
    for button in (None, "GND"):
        hits, _ = _audit(*_enable("GND", button=button))
        assert _kinds(hits) == [("enable_held_off", "warning", ["U1"])]


def test_an_enable_that_is_on_or_can_be_turned_on_is_quiet():
    assert _audit(*_enable("+3V3", button="GND"))[0] == []
    # the button turns it on by hand
    assert _audit(*_enable("GND", button="+3V3"))[0] == []
    comps, nets = _enable("GND")
    comps["U2"] = "CPU_X"
    nets["CHIP_EN"].append(_m("U2", "7", "PB3", "bidirectional"))
    assert _audit(comps, nets)[0] == []


def test_a_spare_channel_held_off_is_quiet():
    comps, nets = _enable("GND", func="EN2")
    nets["+3V3"].append(_m("U1", "4", "EN1", "input"))
    assert _audit(comps, nets)[0] == []


def test_a_shutdown_pin_is_judged_only_when_its_level_is_marked():
    assert _kinds(_audit(*_enable("GND", func="~{SHDN}"))[0]) == [
        ("enable_held_off", "warning", ["U1"])]
    # PD drawn without its bar, pulled high to keep the part on
    assert _audit(*_enable("+3V3", func="PD"))[0] == []


def _tied(value, pin, func, to, ptype="input"):
    comps = {"U1": value}
    nets = _rails(("U1", "20", "+3V3", "VCC"), ("U1", "10", "GND", "GND"))
    nets[to].append(_m("U1", pin, func, ptype))
    return comps, nets


def test_an_enable_tied_to_its_off_level():
    off = [("enable_held_off", "warning", ["U1"])]
    assert _kinds(_audit(*_tied("REG_X", "1", "EN", "GND"))[0]) == off
    assert _audit(*_tied("REG_X", "1", "EN", "+3V3"))[0] == []
    # a symbol that leaves its pins passive says too little to judge
    assert _audit(*_tied("REG_X", "1", "EN", "GND", "passive"))[0] == []
    comps, nets = _tied("REG_X", "1", "EN2", "GND")
    nets["+3V3"].append(_m("U1", "4", "EN1", "input"))
    assert _audit(comps, nets)[0] == []


def test_a_bus_transceiver_whose_output_enable_is_tied_high():
    off = [("enable_held_off", "warning", ["U1"])]
    for value in ("74HC245", "SN74CB3T3245PW", "74LVC245A"):
        assert _kinds(_audit(*_tied(value, "19", "CE", "+3V3"))[0]) == off
        assert _audit(*_tied(value, "19", "CE", "GND"))[0] == []
    # another part's pin 19
    assert _audit(*_tied("CPU_X", "19", "CE", "+3V3"))[0] == []


def _driven(func, to, other):
    """U1's FUNC and U2's OTHER pin on one line with a pull to TO."""
    comps = {"U1": "MEM_X", "U2": "CPU_X", "R1": "10k"}
    nets = _rails(("U1", "8", "+3V3", "VCC"), ("U1", "4", "GND", "GND"))
    nets[to].append(_m("R1", "2"))
    nets["LINE"] = [_m("U1", "1", func, "input"), _m("R1", "1"),
                    _m("U2", "7", other, "bidirectional")]
    return comps, nets


def test_a_driven_select_or_i2c_line_pulled_to_ground():
    low = [("idle_pull_asserted", "warning", ["U1"])]
    for func, other in (("~{CS}", "PB3"), ("SCL", "PB6/SCL")):
        assert _kinds(_audit(*_driven(func, "GND", other))[0]) == low
        assert _audit(*_driven(func, "+3V3", other))[0] == []
        # a second resistor to a supply no part marks as one is a pull too
        comps, nets = _driven(func, "GND", other)
        comps["R2"] = "4k7"
        nets["LINE"].append(_m("R2", "1"))
        nets["VDD_IO"] = [_m("R2", "2")]
        assert _audit(comps, nets)[0] == []
    # firmware often holds a part in reset or off until it is ready
    assert _audit(*_driven("~{RESET}", "GND", "PB3"))[0] == []
    # a hub's SCL pin read as a strap: no second part on the bus
    assert _audit(*_driven("SCL", "GND", "PB3"))[0] == []


def test_the_enable_mutant_and_its_twin(tmp_path):
    for fault in (True, False):
        f = tmp_path / f"{fault}.net"
        f.write_text(enable_held_off.netlist(fault))
        viol = netlist_audit.audit(netlist_audit.parse_netlist(f), {}, None,
                                   stock_symbols="")[0]
        hits = [v["refs"] for v in viol if v["kind"] == "enable_held_off"]
        assert hits == ([["U91"]] if fault else [])


# ------------------------------------------------------- latch_enable_held

def _latch(value, func, to, pin_type="input"):
    """U1 (VALUE) with its latch pin FUNC on net LATCH; TO is a rail to
    tie it to, 'pull+3V3'/'pullGND' for a lone pull, or 'mcu' for a
    controller output driving it."""
    comps = {"U1": value, "U2": "RP2040", "R1": "10k"}
    nets = _rails(("U1", "16", "+3V3", "VCC"), ("U1", "8", "GND", "GND"),
                  ("U2", "1", "+3V3", "IOVDD"))
    pin = _m("U1", "11", func, pin_type)
    if to in nets:
        nets[to].append(pin)
    else:
        nets["LATCH"] = [pin]
        if to.startswith("pull"):
            nets["LATCH"].append(_m("R1", "1"))
            nets[to[4:]].append(_m("R1", "2"))
        else:
            nets["LATCH"].append(_m("U2", "5", "GPIO5", "bidirectional"))
    return comps, nets


def _kinds(hits):
    return [(h["kind"], h["severity"], h["refs"]) for h in hits]


def test_a_transparent_high_latch_enable_tied_low_never_updates():
    hits, facts = _audit(*_latch("74HC573", "LE", "GND"))
    assert _kinds(hits) == [("latch_enable_held", "error", ["U1"])]
    assert "never update" in hits[0]["msg"]
    assert facts["latch_enables_checked"] == 1


def test_the_same_latch_enable_driven_or_held_transparent_is_quiet():
    assert _audit(*_latch("74HC573", "LE", "mcu"))[0] == []
    # held high, a 573 is a transparent buffer
    assert _audit(*_latch("74HC573", "LE", "+3V3"))[0] == []


def test_a_storage_clock_held_either_way_never_updates():
    for to in ("+3V3", "GND", "pullGND", "pull+3V3"):
        hits, _ = _audit(*_latch("SN74HC595DR", "RCLK", to))
        assert _kinds(hits) == [("latch_enable_held", "error", ["U1"])], to
    assert "only pull" in _audit(*_latch("74HC595", "RCLK", "pullGND"))[
        0][0]["msg"]
    assert _audit(*_latch("74HC595", "RCLK", "mcu"))[0] == []


def test_an_active_low_load_pin_is_read_through_its_bar():
    hits, _ = _audit(*_latch("74HC165", "~{PL}", "GND"))
    assert _kinds(hits) == [("latch_enable_held", "error", ["U1"])]
    hits, _ = _audit(*_latch("74HC165", "SH/~{LD}", "+3V3"))
    assert _kinds(hits) == [("latch_enable_held", "error", ["U1"])]
    assert _audit(*_latch("74HC165", "~{PL}", "mcu"))[0] == []


def test_an_active_low_latch_enable_held_high_never_updates():
    hits, _ = _audit(*_latch("74HC259", "~{LE}", "+3V3"))
    assert _kinds(hits) == [("latch_enable_held", "error", ["U1"])]
    assert _audit(*_latch("74HC259", "~{LE}", "GND"))[0] == []


def test_a_strobe_on_an_unlisted_part_is_not_judged():
    hits, facts = _audit(*_latch("DISPLAY_X", "STB", "GND"))
    assert hits == []
    assert any(n.startswith("latch_enable_held") for n in facts["not_judged"])
    # a latch-named pin someone drives is nothing to judge
    hits, facts = _audit(*_latch("DISPLAY_X", "STB", "mcu"))
    assert not any(n.startswith("latch_enable_held")
                   for n in facts.get("not_judged", []))


def test_other_pins_of_a_latch_are_not_its_enable():
    # a 573's ~OE tied low is the usual always-driving strap
    assert _audit(*_latch("74HC573", "~{OE}", "GND"))[0] == []
    assert _audit(*_latch("74HC595", "SRCLK", "mcu"))[0] == []

# --------------------------------------------------- latch_enable_polarity

def _drive(value, func, drv, inverter=False, drv_type="output"):
    """U1 (VALUE) with its latch pin FUNC on net LATCH, driven by U3 (a
    CPLD that also has a ~{RD} output) through its pin DRV; with INVERTER
    the line goes through U4 (74HC04) pin 1 in, pin 2 out."""
    comps = {"U1": value, "U3": "XC9572", "U4": "74HC04"}
    nets = _rails(("U1", "20", "+3V3", "VCC"), ("U1", "10", "GND", "GND"),
                  ("U3", "1", "+3V3", "VCC"))
    nets["RD_N"] = [_m("U3", "3", "~{RD}", "output")]
    src = _m("U3", "2", drv, drv_type)
    pin = _m("U1", "11", func, "input")
    if inverter:
        nets["STB_N"] = [src, _m("U4", "1", "1A", "input")]
        nets["LATCH"] = [pin, _m("U4", "2", "1Y", "output")]
    else:
        nets["LATCH"] = [pin, src]
    return comps, nets


def test_an_active_low_select_into_a_transparent_high_enable_is_a_fault():
    hits, facts = _audit(*_drive("74HC573", "LE", "~{CS}"))
    assert _kinds(hits) == [("latch_enable_polarity", "error", ["U1"])]
    assert "asserts low" in hits[0]["msg"]
    assert facts["latch_drive_checked"] == 1


def test_the_same_select_through_an_inverter_is_quiet():
    hits, facts = _audit(*_drive("74HC573", "LE", "~{CS}", inverter=True))
    assert hits == []
    assert facts["latch_drive_checked"] == 1


def test_a_matching_level_or_a_port_pin_driver_is_quiet():
    assert _audit(*_drive("74HC573", "LE", "ALE"))[0] == []
    assert _audit(*_drive("74HC259", "~{LE}", "~{WR}"))[0] == []
    assert _audit(*_drive("74HC573", "LE", "GPIO5", drv_type="bidirectional"))[0] == []
    assert _audit(*_drive("74HC273", "LE", "Q0"))[0] == []


def test_a_plain_strobe_into_an_active_low_load_is_a_fault():
    hits, _ = _audit(*_drive("74HC165", "~{PL}", "STB"))
    assert _kinds(hits) == [("latch_enable_polarity", "error", ["U1"])]


def test_an_edge_storage_clock_is_not_judged_for_polarity():
    hits, facts = _audit(*_drive("74HC595", "RCLK", "~{CS}"))
    assert hits == []
    assert facts["latch_drive_checked"] == 0


def test_a_driver_of_unknown_level_is_not_judged():
    comps, nets = _drive("74HC573", "LE", "1")
    nets["LATCH"] = [nets["LATCH"][0], _m("J1", "1", "1", "passive")]
    comps["J1"] = "Conn_01x02"
    hits, facts = _audit(comps, nets)
    assert hits == []
    nj = facts["not_judged"]
    assert any("latch_enable_polarity on LATCH" in x for x in nj), nj



def test_a_marked_driver_of_any_name_asserts_low():
    """An overbar, a leading '/' or a trailing '#' on a single-role driver
    pin says it asserts low even when its stem is no control name (a
    CPU's address or data strobe): into a transparent-high LE, a fault."""
    for drv in ("~{AS}", "/DS", "AS#"):
        hits, facts = _audit(*_drive("74HC573", "LE", drv))
        assert _kinds(hits) == [("latch_enable_polarity", "error", ["U1"])], drv
        assert "marked active low" in hits[0]["msg"], drv
        assert facts["latch_drive_checked"] == 1


def test_a_marked_driver_into_a_matching_enable_is_quiet():
    assert _audit(*_drive("74HC259", "~{LE}", "~{AS}"))[0] == []
    assert _audit(*_drive("74HC573", "LE", "~{AS}", inverter=True))[0] == []
    # an overbarred logic or data output is a complement or a bus bit,
    # not an asserted level: a flip-flop's ~{Q}, a gate's ~{Y} or ~{2Y},
    # a data pin ~{D0}..~{D7}, a decoder's ~{Y0} (its select level comes
    # from no table here, so it stays a data line, as before)
    for drv in ("~{Q}", "~{Y}", "~{2Y}", "~{D0}", "~{D7}", "~{Y0}"):
        hits, _ = _audit(*_drive("74HC573", "LE", drv))
        assert hits == [], drv
    # an inverter whose output pin is drawn ~{Y} turns a low ~{CS} high,
    # the level a transparent-high LE wants
    comps, nets = _drive("74HC573", "LE", "~{CS}", inverter=True)
    nets["LATCH"][1] = _m("U4", "2", "~{Y}", "output")
    hits, _ = _audit(comps, nets)
    assert hits == []


def test_an_overbarred_enable_driven_the_wrong_way_is_a_fault():
    """74HC259 LE is active low only through its ~{LE} overbar; a plain
    ALE asserts high into it."""
    hits, _ = _audit(*_drive("74HC259", "~{LE}", "ALE"))
    assert _kinds(hits) == [("latch_enable_polarity", "error", ["U1"])]


def test_a_partly_overbarred_driver_is_not_judged():
    for drv in ("~{A}S", "A~{S}"):
        hits, facts = _audit(*_drive("74HC573", "LE", drv))
        assert hits == [], drv
        nj = facts["not_judged"]
        assert any("latch_enable_polarity on LATCH" in x and
                   "part of its name" in x for x in nj), (drv, nj)


def test_a_partial_overbar_says_no_level():
    from signal_domains import name_level, partial_bar
    assert partial_bar("~{RE}SET") and name_level("~{RE}SET") is None
    assert not partial_bar("~{CE}2") and name_level("~{CE}2") == ("select", "low")
    assert not partial_bar("PC6/~{RESET}")

SOIC20 = "Package_SO:SOIC-20W_7.5x12.8mm_P1.27mm"


def _odd(value, name, drv, inverter=False, footprint=SOIC20):
    """_drive with the latch pin (11) named NAME, which isn't a name the
    family uses, on a symbol whose other pins carry their usual names."""
    comps, nets = _drive(value, name, drv, inverter=inverter)
    nets["D0"] = [_m("U1", "2", "D0", "input")]
    nets["Q0"] = [_m("U1", "19", "Q0", "tri_state")]
    return comps, nets, {"U1": footprint}


def test_an_oddly_named_573_enable_is_placed_by_its_package_pin():
    # a 573's LE is pin 11 in every leaded package (TI SCLS148); drawn
    # 'STB' here, it is still the transparent-high enable
    for name in ("STB", "EN", "LATCH"):
        hits, facts = _audit_fp(*_odd("74HC573", name, "~{WR}"))
        assert _kinds(hits) == [("latch_enable_polarity", "error", ["U1"])]
        assert f"named '{name}' on its symbol, by its package pin table" \
            in hits[0]["msg"]
        assert facts["latch_drive_checked"] == 1


def test_the_same_odd_enable_driven_high_true_is_quiet():
    hits, facts = _audit_fp(*_odd("74HC573", "STB", "~{WR}", inverter=True))
    assert hits == [] and facts["latch_drive_checked"] == 1
    # WR drawn plain on a symbol that bars its ~{RD}: asserts high
    hits, facts = _audit_fp(*_odd("74HC573", "STB", "WR"))
    assert hits == [] and facts["latch_drive_checked"] == 1


def test_an_odd_enable_with_no_pin_table_is_not_judged():
    for value, fp in (("74HC573", "Package_DFN_QFN:QFN-20-1EP_4x4mm_P0.5mm"),
                      ("74HC594", SOIC20)):
        hits, facts = _audit_fp(*_odd(value, "STB", "~{WR}", footprint=fp))
        assert hits == []
        nj = [n for n in facts["not_judged"] if "can't be placed" in n]
        assert len(nj) == 1 and "latch_enable_polarity" in nj[0], value
        assert "none of its pin names" in nj[0]


def test_a_latch_pin_on_an_unlisted_logic_part_is_not_judged():
    hits, facts = _audit_fp(*_odd("74HC9999", "STB", "~{WR}"))
    assert hits == []
    assert any(n.startswith("latch_enable_polarity on LATCH") and
               "no row says the part's enable level" in n
               for n in facts["not_judged"]), facts["not_judged"]
    # a port pin's line has no level to compare: nothing to list
    hits, facts = _audit_fp(*_odd("74HC9999", "STB", "GPIO5"))
    assert not [n for n in facts.get("not_judged", [])
                if "no row says" in n]


def test_the_package_table_places_a_259_and_a_4094():
    # 74HC259 ~LE pin 14 (transparent low, TI SCLS134), CD4094B STROBE
    # pin 1 (transparent high, TI SCHS052), both in 16-pin packages
    for value, pin, drv in (("74HC259", "14", "WR"),
                            ("CD4094B", "1", "~{WR}")):
        comps, nets, fps = _odd(value, "X", drv,
                                footprint="Package_DIP:DIP-16_W7.62mm")
        for m in nets["LATCH"]:
            if m["ref"] == "U1":
                m["pin"] = pin
        hits, facts = _audit_fp(comps, nets, fps)
        assert _kinds(hits) == [("latch_enable_polarity", "error", ["U1"])], \
            value

# the enable names the stock KiCad latch symbols use, each driven at the
# wrong level (a fault) and at the right one (its quiet twin)
_STOCK_ENABLES = (
    ("74LS573", "Load", "~{CS}", "ALE"),       # transparent high
    ("74LS375", "E01", "~{CS}", "ALE"),        # 4-bit latch, high
    ("74HC75", "E23", "~{WR}", "STB"),
    ("74HC137", "~{LE}", "ALE", "~{CS}"),      # address latch, low
    ("74LS137", "~{GL}", "STB", "~{WR}"),
    ("74LS256", "~{E}", "STB", "~{WR}"),       # addressable latch, low
    ("CD4543B", "~{LE}", "~{CS}", "ALE"),      # LD: transparent high
    ("CD4543B", "LD", "~{CS}", "ALE"),
    ("CD4511B", "~{EL}", "STB", "~{CS}"),      # LE: transparent low
    ("CD4514B", "EL", "~{CS}", "STB"),         # strobe, high
    ("CD4508B", "ST", "~{WR}", "STB"),
    ("MM74C373", "LE", "~{WR}", "STB"),
    ("CD4056B", "STROBE", "~{CS}", "ALE"),
    ("CD4099B", "WR", "STB", "~{WR}"),         # write disable, low
    ("74LVC1G373", "LE", "~{CS}", "ALE"),
)


def test_a_stock_enable_name_driven_at_the_wrong_level_is_a_fault():
    for value, func, bad, good in _STOCK_ENABLES:
        hits, facts = _audit(*_drive(value, func, bad))
        assert _kinds(hits) == [("latch_enable_polarity", "error",
                                 ["U1"])], (value, func)
        assert facts["latch_drive_checked"] == 1, (value, func)
        assert _audit(*_drive(value, func, good))[0] == [], (value, func)


def test_one_name_asserts_by_part_not_by_name():
    # ~{LE} is transparent low on a 74x137 and high on a 4543
    assert _audit(*_drive("74HC137", "~{LE}", "~{CS}"))[0] == []
    assert _kinds(_audit(*_drive("CD4543B", "~{LE}", "~{CS}"))[0]) == [
        ("latch_enable_polarity", "error", ["U1"])]


def test_a_stock_enable_name_held_where_it_never_updates():
    hits, _ = _audit(*_latch("CD4543B", "LD", "GND"))
    assert _kinds(hits) == [("latch_enable_held", "error", ["U1"])]
    # a 4543 with LD tied high is the usual transparent decoder
    assert _audit(*_latch("CD4543B", "LD", "+3V3"))[0] == []
    assert _audit(*_latch("CD4511B", "~{EL}", "GND"))[0] == []


def test_a_clock_polarity_latch_and_other_decoder_enables_stay_out():
    # a 4042's E0/E1 picks the latching edge, not a fixed level
    hits, facts = _audit(*_drive("CD4042B", "E0", "~{CS}"))
    assert hits == [] and facts["latch_drive_checked"] == 0
    # a 74x137's E1/E2 gate the decoder outputs, not the address latch
    hits, facts = _audit(*_drive("74HC137", "~{E1}", "STB"))
    assert hits == [] and facts["latch_drive_checked"] == 0
    # a 74x175's clock is an edge, and a 74x4075 is an OR gate
    for value in ("74LS175", "74HC4075"):
        hits, facts = _audit(*_drive(value, "E", "~{CS}"))
        assert hits == [] and facts["latch_drive_checked"] == 0, value

# ---------------------------------------------------- drive_level_mismatch

def _cross(tgt, via=None, drv="~{ALERT}", drv_type="open_collector",
           two=False):
    """U1 (a TPS62130 regulator) with its control input TGT on net CTL,
    driven by U2 (a TMP102) pin DRV, and with TWO by U3 (a second one)
    too. VIA puts a gate U4 between: 'buf' a 74LVC1G17 (A 2, Y 4), 'inv'
    a 74HC04 (1A, 1Y), 'nand'/'and'/'or' a 74HC00/08/32 gate 1 (1A, 1B,
    1Y), 'unknown' a 74HC133 13-input NAND; the wide gates by pin number
    only: 'nand3' a 74HC10, 'nor3' a 74HC27, 'nand4' a 74HC20, 'and4' a
    74HC21, 'nor4' a CD4002B, 'nand4c' a CD4012B, 'nand8' a 74HC30. Two
    sources alternate over the inputs."""
    comps = {"U1": "TPS62130", "U2": "TMP102", "U3": "TMP102"}
    nets = _rails(("U1", "1", "+3V3", "VIN"), ("U2", "4", "+3V3", "V+"),
                  ("U3", "4", "+3V3", "V+"))
    a = _m("U2", "3", drv, drv_type)
    b = _m("U3", "3", drv, drv_type)
    pin = _m("U1", "11", tgt, "input")
    if via is None:
        nets["CTL"] = [pin, a] + ([b] if two else [])
        return comps, nets
    part, ins, out = {
        "buf": ("74LVC1G17", [("2", "A")], ("4", "Y")),
        "inv": ("74HC04", [("1", "1A")], ("2", "1Y")),
        "nand": ("74HC00", [("1", "1A"), ("2", "1B")], ("3", "1Y")),
        "and": ("74HC08", [("1", "1A"), ("2", "1B")], ("3", "1Y")),
        "or": ("74HC32", [("1", "1A"), ("2", "1B")], ("3", "1Y")),
        "unknown": ("74HC133", [("1", "A"), ("2", "B")], ("9", "Y")),
        "nand3": ("74HC10", [("1", ""), ("2", ""), ("13", "")], ("12", "")),
        "nor3": ("74HC27", [("3", ""), ("4", ""), ("5", "")], ("6", "")),
        "nand4": ("74HC20", [(p, "") for p in ("1", "2", "4", "5")],
                  ("6", "")),
        "and4": ("74HC21", [(p, "") for p in ("9", "10", "12", "13")],
                 ("8", "")),
        "nor4": ("CD4002B", [(p, "") for p in ("2", "3", "4", "5")],
                 ("1", "")),
        "nand4c": ("CD4012B", [(p, "") for p in ("9", "10", "11", "12")],
                   ("13", "")),
        "nand8": ("74HC30", [(p, "") for p in
                             ("1", "2", "3", "4", "5", "6", "11", "12")],
                  ("8", "")),
    }[via]
    comps["U4"] = part
    nets["+3V3"].append(_m("U4", "14", "VCC", "power_in"))
    nets["CTL"] = [pin, _m("U4", out[0], out[1], "output")]
    srcs = [a, b] if two else [a]
    for i, (pn, fn) in enumerate(ins):
        src = srcs[i % len(srcs)]
        n = f"SRC_{src['ref']}"
        nets.setdefault(n, []).append(_m("U4", pn, fn, "input"))
        if src not in nets[n]:
            nets[n].append(src)
    return comps, nets


def test_an_active_low_alert_into_an_active_high_enable_is_a_fault():
    hits, facts = _audit(*_cross("EN"))
    assert _kinds(hits) == [("drive_level_mismatch", "error", ["U1"])]
    assert "asserts low" in hits[0]["msg"]
    assert facts["drive_levels_checked"] == 1
    # the reverse: an active-high interrupt into an active-low reset
    hits, _ = _audit(*_cross("~{RESET}", drv="INT", drv_type="output"))
    assert hits == []       # INT drawn plain on a symbol with no bars
    comps, nets = _cross("~{RESET}", drv="INT", drv_type="output")
    nets["CTL"].append(_m("U2", "6", "~{CS}", "input"))
    hits, _ = _audit(comps, nets)
    assert _kinds(hits) == [("drive_level_mismatch", "error", ["U1"])]


def test_the_same_alert_through_a_buffer_is_a_fault():
    hits, _ = _audit(*_cross("EN", via="buf"))
    assert _kinds(hits) == [("drive_level_mismatch", "error", ["U1"])]
    assert "U4 (74LVC1G17)" in hits[0]["msg"]


def test_the_same_alert_through_an_inverter_or_into_its_own_level_is_quiet():
    hits, facts = _audit(*_cross("EN", via="inv"))
    assert hits == []
    assert facts["drive_levels_checked"] == 1
    assert _audit(*_cross("~{EN}"))[0] == []
    assert _audit(*_cross("~{RESET}", via="buf"))[0] == []


def test_a_port_pin_or_a_same_kind_pair_is_left_alone():
    assert _audit(*_cross("EN", drv="GPIO4", drv_type="output"))[0] == []
    # a reset output into a reset input is polarity_mismatch's pair
    hits, _ = _audit(*_cross("RESET", drv="~{RESET}", drv_type="output"))
    assert [h["kind"] for h in hits] == ["polarity_mismatch"]


def test_a_gate_the_table_does_not_know_is_not_judged():
    hits, facts = _audit(*_cross("EN", via="unknown"))
    assert hits == []
    nj = facts["not_judged"]
    assert any("drive_level_mismatch on CTL" in x and "74HC133" in x
               for x in nj), nj


def test_wide_gates_are_traced_by_their_package_pins():
    # two power-goods (assert high) into an active-high enable: a NAND or
    # NOR of any width turns them over, an AND passes them all-high
    for via in ("nand3", "nand4", "nand4c", "nand8", "nor3", "nor4"):
        hits, facts = _audit(*_cross("EN", via=via, drv="PG",
                                     drv_type="output", two=True))
        assert _kinds(hits) == [("drive_level_mismatch", "error", ["U1"])], via
        assert not [n for n in facts.get("not_judged", [])
                    if "drive_level_mismatch" in n], via
    assert _audit(*_cross("EN", via="and4", drv="PG", drv_type="output",
                          two=True))[0] == []
    # an input the table names but the netlist leaves open is not_judged
    comps, nets = _cross("EN", via="nand4", drv="PG", drv_type="output")
    nets["SRC_U2"] = [x for x in nets["SRC_U2"] if x["pin"] != "5"]
    hits, facts = _audit(comps, nets)
    assert hits == []
    assert any("input pin 5 isn't connected" in n
               for n in facts["not_judged"]), facts["not_judged"]


def test_a_nand_of_power_goods_into_an_active_high_enable_is_a_fault():
    hits, _ = _audit(*_cross("EN", via="nand", drv="PG", drv_type="output",
                             two=True))
    assert _kinds(hits) == [("drive_level_mismatch", "error", ["U1"])]
    assert "inverted by U4 (74HC00)" in hits[0]["msg"]
    assert _audit(*_cross("EN", via="and", drv="PG", drv_type="output",
                          two=True))[0] == []


def test_fault_flags_through_an_and_where_the_shutdown_needs_an_or():
    # FAULT asserts high (TPS2553-style flag drawn plain): any one fault
    # has to shut the regulator down, so the flags need an OR
    hits, _ = _audit(*_cross("SHDN", via="and", drv="FAULT",
                             drv_type="output", two=True))
    assert _kinds(hits) == [("drive_level_mismatch", "error", ["U1"])]
    assert "only when any of its inputs do, where the input needs all" \
        in hits[0]["msg"]
    assert _audit(*_cross("SHDN", via="or", drv="FAULT", drv_type="output",
                          two=True))[0] == []
    # active-low alerts into an active-low reset: an AND resets on any
    assert _audit(*_cross("~{RESET}", via="and", two=True))[0] == []
    hits, _ = _audit(*_cross("~{RESET}", via="or", two=True))
    assert _kinds(hits) == [("drive_level_mismatch", "error", ["U1"])]


# ---------------------------------------------------------- io domain

def _hc_into_rp2040(hc_rail="+5V", series=None):
    """U1 74HC595 Q output into U2 RP2040 GPIO3, U2's IOVDD on +3V3."""
    comps = {"U1": "74HC595", "U2": "RP2040"}
    nets = _rails(("U1", "16", hc_rail, "VCC"),
                  ("U2", "1", "+3V3", "IOVDD"), ("U2", "2", "+3V3", "IOVDD"))
    q = _m("U1", "15", "QA", "tri_state")
    g = _m("U2", "5", "GPIO3", "bidirectional")
    if series:
        comps["R3"] = series
        nets["QA"] = [q, _m("R3", "1")]
        nets["GP3"] = [_m("R3", "2"), g]
    else:
        nets["QA"] = [q, g]
    return comps, nets


def test_5v_output_into_a_3v3_rp2040_is_an_error():
    hits, facts = _audit(*_hc_into_rp2040())
    assert [(h["kind"], h["severity"], h["refs"]) for h in hits] == [
        ("io_domain_overdrive", "error", ["U1", "U2"])]
    assert "3.80 V" in hits[0]["msg"]
    assert facts["io_domain_pairs_checked"] >= 1


def test_same_rail_is_quiet():
    assert _audit(*_hc_into_rp2040("+3V3"))[0] == []


def test_overdrive_through_a_series_resistor():
    hits, _ = _audit(*_hc_into_rp2040(series="220"))
    assert [h["kind"] for h in hits] == ["io_domain_overdrive"]
    assert "R3" in hits[0]["msg"]


def test_a_divider_sized_resistor_breaks_the_path():
    assert _audit(*_hc_into_rp2040(series="10k"))[0] == []


def _rp2040_into_hc(hc_rail="+5V"):
    comps = {"U1": "RP2040", "U2": "74HC245"}
    nets = _rails(("U1", "1", "+3V3", "IOVDD"), ("U2", "20", hc_rail, "VCC"))
    nets["D0"] = [_m("U1", "5", "GPIO3", "bidirectional"),
                  _m("U2", "2", "A1", "input")]
    return comps, nets


def test_3v3_output_into_a_5v_hc_input_is_a_warning():
    hits, _ = _audit(*_rp2040_into_hc(), io_tolerance=[HC_ROW])
    assert [(h["kind"], h["severity"]) for h in hits] == [
        ("io_domain_underdrive", "warning")]
    assert "3.50 V" in hits[0]["msg"]  # 3.15 * 5 / 4.5
    assert (hits[0]["driver"], hits[0]["receiver"]) == ("U1", "U2")


def test_the_finding_says_who_drives_when_refs_sort_the_other_way():
    # refs come sorted, so only `driver` says which part is driving
    comps, nets = _hc_into_rp2040()
    swap = {"U1": "U9", "U2": "U2"}
    comps = {swap[r]: v for r, v in comps.items()}
    nets = {n: [dict(m, ref=swap.get(m["ref"], m["ref"])) for m in ms]
            for n, ms in nets.items()}
    (h,) = _audit(comps, nets)[0]
    assert h["kind"] == "io_domain_overdrive" and h["refs"] == ["U2", "U9"]
    assert (h["driver"], h["receiver"]) == ("U9", "U2")
    assert _audit(*_rp2040_into_hc("+3V3"), io_tolerance=[HC_ROW])[0] == []


def test_an_unverified_row_is_not_judged():
    row = dict(HC_ROW, verified=False)
    hits, facts = _audit(*_rp2040_into_hc(), io_tolerance=[row])
    assert hits == []
    assert any("io_domain_underdrive" in n for n in facts["not_judged"])


def test_no_row_overdrive_goes_to_not_judged():
    comps = {"U1": "74HC595", "U2": "SENSOR_X"}
    nets = _rails(("U1", "16", "+5V", "VCC"), ("U2", "1", "+3V3", "VDD"))
    nets["QA"] = [_m("U1", "15", "QA", "tri_state"),
                  _m("U2", "3", "DIN", "input")]
    hits, facts = _audit(comps, nets)
    assert hits == []
    assert any("SENSOR_X" in n and "tolerant" in n
               for n in facts["not_judged"])


def test_a_multi_rail_part_is_not_judged():
    comps, nets = _hc_into_rp2040()
    nets["+5V"].append(_m("U2", "3", "VDD_X", "power_in"))
    nets["+3V3"] = [m for m in nets["+3V3"] if m["pin"] != "2"]
    nets["+5V"].append(_m("U2", "2", "IOVDD", "power_in"))
    hits, facts = _audit(comps, nets)
    assert hits == []
    assert [n for n in facts["not_judged"] if "several rails" in n] == [
        "io_domain_overdrive and io_domain_underdrive on U2 (RP2040): I/O "
        "on several rails (3.3 V, 5 V), no group row says which pins each "
        "one feeds (reference/io_groups.yaml), so its I/O isn't judged"]


# --------------------------------------------- per-group I/O rails (io_groups)

def _two_bank(value="STM32L496VG", bank_rail="+1V8", vdd="VDD",
              bank="VDDIO2"):
    """U1's port G pin PG5 (on BANK) and port A pin PA3 (on VDD) each drive
    a U2 74HC245 input, U2 on +3V3: a 3.3 V-only input at VIH 2.31 V."""
    comps = {"U1": value, "U2": "74HC245"}
    nets = _rails(("U1", "11", "+3V3", vdd), ("U2", "20", "+3V3", "VCC"))
    nets.setdefault(bank_rail, []).append(_m("U1", "12", bank, "power_in"))
    nets["LINE_G"] = [_m("U1", "40", "PG5", "bidirectional"),
                      _m("U2", "2", "A1", "input")]
    nets["LINE_A"] = [_m("U1", "41", "PA3", "bidirectional"),
                      _m("U2", "3", "A2", "input")]
    return comps, nets


def test_a_1v8_bank_into_a_3v3_only_input_is_reported():
    hits, facts = _audit(*_two_bank(), io_tolerance=[HC_ROW])
    assert [(h["kind"], h["severity"], h["driver"], h["receiver"])
            for h in hits] == [
        ("io_domain_underdrive", "warning", "U1", "U2")]
    assert hits[0]["nets"] == ["LINE_G"]  # port A sits on VDD, 3.3 V
    assert "at 1.8 V (io_groups.yaml STM32L496" in hits[0]["msg"]
    assert not [n for n in facts.get("not_judged", []) if "several rails" in n]


def test_the_same_bank_on_3v3_is_quiet():
    hits, facts = _audit(*_two_bank(bank_rail="+3V3"),
                         io_tolerance=[HC_ROW])
    assert hits == []
    assert not [n for n in facts.get("not_judged", []) if "several rails" in n]


def test_a_two_bank_part_with_no_group_row_is_not_judged():
    # a bank-numbered VDDIO2 with no row: the main VDD is its first bank
    hits, facts = _audit(*_two_bank("MCU_TWO_BANK"), io_tolerance=[HC_ROW])
    assert hits == []
    assert [n for n in facts["not_judged"] if "several rails" in n] == [
        "io_domain_overdrive and io_domain_underdrive on U1 (MCU_TWO_BANK): "
        "I/O on several rails (1.8 V, 3.3 V), no group row says which pins "
        "each one feeds (reference/io_groups.yaml), so its I/O isn't judged"]
    # banks numbered from 0, each on its own rail: the same
    comps, nets = _two_bank("FPGA_BANKS", vdd="VCCIO0", bank="VCCIO1")
    hits, facts = _audit(comps, nets, io_tolerance=[HC_ROW])
    assert hits == []
    assert any("FPGA_BANKS" in n and "several rails" in n
               for n in facts["not_judged"])
    # all its banks on one rail: judged by it, no line
    comps, nets = _two_bank("FPGA_BANKS", bank_rail="+3V3", vdd="VCCIO0",
                            bank="VCCIO1")
    hits, facts = _audit(comps, nets, io_tolerance=[HC_ROW])
    assert hits == []
    assert not [n for n in facts.get("not_judged", []) if "several rails" in n]


def test_a_single_vddio_off_the_main_rail_is_still_its_io_rail():
    # a part with one unnumbered VDDIO: its I/O swings to it, as before
    hits, _ = _audit(*_two_bank("SENSOR_IO", bank="VDDIO"),
                     io_tolerance=[HC_ROW])
    assert [(h["kind"], sorted(h["nets"])) for h in hits] == [
        ("io_domain_underdrive", ["LINE_A", "LINE_G"])]


def test_every_group_row_cites_its_datasheet():
    doc = yaml.safe_load((REPO / "reference" / "io_groups.yaml")
                         .read_text(encoding="utf-8"))
    assert doc["parts"]
    for row in doc["parts"]:
        assert set(row) <= {"mpn", "match", "unless", "groups", "source",
                            "verified"}, row["mpn"]
        re.compile(row["match"])
        assert row["groups"]
        for g in row["groups"]:
            assert set(g) == {"supply", "pins"}, row["mpn"]
            re.compile(g["supply"])
            re.compile(g["pins"])
        assert isinstance(row["verified"], bool), row["mpn"]
        assert re.search(r"\d{4}-\d\d-\d\d", row["source"]), row["mpn"]


def _i2c(pull_rail="+5V"):
    comps = {"U1": "RP2040", "U2": "TMP102", "R1": "4.7k"}
    nets = _rails(("U1", "1", "+3V3", "IOVDD"), ("U2", "4", "+3V3", "V+"))
    nets[pull_rail].append(_m("R1", "2"))
    nets["SDA"] = [_m("U1", "5", "GPIO4", "bidirectional"),
                   _m("U2", "6", "SDA", "bidirectional"), _m("R1", "1")]
    return comps, nets


def test_i2c_pulled_to_5v_into_a_3v3_part_is_an_error():
    hits, _ = _audit(*_i2c())
    assert [(h["kind"], h["severity"], h["refs"]) for h in hits] == [
        ("io_domain_pull_rail", "error", ["R1", "U1"])]
    assert _audit(*_i2c("+3V3"))[0] == []


# ------------------------------------------------- reference/io_tolerance

def test_every_tolerance_row_cites_its_datasheet():
    doc = yaml.safe_load((REPO / "reference" / "io_tolerance.yaml")
                         .read_text(encoding="utf-8"))
    assert doc["receivers"]
    for row in doc["receivers"]:
        assert set(row) <= {"mpn", "match", "verified", "pins", "pintypes",
                            "vin_max", "vin_max_vdd", "vih", "vih_vdd",
                            "vih_frac", "basis", "source", "cite"}, row["mpn"]
        for k in ("match", "pins", "pintypes"):
            if k in row:
                re.compile(row[k])
        assert isinstance(row["verified"], bool), row["mpn"]
        assert re.search(r"\d", row["source"]), row["source"]
        assert all({"doc", "sha256", "page", "quote", "fields"} <= set(c)
                   for c in row["cite"]), row["mpn"]


def test_the_shipped_table_judges_a_74hc_on_5v():
    comps, nets = _rp2040_into_hc()
    parsed = {"components": {r: {"value": v, "footprint": "",
                                 "libsource": ("", "")}
                             for r, v in comps.items()}, "nets": nets}
    viol, _ = netlist_audit.audit(parsed, {}, None, pin_requirements=[],
                                  pin_states=[], stock_symbols="")
    assert [x["kind"] for x in viol if x["kind"].startswith(KINDS)] == [
        "io_domain_underdrive"]
    comps["U2"] = "74HCT245"
    parsed["components"]["U2"]["value"] = "74HCT245"
    viol, _ = netlist_audit.audit(parsed, {}, None, pin_requirements=[],
                                  pin_states=[], stock_symbols="")
    assert [x for x in viol if x["kind"].startswith(KINDS)] == []


# ------------------------------------------------ golden mutants' twins

MUTANTS = (("reset_polarity_max810", "polarity_mismatch", "U98"),
           ("io_5v_hc_into_3v3", "io_domain_overdrive", "U96"),
           ("io_3v3_into_5v_hc", "io_domain_underdrive", "U95"))


def test_each_golden_mutant_fires_and_its_twin_is_quiet(tmp_path):
    """The manifest's netlist_audit_signal.yaml mutants on usbbuck4: the
    planted netlist is caught, and the same surgery without the fault (or
    the board as it is) is quiet."""
    import importlib
    sys.path.insert(0, str(REPO / "tests" / "golden" / "mutations"))
    base = REPO / "tests" / "golden" / "netlist" / "usbbuck4.net"
    for name, kind, ref in MUTANTS:
        mod = importlib.import_module(name)
        for fault in (True, False):
            p = tmp_path / f"{name}-{fault}.net"
            p.write_text(mod.netlist(fault), encoding="utf-8")
            payload, _ = netlist_audit.run_audit(p, None, None, None)
            hits = [v for v in payload["violations"]
                    if v["kind"].startswith(KINDS)]
            if fault:
                assert [(h["kind"], ref in h["refs"]) for h in hits] == [
                    (kind, True)], name
            else:
                assert hits == [], (name, hits)
    payload, _ = netlist_audit.run_audit(base, None, None, None)
    assert [v for v in payload["violations"]
            if v["kind"].startswith(KINDS)] == []


def _nameless(value, footprint, to):
    """U1 (VALUE, FOOTPRINT) from a library with no pin names: every pin
    is a bare number. Its pin 15 (a 74x166's ~PE) is on LOAD, tied to TO
    or driven by U2's GPIO ('mcu')."""
    comps, nets = _latch(value, "", to, pin_type="")
    for ms in nets.values():
        for m in ms:
            if m["ref"] == "U1":
                m["pinfunction"], m["pintype"] = "", ""
                if m["pin"] == "11":
                    m["pin"] = "15"
    parsed_fp = {"U1": footprint}
    return comps, nets, parsed_fp


def _audit_fp(comps, nets, fps):
    parsed = {"components": {r: {"value": v, "footprint": fps.get(r, ""),
                                 "libsource": ("Custom", v)}
                             for r, v in comps.items()},
              "nets": nets}
    viol, facts = netlist_audit.audit(
        parsed, {}, None, pin_requirements=[], pin_states=[],
        stock_symbols="", io_tolerance=[])
    return [x for x in viol if x["kind"].startswith(KINDS)], facts


SOIC16 = "Package_SO:SOIC-16_3.9x9.9mm_P1.27mm"


def test_a_nameless_166_in_an_unknown_package_is_listed_not_skipped():
    hits, facts = _audit_fp(*_nameless("74HC166", "Custom:MY_PKG", "GND"))
    assert hits == []
    nj = [n for n in facts["not_judged"] if "latch_enable_held" in n]
    assert len(nj) == 1 and "no pin names" in nj[0] and "U1" in nj[0]
    assert facts["latch_enables_checked"] == 0


def test_a_nameless_166_pe_held_in_soic16_is_a_fault_by_pin_table():
    for to in ("GND", "+3V3", "pull+3V3"):
        hits, facts = _audit_fp(*_nameless("74HC166", SOIC16, to))
        assert _kinds(hits) == [("latch_enable_held", "error", ["U1"])], to
        assert "pin table" in hits[0]["msg"]
        assert facts["latch_enables_checked"] == 1
        assert not [n for n in facts.get("not_judged", []) if "no pin names" in n]


def test_a_nameless_166_pe_driven_in_soic16_is_quiet():
    # gp8b-v50 rev_b: a custom 74HC166, ~PE (pin 15) from U6
    hits, facts = _audit_fp(*_nameless("74HC166", SOIC16, "mcu"))
    assert hits == []
    assert facts["latch_enables_checked"] == 1


def test_a_nameless_part_reads_only_its_family_pin():
    # pin 15 of a 595 is QA, not its storage clock: not checked
    hits, facts = _audit_fp(*_nameless("74HC595", "Package_DIP:DIP-16_W7.62mm",
                                       "GND"))
    assert hits == [] and facts["latch_enables_checked"] == 0
    # a 20-pin package for a 16-pin family is not that pinout
    hits, facts = _audit_fp(*_nameless(
        "74HC166", "Package_DFN_QFN:DHVQFN-16-1EP_2.5x3.5mm_P0.5mm", "GND"))
    assert hits == []
    assert any("no pin names" in n for n in facts.get("not_judged", []))


# ------------------------------------------------- series drop (gap 7)

def _leak_row(ipd=50e-6, vih=2.0, verified=True, key="ipd"):
    return {"mpn": "SENSOR_Y", "match": "^SENSOR_Y$", "verified": verified,
            "source": "test datasheet table 6",
            "pins": [{"pin": "^DIN$", key: ipd, "vih": vih,
                      "source": "test datasheet table 6"}]}


def _rp2040_through(ohm, pull=None):
    """U1 RP2040 GPIO3 (3.3 V) through R3 into U2 SENSOR_Y DIN."""
    comps = {"U1": "RP2040", "U2": "SENSOR_Y", "R3": ohm}
    nets = _rails(("U1", "1", "+3V3", "IOVDD"), ("U2", "1", "+3V3", "VDD"))
    nets["GP3"] = [_m("U1", "5", "GPIO3", "bidirectional"), _m("R3", "1")]
    nets["DIN"] = [_m("R3", "2"), _m("U2", "3", "DIN", "input")]
    if pull:
        comps["R4"] = "100k"
        nets["DIN"].append(_m("R4", "1"))
        nets[pull].append(_m("R4", "2"))
    return comps, nets


def test_a_47k_series_resistor_starves_a_50ua_input():
    # GAPS.md gap 7, RATE-27: ipd is the most the pin draws at any level,
    # so at VIH it may still draw 50 uA: 3.3 - 47k x 50 uA = 0.95 V < VIH
    # 2.0; the largest that works is (3.3 - 2.0) / 50 uA = 26k
    hits, _ = _audit(*_rp2040_through("47k"), pin_leakage=[_leak_row()])
    assert _kinds(hits) == [("io_series_drop", "warning", ["U1", "U2"])]
    h = hits[0]
    assert h["pin_v"] == 0.95 and h["vih_v"] == 2.0
    assert h["r_max_ohm"] == 26000
    assert "26 kohm" in h["msg"] and "R3" in h["msg"]


def test_a_tpa3116_sdz_on_a_24v_rail_through_100k_warns():
    # #1561: SDZ from a 3.3 V GPIO through 100k, the amplifier on 24 V.
    # SLOS708G gives IIH 50 uA at VI = 2 V, so a pull-down scaled from
    # the 24 V rail (480k) would pass it; the part may draw 50 uA at VIH
    rows = [r for r in netlist_audit.load_pin_leakage()
            if r["match"].startswith("^TPA3")]
    comps, nets = _rp2040_through("100k")
    comps["U2"] = "TPA3116D2"
    nets["+3V3"] = [m for m in nets["+3V3"] if m["ref"] != "U2"]
    nets["+24V"] = [_m("U2", "1", "PVCC", "power_in")]
    nets["DIN"][-1] = _m("U2", "3", "SDZ", "input")
    hits, _ = _audit(comps, nets, pin_leakage=rows)
    assert _kinds(hits) == [("io_series_drop", "warning", ["U1", "U2"])]
    assert hits[0]["r_max_ohm"] == 26000
    comps["R3"] = "22k"
    assert _audit(comps, nets, pin_leakage=rows)[0] == []


def test_a_leakage_current_never_drives_the_pin_below_ground():
    # a 50 uA leak through 100k: 3.3 - 5.0 would be -1.7 V; the pin is at 0
    hits, _ = _audit(*_rp2040_through("100k"),
                     pin_leakage=[_leak_row(key="leak")])
    assert hits[0]["pin_v"] == 0.0 and hits[0]["r_max_ohm"] == 26000


def test_a_series_resistor_under_the_limit_is_quiet():
    assert _audit(*_rp2040_through("22k"),
                  pin_leakage=[_leak_row()])[0] == []


def test_leakage_counts_when_the_row_has_no_pull_down():
    # 1 uA leakage: 1.3 V of margin allows 1.3 Mohm
    row = _leak_row(ipd=1e-6, key="leak")
    assert _audit(*_rp2040_through("100k"), pin_leakage=[row])[0] == []
    hits, _ = _audit(*_rp2040_through("2.2M"), pin_leakage=[row])
    assert [h["kind"] for h in hits] == ["io_series_drop"]


def test_no_current_row_is_quiet():
    assert _audit(*_rp2040_through("100k"), pin_leakage=[])[0] == []


def test_a_divider_or_pull_on_the_input_is_not_judged():
    for rail in ("GND", "+3V3"):
        hits, facts = _audit(*_rp2040_through("100k", pull=rail),
                             pin_leakage=[_leak_row()])
        assert hits == []
        assert any("io_series_drop" in n and "R4" in n
                   for n in facts["not_judged"])


def test_an_unverified_current_row_is_not_judged():
    hits, facts = _audit(*_rp2040_through("100k"),
                         pin_leakage=[_leak_row(verified=False)])
    assert hits == []
    assert facts.get("unverified_findings", 0) >= 1

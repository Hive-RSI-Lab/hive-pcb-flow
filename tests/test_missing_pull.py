"""netlist_audit rule 52, pull_missing: a line that needs a pull resistor and
has none (lib/missing_pull.py). Each case has the good circuit, which must be
quiet, and the same one without the resistor."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
for p in ("scripts", "scripts/lib", "tests/golden", "tests/golden/mutations"):
    sys.path.insert(0, str(REPO / p))

import netlist_audit  # noqa: E402
import pull_missing  # noqa: E402

KIND = "pull_missing"
TYPES = {"b": "bidirectional", "i": "input", "o": "output",
         "c": "open_collector", "p": "passive"}


def _run(comps, nets):
    """nets {name: "U1.EN:i R1.1"}: a pin's name is its number too, and the
    letter after the colon its type (passive without one)."""
    parsed = {
        "components": {r: {"value": v, "libsource": ("", "")}
                       for r, v in comps.items()},
        "nets": {n: [{"ref": r, "pin": p.partition(":")[0],
                      "pinfunction": p.partition(":")[0],
                      "pintype": TYPES[p.partition(":")[2] or "p"]}
                     for r, p in (x.split(".", 1) for x in pins.split())]
                 for n, pins in nets.items()}}
    viol, facts = netlist_audit.audit(parsed, {}, None, stock_symbols="")[:2]
    return [v for v in viol if v["kind"] == KIND], facts


def _without(nets, ref):
    return {n: " ".join(p for p in v.split() if not p.startswith(ref + "."))
            for n, v in nets.items()}


EN = ({"U1": "ESP32-S3-WROOM-1", "RST1": "SW_Push", "C1": "1uF",
       "R1": "10k"},
      {"/EN": "U1.EN:i RST1.1 C1.1 R1.1", "+3V3": "R1.2 U1.3V3",
       "GND": "RST1.2 C1.2 U1.GND"})
GOOD = ({"U1": "STM32L151", "U2": "LMR38010", "R1": "22k"},
        {"/PG_A": "U1.PC14:b U2.PG:o R1.1", "+3V3": "R1.2 U1.VDD",
         "GND": "U1.VSS U2.GND"})
OE = ({"U1": "LFE5U-25F", "U2": "74LVC245AD", "R1": "1.1k"},
      {"DATA_OE": "U1.PB6A:b U2.CE:i R1.1", "+3V3": "R1.2 U1.VCC U2.VCC",
       "GND": "U1.GND U2.GND"})
SEL = ({"U1": "LFE5U-25F", "U2": "W25Q128JVS", "R1": "10k"},
       {"CONF_CS": "U1.PB15A:b U2.~{CS}:i R1.1", "+3V3": "R1.2 U1.VCC U2.VCC",
        "GND": "U1.GND U2.GND"})
GATE = ({"U1": "STM32H743", "Q5": "AO3401A", "R1": "100k"},
        {"PWR_EN": "U1.PD4:b Q5.G:i R1.1", "+3V3": "R1.2 U1.VDD Q5.S",
         "+3V3_SW": "Q5.D U1.VDDA", "GND": "U1.VSS"})


@pytest.mark.parametrize("circuit,pin,case", [
    (EN, "U1.EN", "module_enable"),
    (GOOD, "U2.PG", "power_good"),
    (OE, "U2.CE", "buffer_enable"),
    (SEL, "U2.~{CS}", "memory_select"),
])
def test_the_pull_is_missed_and_its_twin_is_quiet(circuit, pin, case):
    comps, nets = circuit
    assert _run(comps, nets)[0] == []
    hits, facts = _run(comps, _without(nets, "R1"))
    assert [(h["refs"], h["at"], h["case"], h["severity"]) for h in hits] \
        == [([pin.split(".")[0]], [pin], case, "warning")]
    assert facts["pull_lines_checked"] == 1


@pytest.mark.parametrize("change", [
    {"U1": "ESP32-S3-DevKitC-1"},   # the dev board has the pull-up on it
    {"U1": "STM32F103"},            # no ESP32
])
def test_en_of_another_part_is_quiet(change):
    comps, nets = EN
    assert _run({**comps, **change}, _without(nets, "R1"))[0] == []


@pytest.mark.parametrize("more", [
    "U3.~{RESET}:c",    # a reset supervisor drives it
    "J1.1",             # a connector: the far side may hold it
    "Q1.C",             # an auto-reset transistor
])
def test_en_with_something_else_on_it_is_quiet(more):
    comps, nets = EN
    bare = _without(nets, "R1")
    comps = {**comps, "U3": "TLV803", "J1": "Conn", "Q1": "S8050"}
    assert _run(comps, {**bare, "/EN": bare["/EN"] + " " + more})[0] == []


def test_a_contact_connector_is_not_a_button():
    comps, nets = EN
    bare = _without(nets, "R1")
    assert _run({**comps, "J1": "6-contact debug"},
                {**bare, "/EN": bare["/EN"] + " J1.1"})[0] == []


def test_a_button_to_the_supply_holds_the_line():
    comps, nets = EN
    nets = _without(nets, "R1")
    nets = {**nets, "GND": "C1.2 U1.GND", "+3V3": "RST1.2 U1.3V3"}
    assert _run(comps, nets)[0] == []


def test_a_buffer_enable_with_a_real_driver_is_quiet():
    comps, nets = OE
    nets = {**_without(nets, "R1"), "DATA_OE": "U1.Y:o U2.CE:i"}
    assert _run(comps, nets)[0] == []


def test_an_mcu_port_named_pg_is_not_power_good():
    comps = {"U1": "STM32H743", "U2": "W9825G6KH"}
    nets = {"/A10": "U1.PG0:b U2.A10:i", "+3V3": "U1.VDD U2.VDD",
            "GND": "U1.VSS U2.VSS"}
    assert _run(comps, nets)[0] == []


@pytest.mark.parametrize("fault", [True, False])
def test_the_golden_mutant_and_its_twin(tmp_path, fault):
    f = tmp_path / "x.net"
    f.write_text(pull_missing.netlist(fault))
    viol = netlist_audit.audit(netlist_audit.parse_netlist(f), {}, None,
                               stock_symbols="")[0]
    hits = [v["refs"] for v in viol if v["kind"] == KIND]
    assert hits == ([["U92"]] if fault else [])


def test_port_g_of_an_mcu_is_not_power_good():
    comps = {"U1": "STM32F407ZGT6", "U2": "74HC04"}
    nets = {"LED_EN": "U1.PG1 U2.A:i", "KEY": "U1.PA0 U2.Y:o"}
    assert _run(comps, nets)[0] == []
    # a regulator's PG1 with no pull-up is still found
    nets = {"LED_EN": "U1.PG1 U2.A:i"}
    assert len(_run({**comps, "U1": "TPS65263"}, nets)[0]) == 1


def test_a_bare_gate_names_both_ends():
    comps, nets = GATE
    assert _run(comps, nets)[0] == []
    hits, facts = _run(comps, _without(nets, "R1"))
    assert [(h["refs"], h["at"], h["case"]) for h in hits] \
        == [(["Q5"], ["Q5.G", "U1.PD4"], "gate")]
    assert facts["pull_lines_checked"] == 1


@pytest.mark.parametrize("comp,line", [
    ({"U1": "LM5108"}, "U1.HO:o Q5.G:i"),          # a gate driver
    ({"U1": "BQ76952"}, "U1.FUSE:b Q5.G:i"),       # a pin with one job
    ({"U1": "XC6206P332"}, "U1.VOUT Q5.G:i"),      # a regulator, no FPGA
    ({"J1": "Conn"}, "U1.PD4:b Q5.G:i J1.1"),      # the far side may hold it
    ({"R2": "100"}, "U1.PD4:b Q5.G:i R2.1"),       # any resistor
    ({"Q6": "2N7002"}, "U1.PD4:b Q5.G:i Q6.D"),    # another transistor
])
def test_a_gate_that_something_holds_is_quiet(comp, line):
    comps, nets = GATE
    nets = {**_without(nets, "R1"), "PWR_EN": line}
    assert _run({**comps, **comp}, nets)[0] == []


LOW_SIDE = {"PWR_EN": "U1.GPIO5:b Q5.G:i", "GND": "U1.GND Q5.S",
            "LOAD": "Q5.D J1.1", "+3V3": "U1.VDD J1.2"}
HIGH_SIDE = {"PWR_EN": "U1.GPIO5:b Q5.G:i", "GND": "U1.GND J1.2",
             "LOAD": "Q5.D J1.1", "+3V3": "U1.VDD Q5.S"}


@pytest.mark.parametrize("chip,nets,says", [
    ("RP2040", LOW_SIDE, None),                 # its pull-down holds it off
    ("RP2350A", LOW_SIDE, None),
    ("RP2040", HIGH_SIDE, "GPIO5 low"),         # and turns a P channel on
    ("TCA9554", HIGH_SIDE, None),               # a pull-up does the reverse
    ("PCF8574", HIGH_SIDE, None),
    ("TCA9554", LOW_SIDE, "GPIO5 high"),
    ("PCF8574", LOW_SIDE, "GPIO5 high"),
    ("ICE40UP5K-SG48", LOW_SIDE, "GPIO5 high"),
    ("TCA9534", LOW_SIDE, "floats"),            # no pull inside this one
    ("TCA9535", HIGH_SIDE, "floats"),
    ("STM32H743", LOW_SIDE, "floats"),
])
def test_a_port_pins_own_pull_decides_a_bare_gate(chip, nets, says):
    hits, _ = _run({"U1": chip, "Q5": "FET", "J1": "Conn"}, nets)
    assert [h["case"] for h in hits] == (["gate"] if says else [])
    if says:
        assert says in (hits[0].get("detail") or str(hits[0]))


def test_a_transistors_symbol_beats_its_source():
    # an N channel wired as a reverse-polarity switch: low keeps it off
    comps = {"U1": "RP2040", "Q5": "Q_NMOS_GDS", "J1": "Conn"}
    assert _run(comps, HIGH_SIDE)[0] == []


@pytest.mark.parametrize("change", [
    {"U1": "RP2040"},       # its own pin has a pull
    {"U2": "W9825G6KH"},    # SDRAM waits for a clock
    {"U2": "XccelaOPI PSRAM"},
])
def test_a_select_that_is_not_an_fpgas_or_a_serial_memorys_is_quiet(change):
    comps, nets = SEL
    assert _run({**comps, **change}, _without(nets, "R1"))[0] == []

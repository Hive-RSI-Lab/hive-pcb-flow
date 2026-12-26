"""netlist_audit rule 51, bus_incomplete: a chip on part of a serial bus and
not on the rest (lib/bus_lines.py). Each case has the good circuit, which must
be quiet, and the same one with a pin left off."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
for p in ("scripts", "scripts/lib", "tests/golden", "tests/golden/mutations"):
    sys.path.insert(0, str(REPO / p))

import bus_incomplete  # noqa: E402
import netlist_audit  # noqa: E402

KIND = "bus_incomplete"


def _run(comps, nets, dnp=()):
    """nets {name: "U1.PB6 R1.1"}: a pin's name is its number too."""
    parsed = {
        "components": {r: {"value": v, "libsource": ("", ""), "dnp": r in dnp}
                       for r, v in comps.items()},
        "nets": {n: [{"ref": r, "pin": p, "pinfunction": p,
                      "pintype": "passive"}
                     for r, p in (x.split(".", 1) for x in pins.split())]
                 for n, pins in nets.items()}}
    viol, facts = netlist_audit.audit(parsed, {}, None, stock_symbols="")[:2]
    return [v for v in viol if v["kind"] == KIND], facts


def _off(nets, pin):
    """The same nets with PIN on none of them."""
    out = {n: " ".join(p for p in v.split() if p != pin)
           for n, v in nets.items()}
    return {**out, f"unconnected-({pin})": pin}


I2C = ({"U1": "STM32G0", "U2": "M24C64", "U3": "TMP102", "J1": "Conn",
        "R1": "4.7k", "R2": "4.7k"},
       {"/A_SCL": "U1.PB6 U2.SCL U3.SCL J1.1 R1.1",
        "/A_SDA": "U1.PB7 U2.SDA U3.SDA J1.2 R2.1",
        "+3V3": "R1.2 R2.2 U1.VDD U2.VCC U3.V+",
        "GND": "U1.VSS U2.VSS U3.GND"})
SPI = ({"U1": "STM32G0", "U2": "W25Q16JV", "U3": "ADS1220", "R1": "10k"},
       {"SPI_SCLK": "U1.PA5 U2.CLK U3.SCLK", "SPI_MOSI": "U1.PA7 U2.DI U3.DIN",
        "SPI_MISO": "U1.PA6 U2.DO U3.DOUT", "FLASH_CS": "U1.PA4 U2.~{CS} R1.1",
        "ADC_CS": "U1.PA3 U3.~{CS}", "+3V3": "R1.2 U1.VDD U2.VCC U3.VDD",
        "GND": "U1.VSS U2.GND U3.GND"})


@pytest.mark.parametrize("circuit", [I2C, SPI])
def test_a_whole_bus_is_quiet(circuit):
    hits, facts = _run(*circuit)
    assert hits == [] and facts["serial_bus_lines_checked"] >= 1


@pytest.mark.parametrize("circuit,pin,net,case", [
    (I2C, "U3.SCL", "/A_SCL", "i2c_half"),
    (I2C, "U2.SDA", "/A_SDA", "i2c_half"),
    (I2C, "U1.PB6", "/A_SCL", "i2c_half"),
    (SPI, "U1.PA5", "SPI_SCLK", "spi_no_clock"),
])
def test_a_pin_left_off_names_the_part_and_the_line(circuit, pin, net, case):
    comps, nets = circuit
    hits, _ = _run(comps, _off(nets, pin))
    assert [(h["refs"], h["net"], h["case"], h["severity"]) for h in hits] \
        == [([pin.split(".")[0]], net, case, "warning")]


@pytest.mark.parametrize("pin,role", [("U2.DI", "input"), ("U2.DO", "output")])
def test_a_flash_with_an_open_data_pin(pin, role):
    hits, _ = _run(SPI[0], _off(SPI[1], pin))
    assert [(h["refs"], h["at"], h["case"]) for h in hits] \
        == [(["U2"], [pin], "memory_data_open")]
    assert role in hits[0]["msg"]


def test_a_flash_data_line_with_only_a_pull():
    comps = {"U1": "STM32G0", "U2": "GD25Q16", "R1": "10k"}
    nets = {"SCK": "U1.PA5 U2.SCK", "CS": "U1.PA4 U2.~{CS}",
            "F_MOSI": "U1.PA7 U2.MOSI", "F_MISO": "U1.PA6 U2.MISO R1.1",
            "+3V3": "R1.2 U1.VDD U2.VCC", "GND": "U1.VSS U2.GND"}
    assert _run(comps, nets)[0] == []
    hits, _ = _run(comps, _off(nets, "U1.PA6"))
    assert [(h["refs"], h["case"]) for h in hits] == [(["U2"], "data_one_end")]


def test_an_address_pin_on_scl_does_not_hide_an_open_scl_pin():
    comps, nets = I2C
    nets = dict(nets, **{"/A_SCL": nets["/A_SCL"] + " U3.ADD0"})
    assert _run(comps, nets)[0] == []
    hits, _ = _run(comps, _off(nets, "U3.SCL"))
    assert [(h["refs"], h["at"], h["case"]) for h in hits] \
        == [(["U3"], ["U3.SCL"], "i2c_pin_open")]


def test_a_part_behind_a_series_resistor_is_on_the_bus():
    comps, nets = I2C
    nets = dict(_off(nets, "U3.SCL"), **{"SCL_R": "U3.SCL R3.2"})
    nets["/A_SCL"] += " R3.1"
    del nets["unconnected-(U3.SCL)"]
    assert _run(dict(comps, R3="33"), nets)[0] == []
    assert len(_run(dict(comps, R3="47k"), nets)[0]) == 1


def test_a_part_that_is_not_fitted_is_left_out():
    comps, nets = I2C
    assert _run(comps, _off(nets, "U3.SCL"), dnp=("U3",))[0] == []


def test_the_mutant_and_its_quiet_twin(tmp_path):
    hits = {}
    for fault in (True, False):
        f = tmp_path / f"{fault}.net"
        f.write_text(bus_incomplete.netlist(fault), encoding="utf-8")
        viol = netlist_audit.audit(netlist_audit.parse_netlist(f), {}, None,
                                   stock_symbols="")[0]
        hits[fault] = [v["refs"] for v in viol if v["kind"] == KIND]
    assert hits == {True: [["U93"]], False: []}


ONE_LINE = {
    "a translator per line": (
        {"U3": "SN74LVC1T45", "U4": "SN74LVC1T45"},
        {"SCL": "U1.PB6 U3.A R1.1", "SDA": "U1.PB7 U4.A R2.1",
         "SCL_5V": "U3.B U2.SCL", "SDA_5V": "U4.B U2.SDA"}),
    "an open-drain gate on SCL": (
        {"U3": "74LVC1G07"},
        {"SCL": "U1.PB6 U2.SCL U3.Y R1.1", "SDA": "U1.PB7 U2.SDA R2.1",
         "HOLD": "U1.PA1 U3.A"}),
    "a ferrite in SDA": (
        {"FB1": "600R"},
        {"SCL": "U1.PB6 U2.SCL R1.1", "SDA": "U1.PB7 FB1.1 R2.1",
         "SDA_F": "FB1.2 U2.SDA"}),
    "a buffer on the data lines": (
        {"U3": "74LVC2G125"},
        {"SPI_SCK": "U1.PA5 U2.CLK R1.1", "SPI_MOSI": "U1.PA7 U2.DI U3.A1",
         "SPI_MISO": "U1.PA6 U2.DO U3.Y2 R2.1"}),
}


@pytest.mark.parametrize("name", ONE_LINE)
def test_a_part_with_no_pin_for_the_other_line_is_quiet(name):
    comps, nets = ONE_LINE[name]
    base = {"U1": "STM32F103", "U2": "TMP117", "R1": "4.7k", "R2": "4.7k"}
    assert _run({**base, **comps}, nets)[0] == []


def test_a_two_line_buffer_with_an_open_channel_is_found():
    comps = {"U1": "STM32F103", "U2": "TMP117", "U3": "74LVC2G07"}
    nets = {"SCL": "U1.PB6 U2.SCL U3.1Y", "SDA": "U1.PB7 U2.SDA",
            "unconnected-(U3-2Y)": "U3.2Y"}
    assert [v["refs"] for v in _run(comps, nets)[0]] == [["U3"]]

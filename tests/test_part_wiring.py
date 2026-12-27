"""netlist_audit rules 54-57 and two table rows (#1611): the pads of a push
switch, the reset capacitor, a polarized capacitor's symbol, encoder and Hall
lines, the TPS61040's feedforward capacitor and a charger on USB power."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for d in ("scripts", "scripts/lib", "tests", "tests/golden/mutations"):
    sys.path.insert(0, str(ROOT / d))

import netlist_audit as na  # noqa: E402
import polar_cap_symbol  # noqa: E402
import reset_cap_missing  # noqa: E402
import sensor_line_floating  # noqa: E402
import switch_pairing_unverified  # noqa: E402
import switch_terminal_pairing  # noqa: E402
from test_input_common_mode import netlist  # noqa: E402

XKB = {"value": "TS-1187A-B-A-B", "footprint": "l:SW-SMD_4P-L5.1-W5.1-P3.70"}


def audit(tmp_path, nets, values, kind, **comps):
    """Findings of KIND and the facts. COMPS {ref: fields} are laid over the
    parsed parts (footprint, libsource, ...)."""
    parsed = netlist(tmp_path, nets, {
        **values, **{r: f["value"] for r, f in comps.items() if "value" in f}})
    for ref, fields in comps.items():
        parsed["components"][ref].update(fields)
    viol, facts = na.audit(parsed, {}, None)[:2]
    return [v for v in viol if v["kind"] == kind], facts


def two(ref, a, b):
    return {a: [(ref, "1", "passive", "")], b: [(ref, "2", "passive", "")]}


def join(*maps):
    out = {}
    for m in maps:
        for net, nodes in m.items():
            out.setdefault(net, []).extend(nodes)
    return out


# ------------------------------------------------------------- push switches

def switch(tmp_path, pads, kind="switch_terminal_pairing", **fields):
    nets = {"/BTN": [("U1", "1", "input", "IN")],
            "GND": [("U1", "2", "power_in", "GND")]}
    for pad, net in pads.items():
        nets.setdefault(net or f"unconnected-(SW1-Pad{pad})", []).append(
            ("SW1", pad, "passive", ""))
    return audit(tmp_path, nets, {}, kind, SW1={**XKB, **fields})


def test_a_switch_wired_across_its_joined_pads_is_an_error(tmp_path):
    hits, facts = switch(tmp_path, {"1": "/BTN", "2": "GND",
                                    "3": "/BTN", "4": "GND"})
    assert [(h["severity"], h["refs"], h["case"]) for h in hits] == [
        ("error", ["SW1"], "split")] * 2
    assert facts["push_switches_checked"] == 1


@pytest.mark.parametrize("pads", [
    {"1": "/BTN", "2": "/BTN", "3": "GND", "4": "GND"},
    {"1": "/BTN", "2": None, "3": None, "4": "GND"},
    {"1": None, "2": None, "3": None, "4": None},
])
def test_a_switch_wired_by_its_terminals_is_quiet(tmp_path, pads):
    hits, facts = switch(tmp_path, pads)
    assert not hits and facts["push_switches_checked"] == 1


@pytest.mark.parametrize("pads", [
    {"1": "/BTN", "2": "GND", "3": None, "4": None},   # split across 1 and 2
    {"1": "/BTN", "2": "/BTN", "3": None, "4": None},  # second one open
    {"1": "GND", "2": "GND", "3": "GND", "4": "GND"},
])
def test_a_switch_that_never_switches_is_an_error(tmp_path, pads):
    assert [h["severity"] for h in switch(tmp_path, pads)[0]] == ["error"]


def test_a_switch_with_no_row_warns_once_per_part(tmp_path):
    pads = {"1": "/BTN", "2": "GND", "3": "/BTN", "4": "GND"}
    other = {"value": "PTS645", "footprint": "l:tactile"}
    kind = "switch_pairing_unverified"
    hits, _ = switch(tmp_path, pads, kind, **other)
    assert [(h["severity"], h["refs"]) for h in hits] == [
        ("warning", ["SW1"])]
    assert not switch(tmp_path, pads, **other)[0]
    # the same part on another footprint has other pad numbers
    assert switch(tmp_path, pads, kind, footprint="l:SW_other")[0]


def test_an_encoder_or_slide_switch_is_not_a_push_switch(tmp_path):
    pads = {"1": "/BTN", "2": "GND", "3": "/BTN", "4": "GND"}
    for value in ("EC11 encoder push", "slide switch SMD tactile"):
        hits, facts = switch(tmp_path, pads, "switch_pairing_unverified",
                             value=value)
        assert not hits and facts["push_switches_checked"] == 0


# ----------------------------------------------------------- reset capacitor

def reset(tmp_path, *extra, mcu="STM32G431RBT6", pin="PG10-NRST",
          values=None):
    base = {"/NRST": [("U1", "7", "input", pin),
                      ("J1", "3", "passive", "Pin_3")],
            "GND": [("U1", "8", "power_in", "VSS")],
            "+3V3": [("U1", "1", "power_in", "VDD")],
            **{f"/P{i}": [("U1", str(i), "bidirectional", f"PA{i}")]
               for i in range(20, 27)}}
    return audit(tmp_path, join(base, *extra), {"U1": mcu, **(values or {})},
                 "reset_cap_missing")


def test_a_reset_pin_with_no_capacitor_names_the_connector(tmp_path):
    hits, facts = reset(tmp_path)
    assert [(h["severity"], h["refs"], h["connectors"]) for h in hits] == [
        ("warning", ["U1"], ["J1"])]
    assert facts["reset_pins_checked"] == 1


@pytest.mark.parametrize("value, flagged", [
    ("100nF", False), ("10nF", False), ("1uF", False), ("mystery", False),
    ("100pF", True), ("10uF", True)])
def test_the_capacitor_value(tmp_path, value, flagged):
    hits, _ = reset(tmp_path, two("C1", "/NRST", "GND"),
                    values={"C1": value})
    assert bool(hits) is flagged


def test_a_capacitor_behind_a_small_resistor_counts(tmp_path):
    rc = [two("R1", "/NRST", "/N2"), two("C1", "/N2", "GND")]
    values = {"C1": "100nF", "R1": "100"}
    assert not reset(tmp_path, *rc, values=values)[0]
    assert reset(tmp_path, *rc, values={**values, "R1": "10k"})[0]


def test_a_supervisor_or_another_family_is_quiet(tmp_path):
    drv = {"/NRST": [("U2", "1", "open_collector", "RESET")]}
    assert not reset(tmp_path, drv)[0]
    for mcu in ("RP2040", "MSP430G2553", "ATmega328P", "nRF52840"):
        hits, facts = reset(tmp_path, mcu=mcu)
        assert not hits and facts["reset_pins_checked"] == 0


# ---------------------------------------------------- polarized capacitors

@pytest.mark.parametrize("value, symbol, flagged", [
    ("22uF 16V tantalum", "C", True), ("470uF polymer", "C_Small", True),
    ("TAJB226K016", "C", True), ("22uF tantalum", "C_Polarized", False),
    ("10uF X5R", "C", False), ("22uF bipolar electrolytic", "C", False),
    ("22uF tantalum", "TAJA106K016RNJ", False)])
def test_a_polarized_capacitor_on_a_plain_symbol(tmp_path, value, symbol,
                                                 flagged):
    nets = join(two("C1", "+5V", "GND"),
                {"+5V": [("U1", "1", "power_in", "VDD")],
                 "GND": [("U1", "2", "power_in", "GND")]})
    hits, _ = audit(tmp_path, nets, {}, "polar_cap_symbol",
                    C1={"value": value, "libsource": ("Device", symbol)})
    assert [h["refs"] for h in hits] == ([["C1"]] if flagged else [])


# -------------------------------------------------- encoder and Hall lines

def sensor(tmp_path, *extra, line="/ENC1_A", ptype="bidirectional"):
    base = {line: [("J1", "3", "passive", "Pin_3")],
            "/MCU_IN": [("U1", "7", ptype, "PA0")],
            "GND": [("U1", "8", "power_in", "VSS"),
                    ("J1", "1", "passive", "Pin_1")],
            "+3V3": [("U1", "1", "power_in", "VDD"),
                     ("J1", "2", "passive", "Pin_2")]}
    hits, facts = audit(tmp_path, join(base, two("R1", line, "/MCU_IN"),
                                       *extra),
                        {"U1": "STM32G431RBT6", "R1": "100", "R2": "10k",
                         "D1": "ESD5Z3V3"}, "offboard_input_floating")
    return [h["severity"] for h in hits], facts["sensor_lines_checked"]


def test_an_encoder_line_with_only_an_esd_diode_warns(tmp_path):
    assert sensor(tmp_path) == (["warning"], 1)
    assert sensor(tmp_path, two("D1", "/ENC1_A", "GND")) == (["warning"], 1)


@pytest.mark.parametrize("extra", [
    two("R2", "/ENC1_A", "+3V3"), two("R2", "/MCU_IN", "GND")])
def test_a_pull_on_either_side_of_the_series_resistor_holds(tmp_path, extra):
    assert sensor(tmp_path, extra) == ([], 1)


def test_other_names_and_differential_lines_are_not_judged(tmp_path):
    for line in ("/BENCH", "/SENSE_A", "/ENC1_A+", "/SPENCER"):
        assert sensor(tmp_path, line=line) == ([], 0), line


# ---------------------------------------- the feedforward capacitor, a table

def boost(tmp_path, *extra, chip="TPS61040"):
    base = join({"/FB": [("U1", "3", "input", "FB")],
                 "GND": [("U1", "2", "power_in", "GND")],
                 "+5V": [("U1", "5", "power_in", "VIN")]},
                two("R1", "/VHV", "/FB"), two("R2", "/FB", "GND"))
    hits, _ = audit(tmp_path, join(base, *extra), {
        "U1": chip, "R1": "1M", "R2": "100k", "C1": "10pF"},
        "pin_part_missing")
    return [(h["severity"], h["part"]) for h in hits if h["part"] == "CFF"]


def test_the_tps61040_needs_a_capacitor_across_its_top_resistor(tmp_path):
    assert boost(tmp_path) == [("warning", "CFF")]
    assert boost(tmp_path, two("C1", "/VHV", "/FB")) == []
    # from the feedback pin to ground isn't across the top resistor
    assert boost(tmp_path, two("C1", "/FB", "GND")) == [("warning", "CFF")]
    assert boost(tmp_path, chip="TPS55340") == []


# ------------------------------------------------------- a charger on VBUS

def charger(tmp_path, rprog="2k", *extra):
    nets = join({
        "VBUS": [("J1", "1", "passive", "VBUS"), ("U1", "4", "power_in", "VDD"),
                 ("U2", "1", "power_in", "VIN")],
        "GND": [("J1", "5", "passive", "GND"), ("U1", "2", "power_in", "VSS"),
                ("U2", "2", "power_in", "GND"),
                ("U3", "1", "power_in", "GND")],
        "/PROG": [("U1", "5", "input", "PROG")],
        "/BAT": [("U1", "3", "power_out", "VBAT")],
        "+3V3": [("U2", "3", "power_out", "VOUT"),
                 ("U3", "2", "power_in", "3V3")]},
        two("R1", "/PROG", "GND"), *extra)
    return audit(tmp_path, nets, {
        "J1": "USB_B_Micro", "U1": "MCP73831T-2ACI/OT", "R1": rprog,
        "U2": "AP2112K-3.3", "U3": "ESP32-S3-WROOM-1-N8"}, "vbus_over")[0]


def test_a_charger_adds_its_set_current_to_the_usb_load(tmp_path):
    hits = charger(tmp_path)
    assert [h["severity"] for h in hits] == ["error"]
    assert "charging at 500 mA" in hits[0]["msg"]
    # 10 kohm sets 100 mA, which is still over with a 500 mA radio beside it
    assert "charging at 100 mA" in charger(tmp_path, "10k")[0]["msg"]


def test_a_switched_charge_resistor_is_not_guessed(tmp_path):
    q = {"/PROG": [("Q1", "3", "passive", "D")]}
    assert not charger(tmp_path, "2k", q)


# ----------------------------------------------------------- golden mutants

@pytest.mark.parametrize("mutant, kind, ref", [
    (switch_terminal_pairing, "switch_terminal_pairing", "SW91"),
    (switch_pairing_unverified, "switch_pairing_unverified", "SW91"),
    (polar_cap_symbol, "polar_cap_symbol", "C91"),
    (reset_cap_missing, "reset_cap_missing", "U91"),
    (sensor_line_floating, "offboard_input_floating", "U91")])
def test_the_golden_mutant_and_its_quiet_twin(tmp_path, mutant, kind, ref):
    for fault in (True, False):
        f = tmp_path / "b.net"
        f.write_text(mutant.netlist(fault))
        viol = na.audit(na.parse_netlist(f), {}, None)[0]
        hits = [v for v in viol if v["kind"] == kind and ref in v["refs"]]
        assert bool(hits) is fault

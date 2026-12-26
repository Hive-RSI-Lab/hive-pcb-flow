"""sim_due: a board with analog content has a testbench before it leaves P4
(the P4 `sim_due` gate). A board with a regulator, an amplifier or an
analog input stops at P4 until a kicad/sims/*.cir names each due part; a
purely digital board passes `n/a`."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import gate  # noqa: E402
import sim_due  # noqa: E402
import state as state_mod  # noqa: E402


def _netlist(tmp_path, comps: dict, nets: dict, dnp=()) -> Path:
    """comps {ref: value}; nets {name: [(ref, pin, pinfunction)]}; refs in
    dnp carry KiCad's valueless (property (name "dnp"))."""
    cs = "".join(
        f'(comp (ref "{r}") (value "{v}")'
        + (' (property (name "dnp"))' if r in dnp else "") + ")\n"
        for r, v in comps.items())
    ns = "".join(
        f'(net (code "{i}") (name "{n}") ' + " ".join(
            f'(node (ref "{r}") (pin "{p}") (pinfunction "{f}") '
            '(pintype "passive"))' for r, p, f in members) + ")\n"
        for i, (n, members) in enumerate(nets.items(), 1))
    p = tmp_path / "board.net"
    p.write_text(f"(export (version \"E\")\n(components\n{cs})\n(nets\n{ns}))\n",
                 encoding="utf-8")
    return p


def _digital(tmp_path) -> Path:
    """An MCU, a USB connector, pull-ups and decoupling: nothing analog."""
    comps = {"U1": "STM32G0", "J1": "USB_C", "R1": "10k", "R2": "5.1k",
             "C1": "100nF", "C2": "4.7uF", "D1": "LED"}
    nets = {"+3V3": [("U1", "1", "VDD"), ("R1", "1", ""), ("C1", "1", ""),
                     ("C2", "1", "")],
            "GND": [("U1", "8", "VSS"), ("C1", "2", ""), ("C2", "2", ""),
                    ("J1", "A12", "GND")],
            "/NRST": [("U1", "6", "NRST"), ("R1", "2", "")],
            "/CC1": [("J1", "A5", "CC1"), ("R2", "1", "")],
            "/USB_DP": [("U1", "20", "PA12"), ("J1", "A6", "D+")],
            "/LED": [("U1", "12", "PA5"), ("D1", "1", "A")]}
    return _netlist(tmp_path, comps, nets)


def _analog(tmp_path, dnp=()) -> Path:
    """A buck regulator and an NTC divider into the MCU's ADC pin."""
    comps = {"U1": "STM32G0", "U2": "TPS62160", "L1": "2.2uH",
             "R1": "10k", "TH1": "NTC 10k", "C1": "100nF"}
    nets = {"VIN": [("U2", "1", "VIN")],
            "/SW": [("U2", "3", "SW"), ("L1", "1", "")],
            "+3V3": [("L1", "2", ""), ("U2", "5", "FB"), ("U1", "1", "VDD"),
                     ("R1", "1", "")],
            "/NTC": [("R1", "2", ""), ("TH1", "1", ""), ("C1", "1", ""),
                     ("U1", "10", "PA0/ADC1_IN0")],
            "GND": [("TH1", "2", ""), ("C1", "2", ""), ("U2", "2", "GND"),
                    ("U1", "8", "VSS")]}
    return _netlist(tmp_path, comps, nets, dnp=dnp)


def test_analog_board_with_no_sim_stops_at_p4(tmp_path):
    rep = sim_due.check(_analog(tmp_path))
    assert rep["status"] == "violations"
    classes = {v["due_class"] for v in rep["violations"]}
    assert classes == {"regulator", "analog_input"}
    assert rep["due"]["regulator"] == ["U2"]
    assert "TH1" in rep["due"]["analog_input"]
    assert "U1" in rep["due"]["analog_input"]          # the ADC pin
    assert "NTC(C1,R1)" in rep["due"]["analog_input"]
    ain = next(v for v in rep["violations"] if v["due_class"] == "analog_input")
    assert {"TH1", "R1", "C1", "U1"} <= set(ain["refs"])   # flattened
    assert all(v["check"] == "sim_not_run" and v["severity"] == "error"
               for v in rep["violations"])


def test_the_gate_fails_the_analog_board_and_passes_the_digital_one(tmp_path):
    a = tmp_path / "a"
    d = tmp_path / "d"
    a.mkdir()
    d.mkdir()
    assert gate.main(["--gate", "sim_due", str(_analog(a)), "--no-record"]) == 1
    assert gate.main(["--gate", "sim_due", str(_digital(d)), "--no-record"]) == 0


def test_a_testbench_beside_the_schematic_clears_it(tmp_path):
    net = _analog(tmp_path)
    (tmp_path / "sims").mkdir()
    assert sim_due.check(net)["status"] == "violations"     # an empty folder isn't a bench
    (tmp_path / "sims" / "buck.cir").write_text("* buck\nXU2 VIN SW 0 TPS62160\n.end\n")
    rep = sim_due.check(net)
    assert rep["benches"] == ["buck.cir"]
    # one bench for the regulator does not cover the NTC input
    assert rep["status"] == "violations"
    assert [v["due_class"] for v in rep["violations"]] == ["analog_input"]
    assert "regulator" not in rep["uncovered"]
    assert "no testbench in sims/ names it" in rep["violations"][0]["msg"]
    (tmp_path / "sims" / "ntc.cir").write_text(
        "* NTC front end\n* covers: U1\nRTH1 NTC 0 10k\nR1 VREF NTC 10k\n"
        "C1 NTC 0 100n\n.end\n")
    rep = sim_due.check(net)
    assert rep["status"] == "pass", rep["violations"]
    assert rep["due"]                                  # still named, just met
    assert rep["uncovered"] == {}


def test_a_bench_names_parts_as_whole_words(tmp_path):
    """U2 is not named by U21, AU2 or a model called TPS_U2X; RTH1 (a
    thermistor written as a SPICE resistor) names TH1."""
    net = _analog(tmp_path)
    (tmp_path / "sims").mkdir()
    (tmp_path / "sims" / "x.cir").write_text("* U21 AU2 TPS_U2X\nRTH1 a 0 10k\n.end\n")
    rep = sim_due.check(net)
    assert "U2" in rep["uncovered"]["regulator"]
    assert "TH1" not in rep["uncovered"]["analog_input"]


def test_sims_flag_points_elsewhere(tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    (other / "all.cir").write_text("* covers: U1 U2 TH1 R1 C1\n.end\n")
    assert sim_due.check(_analog(tmp_path), sims=other)["status"] == "pass"


def test_purely_digital_board_is_not_flagged(tmp_path):
    rep = sim_due.check(_digital(tmp_path))
    assert rep["status"] == "pass"
    assert rep["due"] == {}
    assert rep["status_note"].startswith("n/a")


def test_adc_capable_pins_used_as_gpio_are_not_analog(tmp_path):
    """The patterns that flagged parts on the pinned digits-v1 and minuet-v3
    boards: a Pico whose ADC pins are unconnected, an ESP32's GPIO/ADC pins
    driving an LED and reading a button, a VREF pin on the 3V3 rail, a
    pull-up on a SENSE-named net and a decoupling C on an ADC reference.
    None of it is analog: the board passes n/a."""
    comps = {"A1": "RaspberryPi_Pico", "U1": "ESP32-C3", "U2": "PCM-ADC",
             "R1": "330", "D1": "LED", "R2": "10k", "SW1": "Button",
             "C1": "100nF", "C2": "1uF"}
    nets = {"+3V3": [("U1", "1", "3V3"), ("R2", "1", ""), ("C1", "1", ""),
                     ("A1", "35", "ADC_VREF")],
            "GND": [("U1", "2", "GND"), ("C1", "2", ""), ("C2", "2", ""),
                    ("SW1", "2", "")],
            "unconnected-(A1-GPIO26_ADC0-Pad31)": [("A1", "31", "GPIO26_ADC0")],
            "unconnected-(A1-GPIO27_ADC1-Pad32)": [("A1", "32", "GPIO27_ADC1")],
            "/GPIO0": [("U1", "5", "GPIO0/ADC1_CH0"), ("R1", "1", "")],
            "/LED_K": [("R1", "2", ""), ("D1", "1", "K")],
            "/BTN_SENSE": [("U1", "6", "GPIO1/ADC1_CH1"), ("R2", "2", ""),
                           ("SW1", "1", "")],
            "/ADC_REFP": [("U2", "3", "REFP"), ("C2", "1", "")]}
    rep = sim_due.check(_netlist(tmp_path, comps, nets))
    assert rep["due"] == {}
    assert rep["status_note"].startswith("n/a")


def test_a_gpio_adc_pin_with_a_divider_is_analog(tmp_path):
    """The same ESP32 pin reading a battery divider is an analog input."""
    comps = {"U1": "ESP32-C3", "R1": "100k", "R2": "47k"}
    nets = {"VBAT": [("R1", "1", "")],
            "/VB_DIV": [("R1", "2", ""), ("R2", "1", ""),
                        ("U1", "5", "GPIO0/ADC1_CH0")],
            "GND": [("R2", "2", ""), ("U1", "2", "GND")]}
    rep = sim_due.check(_netlist(tmp_path, comps, nets))
    assert rep["due"] == {"analog_input": ["U1"]}


def test_a_series_coupling_cap_on_an_adc_net_is_a_front_end(tmp_path):
    """An audio ADC's AC-coupled input (the pinned core board's line-in)."""
    comps = {"U1": "ES7243E", "C1": "4.7uF", "J1": "Jack"}
    nets = {"/LINE_L": [("J1", "2", ""), ("C1", "1", "")],
            "/ADC_LP": [("C1", "2", ""), ("U1", "4", "AINLP")]}
    assert sim_due.check(_netlist(tmp_path, comps, nets))["due"] == {
        "analog_input": ["ADC_LP(C1)"]}


def test_dnp_parts_owe_nothing(tmp_path):
    rep = sim_due.check(_analog(tmp_path, dnp=("U2", "TH1", "R1", "C1")))
    assert "regulator" not in rep["due"]
    # the MCU's GPIO/ADC pin has no fitted front end left: nothing is due
    assert rep["due"] == {}
    rep = sim_due.check(_analog(tmp_path, dnp=("U2", "C1")))
    # the divider is still fitted: the thermistor and the ADC pin are due
    assert set(rep["due"]) == {"analog_input"}
    assert set(rep["due"]["analog_input"]) == {"NTC(R1)", "TH1", "U1"}


def test_passives_are_never_a_regulator_or_amplifier(tmp_path):
    """A connector or inductor with IN/OUT/SW-named pins is not a part to
    simulate: only an IC's pins say regulator or amplifier."""
    net = _netlist(tmp_path, {"J1": "Conn", "SW1": "Button", "L1": "1uH"},
                   {"/A": [("J1", "1", "VIN"), ("SW1", "1", "SW")],
                    "/B": [("J1", "2", "VOUT"), ("L1", "1", "IN+")],
                    "/C": [("L1", "2", "IN-")]})
    assert sim_due.check(net)["due"] == {}


def test_op_amp_is_an_amplifier(tmp_path):
    net = _netlist(tmp_path, {"U1": "OPA333"},
                   {"/INP": [("U1", "3", "+")], "/INN": [("U1", "4", "-")],
                    "/O": [("U1", "1", "~")]})
    assert sim_due.check(net)["due"] == {"amplifier": ["U1"]}


def test_cli_writes_the_report(tmp_path):
    out = tmp_path / "r.json"
    assert sim_due.main([str(_digital(tmp_path)), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["script"] == "sim_due"
    assert sim_due.main([str(tmp_path / "missing.net")]) == 2


def test_the_owed_set_has_sim_due_without_testbenches(tmp_path):
    """The board owes sim_due at P4 (right after erc) with or without
    kicad/sims (one bench must not clear every due part); with testbenches
    it owes the P8 sim gate as well."""
    ws = tmp_path / "ws"
    (ws / "kicad").mkdir(parents=True)
    order = state_mod.applicable_gate_order(ws, "board", {})
    gates = [g for _, g in order]
    assert gates[gates.index("erc") + 1] == "sim_due"
    assert ("P4", "sim_due") in order and "sim" not in gates
    (ws / "kicad" / "sims").mkdir()
    gates = [g for _, g in state_mod.applicable_gate_order(ws, "board", {})]
    assert "sim" in gates and gates[gates.index("erc") + 1] == "sim_due"


def test_late_gate_keeps_an_old_attestation_valid():
    """An attestation made before sim_due existed still verifies while
    state.json has no sim_due result (releaselib.LATE_GATES)."""
    import releaselib
    assert "sim_due" in releaselib.LATE_GATES
    assert "sim_due" in releaselib.NA_ALLOWED_GATES


def test_full_run_answers_every_p4_sim_warning_before_p5():
    """D6 usbc_ldo reached P5 with a sim warning (3.198 V vs a 3.2 V floor)
    waived in prose while its bench bound still said 3.2 V. The gate fails
    on errors only, so the recipe is what makes a warning get an answer."""
    p4 = next(b for b in (REPO / "reference" / "recipes" / "full-run.md")
              .read_text(encoding="utf-8").split("\n- **")
              if b.startswith("P4 Schematic"))
    p4 = " ".join(p4.split())
    assert "`sim-analyst`'s GATE line" in p4
    assert "with a reason AND its bench bound + requirement aligned" in p4
    assert "no open sim warning reaches P5" in p4


# ------------------------------------------------------- bench_value_drift

def _two_part(tmp_path, r="3.3", c="10uF 25V", dnp=()) -> Path:
    return _netlist(tmp_path, {"R76": r, "C73": c},
                    {"/A": [("R76", "1", ""), ("C73", "1", "")],
                     "GND": [("R76", "2", ""), ("C73", "2", "")]}, dnp=dnp)


def _bench(tmp_path, body: str, sidecar=None, name="snub") -> None:
    (tmp_path / "sims").mkdir(exist_ok=True)
    (tmp_path / "sims" / f"{name}.cir").write_text(
        f"* snubber\n{body}\n.end\n", encoding="utf-8")
    if sidecar is not None:
        (tmp_path / "sims" / f"{name}.bounds.json").write_text(
            json.dumps(sidecar), encoding="utf-8")


def _drift(net) -> list[dict]:
    return [v for v in sim_due.check(net)["violations"]
            if v["check"] == "bench_value_drift"]


def test_a_bench_that_agrees_is_silent(tmp_path):
    _bench(tmp_path, "R76 a 0 3.3\nC73 a 0 10u")
    assert _drift(_two_part(tmp_path)) == []


def test_a_changed_schematic_value_names_both_values(tmp_path):
    """The board this came from: the snubber went from 1.0 to 3.3 ohm and
    the bench kept 1.0."""
    _bench(tmp_path, "RR76 a 0 1.0\nCC73 a 0 10u")
    (v,) = _drift(_two_part(tmp_path))
    assert v["severity"] == "warning" and v["refs"] == ["R76"]
    assert (v["bench_value"], v["schematic_value"]) == (1.0, 3.3)
    assert "snub.cir" in v["msg"] and "1 ohm" in v["msg"] and "3.3" in v["msg"]


def test_drift_never_fails_the_gate(tmp_path):
    _bench(tmp_path, "R76 a 0 1.0")
    rep = sim_due.check(_two_part(tmp_path))
    assert rep["counts"].get("error", 0) == 0 and rep["violations"]
    spec = gate.load_gates(REPO / "reference" / "gates.yaml")["sim_due"]
    assert "warning" not in spec["fail_severities"]


@pytest.mark.parametrize("sch", ["3k3", "3.3k", "3300"])
@pytest.mark.parametrize("deck", ["3k3", "3.3k", "3300", "{r}", "R=3.3K"])
def test_value_spellings_compare_equal(tmp_path, sch, deck):
    _bench(tmp_path, f".param r=3.3k\nR76 a 0 {deck}")
    assert _drift(_two_part(tmp_path, r=sch)) == []


def test_a_spice_m_is_milli(tmp_path):
    """`1M` in a deck is a milliohm: the classic slip is a finding."""
    _bench(tmp_path, "R76 a 0 1M")
    (v,) = _drift(_two_part(tmp_path, r="1M"))
    assert v["bench_value"] == 1e-3


def test_a_marked_value_is_silent_and_needs_a_reason(tmp_path):
    _bench(tmp_path, "R76 a 0 1.0 ; not schematic: the rejected value")
    assert _drift(_two_part(tmp_path)) == []
    _bench(tmp_path, ".param r76=1.0 ; not schematic: worst case\n"
                     "R76 a 0 {r76}")
    assert _drift(_two_part(tmp_path)) == []
    _bench(tmp_path, "R76 a 0 1.0 ; not schematic:")
    assert len(_drift(_two_part(tmp_path))) == 1


def test_a_derated_capacitor_is_silent_only_downwards(tmp_path):
    side = {"bounds": [], "tolerance": {"tolerances": {
        "C73": {"tol": "X7R", "vdc": 12}}}}
    _bench(tmp_path, "C73 a 0 6u", side)
    assert _drift(_two_part(tmp_path)) == []
    _bench(tmp_path, "C73 a 0 22u", side)        # bias never adds
    assert len(_drift(_two_part(tmp_path))) == 1


def test_undeclared_low_capacitors_are_one_finding_a_bench(tmp_path):
    net = _netlist(tmp_path, {"C1": "10u", "C2": "22u", "C3": "10u"},
                   {"/A": [("C1", "1", ""), ("C2", "1", ""), ("C3", "1", "")]})
    _bench(tmp_path, "C1 a 0 6u\nC2 a 0 14u\nC3 a 0 10n")
    vs = _drift(net)
    assert sorted(v["refs"] for v in vs) == [["C1", "C2"], ["C3"]]
    assert "vdc" in next(v for v in vs if len(v["refs"]) == 2)["msg"]


def test_a_param_and_its_element_are_one_finding(tmp_path):
    _bench(tmp_path, ".param r76=1.0\nR76 a 0 {r76}")
    assert len(_drift(_two_part(tmp_path))) == 1
    _bench(tmp_path, ".param rsn=1.0\nR76 a 0 {rsn}")   # read through it
    assert len(_drift(_two_part(tmp_path))) == 1


@pytest.mark.parametrize("body", [
    ".subckt amp a b\nR76 a b 1k\n.ends\nX1 a 0 amp",      # a macromodel's
    "* covers: C73\nR76 a 0 1k\nC73 a 0 10u",              # a local name
    "RC73 a 0 5m",                                         # C73's ESR
    "R76 a 0 {2*rx}",                                      # not a number
    "R76x a 0 1k",                                         # another name
    "* R76 a 0 1k"])
def test_a_name_that_is_not_the_boards_part_is_silent(tmp_path, body):
    _bench(tmp_path, body)
    assert _drift(_two_part(tmp_path)) == []


def test_the_prefixed_name_is_the_boards_whatever_covers_says(tmp_path):
    _bench(tmp_path, "* covers: C73\nRR76 a 0 1k\nC73 a 0 10u")
    assert len(_drift(_two_part(tmp_path))) == 1


def test_unfitted_and_unreadable_parts_are_left_alone(tmp_path):
    _bench(tmp_path, "R76 a 0 1k")
    assert _drift(_two_part(tmp_path, dnp=("R76",))) == []
    assert _drift(_two_part(tmp_path, r="NTC 10k")) == []
    assert _drift(_two_part(tmp_path, r="TBD")) == []


def test_a_zero_ohm_link_may_be_milliohms(tmp_path):
    _bench(tmp_path, "R76 a 0 1m")
    assert _drift(_two_part(tmp_path, r="0 ohm")) == []
    _bench(tmp_path, "R76 a 0 10")
    assert len(_drift(_two_part(tmp_path, r="0 ohm"))) == 1


# ------------------------------------------------------------- load wiring

SINK_BENCH = ("sink loop\n* covers: U1 Q1 R5\n"
              "XU1 vset sense drv opamp\nR4 drv gate 100\n"
              "M1 n_led_k gate sense 0 nm\nR5 sense 0 0.1\n{load}\n"
              ".tran 1u 1m\n.end\n")


def _sink(tmp_path, *, connector=True, value="0.1", extra=None) -> Path:
    """U1 holds Q1's current through R5; the LED hangs on Q1's drain, on J1
    or on the board."""
    comps = {"U1": "OPA2171", "Q1": "IRLZ44", "R4": "100", "R5": value,
             "D1": "LED", "J1": "LED"}
    end = ("J1", "2", "") if connector else ("D1", "1", "K")
    nets = {"+3V3": [("U1", "8", "V+")],
            "+36V": [("J1", "1", ""), ("D1", "2", "A")],
            "/VSET": [("U1", "3", "+")],
            "/DRV": [("U1", "1", "OUT"), ("R4", "1", "")],
            "/GATE": [("R4", "2", ""), ("Q1", "1", "G")],
            "/SENSE": [("Q1", "3", "S"), ("R5", "1", ""), ("U1", "2", "-")],
            "/LED_K": [("Q1", "2", "D"), end],
            "GND": [("U1", "4", "V-"), ("R5", "2", "")]}
    for net, members in (extra or {}).items():
        nets.setdefault(net, []).extend(members)
        comps.update({r: "0" for r, _, _ in members if r not in comps})
    return _netlist(tmp_path, comps, nets)


def _wiring(tmp_path, net: Path, *decks: str) -> list[dict]:
    sims = tmp_path / "sims"
    sims.mkdir(exist_ok=True)
    for i, deck in enumerate(decks):
        (sims / f"b{i}.cir").write_text(deck, encoding="utf-8")
    rep = sim_due.check(net, sims)
    return [v for v in rep["violations"] if v["check"] == sim_due.WIRING]


def test_a_sink_with_its_load_on_a_connector_needs_the_wiring(tmp_path):
    got = _wiring(tmp_path, _sink(tmp_path),
                  SINK_BENCH.format(load="VL p36 n_led_k 3"))
    assert len(got) == 1
    v = got[0]
    assert v["severity"] == "warning" and v["net"] == "/LED_K"
    assert v["refs"] == ["J1", "Q1", "U1"]
    assert "/LED_K" in v["msg"] and "b0.cir" in v["msg"]


@pytest.mark.parametrize("load", [
    "L1 p36 n_led_k 1u",                                  # on the net
    "LW p36 led_k {lwire}",                               # bare name, a corner
    "VM n_led_k a 0\nRW a b 50m\nLW b p36 1u",            # past a meter
])
def test_an_inductor_on_the_net_is_the_wiring(tmp_path, load):
    assert not _wiring(tmp_path, _sink(tmp_path),
                       SINK_BENCH.format(load=load))


@pytest.mark.parametrize("load", [
    "L1 p36 n_led_k 10n",                                 # the board's own
    "VL p36 n_led_k 3\nL1 vin sw 10u",                    # another net's coil
    "VL p36 n_led_k 3\nL1 sense 0 1u",                    # the wrong side
    "VL p36 n_led_k 3\nLbrk n_led_k x 1meg",             # opens the loop
    "VL p36 n_led_k 3\n* L1 p36 n_led_k 1u",              # commented out
])
def test_another_inductor_is_not_the_wiring(tmp_path, load):
    assert len(_wiring(tmp_path, _sink(tmp_path),
                       SINK_BENCH.format(load=load))) == 1


def test_a_deck_that_names_no_net_counts_any_inductor(tmp_path):
    deck = SINK_BENCH.replace("n_led_k", "drain")
    net = _sink(tmp_path)
    assert not _wiring(tmp_path, net, deck.format(load="L1 p36 drain 1u"))
    assert len(_wiring(tmp_path, net,
                       deck.format(load="VL p36 drain 3"))) == 1


@pytest.mark.parametrize("coil, warnings", [
    ("Lh la drn {lh}", 0), ("Rh la drn 1m\nLsrc s0 src 10n", 1)])
def test_a_channel_in_a_subckt_is_read(tmp_path, coil, warnings):
    deck = ("two channels\n* covers: U1 Q1\n"
            ".subckt ch vin src drn params: lh=300n\n"
            f"M1 drn vin src 0 nm\n{coil}\n.ends\n"
            "X1 v s d ch lh=1u\n.end\n")
    assert len(_wiring(tmp_path, _sink(tmp_path), deck)) == warnings


def test_one_bench_with_the_wiring_is_enough(tmp_path):
    assert not _wiring(tmp_path, _sink(tmp_path),
                       SINK_BENCH.format(load="VL p36 n_led_k 3"),
                       SINK_BENCH.format(load="L1 p36 n_led_k 1u"))


def test_a_reason_in_the_header_silences_it_and_a_bare_one_does_not(tmp_path):
    deck = SINK_BENCH.format(load="VL p36 n_led_k 3")
    head = "* covers: U1 Q1 R5\n"
    net = _sink(tmp_path)
    assert not _wiring(tmp_path, net, deck.replace(
        head, head + "* load wiring: not needed: the LED plugs in directly\n"))
    assert len(_wiring(tmp_path, net, deck.replace(
        head, head + "* load wiring: not needed\n"))) == 1


def test_a_load_on_the_board_is_silent(tmp_path):
    assert not _wiring(tmp_path, _sink(tmp_path, connector=False),
                       SINK_BENCH.format(load="VL p36 n_led_k 3"))


def test_a_loop_no_bench_covers_is_left_to_the_due_check(tmp_path):
    deck = SINK_BENCH.format(load="VL p36 n_led_k 3")
    assert not _wiring(tmp_path, _sink(tmp_path),
                       deck.replace("covers: U1 Q1 R5", "covers: R7"))


def test_a_comparator_driving_a_switch_is_no_loop(tmp_path):
    """The sense resistor goes to ground alone: nothing comes back."""
    net = _sink(tmp_path)
    net.write_text(net.read_text(encoding="utf-8").replace(
        '(node (ref "U1") (pin "2") (pinfunction "-") (pintype "passive"))',
        ""), encoding="utf-8")
    net.write_text(net.read_text(encoding="utf-8").replace(
        '(net (code "3") (name "/VSET") ',
        '(net (code "3") (name "/VSET") (node (ref "U1") (pin "2") '
        '(pinfunction "-") (pintype "passive")) '), encoding="utf-8")
    assert not _wiring(tmp_path, net,
                       SINK_BENCH.format(load="VL p36 n_led_k 3"))


@pytest.mark.parametrize("held, nets", [
    (False, ["/AMP_O"]),        # the load is the only feedback
    (True, []),                 # R2 holds the output's voltage on the board
])
def test_an_op_amp_is_a_loop_when_its_load_is_the_feedback(
        tmp_path, held, nets):
    comps = {"U2": "OPA192", "R1": "1", "R2": "10k", "J2": "COIL"}
    board = {"/IN": [("U2", "3", "+")],
             "/SNS": [("U2", "2", "-"), ("R1", "1", ""), ("J2", "2", "")],
             "/AMP_O": [("U2", "6", "OUT"), ("J2", "1", "")],
             "GND": [("R1", "2", "")]}
    if held:
        board["/SNS"].append(("R2", "1", ""))
        board["/AMP_O"].append(("R2", "2", ""))
    got = _wiring(tmp_path, _netlist(tmp_path, comps, board),
                  "drive\n* covers: U2\nXU2 in sns n_amp_o op\n.end\n")
    assert [v["net"] for v in got] == nets


def test_the_wiring_warning_never_fails_the_gate(tmp_path):
    sims = tmp_path / "sims"
    sims.mkdir()
    (sims / "b.cir").write_text(
        SINK_BENCH.format(load="VL p36 n_led_k 3"), encoding="utf-8")
    rep = sim_due.check(_sink(tmp_path), sims)
    assert {v["severity"] for v in rep["violations"]
            if v["check"] == sim_due.WIRING} == {"warning"}

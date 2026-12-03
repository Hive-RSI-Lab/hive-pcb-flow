"""sim_due: a board with analog content has a testbench before it leaves P4
(the P4 `sim_due` gate). A board with a regulator, an amplifier or an
analog input and no kicad/sims/*.cir stops at P4; a purely digital board
passes `n/a`."""
from __future__ import annotations

import json
import sys
from pathlib import Path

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
    (tmp_path / "sims" / "buck.cir").write_text("* buck\n.end\n")
    rep = sim_due.check(net)
    assert rep["status"] == "pass"
    assert rep["benches"] == ["buck.cir"]
    assert rep["due"]                                  # still named, just met


def test_sims_flag_points_elsewhere(tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    (other / "ntc.cir").write_text("* ntc\n.end\n")
    assert sim_due.check(_analog(tmp_path), sims=other)["status"] == "pass"


def test_purely_digital_board_is_not_flagged(tmp_path):
    rep = sim_due.check(_digital(tmp_path))
    assert rep["status"] == "pass"
    assert rep["due"] == {}
    assert rep["status_note"].startswith("n/a")


def test_dnp_parts_owe_nothing(tmp_path):
    rep = sim_due.check(_analog(tmp_path, dnp=("U2", "TH1", "R1", "C1")))
    assert "regulator" not in rep["due"]
    # the MCU's ADC pin is still an analog input
    assert rep["due"]["analog_input"] == ["U1"]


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
    """No kicad/sims: the board owes sim_due at P4 (right after erc); with
    testbenches it owes the P8 sim gate instead."""
    ws = tmp_path / "ws"
    (ws / "kicad").mkdir(parents=True)
    order = state_mod.applicable_gate_order(ws, "board", {})
    gates = [g for _, g in order]
    assert gates[gates.index("erc") + 1] == "sim_due"
    assert ("P4", "sim_due") in order and "sim" not in gates
    (ws / "kicad" / "sims").mkdir()
    gates = [g for _, g in state_mod.applicable_gate_order(ws, "board", {})]
    assert "sim" in gates and "sim_due" not in gates


def test_late_gate_keeps_an_old_attestation_valid():
    """An attestation made before sim_due existed still verifies while
    state.json has no sim_due result (releaselib.LATE_GATES)."""
    import releaselib
    assert "sim_due" in releaselib.LATE_GATES
    assert "sim_due" in releaselib.NA_ALLOWED_GATES

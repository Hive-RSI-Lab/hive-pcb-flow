"""sim_board.py's drive and signal limits (#1642): lib/drive_limits.py and
lib/signal_limits.py.

Four planted faults, each with a quiet twin that differs in one part or one
supply, and with the case the check must leave unjudged and say so:
gate_driver_vgs_over, crystal_load_mismatch, opamp_headroom and
analog_switch_outside_rails. None of these needs ngspice, so the engine is
stubbed out.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import drive_limits  # noqa: E402
import sim_board  # noqa: E402

KINDS = ("gate_driver_vgs_over", "crystal_load_mismatch", "opamp_headroom",
         "analog_switch_outside_rails")


def write_net(path: Path, board) -> Path:
    """BOARD rows are (ref, value, {pin: (net, pin function)}[, fields])."""
    comps, nets = [], {}
    for ref, value, pins, *rest in board:
        fields = "".join(f'(property (name "{k}") (value "{v}"))'
                         for k, v in (rest[0] if rest else {}).items())
        comps.append(f'(comp (ref "{ref}") (value "{value}") '
                     f'(footprint "X_0603_1608Metric") {fields})')
        for pin, (net, fn) in pins.items():
            nets.setdefault(net, []).append(
                f'(node (ref "{ref}") (pin "{pin}") (pinfunction "{fn}") '
                f'(pintype "{"output" if fn == "~" else "passive"}"))')
    body = "\n".join(f'(net (code "{i}") (name "{n}") {" ".join(nd)})'
                     for i, (n, nd) in enumerate(sorted(nets.items()), 1))
    path.write_text(f'(export (version "E") (components {" ".join(comps)}) '
                    f'(nets {body}))\n', encoding="utf-8")
    return path


@pytest.fixture
def run(tmp_path, monkeypatch):
    def no_vectors(decks, dll, timeout):
        raise sim_board.checklib.CheckError(
            "engine: circuit 0: NgSpiceCommandError: Error: There are no "
            "vectors currently active.")
    monkeypatch.setattr(sim_board.env, "find_ngspice_dll",
                        lambda: tmp_path / "libngspice.so")
    monkeypatch.setattr(sim_board, "run_engine", no_vectors)

    def go(board, parts=(), cons=None):
        net, out = tmp_path / "b.net", tmp_path / "r.json"
        write_net(net, board)
        pdir = tmp_path / "parts"
        pdir.mkdir(exist_ok=True)
        (pdir / "parts.json").write_text(json.dumps({"parts": list(parts)}),
                                         encoding="utf-8")
        cfile = tmp_path / "constraints.json"
        cfile.write_text(json.dumps(cons or {}), encoding="utf-8")
        rc = sim_board.main(["--net", str(net), "--parts", str(pdir),
                             "--constraints", str(cfile), "--out", str(out)])
        rep = json.loads(out.read_text(encoding="utf-8"))
        assert rc in (0, 1), rep
        rep["mine"] = [v for v in rep["violations"] if v["kind"] in KINDS]
        return rep
    return go


def two(ref, value, a, b, **fields):
    return (ref, value, {"1": (a, ""), "2": (b, "")}, fields)


def whys(rep, what):
    return {u["ref"]: u["why"] for u in rep.get("known_unknowns", [])
            if u["what"] == what}


def said(rep, text):
    return [s for s in rep.get("not_judged", []) if text in s]


# ------------------------------------------------------------ gate drivers

def fet(ref, vgs="±20V", desc="N-Channel MOSFET 40V"):
    return {"refdes": [ref], "mpn": "FET", "category": "MOSFETs",
            "description": desc, "attributes": [
                {"name": "Gate-Source Voltage (Vgs)", "value": vgs}]}


DRIVER = {"refdes": ["U1"], "mpn": "UCC27511",
          "description": "Gate driver, single channel, low side"}


def low_side(rail="+12V", source="GND", extra=()):
    return [("U1", "UCC27511", {"1": (rail, "VDD"), "2": ("GND", "GND"),
                                "3": ("/OUT", "OUT"), "4": ("/PWM", "IN")}),
            two("R1", "10", "/OUT", "/GATE"),
            ("Q1", "FET", {"1": ("/GATE", "G"), "2": (source, "S"),
                           "3": ("/LOAD", "D")}),
            two("R2", "100", "+24V", "/LOAD"), *extra]


@pytest.mark.parametrize("vgs,sev", [
    ("±8V", "error"), ("±12V", "warning"), ("±13V", "warning"),
    ("±20V", None), ("-8V~+20V", None), ("-20V~+8V", "error")])
def test_low_side_driver_against_the_fet_rating(run, vgs, sev):
    rep = run(low_side(), [DRIVER, fet("Q1", vgs)])
    assert [(v["kind"], v["severity"]) for v in rep["mine"]] == (
        [("gate_driver_vgs_over", sev)] if sev else [])
    row, = rep["gate_drives"]
    assert (row["ref"], row["driver"], row["vgs"]) == ("Q1", "U1", [0, 12])
    if sev == "error":
        v, = rep["mine"]
        assert v["refs"] == ["Q1", "U1"] and v["net"] == "/GATE"
        assert v["vgs"] == 12 and v["vgs_max"] == 8
        assert "+12V" in v["msg"]


def test_a_gate_source_divider_lowers_the_drive(run):
    # 10 ohm and 10 ohm to the source: the gate sees half of 12 V
    halved = low_side(extra=[two("R3", "10", "/GATE", "GND")])
    rep = run(halved, [DRIVER, fet("Q1", "±8V")])
    assert not rep["mine"]
    assert rep["gate_drives"][0]["vgs"] == [0, 6]


def test_source_on_a_milliohm_shunt_counts_as_ground(run):
    board = low_side(source="/CS", extra=[two("R3", "3mR", "/CS", "GND")])
    rep = run(board, [DRIVER, fet("Q1", "±8V")])
    assert [v["severity"] for v in rep["mine"]] == ["error"]


def test_source_on_an_unknown_net_is_not_judged(run):
    board = low_side(source="/CS", extra=[two("R3", "47", "/CS", "GND")])
    rep = run(board, [DRIVER, fet("Q1", "±8V")])
    assert not rep["mine"] and not rep["gate_drives"]
    assert "/CS" in whys(rep, "gate drive swing")["Q1"]


def test_unknown_driver_supply_is_not_judged(run):
    rep = run(low_side(rail="/VGD"), [DRIVER, fet("Q1", "±8V")])
    assert not rep["mine"]
    assert "supply volts are not known" in whys(rep, "gate drive swing")["Q1"]


def test_missing_vgs_rating_is_an_unknown_not_a_pass(run):
    part = {"refdes": ["Q1"], "mpn": "FET", "description": "N-Channel MOSFET"}
    rep = run(low_side(), [DRIVER, part])
    assert not rep["mine"]
    assert "12 V" in whys(rep, "Vgs rating")["Q1"]


def test_a_gate_zener_is_listed_not_judged(run):
    zener = ("D1", "BZT52C10", {"1": ("/GATE", "K"), "2": ("GND", "A")})
    rep = run(low_side(extra=[zener]), [DRIVER, fet("Q1", "±8V"), {
        "refdes": ["D1"], "mpn": "BZT52C10", "category": "Zener Diodes",
        "description": "10V zener diode"}])
    assert not rep["mine"]
    assert rep["gate_drives"][0]["clamped_by"] == "D1"
    assert said(rep, "gate_driver_vgs_over on Q1")


def half_bridge(rail="+12V", sw="/SW"):
    return [("U1", "IR2104", {
        "1": (rail, "VCC"), "2": ("/IN", "IN"), "3": ("/SD", "~{SD}"),
        "4": ("GND", "COM"), "5": ("/LO", "LO"), "6": (sw, "VS"),
        "7": ("/HO", "HO"), "8": ("/VB", "VB")}),
        ("D1", "1N4148", {"1": ("/VB", "K"), "2": (rail, "A")}),
        two("C1", "100nF", "/VB", sw),
        two("R1", "10", "/HO", "/GH"), two("R2", "10", "/LO", "/GL"),
        ("Q1", "FET", {"1": ("/GH", "G"), "2": (sw, "S"),
                       "3": ("+48V", "D")}),
        ("Q2", "FET", {"1": ("/GL", "G"), "2": ("GND", "S"),
                       "3": (sw, "D")})]


@pytest.mark.parametrize("cons", [
    None, {"voltages": [{"net": "/SW", "nominal": 48}]}])
def test_bootstrap_high_side_is_judged_from_its_own_supply(run, cons):
    # the switch node's declared peak volts must not count as the source's
    # level, nor add to the gate drive
    rep = run(half_bridge(), [fet("Q1", "±20V"), fet("Q2", "±20V")], cons)
    assert not rep["mine"]
    assert {r["ref"]: r["vgs"] for r in rep["gate_drives"]} == {
        "Q1": [0, 12], "Q2": [0, 12]}
    rep = run(half_bridge(), [fet("Q1", "±10V"), fet("Q2", "±20V")], cons)
    v, = rep["mine"]
    assert v["severity"] == "error" and v["refs"] == ["Q1", "U1"]


def test_a_fet_with_no_channel_type_is_still_judged(run):
    rep = run(low_side(), [DRIVER, fet("Q1", "±8V", desc="Power FET 40V")])
    assert [v["kind"] for v in rep["mine"]] == ["gate_driver_vgs_over"]


def test_a_gate_only_an_open_ic_holds_has_no_simulated_vgs():
    # a MOSFET's gate is insulated: source and drain at a rail do not give
    # the gate a DC path, so the open-IC net must not read 0 V
    model = {"grounds": {"GND"},
             "node": {n: n for n in ("/G", "+24V", "/OUT", "GND")},
             "elems": [{"ref": "Q1", "kind": "Q", "type": "pmos",
                        "nets": ["/G", "+24V", "/OUT"],
                        "roles": {"G": "/G", "S": "+24V", "D": "/OUT"}}]}
    held = sim_board.driven_nets(model, {"+24V": (24.0, "net name")})
    assert "/OUT" in held and "/G" not in held


@pytest.mark.parametrize("text,want", [
    ("±20V", (-20, 20)), ("20V", (-20, 20)), ("-8V~+20V", (-8, 20)),
    ("-5 to 20 V", (-5, 20)), ("n/a", None), ("", None)])
def test_vgs_range(text, want):
    assert drive_limits.vgs_range(text) == want


# ---------------------------------------------------------------- crystals

def crystal(c1, c2=None, value="16MHz"):
    return [("Y1", value, {"1": ("/XI", "1"), "2": ("/XO", "2")}),
            two("C1", c1, "/XI", "GND"), two("C2", c2 or c1, "/XO", "GND"),
            ("U1", "MCU", {"1": ("/XI", "XIN"), "2": ("/XO", "XOUT"),
                           "3": ("+3V3", "VDD"), "4": ("GND", "GND")})]


def rated(pf):
    return [{"refdes": ["Y1"], "mpn": "X", "attributes": [
        {"name": "Load Capacitance", "value": f"{pf}pF"}]}]


@pytest.mark.parametrize("cap,sev", [
    ("22pF", "error"),      # 11 + 2..5 = 13..16 of 20
    ("27pF", "warning"),    # 13.5 + 4 = 17.5, and 18.5 at 5 pF of stray
    ("33pF", None),         # 16.5 + 4 = 20.5
    ("47pF", "error")])     # 23.5 + 2 = 25.5
def test_crystal_load(run, cap, sev):
    rep = run(crystal(cap), rated(20))
    assert [(v["kind"], v["severity"]) for v in rep["mine"]] == (
        [("crystal_load_mismatch", sev)] if sev else [])
    if cap == "22pF":
        v, = rep["mine"]
        assert v["refs"][0] == "Y1"
        assert v["rated_cl_pf"] == 20 and v["cl_pf"] == 15
        assert "32 pF" in v["msg"]


def test_crystal_load_reads_the_value_and_says_when_it_has_none(run):
    rep = run(crystal("22pF", value="16MHz 20pF"))
    assert [v["severity"] for v in rep["mine"]] == ["error"]
    rep = run(crystal("22pF"))
    assert not rep["mine"]
    assert "Y1" in whys(rep, "crystal load capacitance")


# ----------------------------------------------------------------- op-amps

AMP_FN = {"1": "~", "2": "-", "3": "+", "4": "V-",
          "5": "+", "6": "-", "7": "~", "8": "V+"}


def amp(gain_r=None, load=None, value="TL072CDR", rails=("-12V", "+12V"),
        fns=AMP_FN):
    """J1 into a follower, or a stage of gain 1 + GAIN_R/1k; unit 2 idle."""
    nets = {"1": "/OUT", "2": "/FB", "3": "/IN", "4": rails[0], "5": "GND",
            "6": "/O2", "7": "/O2", "8": rails[1]}
    b = [("U1", value, {p: (nets[p], f) for p, f in fns.items()}),
         ("J1", "Conn", {"1": ("/IN", ""), "2": ("GND", "")}),
         two("R1", "100k", "/IN", "GND"),
         two("R2", gain_r or "0", "/OUT", "/FB")]
    if gain_r:
        b.append(two("R3", "1k", "/FB", "GND"))
    if load:
        b.append(two("R4", load, "/OUT", "GND"))
    return b


def line(vrms, pins=("1",)):
    return {"line_inputs": [{"ref": "J1", "pins": list(pins),
                             "vrms": vrms}]}


def test_opamp_input_past_its_range(run):
    # TL072 on +/-12 V takes -8 to +8 V; 6.5 Vrms peaks at 9.19 V
    rep = run(amp(), cons=line(6.5))
    v = next(v for v in rep["mine"] if v["side"] == "input")
    assert v["severity"] == "error" and v["refs"] == ["U1"]
    assert v["limit_v"] == [-8, 8]
    assert v["level_v"][1] == pytest.approx(9.19, abs=0.05)
    assert not run(amp(), cons=line(2))["mine"]


def test_opamp_output_clips_on_gain(run):
    # 1 Vrms at a gain of 11 asks for 15.6 V
    rep = run(amp("10k"), cons=line(1))
    v, = rep["mine"]
    assert (v["kind"], v["side"], v["net"]) == (
        "opamp_headroom", "output", "/OUT")
    assert v["level_v"][1] == pytest.approx(15.56, abs=0.1)
    assert not run(amp("10k"), cons=line(0.3))["mine"]


def test_opamp_output_limit_follows_the_load(run):
    # 8.0 V peak: inside the 10 kohm swing (9 V), outside the 2 kohm (7 V)
    assert not run(amp("30k", "100k"), cons=line(0.1825))["mine"]
    v, = run(amp("30k", "2k"), cons=line(0.1825))["mine"]
    assert v["side"] == "output" and v["limit_v"] == [-7, 7]


def mid_supply():
    """An AC-coupled OPA1678 follower biased at half of 5 V."""
    b = [r for r in amp(value="OPA1678IDR", rails=("GND", "+5V"))
         if r[0] not in ("J1", "R1")]
    return b + [("J1", "Conn", {"1": ("/LINE", ""), "2": ("GND", "")}),
                two("C1", "10uF", "/LINE", "/IN"),
                two("R5", "100k", "+5V", "/IN"),
                two("R6", "100k", "/IN", "GND")]


def test_opamp_level_rides_on_its_bias(run):
    # 2.5 V bias: 0.2 Vrms tops at 2.78 V, 1 Vrms at 3.91 V; the input
    # range on 5 V ends at 3 V
    rep = run(mid_supply(), cons=line(0.2))
    assert not rep["mine"]
    lo, hi = rep["opamp_headroom"][0]["in_v"]
    assert (lo + hi) / 2 == pytest.approx(2.5, abs=0.05)
    v = next(v for v in run(mid_supply(), cons=line(1))["mine"]
             if v["side"] == "input")
    assert v["limit_v"] == [0.5, 3.0]


def test_opamp_without_a_row_is_held_to_its_supplies(run):
    b = amp("10k", value="XYZ4321")
    assert not run(b, cons=line(0.7))["mine"]      # 10.9 V of 12
    v, = run(b, cons=line(1))["mine"]
    assert v["severity"] == "error" and v["limit_v"] == [-12, 12]


def test_an_unverified_row_only_warns(run, monkeypatch):
    real = sim_board._yaml_parts
    monkeypatch.setattr(sim_board, "_yaml_parts", lambda p: [
        {**r, "verified": False} for r in real(p)])
    rep = run(amp("10k"), cons=line(1))
    assert [v["severity"] for v in rep["mine"]] == ["warning"]


def test_opamp_with_no_declared_level_is_not_judged(run):
    rep = run(amp("10k"))
    assert not rep["mine"]
    assert said(rep, "opamp_headroom on U1")


def test_opamp_on_an_unknown_supply_is_an_unknown(run):
    rep = run(amp("10k", rails=("-12V", "/VA")), cons=line(1))
    assert not rep["mine"]
    assert "U1" in whys(rep, "op-amp supply")


def test_brace_pin_names_still_name_the_supply(run):
    fns = {**AMP_FN, "4": "V_{SS}", "8": "V_{DD}"}
    assert len(run(amp("10k", fns=fns), cons=line(1))["mine"]) == 1


# --------------------------------------------------------- analog switches

MUX_FN = {"1": "X4", "2": "X6", "3": "X", "4": "X7", "5": "X5", "6": "INH",
          "7": "VEE", "8": "VSS", "9": "C", "10": "B", "11": "A",
          "12": "X3", "13": "X0", "14": "X1", "15": "X2", "16": "VDD"}


def mux(vee="GND", vdd="+5V", fns=MUX_FN, x1=None):
    nets = {"1": "GND", "2": "GND", "3": "/COM", "4": "GND", "5": "GND",
            "6": "GND", "7": vee, "8": "GND", "9": "GND", "10": "/B",
            "11": "/A", "12": "GND", "13": "/IN", "14": x1 or "GND",
            "15": "GND", "16": vdd}
    return [("U1", "CD4051BM", {p: (nets[p], f) for p, f in fns.items()}),
            ("J1", "Conn", {"1": ("/IN", ""), "2": ("GND", "")}),
            two("R1", "100k", "/IN", "GND"), two("R2", "10k", "/COM", "GND")]


def test_line_level_on_a_single_supply_mux(run):
    rep = run(mux(), cons=line(2))
    v, = rep["mine"]
    assert (v["kind"], v["severity"], v["refs"]) == (
        "analog_switch_outside_rails", "error", ["U1"])
    assert v["limit_v"] == [0, 5]
    assert v["level_v"][0] == pytest.approx(-2.83, abs=0.03)
    assert not run(mux(vee="-5V"), cons=line(2))["mine"]


def test_a_rail_on_a_switched_pin_needs_no_declared_signal(run):
    v, = run(mux(x1="+12V"))["mine"]
    assert v["net"] == "+12V" and v["level_v"] == [12, 12]
    assert not run(mux(x1="+3V3"))["mine"]


def test_mux_in_another_package_is_an_unknown(run):
    rep = run(mux(fns={**MUX_FN, "7": "X0", "16": "A"}), cons=line(2))
    assert not rep["mine"]
    assert "another package" in whys(rep, "analog switch range")["U1"]


def test_mux_with_no_declared_level_is_not_judged(run):
    rep = run(mux())
    assert not rep["mine"]
    assert said(rep, "analog_switch_outside_rails on U1")


def test_an_amp_behind_the_mux_sees_every_throw(run):
    # X1 carries the hot input; the stage after COM clips on that throw only
    board = [r for r in amp("10k") if r[0] not in ("J1", "R1")]
    board = [(r[0], r[1], {p: ("/COM" if n == "/IN" else n, f)
                           for p, (n, f) in r[2].items()}) for r in board]
    m = [(r[0].replace("U1", "U2").replace("R", "R1"), *r[1:])
         for r in mux(vee="-5V", x1="/HOT")]
    j2 = [("J2", "Conn", {"1": ("/HOT", ""), "2": ("GND", "")}),
          two("R20", "100k", "/HOT", "GND")]
    cons = line(0.1)
    assert not run(board + m + j2, cons=cons)["mine"]
    cons["line_inputs"].append({"ref": "J2", "pins": ["1"], "vrms": 1})
    v, = run(board + m + j2, cons=cons)["mine"]
    assert v["side"] == "output" and "J2.1" in v["msg"]


@pytest.mark.parametrize("key,entry", [
    ("input_drive", {"v_low": 0, "v_high": 9}),
    ("interface_levels", {"min": 0, "max": 9})])
def test_the_other_two_level_keys_are_read(run, key, entry):
    cons = {key: [{"ref": "J1", "pins": ["1"], **entry}]}
    v, = run(mux(), cons=cons)["mine"]
    assert v["level_v"] == [0, 9]


# ------------------------------------------------------- parts.json by LCSC

def test_load_parts_falls_back_to_the_lcsc_number(run):
    # a refdes-less row reaches its comp by LCSC number, whatever the MPN
    board = crystal("22pF")
    board[0] = (*board[0], {"LCSC": "C13738"})
    row = {**rated(20)[0], "lcsc": "C13738"}
    del row["refdes"]
    assert [v["kind"] for v in run(board, [row])["mine"]] == [
        "crystal_load_mismatch"]
    assert not run(board, [{**row, "lcsc": "C1"}])["mine"]

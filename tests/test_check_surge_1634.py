"""check_surge's surge.regen (#1634): a braking motor's energy in the bus
capacitors, V = sqrt(V0^2 + 2 E / C), against the lowest limit on the bus."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for d in ("scripts", "scripts/lib", "tests"):
    sys.path.insert(0, str(ROOT / d))

import check_surge  # noqa: E402
import checklib  # noqa: E402
from test_check_surge import _board  # noqa: E402
from test_constraints_lint import errors, lint_doc  # noqa: E402

J1 = ("J1", "CONN", 0, ["+24V", "GND"])
C1 = ("C1", "1000uF 50V", 20, ["+24V", "GND"])
U1 = ("U1", "DRIVER", 40, ["+24V", "GND"])
D1 = ("D1", "SMBJ26A", 60, ["+24V", "GND"])
MOTOR = {"net": "+24V", "v_bus": 24, "energy_j": 0.2}


def _run(tmp_path, parts, regen=MOTOR, parts_dir=None, **surge):
    pcb = _board(tmp_path, parts)
    viols, facts = check_surge.check(
        pcb, {"surge": {"regen": [regen], **surge}}, parts_dir)
    return viols, facts["regen"][0]


def _named_pins(pcb: Path, ref: str, names: list[str]) -> None:
    """Give a part's pads their pin functions."""
    head, tail = pcb.read_text().split(f'"Reference" "{ref}"')
    for i, n in enumerate(names):
        tail = tail.replace(f'(pad "{i + 1}" smd rect (at {i * 2.0} 0) (size 1'
                            ' 1) (layers "F.Cu") (net ',
                            f'(pad "{i + 1}" smd rect (at {i * 2.0} 0) (size 1'
                            f' 1) (layers "F.Cu") (pinfunction "{n}") (net ',
                            1)
    pcb.write_text(head + f'"Reference" "{ref}"' + tail)


def test_known_answer_under_and_over_the_pins_limit(tmp_path):
    """24 V, 1000 uF, 0.2 J: sqrt(576 + 400) = 31.24 V."""
    viols, row = _run(tmp_path, [J1, C1, U1], abs_max={"U1": 32})
    assert viols == [] and row["judged"]
    assert row["v_peak"] == pytest.approx(math.sqrt(976), abs=0.06)
    assert [x["ref"] for x in row["limits"]] == ["U1", "C1"]
    viols, row = _run(tmp_path, [J1, C1, U1], abs_max={"U1": 30})
    (v,) = viols
    assert (v["kind"], v["severity"], v["net"], v["refs"]) == (
        "regen_bus_overvoltage", "error", "+24V", ["U1"])
    # 2 x 0.2 / (900 - 576)
    assert v["c_needed_uf"] == pytest.approx(1234.6, abs=0.1)


def test_the_named_capacitance_is_the_boundary(tmp_path):
    for uf, n in ((1230, 1), (1240, 0)):
        cap = ("C1", f"{uf}uF 50V", 20, ["+24V", "GND"])
        assert len(_run(tmp_path, [J1, cap, U1], abs_max={"U1": 30})[0]) == n


def test_the_lowest_limit_is_named_and_a_clamp_is_one(tmp_path):
    viols, row = _run(tmp_path, [J1, C1, U1, D1], abs_max={"U1": 30})
    (v,) = viols
    assert v["ref"] == "D1" and v["limit_v"] == 26
    assert "also over U1 30 V" in v["msg"] and "conducts" in v["msg"]


def test_a_clamp_with_no_standoff_uses_its_breakdown(tmp_path):
    clamp = {"D1": {"vbr": 28.9, "vc": 42, "ipp_a": 14}}
    model = check_surge.surgelib.find_clamp([], [], clamp["D1"])
    row = {"model": {**model, "vrwm": None}, "ref": "D1", "pos": (0, 0)}
    ctx = {"bg": None, "parts": {}, "parts_dir": None, "abs_max": {}}
    limits, _ = check_surge.bus_limits(ctx, {}, [row], {})
    assert (limits[0]["what"], limits[0]["limit_v"]) == ("breakdown", 28.9)


def test_a_capacitors_rating_is_a_limit(tmp_path):
    cap = ("C1", "1000uF 25V", 20, ["+24V", "GND"])
    (v,), _ = _run(tmp_path, [J1, cap])
    assert v["ref"] == "C1" and v["limit_v"] == 25


def test_energy_from_inertia_and_speed(tmp_path):
    m = {"net": "+24V", "v_bus": 24, "inertia_kgm2": 2e-5, "max_rpm": 3000}
    _, row = _run(tmp_path, [J1, C1], m)
    full = 0.5 * 2e-5 * (3000 * 2 * math.pi / 60) ** 2     # 0.987 J
    assert row["energy_j"] == pytest.approx(full, rel=1e-3)
    _, row = _run(tmp_path, [J1, C1], {**m, "returned": 0.5})
    assert row["energy_j"] == pytest.approx(full / 2, rel=1e-3)


def test_extra_capacitance_and_a_held_bus(tmp_path):
    parts, lim = [J1, C1, U1], {"abs_max": {"U1": 30}}
    assert _run(tmp_path, parts, {**MOTOR, "extra_cap_uf": 500}, **lim)[0] == []
    viols, row = _run(tmp_path, parts, {**MOTOR, "held_v": 29}, **lim)
    assert viols == [] and row["v_peak"] == 29
    assert len(_run(tmp_path, parts, {**MOTOR, "held_v": 31}, **lim)[0]) == 1
    # a chopper set under the supply can't pull the bus below it
    assert _run(tmp_path, parts, {**MOTOR, "held_v": 20}, **lim)[1][
        "v_peak"] == 24


def test_capacitors_behind_a_ferrite_count_and_unfitted_ones_dont(tmp_path):
    fb = ("FB1", "600R@100MHz", 10, ["+24V", "VM"], "L_0805")
    far = ("C1", "1000uF 50V", 20, ["VM", "GND"])
    drv = ("U1", "DRIVER", 40, ["VM", "GND"])
    viols, row = _run(tmp_path, [J1, fb, far, drv], abs_max={"U1": 32})
    assert viols == [] and row["caps"] == ["C1"]
    assert row["reach"] == ["+24V", "VM"]
    pcb = _board(tmp_path, [J1, C1, U1])
    s = pcb.read_text().replace(' (property "Reference" "C1"',
                                ' (attr smd dnp)\n (property "Reference" "C1"')
    pcb.write_text(s)
    viols, facts = check_surge.check(
        pcb, {"surge": {"regen": [MOTOR], "abs_max": {"U1": 32}}})
    assert facts["regen"][0]["caps"] == [] and len(viols) == 1


def test_no_capacitor_or_an_unreadable_one_is_an_error_that_says_so(tmp_path):
    (v,), row = _run(tmp_path, [J1, U1], abs_max={"U1": 60})
    assert "no capacitor" in v["msg"] and row["v_peak"] is None
    # a bare "22" is not 22 farads
    odd = ("C1", "22", 20, ["+24V", "GND"])
    (v,), row = _run(tmp_path, [J1, odd, U1], abs_max={"U1": 60})
    assert row["caps_unread"] == ["C1"] and "C1 not counted" in v["msg"]


def test_a_value_written_without_its_leading_zero_reads(tmp_path):
    dot = ("C1", ".1uF", 20, ["+24V", "GND"])
    _, row = _run(tmp_path, [J1, dot, U1], abs_max={"U1": 60})
    assert row["caps_unread"] == [] and row["c_uf"] == pytest.approx(0.1)


def test_supply_already_over_the_limit(tmp_path):
    (v,), _ = _run(tmp_path, [J1, C1, U1], abs_max={"U1": 22})
    assert v["c_needed_uf"] is None and "supply alone" in v["msg"]


@pytest.mark.parametrize("source,judged", [("GND", True), ("+12V", False)])
def test_a_fets_listed_vdss_counts_only_with_its_drain_on_the_bus(
        tmp_path, source, judged):
    pdir = tmp_path / "parts"
    pdir.mkdir()
    (pdir / "parts.json").write_text(json.dumps({"parts": [
        {"refdes": ["Q1"], "attributes": [
            {"name": "Drain to Source Voltage", "value": "30V"}]}]}))
    pcb = _board(tmp_path, [J1, C1, ("Q1", "NFET", 40,
                                     ["GATE", source, "+24V"])])
    _named_pins(pcb, "Q1", ["G", "S", "D"])
    viols, facts = check_surge.check(pcb, {"surge": {"regen": [MOTOR]}}, pdir)
    assert [v["ref"] for v in viols] == (["Q1"] if judged else [])
    assert facts["regen"][0]["unrated"] == ([] if judged else ["Q1"])


def test_a_capacitors_rating_comes_from_the_parts_file_too(tmp_path):
    pdir = tmp_path / "parts"
    pdir.mkdir()
    (pdir / "parts.json").write_text(json.dumps({"parts": [
        {"refdes": ["C1"], "attributes": [
            {"name": "Voltage Rating", "value": "25V"}]}]}))
    pcb = _board(tmp_path, [J1, ("C1", "1000uF", 20, ["+24V", "GND"])])
    (v,), facts = check_surge.check(pcb, {"surge": {"regen": [MOTOR]}}, pdir)
    assert v["ref"] == "C1" and v["limit_v"] == 25
    assert facts["regen"][0]["unrated"] == []


def test_nothing_rated_is_not_a_pass(tmp_path, monkeypatch):
    cap = ("C1", "1000uF", 20, ["+24V", "GND"])
    pcb = _board(tmp_path, [J1, cap, U1])
    viols, facts = check_surge.check(pcb, {"surge": {"regen": [MOTOR]}})
    assert viols == [] and facts["regen"][0]["judged"] is False
    assert facts["regen"][0]["unrated"] == ["C1", "U1"]
    cons, out = tmp_path / "c.json", tmp_path / "o.json"
    cons.write_text(json.dumps({"surge": {"regen": [MOTOR]}}))
    args = ["--pcb", str(pcb), "--constraints", str(cons), "--out", str(out)]
    check_surge.main(args)
    assert "voltage limit" in json.dumps(json.loads(out.read_text()))


@pytest.mark.parametrize("bad", [
    {"net": "+24V", "energy_j": 1}, {"net": "+24V", "v_bus": 24},
    {"net": "NOPE", "v_bus": 24, "energy_j": 1},
    {"net": "+24V", "v_bus": "24", "energy_j": 1},
    {"net": "+24V", "v_bus": 24, "energy_j": -1},
    {"net": "+24V", "v_bus": 24, "inertia_kgm2": 1e-5},
    {"net": "+24V", "v_bus": 24, "inertia_kgm2": 1e-5, "max_rpm": 9,
     "returned": 80}])
def test_a_bad_declaration_stops_the_run(tmp_path, bad):
    with pytest.raises(checklib.CheckError):
        _run(tmp_path, [J1, C1], bad)


def test_the_same_bus_twice_stops_the_run(tmp_path):
    with pytest.raises(checklib.CheckError, match="twice"):
        check_surge.check(_board(tmp_path, [J1, C1]),
                          {"surge": {"regen": [MOTOR, MOTOR]}})


@pytest.mark.parametrize("regen,ok", [
    ([MOTOR], True), (MOTOR, False), ([{"net": "+24V", "v_bus": 24}], False)])
def test_the_lint_reads_the_declarations_shape(tmp_path, regen, ok):
    vs, _ = lint_doc(tmp_path, {"surge": {"regen": regen}})
    assert [e["kind"] for e in errors(vs)] == ([] if ok else ["bad_type"])

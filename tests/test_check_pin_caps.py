"""check_pin_caps (issues #2124, #1624, #2126): a chip's own supply, timing
and analog input capacitors stay by the pin, listed in decoupling.json or not,
and a driver's supply capacitor returns to the pin its FET allows."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import check_pin_caps as cpc  # noqa: E402
import cluster_violations  # noqa: E402
import verify_all  # noqa: E402

GOLDEN = REPO / "tests" / "golden"


def _board(tmp_path, pads, name="b"):
    """A board of one-pad-per-row footprints: (ref, number, net, x, y), and a
    netlist beside it naming the pins: a pad row may end with the pin name."""
    fps, nets = {}, {}
    for ref, num, net, x, y, *fn in pads:
        fps.setdefault(ref, []).append(
            f'(pad "{num}" smd rect (at {x} {y}) (size 0.5 0.5) '
            f'(layers "F.Cu") (net "{net}"))')
        nets.setdefault(net, []).append((ref, num, fn[0] if fn else ""))
    body = "\n".join(
        f'(footprint "t:{r}" (layer "F.Cu") (at 0 0) '
        f'(property "Reference" "{r}" (at 0 0) (layer "F.SilkS")) '
        + " ".join(p) + ")" for r, p in fps.items())
    pcb = tmp_path / f"{name}.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20241229) (generator "t")\n'
        '(layers (0 "F.Cu" signal) (2 "B.Cu" signal))\n' + body + ")\n",
        encoding="utf-8")
    (tmp_path / f"{name}.net").write_text(
        '(export (version "E")\n(components\n' + "\n".join(
            f'(comp (ref "{r}") (value "x"))' for r in fps) + ")\n(nets\n"
        + "\n".join(
            f'(net (code "{i}") (name "{n}")\n' + "\n".join(
                f'(node (ref "{r}") (pin "{p}") (pinfunction "{f}"))'
                for r, p, f in nodes) + ")"
            for i, (n, nodes) in enumerate(nets.items(), 1)) + "))\n",
        encoding="utf-8")
    return pcb


def _run(pcb, *extra):
    return cpc.run(["--pcb", str(pcb), *extra])[0]


def _found(payload):
    return [(v["severity"], v["role"], v["pin"]) for v in payload["violations"]]


def _pair(pin, x, *more, other="GND"):
    """U1's pin at the origin, C1 at x mm from it, the cap's far end on
    `other`."""
    return [("U1", "9", "/N", 0, 0, f"{pin}_9"), ("U1", "5", "GND", 0, 2, "GND"),
            ("C1", "1", "/N", x, 0), ("C1", "2", other, x + 1, 0), *more]


@pytest.mark.parametrize("pin,x,want", [
    ("VCC", 4, []), ("VCC", 6, ["warning"]), ("VCC", 20, ["error"]),
    ("INTVCC", 20, ["error"]), ("VREG", 20, ["error"]),
    ("VCAP_1", 20, ["error"]), ("DVDD", 6, ["warning"])])
def test_an_internal_supplys_capacitor_is_held_to_the_pin(tmp_path, pin, x,
                                                          want):
    p = _run(_board(tmp_path, _pair(pin, x)))
    assert [v["severity"] for v in p["violations"]] == want
    assert len(p["checked"]) == 1 and p["checked"][0]["cap"] == "C1"


def test_a_capacitor_referred_to_the_input_still_counts(tmp_path):
    # an LM3409's VCC capacitor returns to VIN or CSN, not to ground
    assert _found(_run(_board(tmp_path, _pair("VCC", 34, other="/VIN")))) \
        == [("error", "supply", "U1.9")]


@pytest.mark.parametrize("feeder", ["U2", "R4", "FB1", "J1", "L1"])
def test_a_rail_something_else_feeds_is_left_to_check_decoupling(tmp_path,
                                                                 feeder):
    p = _run(_board(tmp_path, _pair("VCC", 20, (feeder, "1", "/N", 5, 5))))
    assert p["checked"] == [] and p["violations"] == []
    assert "nothing_to_judge" in p


def test_a_bootstrap_capacitor_is_told_from_a_boot_strap(tmp_path):
    # BOOT0 with a debounce capacitor to ground is an MCU's strap
    assert _run(_board(tmp_path, _pair("BOOT0", 20), "a"))["checked"] == []
    p = _run(_board(tmp_path, _pair("BOOT", 20, other="/SW"), "b"))
    assert _found(p) == [("error", "supply", "U1.9")]


def test_the_nearest_capacitor_is_the_one_judged(tmp_path):
    far = _pair("VCC", 20, ("C2", "1", "/N", 2, 0), ("C2", "2", "GND", 3, 0))
    p = _run(_board(tmp_path, far))
    assert p["violations"] == [] and p["checked"][0]["cap"] == "C2"


def test_a_timing_capacitor_warns_and_its_resistor_is_no_feeder(tmp_path):
    r = ("R1", "1", "/N", 3, 3)
    assert _found(_run(_board(tmp_path, _pair("COFF", 20, r), "a"))) \
        == [("warning", "timing", "U1.9")]
    assert _run(_board(tmp_path, _pair("COFF", 7, r), "b"))["violations"] == []


def test_a_filter_capacitor_by_the_source_warns(tmp_path):
    r = ("R1", "1", "/N", 11, 0)
    assert _found(_run(_board(tmp_path, _pair("AIN0", 10, r), "a"))) \
        == [("warning", "filter", "U1.9")]
    assert _run(_board(tmp_path, _pair("AIN0", 7, r), "b"))["violations"] == []
    # a series (coupling) capacitor is no filter
    assert _run(_board(tmp_path, _pair("AIN0", 10, r, other="/IN"),
                       "c"))["checked"] == []


def test_a_port_pin_with_an_adc_function_is_listed_not_judged(tmp_path):
    p = _run(_board(tmp_path, _pair("GPIO3/ADC1", 40)))
    assert p["violations"] == [] and p["not_judged"][0]["pin"] == "U1.9"


@pytest.mark.parametrize("pin", ["ADCVREF", "A0", "SDA", "VDD", "VIN"])
def test_other_pins_are_not_judged(tmp_path, pin):
    assert _run(_board(tmp_path, _pair(pin, 40)))["checked"] == []


def test_a_listed_pair_keeps_only_its_own_declared_limit(tmp_path):
    pcb = _board(tmp_path, _pair("VCC", 12))
    meta = tmp_path / "decoupling.json"
    row = {"cap": "C1", "ic": "U1", "pin": "9", "rail": "/N", "value": "1uF"}
    meta.write_text(json.dumps({"associations": [row]}), encoding="utf-8")
    v = _run(pcb, "--decoupling", str(meta))["violations"]
    assert len(v) == 1 and "list the pair" not in v[0]["msg"]
    assert "list the pair" in _run(pcb)["violations"][0]["msg"]
    meta.write_text(json.dumps({"associations": [{**row, "max_dist_mm": 15}]}),
                    encoding="utf-8")
    p = _run(pcb, "--decoupling", str(meta))
    assert p["violations"] == [] and "max_dist_mm" in p["checked"][0]["judged_by"]


def test_the_planted_fault_and_its_quiet_twin(tmp_path):
    net = str(GOLDEN / "netlist" / "usbbuck4.net")
    good = _run(GOLDEN / "usbbuck4" / "usbbuck4.kicad_pcb", "--netlist", net)
    assert good["violations"] == [] and good["checked"][0]["pin"] == "U2.6"
    bad = _run(GOLDEN / "mutants" / "bst-cap-far" / "usbbuck4.kicad_pcb")
    assert _found(bad) == [("error", "supply", "U2.6")]
    assert "C12" in bad["violations"][0]["refs"]


LM = [("U1", "9", "/VCC", 0, 0, "VCC_9"), ("U1", "10", "VIN", 0, 1, "VIN_10"),
      ("U1", "7", "/CSN", 0, 2, "CSN_7")]
GATE = [("U1", "6", "/G", 0, 3, "PGATE_6"), ("Q1", "1", "/G", 5, 3, "G")]


def _driver(tmp_path, name, qg="44nC@10V", back="VIN", gate=GATE,
            value="LM3409HVMY/NOPB"):
    """An LM3409 with its VCC capacitor to `back`; payload of the check."""
    pcb = _board(tmp_path, [*LM, *gate, ("C1", "1", "/VCC", 1, 0),
                            ("C1", "2", back, 1, 1)], name)
    text = pcb.read_text(encoding="utf-8")
    for ref, field, v in (("U1", "Value", value), ("Q1", "LCSC", "C99")):
        at = f'(property "Reference" "{ref}"'
        assert at in text
        text = text.replace(at, f'(property "{field}" "{v}") {at}')
    pcb.write_text(text, encoding="utf-8")
    parts = tmp_path / f"{name}-parts"
    parts.mkdir()
    attrs = [{"name": "Gate Charge(Qg)", "value": qg}] if qg else []
    (parts / "parts.json").write_text(json.dumps(
        {"parts": [{"lcsc": "C99", "attributes": attrs}]}), encoding="utf-8")
    return _run(pcb, "--parts", str(parts))


def _returns(payload):
    return [(v["severity"], v["pin"], v["fet"], v["qg_nc"], v["return_to"])
            for v in payload["violations"] if v["kind"] == "pin_cap_return"]


def test_a_large_fet_wants_the_driver_capacitor_on_the_sense_pin(tmp_path):
    p = _driver(tmp_path, "a")
    assert _returns(p) == [("warning", "U1.9", "Q1", 44.0, "CSN")]
    assert "C1" in p["violations"][0]["refs"]
    assert "/CSN" in p["violations"][0]["msg"]
    # a small FET may have it on VIN, and a large one on CSN is right
    assert _returns(_driver(tmp_path, "b", qg="20nC")) == []
    assert _returns(_driver(tmp_path, "c", back="/CSN")) == []
    assert _returns(_driver(tmp_path, "d", qg="30nC@10V")) == []
    # another driver has no such rule
    assert _returns(_driver(tmp_path, "e", value="LM3404")) == []


def test_the_largest_listed_gate_charge_counts(tmp_path):
    p = _driver(tmp_path, "a", qg="20nC@4.5V、40nC@10V")
    assert _returns(p) == [("warning", "U1.9", "Q1", 40.0, "CSN")]


@pytest.mark.parametrize("record, want", [
    ({"notes": ["RthJC 2.5 C/W max; Qg(10V) 44 nC typ, Rg 2 Ohm typ"]}, 44),
    ({"notes": ["Qg 5.6 nC at 4.5 V, 12.3 nC at 10 V; Ciss 606 pF"]}, 12.3),
    ({"x": [{"param": "Qg total gate charge", "value": 25, "unit": "nC"},
            {"param": "Qgd gate-drain charge", "value": 70, "unit": "nC"}]},
     25),
    ({"notes": ["Qgs 9 nC; Ciss 606 pF"]}, 54),      # no Qg: the listing's
])
def test_the_datasheet_record_goes_before_the_listing(record, want):
    row = {"attributes": [{"name": "Gate Charge(Qg)", "value": "54nC@10V"}]}
    assert cpc.gate_charge(row, record)[0] == want


def test_a_fet_with_no_gate_charge_is_listed_not_judged(tmp_path):
    p = _driver(tmp_path, "a", qg=None)
    assert _returns(p) == []
    assert [(n["pin"], n["fet"]) for n in p["not_judged"]] == [("U1.9", "Q1")]


def test_the_gate_is_found_behind_a_resistor_and_a_turn_off_helper_is_not_it(
        tmp_path):
    gate = [("U1", "6", "/G0", 0, 3, "PGATE_6"), ("R1", "1", "/G0", 2, 3),
            ("R1", "2", "/G", 3, 3), ("Q1", "1", "/G", 5, 3, "G"),
            ("Q2", "1", "/G0", 5, 6, "B"), ("Q2", "3", "/G", 5, 7, "E")]
    p = _driver(tmp_path, "a", gate=gate)
    assert [r[2] for r in _returns(p)] == ["Q1"]
    assert "not_judged" not in p


def test_a_driver_with_unnamed_pins_is_listed_not_judged(tmp_path):
    p = _run(_board(tmp_path, [("U1", "9", "/VCC", 0, 0)]))
    assert "not_judged" not in p            # value "x": not a listed driver
    pcb = _board(tmp_path, [("U1", "9", "/VCC", 0, 0, "VCC")], "b")
    net = pcb.with_suffix(".net")
    net.write_text(net.read_text(encoding="utf-8").replace(
        '(value "x")', '(value "LM3409")'), encoding="utf-8")
    assert "PGATE" in _run(pcb)["not_judged"][0]["why"]


def test_the_return_table_names_its_source():
    for row in cpc.load_table():
        assert row["verified"] is True and row["source"] and row["cite"]
        assert row["qg_limit_nc"] > 0


def test_the_planted_return_and_its_quiet_twin(tmp_path):
    folder = GOLDEN / "mutants" / "vcc-cap-return"
    board = folder / "usbbuck4.kicad_pcb"
    bad = _run(board, "--parts", str(folder / "parts"))
    assert _returns(bad) == [("warning", "U98.9", "Q98", 44.0, "CSN")]
    assert "C98" in bad["violations"][0]["refs"]
    data = (folder / "parts" / "parts.json").read_text(encoding="utf-8")
    (tmp_path / "parts.json").write_text(data.replace("44nC", "20nC"),
                                         encoding="utf-8")
    assert _run(board, "--parts", str(tmp_path))["violations"] == []


def test_registered_with_a_fixer():
    assert "check_pin_caps" in {c["name"] for c in verify_all.CHECKS}
    assert cluster_violations.FIXER_HINTS["pin_cap_far"] == "placement"
    assert (REPO / "reference" / "remediations" / "pin_cap_far.md").is_file()
    assert cluster_violations.FIXER_HINTS["pin_cap_return"] == "schematic"
    assert (REPO / "reference" / "remediations" / "pin_cap_return.md").is_file()

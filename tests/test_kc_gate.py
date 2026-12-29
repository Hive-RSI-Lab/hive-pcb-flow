"""S2 acceptance tests: kicad-cli wrappers (kc.py) + gate infrastructure.

Plan S2 accept criteria:
  - wrappers produce normalized JSON for all three golden boards
  - a seeded DRC violation fails gate.py with exit 1 and correct coordinates

Pure tests (no toolchain) exercise the normalizer and gate logic on captured
kicad-cli JSON. `smoke`-marked tests drive the real kicad-cli (10.0.3 via
env.py) so `pytest -m "not smoke"` still runs the parser/logic checks.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
GOLDEN = REPO / "tests" / "golden"
GATES_YAML = SCRIPTS.parent / "reference" / "gates.yaml"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import checklib  # noqa: E402
import env  # noqa: E402
import kc  # noqa: E402
import gate  # noqa: E402

BOARDS = ["blinky2", "usbbuck4", "rf4"]


# ------------------------------------------------------------ captured JSON

# A representative raw kicad-cli DRC report exercising every section and the
# layer/net/refs parsing paths (shapes captured from real 10.0.3 output).
RAW_DRC = {
    "coordinate_units": "mm",
    "kicad_version": "10.0.3",
    "violations": [
        {"type": "track_width", "severity": "error",
         "description": "Track width (min width 0.1270 mm; actual 0.0500 mm)",
         "items": [{"description": "Track [+5V] on F.Cu, length 7.5000 mm",
                    "pos": {"x": 102.8, "y": 103.5}, "uuid": "u1"}]},
        {"type": "silk_over_copper", "severity": "warning",
         "description": "Silkscreen clipped by solder mask",
         "items": [{"description": "PCB text 'TP1' on F.Silkscreen",
                    "pos": {"x": 132.44, "y": 129.5}, "uuid": "u2"},
                   {"description": "Pad 1 [GND] of D1 on F.Cu",
                    "pos": {"x": 132.4375, "y": 129.5}, "uuid": "u3"}]},
    ],
    "unconnected_items": [
        {"type": "unconnected_items", "severity": "error",
         "description": "Missing connection",
         "items": [{"description": "Pad 2 [/MCO] of U1 on B.Cu",
                    "pos": {"x": 141.0, "y": 123.0}, "uuid": "u4"}]},
    ],
    "schematic_parity": [
        {"type": "footprint", "severity": "error",
         "description": "Footprint D1 pad nets differ from schematic",
         "items": [{"description": "Pad 1 [GND] of D1 on F.Cu",
                    "pos": {"x": 132.4, "y": 129.5}, "uuid": "u5"}]},
    ],
}

RAW_ERC = {
    "coordinate_units": "mm",
    "sheets": [{"path": "/", "uuid_path": "/",
                "violations": [
                    {"type": "pin_not_connected", "severity": "error",
                     "description": "Input pin not driven",
                     "items": [{"description": "Symbol U1 Pin 5 [PB0]",
                                "pos": {"x": 50.0, "y": 60.0}}]}]}],
}


# ---------------------------------------------------------- normalizer (pure)

def test_normalized_violation_has_schema_keys():
    for v in kc.parse_drc_data(RAW_DRC):
        for key in kc.SCHEMA_KEYS:
            assert key in v, f"missing {key} in {v}"
        assert v["source"] in ("drc", "unconnected", "parity")


def test_parse_drc_merges_all_sections():
    vs = kc.parse_drc_data(RAW_DRC)
    assert len(vs) == 4
    by_source = {}
    for v in vs:
        by_source.setdefault(v["source"], 0)
        by_source[v["source"]] += 1
    assert by_source == {"drc": 2, "unconnected": 1, "parity": 1}


def test_track_width_fields_parsed():
    tw = next(v for v in kc.parse_drc_data(RAW_DRC) if v["check"] == "track_width")
    assert tw["severity"] == "error"
    assert tw["pos"] == [102.8, 103.5]
    assert tw["layer"] == "F.Cu"
    assert tw["net"] == "+5V"
    assert tw["refs"] == []          # a bare track has no refdes
    assert "Track width" in tw["msg"]


def test_multi_item_aggregation():
    silk = next(v for v in kc.parse_drc_data(RAW_DRC)
                if v["check"] == "silk_over_copper")
    # net comes from the second item (first has none); refs union both items
    assert silk["net"] == "GND"
    assert silk["layer"] == "F.Silkscreen"
    assert silk["refs"] == ["D1", "TP1"]
    assert len(silk["items"]) == 2
    assert silk["pos"] == [132.44, 129.5]     # first item's position


def test_unconnected_net_and_refs():
    u = next(v for v in kc.parse_drc_data(RAW_DRC) if v["source"] == "unconnected")
    assert u["net"] == "/MCO"
    assert u["refs"] == ["U1"]
    assert u["layer"] == "B.Cu"


def test_parse_erc_nesting_and_source():
    vs = kc.parse_erc_data(RAW_ERC)
    assert len(vs) == 1
    v = vs[0]
    assert v["source"] == "erc"
    assert v["sheet"] == "/"
    assert v["refs"] == ["U1"]
    assert v["net"] == "PB0"


def test_summarize_counts():
    c = kc.summarize(kc.parse_drc_data(RAW_DRC))
    assert c["total"] == 4
    assert c["by_severity"] == {"error": 3, "warning": 1}


# ------------------------------------------------------------- gate logic (pure)

def _report(violations):
    return {"input": "x.kicad_pcb", "violations": violations,
            "counts": kc.summarize(violations)}


def test_gate_evaluate_fails_on_error():
    report = _report(kc.parse_drc_data(RAW_DRC))
    g = {"phase": "P6", "tool": "drc", "fail_severities": ["error"], "max_count": 0}
    res = gate.evaluate("drc", g, report)
    assert res["status"] == "fail"
    assert res["failing_count"] == 3          # three error-severity violations
    assert all(v["severity"] == "error" for v in res["failing"])


def test_gate_evaluate_clean_gate_counts_warnings():
    report = _report(kc.parse_drc_data(RAW_DRC))
    g = {"tool": "drc", "fail_severities": ["error", "warning"], "max_count": 0}
    res = gate.evaluate("clean", g, report)
    assert res["failing_count"] == 4          # warning now counts too


def test_gate_result_carries_warnings_below_the_bar():
    """A pass/fail result shows what it didn't fail on (issue #30): the
    verify gate's merged report is gone by the time the caller reads it."""
    report = _report(kc.parse_drc_data(RAW_DRC))
    g = {"tool": "drc", "fail_severities": ["error"], "max_count": 5}
    res = gate.evaluate("drc", g, report)
    assert res["status"] == "pass"
    assert res["warnings_count"] == 1
    assert [v["severity"] for v in res["warnings"]] == ["warning"]
    assert "warnings_truncated" not in res
    res = gate.evaluate("clean", {"tool": "drc",
                                  "fail_severities": ["error", "warning"]},
                        report)
    assert res["warnings_count"] == 0 and res["warnings"] == []


def test_gate_result_caps_inline_warnings(monkeypatch):
    monkeypatch.setattr(gate, "WARNINGS_CAP", 2)
    viols = [{"severity": "warning", "source": "drc", "description": str(i)}
             for i in range(5)]
    res = gate.evaluate("drc", {"tool": "drc", "fail_severities": ["error"]},
                        _report(viols))
    assert res["warnings_count"] == 5
    assert len(res["warnings"]) == 2 and res["warnings_truncated"] is True


def test_gate_evaluate_passes_when_clean():
    res = gate.evaluate("drc", {"tool": "drc", "fail_severities": ["error"]},
                        _report([]))
    assert res["status"] == "pass"
    assert res["failing"] == []


def test_gate_evaluate_max_count_tolerance():
    report = _report(kc.parse_drc_data(RAW_DRC))
    g = {"tool": "drc", "fail_severities": ["error"], "max_count": 5}
    assert gate.evaluate("drc", g, report)["status"] == "pass"


# --------------------------------------------------------------- gates.yaml

def test_gates_yaml_valid():
    data = yaml.safe_load(GATES_YAML.read_text(encoding="utf-8"))
    gates = data["gates"]
    assert {"erc", "drc", "drc_routed"} <= set(gates)
    for name, g in gates.items():
        # S5 added the "verify" tool (verify_all.py aggregate); S9 added
        # "place" (place_metrics.py legality); S12 added "dfm" (dfm_check.py
        # on the exported gerbers); post-v1 added "sim" (sim_run.py testbench
        # bounds), then "sim_due" (sim_due.py: analog content owes a
        # testbench at P4) and "power_width" (power_width.py: the power
        # route's copper width in P7) - gate.py wires them all.
        assert g["tool"] in ("erc", "drc", "verify", "place", "dfm", "sim",
                             "sim_due", "power_width"), \
            f"{name}: bad tool {g['tool']}"
        for sev in g.get("fail_severities", ["error"]):
            assert sev in ("error", "warning", "exclusion")
    # T6 (ladder row 122): the P6 interim drc gate runs schematic parity so
    # a symbol/footprint mismatch surfaces BEFORE routing, not at drc_routed
    assert gates["drc"]["drc_options"]["parity"] is True
    # T6 (ladder row 128): drc_routed refuses stale fills instead of grading
    # phantom zone clearance errors
    assert gates["drc_routed"]["drc_options"]["require_fresh_fills"] is True


def test_drc_gate_parity_flows_to_kc(monkeypatch, tmp_path):
    """The P6 drc gate's parity option must reach kc.run_drc."""
    data = yaml.safe_load(GATES_YAML.read_text(encoding="utf-8"))
    seen = {}

    def fake_run_drc(cli, pcb, *, parity=False, all_track_errors=False,
                     refill=False, save_board=False):
        seen.update(parity=parity, all_track_errors=all_track_errors)
        return {"input": str(pcb), "violations": [], "counts": {"total": 0}}

    monkeypatch.setattr(kc, "resolve_cli", lambda: Path("kicad-cli"))
    monkeypatch.setattr(kc, "run_drc", fake_run_drc)
    board = tmp_path / "b.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    gate.run_report_for_gate(data["gates"]["drc"], board)
    assert seen == {"parity": True, "all_track_errors": False}


def test_run_drc_fails_a_board_whose_rules_kicad_drops(monkeypatch, tmp_path):
    """#1273: one value KiCad's rule parser rejects drops the whole
    .kicad_dru, and kicad-cli then checks none of its rules and reports
    nothing of it; run_drc puts an error row ahead of what DRC did find, so
    the gate fails."""
    found = []
    monkeypatch.setattr(kc, "_run_json_report", lambda cli, args, pcb: {
        "coordinate_units": "mm", "violations": list(found)})
    board = tmp_path / "b.kicad_pcb"
    board.write_text("(kicad_pcb)\n", encoding="utf-8")
    assert kc.run_drc(Path("kicad-cli"), board)["status"] == "pass"
    dru = tmp_path / "b.kicad_dru"
    dru.write_text('(version 1)\n(rule "hv" (constraint clearance '
                   '(min 0.5MM))\n  (condition "A.NetName == \'HV\'"))\n',
                   encoding="utf-8")
    found[:] = RAW_DRC["violations"][:1]
    rep = kc.run_drc(Path("kicad-cli"), board)
    assert rep["status"] == "violations" and len(rep["violations"]) == 2
    assert rep["violations"][1]["check"] == "track_width"
    row = rep["violations"][0]
    assert all(key in row for key in kc.SCHEMA_KEYS)
    assert row["check"] == "rules_file_ignored" and row["severity"] == "error"
    assert "b.kicad_dru" in row["msg"] and "0.5MM" in row["msg"]
    g = {"tool": "drc", "fail_severities": ["error"], "max_count": 0}
    assert gate.evaluate("drc", g, rep)["status"] == "fail"
    found.clear()
    dru.write_text('(version 1)\n(rule "hv" (constraint clearance '
                   '(min 20mil)))\n', encoding="utf-8")
    assert kc.run_drc(Path("kicad-cli"), board)["status"] == "pass"



def test_drc_warns_on_a_rule_that_needs_b_on_one_item(monkeypatch, tmp_path):
    """A custom track_width rule whose condition needs B. never fires in
    KiCad and DRC says nothing (#1581 item 4): run_drc puts a
    rule_never_matches warning first; a file KiCad drops whole gets only its
    rules_file_ignored error."""
    monkeypatch.setattr(kc, "_run_json_report", lambda cli, args, pcb: {
        "coordinate_units": "mm", "violations": []})
    board = tmp_path / "b.kicad_pcb"
    board.write_text("(kicad_pcb)\n", encoding="utf-8")
    dru = tmp_path / "b.kicad_dru"
    dru.write_text('(version 1)\n(rule "w" (constraint track_width '
                   '(min 0.3mm))\n  (condition "A.NetName == \'VIN\' && '
                   'B.NetName == \'GND\'"))\n', encoding="utf-8")
    rep = kc.run_drc(Path("kicad-cli"), board)
    assert [v["check"] for v in rep["violations"]] == ["rule_never_matches"]
    row = rep["violations"][0]
    assert all(key in row for key in kc.SCHEMA_KEYS)
    assert row["severity"] == "warning" and '"w"' in row["msg"]
    g = {"tool": "drc", "fail_severities": ["error"], "max_count": 0}
    assert gate.evaluate("drc", g, rep)["status"] == "pass"
    dru.write_text(dru.read_text(encoding="utf-8").replace("0.3mm", "0.3MM"),
                   encoding="utf-8")
    rep = kc.run_drc(Path("kicad-cli"), board)
    assert [v["check"] for v in rep["violations"]] == ["rules_file_ignored"]
    dru.write_text('(version 1)\n(rule "w" (constraint track_width '
                   '(min 0.3mm))\n  (condition "A.NetName == \'VIN\'"))\n',
                   encoding="utf-8")
    assert kc.run_drc(Path("kicad-cli"), board)["status"] == "pass"


def test_drc_probe_flags_a_rule_with_no_hit(monkeypatch, tmp_path):
    """#2003: drc-probe runs DRC on a scratch copy whose rules are raised
    past the board, credits each hit to the rule its message names, gives
    the gap rule left without a hit one wide run, and warns rule_cannot_fire
    for a rule with none. The board's own files are never written."""
    seen = {}

    def fake(cli, args, pcb):
        seen["pcb"] = pcb
        seen.setdefault("dru", pcb.with_suffix(".kicad_dru").read_text("utf-8"))
        seen["last"] = pcb.with_suffix(".kicad_dru").read_text("utf-8")
        return {"coordinate_units": "mm", "violations": [{
            "type": "track_width", "severity": "error",
            "description": "Track width (rule 'live' min width 10.1000 mm; "
                           "actual 0.2500 mm)",
            "items": [{"description": "Track [GND] on F.Cu, length 3 mm",
                       "pos": {"x": 1, "y": 2}}]}, {
            "type": "clearance", "severity": "error",
            "description": "Clearance violation (rule 'live_not' min 1 mm)",
            "items": []}]}
    monkeypatch.setattr(kc, "_run_json_report", fake)
    board = tmp_path / "b.kicad_pcb"
    board.write_text("(kicad_pcb)\n", encoding="utf-8")
    dru = tmp_path / "b.kicad_dru"
    src = ('(version 1)\n(rule "live" (constraint track_width (min 0.1mm)))'
           '\n(rule "dead" (constraint clearance (min 0.2mm))\n'
           '  (condition "A.NetName == \'NO_SUCH_NET\'"))\n')
    dru.write_text(src, encoding="utf-8")
    rep = kc.run_drc_probe(Path("kicad-cli"), board)
    assert seen["pcb"].parent != tmp_path and "(min 10.1mm)" in seen["dru"]
    assert dru.read_text(encoding="utf-8") == src
    assert [(r["rule"], r["hits"]) for r in rep["rules"]] == [
        ("live", 1), ("dead", 0)]
    assert rep["rules"][0]["kinds"] == {"Track": 1}
    assert rep["fired"] == 1 and rep["status"] == "violations"
    assert [v["check"] for v in rep["violations"]] == ["rule_cannot_fire"]
    row = rep["violations"][0]
    assert all(key in row for key in kc.SCHEMA_KEYS)
    assert row["severity"] == "warning" and '"dead"' in row["msg"]
    assert [r["gap_mm"] for r in rep["runs"]] == [1.0, kc.PROBE_WIDE_GAP_MM]
    assert "(min 25.2mm)" in seen["last"] and "min 25.2 mm" in row["msg"]
    dru.write_text(src.replace("0.1mm", "0.1MM"), encoding="utf-8")
    rep = kc.run_drc_probe(Path("kicad-cli"), board)
    assert [v["check"] for v in rep["violations"]] == ["rules_file_ignored"]
    dru.unlink()
    rep = kc.run_drc_probe(Path("kicad-cli"), board)
    assert rep["status"] == "pass" and "no b.kicad_dru" in \
        rep["nothing_to_judge"]


def test_drc_probe_reruns_past_kicads_report_cap(monkeypatch, tmp_path):
    """KiCad stops a check at about 200 hits, so one rule's 199 track_width
    rows can hide another's: the probe puts the rule that fired back and
    runs DRC again, and "b" is proven on the second run."""
    runs = []

    def row(rule):
        return {"type": "track_width", "severity": "error",
                "description": f"Track width (rule '{rule}' min width 10 mm;"
                               " actual 0.2 mm)", "items": []}

    def fake(cli, args, pcb):
        dru = pcb.with_suffix(".kicad_dru").read_text("utf-8")
        runs.append(dru)
        if '"a" (constraint track_width (min 10.2mm))' in dru:
            return {"violations": [row("a")] * 199}
        return {"violations": [row("b")]}
    monkeypatch.setattr(kc, "_run_json_report", fake)
    board = tmp_path / "b.kicad_pcb"
    board.write_text("(kicad_pcb)\n", encoding="utf-8")
    (tmp_path / "b.kicad_dru").write_text(
        '(version 1)\n(rule "b" (constraint track_width (min 0.3mm)))\n'
        '(rule "a" (constraint track_width (min 0.2mm)))\n', encoding="utf-8")
    rep = kc.run_drc_probe(Path("kicad-cli"), board)
    assert len(runs) == 2 and '"a" (constraint track_width (min 0.2mm))' \
        in runs[1]
    assert {r["rule"]: (r["hits"], r["run"]) for r in rep["rules"]} == {
        "a": (199, 1), "b": (1, 2)}
    assert rep["status"] == "pass" and rep["violations"] == []
    assert rep["runs"][0]["checks_at_cap"] == ["track_width"]


def test_drc_probe_takes_a_floor_its_stricter_later_rules_cover(monkeypatch,
                                                                tmp_path):
    """The fab's 0.1 mm floor has no condition and a later 0.2 mm rule
    applies everywhere, so KiCad never names the floor. Whatever a later rule
    takes is held to more than the floor, so nothing gets past it: covered,
    not dead. Any later rule that asks less brings the warning back."""
    def fake(cli, args, pcb):
        dru = pcb.with_suffix(".kicad_dru").read_text("utf-8")
        hit = '"wide" (constraint clearance (min 1.2mm))' in dru
        return {"violations": [{
            "type": "clearance", "severity": "error",
            "description": "Clearance violation (rule 'wide' clearance "
                           "1.2000 mm; actual 0.3000 mm)",
            "items": []}] if hit else []}
    monkeypatch.setattr(kc, "_run_json_report", fake)
    board = tmp_path / "b.kicad_pcb"
    board.write_text("(kicad_pcb)\n", encoding="utf-8")
    floor = '(rule "floor" (constraint clearance (min 0.1mm)))\n'
    wide = '(rule "wide" (constraint clearance (min 0.2mm)))\n'

    def dead(*forms):
        (tmp_path / "b.kicad_dru").write_text(
            "(version 1)\n" + "".join(forms), encoding="utf-8")
        rep = kc.run_drc_probe(Path("kicad-cli"), board)
        return ([v["msg"].split('"')[1] for v in rep["violations"]],
                {r["rule"]: r.get("covered_by") for r in rep["rules"]})
    assert dead(floor, wide) == ([], {"floor": ["wide"], "wide": None})
    # a condition on the floor: it may match nothing, so it stays reported
    on_vin = floor.replace("mm)))", "mm)) (condition \"A.NetName == 'VIN'\"))")
    assert dead(on_vin, wide)[0] == ["floor"]
    # the same for a floor on one layer
    assert dead(floor.replace('"floor"', '"floor" (layer "F.Cu")'),
                wide)[0] == ["floor"]
    # a later rule asks less, asks nothing, or reports nothing
    for loose in ('(rule "loose" (constraint clearance (min 0.05mm)))\n',
                  '(rule "loose" (constraint clearance (opt 0.3mm)))\n',
                  '(rule "loose" (severity ignore) (constraint clearance '
                  '(min 0.2mm)))\n',
                  '(rule "loose" (severity warning) (constraint clearance '
                  '(min 0.2mm)))\n'):
        assert "floor" in dead(floor, wide, loose)[0], loose
    # nothing after it fired, or the stricter rule comes first
    assert "floor" in dead(floor, wide.replace("0.2mm", "0.3mm"))[0]
    assert dead(wide, floor)[0] == ["floor"]
    # a second constraint nothing later covers
    assert dead(floor.replace("mm)))", "mm)) (constraint hole_clearance "
                              "(min 0.1mm)))"), wide)[0] == ["floor"]


def test_drc_probe_widens_the_gap_for_nets_that_sit_apart(monkeypatch,
                                                         tmp_path):
    """A clearance rule between two nets 2 mm apart gets no hit at +1 mm,
    yet it is live: the probe runs it once more at +PROBE_WIDE_GAP_MM and it
    fires there, so no warning. A width rule left unproven gets no wide run."""
    runs = []

    def fake(cli, args, pcb):
        dru = pcb.with_suffix(".kicad_dru").read_text("utf-8")
        runs.append(dru)
        if '"hv" (constraint clearance (min 25.635mm))' in dru:
            return {"violations": [{
                "type": "clearance", "severity": "error",
                "description": "Clearance violation (rule 'hv' clearance "
                               "25.6350 mm; actual 2.0000 mm)",
                "items": []}]}
        return {"violations": []}
    monkeypatch.setattr(kc, "_run_json_report", fake)
    board = tmp_path / "b.kicad_pcb"
    board.write_text("(kicad_pcb)\n", encoding="utf-8")
    dru = tmp_path / "b.kicad_dru"
    dru.write_text('(version 1)\n(rule "hv" (constraint clearance '
                   '(min 0.635mm))\n  (condition "A.NetName == \'HV\' && '
                   'B.NetName == \'RTN\'"))\n', encoding="utf-8")
    rep = kc.run_drc_probe(Path("kicad-cli"), board)
    assert len(runs) == 2 and rep["status"] == "pass", rep["runs"]
    assert {r["rule"]: (r["hits"], r["run"]) for r in rep["rules"]} == {
        "hv": (1, 2)}
    dru.write_text('(version 1)\n(rule "w" (constraint track_width '
                   '(min 0.2mm))\n  (condition "A.NetName == \'NONE\'"))\n',
                   encoding="utf-8")
    runs.clear()
    rep = kc.run_drc_probe(Path("kicad-cli"), board)
    assert len(runs) == 1
    assert [v["check"] for v in rep["violations"]] == ["rule_cannot_fire"]


def _fp_sym(ref, fp, extra=""):
    return (f'  (symbol (lib_id "Device:R") (at 0 0 0) (unit 1){extra}\n'
            f'    (property "Reference" "{ref}" (at 0 0 0))\n'
            f'    (property "Value" "x (1%)" (at 0 0 0))\n'
            f'    (property "Footprint" "{fp}" (at 0 0 0))\n  )\n')


def _fp_project(tmp_path):
    """A project with its own fp-lib-table (mine -> ${KIPRJMOD}/lib, gone ->
    a missing dir), a stock root with Resistor_SMD, and a sub-sheet."""
    stock = tmp_path / "stock"
    (stock / "Resistor_SMD.pretty").mkdir(parents=True)
    (stock / "Resistor_SMD.pretty" / "R_0603.kicad_mod").write_text("(footprint)")
    proj = tmp_path / "p"
    (proj / "lib" / "mine.pretty").mkdir(parents=True)
    (proj / "lib" / "mine.pretty" / "SOT23.kicad_mod").write_text("(footprint)")
    (proj / "fp-lib-table").write_text(
        '(fp_lib_table\n  (version 7)\n'
        '  (lib (name "mine")(type "KiCad")(uri "${KIPRJMOD}/lib/mine.pretty")'
        '(options "")(descr ""))\n'
        '  (lib (name "gone")(type "KiCad")(uri "${KIPRJMOD}/nowhere.pretty")'
        '(options "")(descr ""))\n)\n')
    (proj / "sub.kicad_sch").write_text(
        "(kicad_sch (version 20250114)\n"
        + _fp_sym("R9", "Resistor_SMD:R_0805") + ")\n")
    (proj / "p.kicad_sch").write_text(
        "(kicad_sch (version 20250114)\n"
        '  (lib_symbols (symbol "Device:R" (property "Footprint" "bad:x" (at 0 0 0))))\n'
        + _fp_sym("R1", "Resistor_SMD:R_0603")
        + _fp_sym("U1", "mine:SOT23")
        + _fp_sym("R2", "")
        + _fp_sym("#PWR01", "nolib:x")
        + _fp_sym("TP1", "nolib:x", "\n    (on_board no)")
        + _fp_sym("R3", "R_0603")
        + _fp_sym("R4", "nolib:R_0603")
        + _fp_sym("R5", "gone:R_0603")
        + _fp_sym("R6", "mine:SOT23-5")
        + '  (sheet (at 0 0) (size 10 10)\n'
          '    (property "Sheetname" "S" (at 0 0 0))\n'
          '    (property "Sheetfile" "sub.kicad_sch" (at 0 0 0))\n  )\n'
          ')\n')
    return proj / "p.kicad_sch", stock


def test_footprint_link_rows_name_each_unresolved_symbol(tmp_path):
    """#1607: a Footprint field that no library resolves is an ERC error
    row, project table first, then KiCad's stock libraries; empty fields,
    power symbols and on_board-no symbols are left out, and sub-sheets are
    read. The lib_symbols cache is not a placed symbol."""
    sch, stock = _fp_project(tmp_path)
    rows = kc.footprint_link_rows(sch, stock=stock)
    why = {r["refs"][0]: r["msg"] for r in rows}
    assert sorted(why) == ["R3", "R4", "R5", "R6", "R9"]
    assert "names no library" in why["R3"]
    assert "library nolib is in neither" in why["R4"]
    assert "library gone points at" in why["R5"] and "does not exist" in why["R5"]
    assert "library mine has no footprint SOT23-5" in why["R6"]
    assert "(sheet sub.kicad_sch)" in why["R9"] and "R_0805" in why["R9"]
    for r in rows:
        assert all(key in r for key in kc.SCHEMA_KEYS)
        assert r["check"] == "footprint_link_unresolved"
        assert r["severity"] == "error" and r["source"] == "erc"


def test_run_erc_fails_on_an_unresolved_footprint(monkeypatch, tmp_path):
    """run_erc puts the rows ahead of what kicad-cli found, skips a ref
    KiCad's own footprint_link_issues already names, and leaves them out
    with footprint_links=False (the bench's library-less fixtures)."""
    sch, stock = _fp_project(tmp_path)
    monkeypatch.setattr(kc, "_stock_fp_root", lambda: stock)
    found = [{"type": "footprint_link_issues", "severity": "error",
              "description": "Footprint link issue",
              "items": [{"description": "Symbol R4 [R]", "pos": {"x": 0, "y": 0}}]}]
    monkeypatch.setattr(kc, "_run_json_report", lambda cli, args, f: {
        "coordinate_units": "mm", "sheets": [{"path": "/", "violations": found}]})
    rep = kc.run_erc(Path("kicad-cli"), sch)
    checks = [(v["check"], v["refs"]) for v in rep["violations"]]
    assert ("footprint_link_issues", ["R4"]) in checks
    ours = [r for c, r in checks if c == "footprint_link_unresolved"]
    assert sorted(r[0] for r in ours) == ["R3", "R5", "R6", "R9"]
    g = {"tool": "erc", "fail_severities": ["error"], "max_count": 0}
    assert gate.evaluate("erc", g, rep)["status"] == "fail"
    found.clear()
    off = kc.run_erc(Path("kicad-cli"), sch, footprint_links=False)
    assert off["status"] == "pass" and off["violations"] == []


def test_drc_routed_gate_refuses_stale_fills(tmp_path):
    """A board with an unfilled zone exits 2 with a stale-fill message
    instead of being graded (offline: the preflight runs before kicad-cli
    resolution)."""
    board = tmp_path / "stale.kicad_pcb"
    board.write_text("""(kicad_pcb (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user)) (setup)
  (gr_rect (start 0 0) (end 20 10) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
  (zone (net "GND") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))))
""", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "gate.py"), "--gate", "drc_routed",
         str(board)], capture_output=True, text=True, encoding="utf-8",
        errors="replace")
    assert proc.returncode == 2
    payload = json.loads(proc.stdout)
    assert payload["status"] == "error"
    assert "stale" in payload["error"]
    assert "--refill" in payload["error"]


# ------------------------------------------------------------- waivers (T6)

def _wv(check=None, kind=None, net=None, refs=None,
        reason="pkg-internal gap", approved="H4 2026-08-06"):
    w = {"reason": reason, "approved": approved}
    if check:
        w["check"] = check
    if kind:
        w["kind"] = kind
    if net:
        w["net"] = net
    if refs:
        w["refs"] = refs
    return w


def _creep(net="V48_RTN", refs=("U22",), sev="error"):
    return {"check": "check_creepage", "kind": "creepage", "severity": sev,
            "net": net, "refs": list(refs), "pos": [1.0, 1.0],
            "msg": "x", "source": "check_creepage"}


def test_waiver_matching_passes_gate():
    g = {"tool": "verify", "fail_severities": ["error"], "max_count": 0}
    report = _report([_creep()])
    res = gate.evaluate("verify", g, report,
                        waivers=[_wv(kind="creepage", net="V48_RTN")])
    assert res["status"] == "pass"
    assert res["failing_count"] == 0
    assert res["waived_count"] == 1
    assert res["waived"][0]["net"] == "V48_RTN"


def test_waiver_nonmatching_still_fails():
    g = {"tool": "verify", "fail_severities": ["error"], "max_count": 0}
    report = _report([_creep(), _creep(net="+48V_SW")])
    res = gate.evaluate("verify", g, report,
                        waivers=[_wv(kind="creepage", net="V48_RTN")])
    assert res["status"] == "fail"               # +48V_SW is not waived
    assert res["failing_count"] == 1 and res["waived_count"] == 1
    assert res["failing"][0]["net"] == "+48V_SW"


def test_waiver_refs_subset_matching():
    w = _wv(kind="creepage", net="V48_RTN", refs=["U22", "U1"])
    assert gate.waiver_matches(w, _creep(refs=("U22",)))
    assert gate.waiver_matches(w, _creep(refs=("U22", "U1")))
    assert not gate.waiver_matches(w, _creep(refs=("U22", "U9")))
    # check-keyed waivers match on check OR source
    w2 = _wv(check="check_creepage", net="V48_RTN")
    assert gate.waiver_matches(w2, _creep())
    assert not gate.waiver_matches(_wv(kind="corridor_void", net="V48_RTN"),
                                   _creep())


def test_waiver_without_reason_is_refused(tmp_path):
    """load_waivers passes the entry through; evaluate refuses it by index."""
    f = tmp_path / "verify-waivers.json"
    report = {"violations": [_creep()], "counts": {"total": 1}}
    gdef = {"fail_severities": ["error"], "max_count": 0}
    for entry, says in (
            ({"kind": "creepage", "net": "X", "reason": "", "approved": "H4"},
             "reason"),
            ({"net": "X", "reason": "r", "approved": "H4"}, "check")):
        f.write_text(json.dumps({"waivers": [entry]}), encoding="utf-8")
        res = gate.evaluate("g", gdef, report, waivers=gate.load_waivers(f))
        assert [b["index"] for b in res["waivers_invalid"]] == [0]
        assert says in res["waivers_invalid"][0]["problems"][0]


def test_waivers_cli_exit_codes(tmp_path):
    """--report + --waivers end to end: waived residual -> exit 0; a waiver
    missing `approved` waives nothing -> exit 1; a file that isn't JSON ->
    exit 2. The report must be a VALID stamped
    verify_all report since U2 (gate.py --report validation, codex C4)."""
    board = tmp_path / "x.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    report = tmp_path / "r.json"
    report.write_text(json.dumps(checklib.stamp(
        {"script": "verify_all", "board": board.name, "status": "violations",
         "checks": {}, "violations": [_creep()],
         "counts": {"total": 1}}, board)), encoding="utf-8")
    wv = tmp_path / "w.json"
    wv.write_text(json.dumps({"waivers": [
        {"kind": "creepage", "net": "V48_RTN", "reason": "TI SOIC-8 land",
         "approved": "H4 2026-08-06"}]}), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "gate.py"), "--gate", "verify",
         "--report", str(report), "--waivers", str(wv)],
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert proc.returncode == 0, proc.stdout
    assert json.loads(proc.stdout)["waived_count"] == 1
    wv.write_text(json.dumps({"waivers": [
        {"kind": "creepage", "net": "V48_RTN", "reason": "r"}]}),
        encoding="utf-8")
    proc2 = subprocess.run(
        [sys.executable, str(SCRIPTS / "gate.py"), "--gate", "verify",
         "--report", str(report), "--waivers", str(wv)],
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert proc2.returncode == 1
    res = json.loads(proc2.stdout)
    assert res["waived_count"] == 0
    assert [b["index"] for b in res["waivers_invalid"]] == [0]
    wv.write_text("{broken", encoding="utf-8")
    proc3 = subprocess.run(
        [sys.executable, str(SCRIPTS / "gate.py"), "--gate", "verify",
         "--report", str(report), "--waivers", str(wv)],
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert proc3.returncode == 2
    assert "Traceback" not in proc3.stdout + proc3.stderr


# ------------------------------------------------------- git-commit helper

def _tmp_repo(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()

    def git(*a):
        return subprocess.run(["git", *a], cwd=repo, capture_output=True,
                              text=True)
    assert git("init").returncode == 0
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    return repo, git


def test_git_commit_on_pass(tmp_path):
    """U2 (codex C4): a commit needs a boards/<name>/ scope - unscoped and
    non-boards invocations refuse; a scoped one commits."""
    repo, git = _tmp_repo(tmp_path)
    (repo / "a.txt").write_text("hi", encoding="utf-8")
    res = gate.git_commit_on_pass("gate erc pass", repo)     # no input at all
    assert res["committed"] is False and res["ok"] is False
    assert "boards/<name>" in res["reason"]
    ws = repo / "boards" / "foo"
    ws.mkdir(parents=True)
    board = ws / "foo.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    res = gate.git_commit_on_pass("gate erc pass", repo, input_file=board)
    assert res["committed"] is True and res["commit"] and res["ok"] is True
    # nothing left to commit INSIDE the scope -> clean skip, not an error
    res2 = gate.git_commit_on_pass("noop", repo, input_file=board)
    assert res2["committed"] is False and res2["ok"] is True
    assert "nothing to commit" in res2["reason"]


def test_git_commit_scoped_to_workspace(tmp_path):
    """T6 (ladder row 59): a boards/<name>/ input scopes staging to that
    workspace; a parallel session's dirty file stays OUT of the gate commit
    and is reported, not swept."""
    repo, git = _tmp_repo(tmp_path)
    ws = repo / "boards" / "foo" / "kicad"
    ws.mkdir(parents=True)
    board = ws / "foo.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    (ws / "constraints.json").write_text("{}", encoding="utf-8")
    (repo / "scratch.txt").write_text("parallel-session WIP", encoding="utf-8")

    res = gate.git_commit_on_pass("gate verify pass", repo, input_file=board)
    assert res["committed"] is True
    assert res["scope"] == "boards/foo"
    assert res["excluded_dirty"] == ["scratch.txt"]
    shown = git("show", "--name-only", "--format=", "HEAD").stdout
    assert "boards/foo/kicad/foo.kicad_pcb" in shown
    assert "boards/foo/kicad/constraints.json" in shown
    assert "scratch.txt" not in shown
    # the WIP file is still dirty, untouched
    assert "scratch.txt" in git("status", "--porcelain").stdout


def test_git_commit_non_boards_input_always_refused(tmp_path):
    """U2 (codex C4): the -A fallback is GONE. A non-boards input refuses
    the commit even on an otherwise clean tree - a gate commit always needs
    an explicit boards/<name>/ scope."""
    repo, git = _tmp_repo(tmp_path)
    ws = repo / "ws"
    ws.mkdir()
    board = ws / "b.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")

    res = gate.git_commit_on_pass("gate pass", repo, input_file=board)
    assert res["committed"] is False and res["ok"] is False
    assert "boards/<name>" in res["reason"]
    # nothing was staged or committed
    assert git("log", "--oneline").returncode != 0 \
        or not git("log", "--oneline").stdout.strip()


def test_git_commit_workspace_only_outside_dirty(tmp_path):
    """Nothing dirty INSIDE the workspace -> clean skip with the outside
    paths reported."""
    repo, git = _tmp_repo(tmp_path)
    ws = repo / "boards" / "bar"
    ws.mkdir(parents=True)
    board = ws / "bar.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    res = gate.git_commit_on_pass("first", repo, input_file=board)
    assert res["committed"] is True
    (repo / "stray.txt").write_text("x", encoding="utf-8")
    res2 = gate.git_commit_on_pass("noop", repo, input_file=board)
    assert res2["committed"] is False
    assert "inside the workspace" in res2["reason"]
    assert res2["excluded_dirty"] == ["stray.txt"]


# ------------------------------------------------------------------ fixtures

@pytest.fixture(scope="session")
def cli():
    c = env.find_kicad_cli()
    if c is None:
        pytest.skip("kicad-cli not installed")
    return c


SEG_RE = re.compile(
    r"\(segment\s+\(start (-?[\d.]+) (-?[\d.]+)\)\s+"
    r"\(end (-?[\d.]+) (-?[\d.]+)\)\s+\(width ([\d.]+)")


@pytest.fixture
def seeded_drc_board(tmp_path):
    """Copy golden blinky2, narrow its first track segment below the 0.127 mm
    floor -> a deterministic track_width DRC error. Returns (pcb_path, bbox)
    where bbox is the narrowed segment's extent for coordinate verification."""
    src = GOLDEN / "blinky2"
    pcb = tmp_path / "blinky2.kicad_pcb"
    shutil.copy(src / "blinky2.kicad_pcb", pcb)
    shutil.copy(src / "blinky2.kicad_pro", tmp_path / "blinky2.kicad_pro")
    text = pcb.read_text(encoding="utf-8")
    m = SEG_RE.search(text)
    assert m, "no track segment found in golden"
    sx, sy, ex, ey = (float(m.group(i)) for i in range(1, 5))
    patched = text[:m.start(5)] + "0.05" + text[m.end(5):]
    pcb.write_text(patched, encoding="utf-8")
    bbox = (min(sx, ex), min(sy, ey), max(sx, ex), max(sy, ey))
    return pcb, bbox


# ----------------------------------------------------------- smoke: wrappers

@pytest.mark.smoke
@pytest.mark.parametrize("board", BOARDS)
def test_kc_erc_clean_on_goldens(cli, board):
    r = kc.run_erc(cli, GOLDEN / board / f"{board}.kicad_sch")
    assert r["status"] == "pass", r["violations"]
    assert r["counts"]["total"] == 0


@pytest.mark.smoke
@pytest.mark.parametrize("board", BOARDS)
def test_kc_drc_clean_on_goldens(cli, board):
    r = kc.run_drc(cli, GOLDEN / board / f"{board}.kicad_pcb", parity=True,
                   all_track_errors=True)
    assert r["status"] == "pass", r["violations"]
    assert r["counts"]["total"] == 0
    # normalized schema present even when empty
    assert r["units"] == "mm"


# --------------------------------------------------- smoke: gates on goldens

@pytest.mark.smoke
@pytest.mark.parametrize("board", BOARDS)
def test_gate_erc_passes_goldens(cli, board):
    gates = gate.load_gates(GATES_YAML)
    report = kc.run_erc(cli, GOLDEN / board / f"{board}.kicad_sch")
    assert gate.evaluate("erc", gates["erc"], report)["status"] == "pass"


@pytest.mark.smoke
@pytest.mark.parametrize("board", BOARDS)
def test_gate_drc_routed_passes_goldens(cli, board):
    gates = gate.load_gates(GATES_YAML)
    report = gate.run_report_for_gate(gates["drc_routed"],
                                      GOLDEN / board / f"{board}.kicad_pcb")
    assert gate.evaluate("drc_routed", gates["drc_routed"], report)["status"] == "pass"


# ------------------------------------- smoke: THE acceptance - seeded failure

@pytest.mark.smoke
def test_seeded_drc_violation_fails_gate_with_coords(cli, seeded_drc_board):
    pcb, (x0, y0, x1, y1) = seeded_drc_board
    gates = gate.load_gates(GATES_YAML)
    report = gate.run_report_for_gate(gates["drc"], pcb)
    res = gate.evaluate("drc", gates["drc"], report)
    assert res["status"] == "fail"
    tw = [v for v in res["failing"] if v["check"] == "track_width"]
    assert len(tw) == 1, res["failing"]
    px, py = tw[0]["pos"]
    tol = 0.01
    assert x0 - tol <= px <= x1 + tol and y0 - tol <= py <= y1 + tol, (
        f"violation pos {px},{py} not on narrowed segment bbox {x0,y0,x1,y1}")


@pytest.mark.smoke
def test_gate_cli_exit_codes(cli, seeded_drc_board):
    """The literal acceptance: gate.py exits 1 on the seeded violation, 0 on
    the clean golden schematic."""
    pcb, _ = seeded_drc_board
    gate_py = SCRIPTS / "gate.py"

    fail = subprocess.run(
        [sys.executable, str(gate_py), "--gate", "drc", str(pcb)],
        capture_output=True, text=True, cwd=REPO)
    assert fail.returncode == 1, fail.stderr
    assert json.loads(fail.stdout)["status"] == "fail"

    ok = subprocess.run(
        [sys.executable, str(gate_py), "--gate", "erc",
         str(GOLDEN / "blinky2" / "blinky2.kicad_sch")],
        capture_output=True, text=True, cwd=REPO)
    assert ok.returncode == 0, ok.stderr


# ---------------------------------------------------- smoke: export wrappers

@pytest.mark.smoke
def test_drc_probe_on_a_routed_board(cli, tmp_path):
    """#2003 on real kicad-cli: a width rule for every track fires once
    raised; a clearance rule on a net the board doesn't have can't, and is
    the one rule_cannot_fire warning."""
    src = GOLDEN / "blinky2"
    pcb = tmp_path / "blinky2.kicad_pcb"
    shutil.copy(src / "blinky2.kicad_pcb", pcb)
    shutil.copy(src / "blinky2.kicad_pro", tmp_path / "blinky2.kicad_pro")
    (tmp_path / "blinky2.kicad_dru").write_text(
        '(version 1)\n'
        '(rule "all_tracks" (constraint track_width (min 0.1mm))\n'
        "  (condition \"A.Type == 'track'\"))\n"
        '(rule "no_such_net" (constraint clearance (min 0.2mm))\n'
        "  (condition \"A.NetName == 'NO_SUCH_NET'\"))\n",
        encoding="utf-8")
    rep = kc.run_drc_probe(cli, pcb)
    hits = {r["rule"]: r["hits"] for r in rep["rules"]}
    assert hits["all_tracks"] > 0 and hits["no_such_net"] == 0, rep["rules"]
    assert [v["check"] for v in rep["violations"]] == ["rule_cannot_fire"]
    assert '"no_such_net"' in rep["violations"][0]["msg"]


@pytest.mark.smoke
def test_kc_export_wrappers(cli, tmp_path):
    pcb = GOLDEN / "blinky2" / "blinky2.kicad_pcb"
    sch = GOLDEN / "blinky2" / "blinky2.kicad_sch"

    net = kc.export_netlist(cli, sch, tmp_path / "nl.net")
    assert net["status"] == "pass" and net["outputs"]

    pos = kc.export_pos(cli, pcb, tmp_path / "pos.csv", units="mm")
    assert pos["status"] == "pass"
    # confirm mm not inches: a board-space coordinate is tens of mm, ~1 in inches
    rows = (tmp_path / "pos.csv").read_text(encoding="utf-8").splitlines()[1:]
    xs = [abs(float(r.split(",")[3].strip('"'))) for r in rows if r]
    assert max(xs) > 25, "pos coordinates look like inches, not mm"


@pytest.mark.smoke
def test_render_wrapper_multiview(cli, tmp_path):
    import render
    pcb = GOLDEN / "blinky2" / "blinky2.kicad_pcb"
    r = render.render_views(pcb, ["top", "iso"], tmp_path, width=400,
                            height=300, quality="basic")
    assert r["status"] == "pass"
    assert {o["view"] for o in r["outputs"]} == {"top", "iso"}
    for o in r["outputs"]:
        assert Path(o["path"]).exists()


def _fake_loaders(root: Path) -> Path:
    d = root / "usr" / "lib" / "x86_64-linux-gnu" / "kicad" / "plugins" / "3d"
    d.mkdir(parents=True)
    (d / "libs3d_plugin_vrml.so").write_bytes(b"")
    return d


def test_render_env_sets_appdir_for_user_prefix(tmp_path, monkeypatch):
    # KiCad unpacked into a user prefix: loaders live under <prefix>/usr/lib,
    # which kicad-cli only searches with APPDIR=<prefix>.
    monkeypatch.setattr(kc.sys, "platform", "linux")
    monkeypatch.setattr(kc, "_SYS_ROOT", tmp_path / "sysroot")
    monkeypatch.delenv("APPDIR", raising=False)
    prefix = tmp_path / "kicad10"
    _fake_loaders(prefix)
    (prefix / "bin").mkdir()
    env_, err = kc.render_env(prefix / "bin" / "kicad-cli")
    assert err == "" and env_["APPDIR"] == str(prefix)


def test_render_env_inherits_when_system_has_loaders(tmp_path, monkeypatch):
    monkeypatch.setattr(kc.sys, "platform", "linux")
    monkeypatch.setattr(kc, "_SYS_ROOT", tmp_path / "sysroot")
    monkeypatch.delenv("APPDIR", raising=False)
    _fake_loaders(tmp_path / "sysroot")
    assert kc.render_env(Path("/usr/bin/kicad-cli")) == (None, "")


def test_render_env_points_an_unpacked_kicad_at_its_own_models(tmp_path, monkeypatch):
    # KiCad unpacked into a user prefix finds its own models through APPDIR;
    # model_audit looked in /usr/share/kicad, so models_missing listed parts
    # that were in the picture and render.py's edge views wrote "no 3D model
    # in this picture" across them
    monkeypatch.setattr(kc.sys, "platform", "linux")
    monkeypatch.setattr(kc, "_SYS_ROOT", tmp_path / "sysroot")
    monkeypatch.delenv("APPDIR", raising=False)
    for v in kc.MODEL_VARS:
        monkeypatch.delenv(v, raising=False)
    prefix = tmp_path / "kicad10"
    _fake_loaders(prefix)
    (prefix / "bin").mkdir()
    cli = prefix / "bin" / "kicad-cli"
    monkeypatch.setattr(kc.env, "kicad_installs", lambda: [])
    env_, err = kc.render_env(cli)                # no library beside it
    assert err == "" and not set(kc.MODEL_VARS) & set(env_)
    stock = prefix / "share" / "kicad" / "3dmodels"
    stock.mkdir(parents=True)
    (stock / "H.step").write_text("", encoding="utf-8")
    env_, err = kc.render_env(cli)
    assert err == "" and env_["APPDIR"] == str(prefix)
    assert {env_[v] for v in kc.MODEL_VARS} == {str(stock)}
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text('(kicad_pcb (footprint "H" (model "${KICAD10_3DMODEL_DIR}/H.step")))',
                   encoding="utf-8")
    assert kc.model_audit(pcb, env_)["missing"] == []
    # one that is set stays as it is
    monkeypatch.setenv("KICAD10_3DMODEL_DIR", "/mine")
    env_, _ = kc.render_env(cli)
    assert env_["KICAD10_3DMODEL_DIR"] == "/mine"
    assert env_["KICAD9_3DMODEL_DIR"] == str(stock)


def test_render_env_leaves_a_system_kicads_models_to_it(tmp_path, monkeypatch):
    # it finds them itself, or where its own settings say
    monkeypatch.setattr(kc.sys, "platform", "linux")
    monkeypatch.setattr(kc, "_SYS_ROOT", tmp_path / "sysroot")
    monkeypatch.delenv("APPDIR", raising=False)
    for v in kc.MODEL_VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr(kc.env, "kicad_installs", lambda: [])
    _fake_loaders(tmp_path / "sysroot")
    (tmp_path / "sysroot" / "usr" / "share" / "kicad" / "3dmodels").mkdir(parents=True)
    assert kc.render_env(tmp_path / "sysroot" / "usr" / "bin" / "kicad-cli") == (None, "")


def test_render_env_errors_without_loaders(tmp_path, monkeypatch):
    # no loaders anywhere: the render would be bare, so render_png refuses
    monkeypatch.setattr(kc.sys, "platform", "linux")
    monkeypatch.setattr(kc, "_SYS_ROOT", tmp_path / "sysroot")
    monkeypatch.delenv("APPDIR", raising=False)
    cli = tmp_path / "bare" / "bin" / "kicad-cli"
    env_, err = kc.render_env(cli)
    assert env_ is None and "bare board" in err
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text("(kicad_pcb)", encoding="utf-8")
    r = kc.render_png(cli, pcb, tmp_path / "out" / "t.png")
    assert r["status"] == "error" and "bare board" in r["stderr_tail"]


def test_model_audit_lists_only_unresolved(tmp_path):
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "R.wrl").write_text("", encoding="utf-8")
    (tmp_path / "stock").mkdir()
    (tmp_path / "stock" / "H.step").write_text("", encoding="utf-8")
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (footprint "R" (model "${KIPRJMOD}/lib/R.wrl"))\n'
        ' (footprint "R" (model "lib/R.wrl"))\n'
        ' (footprint "H" (model "${KICAD10_3DMODEL_DIR}/H.step"))\n'
        ' (footprint "U" (model "/nowhere/U.wrl"))\n'
        ' (footprint "C" (model "${UNSET_VAR}/C.wrl")))', encoding="utf-8")
    a = kc.model_audit(pcb, {"KICAD10_3DMODEL_DIR": str(tmp_path / "stock")})
    assert a["referenced"] == 5
    assert a["missing"] == ["${UNSET_VAR}/C.wrl", "/nowhere/U.wrl"]


def _moved_models_ws(tmp_path: Path) -> Path:
    """boards/<b>/kicad/b.kicad_pcb whose R model points into a checkout
    that is gone, while boards/<b>/lib/aiee.3dshapes still has it."""
    ws = tmp_path / "ws"
    lib = ws / "lib" / "aiee.3dshapes"
    lib.mkdir(parents=True)
    for n in ("R0603.wrl", "C0603.wrl"):
        (lib / n).write_text("", encoding="utf-8")
    (ws / "kicad").mkdir()
    pcb = ws / "kicad" / "b.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (footprint "R" (model "/gone/wt/lib/aiee.3dshapes/R0603.wrl"))\n'
        ' (footprint "C" (model "${KIPRJMOD}/../lib/aiee.3dshapes/C0603.wrl"))\n'
        ' (footprint "U" (model "/nowhere/U.wrl")))', encoding="utf-8")
    return pcb


def test_model_relink_points_moved_models_at_workspace_lib(tmp_path):
    pcb = _moved_models_ws(tmp_path)
    before = pcb.read_bytes()
    text, relinked = kc.model_relink(pcb, {})
    lib = (tmp_path / "ws" / "lib" / "aiee.3dshapes").resolve()
    assert relinked == {"/gone/wt/lib/aiee.3dshapes/R0603.wrl":
                        str(lib / "R0603.wrl")}
    # every resolvable path goes absolute, so the copy renders from any dir;
    # an unresolvable one stays as written
    assert f'(model "{lib / "R0603.wrl"}")' in text
    assert f'(model "{lib / "C0603.wrl"}")' in text
    assert '(model "/nowhere/U.wrl")' in text
    assert pcb.read_bytes() == before
    (tmp_path / "ok.kicad_pcb").write_text(
        '(kicad_pcb (footprint "U" (model "/nowhere/U.wrl")))', encoding="utf-8")
    assert kc.model_relink(tmp_path / "ok.kicad_pcb", {}) == (None, {})


def test_render_png_renders_a_relinked_copy(tmp_path, monkeypatch):
    # the board file is never written; kicad-cli gets a temp copy that is
    # gone after the render
    pcb = _moved_models_ws(tmp_path)
    before = pcb.read_bytes()
    seen = {}

    def fake_cli(cli, args, timeout=0, env=None):
        src = Path(args[-1])
        seen["src"], seen["text"] = src, src.read_text(encoding="utf-8")
        Path(args[args.index("-o") + 1]).write_bytes(b"png")
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(kc, "render_env", lambda cli: (None, ""))
    monkeypatch.setattr(kc, "run_cli", fake_cli)
    out = tmp_path / "out" / "b_top.png"
    r = kc.render_png(Path("kicad-cli"), pcb, out)
    assert r["status"] == "pass" and r["input"] == str(pcb)
    assert seen["src"] != pcb and not seen["src"].exists()
    assert "/gone/" not in seen["text"]
    assert r["models_relinked"] == ["/gone/wt/lib/aiee.3dshapes/R0603.wrl"]
    assert r["models_missing"] == ["/nowhere/U.wrl"]
    assert pcb.read_bytes() == before
    assert [p.name for p in out.parent.iterdir()] == ["b_top.png"]


# ---------------------------------------- #2130: pale shells clip to white

_SHELL = ("Shape { appearance Appearance { material Material { "
          "diffuseColor 0.851 0.851 0.851 specularColor 0.4 0.4 0.4 "
          "ambientIntensity 0.851 } } }\n")


def test_tone_pale_dims_only_near_white_materials():
    assert "diffuseColor 0.58 0.58 0.58 specularColor 0.4 0.4 0.4" in kc.tone_pale(_SHELL)
    # a tinted white keeps its tint; gold, black and plain grey stay as painted
    assert kc.tone_pale("diffuseColor 1.0 1.0 0.8") == "diffuseColor 0.58 0.58 0.464"
    for keep in ("diffuseColor 0.949 0.761 0.18", "diffuseColor 0.25 0.25 0.25",
                 "diffuseColor 0.58 0.58 0.58", "diffuseColor 0.6 0.9 0.9"):
        assert kc.tone_pale(keep) == keep
    assert kc.tone_pale(kc.tone_pale(_SHELL)) == kc.tone_pale(_SHELL)


def test_render_png_draws_pale_models_from_dimmed_copies(tmp_path, monkeypatch):
    pcb = _moved_models_ws(tmp_path)
    lib = tmp_path / "ws" / "lib" / "aiee.3dshapes"
    (lib / "C0603.wrl").write_text(_SHELL, encoding="utf-8")
    pcb.with_suffix(".kicad_pro").write_text("{}", encoding="utf-8")
    before = pcb.read_bytes()
    seen = {}

    def fake_cli(cli, args, timeout=0, env=None):
        src = Path(args[-1])
        seen["text"] = src.read_text(encoding="utf-8")
        seen["pro"] = src.with_suffix(".kicad_pro").is_file()
        m = re.search(r'model "([^"]*C0603\.wrl)"', seen["text"])
        seen["wrl"] = Path(m.group(1)).read_text(encoding="utf-8")
        Path(args[args.index("-o") + 1]).write_bytes(b"png")
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(kc, "render_env", lambda cli: (None, ""))
    monkeypatch.setattr(kc, "run_cli", fake_cli)
    out = tmp_path / "out" / "b_top.png"
    r = kc.render_png(Path("kicad-cli"), pcb, out)
    assert r["status"] == "pass" and r["models_toned"] == 1
    assert "diffuseColor 0.58 0.58 0.58" in seen["wrl"]
    assert seen["pro"]                     # the silkscreen's ${VARS} still resolve
    assert f'(model "{(lib / "R0603.wrl").resolve()}")' in seen["text"]  # relinked too
    # the board and its library are never written, and the copies are gone
    assert pcb.read_bytes() == before
    assert (lib / "C0603.wrl").read_text(encoding="utf-8") == _SHELL
    assert [p.name for p in out.parent.iterdir()] == ["b_top.png"]


def test_model_tone_leaves_a_board_without_pale_models_as_it_is(tmp_path):
    pcb = _moved_models_ws(tmp_path)       # its .wrl files are empty
    assert kc.model_tone(pcb, None, {}, tmp_path) == (None, 0)
    # one the reader can't decode (a gzipped .wrl) is drawn as it is
    lib = tmp_path / "ws" / "lib" / "aiee.3dshapes"
    (lib / "C0603.wrl").write_bytes(b"\x1f\x8b\x08\xff\xfe")
    assert kc.model_tone(pcb, None, {}, tmp_path) == (None, 0)


# ---------------------------------------- #1649: interim drc vs unconnected

# A placed, unrouted board: every pad-to-pad connection is open (KiCad's
# default severity for unconnected_items is error) and the only other
# findings are silk warnings. No courtyard, clearance or parity errors.
RAW_PLACED_UNROUTED = {
    "coordinate_units": "mm",
    "violations": [
        {"type": "silk_overlap", "severity": "warning",
         "description": "Silkscreen overlap",
         "items": [{"description": "Reference field of R1 on F.Silkscreen",
                    "pos": {"x": 10.0, "y": 10.0}, "uuid": "s1"}]},
    ],
    "unconnected_items": [
        {"type": "unconnected_items", "severity": "error",
         "description": "Missing connection",
         "items": [{"description": f"Pad 1 [/N{i}] of R{i} on F.Cu",
                    "pos": {"x": 10.0 + i, "y": 12.0}, "uuid": f"p{i}a"},
                   {"description": f"Pad 2 [/N{i}] of C{i} on F.Cu",
                    "pos": {"x": 10.0 + i, "y": 15.0}, "uuid": f"p{i}b"}]}
        for i in range(1, 6)
    ],
    "schematic_parity": [],
}


def _real_gates():
    return yaml.safe_load(GATES_YAML.read_text(encoding="utf-8"))["gates"]


def test_interim_drc_passes_placed_unrouted_board():
    """#1649: the P6 drc gate's comment says a placed-unrouted board's
    unconnected items don't fail it, but KiCad grades them error. The gate
    ignores the unconnected source; drc_routed still fails on them."""
    gates = _real_gates()
    report = _report(kc.parse_drc_data(RAW_PLACED_UNROUTED))
    res = gate.evaluate("drc", gates["drc"], report)
    assert res["status"] == "pass", res["failing"]
    assert res["ignored_count"] == 5 and res["ignored"] == {"unconnected": 5}
    assert res["warnings_count"] == 1              # the silk warning
    routed = gate.evaluate("drc_routed", gates["drc_routed"], report)
    assert routed["status"] == "fail"
    assert sum(v["source"] == "unconnected" for v in routed["failing"]) == 5
    assert "ignored" not in routed


def test_interim_drc_still_fails_real_errors_and_parity():
    """Ignoring unconnected doesn't blind the interim gate: a clearance
    error and a parity error on the same unrouted board still fail it."""
    gates = _real_gates()
    report = _report(kc.parse_drc_data(RAW_DRC))
    res = gate.evaluate("drc", gates["drc"], report)
    assert res["status"] == "fail"
    assert sorted(v["source"] for v in res["failing"]) == ["drc", "parity"]
    assert res["ignored"] == {"unconnected": 1}


# ------------------------------- #2086: the made-up net name of an open pin

def _parity(msg, item):
    return {"type": "net_conflict", "severity": "warning", "description": msg,
            "items": [{"description": item, "pos": {"x": 1.0, "y": 2.0}, "uuid": "p"}]}


def _wants(net, pad):
    return _parity(f"Pad missing net given by schematic ({net})", pad)


REFUSED = "No corresponding pin found in schematic"


def _routed_gate(kicad, *rows):
    data = {"coordinate_units": "mm", "violations": [], "unconnected_items": [],
            "schematic_parity": list(rows)}
    report = {**_report(kc.parse_drc_data(data)), "kicad_version": kicad}
    return gate.evaluate("drc_routed", _real_gates()["drc_routed"], report)


@pytest.mark.parametrize("net, pad", [
    ("unconnected-(J1-DP1-PadA6)", "Pad A6 [<no net>] of J1 on F.Cu"),
    ("unconnected-(J2-Pad5)", "Pad 5 [<no net>] of J2 on F.Cu"),      # a pin with no name
    ("unconnected-(U2-PB3/PB4/PB5/PB6-Pad20)", "Pad 20 [<no net>] of U2 on F.Cu"),
    ("unconnected-(U1A-PC14-OSC32_IN-Pad3)", "Pad 3 [<no net>] of U1 on F.Cu"),  # unit A of U1
    ("unconnected-(K1-NO(2)-Pad4)", "PTH pad 4 [<no net>] of K1"),
])
def test_a_bare_pad_on_an_open_pin_is_no_finding(net, pad):
    """KiCad 10.0.8 on asks for the open pin's own made-up name on the pad;
    10.0.6 refuses it. One board has to pass both."""
    res = _routed_gate("10.0.9", _wants(net, pad))
    assert res["status"] == "pass", res["failing"]
    assert res["ignored"] == {"open pin names": 1} and res["ignored_count"] == 1
    named = _routed_gate("10.0.6", _parity(REFUSED, pad.replace("<no net>", net)))
    assert named["status"] == "pass", named["failing"]


@pytest.mark.parametrize("kicad, row", [
    # the schematic joins the pin to something and the pad has nothing
    ("10.0.9", _wants("/SDA", "Pad 5 [<no net>] of J2 on F.Cu")),
    ("10.0.9", _wants("Net-(J2-Pad5)", "Pad 5 [<no net>] of J2 on F.Cu")),
    # the schematic leaves the pin open and the pad is wired
    ("10.0.9", _wants("unconnected-(J2-Pad5)", "Pad 5 [GND] of J2 on F.Cu")),
    ("10.0.6", _parity(REFUSED, "Pad 5 [GND] of J2 on F.Cu")),
    # another pin's name, or another part's
    ("10.0.9", _wants("unconnected-(J2-Pad6)", "Pad 5 [<no net>] of J2 on F.Cu")),
    ("10.0.9", _wants("unconnected-(J2-Pad15)", "Pad 5 [<no net>] of J2 on F.Cu")),
    ("10.0.9", _wants("unconnected-(J21-Pad5)", "Pad 5 [<no net>] of J2 on F.Cu")),
    ("10.0.6", _parity(REFUSED, "Pad 5 [unconnected-(J3-Pad5)] of J2 on F.Cu")),
    # after 10.0.6 a refused name says the schematic has no such pin
    ("10.0.9", _parity(REFUSED, "Pad 5 [unconnected-(J2-Pad5)] of J2 on F.Cu")),
    (None, _parity(REFUSED, "Pad 5 [unconnected-(J2-Pad5)] of J2 on F.Cu")),
    # an open pin with no pad at all (PCB-0015-A's U3)
    ("10.0.9", _parity("No pad found for pin 5 in schematic", "Footprint U3")),
])
def test_every_other_parity_row_still_fails(kicad, row):
    open_pin = _wants("unconnected-(J1-DP1-PadA6)", "Pad A6 [<no net>] of J1 on F.Cu")
    res = _routed_gate(kicad, open_pin, row)
    assert res["status"] == "fail"
    assert [v["msg"] for v in res["failing"]] == [row["description"]]
    assert res["ignored"] == {"open pin names": 1}


def test_open_pin_names_shown_in_summary():
    res = _routed_gate("10.0.9", _wants("unconnected-(J2-Pad5)",
                                        "Pad 5 [<no net>] of J2 on F.Cu"))
    text = "\n".join(gate.summary_lines(res, None, ""))
    assert "1 open pin names not graded by this gate" in text


def test_ignored_sources_shown_in_summary():
    gates = _real_gates()
    report = _report(kc.parse_drc_data(RAW_PLACED_UNROUTED))
    res = gate.evaluate("drc", gates["drc"], report)
    text = "\n".join(gate.summary_lines(res, None, ""))
    assert "5 unconnected not graded by this gate" in text

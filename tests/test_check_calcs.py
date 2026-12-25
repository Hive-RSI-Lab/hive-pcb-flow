"""check_calcs: the pcb-flow adapter over eng/ledger.py (D3 calc gate).

A small buck netlist (TPS54331 data sheet example values) and its
design/calcs.yaml: clean passes, a planted drifted R6 fails, a part with no
entry fails, supply caps and DNP parts need no calc, no ledger has nothing
to judge."""
import json
import sys
from pathlib import Path

import pytest
import yaml

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import check_calcs  # noqa: E402

PARTS = [  # ref, value, nets, dnp
    ("U1", "TPS54331", [("VIN", "power_in"), ("GND", "power_in"),
                        ("SW", "output"), ("FB", "input"), ("SS", "input")],
     False),
    ("L1", "6.8uH", [("SW", "passive"), ("+3V3", "passive")], False),
    ("R5", "10.2k", [("+3V3", "passive"), ("FB", "passive")], False),
    ("R6", "3.24k", [("FB", "passive"), ("GND", "passive")], False),
    ("C1", "47uF", [("+3V3", "passive"), ("GND", "passive")], False),
    ("C2", "100nF", [("VIN", "passive"), ("GND", "passive")], False),
    ("C5", "10nF", [("SS", "passive"), ("GND", "passive")], False),
    ("R9", "0R", [("SW", "passive"), ("TP", "passive")], False),
    ("R10", "1k", [("FB", "passive"), ("TP", "passive")], True),
]

LEDGER = {
    "schema": "eng-ledger/1",
    "subject": "buck-3v3",
    "entries": [
        {"id": "l-main", "req": "3.3 V 3 A from 28 V, ripple <= 40 %",
         "calc": "buck",
         "args": {"vin_max": 28, "vout": 3.3, "iout": 3, "fsw": "570k",
                  "l": "@L1", "l_derate": 0.8},
         "sets": {"L1": "6.8u"},
         "limits": [{"key": "ripple_frac", "max": 0.4}]},
        {"id": "fb", "req": "Vout 3.3 V +-5 %", "calc": "fb",
         "args": {"vref": 0.8, "r_top": "@R5", "r_bot": "@R6", "vout": 3.3},
         "sets": {"R5": "10.2k",
                  "R6": {"value": "3.24k", "from": "r_bot_for_vout_ohm",
                         "tol": 0.02}},
         "limits": [{"key": "vout_max_v", "max": 3.465},
                    {"key": "vout_min_v", "min": 3.135}]},
        {"id": "ss", "req": "soft start >= 1 ms", "calc": "softstart",
         "args": {"css": "@C5", "iss": "2u", "vref": 0.8},
         "sets": {"C5": "10n"},
         "limits": [{"key": "t_ss_s", "min": 1e-3}]},
        {"id": "bulk", "fixed": {"C1": "47u"},
         "why": "47 uF output cap from the data sheet's typical application"},
    ],
}


def _netlist(parts) -> str:
    comps = []
    nets: dict[str, list] = {}
    for ref, val, pins, dnp in parts:
        prop = ' (property (name "dnp"))' if dnp else ""
        comps.append(f'(comp (ref "{ref}") (value "{val}") '
                     f'(footprint "x:y"){prop})')
        for i, (net, ptype) in enumerate(pins, 1):
            ptype, _, func = ptype.partition(":")  # "passive:AVDD"
            fn = f' (pinfunction "{func}")' if func else ""
            nets.setdefault(net, []).append(
                f'(node (ref "{ref}") (pin "{i}"){fn} (pintype "{ptype}"))')
    netblk = " ".join(f'(net (code "{i}") (name "{n}") {" ".join(nd)})'
                      for i, (n, nd) in enumerate(nets.items(), 1))
    return (f'(export (version "E") (components {" ".join(comps)}) '
            f'(nets {netblk}))\n')


@pytest.fixture
def board(tmp_path):
    def make(parts=PARTS, ledger=LEDGER):
        (tmp_path / "b.kicad_pcb").write_text("(kicad_pcb)\n")
        (tmp_path / "b.net").write_text(_netlist(parts))
        if ledger is not None:
            (tmp_path / "design").mkdir(exist_ok=True)
            (tmp_path / "design" / "calcs.yaml").write_text(
                yaml.safe_dump(ledger))
        return tmp_path / "b.kicad_pcb"
    return make


def _run(pcb):
    payload, _ = check_calcs.run(["--pcb", str(pcb)])
    return payload


def errs(p):
    return sorted((v["kind"], v["target"]) for v in p["violations"]
                  if v["severity"] == "error")


def test_clean_board_passes(board):
    p = _run(board())
    assert p["status"] == "pass", json.dumps(p["violations"], indent=1)
    s = p["summary"]
    # L1 R5 R6 C5 need a calc and C1 (bulk, 47 uF) a fixed entry; C2 is a
    # 100 nF supply cap, R9 is 0R, R10 DNP
    assert s["required"] == 5 and s["backed_by_calc"] == 4
    assert s["min_margin"] > 0


def test_planted_drift_fails(board):
    parts = [(r, "3.6k" if r == "R6" else v, n, d) for r, v, n, d in PARTS]
    p = _run(board(parts))
    assert p["status"] == "violations"
    assert ("value_drift", "R6") in errs(p)
    assert all(v["refs"] == ["R6"] for v in p["violations"]
               if v["kind"] == "value_drift")


def test_value_with_no_calc_fails(board):
    led = dict(LEDGER, entries=[e for e in LEDGER["entries"]
                                if e["id"] != "ss"])
    assert ("value_missing", "C5") in errs(_run(board(ledger=led)))


def test_negative_margin_and_override(board):
    led = yaml.safe_load(yaml.safe_dump(LEDGER))
    led["entries"][2]["limits"] = [{"key": "t_ss_s", "min": 10e-3}]
    assert ("margin_negative", None) in errs(_run(board(ledger=led)))
    led["entries"][2].update(decision="override", override_keys=["t_ss_s"],
                             reason="the load tolerates a 4 ms ramp; "
                                    "checked on the bench brief")
    p = _run(board(ledger=led))
    assert p["status"] == "pass" and errs(p) == []    # info: exit 0
    assert [v["kind"] for v in p["violations"]] == ["margin_negative"]
    assert p["violations"][0]["severity"] == "info"


@pytest.mark.parametrize("text,amps", [
    ("0.5A", 0.5), ("500mA", 0.5), ("1.1A 6V", 1.1), ("2A/63V", 2.0),
    ("0.5", 0.5), ("MF-MSMF050-2", None), ("", None), (None, None)])
def test_a_fuse_value_is_read_in_amperes(text, amps):
    assert check_calcs._value("F1", text) == amps


def test_only_a_fuse_is_read_in_amperes():
    """"10A" on a resistor or a bead is not its value."""
    assert check_calcs._value("R1", "10A") is None
    assert check_calcs._value("FB1", "3A") is None


def test_a_fuse_entry_is_judged_against_the_schematic(board):
    parts = [*PARTS, ("F1", "0.5A", [("VIN", "passive"), ("VBUS", "passive")],
                      False)]

    def led(amps):
        return dict(LEDGER, entries=[*LEDGER["entries"], {
            "id": "fuse", "fixed": {"F1": amps},
            "why": "0.3 A load, derated to 60 % of the fuse's rating"}])
    p = _run(board(parts, led("0.5A")))
    assert p["status"] == "pass", json.dumps(p["violations"], indent=1)
    assert ("value_drift", "F1") in errs(_run(board(parts, led("1A"))))


def test_no_ledger_has_nothing_to_judge(board):
    p = _run(board(ledger=None))
    assert p["status"] == "pass" and "nothing_to_judge" in p
    pcb = board(ledger=None)
    p, _ = check_calcs.run(["--pcb", str(pcb), "--require-ledger"])
    assert [v["kind"] for v in p["violations"]] == ["ledger_missing"]
    assert p["status"] == "violations" and "C1" in p["violations"][0]["refs"]


def test_unreadable_value_warns(board):
    parts = PARTS + [("R11", "see note", [("FB", "passive"),
                                          ("GND", "passive")], False)]
    p = _run(board(parts))
    assert sorted((v["kind"], v["severity"]) for v in p["violations"]) == [
        ("value_missing", "error"), ("value_unreadable", "warning")]
    assert errs(p) == [("value_missing", "R11")]


def test_unreadable_value_on_a_set_part_is_drift(board):
    """only errors fail, so an unreadable value must still be an error
    when an entry sets that part (here a fixed: one)"""
    parts = [p if p[0] != "C1" else ("C1", "TBD", p[2], False)
             for p in PARTS]
    p = _run(board(parts))
    assert ("value_drift", "C1") in errs(p) and p["status"] == "violations"


def test_warning_only_passes_with_exit_0(board, tmp_path):
    led = yaml.safe_load(yaml.safe_dump(LEDGER))
    led["entries"][0]["result"] = {"ripple_frac": 0.01}     # stale record
    pcb = board(ledger=led)
    out = tmp_path / "r.json"
    assert check_calcs.main(["--pcb", str(pcb), "--out", str(out)]) == 0
    p = json.loads(out.read_text())
    assert p["status"] == "pass" and errs(p) == []
    assert [v["severity"] for v in p["violations"]] == ["warning"]


def test_bulk_and_signal_caps_need_a_calc(board):
    parts = PARTS + [
        ("C20", "10uF", [("+3V3", "passive"), ("GND", "passive")], False),
        ("C21", "100nF", [("+5V", "passive"), ("GND", "passive")], False),
        ("C22", "100nF", [("VBAT_SENSE", "passive"), ("GND", "passive")],
         False)]
    e = errs(_run(board(parts)))
    assert ("value_missing", "C20") in e and ("value_missing", "C22") in e
    assert ("value_missing", "C21") not in e


def test_decoupling_json_caps_need_no_calc(board, tmp_path):
    """A listed cap from ground to the supply pin its association names
    (here a passive-typed AVDD pin on an unnamed net) needs no calc."""
    parts = PARTS + [
        ("U2", "ADC", [("N7", "passive:AVDD"), ("GND", "power_in")], False),
        ("C7", "1uF", [("N7", "passive"), ("GND", "passive")], False)]
    pcb = board(parts)
    assert ("value_missing", "C7") in errs(_run(pcb))
    dec = tmp_path / "decoupling.json"
    dec.write_text(json.dumps({"associations": [
        {"cap": "C7", "ic": "U2", "pin": "1"}]}))
    p, _ = check_calcs.run(["--pcb", str(pcb), "--decoupling", str(dec)])
    assert p["status"] == "pass"


@pytest.mark.parametrize("pins, assoc", [
    # feedforward cap across SW and FB: not to ground
    ([("SW", "passive"), ("FB", "passive")], {"ic": "U1", "pin": "3"}),
    # soft-start cap: ground to an input pin, not a supply pin
    ([("SS", "passive"), ("GND", "passive")], {"ic": "U1", "pin": "5"}),
    # no ic + pin: the listing alone
    ([("N8", "passive"), ("GND", "passive")], {"rail": "N8"}),
])
def test_a_listing_the_netlist_does_not_bear_out_exempts_nothing(
        board, tmp_path, pins, assoc):
    """decoupling.json is the agent's own claim: a cap it lists that is not
    a supply decoupler (an RC, soft-start or feedforward cap) still needs
    its calc entry."""
    pcb = board(PARTS + [("C7", "1nF", pins, False)])
    dec = tmp_path / "decoupling.json"
    dec.write_text(json.dumps({"associations": [{"cap": "C7", **assoc}]}))
    p, _ = check_calcs.run(["--pcb", str(pcb), "--decoupling", str(dec)])
    assert ("value_missing", "C7") in errs(p)


def test_schematic_stage_netlist_only_finds_workspace_ledger(tmp_path):
    """P4 has no board yet: --netlist kicad/top.net finds the workspace's
    design/calcs.yaml one level up; the planted drift still fails."""
    (tmp_path / "kicad").mkdir()
    (tmp_path / "design").mkdir()
    (tmp_path / "design" / "calcs.yaml").write_text(yaml.safe_dump(LEDGER))
    net = tmp_path / "kicad" / "top.net"
    net.write_text(_netlist(PARTS))
    p, _ = check_calcs.run(["--netlist", str(net)])
    assert p["status"] == "pass" and p["summary"]["backed_by_calc"] == 4
    net.write_text(_netlist([(r, "3.6k" if r == "R6" else v, n, d)
                             for r, v, n, d in PARTS]))
    p, _ = check_calcs.run(["--netlist", str(net)])
    assert ("value_drift", "R6") in errs(p)
    with pytest.raises(check_calcs.checklib.CheckError):
        check_calcs.run([])


def test_parallel_writers_ledger_parts_are_joined(board):
    """Each schematic sheet keeps its own design/calcs.d/<sheet>.yaml; the
    gate joins them with calcs.yaml (also when --ledger names calcs.yaml)."""
    main = dict(LEDGER, entries=LEDGER["entries"][:2])
    pcb = board(ledger=main)
    d = pcb.parent / "design"
    assert ("value_missing", "C5") in errs(_run(pcb))
    (d / "calcs.d").mkdir()
    (d / "calcs.d" / "power.yaml").write_text(yaml.safe_dump(
        {"schema": "eng-ledger/1", "entries": LEDGER["entries"][2:]}))
    p = _run(pcb)
    assert p["status"] == "pass" and len(p["ledger"]) == 2
    p, _ = check_calcs.run(["--pcb", str(pcb), "--ledger",
                            str(d / "calcs.yaml")])
    assert p["status"] == "pass"


def test_golden_mutant_fires_and_the_golden_is_quiet():
    """manifest.d/check_calcs.yaml's mutant: the committed usbbuck4 copy
    with its ledger drifts on L1 alone; the golden (no ledger) has nothing
    to judge, and with --require-ledger says the ledger is missing."""
    golden = SCRIPTS.parent / "tests" / "golden"
    pcb = golden / "mutants" / "calcs-drift-inductor" / "usbbuck4.kicad_pcb"
    p = _run(pcb)
    assert errs(p) == [("value_drift", "L1")]
    assert p["summary"]["missing"] == 0
    net = golden / "netlist" / "usbbuck4.net"
    p, _ = check_calcs.run(["--netlist", str(net)])
    assert p["status"] == "pass" and "nothing_to_judge" in p
    p, _ = check_calcs.run(["--netlist", str(net), "--require-ledger"])
    assert errs(p) == [("ledger_missing", None)]


def test_a_listed_bulk_cap_still_needs_a_calc(board, tmp_path):
    """decoupling.json exempts a cap of at most 1 uF; a 22 uF one listed
    there is bulk and still needs its entry."""
    parts = PARTS + [("C7", "22uF", [("SW", "passive"), ("FB", "passive")],
                      False)]
    pcb = board(parts)
    dec = tmp_path / "decoupling.json"
    dec.write_text(json.dumps({"associations": [{"cap": "C7"}]}))
    p, _ = check_calcs.run(["--pcb", str(pcb), "--decoupling", str(dec)])
    assert ("value_missing", "C7") in errs(p)


def test_an_explicit_empty_ledger_is_an_error(board, tmp_path):
    pcb = board()
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(check_calcs.checklib.CheckError):
        check_calcs.run(["--pcb", str(pcb), "--ledger", str(empty)])


def test_fixed_values_drift(board):
    led = yaml.safe_load(yaml.safe_dump(LEDGER))
    led["entries"][3]["fixed"] = {"C1": "47u"}
    assert _run(board(ledger=led))["status"] == "pass"
    parts = [(r, "22uF" if r == "C1" else v, n, d) for r, v, n, d in PARTS]
    assert errs(_run(board(parts, led))) == [("value_drift", "C1")]


def test_the_mutant_ledger_is_quiet_on_its_own_inductor(tmp_path):
    """The quiet twin: the mutant's ledger with L1 back at the golden's
    value passes against the golden netlist, so only the drift fires."""
    golden = SCRIPTS.parent / "tests" / "golden"
    led = yaml.safe_load((golden / "mutants" / "calcs-drift-inductor"
                          / "design" / "calcs.yaml").read_text())
    net = golden / "netlist" / "usbbuck4.net"
    l1 = check_calcs.parse_netlist(net)["components"]["L1"]["value"]
    for e in led["entries"]:
        if "L1" in (e.get("sets") or {}):
            e["sets"]["L1"] = l1
    (tmp_path / "calcs.yaml").write_text(yaml.safe_dump(led))
    p, _ = check_calcs.run(["--netlist", str(net), "--ledger",
                            str(tmp_path / "calcs.yaml")])
    assert errs(p) == [], json.dumps(p["violations"], indent=1)

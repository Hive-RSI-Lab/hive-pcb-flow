"""sim_blocks.py: a schematic's blocks found, simulated and reported.

One small synthetic board holds one block of each kind the script finds: a
TPS54302 buck to +5V, an AP2112 LDO from it to +3V3 (so the two sequence),
an OPA1678 non-inverting stage biased off a mid-rail divider, and an SMAJ12A
on the 12 V input. The report is checked for what the bench reads (coverage
and the per-block status), for a stage gain the network fixes exactly, and
for the rule that a failed margin is a finding with exit code 0. The runs
need the KiCad-bundled ngspice (bin/pcb-flow test exports it); they skip
elsewhere.
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import sim_blocks  # noqa: E402
from lib import env, mlcc  # noqa: E402
from eng.sim import models  # noqa: E402
from test_sim_board import write_net  # noqa: E402

needs_ngspice = pytest.mark.skipif(env.find_ngspice_dll() is None,
                                   reason="no ngspice shared library")

BOARD = [
    ("J1", "Barrel_Jack", "BarrelJack", {"1": ("+12V", ""), "2": ("GND", "")}),
    ("D1", "SMAJ12A", "D_SMA", {"1": ("+12V", "K"), "2": ("GND", "A")}),
    ("C1", "10uF 25V", "C_1206_3216Metric", {"1": ("+12V", ""),
                                             "2": ("GND", "")}),
    ("U1", "TPS54302", "SOT-23-6", {"1": ("GND", "GND"), "2": ("/SW", "SW"),
                                    "3": ("+12V", "VIN"), "4": ("/FB", "FB"),
                                    "5": ("+12V", "EN"),
                                    "6": ("/BST", "BOOT")}),
    ("C2", "100nF", "C_0402_1005Metric", {"1": ("/BST", ""), "2": ("/SW", "")}),
    ("L1", "10uH", "L_1210", {"1": ("/SW", ""), "2": ("+5V", "")}),
    ("C3", "22uF 10V", "C_0805_2012Metric", {"1": ("+5V", ""),
                                             "2": ("GND", "")}),
    ("R1", "100k", "R_0402_1005Metric", {"1": ("+5V", ""), "2": ("/FB", "")}),
    ("R2", "13.7k", "R_0402_1005Metric", {"1": ("/FB", ""), "2": ("GND", "")}),
    ("U2", "AP2112K-3.3", "SOT-23-5", {"1": ("+5V", "VIN"),
                                       "2": ("GND", "GND"),
                                       "3": ("+5V", "EN"),
                                       "5": ("+3V3", "VOUT")}),
    ("C4", "1uF", "C_0402_1005Metric", {"1": ("+3V3", ""), "2": ("GND", "")}),
    ("U3", "OPA1678", "SOIC-8", {"1": ("/AOUT", "OUT"), "2": ("/AFB", "-IN"),
                                 "3": ("/AIN", "+IN"), "4": ("GND", "V-"),
                                 "8": ("+5V", "V+")}),
    ("R3", "10k", "R_0402_1005Metric", {"1": ("/AOUT", ""), "2": ("/AFB", "")}),
    ("R4", "10k", "R_0402_1005Metric", {"1": ("/AFB", ""), "2": ("/VMID", "")}),
    ("R5", "1k", "R_0402_1005Metric", {"1": ("/SIG", ""), "2": ("/AIN", "")}),
    ("C5", "1nF", "C_0402_1005Metric", {"1": ("/AIN", ""), "2": ("/VMID", "")}),
    ("R6", "10k", "R_0402_1005Metric", {"1": ("+5V", ""), "2": ("/VMID", "")}),
    ("R7", "10k", "R_0402_1005Metric", {"1": ("/VMID", ""), "2": ("GND", "")}),
    ("J2", "Conn_01x02", "PinHeader_1x02", {"1": ("/SIG", ""),
                                            "2": ("GND", "")}),
    ("J3", "Conn_01x02", "PinHeader_1x02", {"1": ("/AOUT", ""),
                                            "2": ("GND", "")}),
]


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    ws = tmp_path_factory.mktemp("ws")
    (ws / "net").mkdir()
    net = write_net(ws / "net" / "syn.net", BOARD)
    cons = ws / "constraints.json"  # J1 is fed over a cable that gets a surge
    cons.write_text(json.dumps({"surge": {"ports": {
        "J1": {"kind": "dc_power", "cable_m": 40}}}}))
    rc = sim_blocks.main(["--net", str(net), "--no-fetch", "--workers", "4",
                          "--constraints", str(cons),
                          "--model-cache", str(ws / "models")])
    out = ws / "reports" / "sim_blocks.json"
    return rc, json.loads(out.read_text()), ws


@needs_ngspice
def test_every_kind_found_and_run(report):
    rc, rep, ws = report
    assert rep["schema"] == "pcb-flow/sim-blocks/1"
    ids = {b["id"]: b for b in rep["blocks"]}
    assert set(ids) == {"reg:U1:+5V", "reg:U2:+3V3", "stage:U3:/AOUT",
                        "prot:D1:+12V", "seq:+12V"}
    # the LDO's load step under its limit is reported, never a pass
    ldo = ids.pop("reg:U2:+3V3")
    assert ldo["status"] == "reported"
    assert {c["measure"] for c in ldo["reported_checks"]} == {
        "step_dip", "step_ovs"}
    assert all(b["status"] in ("pass", "finding") for b in ids.values())
    assert rep["coverage"] == {"blocks": 5, "simulated": 5, "judged": 5,
                               "skipped": 0, "ratio": 1.0}
    # every deck is on disk for review, none left in the report
    assert all("decks" not in b for b in rep["blocks"])
    assert (ws / "reports" / "sim_blocks" / "reg_U1_+5V.loop.cir").is_file()


@needs_ngspice
def test_values_the_network_fixes(report):
    _, rep, _ = report
    ids = {b["id"]: b["nominal"] for b in rep["blocks"]}
    # gain 1 + R3 / (R4 + R6||R7): the divider's 5k is in the -IN leg
    assert ids["stage:U3:/AOUT"]["ac_gain_db"] == pytest.approx(
        20 * math.log10(1 + 10 / 15), abs=0.02)
    # TPS54302 0.596 V reference through 100k / 13.7k
    assert ids["reg:U1:+5V"]["vout_ss"] == pytest.approx(
        0.596 * (1 + 100 / 13.7), rel=0.01)
    assert ids["reg:U2:+3V3"]["vout_ss"] == pytest.approx(3.3, rel=0.01)
    assert 30 < ids["reg:U1:+5V"]["loop_pm_deg"] < 90
    # the LDO comes on at 0.7 of +5V, part way up the buck's own 5 ms ramp
    seq = ids["seq:+12V"]
    assert seq["_5v_rise"] == pytest.approx(0.8 * 5e-3, rel=0.02)
    assert seq["_5v_t10"] < seq["_3v3_t10"] < seq["_3v3_t90"] <= seq["t_all"]


@needs_ngspice
def test_thin_lists_the_passes_the_models_error_could_undo(report):
    _, rep, _ = report
    passed = {(b["id"], c["measure"]): c for b in rep["blocks"]
              for c in b.get("checks") or [] if c["ok"]}
    want = {k for k, c in passed.items() if c.get("thin") is not None}
    assert {(t["block"], t["measure"]) for t in rep.get("thin", [])} == want


@needs_ngspice
def test_a_stated_ripple_limit_is_judged_and_its_room_counted(tmp_path):
    """ripple_pct is the rail's own, and only a rail that states one is
    judged on its ripple."""
    def ripple(pct):
        d = tmp_path / str(pct)
        (d / "net").mkdir(parents=True)
        cons = d / "constraints.json"
        cons.write_text(json.dumps({"power": [
            {"net": "+5V", "voltage": 5, "current_a": 1,
             **({"ripple_pct": pct} if pct else {})}]}))
        sim_blocks.main(["--net", str(write_net(d / "net" / "b.net", BOARD)),
                         "--no-fetch", "--workers", "4", "--constraints",
                         str(cons), "--model-cache", str(d / "models")])
        rep = json.loads((d / "reports" / "sim_blocks.json").read_text())
        b = next(b for b in rep["blocks"] if b["id"] == "reg:U1:+5V")
        return ([c["hi_bound"] for c in b["checks"] + b.get(
                    "reported_checks", []) if c["measure"] == "ripple"],
                [t for t in rep.get("thin", []) if t["measure"] == "ripple"],
                b["nominal"]["ripple"], b["nominal"]["vout_ss"])
    hi, thin, pp, vout = ripple(None)
    assert hi == thin == []
    pct = 100 * pp / vout
    hi, thin, *_ = ripple(round(8 * pct, 2))
    assert hi == [pytest.approx(8 * pp, rel=0.03)] and thin == []
    hi, thin, *_ = ripple(round(2 * pct, 2))
    assert hi == [pytest.approx(2 * pp, rel=0.03)] and len(thin) == 1


@needs_ngspice
def test_a_buck_with_no_known_network_gets_no_phase_margin_verdict(report):
    """The board gives no rc/cc, so the margin is the bench's own design."""
    _, rep, _ = report
    b = next(b for b in rep["blocks"] if b["id"] == "reg:U1:+5V")
    assert not any(c["measure"] == "loop_pm_deg" for c in b["checks"])
    c = next(c for c in b["reported_checks"] if c["measure"] == "loop_pm_deg")
    assert c["ok"] is None and "not the board's" in c["note"]
    gap, = [g for g in b["missing_inputs"] if g["input"] == "rc, cc"]
    assert "don't pick output capacitors" in gap["say"]



@needs_ngspice
def test_a_lone_buck_that_passes_is_judged_though_its_margin_is_not(tmp_path):
    """Its voltage and start-up were judged: "none judged" is untrue."""
    keep = {"J1", "C1", "C2", "L1"}  # no divider: the rail's own volts
    buck = ("U1", "LMR33630A", "SOIC-8", {
        "1": ("GND", "GND"), "2": ("+12V", "VIN"), "3": ("+12V", "EN"),
        "5": ("+5V", "FB"), "7": ("/BST", "BOOT"), "8": ("/SW", "SW")})
    caps = [(f"C{n}", "22uF 25V", "C_1210_3225Metric",
             {"1": ("+5V", ""), "2": ("GND", "")}) for n in range(10, 14)]
    (tmp_path / "net").mkdir()
    net = write_net(tmp_path / "net" / "b.net",
                    [r for r in BOARD if r[0] in keep] + [buck] + caps)
    sim_blocks.main(["--net", str(net), "--no-fetch", "--workers", "2",
                     "--model-cache", str(tmp_path / "models")])
    rep = json.loads((tmp_path / "reports" / "sim_blocks.json").read_text())
    [b] = rep["blocks"]
    assert b["status"] == "reported" and b["checks"]
    assert rep["coverage"]["judged"] == 1
    assert rep["findings"] == [] and rep["status"] == "pass"
    assert {c["measure"] for c in rep["reported"]} == {
        "step_dip", "step_ovs", "loop_pm_deg"}


@pytest.mark.parametrize("res, judged", [
    ({"status": "pass", "checks": [{"ok": True}]}, True),
    ({"status": "finding", "checks": [{"ok": False}]}, True),
    ({"status": "reported", "checks": [{"ok": True}]}, True),
    ({"status": "reported", "checks": []}, False),
    ({"status": "unjudged", "checks": [{"ok": None}]}, False),
    ({"status": "error"}, False),
])
def test_a_block_is_judged_when_a_bound_was(res, judged):
    assert sim_blocks._judged(res) is judged


@needs_ngspice
def test_undecided_lists_the_verdicts_a_missing_input_could_change(report):
    _, rep, _ = report
    want = {(b["id"], g["input"], f["measure"]) for b in rep["blocks"]
            for g in b.get("missing_inputs") or [] for f in g["flips"]}
    got = {(u["block"], u["input"], u["measure"])
           for u in rep.get("undecided", [])}
    assert got == want
    # a board doesn't state the load's edge, so every regulator says so; its
    # sequence has no required order here, so no limit a delay could break
    for b in rep["blocks"]:
        named = " ".join(g["input"] for g in b.get("missing_inputs") or [])
        if b["kind"] == "regulator":
            assert "slew" in named, b["id"]
        if b["kind"] == "sequence":
            assert not named, b["id"]


@needs_ngspice
def test_a_failed_margin_is_a_finding_not_a_veto(report):
    rc, rep, _ = report
    assert rc == 0
    assert rep["status"] == "finding"
    # 0.5 kV behind 2 ohm is ~240 A into a 400 W SMA part
    f = [x for x in rep["findings"] if x["block"] == "prot:D1:+12V"]
    assert any(x["measure"] == "surge_d1_ipk" and x["margin"] < 0 for x in f)
    # a worst-case finding names the corner that set it
    wc = [x for x in rep["findings"] if x["block"] == "reg:U1:+5V"]
    assert wc and all(x.get("worst_at") for x in wc)


@needs_ngspice
def test_missing_vendor_model_is_said(report):
    _, rep, _ = report
    m = {x["ref"]: x for x in rep["models"]}
    assert m["U3"]["status"] in ("missing", "cached", "fetched", "local")
    if m["U3"]["status"] == "missing":
        assert m["U3"]["reason"]
    stage = next(b for b in rep["blocks"] if b["kind"] == "stage")
    assert any("U3" in a for a in stage["assumed"])


@needs_ngspice
def test_vendor_model_stage_reproduces_its_gain(tmp_path):
    """The OPA1678 vendor model (PSpice dialect) at a single-supply stage:
    the source is biased mid-rail, every corner converges (some only on a
    retry) and the gain is the network's. Runs only where the pinned model
    is already cached: the suite does not fetch."""
    cache = models.cache_dir()
    if not (cache / "OPA1678.lib").is_file():
        pytest.skip(f"no cached OPA1678 model in {cache} (set "
                    f"{models.ENV_CACHE})")
    (tmp_path / "net").mkdir()
    net = write_net(tmp_path / "net" / "syn.net", BOARD)
    assert sim_blocks.main(["--net", str(net), "--no-fetch", "--workers",
                            "4", "--model-cache", str(cache)]) == 0
    rep = json.loads((tmp_path / "reports" / "sim_blocks.json").read_text())
    m = {x["ref"]: x for x in rep["models"]}
    assert m["U3"]["status"] == "cached" and m["U3"]["pinned"]
    st = next(b for b in rep["blocks"] if b["kind"] == "stage")
    assert st["nominal"]["ac_gain_db"] == pytest.approx(
        20 * math.log10(1 + 10 / 15), abs=0.05)
    assert not st.get("run_errors") and not st.get("missing_measures")
    assert all(c["min"] is not None for c in st["checks"])


def _stage_board(opamp: str, rail: str) -> list:
    """BOARD with U3 swapped for `opamp`, powered and biased off `rail`."""
    out = []
    for ref, val, fp, pins in BOARD:
        if ref == "U3":
            val, pins = opamp, dict(pins, **{"8": (rail, "V+")})
        elif ref == "R6":
            pins = dict(pins, **{"1": (rail, "")})
        out.append((ref, val, fp, pins))
    return out


# C9 (10 pF across R3) keeps the OPA1612's loop stable: its 40 MHz loop
# crosses where 10 k feedback and ~10 pF of input capacitance already
# take the phase, so without it the stage rings at 10 MHz (next test)
CF = ("C9", "10pF", "C_0402_1005Metric", {"1": ("/AOUT", ""),
                                          "2": ("/AFB", "")})


@needs_ngspice
@pytest.mark.parametrize("opamp,key,extra", [("OPA1612", "OPA1612", [CF]),
                                             ("OPA2134", "OPA134", []),
                                             ("TL072", "TL072", [])])
def test_more_vendor_models_reproduce_the_gain(tmp_path, opamp, key, extra):
    """#1685: the OPA161x, OPAx134 and TL072 vendor models at the same
    stage, on +12V (the TL072's inputs need 4 V above V-, so not +5V):
    the gain is the network's at every corner, with no run error. Runs only
    where the pinned model is already cached: the suite does not fetch."""
    cache = models.cache_dir()
    if not (cache / f"{key}.lib").is_file():
        pytest.skip(f"no cached {key} model in {cache} (set "
                    f"{models.ENV_CACHE})")
    (tmp_path / "net").mkdir()
    net = write_net(tmp_path / "net" / "syn.net",
                    _stage_board(opamp, "+12V") + extra)
    assert sim_blocks.main(["--net", str(net), "--no-fetch", "--workers",
                            "4", "--model-cache", str(cache)]) == 0
    rep = json.loads((tmp_path / "reports" / "sim_blocks.json").read_text())
    m = {x["ref"]: x for x in rep["models"]}
    assert m["U3"]["status"] == "cached" and m["U3"]["pinned"]
    st = next(b for b in rep["blocks"] if b["kind"] == "stage")
    assert st["nominal"]["ac_gain_db"] == pytest.approx(
        20 * math.log10(1 + 10 / 15), abs=0.05)
    assert not st.get("run_errors") and not st.get("missing_measures")
    assert all(c["min"] is not None for c in st["checks"])
    assert [x["source"] for x in st["models"]] == ["vendor"]
    # a real loop (the OPA2134 here has 40 deg, under the 45 deg bound)
    pm = next(c for c in st["checks"] if c["measure"] == "u3_loop_pm_deg")
    assert pm["min"] > 30, pm


@needs_ngspice
def test_fast_vendor_opamp_with_no_feedback_cap_is_a_finding(tmp_path):
    """The same OPA1612 stage without C9: the vendor model rings near
    10 MHz, and the loop check says so (phase margin near 0) instead of
    passing on the pass-band gain."""
    cache = models.cache_dir()
    if not (cache / "OPA1612.lib").is_file():
        pytest.skip(f"no cached OPA1612 model in {cache}")
    (tmp_path / "net").mkdir()
    net = write_net(tmp_path / "net" / "syn.net",
                    _stage_board("OPA1612", "+12V"))
    assert sim_blocks.main(["--net", str(net), "--no-fetch", "--workers",
                            "4", "--model-cache", str(cache)]) == 0
    rep = json.loads((tmp_path / "reports" / "sim_blocks.json").read_text())
    st = next(b for b in rep["blocks"] if b["kind"] == "stage")
    assert not st.get("run_errors")
    pm = next(c for c in st["checks"] if c["measure"] == "u3_loop_pm_deg")
    assert pm["ok"] is False and pm["nom"] < 10, pm
    assert st["status"] == "finding"


@needs_ngspice
def test_board_with_no_blocks(tmp_path):
    (tmp_path / "net").mkdir()
    net = write_net(tmp_path / "net" / "x.net", BOARD[:1])
    assert sim_blocks.main(["--net", str(net), "--no-fetch"]) == 0
    rep = json.loads((tmp_path / "reports" / "sim_blocks.json").read_text())
    assert rep["status"] == "pass"
    assert rep["coverage"]["blocks"] == 0 and rep["coverage"]["ratio"] is None


@needs_ngspice
def test_a_board_whose_every_block_was_skipped_is_no_pass(tmp_path):
    """PCB-0021-A: its boost runs from +SYS, whose voltage nobody declared.
    The report said pass with 0 of 3 regulators simulated."""
    buck = ("U1", "LMR33630A", "SOIC-8", {
        "1": ("GND", "GND"), "2": ("+SYS", "VIN"), "3": ("+SYS", "EN"),
        "5": ("+5V", "FB"), "7": ("/BST", "BOOT"), "8": ("/SW", "SW")})
    (tmp_path / "net").mkdir()
    net = write_net(tmp_path / "net" / "s.net",
                    [r for r in BOARD if r[0] == "L1"] + [buck])
    assert sim_blocks.main(["--net", str(net), "--no-fetch"]) == 0
    rep = json.loads((tmp_path / "reports" / "sim_blocks.json").read_text())
    assert rep["coverage"]["simulated"] == 0 and rep["skipped"]
    [f] = rep["findings"]
    assert rep["status"] == "finding" and f["unjudged"]
    assert f["why"].startswith("1 block(s) found, 0 simulated")


def test_out_pin_into_an_inductor_is_a_buck(tmp_path):
    """LM2596 names its switch pin OUTPUT: with an inductor on it the part
    is a buck to the inductor's far end, not an LDO onto the switch node."""
    sw = [
        ("J1", "Barrel_Jack", "BarrelJack", {"1": ("+12V", ""),
                                            "2": ("GND", "")}),
        ("U1", "LM2596S-5", "TO-263-5", {"1": ("+12V", "VIN"),
                                         "2": ("/VSW", "OUT"),
                                         "3": ("GND", "GND"),
                                         "4": ("+5V", "FB"),
                                         "5": ("GND", "~{ON}/OFF")}),
        ("D1", "SS34", "D_SMA", {"1": ("/VSW", "K"), "2": ("GND", "A")}),
        ("L1", "33uH", "L_1210", {"1": ("/VSW", ""), "2": ("+5V", "")}),
        ("C1", "220uF", "CP_Elec_8x10", {"1": ("+5V", ""),
                                         "2": ("GND", "")}),
    ]
    (tmp_path / "net").mkdir()
    net = write_net(tmp_path / "net" / "b.net", sw)
    board = sim_blocks.sb.load_board(net)
    parts = sim_blocks.sb.load_parts(None, board, [])
    rails = sim_blocks.sb.resolve_rails(board, parts, None, None, {})
    skipped: list = []
    regs = sim_blocks.find_regulators(
        sim_blocks.Board(board, parts, None, rails), skipped)
    assert [(r["ref"], r["topology"], r["out"]) for r in regs] == \
        [("U1", "buck", "+5V")], skipped
    assert regs[0]["p"]["fsw"] == 150e3 and not regs[0].get("gap")



@needs_ngspice
def test_a_buck_starts_up_in_its_own_datasheet_time(report):
    """The TPS54302's soft start is 5 ms, and TI's plot shows 5.4 to 90 %;
    every buck used to come up in 1 ms."""
    _, rep, _ = report
    b = next(b for b in rep["blocks"] if b["id"] == "reg:U1:+5V")
    assert 4e-3 < b["nominal"]["t_start"] < 6e-3
    assert b["models"][0]["model"] == "averaged peak current mode"
    assert "not_checked" not in rep
    said = "; ".join(b["assumed"])
    assert "U1 tss from converter_control.yaml" in said
    assert "tss = 0.001" not in said


def _buck(mpn: str) -> list:
    """BOARD's TPS54302 buck alone, with another chip in its place."""
    keep = {"J1", "C1", "U1", "C2", "L1", "C3", "R1", "R2"}
    return [(r, mpn if r == "U1" else v, fp, pins)
            for r, v, fp, pins in BOARD if r in keep]


@needs_ngspice
def test_a_buck_in_another_control_mode_gets_no_load_step_or_loop(tmp_path):
    """The TPS563201 is D-CAP2: a report called it "averaged peak current
    mode", designed it a compensation network it does not have, and judged a
    load step that TI's plot shows to be another one."""
    fb = {"R1": "54.9k", "R2": "10k"}  # the datasheet's own pair for 5 V
    parts = [(r, fb.get(r, v), fp, pins)
             for r, v, fp, pins in _buck("TPS563201DDCR")]
    (tmp_path / "net").mkdir()
    net = write_net(tmp_path / "net" / "b.net", parts)
    sim_blocks.main(["--net", str(net), "--no-fetch", "--workers", "2",
                     "--model-cache", str(tmp_path / "models")])
    text = (tmp_path / "reports" / "sim_blocks.json").read_text()
    rep = json.loads(text)
    [b] = rep["blocks"]
    judged = {c["measure"] for k in ("checks", "reported_checks")
              for c in b.get(k) or []}
    for seen in (set(b["nominal"]), set(b["spread"]), judged):
        assert not [m for m in seen if m.startswith(
            ("step_", "loop", "ts_step", "vout_dip", "vout_ovs",
             "vout_su_max"))]
    assert {"vout_ss", "vout_hi", "t_start"} <= judged
    assert 0.8e-3 < b["nominal"]["t_start"] < 1.3e-3
    assert b["nominal"]["ripple"] > 0 and b["nominal"]["il_pk"] > 0
    # the report says what it left out, in the block and beside the findings,
    # and what TI's plots show in place of the load step
    left_out = {n["what"]: n["why"] for n in b["not_checked"]}
    why = "not checked, the block has no such mode (D-CAP2)"
    step = left_out.pop("load step")
    assert left_out == dict.fromkeys(("loop", "start-up overshoot"), why)
    assert step.startswith(why + "; dip: its data sheet measured 11 mV (0.01 "
                           "of 1.05 V) for 750 to 2250 mA at 0.13 A/us with "
                           "44 uF and 2.2 uH (TI SLVSD90B p. 18 Fig 7-12")
    assert "; ovs: its data sheet measured 10 mV" in step
    assert [(n["block"], n["what"]) for n in rep["not_checked"]] == [
        (b["id"], n["what"]) for n in b["not_checked"]]
    assert b["status"] != "pass" and "D-CAP2" in b["models"][0]["model"]
    assert "undecided" not in rep and "missing_inputs" not in b
    said = "; ".join(b["assumed"])
    assert "compensation designed by the bench" not in said
    assert "peak current" not in text
    assert "^TPS563201" in said and "500 kHz" not in said
    assert list((tmp_path / "reports" / "sim_blocks").glob("*.loop.cir")) == []


# the converters on our own boards: whole soft start at its fsw, ms; mode
OUR_CONVERTERS = [
    ("TPS54302", 5, "peak current"), ("SY8089A1AAC", 1, None),
    ("TPS563201DDCR", 1, "D-CAP2"), ("SY8303AIC", 1, "peak current"),
    ("SCT2A25STER", 4, "constant on-time"), ("AP63203WU-7", 4, "peak current"),
    ("AP63205WU-7", 4, "peak current"), ("LMR54406DBVR", 1.8, "peak current"),
    ("TPS54560BQDDARQ1", 3.2, "peak current"),
    ("TPS62A02ADRLR", 1.072, "peak current"),
    ("LM5164DDAR", 3, "constant on-time"), ("LMR51420", 4, "peak current"),
    ("AP63356QZV-7", 4, "peak current"), ("AP64350SP-13", 2, "peak current"),
    ("LMR33630ADDAR", 4, "peak current"), ("TPS54360DDAR", 3.2, "peak current"),
    # a boost; its time runs from enable to a regulated output
    ("TPS61023DRLR", 0.7, "constant on-time")]


@pytest.mark.parametrize("mpn, ms, mode", OUR_CONVERTERS)
def test_our_own_converters_have_their_soft_start_and_mode(mpn, ms, mode):
    rows = [r for r in sim_blocks._rows("converter_control.yaml", "regulators")
            if sim_blocks._row([r], mpn)]
    assert len(rows) == 1
    # the TPS54360 and TPS54560B count cycles; the latter's plots are at 400 kHz
    assert sim_blocks._row_tss(rows[0], 400e3) == pytest.approx(
        ms * 1e-3, rel=1e-3)
    assert rows[0].get("control") == mode


@pytest.mark.parametrize("mpn, mode", [
    ("LM5017MRX/NOPB", "constant on-time"), ("LMR16006XDDCR", "peak current")])
def test_a_sheet_with_no_soft_start_time_gives_its_mode_alone(tmp_path, mpn,
                                                              mode):
    """The bench then takes 1 ms and the report says the sheet has none."""
    (r,), _ = _regs(tmp_path, _buck(mpn))
    assert "tss" not in r["p"] and r["p"]["control"] == mode
    a = "; ".join(sim_blocks.regulator_spec(r)["assumed"])
    assert "its datasheet gives no soft-start time" in a
    assert "no converter_control.yaml row" not in a


def test_the_tps54360b_does_not_take_the_tps54360s_row():
    """It has a sheet of its own."""
    rows = sim_blocks._rows("converter_control.yaml", "regulators")
    assert sim_blocks._row(rows, "TPS54360BDDAR") is None


@pytest.mark.parametrize("mpn", [
    "TPS563208DDCR", "TPS562200DDCR", "TPS563200DDCR", "TPS564201DDCR"])
def test_the_tps563201s_sisters_are_d_cap2_too(mpn):
    """Without a row a report takes peak current mode, and that made the
    TPS563201's own load step far too deep (eng/sim/MEASURED.md)."""
    rows = [r for r in sim_blocks._rows("converter_control.yaml", "regulators")
            if sim_blocks._row([r], mpn)]
    assert len(rows) == 1
    assert rows[0]["control"] == "D-CAP2" and rows[0]["tss_s"] == 0.001


def test_every_control_row_says_where_it_was_read():
    rows = sim_blocks._rows("converter_control.yaml", "regulators")
    for r in rows:
        # a sheet that gives no time has to say what it gives instead
        assert (("tss_s" in r) + ("tss_cycles" in r) == 1) or (
            "tss_s" not in r and "No tss" in r["source"]), r["match"]
        assert 0.5 < r.get("tss_share", 1) <= 1
        assert r.get("control", "peak current") in (
            "peak current", "D-CAP2", "constant on-time", "PFM")
        assert r["verified"] is True
        for part in (r"\bp\. \d", r"URL\s+https://", r"sha256\s+[0-9a-f]{64}\b"):
            assert re.search(part, r["source"]), (r["match"], part)


def test_every_loop_row_is_whole_and_only_what_its_sheet_prints():
    loops = {r["match"]: r["loop"] for r in sim_blocks._rows(
        "converter_control.yaml", "regulators") if "loop" in r}
    for match, n in loops.items():
        assert set(n) <= {"rc", "cc", "gm", "ri", "slope_v", "gnd_pin",
                          "source"}, match
        assert {"rc", "cc", "ri", "slope_v"} <= set(n), match
        for k, (lo, hi) in {"rc": (1e3, 1e6), "cc": (1e-12, 1e-6),
                            "gm": (1e-5, 1e-2), "ri": (0.01, 2),
                            "slope_v": (0.05, 5)}.items():
            assert k not in n or lo <= n[k] <= hi, (match, k)
        # each value is quoted with its page
        assert re.search(r"\bp\. \d", n["source"]), match
        assert ("gm" in n) == bool(re.search(r"gm is [\d.]+ ?mS",
                                             n["source"])), match


def _own_loop(tmp_path, mpn, comp=None, more=(), l_uh="10uH"):
    """The buck of BOARD as `mpn`, its COMP pin on net `comp`; (regulator,
    what its report says it assumed or read)."""
    parts = [(r, l_uh if r == "L1" else v, fp,
              {**pins, "7": (comp, "COMP")} if r == "U1" and comp else pins)
             for r, v, fp, pins in _buck(mpn)] + list(more)
    (r,), _ = _regs(tmp_path, parts)
    return r, "; ".join(sim_blocks.regulator_spec(r)["assumed"])


def test_a_loop_the_datasheet_draws_is_used(tmp_path):
    """The bench's own network read the AP63200's measured load step at less
    than half; the one its sheet draws is within 9 % of it."""
    r, a = _own_loop(tmp_path, "AP63200WU-7")
    p = r["p"]
    assert (p["rc"], p["cc"], p["ri"]) == (18e3, 7.6e-9, 0.2)
    assert p["q_sample"] == pytest.approx(
        sim_blocks.q_of_ramp(p, 0.84 / 0.2)) and "cff" not in p
    assert "compensation designed by the bench" not in a
    assert "U1 loop from the datasheet's block diagram" in a
    # its sheet has no gm: none is made up, and the default is said
    assert "gm" not in p and "the datasheet prints no gm" in a
    assert "gm = 0.0002" in a
    # another chip still gets the bench's own network, as before
    r, a = _own_loop(tmp_path, "TPS54302")
    assert "rc" not in r["p"] and "compensation designed by the bench" in a


@pytest.mark.parametrize("comp", ["GND", "/COMP", None])
def test_an_internal_loop_counts_only_with_its_pin_at_ground(tmp_path, comp):
    net = [("R9", "10k", "R_0402", {"1": ("/COMP", ""), "2": ("/CZ", "")}),
           ("C9", "10nF", "C_0402", {"1": ("/CZ", ""), "2": ("GND", "")})]
    r, a = _own_loop(tmp_path, "AP63356QZV-7", comp,
                     net if comp == "/COMP" else (), "6.8uH")
    if comp == "GND":
        assert r["p"]["rc"] == 18e3 and r["p"]["gm"] == 300e-6
        assert "gm 300 uA/V" in a and "gm = " not in a
        return
    assert not {"rc", "cc", "gm", "ri", "q_sample", "loop_src"} & set(r["p"])
    assert "compensation designed by the bench" in a
    assert (f"only with its COMP pin at ground, and here it is on "
            f"{comp or 'no net'}") in a


def _pm(r):
    """What the report says in place of a verdict on the phase margin."""
    b = next(b for b in sim_blocks.regulator_spec(r)["bounds"]
             if b["measure"] == "loop_pm_deg")
    assert b["report"] == b["no_pass"]
    return b["no_pass"]


def test_the_boards_feed_forward_capacitor_joins_the_datasheets_loop(tmp_path):
    ff = [("C8", "100pF", "C_0402", {"1": ("+5V", ""), "2": ("/FB", "")})]
    r, a = _own_loop(tmp_path, "AP63200WU-7", more=ff)
    assert r["p"]["cff"] == pytest.approx(100e-12)
    assert "U1 cff from C8, 100 pF from +5V to /FB" in a
    # and its report doesn't pass or fail the loop, whatever the margin
    assert "none of four measured buck loops with one came inside" in _pm(r)
    assert "one the chip's data sheet draws" in _pm(r)
    # a network the bench designs does not allow for one
    r, a = _own_loop(tmp_path, "TPS54302", more=ff)
    assert "cff" not in r["p"] and "cff" not in a
    assert "feed-forward" not in _pm(r)


def test_a_ramp_too_small_for_the_inductor_is_said(tmp_path):
    """2.2 uH at 500 kHz with this ramp: under half the duty, still fine.
    With a tenth of the inductor no answer exists above half duty."""
    r, _ = _own_loop(tmp_path, "AP63200WU-7", l_uh="2.2uH")
    p = {**r["p"], "vin": 6, "l": 2.2e-7}
    row = next(x for x in sim_blocks._rows(
        "converter_control.yaml", "regulators") if "loop" in x)
    said = sim_blocks._row_loop(None, {"ref": "U1", "pins": {}}, {
        **row, "loop": {k: v for k, v in row["loop"].items()
                        if k != "gnd_pin"}}, p)
    assert isinstance(said, str) and "can't be used" in said


def test_the_report_says_which_start_up_facts_it_assumed(tmp_path):
    """No row: 1 ms and peak current mode, said. A sheet that does not state
    its mode: said. Cycles counted at a frequency nobody gave: said."""
    def said(mpn):
        (r,), _ = _regs(tmp_path, _buck(mpn))
        return r, "; ".join(sim_blocks.regulator_spec(r)["assumed"])
    r, a = said("TPS54331D")
    assert "tss" not in r["p"] and "control" not in r["p"]
    assert ("no converter_control.yaml row for TPS54331D: a 1 ms soft start "
            "and peak current mode assumed") in a and "tss = 0.001" in a
    r, a = said("SY8089A1AAC")
    assert r["p"]["tss"] == 1e-3 and "control" not in r["p"]
    assert "does not state its control mode: peak current mode assumed" in a
    r, a = said("TPS54560B")
    assert r["p"]["tss"] == pytest.approx(1024 / sim_blocks.DEFAULT_FSW / 0.8)
    assert "1024 cycles of the assumed fsw" in a


def test_the_sequence_ramps_each_rail_in_its_chips_own_time(tmp_path):
    (tmp_path / "net").mkdir()
    board = sim_blocks.sb.load_board(
        write_net(tmp_path / "net" / "b.net", BOARD))
    pd = sim_blocks.sb.load_parts(None, board, [])
    bd = sim_blocks.Board(board, pd, None, sim_blocks.sb.resolve_rails(
        board, pd, None, None, {}))
    seq = sim_blocks.sequence_spec(bd, sim_blocks.find_regulators(bd, []), [])
    assert {r["name"]: r.get("tss") for r in seq["p"]["rails"]} == {
        "+5V": 5e-3, "+3V3": None}


def _board(tmp_path, parts_list, attrs=None, cons=None, more=None):
    """attrs: {ref: {attribute: value}} as a parts list gives them; more:
    {ref: its other fields, e.g. mpn}."""
    (tmp_path / "net").mkdir(exist_ok=True)
    net = write_net(tmp_path / "net" / "b.net", parts_list)
    board = sim_blocks.sb.load_board(net)
    parts = sim_blocks.sb.load_parts(None, board, [])
    for ref, a in (attrs or {}).items():
        parts[ref] = {**(parts.get(ref) or {}), "attrs": a}
    for ref, m in (more or {}).items():
        parts[ref] = {**(parts.get(ref) or {}), **m}
    rails = sim_blocks.sb.resolve_rails(board, parts, None, None, {})
    return sim_blocks.Board(board, parts, cons, rails)


def _regs(tmp_path, *a, **kw):
    """What the report finds on _board(...): (regulators, skipped)."""
    skipped: list = []
    return sim_blocks.find_regulators(_board(tmp_path, *a, **kw),
                                      skipped), skipped


def _diode_boost(mpn, rect=("/SW", "+12V"), more=()):
    """A 5 V to 12 V boost whose chip has no OUT pin, its rectifier D1 from
    net rect[0] to net rect[1]."""
    return [
        ("J1", "Barrel_Jack", "BarrelJack", {"1": ("+5V", ""),
                                            "2": ("GND", "")}),
        ("U1", mpn, "SOT-23-5", {
            "1": ("/SW", "SW"), "2": ("GND", "GND"), "3": ("/FB", "FB"),
            "4": ("+5V", "EN"), "5": ("+5V", "VIN")}),
        ("L1", "22uH", "L_1210", {"1": ("+5V", ""), "2": ("/SW", "")}),
        ("D1", "MBR0520", "D_SOD-123", {"1": (rect[1], "K"),
                                        "2": (rect[0], "A")}),
        ("R1", "86.6k", "R_0402", {"1": ("+12V", ""), "2": ("/FB", "")}),
        ("R2", "10k", "R_0402", {"1": ("/FB", ""), "2": ("GND", "")}),
        ("C1", "10uF", "C_1206", {"1": ("+12V", ""), "2": ("GND", "")}),
        ("C2", "10uF", "C_0805", {"1": ("+5V", ""), "2": ("GND", "")}),
        *more]


# a clamp on the switch node: diode into a capacitor and a bleed resistor
CLAMP = [("D2", "1N4148W", "D_SOD-123", {"1": ("/CL", "K"), "2": ("/SW", "A")}),
         ("C3", "1nF", "C_0402", {"1": ("/CL", ""), "2": ("GND", "")}),
         ("R3", "10k", "R_0402", {"1": ("/CL", ""), "2": ("+5V", "")})]
ZENER = [("D2", "BZT52C24 24V Zener", "D_SOD-123",
          {"1": ("GND", "K"), "2": ("/SW", "A")})]


@pytest.mark.parametrize("more", [(), CLAMP, ZENER], ids=[
    "alone", "clamp", "zener"])
def test_a_boost_with_its_own_diode_is_found_through_it(tmp_path, more):
    """A TPS61040 or TPS55340 has no OUT pin: the report said "output net not
    found" and simulated nothing."""
    (r,), skipped = _regs(tmp_path, _diode_boost("TPS61040DBVR", more=more))
    assert (r["topology"], r["out"]) == ("boost", "+12V") and not skipped
    assert r["p"]["vout"] == pytest.approx(1.233 * 9.66)
    assert r["id"] == "reg:U1:+12V" and r["cout_refs"] == ["C1"]


def test_the_sequence_knows_a_boost_and_how_it_is_rectified(tmp_path):
    """Held under its input, a boost never came up in the power-up block."""
    def rail(mpn, out=()):
        parts = [(r, v, fp, {**n, **dict(out)} if r == "U1" else n)
                 for r, v, fp, n in _diode_boost(mpn)]
        if out:     # a synchronous one: its OUT pin, and no diode
            parts = [x for x in parts if x[0] != "D1"]
        parts.append(("U2", "AP2112K-3.3TRG1", "SOT-23-5", {
            "1": ("+5V", "VIN"), "2": ("GND", "GND"), "3": ("+5V", "EN"),
            "5": ("+3V3", "VOUT")}))
        parts.append(("C9", "10uF", "C_0805", {"1": ("+3V3", ""),
                                              "2": ("GND", "")}))
        bd = _board(tmp_path, parts)
        seq = sim_blocks.sequence_spec(
            bd, sim_blocks.find_regulators(bd, []), [])
        return {x["name"]: x.get("boost") for x in seq["p"]["rails"]}
    assert rail("TPS61040DBVR") == {"+12V": "diode", "+3V3": None}
    assert rail("TPS61040DBVR", {"6": ("+12V", "VOUT")}) == {
        "+12V": "sync", "+3V3": None}


def test_a_diode_that_cannot_feed_the_output_is_not_followed(tmp_path):
    # drawn backwards: it blocks, and the output is not behind it
    regs, skipped = _regs(tmp_path, _diode_boost(
        "TPS61040DBVR", rect=("+12V", "/SW")))
    assert regs == [] and [s["why"] for s in skipped] == [
        "boost U1: output net not found (no OUT pin, and no diode leads from "
        "its switch pin /SW to an output)"]
    # two rectifiers and a divider on neither: which one is the output?
    two = [(r, v, fp, {"1": ("/X", ""), "2": ("/FB", "")} if r == "R1" else n)
           for r, v, fp, n in _diode_boost("TPS61040DBVR", more=CLAMP)]
    regs, skipped = _regs(tmp_path, two)
    assert regs == [] and "2 nets behind its diodes (+12V, /CL)" in \
        skipped[0]["why"]


def test_a_chip_without_a_clock_is_said_to_have_none(tmp_path):
    """The TPS61040 fires pulses when the output sags. "500 kHz assumed" and
    "add a row" would send the reader after a number its sheet doesn't have."""
    (r,), _ = _regs(tmp_path, _diode_boost("TPS61040DBVR"))
    assert r["p"]["control"] == "PFM" and "tss" not in r["p"]
    said = "; ".join(sim_blocks.regulator_spec(r)["assumed"])
    assert ("U1 has no fixed switching frequency (PFM): the stand-in runs at "
            "500 kHz") in said
    assert "its datasheet gives no soft-start time: 1 ms assumed" in said
    assert "no converter_fsw.yaml row" not in said
    # and in place of its load step and ripple, what was measured
    left_out = {n["what"]: n["why"]
                for n in sim_blocks.regulator_spec(r)["not_checked"]}
    assert ("dip: its data sheet measured 50 mV (0.0028 of 18 V) for 1 to 10 mA "
            "(edge not stated) with 1 uF and 10 uH (TI SLVS413L p. 15 Fig 7-3"
            ) in left_out["load step"]
    assert "ovs: its data sheet measured 70 mV" in left_out["load step"]
    assert "pfm_boost" in left_out["output ripple"]
    # one with a clock still asks for its row
    (r,), _ = _regs(tmp_path, _diode_boost("TPS55340RTER"))
    assert "no converter_fsw.yaml row for TPS55340RTER" in r["gap"]


def test_the_tps61023_shows_the_step_its_sheet_measured(tmp_path):
    """The bench's peak current loop has its step three times too small, so
    the report gives the sheet's and no number of its own."""
    (r,), _ = _regs(tmp_path, _diode_boost("TPS61023DRLR"))
    spec = sim_blocks.regulator_spec(r)
    assert not {"step_dip", "step_ovs"} & {b["measure"] for b in spec["bounds"]}
    [why] = [n["why"] for n in spec["not_checked"] if n["what"] == "load step"]
    assert ("dip: its data sheet measured 310 mV (0.062 of 5 V) for 800 to 1500 "
            "mA in 20 us with 44 uF and 1 uH (TI SLVSF14B p. 16 Fig 8-7") in why
    assert "ovs: its data sheet measured 330 mV" in why


@pytest.mark.parametrize("snub, topology, out", [
    (None, "buck", "+3V3A"),       # nothing on the pin: a switch node
    ("1nF", "buck", "+3V3A"),      # a snubber leaves it one
    ("10uF", "ldo", "+3V3"),       # an output capacitor: a rail
])
def test_an_ldo_feeding_a_filter_inductor_is_an_ldo(tmp_path, snub, topology,
                                                    out):
    """A linear regulator whose rail also feeds an analogue supply through
    an inductor was simulated as a buck onto the filtered rail."""
    parts = [
        ("J1", "Barrel_Jack", "BarrelJack", {"1": ("+5V", ""),
                                            "2": ("GND", "")}),
        ("U1", "AP2112K-3.3TRG1", "SOT-23-5", {
            "1": ("+5V", "VIN"), "2": ("GND", "GND"), "3": ("+5V", "EN"),
            "5": ("+3V3", "VOUT")}),
        ("L1", "10uH", "L_0805", {"1": ("+3V3", ""), "2": ("+3V3A", "")}),
        ("C2", "1uF", "C_0402", {"1": ("+3V3A", ""), "2": ("GND", "")}),
    ]
    if snub:
        parts.append(("C1", snub, "C_0805", {"1": ("+3V3", ""),
                                             "2": ("GND", "")}))
    regs, skipped = _regs(tmp_path, parts)
    assert [(r["ref"], r["topology"], r["out"]) for r in regs] == \
        [("U1", topology, out)], skipped


def test_an_output_cap_with_no_ac_figure_gets_the_dc_bias_loss_alone(
        tmp_path):
    """A ceramic on the output reaches the block derated (its cout is
    documented so) and the report says by how much, and that its loss at
    small ripple is not counted: an assumed 0.77 for every part put nine
    measured bucks further off (eng/sim/MEASURED.md). An electrolytic keeps
    its nameplate."""
    regs, skipped = _regs(tmp_path, BOARD)
    p = {r["ref"]: r for r in regs}["U1"]
    want = 22e-6 * mlcc.bias_fraction(22e-6, "0805", p["p"]["vout"], "X5R",
                                      rated_v=10.0)
    assert p["cout_dc"] == pytest.approx(want), skipped
    assert p["p"]["cout"] == pytest.approx(want)
    assert p["cout_dc"] < 0.75 * 22e-6
    assert "nameplate derated" in p["cout_src"]
    said = "; ".join(sim_blocks.regulator_spec(p)["assumed"])
    assert "not counted for C3 (no maker's curve" in said
    elec = [x if x[0] != "C3" else ("C3", "220uF", "CP_Elec_8x10", x[3])
            for x in BOARD]
    regs, _ = _regs(tmp_path, elec)
    p = {r["ref"]: r for r in regs}["U1"]
    assert p["p"]["cout"] == pytest.approx(220e-6) and "cout_src" not in p


@pytest.mark.parametrize("mpn, nom, dc, ac", [
    ("CL32A476MPJNNNE", 47e-6, None, 0.794),
    ("GRM32ER60J107ME20L", 100e-6, 0.502, 0.71)])
def test_a_part_in_the_table_brings_its_makers_dc_and_ac_curve(
        tmp_path, mpn, nom, dc, ac):
    """The loop's capacitance is nominal x the maker's DC-bias fraction x
    the maker's fraction at 10 mVrms; the power-up sequence, which swings the
    part by volts, keeps the DC fraction alone."""
    board = [x if x[0] != "C3" else
             ("C3", f"{nom * 1e6:.0f}uF", "C_1210_3225Metric", x[3])
             for x in BOARD]
    regs, skipped = _regs(tmp_path, board, more={"C3": {"mpn": mpn}})
    r = {r["ref"]: r for r in regs}["U1"]
    row = mlcc.table_row(mpn)
    assert row["ac_10mv"] == ac
    bias = mlcc._table_fraction(row, r["p"]["vout"])
    if dc:                         # the sheet's own point at 5 V
        assert bias == pytest.approx(dc, abs=0.01)
    assert r["p"]["cout"] == pytest.approx(nom * bias * ac), skipped
    assert r["cout_dc"] == pytest.approx(nom * bias)
    assert "maker's curve for C3" in r["cout_src"]
    assert "not counted" not in r["cout_src"]


def test_only_a_part_with_its_makers_figure_loses_to_a_small_swing():
    assert mlcc.ac_fraction("class2", "CL32A476MPJNNNE") == (0.794, "table")
    assert mlcc.ac_fraction("class2", "NOSUCH") == (1.0, "unknown")
    for kind in ("class1", "electrolytic", "tantalum", "film", "unknown"):
        assert mlcc.ac_fraction(kind, "CL32A476MPJNNNE") == (1.0, "none")


def _sy8303(fs: list) -> list:
    """An SY8303 buck from +12V to +3V3 (0.6 V * (1 + 45.3k / 10k)); `fs`
    is what hangs on its FS pin."""
    return [
        ("J1", "Barrel_Jack", "BarrelJack", {"1": ("+12V", ""),
                                            "2": ("GND", "")}),
        ("U1", "SY8303AIC", "SOT-23-8", {"1": ("/BS", "BS"),
                                         "2": ("/FS", "FS"),
                                         "3": ("GND", "GND"),
                                         "5": ("+12V", "IN"),
                                         "6": ("/LX", "LX"),
                                         "7": ("/FB", "FB"),
                                         "8": ("+12V", "EN")}),
        ("C1", "100nF", "C_0402_1005Metric", {"1": ("/BS", ""),
                                              "2": ("/LX", "")}),
        ("L1", "4.7uH", "L_1210", {"1": ("/LX", ""), "2": ("+3V3", "")}),
        ("C2", "22uF", "C_0805_2012Metric", {"1": ("+3V3", ""),
                                             "2": ("GND", "")}),
        ("R1", "45.3k", "R_0402_1005Metric", {"1": ("+3V3", ""),
                                              "2": ("/FB", "")}),
        ("R2", "10k", "R_0402_1005Metric", {"1": ("/FB", ""),
                                            "2": ("GND", "")}),
    ] + fs


def test_fixed_fsw_rows_leave_no_gap(tmp_path):
    """TPS54302 has a converter_fsw.yaml row now (#1682; LM2596 too, in the
    test above): the buck runs at the datasheet's 400 kHz, not the 500 kHz
    default, and says where it came from."""
    regs, skipped = _regs(tmp_path, BOARD)
    u1 = next(r for r in regs if r["ref"] == "U1")
    assert u1["p"]["fsw"] == 400e3 and not u1.get("gap"), skipped
    assert "converter_fsw.yaml" in u1["fsw_src"]
    spec = sim_blocks.regulator_spec(u1)
    assert not any("kHz assumed" in a for a in spec["assumed"])
    # the block finds a chip's own slope ramp by its part name
    u1["mpn"] = "TPS54318RTER"
    said = "; ".join(sim_blocks.regulator_spec(u1)["assumed"])
    assert "TI's average model of the TPS54318" in said


@pytest.mark.parametrize("ohms,fsw", [("210k", 500e3), ("42k", 2.5e6),
                                      ("100k", 1.05e6)])
def test_a_resistor_set_frequency_is_read_off_its_pin(tmp_path, ohms, fsw):
    """SY8303: fsw = 1.05e11 / RFS (the datasheet's 105 / RFS, its 'kHz' a
    typo for MHz: RFS = 200k is 0.5 MHz in its table)."""
    regs, skipped = _regs(tmp_path, _sy8303([
        ("R3", ohms, "R_0402_1005Metric", {"1": ("/FS", ""),
                                           "2": ("GND", "")})]))
    (r,) = regs
    assert r["p"]["fsw"] == pytest.approx(fsw, rel=1e-3), skipped
    assert not r.get("gap") and "R3" in r["fsw_src"]


@pytest.mark.parametrize("fs,why", [
    ([], "isn't one resistor to ground"),
    ([("R3", "1M", "R_0402_1005Metric", {"1": ("/FS", ""),
                                         "2": ("GND", "")})],
     "outside the datasheet's 500-2500 kHz"),
    ([("R3", "100k", "R_0402_1005Metric", {"1": ("/FS", ""),
                                           "2": ("GND", "")}),
      ("C3", "1nF", "C_0402_1005Metric", {"1": ("/FS", ""),
                                          "2": ("GND", "")})],
     "parts on it: C3, R3"),
])
def test_an_unreadable_frequency_resistor_falls_back_with_a_gap(
        tmp_path, fs, why):
    """No resistor, one outside the datasheet's range, or more than the one
    resistor on FS: the 500 kHz default, and the gap says why. (Before,
    an rt row with no fsw_hz raised KeyError.)"""
    regs, skipped = _regs(tmp_path, _sy8303(fs))
    (r,) = regs
    assert r["p"]["fsw"] == sim_blocks.DEFAULT_FSW, skipped
    assert why in r["gap"] and "500 kHz assumed" in r["gap"]


def _fsw_buck(mpn, vin="+12V", rail="+5V", pin=None, ohms=None, top="45.3k",
              end="GND"):
    """The SY8303 buck above as another chip from `vin` to `rail`, with `ohms`
    from its frequency pin `pin` to `end` and `top` over 10k on FB."""
    parts = []
    for ref, value, fp, pins in _sy8303([]):
        pins = {n: ({"+3V3": rail, "+12V": vin}.get(net, net),
                    "VIN" if fn == "IN" else fn)
                for n, (net, fn) in pins.items()}
        if ref == "U1":
            value = mpn
            pins.pop("2")
            if pin:
                pins["2"] = ("/RT", pin)
        if ref == "R1":
            value = top
        parts.append((ref, value, fp, pins))
    if ohms:
        parts.append(("R3", ohms, "R_0402_1005Metric",
                      {"1": ("/RT", ""), "2": (end, "")}))
    return parts


@pytest.mark.parametrize("mpn,kw,fsw", [
    # each sheet's own pair; the LM5017's 499 kohm for 225 kHz at 10 V out
    ("AP64350SP-13", {"pin": "RT/CLK", "ohms": "200k"}, 500e3),
    ("TPS54360DDAR", {"pin": "RT/CLK", "ohms": "162k"}, 597e3),
    ("LM5017MRX/NOPB", {"vin": "+24V", "rail": "+10V", "pin": "RON",
                        "ohms": "499k", "top": "71.5k", "end": "+24V"}, 222.7e3),
    ("LMR16006XDDCR", {}, 700e3),
    ("TPS62A02ADRLR", {}, 2.4e6), ("TPS62A02DRLR", {}, 2.4e6),
    ("LMR51420XDDCR", {}, 500e3), ("LMR51420YFDDCR", {}, 1.1e6),
    ("TPS54560BQDDARQ1", {"pin": "RT/CLK", "ohms": "242k"}, 400e3),
    ("LM5164DDAR", {"vin": "+24V", "rail": "+12V", "pin": "RON",
                    "ohms": "100k", "top": "90k"}, 300e3),
    ("LM5164DDAR", {"pin": "RON", "ohms": "100k", "top": "31.6k"}, 125e3)])
def test_our_bucks_run_at_their_own_frequency(tmp_path, mpn, kw, fsw):
    """Their frequency was 500 kHz, assumed. The TPS54560B's and the LM5164's
    are their sheets' worked examples: 242 kohm for 400 kHz, and 100 kohm for
    300 kHz at 12 V out; an LM5164 at 5 V out runs at 5/12 of that."""
    (r,), skipped = _regs(tmp_path, _fsw_buck(mpn, **kw))
    assert r["p"]["fsw"] == pytest.approx(fsw, rel=0.004), skipped
    assert not r.get("gap") and "converter_fsw.yaml" in r["fsw_src"]
    assert not any("kHz assumed" in a
                   for a in sim_blocks.regulator_spec(r)["assumed"])


@pytest.mark.parametrize("mpn,kw,why", [
    ("LMR51420", {}, "no converter_fsw.yaml row for LMR51420"),
    ("TPS54560BDDAR", {"pin": "RT/CLK"}, "isn't one resistor to ground"),
    ("LM5164DDAR", {"pin": "RON", "ohms": "10k"},
     "outside the datasheet's 0-1000 kHz"),
    # its resistor goes to VIN; the 2.1 MHz LMR16006Y is another part
    ("LM5017MRX/NOPB", {"pin": "RON", "ohms": "100k"},
     "isn't one resistor to VIN"),
    ("LMR16006YDDCR", {}, "no converter_fsw.yaml row for LMR16006YDDCR"),
    ("TPS54360BDDAR", {}, "no converter_fsw.yaml row for TPS54360BDDAR")])
def test_a_frequency_the_schematic_does_not_settle_is_a_gap(
        tmp_path, mpn, kw, why):
    """A bare LMR51420 could be the 500 kHz or the 1.1 MHz one."""
    (r,), skipped = _regs(tmp_path, _fsw_buck(mpn, **kw))
    assert r["p"]["fsw"] == sim_blocks.DEFAULT_FSW, skipped
    assert why in r["gap"] and "500 kHz assumed" in r["gap"]


def test_a_regulator_named_like_an_op_amp_is_a_regulator(tmp_path):
    """TLV75533 and LT1117 share prefixes with op-amp families (TLV, LT1):
    the pins decide, so both are LDOs and the op-amp next to them is not."""
    b = [
        ("J1", "Barrel_Jack", "BarrelJack", {"1": ("+5V", ""),
                                            "2": ("GND", "")}),
        ("U1", "TLV75533", "SOT-23-5", {"1": ("+5V", "IN"),
                                            "2": ("GND", "GND"),
                                            "3": ("+5V", "EN"),
                                            "5": ("+3V3", "OUT")}),
        ("U2", "LT1117-2.5", "SOT-223", {"1": ("GND", "ADJ/GND"),
                                         "2": ("+2V5", "VOUT"),
                                         "3": ("+5V", "VIN")}),
        ("U3", "TLV9001", "SOT-23-5", {"1": ("/O", "OUT"),
                                       "2": ("GND", "V-"),
                                       "3": ("/I", "+IN"),
                                       "4": ("/O", "-IN"),
                                       "5": ("+5V", "V+")}),
        ("C1", "1uF", "C_0402_1005Metric", {"1": ("+3V3", ""),
                                            "2": ("GND", "")}),
        ("C2", "10uF", "C_0805_2012Metric", {"1": ("+2V5", ""),
                                             "2": ("GND", "")}),
    ]
    (tmp_path / "net").mkdir()
    net = write_net(tmp_path / "net" / "r.net", b)
    board = sim_blocks.sb.load_board(net)
    parts = sim_blocks.sb.load_parts(None, board, [])
    rails = sim_blocks.sb.resolve_rails(board, parts, None, None, {})
    skipped: list = []
    regs = sim_blocks.find_regulators(
        sim_blocks.Board(board, parts, None, rails), skipped)
    assert sorted((r["ref"], r["topology"]) for r in regs) == \
        [("U1", "ldo"), ("U2", "ldo")], skipped


def test_a_voltage_reference_is_not_a_regulator(tmp_path):
    """LT1460 has VIN and VOUT pins like an LDO, but it is a reference: no
    load-step or loop bench is drawn for it."""
    b = [
        ("J1", "Barrel_Jack", "BarrelJack", {"1": ("+5V", ""),
                                            "2": ("GND", "")}),
        ("U1", "LT1460ACS8-2.5", "SOIC-8", {"2": ("+5V", "VIN"),
                                           "4": ("GND", "GND"),
                                           "6": ("/VREF", "VOUT")}),
        ("C1", "1uF", "C_0402_1005Metric", {"1": ("/VREF", ""),
                                            "2": ("GND", "")}),
    ]
    (tmp_path / "net").mkdir()
    net = write_net(tmp_path / "net" / "v.net", b)
    board = sim_blocks.sb.load_board(net)
    parts = sim_blocks.sb.load_parts(None, board, [])
    rails = sim_blocks.sb.resolve_rails(board, parts, None, None, {})
    skipped: list = []
    regs = sim_blocks.find_regulators(
        sim_blocks.Board(board, parts, None, rails), skipped)
    assert regs == [], regs


def test_a_family_tvs_carries_the_pulse_its_vc_is_rated_at(tmp_path):
    """surgelib's family Vc is at the 10/1000 us current. Pairing it with the
    8/20 estimate, about four times larger, halved the clamp's resistance and
    read a clamp voltage below the real one."""
    b = [
        ("J1", "Barrel_Jack", "BarrelJack", {"1": ("+24V", ""),
                                            "2": ("GND", "")}),
        ("D1", "SMAJ33A", "D_SMA", {"1": ("+24V", "K"), "2": ("GND", "A")}),
    ]
    net = write_net(tmp_path / "t.net", b)
    board = sim_blocks.sb.load_board(net)
    parts = sim_blocks.sb.load_parts(None, board, [])
    rails = sim_blocks.sb.resolve_rails(board, parts, None, None, {})
    skipped: list = []
    out = sim_blocks.find_protect(
        sim_blocks.Board(board, parts, None, rails), skipped)
    c = [c for o in out for c in o["p"]["clamps"] if c["ref"] == "D1"]
    assert c, skipped
    # 400 W over 53.3 V
    assert c[0]["ipp_wave"] == "10/1000"
    assert c[0]["ipp"] == pytest.approx(7.5, abs=0.2)


# ST SMAJ datasheet, table 2: standoff V, 8/20 us Ipp A
ST_SMAJ = {5.0: 174, 6.0: 170, 6.5: 160, 8.5: 124, 10: 106, 12: 91, 13: 85,
           15: 71, 18: 59, 20: 54, 24: 46, 26: 43, 28: 39, 30: 36, 33: 33,
           40: 27, 43: 25, 48: 23, 58: 19, 70: 16, 85: 13, 100: 11, 130: 9,
           154: 7, 170: 6.5, 188: 6}


def test_no_family_tvs_is_allowed_more_than_its_sheet_rates():
    """The 8/20 limit the protect block sets, for every type ST rates."""
    from eng.sim.blocks.protect import IPP_8_20
    table = sim_blocks.surgelib.load_clamp_table()
    for v, amps in ST_SMAJ.items():
        name = f"SMAJ{v:.1f}A" if v < 10 else f"SMAJ{v:g}A"
        cl = sim_blocks.surgelib.find_clamp([name], table, None)
        lim = IPP_8_20 * cl["ipp_1000_a"] if cl.get("ipp_1000_a") \
            else cl["ipp_a"]
        assert 0.7 * amps < lim <= 1.03 * amps, (name, lim, amps)


def test_the_5_v_tvs_rows_catch_every_spelling_and_no_other_voltage():
    table = sim_blocks.surgelib.load_clamp_table()
    for name, amps in (("SMAJ5.0A", 174), ("SMAJ5A", 174), ("SMAJ5CA", 174),
                       ("SMAJ5.0CA-13-F", 174), ("SMBJ5.0A", 275),
                       ("SMBJ5A", 275), ("SMBJ5.0CA-TR", 275)):
        assert sim_blocks.surgelib.find_clamp(
            [name], table, None)["ipp_a"] == amps, name
    for name in ("SMAJ51A", "SMAJ58CA", "SMBJ51A", "SMBJ54A"):
        assert sim_blocks.surgelib.find_clamp(
            [name], table, None)["vrwm"] > 50, name


def test_a_reversed_tvs_is_a_finding_and_a_bidirectional_one_is_not(tmp_path):
    """D1's anode is on +12V: a positive line forward-biases it, so it is a
    finding read off the netlist. D2 has the same pins but is bidirectional
    (CA with a reel suffix), so it is a clamp and simulated as one."""
    b = [
        ("J1", "Barrel_Jack", "BarrelJack", {"1": ("+12V", ""),
                                            "2": ("GND", "")}),
        ("D1", "SMAJ12A", "D_SMA", {"1": ("GND", "K"), "2": ("+12V", "A")}),
        ("D2", "SMAJ12CA-13-F", "D_SMA", {"1": ("GND", "K"),
                                          "2": ("+12V", "A")}),
    ]
    (tmp_path / "net").mkdir()
    net = write_net(tmp_path / "net" / "t.net", b)
    board = sim_blocks.sb.load_board(net)
    parts = sim_blocks.sb.load_parts(None, board, [])
    rails = sim_blocks.sb.resolve_rails(board, parts, None, None, {})
    skipped: list = []
    sim_blocks.find_protect(sim_blocks.Board(board, parts, None, rails),
                            skipped)
    rev = [s for s in skipped if s["ref"] == "D1"]
    assert len(rev) == 1 and rev[0].get("finding"), skipped
    assert "orientation" in rev[0]["why"]
    assert not any(s["ref"] == "D2" and s.get("finding") for s in skipped)
    for t in ("SMAJ12CA", "SMBJ5.0CA-13-F", "PESD5V0S1BA", "ESD9B5.0ST5G",
              "1.5SMC33CA", "SMBJ5.0CAHE3/52", "SMBJ12CAQ-13-F", "P6KE6.8C",
              "1.5KE10C", "PESD5V0L1BA", "PESD24VL1BA", "TPD1E10B",
              "SD05C", "SD05CT1G", "SZESD9B5.0ST5G", "ESD101-B1-02ELS",
              "ESD5V3L1B-02LRH", "CDSOD323-T12SC", "SZSMBJ12CA"):
        assert sim_blocks._bidir([t]), t
    for t in ("SMAJ12A", "PESD5V0S1UL", "SMBJ5.0A-13-F", "SMF5.0A",
              "P6KE6.8A", "TPD1E05U", "1N4733A", "ESD5V3U1U",
              "SMAJ5.0A"):
        assert not sim_blocks._bidir([t]), t
    assert sim_blocks._bidir(["X1"], {"description": "TVS 5V Bi-Dir"})
    # a part-number pattern never reads a description; "Bipolar" is no "Bi"
    assert not sim_blocks._bidir(["X1"], {"description":
                                          "Uni-Directional 1CA"})
    assert not sim_blocks._bidir(["X1"], {"attributes": [
        {"name": "Type", "value": "Bipolar"}]})
    # the ESD table and the parts row's own polarity count too
    assert sim_blocks._bidir(["PESD0402-140"], None, {"polarity": "bi"})
    assert sim_blocks._bidir(["X1"], {"attributes": [
        {"name": "Polarity", "value": "Bidirectional"}]})


def test_a_tvs_whose_orientation_cannot_be_read_is_skipped_not_a_finding(
        tmp_path):
    """Pins without both A and K names (the other pin is read by KiCad's
    pin-1-is-K convention) or a line of unknown voltage: never a finding."""
    b = [
        ("J1", "Barrel_Jack", "BarrelJack", {"1": ("+12V", ""),
                                            "2": ("GND", "")}),
        ("D1", "SMAJ12A", "D_SMA", {"1": ("GND", ""), "2": ("+12V", "")}),
        ("D2", "SMAJ12A", "D_SMA", {"1": ("GND", "K"), "2": ("/X", "A")}),
        ("D3", "SMAJ12A", "D_SMA", {"1": ("+12V", "A"), "2": ("GND", "")}),
        ("R1", "10k", "R_0402_1005Metric", {"1": ("/X", ""),
                                            "2": ("/Y", "")}),
    ]
    (tmp_path / "net").mkdir()
    net = write_net(tmp_path / "net" / "u.net", b)
    board = sim_blocks.sb.load_board(net)
    parts = sim_blocks.sb.load_parts(None, board, [])
    rails = sim_blocks.sb.resolve_rails(board, parts, None, None, {})
    skipped: list = []
    sim_blocks.find_protect(sim_blocks.Board(board, parts, None, rails),
                            skipped)
    got = {s["ref"]: s for s in skipped}
    assert {"D1", "D2"} <= set(got), skipped
    assert not any(s.get("finding") for s in skipped), skipped
    assert "not named A/K" in got["D1"]["why"]
    assert "unknown" in got["D2"]["why"]


def _usblc6_board(tmp_path, vbus: str, extra: list = (), u1=None,
                  vbus_fn: str = "VBUS", c1_net: str = "+5V") -> list:
    """J1 USB into U2 (USBLC6-2SC6) on /DM and /DP, U1's VCC on +5V, and
    U2's VBUS pin (named vbus_fn) on vbus; C1 on c1_net. Returns
    find_protect's blocks and the skips."""
    b = [
        ("J1", "USB_B_Micro", "USB_Micro-B", {
            "1": ("+5V", "VBUS"), "2": ("/DM", "D-"), "3": ("/DP", "D+"),
            "5": ("GND", "GND")}),
        ("U2", "USBLC6-2SC6", "SOT-23-6", {
            "1": ("/DM", "I/O1"), "2": ("GND", "GND"), "3": ("/DP", "I/O2"),
            "4": ("/DP", "I/O2"), "5": (vbus, vbus_fn),
            "6": ("/DM", "I/O1")}),
        ("C1", "10uF", "C_0805_2012Metric", {"1": (c1_net, ""),
                                             "2": ("GND", "")}),
        ("C2", "100nF", "C_0402_1005Metric", {"1": ("+5V", ""),
                                              "2": ("GND", "")}),
        u1 or ("U1", "CH340B", "SOIC-16", {
            "5": ("/DP", "UD+"), "6": ("/DM", "UD-"), "16": ("+5V", "VCC"),
            "1": ("GND", "GND")}),
        *extra,
    ]
    (tmp_path / "net").mkdir(parents=True)
    net = write_net(tmp_path / "net" / "a.net", b)
    board = sim_blocks.sb.load_board(net)
    parts = sim_blocks.sb.load_parts(None, board, [])
    rails = sim_blocks.sb.resolve_rails(board, parts, None, None, {})
    skipped: list = []
    out = sim_blocks.find_protect(
        sim_blocks.Board(board, parts, None, rails), skipped)
    return out, skipped


def _clamp_board(tmp_path, lcsc: str, rows: list, monkeypatch) -> list:
    """D1 (two pins, both ways) on /SIG and U2 (a USB array) on /DM, both
    with this LCSC code, against these surge_clamps.yaml rows."""
    table = [{**r, "_m": re.compile(r["match"], re.I)} for r in rows]
    monkeypatch.setattr(sim_blocks.surgelib, "load_clamp_table",
                        lambda *_a: table)
    b = [
        ("D1", "PESD5V0S1BA", "D_SOD-323", {
            "1": ("/SIG", "K"), "2": ("GND", "A")}),
        ("U2", "USBLC6-2SC6", "SOT-23-6", {
            "1": ("/DM", "I/O1"), "2": ("GND", "GND"),
            "5": ("+5V", "VBUS")}),
        ("U1", "CH340B", "SOIC-16", {
            "5": ("/SIG", "RXD"), "6": ("/DM", "UD-"), "16": ("+5V", "VCC"),
            "1": ("GND", "GND")}),
    ]
    tmp_path.mkdir(exist_ok=True)
    net = write_net(tmp_path / "t.net", b)
    board = sim_blocks.sb.load_board(net)
    (tmp_path / "parts.json").write_text(json.dumps({"parts": [
        {"refdes": ["D1", "U2"], "lcsc": lcsc}]}), encoding="utf-8")
    parts = sim_blocks.sb.load_parts(tmp_path, board, [])
    rails = sim_blocks.sb.resolve_rails(board, parts, None, None, {})
    out = sim_blocks.find_protect(
        sim_blocks.Board(board, parts, None, rails), [])
    return [c for o in out for c in o["p"]["clamps"]], out


def test_a_board_s_clamp_reaches_the_block_with_its_pulse_curve(
        tmp_path, monkeypatch):
    """A row's curve arrives on both kinds of clamp, once per line, and the
    block's ESD run is on it; a row without one leaves the clamp as it was."""
    from eng.sim.blocks import protect
    base = {"vrwm": 5.0, "vbr": 6.0, "vc": 15, "ipp_a": 6, "verified": True}
    curve = [{**base, "match": "PESD5V0S1BA", "tlp": [9.0, 11.0]},
             {**base, "match": "USBLC6-2", "tlp_v16": 14.0, "r_dyn": 0.4}]
    cl, out = _clamp_board(tmp_path / "a", "C1", curve, monkeypatch)
    assert [(c["nodes"][0], c.get("kind")) for c in cl] == \
        [("/SIG", None), ("/DM", "array")]
    assert cl[0]["tlp"] == [9.0, 11.0] and cl[0]["bidir"]
    assert (cl[1]["tlp_v16"], cl[1]["r_dyn"]) == (14.0, 0.4)
    cl0, out0 = _clamp_board(
        tmp_path / "b", "C1", [{k: v for k, v in r.items() if k not in (
            "tlp", "tlp_v16", "r_dyn")} for r in curve], monkeypatch)
    assert not any(k in c for c in cl0 for k in ("tlp", "tlp_v16", "r_dyn"))
    for c, o, o0, want in zip(cl, out, out0, ((9.0, 11.0), (10.8, 14.0))):
        assert protect.esd_tlp.points(c) == pytest.approx(want)
        assert protect.bench(o["p"]) != protect.bench(o0["p"])


def test_a_clamp_s_own_lcsc_row_goes_first_and_another_s_is_never_used(
        tmp_path, monkeypatch):
    base = {"vrwm": 5.0, "ipp_a": 6, "vc": 15, "match": "PESD5V0S1BA"}
    rows = [{**base, "vbr": 6.0}, {**base, "vbr": 7.0, "lcsc": "C2"},
            {**base, "vbr": 8.0, "lcsc": "C1"}]

    def vbr(name, code, use):
        cl, _ = _clamp_board(tmp_path / name, code, use, monkeypatch)
        return [c["vbr"] for c in cl]
    assert vbr("a", "C1", rows) == [8.0]
    assert vbr("b", "C3", rows) == [6.0]
    assert vbr("c", "C3", rows[1:]) == []


def test_our_boards_clamps_have_their_own_sheet_s_ratings():
    """Volts and amps from each maker's sheet, by LCSC code."""
    table = sim_blocks.surgelib.load_clamp_table()
    for name, code, vc, amps in (
            ("PESD5V0S1BA-ES", "C5180216", 12, 12),
            ("PESD3V3L1BA", "C2687129", 24, 20),
            ("TPD4E1U06DBVR", "C19829453", 14, 3),
            ("USBLC6-2SC6", "C2687116", 15, 6),
            ("USBLC6-2SC6", "C7519", 17, 5)):
        cl = sim_blocks.surgelib.find_clamp([name], table, None, code)
        assert (cl["vc"], cl["ipp_a"]) == (vc, amps), name
    # its sheet gives no clamping voltage; the other's breaks down and
    # clamps at the same 7 V
    for name, code in (("PESD5V0U2BT", "C2905622"),
                       ("PESD5V0S1BA", "C2827694")):
        assert sim_blocks.surgelib.find_clamp([name], table, None,
                                              code) is None


ESD_ROW = [{"match": "PESD5V0S1BA", "vrwm": 5.0, "vbr": 6.0, "vc": 15,
            "ipp_a": 6, "verified": True}]


def _struck(tmp_path, monkeypatch, comps: list, clamp_net: str = "/SIG",
            ic_net: str = "/SIG", cons=None) -> dict:
    """find_protect's block for D1 on clamp_net, with U1's RXD on ic_net and
    these other parts."""
    monkeypatch.setattr(
        sim_blocks.surgelib, "load_clamp_table", lambda *_a: [
            {**r, "_m": re.compile(r["match"], re.I)} for r in ESD_ROW])
    tmp_path.mkdir(exist_ok=True)
    board = sim_blocks.sb.load_board(write_net(tmp_path / "t.net", [
        ("D1", "PESD5V0S1BA", "D_SOD-323", {
            "1": (clamp_net, "K"), "2": ("GND", "A")}),
        ("U1", "CH340B", "SOIC-16", {
            "5": (ic_net, "RXD"), "16": ("+5V", "VCC"), "1": ("GND", "GND")}),
        *comps]))
    parts = sim_blocks.sb.load_parts(None, board, [])
    rails = sim_blocks.sb.resolve_rails(board, parts, None, None, {})
    (out,) = sim_blocks.find_protect(
        sim_blocks.Board(board, parts, cons, rails), [])
    return out


def _conn(ref: str, net: str, name="Conn_01x02", fp="PinHeader_1x02"):
    return (ref, name, fp, {"1": (net, ""), "2": ("GND", "")})


def _r(ref: str, a: str, b: str, ohm="1k"):
    return (ref, ohm, "R_0603_1608Metric", {"1": (a, ""), "2": (b, "")})


def test_a_resistor_before_the_clamp_is_struck_at_the_connector(
        tmp_path, monkeypatch):
    """J4 - 1 k - clamp - pin: the strike enters at J4. A pull-up to a rail
    with a connector on it is no way in, a jumper is wire, and the path of
    least resistance is taken."""
    b = _struck(tmp_path / "a", monkeypatch, [
        _conn("J4", "/OUT"), _r("R1", "/OUT", "/SIG"),
        _r("R2", "+5V", "/SIG", "100"), _conn("J1", "+5V"),
        _r("R3", "/FAR", "/SIG", "10k"), _conn("J5", "/FAR")])
    st = b["p"]["strike"]
    assert (st["node"], st["at"]) == ("/OUT", "J4")
    assert [(x["ref"], x["value"], x["nodes"]) for x in st["parts"]] == \
        [("R1", 1000.0, ["/OUT", "/SIG"])]
    assert any("R1 between J4 and D1" in n for n in b["notes"])
    # through a jumper, the strike still lands on the resistor's far side
    b = _struck(tmp_path / "b", monkeypatch, [
        _conn("J4", "/X"), _r("R9", "/X", "/OUT", "0"),
        _r("R1", "/OUT", "/SIG")])
    st = b["p"]["strike"]
    assert [x["ref"] for x in st["parts"]] == ["R1"]
    assert st["parts"][0]["nodes"] == [st["node"], "/SIG"]


def test_a_line_with_no_series_part_is_struck_as_before(tmp_path,
                                                        monkeypatch):
    """The connector on the clamp's own net, or only a jumper before it: no
    strike node, so the bench is the one it was. The resistor from the clamp
    to the pin is on the other side and stays there."""
    for i, comps in enumerate((
            [_conn("J4", "/SIG")],
            [_conn("J4", "/OUT"), _r("R1", "/OUT", "/SIG", "0")])):
        b = _struck(tmp_path / str(i), monkeypatch, comps)
        assert not {"strike", "esd_report"} & set(b["p"]), b["p"]
        assert not any("no connector" in n for n in b["notes"])
    b = _struck(tmp_path / "pin", monkeypatch, [
        _conn("J4", "/SIG"), _r("R1", "/SIG", "/PIN")], ic_net="/PIN")
    assert not {"strike", "esd_report"} & set(b["p"])
    assert [x["ref"] for x in b["p"]["parts"]] == ["R1"]


def test_a_line_with_no_connector_says_so(tmp_path, monkeypatch):
    """Neither the resistor down to the pin nor a crystal named X is one."""
    b = _struck(tmp_path, monkeypatch, [
        _r("R1", "/SIG", "/PIN"), _conn("J4", "/PIN"),
        ("X1", "16MHz", "Crystal_SMD_3225", {
            "1": ("/SIG", ""), "2": ("GND", "")})], ic_net="/PIN")
    assert not {"strike", "esd_report"} & set(b["p"])
    assert any("no connector found on /SIG" in n for n in b["notes"])


def _wire_part(kind, a, b):
    """A fuse, a diode or a FET a strike gets through from a to b."""
    return {"F1": ("F1", "0.5A", "Fuse_1206", {"1": (a, ""), "2": (b, "")}),
            "D2": _d("D2", a, b),
            "Q1": _fet("Q1", "/GATE", b, a)}[kind]


@pytest.mark.parametrize("kind", ["F1", "D2", "Q1"])
def test_a_strike_gets_through_a_fuse_a_diode_and_a_fet(
        tmp_path, monkeypatch, kind):
    """The connector behind one is named. With nothing else before the clamp
    the strike is run on the clamp; a resistor on either side still counts."""
    b = _struck(tmp_path / "a", monkeypatch, [
        _conn("J4", "/OUT"), _wire_part(kind, "/OUT", "/SIG")])
    row = b["esd_ports"]
    assert (row["at"], row["net"], row["through"], row["as_wire"]) == (
        ["J4"], "/OUT", [kind], [kind])
    assert not {"strike", "esd_report"} & set(b["p"])
    assert any(f"also passes {kind}" in n for n in b["notes"])
    # J4 - part - 33 - clamp, as PCB-0023-A's data output, and turned round:
    # a cap on the far side of the part is not put on the strike's node
    cap = ("C1", "1nF", "C_0603", {"1": ("/OUT", ""), "2": ("GND", "")})
    b = _struck(tmp_path / "b", monkeypatch, [
        _conn("J4", "/OUT"), _wire_part(kind, "/OUT", "/M"), cap,
        _r("R1", "/M", "/SIG", "33")])
    assert b["esd_ports"]["through"] == ["R1", kind]
    st = b["p"]["strike"]
    assert (st["node"], st["at"]) == ("/M", "J4")
    assert [x["ref"] for x in st["parts"]] == ["R1"]
    b = _struck(tmp_path / "c", monkeypatch, [
        _conn("J4", "/OUT"), _r("R1", "/OUT", "/M", "33"), cap,
        _wire_part(kind, "/M", "/SIG")])
    st = b["p"]["strike"]
    assert [(x["ref"], x["nodes"]) for x in st["parts"]] == [
        ("R1", ["/OUT", "/SIG"]), ("C1", ["/OUT", "0"])]


def test_a_strike_is_not_led_where_it_cannot_come_from(tmp_path,
                                                       monkeypatch):
    """A diode away from the line, a supply behind a FET, another clamp's own
    diode and a bridge's output are no way in."""
    b = _struck(tmp_path, monkeypatch, [
        _d("D2", "/SIG", "/A"), _conn("J1", "/A"),
        _fet("Q1", "/G", "/SIG", "+5V"), _conn("J2", "+5V"),
        ("D3", "PESD5V0S1BA", "D_SOD-323", {"1": ("/SIG", "K"),
                                            "2": ("/B", "A")}),
        _conn("J3", "/B"), _fet("Q2", "/H", "/SIG", "/PH"),
        _fet("Q3", "/L", "/PH", "GND"), _conn("J4", "/PH")])
    assert b["esd_ports"]["at"] == []
    assert "no connector found on /SIG" in b["esd_ports"]["why"]
    assert "strike" not in b["p"]


def test_a_clamp_behind_a_fuse_is_said_to_share_the_strike(tmp_path,
                                                           monkeypatch):
    b = _fed(tmp_path, monkeypatch, [
        _conn("J1", "/IN"), ("D2", "PESD5V0S1BA", "D_SOD-323", {
            "1": ("/IN", "K"), "2": ("GND", "A")}),
        ("F1", "5A", "Fuse_1206", {"1": ("/IN", ""), "2": ("+12V", "")})])
    assert b["esd_ports"]["at"] == ["J1"]
    assert "D2 on /IN" in b["p"]["esd_report"]


def test_a_supply_soldered_to_pads_names_the_pads(tmp_path, monkeypatch):
    """PCB-0018-A: TP101 - reverse FET - clamp. No connector is made up."""
    b = _fed(tmp_path, monkeypatch, [
        ("TP1", "VM_IN", "TestPoint", {"1": ("/VM_IN", "")}),
        _fet("Q1", "/G", "+12V", "/VM_IN")])
    assert b["esd_ports"]["at"] == []
    assert "only the pads TP1 on /VM_IN" in b["esd_ports"]["why"]


def test_a_connector_outside_the_case_is_struck_before_one_inside(
        tmp_path, monkeypatch):
    both = [_conn("J3", "/IN3"), _r("R1", "/IN3", "/SIG", "10"),
            _conn("J4", "/OUT"), _r("R2", "/OUT", "/SIG")]
    cons = {"esd": {"internal": ["J3"]}}
    b = _struck(tmp_path / "a", monkeypatch, both, cons=cons)
    assert b["p"]["strike"]["at"] == "J4"
    b = _struck(tmp_path / "b", monkeypatch, both[:2], cons=cons)
    assert b["p"]["strike"]["at"] == "J3"
    assert "stays inside the case" in b["esd_ports"]["why"]


def test_a_jack_s_transformer_or_a_nearer_clamp_is_reported(
        tmp_path, monkeypatch):
    """A magjack's pair is behind its own transformer, so a fail there is no
    finding; its LED lead is not behind it. A second clamp at the connector
    takes the strike first."""
    jack = ("J1", "HR911105A", "RJ45_HanRun_HR911105A", {
        "1": ("/TXP", "TD+"), "2": ("/TXN", "TD-"), "9": ("/LED", "LED"),
        "8": ("GND", "GND")})
    b = _struck(tmp_path / "a", monkeypatch, [jack], "/TXP", "/TXP")
    assert "J1's own transformer" in b["p"]["esd_report"]
    b = _struck(tmp_path / "b", monkeypatch, [jack], "/LED", "/LED")
    assert "esd_report" not in b["p"]
    both = [_conn("J4", "/OUT"), _r("R1", "/OUT", "/SIG"),
            ("D2", "PESD5V0S1BA", "D_SOD-323", {
                "1": ("/OUT", "K"), "2": ("GND", "A")})]
    tmp_path.joinpath("c").mkdir()
    board = sim_blocks.sb.load_board(write_net(tmp_path / "c" / "t.net", [
        ("D1", "PESD5V0S1BA", "D_SOD-323", {
            "1": ("/SIG", "K"), "2": ("GND", "A")}),
        ("U1", "CH340B", "SOIC-16", {
            "5": ("/SIG", "RXD"), "16": ("+5V", "VCC"),
            "1": ("GND", "GND")}), *both]))
    parts = sim_blocks.sb.load_parts(None, board, [])
    rails = sim_blocks.sb.resolve_rails(board, parts, None, None, {})
    by = {o["id"]: o["p"] for o in sim_blocks.find_protect(
        sim_blocks.Board(board, parts, None, rails), [])}
    assert "D2 on /OUT" in by["prot:D1:/SIG"]["esd_report"]
    assert not {"strike", "esd_report"} & set(by["prot:D2:/OUT"])


def test_a_pin_is_judged_with_the_resistor_arced_over_and_holding(
        tmp_path, monkeypatch):
    """1 k before the clamp: the runs on the clamp are the ones a board
    without it gets, the runs at J4 put kilovolts across R1 and far less
    into the pin, and a verdict that turns on R1 holding is reported."""
    from eng.sim.bench import run_bench
    from eng.sim.blocks import protect
    bare = _struck(tmp_path / "a", monkeypatch, [_conn("J4", "/SIG")])
    res = _struck(tmp_path / "b", monkeypatch, [
        _conn("J4", "/OUT"), _r("R1", "/OUT", "/SIG")])
    specs = [protect.bench(b["p"]) for b in (bare, res)]
    names = [{a["name"] for a in s["analyses"]} for s in specs]
    assert names[1] - names[0] == {"esdup_p", "esdup_n", "esduphi_p",
                                   "esduphi_n"} and names[0] < names[1]
    r0, r1 = (run_bench(s) for s in specs)
    n0, n1 = ({m: v["nom"] for m, v in r["spread"].items()}
              for r in (r0, r1))
    same = [m for m in n0 if m.startswith(("esd_", "esdhi_"))]
    assert same and all(n1[m] == pytest.approx(n0[m]) for m in same)
    assert n1["esdarc_iic_tlp"] == pytest.approx(
        max(n0["esd_iic_tlp"], n0["esdhi_iic_tlp"]))
    assert n1["esdheld_iic_tlp"] < 0.2 * n1["esdarc_iic_tlp"]
    assert 5e3 < n1["esdup_r1_vpk"] < 9.3e3
    (ch,) = [c for c in r1["reported_checks"]
             if c["measure"] == "esdarc_iic_tlp"]
    assert "fails at R1 arced over" in ch["note"]
    said = sim_blocks._upstream_volts({**r1, "id": "x"},
                                      specs[1]["upstream"])
    assert said["at"] == "J4" and said["volts"]["R1"] > 5e3
    assert "kV across R1 while it holds" in ch["note"]


def test_an_esd_array_steers_into_its_rail_and_its_caps(tmp_path):
    """U2's VBUS pin on +5V: each I/O line is a block whose clamp is the
    array, with +5V and its 10.1 uF as the rail it pumps. U1's VCC is on
    the same net, so the pin's own diodes go to that rail node."""
    out, _ = _usblc6_board(tmp_path, "+5V")
    by = {o["id"]: o["p"] for o in out}
    assert {"prot:U2:/DM", "prot:U2:/DP"} <= set(by), list(by)
    p = by["prot:U2:/DM"]
    (c,) = p["clamps"]
    assert c["kind"] == "array" and c["rail"] == "+5V"
    assert c["nodes"] == ["/DM", "0"] and c["v_work"] == 5.0
    (rl,) = p["rails"]
    assert rl["node"] == "+5V" and rl["v"] == 5.0
    assert rl["c"] == pytest.approx(10.1e-6)
    assert p["protected"]["rail_node"] == "+5V"


def test_an_esd_array_s_rail_pieces_read_from_the_netlist(tmp_path):
    """A USB bridge's VBUS pin senses the bus: its I/O runs from VDD, so
    the pin's diodes are not on the array's rail. A cap behind a ferrite
    is open to an ESD edge and is left out, with a note. A rail pin whose
    name is not a power name is still the rail when its net's voltage is
    known."""
    cp = ("U1", "CP2102N", "QFN-24", {
        "4": ("/DP", "D+"), "5": ("/DM", "D-"), "6": ("+3V3", "VDD"),
        "8": ("+5V", "VBUS"), "3": ("GND", "GND")})
    reg = ("U3", "AP2112K-3.3", "SOT-23-5", {
        "1": ("+5V", "VIN"), "2": ("GND", "GND"), "5": ("+3V3", "VOUT")})
    out, _ = _usblc6_board(tmp_path / "a", "+5V", [reg], u1=cp)
    p = next(o for o in out if o["id"] == "prot:U2:/DM")["p"]
    # the pin is bounded by VDD's 3.3 V, not the VBUS pin's 5 V (#1724)
    assert p["protected"]["rail"] == 3.3, p["protected"]
    assert "rail_node" not in p["protected"], p["protected"]
    assert p["rails"][0]["node"] == "+5V"

    # VDD on a second 5 V rail: the pin's diodes go to VDD's net, not the
    # array's +5V that VBUS senses, though both read 5 V
    # (VBUS listed first: on a tie supply_net keeps the first net)
    cp5 = ("U1", "CP2102N", "QFN-24", {
        "8": ("+5V", "VBUS"), "4": ("/DP", "D+"), "5": ("/DM", "D-"),
        "6": ("+5V_B", "VDD"), "3": ("GND", "GND")})
    out, _ = _usblc6_board(tmp_path / "vdd5", "+5V", u1=cp5)
    p = next(o for o in out if o["id"] == "prot:U2:/DM")["p"]
    assert p["protected"]["rail"] == 5.0, p["protected"]
    assert "rail_node" not in p["protected"], p["protected"]

    # a VBUS-powered IC (a PD sink, VBUS its only power pin): its diodes
    # are on the array's rail
    pd = ("U1", "CYPD3177", "QFN-24", {
        "4": ("/DP", "DPLUS"), "5": ("/DM", "DMINUS"), "8": ("+5V", "VBUS"),
        "3": ("GND", "VSS")})
    out, _ = _usblc6_board(tmp_path / "pd", "+5V", u1=pd)
    p = next(o for o in out if o["id"] == "prot:U2:/DM")["p"]
    assert p["protected"]["rail"] == 5.0, p["protected"]
    assert p["protected"]["rail_node"] == "+5V", p["protected"]

    fb = [("FB1", "600R", "L_0603_1608Metric", {"1": ("+5V", ""),
                                                 "2": ("/5VF", "")})]
    out, _ = _usblc6_board(tmp_path / "b", "+5V", fb, c1_net="/5VF")
    o = next(o for o in out if o["id"] == "prot:U2:/DM")
    assert o["p"]["rails"][0]["c"] == pytest.approx(0.1e-6), o["p"]
    assert any("behind an inductor" in n for n in o["notes"]), o["notes"]

    out, _ = _usblc6_board(tmp_path / "c", "+5V", vbus_fn="VP")
    o = next(o for o in out if o["id"] == "prot:U2:/DM")
    assert o["p"]["clamps"][0]["rail"] == "+5V", o["notes"]
    assert o["p"]["rails"][0]["c"] == pytest.approx(10.1e-6)


@pytest.mark.parametrize("vbus,extra,said", [
    ("unconnected-(U2-VBUS-Pad5)", (), "no connected rail pin"),
    ("/VB", [("R9", "10k", "R_0402_1005Metric",
              {"1": ("/VB", ""), "2": ("/X", "")})], "no known voltage"),
])
def test_an_esd_array_whose_rail_is_open_or_unknown_clamps_alone(
        tmp_path, vbus, extra, said):
    """An open VBUS pin, or one on a net of unknown voltage: no rail, so
    the central clamp alone takes the strike (the worse case for the
    line), and the note says why."""
    out, _ = _usblc6_board(tmp_path, vbus, extra)
    o = next(o for o in out if o["id"] == "prot:U2:/DM")
    (c,) = o["p"]["clamps"]
    assert c["kind"] == "array" and c["rail"] is None
    assert not o["p"].get("rails")
    assert "rail_node" not in o["p"]["protected"]
    assert any(said in n for n in o["notes"]), o["notes"]


def test_esd_array_bench_pieces():
    """The strike's charge per kV is the integral of the IEC current; the
    steering diode's drop; and a rail_node that is not a rail is refused."""
    from eng.sim.blocks import protect
    expr = protect._esd_expr().replace("pwr(", "pow(")
    dt, q, t = 1e-12, 0.0, 0.0
    f = eval("lambda time: " + expr, {"pow": pow, "exp": math.exp})
    while t < 2e-6:  # trapezoid, 1 ps steps over the first 100 ns
        h = dt if t < 1e-7 else 1e-10
        q += (f(t) + f(t + h)) / 2 * h / 4  # the expr is at 4 kV
        t += h
    assert q == pytest.approx(protect.ESD_Q_PER_KV, rel=0.01)
    # the standard counts its 30 ns from a tenth of the first peak
    peak = max(f(k * 1e-12) for k in range(1, 5000))
    assert f(protect.ESD_T10) == pytest.approx(peak / 10, rel=0.02)
    assert f(protect.ESD_T10 + 30e-9) / 4 == pytest.approx(2.0, rel=0.01)
    # #1725: the TLP window reads the second peak, near "2 A TLP for 1 kV"
    # (TI SBOA304), not the first (3.73 A/kV at 1.46 ns in this fit)
    n = 1400
    win = [f(protect.TLP_FROM + k * (protect.ESD_END - protect.TLP_FROM)
             / n) / 4 for k in range(n + 1)]
    assert max(win) == pytest.approx(2.24, abs=0.02)
    first = max((f(k * 1e-11) / 4, k * 1e-11) for k in range(300))
    assert first[0] == pytest.approx(3.73, abs=0.01)
    assert first[1] == pytest.approx(1.46e-9, abs=0.02e-9)
    assert protect.steer_vf(1e-3) == pytest.approx(0.533, abs=0.002)
    assert protect.steer_vf(10) == pytest.approx(
        0.025693 * math.log(1e13) + 5, rel=1e-6)
    with pytest.raises(ValueError, match="unidirectional"):
        protect.bench({
            "line": "L", "protected": {"node": "L", "rail": None},
            "clamps": [{"ref": "U2", "nodes": ["L", "GND"], "vbr": 6.1,
                        "vc": 17, "ipp": 5, "kind": "array", "rail": None,
                        "bidir": True}],
            "esd": {"kv": 8}})
    with pytest.raises(ValueError, match="rail_node"):
        protect.bench({
            "line": "L", "protected": {"node": "L", "rail": 3.3,
                                       "rail_node": "+5V"},
            "clamps": [{"ref": "U2", "nodes": ["L", "GND"], "vbr": 6.1,
                        "vc": 17, "ipp": 5, "kind": "array", "rail": None}],
            "esd": {"kv": 8}})


@pytest.mark.parametrize("text, ohms", [
    ("800m\u03a9@100kHz", 0.8), ("2.3\u03a9@100kHz", 2.3),
    ("22uF 16V solid tantalum ESR 0.8ohm", 0.8), ("15 m\u03a9", 0.015),
    ("15 mOhm max", 0.015), ("100nF X7R 50V", None), ("", None),
    (None, None),
])
def test_a_resistance_is_read_out_of_a_text(text, ohms):
    """parse_value reads "15 m\u03a9" as 15 ohm and "800m\u03a9@100kHz" as
    nothing; "X7R" is not 7 ohm."""
    got = sim_blocks.ohms_in(text)
    assert got == (pytest.approx(ohms) if ohms else None)


def _ldo_with(tmp_path, caps, attrs=None, cons=None,
              mpn="AP2112K-3.3TRG1"):
    gnd = ("GND", "")
    parts = [
        ("J1", "Barrel_Jack", "BarrelJack", {"1": ("+5V", ""), "2": gnd}),
        ("U1", mpn, "SOT-23-5", {
            "1": ("+5V", "VIN"), "2": ("GND", "GND"), "3": ("+5V", "EN"),
            "5": ("+3V3", "VOUT")}),
        *((ref, val, fp, {"1": ("+3V3", ""), "2": gnd})
          for ref, val, fp in caps)]
    regs, skipped = _regs(tmp_path, parts, attrs, cons)
    assert len(regs) == 1, skipped
    return regs[0]


TANT = ("C1", "22uF 16V tantalum", "CASE-B_3528")
CER = ("C2", "1uF", "C_0402")
ESR_KEY = "Equivalent Series Resistance(ESR)"


@pytest.mark.parametrize("kind, least", [("ldo", 11), ("buck", 3),
                                         ("boost", 2)])
def test_every_load_step_row_says_where_it_was_read(kind, least):
    rows = sim_blocks._rows(f"{kind}_load_step.yaml", "regulators")
    assert len(rows) >= least
    for r in rows:
        assert sim_blocks._row([r], r["mpn"]) is r
        assert r["verified"] is True and r["doc"] in " ".join(
            r["source"].split())
        for part in (r"\bp\. \d", r"URL\s+https://", r"sha256\s+[0-9a-f]{64}\b"):
            assert re.search(part, r["source"]), (r["match"], part)
        for x in r["plots"]:
            at = (r["match"], x["where"])
            assert set(x) <= {"from_a", "to_a", "edge_us", "slew_a_us", "vout",
                              "cout_uf", "dip_v", "ovs_v", "where",
                              *([] if kind == "ldo" else ["l_uh"])}, at
            assert kind == "ldo" or 0.1 <= x["l_uh"] <= 100, at
            assert re.match(r"p\. \d", x["where"]), at
            assert not ("edge_us" in x and "slew_a_us" in x), at
            assert (x["from_a"] or 0) < x["to_a"] <= 4, at
            assert 0.1 <= x["cout_uf"] <= 100, at
            assert x["dip_v"] is not None or x["ovs_v"] is not None, at
            for k in ("dip_v", "ovs_v"):    # volts, not millivolts
                assert x[k] is None or 0.001 < x[k] < 1, at


def _step_said(r):
    """What the report says about an LDO's load step: in `assumed`, and
    beside the dip and the overshoot."""
    spec = sim_blocks.regulator_spec(r)
    a = [x for x in spec["assumed"] if "load step:" in x]
    why = {b["measure"]: b["why"] for b in spec["bounds"]}
    assert len(a) == 1
    return a[0], why["step_dip"], why["step_ovs"]


@pytest.mark.parametrize("mpn, dip, ovs", [
    # the worst of four plots, not the 39 mV of the first
    ("TPS7A2033PDBVR", "169 mV (0.06 of 2.8 V) for 0 to 300 mA in 1 us with "
     "1 uF (TI SBVS338H p. 17 Fig 5-55", "20 mV (0.0071 of 2.8 V) for 1 to "
     "300 mA in 0.2 us"),
    ("TLV75733PDBVR", None, None),
    # its sheet doesn't say the output voltage, so no share of it is printed
    ("TPS7A0518PDBVR", "794 mV for 0 to 200 mA at 0.2 A/us with 1 uF",
     "418 mV for 1 to 200 mA at 0.2 A/us"),
    ("TPS7A0218PDBVR", "215 mV (0.12 of 1.8 V) for 0 to 200 mA in 1 us",
     "90 mV"),
    ("TLV76733DRVR", "375 mV (0.11 of 3.3 V) for 1 to 1000 mA at 0.5 A/us",
     "260 mV"),
])
def test_an_ldos_report_shows_the_step_its_own_sheet_measured(
        tmp_path, mpn, dip, ovs):
    r = _ldo_with(tmp_path, [CER], mpn=mpn)
    said, why_dip, why_ovs = _step_said(r)
    assert "300 kHz assumed for the loop" in said
    assert "its data sheet measured" in said and "mV" in said
    for want, why in ((dip, why_dip), (ovs, why_ovs)):
        assert "its data sheet measured" in why
        if want:
            assert want in why and want in said


@pytest.mark.parametrize("mpn", ["AMS1117-3.3", "XC6206P332MR"])
def test_an_ldo_not_in_the_table_says_so(tmp_path, mpn):
    r = _ldo_with(tmp_path, [CER], mpn=mpn)
    said, why_dip, why_ovs = _step_said(r)
    assert "300 kHz assumed for the loop" in said
    assert f"no ldo_load_step.yaml row for {mpn}" in said
    assert "step_sheet" not in r["p"]
    assert "data sheet measured" not in why_dip + why_ovs


def test_a_sheet_without_an_overshoot_gives_only_the_dip(tmp_path):
    r = _ldo_with(tmp_path, [CER])          # AP2112K
    _, why_dip, why_ovs = _step_said(r)
    assert set(r["p"]["step_sheet"]) == {"step_dip"}
    assert "its data sheet measured" in why_dip
    assert "its data sheet measured" not in why_ovs


def _buck_reg(tmp_path, mpn):
    regs, skipped = _regs(tmp_path, _buck(mpn))
    assert len(regs) == 1, skipped
    return regs[0]


def test_a_buck_the_model_gets_wrong_shows_the_step_its_sheet_measured(
        tmp_path):
    """The SY8089A1: the bench has it three times too deep, so the sheet's
    worst plot stands beside the number."""
    spec = sim_blocks.regulator_spec(_buck_reg(tmp_path, "SY8089A1AAC"))
    why = {b["measure"]: b["why"] for b in spec["bounds"]}
    assert ("its data sheet measured 64 mV (0.036 of 1.8 V) for 200 to 2000 mA "
            "(edge not stated) with 10 uF and 1 uH (Silergy AN_SY8089A1 p. 6 "
            "Load Transient, the worst of 2: 24 to 64 mV)") in why["step_dip"]
    assert "its data sheet measured 78 mV" in why["step_ovs"]
    assert not [m for m, w in why.items() if "data sheet measured" in w
                and m not in ("step_dip", "step_ovs")]


def test_a_buck_without_a_row_says_nothing_of_a_sheets_step(tmp_path):
    r = _buck_reg(tmp_path, "TPS54302DDCR")
    assert "step_sheet" not in r["p"]
    assert "data sheet measured" not in str(
        [b["why"] for b in sim_blocks.regulator_spec(r)["bounds"]])


@pytest.mark.parametrize("make, mpn", [
    (lambda t, m: _ldo_with(t, [CER], mpn=m), "TPS7A2033PDBVR"),
    (_buck_reg, "SY8089A1AAC"), (_buck_reg, "TPS563201DDCR"),
    (_buck_reg, "TPS564201DDCR")])
def test_the_sheets_step_is_words_and_never_an_input(tmp_path, make, mpn):
    """The deck and the limits are the same with and without it."""
    r = make(tmp_path, mpn)
    assert "step_sheet" in r["p"]
    bare = {**r, "p": {k: v for k, v in r["p"].items() if k != "step_sheet"}}
    a, b = (sim_blocks.regulator_spec(x) for x in (r, bare))
    for x in (a, b):
        x["bounds"] = [{k: v for k, v in y.items() if k != "why"}
                       for y in x["bounds"]]
    for k in ("analyses", "params", "tol", "bounds", "missing"):
        assert a[k] == b[k], k


@pytest.mark.parametrize("cap, attrs, cons, esr, src", [
    (TANT, {"C1": {ESR_KEY: "2.3\u03a9@100kHz"}}, None, 2.3, "parts data"),
    (("C1", "22uF 16V tantalum ESR 0.8ohm", "CASE-B_3528"), None, None, 0.8,
     "value text"),
    (TANT, {"C1": {ESR_KEY: "2.3\u03a9"}},
     {"ldo_caps": {"C1": {"esr_ohm": 3.0}}}, 3.0, "ldo_caps"),
])
def test_a_bulk_output_caps_own_esr_is_used(tmp_path, cap, attrs, cons, esr,
                                            src):
    r = _ldo_with(tmp_path, [cap], attrs, cons)
    assert r["p"]["esr"] == pytest.approx(esr)
    assert r["p"]["cout"] == pytest.approx(22e-6)
    assert "esr_unknown" not in r["p"] and "cfast" not in r["p"]
    assert src in r["esr_src"]


def test_ceramics_beside_a_tantalum_are_their_own_branch(tmp_path):
    """In one lump the ceramic would get the tantalum's ESR, or the
    tantalum the ceramic's."""
    r = _ldo_with(tmp_path, [TANT, CER], {"C1": {ESR_KEY: "2.3\u03a9"}})
    assert r["p"]["cout"] == pytest.approx(22e-6)
    assert r["p"]["esr"] == pytest.approx(2.3)
    assert 0 < r["p"]["cfast"] <= 1e-6
    assert r["p"]["esr_fast"] == pytest.approx(0.015)


def test_two_bulk_caps_share_their_esr(tmp_path):
    r = _ldo_with(tmp_path, [TANT, ("C3", *TANT[1:])],
                  {c: {ESR_KEY: "2\u03a9"} for c in ("C1", "C3")})
    assert r["p"]["esr"] == pytest.approx(1.0)
    assert r["p"]["cout"] == pytest.approx(44e-6)


@pytest.mark.parametrize("cap", [
    TANT, ("C1", "22uF", "CASE-A_3216"), ("C1", "100uF", "CP_Elec_6.3x7.7"),
    ("C1", "330uF/16V", "CAP-TH_BD6.3-P2.50-D1.0-FD"),
    ("C1", "470uF 2.5V polymer", "CP_EIA-7343-20_Kemet-V"),
])
def test_a_bulk_cap_with_no_stated_esr_is_unknown(tmp_path, cap):
    """It was taken as a 5 mOhm ceramic, which passes a load step that the
    real capacitor's ohms may fail."""
    r = _ldo_with(tmp_path, [cap, CER])
    assert r["p"]["esr_unknown"].startswith("C1 (")
    assert "C2" not in r["p"]["esr_unknown"]


def test_ceramics_alone_get_the_esr_of_their_size(tmp_path):
    """The block took 5 mOhm however many there were, and read the phase
    margin of two boards with five of them 13 deg too high."""
    r = _ldo_with(tmp_path, [CER, ("C3", "10uF", "C_0805")])
    each = [sim_blocks.pdnlib.esr_default(c) for c in (1e-6, 10e-6)]
    assert r["p"]["esr"] == pytest.approx(1 / sum(1 / e for e in each))
    assert not {"cfast", "esr_fast", "esr_unknown"} & set(r["p"])
    assert "C2 C3 by size" in r["esr_src"]


def test_five_large_ceramics_are_under_a_milliohm(tmp_path):
    r = _ldo_with(tmp_path, [(f"C{i}", "22uF", "C_0805")
                             for i in range(1, 6)])
    assert r["p"]["esr"] == pytest.approx(0.8e-3)


def test_a_ceramics_stated_esr_is_used(tmp_path):
    r = _ldo_with(tmp_path, [CER], {"C2": {ESR_KEY: "9m\u03a9"}})
    assert r["p"]["esr"] == pytest.approx(0.009)
    assert "C2 as stated" in r["esr_src"]


def test_the_sequence_counts_every_output_capacitor(tmp_path):
    """The rail a sequence charges is the bulk and the ceramics."""
    gnd = ("GND", "")
    ldo = ("AP2112K-3.3TRG1", "SOT-23-5")
    parts = [("J1", "Barrel_Jack", "BarrelJack", {"1": ("+5V", ""),
                                                 "2": gnd})]
    for u, out, name in (("U1", "+3V3", ldo[0]),
                         ("U2", "+1V8", "AP2112K-1.8TRG1")):
        parts.append((u, name, ldo[1], {
            "1": ("+5V", "VIN"), "2": ("GND", "GND"), "3": ("+5V", "EN"),
            "5": (out, "VOUT")}))
    for ref, val, fp, net in (("C1", "22uF tantalum", "CASE-B_3528", "+3V3"),
                              ("C2", "10uF", "C_0805", "+3V3"),
                              ("C4", "1uF", "C_0402", "+1V8")):
        parts.append((ref, val, fp, {"1": (net, ""), "2": gnd}))
    (tmp_path / "net").mkdir()
    board = sim_blocks.sb.load_board(
        write_net(tmp_path / "net" / "b.net", parts))
    pd = sim_blocks.sb.load_parts(None, board, [])
    bd = sim_blocks.Board(board, pd, None, sim_blocks.sb.resolve_rails(
        board, pd, None, None, {}))
    regs = sim_blocks.find_regulators(bd, [])
    seq = sim_blocks.sequence_spec(bd, regs, [])
    r = next(r for r in regs if r["out"] == "+3V3")
    rail = next(r for r in seq["p"]["rails"] if r["name"] == "+3V3")
    assert rail["cout"] == r["cout_dc"] == pytest.approx(
        22e-6 + r["p"]["cfast"])
    assert rail["cout"] > 25e-6


@pytest.mark.parametrize("fp, said", [
    ("C0805", False), ("passives:C0603", False), ("C_0805", False),
    ("CAP-ODD-SHAPE", True)])
def test_an_output_cap_of_no_stated_kind_is_named(tmp_path, fp, said):
    """A plain chip outline is a ceramic; anything else that nothing
    describes is taken as one and the report says so."""
    spec = sim_blocks.regulator_spec(_ldo_with(tmp_path, [("C1", "22uF",
                                                          fp)]))
    assert any("C1 taken as ceramic" in a for a in spec["assumed"]) is said


# ------------------------------------------------ which ports get a surge

def _fed(tmp_path, monkeypatch, comps, ports=None, line="+12V", **esd):
    """D1 clamps `line`, which feeds U1's VCC; surge.ports as given -> its
    block."""
    cons = {"surge": {"ports": ports or {}}, "esd": esd,
            "voltages": [{"net": line, "voltage": 12}]}
    monkeypatch.setattr(
        sim_blocks.surgelib, "load_clamp_table", lambda *_a: [
            {**r, "_m": re.compile(r["match"], re.I)} for r in ESD_ROW])
    tmp_path.mkdir(exist_ok=True)
    board = sim_blocks.sb.load_board(write_net(tmp_path / "t.net", [
        ("D1", "PESD5V0S1BA", "D_SOD-323", {
            "1": (line, "K"), "2": ("GND", "A")}),
        ("U1", "CH340B", "SOIC-16", {
            "16": (line, "VCC"), "1": ("GND", "GND")}), *comps]))
    parts = sim_blocks.sb.load_parts(None, board, [])
    rails = sim_blocks.sb.resolve_rails(board, parts, cons, None, {})
    return next(b for b in sim_blocks.find_protect(
        sim_blocks.Board(board, parts, cons, rails), [])
        if b["ref"] == "D1")


def _dc(**kw):
    return {"kind": "dc_power", **kw}


@pytest.mark.parametrize("port, surge, verdict", [
    (_dc(cable_m=2), None, "not needed"),
    (_dc(cable_m=40), {"kv": 0.5, "z": 2.0}, "judged"),
    (_dc(cable_m=2, level_kv=1), {"kv": 1.0, "z": 2.0}, "judged"),
    (_dc(no_surge="its own adapter"), None, "not needed"),
    ({"kind": "signal", "outdoor": True}, {"kv": 1.0, "z": 42.0}, "judged"),
    (_dc(), {"kv": 0.5, "z": 2}, "not stated"),
    (_dc(cable_m=2, nets=["OTHER"]), {"kv": 0.5, "z": 2}, "not stated"),
    (None, {"kv": 0.5, "z": 2}, "not stated")])
def test_a_supply_s_surge_is_what_its_port_says(tmp_path, monkeypatch, port,
                                                surge, verdict):
    b = _fed(tmp_path, monkeypatch, [_conn("J1", "+12V")],
             {"J1": port} if port else None)
    assert (b["p"]["surge"], b["surge_ports"]["surge"]) == (surge, verdict)
    assert ("surge_report" in b["p"]) == (verdict == "not stated")
    if verdict == "not stated":
        assert "J1" in b["p"]["surge_report"]
        assert "cable_m" in b["p"]["surge_report"]
    if port and "no_surge" in port:
        assert "its own adapter" in b["surge_ports"]["why"]


def _d(ref, a, k):
    return (ref, "SS34", "D_SMA", {"1": (k, "K"), "2": (a, "A")})


def _fet(ref, g, d, s):
    return (ref, "AO3401A", "SOT-23", {"1": (g, "G"), "2": (s, "S"),
                                       "3": (d, "D")})


def test_the_port_is_found_through_a_fuse_a_diode_and_a_fet(tmp_path,
                                                            monkeypatch):
    fuse = ("F1", "5A", "Fuse_1206", {"1": ("/IN", ""), "2": ("/F", "")})
    b = _fed(tmp_path, monkeypatch, [
        _conn("J1", "/IN"), fuse, _d("D2", "/F", "/G"),
        _fet("Q1", "/GATE", "/G", "+12V"), _conn("J9", "/GATE"),
        # a bridge's output is a motor's wire, a diode away from the line
        # blocks, and a 1 k is no way in
        _fet("Q2", "/HI", "+12V", "/PH"), _fet("Q3", "/LO", "/PH", "GND"),
        _conn("J3", "/PH"), _d("D3", "+12V", "/OUT"), _conn("J4", "/OUT"),
        _r("R1", "+12V", "/LED"), _conn("J5", "/LED")])
    assert [(x["ref"], x["through"]) for x in b["surge_ports"]["ports"]] == [
        ("J1", ["Q1", "D2", "F1"])]


def test_every_port_on_the_line_has_to_be_stated(tmp_path, monkeypatch):
    two = [_conn("J1", "+12V"), _conn("J2", "+12V")]
    b = _fed(tmp_path / "a", monkeypatch, two, {"J1": _dc(cable_m=2)})
    assert b["surge_ports"]["surge"] == "not stated"
    assert "J2" in b["p"]["surge_report"]
    assert "J1" not in b["p"]["surge_report"]
    # one that stays in the case is no cable port, and the worst one counts
    b = _fed(tmp_path / "b", monkeypatch, two, {"J1": _dc(cable_m=2)},
             internal=["J2"])
    assert b["p"]["surge"] is None
    b = _fed(tmp_path / "c", monkeypatch, two,
             {"J1": _dc(cable_m=40), "J2": _dc(level_kv=2)})
    assert b["p"]["surge"] == {"kv": 2.0, "z": 2.0}


def test_a_line_with_no_connector_can_be_named_by_its_net(tmp_path,
                                                          monkeypatch):
    b = _fed(tmp_path / "a", monkeypatch, [])
    assert b["surge_ports"]["surge"] == "not stated"
    assert "no connector found for +12V" in b["p"]["surge_report"]
    b = _fed(tmp_path / "b", monkeypatch, [],
             {"J1": _dc(cable_m=3, nets=["+12*"])})
    assert b["p"]["surge"] is None


def test_a_supply_fed_out_through_a_ptc_is_said_to_be_an_output(
        tmp_path, monkeypatch):
    """PCB-0018-A's D706: +5V, a regulator's output - PTC - clamp - J701."""
    ldo = ("U2", "AP2112K-5.0", "SOT-23-5", {
        "1": ("+12V", "VIN"), "2": ("GND", "GND"), "3": ("+12V", "EN"),
        "5": ("+5V", "VOUT")})
    ptc = ("F1", "0.2A PTC", "Fuse_1206", {"1": ("+5V", ""),
                                           "2": ("+5V_EXT", "")})
    cap = ("C1", "10uF", "C_0805", {"1": ("+5V", ""), "2": ("GND", "")})
    b = _fed(tmp_path, monkeypatch, [_conn("J1", "+5V_EXT"), ldo, ptc, cap,
                                     _conn("J2", "+12V")], line="+5V_EXT")
    port, = b["surge_ports"]["ports"]
    assert (port["ref"], port["output"]) == ("J1", True)
    assert "feeds a supply made here" in b["p"]["surge_report"]


@needs_ngspice
def test_an_unstated_surge_is_reported_and_a_short_cable_gets_none(tmp_path):
    """The same board as `report`, whose J1 is stated as 40 m."""
    for name, port in (("none", None), ("short", _dc(cable_m=2))):
        ws = tmp_path / name
        ws.mkdir()
        cons = ws / "c.json"
        cons.write_text(json.dumps(
            {"surge": {"ports": {"J1": port}}} if port else {}))
        # the clamp and its connector alone: the rest has its own tests
        net = write_net(ws / "syn.net", BOARD[:3] + [
            ("U9", "CH340B", "SOIC-16", {"16": ("+12V", "VCC"),
                                         "1": ("GND", "GND")})])
        assert sim_blocks.main([
            "--net", str(net), "--no-fetch", "--constraints", str(cons),
            "--workspace", str(ws), "--model-cache", str(ws / "m")]) == 0
        rep = json.loads((ws / "reports" / "sim_blocks.json").read_text())
        assert not [f for f in rep["findings"]
                    if "surge" in str(f["measure"])]
        said = [r for r in rep.get("reported", [])
                if r["measure"] == "surge_d1_ipk"]
        row, = rep["surge_ports"]
        assert row["block"] == "prot:D1:+12V"
        if port:
            assert not said and row["surge"] == "not needed"
        else:
            assert "J1" in said[0]["note"] and row["surge"] == "not stated"

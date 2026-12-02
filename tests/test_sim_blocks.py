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
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import sim_blocks  # noqa: E402
from lib import env  # noqa: E402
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
    rc = sim_blocks.main(["--net", str(net), "--no-fetch", "--workers", "4",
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
    seq = ids["seq:+12V"]
    assert seq["_5v_tpg"] < seq["_3v3_t90"] <= seq["t_all"]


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


@needs_ngspice
def test_board_with_no_blocks(tmp_path):
    (tmp_path / "net").mkdir()
    net = write_net(tmp_path / "net" / "x.net", BOARD[:1])
    assert sim_blocks.main(["--net", str(net), "--no-fetch"]) == 0
    rep = json.loads((tmp_path / "reports" / "sim_blocks.json").read_text())
    assert rep["status"] == "pass"
    assert rep["coverage"]["blocks"] == 0 and rep["coverage"]["ratio"] is None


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

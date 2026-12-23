"""check_rf_match (#488): the populated matching network vs the load it
feeds. Known answers on the rf4 golden's 868 MHz pi (C14 5.6 pF / L2 6.8 nH
/ C15 8.2 pF between the RFM95W and the SMA): designed for 25+j12 ohm it
gives ~19 dB across 863-870 MHz; the planted mutant (C15 82 pF) ~1 dB."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import check_rf_match  # noqa: E402
import rfmatch  # noqa: E402

GOLD = ROOT / "tests" / "golden" / "rf4" / "rf4.kicad_pcb"
MUT = ROOT / "tests" / "golden" / "mutants" / "rf-match-decade"
ENTRY = {"load": "J1", "zin": "25+j12@868M", "band_hz": [863e6, 870e6]}


def _board(tmp_path, *edits):
    text = GOLD.read_text(encoding="utf-8")
    for old, new in edits:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    p = tmp_path / "rf4.kicad_pcb"
    p.write_text(text, encoding="utf-8")
    return p


def _run(pcb, *entries, base=None):
    return check_rf_match.check(pcb, {"rf_match": list(entries)}, base)


def test_golden_pi_walks_and_passes():
    vios, facts = _run(GOLD, ENTRY)
    assert vios == []
    net = facts["networks"][0]
    assert [(e["ref"], e["where"], e["kind"]) for e in net["elements"]] == [
        ("C15", "shunt", "C"), ("L2", "series", "L"), ("C14", "shunt", "C")]
    assert net["nets"] == ["/RF_FEED", "/RF1"]
    assert net["stop"] == "source" and net["at"] == ["U1"]
    assert 17 < net["rl_min_db"] < 21


def test_planted_mutant_is_caught():
    cons = json.loads((MUT / "constraints.json").read_text())
    vios, facts = check_rf_match.check(MUT / "rf4.kicad_pcb", cons, MUT)
    assert [v["kind"] for v in vios] == ["rf_match_rl"]
    v = vios[0]
    assert "C15" in v["refs"] and "J1" in v["refs"]
    assert v["rl_min_db"] < 3
    assert v["source"] == "check_rf_match" and v["severity"] == "warning"
    assert "rf_synth match --z 25" in v["msg"]


def test_cli_contract(tmp_path):
    cp = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_rf_match.py"),
         "--pcb", str(MUT / "rf4.kicad_pcb"), "--constraints",
         str(MUT / "constraints.json")], capture_output=True, text=True)
    assert cp.returncode == 1
    assert json.loads(cp.stdout)["violations"][0]["kind"] == "rf_match_rl"
    cp = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_rf_match.py"),
         "--pcb", str(GOLD)], capture_output=True, text=True)
    assert cp.returncode == 0
    out = json.loads(cp.stdout)
    assert out["checked"][0]["networks"] == []


def test_wrong_antenna_fails_the_golden_values():
    vios, _ = _run(GOLD, dict(ENTRY, zin="150-j80@868M"))
    assert [v["kind"] for v in vios] == ["rf_match_rl"]
    vios, _ = _run(GOLD, dict(ENTRY, zin="150-j80@868M", rl_db=1))
    assert vios == []


def test_dnp_shunt_is_open_and_zero_ohm_links_join(tmp_path):
    pcb = _board(tmp_path, ('"Value" "5.6pF"', '"Value" "DNP"'))
    _, facts = _run(pcb, ENTRY)
    assert [e["ref"] for e in facts["networks"][0]["elements"]] == \
        ["C15", "L2"]
    pcb = _board(tmp_path, ('"Reference" "L2"', '"Reference" "R2"'),
                 ('"Value" "6.8nH"', '"Value" "0R"'))
    _, facts = _run(pcb, ENTRY)
    net = facts["networks"][0]
    assert [e["ref"] for e in net["elements"]] == ["C15", "C14"]
    assert net["nets"] == ["/RF_FEED", "/RF1"]


def test_unknown_value_and_missing_load(tmp_path):
    pcb = _board(tmp_path, ('"Value" "6.8nH"', '"Value" "L_RF"'))
    vios, _ = _run(pcb, ENTRY)
    assert [(v["kind"], v["refs"]) for v in vios] == [
        ("rf_match_value_unknown", ["L2"])]
    vios, _ = _run(GOLD, dict(ENTRY, load="AE9"))
    assert [v["kind"] for v in vios] == ["rf_match_no_network"]
    # a net with nothing passive on it: no network
    vios, _ = _run(GOLD, {"net": "/MISO", "zin": "50@868M"})
    assert [v["kind"] for v in vios] == ["rf_match_no_network"]


def test_s1p_load_relative_to_constraints(tmp_path):
    freqs = [850e6 + 1e6 * i for i in range(31)]
    lum = rfmatch.Load(z0=25 + 12j, f0=868e6)
    (tmp_path / "ant.s1p").write_text(
        rfmatch.write_s1p(freqs, [lum.z(f) for f in freqs]))
    vios, facts = _run(GOLD, {"load": "J1", "s1p": "ant.s1p",
                              "band_hz": [863e6, 870e6]}, base=tmp_path)
    assert vios == []
    assert facts["networks"][0]["rl_min_db"] == pytest.approx(
        _run(GOLD, ENTRY)[1]["networks"][0]["rl_min_db"], abs=0.05)


def test_bad_constraints_raise():
    import checklib
    for bad in ([{"load": "J1"}], [{"zin": "50@1G"}], "x",
                [{"load": "J1", "zin": "50@1G", "foo": 1}],
                [{"load": "J1", "zin": "-5@1G"}]):
        with pytest.raises(checklib.CheckError):
            check_rf_match.check(GOLD, {"rf_match": bad})


def test_comment_keys_pass_and_typos_still_stop():
    """#1097: a `_why` on an entry, or a `_note` beside the loads in the
    keyed form, passes as constraints_lint passes it; a typo still stops."""
    import checklib
    want = _run(GOLD, ENTRY)[0]
    assert _run(GOLD, dict(ENTRY, _why="868 MHz chip antenna"))[0] == want
    keyed = {"_note": "measured on the VNA", "J1": {
        k: v for k, v in ENTRY.items() if k != "load"}}
    assert check_rf_match.check(GOLD, {"rf_match": keyed})[0] == want
    with pytest.raises(checklib.CheckError, match="unknown keys"):
        _run(GOLD, dict(ENTRY, band_hzz=[1, 2]))


def test_constraints_lint_knows_rf_match(tmp_path):
    p = tmp_path / "constraints.json"
    p.write_text(json.dumps({"rf_match": [ENTRY], "rf_matchx": 1}))
    cp = subprocess.run([sys.executable, str(ROOT / "scripts" /
                                             "constraints_lint.py"),
                         "--file", str(p)], capture_output=True, text=True)
    vios = json.loads(cp.stdout)["violations"]
    msgs = [v["msg"] for v in vios]
    assert all("'rf_match'" not in m.split(" - ")[0] for m in msgs)
    assert any("did you mean 'rf_match'" in m for m in msgs)
    p.write_text(json.dumps({"rf_match": 5}))
    cp = subprocess.run([sys.executable, str(ROOT / "scripts" /
                                             "constraints_lint.py"),
                         "--file", str(p)], capture_output=True, text=True)
    assert any(v.get("kind") == "bad_type" for v in
               json.loads(cp.stdout)["violations"])


# --- #1598: a power stage's load and its switch node ------------------------
# rf4's golden pi shows its radio pin 40-j14 ohm at 868 MHz (1.0 pF of it the
# pin net's own copper), and that net holds 5.6 pF in C14.

TARGET = {"load": "J1", "zin": "25+j12@868M", "z_target": "40-j14@868M",
          "z_tol_ohm": 3}
SHUNT = {"net": "/RF1", "fets": ["U1"], "coss_pf": 2, "band_pf": [7.7, 9.5]}
C15_10P = ('"Value" "8.2pF"', '"Value" "10pF"')


def _c14(value):
    return ('"Value" "5.6pF"', f'"Value" "{value}"')


def _shunt(pcb=GOLD, parts_dir=None, **over):
    c = {k: v for k, v in dict(SHUNT, **over).items() if v is not None}
    vios, facts = check_rf_match.check(
        pcb, {"rf_match": [{"c_shunt": c}]}, None, parts_dir)
    return vios, facts["networks"][0]["c_shunt"]


@pytest.mark.parametrize("mutant,kind,ref,severity", [
    ("rf-match-ztarget", "rf_match_z_target", "C15", "error"),
    ("rf-match-cshunt", "rf_match_c_shunt", "C14", "warning")])
def test_power_mutants_fail_and_the_golden_passes(mutant, kind, ref,
                                                  severity):
    d = MUT.parent / mutant
    cons = json.loads((d / "constraints.json").read_text())
    vios, _ = check_rf_match.check(d / "rf4.kicad_pcb", cons, d)
    assert [(v["kind"], v["severity"]) for v in vios] == [(kind, severity)]
    assert ref in vios[0]["refs"]
    assert check_rf_match.check(GOLD, cons, d)[0] == []


def test_z_target_reads_the_network_not_only_return_loss(tmp_path):
    """One E12 step on C15: 20 dB into 50 ohm, and 14 ohm off the target."""
    pcb = _board(tmp_path, C15_10P)
    vios, facts = _run(pcb, dict(TARGET, rl_db=10))
    assert [v["kind"] for v in vios] == ["rf_match_z_target"]
    net = facts["networks"][0]
    assert net["rl_min_db"] > 19 and 12 < net["z_off_ohm"] < 15
    assert vios[0]["z"] == net["z"] and "tolerance 3 ohm" in vios[0]["msg"]
    # the same miss inside a wider tolerance passes
    assert _run(pcb, dict(TARGET, z_tol_ohm=15))[0] == []


def test_return_loss_is_judged_beside_a_target_only_when_asked():
    """25+j12 straight at the pin is a poor 50 ohm match; a power stage does
    not want one."""
    far = dict(TARGET, z_tol_ohm=60, zin="4+j0@868M")
    vios, facts = _run(GOLD, far)
    assert vios == [] and "rl_min_db" not in facts["networks"][0]
    for ask in ({"rl_db": 10}, {"z0": 50}):
        assert [v["kind"] for v in _run(GOLD, dict(far, **ask))[0]] == [
            "rf_match_rl"]


def test_target_frequency_serves_a_load_without_one():
    vios, facts = _run(GOLD, dict(TARGET, zin="25+j12"))
    assert vios == [] and facts["networks"][0]["z_hz"] == 868e6


def test_z_net_stops_the_walk_there(tmp_path):
    vios, facts = _run(GOLD, dict(TARGET, z_net="/RF_FEED", z_tol_ohm=60))
    net = facts["networks"][0]
    assert vios == [] and net["stop"] == "z_net"
    assert [e["ref"] for e in net["elements"]] == ["C15"]
    vios, _ = _run(GOLD, dict(TARGET, z_net="/MISO"))
    assert [v["kind"] for v in vios] == ["rf_match_no_network"]
    assert "never reaches z_net /MISO" in vios[0]["msg"]


def test_node_copper_is_a_capacitor_only_while_it_is_small():
    """rf4's feed is over 1/20 of a wavelength long at 868 MHz: a line. At
    100 MHz both nets are capacitors."""
    nodes = _run(GOLD, TARGET)[1]["networks"][0]["nodes"]
    assert [(n["net"], n["counted"]) for n in nodes] == [
        ("/RF_FEED", False), ("/RF1", True)]
    assert nodes[1]["copper_pf"] == pytest.approx(1.04, abs=0.05)
    low = dict(TARGET, zin="25+j12@100M", z_target="40-j14@100M",
               z_tol_ohm=99)
    assert all(n["counted"] for n in
               _run(GOLD, low)[1]["networks"][0]["nodes"])


def test_copper_joins_the_node_it_sits_on():
    els = [{"ref": "C1", "where": "shunt"}, {"ref": "L1", "where": "series"},
           {"ref": "C2", "where": "shunt"}]
    bg = _plates({"A": 100.0, "B": 100.0}, plane=True)
    out, _ = check_rf_match.with_copper(
        els, {"nets": ["A", "B"], "hops": [0, 1]}, bg, 1e6)
    assert [e["ref"] for e in out] == [
        "C1", "copper A", "L1", "C2", "copper B"]


def _plates(top, plane=True, inner=None):
    """A 3-layer stand-in: `top` nets {name: mm2} on F.Cu, `inner` a copper
    net on In1 under all of it, GND on B.Cu. 0.2 mm of er 4 per gap."""
    from types import SimpleNamespace

    from shapely.geometry import Polygon, box
    cu = {("F.Cu", n): box(0, 0, 10, a / 10) for n, a in top.items()}
    if inner:
        cu["In1.Cu", inner] = box(-5, -5, 50, 50)
    if plane:
        cu["B.Cu", "GND"] = box(-5, -5, 50, 50)
    gap = {"height": 0.2, "epsilon_r": 4.0}

    def layer_copper(layer):
        got = [g for (at, _), g in cu.items() if at == layer]
        return got[0] if got else Polygon()
    return SimpleNamespace(
        nets=sorted({n for _, n in cu}), layer_copper=layer_copper,
        net_copper=lambda net, layer: cu.get((layer, net), Polygon()),
        stackup=SimpleNamespace(copper_layers=["F.Cu", "In1.Cu", "B.Cu"],
                                dielectrics=[gap, gap]))


def test_copper_capacitance_known_plate():
    # 100 mm2 over 0.4 mm of er 4: 8.854e-3 * 4 * 100 / 0.4 = 8.854 pF
    got = check_rf_match.copper_c(_plates({"SW": 100.0}), "SW")
    assert got["pf"] == pytest.approx(8.854, abs=0.01)
    assert got["mm2"] == pytest.approx(100)
    # ground on the inner layer: half the gap, twice the capacitance
    near = check_rf_match.copper_c(_plates({"SW": 100.0}, inner="AGND"), "SW")
    assert near["pf"] == pytest.approx(17.71, abs=0.01)
    # another net's copper in between shields the plane; no plane, nothing
    for bg in (_plates({"SW": 100.0}, inner="+48V"),
               _plates({"SW": 100.0}, plane=False)):
        assert check_rf_match.copper_c(bg, "SW")["pf"] == 0


def test_switch_node_sum_and_both_edges():
    vios, fact = _shunt()
    assert vios == []
    assert fact["coss_pf"] == {"U1": 2} and list(fact["caps_pf"]) == ["C14"]
    assert fact["total_pf"] == pytest.approx(2 + 5.6 + 1.04, abs=0.05)
    vios, _ = _shunt(band_pf=[4, 8])
    assert [v["kind"] for v in vios] == ["rf_match_c_shunt"]
    assert "0.6 pF (8.0 %) above the 4-8 pF band" in vios[0]["msg"]
    vios, _ = _shunt(band_pf=[10, 12])
    assert "1.4 pF (13.6 %) below" in vios[0]["msg"]
    assert "add at least 1.4 pF" in vios[0]["msg"]


def test_switch_node_leaves_out_an_empty_site(tmp_path):
    pcb = _board(tmp_path, _c14("DNP"))
    vios, fact = _shunt(pcb)
    assert [v["kind"] for v in vios] == ["rf_match_c_shunt"]
    assert fact["caps_pf"] == {} and "below" in vios[0]["msg"]


def test_switch_node_says_what_it_cannot_read(tmp_path):
    vios, fact = _shunt(_board(tmp_path, _c14("C_TUNE")))
    assert [(v["kind"], v["refs"]) for v in vios] == [
        ("rf_match_value_unknown", ["C14"])]
    assert "total_pf" not in fact
    vios, _ = _shunt(coss_pf=None)
    assert [(v["kind"], v["refs"]) for v in vios] == [
        ("rf_match_value_unknown", ["U1"])]
    for fet, why in (("Q9", "no part Q9"), ("C15", "no pad on /RF1")):
        vios, _ = _shunt(fets=[fet])
        assert [v["kind"] for v in vios] == ["rf_match_no_network"]
        assert why in vios[0]["msg"]


@pytest.mark.parametrize("rows,want", [
    ([("Coss", 1.5, "pF"), ("Coss(er)", 1.8, "pF"),
      ("Coss(tr)", 0.002, "nF")], 2.0),
    ([("Coss", 1.5, "pF"), ("Coss(er)", 1.8, "pF")], 1.8),
    ([("Coss", 1.5, "pF")], None),
    ([("Coss(tr)", 2, "V")], None)])
def test_coss_from_the_extraction(tmp_path, rows, want):
    """Coss(tr) before Coss(er); the small-signal figure is named in the
    finding and never summed."""
    (tmp_path / "parts.json").write_text(json.dumps(
        {"parts": [{"refdes": ["U1"], "lcsc": "C9"}]}))
    (tmp_path / "C9.json").write_text(json.dumps({"electrical": [
        {"param": p, "value": v, "unit": u} for p, v, u in rows]}))
    vios, fact = _shunt(parts_dir=tmp_path, coss_pf=None)
    if want is None:
        assert [v["kind"] for v in vios] == ["rf_match_value_unknown"]
        assert ("small-signal Coss 1.5 pF" in vios[0]["msg"]) == (
            rows[0][0] == "Coss")
        return
    assert vios == [] and fact["coss_pf"] == {"U1": want}
    assert "C9.json" in fact["coss_from"][0]


@pytest.mark.parametrize("bad,why", [
    ({"load": "J1", "zin": "50@1G", "z_target": "4+j0"}, "go together"),
    ({"load": "J1", "zin": "50@1G", "z_tol_ohm": 1}, "go together"),
    ({"load": "J1", "zin": "50@1G", "z_target": "4", "z_tol_ohm": 0},
     "above 0"),
    ({"load": "J1", "zin": "50@1G", "z_target": "4", "z_tol_ohm": True},
     "above 0"),
    ({"load": "J1", "zin": "50@1G", "z_target": "four", "z_tol_ohm": 1},
     "z_target"),
    ({"load": "J1", "zin": "50@1G", "z_net": "/RF1"}, "needs z_target"),
    ({"c_shunt": []}, "must be an object"),
    ({"c_shunt": dict(SHUNT, bnd=1)}, "unknown keys"),
    ({"c_shunt": dict(SHUNT, net="")}, "needs net"),
    ({"c_shunt": dict(SHUNT, fets="U1")}, "needs fets"),
    ({"c_shunt": dict(SHUNT, band_pf=[9, 7])}, "band_pf"),
    ({"c_shunt": dict(SHUNT, coss_pf=-1)}, "coss_pf"),
    ({"c_shunt": dict(SHUNT, coss_pf={"Q9": 1})}, "not in fets")])
def test_bad_power_entries_raise(bad, why):
    import checklib
    with pytest.raises(checklib.CheckError, match=why):
        _run(GOLD, bad)


def test_cli_finds_the_parts_dir_beside_the_board(tmp_path):
    """boards/x/kicad/x.kicad_pcb reads boards/x/parts without --parts."""
    (tmp_path / "kicad").mkdir()
    (tmp_path / "parts").mkdir()
    pcb = _board(tmp_path / "kicad")
    (tmp_path / "parts" / "parts.json").write_text(json.dumps(
        {"parts": [{"refdes": ["U1"], "lcsc": "C9"}]}))
    (tmp_path / "parts" / "C9.json").write_text(json.dumps({"electrical": [
        {"param": "Coss(tr)", "value": 2, "unit": "pF"}]}))
    cons = tmp_path / "constraints.json"
    cons.write_text(json.dumps({"rf_match": [{"c_shunt": {
        k: v for k, v in SHUNT.items() if k != "coss_pf"}}]}))
    cp = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_rf_match.py"),
         "--pcb", str(pcb), "--constraints", str(cons)],
        capture_output=True, text=True)
    assert cp.returncode == 0, cp.stdout + cp.stderr

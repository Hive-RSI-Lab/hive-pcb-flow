"""A pair KiCad cannot pair by name (USB's _DP/_DM) gets its least gap as a
clearance rule between its two nets (#2047): diff_pair_gap never fires on it.

The live test draws the same two tracks 0.15 mm apart under both kinds of
name, so it also holds kicad_pairs to what KiCad itself does.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import board_init  # noqa: E402
import env  # noqa: E402
import impedance as imp  # noqa: E402
import kc  # noqa: E402
import route_critical as rc  # noqa: E402
import rules_gen  # noqa: E402

CAP = yaml.safe_load((REPO / "reference" / "jlc_capabilities.yaml").read_text("utf-8")
                    )["design_rules"]["4layer_1oz"]
STACKS = yaml.safe_load((REPO / "reference" / "stackups.yaml").read_text("utf-8"))
STK4 = STACKS["stackups"][STACKS["defaults"][4]]
STK2 = STACKS["stackups"][STACKS["defaults"][2]]
STK6 = STACKS["stackups"][STACKS["defaults"][6]]
needs_solver = pytest.mark.skipif(not imp.SOLVER_OK,
                                  reason="field solver needs numpy/scipy")


@pytest.mark.parametrize("p, n, paired", [
    ("/USB_P", "/USB_N", True), ("/USB_DP", "/USB_DN", True), ("D+", "D-", True),
    ("TX_P1", "TX_N1", True), ("TX_P_1", "TX_N_1", True),
    ("/USB_DP", "/USB_DM", False), ("CAN_H", "CAN_L", False),
    ("TX_P1", "TX_N2", False), ("A_P", "B_N", False), ("D_P", "D_P", False),
])
def test_kicad_pairs_by_the_last_letter(p, n, paired):
    assert rules_gen.kicad_pairs(p, n) is paired
    assert rules_gen.kicad_pairs(n, p) is paired


def _pair(p, n, base="USB"):
    return {"base": base, "p": p, "n": n, "impedance_ohm": 90}


@needs_solver
def test_only_an_unpaired_name_gets_a_clearance_rule():
    named, _ = rules_gen.diff_pair_rules([_pair("/D_DP", "/D_DN")], STK4)
    assert not [r for r in named if r.constraint == "clearance"]
    rules, _ = rules_gen.diff_pair_rules(
        [_pair("/D_DP", "/D_DM")], STK4, bga_refs=["U9"],
        pad_refs={("/D_DP", "/D_DM"): ["J1"]})
    gap = next(r for r in rules if r.name == "aiee_diff_gap_USB").render()
    clr = next(r for r in rules if r.name == "aiee_diff_clr_USB").render()
    lo = re.search(r"\(min ([\d.]+)mm\)", gap)[1]
    assert f"(constraint clearance (min {lo}mm))" in clr
    assert "A.NetName == '/D_DP' && B.NetName == '/D_DM'" in clr
    for ref in ("J1", "U9"):
        for item in "AB":
            assert f"{item}.intersectsCourtyard('{ref}')" in clr


@needs_solver
def test_a_wide_pair_is_only_left_out_where_it_necks_down():
    """A 1.09 mm USB track on two layers runs from part to part in one piece:
    leaving out what touches a courtyard left the whole run unchecked."""
    def clr(stack):
        rules, _ = rules_gen.diff_pair_rules(
            [_pair("/D_DP", "/D_DM")], stack,
            pad_refs={("/D_DP", "/D_DM"): ["J1", "U1"]})
        return next(r for r in rules if r.name == "aiee_diff_clr_USB").render()
    wide = clr(STK2)
    for item in "AB":
        assert re.search(rf"!\(\({item}\.intersectsCourtyard\('J1'\) \|\| "
                         rf"{item}\.intersectsCourtyard\('U1'\)\) && "
                         rf"{item}\.Width < 0\.\d+mm\)", wide)
    assert ".Width" not in clr(STK4)


@needs_solver
def test_stripline_layer_gets_its_own_clearance_rule():
    con = {"planes": [{"net": "GND", "layer": "In1.Cu"},
                      {"net": "GND", "layer": "In3.Cu"}]}
    if not rules_gen.stripline_layers(STK6, con):
        pytest.skip("no stripline layer in the default 6-layer build")
    rules, _ = rules_gen.diff_pair_rules([_pair("/D_DP", "/D_DM")], STK6, con)
    by = {r.name: r for r in rules}
    inner = [k for k in by if re.match(r"aiee_diff_gap_USB_", k)]
    assert inner
    for k in inner:
        clr = by[k.replace("_gap_", "_clr_")]
        assert clr.layer == by[k].layer
        assert f"(min {clr.minv:.4f}mm)" in by[k].render()
    assert by["aiee_diff_clr_USB"].layer == "outer"


def test_pairs_sharing_a_base_keep_their_own_parts():
    """bench-switch's three pairs are all called USB: keyed by base, the last
    pair's parts stood in for the first two."""
    class P:
        def __init__(self, ref):
            self.ref = ref

    class BG:
        pads = {"/UP_DP": [P("J100")], "/UP_DM": [P("U100")], "/DN_DP": [P("J300")]}

        def pads_of(self, net=None):
            return self.pads.get(net, [])

    pairs = [_pair("/UP_DP", "/UP_DM"), _pair("/DN_DP", "/DN_DM")]
    assert rules_gen._pair_pad_refs(BG(), pairs) == {
        ("/UP_DP", "/UP_DM"): ["J100", "U100"], ("/DN_DP", "/DN_DM"): ["J300"]}


def test_router_readers_do_not_take_it_as_net_wide(tmp_path):
    """parse_dru_rules' readers keep all copper a net's clearance away from it;
    this one holds between the pair's two nets only, courtyard term or not."""
    dru = tmp_path / "b.kicad_dru"
    for fan in ([], ["J1"]):
        rule = rules_gen.pair_clearance_rule(
            "aiee_diff_clr_USB", _pair("/D_DP", "/D_DM"), 0.27, fan)
        dru.write_text("(version 1)\n" + rule.render() + "\n", encoding="utf-8")
        assert rc.dru_net_floors(dru, "clearance") == {}
        assert rc.parse_dru_rules(rule.render()) == []


# -------------------------------------------------------------------------- live

def _board(tmp_path, p, n, gap):
    """A 4-layer 60 x 30 board: the pair's two 0.25 mm tracks, gap apart,
    30 mm long, with no parts; rules_gen's own .kicad_dru beside it."""
    pcb = tmp_path / "pair.kicad_pcb"
    y = 15 + 0.25 + gap
    segs = "".join(
        f'  (segment (start 15 {yy}) (end 45 {yy}) (width 0.25) (layer "F.Cu") '
        f'(net "{net}") (uuid "00000000-0000-0000-0000-00000000000{i}"))\n'
        for i, (net, yy) in enumerate(((p, 15), (n, y)), 1))
    pcb.write_text(f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal) (2 "B.Cu" signal)
    (13 "F.Paste" user) (1 "F.Mask" user) (3 "B.Mask" user)
    (5 "F.SilkS" user "F.Silkscreen") (31 "F.CrtYd" user "F.Courtyard")
    (25 "Edge.Cuts" user))
  (setup
  )
  (net 0 "") (net 1 "{p}") (net 2 "{n}")
  (gr_rect (start 0 0) (end 60 30) (stroke (width 0.1)) (fill no) (layer "Edge.Cuts"))
{segs})
""", encoding="utf-8")
    board_init.inject_stackup(pcb, STK4)
    pcb.with_suffix(".kicad_pro").write_text(
        json.dumps(board_init.build_pro("pair", CAP)), encoding="utf-8")
    cf = tmp_path / "constraints.json"
    cf.write_text(json.dumps({"diff_pairs": [_pair(p, n)]}), encoding="utf-8")
    assert rules_gen.main(["--constraints", str(cf), "--layers", "4",
                           "--out-dru", str(pcb.with_suffix(".kicad_dru")),
                           "--pro", str(pcb.with_suffix(".kicad_pro")),
                           "--pcb", str(pcb),
                           "--out", str(tmp_path / "rg.json")]) == 0
    return pcb


def _pair_hits(cli, pcb):
    out = []
    for v in kc.run_drc(cli, pcb)["violations"]:
        m = re.search(r"aiee_diff_(?:gap|clr)_\w+", json.dumps(v))
        if m:
            out.append(m[0])
    return out


@needs_solver
@pytest.mark.parametrize("p, n, rule", [
    ("/D_DP", "/D_DN", "aiee_diff_gap_USB"),
    ("/D_DP", "/D_DM", "aiee_diff_clr_USB"),
])
def test_live_a_pair_drawn_too_close_is_reported(tmp_path, p, n, rule):
    cli = env.find_kicad_cli()
    if cli is None:
        pytest.skip("needs kicad-cli")
    lo = float(re.search(r"\(min ([\d.]+)mm\) \(opt",
                         _dru(tmp_path / "a", p, n, 1.0))[1])
    assert lo > 0.12
    close = tmp_path / "close"
    close.mkdir()
    assert _pair_hits(cli, _board(close, p, n, round(lo - 0.02, 3))) == [rule]
    clear = tmp_path / "clear"
    clear.mkdir()
    assert _pair_hits(cli, _board(clear, p, n, round(lo + 0.01, 3))) == []


def _dru(d, p, n, gap):
    d.mkdir()
    return _board(d, p, n, gap).with_suffix(".kicad_dru").read_text("utf-8")

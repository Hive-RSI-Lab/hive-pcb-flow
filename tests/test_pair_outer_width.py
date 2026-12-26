"""An impedance pair's solved outer width is a DRC rule (#2107): on an i.MX6ULL
board USB pairs drawn on F.Cu at the DDR width measured 109 to 119 ohm against
90 with DRC clean, because only the stripline layers had a width rule."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests"))
import board_init  # noqa: E402
import env  # noqa: E402
import impedance as imp  # noqa: E402
import kc  # noqa: E402
import route_critical as rc  # noqa: E402
import rules_gen  # noqa: E402
import zrules  # noqa: E402
from test_pair_clearance_rules import CAP, STK2, STK4, STK6, _pair, needs_solver  # noqa: E402

RULE = "aiee_diff_w_USB_outer"
PAIR = ("/D_DP", "/D_DN")


def _width_rule(stackup, **kw):
    rules, facts = rules_gen.diff_pair_rules([_pair(*PAIR)], stackup, **kw)
    return next(r for r in rules if r.name == RULE), facts[0]


@needs_solver
@pytest.mark.parametrize("stackup", [STK2, STK4, STK6])
def test_the_outer_width_is_the_solved_window(stackup):
    rule, fact = _width_rule(stackup, floor=0.0889)
    w = fact["width_mm"]
    assert (rule.constraint, rule.layer) == ("track_width", "outer")
    assert rules_gen._width_window(w, 0.0889) in rule.render()
    assert all(f"A.NetName == '{n}'" in rule.condition for n in PAIR)


@needs_solver
def test_a_width_pinned_at_the_floor_is_not_asked_for_less():
    rule, fact = _width_rule(STK4, floor=0.5)
    assert fact["width_mm"] == 0.5 and fact["gap_solved"]
    assert "(min 0.5000mm) (opt 0.5000mm) (max 0.5500mm)" in rule.render()


@needs_solver
def test_the_gap_rule_and_the_width_rule_leave_out_the_same_parts():
    rules, _ = rules_gen.diff_pair_rules(
        [_pair(*PAIR)], STK4, bga_refs=["U9"], pad_refs={PAIR: ["J1", "U2"]})
    by = {r.name: r for r in rules}
    assert by[RULE].condition == by["aiee_diff_gap_USB"].condition
    assert re.findall(r"intersectsCourtyard\('(\w+)'\)", by[RULE].condition) \
        == ["J1", "U2", "U9"]


@needs_solver
def test_the_routers_readers(tmp_path):
    """The routers draw the outer layers at the netclass width, which is this
    one. None of them may take the rule's min as the net's floor on every
    layer (a stripline layer is narrower) or as a courtyard's neck width."""
    for refs in ([], ["J1"]):
        rule, _ = _width_rule(STK6, pad_refs={PAIR: refs})
        dru = tmp_path / "b.kicad_dru"
        dru.write_text("(version 1)\n" + rule.render() + "\n", encoding="utf-8")
        assert rc.dru_net_floors(dru, "track_width") == {}
        assert rc.dru_neck_rules(dru, "track_width") == []
        assert zrules.layer_geometry(dru.read_text("utf-8")) == {}
        assert rc.dru_sized_nets(dru, PAIR) == set(PAIR)


@needs_solver
@pytest.mark.parametrize("case", ["stripline pitch", "gap_mm"])
def test_the_width_for_a_wider_pitch_is_let_through(case):
    """A router holds one pitch on every layer, so past the outer layer's own
    pitch the 100 ohm track is wider: route_critical drew 0.1054 mm, the rule
    stopped at 0.1043, and the pair was taken back."""
    dp = {**_pair(*PAIR), "impedance_ohm": 100}
    cons = {}
    if case == "gap_mm":
        dp["gap_mm"] = 0.4
    else:
        cons = {"planes": [{"layer": f"In{k}.Cu", "net": "GND"} for k in (1, 3)]}
    rules, facts = rules_gen.diff_pair_rules([dp], STK6, cons, 0.0889)
    fact = facts[0]
    pitch = max([dp.get("gap_mm") or 0] + [
        g["width_mm"] + g["gap_mm"] for g in (fact.get("layers") or {}).values()])
    h, er, oz = rules_gen.outer_microstrip_params(STK6)
    want, _ = imp.diff_pair_at_pitch(100, h, imp.CU_OZ_MM[oz], er, pitch)
    top = float(re.search(r"max ([\d.]+)mm", next(
        r for r in rules if r.name == RULE).render())[1])
    assert want > fact["width_mm"] * 1.1
    assert want < top < want + 0.0015


@needs_solver
def test_an_edge_gap_in_gap_mm_leaves_the_window_alone():
    dp = {**_pair(*PAIR), "gap_mm": 0.05}
    rules, facts = rules_gen.diff_pair_rules([dp], STK4, floor=0.0889)
    assert rules_gen._width_window(facts[0]["width_mm"], 0.0889) in next(
        r for r in rules if r.name == RULE).render()


# -------------------------------------------------------------------------- live

def _board(d, main_w, neck_w):
    """A 4-layer board: the pair runs 30 mm at main_w, then 2 mm at neck_w
    into J1's two pads, inside J1's courtyard. rules_gen's .kicad_dru."""
    d.mkdir()
    pcb = d / "pair.kicad_pcb"
    items, pads = "", ""
    for i, (net, y) in enumerate(zip(PAIR, (15, 15.6)), 1):
        for k, (x0, x1, w) in enumerate(((10, 40, main_w), (40, 42, neck_w))):
            items += (f'  (segment (start {x0} {y}) (end {x1} {y}) (width {w}) '
                      f'(layer "F.Cu") (net "{net}") '
                      f'(uuid "00000000-0000-0000-0000-0000000000{i}{k}"))\n')
        pads += (f'    (pad "{i}" smd rect (at 0 {y - 15.3:.2f}) (size 1 0.3) '
                 f'(layers "F.Cu" "F.Mask" "F.Paste") (net "{net}") '
                 f'(uuid "00000000-0000-0000-0000-0000000001{i}0"))\n')
    pcb.write_text(f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal) (2 "B.Cu" signal)
    (13 "F.Paste" user) (1 "F.Mask" user) (3 "B.Mask" user)
    (5 "F.SilkS" user "F.Silkscreen") (31 "F.CrtYd" user "F.Courtyard")
    (25 "Edge.Cuts" user))
  (setup
  )
  (net 0 "") (net 1 "{PAIR[0]}") (net 2 "{PAIR[1]}")
  (gr_rect (start 0 0) (end 60 30) (stroke (width 0.1)) (fill no) (layer "Edge.Cuts"))
  (footprint "t:J" (layer "F.Cu") (uuid "00000000-0000-0000-0000-000000000200") (at 42 15.3)
    (property "Reference" "J1" (at 0 -3 0) (layer "F.SilkS")
      (uuid "00000000-0000-0000-0000-000000000201") (effects (font (size 1 1) (thickness 0.15))))
    (attr smd)
    (fp_rect (start -1.5 -1.5) (end 1.5 1.5) (stroke (width 0.05)) (fill no) (layer "F.CrtYd")
      (uuid "00000000-0000-0000-0000-000000000202"))
{pads}  )
{items})
""", encoding="utf-8")
    board_init.inject_stackup(pcb, STK4)
    pcb.with_suffix(".kicad_pro").write_text(
        json.dumps(board_init.build_pro("pair", CAP)), encoding="utf-8")
    cf = d / "constraints.json"
    cf.write_text(json.dumps({"diff_pairs": [_pair(*PAIR)]}), encoding="utf-8")
    assert rules_gen.main(["--constraints", str(cf), "--layers", "4",
                           "--out-dru", str(pcb.with_suffix(".kicad_dru")),
                           "--pro", str(pcb.with_suffix(".kicad_pro")),
                           "--pcb", str(pcb), "--out", str(d / "rg.json")]) == 0
    return pcb


@needs_solver
def test_live_only_the_narrow_main_run_is_reported(tmp_path):
    cli = env.find_kicad_cli()
    if cli is None:
        pytest.skip("needs kicad-cli")
    w = round(_width_rule(STK4, floor=float(CAP["min_trace_width_mm"]))[1]["width_mm"], 3)
    neck = 0.127
    assert neck < w * 0.9

    def hits(name, main_w):
        rep = kc.run_drc(cli, _board(tmp_path / name, main_w, neck))
        return [v for v in rep["violations"] if RULE in json.dumps(v)]

    assert len(hits("narrow", neck)) == 2      # one a net: the runs, not the necks
    assert hits("solved", w) == []

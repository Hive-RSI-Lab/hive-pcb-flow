"""lib/dead_island.py and lib/tht_solder.py (dfm families `dead_island` and
`tht_solder`, #1602): a planted fault and its quiet twins for each of the five
warnings.

Each board is one 2-pad through-hole part J1 at (10, 10): pad 1 (GND) at
(9, 10), pad 2 (SIG) at (12, 10), both 1.6 mm round with a 1.0 mm drill, SIG on
a track. GND has a pour on B.Cu. Known answers, by hand:
  a 12 x 12 pour round pad 1 is 144 mm2 (over 100), an 8 x 8 one 64 (under)
  a 2 x 2 fill in the corner touches nothing of GND: dead, 4 mm2, and pad 1's
    edge is 0.8 mm nearer than its centre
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
import dead_island  # noqa: E402
import dfm_check  # noqa: E402
import geom  # noqa: E402
import tht_solder as ts  # noqa: E402

ECONOMY = "- Assembly: JLC economy PCBA, quantity 5.\n"
SMT_ONLY = "- Assembly: SMT-only at the fab, quantity 5.\n"
HAND = "- The two headers are hand-soldered by the owner.\n"


def _part(ref="J1", attr="through_hole", zc="", props="", smd_twin=False) -> str:
    pads = "".join(
        f'    (pad "{n}" thru_hole circle (at {dx} 0) (size 1.6 1.6) '
        f'(drill 1.0) (layers "*.Cu" "*.Mask") (net "{net}")'
        f'{zc if n == "1" else ""})\n'
        for n, dx, net in (("1", -1, "GND"), ("2", 2, "SIG")))
    if smd_twin:
        pads += "".join(
            f'    (pad "{n}" smd rect (at {dx} 0) (size 2.4 2.4) '
            f'(layers "F.Cu" "F.Mask") (net "{net}"))\n'
            for n, dx, net in (("1", -1, "GND"), ("2", 2, "SIG")))
    return (f'  (footprint "t:HDR" (at 10 10) (layer "F.Cu") (attr {attr})\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS"))\n'
            f'    (property "Value" "HDR" (at 0 0 0) (layer "F.Fab"))\n'
            f'{props}{pads}  )\n')


def _pour(x0, y0, x1, y1, connect="yes", extra=()) -> str:
    def poly(a, b, c, d):
        return f"(pts (xy {a} {b}) (xy {c} {b}) (xy {c} {d}) (xy {a} {d}))"
    fills = "".join(f'    (filled_polygon (layer "B.Cu") {poly(*r)})\n'
                    for r in ((x0, y0, x1, y1), *extra))
    return (f'  (zone (net "GND") (layer "B.Cu") (hatch edge 0.5) '
            f'(connect_pads {connect} (clearance 0.2))\n'
            f'    (polygon {poly(x0, y0, x1, y1)})\n{fills}  )\n')


SMALL = (5, 6, 11, 14)    # 48 mm2, holds pad 1
LARGE = (0.5, 1, 11, 19)  # 189 mm2, holds pad 1
SIG = ('  (segment (start 12 10) (end 20 10) (width 0.2) (layer "F.Cu") '
       '(net "SIG"))\n')
VIA = ('  (via (at 25 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") '
       '(net "GND"))\n')


def _ws(tmp_path, body, req="", parts=None, note=None):
    """A workspace: kicad/t.kicad_pcb, requirements.md, parts, fab note."""
    (tmp_path / "kicad").mkdir(exist_ok=True)
    pcb = tmp_path / "kicad" / "t.kicad_pcb"
    pcb.write_text(f"""(kicad_pcb (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 30 20) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{SIG}{body})
""", encoding="utf-8")
    if req:
        (tmp_path / "requirements.md").write_text(req, encoding="utf-8")
    if note:
        (tmp_path / "fab").mkdir(exist_ok=True)
        (tmp_path / "fab" / "NOTES.txt").write_text(note, encoding="utf-8")
    pj = None
    if parts is not None:
        pj = tmp_path / "parts.json"
        pj.write_text(json.dumps({"parts": parts}), encoding="utf-8")
    return pcb, pj


def _run(tmp_path, body, **ws):
    pcb, pj = _ws(tmp_path, body, **ws)
    bg = geom.load_board(pcb)
    classes, records = ts.parts_of(pcb, bg, pj)
    return ts.check(bg, classes, records, ts.papers(pcb))


def _kinds(vs) -> list[str]:
    return sorted(v["kind"] for v in vs)


# ---- 1. nobody named to solder it

@pytest.mark.smoke
def test_tht_part_on_an_smt_only_order_with_no_owner_warns(tmp_path):
    vs, facts = _run(tmp_path, _part(), req=SMT_ONLY)
    assert _kinds(vs) == [ts.KIND_OWNER]
    assert vs[0]["severity"] == "warning" and vs[0]["refs"] == ["J1"]
    assert "classed tht" in vs[0]["msg"] and "SMT-only at" in vs[0]["msg"]
    assert "not_judged" not in facts


def test_a_part_classed_smt_with_leads_warns_too(tmp_path):
    vs, _ = _run(tmp_path, _part(), req=SMT_ONLY, parts=[
        {"refs": ["J1"], "lcsc": "C1", "assembly_class": "smt_placed"}])
    assert _kinds(vs) == [ts.KIND_OWNER] and "smt_placed" in vs[0]["msg"]


@pytest.mark.parametrize("ws", [
    {"parts": [{"refs": ["J1"], "lcsc": "C1", "assembly_class": "hand_install"}]},
    {"parts": [{"refs": ["J1"], "lcsc": "C1", "assembly_class": "tht",
                "assembly_notes": "owner solders after delivery"}]},
    {"note": "J1  screw terminal - hand-soldered on receipt\n"},
])
def test_a_class_or_a_note_names_who_solders_it(tmp_path, ws):
    vs, _ = _run(tmp_path, _part(), req=SMT_ONLY, **ws)
    assert _kinds(vs) == []


def test_a_note_about_another_part_does_not_count(tmp_path):
    vs, _ = _run(tmp_path, _part(), req=SMT_ONLY,
                 note="J12 hand-soldered on receipt\nJ1 screw terminal, THT\n")
    assert _kinds(vs) == [ts.KIND_OWNER]


@pytest.mark.parametrize("cls,kinds", [
    ("smt_placed", []), ("tht", [ts.KIND_OWNER])])
def test_a_placed_part_with_smd_pads_and_shell_legs(tmp_path, cls, kinds):
    smd = ('    (pad "3" smd rect (at 0 4) (size 1 1) (layers "F.Cu" "F.Mask") '
           '(net "SIG"))\n  )\n')
    vs, _ = _run(tmp_path, _part()[:-len("  )\n")] + smd, req=SMT_ONLY, parts=[
        {"refs": ["J1"], "lcsc": "C1", "assembly_class": cls}])
    assert _kinds(vs) == kinds


def test_a_hole_inside_an_smd_pad_is_a_thermal_via(tmp_path):
    vs, facts = _run(tmp_path, _part(smd_twin=True), req=SMT_ONLY)
    assert _kinds(vs) == [] and facts["through_hole_refs"] == 0


@pytest.mark.parametrize("req", [ECONOMY, "- 2 layers, 5 boards\n"])
def test_an_economy_order_solders_through_hole_parts(tmp_path, req):
    vs, facts = _run(tmp_path, _part(), req=req)
    assert _kinds(vs) == [] and "not_judged" not in facts


@pytest.mark.parametrize("line,smt_only", [
    ("JLCPCB PCBA, economy tier (stated).", False),
    ("(JLC economy assembly is SMT-only)", True),
    ("Assembly: SMT-only at the fab", True),
    ("SMD-only PCBA, headers loose", True),
    ("the assembly is not SMT-only", False),
    ("SMT-only parts list", False),
])
def test_what_reads_as_an_smt_only_order(line, smt_only):
    assert bool(ts._said(line, ts._SMT_ONLY)) is smt_only


# ---- 2. nobody can order it

def test_hand_part_with_no_source_warns_and_names_its_mpn(tmp_path):
    vs, _ = _run(tmp_path, _part(), parts=[
        {"refs": ["J1"], "mpn": "1725656", "assembly_class": "hand_install"}])
    assert _kinds(vs) == [ts.KIND_SOURCE]
    assert vs[0]["refs"] == ["J1"] and "1725656" in vs[0]["msg"]


@pytest.mark.parametrize("extra,props", [
    ({"lcsc": "C8465"}, ""),
    ({"distributor": "DigiKey", "distributor_pn": "277-1667-ND"}, ""),
    ({}, '    (property "Mouser Part Number" "651-1725656" (at 0 0 0) '
         '(layer "F.Fab"))\n'),
])
def test_a_hand_part_with_a_source_is_quiet(tmp_path, extra, props):
    vs, _ = _run(tmp_path, _part(props=props), parts=[
        {"refs": ["J1"], "mpn": "1725656", "assembly_class": "hand_install", **extra}])
    assert _kinds(vs) == []


def test_a_distributor_without_its_number_still_warns(tmp_path):
    vs, _ = _run(tmp_path, _part(), parts=[
        {"refs": ["J1"], "distributor": "DigiKey", "assembly_class": "hand_install"}])
    assert _kinds(vs) == [ts.KIND_SOURCE]


def test_hand_parts_without_a_parts_json_are_not_judged(tmp_path):
    vs, facts = _run(tmp_path, _part(attr="through_hole exclude_from_pos_files"))
    assert _kinds(vs) == []
    assert any("no parts.json" in t for t in facts["not_judged"])


# ---- 3. the zone joins the pad solid, and somebody solders by hand

PLACED = [{"refs": ["J1"], "lcsc": "C1", "assembly_class": "smt_placed"}]


def test_solid_zone_on_a_hand_soldered_board_warns(tmp_path):
    vs, _ = _run(tmp_path, _part() + _pour(*LARGE), req=HAND, parts=PLACED)
    assert _kinds(vs) == [ts.KIND_SOLID]
    assert vs[0]["pads"] == ["1"] and vs[0]["layers"] == ["B.Cu"]


@pytest.mark.parametrize("body,req", [
    (_part() + _pour(*LARGE), "- No hand-soldered parts.\n"),
    (_part() + _pour(*LARGE), ""),
    (_part() + _pour(*LARGE, connect=""), HAND),
    (_part(zc=" (zone_connect 1)") + _pour(*LARGE), HAND),
    (_part(zc=" (zone_connect 2)") + _pour(*LARGE), HAND),
])
def test_relief_an_override_or_no_hand_soldering_is_quiet(tmp_path, body, req):
    vs, _ = _run(tmp_path, body, req=req, parts=PLACED)
    assert _kinds(vs) == []


@pytest.mark.parametrize("parts", [None, PLACED])
def test_a_small_pour_takes_too_little_heat_to_warn(tmp_path, parts):
    vs, _ = _run(tmp_path, _part() + _pour(*SMALL), req=HAND, parts=parts)
    assert _kinds(vs) == []


# ---- 5. the joined copper is over 100 mm2

def test_solid_joint_to_a_large_pour_warns_once(tmp_path):
    vs, _ = _run(tmp_path, _part() + _pour(*LARGE), req=HAND)
    assert _kinds(vs) == [ts.KIND_HEAVY]
    assert vs[0]["copper_mm2"] == pytest.approx(189, abs=0.5)


def test_a_piece_over_ipcs_large_area_names_the_clause(tmp_path):
    """IPC-2222 10.3 calls more than a 25.0 mm circle large; under that the
    100 mm2 limit is ours, and the message doesn't lend it IPC's name."""
    vs, _ = _run(tmp_path, _part() + _pour(0.5, 0.5, 29.5, 19.5), req=HAND)
    assert _kinds(vs) == [ts.KIND_HEAVY] and "IPC-2221A 9.1.3" in vs[0]["msg"]
    vs, _ = _run(tmp_path, _part() + _pour(*LARGE), req=HAND)
    assert _kinds(vs) == [ts.KIND_HEAVY] and "IPC" not in vs[0]["msg"]


def test_a_pad_set_solid_itself_counts_for_the_large_pour(tmp_path):
    vs, _ = _run(tmp_path, _part(zc=" (zone_connect 2)")
                 + _pour(*LARGE, connect=""))
    assert _kinds(vs) == [ts.KIND_HEAVY]


def test_only_the_piece_the_pad_joins_is_measured(tmp_path):
    vs, _ = _run(tmp_path, _part() + VIA
                 + _pour(*SMALL, extra=[(14, 1, 29, 19)]))
    assert _kinds(vs) == []


def test_a_preheat_note_settles_the_large_pour(tmp_path):
    vs, _ = _run(tmp_path, _part() + _pour(*LARGE), req=HAND,
                 note="J1: preheat the board to 100 C before soldering\n")
    assert _kinds(vs) == []


# ---- 4. dead copper

def _dead(tmp_path, body):
    pcb, _ = _ws(tmp_path, body)
    return dead_island.check(geom.load_board(pcb))


def test_a_piece_that_touches_nothing_warns(tmp_path):
    vs, facts = _dead(tmp_path, _part() + _pour(*SMALL,
                                                extra=[(24, 4, 26, 6)]))
    assert _kinds(vs) == [dead_island.KIND] and facts["zone_pieces"] == 2
    v = vs[0]
    assert v["area_mm2"] == pytest.approx(4) and v["layer"] == "B.Cu"
    assert v["nearest_pad"] == "J1.1"
    # pad 1's centre (9, 10) to the corner (24, 6): 15.52, less its 0.8 radius
    assert v["nearest_mm"] == pytest.approx(14.72, abs=0.02)


@pytest.mark.parametrize("anchor", [
    VIA,
    '  (segment (start 25 5) (end 25 15) (width 0.2) (layer "B.Cu") '
    '(net "GND"))\n',
])
def test_a_via_or_a_track_keeps_a_piece_alive(tmp_path, anchor):
    vs, _ = _dead(tmp_path, _part() + anchor
                  + _pour(*SMALL, extra=[(24, 4, 26, 6)]))
    assert vs == []


def test_a_track_on_the_other_layer_does_not(tmp_path):
    vs, _ = _dead(tmp_path, _part() + _pour(*SMALL, extra=[(24, 4, 26, 6)])
                  + '  (segment (start 25 5) (end 25 15) (width 0.2) '
                    '(layer "F.Cu") (net "GND"))\n')
    assert _kinds(vs) == [dead_island.KIND]


# ---- through dfm_check

def test_both_run_as_dfm_families():
    fams = dfm_check.DFM_FAMILIES
    assert fams["dead_island"] == (dead_island.KIND,)
    assert fams["tht_solder"] == ts.KINDS


def test_dfm_check_runs_and_skips_them(tmp_path, monkeypatch):
    import fab_export
    import kc
    try:
        kc.resolve_cli()
    except Exception:
        pytest.skip("no kicad-cli")
    assert fab_export
    pcb, _ = _ws(tmp_path, _part() + _pour(*LARGE, extra=[(24, 4, 26, 6)]),
                 req=SMT_ONLY)
    skip = ("netlist", "zone_fill")
    rep = dfm_check.run(pcb, polarity=False, skip=skip)
    got = {v["kind"] for v in rep["violations"]}
    assert {dead_island.KIND, ts.KIND_OWNER, ts.KIND_HEAVY} <= got
    assert {"dead_island", "tht_solder"} <= set(rep["coverage"]["ran"])
    rep = dfm_check.run(pcb, polarity=False,
                        skip=(*skip, "dead_island", "tht_solder"))
    assert not {v["kind"] for v in rep["violations"]} & {
        dead_island.KIND, *ts.KINDS}

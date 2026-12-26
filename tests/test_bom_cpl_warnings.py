"""bom_cpl's two warnings from built boards' reviews and errata (#1582):
a bottom THT part beside top SMD pads with no fitting note, and a bought BOM
row (hand_install and distributor rows too) with no recent stock figure. And a
fitted footprint that would reach no BOM row (#1775)."""
from __future__ import annotations

import csv
import datetime as dt
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import bom_cpl  # noqa: E402

PCB = """(kicad_pcb (version 20241229)
  (footprint "c" (layer "F.Cu") (at 10 10) (attr smd)
    (property "Reference" "C1") (property "LCSC" "C111")
    (pad "1" smd rect (at -0.5 0) (size 0.5 0.5) (layers "F.Cu"))
    (pad "2" smd rect (at 0.5 0) (size 0.5 0.5) (layers "F.Cu")))
  (footprint "j" (layer "B.Cu") (at 10 13 90) (attr through_hole)
    (property "Reference" "J1") (property "LCSC" "C222")
    (pad "1" thru_hole circle (at 0 0) (size 1.7 1.7) (drill 1)
      (layers "*.Cu"))
    (pad "2" thru_hole circle (at 2.54 0) (size 1.7 1.7) (drill 1)
      (layers "*.Cu")))
  (footprint "k" (layer "B.Cu") (at 40 40) (attr through_hole)
    (property "Reference" "J2") (property "LCSC" "C222")
    (pad "1" thru_hole circle (at 0 0) (size 1.7 1.7) (drill 1)
      (layers "*.Cu")))
)
"""

POS = ("Ref,Val,Package,PosX,PosY,Rot,Side\n"
       "C1,100nF,C0402,10.0,-10.0,0,top\n"
       "J1,HDR,PinHeader_1x02,10.0,-13.0,90,bottom\n"
       "J2,HDR,PinHeader_1x01,40.0,-40.0,0,bottom\n")


def _board(tmp_path, parts):
    pcb, pos = tmp_path / "b.kicad_pcb", tmp_path / "b-pos.csv"
    pcb.write_text(PCB, encoding="utf-8")
    pos.write_text(POS, encoding="utf-8")
    pj = tmp_path / "parts.json"
    pj.write_text(json.dumps({"parts": parts}), encoding="utf-8")
    return pcb, pos, pj


def _run(tmp_path, parts, **kw):
    pcb, pos, pj = _board(tmp_path, parts)
    return bom_cpl.run(pcb, tmp_path / "fab", pos=pos, parts_json=pj,
                       fetch_models=False, easyeda_cache=tmp_path / "e",
                       **kw)


def _kinds(rep, kind):
    return [w for w in rep["warnings"] if w["kind"] == kind]


def test_board_pads_turns_pads_into_the_board_frame(tmp_path):
    pcb, _, _ = _board(tmp_path, [])
    fps = bom_cpl.board_pads(pcb)
    assert fps["J1"]["side"] == "bottom" and fps["C1"]["side"] == "top"
    # J1 at (10, 13) turned 90 deg: pad 2's local (2.54, 0) lands at y-2.54
    (_, x, y) = fps["J1"]["pads"][1]
    assert abs(x - 10.0) < 1e-6 and abs(y - (13 - 2.54)) < 1e-6


def test_a_bottom_tht_part_beside_top_smd_pads_with_no_note_warns(tmp_path):
    rep = _run(tmp_path, [])
    rev = _kinds(rep, "reverse_tht_unnoted")
    assert [w["refs"] for w in rev] == [["J1"]]     # J2 has nothing near
    assert rev[0]["near"] == ["C1"]
    assert rep["status"] == "pass"                  # a warning, not a fail


def test_a_fitting_note_in_parts_json_clears_the_reverse_tht_warning(
        tmp_path):
    rep = _run(tmp_path, [{"refdes": ["J1"], "lcsc": "C222",
                           "refdes_notes": {"J1": "fit after reflow, "
                                                  "hand-solder from the top"}}])
    assert _kinds(rep, "reverse_tht_unnoted") == []
    rep = _run(tmp_path, [{"refdes": ["J1", "J2"], "lcsc": "C222",
                           "assembly_notes": "selective solder"}])
    assert _kinds(rep, "reverse_tht_unnoted") == []


def test_an_unfitted_bottom_tht_part_does_not_warn(tmp_path):
    rep = _run(tmp_path, [{"refdes": ["J1"], "lcsc": "C222",
                           "assembly_class": "dnp"}])
    assert _kinds(rep, "reverse_tht_unnoted") == []


def _ago(days):
    return (dt.datetime.now(dt.timezone.utc)
            - dt.timedelta(days=days)).isoformat(timespec="seconds")


def test_rows_with_no_stock_figure_warn_hand_install_and_distributor_too(
        tmp_path):
    rep = _run(tmp_path, [
        {"refdes": ["J2"], "lcsc": "C222", "assembly_class": "hand_install"},
        {"refdes": ["U9"], "mpn": "TPA3116D2DADR", "distributor": "DigiKey",
         "distributor_pn": "296-TPA3116D2DADR-ND",
         "assembly_class": "off_board"}], stock=False)
    refs = sorted(r for w in _kinds(rep, "bom_stock_unchecked")
                  for r in w["refs"])
    assert refs == ["C1", "J1", "J2", "U9"]
    assert rep["status"] == "pass"


def _ws(tmp_path, facts, mpn_rows=None, mpn_at=None):
    (tmp_path / "state.json").write_text("{}", encoding="utf-8")
    (tmp_path / "ledger.json").write_text(json.dumps(
        {"schema": 1, "facts": {f"{f['subject']}/stock": f
                                for f in facts}}), encoding="utf-8")
    if mpn_rows is not None:
        (tmp_path / "reports").mkdir()
        (tmp_path / "reports" / "stock_check_mpn.json").write_text(
            json.dumps({"checked_at": mpn_at, "rows": mpn_rows}),
            encoding="utf-8")


def test_recent_ledger_and_mpn_checks_clear_it_and_old_ones_do_not(tmp_path):
    _ws(tmp_path,
        [{"subject": "C111", "lcsc": "C111", "kind": "stock",
          "status": "verified", "checked_at": _ago(2)},
         {"subject": "C222", "lcsc": "C222", "kind": "stock",
          "status": "verified", "checked_at": _ago(45)}],
        mpn_rows=[{"mpn": "TPA3116D2DADR", "status": "ok"}], mpn_at=_ago(1))
    rep = _run(tmp_path, [
        {"refdes": ["U9"], "mpn": "TPA3116D2DADR", "distributor": "DigiKey",
         "assembly_class": "off_board"}], stock=False)
    left = sorted((w["lcsc"] or w["mpn"], r)
                  for w in _kinds(rep, "bom_stock_unchecked")
                  for r in w["refs"])
    assert left == [("C222", "J1"), ("C222", "J2")]  # the 45-day-old fact


def test_an_unknown_ledger_fact_is_no_figure(tmp_path):
    _ws(tmp_path, [{"subject": "C111", "lcsc": "C111", "kind": "stock",
                    "status": "unknown", "checked_at": _ago(0)}])
    rep = _run(tmp_path, [], stock=False)
    assert "C111" in {w["lcsc"] for w in _kinds(rep, "bom_stock_unchecked")}


def test_this_runs_live_check_counts_as_a_figure(tmp_path):
    rep = {"checked_at": _ago(0),
           "rows": [{"lcsc": "C111", "available": 5000}]}
    rows = [{"Designator": "C1", "LCSC": "C111", "MPN": "",
             "Assembly Class": "smt_placed"},
            {"Designator": "TP1", "LCSC": "", "MPN": "",
             "Assembly Class": "smt_placed"}]
    assert bom_cpl.stock_unchecked(rows, rep, None) == []


def _with(tmp_path, attr, ref="R9", props="", lib="Resistor_SMD:R_0402"):
    """The board plus one more part that the position file doesn't list."""
    pcb, pos, pj = _board(tmp_path, [])
    extra = (f'  (footprint "{lib}" (layer "F.Cu") (at 30 10) (attr {attr})\n'
             f'    (property "Reference" "{ref}") (property "Value" "4k7")\n'
             f'    {props}\n'
             '    (pad "1" smd rect (at 0 0) (size 0.5 0.5) (layers "F.Cu")))\n')
    pcb.write_text(PCB.rstrip()[:-1] + extra + ")\n", encoding="utf-8")
    return pcb, pos, pj


def _run_with(tmp_path, *a, parts=(), **kw):
    pcb, pos, pj = _with(tmp_path, *a, **kw)
    pj.write_text(json.dumps({"parts": list(parts)}), encoding="utf-8")
    rep = bom_cpl.run(pcb, tmp_path / "fab", pos=pos, parts_json=pj,
                      fetch_models=False, easyeda_cache=tmp_path / "e")
    with open(tmp_path / "fab" / "BOM-full.csv", encoding="utf-8-sig",
              newline="") as fh:
        rows = {r["Designator"]: r for r in csv.DictReader(fh)}
    return rep, rows


def test_a_fitted_footprint_missing_from_the_position_file_fails(tmp_path):
    rep, rows = _run_with(tmp_path, "smd")
    bad = [v for v in rep["violations"]
           if v["kind"] == "assembly_unplaced_smt"]
    assert len(bad) == 1 and "R9" in json.dumps(bad[0])
    # and the BOM of record still has its row, read off the board
    assert rows["R9"]["Comment"] == "4k7"
    assert rows["R9"]["Footprint"] == "R_0402"


def test_a_dnp_footprint_missing_from_the_position_file_is_fine(tmp_path):
    rep, _ = _run_with(tmp_path, "smd dnp")
    assert "R9" not in json.dumps(rep["violations"])
    assert _kinds(rep, "bom_excluded_part") == []


def test_a_part_with_a_number_marked_out_of_the_bom_warns(tmp_path):
    rep, _ = _run_with(tmp_path, "smd exclude_from_pos_files exclude_from_bom",
                       props='(property "LCSC" "C333")')
    (w,) = _kinds(rep, "bom_excluded_part")
    assert w["refs"] == ["R9"] and w["numbers"] == {"R9": "C333"}


def test_a_plain_board_feature_out_of_the_bom_is_quiet(tmp_path):
    rep, _ = _run_with(tmp_path, "smd exclude_from_pos_files exclude_from_bom")
    assert _kinds(rep, "bom_excluded_part") == []
    assert _kinds(rep, "bom_hand_unsourced") == []


def test_a_hand_fitted_part_with_nothing_to_buy_it_by_warns(tmp_path):
    rep, _ = _run_with(tmp_path, "smd exclude_from_pos_files")
    assert [w["refs"] for w in _kinds(rep, "bom_hand_unsourced")] == [["R9"]]
    rep, _ = _run_with(tmp_path, "smd exclude_from_pos_files",
                       parts=[{"refdes": ["R9"], "mpn": "RC0402FR-074K7L"}])
    assert _kinds(rep, "bom_hand_unsourced") == []


def test_a_copper_test_point_is_no_part_to_buy(tmp_path):
    rep, _ = _run_with(tmp_path, "smd exclude_from_pos_files", ref="TP1",
                       lib="TestPoint:TestPoint_Pad_D1.0mm")
    assert _kinds(rep, "bom_hand_unsourced") == []
    rep, _ = _run_with(tmp_path, "smd exclude_from_pos_files", ref="TP1",
                       lib="TestPoint:TestPoint_Keystone_5015_Micro-Minature")
    assert len(_kinds(rep, "bom_hand_unsourced")) == 1

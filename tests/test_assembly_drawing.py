"""assembly_drawing.py: the bench's PDF of a board (#1638), bom_cpl writing it
and attest naming the parts a missing or older one leaves unexplained."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import assembly_drawing as ad  # noqa: E402
import attest  # noqa: E402
import bom_cpl  # noqa: E402
import releaselib  # noqa: E402
import state as state_mod  # noqa: E402
from test_attest import BOARD, green_ws  # noqa: E402
from test_check_inductor_polarity import (  # noqa: E402
    END, board as coil_board, chip, coil, dot)


def _smd(ref, x, y, pads, side="F", name="part", extra=""):
    """A footprint with a courtyard round `pads`: [(number, dx, dy, pin)]."""
    w = max(abs(p[1]) for p in pads) + 0.6
    h = max(abs(p[2]) for p in pads) + 0.5
    body = "".join(
        f'(pad "{n}" smd rect (at {dx} {dy}) (size 0.8 0.6) '
        f'(layers "{side}.Cu")'
        + (f' (pinfunction "{pin}")' if pin else "") + ")"
        for n, dx, dy, pin in pads)
    return (f'(footprint "{name}" (layer "{side}.Cu") (at {x} {y}) (attr smd)'
            f'(property "Reference" "{ref}")'
            f'(fp_rect (start {-w} {-h}) (end {w} {h}) '
            f'(stroke (width 0.05) (type solid)) (layer "{side}.CrtYd"))'
            f'{extra}{body})\n')


OUTLINE = ('(gr_rect (start 0 0) (end 40 30) (stroke (width 0.05) '
           '(type solid)) (fill no) (layer "Edge.Cuts"))\n')
PARTS = (
    _smd("D1", 5, 5, [("1", -1.5, 0, "K"), ("2", 1.5, 0, "A")], name="D_SMA")
    + _smd("D2", 15, 5, [("1", -1.5, 0, ""), ("2", 1.5, 0, "")], name="SMA_L4.3")
    + _smd("U1", 25, 15, [("1", -2, -1, "IN"), ("2", -2, 1, "GND"),
                          ("3", 2, 0, "OUT")])
    + _smd("R1", 5, 15, [("1", -0.5, 0, ""), ("2", 0.5, 0, "")])
    + _smd("J1", 30, 25, [("1", -2, 0, ""), ("2", 0, 0, ""), ("3", 2, 0, "")])
    + _smd("U2", 8, 22, [("1", -2, -1, "IN"), ("2", -2, 1, "GND"),
                         ("3", 2, 0, "OUT")], side="B"))
INFO = {"D1": {"cls": "smt_placed"}, "D2": {"cls": "smt_placed"},
        "U1": {"cls": "smt_placed"}, "U2": {"cls": "smt_placed"},
        "R1": {"cls": "dnp", "value": "0R", "note": "Leave it empty."},
        "J1": {"cls": "hand_install", "value": "HDR",
               "note": "Fit it last, flush to the board."}}
POS = ("Ref,Val,Package,PosX,PosY,Rot,Side\n"
       "D1,SS34,D_SMA,5,-5,0,top\nD2,SS34,D_SMA,15,-5,0,top\n"
       "U1,LDO,SOT-23,25,-15,0,top\nU2,LDO,SOT-23,8,-22,0,bottom\n"
       "R1,0R,R_0402,5,-15,0,top\nJ1,HDR,HDR3,30,-25,0,top\n")


def _pcb(path: Path, outline=OUTLINE, parts=PARTS) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("(kicad_pcb (version 20241229)\n"
                    '(layers (0 "F.Cu" signal) (2 "B.Cu" signal) '
                    '(25 "Edge.Cuts" user))\n'
                    f"{outline}{parts})\n", encoding="utf-8")
    return path


def test_every_part_gets_the_mark_its_pads_give(tmp_path):
    parts, outline = ad.read_parts(_pcb(tmp_path / "b.kicad_pcb"), INFO)
    marks = {p["ref"]: p["marks"] for p in parts}
    assert marks["D1"] == {"1": "K"}
    assert marks["D2"] == {"1": "?"}        # nothing names its cathode
    assert marks["U1"] == {"1": "1"} == marks["U2"]
    assert marks["R1"] == {}                # goes in either way round
    assert outline.bounds == pytest.approx((0, 0, 40, 30))


def test_a_diode_named_plus_and_minus_is_marked_at_its_band(tmp_path):
    """The + pin of a diode is its anode; the band the bench looks for is on
    the other pad. A capacitor keeps its +."""
    pads = [("1", -1.5, 0, "-"), ("2", 1.5, 0, "+")]
    pcb = _pcb(tmp_path / "b.kicad_pcb", parts=_smd("D3", 5, 5, pads)
               + _smd("C3", 15, 5, pads))
    parts, _ = ad.read_parts(pcb, {r: {"cls": "smt_placed"}
                                   for r in ("D3", "C3")})
    assert {p["ref"]: p["marks"] for p in parts} == {
        "D3": {"1": "K"}, "C3": {"2": "+"}}


@pytest.mark.parametrize("value,want", [("RP2354A", {"2": "dot"}), ("TPS62130", {})])
@pytest.mark.parametrize("silk", ["", dot(END), dot(-END)])
def test_a_coil_that_works_one_way_round_is_marked_at_its_dot(tmp_path, silk, value, want):
    """At the end the datasheet names, whatever the board's silk shows. A coil
    that goes in either way round gets no mark."""
    pcb = coil_board(tmp_path, chip(value=value), coil(silk))
    parts, _ = ad.read_parts(pcb, {"L1": {"cls": "smt_placed"}})
    assert {p["ref"]: p["marks"] for p in parts}["L1"] == want


def test_the_drawing_has_both_sides_and_the_table(tmp_path):
    pcb = _pcb(tmp_path / "b.kicad_pcb")
    rep = ad.write(pcb, INFO, tmp_path / "b_assembly.pdf")
    assert rep["sides"] == ["F", "B"] and rep["pages"] == 3
    assert rep["by_hand"] == ["J1"] and rep["dnp"] == ["R1"]
    assert rep["polarity_unknown"] == ["D2"]
    assert rep["counts"] == {"smt_placed": 4, "dnp": 1, "hand_install": 1}


def test_a_board_with_only_machine_parts_on_top_is_one_page(tmp_path):
    pcb = _pcb(tmp_path / "b.kicad_pcb", parts=_smd(
        "R1", 5, 15, [("1", -0.5, 0, ""), ("2", 0.5, 0, "")]))
    rep = ad.write(pcb, {"R1": {"cls": "smt_placed"}}, tmp_path / "a.pdf")
    assert rep["pages"] == 1


def test_the_table_says_where_each_part_is_and_what_to_do(tmp_path):
    parts, outline = ad.read_parts(_pcb(tmp_path / "b.kicad_pcb"), INFO)
    pages = {s: ad.Page(outline, s) for s in "FB"}
    j1, r1 = ad.table_rows(parts, pages)
    assert j1[0] == "J1" and j1[1] == "top" and j1[3] == "by hand"
    assert j1[5] == "Fit it last, flush to the board."
    assert r1[0] == "R1" and r1[3] == "leave off"
    assert j1[2] == pages["F"].square(30, 25) != r1[2]


def test_the_bottom_page_is_the_board_turned_over(tmp_path):
    _, outline = ad.read_parts(_pcb(tmp_path / "b.kicad_pcb"), INFO)
    top, bottom = ad.Page(outline, "F"), ad.Page(outline, "B")
    assert top.xy(0, 0)[0] == pytest.approx(bottom.xy(40, 0)[0])
    assert top.xy(8, 22)[1] == pytest.approx(bottom.xy(8, 22)[1])
    assert top.square(1, 1)[0] == "A" and bottom.square(1, 1)[0] != "A"


def test_a_small_parts_name_goes_beside_it_and_covers_nothing(tmp_path):
    from shapely.geometry import box
    row = "".join(_smd(f"R{100 + i}", 20 + 5 * i, 50,
                       [("1", -0.25, 0, ""), ("2", 0.25, 0, "")])
                  .replace("(size 0.8 0.6)", "(size 0.3 0.3)")
                  for i in range(6))
    pcb = _pcb(tmp_path / "b.kicad_pcb", parts=row,
               outline=OUTLINE.replace("40 30", "200 100"))
    parts, outline = ad.read_parts(
        pcb, {f"R{100 + i}": {"cls": "smt_placed"} for i in range(6)})
    pg = ad.Page(outline, "F")
    names = ad.place_names(parts, pg)
    assert len(names) == 6
    spots = []
    for ref, x, y, size, turn in names:
        assert size == ad.READ_REF
        w, h = 0.66 * len(ref) * size / ad.MM, 0.8 * size / ad.MM
        w, h = (h, w) if turn else (w, h)
        spots.append(box(x - w / 2, y - h / 2, x + w / 2, y + h / 2))
    bodies = [box(*ad._page_box(pg, p["body"])) for p in parts]
    for i, s in enumerate(spots):
        assert not any(s.intersects(b) for b in bodies)
        assert not any(s.intersects(o) for o in spots[:i])


def test_the_same_board_gives_the_same_bytes(tmp_path):
    pcb = _pcb(tmp_path / "b.kicad_pcb")
    ad.write(pcb, INFO, tmp_path / "1.pdf")
    ad.write(pcb, INFO, tmp_path / "2.pdf")
    assert (tmp_path / "1.pdf").read_bytes() == \
        (tmp_path / "2.pdf").read_bytes()


def test_status_tells_a_current_drawing_from_an_older_one(tmp_path):
    pcb, fab = _pcb(tmp_path / "b.kicad_pcb"), tmp_path / "fab"
    assert ad.status(fab, pcb) == {"state": "missing", "path": None}
    ad.write(pcb, INFO, fab / "b_assembly.pdf")
    assert ad.status(fab, pcb) == {"state": "current",
                                   "path": "b_assembly.pdf"}
    _pcb(pcb, parts=PARTS.replace("(at 5 15)", "(at 6 15)"))
    assert ad.status(fab, pcb)["state"] == "stale"
    # a drawing somebody else made: there, and not judged
    (fab / "b-assy.pdf").write_bytes(b"%PDF-1.7\n")
    assert ad.status(fab, pcb) == {"state": "other", "path": "b-assy.pdf"}


def test_a_board_with_no_outline_leaves_no_half_drawing(tmp_path, capsys):
    pcb = _pcb(tmp_path / "ws" / "kicad" / "b.kicad_pcb", outline="")
    bom = tmp_path / "ws" / "fab" / "BOM-full.csv"
    bom.parent.mkdir()
    bom.write_text("Designator,Assembly Class\nR1,dnp\n", encoding="utf-8")
    assert ad.main(["--pcb", str(pcb)]) == 2
    assert "Edge.Cuts" in json.loads(capsys.readouterr().out)["error"]
    assert [p.name for p in bom.parent.iterdir()] == ["BOM-full.csv"]


# ------------------------------------------------------------------ bom_cpl

def _bom_cpl(tmp_path, pcb, **kw):
    pos = tmp_path / "b-pos.csv"
    pos.write_text(POS, encoding="utf-8")
    pj = tmp_path / "parts.json"
    pj.write_text(json.dumps({"parts": [
        {"refdes": ["R1", "J1"],
         "refdes_class": {"R1": "dnp", "J1": "hand_install"},
         "refdes_notes": {"J1": "Fit it last."}}]}), encoding="utf-8")
    return bom_cpl.run(pcb, tmp_path / "fab", pos=pos, parts_json=pj,
                       fetch_models=False, easyeda_cache=tmp_path / "e",
                       stock=False, **kw)


def test_bom_cpl_draws_what_its_parts_list_says(tmp_path):
    pcb = _pcb(tmp_path / "b.kicad_pcb")
    drawn = _bom_cpl(tmp_path, pcb, drawing=True)["assembly_drawing"]
    assert drawn["status"] == "pass"
    assert Path(drawn["path"]) == tmp_path / "fab" / "b_assembly.pdf"
    assert drawn["dnp"] == ["R1"] and drawn["by_hand"] == ["J1"]
    assert ad.status(tmp_path / "fab", pcb)["state"] == "current"


def test_bom_cpl_draws_only_when_asked(tmp_path):
    rep = _bom_cpl(tmp_path, _pcb(tmp_path / "b.kicad_pcb"))
    assert rep["assembly_drawing"] == {"status": "skipped"}
    assert not list((tmp_path / "fab").glob("*.pdf"))


def test_a_drawing_that_fails_warns_and_takes_the_old_one_away(tmp_path):
    pcb = _pcb(tmp_path / "b.kicad_pcb")
    before = _bom_cpl(tmp_path, pcb, drawing=True)
    _pcb(pcb, outline="")
    rep = _bom_cpl(tmp_path, pcb, drawing=True)
    assert rep["status"] == before["status"]        # the lists still stand
    assert rep["violations"] == before["violations"]
    [w] = [w for w in rep["warnings"]
           if w["kind"] == "assembly_drawing_failed"]
    assert "Edge.Cuts" in w["message"]
    assert not list((tmp_path / "fab").glob("*.pdf"))


# ------------------------------------------------------------------- attest

BOM = ("Comment,Designator,Assembly Class\n"
       '10k,"R7,R8",smt_placed\nHDR,J1,hand_install\n0R,R9,dnp\n')


def test_attest_names_the_parts_a_missing_drawing_leaves_unexplained(
        tmp_path, capsys):
    ws = green_ws(tmp_path)
    (ws / "fab" / "BOM-full.csv").write_text(BOM, encoding="utf-8")
    st = state_mod.State.load(ws / "state.json")
    for gate in ("verify", "dfm"):      # they read the parts list
        st.record_gate(gate, {"status": "pass", "failing_count": 0,
                              "counts": {"total": 0}})
    st.save()
    assert attest.main(["build", "--workspace", str(ws)]) == 0  # not refused
    out = json.loads(capsys.readouterr().out)
    assert out["action"] == "issued"
    assert out["assembly_drawing"] == {"state": "missing", "path": None,
                                       "refs": ["J1", "R9"]}


def test_a_current_drawing_or_nothing_to_explain_is_quiet(tmp_path):
    ws = green_ws(tmp_path)
    assert releaselib.assembly_drawing_gap(ws) is None      # no such part
    (ws / "fab" / "BOM-full.csv").write_text(BOM, encoding="utf-8")
    pcb = ws / "kicad" / f"{BOARD}.kicad_pcb"
    pdf = ws / "fab" / f"{BOARD}_assembly.pdf"
    pdf.write_bytes(f"%PDF {ad.DIGEST_KEY}={ad.board_digest(pcb)}".encode())
    assert releaselib.assembly_drawing_gap(ws) is None
    pdf.write_bytes(f"%PDF {ad.DIGEST_KEY}=sha256:0".encode())
    assert releaselib.assembly_drawing_gap(ws) == {
        "state": "stale", "path": pdf.name, "refs": ["J1", "R9"]}

"""order_quote on a board with parts on both sides: Economic PCBA solders one
side only, so it is Standard PCBA with a setup and a stencil for each side."""
import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "scripts" / "lib")]

import order_quote  # noqa: E402

STD = yaml.safe_load((ROOT / "reference" / "jlc_pricing.yaml").read_text("utf-8"))["assembly_standard"]


def board(tmp_path, back=("C2",), front=("C1", "U1"), attr="smd", lib="t:r", size=(80, 80)):
    fps = ""
    for i, ref in enumerate((*front, *back)):
        s = "B" if ref in back else "F"
        a = attr if ref in back else "smd"
        fps += (f'(footprint "{"t:QFN-16" if ref[0] == "U" else lib}" (layer "{s}.Cu") (at {5 + 3 * i} 5)\n'
                f'(property "Reference" "{ref}" (at 0 0) (layer "{s}.SilkS"))\n'
                f'(property "Value" "{ref[0]}" (at 0 0) (layer "{s}.Fab"))\n(attr {a})\n'
                f'(pad "1" smd rect (at 0 0) (size 0.5 0.5) (layers "{s}.Cu") (net "A"))\n'
                f'(pad "2" smd rect (at 0 1) (size 0.5 0.5) (layers "{s}.Cu") (net "B")))\n')
    w, h = size
    edge = (f'(gr_rect (start 0 0) (end {w} {h}) (stroke (width 0.1) (type solid)) '
            '(fill none) (layer "Edge.Cuts"))\n')
    f = tmp_path / "b.kicad_pcb"
    f.write_text('(kicad_pcb (version 20240108) (generator "t")\n'
                 '(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))\n'
                 + edge + fps + ")\n")
    return f


def parts(tmp_path, **cls):
    f = tmp_path / "parts.json"
    f.write_text(json.dumps({"parts": [
        {"lcsc": f"C{i}", "basic": True, "refdes": [ref], "price": 0.1,
         "assembly_class": cls.get(ref, "smt_placed")}
        for i, ref in enumerate(("C1", "C2", "U1"))]}))
    return f


def quote(pcb, pj=None, qty=5):
    return order_quote.run(pcb, [qty], ["ENIG"], ["green"], assembly=True, parts_json=pj)


def test_parts_on_both_sides_go_standard_with_two_setups_and_stencils(tmp_path):
    rep = quote(board(tmp_path), parts(tmp_path))
    assert rep["spec"]["both_sides"] is True
    assert rep["spec"]["pcba"]["service"] == "standard"
    row = rep["matrix"][0]
    asm = row["assembly"]
    assert (asm["service"], asm["setup"], asm["stencil"]) == ("standard", 51.12, 16.42)
    assert asm["n_distinct_parts"] == 3 and asm["n_xray"] == 1
    # the parts are in the total, as on every Standard quote
    assert row["total"] == pytest.approx(
        row["pcb"]["total"] + asm["total"] + row["components"]["total"], abs=0.01)


@pytest.mark.parametrize("why", ["dnp", "hand_install"])
def test_a_back_part_nobody_places_leaves_it_one_sided(tmp_path, why):
    rep = quote(board(tmp_path), parts(tmp_path, C2=why))
    assert "both_sides" not in rep["spec"] and "pcba" not in rep["spec"]
    assert "service" not in rep["matrix"][0]["assembly"]


def test_one_sided_board_stays_economic_with_its_parts_in_the_total(tmp_path):
    pcb = board(tmp_path, back=(), front=("C1", "C2", "U1"))
    rep = quote(pcb, parts(tmp_path))
    row = rep["matrix"][0]
    assert "both_sides" not in rep["spec"] and "service" not in row["assembly"]
    assert row["components"]["total"] == pytest.approx(1.5)     # 3 parts, 5 boards, 0.1
    assert row["total"] == pytest.approx(row["pcb"]["total"] + row["assembly"]["total"] + 1.5)
    # no list, or a list that isn't there yet: no parts line
    assert "components" not in quote(pcb)["matrix"][0]
    assert "components" not in quote(pcb, tmp_path / "no.json")["matrix"][0]


def test_every_part_on_the_back_is_still_one_side(tmp_path):
    rep = quote(board(tmp_path, back=("C1", "C2", "U1"), front=()), parts(tmp_path))
    assert "both_sides" not in rep["spec"]


def test_without_a_parts_list_the_board_says(tmp_path):
    asm = quote(board(tmp_path, back=("C2", "C3")))["matrix"][0]["assembly"]
    assert asm["setup"] == STD["setup_fee_both_sides"]
    assert asm["n_distinct_parts"] == 2      # C1 C2 C3 are one part, U1 the other
    # a test point on the back isn't placed
    rep = quote(board(tmp_path, attr="smd exclude_from_pos_files"))
    assert "both_sides" not in rep["spec"]


def test_a_hand_placed_leadless_part_is_not_x_rayed(tmp_path):
    asm = quote(board(tmp_path), parts(tmp_path, U1="hand_install"))["matrix"][0]["assembly"]
    assert asm["n_xray"] == 0 and asm["xray"] == 0


def test_a_panels_copies_find_their_side(tmp_path):
    pcb = board(tmp_path, front=("C1_B1", "U1_B1"), back=("C2_B1",))
    assert quote(pcb, parts(tmp_path))["spec"]["both_sides"] is True
    rep = quote(pcb, parts(tmp_path, C2="dnp"))
    assert "both_sides" not in rep["spec"]


def test_a_vendor_without_standard_prices_keeps_its_own(tmp_path):
    p = yaml.safe_load(order_quote.PRICING.read_text("utf-8"))
    del p["assembly_standard"]
    f = tmp_path / "p.yaml"
    f.write_text(yaml.safe_dump(p))
    rep = order_quote.run(board(tmp_path), [5], ["ENIG"], ["green"], assembly=True,
                          parts_json=parts(tmp_path), pricing_path=f)
    assert rep["spec"]["both_sides"] is True and "pcba" not in rep["spec"]
    assert "service" not in rep["matrix"][0]["assembly"]


def test_a_line_without_refs_is_listed_not_free(tmp_path):
    pj = tmp_path / "parts.json"
    pj.write_text(json.dumps({"parts": [{"lcsc": "C9", "basic": True, "price": 0.1},
                                        {"lcsc": "C8", "basic": True, "price": 1.0,
                                         "refdes": ["C1"]}]}))
    got = order_quote.components_cost(pj, 5)
    assert got["total"] == pytest.approx(5.0) and got["unpriced"] == ["C9"]


def coded(tmp_path, codes):
    """A two-sided board whose footprints carry `codes`: {ref: (LCSC, LCSC Part)}."""
    refs = list(codes)
    f = board(tmp_path, front=refs[:-1], back=refs[-1:])
    s = f.read_text()
    for ref, (pick, lib) in codes.items():
        head = f'(property "Reference" "{ref}" (at 0 0)'
        props = "".join(f'(property "{k}" "{v}" (at 0 0) (layer "F.Fab"))\n'
                        for k, v in (("LCSC", pick), ("LCSC Part", lib)) if v)
        assert head in s
        s = s.replace(head, props + head)
    f.write_text(s)
    return f


def lines(tmp_path, *ents):
    pj = tmp_path / "parts.json"
    pj.write_text(json.dumps({"parts": [{"basic": True, **e} for e in ents]}))
    return pj


def test_lines_without_refs_are_counted_on_the_board(tmp_path):
    pcb = coded(tmp_path, {"C1": ("C9", ""), "C2": ("C9", "C9"), "D1": ("C7", "C8"), "C3": ("", "C9")})
    pj = lines(tmp_path, {"lcsc": "C9", "price": 0.1}, {"lcsc": "C7", "price": 1.0},
               {"lcsc": "C8", "price": 50.0})
    comp = quote(pcb, pj)["matrix"][0]["components"]
    # C9 on C1 C2 C3; D1 is the schematic's C7, not its library part's C8
    assert comp["total"] == pytest.approx(5 * (3 * 0.1 + 1.0))
    assert comp["unpriced"] == ["C8"]        # on the list, on no footprint


def test_a_code_only_the_board_has_is_named(tmp_path):
    pcb = coded(tmp_path, {"C1": ("C9", ""), "C2": ("C5", "")})
    comp = quote(pcb, lines(tmp_path, {"lcsc": "C9", "price": 0.1}))["matrix"][0]["components"]
    assert comp["total"] == pytest.approx(0.5) and comp["unpriced"] == ["C5"]


def test_a_hand_placed_line_is_neither_bought_nor_missing(tmp_path):
    pcb = coded(tmp_path, {"C1": ("C9", ""), "J1": ("C6", ""), "C2": ("C9", "")})
    pj = lines(tmp_path, {"lcsc": "C9", "price": 0.1},
               {"lcsc": "C6", "price": 3.0, "assembly_class": "hand_install"})
    comp = quote(pcb, pj)["matrix"][0]["components"]
    assert comp["total"] == pytest.approx(1.0) and "unpriced" not in comp


def test_a_panels_copies_count_once_per_board(tmp_path):
    pcb = coded(tmp_path, {"C1_B1": ("C9", ""), "C1_B2": ("C9", ""), "C2_B1": ("C9", ""), "C2_B2": ("C9", "")})
    rep = order_quote.run(pcb, [3], ["ENIG"], ["green"], assembly=True, boards_per_panel=2,
                          parts_json=lines(tmp_path, {"lcsc": "C9", "price": 0.1}))
    assert rep["matrix"][0]["components"]["total"] == pytest.approx(2 * 6 * 0.1)
    import geom
    assert order_quote._board_pieces(geom.load_board(pcb)) == {"C9": 2}


def test_a_part_jlc_fits_only_as_standard_pcba_makes_the_board_standard(tmp_path):
    pcb = coded(tmp_path, {"C1": ("C9", ""), "C2": ("C9", ""), "J1": ("C6", "")})
    pcb.write_text(pcb.read_text().replace('"B.', '"F.'))        # one side only
    cap = {"lcsc": "C9", "price": 0.1, "refdes": ["C1", "C2"]}
    jack = {"lcsc": "C6", "price": 1.0, "refdes": ["J1"]}
    rep = quote(pcb, lines(tmp_path, cap, jack))
    assert "pcba" not in rep["spec"] and "standard_only_parts" not in rep["spec"]
    rep = quote(pcb, lines(tmp_path, cap, {**jack, "pcba": "standard_only"}))
    asm = rep["matrix"][0]["assembly"]
    assert rep["spec"]["standard_only_parts"] == ["C6"] and "both_sides" not in rep["spec"]
    assert (asm["service"], asm["setup"]) == ("standard", STD["setup_fee"])
    # a part you solder yourself leaves the board on Economic
    rep = quote(pcb, lines(tmp_path, cap, {**jack, "pcba": "standard_only", "assembly_class": "hand_install"}))
    assert "pcba" not in rep["spec"] and "standard_only_parts" not in rep["spec"]


def test_a_standard_only_answer_in_the_stock_report_counts(tmp_path):
    """The code is on the board and on no line of parts.json; the lines have no refs."""
    (tmp_path / "state.json").write_text("{}")
    for d in ("kicad", "reports"):
        (tmp_path / d).mkdir()
    pcb = coded(tmp_path / "kicad", {"C1": ("C9", ""), "J1": ("C6", ""), "C2": ("C9", "")})
    (tmp_path / "reports" / "stock_check.json").write_text(json.dumps({"rows": [
        {"lcsc": c, "checked_at": "2026-12-29", "jlc": {"pcba": "standard_only"}} for c in ("C6", "C5")]}))
    rep = quote(pcb, lines(tmp_path, {"lcsc": "C9", "price": 0.1}))
    assert rep["spec"]["standard_only_parts"] == ["C6"]      # C5 is on no footprint
    rep = quote(pcb, lines(tmp_path, {"lcsc": "C9", "price": 0.1}, {"lcsc": "C6", "price": 1.0}))
    assert rep["spec"]["standard_only_parts"] == ["C6"]


@pytest.mark.parametrize("size, panel", [((60, 60), True), ((80, 80), False)])
def test_the_order_says_to_pick_standard_and_why(tmp_path, size, panel):
    import order_submit
    pcb = board(tmp_path, size=size)
    pj = parts(tmp_path)
    pj.write_text(pj.read_text().replace('"basic"', '"pcba": "standard_only", "basic"', 1))
    f, fab = tmp_path / "q.json", tmp_path / "fab"
    fab.mkdir()
    f.write_text(json.dumps(quote(pcb, pj)))
    steps = order_submit.run(pcb, fab, quote=f)["human_steps"]
    step, = [s for s in steps if s.startswith("PCBA TYPE:")]
    assert "'Standard'" in step and "parts on both sides" in step and "C0" in step
    assert ("panel" in step) is panel
    assert steps[-1].startswith("Review, then pay.")
    # back on Economic, the step of the earlier run goes too
    plain = board(tmp_path, back=(), front=("C1", "C2", "U1"), size=size)
    f.write_text(json.dumps(quote(plain, parts(tmp_path))))
    man = order_submit.run(plain, fab, quote=f)
    order_submit._merge_prior_api(man, {"human_steps": steps})
    assert not [s for s in man["human_steps"] if s.startswith("PCBA TYPE:")]

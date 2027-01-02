"""check_words: the sheet, the reading and what the check makes of it. The
model is never asked here: `read` gets a stand-in."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import check_words  # noqa: E402
import datasheet_extract  # noqa: E402

MUTANTS = ROOT / "tests/golden/mutants"
HEAD = """(kicad_pcb (version 20240108) (generator "pcbnew")
 (general (thickness 1.6))
 (title_block (title "Lamp") (rev "B"))
 (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (37 "F.SilkS" user)
  (40 "Dwgs.User" user) (44 "Edge.Cuts" user) (49 "F.Fab" user))
 (net 0 "") (net 1 "+5V") (net 2 "GND")
 (gr_rect (start 0 0) (end 40 20) (stroke (width 0.1) (type default))
  (fill none) (layer "Edge.Cuts"))
"""


def part(turn=0, extra=""):
    return f""" (footprint "x:J" (layer "F.Cu") (at 10 10 {turn})
  (property "Reference" "J1" (at 0 -2 0) (layer "F.SilkS"))
  (property "Value" "IN" (at 0 2 0) (layer "F.Fab"))
  (property "mpn" "ABC-1" (at 0 0 0) (layer "F.Fab") (hide yes))
  {extra}
  (pad "1" thru_hole circle (at 0 0) (size 2 2) (drill 1) (layers "*.Cu")
   (net 1 "+5V"))
  (pad "2" thru_hole circle (at 4 0) (size 2 2) (drill 1) (layers "*.Cu")
   (net 2 "GND")))
"""


def text(words, x=10, y=14, layer="F.SilkS", more="", size="1.2 0.9"):
    return (f' (gr_text "{words}" (at {x} {y}) (layer "{layer}"){more}'
            f' (effects (font (size {size}) (thickness 0.15))))\n')


def board(tmp_path, *items, name="b"):
    p = tmp_path / f"{name}.kicad_pcb"
    p.write_text(HEAD + "".join(items) + ")\n", encoding="utf-8")
    return p


def judged(pcb, **more):
    """run() after a reading that calls every text right, but for `more`."""
    sheet, texts = check_words.sheet_of(pcb, "")
    said = {f"T{n}": {"verdict": more.get(t["text"], "right"), "why": "because"}
            for n, t in enumerate(texts, 1)}
    at = pcb.parent / "reports/words.json"
    at.parent.mkdir(exist_ok=True)
    at.write_text(json.dumps(check_words.read(
        sheet, len(texts), lambda s: {"texts": said, "missing": more.get("missing", [])})))
    return check_words.run(["--pcb", str(pcb)])[0]


def test_the_sheet_puts_each_text_beside_the_nearest_pins(tmp_path):
    sheet, texts = check_words.sheet_of(
        board(tmp_path, part(), text("12V IN")), "The lamp takes 5 V.")
    assert [t["text"] for t in texts] == ["12V IN"]
    assert texts[0]["height"] == 1.2        # (size HEIGHT WIDTH)
    for want in ("The lamp takes 5 V.", "outline 40.0 x 20.0 mm", "its cutouts: none",
                 "finished hole, after plating", "thickness 1.6 mm",
                 "title block, rev: B", "plated holes of 1 mm in J1", "mpn: ABC-1",
                 "1=+5V, 2=GND", 'T1: "12V IN"', "printed on the board, front",
                 "J1 pin 1 = +5V, 4.0 above;"):
        assert want in sheet, want


@pytest.mark.parametrize("turn, at", [(0, (13.0, 11.0)), (90, (11.0, 7.0))])
def test_a_text_in_a_turned_part_stands_where_kicad_draws_it(tmp_path, turn, at):
    own = '(fp_text user "TIP +" (at 3 1) (layer "F.SilkS"))'
    _, texts = check_words.sheet_of(board(tmp_path, part(turn, own)), "")
    assert [t["text"] for t in texts] == ["TIP +"]
    assert texts[0]["pos"] == pytest.approx(at) and texts[0]["ref"] == "J1"


def test_a_variable_is_filled_in_or_left_as_it_prints(tmp_path):
    pcb = board(tmp_path, text("REV ${REVISION} ${VIN} ${NOBODY}"))
    pcb.with_suffix(".kicad_pro").write_text('{"text_variables": {"VIN": "5V"}}')
    assert check_words.sheet_of(pcb, "")[1][0]["text"] == "REV B 5V ${NOBODY}"


def test_names_values_and_hidden_texts_are_left_out(tmp_path):
    own = ('(fp_text user "${REFERENCE}" (at 0 0) (layer "F.Fab"))'
           '(fp_text user "J1" (at 0 0) (layer "F.SilkS"))')
    pcb = board(tmp_path, part(0, own), text("OLD", more=" (hide yes)"), text("ON"),
                text("FAB: 1.6 mm", layer="Dwgs.User"))
    assert {t["text"] for t in check_words.sheet_of(pcb, "")[1]} == {"ON", "FAB: 1.6 mm"}


def test_each_verdict_gets_its_own_finding(tmp_path):
    pcb = board(tmp_path, part(), text("A"), text("B", 20), text("C", 25), text("D", 30),
                text("E", 35))
    out = judged(pcb, A="wrong", B="harmful", C="unclear", D="cant_tell",
                 missing=[{"ref": "J1", "why": "which pole is plus?"}])
    assert [(v["kind"], v["severity"], v.get("silk_text")) for v in out["violations"]] == [
        ("words_wrong", "warning", "A"), ("words_harmful", "warning", "B"),
        ("words_unclear", "warning", "C"), ("words_missing", "warning", None)]
    assert out["violations"][3]["refs"] == ["J1"]
    assert out["violations"][0]["pos"] == [10.0, 14.0]
    assert out["not_judged"] == ['"D" (F.SilkS): because']


def test_all_right_is_quiet(tmp_path):
    out = judged(board(tmp_path, part(), text("5V IN")))
    assert out["violations"] == [] and out["status"] == "pass"
    assert not out.get("nothing_to_judge")


def test_a_reading_of_another_board_does_not_count(tmp_path):
    pcb = board(tmp_path, part(), text("5V IN"))
    judged(pcb, **{"5V IN": "wrong"})
    board(tmp_path, part(), text("12V IN"))
    out = check_words.run(["--pcb", str(pcb)])[0]
    assert out["violations"] == [] and "changed after" in out["nothing_to_judge"]


def test_a_new_brief_ends_the_reading(tmp_path):
    pcb = board(tmp_path, part(), text("5V IN"))
    judged(pcb)
    (tmp_path / "requirements.md").write_text("It takes 12 V now.")
    assert "changed after" in check_words.run(["--pcb", str(pcb)])[0]["nothing_to_judge"]


TERMINAL = {"mpn": "ABC-1", "description": "screw terminal",
            "operating_temp_c": [-40, 105],
            "derating": {"what": "current", "points": [[40, 100], [85, 60.5]]},
            "mechanical": {"height": {"max_mm": 8.8}, "wire": {
                "strip_mm": [5, 6], "awg": [16, 24], "solid_max_mm2": 1.5,
                "stranded_max_mm2": 1, "torque_nm": 0.19}}}


def in_a_workspace(tmp_path, *items, **records):
    """A board in its own folder, with a parts folder beside that one."""
    (tmp_path / "layout").mkdir(exist_ok=True)
    (tmp_path / "parts").mkdir(exist_ok=True)
    for name, doc in records.items():
        (tmp_path / "parts" / f"{name.replace('_', '-')}.json").write_text(json.dumps(doc))
    return board(tmp_path / "layout", *items)


def datasheets(pcb, parts=None):
    """The sheet's lines about what the parts' records say."""
    sheet = check_words.sheet_of(pcb, "", check_words._parts_of(pcb, parts))[0]
    return sheet.partition("datasheets of these parts")[2].partition("\n## ")[0].splitlines()[1:]


def test_the_record_s_form_takes_the_wire_and_the_warm_air():
    import jsonschema
    doc = TERMINAL | {"pinout": [{"pin": "1", "name": "A", "type": "passive"}]}
    jsonschema.validate(doc, datasheet_extract.DATASHEET_SCHEMA)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(doc | {"derating": {"what": "current", "points": [[85, 60]]}},
                            datasheet_extract.DATASHEET_SCHEMA)


def test_the_sheet_gives_what_a_record_holds(tmp_path):
    pcb = in_a_workspace(tmp_path, part(), text("STRIP 12 MM"), ABC_1=TERMINAL)
    assert [x for x in datasheets(pcb) if x] == [
        "- J1 (ABC-1): screw terminal; stands at most 8.8 mm above the board; "
        "works in air from -40 to 105 C; current by the air around it: 100 % at "
        "40 C, 60.5 % at 85 C; strip the wire 5 to 6 mm, takes AWG 16 to 24, "
        "solid wire up to 1.5 mm2, stranded wire up to 1 mm2, turn its screw "
        "with 0.19 N m"]
    assert datasheets(pcb, str(tmp_path / "parts")) == datasheets(pcb)


def test_the_sheet_gives_what_a_converter_starts_into(tmp_path):
    import jsonschema
    doc = {"mpn": "K-12", "max_load_capacitance": [
        {"output_v": 12, "max_uf": 680, "source": "page 1"},
        {"output_v": -12, "max_uf": 330, "source": "page 1"}]}
    form = datasheet_extract.DATASHEET_SCHEMA
    jsonschema.validate(doc | {"pinout": [{"pin": "1", "name": "Vo", "type": "power_out"}]}, form)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(doc | {
            "pinout": [{"pin": "1", "name": "Vo", "type": "power_out"}],
            "max_load_capacitance": [{"output_v": 12}]}, form)
    pcb = in_a_workspace(tmp_path, part(), text("UP TO 10000uF"), ABC_1=doc)
    assert ("- J1 (K-12): starts into at most 680 uF where it makes +12 V, 330 uF where it "
            "makes -12 V on its output, with the capacitors of all it feeds counted in"
            ) in datasheets(pcb)
    in_a_workspace(tmp_path, part(), ABC_1={"mpn": "K-5", "max_load_capacitance": [
        {"max_uf": 47}]})
    assert any("at most 47 uF on its output" in x for x in datasheets(pcb))


def test_the_sheet_says_which_figure_is_not_held(tmp_path):
    block = part().replace("x:J", "TerminalBlock:Screw_2")
    pcb = in_a_workspace(tmp_path, block, text("STRIP 12 MM"))
    assert [x for x in datasheets(pcb) if x] == [
        "- no figure for how high it stands: J1",
        "- no figure for the air it works in: J1",
        "- no figure for how long to strip its wire: J1"]
    # a plain connector isn't asked for a strip length, a mounting hole for nothing
    pcb = in_a_workspace(tmp_path, part(), text("STRIP 12 MM"))
    assert not [x for x in datasheets(pcb) if "strip" in x]
    hole = part().replace("x:J", "MountingHole:MountingHole_3.2mm")
    assert datasheets(in_a_workspace(tmp_path, hole, text("M3"))) == []


def test_a_parts_list_gives_the_air_where_no_record_does(tmp_path):
    pcb = in_a_workspace(tmp_path, part(), text("LAB"), parts={"parts": [
        {"refs": ["J1"], "mpn": "ABC-1", "attributes": [
            {"name": "Operating Temperature", "value": "-25℃~+85℃"}]}]})
    assert "- J1 (ABC-1): works in air from -25 to 85 C" in datasheets(pcb)


def test_without_a_parts_folder_the_sheet_is_silent_about_it(tmp_path):
    assert datasheets(board(tmp_path, part(), text("5V IN"))) == []


def test_a_changed_record_ends_the_reading(tmp_path):
    pcb = in_a_workspace(tmp_path, part(), text("STRIP 6 MM"), ABC_1=TERMINAL)
    at = pcb.parent / "reports/words.json"
    at.parent.mkdir()
    sheet, texts = check_words.sheet_of(pcb, "", tmp_path / "parts")
    at.write_text(json.dumps(check_words.read(sheet, 1, lambda s: {
        "texts": {"T1": {"verdict": "wrong", "why": "5 to 6 mm"}}})))
    assert len(check_words.run(["--pcb", str(pcb)])[0]["violations"]) == 1
    in_a_workspace(tmp_path, part(), text("STRIP 6 MM"), ABC_1=TERMINAL | {
        "operating_temp_c": [-40, 85]})
    out = check_words.run(["--pcb", str(pcb)])[0]
    assert out["violations"] == [] and "part's record changed" in out["nothing_to_judge"]


def test_an_unread_board_says_so_and_one_without_text_too(tmp_path):
    pcb = board(tmp_path, part(), text("5V IN"))
    assert "nobody has read the 1 texts" in check_words.run(
        ["--pcb", str(pcb)])[0]["nothing_to_judge"]
    bare = board(tmp_path, part(), name="bare")
    assert "no text of its own" in check_words.run(
        ["--pcb", str(bare)])[0]["nothing_to_judge"]


def test_a_reader_that_leaves_a_text_out_is_asked_again():
    full = {"texts": {"T1": {"verdict": "right"}, "T2": {"verdict": "wrong"}}}
    answers = [{"texts": {"T1": {"verdict": "right"}}}, full]
    assert check_words.read("s", 2, lambda s: answers.pop(0))["texts"] == full["texts"]
    with pytest.raises(RuntimeError, match="T2 has no verdict"):
        check_words.read("s", 2, lambda s: {"texts": {"T1": {"verdict": "right"}}})


@pytest.mark.parametrize("name", ["crystal-word-false", "note-forbids-plating",
                                  "note-that-is-not-there", "input-without-a-word"])
def test_the_planted_boards_still_match_their_reading(name):
    out = check_words.run(["--pcb", str(MUTANTS / name / "blinky2.kicad_pcb")])[0]
    assert len(out["violations"]) == 1, out.get("nothing_to_judge") or (
        "rebuild it: python tests/golden/mutations/" + name.replace("-", "_") + ".py")

"""schem_lint: counts of what makes a drawn sheet hard to read."""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "tests"))

import schem_layout as sl  # noqa: E402
import schem_lint  # noqa: E402
from test_schem_layout import _fets, _pair_fets  # noqa: E402


@pytest.mark.skipif(sl.env.find_kicad_cli() is None or shutil.which("pdftotext") is None,
                    reason="no kicad-cli or pdftotext")
def test_not_upright_counts_upside_down_transistors(tmp_path):
    path = _fets(tmp_path)
    m = schem_lint.measure(path, sl._cli())
    assert m["not_upright"] == 2 and m["examples"]["not_upright"] == ["Q1", "Q2"]
    sl.run(path)
    assert schem_lint.measure(path, sl._cli())["not_upright"] == 0


@pytest.mark.skipif(sl.env.find_kicad_cli() is None or shutil.which("pdftotext") is None,
                    reason="no kicad-cli or pdftotext")
def test_measure_counts_split_pairs_so_layout_gates_see_them(tmp_path):
    # the site passes gate on measure alone: pcb-0028-a's lift put C4 and C5
    # between Q1 and Q2 because the split was counted only across files
    path = _pair_fets(tmp_path, [("CTL", "COM")] * 3)
    assert schem_lint.measure(path, sl._cli())["pair_split"] == len(schem_lint.pair_split([path])) == 2


@pytest.mark.skipif(sl.env.find_kicad_cli() is None or shutil.which("pdftotext") is None,
                    reason="no kicad-cli or pdftotext")
def test_off_page_counts_what_runs_past_the_paper(tmp_path):
    path = _fets(tmp_path)
    assert schem_lint.measure(path, sl._cli())["off_page"] == 0
    text = path.read_text(encoding="utf-8")
    path.write_text(re.sub(r'\(paper "[^"]*"[^()]*\)', '(paper "User" 60 60)', text),
                    encoding="utf-8")
    m = schem_lint.measure(path, sl._cli())
    assert m["off_page"] > 0
    found = {e[0] for e in schem_lint.off_page(sl.Sheet(path), [(70, 1, 75, 2, "NAME")])}
    assert {"wire", "NAME"} < found and {"Q1", "Q2"} & found
    assert schem_lint.main(["--sch", str(path), "--max-off-page", "0"]) == 1


_FLANGE_SHEET = """(kicad_sch (version 20231120) (generator "eeschema")
 (uuid "0f0f0f0f-0000-4000-8000-000000000001") (paper "A4")
 (lib_symbols (symbol "t:R_Flange" (pin_numbers (hide yes)) (pin_names (hide yes))
  (in_bom yes) (on_board yes)
  (property "Reference" "R" (at 2.032 1.5 90) (effects (font (size 1.27 1.27))))
  (property "Value" "50R0" (at 2.032 -1.5 90) (effects (font (size 1.27 1.27))))
  (symbol "R_Flange_0_1"
   (rectangle (start -1.016 -2.54) (end 1.016 2.54)
    (stroke (width 0.254) (type default)) (fill (type none)))
   (text "GND via 2x flange straps" (at 1.6 -3.2 0)
    (effects (font (size 0.8 0.8)) (justify left))))
  (symbol "R_Flange_1_1"
   (pin passive line (at 0 3.81 270) (length 1.27)
    (name "RF" (effects (font (size 1.27 1.27)))) (number "1" (effects (font (size 1.27 1.27)))))
   (pin passive line (at 0 -3.81 90) (length 1.27)
    (name "GND" (effects (font (size 1.27 1.27)))) (number "2" (effects (font (size 1.27 1.27))))))))
 (symbol (lib_id "t:R_Flange") (at 128.27 67.31 0) (unit 1) (in_bom yes) (on_board yes)
  (dnp no) (uuid "0f0f0f0f-0000-4000-8000-000000000002")
  (property "Reference" "R1" (at 130.81 66.04 0) (effects (font (size 1.27 1.27)) (justify left)))
  (property "Value" "50R 500W" (at {vx} {vy} 0) (effects (font (size 1.27 1.27)) (justify {vj})))
  (pin "1" (uuid "0f0f0f0f-0000-4000-8000-000000000003"))
  (pin "2" (uuid "0f0f0f0f-0000-4000-8000-000000000004"))))
"""


@pytest.mark.skipif(sl.env.find_kicad_cli() is None or shutil.which("pdftotext") is None,
                    reason="no kicad-cli or pdftotext")
def test_a_note_written_in_a_symbol_is_not_its_body(tmp_path):
    # rf-load R1: the note's words, and the name and value beside the body,
    # all counted as text on the part (8), because the body was boxed with
    # the note in it; the body is the drawn part only
    path = tmp_path / "flange.kicad_sch"
    path.write_text(_FLANGE_SHEET.format(vx=130.81, vy=68.58, vj="left"))
    m = schem_lint.measure(path, sl._cli())
    assert m["text_part"] == 0, m["examples"]["text_part"]
    # twin: a value written over the drawn body is still counted
    path.write_text(_FLANGE_SHEET.format(vx=128.27, vy=67.31, vj="left"))
    m = schem_lint.measure(path, sl._cli())
    assert m["text_part"] >= 1 and "50R" in m["examples"]["text_part"]


_TWO_TEXTS = """(kicad_sch (version 20231120) (generator "eeschema")
 (uuid "0f0f0f0f-0000-4000-8000-000000000011") (paper "A4")
 (lib_symbols)
 (text "-2V5A" (at 120 {ya} 0) (effects (font (size 1.27 1.27)) (justify left bottom))
  (uuid "0f0f0f0f-0000-4000-8000-000000000012"))
 (text "GND_S" (at 121 {yb} 0) (effects (font (size 1.27 1.27)) (justify left bottom))
  (uuid "0f0f0f0f-0000-4000-8000-000000000013"))
 (text "50R 500W" (at 120 90 0) (effects (font (size 1.27 1.27)) (justify left bottom))
  (uuid "0f0f0f0f-0000-4000-8000-000000000014")))
"""


@pytest.mark.skipif(sl.env.find_kicad_cli() is None or shutil.which("pdftotext") is None,
                    reason="no kicad-cli or pdftotext")
def test_text_touch_counts_words_that_meet_without_overlapping(tmp_path):
    # electrometer U203: GND_S's letters 0.02 mm under -2V5A's read as one
    # smudge, and text_text (an overlap of 0.25 mm both ways) counted nothing
    path = tmp_path / "touch.kicad_sch"
    cli = sl._cli()
    ink = {}
    for yb in (71.0, 72.0):
        path.write_text(_TWO_TEXTS.format(ya=70.0, yb=yb))
        ws = {w[4]: w for w in schem_lint.words(_pdf(path, cli, tmp_path))}
        ink[yb] = ws["GND_S"][1] - ws["-2V5A"][3]
    # where the bottom edge of the upper word's ink sits, from the sheet as drawn
    step = ink[72.0] - ink[71.0]
    at = 71.0 + (0.02 - ink[71.0]) / step
    path.write_text(_TWO_TEXTS.format(ya=70.0, yb=round(at, 3)))
    m = schem_lint.measure(path, cli)
    assert m["text_touch"] == 1 and m["text_text"] == 0, m["examples"]
    assert {"-2V5A", "GND_S"} == set(m["examples"]["text_touch"][0][:2])
    # twins: a ref-over-value gap (0.1 mm) and half a millimetre read clear
    for clear in (0.1, 0.5):
        path.write_text(_TWO_TEXTS.format(ya=70.0, yb=round(at + (clear - 0.02) / step, 3)))
        m = schem_lint.measure(path, cli)
        assert m["text_touch"] == 0 and m["text_text"] == 0, (clear, m["examples"])
    # planted: ink 0.1 mm deep (under text_text's 0.25 both ways) still touches
    path.write_text(_TWO_TEXTS.format(ya=70.0, yb=round(at - 0.12 / step, 3)))
    m = schem_lint.measure(path, cli)
    assert m["text_touch"] == 1 and m["text_text"] == 0, m["examples"]
    # twin: a real overlap is text_text, not counted twice
    path.write_text(_TWO_TEXTS.format(ya=70.0, yb=70.5))
    m = schem_lint.measure(path, cli)
    assert m["text_text"] == 1 and m["text_touch"] == 0, m["examples"]


def _pdf(path, cli, tmp_path):
    import subprocess
    out = tmp_path / "s.pdf"
    subprocess.run([cli, "sch", "export", "pdf", "-o", str(out), str(path)],
                   capture_output=True, check=True, timeout=300)
    return out


def _with(sheet: str, extra: str) -> str:
    """SHEET with EXTRA items added before its closing paren."""
    return sheet.rstrip()[:-1] + "\n " + extra + ")\n"


_FREE = ('(text "{t}" (at {x} {y} 0) (effects (font (size 1.27 1.27)) (justify left bottom))'
         ' (uuid "0f0f0f0f-0000-4000-8000-0000000000{u}"))')


@pytest.mark.skipif(sl.env.find_kicad_cli() is None or shutil.which("pdftotext") is None,
                    reason="no kicad-cli or pdftotext")
def test_a_word_on_another_parts_leg_is_text_on_a_part(tmp_path):
    # pd-trigger C1B: its value "10uF 50V X5R" ran across F1's pin line, the
    # leg between body and wire; the body test missed it (clear by 0.5 mm)
    path = tmp_path / "leg.kicad_sch"
    cli = sl._cli()
    base = _FLANGE_SHEET.format(vx=130.81, vy=68.58, vj="left")
    # R1's top leg runs x 128.27, y 63.5..64.77
    path.write_text(_with(base, _FREE.format(t="47uF", x=126.0, y=64.0, u=21)))
    m = schem_lint.measure(path, cli)
    assert "47uF" in m["examples"]["text_part"], m["examples"]
    # twin: the same word clear of the leg
    path.write_text(_with(base, _FREE.format(t="47uF", x=118.0, y=64.0, u=21)))
    m = schem_lint.measure(path, cli)
    assert m["text_part"] == 0, m["examples"]
    # twin: the part's own value beside its own leg is its own
    path.write_text(_FLANGE_SHEET.format(vx=126.0, vy=64.0, vj="left"))
    m = schem_lint.measure(path, cli)
    assert "50R" not in m["examples"]["text_part"], m["examples"]


_WIRE = ('(wire (pts (xy {x} 80) (xy {x} 100)) (stroke (width 0) (type default))'
         ' (uuid "0f0f0f0f-0000-4000-8000-000000000031"))')


@pytest.mark.skipif(sl.env.find_kicad_cli() is None or shutil.which("pdftotext") is None,
                    reason="no kicad-cli or pdftotext")
def test_text_wire_counts_a_wire_through_the_space_of_a_phrase(tmp_path):
    # a wire down the space between two words of one value touched neither
    # word's ink and read as two labels, "10uF 50V | X5R"
    path = tmp_path / "space.kicad_sch"
    cli = sl._cli()
    sheet = _TWO_TEXTS.format(ya=40.0, yb=45.0)
    path.write_text(sheet)
    ws = {w[4]: w for w in schem_lint.words(_pdf(path, cli, tmp_path))}
    gap = (ws["50R"][2] + ws["500W"][0]) / 2
    path.write_text(_with(sheet, _WIRE.format(x=round(gap, 3))))
    m = schem_lint.measure(path, cli)
    assert m["text_wire"] == 1, m["examples"]
    # twin: the same wire clear of the phrase
    path.write_text(_with(sheet, _WIRE.format(x=round(ws["500W"][2] + 3, 3))))
    m = schem_lint.measure(path, cli)
    assert m["text_wire"] == 0, m["examples"]


@pytest.mark.skipif(sl.env.find_kicad_cli() is None or shutil.which("pdftotext") is None,
                    reason="no kicad-cli or pdftotext")
@pytest.mark.parametrize("kind", ["hierarchical_label", "global_label"])
@pytest.mark.parametrize("ang, out", [(0, (1, 0)), (90, (0, -1)), (180, (-1, 0)), (270, (0, 1))])
def test_text_wire_counts_a_wire_through_a_ports_arrow(tmp_path, kind, ang, out):
    # vna mcu: an upright wire ran down the backs of the arrows of RX_LF and
    # SW_SRC_BAND, one grid step past their tips and clear of both names: count 0
    tip, (ox, oy) = (101.6, 101.6), out
    port = (f'({kind} "RX_LF" (shape input) (at {tip[0]} {tip[1]} {ang}) (effects'
            f' (font (size 1.27 1.27)) (justify {"left" if ang < 180 else "right"})) (uuid "p1"))')
    own = _wire((tip[0] - 10.16 * ox, tip[1] - 10.16 * oy), tip, "p2")

    def across(d):
        """A wire square to the port, D mm out from its tip."""
        x, y = tip[0] + d * ox, tip[1] + d * oy
        return _wire((x - 5.08 * oy, y - 5.08 * ox), (x + 5.08 * oy, y + 5.08 * ox), "p3")

    def count(*forms):
        _labelled(tmp_path, [port, *forms])
        m = schem_lint.measure(tmp_path / "twin.kicad_sch", sl._cli())
        return m["text_wire"], m["examples"]["text_wire"]

    for d in (0.6, 1.27):
        n, seen = count(own, across(d))
        assert n == 1 and seen[0][0] == "RX_LF", d
    assert count(own)[0] == 0               # its own wire ends on the tip
    assert count(own, across(0.0))[0] == 0  # a port straight on an upright wire
    assert count(own, across(-1.27))[0] == 0


def test_cuts_sees_a_run_across_the_way_only_inside_both():
    way = ((10.0, 5.0), (4.0, 5.0))                 # arrow right, name left
    assert schem_lint._cuts(way, (7.0, 0.0, 7.0, 10.0))       # a wire between them
    assert not schem_lint._cuts(way, (12.0, 0.0, 12.0, 10.0))  # beyond the arrow
    assert not schem_lint._cuts(way, (7.0, 6.0, 7.0, 10.0))    # ends short of the way
    assert not schem_lint._cuts(way, (0.0, 5.0, 20.0, 5.0))    # along it, not across


def test_mark_wire_counts_another_nets_wire_between_a_mark_and_its_name():
    """pd-trigger's J1 GND printed left of the CC1 wire with its arrow right
    of it: no word touched a line, but the name read as CC1's."""
    from types import SimpleNamespace as NS
    gnd, cc1 = object(), object()
    mark = NS(is_power=True, is_flag=False, value="GND", ref="#PWR1",
              body_box=lambda: (9.0, 4.0, 11.0, 6.0))
    sheet = NS(syms=[mark], sym_net={id(mark): gnd}, seg_net=[cc1])
    name_far = [(4.0, 4.5, 6.0, 5.5, "GND")]      # left of the wire at x=7
    name_near = [(12.0, 4.5, 15.0, 5.5, "GND")]   # right, on the arrow's side
    wire = [(7.0, 0.0, 7.0, 10.0)]
    assert len(schem_lint.mark_wire(sheet, name_far, wire)) == 1
    assert schem_lint.mark_wire(sheet, name_near, wire) == []


def test_mark_stray_counts_a_power_name_nearer_another_part_than_its_glyph():
    """pd-trigger's sideways GND marks printed their name past the glyph's
    tip, by J1's pins and R14: the name read as the next part's. The pin the
    mark stands on is its own and doesn't count."""
    from types import SimpleNamespace as NS
    glyph = (10.0, 4.0, 12.0, 6.0)
    mark = NS(is_power=True, is_flag=False, value="GND", ref="#PWR1",
              body_box=lambda notes=True: glyph)
    part = NS(is_power=False, is_flag=False, value="R", ref="R1",
              body_box=lambda notes=True: (20.0, 3.0, 24.0, 7.0),
              visible_pins=lambda: ["1", "2"],
              pin_page=lambda p: {"1": (12.0, 5.0), "2": (24.0, 5.0)}[p])
    sheet = NS(syms=[mark, part])
    past_tip = [(14.0, 4.5, 19.2, 5.5, "GND")]     # 2 from its glyph, 0.8 from R1
    above = [(9.5, 2.0, 12.5, 3.5, "GND")]          # over its glyph, on its own pin's side
    assert schem_lint.mark_stray(sheet, past_tip) == [("GND", "#PWR1", "R1")]
    assert schem_lint.mark_stray(sheet, above) == []



def test_mark_stray_holds_a_name_in_line_with_its_glyph_to_what_is_in_line():
    """pcb-0020's GND on its pin's row beside U5 sat as near the long +3V3
    arrow a row up as its own small triangle: in line with its own glyph,
    it reads as its own. Out of line, the same gaps still count."""
    from types import SimpleNamespace as NS
    gnd = NS(is_power=True, is_flag=False, value="GND", ref="#PWR1",
             body_box=lambda notes=True: (14.0, 9.4, 15.3, 10.6))
    vcc = NS(is_power=True, is_flag=False, value="+3V3", ref="#PWR2",
             body_box=lambda notes=True: (11.5, 6.9, 15.3, 8.1))
    sheet = NS(syms=[gnd, vcc])
    on_row = [(10.0, 9.4, 12.5, 10.6, "GND")]       # 1.5 from its glyph, 1.3 from +3V3's
    lifted = [(10.0, 8.6, 12.5, 9.3, "GND")]        # off its row: 0.3 from +3V3's
    assert schem_lint.mark_stray(sheet, on_row) == []
    assert schem_lint.mark_stray(sheet, lifted) == [("GND", "#PWR1", "+3V3")]


def test_a_power_name_is_a_lone_word_not_one_in_a_note():
    """pcb-0009's R1 prints "GND via 2x flange straps" just above its GND
    mark: the name is the lone GND under the glyph, not the note's word."""
    from types import SimpleNamespace as NS
    gnd = NS(body_box=lambda notes=True: (63.5, 36.83, 66.04, 39.37), value="GND")
    note = [(66.4, 35.7, 69.0, 36.7, "GND"), (69.3, 35.7, 70.6, 36.7, "via")]
    alone = (62.8, 41.1, 66.8, 42.6, "GND")
    assert schem_lint._name_of(gnd, note + [alone]) == alone
    assert schem_lint._name_of(gnd, note) == note[0]

def _tee(tmp_path, *more):
    """An upright wire with a level one ending on its middle, plus MORE."""
    path = tmp_path / "tee.kicad_sch"
    stroke = '(stroke (width 0) (type default))'
    forms = [f'(wire (pts (xy 50.8 40.64) (xy 50.8 60.96)) {stroke} (uuid "t1"))',
             f'(wire (pts (xy 50.8 50.8) (xy 63.5 50.8)) {stroke} (uuid "t2"))', *more]
    path.write_text('(kicad_sch (version 20250114) (generator "eeschema") (uuid "t0") (paper "A4")\n'
                    '(lib_symbols)\n' + "\n".join(forms)
                    + '\n(sheet_instances (path "/" (page "1"))))\n')
    sheet = sl.Sheet(path)
    return schem_lint.wire_touch(sheet, schem_lint._segs(sheet))


def test_wire_touch_counts_an_end_on_a_wire_with_no_dot(tmp_path):
    # pd-trigger's J1 GND wire ended on the middle of VBUS: no netlist check
    # saw it and wire_cross counts only wires that pass right through
    assert [t[0] for t in _tee(tmp_path)] == [(50.8, 50.8)]


def test_wire_touch_passes_a_real_tee(tmp_path):
    dot = '(junction (at 50.8 50.8) (diameter 0) (color 0 0 0 0) (uuid "t3"))'
    assert _tee(tmp_path, dot) == []


def _labelled(tmp_path, forms):
    path = tmp_path / "twin.kicad_sch"
    path.write_text('(kicad_sch (version 20250114) (generator "eeschema") (uuid "t0") (paper "A4")\n'
                    '(lib_symbols)\n' + "\n".join(forms)
                    + '\n(sheet_instances (path "/" (page "1"))))\n')
    return sl.Sheet(path)


def _wire(a, b, u):
    return (f'(wire (pts (xy {a[0]} {a[1]}) (xy {b[0]} {b[1]})) '
            f'(stroke (width 0) (type default)) (uuid "{u}"))')


def _label(name, at, u):
    return f'(label "{name}" (at {at[0]} {at[1]} 0) (effects (font (size 1.27 1.27))) (uuid "{u}"))'


def test_a_name_said_twice_on_one_node_is_a_twin_and_the_stubs_label_stays(tmp_path):
    # pd-trigger's site copy named the R14/R1 node VIND at its junction and
    # again on a stub 2.54 mm below: a reader takes them for two nets
    sheet = _labelled(tmp_path, [
        _wire((62.23, 78.74), (62.23, 81.28), "w1"), _wire((62.23, 78.74), (67.31, 78.74), "w2"),
        _label("VIND", (62.23, 81.28), "l1"), _label("VIND", (62.23, 78.74), "l2")])
    assert sl.label_twins(sheet) == [("VIND", (62.23, 78.74), None)]


def test_one_name_at_both_ends_of_a_long_wire_is_not_a_twin(tmp_path):
    sheet = _labelled(tmp_path, [
        _wire((25.4, 50.8), (101.6, 50.8), "w1"),
        _label("AREF", (25.4, 50.8), "l1"), _label("AREF", (101.6, 50.8), "l2")])
    assert sl.label_twins(sheet) == []


def test_two_stubs_named_alike_give_up_one_stub_with_its_label(tmp_path):
    sheet = _labelled(tmp_path, [
        _wire((50.8, 50.8), (50.8, 45.72), "w1"), _wire((50.8, 50.8), (55.88, 50.8), "w2"),
        _wire((55.88, 50.8), (60.96, 50.8), "w3"), _wire((55.88, 50.8), (55.88, 45.72), "w4"),
        _label("LED_A", (50.8, 45.72), "l1"), _label("LED_A", (55.88, 45.72), "l2")])
    (tw,) = sl.label_twins(sheet)
    assert tw[0] == "LED_A" and tw[2] is not None and tw[1] in [tuple(p) for p in tw[2]]


def test_drop_forms_takes_out_only_what_the_test_names():
    text = '(kicad_sch\n\t(wire (pts (xy 1 2) (xy 3 4)))\n\t(junction (at 1 2))\n)\n'
    out = sl._drop_forms(text, 1, len(text) - 2, lambda h, f: h == "junction")
    assert "junction" not in out and "(wire" in out


def test_every_count_is_in_the_total_and_has_its_limit(tmp_path, monkeypatch, capsys):
    """mark_stray and wire_cross were counted per sheet only: a sheet full
    of either passed every limit and the total didn't show it."""
    sch = tmp_path / "a.kicad_sch"
    counts = {}
    monkeypatch.setattr(sl, "_cli", lambda: "kicad-cli")
    monkeypatch.setattr(sl, "sheet_files", lambda top: [sch])
    monkeypatch.setattr(schem_lint, "pair_split", lambda files: [("Q1", "Q2")])
    monkeypatch.setattr(schem_lint, "measure", lambda f, cli: dict(counts))
    names = ["text_text", "text_touch", "text_wire", "text_part", "close_wires", "not_upright",
             "mark_wire", "mark_stray", "gap_wires", "wire_cross", "wire_touch", "label_twin",
             "pair_split", "detours", "off_page"]
    counts.update({k: 1 for k in names}, words=9)
    for k in names:
        flag = "--max-" + k.replace("_", "-")
        assert schem_lint.main(["--sch", str(sch), flag, "0"]) == 1, k
        assert json.loads(capsys.readouterr().out)["total"][k] == 1
        assert schem_lint.main(["--sch", str(sch), flag, "1"]) == 0, k
        capsys.readouterr()


@pytest.mark.skipif(sl.env.find_kicad_cli() is None or shutil.which("pdftotext") is None,
                    reason="no kicad-cli or pdftotext")
def test_the_total_holds_every_count_measure_gives(tmp_path):
    path, out = _fets(tmp_path), tmp_path / "lint.json"
    assert schem_lint.main(["--sch", str(path), "--out", str(out)]) == 0
    given = {k for k, v in schem_lint.measure(path, sl._cli()).items() if isinstance(v, int)}
    assert given == set(json.loads(out.read_text())["total"])


def test_detours_stop_at_branches_and_pins_and_ignore_crossings():
    a, b = (0, 0), (20, 0)
    loop = [[a, (0, 6)], [(20, 6), (0, 6)], [b, (20, 6)]]
    crossing = [[(10, 5), (10, 8)]]
    assert schem_lint.detours(loop + crossing, [a, b]) == [(a, b, 32, 20)]
    assert schem_lint.detours(loop, [a, b, (0, 6)]) == []
    assert schem_lint.detours(loop, [a]) == []
    assert schem_lint.detours(loop + [[b, (21, 0)], [b, (20, -2)]], [a]) == [(a, b, 32, 20)]
    assert schem_lint.detours([[a, (0, 4), (20, 4), b]], [a, b]) == []
    assert schem_lint.detours([[a, (0, 6), (50, 6), (50, 0)]], [a, (50, 0)]) == []


def test_power_name_beyond_search_radius_still_belongs_to_its_field():
    """J3's GND across VAUX was 6.4 mm away, outside the proximity search."""
    from types import SimpleNamespace as NS

    mark = NS(is_power=True, is_flag=False, value="GND", ref="#PWR9020",
              body_box=lambda: (158.75, 35.56, 161.29, 38.1), value_at=(153.6398, 36.375))
    sheet = NS(syms=[mark], sym_net={id(mark): object()}, seg_net=[object()])
    wire = [(156.21, 34.29, 156.21, 41.91)]
    other = (74.19, 34.79, 78.21, 36.22, "GND")
    far = (151.63, 35.61, 155.65, 37.03, "GND")
    assert schem_lint.mark_wire(sheet, [other, far], wire) == [("GND", "#PWR9020", wire[0])]
    mark.value_at = (160.02, 39.4254)
    assert not schem_lint.mark_wire(sheet, [other, (158, 38.7, 162, 40.1, "GND")], wire)


def test_part_move_gate_keeps_stray_power_names():
    from types import SimpleNamespace as NS

    lint = NS(measure=lambda path, cli: {"mark_stray": 1})
    assert sl._measure(lint, Path("drawing"), "cli") == {"mark_stray": 1}


def test_a_gap_of_just_the_limit_counts_nowhere_on_the_page():
    """core's amp_a kept every wire and moved down 1.27 mm: two bars 7.62 mm
    apart became a sixth gap, by the last digit of a float."""
    x = 269.24

    def count(top: float, gap: float) -> int:
        segs = [(x, top, x, top + 2.54), (x, top + 2.54 + gap, x, top + 5.08 + gap)]
        return len(schem_lint.gap_wires(SimpleNamespace(seg_net=[object(), object()], syms=[]), segs))

    tops = [round(1.27 * n, 2) for n in range(200)]
    assert {count(t, 7.62) for t in tops} == {0}
    assert {count(t, 6.35) for t in tops} == {1}

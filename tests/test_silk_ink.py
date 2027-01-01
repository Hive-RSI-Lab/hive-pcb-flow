"""The ink of a silk text (scripts/lib/silk_ink.py) against KiCad's own, and
check_silk's silk_cut_by_hole: a hole drilled through a letter. Each quiet twin
is the same board with one thing changed."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "scripts"), str(REPO / "scripts" / "lib"),
                str(REPO / "tests" / "golden" / "mutations")]

import check_silk as cs  # noqa: E402
import mutlib  # noqa: E402
import silk_ink  # noqa: E402
import silk_place  # noqa: E402
import via_through_minus as vtm  # noqa: E402

# strokes of PCB_TEXT.GetEffectiveTextShape() at the origin, 1.0 x 1.2 mm
KICAD = json.loads((REPO / "tests" / "fixtures" / "silk_ink.json").read_text("utf-8"))


def _silk(text, **kw):
    kw = {"height": 1.0, "thickness": 0.15, "pos": (0, 0), "size": (1, 1), **kw}
    return cs.Silk("F", "text", Point(0, 0).buffer(3), text=text, **kw)


@pytest.mark.parametrize("t", KICAD["texts"], ids=lambda t: "{text}{h}{v}{angle}".format(**t))
def test_the_ink_is_where_kicad_draws_it(t):
    ours = silk_ink.letters(_silk(
        t["text"], height=1.2, size=(1.0, 1.2), angle=t["angle"],
        just=(-t["h"] if t["mirror"] else t["h"], t["v"]),
        mirror=t["mirror"], italic=t["italic"]))
    mine = unary_union([g for _c, g in ours])
    kicad = unary_union([LineString([q[:2], q[2:]]).buffer(0.075) for q in t["strokes"]])
    assert mine.symmetric_difference(kicad).area < 0.02 * kicad.area


@pytest.mark.parametrize("kw", [{"text": "-12V", "face": "Arial"}, {"text": "V_{IN}"},
                                {"text": "${REVISION}"}])
def test_a_text_this_cannot_draw_is_not_judged(kw):
    assert silk_ink.letters(_silk(**kw)) is None


@pytest.fixture
def cut(tmp_path):
    """cut(edit...) -> the silk_cut_by_hole findings of the seeded board after
    each (old, new) replacement."""
    def go(*edits, base=None):
        text = base or vtm.surgery(mutlib.load_golden("blinky2"))[0]
        for old, new in edits:
            text = mutlib.replace_once(text, old, new, "test edit")
        pcb = tmp_path / "b.kicad_pcb"
        pcb.write_text(text, encoding="utf-8")
        report, _code = cs.run(["--pcb", str(pcb)])
        return [v for v in report["violations"] if v["kind"] == "silk_cut_by_hole"]
    return go


AT = "(at 118.4 116.45 0)"
VIA = "(at 117.5 116.5)\n\t\t(size 0.6)\n\t\t(drill 0.3)\n"


def test_a_via_through_the_minus_is_told(cut):
    v, = cut()
    assert v["severity"] == "warning" and v["pos"] == [117.5, 116.5]
    assert [g["letter"] for g in v["letters"]] == ["-"]
    assert 'the "-" loses' in v["msg"] and "GND via at (117.50, 116.50)" in v["msg"]


def test_the_untouched_board_is_quiet(cut):
    assert not cut(base=mutlib.load_golden("blinky2"))


@pytest.mark.parametrize("edit", [
    pytest.param((AT, "(at 118.4 117.4 0)"), id="label beside the via"),
    pytest.param(('"-5V"', '"15V"'), id="through a 1, which still reads"),
    pytest.param((VIA, VIA + "\t\t(filling yes)\n"), id="filled via"),
    pytest.param((VIA, VIA + "\t\t(capping yes)\n"), id="capped via"),
    pytest.param((VIA, VIA.replace("0.3", "0.1")), id="laser-drilled hole"),
])
def test_quiet_twins(cut, edit):
    assert not cut(edit)


def test_a_blind_via_cuts_only_the_side_it_opens_on(cut):
    via = "\t(via\n\t\t" + VIA + '\t\t(layers "F.Cu" "B.Cu")'
    layers = '(2 "B.Cu" signal)', '(4 "In1.Cu" signal)\n\t\t(2 "B.Cu" signal)'
    for side, hits in (("F", 1), ("B", 0)):
        blind = via.replace("(via", "(via blind").replace(
            '"F.Cu" "B.Cu"', '"F.Cu" "In1.Cu"' if side == "F" else '"In1.Cu" "B.Cu"')
        assert len(cut(layers, (via, blind))) == hits


def test_an_unplated_hole_cuts_too(cut):
    via = "\t(via\n\t\t" + VIA
    hole = (f'\t(footprint "t:peg"\n\t\t(layer "F.Cu")\n\t\t(at 117.5 116.5)\n'
            f'{mutlib.footprint_fields("aaaa0011-dead-beef-0066")}'
            '\t\t(pad "" np_thru_hole circle (at 0 0) (size 0.5 0.5) (drill 0.5)'
            ' (layers "*.Cu" "*.Mask"))\n\t)\n')
    v, = cut((via, hole + via.replace("117.5 116.5", "117.5 118.5")))
    assert "0.5 mm unplated hole" in v["msg"]


def test_a_part_label_upside_down_is_drawn_upright():
    """KiCad turns a part's own text the right way up, unless it is unlocked;
    a board text stays as it is turned."""
    font = "(effects (font (size 1 1) (thickness 0.15)))"
    def minus(board_text, extra=""):
        item = f'({"gr" if board_text else "fp"}_text {"" if board_text else "user"} "-5V" ' \
               f'(at 0 0 180) {extra} (layer "F.SilkS") {font})'
        root = cs.sexpdata.loads(
            f"(kicad_pcb {item})" if board_text else
            f'(kicad_pcb (footprint "t:x" (layer "F.Cu") (at 0 0) {item}))')
        s, = cs.parse_silk(root)
        return silk_ink.letters(s)[0][1].centroid.x
    assert minus(False) < -0.8 < 0.8 < minus(True)
    assert minus(False, "(unlocked yes)") > 0.8


def test_silk_place_refuses_a_spot_over_a_via():
    info = {"size": 1.0, "thickness": 0.15, "layer": "F.SilkS"}
    pads = ([], silk_place.STRtree([]))
    hole = {"shape": Point(-0.6, 0).buffer(0.15)}
    def verdict(*holes):
        return silk_place.rule_verdict("-1", info, 0, 0, 0, pads, {}, {}, list(holes))[0]
    assert verdict() is None
    assert "silk_cut_by_hole" in verdict(hole)

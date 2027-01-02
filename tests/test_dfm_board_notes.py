"""dfm_check's board_notes family (scripts/lib/board_notes.py): notes drawn on
the board that give another stack, hole distance, line width or revision than
the board's own file."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in ("scripts", "scripts/lib", "tests/golden/mutations"):
    sys.path.insert(0, str(ROOT / p))

import board_notes as bn  # noqa: E402
import dfm_check  # noqa: E402
import mutlib  # noqa: E402
import note_other_hole_distance  # noqa: E402
import note_other_line_width  # noqa: E402
import note_other_thickness  # noqa: E402
import old_revision_printed  # noqa: E402
from geom import load_board  # noqa: E402

GOLDEN = ROOT / "tests" / "golden" / "blinky2" / "blinky2.kicad_pcb"
STACK = '''\t(setup
\t\t(stackup
\t\t\t(layer "F.Cu" (type "copper") (thickness 0.035))
\t\t\t(layer "dielectric 1" (type "core") (thickness 1.53) (material "FR4") (epsilon_r 4.5))
\t\t\t(layer "B.Cu" (type "copper") (thickness 0.035))
\t\t\t(copper_finish "ENIG")
\t\t)
'''


# ------------------------------------------------------------------ stack

@pytest.fixture(scope="module")
def have(tmp_path_factory):
    """What brief_fab reads from a 1.6 mm, 1 oz, ENIG board of two layers."""
    pcb = tmp_path_factory.mktemp("stack") / "b.kicad_pcb"
    pcb.write_text(mutlib.replace_once(
        GOLDEN.read_text(encoding="utf-8"), "\t(setup\n", STACK, "the stack"),
        encoding="utf-8")
    return bn.brief_fab.on_board(pcb)


@pytest.mark.parametrize("note, words", [
    ("FR4, 1.0 mm THICK, 2 OZ COPPER BOTH SIDES, HASL",
     ["1 mm thick", "2 oz", "HASL"]),
    ("Board Thickness is 0.8mm\nENIG Finish", ["0.8 mm thick"]),
    ("4 layers, FR4, 1.6 mm", ["4 layers"]),
    ("FR4, 1.6 mm THICK, 1 OZ COPPER BOTH SIDES, ENIG", []),
    ("2-layer, 1.6 mm, 35 um copper", []),
    # not about the whole board, or not understood
    ("core 1.0 mm", []),
    ("Flex copper 0.5 oz on L2", []),
    ("min. 1.0 mm thick", []),
    ("KEEP 1.0 mm CLEAR", []),
    ("1.0 mm", []),
])
def test_stack_notes(have, note, words):
    gaps = bn.stack_gaps(note, have, [1.6, 1.6], 2)
    assert len(gaps) == len(words), gaps
    for g, w in zip(gaps, words, strict=True):
        assert w in g


def test_a_board_without_a_stack_is_held_to_its_thickness_only():
    assert bn.stack_gaps("1.6 mm THICK, ENIG", None, [1.6], 2) == []
    assert len(bn.stack_gaps("1.0 mm THICK, ENIG", None, [1.6], 2)) == 1


# ------------------------------------------------------------------ holes

M3 = [(4, 4, 3.2, "H1"), (96, 4, 3.2, "H2"), (4, 26, 3.2, "H3"), (96, 26, 3.2, "H4")]


@pytest.mark.parametrize("note, n", [
    ("4 x M3 HOLES, 94.0 x 22.0 mm BETWEEN CENTRES", 1),
    ("4 x M3 HOLES, 92.0 x 24.0 mm BETWEEN CENTRES", 1),
    ("mounting holes 90 mm apart", 1),
    ("4 x 2.7 mm mounting holes", 1),
    ("4 x M3 CLEARANCE HOLES 3.2, 92.0 x 22.0 mm BETWEEN CENTRES", 0),
    ("4 x M3 HOLES, 22 x 92 mm C/C", 0),
    ("hole pattern 92.05 x 22 mm", 0),
    ("mounting holes 92 mm apart", 0),
    ("4 x 3.2 mm mounting holes", 0),
    ("holes 4 x 3.2", 0),
    ("holes at least 5 mm apart", 0),
    ("board 100 x 30 mm", 0),
    ("M3 SCREWS, 6 mm LONG", 0),
    # a figure of something else: the copper in the holes, their number, an angle
    ("COPPER IN PLATED HOLES 10 um, VIAS TOO", 0),
    ("PLATED HOLES: 10 \u00b5m COPPER", 0),
    ("SCREW HOLES 4 PLACES", 0),
    ("COUNTERSUNK HOLES 10 deg", 0),
    # and still the size of a hole
    ("MOUNTING HOLES 4.5", 1),
    ("MOUNTING HOLES 4.5 PLATED", 1),
    ("MOUNTING HOLES 4.5mm, COPPER 25 um", 1),
    ("MOUNTING HOLES 3.2, COPPER 10 um", 0),
])
def test_hole_notes(note, n):
    gaps, _, unread = bn.hole_gaps(note, M3)
    assert len(gaps) == n, gaps
    assert not unread


def test_a_hole_note_names_the_holes():
    (gap,), refs, _ = bn.hole_gaps("4 HOLES, 94 x 22 mm BETWEEN CENTRES", M3)
    assert "94 x 22 mm" in gap and "92.00 x 22.00 mm" in gap
    assert refs == ["H1", "H2", "H3", "H4"]


def test_a_turned_hole_pattern_is_measured_along_its_own_sides():
    turned = [(x * 0.8 - y * 0.6, x * 0.6 + y * 0.8, d, r) for x, y, d, r in M3]
    assert bn.hole_gaps("holes 92 x 22 mm apart", turned)[0] == []
    assert len(bn.hole_gaps("holes 94 x 22 mm apart", turned)[0]) == 1


def test_a_hole_note_on_a_board_without_holes_is_not_judged():
    assert bn.hole_gaps("holes 92 x 22 mm apart", []) == ([], [], True)


# ------------------------------------------------------------------ lines

@pytest.fixture(scope="module")
def blinky():
    return load_board(GOLDEN)


@pytest.mark.parametrize("note, words", [
    ("OSC_IN AND OSC_OUT: 0.15 mm LINES", ["0.25 mm on /OSC_IN"]),
    ("OSC_IN AND OSC_OUT: 0.25 mm LINES, 60 OHM +-5%", []),
    ("OSC_IN TRACK: 20 OHM", ["20 ohm"]),
    ("OSC_IN: 20 OHM", []),             # may be a resistor
    ("0.33 mm TRACKS, 30 OHM", ["no track of that width", "30 ohm"]),
    ("10 mil traces", []),
    ("all traces min 0.33 mm", []),
    # a label at a socket, a length, a pair
    ("50 OHM", []),
    ("S2 LINE 50mm FR4", []),
    ("0.25 mm LINES, 20 OHM diff pair", []),
])
def test_line_notes(blinky, note, words):
    gaps, _, _ = bn.line_gaps(note, blinky)
    assert len(gaps) == len(words), gaps
    for g, w in zip(gaps, words, strict=True):
        assert w in g


def test_ohms_for_nothing_named_are_reported_as_not_judged(blinky):
    assert bn.line_gaps("50 ohm line: see the drawing", blinky) == ([], [], True)


# --------------------------------------------------------------- revision

def _prints(*texts, layer="B.SilkS"):
    return [(t, (i, 0.0), layer) for i, t in enumerate(texts)]


@pytest.mark.parametrize("texts, title, wrong", [
    (["SYNTH POWER SUPPLY REV 3"], "4", ["3"]),
    (["SYNTH POWER SUPPLY REV 4"], "4", []),
    (["JIG REV B"], "A", ["B"]),
    (["v0.4.1"], "0.4.2", ["0.4.1"]),
    (["V1.0"], "1", []),
    (["Rev. 2"], "v2", []),
    # a letter and a figure, a date, a tag, nothing to compare with
    (["PCB-0019 REV A"], "1", []),
    (["v0.2"], "feb-2025", []),
    (["REV 3"], "", []),
    (["REV ${REVISION}"], "4", []),
    (["REVERSE POLARITY", "REVIEW 2", "12V", "R12"], "4", []),
    # another print is right, and this one is about something else
    (["TEST JIG REV A", "REV B DRIVE SITS HERE"], "A", []),
    (["PSU REV 4", "PSU REV 3"], "4", ["3"]),
])
def test_printed_revisions(texts, title, wrong):
    assert [g[0] for g in bn.revision_gaps(_prints(*texts), title)] == wrong


def test_a_revision_on_a_drawing_layer_is_not_printed():
    assert bn.revision_gaps(_prints("REV 3", layer="Cmts.User"), "4") == []


def _rev_board(tmp_path, name, *prints, sch=None):
    text = GOLDEN.read_text(encoding="utf-8")
    for i, t in enumerate(prints):
        text = mutlib.append_items(text, mutlib.silk_text_sexpr(
            t, (110 + 5 * i, 105), f"a9e7a000-0000-4000-8000-00000000076{i}"), t)
    pcb = tmp_path / f"{name}.kicad_pcb"
    pcb.write_text(text, encoding="utf-8")
    if sch:
        pcb.with_suffix(".kicad_sch").write_text(
            f'(kicad_sch\n\t(title_block\n\t\t(rev "{sch}")\n\t)\n)\n', encoding="utf-8")
    return [(v["printed"], v["expected"], len(v["places"]))
            for v in bn.check(load_board(pcb), pcb)[0]]


def test_the_schematics_title_block_counts_when_the_boards_has_no_revision(tmp_path):
    assert _rev_board(tmp_path, "psu", "psu REV 3", sch="4") == [("3", "4", 1)]


def test_the_letter_of_the_part_number_counts(tmp_path):
    assert _rev_board(tmp_path, "PCB-0008-B_buck", "buck REV A", sch="A") == [
        ("A", "B", 1)]
    assert _rev_board(tmp_path, "PCB-0009-A_buck", "buck REV A", sch="1") == []


def test_one_finding_for_every_print_of_one_wrong_revision(tmp_path):
    assert _rev_board(tmp_path, "kit", "kit REV A", "probe REV A", sch="B") == [
        ("A", "B", 2)]


# ------------------------------------------------------------------ texts

def test_texts_of_reads_kicad_5_and_10_and_stays_quick(tmp_path):
    pcb = tmp_path / "t.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb\n  (gr_text PLAIN (at 1 2) (layer F.SilkS))\n'
        '  (gr_text "TWO\\nLINES" (at 3 4 90) (layer B.SilkS))\n'
        '\t(gr_text_box "BOX \\"Q\\""\n\t\t(start 5 6)\n\t\t(end 9 9)\n'
        '\t\t(margins 1 1 1 1)\n\t\t(layer "Dwgs.User")\n\t)\n'
        + '  (segment (start 1 1) (end 2 2) (width 0.2) (layer F.Cu) (net 1))\n'
        * 50_000 + ")\n", encoding="utf-8")
    assert bn.texts_of(pcb) == [
        ("PLAIN", (1.0, 2.0), "F.SilkS"), ("TWO\nLINES", (3.0, 4.0), "B.SilkS"),
        ('BOX "Q"', (5.0, 6.0), "Dwgs.User")]


# --------------------------------------------- whole boards, through run()

CASES = {
    "thickness": (note_other_thickness, {}, "note_stack_differs"),
    "thickness-right": (note_other_thickness, {"mm": "1.6"}, None),
    "holes": (note_other_hole_distance, {}, "note_holes_differ"),
    "holes-right": (note_other_hole_distance, {"mm": "30.0"}, None),
    "lines": (note_other_line_width, {}, "note_lines_differ"),
    "lines-right": (note_other_line_width,
                    {"asks": "0.25 mm LINES, 60 OHM +-10%"}, None),
    "revision": (old_revision_printed, {}, "printed_revision_differs"),
    "revision-right": (old_revision_printed, {"rev": "4"}, None),
}


@pytest.mark.parametrize("script, how, kind", CASES.values(), ids=CASES)
def test_dfm_check_finds_it_on_a_board(tmp_path, script, how, kind):
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text(script.surgery(mutlib.load_golden("blinky2"), **how)[0],
                   encoding="utf-8")
    drop = tuple(f for f in dfm_check.DFM_FAMILIES if f != "board_notes")
    found = [(v["kind"], v["severity"])
             for v in dfm_check.run(pcb, skip=drop)["violations"]
             if v["kind"] in bn.KINDS]
    assert found == ([(kind, "warning")] if kind else [])

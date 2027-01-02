"""The words that tell a board's builder what to do (check_silk, builder_words).
Seeded from three planted faults on the synth power board's sixth list: no CUT by a
closed solder link, BOT in the front copper with TOP in the back, and a call for a
silicone coat on a board with a resettable fuse. Each rule has the print that is
right, or can't be judged, next to the one that is wrong."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import sexpdata

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import builder_words as bw  # noqa: E402
import check_silk as cs  # noqa: E402
import geom  # noqa: E402
import silk_labels  # noqa: E402

LINK = "Jumper:SolderJumper-2_P1.3mm_Bridged_RoundedPad1.0x1.5mm"
OPEN = "Jumper:SolderJumper-2_P1.3mm_Open_RoundedPad1.0x1.5mm"
FUSE = "Fuse:Fuse_1812_4532Metric"
JACK = "Connector_BarrelJack:BarrelJack_Horizontal"


def words(text, x=10.0, y=10.0, layer="F.SilkS"):
    return f'(gr_text "{text}" (at {x} {y} 0) (layer "{layer}") (effects (font (size 1 1) (thickness 0.15))))'


def part(ref, fpid, x=10.0, y=10.0, value="", nets=("A", "B"), more="", inside=""):
    pads = "".join(f'(pad "{i + 1}" smd rect (at {1.3 * i - 0.65} 0) (size 1 1.5) (layers "F.Cu" "F.Mask") (net "{n}"))'
                   for i, n in enumerate(nets))
    return (f'(footprint "{fpid}" (layer "F.Cu") (at {x} {y}) {more} '
            f'(property "Reference" "{ref}" (at 0 -2 0) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15)))) '
            f'(property "Value" "{value}" (at 0 2 0) (layer "F.Fab")) {inside} {pads})')


def found(tmp_path, *items, layers=2, rows=None):
    inner = "".join(f'({2 * i + 2} "In{i}.Cu" signal)' for i in range(1, layers - 1))
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text('(kicad_pcb (version 20240108) (generator "pcbnew") (general (thickness 1.6)) '
                   f'(layers (0 "F.Cu" signal) {inner} (2 "B.Cu" signal) (5 "F.SilkS" user) (7 "B.SilkS" user)) '
                   '(gr_rect (start 0 0) (end 60 60) (layer "Edge.Cuts") (stroke (width 0.1) (type solid))) '
                   + " ".join(items) + ")")
    root = sexpdata.loads(pcb.read_text())
    b = silk_labels.Board(cs, geom.load_board(pcb), root, cs.parse_silk(root), {}, rows or {})
    return [(v["kind"], v["severity"]) for v in bw.findings(b)[0]]


# ------------------------------------------------------------ closed links

BARE = [("link_words_missing", "warning")]


def test_a_closed_link_without_words(tmp_path):
    assert found(tmp_path, part("JP1", LINK)) == BARE


@pytest.mark.parametrize("text", ["CUT", "CUT FOR 3V3", "3V3 EN", "5V", "BYPASS"])
def test_words_by_the_link_are_enough(tmp_path, text):
    assert found(tmp_path, part("JP1", LINK), words(text, 10, 12.5)) == []


@pytest.mark.parametrize("text,at,layer", [
    ("CUT", (40, 40), "F.SilkS"), ("CUT", (10, 12.5), "B.SilkS"), ("1", (10, 12.5), "F.SilkS"),
    ("-", (10, 12.5), "F.SilkS")])
def test_words_far_away_or_on_the_other_side_are_not(tmp_path, text, at, layer):
    assert found(tmp_path, part("JP1", LINK), words(text, *at, layer)) == BARE


def test_words_of_the_part_next_to_it_are_not(tmp_path):
    j = part("J4", JACK, 10, 16)
    assert found(tmp_path, part("JP1", LINK), j, words("MIDI", 10, 13.8)) == BARE
    assert found(tmp_path, part("JP1", LINK), j, words("CUT", 10, 13.8)) == []


def test_a_text_elsewhere_that_names_it(tmp_path):
    assert found(tmp_path, part("JP1", LINK), words("CUT JP1 FOR 3V3", 40, 40)) == []
    assert found(tmp_path, part("JP1", LINK), words("CUT JP12 FOR 3V3", 40, 40)) == BARE


def test_links_that_need_no_words(tmp_path):
    assert found(tmp_path, part("JP1", OPEN)) == []
    assert found(tmp_path, part("JP1", LINK, nets=("A", "A"))) == []
    assert found(tmp_path, part("NT1", "NetTie:NetTie-2_SMD_Pad0.5mm")) == []


def test_a_link_of_three_pads_joins_only_the_bridged_ones(tmp_path):
    three = "Jumper:SolderJumper-3_P1.3mm_Bridged12_RoundedPad1.0x1.5mm"
    assert found(tmp_path, part("JP1", three, nets=("A", "B", "C"))) == BARE
    assert found(tmp_path, part("JP1", three, nets=("A", "A", "C"))) == []


def test_a_link_known_by_its_tied_pads(tmp_path):
    tied = '(net_tie_pad_groups "1, 2")'
    assert found(tmp_path, part("JP1", "x:SolderJumper-2", more=tied)) == BARE
    assert found(tmp_path, part("R1", "x:R_Shunt", more=tied)) == []


# ------------------------------------------------------------ which side is which

WRONG = ("side_word_wrong", "error")


@pytest.mark.parametrize("front,back", [
    ("TOP", "BOT"), ("FRONT", "BACK"), ("Top Layer", "Bottom Layer"), ("F.Cu", "B.Cu"),
    ("COMPONENT SIDE", "SOLDER SIDE"), ("L1", "L2")])
def test_side_words_in_copper(tmp_path, front, back):
    assert found(tmp_path, words(front, layer="F.Cu"), words(back, layer="B.Cu")) == []
    assert found(tmp_path, words(back, layer="F.Cu"), words(front, layer="B.Cu")) == [WRONG, WRONG]


def test_one_side_word_is_enough_in_copper(tmp_path):
    assert found(tmp_path, words("BOT", layer="F.Cu")) == [WRONG]
    assert found(tmp_path, words("TOP", layer="F.Cu")) == []


def test_a_side_word_inside_a_part(tmp_path):
    mark = '(fp_text user "BOT" (at 0 5 0) (layer "F.Cu") (effects (font (size 1 1) (thickness 0.15))))'
    assert found(tmp_path, part("R1", "x:R", inside=mark)) == [WRONG]


@pytest.mark.parametrize("text", ["TOP SECRET", "BACKUP", "ROBOT", "BOT 2", "STOP", "LAPTOP"])
def test_words_that_only_hold_a_side_word(tmp_path, text):
    assert found(tmp_path, words(text, layer="F.Cu"), words(text, layer="B.Cu")) == []


def test_layer_numbers(tmp_path):
    names = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
    right = [words(f"L{i + 1}", layer=n) for i, n in enumerate(names)]
    assert found(tmp_path, *right, layers=4) == []
    turned = [words(f"L{i}", layer=n) for i, n in zip((1, 3, 2, 4), names, strict=True)]
    assert found(tmp_path, *turned, layers=4) == [WRONG, WRONG]
    assert found(tmp_path, words("L2", layer="F.Cu"), layers=4) == []      # a coil's name as well


def test_side_words_on_the_silk(tmp_path):
    back, front = words("BOTTOM"), words("TOP", layer="B.SilkS")
    assert found(tmp_path, back, front) == [WRONG, WRONG]
    assert found(tmp_path, back) == [] and found(tmp_path, front) == []


# ------------------------------------------------------------ a coat

COAT = "SPRAY BOTH SIDES WITH SILICONE COAT"
OVER = [("coat_over_part", "error")]
SOFT = [("coat_over_part", "warning")]


@pytest.mark.parametrize("more", [
    {"value": "PTC 1.5A"}, {"value": "Polyfuse"}, {"more": '(descr "Resettable fuse, 1812")'},
    {"fpid": "x:Fuse_PPTC_1812"}])
def test_a_coat_on_a_resettable_fuse(tmp_path, more):
    p = part("F1", **{"fpid": FUSE, **more})
    for text in (COAT, "CONFORMAL COAT", "POT WITH RESIN", "APPLY LACQUER"):
        assert found(tmp_path, p, words(text, 30, 30)) == OVER
    assert found(tmp_path, p, words("CONFORMAL COAT: ACRYLIC", 30, 30)) == SOFT
    assert found(tmp_path, p, words("SPRAY COAT, MASK F1", 30, 30)) == []
    assert found(tmp_path, p) == []


def test_the_fuse_known_by_its_part_data(tmp_path):
    rows = {"F1": {"description": "PTC RESET FUSE 33V 1.5A"}}
    assert found(tmp_path, part("F1", FUSE), words(COAT, 30, 30), rows=rows) == OVER
    assert found(tmp_path, part("F1", FUSE, value="2A"), words(COAT, 30, 30)) == []


def test_a_coat_over_an_open_sensor(tmp_path):
    assert found(tmp_path, part("U3", "x:DFN-8", value="SHT31"), words("CONFORMAL COAT", 30, 30)) == OVER
    assert found(tmp_path, part("U3", "x:DFN-8", value="LM358"), words("CONFORMAL COAT", 30, 30)) == []


def test_a_coat_over_contacts(tmp_path):
    j = part("J1", JACK)
    assert found(tmp_path, j, words("SPRAY BOTH SIDES", 30, 30)) == SOFT
    assert found(tmp_path, j, words("CONFORMAL COAT", 30, 30)) == []       # where, it doesn't say
    assert found(tmp_path, j, words("COAT ALL EXCEPT J1", 30, 30)) == []


@pytest.mark.parametrize("text", ["NO CONFORMAL COAT", "DO NOT SPRAY", "POT", "POT 1", "RAINCOAT", "COAT", "KEEP CLEAR OF COATING"])
def test_words_that_ask_for_no_coat(tmp_path, text):
    assert found(tmp_path, part("F1", FUSE, value="PTC"), words(text, 30, 30)) == []

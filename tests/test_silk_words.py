"""check_silk's words at the bench (#1599, scripts/lib/silk_labels.py): is each
thing a hand needs printed, and where it can be seen? Each rule's planted fault
is a mutant (tests/golden/manifest.d/check_silk.yaml); here each has the quiet
twin beside it, made on the same golden boards by adding ink."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
MUT = REPO / "tests" / "golden" / "mutations"
sys.path[:0] = [str(REPO / "scripts"), str(REPO / "scripts" / "lib"), str(MUT)]

import check_silk as cs  # noqa: E402
import led_polarity_nowhere  # noqa: E402
import mutlib  # noqa: E402
import pin1_dot_under_header  # noqa: E402
import pin1_mark_under_capacitor  # noqa: E402
import silk_labels as sl  # noqa: E402


def _ink(*texts):
    """Silk texts, each (words, (x, y)) or (words, (x, y), layer)."""
    out = ""
    for i, (words, at, *layer) in enumerate(texts):
        t = mutlib.silk_text_sexpr(words, at, f"aaaa0010-dead-beef-1599-{i:012d}")
        out += t.replace("F.SilkS", layer[0]) if layer else t
    return out


@pytest.fixture
def look(tmp_path):
    """look(board, ink=, kind=, cons=, parts=, edit=) -> that kind's findings."""
    def go(board, *ink, kind, cons=None, parts=None, edit=None):
        text = mutlib.load_golden(board)
        if edit:
            text = edit(text)
        if ink:
            text = mutlib.append_items(text, _ink(*ink), "ink")
        pcb = tmp_path / f"{board}.kicad_pcb"
        pcb.write_text(text, encoding="utf-8")
        argv = ["--pcb", str(pcb)]
        if cons is not None:
            (tmp_path / "constraints.json").write_text(json.dumps(cons))
            argv += ["--constraints", str(tmp_path / "constraints.json")]
        if parts is not None:
            (tmp_path / "parts.json").write_text(json.dumps(parts))
            argv += ["--parts", str(tmp_path)]
        report, _code = cs.run(argv)
        return [v for v in report["violations"] if v["kind"] == kind]
    return go


# ------------------------------------------------------------ pin names

# J2 on blinky2: pads at y 110.5, pin 1 at x 146.5 to pin 4 at 138.88; the
# header's body is y 109.23 to 111.77
J2_X = (146.5, 143.96, 141.42, 138.88)


def _j2(found):
    return [v for v in found if v["ref"] == "J2"]


def test_a_debug_header_with_no_names_is_flagged_with_each_pin(look):
    v, = _j2(look("blinky2", kind="pin_labels_missing"))
    assert v["severity"] == "warning" and v["form"] == "pins"
    assert v["pins"] == ["1", "2", "3", "4"]


@pytest.mark.parametrize("words", [("1", "2", "3", "4"), ("3V3", "DIO", "CLK", "GND")])
def test_names_or_pole_numbers_beside_the_pins_are_enough(look, words):
    ink = [(w, (x, 113.2)) for w, x in zip(words, J2_X)]
    assert not _j2(look("blinky2", *ink, kind="pin_labels_missing"))


def test_names_under_the_header_are_not_there_once_it_is_fitted(look):
    ink = [(w, (x, 110.5)) for w, x in zip(("3V3", "DIO", "CLK", "GND"), J2_X)]
    v, = _j2(look("blinky2", *ink, kind="pin_labels_missing"))
    assert v["form"] == "hidden" and "under the part's body" in v["msg"]


def test_one_name_short_names_the_pin_left(look):
    ink = [(w, (x, 113.2)) for w, x in zip(("3V3", "DIO", "CLK"), J2_X)]
    v, = _j2(look("blinky2", *ink, kind="pin_labels_missing"))
    assert v["pins"] == ["4"] and v["nets"] == ["GND"]


@pytest.mark.parametrize("words,layer,found", [
    ("+5V 1A   +3V3 0.5A", "B.SilkS", 1), ("+5V 1A   +3V3 0.5A", "F.SilkS", 1),
    ("+5V 1A", "B.SilkS", 0), ("5V IN", "F.SilkS", 0),
    ("+5V 1A   +24V 1A", "B.SilkS", 0)],
    ids=["back", "front", "its-own-supply", "a-title", "24-v-not-on-the-board"])
def test_a_line_of_ratings_does_not_name_a_pin(look, words, layer, found):
    """J1 carries +5V and GND, and the board has a +3V3 too: a line with both
    supplies is about the board."""
    got = look("blinky2", ("GND", (106.0, 107.0)), (words, (103.0, 107.6), layer),
               kind="pin_labels_missing")
    assert [v["pins"] for v in got if v["ref"] == "J1"] == [["1"]] * found


def _j1_pin_2_on(net):
    def edit(text):
        start, end = mutlib.footprint_block(text, "J1")
        block = text[start:end]
        assert '"GND"' in block
        return text[:start] + block.replace('"GND"', f'"{net}"') + text[end:]
    return edit


@pytest.mark.parametrize("net,found", [("+3V3", 1), ("+5V", 0), ("SPARE", 0)])
def test_two_supplies_with_no_ground_need_their_names(look, net, found):
    got = look("blinky2", kind="pin_labels_missing", edit=_j1_pin_2_on(net))
    assert [v["pins"] for v in got if v["ref"] == "J1"] == [["1", "2"]] * found


@pytest.mark.parametrize("token,net,named", [
    ("+", "+12V", True), ("-", "GND", True), ("TX", "/MCU_TX", True),
    ("GND", "+12V", False), ("+", "GND", False), ("RX", "/MCU_TX", False),
    ("12V", "+12V", True), ("BR1", "/BR2_EP", False)])
def test_a_word_names_a_pin_by_its_net_or_its_place_in_the_supply(token, net, named):
    assert sl.names_pin(cs, token, net) is named


# ------------------------------------------------------------ pin 1

def _dot_only(text):
    return pin1_dot_under_header.surgery(text)[0]


def test_a_dot_under_the_header_shows_nobody_pin_1(look):
    v, = look("blinky2", kind="pin1_cue_hidden", edit=_dot_only)
    assert v["ref"] == "J2" and v["severity"] == "warning"


def test_a_1_outside_the_outline_as_well_is_enough(look):
    assert not look("blinky2", ("1", (148.6, 110.5)), kind="pin1_cue_hidden",
                    edit=_dot_only)


def test_the_corner_bracket_kicad_draws_at_pin_1_is_enough(look):
    def dot(text):
        s, e = mutlib.footprint_block(text, "J2")
        return (text[:s] + text[s:e].replace(
            "(fp_line", pin1_dot_under_header.DOT + "(fp_line", 1) + text[e:])
    assert not look("blinky2", kind="pin1_cue_hidden", edit=dot)


def _c6_at(x, y, change=None):
    """C6 (0805, pads along x) at a place; U2's triangle is x 108.17 to 108.77,
    y 102.3 to 102.75."""
    def edit(text):
        text = pin1_mark_under_capacitor.surgery(text, (x, y))[0]
        return change(text) if change else text
    return edit


def test_a_capacitor_on_the_mark_hides_it(look):
    v, = look("blinky2", kind="pin1_cue_hidden", edit=_c6_at(108.47, 102.0))
    assert v["refs"] == ["C6", "U2"] and v["ref"] == "U2"
    assert v["over"] == ["C6"] and v["severity"] == "warning"
    assert "C6" in v["msg"] and v["hidden_pct"] > 25


@pytest.mark.parametrize("y,found", [(102.0, 1), (101.9, 1), (101.5, 0)])
def test_a_mark_that_mostly_shows_is_enough(look, y, found):
    """At 101.5 C6's pads stop just short of the triangle."""
    assert len(look("blinky2", kind="pin1_cue_hidden",
                    edit=_c6_at(108.47, y))) == found


def _dnp(text):
    s, e = mutlib.footprint_block(text, "C6")
    return text[:s] + text[s:e].replace("(attr smd", "(attr smd dnp", 1) + text[e:]


def _back(text):
    s, e = mutlib.footprint_block(text, "C6")
    return text[:s] + text[s:e].replace('"F.', '"B.') + text[e:]


@pytest.mark.parametrize("change", [_dnp, _back], ids=["not-fitted", "other-side"])
def test_a_part_that_is_not_there_hides_nothing(look, change):
    assert not look("blinky2", kind="pin1_cue_hidden",
                    edit=_c6_at(108.47, 102.0, change))


def test_a_1_in_the_open_makes_up_for_the_hidden_mark(look):
    """The 1 stands clear of J1, whose body ends at x 106.6."""
    assert not look("blinky2", ("1", (107.3, 103.7)), kind="pin1_cue_hidden",
                    edit=_c6_at(108.47, 102.0))


# ------------------------------------------------------------ polarity

@pytest.mark.parametrize("word,x,wrong", [
    ("K", 129.3, True), ("K", 133.7, False), ("A", 129.3, False),
    ("+", 129.3, False), ("+", 133.7, True)])
def test_a_letter_beside_an_led_pad(look, word, x, wrong):
    """D1's pad 2, the anode, is at x 130.56 and pad 1 at 132.44."""
    got = look("blinky2", (word, (x, 129.5)), kind="silk_polarity_wrong")
    assert bool([v for v in got if v.get("mark") == "text"]) is wrong


@pytest.mark.parametrize("x,clash", [(1.95, True), (-1.95, False)])
def test_a_dot_and_a_bar_must_agree(look, x, clash):
    dot = (f'(fp_circle (center {x} 0) (end {x + 0.15} 0) (stroke (width 0.1) '
           '(type solid)) (fill yes) (layer "F.SilkS"))')

    def edit(text):
        s, e = mutlib.footprint_block(text, "D1")
        return (text[:s] + text[s:e].replace("(fp_line", dot + "(fp_line", 1)
                + text[e:])
    assert bool(look("blinky2", kind="silk_polarity_conflict", edit=edit)) is clash


@pytest.mark.parametrize("sheet,found", [(None, 1), ("led.pdf", 0)])
def test_no_mark_and_no_datasheet(look, sheet, found):
    row = dict(led_polarity_nowhere.PARTS["parts"][0], datasheet=sheet)
    got = look("blinky2", kind="polarity_unverified", parts={"parts": [row]},
               edit=lambda t: led_polarity_nowhere.surgery(t)[0])
    assert len(got) == found


# ------------------------------------------------------------ which wire is +

# J1 on blinky2: +5V at (102.8, 103.5), GND at (105.34, 103.5); its body ends
# at y 104.77. "1" and "2" clear pin_labels_missing.
NUMBERS = [("1", (102.8, 107.6)), ("2", (105.34, 107.6))]


def _unmarked(look, *ink, **kw):
    return look("blinky2", *NUMBERS, *ink, kind="power_polarity_unmarked", **kw)


def _j1(old, new):
    return lambda text: mutlib.edit_footprint(text, "J1", old, new, old)


def test_pole_numbers_do_not_say_which_wire_is_plus(look):
    v, = _unmarked(look)
    assert (v["ref"], v["severity"], v["plus_pads"]) == ("J1", "warning", ["1"])
    assert (v["plus_net"], v["minus_net"]) == ("+5V", "GND")


@pytest.mark.parametrize("word,at,marked", [
    ("+", (102.8, 106.0), True), ("5V", (102.4, 106.0), True),
    ("-", (105.34, 106.0), True), ("GND", (106.0, 106.0), True),
    ("+ 5V -", (104.07, 106.0), True), ("CENTRE +", (104.07, 106.0), True),
    ("5V OUT", (104.07, 106.0), False),     # a title, by neither pad
    ("+", (102.8, 103.5), False),           # under the fitted part
    ("+", (102.8, 112.0), False)])          # too far off to be J1's
def test_what_counts_as_a_mark(look, word, at, marked):
    assert (not _unmarked(look, (word, at))) is marked


@pytest.mark.parametrize("y,marked", [(0, True), (2.54, False)])
def test_a_plus_drawn_in_the_footprint(look, y, marked):
    """Local x -2.5 is 2.5 mm below the pads; local y runs from +5V to GND."""
    ink = "".join(f'(fp_line (start {a}) (end {b}) (stroke (width 0.15) (type '
                  'solid)) (layer "F.SilkS"))\n'
                  for a, b in ((f"-3 {y}", f"-2 {y}"),
                               (f"-2.5 {y - 0.5}", f"-2.5 {y + 0.5}")))
    got = _unmarked(look, edit=_j1('(descr "Through', ink + '(descr "Through'))
    assert (not got) is marked


def test_a_mark_on_the_back_counts_where_the_pins_come_through(look):
    """As for pin names: J1's wires are soldered and probed from there."""
    assert not _unmarked(look, ("+", (102.8, 106.0), "B.SilkS"))


def test_a_signal_connector_and_a_usb_plug_are_left_out(look):
    assert not _unmarked(look, edit=_j1('(net "+5V")', '(net "/SENSE")'))
    assert not _unmarked(look, edit=_j1("Connector_PinHeader_2.54mm:",
                                        "Connector_USB:USB_"))


def test_a_mating_pair_is_left_out(look):
    assert not _unmarked(look, cons={"mating_pairs": [{"ref": "J1"}]})


def test_a_connector_with_no_words_gets_one_finding_not_two(look):
    assert not look("blinky2", kind="power_polarity_unmarked")
    assert [v for v in look("blinky2", kind="pin_labels_missing")
            if v["ref"] == "J1"]


@pytest.mark.parametrize("word,x,wrong", [
    ("+", 105.34, True), ("+", 102.8, False),
    ("-", 102.8, True), ("-", 105.34, False)])
def test_a_sign_by_the_other_pole_is_an_error(look, word, x, wrong):
    got = look("blinky2", *NUMBERS, (word, (x, 106.0)), kind="silk_polarity_wrong")
    assert [(v["ref"], v["severity"]) for v in got] == [("J1", "error")] * wrong
    assert not _unmarked(look, (word, (x, 106.0)))


def _jack(text):
    """J9, two poles one above the other, its +5V pad beyond J1's signs."""
    pads = "".join(f'(pad "{n}" thru_hole circle (at 0 {y}) (size 2 2) (drill 1)'
                   f' (layers "*.Cu" "*.Mask") (net "{net}"))\n'
                   for n, y, net in ((1, 0, "+5V"), (2, -6, "GND")))
    return mutlib.append_items(
        text, '(footprint "t:Conn_Jack" (layer "F.Cu") (at 105.34 95.5)\n'
        '(property "Reference" "J9" (at 8 0 0) (layer "F.Fab"))\n'
        + pads + ")\n", "jack")


@pytest.mark.parametrize("ink,wrong", [
    ([("+", (102.8, 99.0)), ("-", (105.34, 99.0))], []),
    ([("-", (102.8, 99.0)), ("+", (105.34, 99.0))], ["J1", "J1"]),
    ([("-", (105.34, 99.0))], ["J9"])],
    ids=["J1's pair", "J1's pair swapped", "alone"])
def test_a_pair_of_signs_is_the_connectors_it_lines_up_with(look, ink, wrong):
    """layout-test: a screw terminal's "-" stood 6 mm from its own pad, and a
    jack beside it came nearer. It read as the jack's, on the wrong pole."""
    got = look("blinky2", *ink, kind="silk_polarity_wrong", edit=_jack)
    assert [v["ref"] for v in got] == wrong


@pytest.mark.parametrize("size,wrong", [(0.9, False), (1.7, True)],
                         ids=["a-leg", "a-second-minus-pin"])
def test_a_plus_beside_a_mounting_leg_is_not_wrong(look, size, wrong):
    """hc-power's J1, an XT60: its "+" stands by the + pin, and nearer still to
    a leg tied to ground. J1's own pins are 1.7 mm."""
    leg = (f'(pad "3" thru_hole circle (at -3.7 -0.8) (size {size} {size}) '
           '(drill 0.5) (layers "*.Cu" "*.Mask") (net "GND"))\n')
    got = look("blinky2", *NUMBERS, ("+", (102.8, 106.0)),
               kind="silk_polarity_wrong",
               edit=_j1('(descr "Through', leg + '(descr "Through'))
    assert [v["ref"] for v in got] == ["J1"] * wrong


# ------------------------------------------------------------ legends

@pytest.mark.parametrize("ink,found", [
    ((), 1), ((("PWR", (131.5, 132.5)),), 0), ((("+", (129.0, 129.5)),), 1),
    ((("PWR", (131.5, 137.5)),), 1)])
def test_an_led_needs_a_word_beside_it(look, ink, found):
    assert len(look("blinky2", *ink, kind="led_legend_missing")) == found


def _reverse_mount(text):
    return text.replace('"LED_SMD:LED_0805_2012Metric"',
                        '"LED_SMD:LED_0805_ReverseMount"', 1)


@pytest.mark.parametrize("change,found", [(None, 1), (_reverse_mount, 0)],
                         ids=["front", "shines-through"])
def test_a_word_on_the_back_is_not_beside_an_led_on_the_front(look, change, found):
    assert len(look("blinky2", ("PWR", (131.5, 132.5), "B.SilkS"),
                    kind="led_legend_missing", edit=change)) == found


@pytest.mark.parametrize("word,at,found", [
    ("DEBUG", (142, 112.2), 1), ("LED", (142, 112.2), 0), ("PWR", (142, 118), 0)],
    ids=["the-connectors", "names-the-leds-net", "nearer-the-led"])
def test_a_connectors_word_is_not_the_leds(look, word, at, found):
    """D1 moved to 4 mm below J2. A word at y 112.2 touches J2's pads and is
    2 mm from D1; R2 joins D1 to the net /LED."""
    got = look("blinky2", (word, at), kind="led_legend_missing",
               edit=lambda t: mutlib.edit_footprint(
                   t, "D1", "(at 131.5 129.5 180)", "(at 142 116 180)", "move D1"))
    assert len(got) == found and all(v["refs"] == ["D1"] for v in got)


@pytest.mark.parametrize("ink,found", [
    ((("+3V3", (142, 113.1)),), 1),
    ((("+3V3", (142, 113.1)), ("+3V3", (142, 114.4))), 0),
    ((("+3V3", (142, 113.1)), ("PWR", (142, 118))), 0)],
    ids=["the-pins", "one-for-each", "its-own-word"])
def test_a_pins_name_is_not_the_leds_too(look, ink, found):
    """D1, 4 mm below J2, is lit from the +3V3 on J2's pin 1. The word at
    y 113.1 is 1.2 mm from J2's pads and 1.7 mm from D1."""
    def edit(text):
        return mutlib.edit_footprint(
            text, "D1", "(at 131.5 129.5 180)", "(at 142 116 180)", "move D1"
            ).replace('(net "/LED")', '(net "+3V3")')
    got = look("blinky2", *ink, kind="led_legend_missing", edit=edit)
    assert [v["ref"] for v in got] == ["D1"] * found


@pytest.mark.parametrize("word,found", [
    ("U1 HOT", 1), ("D1 HOT", 0), ("HOT", 0), ("U9 HOT", 0)],
    ids=["another-parts", "its-own", "a-word", "no-such-part"])
def test_a_word_about_another_part_is_not_the_leds(look, word, found):
    assert len(look("blinky2", (word, (131.5, 132.5)),
                    kind="led_legend_missing")) == found


@pytest.mark.parametrize("words,found", [
    ("+5V", 1), ("-5V", 0), ("+5V OK", 0), ("+5V -5V", 0)])
def test_another_supplys_name_alone_is_no_legend(look, words, found):
    """D1 is lit from -5V."""
    assert len(look("blinky2", (words, (131.5, 132.5)),
                    kind="led_legend_missing", edit=_lit_from("-5V"))) == found


def _lit_from(net):
    """D1 is lit from this net through R2. The board has a +5V too."""
    def edit(text):
        assert '(net "/LED")' in text
        return text.replace('(net "/LED")', f'(net "{net}")')
    return edit


@pytest.mark.parametrize("d1,words,found", [
    ("-5V", (("+5V", 131.4), ("-5V", 132.4)), 1),
    ("-5V", (("+5V", 132.4), ("-5V", 131.4)), 0),
    ("-5V", (("+5V", 131.4), ("-5V", 131.6)), 0),
    ("-5V", (("GND", 131.4), ("-5V", 132.4)), 0),
    ("-5V", (("+24V", 131.4), ("-5V", 132.4)), 0),
    ("-5V", (("+5V", 131.4), ("PWR", 132.4)), 0),
    ("STATUS", (("+5V", 131.4), ("STATUS", 132.4)), 0)],
    ids=["other-nearer", "own-nearer", "as-near", "ground", "not-on-the-board",
         "own-not-printed", "shows-a-signal"])
def test_another_supplys_name_nearer_an_led(look, d1, words, found):
    """D1's pads end at y 130.2. The words stand under it, one below the other."""
    got = look("blinky2", *[(w, (131.5, y)) for w, y in words],
               kind="led_legend_other_rail", edit=_lit_from(d1))
    assert len(got) == found
    if found:
        assert got[0]["ref"] == "D1" and got[0]["severity"] == "warning"
        assert "+5V" in got[0]["msg"] and "-5V" in got[0]["msg"]


@pytest.mark.parametrize("ink,edit,missing", [
    ((), None, ["its revision"]),
    ((("rev A", (120, 137)),), None, []),
    ((("+12V 1A", (120, 137)),), None, ["its revision"]),
    ((("3V3", (120, 137)),), None, ["its revision"]),
    ((("5 V 3A", (120, 137)),), None, ["its revision"]),
    ((("50R 250W", (120, 137)),), None, ["its revision"]),
    ((("RX", (120, 137)),), None, ["its revision"]),
    ((("PCB-0022 V1.2", (120, 137)),), None, []),
    ((("PCB-0022 rev B", (120, 137)),), None, []),
    ((), lambda t: t.replace('"rf4"\n\t\t(at', '"hello"\n\t\t(at'),
     ["its name", "its revision"]),
    ((("PCB-0042-B", (120, 103)), ("v1.2", (120, 105))),
     lambda t: t.replace('"rf4"\n\t\t(at', '"hello"\n\t\t(at'), [])])
def test_the_board_says_what_it_is(look, ink, edit, missing):
    got = look("rf4", *ink, kind="board_marking_missing", edit=edit)
    assert (got[0]["missing"] if got else []) == missing


@pytest.mark.parametrize("ink,entry,found", [
    ((), "5V ONLY", 1),
    ((("5v only", (120, 138)),), "5V ONLY", 0),
    ((("5V ONLY", (130, 138)),), {"text": "5V ONLY", "ref": "J1"}, 1),
    ((("5V ONLY", (105, 107)),), {"text": "5V ONLY", "ref": "J1"}, 0),
    ((("5V ONLY", (105, 107)),), {"text": "5V ONLY", "layer": "B.SilkS"}, 1),
    ((("5V ONLY", (105, 107), "B.SilkS"),), {"text": "5V ONLY", "layer": "B.SilkS"}, 0)])
def test_the_texts_the_brief_asks_for(look, ink, entry, found):
    got = look("blinky2", *ink, kind="silk_required_missing",
               cons={"silk": {"required": [entry]}})
    assert len(got) == found and all(v["severity"] == "error" for v in got)


# ------------------------------------------------------------ hazard

def _cons(volts, refs=("J1",)):
    return {"voltages": [{"net": "+5V", "voltage": volts}],
            "silk": {"hazard_refs": list(refs)}}


def test_bare_metal_at_90_v_wants_a_warning_near_it(look):
    got = look("blinky2", kind="hazard_marking_missing", cons=_cons(90))
    assert {(v["form"], v["severity"]) for v in got} == {
        ("board", "warning"), ("ref", "error")}


@pytest.mark.parametrize("words", ["90V", "HV", "DANGER", "90 V DC"])
def test_the_volts_or_a_warning_word_beside_it_is_enough(look, words):
    assert not look("blinky2", (words, (105, 107)),
                    kind="hazard_marking_missing", cons=_cons(90))


def test_a_warning_at_the_far_end_clears_the_board_and_not_the_part(look):
    v, = look("blinky2", ("HV", (140, 137)), kind="hazard_marking_missing",
              cons=_cons(90))
    assert v["form"] == "ref" and v["ref"] == "J1"


def test_a_low_voltage_board_needs_no_warning(look):
    assert not look("blinky2", kind="hazard_marking_missing", cons=_cons(24, ()))


# ------------------------------------------------------------ references

def test_a_reference_beside_its_own_part_is_quiet(look):
    got = look("blinky2", kind="silk_misattributed")
    assert not [v for v in got if v.get("form") == "over"]


# ------------------------------------------------------------ parts' own names

def _hide(*refs, change=lambda block: block):
    """These parts' references are hidden."""
    def edit(text):
        for ref in refs:
            start, end = mutlib.footprint_block(text, ref)
            block = text[start:end]
            i = block.index('(property "Reference"')
            j = block.index("(layer", i)
            block = change(block[:j] + "(hide yes) " + block[j:])
            text = text[:start] + block + text[end:]
        return text
    return edit


def test_one_part_without_its_name_is_flagged(look):
    assert not look("blinky2", kind="refdes_missing")
    v, = look("blinky2", kind="refdes_missing", edit=_hide("R1"))
    assert (v["severity"], v["refs"], v["why"]) == ("warning", ["R1"], ["hidden"])


def test_a_name_printed_as_plain_text_will_do(look):
    assert not look("blinky2", ("R1", (131.5, 140.0)), kind="refdes_missing",
                    edit=_hide("R1"))


def test_a_board_that_prints_few_names_did_it_on_purpose(look):
    refs = [r for r in ("C1", "C2", "C3", "R1", "R2", "D1")]
    assert not look("blinky2", kind="refdes_missing", edit=_hide(*refs))


def test_one_name_in_a_handful_is_no_oversight(look):
    """rf4 has 8 parts: one hidden is more than a tenth."""
    assert not look("rf4", kind="refdes_missing", edit=_hide("U1"))


@pytest.mark.parametrize("attr", ["dnp", "board_only", "exclude_from_bom"])
def test_a_part_that_is_not_fitted_needs_no_name(look, attr):
    """A tooling hole or a heatsink's land is no part to place."""
    assert not look("blinky2", kind="refdes_missing", edit=_hide(
        "R1", change=lambda b: b.replace("(attr smd)", f"(attr smd {attr})", 1)))


def test_a_simulation_terminal_needs_no_name(look):
    """TL2_N, a copy's 50 ohm end, is no reference of a part."""
    assert not look("blinky2", kind="refdes_missing", edit=_hide(
        "R1", change=lambda b: b.replace('"R1"', '"TL2_N"')))

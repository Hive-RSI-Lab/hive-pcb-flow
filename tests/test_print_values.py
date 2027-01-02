"""The ratings printed on a board against its parts, its nets, its other print
(check_silk) and the brief (check_brief). Seeded from four planted faults on the
synth power board's sixth list: a centre sign turned round, a 5 A mark by a
1.5 A fuse, 0.5 A in above 18 W out, and AC beside a DC input. Each rule has the
print that is right, or can't be judged, next to the one that is wrong."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from shapely.geometry import box
from shapely.ops import unary_union

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import brief_volts  # noqa: E402
import check_brief  # noqa: E402
import check_silk as cs  # noqa: E402
import print_values as pv  # noqa: E402

JACK = "BarrelJack_Horizontal"


def ink(text, x=0.0, y=0.0, side="F"):
    g = cs._text_box(x, y, 0.0, text.split("\n")[0], 1.0, 1.0, 0.15, 0, 0)
    return cs.Silk(side, "text", g, text=text, height=1.0, thickness=0.15, pos=(x, y),
                   angle=0.0, size=(1.0, 1.0), just=(0, 0))


def board(texts, parts):
    """parts: {ref: (footprint, value, x, [(pad, net, pin name)], its part data)}"""
    b = NS(h=cs, parts={}, pads={}, rows={}, copper={},
           silks=[t if isinstance(t, cs.Silk) else ink(t) for t in texts])
    for ref, (name, value, x, pins, *row) in parts.items():
        b.parts[ref] = NS(name=name, value=value, props={})
        b.pads[ref] = [NS(number=n, net=net, pinfunction=pin, poly=box(x + 3 * i, 3, x + 3 * i + 2, 5))
                       for i, (n, net, pin) in enumerate(pins)]
        b.copper[ref] = unary_union([p.poly for p in b.pads[ref]])
        b.rows[ref] = row[0] if row else {}
    return b


def found(texts, **parts):
    return [(v["kind"], v["severity"]) for v in pv.findings(board(texts, parts))[0]]


def jack(one="+VDC", two="GND", x=0, name=JACK, pins=("", "")):
    return (name, "DC_IN", x, [("1", one, pins[0]), ("2", two, pins[1])])


def fuse(value, row=None, name="Fuse_1812", x=0):
    return (name, value, x, [("1", "+VIN", ""), ("2", "+VDC", "")], row or {})


# ------------------------------------------------------------ the centre pin

BAD_CENTRE = [("print_centre_sign", "error")]


@pytest.mark.parametrize("text", [
    "15-20V CENTRE -", "CENTER-NEGATIVE", "CENTRE NEG", "TIP -", "- CENTER",
    "CENTRE \u2212", "SLEEVE +", "centre pin = GND", "CENTER (-)", "NEGATIVE TIP", "CTR: -"])
def test_a_centre_sign_turned_round(text):
    assert found([text], J5=jack()) == BAD_CENTRE
    assert found([text], J5=jack("GND", "+9V")) == []


@pytest.mark.parametrize("text", [
    "15-20V CENTRE +", "CENTER-POSITIVE", "CENTRE POS", "TIP +", "+ CENTER", "SLEEVE -",
    "SLEEVE GND", "CENTER (+)", "centre +ve"])
def test_a_centre_sign_that_is_right(text):
    assert found([text], J5=jack()) == []
    assert found([text], J5=jack("GND", "+9V")) == BAD_CENTRE


@pytest.mark.parametrize("text", ["CENTRE", "DATA CENTER - RACK 4", "CENTER -12V", "CENTERLINE -", "2.1MM JACK"])
def test_words_that_give_no_centre_sign(text):
    assert found([text], J5=jack()) == []


def test_a_jack_whose_pins_are_not_known_is_not_judged():
    assert found(["CENTRE -"], J5=jack(name="DCJ200-10-A")) == []
    assert found(["CENTRE -"], J5=jack(name="DCJ200-10-A", pins=("TIP", "SLEEVE"))) == BAD_CENTRE
    assert found(["CENTRE -"], J5=jack("+VDC", "Net-(D1-K)")) == []
    assert found(["CENTRE -"]) == []


def test_jacks_that_differ_take_the_text_by_them():
    far = {"J5": jack(), "J6": jack("GND", "+9V", x=60)}
    assert found([ink("CENTRE -", 0)], **far) == BAD_CENTRE
    assert found([ink("CENTRE -", 60)], **far) == []
    assert found([ink("CENTRE -", 30, 40)], **far) == []


# ------------------------------------------------------------ fuses

TOO_BIG, TOO_SMALL = [("print_fuse_size", "error")], [("print_fuse_size", "warning")]


@pytest.mark.parametrize("text, value, want", [
    ("F1: FUSE 5A", "1.5A", TOO_BIG),
    ("FUSE T2A", "T1A 250V", TOO_BIG),
    ("F1 5A", "500mA", TOO_BIG),
    ("FUSE 1A", "3A", TOO_SMALL),
    ("F1: FUSE 1.5A", "1.5A", []),
    ("FUSE F500mA", "0.5A", []),
    ("PTC FUSE 2A", "2A/24V", []),
    ("FUSE 5A", "Fuse", []),              # no amps to hold it to
    ("F1", "1.5A", []),
    ("FUSE INSIDE", "1.5A", []),
    ("F2 5A", "1.5A", []),                # no such fuse here
    ("DIFFUSER 5A", "1.5A", []),
    ("F1 5A F2 2A", "1.5A", []),          # two at once: not judged
])
def test_a_printed_fuse_size(text, value, want):
    assert found([text], F1=fuse(value)) == want


def test_the_part_data_tells_the_fuse_apart():
    row = {"attributes": [{"name": "Hold Current", "value": "1.5A"}, {"name": "Trip Current", "value": "3A"}]}
    assert found(["F1 5A"], F1=fuse("MF-MSMF150", row)) == TOO_BIG
    assert found(["F1 1.5A"], F1=fuse("MF-MSMF150", row)) == []
    assert found(["FUSE 3A"], F1=fuse("MF-MSMF150", row)) == []


def test_a_holder_rating_is_an_upper_limit():
    clip = fuse("10A", name="Fuseholder_Clip-5x20mm")
    assert found(["FUSE 2A"], F1=clip) == []
    assert found(["FUSE 16A"], F1=clip) == TOO_BIG


def test_with_two_fuses_the_text_belongs_to_the_one_it_is_by():
    two = {"F1": fuse("1A"), "F2": fuse("5A", x=60)}
    assert found([ink("FUSE 5A", 0)], **two) == TOO_BIG
    assert found([ink("FUSE 5A", 60)], **two) == []
    assert found([ink("FUSE 5A", 30)], **two) == []
    assert found([ink("F2 5A", 0)], **two) == []


# ------------------------------------------------------------ amps in, amps out

RAILS = {"J1": ("Hdr", "OUT", 0, [("1", "+12V", ""), ("2", "-12V", ""), ("3", "+5V", ""), ("4", "GND", "")])}
ALONE, TOGETHER = [("print_input_current", "error")], [("print_input_current", "warning")]


@pytest.mark.parametrize("texts, want", [
    (["IN 15-20V DC 0.5A", "+12V 1A", "-12V 0.3A", "+5V 0.5A"], ALONE),
    (["IN 15-20V 1A", "+12V 1A", "-12V 0.3A", "+5V 0.5A"], TOGETHER),
    (["IN 15-20V 2A", "+12V 1A", "-12V 0.3A", "+5V 0.5A"], []),
    (["IN 15-20V 500mA", "+12V 1A"], ALONE),
    (["IN 15-20V", "+12V 1A"], []),
    (["IN 15-20V 0.5A"], []),
    (["IN 5V 1A", "+5V 1A"], []),                         # fed through
    (["IN 12V 1A", "OUT 5V 3A / 9V 2A"], ALONE),          # one at a time: 18 W
    (["IN 12V 2A", "OUT 5V 3A / 9V 2A"], []),
    (["IN 12V 0.1A", "RELAY 250VAC 10A"], []),
    (["IN 12V 0.1A", "30V 10A MAX"], []),                 # no output word, no such net
    (["IN 12V 0.5A", "FUSE 12V 5A"], []),
])
def test_the_amps_in_against_the_amps_out(texts, want):
    assert found(texts, **RAILS) == want


def test_two_labels_of_one_input_are_read_by_the_larger():
    assert found(["IN 15V 0.1A", "IN 15V 2A", "+12V 1A"], **RAILS) == []


def test_what_was_read_is_in_the_facts():
    fact = pv.findings(board(["IN 15-20V 2A", "+12V 1A", "CENTRE +", "F1 5A"], {**RAILS, "J5": jack(), "F1": fuse("?")}))[1]
    assert fact["inputs"][0]["outputs_w"] == 12
    assert fact["centre"] == [{"text": "CENTRE +", "says": "+", "jack": "J5", "centre": "+"}]
    assert fact["fuses"][0]["rated_a"] is None


# ------------------------------------------------------------ against the brief

def brief(text, *texts, near=None):
    want = brief_volts.asked(text, check_brief._DOUBT)
    bad, left = pv.against_brief(text, check_brief._DOUBT, [ink(t) for t in texts], want, lambda s: near)
    return [b["kind"] for b in bad], left


DC = "# Requirements\n\n- Input: 15 to 20 V DC from a laptop supply.\n"


@pytest.mark.parametrize("text", ["IN 15-20V AC/DC", "IN 15-20VAC", "AC IN 15V", "INPUT 15-20V AC"])
def test_ac_at_a_dc_input(text):
    assert brief(DC, text) == (["brief_ac_label"], [])


@pytest.mark.parametrize("text", ["IN 15-20V DC", "AC COUPLED IN", "OUT 12VAC", "TRACE 15-20V", "VACUUM IN"])
def test_a_print_with_no_ac_input(text):
    assert brief(DC, text) == ([], [])


@pytest.mark.parametrize("more", ["- Input: 15 V AC or DC, rectified on the board.\n", "- The mains side is a bought brick.\n"])
def test_a_brief_that_speaks_of_ac_is_not_judged(more):
    assert brief(DC + more, "IN 15-20V AC/DC") == ([], [])


def test_a_brief_that_rules_ac_out_still_counts_as_dc():
    assert brief(DC + "- No AC input.\n", "IN 15-20V AC/DC")[0] == ["brief_ac_label"]


@pytest.mark.parametrize("text", ["- Input: 15 to 20 V.\n", "- Input: about 15 to 20 V DC.\n"])
def test_a_brief_that_does_not_plainly_say_dc_is_listed(text):
    got, left = brief(text, "IN 15-20V AC/DC")
    assert got == [] and len(left) == 1


AMPS = DC + "- Outputs: +12 V at 1 A, -12 V at 300 mA and +5 V at 0.5 A.\n"


@pytest.mark.parametrize("text, want", [
    ("+12V 2A", ["brief_current_label"]), ("-12V 1A", ["brief_current_label"]),
    ("\u221212V 1A", ["brief_current_label"]), ("5V 1500mA OUT", ["brief_current_label"]),
    ("+12V 1A", []), ("-12V 0.3A", []), ("-12V 300mA", []), ("+12V 0.8A", []),
    ("+3.3V 2A", []), ("+12V", []), ("FUSE 12V 5A", [])])
def test_an_output_printed_with_more_amps_than_the_brief(text, want):
    assert brief(AMPS, text) == (want, [])


def test_amps_in_doubt_are_listed():
    got, left = brief(DC + "- Output: +12 V, about 1 A.\n", "+12V 2A")
    assert got == [] and len(left) == 1

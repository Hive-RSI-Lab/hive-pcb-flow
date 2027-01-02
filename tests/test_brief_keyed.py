"""brief_keyed: a header the brief wants keyed, against the one on the board."""
import re
import sys
from pathlib import Path

import pytest
import sexpdata

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "scripts" / "lib")]

import brief_keyed as bk  # noqa: E402
import check_brief as cb  # noqa: E402
import check_mate_pins  # noqa: E402

BARE = "Through hole straight pin header, 2x08, 2.54mm pitch, double rows"
IDC = "Through hole IDC box header, 2x08, 2.54mm pitch"


def header(ref="J8", cols=8, past=1.33, descr="", tags="", name="parts:H", mpn="",
           model="", skip=(), pitch=2.54, attr="through_hole", x=100.0):
    """A two-row header, pin 1 top left, odd pins left, drawn `past` mm beyond
    its end pins (None: nothing drawn)."""
    pads = "".join(
        f'(pad "{2 * r + c + 1}" thru_hole circle (at {c * pitch} {r * pitch}) (size 1.7 1.7))'
        for r in range(cols) for c in (0, 1) if 2 * r + c + 1 not in skip)
    draw = "" if past is None else (
        f'(fp_rect (start -3 {-past}) (end {pitch + 3} {(cols - 1) * pitch + past}) '
        '(layer "F.Fab"))')
    return (f'(footprint "{name}" (at {x} 50) (descr "{descr}") (tags "{tags}") '
            f'(property "Reference" "{ref}") (property "Value" "BUS") '
            f'(property "mpn" "{mpn}") (attr {attr}) {draw} {pads}'
            + (f'(model "{model}")' if model else "") + ")")


NETS = {**{n: "-12V" for n in (1, 2)}, **{n: "GND" for n in range(3, 9)},
        **{n: "+12V" for n in (9, 10)}, **{n: "+5V" for n in (11, 12)},
        **{n: "/CV" for n in (13, 14)}, **{n: "/GATE" for n in (15, 16)}}


def find(brief, *fps, nets=NETS):
    root = sexpdata.loads("(kicad_pcb " + " ".join(fps) + ")")
    pads = [(str(n), nets.get(n), 100.0 + 2.54 * ((n - 1) % 2), 50.0 + 2.54 * ((n - 1) // 2))
            for n in range(1, 17)]
    lines = [(i, s) for i, s in enumerate(brief.splitlines(), 1)]
    return bk.find(root, lines, cb._DOUBT, lambda ref: pads, check_mate_pins.hazard,
                   check_mate_pins.is_supply)


BRIEF = "They leave on two 16-pin keyed ribbon headers (J7, J8) and two screw terminals (J3, J6)."


def test_a_plain_header_is_found_and_the_harm_is_said():
    bad, seen, _ = find(BRIEF, header("J7", past=5.1, descr=IDC), header("J8", descr=BARE))
    assert [b["ref"] for b in bad] == ["J8"]
    msg = bad[0]["msg"]
    assert "keyed ribbon headers" in msg and "turned round" in msg
    assert "+12V" in msg and "shorted to ground" in msg
    assert {s["ref"]: s["wall"] for s in seen} == {"J7": True, "J8": False}


def test_a_lying_footprint_name_does_not_save_it():
    bad, _, _ = find(BRIEF, header("J7", past=5.1, descr=IDC),
                     header("J8", descr=BARE, name="parts:Power_2x8_Shrouded_Lock"))
    assert [b["ref"] for b in bad] == ["J8"] and "still speaks of a wall" in bad[0]["msg"]


@pytest.mark.parametrize("kw, wall", [
    (dict(past=5.1, descr=IDC), True),
    (dict(past=5.1), True),
    (dict(past=None, descr=IDC), True),
    (dict(past=None, model="${X}/PinHeader_2x08_P2.54mm_Vertical.step"), False),
    (dict(past=1.33, descr=BARE), False),
    (dict(past=1.33), None),                        # bare pins drawn, no word
    (dict(past=5.1, descr=BARE), None),             # a wall drawn, called a pin header
    (dict(past=None), None),
    (dict(past=1.33, mpn="61301621121"), False),    # WR-PHD: bare pins
    (dict(past=5.1, mpn="61301621121"), False),     # drawn with a wall, bought without
    (dict(past=1.33, descr=BARE, mpn="61201621621"), None),     # bought with a wall
    (dict(past=5.1, mpn="61201621621"), True),
    (dict(past=1.33, descr=BARE, skip=(12,)), None),     # a pin left out is a key
    (dict(past=1.33, descr="unshrouded header"), False),
    (dict(past=0.64, descr=BARE, pitch=1.27), False),
    (dict(past=2.6, descr=IDC, pitch=1.27), True),
])
def test_judge(kw, wall):
    assert bk.judge(sexpdata.loads(header(**kw)))["wall"] is wall


def test_a_surface_mount_header_is_judged():
    # KiCad's 1.27 mm one: rows 3.9 mm apart, just over three pitches
    pads = "".join(f'(pad "{k + 1}" smd rect (at {-1.95 + 3.9 * (k % 2)} {k // 2 * 1.27}) (size 2.4 0.74))'
                   for k in range(10))
    fp = sexpdata.loads(f'(footprint "PinHeader_2x05_P1.27mm_Vertical_SMD" {pads})')
    assert bk.judge(fp)["wall"] is False


def test_one_row_is_not_judged():
    fp = sexpdata.loads('(footprint "PinHeader_1x06" ' + "".join(
        f'(pad "{k}" thru_hole circle (at 0 {k * 2.54}) (size 1 1))' for k in range(1, 7)) + ")")
    assert bk.judge(fp)["wall"] is None


@pytest.mark.parametrize("said, refs, pins, n", [
    (BRIEF, ["J7", "J8"], 16, 2),
    ("J3 is a shrouded 10-pin header.", ["J3"], 10, 1),
    ("J1 to J3: keyed 2x5 connectors", ["J1", "J2", "J3"], 10, 1),
    ("A boxed header J4 takes the ribbon.", ["J4"], None, 1),
    ("Three polarised 6-way connectors on the left edge.", [], 6, 3),
])
def test_asked(said, refs, pins, n):
    got = bk.asked(said, cb._DOUBT)
    assert [(g["refs"], g["n"]) for g in got] == [(refs, n)]
    assert got[0]["pins"] == pins


@pytest.mark.parametrize("said", [
    "J1: unkeyed 2-pin input header.",
    "The header J4 is not shrouded.",
    "An unshrouded pin header J2.",
    "No keyed connector is needed at J5.",
    "Is a keyed header J5 worth it?",
    "Room to plug a ribbon cable into J7 and J8.",
    "Reverse-polarized SMA connector J1.",
    "A keyed switch SW1.",
])
def test_not_asked(said):
    assert bk.asked(said, cb._DOUBT) == []


def test_by_pin_count_only_a_shortage_is_found():
    brief = "One 16-pin keyed header for the ribbon."
    assert not find(brief, header("J7", past=5.1, descr=IDC), header("J8", descr=BARE))[0]
    assert [b["ref"] for b in find(brief, header("J8", descr=BARE))[0]] == ["J8"]


def test_absent_and_unplaced_headers_are_listed():
    bad, _, left = find(BRIEF, header("J7", past=5.1, descr=IDC),
                        header("J8", descr=BARE, attr="through_hole dnp"))
    assert not bad and any("J8" in s and "isn't on the board" in s for s in left)


def test_every_family_row_names_its_sheet():
    rows = bk._families()
    assert rows and all(r["name"] and re.search("https?://", str(r)) for r in rows)

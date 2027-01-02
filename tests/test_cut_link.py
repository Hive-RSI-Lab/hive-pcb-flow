"""check_net_tie on a closed solder link: can it be cut where it says?

Known answers: JP1's pads are 1.0 x 1.5 mm, 1.3 mm apart, so the gap is 0.3 mm
wide and a cut is 1.5 mm long. The link stands at (143, 134) on blinky2.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests" / "golden" / "mutations"))
import check_net_tie  # noqa: E402
import cut_link  # noqa: E402
import geom  # noqa: E402
import mutlib  # noqa: E402
from link_bar_past_pads import link  # noqa: E402

MUTANTS = REPO / "tests" / "golden" / "mutants"
GOLD = mutlib.load_golden("blinky2")


def _board(tmp_path, body):
    p = tmp_path / "blinky2.kicad_pcb"
    p.write_text(mutlib.append_items(GOLD, body, "link"), encoding="utf-8")
    return geom.load_board(p)


def _kinds(tmp_path, body):
    vios, judged = cut_link.check(_board(tmp_path, body))
    return [v["kind"] for v in vios], judged


@pytest.mark.parametrize("name, kind, at", [
    ("link-bar-past-pads", "link_bar_past_pads", [143.0, 131.9]),
    ("cut-line-off-bar", "cut_line_off_bar", [144.9, 134.0])])
def test_the_planted_boards_are_caught(name, kind, at):
    vios, *_ = check_net_tie.check(MUTANTS / name / "blinky2.kicad_pcb")
    assert [(v["kind"], v["severity"], v["refs"]) for v in vios] == [(kind, "warning", ["JP1"])]
    assert vios[0]["pos"] == pytest.approx(at, abs=0.01)
    assert vios[0]["nets"] == ["/BOOT0", "GND"]


@pytest.mark.parametrize("bar, cut_x, kinds", [
    (0.6, None, []),                                    # KiCad's own bar
    (1.5, None, []),                                    # as long as the pads
    (1.68, None, []),                                   # a hair more goes with the cut
    (2.0, None, ["link_bar_past_pads"]),
    (2.4, 0, []),                                       # the printed line covers it all
    (4.2, 0, ["link_bar_past_pads"]),                   # the printed line is too short
    (0.6, 0, []), (0.6, 0.14, []),                      # the line stands in the gap
    (0.6, 0.3, ["cut_line_off_bar"]),                   # over the pad, not the gap
    (0.6, -1.9, ["cut_line_off_bar"]),
    (4.2, 1.9, ["link_bar_past_pads", "cut_line_off_bar"])])
def test_bars_and_lines(tmp_path, bar, cut_x, kinds):
    assert _kinds(tmp_path, link(bar, cut_x)) == (kinds, 1)


def _turn(body, deg):
    """The link turned: a board file gives each pad its whole angle."""
    body = body.replace("(at 143 134)", f"(at 143 134 {deg})", 1)
    for x in ("-0.65", "0.65"):
        body = body.replace(f"(at {x} 0)", f"(at {x} 0 {deg})", 1)
    return body


@pytest.mark.parametrize("deg", [0, 30, 90, 180])
def test_a_turned_link_reads_the_same(tmp_path, deg):
    assert _kinds(tmp_path, _turn(link(0.6, 1.9), deg)) == (["cut_line_off_bar"], 1)
    assert _kinds(tmp_path, _turn(link(4.2), deg)) == (["link_bar_past_pads"], 1)
    assert _kinds(tmp_path, _turn(link(0.6, 0), deg)) == ([], 1)


def test_one_stroke_and_a_net_tie_are_left_alone(tmp_path):
    """One drawn line may be an outline, and a NetTie is there to stay."""
    one = link(0.6, 1.9)
    for i in (1, 2):
        a = one.index("\t\t(fp_line\n", one.index("fp_line") + 5)
        one = one[:a] + one[one.index("\t\t)\n", a) + 4:]
    assert one.count("fp_line") == 1 and _kinds(tmp_path, one) == ([], 1)
    tie = link(4.2).replace("Jumper:SolderJumper-2_P1.3mm_Bridged_Pad1.0x1.5mm",
                            "NetTie:NetTie-2_SMD_Pad1.0mm").replace('"JP1"', '"NT1"')
    assert _kinds(tmp_path, tie) == ([], 0)


def test_the_golden_board_has_no_link():
    assert cut_link.check(geom.load_board(REPO / "tests/golden/blinky2/blinky2.kicad_pcb")) == ([], 0)

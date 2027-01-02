"""V-cuts asked for along a board with rounded corners (lib/vcut_lines.py)."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in ("scripts", "scripts/lib", "tests/golden/mutations"):
    sys.path.insert(0, str(ROOT / p))

import dfm_check  # noqa: E402
import mutlib  # noqa: E402
import vcut_lines as vc  # noqa: E402
import vcut_round_corners as mutant  # noqa: E402

ALL = ("left", "right", "top", "bottom")
CASES = {
    # what, corners told
    "note": ({}, 4),
    "lines": ({"note": "V-CUT", "sides": ALL}, 4),
    "lines on two sides that meet": ({"note": "V-SCORE", "sides": ("left", "top")}, 1),
    "opposite sides": ({"note": "V-CUT", "sides": ("left", "right")}, 0),
    "square corners": ({"r": 0}, 0),
    "0.5 mm corners": ({"r": 0.5}, 0),
    "no V-cut word": ({"note": "BOARD FRAME, ALL FOUR SIDES", "sides": ALL}, 0),
    "refused": ({"note": "TABS, NO V-CUT ON ALL FOUR SIDES", "sides": ALL}, 0),
    "corners milled": ({"note": "V-CUT ALL SIDES, CORNERS MILLED FIRST"}, 0),
    "corners rounded is no way to make them":
        ({"note": "V-CUT ALL SIDES, CORNERS ROUND 4 MM"}, 4),
}


@pytest.mark.parametrize("how, n", CASES.values(), ids=CASES)
def test_on_a_board(tmp_path, how, n):
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text(mutant.surgery(mutlib.load_golden("blinky2"), **how)[0],
                   encoding="utf-8")
    drop = tuple(f for f in dfm_check.DFM_FAMILIES if f != "board_notes")
    found = [v for v in dfm_check.run(pcb, skip=drop)["violations"]
             if v["kind"] == vc.KIND]
    assert [v["severity"] for v in found] == (["warning"] if n else [])
    if n:
        v = found[0]
        assert len(v["corners"]) == n
        assert v["past_mm"] == pytest.approx(4 * (2 ** 0.5 - 1), abs=0.02)
        assert "V-cut" in v["msg"] and "can't follow an arc" in v["msg"]


BOUNDS = (0, 0, 50, 40)


@pytest.mark.parametrize("text, sides", [
    ("V-CUT ALL SIDES", 4),
    ("v-score on all four edges", 4),
    ("V GROOVE EVERY SIDE", 4),
    ("V_CUT ALL ROUND", 4),
    ("V-CUT", 0),
    ("V-CUT LEFT AND RIGHT", 0),
    ("DO NOT V-CUT, MILL ALL FOUR SIDES", 0),
    ("KEEP 3 mm CLEAR ON ALL SIDES", 0),
])
def test_what_a_note_alone_asks(text, sides):
    assert len(vc.sides_cut([(text, (0, 0), "Cmts.User")], [], BOUNDS)[0]) == sides


@pytest.mark.parametrize("line, side", [
    (("Cmts.User", (0, -5), (0, 45)), {"left"}),
    (("Cmts.User", (50, 45), (50, -5)), {"right"}),
    (("Cmts.User", (4, 0), (46, 0)), set()),        # stops at the arcs: a frame
    (("Cmts.User", (-5, 20), (55, 20)), set()),     # inside the board
    (("Dwgs.User", (0, -5), (0, 45)), set()),       # a layer with no such word
    (("Cmts.User", (0, -5), (3, 45)), set()),       # not straight up
])
def test_which_lines_are_cuts(line, side):
    assert vc.sides_cut([("V-CUT", (0, 0), "Cmts.User")], [line], BOUNDS)[0] == side

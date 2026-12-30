"""lib/singlevia.py + check_via_stubs' `via_singles` (#1991): what the outside model is asked about a via that is not
one of a pair, by hand, and that no answer of its command can change the check's verdict."""
from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "tests"))

import check_via_stubs  # noqa: E402
import pairvia  # noqa: E402
import singlevia  # noqa: E402
from test_pairvia import STACK  # noqa: E402
from test_via_stubs import LAYERS  # noqa: E402

CLK = {"high_speed": [{"net": "/CLK", "data_rate_mbps": 8000}]}
EDGE = ((0, 10.45), (20, 10.45), (20, 20), (0, 20))         # 0.45 from the via's centre
DIP = ("out([{'band': 'dip', 'notch_ghz': 24, 'lo': 20, 'hi': 28, 'z_low': 41, 'z_low_lo': 39, 'z_low_hi': 43, "
       "'text': 'blocks at 24'} for _ in ask['vias']])")


def _gnd(x, y, net="GND", kind="", layers='"F.Cu" "B.Cu"'):
    return f'(via {kind} (at {x} {y}) (size 0.5) (drill 0.2) (layers {layers}) (net "{net}") (uuid "g{x}{y}"))'


def _board(path: Path, first="F.Cu", second="In1.Cu", fill="In2.Cu", w=(0.12, 0.1), via="", more="") -> Path:
    """One via of /CLK at (10, 10), a track from the left on `first` and one to the right on `second`."""
    pts = " ".join(f"(xy {x} {y})" for x, y in EDGE)
    zone = (f'(zone (net "GND") (layer "{fill}") (polygon (pts {pts})) (filled_polygon (layer "{fill}") (pts {pts})))'
            if fill else "")
    path.write_text(
        f'(kicad_pcb (version 20260206) (generator "test") (general (thickness 1.5)) {LAYERS} {STACK} '
        f'(net 1 "/CLK") (net 2 "GND") (net 3 "/D_N") '
        f'(gr_rect (start 0 0) (end 20 20) (layer "Edge.Cuts") (stroke (width 0.1) (type solid))) '
        f'(segment (start 2 10) (end 10 10) (width {w[0]}) (layer "{first}") (net "/CLK"))'
        f'(segment (start 10 10) (end 18 10) (width {w[1]}) (layer "{second}") (net "/CLK"))'
        f'(via (at 10 10) (size 0.5) (drill 0.2) {via} (layers "F.Cu" "B.Cu") (net "/CLK") (uuid "u1"))'
        f'{more}{zone})', encoding="utf-8")
    return path


def _model(monkeypatch, tmp_path, body: str) -> Path:
    s = tmp_path / "model.py"
    s.write_text("import json, sys, time\nask = json.load(sys.stdin)\n"
                 f"open({str(tmp_path / 'ask.json')!r}, 'w').write(json.dumps(ask))\n"
                 "def out(rows): print(json.dumps({'model': 'm1', 'pairs': [], 'vias': rows}))\n" + body,
                 encoding="utf-8")
    monkeypatch.setenv(pairvia.ENV, f"{shlex.quote(sys.executable)} {shlex.quote(str(s))}")
    return tmp_path / "ask.json"


@pytest.fixture(autouse=True)
def _off(monkeypatch):
    monkeypatch.delenv(pairvia.ENV, raising=False)


def _asked(monkeypatch, tmp_path, cons=CLK, **board):
    f = _model(monkeypatch, tmp_path, DIP)
    _, facts = check_via_stubs.check(_board(tmp_path / "b.kicad_pcb", **board), cons)
    return (json.loads(f.read_text()) if f.exists() else None), facts["via_singles"]


def test_what_the_model_is_asked(monkeypatch, tmp_path):
    more = (_gnd(11, 10) + _gnd(10, 8) + _gnd(10, 12.6) + _gnd(9, 10, "/OTHER")
            + _gnd(10, 11, kind="blind", layers='"F.Cu" "In1.Cu"'))
    q, got = _asked(monkeypatch, tmp_path, more=more)
    assert q == {"pairs": [], "vias": [
        {"h": [0.1, 1.0, 0.3], "er": [4.1, 4.5, 3.9], "out": "In1.Cu", "barrel_bot": "B.Cu", "drill": 0.2, "pad": 0.5,
         "antipad": 0.9, "w_in": 0.12, "w_out": 0.1, "returns": 2, "return_r": 1.5}]}     # 1 and 2 mm; 2.6 is too far
    (a,) = got["vias"]
    assert (a["net"], a["uuid"], a["band"], a["notch_ghz"], a["z_low"], a["knee_ghz"]) == \
        ("/CLK", "u1", "dip", 24.0, 41.0, 8.0)
    assert a["text"] == "/CLK at (10, 10): blocks at 24; the net runs to 8 GHz" and "z_high" not in a
    assert (got["model"], got["left_out"]) == ("m1", [])


def test_from_the_bottom_the_board_is_turned_over(monkeypatch, tmp_path):
    """In on B.Cu at 0.12, out on In2.Cu at 0.1: from the bottom that is the second layer."""
    q, _ = _asked(monkeypatch, tmp_path, first="B.Cu", second="In2.Cu", fill="In1.Cu")
    (v,) = q["vias"]
    assert (v["h"], v["er"], v["out"], v["w_in"], v["w_out"]) == ([0.3, 1.0, 0.1], [3.9, 4.5, 4.1], "In1.Cu", 0.12, 0.1)


@pytest.mark.parametrize("board,why", [
    ({"fill": None}, "no plane fill"),
    ({"first": "In1.Cu", "second": "In2.Cu", "fill": "B.Cu"}, "neither end"),
])
def test_left_out_with_its_reason(monkeypatch, tmp_path, board, why):
    q, got = _asked(monkeypatch, tmp_path, **board)
    assert q is None and got["vias"] == [] and "error" not in got       # nothing to ask, so the model never starts
    assert [why in x["why"] for x in got["left_out"]] == [True]


@pytest.mark.parametrize("y,asked", [(12.4, False), (12.6, True)])
def test_a_leg_beside_its_partner_is_not_asked_alone(monkeypatch, tmp_path, y, asked):
    """The partner's via is 2.4 mm off (the pair's business) or 2.6 (too far to matter)."""
    cons = {"diff_pairs": [{"p": "/CLK", "n": "/D_N", "impedance_ohm": 90, "data_rate_mbps": 8000}]}
    q, got = _asked(monkeypatch, tmp_path, cons, more=_gnd(10, y, "/D_N"))
    assert bool(q and q.get("vias")) == asked == bool(got["vias"]) and got["left_out"] == []


def test_a_via_with_no_track_is_left_out(monkeypatch, tmp_path):
    """The net's pour reaches the via on In1.Cu, no track does: the line has no width to send."""
    pcb = _board(tmp_path / "b.kicad_pcb")
    bg = check_via_stubs.geom.load_board(pcb)
    (v,) = bg.vias_of("/CLK")
    assert singlevia.width(bg, v, "F.Cu") == 0.12 and singlevia.width(bg, v, "In2.Cu") is None
    st = check_via_stubs.viastub.Stack(bg.stackup)
    assert "feeds it on In2.Cu" in singlevia.ask(bg, st, v, ["F.Cu", "In2.Cu"], {})[1]
    assert singlevia.ask(bg, st, v, ["F.Cu", "In1.Cu"], {"B": 1})[1] == "back-drilled"


@pytest.mark.parametrize("body,why", [
    ("print(json.dumps({'model': 'old', 'pairs': []}))", "answers via pairs only"),
    ("sys.exit('out/board was made for another fit')", "exit 1: out/board was made for another fit"),
    ("print('hello')", "not what"),
    ("print('[1]')", "not what"),
    ("out([{'band': 'dip'}])", "not what singlevia.py describes"),
    ("out([])", "answered 0 vias of 1"),
    ("time.sleep(20)", "no answer in 1 s"),
])
def test_a_broken_model_never_fails_a_board(monkeypatch, tmp_path, body, why):
    pcb = _board(tmp_path / "b.kicad_pcb")
    vios, _ = check_via_stubs.check(pcb, CLK)
    _model(monkeypatch, tmp_path, body)
    monkeypatch.setattr(singlevia.note, "__defaults__", (1 if "sleep" in body else 30,))
    vios2, facts = check_via_stubs.check(pcb, CLK)
    assert vios2 == vios
    assert why in facts["via_singles"]["error"] and facts["via_singles"]["vias"] == []

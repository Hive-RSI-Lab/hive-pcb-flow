"""lib/pairvia.py + check_via_stubs' `via_pairs` (#1991): what the outside model is asked about a small board, by
hand, and that no answer of its command can change the check's verdict."""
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
from test_via_stubs import LAYERS  # noqa: E402

# The two sides differ, so a pair that comes in from the bottom shows whether the board was turned over.
STACK = """(setup (stackup
 (layer "F.Cu" (type "copper") (thickness 0.035))
 (layer "dielectric 1" (type "prepreg") (thickness 0.1) (epsilon_r 4.1))
 (layer "In1.Cu" (type "copper") (thickness 0.0175))
 (layer "dielectric 2" (type "core") (thickness 1.0) (epsilon_r 4.5))
 (layer "In2.Cu" (type "copper") (thickness 0.0175))
 (layer "dielectric 3" (type "prepreg") (thickness 0.3) (epsilon_r 3.9))
 (layer "B.Cu" (type "copper") (thickness 0.035))))"""
PAIR = {"p": "/D_P", "n": "/D_N", "impedance_ohm": 90, "data_rate_mbps": 8000}
EDGE = ((0, 10.85), (20, 10.85), (20, 20), (0, 20))              # 0.45 from the upper via's centre
BRIDGE = ((10.35, 9.95), (11, 9.95), (11, 10.05), (10.35, 10.05))  # beside the middle, 0.495 from both


def _board(path: Path, first="F.Cu", second="In1.Cu", fills=(), dy=0.8, pad_n=0.5, drill_n="", more="") -> Path:
    def line(net, y, x0, x1, la):
        return f'(segment (start {x0} {y}) (end {x1} {y}) (width 0.12) (layer "{la}") (net "{net}"))'

    def via(net, y, pad, extra=""):
        return (f'(via (at 10 {y}) (size {pad}) (drill 0.2) {extra} (layers "F.Cu" "B.Cu") (net "{net}") '
                f'(uuid "u{net[-1]}"))')
    yp, yn = 10.4, round(10.4 - dy, 4)
    zones = "".join(
        f'(zone (net "GND") (layer "{la}") (polygon (pts {pts})) (filled_polygon (layer "{la}") (pts {pts})))'
        for la, poly in fills for pts in [" ".join(f"(xy {x} {y})" for x, y in poly)])
    path.write_text(
        f'(kicad_pcb (version 20260206) (generator "test") (general (thickness 1.5)) {LAYERS} {STACK} '
        f'(net 1 "/D_P") (net 2 "/D_N") (net 3 "GND") '
        f'(gr_rect (start 0 0) (end 20 20) (layer "Edge.Cuts") (stroke (width 0.1) (type solid))) '
        + "".join(line(n, y, 2, 10, first) + line(n, y, 10, 18, second) for n, y in (("/D_P", yp), ("/D_N", yn)))
        + via("/D_P", yp, 0.5) + via("/D_N", yn, pad_n, drill_n) + more + zones + ")", encoding="utf-8")
    return path


def _model(monkeypatch, tmp_path, body: str) -> Path:
    """Switch the model on: a script that keeps what it was asked, then runs `body` (`ask`, `out` at hand)."""
    s = tmp_path / "model.py"
    s.write_text("import json, sys, time\nask = json.load(sys.stdin)\n"
                 f"open({str(tmp_path / 'ask.json')!r}, 'w').write(json.dumps(ask))\n"
                 "def out(rows): print(json.dumps({'model': 'm1', 'pairs': rows}))\n" + body, encoding="utf-8")
    monkeypatch.setenv(pairvia.ENV, f"{shlex.quote(sys.executable)} {shlex.quote(str(s))}")
    return tmp_path / "ask.json"


DIP = "out([{'band': 'dip', 'notch_ghz': 24, 'lo': 21.6, 'hi': 26.4, 'text': 'blocks at 24'} for _ in ask['pairs']])"


@pytest.fixture(autouse=True)
def _off(monkeypatch):
    monkeypatch.delenv(pairvia.ENV, raising=False)


def _asked(monkeypatch, tmp_path, **board):
    f = _model(monkeypatch, tmp_path, DIP)
    _, facts = check_via_stubs.check(_board(tmp_path / "b.kicad_pcb", **board), {"diff_pairs": [PAIR]})
    return json.loads(f.read_text())["pairs"][0], facts["via_pairs"]


def test_what_the_model_is_asked(monkeypatch, tmp_path):
    q, got = _asked(monkeypatch, tmp_path, fills=[("In2.Cu", EDGE)])
    assert q == {"h": [0.1, 1.0, 0.3], "er": [4.1, 4.5, 3.9], "out": "In1.Cu", "barrel_bot": "B.Cu", "drill": 0.2,
                 "pad": 0.5, "antipad": 0.9, "pitch": 0.8, "oval": True, "z_odd": 45.0, "returns": [], "knee_ghz": 8.0}
    (a,) = got["pairs"]
    assert (a["band"], a["notch_ghz"], a["lo"], a["hi"], a["knee_ghz"]) == ("dip", 24.0, 21.6, 26.4, 8.0)
    assert a["text"] == "/D_P / /D_N at (10, 10): blocks at 24; the pair runs to 8 GHz"
    assert (got["model"], got["fast_vias"], got["no_speed"], got["left_out"]) == ("m1", 2, 0, [])


def _via(x, y, net="GND", kind="", layers='"F.Cu" "B.Cu"'):
    return f'(via {kind} (at {x} {y}) (size 0.5) (drill 0.2) (layers {layers}) (net "{net}") (uuid "g{x}{y}"))'


def test_the_ground_vias_are_sent_from_the_middle_of_the_pair(monkeypatch, tmp_path):
    """The pair stands at x 10, y 9.6 and 10.4: a ground via 1 mm above the upper one is (0, 1.4)."""
    more = (_via(10, 11.4) + _via(11.5, 9.6) + _via(10, 14.3) + _via(10, 14.5) + _via(8, 10, "/OTHER")
            + _via(9, 10, kind="blind", layers='"F.Cu" "In1.Cu"'))
    q, _ = _asked(monkeypatch, tmp_path, fills=[("In2.Cu", EDGE)], more=more)
    (a, b, c) = q["returns"]                     # 14.5 is 4.1 off; /OTHER has no pour; the blind one ties two planes
    assert (abs(a[0]), abs(a[1])) == (0.0, 1.4) and (abs(b[0]), abs(b[1])) == (1.5, 0.4)
    assert (abs(c[0]), abs(c[1])) == (0.0, 4.3) and a[1] * b[1] < 0          # the second is beside the other via


def test_the_loss_and_its_range_are_kept(monkeypatch, tmp_path):
    loss = {"loss_db": 0.3, "loss_lo": 0.0, "loss_hi": 0.4, "reflect": 0.1, "reflect_lo": 0.05, "reflect_hi": 0.15}
    _model(monkeypatch, tmp_path, f"out([{{'band': 'clear', 'text': 'loses 0.3 dB', **{loss!r}}} for _ in ask['pairs']])")
    pcb = _board(tmp_path / "b.kicad_pcb")
    (a,) = check_via_stubs.check(pcb, {"diff_pairs": [PAIR]})[1]["via_pairs"]["pairs"]
    assert {k: a[k] for k in loss} == loss and "loses 0.3 dB" in a["text"] and "no_loss" not in a
    _model(monkeypatch, tmp_path, "out([{'band': 'clear', 'text': 't', 'no_loss': 'too fast'} for _ in ask['pairs']])")
    (a,) = check_via_stubs.check(pcb, {"diff_pairs": [PAIR]})[1]["via_pairs"]["pairs"]
    assert a["no_loss"] == "too fast" and "loss_db" not in a


def test_copper_between_the_vias_makes_two_openings(monkeypatch, tmp_path):
    q, _ = _asked(monkeypatch, tmp_path, fills=[("In2.Cu", EDGE), ("In2.Cu", BRIDGE)])
    assert (q["oval"], q["antipad"]) == (False, 0.9)


def test_from_the_bottom_the_board_is_turned_over(monkeypatch, tmp_path):
    q, _ = _asked(monkeypatch, tmp_path, first="B.Cu", second="In2.Cu", fills=[("In1.Cu", EDGE)])
    assert (q["h"], q["er"], q["out"], q["barrel_bot"]) == ([0.3, 1.0, 0.1], [3.9, 4.5, 4.1], "In1.Cu", "B.Cu")


def test_no_fill_is_said_to_be_a_guess(monkeypatch, tmp_path):
    q, got = _asked(monkeypatch, tmp_path)
    assert q["antipad"] == 0.7 and "a guess" in got["pairs"][0]["text"]


def test_no_speed_is_counted_and_said(monkeypatch, tmp_path):
    f = _model(monkeypatch, tmp_path, DIP)
    cons = {"diff_pairs": [{k: v for k, v in PAIR.items() if k != "data_rate_mbps"}]}
    got = check_via_stubs.check(_board(tmp_path / "b.kicad_pcb"), cons)[1]["via_pairs"]
    assert (got["fast_vias"], got["no_speed"]) == (2, 2)
    assert "no speed" in got["pairs"][0]["text"]
    assert "knee_ghz" not in json.loads(f.read_text())["pairs"][0]


@pytest.mark.parametrize("board,cons,why", [
    ({"dy": 3.0}, {}, "no via of its partner"),
    ({"pad_n": 0.6}, {}, "differ in size"),
    ({"first": "In1.Cu", "second": "In2.Cu"}, {}, "neither end"),
    ({}, {"impedance_ohm": None}, "no impedance_ohm"),
])
def test_left_out_with_its_reason(monkeypatch, tmp_path, board, cons, why):
    f = _model(monkeypatch, tmp_path, DIP)
    got = check_via_stubs.check(_board(tmp_path / "b.kicad_pcb", **board), {"diff_pairs": [{**PAIR, **cons}]})[1]
    got = got["via_pairs"]
    assert got["pairs"] == [] and got["left_out"] and all(why in x["why"] for x in got["left_out"])
    assert not f.exists()                # nothing to ask, so the model never starts


def test_switched_off_the_report_is_as_before(monkeypatch, tmp_path):
    pcb, cons = _board(tmp_path / "b.kicad_pcb"), {"diff_pairs": [{**PAIR, "data_rate_mbps": 25000}]}
    vios, facts = check_via_stubs.check(pcb, cons)
    assert vios and "via_pairs" not in facts
    _model(monkeypatch, tmp_path, DIP)
    vios2, facts2 = check_via_stubs.check(pcb, cons)
    assert facts2.pop("via_pairs")["pairs"]
    assert facts2.pop("via_singles") == {"vias": [], "left_out": []}       # both vias are the pair's
    assert (vios2, facts2) == (vios, facts)


@pytest.mark.parametrize("body,why", [
    ("sys.exit('limits.json was made for another fit')", "exit 1: limits.json was made for another fit"),
    ("print('hello')", "not what pairvia.py describes"),
    ("print('[1]')", "not what pairvia.py describes"),
    ("out([{'band': 'dip'}])", "not what pairvia.py describes"),
    ("out([])", "answered 0 pairs of 1"),
    ("time.sleep(20)", "no answer in 1 s"),
])
def test_a_broken_model_never_fails_a_board(monkeypatch, tmp_path, body, why):
    pcb, cons = _board(tmp_path / "b.kicad_pcb"), {"diff_pairs": [PAIR]}
    vios, _ = check_via_stubs.check(pcb, cons)
    _model(monkeypatch, tmp_path, body)
    monkeypatch.setattr(pairvia.note, "__defaults__", (1 if "sleep" in body else 30,))
    vios2, facts = check_via_stubs.check(pcb, cons)
    assert vios2 == vios
    assert why in facts["via_pairs"]["error"] and facts["via_pairs"]["pairs"] == []


def test_a_command_that_is_not_there(monkeypatch, tmp_path):
    monkeypatch.setenv(pairvia.ENV, str(tmp_path / "nothing"))
    got = check_via_stubs.check(_board(tmp_path / "b.kicad_pcb"), {"diff_pairs": [PAIR]})[1]["via_pairs"]
    assert "did not start" in got["error"]


def test_mates_are_nearest_first_and_used_once():
    class V:
        def __init__(self, x):
            self.at = (x, 0.0)
    def row(x, used=("F.Cu", "In1.Cu")):
        return V(x), list(used), {}
    p, n = [row(0.0), row(1.0)], [row(1.2), row(2.9), row(0.5, ("F.Cu", "B.Cu"))]
    two, alone = pairvia.mates(p, n)
    assert [(a[0].at[0], b[0].at[0]) for a, b in two] == [(1.0, 1.2)]      # 0.0 to 2.9 is too far
    assert sorted(r[0].at[0] for r in alone) == [0.0, 0.5, 2.9]

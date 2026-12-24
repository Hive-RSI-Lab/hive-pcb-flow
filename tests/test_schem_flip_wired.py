"""A transistor drawn against the current on an already wired sheet is turned
over where it stands, on the site's copy only."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "tests"))

import schem_layout as sl  # noqa: E402
import schem_lint as lint  # noqa: E402
import schlib  # noqa: E402

KICAD = pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")


def _switch(tmp_path: Path, extra: str = "", turn: int = 0) -> Path:
    """hc-power's Q31: a P switch as the library draws it, so its supply hangs
    under it and the load it feeds is a name above."""
    s = schlib.Sheet("sw")
    s.add_component("Device:Q_PMOS", "Q1", "AO3401A", (127.0, 101.6), rotation=turn)
    s.wire_pins("Q1", {"G": "EN_N", "S": "+5V", "D": "OUT"})
    s.add_component("Device:R", "R1", "10k", (76.2, 101.6))
    s.wire_pins("R1", {"1": "OUT", "2": "GND"})
    s.add_component("Device:R", "R2", "10k", (177.8, 101.6))
    s.wire_pins("R2", {"1": "+5V", "2": "EN_N"})
    s.power_flag("GND", (25.4, 152.4), sym="power:GND")
    s.power_flag("+5V", (50.8, 152.4), sym="power:+5V")
    path = s.save(tmp_path, readable=False)
    if extra:
        text = path.read_text(encoding="utf-8").rstrip()
        path.write_text(text[:-1] + extra + "\n)\n", encoding="utf-8")
    return path


def _q(path: Path) -> sl.Sym:
    return next(s for s in sl.Sheet(path).syms if s.ref == "Q1")


def _pin(path: Path, role: str) -> tuple[float, float]:
    q = _q(path)
    return q.pin_page(sl.q_pins(q)[role][0])


def _wire(*pts) -> str:
    xy = " ".join(f"(xy {sl.fmt(x)} {sl.fmt(y)})" for x, y in pts)
    return f'(wire (pts {xy}) (stroke (width 0) (type default)) (uuid "0a0a0a0a-0000-4000-8000-00000000000{len(pts)}"))'


@KICAD
def test_a_wired_p_switch_is_turned_over_with_its_supply_and_load(tmp_path):
    path = _switch(tmp_path)
    before, gate = sl.netlist(path), _pin(path, "ctl")
    src, drn = _pin(path, "src"), _pin(path, "drn")
    assert sl.q_against(_q(path))
    assert sl._flip_wired_parts(path, path, before) == ["Q1"]
    assert sl.q_upright(_q(path)) is True
    assert _pin(path, "ctl") == pytest.approx(gate)
    assert _pin(path, "src") == pytest.approx(drn) and _pin(path, "drn") == pytest.approx(src)
    assert sl.netlist(path) == before
    # the supply arrow points up over the part, the load's name reads down
    mark = min((s for s in sl.Sheet(path).syms if s.is_power and s.value == "+5V"),
               key=lambda s: abs(s.at[0] - src[0]) + abs(s.at[1] - drn[1]))
    assert mark.at[1] < drn[1] and mark.at[2] % 360 == 0
    # and a second go finds nothing to turn
    assert sl._flip_wired_parts(path, path, before) == []


@KICAD
def test_a_turn_that_makes_any_flaw_count_worse_is_undone(tmp_path, monkeypatch):
    path = _switch(tmp_path)
    was = path.read_text(encoding="utf-8")
    worse = {"text_wire": 1, "not_upright": 0}  # on the plain try and on the tucked one
    counts = iter([{"text_wire": 0, "not_upright": 1}, worse, worse])
    monkeypatch.setattr(sl, "_measure", lambda *a: next(counts))
    assert sl._flip_wired_parts(path, path, sl.netlist(path)) == []
    assert path.read_text(encoding="utf-8") == was


@KICAD
def test_a_name_whose_tail_would_point_at_the_wire_below_is_pulled_in(tmp_path, monkeypatch):
    # electrometer's Q111: K1_COIL hangs on a bent stub, and turned over its
    # tail stood in line with the gate's wire, so the second try drops the tail
    path = _switch(tmp_path)
    x, y = _pin(path, "drn")
    text = path.read_text(encoding="utf-8")
    own = f"(at {sl.fmt(x)} {sl.fmt(y - 2.54)} 90)"
    assert text.count(own) == 1
    text = text.replace(own, f"(at {sl.fmt(x + 2.54)} {sl.fmt(y - 2.54)} 0)").rstrip()
    path.write_text(text[:-1] + _wire((x, y - 2.54), (x + 2.54, y - 2.54)) + "\n)\n",
                    encoding="utf-8")
    before, low = sl.netlist(path), _pin(path, "src")
    counts = iter([{"gap_wires": 0}, {"gap_wires": 1}, {"gap_wires": 0}])
    monkeypatch.setattr(sl, "_measure", lambda *a: next(counts))
    assert sl._flip_wired_parts(path, path, before) == ["Q1"]
    assert sl.netlist(path) == before
    text = path.read_text(encoding="utf-8")
    assert f"(at {sl.fmt(low[0] + 2.54)} {sl.fmt(low[1])} 0)" in text
    assert not [w for w in sl.Sheet(path).wires if w[:2] == w[2:]]


@KICAD
def test_a_turn_that_moves_a_net_is_undone(tmp_path, monkeypatch):
    path = _switch(tmp_path)
    was = path.read_text(encoding="utf-8")
    monkeypatch.setattr(sl, "_measure", lambda *a: {"text_wire": 0})
    monkeypatch.setattr(sl, "diff_netlists", lambda *a: ["OUT"])
    assert sl._flip_wired_parts(path, path, {}) == []
    assert path.read_text(encoding="utf-8") == was


def test_a_part_wired_to_another_part_is_left(tmp_path):
    # its drain runs to a resistor's pin: turning Q1 would tear that wire off
    path = _switch(tmp_path)
    r1 = next(s for s in sl.Sheet(path).syms if s.ref == "R1")
    a, b = _pin(path, "drn"), r1.pin_page(r1.visible_pins()[0])
    path = _switch(tmp_path, _wire(b, (a[0], b[1])) + _wire(a, (a[0], b[1]), (a[0], b[1])))
    assert sl._flip_edits(path, _q(path)) is None


def test_a_part_whose_gate_would_move_is_left(tmp_path):
    # lying on its side it has no up to be turned to
    path = _switch(tmp_path, turn=90)
    assert sl._flip_edits(path, _q(path)) is None


def test_what_hangs_on_a_stub_is_mirrored_and_still_reads():
    lab = '(label "OUT" (at 50 20 90) (effects (font (size 1.27 1.27)) (justify left bottom)))'
    got = sl._mirrored_form(lab, "label", 30)
    assert "(at 50 40 270)" in got and re.search(r"\(justify right\b", got)
    side = '(hierarchical_label "K1" (shape input) (at 50 20 0) (effects (justify left)))'
    assert sl._mirrored_form(side, "hierarchical_label", 30) == side.replace("50 20", "50 40")
    sym = '(symbol (lib_id "power:VCC") (at 50 40 180) (property "Value" "VCC" (at 50 45 0)))'
    assert sl._mirrored_form(sym, "symbol", 30) == \
        '(symbol (lib_id "power:VCC") (at 50 20 0) (property "Value" "VCC" (at 50 15 0)))'
    # one that pointed back at the part goes across without turning
    assert sl._mirrored_form(sym, "symbol", 30, slide=True) == \
        '(symbol (lib_id "power:VCC") (at 50 20 180) (property "Value" "VCC" (at 50 25 0)))'
    assert sl._mirrored_form("(wire (pts (xy 1 25) (xy 1 20)))", "wire", 30) == \
        "(wire (pts (xy 1 35) (xy 1 40)))"


@KICAD
def test_the_board_itself_keeps_its_drawing(tmp_path, monkeypatch):
    # the site's copy is turned, the source never is
    monkeypatch.setattr(sl.Sheet, "hand_drawn", lambda self: True)
    path = _switch(tmp_path / "b")
    was = path.read_text(encoding="utf-8")
    report, code = sl.run(path)
    assert code == 0 and "turned_upright" not in report["sheets"][path.name]
    assert sl.q_against(_q(path))
    report, code = sl.run(path, out_dir=tmp_path / "view")
    assert code == 0, report
    assert report["sheets"][path.name]["turned_upright"] == ["Q1"]
    assert not sl.q_against(_q(tmp_path / "view" / path.name))
    assert path.read_text(encoding="utf-8") == was
    assert lint.measure(tmp_path / "view" / path.name, sl._cli())["not_upright"] == 0

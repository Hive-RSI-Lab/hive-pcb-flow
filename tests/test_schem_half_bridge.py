"""A half-bridge is drawn as one: the high side over the low side, wired."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "tests"))

import schem_layout as sl  # noqa: E402
from test_schem_power_path import _box, _drawn, _joined, _saved  # noqa: E402

R, C = "Device:R", "Device:C"
SIDES = (["4:G", "3:S", "2:S", "1:S"], ["8:D", "7:D", "6:D", "5:D"])


def _fet(gate: str, src: str, drn: str, lib: str = "pw:NFET") -> tuple:
    return (lib, "NFET", {"4": gate, **dict.fromkeys("321", src), **dict.fromkeys("8765", drn)})


def _phase(x: str, q: int, lib: str = "pw:NFET") -> dict:
    """One half-bridge: two transistors, their gate parts and a shunt."""
    hi, lo = f"Q{q}", f"Q{q + 1}"
    return {hi: _fet(f"GH{x}_G", f"PHASE_{x}", "+24V", lib),
            lo: _fet(f"GL{x}_G", f"LS_{x}", f"PHASE_{x}", lib),
            f"R{q}": (R, "10", {"1": f"GH{x}", "2": f"GH{x}_G"}),
            f"R{q + 1}": (R, "10", {"1": f"GL{x}", "2": f"GL{x}_G"}),
            f"R{q + 100}": (R, "100k", {"1": f"GH{x}_G", "2": f"PHASE_{x}"}),
            f"R{q + 101}": (R, "100k", {"1": f"GL{x}_G", "2": f"LS_{x}"}),
            f"R{q + 200}": (R, "5m", {"1": f"LS_{x}", "2": "GND"})}


def _driver(tmp_path: Path, phases: str = "AB", change: dict | None = None,
            sides: tuple = SIDES, lib: str = "pw:NFET") -> Path:
    parts = {
        "C1": (C, "100u", {"1": "+24V", "2": "GND"}), "C2": (C, "100n", {"1": "+24V", "2": "GND"})}
    pins = {}
    for i, x in enumerate(phases):
        parts |= _phase(x, 1 + 2 * i, lib)
        pins |= {str(3 * i + 1): f"GH{x}", str(3 * i + 2): f"GL{x}", str(3 * i + 3): f"PHASE_{x}"}
    parts["J1"] = (f"Connector_Generic:Conn_01x{len(pins):02d}", "DRV", pins)
    return _saved(tmp_path, [_box(lib.split(":")[1] if lib.startswith("pw:") else "NFET", sides)], {**parts, **(change or {})}, ("+24V", "GND"))


def _stacked(sheet: sl.Sheet, hi: str, lo: str) -> bool:
    """The high side stands over the low side, its source wired to that drain."""
    at = {s.ref: s for s in sheet.syms}
    s, d = (at[r].pin_page(sl.q_pins(at[r])[k][0]) for r, k in ((hi, "src"), (lo, "drn")))
    return at[hi].at[0] == at[lo].at[0] and at[hi].at[1] < at[lo].at[1] and _joined(sheet, s, d)


def test_the_boxes_are_drawn_as_transistors_on_the_same_nets(tmp_path):
    path = _driver(tmp_path)
    was = sl.netlist(path)
    assert not any(sl.q_pins(s) for s in sl.Sheet(path).syms if s.ref == "Q1")
    assert sl._draw_box_fets(path) == ["Q1", "Q2", "Q3", "Q4"]
    assert sl.netlist(path) == was
    sheet = sl.Sheet(path)
    q = next(s for s in sheet.syms if s.ref == "Q1")
    # one drain and one source to look at, every pin still there
    assert len(q.pins) == 8 and len(q.visible_pins()) == 3


@pytest.mark.parametrize("phases", ["A", "AB", "ABC"])
def test_each_pair_is_stacked_and_wired(tmp_path, phases):
    path = _driver(tmp_path, phases)
    sl._draw_box_fets(path)
    was = sl._partition(sl.Sheet(path)).keys()
    _out, new = _drawn(path, tmp_path)
    assert [x for i, x in enumerate(phases) if not _stacked(new, f"Q{2 * i + 1}", f"Q{2 * i + 2}")] == []
    assert sl._partition(new).keys() == was
    xs = [next(s for s in new.syms if s.ref == f"Q{2 * i + 1}").at[0] for i in range(len(phases))]
    assert xs == sorted(set(xs))


def test_without_the_rule_the_pairs_are_cut(tmp_path, monkeypatch):
    path = _driver(tmp_path)
    sl._draw_box_fets(path)
    monkeypatch.setattr(sl, "_layout_bridge", lambda *_a: None)
    assert not _stacked(_drawn(path, tmp_path)[1], "Q1", "Q2")


def test_each_phase_has_its_title(tmp_path):
    path = _driver(tmp_path)
    sl._draw_box_fets(path)
    titles = {t for t, _own in sl._block_titles(_drawn(path, tmp_path)[1])}
    assert {"Phase A", "Phase B", "Bus capacitors"} <= titles


@pytest.mark.parametrize("change", [
    {"Q2": None, "Q4": None},                                       # high sides alone
    {"Q1": None, "Q3": None},                                       # low sides alone
    {"Q1": ("pw:NFET", "NFET", {"4": "GHA_G", "3": "PHASE_A", "2": "PHASE_A", "1": "OTHER",
                                **dict.fromkeys("8765", "+24V")})},  # a source pin elsewhere
    {"U9": ("pw:NFET", "NFET", {"4": "GHA"})},                      # the box used as a chip too
], ids=["high", "low", "split-source", "not-a-q"])
def test_other_boxes_stay_boxes(tmp_path, change):
    path = _driver(tmp_path, change=change)
    was = path.read_text(encoding="utf-8")
    assert sl._draw_box_fets(path) == []
    assert path.read_text(encoding="utf-8") == was


def test_a_box_with_a_pin_that_is_no_gate_source_or_drain_stays(tmp_path):
    # a name of its own: the symbol cache is by name and outlives a test
    path = _driver(tmp_path, sides=(["4:G", "3:S", "2:S", "1:EN"], SIDES[1]), lib="pw:ENFET")
    assert sl._draw_box_fets(path) == []


def _site(path: Path, monkeypatch, erc=lambda _drawn: 0, refuse: bool = False) -> dict:
    """The site's redraw without its clean-up passes: which drawing it keeps."""
    def drawn():
        return any(sl.q_pins(s) for s in sl.Sheet(path).syms if s.ref == "Q1")

    def whole(p, _top, before, base, _site):
        if refuse and drawn():
            raise sl.LayoutError("no")
        p.write_text(sl.redraw(sl.Sheet(p), crossless=True)[0], encoding="utf-8")
        assert sl.netlist(p) == before
        return {}, base
    monkeypatch.setattr(sl, "_redraw_once_whole", whole)
    monkeypatch.setattr(sl, "erc_errors", lambda _top: erc(drawn()))
    rep, _base = sl._redraw_sheet(path, path, sl.netlist(path), 1, True)
    return {**rep, "drawn": drawn()}


def test_a_sites_copy_gets_the_transistors(tmp_path, monkeypatch):
    path = _driver(tmp_path, "A")
    assert _site(path, monkeypatch) == {"fets_drawn": ["Q1", "Q2"], "drawn": True}
    assert _stacked(sl.Sheet(path), "Q1", "Q2")


@pytest.mark.parametrize("why, how", [("LayoutError: no", {"refuse": True}),
                                      ("ERC", {"erc": lambda drawn: 1 if drawn else 0})])
def test_a_worse_drawing_goes_back_to_the_boxes(tmp_path, monkeypatch, why, how):
    path = _driver(tmp_path, "A")
    was = sl.netlist(path)
    assert _site(path, monkeypatch, **how) == {"fets_refused": why, "drawn": False}
    assert sl.netlist(path) == was

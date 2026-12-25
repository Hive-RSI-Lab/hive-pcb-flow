"""schem_layout: the redraw a person can read, and the gate that keeps it honest."""
from __future__ import annotations

import math
import re
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import schem_layout as sl  # noqa: E402
import schlib  # noqa: E402


def _board(tmp_path: Path) -> Path:
    """A regulator-and-divider sheet in the stub-and-label form the generators
    write: U1 with two decouplers, a divider on FB, a series part to a connector."""
    s = schlib.Sheet("demo")
    s.add_component("Regulator_Linear:AMS1117-3.3", "U1", "AMS1117-3.3", (101.6, 76.2))
    s.wire_pins("U1", {"1": "GND", "2": "+3V3", "3": "+5V"})
    s.add_component("Device:C", "C1", "100n", (50.8, 50.8))
    s.wire_pins("C1", {"1": "+5V", "2": "GND"})
    s.add_component("Device:C", "C2", "10u", (63.5, 50.8))
    s.wire_pins("C2", {"1": "+3V3", "2": "GND"})
    s.add_component("Connector:Conn_01x03_Pin", "J1", "OUT", (152.4, 50.8))
    s.wire_pins("J1", {"1": "SIG", "2": "TAP", "3": "GND"})
    s.add_component("Device:R", "R1", "10k", (50.8, 101.6))
    s.wire_pins("R1", {"1": "SIG", "2": "TAP"})
    s.add_component("Device:R", "R2", "4k7", (63.5, 101.6))
    s.wire_pins("R2", {"1": "TAP", "2": "GND"})
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    s.power_flag("+5V", (50.8, 127.0), sym="power:+5V")
    s.power_flag("+3V3", (76.2, 127.0), sym="power:+3V3", flag=False)
    return s.save(tmp_path, readable=False)


def _uuids(path: Path) -> dict[str, str]:
    sheet = sl.Sheet(path)
    return {s.ref: s.uuid for s in sheet.syms if not s.is_power}


def test_redraw_keeps_connectivity_and_draws_wires(tmp_path):
    path = _board(tmp_path)
    old = sl.Sheet(path)
    assert not old.hand_drawn()
    text, report, _ = sl.redraw(old)      # redraw self-checks the partition
    assert report["wired_nets"] >= 1
    out = tmp_path / "out.kicad_sch"
    out.write_text(text, encoding="utf-8")
    new = sl.Sheet(out)
    assert sl._partition(old).keys() == sl._partition(new).keys()
    assert {s.ref: s.uuid for s in old.syms if not s.is_power} == \
        {s.ref: s.uuid for s in new.syms if not s.is_power}
    # R1 and R2 share TAP through a real wire now, not two labels
    assert new.hand_drawn() or len(new.wires) > len(sl.sr._kids(new.root, "label"))


def test_only_reference_and_value_show(tmp_path):
    path = _board(tmp_path)
    s = schlib.Sheet("x")   # the same symbols, with a loud extra field
    s.add_component("Device:R", "R1", "1k", (50.8, 50.8), fields={"MPN": "LOUD-PART"})
    s.wire_pins("R1", {"1": "A", "2": "B"})
    s.add_component("Device:R", "R2", "1k", (76.2, 50.8))
    s.wire_pins("R2", {"1": "B", "2": "A"})
    p = s.save(tmp_path / "x", readable=False)
    text, _r, _b = sl.redraw(sl.Sheet(p))
    m = re.search(r'\(property "MPN" "LOUD-PART"[^\n]*', text)
    assert m and "(hide yes)" in m.group(0)
    assert path.exists()


def test_two_nets_never_share_a_wire_end(tmp_path):
    """Every wire end, pin and label of one net is off every wire of another:
    re-reading the redraw gives each net back alone."""
    old = sl.Sheet(_board(tmp_path))
    text, _r, _b = sl.redraw(old)
    out = tmp_path / "out.kicad_sch"
    out.write_text(text, encoding="utf-8")
    nets = sl.Sheet(out).nets
    ground = [n for n in nets if n.ground]
    assert len(ground) == 1
    assert not any(n.ground and {"SIG", "TAP"} & set(n.names()) for n in nets)


def test_a_changed_netlist_leaves_the_sheet_alone(tmp_path, monkeypatch):
    path = _board(tmp_path)
    original = path.read_text(encoding="utf-8")
    calls = iter([{"A": [("R1", "1")]}, {"A": [("R1", "2")]}])
    monkeypatch.setattr(sl, "netlist", lambda _p: next(calls))
    monkeypatch.setattr(sl, "_fit", lambda _p: None)
    monkeypatch.setattr(sl, "erc_errors", lambda _p: 0)
    report, code = sl.run(path)
    assert code == 1
    assert report["sheets"][path.name]["status"] == "failed"
    assert path.read_text(encoding="utf-8") == original


def test_a_short_is_caught_before_the_gate(tmp_path):
    old = sl.Sheet(_board(tmp_path))
    text, _r, _b = sl.redraw(old)
    # plant a fault: name one of SIG's wires GND
    bad = text.replace('(label "SIG"', '(label "GND"')
    if bad == text:
        bad = text.replace('(label "TAP"', '(label "GND"')
    assert bad != text
    with pytest.raises(sl.LayoutError):
        sl._self_check(old, bad)


def test_already_wired_sheets_are_skipped(tmp_path, monkeypatch):
    path = _board(tmp_path)
    text, _r, _b = sl.redraw(sl.Sheet(path))
    path.write_text(text, encoding="utf-8")
    assert sl.Sheet(path).hand_drawn()
    monkeypatch.setattr(sl, "netlist", lambda _p: {})
    monkeypatch.setattr(sl, "erc_errors", lambda _p: 0)
    report, code = sl.run(path)
    assert code == 0
    assert report["sheets"][path.name]["status"] == "skipped"


def test_redraw_is_the_same_every_time(tmp_path):
    path = _board(tmp_path)
    a = sl.redraw(sl.Sheet(path))[0]
    b = sl.redraw(sl.Sheet(path))[0]
    assert a == b



def test_a_drawing_with_names_on_wires_is_drawn_again_without_name_room(tmp_path, monkeypatch):
    # name room can push a wire to where a late label lands; then the sheet is
    # drawn again without it and the one with fewer names on wires is kept
    path = _board(tmp_path)
    seen = []
    once = sl._redraw_once

    def fake(sheet, base, fronts, *more):
        text, rep, b = once(sheet, base, fronts, *more)
        seen.append(fronts)
        return text + ("" if fronts else "\n"), {**rep, "name_hits": 3 if fronts else 1}, b

    monkeypatch.setattr(sl, "_redraw_once", fake)
    text, rep, _b = sl.redraw(sl.Sheet(path))
    assert seen == [True, False] and rep["name_hits"] == 1 and text.endswith("\n")
    monkeypatch.setattr(sl, "_redraw_once", lambda s, b, f, *more: ("x", {"name_hits": 0}, b))
    assert sl.redraw(sl.Sheet(path))[0] == "x"
    _t, rep, _b = once(sl.Sheet(path), 9000, True)
    assert rep["name_hits"] >= 0


def test_worse_erc_restores_every_sheet(tmp_path, monkeypatch):
    path = _board(tmp_path)
    original = path.read_text(encoding="utf-8")
    monkeypatch.setattr(sl, "netlist", lambda _p: {})
    monkeypatch.setattr(sl, "_fit", lambda _p: None)
    counts = iter([0, 2])
    monkeypatch.setattr(sl, "erc_errors", lambda _p: next(counts))
    report, code = sl.run(path)
    assert code == 1 and "restored" in report["erc"]
    assert path.read_text(encoding="utf-8") == original


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_kicad_agrees_the_netlist_is_unchanged(tmp_path):
    path = _board(tmp_path)
    before = sl.netlist(path)
    report, code = sl.run(path)
    assert code == 0, report
    assert report["sheets"][path.name]["status"] == "redrawn"
    assert sl.netlist(path) == before


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_hier_fixture_redraws_clean(tmp_path):
    src = ROOT / "tests" / "s7_regen" / "hierdemo"
    tops = list(src.rglob("*.kicad_pro"))
    if not tops:
        pytest.skip("no built hierdemo")
    d = tmp_path / "h"
    shutil.copytree(tops[0].parent, d)
    top = d / (tops[0].stem + ".kicad_sch")
    before = sl.netlist(top)
    _report, code = sl.run(top)
    assert code == 0
    assert sl.netlist(top) == before


def test_stubs_and_wires_keep_a_pin_pitch_apart():
    import schem_lint as sl_
    # 1.27 apart, running side by side: flagged; a pin pitch apart, or only
    # stepping past an end, isn't
    a = (0.0, 0.0, 10.0, 0.0)
    assert sl_.close_wires([a, (0.0, 1.27, 10.0, 1.27)])
    assert not sl_.close_wires([a, (0.0, 2.54, 10.0, 2.54)])
    assert not sl_.close_wires([a, (10.0, 1.27, 20.0, 1.27)])


def test_a_level_and_an_upright_wire_that_cross_are_flagged():
    import schem_lint as sl_
    # pd-trigger: ZBIAS ran level through D5_A's riser, neither ending on the other
    level, up = (0.0, 5.0, 10.0, 5.0), (4.0, 0.0, 4.0, 10.0)
    assert len(sl_.wire_cross([level, up])) == 1
    # a riser that ends on the level wire is a tee, not a crossing
    assert not sl_.wire_cross([level, (4.0, 0.0, 4.0, 5.0)])
    # one that stops short, or meets its end, isn't either
    assert not sl_.wire_cross([level, (4.0, 0.0, 4.0, 4.0)])
    assert not sl_.wire_cross([level, (10.0, 0.0, 10.0, 10.0)])


def test_a_run_goes_round_another_wire_and_never_across_it():
    # every site pass is gated on wire_cross: a run drawn across a wire was
    # only found and barred by a round of kicad-cli calls (rf-plasma 47 s to 873 s)
    riser = {(5, y): {"v"} for y in range(0, 11)}
    run = sl._loop_route({(0, 5)}, {(10, 5)}, riser, set(), {}, set(), set(), (0, 0, 12, 12))
    assert run is not None and not set(run) & set(riser)
    assert max(c[1] for c in run) > 10          # round the riser's top end
    # a riser the whole box tall: no run, the name stays a label
    wall = {(5, y): {"v"} for y in range(0, 13)}
    assert sl._loop_route({(0, 5)}, {(10, 5)}, wall, set(), {}, set(), set(), (0, 0, 12, 12)) is None


def test_redrawn_board_has_no_close_wires_or_text_on_text(tmp_path):
    import schem_lint as sl_
    top = _board(tmp_path)
    assert sl.run(top)[1] == 0
    res = sl_.measure(top, sl._cli())
    assert res["close_wires"] == 0, res["examples"]["close_wires"]
    assert res["text_text"] == 0, res["examples"]["text_text"]


def _label_spot_with(*paths):
    dr = sl.Drawing(None, 0)
    net = sl.Net(1)
    for cells in paths:
        dr.add_path(net, cells)
    return sl._label_spot(dr, net, "LED_K")


def test_a_label_on_a_level_wire_stays_off_a_wire_rising_through_it():
    level = [(x, 10) for x in range(10, 13)]
    assert _label_spot_with(level) == (10, 10)
    assert _label_spot_with(level, [(12, 9), (12, 10)]) is None
    # one rising from the label's own anchor only meets the end of the text
    assert _label_spot_with(level, [(10, 9), (10, 10)]) == (10, 10)


def test_a_label_on_a_level_wire_checks_every_column_its_text_reaches():
    # ADC_REFOUT is drawn 11.8 mm long: past nine columns' centres into the
    # tenth, where precision-daq's riser crossed its last letters
    name = "ADC_REFOUT"
    end = sl.label_text_box(name, sl.pos((10, 10)), "left", False)[2]
    last = max(i for i in range(30) if sl.pos((10 + i, 10))[0] < end)
    dr = sl.Drawing(None, 0)
    net, other = sl.Net(1), sl.Net(2)
    dr.add_path(net, [(10, 10), (11, 10)])
    assert sl._label_spot(dr, net, name) == (10, 10)
    dr.add_path(other, [(10 + last, 5), (10 + last, 9)])
    assert sl._label_spot(dr, net, name) is None


@pytest.mark.parametrize("x0, clear", [(15.5, True), (15.1, False), (14.0, False)])
def test_a_label_on_a_level_wire_stays_off_a_body_just_past_its_cells(x0, clear):
    # "SW" at (10, 10) is drawn out to 15.31 mm: lipo-boost's coil started
    # inside that, past the two cells the word was given
    dr = sl.Drawing(None, 0)
    net = sl.Net(1)
    dr.add_path(net, [(10, 10), (11, 10)])
    dr.block_box((x0, 9.0, x0 + 3.0, 14.0), "body")
    assert sl._label_spot(dr, net, "SW") == ((10, 10) if clear else None)


def test_a_part_text_goes_round_what_is_already_there():
    box = sl.Boxes()
    box.add((0.0, 0.0, 10.0, 2.0))
    assert box.hits((1.0, 0.5, 2.0, 1.5)) > 0
    assert box.hits((1.0, 5.0, 2.0, 6.0)) == 0


def _fets(tmp_path: Path) -> Path:
    """A low-side N switch turned upside down, a high-side P switch as the
    library draws it (drain up, so upside down too), and an N switch upright."""
    s = schlib.Sheet("fets")
    s.add_component("Device:Q_NMOS", "Q1", "2N7002", (76.2, 76.2), rotation=180)
    s.wire_pins("Q1", {"G": "DRV", "S": "GND", "D": "LOAD"})
    s.add_component("Device:Q_PMOS", "Q2", "AO3401", (127.0, 76.2))
    s.wire_pins("Q2", {"G": "EN_N", "S": "+5V", "D": "OUT"})
    s.add_component("Device:Q_NMOS", "Q3", "2N7002", (177.8, 76.2))
    s.wire_pins("Q3", {"G": "DRV2", "S": "GND", "D": "LOAD2"})
    s.add_component("Device:R", "R1", "10k", (76.2, 127.0))
    s.wire_pins("R1", {"1": "LOAD", "2": "+5V"})
    s.add_component("Device:R", "R2", "10k", (127.0, 127.0))
    s.wire_pins("R2", {"1": "OUT", "2": "GND"})
    s.add_component("Device:R", "R3", "10k", (177.8, 127.0))
    s.wire_pins("R3", {"1": "LOAD2", "2": "+5V"})
    s.power_flag("GND", (25.4, 152.4), sym="power:GND")
    s.power_flag("+5V", (50.8, 152.4), sym="power:+5V")
    return s.save(tmp_path, readable=False)


def test_transistors_are_drawn_upright(tmp_path):
    path = _fets(tmp_path)
    old = sl.Sheet(path)
    q = {s.ref: s for s in old.syms if s.ref.startswith("Q")}
    assert sl.q_upright(q["Q1"], q["Q1"].at) is False
    assert sl.q_upright(q["Q2"], q["Q2"].at) is False
    assert sl.q_upright(q["Q3"], q["Q3"].at) is True
    text, _report, _ = sl.redraw(old)    # self-checks the partition
    out = tmp_path / "out.kicad_sch"
    out.write_text(text, encoding="utf-8")
    new = {s.ref: s for s in sl.Sheet(out).syms if s.ref.startswith("Q")}
    for ref in ("Q1", "Q2", "Q3"):
        assert sl.q_upright(new[ref], new[ref].at) is True, ref
        gate = sl.q_pins(new[ref])["ctl"][0]
        assert new[ref].pin_out(gate, new[ref].at) == (-1, 0), ref   # gate still on the left
    assert new["Q2"].mirror == "x"       # a P part comes upright by a flip, not a half turn
    # one already upright keeps its turn and flip
    assert new["Q3"].at[2] == q["Q3"].at[2] and new["Q3"].mirror == q["Q3"].mirror


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_kicad_agrees_a_flipped_transistor_keeps_its_nets(tmp_path):
    path = _fets(tmp_path)
    before = sl.netlist(path)
    report, code = sl.run(path)
    assert code == 0, report
    assert report["sheets"][path.name]["status"] == "redrawn"
    assert sl.netlist(path) == before


def test_only_transistors_are_judged(tmp_path):
    sheet = sl.Sheet(_fets(tmp_path))
    r1 = next(s for s in sheet.syms if s.ref == "R1")
    assert sl.q_pins(r1) is None and sl.q_upright(r1, r1.at) is None


def _type3_pdf(path: Path, order: str) -> Path:
    """A one-page PDF in kicad-cli's shape: a Type 3 font whose glyph codes
    follow `order` (first use), then "AB" drawn at (100, 700) in it."""
    glyph = {"A": (600, "0 0 500 700"), "B": (1200, "0 -200 1100 900")}
    names = " ".join(f"/g{i + 1}" for i in range(len(order)))
    widths = " ".join(str(glyph[c][0]) for c in order)
    procs = " ".join(f"/g{i + 1} {7 + i} 0 R" for i in range(len(order)))
    cmap = "".join(f"<{i + 1:02X}> <{ord(c):04X}>\n" for i, c in enumerate(order))
    cmap = f"begincmap\n{len(order)} beginbfchar\n{cmap}endbfchar\nendcmap"
    codes = "".join(f"\\{order.index(c) + 1:03o}" for c in "AB")
    page = f"q 1 0 0 1 100 700 cm BT /F1 20 Tf ({codes}) Tj ET Q"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1200 900] "
            "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
            f"<< /Type /Font /Subtype /Type3 /FontBBox [0 -200 1100 900] "
            f"/FontMatrix [0.001 0 0 0.001 0 0] /FirstChar 1 /LastChar {len(order)} "
            f"/Widths [{widths}] /Encoding << /Type /Encoding /Differences [1 {names}] >> "
            f"/CharProcs << {procs} >> /ToUnicode 6 0 R >>",
            f"<< /Length {len(page)} >>\nstream\n{page}\nendstream",
            f"<< /Length {len(cmap)} >>\nstream\n{cmap}\nendstream"]
    for c in order:
        d = f"{glyph[c][0]} 0 {glyph[c][1]} d1 0 0 m 10 10 l S"
        objs.append(f"<< /Length {len(d)} >>\nstream\n{d}\nendstream")
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offs).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(out)
    return path


def test_a_words_box_is_its_ink_whatever_order_the_font_subset_took(tmp_path):
    # poppler sized a Type 3 font from its first glyph's width, so the same
    # word got a taller box when another glyph came first in the subset
    import schem_lint as sl_
    sl_.FRAME, frame = 0.0, sl_.FRAME
    try:
        a = sl_.words(_type3_pdf(tmp_path / "a.pdf", "AB"))
        b = sl_.words(_type3_pdf(tmp_path / "b.pdf", "BA"))
    finally:
        sl_.FRAME = frame
    assert [w[4] for w in a] == ["AB"]
    assert a == b
    mm = 25.4 / 72
    x0, y0, x1, y1, _ = a[0]
    # A's ink starts at the origin; B's runs from 4 pt below the baseline to
    # 18 pt above, at 20 pt: x from 100, B starting one A-advance (12 pt) on
    assert (round(x0 / mm, 3), round(x1 / mm, 3)) == (100.0, 112 + 22.0)
    assert (round(900 - y1 / mm, 3), round(900 - y0 / mm, 3)) == (700 - 4.0, 700 + 18.0)


def test_a_port_name_is_not_laid_along_its_own_wire():
    # a port name is drawn in line with its stub, so on a wire its own net
    # already has the line runs through the letters; a label reads above it
    dr = sl.Drawing(None, 0)
    net, other = sl.Net(1), sl.Net(2)
    dr.add_path(net, [(x, 10) for x in range(10, 30)])
    on = sl._name_box("hierarchical_label", "USB_DM", sl.pos((12, 10)), (1, 0))
    off = sl._name_box("hierarchical_label", "USB_DM", sl.pos((12, 20)), (1, 0))
    assert sl._on_own_wire(dr, net, "hierarchical_label", on) > 0
    assert sl._on_own_wire(dr, net, "global_label", on) > 0
    assert sl._on_own_wire(dr, net, "hierarchical_label", off) == 0
    assert sl._on_own_wire(dr, net, "label", on) == 0
    # another net's wire is text_hits' business, not this count
    assert sl._on_own_wire(dr, other, "hierarchical_label", on) == 0


def test_a_stub_does_not_run_one_pitch_from_its_own_wire():
    dr = sl.Drawing(None, 0)
    net, other = sl.Net(1), sl.Net(2)
    dr.add_path(net, [(x, 11) for x in range(10, 30)])
    assert sl._beside_own(dr, net, (12, 10), (1, 0))
    assert not sl._beside_own(dr, net, (12, 8), (1, 0))
    assert not sl._beside_own(dr, other, (12, 10), (1, 0))
    # a level wire one row off a vertical stub isn't beside it
    assert not sl._beside_own(dr, net, (12, 10), (0, 1))



def test_a_wire_keeps_out_of_another_pins_name_room():
    # a net routed through the cells out from another net's pin leaves that
    # pin no room for a name if it ends up labelled: the name lands on the wire
    for room in ([(0, y) for y in range(1, 10)], [(x, 0) for x in range(1, 10)]):
        dr = sl.Drawing(None, 0)
        for c in room:
            dr.fronts[c] = 2
        path, _cr = sl._route(dr, sl.Net(1), {(0, 0)}, (10, 10), (-5, -5, 20, 20), 1000, 0)
        assert not set(path) & set(room)
        # its own pin's room costs it nothing
        dr.fronts = {c: 1 for c in room}
        path, _cr = sl._route(dr, sl.Net(1), {(0, 0)}, (10, 10), (-5, -5, 20, 20), 1000, 0)
        assert len(path) == 21


def test_a_wire_goes_round_a_row_of_name_rooms_not_under_it():
    # ultra-front: a wire ran straight under LED_R/G/B's and LCD_RST's name
    # rooms because a short detour cost more than crossing them; once those
    # pins were labelled their names sat on the wire
    def route(band):
        dr = sl.Drawing(None, 0)
        for x in band:
            dr.fronts[(x, 0)] = 2
        path, _cr = sl._route(dr, sl.Net(1), {(0, 0)}, (20, 0), (-5, -5, 25, 5), 1000, 0)
        return path
    # going round costs two bends and two cells: 14, against 6 cells of room
    row = range(7, 13)
    path = route(row)
    assert not {(x, 0) for x in row} & set(path)
    # a short stretch of room is still crossed: going round costs more
    short = range(8, 12)
    path = route(short)
    assert {(x, 0) for x in short} <= set(path)
    assert len(path) == 21
    # nothing in the way: straight across
    assert len(route([])) == 21



def test_a_wire_crossing_a_column_of_level_names_goes_round():
    # rf-plasma ctrl: CTRL_EN_C looped round four cells off its pins, across
    # the name rooms of HW_RF_EN and CTRL_EN_B; at the plain room cost the
    # straight run was cheaper than going round, and both names sat on it
    def route(level):
        dr = sl.Drawing(None, 0)
        lv = {}
        for y in range(1, 6):
            for x in range(4, 10):
                dr.fronts[(x, y)] = 2
                if level is not None:
                    lv[(x, y)] = level
        dr.front_level = lv
        path, _cr = sl._route(dr, sl.Net(1), {(5, 0)}, (5, 6), (-5, -5, 20, 20), 1000, 0)
        return {c for c in path if 1 <= c[1] <= 5 and 4 <= c[0] <= 9}
    # names read level: an upright wire would cut each one, so it goes round
    assert route(True) == set()
    # names read upright: the same wire runs along them, as before
    assert route(False) == {(5, y) for y in range(1, 6)}
    # room with no reading given costs what it did
    assert route(None) == {(5, y) for y in range(1, 6)}


def test_a_name_along_a_wire_counts_once_when_drawings_are_compared():
    # rf-plasma ctrl: CTRL_ESTOP_OK lay along one wire for 11 cells and was
    # counted 11 times, so the drawing with five names across wires won
    from types import SimpleNamespace

    def net(i, nm):
        return SimpleNamespace(id=i, names=lambda: [nm])

    sheet = SimpleNamespace(nets=[net(1, "CTRL_ESTOP_OK"), net(2, "B"), net(3, "C")])
    dr = sl.Drawing(None, 0)
    at = (10 * sl.G, 10 * sl.G)
    dr.labels.append({"name": "CTRL_ESTOP_OK", "kind": "label", "at": at,
                      "ang": 0, "just": "left"})
    box = sl.label_text_box("CTRL_ESTOP_OK", at, "left", False)
    x0, x1 = math.ceil(box[0] / sl.G), math.floor(box[2] / sl.G)
    row = math.ceil(box[1] / sl.G)
    assert x1 - x0 >= 5 and row <= math.floor(box[3] / sl.G)
    for x in range(x0, x1 + 1):
        dr.hwires[(x, row)] = 2
    assert sl._name_hits(dr, sheet) == 1
    # a second net under the same name is a second hit
    dr.vwires[(x0, row)] = 3
    assert sl._name_hits(dr, sheet) == 2

def test_plain_label_leaves_the_next_pins_text_row():
    """A plain label blocks where KiCad draws its text, a row above its wire,
    not the row below: that is the text row of the next pin's name, two cells
    down. Blocked, the next name ran its stub out past it and across another
    net's upright wire (bldc-drive MCU_SWCLK under MCU_SWDIO)."""
    at = (111 * sl.G, 109 * sl.G)
    for d, just in (((-1, 0), "right"), ((1, 0), "left")):
        dr = sl.Drawing(None, 0)
        dr.label("label", "MCU_SWDIO", at, d)
        rows = {c[1] for c, v in dr.blocked.items() if v == "text"}
        assert rows and max(rows) <= 109, rows
        # the next pin's name fits where it is drawn
        nxt = (at[0], at[1] + 2 * sl.G)
        assert dr.text_hits(sl._name_box("label", "MCU_SWCLK", nxt, d), 1) == 0
        # and its own text is still kept clear
        box = sl.label_text_box("MCU_SWDIO", at, just, False)
        assert dr.text_hits(box, 1) > 0
    # a port's name is drawn on its wire, so it still blocks there
    dr = sl.Drawing(None, 0)
    dr.label("hierarchical_label", "MCU_SWDIO", at, (-1, 0))
    assert (sl.cell(at)[0] - 4, 109) in dr.blocked


def test_a_ports_name_takes_its_own_row_only():
    """A port's or global's name is one cell high, centred on its wire, so
    its edges sit on half-cell lines and a box as drawn rounded into the rows
    either side. The row below is where the next pin's plain label draws its
    text, clear of the port's; blocked, that name ran its stub out across
    another net's upright wire (iso-io's MCU_SWDIO under the USB_DP port).
    A name with an underscore inks past the edge, so it keeps those rows."""
    for row in (114, 115):          # round() goes to even: try both
        for kind in ("hierarchical_label", "global_label"):
            at = (119 * sl.G, row * sl.G)
            dr = sl.Drawing(None, 0)
            dr.label(kind, "USBDP", at, (-1, 0))
            rows = {c[1] for c, v in dr.blocked.items() if v == "text"}
            assert rows == {row}, (kind, row, rows)
            # an underscore inks past the cell's edge: a second such name a
            # row away would overlap it, so the row past the edge stays taken
            dr2 = sl.Drawing(None, 0)
            dr2.label(kind, "USB_DP", at, (-1, 0))
            rows2 = {c[1] for c, v in dr2.blocked.items() if v == "text"}
            assert rows2 == {c[1] for c in map(sl.cell, [(0, at[1] - 0.635),
                                                         (0, at[1] + 0.635)])}, (kind, row, rows2)
            # the next pin's plain label, two rows down, fits
            nxt = (at[0], at[1] + 2 * sl.G)
            box = sl.label_text_box("MCU_SWDIO", nxt, "right", False)
            assert dr.text_hits(box, 1) == 0, (kind, row)


def test_a_rails_name_takes_its_own_row_only():
    """A rail's name is one cell high, set on a row beside or below its
    pin: its edges sit on half-cell lines, and on odd rows round() put it in
    the next row as well. A label drawn there, 0.6 mm clear, counted as lying
    on it and ran its stub far out (electrometer's AIN3_F under -2V5A by
    U203). Set above the pin, its text really reaches into two rows; beside
    it, the name is lifted off its row as a label's is, into the half row
    above it."""
    import types
    proto = types.SimpleNamespace(value="-2V5A", pins=[], lib_id="power:-2V5A", geo=None)
    for row in (114, 115):          # round() goes to even: try both
        for d, want in (((1, 0), {row - 1, row}), ((-1, 0), {row - 1, row}), ((0, 1), {row + 4}),
                        ((0, -1), {row - 4, row - 3})):
            dr = sl.Drawing(None, 0)
            dr.power_clone(proto, (100 * sl.G, row * sl.G), d)
            rows = {c[1] for c, v in dr.blocked.items() if v == "text"}
            assert rows == want, (d, row, rows)
        # beside a pin pointing right, a label on the next row's wire fits
        dr = sl.Drawing(None, 0)
        dr.power_clone(proto, (100 * sl.G, row * sl.G), (1, 0))
        tx = dr.clones[0]["text"]
        box = sl.label_text_box("AIN3_F", (tx[0], (row + 2) * sl.G), "left", False)
        assert dr.text_hits(box, 1) == 0, row
        # set above or below its pin, a rail whose name has an underscore
        # keeps its edge rows (row_pad)
        dr = sl.Drawing(None, 0)
        p2 = types.SimpleNamespace(value="+3V3_A", pins=[], lib_id="power:+3V3_A", geo=None)
        dr.power_clone(p2, (100 * sl.G, row * sl.G), (0, 1))
        rows = {c[1] for c, v in dr.blocked.items() if v == "text"}
        assert rows == ({row + 4, row + 5} if row % 2 else {row + 4}), (row, rows)


def test_a_sideways_rails_name_is_lifted_off_its_row_like_a_label():
    # blinky: GND pointing right at (223.52, 161.29) had its name centred on
    # its own row; SWDIO's label on the next row down lifts its text toward
    # it, and the two inks were drawn 0.02 mm apart (about 30 boards alike)
    import types
    gnd = types.SimpleNamespace(value="GND", pins=[], lib_id="power:GND", geo=None)

    def gap(a, b):
        return max(a[1], b[1]) - min(a[3], b[3])

    for row in (127, 128):
        y = row * sl.G
        for d, just in (((1, 0), "left"), ((-1, 0), "right")):
            dr = sl.Drawing(None, 0)
            dr.power_clone(gnd, (100 * sl.G, y), d)
            tx, ty, j = dr.clones[0]["text"]
            name = sl.text_box("GND", (tx, ty), j)
            below = sl.label_text_box("SWDIO", (tx, y + 2 * sl.G), just, False)
            above = sl.label_text_box("SWCLK", (tx, y - 2 * sl.G), just, False)
            # planted: centred on its row, as before, it nearly meets the label below
            centred = sl.text_box("GND", (tx, y), j)
            assert gap(centred, below) < 0.3
            # lifted, it sits a label's spacing from the labels either side
            assert gap(name, below) > 1.2, (d, row, name, below)
            assert gap(above, name) > 1.2, (d, row, above, name)
            assert abs(ty - (y - sl.LABEL_LIFT)) < 1e-6
            # its own row's wire stays clear of the ink
            assert name[3] < y
    # twins: above or below its pin the name is placed as before
    for d, off in (((0, 1), 5.08), ((0, -1), -4.57)):
        dr = sl.Drawing(None, 0)
        dr.power_clone(gnd, (127.0, 127.0), d)
        assert dr.clones[0]["text"] == (127.0, round(127.0 + off, 4), None)


def test_a_lifted_rails_name_stays_on_its_row_where_its_ink_meets_a_label():
    # rf-plasma: GND pointing left, lifted, its box 0.17 mm under PA_C_R1's;
    # the inks run past the boxes (an underscore further) and were printed
    # across each other. Centred on its row it only touched the label below.
    import types
    gnd = types.SimpleNamespace(value="GND", pins=[], lib_id="power:GND", geo=None)

    def settled(gap_above, d=(-1, 0)):
        dr = sl.Drawing(None, 0)
        y = 127 * sl.G
        dr.power_clone(gnd, (100 * sl.G, y), d)
        tx, ty, j = dr.clones[0]["text"]
        top = sl.text_box("GND", (tx, ty), j)[1]
        dr.fixed_text.append((tx - 8, top - gap_above - sl.TEXT_H, tx + 1, top - gap_above))
        # and a label on the next row down, as near its centred spot
        bot = sl.text_box("GND", (tx, y), j)[3]
        dr.fixed_text.append((tx - 8, bot + 0.17, tx + 1, bot + 0.17 + sl.TEXT_H))
        sl._settle_text(dr, {}, [])
        return dr.clones[0]["text"], (tx, ty, j), y

    # planted: the label's box 0.17 mm above the lifted name's
    text, lifted, y = settled(0.17)
    assert text == (lifted[0], y, lifted[2]), text
    # twins: a label clear of its ink leaves the name lifted
    for gap in (0.35, 2.0):
        text, lifted, y = settled(gap)
        assert text == lifted, (gap, text)
    # and a name above or below its pin isn't held to it
    text, first, y = settled(0.17, d=(0, 1))
    assert text != (first[0], y, first[2])


class _OnePin:
    ref = "U1"

    def key(self):
        return "U1"

    def pin_out(self, p):
        return (1, 0)

    def pin_page(self, p):
        return sl.pos((10, 10))


class _DownPin:
    ref = "U1"

    def key(self):
        return "U1"

    def pin_out(self, p):
        return (0, 1)

    def pin_page(self, p):
        return sl.pos((10, 10))


def test_a_turned_stub_keeps_out_of_its_neighbours_name_room():
    # lumina-carrier: ETH_CSn's stub turned level off a row of pins pointing
    # down and ran under its neighbours; their names, drawn later straight
    # down, landed on its text
    pin = sl.Pin("1", "A", "passive", 0, 0, 0, 0, False)
    name = "ETH_CS_LONGER"
    assert sl.text_w(name) > sl.TURN_NAME

    def plan(neighbours):
        dr = sl.Drawing(None, 0)
        dr.rooms[(10, 12)] = {("U1", "1")}
        for x in neighbours:
            for y in range(11, 11 + sl.NAME_ROOM[1]):
                dr.rooms.setdefault((x, y), set()).add(("U1", str(x)))
        return sl._plan_stub(dr, sl.Net(1), _DownPin(), pin, "hierarchical_label", name)

    # nothing beside it: a long name turns level
    assert plan([])[3] is not None
    # pins on both sides: it stays straight, as theirs do
    assert plan([6, 8, 12, 14])[3] is None
    # pins on one side only: it turns the other way
    assert plan([12, 14, 16])[3] == (-1, 0)
    # its own room is no hit
    assert sl._in_rooms(sl.Drawing(None, 0), ("U1", "1"), [(10, 12)]) == 0


def test_a_net_labels_text_is_placed_above_its_wire_where_kicad_draws_it():
    # rf-plasma match: M_COIL_C1B0 ends a stub level at (247.65, 33.02); its
    # text was taken as centred on the wire, so relay K501's value HFD4/24,
    # set above it, looked clear and landed on the label's letters
    dr = sl.Drawing(None, 0)
    dr.label("label", "M_COIL_C1B0", (247.65, 33.02), (-1, 0))
    box = dr.fixed_text[-1]
    # where kicad-cli draws it: 31.16 to 32.70, ending at the anchor
    assert box[1] < 31.4 and 32.5 < box[3] < 33.02
    assert abs(box[2] - (247.65 + sl.INK_PEN / 2)) < 0.01     # the pen's half past it
    ob = sl.Boxes()
    ob.add(box)
    assert ob.hits(sl.text_box("HFD4/24", (251.65, 30.48), None)) > 0
    # upright: the text runs up the wire's left side
    dr.label("label", "M_C1_0", (427.99, 35.56), (0, -1))
    box = dr.fixed_text[-1]
    assert box[0] < 426.3 and 427.4 < box[2] < 427.99
    assert abs(box[3] - (35.56 + sl.INK_PEN / 2)) < 0.01
    # ports and globals sit in line with their stub, as before
    dr.label("hierarchical_label", "P", (10.16, 10.16), (1, 0))
    box = dr.fixed_text[-1]
    assert box[1] < 10.16 < box[3]


def test_a_power_name_near_a_label_stays_off_a_wire_and_is_boxed_by_its_ink():
    # electrometer mcu: +3V3 at (128.27, 73.66) pointing left. Its usual spot
    # only came near a label's text, but by area that margin cost more than
    # truly crossing a wire 0.1 mm wide, so the name went onto the wire
    from types import SimpleNamespace

    def settle(label: bool) -> tuple:
        dr = sl.Drawing(None, 0)
        dr.fixed_text.append((119.24, 70.48, 123.27, 71.76))   # a name over it, as there
        if label:
            dr.fixed_text.append((120.69, 74.47, 128.35, 75.75))
        dr.wires[sl.Net(1)] = [(sl.cell((116.84, 72.39)), sl.cell((116.84, 74.93)))]
        dr.clones.append({"proto": SimpleNamespace(value="+3V3"), "pin": (128.27, 73.66),
                          "d": (-1, 0), "text": (123.19, 73.66, "right")})
        sl._settle_text(dr, {}, [])
        return dr.clones[0]["text"]

    # planted: it keeps its usual spot, near the label, not on the wire
    assert settle(True) == (123.19, 73.66, "right")
    # quiet twin: no label below, the usual spot as ever
    assert settle(False) == (123.19, 73.66, "right")
    # and a box that lies on a thing costs more than one that only comes near
    ob = sl.Boxes()
    ob.add((116.79, 72.34, 116.89, 74.98))
    near = ob.hits((117.0, 73.0, 120.0, 74.3))
    assert 0 < near < sl.REAL_HIT < ob.hits((115.49, 73.02, 120.73, 74.3))
    # boxed by its ink, as schem_lint measures it, not 1.1 mm a letter
    assert abs(sl.ink_w("+3V3") - 5.24) < 0.01
    assert sl.ink_w("IiIi") < sl.text_w("IiIi") - 2
    box = sl.text_box("+3V3", (123.19, 73.66), "right")
    assert abs(box[2] - (123.19 + sl.INK_PEN / 2)) < 1e-9


class _Switch(sl.Sym):
    """usb-buck's tactile switch SW1 at (162.56, 86.36): four pins 3.81 long,
    two along its top edge, two lower, all with their numbers printed."""

    def __init__(self, shown=True, outside=False):
        self.ref, self.value, self.uuid, self.unit = "SW1", "SW", "u-sw1", 1
        self.at, self.new_at, self.mirror, self.geo = (162.56, 86.36, 0.0), None, None, None
        self.is_power = self.is_flag = False
        self.numbers_shown, self.names_outside = shown, outside
        self.pins = [sl.Pin("1", "1", "passive", -6.35, 1.27, 0.0, 0, False, 3.81),
                     sl.Pin("2", "2", "passive", 6.35, 1.27, 180.0, 0, False, 3.81),
                     sl.Pin("3", "3", "passive", 6.35, -3.81, 180.0, 0, False, 3.81),
                     sl.Pin("4", "4", "passive", -6.35, -3.81, 0.0, 0, False, 3.81)]

    def body_box(self, at=None, notes=True):
        return (156.21, 85.09, 168.91, 90.17)


def test_a_parts_name_keeps_off_its_own_pin_numbers():
    # usb-buck mcu: SW1's reference went to its usual spot just above the
    # body, where KiCad prints pin 1's and 2's numbers over their lines;
    # the layout didn't count the numbers as there, so the name sat on "1"
    def settle(sw):
        fields = {sw.uuid: None}
        sl._settle_text(sl.Drawing(None, 0), fields, [sw])
        return fields[sw.uuid]["Reference"]

    usual = sl._field_spots(_Switch())["Reference"]
    # where kicad-cli draws "1": 83.22 to 84.65 over the line at 85.09
    one = sl.pin_number_boxes(_Switch())[0]
    assert abs(one[0] - 157.43) < 0.1 and abs(one[2] - 158.8) < 0.1
    assert one[1] < 83.4 and 84.4 < one[3] < 85.09
    # planted: the name moves off the numbers
    ref = settle(_Switch())
    assert ref != usual
    ob = sl.Boxes()
    for b in sl.pin_number_boxes(_Switch()):
        ob.add(b)
    assert ob.hits(sl.text_box("SW1", ref[:2], ref[2])) == 0
    # twins the old code got right, which counting numbers could break:
    # numbers hidden, nothing printed, the usual spot as ever
    assert sl.pin_number_boxes(_Switch(shown=False)) == []
    assert settle(_Switch(shown=False)) == usual
    # names over the line put the numbers under it, inside the body
    assert all(b[1] > 85.09 for b in sl.pin_number_boxes(_Switch(outside=True)))
    assert settle(_Switch(outside=True)) == usual


class _Two(sl.Sym):
    """A two-pin part lying level at cell (x, y): pin 1 leaves left, 2 right."""

    def __init__(self, ref, x, y=10):
        self.ref, self.unit, self.x, self.y = ref, 1, x, y
        self.pins = [sl.Pin("1", "1", "passive", 0, 0, 0, 0, False),
                     sl.Pin("2", "2", "passive", 0, 0, 0, 0, False)]

    def key(self):
        return self.ref

    def pin_out(self, p):
        return (-1, 0) if p.num == "1" else (1, 0)

    def pin_page(self, p):
        return sl.pos((self.x - 2 if p.num == "1" else self.x + 2, self.y))


def test_two_left_pins_that_face_each_other_are_joined_not_labelled_twice():
    # rf-plasma match: L2 and L3 lie in a row and the router left M_LS2's two
    # pins between them; each got a stub, the stubs met on one cell and two
    # M_LS2 labels were drawn there, one running over L3's body
    def join(a, b, others=0, block=None):
        dr = sl.Drawing(None, 0)
        net = sl.Net(1)
        net.locals = ["M_LS2"]
        net.pins = [(a, a.pins[1]), (b, b.pins[0])]
        net.pins += [(_Two(f"X{i}", 40 + 6 * i), _Two("X", 0).pins[0]) for i in range(others)]
        if block:
            dr.blocked[block] = "body"
        left = sl._join_facing(dr, net, list(net.pins[:2]))
        return dr, net, left

    # planted: the pair is the whole net, one wire and one name on it
    dr, net, left = join(_Two("L2", 10), _Two("L3", 18))
    assert left == []
    assert net.anchored and [x["name"] for x in dr.labels] == ["M_LS2"]
    # an island of a bigger net keeps one stub to carry the name, not two
    dr, net, left = join(_Two("L2", 10), _Two("L3", 18), others=1)
    assert len(left) == 1 and dr.labels == []
    # twins the old code got right, which joining could break: pins out of
    # line, or with a part's body between, still get a stub each
    assert len(join(_Two("L2", 10), _Two("L3", 18, y=12))[2]) == 2
    assert len(join(_Two("L2", 10), _Two("L3", 18), block=(14, 10))[2]) == 2


def test_facing_pins_of_a_labelled_net_are_one_wire_with_one_name():
    # lumina-par thermal: FAULT is on too many pins across blocks to wire, so
    # every pin was stubbed and named; two of them faced each other four
    # pitches apart and each name lay across the other's stub
    def draw(b):
        dr = sl.Drawing(None, 0)
        net = sl.Net(1)
        net.globals = [("FAULT", "passive")]
        a = _Two("U1", 10)
        far = [(_Two(f"X{i}", 60 + 8 * i, y=40), _Two("X", 0).pins[0]) for i in range(6)]
        net.pins = [(a, a.pins[1]), (b, b.pins[0])] + far
        sl._stub_labels(dr, net, list(net.pins))
        return dr, net

    dr, net = draw(_Two("U2", 18))
    # one wire across the gap, and one FAULT there, not two
    names = [x for x in dr.labels if 9 <= sl.cell(x["at"])[0] <= 20
             and 5 <= sl.cell(x["at"])[1] <= 15]
    assert len(names) == 1
    assert all(dr.hwires.get((x, 10)) == net.id for x in range(13, 16))
    assert len(dr.labels) == 7
    # and the name kept is off its own wire
    kept = names[0]
    d = {0: (1, 0), 180: (-1, 0), 90: (0, -1), 270: (0, 1)}[kept["ang"]]
    box = sl._name_box(kept["kind"], kept["name"], kept["at"], d)
    assert sl._on_own_wire(dr, net, kept["kind"], box) == 0
    # twin: out of line, each still has a stub and a name
    dr, net = draw(_Two("U2", 18, y=14))
    assert len(dr.labels) == 8


def test_a_name_across_its_own_nets_riser_gives_way_to_a_wire():
    # rf-plasma rails: two VPA_C_PRE pins a few pitches apart each took a stub
    # and the name; the level one's text, drawn above its wire, ran across the
    # other's riser: the one name twice, the first cut by its own net's wire
    def draw(riser_net=1, riser_to=22, body=None, riser_named=True):
        dr = sl.Drawing(None, 0)
        net, other = sl.Net(1), sl.Net(2)
        net.locals, other.locals = ["VPA_C_PRE"], ["VPA_L_PRE"]
        rn = net if riser_net == 1 else other
        dr.wire(net, sl.pos((5, 20)), sl.pos((8, 20)))
        dr.label("label", "VPA_C_PRE", sl.pos((8, 20)), (1, 0))
        dr.wire(rn, sl.pos((12, 18)), sl.pos((12, riser_to)))
        if riser_named:
            dr.label("label", rn.locals[0], sl.pos((12, riser_to)), (0, 1))
        else:
            dr.label("label", "VPA_C_PRE", sl.pos((40, 5)), (1, 0))
        if body:
            dr.blocked[body] = "body"
        sl._drop_crossed_names(dr, net)
        return dr

    # planted: the level stub runs on under its text to the riser, whose name
    # is the one left
    dr = draw()
    assert [x["at"] for x in dr.labels] == [sl.pos((12, 22))]
    assert ((11, 20), (12, 20)) in dr.wires[1] and dr.nodes[(12, 20)] == 1
    # twins the old code got right, which dropping names could break: another
    # net's riser, a riser that stops above the row, a body in the way, a
    # riser whose island has no name
    assert len(draw(riser_net=2).labels) == 2
    assert len(draw(riser_to=19).labels) == 2
    assert len(draw(body=(10, 20)).labels) == 2
    # a riser with no name of its own, the second copy elsewhere: dropping
    # the stub's name would leave stub and riser an island with no name
    assert len(draw(riser_named=False).labels) == 2


def test_a_level_stub_steps_off_the_row_when_its_name_would_land_on_the_next_body():
    # lite-main / rf-plasma: a level pin in a row of level parts; straight out,
    # its label's text, drawn above the wire, ran over the next part's body
    pin = sl.Pin("1", "A", "passive", 0, 0, 0, 0, False)

    def plan(body):
        dr = sl.Drawing(None, 0)
        if body:
            a, b = sl.pos((14, 9)), sl.pos((22, 11))
            dr.block_box((a[0], a[1], b[0], b[1]))
        return sl._plan_stub(dr, sl.Net(1), _OnePin(), pin, "label", "AMP_L_INP")

    took = plan(True)
    assert took[3][0] == "rise"
    # it steps up or down clear of the body and its name hits nothing
    assert took[0] == 0.5 and took[2][1] != 10
    # the same pin with the far side clear stays straight: the riser costs more
    assert plan(False)[3] is None


def test_a_riser_keeps_a_pitch_off_its_own_net_and_off_a_names_end():
    # rf-plasma match: M_N2's stubs stepped off the row side by side, two
    # wires of one net 1.27 mm apart that read as two nets; lite-main: a
    # riser ran past the end of a name, on into its letters
    pin = sl.Pin("1", "A", "passive", 0, 0, 0, 0, False)

    def plan(own=(), text=()):
        dr = sl.Drawing(None, 0)
        net = sl.Net(1)
        a, b = sl.pos((14, 9)), sl.pos((22, 11))
        dr.block_box((a[0], a[1], b[0], b[1]))
        if own:
            dr.add_path(net, list(own))
        for c in text:
            dr.blocked[c] = "text"
        return sl._plan_stub(dr, net, _OnePin(), pin, "label", "AMP_L_INP")

    # nothing near: it rises one cell out, as before
    assert plan()[1:4] == (1, (13, 8), ("rise", -1, 2))
    # planted: its own net rises one pitch beside that riser; it rises a cell
    # further out instead of running beside it
    took = plan(own=[(10, y) for y in range(4, 9)])
    assert took[3][0] == "rise" and took[1] == 2
    # planted: a name ends one pitch beside that riser
    assert plan(text=[(10, 8), (10, 9)])[1] == 2
    # twins the old code got right: its own net two pitches off, or a name
    # beside where it does not rise, leave the usual riser alone
    assert plan(own=[(9, y) for y in range(4, 9)])[1] == 1
    assert plan(text=[(10, 4), (10, 5)])[1] == 1


def test_a_level_name_too_long_for_the_gap_to_a_wire_stands_upright():
    # pd-trigger FB_K, led-panel GS1_2: a level pin with another net's long
    # upright wire a few cells out; the gap is shorter than the name, so the
    # label's text ran across that wire, cut in two and seeming to join it
    pin = sl.Pin("1", "A", "passive", 0, 0, 0, 0, False)

    def plan(name, x, text=()):
        dr = sl.Drawing(None, 0)
        dr.add_path(sl.Net(2), [(x, y) for y in range(0, 21)])
        for c in text:
            dr.blocked[c] = "text"
        net = sl.Net(1)
        took = sl._plan_stub(dr, net, _OnePin(), pin, "label", name)
        d = (0, took[3][1]) if took[3] else (1, 0)
        return took, sl._crosses_vwire(dr, net, sl._name_box("label", name, sl.pos(took[2]), d))

    # planted: the wire 5 cells out, the name 8 long; it rises and stands upright
    took, crosses = plan("AMP_FAULTZ", 15)
    assert took[3][0] == "upright" and not crosses
    # twins the old code got right, which standing names up could break: a
    # name that fits the gap, or a wire far off, stays level
    took, crosses = plan("A", 15)
    assert took[3] is None and not crosses
    took, crosses = plan("AMP_FAULTZ", 40)
    assert took[3] is None and not crosses
    # no clear column to stand in: it keeps the level name, as before
    took, _ = plan("AMP_FAULTZ", 15, text=[(x, y) for x in (11, 12) for y in (9, 11)])
    assert took[3] is None


def test_a_level_name_keeps_off_the_tip_of_another_nets_stub():
    # electrometer AIN3_F: near the pin every spot for the name touched two
    # cells of text; further out only the tip of another net's upright stub,
    # one cell, so the name was laid across that wire's end
    pin = sl.Pin("1", "A", "passive", 0, 0, 0, 0, False)

    def plan(wire):
        dr = sl.Drawing(None, 0)
        net = sl.Net(1)
        if wire:
            dr.add_path(sl.Net(2), [(29, y) for y in range(3, 10)])
        # text above the row, and round the pin so it cannot step off the row
        for c in [(x, 9) for x in range(12, 25)] + [(35, 9), (11, 9), (11, 11), (12, 11)]:
            dr.blocked[c] = "text"
        dr.blocked[(35, 10)] = "body"
        took = sl._plan_stub(dr, net, _OnePin(), pin, "label", "AIN3_F")
        box = sl._name_box("label", "AIN3_F", sl.pos(took[2]), (1, 0))
        return took, sl._wire_in_name(dr, net, box)

    # planted: the name takes a little text over a line through its letters
    took, wire = plan(True)
    assert wire == 0 and took[1] == 13
    # twin: with no wire there, the clear spot past the text is taken, as before
    took, wire = plan(False)
    assert took[0] == 0 and took[1] == 15


def test_a_two_pin_parts_text_clears_a_body_taller_than_its_usual_rows():
    # pd-trigger: LED D5 lies level, its arrows and bar reaching 3.05 mm
    # from its middle; its reference, centred 3.05 mm below, sat half on it
    led = (127.0, 129.03, 133.0, 135.13)
    up, dn = sl._passive_rows(led)
    for y in (up, dn):
        box = sl.text_box("D5", (130.0, y), None)
        assert box[3] <= led[1] or box[1] >= led[3]
    # twin: a resistor's body is short, so its text keeps the usual rows
    assert sl._passive_rows((127.0, 131.06, 133.0, 133.1)) == (129.03, 135.13)


def test_names_on_wires_are_counted_where_kicad_draws_the_text():
    # lite-main: the drawing kept between the two passes was judged by a
    # label's text centred on its wire; KiCad draws it a row higher, so a
    # wire through that row was missed and the drawing with more names on
    # wires was kept
    from types import SimpleNamespace

    def hits(kind, rows):
        dr = sl.Drawing(None, 0)
        dr.label(kind, "AMP_SDZ", sl.pos((20, 10)), (-1, 0))
        dr.add_path(sl.Net(2), [(15, y) for y in rows])
        return sl._name_hits(dr, SimpleNamespace(nets=[]))

    # planted: another net's wire through the row the text is drawn on
    assert hits("label", [7, 8, 9]) == 1
    # twins: one only below the wire misses it, and a port's text still
    # sits in line with its stub
    assert hits("label", [11, 12, 13]) == 0
    assert hits("hierarchical_label", [10, 11, 12]) == 1
    assert hits("hierarchical_label", [7, 8, 9]) == 0


def test_a_level_labels_scored_box_sits_above_its_wire():
    # the stub planner scores a net label where KiCad draws its text, above a
    # level wire; scored centred on the wire it looked clear of a body that
    # reaches a pitch above the wire
    at = sl.pos((12, 10))
    for d in ((1, 0), (-1, 0)):
        box = sl._name_box("label", "AMP_L_INP", at, d)
        assert box[3] <= at[1] and box[1] < at[1]


def test_a_straight_stub_does_not_run_one_pitch_under_its_own_wire():
    # flex-link: the net's wire left the pin one row up, and its port name's
    # stub then ran out under it, two lines of one net 1.27 mm apart
    pin = sl.Pin("1", "A", "passive", 0, 0, 0, 0, False)
    for row, beside in ((9, True), (6, False)):
        dr = sl.Drawing(None, 0)
        net = sl.Net(1)
        dr.add_path(net, [(10, 10), (10, 9)] + [(x, row) for x in range(10, 30)] if row == 9
                    else [(x, row) for x in range(10, 30)])
        plan = sl._plan_stub(dr, net, _OnePin(), pin, "hierarchical_label", "LOOP_N3")
        old = sl._plan_stub(dr, net, _OnePin(), pin, "hierarchical_label", "LOOP_N3", own=False)
        assert plan[4] == 0 and old[4] == 0
        # beside its wire, it steps off the row on the side away from it
        # (down, +y), not up across its own line
        assert (plan[3] == ("rise", 1, plan[3][2]) if beside else plan[3] is None)
        assert not sl._worse_than_old(plan, old)


def test_a_port_name_on_a_pin_wired_along_its_row_steps_off_the_row():
    # lumina-par drivers: L361 and R365 face each other, one wire joins them,
    # and the LED3_A port took a stub off L361 along that wire, its own line
    # through its letters. A clear step off the row costs only the half that
    # ranks clear stubs, so it now wins over the stub on the wire.
    pin = sl.Pin("2", "A", "passive", 0, 0, 0, 0, False)
    dr = sl.Drawing(None, 0)
    net = sl.Net(1)
    dr.add_path(net, [(x, 10) for x in range(10, 23)])
    for x in range(23, 28):
        dr.blocked[(x, 10)] = "body"        # R365, past the wire's far end
    plan = sl._plan_stub(dr, net, _OnePin(), pin, "hierarchical_label", "LED3_A")
    old = sl._plan_stub(dr, net, _OnePin(), pin, "hierarchical_label", "LED3_A", own=False)
    assert plan[3] is not None and plan[3][0] == "rise"
    assert plan[4] == 0 and sl._whole_hits(plan) == 0
    assert old[3] is None and old[0] == 0      # the old stub: on the wire
    assert not sl._worse_than_old(plan, old)


def test_a_riser_never_runs_up_its_own_upright_wire():
    # twin of the step off the row: with its own net's upright wire through
    # the riser's columns on both sides (a pitch clear of the row), every
    # riser would run along its own line, so none is taken and the straight
    # stub stands, without raising
    pin = sl.Pin("2", "A", "passive", 0, 0, 0, 0, False)
    dr = sl.Drawing(None, 0)
    net = sl.Net(1)
    dr.add_path(net, [(x, 10) for x in range(10, 23)])
    for x in range(23, 28):
        dr.blocked[(x, 10)] = "body"
    for x in (11, 12):
        dr.add_path(net, [(x, y) for y in range(2, 9)])
        dr.add_path(net, [(x, y) for y in range(12, 19)])
    plan = sl._plan_stub(dr, net, _OnePin(), pin, "hierarchical_label", "LED3_A")
    assert plan[3] is None


def test_a_fractional_rise_cost_is_not_dropped_when_plans_are_compared():
    # a riser's cost comes off by name, not by rounding: a plan with a real
    # quarter hit on top of its riser is worse than a clean straight stub
    straight = (0, 3, (13, 10), None, 0)
    assert not sl._worse_than_old((sl.RISE_COST, 1, (14, 12), ("rise", 1, 2), 0), straight)
    assert sl._worse_than_old((sl.RISE_COST + 0.25, 1, (14, 12), ("rise", 1, 2), 0), straight)


def _pair_fets(tmp_path: Path, nets: list[tuple[str, str]], at=((50.8, 50.8), (254.0, 152.4), (152.4, 25.4)),
               loads=False) -> Path:
    """Three 2N7002s far apart, gate and source nets as given, with a
    resistor and a regulator between them: a hand drawing that scatters them.
    loads: a resistor of its own on each drain, which pulls them apart."""
    s = schlib.Sheet("fets")
    for i, ((g, src), xy) in enumerate(zip(nets, at), 1):
        s.add_component("Device:Q_NMOS", f"Q{i}", "2N7002", xy)
        s.wire_pins(f"Q{i}", {"G": g, "S": src, "D": f"OUT{i}"})
    s.add_component("Device:R", "R1", "1k", (101.6, 101.6))
    s.wire_pins("R1", {"1": "EN", "2": nets[0][0]})
    s.add_component("Device:R", "R2", "10", (127.0, 101.6))
    s.wire_pins("R2", {"1": nets[0][1], "2": "GND"})
    s.add_component("Regulator_Linear:AMS1117-3.3", "U1", "AMS1117-3.3", (203.2, 76.2))
    s.wire_pins("U1", {"1": "GND", "2": "+3V3", "3": "EN"})
    s.add_component("Connector:Conn_01x04_Pin", "J1", "OUT", (25.4, 152.4))
    s.wire_pins("J1", {"1": "OUT1", "2": "OUT2", "3": "OUT3", "4": "GND"})
    for i in range(1, len(nets) + 1) if loads else ():
        s.add_component("Device:R", f"R1{i}", "1k", (330.2, 25.4 * i))
        s.wire_pins(f"R1{i}", {"1": "+3V3", "2": f"OUT{i}"})
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    s.power_flag("+3V3", (76.2, 127.0), sym="power:+3V3", flag=False)
    return s.save(tmp_path, readable=False)


def test_pair_split_counts_each_break_in_a_matched_group_once(tmp_path):
    import schem_lint
    path = _pair_fets(tmp_path, [("CTL", "COM")] * 3)
    # three parts, two breaks, each named by the nearest two across it
    assert [b[:2] for b in schem_lint.pair_split([path])] == [("Q1", "Q3"), ("Q2", "Q3")]


def test_pair_split_leaves_unrelated_or_rail_sourced_fets_alone(tmp_path):
    import schem_lint
    # three unrelated switches, and a mirror's shared gate over ground
    assert schem_lint.pair_split([_pair_fets(tmp_path / "a", [(f"CTL{i}", f"COM{i}") for i in (1, 2, 3)])]) == []
    assert schem_lint.pair_split([_pair_fets(tmp_path / "b", [("BIAS", "GND")] * 3)]) == []


def test_pair_split_takes_a_part_between_as_a_break(tmp_path):
    import schem_lint
    # Q1 and Q2 near, but R1 drawn in the gap between them
    path = _pair_fets(tmp_path, [("CTL", "COM")] * 3, at=((88.9, 101.6), (114.3, 101.6), (101.6, 50.8)))
    assert ("Q1", "Q2", "parts between") in schem_lint.pair_split([path])


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_the_redraw_keeps_matched_fets_together(tmp_path, monkeypatch):
    import schem_lint
    path = _pair_fets(tmp_path, [("CTL", "COM")] * 3, loads=True)
    assert schem_lint.pair_split([path])
    before = sl.netlist(path)
    # without grouping, the redraw draws a part between two of them
    with monkeypatch.context() as m:
        m.setattr(sl, "_pair_groups", lambda _s, _p: [])
        report, code = sl.run(path, tmp_path / "ungrouped")
    assert code == 0 and report["sheets"][path.name]["status"] == "redrawn", report
    assert schem_lint.pair_split([tmp_path / "ungrouped" / path.name])
    report, code = sl.run(path)
    assert code == 0 and report["sheets"][path.name]["status"] == "redrawn", report
    assert sl.netlist(path) == before
    assert schem_lint.pair_split([path]) == []


def _root(labels, wires=(), paper="A4"):
    """A root sheet with one box at x 100..125 and pins on its left edge.
    labels: (name, x, y) at angle 0; wires: ((x0, y0), (x1, y1))."""
    labels = [(*lab, 0) for lab in labels]
    pins = "".join(f'(pin "{n}" input (at 100 {y} 180) (effects (font (size 1.27 1.27)) (justify left)))\n'
                   for n, _x, y, _a in labels)
    stubs = [((x, y), (100, y)) for _n, x, y, _a in labels]
    ws = "".join(f"(wire (pts (xy {a[0]} {a[1]}) (xy {b[0]} {b[1]})) (stroke (width 0) (type default)))\n"
                 for a, b in [*stubs, *wires])
    ls = "".join(f'(label "{n}" (at {x} {y} {a}) (effects (font (size 1.27 1.27)) (justify left)) (uuid "u{i}"))\n'
                 for i, (n, x, y, a) in enumerate(labels))
    return (f'(kicad_sch (version 20250114) (generator "eeschema") (paper "{paper}")\n'
            f'(sheet (at 100 50) (size 25 40) (fields_autoplaced yes)\n{pins})\n{ws}{ls})\n')


def _angles(text):
    out = {}
    for start, end, name, at in sl._label_spans(text):
        j = re.search(r"\(justify ([a-z]+)", text[start:end])
        out[name] = (int(float(at.group(3))), j and j.group(1))
    return out


def test_a_root_label_on_a_stub_turns_away_from_its_box():
    t = _root([("ETH_LED_ACT", 88.9, 60)])
    new, n, _u = sl.face_root_labels(t)
    assert n == 1 and _angles(new)["ETH_LED_ACT"] == (180, "right")
    # only the angle and justify change: the anchor stays on the wire end
    assert "(at 88.9 60 180)" in new and new.count("(wire") == t.count("(wire")


def test_a_root_label_already_facing_out_is_left_alone():
    t = _root([("ETH_LED_ACT", 88.9, 60)])
    once, _n, _u = sl.face_root_labels(t)
    again, n, _u = sl.face_root_labels(once)
    assert n == 0 and again == once


def test_a_root_label_stays_when_its_new_side_lands_on_a_wire():
    # a neighbour's vertical wire at x 80 runs through where the turned text would go
    t = _root([("ETH_LED_ACT", 88.9, 60)], wires=[((80, 40), (80, 80))])
    new, n, _u = sl.face_root_labels(t)
    assert n == 0 and new == t


def test_a_root_label_stays_when_its_new_side_leaves_the_frame():
    t = _root([("A_VERY_LONG_NET_NAME_HERE", 15, 60)])
    new, n, _u = sl.face_root_labels(t)
    assert n == 0 and new == t


def test_a_root_label_written_by_kicad_8_still_turns():
    # KiCad 7 and 8 put (fields_autoplaced yes) between the at and the effects
    t = _root([("ETH_LED_ACT", 88.9, 60)]).replace(
        "(at 88.9 60 0) (effects", "(at 88.9 60 0) (fields_autoplaced yes) (effects")
    new, n, u = sl.face_root_labels(t)
    assert (n, u) == (1, 0) and _angles(new)["ETH_LED_ACT"] == (180, "right")
    assert "(fields_autoplaced yes)" in new


def test_a_root_label_with_no_justify_turns_and_gets_one():
    t = _root([("ETH_LED_ACT", 88.9, 60)]).replace(
        "(font (size 1.27 1.27)) (justify left)) (uuid", "(font (size 1.27 1.27))) (uuid")
    new, n, u = sl.face_root_labels(t)
    assert (n, u) == (1, 0) and _angles(new)["ETH_LED_ACT"] == (180, "right")


def test_a_root_label_it_cannot_read_is_counted():
    t = _root([("ETH_LED_ACT", 88.9, 60)]).replace("(at 88.9 60 0)", "(at 88.9 60)")
    new, n, u = sl.face_root_labels(t)
    assert (n, u, new) == (0, 1, t)


def test_the_frame_check_reads_portrait_and_user_paper():
    import sexpdata
    size = lambda s: sl._paper_size(sexpdata.loads(f"(kicad_sch {s})"))
    assert size('(paper "A4")') == (297, 210) and size('(paper "A4" portrait)') == (210, 297)
    assert size('(paper "User" 100 80)') == (100, 80) and size('(paper "User" 100)') is None
    w = lambda s: sl._paper_width(sexpdata.loads(f"(kicad_sch {s})"))
    assert w('(paper "A4")') == 297 and w('(paper "A4" portrait)') == 210
    assert w('(paper "User" 500 300)') == 500
    # a pin on the box's right edge at x 160, its label at x 175 facing back
    # into the box: turned to 0 the name runs right to about x 205, past a
    # portrait A4 frame (210 - 10) but well inside a landscape one
    def page(paper):
        return (f'(kicad_sch (version 20250114) (generator "eeschema") (paper {paper})\n'
                '(sheet (at 135 50) (size 25 40)\n'
                '(pin "A_VERY_LONG_NET_NAME_HERE" output (at 160 60 0) (effects (font (size 1.27 1.27)) (justify right))))\n'
                '(wire (pts (xy 160 60) (xy 175 60)) (stroke (width 0) (type default)))\n'
                '(label "A_VERY_LONG_NET_NAME_HERE" (at 175 60 180) (effects (font (size 1.27 1.27)) (justify right)) (uuid "u0")))\n')
    assert sl.face_root_labels(page('"A4"'))[1] == 1
    assert sl.face_root_labels(page('"A4" portrait'))[1] == 0
    assert sl.face_root_labels(page('"User" 400 200'))[1] == 1


def test_a_fresh_add_sheet_root_writes_its_labels_facing_out(tmp_path):
    root, ch = schlib.Sheet("rt"), schlib.Sheet("ch")
    ch.hier_pin("ETH_LED_ACT", at=(50.8, 50.8))
    p = schlib.Project(root)
    p.add_sheet(ch, at=(101.6, 50.8), size=(25.4, 25.4), nets=list(ch.hier_pins))
    p.save(tmp_path)
    t = (tmp_path / "rt.kicad_sch").read_text()
    assert {a for a, _j in _angles(t).values()} == {180}
    assert sl.face_root_labels(t)[1] == 0


def test_turning_root_labels_keeps_the_netlist(tmp_path):
    root, ch = schlib.Sheet("rt"), schlib.Sheet("ch")
    ch.hier_pin("ETH_LED_ACT", at=(50.8, 50.8))
    p = schlib.Project(root)
    p.add_sheet(ch, at=(101.6, 50.8), size=(25.4, 25.4), nets=list(ch.hier_pins))
    p.save(tmp_path)
    top = tmp_path / "rt.kicad_sch"
    t = top.read_text()
    # write it back the way the old boards have it: angle 0, justify left
    old = re.sub(r'(\(label "[^"]*"\s+\(at [-\d.]+ [-\d.]+) 180\)', r"\1 0)", t).replace("(justify right", "(justify left")
    top.write_text(old)
    before = sl.netlist(top)
    new, n, _u = sl.face_root_labels(old)
    assert n == 1
    top.write_text(new)
    assert not sl.diff_netlists(before, sl.netlist(top))


def test_a_wire_routed_after_a_label_keeps_off_its_letters():
    # #1818 made Drawing.label() block the row KiCad draws a net label's
    # text on, a row above a level wire, so a wire routed later keeps off its
    # letters; nothing planted such a wire
    def route(kind, row):
        dr = sl.Drawing(None, 0)
        dr.label(kind, "AMP_SDZ", sl.pos((20, 10)), (-1, 0))
        got = sl._route(dr, sl.Net(2), {(25, row)}, (8, row), (0, 0, 40, 20), 400.0, 2)
        assert got is not None
        return dr, got[0]

    # planted: a wire along the row the text is drawn on goes round it
    dr, path = route("label", 9)
    assert not any(dr.blocked.get(c) == "text" for c in path)
    assert any(c[1] != 9 for c in path)
    # twins: a row clear of the text runs straight, and a port's text sits
    # in line with its stub, so its row above is free
    _dr, path = route("label", 7)
    assert all(c[1] == 7 for c in path)
    _dr, path = route("hierarchical_label", 9)
    assert all(c[1] == 9 for c in path)


def test_a_long_name_keeps_its_room_as_far_as_it_reaches():
    # bldc-drive's MCU_NRST pin missed the router; its name, placed after
    # every wire, reached 10 cells out, but the room in front of the pin
    # stopped at 8 and another net's upright wire was routed through cell 9
    from types import SimpleNamespace as NS

    def reach(name=None, rail=False):
        net = sl.Net(5)
        if name:
            net.locals.append(name)
        net.rail = rail
        pin = sl.Pin("1", "~", "passive", 0, 0, 0, 0, False)
        sym = NS(ref="U1", is_power=False, placed=True, visible_pins=lambda: [pin],
                 pin_page=lambda p: sl.pos((10, 10)), key=lambda: "U1",
                 pin_out=lambda p: (1, 0))
        sheet = NS(syms=[sym], pin_net={("U1", "1"): net})
        dr = sl.Drawing(None, 0)
        sl._reserve_pins(dr, sheet)
        return max(c[0] for c, nid in dr.fronts.items() if nid == 5) - 10

    # planted: the room runs out to where the name ends, past the usual 8,
    # and a cell more for the label's own margin (rf-plasma's CLAMP_SENSE
    # reached a cell past the bare text width)
    assert reach("MCU_NRST") == 11
    # twins: a short name, a rail and a net with no name keep the usual
    # room; a very long name stops at the cap
    assert reach("EN") == sl.NAME_ROOM[1]
    assert reach("MCU_NRST", rail=True) == sl.NAME_ROOM[1]
    assert reach() == sl.NAME_ROOM[1]
    assert reach("ADC_REFERENCE_BUFFER_OUTPUT") == sl.NAME_REACH_MAX


def _reserve_one(name, out, kind="label"):
    from types import SimpleNamespace as NS
    net = sl.Net(5)
    if kind == "label":
        net.locals.append(name)
    else:
        net.hiers.append((name, "input"))
    pin = sl.Pin("1", "~", "passive", 0, 0, 0, 0, False)
    sym = NS(ref="U1", is_power=False, placed=True, visible_pins=lambda: [pin],
             pin_page=lambda p: sl.pos((10, 10)), key=lambda: "U1",
             pin_out=lambda p: out)
    sheet = NS(syms=[sym], pin_net={("U1", "1"): net})
    dr = sl.Drawing(None, 0)
    sl._reserve_pins(dr, sheet)
    return dr


def test_a_level_name_keeps_the_row_its_text_sits_on():
    # rf-plasma ctrl: CTRL_ESTOP_OK's text sits a row above its wire; only the
    # wire's own row was its room, so CTRL_LED_RF ran along the text row
    dr = _reserve_one("CTRL_ESTOP_OK", (1, 0))
    net = sl.Net(5)
    net.locals.append("CTRL_ESTOP_OK")
    reach = sl._name_reach(net)
    row = {c for c, nid in dr.fronts.items() if nid == 5 and c[1] == 9}
    # planted: the row above the wire is room, out to where the name ends
    assert row == {(10 + i, 9) for i in range(2, reach + 1)}
    assert all(dr.front_level[c] for c in row)
    # twins: the row below stays free, and so does the pin's own stub cell
    assert not {c for c in dr.fronts if c[1] == 11}
    assert (11, 9) not in dr.fronts
    # an upright pin's name reads along its own column: no side row is taken
    dr = _reserve_one("CTRL_ESTOP_OK", (0, 1))
    assert {c[0] for c in dr.fronts} == {10}
    # a port name is drawn in line with its stub, not above it: no row taken
    dr = _reserve_one("CTRL_ESTOP_OK", (1, 0), kind="hierarchical_label")
    assert {c[1] for c in dr.fronts} == {10}


def test_a_wire_does_not_cut_a_long_name_short_of_its_end():
    # rf-plasma ctrl: a loop's riser came up through CTRL_LATCH_CLR_N's name
    # four cells off its pin: one cell across cost less than going round a
    # name that runs on 12 cells more
    def route(left):
        dr = sl.Drawing(None, 0)
        for x in range(4, 17):
            dr.fronts[(x, 0)] = 2
            dr.front_level[(x, 0)] = True
            if left:
                dr.front_left[(x, 0)] = 16 - x
        path, _cr = sl._route(dr, sl.Net(1), {(5, -4)}, (5, 4), (-5, -8, 25, 8), 1000, 0)
        return path
    # planted: with the name's length known, the wire goes round its end
    path = route(True)
    assert not {c for c in path if c[1] == 0 and 4 <= c[0] <= 16}
    # planted fault: with the name's length left out of the cost, it cuts
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sl, "FRONT_CUT_LEFT", 0.0)
        assert (5, 0) in route(True)
    # twin: with no length known it cuts straight across, as before
    path = route(False)
    assert (5, 0) in path and len(path) == 9


def test_an_out_dir_copy_names_the_libraries_it_left_behind(tmp_path):
    """#1559: the copy's lib tables point at ${KIPRJMOD}/../lib, which is not
    copied; the report says so, so its ERC lib warnings are not read as damage."""
    (tmp_path / "lib").mkdir()
    copy = tmp_path / "view"
    copy.mkdir()
    (copy / "sym-lib-table").write_text(
        '(sym_lib_table\n  (lib (name "b")(type "KiCad")'
        '(uri "${KIPRJMOD}/../lib/b.kicad_sym")(options "")(descr ""))\n'
        '  (lib (name "here")(type "KiCad")(uri "${KIPRJMOD}/here.kicad_sym")'
        '(options "")(descr ""))\n)\n', encoding="utf-8")
    (copy / "here.kicad_sym").write_text("(kicad_symbol_lib)\n", encoding="utf-8")
    (copy / "fp-lib-table").write_text(
        '(fp_lib_table\n  (lib (name "b")(type "KiCad")'
        '(uri "${KIPRJMOD}/../lib/b.pretty")(options "")(descr ""))\n)\n',
        encoding="utf-8")
    assert sl.unreached_libs(copy) == ["../lib/b.kicad_sym", "../lib/b.pretty"]
    (tmp_path / "lib" / "b.kicad_sym").write_text("x", encoding="utf-8")
    (tmp_path / "lib" / "b.pretty").mkdir()
    assert sl.unreached_libs(copy) == []


def _two_banks(tmp_path: Path, n: int) -> Path:
    """U1 with n decouplers on each of its two rails, scattered."""
    s = schlib.Sheet("banks")
    s.add_component("Regulator_Linear:AMS1117-3.3", "U1", "AMS1117-3.3", (101.6, 76.2))
    s.wire_pins("U1", {"1": "GND", "2": "+3V3", "3": "+5V"})
    for i in range(n):
        s.add_component("Device:C", f"C{i + 1}", "100n", (25.4 + 12.7 * i, 25.4))
        s.wire_pins(f"C{i + 1}", {"1": "+5V", "2": "GND"})
        s.add_component("Device:C", f"C{i + 101}", "100n", (25.4 + 12.7 * i, 152.4))
        s.wire_pins(f"C{i + 101}", {"1": "+3V3", "2": "GND"})
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    s.power_flag("+5V", (50.8, 127.0), sym="power:+5V")
    s.power_flag("+3V3", (76.2, 127.0), sym="power:+3V3", flag=False)
    return s.save(tmp_path, readable=False)


@pytest.mark.parametrize("n, rows", [(2, 1), (5, 1), (6, 2)])
def test_a_bank_that_would_run_past_the_wrap_starts_a_new_row(tmp_path, n, rows):
    """electrometer U203: two six-cap banks in one row ran 30 mm past the
    wrap width and pushed the sheet off A3. A bank that would end past the
    wrap goes on a new row; banks that fit share one."""
    path = _two_banks(tmp_path, n)
    text, _report, _ = sl.redraw(sl.Sheet(path))
    out = tmp_path / "out.kicad_sch"
    out.write_text(text, encoding="utf-8")
    caps = [s for s in sl.Sheet(out).syms if s.ref.startswith("C")]
    assert len({round(s.at[1], 2) for s in caps}) == rows
    xs = [s.at[0] for s in caps]
    assert max(xs) - min(xs) < 120.0


def _low_rail(tmp_path: Path, low: str, high: str) -> Path:
    """U1 with a cap from HIGH to LOW and a divider's foot on LOW, whose
    symbol is a supply's arrow as KiCad's boards draw a return."""
    s = schlib.Sheet("low")
    s.add_component("Regulator_Linear:AMS1117-3.3", "U1", "AMS1117-3.3", (101.6, 76.2))
    s.wire_pins("U1", {"1": low, "2": "SENSE", "3": high})
    s.add_component("Device:C", "C1", "100n", (25.4, 25.4))
    s.wire_pins("C1", {"1": low, "2": high})
    s.add_component("Device:R", "R1", "10k", (50.8, 25.4))
    s.wire_pins("R1", {"1": "SENSE", "2": low})
    s.power_flag(low, (25.4, 127.0), sym="power:VCC")
    s.power_flag(high, (50.8, 127.0), sym="power:VCC")
    return s.save(tmp_path, readable=False)


@pytest.mark.parametrize("low, high", [("BAT_N", "BAT_P"), ("-2V5A", "+2V5A"),
                                       ("-2V5A", "GND"), ("GND", "+3V3")])
def test_a_return_or_negative_supply_hangs_below_its_parts(tmp_path, low, high):
    """bms-4s drew BAT_N, and electrometer -2V5A, as an arrow up on the top of
    their parts: every cell cap and shunt stood on its head."""
    text, _report, _ = sl.redraw(sl.Sheet(_low_rail(tmp_path, low, high)))
    out = tmp_path / "out.kicad_sch"
    out.write_text(text, encoding="utf-8")
    sheet = sl.Sheet(out)
    for ref in ("C1", "R1"):
        s = next(x for x in sheet.syms if x.ref == ref)
        y = {sheet.pin_net[(s.key(), p.num)].name(): s.pin_page(p)[1] for p in s.visible_pins()}
        assert y.pop(low) > max(y.values()), ref


def test_a_net_named_n_with_no_pair_is_not_a_return(tmp_path):
    sheet = sl.Sheet(_low_rail(tmp_path, "SHDN_N", "+3V3"))
    assert [n.level for n in sheet.nets if n.name() == "SHDN_N"] == [2]


def test_a_bank_of_parts_with_backward_pin_angles_keeps_its_rails_apart(tmp_path):
    """mains-psu C3: the vendor symbol has both pin angles half a turn out, so
    the bank stood it upside down and drew the rail and the ground along one
    row. It is drawn as the same bank with right angles is, and one backward
    pin alone changes nothing."""
    good = _two_banks(tmp_path, 2)
    src = good.read_text(encoding="utf-8")
    at = src.index('(symbol "Device:C"')
    end = src.index('(symbol "', src.index('(symbol "C_1_1"', at) + 5)
    cut = src[at:end]
    up, down = "(at 0 3.81 270)", "(at 0 -3.81 90)"
    assert cut.count(up) == cut.count(down) == 1
    one = cut.replace(up, "(at 0 3.81 90)")
    both = one.replace(down, "(at 0 -3.81 270)")

    def drawn(name, lib):
        path = tmp_path / name
        path.write_text(src[:at] + lib + src[end:], encoding="utf-8")
        sheet = sl.Sheet(path)
        assert {s.inward for s in sheet.syms if s.ref.startswith("C")} == {lib is both}
        assert not any(s.inward for s in sheet.syms if not s.ref.startswith("C"))
        if lib is one:
            return None
        text, _report, _ = sl.redraw(sheet)     # its self-check refuses a short
        out = tmp_path / ("out-" + name)
        out.write_text(text, encoding="utf-8")
        return {s.ref: s.at for s in sl.Sheet(out).syms if not s.is_power}

    drawn("one.kicad_sch", one)
    assert drawn("both.kicad_sch", both) == drawn("right.kicad_sch", cut)


@pytest.mark.parametrize("site", [True, False])
def test_the_site_copy_turns_backward_pin_lines_to_the_part(tmp_path, site):
    """mains-psu C3 again: its pin lines ran away from the body, so the drawn
    capacitor stood in a gap as if it were not connected. In the site's copy
    each line runs from its wire to the plate; the wire ends and the nets stay.
    A run on the board itself leaves its symbol as the library drew it."""
    top = _two_banks(tmp_path, 2)
    src = top.read_text(encoding="utf-8")
    at = src.index('(symbol "Device:C"')
    end = src.index('(symbol "', src.index('(symbol "C_1_1"', at) + 5)
    lib = src[at:end].replace("(at 0 3.81 270)", "(at 0 3.81 90)") \
                     .replace("(at 0 -3.81 90)", "(at 0 -3.81 270)")
    top.write_text(src[:at] + lib + src[end:], encoding="utf-8")
    before = sl.netlist(top)
    report, code = sl.run(top, tmp_path / "site" if site else None)
    assert code == 0
    out = tmp_path / "site" / top.name if site else top
    caps = [s for s in sl.Sheet(out).syms if s.ref.startswith("C")]
    assert caps and {s.inward for s in caps} == {not site}
    turned = report.get("pins_turned", {}).get(top.name, [])
    assert sorted(turned) == (sorted(s.ref for s in caps) if site else [])
    for s in caps:
        plates = sl.sr.lib_shape(s.geo)
        assert sorted((p.lx, p.ly) for p in s.pins) == [(0, -3.81), (0, 3.81)]
        near = [min(g.distance(line) for g in plates) for line in s.geo["pins"]]
        assert all(d < 0.05 for d in near) if site else all(d > 1 for d in near)
    assert not sl.diff_netlists(before, sl.netlist(out))
    if site:
        assert "(at 0 3.81 90)" in top.read_text(encoding="utf-8")


def _mains_in(tmp_path: Path, across: bool = False, value: str = "AC IN") -> Path:
    """mains-psu's inlet in small: J1 through the fuse F1 to a two-winding
    choke L1 and on to U1. The choke's windings run up and down, so the line
    comes in and leaves on the same side; ACROSS: they run left to right."""
    s = schlib.Sheet("inlet")
    s.add_component("Connector_Generic:Conn_01x02", "J1", value, (25.4, 50.8))
    s.wire_pins("J1", {"1": "AC_IN", "2": "AC_N"})
    s.add_component("Device:Fuse", "F1", "1A", (50.8, 50.8))
    s.wire_pins("F1", {"1": "AC_IN", "2": "AC_L"})
    s.add_component("Device:L_Coupled", "L1", "10m", (76.2, 50.8))
    ends = [("AC_L", "AC_N"), ("AC_LF", "AC_NF")]
    sides: dict = {}
    for num in "1234":
        sides.setdefault(s._pin_out_dir("L1", num)[0], []).append(num)
    left, right = sides[-1], sides[1]
    s.wire_pins("L1", dict(zip(left + right, ends[0] + ends[1])) if across else
                {left[0]: "AC_L", left[1]: "AC_LF", right[0]: "AC_N", right[1]: "AC_NF"})
    s.add_component("Regulator_Linear:AMS1117-3.3", "U1", "AMS1117-3.3", (127.0, 50.8))
    s.wire_pins("U1", {"1": "AC_NF", "2": "OUT", "3": "AC_LF"})
    s.add_component("Device:R", "R1", "1k", (152.4, 50.8))
    s.wire_pins("R1", {"1": "OUT", "2": "AC_NF"})
    return s.save(tmp_path, readable=False)


@pytest.mark.parametrize("site", [True, False])
@pytest.mark.parametrize("across", [False, True])
def test_the_site_copy_reads_from_the_inlet_through_the_fuse_and_choke(
        tmp_path, site, across):
    """mains-psu: the connector symbol has its pins on the left, so the fuse
    was drawn left of the inlet that feeds it, and the choke stood off the
    line with its input and output on the same side. In the site's copy the
    line runs J1, F1, L1, U1. Twins: a choke drawn across is not turned, and
    a run on the board itself leaves both as they were."""
    top = _mains_in(tmp_path, across)
    before = sl.netlist(top)
    drawn = sl.Sheet(top)
    fed = {p.num for s in drawn.syms if s.ref == "L1" for p in s.visible_pins()
           if {"AC_L", "AC_N"} & set(drawn.pin_net[(s.key(), p.num)].names())}
    assert len(fed) == 2
    _report, code = sl.run(top, tmp_path / "site" if site else None)
    assert code == 0
    out = tmp_path / "site" / top.name if site else top
    assert not sl.diff_netlists(before, sl.netlist(out))
    sheet = sl.Sheet(out)
    at = {s.ref: s for s in sheet.syms if not s.is_power}
    x = {ref: s.at[0] for ref, s in at.items()}
    assert (x["J1"] < x["F1"]) == site
    choke = at["L1"]
    assert (choke.at[2] % 180 == 90) == (site and not across)
    if site:
        assert x["F1"] < x["L1"] < x["U1"]
        px = {p.num: choke.pin_page(p)[0] for p in choke.visible_pins()}
        assert max(px[n] for n in fed) < min(px[n] for n in px if n not in fed)


def _bleed(tmp_path: Path, rail: str = "LINE") -> Path:
    """mains-psu's bleed pair in small: R2 over R1, wired at MID, and R1's far
    pin on RAIL by name alone, while RAIL's wire runs by from R3 to R4."""
    s = schlib.Sheet("bleed")
    for ref, x, y in (("R2", 50.8, 50.8), ("R1", 50.8, 66.04), ("R3", 76.2, 50.8), ("R4", 101.6, 50.8)):
        s.add_component("Device:R", ref, "1M", (x, y))
    top = s.save(tmp_path, readable=False)
    at = {q.ref: sorted(q.pin_page(p)[::-1] for p in q.visible_pins())
          for q in sl.Sheet(top).syms}
    ends = {ref: [(x, y) for y, x in ps] for ref, ps in at.items()}

    def wire(*pts):
        return "".join(f'(wire (pts (xy {a[0]:g} {a[1]:g}) (xy {b[0]:g} {b[1]:g})) '
                       '(stroke (width 0) (type default)))\n' for a, b in zip(pts, pts[1:]))

    def label(name, p):
        return f'(label "{name}" (at {p[0]:g} {p[1]:g} 0) (effects (font (size 1.27 1.27)) (justify left)))\n'

    low = [(x, y + 5.08) for x, y in (ends["R3"][1], ends["R4"][1])]
    new = (wire(ends["R2"][1], ends["R1"][0]) + wire(ends["R3"][1], *low, ends["R4"][1])
           + label(rail, low[0]) + label(rail, ends["R1"][1]) + label("TOP", ends["R2"][0])
           + label("TOP", ends["R3"][0]) + label("END", ends["R4"][0]))
    t = top.read_text(encoding="utf-8")
    m = t.rindex("(sheet_instances")
    top.write_text(t[:m] + new + t[m:], encoding="utf-8")
    return top


@pytest.mark.parametrize("rail", ["LINE", "GND"])
def test_a_part_in_series_tied_by_a_name_is_seated_by_its_wire(tmp_path, rail):
    """mains-psu's R1, the second of two bleed resistors, said AC_LF at its
    far pin and nothing led there. It moves next to that wire and is wired at
    both ends. Twin: a ground is a name on purpose, so the part stays."""
    top = path = _bleed(tmp_path, rail)
    was, before = path.read_text(encoding="utf-8"), sl.netlist(top)
    assert was.count(f'(label "{rail}"') == 2
    done = sl._seat_series(path, top, before)
    now = path.read_text(encoding="utf-8")
    if rail == "GND":
        assert done == [] and now == was
        return
    assert done == ["R1"]
    assert now.count(f'(label "{rail}"') == 1
    assert not sl.diff_netlists(before, sl.netlist(top))


def test_a_seat_that_moves_the_netlist_is_undone(tmp_path, monkeypatch):
    top = path = _bleed(tmp_path)
    was, before = path.read_text(encoding="utf-8"), sl.netlist(top)
    monkeypatch.setattr(sl, "diff_netlists", lambda *_a: ["R1.1 moved"])
    assert sl._seat_series(path, top, before) == []
    assert path.read_text(encoding="utf-8") == was


LONG_TITLE = "mains-psu: PRIMARY, LETHAL (inlet, fuse, MOV, X caps, choke, NTC, bridge, bulk)"


def test_a_title_is_cut_where_it_reads_and_fits():
    """mains-psu's supply sheet: the title ran off the page at "NTC, bri"."""
    for text in (LONG_TITLE, "one: " + "word " * 40, "a, b, c " * 20):
        head, rest = sl._title_cut(text, sl.TITLE_ROOM, sl.TITLE_SIZE)
        assert head and rest and sl.ink_w(head) * sl.TITLE_SIZE / sl.TEXT_SIZE <= sl.TITLE_ROOM
        assert " ".join((head + " " + rest).replace(":", "").split()) == " ".join(text.replace(":", "").split())
    assert sl._title_cut("short: one", sl.TITLE_ROOM, sl.TITLE_SIZE) == ("short: one", "")
    assert sl._title_cut("x" * 200, sl.TITLE_ROOM, sl.TITLE_SIZE) == ("", "x" * 200)


@pytest.mark.parametrize("site", [True, False])
def test_only_the_site_copy_has_its_title_cut(tmp_path, site):
    """The rest of the title goes on the comment lines. Twin: a run on the
    board itself leaves the title as its author wrote it."""
    top = _mains_in(tmp_path)
    t = re.sub(r'\(title "[^"]*"\)', f'(title "{LONG_TITLE}")', top.read_text(encoding="utf-8"), count=1)
    assert LONG_TITLE in t
    top.write_text(t, encoding="utf-8")
    report, code = sl.run(top, tmp_path / "site" if site else None)
    assert code == 0 and bool(report.get("titles_fitted")) == site
    out = (tmp_path / "site" / top.name if site else top).read_text(encoding="utf-8")
    assert (LONG_TITLE in out) == (not site) and ("(comment 1 " in out) == site
    assert LONG_TITLE in top.read_text(encoding="utf-8")


@pytest.mark.parametrize("value, turned", [
    ("LINE IN R/GND/L", True), ("VIN 12V", True), ("DC INPUT", True),
    ("SPK L +/-", False), ("SERVO", False), ("HX PZ2.54-1x7P", False),
    ("AC IN/OUT", False), ("0.1 in header", False), ("MAIN", False)])
def test_only_a_connector_that_says_input_is_turned(tmp_path, value, turned):
    """pcb-0017-a: its speaker outputs J3 and J4 also lead into series parts,
    and turned like an inlet they stood left of the amplifier that drives
    them. flex-link's servo output and pcb-0021-a's header the same."""
    top = _mains_in(tmp_path, value=value)
    before = sl.netlist(top)
    _report, code = sl.run(top, tmp_path / "site")
    assert code == 0
    out = tmp_path / "site" / top.name
    assert not sl.diff_netlists(before, sl.netlist(out))
    x = {s.ref: s.at[0] for s in sl.Sheet(out).syms if not s.is_power}
    assert (x["J1"] < x["F1"]) == turned


@pytest.mark.parametrize("width", [25.4, 50.8, 76.2])
def test_root_labels_turn_before_the_page_is_fitted(tmp_path, width):
    """esp32c3-node's root: fitted first, the drawing went on an A5 with
    each label 1 mm too close to the frame to turn, so the names stayed
    written back over the boxes. Turned first, the page is sized to the
    labels as they end up. Twins: a narrower and a wider box, which fit
    either way."""
    root, ch = schlib.Sheet("rt"), schlib.Sheet("ch")
    ch.hier_pin("VBAT_SENSE", at=(50.8, 50.8))
    p = schlib.Project(root)
    p.add_sheet(ch, at=(101.6, 50.8), size=(width, 101.6), nets=list(ch.hier_pins))
    p.save(tmp_path)
    top = tmp_path / "rt.kicad_sch"
    # the way the old boards have it: angle 0, written back into the box
    old = re.sub(r'(\(label "[^"]*"\s+\(at [-\d.]+ [-\d.]+) 180\)', r"\1 0)",
                 top.read_text()).replace("(justify right", "(justify left")
    top.write_text(old)
    before = sl.netlist(top)
    report, code = sl.run(top)
    assert code == 0 and report["sheets"]["rt.kicad_sch"].get("labels_turned") == 1
    t = top.read_text()
    assert {a for a, _j in _angles(t).values()} == {180}
    (_s, _e, name, at), = sl._label_spans(t)
    assert sl._label_box(name, float(at.group(1)), float(at.group(2)), 180)[0] >= sl.FRAME
    assert not sl.diff_netlists(before, sl.netlist(top))


def _tia(tmp_path: Path, coupons: int, rail: bool = False) -> Path:
    """electrometer's TIA in small: U2's -IN on SUM, R1 and C1 across
    SUM/OUT, R2 in from IN, and `coupons` guard coupons that sort before U2
    with a pin on SUM each. RAIL: +5V comes in on J4 and goes on out of J5,
    through C2, as pd-trigger's VBUS ran J1 to J2."""
    s = schlib.Sheet("tia")
    if rail:
        s.add_component("Connector:Conn_01x02_Pin", "J4", "5V IN", (25.4, 152.4))
        s.wire_pins("J4", {"1": "+5V", "2": "GND"})
        s.add_component("Device:C", "C2", "10u", (63.5, 152.4))
        s.wire_pins("C2", {"1": "+5V", "2": "GND"})
        s.add_component("Connector:Conn_01x02_Pin", "J5", "5V OUT", (101.6, 152.4))
        s.wire_pins("J5", {"1": "+5V", "2": "GND"})
    s.add_component("Amplifier_Operational:OPA1641", "U2", "OPA1641", (152.4, 76.2))
    s.wire_pins("U2", {"2": "SUM", "3": "GND", "6": "OUT", "7": "+5V", "4": "GND"})
    s.add_component("Device:R", "R1", "100M", (50.8, 101.6))
    s.wire_pins("R1", {"1": "SUM", "2": "OUT"})
    s.add_component("Device:C", "C1", "10p", (63.5, 101.6))
    s.wire_pins("C1", {"1": "SUM", "2": "OUT"})
    s.add_component("Device:R", "R2", "1M", (76.2, 101.6))
    s.wire_pins("R2", {"1": "IN", "2": "SUM"})
    s.add_component("Connector:Conn_01x02_Pin", "J1", "IN", (25.4, 50.8))
    s.wire_pins("J1", {"1": "IN", "2": "GND"})
    s.add_component("Connector:Conn_01x02_Pin", "J3", "OUT", (203.2, 50.8))
    s.wire_pins("J3", {"1": "OUT", "2": "GND"})
    for i in range(coupons):
        s.add_component("Connector:Conn_01x03_Pin", f"CP{i + 1}", "coupon",
                        (101.6 + 25.4 * i, 25.4))
        s.wire_pins(f"CP{i + 1}", {"1": "SUM", "2": f"G{i}", "3": "GND"})
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    s.power_flag("+5V", (50.8, 127.0), sym="power:+5V")
    return s.save(tmp_path, readable=False)


def _without_labels(text: str) -> str:
    """The sheet with every label cut out, so only wires join pins."""
    out, i = [], 0
    opener = re.compile(r"\((?:label|global_label|hierarchical_label) ")
    while (m := opener.search(text, i)) is not None:
        out.append(text[i:m.start()])
        depth, j = 0, m.start()
        while True:
            c = text[j]
            if c == '"':
                j = text.index('"', j + 1)
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        i = j + 1
    out.append(text[i:])
    return "".join(out)


@pytest.mark.parametrize("coupons,typed", [(2, True), (2, False), (1, True), (0, True)])
def test_an_op_amps_feedback_loop_is_wired_not_labelled(tmp_path, coupons, typed):
    """electrometer U201: CP201, a guard coupon on SUM1, sorted first and
    took R201/C201 into its own column, and SUM1, on seven pins in four
    blocks, was labelled on every pin, so the TIA loop read as names. The
    op-amp keeps the parts from its output back to its -IN, and the pins of a labelled net
    that sit in one block are wired there and named once. Twins: with one
    coupon or none SUM is small enough to wire whole, as before; and the
    loop is found by pin name when the library draws every pin passive, as
    electrometer's ADA4530 does."""
    path = _tia(tmp_path, coupons)
    if not typed:
        raw = path.read_text(encoding="utf-8")
        # every pin passive, named as the ADA4530 names them
        names = {"output": "OUT", "-": "\u2013IN", "+": "+IN"}
        flat = re.sub(
            r'\(pin (input|output) (.*?)\(name "([^"]*)"',
            lambda m: (f'(pin passive {m.group(2)}(name '
                       f'"{names.get(m.group(1)) if m.group(1) == "output" else names.get(m.group(3), m.group(3))}"'),
            raw, flags=re.S)
        assert flat != raw
        path.write_text(flat, encoding="utf-8")
    before = sl.netlist(path)
    text, report, _ = sl.redraw(sl.Sheet(path))
    out = tmp_path / "out.kicad_sch"
    out.write_text(text, encoding="utf-8")
    assert not sl.diff_netlists(before, sl.netlist(out))
    assert ("SUM" in report["labelled_nets"]) == (coupons == 2)
    bare = tmp_path / "bare.kicad_sch"
    bare.write_text(_without_labels(text), encoding="utf-8")
    sheet = sl.Sheet(bare)
    sym = {s.ref: s for s in sheet.syms}

    def net(ref, pin):
        return sheet.pin_net[(sym[ref].key(), pin)].id

    for ref in ("R1", "C1"):
        assert net(ref, "1") == net("U2", "2")      # SUM, by wire
        assert net(ref, "2") == net("U2", "6")      # OUT, by wire
    if coupons == 2:
        # the loop's SUM carries one name, not one per pin
        assert text.count('(label "SUM"') == 1 + coupons


_FLANGE = """(kicad_sch (lib_symbols (symbol "t:R_Flange"
  (symbol "R_Flange_0_1"
    (rectangle (start -1.016 -2.54) (end 1.016 2.54))
    {note})
  (symbol "R_Flange_1_1"
    (pin passive line (at 0 3.81 270) (length 1.27) (name "RF") (number "1"))
    (pin passive line (at 0 -3.81 90) (length 1.27) (name "GND") (number "2"))))))"""
_NOTE = ('(text "GND via 2x flange straps" (at {x} -3.2 0)'
         ' (effects (font (size 0.8 0.8)) (justify {j})))')


def _flange_geo(note=_NOTE.format(x=1.6, j="left")):
    import sexpdata
    sr = sl.sr
    return sr.parse_lib_symbols(sexpdata.loads(_FLANGE.format(note=note)))["t:R_Flange"]


class _Flange(sl.Sym):
    """rf-load's R1 at (128.27, 67.31): a 50 ohm flange resistor standing up,
    with a note written in its symbol, below and right of the body."""

    def __init__(self, geo):
        self.ref, self.value, self.uuid, self.unit = "R1", "50R 500W", "u-r1", 1
        self.at, self.new_at, self.mirror, self.geo = (128.27, 67.31, 0.0), None, None, geo
        self.is_power = self.is_flag = False
        self.numbers_shown, self.names_outside = False, False
        self.pins = [sl.Pin("1", "RF", "passive", 0, 3.81, 270.0, 0, False, 1.27),
                     sl.Pin("2", "GND", "passive", 0, -3.81, 90.0, 0, False, 1.27)]


def test_a_note_in_a_symbol_does_not_draw_its_name_onto_it(monkeypatch):
    # rf-load: R1's note "GND via 2x flange straps" counted as body, so the
    # box its name is centred on ran down to the note and the name sat on it
    def settle(sym):
        fields = {sym.uuid: None}
        sl._settle_text(sl.Drawing(None, 0), fields, [sym])
        return fields[sym.uuid]

    geo = _flange_geo()
    r1 = _Flange(geo)
    assert sl.passive_like(r1)
    (note,) = r1.note_boxes()
    assert note[0] > 129 and note[1] > 69.5          # right of and below the body
    assert r1.body_box()[2] >= note[2] - 1e-9        # the old box takes it in
    shape = r1.body_box(notes=False)
    assert abs(shape[2] - 129.286) < 1e-3 and abs(shape[3] - 71.12) < 1e-3


    def boxes(fields):
        ob = sl.Boxes()
        ob.add(note)
        return [ob.hits(sl.text_box(t, fields[k][:2], fields[k][2]))
                for k, t in (("Reference", "R1"), ("Value", "50R 500W"))]

    # as drawn now: beside the body, clear of the note, kept where it goes
    spots = sl._field_spots(_Flange(geo))
    assert 0 < spots["Reference"][0] - shape[2] < 2.54
    assert boxes(spots) == [0, 0]
    assert settle(_Flange(geo)) == spots
    # twins: the same part with no note sits exactly where the noted one does
    bare = _flange_geo(note="")
    assert bare["notes"] == [] and sl.sr.lib_shape(bare) == bare["graphics"]
    assert sl._field_spots(_Flange(bare)) == spots
    assert settle(_Flange(bare)) == settle(_Flange(geo))
    # a note on the other side, above-left, is kept clear too
    left = _flange_geo(note=_NOTE.format(x=-1.6, j="right").replace("-3.2", "3.2"))
    (nb,) = _Flange(left).note_boxes()
    assert nb[2] < 128.27 and nb[3] < 64.77
    got = settle(_Flange(left))
    ob = sl.Boxes()
    ob.add(nb)
    assert all(ob.hits(sl.text_box(t, got[k][:2], got[k][2])) == 0
               for k, t in (("Reference", "R1"), ("Value", "50R 500W")))
    # the old way, for the record: placed round the stretched box the name
    # leaves its part (8 mm off, centred on body and note) and then has to
    # dodge the note-and-body union as one block, so it moves again
    monkeypatch.setattr(sl, "NOTES_IN_FIELD_BOX", True)
    far = sl._field_spots(_Flange(geo))
    assert far["Reference"][0] - shape[2] > 5
    assert settle(_Flange(geo)) != far


def test_a_field_is_centred_by_its_drawn_width():
    """A left-set field is written centred, so its centre is the drawn width
    on from the spot: a long value guessed 1.1 mm a letter started left of its
    spot, on its own part's body (pcb-0005-a's RT401)."""
    v = "10k B3950 +-1% NTC 0603"
    form = sl._property_form("Value", v, (100.0, 50.0), "left", False, 90.0)
    x = float(re.search(r"\(at (\S+) ", form).group(1))
    drawn = sl.text_box(v, (100.0, 50.0), "left")
    assert abs((x - sl.ink_w(v) / 2) - drawn[0]) < 1e-3
    assert 100.0 + sl.text_w(v) / 2 - sl.ink_w(v) / 2 < drawn[0] - 1.0    # the old way
    form = sl._property_form("Value", v, (100.0, 50.0), "right", False, 0.0)
    x = float(re.search(r"\(at (\S+) ", form).group(1))
    assert abs((x + sl.ink_w(v) / 2) - sl.text_box(v, (100.0, 50.0), "right")[2]) < 1e-3


def test_a_hanging_parts_pitch_leaves_its_drawn_text():
    """The next hanging part sits past this one's text as drawn: by the 1.1 mm
    a letter guess pcb-0007-a's R201 hung 25.4 mm from R202 and its value,
    2.1 mm wider drawn than guessed, ran onto R202's body."""
    from types import SimpleNamespace
    v = "100R 2010 1% 750mW"
    pitch = sl._shunt_pitch(SimpleNamespace(ref="R201", value=v))
    assert pitch - sl.SHUNT_TEXT >= sl.ink_w(v)
    assert sl.snap_up(sl.text_w(v) + sl.SHUNT_TEXT) < pitch    # the old pitch was short


def test_an_upright_parts_text_may_end_off_the_grid_clear_of_a_wire():
    """pcb-0007-a's R201: its value, right-set at 2.54 left of the part, ended
    on the grid line of the wire running down beside it; the spot half a step
    further out clears that wire."""
    r1 = _Flange(_flange_geo())
    b = r1.body_box(notes=sl.NOTES_IN_FIELD_BOX)
    cx = (b[0] + b[2]) / 2
    wx = sl.snap(cx - 2.54)
    wire = sl.Boxes()
    wire.add((wx - 0.05, b[1] - 10, wx + 0.05, b[3] + 10))
    spots = [p["Value"] for p in sl._part_field_places(r1) if p["Value"][2] == "right"]
    assert any(wire.hits(sl.text_box(r1.value, s[:2], s[2])) for s in spots)
    assert any(not wire.hits(sl.text_box(r1.value, s[:2], s[2])) for s in spots)


def test_a_multi_unit_symbol_keeps_each_units_notes():
    import sexpdata
    lib = sl.sr.parse_lib_symbols(sexpdata.loads("""(kicad_sch (lib_symbols
      (symbol "t:Dual"
        (symbol "Dual_1_1" (rectangle (start 0 0) (end 2 2))
          (text "A side" (at 3 0 0) (effects (font (size 1 1))))
          (pin passive line (at 0 0 0) (length 1) (name "a") (number "1")))
        (symbol "Dual_2_1" (rectangle (start 0 0) (end 2 2))
          (pin passive line (at 0 0 0) (length 1) (name "b") (number "2"))))))"""))["t:Dual"]
    u1, u2 = lib["units"][1], lib["units"][2]
    assert len(u1["notes"]) == 1 and u2["notes"] == []
    assert len(sl.sr.lib_shape(u1)) == 1 and len(sl.sr.lib_shape(u2)) == 1
    assert len(lib["notes"]) == 1


def test_a_label_is_justified_the_way_its_angle_faces():
    text = ('(hierarchical_label "PD_INT" (shape input) (at 10 20 180)\n'
            '  (effects (font (size 1.27 1.27)) (justify left)) (uuid "a"))\n'
            '(label "SDA" (at 10 30 0) (effects (font (size 1.27 1.27)) (justify right bottom)) (uuid "b"))\n'
            '(global_label "VBUS" (shape input) (at 10 40 270) (effects (font (size 1.27 1.27)) (justify right)) (uuid "c"))\n'
            '(label "SCL" (at 10 50 90) (effects (font (size 1.27 1.27)) (justify left bottom)) (uuid "d"))\n')
    out, n = sl.match_label_justify(text)
    assert n == 2
    assert '(at 10 20 180)\n  (effects (font (size 1.27 1.27)) (justify right))' in out
    assert '(at 10 30 0) (effects (font (size 1.27 1.27)) (justify left bottom))' in out
    # labels already right stay as they were
    assert '(at 10 40 270) (effects (font (size 1.27 1.27)) (justify right))' in out
    assert '(at 10 50 90) (effects (font (size 1.27 1.27)) (justify left bottom))' in out
    assert sl.match_label_justify(out) == (out, 0)


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_a_hand_drawn_sheet_gets_its_labels_justified_with_the_netlist_kept(tmp_path):
    # pd-trigger-epr's mcu sheet is skipped as already wired, and its labels
    # at 180 were left-justified, so kicad-cli wrote them over other wires;
    # here labels at 0 are right-justified, the same fault the other way
    path = _board(tmp_path)
    text, _r, _b = sl.redraw(sl.Sheet(path))
    flipped, k = re.subn(r'(\(label "[^"]+" \(at [-\d.]+ [-\d.]+ 0\)[^()]*'
                         r'\(effects \(font \(size [\d.]+ [\d.]+\)\) \(justify )left',
                         r'\1right', text)
    assert k, "the redrawn demo has no label at 0 to flip"
    path.write_text(flipped, encoding="utf-8")
    assert sl.Sheet(path).hand_drawn()
    before = sl.netlist(path)
    report, code = sl.run(path)
    assert code == 0, report
    rep = report["sheets"][path.name]
    assert rep["status"] == "skipped" and rep["labels_justified"] == k
    assert sl.match_label_justify(path.read_text(encoding="utf-8"))[1] == 0
    assert sl.netlist(path) == before


def _value_on_its_body(tmp_path: Path) -> tuple[Path, str]:
    """The demo board drawn and wired, then R1's value put on R1's own body:
    a hand-drawn sheet with a part name schem_layout would skip."""
    path = _board(tmp_path)
    report, code = sl.run(path)
    assert code == 0 and report["sheets"][path.name]["status"] == "redrawn", report
    sheet = sl.Sheet(path)
    r1 = next(s for s in sheet.syms if s.ref == "R1")
    fd = next(f for f in sl._wired_fields(sheet) if f["sym"] is r1 and f["name"] == "Value")
    a, b = fd["span"]
    text = sheet.text[:a] + f'(at {sl.fmt(r1.at[0])} {sl.fmt(r1.at[1])}{fd["rest"]})' + sheet.text[b:]
    path.write_text(text, encoding="utf-8")
    assert sl.Sheet(path).hand_drawn()
    return path, text


def _r1_value(path: Path) -> tuple[float, float]:
    sheet = sl.Sheet(path)
    return next(f["at"] for f in sl._wired_fields(sheet)
                if f["sym"].ref == "R1" and f["name"] == "Value")


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_the_site_copy_of_a_wired_sheet_moves_text_off_a_part(tmp_path):
    # electrometer analog, bms-4s afe and lite-main are skipped as already
    # wired, so their names stayed on pins and parts in the site's drawing;
    # the site's copy (--out-dir) now steps each one clear, the source keeps it
    import schem_lint as lint
    path, src = _value_on_its_body(tmp_path / "b")
    cli = sl._cli()
    assert lint.measure(path, cli)["text_part"] >= 1
    before = sl.netlist(path)
    report, code = sl.run(path, out_dir=tmp_path / "view")
    assert code == 0, report
    rep = report["sheets"][path.name]
    # R1's value off its body, and a GND name nearer another net's wire
    # than lint's TOUCH_WIRE (0.8 mm), stepped clear of it
    assert rep["status"] == "skipped" and rep["text_moved"] == 2
    copy = tmp_path / "view" / path.name
    now = lint.measure(copy, cli)
    assert now["text_part"] == 0
    assert all(now[k] == 0 for k in ("text_text", "text_touch", "text_wire", "mark_wire"))
    assert sl.netlist(copy) == before
    # R1's value moved, and not far
    (x0, y0), (x1, y1) = _r1_value(path), _r1_value(copy)
    assert 0 < math.hypot(x1 - x0, y1 - y0) <= sl.WIRED_REACH
    assert '(fields_autoplaced no)' in copy.read_text(encoding="utf-8")
    assert path.read_text(encoding="utf-8") == src
    # in place, with no copy, the board's text is never touched
    report, code = sl.run(path)
    assert code == 0 and "text_moved" not in report["sheets"][path.name]
    assert path.read_text(encoding="utf-8") == src


def test_a_long_value_is_tied_to_the_part_it_starts_at():
    # pcb-0023-a's mounting holes: H2's value runs from its anchor out over
    # H3, so its middle is nearer H3's anchor than H3's own value's is
    def field(ref, x, y):
        return {"sym": ref, "value": "MountingHole_M3_Pad", "at": (x, y), "words": []}

    def word(x, y):
        return (x, y - 0.9, x + 21.1, y + 0.9, "MountingHole_M3_Pad")

    h3, h2 = field("H3", 293.37, 219.71), field("H2", 285.75, 222.25)
    rest = sl._wired_ink(None, [h3, h2], [word(285.75, 222.25), word(293.37, 219.71)])
    assert rest == []
    assert h2["words"] == [word(285.75, 222.25)[:4]]
    assert h3["words"] == [word(293.37, 219.71)[:4]]


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_the_site_copy_of_a_sheet_with_boxes_moves_text_off_a_part(tmp_path):
    # pcb-0023-a's top sheet: skipped for its sheet boxes, its mounting holes
    # kept their names on their own pads; the box's edges are ink to the pass
    import schem_lint as lint
    root, ch = schlib.Sheet("rt"), schlib.Sheet("ch")
    ch.hier_pin("SIG", at=(50.8, 50.8))
    root.add_component("Device:R", "R1", "10k", (93.98, 63.5))
    root.wire_pins("R1", {"1": "SIG", "2": "SIG"})
    p = schlib.Project(root)
    p.add_sheet(ch, at=(101.6, 50.8), size=(25.4, 25.4), nets=list(ch.hier_pins))
    p.save(tmp_path / "b")
    top = tmp_path / "b" / "rt.kicad_sch"
    sheet = sl.Sheet(top)
    fd = next(f for f in sl._wired_fields(sheet) if f["name"] == "Value")
    a, b = fd["span"]
    x, y = fd["sym"].at[:2]
    src = sheet.text[:a] + f'(at {sl.fmt(x)} {sl.fmt(y)}{fd["rest"]})' + sheet.text[b:]
    top.write_text(src, encoding="utf-8")
    before = sl.netlist(top)
    report, code = sl.run(top, out_dir=tmp_path / "view")
    assert code == 0, report
    rep = report["sheets"][top.name]
    assert rep["why"] == "has sheet boxes or buses" and rep["text_moved"] >= 1, rep
    copy = tmp_path / "view" / top.name
    assert sl.netlist(copy) == before
    sheet = sl.Sheet(copy)
    fields = sl._wired_fields(sheet)
    pdf = tmp_path / "rt.pdf"
    sl.kicad([sl._cli(), "sch", "export", "pdf", "-o", str(pdf), str(copy)], check=True)
    sl._wired_ink(sheet, fields, lint.words(pdf))
    fd = next(f for f in fields if f["name"] == "Value")
    assert fd["words"]
    assert sl._box_gap(fd["words"][0], sl._own_ink(sheet)[id(fd["sym"])]) >= sl.WIRED_OFF - 0.01
    lines = sl._wired_fixed(sheet)[0]
    box = sl.sr._kids(sheet.root, "sheet")[0]
    (sx, sy), h = sl.sr._nums(sl.sr._kid(box, "at"))[:2], sl.WIRE_HALF
    top_edge = pytest.approx((sx - h, sy - h, sx + 25.4 + h, sy + h))
    assert any(ln == top_edge for ln in lines)
    assert not any(sl._ink_meets(fd["words"][0], ln, 0.0) for ln in lines)
    # in place, with no copy, the board's text is never touched
    report, code = sl.run(top)
    assert code == 0 and "text_moved" not in report["sheets"][top.name]


def _c1_value(path: Path, sheet) -> tuple[dict, tuple, tuple]:
    """C1's value with its printed words, C1's body on its centre lines, and
    the same body out to the edge of its lines."""
    import schem_lint as lint
    fields = sl._wired_fields(sheet)
    pdf = path.with_suffix(".pdf")
    sl.kicad([sl._cli(), "sch", "export", "pdf", "-o", str(pdf), str(path)], check=True)
    sl._wired_ink(sheet, fields, lint.words(pdf))
    fd = next(f for f in fields if f["sym"].ref == "C1" and f["name"] == "Value")
    line = next(b for b, s in sl._wired_fixed(sheet)[1] if s is fd["sym"])
    return fd, line, sl._own_ink(sheet)[id(fd["sym"])]


@pytest.mark.parametrize("reach", [sl.WIRED_REACH, 0.0])
@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_a_value_on_the_drawn_edge_of_its_plates_steps_off(tmp_path, monkeypatch, reach):
    # electrometer's C201: "10pF" was clear of its plates' centre lines but
    # not of the plates as drawn, half a line width further out. With no whole
    # step to take (reach 0; pcb-0023-a's C566, a wire just below its value)
    # it is nudged the least that clears them
    path = _board(tmp_path / "b")
    report, code = sl.run(path)
    assert code == 0, report
    # beside the plates, then up to 0.1 mm off their centre line's end
    dx = 6.0
    for step in range(2):
        sheet = sl.Sheet(path)
        fd, line, drawn = _c1_value(path, sheet)
        c1, (a, b) = fd["sym"], fd["span"]
        if step:
            dx = fd["at"][0] - c1.at[0] - (fd["words"][0][0] - line[2] - 0.1)
        path.write_text(sheet.text[:a] + f'(at {sl.fmt(c1.at[0] + dx)} {sl.fmt(c1.at[1])}'
                        f'{fd["rest"]})' + sheet.text[b:], encoding="utf-8")
    fd, line, drawn = _c1_value(path, sl.Sheet(path))
    assert line[2] < fd["words"][0][0] < drawn[2]
    before, was = sl.netlist(path), fd["at"]
    monkeypatch.setattr(sl, "WIRED_REACH", reach)
    report, code = sl.run(path, out_dir=tmp_path / "view")
    assert code == 0, report
    copy = tmp_path / "view" / path.name
    fd, _, drawn = _c1_value(copy, sl.Sheet(copy))
    assert sl._box_gap(fd["words"][0], drawn) >= sl.WIRED_OFF - 0.01
    if not reach:
        assert 0 < math.dist(was, fd["at"]) < sl.WIRED_STEP
    assert sl.netlist(copy) == before


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_a_text_move_that_changes_the_netlist_is_undone(tmp_path, monkeypatch):
    path, src = _value_on_its_body(tmp_path / "b")
    real = sl.diff_netlists

    def fake(a, b):
        # only the text pass's own check is told a net moved
        if sys._getframe(1).f_code.co_name in ("_settle_wired_text", "tries"):
            return ["a net moved"]
        return real(a, b)

    monkeypatch.setattr(sl, "diff_netlists", fake)
    # the redraw that comes after the pass has tests of its own
    monkeypatch.setattr(sl, "_wired_redrawn", lambda p, t, b, base, *a: (None, base))
    copy = tmp_path / "view" / path.name
    report, code = sl.run(path, out_dir=tmp_path / "view")
    assert code == 0 and "text_moved" not in report["sheets"][path.name], report
    assert copy.read_text(encoding="utf-8") == src



@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_a_name_with_a_clean_spot_moves_before_one_with_only_a_spare(tmp_path, monkeypatch):
    # harvest's VSTOR and GND overlap: VSTOR, first in the file, has no spot
    # clear of others' tips. Given its spare first, it left GND nothing to step
    # off, lint refused the spare, and the two stayed overlapping
    path = _board(tmp_path / "b")
    report, code = sl.run(path)
    assert code == 0, report
    sheet = sl.Sheet(path)
    first, second = [f for f in sl._wired_fields(sheet)
                     if f["name"] == "Value" and not f["sym"].is_power][:2]
    a, b = second["span"]
    x, y = first["at"]
    path.write_text(sheet.text[:a] + f'(at {sl.fmt(x)} {sl.fmt(y)}{first["rest"]})'
                    + sheet.text[b:], encoding="utf-8")
    ref, other = first["sym"].ref, second["sym"].ref
    monkeypatch.setattr(sl, "_strays", lambda boxes, sym, bodies, tips=(): sym.ref == ref)
    copy = tmp_path / "view" / path.name
    report, code = sl.run(path, out_dir=tmp_path / "view")
    assert code == 0, report
    at = {f["sym"].ref: f["at"] for f in sl._wired_fields(sl.Sheet(copy)) if f["name"] == "Value"}
    assert at[ref] == (x, y)
    assert at[other] != (x, y)


def _wired_tia(tmp_path: Path) -> Path:
    """_tia with two coupons, drawn and saved: SUM is labelled on each
    coupon and once at U2, so the sheet is a drawn one with a label loop."""
    path = _tia(tmp_path, 2)
    text, _r, _b = sl.redraw(sl.Sheet(path))
    path.write_text(text, encoding="utf-8")
    sl._fit(path)
    assert sl.Sheet(path).hand_drawn()
    return path


def _paper(path: Path) -> str:
    return re.search(r'\(paper "([^"]*)"\)', path.read_text(encoding="utf-8")).group(1)


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_the_site_copy_of_a_wired_sheet_wires_its_label_loops_and_fits_a_smaller_paper(tmp_path):
    # electrometer analog: U201's feedback parts sat far left, tied on by
    # the SUM1 and OUT1 labels alone, and a cap row hung 30 mm past an A3;
    # the site's copy draws the loop as wires and moves the row inside
    import schem_lint as lint
    path = _wired_tia(tmp_path / "b")
    src, paper = path.read_text(encoding="utf-8"), _paper(path)
    cli = sl._cli()
    was = lint.measure(path, cli)
    before = sl.netlist(path)
    report, code = sl.run(path, out_dir=tmp_path / "view")
    assert code == 0, report
    rep = report["sheets"][path.name]
    assert rep["status"] == "skipped" and "SUM" in rep["loops_wired"], rep
    copy = tmp_path / "view" / path.name
    assert sl.netlist(copy) == before
    papers = [n for n, _w, _h in schlib.PAPERS]
    assert rep["paper"] == _paper(copy)
    assert papers.index(_paper(copy)) < papers.index(paper)
    # the labels stay; the copy has more wire than the source
    assert copy.read_text(encoding="utf-8").count('(label "SUM"') == src.count('(label "SUM"')
    assert copy.read_text(encoding="utf-8").count("(wire") > src.count("(wire")
    now = lint.measure(copy, cli)
    assert not [k for k, v in now.items() if isinstance(v, int) and v > was[k]], (was, now)
    assert path.read_text(encoding="utf-8") == src


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
@pytest.mark.parametrize("step", ["_loops_in_order", "_repack_wired"])
def test_a_loop_or_repack_that_changes_the_netlist_is_undone(tmp_path, monkeypatch, step):
    path = _wired_tia(tmp_path / "b")
    real = sl.diff_netlists

    def fake(a, b):
        # only this step's own check (or one nested in it) is told a net moved
        if sys._getframe(1).f_code.co_qualname.split(".")[0] == step:
            return ["a net moved"]
        return real(a, b)

    monkeypatch.setattr(sl, "diff_netlists", fake)
    report, code = sl.run(path, out_dir=tmp_path / "view")
    rep = report["sheets"][path.name]
    assert code == 0, report
    key = "loops_wired" if step == "_loops_in_order" else "paper"
    assert key not in rep, rep
    assert sl.netlist(tmp_path / "view" / path.name) == sl.netlist(path)


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_a_name_printed_on_a_wire_is_drawn_before_the_others(tmp_path, monkeypatch):
    """bldc-drive's MCU_HSE_XO, first by name, took the room MCU_NRST's run
    needed, and MCU_NRST's label stayed on a wire: that name goes first."""
    path = _wired_tia(tmp_path / "b")
    before, seen, names = sl.netlist(path), [], ["MCU_HSE_XO", "MCU_NRST"]
    monkeypatch.setattr(sl, "_wired_parts", lambda _s: (
        {}, {i: {n} for i, n in enumerate(names * 2)}))
    monkeypatch.setattr(sl, "_draw_loops", lambda _p, todo, *a: seen.append(list(todo)))
    sl._wire_label_loops(path, path, before)
    assert seen == [names]
    wire = next(w for w in sl.Sheet(path).wires if len(w) == 2)
    (x0, y0), (x1, y1) = wire
    x, y = (x0 + x1) / 2, (y0 + y1) / 2
    monkeypatch.setattr(sl, "_loop_words", lambda _p: [(x - 1, y - 1, x + 1, y + 1, names[-1])])
    sl._wire_label_loops(path, path, before)
    assert seen[1:] == [names[::-1], names]


@pytest.mark.parametrize("struck_first, by_name, want", [
    (1, 2, ["B", "A"]), (2, 1, ["A", "B"]), (1, 1, ["B", "A"])])
def test_the_name_order_with_the_lower_counts_stays(
        tmp_path, monkeypatch, struck_first, by_name, want):
    """bldc-drive's IO_CANL, printed on a wire and so drawn first, took the
    room IO_CANH's run needed, and IO_CANH's two labels stayed overlapped:
    both orders are drawn, and the sheet with fewer faults is kept."""
    path = _wired_tia(tmp_path / "b")
    came = path.read_text(encoding="utf-8")
    (x0, y0), (x1, y1) = next(w for w in sl.Sheet(path).wires if len(w) == 2)
    x, y = (x0 + x1) / 2, (y0 + y1) / 2
    monkeypatch.setattr(sl, "_wired_parts", lambda _s: ({}, {i: {n} for i, n in enumerate("ABAB")}))
    monkeypatch.setattr(sl, "_loop_words", lambda _p: [(x - 1, y - 1, x + 1, y + 1, "B")])

    def draw(p, _top, _before, order, *_a):
        assert p.read_text(encoding="utf-8") == came
        p.write_text("".join(order), encoding="utf-8")
        return list(order)

    monkeypatch.setattr(sl, "_loops_in_order", draw)
    monkeypatch.setattr(sl, "_measure", lambda _l, p, _c: {
        "text_text": {"BA": struck_first, "AB": by_name}[p.read_text(encoding="utf-8")],
        "examples": {}})
    assert sl._wire_label_loops(path, path, None) == want
    assert path.read_text(encoding="utf-8") == "".join(want)


@pytest.mark.parametrize("packed, repacked, want", [
    (0, None, ("A3", 1, "old+packed+settled")),
    (2, 0, ("A3", 2, "old+settled+packed+settled")),
    (2, 2, (None, 1, "old+settled")),
    (2, None, (None, 1, "old+settled"))])
def test_a_repack_that_ends_worse_than_the_settled_sheet_is_dropped(
        tmp_path, monkeypatch, packed, repacked, want):
    """rf-plasma's ctrl went to a smaller page with 7 name overlaps, and had
    9 once settled there: the repack is tried on the settled sheet, or the
    sheet keeps its page."""
    path = tmp_path / "s.kicad_sch"
    path.write_text("old", encoding="utf-8")

    def add(word, got):
        path.write_text(path.read_text(encoding="utf-8") + "+" + word, encoding="utf-8")
        return got

    def repack(*_a):
        after = "settled" in path.read_text(encoding="utf-8")
        return None if after and repacked is None else add("packed", "A3")

    over = {"old+settled": 1, "old+packed+settled": 1 + packed,
            "old+settled+packed+settled": 1 + (repacked or 0)}
    monkeypatch.setattr(sl, "_cli", lambda: "")
    monkeypatch.setattr(sl, "_repack_wired", repack)
    monkeypatch.setattr(sl, "_settle_wired_text", lambda *_a: add("settled", 1))
    monkeypatch.setattr(sl, "_measure", lambda *_a: {
        "text_text": over[path.read_text(encoding="utf-8")], "examples": {}})
    assert (*sl._repack_and_settle(path, path, {}), path.read_text(encoding="utf-8")) == want


def test_gap_shifts_close_only_bands_no_group_reaches_into():
    """Fix O: pd-trigger's site copy kept empty columns 40, 21 and 19 mm
    wide; everything past such a band slides back to GAP_KEEP cells."""
    a = ("a", {(0, 0), (10, 5)})
    b = ("b", {(40, 0), (45, 0)})        # 29 empty columns after a
    c = ("c", {(44, 30), (60, 30)})      # overlaps b in x: no gap
    d = ("d", {(70, 0)})                 # 9 empty columns: kept
    k = sl.GAP_KEEP
    assert sl._gap_shifts([a, b, c, d], 0) == [0, 29 - k, 29 - k, 29 - k + 9 - k]
    # rows: a 0..5, b/d 0, c 30: one band of 24 empty rows
    assert sl._gap_shifts([a, b, c, d], 1) == [0, 0, 24 - k, 0]
    assert sl._gap_shifts([a, ("e", set())], 0) == [0, 0]


def test_a_tied_unit_split_up_costs_its_spread_and_its_distance():
    """adfbe's note on fix N: a unit placed piece by piece counts where its
    pieces landed, so a window splitting a tied block ranks after one that
    keeps it whole (a whole move adds the same measure)."""
    assert sl._split_far([]) == 0
    assert sl._split_far([(5, 5, 4)]) == 0
    assert sl._split_far([(0, 0, 4), (10, 3, 4)]) == 13
    # with a staying partner: plus the size-weighted middle's distance to it
    near = {(0, 0), (2, 0)}
    assert sl._split_far([(0, 0, 3), (4, 0, 1)], near) == 4 + abs(1 - 1)
    assert sl._split_far([(10, 0, 1)], near) == 9


def test_a_notes_lines_move_as_one_group(tmp_path):
    """pcb-0005-a's power note was one text per line; packed line by line,
    its last line landed beside the one above it. Lines overlapping in x and
    NOTE_LEAD or less apart are one group; a note further off is its own."""
    path = _wired_tia(tmp_path / "b")
    text = path.read_text(encoding="utf-8")
    note = ('(text "{w}" (exclude_from_sim no) (at {x} {y} 0)'
            ' (effects (font (size 1.27 1.27)) (justify left)))')
    lines = [note.format(w="FIRST LINE OF A NOTE", x=10.16, y=200.66),
             note.format(w="its second line", x=7.62, y=205.74),
             note.format(w="a note of its own", x=10.16, y=228.6)]
    end = text.rstrip().rfind(")")
    path.write_text(text[:end] + "\n".join(lines) + "\n)\n", encoding="utf-8")
    text = path.read_text(encoding="utf-8")
    groups = sl._wired_groups(path)
    assert groups
    words = [sorted(re.match(r'\(text "([^"]*)"', text[a:b]).group(1)
                    for a, b in spans if text[a:b].startswith("(text "))
             for spans, _c in groups]
    words = [w for w in words if w]
    assert sorted(words) == [["FIRST LINE OF A NOTE", "its second line"],
                             ["a note of its own"]]


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
@pytest.mark.parametrize("spoil", [None, "words", "lint", "netlist"])
def test_closing_gaps_is_undone_on_a_lint_rise_or_a_netlist_change(tmp_path, monkeypatch, spoil):
    """A word more is no fault: hv-inverter's smaller page printed one more
    border letter, and that alone kept its empty columns open."""
    import schem_lint as lint
    path = _wired_tia(tmp_path / "b")
    src, before = path.read_text(encoding="utf-8"), sl.netlist(path)
    if len(sl._wired_groups(path)) < 2:
        pytest.skip("one wired group")
    # every group past the first slides back one cell in x
    monkeypatch.setattr(sl, "_gap_shifts",
                        lambda groups, axis, keep=sl.GAP_KEEP:
                        [0] + [1 if axis == 0 else 0] * (len(groups) - 1))
    if spoil == "netlist":
        monkeypatch.setattr(sl, "diff_netlists", lambda a, b: ["changed"])
    if spoil in ("lint", "words"):
        real, calls = lint.measure, []

        def measure(p, cli):
            m = dict(real(p, cli))
            calls.append(1)
            if len(calls) > 1:
                m["words" if spoil == "words" else "wire_cross"] += 1
            return m
        monkeypatch.setattr(lint, "measure", measure)
    closed = sl._close_gaps(path, path, before)
    assert sl.netlist(path) == before
    if spoil in ("lint", "netlist"):
        assert closed == [] and path.read_text(encoding="utf-8") == src
    else:
        assert closed == ["x"] and path.read_text(encoding="utf-8") != src


def test_a_gather_brings_a_tied_chain_together_and_leaves_the_main_group():
    """pd-trigger: D2 (ZBIAS) and R6/R7 (ZBIAS, HV_B) sat as islands far
    from Q1 (HV_B); the chain gathers by Q1, and the big group never moves."""
    big = {(i, j) for i in range(100) for j in range(60)}
    q1 = {(200 + i, 100 + j) for i in range(6) for j in range(6)}
    r67 = {(400 + i, 10 + j) for i in range(4) for j in range(8)}
    d2 = {(20 + i, 200 + j) for i in range(4) for j in range(4)}
    groups = [("big", big, [("VBUS", (99, 30))]),
              ("q1", q1, [("HV_B", (205, 103))]),
              ("r67", r67, [("HV_B", (400, 12)), ("ZBIAS", (403, 16))]),
              ("d2", d2, [("ZBIAS", (20, 201))])]
    plan = dict(sl._gather_plan(groups))
    assert "big" not in plan and set(plan) <= {"q1", "r67", "d2"} and plan
    at = {k: {(c[0] + plan.get(k, (0, 0))[0], c[1] + plan.get(k, (0, 0))[1]) for c in cs}
          for k, cs, _l in groups}
    # nothing lands on another group
    keys = list(at)
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            assert not at[a] & at[b], (a, b)

    def gap(a, b):
        return min(abs(p[0] - q[0]) + abs(p[1] - q[1]) for p in at[a] for q in at[b])
    # the chain sits together: each tie is far shorter than it was
    assert gap("d2", "r67") < 40 and gap("r67", "q1") < 40
    # an untied group stays put
    lone = groups + [("lone", {(300, 300)}, [("NC1", (300, 300))])]
    assert "lone" not in dict(sl._gather_plan(lone))


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_a_redrawn_sheet_site_copy_wires_short_ties_and_keeps_the_netlist(tmp_path):
    """Fix H: a sheet schem_layout redraws (not one the generator wired) gets
    the gather, short-loop, repack and settle passes in the --out-dir copy;
    the source is never touched and the copy's netlist is the source's."""
    import schem_lint as lint
    path = _tia(tmp_path / "b", 2)
    src = path.read_text(encoding="utf-8")
    before = sl.netlist(path)
    report, code = sl.run(path, out_dir=tmp_path / "view")
    rep = report["sheets"][path.name]
    assert code == 0 and rep["status"] == "redrawn", report
    assert "site_passes" not in rep, rep
    copy = tmp_path / "view" / path.name
    assert sl.netlist(copy) == before
    assert path.read_text(encoding="utf-8") == src
    now = lint.measure(copy, sl._cli())
    assert now["text_text"] == 0 and now["text_touch"] == 0, now


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
@pytest.mark.parametrize("step", ["_gather_islands", "_lift_feet", "_pull_tails",
                                  "_loops_in_order", "_site_wire_redrawn"])
def test_a_redrawn_site_pass_that_changes_the_netlist_is_undone(tmp_path, monkeypatch, step):
    path = _tia(tmp_path / "b", 2)
    real = sl.diff_netlists

    def fake(a, b):
        if sys._getframe(1).f_code.co_qualname.split(".")[0] == step:
            return ["a net moved"]
        return real(a, b)

    monkeypatch.setattr(sl, "diff_netlists", fake)
    report, code = sl.run(path, out_dir=tmp_path / "view")
    rep = report["sheets"][path.name]
    assert code == 0, report
    if step == "_gather_islands":
        assert "groups_gathered" not in rep, rep
    elif step == "_lift_feet":
        assert "groups_lifted" not in rep, rep
    elif step == "_pull_tails":
        assert "tails_pulled" not in rep, rep
    elif step == "_loops_in_order":
        assert "loops_wired" not in rep, rep
    else:
        assert rep["site_passes"].startswith("undone"), rep
        assert not {"groups_gathered", "loops_wired", "paper", "text_moved",
                    "tails_pulled", "groups_lifted"} & set(rep)
    monkeypatch.setattr(sl, "diff_netlists", real)
    assert sl.netlist(tmp_path / "view" / path.name) == sl.netlist(path)


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
@pytest.mark.parametrize("undo", [False, True])
def test_a_rail_between_connectors_is_wired_in_the_site_copy_only(tmp_path, monkeypatch, undo):
    """Fix I: a supply rail on two connectors' pins gets a wire in the
    --out-dir copy; the source is untouched, the netlist kept, and a run
    that moves the netlist is undone."""
    path = _tia(tmp_path / "b", 2, rail=True)
    src = path.read_text(encoding="utf-8")
    assert [n.name() for n in sl._rail_tie_nets(sl.Sheet(path))] == ["+5V"]
    # fix K's lift sets J4 and J5 by C2, the rail's other foot: no tie left
    monkeypatch.setattr(sl, "_lift_feet", lambda *a, **k: 0)
    real = sl.diff_netlists
    if undo:
        def fake(a, b):
            if sys._getframe(1).f_code.co_qualname.split(".")[0] == "_wire_rail_ties":
                return ["a net moved"]
            return real(a, b)
        monkeypatch.setattr(sl, "diff_netlists", fake)
    report, code = sl.run(path, out_dir=tmp_path / "view")
    monkeypatch.setattr(sl, "diff_netlists", real)
    rep = report["sheets"][path.name]
    assert code == 0, report
    if undo:
        assert "rails_wired" not in rep, rep
    else:
        assert rep.get("rails_wired") == ["+5V"], rep
    assert path.read_text(encoding="utf-8") == src
    assert sl.netlist(tmp_path / "view" / path.name) == sl.netlist(path)


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_a_rail_the_first_round_left_is_wired_after_the_late_moves(tmp_path, monkeypatch):
    """pd-trigger: VBUS, its 5 A path from J1 to J2, had no clear run until
    the blocks had settled, and stayed arrows."""
    path = _tia(tmp_path / "b", 2, rail=True)
    monkeypatch.setattr(sl, "_lift_feet", lambda *a, **k: 0)
    real, calls = sl._wire_rail_ties, []

    def blocked_at_first(*a, **k):
        calls.append(1)
        return [] if len(calls) == 1 else real(*a, **k)

    monkeypatch.setattr(sl, "_wire_rail_ties", blocked_at_first)
    report, code = sl.run(path, out_dir=tmp_path / "view")
    rep = report["sheets"][path.name]
    assert code == 0 and len(calls) == 2, report
    assert rep.get("rails_wired") == ["+5V"], rep
    assert sl.netlist(tmp_path / "view" / path.name) == sl.netlist(path)


def test_a_repack_moves_only_the_group_past_the_smaller_paper():
    _n, w, h = next(p for p in schlib.PAPERS if p[0] == "A4")
    area = schlib._usable(w, h)
    x0 = math.ceil((area[0] + schlib.FIT_MARGIN) / sl.G) + 4
    y0 = math.ceil((area[1] + schlib.FIT_MARGIN) / sl.G) + 4
    big = {(x0 + i, y0 + j) for i in range(30) for j in range(20)}
    # a small group well past the right edge of an A4
    far = {(x0 + 200 + i, y0 + j) for i in range(4) for j in range(3)}
    plan = sl._repack_plan([("big", big), ("far", far)], w, h, 2, 1)
    assert plan is not None and [s for s, _d in plan] == ["far"]
    (_s, (dx, dy)), = plan
    moved = {(c[0] + dx, c[1] + dy) for c in far}
    # clear of the big group by the pad, and inside the window
    assert not any((c[0] + ex, c[1] + ey) in big for c in moved
                   for ex in (-1, 0, 1) for ey in (-1, 0, 1))
    assert max(c[0] for c in moved) < x0 + 200
    # The first pass leaves two halves apart. A late retry keeps the anchor fixed.
    twin = {(c[0] + 200, c[1]) for c in big}
    assert sl._repack_plan([("big", big), ("twin", twin)], w, h, 2, 1) is None
    late = sl._repack_plan([("big", big), ("twin", twin)], w, h, 2, 1, anchor=big, after_shortcut=True)
    assert late and [name for name, _ in late] == ["twin"]


def test_a_repack_window_holds_on_the_circuit_given_not_a_bigger_note():
    # rf-de-20m's hk note, 28 lines as one group, outweighed the buck: held
    # on the note, the window left the circuit to move, too much of the sheet
    _n, w, h = next(p for p in schlib.PAPERS if p[0] == "A4")
    area = schlib._usable(w, h)
    x0 = math.ceil((area[0] + schlib.FIT_MARGIN) / sl.G) + 4
    y0 = math.ceil((area[1] + schlib.FIT_MARGIN) / sl.G) + 4
    circuit = {(x0 + i, y0 + j) for i in range(20) for j in range(15)}
    parts = [(f"p{k}", {(x0 + 14 * k + i, y0 + 20 + j) for i in range(10)
                        for j in range(10)}) for k in range(6)]
    note = {(x0 + 150 + i, y0 + j) for i in range(12) for j in range(30)}
    groups = [("circuit", circuit), *parts, ("note", note)]
    plan = sl._repack_plan(groups, w, h, 2, 1, anchor=circuit)
    assert plan is not None and [s for s, _d in plan] == ["note"]
    assert sl._repack_plan(groups, w, h, 2, 1) is None

def test_groups_tied_by_a_signal_label_are_repacked_as_one_unit():
    """Fix K: groups that share a signal label move with one offset, so a
    block drawn as three groups (pd-trigger's HV_B/ZBIAS) is not scattered;
    a shared rail or ground is no tie."""
    a = ("a", {(0, 0)})
    b = ("b", {(5, 0), (6, 0)})
    c = ("c", {(9, 9)})
    names = {id("a"): {"HV_B", "GND"}, id("b"): {"HV_B"}, id("c"): {"GND", "+5V"}}
    units = sl._repack_units([a, b, c], names)
    assert units == [[a, b], [c]]
    assert sl._repack_units([a, b, c], None) == [[a], [b], [c]]
    _n, w, h = next(p for p in schlib.PAPERS if p[0] == "A4")
    area = schlib._usable(w, h)
    x0 = math.ceil((area[0] + schlib.FIT_MARGIN) / sl.G) + 4
    y0 = math.ceil((area[1] + schlib.FIT_MARGIN) / sl.G) + 4
    big = {(x0 + i, y0 + j) for i in range(30) for j in range(20)}
    p = {(x0 + 400 + i, y0 + j) for i in range(3) for j in range(3)}
    q = {(x0 + 406 + i, y0 + j) for i in range(3) for j in range(3)}
    groups = [("big", big), ("p", p), ("q", q)]
    names = {id("p"): {"FB_B"}, id("q"): {"FB_B"}}
    plan = dict(sl._repack_plan(groups, w, h, 2, 1, names))
    assert plan["p"] == plan["q"]
    # one tied to a group that stays lands beside it, not just anywhere
    lone = [("big", big), ("p", p)]
    near = dict(sl._repack_plan(lone, w, h, 2, 1, {id("big"): {"HV_B"}, id("p"): {"HV_B"}}))
    free = dict(sl._repack_plan(lone, w, h, 2, 1))
    dx, dy = near["p"]
    assert all(x0 - 6 <= c[0] + dx <= x0 + 35 and y0 - 6 <= c[1] + dy <= y0 + 25
               for c in p)
    assert near["p"] != free["p"]



def test_a_tied_block_is_repacked_beside_its_partner_not_by_the_least_move():
    """Fix N: pd-trigger's D5/D2 block, tied to Q1's by FB_K and HV_B, hung
    under an A3. Moving both blocks as one kept it stacked under Q1's,
    and that plan won on the least move; the block now lands by Q1."""
    _n, w, h = next(p for p in schlib.PAPERS if p[0] == "A3")

    def box(x0, y0, x1, y1):
        return {(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)}

    def rim(x0, y0, x1, y1):    # a block's ink is thin: its edge will do
        return box(x0, y0, x1, y1) - box(x0 + 1, y0 + 1, x1 - 1, y1 - 1)
    groups = [("u1", box(118, 39, 184, 118)), ("j1", box(136, 119, 167, 149)),
              ("q1", rim(326, 141, 352, 214)), ("d2", rim(320, 222, 351, 264))]
    names = {id("q1"): {"FB_K", "HV_B"}, id("d2"): {"FB_K", "HV_B"}}
    plan = dict(sl._repack_plan(groups, w, h, 2, 2, names))
    q = plan.get("q1", (0, 0))
    dx, dy = plan["d2"]
    qx0, qy0, qx1, qy1 = 326 + q[0], 141 + q[1], 352 + q[0], 214 + q[1]
    # its box starts within a few cells of Q1's box, not under it at a gap
    gx = max(0, 320 + dx - qx1, qx0 - (351 + dx))
    gy = max(0, 222 + dy - qy1, qy0 - (264 + dy))
    assert gx + gy <= 6, (plan, gx, gy)


def test_a_label_justify_never_comes_from_its_property():
    text = ('(global_label "VBUS" (shape input) (at 10 40 180) (fields_autoplaced yes)\n'
            '  (property "Intersheetrefs" "${INTERSHEET_REFS}" (at 0 0 0)\n'
            '    (effects (font (size 1.27 1.27)) (justify left) hide)) (uuid "c"))\n')
    out, n = sl.match_label_justify(text)
    # the property's justify is left alone; the label, with none of its own,
    # gets the one its angle wants
    assert n == 1
    assert ('(at 10 40 180) (effects (font (size 1.27 1.27)) (justify right)) '
            '(fields_autoplaced yes)') in out
    assert '(justify left) hide)' in out
    assert sl.match_label_justify(out) == (out, 0)


def test_a_label_with_no_justify_gets_the_one_its_angle_wants():
    # kicad-cli 10 draws effects with no justify centred, half the name back
    # over its own wire, at any angle; a label with no effects at all draws
    # from its anchor, so one at 0 or 90 is already as its angle wants
    text = ('(label "A" (at 10 20 180) (effects (font (size 1.27 1.27))) (uuid "a"))\n'
            '(label "B" (at 10 30 270) (effects (font (size 1.27 1.27)) hide) (uuid "b"))\n'
            '(label "C" (at 10 40 0) (effects (font (size 1.27 1.27))) (uuid "c"))\n'
            '(label "D" (at 10 50 90) (uuid "d"))\n'
            '(label "E" (at 10 60 180) (uuid "e"))\n'
            '(label "F" (at 10 70 0) (effects (font (size 1.27 1.27)) (justify bottom)) (uuid "f"))\n')
    out, n = sl.match_label_justify(text)
    assert n == 5
    assert '(at 10 20 180) (effects (font (size 1.27 1.27)) (justify right))' in out
    assert '(at 10 30 270) (effects (font (size 1.27 1.27)) hide (justify right))' in out
    assert '(at 10 40 0) (effects (font (size 1.27 1.27)) (justify left))' in out
    assert '(label "D" (at 10 50 90) (uuid "d"))' in out
    assert '(at 10 60 180) (effects (font (size 1.27 1.27)) (justify right))' in out
    assert '(at 10 70 0) (effects (font (size 1.27 1.27)) (justify left bottom))' in out
    assert sl.match_label_justify(out) == (out, 0)


def test_a_lone_part_tied_by_three_names_gathers_and_by_two_stays():
    """Fix I: pd-trigger's CH224K (U1) is over GATHER_SHARE of the ink but
    under GATHER_LONE, tied to its DIP switch's group by CFG1-3: it moves by
    it. With two ties both are too big to move."""
    big = {(i, j) for i in range(60) for j in range(40)}         # 2400
    sw = {(300 + i, 10 + j) for i in range(35) for j in range(20)}   # 700
    u1 = {(500 + i, 200 + j) for i in range(30) for j in range(20)}  # 600
    assert 0.1 < len(u1) / (len(big) + len(sw) + len(u1)) < 0.25

    def groups(names):
        return [("big", big, [("VBUS", (59, 20))]),
                ("sw", sw, [(n, (300, 10 + k)) for k, n in enumerate(names)]),
                ("u1", u1, [(n, (500, 200 + k)) for k, n in enumerate(names)])]
    plan = dict(sl._gather_plan(groups(["CFG1", "CFG2", "CFG3"])))
    assert "u1" in plan and "big" not in plan
    plan = dict(sl._gather_plan(groups(["CFG1", "CFG2"])))
    assert not plan


def test_a_label_counts_as_level_when_its_text_runs_wider_than_tall():
    assert sl._level({(0, 0), (1, 0), (2, 0)})
    assert not sl._level({(0, 0), (0, 1), (0, 2)})
    assert not sl._level(set())


def test_a_kept_label_counts_as_crossed_only_when_a_leg_runs_through_its_words():
    ws = [(10.0, 9.4, 14.0, 10.6, "HV_OK"), (30.0, 9.4, 34.0, 10.6, "HV_OK")]
    at = (10.0, 10.0)
    assert sl._seg_box((12.0, 20.0), (12.0, 5.0)) == (12.0, 5.0, 12.0, 20.0)
    # an upright leg through the near label's words
    assert sl._crosses("HV_OK", at, ws, [sl._seg_box((12.0, 20.0), (12.0, 5.0))])
    # a leg clear of them, and one through the far label only
    assert not sl._crosses("HV_OK", at, ws, [sl._seg_box((16.0, 20.0), (16.0, 5.0))])
    assert not sl._crosses("HV_OK", at, ws, [sl._seg_box((32.0, 20.0), (32.0, 5.0))])
    # another net's words at the same spot are not this label's
    assert not sl._crosses("FB_B", at, ws, [sl._seg_box((12.0, 20.0), (12.0, 5.0))])


def _pin_sym(name, pins, lines=3, extra=""):
    poly = "(polyline (pts (xy 0 0) (xy 1 1)))" * lines
    ps = "".join(
        f'(pin passive line (at 0 {k} 0) (length {ln}) '
        f'(name "{nm}" (effects (font (size 1.27 1.27)))) '
        f'(number "{num}" (effects (font (size 1.27 1.27)))))'
        for k, (nm, num, ln) in enumerate(pins))
    return (f'(symbol "x:{name}" {extra}(symbol "{name}_0_1" {poly}) '
            f'(symbol "{name}_1_1" {ps}))')


def _pin_sheet(*syms):
    return ('(kicad_sch (version 20231120) (generator "t")\n'
            f'  (lib_symbols {" ".join(syms)})\n)\n')


def test_pin_names_on_a_drawn_part_and_long_numbers_are_hidden():
    """Fix I: the BC847BS printed E, B, C across its transistors and the
    USB-C's "A1-B12" ran into its own pin name; a plain box keeps its text."""
    drawn = _pin_sym("Q", [("E", "1", 2.54), ("B", "2", 2.54), ("C", "3", 2.54)])
    box = _pin_sym("U", [("VDD", "1", 2.54), ("GND", "2", 2.54), ("OUT", "3", 2.54)],
                   lines=0)
    longnum = _pin_sym("J", [("GND", "A1-B12", 2.54), ("VBUS", "A4", 2.54),
                             ("CC1", "A5", 2.54)], lines=0)
    hidden = _pin_sym("H", [("E", "1", 2.54), ("B", "2", 2.54), ("C", "3", 2.54)],
                      extra="(pin_names (hide yes)) ")
    text = _pin_sheet(drawn, box, longnum, hidden)
    ins = sl._crowded_pin_text(text)
    assert len(ins) == 2, ins
    out = text
    for at, s in sorted(ins, reverse=True):
        out = out[:at] + s + out[at:]
    q = out[out.index('(symbol "x:Q"'):out.index('(symbol "x:U"')]
    j = out[out.index('(symbol "x:J"'):out.index('(symbol "x:H"')]
    u = out[out.index('(symbol "x:U"'):out.index('(symbol "x:J"')]
    assert "(pin_names (hide yes))" in q and "pin_numbers" not in q
    assert "(pin_numbers (hide yes))" in j and "pin_names" not in j
    assert "hide" not in u
    assert out.count("(", 0) == out.count(")")


def test_a_connector_ref_is_told_from_other_parts():
    assert all(sl._CONNECTOR.match(r) for r in ("J1", "P2", "CN3", "X1", "USB1", "j4"))
    assert not any(sl._CONNECTOR.match(r) for r in ("U1", "JP1", "R1", "SW1", "XTAL1"))


def test_cutting_a_form_takes_its_indent_and_line():
    text = "(a\n  (b 1)\n  (c 2)\n)\n"
    a = text.index("(b")
    b = text.index(")", a) + 1
    assert sl._cut_span(text, a, b) == "(a\n  (c 2)\n)\n"


def test_a_lead_takes_its_own_partner_along_to_the_connector():
    """Fix J: pd-trigger's U1 goes to J1 (CC1, CC2) as the lead, and SW1's
    group, tied to U1 only (CFG1-3), joins U1 first so the two arrive
    together rather than SW1 left behind at U1's old spot."""
    j1 = {(i, j) for i in range(40) for j in range(40)}               # 1600
    u1 = {(400 + i, 300 + j) for i in range(20) for j in range(20)}   # 400
    sw = {(600 + i, 10 + j) for i in range(10) for j in range(10)}    # 100
    groups = [("j1", j1, [("CC1", (39, 10)), ("CC2", (39, 12))]),
              ("u1", u1, [("CC1", (400, 300)), ("CC2", (400, 302)),
                          ("CFG1", (419, 310)), ("CFG2", (419, 312)), ("CFG3", (419, 314))]),
              ("sw", sw, [("CFG1", (600, 10)), ("CFG2", (600, 12)), ("CFG3", (600, 14))])]
    plan = dict(sl._gather_plan(groups, anchors=("j1",)))
    assert "j1" not in plan and "u1" in plan and "sw" in plan, plan
    at = {k: {(c[0] + plan.get(k, (0, 0))[0], c[1] + plan.get(k, (0, 0))[1]) for c in cs}
          for k, cs, _l in groups}

    def gap(a, b):
        return min(abs(p[0] - q[0]) + abs(p[1] - q[1]) for p in at[a] for q in at[b])
    assert not at["j1"] & at["u1"] and not at["u1"] & at["sw"] and not at["j1"] & at["sw"]
    assert gap("u1", "j1") < 40 and gap("sw", "u1") < 40, plan


def test_a_group_goes_to_the_partner_it_shares_a_signal_with_not_a_rail():
    """Fix J: D5 (VIND, FB_K) went to R2's corner by VIND, a name on four
    groups; it goes to Q1, which shares only FB_K with it."""
    def box(x, y, n):
        return {(x + i, y + j) for i in range(n) for j in range(n)}
    d5 = box(500, 10, 4)
    groups = [("big", box(0, 0, 60), [("VIND", (59, 10))]),
              ("q1", box(300, 300, 30), [("FB_K", (300, 305))]),
              ("r2", box(10, 400, 30), [("VIND", (13, 400))]),
              ("c9", box(200, 100, 30), [("VIND", (200, 100))]),
              ("d5", d5, [("VIND", (500, 10)), ("FB_K", (503, 13))])]
    plan = dict(sl._gather_plan(groups))
    assert set(plan) == {"d5"}, plan
    moved = {(c[0] + plan["d5"][0], c[1] + plan["d5"][1]) for c in d5}
    near = min(abs(p[0] - q[0]) + abs(p[1] - q[1]) for p in moved for q in groups[1][1])
    assert near < 30, plan


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_a_pulled_tail_is_kept_only_when_the_netlist_holds(tmp_path, monkeypatch):
    """Fix J: _pull_tails tries each candidate's texts and keeps one only
    if the netlist is the same and no schem_lint count rises; a text that
    renames a net is put back."""
    path = _tia(tmp_path / "b", 2)
    src = path.read_text(encoding="utf-8")
    before = sl.netlist(path)
    renamed = src.replace('(label "SUM"', '(label "SUMX"', 1)
    assert sl.diff_netlists(before, sl.netlist(_write(tmp_path / "r", path.name, renamed)))
    cands = [{"ref": "R1", "pin": "1"}]
    monkeypatch.setattr(sl, "_fit", lambda p: None)
    monkeypatch.setattr(sl, "_pull_cands",
                        lambda p, tried: [c for c in cands if (c["ref"], c["pin"]) not in tried])
    monkeypatch.setattr(sl, "_pull_texts", lambda p, c: [renamed])
    assert sl._pull_tails(path, path, before) == []
    assert path.read_text(encoding="utf-8") == src
    monkeypatch.setattr(sl, "_pull_texts", lambda p, c: [renamed, src + "\n"])
    assert sl._pull_tails(path, path, before, keep=["R1"]) == []     # set there on purpose
    assert sl._pull_tails(path, path, before) == ["R1"]
    assert sl.netlist(path) == before


def _write(d: Path, name: str, text: str) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(text, encoding="utf-8")
    return d / name


def test_a_jogged_run_drags_its_right_angle_arms_and_stubs_the_rest():
    """Fix K: pd-trigger's CFG1 and CFG3 ran down one line either side of
    CFG2; _jog_tries moves one run off the line, stretching the wire that
    meets it at a right angle and stubbing an end with nothing to drag."""
    text = ('(kicad_sch\n\t(wire (pts (xy 10 10) (xy 10 30)) (stroke (width 0) (type default)) (uuid "a"))\n'
            '\t(wire (pts (xy 10 10) (xy 13 10)) (stroke (width 0) (type default)) (uuid "b"))\n'
            '\t(sheet_instances)\n)\n')
    tries = sl._jog_tries(text, (10.0, 10.0, 10.0, 30.0), "t")
    by = {}
    for t in tries:
        ws = {tuple(float(v) for v in m.groups()) for m in sl._WIRE_FORM.finditer(t)}
        run = [w for w in ws if w[0] == w[2] and abs(w[3] - w[1]) == 20]
        assert len(run) == 1, ws
        by[run[0][0]] = ws
        assert t.count("(") == t.count(")")
    assert 12.54 in by and 7.46 in by, sorted(by)
    # moved right: the arm shrinks to 12.54..20 and the far end gets a stub
    assert (12.54, 10.0, 13.0, 10.0) in by[12.54] and (10.0, 30.0, 12.54, 30.0) in by[12.54]
    # moved left: the arm stretches
    assert (7.46, 10.0, 13.0, 10.0) in by[7.46]
    # twin: a step that would flip the arm (past x 13) is not tried
    assert 13.81 not in by and 15.08 not in by and 11.27 in by, sorted(by)
    # a run that isn't one wire is left alone
    assert sl._jog_tries(text, (10.0, 10.0, 10.0, 40.0), "t") == []


def test_a_value_nearer_another_part_than_its_own_strays():
    """pd-trigger's R13 "4.7k" printed between R13 and D6 and read as D6's."""
    from types import SimpleNamespace as NS
    r13, d6 = NS(is_power=False), NS(is_power=False)
    bodies = [((0.0, 0.0, 6.0, 2.0), r13), ((0.0, 5.0, 6.0, 8.0), d6)]
    assert sl._strays([(1.0, 3.0, 4.0, 4.5)], r13, bodies)        # by D6's top
    assert not sl._strays([(1.0, 2.4, 4.0, 3.4)], r13, bodies)    # under R13
    gnd = NS(is_power=True)
    assert not sl._strays([(1.0, 3.0, 4.0, 4.5)], gnd, bodies)    # mark_wire's to judge


def test_a_named_net_that_would_cross_is_left_to_its_labels_in_the_site_copy(monkeypatch):
    # another net's wire runs the whole height between the two pins, so the
    # only way across it crosses: with keep_cross 0 that way is not drawn
    pins = [((0, 5), "A", "1"), ((10, 5), "B", "1")]
    monkeypatch.setattr(sl, "_pin_groups", lambda dr, net: list(pins))
    for keep, wired in ((None, True), (0, False)):
        dr = sl.Drawing(None, 0)
        dr.add_path(sl.Net(2), [(5, y) for y in range(-2, 13)])
        missed = sl._route_net(dr, sl.Net(1), (-2, -2, 12, 12), 1000, 4, keep_cross=keep)
        assert bool(dr.wires.get(1)) is wired
        assert len(missed) == (0 if wired else 1)


def test_a_dual_transistor_with_its_pins_on_top_and_bottom_is_turned_to_face_sideways():
    # pd-trigger's Q1: every pin up or down, so no strip could leave it
    from types import SimpleNamespace as NS
    sig, gnd = NS(rail=False), NS(rail=True)
    ups = {"1": (0, 1), "2": (0, 1), "3": (0, 1), "4": (0, -1), "5": (0, -1), "6": (0, -1)}
    nets = {"1": gnd, "4": gnd}

    def part(ref):
        def pin_out(p, at):
            d = ups[p.num]
            return (d[1], d[0]) if at[2] % 180 else d
        return NS(ref=ref, at=(0.0, 0.0, 0.0), key=lambda: ref, pin_out=pin_out,
                  visible_pins=lambda: [NS(num=n) for n in ups])
    sheet = NS(pin_net={(r, n): nets.get(n, sig) for r in ("Q1", "U1") for n in ups})
    assert sl._side_turn(sheet, part("Q1")) == 90.0
    assert sl._side_turn(sheet, part("U1")) == 0.0   # only a transistor is turned


@pytest.mark.parametrize("spread, follows", [(True, False), (False, True)])
def test_a_strip_stops_at_a_net_whose_parts_lead_many_ways(monkeypatch, spread, follows):
    # pd-trigger's VIND: its eight parts each lead somewhere else, and a strip
    # that reached it once ran on through all of them into Q1's block. A tank's
    # bank of parallel caps is as wide but leads only two ways: it is followed.
    from types import SimpleNamespace as NS

    def net(i):
        return NS(id=i, rail=False, ground=False, pins=[])
    nets = {k: net(k) for k in ["A", "W", "F", "S", "B", "G1", "G2", "G3", "G4"]}
    a, wide, far = nets["A"], nets["W"], nets["F"]
    links = {"R1": (a, wide), "R2": (wide, far), "R3": (a, nets["S"]),
             "R4": (nets["S"], nets["B"])}
    for k in range(1, sl.STRIP_FAN - 1):
        links[f"R{4 + k}"] = (wide, nets[f"G{k}"] if spread else far)
    parts = {r: NS(ref=r, key=lambda r=r: r) for r in links}
    for ref, (x, y) in links.items():
        x.pins.append((parts[ref], x))
        y.pins.append((parts[ref], y))

    def other(sheet, s, p):
        x, y = links[s.ref]
        return None, (y if p is x else x)
    monkeypatch.setattr(sl, "passive_like", lambda s: True)
    monkeypatch.setattr(sl, "_passives_on",
                        lambda n, used: [(s, p) for s, p in n.pins if s.ref not in used])
    monkeypatch.setattr(sl, "_other", other)
    monkeypatch.setattr(sl, "Strip", lambda: NS(items=[], up=0.0, down=0.0, cut=None))
    assert sl._fan_out(None, wide) == (sl.STRIP_FAN if spread else 2)
    strips = sl._build_strips(None, a, set())
    reached = {s.ref for st in strips for _, s, _, _ in st.items}
    assert ("R2" in reached) is follows
    assert {"R1", "R3", "R4"} <= reached
    # R3 shares A with R1: a branch of its own even when R1's line stops
    # (network-switch once ran C415's line on into the next part on its net)
    lines = [{s.ref for _, s, _, _ in st.items} for st in strips]
    assert not any({"R1", "R3"} <= line for line in lines)
    # a strip that stops at the wide net keeps it to name past its end
    assert any(st.cut is wide for st in strips) is not follows


def test_a_rail_only_group_gathers_to_the_biggest_group_on_its_rail():
    """pd-trigger: C5 is tied by VDD alone, and VDD sits on five groups (a
    rail). It went to the smallest holder, a lone PWR_FLAG, and stayed at
    the page's corner once CH224K joined its switch; it goes to the main
    group, where CH224K's VDD is, and the joined group keeps the rail's
    name so later ties still find it."""
    big = {(i, j) for i in range(80) for j in range(40)}
    ic = {(100 + i, 10 + j) for i in range(10) for j in range(10)}
    flag = {(300, 300), (301, 300)}
    r2 = {(250 + i, 200 + j) for i in range(3) for j in range(6)}
    c5 = {(400 + i, 20 + j) for i in range(3) for j in range(6)}
    groups = [("big", big, [("VDD", (79, 5)), ("CFG1", (79, 20))]),
              ("ic", ic, [("VDD", (109, 12)), ("CFG1", (100, 20))]),
              ("flag", flag, [("VDD", (300, 300))]),
              ("r2", r2, [("VDD", (250, 200))]),
              ("c5", c5, [("VDD", (401, 20))])]
    plan = dict(sl._gather_plan(groups))
    d = plan["c5"]
    at = {(x + d[0], y + d[1]) for x, y in c5}
    # by the main group (the IC joined it first), not by the flag or R2
    near = min(abs(p[0] - q[0]) + abs(p[1] - q[1]) for p in at for q in big | {
        (x + plan.get("ic", (0, 0))[0], y + plan.get("ic", (0, 0))[1]) for x, y in ic})
    assert near < 20
    assert min(abs(p[0] - 300) + abs(p[1] - 300) for p in at) > 100


def test_a_side_of_one_pull_up_per_pin_is_a_staircase():
    """pd-trigger: SW1's three CFG pins each have one 100k to VDD; they
    stood 80 mm tall stacked one strip per row. _stair_kind names such a
    side so each pull-up sits on its own pin's row, stepped out."""
    def strip(kind, cut=None):
        s = sl.Strip()
        s.items = [(kind, None, "1", "VDD")]
        s.cut = cut
        return s
    ups = [("1", None, [strip("up")]), ("2", None, [strip("up")]), ("3", None, [strip("up")])]
    assert sl._stair_kind(ups) == "up"
    assert sl._stair_kind([(p, n, [strip("down")]) for p, n, _s in ups]) == "down"
    assert sl._stair_kind(ups[:1]) is None                       # one pin: no stairs
    assert sl._stair_kind(ups[:2] + [("3", None, [strip("down")])]) is None
    assert sl._stair_kind(ups[:2] + [("3", None, [strip("series")])]) is None
    assert sl._stair_kind(ups[:2] + [("3", None, [])]) is None
    assert sl._stair_kind(ups[:2] + [("3", None, [strip("up", cut="X")])]) is None


def test_a_tail_by_a_crowded_pin_looks_in_a_wider_ring():
    """Fix Q: pd-trigger's C5 found no clear spot within PULL_ROOM of U1's
    VDD pin (SW1, J1 and the VDD flag round it) and stayed at the far
    corner; with none, the ring grows PULL_WIDEN times."""
    cand = {"tc": (100, 0), "qc": (0, 0), "tout": (-1, 0), "qout": (1, 0), "gain": 200}
    mine = {(100, 0), (101, 0)}
    r = sl.PULL_ROOM
    box = (-100, -100, 200, 100)
    # everything within the first ring is taken
    crowd = {(x, y) for x in range(-r - 2, r + 3) for y in range(-r - 2, r + 3)}
    got = sl._pull_clear(mine, crowd, box, cand)
    assert got, got
    assert all(max(abs(d[0] + 100), abs(d[1])) > r for _c, d in got)
    assert all(max(abs(d[0] + 100), abs(d[1])) <= r * sl.PULL_WIDEN for _c, d in got)
    # a clear first ring is used as before: nothing past it
    near = sl._pull_clear(mine, set(), box, cand)
    assert near and all(max(abs(d[0] + 100), abs(d[1])) <= r for _c, d in near)
    assert len(near) <= sl.PULL_SPOTS
    # and with no room in either, none
    full = {(x, y) for x in range(-100, 201) for y in range(-100, 101)}
    assert sl._pull_clear(mine, full, box, cand) == []


def test_a_power_name_past_its_glyph_reads_as_the_next_parts():
    # pd-trigger: a sideways GND's name past its tip sat by R14, not its glyph;
    # the pin tip the glyph stands on is its own and isn't held against it
    glyph = (10.0, 4.0, 12.0, 6.0)
    r14_body, own_tip = (20.0, 3.0, 24.0, 7.0), (12.0, 5.0, 12.0, 5.0)
    assert sl._stray_mark((15.0, 4.5, 19.5, 5.5), glyph, [r14_body])
    assert not sl._stray_mark((9.5, 2.0, 12.5, 3.5), glyph, [r14_body, own_tip])


def test_a_mark_among_labels_may_stand_on_a_longer_stub(tmp_path):
    """core's encoder GND hung between the ENC_A and ENC_B labels, its name
    over both: after the short stubs, longer ones carry it straight on."""
    sheet = sl.Sheet(_board(tmp_path))
    marks = [s for s in sheet.syms if s.is_power and s.value == "GND" and s.visible_pins()]
    got = [(s, sl._mark_long_tries(sheet, s)) for s in marks]
    got = [(s, tr) for s, tr in got if tr]
    assert got
    for s, tries in got:
        pc = sl.cell(s.pin_page(s.visible_pins()[0]))
        steps = [max(abs(nc[0] - pc[0]), abs(nc[1] - pc[1])) for nc, *_ in tries]
        assert steps == list(range(sl.MARK_REACH + 1, sl.MARK_LONG + 1))
        bb = s.body_box()
        for nc, jc, at, sp, _busy in tries:
            assert jc == pc and at[2] == s.at[2]           # its own point, not turned
            assert nc[0] == pc[0] or nc[1] == pc[1]        # a straight stub
            # the glyph moves with its pin, and the name stays past the glyph
            b = s.body_box(at=at)
            dx, dy = sl.pos(nc)[0] - sl.pos(pc)[0], sl.pos(nc)[1] - sl.pos(pc)[1]
            assert b == pytest.approx((bb[0] + dx, bb[1] + dy, bb[2] + dx, bb[3] + dy))
            assert not (b[0] < sp[0] < b[2] and b[1] < sp[1] < b[3])


def test_a_loop_run_keeps_the_lints_distance_from_a_power_symbol(tmp_path):
    """rf-plasma's ctrl: a run routed 0.5 mm past a GND's name was counted by
    mark_wire and barred. Every grid line mark_wire counts is a blocked cell."""
    import types
    import schem_lint as lint
    full = sl.Sheet(_board(tmp_path))
    marks = [s for s in full.syms if s.is_power and not s.is_flag and s.visible_pins()]
    assert marks
    hits = 0
    for s in marks:
        b = s.body_box()
        name = (b[0], b[3] + 0.3, b[0] + 3.3, b[3] + 1.6, s.value)
        blocked = sl._loop_marks(types.SimpleNamespace(syms=[s]), [name])
        one = types.SimpleNamespace(syms=[s], sym_net={id(s): "own"}, seg_net=["other"])
        c0 = sl.cell(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
        for dx in range(-8, 9):
            for dy in range(-8, 9):
                c = (c0[0] + dx, c0[1] + dy)
                x, y = sl.pos(c)
                if lint.mark_wire(one, [name], [(x, y, x, y)]):
                    hits += 1
                    assert c in blocked, (s.value, c)
    assert hits


def test_strays_holds_a_power_name_to_other_parts_pins_not_its_own_rail():
    import types
    gnd = types.SimpleNamespace(is_power=True, is_flag=False, value="GND")
    gnd2 = types.SimpleNamespace(is_power=True, is_flag=False, value="GND")
    r1 = types.SimpleNamespace(is_power=False, is_flag=False, value="10k")
    bodies = [((10.0, 4.0, 12.0, 6.0), gnd), ((14.0, 4.0, 16.0, 6.0), gnd2),
              ((30.0, 3.0, 34.0, 7.0), r1)]
    name = [(13.0, 4.5, 15.0, 5.5)]              # between two GND glyphs
    assert not sl._strays(name, gnd, bodies)
    # R1's pin reaching under the name makes it read as R1's
    tips = [((14.0, 5.0, 14.0, 5.0), r1)]
    assert sl._strays(name, gnd, bodies, tips)
    # a tip on its own glyph is the pin it stands on
    assert not sl._strays(name, gnd, bodies, [((12.0, 5.0, 12.0, 5.0), r1)])


def test_kicad_timeout_is_retried_with_a_longer_limit(monkeypatch):
    seen = []

    def slow_once(args, timeout, **kw):
        seen.append(timeout)
        if len(seen) == 1:
            raise sl.subprocess.TimeoutExpired(args, timeout)
        return sl.subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(sl.subprocess, "run", slow_once)
    assert sl.kicad(["kicad-cli", "x"]).returncode == 0
    assert seen == list(sl.KICAD_SECS) and seen[1] > seen[0]


def test_kicad_timeout_twice_is_raised(monkeypatch):
    def slow(args, timeout, **kw):
        raise sl.subprocess.TimeoutExpired(args, timeout)

    monkeypatch.setattr(sl.subprocess, "run", slow)
    with pytest.raises(sl.subprocess.TimeoutExpired):
        sl.kicad(["kicad-cli", "x"])


def test_shortcut_carries_label_and_preserves_pin_endpoints():
    chain = [(12.7, 12.7), (12.7, 25.4), (25.4, 25.4), (25.4, 12.7)]
    wires = [f'(wire (pts (xy {x} {y}) (xy {u} {v})))'
             for (x, y), (u, v) in zip(chain, chain[1:])]
    text = '(kicad_sch ' + ' '.join(wires) + ' (label "OUT" (at 12.7 25.4 0)))'
    pins = {(10, 10), (20, 10)}
    new = sl._shortcut(text, chain, pins, set(), "short")
    assert sl._WIRE_FORM.findall(new) == [("12.7", "12.7", "25.4", "12.7")]
    assert '(label "OUT" (at 13.97 12.7 0))' in new
    assert sl._shortcut(text, chain, pins, {(15, y) for y in range(5, 16)}, "blocked") is None


def test_shortcut_relocates_tee_to_nearer_bend():
    chain = [(12.7, 12.7), (12.7, 25.4), (38.1, 25.4), (38.1, 12.7)]
    wires = [f'(wire (pts (xy {x} {y}) (xy {u} {v})))'
             for (x, y), (u, v) in zip(chain, chain[1:])]
    text = ('(kicad_sch ' + ' '.join(wires) + ' (junction (at 38.1 12.7))'
            ' (wire (pts (xy 25.4 12.7) (xy 38.1 12.7)))'
            ' (wire (pts (xy 25.4 12.7) (xy 25.4 10.16)))'
            ' (wire (pts (xy 38.1 12.7) (xy 38.1 10.16))))')
    new = sl._shortcut(text, chain, {(10, 10), (20, 8), (30, 8)}, set(), "tee")
    assert sl._JUNCTION_AT.findall(new) == [("25.4", "12.7")]
    assert ("12.7", "12.7", "25.4", "12.7") in sl._WIRE_FORM.findall(new)


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_a_zero_ohm_supply_link_is_seated_by_its_loads(tmp_path, monkeypatch):
    """Fix R: pd-trigger's R14 (0R, VBUS to VIND) hung at the end of a long
    VBUS spur, its VIND label far from the three resistors it feeds. The
    site copy leaves it no spur (seated beside them, or given its own VBUS
    symbol, or set on the drawn rail), wires the VIND
    labels within reach (fix S), turns R10 and its LED round to
    face R14, lays the sheet out from J1 to J2 (fix T), keeps the netlist, raises no schem_lint
    count and stays on A4."""
    import schem_lint as lint
    turn, seen = sl._turn_fed_branch, []

    def watch(path, top, before, fed):
        seen.append((path.read_text(encoding="utf-8"), before, fed))
        return turn(path, top, before, fed)

    monkeypatch.setattr(sl, "_turn_fed_branch", watch)
    # the drawing before Q1 is split; the split one has a test of its own
    monkeypatch.setattr(sl, "_split_if_forward", lambda *a: (None, a[5]))
    shutil.copytree(ROOT / "tests/fixtures/stages/pd_trigger/sch", tmp_path / "b")
    path = tmp_path / "b" / "pd-trigger.kicad_sch"
    report, code = sl.run(path, out_dir=tmp_path / "view")
    rep = report["sheets"][path.name]
    assert code == 0 and "VIND" in rep["loops_wired"], rep
    assert rep["paper"] == "A4", rep
    view = tmp_path / "view" / path.name
    assert not sl.diff_netlists(sl.netlist(path), sl.netlist(view))
    now = lint.measure(view, sl._cli())
    assert not {k: v for k, v in now.items() if isinstance(v, int) and k != "words" and v}, now
    # no power name within a line of text of another net's wire: Q1's GND sat
    # 1.2 mm off the FB_B jog, over the lint limit but still misread
    assert rep.get("names_aired"), rep
    with monkeypatch.context() as m:
        m.setattr(lint, "TOUCH_WIRE", sl.TEXT_H)
        assert lint.measure(view, sl._cli())["mark_wire"] == 0
    sheet = sl.Sheet(view)
    r14 = next(s for s in sheet.syms if s.ref == "R14")
    vbus = next(n for n in sheet.nets if n.power and any(s is r14 for s, _ in n.pins))
    pin = next(r14.pin_page(p) for s, p in vbus.pins if s is r14)
    near = min(math.dist(pin[:2], m.at[:2]) for m in vbus.power)
    drawn = sl._wired_parts(sheet)[0]
    railed = {drawn[sl.cell(s.pin_page(p))] for s, p in vbus.pins if s.ref in ("J1", "J2", "R14")}
    assert rep.get("supply_seated") == ["R14"] or near <= 5.08 or len(railed) == 1, (rep, near)
    # power reads left to right: in at J1, out at J2, on one drawn VBUS
    assert rep["flow_rows"] == "VBUS", rep
    by = {s.ref: s.at for s in sheet.syms}
    assert by["J1"][0] < by["D1"][0] < by["R14"][0] < by["J2"][0], by
    # and every resistor VIND feeds is drawn to another part on it
    vind = next(n for n in sheet.nets if "VIND" in n.locals)
    cells, _names = sl._wired_parts(sheet)
    at = {s.ref: cells[sl.cell(s.pin_page(p))] for s, p in vind.pins}
    assert {"R14", "R13", "R10", "R8"} <= set(at), at
    assert at["R14"] == at["R10"] and at["R13"] == at["R8"], (at, rep)
    assert all(list(at.values()).count(p) > 1 for p in at.values()), (at, rep)
    assert rep["branches_turned"] == ["R10"], rep

    # a turn that would raise a lint count is put back
    shutil.copytree(ROOT / "tests/fixtures/stages/pd_trigger/sch", tmp_path / "c")
    again = tmp_path / "c" / path.name
    was, before, fed = seen[-1]
    again.write_text(was, encoding="utf-8")
    real, n = lint.measure, []

    def worse(*a):
        n.append(1)
        got = real(*a)
        return {**got, "wire_cross": got["wire_cross"] + len(n)}

    monkeypatch.setattr(lint, "measure", worse)
    assert turn(again, again, before, fed) == [] and len(n) > 1
    assert again.read_text(encoding="utf-8") == was


def _pd_sheet(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / "tests/fixtures/stages/pd_trigger/sch", tmp_path / "pd")
    return tmp_path / "pd" / "pd-trigger.kicad_sch"


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_a_dual_transistor_is_split_into_units_that_read_left_to_right(tmp_path):
    """Q1 (BC847BS) has its two halves in one body, one facing each way, so one
    of them always reads right to left. As two units the nets are the same, and
    the stage and the one it drives stand in signal order on one row."""
    path = _pd_sheet(tmp_path)
    before, errors = sl.netlist(path), sl.erc_errors(path)
    assert sl._backward_signals(path) == ["Q1.2 faces right"]
    assert sl._split_duals(path) == ["Q1"]
    after = sl.netlist(path)
    assert before != after and sl._same_but_split(before, after, ["Q1"])
    assert sl.erc_errors(path) <= errors
    assert sl._split_duals(path) == []           # nothing left to split
    units = [s for s in sl.Sheet(path).syms if s.ref == "Q1"]
    assert sorted(sorted(p.num for p in s.pins) for s in units) == [["1", "2", "6"], ["3", "4", "5"]]
    assert all(sl.q_pins(s) for s in units)
    text, _rep, _ = sl.redraw(sl.Sheet(path), crossless=True)
    path.write_text(text, encoding="utf-8")
    assert sl.netlist(path) == after
    assert sl._backward_signals(path) == []
    sheet = sl.Sheet(path)
    by = {s.ref: s for s in sheet.syms if s.ref != "Q1"}
    first, second = sorted((s for s in sheet.syms if s.ref == "Q1"), key=lambda s: s.at[0])
    assert {p.num for p in first.pins} == {"1", "2", "6"}
    assert by["R6"].at[0] < first.at[0] < by["R9"].at[0] < second.at[0]
    # each collector's load stands over it, the way current falls
    for load, q in ((by["R8"], first), (by["D5"], second)):
        c = q.pin_page(sl.q_pins(q)["drn"][0])
        assert load.at[1] < c[1] and abs(load.at[0] - c[0]) < 1.27, load.ref


def test_only_the_one_stamp_of_a_split_part_may_differ():
    was = {"A": [("Q1", "1"), ("R1", "2")], "#comp Q1": ["u1", "/s"], "#comp R1": ["u2", "/s"]}
    now = {**was, "#comp Q1": ["u0", "u1", "/s"]}
    assert sl._same_but_split(was, was, []) and sl._same_but_split(was, now, ["Q1"])
    assert not sl._same_but_split(was, now, ["Q2"])
    assert not sl._same_but_split(was, {**now, "#comp Q1": ["u0", "u3", "/s"]}, ["Q1"])
    assert not sl._same_but_split(was, {**now, "#comp Q1": ["u0", "u1", "/t"]}, ["Q1"])
    assert not sl._same_but_split(was, {**now, "A": [("Q1", "1")]}, ["Q1"])
    assert not sl._same_but_split(was, {k: v for k, v in now.items() if k != "#comp R1"}, ["Q1"])


def test_a_dual_symbol_of_another_shape_is_left_in_one_body(tmp_path):
    path = _pd_sheet(tmp_path)
    text = path.read_text(encoding="utf-8")
    # an unknown pin role: nothing says which transistor it belongs to
    odd = re.sub(r'\(name "B"', '(name "X"', text)
    assert odd != text
    path.write_text(odd, encoding="utf-8")
    assert sl._split_duals(path) == [] and path.read_text(encoding="utf-8") == odd


@pytest.mark.parametrize("fault", ["lint", "erc", "nets", "error"])
def test_a_split_that_makes_anything_worse_is_put_back(tmp_path, monkeypatch, fault):
    """The drawing in hand stays when the split one counts worse on any
    schem_lint count or on ERC, changes a net, or cannot be drawn."""
    import schem_lint as lint
    path = _pd_sheet(tmp_path)
    original = path.read_text(encoding="utf-8")
    drawn = original + "\n"
    path.write_text(drawn, encoding="utf-8")
    nets = {"A": [("Q1", "2")], "#comp Q1": ["u1", "/s"]}
    new_nets = {**nets, "#comp Q1": ["u0", "u1", "/s"]}
    if fault == "nets":
        new_nets["A"] = []
    split_text = []

    def redrawn(p, *_a):
        if fault == "error":
            raise sl.LayoutError("no room")
        split_text.append(p.read_text(encoding="utf-8"))
        return {"status": "redrawn"}, 9100

    def measure(p, _c):
        return {"wire_cross": int(fault == "lint" and p.read_text(encoding="utf-8") != drawn)}

    monkeypatch.setattr(sl, "_redraw_sheet", redrawn)
    monkeypatch.setattr(sl, "netlist", lambda _t: new_nets)
    monkeypatch.setattr(sl, "erc_errors", lambda _t: int(fault == "erc"))
    monkeypatch.setattr(sl, "_cli", lambda: "kicad-cli")
    monkeypatch.setattr(sl, "_backward_signals", lambda p: [] if split_text else ["Q1.2 faces right"])
    monkeypatch.setattr(lint, "measure", measure)
    rep = {}
    got, _base = sl._split_if_forward(path, path, nets, original, rep, 9000, 0)
    assert got is None and path.read_text(encoding="utf-8") == drawn
    assert ("duals_unsplit" in rep) == (fault == "error")
    # with no fault the split drawing is the one kept
    fault, split_text[:] = "", []
    new_nets["A"] = nets["A"]
    got, _base = sl._split_if_forward(path, path, nets, original, rep, 9000, 0)
    assert got[0]["duals_split"] == ["Q1"] and got[0]["backward_signals"] == [1, 0]
    assert path.read_text(encoding="utf-8") == split_text[0] != drawn


def _flow_groups():
    """A supply in by J1 at the right, out by J2 at the left, a capacitor and
    a dropper on it between, and two stages tied by a signal far apart."""
    def g(x, y, w, h, names, parts=True, conn=False):
        return {"cells": {(x + i, y + j) for i in range(w) for j in range(h)},
                "names": [(n, (x + dx, y + dy)) for n, dx, dy in names],
                "parts": parts, "conn": conn}
    return {"out": g(0, 0, 10, 10, [("VBUS", 0, 2)], conn=True),
            "cap": g(60, 80, 10, 10, [("VBUS", 5, 0)]),
            "drop": g(20, 80, 5, 14, [("VBUS", 2, 0), ("VIND", 2, 13)]),
            "in": g(120, 40, 24, 28, [("VBUS", 0, 4)], conn=True),
            "a": g(0, 40, 40, 20, [("VIND", 0, 3), ("SIG", 39, 9)]),
            "b": g(130, 0, 40, 20, [("SIG", 0, 9)]),
            "far": g(60, 0, 40, 20, [("OTHER", 0, 9)]),
            "flag": g(60, 40, 4, 3, [("VIND", 0, 0)], parts=False),
            "note": g(90, 100, 20, 3, [], parts=False)}


def test_a_supply_is_laid_out_from_its_way_in_to_its_way_out():
    """pd-trigger's USB connector sat mid-page and its output left of it:
    three cold readers rated the sheet 3 for power that runs backwards."""
    groups = _flow_groups()
    plan = sl._flow_plan(groups, "VBUS", "in", [(60, 40), (200, 110)])
    assert plan and set(plan) == set(groups)
    at = {k: {(x + plan[k][0], y + plan[k][1]) for x, y in g["cells"]}
          for k, g in groups.items()}
    left = {k: min(c[0] for c in cs) for k, cs in at.items()}
    top = {k: min(c[1] for c in cs) for k, cs in at.items()}
    assert left["in"] < left["cap"] < left["drop"] < left["out"]
    assert {top[k] for k in ("in", "cap", "drop", "out")} == {0}
    assert min(top[k] for k in ("a", "b", "far")) > 28       # the rest in rows below
    keys = list(at)
    for i, a in enumerate(keys):
        assert all(0 <= x < 200 and 0 <= y < 110 for x, y in at[a]), a
        for b in keys[i + 1:]:
            assert not at[a] & at[b], (a, b)
    # the two stages that share a signal sit side by side
    assert top["a"] == top["b"] and left["b"] - left["a"] == 40 + sl.FLOW_GAP


def test_no_supply_row_where_the_page_or_the_groups_give_none():
    groups = _flow_groups()
    assert sl._flow_plan(groups, "VBUS", "in", [(60, 40)]) is None        # too small a page
    for k in ("cap", "drop"):
        del groups[k]
    assert sl._flow_plan(groups, "VBUS", "in", [(200, 110)]) is None      # nothing between


def test_a_name_on_the_wire_to_a_moved_pin_goes_with_it():
    """pd-trigger's R10 was turned to face R14 and its VIND stayed behind
    on bare paper: the wire under it was dropped, the name was not."""
    from types import SimpleNamespace
    text = '(label "VIND" (at 2.54 0 0) (uuid "x"))'
    span = (0, len(text))
    G = sl.G

    def left(*more):
        items = [("symbol", (0, 0), [(0.0, 0.0)], [], None),
                 ("wire", (0, 0), [(0.0, 0.0), (2 * G, 0.0)], [], None),
                 ("label", span, [(2 * G, 0.0)], [], None), *more]
        return sl._unhook(SimpleNamespace(text=text), items, {0}, "VIND", (0, 0))[1]
    assert left() == {1, 2}
    # at a joint with another wire the name still names that wire
    assert left(("wire", (0, 0), [(2 * G, 0.0), (6 * G, 0.0)], [], None)) == {1}


PD_TITLES = {"USB-C power in": ["J1"], "Power out": ["J2"], "Fused power out": ["F1", "J3"],
             "USB PD controller": ["U1"], "Configuration switch": ["SW1"],
             "Power LED": ["D3", "R10"], "Voltage indicator": ["D2", "D5", "D6", "Q1", "R6"]}


def _titles(path: Path) -> dict:
    sl._split_duals(path)        # which half switches what is read from its units
    return {name: sorted({s.ref for s in own}) for name, own in sl._block_titles(sl.Sheet(path))}


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
def test_a_site_copy_splits_the_dual_and_titles_its_blocks(tmp_path):
    """The whole run on pd-trigger: no signal reads backwards, only Q1's unit
    stamp differs in the netlist, each block sure of its job has its title, and
    every schem_lint count is 0."""
    import schem_lint as lint
    path = _pd_sheet(tmp_path)
    report, code = sl.run(path, out_dir=tmp_path / "view")
    rep, view = report["sheets"][path.name], tmp_path / "view" / path.name
    assert code == 0 and rep["paper"] == "A4", rep
    assert rep["duals_split"] == ["Q1"] and rep["backward_signals"] == [3, 0], rep
    assert not sl._backward_signals(view)
    was, new = sl.netlist(path), sl.netlist(view)
    assert sl._same_but_split(was, new, ["Q1"]) and len(new["#comp Q1"]) == 3
    assert sl.diff_netlists(was, new) == [f"#comp Q1: {was['#comp Q1']} -> {new['#comp Q1']}"]
    assert sorted(rep["titles"]) == sorted(PD_TITLES), rep
    text = view.read_text(encoding="utf-8")
    assert all(text.count(f'(text "{name}"') == 1 for name in PD_TITLES)
    now = lint.measure(view, sl._cli())
    assert not {k: v for k, v in now.items() if isinstance(v, int) and k != "words" and v}, now
    assert "(text " not in path.read_text(encoding="utf-8")      # the source keeps its look


def test_blocks_are_titled_by_what_the_nets_and_main_parts_settle(tmp_path):
    assert _titles(_pd_sheet(tmp_path)) == PD_TITLES


def test_a_switch_on_boot_pins_alone_is_a_boot_switch(tmp_path):
    """network-switch's BOOT button sets nothing but how the MCU starts, and
    read "Configuration switch"; one other setting on the switch keeps that."""
    path = _pd_sheet(tmp_path)
    text = path.read_text(encoding="utf-8")
    for names, title in ((("CFG1", "CFG2", "CFG3"), "Boot switch"),
                         (("CFG1", "CFG2"), "Configuration switch")):
        new = text
        for name in names:
            new = new.replace(f'"{name}"', f'"BOOT{name[-1]}"')
        path.write_text(new, encoding="utf-8")
        got = _titles(path)
        assert got.get(title) == ["SW1"] and len(got) == len(PD_TITLES), got


@pytest.mark.parametrize("old, new, gone", [
    # an unknown controller: nothing says the port takes power, so no way in or out
    ("CH224K", "XY1234", {"USB-C power in", "Power out", "Fused power out", "USB PD controller"}),
    # no zener: the LEDs are switched, by what is not known
    ("BZX84C6V2", "XY1234", {"Voltage indicator"}),
])
def test_a_block_whose_job_is_in_doubt_gets_no_title(tmp_path, old, new, gone):
    path = _pd_sheet(tmp_path)
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")
    got = _titles(path)
    assert not gone & set(got), got
    assert set(PD_TITLES) - gone <= set(got), got


@pytest.mark.skipif(sl.env.find_kicad_cli() is None, reason="no kicad-cli")
@pytest.mark.parametrize("fault", ["lint", "nets", "notes"])
def test_a_title_that_makes_anything_worse_is_left_out(tmp_path, monkeypatch, fault):
    import schem_lint as lint
    path = _pd_sheet(tmp_path)
    before = sl.netlist(path)
    if fault == "notes":     # the author's own words are there already
        text = path.read_text(encoding="utf-8").rstrip()
        path.write_text(text[:-1] + '\t(text "input side" (at 20 20 0) (effects (font (size 1.27 1.27)))'
                        ' (uuid "7b0f4a55-0000-4000-8000-000000000001"))\n)\n', encoding="utf-8")
    was = path.read_text(encoding="utf-8")
    if fault == "lint":
        real, n = lint.measure, []

        def worse(*a):
            n.append(1)
            got = real(*a)
            return {**got, "text_text": got["text_text"] + len(n)}

        monkeypatch.setattr(lint, "measure", worse)
    if fault == "nets":
        monkeypatch.setattr(sl, "diff_netlists", lambda *a: ["moved"])
    assert sl._title_blocks(path, path, before) == []
    assert path.read_text(encoding="utf-8") == was


def _fed_board(tmp_path: Path, flag: bool = False) -> Path:
    """rf-load's 12 V entry: jack to fuse to diode, on nets named like rails."""
    s = schlib.Sheet("feed")
    s.add_component("Connector_Generic:Conn_01x03", "J3", "12V IN", (50.8, 50.8))
    s.wire_pins("J3", {"1": "12V_IN", "2": "GND", "3": "GND"})
    s.add_component("Device:Fuse", "F1", "0.5A", (101.6, 50.8))
    s.wire_pins("F1", {"1": "12V_IN", "2": "12V_F"})
    s.add_component("Device:D", "D1", "SS34", (152.4, 50.8))
    s.wire_pins("D1", {"1": "+12V", "2": "12V_F"})
    s.add_component("Device:C", "C1", "10u", (203.2, 50.8))
    s.wire_pins("C1", {"1": "+12V", "2": "GND"})
    s.power_flag("+12V", (50.8, 127.0), sym="power:+12V")
    s.power_flag("GND", (76.2, 127.0), sym="power:GND")
    if flag:
        s.power_flag("12V_F", (101.6, 127.0), sym="power:VCC")
    return s.save(tmp_path, readable=False)


def test_a_feed_named_like_a_rail_is_a_link_only_between_two_parts(tmp_path):
    names = {n.name() for n in sl._feed_links(sl.Sheet(_fed_board(tmp_path)))}
    assert names == {"12V_IN", "12V_F"}         # not +12V, not GND


def test_a_feed_with_a_supply_symbol_stays_a_rail(tmp_path):
    names = {n.name() for n in sl._feed_links(sl.Sheet(_fed_board(tmp_path, True)))}
    assert names == {"12V_IN"}


@pytest.mark.parametrize("site", [True, False])
def test_the_site_copy_draws_jack_fuse_and_diode_as_one_run(tmp_path, site):
    """rf-load drew J3, F1 and D1 in three places, joined by names alone."""
    text, _report, _ = sl.redraw(sl.Sheet(_fed_board(tmp_path)), crossless=site)
    out = tmp_path / "out.kicad_sch"
    out.write_text(text, encoding="utf-8")
    sheet = sl.Sheet(out)
    d = sl._Drawn(sheet)
    piece, _names = sl._parts(d.wires, d.joints, [q[0] for q in d.pins], d.labels)

    def on(ref, num):
        s = next(x for x in sheet.syms if x.ref == ref)
        return piece[sl.cell(s.pin_page(next(p for p in s.pins if p.num == num)))]
    assert (on("J3", "1") == on("F1", "1")) is site
    assert (on("F1", "2") == on("D1", "2")) is site


@pytest.mark.parametrize("ref, wired", [("J2", True), ("R9", False)])
def test_a_name_in_two_pieces_is_wired_to_its_connector(tmp_path, ref, wired):
    """rf-load's TAP stopped at a label a few rows from its SMA. Between two
    plain parts with no chip the name is left alone, as before."""
    s = schlib.Sheet("tap")
    s.add_component("Device:R", "R7", "49.9", (50.8, 50.8))
    s.wire_pins("R7", {"1": "TAP", "2": "GND"})
    lib = "Connector_Generic:Conn_01x02" if ref == "J2" else "Device:R"
    s.add_component(lib, ref, "x", (88.9, 50.8))
    s.wire_pins(ref, {"1": "TAP", "2": "GND"})
    path = s.save(tmp_path, readable=False)
    ws, steps = [w for w in sl._loop_words(path)], []
    sl._draw_loops(path, ["TAP"], 0, ws, set(), steps)
    assert [x[2] for x in steps] == (["TAP"] if wired else [])


R, J1, J2 = "Device:R", "Connector_Generic:Conn_01x01", "Connector_Generic:Conn_01x02"
# rf-load: a jack into a 500 W resistor, a string of resistors off that line to
# a second jack, a fan, a green LED on the supply, two holes
LOAD_PARTS = {
    "J1": (J2, "N female", ["RF", "GND"]), "R1": (R, "50R 500W", ["RF", "GND"]),
    "R2": (R, "499R 2W", ["RF", "S1"]), "R3": (R, "499R 2W", ["S1", "TAP"]),
    "R7": (R, "49.9R", ["TAP", "GND"]), "J2": (J2, "SMA TAP", ["TAP", "GND"]),
    "J3": (J2, "12V IN", ["+12V", "GND"]), "J4": (J2, "FAN", ["+12V", "GND"]),
    "R8": (R, "4.7k", ["+12V", "LED_A"]), "D3": ("Device:D", "GREEN", ["GND", "LED_A"]),
    "H1": ("Mechanical:MountingHole_Pad", "M3", ["GND"]),
    "H2": ("Mechanical:MountingHole_Pad", "M3", ["GND"]),
}
LOAD_TITLES = {"Power load": ["J1", "R1"], "Signal tap": ["J2", "R2", "R3", "R7"],
               "Fan supply": ["J4"], "Power LED": ["D3", "R8"], "Mounting holes": ["H1", "H2"]}


def _parts_board(tmp_path: Path, parts: dict) -> Path:
    s = schlib.Sheet("b")
    for i, (ref, (lib, value, nets)) in enumerate(parts.items()):
        s.add_component(lib, ref, value, (50.8 + 38.1 * (i % 5), 50.8 + 38.1 * (i // 5)))
        s.wire_pins(ref, {str(k + 1): n for k, n in enumerate(nets)})
    s.power_flag("+12V", (50.8, 177.8), sym="power:+12V")
    s.power_flag("GND", (76.2, 177.8), sym="power:GND")
    return s.save(tmp_path, readable=False)


def test_a_load_its_tap_a_fan_and_the_holes_are_titled(tmp_path):
    got = _titles(_parts_board(tmp_path, LOAD_PARTS))
    assert {k: got.get(k) for k in LOAD_TITLES} == LOAD_TITLES, got
    assert "Power out" not in got            # the fan's jack has one title


@pytest.mark.parametrize("change, gone", [
    # a resistor of no stated power is not there to take any
    ({"R1": (R, "50R", ["RF", "GND"])}, {"Power load", "Signal tap"}),
    ({"R1": (R, "50R 2W", ["RF", "GND"])}, {"Power load", "Signal tap"}),
    # the string ends on a part that is no connector, or has no foot
    ({"J2": (R, "1k", ["TAP", "+12V"])}, {"Signal tap"}),
    ({"R7": (R, "49.9R", ["TAP", "+12V"])}, {"Signal tap"}),
    # two fans: which is the supply is not known
    ({"J5": (J2, "FAN", ["+12V", "GND"])}, {"Fan supply"}),
    ({"J4": (J2, "FANOUT", ["+12V", "GND"])}, {"Fan supply"}),
    ({"D3": ("Device:D", "1N4148", ["GND", "LED_A"])}, {"Power LED"}),
    ({"H2": None}, {"Mounting holes"}),
])
def test_a_near_miss_of_a_load_board_gets_no_title(tmp_path, change, gone):
    parts = {k: v for k, v in {**LOAD_PARTS, **change}.items() if v}
    got = _titles(_parts_board(tmp_path, parts))
    assert not gone & set(got), got
    assert set(LOAD_TITLES) - gone <= set(got), got


def test_an_led_and_a_transistor_that_share_only_ground_are_no_driver(tmp_path):
    """lite-main's Q14 and D2 were titled "LED driver"; both only sit on GND."""
    q = ("Transistor_FET:Q_NMOS_GSD", "2N7002", ["GATE", "GND", "GND"])
    parts = {**LOAD_PARTS, "Q1": q, "R9": (R, "10k", ["GATE", "+12V"]),
             "D3": ("Device:LED", "LED", ["GND", "LED_A"])}
    got = _titles(_parts_board(tmp_path, parts))
    assert not [k for k in got if "driver" in k.lower()], got


@pytest.mark.parametrize("lib, ref, value, port", [
    ("Device:Fuse", "F1", "0.5A", True), ("Device:D", "D1", "SS34", True),
    ("Device:L", "L1", "10u", True),
    (R, "R1", "10k", False), ("Device:LED", "D1", "LED", False),
])
def test_a_rail_is_fed_through_series_parts_not_a_pull_up(tmp_path, lib, ref, value, port):
    parts = {"J1": (J2, "IN", ["FEED", "GND"]), ref: (lib, value, ["FEED", "+12V"]),
             "J4": (J2, "OUT", ["+12V", "GND"])}
    sheet = sl.Sheet(_parts_board(tmp_path, parts))
    net = next(n for n in sheet.nets if n.name() == "+12V")
    assert {s.ref for s, _p in sl._rail_ports(sheet, net)} == {"J4"} | ({ref} if port else set())
    assert bool(sl._rail_tie_nets(sheet)) is port


def test_an_arrow_is_kept_by_a_run_along_its_foot_only():
    arrow = dict(pin=(10, 20), mid=(10, 18.5),
                 cells={(x, y) for x in range(9, 12) for y in range(17, 21)})
    assert sl._at_foot(arrow, {(x, 20) for x in range(5, 15)})
    assert not sl._at_foot(arrow, {(x, 19) for x in range(5, 15)})      # through the body
    side = dict(pin=(10, 20), mid=(12, 20), cells={(x, y) for x in range(10, 14) for y in (19, 20, 21)})
    assert sl._at_foot(side, {(10, y) for y in range(15, 25)})
    assert not sl._at_foot(side, {(x, 20) for x in range(5, 15)})


def test_a_diode_and_a_cap_with_an_arrow_each_are_tied_and_one_arrow_stays(tmp_path):
    """rf-load's D1 stopped at its own +12V arrow beside C1's: the only clear
    run passed the foot of both, and D1's own padding shut its pin in."""
    s = schlib.Sheet("tie")
    s.add_component(J2, "J1", "IN", (50.8, 50.8))
    s.wire_pins("J1", {"1": "FEED", "2": "GND"})
    s.add_component("Device:D", "D1", "SS34", (101.6, 101.6), rotation=270)
    s.wire_pins("D1", {"1": "+12V", "2": "FEED"})
    s.add_component(J2, "J4", "OUT", (152.4, 101.6))
    s.wire_pins("J4", {"1": "+12V", "2": "GND"})
    for ref in ("D1", "J4"):
        s.power_symbol_at_pin(ref, "1", "power:+12V")
    s.power_flag("GND", (76.2, 177.8), sym="power:GND")
    path = s.save(tmp_path, readable=False)
    sheet = sl.Sheet(path)
    net = next(n for n in sheet.nets if n.name() == "+12V")
    new = sl._rail_tie_step(path, net, set(), sl.RAIL_TIE_MAX)
    assert new
    before = sl.netlist(path)
    n = path.read_text(encoding="utf-8").count('(lib_id "power:+12V")')
    path.write_text(new, encoding="utf-8")
    assert sl.netlist(path) == before
    assert 1 <= new.count('(lib_id "power:+12V")') < n


_CC24 = "Connector_Generic:Conn_02x12_Counter_Clockwise"      # 1-12 down the left, 24-13 the right


def _cell_monitor(tmp_path: Path, change: dict | None = None) -> Path:
    """A three-cell monitor: filters, shunt filter, supply, regulator, switch."""
    c = "Device:C"
    parts = {
        "U1": (_CC24, "MON", ["VC3", "VC2", "VC1", "VC0", "GND", "SP", "SN", "WK", "NC1", "NC2",
                              "NC3", "NC4", "SDA", "SCL", "SHUT", "GND", "GND", "GND", "GND",
                              "GND", "GND", "GND", "REG", "VBAT"]),
        "R1": (R, "20", ["CELL3", "VC3"]), "R2": (R, "20", ["CELL2", "VC2"]),
        "R3": (R, "20", ["CELL1", "VC1"]), "R4": (R, "20", ["CELL0", "VC0"]),
        "C1": (c, "220n", ["VC3", "VC2"]), "C2": (c, "220n", ["VC2", "VC1"]),
        "C3": (c, "220n", ["VC1", "VC0"]),
        "R5": (R, "100", ["SHP", "SP"]), "R6": (R, "100", ["SHN", "SN"]),
        "C4": (c, "100n", ["SP", "SN"]),
        "R7": (R, "100", ["VIN", "VBAT"]), "C5": (c, "1u", ["VBAT", "GND"]),
        "C6": (c, "2.2u", ["REG", "GND"]), "R8": (R, "100k", ["SHUT", "GND"]),
        "Q1": ("Transistor_FET:Q_NMOS_GSD", "2N7002", ["WAKE", "GND", "WK"]),
        "R9": (R, "100k", ["WAKE", "GND"]),
        "J1": ("Connector_Generic:Conn_01x10", "OUT",
               ["CELL3", "CELL2", "CELL1", "CELL0", "SHP", "SHN", "VIN", "SPARE", "SDA", "SCL"]),
        **(change or {})}
    return _parts_board(tmp_path, parts)


def _monitor_of(path: Path):
    sheet = sl.Sheet(path)
    return sheet, sl._layout_monitor(sheet, next(s for s in sheet.syms if s.ref == "U1"))


def test_a_cell_monitor_is_drawn_with_a_wired_row_per_cell(tmp_path):
    """bms-4s's AFE had its four cell filters in a bank of capacitors away
    from the pins, every net joined by name alone."""
    path = _cell_monitor(tmp_path)
    before = sl.netlist(path)
    text, _rep, _base = sl.redraw(sl.Sheet(path), crossless=True)
    path.write_text(text, encoding="utf-8")
    assert sl.netlist(path) == before
    sheet = sl.Sheet(path)
    at = {s.ref: s.at for s in sheet.syms}
    rows = [at[f"R{k}"][1] for k in (1, 2, 3, 4)]
    assert rows == sorted(rows) and len({at[f"R{k}"][0] for k in (1, 2, 3, 4)}) == 1
    for k in (1, 2, 3):                 # each capacitor stands between its two rows
        assert rows[k - 1] < at[f"C{k}"][1] < rows[k]
        assert at[f"R{k}"][0] < at[f"C{k}"][0] < at["U1"][0]
    for name in ("VC3", "VC2", "VC1", "VC0"):       # one drawing, so one name at most
        assert len(re.findall(rf'label "{name}"', text)) <= 1, name
    got = {name: sorted(s.ref for s in own) for name, own in sl._block_titles(sheet)}
    assert got["Cell filter"] == ["C1", "C2", "C3", "R1", "R2", "R3", "R4"]
    assert got["Current-sense filter"] == ["C4", "R5", "R6"]
    assert got["Wake switch"] == ["Q1", "R9"]


def test_asking_for_titles_moves_nothing(tmp_path):
    sheet = sl.Sheet(_cell_monitor(tmp_path))
    was = [(s.ref, s.new_at, s.mirror, s.body_box()) for s in sheet.syms]
    sl._block_titles(sheet)
    assert was == [(s.ref, s.new_at, s.mirror, s.body_box()) for s in sheet.syms]


@pytest.mark.parametrize("change", [
    {"C7": ("Device:C", "1n", ["VC2", "GND"])},             # a cap out of the ladder
    {"R10": (R, "1M", ["VC1", "SDA"])},                     # a second way in to a cell pin
    {"C3": ("Device:C", "220n", ["VC1", "GND"])},           # two filters are no string
])
def test_a_near_miss_of_a_cell_filter_is_laid_out_as_before(tmp_path, change):
    path = _cell_monitor(tmp_path, change)
    assert _monitor_of(path)[1] is None
    before = sl.netlist(path)
    path.write_text(sl.redraw(sl.Sheet(path), crossless=True)[0], encoding="utf-8")
    assert sl.netlist(path) == before


def test_a_name_along_a_wire_moves_with_its_block(tmp_path):
    sheet, mon = _monitor_of(_cell_monitor(tmp_path))
    net = next(n for n in sheet.nets if n.name() == "VC2")
    b, out = sl.Block("a"), sl.Block("b")
    b.ops.append(("name", net, (0.0, 0.0), None))
    sl._put_block(out, b, 2.54, 5.08)
    assert mon and out.ops == [("name", net, (2.54, 5.08), None)]


def test_the_last_pins_capacitor_stands_at_that_pin(tmp_path):
    """U301's C310 was drawn at the far end of the thermistor rows, then pulled
    in under the chip with its ground's name on its own wire."""
    path = _cell_monitor(tmp_path, {
        "U1": (_CC24, "MON", ["VC3", "VC2", "VC1", "VC0", "GND", "SP", "SN", "WK", "NC1", "NC2",
                              "NC3", "REG18", "SDA", "SCL", "SHUT", "GND", "GND", "GND", "GND",
                              "GND", "GND", "GND", "REG", "VBAT"]),
        "C8": ("Device:C", "2.2u", ["REG18", "GND"])})
    before = sl.netlist(path)
    sheet, mon = _monitor_of(path)
    assert mon.tucked == ["C8"]
    text, rep, _base = sl.redraw(sheet, crossless=True)
    path.write_text(text, encoding="utf-8")
    assert sl.netlist(path) == before and rep["tucked"] == ["C8"]
    at = {s.ref: s.at for s in sl.Sheet(path).syms}
    assert at["Q1"][0] < at["C8"][0] < at["U1"][0]      # the switch's run passes outside it
    # no filter row or column in line with a pin's own wire
    import schem_lint as sl_
    sheet = sl.Sheet(path)
    assert not sl_.gap_wires(sheet, sl_._segs(sheet))


def _box(name: str, left: list, right: list) -> str:
    """A library symbol: a box with (number, name) pins down each side."""
    pins = []
    for x, turn, side in ((-7.62, 0, left), (7.62, 180, right)):
        for i, pin in enumerate(side):
            if pin:
                pins.append(f'(pin passive line (at {x} {round(5.08 - 2.54 * i, 2)} {turn}) (length 2.54)'
                            f' (name "{pin[1]}" (effects (font (size 1.27 1.27))))'
                            f' (number "{pin[0]}" (effects (font (size 1.27 1.27)))))')
    foot = round(2.54 - 2.54 * max(len(left), len(right)), 2)
    top = 8.13 if name.startswith("ADC") else 7.62      # an outline off the grid
    props = "".join(f'(property "{k}" "{v}" (at 0 {y} 0) (effects (font (size 1.27 1.27))))'
                    for k, v, y in (("Reference", "U", 10.16), ("Value", name, foot - 2.54)))
    return (f'(symbol "{name}" (exclude_from_sim no) (in_bom yes) (on_board yes) {props}'
            f'(symbol "{name}_0_1" (rectangle (start -5.08 {top}) (end 5.08 {foot})'
            f' (stroke (width 0.254) (type default)) (fill (type background))))'
            f'(symbol "{name}_1_1" {" ".join(pins)}))')


def _pinned(names: str) -> list:
    return [tuple(t.split(":")) if t != "." else None for t in names.split()]


def _front_board(tmp_path: Path, change: dict | None = None, power: tuple = ()) -> Path:
    """A guarded current input, a voltage input, a guard relay with its two
    test pieces, and the converter both feed: electrometer's analog sheet."""
    amp = ("1:+IN 2:GRD 3:IC 4:V-", "8:-IN 7:GRD 6:OUT 5:V+")
    relay = ("1:COIL+ . . 8:COIL-", "3:COM1 2:NC1 4:NO1")
    boxes = {"AMP": amp, "RLY": relay, "PLAIN": ("1:IN 2:BIAS", "."),
             "RING": ("1:IN 2:GUARD 3:BIAS", "."), "JACK": (".", "1:SIG"),
             "SENS": ("1:SDA 2:SCL", "4:VSS 3:VDD"),
             "ADC": ("1:SCLK 2:CS 3:VSS 4:AIN2", "7:VDD 6:AIN0 5:AIN1"),
             "ADC2": ("1:SCLK 2:CS 3:VSS", "7:VDD 6:AIN0 5:AIN1 4:AIN2"),
             "ADC4": ("1:SCLK 2:CS 3:VSS", "7:VDD 4:AIN2 6:AIN0 5:AIN1"),
             "ADC3": ("1:SCLK 2:CS 3:VSS 4:AIN2", "8:DGND 7:VDD 6:AIN0 5:AIN1"),
             "ADC5": ("1:SCLK 2:CS 3:VSS 8:REF 4:AIN2", "7:VDD 6:AIN0 5:AIN1")}
    (tmp_path / "front.kicad_sym").write_text(
        "(kicad_symbol_lib (version 20241209) (generator test)\n"
        + "\n".join(_box(n, *map(_pinned, side)) for n, side in boxes.items()) + ")\n",
        encoding="utf-8")
    (tmp_path / "sym-lib-table").write_text(
        '(sym_lib_table (version 7)\n (lib (name "front") (type "KiCad")'
        ' (uri "${KIPRJMOD}/front.kicad_sym") (options "") (descr "")))\n', encoding="utf-8")
    schlib.use_project_libs(tmp_path)
    c = "Device:C"
    parts = {
        "U1": ("front:AMP", "AMP", ["GND", "GRD1", "GND", "GND", "+12V", "OUT1", "GRD1", "SUM"]),
        "U2": ("front:AMP", "AMP", ["PH", "GRD2", "GND", "GND", "+12V", "OUT2", "GRD2", "OUT2"]),
        "U3": ("front:ADC", "ADC", ["SCLK", "CS", "GND", "AIN2", "AIN1", "AIN0", "+12V"]),
        "R1": (R, "100M", ["SUM", "OUT1"]), "C1": (c, "10p", ["SUM", "OUT1"]),
        "J1": ("front:JACK", "IN", ["SUM_J"]), "R2": (R, "100k", ["SUM_J", "SUM"]),
        "R3": (R, "100M", ["CAL", "SUM"]), "R4": (R, "100k", ["CAL_EN", "CAL"]),
        "R5": (R, "100", ["CAL", "GND"]),
        "CP1": ("front:PLAIN", "coupon", ["SUM", "BIAS_U"]),
        "R6": (R, "10k", ["BIAS_U_EN", "BIAS_U"]), "R7": (R, "20k", ["BIAS_U", "GND"]),
        "C2": (c, "1u", ["BIAS_U", "GND"]),
        "CP2": ("front:RING", "coupon", ["SUM", "GRD_G", "BIAS_G"]),
        "K1": ("front:RLY", "RLY", ["K1_COIL", "GRD1", "GRD_G", "BIAS_G", None, None, None, "GND"]),
        "R8": (R, "10k", ["BIAS_G_EN", "BIAS_G"]), "R9": (R, "20k", ["BIAS_G", "GND"]),
        "C3": (c, "1u", ["BIAS_G", "GND"]), "R10": (R, "10k", ["GRD1", "AIN2"]),
        "R11": (R, "1k", ["OUT1", "AIN0"]), "C4": (c, "10n", ["AIN0", "GND"]),
        "R12": (R, "1k", ["OUT2", "AIN1"]), "C5": (c, "10n", ["AIN1", "GND"]),
        "J2": ("front:JACK", "PH", ["PH_J"]), "R13": (R, "100k", ["PH_J", "PH"]),
        "C6": (c, "10p", ["PH", "GND"]),
        "K2": ("front:RLY", "RLY", ["K2_COIL", "NC", "ZERO", "PH", None, None, None, "GND"]),
        "R14": (R, "20k", ["TEST_EN", "ZERO"]), "R15": (R, "5.1k", ["ZERO", "GND"]),
        **(change or {})}
    s = schlib.Sheet("b")
    for i, (ref, (lib, value, nets)) in enumerate(parts.items()):
        s.add_component(lib, ref, value, (50.8 + 38.1 * (i % 9), 50.8 + 38.1 * (i // 9)))
        s.wire_pins(ref, {str(k + 1): n for k, n in enumerate(nets) if n})
    s.power_flag("+12V", (50.8, 215.9), sym="power:+12V")
    s.power_flag("GND", (76.2, 215.9), sym="power:GND")
    for i, name in enumerate(power):
        s.power_flag(name, (101.6 + 25.4 * i, 215.9),
                     sym="power:GND" if "GND" in name else "power:+12V")
    return s.save(tmp_path, readable=False)


def _front_of(path: Path):
    sheet = sl.Sheet(path)
    return next((f for s in sheet.syms if (f := sl._layout_front(sheet, s))), None)


def test_a_guarded_front_end_is_drawn_in_signal_order(tmp_path):
    """electrometer's analog sheet had the follower's loop, the guard relay
    and the voltage input each in a corner of its own, joined by name."""
    path = _front_board(tmp_path)
    before = sl.netlist(path)
    path.write_text(sl.redraw(sl.Sheet(path), crossless=True)[0], encoding="utf-8")
    assert sl.netlist(path) == before
    sheet = sl.Sheet(path)
    at = {s.ref: s.at for s in sheet.syms}
    for row in (("J1", "R2", "U1", "R11", "U3"), ("J2", "R13", "U2", "R12"),
                ("K1", "CP2", "U3", "R10")):               # each row reads left to right
        assert [at[r][0] for r in row] == sorted(at[r][0] for r in row), row
    assert at["U1"][1] < at["K1"][1] < at["U2"][1]
    assert next(s for s in sheet.syms if s.ref == "U3").mirror == "y"
    got = {name: sorted(s.ref for s in own) for name, own in sl._block_titles(sheet)}
    # a test piece's title is its own, not shared with the parts that bias it
    assert (got["Guard test"], got["Guard switch"], got["Guard reading"]) \
        == (["CP2"], ["K1"], ["R10"]), got
    assert got["Leak test"] == ["CP1"]
    assert got["Leak test bias"] and got["Guard test bias"]
    assert {"Current input", "Current to voltage",
            "Voltage input", "Input zero check", "Voltage buffer", "Converter"} <= set(got), got
    import schem_lint as sl_
    assert len(sl_.gap_wires(sheet, sl_._segs(sheet))) <= 1


@pytest.mark.parametrize("part, beside", [("ADC", True), ("ADC4", False)])
def test_a_guards_resistor_stands_at_the_converter_pin_that_reads_it(tmp_path, part, beside):
    """electrometer's R211 stood by the amplifier, joined to the converter by
    name across the page. A pin among the signals' own has no room for it."""
    path = _front_board(tmp_path, {"U3": (f"front:{part}", "ADC", [
        "SCLK", "CS", "GND", "AIN2", "AIN1", "AIN0", "+12V"])})
    before = sl.netlist(path)
    path.write_text(sl.redraw(sl.Sheet(path), crossless=True)[0], encoding="utf-8")
    assert sl.netlist(path) == before
    sheet = sl.Sheet(path)
    adc, r = (next(s for s in sheet.syms if s.ref == ref) for ref in ("U3", "R10"))
    tip = sl._local_pin(adc, next(p for p in adc.pins if p.num == "4"), adc.at)
    near = min((sl._local_pin(r, p, r.at) for p in r.pins), key=lambda e: e[0])
    assert (near[1] == tip[1] and 0 < near[0] - tip[0] < 30) is beside
    joined = any({sl.cell(tip), sl.cell(near)} <= {sl.cell(p) for p in run}
                 for run in _wire_runs(sheet))
    assert joined is beside


def _name_gap(sheet, path, at, name: str) -> float:
    """From a name's text to the nearest wire or part of another net."""
    import schem_lint as lint
    w, h = sl.text_w(name), 1.27
    turned = re.search(rf'\(label "{name}" \(at {at[0]:g} {at[1]:g} (\d+)\)', path.read_text())[1]
    box = (at[0], at[1] - h, at[0] + w, at[1]) if turned == "0" else (at[0] - h, at[1] - w, *at)
    own = next(run for run in _wire_runs(sheet) if (round(at[0], 2), round(at[1], 2)) in run)
    others = [(min(g[0], g[2]), min(g[1], g[3]), max(g[0], g[2]), max(g[1], g[3]))
              for g in lint._segs(sheet) if (round(g[0], 2), round(g[1], 2)) not in own]
    others += [s.body_box(s.at) for s in sheet.syms if s.is_power or not s.ref.startswith("R20")]
    return min(math.hypot(max(o[0] - box[2], box[0] - o[2], 0), max(o[1] - box[3], box[1] - o[3], 0))
               for o in others)


def test_a_front_ends_ground_names_stand_clear_of_what_is_beside_them(tmp_path):
    """electrometer's GND_S stood against the buffer's wire at the ground link,
    and under the -2V5A symbol of the next pin at the converter."""
    path = _front_board(tmp_path, {
        "U3": ("front:ADC5", "ADC",
               ["SCLK", "CS", "GND", "AIN2", "AIN1", "AIN0", "+12V", "GND_S"]),
        "R20": (R, "0R", ["GND_S", "GND"])})
    before = sl.netlist(path)
    path.write_text(sl.redraw(sl.Sheet(path), crossless=True)[0], encoding="utf-8")
    assert sl.netlist(path) == before
    sheet = sl.Sheet(path)
    spots = [(float(x), float(y)) for x, y in
             re.findall(r'\(label "GND_S" \(at (\S+) (\S+) ', path.read_text(encoding="utf-8"))]
    assert len(spots) == 2
    assert all(_name_gap(sheet, path, at, "GND_S") >= sl.STUB - 0.01 for at in spots), spots


@pytest.mark.parametrize("both", [False, True])   # the converter on both grounds
def test_a_front_ends_supply_capacitors_stand_under_its_converter(tmp_path, both):
    """electrometer's -2V5A capacitors stood across the page from the converter
    and amplifiers they serve, and R218, its ground link, alone beside them."""
    c = "Device:C"
    path = _front_board(tmp_path, {
        "U3": ("front:ADC3" if both else "front:ADC", "ADC",
               ["SCLK", "CS", "GND_S", "AIN2", "AIN1", "AIN0", "+5V", *["GND"] * both]),
        "C20": (c, "100n", ["+5V", "GND"]), "C21": (c, "1u", ["+5V", "GND"]),
        "C22": (c, "100n", ["+12V", "GND"]), "C23": (c, "1u", ["+12V", "GND"]),
        "R20": (R, "0R", ["GND_S", "GND"])}, power=("+5V", "GND_S"))
    before = sl.netlist(path)
    path.write_text(sl.redraw(sl.Sheet(path), crossless=True)[0], encoding="utf-8")
    assert sl.netlist(path) == before
    sheet = sl.Sheet(path)
    at = {s.ref: s.at for s in sheet.syms}
    adc = next(s for s in sheet.syms if s.ref == "U3").body_box()
    rows = (("C22", "C23"), ("C20", "C21"), ("R20",))
    for row in rows:
        assert len({at[r][1] for r in row}) == 1, row
        assert all(at[r][1] > adc[3] and adc[0] - 10 < at[r][0] < adc[2] + 40 for r in row), row
    assert len({at[row[0]][1] for row in rows}) == 3
    got = {name: sorted(s.ref for s in own) for name, own in sl._block_titles(sheet)}
    assert got["Supply capacitors"] == ["C20", "C21", "C22", "C23"]
    assert got["Ground link"] == ["R20"]
    # the pass that brings a small supply group beside a mark of its own leaves them
    assert sl._lift_feet(path, path, before) == 0
    assert {s.ref: s.at for s in sl.Sheet(path).syms if s.ref in ("C20", "C22", "R20")} \
        == {r: at[r] for r in ("C20", "C22", "R20")}
    # its heading stands over the first row: over the second it named that alone
    assert "Supply capacitors" in sl._title_blocks(path, path, before)
    spot = re.search(r'\(text "Supply capacitors".*?\(at \S+ (\S+) ', path.read_text(encoding="utf-8"))
    assert adc[3] < float(spot[1]) < at["C22"][1]


_SHARED = {"U4": ("front:SENS", "SHT40", ["SDA", "SCL", "+5V", "GND"]),
           "U3": ("front:ADC", "ADC", ["SCLK", "CS", "GND", "AIN2", "AIN1", "AIN0", "+5V"]),
           "C22": ("Device:C", "100n", ["+5V", "GND"]), "C23": ("Device:C", "100n", ["+5V", "GND"]),
           "R20": (R, "10k", ["+5V", "CS"])}


def _wire_runs(sheet) -> list[set]:
    """The points of each set of wires that meet end to end."""
    import schem_lint as lint
    runs: list[set] = []
    for g in lint._segs(sheet):
        run = {(round(g[0], 2), round(g[1], 2)), (round(g[2], 2), round(g[3], 2))}
        for r in [r for r in runs if r & run]:
            runs.remove(r)
            run |= r
        runs.append(run)
    return runs


def test_a_front_ends_pull_up_and_sensor_stand_with_what_they_serve(tmp_path):
    """electrometer's R213 holds the converter's chip select and stood in the
    humidity sensor's column, with both chips' capacitors under it, untitled."""
    path = _front_board(tmp_path, _SHARED, power=("+5V",))
    before = sl.netlist(path)
    path.write_text(sl.redraw(sl.Sheet(path), crossless=True)[0], encoding="utf-8")
    assert sl.netlist(path) == before
    sheet = sl.Sheet(path)
    part = {s.ref: s for s in sheet.syms}
    adc, r = part["U3"], part["R20"]
    pin = next(p for p in adc.pins if p.num == "2")
    tip = sl._local_pin(adc, pin, adc.at)
    # up from the pin's own row, joined to it by wire
    assert 0 < r.at[0] - tip[0] < 30 and 0 < tip[1] - r.at[1] < 12
    # one capacitor each: the converter's under it, the sensor's with the sensor
    got = {name: sorted(s.ref for s in own) for name, own in sl._block_titles(sheet)}
    assert got["Converter"] == ["R20", "U3"]
    # (by a title of its own: with the amplifiers' it did not say whose it is)
    assert got["Converter U3 supply"] == ["C22"] and got["Humidity sensor"] == ["C23", "U4"]
    assert "Supply capacitors" not in got
    # wired to the supply's pin, on the side the signals come in
    c22 = part["C22"]
    vdd = sl._local_pin(adc, next(p for p in adc.pins if p.num == "7"), adc.at)
    assert 0 < vdd[0] - c22.at[0] < 40 and 0 < vdd[1] - c22.at[1] < 20
    assert any({sl.cell(vdd), sl.cell(sl._local_pin(c22, c22.pins[0], c22.at))} <= {
        sl.cell(p) for p in run} for run in _wire_runs(sheet))
    assert sl._lift_feet(path, path, before) == 0
    # the sensor stands over the converter, its supply's row over its ground,
    # both wired to the capacitor across them
    u4, c23 = part["U4"], part["C23"]
    pins = {p.name: sl._local_pin(u4, p, u4.at) for p in u4.pins}
    ends = sorted((sl._local_pin(c23, p, c23.at) for p in c23.pins), key=lambda p: p[1])
    assert pins["VDD"][1] == ends[0][1] < pins["VSS"][1] < ends[1][1] < adc.body_box()[1]
    nodes = [{sl.cell(p) for p in seg} for seg in _wire_runs(sheet)]
    for pin, end in zip(("VDD", "VSS"), ends):
        assert any({sl.cell(pins[pin]), sl.cell(end)} <= n for n in nodes), pin
    # and one supply and one ground symbol there: a second pair on the pins'
    # own ends stood in those wires
    near = [q.value for n in sheet.nets for q in n.power
            if pins["VDD"][0] - 1 < q.at[0] < ends[0][0] + 6 and q.at[1] < ends[1][1] + 6]
    assert sorted(near) == ["+5V", "GND"]
    import schem_lint as sl_
    # (this small board has one gap at its op amp, with or without the pull-up)
    assert not [g for g in sl_.gap_wires(sheet, sl_._segs(sheet)) if g[2] > adc.at[0]]


@pytest.mark.parametrize("change, gone", [
    ({"C23": ("Device:C", "1u", ["+5V", "GND"])}, "Converter U3 supply"),      # whose is whose?
    ({"C24": ("Device:C", "100n", ["+5V", "GND"])}, "Converter U3 supply"),    # one too many
    ({"U4": ("front:SENS", "TMP99", ["SDA", "SCL", "+5V", "GND"])}, "Humidity sensor"),
])
def test_a_shared_supply_in_doubt_gets_no_title(tmp_path, change, gone):
    path = _front_board(tmp_path, {**_SHARED, **change}, power=("+5V",))
    got = {name: sorted(s.ref for s in own) for name, own in sl._block_titles(sl.Sheet(path))}
    assert "Humidity sensor" not in got and "Converter" in got
    assert gone not in got


def test_a_sensor_whose_supply_pins_do_not_fit_is_left_to_the_packing(tmp_path):
    """SCL and VDD swapped: the supply is on the left, so no wires over it."""
    path = _front_board(tmp_path, {**_SHARED, "U4": ("front:SENS", "SHT40",
                                                     ["SDA", "+5V", "SCL", "GND"])}, power=("+5V",))
    front = _front_of(path)
    assert "Humidity sensor" in [name for name, _own in front.groups]
    assert not {"U4", "C23"} & {s.ref for s in front.b.syms}


def test_asking_for_a_front_ends_titles_moves_nothing(tmp_path):
    sheet = sl.Sheet(_front_board(tmp_path))
    was = [(s.ref, s.new_at, s.mirror, s.body_box()) for s in sheet.syms]
    assert sl._block_titles(sheet)
    assert was == [(s.ref, s.new_at, s.mirror, s.body_box()) for s in sheet.syms]


@pytest.mark.parametrize("change", [
    # the second amplifier has a gain, so it follows nothing
    {"U2": ("front:AMP", "AMP", ["PH", "GRD2", "GND", "GND", "+12V", "OUT2", "GRD2", "FB"]),
     "R16": (R, "1k", ["FB", "OUT2"])},
    # one more part on the summing node than the drawing has a place for
    {"R16": (R, "1G", ["SUM", "GND"])},
    # the relay's guard contact goes elsewhere
    {"K1": ("front:RLY", "RLY", ["K1_COIL", "GRD9", "GRD_G", "BIAS_G", None, None, None, "GND"])},
    # a pin in use under the voltage's own, where its wire climbs
    {"U3": ("front:ADC2", "ADC", ["SCLK", "CS", "GND", "AIN2", "AIN1", "AIN0", "+12V"])},
    # nothing zeroes the voltage input
    {"K2": ("front:RLY", "RLY", ["K2_COIL", "NC", "ZERO", "PH9", None, None, None, "GND"])},
])
def test_a_near_miss_of_a_front_end_is_laid_out_as_before(tmp_path, change):
    assert _front_of(_front_board(tmp_path)) is not None
    path = _front_board(tmp_path, change)
    assert _front_of(path) is None


def test_a_wired_front_end_is_redrawn_only_where_no_count_is_worse(tmp_path, monkeypatch, capsys):
    """The site's copy of a sheet somebody wired keeps the old drawing unless
    the new one is no worse in any count."""
    path = _front_board(tmp_path)
    before = sl.netlist(path)
    was = path.read_text(encoding="utf-8")
    seen = []

    def measure(_lint, _path, _cli):        # the old drawing, then the new
        seen.append(1)
        return {"words": len(seen), "text_wire": 0 if len(seen) == 1 else 1}

    monkeypatch.setattr(sl, "_measure", measure)
    assert sl._front_redrawn(path, path, before, 9000, 99) == (None, 9000)
    assert path.read_text(encoding="utf-8") == was
    assert "text_wire" in capsys.readouterr().err
    assert len(seen) > 1                    # from here on every count is the same
    rep, _base = sl._front_redrawn(path, path, before, 9000, 99)
    assert "Voltage buffer" in rep["titles"]
    assert path.read_text(encoding="utf-8") != was and sl.netlist(path) == before
    # a sheet with no such part on it is not touched, or even measured
    other = _parts_board(tmp_path / "o", {"R1": (R, "1k", ["+12V", "GND"])})
    assert sl._front_redrawn(other, other, {}, 9000, 0) == (None, 9000)


@pytest.mark.parametrize("was,got,why", [
    ({"text_wire": 5}, {"text_wire": 1, "detours": 3}, None),   # one up, the sum down
    ({"text_wire": 5}, {"text_wire": 5}, "faults 5 -> 5"),
    # rf-plasma's ctrl sheet: 69 faults to 8, and a third of it cut off
    ({"text_wire": 69}, {"text_wire": 8, "off_page": 302}, "off the page 0 -> 302"),
])
def test_a_wired_sheets_redraw_needs_fewer_faults_and_nothing_cut_off(was, got, why):
    assert sl._redraw_better({"words": 9, **was}, {"words": 99, **got}, 1.0, 1.0) == why


def test_a_wired_sheets_redraw_may_not_take_a_bigger_page():
    was, got = {"text_wire": 5}, {"text_wire": 1}
    assert sl._redraw_better(was, got, 1.0, 2.0) == "bigger paper"
    assert sl._redraw_better({**was, "off_page": 3}, got, 1.0, 2.0) is None


def test_a_page_longer_than_an_a0_counts_as_bigger_than_one():
    def area(paper):
        return sl._paper_area(f"(kicad_sch (paper {paper}))")
    a0, strip = area('"A0"'), area('"User" 1523 626')    # hv-inverter: 0.95 m2 against 1.00
    assert strip > a0 > area('"A1"')
    assert area('"User" 1439 560') < strip
    assert area('"A0" portrait') == a0
    was, got = {"text_wire": 5}, {"text_wire": 1}
    assert sl._redraw_better(was, got, strip, a0) is None
    assert sl._redraw_better(was, got, a0, strip) == "bigger paper"


def test_a_wired_sheet_is_redrawn_only_where_the_faults_fall(tmp_path, monkeypatch, capsys):
    path = _front_board(tmp_path)
    before, original = sl.netlist(path), path.read_text(encoding="utf-8")
    drawn = original + "\n"                  # the tidied drawing the redraw must beat
    faults = {"was": 3, "got": 4}
    monkeypatch.setattr(sl, "_measure", lambda _l, p, _c: {
        "words": 1, "text_wire": faults["was" if p.read_text(encoding="utf-8") == drawn else "got"]})
    path.write_text(drawn, encoding="utf-8")
    rep, base = sl._wired_redrawn(path, path, before, 9000, 99, original)
    assert rep == {"redraw_refused": "faults 3 -> 4"} and base == 9000
    assert path.read_text(encoding="utf-8") == drawn
    assert "redraw refused" in capsys.readouterr().err
    faults["got"] = 1
    rep, base = sl._wired_redrawn(path, path, before, 9000, 99, original)
    assert rep["status"] == "redrawn" and rep["faults"] == [3, 1]
    assert path.read_text(encoding="utf-8") not in (drawn, original)
    assert sl.netlist(path) == before
    # nothing to mend: not redrawn at all
    path.write_text(drawn, encoding="utf-8")
    faults["was"] = 0
    assert sl._wired_redrawn(path, path, before, 9000, 99, original) == (None, 9000)


def test_a_drawing_off_its_paper_gets_a_page_that_holds_it(tmp_path):
    import schem_lint
    path = _front_board(tmp_path)
    before = sl.netlist(path)
    assert sl._onto_page(path, path, before) is None      # it is on its page
    text = re.sub(r'\(paper "[^"]*"[^()]*\)', '(paper "User" 40 40)',
                  path.read_text(encoding="utf-8"))
    path.write_text(text, encoding="utf-8")
    assert sl._onto_page(path, path, before) in [n for n, _w, _h in schlib.PAPERS]
    assert schem_lint.off_page(sl.Sheet(path), []) == []
    assert sl.netlist(path) == before


def test_a_drawing_wider_than_an_a0_is_packed_for_an_a0(tmp_path, monkeypatch):
    """It was packed for an A1, two sizes down from what it needs: too much
    of the sheet to move, so rf-plasma's ctrl sheet stayed off its page."""
    path = _front_board(tmp_path)
    monkeypatch.setattr(schlib, "drawn_bounds", lambda _p: (0.0, 0.0, 1400.0, 500.0))
    asked = []
    monkeypatch.setattr(sl, "_repack_plan", lambda _g, w, h, *_a, **_k: asked.append((w, h)))
    assert sl._repack_wired(path, path, {}) is None
    assert set(asked) == {(1189.0, 841.0)}


def _string_board(tmp_path: Path, n: int, second: bool = False) -> Path:
    """N resistors end to end on one level wire, IN to OUT, on 15.24 mm steps.
    SECOND: another wire runs the whole length under them."""
    s = schlib.Sheet("string")
    y = 50.8
    for i in range(n):
        s.add_component("Device:R", f"R{i + 1}", "470R", (50.8 + 15.24 * i, y), rotation=90)
    pins = [sorted(tuple(s.pin_pos(f"R{i + 1}", p)) for p in "12") for i in range(n)]
    runs = [(a[1], b[0]) for a, b in zip(pins, pins[1:])]
    first, last = pins[0][0], pins[-1][1]
    runs += [((first[0] - 5.08, y), first), (last, (last[0] + 5.08, y))]
    names = [("IN", (first[0] - 5.08, y)), ("OUT", (last[0] + 5.08, y))]
    if second:
        runs.append(((first[0], y + 20.32), (last[0], y + 20.32)))
        names.append(("LONG", (first[0], y + 20.32)))
    for a, b in runs:
        s.sch.wires.add(start=a, end=b)
    for name, at in names:
        s.sch.add_label(name, at)
    return s.save(tmp_path, readable=False)


def test_a_long_row_of_parts_folds_into_rows(tmp_path):
    """hv-ballast's 105 resistors in one line made a page 1.7 m wide and 0.1 m
    tall, with words too small to read."""
    import schem_lint
    path = _string_board(tmp_path, 85)
    assert sl._paper_name(path) == "User"
    before = sl.netlist(path)
    assert sl._fold_wide(path, path, before) in ("A4", "A3", "A2")
    assert sl.diff_netlists(before, sl.netlist(path)) == []
    sheet = sl.Sheet(path)
    assert schem_lint.off_page(sheet, []) == []
    rows = {}
    for sym in sheet.syms:
        box = sym.body_box()
        rows.setdefault(round((box[1] + box[3]) / 2, 2), []).append((box[0], int(sym.ref[1:])))
    assert len(rows) >= 3 and max(map(len, rows.values())) - min(map(len, rows.values())) <= 2
    # read like a page: left to right, then the next row down
    assert [r for y in sorted(rows) for _x, r in sorted(rows[y])] == list(range(1, 86))


def test_a_row_that_fits_a_paper_is_not_folded(tmp_path):
    path = _string_board(tmp_path, 20)
    text = path.read_text(encoding="utf-8")
    assert sl._fold_wide(path, path, sl.netlist(path)) is None
    assert path.read_text(encoding="utf-8") == text


def test_a_row_is_not_cut_where_a_second_wire_runs(tmp_path):
    path = _string_board(tmp_path, 85, second=True)
    text = path.read_text(encoding="utf-8")
    assert sl._fold_wide(path, path, sl.netlist(path)) is None
    assert path.read_text(encoding="utf-8") == text


def test_a_fold_that_reads_worse_is_undone(tmp_path, monkeypatch):
    path = _string_board(tmp_path, 85)
    text, before = path.read_text(encoding="utf-8"), sl.netlist(path)
    counts = iter([{"wire_cross": 0}])
    monkeypatch.setattr(sl, "_measure", lambda *_a: next(counts, {"wire_cross": 1}))
    assert sl._fold_wide(path, path, before) is None
    assert path.read_text(encoding="utf-8") == text


def test_fold_rows_come_out_even_and_need_a_cut_in_reach():
    cuts = [(float(x), 0) for x in range(10, 100, 10)]
    assert [x for x, _i in sl._fold_rows(cuts, 0.0, 100.0, 80.0)] == [50.0]
    assert sl._fold_rows([(10.0, 0), (90.0, 0)], 0.0, 100.0, 50.0) is None
    assert sl._fold_rows(cuts, 0.0, 100.0, 120.0) == []       # it fits as it is


@pytest.mark.parametrize("name,ground", [
    ("0V", True), ("/0V", True), ("0V_ISO", True), ("PGND", True), ("VSSA", True),
    ("0V85", False), ("/PWR_0V85_PG", False), ("0V9_MGT", False), ("0V75", False)])
def test_a_rail_below_one_volt_is_not_ground(name, ground):
    assert bool(sl._GND.search(name)) is ground


def test_a_core_rail_sheet_is_redrawn_with_its_nets(tmp_path):
    """0V85 and its power-good read as ground once, and were joined to GND: the
    self-check refused the redraw and the generator's raw page shipped."""
    s = schlib.Sheet("core")
    s.add_component("Device:C", "C1", "100u", (50.8, 50.8))
    s.wire_pins("C1", {"1": "0V85", "2": "GND"})
    s.add_component("Device:R", "R1", "10k", (76.2, 50.8))
    s.wire_pins("R1", {"1": "VDD5", "2": "PWR_0V85_PG"})
    s.add_component("Device:R", "R2", "10k", (101.6, 50.8))
    s.wire_pins("R2", {"1": "PWR_0V85_PG", "2": "GND"})
    old = sl.Sheet(s.save(tmp_path, readable=False))
    text, _r, _b = sl.redraw(old)
    out = tmp_path / "out.kicad_sch"
    out.write_text(text, encoding="utf-8")
    assert sl._partition(old).keys() == sl._partition(sl.Sheet(out)).keys()

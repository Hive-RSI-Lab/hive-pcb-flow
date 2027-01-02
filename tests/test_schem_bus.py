"""schem_bus: wires that cross pages as one line, and the sheets read back as single wires."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import schem_bus as sbus  # noqa: E402
import schem_draw as sd  # noqa: E402
import schem_layout as sl  # noqa: E402
import schlib  # noqa: E402

WIRES = ["D0", "D1", "D2", "D3", "CLK", "RST_N"]
COVER = """
def draw(p):
    BUS
    s = p.section("map", "1  Sheets")
    a = s.sheet("drive", (0, 0), right="RIGHT")
    b = s.sheet("listen", (40, 0), left="LEFT")
    for k in "JOINS".split():
        s.wire(a[k], b[k])
"""
CHILD = """
def draw(p):
    s = p.section("a", "1  Part")
    j = s.ic("J1", (20, 0), SIDE="1 2 3 4 5 6", bottom="7")
    for k in "123456":
        s.label(j[k], "SIDE")
"""
GROUPED = {"BUS": 'p.bus("CONTROL", "CLK RST_N")', "RIGHT": "D[0..3] {CONTROL}", "LEFT": "D[0..3] {CONTROL}",
           "JOINS": "D[0..3] {CONTROL}"}


def _cover(**change) -> str:
    text = COVER
    for k, v in (GROUPED | change).items():
        text = text.replace(k, v)
    return text


def _family(tmp_path: Path, cover: str | None = None) -> tuple[Path, Path]:
    """Two sheets with a connector each, joined by six wires."""
    kids = []
    for name, ref in (("drive", "J1"), ("listen", "J2")):
        s = schlib.Sheet(name)
        s.add_component("Connector_Generic:Conn_01x07", ref, "HEADER", (101.6, 76.2))
        s.wire_pins(ref, {"7": "GND"})
        for i, w in enumerate(WIRES, 1):
            s.hier_pin(w, ref=ref, pad=str(i), shape="passive")
        kids.append(s)
    root = schlib.Sheet("cover")
    root.power_flag("GND", (25.4, 177.8), sym="power:GND")
    p = schlib.Project(root)
    for i, k in enumerate(kids):
        p.add_sheet(k, at=(101.6, 50.8 + 50.8 * i), size=(25.4, 30.48), nets=WIRES)
    p.save(tmp_path, readable=False)
    plans = tmp_path / "drawing"
    plans.mkdir()
    (plans / "cover.py").write_text(cover or _cover(), encoding="utf-8")
    (plans / "drive.py").write_text(CHILD.replace("SIDE", "right"), encoding="utf-8")
    (plans / "listen.py").write_text(CHILD.replace("SIDE", "left").replace("J1", "J2"), encoding="utf-8")
    return tmp_path / "cover.kicad_sch", plans


def _forms(text: str) -> list[tuple[str, str]]:
    _h, a0, b0 = next(sl.forms(text))
    return [(h, text[a:b]) for h, a, b in sl.forms(text, a0 + 1, b0 - 1)]


@pytest.mark.parametrize("name, want", [
    ("D[0..3]", ["D0", "D1", "D2", "D3"]),
    ("D[3..2]", ["D3", "D2"]),
    ("{CONTROL}", ["CLK", "RST_N"]),
    ("{OTHER}", None),
    ("D0", None),
    ("~{RST}", None),                            # a name with a bar over it
    ("D[0]", None),
])
def test_what_is_in_a_group(name, want):
    assert sbus.members(name, {"CONTROL": ["CLK", "RST_N"]}) == want


@pytest.mark.parametrize("wires, want", [
    (["D0", "D1", "D2"], "D0 to D2"),
    (["D0", "D1"], "D0, D1"),                    # two are as short as they are
    (["CH1_F", "CH2_F", "CH3_F", "CHREF_F"], "CH1_F to CH3_F, CHREF_F"),
    (["CLK", "RST_N"], "CLK, RST_N"),
    (["A9", "A10", "A11"], "A9 to A11"),
])
def test_a_group_in_words(wires, want):
    assert sbus.told(wires) == want


def test_a_sheet_without_a_group_or_with_a_hand_drawn_bus_is_left_alone():
    plain = '(kicad_sch (label "D0" (at 0 0 0)))'
    byhand = '(kicad_sch (bus (pts (xy 0 0) (xy 9 0))) (bus_entry (at 1 1)) (label "D[0..3]" (at 0 0 0)))'
    assert sbus.unbundle(plain) == (plain, {}) and sbus.unbundle(byhand) == (byhand, {})


def test_live_six_wires_run_as_two_lines_and_read_back_as_six(tmp_path):
    top, plans = _family(tmp_path)
    before = sl.netlist(top)
    rep, code = sd.run(top, plans, None, False)
    assert (code, rep["netlist_changes"], rep["erc_new_warnings"], rep["lint"]) == (0, [], {}, []), rep
    first = {f: f.read_bytes() for f in sl.sheet_files(top)}
    cover = top.read_text(encoding="utf-8")
    assert {"bus", "bus_alias"} <= {h for h, _t in _forms(cover)}
    assert '(bus_alias "CONTROL" (members "CLK" "RST_N"))' in cover
    assert '(pin "D[0..3]" ' in cover and '(pin "{CONTROL}" ' in cover and '(pin "D0" ' not in cover
    for s in [x for x in sd.Page(top).syms if x.ref.startswith("sheet ")]:
        assert {p.name for p in s.pins} == set(WIRES)
    assert sl.netlist(top) is not None and sd._same_parts(before, sl.netlist(top)) == []
    rep, code = sd.run(top, plans, None, False)   # drawing it again changes nothing
    assert code == 0 and {f: f.read_bytes() for f in first} == first


def test_live_the_other_sheet_keeps_each_wires_name_and_page(tmp_path):
    top, plans = _family(tmp_path)
    assert sd.run(top, plans, None, False)[1] == 0
    drive = (tmp_path / "drive.kicad_sch").read_text(encoding="utf-8")
    hier = [t for h, t in _forms(drive) if h == "hierarchical_label"]
    assert sorted(sbus._name(t) for t in hier) == ["D[0..3]", "{CONTROL}"]
    plain = [sbus._name(t) for h, t in _forms(drive) if h == "label" and sbus.PORT in t]
    assert sorted(plain) == sorted(WIRES)
    assert drive.count('(text "p 3"') == len(WIRES) + 2         # and the two lines' own names
    assert '(text "D0 to D3"' in drive and '(text "CLK, RST_N"' in drive
    page = sd.Page(tmp_path / "drive.kicad_sch")
    assert set(page.bundles) == {"D[0..3]", "{CONTROL}"}
    assert {h[0] for n in page.nets for h in n.hiers} == set(WIRES)


def test_live_one_sheet_drawn_alone_keeps_the_groups_it_has(tmp_path):
    top, plans = _family(tmp_path)
    assert sd.run(top, plans, None, False)[1] == 0
    out = tmp_path / "out"
    assert sd.run(top, plans, out, False, only="drive")[1] == 0
    assert (out / "drive.kicad_sch").read_bytes() == (tmp_path / "drive.kicad_sch").read_bytes()


def test_live_a_group_taken_out_of_the_plan_goes_back_to_single_wires(tmp_path):
    top, plans = _family(tmp_path)
    before = sl.netlist(top)
    assert sd.run(top, plans, None, False)[1] == 0
    each = " ".join(WIRES)
    (plans / "cover.py").write_text(_cover(BUS="", RIGHT=each, LEFT=each, JOINS=each), encoding="utf-8")
    rep, code = sd.run(top, plans, None, False)
    assert code == 0 and rep["netlist_changes"] == [], rep
    for f in sl.sheet_files(top):
        assert not {"bus", "bus_alias"} & {h for h, _t in _forms(f.read_text(encoding="utf-8"))}
    assert sd._same_parts(before, sl.netlist(top)) == []


@pytest.mark.parametrize("change, says", [
    ({"BUS": 'p.bus("CONTROL", "CLK")'}, "two wires or more"),
    ({"BUS": 'p.bus("MY WIRES", "CLK RST_N")'}, "without spaces"),
    ({"BUS": 'p.bus("CONTROL", "CLK CLK")'}, "each once"),
    ({"BUS": 'p.bus("CONTROL", "CLK NOPE")'}, "holds NOPE"),
    ({"BUS": ""}, "has no pin '{CONTROL}'"),
    ({"RIGHT": "D0 D[0..3] {CONTROL}"}, "holds D0"),
])
def test_a_wrong_group_is_refused_with_the_reason(tmp_path, change, says):
    top, plans = _family(tmp_path, _cover(**change))
    sheets = {p: sd.Page(p) for p in sl.sheet_files(top)}
    sd.link_pages(top, sheets)
    with pytest.raises(sd.PlanError, match=says.replace("{", r"\{")):
        sd.load(top, plans / "cover.py", sheet=sheets[top])


def test_live_a_line_on_one_box_and_wires_on_the_other(tmp_path):
    """Nobody drew D0 to D3 across, so each is found by name: KiCad joins a name to the line that holds it."""
    top, plans = _family(tmp_path, _cover(RIGHT="{CONTROL} D[0..3]", LEFT="{CONTROL} - - D0 D1 D2 D3", JOINS="{CONTROL}"))
    f = plans / "listen.py"                      # a grouped wire's name stands over it: a gap under a flag
    f.write_text(f.read_text(encoding="utf-8").replace("1 2 3 4 5 6", "1 2 3 4 - 5 6"), encoding="utf-8")
    rep, code = sd.run(top, plans, None, False)
    assert (code, rep["netlist_changes"]) == (0, []), rep

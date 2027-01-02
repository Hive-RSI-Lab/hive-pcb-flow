"""schem_draw: a sheet drawn from a plan, and the gate that keeps it honest."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "tests"))

import schem_draw as sd  # noqa: E402
import schem_layout as sl  # noqa: E402
import schlib  # noqa: E402
from test_schem_layout import _board  # noqa: E402

PLAN = '''
def draw(p):
    p.title("Demo", "A regulator and a divider.")
    s = p.section("reg", "1  Regulator", "5 V to 3.3 V.")
    u = s.ic("U1", (8, 0), left="VI", right="VO", bottom="GND")
    a = s.put("C1", s.wire(u["VI"], u["VI"].left(4)), "down")
    s.put("C2", s.wire(u["VO"], u["VO"].right(3)), "down")
    s.power(a.start)
    s.note("The part drops 1.7 V.")
    s = p.section("div", "2  Divider")
    s.ic("J1", (0, 0), right="1 2 3")
    s.chain((12, 0), ["R1", "R2"], gap=2)
    p.rows(["reg", "div"])
'''


def _plan(tmp_path: Path, text: str = PLAN) -> Path:
    f = tmp_path / "plan.py"
    f.write_text(text, encoding="utf-8")
    return f


def _load(tmp_path: Path, text: str = PLAN) -> sd.Plan:
    return sd.load(_board(tmp_path), _plan(tmp_path, text))


def test_plan_draws_every_part_on_a_page_without_lint(tmp_path):
    plan = _load(tmp_path)
    assert plan.paper in ("A4", "A3")
    assert plan.lint() == []
    assert set(plan.claims) == {"U1", "C1", "C2", "J1", "R1", "R2"}


def test_a_part_left_out_is_named(tmp_path):
    with pytest.raises(sd.PlanError, match="not drawn: R2"):
        _load(tmp_path, PLAN.replace('["R1", "R2"], gap=2', '["R1"]'))


def test_a_pin_left_out_is_named(tmp_path):
    with pytest.raises(sd.PlanError, match="J1: pins not placed: 3"):
        _load(tmp_path, PLAN.replace('right="1 2 3"', 'right="1 2"'))


def test_a_wire_between_two_nets_is_refused(tmp_path):
    with pytest.raises(sd.PlanError):
        _load(tmp_path, PLAN.replace("    s.power(a.start)", '    s.wire(u["VI"], u["VO"])'))


def test_a_supply_symbol_stands_on_the_capacitor_not_on_the_chips_name(tmp_path):
    s = _load(tmp_path).sections["reg"]
    c2 = next(pl for pl in s.parts if pl.sym.ref == "C2")
    assert [pw["c"] for pw in s.powers if pw["net"].name() == "+3V3"] == [sd.cell(c2.start)]


def test_a_short_stack_beside_a_tall_box_keeps_its_own_height(tmp_path):
    more = PLAN.replace('    p.rows(["reg", "div"])', """    s = p.section("why", "3  Why")
    s.note("One line.")
    p.sections["reg"].note("x\\n" * LINES)
    p.rows(["reg", ("div", "why")])""")
    near, far = (_load(tmp_path, more.replace("LINES", str(n))) for n in (1, 60))
    assert far.sections["reg"].page[3] > near.sections["reg"].page[3] + 60
    assert far.sections["why"].page[3] == pytest.approx(far.sections["why"].natural[1])
    for plan in (near, far):
        assert plan.lint() == []


def test_the_frame_goes_round_a_bare_chips_pins_and_crosses(tmp_path):
    s = _load(tmp_path).sections["reg"]
    u = next(pl for pl in s.parts if pl.sym.ref == "U1")
    x0, y0, x1, y1 = u.box()
    assert x1 - x0 > u.box(pins=False)[2] - u.box(pins=False)[0]
    e = s.extent()
    assert e[0] <= x0 and e[1] <= y0 and e[2] >= x1 and e[3] >= y1
    s.nc((90, 0))
    assert s.extent()[2] > 90 * sd.U


@pytest.mark.parametrize("num, units", [("5", 1), ("12", 2), ("H10", 2), ("A4-B9", 3)])
def test_a_long_pin_number_gets_a_pin_it_fits_on(tmp_path, num, units):
    plan = sd.Plan(sd.Page(_board(tmp_path)))
    next(p for p in plan.syms[("U1", 1)].pins if p.num == "3").num = num
    u = plan.section("reg", "1  Regulator").ic("U1", (0, 0), left=[num], right="VO", bottom="GND")
    assert {n / sd.U for *_p, n in u.shape.pins} == {units}
    assert sd.text_w(num) < units * sd.U + 0.1


def test_a_two_digit_number_stays_short_when_no_pin_is_left_open(tmp_path):
    plan = sd.Plan(sd.Page(_board(tmp_path)))
    pin = next(p for p in plan.syms[("U1", 1)].pins if p.num == "3")
    plan.sheet.pin_net[(("U1", 1), "12")] = plan.net_of(plan.syms[("U1", 1)], pin)
    pin.num = "12"
    u = plan.section("reg", "1  Regulator").ic("U1", (0, 0), left=["12"], right="VO", bottom="GND")
    assert {n / sd.U for *_p, n in u.shape.pins} == {1}


def test_lint_names_a_word_on_a_pin_number(tmp_path):
    plan = _load(tmp_path)
    s = plan.sections["reg"]
    assert not [x for x in plan.lint() if "pin number" in x]
    u = next(pl for pl in s.parts if pl.sym.ref == "U1")
    _num, (x0, y0, _x1, _y1) = u.number_boxes()[0]
    s._text(x0, y0, "oops")
    assert [x for x in plan.lint() if x.startswith("reg: oops is on U1's pin number")]


def test_a_name_on_an_upright_wire_starts_beside_it(tmp_path):
    plan = sd.Plan(sd.Page(_board(tmp_path)))
    s = plan.section("x", "X")
    s.segs.append(((0, 0), (0, 8)))
    s._name_beside((0, 4), net=None, kind="label", name="LED_A", shape="", room=None)
    assert s.labels[0]["c"] == (1, 4) and s.labels[0]["just"] == "left"
    assert ((0, 4), (1, 4)) in s.segs
    s.segs.append(((0, 12), (8, 12)))            # a level wire carries its name as before
    s._name_beside((2, 12), net=None, kind="label", name="LED_K", shape="", room=None)
    assert s.labels[1]["c"] == (2, 12)


def test_a_page_just_over_a_paper_size_says_by_how_much(tmp_path):
    plan = _load(tmp_path)
    assert plan.paper == "A4" and plan.over == ""
    room = sd.PAPERS["A4"][0]
    for x in range(12, 80):                      # push the divider right until the page tips over
        plan = _load(tmp_path, PLAN.replace("s.chain((12, 0)", f"s.chain(({x}, 0)"))
        if plan.paper != "A4":
            break
    assert plan.need[0] > room
    assert plan.over.startswith("A4 if it were ") and plan.over.endswith(" mm narrower")


def test_an_upright_page_swaps_the_sides_and_says_so_in_the_file(tmp_path):
    text = PLAN.replace("def draw(p):\n", "def draw(p):\n    p.upright()\n", 1)
    level, plan = _load(tmp_path), _load(tmp_path, text)
    assert (level.paper, plan.paper) == ("A4", "A4 portrait") and plan.lint() == []
    assert sd.SIZES["A2 portrait"] == (420, 594) and "A4 portrait" not in sd.PAPERS
    assert '(paper "A4" portrait)' in sd.emit(plan, sd.Drawn())


def test_every_missing_thing_is_named_at_once(tmp_path):
    text = PLAN.replace('["R1", "R2"], gap=2', '["R1"]').replace('right="1 2 3"', 'right="1 2"')
    with pytest.raises(sd.PlanError, match="not drawn: R2; J1: pins not placed: 3"):
        _load(tmp_path, text)
    plan = sd.load(_board(tmp_path), _plan(tmp_path, text), draft=True)
    assert plan.todo[0] == "not drawn: R2" and plan.todo[1].startswith("J1: pins not placed: 3")
    assert plan.paper


def test_lint_names_a_value_that_runs_into_the_next_part(tmp_path):
    plan = _load(tmp_path)
    s = plan.sections["reg"]
    c1 = next(pl for pl in s.parts if pl.sym.ref == "C1")
    assert plan.lint() == []
    x0, y0, x1, y1 = c1.leads()[0][1]
    s._text(x0 - 6, (y0 + y1) / 2 - 0.6, "PESDNC2FD5VB")
    assert any(x.startswith("reg: PESDNC2FD5VB is on C1's pin") for x in plan.lint())


def test_a_test_pad_named_for_its_net_says_it_once(tmp_path):
    s = schlib.Sheet("pads")
    s.add_component("Connector:TestPoint", "TP1", "SIG", (50.8, 50.8))
    s.wire_pins("TP1", {"1": "SIG"})
    s.add_component("Connector:TestPoint", "TP2", "probe here", (63.5, 50.8))
    s.wire_pins("TP2", {"1": "SIG"})
    path = s.save(tmp_path, readable=False)
    plan = sd.load(path, _plan(tmp_path, '''
def draw(p):
    s = p.section("pads", "Pads")
    s.put("TP1", (0, 0), "down")
    s.put("TP2", (12, 0), "down")
'''))
    assert [sorted(pl.fields) for pl in plan.sections["pads"].parts] == [["Reference"], ["Reference", "Value"]]


def test_listing_gives_each_pin_its_net(tmp_path):
    rows = {r["ref"]: r for r in sd.listing(_board(tmp_path))["parts"]["demo"]}
    assert rows["R1"]["kind"] == "r"
    assert [p.split(" -> ")[1] for p in rows["R1"]["pins"]] == ["SIG", "TAP"]


def test_plans_for_a_folder_must_match_the_sheets(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "nope.py").write_text("", encoding="utf-8")
    with pytest.raises(sd.PlanError, match="no sheet for the plan nope"):
        sd.plans_for([tmp_path / "a.kicad_sch"], tmp_path / "d", None)


def test_live_in_place_keeps_the_netlist_and_the_layout_leaves_it_alone(tmp_path):
    top = _board(tmp_path)
    before = sl.netlist(top)
    rep, code = sd.run(top, _plan(tmp_path), None, False)
    assert (code, rep["netlist_changes"], rep["erc_new_warnings"], rep["lint"]) == (0, [], {}, [])
    assert sd._same_parts(before, sl.netlist(top)) == []
    drawn = top.read_text(encoding="utf-8")
    assert sl.from_plan(drawn)
    rep, _ = sl.run(top)
    assert rep["sheets"][top.name]["why"] == "drawn from a plan"
    assert top.read_text(encoding="utf-8") == drawn


def test_live_a_chip_in_two_boxes_is_put_back_for_the_next_plan(tmp_path):
    split = PLAN.replace('left="VI", right="VO", bottom="GND")', 'left="VI", right="VO")').replace(
        '    s = p.section("div"', '    s.ic("U1", (8, 8), bottom="GND")\n    s = p.section("div"')
    top = _board(tmp_path)
    drawn = []
    for text in (split, split, split, PLAN):
        rep, code = sd.run(top, _plan(tmp_path, text), None, False)
        assert code == 0, json.dumps(rep, indent=1)
        drawn.append(top.read_text(encoding="utf-8"))
    assert drawn[1] == drawn[2]
    assert [s.unit for s in sl.Sheet(top).syms if s.ref == "U1"] == [1]


def test_live_save_draws_from_the_plan_beside_the_sheet_or_says_why_not(tmp_path):
    top = _board(tmp_path)
    (tmp_path / "gen").mkdir()
    (tmp_path / "gen" / "drawing.py").write_text(PLAN.replace('"R2"', '"R9"'), encoding="utf-8")
    assert "R9" in schlib._readable(top)["plan_failed"]
    top = _board(tmp_path)
    (tmp_path / "gen" / "drawing.py").write_text(PLAN, encoding="utf-8")
    assert schlib._readable(top)["written"] == str(top)


def test_live_supply_flags_on_a_page_with_no_parts_pass_the_rule_check(tmp_path):
    s = schlib.Sheet("cover")
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    s.power_flag("+5V", (50.8, 127.0), sym="power:+5V")
    top = s.save(tmp_path, readable=False)
    rep, _ = sd.run(top, _plan(tmp_path, "def draw(p):\n    p.title('Cover')\n    p.about().note('Two supplies.')\n"), None, False)
    assert (rep["netlist_changes"], rep["erc_errors"][1], rep["lint"]) == ([], 0, [])
    # KiCad 10.0.8 on warns of a plain label named like a power symbol; drawing it again adds no second name
    first = Path(rep["written"]).read_text(encoding="utf-8")
    assert '(label "' not in first and first.count("(global_label ") == 2
    again, _ = sd.run(Path(rep["written"]), tmp_path / "plan.py", None, False)
    assert Path(again["written"]).read_text(encoding="utf-8").count("(global_label ") == 2


def test_boxes_end_at_their_content_not_at_the_page(tmp_path):
    plan = _load(tmp_path)
    x, _y, w, _h = plan.sections["reg"].page
    x2, _y2, w2, _h2 = plan.sections["div"].page
    assert w <= plan.sections["reg"].natural[0] / sd.WIDEN and w2 <= plan.sections["div"].natural[0] / sd.WIDEN


def test_boxes_out_of_reading_order_are_named(tmp_path):
    plan = _load(tmp_path, PLAN.replace('["reg", "div"]', '["div", "reg"]'))
    assert plan.lint() == ["reg: box 1 comes after box 2 on the page: number them in reading order"]


def test_a_connector_says_what_its_pins_are_for(tmp_path):
    plan = _load(tmp_path, PLAN.replace('right="1 2 3")', 'right="1 2 3", says={"1": "5 V in", "3": "ground"})'))
    words = [t["s"] for t in plan.sections["div"].texts]
    assert "5 V in" in words and "ground" in words and plan.lint() == []
    with pytest.raises(sd.PlanError, match="aren't drawn here: 9"):
        _load(tmp_path, PLAN.replace('right="1 2 3")', 'right="1 2 3", says={"9": "x"})'))


def test_words_at_the_top_and_bottom_of_a_chip_lie_level_inside_it(tmp_path):
    drawn = PLAN.replace('right="1 2 3")', 'top="1 ------ 2", bottom="3", says={"1 2": "V+", "3": "ground"})')
    assert drawn != PLAN
    plan = _load(tmp_path, drawn)
    words = [t["s"] for t in plan.sections["div"].texts]
    assert words.count("V+") == 1 and words.count("ground") == 1
    assert not [x for x in plan.lint() if "V+" in x or "ground" in x]
    with pytest.raises(sd.PlanError, match="only on the top or the bottom, not 1 2"):
        _load(tmp_path, PLAN.replace('right="1 2 3")', 'right="1 2 3", says={"1 2": "x"})'))


def test_a_part_that_is_not_fitted_is_crossed_out(tmp_path):
    s = schlib.Sheet("spare")
    s.add_component("Device:R", "R1", "22R", (101.6, 76.2), fields={"Variant": "DNP"})
    s.add_component("Device:R", "R2", "10k", (127.0, 76.2))
    s.wire_pins("R1", {"1": "SIG", "2": "GND"})
    s.wire_pins("R2", {"1": "SIG", "2": "GND"})
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    path = s.save(tmp_path, readable=False)
    plan = sd.load(path, _plan(tmp_path, '''
def draw(p):
    s = p.section("x", "1  Spare part")
    s.bank((0, 0), ["R1", "R2"])
'''))
    lines = [g for g in plan.sections["x"].shapes if g[0] == "line" and g[3] == sd.OUT]
    assert len(lines) == 2
    x0, y0, x1, y1 = plan.sections["x"].parts[0].box()
    assert all(x0 - 2 <= x <= x1 + 2 and y0 <= y <= y1 for g in lines for x, y in g[1])


def test_a_pair_of_transistors_is_drawn_as_two(tmp_path):
    s = schlib.Sheet("pair")
    s.add_component("Connector_Generic:Conn_01x06", "Q1", "BC847BS", (101.6, 76.2))
    s.wire_pins("Q1", {"1": "GND", "2": "IN", "3": "OUT", "4": "GND", "5": "MID", "6": "MID"})
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    path = s.save(tmp_path, readable=False)
    text = path.read_text(encoding="utf-8")
    for n, name in zip("123456", "EBCEBC"):
        assert f'(name "Pin_{n}"' in text
        text = text.replace(f'(name "Pin_{n}"', f'(name "{name}"')
    path.write_text(text, encoding="utf-8")
    both = '''
def draw(p):
    s = p.section("x", "1  Two switches")
    a = s.put("Q1", (0, 0), pin="2", half="2 6 1")
    b = s.put("Q1", s.wire(a["6"], a["6"].up(1), a["6"].up(1).right(6)), pin="5", half="5 3 4")
'''
    plan = sd.load(path, _plan(tmp_path, both))
    assert [(pl.sym.ref, pl.unit, pl.kind) for pl in plan.sections["x"].parts] == [("Q1", 1, "npn"), ("Q1", 2, "npn")]
    assert plan.lint() == []
    with pytest.raises(sd.PlanError, match="is called E, not B"):
        sd.load(path, _plan(tmp_path, both.replace('half="2 6 1"', 'half="1 6 2"')))
    boxed = '''
def draw(p):
    p.section("x", "1  Two switches").ic("Q1", (0, 0), left="2 - 5", right="6 - 3", bottom="1 4")
'''
    plan = sd.load(path, _plan(tmp_path, boxed))
    assert any("Q1 is a plain box: draw each half" in x for x in plan.lint())


def _spares(tmp_path, body, dnp=False, **parts):
    s = schlib.Sheet("spare")
    for i, (ref, (lib, val, nets)) in enumerate(parts.items()):
        s.add_component(lib, ref, val, (76.2 + 25.4 * i, 76.2), fields={"Variant": "DNP"} if ref != "R9" else {})
        s.wire_pins(ref, nets)
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    path = s.save(tmp_path, readable=False)
    if dnp:
        text = path.read_text(encoding="utf-8")
        assert "(dnp no)" in text
        path.write_text(text.replace("(dnp no)", "(dnp yes)"), encoding="utf-8")
    return sd.load(path, _plan(tmp_path, "def draw(p):\n    s = p.section('x', '1  Spares')\n" + body))


@pytest.mark.parametrize("dnp", (False, True))
def test_a_cross_stays_off_every_value(tmp_path, dnp):
    two = {"1": "SIG", "2": "GND"}
    plan = _spares(tmp_path, """    s.bank((0, 0), ["C1", "C2", "R1"])
    s.put("R2", (0, 12), "right")
""", dnp, C1=("Device:C", "100nF 50V X7R", two), C2=("Device:C", "4.7uF 25V X5R", two),
                   R1=("Device:R", "10k 1%", two), R2=("Device:R", "22R", two))
    sec = plan.sections["x"]
    words = [sd.sl.text_box(getattr(pl.sym, "ref" if nm == "Reference" else "value"), (x, y), j)
             for pl in sec.parts for nm, (x, y, j) in pl.fields.items()]
    for pl in sec.parts:
        a, b, c, d = pl.cross
        assert not [w for w in words if w[0] < c and w[2] > a and w[1] < d and w[3] > b], pl.sym.ref
    assert plan.lint() == []


def test_a_wired_hole_has_a_pin_to_wire_from(tmp_path):
    plan = _spares(tmp_path, """    h = s.mark("H1", (0, 0))
    s.power(h.start)
    s.put("R9", (12, 0))
""", H1=("Mechanical:MountingHole_Pad", "M3", {"1": "GND"}), R9=("Device:R", "1k", {"1": "SIG", "2": "GND"}))
    assert plan.lint() == []


def test_a_diode_with_numbered_pins_takes_its_anode_from_the_plan(tmp_path):
    d = {"D1": ("Connector_Generic:Conn_01x02", "BZT52C12", {"1": "SIG", "2": "GND"})}
    with pytest.raises(sd.PlanError, match="p.anodes"):
        _spares(tmp_path, '    s.put("D1", (0, 0), kind="zener")\n', **d)
    plan = _spares(tmp_path, '    s.put("D1", (0, 0), kind="zener", anode="2")\n', **d)
    assert plan.sections["x"].parts[0].start.net.name() == "GND"


@pytest.mark.parametrize("value, kind", [("SMBJ15A", "zener"), ("SMF5.0A", "zener"), ("SMBJ26CA", "tvs")])
def test_a_surge_diode_that_clamps_one_way_is_drawn_that_way(tmp_path, value, kind):
    d = dict(D1=("Connector_Generic:Conn_01x02", value, {"1": "SIG", "2": "GND"}))
    plan = _spares(tmp_path, '    p.anodes(D1="2")\n    s.bank((0, 0), ["D1"])\n', **d)
    assert (plan.sections["x"].parts[0].kind, plan.sections["x"].parts[0].start.net.name()) == (kind, "GND")


def test_names_that_touch_are_named(tmp_path):
    plan = _load(tmp_path, PLAN)
    sec = plan.sections["div"]
    r1 = next(pl for pl in sec.parts if pl.sym.ref == "R1")
    x, y, just = r1.fields["Value"]
    w = sd.text_w(r1.sym.value)
    r2 = next(pl for pl in sec.parts if pl.sym.ref == "R2")
    r2.fields["Reference"] = (x + w + 0.2, y, just)
    assert [m for m in plan.lint() if "touches" in m]


def test_a_plain_name_joins_a_sheet_label_drawn_elsewhere(tmp_path):
    s = schlib.Sheet("two")
    for i, ref in enumerate(("R1", "R2")):
        s.add_component("Device:R", ref, "1k", (76.2 + 25.4 * i, 76.2))
        s.wire_pins(ref, {"1": "SW", "2": "GND"})
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    path = s.save(tmp_path, readable=False)
    text = path.read_text(encoding="utf-8")
    k = text.index('(label "SW"')
    path.write_text(text[:k] + text[k:].replace('(label "SW"', '(hierarchical_label "SW" (shape input)', 1), encoding="utf-8")
    both = """
def draw(p):
    s = p.section("a", "1  One")
    s.label(s.put("R1", (0, 0), pin="1").start, "left")
    s = p.section("b", "2  Two")
    s.put("R2", (0, 0), pin="1")
"""
    plan = sd.load(path, _plan(tmp_path, both))
    kinds = {k: [lb["kind"] for lb in s.labels] for k, s in plan.sections.items()}
    assert kinds["a"] == ["hierarchical_label"] and kinds["b"] == ["label"]
    plan = sd.load(path, _plan(tmp_path, both.replace('s.put("R2", (0, 0), pin="1")', 's.ic("R2", (0, 0), left="1", right="2")')))
    assert [lb["kind"] for lb in plan.sections["b"].labels] == ["hierarchical_label"]      # a chip's pin keeps the flag


def test_a_mosfet_with_a_source_pin_for_the_gate_drive(tmp_path):
    s = schlib.Sheet("fet")
    s.add_component("Connector_Generic:Conn_01x05", "Q1", "EPC2307", (101.6, 76.2))
    s.wire_pins("Q1", {"1": "GATE", "2": "RETURN", "3": "BUS", "4": "SW", "5": "SW"})
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    path = s.save(tmp_path, readable=False)
    text = path.read_text(encoding="utf-8")
    for n, name in zip("12345", "GSDSS"):
        text = text.replace(f'(name "Pin_{n}"', f'(name "{name}"')
    path.write_text(text, encoding="utf-8")
    plan = sd.load(path, _plan(tmp_path, """
def draw(p):
    s = p.section("x", "1  Switch")
    s.put("Q1", (0, 0), pin="1")
"""))
    q = plan.sections["x"].parts[0]
    assert (q.kind, q.end.net.name()) == ("nmos", "SW")                     # two pins on SW: that is the source
    assert (q["2"].x, q["2"].y) == (q["1"].x, q["1"].y + 1) and plan.lint() == []


def test_a_button_with_two_pins_joined_to_nothing_is_still_a_button(tmp_path):
    s = schlib.Sheet("btn")
    s.add_component("Connector_Generic:Conn_01x04", "SW1", "BOOT", (76.2, 76.2))
    s.wire_pins("SW1", {"1": "EN", "2": "NC", "3": "NC", "4": "GND"})
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    path = s.save(tmp_path, readable=False)
    plan = sd.load(path, _plan(tmp_path, """
def draw(p):
    s = p.section("x", "1  Button")
    s.put("SW1", (0, 0), kind="sw")
"""))
    sw = plan.sections["x"].parts[0]
    assert {sw.start.net.name(), sw.end.net.name()} == {"EN", "GND"}
    assert plan.lint() == []


def _crystal(tmp_path: Path, body: str, nets: dict[str, str]) -> sd.Plan:
    s = schlib.Sheet("xt")
    s.add_component("Connector_Generic:Conn_01x04", "Y1", "25MHz", (76.2, 76.2))
    s.wire_pins("Y1", nets)
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    s.power_flag("+3V3", (50.8, 127.0), sym="power:+3V3")
    return sd.load(s.save(tmp_path, readable=False), _plan(tmp_path, f"\ndef draw(p):\n    s = p.section('x', '1  Clock')\n    {body}\n"))


@pytest.mark.parametrize("args, side", [("'down'", "left"), ("'down', flip=True", "right"), ("'right'", "down"),
                                        ("'left'", "down"), ("'up'", "left"), ("'right', flip=True", "up")])
def test_a_crystal_in_a_grounded_case_is_drawn_as_a_crystal(tmp_path, args, side):
    plan = _crystal(tmp_path, f's.put("Y1", (0, 0), {args})', {"1": "XI", "2": "GND", "3": "XO", "4": "GND"})
    y = plan.sections["x"].parts[0]
    assert (y.kind, {y.start.net.name(), y.end.net.name()}) == ("xtal", {"XI", "XO"})
    assert {y["2"].dir, y["4"].dir} == {side} and sd.cell(y["2"]) == sd.cell(y["4"]) and plan.lint() == []


def test_a_crystal_drawn_as_a_box_is_named_and_an_oscillator_is_not(tmp_path):
    box = 's.ic("Y1", (0, 0), left="1 2", right="3 4")'
    assert "Y1 is a plain box: draw it with put()" in " ".join(
        _crystal(tmp_path, box, {"1": "XI", "2": "GND", "3": "XO", "4": "GND"}).lint())
    assert not _crystal(tmp_path, box, {"1": "EN", "2": "GND", "3": "CLK", "4": "+3V3"}).lint()


def test_a_row_places_the_power_flags(tmp_path):
    foot = _load(tmp_path)
    plan = _load(tmp_path, PLAN.replace('["reg", "div"]', '["reg", ("div", "flags")]'))
    assert foot.aux.page[1] > foot.sections["div"].page[1] + foot.sections["div"].page[3]
    assert plan.aux.page[0] == plan.sections["div"].page[0] and plan.lint() == []


def test_the_plan_sets_how_many_flags_stand_in_a_row(tmp_path):
    each = [_load(tmp_path, PLAN + f"    p.flag_rows(across={n})\n").aux for n in (1, 9)]
    lines = [{w["c"][1] for w in aux.powers} for aux in each]
    assert len(lines[0]) > 1 and len(lines[1]) == 1
    with pytest.raises(sd.PlanError):
        _load(tmp_path, PLAN + "    p.flag_rows(across=0)\n")


def test_a_row_that_names_flags_a_sheet_does_not_need_is_fine(tmp_path):
    s = schlib.Sheet("none")
    s.add_component("Device:R", "R1", "1k", (76.2, 76.2))
    s.wire_pins("R1", {"1": "A", "2": "B"})
    plan = sd.load(s.save(tmp_path, readable=False), _plan(tmp_path, """
def draw(p):
    s = p.section("x", "1  One")
    s.put("R1", (0, 0))
    p.rows([("x", "flags")], ["flags"])
"""))
    assert plan.aux is None and plan.order == [[("x",)]]


def test_the_power_flags_go_beside_a_row_when_that_saves_a_paper_size(tmp_path):
    for lines, moved in ((36, False), (44, True)):       # with the flags at the foot, 44 lines need an A3 page
        plan = _load(tmp_path, PLAN.replace("The part drops 1.7 V.", "x\\n" * lines))
        assert (plan.paper, plan.order == [["reg", ("div", "flags")]], plan.lint()) == ("A4", moved, [])


def test_hidden_pins_stacked_on_one_that_shows_share_its_net(tmp_path):
    s = schlib.Sheet("hid")
    s.add_component("Connector_Generic:Conn_01x04", "J1", "chip", (76.2, 76.2))
    s.wire_pins("J1", {"1": "SIG", "2": "GND", "3": "GND", "4": "OUT"})
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    sheet = sd.load(s.save(tmp_path, readable=False), _plan(tmp_path, "def draw(p):\n    p.section('x', '1  Chip').ic('J1', (0, 0), left='1 2 3', right='4')\n")).sheet
    j = next(x for x in sheet.syms if x.ref == "J1")
    show, hid = (next(p for p in j.pins if p.num == n) for n in "23")
    hid.hidden, hid.lx, hid.ly = True, show.lx, show.ly
    net = sheet.pin_net.pop((j.key(), "3"))
    net.pins.remove((j, hid))
    plan = sd.Plan(sheet)
    assert plan.net_of(j, hid) is net and net.pins.count((j, hid)) == 1
    sd.Plan(sheet)                               # a second plan adds nothing
    assert net.pins.count((j, hid)) == 1


def test_a_name_below_a_point_turns_the_way_the_plan_says(tmp_path):
    body = """    r = s.put("R9", (0, 0), pin="GND")
    s.label(r.end, "down", turn="{}")
"""
    ends = []
    for way in ("left", "right"):
        (tmp_path / way).mkdir()
        plan = _spares(tmp_path / way, body.format(way), R9=("Device:R", "1k", {"1": "SIG", "2": "GND"}))
        sec = plan.sections["x"]
        ends.append(sec.labels[0]["c"][0] - sd.cell(sec.parts[0].end)[0])
    assert ends[0] < 0 < ends[1]


def test_step_boxes_hold_titles_and_words_of_two_lines(tmp_path):
    plan = _spares(tmp_path, """    s.put("R9", (0, 0))
    s.flow([("Battery\\nor USB", "3 V\\nto 5 V"), "Out"], at=(10, 0))
""", R9=("Device:R", "1k", {"1": "SIG", "2": "GND"}))
    sec = plan.sections["x"]
    (_r, (_x0, y0), (_x1, y1), *_), *_more = [g for g in sec.shapes if g[0] == "rect"]
    lines = [t for t in sec.texts if t["s"] in ("Battery\nor USB", "3 V\nto 5 V", "Out")]
    assert len(lines) == 3 and all(y0 < t["y"] and t["y"] + sd.text_h(t["s"]) < y1 for t in lines)
    head, words = lines[:2]
    assert head["y"] + sd.text_h(head["s"]) < words["y"]


def test_a_clamp_between_the_rails_lets_the_signal_wire_run_through(tmp_path):
    plan = _spares(tmp_path, """    r = s.put("R9", (0, 0), "right", pin="IN")
    d = s.put("D9", (6, 0), kind="clamp", pins="3 2 1")
    s.wire(r.end, d["3"])
    s.label(s.wire(d["3"], (10, 0)), "right")
""", R9=("Device:R", "1k", {"1": "IN", "2": "SIG"}),
         D9=("Connector_Generic:Conn_01x03", "BAV199", {"1": "GND", "2": "+3V3", "3": "SIG"}))
    d = next(pl for pl in plan.sections["x"].parts if pl.sym.ref == "D9")
    assert d["2"].y < d["3"].y < d["1"].y        # cathode to the supply on top, anode to ground below
    assert not [m for m in plan.lint() if "D9" in m]
    with pytest.raises(sd.PlanError, match="needs pins="):
        _spares(tmp_path, '    s.put("D9", (0, 0), kind="clamp")\n',
                D9=("Connector_Generic:Conn_01x03", "BAV199", {"1": "GND", "2": "+3V3", "3": "SIG"}))


def test_a_shunt_reference_takes_its_pins_in_order(tmp_path):
    plan = _spares(tmp_path, """    s.put("U9", (0, 0), kind="shunt", pins="1 2 3", pin="VREF")
""", U9=("Connector_Generic:Conn_01x03", "TLV431", {"1": "FB", "2": "VREF", "3": "GND"}))
    u = plan.sections["x"].parts[0]
    assert u["2"].y < u["1"].y < u["3"].y and u["1"].x < u["2"].x


def test_a_changeover_switch_takes_its_slider_and_contacts(tmp_path):
    slide = {"SW9": ("Connector_Generic:Conn_01x04", "MSK12C02", {"1": "VBAT", "2": "RUN", "4": "GND"})}
    plan = _spares(tmp_path, """    w = s.put("SW9", (0, 0), kind="spdt", pins="2 1 3")
    s.label(w["2"], "left")
    s.label(w["1"], "right")
    s.power(w["4"])
""", **slide)
    w = plan.sections["x"].parts[0]
    assert w["2"].x < w["1"].x == w["3"].x
    assert w["1"].y < w["2"].y < w["3"].y < w["4"].y       # the case comes out at the bottom
    assert not [m for m in plan.lint() if "SW9" in m]
    for body, says in (('s.put("SW9", (0, 0), kind="spdt")', "needs pins= : the slider"),
                       ('s.put("SW9", (0, 0))', "neither end's net: say kind='spdt'")):
        with pytest.raises(sd.PlanError, match=says):
            _spares(tmp_path, f"    {body}\n", **slide)


_RELAY = {"K9": ("Connector_Generic:Conn_01x08", "G6K-2F-Y", {"1": "+3V3", "8": "COIL", "3": "HI", "2": "GND", "4": "DRV", "6": "SNS", "5": "ON"})}


def test_a_relay_is_a_coil_over_its_contacts_at_rest(tmp_path):
    plan = _spares(tmp_path, """    k = s.relay("K9", (0, 0), coil="1 8", contacts="3 2 4 / 6 7 5")
""", **_RELAY)
    k = plan.sections["x"].parts[0]
    assert (k["3"].x, k["3"].y) == (0, 0) and (k.start, k.end) == (k["3"], k["4"])
    assert k["1"].y == k["8"].y < k["2"].y < k["3"].y < k["4"].y < k["7"].y < k["6"].y < k["5"].y
    assert k["1"].x == k["3"].x == k["6"].x < k["8"].x == k["2"].x == k["4"].x == k["5"].x == k["7"].x
    arms = [g[1] for g in k.shape.graphics if g[0] == "poly" and len(g[1]) == 2 and g[1][0][0] < -2]
    assert len(arms) == 2 and all(b[1] > a[1] + 2 for a, b in arms)       # each lies on the contact it rests on
    assert not [m for m in plan.lint() if "K9" in m]


def test_a_relay_comes_apart_into_its_coil_and_its_sets(tmp_path):
    plan = _spares(tmp_path, """    s.relay("K9", (0, 0), coil="1 8")
    s.relay("K9", (0, 12), contacts="3 2 4", flip=True)
    s.relay("K9", (12, 12), contacts="6 7 5")
""", **_RELAY)
    coil, turned, other = plan.sections["x"].parts
    assert len({pl.unit for pl in (coil, turned, other)}) == 3
    assert turned["3"].x > turned["2"].x == turned["4"].x and other["6"].x < other["7"].x


def test_a_relay_with_one_make_contact_is_drawn_open(tmp_path):
    plan = _spares(tmp_path, """    s.relay("K9", (0, 0), coil="1 2", contacts="3 - 4")
""", K9=("Connector_Generic:Conn_01x04", "HF32F", {"1": "+3V3", "2": "COIL", "3": "HI", "4": "DRV"}))
    k = plan.sections["x"].parts[0]
    assert k["3"].y == k["4"].y
    (a, b), = [g[1] for g in k.shape.graphics if g[0] == "poly" and len(g[1]) == 2 and g[1][0][0] < -2]
    assert b[1] - a[1] > 1.5


@pytest.mark.parametrize("call, says", [
    ('coil="1 8", contacts="3 2"', "takes three for each arm"),
    ('contacts="3 - -"', "takes three for each arm"),
    ('coil="1"', "isn't the coil's two pins"),
    ('coil="1 8", contacts="3 1 4"', "1 isn't a free pin of it, or is named twice"),
    ("", "needs coil= or contacts="),
])
def test_a_relay_says_what_is_wrong_with_its_pins(tmp_path, call, says):
    with pytest.raises(sd.PlanError, match=says):
        _spares(tmp_path, f'    s.relay("K9", (0, 0), {call})\n', **_RELAY)


_OPTO = {"U9": ("Connector_Generic:Conn_01x04", "TLP293", {"1": "+3V3", "2": "GND", "4": "HI", "3": "SNS"})}


def _corners(k):
    return {tuple(pt) for g in k.shape.graphics if g[0] == "poly" for pt in g[1]}


@pytest.mark.parametrize("flip", (False, True))
def test_an_opto_isolator_is_an_led_beside_a_transistor(tmp_path, flip):
    plan = _spares(tmp_path, f"""    s.opto("U9", (0, 0), led="1 2", out="4 3", flip={flip})
""", **_OPTO)
    k = plan.sections["x"].parts[0]
    assert (k["1"].x, k["1"].y) == (0, 0) and (k.start, k.end) == (k["1"], k["2"])
    assert k["1"].y == k["4"].y < k["2"].y == k["3"].y
    assert k["1"].x == k["2"].x and k["4"].x == k["3"].x and (k["1"].x > k["4"].x) == flip
    assert [g for g in k.shape.graphics if g[0] == "poly" and g[3] == "outline"], "the emitter has no arrow"
    assert not [g for g in k.shape.graphics if g[0] == "circle"]
    assert {(-5.08, 2.54), (-5.08, -2.54), (5.08, 2.54), (5.08, -2.54)} <= _corners(k)      # every pin meets a line
    assert not [m for m in plan.lint() if "U9" in m]


def test_a_light_driven_relay_is_an_led_beside_an_open_switch(tmp_path):
    plan = _spares(tmp_path, """    s.opto("U9", (0, 0), led="1 2", out="4 3", kind="switch", pin="4", flip=True)
""", **_OPTO)
    k = plan.sections["x"].parts[0]
    assert (k["4"].x, k["4"].y) == (0, 0) and k["1"].x > k["4"].x
    top, low = [g for g in k.shape.graphics if g[0] == "circle"]
    a, b = k.shape.graphics[-1][1]                       # the arm: hinged on the lower contact, clear of the upper one
    assert abs(a[1] - low[1][1]) < 0.5 and top[1][0] - b[0] > 2 * top[2]
    assert {(-5.08, 2.54), (-5.08, -2.54), (5.08, 2.54), (5.08, -2.54)} <= _corners(k)
    assert not [m for m in plan.lint() if "U9" in m]


def test_a_long_opto_name_stays_off_its_pin_numbers(tmp_path):
    plan = _spares(tmp_path, """    s.opto("U9", (0, 0), led="1 2", out="4 3")
""", U9=(_OPTO["U9"][0], "TLP383(D4GL)", _OPTO["U9"][2]))
    k = plan.sections["x"].parts[0]
    x, y, just = k.fields["Value"]
    low = sd.sl.text_box("TLP383(D4GL)", (x, y), just)
    assert low[2] - low[0] > 10.16                                        # wider than the box
    assert low[3] < k["1"].y * sd.U - 1.5                                 # a pin number is 1.27 mm tall, just over its line


def test_each_channel_of_an_opto_isolator_is_a_unit(tmp_path):
    plan = _spares(tmp_path, """    s.opto("U9", (0, 0), led="1 2", out="8 7")
    s.opto("U9", (0, 8), led="3 4", out="6 5")
""", U9=("Connector_Generic:Conn_01x08", "LTV-827", {"1": "+3V3", "2": "GND", "3": "HI", "4": "DRV", "5": "SNS", "6": "ON", "7": "COIL", "8": "LOW"}))
    one, two = plan.sections["x"].parts
    assert one.unit != two.unit and two["3"].y - one["1"].y == 8


@pytest.mark.parametrize("call, says", [
    ('led="1", out="4 3"', "isn't the LED's anode and cathode"),
    ('led="1 2", out="4"', "the collector and the emitter"),
    ('led="1 2", out="4", kind="switch"', "the switch's two contacts"),
    ('led="1 2", out="4 1"', "1 isn't a free pin of it, or is named twice"),
    ('led="1 2", out="4 3", kind="triac"', "use npn or switch"),
])
def test_an_opto_isolator_says_what_is_wrong_with_its_pins(tmp_path, call, says):
    with pytest.raises(sd.PlanError, match=says):
        _spares(tmp_path, f'    s.opto("U9", (0, 0), {call})\n', **_OPTO)


_AMP8 = {"1": "ON", "2": "SNS", "3": "HI", "4": "GND", "5": "SIG", "6": "DRV", "7": "LOW", "8": "+3V3"}
_AMP = {"U9": ("Connector_Generic:Conn_01x08", "LM358", _AMP8)}


def _amp_of(n):
    """A part with as many pins as the call names."""
    return {"U9": (f"Connector_Generic:Conn_01x{n:02d}", "LM358", {k: v for k, v in _AMP8.items() if int(k) <= n})}


@pytest.mark.parametrize("flip", (False, True))
def test_an_amplifier_is_a_triangle_with_its_signs(tmp_path, flip):
    plan = _spares(tmp_path, f"""    s.amp("U9", (0, 0), plus="3", minus="2", out="1", top="8", bottom="4", flip={flip})
    s.amp("U9", (0, 12), plus="5", minus="6", out="7", flip={flip})
""", **_AMP)
    one, two = plan.sections["x"].parts
    assert one.unit != two.unit and two["5"].y - one["3"].y == 12
    assert (one["3"].x, one["3"].y) == (0, 0) and (one.start, one.end) == (one["3"], one["1"])
    assert one["2"].y == one["3"].y - 2 and one["1"].y == one["3"].y - 1 and (one["1"].x < 0) == flip
    assert one["8"].dir == "up" and one["4"].dir == "down" and one["8"].x == one["4"].x
    body, *signs = [g[1] for g in one.shape.graphics]
    assert len(set(body)) == 3
    at = [s[0][1] for s in signs]                        # minus: one line, upper; plus: two lines, lower
    assert len(signs) == 3 and sorted(at)[-1] == 2.54
    assert not [m for m in plan.lint() if "U9" in m]


def test_every_pin_of_an_amplifier_meets_its_triangle(tmp_path):
    plan = _spares(tmp_path, """    s.amp("U9", (0, 0), plus="3", minus="2", out="1", top="8", bottom="4 5 6 7", plus_up=True, says={"6 7": "guard"})
""", U9=(_AMP["U9"][0], "LM358", _AMP8 | {"5": "GND", "6": "LOW"}))
    k = plan.sections["x"].parts[0]
    assert k["3"].y == k["2"].y - 2
    tri = k.shape.graphics[0][1]
    left, half = tri[0]
    for p, x, y, a, n in k.shape.pins:
        ex, ey = x + n * round(sd.math.cos(sd.math.radians(a))), y + n * round(sd.math.sin(sd.math.radians(a)))
        assert ex == pytest.approx(left) or abs(ey) == pytest.approx(half * (1 - (ex - left) / (-2 * left))), p.num
        assert x / sd.U == round(x / sd.U) and y / sd.U == round(y / sd.U)
    assert [t["s"] for t in plan.sections["x"].texts if t["s"] == "guard"]
    assert not [m for m in plan.lint() if "U9" in m or "guard" in m]


def test_an_amplifier_with_two_outputs_crosses_them(tmp_path):
    plan = _spares(tmp_path, """    s.amp("U9", (0, 0), plus="3", minus="2", out="1 5", top="6", bottom="4")
""", **_amp_of(6))
    k = plan.sections["x"].parts[0]
    assert k["1"].y == k["2"].y and k["5"].y == k["3"].y and k["1"].x == k["5"].x
    assert not [m for m in plan.lint() if "U9" in m]


def test_an_amplifier_leaves_the_corners_beside_its_slopes_free(tmp_path):
    plan = _spares(tmp_path, """    k = s.amp("U9", (0, 0), plus="3", minus="2", out="1", bottom="4")
    s.text((k.end.x - 2, k.end.y - 2), "x")
    s.text((k.end.x - 4.5, k.end.y - 0.5), "on it")
""", **_amp_of(4))
    said = [m for m in plan.lint() if "part U9" in m]
    assert len(said) == 1 and "on it" in said[0]


@pytest.mark.parametrize("call, says", [
    ('plus="3 2", minus="2", out="1"', "give one pin for each input"),
    ('plus="3", minus="2", out="1 7 8"', "the plus and the minus output"),
    ('plus="3", minus="3", out="1"', "3 isn't a free pin of it, or is named twice"),
    ('plus="3", minus="2", out="1", top="8", says={"1": "x"}', "isn't the first or the last"),
    ('plus="3", minus="2", out="1", text="right"', "use above or below"),
])
def test_an_amplifier_says_what_is_wrong_with_its_call(tmp_path, call, says):
    with pytest.raises(sd.PlanError, match=says):
        _spares(tmp_path, f'    s.amp("U9", (0, 0), {call})\n', **_AMP)


@pytest.mark.parametrize("name, sign", [("\u2013IN", "-"), ("+IN", "+"), ("IN1-", "-"), ("INP", "+"), ("INN2", "-"), ("VIN+", "+"),
                                        ("2", ""), ("A", ""), ("~{IN}-", "-")])
def test_an_input_s_name_says_its_sign(name, sign):
    assert sd._amp_sign(name) == sign


def test_an_amplifier_s_inputs_cannot_be_swapped_by_mistake(tmp_path):
    nets = {"1": "HI", "2": "GND", "3": "SNS", "4": "ON", "5": "+3V3"}
    with pytest.raises(sd.PlanError, match="so it isn't the plus input"):
        _spares(tmp_path, '    s.amp("U9", (0, 0), plus="3", minus="1", out="4", top="5", bottom="2")\n',
                U9=("Amplifier_Operational:LMV321", "LMV321", nets))


def _logic_of(value, n=8):
    return {"U9": (f"Connector_Generic:Conn_01x{n:02d}", value, {k: v for k, v in _AMP8.items() if int(k) <= n})}


@pytest.mark.parametrize("flip", (False, True))
@pytest.mark.parametrize("kind, ins", [("buffer", "1"), ("not", "1"), ("and", "1 2"), ("nand", "1 2 5"), ("or", "1 2 5"),
                                       ("nor", "1 2"), ("xor", "1 2"), ("xnor", "1 2")])
def test_every_pin_of_a_gate_meets_its_outline(tmp_path, kind, ins, flip):
    rest = [n for n in "125" if n not in ins]
    rest = f"    s.ic('U9', (0, 20), left={' '.join(rest)!r})\n" if rest else ""
    plan = _spares(tmp_path, f"""    k = s.gate("U9", (0, 0), {kind!r}, {ins!r}, "3", top="6 8 7", bottom="4", flip={flip})
    for i, n in enumerate("687"):
        s.label(s.wire(k[n], k[n].up(6 - 2 * i)), {"left" if flip else "right"!r})
{rest}""", **_logic_of("LOGIC"))
    k = plan.sections["x"].parts[0]
    assert (k.start.x, k.start.y) == (0, 0) and (k.end.x < 0) == flip and k.end.y == (0 if len(ins) == 1 else 1)
    lines = [g[1] for g in k.shape.graphics if g[0] == "poly"]
    bubble = [g for g in k.shape.graphics if g[0] == "circle"]
    assert len(bubble) == (kind in ("not", "nand", "nor", "xnor"))

    def gap(x, y):                       # to the nearest drawn line, or to the bubble's edge
        near = [abs(sd.math.hypot(x - g[1][0], y - g[1][1]) - g[2]) for g in bubble]
        for pts in lines:
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                dx, dy = bx - ax, by - ay
                t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
                near.append(sd.math.hypot(x - ax - t * dx, y - ay - t * dy))
        return min(near)
    for p, x, y, a, n in k.shape.pins:
        r = sd.math.radians(a)
        assert n > 1.27 and gap(x + n * sd.math.cos(r), y + n * sd.math.sin(r)) < 0.02, p.num
        assert x / sd.U == round(x / sd.U) and y / sd.U == round(y / sd.U)
    assert not [m for m in plan.lint() if "U9" in m]


def test_an_enable_that_works_low_has_a_bubble(tmp_path):
    plan = _spares(tmp_path, """    k = s.gate("U9", (0, 0), "buffer", "2", "5", top="1 8", bottom="4", low="1")
    s.label(s.wire(k["1"], k["1"].up(3)), "right")
    s.ic("U9", (0, 20), left="3 6 7")
""", **_logic_of("74LVC1G125"))
    k = plan.sections["x"].parts[0]
    (ring,) = [g for g in k.shape.graphics if g[0] == "circle"]
    x, y, lead = next((x, y, n) for p, x, y, _a, n in k.shape.pins if p.num == "1")
    assert ring[1][0] == x and y - lead == pytest.approx(ring[1][1] + ring[2])
    assert k["1"].x == k["8"].x - 1 and not [m for m in plan.lint() if "U9" in m and "plain box" not in m]


def test_schmitt_inputs_have_their_mark(tmp_path):
    for i, (value, kind) in enumerate((("SN74LVC1G17DCKR", "buffer"), ("74LVC1G14", "not"))):
        plan = _spares(tmp_path / str(i), f"""    s.gate("U9", (0, 0), {kind!r}, "1", "3", bottom="2", schmitt=True)
""", **_logic_of(value, 3))
        assert len([g for g in plan.sections["x"].parts[0].shape.graphics if g[0] == "poly"]) == 3


@pytest.mark.parametrize("value, says", [
    ("SN74LVC1G34", ("buffer", False)), ("74LVC1G125", ("buffer", False)), ("SN74LVC1GU04", ("not", False)), ("74LVC08", ("and", False)),
    ("74AHCT125S14-13", ("buffer", False)), ("SN74LVC1G86DCKR", ("xor", False)), ("SN74LVC2G17DBVR", ("buffer", True)),
    ("SN74LVC00ADR quad 2-input NAND", ("nand", False)), ("SN74LVC14ADR", ("not", True)), ("74LVC1G32", ("or", False)),
    ("SN74LVC1G74", None), ("74HC595", None), ("SN74LVC1T45", None), ("LM358", None), ("SN74LVC1G3157", None), ("74HCT4053", None)])
def test_a_74_series_number_says_which_gate_it_is(value, says):
    assert sd.logic_of(value) == says


@pytest.mark.parametrize("value, call, says", [
    ("74LVC08", '"or", "1 2", "3"', "is a 74LVC08: that is kind='and'"),
    ("74LVC1G17", '"buffer", "1", "3"', "schmitt=True"),
    ("X", '"mux", "1 2", "3"', "use buffer, not, and"),
    ("X", '"and", "1", "3"', "two or three inputs"),
    ("X", '"not", "1 2", "3"', "one input"),
    ("X", '"and", "1 2", "3", low="5"', "isn't in top= or bottom="),
    ("X", '"and", "1 2", "3", top="5 6 7 8"', "room for three"),
    ("X", '"and", "1 2", "2"', "2 isn't a free pin of it, or is named twice"),
])
def test_a_gate_says_what_is_wrong_with_its_call(tmp_path, value, call, says):
    with pytest.raises(sd.PlanError, match=says):
        _spares(tmp_path, f'    s.gate("U9", (0, 0), {call})\n', **_logic_of(value))


def test_a_gate_s_output_cannot_be_named_as_an_input(tmp_path):
    nets = {"1": "ON", "2": "HI", "3": "GND", "4": "SNS", "5": "+3V3"}
    part = ("74xGxx:74LVC1G08", "74LVC1G08", nets)
    _spares(tmp_path / "a", '    s.gate("U9", (0, 0), "and", "1 2", "4", top="5", bottom="3")\n', U9=part)
    with pytest.raises(sd.PlanError, match="pin 4 is an output"):
        _spares(tmp_path / "b", '    s.gate("U9", (0, 0), "and", "1 4", "2", top="5", bottom="3")\n', U9=part)


def test_a_varistor_is_a_resistor_with_a_bent_line_through_it(tmp_path):
    two = {"1": "SIG", "2": "GND"}
    plan = _spares(tmp_path, """    s.put("RV1", (0, 0))
    s.put("RV2", (12, 0))
""", RV1=("Connector_Generic:Conn_01x02", "14D471K", two), RV2=("Connector_Generic:Conn_01x02", "TRIMMER 10k", two))
    mov, trimmer = plan.sections["x"].parts
    assert (mov.kind, trimmer.kind) == ("varistor", "r")                  # RV is a trimmer's letter too
    assert mov.start.net.name() == "SIG" and mov.end.y > mov.start.y      # ground at the foot, as for a resistor
    assert plan.lint() == []


_POT = {"RV9": ("Connector_Generic:Conn_01x03", "3296W 200k", {"1": "SIG", "2": "GND", "3": "HI"})}


@pytest.mark.parametrize("flip", (False, True))
def test_a_trimmer_is_a_resistor_with_its_wiper_beside_it(tmp_path, flip):
    plan = _spares(tmp_path, f"""    s.put("RV9", (0, 0), kind="pot", pins="2 1 3", pin="1", flip={flip})
""", **_POT)
    k = plan.sections["x"].parts[0]
    assert (k["1"].x, k["1"].y) == (0, 0) and k["1"].x == k["3"].x
    assert k["1"].y < k["2"].y < k["3"].y and (k["2"].x > k["1"].x) == flip
    assert k.shape.numbers and [g for g in k.shape.graphics if g[0] == "poly" and g[3] == "outline"], "the wiper has no arrow"
    assert not [m for m in plan.lint() if "RV9" in m]


def test_a_trimmer_needs_its_wiper_named(tmp_path):
    with pytest.raises(sd.PlanError, match="the wiper, the end drawn first"):
        _spares(tmp_path, '    s.put("RV9", (0, 0), kind="pot")\n', **_POT)


_PAIR = {"D9": ("Connector_Generic:Conn_01x03", "BAV70", {"1": "+3V3", "2": "HI", "3": "SNS"})}


@pytest.mark.parametrize("kind", ("d", "schottky", "zener"))
@pytest.mark.parametrize("common", ("cathode", "anode"))
@pytest.mark.parametrize("flip", (False, True))
def test_a_diode_pair_is_two_diodes_that_share_an_end(tmp_path, kind, common, flip):
    plan = _spares(tmp_path, f"""    s.pair("D9", (0, 0), ends="1 2", joined="3", common="{common}", kind="{kind}", flip={flip})
""", **_PAIR)
    k = plan.sections["x"].parts[0]
    assert (k["1"].x, k["1"].y) == (0, 0) and (k.start, k.end) == (k["1"], k["3"])
    assert k["1"].x == k["2"].x and k["1"].y < k["3"].y < k["2"].y and (k["3"].x < k["1"].x) == flip
    arrows = [g[1] for g in k.shape.graphics if g[0] == "poly" and len(g[1]) == 4 and g[1][0] == g[1][-1]]
    assert len(arrows) == 2
    for a in arrows:                                      # the tip is the corner that stands alone, on the cathode's side
        tip = next(q for q in a[:3] if sum(abs(q[0] - r[0]) < 0.01 for r in a[:3]) == 1)
        assert (tip[0] > 0) == (common == "cathode")
    assert {(2.54, 2.54), (2.54, -2.54), (-2.54, 2.54), (-2.54, -2.54)} <= _corners(k)      # every pin meets a line
    assert not [m for m in plan.lint() if "D9" in m]


@pytest.mark.parametrize("call, says", [
    ('ends="1", joined="3"', "each diode's own pin, then the one pin they share"),
    ('ends="1 2", joined="3 4"', "each diode's own pin, then the one pin they share"),
    ('ends="1 2", joined="2"', "2 isn't a free pin of it, or is named twice"),
    ('ends="1 2", joined="3", common="gate"', "use cathode or anode"),
    ('ends="1 2", joined="3", kind="led"', "use d, schottky, zener, tvs"),
])
def test_a_diode_pair_says_what_is_wrong_with_its_pins(tmp_path, call, says):
    with pytest.raises(sd.PlanError, match=says):
        _spares(tmp_path, f'    s.pair("D9", (0, 0), {call})\n', **_PAIR)


def test_a_diode_pair_goes_by_the_names_of_its_pins(tmp_path):
    path = _named(tmp_path, "D9", "BAV70", ["A1", "A2", "K"], _PAIR["D9"][2])
    body = "def draw(p):\n    s = p.section('x', '1  Pair')\n    s.pair('D9', (0, 0), ends='1 2', joined='3'%s)\n"
    assert sd.load(path, _plan(tmp_path, body % "")).sections["x"].parts[0].kind == "pair"
    with pytest.raises(sd.PlanError, match="pin 1 is called A1, so it isn't the cathode"):
        sd.load(path, _plan(tmp_path, body % ", common='anode'"))


@pytest.mark.parametrize("flip", (False, True))
def test_a_surge_pair_is_two_two_way_diodes_whatever_its_pins_are_called(tmp_path, flip):
    path = _named(tmp_path, "D9", "PESD5V0S2BT", ["K1", "K2", "K"], _PAIR["D9"][2])
    k = sd.load(path, _plan(tmp_path, f"""def draw(p):
    s = p.section('x', '1  Pair')
    s.pair('D9', (0, 0), ends='1 2', joined='3', kind='tvs', flip={flip})
""")).sections["x"].parts[0]
    assert (k["1"].x, k["1"].y) == (0, 0) and k["1"].y < k["3"].y < k["2"].y and (k["3"].x < k["1"].x) == flip
    ties = [g[1] for g in k.shape.graphics if g[0] == "poly" and len(g[1]) == 5]
    assert sorted(max(y for _, y in t) + min(y for _, y in t) for t in ties) == [-5.08, 5.08]      # one on each pin's row
    for t in ties:
        assert {(-x, y) for x, y in t} == set(t)                                                   # the same both ways round
    for y in (2.54, -2.54):                               # each pin meets its diode's end bar, half way up
        assert {(-2.54, y - 1.27), (-2.54, y + 1.27)} <= _corners(k)
    assert {(2.54, 2.54), (2.54, -2.54)} <= _corners(k)   # the bar the two share, which pin 3 meets


_BRIDGE = {"BR9": ("Connector_Generic:Conn_01x04", "DF10S", {"1": "+3V3", "2": "GND", "3": "HI", "4": "LOW"})}


@pytest.mark.parametrize("flip", (False, True))
def test_a_bridge_is_four_diodes_that_point_at_the_plus_rail(tmp_path, flip):
    plan = _spares(tmp_path, f"""    b = s.bridge("BR9", (0, 0), ac="3 4", dc="1 2", flip={flip})
    s.label(b["3"], "{'right' if flip else 'left'}")
    s.label(b["4"], "{'right' if flip else 'left'}")
""", **_BRIDGE)
    b = plan.sections["x"].parts[0]
    assert (b["3"].x, b["3"].y) == (0, 0) and (b.start, b.end) == (b["1"], b["2"])
    assert b["1"].y < b["3"].y < b["4"].y < b["2"].y and (b["1"].x < b["3"].x) == flip
    arrows = [g[1] for g in b.shape.graphics if g[0] == "poly" and len(g[1]) == 4 and g[1][0] == g[1][-1]]
    tips = [next(q for q in a[:3] if sum(abs(q[1] - r[1]) < 0.01 for r in a[:3]) == 1) for a in arrows]
    assert len(tips) == 4 and all(t[1] == max(q[1] for q in a) for t, a in zip(tips, arrows))      # library y runs up
    assert {(-5.08, 2.54), (-5.08, -2.54), (5.08, 7.62), (5.08, -7.62)} <= _corners(b)             # every pin meets a line
    dots = {g[1] for g in b.shape.graphics if g[0] == "circle"}
    assert (-2.54, 2.54) in dots and (2.54, -2.54) in dots and (-2.54, -2.54) not in dots          # the lower AC pin only passes the left leg
    assert not [m for m in plan.lint() if "BR9" in m]


@pytest.mark.parametrize("call, says", [
    ('ac="3", dc="1 2"', "give the two AC pins, then the plus and the minus"),
    ('ac="3 4", dc="1"', "give the two AC pins, then the plus and the minus"),
    ('ac="3 4", dc="1 4"', "4 isn't a free pin of it, or is named twice"),
])
def test_a_bridge_says_what_is_wrong_with_its_pins(tmp_path, call, says):
    with pytest.raises(sd.PlanError, match=says):
        _spares(tmp_path, f'    s.bridge("BR9", (0, 0), {call})\n', **_BRIDGE)


def test_a_bridge_goes_by_the_names_of_its_pins(tmp_path):
    path = _named(tmp_path, "BR9", "DF10S", ["+", "-", "AC", "AC"], _BRIDGE["BR9"][2])
    body = "def draw(p):\n    s = p.section('x', '1  Bridge')\n    s.%s\n"
    with pytest.raises(sd.PlanError, match="pin 2 is called -, so it isn't the plus"):
        sd.load(path, _plan(tmp_path, body % "bridge('BR9', (0, 0), ac='3 4', dc='2 1')"))
    boxed = sd.load(path, _plan(tmp_path, body % "ic('BR9', (0, 0), left='3 4', right='1 2')"))
    assert any("BR9 is a plain box: draw it with bridge()" in m for m in boxed.lint())


def test_a_light_sensor_is_a_transistor_without_a_base(tmp_path):
    nets = {"1": "+3V3", "2": "SNS"}
    path = _named(tmp_path, "Q9", "ALS-PT19", ["C", "E"], nets)
    body = "def draw(p):\n    s = p.section('x', '1  Light')\n    s.%s\n"
    k = sd.load(path, _plan(tmp_path, body % "put('Q9', (0, 0))")).sections["x"].parts[0]
    assert k.kind == "photo" and k.start is k["1"] and k["1"].y < k["2"].y
    assert {(0, 2.54), (0, -2.54)} <= _corners(k)
    boxed = sd.load(path, _plan(tmp_path, body % "ic('Q9', (0, 0), top='1', bottom='2')"))
    assert any("Q9 is a plain box: draw it with put()" in m for m in boxed.lint())
    bare = {"Q9": ("Device:R", "ALS", nets)}
    with pytest.raises(sd.PlanError, match="can't tell its collector from its emitter"):
        _spares(tmp_path, '    s.put("Q9", (0, 0), kind="photo")\n', **bare)
    k = _spares(tmp_path, '    s.put("Q9", (0, 0), kind="photo", anode="2")\n', **bare).sections["x"].parts[0]
    assert k.start is k["2"]


def test_a_thermistor_has_a_symbol_of_its_own(tmp_path):
    k = _spares(tmp_path, '    s.put("TH9", (0, 0), "right")\n',
                TH9=("Device:R", "5D-11", {"1": "HI", "2": "SNS"})).sections["x"].parts[0]
    assert k.kind == "ntc" and k.start is k["1"]


_COILS = {"T9": ("Connector_Generic:Conn_01x08", "750314727", {"1": "+3V3", "3": "DRV", "4": "GND", "5": "HI", "6": "SNS", "7": "LOW"})}


_NETS = ("+3V3", "DRV", "GND", "HI", "SNS", "LOW")


def _wound(n):
    return {"T9": (f"Connector_Generic:Conn_01x{n:02d}", "10mH", {str(i + 1): net for i, net in enumerate(_NETS[:n])})}


def _dots(k):
    return sorted((g[1][0], g[1][1]) for g in k.shape.graphics if g[0] == "circle")


@pytest.mark.parametrize("flip", (False, True))
def test_a_transformer_is_its_windings_on_both_sides_of_a_core(tmp_path, flip):
    plan = _spares(tmp_path, f"""    s.coils("T9", (0, 0), left="1 2 3 / 5 4", right="6 7", dots="3 5 6", free="/ 8", flip={flip})
""", **_COILS)
    k = plan.sections["x"].parts[0]
    assert (k["1"].x, k["1"].y) == (0, 0) and (k.start, k.end) == (k["1"], k["3"])
    assert [k[n].y for n in "12354"] == [0, 2, 4, 5, 7] and len({k[n].x for n in "12354"}) == 1
    assert k["6"].x == k["7"].x == k["8"].x and (k["6"].x < k["1"].x) == flip
    assert k["7"].y - k["6"].y == 2 and k["8"].y > k["4"].y
    assert sum(g[0] == "arc" for g in k.shape.graphics) == 4 * 4          # 1-2, 2-3, 5-4, 6-7
    low, top = sorted(y for x, y in _dots(k) if x < 0)                    # 3 is the foot of its winding, 5 the top of the next
    assert -4 * sd.U < top < -3 * sd.U and -6 * sd.U < low < -5 * sd.U and len(_dots(k)) == 3
    core = [g[1] for g in k.shape.graphics if g[0] == "poly" and len(g[1]) == 2 and g[1][0][0] == g[1][1][0]]
    assert len(core) == 2
    assert not [m for m in plan.lint() if "T9" in m]


def test_a_transformer_has_no_dots_and_no_case_unless_asked(tmp_path):
    plan = _spares(tmp_path, """    s.coils("T9", (0, 0), left="1 2", right="3 4", core=False)
""", **_wound(4))
    k = plan.sections["x"].parts[0]
    assert _dots(k) == [] and k["1"].y == k["3"].y and k["2"].y == k["4"].y
    assert not [g for g in k.shape.graphics if g[0] == "poly" and (len(g[1]) > 2 or g[1][0][0] == g[1][1][0])]


def test_a_choke_is_two_windings_that_lie_along_their_lines(tmp_path):
    plan = _spares(tmp_path, """    s.coils("T9", (0, 0), across="1 2 / 4 3", dots="1 4", pitch=3)
""", **_wound(4))
    k = plan.sections["x"].parts[0]
    assert (k["1"].x, k["1"].y) == (0, 0) and k["2"].y == 0 and k["4"].y == k["3"].y == 3
    assert k["1"].x == k["4"].x < k["2"].x == k["3"].x
    (x0, low), (x1, top) = _dots(k)
    assert x0 == x1 < 0 and top > 0 and low < -3 * sd.U                    # outside the coils, at the ends that match
    assert not [m for m in plan.lint() if "T9" in m]


def test_a_third_winding_gets_a_core_of_its_own(tmp_path):
    plan = _spares(tmp_path, """    s.coils("T9", (0, 0), across="1 2 / 3 4 / 5 6")
""", **_wound(6))
    k = plan.sections["x"].parts[0]
    assert [k[n].y for n in "135"] == [0, 2, 4]
    flat = [g for g in k.shape.graphics if g[0] == "poly" and len(g[1]) == 2 and g[1][0][1] == g[1][1][1]]
    assert len(flat) == 4


@pytest.mark.parametrize("call, says", [
    ("", "takes left= and right=, or across="),
    ('left="1 3", across="5 4"', "takes left= and right=, or across="),
    ('left="1 / 5 4"', "'1' isn't a winding: it needs its two ends, and any tap between them"),
    ('across="1 2 3"', "isn't a winding: it needs its two ends$"),
    ('across="1 3 / 5 4", free="8"', "free= is the open pins on the left / on the right"),
    ('left="1 3", dots="4"', "dots= names 4, which is on no winding"),
    ('left="1 3", right="5 1"', "1 isn't a free pin of it, or is named twice"),
])
def test_a_transformer_says_what_is_wrong_with_its_pins(tmp_path, call, says):
    with pytest.raises(sd.PlanError, match=says):
        _spares(tmp_path, f'    s.coils("T9", (0, 0), {call})\n', **_COILS)


def test_a_transformer_pin_that_joins_something_is_not_free(tmp_path):
    with pytest.raises(sd.PlanError, match="free= names 4, which joins something"):
        _spares(tmp_path, """    s.coils("T9", (0, 0), left="1 3", free="4")
    s.put("R9", (12, 0))
""", R9=("Device:R", "1k", {"1": "SIG", "2": "GND"}), **_COILS)


def test_a_slanted_wire_is_an_error(tmp_path):
    slant = PLAN.replace('    s.power(a.start)\n', '    s.power(a.start)\n    s.segs.append(((0, 20), (6, 23)))\n')
    sec = _load(tmp_path, slant).sections["reg"]
    with pytest.raises(sd.PlanError, match=r"reg: a wire runs slanted from \(0, 10\) to \(3, 11\.5\)"):
        sd._runs(sec)


def _named(tmp_path, ref, value, names, nets):
    """A sheet with one part whose pins 1, 2, 3... carry these names."""
    s = schlib.Sheet("named")
    s.add_component(f"Connector_Generic:Conn_01x{len(names):02d}", ref, value, (101.6, 76.2))
    s.wire_pins(ref, nets)
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    path = s.save(tmp_path, readable=False)
    text = path.read_text(encoding="utf-8")
    for n, name in enumerate(names, 1):
        assert f'(name "Pin_{n}"' in text
        text = text.replace(f'(name "Pin_{n}"', f'(name "{name}"')
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("names, nets, spots", [
    ("DSGG", {"1": "SW", "2": "GND", "3": "GATE", "4": "NC"}, {"4": -2}),                   # GS66516T: one gate pin is enough
    ("DSGGN", {"1": "SW", "2": "GND", "3": "GATE"}, {"4": -2, "5": 2}),
    ("DSGGSSS", {"1": "SW", "2": "GND", "3": "GATE", "5": "RET", "6": "GND", "7": "GND"}, {"4": -2, "5": 2}),
])
def test_a_transistor_pin_joined_to_nothing_gets_a_stub(tmp_path, names, nets, spots):
    path = _named(tmp_path, "Q1", "GAN", names, nets)
    s = sd.load(path, _plan(tmp_path, """
def draw(p):
    s = p.section("x", "1  Switch")
    s.put("Q1", (0, 0), pin="3")
""")).sections["x"]
    q = s.parts[0]
    assert {n: round((q[n].y - q["3"].y) * 2) for n in spots} == spots
    assert all(q[n].x == q["3"].x for n in spots)
    assert sorted(s.ncs) == sorted(sd.cell(q[n]) for n in spots if q[n].net is None)


def test_a_third_open_pin_still_needs_a_box(tmp_path):
    path = _named(tmp_path, "Q1", "GAN", "DSGNNN", {"1": "SW", "2": "GND", "3": "GATE"})
    with pytest.raises(sd.PlanError, match="Q1 pin 6 has no place on a nmos"):
        sd.load(path, _plan(tmp_path, 'def draw(p):\n    p.section("x", "1  X").put("Q1", (0, 0), pin="3")\n'))


def _dual(tmp_path):
    """A sheet that has a dual op-amp's units already, with stamps this tool didn't make."""
    s = schlib.Sheet("dual")
    s.add_component("Amplifier_Operational:LM358", "U1", "LM358", (101.6, 76.2))
    s.wire_pins("U1", {"1": "OUT1", "2": "OUT1", "3": "IN1", "5": "IN2", "6": "OUT2", "7": "OUT2", "4": "GND", "8": "+5V"})
    s.power_flag("GND", (25.4, 127.0), sym="power:GND")
    s.power_flag("+5V", (50.8, 127.0), sym="power:+5V")
    return s.save(tmp_path, readable=False)


HALVES = '''
def draw(p):
    s = p.section("x", "1  Two halves")
    s.ic("U1", (0, 0), left="ONE")
    s.ic("U1", (12, 0), left="TWO")
    s.ic("U1", (24, 0), left="8 4")
'''


def _copied(tmp_path):
    """A drawn sheet copied to a new name, so the stamps of its split units no longer match."""
    path = _named(tmp_path, "U1", "DUAL", "ABCDEFGH", {str(n): f"N{n}" for n in range(1, 9)})
    rep, _code = sd.run(path, _plan(tmp_path, HALVES.replace("ONE", "1 2 3").replace("TWO", "5 6 7")), None, False)
    assert rep["written"], json.dumps(rep, indent=1)
    copy = path.with_name("copied.kicad_sch")
    copy.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    assert sorted(s.unit for s in sd.Page(copy).syms if s.ref == "U1") == [1, 2, 3]
    return copy


@pytest.mark.parametrize("one, two", [("1 2 3", "5 6 7"), ("5 6 7", "1 2 3")])
def test_live_pins_are_found_in_the_unit_that_has_them(tmp_path, one, two):
    path = _copied(tmp_path)
    plan = sd.load(path, _plan(tmp_path, HALVES.replace("ONE", one).replace("TWO", two)))
    assert {pl.unit: sorted(p.num for p, _a in pl.pins) for pl in plan.sections["x"].parts} == \
        {1: ["1", "2", "3"], 2: ["5", "6", "7"], 3: ["4", "8"]}
    with pytest.raises(sd.PlanError, match="no free pin '5' in unit 1: it is in unit 2"):
        sd.load(path, _plan(tmp_path, HALVES.replace("ONE", "1 5").replace("TWO", "5 6 7")))


def test_live_a_refused_drawing_says_why_and_keeps_its_pictures(tmp_path, monkeypatch, capsys):
    top = _board(tmp_path)
    before = top.read_text(encoding="utf-8")
    monkeypatch.setattr(sd, "_same_parts", lambda a, b: ["TAP: R1.2 -> R1.1"])
    out = tmp_path / "rep.json"
    assert sd.main(["--sch", str(top), "--plan", str(_plan(tmp_path)), "--png", "--out", str(out)]) == 1
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["written"] is None and rep["refused"] == ["the drawing changes the netlist: TAP: R1.2 -> R1.1"]
    assert "not written: the drawing changes the netlist: TAP" in capsys.readouterr().err
    assert top.read_text(encoding="utf-8") == before
    assert rep["pictures"] and all(Path(p).exists() for p in rep["pictures"])
    assert not list(tmp_path.glob(".draw*"))
    for d in {Path(p).parent for p in rep["pictures"]}:
        sd.shutil.rmtree(d)


@pytest.mark.parametrize("add, says", [
    ("s.segs.append((sd.cell(u['1'].left(1)), sd.cell(u['1'].right(0.5))))", "a wire runs over U1's pin 1"),
    ("s.segs.append((sd.cell(u['1'].right(0.5).up(1)), sd.cell(u['1'].right(0.5).down(1))))", "a wire runs over U1's pin 1"),
    ("s.labels.append(dict(s.labels[0], c=(-60, -60), name='LOST'))", "the name LOST is on no wire and no pin"),
    ("s._text(x0, y1 + 0.1, 'hello')", "touches"),
    ("s.segs.append((far, (far[0], far[1] + 6)))", "a wire runs through the GND symbol"),
])
def test_lint_names_a_wire_or_a_name_out_of_place(tmp_path, add, says):
    plan = _load(tmp_path, PLAN.replace('s.ic("J1", (0, 0), right="1 2 3")', 's.ic("J1", (0, 0), left="1", right="2 3")')
                 .replace('left="VI", right="VO"', 'left="VI -", right="VO -"'))
    assert plan.lint() == []
    sec = plan.sections["reg"]
    if "touches" in says or "LOST" in add:
        sec = plan.sections["div"]
    u = next(pl for pl in plan.sections["div"].parts if pl.sym.ref == "J1")
    if "over" in says:
        sec, u = plan.sections["reg"], next(pl for pl in plan.sections["reg"].parts if pl.sym.ref == "U1")
        says = says.replace("pin 1", f"pin {u.pins[0][0].num}")
    env = {"s": sec, "sd": sd, "u": u if u.sym.ref == "J1" else {"1": u.pins[0][1]}}
    if "x0" in add:
        env["x0"], _y0, _x1, env["y1"] = next(b for k, _w, b in sec.boxes() if k == "name")
    if "far" in add:
        env["far"] = next(pw["c"] for pw in sec.powers if pw["net"].low)
    eval(add, env)  # noqa: S307
    assert [m for m in plan.lint() if says in m], plan.lint()


def test_a_tall_supply_symbol_keeps_its_name_clear(tmp_path):
    plan = _load(tmp_path)
    pw = next(pw for pw in plan.sections["reg"].powers if pw["net"].name() == "+3V3")
    assert sd._power_reach(pw["proto"]) == (3.75, 3.1)
    pin = pw["proto"].pins[0]
    x0, _y0, x1, _y1 = pw["proto"].geo["graphics"][0].bounds
    tall = type("G", (), {"bounds": (x0, pin.ly, x1, pin.ly + 4.0)})()
    box = sd.power_box(pw)
    pw["proto"].geo["graphics"].append(tall)
    assert sd._power_reach(pw["proto"]) == pytest.approx((5.21, 4.56))
    assert sd.power_box(pw)[1] == pytest.approx(box[1] - 1.46)


@pytest.mark.parametrize("up, near", [(3.81, True), (5.08, False)])
def test_lint_names_a_wire_along_the_edge_of_a_part_name(tmp_path, up, near):
    """A name can miss a wire by a hair and still print joined to it: LED D211 on a real board did."""
    plan = _load(tmp_path)
    assert plan.lint() == []
    sec = plan.sections["div"]
    x0, y0, x1, _y1 = next(pl for pl in sec.parts if pl.sym.ref == "J1").box(pins=False)
    sec.segs.append(((round(x0 / sd.C), round((y0 - up) / sd.C)), (round(x1 / sd.C) + 4, round((y0 - up) / sd.C))))
    says = "div: J1 reference 'J1' touches a wire: leave a gap"
    assert (says in plan.lint()) is near, plan.lint()


# two sheets under a cover: a part on one drives a line the other listens to. Both labels say
# "input", as the scripts that made our boards wrote every one
COVER = """
def draw(p):
    s = p.section("map", "1  Sheets")
    s.sheet("drive", (0, 0), left="OUT")
    s.sheet("listen", (0, 8), left="OUT")
"""
DRIVE = """
def draw(p):
    s = p.section("a", "1  Driver")
    u = s.ic("U1", (8, 0), left="2 1", right="4", top="5", bottom="3")
    s.label(u["4"], "right")
MORE"""


def _family(tmp_path: Path, more: str = "") -> tuple[Path, Path]:
    kids = []
    for name, ref in (("drive", "U1"), ("listen", "U2")):
        s = schlib.Sheet(name)
        s.add_component("74xGxx:74LVC1G04", ref, "ONE-WAY", (101.6, 76.2))
        out = ref == "U1"
        s.wire_pins(ref, {"2" if out else "4": "FAR" if out else "GND", "3": "GND", "5": "+3V3"} if out else {"3": "GND", "5": "+3V3"})
        s.hier_pin("OUT", ref=ref, pad="4" if out else "2", shape="input")
        kids.append(s)
    root = schlib.Sheet("cover")
    root.power_flag("GND", (25.4, 177.8), sym="power:GND")
    root.power_flag("+3V3", (50.8, 177.8), sym="power:+3V3")
    p = schlib.Project(root)
    for i, k in enumerate(kids):
        p.add_sheet(k, at=(101.6, 50.8 + 50.8 * i), size=(25.4, 12.7), nets=["OUT"])
    p.save(tmp_path, readable=False)
    plans = tmp_path / "drawing"
    plans.mkdir()
    (plans / "cover.py").write_text(COVER, encoding="utf-8")
    (plans / "drive.py").write_text(DRIVE.replace("MORE", more), encoding="utf-8")
    (plans / "listen.py").write_text(DRIVE.replace("MORE", "").replace("U1", "U2").replace('u["4"], "right"', 'u["2"], "left"'), encoding="utf-8")
    return tmp_path / "cover.kicad_sch", plans


def _drawn(top: Path, plans: Path) -> dict[str, str]:
    files = sl.sheet_files(top)
    sheets = {p: sd.Page(p) for p in files}
    sd.link_pages(top, sheets)
    lib = sd.Drawn()
    texts = {p: sd.emit(sd.load(p, plans / f"{p.stem}.py", sheet=sheets[p]), lib) for p in files}
    sd.number_pages(texts, top)
    return {p.stem: t for p, t in texts.items()}


def test_a_name_that_leaves_the_page_says_which_page_and_which_way(tmp_path):
    out = _drawn(*_family(tmp_path))
    assert '(hierarchical_label "OUT" (shape output)' in out["drive"] and '(text "p 3"' in out["drive"]
    assert '(hierarchical_label "OUT" (shape input)' in out["listen"] and '(text "p 2"' in out["listen"]
    assert '(pin "OUT" output' in out["cover"] and '(pin "OUT" input' in out["cover"]
    assert "@page" not in "".join(out.values())


def test_an_input_nobody_sends_to_gets_no_arrow():
    """A controller whose pins are all drawn passive once got an input arrow on its own clock."""
    ends = {"mcu": {"types": {"passive"}, "shapes": {"input"}}, "power": {"types": {"input", "passive"}, "shapes": {"passive"}}}
    assert sd._way("mcu", ends) == "passive"
    ends["power"]["shapes"] = {"output"}
    assert sd._way("mcu", ends) == "input" and sd._way("power", ends) == "output"


def test_a_connectors_own_pin_types_count_last():
    """A PCIe edge connector's PETp0 is an "input" (into the card), yet its page sends the signal on."""
    slot = {"types": set(), "plugs": {"input"}, "shapes": {"output"}}
    fpga = {"types": {"passive"}, "plugs": set(), "shapes": {"input"}}
    ends = {"slot": slot, "fpga": fpga}
    assert sd._way("slot", ends) == "output" and sd._way("fpga", ends) == "input"
    slot["shapes"] = fpga["shapes"] = {"passive"}                       # nobody said: then the connector's type does
    assert sd._way("slot", ends) == "input" and sd._way("fpga", ends) == "output"
    fpga["types"] = {"input"}                                           # the chip's pins say
    assert sd._way("slot", ends) == "output" and sd._way("fpga", ends) == "input"


def test_page_numbers_move_or_stay_off_when_something_is_in_the_way(tmp_path):
    word = "    s.text((MORE, u['4'].y - 0.3), 'in the way')\n"
    top, plans = _family(tmp_path, word.replace("MORE", "u['4'].x + 4"))
    files = sl.sheet_files(top)
    sheets = {p: sd.Page(p) for p in files}
    sd.link_pages(top, sheets)
    drive = next(p for p in files if p.stem == "drive")
    plan = sd.load(drive, plans / "drive.py", sheet=sheets[drive])
    assert [lb["pages"] for lb in plan.sections["a"].labels if lb["name"] == "OUT"] == ["under"]
    assert plan.lint() == []


def test_page_numbers_see_a_wire_in_the_way(tmp_path):
    top, plans = _family(tmp_path)
    files = sl.sheet_files(top)
    sheets = {p: sd.Page(p) for p in files}
    sd.link_pages(top, sheets)
    drive = next(p for p in files if p.stem == "drive")
    s = sd.load(drive, plans / "drive.py", sheet=sheets[drive]).sections["a"]
    lb = next(lb for lb in s.labels if lb["name"] == "OUT")
    x0, y0, x1, y1 = (v / sd.C for v in sd._pages_box(lb))
    assert lb["pages"] == "beside"
    for a, b in ((((x0 + x1) / 2, y0 - 1), ((x0 + x1) / 2, (y0 + y1) / 2)), ((x0 - 0.1, (y0 + y1) / 2), (x1 + 1, (y0 + y1) / 2))):
        s.segs.append((a, b))                    # upright, then level: neither has any width
        s._seat_pages()
        assert lb["pages"] != "beside"
        s.segs.pop()


def test_page_numbers_never_make_the_page_bigger(tmp_path, monkeypatch):
    top, plans = _family(tmp_path)
    files = sl.sheet_files(top)
    sheets = {p: sd.Page(p) for p in files}
    sd.link_pages(top, sheets)
    drive = next(p for p in files if p.stem == "drive")
    size = {"free": "A2", "snug": "A3", "off": "A3"}
    arrange = sd.Plan.arrange

    def grown(plan):
        arrange(plan)
        plan.paper = size[plan.ports]
    monkeypatch.setattr(sd.Plan, "arrange", grown)
    plan = sd.load(drive, plans / "drive.py", sheet=sheets[drive])
    assert (plan.ports, plan.paper) == ("snug", "A3")
    size["snug"] = "A2"
    plan = sd.load(drive, plans / "drive.py", sheet=sheets[drive])
    assert (plan.ports, plan.paper) == ("off", "A3")
    assert not any(lb.get("pages") for s in plan.all_sections() for lb in s.labels)


@pytest.mark.parametrize("here, there, shapes, want", [
    ({"output"}, {"input"}, ("input", "input"), "output"),
    ({"input"}, {"tri_state", "passive"}, ("input", "input"), "input"),
    ({"passive"}, {"input"}, ("input", "input"), "output"),            # a series resistor or a connector feeds it
    ({"bidirectional"}, {"input", "power_in"}, ("input", "input"), "output"),
    ({"bidirectional"}, {"output"}, ("input", "input"), "input"),
    ({"bidirectional"}, {"bidirectional", "passive"}, ("input", "input"), "bidirectional"),
    ({"passive"}, {"passive"}, ("input", "input"), "passive"),         # nothing says, so no arrow
    ({"passive"}, {"passive"}, ("output", "input"), "output"),         # somebody gave it one
    ({"output"}, {"output"}, ("input", "input"), "passive"),
    ({"input"}, {"input"}, ("input", "input"), "passive"),
])
def test_which_way_a_label_points(here, there, shapes, want):
    ends = {k: {"types": t, "shapes": {s}} for k, t, s in zip("ab", (here, there), shapes)}
    assert sd._way("a", ends) == want


def test_live_a_sheet_family_with_page_numbers_passes_the_rule_check(tmp_path):
    top, plans = _family(tmp_path)
    before = sl.netlist(top)
    for _ in range(2):                           # drawing it again changes nothing
        rep, code = sd.run(top, plans, None, False)
        assert (code, rep["netlist_changes"], rep["erc_new_warnings"], rep["lint"], rep["no_room_for_pages"]) == (0, [], {}, [], []), rep
    assert sd._same_parts(before, sl.netlist(top)) == []


@pytest.mark.parametrize("value, names, want", [
    ("OPA333", "OUT V- IN+ IN- V+", "amp"),
    ("LM393", "1OUT 1IN- 1IN+ GND 2IN+ 2IN- 2OUT VCC", "amp"),
    ("OPA2810", "OUTA INA- INA+ VS- INB+ INB- OUTB VS+", "amp"),
    ("MCP6001", "VOUT VSS VIN+ VIN- VDD", "amp"),
    ("TLV3501", "NC -IN +IN V- SHDN OUT V+", "amp"),
    ("THS4551", "IN- VOCM VS+ OUT+ OUT- VS- ~{PD} IN+", "amp"),
    ("LM2901", "VCC GND", ""),                                   # only its supplies
    ("INA180A1", "OUT GND IN+ IN- VS", ""),                      # a current-sense amplifier
    ("INA826", "-IN RG RG +IN -VS REF VOUT +VS", ""),
    ("LMG1020", "VDD OUTH OUTL GND IN- IN+", ""),                # a gate driver
    ("UCC27517", "VDD GND IN+ IN- OUT", ""),
    ("ADS8326", "VREF +IN -IN GND CS DOUT DCLOCK VDD", ""),      # a converter
    ("NXJ1S0505MC", "-VIN +VIN -VOUT +VOUT", ""),                # a power module
    ("TLV75533", "IN GND EN NC OUT", ""),
    ("SN74LVC1G08DCKR", "A B GND Y VCC", "gate"),
    ("NC7SZ125", "~{OE} A GND Y VCC", "gate"),
    ("NL17SZ17", "NC A GND Y VCC", "gate"),
    ("SN74AHC14", "VCC GND", ""),
    ("SN74LVC244A", "1OE 1A1 2Y4 1A2 2Y3 1A3 2Y2 1A4 2Y1 GND 2A1 1Y4 2A2 1Y3 2A3 1Y2 2A4 1Y1 2OE VCC", ""),
    ("TLV9062", "INA- INA+ OUTA VCC VEE/GND", "amp"),
    ("TPL7407L", "IN1 IN2 OUT1 OUT2 GND COM", ""),               # a relay driver, not a 74-series part
    ("SN74LVC1G3157", "B2 GND B1 A VCC S", ""),                  # a switch
])
def test_a_box_that_should_be_a_triangle_or_a_gate_is_known(value, names, want):
    assert sd.boxed_shape(value, names.split()) == want


@pytest.mark.parametrize("value, names, call, want", [
    ("OPA333", ["OUT", "V-", "IN+", "IN-", "V+"], "amp('U9', (4, 4), plus='3', minus='4', out='1', top='5', bottom='2')",
     "U9 is a plain box: draw it with amp()"),
    ("SN74LVC1G08", ["A", "B", "GND", "Y", "VCC"], "gate('U9', (4, 4), 'and', '1 2', '4', top='5', bottom='3')",
     "U9 is a plain box: draw it with gate()"),
])
def test_lint_names_an_amplifier_or_a_gate_drawn_as_a_box(tmp_path, value, names, call, want):
    path = _named(tmp_path, "U9", value, names, {"1": "P1", "2": "P2", "3": "P3", "4": "P4", "5": "P5"})
    head = "def draw(p):\n    s = p.section('x', '1  Part')\n    s."
    box = sd.load(path, _plan(tmp_path, head + "ic('U9', (4, 4), left='1 2 3', right='4 5')\n"))
    assert any(want in m for m in box.lint())
    right = sd.load(path, _plan(tmp_path, head + call + "\n"))
    assert not any("plain box" in m for m in right.lint())


def test_a_box_with_a_gates_supplies_and_a_spare_pin_is_right(tmp_path):
    path = _named(tmp_path, "U9", "SN74LVC1G17", ["X", "A", "GND", "Y", "VCC"], {"1": "NC", "2": "P2", "3": "GND", "4": "P4", "5": "P5"})
    plan = sd.load(path, _plan(tmp_path, """def draw(p):
    s = p.section('x', '1  Part')
    s.gate('U9', (4, 4), 'buffer', '2', '4', schmitt=True)
    s.ic('U9', (4, 14), left='1', top='5', bottom='3')
"""))
    assert not any("plain box" in m for m in plan.lint())


def test_blocks_give_the_page_numbers_and_the_key(tmp_path):
    top, plans = _family(tmp_path)
    plan = plans / "cover.py"
    plan.write_text(plan.read_text(encoding="utf-8") + '''
    s = p.section("how", "How it works")
    s.blocks(["v a b"], ["a > b: out", "v => a"], a=("U1", "sends", "drive"), b=("U2", "listens", "listen"), v="+3V3")
''', encoding="utf-8")
    out = _drawn(top, plans)["cover"]
    assert "sends\\npage 2" in out and "listens\\npage 3" in out
    assert '"signal"' in out and '"supply"' in out
    plan.write_text(plan.read_text(encoding="utf-8").replace("a > b: out", "a > z"), encoding="utf-8")
    with pytest.raises(sd.PlanError, match="names 'z'"):
        _drawn(top, plans)

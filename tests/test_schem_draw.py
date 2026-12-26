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

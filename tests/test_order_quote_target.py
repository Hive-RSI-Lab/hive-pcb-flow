"""order_quote --target: a warning when a board costs more than its brief allows."""
import json

import pytest
from test_order_quote_both_sides import board, lines, order_quote, parts


def quote(pcb, target, pj=None, qtys=(5,), **kw):
    kw.setdefault("assembly", True)
    return order_quote.run(pcb, list(qtys), ["HASL", "ENIG"], ["green"],
                           parts_json=pj, target=target, **kw)


def one_side(tmp_path):
    return board(tmp_path, back=(), front=("C1", "C2", "U1"))


def test_a_board_over_its_target_warns_and_still_passes(tmp_path):
    rep = quote(one_side(tmp_path), 1.0, parts(tmp_path))
    row = rep["matrix"][0]
    (f,) = rep["findings"]
    assert (f["kind"], f["severity"], rep["status"]) == ("cost_over_target", "warning", "pass")
    assert f["unit_cost"] == row["unit_cost"] and f["boards"] == 5
    assert sum(f["per_board"].values()) == pytest.approx(row["unit_cost"], abs=0.02)
    assert set(f["per_board"]) == {"pcb", "assembly", "parts"}


def test_under_or_at_the_target_is_quiet(tmp_path):
    pcb, pj = one_side(tmp_path), parts(tmp_path)
    total = quote(pcb, 1000, pj)["matrix"][0]["total"]
    rep = quote(pcb, total / 5, pj)
    assert rep["findings"] == []
    (line,) = rep["cost_target"]["by_quantity"]
    assert line["over"] is False and "leaves_out" not in line
    assert set(line["per_board"]) == {"pcb", "assembly", "parts"}


def test_the_parts_decide_it_on_a_one_sided_board(tmp_path):
    pcb = one_side(tmp_path)
    bare = quote(pcb, 1000, lines(tmp_path, {"lcsc": "C1", "refdes": ["C1"], "basic": True,
                                             "price": 0.0}))["matrix"][0]["unit_cost"]
    pj = lines(tmp_path, {"lcsc": "C1", "refdes": ["C1"], "basic": True, "price": 6.0})
    assert [f["kind"] for f in quote(pcb, bare + 5, pj)["findings"]] == ["cost_over_target"]
    assert quote(pcb, bare + 7, pj)["findings"] == []


def test_each_quantity_is_judged_by_its_cheapest_row(tmp_path):
    pcb, pj = one_side(tmp_path), parts(tmp_path)
    few, many = (quote(pcb, 1000, pj, qtys=[q])["matrix"][0]["unit_cost"] for q in (5, 30))
    assert many < few
    rep = quote(pcb, (few + many) / 2, pj, qtys=[30, 5])
    assert [f["boards"] for f in rep["findings"]] == [5]
    assert [(r["boards"], r["over"]) for r in rep["cost_target"]["by_quantity"]] == [
        (5, True), (30, False)]


def test_what_the_cost_leaves_out_is_said(tmp_path):
    pcb = one_side(tmp_path)
    (line,) = quote(pcb, 1000, assembly=False)["cost_target"]["by_quantity"]
    assert line["leaves_out"] == ["assembly", "parts"]
    pj = lines(tmp_path, {"lcsc": "C1", "refdes": ["C1"], "basic": True})
    rep = quote(pcb, 0.01, pj)
    assert rep["cost_target"]["by_quantity"][0]["unpriced"] == ["C1"]
    assert "1 unpriced part line" in rep["findings"][0]["msg"]


def test_a_panel_is_judged_per_board(tmp_path):
    pcb = board(tmp_path, front=("C1_B1", "U1_B1"), back=("C2_B1",))
    rep = quote(pcb, 1.0, parts(tmp_path), boards_per_panel=4)
    assert rep["findings"][0]["boards"] == 20
    assert rep["findings"][0]["unit_cost"] == rep["matrix"][0]["unit_cost"]


def test_without_a_target_nothing_is_added(tmp_path):
    rep = quote(one_side(tmp_path), None, parts(tmp_path))
    assert "cost_target" not in rep and "findings" not in rep


def test_the_command_takes_it_and_refuses_zero(tmp_path):
    pcb, out = one_side(tmp_path), tmp_path / "q.json"
    args = ["--pcb", str(pcb), "--assembly", "--parts", str(parts(tmp_path)), "--out", str(out)]
    assert order_quote.main([*args, "--target", "0.5"]) == 0
    assert len(json.loads(out.read_text())["findings"]) == 3        # 5, 10 and 30 boards
    assert order_quote.main([*args, "--target", "0"]) == 2

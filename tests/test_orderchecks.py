"""#1613: the order's stackup and impedance setting against the board, and
Extended parts against the account's parts inventory. The boards, orders and
inventories are made up; every session is a mock and no order is placed."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests"))

import orderchecks  # noqa: E402
import order_submit  # noqa: E402
import test_jlcapi as tj  # noqa: E402

api_env = tj.api_env
ID = "JLC04161H-3313"
USB = {"diff_pairs": [{"p": "USB_DP", "n": "USB_DN", "impedance_ohm": 90}]}
BOARD_4L = tj.BOARD_20X25.replace(
    '(31 "B.Cu" signal)',
    '(1 "In1.Cu" signal) (2 "In2.Cu" signal) (31 "B.Cu" signal)')
FR4 = {}


def _ws(tmp_path, constraints=USB, stackup=ID, layers=4):
    """A made-up workspace: board, fab package, estimate, chosen stackup."""
    pcb, fab, qj = tj.make_fab(tmp_path, stackup=stackup)
    if layers == 4:
        pcb.write_text(BOARD_4L, encoding="utf-8")
    q = json.loads(qj.read_text(encoding="utf-8"))
    q["spec"]["layers"] = layers
    qj.write_text(json.dumps(q), encoding="utf-8")
    if constraints is not None:
        arch = tmp_path / "architecture"
        arch.mkdir(exist_ok=True)
        (arch / "constraints.json").write_text(
            constraints if isinstance(constraints, str)
            else json.dumps(constraints), encoding="utf-8")
    return pcb, fab, qj


def _steps(man, prefix):
    return [s for s in man["human_steps"] if s.startswith(prefix)]


def _need(tmp_path, pcb, layers=4, row=FR4):
    return orderchecks.impedance_need(pcb, tmp_path, row, layers)


def _spec(need, **over):
    return {"layers": 4, "width_mm": 20.0, "height_mm": 25.0,
            "thickness_mm": 1.6, "copper_weight_oz": 1.0, "qty": 5,
            "surface_finish": "ENIG", "solder_mask_color": "green",
            "impedance": need, **over}


# ---- stackup and impedance


def test_controlled_pair_orders_impedance_control_on_the_chosen_stackup(tmp_path):
    pcb, fab, qj = _ws(tmp_path)
    man = order_submit.run(pcb, fab, quote=qj, qty=5)
    assert man["status"] == order_submit.ORDER_READY
    assert "stackup_problems" not in man
    step, = _steps(man, "IMPEDANCE CONTROL:")
    assert "USB_DP/USB_DN 90 ohm" in step and ID in step
    need = man["spec_snapshot"]["impedance"]
    param = order_submit.build_pcb_param(_spec(need))
    assert param["impedanceFlag"] == "yes"
    assert f"Stackup: {ID}" in param["orderDetailsRemark"].split("; ")
    assert param["insideCuprumThickness"] == "0.5"
    assert orderchecks.quote_mismatches(need, param) == []


@pytest.mark.parametrize("change, word", [
    ({"impedanceFlag": "no"}, "impedanceFlag is 'no'"),
    ({"impedanceFlag": None}, "impedanceFlag is None"),
    ({"orderDetailsRemark": "Stackup: JLC04161H-7628"}, "JLC04161H-7628"),
    ({"orderDetailsRemark": ""}, "names stackup none"),
    ({"layer": 6}, "layer is 6"),
    ({"insideCuprumThickness": "1"}, "0.5 oz inner copper"),
])
def test_order_that_disagrees_with_the_board_is_a_mismatch(tmp_path, change, word):
    pcb, _, _ = _ws(tmp_path)
    need = _need(tmp_path, pcb)
    param = {**order_submit.build_pcb_param(_spec(need)), **change}
    wrong, = orderchecks.quote_mismatches(need, param)
    assert word in wrong
    with pytest.raises(order_submit.ApiRefused, match="STACKUP MISMATCH"):
        order_submit._refuse_stackup_mismatch(need, param, "re-quote")


def test_quote_file_without_impedance_control_is_refused(tmp_path):
    """The board check create runs over the priced file, before it sends it."""
    pcb, fab, qj = _ws(tmp_path)
    man = order_submit.run(pcb, fab, quote=qj, qty=5, use_api=True)
    man["spec_snapshot"].update(copper_weight_oz=1.0, material="fr4")
    param = order_submit.build_pcb_param(man["spec_snapshot"])
    quote = {"calculate_request": {"pcbParam": {**param, "impedanceFlag": "no"}}}
    with pytest.raises(order_submit.ApiRefused, match="impedanceFlag"):
        order_submit._check_quote_board(man, quote)
    quote["calculate_request"]["pcbParam"]["impedanceFlag"] = "yes"
    order_submit._check_quote_board(man, quote)


def test_api_quote_leg_sends_the_flag_and_the_stackup(tmp_path, monkeypatch,
                                                      api_env, capsys):
    pcb, fab, qj = _ws(tmp_path)
    fake = tj.quote_session()
    monkeypatch.setattr(order_submit, "_make_session", lambda: fake)
    assert order_submit.main(tj.submit_argv(pcb, fab, qj, "--api")) == 0
    assert "create_order" not in fake.names()
    saved = json.loads((fab / "api_quote.json").read_text(encoding="utf-8"))
    param = saved["calculate_request"]["pcbParam"]
    assert param["impedanceFlag"] == "yes"
    assert f"Stackup: {ID}" in param["orderDetailsRemark"]


@pytest.mark.parametrize("constraints", [None, {}, {"power": [{"net": "VBUS"}]}])
def test_board_without_controlled_nets_is_left_alone(tmp_path, constraints):
    pcb, fab, qj = _ws(tmp_path, constraints=constraints)
    man = order_submit.run(pcb, fab, quote=qj, qty=5)
    assert man["status"] == order_submit.ORDER_READY
    assert man["spec_snapshot"]["impedance"] is None
    assert not _steps(man, "IMPEDANCE")
    param = order_submit.build_pcb_param(_spec(None))
    assert param["impedanceFlag"] == "no" and param["orderDetailsRemark"] == ""


def test_two_layer_pair_leaves_the_option_off_and_says_so(tmp_path):
    pcb, fab, qj = _ws(tmp_path, stackup="JLC2313_1.6", layers=2)
    man = order_submit.run(pcb, fab, quote=qj, qty=5)
    assert man["status"] == order_submit.ORDER_READY
    step, = _steps(man, "IMPEDANCE:")
    assert "leave the option off" in step
    assert man["spec_snapshot"]["impedance"]["order"] is False


def test_high_frequency_laminate_has_no_impedance_option(tmp_path):
    pcb, _, _ = _ws(tmp_path)
    assert _need(tmp_path, pcb, row={"impedance_control": False})["order"] is False


def test_quote_for_other_layers_than_the_chosen_stackup(tmp_path):
    pcb, fab, qj = _ws(tmp_path, layers=2)      # stackup.md chose 4 layers
    man = order_submit.run(pcb, fab, quote=qj, qty=5)
    assert man["status"] == "not_order_ready"
    problem, = man["stackup_problems"]
    assert problem.startswith("STACKUP MISMATCH:") and "2 layers" in problem
    assert problem in man["human_steps"]
    assert "stackup_problems" in order_submit._PROBLEM_KEYS


def test_another_vendors_stackup_is_a_problem(tmp_path):
    sid, entry = next((k, v) for k, v in orderchecks.stackups().items()
                      if v.get("vendor") and v["layers"] == 4)
    pcb, _, _ = _ws(tmp_path, stackup=sid)
    problem, = _need(tmp_path, pcb)["problems"]
    assert entry["vendor"] in problem and "JLCPCB order" in problem


def test_unread_stackup_stops_the_api_leg_and_asks_the_person(tmp_path):
    pcb, fab, qj = _ws(tmp_path, stackup=None)
    man = order_submit.run(pcb, fab, quote=qj, qty=5)
    assert man["status"] == order_submit.ORDER_READY
    step, = _steps(man, "STACKUP UNKNOWN:")
    assert "no architecture/stackup.md" in step
    man = order_submit.run(pcb, fab, quote=qj, qty=5, use_api=True)
    assert man["status"] == "not_order_ready"
    assert len(_steps(man, "STACKUP UNKNOWN:")) == 1


def test_broken_constraints_are_a_problem_not_a_pass(tmp_path):
    pcb, fab, qj = _ws(tmp_path, constraints="{not json")
    man = order_submit.run(pcb, fab, quote=qj, qty=5)
    assert man["status"] == "not_order_ready"
    assert man["stackup_problems"][0].startswith("IMPEDANCE UNKNOWN:")


@pytest.mark.parametrize("text, want", [
    (f"## Chosen: `{ID}`\n\nNot JLC04161H-7628.\n", ID),
    (f"Compared JLC04161H-7628.\n\n**Chosen:** {ID} for its thin prepreg\n", ID),
    (f"JLCPCB {ID}, 1.6 mm\n", ID),
    ("## Chosen: `JLC2313_1.6_2oz`\n", "JLC2313_1.6_2oz"),
    (f"{ID} or JLC04161H-7628\n", None),
    (f"## Chosen: `JLC04161H-9999`\n\nThinner than {ID}.\n", None),
    (f"## Chosen: `{ID}X`\n", None),
    ("a plain 4-layer board\n", None),
])
def test_chosen_stackup(tmp_path, text, want):
    (tmp_path / "architecture").mkdir()
    (tmp_path / "architecture" / "stackup.md").write_text(text, encoding="utf-8")
    sid, why = orderchecks.chosen_stackup(tmp_path, orderchecks.stackups())
    assert sid == want and why


# ---- Extended parts in the parts inventory


def _parts(tmp_path, fab):
    (fab / "BOM.csv").write_text(
        "Comment,Designator,Footprint,LCSC\n"
        'MCU,"U1",QFN,C111\n'
        'LDO,"U2,U3",SOT,C222\n'
        'R,"R1,R2,R3",0402,C333\n', encoding="utf-8")
    d = tmp_path / "parts"
    d.mkdir()
    (d / "parts.json").write_text(json.dumps({"parts": [
        {"refdes": "U1", "lcsc": "C111", "mpn": "MADE-UP-1", "basic": False},
        {"refdes": "U2,U3", "lcsc": "C222", "mpn": "MADE-UP-2",
         "type": "Extended"},
        {"refdes": "R1,R2,R3", "lcsc": "C333", "basic": True}]}),
        encoding="utf-8")


def _stocked(tmp_path, text, qty=5, name="stock.csv"):
    pcb, fab, qj = _ws(tmp_path, constraints=None)
    _parts(tmp_path, fab)
    inv = tmp_path / name
    inv.write_text(text, encoding="utf-8")
    return order_submit.run(pcb, fab, quote=qj, qty=qty, inventory=inv)


def test_extended_part_short_in_the_inventory_names_what_to_buy(tmp_path):
    man = _stocked(tmp_path, "LCSC,Stock\nC111,5\nC222,7\n")
    assert man["status"] == "not_order_ready"
    problem, = man["inventory_problems"]
    assert problem.startswith("EXTENDED NOT IN INVENTORY: C222 (MADE-UP-2)")
    assert "= 10 needed, 7 in" in problem and "buy 3 " in problem
    assert problem in man["human_steps"]


def test_part_the_inventory_does_not_hold_at_all(tmp_path):
    man = _stocked(tmp_path, "LCSC,Stock\nC222,10\n")
    problem, = man["inventory_problems"]
    assert "C111" in problem and "buy 5 " in problem


@pytest.mark.parametrize("name, text", [
    ("stock.csv", "LCSC,Stock\nC111,5\nC222,10\n"),
    ("stock.csv", "JLCPCB Part #;Description;Available\nc111;x;5\nC222;y;1,000\n"),
    ("stock.csv", "LCSC,Stock\nC111,5\nC222,4\nC222,6\n"),
    ("stock.json", '{"C111": 5, "C222": 10}'),
    ("stock.json", '[{"lcsc": "C111", "qty": 5}, {"lcsc": "C222", "qty": 10}]'),
])
def test_covered_parts_pass_and_basic_parts_need_no_stock(tmp_path, name, text):
    man = _stocked(tmp_path, text, name=name)
    assert man["status"] == order_submit.ORDER_READY
    assert "inventory_problems" not in man
    assert not _steps(man, "EXTENDED")


@pytest.mark.parametrize("name, text, word", [
    ("stock.csv", "Part,Count\nC111,5\n", "needs an LCSC column"),
    ("stock.csv", "", "no header row"),
    ("stock.csv", "LCSC,Stock\nC111,lots\n", "not a whole number"),
    ("stock.json", "[1, 2]", "list of objects"),
    ("stock.json", "{", "stock.json"),
])
def test_unreadable_inventory_is_a_problem(tmp_path, name, text, word):
    man = _stocked(tmp_path, text, name=name)
    assert man["status"] == "not_order_ready"
    problem, = man["inventory_problems"]
    assert problem.startswith("INVENTORY NOT READ:") and word in problem


def test_unclassed_part_is_named_not_passed_over(tmp_path):
    pcb, fab, qj = _ws(tmp_path, constraints=None)
    _parts(tmp_path, fab)
    (tmp_path / "parts" / "parts.json").unlink()
    inv = tmp_path / "stock.json"
    inv.write_text("{}", encoding="utf-8")
    man = order_submit.run(pcb, fab, quote=qj, qty=5, inventory=inv)
    step, = _steps(man, "PART CLASS UNKNOWN:")
    assert "C111" in step


def test_build_quantity_unknown_is_a_problem(tmp_path):
    _, fab, _ = _ws(tmp_path, constraints=None)
    _parts(tmp_path, fab)
    inv = tmp_path / "stock.json"
    inv.write_text("{}", encoding="utf-8")
    problems, _ = orderchecks.check_inventory(
        fab / "BOM.csv", tmp_path / "parts" / "parts.json", inv, None, True)
    assert problems[0].startswith("INVENTORY NOT CHECKED:")


def test_without_an_inventory_file_the_parts_are_only_listed(tmp_path):
    _, fab, _ = _ws(tmp_path, constraints=None)
    _parts(tmp_path, fab)
    args = (fab / "BOM.csv", tmp_path / "parts" / "parts.json", None, 5)
    problems, step = orderchecks.check_inventory(*args, True)
    assert problems == [] and "C111 x1, C222 x2" in step
    assert orderchecks.check_inventory(*args, False) == ([], None)


def test_inventory_flag_and_its_line_clears_after_the_purchase(tmp_path, capsys):
    pcb, fab, qj = _ws(tmp_path)
    _parts(tmp_path, fab)
    inv = tmp_path / "stock.csv"
    argv = tj.submit_argv(pcb, fab, qj, "--inventory", str(inv))
    inv.write_text("LCSC,Stock\nC111,5\nC222,0\n", encoding="utf-8")
    assert order_submit.main(argv) != 0
    order = json.loads((fab / "order.json").read_text(encoding="utf-8"))
    assert _steps(order, "EXTENDED NOT IN INVENTORY:")
    inv.write_text("LCSC,Stock\nC111,5\nC222,10\n", encoding="utf-8")
    assert order_submit.main(argv) == 0
    order = json.loads((fab / "order.json").read_text(encoding="utf-8"))
    assert order["status"] == order_submit.ORDER_READY
    assert not _steps(order, "EXTENDED")
    assert len(_steps(order, "IMPEDANCE CONTROL:")) == 1

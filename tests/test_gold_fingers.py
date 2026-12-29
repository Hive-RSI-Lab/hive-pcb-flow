"""A card that plugs into a slot is quoted and ordered with gold fingers.

The board decides (check_mounting.finger_pads), not a brief. JLC's API codes
for fingers are not published, so the API leg refuses such a board.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import check_mounting  # noqa: E402
import order_quote  # noqa: E402
import order_submit  # noqa: E402

PLAIN = REPO / "tests" / "fixtures" / "rf_term_edge" / "rf_term_edge.kicad_pcb"


@pytest.fixture
def card(tmp_path):
    """100 x 60 mm, 8 fingers a side ending 1.3 mm from the edge."""
    pads = "".join(
        f'(pad "{s}{i}" connect rect (at {i} 0) (size 0.7 3) '
        f'(layers "{s}.Cu" "{s}.Mask") (net 1 "N1"))\n'
        for s in "FB" for i in range(8))
    pcb = tmp_path / "card.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20241229) (generator "pcbnew")\n'
        '(general (thickness 1.6)) (paper "A4")\n'
        '(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (1 "F.Mask" user) '
        '(3 "B.Mask" user) (5 "F.SilkS" user) (25 "Edge.Cuts" user))\n'
        '(setup)\n(net 0 "") (net 1 "N1")\n'
        '(gr_rect (start 0 0) (end 100 60) (stroke (width 0.1) (type solid)) '
        '(fill no) (layer "Edge.Cuts"))\n'
        '(footprint "Connector_PCBEdge:BUS_PCIexpress_x1" (layer "F.Cu") '
        '(at 40 57.2)\n (property "Reference" "J1" (at 0 -3 0) '
        '(layer "F.SilkS"))\n' + pads + "))\n", encoding="utf-8")
    return pcb


def _order(pcb, tmp_path, quoted):
    fab = tmp_path / "fab"
    fab.mkdir(exist_ok=True)
    quote = tmp_path / "quote.json"
    quote.write_text(json.dumps(
        order_quote.run(quoted, [5], ["ENIG"], ["green"])), encoding="utf-8")
    return order_submit.run(pcb, fab, quote=quote)


def test_count_comes_from_the_board(card, tmp_path):
    assert check_mounting.finger_pads(card) == 16
    assert check_mounting.finger_pads(PLAIN) == 0
    # a file geom cannot load is still counted
    torn = tmp_path / "torn.kicad_pcb"
    torn.write_text('(kicad_pcb (pad "A1" connect rect (at 0 0)', "utf-8")
    assert check_mounting.finger_pads(torn) == 1


def test_quote_names_the_fingers_and_that_they_are_unpriced(card):
    spec = order_quote.run(card, [5], ["ENIG"], ["green"])["spec"]
    assert spec["gold_fingers"] == 16
    assert "not in this estimate" in spec["gold_fingers_note"]
    assert "gold_fingers" not in order_quote.run(
        PLAIN, [5], ["ENIG"], ["green"])["spec"]


def test_the_order_tells_the_person_to_ask_for_them(card, tmp_path):
    man = _order(card, tmp_path, card)
    assert man["spec_snapshot"]["gold_fingers"] == 16
    assert "gold_finger_problems" not in man
    step = [s for s in man["human_steps"] if s.startswith("GOLD FINGERS:")]
    assert len(step) == 1 and "bevel" in step[0] and "ENIG" in step[0]
    plain = _order(PLAIN, tmp_path, PLAIN)
    assert not any("GOLD FINGER" in s for s in plain["human_steps"])
    # the step of an earlier run goes, whatever count it gave
    order_submit._merge_prior_api(plain, {"human_steps": step})
    assert not any("GOLD FINGER" in s for s in plain["human_steps"])


def test_a_quote_without_the_fingers_is_not_order_ready(card, tmp_path):
    man = _order(card, tmp_path, PLAIN)
    assert man["status"] == "not_order_ready"
    assert man["gold_finger_problems"][0].startswith("GOLD FINGER MISMATCH")
    assert man["gold_finger_problems"][0] in order_submit._package_problems(man)


def test_the_api_never_orders_a_card_as_a_plain_board():
    spec = {"layers": 2, "qty": 5, "width_mm": 100, "height_mm": 60}
    assert order_submit.build_pcb_param(spec)["goldFinger"] == 0
    spec["gold_fingers"] = 16
    with pytest.raises(order_submit.ApiRefused, match="gold finger"):
        order_submit.build_pcb_param(spec)
    # an older quote file, priced before the board was read for fingers
    with pytest.raises(order_submit.ApiRefused, match="gold finger"):
        order_submit._check_quote_board(
            {"spec_snapshot": spec}, {"calculate_request": {"pcbParam": {
                "plateType": 1, "castellatedHoles": 0, "goldFinger": 0,
                "orderDetailsRemark": ""}}})

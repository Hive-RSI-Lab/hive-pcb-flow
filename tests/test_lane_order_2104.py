"""Lane order that makes pairs cross, from pad order alone (issue #2104).

A connector with four receive pairs in one row and four transmit pairs in the
other, looped back on itself. Each fault stands beside its quiet twin."""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests"))

import geom  # noqa: E402
import lanelib  # noqa: E402
import place_metrics  # noqa: E402
from test_place import _fp  # noqa: E402


def _pad(num, x, y, net, pin="", size=0.3):
    n = f' (net "{net}")' if net else ""
    f = f' (pinfunction "{pin}")' if pin else ""
    return (f'    (pad "{num}" smd rect (at {x} {y}) (size {size} {size})'
            f' (layers "F.Cu"){n}{f})\n')


def _row(lanes, y, first, x0=-6.0, step=1.0):
    """GND, p, n for each (net, pin name) in `lanes`, left to right."""
    out, x = "", x0
    for k, (net, pin) in enumerate(lanes):
        for q, (nn, pn) in enumerate((("GND", "GND"), (net + "_P", pin + "P"),
                                      (net + "_N", pin + "N"))):
            out += _pad(str(first + 3 * k + q), round(x, 3), y, nn, pn)
            x += step
    return out


def _board(tmp_path, body, con):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text(f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 60 60) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body})
""", encoding="utf-8")
    (tmp_path / "constraints.json").write_text(json.dumps(con))
    return pcb


def _con(n, fixed=None):
    con = {"diff_pairs": [{"p": f"L{i}_P", "n": f"L{i}_N", "base": f"L{i}"}
                          for i in range(1, n + 1)]}
    if fixed:
        con["placement"] = {"lane_order_fixed": fixed}
    return con


def _run(tmp_path, body, con):
    payload, _ = place_metrics.run(["--pcb", str(_board(tmp_path, body, con))])
    return ([v for v in payload["violations"]
             if v["kind"] == "lane_order_crosses"],
            payload["metrics"]["lane_order"], payload)


def _loops(tx_order, at=(30, 30), angle=0.0):
    """RX1..RX4 in one row; the other row has TX1..TX4 left to right, TXk on
    the net of lane tx_order[k-1]."""
    rx = _row([(f"L{i}", f"RX{i}") for i in range(1, 5)], -2.0, 1)
    tx = _row([(f"L{n}", f"TX{k}") for k, n in enumerate(tx_order, 1)],
              2.0, 21)
    return _fp("J1", *at, angle=angle, pads=rx + tx, cy=(-7, -3, 7, 3))


# the connector of the issue numbers its two rows in opposite directions
REVERSED = (4, 3, 2, 1)


def test_loops_by_number_across_the_rows_warn_and_offer_the_neighbours(
        tmp_path):
    # the far row runs the other way, so lane 1 faces lane 4
    vs, facts, payload = _run(tmp_path, _loops(REVERSED), _con(4))
    (v,) = vs
    assert v["severity"] == "warning" and v["refs"] == ["J1"]
    assert v["crossings"] == 6                  # every two of the four loops
    assert v["pairs"] == ["L1", "L2", "L3", "L4"]
    assert v["best"]["crossings"] == 0
    assert sorted(map(tuple, v["best"]["order"])) == [
        ("RX1", "TX1"), ("RX2", "TX2"), ("RX3", "TX3"), ("RX4", "TX4")]
    assert payload["status"] != "error"
    # moving parts cannot clear it, so a placement score leaves it out
    assert v not in place_metrics.illegal(payload["violations"])


def test_loops_to_the_pads_across_are_silent(tmp_path):
    vs, facts, _ = _run(tmp_path, _loops((1, 2, 3, 4)), _con(4))
    assert vs == []
    assert facts[0]["pairs"] == 4 and facts[0]["crossings"] == 0


def test_the_count_does_not_change_when_the_part_is_turned(tmp_path):
    for angle in (90.0, 180.0, 37.0):
        assert _run(tmp_path, _loops(REVERSED, angle=angle),
                    _con(4))[0][0]["crossings"] == 6
        assert _run(tmp_path, _loops((1, 2, 3, 4), angle=angle),
                    _con(4))[0] == []


def test_loops_to_the_neighbour_in_the_same_row_are_silent(tmp_path):
    row = [("L1", "RX1"), ("L1", "TX1"), ("L2", "RX2"), ("L2", "TX2")]
    other = [("L3", "RX3"), ("L3", "TX3"), ("L4", "RX4"), ("L4", "TX4")]
    body = _fp("J1", 30, 30, pads=_row(row, -2.0, 1) + _row(other, 2.0, 21),
               cy=(-7, -3, 7, 3))
    vs, facts, _ = _run(tmp_path, body, _con(4))
    assert vs == [] and facts[0]["crossings"] == 0


def test_an_order_stated_as_fixed_is_info_only(tmp_path):
    con = _con(4, [{"refs": ["J1"], "reason": "the module maps its lanes"}])
    (v,), _, _ = _run(tmp_path, _loops(REVERSED), con)
    assert v["severity"] == "info" and v["crossings"] == 6
    assert "the module maps its lanes" in v["msg"]
    # an entry about another part changes nothing
    con = _con(4, [{"refs": ["J9"]}])
    assert _run(tmp_path, _loops(REVERSED), con)[0][0]["severity"] == "warning"


def _link(order, caps=False):
    """Four pairs from J1's bottom row up to J2's, `order` left to right on
    J2; with `caps` each line runs through a capacitor."""
    far = "X" if caps else "L"
    a = _row([(f"L{i}", f"TX{i}") for i in range(1, 5)], 0.0, 1)
    b = _row([(f"{far}{i}", f"RX{k}") for k, i in enumerate(order, 1)], 0.0, 1)
    body = (_fp("J1", 30, 50, pads=a, cy=(-7, -1, 7, 1))
            + _fp("J2", 30, 10, pads=b, cy=(-7, -1, 7, 1)))
    if caps:
        for i in range(1, 5):
            for k, s in enumerate("PN"):
                body += _fp(f"C{2 * i + k}", 20 + 4 * i + 1.5 * k, 30,
                            pads=_pad("1", 0, 0.5, f"L{i}_{s}")
                            + _pad("2", 0, -0.5, f"X{i}_{s}"),
                            cy=(-0.5, -1, 0.5, 1))
    return body


def test_a_link_in_order_is_silent_and_a_reversed_one_warns(tmp_path):
    vs, facts, _ = _run(tmp_path, _link((1, 2, 3, 4)), _con(4))
    assert vs == [] and facts[0]["refs"] == ["J1", "J2"]
    (v,), _, _ = _run(tmp_path, _link((4, 3, 2, 1)), _con(4))
    assert v["severity"] == "warning" and v["refs"] == ["J1", "J2"]
    assert v["crossings"] > 0 and v["best"]["crossings"] == 0
    con = _con(4, [{"refs": ["J2", "J1"]}])     # either way round
    assert _run(tmp_path, _link((4, 3, 2, 1)), con)[0][0]["severity"] == "info"


def test_a_link_is_followed_through_its_series_capacitors(tmp_path):
    vs, facts, _ = _run(tmp_path, _link((1, 2, 3, 4), caps=True), _con(4))
    assert vs == [] and facts[0]["pairs"] == 4
    (v,), _, _ = _run(tmp_path, _link((2, 1, 4, 3), caps=True), _con(4))
    assert v["crossings"] == 2 and v["pairs"] == ["L1", "L2", "L3", "L4"]


def test_the_inner_rows_are_not_held_against_the_outer(tmp_path):
    """Four rows: two loops within the outer rows, two within the inner."""
    def rows(outer, inner):
        return _fp("J1", 30, 30, cy=(-7, -5, 7, 5), pads=(
            _row([("L1", "RX1"), ("L2", "RX2")], -4.0, 1)
            + _row([("L3", "RX3"), ("L4", "RX4")], -2.0, 11)
            + _row(inner, 2.0, 21) + _row(outer, 4.0, 31)))
    # each depth crosses once by itself; across depths nothing is counted
    vs, _, _ = _run(tmp_path, rows([("L2", "TX2"), ("L1", "TX1")],
                                   [("L4", "TX4"), ("L3", "TX3")]), _con(4))
    assert vs[0]["crossings"] == 2 and vs[0]["best"]["crossings"] == 0
    assert _run(tmp_path, rows([("L1", "TX1"), ("L2", "TX2")],
                               [("L3", "TX3"), ("L4", "TX4")]),
                _con(4))[0] == []


def test_pins_without_names_warn_with_no_order(tmp_path):
    pads = ""
    for y, first, order in ((-2.0, 1, (1, 2)), (2.0, 21, (2, 1))):
        for k, i in enumerate(order):
            for q, net in enumerate(("GND", f"L{i}_P", f"L{i}_N")):
                pads += _pad(str(first + 3 * k + q), -3 + 3 * k + q, y, net)
    (v,), _, _ = _run(tmp_path, _fp("J1", 30, 30, pads=pads,
                                    cy=(-4, -3, 4, 3)), _con(2))
    assert v["severity"] == "warning" and v["best"] is None
    assert "pin names do not say" in v["msg"]


def test_a_ball_grid_is_not_judged(tmp_path):
    nets = {(1, 1): "L1_P", (1, 2): "L1_N", (1, 4): "L2_P", (1, 5): "L2_N",
            (6, 1): "L2_P", (6, 2): "L2_N", (6, 4): "L1_P", (6, 5): "L1_N"}
    pads = "".join(
        _pad(f"{'ABCDEF'[r - 1]}{c}", 0.8 * c, 0.8 * r,
             nets.get((r, c), "GND")).replace("smd rect", "smd circle")
        for r in range(1, 7) for c in range(1, 7))
    vs, facts, _ = _run(tmp_path, _fp("U1", 30, 30, pads=pads,
                                      cy=(0, 0, 6, 6)), _con(2))
    assert vs == [] and facts[0]["not_judged"] == "ball grid"


def test_one_pair_or_no_pairs_is_nothing_to_judge(tmp_path):
    bg = geom.load_board(_board(tmp_path, _loops(REVERSED), {}))
    assert lanelib.judge(bg, []) == ([], [])
    assert lanelib.judge(bg, [{"p": "L1_P", "n": "L1_N"}]) == ([], [])

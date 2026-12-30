"""lib/pairxtalk.py: crosstalk between declared pairs (check_si rule 11).

Synthetic 4-layer boards, In1 and In2 ground, two pairs side by side.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
sys.path.insert(0, str(TESTS.parent / "scripts" / "lib"))
import pairxtalk as px  # noqa: E402
from test_check_si import board, kinds, plane, seg  # noqa: E402

W, GAP = 0.2, 0.2              # each pair: 0.2 mm wires, 0.2 mm apart
RATE = 25781.0


def pair(name, y, x0=10, x1=60, layer="F.Cu", turned=False):
    p, n = (y + W + GAP, y) if turned else (y, y + W + GAP)
    return (seg(x0, p, x1, p, f"/{name}_P", W, layer)
            + seg(x0, n, x1, n, f"/{name}_N", W, layer))


def entry(name, **kw):
    return {"p": f"/{name}_P", "n": f"/{name}_N", **(kw or {"data_rate_mbps": RATE})}


def two(tmp_path, gap, a=None, b=None, names=("A_TX", "B_RX"), planes=None, si=None, x1=60):
    """Pairs A and B with `gap` mm between their near wires."""
    body = pair(names[0], 10.0, x1=x1) + pair(names[1], 10.0 + 2 * W + GAP + gap, x1=x1)
    cons = {"diff_pairs": [a or entry(names[0]), b or entry(names[1])]}
    if si:
        cons["si"] = si
    got = board(tmp_path, body, cons, planes)
    return got, [v for v in got["violations"] if v["kind"] == "si_pair_crosstalk"]


def worst(got):
    return got["pair_crosstalk"][0]["neighbours"][0]


# ------------------------------------------------------------ what is declared

@pytest.mark.parametrize("said, ghz", [
    ({"data_rate_mbps": 25781.0}, 12.8905),
    ({"data_rate_mbps": 106250, "modulation": "pam4"}, 26.5625),
    ({"t_rise_ns": 0.1}, 3.5),
    ({"rise_ps": 50}, 7.0),
    ({"data_rate_mbps": 8000, "t_rise_ns": 0.05}, 7.0),       # the higher of the two
    ({"f_max_ghz": 6}, 6.0),
    ({"data_rate_mbps": 480}, None),
    ({"z0_diff_ohm": 100}, None),
])
def test_top_frequency(said, ghz):
    got = px.declared({"diff_pairs": [entry("A", **said)]})[0]["f_ghz"]
    assert got == (ghz if ghz is None else pytest.approx(ghz))


@pytest.mark.parametrize("a, b, same", [
    ("/PCIE_RX0_P", "/PCIE_RX3_P", True),
    ("/PCIE_TX0_P", "/PCIE_RX0_P", False),
    ("/L1_P", "/L2_P", False),                  # no direction in the name
    ("/QSFP_RX2_P", "/PCIE_RX0_P", False),      # two buses: not known
])
def test_same_way(a, b, same):
    assert px.same_way({"p": a}, {"p": b}) is same


# ------------------------------------------------------------ the check

def test_two_lanes_too_close_are_found_once(tmp_path):
    got, hit = two(tmp_path, 0.2)
    assert len(hit) == 1
    v = hit[0]
    assert v["severity"] == "warning" and v["limit_db"] == -30
    assert v["level_db"] == max(v["next_db"], v["fext_db"]) > -30
    assert v["coupled_mm"] == pytest.approx(50, abs=0.6)
    assert v["min_gap_mm"] == pytest.approx(0.2, abs=0.01)
    assert not got.get("not_judged")


def test_it_falls_with_the_gap_and_passes(tmp_path):
    db = [worst(two(tmp_path, g, x1=30)[0])["next_db"] for g in (0.2, 0.5, 1.0)]
    assert db == sorted(db, reverse=True) and db[0] - db[2] > 15
    got, hit = two(tmp_path, 1.0, x1=30)
    assert not hit and len(got["pair_crosstalk"]) == 2


def test_far_end_noise_grows_with_length_and_near_end_does_not(tmp_path):
    a, b = (worst(two(tmp_path, 0.5, x1=x)[0]) for x in (30, 50))
    assert b["fext_db"] - a["fext_db"] == pytest.approx(20 * math.log10(2), abs=0.2)
    assert b["next_db"] == pytest.approx(a["next_db"], abs=0.1)


def test_lanes_of_one_bus_are_held_to_the_far_end_only(tmp_path):
    """Two short RX lanes: the near-end noise runs to the transmitter."""
    kw = {"x1": 16}
    _, apart = two(tmp_path, 0.2, names=("A_TX0", "A_RX0"), **kw)
    got, hit = two(tmp_path, 0.2, names=("A_RX0", "A_RX1"), **kw)
    assert apart and not hit
    assert worst(got)["same_way"] is True


def test_a_twist_halfway_cancels_the_far_end(tmp_path):
    """Swap B's two wires for the second half and its FEXT comes back with the
    other sign. NEXT is a bound, so it stays."""
    y = 10.0 + 2 * W + GAP + 0.3
    cons = {"diff_pairs": [entry("A"), entry("B")]}
    plain = board(tmp_path, pair("A", 10.0) + pair("B", y), cons)
    twist = board(tmp_path, pair("A", 10.0) + pair("B", y, 10, 35)
                  + "".join(seg(35, y, 35, y + W + GAP, f"/B_{h}", W) for h in "PN")
                  + pair("B", y, 35, 60, turned=True), cons)
    a, b = worst(plain), worst(twist)
    assert b["fext_db"] < a["fext_db"] - 20
    assert b["next_db"] == pytest.approx(a["next_db"], abs=0.1)


def test_a_pair_on_the_next_layer_and_a_plane_between(tmp_path):
    y = 10.0
    cons = {"diff_pairs": [entry("A"), entry("B")]}
    body = pair("A", y) + pair("B", y + 0.3, layer="In1.Cu")
    got = board(tmp_path, body, cons, plane("In2.Cu"))
    hit = [v for v in got["violations"] if v["kind"] == "si_pair_crosstalk"]
    assert hit and {hit[0]["layer"], hit[0]["victim_layer"]} == {"F.Cu", "In1.Cu"}
    body = pair("A", y) + pair("B", y + 0.3, layer="In2.Cu")
    got = board(tmp_path, body, cons, plane("In1.Cu") + plane("B.Cu"))
    assert not got["pair_crosstalk"][0]["neighbours"]


def test_its_own_limit(tmp_path):
    lax = entry("A_TX", data_rate_mbps=RATE, crosstalk_db=-10)
    _, hit = two(tmp_path, 0.2, lax, entry("B_RX", data_rate_mbps=RATE, crosstalk_db=-10))
    assert not hit
    _, hit = two(tmp_path, 1.0, entry("A_TX", data_rate_mbps=RATE, crosstalk_db=-70))
    assert len(hit) == 1 and hit[0]["net"] == "/A_TX_P" and hit[0]["limit_db"] == -70


def test_many_quiet_neighbours_add_up(tmp_path):
    """Two neighbours each a little under a limit are over the sum's when it
    is moved to lie between."""
    step = 2 * W + GAP + 0.4
    body = "".join(pair(n, 10.0 + i * step) for i, n in enumerate("ABC"))
    rate = {"data_rate_mbps": RATE}
    one = board(tmp_path, body, {"diff_pairs": [entry(n, **rate) for n in "ABC"]})
    mid = next(r for r in one["pair_crosstalk"] if r["pair"][0] == "/B_P")
    each = max(max(n["next_db"], n["fext_db"]) for n in mid["neighbours"])
    assert mid["sum_db"] == pytest.approx(each + 3, abs=0.2)
    old, px.SUM_OVER_EACH_DB = px.SUM_OVER_EACH_DB, 2.0
    try:
        cons = {"diff_pairs": [entry("A", **rate, crosstalk_db=-5),
                               entry("B", **rate, crosstalk_db=each + 0.5),
                               entry("C", **rate, crosstalk_db=-5)]}
        got = board(tmp_path, body, cons)
    finally:
        px.SUM_OVER_EACH_DB = old
    hit = [v for v in got["violations"] if v["kind"] == "si_pair_crosstalk"]
    assert len(hit) == 1 and hit[0]["summed"] and "2 pairs together" in hit[0]["msg"]


# ------------------------------------------------------------ what it couldn't judge

def test_a_pair_with_no_rate_is_named(tmp_path):
    got, _ = two(tmp_path, 1.0, entry("A_TX", z0_diff_ohm=90))
    assert any("/A_TX_P" in n and "t_rise_ns" in n for n in got["not_judged"])
    got, _ = two(tmp_path, 1.0, entry("A_TX", kind="kelvin"))
    assert not got.get("not_judged")           # a sense pair drives nothing fast
    got, _ = two(tmp_path, 0.2, si={"ignore": ["/A_TX_P"]})
    assert not got.get("not_judged") and "si_pair_crosstalk" not in kinds(got)


def test_a_lone_pair_has_nothing_to_couple_into(tmp_path):
    got = board(tmp_path, pair("A", 10.0), {"diff_pairs": [entry("A", z0_diff_ohm=90)]})
    assert not got.get("not_judged")


def test_an_unrouted_pair_is_named(tmp_path):
    cons = {"diff_pairs": [entry("A"), entry("B")]}
    got = board(tmp_path, pair("A", 10.0), cons)
    assert any("/B_P" in n and "not routed" in n for n in got["not_judged"])


def test_no_plane_is_named(tmp_path):
    got, hit = two(tmp_path, 0.2, planes="")
    assert not hit and any("/A_TX" in n and "no plane" in n for n in got["not_judged"])

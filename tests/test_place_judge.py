"""place_judge - is a placement good enough to route, from numbers.

Each judge gets a small board with one fault beside its quiet twin. The
arithmetic (clashes, sinks) is held to values worked out by hand, and a judge
that was not told what it needs says so instead of passing."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests"))

import check_current  # noqa: E402
import placelib  # noqa: E402
import place_judge as pj  # noqa: E402
from checklib import CheckError  # noqa: E402
from test_place import _fp, _pad  # noqa: E402

TWO = ["F.Cu", "B.Cu"]
AIR = {"ambient_c": 45, "h_w_m2k": 20}


def _board(tmp_path, body, judge=None, decoupling=True, **constraints) -> Path:
    p = tmp_path / "b.kicad_pcb"
    p.write_text(f"""(kicad_pcb
  (version 20260206) (generator "test") (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 40 20) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body})
""", encoding="utf-8")
    if judge is not None:
        constraints["placement"] = {"judge": judge}
    (tmp_path / "constraints.json").write_text(json.dumps(constraints))
    if decoupling:
        (tmp_path / "decoupling.json").write_text('{"associations": []}')
    return p


def _judges(pcb) -> dict:
    d = pcb.parent / "decoupling.json"
    return pj.judge_board(pcb, pcb.parent / "constraints.json",
                          d if d.exists() else None)[0]


def _bus(n, pitch):
    """n nets from a connector at x=5 to one at x=35, `pitch` mm apart."""
    y = [(i - (n - 1) / 2) * pitch for i in range(n)]
    cy = (-1, y[0] - 1, 1, y[-1] + 1)
    return "".join(_fp(ref, x, 10, cy=cy, pads="".join(
        _pad(str(i), 0, v, f"N{i}", size=0.1) for i, v in enumerate(y)))
        for ref, x in (("J1", 5), ("J2", 35)))


# ------------------------------------------------------------------ wiring
def test_wiring_counts_the_track_area_each_net_needs(tmp_path):
    # 0.4 mm a net every 0.8 mm: half of one layer, a quarter of two
    w = _judges(_board(tmp_path, _bus(12, 0.8), {"signal_layers": TWO}))[
        "wiring"]
    assert w["verdict"] == "pass"
    assert w["value"] == pytest.approx(0.25, abs=0.04)


def test_wiring_fails_when_the_nets_need_more_than_has_been_routed(tmp_path):
    pcb = _board(tmp_path, _bus(60, 0.15), {"signal_layers": TWO})
    w = _judges(pcb)["wiring"]
    assert w["verdict"] == "fail" and w["value"] > pj.WIRING_LIMIT_TWO
    assert w["worst"][0]["value"] == w["value"]


def test_two_signal_layers_have_their_own_limit(tmp_path):
    # the same window, 80 % full: sold two-layer boards are, four-layer not
    pcb = _board(tmp_path, _bus(40, 0.25), {"signal_layers": TWO})
    w = _judges(pcb)["wiring"]
    assert pj.WIRING_LIMIT < w["value"] < pj.WIRING_LIMIT_TWO
    assert w["verdict"] == "pass" and w["limit"] == pj.WIRING_LIMIT_TWO
    model = placelib.PlaceModel(pcb)
    lines = placelib.flight_lines(model)
    four, _ = pj.judge_wiring(model, lines, dict.fromkeys(lines, 0.8), set(),
                              [*TWO, "In1.Cu", "In2.Cu"], None)
    assert four["verdict"] == "fail" and four["limit"] == pj.WIRING_LIMIT
    asked, _ = pj.judge_wiring(model, lines, dict.fromkeys(lines, 0.4), set(),
                               TWO, 0.5)
    assert asked["verdict"] == "fail" and asked["limit"] == 0.5


def test_a_pass_only_one_sold_board_backs_says_so(tmp_path):
    def why(gap):
        w = _judges(_board(tmp_path, _bus(40, gap),
                           {"signal_layers": TWO}))["wiring"]
        assert w["verdict"] == "pass"
        return w["value"], w["why"]
    thin, words = why(0.22)
    assert thin > pj.WIRING_NEXT_TWO and "only one sold" in words
    safe, words = why(0.4)
    assert safe < pj.WIRING_NEXT_TWO and "only one sold" not in words


def test_a_board_without_an_outline_says_so(tmp_path):
    from shapely.geometry import Polygon
    model = placelib.PlaceModel(
        _board(tmp_path, _bus(4, 1), {"signal_layers": TWO}))
    model.outline = Polygon()
    with pytest.raises(CheckError, match="no closed outline"):
        pj.wiring_grid(model, {}, {}, set(), TWO)


def test_wiring_leaves_poured_nets_out(tmp_path):
    body = _bus(40, 0.25)
    for i in range(40):
        body = body.replace(f'"N{i}"', '"GND"')
    assert _judges(_board(tmp_path, body, {"signal_layers": TWO}))[
        "wiring"]["value"] == 0


def test_a_layer_the_board_has_not_is_refused(tmp_path):
    pcb = _board(tmp_path, _bus(2, 1), {"signal_layers": ["In1.Cu"]})
    with pytest.raises(CheckError, match="In1.Cu"):
        _judges(pcb)


# ------------------------------------------------------------------ escape
def _bga(tmp_path, rows, pitch=1.0, **judge):
    """A 6 x 6 ball part whose left `rows` columns each run to a connector on
    the left: 6 signals a column through the 6 gaps of that side."""
    balls = [(r, c) for r in range(6) for c in range(6)]
    pads = "".join(_pad(f"{'ABCDEF'[r]}{c + 1}", (c - 2.5) * pitch,
                        (r - 2.5) * pitch,
                        f"S{r}_{c}" if c < rows else "GND", size=0.4)
                   for r, c in balls)
    far = "".join(_pad(f"{r}_{c}", 0, (r * rows + c) * 0.5 - 1.5 * rows,
                       f"S{r}_{c}", size=0.2) for r, c in balls if c < rows)
    body = (_fp("U1", 25, 10, cy=(-3, -3, 3, 3), pads=pads)
            + _fp("J1", 5, 10, cy=(-1, -9, 1, 9), pads=far))
    return _judges(_board(tmp_path, body, {"signal_layers": TWO, **judge}))[
        "escape"]


def test_escape_counts_the_whole_tracks_between_the_vias(tmp_path):
    # 1.0 mm balls, 0.35 mm vias: 0.65 mm, one 0.4 mm track a gap. One column
    # is 6 tracks in 5 gaps on two layers; three columns are 18
    e = _bga(tmp_path, 1, via_mm=0.35)
    assert e["verdict"] == "pass" and e["value"] == pytest.approx(0.6)
    assert (e["worst"][0]["part"], e["worst"][0]["side"]) == ("U1", "left")
    e = _bga(tmp_path, 3, via_mm=0.35)
    assert e["verdict"] == "fail" and e["value"] == pytest.approx(1.8)


def test_escape_under_fine_balls_asks_for_the_via(tmp_path):
    e = _bga(tmp_path, 1, pitch=0.5)
    assert e["verdict"] == "unjudged" and "via_mm" in e["why"]


def test_escape_has_nothing_to_judge_without_a_ball_part(tmp_path):
    e = _judges(_board(tmp_path, _bus(4, 1), {"signal_layers": TWO}))[
        "escape"]
    assert e["verdict"] == "pass" and e["why"] == "no BGA"


# ------------------------------------------------------------------- power
def test_power_fails_a_supply_with_no_room_between_the_parts(tmp_path):
    from test_power_corridor import _board as wall
    ok = _judges(wall(tmp_path, 9.0))["power"]
    assert ok["verdict"] == "pass" and ok["value"] == 0
    p = _judges(wall(tmp_path, 2.0, name="tight"))["power"]
    assert p["verdict"] == "fail" and p["value"] == 1
    assert p["worst"][0]["net"] == "VBUS" and p["worst"][0]["value"] > 1


def test_power_counts_the_thinnest_layer_with_tracks():
    from types import SimpleNamespace as NS
    bg = NS(copper_layers=["F.Cu", "In1.Cu", "B.Cu"], stackup=NS(
        copper_thickness={"F.Cu": 0.035, "In1.Cu": 0.0175, "B.Cu": 0.035}))
    cons = {"power": [{"net": "+5V", "current_a": 1.5}]}
    need = check_current.required_width_mm(1.5, 10, 0.035)
    assert need < 1 < 2 * need
    assert pj.no_width_needed(bg, cons) is None     # an inner layer may carry it
    cons["placement"] = {"judge": {"signal_layers": TWO}}
    ok = pj.no_width_needed(bg, cons)
    assert ok["verdict"] == "pass" and f"{need:.2f} mm" in ok["why"]


def test_power_with_an_end_off_the_board_or_no_path_is_unjudged(tmp_path):
    from test_power_corridor import _board as wall
    path = {"net": "VBUS", "from": "J1", "to": "Q7", "current_a": 30}
    lost = wall(tmp_path, 9.0, constraints={"power_paths": [path]})
    assert _judges(lost)["power"]["verdict"] == "unjudged"
    none = wall(tmp_path, 9.0, name="none", constraints={})
    assert _judges(none)["power"]["verdict"] == "unjudged"


def test_power_passes_when_every_declared_supply_fits_a_plain_track(tmp_path):
    # the wall leaves 2 mm: a supply that asks for less than 1 mm fits, and
    # nothing is assumed for one with no current or one that asks for more
    from test_power_corridor import _board as wall

    def power(name, *entries):
        return _judges(wall(tmp_path, 2.0, name=name, constraints={
            "power": list(entries)}))["power"]
    small = {"net": "VBUS", "current_a": 0.5}
    p = power("small", small)
    assert (p["verdict"], p["value"]) == ("pass", 0) and "VBUS" in p["why"]
    assert power("blank", small, {"net": "GND"})["verdict"] == "unjudged"
    assert power("big", small, {"net": "NOWHERE", "current_a": 30})[
        "verdict"] == "unjudged"


# -------------------------------------------------------------------- fast
def test_clashes_shares_crossing_pairs_over_two_layers():
    assert pj.clashes([], ["a", "b"]) == (0, {})
    left, side = pj.clashes([["a", "b"]], ["a", "b"])
    assert left == 0 and side["a"] != side["b"]
    ring = [["a", "b"], ["b", "c"], ["a", "c"]]      # three all crossing
    assert pj.clashes(ring, "abc")[0] == 1


def test_clashes_greedy_agrees_on_a_big_two_sided_case():
    a, b = [f"a{i}" for i in range(9)], [f"b{i}" for i in range(9)]
    left, side = pj.clashes([[x, y] for x in a for y in b], a + b)
    assert left == 0 and {side[n] for n in a} != {side[n] for n in b}


def _pairs(order, judge_extra=None, tmp_path=None, x=35):
    """Three pairs, A B C down J1, in `order` down J2 at x."""
    def pads(names):
        return "".join(
            _pad(f"{n}{leg}", 0, 4 * i + d - 4, f"{n}_{leg}", size=0.3)
            for i, n in enumerate(names) for leg, d in (("P", 0), ("N", .5)))
    cy = (-1, -6, 1, 6)
    body = _fp("J1", 5, 10, cy=cy, pads=pads("ABC")) + \
        _fp("J2", x, 10, cy=cy, pads=pads(order))
    loss = {"db_per_mm": 0.1, "max_db": 5.0, "fixed_db": 1.0,
            **(judge_extra or {})}
    pairs = [{"base": n, "p": f"{n}_P", "n": f"{n}_N",
              "data_rate_mbps": 25000} for n in "ABC"]
    return _judges(_board(tmp_path, body, {"loss": loss},
                          diff_pairs=pairs))["fast"]


def test_fast_passes_straight_pairs_and_works_out_their_loss(tmp_path):
    f = _pairs("ABC", tmp_path=tmp_path)
    assert (f["verdict"], f["clashes"]) == ("pass", 0)
    assert f["value"] == pytest.approx(3.0, abs=0.01)     # 30 mm x 0.1
    assert f["limit"] == 4.0                              # 5 less 1 fixed


def test_fast_fails_a_pair_too_long_for_its_budget(tmp_path):
    f = _pairs("ABC", {"max_db": 3.5}, tmp_path)
    assert f["verdict"] == "fail" and f["clashes"] == 0


def test_fast_fails_on_a_reversed_order_and_names_the_swap(tmp_path):
    f = _pairs("CBA", {"swap_groups": [["A", "B", "C"]]}, tmp_path)
    assert f["verdict"] == "fail" and f["clashes"] == 1
    assert f["better_order"]["clashes"] == 0


def test_fast_without_a_loss_figure_is_unjudged(tmp_path):
    pcb = _board(tmp_path, _bus(2, 1), {}, diff_pairs=[
        {"base": "N", "p": "N0", "n": "N1", "data_rate_mbps": 25000}])
    assert _judges(pcb)["fast"]["verdict"] == "unjudged"


# -------------------------------------------------------------------- heat
def test_a_sink_cools_less_in_slower_air():
    assert pj.scaled(4.0, 400, 400) == 4.0
    assert pj.scaled(4.0, 400, 200) == pytest.approx(4 * 2 ** 0.8)
    assert pj.scaled(4.0, 400, 1600) == pytest.approx(2.0)


@pytest.mark.parametrize("room", [20, 60])
def test_needed_airflow_is_where_the_part_just_meets_its_limit(room):
    lfm = pj.needed_lfm(4.0, 400, 1.0, 10, room)
    assert 10 * (pj.scaled(4.0, 400, lfm) + 1.0) == pytest.approx(room)


def test_no_airflow_is_enough_when_the_rest_already_uses_the_room():
    assert pj.needed_lfm(4.0, 400, 3.0, 10, 30) is None


def _heat(tmp_path, part, judge=AIR):
    body = _fp("U1", 20, 10, cy=(-3, -3, 3, 3), pads=_pad("1", 0, 0, "A"))
    return _judges(_board(tmp_path, body, judge, thermal=[
        {"ref": "U1", "tj_max_c": 95, **part}]))["heat"]


def test_heat_passes_a_cool_part_and_fails_a_hot_one(tmp_path):
    cool, hot = (_heat(tmp_path, {"power_w": p}) for p in (0.1, 5))
    assert cool["verdict"] == "pass" and cool["value"] > 45
    assert hot["verdict"] == "fail" and hot["value"] > 95


SINK = {"power_w": 10, "heatsink": {"theta_sa_c_w": 4.0, "ref_lfm": 400}}


def test_a_sink_that_needs_air_is_unjudged_until_the_air_is_stated(tmp_path):
    h = _heat(tmp_path, SINK)
    assert h["verdict"] == "unjudged" and "LFM" in h["why"]
    h = _heat(tmp_path, SINK, {**AIR, "airflow_lfm": 400})
    assert h["verdict"] == "unjudged" and "airflow_source" in h["why"]


def test_the_airflow_a_pass_rests_on_is_named(tmp_path):
    h = _heat(tmp_path, SINK, {**AIR, "airflow_lfm": 400,
                               "airflow_source": "case fans"})
    assert h["verdict"] == "pass" and h["value"] == 85.0  # 45 + 10 x 4
    assert h["conditions"] == ["400 LFM past U1 (case fans)"]
    h = _heat(tmp_path, SINK, {**AIR, "airflow_lfm": 200,
                               "airflow_source": "case fans"})
    assert h["verdict"] == "fail"


def test_heat_names_a_part_that_is_not_on_the_board(tmp_path):
    pcb = _board(tmp_path, _bus(2, 1), AIR,
                 thermal=[{"ref": "U9", "power_w": 1}])
    h = _judges(pcb)["heat"]
    assert h["verdict"] == "unjudged" and "U9" in h["why"]


# ------------------------------------------------------ legal, and overall
def test_two_parts_on_one_spot_are_illegal(tmp_path):
    body = _fp("R1", 10, 10) + _fp("R2", 10.5, 10)
    assert _judges(_board(tmp_path, body))["legal"]["verdict"] == "fail"


def test_a_board_with_no_decoupling_file_is_not_called_legal(tmp_path):
    pcb = _board(tmp_path, _fp("R1", 10, 10), decoupling=False)
    assert _judges(pcb)["legal"]["verdict"] == "unjudged"
    pcb = _board(tmp_path, _fp("R1", 10, 10))
    assert _judges(pcb)["legal"]["verdict"] == "pass"


def test_the_board_passes_only_when_every_judge_does():
    def of(*v):
        return pj.overall({str(i): {"verdict": x} for i, x in enumerate(v)})
    assert of("pass", "pass") == "pass"
    assert of("pass", "unjudged") == "unjudged"
    assert of("unjudged", "fail") == "fail"


def test_a_board_told_nothing_exits_1_and_says_what_is_missing(tmp_path):
    pcb = _board(tmp_path, _bus(4, 1))
    out = tmp_path / "r.json"
    assert pj.main([str(pcb), "--out", str(out)]) == 1
    r = json.loads(out.read_text())
    assert r["verdict"] == "unjudged"
    assert "signal_layers" in r["judges"]["wiring"]["why"]


# ------------------------------------------- the two parts in series with a pair
def _series(tmp_path, x2, y2, layer="F.Cu", rate=8000, far=("X_P", "X_N"),
            **placement):
    cy = (-0.95, -0.5, 0.95, 0.5)
    caps = "".join(
        _fp(ref, x, y, cy=cy, layer=lay, pads="".join(
            _pad(n, px, 0, net, size=0.5, layers=f'"{lay}"')
            for n, px, net in (("1", -0.5, near), ("2", 0.5, f))))
        for ref, x, y, lay, near, f in (
            ("C1", 10, 10, "F.Cu", "T_P", far[0]),
            ("C2", x2, y2, layer, "T_N", far[1])))
    pcb = _board(tmp_path, caps, diff_pairs=[
        {"p": "T_P", "n": "T_N", "base": "T", "data_rate_mbps": rate},
        {"p": "X_P", "n": "X_N", "base": "X", "data_rate_mbps": rate}],
        placement=placement)
    con = json.loads((tmp_path / "constraints.json").read_text())
    return pj.placelib.PlaceModel(pcb), con


def _apart(*a, **kw):
    vs, facts = pj.placelib.pair_part_violations(*_series(*a, **kw))
    return [(v["kind"], v["severity"]) for v in vs], facts


def test_pair_parts_side_by_side_pass_and_apart_fail(tmp_path):
    vs, facts = _apart(tmp_path, 10, 11.3)
    # both declared pairs name the same two parts: one row, not two
    assert vs == [] and [f["refs"] for f in facts] == [["C1", "C2"]]
    assert _apart(tmp_path, 10, 14)[0] == [("pair_parts_apart", "error")]


def test_pair_parts_limit_is_their_size_plus_the_gap(tmp_path):
    # 1.0 mm wide courtyards + 1.5 mm
    assert _apart(tmp_path, 10, 12.4)[0] == []
    assert len(_apart(tmp_path, 10, 12.6)[0]) == 1
    assert _apart(tmp_path, 10, 12.6, pair_gap_mm=2)[0] == []


def test_a_slow_pair_only_warns_and_a_bias_part_is_no_series_part(tmp_path):
    assert _apart(tmp_path, 10, 14, rate=12)[0] == [
        ("pair_parts_apart", "warning")]
    # both go to ground: terminations, not parts the pair runs through
    assert _apart(tmp_path, 10, 14, far=("GND", "GND")) == ([], [])


def test_pair_parts_on_two_sides_fail(tmp_path):
    assert _apart(tmp_path, 10, 10, layer="B.Cu")[0] == [
        ("pair_parts_apart", "error")]


def test_the_mover_pays_for_pulling_them_apart(tmp_path):
    import place_anneal as pa
    model, con = _series(tmp_path, 10, 11.3)
    clusters, warns = pj.placelib.build_clusters(model, {}, {})
    eng = pa.Engine(model, pa._build_bodies(model, clusters, warns), con, {})
    cid = next(b.cid for b in eng.bodies if b.cluster.anchor == "C2")
    x, y = eng.centers[cid]
    assert eng.rule_total == 0
    eng.set_state(cid, (x, y + 3.7), eng.angles[cid])   # 5 mm, limit 2.5
    assert eng.rule_total == pytest.approx(2.5 * pa.PAIR_W, abs=0.5)
    eng.set_state(cid, (x, y), eng.angles[cid], side="back")
    assert eng.rule_total == pytest.approx(pa.OTHER_SIDE_MM * pa.PAIR_W)
    eng.set_state(cid, (x, y), eng.angles[cid], side="front")
    assert eng.rule_total == pytest.approx(0)

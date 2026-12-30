"""route_detours: a long net gets its short way when the track in it can move,
and the board is left alone when that would cost another net (no KiCad)."""
from __future__ import annotations

import shutil
import sys
import uuid
from pathlib import Path

import pytest
from shapely.geometry import box

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import geom  # noqa: E402
import route_detours as rd  # noqa: E402
import route_finish as rf  # noqa: E402
import route_improve  # noqa: E402
import route_quality as rq  # noqa: E402
import route_spot as rs  # noqa: E402
from test_route_finish import _board, _pad, _seg  # noqa: E402

needs_cc = pytest.mark.skipif(not shutil.which("cc"), reason="no C compiler")
CLEAN = {"violations": [], "counts": {"total": 0}}


def _id(n):
    return str(uuid.UUID(int=n))        # KiCad renames an id that isn't one


def _path(pts, net, first, layer="F.Cu"):
    return "".join(_seg(*a, *b, .2, layer, net, _id(first + i))
                   for i, (a, b) in enumerate(zip(pts, pts[1:])))


def _via(x, y, net, n):
    return (f'  (via (at {x} {y}) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu")'
            f' (net "{net}") (uuid "{_id(n)}"))\n')


def _blocked(tmp_path):
    """SIG goes 60 mm round the board, partly underneath, to join two pads
    12 mm apart: OTH's straight track lies between them and GUARD's two lone
    tracks shut the way past OTH's pads. OTH can go round SIG's pad."""
    return _board(tmp_path, "".join((
        _pad("U1", 10, 15, "SIG"), _pad("U2", 22, 15, "SIG"),
        _pad("R1", 16, 8, "OTH"), _pad("R2", 16, 22, "OTH"),
        _path([(10, 15), (4, 15)], "SIG", 1), _via(4, 15, "SIG", 2),
        _path([(4, 15), (4, 3), (28, 3), (28, 15)], "SIG", 3, "B.Cu"),
        _via(28, 15, "SIG", 6), _path([(28, 15), (22, 15)], "SIG", 7),
        _path([(16, 8), (16, 22)], "OTH", 8),
        _path([(16, .6), (16, 7)], "GUARD", 9),
        _path([(16, 23), (16, 29.4)], "GUARD", 10))))


def _clear(monkeypatch, pcb, drcs=(), **kw):
    left = list(drcs)
    monkeypatch.setattr(rd.kc, "run_drc",
                        lambda *a, **k: left.pop(0) if left else CLEAN)
    return rd.clear_staged(Path("kicad-cli"), pcb, None, None, refill=False,
                           layers="F.Cu", **kw)


def _nets(pcb):
    return rq.score_board(geom.BoardGeom.from_file(pcb), None)["nets"]


@needs_cc
def test_the_track_in_the_short_way_moves_and_the_net_goes_through(
        tmp_path, monkeypatch):
    pcb = _blocked(tmp_path)
    f = _clear(monkeypatch, pcb)
    assert [r["net"] for r in f["cleared"]] == ["SIG"] and f["left"] == []
    row = f["cleared"][0]
    assert row["before_mm"] == pytest.approx(60) and row["after_mm"] < 14
    assert row["moved"] == ["OTH"]
    bg = geom.BoardGeom.from_file(pcb)
    assert rd.findings(bg, None, None) == {}
    assert all(len(rf.net_islands(bg, n)) == 1 for n in ("SIG", "OTH"))
    assert {_id(9), _id(10)} <= {t.uuid for t in bg.tracks_of(net="GUARD")}
    assert not list(tmp_path.glob("predetour_*"))


@needs_cc
def test_a_net_named_to_keep_is_a_wall(tmp_path, monkeypatch):
    pcb = _blocked(tmp_path)
    before = pcb.read_bytes()
    f = _clear(monkeypatch, pcb, keep=("OTH",))
    assert f["cleared"] == [] and f["left"][0]["net"] == "SIG"
    assert f["left"][0]["reason"] == "no box found a short way"
    assert pcb.read_bytes() == before


@needs_cc
def test_a_reroute_kicad_faults_is_put_back(tmp_path, monkeypatch):
    pcb = _blocked(tmp_path)
    before = pcb.read_bytes()
    bad = {"violations": [{"source": "drc", "check": "clearance",
                           "severity": "error"}], "counts": {"total": 1}}
    f = _clear(monkeypatch, pcb, drcs=[CLEAN] + [bad] * 20)
    assert f["cleared"] == [] and f["drc"] == CLEAN
    assert f["left"][0]["reason"].startswith("DRC grew: ")
    assert pcb.read_bytes() == before


def test_no_long_net_reads_no_drc(tmp_path, monkeypatch):
    pcb = _board(tmp_path, _pad("U1", 10, 15, "SIG") + _pad("U2", 22, 15, "SIG")
                 + _path([(10, 15), (22, 15)], "SIG", 1))
    monkeypatch.setattr(rd.kc, "run_drc", lambda *a, **k: pytest.fail("ran"))
    f = rd.clear_staged(Path("kicad-cli"), pcb, None, None)
    assert f == {"tried": 0, "cleared": [], "left": [], "drc": None}


@pytest.mark.parametrize("grades, gain, offered", [
    ({"SIG": None, "OTH": None}, 5.0, True),
    ({"SIG": "warning", "OTH": None}, 5.0, True),
    ({"SIG": "error", "OTH": None}, 5.0, False),        # no better
    ({"SIG": None, "OTH": "warning"}, 5.0, False),      # a neighbour is long
    ({"SIG": None, "OTH": None}, -1.0, False),          # more track in all
])
def test_only_a_try_that_costs_no_other_net_is_offered(
        monkeypatch, grades, gain, offered):
    monkeypatch.setattr(rd, "attempt",
                        lambda *a, **k: {"grades": grades, "gain": gain})
    got = rd.tries(None, None, None, "SIG", 0.1, set(), {},
                   {"SIG": {"severity": "error"}}, float("inf"))
    assert bool(got) is offered and len(got) <= rd.TRIES


def _job(pcb):
    bg = geom.BoardGeom.from_file(pcb)
    rules = rf.board_rules(pcb, bg, min_width=0.127, margin=0.01)
    q = _nets(pcb)
    return bg, rules, q, rd.fixed_nets(pcb, bg, rules, q, rd.CLASSES, ())


@needs_cc
def test_another_long_net_moves_even_where_its_track_leaves_the_box(tmp_path):
    """OTH's track runs out of SIG's box, so alone SIG can't pass it."""
    pcb = _board(tmp_path, "".join((
        _pad("U1", 10, 15, "SIG"), _pad("U2", 22, 15, "SIG"),
        _pad("R1", 16, 10, "OTH"), _pad("R2", 16, 25, "OTH"),
        _path([(10, 15), (4, 15)], "SIG", 1), _via(4, 15, "SIG", 2),
        _path([(4, 15), (4, 3), (28, 3), (28, 15)], "SIG", 3, "B.Cu"),
        _via(28, 15, "SIG", 6), _path([(28, 15), (22, 15)], "SIG", 7),
        _path([(16, 10), (16, 25)], "OTH", 8),
        _path([(16, .6), (16, 9)], "GUARD", 9),
        _path([(16, 26), (16, 29.4)], "GUARD", 10))))
    bg, rules, q, fixed = _job(pcb)

    def one(*mates):
        return rd.attempt(bg, rules, ["F.Cu"], "SIG", 6, 0.1, fixed, q,
                          float("inf"), mates)
    assert one() is None
    t = one("OTH")
    assert t["gain"] > 0 and set(t["grades"]) == {"SIG", "OTH"}
    assert one("ELSEWHERE") is None         # nothing to search it with


@needs_cc
def test_side_by_side_boxes_give_what_one_at_a_time_gives(tmp_path):
    pcb = _blocked(tmp_path)
    bg, rules, q, fixed = _job(pcb)
    one, two = (rd.tries(bg, rules, ["F.Cu"], "SIG", 0.1, fixed, q,
                         rd.findings(bg, None, None), float("inf"), jobs)
                for jobs in (1, 2))
    assert one and one == two


def test_the_whole_board_is_read_again_before_a_reroute_is_kept():
    def side(score, **found):
        return {"drc": CLEAN, "score": score,
                "found": {n: {"severity": s} for n, s in found.items()}}
    was = side(0.5, SIG="error", OTH="warning")
    assert rd.why_not("SIG", was, side(0.6, OTH="warning")) is None
    assert rd.why_not("SIG", was, side(0.6, SIG="error")) == \
        "SIG is still as long"
    assert rd.why_not("SIG", was, side(0.6, FAR="warning")) == "made long: FAR"
    assert rd.why_not("SIG", was, side(0.6, OTH="error")) == "made long: OTH"
    assert "no gain" in rd.why_not("SIG", was, side(0.5))


@needs_cc
@pytest.mark.parametrize("keep, back", [(set(), True), ({"OTH"}, False)])
def test_tighten_takes_out_the_length_a_search_left(tmp_path, keep, back):
    """OTH was pushed to a long way round and nothing is in its old one."""
    pcb = _blocked(tmp_path)
    bg = geom.BoardGeom.from_file(pcb)
    free = {_id(8)}
    sp = rs.Spot(bg, rf.board_rules(pcb, bg), box(2, 5, 26, 25).bounds,
                 ["F.Cu"], 0.1, free, {}, log=lambda s: None)
    sp.grid("OTH")
    pts = [(16, 8), (12, 8), (12, 22), (16, 22)]
    sp.ops["OTH"] = [{"op": "add_track", "start": list(a), "end": list(b),
                      "width": .2, "layer": "F.Cu", "net": "OTH"}
                     for a, b in zip(pts, pts[1:])]
    sp.items["OTH"] = rf.ops_items(sp.ops["OTH"], 0, sp.copper)
    rs.tighten(sp, bg, free, keep, float("inf"))
    if back:
        assert "OTH" not in sp.ops and sp.items["OTH"] == sp.was["OTH"]
    else:
        assert rs._ops_mm(sp.ops["OTH"], 1.5) < 14.1
    assert sp.conflicts() == []


@pytest.mark.parametrize("cleared, swapped", [([{"net": "SIG"}], True),
                                              ([], False)])
def test_improve_clears_long_nets_first_and_swaps_the_board_in(
        tmp_path, monkeypatch, cleared, swapped):
    pcb, seen = _blocked(tmp_path), []
    monkeypatch.setattr(route_improve.env, "find_kicad_cli", lambda: Path("k"))

    def clear(*_a, **kw):
        seen.append(("detours", kw["classes"], kw["keep"]))
        return {"tried": 1, "cleared": cleared, "left": [], "drc": CLEAN}

    def rounds(*_a, **_k):
        seen.append(("rounds",))
        return {"kept_rounds": 0, "drc": CLEAN}
    monkeypatch.setattr(rd, "clear_staged", clear)
    monkeypatch.setattr(route_improve, "improve_staged", rounds)
    monkeypatch.setattr(route_improve.routelib, "swap_in",
                        lambda *a: seen.append(("swap",)))
    argv = ["--pcb", str(pcb), "--keep-net", "OTH"]
    payload, _ = route_improve.run(argv)
    assert seen[:2] == [("detours", ["signal", "high_speed"], ["OTH"]),
                        ("rounds",)]
    assert (("swap",) in seen) is swapped is payload["facts"]["swapped"]
    seen.clear()
    route_improve.run([*argv, "--detour-seconds", "0"])
    assert seen == [("rounds",)]

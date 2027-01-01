"""route_detours: a long net gets its short way when the track in it can move,
and the board is left alone when that would cost another net. KiCad's DRC is
faked; the edits run in its Python (route_edit)."""
from __future__ import annotations

import json
import os
import shutil
import signal
import sys
import uuid
from collections import Counter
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
from test_route_finish import DRU, _board, _pad, _seg  # noqa: E402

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


def _blocked(tmp_path, other="OTH", swap=(), extra="", dru=""):
    """SIG goes 60 mm round the board, partly underneath, to join two pads
    12 mm apart: OTH's straight track lies between them and GUARD's two lone
    tracks shut the way past OTH's pads. OTH can go round SIG's pad."""
    body = "".join((
        _pad("U1", 10, 15, "SIG"), _pad("U2", 22, 15, "SIG"),
        _pad("R1", 16, 8, other), _pad("R2", 16, 22, other),
        _path([(10, 15), (4, 15)], "SIG", 1), _via(4, 15, "SIG", 2),
        _path([(4, 15), (4, 3), (28, 3), (28, 15)], "SIG", 3, "B.Cu"),
        _via(28, 15, "SIG", 6), _path([(28, 15), (22, 15)], "SIG", 7),
        _path([(16, 8), (16, 22)], other, 8),
        _path([(16, .6), (16, 7)], "GUARD", 9),
        _path([(16, 23), (16, 29.4)], "GUARD", 10)))
    if swap:
        assert swap[0] in body
        body = body.replace(*swap)
    pcb = _board(tmp_path, body + extra)
    # the shared board's rules size SIG, and sized copper stays
    pcb.with_suffix(".kicad_dru").write_text(
        DRU[:DRU.index('(rule "aiee_pwr')] + dru, encoding="utf-8")
    return pcb


def _clear(monkeypatch, pcb, drcs=(), **kw):
    left = list(drcs)
    monkeypatch.setattr(rd.kc, "run_drc",
                        lambda *a, **k: left.pop(0) if left else CLEAN)
    return rd.clear_staged(Path("kicad-cli"), pcb, None, None, refill=False,
                           layers="F.Cu", **kw)


def _no_box(monkeypatch):
    """The boxes come after the strips. The net alone finds nothing here."""
    def attempt(bg, rules, layers, net, margin, grid, fixed, *a):
        assert "OTH" in fixed, "a box was searched"
    monkeypatch.setattr(rd, "attempt", attempt)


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
    assert f["left"][0]["reason"] == rd.SHUT
    assert pcb.read_bytes() == before


OTH_TRACK = _path([(16, 8), (16, 22)], "OTH", 8)
RULE = """(rule "x"
\t(constraint %s)
\t(condition "A.NetName == '%s' && A.Type == 'track'")
)
"""


@needs_cc
@pytest.mark.parametrize("board", [
    {"swap": (OTH_TRACK, OTH_TRACK.replace(" (uuid", " (locked yes) (uuid"))},
    {"other": "+3V3"},                                  # a rail, by its name
    {"dru": RULE % ("track_width (min 0.2mm)", "OTH")},
    {"extra": _path([(16, 12), (14, 12)], "OTH", 20)},              # a stub
    {"extra": _path([(16, 9), (18, 9), (18, 13), (16, 13)], "OTH", 20)},
    {"extra": _path([(16, 12), (15.2, 12)], "OTH", 20)
     + _via(15.2, 12, "OTH", 21)},                                  # a test via
], ids=["locked", "rail", "sized", "stub", "loop", "test via"])
def test_copper_that_has_to_stay_is_a_wall(tmp_path, monkeypatch, board):
    pcb = _blocked(tmp_path, **board)
    before = pcb.read_bytes()
    f = _clear(monkeypatch, pcb)
    assert f["cleared"] == [] and pcb.read_bytes() == before
    assert f["left"][0]["reason"] == rd.SHUT


@needs_cc
@pytest.mark.parametrize("board, why", [
    ({"dru": RULE % ("track_width (min 0.2mm)", "SIG")}, "a rule sets"),
    ({"extra": _path([(6, 15), (6, 18)], "SIG", 20)}, "a stub")])
def test_the_long_net_stays_too_when_its_copper_has_to(
        tmp_path, monkeypatch, board, why):
    pcb = _blocked(tmp_path, **board)
    before = pcb.read_bytes()
    f = _clear(monkeypatch, pcb)
    assert f["cleared"] == [] and why in f["left"][0]["reason"]
    assert pcb.read_bytes() == before
    if "stub" in why:
        f = _clear(monkeypatch, pcb, free=("SIG",))
        assert [r["net"] for r in f["cleared"]] == ["SIG"]


def _dead_branch(x, y, net, n):
    """3 mm of track to a via with 0.05 mm of track in its pad underneath."""
    return (_path([(x, y), (x, y + 3)], net, n) + _via(x, y + 3, net, n + 1)
            + _path([(x, y + 3), (x, y + 3.05)], net, n + 2, "B.Cu"))


@needs_cc
def test_a_dead_branch_that_ends_in_a_via_holds_no_net(tmp_path, monkeypatch):
    """AUX_RON and ETS_TH_B on the half-bridge, TAP_R and VREF on the core:
    the nub made the via look used, and the net then "stayed"."""
    pcb = _blocked(tmp_path, extra=_dead_branch(6, 15, "SIG", 20))
    f = _clear(monkeypatch, pcb)
    assert [r["net"] for r in f["cleared"]] == ["SIG"] and not f["left"]
    bg = geom.BoardGeom.from_file(pcb)
    assert {_id(20), _id(21), _id(22)}.isdisjoint(
        x.uuid for x in [*bg.tracks_of(), *bg.vias_of()])
    assert rd.spare_on(pcb, bg)("SIG") == pytest.approx(0, abs=.01)


@pytest.mark.parametrize("extra, spare", [
    (_dead_branch(6, 15, "SIG", 20), 0),
    (_dead_branch(6, 15, "SIG", 20)
     + _path([(8, 15), (8, 17)], "SIG", 30), 2),    # a stub of its own
    (_dead_branch(6, 15, "SIG", 20).replace(
        " (uuid", " (locked yes) (uuid"), float("inf")),
    # a second via in line with the branch, and the route joined halfway up
    (_path([(6, 15), (6, 17)], "SIG", 20) + _via(6, 17, "SIG", 30)
     + _path([(6, 17), (8, 17)], "SIG", 31, "B.Cu") + _via(8, 17, "SIG", 40)
     + _path([(8, 17), (8, 17.05)], "SIG", 41), 0),
], ids=["dead branch", "and a stub", "locked", "two vias"])
def test_spare_on_leaves_out_dead_branches_only(tmp_path, extra, spare):
    pcb = _blocked(tmp_path, extra=extra)
    bg = geom.BoardGeom.from_file(pcb)
    assert rd.spare_mm(bg, "SIG") == float("inf")
    assert rd.spare_on(pcb, bg)("SIG") == pytest.approx(spare, abs=.01)


def test_what_fixed_nets_keeps_and_why(tmp_path, monkeypatch):
    pcb = _blocked(tmp_path)
    bg = geom.BoardGeom.from_file(pcb)
    rules = rf.board_rules(pcb, bg, min_width=0.127, margin=0.01)
    q = _nets(pcb)

    def why(net="OTH", keep=(), layers=("F.Cu",), **facts):
        return rd.fixed_nets(pcb, bg, rules, {**q, net: {**q[net], **facts}},
                             rd.CLASSES, keep, layers).get(net)
    assert why() is None and why("GUARD") == "it has no shortest route"
    assert why(keep=("OTH",)).startswith("named to keep")
    assert why(**{"class": "power"}) == "its class stays"
    assert why(group="BUS") == "its length is matched"
    pcb.with_suffix(".kicad_dru").write_text(
        DRU[:DRU.index('(rule "aiee_pwr')]
        + '(rule "x"\n\t(layer "B.Cu")\n\t(constraint disallow track)\n'
          "\t(condition \"A.NetName == 'OTH'\")\n)\n", encoding="utf-8")
    rules = rf.board_rules(pcb, bg, min_width=0.127, margin=0.01)
    assert why() is None and why(layers=["F.Cu", "B.Cu"]) == \
        "a rule keeps it off a layer"
    monkeypatch.setattr(rf, "pour_nets", lambda *_: {"OTH"})
    assert why() == "it has a pour"
    monkeypatch.setattr(rf, "pour_nets", lambda *_: set())
    monkeypatch.setattr(rf, "pair_nets", lambda *_: {"OTH"})
    assert why() == "it is half of a pair"


@pytest.mark.parametrize("body, spare", [
    (_path([(10, 10), (20, 10)], "SIG", 1), 0),
    # two layers, a joint in mid-track and one off centre in a via
    (_path([(10, 10), (15, 10)], "SIG", 1) + _via(15, 10, "SIG", 5)
     + _path([(15.1, 10.1), (20, 10.1)], "SIG", 6, "B.Cu")
     + _via(20, 10, "SIG", 7), 0),
    (_path([(10, 10), (20, 10)], "SIG", 1)
     + _path([(15, 10), (15, 13)], "SIG", 5), 3),
    (_path([(10, 10), (20, 10)], "SIG", 1)
     + _path([(12, 10), (12, 13), (14, 13), (14, 10)], "SIG", 5), 10),
    (_path([(10, 10), (20, 10)], "SIG", 1) + _via(15, 10, "SIG", 5)
     + _via(18, 10, "SIG", 6) + _path([(15, 10), (18, 10)], "SIG", 7, "B.Cu"),
     float("inf")),
    (_path([(10, 10), (20, 10)], "SIG", 1)
     + _path([(15, 10), (15, 13)], "SIG", 5) + _via(15, 13, "SIG", 7),
     float("inf")),
    (_path([(10, 10), (20, 10)], "SIG", 1) + _via(10, 10, "SIG", 7),
     float("inf")),
    (_path([(10, 10), (15, 10), (20, 10)], "SIG", 1) + _via(15, 10, "SIG", 7),
     float("inf")),
    (_path([(10, 10), (15, 10)], "SIG", 1) + _via(15, 10, "SIG", 5)
     + _via(15, 10.3, "SIG", 6)
     + _path([(15, 10), (15, 17), (20, 17)], "SIG", 7, "B.Cu")
     + _via(20, 17, "SIG", 11) + _path([(20, 17), (20, 10)], "SIG", 12),
     float("inf")),
], ids=["straight", "via", "stub", "loop", "loop over two layers", "test via",
        "test via in a pad", "test via in a track", "doubled via"])
def test_spare_mm_is_the_track_that_joins_no_pads(tmp_path, body, spare):
    pcb = _board(tmp_path, _pad("U1", 10, 10, "SIG", .6)
                 + _pad("U2", 20, 10, "SIG", .6) + body)
    assert rd.spare_mm(geom.BoardGeom.from_file(pcb), "SIG") == \
        pytest.approx(spare, abs=0.01)


@needs_cc
@pytest.mark.parametrize("wide_mm, width", [(8, 0.5), (3, 0.2)])
def test_a_moved_neighbour_keeps_the_width_most_of_it_has(
        tmp_path, monkeypatch, wide_mm, width):
    """A short wide piece at a pin must not set the width of the rest."""
    y = 10 + wide_mm
    pcb = _blocked(tmp_path, swap=(OTH_TRACK, "".join((
        _path([(16, 8), (16, 10)], "OTH", 8),
        _path([(16, 10), (16, y)], "OTH", 20).replace("width 0.2", "width 0.5"),
        _path([(16, y), (16, 20), (16, 22)], "OTH", 21)))))
    monkeypatch.setattr(rd, "PUSH", ())     # a strip moves only a piece
    f = _clear(monkeypatch, pcb)
    assert f["cleared"][0]["moved"] == ["OTH"]
    laid = [t for t in geom.BoardGeom.from_file(pcb).tracks_of(net="OTH")
            if t.uuid not in (_id(8), _id(22))]
    assert laid and {t.width for t in laid} == {width}


@needs_cc
def test_a_moved_via_keeps_its_size(tmp_path):
    big = _via(16, 12, "OTH", 20).replace("0.6", "0.8").replace("0.3", "0.4")
    pcb = _blocked(tmp_path, extra=big)
    bg = geom.BoardGeom.from_file(pcb)
    rules = rf.board_rules(pcb, bg)
    every = {it.uuid for it in [*bg.tracks_of(), *bg.vias_of()]}
    for same, size in ((True, (0.8, 0.4)), (False, rules.via_floor)):
        sp = rs.Spot(bg, rules, (2, 2, 28, 28), ["F.Cu", "B.Cu"], 0.1, every,
                     {}, same=same)
        assert sp.via("OTH") == sp.grid("OTH")[0].via == size
        assert sp.via("GUARD") == rules.via_floor


@needs_cc
def test_the_zones_are_filled_again_before_a_verdict(tmp_path, monkeypatch):
    pcb, calls = _blocked(tmp_path), []
    monkeypatch.setattr(rd.kc, "run_drc", lambda *a, **k: calls.append(
        k.get("refill", False)) or CLEAN)
    rd.clear_staged(Path("k"), pcb, None, None, refill=True, layers="F.Cu")
    assert calls == [True, False, True, False]


def test_a_plane_with_track_on_it_is_named(tmp_path):
    pcb = _board(tmp_path, _seg(4, 4, 14, 4, 0.2, "In1.Cu", "SIG"))
    pcb.write_text(pcb.read_text(encoding="utf-8").replace(
        '(2 "B.Cu" signal)',
        '(4 "In1.Cu" power) (6 "In2.Cu" power) (2 "B.Cu" signal)'),
        encoding="utf-8")
    bg = geom.BoardGeom.from_file(pcb)
    assert rd.tracked_planes(bg, "auto") == {"In1.Cu": 10.0}
    assert rd.tracked_planes(bg, ",".join(bg.copper_layers)) == {}


def _walled(tmp_path):
    """SIG as in _blocked, OTH kept, and walls on both sides that leave only
    the way it has. In1.Cu and In2.Cu are typed power, and In1.Cu has a track
    on it."""
    pcb = _blocked(tmp_path, extra=(
        _path([(16, 4), (16, 29.4)], "GUARD", 20, "B.Cu")
        + _path([(5, 5), (27, 5)], "GUARD", 21, "B.Cu")
        + _path([(5, 5), (27, 5)], "GUARD", 22)
        + _path([(2, 28), (8, 28)], "GUARD", 23, "In1.Cu")))
    pcb.write_text(pcb.read_text(encoding="utf-8").replace(
        '(2 "B.Cu" signal)',
        '(4 "In1.Cu" power) (6 "In2.Cu" power) (2 "B.Cu" signal)'),
        encoding="utf-8")
    return pcb


@needs_cc
@pytest.mark.parametrize("planes, after, layers, opened", [
    ([], {}, "auto", True),
    (None, {}, "auto", False),
    ([{"net": "GND", "layer": "In1.Cu"}], {}, "auto", False),
    ([], {("CLK", "corridor_void"): 1}, "auto", False),
    ([], {}, "F.Cu,B.Cu", False),
], ids=["free", "no list", "a named plane", "cuts a return path",
        "layers named"])
def test_an_inner_power_layer_with_track_is_opened_when_nothing_else_helps(
        tmp_path, monkeypatch, planes, after, layers, opened):
    pcb = _walled(tmp_path)
    was = pcb.read_bytes()
    monkeypatch.setattr(rd.kc, "run_drc", lambda *a, **k: CLEAN)
    said = iter([Counter()] + [Counter(after)] * 20)
    monkeypatch.setattr(rd, "returns", lambda *a: next(said))
    f = rd.clear_staged(Path("k"), pcb, None if planes is None
                        else {"planes": planes}, None, refill=False,
                        keep=["OTH"], jobs=1, layers=layers)
    if opened:
        row, = f["cleared"]
        assert row["net"] == "SIG" and row["after_mm"] < 14
        assert row["opened"] == ["In1.Cu"] and row["moved"] == []
        assert 6 < f["layers_opened"]["In1.Cu"] < 20
        assert "layers_left_out" not in f
    else:
        assert f["cleared"] == [] and pcb.read_bytes() == was
        reason = f["left"][0]["reason"]
        assert reason.startswith(rd.CUTS) == bool(after), reason


def test_an_error_has_had_every_quick_search_before_a_warning_has_one(
        tmp_path, monkeypatch):
    asked, long = [], {"net_class": "signal", "length_mm": 40, "ideal_mm": 9}
    monkeypatch.setattr(rd.kc, "run_drc", lambda *a, **k: CLEAN)
    monkeypatch.setattr(rd, "shut", lambda *a: False)
    monkeypatch.setattr(rd, "returns", lambda *a: Counter())
    monkeypatch.setattr(rd, "findings", lambda *a: {
        "OTH": {**long, "severity": "warning"},
        "SIG": {**long, "severity": "error"}})
    monkeypatch.setattr(rd, "tries", lambda bg, rules, layers, net, grid, *a:
                        asked.append((net, a[-2], len(layers))) or ([], "none"))
    rd.clear_staged(Path("k"), _walled(tmp_path), {"planes": []}, None,
                    refill=False)
    each = [x for x in asked if x[1] != rd.BOX]
    assert asked[:len(each)] == each        # the boxes come last
    twice = [(k, n) for k in (rd.ALONE, rd.STRIP) for n in (2, 3)
             for _ in rd.GRIDS]
    assert each == [("SIG", *x) for x in twice] + [
        ("OTH", *x) for x in twice if x[1] == 2]


def test_a_plane_is_not_cut_for_a_warning(tmp_path, monkeypatch):
    pcb, on = _walled(tmp_path), []
    monkeypatch.setattr(rd.kc, "run_drc", lambda *a, **k: CLEAN)
    monkeypatch.setattr(rd, "shut", lambda *a: False)
    monkeypatch.setattr(rd, "tries", lambda bg, rules, layers, *a: on.append(
        tuple(layers)) or ([], "none"))
    monkeypatch.setattr(rd, "returns", lambda *a: Counter())
    found = rd.findings

    def clear(severity):
        monkeypatch.setattr(rd, "findings", lambda *a: {
            n: {**v, "severity": severity} for n, v in found(*a).items()})
        on.clear()
        rd.clear_staged(Path("k"), pcb, {"planes": []}, None, refill=False)
        return set(on)
    assert clear("warning") == {("F.Cu", "B.Cu")}
    assert clear("error") == {("F.Cu", "B.Cu"), ("F.Cu", "In1.Cu", "B.Cu")}


def test_returns_counts_an_error_twice(tmp_path, monkeypatch):
    v = [{"net": "A", "kind": "k", "severity": "error"},
         {"net": "B", "kind": "k", "severity": "warning"}]
    monkeypatch.setattr(rd.check_return_path, "run",
                        lambda argv: ({"violations": v}, None))
    now = rd.returns(tmp_path / "b.kicad_pcb", None)
    v[0] = {**v[0], "severity": "warning"}
    assert not rd.returns(tmp_path / "b.kicad_pcb", None) - now
    assert now == {("A", "k"): 2, ("B", "k"): 1}
    assert not list(tmp_path.iterdir())


@needs_cc
def test_a_whole_net_is_laid_again_with_its_neighbours_held_still(
        tmp_path, monkeypatch):
    """Without GUARD's tracks there is a way round OTH, so OTH stays put."""
    pcb = _blocked(tmp_path, swap=(_path([(16, .6), (16, 7)], "GUARD", 9), ""))
    monkeypatch.setattr(rd, "PUSH", ())     # no strips
    monkeypatch.setattr(rd, "MARGINS", rd.MARGINS[-1:])
    monkeypatch.setattr(rd, "attempt", lambda *a, _f=rd.attempt, **k: _f(
        *a, **k) if set(a[6]) >= {"OTH", "GUARD"} else None)
    f = _clear(monkeypatch, pcb, jobs=1)
    row, = f["cleared"]
    assert row["moved"] == [] and row["after_mm"] < 35
    bg = geom.BoardGeom.from_file(pcb)
    assert [t.uuid for t in bg.tracks_of(net="OTH")] == [_id(8)]


@needs_cc
def test_a_dry_run_leaves_the_board(tmp_path, monkeypatch):
    pcb = _blocked(tmp_path)
    before = pcb.read_bytes()
    monkeypatch.setattr(rd.kc, "run_drc", lambda *a, **k: CLEAN)
    argv = ["--pcb", str(pcb), "--layers", "F.Cu", "--jobs", "1"]
    f = rd.run([*argv, "--dry-run"])[0]["facts"]
    assert f["cleared"] and not f["swapped"] and pcb.read_bytes() == before
    f = rd.run(argv)[0]["facts"]
    assert f["cleared"] and f["swapped"] and pcb.read_bytes() != before


@pytest.mark.parametrize("how", ["killed", "no compiler"])
def test_a_search_that_cannot_run_is_reported_and_ends(
        tmp_path, monkeypatch, how):
    """A Pool would wait for ever for the killed worker."""
    def attempt(*_a, **_k):
        if how == "killed":
            os.kill(os.getpid(), signal.SIGKILL)
        raise FileNotFoundError("cc")
    pcb = _blocked(tmp_path)
    before = pcb.read_bytes()
    monkeypatch.setattr(rd, "attempt", attempt)
    monkeypatch.setattr(rd, "squeeze", attempt)
    f = _clear(monkeypatch, pcb, jobs=2)
    assert f["cleared"] == [] and pcb.read_bytes() == before
    assert f["left"][0]["reason"].startswith(
        "BrokenProcessPool" if how == "killed" else "FileNotFoundError")


def test_a_search_cut_short_says_so(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(rd.time, "monotonic", lambda: clock[0])

    def attempt(*_a, **_k):
        clock[0] += rd.TRY_S + 1
    monkeypatch.setattr(rd, "attempt", attempt)

    def why(deadline):
        clock[0] = 0.0
        return rd.tries(None, None, None, "SIG", 0.1, {}, {},
                        {"SIG": {"severity": "error"}}, deadline)
    assert why(1e6) == ([], f"4 of 4 boxes ran past {rd.TRY_S:g} s")
    assert why(50.0) == ([], "out of time")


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


@needs_cc
@pytest.mark.parametrize("mended", [True, False])
def test_a_pad_a_reroute_starves_keeps_its_spokes_in_the_next_search(
        tmp_path, monkeypatch, mended):
    """C334 on the switch board: LED5_1's short way took one of its ground
    pad's two spokes. Searched again with the pad named, it went round."""
    bad = {"counts": {"total": 1}, "violations": [{
        "source": "drc", "check": "starved_thermal", "severity": "error",
        "net": "GND", "msg": "Thermal relief connection to zone incomplete "
        "(layer F.Cu; zone min spoke count 2; actual 1)", "items": [
            {"msg": "Zone [GND] on F.Cu, priority 0", "uuid": _id(90)},
            {"msg": "Pad 2 [GND] of C334 on F.Cu", "uuid": _id(91)}]}]}
    asked, real = [], rd.tries

    def tries(*a):
        found, why = real(*a)
        if found:
            asked.append(a[-1])
        return found[:1], why
    monkeypatch.setattr(rd, "tries", tries)
    f = _clear(monkeypatch, _blocked(tmp_path),
               drcs=[CLEAN] + [bad] * (1 if mended else 99))
    assert asked[:2] == [set(), {("C334", "2", "F.Cu")}]
    if mended:
        assert [r["net"] for r in f["cleared"]] == ["SIG"]
        assert len(asked) == 2
    else:               # the same pad again: no third search of that kind
        assert "starved_thermal" in f["left"][0]["reason"]
        assert len(asked) == 5          # one more, then the 3 other kinds


RAIL = {"power": [{"net": "OTH", "current_a": 1.0}]}


@needs_cc
@pytest.mark.parametrize("net, cleared", [("OTH", True), ("GUARD", False)])
def test_a_tail_a_moved_neighbour_leaves_is_cut_off(
        tmp_path, monkeypatch, net, cleared):
    """GUARD did not move, so its loose end is not the reroute's to cut."""
    pcb, real = _blocked(tmp_path), rd.tries
    before = pcb.read_bytes()
    y = {"OTH": 22, "GUARD": 29.4}[net]
    tail = {"op": "add_track", "net": net, "layer": "F.Cu", "width": .25,
            "start": [16, y], "end": [18.5, y]}

    def tries(*a):
        found, why = real(*a)
        return [{**t, "ops": [*t["ops"], tail]} for t in found], why

    def drc(_cli, board, **_k):
        loose = any(max(x for x, _ in t.shape.coords) > 18.4 for t in
                    geom.BoardGeom.from_file(board).tracks_of(net=net)
                    if min(y for _, y in t.shape.coords) > 21.9)
        found = [{"source": "drc", "check": "track_dangling", "net": net,
                  "severity": "warning"}] * loose
        return {"violations": found, "counts": {"total": len(found)}}
    monkeypatch.setattr(rd, "tries", tries)
    monkeypatch.setattr(rd.kc, "run_drc", drc)
    f = rd.clear_staged(Path("kicad-cli"), pcb, None, None, refill=False,
                        layers="F.Cu")
    assert bool(f["cleared"]) is cleared
    if not cleared:
        assert "track_dangling" in f["left"][0]["reason"]
        assert pcb.read_bytes() == before


def _current(monkeypatch, *runs):
    """check_current answers each of these in turn, the last one for ever.
    clear_staged reads the first in a process of its own, beside the search."""
    left, seen = list(runs), []

    def run(argv):
        if (Path(argv[1]).parent / "first_currents").is_dir() \
                and len(left) == len(runs) > 1:
            left.pop(0)
        seen.append(json.loads(Path(argv[3]).read_text(encoding="utf-8")))
        got = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(got, Exception):
            raise got
        return {"violations": [], **got}, None
    monkeypatch.setattr(rd.check_current, "run", run)
    return seen


def _neck(mm, net="OTH", severity="error"):
    return {"net": net, "severity": severity, "kind": "pour_neckdown",
            "neck_mm": mm, "required_mm": 2.0}


@needs_cc
@pytest.mark.parametrize("after, cleared", [
    ([_neck(1.0)], True), ([_neck(1.0), _neck(1.9)], False),
    ([_neck(.5)], False), ([_neck(1.0), _neck(.5, "P", "warning")], True),
    ([_neck(1.0), _neck(1.5, "P")], False)],
    ids=["same", "one more", "narrower", "a warning", "another net"])
def test_a_reroute_that_leaves_a_net_too_little_copper_is_put_back(
        tmp_path, monkeypatch, after, cleared):
    """DRC is clean each time: only check_current sees a pour cut narrow."""
    pcb = _blocked(tmp_path)
    before = pcb.read_bytes()
    _current(monkeypatch, {"violations": [_neck(1.0)]}, {"violations": after})
    monkeypatch.setattr(rd.kc, "run_drc", lambda *a, **k: CLEAN)
    # GUARD holds the entry: a net with one is a rail, and OTH has to move
    cons = {"power": [{"net": "GUARD", "current_a": 1.0}]}
    f = rd.clear_staged(Path("kicad-cli"), pcb, cons, None, refill=False,
                        layers="F.Cu")
    assert bool(f["cleared"]) is cleared is (pcb.read_bytes() != before)
    if not cleared:
        assert f["left"][0]["reason"].startswith("too little copper for")
    assert not list(tmp_path.glob("constraints_*"))


@needs_cc
@pytest.mark.parametrize("bad, stay", [
    ("", ["SIG", "SIH", "SIJ"]), ("SIG", ["SIH", "SIJ"]),
    ("SIH", ["SIG", "SIJ"]), ("SIJ", ["SIG", "SIH"])])
def test_only_the_reroute_that_starves_a_rail_is_undone(
        tmp_path, monkeypatch, bad, stay):
    """Three nets with a long way round and nothing in the short one. The
    currents are read once when all is well."""
    pcb = _blocked(tmp_path, extra="".join(
        _pad(f"U{y}", 40, y, net) + _pad(f"V{y}", 52, y, net) + _path(
            [(40, y), (40, y + 9), (52, y + 9), (52, y)], net, 40 + y)
        for y, net in ((2, "SIH"), (15, "SIJ"))))
    pcb.write_text(pcb.read_text(encoding="utf-8").replace(
        "(end 30.0 30.0)", "(end 60 30)"), encoding="utf-8")
    monkeypatch.setattr(rd.kc, "run_drc", lambda *a, **k: CLEAN)
    now, read = _nets, []

    def currents(board, cons):
        short = bad and now(board)[bad]["length_mm"] < 20
        read.append(short)
        return ({("P", "pour_neckdown"): (1, .5)} if short else {}), {}
    monkeypatch.setattr(rd, "currents", currents)
    cons = {"power": [{"net": "GUARD", "current_a": 1.0}]}
    f = rd.clear_staged(Path("kicad-cli"), pcb, cons, None, refill=False,
                        layers="F.Cu")
    assert sorted(r["net"] for r in f["cleared"]) == stay
    assert sorted(n for n in ("SIG", "SIH", "SIJ")
                  if now(pcb)[n]["length_mm"] < 20) == stay
    assert [r["net"] for r in f["left"]] == [bad] * bool(bad)
    if bad:
        assert f["left"][0]["reason"] == rd.THIN + "P"
    else:
        assert read == [""]     # the board as it was is another process's
    assert not list(tmp_path.glob("detours_*"))


@pytest.mark.parametrize("dies", [False, True])
def test_the_first_reading_of_the_currents_is_of_the_board_as_it_was(
        tmp_path, monkeypatch, dies):
    pcb = _blocked(tmp_path)
    was, parent = pcb.read_bytes(), os.getpid()

    def currents(board, cons):
        if dies and os.getpid() != parent:
            os._exit(9)
        return {"as it was": board.read_bytes() == was}, {}
    monkeypatch.setattr(rd, "currents", currents)
    with rd.first_currents(pcb, RAIL) as first:
        pcb.write_bytes(b"rerouted")
        assert first() == ({"as it was": True}, {})
    assert not (tmp_path / "first_currents").exists()
    with rd.first_currents(pcb, None) as first:
        assert first() == ({}, {})


def test_currents_drops_only_the_entry_it_cannot_read(tmp_path, monkeypatch):
    bad = rd.CheckError("power entry 'BAD' without \"current_a\"")
    cons = {"power": [{"net": "BAD"}, *RAIL["power"]], "x": 1}
    pcb = tmp_path / "b.kicad_pcb"
    seen = _current(monkeypatch, bad, {
        "violations": [_neck(1.0)], "timed_out_nets": ["GND"]})
    found, unread = rd.currents(pcb, cons)
    assert found == {("OTH", "pour_neckdown"): (1, .5)}
    assert seen == [cons, {**RAIL, "x": 1}] and set(unread) == {"BAD", "GND"}
    # no net named in the message: nothing it would say can be trusted
    _current(monkeypatch, rd.CheckError("no stackup"))
    assert rd.currents(pcb, RAIL) == ({}, {"OTH": "no stackup"})
    assert rd.currents(pcb, None) == ({}, {})


def test_thinner_reads_how_bad_and_what_was_judged():
    key, late = ("R", "undersized_track"), {"R": "ran out of time"}
    was = {key: (3, .5)}
    assert rd.thinner((was, {}), ({key: (1, .1)}, {})) == {"R"}
    assert rd.thinner((was, {}), ({key: (1, .5)}, {})) == set()
    assert rd.thinner((was, {}), ({}, late)) == {"R"}
    assert rd.thinner(({}, late), (was, {})) == set()


@needs_cc
def test_a_net_cleared_along_with_another_is_not_looked_up_when_time_runs_out(
        tmp_path, monkeypatch):
    """SIH, long too, goes through in SIG's box; then the time is up."""
    pcb = _blocked(tmp_path, extra="".join((
        _pad("U3", 10, 17, "SIH"), _pad("U4", 22, 17, "SIH"),
        _path([(10, 17), (5, 17)], "SIH", 41), _via(5, 17, "SIH", 42),
        _path([(5, 17), (5, 28), (27, 28), (27, 17)], "SIH", 43, "B.Cu"),
        _via(27, 17, "SIH", 46), _path([(27, 17), (22, 17)], "SIH", 47))))
    monkeypatch.setattr(rd, "PUSH", ())     # a strip takes SIG alone
    late, now, real = [0.0], rd.time.monotonic, rd.tries

    def tries(*a):
        found = real(*a)
        late[0] = 1e6 if found[0] else 0.0
        return found
    monkeypatch.setattr(rd, "tries", tries)
    monkeypatch.setattr(rd.time, "monotonic", lambda: now() + late[0])
    f = _clear(monkeypatch, pcb)
    assert [r["net"] for r in f["cleared"]] == ["SIG"] and f["left"] == []
    assert "SIH" in f["cleared"][0]["moved"]


@needs_cc
@pytest.mark.parametrize("check, tried", [("clearance", False),
                                          ("lib_footprint_issues", True)])
def test_nothing_is_tried_when_kicads_list_is_full(
        tmp_path, monkeypatch, check, tried):
    pcb = _blocked(tmp_path)
    full = {"violations": [{"source": "drc", "check": check, "net": "X",
                            "severity": "warning"}] * 199,
            "counts": {"total": 199}}
    if not tried:
        monkeypatch.setattr(rd, "tries", lambda *a: pytest.fail("searched"))
    f = _clear(monkeypatch, pcb, drcs=[full] * 20)
    assert bool(f["cleared"]) is tried
    if not tried:
        assert f["left"][0]["reason"] == "KiCad stopped counting: drc:clearance"


@pytest.mark.parametrize("script", [rd, route_improve])
@pytest.mark.parametrize("flag", ["--keep-net", "--free-net"])
def test_a_misspelled_net_is_an_error(tmp_path, monkeypatch, script, flag):
    monkeypatch.setattr(rd.env, "find_kicad_cli", lambda: Path("k"))
    with pytest.raises(rd.CheckError, match="not on the board: SGI"):
        script.run(["--pcb", str(_blocked(tmp_path)), flag, "SGI"])


@needs_cc
def test_what_kicad_said_of_a_strip_outlasts_the_boxes_that_found_none(
        tmp_path, monkeypatch):
    pcb = _blocked(tmp_path)
    monkeypatch.setattr(rd, "attempt", lambda *a: None)
    monkeypatch.setattr(rd, "why_not", lambda *a: "KiCad said no")
    f = _clear(monkeypatch, pcb)
    (row,) = f["left"]
    assert row["reason"] == "KiCad said no" and "judged" not in row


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
    got, _why = rd.tries(None, None, None, "SIG", 0.1, {}, {},
                         {"SIG": {"severity": "error"}}, float("inf"))
    assert bool(got) is offered and len(got) <= rd.TRIES


@needs_cc
def test_a_strip_moves_only_the_piece_beside_the_new_way(tmp_path, monkeypatch):
    """OTH's track is 14 mm; what lies over REACH from SIG's way stays."""
    pcb = _blocked(tmp_path)
    _no_box(monkeypatch)
    f = _clear(monkeypatch, pcb)
    assert [r["net"] for r in f["cleared"]] == ["SIG"] and not f["left"]
    assert f["cleared"][0]["moved"] == ["OTH"]
    bg = geom.BoardGeom.from_file(pcb)
    assert len(rf.net_islands(bg, "OTH")) == len(rf.net_islands(bg, "SIG")) == 1
    kept = [t for t in bg.tracks_of(net="OTH")
            if {x for x, _ in t.shape.coords} == {16.0}]
    way = [t.shape for t in bg.tracks_of(net="SIG")]
    ends = sorted(y for t in kept for _, y in t.shape.coords)
    assert ends[0] == 8 and ends[-1] == 22
    assert all(min(w.distance(t.shape) for w in way) > 0 for t in kept)
    assert sum(t.length for t in kept) > 8              # of the 14


@needs_cc
def test_a_strip_lays_a_piece_at_the_width_most_of_its_net_has(
        tmp_path, monkeypatch):
    """OTH is 0.5 mm wide but for the piece in SIG's way."""
    pcb = _blocked(tmp_path, swap=(
        _path([(16, 8), (16, 22)], "OTH", 8),
        _seg(16, 8, 16, 13.4, .5, "F.Cu", "OTH", _id(8))
        + _seg(16, 13.4, 16, 16, .2, "F.Cu", "OTH", _id(20))
        + _seg(16, 16, 16, 22, .5, "F.Cu", "OTH", _id(21))))
    _no_box(monkeypatch)
    f = _clear(monkeypatch, pcb)
    assert f["cleared"][0]["moved"] == ["OTH"]
    bg = geom.BoardGeom.from_file(pcb)
    thin = sum(t.length for t in bg.tracks_of(net="OTH") if t.width < .5)
    assert thin <= 2.6                                  # no more than it had


def test_a_piece_with_no_via_in_it_gets_its_nets_via_size(tmp_path):
    pcb = _blocked(tmp_path, extra=_via(16, 22, "OTH", 30).replace(
        "size 0.6", "size 1.0").replace("drill 0.3", "drill 0.5"))
    bg = geom.BoardGeom.from_file(pcb)

    def via(same):
        return rs.Spot(bg, rf.board_rules(pcb, bg), (2, 2, 28, 28), ["F.Cu"],
                       0.1, {_id(8)}, {}, log=lambda s: None,
                       same=same).via("OTH")
    assert via(True) == (1.0, 0.5)
    assert via(False) == rf.board_rules(pcb, bg).via_floor


@needs_cc
def test_a_stub_a_reroute_leaves_puts_it_back_when_kicad_is_told_to_ignore_it(
        tmp_path, monkeypatch):
    """KiCad's report stays clean: the project ignores its dangling checks."""
    pcb = _blocked(tmp_path)
    was = pcb.read_text(encoding="utf-8")
    ops = rd.strip_ops

    def stub(*a):
        return [*ops(*a), {"op": "add_track", "start": [16, 22],
                           "end": [16, 24], "width": .2, "layer": "B.Cu",
                           "net": "OTH"},
                {"op": "add_via", "at": [16, 22], "size": .6, "drill": .3,
                 "net": "OTH"}]
    monkeypatch.setattr(rd, "strip_ops", stub)
    monkeypatch.setattr(rd, "attempt", lambda *a, **k: None)
    f = _clear(monkeypatch, pcb)
    assert f["cleared"] == [] and f["left"][0]["reason"] == rd.STUB + "OTH"
    assert pcb.read_text(encoding="utf-8") == was


@needs_cc
def test_a_neighbour_the_strip_spoils_is_a_wall_the_next_time(
        tmp_path, monkeypatch):
    """The first strip leaves OTH a finding. The next goes past it; there is
    no way there, so the first stays the best it has."""
    pcb = _blocked(tmp_path)
    bg, rules, q, fixed = _job(pcb)
    walls, way, settle = [], rd.open_way, rd._settle

    def open_way(*a):
        walls.append(set(a[6]))
        return way(*a)

    def spoiled(*a):
        got = settle(*a)
        return {**got, "grades": {**got["grades"], "OTH": "error"}}
    monkeypatch.setattr(rd, "open_way", open_way)
    monkeypatch.setattr(rd, "_settle", spoiled)

    def one(found):
        walls.clear()
        return rd.squeeze(bg, rules, ["F.Cu"], "SIG", 4.0, 0.1, fixed, q,
                          rd.time.monotonic() + 60, found)
    got = one({"SIG": "error"})
    assert got["grades"]["SIG"] is None and got["ops"]
    assert len(walls) == 2 and walls[1] - walls[0] == {"OTH"}
    # as long before as after is no harm done, so the first is enough
    assert one({"SIG": "error", "OTH": "error"}) and len(walls) == 1


def test_cut_splits_tracks_at_the_edge_and_loses_none(tmp_path):
    pcb = _blocked(tmp_path)
    bg = geom.BoardGeom.from_file(pcb)
    strip = box(8, 13, 24, 17)
    new, free, stay = rd.cut(bg, strip, "SIG", {"GUARD"}, 0.2)
    (track,) = bg.tracks_of(net="OTH")
    assert sorted(t.length for t in new.tracks_of(net="OTH")) == [4, 5, 5]
    assert [p.length for p in stay[track.uuid]] == [5, 5]
    assert {p.uuid for p in stay[track.uuid]}.isdisjoint(free)
    assert {t.uuid for t in bg.tracks_of(net="SIG")} <= free
    assert not free & {t.uuid for t in bg.tracks_of(net="GUARD")}
    assert bg.tracks_of(net="OTH") == [track]           # the board itself
    # under `scrap` outside is no piece to join again, so it moves too
    _, free, stay = rd.cut(bg, box(8, 8.1, 24, 17), "SIG", {"GUARD"}, 0.2)
    assert [p.length for p in stay[track.uuid]] == [5] and len(
        [u for u in free if u.startswith(track.uuid)]) == 2


def _job(pcb):
    bg = geom.BoardGeom.from_file(pcb)
    rules = rf.board_rules(pcb, bg, min_width=0.127, margin=0.01)
    q = _nets(pcb)
    return bg, rules, q, rd.fixed_nets(pcb, bg, rules, q, rd.CLASSES, ())


@needs_cc
def test_another_long_net_moves_even_where_its_track_leaves_the_box(tmp_path):
    """OTH's track runs out of SIG's box, so alone SIG can't pass it."""
    pcb = _blocked(tmp_path)
    dru = pcb.with_suffix(".kicad_dru").read_text(encoding="utf-8")
    pcb = _board(tmp_path, "".join((
        _pad("U1", 10, 15, "SIG"), _pad("U2", 22, 15, "SIG"),
        _pad("R1", 16, 10, "OTH"), _pad("R2", 16, 25, "OTH"),
        _path([(10, 15), (4, 15)], "SIG", 1), _via(4, 15, "SIG", 2),
        _path([(4, 15), (4, 3), (28, 3), (28, 15)], "SIG", 3, "B.Cu"),
        _via(28, 15, "SIG", 6), _path([(28, 15), (22, 15)], "SIG", 7),
        _path([(16, 10), (16, 25)], "OTH", 8),
        _path([(16, .6), (16, 9)], "GUARD", 9),
        _path([(16, 26), (16, 29.4)], "GUARD", 10))))
    pcb.with_suffix(".kicad_dru").write_text(dru, encoding="utf-8")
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
                         rd.findings(bg, None, None), float("inf"), jobs)[0]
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

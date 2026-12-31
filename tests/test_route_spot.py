"""route_spot: a boxed-in pin gets out when the track round it can move, and
the .kicad_dru's own hole spacing for two vias (no KiCad)."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
from shapely.geometry import Point, box

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import geom  # noqa: E402
import route_finish as rf  # noqa: E402
import route_spot as rs  # noqa: E402
from test_route_finish import DRU, _board, _pad, _pair, _seg  # noqa: E402

VIA_DRU = DRU + """(rule "via_holes"
	(constraint hole_to_hole (min 0.2mm))
	(condition "A.Type == 'via' && B.Type == 'via'")
)
"""
needs_cc = pytest.mark.skipif(not shutil.which("cc"), reason="no C compiler")


def _boxed_in(tmp_path):
    """SIG's pad inside a ring that OTH and OTH2 close on one layer; it can
    only reach its other pad if OTH2 goes round another way."""
    return _board(tmp_path, "".join((
        _pad("U1", 10, 15, "SIG"), _pad("U2", 22, 15, "SIG"),
        _pad("R1", 10, 9, "OTH"), _pad("R2", 10, 21, "OTH"),
        _pad("R3", 11.2, 9, "OTH2"), _pad("R4", 11.2, 21, "OTH2"),
        _seg(10, 9, 6, 9, .2, "F.Cu", "OTH", "a1"),
        _seg(6, 9, 6, 21, .2, "F.Cu", "OTH", "a2"),
        _seg(6, 21, 10, 21, .2, "F.Cu", "OTH", "a3"),
        _seg(11.2, 9, 14, 9, .2, "F.Cu", "OTH2", "b1"),
        _seg(14, 9, 14, 21, .2, "F.Cu", "OTH2", "b2"),
        _seg(14, 21, 11.2, 21, .2, "F.Cu", "OTH2", "b3"))))


def _spot(pcb, movable):
    bg = geom.BoardGeom.from_file(pcb)
    opens = {"SIG": [_pair("SIG", (10, 15), (22, 15))]}
    return rs.Spot(bg, rf.board_rules(pcb, bg), box(2, 2, 28, 28).bounds,
                   ["F.Cu"], 0.1, movable, opens, log=lambda s: None)


@needs_cc
def test_a_boxed_in_pin_gets_out_when_the_ring_can_move(tmp_path):
    sp = _spot(_boxed_in(tmp_path), {"b1", "b2", "b3"})
    assert sp.solve(["SIG"], 40, float("inf")) == []
    assert not sp.failed and not sp.conflicts()
    assert set(sp.ops) == {"SIG", "OTH2"}
    for net, ends in (("SIG", ((10, 15), (22, 15))),
                      ("OTH2", ((11.2, 9), (11.2, 21)))):
        for end in ends:                    # each new route is on its pads
            pad = Point(end).buffer(0.5, cap_style="square")
            assert any(it.shape.intersects(pad) for it in sp.items[net])


@needs_cc
def test_copper_that_stays_is_a_wall_and_is_named(tmp_path):
    sp = _spot(_boxed_in(tmp_path), set())
    sp.solve(["SIG"], 5, float("inf"))
    assert sp.failed == {"SIG": 1} and not sp.ops["SIG"]
    assert any(k.startswith("OTH") for k in sp.boxed("SIG", reach=5.0))


@needs_cc
def test_a_net_that_ends_by_a_via_into_its_plane_is_joined(tmp_path):
    """The search reports that end by a flag; unread, the net was never
    joined and route() searched on for ever. A search starts from the net's
    biggest piece, here the pad."""
    pcb = _board(tmp_path, _pad("U1", 10, 15, "SIG", size=3.0)
                 + _seg(18, 15, 20, 15, .6, "B.Cu", "SIG", "p1"))
    bg = geom.BoardGeom.from_file(pcb)
    sp = rs.Spot(bg, rf.board_rules(pcb, bg), box(2, 2, 28, 28).bounds,
                 ["F.Cu"], 0.1, set(),
                 {"SIG": [_pair("SIG", (10, 15), (18, 15),
                                bmsg="Track [SIG] on B.Cu, length 2 mm")]},
                 log=lambda s: None)
    lib, calls = sp.lib, []

    class Lib:                              # fails instead of hanging
        spot_stamp = lib.spot_stamp

        @staticmethod
        def spot_route(*a):
            calls.append(1)
            assert len(calls) < 5, "the net is never joined"
            return lib.spot_route(*a)
    sp.lib = Lib
    assert sp.solve(["SIG"], 5, float("inf")) == [] and not sp.failed
    via, = [o for o in sp.ops["SIG"] if o["op"] == "add_via"]
    assert Point(via["at"]).distance(bg.tracks_of(net="SIG")[0].shape) < 0.31


def test_window_opens_wants_both_ends_inside():
    drc = {"violations": [
        {"source": "unconnected", "net": net,
         "items": [{"pos": a}, {"pos": b}]}
        for net, a, b in (("IN", [1, 1], [8, 8]), ("OUT", [1, 1], [12, 8]),
                          ("NOPOS", [1, 1], None))]}
    win = box(0, 0, 9, 9)
    assert list(rs.window_opens(drc, win, None)) == ["IN"]
    assert rs.window_opens(drc, win, {"OUT"}) == {}


def test_two_vias_take_the_dru_files_own_hole_spacing(tmp_path):
    pcb = _board(tmp_path, _pad("U1", 5, 5, "SIG"), dru=VIA_DRU)
    rules = rf.board_rules(pcb, geom.BoardGeom.from_file(pcb))
    via, pad = (type("I", (), {"kind": k})() for k in ("via", "pad"))
    assert rules.hole_to_hole == 0.5
    assert rules.h2h() == rules.h2h(via) == rules.h2h(via, via) == 0.2
    assert rules.h2h(pad) == rules.h2h(via, pad) == 0.5


def test_no_via_rule_or_a_later_floor_keeps_the_general_spacing():
    assert rf.dru_via_hole_to_hole("") is None
    assert rf.dru_via_hole_to_hole(DRU) is None
    assert rf.dru_via_hole_to_hole(VIA_DRU) == 0.2
    floor = '(rule "last"\n\t(constraint hole_to_hole (min 0.4mm))\n)\n'
    assert rf.dru_via_hole_to_hole(VIA_DRU + floor) is None
    one_net = VIA_DRU.replace("B.Type == 'via'",
                              "B.Type == 'via' && A.NetName == 'SIG'")
    assert rf.dru_via_hole_to_hole(one_net) is None


@pytest.mark.parametrize("counts, patience, rounds", [
    ([20, 81], 20, 8),              # over 4 times the first from round 8 on
    ([20, 79], 20, 21),             # not quite: it runs out of patience
    ([10, 301, 5], 20, 2),          # past 300, at once
    ([150, 440], 20, 21),           # past 300, but it began high
    ([20, 81], None, 30)])          # no patience given: every round
def test_a_search_whose_crossings_spread_is_given_up(
        tmp_path, monkeypatch, counts, patience, rounds):
    sp = rs.Spot.__new__(rs.Spot)
    sp.ops, sp.items, sp.failed, sp.log = {}, {}, {}, lambda s: None
    one = type("Item", (), {"net": "A"})()
    seen = []

    def conflicts():
        seen.append(1)
        return [(one, one, .1)] * counts[min(len(seen), len(counts)) - 1]
    monkeypatch.setattr(sp, "route", lambda net, pres: None)
    monkeypatch.setattr(sp, "note_history", lambda conf, by: None)
    monkeypatch.setattr(sp, "conflicts", conflicts)
    left = sp.solve(["A"], 30, rs.time.monotonic() + 60, patience=patience)
    assert len(seen) == rounds
    assert len(left) == min(counts[:len(seen)])     # the best round's


NO_TRACKS = """  (zone (layers {layers}) (name "quiet") (hatch edge 0.5)
    (keepout (tracks not_allowed) (vias {vias}) (pads allowed)
      (copperpour allowed) (footprints allowed))
    (polygon (pts (xy 3 3) (xy 27 3) (xy 27 27) (xy 3 27))))
"""


@needs_cc
@pytest.mark.parametrize("vias, failed", [("allowed", {}), ("not_allowed", {"SIG": 1})])
def test_a_via_goes_through_a_layer_that_only_bans_tracks(tmp_path, vias, failed):
    """hw-lab hc-power: with an inner layer added to the search, no via could
    stand in the area where that layer bans tracks, so more layers gave fewer
    ways out."""
    pcb = _board(tmp_path, "".join((
        _pad("U1", 10, 15, "SIG"), _pad("U2", 22, 15, "SIG"),
        _seg(16, 1, 16, 29, .2, "F.Cu", "OTH", "wall"),
        NO_TRACKS.format(layers='"In1.Cu"', vias=vias))))
    pcb.write_text(pcb.read_text(encoding="utf-8").replace(
        '(2 "B.Cu" signal)', '(4 "In1.Cu" signal) (2 "B.Cu" signal)'), encoding="utf-8")
    bg = geom.BoardGeom.from_file(pcb)
    opens = {"SIG": [_pair("SIG", (10, 15), (22, 15))]}
    sp = rs.Spot(bg, rf.board_rules(pcb, bg), box(4, 4, 26, 26).bounds,
                 ["F.Cu", "In1.Cu", "B.Cu"], 0.1, set(), opens, log=lambda s: None)
    sp.solve(["SIG"], 5, float("inf"))
    assert sp.failed == failed
    assert {o["layer"] for o in sp.ops["SIG"] if o["op"] == "add_track"} == (
        set() if failed else {"F.Cu", "B.Cu"})

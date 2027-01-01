"""S11 route_cleanup tests: dangling removal, loop breaking, corner smoothing.

Pure tests exercise the graph/cycle/chamfer math on synthetic segment sets
(no toolchain). The smoke fixture builds a placed-unrouted blinky2
(board_init + place_seed --apply), injects dirt via route_edit.apply_ops
(a dangling GND stub, a pure 4-segment track loop anchored to real pads, a
90-deg corner between two same-net pads in clear space) and runs the real
cleanup end to end.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import signal
import sys
import time
import uuid
from pathlib import Path

import pytest
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
GOLDEN = REPO / "tests" / "golden"
S7 = REPO / "tests" / "s7_regen"

sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import env  # noqa: E402
import geom  # noqa: E402
import route_cleanup as rcl  # noqa: E402


def EMPTY(net, layer):
    return Polygon()


def S(uuid, a, b, net="N", layer="F.Cu", width=0.25):
    return rcl.Seg(uuid, net, layer, width, tuple(a), tuple(b))


def V(uuid, at, net="N", layers=("F.Cu", "B.Cu"), size=0.6, drill=0.3):
    return rcl.ViaItem(uuid, net, tuple(at), size, drill, tuple(layers))


def PD(center, net="N", layers=("F.Cu",), half=0.5):
    x, y = center
    return rcl.PadItem(net, tuple(layers), (x, y),
                       box(x - half, y - half, x + half, y + half))


# ============================================================ pure: helpers

def _plan(payload):
    """A dry-run payload as comparable JSON, without its wall-clock
    `generated_at`, which can tick over between two runs."""
    return json.dumps({k: v for k, v in payload.items() if k != "generated_at"},
                      sort_keys=True)


def test_pt_seg_dist():
    assert rcl._pt_seg_dist((0, 1), (0, 0), (2, 0)) == pytest.approx(1.0)
    assert rcl._pt_seg_dist((3, 0), (0, 0), (2, 0)) == pytest.approx(1.0)
    assert rcl._pt_seg_dist((1, 0), (0, 0), (2, 0)) == pytest.approx(0.0)
    # degenerate zero-length segment
    assert rcl._pt_seg_dist((1, 1), (0, 0), (0, 0)) == pytest.approx(
        math.sqrt(2))


# ============================================================ pure: dangling

def test_dangling_stub_cascades_to_fixpoint():
    pads = [PD((0, 0))]
    segs = [S("s1", (0, 0), (2, 0)), S("s2", (2, 0), (4, 0))]
    gone_s, gone_v = rcl.find_dangling(segs, [], pads, EMPTY)
    # s2's far end is free -> removed; that exposes s1 -> removed next round
    assert gone_s == ["s2", "s1"]
    assert gone_v == []


def test_dangling_fill_termination_is_kept():
    pads = [PD((0, 0))]
    segs = [S("s1", (0, 0), (2, 0))]

    def fill(net, layer):
        return box(1.5, -1, 3, 1) if (net, layer) == ("N", "F.Cu") \
            else Polygon()

    gone_s, gone_v = rcl.find_dangling(segs, [], pads, fill)
    assert gone_s == [] and gone_v == []


def test_dangling_foreign_net_does_not_anchor():
    pads = [PD((0, 0), net="A")]
    segs = [S("sa", (0, 0), (2, 0), net="A"),
            S("sb", (2, 0), (4, 0), net="B")]
    gone_s, _ = rcl.find_dangling(segs, [], pads, EMPTY)
    assert sorted(gone_s) == ["sa", "sb"]


def test_dangling_other_layer_does_not_anchor():
    pads = [PD((0, 0))]
    segs = [S("sf", (0, 0), (2, 0), layer="F.Cu"),
            S("sb", (2, 0), (4, 0), layer="B.Cu")]
    gone_s, _ = rcl.find_dangling(segs, [], pads, EMPTY)
    assert sorted(gone_s) == ["sb", "sf"]  # both free without a via


def test_via_joining_two_track_layers_kept():
    pads = [PD((0, 0), layers=("F.Cu",)), PD((4, 0), layers=("B.Cu",))]
    segs = [S("sf", (0, 0), (2, 0), layer="F.Cu"),
            S("sb", (2, 0), (4, 0), layer="B.Cu")]
    vias = [V("v1", (2, 0))]
    gone_s, gone_v = rcl.find_dangling(segs, vias, pads, EMPTY)
    assert gone_s == [] and gone_v == []


def test_stacked_vias_joining_two_track_layers_kept():
    # HDI stack: F.Cu track, F-In1 and In1-In2 micro vias, In2 track
    pads = [PD((0, 0), layers=("F.Cu",)), PD((4, 0), layers=("In2.Cu",))]
    segs = [S("sf", (0, 0), (2, 0), layer="F.Cu"),
            S("si", (2, 0), (4, 0), layer="In2.Cu")]
    vias = [V("v1", (2, 0), layers=("F.Cu", "In1.Cu")),
            V("v2", (2, 0), layers=("In1.Cu", "In2.Cu"))]
    gone_s, gone_v = rcl.find_dangling(segs, vias, pads, EMPTY)
    assert gone_s == [] and gone_v == []


def test_stack_with_a_free_end_is_removed():
    pads = [PD((0, 0), layers=("F.Cu",))]
    segs = [S("sf", (0, 0), (2, 0), layer="F.Cu")]
    vias = [V("v1", (2, 0), layers=("F.Cu", "In1.Cu")),
            V("v2", (2, 0), layers=("In1.Cu", "In2.Cu"))]
    gone_s, gone_v = rcl.find_dangling(segs, vias, pads, EMPTY)
    assert sorted(gone_v) == ["v1", "v2"] and gone_s == ["sf"]


def test_via_with_single_track_and_no_fill_removed():
    pads = [PD((0, 0))]
    segs = [S("s1", (0, 0), (2, 0))]
    vias = [V("v9", (2, 0))]
    gone_s, gone_v = rcl.find_dangling(segs, vias, pads, EMPTY)
    assert gone_v == ["v9"]
    assert gone_s == ["s1"]  # the stub follows once its via is gone


# A dead branch as the router left it on the half-bridge's /input/AUX_RON: a
# tail off the route, a via, and 0.05 mm of B.Cu track inside the via's pad.
NUB_PADS = [PD((0, 0), half=0.2), PD((6, 0), half=0.2)]
NUB_SEGS = [S("route1", (0, 0), (3, 0), width=0.15),
            S("route2", (3, 0), (6, 0), width=0.15),
            S("tail", (3, 0), (3, 1.5), width=0.15),
            S("bend", (3, 1.5), (3.15, 1.65), width=0.15)]
NUB = S("nub", (3.15, 1.65), (3.15, 1.70), layer="B.Cu", width=0.15)
NUB_VIA = V("v1", (3.15, 1.65), size=0.45, drill=0.2)


def test_a_dead_branch_behind_a_nub_in_a_via_goes_whole():
    """KiCad counts the nub as joined at both ends and the via as joined on
    two layers, so nothing there ever hung free."""
    gone_s, gone_v = rcl.find_dangling(NUB_SEGS + [NUB], [NUB_VIA], NUB_PADS,
                                       EMPTY)
    assert sorted(gone_s) == ["bend", "nub", "tail"] and gone_v == ["v1"]
    # cut in two inside the pad it is still one nub
    two = [S("nub1", NUB.a, (3.15, 1.67), layer="B.Cu", width=0.15),
           S("nub2", (3.15, 1.67), NUB.b, layer="B.Cu", width=0.15)]
    gone_s, gone_v = rcl.find_dangling(NUB_SEGS + two, [NUB_VIA], NUB_PADS,
                                       EMPTY)
    assert sorted(gone_s) == ["bend", "nub1", "nub2", "tail"]
    assert gone_v == ["v1"]


@pytest.mark.parametrize("change", [
    "goes on", "locked nub", "locked via", "pad", "fill", "via", "arc",
    "other layer too", "only the via joins them", "met by its width"])
def test_a_via_with_a_nub_that_does_something_stays(change):
    segs, vias, pads = NUB_SEGS + [NUB], [NUB_VIA], list(NUB_PADS)
    fill, arcs = EMPTY, ()
    at = NUB_VIA.at
    if change == "goes on":         # the nub is the start of a real track
        pads += [PD((6, 3), layers=("B.Cu",), half=0.2)]
        segs = segs + [S("on", NUB.b, (6, 3), layer="B.Cu", width=0.15)]
    elif change == "locked nub":
        segs = NUB_SEGS + [S("", NUB.a, NUB.b, layer="B.Cu", width=0.15)]
    elif change == "locked via":
        vias = [V("", at, size=0.45, drill=0.2)]
    elif change == "pad":
        pads += [PD(at, layers=("B.Cu",), half=0.3)]
    elif change == "fill":
        def fill(net, layer):
            return box(2, 1, 4, 3) if layer == "B.Cu" else Polygon()
    elif change == "via":           # a second via beside it
        vias = vias + [V("v2", (at[0] + 0.4, at[1]), size=0.45, drill=0.2)]
        pads += [PD((at[0] + 0.4, at[1]), layers=("B.Cu",), half=0.1)]
    elif change == "arc":
        arcs = (("N", "B.Cu", LineString([at, (4, 2), (5, 2)]), 0.15),)
        pads += [PD((5, 2), layers=("B.Cu",), half=0.2)]
    elif change == "other layer too":   # a third layer carries on
        vias = [V("v1", at, size=0.45, drill=0.2,
                  layers=("F.Cu", "In1.Cu", "B.Cu"))]
        segs = segs + [S("in", at, (6, 3), layer="In1.Cu", width=0.15)]
        pads += [PD((6, 3), layers=("In1.Cu",), half=0.2)]
    elif change == "only the via joins them":   # two tracks meet in its pad
        segs = [S("a", (0, 0), (2.95, 1.65), width=0.1),
                S("b", (6, 0), (3.35, 1.65), width=0.1), NUB]
    elif change == "met by its width":  # a track touches the nub's round cap
        nub = S("nub", at, (at[0], at[1] + 0.22), layer="B.Cu", width=0.4)
        segs = NUB_SEGS + [nub, S("on", (3.15, 2.10), (6, 3), layer="B.Cu",
                                  width=0.1)]
        pads += [PD((6, 3), layers=("B.Cu",), half=0.2)]
    assert rcl.find_dangling(segs, vias, pads, fill, arcs) == ([], [])


def _branch(x, y, far=0):
    """A via at (x, y) with a nub under it, and `far` mm of 0.1 mm staircase
    pieces that lead to it from (x - far, y)."""
    n = round(far / 0.1)
    pts = [(round(x - far + 0.1 * i, 3), round(y + 0.1 * (i % 2), 3))
           for i in range(n)] + [(x, y)]
    return ([S(f"step{i}", a, b, width=0.15)
             for i, (a, b) in enumerate(zip(pts, pts[1:]))]
            + [S("nub", (x, y), (x, y + 0.05), layer="B.Cu", width=0.15)],
            V("end", (x, y), size=0.45, drill=0.2))


def test_a_dead_branch_is_cut_back_to_where_the_route_joins_it():
    """AUX_RON: the route ran along the first 0.25 mm of the dead tail and
    turned off on its body. Taken whole, the tail opened the net."""
    nub, via = _branch(3, 1.5)
    segs = [S("in", (0, 0), (3, 0), width=0.15),
            S("tail", (3, 0), (3, 1.5), width=0.15),
            S("out", (3.015, 0.25), (6, 0), width=0.15), *nub]
    s, v, trims, left, joins = rcl.dead_ends(segs, [via], NUB_PADS, EMPTY)
    assert (s, v, left, joins) == (["nub"], ["end"], [], [])
    assert trims == {"tail": ((3, 0), (3.0, 0.25))}
    kept = rcl.cut_back(segs, set(s), trims)
    assert [(x.uuid, x.a, x.b) for x in kept] == [
        ("in", (0, 0), (3, 0)), ("tail", (3, 0), (3.0, 0.25)),
        ("out", (3.015, 0.25), (6, 0))]
    assert rcl.dead_ends(kept, [], NUB_PADS, EMPTY) == ([], [], {}, [], [])


def test_a_long_dead_branch_goes_to_its_start():
    """The router's grid cuts a branch into 0.1 mm steps, one a round."""
    steps, via = _branch(9, 3, far=6)
    segs = [S("in", (0, 0), (3, 0), width=0.15),
            S("out", (3, 0), (6, 0), width=0.15),
            S("tail", (3, 0), (3, 3), width=0.15), *steps]
    assert len(steps) > 50
    s, v, trims, left, joins = rcl.dead_ends(segs, [via], NUB_PADS, EMPTY)
    assert {x.uuid for x in segs} - set(s) == {"in", "out"}
    assert (v, trims, left, joins) == (["end"], {}, [], [])


WAY = [S("in", (0, 0), (3, 0), width=0.15),
       S("out", (3, 0), (6, 0), width=0.15),
       S("up", (3, 0), (3, 1.8), width=0.15),
       S("bend", (3, 1.8), (3.1, 2), width=0.15)]


def test_a_via_on_the_way_goes_with_the_branch():
    """TAP_R: the branch went through a second via. With its B.Cu half gone,
    two joined F.Cu tracks still met that via, so it stayed."""
    nub, via = _branch(5, 2)
    way = V("way", (3.1, 2), size=0.45, drill=0.2)
    under = [S("under", (3.1, 2), (5, 2), layer="B.Cu", width=0.15),
             S("nub", (5, 2), (5, 2.05), width=0.15)]
    s, v, trims, left, joins = rcl.dead_ends(
        WAY + under, [way, via], NUB_PADS, EMPTY)
    assert sorted(s) == ["bend", "nub", "under", "up"]
    assert sorted(v) == ["end", "way"] and (trims, left, joins) == ({}, [], [])
    # a via that only ever had F.Cu tracks is a test point: it stays, also
    # when a dead branch goes elsewhere on its net
    nub, via = _branch(3, -1.5)
    down = S("down", (3, 0), (3, -1.5), width=0.15)
    assert rcl.dead_ends(WAY + [down, *nub], [way, via], NUB_PADS, EMPTY) == (
        ["nub", "down"], ["end"], {}, [], [])


@pytest.mark.parametrize("arc", [False, True])
def test_a_via_the_branch_left_the_route_through_goes_with_a_join(arc):
    """Two F.Cu tracks of the route meet only in the via's pad. The branch
    under it is gone, so the via has one layer: a short track joins them."""
    nub, via = _branch(3, 2)
    way = V("way", (3, 0), size=0.45, drill=0.2)
    segs = [S("in", (0, 0), (2.85, 0), width=0.1),
            S("out", (3.15, 0), (6, 0), width=0.1),
            S("under", (3, 0), (3, 2), layer="B.Cu", width=0.15),
            S("nub", (3, 2), (3, 2.05), width=0.15)]
    arcs = (("N", "F.Cu", LineString([(3, 0), (3, -1), (2, -1)]), 0.1),)
    s, v, trims, left, joins = rcl.dead_ends(
        segs, [way, via], NUB_PADS, EMPTY, arcs if arc else ())
    assert (sorted(s), v, trims) == (["nub", "under"], ["end"], {})
    if arc:                         # an arc would lose its joint: it stays
        assert (left, joins) == ([], [])
        return
    assert left == ["way"]
    assert [(j["start"], j["end"]) for j in joins] == [
        ([2.85, 0.0], [3, 0]), ([3.15, 0.0], [3, 0])]


def test_a_nub_that_reaches_a_part_pad_is_a_route():
    """LOAD4 on the half-bridge: a track no longer than the via's pad is wide
    takes the net on to a pad beside the via. The whole net went."""
    _, via = _branch(3, 1.5)
    step = S("step", (3, 1.5), (3.25, 1.5), layer="B.Cu", width=0.15)
    segs = [S("in", (0, 0), (3, 1.5), width=0.15), step]
    beside = PD((3.52, 1.5), layers=("B.Cu",), half=0.2)
    none = ([], [], {}, [], [])
    assert rcl.dead_ends(segs, [via], [NUB_PADS[0], beside], EMPTY) == none
    v2 = V("v2", (3.52, 1.5), size=0.4, drill=0.2)
    far = [S("far", (3.52, 1.5), (6, 0), width=0.15)]
    assert rcl.dead_ends(segs + far, [via, v2], NUB_PADS, EMPTY) == none
    bow = (("N", "B.Cu", LineString([(3.33, 1.5), (4, 2), (6, 0)]), 0.15),)
    low = [NUB_PADS[0], PD((6, 0), layers=("B.Cu",), half=0.2)]
    assert rcl.dead_ends(segs, [via], low, EMPTY, bow) == none

    def fill(net, layer):
        return box(3.31, 1, 5, 2) if layer == "B.Cu" else Polygon()
    assert rcl.dead_ends(segs, [via], NUB_PADS[:1], fill) == none
    # with nothing there it is a nub, though its end is outside the pad
    s, v, *_ = rcl.dead_ends(segs, [via], NUB_PADS[:1], EMPTY)
    assert sorted(s) == ["in", "step"] and v == ["end"]


def test_via_met_on_one_layer_only_goes_with_a_join():
    """#1709 (/A1_3 on the polarity board): an escape via whose inner route
    was never made, met on F.Cu by the escape stub and by a later track that
    runs over its pad. It goes; each track gets a short join to its centre
    so the two pieces stay one."""
    segs = [S("stub", (0, 0), (2, 0), width=0.2),
            S("later", (2.1, 1), (2.1, -1), width=0.2)]
    vias = [V("v1", (2, 0))]
    gone, ops = rcl.find_one_layer_vias(segs, vias, [], EMPTY)
    assert gone == ["v1"]
    assert ops == [{"op": "add_track", "start": [2.1, 0.0], "end": [2, 0],
                    "width": 0.2, "layer": "F.Cu", "net": "N"}]


def test_one_layer_via_bend_met_by_width_is_one_contact():
    """#823 (/B0_5 on the 6-layer polarity board, /B5_2 on its HDI copy): a
    route ends at the via's centre and the segment before its last bend meets
    the pad only by its width. The two are joined copper, one contact with a
    track reaching in, so the one-layer via still goes."""
    segs = [S("stub", (30.7, 30.6), (30.7, 30.8), width=0.2),
            S("bend", (31, 32), (31, 31.1733), width=0.2),
            S("last", (31, 31.1733), (30.8066, 30.9799), width=0.2)]
    via = V("v1", (30.8066, 30.9799), size=0.5, drill=0.2)
    gone, ops = rcl.find_one_layer_vias(segs, [via], [], EMPTY)
    assert gone == ["v1"]
    assert ops == [{"op": "add_track", "start": [30.7, 30.8],
                    "end": [30.8066, 30.9799], "width": 0.2,
                    "layer": "F.Cu", "net": "N"}]


def test_one_layer_via_width_only_track_not_joined_stays():
    """Quiet twin: the same track meeting the pad only by its width, but not
    joined to the one that reaches in, keeps the via (no join can be made
    inside its pad)."""
    segs = [S("stub", (30.7, 30.6), (30.7, 30.8), width=0.2),
            S("bend", (31, 32), (31, 31.1733), width=0.2)]
    via = V("v1", (30.8066, 30.9799), size=0.5, drill=0.2)
    assert rcl.find_one_layer_vias(segs, [via], [], EMPTY) == ([], [])


def test_via_met_on_two_layers_or_held_stays():
    """Quiet twins: a via met on two layers joins them; one met by a single
    track is find_dangling's; one in a fill, on a pad, in an HDI stack, met
    only by a track's width, or without a uuid stays."""
    two = [S("stub", (0, 0), (2, 0)), S("b", (2, 0), (4, 0), layer="B.Cu")]
    assert rcl.find_one_layer_vias(two, [V("v1", (2, 0))], [], EMPTY) \
        == ([], [])
    segs = [S("stub", (0, 0), (2, 0), width=0.2),
            S("later", (2.1, 1), (2.1, -1), width=0.2)]
    assert rcl.find_one_layer_vias(segs[:1], [V("v1", (2, 0))], [], EMPTY) \
        == ([], [])
    fill = lambda net, layer: box(1.5, -0.5, 2.5, 0.5)  # noqa: E731
    assert rcl.find_one_layer_vias(segs, [V("v1", (2, 0))], [], fill) \
        == ([], [])
    assert rcl.find_one_layer_vias(segs, [V("v1", (2, 0))],
                                   [PD((2, 0), half=0.2)], EMPTY) == ([], [])
    stack = [V("v1", (2, 0), layers=("F.Cu", "In1.Cu")),
             V("v2", (2, 0), layers=("In1.Cu", "In2.Cu"))]
    assert rcl.find_one_layer_vias(segs, stack, [], EMPTY) == ([], [])
    edge = [segs[0], S("later", (2.38, 1), (2.38, -1), width=0.2)]
    assert rcl.find_one_layer_vias(edge, [V("v1", (2, 0))], [], EMPTY) \
        == ([], [])
    assert rcl.find_one_layer_vias(segs, [V("", (2, 0))], [], EMPTY) \
        == ([], [])


@pytest.mark.parametrize("edge, joined", [(2.2, True), (2.4, False)])
def test_a_via_whose_ring_meets_a_fill_is_joined(edge, joined):
    """KiCad joins a via to a pour its ring overlaps, centre inside or not.
    hc-power's SW_B: 0.6 mm vias sat 0.2 mm outside the switch node's pour and
    were the way from it to a pin, and the sweep took the route for dead."""
    segs = [S("t", (0, 0), (2, 0))]
    via = V("v1", (2, 0))               # 0.6 mm, so its ring ends at 2.3
    pads = [PD((0, 0))]

    def fill(net, layer):
        return box(edge, -1, 5, 1) if layer == "B.Cu" else None
    gone = rcl.find_dangling(segs, [via], pads, fill)
    assert gone == (([], []) if joined else (["t"], ["v1"]))
    bend = [S("a", (0, 0), (2, 0), width=0.5), S("b", (2, 0), (2, 3), width=0.2)]
    one = rcl.find_one_layer_vias(bend, [via], [], fill)[0]
    assert one == ([] if joined else ["v1"])


def test_via_in_same_net_fill_kept():
    pads = [PD((0, 0))]
    segs = [S("s1", (0, 0), (2, 0))]
    vias = [V("v9", (2, 0))]

    def fill(net, layer):
        return box(1, -1, 3, 1) if (net, layer) == ("N", "B.Cu") \
            else Polygon()

    gone_s, gone_v = rcl.find_dangling(segs, vias, pads, fill)
    assert gone_s == [] and gone_v == []


def test_isolated_via_removed():
    gone_s, gone_v = rcl.find_dangling([], [V("vx", (9, 9))], [], EMPTY)
    assert gone_v == ["vx"] and gone_s == []


def test_uuidless_items_are_anchors_never_removed():
    pads = [PD((0, 0))]
    segs = [S("", (0, 0), (2, 0))]  # dangling but not removable
    gone_s, gone_v = rcl.find_dangling(segs, [], pads, EMPTY)
    assert gone_s == [] and gone_v == []


# ============================================================ pure: V13 fix

def test_endpoint_inside_wide_trunk_copper_is_not_free():
    """T6/V13 root cause: a stub ending 1.0 mm from a 3.0 mm trunk's
    CENTERLINE sits 0.5 mm inside its copper - connected, never dangling."""
    trunk = S("trunk", (0, 0), (30, 0), width=3.0)
    stub = S("stub", (5, 1.0), (5, 4.0), width=0.3)
    # trunk anchored at both ends, stub far end on a pad
    pads = [PD((0, 0)), PD((30, 0)), PD((5, 4.0))]
    gone_s, _ = rcl.find_dangling([trunk, stub], [], pads, EMPTY)
    assert gone_s == []
    # control: pull the stub past the copper + clearance -> genuinely free
    stub2 = S("stub2", (5, 2.0), (5, 5.0), width=0.3)
    gone_s2, _ = rcl.find_dangling([trunk, stub2], [], pads[:2], EMPTY)
    assert gone_s2 == ["stub2"]


def test_via_and_pad_touch_use_copper_overlap():
    # via barrel (r 0.3) + track half width (0.125): centre distance 0.4
    # overlaps copper -> anchored; the old centerline rule called it free.
    # A B.Cu pad under the via gives it its 2nd contact (via stays).
    pads = [PD((0, 0)), PD((2.4, 0), layers=("B.Cu",))]
    segs = [S("s1", (0, 0), (2, 0), width=0.25)]
    vias = [V("v1", (2.4, 0))]
    gone_s, gone_v = rcl.find_dangling(segs, vias, pads, EMPTY)
    assert gone_s == [] and gone_v == []
    # pad copper within half-width of the endpoint anchors too
    pads2 = [PD((0, 0)), PD((2.6, 0), half=0.5)]   # pad edge at x=2.1
    gone_s2, _ = rcl.find_dangling(segs, [], pads2, EMPTY)
    assert gone_s2 == []


# ============================================================ pure: both ends

def test_short_spur_across_a_track_dangles():
    """KiCad 10 counts a track that touches both ends of another for one
    end only, so a spur shorter than the track is wide dangles though both
    its ends lie in copper (DRC's track_dangling)."""
    pads = [PD((0, 0)), PD((4, 0))]
    segs = [S("s1", (0, 0), (2, 0)), S("s2", (2, 0), (4, 0)),
            S("s3", (2, 0), (2, 0.05))]
    gone_s, _ = rcl.find_dangling(segs, [], pads, EMPTY)
    assert gone_s == ["s3"]


def test_short_jog_between_two_tracks_is_kept():
    """A jog as short as that spur joins two tracks: each counts for the
    jog end it is nearer, so both ends hold."""
    pads = [PD((0, 0)), PD((4, 0.05))]
    segs = [S("s1", (0, 0), (2, 0)), S("s2", (2, 0), (2, 0.05)),
            S("s3", (2, 0.05), (4, 0.05))]
    gone_s, _ = rcl.find_dangling(segs, [], pads, EMPTY)
    assert gone_s == []


def test_spur_end_within_tol_of_the_track_copper_is_kept():
    """Out of the both-ends case a contact gets TOL more than KiCad gives:
    a spur whose far end misses the track's copper by under TOL stays (the
    safe side) and one that misses it by more goes."""
    pads = [PD((0, 0)), PD((4, 0))]
    base = [S("s1", (0, 0), (2, 0)), S("s2", (2, 0), (4, 0))]
    near = base + [S("s3", (2, 0), (2, 0.255))]
    assert rcl.find_dangling(near, [], pads, EMPTY)[0] == []
    far = base + [S("s3", (2, 0), (2, 0.27))]
    assert rcl.find_dangling(far, [], pads, EMPTY)[0] == ["s3"]


def test_spur_end_exactly_at_the_reach_dangles():
    """+5VA on the audio core: a 0.2 mm step of 0.2 mm track. Its far end is
    exactly as far from the track before it as the two are wide, which is no
    hit to KiCad; rounding in the last digit made it one here."""
    pads = [PD((0, 0)), PD((130.8996, 160))]
    segs = [S("s1", (0, 0), (130.8996, 163.184), width=0.2),
            S("s2", (130.8996, 163.184), (131.0996, 163.184), width=0.2)]
    for d in (0.0, -3e-7, 3e-7):
        two = [segs[0], S("s2", segs[1].a, (131.0996 + d, 163.184),
                          width=0.2),
               S("s3", (130.8996, 160), (130.8996, 163.184), width=0.2)]
        assert rcl.find_dangling(two, [], pads, EMPTY)[0] == ["s2"]


def test_stacked_short_spurs_cascade():
    """s4 holds s3's free end until s4 goes; then s3 goes too."""
    pads = [PD((0, 0)), PD((4, 0))]
    segs = [S("s1", (0, 0), (2, 0)), S("s2", (2, 0), (4, 0)),
            S("s3", (2, 0), (2, 0.05)), S("s4", (2, 0.05), (2, 0.1))]
    gone_s, _ = rcl.find_dangling(segs, [], pads, EMPTY)
    assert gone_s == ["s4", "s3"]


# T runs pad to pad; a short stub s has both ends on T's copper, so by
# KiCad's rule T holds only one of them. When s also carries other copper
# that does not touch T, s is the only link and must stay.
_T_PADS = [PD((0, 0)), PD((10, 0))]


def _t_track():
    return S("T", (0, 0), (10, 0), width=0.2)


def test_stub_bridging_track_to_pad_is_kept():
    """Pad P sits 0.1 mm clear of T's copper; s overlaps both. Dropping s
    would make P an island (review F1, case A)."""
    p = PD((4.9, 0.7))
    segs = [_t_track(), S("s", (4.9, 0.15), (5.05, 0), width=0.2)]
    assert not p.poly.intersects(_body_of(segs[0]))
    assert rcl.find_dangling(segs, [], _T_PADS + [p], EMPTY)[0] == []


def test_stub_bridging_track_to_track_is_kept():
    """Track U ends 0.18 mm clear of T's copper and overlaps s's end, so
    s is U's only link to T. Dropping s would cascade into U (review F1,
    case D)."""
    u_pad = rcl.PadItem("N", ("F.Cu",), (4.9, 3.2), box(4.4, 2.9, 5.4, 3.5))
    segs = [_t_track(), S("U", (4.9, 3.0), (4.9, 0.38), width=0.2),
            S("s", (4.9, 0.19), (5.09, 0), width=0.2)]
    assert rcl.find_dangling(segs, [], _T_PADS + [u_pad], EMPTY)[0] == []


def test_stub_bridging_track_to_fill_piece_is_kept():
    """The same holds when the other copper is one polygon of a fill that
    does not reach T; a stub with nothing but T still goes."""
    piece = box(4.4, 0.2, 5.4, 1.2)
    far = box(20, 20, 21, 21)

    def fill(net, layer):
        return MultiPolygon([piece, far]) if net == "N" else Polygon()

    segs = [_t_track(), S("s", (4.9, 0.15), (5.05, 0), width=0.2)]
    assert rcl.find_dangling(segs, [], _T_PADS, fill)[0] == []
    bare = [_t_track(), S("s", (4.9, 0.05), (5.05, 0), width=0.2)]
    assert rcl.find_dangling(bare, [], _T_PADS, EMPTY)[0] == ["s"]


def _body_of(seg):
    return LineString([seg.a, seg.b]).buffer(seg.width / 2.0)


def test_regression_pd_trigger_vbus_stubs_survive():
    """V13 regression fixture: on the frozen pd-trigger route board the
    dangling pass must remove NOTHING, and the two VBUS stubs the old
    centerline model cut (unconnected 0->2 live) must not be targeted by
    any remove op. No toolchain needed (build_plan is pure analysis)."""
    pcb = (REPO / "tests" / "fixtures" / "stages" / "pd_trigger" / "route"
           / "pd-trigger.kicad_pcb")
    bg = geom.BoardGeom.from_file(pcb)
    segs, vias = rcl.parse_items(pcb, bg.copper_layers)
    plan = rcl.build_plan(bg, segs, vias)
    assert plan["dangling_removed"] == 0
    stubs = {"01de587b-2d22-4335-9d71-8d473a2a3c84",
             "e0b8be12-082a-41f9-bafb-41ddd1208bc8"}
    removed = {o["uuid"] for o in plan["ops"] if o["op"] == "remove"}
    assert not (removed & stubs), removed & stubs
    # deterministic plan; the genuine loop still breaks, orphans follow
    plan2 = rcl.build_plan(bg, segs, vias)
    assert json.dumps(plan["ops"], sort_keys=True) == \
        json.dumps(plan2["ops"], sort_keys=True)
    assert plan["loops_broken"] == 1
    assert plan["orphaned_after_loops"] == 2
    assert plan["loop_bridge_vetoed"] == 0


def test_loop_bridge_veto_unmatched_victim_is_vetoed(tmp_path_factory):
    p = _dirty_synthetic(tmp_path_factory, "veto")
    bg = geom.BoardGeom.from_file(p)
    ghost = S("gh", (1.23, 4.56), (7.89, 1.23), net="VCC")
    removable, vetoed = rcl.loop_bridge_veto(bg, [ghost])
    assert removable == [] and vetoed == ["gh"]
    assert rcl.loop_bridge_veto(bg, []) == ([], [])


# ============================================================ pure: loops

RECT = [S("aaa", (0, 0), (6, 0), width=0.4),
        S("bbb", (6, 0), (6, 1), width=0.4),
        S("ccc", (6, 1), (0, 1), width=0.4),
        S("ddd", (0, 1), (0, 0), width=0.4)]


def test_loop_rectangle_breaks_longest():
    removed, loops = rcl.find_loops(RECT, [])
    assert loops == 1
    assert removed == ["ccc"]  # 6 mm ties broken by uuid, max wins


def test_loop_across_layers_through_vias():
    segs = [S("fff", (0, 0), (5, 0), layer="F.Cu"),
            S("zzz", (0, 0), (5, 0), layer="B.Cu")]
    vias = [V("v1", (0, 0)), V("v2", (5, 0))]
    removed, loops = rcl.find_loops(segs, vias)
    assert loops == 1
    assert removed == ["zzz"]  # equal length, uuid tie-break


def test_parallel_paths_to_plane_are_not_loops():
    # two stubs dropping to a plane through vias: the plane is not an edge
    segs = [S("f1", (0, 0), (2, 0)), S("f2", (0, 5), (2, 5))]
    vias = [V("va", (2, 0)), V("vb", (2, 5))]
    removed, loops = rcl.find_loops(segs, vias)
    assert removed == [] and loops == 0


def test_path_through_pad_copper_is_not_a_loop():
    # both tracks end on the same pad at DIFFERENT points: connected only
    # through pad copper -> no pure-track cycle
    segs = [S("p1s", (0, 0), (2, 0)), S("p2s", (0, 0), (2, 0.4))]
    removed, loops = rcl.find_loops(segs, [])
    assert removed == [] and loops == 0


def test_two_independent_loops_both_break():
    far = [S(s.uuid + "2", (s.a[0] + 20, s.a[1]), (s.b[0] + 20, s.b[1]),
             width=0.4) for s in RECT]
    removed, loops = rcl.find_loops(RECT + far, [])
    assert loops == 2
    assert set(removed) == {"ccc", "ccc2"}


# ============================================================ pure: corners

L1 = S("a", (0, 0), (5, 0), width=0.5)
L2 = S("b", (5, 0), (5, 5), width=0.5)


def test_corner_chamfer_math():
    ops, corners = rcl.find_corners([L1, L2], [], [], EMPTY)
    assert len(corners) == 1
    c = corners[0]
    assert c["chamfer_mm"] == pytest.approx(1.0)  # min(5/3, 2*0.5, 1.0)
    assert c["corner"] == [5.0, 0.0]
    removes = [o["uuid"] for o in ops if o["op"] == "remove"]
    assert sorted(removes) == ["a", "b"]
    adds = [o for o in ops if o["op"] == "add_track"]
    assert len(adds) == 3
    ends = {(tuple(o["start"]), tuple(o["end"])) for o in adds}
    assert ((0.0, 0.0), (4.0, 0.0)) in ends       # leg 1 shortened
    assert ((5.0, 5.0), (5.0, 1.0)) in ends       # leg 2 shortened
    assert ((4.0, 0.0), (5.0, 1.0)) in ends       # 45-deg diagonal
    assert all(o["width"] == 0.5 and o["layer"] == "F.Cu"
               and o["net"] == "N" for o in adds)


def test_corner_total_length_shrinks():
    ops, _ = rcl.find_corners([L1, L2], [], [], EMPTY)
    adds = [o for o in ops if o["op"] == "add_track"]
    new_len = sum(math.dist(o["start"], o["end"]) for o in adds)
    assert new_len < L1.length + L2.length - 0.5  # 2c - c*sqrt(2) ~ 0.586


def test_corner_rejections():
    def corners(segs, vias=(), pads=(), foreign=EMPTY):
        return rcl.find_corners(list(segs), list(vias), list(pads),
                                foreign)[1]

    # not ~90 deg
    assert corners([L1, S("b", (5, 0), (9, 4), width=0.5)]) == []
    # width mismatch
    assert corners([L1, S("b", (5, 0), (5, 5), width=0.4)]) == []
    # leg too short (< 3*width)
    assert corners([L1, S("b", (5, 0), (5, 1), width=0.5)]) == []
    # via at the corner
    assert corners([L1, L2], vias=[V("vv", (5, 0))]) == []
    # pad center within 0.05 mm of the corner
    assert corners([L1, L2], pads=[PD((5.0, 0.03))]) == []
    # foreign copper blocks the chamfer corridor
    assert corners([L1, L2],
                   foreign=lambda l, n: box(4.2, -0.3, 5.3, 1.2)) == []
    # a third segment meets the corner -> not a clean elbow
    assert corners([L1, L2, S("t", (5, 0), (8, 3), width=0.5)]) == []
    # another same-net segment attaches inside the chamfered region
    assert corners([L1, L2, S("t", (5, 0.5), (8, 0.5), width=0.5)]) == []


def test_corner_blocked_by_pad_copper_of_any_net():
    # thin legs -> c = 0.4, corridor sticks out past the c-neighbourhood;
    # a foreign pad beyond c but on the diagonal corridor must block it
    a = S("a", (0, 0), (5, 0), width=0.2)
    b = S("b", (5, 0), (5, 5), width=0.2)
    assert rcl.find_corners([a, b], [], [], EMPTY)[1], "control must chamfer"
    pad = PD((4.55, 0.25), net="OTHER", half=0.05)
    assert rcl.find_corners([a, b], [], [pad], EMPTY)[1] == []


def test_corner_segment_used_only_once():
    # zig-zag: b forms 90-deg corners with both a and c; only one chamfer
    a = S("a", (0, 0), (5, 0), width=0.5)
    b = S("b", (5, 0), (5, 5), width=0.5)
    c = S("c", (5, 5), (10, 5), width=0.5)
    ops, corners = rcl.find_corners([a, b, c], [], [], EMPTY)
    assert len(corners) == 1
    assert len([o for o in ops if o["op"] == "remove"]) == 2


def test_corner_keeps_tee_made_by_planned_leg():
    # a snap removed the tee's third arm and planned a new leg from the same
    # joint: the elbow left behind is still a tee, so no chamfer (a chamfer
    # would move the joint and strand the planned leg)
    leg = S("", (5, 0), (5, -5), width=0.5)
    assert rcl.find_corners([L1, L2], [], [], EMPTY)[1], "control"
    assert rcl.find_corners([L1, L2], [], [], EMPTY, attach=[leg])[1] == []
    # a planned leg meeting one bare segment end is not an elbow either
    assert rcl.find_corners([L1], [], [], EMPTY, attach=[leg])[1] == []


# ============================================================ pure: parse + CLI

def _fp(ref, x, y, pads=""):
    return (f'  (footprint "t:{ref}" (layer "F.Cu")\n    (at {x} {y})\n'
            f'    (property "Reference" "{ref}" (at 0 0 0))\n{pads})\n')


def _pad(num, x, y, net):
    return (f'    (pad "{num}" smd rect (at {x} {y}) (size 1 1)'
            f' (layers "F.Cu") (net "{net}"))\n')


def _seg(uuid, a, b, width=0.25, layer="F.Cu", net='(net "VCC")'):
    return (f'  (segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]})'
            f' (width {width}) (layer "{layer}") {net} (uuid "{uuid}"))\n')


def _pcb(tmp_path_factory, name, body, w=60.0, h=40.0):
    text = f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (net 0 "")
  (net 1 "VCC")
  (setup)
  (gr_rect (start 0 0) (end {w} {h}) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body})
"""
    p = tmp_path_factory.mktemp(name) / f"{name}.kicad_pcb"
    p.write_text(text, encoding="utf-8")
    return p


def _dirty_synthetic(tmp_path_factory, name):
    """One dangling stub (numeric net ref) + one clean 90-deg corner."""
    body = _fp("U1", 10, 10, pads=_pad("1", 0, 0, "VCC"))
    body += _fp("R1", 20, 10, pads=_pad("1", 0, 0, "VCC"))
    body += _fp("R2", 24, 14, pads=_pad("1", 0, 0, "VCC"))
    body += _seg("aaaa1111", (10, 10), (12, 10), net="(net 1)")  # stub
    body += _seg("bbbb1111", (20, 10), (24, 10))                 # leg 1
    body += _seg("cccc1111", (24, 10), (24, 14))                 # leg 2
    body += ('  (via (at 30 30) (size 0.6) (drill 0.3)'
             ' (layers "F.Cu" "B.Cu") (net 1) (uuid "eeee1111"))\n')
    return _pcb(tmp_path_factory, name, body)


def test_no_pass_changes_locked_copper(tmp_path_factory):
    """Each pass has one thing to do on this board; with that copper locked
    it does nothing, and a locked off-angle track is listed as left."""
    segs = [("stub1", (10, 10), (12, 10)),                      # dangling
            ("corn1", (20, 10), (24, 10)), ("corn2", (24, 10), (24, 14)),
            ("jogs1", (10, 20), (15, 20)), ("jogs2", (15, 20), (15.1, 20.1)),
            ("jogs3", (15.1, 20.1), (20, 20.1)),                # dejog
            ("part1", (10, 25), (15, 25)), ("part2", (15, 25), (20, 25)),
            ("skew1", (10, 30), (20, 31)),                      # off-angle
            ("loop1", (40, 20), (46, 20)), ("loop2", (46, 20), (46, 21)),
            ("loop3", (46, 21), (40, 21)), ("loop4", (40, 21), (40, 20))]
    pads = [(10, 10), (20, 10), (24, 14), (10, 20), (20, 20.1), (10, 25),
            (20, 25), (10, 30), (20, 31), (40, 20), (46, 21)]
    body = "".join(_fp(f"R{i}", x, y, pads=_pad("1", 0, 0, "VCC"))
                   for i, (x, y) in enumerate(pads))
    body += "".join(_seg(u, a, b) for u, a, b in segs)
    body += ('  (via (at 30 30) (size 0.6) (drill 0.3)'
             ' (layers "F.Cu" "B.Cu") (net 1) (uuid "viaa1"))\n')

    def plan(text, name):
        p = _pcb(tmp_path_factory, name, text)
        return rcl.run(["--pcb", str(p), "--dry-run", "--dejog"])[0]

    free = plan(body, "free")
    for k in ("dangling_segments", "dangling_vias", "loops_broken",
              "off_angle_snapped", "jogs_merged", "splits_joined",
              "corners_smoothed"):
        assert free[k] >= 1, k
    held = plan(body.replace(" (uuid", " (locked yes) (uuid"), "held")
    assert held["ops"] == []
    assert [(x["uuid"], x["reason"]) for x in held["off_angle_left"]] == [
        ("skew1", "locked")]
    # one locked piece holds its own jog, corner and split; the rest goes on
    for u in ("jogs2", "corn1", "part1"):
        one = plan(body.replace(f'(uuid "{u}")',
                                f'(locked yes) (uuid "{u}")'), f"one-{u}")
        gone = {o.get("uuid") for o in one["ops"]}
        assert u not in gone and "stub1" in gone


def _ring_board(tmp_path_factory, name, net):
    """Two pads joined by two parallel tracks (a 6 x 1 mm ring) of one net."""
    pads = "".join(_fp(f"R{i}", x, y, pads=_pad("1", 0, 0, net))
                   for i, (x, y) in enumerate([(40, 20), (46, 21)]))
    segs = [("ring1", (40, 20), (46, 20)), ("ring2", (46, 20), (46, 21)),
            ("ring3", (46, 21), (40, 21)), ("ring4", (40, 21), (40, 20))]
    return _pcb(tmp_path_factory, name, pads + "".join(
        _seg(u, a, b, net=f'(net "{net}")') for u, a, b in segs))


def _cleanup(pcb, cons=None, *flags):
    args = ["--pcb", str(pcb), "--dry-run", *flags]
    if cons is not None:
        c = pcb.parent / "constraints.json"
        c.write_text(json.dumps(cons), "utf-8")
        args += ["--constraints", str(c)]
    return rcl.run(args)[0]


@pytest.mark.parametrize("cons", [
    {"power": [{"net": "VCC", "current_a": 1.0}]},
    {"power_paths": [{"net": "VCC", "from": "R0", "to": "R1",
                      "current_a": 1.0}]}])
def test_parallel_power_tracks_keep_their_loop(tmp_path_factory, cons):
    """Two tracks side by side share a rail's current; breaking the ring
    halves the copper and leaves every connection intact, so no later check
    of connections would notice."""
    pcb = _ring_board(tmp_path_factory, "ring", "VCC")
    held = _cleanup(pcb, cons)
    assert held["loops_broken"] == 0
    free = _cleanup(pcb, {})
    assert (free["loops_broken"], free["loops_kept"]) == (1, {})
    assert held["loops_kept"] == {"VCC": 1}


def test_derived_power_net_keeps_its_loop(monkeypatch, tmp_path_factory):
    """A net only check_power_path knows carries current (past a fuse, a USB
    PD input) is as protected as a listed one."""
    import check_power_path
    pcb = _ring_board(tmp_path_factory, "ringd", "VCC")
    monkeypatch.setattr(check_power_path, "planned_paths",
                        lambda *a, **k: [{"net": "VCC"}])
    assert _cleanup(pcb, {})["loops_kept"] == {"VCC": 1}


def test_kept_net_keeps_its_loop_and_corner(tmp_path_factory):
    """--keep-net and a matched net promise the shape stays: no loop broken,
    no chamfer (it shortens the net)."""
    ring = _ring_board(tmp_path_factory, "ringk", "VCC")
    assert _cleanup(ring, None, "--keep-net", "VCC")["ops"] == []
    pads = "".join(_fp(f"R{i}", x, y, pads=_pad("1", 0, 0, "VCC"))
                   for i, (x, y) in enumerate([(20, 10), (24, 14)]))
    bend = _pcb(tmp_path_factory, "bendk", pads
                + _seg("corn1", (20, 10), (24, 10))
                + _seg("corn2", (24, 10), (24, 14)))
    assert _cleanup(bend)["corners_smoothed"] == 1
    assert _cleanup(bend, None, "--keep-net", "VCC")["ops"] == []
    cons = {"length_match": [{"name": "g", "nets": ["VCC"],
                              "tolerance_mm": 0.1}]}
    assert _cleanup(bend, cons)["ops"] == []


def test_parse_items(tmp_path_factory):
    p = _dirty_synthetic(tmp_path_factory, "parse")
    segs, vias = rcl.parse_items(p, ["F.Cu", "B.Cu"])
    assert [s.uuid for s in segs] == ["aaaa1111", "bbbb1111", "cccc1111"]
    assert all(s.net == "VCC" for s in segs)  # numeric + string forms
    assert segs[0].a == (10.0, 10.0) and segs[0].b == (12.0, 10.0)
    assert segs[0].width == 0.25 and segs[0].layer == "F.Cu"
    assert len(vias) == 1
    v = vias[0]
    assert v.uuid == "eeee1111" and v.net == "VCC"
    assert v.layers == ("F.Cu", "B.Cu") and v.size == 0.6 and v.drill == 0.3


def test_dry_run_plan_and_determinism(tmp_path_factory):
    p = _dirty_synthetic(tmp_path_factory, "dryrun")
    raw = p.read_bytes()
    p1, _ = rcl.run(["--pcb", str(p), "--dry-run"])
    p2, _ = rcl.run(["--pcb", str(p), "--dry-run"])
    assert _plan(p1) == _plan(p2)
    assert p.read_bytes() == raw  # dry-run never touches the board
    assert p1["status"] == "pass" and p1["dry_run"] is True
    # stub removed (via at 30,30 is isolated -> also dangling), corner smoothed
    assert p1["dangling_segments"] == 1
    assert p1["dangling_vias"] == 1
    assert p1["loops_broken"] == 0
    assert p1["corners_smoothed"] == 1
    kinds = [o["op"] for o in p1["ops"]]
    assert kinds.count("remove") == 4 and kinds.count("add_track") == 3
    removed = {o["uuid"] for o in p1["ops"] if o["op"] == "remove"}
    assert removed == {"aaaa1111", "eeee1111", "bbbb1111", "cccc1111"}
    diag = [o for o in p1["ops"] if o["op"] == "add_track"
            and o["start"] == [23.5, 10.0] and o["end"] == [24.0, 10.5]]
    assert diag, p1["ops"]  # c = min(4/3, 0.5, 1.0) = 0.5


def test_no_smooth_flag(tmp_path_factory):
    p = _dirty_synthetic(tmp_path_factory, "nosmooth")
    payload, _ = rcl.run(["--pcb", str(p), "--dry-run", "--no-smooth"])
    assert payload["corners_smoothed"] == 0
    assert all(o["op"] == "remove" for o in payload["ops"])
    assert len(payload["ops"]) == 2  # stub + isolated via only


def test_cli_contract(tmp_path_factory, tmp_path):
    assert rcl.main(["--pcb", "no/such/board.kicad_pcb"]) == 2
    p = _dirty_synthetic(tmp_path_factory, "clicheck")
    rep = tmp_path / "r.json"
    rc = rcl.main(["--pcb", str(p), "--dry-run", "--out-report", str(rep)])
    assert rc == 0
    r = json.loads(rep.read_text("utf-8"))
    assert r["script"] == "route_cleanup" and r["status"] == "pass"
    for k in ("counts", "violations", "dangling_removed", "loops_broken",
              "corners_smoothed", "ops", "drc_before", "drc_after"):
        assert k in r, k


# ============================================================ smoke: corpus

@pytest.fixture(scope="session")
def cli() -> Path:
    c = env.find_kicad_cli()
    if c is None:
        pytest.skip("kicad-cli not installed")
    return c


def _clear(shape, cu, extras, *own):
    z = cu
    for p in own:
        z = z.difference(p.buffer(0.02))
    if shape.intersects(z):
        return False
    return not any(shape.intersects(e) for e in extras)


def _r3(p):
    return (round(p[0], 3), round(p[1], 3))


@pytest.fixture(scope="session")
def dirty_board(cli, tmp_path_factory) -> dict:
    """Placed-unrouted blinky2 with injected dirt (stub, loop, corner)."""
    import board_init
    import place_seed
    import route_edit

    d = tmp_path_factory.mktemp("cleanup")
    rc = board_init.main([
        "--netlist", str(S7 / "blinky2" / "kicad" / "blinky2.net"),
        "--name", "blinky2", "--out", str(d / "kicad"), "--layers", "2",
        "--schematic", str(GOLDEN / "blinky2" / "blinky2.kicad_sch"),
        # the injected dirt runs along the edge, where default GND holes sit
        "--mounting-holes", "0"])
    assert rc == 0
    pcb = d / "kicad" / "blinky2.kicad_pcb"
    for name in ("constraints.json", "decoupling.json"):
        shutil.copy2(GOLDEN / "blinky2" / name, pcb.parent / name)
    payload, _ = place_seed.run([
        "--pcb", str(pcb), "--ops-out", str(d / "seed_ops.json"), "--apply"])
    assert payload["status"] == "pass"

    bg = geom.BoardGeom.from_file(pcb)
    cu = bg.layer_copper("F.Cu")
    inner = bg.outline.buffer(-1.2)
    extras: list = []
    gnd = sorted(bg.pads_of(net="GND", layer="F.Cu"),
                 key=lambda p: p.center)
    assert len(gnd) >= 3

    # ---- 1. dangling stub off a real GND pad, into free space
    stub = None
    for pad in gnd:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            end = _r3((pad.center[0] + 2.5 * dx, pad.center[1] + 2.5 * dy))
            line = LineString([pad.center, end])
            if inner.covers(Point(end)) and _clear(line.buffer(0.5), cu,
                                                   extras, pad.poly):
                stub = (pad, end)
                break
        if stub:
            break
    assert stub, "no clear direction for the dangling stub"
    stub_pad, stub_end = stub
    extras.append(LineString([stub_pad.center, stub_end]).buffer(0.3))

    # ---- 2. pure track loop: 6x1 rectangle anchored at a GND pad, plus a
    # chain from the adjacent corner to a second GND pad
    rect = None
    for p1 in gnd:
        if p1 is stub_pad:
            continue
        P = _r3(p1.center)
        for sx in (1, -1):
            for sy in (1, -1):
                A = (round(P[0] + 6.0 * sx, 3), P[1])
                B = (A[0], round(A[1] + 1.0 * sy, 3))
                C = (P[0], round(P[1] + 1.0 * sy, 3))
                ring = LineString([P, A, B, C, P]).buffer(0.6)
                if ring.within(inner) and _clear(ring, cu, extras, p1.poly):
                    rect = (p1, P, A, B, C)
                    break
            if rect:
                break
        if rect:
            break
    assert rect, "no clear placement for the loop rectangle"
    p1, P, A, B, C = rect
    ring = LineString([P, A, B, C, P]).buffer(0.6)
    extras.append(ring)
    chain_to = None
    others = sorted((p for p in gnd if p is not stub_pad and p is not p1),
                    key=lambda p: math.dist(A, p.center))
    for p2 in others:
        line = LineString([A, p2.center])
        sh = line.buffer(0.4).difference(Point(A).buffer(0.9))
        if _clear(sh, cu, extras, p2.poly):
            chain_to = p2
            break
    if chain_to is None:
        chain_to = others[0]  # accept a crossing chain; assertions hold
    extras.append(LineString([A, chain_to.center]).buffer(0.3))

    # ---- 3. clean 90-deg corner between two same-net pads
    corner = None
    used = {id(stub_pad), id(p1), id(chain_to)}
    all_pads = bg.pads_of(layer="F.Cu")
    for net in ("+3V3", "GND"):
        cand = [p for p in sorted(bg.pads_of(net=net, layer="F.Cu"),
                                  key=lambda p: p.center)
                if id(p) not in used]
        for q in cand:
            for r in cand:
                if q is r:
                    continue
                e = (round(r.center[0], 3), round(q.center[1], 3))
                lx = abs(e[0] - q.center[0])
                ly = abs(e[1] - r.center[1])
                if lx < 2.6 or ly < 2.6 or not inner.covers(Point(e)):
                    continue
                if any(p.poly.distance(Point(e)) <= 1.6 for p in all_pads):
                    continue
                sh = LineString([q.center, e]).buffer(0.8).union(
                    LineString([e, r.center]).buffer(0.8))
                if _clear(sh, cu, extras, q.poly, r.poly):
                    corner = (net, q, r, e)
                    break
            if corner:
                break
        if corner:
            break
    assert corner, "no clear L-path found for the corner fixture"
    cnet, q, r, e = corner

    ops = [
        {"op": "add_track", "start": list(_r3(stub_pad.center)),
         "end": list(stub_end), "width": 0.25, "layer": "F.Cu",
         "net": "GND"},
    ]
    for a, b in ((P, A), (A, B), (B, C), (C, P)):
        ops.append({"op": "add_track", "start": list(a), "end": list(b),
                    "width": 0.4, "layer": "F.Cu", "net": "GND"})
    ops.append({"op": "add_track", "start": list(A),
                "end": list(_r3(chain_to.center)), "width": 0.3,
                "layer": "F.Cu", "net": "GND"})
    ops.append({"op": "add_track", "start": list(_r3(q.center)),
                "end": list(e), "width": 0.25, "layer": "F.Cu", "net": cnet})
    ops.append({"op": "add_track", "start": list(e),
                "end": list(_r3(r.center)), "width": 0.25, "layer": "F.Cu",
                "net": cnet})
    results = route_edit.apply_ops(pcb, ops)
    assert all(x["status"] == "added" for x in results), results
    uuids = [x["uuid"] for x in results]
    return {
        "pcb": pcb,
        "stub": uuids[0],
        "rect": uuids[1:5],
        "chain": uuids[5],
        "corner": uuids[6:8],
        "corner_net": cnet,
    }


@pytest.mark.smoke
def test_cleanup_acceptance_blinky2(dirty_board, tmp_path):
    pcb = dirty_board["pcb"]

    # dry-run twice: identical plans, board untouched
    raw = pcb.read_bytes()
    # --no-snap: this tests the hygiene and corner passes; the off-angle
    # "chain" track is the fixture's keep-me item, and the snap has its own
    # tests.
    p1, _ = rcl.run(["--pcb", str(pcb), "--dry-run", "--no-snap"])
    p2, _ = rcl.run(["--pcb", str(pcb), "--dry-run", "--no-snap"])
    assert _plan(p1) == _plan(p2)
    assert pcb.read_bytes() == raw
    assert p1["dangling_segments"] == 1 and p1["dangling_vias"] == 0
    assert p1["loops_broken"] == 1
    assert p1["corners_smoothed"] == 1
    # T6: after the loop breaks, its two remaining short sides orphan IFF
    # the victim was a middle side (uuid tie-break decides which 6 mm side
    # loses, so both outcomes are legal); orphans are then removed too.
    orphans = p1["orphaned_after_loops"]
    assert orphans in (0, 2)
    planned = {o["uuid"] for o in p1["ops"] if o["op"] == "remove"}
    assert dirty_board["stub"] in planned
    assert len(planned & set(dirty_board["rect"])) == 1 + orphans
    assert set(dirty_board["corner"]) <= planned
    assert dirty_board["chain"] not in planned

    net = dirty_board["corner_net"]
    bg0 = geom.BoardGeom.from_file(pcb)
    n_before = len(bg0.tracks_of(net=net, layer="F.Cu"))
    len_before = sum(t.length for t in bg0.tracks_of(net=net, layer="F.Cu"))

    # the real thing
    rep = tmp_path / "cleanup.json"
    rc = rcl.main(["--pcb", str(pcb), "--no-snap", "--out-report", str(rep)])
    r = json.loads(rep.read_text("utf-8"))
    assert rc == 0 and r["status"] == "pass", r
    # stub + loop side (+ orphaned short sides) + (2 removes + 3 adds)
    assert r["ops_applied"] == 7 + r["orphaned_after_loops"]
    assert r["drc_after"]["unconnected"] <= r["drc_before"]["unconnected"]
    assert r["drc_after"]["errors"] <= r["drc_before"]["errors"]
    assert "dangling_flagged" in r["drc_before"]
    assert r["refilled"] is False  # placed-unrouted blinky2 has no zones

    text = pcb.read_text("utf-8")
    assert dirty_board["stub"] not in text                      # stub gone
    assert sum(u in text for u in dirty_board["rect"]) == \
        3 - r["orphaned_after_loops"]                           # loop broken
    assert dirty_board["chain"] in text                         # chain kept
    assert all(u not in text for u in dirty_board["corner"])    # chamfered

    bg1 = geom.BoardGeom.from_file(pcb)
    tr = bg1.tracks_of(net=net, layer="F.Cu")
    assert len(tr) == n_before + 1          # 2 legs -> 2 short legs + diagonal
    assert sum(t.length for t in tr) < len_before - 0.05  # corner got shorter


# ============================================== a try that makes it worse

def _hit(check, severity, *items, source="drc"):
    """One DRC finding as kc.run_drc gives it; items: (text, pos)."""
    return rcl.kc.normalize_violation(
        {"type": check, "severity": severity, "description": check,
         "items": [{"description": d, "pos": {"x": x, "y": y}}
                   for d, (x, y) in items]}, source)


def _drc(*hits):
    return {"violations": list(hits), "counts": rcl.kc.summarize(list(hits))}


def _two_skews(tmp_path_factory, name, nets=("VCC", "GND")):
    """Two off-angle tracks, on two nets, each between two pads."""
    ends = [(net, (10, y), (20, y + 1))
            for net, y in zip(nets, range(10, 40, 10))]
    body = "".join(_fp(f"R{i}{j}", *p, pads=_pad("1", 0, 0, net))
                   for i, (net, *ps) in enumerate(ends)
                   for j, p in enumerate(ps))
    for i, (net, a, b) in enumerate(ends):
        body += _seg(f"skew-{i if nets.count(net) > 1 else net}",
                     a, b, net=f'(net "{net}")')
    return _pcb(tmp_path_factory, name, body)


def _judged(monkeypatch, pcb, judge):
    """Run the cleanup with the board edit done on the text and `judge(text,
    try)` in the place of KiCad's DRC (try 0 is the DRC before)."""
    calls: list[str] = []

    def apply_ops(path, ops):
        gone = {o["uuid"] for o in ops if o["op"] == "remove"}
        rows = [ln for ln in path.read_text("utf-8").splitlines(True)
                if not any(f'(uuid "{u}")' in ln for u in gone)]
        rows[-1:-1] = [_seg(f"new{i}", o["start"], o["end"], o["width"],
                            o["layer"], f'(net "{o["net"]}")')
                       for i, o in enumerate(ops) if o["op"] == "add_track"]
        path.write_text("".join(rows), encoding="utf-8")
        return [{"status": "removed" if o["op"] == "remove" else "added"}
                for o in ops]

    def run_drc(_cli, path, **_kw):
        assert path != pcb          # KiCad gets a copy, never the board
        calls.append(path.read_text("utf-8"))
        return judge(calls[-1], len(calls) - 1)
    monkeypatch.setattr(rcl.kc, "resolve_cli", lambda: "cli")
    monkeypatch.setattr(rcl.kc, "run_drc", run_drc)
    monkeypatch.setattr(rcl.route_edit, "apply_ops", apply_ops)
    return rcl.run(["--pcb", str(pcb), "--snap-only"])[0], calls


NEW_HITS = {
    "error": lambda net, at: _hit(
        "track_width", "error", (f"Track [{net}] on F.Cu", at)),
    "open": lambda net, at: _hit(
        "unconnected_items", "warning", (f"Track [{net}] on F.Cu", at),
        source="unconnected"),
    "loose end": lambda net, at: _hit(
        "track_dangling", "warning", (f"Track [{net}] on F.Cu", at)),
}


@pytest.mark.parametrize("kind", NEW_HITS)
def test_a_piece_that_makes_the_board_worse_is_put_back(
        kind, tmp_path_factory, monkeypatch):
    """The tester board: one snapped leg broke a width rule, and a finished
    cleanup of 500 tracks was left on disk as a regression. Only that track
    goes back; the other net's keeps its fix. An error the cleanup takes
    away elsewhere does not pay for the new one."""
    pcb = _two_skews(tmp_path_factory, "oneworse")
    old = NEW_HITS["error"]("GND", (15, 20.5))

    def judge(text, _n):
        out = [] if "skew-GND" not in text else [old]
        return _drc(*out, *([] if "skew-VCC" in text
                            else [NEW_HITS[kind]("VCC", (10, 10))]))
    r, calls = _judged(monkeypatch, pcb, judge)
    text = pcb.read_text("utf-8")
    assert r["status"] == "pass" and not r["put_back"]
    assert "skew-VCC" in text and "skew-GND" not in text
    assert text == calls[-1]                       # what DRC judged is there
    assert (r["tries"], len(calls)) == (2, 3)
    assert [h["uuid"] for h in r["held"]] == ["skew-VCC"]
    assert [c["nets"] for c in r["put_back_for"]] == [["VCC"]]
    assert [(x["uuid"], x["reason"]) for x in r["off_angle_left"]] == [
        ("skew-VCC", "put_back")]
    assert r["drc_after"]["errors"] == 0 and r["off_angle_snapped"] == 1


def test_the_near_piece_goes_back_first_then_all_it_may_be(
        tmp_path_factory, monkeypatch):
    """The finding names a VCC track but comes from the GND one beside it.
    Holding the named one does not settle it, so the next try holds the rest
    of the net and what lies beside at once; tries are few."""
    pcb = _two_skews(tmp_path_factory, "widen", ("VCC", "GND", "VCC"))
    monkeypatch.setattr(rcl, "PUT_BACK_MM", 11.0)
    r, calls = _judged(monkeypatch, pcb, lambda text, n: _drc(
        *[] if "skew-GND" in text else [NEW_HITS["error"]("VCC", (10, 10))]))
    assert [u in calls[2] for u in ("skew-0", "skew-GND", "skew-2")] == [
        True, False, False]
    assert r["tries"] == 2 and not r["put_back"]   # the 3rd plan is empty
    assert [h["uuid"] for h in r["held"]] == ["skew-0", "skew-2", "skew-GND"]
    assert pcb.read_text("utf-8") == calls[0]


def test_a_board_no_try_leaves_clean_is_put_back_whole(
        tmp_path_factory, monkeypatch):
    pcb = _two_skews(tmp_path_factory, "allworse")
    raw = pcb.read_bytes()
    # wrong on a net the cleanup never touched, far from both tracks
    hit = _hit("clearance", "error", ("Track [NC1] on F.Cu", (50, 35)))
    r, _ = _judged(monkeypatch, pcb, lambda t, n: _drc(*[hit] * (n > 0)))
    assert pcb.read_bytes() == raw
    assert r["status"] == "violations" and r["put_back"]
    v, = r["violations"]
    assert v["kind"] == "cleanup_regression" and v["pos"] == [50, 35]
    assert v["drc_after"]["errors"] == 1
    assert (r["ops"], r["ops_applied"], r["off_angle_snapped"]) == ([], 0, 0)
    # both slanted tracks are on the board again, so both are left
    assert {x["uuid"] for x in r["off_angle_left"]} == {"skew-VCC", "skew-GND"}
    assert r["drc_after"] == r["drc_before"]


def test_the_tries_end(tmp_path_factory, monkeypatch):
    """A finding that comes with every edit, each time beside another piece."""
    pcb = _two_skews(tmp_path_factory, "endless")
    raw = pcb.read_bytes()
    monkeypatch.setattr(rcl, "PUT_BACK_ROUNDS", 1)
    r, calls = _judged(monkeypatch, pcb, lambda t, n: _drc(
        *[NEW_HITS["error"]("VCC", (10, 10))] * (n > 0)))
    assert r["put_back"] and r["tries"] == 1 and len(calls) == 2
    assert pcb.read_bytes() == raw


def _term():
    os.kill(os.getpid(), signal.SIGTERM)
    time.sleep(5)               # the signal arrives before this ends


@pytest.mark.parametrize("stop", [
    RuntimeError("no DRC"), KeyboardInterrupt(), _term,
    {"violations": [{"no": "check"}]}], ids=[
        "error", "ctrl-c", "sigterm", "unreadable report"])
def test_a_run_that_stops_halfway_leaves_the_board_as_it_was(
        stop, tmp_path_factory, monkeypatch):
    pcb = _two_skews(tmp_path_factory, "stopped")
    raw = pcb.read_bytes()

    def judge(text, n):
        if n:
            assert text.encode() != raw
            if stop is _term:
                stop()
            if isinstance(stop, dict):
                return stop
            raise stop
        return _drc()
    beside = set(pcb.parent.iterdir())
    was = signal.getsignal(signal.SIGTERM)
    # in case the run does not catch it: this test fails, not the test run
    signal.signal(signal.SIGTERM, lambda *_: None)
    mine = signal.getsignal(signal.SIGTERM)
    try:
        with pytest.raises(
                (rcl.CheckError, KeyboardInterrupt, SystemExit)) as e:
            _judged(monkeypatch, pcb, judge)
        assert signal.getsignal(signal.SIGTERM) is mine
    finally:
        signal.signal(signal.SIGTERM, was)
    if stop is _term:
        assert e.value.code == 143
    assert pcb.read_bytes() == raw
    assert set(pcb.parent.iterdir()) == beside


def test_the_board_is_whole_and_untouched_until_the_cleaned_one_is_in(
        tmp_path_factory, monkeypatch):
    """A kill -9 runs no clean-up code, so at no moment may the board on disk
    be anything but the old one or the judged one."""
    pcb = _two_skews(tmp_path_factory, "untouched")
    raw, seen = pcb.read_bytes(), []
    replace = os.replace

    def swap(src, dst):
        if Path(dst) == pcb:
            seen.append((pcb.read_bytes(), Path(src).read_text("utf-8")))
        return replace(src, dst)
    monkeypatch.setattr(rcl.os, "replace", swap)

    def judge(_text, _n):
        assert pcb.read_bytes() == raw
        return _drc()
    r, calls = _judged(monkeypatch, pcb, judge)
    assert r["off_angle_snapped"] == 2
    assert seen == [(raw, calls[-1])] and pcb.read_text("utf-8") == calls[-1]


def test_a_board_somebody_saved_meanwhile_is_kept(
        tmp_path_factory, monkeypatch):
    pcb = _two_skews(tmp_path_factory, "meanwhile")
    beside = set(pcb.parent.iterdir())

    def judge(_text, n):
        if n:
            pcb.write_bytes(b"their work")
        return _drc()
    with pytest.raises(rcl.CheckError, match="changed by somebody else"):
        _judged(monkeypatch, pcb, judge)
    assert pcb.read_bytes() == b"their work"
    assert set(pcb.parent.iterdir()) == beside


def test_no_room_for_the_cleaned_board_leaves_the_old_one(
        tmp_path_factory, monkeypatch):
    pcb = _two_skews(tmp_path_factory, "full")
    raw, beside = pcb.read_bytes(), set(pcb.parent.iterdir())

    def copyfile(_src, dst):
        Path(dst).write_bytes(raw[:100])
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(rcl.shutil, "copyfile", copyfile)
    with pytest.raises(OSError, match="No space left"):
        _judged(monkeypatch, pcb, lambda *_: _drc())
    assert pcb.read_bytes() == raw and set(pcb.parent.iterdir()) == beside


def test_the_copy_finds_what_the_board_finds(tmp_path):
    """Libraries are named from the project's folder (`${KIPRJMOD}/../lib`):
    without them KiCad judges the copy by other rules than the board."""
    ws = tmp_path / "ws" / "kicad"
    ws.mkdir(parents=True)
    (ws.parent / "lib").mkdir()
    (ws.parent / "lib" / "a.txt").write_text("lib")
    for name in ("b.kicad_pro", "b.kicad_dru", "fp-lib-table", "fp-info-cache",
                 "~b.kicad_pcb.lck"):
        (ws / name).write_text(name)
    pcb = ws / "b.kicad_pcb"
    pcb.write_text("old")
    with rcl.staged(pcb, b"raw") as copy:
        assert copy.name == pcb.name and copy.read_bytes() == b"raw"
        assert (copy.parent / "../lib/a.txt").read_text() == "lib"
        assert (copy.parent / "fp-lib-table").read_text() == "fp-lib-table"
        assert {p.name for p in copy.parent.iterdir()} == {
            pcb.name, "b.kicad_pro", "b.kicad_dru", "fp-lib-table"}
        # what KiCad may write is a copy, not a way back to the real file
        for ext in (".kicad_pro", ".kicad_dru", ".kicad_pcb"):
            assert not copy.with_suffix(ext).is_symlink()
    assert not copy.parent.parent.exists() and pcb.read_text() == "old"
    assert (ws.parent / "lib" / "a.txt").exists()


@pytest.mark.parametrize("up", [1, 2, 3])
def test_the_copy_finds_libraries_further_up(up, tmp_path):
    """A repo of many boards keeps its library beside `boards/`, two or three
    folders above each board."""
    ws = tmp_path / "top" / "repo" / "boards" / "b" / "kicad"
    ws.mkdir(parents=True)
    rel = "../" * up + "lib"
    (ws / rel).mkdir()
    (ws / rel / "a.txt").write_text("lib")
    (ws / "sym-lib-table").write_text(f'(uri "${{KIPRJMOD}}/{rel}/x.sym")')
    pcb = ws / "b.kicad_pcb"
    pcb.write_text("old")
    with rcl.staged(pcb, b"raw") as copy:
        assert (copy.parent / rel / "a.txt").read_text() == "lib"
        assert not copy.parent.is_symlink() and copy.read_bytes() == b"raw"
        assert copy.resolve() == copy
    assert (ws / rel / "a.txt").exists() and pcb.read_text() == "old"


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write anything")
@pytest.mark.parametrize("what", ["board", "folder"])
def test_a_board_that_may_not_be_written_is_refused_first(
        what, tmp_path_factory, monkeypatch):
    pcb = _two_skews(tmp_path_factory, "readonly")
    p = pcb if what == "board" else pcb.parent
    mode = p.stat().st_mode
    p.chmod(mode & ~0o222)
    try:
        with pytest.raises(rcl.CheckError, match="may not be written"):
            _judged(monkeypatch, pcb, lambda *_: pytest.fail("DRC ran"))
    finally:
        p.chmod(mode)


@pytest.mark.parametrize("at", [0, 1], ids=["before", "after"])
def test_a_failed_drc_names_the_board_not_the_copy(
        at, tmp_path_factory, monkeypatch):
    pcb = _two_skews(tmp_path_factory, "named")

    def drc(_cli, board, **_kw):
        if n.append(1) or len(n) > at:
            raise RuntimeError(f"no DRC of {board}")
        return _drc()
    n: list[int] = []
    monkeypatch.setattr(rcl.kc, "resolve_cli", lambda: "cli")
    monkeypatch.setattr(rcl.kc, "run_drc", drc)
    monkeypatch.setattr(rcl.route_edit, "apply_ops",
                        lambda _p, ops: [{"status": "removed"}] * len(ops))
    with pytest.raises(rcl.CheckError) as e:
        rcl.run(["--pcb", str(pcb), "--snap-only"])
    assert f"no DRC of {pcb}" in str(e.value)
    assert "aiee_cleanup_" not in str(e.value)


def test_the_cleaned_board_keeps_the_files_mode_and_is_flushed(
        tmp_path_factory, monkeypatch):
    pcb = _two_skews(tmp_path_factory, "mode")
    pcb.chmod(0o640)
    events, fsync, replace = [], os.fsync, os.replace
    monkeypatch.setattr(rcl.os, "fsync",
                        lambda fd: (events.append("fsync"), fsync(fd)))
    monkeypatch.setattr(rcl.os, "replace",
                        lambda *a: (events.append("replace"), replace(*a)))
    _judged(monkeypatch, pcb, lambda *_: _drc())
    assert pcb.stat().st_mode & 0o777 == 0o640
    assert events[-2:] == ["fsync", "replace"]


def test_a_skipped_snap_pass_does_not_say_nothing_is_left(
        tmp_path_factory):
    pcb = _two_skews(tmp_path_factory, "nosnap")
    r, _ = rcl.run(["--pcb", str(pcb), "--no-snap", "--dry-run"])
    assert r["off_angle_left"] is None


def test_new_findings_are_counted_per_check_and_net():
    err = NEW_HITS["error"]
    a, b = err("VCC", (1, 1)), err("GND", (5, 5))
    assert rcl.new_findings(_drc(a, b), _drc(b, a)) == []
    # the same count on the same net somewhere else is not a new finding
    assert rcl.new_findings(_drc(a), _drc(err("VCC", (9, 9)))) == []
    # one more on the net: the one at a place not named before is the new one
    c = err("VCC", (9, 9))
    assert rcl.new_findings(_drc(a), _drc(a, c)) == [c]
    # other warnings (silk, courtyard) are not the cleanup's to judge
    w = _hit("silk_overlap", "warning", ("Track [VCC] on F.Cu", (1, 1)))
    assert rcl.new_findings(_drc(), _drc(w)) == []
    # where KiCad stops listing a check, which nets it names is chance
    cap = rcl.kc.PROBE_CAP_HINT
    assert rcl.new_findings(_drc(*[a] * cap), _drc(*[b] * cap)) == []


def test_a_track_cut_back_is_held_when_kicad_objects(
        tmp_path_factory, monkeypatch):
    """A dead branch the route joins halfway: the plan cuts the track back.
    When KiCad finds the net worse for it, the track keeps its shape."""
    body = (_fp("R1", 10, 10, _pad("1", 0, 0, "VCC"))
            + _fp("R2", 30, 10, _pad("1", 0, 0, "VCC"))
            + _seg("in", (10, 10), (20, 10)) + _seg("tail", (20, 10), (20, 15))
            + _seg("out", (20, 12), (30, 10)))
    pcb = _pcb(tmp_path_factory, "cutback", body)
    args = ["--pcb", str(pcb), "--dry-run", "--no-snap"]
    smooth = rcl.run(args)[0]["ops"]        # the chamfer redraws both tracks
    assert {o["op"] for o in smooth} == {"remove", "add_track"}
    assert max(p[1] for o in smooth if "end" in o
               for p in (o["start"], o["end"])) == 12
    r, _ = rcl.run([*args, "--no-smooth"])
    cut = [{"op": "set_point", "uuid": "tail", "which": "end",
            "to": [20.0, 12.0]}]
    assert r["ops"] == cut and r["dangling_cut_back"] == 1
    items = {"tail": S("tail", (20, 10), (20, 15), net="VCC")}
    hit = [NEW_HITS["loose end"]("VCC", (20, 12))]
    found = rcl.new_findings(_drc(), _drc(*hit))
    assert rcl.pieces_to_hold(found, cut, items, False) == {"tail"}
    bg = geom.BoardGeom.from_file(pcb)
    segs, vias = rcl.parse_items(pcb, bg.copper_layers)[:2]
    plan = rcl.build_plan(bg, segs, vias, smooth=False, snap=False)
    assert plan["op_layers"] == {"F.Cu"}
    assert rcl.build_plan(bg, segs, vias, smooth=False, snap=False,
                          hold={"tail"})["ops"] == []


def test_pieces_to_hold_widens_from_near_to_the_whole_net():
    items = {x.uuid: x for x in [
        S("near", (0, 0), (5, 0)), S("far", (20, 0), (30, 0)),
        S("other", (0, 1), (5, 1), net="M"), V("via", (1, 0))]}
    ops = [{"op": "remove", "uuid": u} for u in items]

    def hold(net, at, whole=False):
        return rcl.pieces_to_hold(
            [_hit("clearance", "error", (f"Track [{net}] on F.Cu", at))],
            ops, items, whole)
    assert hold("N", (0, 0)) == {"near", "via"}
    assert hold("N", (50, 50)) == {"near", "far", "via"}
    assert hold("X", (5, 0.5)) == {"near", "other"}
    assert hold("N", (0, 0), whole=True) == set(items)
    assert hold("X", (50, 50), whole=True) == set()


def _real_ids(text: str) -> str:
    """The two tracks' names as ids KiCad keeps when it loads the board."""
    for i, net in enumerate(("VCC", "GND")):
        text = text.replace(f'"skew-{net}"', f'"{uuid.UUID(int=i + 1)}"')
    return text


@pytest.mark.smoke
def test_a_track_kicad_cannot_find_by_id_is_an_error(cli, tmp_path_factory):
    """KiCad drops a malformed id on load, so the old track would stay
    beside the two new ones. Nothing is cleaned and the board is as found."""
    pcb = _two_skews(tmp_path_factory, "badid")
    was = pcb.read_bytes()
    with pytest.raises(rcl.CheckError, match="knows no track or via"):
        rcl.run(["--pcb", str(pcb), "--snap-only"])
    assert pcb.read_bytes() == was


@pytest.mark.smoke
def test_a_leg_outside_its_neck_zone_is_put_back(cli, tmp_path_factory):
    """KiCad itself as the judge: VCC may be thin only while it crosses the
    zone NECK. The slanted track does; one of the two legs that would
    replace it does not. The GND track has no such rule and is snapped."""
    pcb = _two_skews(tmp_path_factory, "neck")
    text = _real_ids(pcb.read_text("utf-8")).rstrip()
    assert text.endswith(")")
    zone = """  (zone (net 0) (net_name "") (layer "F.Cu") (uuid "neck0001")
    (name "NECK") (hatch edge 0.5) (connect_pads (clearance 0))
    (min_thickness 0.25) (filled_areas_thickness no)
    (keepout (tracks allowed) (vias allowed) (pads allowed)
      (copperpour allowed) (footprints allowed)) (fill)
    (polygon (pts (xy 14 10.2) (xy 16 10.2) (xy 16 10.8) (xy 14 10.8))))
"""
    pcb.write_text(text[:-1] + zone + ")\n", encoding="utf-8")
    pcb.with_suffix(".kicad_dru").write_text(
        """(version 1)
(rule thin_only_in_neck (constraint track_width (min 0.5mm))
  (condition "A.NetName == 'VCC' && !A.intersectsArea('NECK')"))
""", encoding="utf-8")
    r, _ = rcl.run(["--pcb", str(pcb), "--snap-only"])
    assert r["status"] == "pass", r["violations"]
    assert [h["net"] for h in r["held"]] == ["VCC"], r
    assert r["put_back_for"][0]["check"] == "track_width"
    pieces = {net: sorted(tuple(sorted((round(x, 3), round(y, 3))
                                       for x, y in t.shape.coords))
                          for t in geom.load_board(pcb).tracks_of(net))
              for net in ("VCC", "GND")}
    assert pieces["VCC"] == [((10, 10), (20, 11))]
    assert pieces["GND"] == [((10, 20), (11, 21)), ((11, 21), (20, 21))]
    assert r["drc_after"]["errors"] <= r["drc_before"]["errors"]


# ============================================================ #1531: stub trim

def _escape(routed: bool):
    """A ball's escape: a pad, an F.Cu dog-bone to a via, an In2.Cu stub out
    of the ball field. routed: the maze later carried the net on from the
    stub's end, through a second via to the connector pad."""
    pads = [PD((0, 0)), PD((6, 0), layers=("F.Cu",))]
    segs = [S("dog", (0, 0), (1, 0)),
            S("stub", (1, 0), (3, 0), layer="In2.Cu")]
    vias = [V("v1", (1, 0), layers=("F.Cu", "In2.Cu", "B.Cu"))]
    if routed:
        segs += [S("run", (3, 0), (5, 0), layer="In2.Cu"),
                 S("tail", (5, 0), (6, 0))]
        vias += [V("v2", (5, 0), layers=("F.Cu", "In2.Cu", "B.Cu"))]
    return segs, vias, pads


def test_failed_escape_stub_is_trimmed_back_to_the_pad():
    """#1531 planted fault: the maze never reached this stub, so the stub,
    its via and the dog-bone all go; the pad is left bare, as before the
    escape."""
    segs, vias, pads = _escape(routed=False)
    trims: dict = {}
    gone_s, gone_v = rcl.find_dangling(segs, vias, pads, EMPTY, trims=trims)
    assert sorted(gone_s) == ["dog", "stub"]
    assert gone_v == ["v1"]
    assert trims == {}


def test_escape_stub_a_routed_track_joins_is_kept():
    """#1531 quiet twin: the same stub, but a routed track carries on from
    its end. Nothing on the route is free, so nothing goes or moves."""
    segs, vias, pads = _escape(routed=True)
    trims: dict = {}
    assert rcl.find_dangling(segs, vias, pads, EMPTY, trims=trims) == ([], [])
    assert trims == {}


def test_t_joined_track_is_cut_back_to_its_joint():
    """#1531: a maze route that ends on the middle of an old track leaves the
    old track's far end dangling. Removing the old track whole would cut
    the new route off its pad; it is cut back to the joint instead."""
    pads = [PD((0, 0)), PD((5, 3))]
    segs = [S("old", (0, 0), (10, 0)), S("new", (5, 3), (5, 0))]
    trims: dict = {}
    assert rcl.find_dangling(segs, [], pads, EMPTY, trims=trims) == ([], [])
    assert trims == {"old": ((0, 0), (5.0, 0.0))}
    assert rcl.trim_ops(segs, trims) == [
        {"op": "set_point", "uuid": "old", "which": "end", "to": [5.0, 0.0]}]
    # without trims (the old caller) the whole track goes, and the new
    # route after it
    assert sorted(rcl.find_dangling(segs, [], pads, EMPTY)[0]) == [
        "new", "old"]


def test_free_track_with_no_joint_on_it_still_goes_whole():
    """A trim needs a joint on the body: a track with one end on a pad and
    nothing along it is removed whole, as without trims."""
    pads = [PD((0, 0))]
    segs = [S("s", (0, 0), (4, 0))]
    trims: dict = {}
    assert rcl.find_dangling(segs, [], pads, EMPTY, trims=trims)[0] == ["s"]
    assert trims == {}


def test_a_run_that_returns_to_its_start_is_left_alone():
    """bms-4s's CHG_BATP had a small closed loop in one run: a way from a
    corner back to itself has one point and is no line."""
    run = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0), (0.0, 0.0),
           (-1.0, -1.0)]
    assert all(len(new) >= 2 for _i, _j, new in rcl._run_routes(run))

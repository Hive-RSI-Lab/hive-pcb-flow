"""route_cleanup pass 3 (off-angle snap) on small synthetic boards.

Pure tests drive find_snaps with a hand-built SnapEnv (no board file); the
CLI tests run route_cleanup --dry-run on a written .kicad_pcb. No toolchain.
"""
from __future__ import annotations

import json
import math
import sys
from dataclasses import replace
from pathlib import Path

from shapely.geometry import LineString, Point, box
from shapely.strtree import STRtree

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import check_route_style as crs  # noqa: E402
import route_cleanup as rcl  # noqa: E402

from test_route_cleanup import PD, S, V, _fp, _pad, _seg  # noqa: E402

# the one off-angle segment most tests snap: 4 x 1 mm, 14 deg off the grid.
# Its doglegs bend at (1, 1) (diagonal_first) and (3, 0) (axis_first).
A, B = (0.0, 0.0), (4.0, 1.0)


def _env(*obstacles, clearance=0.2, hard=None, hard_floor=0.0, layer="F.Cu"):
    """A SnapEnv with no outline: obstacles are (net, geometry) on `layer`."""
    obs = {layer: [(n, g, f"o{i}") for i, (n, g) in enumerate(obstacles)]}
    return rcl.SnapEnv(obs, {}, clearance, None, None, (), hard, hard_floor)


def _blob(x, y, net="F", r=0.1):
    return (net, Point(x, y).buffer(r))


def _snap(segs, env, vias=(), pads=(), arcs=(), skip=frozenset()):
    return rcl.find_snaps(list(segs), list(vias), list(pads), list(arcs), env,
                          skip)[:4]


def _tracks(ops):
    return [o for o in ops if o["op"] == "add_track"]


def _chain_of(ops):
    """The added legs as one ordered point chain."""
    pts = [tuple(_tracks(ops)[0]["start"])]
    for o in _tracks(ops):
        assert tuple(o["start"]) == pts[-1], ops
        pts.append(tuple(o["end"]))
    return pts


# ============================================================ routes

def test_snap_paths_geometry():
    got = dict(rcl.snap_paths(A, B))
    assert got == {"diagonal_first": [(1.0, 1.0)], "axis_first": [(3.0, 0.0)],
                   "axis_z": [(1.5, 0.0), (2.5, 1.0)],
                   "diagonal_z": [(0.5, 0.5), (3.5, 0.5)]}
    for pts in got.values():
        path = [A, *pts, B]
        assert not any(crs.off_angle(p, q) for p, q in zip(path, path[1:]))


def test_dogleg_order_chosen_by_clearance():
    seg = S("s1", A, B)
    # nothing near: the diagonal-first dogleg (first of a tie)
    ops, snaps, left, _ = _snap([seg], _env())
    assert [s["bend"] for s in snaps] == ["diagonal_first"] and not left
    # a foreign blob at the (1, 1) bend pushes it to axis-first ...
    ops, snaps, left, _ = _snap([seg], _env(_blob(1.0, 1.3)))
    assert snaps[0]["bend"] == "axis_first"
    assert _chain_of(ops) == [A, (3.0, 0.0), B]
    # ... and one at the (3, 0) bend back to diagonal-first
    ops, snaps, left, _ = _snap([seg], _env(_blob(3.0, -0.3)))
    assert snaps[0]["bend"] == "diagonal_first"
    assert _chain_of(ops) == [A, (1.0, 1.0), B]


def test_z_route_when_both_doglegs_block():
    env = _env(_blob(1.0, 1.3), _blob(3.0, -0.3))
    ops, snaps, left, _ = _snap([S("s1", A, B)], env)
    assert not left
    assert snaps[0]["bend"] in ("axis_z", "diagonal_z")
    chain = _chain_of(ops)
    assert len(chain) == 4 and chain[0] == A and chain[-1] == B
    assert not any(crs.off_angle(p, q) for p, q in zip(chain, chain[1:]))


def test_blocked_segment_is_left_with_reason():
    # every dogleg and Z bend has foreign copper beside it
    env = _env(_blob(1.0, 1.3, "X"), _blob(3.0, -0.3, "X"),
               _blob(1.5, -0.3, "X"), _blob(3.5, 0.2, "X"))
    ops, snaps, left, merged = _snap([S("s1", A, B)], env)
    assert ops == [] and snaps == [] and merged == 0
    assert [(x["uuid"], x["reason"], x["by"]) for x in left] == \
        [("s1", "blocked", "X")]


def test_on_grid_segments_untouched():
    segs = [S("h", (0, 0), (3, 0)), S("d", (3, 0), (5, 2)),
            S("v", (5, 2), (5, 6)), S("tiny", (5, 6), (5.03, 6.02))]
    assert _snap(segs, _env()) == ([], [], [], 0)


def test_bend_drawn_as_chords_is_left_alone():
    def walk(*moves):
        p, out = (0.0, 0.0), []
        for n, (deg, length) in enumerate(moves):
            q = (round(p[0] + length * math.cos(math.radians(deg)), 6),
                 round(p[1] + length * math.sin(math.radians(deg)), 6))
            out.append(S(f"s{n}", p, q))
            p = q
        return out
    bend = walk((0, 4), *((d, 0.1) for d in (7.5, 22.5, 37.5, 52.5, 67.5, 82.5)),
                (90, 4))
    ops, snaps, left, _m = _snap(bend, _env())
    assert (ops, snaps, left) == ([], [], [])
    # a long line at 30 degrees with rounded ends is still pulled onto the grid
    line = walk((0, 4), (10, 0.1), (20, 0.1), (30, 8), (20, 0.1), (10, 0.1),
                (0, 4))
    _ops, snaps, _left, _m = _snap(line, _env())
    assert "s3" in {x["uuid"] for x in snaps}


def test_legs_keep_endpoints_width_layer_net():
    seg = S("s1", (2, 2), (9, 4), net="VBUS", layer="B.Cu", width=0.5)
    ops, snaps, _, _ = _snap([seg], _env(layer="B.Cu"))
    assert ops[0] == {"op": "remove", "uuid": "s1"}
    legs = _tracks(ops)
    assert len(legs) == 2
    assert {(o["width"], o["layer"], o["net"]) for o in legs} == \
        {(0.5, "B.Cu", "VBUS")}
    chain = _chain_of(ops)
    assert chain[0] == (2.0, 2.0) and chain[-1] == (9.0, 4.0)
    assert snaps[0]["path"][0] == [2.0, 2.0] and snaps[0]["path"][-1] == [9.0, 4.0]


def test_same_net_copper_does_not_block_foreign_does():
    seg = S("s1", A, B)
    same = _env(("N", LineString([(0, 0.3), (4, 0.3)]).buffer(0.1)))
    assert _snap([seg], same)[1]
    # a foreign track across every route blocks
    wall = _env(("X", LineString([(2, -1), (2, 2)]).buffer(0.1)))
    assert _snap([seg], wall)[2][0]["reason"] == "blocked"


def test_replaced_foreign_segment_stops_blocking():
    """A foreign off-angle segment in the way is snapped first; its old
    copper (by uuid) no longer counts against the next segment."""
    other = S("x1", (0.0, 1.3), (4.0, 2.3), net="X")   # parallel, 0.3 above
    me = S("s1", A, B)
    obs = [("X", LineString([other.a, other.b]).buffer(0.125), "x1")]
    env = rcl.SnapEnv({"F.Cu": obs}, {}, 0.2)
    ops, snaps, left, _ = _snap([other, me], env)
    assert not left
    assert {s["uuid"] for s in snaps} == {"x1", "s1"}


# ============================================================ tee split

def _joint_pieces(extra_segs=(), vias=(), pads=()):
    seg = S("s1", (0, 0), (8, 2))
    ops, snaps, left, _ = _snap([seg, *extra_segs], _env(), vias=vias,
                                pads=pads)
    assert not left
    return _chain_of(ops), snaps[0]


def test_tee_split_at_track_end():
    chain, snap = _joint_pieces([S("t", (4, 1), (4, 5))])
    assert (4.0, 1.0) in chain and "+" in snap["bend"]
    assert chain[0] == (0.0, 0.0) and chain[-1] == (8.0, 2.0)


def test_tee_split_at_via_centre():
    chain, _ = _joint_pieces(vias=[V("v", (4, 1))])
    assert (4.0, 1.0) in chain


def test_tee_split_at_pad_centre():
    chain, _ = _joint_pieces(pads=[PD((4, 1))])
    assert (4.0, 1.0) in chain


def test_overlap_without_anchor_does_not_split():
    seg = S("s1", (0, 0), (8, 2))
    crossing = S("t", (4, -1), (4, 3))          # crosses, no end on s1
    pad = PD((4, 1.6))                           # copper reaches s1, centre off
    assert rcl._tee_joints(seg, [seg, crossing], [], [pad], ()) == []
    chain, snap = _joint_pieces([crossing], pads=[pad])
    assert "+" not in snap["bend"] and len(chain) == 3


def test_joint_at_end_cap_is_not_a_tee():
    seg = S("s1", (0, 0), (8, 2))
    near_end = S("t", (0.05, 0.01), (0.05, 3))   # inside s1's end cap
    assert rcl._tee_joints(seg, [seg, near_end], [], [], ()) == []


# ============================================================ skips

def test_skip_nets_are_left_kept():
    ops, snaps, left, _ = _snap([S("s1", A, B, net="RF")], _env(),
                                skip=frozenset({"RF"}))
    assert ops == [] and snaps == []
    assert [(x["uuid"], x["reason"]) for x in left] == [("s1", "kept_net")]


# ============================================================ clearance

def test_legal_truth_table():
    # full clearance: always legal
    assert rcl._legal(0.0, 0.0, {"G": 0.0}, {"G": -1.0})
    # under the netclass, no closer than before, meets the DRC rule: legal
    assert rcl._legal(-0.05, 0.02, {"G": -0.05}, {"G": -0.05})
    # closer than the replaced copper, even though DRC would pass: refused
    assert not rcl._legal(-0.06, 0.01, {"G": -0.06}, {"G": -0.05})
    # no closer than before, but under what DRC enforces: refused
    assert not rcl._legal(-0.05, -0.001, {"G": -0.05}, {"G": -0.05})


def test_legal_judges_each_net_against_its_own_before():
    # G was at -0.05 and stays there; H was at -0.01 and comes to -0.04.
    # The worst gap did not grow, but the route closes in on H: refused.
    before = {"G": -0.05, "H": -0.01}
    assert not rcl._legal(-0.05, 0.01, {"G": -0.05, "H": -0.04}, before)
    assert rcl._legal(-0.05, 0.01, {"G": -0.05, "H": -0.01}, before)
    # a net the replaced copper was clear of may not go under the netclass
    assert not rcl._legal(-0.05, 0.01, {"G": -0.05, "K": -0.001},
                          {"G": -0.05})
    assert rcl._legal(-0.05, 0.01, {"G": -0.05, "K": 0.3}, {"G": -0.05})


def test_snap_refuses_closing_in_on_a_second_tight_net():
    """G sits 0.15 under A-B's start (under the 0.2 netclass, over a 0.127
    DRU rule); H is a blob well clear of A-B. diagonal_first keeps G as
    close as before but passes H at 0.17 (also under the netclass);
    axis_first keeps G as before and stays clear of H. Judged on the single
    worst gap both pass and diagonal_first wins the tie; per net only
    axis_first is legal."""
    env = _tight_env(hard={})
    n, g = _blob(2.0, 1.4, net="H")
    env.obstacles["F.Cu"].append((n, g, "h"))
    seg = S("s1", A, B)
    items = env.obstacles["F.Cu"]
    trees = {"F.Cu": (STRtree([g for _n, g, _u in items]), items)}
    _m, _w, _h, before = rcl._path_margin(seg, [], env, trees, [], set())
    m, _w, hard, per = rcl._path_margin(seg, [(1.0, 1.0)], env, trees, [],
                                        set())
    assert hard >= 0 and m >= min(before.values()) - 1e-6
    assert -0.05 < per["H"] < 0 and per["H"] < before.get("H", 0.0)
    assert not rcl._legal(m, hard, per, before)
    ops, snaps, left, _ = _snap([seg], env)
    assert snaps and snaps[0]["bend"] == "axis_first", (snaps, left)


def _tight_env(hard):
    """A foreign track 0.15 mm (edge to edge) below the start of A-B: under
    the 0.2 netclass, over a 0.127 unconditioned DRU rule."""
    wall = ("G", LineString([(-1, -0.4), (5, -0.4)]).buffer(0.125))
    return _env(wall, clearance=0.2, hard=hard, hard_floor=0.127)


def test_hard_clearance_fallback_accepts_route_no_closer():
    ops, snaps, left, _ = _snap([S("s1", A, B)], _tight_env(hard={}))
    assert not left and snaps
    assert snaps[0]["spare_mm"] < 0     # under the netclass, as before


def test_without_dru_rule_the_tight_segment_stays():
    ops, snaps, left, _ = _snap([S("s1", A, B)], _tight_env(hard=None))
    assert ops == [] and left[0]["reason"] == "blocked"


def test_hard_clearance_refuses_a_route_closer_than_before():
    # second wall the axis-first leg (y = 0) would pass at 0.14 mm: still
    # over 0.127, but closer than the replaced copper's 0.15 -> refused
    env = _tight_env(hard={})
    env.obstacles["F.Cu"].append(
        ("G", LineString([(2.5, -0.39), (3.5, -0.39)]).buffer(0.125), "w2"))
    seg = S("s1", A, B)
    items = env.obstacles["F.Cu"]
    trees = {"F.Cu": (STRtree([g for _n, g, _u in items]), items)}
    before = rcl._path_margin(seg, [], env, trees, [], set())[3]
    m, _why, hard, per = rcl._path_margin(seg, [(3.0, 0.0)], env, trees, [],
                                          set())
    assert hard >= 0 and m < before["G"]
    assert not rcl._legal(m, hard, per, before)
    ops, snaps, left, _ = _snap([seg], env)
    assert snaps[0]["bend"] == "diagonal_first"


# ============================================================ jog merge

def test_merge_jogs_removes_a_snap_made_jog():
    """s1 -> off-angle s2 (0.1 mm sidestep) -> s3: either dogleg of s2 makes
    a needless jog, so the merge redraws s1 + the legs as one dogleg from
    the pad at s1's far end."""
    segs = [S("s1", (0, 0), (5, 0)), S("s2", (5, 0), (7, 0.1)),
            S("s3", (7, 0.1), (12, 0.1))]
    pads = [PD((0, 0), half=0.3), PD((12, 0.1), half=0.3)]
    ops, snaps, left, merged = _snap(segs, _env(), pads=pads)
    assert merged == 1 and not left
    removed = {o["uuid"] for o in ops if o["op"] == "remove"}
    assert removed == {"s1", "s2"}
    chain = _chain_of(ops)
    assert chain[0] == (0.0, 0.0) and chain[-1] == (7.0, 0.1)
    final = [(tuple(o["start"]), tuple(o["end"]), 0.25, str(i))
             for i, o in enumerate(_tracks(ops))]
    final.append(((7.0, 0.1), (12.0, 0.1), 0.25, "s3"))
    assert crs.find_jogs(final, [p.poly for p in pads]) == []


# ============================================================ CLI

def _board(tmp_path, body, nets):
    head = "\n".join(f'  (net {i} "{n}")' for i, n in enumerate(nets, 1))
    text = f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (net 0 "")
{head}
  (setup)
  (gr_rect (start 0 0) (end 60 40) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body})
"""
    p = tmp_path / "snap.kicad_pcb"
    p.write_text(text, encoding="utf-8")
    return p


def _cli_board(tmp_path):
    nets = ["VCC", "USB_DP", "USB_DM", "SIG"]
    body = _fp("U1", 10, 10, pads=_pad("1", 0, 0, "VCC"))
    body += _seg("stub0001", (10, 10), (12, 10))            # dangling stub
    body += _seg("vcc00001", (20, 10), (24, 11))
    body += _seg("dp000001", (20, 20), (24, 21), net='(net "USB_DP")')
    body += _seg("dm000001", (20, 22), (24, 23), net='(net "USB_DM")')
    body += _seg("sig00001", (20, 30), (24, 31), net='(net "SIG")')
    return _board(tmp_path, body, nets)


def test_cli_snap_only_skips_hygiene_and_diff_pairs(tmp_path):
    p = _cli_board(tmp_path)
    raw = p.read_bytes()
    pay, _ = rcl.run(["--pcb", str(p), "--dry-run", "--snap-only"])
    assert p.read_bytes() == raw
    assert pay["dangling_removed"] == 0 and pay["corners_smoothed"] == 0
    assert {s["uuid"] for s in pay["snaps"]} == {"vcc00001", "sig00001"}
    assert {(x["uuid"], x["reason"]) for x in pay["off_angle_left"]} == \
        {("dp000001", "kept_net"), ("dm000001", "kept_net")}
    removed = {o["uuid"] for o in pay["ops"] if o["op"] == "remove"}
    assert removed == {"vcc00001", "sig00001"}


def test_cli_keep_net(tmp_path):
    p = _cli_board(tmp_path)
    pay, _ = rcl.run(["--pcb", str(p), "--dry-run", "--snap-only",
                      "--keep-net", "SIG"])
    assert {s["uuid"] for s in pay["snaps"]} == {"vcc00001"}
    assert ("sig00001", "kept_net") in {
        (x["uuid"], x["reason"]) for x in pay["off_angle_left"]}


def test_cli_declared_diff_pairs_replace_name_pairing(tmp_path):
    """A constraints diff_pairs list, even [], is the whole set: USB_DP/DM
    named like a pair are snapped like any net (speaker A_SPK_L+/- on the
    hi-fi core board were left off-angle and failed route_style)."""
    p = _cli_board(tmp_path)
    cons = tmp_path / "constraints.json"
    cons.write_text('{"diff_pairs": []}', encoding="utf-8")
    pay, _ = rcl.run(["--pcb", str(p), "--dry-run", "--snap-only",
                      "--constraints", str(cons)])
    assert {s["uuid"] for s in pay["snaps"]} == {
        "vcc00001", "dp000001", "dm000001", "sig00001"}
    # no diff_pairs key: name pairing still keeps them
    cons.write_text('{}', encoding="utf-8")
    pay, _ = rcl.run(["--pcb", str(p), "--dry-run", "--snap-only",
                      "--constraints", str(cons)])
    assert {s["uuid"] for s in pay["snaps"]} == {"vcc00001", "sig00001"}


def test_cli_no_snap_and_snap_only_exclusive(tmp_path):
    p = _cli_board(tmp_path)
    pay, _ = rcl.run(["--pcb", str(p), "--dry-run", "--no-snap"])
    assert pay["off_angle_snapped"] == 0 and pay["dangling_removed"] >= 1
    assert rcl.main(["--pcb", str(p), "--dry-run", "--snap-only",
                     "--no-snap"]) == 2


# ============================================================ hole clearance

def _drill_env(hole):
    """_tight_env plus an NPTH drill (r 0.3) whose edge is 0.35 mm above
    diagonal_first's y = 1 run: 0.22 mm spare edge to edge, over the 0.2
    netclass and the 0.127 DRU rule, under a 0.25 hole clearance."""
    env = _tight_env(hard={})
    env.hole = hole
    env.obstacles["F.Cu"].append(
        ("", Point(2.0, 1.65).buffer(0.3), rcl.DRILL))
    return env


def test_hard_check_keeps_hole_clearance_from_a_drill():
    env = _drill_env(0.25)
    seg = S("s1", A, B)
    items = env.obstacles["F.Cu"]
    trees = {"F.Cu": (STRtree([g for _n, g, _u in items]), items)}
    _m, _w, hard, per = rcl._path_margin(seg, [(1.0, 1.0)], env, trees, [],
                                         set())
    assert hard < 0 and per["<no net>"] < 0
    ops, snaps, left, _ = _snap([seg], env)
    assert snaps[0]["bend"] == "axis_first"
    # the same drill with no hole rule does not stop diagonal_first
    ops, snaps, left, _ = _snap([seg], _drill_env(0.0))
    assert snaps[0]["bend"] == "diagonal_first"


def test_snap_env_tags_drills_and_reads_hole_clearance(tmp_path):
    body = ('  (footprint "t:H1" (layer "F.Cu") (at 30 20)\n'
            '    (property "Reference" "H1" (at 0 0 0))\n'
            '    (pad "" np_thru_hole circle (at 0 0) (size 1 1) (drill 1)'
            ' (layers "*.Cu" "*.Mask")))\n'
            '  (via (at 40 20) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu")'
            ' (net "VCC") (uuid "via00001"))\n')
    p = _board(tmp_path, body, ["VCC"])
    p.with_suffix(".kicad_pro").write_text(
        '{"board": {"design_settings": {"rules": '
        '{"min_hole_clearance": 0.3}}}}', encoding="utf-8")
    env = rcl.snap_env(rcl.geom.BoardGeom.from_file(p))
    drills = [(n, round(g.centroid.x, 3)) for n, g, u in env.obstacles["F.Cu"]
              if u == rcl.DRILL]
    assert sorted(drills) == [("", 30.0), ("VCC", 40.0)]
    assert env.obstacles["B.Cu"] and env.hole == 0.3
    p.with_suffix(".kicad_dru").write_text(
        '(version 1)\n(rule "h"\n\t(constraint hole_clearance (min 0.35mm))\n'
        ')\n', encoding="utf-8")
    assert rcl.snap_env(rcl.geom.BoardGeom.from_file(p)).hole == 0.35


# ============================================================ DRU fallback

def _dru_rules(tmp_path, *rules, scoped=True, pro_floor=None):
    pcb = tmp_path / "r.kicad_pcb"
    text = "(version 1)\n" + "".join(
        f'(rule "r{i}"\n\t(constraint clearance (min {mm}mm))\n'
        + (f'\t(condition "{cond}")\n' if cond else "") + ")\n"
        for i, (mm, cond) in enumerate(rules))
    pcb.with_suffix(".kicad_dru").write_text(text, encoding="utf-8")
    if pro_floor is not None:  # the netclass floor, else KiCad's 0.2 mm
        pcb.with_suffix(".kicad_pro").write_text(json.dumps(
            {"net_settings": {"classes": [
                {"name": "Default", "clearance": pro_floor}]}}),
            encoding="utf-8")
    return rcl._rules_clearance(pcb, ["VCC", "SIG"], scoped=scoped)


def test_unconditioned_dru_clearance_enables_fallback(tmp_path):
    _pn, _f, _e, hard, hard_floor, hole = _dru_rules(tmp_path, (0.127, None))
    assert hard == {} and hard_floor == 0.127 and hole == 0.25


def test_conditioned_clearance_rule_takes_the_maximum(tmp_path):
    # PCB-0020-A's shape: the floor rule plus a same-footprint rule at the
    # floor leaves the fallback at the floor
    got = _dru_rules(tmp_path, (0.127, None), (
        0.127, "A.memberOfFootprint('J1') && B.memberOfFootprint('J1')"))
    assert got[3] == {} and got[4] == 0.127
    # a stricter conditioned rule raises it everywhere
    got = _dru_rules(tmp_path, (0.127, None), (0.3, "A.NetName == 'VCC'"))
    assert got[3] == {} and got[4] == 0.3
    # a weaker one changes nothing
    got = _dru_rules(tmp_path, (0.2, None), (0.1, "A.NetName == 'VCC'"))
    assert got[4] == 0.2
    # only a conditioned rule still counts
    got = _dru_rules(tmp_path, (0.15, "A.NetName == 'VCC'"))
    assert got[3] == {} and got[4] == 0.15


def _pair_env(tmp_path, *rules):
    """The SnapEnv of a board with two parts and three nets, under a
    .kicad_dru of (mm, condition, layer) clearance rules, floor first."""
    body = _fp("C1", 10, 10, pads=_pad("1", 0, 0, "VCC"))
    body += _fp("C2", 30, 10, pads=_pad("1", 0, 0, "VCC"))
    p = _board(tmp_path, body, ["VCC", "SIG", "SENSE"])
    p.with_suffix(".kicad_dru").write_text("(version 1)\n" + "".join(
        f'(rule "r{i}"\n' + (f"\t(layer {on})\n" if on else "")
        + f"\t(constraint clearance (min {mm}mm))\n"
        + (f'\t(condition "{cond}")\n' if cond else "") + ")\n"
        for i, (mm, cond, on) in enumerate(rules)), encoding="utf-8")
    p.with_suffix(".kicad_pro").write_text(json.dumps({"net_settings": {
        "classes": [{"name": "Default", "clearance": 0.15}]}}),
        encoding="utf-8")
    return rcl.snap_env(rcl.geom.BoardGeom.from_file(p))


def _margin(env, y, net="SIG", x=10, layer="F.Cu"):
    """The room a 0.2 mm track along `y` past (x, 10) has to the copper
    there, by the design's rules."""
    seg = rcl.Seg("", net, layer, 0.2, (x - 3, y), (x + 3, y))
    trees = {l: (STRtree([g for _n, g, _u in o]), o)
             for l, o in env.obstacles.items()}
    spare = rcl._path_margin(seg, [], env, trees, [], set())[0]
    return round(spare + rcl.SNAP_MARGIN, 4)


FLOOR = (0.127, None, None)


def test_a_parts_own_rule_holds_at_that_part_only(tmp_path):
    """PCB-0024-A: one capacitor's 0.5 mm package rating was read as the
    whole board's clearance, and 525 jogs stayed because no way past them
    was 0.5 mm clear."""
    env = _pair_env(tmp_path, FLOOR,
                    (0.5, "A.memberOfFootprint('C1')", None))
    # the pad ends at y 10.5, the track at y - 0.1
    assert _margin(env, 11.0, x=10) == -0.1        # 0.4 of the 0.5 it asks
    assert _margin(env, 11.0, x=30) == 0.25        # 0.4 of the netclass 0.15


def test_a_nets_own_rule_holds_for_that_net_only(tmp_path):
    env = _pair_env(tmp_path, FLOOR, (0.6, "A.NetName == 'VCC'", None))
    assert _margin(env, 11.0) == -0.2
    env = _pair_env(tmp_path, FLOOR, (0.6, "A.NetName == 'SENSE'", None))
    assert _margin(env, 11.0) == 0.25
    assert _margin(env, 11.0, net="SENSE") == -0.2


def test_a_rule_the_nets_settle_is_worked_out_once(tmp_path, monkeypatch):
    """The half-bridge board has 68 clearance rules, and working each out
    again for each piece of track took most of the clean-up's 34 minutes."""
    import route_critical as rc
    env = _pair_env(tmp_path, FLOOR, (0.6, "A.NetName == 'VCC'", None),
                    (0.7, "A.NetName == 'SENSE'", None),
                    (0.8, "A.memberOfFootprint('C1')", None))
    asked, real = [], rc.dru_rule_holds
    monkeypatch.setattr(rc, "dru_rule_holds", lambda tree, *a: (
        asked.append(tree), real(tree, *a))[1])
    assert _margin(env, 11.0, x=30) == -0.2
    assert _margin(env, 11.0, x=10) == -0.4        # the part's, not the net's
    assert _margin(env, 11.0, net="SENSE", x=30) == -0.3
    first = len(asked)
    assert _margin(env, 11.0, x=30) == -0.2
    assert _margin(env, 11.0, x=10) == -0.4
    # only the rule held to a part is asked again, once per part
    assert len(asked) - first == 2


def test_a_later_rule_waives_an_earlier_one(tmp_path):
    """KiCad takes the last rule that holds, whatever the numbers."""
    high = (0.6, "A.NetName == 'VCC'", None)
    waive = (0.127, "A.NetName == 'VCC' && B.NetName == 'SENSE'", None)
    env = _pair_env(tmp_path, FLOOR, high, waive)
    assert _margin(env, 11.0, net="SENSE") == 0.25
    assert _margin(env, 11.0, net="SIG") == -0.2
    env = _pair_env(tmp_path, FLOOR, waive, high)
    assert _margin(env, 11.0, net="SENSE") == -0.2
    # a waiver that may not hold (an area this doesn't read) waives nothing
    env = _pair_env(tmp_path, FLOOR, high, (
        0.127, "A.NetName == 'VCC' && A.enclosedByArea('quiet')", None))
    assert _margin(env, 11.0) == -0.2


def test_a_layers_rule_holds_on_that_layer_only(tmp_path):
    assert _margin(_pair_env(tmp_path, FLOOR, (0.6, None, "outer")),
                   11.0) == -0.2
    assert _margin(_pair_env(tmp_path, FLOOR, (0.6, None, "inner")),
                   11.0) == 0.25
    assert _margin(_pair_env(tmp_path, FLOOR, (0.6, None, '"?.Cu"')),
                   11.0) == -0.2


def test_unscoped_floor_leaves_footprint_rules_out(tmp_path):
    # the voice board's shape (#1146): a floor, package ratings held to
    # J801's pads and U702's courtyard, a BGA escape rule at U301, and a
    # via rule that holds anywhere
    rules = ((0.0762, None),
             (0.19, "A.memberOfFootprint('J801') && "
                    "B.memberOfFootprint('J801')"),
             (0.14, "A.intersectsCourtyard('U702') && "
                    "B.intersectsCourtyard('U702') && "
                    "A.Type != 'Zone' && B.Type != 'Zone'"),
             (0.0889, "A.intersectsCourtyard('U301') || "
                      "B.intersectsCourtyard('U301')"),
             (0.1, "A.Type == 'via'"))
    got = _dru_rules(tmp_path, *rules, pro_floor=0.0762)
    assert got[1] == 0.19 and got[4] == 0.19
    got = _dru_rules(tmp_path, *rules, pro_floor=0.0762, scoped=False)
    # the floor drops to the via rule; the hard fallback stays the maximum
    assert got[1] == 0.1 and got[4] == 0.19


def test_unread_netclasses_hold_every_net_to_the_largest(tmp_path):
    """#1274: when the .kicad_pro's netclasses can't be read, every net is
    held to the largest clearance a class sets (from the raw text where it
    isn't JSON), with its own .kicad_dru rules on top, never to nothing."""
    pcb = tmp_path / "u.kicad_pcb"
    pcb.with_suffix(".kicad_dru").write_text(
        '(version 1)\n(rule "v"\n\t(constraint clearance (min 0.9mm))\n'
        "\t(condition \"A.NetName == 'VCC'\")\n)\n", encoding="utf-8")
    pro = pcb.with_suffix(".kicad_pro")
    pro.write_text(json.dumps({"net_settings": {
        "classes": [{"name": "Default", "clearance": 0.2},
                    {"name": "HV", "clearance": 0.6}],
        "netclass_patterns": ["SIG -> HV"]}}), encoding="utf-8")
    per_net = rcl._rules_clearance(pcb, ["VCC", "SIG"])[0]
    assert per_net == {"VCC": 0.9, "SIG": 0.6}
    pro.write_text('{"net_settings": {"classes": [{"name": "HV", '
                   '"clearance": 0.7}, ', encoding="utf-8")
    per_net = rcl._rules_clearance(pcb, ["VCC", "SIG"])[0]
    assert per_net == {"VCC": 0.9, "SIG": 0.7}


def test_no_clearance_rule_keeps_fallback_off(tmp_path):
    pcb = tmp_path / "n.kicad_pcb"
    pcb.with_suffix(".kicad_dru").write_text(
        '(version 1)\n(rule "h"\n\t(constraint hole_clearance '
        '(min 0.3mm))\n)\n', encoding="utf-8")
    assert rcl._rules_clearance(pcb, ["VCC"])[3] is None


# ============================================================ constraints

def _cons_board(tmp_path):
    nets = ["FOO_A", "FOO_B", "LM1", "HS1", "HS2"]
    body = ""
    for i, n in enumerate(nets):
        y = 5 + 5 * i
        body += _seg(f"s{i:07d}", (20, y), (24, y + 1), net=f'(net "{n}")')
    return _board(tmp_path, body, nets)


def test_constraints_keep_declared_pair_and_matched_nets(tmp_path):
    p = _cons_board(tmp_path)
    pay, _ = rcl.run(["--pcb", str(p), "--dry-run", "--snap-only"])
    # FOO_A/FOO_B is no pair by name: without constraints all five snap
    assert pay["off_angle_snapped"] == 5
    cons = tmp_path / "constraints.json"
    cons.write_text(json.dumps({
        "diff_pairs": [{"p": "FOO_A", "n": "FOO_B"}],
        "length_match": [{"nets": ["LM1"], "tol_mm": 1.0}],
        "high_speed": [{"net": "HS1", "impedance_ohm": 50},
                       {"net": "HS2", "reference": "GND"}]}),
        encoding="utf-8")
    pay, _ = rcl.run(["--pcb", str(p), "--dry-run", "--snap-only",
                      "--constraints", str(cons)])
    kept = {x["net"] for x in pay["off_angle_left"]
            if x["reason"] == "kept_net"}
    assert kept == {"FOO_A", "FOO_B", "LM1", "HS1"}
    assert {s["net"] for s in pay["snaps"]} == {"HS2"}


def test_constraint_keep_nets_reads_every_key():
    got = rcl.constraint_keep_nets({
        "diff_pairs": [{"p": "P", "n": "N"}, {"p": "X"}],
        "length_match": [{"nets": ["L1", "L2"]}, "junk"],
        "rf": [{"net": "ANT"}],
        "high_speed": [{"net": "Z", "impedance_ohm": 90}, {"net": "Q"}]})
    assert got == {"P", "N", "X", "L1", "L2", "ANT", "Z"}


def test_constraint_keep_nets_length_groups_globs():
    cons = {"length_groups": [{"nets": ["DRAM_D[0-1]"], "ref_net": "/DQS",
                               "not_longer_than": ["CK*"], "tol_mm": 1}]}
    assert rcl.constraint_keep_nets(cons) == {"DRAM_D[0-1]", "/DQS", "CK*"}
    board = ["/DRAM_D0", "/DRAM_D1", "/DRAM_D2", "/DQS", "/CK_P", "/CK_N"]
    assert rcl.constraint_keep_nets(cons, board) == {
        "/DRAM_D0", "/DRAM_D1", "/DQS", "/CK_P", "/CK_N"}


def test_constraints_unreadable_is_an_error(tmp_path):
    p = _cons_board(tmp_path)
    assert rcl.main(["--pcb", str(p), "--dry-run", "--snap-only",
                     "--constraints", str(tmp_path / "none.json")]) == 2


def test_dejog_merges_a_router_jog_with_no_snap():
    """A grid router's jog (all three on the 45 grid, no snapped leg) is
    left by plain pass 3 and merged by dejog; a kept net's is left."""
    segs = [S("s1", (0, 0), (5, 0)), S("s2", (5, 0), (5.1, 0.1)),
            S("s3", (5.1, 0.1), (12, 0.1))]
    pads = [PD((0, 0), half=0.3), PD((12, 0.1), half=0.3)]
    assert _snap(segs, _env(), pads=pads)[3] == 0
    ops, snaps, left, merged, _j = rcl.find_snaps(segs, [], pads, [], _env(),
                                              dejog=True)
    assert merged == 1 and not snaps and not left
    assert {o["uuid"] for o in ops if o["op"] == "remove"} == {"s1", "s2",
                                                               "s3"}
    final = [(tuple(o["start"]), tuple(o["end"]), 0.25, str(i))
             for i, o in enumerate(_tracks(ops))]
    assert final[0][0] == (0.0, 0.0) and final[-1][1] == (12.0, 0.1)
    assert crs.find_jogs(final, [p.poly for p in pads]) == []
    net = segs[0].net
    assert rcl.find_snaps(segs, [], pads, [], _env(), frozenset({net}),
                          dejog=True)[3] == 0


def test_dejog_leaves_a_jog_round_an_obstacle():
    """Foreign copper beside both lines the run could keep to: no merge."""
    segs = [S("s1", (0, 0), (5, 0)), S("s2", (5, 0), (5.1, 0.1)),
            S("s3", (5.1, 0.1), (12, 0.1))]
    pads = [PD((0, 0), half=0.3), PD((12, 0.1), half=0.3)]
    env = _env(_blob(8, -0.35, r=0.1), _blob(2, 0.45, r=0.1))
    assert rcl.find_snaps(segs, [], pads, [], env, dejog=True)[3] == 0


def test_dejog_goes_back_to_a_jog_its_neighbour_was_blocking():
    """Net A is tried first and held in its jog by net Z's; once Z runs
    straight there is room, so A must be tried again in the same run."""
    a = [S("a1", (0, 0), (5, 0), net="A"),
         S("a2", (5, 0), (5.1, 0.1), net="A"),
         S("a3", (5.1, 0.1), (12, 0.1), net="A")]
    z = [S("z1", (-3, 0.45), (5, 0.45), net="Z"),
         S("z2", (5, 0.45), (5.15, 0.6), net="Z"),
         S("z3", (5.15, 0.6), (15, 0.6), net="Z")]
    pads = [PD((0, 0), net="A", half=0.1), PD((12, 0.1), net="A", half=0.1),
            PD((-3, 0.45), net="Z", half=0.1),
            PD((15, 0.6), net="Z", half=0.1)]
    fixed = _blob(8, -0.35)          # keeps A off its lower line
    held = [("Z", LineString([s.a, s.b]).buffer(0.125)) for s in z]
    assert _dejog(a, pads[:2], _env(fixed, *held))[3] == 0   # Z not moving
    obs = [(*fixed, "o0")] + [(s.net, LineString([s.a, s.b]).buffer(0.125),
                               s.uuid) for s in [*a, *z]]
    env = rcl.SnapEnv({"F.Cu": obs}, {}, 0.2)
    assert _dejog([*a, *z], pads, env)[3] == 2


def test_dejog_never_trades_a_jog_for_a_slant():
    """0.1 mm over 12 mm is under half a degree, which off_angle lets pass:
    a merge still draws true 0/45/90 pieces only."""
    segs = [S("s1", (0, 0), (5, 0)), S("s2", (5, 0), (5.1, 0.1)),
            S("s3", (5.1, 0.1), (12, 0.1))]
    pads = [PD((0, 0), half=0.3), PD((12, 0.1), half=0.3)]
    ops, _s, _l, merged, _j = _dejog(segs, pads)
    assert merged == 1
    for o in _tracks(ops):
        dx, dy = (abs(p - q) for p, q in zip(o["start"], o["end"]))
        assert min(dx, dy, abs(dx - dy)) < 1e-6


def _staircase():
    """s0 comes up to a run that steps 0.1 mm sideways half way: the jog can
    only go by moving s1 sideways and growing s0 to meet it."""
    segs = [S("s0", (0, -5), (0, 0)), S("s1", (0, 0), (5, 0)),
            S("s2", (5, 0), (5.1, 0.1)), S("s3", (5.1, 0.1), (12, 0.1))]
    return segs, [PD((0, -5), half=0.3), PD((12, 0.1), half=0.3)]


def _dejog(segs, pads, env=None):
    return rcl.find_snaps(segs, [], pads, [], env or _env(), dejog=True)


def test_dejog_slides_a_run_onto_the_line_it_resumes():
    """Two pieces where there were four, both on their old heading, from
    either end of the chain."""
    segs, pads = _staircase()
    ops, _snaps, _left, merged, _j = _dejog(segs, pads)
    assert merged == 1 and len(_tracks(ops)) == 2
    assert {tuple(e) for o in _tracks(ops) for e in (o["start"], o["end"])} \
        == {(0.0, -5.0), (0.0, 0.1), (12.0, 0.1)}
    back = [S(s.uuid, s.b, s.a) for s in reversed(segs)]
    assert len(_tracks(_dejog(back, pads)[0])) == 2


def test_dejog_keeps_a_branch_joined():
    """Wherever a branch lands, its joint is still on the track after."""
    segs, pads = _staircase()
    for at, end in (((2, 0), (2, -3)), ((0, -2), (-3, -2)),
                    ((8, 0.1), (8, 3))):
        tee = S("tee", at, end)
        ops = _dejog([*segs, tee], [*pads, PD(end, half=0.3)])[0]
        gone = {o["uuid"] for o in ops if o["op"] == "remove"}
        assert "tee" not in gone
        lines = [LineString([s.a, s.b]) for s in segs if s.uuid not in gone]
        lines += [LineString([o["start"], o["end"]]) for o in _tracks(ops)]
        assert min(ln.distance(Point(at)) for ln in lines) < 1e-6


def _step():
    """A 0.2 mm sidestep, more than half the 0.25 mm track."""
    segs = [S("s1", (0, 0), (5, 0)), S("s2", (5, 0), (5.2, 0.2)),
            S("s3", (5.2, 0.2), (12, 0.2))]
    return segs, [PD((0, 0), half=0.3), PD((12, 0.2), half=0.3)]


def test_merge_never_strands_a_rounded_branch():
    """An arc that starts at the jog's joint keeps the joint."""
    segs, pads = _step()
    assert _dejog(segs, pads)[3] == 1
    arc = ("N", "F.Cu", LineString([(5, 0), (5.7, -0.3), (6, -1)]), 0.25)
    assert rcl.find_snaps(segs, [], pads, [arc], _env(), dejog=True)[3] == 0


def test_merge_keeps_a_joint_that_lands_on_another_track():
    """The jog's joint lies on the middle of a track with no end there: a
    straight run across it would only cross, not join."""
    segs, pads = _step()
    across = S("t", (5, -3), (5, 3))
    pads = [*pads, PD((5, -3), half=0.3), PD((5, 3), half=0.3)]
    assert _dejog([*segs, across], pads)[3] == 0


def test_dejog_slide_stops_at_foreign_copper_and_pads():
    """No slide into a neighbour's clearance, no way round it 3 mm off the
    old line, and no slide off a pad the run starts on."""
    segs, pads = _staircase()
    near = _env(_blob(2.5, 0.1 + 0.125 + 0.15 + 0.1, r=0.1),
                _blob(8, -0.35, r=0.1))
    assert _dejog(segs, pads, near)[3] == 0
    ops, _s, _l, _m, _j = _dejog(segs, [*pads, PD((0, 0), half=0.05)])
    kept = {tuple(e) for o in _tracks(ops) for e in (o["start"], o["end"])}
    gone = {o["uuid"] for o in ops if o["op"] == "remove"}
    assert "s0" not in gone and (not gone or (0.0, 0.0) in kept)


def _stairs(n=8, step=0.1, run=1.0):
    """A run that climbs `step` sideways every `run`, n times over."""
    pts = [(0.0, 0.0)]
    for i in range(n):
        x, y = pts[-1]
        pts += [(round(x + run, 6), y),
                (round(x + run + step, 6), round(y + step, 6))]
    pts.append((round(pts[-1][0] + run, 6), pts[-1][1]))
    return [S(f"s{i}", a, b) for i, (a, b) in enumerate(zip(pts, pts[1:]))], \
        [PD(pts[0], half=0.3), PD(pts[-1], half=0.3)], pts


def test_dejog_pulls_a_long_staircase_straight():
    """A wall that follows the stairs blocks every single merge, but not one
    long way under it: the whole run is judged at once."""
    segs, pads, pts = _stairs()
    wall = [("F", LineString([(x, y + 0.4) for x, y in pts]).buffer(0.02),
             "wall")]
    env = replace(_env(), obstacles={"F.Cu": wall})
    ops, _s, _l, jogs, _joined = _dejog(segs, pads, env)
    left = {s.uuid for s in segs} - {o["uuid"] for o in ops
                                     if o["op"] == "remove"}
    new = [(tuple(o["start"]), tuple(o["end"])) for o in _tracks(ops)]
    assert jogs and len(left) + len(new) <= 3
    ends = [e for a, b in new for e in (a, b)] + [
        e for s in segs if s.uuid in left for e in (s.a, s.b)]
    assert pts[0] in ends and pts[-1] in ends
    for a, b in new:
        assert LineString([a, b]).distance(wall[0][1]) >= 0.2 + 0.125 - 1e-6


def test_dejog_keeps_stairs_walled_on_both_sides():
    segs, pads, pts = _stairs()
    walls = [("F", LineString([(x, y + d) for x, y in pts]).buffer(0.02),
              f"wall{d}") for d in (0.36, -0.36)]
    env = replace(_env(), obstacles={"F.Cu": walls})
    ops, *_rest = _dejog(segs, pads, env)
    assert not [o for o in _tracks(ops)
                if math.dist(o["start"], o["end"]) > 2.2]
    for o in _tracks(ops):
        t = LineString([o["start"], o["end"]])
        assert min(t.distance(w[1]) for w in walls) >= 0.2 + 0.125 - 1e-6


def test_meet_refuses_to_turn_back():
    assert rcl._meet((0, -5), (0, 0), (5, 1), (12, 1)) == (0.0, 1.0)
    assert rcl._meet((0, 0), (5, 0), (6, 1), (12, 1)) is None   # parallel
    # the lines meet behind the start of the first run
    assert rcl._meet((0, 2), (0, 5), (5, 1), (12, 1)) is None


# ============================================================ split traces

def _pieces(net="N"):
    segs = [S("a", (0, 0), (2, 0), net=net), S("b", (2, 0), (2.4, 0), net=net),
            S("c", (9, 0), (2.4, 0), net=net)]
    return segs, [PD((0, 0), net=net, half=0.3), PD((9, 0), net=net, half=0.3)]


def _joined(segs, pads=(), vias=(), arcs=(), skip=frozenset()):
    ops, _s, _l, _m, n = rcl.find_snaps(list(segs), list(vias), list(pads),
                                        list(arcs), _env(), skip, dejog=True)
    return n, _tracks(ops)


def test_pieces_of_a_straight_trace_become_one_track():
    segs, pads = _pieces()
    n, new = _joined(segs, pads)
    assert n == 2 and len(new) == 1
    assert sorted([new[0]["start"], new[0]["end"]]) == [[0, 0], [9, 0]]
    # no copper moves, so a kept net (a pair, a matched net) is joined too
    assert _joined(segs, pads, skip=frozenset({"N"}))[0] == 2
    # and nothing is without --dejog
    assert rcl.find_snaps(segs, [], pads, [], _env())[4] == 0


def _curve(n=700, step=0.05, radius=1000.0, net="N"):
    pts = [(round(radius * math.sin(i * step / radius), 6),
            round(radius * (1 - math.cos(i * step / radius)), 6))
           for i in range(n + 1)]
    return [S(f"c{i}", a, b, net=net)
            for i, (a, b) in enumerate(zip(pts, pts[1:]))], pts


def test_a_slow_curve_is_not_joined_into_a_straight_track():
    """Each joint of a finely cut curve is on the line between its
    neighbours, so joining pair by pair flattened the whole curve, 0.15 mm
    at its middle, with no clearance check."""
    segs, pts = _curve()
    for skip in (frozenset(), frozenset({"N"})):
        n, new = _joined(segs, skip=skip)
        assert n > 0
        lines = [LineString([t["start"], t["end"]]) for t in new]
        assert max(min(ln.distance(Point(p)) for ln in lines)
                   for p in pts) <= 1.1e-3


def test_a_joined_track_keeps_its_width_to_the_nanometre():
    """0.12344 mm was written back as 0.1234, a new width beside the old."""
    segs, pads = _pieces()
    segs = [replace(s, width=0.12344) for s in segs]
    _n, new = _joined(segs, pads)
    assert [t["width"] for t in new] == [0.12344]


def test_a_pour_only_the_track_touches_stays_touched():
    """A pour clipped by the side of a run, with no track end in it, was
    left unconnected when the jog merge slid that run away from it."""
    segs = [S("j0", (0, 0), (10, 0)), S("j1", (10, 0), (10.2, 0.2)),
            S("j2", (10.2, 0.2), (20, 0.2))]
    pads = [PD((0, 0), half=0.3), PD((20, 0.2), half=0.3)]
    half = segs[0].width / 2.0

    def reach(pour):
        ops, _s, _l, merged, _j = rcl.find_snaps(
            segs, [], pads, [], _env(), dejog=True,
            fillfn=lambda net, layer: pour)
        cut = {o["uuid"] for o in ops if o["op"] == "remove"}
        lines = [LineString([t["start"], t["end"]]) for t in _tracks(ops)]
        lines += [LineString([s.a, s.b]) for s in segs if s.uuid not in cut]
        return merged, min(ln.distance(pour) for ln in lines) <= half

    assert reach(box(3, -2, 7, -half + 0.05)) == (1, True)
    assert reach(box(13, 0.2 + half - 0.05, 17, 2)) == (1, True)
    # both at once: no route without the jog reaches the two of them
    both = box(3, -2, 7, -half + 0.05).union(
        box(13, 0.2 + half - 0.05, 17, 2))
    assert rcl.find_snaps(segs, [], pads, [], _env(), dejog=True,
                          fillfn=lambda net, layer: both)[3] == 0


def test_a_joint_in_use_or_a_width_change_is_not_joined():
    segs, pads = _pieces()
    tee = S("t", (2, 0), (2, 3))
    assert _joined([*segs, tee], pads)[0] == 1
    assert _joined(segs, [*pads, PD((2, 0), half=0.3)])[0] == 1
    assert _joined(segs, pads, vias=[V("v", (2, 0))])[0] == 1
    arc = ("N", "F.Cu", LineString([(2, 0), (2.7, 0.3), (3, 1)]), 0.25)
    assert _joined(segs, pads, arcs=[arc])[0] == 1
    wide = [segs[0], S("b", (2, 0), (2.4, 0), width=0.3), segs[2]]
    assert _joined(wide, pads)[0] == 0


def test_a_slight_bend_is_not_straightened():
    """0.6 degrees apart: one heading to the check, but joining them would
    move the copper 0.02 mm sideways."""
    segs = [S("a", (0, 0), (4, 0)), S("b", (4, 0), (8, 0.04))]
    assert _joined(segs)[0] == 0


# ============================================================ keep-outs

_AREA = """  (zone (layer "F.Cu") (hatch edge 0.5) (connect_pads (clearance 0))
    (min_thickness 0.25)
    (keepout (tracks not_allowed) (vias allowed) (pads allowed)
      (copperpour allowed) (footprints allowed))
    (polygon (pts (xy 21 %s) (xy 23 %s) (xy 23 9) (xy 21 9))))
"""


def _gap_to_area(tmp_path, reach, in_footprint=False):
    """Clean up a 0.25 mm trace on y = 10 that sidesteps to y = 10.2 past a
    no-track area ending at y = `reach` above it; both its ends are pads, so
    the only straight run is y = 10. Returns (jogs merged, the distance from
    the new copper to the area)."""
    area = _AREA % (reach, reach)
    body = _fp("H1", 0, 0, pads=area) if in_footprint else area
    body += _fp("J1", 18, 10, pads=_pad("1", 0, 0, "VCC"))
    body += _fp("J2", 27, 10, pads=_pad("1", 0, 0, "VCC"))
    body += _seg("s1", (18, 10), (20, 10)) + _seg("s2", (20, 10), (20.2, 10.2))
    body += _seg("s3", (20.2, 10.2), (24, 10.2))
    body += _seg("s4", (24, 10.2), (24.2, 10)) + _seg("s5", (24.2, 10), (27, 10))
    p = _board(tmp_path, body, ["VCC"])
    pay, _ = rcl.run(["--pcb", str(p), "--dry-run", "--snap-only", "--dejog"])
    box = LineString([(21, 9), (23, 9), (23, reach), (21, reach), (21, 9)])
    return pay["jogs_merged"], min(
        (LineString([o["start"], o["end"]]).distance(box) - o["width"] / 2
         for o in _tracks(pay["ops"])), default=None)


def test_a_move_keeps_the_whole_track_out_of_a_no_track_area(tmp_path):
    """The centre line of a straight run at y = 10 clears an area that ends
    at 9.9, but the track's own half width does not (19 KiCad errors on the
    optics tester). With the area ending at 9.8 the run fits."""
    _n, gap = _gap_to_area(tmp_path, 9.9)
    assert gap is None or gap > 0
    n, gap = _gap_to_area(tmp_path, 9.8)
    assert n >= 1 and gap > 0


def test_a_move_stays_out_of_a_footprints_own_no_track_area(tmp_path):
    _n, gap = _gap_to_area(tmp_path, 9.9, in_footprint=True)
    assert gap is None or gap > 0


def test_dejog_does_not_join_two_tracks_over_a_crossing_joint():
    """a and b meet on c, which crosses there: one track in their place would
    cross c with no end on it, and KiCad joins tracks only at an end."""
    def joined(off):
        c = [(5 + off, -5), (5 + off, 5)]
        segs = [S("a", (0, 0), (5, 0)), S("b", (5, 0), (10, 0)), S("c", *c)]
        pads = [PD(p) for p in [(0, 0), (10, 0), *c]]
        return rcl.find_snaps(segs, [], pads, [], _env(), frozenset(),
                              dejog=True, fillfn=lambda _n, _l: None)[4]
    assert (joined(0), joined(0.05)) == (0, 0)
    assert joined(3) == 1       # c crosses elsewhere: a and b are one track

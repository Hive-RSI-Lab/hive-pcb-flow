"""Power-copper width judged early (#1874): right after placement
(lib/power_corridor.py, through place_metrics) and right after the first power
route (power_width.py, the `power_route` gate). The run behind the issue got
to P8 with a three-phase drive's bus and phase necks a third to a half of the
width they needed; by then nothing could move."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import cluster_violations  # noqa: E402
import geom  # noqa: E402
import place_metrics  # noqa: E402
import power_corridor  # noqa: E402
import power_width  # noqa: E402

NETS = ("", "VBUS", "PHASE", "GND", "SIG")
AMPS = 10.0             # 9.0 mm of 1 oz outer copper at 10 C


def _pad(num, x, y, w, h, net, thru):
    kind = "thru_hole" if thru else "smd"
    where = '(drill 1) (layers "*.Cu")' if thru else '(layers "F.Cu")'
    return (f'(pad "{num}" {kind} rect (at {x} {y}) (size {w} {h}) {where} '
            f'(net {NETS.index(net)} "{net}"))')


def _part(ref, x, y, pads, lib="Test:Part"):
    return (f'(footprint "{lib}" (layer "F.Cu") (at {x} {y}) '
            f'(property "Reference" "{ref}" (at 0 0) (layer "F.SilkS")) '
            f'(property "Value" "{ref}" (at 0 0) (layer "F.Fab")) '
            f'(fp_rect (start -2 -2) (end 2 2) (layer "F.CrtYd") '
            f'(stroke (width 0.05) (type solid)) (fill no)) '
            f'{" ".join(pads)})')


def _board(tmp_path: Path, gap: float, phase=False, copper=(), move=0.0,
           name="b", constraints=None, smd=False) -> Path:
    """60 x 40 mm, two layers of 1 oz: J1 on the left feeds Q1 on the right
    through a wall of through-hole SIG pads with one gap `gap` mm wide."""
    items = [_part("J1", 8, 15, [_pad(1, 0, 0, 5, 5, "VBUS", True)]),
             _part("Q1", 52, 15, [_pad(1, 0, 0, 5, 5, "VBUS", not smd)])]
    if phase:
        items += [_part("Q2", 8, 25, [_pad(1, 0, 0, 5, 5, "PHASE", True)]),
                  _part("J2", 52, 25, [_pad(1, 0, 0, 5, 5, "PHASE", True)])]
    clr = 0.2           # what the gap loses each side is given back here
    lo, hi = 20 - gap / 2 - clr, 20 + gap / 2 + clr
    items.append(_part("J9", 30 + move, 0, [
        _pad(1, 0, lo / 2, 2, lo, "SIG", True),
        _pad(2, 0, (hi + 40) / 2, 2, 40 - hi, "SIG", True)]))
    nets = " ".join(f'(net {i} "{n}")' for i, n in enumerate(NETS))
    text = (f'(kicad_pcb (version 20240108) (generator "t") '
            f'(general (thickness 1.6)) (paper "A4") '
            f'(layers (0 "F.Cu" signal) (31 "B.Cu" signal) '
            f'(44 "Edge.Cuts" user)) {nets} '
            f'(gr_rect (start 0 0) (end 60 40) (layer "Edge.Cuts") '
            f'(stroke (width 0.1) (type solid)) (fill no)) '
            f'{" ".join(items)} {" ".join(copper)})')
    ws = tmp_path / name
    ws.mkdir()
    pcb = ws / f"{name}.kicad_pcb"
    pcb.write_text(text)
    (ws / "constraints.json").write_text(json.dumps(
        constraints if constraints is not None else _paths(phase)))
    (ws / "decoupling.json").write_text('{"associations": []}')
    return pcb


def _paths(phase=False, amps=AMPS):
    out = [{"net": "VBUS", "from": "J1", "to": "Q1", "current_a": amps}]
    if phase:
        out.append({"net": "PHASE", "from": "Q2", "to": "J2",
                    "current_a": amps})
    return {"power_paths": out}


def _judge(pcb):
    cons = json.loads((pcb.parent / "constraints.json").read_text())
    return power_corridor.judge(geom.load_board(pcb), cons, 0.2)["paths"]


def _place(pcb):
    payload, _ = place_metrics.run(["--pcb", str(pcb)])
    return payload, [v for v in payload["violations"]
                     if v["kind"].startswith("power_corridor")]


# ---- part 1: the placement, before any copper is drawn ------------------

def test_a_gap_wide_enough_is_ok(tmp_path):
    (r,) = _judge(_board(tmp_path, 9.0))
    assert r["need_mm"] == pytest.approx(9.0)
    assert r["room"] == "ok"
    assert [ln["layer"] for ln in r["lanes"]] == ["F.Cu"]


def test_a_gap_too_narrow_for_one_layer_is_shared_out_over_two(tmp_path):
    (r,) = _judge(_board(tmp_path, 5.5))
    assert r["room"] == "ok"
    assert [ln["layer"] for ln in r["lanes"]] == ["F.Cu", "B.Cu"]
    assert sum(ln["width_mm"] for ln in r["lanes"]) == pytest.approx(
        9.0, abs=0.05)


@pytest.mark.parametrize("gap", [2.0, 3.0, 4.0])
def test_a_gap_no_route_can_use_is_none_and_says_where(tmp_path, gap):
    (r,) = _judge(_board(tmp_path, gap))
    assert r["room"] == "none"
    # both layers' worth of the gap, less a cell of doubt; never under it
    assert 2 * gap - 0.7 < r["room_mm"] < r["need_mm"]
    assert r["at"] == pytest.approx([30, 20], abs=1.5)


def _no_copper(tracks, pour):
    """A rule area across the whole board, both layers, between J1 and Q1."""
    return ('(zone (net 0) (net_name "") (layers "F.Cu" "B.Cu") '
            '(name "wall") (hatch edge 0.5) '
            f'(keepout (tracks {tracks}) (vias allowed) (pads allowed) '
            f'(copperpour {pour}) (footprints allowed)) (fill (thermal_gap '
            '0.5) (thermal_bridge_width 0.5)) (polygon (pts (xy 15 0) '
            '(xy 18 0) (xy 18 40) (xy 15 40))))')


@pytest.mark.parametrize("tracks, pour, room", [
    ("not_allowed", "allowed", "none"), ("allowed", "not_allowed", "none"),
    ("allowed", "allowed", "ok")])
def test_an_area_that_keeps_copper_out_blocks_the_path(tmp_path, tracks,
                                                       pour, room):
    (r,) = _judge(_board(tmp_path, 9.0, copper=(_no_copper(tracks, pour),)))
    assert r["room"] == room


def test_two_paths_that_fit_only_alone_are_shared(tmp_path):
    by = {r["net"]: r for r in _judge(_board(tmp_path, 5.5, phase=True))}
    assert sorted(r["room"] for r in by.values()) == ["ok", "shared"]
    (lost,) = [r for r in by.values() if r["room"] == "shared"]
    assert lost["with"] == [n for n in by if n != lost["net"]]
    wide = _judge(_board(tmp_path, 9.0, phase=True, name="wide"))
    assert [r["room"] for r in wide] == ["ok", "ok"]    # a layer each


def test_an_end_off_the_board_is_unplaced_not_a_crash(tmp_path):
    pcb = _board(tmp_path, 9.0)
    pcb.write_text(pcb.read_text().replace("(at 52 15)", "(at 152 15)"))
    (r,) = _judge(pcb)
    assert (r["room"], r["room_mm"]) == ("unplaced", None)
    assert _place(pcb)[1] == []


def test_a_narrow_path_is_left_to_the_router(tmp_path):
    assert _judge(_board(tmp_path, 1.0, constraints=_paths(amps=1.0))) == []


def test_place_gate_fails_on_no_room_and_names_the_corridor(tmp_path):
    payload, (v,) = _place(_board(tmp_path, 3.0))
    assert payload["status"] == "violations"
    assert (v["kind"], v["severity"]) == ("power_corridor_narrow", "error")
    assert v["refs"] == ["J1", "Q1"] and v["net"] == "VBUS"
    assert v["corridor"] == {"a": "J1", "b": "Q1", "width_mm": 9.0,
                             "net": "VBUS"}
    assert cluster_violations.FIXER_HINTS[v["kind"]] == "placement"
    json.dumps(payload)         # no numpy number in it


def test_place_gate_passes_with_room(tmp_path):
    payload, found = _place(_board(tmp_path, 9.0))
    assert found == []
    assert "power_corridor" in payload["coverage"]["ran"]
    (row,) = payload["metrics"]["power_corridors"]["paths"]
    assert row["corridor"]["width_mm"] == 9.0
    json.dumps(payload)


def test_a_path_worked_out_from_the_budget_only_warns(tmp_path):
    cons = {"power": [{"net": "VBUS", "current_a": AMPS}]}
    pcb = _board(tmp_path, 3.0, constraints=cons)
    rows = _judge(pcb)
    if not rows:
        pytest.skip("no source to plan from")
    _payload, found = _place(pcb)
    assert {v["severity"] for v in found} == (
        {"warning"} if rows[0]["derived"] else {"error"})


def test_shared_room_is_a_warning_naming_the_rival(tmp_path):
    _payload, (v,) = _place(_board(tmp_path, 5.5, phase=True))
    assert (v["kind"], v["severity"]) == ("power_corridor_shared", "warning")
    assert v["shared_with"]


# ---- part 2: the copper, right after the power route --------------------

def _strap(width, y=17.5, net="VBUS", layer="F.Cu"):
    """J1 -> the gap -> Q1 in one straight track through the wall's gap."""
    pts = [(8, 15), (20, y), (40, y), (52, 15)]
    return [f'(segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) '
            f'(width {width}) (layer "{layer}") (net {NETS.index(net)}))'
            for a, b in zip(pts, pts[1:])]


def _width(pcb):
    payload, _ = power_width.run(["--pcb", str(pcb)])
    json.dumps(payload)
    return payload


def _gate(pcb):
    import subprocess
    out = subprocess.run(
        [sys.executable, str(SCRIPTS / "gate.py"), "--gate", "power_route",
         "--no-record", str(pcb)],
        capture_output=True, text=True)
    return out.returncode, json.loads(out.stdout)


def test_thin_copper_with_room_beside_it_is_a_re_route(tmp_path):
    p = _width(_board(tmp_path, 9.4, copper=_strap(3.0, y=20)))
    assert p["next"] == "re-route"
    assert {v["net"] for v in p["violations"]} == {"VBUS"}
    assert {v["kind"] for v in p["violations"]} <= set(power_width.WIDTH_KINDS)
    assert {v["domain"] for v in p["violations"]} == {"router"}
    assert p["nets"]["VBUS"]["next"] == "re-route"


def test_thin_copper_with_no_room_is_a_placement_adjust(tmp_path):
    p = _width(_board(tmp_path, 3.0, copper=_strap(2.8, y=20)))
    assert p["next"] == "placement-adjust"
    assert {v["domain"] for v in p["violations"]} == {"placement"}
    assert p["nets"]["VBUS"]["corridors"] == [
        {"a": "J1", "b": "Q1", "width_mm": 9.0, "net": "VBUS"}]


def test_wide_enough_copper_passes(tmp_path):
    p = _width(_board(tmp_path, 9.4, copper=_strap(9.1, y=20)))
    # a hair over its need, so check_power_path warns; the gate counts errors
    assert [v for v in p["violations"] if v["severity"] == "error"] == []
    assert p["next"] is None


def test_a_power_path_not_drawn_at_all_fails(tmp_path):
    p = _width(_board(tmp_path, 9.4))
    assert [v["kind"] for v in p["violations"]] == ["path_open"]
    assert p["next"] == "re-route"


def test_an_open_narrow_path_is_left_to_the_router(tmp_path):
    p = _width(_board(tmp_path, 9.4, constraints=_paths(amps=1.0)))
    assert p["violations"] == []
    assert [(r["net"], r["laid_by"]) for r in p["left_for_later"]] == [
        ("VBUS", "route_auto")]


def _pour(layer, x0, x1):
    pts = f"(xy {x0} 10) (xy {x1} 10) (xy {x1} 30) (xy {x0} 30)"
    return ('(zone (net 1) (net_name "VBUS") (layer "%s") (hatch edge 0.5) '
            '(connect_pads yes (clearance 0.2)) (min_thickness 0.2) '
            '(fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3)) '
            '(polygon (pts %s)) (filled_polygon (layer "%s") (pts %s)))'
            % (layer, pts, layer, pts))


def test_a_plane_no_via_has_joined_yet_is_left_to_stitch_vias(tmp_path):
    p = _width(_board(tmp_path, 9.4, smd=True,
                      copper=[_pour("B.Cu", 3, 57)]))
    assert p["violations"] == []
    assert [r["laid_by"] for r in p["left_for_later"]] == ["stitch_vias"]


def test_a_pour_in_pieces_fails(tmp_path):
    p = _width(_board(tmp_path, 9.4, copper=[
        _pour("F.Cu", 3, 25), _pour("F.Cu", 35, 57)]))
    assert "path_open" in {v["kind"] for v in p["violations"]}
    assert p["left_for_later"] == []


def test_an_unfilled_pour_is_refused(tmp_path):
    zone = ('(zone (net 1) (net_name "VBUS") (layer "F.Cu") (hatch edge 0.5) '
            '(connect_pads (clearance 0.2)) (min_thickness 0.2) '
            '(fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3)) '
            '(polygon (pts (xy 5 10) (xy 55 10) (xy 55 24) (xy 5 24))))')
    rc, res = _gate(_board(tmp_path, 9.4, copper=[zone]))
    assert rc == 2
    assert "--refill --save-board" in json.dumps(res)


def test_a_net_the_clock_cut_off_is_not_a_pass(tmp_path, monkeypatch):
    import check_current
    real = check_current.run

    def cut_off(argv):
        payload, out = real(argv)
        return {**payload, "timed_out_nets": ["VBUS"],
                "not_judged": ["timeout: VBUS not judged"]}, out
    monkeypatch.setattr(check_current, "run", cut_off)
    pcb = _board(tmp_path, 9.4, copper=_strap(9.1, y=20))
    with pytest.raises(power_width.checklib.CheckError, match="timeout: VBUS"):
        power_width.run(["--pcb", str(pcb)])


@pytest.mark.parametrize("given, passed", [([], None), (["--time-budget",
                                                         "0"], "0.0")])
def test_the_time_budget_reaches_check_current(tmp_path, monkeypatch, given,
                                               passed):
    """The timeout message names --time-budget, and this gate had no such
    option to give."""
    import check_current
    real, seen = check_current.run, []

    def spy(argv):
        seen.append(argv)
        return real(argv)
    monkeypatch.setattr(check_current, "run", spy)
    pcb = _board(tmp_path, 9.4, copper=_strap(9.1, y=20))
    power_width.run(["--pcb", str(pcb), *given])
    argv, = seen
    assert (argv[argv.index("--time-budget") + 1]
            if "--time-budget" in argv else None) == passed


def test_the_gate_fails_and_passes(tmp_path):
    rc, res = _gate(_board(tmp_path, 3.0, copper=_strap(2.8, y=20)))
    assert rc == 1
    assert "placement-adjust" in json.dumps(res)
    rc, _res = _gate(_board(tmp_path, 9.4, copper=_strap(9.1, y=20),
                            name="ok"))
    assert rc == 0



def _rail(amps=AMPS, **entry):
    return {"power": [{"net": "VBUS", "current_a": amps, **entry}]}


def _to_x9(pcb):
    """The load is a kind of part no rule knows, so only the rail's total is
    known: check_power_path judges all the copper leaving the source."""
    pcb.write_text(pcb.read_text().replace('"Q1"', '"X9"'))
    return pcb


def test_copper_too_thin_for_the_whole_rail_is_a_finding(tmp_path):
    p = _width(_to_x9(_board(tmp_path, 9.4, copper=_strap(3.0, y=20),
                             constraints=_rail(source="J1"))))
    (v,) = [v for v in p["violations"] if v["kind"] == "path_shared"]
    assert (v["severity"], v["next_step"]) == ("error", "re-route")
    assert "path_shared" not in p["other_findings"]


def test_a_source_nothing_leaves_is_judged_like_any_open_path(tmp_path):
    """Its finding names the source alone: the parts it does not reach are in
    `loads`."""
    p = _width(_to_x9(_board(tmp_path, 9.4, constraints=_rail(source="J1"))))
    assert [(v["kind"], v["loads"]) for v in p["violations"]] == [
        ("path_open", ["X9"])]
    p = _width(_to_x9(_board(tmp_path, 9.4, name="thin",
                             constraints=_rail(1.0, source="J1"))))
    assert p["violations"] == []
    assert [(r["from"], r["to"], r["laid_by"]) for r in p["left_for_later"]] \
        == [("J1", "X9", "route_auto")]
    p = _width(_to_x9(_board(tmp_path, 9.4, name="smd", smd=True,
                             constraints=_rail(source="J1"),
                             copper=[_pour("B.Cu", 3, 57)])))
    assert p["violations"] == []
    assert [(r["from"], r["to"], r["laid_by"]) for r in p["left_for_later"]] \
        == [("J1", "X9", "stitch_vias")]


def test_a_part_waiting_for_its_via_does_not_excuse_a_pour_in_pieces(tmp_path):
    """J1 and X9 each stand on a piece of the pour. X8, beside them, stands on
    none: its via would not join the pieces."""
    pieces = [_pour("F.Cu", 3, 25), _pour("F.Cu", 35, 57)]
    x8 = _part("X8", 30, 35, [_pad(1, 0, 0, 1, 1, "VBUS", False)])
    pcb = _to_x9(_board(tmp_path, 9.4, copper=[*pieces, x8],
                        constraints=_rail(source="J1")))
    p = _width(pcb)
    assert [(v["kind"], v["loads"]) for v in p["violations"]] == [
        ("path_open", ["X8", "X9"])]
    assert p["left_for_later"] == []
    assert _gate(pcb)[0] == 1


def test_a_load_left_out_while_another_is_fed_is_open(tmp_path):
    """Enough copper leaves J1, all of it for X8. X9 has none."""
    pieces = [_pour("F.Cu", 3, 25), _pour("F.Cu", 35, 57)]
    x8 = _part("X8", 15, 30, [_pad(1, 0, 0, 1, 1, "VBUS", False)])
    pcb = _to_x9(_board(tmp_path, 9.4, copper=[*pieces, x8],
                        constraints=_rail(source="J1")))
    p = _width(pcb)
    assert [(v["kind"], v["loads"]) for v in p["violations"]] == [
        ("path_open", ["X9"])]
    # its via still to come, X9 is stitch_vias's
    pcb = _to_x9(_board(tmp_path, 9.4, name="later",
                        copper=[_pour("F.Cu", 3, 25), x8],
                        constraints=_rail(source="J1")))
    p = _width(pcb)
    assert p["violations"] == []
    assert [(x["to"], x["laid_by"]) for x in p["left_for_later"]] == [
        ("X9", "stitch_vias")]


def test_a_whole_rail_with_no_room_moves_the_parts(tmp_path):
    """Judged for the rail or for one load, the same gap gives the same next
    step."""
    kw = {"copper": _strap(2.8, y=20), "constraints": _rail(source="J1")}
    p = _width(_to_x9(_board(tmp_path, 3.0, **kw)))
    assert p["next"] == "placement-adjust"
    assert p["nets"]["VBUS"]["corridors"] == [
        {"a": "J1", "b": "X9", "width_mm": 9.0, "net": "VBUS"}]
    x8 = _part("X8", 45, 30, [_pad(1, 0, 0, 1, 1, "VBUS", True)])
    kw["copper"] = [*kw["copper"], x8]
    p = _width(_to_x9(_board(tmp_path, 3.0, name="two", **kw)))
    assert p["next"] == "placement-adjust"
    # which of the two needs the width is not known, so no pair is named
    assert p["nets"]["VBUS"]["corridors"] == []
    assert "J1 -> X8 + X9 needs 9 mm" in p["nets"]["VBUS"]["why"]


def _small(ref, x=45, y=30, size=0.6, thru=False):
    return _part(ref, x, y, [_pad(1, 0, 0, size, size, "VBUS", thru)])


def _later(p):
    return [(r["to"], r["laid_by"]) for r in p["left_for_later"]]


@pytest.mark.parametrize("ref", ["X8", "U7", "D7"])
def test_a_small_part_not_wired_yet_is_left_to_the_router(tmp_path, ref):
    """X9 has its full strap. The other part's pad takes only a narrow track,
    which is route_auto's, and that runs after this gate."""
    kw = {"constraints": _rail(source="J1")}
    pcb = _to_x9(_board(tmp_path, 9.4, copper=[
        *_strap(9.1, y=20), _small(ref)], **kw))
    p = _width(pcb)
    assert p["violations"] == []
    assert _later(p) == [(ref, "route_auto")]
    assert "loads" in p["left_for_later"][0]["why"]
    assert _gate(pcb)[0] == 0
    # pads that take a wide track may want one: say how to settle it
    p = _width(_to_x9(_board(tmp_path, 9.4, name="big", copper=[
        *_strap(9.1, y=20), _small(ref, size=3)], **kw)))
    (v,) = p["violations"]
    assert (v["kind"], v["loads"]) == ("path_open", [ref])
    assert '"loads"' in v["msg"]


def test_a_small_part_on_a_loose_piece_is_not_the_routers(tmp_path):
    """Copper was drawn to X8 and does not reach the source."""
    piece = ('(segment (start 45 30) (end 50 30) (width 0.5) (layer "F.Cu") '
             '(net 1))')
    p = _width(_to_x9(_board(tmp_path, 9.4, constraints=_rail(source="J1"),
                             copper=[*_strap(9.1, y=20), _small("X8"),
                                     piece])))
    assert [v["loads"] for v in p["violations"]
            if v["kind"] == "path_open"] == [["X8"]]
    assert p["left_for_later"] == []


def test_a_small_part_does_not_hide_a_wide_one_left_out(tmp_path):
    near = _part("X8", 15, 30, [_pad(1, 0, 0, 1, 1, "VBUS", False)])
    p = _width(_to_x9(_board(tmp_path, 9.4, constraints=_rail(source="J1"),
                             copper=[_seg(8, 15, 8, 30), _seg(8, 30, 15, 30),
                                     near, _small("X7", 45, 35)])))
    (v,) = p["violations"]
    assert (v["kind"], v["loads"]) == ("path_open", ["X9"])
    assert "Left for later: X7" in v["msg"]
    assert _later(p) == [("X7", "route_auto")]


def _seg(x0, y0, x1, y1, width=9.1):
    return (f'(segment (start {x0} {y0}) (end {x1} {y1}) (width {width}) '
            f'(layer "F.Cu") (net 1))')


@pytest.mark.parametrize("fed", [True, False], ids=["X8 fed", "none fed"])
@pytest.mark.parametrize("gap, step", [(3.0, "placement-adjust"),
                                       (9.4, "re-route")])
def test_room_is_judged_to_the_load_left_out(tmp_path, fed, gap, step):
    """There is room to X8, beside the source. X9 is behind the wall."""
    near = _part("X8", 15, 30, [_pad(1, 0, 0, 1, 1, "VBUS", False)])
    copper = [_seg(8, 15, 8, 30), _seg(8, 30, 15, 30)] if fed else []
    p = _width(_to_x9(_board(tmp_path, gap, constraints=_rail(source="J1"),
                             copper=[*copper, near])))
    assert [v["next_step"] for v in p["violations"]] == [step]
    assert p["next"] == step
    if step == "placement-adjust":
        assert p["nets"]["VBUS"]["corridors"] == [
            {"a": "J1", "b": "X9", "width_mm": 9.0, "net": "VBUS"}]
        assert "if X9 draws less" in p["nets"]["VBUS"]["why"]


def test_a_load_with_a_known_draw_is_said_once(tmp_path):
    def width(name, amps):
        return _width(_to_x9(_board(
            tmp_path, 9.4, name=name, copper=[*_strap(9.1, y=20),
                                              _small("U3")],
            constraints=_rail(source="J1", loads={"U3": amps}))))
    p = width("small", 0.5)
    assert p["violations"] == [] and _later(p) == [("U3", "route_auto")]
    p = width("wide", 5.0)
    assert [v["kind"] for v in p["violations"]] == ["path_open"]
    assert p["left_for_later"] == []


def _two_ics(pcb):
    pcb.write_text(pcb.read_text().replace('"Q1"', '"U2"')
                   .replace('"J1"', '"U1"'))
    return pcb


@pytest.mark.parametrize("copper", [
    [], [_pour("F.Cu", 3, 25), _pour("F.Cu", 35, 57)]],
    ids=["nothing drawn", "a pour in pieces"])
def test_a_rail_nothing_joins_and_nothing_feeds_is_not_a_pass(tmp_path,
                                                              copper):
    """With no track there is no track too thin, which is not a rail that
    carries its current."""
    with pytest.raises(power_width.checklib.CheckError, match='"source"'):
        _width(_two_ics(_board(tmp_path, 9.4, copper=copper,
                               constraints=_rail())))
    # one whole pour is judged by check_current whoever feeds it
    p = _width(_two_ics(_board(tmp_path, 9.4, name="whole",
                               copper=[_pour("F.Cu", 3, 57)],
                               constraints=_rail())))
    assert p["violations"] == []
    # a rail of ordinary width is route_auto's to draw
    p = _width(_two_ics(_board(tmp_path, 9.4, name="thin", copper=copper,
                               constraints=_rail(0.9))))
    assert p["violations"] == []


def test_the_report_says_what_was_not_judged(tmp_path):
    p = _width(_two_ics(_board(tmp_path, 9.4, copper=_strap(8.0, y=20),
                               constraints=_rail())))
    assert p["violations"]          # check_current's: 8 mm for 9
    (line,) = p["not_judged"]           # once, not once more as a note
    assert '"source": "<its ref>"' in line


def test_a_ground_entry_is_judged_and_so_not_listed_as_not_judged(tmp_path):
    cons = _rail(source="J1")
    cons["power"].append({"net": "GND", "current_a": AMPS})
    p = _width(_to_x9(_board(tmp_path, 9.4, copper=_strap(9.1, y=20),
                             constraints=cons)))
    assert not any("ground" in x for x in p.get("not_judged") or [])


def test_a_rail_with_no_known_source_is_not_a_pass(tmp_path, monkeypatch):
    """Two ICs, nothing known to feed them, and copper that could not carry
    the rail from every place the current may come in. check_current is held
    to no finding, so that is all there is to say."""
    import check_current
    real = check_current.run
    monkeypatch.setattr(check_current, "run", lambda argv: (
        {**real(argv)[0], "violations": []}, None))

    def board(name, width, **entry):
        pcb = _board(tmp_path, 9.4, copper=_strap(width, y=20), name=name,
                     constraints=_rail(**entry))
        return _two_ics(pcb)
    with pytest.raises(power_width.checklib.CheckError, match='"source"'):
        _width(board("thin", 8.0))
    assert _width(board("wide", 9.1))["next"] is None
    assert _width(board("named", 9.1, source="U1"))["next"] is None


def test_a_thin_rails_open_part_is_the_routers_whatever_its_pad(tmp_path):
    """1 A needs a 0.5 mm track: ordinary routing, on a 3 mm pad too."""
    p = _width(_to_x9(_board(tmp_path, 9.4, copper=[
        *_strap(9.1, y=20), _small("X8", size=3)],
        constraints=_rail(1.0, source="J1"))))
    assert p["violations"] == []
    (row,) = p["left_for_later"]
    assert (row["from"], row["to"], row["laid_by"]) == (
        "J1", "X8", "route_auto")
    assert 0 < row["need_mm"] < 1


@pytest.mark.parametrize("src, ref", [("U1", "D7"), ("J1", "U7")])
def test_a_given_draw_counts_whichever_name_sorts_first(tmp_path, src, ref):
    pcb = _to_x9(_board(tmp_path, 9.4, copper=[
        *_strap(9.1, y=20), _small(ref, size=3)],
        constraints=_rail(source=src, loads={ref: 0.5})))
    pcb.write_text(pcb.read_text().replace('"J1"', f'"{src}"'))
    p = _width(pcb)
    assert p["violations"] == []
    (row,) = p["left_for_later"]
    assert (row["from"], row["to"]) == (src, ref)
    assert row["need_mm"] < 1


@pytest.mark.parametrize("size", [0.6, 3])
def test_a_part_given_as_drawing_nothing_is_not_asked_about(tmp_path, size):
    p = _width(_to_x9(_board(tmp_path, 9.4, copper=[
        *_strap(9.1, y=20), _small("X8", size=size)],
        constraints=_rail(source="J1", loads={"X8": 0}))))
    assert p["violations"] == [] and p["left_for_later"] == []


@pytest.mark.parametrize("small_first", [True, False])
@pytest.mark.parametrize("back", [True, False])
def test_a_small_current_does_not_hide_a_large_one(tmp_path, small_first,
                                                   back):
    """Two paths between the same two parts: each is judged at its own."""
    big = {"net": "VBUS", "from": "J1", "to": "Q1", "current_a": AMPS}
    small = {**big, "current_a": 0.5}
    if back:
        small.update({"from": "Q1", "to": "J1"})
    rows = [small, big] if small_first else [big, small]
    p = _width(_board(tmp_path, 9.4, constraints={"power_paths": rows}))
    (v,) = p["violations"]
    assert (v["kind"], v["current_a"]) == ("path_open", AMPS)
    assert p["next"] == "re-route"
    (row,) = p["left_for_later"]
    assert (row["from"], row["to"]) == (small["from"], small["to"])


def test_a_whole_rail_is_judged_at_its_own_current(tmp_path):
    """The second entry's 0.5 A to X9 says nothing about the first's rail."""
    big = {"net": "VBUS", "current_a": AMPS, "source": "J1"}
    p = _width(_to_x9(_board(tmp_path, 9.4, constraints={"power": [
        big, {**big, "current_a": 0.5, "loads": {"X9": 0.5}}]})))
    (v,) = p["violations"]
    assert (v["kind"], v["loads"], v["current_a"]) == (
        "path_open", ["X9"], AMPS)


@pytest.mark.parametrize("ref, named", [("F1", False), ("Q5", True)])
def test_a_zero_draw_is_not_believed_of_a_part_that_feeds_a_rail(
        tmp_path, ref, named):
    """8 A leaves F1 on PHASE, so it takes current from VBUS, whatever its
    entry there says; the same part with nothing past it is believed."""
    part = _part(ref, 44, 33, [_pad(1, -2, 0, 3, 3, "VBUS", False),
                               _pad(2, 2, 0, 3, 3, "PHASE", False)])
    phase = {"net": "PHASE", "current_a": 8.0,
             **({"source": ref} if named else {})}

    def width(name, *more):
        cons = _rail(source="J1", loads={ref: 0})
        cons["power"] += more
        return _width(_to_x9(_board(
            tmp_path, 9.4, copper=[*_strap(9.1, y=20), part],
            constraints=cons, name=name)))
    p = width("feeds", phase)
    assert ["J1", ref] in [sorted(v["refs"], key=lambda r: r != "J1")
                           for v in p["violations"]
                           if v["kind"] == "path_open"]
    assert any(ref in r and "it feeds PHASE" in r for r in p["not_judged"])
    p = width("ends")
    assert p["violations"] == [] and not p.get("not_judged")


def test_a_rail_of_zero_loads_says_so(tmp_path):
    p = _width(_to_x9(_board(tmp_path, 9.4, constraints=_rail(
        source="J1", loads={"X9": 0}))))
    assert p["violations"] == []
    (why,) = p["not_judged"]
    assert "given as 0 A" in why and "only the source" not in why


@pytest.mark.parametrize("ref, sources, fed", [
    *[(r, s, False) for r in ("R5", "F1", "U5", "D5")
      for s in (["J2"], ["J2", None])],
    *[(r, ["J2", "ref"], True) for r in ("R5", "F1", "U5", "D5")]])
def test_a_link_to_a_net_that_names_its_source_may_draw_nothing(
        tmp_path, ref, sources, fed):
    """PHASE comes from J2, so an idle link, a backup switch or a protection
    diode between it and VBUS draws nothing, as its entry says. Named as a
    second source, in the same net's other entry, it does feed PHASE."""
    pads = [_pad(1, -2, 0, 3, 3, "VBUS", False),
            _pad(2, 2, 0, 3, 3, "PHASE", False)]
    if ref == "U5":
        pads = [f'{pad[:-1]} (pinfunction "{pin}"))'
                for pad, pin in zip(pads, ("VIN", "VOUT"))]
    link = _part(ref, 44, 33, pads).replace('"Value" "R5"', '"Value" "0R"')
    ends = [_part("J2", 54, 33, [_pad(1, 0, 0, 3, 3, "PHASE", False)]),
            _part("X7", 54, 38, [_pad(1, 0, 0, 3, 3, "PHASE", False)])]
    cons = _rail(source="J1", loads={ref: 0, "X9": 2.0})
    cons["power"] += [
        {"net": "PHASE", "current_a": 8.0, "loads": {ref: 0, "X7": 8.0},
         **({"source": ref if s == "ref" else s} if s else {})}
        for s in sources]
    p = _width(_to_x9(_board(tmp_path, 9.4, copper=[
        *_strap(9.1, y=20), link, *ends], constraints=cons)))
    on_vbus = [v for v in p["violations"] if v["net"] == "VBUS"
               and ref in [*v["refs"], *v.get("loads", ())]]
    said = any("it feeds" in r for r in p.get("not_judged") or [])
    assert (bool(on_vbus), said) == (fed, fed)

"""supply_balls: every supply ball of a BGA gets a way to its inner plane.

The planner runs without KiCad (--dry-run) on a synthetic ball grid with
filled inner planes. The slow test writes a board and has kicad-cli judge it.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests"))
import env  # noqa: E402
import geom  # noqa: E402
import kc  # noqa: E402
import supply_balls  # noqa: E402
from test_route_escape import _fp, _pad, board  # noqa: E402

pytest.importorskip("scipy.optimize")

N, PITCH, PAD = 5, 1.0, 0.5
CX, CY = 20.0, 30.0


def _zone(net, layer, x0, y0, x1, y1):
    pts = f"(xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1})"
    return (f'  (zone (net "{net}") (layer "{layer}") (uuid "z-{net}")\n'
            '    (connect_pads yes (clearance 0.2)) (min_thickness 0.2)\n'
            '    (fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3))\n'
            f'    (polygon (pts {pts}))\n'
            f'    (filled_polygon (layer "{layer}") (pts {pts})))\n')


def _via(x, y, net, layers='"F.Cu" "B.Cu"'):
    return (f'  (via (at {x} {y}) (size 0.45) (drill 0.2) (layers {layers})\n'
            f'    (net "{net}") (uuid "v-{x}-{y}"))\n')


def _spot(row, col):
    """The lattice spot below and right of ball (row, col)."""
    return (CX + (col - (N - 1) / 2 + 0.5) * PITCH,
            CY + (row - (N - 1) / 2 + 0.5) * PITCH)


def bga(tmp_path, net_of, extra="", vcc=(1, 1, 39, 39)):
    """U2, a 5 x 5 field at 1.0 mm; In1 is GND, In2 is VCC over `vcc`."""
    pads = "".join(
        _pad(f"{chr(65 + r)}{c + 1}", (c - 2) * PITCH, (r - 2) * PITCH,
             net_of(r, c), PAD) for r in range(N) for c in range(N))
    return board(tmp_path, n=4, connector=False, extra=(
        _fp("U2", CX, CY, pads, (3, 3)) + _zone("GND", "In1.Cu", 1, 1, 39, 39)
        + _zone("VCC", "In2.Cu", *vcc) + extra))


def checkers(r, c):
    return "GND" if (r + c) % 2 else "VCC"


def dry(pcb, *more):
    rep, _ = supply_balls.run(["--pcb", str(pcb), "--ref", "U2",
                               "--dry-run", *more])
    return rep


def vias(rep):
    return [o for o in rep["ops"] if o["op"] == "add_via"]


def wires(rep):
    return [o for o in rep["ops"] if o["op"] == "add_track"]


def test_every_ball_gets_a_way_down(tmp_path):
    pcb = bga(tmp_path, checkers)
    before = pcb.read_bytes()
    rep = dry(pcb)
    assert rep["violations"] == []
    nets = rep["bgas"]["U2"]["nets"]
    assert nets["VCC"] == {"balls": 13, "open_before": 13, "open_after": 0}
    assert nets["GND"] == {"balls": 12, "open_before": 12, "open_after": 0}
    assert len(wires(rep)) == 25                 # one way out of each ball
    at = [v["at"] for v in vias(rep)]
    assert min(math.dist(a, b) for i, a in enumerate(at)
               for b in at[:i]) >= 0.7 - 1e-6    # 0.5 mm between the holes
    assert pcb.read_bytes() == before and rep["written"] is False


def test_a_wire_ends_on_its_own_net(tmp_path):
    rep = dry(bga(tmp_path, checkers))
    ends = {(round(v["at"][0], 3), round(v["at"][1], 3)): v["net"]
            for v in vias(rep)}
    for r in range(N):
        for c in range(N):
            ends[(CX + (c - 2) * PITCH, CY + (r - 2) * PITCH)] = checkers(r, c)
    for w in wires(rep):
        for end in (w["start"], w["end"]):
            assert ends[(round(end[0], 3), round(end[1], 3))] == w["net"]


def test_signal_balls_are_left_alone(tmp_path):
    rep = dry(bga(tmp_path, lambda r, c: "GND" if r < 2 else f"/S{r}{c}"))
    assert set(rep["bgas"]["U2"]["nets"]) == {"GND"}
    assert {o["net"] for o in rep["ops"]} == {"GND"}


def test_a_joined_ball_is_not_given_a_second_via(tmp_path):
    x, y = _spot(2, 2)
    seg = (f'  (segment (start {CX} {CY}) (end {x} {y}) (width 0.2)'
           ' (layer "F.Cu") (net "VCC") (uuid "s1"))\n')
    rep = dry(bga(tmp_path, checkers, extra=_via(x, y, "VCC") + seg))
    assert rep["bgas"]["U2"]["nets"]["VCC"]["open_before"] == 12
    assert [x, y] not in [v["at"] for v in vias(rep)]
    assert not [w for w in wires(rep) if w["start"] == [CX, CY]]


def test_an_old_via_is_used_when_no_spot_is_free(tmp_path):
    # C3 has a VCC via on one of its four spots. With another spot free it
    # gets its own via; with the other three taken, a wire to the old one.
    x, y = _spot(2, 2)

    def one(r, c):
        return "VCC" if (r, c) == (2, 2) else f"/S{r}{c}"

    rep = dry(bga(tmp_path, one, extra=_via(x, y, "VCC")))
    assert len(vias(rep)) == 1
    slow = "".join(_via(*_spot(*s), "/SLOW") for s in ((1, 1), (1, 2), (2, 1)))
    rep = dry(bga(tmp_path, one, extra=_via(x, y, "VCC") + slow))
    assert vias(rep) == [] and rep["violations"] == []
    (w,) = wires(rep)
    assert w["end"] == [x, y]


def _walled(tmp_path, **kw):
    """One VCC ball, a slow signal's via on each of its four spots."""
    around = [_spot(2, 2), _spot(1, 2), _spot(2, 1), _spot(1, 1)]
    return bga(tmp_path, lambda r, c: "VCC" if (r, c) == (2, 2)
               else f"/S{r}{c}",
               extra="".join(_via(x, y, "/SLOW") for x, y in around), **kw)


def test_a_hole_in_the_way_is_named_before_the_fill_it_cut(tmp_path):
    rep = dry(_walled(tmp_path, vcc=(CX - 0.2, CY - 0.2, CX + 0.2, CY + 0.2)))
    (v,) = rep["violations"]
    assert "/SLOW" in v["nets"] and "no_plane" not in v["faults"]


def test_a_blocked_ball_names_what_is_in_the_way(tmp_path):
    rep = dry(_walled(tmp_path))
    (v,) = rep["violations"]
    assert (v["check"], v["severity"]) == ("supply_ball_open", "warning")
    assert v["net"] == "VCC" and "/SLOW" in v["nets"]
    assert "U2.C3" in v["msg"] and "/SLOW" in v["msg"]
    assert rep["ops"] == []


def test_a_ball_off_its_fill_says_no_plane(tmp_path):
    # the VCC island stops short of the right-hand columns
    rep = dry(bga(tmp_path, lambda r, c: "VCC" if (r, c) in ((2, 0), (2, 4))
                  else f"/S{r}{c}", vcc=(1, 1, CX - 0.5, 39)))
    (v,) = rep["violations"]
    assert "U2.C5" in v["msg"] and v["faults"] == {"no_plane": 4}
    assert v["plane_mm"] == 2.5 and "2.5 mm away" in v["msg"]
    assert rep["bgas"]["U2"]["nets"]["VCC"]["open_after"] == 1


def test_power_goes_first_when_the_spots_run_out(tmp_path):
    # C3 (VCC) and C4 (GND) share the two spots between them; the outer
    # spots of both are taken and no other ball is there to pass through
    blocked = [_spot(1, 1), _spot(2, 1), _spot(1, 3), _spot(2, 3),
               _spot(2, 2)]
    rep = dry(bga(tmp_path, lambda r, c: {(2, 2): "VCC", (2, 3): "GND"}.get(
        (r, c), f"/S{r}{c}"),
        extra="".join(_via(x, y, "/SLOW") for x, y in blocked)))
    assert [v["net"] for v in vias(rep)] == ["VCC"]
    assert [v["net"] for v in rep["violations"]] == ["GND"]


def test_width_is_taken_and_a_bad_one_refused(tmp_path):
    pcb = bga(tmp_path, checkers)
    rep = dry(pcb, "--width", "VCC=0.25")
    assert {w["width"] for w in wires(rep) if w["net"] == "VCC"} == {0.25}
    assert {w["width"] for w in wires(rep) if w["net"] == "GND"} == {0.2}
    for bad in ("VCC", "NOPE=0.2", "VCC=0", "VCC=wide"):
        with pytest.raises(supply_balls.CheckError):
            dry(pcb, "--width", bad)


def test_unknown_ref_and_net_are_errors(tmp_path):
    pcb = bga(tmp_path, checkers)
    for more in (["--ref", "U7"], ["--ref", "U2", "--nets", "NOPE"]):
        with pytest.raises(supply_balls.CheckError):
            supply_balls.run(["--pcb", str(pcb), "--dry-run", *more])


needs_kicad = pytest.mark.skipif(env.find_kicad_cli() is None,
                                 reason="KiCad not installed")


@needs_kicad
def test_live_written_board_is_clean_and_joined(tmp_path):
    pcb = bga(tmp_path, checkers)
    rep, _ = supply_balls.run(["--pcb", str(pcb), "--ref", "U2"])
    assert rep["violations"] == [] and rep["written"] is True
    bg = geom.BoardGeom.from_file(pcb)
    assert len(bg.vias_of()) == len(vias(rep))
    drc = kc.run_drc(env.find_kicad_cli(), pcb, refill=True)
    open_u2 = [v for v in drc["violations"] if v.get("source") ==
               "unconnected" and "U2" in str(v)]
    assert open_u2 == []
    again = dry(pcb)
    assert again["ops"] == [] and again["violations"] == []


@needs_kicad
def test_live_fault_leaves_the_board_as_it_was(tmp_path, monkeypatch):
    # a plan that shorts a signal must not reach the board
    pcb = bga(tmp_path, lambda r, c: "VCC" if (r, c) == (2, 2)
              else f"/S{r}{c}")
    before = pcb.read_bytes()
    real = supply_balls.ops_of
    monkeypatch.setattr(supply_balls, "ops_of", lambda got, f: [
        *real(got, f), {"op": "add_track", "start": [CX, CY],
                        "end": [CX + 1, CY], "width": 0.2,
                        "layer": "F.Cu", "net": "VCC"}])
    rep, _ = supply_balls.run(["--pcb", str(pcb), "--ref", "U2"])
    assert rep["written"] is False and pcb.read_bytes() == before
    assert "supply_balls_verify" in {v["check"] for v in rep["violations"]}

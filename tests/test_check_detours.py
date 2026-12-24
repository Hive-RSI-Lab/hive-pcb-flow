"""check_detours: a trace that takes the long way round fails, and the long
traces that are right do not.

  - a trace past both limits is an error, a milder one a warning, and the
    finding names the net and points at the far side      -> test_detour_*
  - a short net's wiggle, a net tuned to its set's longest
    member and a net with its own pour are no finding     -> test_quiet_*
  - a long power net is listed, not failed                -> test_power_*
  - a declared net is excused up to its max_mm, an entry
    that excuses nothing warns, a bad entry refuses       -> test_declared_*
  - route_improve leaves declared nets as routed          -> test_improve_*
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
import check_detours as cd  # noqa: E402
import geom  # noqa: E402
import route_improve  # noqa: E402
import route_quality as rq  # noqa: E402
from checklib import CheckError  # noqa: E402


def _fp(ref, x, y, net):
    return (f'(footprint "R" (layer "F.Cu") (at {x} {y}) '
            f'(property "Reference" "{ref}") (pad "1" smd rect (at 0 0) '
            f'(size 1 1) (layers "F.Cu") (net "{net}")))\n')


def _path(pts, net):
    return "".join(
        f'(segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width 0.25) '
        f'(layer "F.Cu") (net "{net}") (uuid "{net}{i}"))\n'
        for i, (a, b) in enumerate(zip(pts, pts[1:])))


def _net(net, x, y, span, out):
    """Two pads `span` apart, joined by a trace that runs `out` mm away."""
    return (_fp(f"R{net}1", x, y, net) + _fp(f"R{net}2", x + span, y, net)
            + _path([(x, y), (x, y + out), (x + span, y + out),
                     (x + span, y)], net))


def _board(tmp_path, body: str) -> Path:
    p = tmp_path / "b.kicad_pcb"
    p.write_text('(kicad_pcb (version 20240108) (generator "t") '
                 '(general (thickness 1.6))\n(layers (0 "F.Cu" signal) '
                 '(31 "B.Cu" signal) (44 "Edge.Cuts" user))\n' + body + ")\n",
                 encoding="utf-8")
    return p


def _check(tmp_path, body, cons=None):
    return cd.check_board(geom.load_board(_board(tmp_path, body)), cons)


@pytest.mark.parametrize("length, ideal, want", [
    (40.1, 20, "error"), (40.0, 20, "warning"),     # over, not at, 2 times
    (30, 10, "error"), (29.9, 10, "warning"),       # 20 mm longer or not
    (20, 9, "warning"), (18.9, 9, None),            # 10 mm longer or not
    (110, 70, "warning"), (105, 70, None),          # 1.5 times or not
    (5, 1, None),                                   # five times, 4 mm longer
])
def test_detour_limits(length, ideal, want):
    assert cd.grade(length, ideal) == want


def test_detour_fails_and_points_at_the_far_side(tmp_path):
    vs, facts = _check(tmp_path, _net("A", 0, 0, 10, 15)
                       + _net("B", 30, 0, 10, 6))
    assert [(v["severity"], v["kind"], v["net"]) for v in vs] == \
        [("error", "trace_detour", "A"), ("warning", "trace_detour", "B")]
    v = vs[0]
    assert v["length_mm"] == 40 and v["ideal_mm"] == 10 and v["ratio"] == 4
    assert tuple(v["pos"]) == (5.0, 15.0)
    assert sorted(v["refs"]) == ["RA1", "RA2"]
    assert facts["judged"] == 2


def test_quiet_on_a_direct_net_and_a_short_wiggle(tmp_path):
    vs, facts = _check(tmp_path, _net("A", 0, 0, 40, 3)
                       + _net("B", 0, 20, 1, 4))
    assert vs == [] and facts["judged"] == 2


def test_quiet_on_a_net_tuned_to_its_sets_longest_member(tmp_path):
    body = _net("LONG", 0, 0, 40, 0.5) + _net("TUNED", 0, 20, 10, 15)
    group = {"length_match": [{"nets": ["LONG", "TUNED"],
                               "max_skew_mm": 2}]}
    assert _check(tmp_path, body, group)[0] == []
    assert [v["net"] for v in _check(tmp_path, body)[0]] == ["TUNED"]


def test_quiet_on_a_net_with_its_own_pour(tmp_path):
    zone = ('(zone (net "A") (layer "F.Cu") (uuid "z") (hatch edge 0.5) '
            '(connect_pads (clearance 0.2)) (min_thickness 0.2) (fill yes) '
            '(polygon (pts (xy -5 -5) (xy 20 -5) (xy 20 20) (xy -5 20))))\n')
    vs, facts = _check(tmp_path, _net("A", 0, 0, 10, 15) + zone)
    assert vs == [] and facts["judged"] == 0


def test_power_net_is_listed_not_failed(tmp_path):
    vs, facts = _check(tmp_path, _net("+3V3", 0, 0, 10, 15))
    assert vs == []
    assert facts["rails_long"] == [
        {"net": "+3V3", "length_mm": 40.0, "ideal_mm": 10.0}]


def test_declared_net_is_excused_up_to_its_cap(tmp_path):
    body = _net("/m/LOOP1", 0, 0, 10, 15)
    entry = {"net": "/m/LOOP*", "reason": "open-circuit loop"}
    vs, facts = _check(tmp_path, body, {"detours_ok": [entry]})
    assert vs == [] and [d["net"] for d in facts["declared"]] == ["/m/LOOP1"]
    for cap, want in ((41, []), (39, ["error"])):
        vs, _ = _check(tmp_path, body,
                       {"detours_ok": [{**entry, "max_mm": cap}]})
        assert [v["severity"] for v in vs] == want


def test_declared_cap_holds_a_power_net_too(tmp_path):
    vs, _ = _check(tmp_path, _net("+3V3", 0, 0, 10, 15), {"detours_ok": [
        {"net": "+3V3", "reason": "heater", "max_mm": 30}]})
    assert [(v["severity"], v["net"]) for v in vs] == [("error", "+3V3")]


def test_declared_entry_that_excuses_nothing_warns(tmp_path):
    vs, _ = _check(tmp_path, _net("A", 0, 0, 40, 1), {"detours_ok": [
        {"net": "A", "reason": "was long"}, {"net": "GONE", "reason": "x"}]})
    assert [(v["severity"], v["kind"], v["net"]) for v in vs] == \
        [("warning", "detour_entry_stale", "A"),
         ("warning", "detour_entry_stale", "GONE")]


@pytest.mark.parametrize("rows, words", [
    ({"net": "A"}, "not a list"),
    (["A"], "not an object"),
    ([{"net": "A"}], "needs a reason"),
    ([{"net": "A", "reason": " "}], "needs a reason"),
    ([{"reason": "x"}], "needs a net"),
    ([{"net": "*", "reason": "x"}], "names every net"),
    ([{"net": "A", "reason": "x", "max_mm": "9"}], "max_mm"),
    ([{"net": "A", "reason": "x", "max_mm": True}], "max_mm"),
    ([{"net": "A", "reason": "x", "waive": 1}], "unknown keys"),
])
def test_declared_bad_entry_refuses(rows, words):
    with pytest.raises(CheckError, match=words):
        cd.entries({"detours_ok": rows})


def test_cli_fails_the_board_and_reads_the_constraints_beside_it(tmp_path):
    pcb, out = _board(tmp_path, _net("A", 0, 0, 10, 15)), tmp_path / "o.json"
    argv = ["--pcb", str(pcb), "--out", str(out)]
    assert cd.main(argv) == 1
    assert json.loads(out.read_text())["status"] == "violations"
    (tmp_path / "constraints.json").write_text(json.dumps(
        {"detours_ok": [{"net": "A", "reason": "test loop"}]}))
    assert cd.main(argv) == 0


def test_improve_leaves_declared_nets_as_routed(tmp_path, monkeypatch):
    pcb = _board(tmp_path, _net("A", 0, 0, 10, 15) + _net("B", 30, 0, 10, 15))
    cons = tmp_path / "constraints.json"
    cons.write_text(json.dumps(
        {"detours_ok": [{"net": "A", "reason": "test loop"}]}))
    kept = {}

    class Stop(Exception):
        pass

    def spy(*_a, **kw):
        kept["keep"] = set(kw["keep"])
        raise Stop
    monkeypatch.setattr(route_improve, "improve_staged", spy)
    with pytest.raises(Stop):
        route_improve.run(["--pcb", str(pcb), "--constraints", str(cons)])
    assert kept["keep"] == {"A"}
    q = rq.score_board(geom.load_board(pcb), None)
    assert route_improve.candidates(q, route_improve.DEFAULT_CLASSES,
                                    kept["keep"], set(), 0.95, 10) == ["B"]

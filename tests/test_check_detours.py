"""check_detours: a trace that takes the long way round fails, and the long
traces that are right do not.

  - a trace past both limits is an error, a milder one a warning, and the
    finding names the net and points at the far side      -> test_detour_*
  - a short net's wiggle, a net tuned to its set's longest
    member and a net its zones carry are no finding       -> test_quiet_*
  - a zone that doesn't reach the net's pads hides nothing -> test_zone_*
  - a long power net warns (only listed on a plane), and a
    signal with a rail's name in it is a signal           -> test_power_*
  - a declared net is excused up to its max_mm, an entry
    that excuses nothing warns, a bad entry refuses       -> test_declared_*
  - a board whose pads can't be read is refused            -> test_cli_*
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


def _zone(net, x0, y0, x1, y1, fill=None, layer="F.Cu"):
    def ring(a, b, c, d):
        return f"(pts (xy {a} {b}) (xy {c} {b}) (xy {c} {d}) (xy {a} {d}))"
    filled = (f'(filled_polygon (layer "{layer}") {ring(*fill)})'
              if fill else "")
    return (f'(zone (net "{net}") (layer "{layer}") (uuid "z{x0}{layer}") '
            '(hatch edge 0.5) (connect_pads (clearance 0.2)) '
            '(min_thickness 0.2) (fill yes) '
            f'(polygon {ring(x0, y0, x1, y1)}){filled})\n')


def _via(net, x, y):
    return (f'(via (at {x} {y}) (size 0.6) (drill 0.3) '
            f'(layers "F.Cu" "B.Cu") (net "{net}") (uuid "v{net}{x}{y}"))\n')


@pytest.mark.parametrize("layer", ["F.Cu", "B.Cu"])
def test_quiet_on_a_net_its_zones_carry(tmp_path, layer):
    vias = _via("A", 0, 0) + _via("A", 10, 0) if layer == "B.Cu" else ""
    vs, facts = _check(tmp_path, _net("A", 0, 0, 10, 15) + vias
                       + _zone("A", -5, -5, 20, 20, layer=layer))
    assert vs == [] and facts["judged"] == 0
    assert facts["unjudged"] == [{"net": "A", "length_mm": 40.0,
                                  "reason": "its zones reach or lie "
                                            "under every pad"}]


@pytest.mark.parametrize("vias, ideal", [((), 10), ((0,), 9.7)])
def test_zone_on_the_other_side_joins_no_pad_without_a_via(
        tmp_path, vias, ideal):
    """A top pad over a bottom zone is joined to it by a via, not by lying
    over it."""
    vs, facts = _check(tmp_path, _net("A", 0, 0, 10, 40)
                       + "".join(_via("A", x, 0) for x in vias)
                       + _zone("A", -5, -5, 20, 50, layer="B.Cu"))
    assert [(v["severity"], v["length_mm"], v["ideal_mm"]) for v in vs] == \
        [("error", 90, ideal)]
    assert facts["unjudged"] == []


def test_pads_in_a_row_over_a_plane_are_no_detour(tmp_path):
    """Five pads chained by 4 mm tracks to one via: the plane right under them
    is no distance away, but the chain is the shortest way along the pads."""
    row = "".join(_fp(f"R{i}", 4 * i, 0, "A") for i in range(5))
    body = (row + _path([(0, 0), (16, 0)], "A") + _via("A", 0, 0)
            + _fp("U1", 60, 0, "A") + _via("A", 60, 0)
            + _zone("A", -5, -5, 65, 5, layer="B.Cu"))
    assert _check(tmp_path, body)[0] == []


def test_zone_that_carries_the_net_past_a_pad_is_the_way_to_it(tmp_path):
    """A pour joins A to B, and C sits 10 mm above B: a track from C all the
    way back to A is a detour, whatever the distance from C to A. The way there is
    from the edge of C's via to the edge of the pour."""
    body = (_fp("A1", 0, 0, "A") + _fp("B1", 100, 0, "A")
            + _fp("C1", 100, 10, "A") + _zone("A", -1, -2, 101, 2)
            + _via("A", 100, 10) + _via("A", 0, 0)
            + _path([(100, 10), (0, 10), (0, 0)], "A").replace(
                "F.Cu", "B.Cu"))
    vs, _ = _check(tmp_path, body)
    assert [(v["severity"], v["length_mm"], v["ideal_mm"]) for v in vs] == \
        [("error", 110, 7.7)]


@pytest.mark.parametrize("x, ideal", [(-20, 20), (6, 6)])
def test_zone_under_a_pad_is_as_far_as_its_nearest_via(tmp_path, x, ideal):
    """The plane lies under both pads; the way to it is where it comes up."""
    body = (_fp("A1", -20, 0, "A") + _via("A", -20, 0)
            + (_via("A", x, 0) if x > 0 else "") + _fp("B1", 0, 0, "A")
            + _path([(0, 0), (0, 30), (-20, 30), (-20, 0)], "A")
            + _zone("A", -25, -5, 10, 5, layer="B.Cu"))
    vs, _ = _check(tmp_path, body)
    assert [(v["severity"], v["length_mm"]) for v in vs] == [("error", 80)]
    assert vs[0]["ideal_mm"] == pytest.approx(ideal, abs=0.35)


def test_through_pad_joins_zones_on_every_layer(tmp_path):
    body = _net("A", 0, 0, 10, 40).replace(
        "smd rect", "thru_hole rect").replace(
        '(size 1 1) (layers "F.Cu")',
        '(size 1 1) (drill 0.5) (layers "*.Cu")')
    vs, facts = _check(tmp_path, body
                       + _zone("A", -5, -5, 20, 50, layer="B.Cu"))
    assert vs == [] and len(facts["unjudged"]) == 1


def test_zone_on_one_pad_hides_nothing(tmp_path):
    vs, facts = _check(tmp_path, _net("A", 0, 0, 10, 15)
                       + _zone("A", -1, -1, 1, 1))
    assert [(v["severity"], v["net"]) for v in vs] == [("error", "A")]
    # 1 mm of the trace is inside the zone, and the route starts at its edge
    assert vs[0]["length_mm"] == 39 and vs[0]["ideal_mm"] == 9
    assert facts["judged"] == 1 and facts["unjudged"] == []


def test_zone_is_judged_by_its_fill_not_its_outline(tmp_path):
    vs, _ = _check(tmp_path, _net("A", 0, 0, 10, 15)
                   + _zone("A", -5, -5, 20, 20, fill=(-1, -1, 1, 1)))
    assert [(v["severity"], v["net"]) for v in vs] == [("error", "A")]


def test_zone_of_two_islands_leaves_the_gap_to_the_tracks(tmp_path):
    body = _zone("A", -1, -1, 1, 1) + _zone("A", 39, -1, 41, 1)
    assert _check(tmp_path, _net("A", 0, 0, 40, 3) + body)[0] == []
    vs, _ = _check(tmp_path, _net("A", 0, 0, 40, 30) + body)
    assert [(v["severity"], v["ideal_mm"]) for v in vs] == [("error", 38)]


def test_zone_no_pad_touches_can_only_shorten_the_route(tmp_path):
    body = _net("A", 0, 0, 40, 25)
    far = _check(tmp_path, body + _zone("A", 0, 90, 5, 95))[0]
    way = _check(tmp_path, body + _zone("A", 5, -1, 35, 1, layer="B.Cu"))[0]
    assert [v["ideal_mm"] for v in far] == [40]
    assert [v["ideal_mm"] for v in way] == [10]


def test_zone_named_in_planes_but_never_drawn_hides_nothing(tmp_path):
    vs, _ = _check(tmp_path, _net("A", 0, 0, 10, 15),
                   {"planes": [{"net": "A", "layer": "B.Cu"}]})
    assert [(v["severity"], v["net"]) for v in vs] == [("error", "A")]


def test_unrouted_net_is_listed_with_the_reason(tmp_path):
    _, facts = _check(tmp_path, _fp("R1", 0, 0, "A") + _fp("R2", 9, 0, "A")
                      + _fp("R3", 20, 0, "ONE"))
    assert facts["unjudged"] == [
        {"net": "A", "reason": "no tracks", "length_mm": 0.0}]


def test_power_net_past_the_error_limit_warns(tmp_path):
    vs, facts = _check(tmp_path, _net("+3V3", 0, 0, 10, 15)
                       + _net("VDD", 30, 0, 10, 6))
    assert [(v["severity"], v["net"]) for v in vs] == [("warning", "+3V3")]
    assert facts["rails_long"] == [
        {"net": "+3V3", "length_mm": 40.0, "ideal_mm": 10.0},
        {"net": "VDD", "length_mm": 22.0, "ideal_mm": 10.0}]


@pytest.mark.parametrize("name, rail", [
    ("+3V3", 1), ("/psu/+12V", 1), ("+5V_USB", 1), ("3V3_SW", 1), ("+1.8V", 1),
    ("VDD", 1), ("/AVDDL", 1), ("VDD_IO", 1), ("VBUS_F", 1), ("VIN", 1),
    ("VCC3V3", 0), ("GND", 1), ("AGND", 1), ("PGND1", 1), ("VBAT", 1), ("VDC", 1),
    ("/VDC_SENSE", 0),
    ("/SDIO_3V3_D0", 0), ("/ADC_1V8_CLK", 0), ("/VREF_DAC_CS", 0),
    ("/VIN_SENSE", 0), ("/VBUS_DET", 0), ("/V1_EN", 0), ("/LVL_3V3_TX", 0),
    ("+IN", 0), ("/OUT_A", 0), ("/power/SCL", 0), ("SW", 0), ("VGA_R", 0),
])
def test_power_name_is_the_whole_name(name, rail):
    assert cd._rail_name(name) is bool(rail)


def test_power_net_by_constraints_or_an_unnamed_supply_pin(tmp_path):
    body = _net("/HOT", 0, 0, 10, 15)
    for cons, want in ((None, "error"),
                       ({"power": [{"net": "/HOT", "current_a": 1}]},
                        "warning")):
        assert [v["severity"] for v in _check(tmp_path, body, cons)[0]] == \
            [want]
    # a pour on one pad makes the net's class `plane`: still declared power
    poured = body + _zone("/HOT", -1, -1, 1, 1)
    for cons, want in ((None, "error"),
                       ({"power": [{"net": "/HOT", "current_a": 1}]},
                        "warning")):
        assert [v["severity"] for v in _check(tmp_path, poured, cons)[0]] == \
            [want]
    auto = _net("Net-(U1-VDDA)", 0, 0, 10, 15)
    assert _check(tmp_path, auto)[0][0]["severity"] == "error"
    pin = auto.replace('(net "Net-(U1-VDDA)"))',
                       '(net "Net-(U1-VDDA)") (pinfunction "VDDA") '
                       '(pintype "power_in"))', 1)
    assert pin != auto
    assert _check(tmp_path, pin)[0][0]["severity"] == "warning"


def _on_pins(body, net, *pins):
    """body with the net's pads on chip pins of these names, in order."""
    for pin in pins:
        was = body
        body = body.replace(f'(net "{net}"))', f'(net "{net}" ) '
                            f'(pinfunction "{pin}") (pintype "passive"))', 1)
        assert body != was
    return body


@pytest.mark.parametrize("net, pins, want", [
    ("P_1V2_FPGA", ("VCC_1", "VDDQ[3]"), "warning"),   # feeds two chips
    ("P_1V2_FPGA", ("VCC_1", "2"), "error"),           # one supply pin only
    ("/AUDIO", ("VOUT", "VIN"), "error"),              # a DAC to an amplifier
    ("/VBUS_DET", ("VBUS_SENSE", "PA9"), "error"),
])
def test_power_net_by_the_supply_pins_it_feeds(tmp_path, net, pins, want):
    body = _on_pins(_net(net, 0, 0, 10, 15), net, *pins)
    assert [v["severity"] for v in _check(tmp_path, body)[0]] == [want]


def test_power_net_on_a_plane_is_only_listed(tmp_path):
    """Two of three pads on the zone: the track runs beside a plane that
    already carries it. One of three: the track is the rail."""
    body = _net("+3V3", 0, 0, 10, 30) + _fp("R9", 60, 0, "+3V3")
    vs, facts = _check(tmp_path, body + _zone("+3V3", -2, -2, 12, 2))
    assert vs == [] and facts["rails_long"] == []   # 50 mm to go to R9
    body = _net("+3V3", 0, 0, 10, 60) + _fp("R9", 20, 0, "+3V3")
    vs, facts = _check(tmp_path, body + _zone("+3V3", -2, -2, 12, 2))
    assert vs == [] and [r["net"] for r in facts["rails_long"]] == ["+3V3"]
    vs, _ = _check(tmp_path, body + _zone("+3V3", -2, -2, 2, 2))
    assert [(v["severity"], v["net"]) for v in vs] == [("warning", "+3V3")]


def test_a_pour_on_each_pad_is_no_plane(tmp_path):
    """Two small pours, one per pad: the track is still the rail. Vias from
    both pours to one plane make it a plane."""
    body = (_net("+5V", 0, 0, 10, 40) + _zone("+5V", -1, -1, 1, 1)
            + _zone("+5V", 9, -1, 11, 1))
    vs, facts = _check(tmp_path, body)
    assert [(v["severity"], v["net"]) for v in vs] == [("warning", "+5V")]
    vs, _ = _check(tmp_path, body + _via("+5V", 0, 0) + _via("+5V", 10, 0)
                   + _zone("+5V", -2, -2, 12, 2, layer="B.Cu"))
    assert vs == []


def test_zone_stubs_are_not_added_up(tmp_path):
    """Pads tied to the plane under them by 5 mm tracks: 12 of them are no
    60 mm detour for the one pad 6 mm off the plane. A 68 mm loop is."""
    plane = _zone("A", -5, -1, 100, 9, layer="B.Cu")
    body = plane + _fp("FAR", 0, -7, "A") + "".join(
        _fp(f"R{i}", 8 * i, 0, "A") + _path([(8 * i, 0), (8 * i, 5)], "A")
        + _via("A", 8 * i, 5) for i in range(12))
    assert _check(tmp_path, body)[0] == []
    vs, _ = _check(tmp_path, body + _path(
        [(0, -7), (0, -37), (8, -37), (8, 0)], "A"))
    assert [(v["severity"], v["net"]) for v in vs] == [("error", "A")]


def test_declared_net_is_excused_up_to_its_cap(tmp_path):
    body = _net("/m/LOOP1", 0, 0, 10, 15)
    entry = {"net": "/m/LOOP*", "reason": "open-circuit loop"}
    for cap, want in ((41, []), (39, ["error"])):
        vs, facts = _check(tmp_path, body,
                           {"detours_ok": [{**entry, "max_mm": cap}]})
        assert [v["severity"] for v in vs] == want
        assert [d["net"] for d in facts["declared"]] == ["/m/LOOP1"]


@pytest.mark.parametrize("order", [1, -1])
def test_declared_twice_the_lowest_cap_holds(tmp_path, order):
    rows = [{"net": "/m/LOOP*", "reason": "a", "max_mm": 100},
            {"net": "/m/LOOP1", "reason": "b", "max_mm": 30}][::order]
    vs, facts = _check(tmp_path, _net("/m/LOOP1", 0, 0, 10, 15),
                       {"detours_ok": rows})
    # and the entry that lost isn't called stale
    assert [(v["severity"], v["kind"]) for v in vs] == \
        [("error", "trace_detour")]
    assert facts["declared"][0]["max_mm"] == 30


def test_declared_cap_under_the_limits_is_one_finding(tmp_path):
    vs, _ = _check(tmp_path, _net("A", 0, 0, 40, 1), {"detours_ok": [
        {"net": "A", "reason": "x", "max_mm": 30}]})
    assert [(v["severity"], v["kind"]) for v in vs] == \
        [("error", "trace_detour")]


def test_declared_cap_holds_a_net_its_zones_carry(tmp_path):
    body = _net("A", 0, 0, 10, 15) + _zone("A", -5, -5, 20, 20)
    vs, _ = _check(tmp_path, body, {"detours_ok": [
        {"net": "A", "reason": "x", "max_mm": 30}]})
    assert [(v["severity"], v["length_mm"]) for v in vs] == [("error", 40)]


def test_declared_by_a_name_that_reads_as_a_glob(tmp_path):
    vs, facts = _check(tmp_path, _net("D[0]", 0, 0, 10, 15)
                       + _net("D0", 30, 0, 10, 15), {"detours_ok": [
                           {"net": "D[0]", "reason": "x", "max_mm": 41}]})
    assert [d["net"] for d in facts["declared"]] == ["D[0]"]
    assert [v["net"] for v in vs] == ["D0"]


def test_declared_cap_holds_a_power_net_too(tmp_path):
    vs, _ = _check(tmp_path, _net("+3V3", 0, 0, 10, 15), {"detours_ok": [
        {"net": "+3V3", "reason": "heater", "max_mm": 30}]})
    assert [(v["severity"], v["net"]) for v in vs] == [("error", "+3V3")]


def test_declared_entry_that_excuses_nothing_warns(tmp_path):
    vs, _ = _check(tmp_path, _net("A", 0, 0, 40, 1), {"detours_ok": [
        {"net": "A", "reason": "was long", "max_mm": 90},
        {"net": "GONE", "reason": "x", "max_mm": 90}]})
    assert [(v["severity"], v["kind"], v["net"]) for v in vs] == \
        [("warning", "detour_entry_stale", "A"),
         ("warning", "detour_entry_stale", "GONE")]


@pytest.mark.parametrize("rows, words", [
    ({"net": "A"}, "not a list"),
    (["A"], "not an object"),
    ([{"net": "A"}], "needs a reason"),
    ([{"net": "A", "reason": " "}], "needs a reason"),
    ([{"reason": "x"}], "needs a net"),
    ([{"net": "A", "reason": "x"}], "needs a max_mm"),
    ([{"net": "*", "reason": "x"}], "too many nets"),
    ([{"net": "[!~]*", "reason": "x", "max_mm": 9}], "too many nets"),
    ([{"net": "*[A-Z]*", "reason": "x", "max_mm": 9}], "too many nets"),
    ([{"net": "*[]A-Z]*", "reason": "x", "max_mm": 9}], "too many nets"),
    ([{"net": "/*_?", "reason": "x", "max_mm": 9}], "too many nets"),
    ([{"net": "A", "reason": "x", "max_mm": float("inf")}], "max_mm"),
    ([{"net": "A", "reason": "x", "max_mm": "9"}], "max_mm"),
    ([{"net": "A", "reason": "x", "max_mm": True}], "max_mm"),
    ([{"net": "A", "reason": "x", "max_mm": 9, "waive": 1}], "unknown keys"),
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
        {"detours_ok": [{"net": "A", "reason": "loop", "max_mm": 41}]}))
    assert cd.main(argv) == 0


def test_cli_refuses_a_board_whose_pads_it_cannot_read(tmp_path, capsys):
    """KiCad 5 writes `module` for `footprint`: no pads, so nothing long."""
    pcb = _board(tmp_path, _net("A", 0, 0, 10, 15).replace("(footprint",
                                                           "(module"))
    assert cd.main(["--pcb", str(pcb)]) == 2
    assert "kicad-cli pcb upgrade" in "".join(capsys.readouterr())


def test_improve_leaves_declared_nets_as_routed(tmp_path, monkeypatch):
    pcb = _board(tmp_path, _net("A", 0, 0, 10, 15) + _net("B", 30, 0, 10, 15))
    cons = tmp_path / "constraints.json"
    cons.write_text(json.dumps(
        {"detours_ok": [{"net": "A", "reason": "loop", "max_mm": 41}]}))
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

"""T2 regression tests for check_current gate blind spots.

Derived from LEARNINGS.md:
 - 2026-07-28 [routing][check_current]: via-count rule is net-wide; overrides
   fed only track widths (a 1 A fuse tap on a 5 A net needed 10 vias).
 - 2026-07-29 [check_current][gates]: plane-fed rail = every via is a 1-via
   leaf cluster (27 unsatisfiable clusters on lumina-carrier +3V3).
 - 2026-07-29 [check_current][gates]: no bridge awareness - undersized_track
   could not say whether a parallel same-net path exists.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from pathlib import Path

import pytest
from shapely.geometry import Point
from shapely.ops import unary_union

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
PYTHON = sys.executable
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import _boards  # noqa: E402
import check_current  # noqa: E402
import gate  # noqa: E402
import geom  # noqa: E402
import releaselib  # noqa: E402



def _kcl_body(two: bool, vias=None) -> str:
    """STUB_BODY plus freewheel diode D5 from +3V3 to SW: one or two 1-via
    stubs reach its one +3V3 pad, 2.4 mm apart (two clusters); `vias`
    (x positions on y = 8) places them elsewhere."""
    vias = vias or ((11.8,), (11.8, 14.2))[two]
    return STUB_BODY + "".join(f"""  (via (at {x} 8) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "+3V3"))
  (segment (start {x} 8) (end 13 8) (width 0.3) (layer "F.Cu") (net "+3V3"))
""" for x in vias) + """  (footprint "t:D" (at 13 8)
    (layer "F.Cu")
    (property "Reference" "D5" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "+3V3"))
    (pad "2" smd rect (at 4 0) (size 1 1) (layers "F.Cu") (net "SW")))
"""


KCL_CONS = {"power": [{"net": "SW", "current_a": 0.4,
                       "overrides": [{"current_a": 0.8}]}]}


@pytest.fixture(scope="module")
def kcl_bgs(tmp_path_factory):
    return {two: _board(tmp_path_factory, f"kcl{int(two)}", _kcl_body(two))
            for two in (False, True)}


def test_stub_of_two_net_part_bounded_by_other_net_entry(kcl_bgs):
    """D5 has no load_bound, but its other pad is on SW, whose entry
    carries at most 0.8 A (the larger of current_a and its overrides): by
    KCL that bounds the stub. Its two clusters share D5's one pad, so their
    vias pool: 2 vias for 0.8 A pass."""
    vs, facts = check_current.check_net(kcl_bgs[True], STUB_ENTRY, KCL_CONS)
    assert [v["pos"] for v in vs
            if v["kind"] == "insufficient_transition_vias"] == [[2.0, 5.0]]
    stubs = [b for b in facts["leaf_branches"] if b["loads"] == ["D5"]]
    assert [(b["pos"], b["current_a"], b["pooled_vias"]) for b in stubs] == [
        ([11.8, 8.0], 0.8, 2), ([14.2, 8.0], 0.8, 2)]


def test_single_via_stub_short_at_kcl_bound(kcl_bgs):
    """One via for D5's 0.8 A is short: an error at the bound."""
    vs, _ = check_current.check_net(kcl_bgs[False], STUB_ENTRY, KCL_CONS)
    via = [v for v in vs if v["pos"] == [11.8, 8.0]
           and v["kind"] == "insufficient_transition_vias"]
    assert [(v["severity"], v["current_a"], v["required"]) for v in via] == [
        ("error", 0.8, 2)]


def test_two_net_part_without_entry_stays_unjudged(kcl_bgs):
    """No power entry on SW: D5's draw is unknown and its stubs unjudged."""
    vs, facts = check_current.check_net(kcl_bgs[True], STUB_ENTRY, {})
    assert [v["pos"] for v in vs
            if v["kind"] == "insufficient_transition_vias"] == [[2.0, 5.0]]
    assert {tuple(u["pos"]) for u in facts["unjudged"]
            if u["refs"] == ["D5"]} == {(11.8, 8.0), (14.2, 8.0)}

# ---- synthetic boards (helper copied from tests/test_checks.py) ------------

def _board(tmp_path_factory, name: str, body: str) -> geom.BoardGeom:
    text = f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 20 10) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body})
"""
    p = tmp_path_factory.mktemp(name) / f"{name}.kicad_pcb"
    p.write_text(text, encoding="utf-8")
    return geom.load_board(p)


def _kinds(vs, kind):
    return [v for v in vs if v["kind"] == kind]


# ---- fixture A: plane-fed rail (LEARNINGS 2026-07-29 shape) ----------------
# Full B.Cu plane on +3V3; three 1-via leaf taps >2 mm apart, each with a
# short 0.3 mm F.Cu escape. At 1.0 A / 0.5 A-per-via every cluster needs 2.

PLANE_FED_BODY = """  (zone (net "+3V3") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10))))
  (via (at 3 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "+3V3"))
  (via (at 10 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "+3V3"))
  (via (at 17 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "+3V3"))
  (segment (start 3 5) (end 3.8 5) (width 0.3) (layer "F.Cu") (net "+3V3"))
  (segment (start 10 5) (end 10.8 5) (width 0.3) (layer "F.Cu") (net "+3V3"))
  (segment (start 17 5) (end 17.8 5) (width 0.3) (layer "F.Cu") (net "+3V3"))
"""

ENTRY_A = {"net": "+3V3", "current_a": 1.0, "via_amps": 0.5}


@pytest.fixture(scope="module")
def plane_fed_bg(tmp_path_factory):
    return _board(tmp_path_factory, "planefed", PLANE_FED_BODY)


def test_plane_fed_absent_keeps_old_errors(plane_fed_bg):
    """Control: without plane_fed the three 1-via taps are hard errors."""
    vs, facts = check_current.check_net(plane_fed_bg, dict(ENTRY_A))
    weak = _kinds(vs, "insufficient_transition_vias")
    assert len(weak) == 3
    assert all(v["severity"] == "error" for v in weak)
    assert all(v["required"] == 2 and v["vias"] == 1 for v in weak)
    assert {tuple(v["pos"]) for v in weak} == {(3.0, 5.0), (10.0, 5.0),
                                               (17.0, 5.0)}
    assert "advisory" not in weak[0]
    assert "plane_fed" not in facts


def test_plane_fed_downgrades_to_advisory(plane_fed_bg):
    vs, facts = check_current.check_net(
        plane_fed_bg, dict(ENTRY_A, plane_fed=True))
    weak = _kinds(vs, "insufficient_transition_vias")
    assert len(weak) == 3
    assert all(v["severity"] == "warning" for v in weak)
    assert all(v["advisory"] is True for v in weak)
    assert {tuple(v["pos"]) for v in weak} == {(3.0, 5.0), (10.0, 5.0),
                                               (17.0, 5.0)}
    # 0.3 mm escapes at the 1.0 A full-budget screen are advisory too
    thin = _kinds(vs, "undersized_track")
    assert thin and all(v["severity"] == "warning" and v["advisory"] is True
                        for v in thin)
    # violations reported, but nothing at error severity
    assert vs and not any(v["severity"] == "error" for v in vs)
    assert facts["plane_fed"] is True
    assert facts["advisory_violations"] == len(vs) == 6


def test_plane_fed_override_region_stays_error(plane_fed_bg):
    """The regulator-feed tap declared via an override stays enforceable."""
    entry = dict(ENTRY_A, plane_fed=True,
                 overrides=[{"near": [3, 5], "radius_mm": 1.0,
                             "current_a": 1.0}])
    vs, _ = check_current.check_net(plane_fed_bg, entry)
    weak = _kinds(vs, "insufficient_transition_vias")
    assert len(weak) == 3
    by_pos = {tuple(v["pos"]): v for v in weak}
    tap1 = by_pos[(3.0, 5.0)]
    assert tap1["severity"] == "error" and tap1["required"] == 2
    assert "advisory" not in tap1
    for pos in [(10.0, 5.0), (17.0, 5.0)]:
        assert by_pos[pos]["severity"] == "warning"
        assert by_pos[pos]["advisory"] is True


def test_plane_fed_clean_rail_passes(tmp_path_factory):
    """A plane-fed rail with adequate copper stays status pass."""
    body = """  (zone (net "+3V3") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10))))
  (via (at 10 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "+3V3"))
  (segment (start 10 5) (end 12 5) (width 0.5) (layer "F.Cu") (net "+3V3"))
"""
    bg = _board(tmp_path_factory, "planeok", body)
    entry = {"net": "+3V3", "current_a": 0.4, "via_amps": 0.5,
             "plane_fed": True}
    vs, facts = check_current.check_net(bg, entry)
    assert vs == []
    assert facts["plane_fed"] is True
    assert facts["advisory_violations"] == 0
    cons = bg.path.parent / "c.json"
    cons.write_text(json.dumps({"power": [entry]}), encoding="utf-8")
    payload, out = check_current.run(
        ["--pcb", str(bg.path), "--constraints", str(cons)])
    assert payload["status"] == "pass" and out is None


# ---- fixture B: declared plane-fed without a plane -------------------------

# ---- #828: plane-fed stubs carry their own loads, not the rail's budget
# B.Cu plane fed by U1 through one via, with loads U3 and U4 on it; U2 hangs
# off the plane on a single via and a 0.15 mm F.Cu stub. At 1.0 A / 0.5 A per via both screen out.

STUB_BODY = PLANE_FED_BODY.split("  (via")[0] + """  (via (at 2 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "+3V3"))
  (footprint "t:U" (at 2 5)
    (layer "F.Cu")
    (property "Reference" "U1" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "+3V3")))
  (via (at 12 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "+3V3"))
  (segment (start 12 5) (end 16 5) (width 0.15) (layer "F.Cu") (net "+3V3"))
  (footprint "t:U" (at 16.5 5)
    (layer "F.Cu")
    (property "Reference" "U2" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "+3V3")))
""" + "".join(f"""  (footprint "t:U" (at 7 {y})
    (layer "B.Cu")
    (property "Reference" "U{i}" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "B.Cu") (net "+3V3")))
""" for i, y in ((3, 2), (4, 8)))
STUB_ENTRY = dict(ENTRY_A, plane_fed=True, source="U1")


@pytest.fixture(scope="module")
def stub_bg(tmp_path_factory):
    return _board(tmp_path_factory, "planestub", STUB_BODY)


def test_plane_fed_stub_of_unknown_load_is_unjudged(stub_bg):
    """U2's draw is unknown: its stub is not charged the rail's 1.0 A. U1's
    via holds the named source, whose output the entry gives (1.0 A): one
    via is short for it, so that stays an error (#845)."""
    vs, facts = check_current.check_net(stub_bg, STUB_ENTRY)
    assert [(v["kind"], v["pos"], v["severity"]) for v in vs] == [
        ("insufficient_transition_vias", [2.0, 5.0], "error")]
    assert vs[0]["source_stub"] is True and "source stub" in vs[0]["msg"]
    assert {(u["kind"], tuple(u["refs"])) for u in facts["unjudged"]} == {
        ("undersized_track", ("U2",)),
        ("insufficient_transition_vias", ("U2",))}


def test_source_stub_with_enough_vias_passes(stub_bg):
    """The same source stub at 0.5 A needs one via and has it."""
    vs, _ = check_current.check_net(stub_bg, dict(STUB_ENTRY, current_a=0.5))
    assert [v for v in vs if v.get("source_stub")] == []


def test_unnamed_source_stub_stays_advisory(stub_bg):
    """No named source: the output current is not known, so the full-budget
    screen stays a warning."""
    entry = {k: v for k, v in STUB_ENTRY.items() if k != "source"}
    vs, _ = check_current.check_net(stub_bg, entry)
    assert [v for v in vs if v.get("source_stub")] == []
    assert all(v["severity"] == "warning" for v in vs)


def test_plane_fed_stub_judged_at_its_load(stub_bg):
    vs, facts = check_current.check_net(
        stub_bg, dict(STUB_ENTRY, loads={"U2": 0.1}))
    assert [v["pos"] for v in vs] == [[2.0, 5.0]]
    assert {b["kind"] for b in facts["leaf_branches"]} == {
        "undersized_track", "insufficient_transition_vias"}


def test_plane_fed_stub_undersized_for_its_load_is_error(stub_bg):
    """Keep it loud: 0.9 A through one via and a 0.15 mm track is an error,
    not an advisory warning."""
    vs, _ = check_current.check_net(
        stub_bg, dict(STUB_ENTRY, loads={"U2": 0.9}))
    bad = [v for v in vs if v["severity"] == "error"
           and not v.get("source_stub")]
    assert {v["kind"] for v in bad} == {"undersized_track",
                                        "insufficient_transition_vias"}
    assert all(v["leaf_loads"] == ["U2"] and v["current_a"] == 0.9
               and "advisory" not in v for v in bad)
    via = _kinds(bad, "insufficient_transition_vias")[0]
    assert via["required"] == 2 and "plane-fed stub" in via["msg"]


def _ov(near, amps):
    return [{"near": near, "radius_mm": 1.0, "current_a": amps}]


CAP_TAP_BODY = STUB_BODY.replace(
    '(property "Reference" "U2" (at 0 0 0))',
    '(property "Reference" "C2" (at 0 0 0))\n'
    '    (property "Value" "100nF" (at 0 0 0))')


def test_leaf_cap_tap_inside_override_passes(tmp_path_factory):
    """An override over C2's tap states the region's current, not C2's: the
    one-via decoupling tap off the plane is left to check_decoupling, as it
    is outside the override, not charged 1.5 A."""
    bg = _board(tmp_path_factory, "planecapov", CAP_TAP_BODY)
    for ov in ([], _ov([12, 5], 1.5)):
        vs, facts = check_current.check_net(
            bg, dict(STUB_ENTRY, overrides=ov))
        assert [v["pos"] for v in _kinds(vs, "insufficient_transition_vias")
                ] == [[2.0, 5.0]]
        assert {"kind": "insufficient_transition_vias", "pos": [12.0, 5.0],
                "refs": ["C2"], "why": "decoupling, 1 uF or less: "
                "check_decoupling's"} in facts["unjudged"]


def test_unbounded_tap_inside_override_stays_error(stub_bg):
    """U2's draw is unknown: inside the override the tap is not let off as
    unjudged; it keeps the override current."""
    vs, _ = check_current.check_net(stub_bg, dict(
        STUB_ENTRY, overrides=_ov([12, 5], 1.5)))
    tap = [v for v in _kinds(vs, "insufficient_transition_vias")
           if v["pos"] == [12.0, 5.0]]
    assert len(tap) == 1 and tap[0]["severity"] == "error"
    assert tap[0]["required"] == 3 and "advisory" not in tap[0]


def test_series_transition_inside_override_stays_error(stub_bg):
    """U1's via is the trunk that feeds the plane: inside an override it is
    still judged at the override's 1.5 A and one via is short."""
    vs, _ = check_current.check_net(stub_bg, dict(
        STUB_ENTRY, loads={"U2": 0.1}, overrides=_ov([2, 5], 1.5)))
    trunk = [v for v in _kinds(vs, "insufficient_transition_vias")
             if v["pos"] == [2.0, 5.0]]
    assert len(trunk) == 1 and trunk[0]["severity"] == "error"
    assert trunk[0]["required"] == 3 and "1.50 A" in trunk[0]["msg"]
    assert "advisory" not in trunk[0] and not trunk[0].get("source_stub")


# ---- review of #1843: unknown loads, bulk caps and KCL sources in overrides

def _island(x0, y0, x1, y1) -> str:
    return f"""  (zone (net "+3V3") (layer "F.Cu")
    (polygon (pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1})))
    (filled_polygon (layer "F.Cu")
      (pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1}))))
"""


_U1_VIA = ('  (via (at 2 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") '
           '(net "+3V3"))\n')


def _tap(vs, pos):
    return [(v["severity"], v["required"]) for v in vs
            if v["kind"] == "insufficient_transition_vias" and v["pos"] == pos]


def test_pour_island_stitch_inside_override_stays_error(tmp_path_factory):
    """P1: U2 hangs off an F.Cu pour island stitched to the plane by one via
    inside a 1.5 A override. Nothing traced reaches the via, so its loads
    are unknown, not 0 A: the override error stays."""
    body = STUB_BODY.replace(
        '  (segment (start 12 5) (end 16 5) (width 0.15) (layer "F.Cu") '
        '(net "+3V3"))\n', _island(11, 3.5, 17.5, 6.5))
    bg = _board(tmp_path_factory, "p1island", body)
    vs, facts = check_current.check_net(bg, dict(
        STUB_ENTRY, overrides=_ov([12, 5], 1.5)))
    assert _tap(vs, [12.0, 5.0]) == [("error", 3)]
    assert not [b for b in facts.get("leaf_branches") or []
                if b["pos"] == [12.0, 5.0]]


def test_source_island_via_inside_override_stays_error(tmp_path_factory):
    """P4: the source U1 sits on an F.Cu island with one via down to the
    plane, inside a 1.5 A override: the regulator-feed trunk the override
    protects. Unknown loads must not pass it at 0 A."""
    body = STUB_BODY.replace(_U1_VIA, _U1_VIA.replace("at 2 5", "at 5 5")) \
        + _island(1, 3.5, 6, 6.5)
    bg = _board(tmp_path_factory, "p4island", body)
    vs, facts = check_current.check_net(bg, dict(
        STUB_ENTRY, overrides=_ov([5, 5], 1.5)))
    assert _tap(vs, [5.0, 5.0]) == [("error", 3)]
    assert not facts.get("leaf_branches")


def test_bulk_cap_inside_override_stays_error(tmp_path_factory):
    """M2: a 470 uF bulk cap's stub inside a 4 A override has no ripple
    figure (no converter declared). Outside it the stub is unjudged, as
    before; inside it the override error stays instead of going silent."""
    body = STUB_BODY.replace(
        '(property "Reference" "U2" (at 0 0 0))',
        '(property "Reference" "C2" (at 0 0 0))\n'
        '    (property "Value" "470uF" (at 0 0 0))')
    bg = _board(tmp_path_factory, "bulkcapov", body)
    vs, facts = check_current.check_net(bg, dict(
        STUB_ENTRY, overrides=_ov([12, 5], 4.0)))
    assert _tap(vs, [12.0, 5.0]) == [("error", 8)]
    assert not [u for u in facts.get("unjudged") or []
                if u["pos"] == [12.0, 5.0]]
    vs, facts = check_current.check_net(bg, STUB_ENTRY)
    assert _tap(vs, [12.0, 5.0]) == []
    assert [u["why"] for u in facts["unjudged"] if u["pos"] == [12.0, 5.0]
            and u["kind"] == "insufficient_transition_vias"] == [
        "no converter to read on +3V3"]


def test_decoupling_via_stub_inside_override_is_unjudged(tmp_path_factory):
    """par2 C4/C5: caps of 1 uF or less hang off the plane on their own
    via stubs (two 1-via clusters, no track to judge) inside a 4 A
    override: they are check_decoupling's, so the tap is unjudged with that
    why, as on the cluster path; a 470 uF cap there keeps the error."""
    ov = dict(STUB_ENTRY, overrides=_ov([11.8, 8], 4.0))
    for value, err in (("100nF", []), ("470uF", [("error", 8)])):
        body = _kcl_body(True).replace('"t:D"', '"t:C"').replace(
            '(property "Reference" "D5" (at 0 0 0))',
            '(property "Reference" "C5" (at 0 0 0))\n'
            f'    (property "Value" "{value}" (at 0 0 0))')
        bg = _board(tmp_path_factory, f"decvia{value}", body)
        vs, facts = check_current.check_net(bg, ov)
        assert _tap(vs, [11.8, 8.0]) == err
        assert [u.get("why") for u in facts.get("unjudged") or []
                if u["pos"] == [11.8, 8.0]] == (
            ["decoupling, 1 uF or less: check_decoupling's"] if not err
            else [])


def test_kcl_bound_records_its_source_even_understated(kcl_bgs):
    """M1: the KCL bound is only as good as the other net's entry. An SW
    entry understated at 0.4 A lets D5's two pooled vias pass (by design),
    and the leaf_branch names the entry it relied on, so a reader can trace
    the GND/rail pass back to SW's figure."""
    cons = {"power": [{"net": "SW", "current_a": 0.4}]}
    vs, facts = check_current.check_net(kcl_bgs[True], STUB_ENTRY, cons)
    stubs = [b for b in facts["leaf_branches"] if b["loads"] == ["D5"]]
    assert [(b["current_a"], b["kcl_from"]) for b in stubs] == [
        (0.4, [{"ref": "D5", "net": "SW", "current_a": 0.4}])] * 2
    vs, _ = check_current.check_net(kcl_bgs[False], STUB_ENTRY, KCL_CONS)
    short = [v for v in vs if v["pos"] == [11.8, 8.0]]
    assert short[0]["kcl_from"] == [
        {"ref": "D5", "net": "SW", "current_a": 0.8}]


def test_kcl_bound_duplicate_and_malformed_entries(kcl_bgs):
    """m3: SW declared twice: the larger current bounds D5, whatever the
    order. m2: a current that is not a number bounds nothing (unjudged)
    instead of raising."""
    for power in ([{"net": "SW", "current_a": 1.2},
                   {"net": "SW", "current_a": 0.3}],
                  [{"net": "SW", "current_a": 0.3},
                   {"net": "SW", "current_a": 1.2}]):
        vs, _ = check_current.check_net(kcl_bgs[True], STUB_ENTRY,
                                        {"power": power})
        assert [(v["current_a"], v["required"]) for v in vs
                if v["pos"] == [11.8, 8.0]] == [(1.2, 3)]
    for bad in ("lots", {"current_a": "x"}):
        e = {"net": "SW", "current_a": 0.4}
        if isinstance(bad, str):
            e["current_a"] = bad
        else:
            e["overrides"] = [bad]
        vs, facts = check_current.check_net(kcl_bgs[True], STUB_ENTRY,
                                            {"power": [e]})
        assert {tuple(u["pos"]) for u in facts["unjudged"]
                if u["refs"] == ["D5"]} == {(11.8, 8.0), (14.2, 8.0)}


def test_kcl_bound_zero_negative_or_non_finite_bounds_nothing(kcl_bgs):
    """N2: an SW current_a of 0 or less is a placeholder (check_irdrop's
    reading), not 0 A, and NaN or inf is no figure: none bounds D5, so its
    stubs stay unjudged instead of passing at 0 A or raising."""
    for bad in (0, -1, "0", float("nan"), float("inf")):
        vs, facts = check_current.check_net(
            kcl_bgs[True], STUB_ENTRY,
            {"power": [{"net": "SW", "current_a": bad}]})
        assert {tuple(u["pos"]) for u in facts["unjudged"]
                if u["refs"] == ["D5"]} == {(11.8, 8.0), (14.2, 8.0)}
        assert not [b for b in facts.get("leaf_branches") or []
                    if b["loads"] == ["D5"]]


def test_same_refs_clusters_far_apart_stay_unpooled(tmp_path_factory):
    """m4/m6: two 1-via stubs reach D5's one pad, but 6 mm apart they do
    not tap one local stub (stub_refs' single-place guard), so their vias
    are not pooled: each is judged alone and one via is short for 0.8 A."""
    bg = _board(tmp_path_factory, "kclfar", _kcl_body(True, (5.8, 11.8)))
    vs, facts = check_current.check_net(bg, STUB_ENTRY, KCL_CONS)
    assert not [b for b in facts.get("leaf_branches") or []
                if b.get("pooled_vias")]
    assert sorted(v["pos"][0] for v in vs
                  if v["kind"] == "insufficient_transition_vias"
                  and v["pos"][1] == 8.0 and v["required"] == 2) == [5.8, 11.8]


# M-b: C2 (470 uF) and R7 (10k 0603, at most a few mA) share U2's old stub
# off the plane: one via at (12, 5).
_BULK_AND_R = STUB_BODY.replace(
    '(property "Reference" "U2" (at 0 0 0))',
    '(property "Reference" "C2" (at 0 0 0))\n'
    '    (property "Value" "{cap}" (at 0 0 0))') + """  (footprint "t:R0603" (at 14 5.4)
    (layer "F.Cu")
    (property "Reference" "R7" (at 0 0 0))
    (property "Value" "10k" (at 0 0 0))
    (pad "1" smd rect (at 0 -0.4) (size 0.6 0.5) (layers "F.Cu") (net "+3V3"))
    (pad "2" smd rect (at 0 0.4) (size 0.6 0.5) (layers "F.Cu") (net "FB")))
"""


def test_bulk_cap_beside_bounded_part_inside_override_stays_error(
        tmp_path_factory):
    """N1: a 470 uF cap sharing its stub with R7 inside a 4 A override is
    not dropped from the loads (passing at R7's few mA): with no ripple
    figure for it the override error stays. A 100 nF decoupler there is
    check_decoupling's, so R7's bound judges the tap and it passes."""
    ov = dict(STUB_ENTRY, overrides=_ov([12, 5], 4.0))
    bg = _board(tmp_path_factory, "bulkr7",
                _BULK_AND_R.replace("{cap}", "470uF"))
    vs, facts = check_current.check_net(bg, ov)
    assert _tap(vs, [12.0, 5.0]) == [("error", 8)]
    assert not [b for b in facts.get("leaf_branches") or []
                if b["pos"] == [12.0, 5.0]]
    bg = _board(tmp_path_factory, "decr7",
                _BULK_AND_R.replace("{cap}", "100nF"))
    vs, facts = check_current.check_net(bg, ov)
    assert _tap(vs, [12.0, 5.0]) == []
    assert [b["loads"] for b in facts["leaf_branches"]
            if b["pos"] == [12.0, 5.0]] == [["R7"]]


def test_plane_missing_is_error(tmp_path_factory):
    body = ('  (segment (start 1 5) (end 5 5) (width 1) (layer "F.Cu") '
            '(net "+3V3"))\n')
    bg = _board(tmp_path_factory, "noplane", body)
    vs, facts = check_current.check_net(
        bg, {"net": "+3V3", "current_a": 0.5, "plane_fed": True})
    assert [v["kind"] for v in vs] == ["plane_missing"]
    v = vs[0]
    assert v["severity"] == "error" and v["net"] == "+3V3"
    assert v["pos"] is not None and len(v["pos"]) == 2  # net-copper point
    assert facts["plane_fed"] is True
    assert facts["advisory_violations"] == 0


# ---- fixture C: overrides reach via clusters (LEARNINGS 2026-07-28) --------

def test_override_reaches_via_cluster(tmp_path_factory):
    """A 0.4 A branch tap on a 5 A net no longer needs 10 vias."""
    body = (
        '  (via (at 4 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") '
        '(net "VBUS"))\n'
        '  (via (at 16 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") '
        '(net "VBUS"))\n')
    bg = _board(tmp_path_factory, "viaover", body)
    entry = {"net": "VBUS", "current_a": 5.0, "via_amps": 0.5,
             "overrides": [{"near": [4, 5], "radius_mm": 1.0,
                            "current_a": 0.4}]}
    vs, _ = check_current.check_net(bg, entry)
    weak = _kinds(vs, "insufficient_transition_vias")
    assert len(weak) == 1          # tap cluster passes at 0.4 A (need 1 via)
    assert weak[0]["pos"] == [16.0, 5.0]
    assert weak[0]["severity"] == "error" and weak[0]["required"] == 10
    # control: without the override both clusters demand 10 vias (old rule)
    vs2, _ = check_current.check_net(
        bg, {"net": "VBUS", "current_a": 5.0, "via_amps": 0.5})
    assert len(_kinds(vs2, "insufficient_transition_vias")) == 2


# dumbbell pour (copied from tests/test_checks.py): two 5x5 lobes joined by
# a 0.2 mm strip; the neck fails a 0.5 A budget (req 0.25 mm)
DUMBBELL = """  (zone (net "PWR") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 15 0) (xy 15 5) (xy 0 5)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 5 0) (xy 5 2.4) (xy 10 2.4) (xy 10 0) (xy 15 0)
           (xy 15 5) (xy 10 5) (xy 10 2.6) (xy 5 2.6) (xy 5 5) (xy 0 5))))
  (via (at 2 2) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))
  (via (at 13 2) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))
"""


def test_override_drops_pour_neck(tmp_path_factory):
    """A failing neck whose reported pos sits in an override region is
    re-tested at the override requirement and dropped when it passes."""
    bg = _board(tmp_path_factory, "neckover", DUMBBELL)
    base = {"net": "PWR", "current_a": 0.5}
    vs, _ = check_current.check_net(bg, dict(base))
    assert len(_kinds(vs, "pour_neckdown")) == 1     # control
    # region covers the whole pour (neck pos is a split-component sample)
    entry = dict(base, overrides=[{"near": [7.5, 2.5], "radius_mm": 10.0,
                                   "current_a": 0.05}])
    vs2, _ = check_current.check_net(bg, entry)
    assert _kinds(vs2, "pour_neckdown") == []


# ---- fixture D: bridge labeling (LEARNINGS 2026-07-29) ---------------------

_PADS_PWR = """  (footprint "t:U" (at 2 5)
    (layer "F.Cu")
    (property "Reference" "U1" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "PWR")))
  (footprint "t:U" (at 14 5)
    (layer "F.Cu")
    (property "Reference" "U2" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "PWR")))
"""

_DIRECT = '  (segment (start 2 5) (end 14 5) (width 0.2) (layer "F.Cu") (net "PWR"))\n'
_DETOUR = (
    '  (segment (start 2 5) (end 2 8) (width 0.2) (layer "F.Cu") (net "PWR"))\n'
    '  (segment (start 2 8) (end 14 8) (width 0.2) (layer "F.Cu") (net "PWR"))\n'
    '  (segment (start 14 8) (end 14 5) (width 0.2) (layer "F.Cu") (net "PWR"))\n')


def test_parallel_paths_labeled_not_bridge(tmp_path_factory):
    bg = _board(tmp_path_factory, "loop", _PADS_PWR + _DIRECT + _DETOUR)
    vs, facts = check_current.check_net(bg, {"net": "PWR", "current_a": 2.0})
    thin = _kinds(vs, "undersized_track")
    assert len(thin) == 4
    assert all(v["bridge"] is False for v in thin)
    assert all(v["severity"] == "error" for v in thin)  # label, not a waiver
    assert facts["bridge_labeled"] is True


def test_sole_path_labeled_bridge(tmp_path_factory):
    bg = _board(tmp_path_factory, "solepath", _PADS_PWR + _DIRECT)
    vs, facts = check_current.check_net(bg, {"net": "PWR", "current_a": 2.0})
    thin = _kinds(vs, "undersized_track")
    assert len(thin) == 1
    assert thin[0]["bridge"] is True
    assert facts["bridge_labeled"] is True


def test_zone_parallel_path_not_bridge(tmp_path_factory):
    """A segment paralleled by the net's own pour (via through-vias at both
    ends) is not a bridge when the graph includes zone fills, and since both
    ends sit on the pour it is dropped as a pour tap, not reported."""
    body = _DIRECT + (
        '  (via (at 2 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") '
        '(net "PWR"))\n'
        '  (via (at 14 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") '
        '(net "PWR"))\n'
        """  (zone (net "PWR") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10))))
""")
    bg = _board(tmp_path_factory, "zonepar", body)
    vs, facts = check_current.check_net(bg, {"net": "PWR", "current_a": 2.0})
    assert _kinds(vs, "undersized_track") == []
    assert facts["pour_taps"] == [[8.0, 5.0]]
    assert facts["bridge_labeled"] is True


# the same tap drawn with one bend (#1298), and the pour and vias it joins
_BENT = (
    '  (segment (start 2 5) (end 8 8) (width 0.2) (layer "F.Cu") (net "PWR"))\n'
    '  (segment (start 8 8) (end 14 5) (width 0.2) (layer "F.Cu") (net "PWR"))\n')
_VIA_2 = ('  (via (at 2 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") '
          '(net "PWR"))\n')
_VIA_14 = _VIA_2.replace("(at 2 5)", "(at 14 5)")
_PWR_POUR = """  (zone (net "PWR") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10))))
"""


def test_bent_zone_tap_dropped(tmp_path_factory):
    """A tap that bends once between two vias on the pour is in parallel
    with the pour just as the straight one is: both its segments are
    dropped, though each has one end at the bend, off the pour (#1298)."""
    bg = _board(tmp_path_factory, "bentpar",
                _BENT + _VIA_2 + _VIA_14 + _PWR_POUR)
    vs, facts = check_current.check_net(bg, {"net": "PWR", "current_a": 2.0})
    assert _kinds(vs, "undersized_track") == []
    assert sorted(facts["pour_taps"]) == [[5.0, 6.5], [11.0, 6.5]]


@pytest.mark.parametrize("start", ["8 8", "8 8.22"])
def test_bent_tap_with_branch_at_bend_kept(tmp_path_factory, start):
    """A third track at the bend, out to a pad off the pour, draws its
    current through the bent tap: the bend is not bare, so both segments
    keep their errors. So does one whose end stops 0.02 mm short of the
    bend's copper, as netconn joins copper within its TOL (0.05 mm)."""
    branch = (
        f'  (segment (start {start}) (end 8 9.2) (width 0.2) (layer "F.Cu") '
        '(net "PWR"))\n'
        """  (footprint "t:U" (at 8 9.2)
    (layer "F.Cu")
    (property "Reference" "U3" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 0.6 0.6) (layers "F.Cu") (net "PWR")))
""")
    bg = _board(tmp_path_factory, "bentbranch",
                _BENT + branch + _VIA_2 + _VIA_14 + _PWR_POUR)
    vs, facts = check_current.check_net(bg, {"net": "PWR", "current_a": 2.0})
    legs = [v for v in _kinds(vs, "undersized_track")
            if v["pos"] in ([5.0, 6.5], [11.0, 6.5])]
    assert len(legs) == 2
    assert all(v["bridge"] is False and v["severity"] == "error"
               for v in legs)
    assert [5.0, 6.5] not in facts.get("pour_taps", [])
    assert [11.0, 6.5] not in facts.get("pour_taps", [])


def test_bent_tap_one_end_off_pour_still_fails(tmp_path_factory):
    """A bent tap from a via on the pour to a pad off it (paralleled by a
    straight track, so neither is a bridge) is not shunted by the pour:
    the walk stops at the pad and every segment keeps its error."""
    bg = _board(tmp_path_factory, "bentoff",
                _PADS_PWR + _DIRECT + _BENT + _VIA_2 + _PWR_POUR)
    vs, facts = check_current.check_net(bg, {"net": "PWR", "current_a": 2.0})
    thin = _kinds(vs, "undersized_track")
    assert sorted(v["pos"] for v in thin) == [[5.0, 6.5], [8.0, 5.0],
                                              [11.0, 6.5]]
    assert all(v["bridge"] is False and v["severity"] == "error"
               for v in thin)
    assert "pour_taps" not in facts


def test_bent_tap_branch_on_wide_cap_kept(tmp_path_factory):
    """A branch that meets the bend only on the wider leg's end cap is a
    third track there all the same: the walk from the thin leg looks as
    far as the wider cap reaches, so both legs keep their errors."""
    body = (
        '  (segment (start 2 5) (end 8 8) (width 0.2) (layer "F.Cu") '
        '(net "PWR"))\n'
        '  (segment (start 8 8) (end 14 5) (width 0.6) (layer "F.Cu") '
        '(net "PWR"))\n'
        '  (segment (start 8 8.3) (end 8 9.6) (width 0.2) (layer "F.Cu") '
        '(net "PWR"))\n'
        """  (footprint "t:U" (at 8 9.6)
    (layer "F.Cu")
    (property "Reference" "U3" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 0.6 0.6) (layers "F.Cu") (net "PWR")))
""")
    bg = _board(tmp_path_factory, "bentwidecap",
                body + _VIA_2 + _VIA_14 + _PWR_POUR)
    vs, facts = check_current.check_net(bg, {"net": "PWR", "current_a": 2.0})
    legs = [v for v in _kinds(vs, "undersized_track")
            if v["pos"] in ([5.0, 6.5], [11.0, 6.5])]
    assert len(legs) == 2
    assert all(v["bridge"] is False and v["severity"] == "error"
               for v in legs)
    assert [5.0, 6.5] not in facts.get("pour_taps", [])
    assert [11.0, 6.5] not in facts.get("pour_taps", [])


def test_two_bend_tap_dropped(tmp_path_factory):
    """The walk goes on through every bare bend: a tap drawn with two
    bends between two vias on the pour drops all three segments, the
    middle one too, though neither of its ends is on the pour."""
    body = "".join(
        f'  (segment (start {a}) (end {b}) (width 0.2) (layer "F.Cu") '
        '(net "PWR"))\n'
        for a, b in (("2 5", "5 8"), ("5 8", "11 8"), ("11 8", "14 5")))
    bg = _board(tmp_path_factory, "bent3",
                body + _VIA_2 + _VIA_14 + _PWR_POUR)
    vs, facts = check_current.check_net(bg, {"net": "PWR", "current_a": 2.0})
    assert _kinds(vs, "undersized_track") == []
    assert sorted(facts["pour_taps"]) == [[3.5, 6.5], [8.0, 8.0],
                                          [12.5, 6.5]]


def test_via_at_bend_off_pour_ends_walk(tmp_path_factory):
    """A via at the bend can take the tap's current to another layer, so
    the walk stops there. With the pour cut back clear of the bend, that
    via is not on it, and both segments keep their errors; the same tap
    with no via at the bend is dropped."""
    cut = _PWR_POUR.replace("(xy 20 10) (xy 0 10)", "(xy 20 7) (xy 0 7)")
    bg = _board(tmp_path_factory, "bentcut", _BENT + _VIA_2 + _VIA_14 + cut)
    vs, facts = check_current.check_net(bg, {"net": "PWR", "current_a": 2.0})
    assert _kinds(vs, "undersized_track") == []
    assert sorted(facts["pour_taps"]) == [[5.0, 6.5], [11.0, 6.5]]
    via_8 = _VIA_2.replace("(at 2 5)", "(at 8 8)")
    bg = _board(tmp_path_factory, "bentvia",
                _BENT + _VIA_2 + _VIA_14 + via_8 + cut)
    vs, facts = check_current.check_net(bg, {"net": "PWR", "current_a": 2.0})
    thin = _kinds(vs, "undersized_track")
    assert sorted(v["pos"] for v in thin) == [[5.0, 6.5], [11.0, 6.5]]
    assert all(v["bridge"] is False and v["severity"] == "error"
               for v in thin)
    assert "pour_taps" not in facts


def test_ring_of_bare_bends_ends_walk(tmp_path_factory):
    """A ring of tracks whose every corner is a bare bend brings the walk
    back to the track it started from. It stops there, off the pour, and
    the ring keeps its errors."""
    ring = "".join(
        f'  (segment (start {a}) (end {b}) (width 0.2) (layer "F.Cu") '
        '(net "PWR"))\n'
        for a, b in (("16 2", "18 2"), ("18 2", "18 4"), ("18 4", "16 4"),
                     ("16 4", "16 2")))
    bg = _board(tmp_path_factory, "bentring",
                _BENT + _VIA_2 + _VIA_14 + _PWR_POUR + ring)
    vs, facts = check_current.check_net(bg, {"net": "PWR", "current_a": 2.0})
    thin = _kinds(vs, "undersized_track")
    assert sorted(v["pos"] for v in thin) == [[16.0, 3.0], [17.0, 2.0],
                                              [17.0, 4.0], [18.0, 3.0]]
    assert sorted(facts["pour_taps"]) == [[5.0, 6.5], [11.0, 6.5]]


# ---- pour taps (PCB-0018-A PHASE/LS_SRC class) -----------------------------
# A 10 A pour on F.Cu holds the FET pad Q1.1; a 0.25 mm signal tap leaves it.

_TAP_POUR = """  (zone (net "PH") (layer "F.Cu")
    (polygon (pts (xy 0 0) (xy 10 0) (xy 10 10) (xy 0 10)))
    (filled_polygon (layer "F.Cu")
      (pts (xy 0 0) (xy 10 0) (xy 10 10) (xy 0 10))))
  (footprint "t:Q" (at 5 5)
    (layer "F.Cu")
    (property "Reference" "Q1" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 2 2) (layers "F.Cu") (net "PH")))
  (footprint "t:R" (at 15 5)
    (layer "F.Cu")
    (property "Reference" "R1" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 0.8 0.8) (layers "F.Cu") (net "PH")))
"""

ENTRY_PH = {"net": "PH", "current_a": 10.0}


def test_tap_inside_own_pour_dropped(tmp_path_factory):
    """A thin track whose both ends sit in the pour that carries the current
    (pad to pad across it) is shunted by it: no finding."""
    body = _TAP_POUR + (
        '  (segment (start 5 5) (end 5 8) (width 0.25) (layer "F.Cu") '
        '(net "PH"))\n')
    bg = _board(tmp_path_factory, "pourtap", body)
    vs, facts = check_current.check_net(bg, ENTRY_PH)
    assert _kinds(vs, "undersized_track") == []
    assert len(facts["pour_taps"]) == 1


def test_stub_inside_pad_dropped(tmp_path_factory):
    """A non-bridge stub drawn wholly over its pad adds no section."""
    body = _TAP_POUR + (
        '  (segment (start 15 5) (end 18 5) (width 0.25) (layer "F.Cu") '
        '(net "PH"))\n'
        '  (segment (start 15 5) (end 18 5) (width 0.25) (layer "B.Cu") '
        '(net "PH"))\n'
        '  (via (at 18 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") '
        '(net "PH"))\n'
        '  (segment (start 15 5) (end 15.2 5) (width 0.25) (layer "F.Cu") '
        '(net "PH"))\n')
    bg = _board(tmp_path_factory, "padstub", body)
    vs, facts = check_current.check_net(bg, ENTRY_PH)
    thin = _kinds(vs, "undersized_track")
    # the two 3 mm legs stay: they leave the pad copper and no pour shunts them
    assert sorted(v["layer"] for v in thin) == ["B.Cu", "F.Cu"]
    assert all(v["pos"] == [16.5, 5.0] for v in thin)
    assert facts["pour_taps"] == [[15.1, 5.0]]


def test_bridge_wholly_inside_own_pour_dropped(tmp_path_factory):
    """A track that is a graph bridge (the graph has no zone copper) but lies
    wholly in its own net's fill carries nothing of its own: dropped (#844).
    Cut the pour away from half of it and the half outside is judged again."""
    seg = ('  (segment (start 5 5) (end 5 8) (width 0.25) (layer "F.Cu") '
           '(net "PH"))\n'
           '  (via (at 5 8) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") '
           '(net "PH"))\n'
           '  (segment (start 5 8) (end 12 8) (width 0.25) (layer "B.Cu") '
           '(net "PH"))\n')
    bg = _board(tmp_path_factory, "bridgeinpour", _TAP_POUR + seg)
    vs, facts = check_current.check_net(bg, ENTRY_PH)
    assert [v for v in _kinds(vs, "undersized_track")
            if v["layer"] == "F.Cu"] == []
    cut = _TAP_POUR.replace("(xy 10 10) (xy 0 10)", "(xy 10 6) (xy 0 6)")
    bg = _board(tmp_path_factory, "bridgecut", cut + seg)
    vs, _f = check_current.check_net(bg, ENTRY_PH)
    assert [v for v in _kinds(vs, "undersized_track") if v["layer"] == "F.Cu"]


def test_sole_path_tap_out_of_pour_still_fails(tmp_path_factory):
    """The same tap leaving the pour to reach R1 is the only path there: a
    genuine bridge keeps its error, whatever it feeds."""
    body = _TAP_POUR + (
        '  (segment (start 5 5) (end 15 5) (width 0.25) (layer "F.Cu") '
        '(net "PH"))\n')
    bg = _board(tmp_path_factory, "bridgetap", body)
    vs, facts = check_current.check_net(bg, ENTRY_PH)
    [v] = _kinds(vs, "undersized_track")
    assert v["bridge"] is True and v["severity"] == "error"
    assert "pour_taps" not in facts


def test_no_undersized_no_bridge_fact(tmp_path_factory):
    """bridge_labeled only appears when labeling actually ran."""
    body = _PADS_PWR + \
        '  (segment (start 2 5) (end 14 5) (width 1.2) (layer "F.Cu") (net "PWR"))\n'
    bg = _board(tmp_path_factory, "wideok", body)
    vs, facts = check_current.check_net(bg, {"net": "PWR", "current_a": 2.0})
    assert _kinds(vs, "undersized_track") == []
    assert "bridge_labeled" not in facts


# ---- T6 (P8B-3): derived return-net coverage -------------------------------
# The pd-trigger 5A GND choke class: no board declares its return net, so
# return-path ampacity was unchecked. A >=3A rail synthesizes ONE plane-fed
# entry for the return net; ALL derived findings are advisory warnings.

_GND_RETURN_BODY = """  (segment (start 1 1) (end 19 1) (width 2.0) (layer "F.Cu") (net "VBUS"))
  (zone (net "GND") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 15 0) (xy 15 5) (xy 0 5)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 5 0) (xy 5 2.4) (xy 10 2.4) (xy 10 0) (xy 15 0)
           (xy 15 5) (xy 10 5) (xy 10 2.6) (xy 5 2.6) (xy 5 5) (xy 0 5))))
  (via (at 2 2) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND"))
  (via (at 13 2) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND"))
  (segment (start 2 2) (end 2.8 2) (width 0.3) (layer "F.Cu") (net "GND"))
"""


def _run_cli(bg, power):
    cons = bg.path.parent / "cons.json"
    cons.write_text(json.dumps({"power": power}), encoding="utf-8")
    return check_current.run(["--pcb", str(bg.path),
                              "--constraints", str(cons)])[0]


def test_derived_return_fires_at_5a(tmp_path_factory):
    bg = _board(tmp_path_factory, "gndret", _GND_RETURN_BODY)
    payload = _run_cli(bg, [{"net": "VBUS", "current_a": 5.0}])
    derived = [e for e in payload["checked"] if e.get("derived")]
    assert len(derived) == 1 and derived[0]["net"] == "GND"
    gnd_vs = [v for v in payload["violations"] if v["net"] == "GND"]
    assert gnd_vs, "derived GND coverage produced no findings"
    # the choke class is visible: pour neck between the via attachments
    necks = [v for v in gnd_vs if v["kind"] == "pour_neckdown"]
    assert len(necks) == 1
    # ...and EVERY derived finding is an advisory warning, never an error
    assert all(v["severity"] == "warning" for v in gnd_vs)
    assert all(v["derived"] is True for v in gnd_vs)
    assert necks[0]["advisory"] is True
    assert "derived return-net coverage" in necks[0]["msg"]


def test_derived_return_below_threshold_skipped(tmp_path_factory):
    bg = _board(tmp_path_factory, "gndlow", _GND_RETURN_BODY)
    payload = _run_cli(bg, [{"net": "VBUS", "current_a": 2.0}])
    assert not any(e.get("derived") for e in payload["checked"])
    assert not any(v["net"] == "GND" for v in payload["violations"])


def test_derived_return_skipped_when_declared(tmp_path_factory):
    """An explicitly declared return net is the owner's judgment - no
    synthesis on top of it."""
    bg = _board(tmp_path_factory, "gnddecl", _GND_RETURN_BODY)
    payload = _run_cli(bg, [{"net": "VBUS", "current_a": 5.0},
                            {"net": "GND", "current_a": 5.0,
                             "plane_fed": True}])
    assert not any(e.get("derived") for e in payload["checked"])
    # the declared entry still runs (pour neck at ERROR: declared plane_fed)
    necks = [v for v in payload["violations"] if v["kind"] == "pour_neckdown"]
    assert necks and all(v["severity"] == "error" for v in necks)


def test_derived_return_needs_a_zone(tmp_path_factory):
    """Routed-only return (no zone fill) is not judgeable at plane-fed
    semantics - no synthesis, no noise."""
    body = ('  (segment (start 1 1) (end 19 1) (width 2.0) (layer "F.Cu") '
            '(net "VBUS"))\n'
            '  (segment (start 1 5) (end 19 5) (width 0.3) (layer "F.Cu") '
            '(net "GND"))\n')
    bg = _board(tmp_path_factory, "gndtrk", body)
    payload = _run_cli(bg, [{"net": "VBUS", "current_a": 5.0}])
    assert not any(e.get("derived") for e in payload["checked"])
    assert not any(v["net"] == "GND" for v in payload["violations"])


def test_derived_return_net_field_overrides_default(tmp_path_factory):
    body = _GND_RETURN_BODY.replace('"GND"', '"AGND"')
    bg = _board(tmp_path_factory, "agnd", body)
    payload = _run_cli(bg, [{"net": "VBUS", "current_a": 5.0,
                             "return_net": "AGND"}])
    derived = [e for e in payload["checked"] if e.get("derived")]
    assert len(derived) == 1 and derived[0]["net"] == "AGND"


# ---- T6 (P8A-4): plane_fed_candidate hint (facts only) ---------------------

def test_plane_fed_candidate_hint(plane_fed_bg):
    """The plane-fed shape without the key gets the facts hint; severities
    are untouched (still the old errors - the hint is machine-visible only)."""
    vs, facts = check_current.check_net(plane_fed_bg, dict(ENTRY_A))
    assert facts["plane_fed_candidate"] is True
    assert any(v["severity"] == "error" for v in vs)  # unchanged behavior


def test_plane_fed_candidate_named_on_via_errors(plane_fed_bg):
    """#1574: the hint is on each via error, with the one-line fix, so an
    agent reading only the gate's failure list can see it."""
    vs, _ = check_current.check_net(plane_fed_bg, dict(ENTRY_A))
    weak = _kinds(vs, "insufficient_transition_vias")
    assert weak and all(v["severity"] == "error" for v in weak)
    for v in weak:
        assert v["plane_fed_candidate"] is True
        assert "looks plane-fed" in v["msg"]
        assert '"plane_fed": true' in v["msg"]
        assert v["items"][0]["msg"] == v["msg"]
    vs, _ = check_current.check_net(
        plane_fed_bg, dict(ENTRY_A, plane_fed=True))
    assert not any("looks plane-fed" in v["msg"] for v in vs)


def test_no_hint_when_plane_fed_declared(plane_fed_bg):
    _, facts = check_current.check_net(
        plane_fed_bg, dict(ENTRY_A, plane_fed=True))
    assert "plane_fed_candidate" not in facts


def test_no_hint_without_zone(tmp_path_factory):
    body = _PADS_PWR + _DIRECT + (
        '  (via (at 2 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") '
        '(net "PWR"))\n')
    bg = _board(tmp_path_factory, "nohint", body)
    _, facts = check_current.check_net(bg, {"net": "PWR", "current_a": 2.0})
    assert "plane_fed_candidate" not in facts


# ---- exit codes / run() CLI contract ---------------------------------------

def test_cli_exit_codes(tmp_path_factory, plane_fed_bg):
    script = SCRIPTS / "check_current.py"
    # violations (advisory-only still exits 1: status is "violations")
    cons = plane_fed_bg.path.parent / "pf.json"
    cons.write_text(json.dumps(
        {"power": [dict(ENTRY_A, plane_fed=True)]}), encoding="utf-8")
    proc = subprocess.run(
        [PYTHON, str(script), "--pcb", str(plane_fed_bg.path),
         "--constraints", str(cons)], capture_output=True, text=True)
    assert proc.returncode == 1
    payload = json.loads(proc.stdout)
    assert payload["status"] == "violations"
    assert payload["counts"]["by_severity"] == {"warning": 6}
    assert payload["checked"][0]["plane_fed"] is True
    # a file whose only net is not on the board belongs to another revision:
    # constraints_mismatch, listed as not judged, not a crash
    cons2 = plane_fed_bg.path.parent / "ghost.json"
    cons2.write_text(json.dumps(
        {"power": [{"net": "/GHOST", "current_a": 1.0}]}), encoding="utf-8")
    proc2 = subprocess.run(
        [PYTHON, str(script), "--pcb", str(plane_fed_bg.path),
         "--constraints", str(cons2)], capture_output=True, text=True)
    out2 = json.loads(proc2.stdout)
    assert proc2.returncode == 0 and out2["status"] == "pass"
    assert out2["constraints_missing_nets"] == ["/GHOST"]
    assert "constraints_mismatch" in out2
    assert any(n.startswith("constraints_mismatch") for n in out2["not_judged"])


# ---- pad-exit necks (PCB-0019-A SW_L1/SW_L2 class) -------------------------
# A 0.5 mm-pitch pin row: 0.85 x 0.24 mm pads at y 4.5 / 5.0 / 5.5, the middle
# one on SW. At 1.0 A the requirement is 0.5 mm, which cannot fit between the
# neighbours; the track leaves the pad narrower and widens after a via.

def _pin_row(mid_size="0.85 0.24"):
    return f"""  (footprint "t:QFN" (at 5 5)
    (layer "F.Cu")
    (property "Reference" "U3" (at 0 0 0))
    (pad "1" smd rect (at 0 -0.5) (size 0.85 0.24) (layers "F.Cu") (net "A"))
    (pad "2" smd rect (at 0 0) (size {mid_size}) (layers "F.Cu") (net "SW"))
    (pad "3" smd rect (at 0 0.5) (size 0.85 0.24) (layers "F.Cu") (net "B")))
"""


def _exit(neck_end_x: float, neck_w: float = 0.3) -> str:
    """Neck from the pad centre to x=neck_end_x, a via there, then a full
    0.5 mm track on B.Cu to x=1."""
    return (
        f'  (segment (start 5 5) (end {neck_end_x} 5) (width {neck_w}) '
        '(layer "F.Cu") (net "SW"))\n'
        f'  (via (at {neck_end_x} 5) (size 0.6) (drill 0.3) '
        '(layers "F.Cu" "B.Cu") (net "SW"))\n'
        f'  (segment (start {neck_end_x} 5) (end 1 5) (width 0.5) '
        '(layer "B.Cu") (net "SW"))\n')


ENTRY_SW = {"net": "SW", "current_a": 1.0}


def test_pad_exit_neck_accepted(tmp_path_factory):
    """0.30 mm off a 0.24 mm pad, ~0.3 mm clear of the pad before the via:
    the neck the pin pitch forces is not a finding (PCB-0019-A SW_L1)."""
    bg = _board(tmp_path_factory, "padexit", _pin_row() + _exit(4.0))
    vs, facts = check_current.check_net(bg, ENTRY_SW)
    assert _kinds(vs, "undersized_track") == []
    [info] = facts["pad_exit_necks"]
    assert info["pad"] == "U3.2" and info["pad_width_mm"] == 0.24
    assert info["length_mm"] <= check_current.PAD_EXIT_MAX_MM


def test_long_pad_exit_neck_still_fails(tmp_path_factory):
    """The same neck run 2.5 mm past the pad is a routed trace, not an
    escape: it must meet the full width."""
    bg = _board(tmp_path_factory, "padexitlong", _pin_row() + _exit(2.0))
    vs, facts = check_current.check_net(bg, ENTRY_SW)
    assert len(_kinds(vs, "undersized_track")) == 1
    assert "pad_exit_necks" not in facts


def test_neck_narrower_than_pad_still_fails(tmp_path_factory):
    """0.20 mm off a 0.24 mm pad adds a tighter section than the pad."""
    bg = _board(tmp_path_factory, "padexitthin",
                _pin_row() + _exit(4.0, neck_w=0.2))
    vs, _ = check_current.check_net(bg, ENTRY_SW)
    assert len(_kinds(vs, "undersized_track")) == 1


def test_neck_off_wide_pad_still_fails(tmp_path_factory):
    """A pad as wide as the requirement forces nothing: a short 0.3 mm stub
    off a 1 x 1 mm pad is still undersized."""
    bg = _board(tmp_path_factory, "padexitwide",
                _pin_row(mid_size="1 1") + _exit(4.0))
    vs, _ = check_current.check_net(bg, ENTRY_SW)
    assert len(_kinds(vs, "undersized_track")) == 1


# ---- via-stitched pours (PCB-0017-B GND class) -----------------------------
# F.Cu GND split into two islands with a via each; whether that is a neck
# depends on the B.Cu GND fill the vias land in. 2 A needs 1.1 mm.

_SPLIT_FCU = """  (zone (net "GND") (layer "F.Cu")
    (polygon (pts (xy 0 0) (xy 15 0) (xy 15 5) (xy 0 5)))
    (filled_polygon (layer "F.Cu")
      (pts (xy 0 0) (xy 6 0) (xy 6 5) (xy 0 5)))
    (filled_polygon (layer "F.Cu")
      (pts (xy 9 0) (xy 15 0) (xy 15 5) (xy 9 5))))
  (via (at 3 2.5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND"))
  (via (at 12 2.5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND"))
"""

_BCU_SOLID = """  (zone (net "GND") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 15 0) (xy 15 5) (xy 0 5)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 15 0) (xy 15 5) (xy 0 5))))
"""

# B.Cu dumbbell: the stitched path itself chokes through a 0.2 mm strip
_BCU_NECKED = """  (zone (net "GND") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 15 0) (xy 15 5) (xy 0 5)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 5 0) (xy 5 2.4) (xy 10 2.4) (xy 10 0) (xy 15 0)
           (xy 15 5) (xy 10 5) (xy 10 2.6) (xy 5 2.6) (xy 5 5) (xy 0 5))))
"""

ENTRY_GND = {"net": "GND", "current_a": 2.0}


def test_split_fcu_stitched_to_solid_bcu_passes(tmp_path_factory):
    """Each F.Cu island reaches the one B.Cu pour through its via: no neck
    (used to report ~0.00 mm on the F.Cu fill)."""
    bg = _board(tmp_path_factory, "stitched", _SPLIT_FCU + _BCU_SOLID)
    vs, _ = check_current.check_net(bg, ENTRY_GND)
    assert _kinds(vs, "pour_neckdown") == []


def test_split_fcu_without_other_layer_fails(tmp_path_factory):
    """No other fill to stitch through: the split is a real break."""
    bg = _board(tmp_path_factory, "splitonly", _SPLIT_FCU)
    vs, _ = check_current.check_net(bg, ENTRY_GND)
    [neck] = _kinds(vs, "pour_neckdown")
    assert neck["layer"] == "F.Cu"


def test_split_fcu_stitched_to_necked_bcu_fails(tmp_path_factory):
    """Stitching only helps when the other layer carries the width: a B.Cu
    path that necks to 0.2 mm leaves both fills flagged."""
    bg = _board(tmp_path_factory, "stitchneck", _SPLIT_FCU + _BCU_NECKED)
    vs, _ = check_current.check_net(bg, ENTRY_GND)
    necks = _kinds(vs, "pour_neckdown")
    assert {v["layer"] for v in necks} == {"F.Cu", "B.Cu"}
    assert all(v["severity"] == "error" for v in necks)


# ---- stitch vias are not layer transitions (PCB-0023-A /SW, 2026-10-06) ----
# /SW was one pour on all four layers of a GaN inverter, stitched by ~120
# vias >2 mm apart. Every stitch via was its own 1-via "layer transition"
# needing 24 vias at 12 A: 112 errors, all model artefacts. A via that only
# joins same-net pours is now judged with every other via joining the same
# two pours, and not at all when one pour is a dead end; a via a track or a
# loose pad feeds still counts on its own.

def _board4(tmp_path_factory, name: str, body: str) -> geom.BoardGeom:
    text = f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal)
    (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 20 10) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body})
"""
    p = tmp_path_factory.mktemp(name) / f"{name}.kicad_pcb"
    p.write_text(text, encoding="utf-8")
    return geom.load_board(p)


def _pour(net: str, layer: str, x1: float = 12) -> str:
    return (f'  (zone (net "{net}") (layer "{layer}")\n'
            f'    (polygon (pts (xy 0 0) (xy {x1} 0) (xy {x1} 10) (xy 0 10)))\n'
            f'    (filled_polygon (layer "{layer}")\n'
            f'      (pts (xy 0 0) (xy {x1} 0) (xy {x1} 10) (xy 0 10))))\n')


def _via(x: float, y: float, net: str = "/SW") -> str:
    return (f'  (via (at {x} {y}) (size 0.6) (drill 0.3) '
            f'(layers "F.Cu" "B.Cu") (net "{net}"))\n')


def _smd(ref: str, x: float, y: float, layer: str, net: str = "/SW") -> str:
    return (f'  (footprint "t:Q" (at {x} {y}) (layer "{layer}")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0))\n'
            f'    (pad "1" smd rect (at 0 0) (size 1 1) (layers "{layer}") '
            f'(net "{net}")))\n')


_ALL4 = "".join(_pour("/SW", l) for l in ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu"))
# eight 1-via stitch clusters, rows 6 mm apart, 2.5 mm pitch
_ROW = [(x, y) for y in (2, 8) for x in (1, 3.5, 6, 8.5)]
_STITCH8 = "".join(_via(x, y) for x, y in _ROW)
_STITCH4 = "".join(_via(x, y) for x, y in _ROW[:4])
# a /SW track that really hops F.Cu -> B.Cu through one via, off the pours
_HOP = ('  (segment (start 14 5) (end 16 5) (width 0.5) (layer "F.Cu") '
        '(net "/SW"))\n' + _via(16, 5) +
        '  (segment (start 16 5) (end 19 5) (width 0.5) (layer "B.Cu") '
        '(net "/SW"))\n')
SW_12A = {"net": "/SW", "current_a": 12.0, "via_amps": 0.5}


def test_stitch_vias_on_four_layers_are_not_transitions(tmp_path_factory):
    """Both terminals on the F.Cu pour; In1/In2/B.Cu pours only parallel
    it through the stitch array: zero transition findings at 12 A."""
    bg = _board4(tmp_path_factory, "stitch4",
                 _ALL4 + _STITCH8 + _smd("Q1", 11, 5, "F.Cu")
                 + _smd("L1", 5, 5, "F.Cu"))
    vs, facts = check_current.check_net(bg, dict(SW_12A))
    assert _kinds(vs, "insufficient_transition_vias") == []
    assert facts["stitch_vias"] == 8 and facts["via_clusters"] == 8


def test_track_layer_hop_still_flagged_beside_stitch_array(tmp_path_factory):
    """Same /SW net: the stitch array stays silent, the via a track uses to
    change layers is still a 1-via transition needing 24 vias."""
    bg = _board4(tmp_path_factory, "stitchhop",
                 _ALL4 + _STITCH8 + _smd("Q1", 11, 5, "F.Cu")
                 + _smd("L1", 5, 5, "F.Cu") + _HOP)
    vs, _ = check_current.check_net(bg, dict(SW_12A))
    [hop] = _kinds(vs, "insufficient_transition_vias")
    assert hop["pos"] == [16.0, 5.0] and hop["severity"] == "error"
    assert hop["vias"] == 1 and hop["required"] == 24
    assert "stitch" not in hop


def test_pour_to_pour_hop_counts_the_whole_stitch_array(tmp_path_factory):
    """Terminals on F.Cu and B.Cu: the load current crosses the array, so
    every via joining those two pours is counted together (threshold
    unchanged: 1 via per 0.5 A)."""
    body = (_ALL4 + _STITCH8 + _smd("Q1", 11, 5, "F.Cu")
            + _smd("L1", 5, 5, "B.Cu"))
    bg = _board4(tmp_path_factory, "stitchfb", body)
    vs, _ = check_current.check_net(
        bg, {"net": "/SW", "current_a": 3.0, "via_amps": 0.5})
    assert _kinds(vs, "insufficient_transition_vias") == []   # 8 >= 6
    vs, _ = check_current.check_net(bg, dict(SW_12A))
    [hop] = _kinds(vs, "insufficient_transition_vias")
    assert hop["stitch"] is True and hop["severity"] == "error"
    assert hop["vias"] == 8 and hop["required"] == 24


def test_plated_holes_count_toward_a_pour_to_pour_hop(tmp_path_factory):
    """Four stitch vias at 3 A (need 6) fail; two plated through-holes
    joining the same two pours make up the count."""
    base = (_ALL4 + _STITCH4 + _smd("Q1", 11, 5, "F.Cu")
            + _smd("L1", 5, 5, "B.Cu"))
    entry = {"net": "/SW", "current_a": 3.0, "via_amps": 0.5}
    vs, _ = check_current.check_net(_board4(tmp_path_factory, "pth0", base),
                                    entry)
    [hop] = _kinds(vs, "insufficient_transition_vias")
    assert hop["stitch"] is True and hop["vias"] == 4
    pth = ''.join(
        f'  (footprint "t:J" (at {x} 8) (layer "F.Cu")\n'
        f'    (property "Reference" "J{i}" (at 0 0 0))\n'
        f'    (pad "1" thru_hole circle (at 0 0) (size 1.2 1.2) (drill 0.6)'
        f' (layers "*.Cu") (net "/SW")))\n' for i, x in ((1, 2), (2, 7)))
    vs, _ = check_current.check_net(
        _board4(tmp_path_factory, "pth2", base + pth), entry)
    assert _kinds(vs, "insufficient_transition_vias") == []


def test_via_in_a_loose_pad_is_a_transition(tmp_path_factory):
    """A pad with no pour around it on its own layer feeds its via: that via
    is a layer transition, not a stitch. The same pad sitting in an F.Cu
    pour turns the via into a stitch to dead-end pours."""
    body = (_pour("/SW", "In1.Cu") + _pour("/SW", "B.Cu")
            + _smd("Q1", 5, 5, "F.Cu") + _via(5, 5))
    entry = {"net": "/SW", "current_a": 1.0, "via_amps": 0.5}
    vs, facts = check_current.check_net(
        _board4(tmp_path_factory, "loosepad", body), entry)
    [hop] = _kinds(vs, "insufficient_transition_vias")
    assert hop["pos"] == [5.0, 5.0] and "stitch" not in hop
    assert "stitch_vias" not in facts
    vs, facts = check_current.check_net(
        _board4(tmp_path_factory, "pourpad", body + _pour("/SW", "F.Cu")),
        entry)
    assert _kinds(vs, "insufficient_transition_vias") == []
    assert facts["stitch_vias"] == 1


# F.Cu /SW pour with a thermal relief round Q1's pad (hole 4..6, one spoke
# on +x that stops 0.1 mm short of the via): the pad reaches the pour, the
# via inside it touches no F.Cu fill.
_RELIEF_FCU = """  (zone (net "/SW") (layer "F.Cu")
    (polygon (pts (xy 0 0) (xy 12 0) (xy 12 10) (xy 0 10)))
    (filled_polygon (layer "F.Cu")
      (pts (xy 0 0) (xy 12 0) (xy 12 10) (xy 0 10) (xy 0 5.1) (xy 4 5.1)
           (xy 4 6) (xy 6 6) (xy 6 4) (xy 4 4) (xy 4 4.9) (xy 0 4.9)))
    (filled_polygon (layer "F.Cu")
      (pts (xy 5.4 4.85) (xy 6.05 4.85) (xy 6.05 5.15) (xy 5.4 5.15))))
"""


def test_via_in_a_thermal_relief_pad_is_a_transition(tmp_path_factory):
    """Review of the stitch rule: Q1's pad sits in the F.Cu pour through a
    spoke, but its via touches no F.Cu fill, so all 12 A from Q1 to L1 on
    B.Cu cross that one via. It is a transition, not a stitch, and fails."""
    body = (_RELIEF_FCU + "".join(_pour("/SW", l)
                                  for l in ("In1.Cu", "In2.Cu", "B.Cu"))
            + _smd("Q1", 5, 5, "F.Cu") + _via(5, 5)
            + _smd("L1", 10, 5, "B.Cu"))
    vs, facts = check_current.check_net(
        _board4(tmp_path_factory, "reliefvia", body), dict(SW_12A))
    [hop] = _kinds(vs, "insufficient_transition_vias")
    assert hop["pos"] == [5.0, 5.0] and "stitch" not in hop
    assert hop["severity"] == "error" and hop["required"] == 24
    assert "stitch_vias" not in facts


def test_via_straddling_a_relief_pad_edge_is_a_transition(tmp_path_factory):
    """Review of the relief rule (PCB-0023-A D201): Q1's only via sits on
    its pad's edge, so part of its ring reaches the F.Cu pour past the
    relief gap. The pad itself is ~3% covered by fill (one spoke), not in
    the pour, so its 12 A to L1 on B.Cu still cross that one via. Before,
    the via counted as a stitch and the 24-via array beside it made the
    F.Cu-B.Cu hop pass at 12 A."""
    array = "".join(_via(x, y) for y in (1, 2.5, 7.5, 9)
                    for x in (1, 2.5, 4, 5.5, 7, 8.5))
    body = (_RELIEF_FCU + "".join(_pour("/SW", l)
                                  for l in ("In1.Cu", "In2.Cu", "B.Cu"))
            + _smd("Q1", 5, 5, "F.Cu") + _via(5.75, 5) + array
            + _smd("L1", 10, 5, "B.Cu"))
    bg = _board4(tmp_path_factory, "reliefedge", body)
    [via] = [v for v in bg.vias_of("/SW") if v.poly.intersects(Point(5.75, 5))]
    [pad] = bg.pads_of("/SW", "F.Cu")
    fcu = bg.zone_fill("/SW", "F.Cu")
    assert via.poly.intersects(pad.poly) and via.poly.intersects(fcu)
    assert fcu.intersection(pad.poly).area < 0.1 * pad.poly.area
    vs, facts = check_current.check_net(bg, dict(SW_12A))
    [hop] = _kinds(vs, "insufficient_transition_vias")
    assert hop["pos"] == [5.75, 5.0] and "stitch" not in hop
    assert hop["severity"] == "error" and hop["required"] == 24
    assert facts["stitch_vias"] == 24


def test_copper_graph_cuts_a_skipped_plated_pad(tmp_path_factory):
    """A stitch bundle can hold plated pads, and the leaf bound cuts every
    barrel in it: a skipped plated pad no longer joins F.Cu to B.Cu."""
    pth = ('  (footprint "t:J" (at 5 5) (layer "F.Cu")\n'
           '    (property "Reference" "J1" (at 0 0 0))\n'
           '    (pad "1" thru_hole circle (at 0 0) (size 1.2 1.2) (drill 0.6)'
           ' (layers "*.Cu") (net "/SW")))\n')
    bg = _board4(tmp_path_factory, "skippad",
                 _pour("/SW", "F.Cu") + _pour("/SW", "B.Cu") + pth)
    [pad] = [p for p in bg.pads_of("/SW") if p.drill is not None]
    for skip, joined in ((frozenset(), True), (frozenset({id(pad)}), False)):
        nodes, find, _ = check_current._copper_graph(bg, "/SW", skip=skip)
        roots = {l: {find(i) for i, (nl, _) in enumerate(nodes) if nl == l}
                 for l in ("F.Cu", "B.Cu")}
        assert (roots["F.Cu"] == roots["B.Cu"]) is joined


# ---- plated pads join fills through their relief (PCB-0021-A GND) ----------
# F.Cu GND F1 | F2 and B.Cu GND B1 | B2, one via in each pair: F1-B1 and
# F2-B2. J1's plated pad sits in F2's and B1's thermal relief (0.6 mm gap,
# one spoke each), so its centre is in neither fill: it alone joins the two.

_RELIEF_FILLS = """  (zone (net "GND") (layer "F.Cu")
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
    (filled_polygon (layer "F.Cu")
      (pts (xy 0 0) (xy 8 0) (xy 8 10) (xy 0 10)))
    (filled_polygon (layer "F.Cu")
      (pts (xy 12.6 0) (xy 20 0) (xy 20 10) (xy 12.6 10) (xy 12.6 5.2)
           (xy 11.9 5.2) (xy 11.9 4.8) (xy 12.6 4.8))))
  (zone (net "GND") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 10.4 0) (xy 10.4 4.8) (xy 11.1 4.8) (xy 11.1 5.2)
           (xy 10.4 5.2) (xy 10.4 10) (xy 0 10)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 14 0) (xy 20 0) (xy 20 10) (xy 14 10))))
  (via (at 4 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND"))
  (via (at 17 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND"))
"""

_RELIEF_PAD = """  (footprint "t:J" (at 11.5 5)
    (layer "F.Cu")
    (property "Reference" "J1" (at 0 0 0))
    (pad "1" thru_hole circle (at 0 0) (size 1 1) (drill 0.6)
      (layers "*.Cu" "*.Mask") (net "GND")))
"""


def test_plated_pad_in_relief_joins_layers(tmp_path_factory):
    """A plated pad whose fill stops at its thermal relief still joins the
    fills it sits in on each layer (used to need the pad centre in fill)."""
    bg = _board(tmp_path_factory, "relief", _RELIEF_FILLS + _RELIEF_PAD)
    vs, _ = check_current.check_net(bg, ENTRY_GND)
    assert _kinds(vs, "pour_neckdown") == []


def test_relief_fills_without_pad_fail(tmp_path_factory):
    """Control: without J1 the two halves meet nowhere."""
    bg = _board(tmp_path_factory, "reliefnopad", _RELIEF_FILLS)
    vs, _ = check_current.check_net(bg, ENTRY_GND)
    assert {v["layer"] for v in _kinds(vs, "pour_neckdown")} == \
        {"F.Cu", "B.Cu"}


# ---- leaf branches (PCB-0021-A +SYS) ---------------------------------------
# PWR F.Cu pour: a main block holding U1 and a 0.8 mm leg holding R1 pad 1,
# cut apart on F.Cu and bridged by a 0.6 mm B.Cu strip and two single vias
# 4 mm apart. At 2 A the leg, the strip and both 1-via transitions fail;
# the leg only feeds R1 (470R 0603: at most sqrt(0.25/470) = 23 mA).

_LEAF = """  (zone (net "PWR") (layer "F.Cu")
    (polygon (pts (xy 0 0) (xy 16 0) (xy 16 10) (xy 0 10)))
    (filled_polygon (layer "F.Cu")
      (pts (xy 0 0) (xy 10 0) (xy 10 10) (xy 0 10)))
    (filled_polygon (layer "F.Cu")
      (pts (xy 13 4.6) (xy 16 4.6) (xy 16 5.4) (xy 13 5.4))))
  (zone (net "PWR") (layer "B.Cu")
    (polygon (pts (xy 9 4.7) (xy 14 4.7) (xy 14 5.3) (xy 9 5.3)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 9 4.7) (xy 14 4.7) (xy 14 5.3) (xy 9 5.3))))
  (via (at 9.5 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))
  (via (at 13.5 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))
  (footprint "t:U" (at 2 5)
    (layer "F.Cu")
    (property "Reference" "U1" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "PWR")))
"""


def _leaf_part(ref="R1", value="470R", lib="t:R0603"):
    return f"""  (footprint "{lib}" (at 15.9 5)
    (layer "F.Cu")
    (property "Reference" "{ref}" (at 0 0 0))
    (property "Value" "{value}" (at 0 0 0))
    (pad "1" smd rect (at -0.4 0) (size 0.5 0.6) (layers "F.Cu") (net "PWR"))
    (pad "2" smd rect (at 0.4 0) (size 0.5 0.6) (layers "F.Cu") (net "LED")))
"""


ENTRY_PWR = {"net": "PWR", "current_a": 2.0}


def test_leaf_branch_judged_at_its_load(tmp_path_factory):
    """The leg's neck and both transitions carry only R1's current: no
    finding, each listed in facts["leaf_branches"] at R1's bound."""
    bg = _board(tmp_path_factory, "leaf", _LEAF + _leaf_part())
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    assert _kinds(vs, "pour_neckdown") == []
    assert _kinds(vs, "insufficient_transition_vias") == []
    leaves = facts["leaf_branches"]
    assert {b["kind"] for b in leaves} == {"pour_neckdown",
                                           "insufficient_transition_vias"}
    assert all(b["loads"] == ["R1"] for b in leaves)
    assert all(b["current_a"] == pytest.approx(0.0231, abs=1e-3)
               for b in leaves)


def test_leaf_with_unbounded_part_keeps_budget(tmp_path_factory):
    """A capacitor on the leg has no bound: the leg is judged at 2 A."""
    bg = _board(tmp_path_factory, "leafcap",
                _LEAF + _leaf_part("C1", "10uF", "t:C0603"))
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    assert _kinds(vs, "pour_neckdown")
    assert len(_kinds(vs, "insufficient_transition_vias")) == 2
    assert all(v["current_a"] == 2.0 for v in _kinds(vs, "pour_neckdown"))
    assert "leaf_branches" not in facts


def test_leaf_with_second_path_keeps_budget(tmp_path_factory):
    """A track from the leg back to the main block makes the leg a possible
    bypass of the neck: no bound, the findings stay at 2 A. The loop's own
    tracks are bounded at R1 (#1168): the leg and loop hold no source, so
    all their current comes in through the main block and none of it can
    exceed what R1 draws."""
    track = (
        '  (segment (start 9.9 8) (end 14.5 8) (width 0.3) (layer "F.Cu") (net "PWR"))\n'
        '  (segment (start 14.5 8) (end 14.5 5.2) (width 0.3) (layer "F.Cu") (net "PWR"))\n')
    bg = _board(tmp_path_factory, "leafloop", _LEAF + _leaf_part() + track)
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    assert _kinds(vs, "pour_neckdown")
    assert len(_kinds(vs, "insufficient_transition_vias")) == 2
    assert {b["kind"] for b in facts.get("leaf_branches", [])} \
        <= {"undersized_track"}


def test_leaf_reaching_real_load_still_fails(tmp_path_factory):
    """Negative: the leg feeds R1 and also U2, a part with no bound, so it
    is on the real power path and the neck and transitions fail at 2 A."""
    u2 = """  (footprint "t:SOT23" (at 14.5 5)
    (layer "F.Cu")
    (property "Reference" "U2" (at 0 0 0))
    (property "Value" "LDO" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 0.5 0.6) (layers "F.Cu") (net "PWR")))
"""
    bg = _board(tmp_path_factory, "leafreal", _LEAF + _leaf_part() + u2)
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    necks = _kinds(vs, "pour_neckdown")
    assert necks and all(v["current_a"] == 2.0 and v["severity"] == "error"
                         for v in necks)
    assert len(_kinds(vs, "insufficient_transition_vias")) == 2
    assert "leaf_branches" not in facts


def test_leaf_reaching_no_pad_keeps_budget(tmp_path_factory):
    """Copper that reaches no pad is not known to be a leaf (a synthetic
    or unfinished board): no bound, the findings stay at 2 A. The hop into
    the far F.Cu piece is a stitch to a dead-end pour (no pad or track on
    it), so the stitch rule skips it; the hop off the main pour stays."""
    bg = _board(tmp_path_factory, "leafbare", _LEAF)
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    assert _kinds(vs, "pour_neckdown")
    [hop] = _kinds(vs, "insufficient_transition_vias")
    assert hop["pos"] == [9.5, 5.0] and hop["required"] == 4   # 2 A
    assert "leaf_branches" not in facts


@pytest.mark.parametrize("value,ohms", [
    ("470R", 470.0), ("4k7", 4700.0), ("10k", 1e4), ("2.2K", 2200.0),
    ("1M", 1e6), ("100", 100.0), ("4R7", 4.7), ("10kOhm 1%", 1e4),
    ("0R", 0.0), ("R100", None), ("", None), ("DNP", None)])
def test_parse_ohms(value, ohms):
    assert check_current.parse_ohms(value) == ohms


# ---- leaf tracks (hifi-receiver-2 core +3V3: one 0.3 mm track off a plane
# via to a single pull-up, judged at the rail's 0.8 A) ---------------------
# B.Cu PWR plane; a via at (3, 5) up to F.Cu and a 0.2 mm track to pad 1 of
# a two-pad part at (8, 5). At 2 A the track fails; R1 (10k 0402) draws at
# most sqrt(0.2/10k) = 4.5 mA.

_TAP = """  (zone (net "PWR") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10))))
  (via (at 3 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))
  (segment (start 3 5) (end 7.6 5) (width 0.2) (layer "F.Cu") (net "PWR"))
"""


def _tap_part(ref="R1", value="10k", lib="t:R0402"):
    return f"""  (footprint "{lib}" (at 8 5)
    (layer "F.Cu")
    (property "Reference" "{ref}" (at 0 0 0))
    (property "Value" "{value}" (at 0 0 0))
    (pad "1" smd rect (at -0.4 0) (size 0.5 0.6) (layers "F.Cu") (net "PWR"))
    (pad "2" smd rect (at 0.4 0) (size 0.5 0.6) (layers "F.Cu") (net "SIG")))
"""


def test_leaf_track_judged_at_its_load(tmp_path_factory):
    """The tap only feeds R1: no undersized_track, listed in
    facts["leaf_branches"] at R1's bound."""
    bg = _board(tmp_path_factory, "tap", _TAP + _tap_part())
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    assert _kinds(vs, "undersized_track") == []
    [leaf] = [b for b in facts["leaf_branches"]
              if b["kind"] == "undersized_track"]
    assert leaf["loads"] == ["R1"] and leaf["layer"] == "F.Cu"
    assert leaf["current_a"] == pytest.approx(0.00447, abs=1e-4)


def test_leaf_track_to_unbounded_part_keeps_budget(tmp_path_factory):
    """A capacitor or an IC past the tap has no bound: judged at 2 A."""
    bg = _board(tmp_path_factory, "tapcap",
                _TAP + _tap_part("C1", "100nF", "t:C0402"))
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    [v] = _kinds(vs, "undersized_track")
    assert v["current_a"] == 2.0 and v["severity"] == "error"
    assert "leaf_loads" not in v


def test_leaf_track_with_second_feed_keeps_budget(tmp_path_factory):
    """R1's pad also reaches the plane through its own via: the track is
    not the only path, so R1 does not bound it."""
    via = ('  (via (at 7.6 5.5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu")'
           ' (net "PWR"))\n')
    bg = _board(tmp_path_factory, "tap2", _TAP + _tap_part() + via)
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    [v] = _kinds(vs, "undersized_track")
    assert v["current_a"] == 2.0
    assert not [b for b in facts.get("leaf_branches", [])
                if b["kind"] == "undersized_track"]


# a router's staircase: steps shorter than the track is wide, whose end caps
# meet the next-but-one step's, so netconn reads the one line as a loop
_STAIR = """  (zone (net "PWR") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10))))
  (via (at 3 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))
  (segment (start 3 5) (end 5 5) (width 0.2) (layer "F.Cu") (net "PWR"))
  (segment (start 5 5) (end 5.05 5.05) (width 0.2) (layer "F.Cu") (net "PWR"))
  (segment (start 5.05 5.05) (end 5.1 5.05) (width 0.2) (layer "F.Cu") (net "PWR"))
  (segment (start 5.1 5.05) (end 5.15 5) (width 0.2) (layer "F.Cu") (net "PWR"))
  (segment (start 5.15 5) (end 7.6 5) (width 0.2) (layer "F.Cu") (net "PWR"))
"""


def test_leaf_track_through_a_staircase_judged_at_its_load(tmp_path_factory):
    """#1042: the steps are no bridges (their caps form a loop), but the
    loop holds only track ends and two bridges lead out: one line, a leaf
    at R1's bound, not a 2 A finding."""
    bg = _board(tmp_path_factory, "stair", _STAIR + _tap_part())
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    assert _kinds(vs, "undersized_track") == []
    assert {tuple(b["loads"]) for b in facts["leaf_branches"]
            if b["kind"] == "undersized_track"} == {("R1",)}


def test_staircase_branching_to_a_cap_keeps_budget(tmp_path_factory):
    """Negative: a third track leaves the staircase for C2, a capacitor with
    no bound. Three ways out: no bridge's sides are the cluster's, so the
    steps are judged at 2 A, not at R1's bound."""
    br = ('  (segment (start 5.05 5.05) (end 5.05 7.6) (width 0.2) '
          '(layer "F.Cu") (net "PWR"))\n'
          '  (footprint "t:C0402" (at 5.45 8) (layer "F.Cu")\n'
          '    (property "Reference" "C2" (at 0 0 0))\n'
          '    (property "Value" "100nF" (at 0 0 0))\n'
          '    (pad "1" smd rect (at -0.4 0) (size 0.5 0.6) (layers "F.Cu") '
          '(net "PWR"))\n'
          '    (pad "2" smd rect (at 0.4 0) (size 0.5 0.6) (layers "F.Cu") '
          '(net "GND")))\n')
    bg = _board(tmp_path_factory, "stair3", _STAIR + _tap_part() + br)
    vs, _ = check_current.check_net(bg, ENTRY_PWR)
    assert {v["current_a"] for v in _kinds(vs, "undersized_track")} == {2.0}


# #1336 (lumina-carrier +12V feedback divider): a T-tap off a wide trunk
# from J1 to U3 and U4 runs 0.25 mm, then steps up to 0.62 mm through a
# 0.07 mm step to the far part. The step is a bridge in netconn's graph, but
# the wide track's end cap reaches across it, so taking it out doesn't split
# the raw copper (track_sides None), and with the far part unbounded and J1
# feeding the near side block_sides can't bound it either.
_STEP = """  (segment (start 1 5) (end 6 5) (width 1.5) (layer "F.Cu") (net "PWR"))
  (segment (start 6 5) (end 12 5) (width 1.5) (layer "F.Cu") (net "PWR"))
  (segment (start 6 5) (end 6 7) (width 0.25) (layer "F.Cu") (net "PWR"))
  (segment (start 6 7) (end 6.05 7.05) (width 0.62) (layer "F.Cu") (net "PWR"))
  (segment (start 6.05 7.05) (end 6.05 9.6) (width 0.62) (layer "F.Cu") (net "PWR"))
"""
_STEP_POS = [6.025, 7.025]


def _step_board(tmp_path_factory, name, far):
    body = (_STEP + _part("J1", 1, 5) + _part("U3", 12, 5) + _part("U4", 9, 5)
            + _part(far, 6.05, 10))
    return _board(tmp_path_factory, name, body)


def test_short_wide_bridge_step_is_unjudged(tmp_path_factory):
    """#1336: the step lies in series between two bridges with only track
    ends between, so it takes their sides: a branch to C1, unjudged like
    the tracks either side of it, not a failure at 2 A."""
    bg = _step_board(tmp_path_factory, "step", "C1")
    vs, facts = check_current.check_net(bg, dict(ENTRY_PWR, source="J1"))
    assert _kinds(vs, "undersized_track") == []
    taps = _unjudged(facts, "undersized_track")
    assert _STEP_POS in [u["pos"] for u in taps]
    assert all(u["refs"] == ["C1"] for u in taps)


def test_short_wide_bridge_step_on_the_trunk_keeps_budget(tmp_path_factory):
    """Quiet twin: the same step to U2, with U3 and U4 dropped so it is the
    rail's only load, is the trunk: the sides it borrows don't hide it, it
    stays at 2 A."""
    body = (_STEP.replace("(width 1.5)", "(width 3)") + _part("J1", 1, 5)
            + _part("U2", 6.05, 10))
    bg = _board(tmp_path_factory, "steptrunk", body)
    vs, _ = check_current.check_net(bg, dict(ENTRY_PWR, source="J1"))
    hits = _kinds(vs, "undersized_track")
    assert _STEP_POS in [v["pos"] for v in hits]
    assert {v["current_a"] for v in hits} == {2.0}


def test_declared_sense_pad_bounds_its_part(tmp_path_factory):
    """#1042: R1's pad 1 is no SENSE pin by name, but the entry declares it
    a sense pad: R1 draws at most SENSE_BOUND_A."""
    bg = _board(tmp_path_factory, "tapsns",
                _TAP + _tap_part("R1", "4R7", "t:R1206"))
    vs, facts = check_current.check_net(
        bg, dict(ENTRY_PWR, sense_pads={"R1.1": "C9.1"}))
    assert _kinds(vs, "undersized_track") == []
    [leaf] = [b for b in facts["leaf_branches"]
              if b["kind"] == "undersized_track"]
    assert leaf["current_a"] == check_current.SENSE_BOUND_A


def _clamp(value="SS54", net="PWR", gnd="GND", cap=True, k="K", a="A"):
    """_TAP feeding D1's cathode, anode to ground, C1 across the rail."""
    body = _TAP + f"""  (footprint "t:SMA" (at 8 5)
    (layer "F.Cu")
    (property "Reference" "D1" (at 0 0 0))
    (property "Value" "{value}" (at 0 0 0))
    (pad "1" smd rect (at -0.4 0) (size 0.5 0.6) (layers "F.Cu") (net "PWR") (pinfunction "{k}"))
    (pad "2" smd rect (at 0.4 0) (size 0.5 0.6) (layers "F.Cu") (net "{gnd}") (pinfunction "{a}")))
"""
    if cap:
        body += f"""  (footprint "t:C0402" (at 15 5)
    (layer "B.Cu")
    (property "Reference" "C1" (at 0 0 0))
    (pad "1" smd rect (at -0.4 0) (size 0.5 0.6) (layers "B.Cu") (net "PWR"))
    (pad "2" smd rect (at 0.4 0) (size 0.5 0.6) (layers "B.Cu") (net "{gnd}")))
"""
    return body.replace('"PWR"', f'"{net}"')


@pytest.mark.parametrize("value", ["SS54", "SMBJ13A", "B340A", "1N5819"])
def test_rail_clamp_diode_draws_only_its_leakage(tmp_path_factory, value):
    """D1 guards the rail (cathode on it, anode to ground, C1 across): it is
    reverse biased, so its tap is judged at its leakage, not at 2 A."""
    bg = _board(tmp_path_factory, "clamp", _clamp(value))
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    assert _kinds(vs, "undersized_track") == []
    [leaf] = [b for b in facts["leaf_branches"]
              if b["kind"] == "undersized_track"]
    assert (leaf["loads"], leaf["current_a"]) == (
        ["D1"], check_current.CLAMP_LEAK_A)


@pytest.mark.parametrize("kw", [
    {"cap": False},                      # a switch node by its wiring
    {"net": "/pwr/SW"},                  # a switch node by its name
    {"value": "BZX84C5V1"},              # a Zener shunt carries the rail
    {"gnd": "VOUT"},                     # a series diode
    {"k": "A", "a": "K"},                # anode on the rail: it conducts
    {"k": "1", "a": "2"},                # polarity not known
], ids=["no-cap", "switch-net", "zener", "series", "reversed", "unnamed"])
def test_diode_that_may_conduct_keeps_the_budget(tmp_path_factory, kw):
    """Quiet twins: any of these may carry the net's current: 2 A stands."""
    bg = _board(tmp_path_factory, "clampnot", _clamp(**kw))
    vs, _ = check_current.check_net(
        bg, dict(ENTRY_PWR, net=kw.get("net", "PWR")))
    [v] = _kinds(vs, "undersized_track")
    assert v["current_a"] == 2.0 and v["severity"] == "error"


def test_leaf_track_still_too_thin_names_its_load(tmp_path_factory):
    """A 4R7 1206 can pass 0.33 A, more than a 0.2 mm track carries at a
    tight 1 C rise: the finding stays, re-judged at that bound."""
    bg = _board(tmp_path_factory, "tapbig",
                _TAP + _tap_part("R1", "4R7", "t:R1206"))
    vs, _ = check_current.check_net(bg, {**ENTRY_PWR, "dt_c": 1})
    [v] = _kinds(vs, "undersized_track")
    assert v["leaf_loads"] == ["R1"]
    assert v["current_a"] == pytest.approx((0.5 / 4.7) ** 0.5, abs=1e-3)
    assert "leaf branch: R1" in v["msg"]


# ---- inferred switch nodes (errata corpus digits-1) ------------------------
# An LM2596 whose OUT pin (pinfunction "OUT_2") sits on an auto-named net no
# constraints entry names, routed to the inductor at `width`.

def _buck(width: float, value: str = "LM2596S-5", fn: str = "OUT_2") -> str:
    return f"""  (footprint "t:TO-263-5" (at 4 5)
    (layer "F.Cu")
    (property "Reference" "U1" (at 0 0 0))
    (property "Value" "{value}" (at 0 0 0))
    (pad "1" smd rect (at -2 0) (size 1 1) (layers "F.Cu") (net "+12V")
      (pinfunction "VIN_1"))
    (pad "2" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "Net-(D1-K)")
      (pinfunction "{fn}")))
  (footprint "t:L" (at 14 5)
    (layer "F.Cu")
    (property "Reference" "L1" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "Net-(D1-K)")))
  (segment (start 4 5) (end 14 5) (width {width}) (layer "F.Cu")
    (net "Net-(D1-K)"))
"""


def test_switch_node_inferred_at_rated_current(tmp_path_factory):
    bg = _board(tmp_path_factory, "buck", _buck(0.25))
    inf, unrated = check_current.inferred_switch_entries(
        [], bg, check_current.switch_rows())
    assert unrated == []
    assert [(e["net"], e["current_a"], e["from_part"]) for e in inf] == [
        ("Net-(D1-K)", 3.0, "U1")]
    vs, _ = check_current.check_net(bg, inf[0])
    assert _kinds(vs, "undersized_track")


def test_switch_node_designer_fix_passes_screen(tmp_path_factory):
    # digits v2: the same node at 0.75 mm passes the dT=60C screen
    bg = _board(tmp_path_factory, "buckfix", _buck(0.75))
    inf, _ = check_current.inferred_switch_entries(
        [], bg, check_current.switch_rows())
    vs, _ = check_current.check_net(bg, inf[0])
    assert _kinds(vs, "undersized_track") == []


def test_switch_node_named_in_constraints_wins(tmp_path_factory):
    bg = _board(tmp_path_factory, "bucknamed", _buck(0.25))
    inf, _ = check_current.inferred_switch_entries(
        [{"net": "Net-(D1-K)", "current_a": 0.2}], bg,
        check_current.switch_rows())
    assert inf == []


def test_unrated_switch_pin_is_a_fact(tmp_path_factory):
    bg = _board(tmp_path_factory, "buckunk", _buck(0.25, "XYZ123", "SW"))
    inf, unrated = check_current.inferred_switch_entries(
        [], bg, check_current.switch_rows())
    assert inf == []
    assert unrated == [{"ref": "U1", "value": "XYZ123", "pin": "SW",
                        "net": "Net-(D1-K)"}]


def test_switch_node_cli_warns_without_constraints(tmp_path_factory):
    bg = _board(tmp_path_factory, "buckcli", _buck(0.25))
    cons = bg.path.parent / "empty.json"
    cons.write_text("{}", encoding="utf-8")
    proc = subprocess.run(
        [PYTHON, str(SCRIPTS / "check_current.py"), "--pcb", str(bg.path),
         "--constraints", str(cons)], capture_output=True, text=True)
    payload = json.loads(proc.stdout)
    assert payload["counts"]["by_severity"] == {"warning": 1}
    v = payload["violations"][0]
    assert v["inferred"] is True and v["from_part"] == "U1"
    assert "U1" in v["refs"] and "constraints.json" in v["msg"]
    assert "no declared load; judged at the part's rated current" in v["msg"]



def test_switch_node_judged_with_no_constraints_file(tmp_path_factory):
    # #876: a board with no constraints.json at all (digits v1) still gets
    # its switch node judged, and verify_all runs the check on it.
    bg = _board(tmp_path_factory, "bucknofile", _buck(0.25))
    payload = check_current.run(["--pcb", str(bg.path)])[0]
    assert payload["counts"]["by_severity"] == {"warning": 1}
    assert payload["violations"][0]["from_part"] == "U1"
    import verify_all
    row = next(c for c in verify_all.BUILTIN_CHECKS
               if c["name"] == "check_current")
    assert row["needs"] == [] and row["args"]({"pcb": "x"}) == []
    assert row["args"]({"constraints": "c.json"}) == ["--constraints", "c.json"]

# ---- switch nodes judged at the board's declared load ----------------------
# A TPS563201-class buck: U1 SW on net SWN, routed to L1 pad 1 at `width`;
# L1 pad 2 is the output rail `out`. Rated 3 A in switch_nodes.yaml.

def _buck_out(width: float, value: str = "TPS563201DDCR",
              out: str = "+3V3") -> str:
    return f"""  (footprint "t:SOT-23-6" (at 4 5)
    (layer "F.Cu")
    (property "Reference" "U1" (at 0 0 0))
    (property "Value" "{value}" (at 0 0 0))
    (pad "2" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "/pwr/SWN")
      (pinfunction "SW")))
  (footprint "t:L" (at 14 5)
    (layer "F.Cu")
    (property "Reference" "L1" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "/pwr/SWN"))
    (pad "2" smd rect (at 2 0) (size 1 1) (layers "F.Cu") (net "{out}")))
  (segment (start 4 5) (end 14 5) (width {width}) (layer "F.Cu")
    (net "/pwr/SWN"))
"""


def _sw_run(tmp_path_factory, name, body, cons=None):
    bg = _board(tmp_path_factory, name, body)
    argv = ["--pcb", str(bg.path)]
    if cons is not None:
        cf = bg.path.parent / f"{name}.json"
        cf.write_text(json.dumps(cons), encoding="utf-8")
        argv += ["--constraints", str(cf)]
    return check_current.run(argv)[0]


def test_switch_node_planted_fault_lumina_sw33(tmp_path_factory):
    # lumina PCB-0004 U21 /pwr/SW33: 0.2 mm, +3V3 declared at 1.0 A - real
    p = _sw_run(tmp_path_factory, "swlumina", _buck_out(0.2),
                {"power": [{"net": "+3V3", "current_a": 1.0}]})
    [v] = [v for v in p["violations"] if v["kind"] == "undersized_track"]
    assert v["severity"] == "warning" and v["from_part"] == "U1"
    assert v["load_source"] == "+3V3 power entry (L1 output)"
    assert "declared load 1 A" in v["msg"]
    assert not any("no_declared_load" in n for n in p.get("not_judged", []))


def test_switch_node_quiet_twin_lite_main_tps54302(tmp_path_factory):
    # lite-main U2 TPS54302: 0.4 mm, +5V declared at 0.8 A - quiet
    p = _sw_run(tmp_path_factory, "swlite",
                _buck_out(0.4, "TPS54302", "+5V"),
                {"power": [{"net": "+5V", "current_a": 0.8}]})
    assert p["violations"] == []
    [c] = [c for c in p["checked"] if c.get("inferred")]
    assert c["load_source"] == "+5V power entry (L1 output)"


def test_switch_node_screen_twin_small_declared_load(tmp_path_factory):
    # the screen's quiet twin: 0.25 mm on a 3 A part with a stated 0.3 A load
    p = _sw_run(tmp_path_factory, "swscreentwin", _buck_out(0.25),
                {"power": [{"net": "+3V3", "current_a": 0.3}]})
    assert p["violations"] == []


def test_switch_node_screen_without_load(tmp_path_factory):
    # same node, nothing stated: the screen keeps it, at the rating
    p = _sw_run(tmp_path_factory, "swscreen", _buck_out(0.25))
    [v] = p["violations"]
    assert v["severity"] == "warning"
    assert "no declared load; judged at the part's rated current" in v["msg"]


def _buck_via(width: float) -> str:
    # _buck_out's node dropped to B.Cu through one via at x=7 and back up
    # through one at x=11, so each layer change carries the node's current
    return _buck_out(width).replace(
        """  (segment (start 4 5) (end 14 5)""",
        f"""  (segment (start 4 5) (end 7 5) (width {width}) (layer "F.Cu")
    (net "/pwr/SWN"))
  (via (at 7 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu")
    (net "/pwr/SWN"))
  (segment (start 7 5) (end 11 5) (width {width}) (layer "B.Cu")
    (net "/pwr/SWN"))
  (via (at 11 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu")
    (net "/pwr/SWN"))
  (segment (start 11 5) (end 14 5)""")


def test_switch_node_screen_keeps_transition_vias(tmp_path_factory):
    # digits v1 U1: the signal-width node changes layer through one via; with
    # no load stated the screen keeps the via finding beside the track one
    # (#1277 had dropped it to no_declared_load)
    p = _sw_run(tmp_path_factory, "swscreenvia", _buck_via(0.25))
    kinds = sorted({v["kind"] for v in p["violations"]})
    assert kinds == ["insufficient_transition_vias", "undersized_track"]
    [v] = [v for v in p["violations"]
           if v["kind"] == "insufficient_transition_vias"
           and abs(v["pos"][0] - 7) < 0.5]
    assert v["severity"] == "warning" and v["from_part"] == "U1"
    assert "no declared load; judged at the part's rated current" in v["msg"]
    assert "no_declared_load" not in p


def test_switch_node_screen_via_twin_small_declared_load(tmp_path_factory):
    # quiet twin: the same node with +3V3 stated at 0.3 A needs one via
    p = _sw_run(tmp_path_factory, "swscreenviatwin", _buck_via(0.25),
                {"power": [{"net": "+3V3", "current_a": 0.3}]})
    assert p["violations"] == []


def test_digits_v1_keeps_its_transition_via():
    # the pinned errata board itself: the score's known insufficient_
    # transition_vias on Net-(D1-K) at U1 (16.42, 35.77)
    pcb = REPO / "pinned" / "digits-v1" / "kicad" / "digits-pcb.kicad_pcb"
    p = check_current.run(["--pcb", str(pcb)])[0]
    vias = [v for v in p["violations"]
            if v["kind"] == "insufficient_transition_vias"
            and v["net"] == "Net-(D1-K)"]
    assert any(abs(v["pos"][0] - 16.4243) < 0.05
               and abs(v["pos"][1] - 35.7725) < 0.05 for v in vias)
    assert "U1" in vias[0]["refs"]


def test_switch_node_block_iout_is_a_declared_load(tmp_path_factory):
    blk = {"blocks": [{"block": "B3", "name": "U1 TPS563201 3.3 V",
                       "operating_point": {"iout_a": 0.3}}]}
    p = _sw_run(tmp_path_factory, "swblock", _buck_out(0.25, out="VX"), blk)
    assert p["violations"] == []
    [c] = [c for c in p["checked"] if c.get("inferred")]
    assert c["load_source"] == "block 'B3' iout_a"


def test_switch_node_wide_without_load_is_not_judged(tmp_path_factory):
    # 0.3 mm fails 3 A at dT=60C but is wider than signal width: not judged
    p = _sw_run(tmp_path_factory, "swwide", _buck_out(0.3))
    assert p["violations"] == []
    [n] = p["no_declared_load"]
    assert n["net"] == "/pwr/SWN" and n["from_part"] == "U1"
    assert any(s.startswith("no_declared_load: U1") for s in p["not_judged"])


def test_switch_node_small_part_without_load_is_not_judged(tmp_path_factory):
    bg = _board(tmp_path_factory, "swsmall", _buck_out(0.1))
    entry = {"net": "/pwr/SWN", "current_a": 0.8, "dt_c": 60.0,
             "inferred": True, "from_part": "U1", "part": "X"}
    vs, facts, nl = check_current.judge_switch_node(bg, entry, {})
    assert vs == [] and nl["kinds"] == ["undersized_track"]
    assert facts["not_judged"] == "no_declared_load"


def test_switch_node_planted_fault_byte_hamr_tlv62569(tmp_path_factory):
    # byte-hamr U3 TLV62569DBV (pin named LX on its symbol), FPGA core buck:
    # its switch node routed at 0.2 mm, no load stated - screened at 2 A
    p = _sw_run(tmp_path_factory, "swbytehamr",
                _buck(0.2, "TLV62569DBV", "LX"))
    [v] = p["violations"]
    assert v["severity"] == "warning" and v["from_part"] == "U1"
    assert v["current_a"] == 2.0 and v["kind"] == "undersized_track"


def test_switch_node_quiet_twin_byte_hamr_tlv62569(tmp_path_factory):
    # the same node at 0.5 mm carries the part's 2 A at dT=60C
    p = _sw_run(tmp_path_factory, "swbytehamrok",
                _buck(0.5, "TLV62569DBV", "LX"))
    assert p["violations"] == []
    [c] = [c for c in p["checked"] if c.get("inferred")]
    assert c["current_a"] == 2.0 and c["load_source"] == "part rating"


def test_switch_rows_variant_before_family():
    # the 600 mA SY7208C (Glasgow's SY7208CABC) and the LM51581 half-limit
    # part must not fall to their family's rows
    rows = check_current.switch_rows()
    rate = {v: check_current.switch_row({"value": v, "props": {}},
                                        rows)["current_a"]
            for v in ("SY7208CABC", "SY7208ABC", "LM51581", "LM5158RTER",
                      "TLV62569PDRL", "LMR54406DBVR", "DRV8662")}
    assert rate == {"SY7208CABC": 0.6, "SY7208ABC": 2.0, "LM51581": 1.63,
                    "LM5158RTER": 3.26, "TLV62569PDRL": 2.0,
                    "LMR54406DBVR": 0.6, "DRV8662": 2.34}


# ---- constraints for a state_snapshots/ copy, and a file that only partly
# matches the board (hwde-reroute-tools, a03cb 2026-11-15) ------------------
# usb-buck PCB-0002 keeps copies under state_snapshots/<tag>/kicad/; the
# board's own kicad/constraints.json states +3V3 at 0.1 A.

def _snapshot_tree(tmp_path_factory, name, cons):
    root = tmp_path_factory.mktemp(name)
    board = root / "PCB-0002-A_usb-buck"
    snap = board / "state_snapshots" / "pre-dm-vbus-fix" / "kicad"
    snap.mkdir(parents=True)
    if cons is not None:
        (board / "kicad").mkdir()
        (board / "kicad" / "constraints.json").write_text(
            json.dumps(cons), encoding="utf-8")
    bg = _board(tmp_path_factory, name + "b", _buck_out(0.2))
    pcb = snap / "usb-buck.kicad_pcb"
    pcb.write_text(bg.path.read_text(encoding="utf-8"), encoding="utf-8")
    return board, pcb


def _run_found(pcb):
    from lib import checklib
    cf = checklib.find_constraints(pcb)
    argv = ["--pcb", str(pcb)] + (["--constraints", str(cf)] if cf else [])
    return cf, check_current.run(argv)[0]


def test_snapshot_walks_up_to_its_boards_constraints(tmp_path_factory):
    # the two usb-buck snapshot false alarms: the board states 0.1 A - quiet
    board, pcb = _snapshot_tree(tmp_path_factory, "snapup",
                                {"power": [{"net": "+3V3", "current_a": 0.1}]})
    cf, p = _run_found(pcb)
    assert cf == (board / "kicad" / "constraints.json").resolve()
    assert p["violations"] == []
    [c] = [c for c in p["checked"] if c.get("inferred")]
    assert c["load_source"] == "+3V3 power entry (L1 output)"


def test_snapshot_with_no_file_above_keeps_the_screen(tmp_path_factory):
    # twin: the walk finds nothing, so the screen still judges the node
    _, pcb = _snapshot_tree(tmp_path_factory, "snapnone", None)
    cf, p = _run_found(pcb)
    assert cf is None
    [v] = p["violations"]
    assert "no declared load; judged at the part's rated current" in v["msg"]


def test_ordinary_board_does_not_walk_up(tmp_path_factory):
    # outside a snapshot folder only the sibling file counts
    from lib import checklib
    root = tmp_path_factory.mktemp("nowalk")
    (root / "constraints.json").write_text("{}", encoding="utf-8")
    (root / "kicad").mkdir()
    pcb = root / "kicad" / "b.kicad_pcb"
    pcb.write_text("", encoding="utf-8")
    assert checklib.find_constraints(pcb) is None


# A working copy elsewhere in a board folder that keeps state_snapshots/
# (a03cb 2026-11-15): lumina PCB-0004 routes in work/p7/kb3/, usb-buck PCB-0002
# in kicad/route/auto/; both boards' files sit in kicad/constraints.json.

def _work_tree(tmp_path_factory, name, sub, cons):
    root = tmp_path_factory.mktemp(name)
    board = root / "PCB-000X-A_board"
    (board / "state_snapshots" / "tag").mkdir(parents=True)
    (board / "kicad").mkdir()
    (board / "kicad" / "constraints.json").write_text(
        json.dumps(cons), encoding="utf-8")
    copy = board.joinpath(*sub.split("/"))
    copy.mkdir(parents=True, exist_ok=True)
    bg = _board(tmp_path_factory, name + "b", _buck_out(0.2))
    pcb = copy / "routed.kicad_pcb"
    pcb.write_text(bg.path.read_text(encoding="utf-8"), encoding="utf-8")
    return board, pcb


def test_work_copy_keeps_real_hits_at_the_declared_load(tmp_path_factory):
    # lumina work/p7/kb3/routed: the board states 1 A, so the 0.2 mm
    # output is judged at 1 A, not screened at the part's rating
    board, pcb = _work_tree(tmp_path_factory, "workcp", "work/p7/kb3",
                            {"power": [{"net": "+3V3", "current_a": 1.0}]})
    cf, p = _run_found(pcb)
    assert cf == (board / "kicad" / "constraints.json").resolve()
    [v] = [v for v in p["violations"] if v["kind"] == "undersized_track"]
    assert v["load_source"] == "+3V3 power entry (L1 output)"
    assert "no declared load" not in v["msg"]


def test_route_copy_finds_the_boards_low_load(tmp_path_factory):
    # usb-buck kicad/route/auto: the board states 0.1 A - quiet, no screen hit
    board, pcb = _work_tree(tmp_path_factory, "routecp", "kicad/route/auto",
                            {"power": [{"net": "+3V3", "current_a": 0.1}]})
    cf, p = _run_found(pcb)
    assert cf == (board / "kicad" / "constraints.json").resolve()
    assert p["violations"] == []


def test_walk_stops_at_the_board_folder(tmp_path_factory):
    # a file above the board folder belongs to something else
    from lib import checklib
    root = tmp_path_factory.mktemp("walkstop")
    (root / "constraints.json").write_text("{}", encoding="utf-8")
    board = root / "B"
    (board / "state_snapshots").mkdir(parents=True)
    (board / "work" / "p1").mkdir(parents=True)
    pcb = board / "work" / "p1" / "b.kicad_pcb"
    pcb.write_text("", encoding="utf-8")
    assert checklib.find_constraints(pcb) is None


def test_snapshot_file_of_another_revision_is_a_mismatch(tmp_path_factory):
    # none of the file's power nets is on the copy: not judged, not screened
    _, pcb = _snapshot_tree(tmp_path_factory, "snapmis",
                            {"power": [{"net": "+5V_OLD", "current_a": 0.1}]})
    _, p = _run_found(pcb)
    assert p["violations"] == []
    assert p["constraints_missing_nets"] == ["+5V_OLD"]
    [m] = p["constraints_mismatch"]
    assert m["net"] == "/pwr/SWN" and m["from_part"] == "U1"
    assert any(s.startswith("constraints_mismatch:") for s in p["not_judged"])


def test_file_naming_one_missing_net_uses_the_rest(tmp_path_factory):
    # one stale entry no longer drops the file: +3V3 still sets the load
    p = _sw_run(tmp_path_factory, "swpartial", _buck_out(0.2),
                {"power": [{"net": "GHOST", "current_a": 2.0},
                           {"net": "+3V3", "current_a": 1.0}]})
    [v] = [v for v in p["violations"] if v["kind"] == "undersized_track"]
    assert v["load_source"] == "+3V3 power entry (L1 output)"
    assert p["constraints_missing_nets"] == ["GHOST"]
    assert "constraints_mismatch" not in p
    assert any(s.startswith("constraints_missing_net: power entry GHOST")
               for s in p["not_judged"])


def test_gate_passes_the_walked_up_file(tmp_path_factory, monkeypatch):
    import gate
    import verify_all
    board, pcb = _snapshot_tree(tmp_path_factory, "snapgate",
                                {"power": [{"net": "+3V3", "current_a": 0.1}]})
    seen = {}

    def fake(argv):
        seen["argv"] = argv
        return {"status": "pass", "checks": {}}, None
    monkeypatch.setattr(verify_all, "run", fake)
    gate.run_verify(pcb)
    i = seen["argv"].index("--constraints")
    assert Path(seen["argv"][i + 1]) == (board / "kicad" / "constraints.json").resolve()


# ---- per-load current: branch vias of a star (#676, #650) -------------------
# U1 feeds a 2 mm F.Cu trunk (x=10, y 2..8); three single vias 3 mm apart each
# drop to B.Cu and a 0.8 mm strip to one load. 3 A rail, three 1 A loads.

def _star(sense_fn: str = "") -> str:
    out = """  (segment (start 2 5) (end 10 5) (width 2.0) (layer "F.Cu") (net "PWR"))
  (segment (start 10 2) (end 10 8) (width 2.0) (layer "F.Cu") (net "PWR"))
  (footprint "t:U" (at 2 5)
    (layer "F.Cu")
    (property "Reference" "U1" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "PWR")))
"""
    for i, y in enumerate((2, 5, 8), start=2):
        fn = f'(pinfunction "{sense_fn}")' if sense_fn and i == 3 else ""
        out += f"""  (via (at 10 {y}) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))
  (segment (start 10 {y}) (end 14 {y}) (width 0.8) (layer "B.Cu") (net "PWR"))
  (footprint "t:U" (at 14.5 {y})
    (layer "B.Cu")
    (property "Reference" "U{i}" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "B.Cu") (net "PWR") {fn}))
"""
    return out


STAR = {"net": "PWR", "current_a": 3.0, "via_amps": 1.0}


def test_star_branch_vias_carry_their_own_load(tmp_path_factory):
    bg = _board(tmp_path_factory, "star", _star())
    vs, _ = check_current.check_net(bg, STAR)
    assert len(_kinds(vs, "insufficient_transition_vias")) == 3   # 3 A, no loads
    loads = dict(STAR, loads={"U2": 1.0, "U3": 1.0, "U4": 1.0})
    vs, facts = check_current.check_net(bg, loads)
    assert _kinds(vs, "insufficient_transition_vias") == []
    assert [b["current_a"] for b in facts["leaf_branches"]
            if b["kind"] == "insufficient_transition_vias"] == [1.0] * 3
    # 1 A through each via: 0.5 A/via needs two, so they still fail at 1 A
    vs, _ = check_current.check_net(bg, dict(loads, via_amps=0.5))
    assert [v["required"] for v in _kinds(vs, "insufficient_transition_vias")] \
        == [2, 2, 2]


def test_declared_via_amps_is_held_to_the_barrel(tmp_path_factory):
    """A power entry may not say one small via carries the whole rail: a
    mains board declared 6 A per via and passed with a single 0.3 mm one."""
    bg = _board(tmp_path_factory, "viaceiling", _star())
    one = check_current.barrel_amps(0.3, check_current.PLATING_MM, 10.0)
    assert 0.5 < one < 3.0

    def run(**kw):
        return _kinds(_run_cli(bg, [dict(STAR, **kw)])["violations"],
                      "insufficient_transition_vias")
    high = run(via_amps=6.0)
    assert [v["required"] for v in high] == [math.ceil(3.0 / one)] * 3
    assert all(v["severity"] == "error" for v in high)
    assert all("declared via_amps 6 is more than" in v["msg"] for v in high)
    # the default and anything below the barrel are judged as declared
    for amps in (0.5, 0.6):
        found = run(via_amps=amps)
        assert [v["required"] for v in found] == [math.ceil(3.0 / amps)] * 3
        assert all(f"(>= 1 via per {amps} A)" in v["msg"] for v in found)
    # a bigger drill carries more: 3 A passes through a 1.2 mm barrel
    big = _board(tmp_path_factory, "viaceilingbig",
                 _star().replace("(size 0.6) (drill 0.3)",
                                 "(size 1.8) (drill 1.2)"))
    assert _kinds(_run_cli(big, [dict(STAR, via_amps=6.0)])["violations"],
                  "insufficient_transition_vias") == []


def test_the_barrel_never_lowers_the_default():
    via = type("V", (), {"drill": 0.1})()
    slot = type("P", (), {"drill": (0.3, 2.0)})()
    amps = check_current.group_via_amps
    assert check_current.barrel_amps(0.1, 0.02, 10.0) < 0.5
    assert amps([via], 6.0, 10.0, 0.02) == 0.5
    assert amps([via], 0.5, 10.0, 0.02) == 0.5
    assert amps([via], 6.0, 10.0, None) == 6.0
    # a slot's wall is its two round ends plus its two straight sides
    wall = (math.pi * 0.3 + 2 * 1.7) / math.pi
    assert amps([slot], 6.0, 10.0, 0.02) == pytest.approx(
        check_current.barrel_amps(wall, 0.02, 10.0))


def _hop(vias):
    """U1 on F.Cu to U2 on B.Cu, 3 mm of track each way, through `vias`:
    (x, y, drill) each."""
    seg = ('  (segment (start {} 5) (end {} 5) (width 3) (layer "{}") '
           '(net "PWR"))\n')
    return (_fp("U1", 0, 0, _spad(1, 2, 5, "PWR"))
            + _fp("U2", 0, 0, _spad(1, 18, 5, "PWR").replace("F.Cu", "B.Cu"))
            + seg.format(2, 10, "F.Cu") + seg.format(10, 18, "B.Cu")
            + "".join(_drilled(*v) for v in vias))


def _drilled(x, y, drill):
    return (f'  (via (at {x} {y}) (size {drill + 0.4:.1f}) (drill {drill}) '
            f'(layers "F.Cu" "B.Cu") (net "PWR"))\n')


@pytest.mark.parametrize("vias,amps,short", [
    ([(10, 5, 1.2)], 3.0, False),
    ([(10, 5, 1.2), (11.4, 5, 0.3)], 3.0, False),   # one more cannot hurt
    ([(10, 5, 0.3), (11, 5, 0.3)], 3.0, True),
])
def test_a_small_via_beside_a_big_one_never_lowers_the_group(
        tmp_path_factory, vias, amps, short):
    bg = _board(tmp_path_factory, f"mixed{len(vias)}{short}", _hop(vias))
    found = _kinds(_run_cli(bg, [{"net": "PWR", "current_a": amps,
                                  "via_amps": 3.0}])["violations"],
                   "insufficient_transition_vias")
    assert bool(found) is short


def test_a_group_is_rated_at_what_its_vias_carry_together():
    def vias(*drills):
        return [type("V", (), {"drill": d})() for d in drills]
    amps, one = check_current.group_via_amps, check_current.barrel_amps
    small, big = one(0.3, 0.02, 10.0), one(0.8, 0.02, 10.0)
    assert 2 * amps(vias(0.3, 0.8), 9.0, 10.0, 0.02) == \
        pytest.approx(small + big)
    # the declared figure still caps each of them
    assert 2 * amps(vias(0.3, 0.8), 1.5, 10.0, 0.02) == \
        pytest.approx(small + 1.5)
    # no drill on file: the default, not the declared figure
    assert amps(vias(0.0), 9.0, 10.0, 0.02) == 0.5


@pytest.mark.parametrize("load", [2.5, 0.9])
def test_a_cluster_short_by_its_barrels_lends_no_vias(
        tmp_path_factory, load):
    """One via in U2's pad, three behind 0.15 mm of track. At the declared
    1.2 A the three carry the 3.3 A rail and only the one is short. Rated at
    their barrels the three are short as well, and must not then be added to
    the one: the ceiling may not take an error away."""
    back = lambda ref, y: _fp(ref, 0, 0, _spad(1, 7, y, "PWR").replace(
        "F.Cu", "B.Cu"))
    body = (_fill("PWR", [(0, 0), (20, 0), (20, 10), (0, 10)], "B.Cu")
            + _fp("U1", 0, 0, _spad(1, 2, 5, "PWR"))
            + _fp("U2", 0, 0, _spad(1, 16.5, 5, "PWR", size="1 1"))
            + back("U3", 2) + back("U4", 8)
            + "".join(_drilled(*v, 0.3) for v in [
                (1.6, 4.6), (2.4, 4.6), (1.6, 5.4), (2.4, 5.4), (16.5, 5),
                (12.7, 5), (13.5, 5), (14.3, 5)])
            + _seg(12.7, 5, 16.5, 5, "PWR", 0.15))
    bg = _board4(tmp_path_factory, "lend", body)
    entry = {"net": "PWR", "current_a": 3.3, "via_amps": 1.2, "source": "U1",
             "plane_fed": True, "loads": {"U2": load}}
    one = check_current.barrel_amps(0.3, check_current.PLATING_MM, 10.0)
    assert 3 * one < 3.3 < 3 * 1.2 and one < 2.5 < 4 * one

    def short(*plating):
        vs, _ = check_current.check_net(bg, entry, None, *plating)
        return [v["pos"][0] for v in
                _kinds(vs, "insufficient_transition_vias")
                if v["severity"] == "error" and v["pos"][0] > 10]
    declared, held = short(), short(check_current.PLATING_MM)
    assert (16.5 in declared) is (load > one)
    assert set(declared) <= set(held)
    assert (16.5 in held) is (load > one)


def test_a_cluster_short_by_its_barrels_leaves_the_tracks_alone(
        tmp_path_factory):
    """Three vias carry the 3.3 A rail at the declared 1.2 A, not at their
    barrels, and lead to C2 over two thin parallel tracks. Neither track is a
    bridge, so both are reported at the budget. The cluster now short must not
    have them judged again as C2's branch, which drops them."""
    seg = lambda y, x0, w, layer, x1: _seg(x0, y, x1, y, "PWR", w, layer)
    body = (seg(5, 2, 3.0, "F.Cu", 10) + seg(5, 8.4, 3.0, "B.Cu", 10)
            + seg(5, 10, 0.15, "B.Cu", 20) + seg(5.6, 10, 0.15, "B.Cu", 20)
            + "".join(_drilled(x, 5, 0.3) for x in (8.4, 9.2, 10))
            + _part("U1", 2, 5, "F.Cu") + _part("U2", 3.5, 5, "F.Cu")
            + _part("C2", 20, 5, "B.Cu"))
    bg = _board(tmp_path_factory, "alone", body)
    entry = {"net": "PWR", "current_a": 3.3, "via_amps": 1.2, "source": "U1",
             "plane_fed": True}

    def thin(*plating):
        vs, _ = check_current.check_net(bg, entry, None, *plating)
        return {tuple(v["pos"]) for v in _kinds(vs, "undersized_track")}
    declared = thin()
    assert declared and declared <= thin(check_current.PLATING_MM)


def _barrel(dt_c: float = 10.0) -> float:
    return check_current.barrel_amps(0.3, check_current.PLATING_MM, dt_c)


def test_the_barrel_is_rated_at_the_entrys_own_rise(tmp_path_factory):
    bg = _board(tmp_path_factory, "barreldt", _star())
    assert _barrel(10.0) < 1.3 < _barrel(20.0)

    def short(dt_c):
        return _kinds(_run_cli(bg, [dict(
            STAR, current_a=1.3, via_amps=6.0, dt_c=dt_c)])["violations"],
            "insufficient_transition_vias")
    assert [v["required"] for v in short(10)] == [2, 2, 2]
    assert short(20) == []


def test_a_bounded_branch_is_held_to_the_barrel(tmp_path_factory):
    """Each load is under the declared 6 A but over what its via carries."""
    bg = _board(tmp_path_factory, "barrelleaf", _star())
    load = round(_barrel() + 0.2, 2)
    found = _kinds(_run_cli(bg, [dict(
        STAR, current_a=4.0, via_amps=6.0,
        loads={"U2": load, "U3": load, "U4": 0.5})])["violations"],
        "insufficient_transition_vias")
    assert [(v["pos"], v["required"], v["leaf_loads"]) for v in found] == [
        ([10.0, 2.0], 2, ["U2"]), ([10.0, 5.0], 2, ["U3"])]


def test_plane_fed_stubs_are_held_to_the_barrel(stub_bg):
    """The load's stub (1.5 A) and the source's (3 A) both pass at the
    declared 6 A; one 0.3 mm via carries neither."""
    entry = dict(STUB_ENTRY, current_a=3.0, via_amps=6.0, loads={"U2": 1.5})
    vs, _ = check_current.check_net(stub_bg, entry, None,
                                    check_current.PLATING_MM)
    found = _kinds(vs, "insufficient_transition_vias")
    assert {(v["pos"][0], v["severity"], v["required"],
             bool(v.get("source_stub"))) for v in found} == {
        (12.0, "error", 2, False),
        (2.0, "error", math.ceil(3.0 / _barrel()), True)}


def _cap_star() -> str:
    """J1 feeds a trunk; one 0.3 mm via each drops to C2, U3 and U4."""
    val = '"Reference" "C2" (at 0 0 0))'
    body = (_part("J1", 2, 5) + _seg(2, 5, 10, 5, "PWR", 3.0, "F.Cu")
            + _seg(10, 2, 10, 8, "PWR", 2.5, "F.Cu"))
    for ref, y in (("C2", 2), ("U3", 5), ("U4", 8)):
        body += (_drilled(10, y, 0.3) + _seg(10, y, 14, y, "PWR", 2.9, "B.Cu")
                 + _part(ref, 14.5, y, "B.Cu"))
    return body.replace(
        val, val + '\n    (property "Value" "22uF 25V X5R" (at 0 0 0))')


def _ripple_cons(iout_a: float) -> dict:
    # at half duty the input capacitors carry half the output current
    return {"blocks": [{"topology": "class-d-amp", "block": "B1", "name": "t",
                        "operating_point": {"bus_net": "PWR",
                                            "iout_a": iout_a, "duty": 0.5}}]}


@pytest.mark.parametrize("budget,via_amps,loads", [
    # 4 A of ripple is over the declared 3 A too. J1, U3 and U4 draw 1.0 A,
    # which the barrel carries: that smaller sum must not let C2's via off
    (3.0, 3.0, {"J1": 0.4, "U3": 0.3, "U4": 0.3}),
    # the budget fits the barrel and the ripple fits the declared 6 A
    (1.0, 6.0, None),
])
def test_a_capacitor_branch_is_held_to_the_barrel_at_its_ripple(
        tmp_path_factory, budget, via_amps, loads):
    bg = _board(tmp_path_factory, f"barrelcap{via_amps:g}", _cap_star())
    entry = {"net": "PWR", "current_a": budget, "via_amps": via_amps,
             "source": "J1"}
    if loads:
        entry["loads"] = loads
        assert sum(loads.values()) < _barrel()

    def short(*plating):
        vs, _ = check_current.check_net(bg, entry, _ripple_cons(8.0), *plating)
        return [(v["pos"], v["severity"], v["required"], v["refs"])
                for v in _kinds(vs, "insufficient_transition_vias")]
    declared, held = short(), short(check_current.PLATING_MM)
    assert held == [([10.0, 2.0], "error", math.ceil(4.0 / _barrel()), ["C2"])]
    assert bool(declared) is (4.0 > via_amps)


def test_tracks_behind_a_capacitors_vias_are_judged_at_its_ripple(
        tmp_path_factory):
    """Three vias at 1.2 A meet the 3 A budget but not C2's 4 A of ripple, so
    a thin track behind them is judged at the ripple, with the ceiling as
    without it. The one tested ends beside C2's pad: a second track that
    reaches the pad is let off by the DC grid, on another path."""
    val = '"Reference" "C2" (at 0 0 0))'
    body = _part("J1", 2, 5) + _seg(2, 5, 10, 5, "PWR", 3.0, "F.Cu")
    for x in (8.4, 9.2, 10):
        body += _drilled(x, 5, 0.3)
    body += (_seg(8.4, 5, 10, 5, "PWR", 3.0, "B.Cu")
             + _seg(10, 5, 18, 5, "PWR", 0.15, "B.Cu")
             + _seg(10, 5.6, 18, 5.6, "PWR", 0.15, "B.Cu")
             + _part("C2", 18, 5, "B.Cu"))
    bg = _board(tmp_path_factory, "barrelripple", body.replace(
        val, val + '\n    (property "Value" "22uF 25V X5R" (at 0 0 0))'))
    entry = {"net": "PWR", "current_a": 3.0, "via_amps": 1.2, "source": "J1"}

    def asked(cons, *plating):
        vs, _ = check_current.check_net(bg, entry, cons, *plating)
        return {tuple(v["pos"]): v["required_mm"]
                for v in _kinds(vs, "undersized_track") if v["layer"] == "B.Cu"}
    at = (14.0, 5.6)
    held = asked(_ripple_cons(8.0), check_current.PLATING_MM)
    assert held[at] == asked(_ripple_cons(8.0))[at]
    assert held[at] > asked(_ripple_cons(2.0), check_current.PLATING_MM)[at]


@pytest.mark.parametrize("key,value,cited", [
    ("loads", {"U2": "x"}, "loads.U2 must be"), ("loads", {"U2": None}, "loads.U2 must be"),
    ("loads", {"U2": -1}, "loads.U2 must be"),
    ("overrides", [{"near": [1, 1], "radius_mm": 1, "current_a": "x"}],
     "overrides[0].current_a must be"),
    ("overrides", [{"near": [1, 1], "radius_mm": 1, "current_a": 1.0},
                   {"near": [1, 1], "radius_mm": 1, "current_a": -1}],
     "overrides[1].current_a must be"),
    ("loads", ["U2"], "loads must map"),
    ("overrides", {"near": [1, 1]}, "overrides must be a list"),
    ("overrides", ["x"], "overrides must be a list"),
    ("current_a", -1, "current_a must be")])
def test_a_bad_load_or_override_is_refused_by_name(
        tmp_path_factory, key, value, cited):
    bg = _board(tmp_path_factory, "badload", _hop([(10, 5, 0.3)]))
    with pytest.raises(check_current.CheckError) as e:
        check_current.check_net(bg, {"net": "PWR", "current_a": 3.0,
                                     key: value})
    assert "'PWR': " in str(e.value) and cited in str(e.value)


@pytest.mark.parametrize("key,value", [
    ("current_a", None), ("current_a", "x"), ("dt_c", None),
    ("dt_c", math.inf), ("dt_c", math.nan), ("via_amps", "abc"),
    ("via_amps", [6]), ("via_amps", math.inf), ("via_amps", 0),
    ("via_amps", -1)])
def test_a_bad_number_in_a_power_entry_is_refused_by_name(
        tmp_path_factory, key, value):
    bg = _board(tmp_path_factory, "badnumber", _hop([(10, 5, 0.3)]))
    with pytest.raises(check_current.CheckError, match=key):
        check_current.check_net(bg, {"net": "PWR", "current_a": 3.0,
                                     key: value})


def test_kelvin_sense_tap_via_carries_nothing(tmp_path_factory):
    bg = _board(tmp_path_factory, "kelvin", _star("SENSE+"))
    vs, _ = check_current.check_net(bg, dict(STAR, loads={"U2": 1.0, "U4": 1.0}))
    assert _kinds(vs, "insufficient_transition_vias") == []
    vs, _ = check_current.check_net(bg, STAR)    # U2/U4 undeclared: only U3 free
    assert len(_kinds(vs, "insufficient_transition_vias")) == 2


def test_declared_load_does_not_hide_the_real_path(tmp_path_factory):
    """Negative: the source's own side stays judged at the budget."""
    bg = _board(tmp_path_factory, "starneg", _star())
    vs, _ = check_current.check_net(
        bg, dict(STAR, loads={"U2": 3.0, "U3": 1.0, "U4": 1.0}))
    assert len(_kinds(vs, "insufficient_transition_vias")) == 1


# ---- source inference: branches of an undeclared rail (#699) ----------------
# The star again, fed from a connector: three branch vias, one undeclared load
# each. Each via carries its own load, not the 3 A rail, and nothing says how
# much that is: unjudged, in the facts, not a failure at the budget.

def _part(ref: str, x: float, y: float, layer: str = "F.Cu",
          fns: tuple = ("",), net: str = "PWR") -> str:
    pads = ""
    for i, fn in enumerate(fns, start=1):
        pf = f'(pinfunction "{fn}")' if fn else ""
        pads += (f'    (pad "{i}" smd rect (at {(i - 1) * 0.6} 0) (size 0.5 1) '
                 f'(layers "{layer}") (net "{net}") {pf})\n')
    return (f'  (footprint "t:{ref[0]}" (at {x} {y})\n    (layer "{layer}")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0))\n{pads}  )\n')


def _fed_star() -> str:
    return _star().replace('"t:U" (at 2 5)', '"t:J" (at 2 5)', 1) \
        .replace('"Reference" "U1"', '"Reference" "J1"', 1)


def _unjudged(facts, kind):
    return [u for u in facts.get("unjudged", []) if u["kind"] == kind]


def test_branch_via_past_the_source_is_unjudged(tmp_path_factory):
    bg = _board(tmp_path_factory, "fedstar", _fed_star())
    vs, facts = check_current.check_net(bg, STAR)
    assert _kinds(vs, "insufficient_transition_vias") == []
    taps = _unjudged(facts, "insufficient_transition_vias")
    assert [u["refs"] for u in taps] == [["U2"], ["U3"], ["U4"]]
    assert [u["pos"] for u in taps] == [[10.0, 2.0], [10.0, 5.0], [10.0, 8.0]]


def test_entry_source_names_the_source(tmp_path_factory):
    """U1 is a one-pad part power_parts would not pick: the entry names it,
    as a ref or a list of refs."""
    bg = _board(tmp_path_factory, "namedstar", _star())
    for source in ("U1", ["U1"]):
        vs, facts = check_current.check_net(bg, dict(STAR, source=source))
        assert _kinds(vs, "insufficient_transition_vias") == []
        assert len(_unjudged(facts, "insufficient_transition_vias")) == 3


def test_entry_source_not_on_the_net_is_an_error(tmp_path_factory):
    bg = _board(tmp_path_factory, "badsource", _star())
    with pytest.raises(check_current.CheckError, match="U99"):
        check_current.check_net(bg, dict(STAR, source="U99"))


def test_no_source_found_keeps_the_budget(tmp_path_factory):
    """Nothing on the star looks like a source: every via stays judged."""
    bg = _board(tmp_path_factory, "nosource", _star())
    vs, facts = check_current.check_net(bg, STAR)
    assert len(_kinds(vs, "insufficient_transition_vias")) == 3
    assert "unjudged" not in facts


def test_source_past_the_via_keeps_its_budget(tmp_path_factory):
    """The source hangs off U2's via: that via carries the whole rail to U1,
    U3 and U4, while U3's and U4's stay branches."""
    bg = _board(tmp_path_factory, "srcbranch", _star())
    vs, facts = check_current.check_net(bg, dict(STAR, source="U2"))
    [v] = _kinds(vs, "insufficient_transition_vias")
    assert v["pos"] == [10.0, 2.0] and v["required"] == 3
    assert [u["refs"] for u in _unjudged(
        facts, "insufficient_transition_vias")] == [["U3"], ["U4"]]


def test_undersized_trunk_via_between_source_and_loads_warns(tmp_path_factory):
    """Known answer, the escape to guard: one via between the connector and
    every load on the rail is the trunk, not a branch."""
    body = ('  (segment (start 2 5) (end 10 5) (width 2.0) (layer "F.Cu") (net "PWR"))\n'
            '  (via (at 10 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))\n'
            '  (segment (start 10 5) (end 16 5) (width 2.0) (layer "B.Cu") (net "PWR"))\n'
            '  (segment (start 16 2) (end 16 8) (width 2.0) (layer "B.Cu") (net "PWR"))\n'
            + _part("J1", 2, 5))
    for ref, y in (("U2", 2), ("U3", 5), ("U4", 8)):
        body += _part(ref, 16, y, "B.Cu")
    bg = _board(tmp_path_factory, "trunkvia", body)
    vs, facts = check_current.check_net(bg, STAR)
    [v] = _kinds(vs, "insufficient_transition_vias")
    assert v["required"] == 3 and v["severity"] == "error"
    assert "unjudged" not in facts


def test_undersized_trunk_track_between_source_and_loads_warns(tmp_path_factory):
    """Same for a thin track, plane-fed or not: it stays at the budget."""
    body = ('  (segment (start 2 5) (end 10 5) (width 0.2) (layer "F.Cu") (net "PWR"))\n'
            '  (segment (start 10 2) (end 10 8) (width 2.0) (layer "F.Cu") (net "PWR"))\n'
            + _part("J1", 2, 5))
    for ref, y in (("U2", 2), ("U3", 5), ("U4", 8)):
        body += _part(ref, 10, y)
    bg = _board(tmp_path_factory, "trunktrack", body)
    vs, facts = check_current.check_net(bg, STAR)
    [v] = _kinds(vs, "undersized_track")
    assert v["current_a"] == 3.0 and v["bridge"] is True
    assert "unjudged" not in facts


def test_two_loads_each_side_of_a_split_stay_judged(tmp_path_factory):
    """A branch holding half the rail's loads may carry most of its current:
    only a minority side leaves the budget."""
    body = ('  (segment (start 2 5) (end 10 5) (width 2.0) (layer "F.Cu") (net "PWR"))\n'
            '  (via (at 10 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))\n'
            '  (segment (start 10 5) (end 14 5) (width 2.0) (layer "B.Cu") (net "PWR"))\n'
            + _part("J1", 2, 5) + _part("U2", 6, 5) + _part("U3", 14, 5, "B.Cu"))
    bg = _board(tmp_path_factory, "halfsplit", body)
    vs, facts = check_current.check_net(bg, STAR)
    assert len(_kinds(vs, "insufficient_transition_vias")) == 1
    assert "unjudged" not in facts


def test_branch_to_a_multipad_ic_stays_judged(tmp_path_factory):
    """power_parts picks an IC with two pads on the rail as a power part (an
    amplifier's PVDD, a regulator's VIN): not a tap to wave through."""
    amp = _part("U2", 14.5, 2, "B.Cu", ("", ""))
    body = re.sub(r'\(footprint "t:U" \(at 14\.5 2\).*?\(net "PWR"\) \)\)\n',
                  lambda _m: amp, _fed_star(), count=1, flags=re.S)
    assert '"2" smd' in body
    bg = _board(tmp_path_factory, "amptap", body)
    vs, facts = check_current.check_net(bg, STAR)
    [v] = _kinds(vs, "insufficient_transition_vias")
    assert v["pos"] == [10.0, 2.0]
    assert [u["refs"] for u in _unjudged(
        facts, "insufficient_transition_vias")] == [["U3"], ["U4"]]


def _tap_with_second_pad(net: str, fn: str = "") -> str:
    """The first tap, U2, with one more pad on another net."""
    pf = f'(pinfunction "{fn}")' if fn else ""
    return _fed_star().replace(
        '"Reference" "U2" (at 0 0 0))\n',
        '"Reference" "U2" (at 0 0 0))\n'
        f'    (pad "2" smd rect (at 0 2) (size 1 1) (layers "B.Cu") '
        f'(net "{net}") {pf})\n', 1)


def test_rectifier_past_a_via_stays_judged(tmp_path_factory):
    """Lumina's V48_RTN: power_parts picks U1, but bridge D2 is what feeds the
    rail, so the via to it carries the rail and is no branch. Nor is a
    transformer winding."""
    for ref in ("D2", "T2"):
        body = _fed_star().replace('"Reference" "U2"', f'"Reference" "{ref}"', 1)
        bg = _board(tmp_path_factory, f"tap{ref}", body)
        vs, facts = check_current.check_net(bg, STAR)
        [v] = _kinds(vs, "insufficient_transition_vias")
        assert v["pos"] == [10.0, 2.0]
        assert [u["refs"] for u in _unjudged(
            facts, "insufficient_transition_vias")] == [["U3"], ["U4"]]


def test_switcher_input_past_a_via_stays_judged(tmp_path_factory):
    """A buck's VIN is the rail's power going on (lumina V48_RAW to U20, whose
    pins have no names): known by its switch pin, or by an inductor on its
    switch net."""
    choke = _part("L9", 16, 8, "B.Cu", net="/rails/BUCK5_LX")
    for name, body in (("lxnet", _tap_with_second_pad("/rails/BUCK5_LX") + choke),
                       ("swpin", _tap_with_second_pad("N1", "SW"))):
        bg = _board(tmp_path_factory, name, body)
        vs, facts = check_current.check_net(bg, STAR)
        [v] = _kinds(vs, "insufficient_transition_vias")
        assert v["pos"] == [10.0, 2.0], name
        assert [u["refs"] for u in _unjudged(
            facts, "insufficient_transition_vias")] == [["U3"], ["U4"]], name


def test_bulk_cap_tap_is_judged_by_ripple_not_budget(tmp_path_factory):
    """A capacitor's tap is a branch on any rail (#798, once #699 and PR 793's
    10 uF rule): no converter on the rail, it stays unjudged, plane or not."""
    def positions(vs):
        return [v["pos"] for v in _kinds(vs, "insufficient_transition_vias")]
    for value in ("22uF 25V X5R 1206", "10uF", "100nF 50V X7R"):
        bg = _board(tmp_path_factory, "captap", _cap_tap(value))
        vs, facts = check_current.check_net(bg, STAR)
        assert [10.0, 2.0] not in positions(vs), value
        assert ["C2"] in [u["refs"] for u in facts["unjudged"]], value
    bg = _board(tmp_path_factory, "bulkplane", _cap_tap("22uF") + """  (zone (net "PWR") (layer "B.Cu")
    (filled_polygon (layer "B.Cu")
      (pts (xy 40 40) (xy 50 40) (xy 50 50) (xy 40 50))))
""")
    vs, facts = check_current.check_net(bg, dict(STAR, plane_fed=True))
    assert [10.0, 2.0] not in positions(vs)
    assert ["C2"] in [u["refs"] for u in facts["unjudged"]]


def test_button_net_named_sw_is_still_a_branch(tmp_path_factory):
    """Core's GPIO expander U17 has a pad on /ENC_SW: an encoder's switch, no
    inductor, no switcher. The tap stays a branch."""
    bg = _board(tmp_path_factory, "buttontap", _tap_with_second_pad("/ENC_SW"))
    vs, facts = check_current.check_net(bg, STAR)
    assert _kinds(vs, "insufficient_transition_vias") == []
    assert len(_unjudged(facts, "insufficient_transition_vias")) == 3


def test_regulator_output_pin_counts_as_a_source(tmp_path_factory):
    """An LDO's single VOUT pad past the via, a two-VDD MCU on the near side:
    the via is the trunk even though only the MCU is in power_parts."""
    body = ('  (segment (start 2 5) (end 10 5) (width 2.0) (layer "F.Cu") (net "PWR"))\n'
            '  (via (at 10 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))\n'
            '  (segment (start 10 5) (end 14 5) (width 2.0) (layer "B.Cu") (net "PWR"))\n'
            + _part("U1", 2, 5, "F.Cu", ("VDD", "VDD"))
            + _part("U2", 4, 3, "F.Cu") + _part("U3", 6, 3, "F.Cu")
            + _part("U4", 8, 3, "F.Cu")
            + _part("U5", 14, 5, "B.Cu", ("VOUT",)))
    body = body.replace('(at 4 3)', '(at 4 5)').replace('(at 6 3)', '(at 6 5)') \
        .replace('(at 8 3)', '(at 8 5)')
    bg = _board(tmp_path_factory, "ldopin", body)
    vs, facts = check_current.check_net(bg, STAR)
    assert len(_kinds(vs, "insufficient_transition_vias")) == 1
    assert "unjudged" not in facts


def test_declared_load_past_the_via_keeps_its_verdict(tmp_path_factory):
    """A declared load is known: the via fails at it, it is not unjudged."""
    bg = _board(tmp_path_factory, "fedload", _fed_star())
    vs, facts = check_current.check_net(
        bg, dict(STAR, loads={"U2": 3.0}))
    [v] = _kinds(vs, "insufficient_transition_vias")
    assert v["pos"] == [10.0, 2.0] and v["required"] == 3
    assert [u["refs"] for u in _unjudged(
        facts, "insufficient_transition_vias")] == [["U3"], ["U4"]]


def test_override_region_stays_judged(tmp_path_factory):
    """A declared per-region current is a declaration: it is enforced."""
    bg = _board(tmp_path_factory, "fedov", _fed_star())
    vs, facts = check_current.check_net(bg, dict(STAR, overrides=[
        {"near": [10, 2], "radius_mm": 0.5, "current_a": 2.0}]))
    [v] = _kinds(vs, "insufficient_transition_vias")
    assert v["pos"] == [10.0, 2.0] and v["required"] == 2
    assert len(_unjudged(facts, "insufficient_transition_vias")) == 2


def test_derived_entry_is_not_inferred(tmp_path_factory):
    """The return screen has no source: it stays as it was."""
    bg = _board(tmp_path_factory, "fedret", _fed_star())
    vs, facts = check_current.check_net(bg, dict(STAR, derived=True))
    assert len(_kinds(vs, "insufficient_transition_vias")) == 3
    assert "unjudged" not in facts


def test_via_with_a_parallel_path_stays_judged(tmp_path_factory):
    """A second via joins the same two strips: cutting one leaves the other,
    so neither is a branch's only way in."""
    body = _fed_star() + (
        '  (via (at 13 2) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))\n'
        '  (segment (start 10 2) (end 13 2) (width 2.0) (layer "F.Cu") (net "PWR"))\n')
    bg = _board(tmp_path_factory, "fedloop", body)
    vs, facts = check_current.check_net(bg, STAR)
    assert {tuple(v["pos"]) for v in _kinds(vs, "insufficient_transition_vias")} \
        == {(10.0, 2.0), (13.0, 2.0)}
    assert [u["refs"] for u in _unjudged(
        facts, "insufficient_transition_vias")] == [["U3"], ["U4"]]


def test_thin_branch_track_off_a_plane_is_unjudged(tmp_path_factory):
    """The hifi core shape: a plane, a via up, a thin track to one part."""
    body = _TAP + _tap_part("U2", "MCU", "t:QFN")
    for ref, x in (("J1", 15), ("U3", 12), ("U4", 18)):
        body += _part(ref, x, 2, "B.Cu")
    bg = _board(tmp_path_factory, "plane", body)
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    assert _kinds(vs, "undersized_track") == []
    [tap] = _unjudged(facts, "undersized_track")
    assert tap["refs"] == ["U2"] and tap["layer"] == "F.Cu"
    assert _kinds(vs, "insufficient_transition_vias") == []
    assert [u["refs"] for u in _unjudged(
        facts, "insufficient_transition_vias")] == [["U2"]]


def test_neck_to_a_branch_is_unjudged(tmp_path_factory):
    """A pour neck with only an undeclared minority load past it."""
    body = (_LEAF + _leaf_part("U5", "MCU", "t:QFN")
            + _part("J1", 2, 2) + _part("U2", 2, 8) + _part("U3", 5, 2))
    bg = _board(tmp_path_factory, "fedneck", body)
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    assert _kinds(vs, "pour_neckdown") == []
    assert _unjudged(facts, "pour_neckdown")
    assert all(u["refs"] == ["U5"] for u in _unjudged(facts, "pour_neckdown"))


def test_neck_to_every_load_keeps_the_budget(tmp_path_factory):
    """The neck between the source and the only load is the trunk."""
    body = (_LEAF + _leaf_part("U5", "MCU", "t:QFN") + _part("J1", 2, 2))
    bg = _board(tmp_path_factory, "trunkneck", body)
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    assert _kinds(vs, "pour_neckdown")
    assert "unjudged" not in facts


def test_thin_loop_past_a_branch_via_is_unjudged(tmp_path_factory):
    """Two thin tracks in parallel past a tap via: not bridges, but they carry
    no more than the branch does."""
    body = _TAP + _tap_part("U2", "MCU", "t:QFN") + (
        '  (segment (start 3 5) (end 5 7) (width 0.2) (layer "F.Cu") (net "PWR"))\n'
        '  (segment (start 5 7) (end 7.6 5) (width 0.2) (layer "F.Cu") (net "PWR"))\n')
    for ref, x in (("J1", 15), ("U3", 12), ("U4", 18)):
        body += _part(ref, x, 2, "B.Cu")
    bg = _board(tmp_path_factory, "planeloop", body)
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    assert _kinds(vs, "undersized_track") == []
    assert [u["refs"] for u in _unjudged(facts, "undersized_track")] \
        == [["U2"]] * 3


def test_core_branch_taps_are_unjudged():
    """Known answer: of core's 26 single-via findings at the 3V3 rail's 0.8 A,
    21 are branches and leave the warnings with their refs. The other five
    are plane-fed stubs (#828): the two at J3 and one each at U8 and U13 feed
    a part of unknown draw, so they are unjudged too; the one at 51.84, 212.31
    reaches no pad and carries nothing. No finding is left on the rail."""
    kicad = REPO / "pinned" / "core" / "kicad"
    cons = json.loads((kicad / "constraints.json").read_text(encoding="utf-8"))
    entry = next(e for e in cons["power"] if e["net"] == "+3V3")
    vs, facts = check_current.check_net(
        geom.load_board(kicad / "core.kicad_pcb"), entry)
    taps = _unjudged(facts, "insufficient_transition_vias")
    assert len(taps) == 25 and all(u["refs"] for u in taps)
    stubs = {tuple(u["pos"]): u["refs"] for u in taps
             if set(u["refs"]) & {"J3", "U8", "U13"}}
    assert stubs == {(50.137, 214.107): ["J3"], (60.437, 215.107): ["J3"],
                     (85.092, 189.466): ["U8"], (135.708, 153.672): ["U13"]}
    assert "L10" not in {r for u in taps for r in u["refs"]}
    assert vs == []
    empty = [b for b in facts["leaf_branches"] if b.get("stub")
             and b["kind"] == "insufficient_transition_vias"]
    assert empty == [{"kind": "insufficient_transition_vias",
                      "pos": [51.837, 212.307], "current_a": 0.0,
                      "loads": [], "stub": True}]
    assert {u["kind"] for u in facts["unjudged"]} == {
        "insufficient_transition_vias", "undersized_track"}


# ---- #798: a bulk or bus cap's via, at the ripple current it carries

def _cap_tap(value):
    """_fed_star with its far part U2 made a capacitor of this value."""
    return _fed_star().replace(
        '"Reference" "U2" (at 0 0 0))',
        f'"Reference" "C2" (at 0 0 0))\n    (property "Value" "{value}" '
        '(at 0 0 0))', 1)


def _at(vs, pos):
    return [v for v in _kinds(vs, "insufficient_transition_vias")
            if v["pos"] == list(pos)]


CORE_KICAD = REPO / "pinned" / "core" / "kicad"
C7_TAP = (90.987, 172.849)        # core: PVDD's one-via tap to C7, 10 uF


def _core_pvdd(pcb=CORE_KICAD / "core.kicad_pcb", current_a=None):
    """core's PVDD at the bus ripple of a class-D stage: 1.5 A at D = 0.5 is
    0.75 A RMS, so one via at 0.5 A falls short and two carry it."""
    cons = json.loads((CORE_KICAD / "constraints.json").read_text(
        encoding="utf-8"))
    cons["blocks"] = [{"topology": "class-d-amp", "block": "B1", "name": "t",
                       "operating_point": {"bus_net": "PVDD", "iout_a": 1.5,
                                           "duty": 0.5}}]
    entry = next(e for e in cons["power"] if e["net"] == "PVDD")
    if current_a is not None:
        entry = dict(entry, current_a=current_a)
    return check_current.check_net(geom.load_board(pcb), entry, cons=cons)


LUMINA = REPO / "tests" / "fixtures" / "stages" / "lumina_carrier"
C52_TAPS = ((31.75, 118.0), (34.65, 118.8))


def _lumina_12v(pcb=LUMINA / "routed.kicad_pcb"):
    cons = json.loads((LUMINA / "constraints.json").read_text(encoding="utf-8"))
    entry = next(e for e in cons["power"] if e["net"] == "+12V")
    return check_current.check_net(geom.load_board(pcb), entry, cons=cons)


def test_lumina_output_caps_pass_at_their_ripple():
    """Known answer 1 (#798): lumina's vias to its buck's output caps C52/C53
    no longer fail. They carry the inductor's ripple, ~0.13 A RMS, not the
    rail's 2 A. The figure and what it comes from are in facts: 12 V from 57 V
    through 68 uH at 300 kHz."""
    vs, facts = _lumina_12v()
    for pos in C52_TAPS:
        assert not _at(vs, pos), pos
    rows = [r for r in facts["ripple_caps"]
            if r["kind"] == "insufficient_transition_vias"]
    assert sorted(r["pos"] for r in rows) == sorted(map(list, C52_TAPS))
    for row in rows:
        assert set(row["refs"]) == {"C52", "C53"}
        assert row["amps"] == pytest.approx(0.134, abs=0.001)
        term, = row["terms"]
        assert term["from"] == "U20"
        inputs = term["inputs"]
        assert (inputs["L_h"], inputs["fsw_hz"], inputs["vin_v"],
                inputs["vout_v"]) == (pytest.approx(68e-6), 300e3, 57.0, 12.0)
        assert "AN4067" in term["formula"]


def test_lumina_load_beside_c52_keeps_the_budget(tmp_path):
    """a777e's condition on known answer 1: a far side holding any DC load is
    not a capacitor branch. A resistor to ground next to C52 brings the budget
    finding back."""
    text = (LUMINA / "routed.kicad_pcb").read_text(encoding="utf-8")
    start = text.index('(property "Reference" "C53"')
    start = text.rindex("(footprint ", 0, start)
    end = text.index("\n\t(footprint ", start + 1)
    block = re.sub(r'\(uuid "[^"]*"\)', "", text[start:end])
    pcb = tmp_path / "routed.kicad_pcb"
    pcb.write_text(text[:start] + block.replace(
        '"Reference" "C53"', '"Reference" "R953"').replace(
        '"22uF', '"1k 0805 was22uF', 1) + text[start:], encoding="utf-8")
    vs, facts = _lumina_12v(pcb)
    found = [v for pos in C52_TAPS for v in _at(vs, pos)]
    assert found and all("ripple" not in v["msg"] and "2.00 A" in v["msg"]
                         for v in found)
    assert not facts.get("ripple_caps")


def test_ripple_finding_shows_its_inputs():
    """a777e's condition 2: a reader of a finding can check the number."""
    vs, _ = _core_pvdd()
    msg = _at(vs, C7_TAP)[0]["msg"]
    assert "iout_a=1.5" in msg and "duty=0.5" in msg and "AN4067" in msg
    assert _at(vs, C7_TAP)[0]["ripple"]["terms"][0]["inputs"] == {
        "iout_a": 1.5, "duty": 0.5}


def test_core_c7_tap_fails_at_its_ripple():
    """Known answer 2 (#798), first half: hifi core's C7 on a 1-via tap, with
    a ripple figure one via can't carry, fails as an error, though PVDD is
    plane-fed."""
    vs, facts = _core_pvdd()
    found = _at(vs, C7_TAP)
    assert found and found[0]["severity"] == "error"
    assert found[0]["refs"] == ["C7"]
    assert "0.75 A" in found[0]["msg"] and "ripple" in found[0]["msg"]
    assert list(C7_TAP) not in [u["pos"] for u in facts.get("unjudged", [])]


def test_core_c7_with_vias_that_carry_it_passes(tmp_path):
    """Known answer 2 (#798), second half: the same cap and figure, with a
    second via on the tap that overlaps the first on both layers."""
    text = (CORE_KICAD / "core.kicad_pcb").read_text(encoding="utf-8")
    start = re.search(r"\(via\s+\(at 90\.987 172\.849\)", text).start()
    end = text.index("\n\t)", start) + 3
    via = text[start:end]
    second = re.sub(r'\s*\(uuid "[^"]*"\)', "", via).replace(
        "(at 90.987 172.849)", "(at 91.287 172.849)")
    pcb = tmp_path / "core.kicad_pcb"
    pcb.write_text(text[:end] + "\n\t" + second + text[end:], encoding="utf-8")
    vs, facts = _core_pvdd(pcb)
    assert not _kinds(vs, "insufficient_transition_vias")
    # at a 2 A budget the two vias fall short of it, so the ripple is what passes
    vs, facts = _core_pvdd(pcb, current_a=2.0)
    assert [r for r in facts["ripple_caps"] if r["refs"] == ["C7"]
            and r["kind"] == "insufficient_transition_vias"
            and r["amps"] == 0.75 and r["vias"] == 2]
    assert not [v for v in _kinds(vs, "insufficient_transition_vias")
                if "C7" in v.get("refs", [])]


def test_decoupling_cap_stays_unjudged(tmp_path_factory):
    """Known answer 3 (#798): a 100 nF cap's tap stays unjudged and says why,
    even on a rail whose converter can be read."""
    bg = _board(tmp_path_factory, "decoup798", _cap_tap("100nF 50V X7R"))
    cons = {"blocks": [{"topology": "class-d-amp", "operating_point": {
        "bus_net": "PWR", "iout_a": 3, "duty": 0.5}}]}
    vs, facts = check_current.check_net(bg, STAR, cons=cons)
    assert _at(vs, (10.0, 2.0)) == []
    item = next(u for u in facts["unjudged"] if u["refs"] == ["C2"])
    assert "decoupling" in item["why"]


def test_bulk_cap_with_no_converter_stays_unjudged(tmp_path_factory):
    """#798: a bulk cap with no converter to read has no figure, so it is
    unjudged and says so. It no longer takes the rail's budget."""
    for cons in (None, {"voltages": [{"net": "PWR", "voltage": 12}]}):
        bg = _board(tmp_path_factory, "bulk798", _cap_tap("22uF 25V X5R"))
        vs, facts = check_current.check_net(bg, STAR, cons=cons)
        assert _at(vs, (10.0, 2.0)) == []
        item = next(u for u in facts["unjudged"] if u["refs"] == ["C2"])
        assert "no converter" in item["why"]


def test_planted_single_via_on_buck_input_cap_fails():
    """Known answer 4 (#798): the planted single via on usbbuck4's C13 fails
    at 2 * sqrt(0.66 * 0.34) = 0.95 A; the golden at 0.4 A does not."""
    golden = REPO / "tests" / "golden"
    def run(cons_path, pcb):
        cons = json.loads(cons_path.read_text(encoding="utf-8"))
        entry = next(e for e in cons["power"] if e["net"] == "VBUS")
        return check_current.check_net(geom.load_board(pcb), entry, cons=cons)
    mutant = golden / "mutants" / "buck-input-cap-single-via"
    vs, _ = run(mutant / "constraints.json", mutant / "usbbuck4.kicad_pcb")
    found = _at(vs, (104.0, 124.4))
    assert found and found[0]["refs"] == ["C13"]
    assert "0.95 A" in found[0]["msg"] and "ripple" in found[0]["msg"]
    cons = json.loads((golden / "usbbuck4" / "constraints.json").read_text(
        encoding="utf-8"))
    cons["voltages"] = [{"net": "VBUS", "voltage": 5},
                        {"net": "+3V3", "voltage": 3.3}]
    entry = next(e for e in cons["power"] if e["net"] == "VBUS")
    vs, _ = check_current.check_net(
        geom.load_board(golden / "usbbuck4" / "usbbuck4.kicad_pcb"), entry,
        cons=cons)
    assert _at(vs, (104.0, 124.4)) == []




def test_cap_track_is_held_to_ripple_above_the_budget(tmp_path_factory):
    """#798: ripple can pass the rail's budget. A strip wide enough for a 1 A
    rail but not for the 8 A a bus cap carries fails at the ripple, with the
    figure in its message; 1 A of ripple on the same strip passes."""
    bg = _board(tmp_path_factory, "ripw", _cap_tap("22uF 25V X5R"))
    entry = {"net": "PWR", "current_a": 1.0, "via_amps": 100.0}
    def cons(iout):
        return {"blocks": [{"topology": "class-d-amp", "operating_point": {
            "bus_net": "PWR", "iout_a": iout, "duty": 0.5}}]}
    vs, _ = check_current.check_net(bg, entry, cons=cons(16))
    found = [v for v in _kinds(vs, "undersized_track")
             if v.get("refs") == ["C2"] or "ripple" in v["msg"]]
    assert found and found[0]["severity"] == "error"
    assert "ripple 8.00 A" in found[0]["msg"]
    vs, _ = check_current.check_net(bg, entry, cons=cons(2))
    assert not [v for v in _kinds(vs, "undersized_track") if "ripple" in v["msg"]]



def _two_pad(ref, x, net1, net2, fn2=""):
    pf = f'(pinfunction "{fn2}")' if fn2 else ""
    return (f'  (footprint "t:{ref[0]}" (at {x} 8)\n    (layer "F.Cu")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0))\n'
            f'    (pad "1" smd rect (at 0 0) (size 0.5 1) (layers "F.Cu") (net "{net1}"))\n'
            f'    (pad "2" smd rect (at 1 0) (size 0.5 1) (layers "F.Cu") (net "{net2}") {pf})\n'
            f'  )\n')


def _buck_on_pwr(tmp_path_factory, name):
    """C2's bulk tap on PWR, and U9 switching from PWR through L9 into OUT."""
    return _board(tmp_path_factory, name, _cap_tap("22uF")
                  + _two_pad("U9", 30, "PWR", "/SW", "SW")
                  + _two_pad("L9", 34, "/SW", "OUT"))


def _buck_cons(rail_v=45.0, blocks=()):
    return {"voltages": [{"net": "PWR", "voltage": rail_v},
                         {"net": "OUT", "voltage": 5},
                         {"net": "GND", "voltage": 0}],
            "power": [{"net": "OUT", "current_a": 0.65}],
            "blocks": list(blocks)}


INVERTER = {"topology": "half-bridge-inverter", "block": "bridge",
            "operating_point": {"vin_v": 28, "iout_a": 10}}


def test_undeclared_bus_block_leaves_the_rail_unjudged(tmp_path_factory):
    """PCB-0018: an inverter block with no bus_net draws amps from caps the
    buck's input figure knows nothing of, so 0.2 A of buck ripple must not
    clear them. A rail below the block's vin_v can't be its bus."""
    bg = _buck_on_pwr(tmp_path_factory, "unlinked")
    rip = check_current.cap_ripple(bg, "PWR", ["C2"], _buck_cons(blocks=[INVERTER]))
    assert "amps" not in rip
    assert "bridge" in rip["why"] and "bus_net" in rip["why"]
    rip = check_current.cap_ripple(bg, "PWR", ["C2"], _buck_cons(
        rail_v=12.0, blocks=[INVERTER]))
    assert rip["terms"][0]["from"] == "U9"
    linked = dict(INVERTER, operating_point={
        "vin_v": 28, "iout_a": 10, "duty": 0.5, "bus_net": "PWR"})
    rip = check_current.cap_ripple(bg, "PWR", ["C2"], _buck_cons(blocks=[linked]))
    assert [t["from"] for t in rip["terms"]] == ["bridge"]


def test_buck_input_duty_uses_the_block_vin(tmp_path_factory):
    """A declared rail voltage is its limit: PCB-0018's VM is 45 V for a 28 V
    buck. The block's vin_v gives the duty when one buck block has that Vout."""
    bg = _buck_on_pwr(tmp_path_factory, "blockvin")
    buck = {"topology": "buck", "operating_point": {"vin_v": 28, "vout_v": 5}}
    rip = check_current.cap_ripple(bg, "PWR", ["C2"], _buck_cons(blocks=[buck]))
    d = 5 / 28
    assert rip["amps"] == pytest.approx(0.65 * (d * (1 - d)) ** 0.5)
    assert rip["terms"][0]["inputs"]["vin_v"] == 28
    rip = check_current.cap_ripple(bg, "PWR", ["C2"], _buck_cons())
    assert rip["terms"][0]["inputs"]["vin_v"] == 45


def test_return_net_cap_reads_no_converter(tmp_path_factory):
    """A switcher's GND pad doesn't make it a buck from 0 V: PCB-0018 said
    "U201 isn't a buck from 0 V to 5 V"."""
    bg = _board(tmp_path_factory, "retnet", _cap_tap("22uF").replace(
        '"PWR"', '"GND"') + _two_pad("U9", 30, "GND", "/SW", "SW")
        + _two_pad("L9", 34, "/SW", "OUT"))
    rip = check_current.cap_ripple(bg, "GND", ["C2"], _buck_cons())
    assert rip["why"] == "no converter to read on GND"


# ---- #816: a declared bus figure, and a return-side cap at its rail's ripple

DECLARED = {"topology": "half-bridge-inverter", "block": "bridge",
            "operating_point": {"vin_v": 28, "iout_a": 10, "bus_net": "PWR",
                                "bus_irms_a": 6.5,
                                "bus_irms_source": "research/power.md:91"}}


def _declared(**changes):
    op = dict(DECLARED["operating_point"], **changes)
    return {"blocks": [dict(DECLARED, operating_point={
        k: v for k, v in op.items() if v is not None})]}


def test_declared_bus_figure_over_the_limit_fails(tmp_path_factory):
    """a777e's condition 4: 6.5 A on one via at 1 A fails, naming the via, the
    amps and the limit. The figure reads as declared, with its source, never as
    if computed."""
    bg = _board(tmp_path_factory, "decl", _cap_tap("22uF 25V X5R"))
    vs, _ = check_current.check_net(bg, STAR, cons=_declared())
    found, = _at(vs, (10.0, 2.0))
    assert found["severity"] == "error" and found["refs"] == ["C2"]
    assert found["required"] == 7
    assert "(10.00, 2.00)" in found["msg"] and "6.50 A needs 7" in found["msg"]
    assert ">= 1 via per 1.0 A" in found["msg"]
    assert "bus ripple 6.5 A RMS declared (research/power.md:91)" in found["msg"]
    assert "Iout" not in found["msg"]
    term, = found["ripple"]["terms"]
    assert term["declared"] is True and term["amps"] == 6.5
    assert term["source"] == "research/power.md:91"


def test_declared_bus_figure_under_the_limit_passes(tmp_path_factory):
    """The same via passes once one via carries 6.5 A, and the declared figure
    is still in facts for a reader."""
    bg = _board(tmp_path_factory, "declok", _cap_tap("22uF 25V X5R"))
    vs, facts = check_current.check_net(bg, dict(STAR, via_amps=7.0),
                                        cons=_declared())
    assert _at(vs, (10.0, 2.0)) == []
    row, = facts["declared_bus"]
    assert row["from"] == "bridge" and row["amps"] == 6.5


def test_declared_bus_figure_wins_over_duty(tmp_path_factory):
    """a777e's condition 2: with both, the declared value is used, and facts say
    what the duty formula would have given."""
    bg = _board(tmp_path_factory, "declduty", _cap_tap("22uF 25V X5R"))
    vs, facts = check_current.check_net(bg, STAR, cons=_declared(duty=0.5))
    term, = _at(vs, (10.0, 2.0))[0]["ripple"]["terms"]
    assert term["amps"] == 6.5
    assert term["duty_formula_a"] == pytest.approx(5.0)
    assert facts["declared_bus"][0]["duty_formula_a"] == pytest.approx(5.0)


@pytest.mark.parametrize("changes, words", [
    ({"bus_irms_a": -1.0}, "negative"),
    ({"bus_irms_a": 0}, "above 0"),
    ({"bus_irms_a": 10.5}, "above iout_a 10"),
    ({"bus_irms_a": "6.5"}, "a number"),
    ({"bus_irms_a": True}, "a number"),
    ({"iout_a": None}, "needs iout_a"),
    ({"bus_irms_source": None}, "bus_irms_source"),
    ({"bus_irms_source": " "}, "bus_irms_source"),
])
def test_declared_bus_figure_out_of_bounds_is_rejected(
        tmp_path_factory, changes, words):
    """a777e's condition 3: a figure that can't be right, or that nothing cites,
    judges nothing, and the why says so."""
    bg = _board(tmp_path_factory, "declbad", _cap_tap("22uF 25V X5R"))
    rip = check_current.cap_ripple(bg, "PWR", ["C2"], _declared(**changes))
    assert "amps" not in rip
    assert words in rip["why"] and "bridge" in rip["why"]


def _return_tap(value, rail="PWR"):
    """C2 from GND to `rail`, with its GND pad behind the one via at (10, 2)."""
    text = _cap_tap(value).replace('"PWR"', '"GND"')
    head = text.index('"Reference" "C2"')
    end = text.index("\n", text.index('(pad "1"', head)) - 1  # the footprint's ")"
    return (text[:end] + f'\n    (pad "2" smd rect (at 1 0) (size 1 1) '
            f'(layers "B.Cu") (net "{rail}"))' + text[end:])


RETURN = {"net": "GND", "current_a": 3.0, "via_amps": 1.0}


def _return_cons(*blocks, **volts):
    return {"voltages": [{"net": "GND", "voltage": 0}] + [
        {"net": n, "voltage": v} for n, v in volts.items()],
        "blocks": list(blocks)}


def test_return_cap_takes_the_ripple_of_its_rail(tmp_path_factory):
    """Known answer (b), #816: a cap's current goes in one pad and out the other,
    so its GND pad carries what its rail pad does."""
    bg = _board(tmp_path_factory, "retcap", _return_tap("22uF")
                + _two_pad("U9", 30, "PWR", "/SW", "SW")
                + _two_pad("L9", 34, "/SW", "OUT"))
    cons = _buck_cons()
    rail = check_current.cap_ripple(bg, "PWR", ["C2"], cons)
    back = check_current.cap_ripple(bg, "GND", ["C2"], cons)
    assert back["amps"] == pytest.approx(rail["amps"])
    assert [t["from"] for t in back["terms"]] == ["U9"]
    assert back["terms"][0]["rail"] == "PWR"


def test_return_cap_over_the_limit_fails_at_its_rail(tmp_path_factory):
    """The GND via of a cap on a 6.5 A bus fails like the rail's own via, as an
    error, and says which rail the figure is from."""
    bg = _board(tmp_path_factory, "retfail", _return_tap("22uF"))
    vs, _ = check_current.check_net(bg, RETURN, cons=_return_cons(DECLARED, PWR=45))
    found, = _at(vs, (10.0, 2.0))
    assert found["severity"] == "error" and found["refs"] == ["C2"]
    assert "6.50 A needs 7" in found["msg"]
    assert "return of PWR" in found["msg"]
    vs, _ = check_current.check_net(bg, dict(RETURN, via_amps=7.0),
                                    cons=_return_cons(DECLARED, PWR=45))
    assert _at(vs, (10.0, 2.0)) == []


def test_return_cap_of_an_unreadable_rail_says_which(tmp_path_factory):
    """No figure on the rail means none on its return, and the why names the
    rail rather than GND."""
    bg = _board(tmp_path_factory, "retwhy", _return_tap("22uF", rail="+3V3"))
    rip = check_current.cap_ripple(bg, "GND", ["C2"], _return_cons(**{"+3V3": 3.3}))
    assert "amps" not in rip
    assert "+3V3" in rip["why"] and "no converter" in rip["why"]


def test_return_cap_rails_add_in_rss(tmp_path_factory):
    """Caps of two rails behind one GND via: the rails add in RSS, as several
    converters do. A decoupling cap's rail adds no figure, and a cap between two
    returns has none of its own."""
    body = _return_tap("22uF") + _two_pad("C7", 30, "GND", "RAIL2") \
        + _two_pad("C8", 34, "GND", "+3V3") + _two_pad("C9", 38, "GND", "AGND")
    body = re.sub(r'("Reference" "C7" \(at 0 0 0\)\))',
                  r'\1\n    (property "Value" "47uF" (at 0 0 0))', body)
    body = re.sub(r'("Reference" "C8" \(at 0 0 0\)\))',
                  r'\1\n    (property "Value" "100nF" (at 0 0 0))', body)
    body = re.sub(r'("Reference" "C9" \(at 0 0 0\)\))',
                  r'\1\n    (property "Value" "22uF" (at 0 0 0))', body)
    bg = _board(tmp_path_factory, "retrss", body)
    two = dict(DECLARED, block="two", operating_point=dict(
        DECLARED["operating_point"], bus_net="RAIL2", bus_irms_a=2.0))
    cons = _return_cons(DECLARED, two, PWR=45, RAIL2=45, AGND=0, **{"+3V3": 3.3})
    rip = check_current.cap_ripple(bg, "GND", ["C2", "C7", "C8", "C9"], cons)
    assert rip["amps"] == pytest.approx((6.5 ** 2 + 2.0 ** 2) ** 0.5)
    assert {t["rail"] for t in rip["terms"]} == {"PWR", "RAIL2"}
    assert check_current.rail_ripple(bg, "GND", cons) == pytest.approx(6.5)
    rip = check_current.cap_ripple(bg, "GND", ["C9"], cons)
    assert rip["why"] == "no converter to read on GND"


def test_rail_ripple_of_a_return_skips_an_unreadable_rail(tmp_path_factory):
    """An LDO's cap on GND has no figure, and must not hide the bus's."""
    body = _return_tap("22uF") + _two_pad("C7", 30, "GND", "+3V3")
    body = re.sub(r'("Reference" "C7" \(at 0 0 0\)\))',
                  r'\1\n    (property "Value" "47uF" (at 0 0 0))', body)
    bg = _board(tmp_path_factory, "retskip", body)
    cons = _return_cons(DECLARED, PWR=45, **{"+3V3": 3.3})
    assert check_current.rail_ripple(bg, "GND", cons) == pytest.approx(6.5)


def test_return_net_with_no_declared_voltage_draws_nothing(tmp_path_factory):
    """Item 3, #816, as PCB-0017's B3 said it: "blocks [...] may draw from GND".
    No block draws from a return, declared 0 V or not."""
    bg = _board(tmp_path_factory, "retword", _return_tap("22uF"))
    rip = check_current.cap_ripple(bg, "GND", ["C2"], {
        "voltages": [{"net": "PWR", "voltage": 12}],
        "blocks": [dict(INVERTER, operating_point={"iout_a": 10})]})
    assert "draw from GND" not in rip["why"]
    assert "PWR" in rip["why"] and "bridge" in rip["why"]


def test_planted_inverter_bus_cap_fails(monkeypatch):
    """Known answer (c), #816: on the mutant, only the inverter's term can catch
    C13's one via. usbbuck4's own buck gives it 0.19 A, which one via carries,
    so dropping that term from the check loses the finding."""
    mutant = REPO / "tests" / "golden" / "mutants" / "inverter-bus-cap-single-via"
    cons = json.loads((mutant / "constraints.json").read_text(encoding="utf-8"))
    entry = next(e for e in cons["power"] if e["net"] == "VBUS")
    bg = geom.load_board(mutant / "usbbuck4.kicad_pcb")
    vs, _ = check_current.check_net(bg, entry, cons=cons)
    found, = _at(vs, (104.0, 124.4))
    assert found["refs"] == ["C13"] and "1.20 A" in found["msg"]
    monkeypatch.setattr(check_current, "_bus_terms", lambda net, blocks: [])
    vs, _ = check_current.check_net(bg, entry, cons=cons)
    assert _at(vs, (104.0, 124.4)) == []


def _bldc():
    """PCB-0018's VM entry and constraints with #816's inputs declared, whether
    or not the boards repo has them yet."""
    board = _boards.real_board("PCB-0018-A_bldc-motor-driver")
    cons = json.loads((board / "kicad" / "constraints.json").read_text(
        encoding="utf-8"))
    block = next(b for b in cons["blocks"] if b.get("block") == "power_stage")
    block["operating_point"].update(
        bus_net="VM", bus_irms_a=6.5, bus_irms_source="research/power.md:91")
    return (geom.load_board(next((board / "kicad").glob("*.kicad_pcb"))), cons)


def test_pcb0018_vm_caps_read_the_inverter_not_u201():
    """Known answer (a), #816: the bus caps are judged at the inverter's 6.5 A,
    the design's own figure, not at U201's input ripple."""
    bg, cons = _bldc()
    for ref in ("C401", "C410"):
        rip = check_current.cap_ripple(bg, "VM", [ref], cons)
        assert rip["amps"] == 6.5, ref
        assert [t["from"] for t in rip["terms"]] == ["power_stage"]
        assert "U201" not in str(rip["terms"])


def test_pcb0018_gnd_return_of_a_bus_cap_reads_the_inverter():
    """Known answer (b) on the real board: C401's GND side takes VM's figure."""
    bg, cons = _bldc()
    rip = check_current.cap_ripple(bg, "GND", ["C401"], cons)
    assert rip["amps"] == 6.5
    assert rip["terms"][0]["rail"] == "VM"


def _conn_board(tmp_path_factory, name, ref, ptype):
    pt = f' (pintype "{ptype}")' if ptype else ""
    body = f"""  (footprint "t:C" (at 2 5)
    (layer "F.Cu")
    (property "Reference" "{ref}" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "+5V"){pt}))
  (footprint "t:U" (at 12 5)
    (layer "F.Cu")
    (property "Reference" "U9" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "+5V")))
"""
    return _board(tmp_path_factory, name, body)


def test_connector_source_is_decided_by_pin_type(tmp_path_factory):
    """#846: power_out makes any connector-like part a source; power_in makes
    a J header a load; a passive or untyped pin falls back to the prefix."""
    cases = [("USB1", "power_out", True), ("J1", "power_in", False),
             ("J1", "passive", True), ("J1", "", True), ("TB1", "", True),
             ("R5", "", False)]
    for i, (ref, ptype, want) in enumerate(cases):
        bg = _conn_board(tmp_path_factory, f"conn{i}", ref, ptype)
        assert check_current._is_connector(bg, ref, "+5V") is want, cases[i]
    bg = _conn_board(tmp_path_factory, "connin", "J1", "power_in")
    assert check_current._only_power_in(bg, "J1", "+5V")
    # J1 takes the rail's current: with nothing else a source, a stub that
    # feeds only J1 is not a trunk by the source rule
    assert check_current.stub_feeds(
        bg, "+5V", ["U9"], ({"J1"}, {"J1"}, set())) is True   # half the loads
    assert check_current.stub_feeds(
        bg, "+5V", ["J1"], ({"J1"}, {"J1"}, set())) is True


# ---- leaf rule gaps (#983) --------------------------------------------------
# The leaf tap of _TAP, with the plane feeding U1 (no bound) so the plane is
# the main side, and a second via beside the first.

_U1_ON_PLANE = """  (footprint "t:U" (at 15 5)
    (layer "B.Cu")
    (property "Reference" "U1" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "B.Cu") (net "PWR")))
"""
_SECOND_VIA = """  (via (at 3 5.8) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))
  (segment (start 3 5.8) (end 3 5) (width 0.2) (layer "F.Cu") (net "PWR"))
"""


def _tap_vias(vs, facts):
    leaves = [b for b in facts.get("leaf_branches", [])
              if b["kind"] == "insufficient_transition_vias"]
    return _kinds(vs, "insufficient_transition_vias"), leaves


def test_leaf_tap_one_via_judged_at_its_load(tmp_path_factory):
    """Control: one via into the tap carries only R1's current."""
    bg = _board(tmp_path_factory, "tapv1", _TAP + _tap_part() + _U1_ON_PLANE)
    found, leaves = _tap_vias(*check_current.check_net(bg, ENTRY_PWR))
    assert found == [] and [b["loads"] for b in leaves] == [["R1"]]


def test_leaf_tap_second_via_keeps_leaf_bound(tmp_path_factory):
    """#983: a second via beside the first used to make the tap side reach
    the plane through two barrels, which dropped the leaf bound and judged
    the pair at the rail's 2 A. Barrels joining the same two sides within
    LEAF_ENTRY_MM count as one entry."""
    bg = _board(tmp_path_factory, "tapv2",
                _TAP + _tap_part() + _U1_ON_PLANE + _SECOND_VIA)
    found, leaves = _tap_vias(*check_current.check_net(bg, ENTRY_PWR))
    assert found == [] and [b["loads"] for b in leaves] == [["R1"]]


def test_leaf_tap_far_second_entry_keeps_budget(tmp_path_factory):
    """Negative: the tap's other entry is a via far from the first, joined
    to the same cluster by a third via near both: the tap side can carry a
    bypass between distant points of the plane, so no bound."""
    far = """  (via (at 4.6 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))
  (via (at 6.2 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))
"""
    bg = _board(tmp_path_factory, "tapvfar",
                _TAP + _tap_part() + _U1_ON_PLANE + far)
    found, leaves = _tap_vias(*check_current.check_net(bg, ENTRY_PWR))
    assert found and all(v["required"] == 4 for v in found)   # 2 A
    assert leaves == []


# C301.1's tap on haos-voice: the chain starts inside R1's pad with steps
# shorter than the track is wide, so the neighbouring end caps overlap and
# the steps are no bridges; the long segment beyond them is one.
_SHORT_STEPS = """  (zone (net "PWR") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10))))
  (via (at 3 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))
  (segment (start 3 5) (end 7.2 5.25) (width 0.2) (layer "F.Cu") (net "PWR"))
  (segment (start 7.2 5.25) (end 7.3 5.2) (width 0.2) (layer "F.Cu") (net "PWR"))
  (segment (start 7.3 5.2) (end 7.45 5.05) (width 0.2) (layer "F.Cu") (net "PWR"))
  (segment (start 7.45 5.05) (end 7.6 5) (width 0.2) (layer "F.Cu") (net "PWR"))
"""


def test_short_steps_behind_a_bridge_take_its_bound(tmp_path_factory):
    """#983: segments shorter than their width are no bridges, and a pad on
    their loop keeps them from being one staircase line. They lie wholly on
    the bounded side of the bridge leading into them, so they are judged at
    that side's bound (R1), not at the rail's 2 A."""
    bg = _board(tmp_path_factory, "shortsteps",
                _SHORT_STEPS + _tap_part() + _U1_ON_PLANE)
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    assert _kinds(vs, "undersized_track") == []
    leaves = [b for b in facts["leaf_branches"]
              if b["kind"] == "undersized_track"]
    assert len(leaves) >= 2 and all(b["loads"] == ["R1"] for b in leaves)


def test_short_steps_to_an_unbounded_part_keep_budget(tmp_path_factory):
    """Negative: the same chain to a capacitor (no bound) stays at 2 A."""
    bg = _board(tmp_path_factory, "shortstepscap",
                _SHORT_STEPS + _tap_part("C1", "100nF", "t:C0402")
                + _U1_ON_PLANE)
    vs, facts = check_current.check_net(bg, ENTRY_PWR)
    found = _kinds(vs, "undersized_track")
    assert found and {v["current_a"] for v in found} == {2.0}


# ---- block-cut bound (#1168) -------------------------------------------------
# Two bridges the end-cap split can't cut. A: a 0.56 x 0.30 mm stub from a
# via to R1's pad, whose start cap already reaches the pad. The pads are
# wider than the stubs, so neither is a pad-exit neck. B: a stub from
# U2's pad whose onward track (to R1) also overlaps that pad. Both feed only
# R1, so both carry at most R1's current, not the rail's 2 A.

_PLANE_B = """  (zone (net "PWR") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 20 0) (xy 20 10) (xy 0 10))))
"""


def _r1_at(x: float, y: float, ref: str = "R1", value: str = "10k",
           lib: str = "t:R0402") -> str:
    """A small part (10k R1 by default) whose 0.6 mm pad 1 (on PWR) is
    centred at (x, y)."""
    return f"""  (footprint "{lib}" (at {x + 0.4} {y})
    (layer "F.Cu")
    (property "Reference" "{ref}" (at 0 0 0))
    (property "Value" "{value}" (at 0 0 0))
    (pad "1" smd rect (at -0.4 0) (size 0.6 0.7) (layers "F.Cu") (net "PWR"))
    (pad "2" smd rect (at 0.45 0) (size 0.3 0.7) (layers "F.Cu") (net "SIG")))
"""


_CASE_A = _PLANE_B + """  (via (at 3 5) (size 0.3) (drill 0.15) (layers "F.Cu" "B.Cu") (net "PWR"))
  (segment (start 3 5) (end 3.3 5) (width 0.56) (layer "F.Cu") (net "PWR"))
""" + _r1_at(3.57, 5) + _U1_ON_PLANE

_U2_PAD6 = """  (footprint "t:U" (at 10 5)
    (layer "F.Cu")
    (property "Reference" "U2" (at 0 0 0))
    (pad "6" smd rect (at 0 0) (size 0.55 0.4) (layers "F.Cu") (net "PWR")))
  (segment (start 10.8 5) (end 12 5) (width 1.0) (layer "F.Cu") (net "PWR"))
  (via (at 12 5) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu") (net "PWR"))
"""
_CASE_B = _PLANE_B + _U2_PAD6 + """  (segment (start 10 5) (end 9.625 5) (width 0.3) (layer "F.Cu") (net "PWR"))
  (segment (start 9.625 5) (end 8.775 5.85) (width 0.3) (layer "F.Cu") (net "PWR"))
""" + _r1_at(8.775, 5.85)

def _stub(vs, facts, x0, y0):
    hit = [v for v in _kinds(vs, "undersized_track")
           if v["segment"]["start"] == [x0, y0]]
    leaf = [b for b in facts.get("leaf_branches", [])
            if b["kind"] == "undersized_track" and b["loads"] == ["R1"]]
    return hit, leaf


def test_end_cap_split_fails_on_both_cases(tmp_path_factory):
    """The shapes #1168 is about: track_sides can't cut either stub."""
    for name, body, start in (("bca0", _CASE_A, (3, 5)),
                              ("bcb0", _CASE_B, (10, 5))):
        bg = _board(tmp_path_factory, name, body)
        [t] = [t for t in bg.tracks_of("PWR")
               if tuple(t.shape.coords[0]) == start]
        assert check_current.track_sides(bg, "PWR", t) is None
        sides = check_current.block_sides(bg, "PWR", t, None)
        assert sides == [{"R1"}]


def test_short_wide_stub_to_lone_pad_takes_its_bound(tmp_path_factory):
    """#1168 A: shorter than wide, its start cap reaches R1's pad; the
    block-cut tree still sees R1 as all that lies past it."""
    bg = _board(tmp_path_factory, "bca", _CASE_A)
    hit, leaf = _stub(*check_current.check_net(bg, ENTRY_PWR), 3, 5)
    assert hit == [] and leaf


def test_stub_whose_far_track_touches_near_pad_takes_its_bound(
        tmp_path_factory):
    """#1168 B: the onward track overlaps U2's pad too, so with the stub
    dropped the copper is one piece; the block holding the stub hangs off
    U2's pad and holds only R1."""
    bg = _board(tmp_path_factory, "bcb", _CASE_B)
    hit, leaf = _stub(*check_current.check_net(bg, ENTRY_PWR), 10, 5)
    assert hit == [] and leaf


@pytest.mark.parametrize("name,body,start", [
    ("bca2", _CASE_A.replace(_r1_at(3.57, 5), _r1_at(3.57, 5, "U3", "LDO",
                                                     "t:U")), (3, 5)),
    ("bcb2", _CASE_B.replace(_r1_at(8.775, 5.85),
                             _r1_at(8.775, 5.85, "U3", "LDO", "t:U")),
     (10, 5))])
def test_unbounded_part_past_the_stub_keeps_budget(tmp_path_factory, name,
                                                   body, start):
    """Quiet twins: the same stubs with an unbounded part (U3, possibly a
    source) where R1 was get no bound and are judged at the rail's 2 A."""
    bg = _board(tmp_path_factory, name, body)
    [t] = [t for t in bg.tracks_of("PWR")
           if tuple(t.shape.coords[0]) == start]
    assert check_current.block_sides(bg, "PWR", t, None) is None
    vs, _facts = check_current.check_net(bg, ENTRY_PWR)
    hit = [v for v in _kinds(vs, "undersized_track")
           if v["segment"]["start"] == list(start)]
    assert hit and hit[0]["current_a"] == 2.0


def test_loop_to_another_pin_of_the_feeding_part_keeps_budget(
        tmp_path_factory):
    """A track from R1's pad to U2's pin 7 (also PWR) gives the piece past
    the stub a second way in through U2 itself: no bound."""
    pin7 = _U2_PAD6.replace(
        '(net "PWR")))',
        '(net "PWR"))\n    (pad "7" smd rect (at 0 1.2) (size 0.55 0.2) '
        '(layers "F.Cu") (net "PWR")))', 1)
    loop = ('  (segment (start 8.775 5.85) (end 8.775 6.2) (width 0.2) '
            '(layer "F.Cu") (net "PWR"))\n'
            '  (segment (start 8.775 6.2) (end 10 6.2) (width 0.2) '
            '(layer "F.Cu") (net "PWR"))\n')
    bg = _board(tmp_path_factory, "bcb3",
                _CASE_B.replace(_U2_PAD6, pin7) + loop)
    [t] = [t for t in bg.tracks_of("PWR")
           if tuple(t.shape.coords[0]) == (10, 5)
           and tuple(t.shape.coords[-1]) == (9.625, 5)]
    assert check_current.block_sides(bg, "PWR", t, None) is None


def test_block_sides_refuses_a_piece_holding_a_source(tmp_path_factory):
    """With the rail's sources known, a piece that holds one is not past
    the track: the bound is refused even if every other part is bounded."""
    bg = _board(tmp_path_factory, "bcsrc", _CASE_B)
    [t] = [t for t in bg.tracks_of("PWR")
           if tuple(t.shape.coords[0]) == (10, 5)]
    assert check_current.block_sides(bg, "PWR", t, ({"R1"}, set(), set())) \
        is None
    assert check_current.block_sides(
        bg, "PWR", t, ({"U2"}, {"U2"}, set())) == [{"R1"}]


def test_block_sides_with_unmatched_sources_and_an_unbounded_port(
        tmp_path_factory):
    """Sources are known but sit in none of the ports, and one port's
    load is unbounded (U2): no feed can be named, so no bound. This used
    to crash in min() comparing None with a float (lumina work copies)."""
    bg = _board(tmp_path_factory, "bcnone", _CASE_B)
    [t] = [t for t in bg.tracks_of("PWR")
           if tuple(t.shape.coords[0]) == (10, 5)]
    assert check_current.block_sides(
        bg, "PWR", t, ({"X9"}, set(), set())) is None


# ---- #2091: a sense line's last bit on the pad the wide track ends on ----
# Rail KP, 3 A: L911 (122, 134) to C911 (134, 134) on a 1.8 mm track. R911's
# sense line (0.2 mm) comes up from (127, 137.5) and ends on C911's pad, its
# last 0.14 mm at the coordinates KRT 0.24 drew.

def _kp_pad(ref: str, value: str, x: float, y: float, size: float,
            other: str) -> str:
    return f"""  (footprint "t:{ref}" (at {x} {y})
    (layer "F.Cu")
    (property "Reference" "{ref}" (at 0 0 0))
    (property "Value" "{value}" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size {size} {size}) (layers "F.Cu") (net "KP"))
    (pad "2" smd rect (at 0 6) (size 0.5 0.5) (layers "F.Cu") (net "{other}")))
"""


def _kp_track(*pts, w: float) -> str:
    return "".join(
        f'  (segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width {w}) '
        f'(layer "F.Cu") (net "KP"))\n' for a, b in zip(pts, pts[1:]))


_KP_PARTS = (_kp_pad("L911", "4.7uH", 122, 134, 2, "SW")
             + _kp_pad("C911", "22u", 134, 134, 2, "GND")
             + _kp_pad("R911", "100k", 127, 137.5, 1, "KFB"))
_KP_WIDE = _kp_track((134, 134), (122, 134), w=1.8)
_KP_SENSE = _kp_track((127.45, 137.05), (132.85, 135.3), (133.5, 135.05),
                      (133.6, 134.95), w=0.2)
# L911's 3 A brought to R911's pad on wide copper: the sense line is then a
# way to C911
_KP_TO_R911 = _kp_track((122, 134), (122, 137.5), (127.45, 137.5), w=1.8)
_KP_CONS = {"power": [{"net": "KP", "current_a": 3.0,
                       "sense_pads": {"R911.1": "C911.1"}}]}


@pytest.mark.parametrize("name,body,flagged", [
    ("kp", _KP_WIDE, False),
    ("kpcut", _KP_TO_R911, True),
    ("kpring", _KP_WIDE + _KP_TO_R911, True)],
    ids=["as_drawn", "wide_track_cut", "both_ways"])
def test_sense_line_ending_on_the_rail_pad(tmp_path_factory, name, body,
                                           flagged):
    """The last bit of a sense line meets the wide track only inside C911's
    pad, so it carries R911's microamps. Twins that must stay errors: with
    the wide track cut, the 3 A crosses that bit; with both, it closes a
    loop beside the wide track and nothing bounds its share."""
    bg = _board(tmp_path_factory, name, _KP_PARTS + body + _KP_SENSE)
    vs, _facts = check_current.check_net(bg, _KP_CONS["power"][0], _KP_CONS)
    ends = [v["segment"]["start"] for v in _kinds(vs, "undersized_track")]
    assert ([133.5, 135.05] in ends) is flagged, ends
    if not flagged:
        assert ends == []


def test_sense_line_bit_needs_the_pad_trim(tmp_path_factory, monkeypatch):
    """Cause of #2091: with the copper as drawn, that bit joins two ports
    of unknown load; with tracks ending at the pads, R911 is all past it."""
    # what check_net sets from the entry before it calls block_sides
    monkeypatch.setattr(check_current, "_NET_UNDER_TEST", ["KP"])
    monkeypatch.setattr(check_current, "_SENSE_PADS", {("R911", "1")})
    bg = _board(tmp_path_factory, "kpports", _KP_PARTS + _KP_WIDE + _KP_SENSE)
    [t] = [t for t in bg.tracks_of("KP")
           if tuple(t.shape.coords[0]) == (133.5, 135.05)]
    cache: dict = {}
    assert check_current.block_sides(bg, "KP", t, None, cache) is None
    assert check_current.block_sides(bg, "KP", t, None, cache,
                                     trim=True) == [{"R911"}]


# ---- #1169: a non-bridge track in a loop through a plane -----------------
# B.Cu plane 0..8 x 0..4; U1 (the source) on it at (1, 2); U2 on F.Cu at
# (6, 2), fed by a thin F.Cu track from a via at (2.5, 2). _LOOP_WIDE adds a
# 1.5 mm F.Cu leg from U2 down to a second plane via at (6, 3.5): the thin
# track is then no bridge, and the plane carries most of U2's current.

_LOOP_PLANE = """  (zone (net "PWR") (layer "B.Cu")
    (polygon (pts (xy 0 0) (xy 8 0) (xy 8 4) (xy 0 4)))
    (filled_polygon (layer "B.Cu")
      (pts (xy 0 0) (xy 8 0) (xy 8 4) (xy 0 4))))
"""


def _loop_part(ref: str, x: float, y: float, layer: str) -> str:
    return f"""  (footprint "t:U" (at {x} {y})
    (layer "{layer}")
    (property "Reference" "{ref}" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "{layer}") (net "PWR")))
"""


_LOOP_THIN = """  (via (at 2.5 2) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))
  (segment (start 2.5 2) (end 6 2) (width 0.4) (layer "F.Cu") (net "PWR"))
"""
_LOOP_WIDE = """  (via (at 6 3.5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "PWR"))
  (segment (start 6 2) (end 6 3.5) (width 1.5) (layer "F.Cu") (net "PWR"))
"""
_LOOP_ENTRY = {"net": "PWR", "current_a": 2.0, "source": "U1"}


def _loop_board(tmp_path_factory, name, wide=True):
    return _board(tmp_path_factory, name,
                  _LOOP_PLANE + _loop_part("U1", 1, 2, "B.Cu")
                  + _loop_part("U2", 6, 2, "F.Cu") + _LOOP_THIN
                  + (_LOOP_WIDE if wide else ""))


def _thin(bg):
    return [t for t in bg.tracks_of("PWR") if t.width < 1][0]


def test_loop_track_beside_a_plane_is_bounded_by_the_grid(tmp_path_factory):
    """#1169: the thin track carries only its share of U2's 2 A (the plane
    and the wide leg carry the rest), so it passes at that share."""
    bg = _loop_board(tmp_path_factory, "gb1")
    vs, facts = check_current.check_net(bg, dict(_LOOP_ENTRY))
    assert not _kinds(vs, "undersized_track")
    [gb] = facts["grid_bounded"]
    assert 0.05 < gb["solved_a"] < 1.0
    assert gb["current_a"] == pytest.approx(
        check_current.GRID_MARGIN * gb["solved_a"], rel=1e-3)
    assert gb["richardson_delta"] <= check_current.GRID_RICHARDSON_MAX
    assert gb["layer"] == "F.Cu" and "grid_fallback" not in facts


def test_cut_transfer_conserves_current(tmp_path_factory):
    """The two paths into U2 carry all of its draw: the thin track's
    section and the wide leg's add to 1 A per ampere."""
    import check_irdrop
    bg = _loop_board(tmp_path_factory, "gb2")
    h = 0.05
    cuts = [("F.Cu", (4.25, 2.0), (1.0, 0.0), 0.2 + 1.5 * h),
            ("F.Cu", (6.0, 2.9), (0.0, 1.0), 0.75 + 1.5 * h)]
    res, facts = check_irdrop.cut_transfer(bg, "PWR", ["F.Cu", "B.Cu"], h,
                                           cuts, ["U1"])
    t, refs = res["U1"]
    assert refs == ["U2"] and facts["solves"] == 1
    assert 0.0 < t[0, 0] < 0.5
    assert t[0, 0] - t[1, 0] == pytest.approx(1.0, abs=1e-6)


def test_loop_track_failing_its_share_says_so(tmp_path_factory):
    """At 10 A even the thin track's share needs more copper: it stays an
    error, judged at the solved share (with the margin), not at 10 A. (The
    wide leg fails its larger share too.)"""
    bg = _loop_board(tmp_path_factory, "gb3")
    vs, facts = check_current.check_net(bg, dict(_LOOP_ENTRY,
                                                 current_a=10.0))
    [v] = [x for x in _kinds(vs, "undersized_track") if x["width_mm"] < 1]
    assert v["bridge"] is False and v["severity"] == "error"
    assert v["current_a"] < 10.0
    assert v["current_a"] == pytest.approx(
        check_current.GRID_MARGIN * v["solved_a"], rel=1e-3)
    assert "net's grid puts at most" in v["msg"]
    assert v["solver"] in ("direct", "multigrid_cg")
    assert "richardson_delta" in v


def test_sole_path_track_is_judged_at_the_budget(tmp_path_factory):
    """Without the wide leg the thin track is U2's only feed: a bridge,
    judged at the full budget as before, and the grid is not consulted."""
    bg = _loop_board(tmp_path_factory, "gb4", wide=False)
    vs, facts = check_current.check_net(bg, dict(_LOOP_ENTRY))
    [v] = _kinds(vs, "undersized_track")
    assert v["bridge"] is True and v["current_a"] == 2.0
    assert "grid_bounded" not in facts and "grid_fallback" not in facts


@pytest.mark.parametrize("patch,why", [
    ({"GRID_RICHARDSON_MAX": -1.0}, "grid unconverged"),
    ({"GRID_RHS_CAP": (0, 0)}, "exceed the cap"),
])
def test_unsolved_grid_keeps_the_budget_with_a_fact(tmp_path_factory,
                                                    monkeypatch, patch, why):
    """An unconverged grid pair or a solve over the cap keeps the full
    budget, and facts.grid_fallback says why."""
    for k, val in patch.items():
        monkeypatch.setattr(check_current, k, val)
    bg = _loop_board(tmp_path_factory, "gb5")
    vs, facts = check_current.check_net(bg, dict(_LOOP_ENTRY))
    [v] = _kinds(vs, "undersized_track")
    assert v["current_a"] == 2.0 and "solved_a" not in v
    [fb] = facts["grid_fallback"]
    assert why in fb["why"] and fb["layer"] == "F.Cu"
    assert "grid_bounded" not in facts


# ---- #816: boost input and output caps (TI LM3478 SNVS085Y p. 23, eq. 31-33)

def _rpart(ref, x, pads, value=""):
    """A part with one pad per (net, pinfunction), values as its Value."""
    val = f'    (property "Value" "{value}" (at 0 0 0))\n' if value else ""
    body = "".join(
        f'    (pad "{i}" smd rect (at {i - 1} 0) (size 0.5 1) (layers "F.Cu") '
        f'(net "{net}")' + (f' (pinfunction "{fn}")' if fn else "") + ")\n"
        for i, (net, fn) in enumerate(pads, 1))
    return (f'  (footprint "t:{ref[0]}" (at {x} 8)\n    (layer "F.Cu")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0))\n{val}{body}  )\n')


def _boost_board(tmp_path_factory, name, cap_on_output, sync=False):
    """C2's bulk tap on PWR. U9 boosts 5 V to 12 V through L9 (10 uH) and D9,
    or through its own VOUT pin when `sync`. PWR is the output when
    `cap_on_output`, else the input."""
    vin, vout = ("IN", "PWR") if cap_on_output else ("PWR", "OUT")
    ic = [(vin, "VIN"), ("/SW", "SW")] + ([(vout, "VOUT")] if sync else [])
    return _board(tmp_path_factory, name, _cap_tap("22uF")
                  + _rpart("U9", 30, ic)
                  + _rpart("L9", 34, [(vin, ""), ("/SW", "")], "10uH")
                  + ("" if sync else _rpart("D9", 38, [("/SW", ""), (vout, "")])))


def _boost_cons(cap_on_output, iout=0.5, fsw_khz=500, power=True):
    vin, vout = ("IN", "PWR") if cap_on_output else ("PWR", "OUT")
    op = {"vin_v": 5, "vout_v": 12}
    if fsw_khz:
        op["fsw_khz"] = fsw_khz
    return {"voltages": [{"net": vin, "voltage": 5}, {"net": vout, "voltage": 12},
                         {"net": "GND", "voltage": 0}],
            "power": [{"net": vout, "current_a": iout}] if power else [],
            "blocks": [{"topology": "boost", "block": "B9",
                        "operating_point": op}]}


@pytest.mark.parametrize("sync", [False, True])
def test_boost_input_cap_reads_the_inductor_triangle(tmp_path_factory, sync):
    """LM3478 eq. 31: 5 V to 12 V through 10 uH at 500 kHz is
    5 * 7 / (2 * sqrt(3) * 12 * 10 uH * 500 kHz) = 0.168 A RMS."""
    bg = _boost_board(tmp_path_factory, f"bstin{sync}", False, sync)
    rip = check_current.cap_ripple(bg, "PWR", ["C2"], _boost_cons(False))
    term, = rip["terms"]
    assert term["from"] == "U9" and "LM3478" in term["formula"] and "eq. 31" in term["formula"]
    assert rip["amps"] == pytest.approx(5 * 7 / (2 * 3 ** 0.5 * 12 * 10e-6 * 500e3))
    assert term["inputs"]["fsw_source"] == "boost block fsw_khz"


@pytest.mark.parametrize("mpn,pin,ohms,end,fsw,eqn", [
    # SLVSDP8 eq. 8, the sheet's own pair is 242 kohm for 400 kHz (eq. 27)
    ("TPS54560BDDAR", "RT/CLK", "242k", "GND", 401.2e3, "8.6846e+10 / (R + 0)^0.991"),
    # SNVSAU4D eq. 1: 5 V * 2500 / 50 kohm = 250 kHz
    ("LM5164DDAR", "RON", "50k", "GND", 250e3, "2.5e+09 * Vout / (R + 0)"),
    # SNVS783K eq. 1, the resistor to VIN: 5 V / (9e-11 * 100 kohm)
    ("LM5017MRX/NOPB", "RON", "100k", "IN", 555.6e3,
     "1.1111e+10 * Vout / (R + 0)")])
def test_a_buck_whose_resistor_equation_has_a_power_or_vout(
        tmp_path_factory, mpn, pin, ohms, end, fsw, eqn):
    """The TPS54560B's equation raises the resistor to 0.991, and the LM5164
    and LM5017 are constant on-time: their frequency goes with the output
    voltage too."""
    bg = _board(tmp_path_factory, f"rt{mpn[:6]}", _cap_tap("22uF")
                + _rpart("U9", 30, [("IN", "VIN"), ("/SW", "SW"), ("/RT", pin),
                                    ("GND", "GND")], mpn)
                + _rpart("L9", 36, [("PWR", ""), ("/SW", "")], "10uH")
                + _rpart("R9", 40, [("/RT", ""), (end, "")], ohms))
    rip = check_current.cap_ripple(bg, "PWR", ["C2"], {
        "voltages": [{"net": "IN", "voltage": 24}, {"net": "PWR", "voltage": 5},
                     {"net": "GND", "voltage": 0}]})
    term, = rip["terms"]
    assert term["inputs"]["fsw_hz"] == pytest.approx(fsw, rel=1e-3)
    assert f"fsw = {eqn} (TI S" in term["inputs"]["fsw_source"]
    assert rip["amps"] == pytest.approx(
        5 * (1 - 5 / 24) / (10e-6 * fsw) / 12 ** 0.5, rel=1e-3)


@pytest.mark.parametrize("name,khz,want", [
    ("", 600, (600e3, "buck block fsw_khz")),
    ("", None, "its pads have no names in the board file"),
    ("RT", 600, "isn't one fitted resistor to ground")])
def test_a_resistor_row_on_a_chip_with_no_pin_names(
        tmp_path_factory, name, khz, want):
    """No pin names in the board file, and no reference/part_pinouts.yaml row
    for this footprint: the row can't find the RT resistor, so the declared
    600 kHz still counts. With names, a missing resistor is a gap whatever is
    declared."""
    bg = _board(tmp_path_factory, f"noname{name}{khz}", _cap_tap("22uF")
                + _rpart("U9", 30, [("IN", ""), ("/SW", ""), ("/RT", name),
                                    ("GND", "")], "TPS54360DDAR"))
    op = {"vout_v": 5.3, **({"fsw_khz": khz} if khz else {})}
    got = check_current._known_fsw(
        bg, "U9", 5.3, [{"topology": "buck", "operating_point": op}], "buck")
    assert want in got if isinstance(want, str) else got == want


def test_an_on_time_resistor_on_the_wrong_net_gives_no_frequency(
        tmp_path_factory):
    """The LM5017's resistor goes to VIN: one to ground sets nothing."""
    bg = _board(tmp_path_factory, "ronGND", _cap_tap("22uF")
                + _rpart("U9", 30, [("IN", "VIN"), ("/SW", "SW"),
                                    ("/RT", "RON"), ("GND", "RTN")], "LM5017MR")
                + _rpart("R9", 40, [("/RT", ""), ("GND", "")], "100k"))
    row = check_current._fsw_row(bg, "U9", check_current.fsw_rows())
    got = check_current.row_fsw(bg, "U9", row, 5.0)
    assert "isn't one fitted resistor to VIN (parts on it: R9)" in got


@pytest.mark.parametrize("sync", [False, True])
def test_boost_output_cap_reads_lm3478_eq32(tmp_path_factory, sync):
    """LM3478 eq. 32, 33 at D = 1 - 5 / 12, Iout 0.5 A, dI = D * Vin / (2 L fsw)."""
    bg = _boost_board(tmp_path_factory, f"bstout{sync}", True, sync)
    rip = check_current.cap_ripple(bg, "PWR", ["C2"], _boost_cons(True))
    d = 1 - 5 / 12
    di = d * 5 / (2 * 10e-6 * 500e3)
    term, = rip["terms"]
    assert term["from"] == "U9" and "eq. 32, 33" in term["formula"]
    assert rip["amps"] == pytest.approx(
        ((1 - d) * (0.25 * d / (1 - d) ** 2 + di ** 2 / 3)) ** 0.5)


@pytest.mark.parametrize("cap_on_output,changes,missing", [
    (False, {"fsw_khz": 0}, "switching frequency"),
    (True, {"fsw_khz": 0}, "switching frequency"),
    (True, {"power": False}, "power entry"),
])
def test_boost_names_its_missing_input(tmp_path_factory, cap_on_output, changes,
                                       missing):
    """A boost with no fsw, or an output rail with no Iout, stays unjudged and
    names the input to add."""
    bg = _boost_board(tmp_path_factory, f"bstmiss{cap_on_output}{len(changes)}",
                      cap_on_output)
    rip = check_current.cap_ripple(bg, "PWR", ["C2"],
                                   _boost_cons(cap_on_output, **changes))
    assert "amps" not in rip and missing in rip["why"]


@pytest.mark.parametrize("iout,fails", [(8.0, True), (0.5, False)])
def test_planted_boost_output_strip_fails_at_its_ripple(tmp_path_factory, iout,
                                                       fails):
    """Planted: a boost's output cap at 8 A out carries ~9.5 A RMS, which the
    1 A strip can't. Its quiet twin at 0.5 A out (~0.6 A) passes. Before #816
    both stayed unjudged as a boost."""
    bg = _boost_board(tmp_path_factory, f"bstplant{iout}", True)
    entry = {"net": "PWR", "current_a": 1.0, "via_amps": 100.0}
    vs, facts = check_current.check_net(bg, entry, cons=_boost_cons(True, iout))
    found = [v for v in _kinds(vs, "undersized_track") if "ripple" in v["msg"]]
    assert bool(found) == fails
    if fails:
        assert found[0]["severity"] == "error" and "LM3478" in found[0]["msg"]
    assert not [u for u in facts.get("unjudged", []) if u.get("refs") == ["C2"]]
    rip = check_current.cap_ripple(bg, "PWR", ["C2"], _boost_cons(True, iout))
    assert rip["amps"] == pytest.approx(iout * (7 / 5) ** 0.5, rel=0.02)


def test_boost_with_unnamed_pads_reads_its_ripple_as_a_boost(tmp_path_factory):
    """PCB-0021-A's TPS61023 has no pin names in the board file: its pins come
    from reference/part_pinouts.yaml. 3.6 V to 5 V, 1 uH, 1 MHz, 1 A out:
    D = 0.28, dI / 2 = 0.504 A, so the output cap carries
    sqrt(0.72 * (0.28 / 0.72^2 + 0.504^2 / 3)) = 0.671 A RMS."""
    ic = _rpart("U2", 30, [("/FB", ""), ("/EN", ""), ("IN", ""), ("GND", ""),
                           ("/SW", ""), ("PWR", "")], "TPS61023DRLR")
    bg = _board(tmp_path_factory, "unnamedboost", _cap_tap("22uF")
                + ic.replace('"t:U"', '"aiee:SOT-563_L1.6-W1.2"')
                + _rpart("L1", 40, [("IN", ""), ("/SW", "")], "1uH"))
    volts = {"IN": 3.6, "PWR": 5.0, "GND": 0.0}
    cons = {"power": [{"net": "PWR", "current_a": 1.0}], "blocks": []}
    assert check_current._boost_rails(bg, "IN", "/SW", volts) == ["PWR"]
    term, = check_current._boost_outputs(bg, "PWR", volts, cons)
    assert term["from"] == "U2"
    assert term["amps"] == pytest.approx(0.671, abs=1e-3)


def test_buck_beside_a_boost_block_is_still_a_buck(tmp_path_factory):
    """#816's L201: a boost block whose vin_v is this buck's Vout made the
    buck's inductor read as a boost's, leaving its output cap unjudged."""
    bg = _board(tmp_path_factory, "l201", _cap_tap("22uF")
                + _rpart("U9", 30, [("HV", "VIN"), ("/SW", "SW")])
                + _rpart("L9", 34, [("/SW", ""), ("PWR", "")], "10uH"))
    cons = {"voltages": [{"net": "HV", "voltage": 24}, {"net": "PWR", "voltage": 5}],
            "blocks": [{"topology": "buck", "operating_point": {
                "vin_v": 24, "vout_v": 5, "fsw_khz": 500}},
                {"topology": "boost", "operating_point": {"vin_v": 5, "vout_v": 12}}]}
    rip = check_current.cap_ripple(bg, "PWR", ["C2"], cons)
    term, = rip["terms"]
    assert term["from"] == "U9" and "AN4067" in term["formula"]
    assert rip["amps"] == pytest.approx(5 * (1 - 5 / 24) / (10e-6 * 500e3) / 12 ** 0.5)


# ---- run time budget: a net still running at the deadline is not_judged
# `timeout`, never a silent rc failure; nets finished before it keep theirs

def _expire_on(monkeypatch, net):
    """check_net that finds the budget already spent when it reaches `net`."""
    real = check_current.check_net

    def check_net(bg, entry, cons=None, *rest):
        if entry["net"] == net:
            check_current._DEADLINE[0] = 0.0
        return real(bg, entry, cons, *rest)
    monkeypatch.setattr(check_current, "check_net", check_net)


def test_budget_runout_lists_the_net_as_timeout(tmp_path_factory,
                                                monkeypatch):
    bg = _board(tmp_path_factory, "budget", _GND_RETURN_BODY)
    full = _run_cli(bg, [{"net": "VBUS", "current_a": 5.0}])
    assert any(v["net"] == "GND" for v in full["violations"])
    _expire_on(monkeypatch, "GND")
    payload = _run_cli(bg, [{"net": "VBUS", "current_a": 5.0}])
    assert payload["timed_out_nets"] == ["GND"]
    msg = [n for n in payload["not_judged"] if n.startswith("timeout: ")]
    assert len(msg) == 1 and "GND" in msg[0] and "while judging" in msg[0]
    assert "--time-budget" in msg[0]
    # VBUS was finished first: its findings and its checked row stand
    assert [v for v in payload["violations"] if v["net"] == "VBUS"] == \
        [v for v in full["violations"] if v["net"] == "VBUS"]
    assert not any(v["net"] == "GND" for v in payload["violations"])
    assert [c["net"] for c in payload["checked"]] == ["VBUS"]
    assert check_current._DEADLINE[0] is None


def test_budget_runout_skips_the_nets_after_it(tmp_path_factory,
                                               monkeypatch):
    bg = _board(tmp_path_factory, "budget1", _GND_RETURN_BODY)
    _expire_on(monkeypatch, "VBUS")
    payload = _run_cli(bg, [{"net": "VBUS", "current_a": 5.0}])
    assert payload["timed_out_nets"] == ["VBUS", "GND"]
    assert payload["violations"] == [] and payload["checked"] == []
    assert payload.get("nothing_to_judge") is None
    msgs = [n for n in payload["not_judged"] if n.startswith("timeout: ")]
    assert "while judging" in msgs[0] and "before reaching it" in msgs[1]


def test_a_net_left_unjudged_fails_the_release_gate(tmp_path_factory,
                                                    monkeypatch):
    """#2089: the check said pass with the ground net never judged. Under
    --strict each such net is an error of its own; mid-pipeline it stays in
    not_judged."""
    import gate
    import verify_all
    bg = _board(tmp_path_factory, "budgetgate", _GND_RETURN_BODY)
    _expire_on(monkeypatch, "VBUS")
    payload = _run_cli(bg, [{"net": "VBUS", "current_a": 5.0}])
    assert payload["status"] == "pass"
    row = {"name": "check_current", "report": None, "error": None,
           "nothing_to_judge": None, **{k: payload.get(k) for k in (
               "status", "counts", "violations", "not_judged",
               "timed_out_nets")}}
    m = verify_all.merge(bg.path, [row], {}, True)
    left = [v for v in m["violations"] if v["kind"] == "power_net_unjudged"]
    assert [v["net"] for v in left] == ["VBUS", "GND"]
    assert all(v["severity"] == "error" for v in left)
    assert m["coverage"]["failed"] == ["check_current"]
    g = {"strict": False, "fail_severities": ["error"], "max_count": 0}
    assert gate.evaluate("verify", g, m)["status"] == "fail"
    m = verify_all.merge(bg.path, [row], {}, False)
    assert m["violations"] == [] and m["coverage"]["not_judged"]


def test_a_ground_listed_first_is_judged_last(tmp_path_factory, monkeypatch):
    """A 10-layer card listed its 16 A ground first: the ground alone spent
    the 600 s and none of the 31 supplies after it was judged."""
    bg = _board(tmp_path_factory, "budgetgnd", _GND_RETURN_BODY)
    _expire_on(monkeypatch, "GND")
    payload = _run_cli(bg, [{"net": "GND", "current_a": 5.0},
                            {"net": "VBUS", "current_a": 5.0}])
    assert [c["net"] for c in payload["checked"]] == ["VBUS"]
    assert payload["timed_out_nets"] == ["GND"]


def test_budget_default_sits_under_the_harness_cap(tmp_path_factory):
    assert 0 < check_current.TIME_BUDGET_S < 900
    bg = _board(tmp_path_factory, "budget0", _GND_RETURN_BODY)
    cons = bg.path.parent / "cons.json"
    cons.write_text(json.dumps({"power": [{"net": "VBUS", "current_a": 5.0}]}),
                    encoding="utf-8")
    payload = check_current.run(["--pcb", str(bg.path), "--constraints",
                                 str(cons), "--time-budget", "0"])[0]
    assert "timed_out_nets" not in payload


def test_pour_geometry_is_built_once(tmp_path_factory):
    """zone_fill and fill_on hand back the same union each time, so the pour
    stages share it instead of re-unioning the zones per track and stage."""
    bg = _board(tmp_path_factory, "fillonce", PLANE_FED_BODY)
    z = bg.zones_of("+3V3")[0]
    assert z.fill_on("B.Cu") is z.fill_on("B.Cu")
    assert bg.zone_fill("+3V3", "B.Cu") is bg.zone_fill("+3V3", "B.Cu")
    t = bg.tracks_of("+3V3")[0] if bg.tracks_of("+3V3") else None
    if t is not None:
        first = check_current.covered_by_own_copper(bg, "+3V3", t)
        assert check_current.covered_by_own_copper(bg, "+3V3", t) == first


def test_parts_without_matches_the_whole_union(tmp_path_factory):
    """_track_split's part-local rebuild gives the same copper as unioning
    the layer again without the track, for every track of the net."""
    for name, body in (("cwo1", PLANE_FED_BODY), ("cwo2", _GND_RETURN_BODY)):
        bg = _board(tmp_path_factory, name, body)
        seen = 0
        for net in sorted(bg.nets):
            for t in bg.tracks_of(net):
                l = t.layer
                got = check_current._parts_without(bg, net, l, t)
                fast = unary_union([g for g, _ in got])
                slow = geom._union(
                    [x.poly for x in bg.tracks_of(net, l) if x is not t]
                    + [p.poly for p in bg.pads_of(net, l)]
                    + [v.poly for v in bg.vias_of(net, l)]
                    + [z.fill_on(l) for z in bg.zones_of(net, l)])
                assert fast.symmetric_difference(slow).area < 1e-9
                def parts(c):
                    return [x for x in getattr(c, "geoms", [c])
                            if x.geom_type == "Polygon" and not x.is_empty]
                assert len(got) == len(parts(slow))
                seen += 1
        assert seen


# ---- a pour that splits into many groups (#2089) ----------------------------
# A tester's ground pour split into 215 groups; each cost one graph of the
# whole net and kept it, so the run took 5.6 GB and never finished.

def _comb(n: int = 5) -> str:
    """n wide squares in a row, joined by 0.4 mm necks: a via and an
    undeclared part in each."""
    pts = [(0.5, 0.5)]
    for i in range(n):
        x = 0.5 + 4 * i
        pts += [(x, 0.5), (x + 3, 0.5)]
        pts += [(x + 3, 1.8), (x + 4, 1.8)] if i < n - 1 else []
    top = [(x, 4.5 - y) for x, y in reversed(pts)]
    xy = " ".join(f"(xy {x} {y})" for x, y in pts[1:] + top[:-1])
    body = (f'  (zone (net "GND") (layer "F.Cu")\n    (polygon (pts {xy}))\n'
            f'    (filled_polygon (layer "F.Cu") (pts {xy})))\n')
    for i in range(n):
        body += _via(1.5 + 4 * i, 1.5, "GND") \
            + _smd(f"U{i + 1}", 2.5 + 4 * i, 3, "F.Cu", "GND")
    return body


def _comb_sides(tmp_path_factory, monkeypatch, name):
    bg = _board(tmp_path_factory, name, _comb())
    built = []
    real = check_current._copper_graph

    def graph(*a, **k):
        built.append(1)
        return real(*a, **k)
    monkeypatch.setattr(check_current, "_copper_graph", graph)
    fill = bg.zone_fill("GND", "F.Cu")
    sides = check_current._neck_sides(bg, "GND", "F.Cu", fill, 1.5, {})
    assert sides is not None and len(sides.keys) == 5
    return bg, fill, sides, built


def test_a_split_pour_builds_only_the_sides_it_needs(tmp_path_factory,
                                                     monkeypatch):
    bg, fill, _, built = _comb_sides(tmp_path_factory, monkeypatch, "comb1")
    assert built == []                   # nothing before a caller asks
    # two sides of unknown load settle it: no bound, three sides never built
    assert check_current.neck_leaf_bound(bg, "GND", "F.Cu", fill, 1.5,
                                         {}) is None
    assert len(built) == 2
    # two sides holding a source settle this one, on the sides already built
    every = {f"U{i}" for i in range(1, 6)}
    assert check_current.neck_branch(bg, "GND", "F.Cu", fill, 1.5, {},
                                     (every, set(), set())) is None
    assert len(built) == 2


def test_the_sides_are_each_square_and_keep_no_graph(tmp_path_factory,
                                                     monkeypatch):
    bg, _, sides, built = _comb_sides(tmp_path_factory, monkeypatch, "comb2")
    got = list(sides)
    assert sorted(sorted(refs) for refs, _ in got) == \
        [[f"U{i}"] for i in range(1, 6)]
    assert list(sides) == got and len(built) == 5       # built once each
    # an end square meets one neighbour, a middle one two
    assert sorted((min(refs), clean()) for refs, clean in got) == [
        ("U1", True), ("U2", False), ("U3", False), ("U4", False),
        ("U5", True)]
    # what a side holds on to is its own copper, not the whole net's
    whole = bg.net_copper("GND", "F.Cu").area
    for _, clean in list(sides._side(k) for k in sides.keys):
        [kept] = [c.cell_contents for c in clean.__closure__
                  if hasattr(c.cell_contents, "args")]
        assert sum(g.area for _, g in kept.args[1]) < whole / 3


def test_graph_hits_match_a_plain_scan(tmp_path_factory):
    """The per-part lookup gives each via and pad the nodes that a scan of
    every node finds, walls and a dropped track included."""
    for name, body in (("hit1", PLANE_FED_BODY), ("hit2", _GND_RETURN_BODY),
                       ("hit3", _comb())):
        bg = _board(tmp_path_factory, name, body)
        for net in sorted(bg.nets):
            items = bg.vias_of(net) + bg.pads_of(net)
            if not items:
                continue
            wall = {"F.Cu": items[0].poly.buffer(0.8)}
            for walls, drop in [(None, None), (wall, None)] + [
                    (w, t) for t in bg.tracks_of(net) for w in (None, wall)]:
                nodes, _, hits = check_current._copper_graph(
                    bg, net, walls, drop=drop)
                for it in items:
                    assert sorted(hits(it)) == [
                        i for i, (l, g) in enumerate(nodes)
                        if l in it.layers and g.intersects(it.poly)]


# ---- pour_neckdown is reported at the neck (#1338) --------------------------
# The position used to be representative_point() of the first eroded piece:
# a point in wide copper, which moved when unrelated copper (another net's
# via cut-out) changed the piece's widest scan line.

_NECK_VIAS = "".join(
    f'  (via (at {x} {y}) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") '
    f'(net "PWR"))\n' for x, y in ((2, 2), (2, 8), (18, 2), (18, 8)))


def _necked_plane(neck_w: float, hole: bool):
    """Two 9 x 10 mm blocks joined at y=5 by a 1 mm long strip `neck_w`
    wide (x 9..10); `hole` cuts a 1.2 mm round hole far from it, at (4, 5)."""
    from shapely.geometry import Polygon, box
    h = neck_w / 2.0
    plane = box(0, 0, 9, 10).union(box(9, 5 - h, 10.0, 5 + h)) \
        .union(box(10, 0, 19, 10))
    if hole:
        plane = plane.difference(Point(4, 5).buffer(0.6))
    assert isinstance(plane, Polygon)
    return plane


@pytest.fixture(scope="module")
def neck_bg(tmp_path_factory):
    return _board(tmp_path_factory, "neckpos", _NECK_VIAS)


@pytest.mark.parametrize("hole", [True, False])
def test_pour_neck_position_at_the_neck(neck_bg, hole):
    """Planted fault: a 0.5 mm neck between two via groups is reported
    within 0.3 mm of the neck, with or without a far hole."""
    width, pos = check_current.pour_neck(
        neck_bg, "PWR", "F.Cu", _necked_plane(0.5, hole), 1.0)
    assert width == pytest.approx(0.5, abs=0.02)
    assert Point(pos).distance(Point(9.5, 5)) <= 0.3, pos


def test_pour_neck_position_ignores_far_copper(neck_bg):
    """The far hole changes the wide copper, not the neck: same position."""
    _, a = check_current.pour_neck(neck_bg, "PWR", "F.Cu",
                                   _necked_plane(0.5, True), 1.0)
    _, b = check_current.pour_neck(neck_bg, "PWR", "F.Cu",
                                   _necked_plane(0.5, False), 1.0)
    assert Point(a).distance(Point(b)) <= 0.01, (a, b)


def test_pour_neck_quiet_when_strip_is_wide(neck_bg):
    """Quiet twin: the same plane with a 1.5 mm strip carries 1.0 mm."""
    assert check_current.pour_neck(
        neck_bg, "PWR", "F.Cu", _necked_plane(1.5, True), 1.0) is None


def test_pour_neck_position_at_a_cut_off_via(tmp_path_factory):
    """A via on a 0.3 mm finger is cut off before any two pieces split:
    the neck is reported at that via, not in the wide copper."""
    from shapely.geometry import box
    bg = _board(tmp_path_factory, "neckfinger", "".join(
        f'  (via (at {x} {y}) (size 0.3) (drill 0.15) (layers "F.Cu" "B.Cu") '
        f'(net "PWR"))\n' for x, y in ((2, 5), (12, 5))))
    plane = box(0, 0, 9, 10).union(box(9, 4.85, 12.15, 5.15))
    width, pos = check_current.pour_neck(bg, "PWR", "F.Cu", plane, 1.0)
    assert width < 0.35
    assert pos[0] > 9.0, pos


# ---- a neck names the parts on its sides (#1772) ----------------------------

def _split_neck(tmp_path_factory, name, neck_w, cut=0.0, current=2.0):
    """The _necked_plane as a real fill, a part on each block. `cut` mm of the
    left block's edge is gone, as beside another net's track, so the strip
    is that much longer."""
    from shapely.geometry import box
    plane = _necked_plane(neck_w, False)
    if cut:
        plane = plane.difference(box(9 - cut, 0, 9, 5 - neck_w / 2)) \
            .difference(box(9 - cut, 5 + neck_w / 2, 9, 10))
    pts = " ".join(f"(xy {x:.3f} {y:.3f})" for x, y in plane.exterior.coords)
    pad = '    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "PWR"))\n'
    zone = ('  (zone (net "PWR") (layer "F.Cu")\n'
            f"    (polygon (pts {pts}))\n"
            f'    (filled_polygon (layer "F.Cu") (pts {pts})))\n')
    bg = _board(tmp_path_factory, name, _NECK_VIAS + zone
                + _fp("U1", 4, 7, pad) + _fp("U2", 16, 7, pad))
    vs, _ = check_current.check_net(bg, {"net": "PWR", "current_a": current})
    return _kinds(vs, "pour_neckdown")


def _split_waiver(v):
    return {"kind": "pour_neckdown", "net": "PWR", "reason": "r",
            "approved": "someone, 2026-12-26",
            **{k: v[k] for k in ("split", "neck_mm", "current_a")}}


def test_split_waiver_follows_the_neck_when_it_moves(tmp_path_factory):
    """The planted fault: another net's track beside the strip moves the
    reported point, so a waiver on `pos` is lost; the parts on each side are
    the same."""
    (v,) = _split_neck(tmp_path_factory, "splita", 0.4)
    assert v["split"] == [["U1"], ["U2"]]
    (moved,) = _split_neck(tmp_path_factory, "splitb", 0.4, cut=0.8)
    assert math.dist(v["pos"], moved["pos"]) > 0.01
    w = _split_waiver(v)
    assert not gate.waiver_matches(
        {"kind": w["kind"], "net": "PWR", "pos": v["pos"], "reason": "r",
         "approved": w["approved"]}, moved)
    assert gate.waiver_matches(w, v) and gate.waiver_matches(w, moved)


def test_split_waiver_stops_at_a_worse_neck(tmp_path_factory):
    """Narrower copper, more current or other parts need a new approval."""
    (v,) = _split_neck(tmp_path_factory, "splitc", 0.4)
    w = _split_waiver(v)
    (thin,) = _split_neck(tmp_path_factory, "splitd", 0.25)
    assert thin["split"] == v["split"] and not gate.waiver_matches(w, thin)
    (more,) = _split_neck(tmp_path_factory, "splite", 0.4, current=2.5)
    assert more["split"] == v["split"] and not gate.waiver_matches(w, more)
    assert not gate.waiver_matches(w, {**v, "split": [["U1"], ["U3"]]})
    assert not gate.waiver_matches(w, {k: x for k, x in v.items()
                                       if k != "split"})


@pytest.mark.parametrize("bad", [
    {"split": "U1"}, {"split": [["U1"]]}, {"split": [["U1"], []]},
    {"split": [["U1"], [2]]}, {"neck_mm": None}, {"neck_mm": True},
    {"current_a": 0}, {"current_a": float("nan")}])
def test_split_waiver_shape(bad):
    w = {"kind": "pour_neckdown", "net": "PWR", "reason": "r",
         "approved": "someone, 2026-12-26", "split": [["U1"], ["U2"]],
         "neck_mm": 0.4, "current_a": 2.0}
    assert releaselib.waiver_shape_problem(w) is None
    assert "split" in releaselib.waiver_shape_problem({**w, **bad})


# ---- layout checks (#1586) --------------------------------------------------

def _fp(ref: str, x: float, y: float, pads: str, lib: str = "t:P") -> str:
    return (f'  (footprint "{lib}" (at {x} {y}) (layer "F.Cu")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0))\n{pads})\n')


def _spad(num, x, y, net, size="2 2", extra="", func=""):
    pf = f' (pinfunction "{func}")' if func else ""
    return (f'    (pad "{num}" smd rect (at {x} {y}) (size {size}) '
            f'(layers "F.Cu") (net "{net}"){pf}{extra})\n')


def _seg(x0, y0, x1, y1, net, w=0.3, layer="F.Cu"):
    return (f'  (segment (start {x0} {y0}) (end {x1} {y1}) (width {w}) '
            f'(layer "{layer}") (net "{net}"))\n')


def _fill(net, pts, layer="F.Cu"):
    xy = " ".join(f"(xy {x} {y})" for x, y in pts)
    return (f'  (zone (net "{net}") (layer "{layer}")\n'
            f'    (polygon (pts {xy}))\n'
            f'    (filled_polygon (layer "{layer}") (pts {xy})))\n')


def _new_kinds(payload, kind):
    return [v for v in payload["violations"] if v["kind"] == kind]


# L1 pad 1 (9..11 x 4..6) reaches the VIN pour only through one 0.2 mm spoke
# across a 0.5 mm relief gap.
_RELIEF = (_fill("VIN", [(0, 0), (8.5, 0), (8.5, 4.9), (9.2, 4.9), (9.2, 5.1),
                         (8.5, 5.1), (8.5, 10), (0, 10)])
           + _via(2, 3, "VIN") + _via(2, 7, "VIN")
           + "{l1}")


@pytest.mark.parametrize("solid", [False, True])
def test_relief_spokes_on_a_power_pad(tmp_path_factory, solid):
    extra = " (zone_connect 2)" if solid else ""
    l1 = _fp("L1", 0, 0, _spad(1, 10, 5, "VIN", extra=extra)
             + _spad(2, 14, 5, "/SW"))
    bg = _board(tmp_path_factory, f"relief{solid}", _RELIEF.format(l1=l1))
    payload = _run_cli(bg, [{"net": "VIN", "current_a": 5.0, "source": "L1"}])
    found = _new_kinds(payload, "relief_on_power_pad")
    if solid:
        assert found == []
    else:
        assert len(found) == 1 and found[0]["pads"] == ["L1.1"]
        assert found[0]["spoke_mm"] == pytest.approx(0.2, abs=0.02)
        assert found[0]["required_mm"] > found[0]["spoke_mm"]


def _etch_board(tmp_path_factory, name, width):
    body = (_fp("J1", 0, 0, _spad(1, 2, 5, "+5V"))
            + _fp("U1", 0, 0, _spad(1, 18, 5, "+5V"))
            + _seg(2, 5, 18, 5, "+5V", w=width))
    return _board(tmp_path_factory, name, body)


def test_etch_tolerance_flags_a_track_at_the_ipc_floor(tmp_path_factory):
    bg = _etch_board(tmp_path_factory, "etchfloor", 0.5)   # 1 A needs 0.5
    power = [{"net": "+5V", "current_a": 1.0, "source": "J1"}]
    found = _new_kinds(_run_cli(bg, power), "etch_derated_track")
    assert len(found) == 1
    assert found[0]["etched_mm"] == pytest.approx(0.45)
    assert found[0]["etch_tolerance_mm"] == 0.05
    cons = bg.path.parent / "cons.json"
    off = check_current.run(["--pcb", str(bg.path), "--constraints", str(cons),
                             "--etch-tolerance", "0"])[0]
    assert _new_kinds(off, "etch_derated_track") == []


def test_etch_tolerance_passes_a_track_with_margin(tmp_path_factory):
    bg = _etch_board(tmp_path_factory, "etchwide", 0.6)
    power = [{"net": "+5V", "current_a": 1.0, "source": "J1"}]
    assert _new_kinds(_run_cli(bg, power), "etch_derated_track") == []


def _neck_pour(half):
    """Vias in a wide pour at x<8; a strip 2*half wide runs to L1's pad."""
    return _fill("VIN", [(0, 0), (8, 0), (8, 5 - half), (10, 5 - half),
                         (10, 4), (12, 4), (12, 6), (10, 6), (10, 5 + half),
                         (8, 5 + half), (8, 10), (0, 10)])


@pytest.mark.parametrize("half,fires", [(0.15, True), (0.75, False)])
def test_pour_necks_on_the_way_to_a_carrying_pad(tmp_path_factory, half, fires):
    body = (_neck_pour(half) + _via(2, 3, "VIN") + _via(2, 7, "VIN")
            + _fp("L1", 0, 0, _spad(1, 11, 5, "VIN", extra=" (zone_connect 2)")
                  + _spad(2, 15, 5, "/SW")))
    bg = _board(tmp_path_factory, f"neckpad{fires}", body)
    payload = _run_cli(bg, [{"net": "VIN", "current_a": 2.0, "source": "L1",
                             "via_amps": 5}])
    assert not _new_kinds(payload, "pour_neckdown")    # via to via is wide
    found = _new_kinds(payload, "pour_neck_pad")
    assert bool(found) is fires
    if fires:
        assert "L1.1" in found[0]["pads"]


@pytest.mark.parametrize("near,fires", [([16, 9], True), ([10, 5], False)])
def test_override_disc_with_no_copper_is_stale(tmp_path_factory, near, fires):
    bg = _etch_board(tmp_path_factory, f"stale{fires}", 0.8)
    power = [{"net": "+5V", "current_a": 1.0, "source": "J1",
              "overrides": [{"near": near, "radius_mm": 0.5,
                             "current_a": 0.5}]}]
    found = _new_kinds(_run_cli(bg, power), "stale_override")
    assert bool(found) is fires
    if fires:
        assert found[0]["near"] == near


def _tht(num, x, y, net, drill):
    return (f'    (pad "{num}" thru_hole circle (at {x} {y}) '
            f'(size {drill + 0.8} {drill + 0.8}) (drill {drill}) '
            f'(layers "*.Cu") (net "{net}"))\n')


@pytest.mark.parametrize("connector", [False, True])
def test_wire_entry_pad_too_small_for_the_rail(tmp_path_factory, connector):
    body = (_fp("TP1", 0, 0, _tht(1, 3, 5, "VBAT", 0.8))
            + _fp("U1", 0, 0, _spad(1, 15, 5, "VBAT"))
            + _seg(3, 5, 15, 5, "VBAT", w=6.0))
    if connector:
        body += _fp("J1", 0, 0, _tht(1, 3, 8, "VBAT", 1.2))
    bg = _board(tmp_path_factory, f"wire{connector}", body)
    found = _new_kinds(_run_cli(bg, [{"net": "VBAT", "current_a": 10.0}]),
                       "entry_wire_undersized")
    if connector:
        assert found == []
    else:
        # a 0.8 mm hole takes 22 AWG (0.645 mm + 0.15): 7 A in chassis wiring
        assert len(found) == 1 and found[0]["severity"] == "error"
        assert found[0]["wire_a"] == 7.0
        assert found[0]["entry_pads"][0]["awg"] == 22


def _sw_buck(extra: str) -> str:
    """U1's SW pin to L1 along y=5; extra copper on /SW or a feedback net."""
    return (_fp("U1", 0, 0, _spad(1, 10, 5, "/SW", size="1 1", func="SW")
                + _spad(2, 10, 2, "/FB", size="1 1", func="FB"))
            + _fp("L1", 0, 0, _spad(1, 16, 5, "/SW") + _spad(2, 19, 5, "+5V"))
            + _seg(10, 5, 16, 5, "/SW", w=1.0) + extra)


@pytest.mark.parametrize("on_node,fires", [(False, True), (True, False)])
def test_test_point_spur_on_a_switch_node(tmp_path_factory, on_node, fires):
    if on_node:      # the test point sits on the node track itself
        tp = _fp("TP1", 0, 0, _spad(1, 13, 5, "/SW", size="1 1"))
    else:            # 3 mm of track off the middle of the node track
        tp = (_fp("TP1", 0, 0, _spad(1, 13, 8, "/SW", size="1 1"))
              + _seg(13, 5, 13, 8, "/SW"))
    bg = _board(tmp_path_factory, f"spur{on_node}", _sw_buck(tp))
    found = _new_kinds(_run_cli(bg, [{"net": "+5V", "current_a": 1.0,
                                      "source": "L1"}]), "switch_node_spur")
    assert bool(found) is fires
    if fires:
        assert found[0]["refs"] == ["TP1"]
        assert found[0]["spur_mm"] == pytest.approx(3.0)


@pytest.mark.parametrize("y,fires", [(6.0, True), (8.5, False)])
def test_feedback_track_beside_a_switch_node(tmp_path_factory, y, fires):
    # the /FB track runs from U1's FB pin out to R1 past the node track
    fb = (_seg(10, 2, 8, 2, "/FB", w=0.2) + _seg(8, 2, 8, y, "/FB", w=0.2)
          + _seg(8, y, 15, y, "/FB", w=0.2)
          + _fp("R1", 0, 0, _spad(1, 15.5, y, "/FB", size="0.6 0.6")))
    bg = _board(tmp_path_factory, f"prox{fires}", _sw_buck(fb))
    found = _new_kinds(_run_cli(bg, [{"net": "+5V", "current_a": 1.0,
                                      "source": "L1"}]),
                       "switch_node_proximity")
    assert bool(found) is fires
    if fires:
        assert found[0]["victim"] == "/FB" and found[0]["net"] == "/SW"
        assert found[0]["gap_mm"] < 2.0


def test_load_switch_output_named_sw_is_not_a_switch_node(tmp_path_factory):
    """+48V_SW behind an eFuse: no inductor on it, so no proximity check."""
    body = (_fp("U1", 0, 0, _spad(1, 10, 5, "+48V_SW", size="1 1", func="OUT")
                + _spad(2, 10, 2, "/FB", size="1 1", func="FB"))
            + _seg(10, 5, 16, 5, "+48V_SW", w=1.0)
            + _seg(10, 2, 8, 2, "/FB", w=0.2) + _seg(8, 2, 8, 6, "/FB", w=0.2)
            + _seg(8, 6, 15, 6, "/FB", w=0.2))
    bg = _board(tmp_path_factory, "loadsw", body)
    payload = _run_cli(bg, [{"net": "+48V_SW", "current_a": 1.0,
                             "source": "U1"}])
    assert _new_kinds(payload, "switch_node_proximity") == []


@pytest.mark.parametrize("vias,fires", [(1, True), (2, False)])
def test_regulator_ground_through_one_via(tmp_path_factory, vias, fires):
    gnd = (_seg(10, 8, 12, 8, "GND", w=0.5) + _via(12, 8, "GND")
           + (_seg(10, 8, 10, 9.5, "GND", w=0.5) + _via(10, 9.5, "GND")
              if vias == 2 else "")
           + _fill("GND", [(0, 0), (20, 0), (20, 10), (0, 10)], "B.Cu"))
    body = (_fp("U1", 0, 0, _spad(1, 10, 5, "/SW", size="1 1", func="SW")
                + _spad(2, 10, 8, "GND", size="1 1", func="GND"))
            + _fp("L1", 0, 0, _spad(1, 16, 5, "/SW") + _spad(2, 19, 5, "+5V"))
            + _seg(10, 5, 16, 5, "/SW", w=1.0) + gnd)
    bg = _board(tmp_path_factory, f"gndvia{vias}", body)
    found = _new_kinds(_run_cli(bg, [{"net": "+5V", "current_a": 1.0,
                                      "source": "L1"}]),
                       "regulator_gnd_single_via")
    assert bool(found) is fires
    if fires:
        assert found[0]["regulator"] == "U1" and found[0]["pads"] == ["U1.2"]


# ---- pour necks judged at the solved current (#2087) -----------------------

def _pinch_body(run: float, vias=(4.5, 17)) -> str:
    """A 20 x 4 mm F.Cu pour with a 0.5 mm web `run` long at x = 10; vias
    and a pad at each end, J3 left of the web too."""
    a, b = 10 - run / 2, 10 + run / 2
    pts = [(0, 0), (a, 0), (a, 1.75), (b, 1.75), (b, 0), (20, 0), (20, 4),
           (b, 4), (b, 2.25), (a, 2.25), (a, 4), (0, 4)]
    xy = " ".join(f"(xy {x} {y})" for x, y in pts)
    pads = "".join(f"""  (footprint "t:C" (at {x} 2) (layer "F.Cu")
    (property "Reference" "{ref}" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 0.6 3.6) (layers "F.Cu") (net "PWR")))
""" for ref, x in (("J1", 0.6), ("J3", 3.0), ("J2", 19.4)))
    holes = "".join(f"""  (via (at {x} 2) (size 0.6) (drill 0.3)
    (layers "F.Cu" "B.Cu") (net "PWR"))\n""" for x in vias)
    return f"""  (zone (net "PWR") (layer "F.Cu")
    (polygon (pts (xy 0 0) (xy 20 0) (xy 20 4) (xy 0 4)))
    (filled_polygon (layer "F.Cu") (pts {xy})))
{holes}{pads}"""


def _pinch_entry(at_j2: float, **extra) -> dict:
    return dict({"net": "PWR", "current_a": 3.0, "dt_c": 10, "cell_mm": 0.05,
                 "source_ref": "J1",
                 "sinks": [{"ref": "J2", "current_a": at_j2},
                           {"ref": "J3", "current_a": 3.0 - at_j2}]}, **extra)


@pytest.fixture(scope="module")
def pinch_bg(tmp_path_factory):
    return _board(tmp_path_factory, "pinch", _pinch_body(8.0))


def test_neck_nobody_draws_through_is_dropped(pinch_bg):
    """0.1 A of the 3 A crosses the web: an error at the whole budget, none
    once source_ref and sinks say so."""
    plain = {"net": "PWR", "current_a": 3.0, "dt_c": 10}
    vs, facts = check_current.check_net(pinch_bg, plain)
    assert [v["severity"] for v in _kinds(vs, "pour_neckdown")] == ["error"]
    assert "solved_necks" not in facts
    vs, facts = check_current.check_net(pinch_bg, _pinch_entry(0.1))
    assert _kinds(vs, "pour_neckdown") == []
    assert len(facts["solved_necks"]["replaced"]) == 1


def test_neck_carrying_its_current_stays_an_error(pinch_bg):
    vs, facts = check_current.check_net(pinch_bg, _pinch_entry(3.0))
    (v,) = _kinds(vs, "pour_neckdown")
    assert v["severity"] == "error" and v["solved"] is True
    assert v["current_a"] == pytest.approx(3.0, rel=0.03)
    assert v["neck_mm"] == pytest.approx(0.5, abs=0.01)
    assert v["required_mm"] > 1.0


def test_full_budget_neck_stays_when_the_solve_cannot_judge(pinch_bg):
    """Sinks that leave out part of the budget, or can't be reached: the
    full-budget error stays and the facts say why."""
    short = _pinch_entry(0.1, sinks=[{"ref": "J2", "current_a": 0.1}])
    vs, facts = check_current.check_net(pinch_bg, short)
    (v,) = _kinds(vs, "pour_neckdown")
    assert v["severity"] == "error" and "solved" not in v
    assert "0.1 A of the 3 A" in facts["solved_necks"]["why_not"]
    gone = _pinch_entry(0.1, sinks=[{"ref": "J9", "current_a": 3.0}])
    vs, facts = check_current.check_net(pinch_bg, gone)
    assert len(_kinds(vs, "pour_neckdown")) == 1
    assert facts["solved_necks"]["why_not"]


@pytest.fixture(scope="module")
def pad_pinch_bg(tmp_path_factory):
    """No via past the web, so only the pad test (pour_neck_pad) sees it."""
    return _board(tmp_path_factory, "padpinch", _pinch_body(8.0, (4.5,)))


def _necks(violations) -> list:
    return [v for v in violations if v["kind"].startswith("pour_neck")]


def test_pad_neck_is_judged_at_the_loads_past_it(pad_pinch_bg):
    """J3 draws before the web and J2 after it. 0.1 A of the 3 A crosses: a
    warning at the whole budget, none once the entry says who draws what."""
    plain = {"net": "PWR", "current_a": 3.0, "dt_c": 10}
    vs, facts = check_current.check_net(pad_pinch_bg, plain)
    assert "solved_necks" not in facts
    (v,) = _necks(vs)
    assert v["kind"] == "pour_neck_pad" and v["severity"] == "warning" and v["current_a"] == 3.0
    said = v["msg"]
    vs, facts = check_current.check_net(pad_pinch_bg, _pinch_entry(0.1))
    assert _necks(vs) == []
    assert "source_ref and sinks that add up to 3 A" in said
    assert [round(n["neck_mm"], 1)
            for n in facts["solved_necks"]["replaced"]] == [0.5]


def test_pad_neck_too_narrow_for_the_loads_past_it_is_found(pad_pinch_bg):
    vs, _ = check_current.check_net(pad_pinch_bg, _pinch_entry(2.5))
    (v,) = _necks(vs)
    assert v["kind"] == "pour_neckdown" and v["solved"] is True
    assert v["severity"] == "error"
    assert v["current_a"] == pytest.approx(2.5, rel=0.03)
    assert v["neck_mm"] == pytest.approx(0.5, abs=0.01)


def test_pad_neck_stays_when_the_solve_cannot_judge(pad_pinch_bg):
    short = _pinch_entry(0.1, sinks=[{"ref": "J2", "current_a": 0.1}])
    vs, facts = check_current.check_net(pad_pinch_bg, short)
    (v,) = _kinds(vs, "pour_neck_pad")
    assert v["current_a"] == 3.0
    assert "0.1 A of the 3 A" in facts["solved_necks"]["why_not"]


def test_a_net_solved_for_its_via_necks_is_not_solved_again(pinch_bg):
    """The first solve's findings cover the whole net: its pad necks go, and
    nothing is reported twice."""
    first = {"cell_mm": 0.05, "replaced": [
        {"layer": "F.Cu", "pos": [1, 1], "neck_mm": 0.4}]}
    neck = {"layer": "F.Cu", "pos": [2, 2], "neck_mm": 0.5, "msg": "neck"}
    found, facts = check_current.judge_necks_solved(
        pinch_bg, _pinch_entry(3.0), 3.0, [neck], first)
    assert found == []
    assert [n["neck_mm"] for n in facts["replaced"]] == [0.4, 0.5]


def _ball_field_body(run: float, track: float = 3.4) -> str:
    """J1's pour, a 1 mm neck `run` long, then a column of holes 0.65 mm wide
    on a 0.8 mm pitch, as a BGA's vias cut an inner pour: nine 0.15 mm webs
    side by side, all on the way to J2. The wide track makes the first grid
    too coarse to see them."""
    x = 6 + run
    boxes = [(0, 0, 6, 8), (6, 3.5, x, 4.5), (x, 0, x + 4, 8),
             (x + 4.6, 0, x + 10, 8)]
    boxes += [(x + 3.9, 0.725 + 0.8 * i, x + 4.7, 0.875 + 0.8 * i)
              for i in range(9)]
    fills = "".join(
        f"""    (filled_polygon (layer "F.Cu") (pts (xy {a} {b}) (xy {c} {b})
      (xy {c} {d}) (xy {a} {d})))\n""" for a, b, c, d in boxes)
    pads = "".join(f"""  (footprint "t:C" (at {at} 4) (layer "F.Cu")
    (property "Reference" "{ref}" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 0.8 7) (layers "F.Cu") (net "PWR")))
""" for ref, at in (("J1", 0.6), ("J2", x + 9.4)))
    vias = "".join(f"""  (via (at {at} 4) (size 0.6) (drill 0.3)
    (layers "F.Cu" "B.Cu") (net "PWR"))\n""" for at in (4.5, x + 1, x + 7))
    return f"""  (zone (net "PWR") (layer "F.Cu")
    (polygon (pts (xy 0 0) (xy {x + 10} 0) (xy {x + 10} 8) (xy 0 8)))
{fills})
  (segment (start 2.5 4) (end 3 4) (width {track}) (layer "F.Cu") (net "PWR"))
{vias}{pads}"""


BALL_RAIL = {"net": "PWR", "current_a": 1.5, "dt_c": 10}
BALL_LOADS = {"source_ref": "J1", "sinks": [{"ref": "J2", "current_a": 1.5}]}


@pytest.mark.parametrize("track,delta,why", [
    (3.4, 0.25, "disconnected from the source"),    # the webs are lost
    (3.0, 0.20, "not converged")])                  # or read too roughly
def test_webs_between_ball_vias_are_solved_on_a_grid_that_sees_them(
        tmp_path_factory, monkeypatch, track, delta, why):
    """#2106: each web is asked to carry the whole rail, and the message says
    what the entry lacks. With it, the first grid can't tell; the second one,
    sized for the web, clears them."""
    monkeypatch.setattr(check_current, "SOLVED_NECK_DELTA", delta)
    ball_bg = _board(tmp_path_factory, f"balls{track}",
                     _ball_field_body(0.2, track))
    vs, facts = check_current.check_net(ball_bg, dict(BALL_RAIL))
    (v,) = _kinds(vs, "pour_neckdown")
    assert v["neck_mm"] == pytest.approx(0.15, abs=0.01)
    assert "source_ref and sinks that add up to 1.5 A" in v["msg"]
    entry = dict(BALL_RAIL, **BALL_LOADS)
    vs, facts = check_current.check_net(ball_bg, entry)
    assert _kinds(vs, "pour_neckdown") == []
    assert facts["solved_necks"]["cell_mm"] <= 0.051
    monkeypatch.setattr(check_current, "NECK_GRID_CAP", 0)
    vs, facts = check_current.check_net(ball_bg, entry)
    (v,) = _kinds(vs, "pour_neckdown")
    assert "solved" not in v and "source_ref" not in v["msg"]
    assert why in facts["solved_necks"]["why_not"]


def test_a_long_neck_beside_a_ball_field_stays_an_error(tmp_path_factory):
    """The same rail with a real neck on the way to the balls: 1 mm wide and
    30 mm long, carrying all 4 A."""
    bg = _board(tmp_path_factory, "ballneck", _ball_field_body(30.0))
    entry = dict(BALL_RAIL, current_a=4.0, source_ref="J1",
                 sinks=[{"ref": "J2", "current_a": 4.0}])
    vs, _ = check_current.check_net(bg, entry)
    assert [(v["severity"], v["solved"], round(v["neck_mm"], 1))
            for v in _kinds(vs, "pour_neckdown")] == [("error", True, 1.0)]


def test_solved_neck_reads_high_by_the_grid_difference(pinch_bg):
    """A coarse grid is off by up to 25%: the voltage along the web is read
    that much higher; past 25% the full-budget error stays."""
    fine = _kinds(check_current.check_net(pinch_bg, _pinch_entry(3.0))[0],
                  "pour_neckdown")[0]
    vs, facts = check_current.check_net(
        pinch_bg, _pinch_entry(3.0, cell_mm=0.1))
    (v,) = _kinds(vs, "pour_neckdown")
    assert v["solved"] is True and v["rise_c"] > fine["rise_c"]
    vs, facts = check_current.check_net(
        pinch_bg, _pinch_entry(0.1, cell_mm=0.3))
    (v,) = _kinds(vs, "pour_neckdown")
    assert "solved" not in v
    assert "not converged" in facts["solved_necks"]["why_not"]


# ---- supply pours nothing gives a current for ------------------------------

def _poured(net: str, y: float) -> str:
    return (f'  (zone (net "{net}") (layer "F.Cu")\n'
            f'    (polygon (pts (xy 0 {y}) (xy 20 {y}) (xy 20 {y + 0.8}) '
            f'(xy 0 {y + 0.8})))\n'
            f'    (filled_polygon (layer "F.Cu") (pts (xy 0 {y}) (xy 20 {y}) '
            f'(xy 20 {y + 0.8}) (xy 0 {y + 0.8}))))\n')


def _supply_part(ref: str, value: str, *pads) -> str:
    """A part with (net, pin name, pin type) pads, each in its net's pour."""
    rows = {n: i for i, n in enumerate(_SUPPLY_NETS)}
    out = [f'  (footprint "lib:{ref}" (layer "F.Cu") (at 0 0)\n'
           f'    (property "Reference" "{ref}")\n'
           f'    (property "Value" "{value}")\n']
    for i, (net, fn, typ) in enumerate(pads, 1):
        x = 1 + (sum(map(ord, ref)) + 3 * i) % 18
        out.append(f'    (pad "{i}" smd rect (at {x} {rows[net] + 0.4}) '
                   f'(size 0.5 0.5) (layers "F.Cu") (net "{net}")'
                   + (f' (pinfunction "{fn}")' if fn else "")
                   + (f' (pintype "{typ}")' if typ else "") + ")\n")
    return "".join(out) + "  )\n"


# jack, switch, diode, fuse, regulator; then nets that are no supply
_SUPPLY_NETS = ["+VDC", "Net-(D1-A)", "Net-(D1-K)", "+15V", "Net-(U3-Vin)",
                "/VL", "+5V", "/pwr/SW", "/VBUS_SENSE", "Net-(D9-K)", "/OUT",
                "Net-(Q1-D)", "/pwr/GNDUSB"]


def _supply_two(ref, value, a, b):
    return _supply_part(ref, value, (a, "", ""), (b, "", ""))


def _supply_chain() -> str:
    return "".join(_poured(n, float(i)) for i, n in enumerate(_SUPPLY_NETS)
                   ) + "".join([
        _supply_part("J1", "jack", ("+VDC", "", "")),
        _supply_two("SW1", "SPST", "+VDC", "Net-(D1-A)"),
        _supply_two("D1", "SS34", "Net-(D1-A)", "Net-(D1-K)"),
        _supply_two("F1", "2A", "Net-(D1-K)", "+15V"),
        _supply_part("U3", "REG", ("Net-(U3-Vin)", "VIN", "power_in"),
              ("/OUT", "EN", "input")),
        _supply_two("R1", "1mR 2512", "+15V", "/VL"),          # a shunt
        _supply_two("L2", "10uH", "/pwr/SW", "+5V"),           # a switch node
        _supply_two("R2", "10k", "+15V", "/OUT"),
        _supply_two("D9", "LED red", "+5V", "Net-(D9-K)"),
        _supply_two("D8", "1N4148", "Net-(Q1-D)", "+15V"),     # a relay's flyback
        _supply_two("Q1", "2N7002", "Net-(Q1-D)", "/pwr/GNDUSB"),
        _supply_two("D7", "SMBJ15A", "+15V", "/pwr/GNDUSB"),   # a TVS
    ])


def test_supply_pours_with_no_current_are_named(tmp_path_factory):
    """layout-test L30: a run that judged three outputs said "pass" and never
    mentioned the five input pours no power entry gave a current for."""
    bg = _board(tmp_path_factory, "nocurrent", _supply_chain())
    p = _run_cli(bg, [{"net": "+5V", "current_a": 0.5}])
    got = {r["net"]: r["supply_by"] for r in p["supply_pours_no_current"]}
    assert set(got) == {"+VDC", "Net-(D1-A)", "Net-(D1-K)", "+15V",
                        "Net-(U3-Vin)", "/VL"}
    assert got["+VDC"] == "its name"
    assert got["Net-(U3-Vin)"] == "power pin U3 VIN"
    assert got["Net-(D1-A)"].startswith(("SW1 joins it", "D1 joins it"))
    assert all(r["area_mm2"] == 16.0 for r in p["supply_pours_no_current"])
    lines = [n for n in p["not_judged"]
             if n.startswith("supply_pour_no_current: ")]
    assert len(lines) == 6 and "+VDC (16 mm2 of pour" in " ".join(lines)
    # named, not failed
    assert not {v["net"] for v in p["violations"]} & set(got)


def test_supply_pours_all_stated_names_none(tmp_path_factory):
    bg = _board(tmp_path_factory, "allstated", _supply_chain())
    nets = ["+VDC", "Net-(D1-A)", "Net-(D1-K)", "+15V", "Net-(U3-Vin)", "+5V"]
    cons = bg.path.parent / "all.json"
    cons.write_text(json.dumps({
        "power": [{"net": n, "current_a": 0.5} for n in nets],
        "power_paths": [{"net": "/VL", "from": "R1", "to": "L2",
                         "current_a": 0.5}]}), encoding="utf-8")
    p = check_current.run(["--pcb", str(bg.path),
                           "--constraints", str(cons)])[0]
    assert "supply_pours_no_current" not in p
    assert not any("supply_pour_no_current" in n
                   for n in p.get("not_judged", []))


def test_supply_with_tracks_only_is_not_named(tmp_path_factory):
    bg = _board(tmp_path_factory, "tracksonly",
                '  (segment (start 1 1) (end 9 1) (width 1) (layer "F.Cu") '
                '(net "+12V"))\n')
    assert "supply_pours_no_current" not in _run_cli(bg, [])


# ---- a pour drawn as two touching zones is judged as one (#2416) ------------

def _zones_board(tmp_path_factory, name, zones, vias=((2, 5), (18, 5))):
    """One PWR zone on B.Cu per entry; an entry is a list of rectangles
    (x0, y0, x1, y1), each one island of that zone's fill."""
    def pts(r):
        x0, y0, x1, y1 = r
        return (f"(pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) "
                f"(xy {x0} {y1}))")
    body = "".join(
        f'  (zone (net "PWR") (layer "B.Cu") (polygon {pts((0, 0, 20, 10))})'
        + "".join(f'\n    (filled_polygon (layer "B.Cu") {pts(r)})'
                  for r in rects) + ")\n" for rects in zones)
    body += "".join(
        f'  (via (at {x} {y}) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") '
        f'(net "PWR"))\n' for x, y in vias)
    return _board(tmp_path_factory, name, body)


def _zone_necks(bg):
    vs, _ = check_current.check_net(bg, {"net": "PWR", "current_a": 3.0})
    return [v["neck_mm"] for v in _kinds(vs, "pour_neckdown")]


def test_a_zone_that_bridges_another_zones_islands_carries(tmp_path_factory):
    """The main zone is two islands with a via in each; a second zone fills
    the space between them edge to edge. It used to read 0.00 mm."""
    islands = [(0, 0, 8, 10), (12, 0, 20, 10)]
    assert _zone_necks(_zones_board(
        tmp_path_factory, "bridged", [islands, [(8, 0, 12, 10)]])) == []
    [neck] = _zone_necks(_zones_board(
        tmp_path_factory, "thinbridge", [islands, [(8, 4.8, 12, 5.2)]]))
    assert neck == pytest.approx(0.4, abs=0.02)


def test_a_bridge_that_stops_short_still_fails(tmp_path_factory):
    [neck] = _zone_necks(_zones_board(
        tmp_path_factory, "short",
        [[(0, 0, 8, 10), (12, 0, 20, 10)], [(8, 0, 11.8, 10)]]))
    assert neck == pytest.approx(0.0, abs=0.01)


def test_a_thin_join_between_two_zones_is_judged(tmp_path_factory):
    """One via in each zone, and only a 0.4 mm strip where they meet: each
    zone alone has nothing to judge, so this used to pass."""
    [neck] = _zone_necks(_zones_board(
        tmp_path_factory, "thinjoin",
        [[(0, 0, 9, 10), (9, 4.8, 10, 5.2)], [(10, 0, 20, 10)]]))
    assert neck == pytest.approx(0.4, abs=0.02)


@pytest.mark.parametrize("second", [(10, 0, 20, 5), (10.2, 0, 20, 10)])
def test_zones_that_do_not_meet_stay_apart(tmp_path_factory, second):
    """A corner touch or a gap joins nothing here: other copper has to
    carry the current between the two, and it is judged on its own."""
    bg = _zones_board(tmp_path_factory, "apart",
                      [[(0, 5, 10, 10)], [second]], ((2, 7), (18, 2)))
    assert len(check_current.joined_fills(bg, "PWR")) == 2
    assert _zone_necks(bg) == []


def test_an_island_another_zone_feeds_is_not_tied_to_the_far_one(
        tmp_path_factory):
    """The first zone has a via in its left island only. Its right island
    meets a second zone that has the via there: that is the second zone's
    pour, and the two sides are as separate as two zones."""
    zones = [[(0, 0, 8, 10), (12, 0, 14, 10)], [(14, 0, 20, 10)]]
    bg = _zones_board(tmp_path_factory, "island", zones, ((2, 5), (18, 5)))
    assert _zone_necks(bg) == []
    # its own via in both islands: one zone cut in two, as before
    bg = _zones_board(tmp_path_factory, "cut", zones,
                      ((2, 5), (13, 5), (18, 5)))
    assert _zone_necks(bg) == [pytest.approx(0.0, abs=0.01)]


def test_a_bridge_fed_only_by_a_pad_is_not_tied_to_a_far_via(
        tmp_path_factory):
    """PCB-0015-A's +3V3: the first zone's only via is in a small island of
    its own, tracks join it to the rest, and the connector pad stands in a
    second zone. No via or carrying pad of the first zone is on the shared
    part, so the pad has nothing here to neck against."""
    zones = [[(0, 0, 2, 10), (4, 0, 10, 10)], [(10, 0, 20, 10)]]
    bg = _zones_board(tmp_path_factory, "padfed", zones, ((1, 5),))
    assert len(check_current.joined_fills(bg, "PWR")) == 2

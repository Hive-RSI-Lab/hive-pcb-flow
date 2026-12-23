"""T2 regression tests: check_creepage blind-spot fixes.

Locks the three T2 fixes against the LEARNINGS 2026-07-29 lumina-carrier
geometry:
  - voltage_pairs: an explicit net-PAIR differential (bridge/AC input) that
    per-net voltages cannot express (the 0.33 mm 57 V gap that passed silently)
  - all-pairs item-level enumeration (worst-pair-only hid 216 siblings)
  - full IPC-2221 Table 6-1 row model with per-item-type coating adjudication
    (B2/B4/A5 for tracks-vias-zones, A6/A7 for exposed lands, B1 internal)
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import check_creepage  # noqa: E402
import geom  # noqa: E402

POE_A1 = "/poe/POE_TAP_A1"
POE_A2 = "/poe/POE_TAP_A2"


# ---- synthetic board helpers (mirror test_checks.py; outline overridable) --

def _board(tmp_path_factory, name: str, body: str,
           outline=(0, 0, 20, 10)) -> geom.BoardGeom:
    x0, y0, x1, y1 = outline
    text = f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start {x0} {y0}) (end {x1} {y1}) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body})
"""
    p = tmp_path_factory.mktemp(name) / f"{name}.kicad_pcb"
    p.write_text(text, encoding="utf-8")
    return geom.load_board(p)


def _cons(tmp_path, obj: dict) -> Path:
    p = tmp_path / "constraints.json"
    p.write_text(json.dumps(obj), encoding="utf-8")
    return p


def _run(bg: geom.BoardGeom, cons: Path, *extra):
    payload, _ = check_creepage.run(
        ["--pcb", str(bg.path), "--constraints", str(cons), *extra])
    return payload


# ---- Fixture A: exact LEARNINGS 2026-07-29 PoE tap geometry -----------------
# Two transition vias 0.9295 mm centre-to-centre, 0.6 mm pads -> 0.3295 mm
# copper gap on both layers; both nets at 57 V so dv = 0 for the derived sweep.

_POE_BODY = (
    f'  (via (at 49.650 74.213) (size 0.6) (drill 0.3) '
    f'(layers "F.Cu" "B.Cu") (net "{POE_A1}"))\n'
    f'  (via (at 49.200 73.400) (size 0.6) (drill 0.3) '
    f'(layers "F.Cu" "B.Cu") (net "{POE_A2}"))\n')
_POE_VOLTAGES = [{"net": POE_A1, "voltage": 57},
                 {"net": POE_A2, "voltage": 57}]


def _poe_board(tmp_path_factory, name):
    return _board(tmp_path_factory, name, _POE_BODY, outline=(40, 68, 60, 80))


def test_equal_voltage_pair_not_derived(tmp_path_factory, tmp_path):
    """Negative control (the old blindness, now documented): two 57 V nets
    have dv = 0, so the voltages-derived sweep alone reports nothing."""
    bg = _poe_board(tmp_path_factory, "poe_neg")
    payload = _run(bg, _cons(tmp_path, {"voltages": _POE_VOLTAGES}))
    assert payload["status"] == "pass"
    assert payload["violations"] == []


def test_voltage_pairs_flags_bridge_input(tmp_path_factory, tmp_path):
    """The explicit 114 V pair fires on both layers at the real gap location."""
    bg = _poe_board(tmp_path_factory, "poe_pair")
    payload = _run(bg, _cons(tmp_path, {
        "voltages": _POE_VOLTAGES,
        "voltage_pairs": [{"a": POE_A1, "b": POE_A2, "voltage": 114}]}))
    assert payload["status"] == "violations"
    vs = payload["violations"]
    assert len(vs) == 2                       # one per layer, same via pair
    assert {v["layer"] for v in vs} == {"F.Cu", "B.Cu"}
    for v in vs:
        assert v["kind"] == "creepage"
        assert v["net"] == POE_A1 and v["other_net"] == POE_A2
        assert v["delta_v"] == 114
        # 114 V -> 101-150 band; uncoated outer vias -> B2 -> 0.60 mm
        assert v["required_mm"] == 0.60
        assert v["spacing_mm"] == pytest.approx(0.3295, abs=0.005)
        # pos is the actual gap midpoint, not representative_point()
        assert math.hypot(v["pos"][0] - 49.425, v["pos"][1] - 73.8) < 0.5
    fcu = [v for v in vs if v["layer"] == "F.Cu"][0]
    assert fcu["rows"] == ["B2", "B2"]


def test_voltage_pairs_absent_net_skipped(tmp_path_factory, tmp_path):
    bg = _poe_board(tmp_path_factory, "poe_ghost")
    payload = _run(bg, _cons(tmp_path, {
        "voltages": _POE_VOLTAGES,
        "voltage_pairs": [{"a": "/GHOST", "b": POE_A1, "voltage": 114}]}))
    assert payload["status"] == "pass"        # skipped, not exit-2
    assert "/GHOST" in payload["skipped_absent_nets"]


def test_voltage_pairs_below_30v_recorded(tmp_path_factory, tmp_path):
    bg = _poe_board(tmp_path_factory, "poe_lv")
    payload = _run(bg, _cons(tmp_path, {
        "voltages": _POE_VOLTAGES,
        "voltage_pairs": [{"a": POE_A1, "b": POE_A2, "voltage": 24,
                           "why": "test: taps never separate"}]}))
    assert payload["status"] == "pass"
    assert payload["skipped_low_voltage_pairs"] == [
        {"a": POE_A1, "b": POE_A2, "voltage": 24}]


def test_exit_codes_via_main(tmp_path_factory, tmp_path):
    bg = _poe_board(tmp_path_factory, "poe_exit")
    clean = _cons(tmp_path, {"voltages": _POE_VOLTAGES})
    out = tmp_path / "r.json"
    assert check_creepage.main(["--pcb", str(bg.path), "--constraints",
                                str(clean), "--out", str(out)]) == 0
    hot = tmp_path / "hot.json"
    hot.write_text(json.dumps({
        "voltages": _POE_VOLTAGES,
        "voltage_pairs": [{"a": POE_A1, "b": POE_A2, "voltage": 114}]}),
        encoding="utf-8")
    assert check_creepage.main(["--pcb", str(bg.path), "--constraints",
                                str(hot), "--out", str(out)]) == 1


# ---- Fixture B: sibling reporting (worst-pair-only hid 216 siblings) --------

def test_all_violating_pairs_reported(tmp_path_factory, tmp_path):
    """Three separated 0.30 mm gaps on one net pair -> 3 violations (old: 1)."""
    seg = ('  (segment (start {0} {1}) (end {2} {1}) (width 0.5) '
           '(layer "F.Cu") (net "{3}"))\n')
    body = (seg.format(2, 2, 8, "HV") + seg.format(2, 2.8, 8, "GND") +
            seg.format(12, 2, 18, "HV") + seg.format(12, 2.8, 18, "GND") +
            seg.format(2, 8, 8, "HV") + seg.format(2, 8.8, 8, "GND"))
    bg = _board(tmp_path_factory, "siblings", body)
    payload = _run(bg, _cons(tmp_path, {
        "voltages": [{"net": "HV", "voltage": 100}]}))
    assert payload["status"] == "violations"
    vs = payload["violations"]
    assert len(vs) == 3, json.dumps(vs)
    for v in vs:
        assert v["required_mm"] == 0.60
        assert v["spacing_mm"] == pytest.approx(0.30, abs=0.005)
    # three distinct gap locations, not one point sample
    mids = {(round(v["pos"][0], 1), round(v["pos"][1], 1)) for v in vs}
    assert len(mids) == 3
    # the checked facts carry the real defect population
    under = sum(p["pairs_under_requirement"]
                for e in payload["checked"] for p in e.get("pairs", []))
    assert under >= 3
    assert all(p["truncated"] is False
               for e in payload["checked"] for p in e.get("pairs", []))


# ---- Fixture C: coating rows -----------------------------------------------

_C_TRACKS = ('  (segment (start 2 2) (end 18 2) (width 0.5) (layer "F.Cu") '
             '(net "HV"))\n'
             '  (segment (start 2 2.95) (end 18 2.95) (width 0.5) '
             '(layer "F.Cu") (net "GND"))\n')      # 0.45 mm copper gap
_C_VOLT = {"voltages": [{"net": "HV", "voltage": 114}]}


def test_coating_none_track_pair_fires(tmp_path_factory, tmp_path):
    bg = _board(tmp_path_factory, "coat_none", _C_TRACKS)
    payload = _run(bg, _cons(tmp_path, _C_VOLT))
    assert payload["coating"] == "none"
    assert payload["status"] == "violations"   # B2 @ 114 V = 0.60 > 0.45
    v = payload["violations"][0]
    assert v["required_mm"] == 0.60 and v["rows"] == ["B2", "B2"]
    assert v["spacing_mm"] == pytest.approx(0.45, abs=0.005)


def test_coating_soldermask_track_pair_passes(tmp_path_factory, tmp_path):
    bg = _board(tmp_path_factory, "coat_mask", _C_TRACKS)
    payload = _run(bg, _cons(tmp_path, {**_C_VOLT, "coating": "soldermask"}))
    assert payload["coating"] == "soldermask"
    assert payload["status"] == "pass"         # B4 @ 114 V = 0.40 < 0.45


def test_cli_coating_overrides_constraints(tmp_path_factory, tmp_path):
    bg = _board(tmp_path_factory, "coat_cli", _C_TRACKS)
    payload = _run(bg, _cons(tmp_path, {**_C_VOLT, "coating": "none"}),
                   "--coating", "soldermask")
    assert payload["coating"] == "soldermask"
    assert payload["status"] == "pass"


def test_soldermask_exposed_land_stays_a6(tmp_path_factory, tmp_path):
    """Mask relief exposes lands: a pad near HV is A6 (0.80 mm at 101-150 V)
    even under soldermask - it does NOT get the B4 relief (IPC-2221 6.3.4)."""
    body = ('  (segment (start 2 2) (end 18 2) (width 0.5) (layer "F.Cu") '
            '(net "HV"))\n'
            '  (footprint "t:R" (at 10 3.2) (layer "F.Cu")\n'
            '    (property "Reference" "R1" (at 0 0 0) (layer "F.SilkS"))\n'
            '    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") '
            '(net "GND")))\n')                 # pad top edge 0.45 mm from HV
    bg = _board(tmp_path_factory, "coat_pad", body)
    payload = _run(bg, _cons(tmp_path, {**_C_VOLT, "coating": "soldermask"}))
    assert payload["status"] == "violations"
    vs = payload["violations"]
    assert len(vs) == 1, json.dumps(vs)
    v = vs[0]
    assert v["required_mm"] == 0.80            # A6 wins over B4
    assert "A6" in v["rows"]
    assert v["spacing_mm"] == pytest.approx(0.45, abs=0.005)
    assert "R1" in v["refs"]


# ---- T6 (P8A-2): same-footprint pad pairs = land_pattern_pitch waiver ------

_HV_PAD_VOLT = {"voltages": [{"net": "HV", "voltage": 114},
                             {"net": "GND", "voltage": 0}]}


def _pad_pair_body(ref_a, ref_b, y_b):
    """Two 1x1 mm pads 0.45 mm apart vertically; refs configurable."""
    fp_a = (f'  (footprint "t:U" (at 10 2) (layer "F.Cu")\n'
            f'    (property "Reference" "{ref_a}" (at 0 0 0) (layer "F.SilkS"))\n'
            f'    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") '
            f'(net "HV"))')
    if ref_a == ref_b:
        return (fp_a + f'\n    (pad "2" smd rect (at 0 {y_b}) (size 1 1) '
                f'(layers "F.Cu") (net "GND")))\n')
    return (fp_a + ')\n'
            f'  (footprint "t:U" (at 10 {2 + y_b}) (layer "F.Cu")\n'
            f'    (property "Reference" "{ref_b}" (at 0 0 0) (layer "F.SilkS"))\n'
            f'    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") '
            f'(net "GND")))\n')


def test_same_footprint_pad_pair_is_waived_warning(tmp_path_factory, tmp_path):
    """Both pads of ONE footprint under requirement -> warning with the
    land_pattern_pitch waiver class, still visible in violations."""
    bg = _board(tmp_path_factory, "samefp", _pad_pair_body("U9", "U9", 1.45))
    payload = _run(bg, _cons(tmp_path, _HV_PAD_VOLT))
    assert payload["status"] == "violations"
    vs = payload["violations"]
    assert len(vs) == 1, json.dumps(vs)
    v = vs[0]
    assert v["kind"] == "creepage"
    assert v["severity"] == "warning"
    assert v["same_footprint"] is True
    assert v["waiver_class"] == "land_pattern_pitch"
    assert "part-selection scope" in v["msg"]
    assert v["refs"] == ["U9"]
    # A6/A6 at 114 V -> 0.80 mm; the 0.45 mm gap is under it
    assert v["required_mm"] == 0.80
    assert v["spacing_mm"] == pytest.approx(0.45, abs=0.005)
    # summary carries the class count
    pairs = [p for e in payload["checked"] for p in e.get("pairs", [])]
    assert sum(p["same_footprint_under"] for p in pairs) >= 1


def test_cross_footprint_pad_pair_stays_error(tmp_path_factory, tmp_path):
    bg = _board(tmp_path_factory, "crossfp", _pad_pair_body("U8", "U7", 1.45))
    payload = _run(bg, _cons(tmp_path, _HV_PAD_VOLT))
    assert payload["status"] == "violations"
    vs = payload["violations"]
    assert len(vs) == 1, json.dumps(vs)
    v = vs[0]
    assert v["severity"] == "error"
    assert "same_footprint" not in v
    assert "waiver_class" not in v
    assert sorted(v["refs"]) == ["U7", "U8"]


def test_track_pair_never_waived(tmp_path_factory, tmp_path):
    """The waiver is pad-pair-only: track/via items keep error severity."""
    bg = _board(tmp_path_factory, "trkerr", _C_TRACKS)
    payload = _run(bg, _cons(tmp_path, _C_VOLT))
    assert payload["violations"][0]["severity"] == "error"


# ---- T6 (P8A-4): coating-undeclared hint (facts only) ----------------------

def test_coating_undeclared_hint_fires_on_b2_rows(tmp_path_factory, tmp_path):
    bg = _board(tmp_path_factory, "hint_none", _C_TRACKS)
    payload = _run(bg, _cons(tmp_path, _C_VOLT))     # coating defaults none
    assert payload["coating_undeclared_hint"] is True
    assert payload["coating_undeclared_count"] == 1
    # facts only: same violation count/severities as before the hint existed
    assert [v["severity"] for v in payload["violations"]] == ["error"]


def test_coating_declared_no_hint(tmp_path_factory, tmp_path):
    bg = _board(tmp_path_factory, "hint_mask", _C_TRACKS)
    payload = _run(bg, _cons(tmp_path, {**_C_VOLT, "coating": "soldermask"}))
    assert "coating_undeclared_hint" not in payload


def test_pad_only_findings_no_hint(tmp_path_factory, tmp_path):
    """A6 rows are coating-independent for pads: no hint when nothing was
    adjudicated on B2/B3."""
    bg = _board(tmp_path_factory, "hint_pads", _pad_pair_body("U8", "U7", 1.45))
    payload = _run(bg, _cons(tmp_path, _HV_PAD_VOLT))
    assert payload["status"] == "violations"
    assert "coating_undeclared_hint" not in payload


# ---- table sanity: the pinned clearance_mm API delegates to B2/B1 ----------

def test_clearance_mm_delegates_to_rows():
    c = check_creepage.clearance_mm
    r = check_creepage.row_clearance_mm
    for dv in (10, 30, 31, 100, 150, 170, 300, 500, 1000):
        assert c(dv, True) == r(dv, "B2")
        assert c(dv, False) == r(dv, "B1")
    # LEARNINGS-verified cells: 51-100 and 101-150 bands
    assert r(100, "B4") == 0.13 and r(150, "B4") == 0.40
    assert r(100, "A6") == 0.50 and r(150, "A6") == 0.80
    assert r(100, "A5") == 0.13 and r(150, "A7") == 0.40
    assert r(100, "B3") == 1.50 and r(150, "B3") == 3.20


# ---- verifier follow-up: explicit low-voltage pair WAIVES the derived sweep

def test_low_voltage_pair_waives_derived_sweep(tmp_path_factory, tmp_path):
    """An explicit voltage_pairs entry <= 30 V removes the pair from the
    voltages-derived sweep entirely (deliberate: it declares the true
    differential for an AC-coupled/same-phase pair that node voltages
    overstate). The waiver is visible in skipped_low_voltage_pairs."""
    body = ('  (segment (start 2 2) (end 18 2) (width 0.5) (layer "F.Cu") '
            '(net "HV"))\n'
            '  (segment (start 2 2.8) (end 18 2.8) (width 0.5) (layer "F.Cu") '
            '(net "GND"))\n')                  # 0.30 mm gap
    bg = _board(tmp_path_factory, "lvwaive", body)
    volts = {"voltages": [{"net": "HV", "voltage": 100},
                          {"net": "GND", "voltage": 0}]}
    # control: derived sweep alone flags the 0.30 mm gap at 100 V (B2 0.60)
    payload = _run(bg, _cons(tmp_path, volts))
    assert payload["status"] == "violations"
    # explicit 24 V pair: derived check for this pair is waived, recorded
    (tmp_path / "constraints.json").unlink()
    both = {**volts,
            "voltage_pairs": [{"a": "HV", "b": "GND", "voltage": 24,
                               "why": "test: same-phase pair"}]}
    payload = _run(bg, _cons(tmp_path, both))
    assert payload["status"] == "pass"
    assert payload["violations"] == []
    assert payload["skipped_low_voltage_pairs"] == [
        {"a": "HV", "b": "GND", "voltage": 24.0}]


# ---- board DRU rule scoped to one footprint = dru_footprint_scope ---------
# PCB-0018-A U301 (0.5 mm-pitch gate driver): the switch-node pour and the
# fanout tracks sit at the package's own pitch from its pins, under the
# owner's `A.intersectsCourtyard('U301') && B...` 0.13 mm clearance rule.

_SCOPE_RULE = """(version 1)
(rule "aiee_clearance_floor"
\t(constraint clearance (min 0.1016mm))
)
(rule "hv_net_wide"
\t(constraint clearance (min 0.8mm))
\t(condition "A.NetName == 'HV'")
)
(rule "hv_scope_u9_courtyard"
\t(constraint clearance (min {min_mm:.4f}mm))
\t(condition "{cond}")
)
"""
_U9_COND = "A.intersectsCourtyard('U9') && B.intersectsCourtyard('U9')"


def _fp(ref, x, y, net, crtyd=2.0):
    """1x1 mm pad at (x, y) inside a +/-crtyd mm F.CrtYd rect."""
    return (f'  (footprint "t:U" (at {x} {y}) (layer "F.Cu")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS"))\n'
            f'    (fp_rect (start {-crtyd} {-crtyd}) (end {crtyd} {crtyd}) '
            f'(stroke (width 0.05)) (fill no) (layer "F.CrtYd"))\n'
            f'    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") '
            f'(net "{net}")))\n')


# GND track 0.30 mm below U9's HV pad (pad edge y=2.5, track edge y=2.8)
_GND_TRACK = ('  (segment (start 9 2.9) (end 11 2.9) (width 0.2) '
              '(layer "F.Cu") (net "GND"))\n')


def _scoped(tmp_path_factory, tmp_path, name, body, cond=_U9_COND,
            min_mm=0.13, dru=True):
    bg = _board(tmp_path_factory, name, body)
    if dru:
        bg.path.with_suffix(".kicad_dru").write_text(
            _SCOPE_RULE.format(min_mm=min_mm, cond=cond), encoding="utf-8")
    return _run(bg, _cons(tmp_path, _HV_PAD_VOLT))


def test_dru_footprint_scope_demotes_own_pin_gap(tmp_path_factory, tmp_path):
    payload = _scoped(tmp_path_factory, tmp_path, "scope_ok",
                      _fp("U9", 10, 2, "HV") + _GND_TRACK)
    vs = payload["violations"]
    assert len(vs) == 1, json.dumps(vs)
    v = vs[0]
    assert v["severity"] == "warning"
    assert v["waiver_class"] == "dru_footprint_scope"
    assert v["dru_rule"] == "hv_scope_u9_courtyard"
    assert v["scope_ref"] == "U9" and v["dru_min_mm"] == 0.13
    assert v["spacing_mm"] == pytest.approx(0.30, abs=0.005)
    assert "board rule 'hv_scope_u9_courtyard'" in v["msg"]
    assert payload["dru_footprint_scopes"] == [
        {"rule": "hv_scope_u9_courtyard", "ref": "U9", "min_mm": 0.13,
         "courtyard_found": True}]
    pairs = [p for e in payload["checked"] for p in e.get("pairs", [])]
    assert sum(p["dru_footprint_scope_under"] for p in pairs) == 1


def test_dru_footprint_scope_absent_rule_stays_error(tmp_path_factory,
                                                     tmp_path):
    payload = _scoped(tmp_path_factory, tmp_path, "scope_none",
                      _fp("U9", 10, 2, "HV") + _GND_TRACK, dru=False)
    v, = payload["violations"]
    assert v["severity"] == "error" and "waiver_class" not in v
    assert payload["dru_footprint_scopes"] == []


def test_dru_footprint_scope_other_footprint_stays_error(tmp_path_factory,
                                                         tmp_path):
    """A different footprint's pad inside U9's courtyard is part-to-part
    spacing: the package rating does not cover it."""
    body = (_fp("U9", 10, 2, "HV", crtyd=3.0)
            + _fp("U7", 10, 3.3, "GND", crtyd=0.6))    # 0.30 mm pad gap
    payload = _scoped(tmp_path_factory, tmp_path, "scope_xfp", body)
    v, = payload["violations"]
    assert v["severity"] == "error" and "waiver_class" not in v
    assert sorted(v["refs"]) == ["U7", "U9"]


def test_dru_footprint_scope_gap_outside_courtyard_stays_error(
        tmp_path_factory, tmp_path):
    """Courtyard ends at y=2.7; the track edge at y=2.8 is board copper."""
    payload = _scoped(tmp_path_factory, tmp_path, "scope_out",
                      _fp("U9", 10, 2, "HV", crtyd=0.7) + _GND_TRACK)
    v, = payload["violations"]
    assert v["severity"] == "error"


def test_dru_footprint_scope_below_rule_min_stays_error(tmp_path_factory,
                                                        tmp_path):
    payload = _scoped(tmp_path_factory, tmp_path, "scope_min",
                      _fp("U9", 10, 2, "HV") + _GND_TRACK, min_mm=0.35)
    v, = payload["violations"]
    assert v["severity"] == "error"


def test_dru_footprint_scope_extra_term_not_honoured(tmp_path_factory,
                                                     tmp_path):
    cond = _U9_COND + " && A.NetName == 'HV'"
    payload = _scoped(tmp_path_factory, tmp_path, "scope_net",
                      _fp("U9", 10, 2, "HV") + _GND_TRACK, cond=cond)
    v, = payload["violations"]
    assert v["severity"] == "error"
    assert payload["dru_footprint_scopes"] == []


def test_dru_footprint_scope_member_rule_needs_two_own_pads(
        tmp_path_factory, tmp_path):
    """memberOfFootprint on A and B covers pad pairs only, not a track."""
    cond = "A.memberOfFootprint('U9') && B.memberOfFootprint('U9')"
    payload = _scoped(tmp_path_factory, tmp_path, "scope_member",
                      _fp("U9", 10, 2, "HV") + _GND_TRACK, cond=cond)
    v, = payload["violations"]
    assert v["severity"] == "error"


@pytest.mark.parametrize("cond", [
    "A.intersectsCourtyard('U99')",          # no such footprint
    "A.intersectsBackCourtyard('U9')",       # U9 sits on the front
])
def test_dru_footprint_scope_without_courtyard_stays_error(
        tmp_path_factory, tmp_path, cond):
    payload = _scoped(tmp_path_factory, tmp_path, "scope_nocy",
                      _fp("U9", 10, 2, "HV") + _GND_TRACK, cond=cond)
    v, = payload["violations"]
    assert v["severity"] == "error"
    assert payload["dru_footprint_scopes"][0]["courtyard_found"] is False


def test_dru_footprint_scope_waived_gap_does_not_hide_error(
        tmp_path_factory, tmp_path):
    """A tighter waived gap (own-pin track, 0.25 mm) beside a real error
    (U7's pad, 0.30 mm) at the same spot: a waiver never dedups away an
    error, so it is still reported."""
    body = (_fp("U9", 10, 2, "HV", crtyd=3.0)
            + _fp("U7", 10, 3.3, "GND", crtyd=0.6)
            + '  (segment (start 9 2.85) (end 11 2.85) (width 0.2) '
              '(layer "F.Cu") (net "GND"))\n')
    payload = _scoped(tmp_path_factory, tmp_path, "scope_mask", body)
    sev = sorted((v["severity"], v.get("waiver_class"))
                 for v in payload["violations"])
    assert ("error", None) in sev, json.dumps(payload["violations"])
    assert ("warning", "dru_footprint_scope") in sev


def test_dru_footprint_scope_layer_clause_not_honoured(tmp_path_factory,
                                                       tmp_path):
    bg = _board(tmp_path_factory, "scope_layer",
                _fp("U9", 10, 2, "HV") + _GND_TRACK)
    bg.path.with_suffix(".kicad_dru").write_text(
        _SCOPE_RULE.format(min_mm=0.13, cond=_U9_COND).replace(
            "\t(condition \"A.intersects",
            "\t(layer outer)\n\t(condition \"A.intersects"), encoding="utf-8")
    payload = _run(bg, _cons(tmp_path, _HV_PAD_VOLT))
    v, = payload["violations"]
    assert v["severity"] == "error"
    assert payload["dru_footprint_scopes"] == []


def _layer_scoped(tmp_path_factory, tmp_path, name, layer):
    bg = _board(tmp_path_factory, name, _fp("U9", 10, 2, "HV") + _GND_TRACK)
    bg.path.with_suffix(".kicad_dru").write_text(
        _SCOPE_RULE.format(min_mm=0.13, cond=_U9_COND).replace(
            "\t(condition \"A.intersects",
            f'\t(layer "{layer}")\n\t(condition "A.intersects'),
        encoding="utf-8")
    return _run(bg, _cons(tmp_path, _HV_PAD_VOLT))


def test_dru_footprint_scope_on_its_own_layer_is_honoured(tmp_path_factory,
                                                          tmp_path):
    # rules_gen package_ratings with `layer` (hw-lab hc-power): the rating
    # holds on the part's side only
    payload = _layer_scoped(tmp_path_factory, tmp_path, "scope_fcu", "F.Cu")
    v, = payload["violations"]
    assert v["severity"] == "warning"
    assert v["waiver_class"] == "dru_footprint_scope"
    assert payload["dru_footprint_scopes"][0]["layer"] == "F.Cu"


def test_dru_footprint_scope_on_the_other_layer_stays_error(tmp_path_factory,
                                                            tmp_path):
    payload = _layer_scoped(tmp_path_factory, tmp_path, "scope_bcu", "B.Cu")
    v, = payload["violations"]
    assert v["severity"] == "error"
    assert payload["dru_footprint_scopes"][0]["layer"] == "B.Cu"


@pytest.mark.parametrize("cond, want", [
    ("A.insideCourtyard('U301')",
     {"ref": "U301", "side": None, "courtyard": True, "both_member": False,
      "no_zone": False}),
    ("(A.intersectsCourtyard('U3') && B.intersectsCourtyard('U3'))",
     {"ref": "U3", "side": None, "courtyard": True, "both_member": False,
      "no_zone": False}),
    ("A.intersectsFrontCourtyard( 'U3' )",
     {"ref": "U3", "side": "front", "courtyard": True, "both_member": False,
      "no_zone": False}),
    ("A.memberOfFootprint('U3') && B.memberOfFootprint('U3')",
     {"ref": "U3", "side": None, "courtyard": False, "both_member": True,
      "no_zone": False}),
    ("A.intersectsCourtyard('U3') && B.intersectsCourtyard('U3') && "
     "A.Type != 'Zone' && B.Type != 'Zone'",
     {"ref": "U3", "side": None, "courtyard": True, "both_member": False,
      "no_zone": True}),
    ("A.insideCourtyard('U3') && !B.insideCourtyard('U3')", None),
    ("A.insideCourtyard('U3') && A.Type != 'Track'", None),
    ("A.insideCourtyard('U*')", None),
    ("A.insideCourtyard('U3') && B.insideCourtyard('U4')", None),
    ("A.insideCourtyard('U3') || B.insideCourtyard('U3')", None),
    ("!A.insideCourtyard('U3')", None),
    ("A.NetName == 'HV'", None),
    (None, None),
])
def test_parse_footprint_scope_forms(cond, want):
    assert check_creepage.parse_footprint_scope(cond) == want


def test_dru_footprint_scope_without_zones_never_demotes_a_zone():
    """#649: rules_gen's package rating leaves zones out (`A.Type !=
    'Zone'`), so a pour under the part keeps the IPC verdict while a
    fanout track at the same gap is still covered."""
    from shapely.geometry import Point, box
    cy = box(8, 0, 12, 4)
    sc = {**check_creepage.parse_footprint_scope(
        _U9_COND + " && A.Type != 'Zone' && B.Type != 'Zone'"),
        "rule": "pkg", "min_mm": 0.13, "layer": None, "courtyard_poly": cy}
    pad = ("pad", None, {}, "U9")
    pa, pb = Point(10, 2.5), Point(10, 2.8)
    assert check_creepage.scope_for(pad, ("track", None, {}, None), pa, pb,
                                    [sc]) is sc
    assert check_creepage.scope_for(pad, ("zone", None, {}, None), pa, pb,
                                    [sc]) is None
    assert check_creepage.scope_for(("zone", None, {}, None), pad, pb, pa,
                                    [sc]) is None
    # a hand-written courtyard rule without the term still covers the pour
    old = {**sc, "no_zone": False}
    assert check_creepage.scope_for(pad, ("zone", None, {}, None), pa, pb,
                                    [old]) is old


# ---- #651: a pair declared below its own nets' node voltage ---------------
# hw-lab mains-psu: HV_BULK-DRAIN declared 219 V, but with the FET on the
# full 375 V bulk sits across it; the pair override relaxed the spacing.

_GAP_BODY = ('  (segment (start 2 2) (end 18 2) (width 0.5) (layer "F.Cu") '
             '(net "HV_BULK"))\n'
             '  (segment (start 2 3.6) (end 18 3.6) (width 0.5) (layer "F.Cu") '
             '(net "DRAIN"))\n')                # 1.10 mm gap


def _understated(payload):
    return [v for v in payload["violations"]
            if v.get("kind") == "creepage_pair_understated"]


def test_understated_pair_warns(tmp_path_factory, tmp_path):
    bg = _board(tmp_path_factory, "understated", _GAP_BODY)
    payload = _run(bg, _cons(tmp_path, {
        "voltages": [{"net": "HV_BULK", "voltage": 375}],
        "voltage_pairs": [{"a": "HV_BULK", "b": "DRAIN", "voltage": 219}]}))
    (u,) = _understated(payload)
    assert u["severity"] == "warning"
    assert u["net"] == "HV_BULK" and u["other_net"] == "DRAIN"
    assert u["pair_voltage"] == 219 and u["node_voltage"] == 375
    assert u["node_net"] == "HV_BULK"
    # the warning does not change the verdict: the pair still owns the
    # sweep and the 1.10 mm gap is judged at the declared 219 V (B2 1.25 mm)
    creep = [v for v in payload["violations"] if v.get("kind") == "creepage"]
    assert creep and all(v["delta_v"] == 219 for v in creep)


def test_understated_pair_both_nets_declared(tmp_path_factory, tmp_path):
    """Both nets declared: the larger |V| is the floor (node_net names it)."""
    bg = _board(tmp_path_factory, "understated2", _GAP_BODY)
    payload = _run(bg, _cons(tmp_path, {
        "voltages": [{"net": "HV_BULK", "voltage": 375},
                     {"net": "DRAIN", "voltage": -400}],
        "voltage_pairs": [{"a": "HV_BULK", "b": "DRAIN", "voltage": 380}]}))
    (u,) = _understated(payload)
    assert u["node_net"] == "DRAIN" and u["node_voltage"] == 400


def test_understated_pair_quiet_cases(tmp_path_factory, tmp_path):
    """No warning when the pair meets the node voltage, gives a why, or
    names only undeclared nets (a bridge input)."""
    bg = _board(tmp_path_factory, "understated3", _GAP_BODY)
    volts = [{"net": "HV_BULK", "voltage": 375}]
    for pair in ({"voltage": 375},
                 {"voltage": 219, "why": "clamped: RCD snubber holds DRAIN"},
                 ):
        p = _cons(tmp_path, {"voltages": volts, "voltage_pairs": [
            {"a": "HV_BULK", "b": "DRAIN", **pair}]})
        assert _understated(_run(bg, p)) == []
        p.unlink()
    p = _cons(tmp_path, {"voltage_pairs": [
        {"a": "HV_BULK", "b": "DRAIN", "voltage": 114}]})
    assert _understated(_run(bg, p)) == []


def test_low_voltage_waiver_without_why_warns(tmp_path_factory, tmp_path):
    """A <= 30 V pair waives the derived check outright; with no why and a
    declared 100 V node that waiver is flagged, though still honoured."""
    body = ('  (segment (start 2 2) (end 18 2) (width 0.5) (layer "F.Cu") '
            '(net "HV"))\n'
            '  (segment (start 2 2.8) (end 18 2.8) (width 0.5) (layer "F.Cu") '
            '(net "GND"))\n')
    bg = _board(tmp_path_factory, "lvwaive2", body)
    payload = _run(bg, _cons(tmp_path, {
        "voltages": [{"net": "HV", "voltage": 100}],
        "voltage_pairs": [{"a": "HV", "b": "GND", "voltage": 24}]}))
    assert [v["kind"] for v in payload["violations"]] == [
        "creepage_pair_understated"]
    assert payload["skipped_low_voltage_pairs"] == [
        {"a": "HV", "b": "GND", "voltage": 24.0}]


# ---- #1554: conformal coat does not reach under a bottom-terminated body ---
# A 3x3 mm QFN body (Fab rect) at (10, 5). Each pin runs 0.5 mm under the
# body and 0.1 mm past its edge; at 114 V the 0.5 mm gaps clear A7/A5
# (0.40 mm) but not A6 (0.80 mm).

_QFN = "Package_DFN_QFN:QFN-16-1EP_3x3mm_P0.5mm_EP1.7x1.7mm"
_HV_CONF = {**_HV_PAD_VOLT, "coating": "conformal"}


def _belly(pins, lib=_QFN, ref="U1", extra=""):
    """`pins` = [(number, net, x, y, w, h)] in footprint coordinates."""
    pads = "".join(
        f'    (pad "{n}" smd rect (at {x} {y}) (size {w} {h}) '
        f'(layers "F.Cu" "F.Paste" "F.Mask") (net "{net}"))\n'
        for n, net, x, y, w, h in pins)
    return (f'  (footprint "{lib}" (at 10 5) (layer "F.Cu")\n'
            f'    (property "Reference" "{ref}" (at 0 -3 0) (layer "F.SilkS"))\n'
            f'    (fp_rect (start -1.5 -1.5) (end 1.5 1.5) '
            f'(stroke (width 0.1)) (fill no) (layer "F.Fab"))\n'
            f'{pads}  )\n{extra}')


# two neighbouring pins 0.5 mm apart, 0.5 mm of each under the body
_PIN_PAIR = [("1", "HV", -1.3, -0.375, 0.6, 0.25),
             ("2", "GND", -1.3, 0.375, 0.6, 0.25)]


def test_conformal_gap_under_qfn_body_scored_a6(tmp_path_factory, tmp_path):
    """The issue's case: pin-to-pin gaps under the body clear A7 but not A6.
    Same footprint, so the land_pattern_pitch warning, at the A6 figure."""
    bg = _board(tmp_path_factory, "belly_pins", _belly(_PIN_PAIR))
    payload = _run(bg, _cons(tmp_path, _HV_CONF))
    vs = payload["violations"]
    assert len(vs) == 1, json.dumps(vs)
    v = vs[0]
    assert v["rows"] == ["A6", "A6"] and v["required_mm"] == 0.80
    assert v["spacing_mm"] == pytest.approx(0.5, abs=0.005)
    assert v["under_body"] == "U1" and v["body_source"] == "F.Fab"
    assert v["severity"] == "warning"
    assert v["waiver_class"] == "land_pattern_pitch"
    assert "conformal coat does not reach" in v["msg"]
    assert payload["under_bodies"] == [
        {"ref": "U1", "side": "F", "source": "F.Fab"}]
    pairs = [p for e in payload["checked"] for p in e.get("pairs", [])]
    assert sum(p["under_body_under"] for p in pairs) == 1


def test_conformal_track_under_qfn_body_is_error(tmp_path_factory, tmp_path):
    """Another net's track routed under the body 0.5 mm from an HV pin:
    uncoated there (A6 pad / B4 track), an error, not a waiver."""
    pin = [("1", "HV", -1.35, 0, 0.5, 0.25)]          # inner end x = 8.9
    track = ('  (segment (start 9.5 4) (end 9.5 6) (width 0.2) '
             '(layer "F.Cu") (net "GND"))\n')         # edge x = 9.4
    bg = _board(tmp_path_factory, "belly_trk", _belly(pin, extra=track))
    payload = _run(bg, _cons(tmp_path, _HV_CONF))
    vs = payload["violations"]
    assert len(vs) == 1, json.dumps(vs)
    v = vs[0]
    assert v["severity"] == "error" and "waiver_class" not in v
    assert v["rows"] == ["A6", "B4"] and v["required_mm"] == 0.80
    assert v["spacing_mm"] == pytest.approx(0.5, abs=0.005)
    assert v["under_body"] == "U1"


def test_conformal_leaded_part_keeps_a7(tmp_path_factory, tmp_path):
    """A gull-wing part stands off: coat flows under it, A7 stands."""
    lib = "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm"
    bg = _board(tmp_path_factory, "soic_pins", _belly(_PIN_PAIR, lib=lib))
    payload = _run(bg, _cons(tmp_path, _HV_CONF))
    assert payload["violations"] == []
    assert payload["under_bodies"] == []


def test_conformal_gap_outside_body_keeps_a7(tmp_path_factory, tmp_path):
    """Pins wholly outside the body outline: the coat reaches the gap."""
    pins = [("1", "HV", -2.0, -0.375, 0.6, 0.25),
            ("2", "GND", -2.0, 0.375, 0.6, 0.25)]
    bg = _board(tmp_path_factory, "belly_out", _belly(pins))
    payload = _run(bg, _cons(tmp_path, _HV_CONF))
    assert payload["violations"] == []
    assert [b["ref"] for b in payload["under_bodies"]] == ["U1"]


def test_uncoated_board_ignores_bodies(tmp_path_factory, tmp_path):
    """Only a conformal board reads bodies; uncoated pins are A6 anyway."""
    bg = _board(tmp_path_factory, "belly_none", _belly(_PIN_PAIR))
    payload = _run(bg, _cons(tmp_path, _HV_PAD_VOLT))
    assert "under_bodies" not in payload
    v, = payload["violations"]
    assert v["rows"] == ["A6", "A6"] and "under_body" not in v


# ---- #1585: hv_net_unruled, netless copper, hv_margin_thin, negative returns

def _kinds(payload, kind):
    return [v for v in payload["violations"] if v.get("kind") == kind]


def _hv_gnd(gap, other='(net "GND")'):
    """HV track and a second track `gap` mm away (edge to edge) on F.Cu."""
    return ('  (segment (start 2 2) (end 18 2) (width 0.5) (layer "F.Cu") '
            '(net "HV"))\n'
            f'  (segment (start 2 {2 + 0.5 + gap}) (end 18 {2 + 0.5 + gap}) '
            f'(width 0.5) (layer "F.Cu") {other})\n')


def _dru(*rules):
    body = "".join(
        f'(rule "{n}"\n\t(constraint clearance (min {mm}mm))\n'
        + (f"\t(layer {layer})\n" if layer else "")
        + (f'\t(condition "{cond}")\n' if cond else "") + ")\n"
        for n, mm, cond, layer in rules)
    return "(version 1)\n" + body


def _with_dru(tmp_path_factory, tmp_path, name, body, dru, volt=_C_VOLT,
              *extra):
    bg = _board(tmp_path_factory, name, body)
    if dru is not None:
        bg.path.with_suffix(".kicad_dru").write_text(dru, encoding="utf-8")
    return _run(bg, _cons(tmp_path, volt), *extra)


@pytest.mark.parametrize("cond, want", [
    ("A.NetName == 'HV'", {"kind": "net", "net": "HV", "pad": False}),
    ("B.NetName=='HV'", {"kind": "net", "net": "HV", "pad": False}),
    ("(A.NetName == 'HV' || B.NetName == 'HV')",
     {"kind": "net", "net": "HV", "pad": False}),
    ("A.NetName == 'HV' && (A.Type == 'Pad' || B.Type == 'Pad')",
     {"kind": "net", "net": "HV", "pad": True}),
    ("A.NetName == '/a' && B.NetName == '/b'",
     {"kind": "pair", "a": "/a", "b": "/b", "pad": False}),
    ("A.NetName == 'HV' && (A.Type == 'pad' || B.Type == 'PAD')",
     {"kind": "net", "net": "HV", "pad": True}),
    ("(A.NetName == 'a' && B.NetName == 'b') || "
     "(A.NetName == 'b' && B.NetName == 'a')",
     {"kind": "pair", "a": "a", "b": "b", "pad": False}),
    ("((A.NetName == 'a' && B.NetName == 'b') || (A.NetName == 'b' && "
     "B.NetName == 'a')) && (A.Type == 'Pad' || B.Type == 'Pad')",
     {"kind": "pair", "a": "a", "b": "b", "pad": True}),
    ("(A.NetName == 'a' && B.NetName == 'b') || "
     "(A.NetName == 'a' && B.NetName == 'c')", None),
    ("A.NetName == 'HV' && A.Layer == 'F.Cu'", None),
    ("A.NetClass == 'HV'", None),
    ("A.NetName == 'HV' || B.NetName == 'LV'", None),
    ("A.NetName == 'a' && A.NetName == 'b'", None),
    ("", None),
])
def test_parse_net_scope_forms(cond, want):
    assert check_creepage.parse_net_scope(cond) == want


@pytest.mark.parametrize("pattern, net, hit", [
    ("HV", "HV", True), ("H*", "HV", True), ("/hv?", "/hv1", True),
    ("HV", "HV2", False), ("H.", "HV", False), ("*", "", True)])
def test_net_match_wildcards(pattern, net, hit):
    assert check_creepage._net_match(pattern, net) is hit


def test_unruled_net_without_rule_warns(tmp_path_factory, tmp_path):
    p = _with_dru(tmp_path_factory, tmp_path, "unr_none", _hv_gnd(1.0),
                  _dru(("floor", 0.1016, "A.NetName == 'GND'", None)))
    v, = _kinds(p, "hv_net_unruled")
    assert v["severity"] == "warning" and v["net"] == "HV"
    assert v["required_mm"] == [0.6, 0.8] and v["dru_mm"] == [None, None]
    assert "no rule covers them" in v["msg"]


def test_unruled_net_with_track_rule_only_warns_for_lands(tmp_path_factory,
                                                         tmp_path):
    p = _with_dru(tmp_path_factory, tmp_path, "unr_trk", _hv_gnd(1.0),
                  _dru(("hv", 0.6, "A.NetName == 'HV'", None)))
    v, = _kinds(p, "hv_net_unruled")
    assert v["dru_mm"] == [0.6, 0.6]
    assert "lands need 0.80 mm" in v["msg"] and "outer tracks" not in v["msg"]


def test_net_rules_unconditioned_holds_every_net():
    rows = [{"name": "floor", "constraint": "clearance", "min_mm": 0.2,
             "layer": None, "condition": None},
            {"name": "w", "constraint": "track_width", "min_mm": 0.2,
             "layer": None, "condition": None}]
    r, = check_creepage.net_rules(rows)
    assert (r["kind"], r["net"], r["pad"], r["rule"]) == ("net", "*", False,
                                                          "floor")


@pytest.mark.parametrize("rules", [
    [("hv", 0.8, "A.NetName == 'HV'", None)],
    [("hv", 0.8, "(A.NetName == 'HV' || B.NetName == 'HV')", None)],
    [("floor", 0.8, "", None)],                       # unconditioned
    [("floor", 0.1, "", None), ("hv", 0.8, "A.NetName == 'HV'", None)],
    [("hv_f", 0.8, "A.NetName == 'HV'", "F.Cu"),
     ("hv_b", 0.8, "A.NetName == 'HV'", "B.Cu")],
    [("hv", 0.8, "A.NetName == 'H*'", None)],
    [("hv", 0.6, "A.NetName == 'HV'", None),
     ("hv_land", 0.8, "A.NetName == 'HV' && (A.Type == 'Pad' || "
      "B.Type == 'Pad')", "outer")],
])
def test_unruled_net_quiet_when_covered(tmp_path_factory, tmp_path, rules):
    p = _with_dru(tmp_path_factory, tmp_path, "unr_ok", _hv_gnd(1.0),
                  _dru(*rules))
    assert _kinds(p, "hv_net_unruled") == []


@pytest.mark.parametrize("rules", [
    [("hv", 0.8, "A.NetName == 'HV'", "inner")],       # not on outer copper
    [("hv", 0.8, "A.NetName == 'HV' && B.NetName == 'GND'", None)],  # pair
    [("hv", 0.8, "A.NetName == 'HV' && A.Layer == 'F.Cu'", None)],   # unread
    [("hv", 0.8, "A.NetName == 'HV'", "F.Cu")],        # B.Cu left open
    [("hv", 0.8, "A.NetName == 'HV'", None),           # a later rule relaxes it
     ("floor", 0.1, "", None)],
])
def test_unruled_net_rule_that_does_not_cover(tmp_path_factory, tmp_path,
                                              rules):
    p = _with_dru(tmp_path_factory, tmp_path, "unr_no", _hv_gnd(1.0),
                  _dru(*rules))
    assert len(_kinds(p, "hv_net_unruled")) == 1


def test_unruled_net_rules_gen_output_is_quiet(tmp_path_factory, tmp_path):
    import rules_gen
    for coating in ("none", "soldermask", "conformal"):
        cons = {**_C_VOLT, "voltages": [{"net": "HV", "voltage": 400}],
                "coating": coating}
        rules, _ = rules_gen.voltage_rules(cons, {"min_clearance_mm": 0.127})
        p = _with_dru(tmp_path_factory, tmp_path, f"unr_rg_{coating}",
                      _hv_gnd(9.0), rules_gen.render_dru(rules), cons)
        assert _kinds(p, "hv_net_unruled") == [], coating


def test_unruled_net_no_dru_is_not_judged(tmp_path_factory, tmp_path):
    p = _with_dru(tmp_path_factory, tmp_path, "unr_nodru", _hv_gnd(1.0), None)
    assert _kinds(p, "hv_net_unruled") == []
    assert any("no .kicad_dru" in s for s in p["not_judged"])


def test_netless_track_swept_as_0v(tmp_path_factory, tmp_path):
    p = _with_dru(tmp_path_factory, tmp_path, "netless_trk",
                  _hv_gnd(0.3, other=""), None)
    v, = _kinds(p, "creepage")
    assert v["severity"] == "error" and v["other_net"] == ""
    assert v["netless"] is True and "netless copper" in v["msg"]
    assert v["spacing_mm"] == pytest.approx(0.3, abs=0.005)


def test_netless_pad_swept_npth_not(tmp_path_factory, tmp_path):
    body = (_hv_gnd(5.0, other='(net "GND")') +
            '  (footprint "t:MH" (at 6 2.95) (layer "F.Cu")\n'
            '    (property "Reference" "H1" (at 0 0 0) (layer "F.SilkS"))\n'
            '    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu")))\n'
            '  (footprint "t:MH" (at 12 2.95) (layer "F.Cu")\n'
            '    (property "Reference" "H2" (at 0 0 0) (layer "F.SilkS"))\n'
            '    (pad "" np_thru_hole circle (at 0 0) (size 1 1) (drill 1) '
            '(layers "*.Cu" "*.Mask")))\n')
    p = _with_dru(tmp_path_factory, tmp_path, "netless_pad", body, None)
    vs = _kinds(p, "creepage")
    assert [v["refs"] for v in vs] == [["H1"]], json.dumps(vs)
    assert vs[0]["netless"] is True


def test_margin_thin_against_ipc_row(tmp_path_factory, tmp_path):
    p = _with_dru(tmp_path_factory, tmp_path, "thin_ipc", _hv_gnd(0.62), None)
    assert _kinds(p, "creepage") == []
    v, = _kinds(p, "hv_margin_thin")
    assert v["severity"] == "warning" and "dru_rule" not in v
    assert v["required_mm"] == 0.6 and v["margin_mm"] == pytest.approx(0.02)
    assert v["etch_tolerance_mm"] == 0.05 and "IPC-2221 B2/B2" in v["msg"]
    pairs = [q for e in p["checked"] for q in e["pairs"]]
    assert sum(q["margin_thin"] for q in pairs) == 1


@pytest.mark.parametrize("gap, extra", [
    (0.66, ()),                              # clear of the tolerance
    (0.62, ("--etch-tolerance", "0")),       # turned off
])
def test_margin_thin_quiet(tmp_path_factory, tmp_path, gap, extra):
    p = _with_dru(tmp_path_factory, tmp_path, "thin_q", _hv_gnd(gap), None,
                  _C_VOLT, *extra)
    assert _kinds(p, "hv_margin_thin") == []
    assert p["etch_tolerance_mm"] == (0.0 if extra else 0.05)


def test_margin_thin_wider_tolerance(tmp_path_factory, tmp_path):
    p = _with_dru(tmp_path_factory, tmp_path, "thin_w", _hv_gnd(0.66), None,
                  _C_VOLT, "--etch-tolerance", "0.1")
    v, = _kinds(p, "hv_margin_thin")
    assert v["etch_tolerance_mm"] == 0.1


def test_margin_thin_against_board_rule(tmp_path_factory, tmp_path):
    dru = _dru(("aiee_hv_114v_HV", 1.0, "A.NetName == 'HV'", None))
    p = _with_dru(tmp_path_factory, tmp_path, "thin_dru", _hv_gnd(1.02), dru)
    v, = _kinds(p, "hv_margin_thin")
    assert v["dru_rule"] == "aiee_hv_114v_HV" and v["required_mm"] == 1.0
    assert v["ipc_mm"] == 0.6 and "board rule 'aiee_hv_114v_HV'" in v["msg"]
    assert "rule_within_tolerance" not in v and v["thin_count"] == 1
    # min_gap_mm looks only as far as IPC, not the widened thin bound
    pairs = [q for e in p["checked"] for q in e["pairs"]]
    assert [q["min_gap_mm"] for q in pairs] == [None]
    p = _with_dru(tmp_path_factory, tmp_path, "thin_dru_ok", _hv_gnd(1.1),
                  dru)
    assert _kinds(p, "hv_margin_thin") == []


def test_margin_thin_gap_under_board_rule(tmp_path_factory, tmp_path):
    dru = _dru(("hv", 1.0, "A.NetName == 'HV'", None))
    p = _with_dru(tmp_path_factory, tmp_path, "thin_under", _hv_gnd(0.9), dru)
    v, = _kinds(p, "hv_margin_thin")
    assert "already 0.100 mm under" in v["msg"]
    assert v["margin_mm"] == pytest.approx(-0.1)


def test_margin_thin_pair_rule_wins(tmp_path_factory, tmp_path):
    dru = _dru(("hv", 1.0, "A.NetName == 'HV'", None),
               ("hv_gnd", 0.7, "A.NetName == 'GND' && B.NetName == 'HV'",
                None))
    p = _with_dru(tmp_path_factory, tmp_path, "thin_pair", _hv_gnd(0.72), dru)
    v, = _kinds(p, "hv_margin_thin")
    assert v["dru_rule"] == "hv_gnd" and v["required_mm"] == 0.7
    p = _with_dru(tmp_path_factory, tmp_path, "thin_pair_ok", _hv_gnd(0.9),
                  dru)
    assert _kinds(p, "hv_margin_thin") == []


def test_margin_thin_later_wide_rule_beats_pair(tmp_path_factory, tmp_path):
    """KiCad applies the last matching rule, pair or not."""
    dru = _dru(("hv_gnd", 0.7, "A.NetName == 'GND' && B.NetName == 'HV'",
                None), ("hv", 1.0, "A.NetName == 'HV'", None))
    p = _with_dru(tmp_path_factory, tmp_path, "thin_last", _hv_gnd(1.02), dru)
    v, = _kinds(p, "hv_margin_thin")
    assert v["dru_rule"] == "hv" and v["required_mm"] == 1.0


def test_margin_thin_rules_gen_board_one_warning(tmp_path_factory, tmp_path):
    """rules_gen holds HV at exactly IPC; a router that uses the rule leaves
    every gap at it. One warning per pair and layer, not one per gap, and it
    says the rule is the fix."""
    import rules_gen
    rules, _ = rules_gen.voltage_rules(_C_VOLT, {"min_clearance_mm": 0.127})
    body = ('  (segment (start 2 2) (end 30 2) (width 0.5) (layer "F.Cu") '
            '(net "HV"))\n')
    for x in (2, 8, 14, 20, 26):
        body += (f'  (segment (start {x} 3.1) (end {x + 3} 3.1) (width 0.5) '
                 '(layer "F.Cu") (net "GND"))\n')
    p = _with_dru(tmp_path_factory, tmp_path, "thin_rg", body,
                  rules_gen.render_dru(rules))
    assert _kinds(p, "creepage") == [] and _kinds(p, "hv_net_unruled") == []
    v, = _kinds(p, "hv_margin_thin")
    assert v["thin_count"] == 5 and len(v["thin_at"]) == 5
    assert v["rule_within_tolerance"].startswith("aiee_hv_")
    assert "raise the rule to 0.65 mm" in v["msg"] and "5 such gaps" in v["msg"]


def test_margin_thin_not_on_reported_gap(tmp_path_factory, tmp_path):
    p = _with_dru(tmp_path_factory, tmp_path, "thin_err", _hv_gnd(0.4), None)
    assert len(_kinds(p, "creepage")) == 1
    assert _kinds(p, "hv_margin_thin") == []


def _two_pin(ref, value, a, b, x, lib="t:R"):
    return (f'  (footprint "{lib}" (at {x} 8) (layer "F.Cu")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS"))\n'
            f'    (property "Value" "{value}" (at 0 0 0) (layer "F.Fab"))\n'
            f'    (pad "1" smd rect (at -0.5 0) (size 0.4 0.4) (layers "F.Cu") '
            f'(net "{a}"))\n'
            f'    (pad "2" smd rect (at 0.5 0) (size 0.4 0.4) (layers "F.Cu") '
            f'(net "{b}")))\n')


def _neg(volts):
    return {"voltages": [{"net": n, "voltage": v} for n, v in volts]}


@pytest.mark.parametrize("net", ["RTN", "-48V_RTN", "/pwr/48V_RTN", "GND"])
def test_negative_return_by_name(tmp_path_factory, tmp_path, net):
    p = _with_dru(tmp_path_factory, tmp_path, "neg_name",
                  _two_pin("R1", "10k", net, "N9", 5), None,
                  _neg([(net, -48)]))
    v, = _kinds(p, "creepage_return_negative")
    assert v["net"] == net and v["via"] == [] and v["severity"] == "warning"


@pytest.mark.parametrize("parts, via", [
    (_two_pin("R1", "0", "-48V", "GND", 5), ["R1"]),
    (_two_pin("R1", "0R", "-48V", "N1", 5)
     + _two_pin("FB1", "600R@100MHz", "N1", "AGND", 9), ["R1", "FB1"]),
    (_two_pin("JP1", "Bridged", "-48V", "RTN", 5, lib="Jumper:SJ"), ["JP1"]),
])
def test_negative_return_joined_at_dc(tmp_path_factory, tmp_path, parts,
                                      via):
    p = _with_dru(tmp_path_factory, tmp_path, "neg_link", parts, None,
                  _neg([("-48V", -48)]))
    v, = _kinds(p, "creepage_return_negative")
    assert v["via"] == via and set(v["refs"]) == set(via)


@pytest.mark.parametrize("parts, volts", [
    (_two_pin("R1", "10k", "-48V", "GND", 5), [("-48V", -48)]),
    (_two_pin("JP1", "Open", "-48V", "GND", 5, lib="Jumper:SJ"),
     [("-48V", -48)]),
    (_two_pin("R1", "10k", "VSS", "N8", 5)
     + _two_pin("R2", "10k", "/a/VSSA", "N9", 9), [("VSS", -5), ("/a/VSSA", -5)]),
    (_two_pin("JP1", "NC", "-48V", "GND", 5, lib="Jumper:SJ"),
     [("-48V", -48)]),                               # NC: not read as closed
    (_two_pin("R1", "10k", "N1", "N2", 5), [("RTN", -48)]),  # not on board
    (_two_pin("R1", "0", "-5V", "GND", 5), [("-5V", 5)]),       # positive
])
def test_negative_return_quiet(tmp_path_factory, tmp_path, parts, volts):
    p = _with_dru(tmp_path_factory, tmp_path, "neg_q", parts, None,
                  _neg(volts))
    assert _kinds(p, "creepage_return_negative") == []

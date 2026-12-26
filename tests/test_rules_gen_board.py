"""rules_gen on a dense 2-layer power board (lite-main, hifi-receiver-2):
plane_fed rails sized for their taps, neck-down rules where a power net meets
pads narrower than its width, and power-class clearance no wider than the
pins. Pure tests on a synthetic board file; no KiCad needed."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
SKILL = REPO
SCRIPTS = SKILL / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import check_current  # noqa: E402
import geom  # noqa: E402
import rules_gen  # noqa: E402

CAP = yaml.safe_load((SKILL / "reference" / "jlc_capabilities.yaml")
                     .read_text("utf-8"))["design_rules"]["2layer_1oz"]
STACKUP = yaml.safe_load((SKILL / "reference" / "stackups.yaml")
                         .read_text("utf-8"))["stackups"]["JLC2313_1.6"]

PCB = """(kicad_pcb (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (net 0 "") (net 1 "VBUS") (net 2 "CC1") (net 3 "GND") (net 4 "+5V")
  (footprint "t:U1" (layer "F.Cu") (at 10 10)
    (property "Reference" "U1" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 0.25 1.0) (layers "F.Cu") (net "VBUS"))
    (pad "2" smd rect (at 0.4 0) (size 0.25 1.0) (layers "F.Cu") (net "CC1"))
    (pad "3" smd rect (at 0.8 0) (size 0.25 1.0) (layers "F.Cu") (net "+5V"))
    (pad "4" smd rect (at 1.6 0) (size 0.6 1.0) (layers "F.Cu") (net "GND")))
  (footprint "t:J1" (layer "F.Cu") (at 20 10)
    (property "Reference" "J1" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 3.0 3.0) (layers "F.Cu") (net "VBUS"))
    (pad "2" smd rect (at 4 0) (size 3.0 3.0) (layers "F.Cu") (net "GND")))
  (gr_rect (start 0 0) (end 30 30) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
)
"""


@pytest.fixture
def bg(tmp_path):
    p = tmp_path / "b.kicad_pcb"
    p.write_text(PCB, encoding="utf-8")
    return geom.BoardGeom.from_file(p)


def _w(a, dt=10.0):
    return round(check_current.required_width_mm(a, dt, 0.035), 4)


def test_plane_fed_rail_is_sized_for_its_taps():
    cons = {"power": [{"net": "VBUS", "current_a": 5.0, "plane_fed": True},
                      {"net": "PVDD", "current_a": 5.0, "plane_fed": True,
                       "via_amps": 1.0},
                      {"net": "GND", "current_a": 5.0, "plane_fed": True,
                       "tap_current_a": 0.3},
                      {"net": "+5V", "current_a": 1.0}],
            "planes": [{"net": "VBUS", "layer": "F.Cu"},
                       {"net": "GND", "layer": "B.Cu"}]}
    rules, facts = rules_gen.power_rules(cons, 0.035)
    by = {f["net"]: f for f in facts}
    assert by["VBUS"]["tap_current_a"] == 0.5          # check_current's default
    assert by["VBUS"]["min_width_mm"] == _w(0.5)
    assert by["VBUS"]["trunk_width_mm"] == _w(5.0) > 2.0
    assert by["PVDD"]["min_width_mm"] == _w(1.0)        # its via_amps
    assert by["GND"]["min_width_mm"] == _w(0.3)         # its tap_current_a
    assert by["+5V"]["min_width_mm"] == _w(1.0)         # not plane_fed
    assert "plane_fed" not in by["+5V"]
    assert by["VBUS"]["plane_declared"] and not by["PVDD"]["plane_declared"]
    dru = {r.name: r.minv for r in rules}
    assert dru["aiee_pwr_width_VBUS"] == _w(0.5)
    # the tap never claims more than the rail
    _, f2 = rules_gen.power_rules(
        {"power": [{"net": "X", "current_a": 0.2, "plane_fed": True}]}, 0.035)
    assert f2[0]["min_width_mm"] == _w(0.2)


def test_rules_gen_warns_plane_fed_without_a_plane(tmp_path, capsys):
    c = tmp_path / "c.json"
    c.write_text(json.dumps({"power": [
        {"net": "VBUS", "current_a": 5.0, "plane_fed": True}]}))
    assert rules_gen.main(["--constraints", str(c), "--layers", "2"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["warnings"]) == 1 and "VBUS" in out["warnings"][0]


def test_power_class_clearance_is_the_fab_floor(bg):
    cons = {"power": [{"net": "VBUS", "current_a": 1.0},
                      {"net": "+5V", "current_a": 2.0}]}
    _, report = rules_gen.build(cons, CAP, STACKUP, False, bg)
    assert {c["clearance"] for c in report["classes"]} == \
        {CAP["min_clearance_mm"]}


def test_neck_rules_at_narrow_pads(bg):
    cons = {"power": [{"net": "VBUS", "current_a": 3.0},
                      {"net": "GND", "current_a": 0.3}]}
    rules, report = rules_gen.build(cons, CAP, STACKUP, False, bg)
    necks = {(n["net"], n["ref"]): n for n in report["necks"]}
    # VBUS (>2 mm at 3 A) meets U1's 0.25 mm pin and J1's 3 mm pad: only
    # U1 gets a neck, to the pin's own width
    assert set(necks) == {("VBUS", "U1")}
    assert necks[("VBUS", "U1")]["neck_mm"] == 0.25
    names = [r.name for r in rules]
    i_w = names.index("aiee_pwr_width_VBUS")
    i_n = names.index("aiee_pwr_neck_VBUS_U1")
    assert i_n > i_w                                  # later rule wins
    r = rules[i_n]
    assert r.constraint == "track_width" and r.minv == 0.25
    assert "A.intersectsCourtyard('U1')" in r.condition
    assert "A.NetName == 'VBUS'" in r.condition
    # GND's width fits every pad: no neck
    assert not any(n["net"] == "GND" for n in report["necks"])


def test_rules_gen_reads_the_board_beside_the_pro(tmp_path, capsys):
    (tmp_path / "b.kicad_pcb").write_text(PCB, encoding="utf-8")
    c = tmp_path / "c.json"
    c.write_text(json.dumps({"power": [{"net": "VBUS", "current_a": 3.0}]}))
    pro = tmp_path / "b.kicad_pro"
    assert rules_gen.main(["--constraints", str(c), "--layers", "2",
                           "--pro", str(pro)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["pcb"] == str(tmp_path / "b.kicad_pcb")
    assert [n["ref"] for n in out["necks"]] == ["U1"]
    assert rules_gen.main(["--constraints", str(c), "--layers", "2",
                           "--pcb", str(tmp_path / "nope.kicad_pcb")]) == 2


def test_package_ratings_emit_a_footprint_scoped_clearance_after_hv():
    """constraints package_ratings -> one courtyard-scoped clearance rule
    per part, after the HV rules (later wins in KiCad), in the shape
    check_creepage honours as a dru_footprint_scope waiver."""
    import check_creepage as cc
    cons = {"voltages": [{"net": "VIN", "voltage": 54}],
            "package_ratings": [{"ref": "U2", "clearance_mm": 0.1,
                                 "why": "LM5069 VIN pin at 0.5 mm pitch"}]}
    rules, report = rules_gen.build(cons, CAP, STACKUP, False)
    names = [r.name for r in rules]
    pkg = names.index("aiee_pkg_rating_U2")
    assert pkg > max(i for i, n in enumerate(names) if n.startswith("aiee_hv_"))
    r = rules[pkg]
    assert r.constraint == "clearance" and r.minv == 0.1
    # #649: zones are left out, so a pour under the part keeps the HV rule
    assert r.condition == ("A.intersectsCourtyard('U2') && "
                           "B.intersectsCourtyard('U2') && "
                           "A.Type != 'Zone' && B.Type != 'Zone'")
    assert report["package_rules"][0]["why"].startswith("LM5069")
    # check_creepage can read the scope back, zones excluded
    sc = cc.parse_footprint_scope(r.condition)
    assert sc["ref"] == "U2" and sc["courtyard"] and sc["no_zone"]


def test_package_ratings_reject_a_wildcard_ref():
    with pytest.raises(ValueError):
        rules_gen.package_rules({"package_ratings": [{"ref": "U*", "clearance_mm": 0.1}]})


def test_sense_pairs_get_no_impedance_rules():
    cons = {"diff_pairs": [{"p": "/a_KP", "n": "/a_KN", "kind": "sense"},
                           {"p": "/USB_DP", "n": "/USB_DM"}]}
    pairs = rules_gen.detect_diff_pairs(cons)
    assert [p["p"] for p in pairs] == ["/USB_DP"]


def test_package_rating_pads_only_scopes_to_the_parts_own_pads():
    (r,), _ = rules_gen.package_rules({"package_ratings": [
        {"ref": "J3", "clearance_mm": 0.09, "pads_only": True}]})
    assert r.condition == "A.memberOfFootprint('J3') && B.memberOfFootprint('J3')"


def test_package_rating_layer_keeps_the_other_side_at_its_floor():
    """The courtyard term is layer-blind: a 0.13 rating on a top-side QFN
    also lowered B.Cu under it below JLC's 2 oz outer 0.15 (dfm_release
    caught it, DRC can't). `layer` scopes the rule to the part's side."""
    (r,), (f,) = rules_gen.package_rules({"package_ratings": [
        {"ref": "U4", "clearance_mm": 0.13, "layer": "F.Cu"}]})
    assert '\t(layer "F.Cu")' in r.render()
    assert f["layer"] == "F.Cu"
    (r,), _ = rules_gen.package_rules({"package_ratings": [
        {"ref": "U4", "clearance_mm": 0.13}]})
    assert "(layer" not in r.render()
    with pytest.raises(ValueError):
        rules_gen.package_rules({"package_ratings": [
            {"ref": "U4", "clearance_mm": 0.13, "layer": "In1.Cu"}]})


def test_sense_width_rule_only_for_declared_sense_lines():
    """#1042: a rail with sense_pads gets one track_width rule at the fab
    minimum, held to its tracks inside route_critical's sense marks; a rail
    without them gets none."""
    cons = {"power": [
        {"net": "KP", "current_a": 3.0, "sense_pads": {"R911.1": "C911.1"}},
        {"net": "+5V", "current_a": 3.0}]}
    rules, facts = rules_gen.sense_width_rules(cons, CAP)
    [r] = rules
    assert r.name == "aiee_sense_width_KP" and r.constraint == "track_width"
    assert "A.NetName == 'KP'" in r.condition
    assert f"enclosedByArea('{rules_gen.SENSE_MARK}_*')" in r.condition
    assert facts == [{"net": "KP", "width_mm": CAP["min_trace_width_mm"],
                      "rule": r.name, "sense_pads": ["R911.1"],
                      "marked": False}]


def test_sense_width_rule_for_a_marked_hand_routed_line(tmp_path):
    """#1077: a rail with no sense_pads whose track sense_mark.py marked
    (a shunt's line into an amplifier) gets the rule too; its rail
    tracks outside the mark do not make it a sense net."""
    import sense_mark
    pcb = tmp_path / "m.kicad_pcb"
    seg = ('  (segment (start {} 5) (end {} 5) (width {}) (layer "F.Cu") '
           '(net "A"))\n')
    body = seg.format(5, 20, 2) + seg.format(20, 40, 0.2)
    pcb.write_text(f"""(kicad_pcb (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
{body})
""", encoding="utf-8")
    cons = {"power": [{"net": "A", "current_a": 3.0}]}
    assert rules_gen.sense_width_rules(
        cons, CAP, geom.BoardGeom.from_file(pcb)) == ([], [])
    thin = [t for t in geom.BoardGeom.from_file(pcb).tracks_of(net="A")
            if t.width < 1]
    zones = ""
    for a in sense_mark.mark_areas(thin, "U1_1"):
        pts = " ".join(f"(xy {x} {y})" for x, y in a["poly"])
        zones += (f'  (zone (net 0) (net_name "") (layer "F.Cu") '
                  f'(name "{a['name']}") (hatch edge 0.5)\n'
                  '    (keepout (tracks allowed) (vias allowed) (pads allowed) '
                  '(copperpour allowed) (footprints allowed))\n'
                  f'    (polygon (pts {pts})))\n')
    pcb.write_text(pcb.read_text().replace(body, body + zones))
    [r], [f] = rules_gen.sense_width_rules(
        cons, CAP, geom.BoardGeom.from_file(pcb))
    assert r.name == "aiee_sense_width_A" and f["marked"]


def _clearance_for(rules, cls_of, a, b, layer):
    """KiCad's clearance for nets a, b on a layer from a rule list: the
    last clearance rule that matches wins (hasNetclass / no condition
    only, both ways round, the shapes this test writes)."""
    import re
    for r in reversed(rules):
        if r.constraint != "clearance":
            continue
        if r.layer == "inner" and layer in ("F.Cu", "B.Cu"):
            continue
        if r.layer == "outer" and layer not in ("F.Cu", "B.Cu"):
            continue
        if r.condition is None:
            return r.minv
        m = re.fullmatch(r"A\.hasNetclass\('([^']+)'\)", r.condition)
        if m and m.group(1) in (cls_of.get(a), cls_of.get(b)):
            return r.minv
    return None


def test_wider_net_class_clearance_survives_rules_gen(tmp_path, capsys):
    """#1563: a .kicad_pro class at 0.2 mm over a 0.127 mm Default and
    floor. KiCad lets a matching custom rule win outright, so before the
    fix the unconditioned aiee_clearance_floor graded +5V/GND at 0.127
    and a 0.5 mm zone's fill sat 0.127 mm from every pad."""
    pcb = tmp_path / "b.kicad_pcb"
    zone = ('  (zone (net 3) (net_name "GND") (layer "B.Cu") (name "gnd") '
            '(connect_pads (clearance 0.5)) (min_thickness 0.2)\n'
            '    (polygon (pts (xy 0 0) (xy 30 0) (xy 30 30) (xy 0 30))))\n')
    pcb.write_text(PCB.replace('  (gr_rect', zone + '  (gr_rect'),
                   encoding="utf-8")
    default = rules_gen.default_class(CAP)
    pcb.with_suffix(".kicad_pro").write_text(json.dumps({"net_settings": {
        "classes": [{**default, "clearance": 0.127},
                    {**default, "name": "Rail", "clearance": 0.2},
                    {**default, "name": "Tight", "clearance": 0.127},
                    {**default, "name": "Wide", "clearance": 0.3}],
        "netclass_patterns": [{"netclass": "Rail", "pattern": "+5V"},
                              {"netclass": "Rail", "pattern": "GND"},
                              {"netclass": "Wide", "pattern": "VBUS"}]}}),
        encoding="utf-8")
    dru = tmp_path / "b.kicad_dru"
    assert rules_gen.main(["--layers", "2", "--pcb", str(pcb),
                           "--out-dru", str(dru)]) == 0
    out = json.loads(capsys.readouterr().out)
    names = out["rule_names"]
    # one rule per class wider than Default, ascending, right after the
    # baseline and before the footprint waivers and design rules
    assert [f["netclass"] for f in out["class_clearance_rules"]] == \
        ["Rail", "Wide"]
    i_floor = names.index("aiee_clearance_floor")
    i_rail = names.index("aiee_netclass_clr_Rail")
    i_wide = names.index("aiee_netclass_clr_Wide")
    assert i_floor < i_rail < i_wide
    assert i_wide < min((i for i, n in enumerate(names)
                         if n.startswith("aiee_fpw")), default=len(names))
    text = dru.read_text(encoding="utf-8")
    assert "(condition \"A.hasNetclass('Rail')\")" in text
    assert "(constraint clearance (min 0.2000mm))" in text
    assert "aiee_netclass_clr_Tight" not in text
    # what DRC grades: the class, not the floor; the widest class wins
    rules = [rules_gen.Rule(n, "clearance", m, condition=c or None)
             for n, m, c in _parse_clearance_rules(text)]
    cls_of = {"+5V": "Rail", "GND": "Rail", "VBUS": "Wide"}
    assert _clearance_for(rules, cls_of, "+5V", "CC1", "F.Cu") == 0.2
    assert _clearance_for(rules, cls_of, "GND", "VBUS", "F.Cu") == 0.3
    assert _clearance_for(rules, cls_of, "CC1", "X", "F.Cu") == 0.127
    # the zone's own 0.5 mm is still under a rule: said, not hidden
    assert out["zone_clearance_overridden"] == [
        {"net": "GND", "name": "gnd", "layers": ["B.Cu"],
         "clearance_mm": 0.5}]


def _parse_clearance_rules(text):
    import re
    return [(n, float(m), c) for n, m, c in re.findall(
        r'\(rule "([^"]+)"\n(?:\t\(layer [^)]*\)\n)?\t\(constraint clearance '
        r'\(min ([0-9.]+)mm\)\)\n(?:\t\(condition "([^"]*)"\)\n)?\)', text)]


def test_class_clearance_rules_layers_and_skips():
    """A class only above the inner floor gets an inner-layer rule (the
    outer floor already holds it); a Default at the floor, classes at or
    under it and rules_gen's own HV classes (their aiee_hv_* rules carry
    them) get none."""
    cap = yaml.safe_load((SKILL / "reference" / "jlc_capabilities.yaml")
                         .read_text("utf-8"))["design_rules"]["4layer_2oz"]
    cls = [{"name": "Default", "clearance": 0.1016},
           {"name": "Mid", "clearance": 0.12},
           {"name": "Big", "clearance": 0.25},
           {"name": "HV_0p6mm", "clearance": 0.6},
           {"name": "Pwr_1mm_HV_0p6mm", "clearance": 0.6}]
    rules, facts = rules_gen.class_clearance_rules(cls, cap)
    assert [(r.name, r.minv, r.layer, r.condition) for r in rules] == [
        ("aiee_netclass_clr_Mid", 0.12, "inner", "A.hasNetclass('Mid')"),
        ("aiee_netclass_clr_Big", 0.25, None, "A.hasNetclass('Big')")]
    assert facts[0] == {"netclass": "Mid", "clearance_mm": 0.12,
                        "layer": "inner", "rule": "aiee_netclass_clr_Mid"}
    # rules_gen's own classes with --pro: all at Default's floored value
    _, report = rules_gen.build({"power": [{"net": "VBUS", "current_a": 3.0}]},
                                CAP, STACKUP, False)
    assert rules_gen.class_clearance_rules(
        rules_gen.pro_classes({}, report["classes"], CAP), CAP) == ([], [])


def test_default_class_wider_than_the_floor_gets_a_rule():
    """Every class at 0.2 over a 0.127 floor, Default included, was graded
    and poured at 0.127: no class was wider than Default, so none got a rule."""
    only = [{"name": "Default", "clearance": 0.2}]
    rules, _ = rules_gen.class_clearance_rules(only, CAP)
    assert [(r.name, r.minv, r.layer, r.condition) for r in rules] == [
        ("aiee_netclass_clr_Default", 0.2, None, "A.hasNetclass('Default')")]

    # an equal class needs its own rule (hasNetclass('Default') does not
    # match its nets); Default comes first so wider classes win
    cls = only + [{"name": "Amp", "clearance": 0.2},
                  {"name": "Mid", "clearance": 0.15},
                  {"name": "Wide", "clearance": 0.3},
                  {"name": "Floor", "clearance": 0.127}]
    rules, facts = rules_gen.class_clearance_rules(cls, CAP)
    assert [f["netclass"] for f in facts] == ["Mid", "Default", "Amp", "Wide"]
    floor = [rules_gen.Rule("aiee_clearance_floor", "clearance", 0.127)]
    cls_of = {"A": "Default", "B": "Default", "P1": "Amp", "P2": "Amp",
              "M1": "Mid", "M2": "Mid", "W": "Wide",
              "F1": "Floor", "F2": "Floor"}

    def gap(a, b):
        return _clearance_for(floor + rules, cls_of, a, b, "F.Cu")
    assert gap("A", "B") == gap("P1", "P2") == gap("M1", "A") == 0.2
    assert gap("A", "W") == 0.3
    assert gap("M1", "M2") == 0.15
    assert gap("F1", "F2") == 0.127

    # the Default --pro writes on any fab row is not a designer's choice
    rows = yaml.safe_load((SKILL / "reference" / "jlc_capabilities.yaml")
                          .read_text("utf-8"))["design_rules"]
    for cap in rows.values():
        assert rules_gen.class_clearance_rules(
            rules_gen.pro_classes({}, [], cap), cap) == ([], [])


def test_layer_count_comes_from_the_board_when_not_given(tmp_path, capsys):
    """Without --layers a 10-layer card got the 4-layer stackup's pair widths."""
    inner = " ".join(f'({4 + 2 * i} "In{i + 1}.Cu" signal)' for i in range(8))
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text(PCB.replace('(2 "B.Cu" signal)',
                               f'{inner} (2 "B.Cu" signal)'), encoding="utf-8")
    c = tmp_path / "constraints.json"
    c.write_text("{}", encoding="utf-8")

    def stackup(*args):
        assert rules_gen.main(["--constraints", str(c), *args]) == 0
        return json.loads(capsys.readouterr().out)["stackup"]

    assert stackup("--pcb", str(pcb)) == "JLC10161H-2116"
    assert stackup("--stackup", "JLC06161H-3313") == "JLC06161H-3313"
    assert stackup() == "JLC04161H-1080B"

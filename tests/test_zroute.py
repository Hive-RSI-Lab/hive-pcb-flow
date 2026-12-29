"""#489: the routers draw rules_gen's per-layer impedance widths.

rules_gen writes layer-scoped stripline width/gap rules (#323); zrules reads
them back, route_critical hands them to KRT (lib/krt_launch.py) and
route_auto writes them into the DSN as class layer_rules for Freerouting, so
an inner run is born at the width DRC grades it against.

Known answers (JLC06161H-3313, pours on In1/In3/In4, In2 stripline): 100 ohm
pair on In2 = 0.0889 mm (the fab floor) with a 0.1681 mm gap, outer F.Cu
0.0948/0.13; 50 ohm single-ended on In2 = 0.1194 mm. The live tests build a
6-layer board whose F.Cu/B.Cu are kept out across the middle, so the pair
and the 50 ohm net must go L1 -> L3 (In2) and back.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
REFERENCE = REPO / "reference"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import board_init  # noqa: E402
import check_diffpair  # noqa: E402
import env  # noqa: E402
import geom  # noqa: E402
import route_critical as rc  # noqa: E402
import routelib  # noqa: E402
import rules_gen  # noqa: E402
import zrules  # noqa: E402

STACKUP = "JLC06161H-3313"
PLANES = [{"layer": "In1.Cu", "net": "GND"}, {"layer": "In3.Cu", "net": "GND"},
          {"layer": "In4.Cu", "net": "GND"}]
CONS = {"planes": PLANES,
        "diff_pairs": [{"p": "/CK_P", "n": "/CK_N", "base": "CK", "impedance_ohm": 100}],
        "high_speed": [{"net": "/D0", "reference": "GND", "impedance_ohm": 50}]}


def _stackup():
    return yaml.safe_load((REFERENCE / "stackups.yaml").read_text("utf-8"))["stackups"][STACKUP]


def _cap():
    return yaml.safe_load((REFERENCE / "jlc_capabilities.yaml").read_text("utf-8")
                          )["design_rules"]["6layer_1oz"]


def _dru(bga_refs=None) -> str:
    cap, stk = _cap(), _stackup()
    floor = float(cap["min_trace_width_mm"])
    pairs = rules_gen.detect_diff_pairs(CONS)
    dr, _ = rules_gen.diff_pair_rules(pairs, stk, CONS, floor, bga_refs)
    zr, _ = rules_gen.impedance_rules(CONS, stk, pairs, floor, bga_refs)
    return rules_gen.render_dru(dr + zr)


# ------------------------------------------------------------ zrules

def test_layer_geometry_reads_rules_gen_output():
    geo = zrules.layer_geometry(_dru())
    ck = geo["/CK_P"]["In2.Cu"]
    assert ck["width_mm"] == pytest.approx(0.0889)
    assert ck["width_min_mm"] == pytest.approx(0.0889)     # never under the floor
    assert ck["width_max_mm"] == pytest.approx(0.0978)
    assert ck["gap_mm"] == pytest.approx(0.1681)
    assert ck["gap_min_mm"] == pytest.approx(0.1513)
    assert geo["/CK_N"] == geo["/CK_P"]
    d0 = geo["/D0"]["In2.Cu"]
    assert d0["width_mm"] == pytest.approx(0.1194) and "gap_mm" not in d0
    # outer-only and guard rules carry no per-layer width
    assert set(geo) == {"/CK_P", "/CK_N", "/D0"}
    assert all(set(v) == {"In2.Cu"} for v in geo.values())
    assert zrules.layer_widths(geo, ["/CK_P", "/CK_N"]) == {"In2.Cu": 0.0889}


def test_layer_geometry_ignores_bga_courtyard_terms():
    geo = zrules.layer_geometry(_dru(["U100"]))
    assert set(geo) == {"/CK_P", "/CK_N", "/D0"}
    assert geo["/D0"]["In2.Cu"]["width_mm"] == pytest.approx(0.1194)


def test_layer_geometry_empty_and_missing(tmp_path):
    assert zrules.layer_geometry("") == {}
    assert zrules.board_layer_geometry(tmp_path / "x.kicad_pcb") == {}


# #1564: KiCad lets a rule close inline; each rule must be read on its own
_Z_A = ('(rule "aiee_z50_w_A_In1.Cu"\n  (layer "In1.Cu")\n'
        '  (constraint track_width (min 0.1mm) (opt 0.12mm) (max 0.13mm))\n'
        '  (condition "A.NetName == \'A\'"))')
_Z_B = ('(rule "aiee_z50_w_B_In2.Cu"\n  (layer "In2.Cu")\n'
        '  (constraint track_width (min 0.19mm) (opt 0.21mm) (max 0.23mm))\n'
        '  (condition "A.NetName == \'B\'")\n)')
_HV_INLINE = ('(rule "HV_clearance" (constraint clearance (min 1.0mm)) '
              '(condition "A.NetClass == \'HV\'"))')


def _w(geo, net):
    return {lay: g["width_mm"] for lay, g in geo.get(net, {}).items()}


def test_layer_geometry_after_a_rule_closed_inline():
    a_own_line = _Z_A[:-1] + "\n)"
    geo = zrules.layer_geometry("(version 1)\n" + _HV_INLINE + "\n" + a_own_line + "\n")
    assert _w(geo, "A") == {"In1.Cu": pytest.approx(0.12)}


def test_layer_geometry_inline_rule_does_not_swallow_the_next():
    geo = zrules.layer_geometry("(version 1)\n" + _Z_A + "\n" + _Z_B + "\n")
    assert _w(geo, "A") == {"In1.Cu": pytest.approx(0.12)}
    assert _w(geo, "B") == {"In2.Cu": pytest.approx(0.21)}
    # every rule closed inline, on one line each
    flat = "\n".join(r.replace("\n", " ") for r in (_HV_INLINE, _Z_A, _Z_B))
    geo = zrules.layer_geometry("(version 1)\n" + flat + "\n")
    assert _w(geo, "A") == {"In1.Cu": pytest.approx(0.12)}
    assert _w(geo, "B") == {"In2.Cu": pytest.approx(0.21)}


def test_layer_geometry_needs_a_quoted_layer():
    geo = zrules.layer_geometry(_Z_A.replace('(layer "In1.Cu")', "(layer inner)"))
    assert geo == {}


def test_dru_barriers_after_a_rule_closed_inline():
    iso = ('(rule "aiee_iso_mains_outer" (constraint clearance (min 3.0mm)) '
           '(condition "A.NetName == \'L\' && B.NetName == \'/5V\'"))')
    iso2 = ('(rule "aiee_iso_mains_inner"\n  (layer inner)\n'
            '  (constraint clearance (min 1.5mm))\n'
            '  (condition "A.NetName == \'N\' && B.NetName == \'/3V3\'")\n)')
    got = routelib.dru_barriers("(version 1)\n" + iso + "\n" + iso2 + "\n")
    assert sorted((b["a"], b["b"], b["clearance_mm"]) for b in got) == [
        (["L"], ["/5V"], 3.0), (["N"], ["/3V3"], 1.5)]


# ------------------------------------------------------------ DSN layer rules

_DSN = '''(pcb x
  (resolution um 10)
  (structure
    (layer F.Cu (type signal) (property (index 0)))
    (layer In2.Cu (type signal) (property (index 2)))
    (layer B.Cu (type signal) (property (index 5)))
  )
  (network
    (class kicad_default /D0 GND "Net-(C1-Pad2)"
      (circuit
        (use_via "Via[0-5]_450:200_um")
      )
      (rule
        (width 200)
        (clearance 125)
      )
    )
    (class DP100 /CK_P
      (circuit
        (use_via "Via[0-5]_450:200_um")
      )
      (rule
        (width 94.8)
        (clearance 125)
      )
    )
  )
)
'''


def test_dsn_apply_layer_widths():
    text, done = routelib.dsn_apply_layer_widths(
        _DSN, {"/D0": {"In2.Cu": 0.1194, "In7.Cu": 0.1},
               "/CK_P": {"In2.Cu": 0.0889}})
    assert sorted(done) == ["/CK_P", "/D0"]
    # /D0 leaves the shared class for its own, keeping the class rules
    assert '(class kicad_default GND "Net-(C1-Pad2)"' in text
    d0 = text[text.index("(class aiee__D0 /D0"):]
    d0 = d0[:d0.index("(class DP100")]
    assert "(width 200)" in d0 and '(use_via "Via[0-5]_450:200_um")' in d0
    assert "(layer_rule In2.Cu\n        (rule (width 119.4))" in d0
    assert "In7.Cu" not in text                     # not a DSN layer: skipped
    # a net alone in its class keeps the class name
    ck = text[text.index("(class DP100 /CK_P"):]
    assert "(width 94.8)" in ck and "(rule (width 88.9))" in ck
    assert text.count("(class ") == 3
    # balanced s-expression
    assert text.count("(") == text.count(")")
    # nothing to do -> unchanged
    assert routelib.dsn_apply_layer_widths(_DSN, {}) == (_DSN, [])
    assert routelib.dsn_apply_layer_widths(_DSN, {"/X": {"In9.Cu": 0.1}}) == (_DSN, [])


_BAN_DRU = """(version 1)
(rule "aiee_diff_outer_only_CK_In4"
\t(layer "In4.Cu")
\t(constraint disallow track)
\t(condition "A.NetName == '/CK_P' || A.NetName == '/CK_N'")
)
(rule "aiee_diff_outer_only_X"
\t(layer inner)
\t(constraint disallow track)
\t(condition "A.NetName == '/X'")
)
(rule "not_a_net_list"
\t(layer "In2.Cu")
\t(constraint disallow track)
\t(condition "A.NetClass == 'HS'")
)
(rule "a_width"
\t(layer "In2.Cu")
\t(constraint track_width (min 0.1mm))
\t(condition "A.NetName == '/D0'")
)
"""
_SIX = ["F.Cu", "In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu", "B.Cu"]


def test_dru_track_bans():
    """#1108: rules_gen's disallow-track layer rules, per net."""
    bans = routelib.dru_track_bans(_BAN_DRU, _SIX)
    assert bans == {"/CK_P": {"In4.Cu"}, "/CK_N": {"In4.Cu"},
                    "/X": {"In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu"}}
    assert routelib.dru_track_bans("", _SIX) == {}


_LAYER_DRU = """(version 1)
# /SW: switch node of U3 - one run on F.Cu, no vias, no other layer (a
# comment's (rule "x" (constraint disallow track)) is no rule)
(rule "aiee_sw_novia__SW"
\t(constraint disallow via)
\t(condition "A.NetName == '/SW'")
)
(rule "aiee_sw_layer__SW"
\t(constraint disallow track)
\t(condition "A.NetName == '/SW' && A.Layer != 'F.Cu'")
)
(rule "usb_not_in"
\t(layer "In?.Cu")
\t(constraint disallow track micro_via)
\t(condition "(A.NetName == '/USB*' || A.NetName == '/OTG_D?') && A.NetName != '/USB_VBUS'")
)
(rule "courtyard"
\t(constraint disallow track)
\t(condition "A.NetName == '/K' && !A.intersectsCourtyard('U1')")
)
(rule "nowhere_on_this_board"
\t(layer "In9.Cu")
\t(constraint disallow track)
\t(condition "A.NetName == '/K'")
)
(rule "keepout_all"
\t(layer "In4.Cu")
\t(constraint disallow through_via track)
)
"""


def test_dru_layer_bans():
    """#1140: disallow track/via rules with A.NetName and A.Layer terms,
    wildcards, KiCad's case rules and via kinds; a condition the reader
    can't follow is named, not guessed."""
    bans = routelib.dru_layer_bans(_LAYER_DRU, _SIX)
    # sw_layer: every layer but F.Cu; sw_novia: every via kind
    assert bans.track_layers("/SW") == set(_SIX) - {"F.Cu"}
    assert bans.via_kinds("/SW") == {"through", "micro", "blind", "buried"}
    assert bans.via_banned("/SW")
    # wildcards on the name (any case) and the layer (case kept)
    inner = {"In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu"}
    for net in ("/USB0_DM", "/usb0_dp", "/OTG_D1"):
        assert bans.track_layers(net) == inner, net
        assert bans.via_kinds(net) == {"micro", "through"}, net
    assert bans.track_layers("/USB_VBUS") == {"In4.Cu"}   # != kept it out
    assert bans.track_layers("/OTG_D12") == {"In4.Cu"}    # ? is one char
    assert bans.via_kinds("/USB_VBUS") == {"through"}
    # a rule with no condition holds every net; In9 isn't on this board
    assert bans.track_layers("GND") == {"In4.Cu"}
    assert bans.track_layers("/K") == {"In4.Cu"}
    assert bans.via_kinds("/K") == {"through"} and bans.via_banned("/K")
    assert bans.unread == ["courtyard"]
    facts = bans.facts()
    assert facts["unread"] == ["courtyard"]
    assert {"nets": ["/SW"], "not": [], "classes": [], "not_classes": [],
            "kinds": ["blind", "buried", "micro", "through"]} in facts["via"]
    assert json.loads(json.dumps(facts)) == facts
    # a case-sensitive layer: 'f.cu' is no layer, so /SW is banned off all
    low = _LAYER_DRU.replace("A.Layer != 'F.Cu'", "A.Layer != 'f.cu'")
    assert routelib.dru_layer_bans(low, _SIX).track_layers("/SW") == set(_SIX)
    # the DSN's per-net reader takes the plain named nets: route_auto now
    # keeps a switch node on its layer too
    assert routelib.dru_track_bans(_LAYER_DRU, _SIX) == {
        "/SW": set(_SIX) - {"F.Cu"}}
    assert routelib.dru_layer_bans("", _SIX).track == []
    with pytest.raises(Exception, match="unbalanced"):
        routelib.dru_layer_bans('(rule "x" (constraint disallow track)', _SIX)



def test_dru_bans_read_a_long_or_chain():
    """#1140 review: rules_gen ORs every net of an impedance class into one
    condition. A chain of 300 nets, alone or && a layer term, is read; only
    && of ||s that multiplies past the cap stays unread."""
    nets = [f"/D{i}" for i in range(300)]
    chain = " || ".join(f"A.NetName == '{n}'" for n in nets)
    dru = ('(version 1)\n(rule "aiee_z90_outer_only"\n\t(layer "inner")\n'
           f'\t(constraint disallow track)\n\t(condition "{chain}")\n)\n'
           '(rule "chain_and_layer"\n\t(constraint disallow track)\n'
           f'\t(condition "({chain}) && A.Layer != \'F.Cu\'")\n)\n')
    bans = routelib.dru_layer_bans(dru, _SIX)
    assert bans.unread == []
    for n in (nets[0], nets[256], nets[-1]):
        assert bans.track_layers(n) == set(_SIX) - {"F.Cu"}, n
    assert bans.track_layers("/E") == set()
    assert routelib.dru_track_bans(dru, _SIX)[nets[-1]] == set(_SIX) - {"F.Cu"}
    # 2**10 alternatives from 10 small ORs: still named, not guessed
    blow = " && ".join(f"(A.NetName == '/a{i}' || A.NetName == '/b{i}')"
                       for i in range(10))
    bad = ('(rule "blow"\n\t(constraint disallow track)\n'
           f'\t(condition "{blow}")\n)\n')
    assert routelib.dru_layer_bans(bad, _SIX).unread == ["blow"]


_PRO = {"net_settings": {
    "classes": [{"name": "Default"}, {"name": "USB", "priority": 0},
                {"name": "PWR", "priority": 1}],
    "netclass_assignments": {"/A": "USB", "/B": ["PWR", "USB"],
                             "/C": "Gone"},
    "netclass_patterns": [{"netclass": "USB", "pattern": "/USB*"},
                          {"netclass": "PWR", "pattern": "/V.*"},
                          {"netclass": "Nope", "pattern": "*"}]}}
_NETS = ["/A", "/B", "/C", "/USB0_DM", "/VBUS", "/K", "/D"]
_CLASS_DRU = """(version 1)
(rule "usb_off_in1"
\t(layer "In1.Cu")
\t(constraint disallow track)
\t(condition "A.NetClass == 'usb'")
)
(rule "classed_off_in2"
\t(layer "In2.Cu")
\t(constraint disallow track)
\t(condition "A.NetClass != 'Default'")
)
(rule "both_off_in3"
\t(layer "In3.Cu")
\t(constraint disallow track)
\t(condition "A.NetClass == 'USB,PWR'")
)
(rule "pw_no_blind"
\t(constraint disallow blind_via)
\t(condition "A.NetClass == 'PW?'")
)
(rule "k_no_buried"
\t(constraint disallow buried_via)
\t(condition "A.NetName == '/K'")
)
(rule "by_own_name"
\t(layer "SIG4")
\t(constraint disallow track)
\t(condition "A.NetName == '/K'")
)
(rule "own_name_in_condition"
\t(constraint disallow track)
\t(condition "A.NetName == '/D' && A.Layer == 'SIG4'")
)
(rule "no_such_layer"
\t(layer "Bogus.Cu")
\t(constraint disallow track)
)
"""


def test_pro_net_classes():
    """#1140: KiCad 10's net classes from the .kicad_pro: the assignment
    (a name or a list), then every pattern that matches the whole name (a
    wildcard, or a regex when it is one); a class the pro doesn't define
    goes, a net with none is Default (left out); priority orders them."""
    got = routelib.pro_net_classes(_PRO, _NETS)
    assert got == {"/A": ("USB",), "/B": ("USB", "PWR"),
                   "/USB0_DM": ("USB",), "/VBUS": ("PWR",)}
    assert routelib.pro_net_classes(None, _NETS) == {}
    assert routelib.pro_net_classes({"net_settings": None}, _NETS) == {}


def test_dru_bans_read_classes_kinds_and_layer_names():
    """#1140: A.NetClass ==/!= as KiCad compares it (any of the net's
    classes or their joined name, any case, wildcards; Default when it has
    none), blind and buried vias apart, a layer by the board's own name,
    and a layer KiCad has no name for named as unread."""
    bans = routelib.dru_layer_bans(
        _CLASS_DRU, _SIX, net_classes=routelib.pro_net_classes(_PRO, _NETS),
        layer_names={"In4.Cu": "SIG4"})
    assert bans.track_layers("/A") == {"In1.Cu", "In2.Cu"}
    assert bans.track_layers("/B") == {"In1.Cu", "In2.Cu", "In3.Cu"}
    assert bans.track_layers("/USB0_DM") == {"In1.Cu", "In2.Cu"}
    assert bans.track_layers("/VBUS") == {"In2.Cu"}
    assert bans.track_layers("/C") == set()       # Default: no class rule
    assert bans.track_layers("/K") == {"In4.Cu"}
    assert bans.track_layers("/D") == {"In4.Cu"}
    assert bans.via_kinds("/VBUS") == {"blind"} == bans.via_kinds("/B")
    assert bans.via_kinds("/A") == set()
    assert bans.via_kinds("/K") == {"buried"}
    assert bans.unread == ["no_such_layer"]
    assert {"nets": [], "not": [], "classes": ["usb"], "not_classes": [],
            "layers": ["In1.Cu"]} in bans.facts()["track"]
    # without the board's own names SIG4 is no layer KiCad knows
    plain = routelib.dru_layer_bans(_CLASS_DRU, _SIX)
    assert plain.unread == ["by_own_name", "no_such_layer"]
    assert plain.track_layers("/D") == set()
    assert plain.track_layers("/A") == set()   # no classes: all Default
    # the DSN's per-net reader leaves class rules to DRC
    assert routelib.dru_track_bans(
        _CLASS_DRU, _SIX, layer_names={"In4.Cu": "SIG4"}) == {
        "/K": {"In4.Cu"}, "/D": {"In4.Cu"}}


@pytest.mark.parametrize("rule", [
    '(rule "ignored" (severity ignore) (constraint disallow track via))',
    '(rule "silk" (layer "F.SilkS") (constraint disallow track))',
    '(rule "own_silk" (layer "F.Silkscreen") (constraint disallow track))',
    '(rule "off_board" (layer "In9.Cu") (constraint disallow track)'
    ' (condition "A.Type == \'track\'"))'])
def test_dru_bans_that_keep_nothing_out(rule):
    """A rule at severity ignore, or on a layer that is no copper layer
    here (by either name), keeps no route out and is no unread rule,
    whatever its condition."""
    bans = routelib.dru_layer_bans(
        "(version 1)\n" + rule + "\n", _SIX,
        layer_names={"F.SilkS": "F.Silkscreen"})
    assert (bans.track, bans.via, bans.unread) == ([], [], [])


def test_dsn_apply_track_bans():
    """#1108: a banned layer leaves the class's use_layer; a class whose
    nets are banned differently is split, rules and vias kept."""
    bans = {"/CK_P": {"In2.Cu"}, "/D0": {"In2.Cu", "B.Cu"}}
    text, done = routelib.dsn_apply_track_bans(_DSN, bans)
    assert sorted((d["net"], tuple(d["use_layer"])) for d in done) == [
        ("/CK_P", ("F.Cu", "B.Cu")), ("/D0", ("F.Cu",))]
    ck = text[text.index("(class DP100 /CK_P"):]
    assert "(use_layer F.Cu B.Cu)" in ck and "(width 94.8)" in ck
    assert '(class kicad_default GND "Net-(C1-Pad2)"' in text
    d0 = text[text.index("(class aiee_ban__D0 /D0"):]
    d0 = d0[:d0.index("(class DP100")]
    assert "(use_layer F.Cu)" in d0 and "(width 200)" in d0
    assert '(use_via "Via[0-5]_450:200_um")' in d0
    assert text.count("(use_layer") == 2 and text.count("(class ") == 3
    assert text.count("(") == text.count(")")
    # banned from every layer, or from a layer the DSN lacks: left alone
    every = {"/CK_P": {"F.Cu", "In2.Cu", "B.Cu"}, "/D0": {"In9.Cu"}}
    assert routelib.dsn_apply_track_bans(_DSN, every) == (_DSN, [])
    assert routelib.dsn_apply_track_bans(_DSN, {}) == (_DSN, [])


# ------------------------------------------------------------ route_critical

def _board(tmp_path, keepout=True, name="z6") -> Path:
    """JLC 6L board: U1 <-> J1 carrying /CK_P,/CK_N (0.5 mm pitch) and /D0,
    40 mm apart; F.Cu+B.Cu track keepout across x 25..35 (keepout=True)."""
    def pad(num, y, net):
        return (f'    (pad "{num}" smd rect (at 0 {y}) (size 0.6 0.3)\n'
                f'      (layers "F.Cu" "F.Mask") (net "{net}") (uuid "u-{num}-{net}"))\n')

    def fp(ref, x):
        pads = pad("1", 0.0, "/CK_P") + pad("2", 0.5, "/CK_N") + pad("3", 2.0, "/D0")
        return (f'  (footprint "t:{ref}" (layer "F.Cu") (at {x} 14)\n'
                f'    (property "Reference" "{ref}" (at 0 -2 0) (layer "F.SilkS") '
                f'(uuid "r-{ref}"))\n{pads}  )\n')
    ko = '''  (zone (net 0) (net_name "") (layers "F.Cu" "B.Cu") (uuid "ko-1") (name "ko")
    (hatch edge 0.5) (connect_pads (clearance 0)) (min_thickness 0.25)
    (keepout (tracks not_allowed) (vias allowed) (pads allowed) (copperpour allowed) (footprints allowed))
    (fill (thermal_gap 0.5) (thermal_bridge_width 0.5))
    (polygon (pts (xy 25 0.5) (xy 35 0.5) (xy 35 29.5) (xy 25 29.5))))
''' if keepout else ""
    pcb = tmp_path / f"{name}.kicad_pcb"
    pcb.write_text(f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal)
    (8 "In3.Cu" signal) (10 "In4.Cu" signal) (2 "B.Cu" signal)
    (13 "F.Paste" user) (1 "F.Mask" user) (3 "B.Mask" user)
    (5 "F.SilkS" user "F.Silkscreen") (31 "F.CrtYd" user "F.Courtyard")
    (25 "Edge.Cuts" user))
  (setup
  )
  (net 0 "") (net 1 "/CK_P") (net 2 "/CK_N") (net 3 "/D0")
  (gr_rect (start 0 0) (end 60 30) (stroke (width 0.1)) (fill no) (layer "Edge.Cuts"))
{fp("U1", 8)}{fp("J1", 52)}{ko})
""", encoding="utf-8")
    board_init.inject_stackup(pcb, _stackup())
    pcb.with_suffix(".kicad_pro").write_text(
        json.dumps(board_init.build_pro(name, _cap())), encoding="utf-8")
    cons = tmp_path / "constraints.json"
    cons.write_text(json.dumps(CONS), encoding="utf-8")
    assert rules_gen.main(["--constraints", str(cons), "--layers", "6",
                           "--stackup", STACKUP,
                           "--out-dru", str(pcb.with_suffix(".kicad_dru")),
                           "--pro", str(pcb.with_suffix(".kicad_pro")),
                           "--out", str(tmp_path / "rg.json")]) == 0
    return pcb


def test_pair_layer_plan_one_pitch_every_layer_on_target(tmp_path):
    pcb = _board(tmp_path)
    bg = geom.BoardGeom.from_file(pcb)
    plan = rc.pair_layer_plan(bg, 100, None, zrules.board_layer_geometry(pcb),
                              "/CK_P", "/CK_N")
    # In2's own pitch (0.0889 + 0.1681) is the widest; the outer pair is
    # re-solved to 100 ohm at that pitch
    assert plan["pitch_mm"] == pytest.approx(0.257, abs=1e-3)
    lw = plan["layer_widths"]
    assert lw["In2.Cu"] == pytest.approx(0.0889)
    assert lw["F.Cu"] == lw["B.Cu"] == plan["track_width"]
    assert plan["track_width"] + plan["gap"] == pytest.approx(plan["pitch_mm"], abs=1e-4)
    assert plan["layers"] == ["F.Cu", "In2.Cu", "B.Cu"]
    assert plan["costs"] == ["1", rc.STRIPLINE_COST, "3"]
    for lay, w in lw.items():
        z, _ = check_diffpair.layer_zdiff(bg, lay, w, plan["pitch_mm"] - w)
        assert z == pytest.approx(100, rel=0.02), lay
    # a pair with no per-layer rules routes as before (outer only)
    assert rc.pair_layer_plan(bg, 100, None, {}, "/CK_P", "/CK_N") is None


def test_pair_via_size_clears_hole_to_hole():
    jlc6 = {"via_diameter": 0.45, "via_drill": 0.2, "clearance": 0.125,
            "hole_to_hole": 0.5}
    # KRT spaces the P/N vias via + clearance apart: 0.575 + 0.125 = 0.7
    # = drill + hole_to_hole
    assert rc.pair_via_size(jlc6) == pytest.approx(0.575)
    assert rc.pair_via_size({**jlc6, "hole_to_hole": 0.25}) == pytest.approx(0.45)
    assert rc.pair_via_size(dict(rc.KICAD_DEFAULTS)) == rc.KICAD_DEFAULTS["via_diameter"]


def test_grading_floors_reads_hole_to_hole(tmp_path):
    pro = tmp_path / "b.kicad_pro"
    pro.write_text(json.dumps(board_init.build_pro("b", _cap())), encoding="utf-8")
    assert rc.grading_floors(pro)["hole_to_hole"] == pytest.approx(
        float(_cap()["min_hole_to_hole_mm"]))


def test_run_krt_layer_widths_go_through_the_launcher(tmp_path, monkeypatch):
    seen = {}

    class CP:
        returncode = 0
        stdout = 'JSON_SUMMARY: {"successful": 1}\n'
        stderr = ""

    def fake_run(args, **kw):
        seen["args"] = args
        return CP()

    monkeypatch.setattr(rc.subprocess, "run", fake_run)
    out = tmp_path / "o.kicad_pcb"
    rc.run_krt(tmp_path, "route_diff.py", tmp_path / "b.kicad_pcb", out, [],
               rc.KICAD_DEFAULTS, tmp_path / "fab.txt", 0.05, 60,
               layer_widths={"F.Cu": 0.1, "In2.Cu": 0.0889})
    a = seen["args"]
    assert a[1].endswith("krt_launch.py") and a[2] == "--layer-widths"
    # the pair's gap sets its impedance, so a re-ask may not trade it away
    assert a[4:7] == ["--via-joint-ends", "--hold-pairs", "route_diff.py"]
    assert json.loads(Path(a[3]).read_text()) == {"F.Cu": 0.1, "In2.Cu": 0.0889}
    rc.run_krt(tmp_path, "route_diff.py", tmp_path / "b.kicad_pcb", out, [],
               rc.KICAD_DEFAULTS, tmp_path / "fab.txt", 0.05, 60)
    assert seen["args"][1].endswith("krt_launch.py")
    assert seen["args"][2:4] == ["--via-joint-ends", "route_diff.py"]
    # no flag: still the launcher, which always keeps net-tie copper (#1008)
    rc.run_krt(tmp_path, "route.py", tmp_path / "b.kicad_pcb", out, [],
               rc.KICAD_DEFAULTS, tmp_path / "fab.txt", 0.05, 60)
    assert seen["args"][1].endswith("krt_launch.py")
    assert seen["args"][2] == "route.py"


def test_run_krt_keeps_vias_off_pads_where_krt_can(tmp_path, monkeypatch):
    """KRT 0.24 puts vias in same-net SMD pads unless told not to (a 0.5 mm
    pitch pair went straight down through both pads); 0.19 has no flag and
    must not get it (argparse would stop the run)."""
    seen = {}

    class CP:
        returncode = 0
        stdout = 'JSON_SUMMARY: {"successful": 1}\n'
        stderr = ""

    monkeypatch.setattr(rc.subprocess, "run",
                        lambda args, **kw: seen.update(args=args) or CP())
    new, old = tmp_path / "new", tmp_path / "old"
    new.mkdir(), old.mkdir()
    for d, src in ((new, 'p.add_argument("--same-net-pad-clearance")\n'),
                   (old, 'p.add_argument("--clearance")\n')):
        for script in ("route.py", "route_diff.py"):
            (d / script).write_text(src, encoding="utf-8")
    out = tmp_path / "o.kicad_pcb"

    def run(krt, script, extra=(), **kw):
        rc.run_krt(krt, script, tmp_path / "b.kicad_pcb", out, list(extra),
                   rc.KICAD_DEFAULTS, tmp_path / "fab.txt", 0.05, 60, **kw)
        a = seen["args"]
        return [a[i + 1] for i, x in enumerate(a)
                if x == "--same-net-pad-clearance"]

    clr = str(rc.KICAD_DEFAULTS["clearance"])
    assert run(new, "route_diff.py") == [clr]
    assert run(new, "route.py") == [clr]
    assert run(old, "route_diff.py") == []
    assert run(new, "route.py", via_in_pad=True) == []
    assert run(new, "route.py", ["--same-net-pad-clearance", "0.3"]) == ["0.3"]


def test_launcher_fills_layer_widths(tmp_path):
    """krt_launch.py --layer-widths against a stand-in KRT: the config the script
    builds carries the widths; one built with its own widths keeps them."""
    import subprocess
    (tmp_path / "routing_config.py").write_text(
        "from dataclasses import dataclass, field\n"
        "@dataclass\nclass GridRouteConfig:\n"
        "    track_width: float = 0.2\n"
        "    layer_widths: dict = field(default_factory=dict)\n", encoding="utf-8")
    (tmp_path / "route_x.py").write_text(
        "import sys, json\nfrom routing_config import GridRouteConfig\n"
        "a = GridRouteConfig(track_width=0.1)\n"
        "b = GridRouteConfig(layer_widths={'B.Cu': 0.3})\n"
        "print(json.dumps([a.layer_widths, b.layer_widths, sys.argv[1:]]))\n",
        encoding="utf-8")
    w = tmp_path / "w.json"
    w.write_text('{"In2.Cu": 0.0889}', encoding="utf-8")
    cp = subprocess.run([sys.executable, str(SCRIPTS / "lib" / "krt_launch.py"),
                         "--layer-widths", str(w), "route_x.py", "--nets", "/A"], cwd=tmp_path,
                        capture_output=True, text=True, check=True)
    assert json.loads(cp.stdout) == [{"In2.Cu": 0.0889}, {"B.Cu": 0.3}, ["--nets", "/A"]]


def test_launcher_widths_win_in_krt_024s_per_net_map(tmp_path):
    """KRT 0.24 keeps an explicit --track-width per net and layer
    (net_layer_widths, the flag clamped into each net's rule window), which
    outranks layer_widths: /D0 drew 0.1313 on In2. Under the launcher W's
    width is what is clamped on W's layers, on every pass KRT makes (its
    reconcile lap builds the map again), and a power net whose rule sets a
    0.3 floor keeps it."""
    import subprocess
    (tmp_path / "routing_config.py").write_text(
        "from dataclasses import dataclass, field\n"
        "@dataclass\nclass GridRouteConfig:\n"
        "    track_width: float = 0.2\n"
        "    layer_widths: dict = field(default_factory=dict)\n",
        encoding="utf-8")
    (tmp_path / "design_rules.py").write_text(
        "class DesignRules:\n"
        "    MIN = {9: 0.3}\n"
        "    def clamp_track_width(self, net_id, layer, width):\n"
        "        return max(width, self.MIN.get(net_id, 0.0))\n",
        encoding="utf-8")
    (tmp_path / "route_x.py").write_text(
        "import json\nfrom design_rules import DesignRules\n"
        "def lap():\n"
        "    dr = DesignRules()\n"
        "    return {n: {l: dr.clamp_track_width(n, l, 0.1313)\n"
        "                for l in ('F.Cu', 'In2.Cu', 'B.Cu')} for n in (7, 9)}\n"
        "print(json.dumps([lap(), lap()]))\n",
        encoding="utf-8")
    w = tmp_path / "w.json"
    w.write_text('{"F.Cu": 0.1313, "In2.Cu": 0.1194}', encoding="utf-8")
    cp = subprocess.run([sys.executable, str(SCRIPTS / "lib" / "krt_launch.py"),
                         "--layer-widths", str(w), "route_x.py"], cwd=tmp_path,
                        capture_output=True, text=True, check=True)
    want = {"7": {"F.Cu": 0.1313, "In2.Cu": 0.1194, "B.Cu": 0.1313},
            "9": {"F.Cu": 0.3, "In2.Cu": 0.3, "B.Cu": 0.3}}
    assert json.loads(cp.stdout) == [want, want]


def test_launcher_widths_hand_on_krt_clamp_keywords(tmp_path):
    """Later KRTs call clamp_track_width with diff_pair=True for a pair's
    nets. A hook that refused the keyword lost W's whole map, and KRT only
    warned: the keyword reaches KRT's own clamp and W's width still wins."""
    import subprocess
    (tmp_path / "routing_config.py").write_text(
        "from dataclasses import dataclass, field\n"
        "@dataclass\nclass GridRouteConfig:\n"
        "    track_width: float = 0.2\n"
        "    layer_widths: dict = field(default_factory=dict)\n",
        encoding="utf-8")
    (tmp_path / "design_rules.py").write_text(
        "class DesignRules:\n"
        "    def clamp_track_width(self, net_id, layer, width, diff_pair=False):\n"
        "        return [width, diff_pair]\n",
        encoding="utf-8")
    (tmp_path / "route_x.py").write_text(
        "import json\nfrom design_rules import DesignRules\n"
        "dr = DesignRules()\n"
        "print(json.dumps([dr.clamp_track_width(7, 'In2.Cu', 0.1313, diff_pair=True),\n"
        "                  dr.clamp_track_width(7, 'In2.Cu', 0.1313)]))\n",
        encoding="utf-8")
    w = tmp_path / "w.json"
    w.write_text('{"In2.Cu": 0.1194}', encoding="utf-8")
    cp = subprocess.run([sys.executable, str(SCRIPTS / "lib" / "krt_launch.py"),
                         "--layer-widths", str(w), "route_x.py"], cwd=tmp_path,
                        capture_output=True, text=True, check=True)
    assert json.loads(cp.stdout) == [[0.1194, True], [0.1194, False]]


def test_launcher_hold_pairs_refuses_a_reask_that_leaves_the_gap(tmp_path):
    """KRT's seam re-ask swaps a coupled pair for two single routes when that
    is shorter, and only asks that they run side by side at any distance.
    --hold-pairs refuses one that leaves the pair's gap, keeps KRT's own
    refusals, and lets a re-ask at the gap through."""
    import subprocess
    (tmp_path / "net_queries.py").write_text(
        "def diff_pair_coupling(pcb, p, n, gap_min=None, gap_max=None, *,\n"
        "                       p_tracks, n_tracks, obstruction=True):\n"
        "    return {'coupled_mm': sum(\n"
        "        a.end_x - a.start_x for a, b in zip(p_tracks, n_tracks)\n"
        "        if abs(a.start_y - b.start_y) - 0.1 <= gap_max)}\n",
        encoding="utf-8")
    (tmp_path / "diff_pair_routing.py").write_text(
        "def seam_splits_pair(base, cand, p, n, config):\n"
        "    return (1.0, 0.0) if not cand else None\n", encoding="utf-8")
    (tmp_path / "route_x.py").write_text(
        "import json\nfrom types import SimpleNamespace as N\n"
        "import diff_pair_routing as d\n"
        "def pair(gap):\n"
        "    return [N(net_id=i, start_x=0.0, end_x=10.0, start_y=y, end_y=y)\n"
        "            for i, y in ((1, 0.0), (2, 0.1 + gap))]\n"
        "c = N(diff_pair_gap=0.15)\n"
        "print(json.dumps([d.seam_splits_pair(pair(0.15), k, 1, 2, c)\n"
        "                  for k in (pair(0.41), pair(0.15), [])]))\n",
        encoding="utf-8")

    def run(*flags):
        cp = subprocess.run(
            [sys.executable, str(SCRIPTS / "lib" / "krt_launch.py"), *flags,
             "route_x.py"], cwd=tmp_path, capture_output=True, text=True,
            check=True)
        return json.loads(cp.stdout)
    assert run() == [None, None, [1.0, 0.0]]
    assert run("--hold-pairs") == [[1.0, 0.0], None, [1.0, 0.0]]


def _edge_joint(monkeypatch, least=0.1, floor=0.0, length=0.05, off=0.5):
    """The width a 0.5 mm joint `off` mm from the board edge comes back at."""
    from types import SimpleNamespace as N
    monkeypatch.syspath_prepend(str(SCRIPTS / "lib"))
    import krt_launch
    seg = N(net_id=1, layer="F.Cu", width=0.5, start_x=0.0, start_y=off,
            end_x=length, end_y=off)
    results, joints = krt_launch.edge_safe_joints(
        lambda config, routes, small=None, joints=None:
            {1: {"new_segments": [seg]}},
        lambda pcb, config, small=None: lambda nid: None,
        lambda pcb: [[(0, 0), (9, 0), (9, 9)]],
        lambda x1, y1, x2, y2, rings: min(y1, y2), lambda pcb: least)
    config = N(board_edge_clearance=0.3, clearance=0.1, grid_step=0.05,
               neck_floor=lambda net, layer, w, s: max(w, floor))
    results(config, {}, None, joints(None, config))
    return seg.width


def test_launcher_narrows_a_planned_joint_at_the_board_edge(monkeypatch):
    """KRT 0.25 plans routes together and drew their joints at full width
    beside the board edge (oasis: 0.252 mm where 0.3 is asked)."""
    assert _edge_joint(monkeypatch) == pytest.approx(0.398)
    assert _edge_joint(monkeypatch, off=0.6) == 0.5         # fits already
    assert _edge_joint(monkeypatch, length=1.0) == 0.5      # not a joint
    # no width that is allowed fits: drawn as asked, for DRC to report
    assert _edge_joint(monkeypatch, least=0.45) == 0.5
    assert _edge_joint(monkeypatch, floor=0.45) == 0.5


def test_launcher_stops_on_krt_with_inline_clamp(tmp_path):
    """KRT 0.24.1/0.24.2 build net_layer_widths with the clamp inline in
    route.py and no DesignRules.clamp_track_width: the launcher stops rather
    than let --track-width beat W's widths unseen. A design_rules with no
    clamp and no such map (nothing to beat W) runs as before."""
    import subprocess
    (tmp_path / "routing_config.py").write_text(
        "from dataclasses import dataclass, field\n"
        "@dataclass\nclass GridRouteConfig:\n"
        "    track_width: float = 0.2\n"
        "    layer_widths: dict = field(default_factory=dict)\n",
        encoding="utf-8")
    (tmp_path / "design_rules.py").write_text(
        "class DesignRules:\n    pass\n", encoding="utf-8")
    (tmp_path / "route_x.py").write_text("print('ran')\n", encoding="utf-8")
    w = tmp_path / "w.json"
    w.write_text('{"In2.Cu": 0.1194}', encoding="utf-8")
    cmd = [sys.executable, str(SCRIPTS / "lib" / "krt_launch.py"),
           "--layer-widths", str(w), "route_x.py"]
    cp = subprocess.run(cmd, cwd=tmp_path, capture_output=True, text=True)
    assert cp.returncode == 0 and cp.stdout.strip() == "ran", cp.stderr
    (tmp_path / "route.py").write_text(
        "_per_net_explicit = {}\nnet_layer_widths = {}\n", encoding="utf-8")
    cp = subprocess.run(cmd, cwd=tmp_path, capture_output=True, text=True)
    assert cp.returncode != 0 and "ran" not in cp.stdout
    assert "clamp_track_width" in cp.stderr and "0.24.3" in cp.stderr

# ------------------------------------------------------------ live

def _drc(pcb: Path) -> dict:
    import kc
    return kc.run_drc(env.find_kicad_cli(), pcb, all_track_errors=True)


def _in2_widths(pcb: Path) -> dict:
    bg = geom.BoardGeom.from_file(pcb)
    return {net: sorted({round(t.width, 4) for t in bg.tracks_of(net)
                         if t.layer == "In2.Cu"})
            for net in ("/CK_P", "/CK_N", "/D0")}


def test_live_route_critical_pair_l1_l3_drc_clean(tmp_path):
    """KRT routes the 100 ohm pair and the 50 ohm net F.Cu -> In2 -> F.Cu at
    the DRU's per-layer widths: DRC 0 with no set_width fix, and Zdiff on
    each layer within 10 % of 100 ohm."""
    if env.find_kicad_cli() is None or env.find_krt() is None:
        pytest.skip("needs kicad-cli and KiCadRoutingTools")
    pcb = _board(tmp_path)
    out = tmp_path / "rc.json"
    code = rc.main(["--pcb", str(pcb), "--constraints", str(tmp_path / "constraints.json"),
                    "--out-report", str(out), "--timeout-s", "300"])
    rep = json.loads(out.read_text())
    assert code == 0, rep["violations"]
    routed = {tuple(r["nets"]): r for r in rep["facts"]["routed"]}
    pair = routed[("/CK_P", "/CK_N")]
    assert {"F.Cu", "In2.Cu"} <= set(pair["layers_used"])
    assert "In2.Cu" in routed[("/D0",)]["layers_used"]
    drc = _drc(pcb)
    assert drc["violations"] == [], drc["violations"]
    w = _in2_widths(pcb)
    assert w["/CK_P"] == w["/CK_N"] == [0.0889]
    assert w["/D0"] == [0.1194]
    bg = geom.BoardGeom.from_file(pcb)
    # no via in a pad: a filled via the fab must be asked for (KRT 0.24
    # put the pair's vias in its 0.6 x 0.3 pads until run_krt told it not to)
    for net in ("/CK_P", "/CK_N", "/D0"):
        for v in bg.vias_of(net=net):
            assert not any(q.poly.intersects(v.poly)
                           for q in bg.pads_of(net=net)), (net, v)
    _, facts = check_diffpair.check_pair(bg, {"p": "/CK_P", "n": "/CK_N",
                                              "impedance_ohm": 100})
    # the coupled layers: In2 always. F.Cu on KRT 0.19, which converges the
    # pair on F.Cu before its vias; KRT 0.24 fans each pin straight to its
    # own via (P up, N down, 0.4 mm uncoupled each), so F.Cu carries no
    # coupled run to grade (vias off the pads: run_krt's
    # --same-net-pad-clearance)
    layers = facts["impedance"]["layers"]
    assert "In2.Cu" in layers
    if not (env.find_krt() / "design_rules.py").exists():   # KRT 0.19
        assert "F.Cu" in layers, layers
    for lay, row in layers.items():
        assert row["zdiff_ohm"] == pytest.approx(100, rel=0.10), (lay, row)


_SEEN: list[str] = []


def _no_display(capsys) -> bool:
    text = capsys.readouterr().out
    _SEEN.append(text)
    # route_swig's KiCad needs wx on an Xvfb; under xvfb-run -a with other
    # users' displays about one run in five fails to start it, either loud
    # (wxEntryStart) or as a swallowed import_ses failure
    return any(k in text for k in ("wxEntryStart", "X Display",
                                   "importable session"))


def test_live_freerouting_draws_dsn_layer_widths(tmp_path, capsys):
    """route_auto alone (Freerouting): the DSN's class layer_rules make the
    In2 runs come out at the DRU widths, DRC 0."""
    if env.find_kicad_cli() is None or env.find_freerouting_jar() is None \
            or env.find_java() is None:
        pytest.skip("needs kicad-cli, java and Freerouting")
    import route_auto
    pcb = _board(tmp_path)
    out = tmp_path / "ra.json"
    for attempt in (1, 2, 3):
        code = route_auto.main(["--pcb", str(pcb), "--out-report", str(out),
                                "--timeout-s", "300", "--no-krt-finish",
                                "--no-maze-finish", "--no-planes"])
        rep = json.loads(out.read_text()) if out.is_file() else {}
        if code == 0 or not _no_display(capsys):
            break
    else:
        # KiCad's SWIG worker could not start wx on this machine's Xvfb
        # three times: an environment fault, not a routing result
        pytest.skip("route_swig: wxEntryStart failed (no usable X display)")
    assert code == 0, (rep, _SEEN, capsys.readouterr().out)
    assert sorted(rep["facts"]["dsn_layer_widths"]) == ["/CK_N", "/CK_P", "/D0"]
    # the DRU's unsized-inner guards reach the DSN: the pair and the 50 ohm
    # net may use only the outer layers and the In2 stripline
    bans = {b["net"]: b["use_layer"] for b in rep["facts"]["dsn_track_bans"]}
    assert sorted(bans) == ["/CK_N", "/CK_P", "/D0"]
    assert all(v == ["F.Cu", "In2.Cu", "B.Cu"] for v in bans.values()), bans
    drc = _drc(pcb)
    assert drc["violations"] == [], drc["violations"]
    w = _in2_widths(pcb)
    assert w["/D0"] == [0.1194]
    for net in ("/CK_P", "/CK_N"):        # DSN resolution is 0.1 um
        assert w[net] and all(0.0889 <= x <= 0.0978 for x in w[net]), w

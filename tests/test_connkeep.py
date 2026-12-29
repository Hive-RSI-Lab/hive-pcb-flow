"""connkeep: the copper keep-outs a pluggable connector's standard hatches on
the host board, found from the connector's pegs and pad 1 and used by
keepout_gen, rules_gen, check_keepout and both routers (#2154)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Polygon, box

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import check_keepout  # noqa: E402
import connkeep  # noqa: E402
import env  # noqa: E402
import geom  # noqa: E402
import kc  # noqa: E402
import keepout_gen  # noqa: E402
import mazeroute  # noqa: E402
import route_auto  # noqa: E402
import routelib  # noqa: E402
import rules_gen  # noqa: E402

W, H = 80, 80
AT = (40, 30)
UNDER = box(-8.125, 8.6, 8.125, 35.4)        # INF-8074i, under the cage


def _pad(n, x, y, net, kind="smd rect", size=(0.5, 1.2), layers='"F.Cu"',
         rot=0):
    return (f'(pad "{n}" {kind} (at {x} {y} {rot}) (size {size[0]} {size[1]})'
            f' (layers {layers}) (net "{net}"))')


def _sfp(ref="J1", lib="x:SFP_CAGE_1x1", value="SFP", at=AT, rot=0,
         back=False, pegs=9.6, extra=""):
    """An SFP connector as a footprint: ten contacts, two pegs, and a cage leg
    on CHASSIS inside the area under the cage."""
    s = -1 if back else 1                    # KiCad saves a back part mirrored
    la = '"B.Cu"' if back else '"F.Cu"'
    body = "".join(_pad(i + 1, round(-3.4 + 0.8 * i, 2), s * 4.1,
                        "GND" if i in (0, 9) else f"SIG{i}", layers=la, rot=rot)
                   for i in range(10))
    body += _pad("SH", -7, s * 20, "CHASSIS", size=(1, 1), layers=la, rot=rot)
    for sx in (-1, 1) if pegs else ():
        body += (f'(pad "" np_thru_hole circle (at {sx * pegs / 2} 0)'
                 ' (size 1.55 1.55) (drill 1.55) (layers "*.Cu" "*.Mask"))')
    side = "B" if back else "F"
    return (f'(footprint "{lib}" (layer "{side}.Cu") (at {at[0]} {at[1]} {rot})'
            f' (property "Reference" "{ref}" (at 0 0 0) (layer "{side}.SilkS"))'
            f' (property "Value" "{value}" (at 0 0 0) (layer "{side}.Fab"))'
            f' {body}{extra})')


def _board(tmp_path, *items, name="b"):
    p = tmp_path / f"{name}.kicad_pcb"
    p.write_text(
        '(kicad_pcb (version 20260206) (generator "t") (general (thickness'
        ' 1.6)) (paper "A3") (layers (0 "F.Cu" signal) (2 "B.Cu" signal)'
        ' (5 "F.SilkS" user) (7 "B.SilkS" user) (1 "F.Mask" user)'
        ' (3 "B.Mask" user) (25 "Edge.Cuts" user) (35 "F.Fab" user)'
        ' (33 "B.Fab" user)) (setup)'
        f' (gr_rect (start 0 0) (end {W} {H}) (stroke (width 0.1) (type'
        ' solid)) (fill no) (layer "Edge.Cuts")) ' + " ".join(items) + ")\n",
        encoding="utf-8")
    return p


def _seg(net, a, b, layer="F.Cu"):
    return (f'(segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width 0.2)'
            f' (layer "{layer}") (net "{net}"))')


def _pour(net, x0, y0, x1, y1):
    return (f'(zone (net "{net}") (net_name "{net}") (layer "F.Cu")'
            ' (hatch edge 0.5) (connect_pads (clearance 0.2))'
            ' (min_thickness 0.25) (fill yes (thermal_gap 0.5)'
            ' (thermal_bridge_width 0.5)) (polygon (pts'
            f' (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1}))))')


def _plan(pcb):
    return connkeep.plan(geom.BoardGeom.from_file(pcb))


def _kicad():
    cli = env.find_kicad_cli()
    if cli is None or env.find_kicad_python(cli) is None:
        pytest.skip("KiCad not installed")
    return cli


# --------------------------------------------------------- finding the areas

@pytest.mark.smoke
@pytest.mark.parametrize("rot", [0, 90, 180, 217])
@pytest.mark.parametrize("back", [False, True])
def test_the_areas_follow_the_connector(tmp_path, rot, back):
    plan = _plan(_board(tmp_path, _sfp(rot=rot, back=back)))
    assert plan["connectors"][0]["family"] == "sfp" and not plan["unread"]
    assert plan["own_nets"] == {"CHASSIS"}
    (under,) = [a for a in plan["areas"] if a["area"] == "under"]
    assert under["name"] == "aiee_keepout__conngnd_J1_under"
    assert under["layers"] == ["B.Cu" if back else "F.Cu"]
    shape = box(-8.125, -35.4, 8.125, -8.6) if back else UNDER
    want = translate(rotate(shape, -rot, origin=(0, 0)), *AT)
    assert want.symmetric_difference(Polygon(under["poly"])).area < 0.05


def test_kicads_own_sfp_footprint_fits_the_row(tmp_path):
    """KiCad's SFP footprint is drawn from another origin, mouth to -x."""
    cli = env.find_kicad_cli()
    fp = next((p for d in (cli.parents if cli else ())
               for p in [d / "share/kicad/footprints/Connector.pretty"
                         / "Connector_SFP_and_Cage.kicad_mod"] if p.is_file()),
              None)
    if fp is None:
        pytest.skip("KiCad's footprint library not installed")
    text = fp.read_text(encoding="utf-8").replace("REF**", "J1").replace(
        '(layer "F.Cu")', '(layer "F.Cu") (at 60 40)', 1)
    plan = _plan(_board(tmp_path, text))
    assert [c["family"] for c in plan["connectors"]] == ["sfp"]
    (under,) = [a for a in plan["areas"] if a["area"] == "under"]
    x0, y0, x1, y1 = Polygon(under["poly"]).bounds
    assert (y0 + y1) / 2 == pytest.approx(40, abs=0.05)
    assert x1 < 60 - 6.2 - 8                   # the cage lies to the mouth side


@pytest.mark.parametrize("name, family", [
    ("SFP28_CAGE_1x1", "sfp"), ("CONN_SFP+", "sfp"),
    ("QSFP28_CAGE_1x1_PF", "qsfp28"), ("QSFP+", "qsfp28"),
    ("QSFP-DD_CAGE_1x1_PF", "qsfp_dd"), ("QSFPDD800", "qsfp_dd"),
    ("OSFP_CAGE_RHS_1x1_PF", "osfp"),
    ("XFP_CAGE", None), ("CFP2_HOST", None), ("SFP-DD_CAGE", None),
    ("QSFP112", None), ("OSFP-XD", None), ("DSFP_CAGE", None)])
def test_a_name_picks_one_row_or_is_unread(name, family):
    rows, known = connkeep._named("J1", {"lib": "x:" + name},
                                  connkeep.load_table())
    assert known and [r["family"] for r in rows] == ([family] if family else [])


@pytest.mark.parametrize("name", ["PinHeader_1x04", "USB_C_Receptacle",
                                  "RJ45_Amphenol"])
def test_other_connectors_are_left_alone(name):
    rows, known = connkeep._named("J1", {"lib": "x:" + name},
                                  connkeep.load_table())
    assert not known and not rows


def test_a_connector_nobody_has_read(tmp_path):
    (u,) = _plan(_board(tmp_path, _sfp(lib="x:XFP_CAGE", value="XFP")))["unread"]
    assert u["ref"] == "J1" and "no trace_keepouts row" in u["why"]
    # the name fits a row, the pegs don't: the areas would land wrong
    plan = _plan(_board(tmp_path, _sfp(pegs=11)))
    assert not plan["areas"] and "pegs and pad 1" in plan["unread"][0]["why"]


def test_a_cage_over_its_connector_is_covered_by_it(tmp_path):
    cage = (f'(footprint "x:SFP_CAGE_1x1" (layer "F.Cu") (at {AT[0]} {AT[1]})'
            ' (property "Reference" "J2" (at 0 0 0) (layer "F.SilkS"))'
            + "".join(_pad(i, x, y, "CHASSIS", "thru_hole circle", (1.6, 1.6),
                           '"*.Cu"').replace(" (layers", " (drill 1) (layers")
                      for i, (x, y) in enumerate(
                          [(-7, -5), (7, -5), (-7, 30), (7, 30)])) + ")")
    plan = _plan(_board(tmp_path, _sfp(lib="x:SFP_CONN"), cage))
    assert {"ref": "J2", "covered_by": ["J1"]} in plan["connectors"]
    assert not plan["unread"]
    # the cage alone, far from any connector it could sit on
    far = _plan(_board(tmp_path, cage))
    assert [u["ref"] for u in far["unread"]] == ["J2"]


# --------------------------------------------------- drawn, ruled and judged

def _check(pcb):
    return check_keepout.run(["--pcb", str(pcb)])[0]


def _gen(pcb, constraints=None):
    if constraints is not None:
        (pcb.parent / "constraints.json").write_text(json.dumps(constraints))
    return keepout_gen.run(["--pcb", str(pcb)])[0]["facts"]


def _names(pcb):
    return sorted(ra["name"] for ra in geom.BoardGeom.from_file(pcb).rule_areas)


def test_check_names_the_connector_once(tmp_path):
    pcb = _board(tmp_path, _sfp(), _seg("SIG1", (35, 45), (45, 45)),
                 _seg("GND", (35, 50), (45, 50)),
                 _seg("CHASSIS", (35, 52), (45, 52)))
    (v,) = _check(pcb)["violations"]
    assert (v["kind"], v["refs"]) == ("keepout_uncovered", ["J1"])
    assert len(v["not_drawn"]) == 6 and v["rule_missing"]
    assert v["copper_inside"] == {"under": {"tracks": 1}}    # SIG1's only
    (v,) = _check(_board(tmp_path, _sfp(lib="x:XFP", value="XFP")))["violations"]
    assert (v["kind"], v["refs"]) == ("keepout_unread", ["J1"])


def test_drawn_and_ruled_passes_and_can_be_turned_off(tmp_path):
    _kicad()
    pcb = _board(tmp_path, _sfp())
    for _ in range(2):                       # replaced, not added
        facts = _gen(pcb, {})
        assert _names(pcb) == sorted(facts["connector_areas"])
        assert len(facts["connector_areas"]) == 6
    (v,) = _check(pcb)["violations"]
    assert not v["not_drawn"] and v["rule_missing"]
    pcb.with_suffix(".kicad_dru").write_text(_dru(pcb))
    rep = _check(pcb)
    assert rep["status"] == "pass" and not rep["violations"]
    off = {"placement": {"connector_keepouts": False}}
    _gen(pcb, off)
    assert _names(pcb) == []
    assert not _check(pcb)["violations"]
    assert rules_gen.connector_rules(off, geom.BoardGeom.from_file(pcb)) == []


def _dru(pcb):
    out = pcb.parent / "rules.kicad_dru"
    assert rules_gen.main(["--layers", "2", "--pcb", str(pcb), "--out-dru",
                           str(out), "--out", str(pcb.parent / "r.json")]) == 0
    return out.read_text(encoding="utf-8")


def test_kicad_flags_a_signal_and_lets_ground_in(tmp_path):
    cli = _kicad()
    pcb = _board(tmp_path, _sfp(), _seg("SIG1", (35, 45), (45, 45)),
                 _seg("SIG2", (35, 47), (45, 47), "B.Cu"),
                 _seg("GND", (35, 50), (45, 50)),
                 _seg("CHASSIS", (35, 52), (45, 52)))
    _gen(pcb, {})
    pcb.with_suffix(".kicad_dru").write_text(_dru(pcb))
    rep = kc.run_drc(cli, pcb)
    hits = [json.dumps(v) for v in rep["violations"]
            if connkeep.RULE in json.dumps(v)]
    assert len(hits) == 1 and "SIG1" in hits[0]


def test_kicad_flags_a_signal_pour_and_no_rule_area(tmp_path):
    """KiCad 10.0.9 applies `disallow zone` to pours, which 10.0.6 let by,
    and to rule areas: the drawn areas overlap and flagged one another."""
    cli = _kicad()
    pcb = _board(tmp_path, _sfp(), _pour("SIG2", 36, 40, 42, 43))
    _gen(pcb, {})
    pcb.with_suffix(".kicad_dru").write_text(_dru(pcb))
    hits = [i["msg"] for v in kc.run_drc(cli, pcb)["violations"]
            if connkeep.RULE in v["msg"] for i in v["items"]]
    assert len(hits) == 1 and hits[0].startswith("Zone [SIG2]")


# ----------------------------------------------------------------- routers

def _drawn(tmp_path):
    """Two pads of A, G either side of the area under the cage."""
    ends = "".join(
        f'(footprint "x:TP" (layer "F.Cu") (at {x} {y}) (property "Reference"'
        f' "{r}" (at 0 0 0) (layer "F.SilkS")) {_pad(1, 0, 0, net)})'
        for r, x, y, net in (("A1", 30, 63, "A"), ("A2", 50, 63, "A"),
                             ("G1", 30, 55, "GND"), ("G2", 50, 55, "GND")))
    plan = _plan(_board(tmp_path, _sfp(), ends))
    areas = "".join(
        f'(zone (net 0) (net_name "") (layers "{a["layers"][0]}")'
        f' (name "{a["name"]}") (hatch edge 0.5) (connect_pads (clearance 0))'
        ' (min_thickness 0.25) (keepout (tracks allowed) (vias allowed)'
        ' (pads allowed) (copperpour allowed) (footprints allowed)) (fill)'
        ' (polygon (pts ' + " ".join(f"(xy {x} {y})" for x, y in a["poly"])
        + ")))" for a in connkeep.rule_areas(plan))
    return geom.BoardGeom.from_file(_board(tmp_path, _sfp(), ends, areas))


@pytest.mark.parametrize("net, ends, enters", [
    ("A", ("A1.1", "A2.1"), False), ("GND", ("G1.1", "G2.1"), True)])
def test_the_maze_router_goes_round_the_cage(tmp_path, net, ends, enters):
    bg = _drawn(tmp_path)
    ops = mazeroute.Router(bg, layers=["F.Cu"]).route(net, *ends)
    tracks = [o for o in ops if o.get("start") and o.get("net") == net]
    assert tracks
    under = translate(UNDER, *AT)
    assert any(LineString([o["start"], o["end"]]).buffer(o["width"] / 2)
               .intersects(under) for o in tracks) is enters


def test_the_dsn_carries_the_areas_less_the_legs(tmp_path):
    dsn = tmp_path / "b.dsn"
    text = ('(pcb "b"\n  (resolution um 10)\n  (unit um)\n  (structure\n'
            '    (layer F.Cu\n      (type signal)\n    )\n'
            '    (rule\n      (width 200)\n    )\n  )\n)\n')
    dsn.write_text(text, encoding="utf-8")
    facts = route_auto._dsn_connector_areas(dsn, _drawn(tmp_path))
    assert len(facts["areas"]) == 6 and facts["keepouts"] >= 6
    leg = box(-7.4, 19.6, -6.6, 20.4)
    got = [[float(v) / 1000
            for v in ln.split("F.Cu 0", 1)[1].split(")")[0].split()]
           for ln in dsn.read_text().splitlines() if "aiee_connector" in ln]
    assert got and all(
        not Polygon(list(zip(v[0::2], [-y for y in v[1::2]]))).intersects(
            translate(leg, *AT)) for v in got)
    # a board with no such area: nothing added
    dsn.write_text(text, encoding="utf-8")
    plain = geom.BoardGeom.from_file(_board(tmp_path, _sfp(), name="p"))
    assert route_auto._dsn_connector_areas(dsn, plain) == {}
    assert dsn.read_text() == text


def test_the_rule_is_no_ban_on_the_whole_layer(tmp_path):
    dru = _dru(_board(tmp_path, _sfp()))
    assert connkeep.RULE in dru
    bans = routelib.dru_layer_bans(dru, ["F.Cu", "B.Cu"])
    assert bans.track_layers("SIG1") == set() and connkeep.RULE not in bans.unread

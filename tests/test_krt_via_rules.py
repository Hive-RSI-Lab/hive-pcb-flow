"""The KRT finish lays the board's own via (route_critical.board_via).

linux-computer: grading_floors' via is the board's minimum 0.45/0.2, a
0.125 mm ring against its 0.15 min_via_annular_width, so KRT's finish batch
came back with 24 annular_width errors and was thrown away. board_via starts
from the Default netclass via and raises it to the board's annular ring and
hole clearance; the finish passes the board's min_hole_to_hole too.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import env  # noqa: E402
import kc  # noqa: E402
import route_auto  # noqa: E402
import route_critical as rc  # noqa: E402

LINUX_RULES = {"min_track_width": 0.15, "min_clearance": 0.15,
               "min_via_diameter": 0.45, "min_through_hole_diameter": 0.2,
               "min_via_annular_width": 0.15, "min_hole_clearance": 0.25,
               "min_hole_to_hole": 0.5, "min_copper_edge_clearance": 0.3}
DEFAULT_CLASS = {"name": "Default", "clearance": 0.2, "track_width": 0.2,
                 "via_diameter": 0.6, "via_drill": 0.3}


def _pro(d: Path, rules: dict, classes: list[dict]) -> Path:
    p = d / "v.kicad_pro"
    p.write_text(json.dumps({
        "board": {"design_settings": {"rules": rules}},
        "net_settings": {"classes": classes},
        "meta": {"filename": "v.kicad_pro", "version": 3}}, indent=2),
        encoding="utf-8")
    return p


def _via(pro: Path) -> dict:
    return rc.board_via(pro, rc.grading_floors(pro))


def test_board_via_is_the_netclass_via_when_it_meets_the_rules(tmp_path):
    # linux-computer's rules: the bare floor via 0.45/0.2 breaks the 0.15
    # ring, so grading_floors grows it to 0.5; the Default class 0.6/0.3
    # meets the ring and is what the finish lays
    pro = _pro(tmp_path, LINUX_RULES, [DEFAULT_CLASS])
    assert rc.grading_floors(pro)["via_diameter"] == 0.5
    assert _via(pro) == {"via_diameter": 0.6, "via_drill": 0.3,
                         "hole_to_hole": 0.5}


def test_board_via_grows_the_ring_to_the_annular_rule(tmp_path):
    cls = dict(DEFAULT_CLASS, via_diameter=0.5, via_drill=0.3)
    pro = _pro(tmp_path, dict(LINUX_RULES, min_via_annular_width=0.2),
               [cls])
    assert _via(pro)["via_diameter"] == pytest.approx(0.7)
    assert _via(pro)["via_drill"] == pytest.approx(0.3)


def test_board_via_takes_the_drill_up_to_the_hole_floor(tmp_path):
    cls = dict(DEFAULT_CLASS, via_diameter=0.5, via_drill=0.2)
    pro = _pro(tmp_path, dict(LINUX_RULES, min_through_hole_diameter=0.25),
               [cls])
    v = _via(pro)
    assert v["via_drill"] == pytest.approx(0.25)
    assert v["via_diameter"] == pytest.approx(0.55)   # 0.25 + 2 x 0.15


def test_board_via_ring_clears_the_hole_rule_at_the_tightest_class(tmp_path):
    # hole edge -> foreign copper = ring + the clearance KRT keeps; a 0.1
    # class leaves 0.15 + 0.1 = 0.25 < 0.3, so the ring grows to 0.2
    fine = {"name": "FINE", "clearance": 0.1, "via_diameter": 0.6,
            "via_drill": 0.3}
    pro = _pro(tmp_path, dict(LINUX_RULES, min_hole_clearance=0.3),
               [DEFAULT_CLASS, fine])
    assert _via(pro)["via_diameter"] == pytest.approx(0.7)


def test_board_via_grows_the_ring_to_a_dru_ring(tmp_path):
    # a .kicad_dru ring on every via outranks a thinner .kicad_pro one: a
    # Default 0.6/0.4 via is a 0.1 ring, and the DRU asks 0.15
    cls = dict(DEFAULT_CLASS, via_diameter=0.6, via_drill=0.4)
    pro = _pro(tmp_path, dict(LINUX_RULES, min_via_annular_width=0.1),
               [cls])
    pro.with_suffix(".kicad_dru").write_text(
        "(version 1)\n(rule ring (constraint annular_width (min 0.15mm)))\n",
        encoding="utf-8")
    v = _via(pro)
    assert v["via_drill"] == pytest.approx(0.4)
    assert v["via_diameter"] == pytest.approx(0.7)


def test_board_via_quiet_without_rules(tmp_path):
    # no annular / hole rules and no netclass via: the floor via, unchanged
    pro = _pro(tmp_path, {"min_via_diameter": 0.45,
                          "min_through_hole_diameter": 0.2}, [])
    assert _via(pro) == {"via_diameter": 0.45, "via_drill": 0.2,
                         "hole_to_hole": 0.0}
    assert rc.board_via(None, dict(rc.KICAD_DEFAULTS)) == {
        "via_diameter": 0.5, "via_drill": 0.3, "hole_to_hole": 0.0}


# ------------------------------------------------------------------ live

def _fp(ref: str, x: float, layer: str, uid: str) -> str:
    side = layer[0]
    return (
        f'\t(footprint "T:{ref}" (layer "{layer}") '
        f'(uuid "{uid}0000-0000-0000-0000-000000000000")\n'
        f'\t\t(at {x} 110)\n'
        f'\t\t(property "Reference" "{ref}" (at 0 -1.5 0) '
        f'(layer "{side}.SilkS") (uuid "{uid}0001-0000-0000-0000-000000000000")'
        ' (effects (font (size 1 1) (thickness 0.15))))\n'
        f'\t\t(property "Value" "T" (at 0 1.5 0) (layer "{side}.Fab") '
        f'(uuid "{uid}0002-0000-0000-0000-000000000000") '
        '(effects (font (size 1 1) (thickness 0.15))))\n'
        '\t\t(attr smd)\n'
        f'\t\t(pad "1" smd rect (at 0 0) (size 1 1) (layers "{layer}" '
        f'"{side}.Paste" "{side}.Mask") (net 1 "SIG") '
        f'(uuid "{uid}0003-0000-0000-0000-000000000000"))\n\t)\n')


def _board(d: Path, annular: float) -> Path:
    """Two pads of net SIG, one on F.Cu and one on B.Cu: KRT must lay a
    via. Rules are linux-computer's, with min_via_annular_width = annular."""
    d.mkdir(parents=True, exist_ok=True)
    pcb = d / "v.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb\n\t(version 20260206)\n\t(generator "pcbnew")\n'
        '\t(generator_version "10.0")\n\t(general (thickness 1.6))\n'
        '\t(paper "A4")\n\t(layers\n\t\t(0 "F.Cu" signal)\n'
        '\t\t(2 "B.Cu" signal)\n\t\t(13 "F.Paste" user)\n'
        '\t\t(15 "B.Paste" user)\n\t\t(5 "F.SilkS" user "F.Silkscreen")\n'
        '\t\t(7 "B.SilkS" user "B.Silkscreen")\n\t\t(1 "F.Mask" user)\n'
        '\t\t(3 "B.Mask" user)\n\t\t(25 "Edge.Cuts" user)\n'
        '\t\t(31 "F.CrtYd" user "F.Courtyard")\n'
        '\t\t(29 "B.CrtYd" user "B.Courtyard")\n\t\t(35 "F.Fab" user)\n'
        '\t\t(33 "B.Fab" user)\n\t)\n'
        '\t(setup (pad_to_mask_clearance 0))\n'
        '\t(net 0 "")\n\t(net 1 "SIG")\n'
        + _fp("J1", 105, "F.Cu", "aaaa") + _fp("J2", 115, "B.Cu", "bbbb")
        + '\t(gr_rect (start 100 105) (end 120 115) '
        '(stroke (width 0.1) (type default)) (fill no) (layer "Edge.Cuts") '
        '(uuid "cccc0000-0000-0000-0000-000000000000"))\n)\n',
        encoding="utf-8")
    _pro(d, dict(LINUX_RULES, min_via_annular_width=annular),
         [DEFAULT_CLASS])
    return pcb


def _floor_via(pro, floors):
    """The finish before board_via: the bare min-via floor, the board's
    min_via_diameter over its min drill (grading_floors now grows the
    diameter to the ring, so it is read from the rules here)."""
    rules = json.loads(Path(pro).read_text(encoding="utf-8"))["board"][
        "design_settings"]["rules"]
    return {"via_diameter": float(rules["min_via_diameter"]),
            "via_drill": floors["via_drill"], "hole_to_hole": 0.0}


@pytest.fixture(scope="module")
def cli() -> Path:
    c = env.find_kicad_cli()
    if c is None:
        pytest.skip("kicad-cli not installed")
    if env.find_krt() is None:
        pytest.skip("KiCadRoutingTools not vendored")
    return c


def _via_sizes(pcb: Path) -> list[tuple[float, float]]:
    import geom
    return [(round(v.diameter, 3), round(v.drill, 3))
            for v in geom.BoardGeom.from_file(pcb).vias_of()]


@pytest.mark.smoke
@pytest.mark.parametrize("annular", [0.15, 0.1])
def test_live_krt_finish_via_meets_the_board_rules(annular, cli, tmp_path,
                                                   monkeypatch):
    """Planted: at linux-computer's 0.15 annular rule the floor via
    (0.45/0.2, a 0.125 ring) costs an annular_width error and the finish is
    thrown away; the board's via (0.6/0.3) keeps it, with no DRC error.
    Quiet twin at a 0.1 rule: both vias pass and both finishes are kept."""
    pcb = _board(tmp_path / "new", annular)
    drc = kc.run_drc(cli, pcb, parity=False, all_track_errors=True)
    ff = route_auto._krt_finish(cli, pcb, pcb.parent, drc, refill=True,
                                parity=False, timeout_s=300)
    assert ff["kept"] and ff["errors_after"] == {}, ff
    assert _via_sizes(pcb) == [(0.6, 0.3)]

    monkeypatch.setattr(rc, "board_via", _floor_via)
    pcb = _board(tmp_path / "old", annular)
    drc = kc.run_drc(cli, pcb, parity=False, all_track_errors=True)
    ff = route_auto._krt_finish(cli, pcb, pcb.parent, drc, refill=True,
                                parity=False, timeout_s=300)
    if annular == 0.15:
        assert not ff["kept"]
        assert ff["errors_after"] == {"drc:annular_width": 1}, ff
        assert _via_sizes(pcb) == []          # restored to the backup
    else:
        assert ff["kept"] and ff["errors_after"] == {}, ff
        assert _via_sizes(pcb) == [(0.45, 0.2)]

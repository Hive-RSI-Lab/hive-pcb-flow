"""The KRT finish holds tracks off NPTH holes at the board's
min_hole_clearance (krt_launch.py --npth-clearance).

KRT 0.19.0 keeps a track off an NPTH hole at max(--clearance, its flat
routing_defaults.NPTH_TO_TRACK_CLEARANCE = 0.20) and never reads the board's
min_hole_clearance, which KiCad's hole_clearance check grades at.
linux-computer declares 0.25: the finish laid tracks 0.233 mm from its
mounting holes, 23 hole_clearance errors, and threw the batch away. The
launcher raises KRT's floor to the board's rule (never lowers it).
"""
from __future__ import annotations

import json
import subprocess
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


def _pro(d: Path, rules: dict) -> Path:
    p = d / "n.kicad_pro"
    p.write_text(json.dumps({
        "board": {"design_settings": {"rules": rules}},
        "net_settings": {"classes": [
            {"name": "Default", "clearance": 0.2, "track_width": 0.2,
             "via_diameter": 0.6, "via_drill": 0.3}]},
        "meta": {"filename": "n.kicad_pro", "version": 3}}, indent=2),
        encoding="utf-8")
    return p


def test_hole_floor_reads_the_board_rule(tmp_path):
    assert rc.hole_floor(_pro(tmp_path, {"min_hole_clearance": 0.25})) == 0.25
    assert rc.hole_floor(_pro(tmp_path, {"min_clearance": 0.2})) == 0.0
    assert rc.hole_floor(tmp_path / "missing.kicad_pro") == 0.0
    assert rc.hole_floor(None) == 0.0


def _launch(tmp_path: Path, *flags: str) -> float:
    """krt_launch.py against a stand-in KRT: the NPTH floor the script sees."""
    (tmp_path / "routing_defaults.py").write_text(
        "NPTH_TO_TRACK_CLEARANCE = 0.20\n", encoding="utf-8")
    (tmp_path / "route_x.py").write_text(
        "import routing_defaults as d\nprint(d.NPTH_TO_TRACK_CLEARANCE)\n",
        encoding="utf-8")
    cp = subprocess.run([sys.executable,
                         str(SCRIPTS / "lib" / "krt_launch.py"), *flags,
                         "route_x.py"], cwd=tmp_path, capture_output=True,
                        text=True, check=True)
    return float(cp.stdout)


def test_launcher_raises_the_npth_floor_never_lowers_it(tmp_path):
    assert _launch(tmp_path) == 0.20
    assert _launch(tmp_path, "--npth-clearance", "0.25") == 0.25
    assert _launch(tmp_path, "--npth-clearance", "0.15") == 0.20


def test_run_krt_passes_the_npth_floor_to_the_launcher(tmp_path, monkeypatch):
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
    rc.run_krt(tmp_path, "route.py", tmp_path / "b.kicad_pcb", out, [],
               rc.KICAD_DEFAULTS, tmp_path / "fab.txt", 0.05, 60,
               npth_clearance=0.25)
    assert seen["args"][2:5] == ["--npth-clearance", "0.25", "route.py"]
    rc.run_krt(tmp_path, "route.py", tmp_path / "b.kicad_pcb", out, [],
               rc.KICAD_DEFAULTS, tmp_path / "fab.txt", 0.05, 60)
    assert seen["args"][2] == "route.py"


# ------------------------------------------------------------------ live

GAP = 0.233     # track edge to hole wall on the straight line, mm
DRILL = 1.0
TRACK = 0.2


def _fp_pad(ref: str, x: float, uid: str) -> str:
    return (
        f'\t(footprint "T:{ref}" (layer "F.Cu") '
        f'(uuid "{uid}0000-0000-0000-0000-000000000000")\n'
        f'\t\t(at {x} 110)\n'
        f'\t\t(property "Reference" "{ref}" (at 0 -1.5 0) '
        f'(layer "F.SilkS") (uuid "{uid}0001-0000-0000-0000-000000000000")'
        ' (effects (font (size 1 1) (thickness 0.15))))\n'
        f'\t\t(property "Value" "T" (at 0 1.5 0) (layer "F.Fab") '
        f'(uuid "{uid}0002-0000-0000-0000-000000000000") '
        '(effects (font (size 1 1) (thickness 0.15))))\n'
        '\t\t(attr smd)\n'
        '\t\t(pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu" '
        '"F.Paste" "F.Mask") (net 1 "SIG") '
        f'(uuid "{uid}0003-0000-0000-0000-000000000000"))\n\t)\n')


def _fp_hole(y: float) -> str:
    return (
        '\t(footprint "T:MH" (layer "F.Cu") '
        '(uuid "dddd0000-0000-0000-0000-000000000000")\n'
        f'\t\t(at 110 {y:.4f})\n'
        '\t\t(property "Reference" "H1" (at 0 -1.5 0) (layer "F.SilkS") '
        '(uuid "dddd0001-0000-0000-0000-000000000000") '
        '(effects (font (size 1 1) (thickness 0.15))))\n'
        '\t\t(property "Value" "MH" (at 0 1.5 0) (layer "F.Fab") '
        '(uuid "dddd0002-0000-0000-0000-000000000000") '
        '(effects (font (size 1 1) (thickness 0.15))))\n'
        '\t\t(attr exclude_from_pos_files exclude_from_bom)\n'
        f'\t\t(pad "" np_thru_hole circle (at 0 0) (size {DRILL} {DRILL}) '
        f'(drill {DRILL}) (layers "*.Cu" "*.Mask") '
        '(uuid "dddd0003-0000-0000-0000-000000000000"))\n\t)\n')


def _board(d: Path, rule: float) -> Path:
    """Pads J1 and J2 of net SIG on F.Cu, 10 mm apart on y = 110, and an
    NPTH hole whose wall is GAP off the edge of a straight TRACK between
    them. The board declares min_hole_clearance = rule."""
    d.mkdir(parents=True, exist_ok=True)
    pcb = d / "n.kicad_pcb"
    y = 110 + TRACK / 2 + GAP + DRILL / 2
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
        + _fp_pad("J1", 105, "aaaa") + _fp_pad("J2", 115, "bbbb")
        + _fp_hole(y)
        + '\t(gr_rect (start 100 105) (end 120 115) '
        '(stroke (width 0.1) (type default)) (fill no) (layer "Edge.Cuts") '
        '(uuid "cccc0000-0000-0000-0000-000000000000"))\n)\n',
        encoding="utf-8")
    _pro(d, {"min_track_width": 0.15, "min_clearance": 0.15,
             "min_via_diameter": 0.45, "min_through_hole_diameter": 0.2,
             "min_via_annular_width": 0.1, "min_hole_clearance": rule,
             "min_copper_edge_clearance": 0.3})
    return pcb


@pytest.fixture(scope="module")
def cli() -> Path:
    c = env.find_kicad_cli()
    if c is None:
        pytest.skip("kicad-cli not installed")
    if env.find_krt() is None:
        pytest.skip("KiCadRoutingTools not vendored")
    return c


def _finish(cli: Path, d: Path, rule: float) -> tuple[dict, list]:
    pcb = _board(d, rule)
    drc = kc.run_drc(cli, pcb, parity=False, all_track_errors=True)
    ff = route_auto._krt_finish(cli, pcb, pcb.parent, drc, refill=True,
                                parity=False, timeout_s=300)
    import geom
    return ff, geom.BoardGeom.from_file(pcb).tracks_of()


def _straight(tracks: list) -> bool:
    """Copper on y = 110 under the hole, the line GAP off its wall."""
    from shapely.geometry import Point
    return any(t.shape.distance(Point(110, 110)) < 1e-3 for t in tracks)


@pytest.mark.smoke
@pytest.mark.parametrize("rule", [0.25, 0.2])
def test_live_krt_finish_holds_the_board_hole_rule(rule, cli, tmp_path,
                                                   monkeypatch):
    """Planted: at a 0.25 rule the straight track 0.233 mm off the NPTH
    hole is refused; KRT routes around it and the finish is kept with no
    DRC error. Without the floor KRT lays it, DRC finds a hole_clearance
    error and the finish is thrown away. Quiet twin at a 0.2 rule: the
    straight track is legal and both finishes keep it."""
    ff, tracks = _finish(cli, tmp_path / "new", rule)
    assert ff["kept"] and ff["errors_after"] == {}, ff
    assert _straight(tracks) == (rule == 0.2)

    monkeypatch.setattr(rc, "hole_floor", lambda pro: 0.0)
    ff, tracks = _finish(cli, tmp_path / "old", rule)
    if rule == 0.25:
        assert not ff["kept"]
        assert ff["errors_after"] == {"drc:hole_clearance": 1}, ff
        assert tracks == []               # restored to the backup
    else:
        assert ff["kept"] and ff["errors_after"] == {}, ff
        assert _straight(tracks)

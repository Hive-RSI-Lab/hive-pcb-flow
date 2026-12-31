"""dfm_check: a pad that takes solder, under solder mask.

check_pad_tented reads paste apertures, so a through-hole pin (no paste) or an
SMD pad whose paste went with its opening passed. check_pad_covered reads the
board's pads against the package's mask openings.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "tests"))

import dfm_check  # noqa: E402
import geom  # noqa: E402
from test_fab import synth_fab, write_gerber  # noqa: E402

HOLES, SMDS = ((4, 10), (7, 10)), ((12, 10), (15, 10))


def _fp(ref, pads, layer="F.Cu", lib="t:P"):
    return (f'  (footprint "{lib}" (at 0 0) (layer "{layer}")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.SilkS"))\n'
            + "".join(pads) + "  )\n")


def _tht(n, xy, net="N"):
    return (f'    (pad "{n}" thru_hole circle (at {xy[0]} {xy[1]}) (size 1.6 '
            f'1.6) (drill 1.0) (layers "*.Cu" "*.Mask") (net "{net}"))\n')


def _smd(n, xy, net='(net "N")', layer="F.Cu", shape="rect"):
    return (f'    (pad "{n}" smd {shape} (at {xy[0]} {xy[1]}) (size 1 1) '
            f'(layers "{layer}") {net})\n')


def _board(tmp_path, *fps):
    p = tmp_path / "t.kicad_pcb"
    p.write_text('(kicad_pcb (version 20260206) (generator "test")\n'
                 '  (general (thickness 1.6))\n'
                 '  (layers (0 "F.Cu" signal) (2 "B.Cu" signal)'
                 ' (25 "Edge.Cuts" user))\n  (setup)\n' + "".join(fps) + ")\n",
                 encoding="utf-8")
    return geom.load_board(p)


def _judge(tmp_path, fps, top, bottom, paste=()):
    """Findings for pads `fps`, with 2 mm openings at the board points given."""
    fab = synth_fab(tmp_path, mask=[(2.0, x, -y) for x, y in top],
                    paste=[(0.8, x, -y) for x, y in paste])
    write_gerber(tmp_path / "synth" / "synth-B_Mask.gbs",
                 flashes=[(2.0, x, -y) for x, y in bottom])
    vios: list = []
    why = dfm_check.check_pad_covered(_board(tmp_path, *fps), fab, vios)
    return [(v["severity"], v["refs"], v["pad"]) for v in vios], why


HDR = _fp("J1", [_tht(1, HOLES[0]), _tht(2, HOLES[1])])
CAP = _fp("C1", [_smd(1, SMDS[0]), _smd(2, SMDS[1])])


def test_a_lead_covered_on_both_sides_is_an_error(tmp_path):
    got, _ = _judge(tmp_path, [HDR, CAP], [HOLES[1], *SMDS], [HOLES[1]])
    assert got == [("error", ["J1"], "1")]


@pytest.mark.parametrize("side,want", [
    ("F.Cu", [("warning", ["J1"], "1")]), ("B.Cu", [])])
def test_a_lead_open_only_under_its_part_warns(tmp_path, side, want):
    hdr = _fp("J1", [_tht(1, HOLES[0]), _tht(2, HOLES[1])], layer=side)
    got, _ = _judge(tmp_path, [hdr], HOLES, [HOLES[1]])
    assert got == want


def test_an_smd_pad_with_neither_paste_nor_opening_warns(tmp_path):
    got, _ = _judge(tmp_path, [HDR, CAP], [*HOLES, SMDS[1]], HOLES)
    assert got == [("warning", ["C1"], "1")]


def test_a_pad_with_paste_is_left_to_check_pad_tented(tmp_path):
    got, _ = _judge(tmp_path, [HDR, CAP], [*HOLES, SMDS[1]], HOLES,
                    paste=SMDS)
    assert got == []


@pytest.mark.parametrize("fp", [
    _fp("TP1", [_smd(1, SMDS[0]), _smd(2, SMDS[1])]),
    _fp("NT1", [_smd(1, SMDS[0]), _smd(2, SMDS[1])], lib="t:NetTie-2"),
    _fp("Q1", [_smd(1, SMDS[0]), _smd(1, SMDS[1])]),
    _fp("U1", [_smd(1, SMDS[0], net=""), _smd(2, SMDS[1])]),
    _fp("H1", [_tht(1, SMDS[0]), _tht(2, SMDS[1])])])
def test_pads_that_take_no_solder_are_quiet(tmp_path, fp):
    got, _ = _judge(tmp_path, [HDR, fp], [*HOLES, SMDS[1]],
                    [*HOLES, SMDS[1]])
    assert got == []


@pytest.mark.parametrize("drill,want", [
    (0.3, []), (0.4, [("warning", ["U1"], "28")])])
def test_a_modules_heat_via_with_its_own_number_is_no_lead(
        tmp_path, drill, want):
    """oasis's ESP32-C3-WROOM-02: vias 28-39 beside GND pads 19-27. A 0.40 mm
    hole takes a lead (USB4085)."""
    via = (f'    (pad "28" thru_hole circle (at 13.5 10) (size 0.6 0.6) '
           f'(drill {drill}) (layers "*.Cu") (net "N"))\n')
    mod = _fp("U1", [_smd(1, SMDS[0]), _smd(2, SMDS[1]), via])
    got, _ = _judge(tmp_path, [HDR, mod], [*HOLES, *SMDS, (13.5, 10)], HOLES)
    assert got == want


def test_copper_art_is_quiet(tmp_path):
    got, _ = _judge(tmp_path, [HDR, CAP], HOLES, HOLES)
    assert got == []


def test_a_package_from_another_origin_is_not_judged(tmp_path):
    got, why = _judge(tmp_path, [HDR, CAP], [(1, 1)], [(1, 1)])
    assert got == [] and "another origin" in why


def test_a_tented_pad_names_its_part(tmp_path):
    fab = synth_fab(tmp_path, paste=[(0.8, 12, -10)], mask=[(2.0, 15, -10)])
    vios: list = []
    dfm_check.check_pad_tented(fab, vios, _board(tmp_path, CAP))
    assert [(v["refs"], v["net"]) for v in vios] == [(["C1"], "N")]
    assert vios[0]["msg"].startswith("C1 pad 1: ")


def test_the_golden_mutant_is_caught_and_its_golden_is_clean():
    gold = ROOT / "tests" / "golden"
    skip = ("copper", "drill", "zone_fill", "netlist", "placement", "parity")
    for pcb, want in ((gold / "mutants/tht-pad-covered/blinky2.kicad_pcb",
                       [("error", ["J1"], "2")]),
                      (gold / "blinky2/blinky2.kicad_pcb", [])):
        rep = dfm_check.run(pcb, polarity=False, skip=skip)
        assert [(v["severity"], v["refs"], v["pad"])
                for v in rep["violations"]
                if v["kind"] == "dfm_pad_covered"] == want

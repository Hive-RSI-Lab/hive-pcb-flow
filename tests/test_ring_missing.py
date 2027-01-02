"""A part's pin whose plated hole ships with no copper ring.

KiCad leaves a pad's copper out where nothing joins it (remove_unused_layers).
dfm_check names the pin (`dfm_ring_missing`), and the netlist compare reads the
hole's own copper, so the bare pin isn't taken for a short to the pour round it.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "tests" / "golden" / "mutations"))
import dfm_check  # noqa: E402
import geom  # noqa: E402
import ipcd356  # noqa: E402
from shapely.geometry import box  # noqa: E402
from test_fab import synth_fab, write_gerber  # noqa: E402
from test_netlist_compare import d356, drill, flash, gerber, rec, region, stack  # noqa: E402

MUTANT = REPO / "tests" / "golden" / "mutants" / "pin-without-ring" / "blinky2.kicad_pcb"


def _pin(number="1", size=1.6, hole=1.0, kind="thru_hole", layers='"*.Cu" "*.Mask"'):
    return (f'    (pad "{number}" {kind} circle (at 10 10) (size {size} {size}) '
            f'(drill {hole}) (layers {layers}))\n')


def _judge(tmp_path, top=(), bottom=(), traces=(), pad=None, back=True):
    """J1's one pin at (10, 10), with the copper given on each side."""
    p = tmp_path / "t.kicad_pcb"
    p.write_text('(kicad_pcb (version 20260206) (generator "test")\n'
                 '  (general (thickness 1.6))\n'
                 '  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))\n'
                 '  (setup)\n  (footprint "t:P" (at 0 0) (layer "F.Cu")\n'
                 '    (property "Reference" "J1" (at 0 0 0) (layer "F.SilkS"))\n'
                 + (pad or _pin()) + '  ))\n', encoding="utf-8")
    fab = synth_fab(tmp_path, flashes=[(d, 10, -10) for d in top], traces=traces)
    write_gerber(tmp_path / "synth" / "synth-B_Cu.gbl",
                 flashes=[(d, 10, -10) for d in bottom])
    vios: list = []
    dfm_check.check_ring_missing(fab, geom.load_board(p), vios)
    return [(v["kind"], v["severity"], v["refs"], v["layers"]) for v in vios]


def _gone(severity, *layers):
    return [("dfm_ring_missing", severity, ["J1"], list(layers))]


def test_no_ring_is_an_error_and_one_side_a_warning(tmp_path):
    assert _judge(tmp_path, [1.6], [1.6]) == []
    assert _judge(tmp_path) == _gone("error", "F.Cu", "B.Cu")
    assert _judge(tmp_path, [1.6]) == _gone("warning", "B.Cu")


def test_a_pour_round_the_bare_hole_is_no_ring(tmp_path):
    """Four strips 0.25 mm off the hole fill the place the ring had."""
    strips = [(0.4, 8, -9.05, 12, -9.05), (0.4, 8, -10.95, 12, -10.95),
              (0.4, 9.05, -8, 9.05, -12), (0.4, 10.95, -8, 10.95, -12)]
    assert _judge(tmp_path, bottom=[1.6], traces=strips) == _gone("warning", "F.Cu")


@pytest.mark.parametrize("pad", [
    _pin(size=1.0),                                         # check_holes' to judge
    _pin(kind="np_thru_hole"),
], ids=["no-ring-drawn", "not-plated"])
def test_pads_that_ask_for_no_ring_are_left_alone(tmp_path, pad):
    assert _judge(tmp_path, pad=pad) == []


def test_the_planted_board_is_caught_and_reads_no_short():
    vios = dfm_check.run(MUTANT)["violations"]
    found = [v for v in vios if v["kind"] == "dfm_ring_missing"]
    assert [(v["refs"], v["pads"], v["severity"]) for v in found] == [(["J9"], ["2"], "error")]
    assert "dfm_net_short" not in [v["kind"] for v in vios]


# ------------------------------------------- the netlist compare and a bare hole

def _bare(tmp_path, gap, hole_net="NC"):
    """A hole at (5, 5) with no ring, and a pour `gap` mm from its middle; a
    0.6 mm pad of the pour's net is probed at (9, 5)."""
    pour = region(box(1, 1, 12, 9).difference(box(5 - gap, 5 - gap, 5 + gap, 5 + gap)).buffer(-1e-6)
                  .intersection(box(5 + gap, 1, 12, 9)))
    fab = stack(tmp_path, {"F.Cu": [pour], "B.Cu": [flash(9, 9)]},
                {"s.drl": drill([(5, 5)])})
    return ipcd356.compare(fab, ipcd356.parse(d356(
        rec("317", hole_net, "J1", "3", 5, 5, 0, hole=0.3, size=(1.7, 1.7)),
        rec("327", "GND", "U1", "1", 9, 5, 1))))


def test_a_bare_hole_is_not_a_short_to_the_pour_beside_it(tmp_path):
    res = _bare(tmp_path, 0.4)
    assert res["shorts"] == [] and res["opens"] == []


def test_a_pour_that_reaches_the_bare_hole_is_still_a_short(tmp_path):
    res = _bare(tmp_path, 0.1)
    assert [s["nets"] for s in res["shorts"]] == [["GND", "NC"]]


def test_a_bare_hole_cut_off_from_its_own_net_is_still_an_open(tmp_path):
    res = _bare(tmp_path, 0.4, hole_net="GND")
    assert [o["net"] for o in res["opens"]] == ["GND"]

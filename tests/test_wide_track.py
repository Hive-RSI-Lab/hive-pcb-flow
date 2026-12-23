"""dfm family `wide_track` (#1659): a track wider than the fine-pitch pad it
runs into.

Known answers: U1 is a 6-pad part at 0.4 mm pitch with 0.2 x 0.6 mm pads.
A 0.4 mm track into pad 2 is 2 times the pad's narrow side: found. The same
track necked to 0.2 mm before the pad, a 0.24 mm track (1.2 times, the
limit), 0.65 mm pitch, a 2-pad chip and a pad under a solid pour are quiet.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dfm_check  # noqa: E402
import geom  # noqa: E402
import wide_track as wt  # noqa: E402
from test_tombstone import _fill, _pcb, _seg  # noqa: E402

GR = ('(pad "2" smd custom (at {x} 0) (size 0.01 0.01) (layers "F.Cu") '
      '(net "S2") (options (clearance outline) (anchor rect)) (primitives '
      '(gr_poly (pts (xy -0.1 -0.3) (xy 0.1 -0.3) (xy 0.1 0.3) (xy -0.1 0.3))'
      ' (width 0) (fill yes))))')


def _part(pitch=0.4, n=6, custom=False, layer="F.Cu") -> str:
    """U1 at (10, 10): n pads in a row, 0.2 wide and 0.6 long, nets S1.."""
    pads = " ".join(
        GR.format(x=(i - 1) * pitch) if custom and i == 2 else
        f'(pad "{i}" smd rect (at {round((i - 1) * pitch, 3)} 0) '
        f'(size 0.2 0.6) (layers "{layer}") (net "S{i}"))'
        for i in range(1, n + 1))
    return (f'  (footprint "t:FINE" (at 10 10) (layer "{layer}") (attr smd)\n'
            '    (property "Reference" "U1" (at 0 0 0) (layer "F.SilkS"))\n'
            f'    {pads})\n')


def _check(tmp_path, body):
    return wt.check(geom.load_board(_pcb(tmp_path, body)))


def _into(w, x=10.4, net="S2", end=10.0, layer="F.Cu"):
    return _seg(x, 15, x, end, net, w, layer)


def test_a_track_twice_the_pads_width_is_found(tmp_path):
    [v], facts = _check(tmp_path, _part() + _into(0.4))
    assert v["kind"] == "dfm_track_over_pad" and v["severity"] == "warning"
    assert v["refs"] == ["U1"] and v["net"] == "S2"
    assert v["pads"] == [{"pad": "2", "track_mm": 0.4, "pad_mm": 0.2}]
    assert facts == {"wide_track": {"parts": 1, "pads": 1}}


def test_one_finding_names_each_pad_of_a_part(tmp_path):
    [v], facts = _check(tmp_path, _part() + _into(0.4)
                        + _into(0.3, 11.2, "S4"))
    assert [p["pad"] for p in v["pads"]] == ["2", "4"]
    assert len(v["items"]) == 2 and facts["wide_track"]["pads"] == 2


@pytest.mark.parametrize("body", [
    _part() + _into(0.4, end=11.0) + _seg(10.4, 11.0, 10.4, 10, "S2", 0.2),
    _part() + _into(0.24),
    _part(pitch=0.65) + _into(0.4, 10.65),
    _part(n=2) + _into(0.4),
    _part() + _into(0.4, layer="B.Cu"),
    _part() + _into(0.4) + _fill([(9, 9), (14, 9), (14, 16), (9, 16)],
                                 net="S2"),
], ids=["necked", "at-the-limit", "coarse", "two-pads", "other-layer",
        "poured"])
def test_quiet_twins(tmp_path, body):
    assert _check(tmp_path, body)[0] == []


def test_a_custom_pad_is_measured_by_its_copper(tmp_path):
    [v], _ = _check(tmp_path, _part(custom=True) + _into(0.4))
    assert v["pads"][0]["pad_mm"] == 0.2
    assert _check(tmp_path, _part(custom=True) + _into(0.2))[0] == []


def test_dfm_check_runs_and_skips_it(tmp_path):
    assert dfm_check.DFM_FAMILIES["wide_track"] == (wt.KIND,)
    pcb = _pcb(tmp_path, _part() + _into(0.4))
    vios = dfm_check.run(pcb)["violations"]
    assert [v["kind"] for v in vios].count(wt.KIND) == 1
    vios = dfm_check.run(pcb, skip={"wide_track"})["violations"]
    assert wt.KIND not in [v["kind"] for v in vios]

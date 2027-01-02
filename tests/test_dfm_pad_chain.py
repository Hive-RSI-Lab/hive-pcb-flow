"""dfm_check's pad_chain family (scripts/lib/pad_chain.py): a supply that goes
on to a connector only through the pad of a small capacitor or resistor."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in ("scripts", "scripts/lib", "tests/golden/mutations"):
    sys.path.insert(0, str(ROOT / p))

import dfm_check  # noqa: E402
import mutlib  # noqa: E402
import pad_chain  # noqa: E402
import supply_through_a_pad as plant  # noqa: E402
from geom import load_board  # noqa: E402

GOLDEN = ROOT / "tests" / "golden" / "blinky2" / "blinky2.kicad_pcb"
LAYERS = ('(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (1 "F.Mask" user)'
          ' (25 "Edge.Cuts" user))')


def _planted(tmp_path, **how):
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text(plant.surgery(mutlib.load_golden("blinky2"), **how)[0],
                   encoding="utf-8")
    return pad_chain.check(load_board(pcb))


def test_the_golden_board_is_quiet():
    assert pad_chain.check(load_board(GOLDEN))[0] == []


def test_two_wide_tracks_that_end_on_one_pad(tmp_path):
    (v,), seen = _planted(tmp_path)
    assert (v["kind"], v["severity"], v["net"], v["pos"], v["pads"]) == (
        "supply_through_pad", "warning", "+12V", [125.0, 137.5], ["C90"])
    assert "the pad of C90" in v["msg"] and "J9" in v["msg"]
    assert seen == {"not_judged": [], "thin": []}


@pytest.mark.parametrize("how", [
    {"gap": 0},                 # the tracks meet under the pad
    {"past": True},             # a track goes round the pad
    {"ref": "R90", "value": "0"}, {"ref": "R90", "value": "0.01"},
    {"ref": "R90", "value": "see note"},
    {"out": "U91"},             # a chip behind its own capacitor
    {"out": "TP91"},            # nothing that uses the supply
], ids=str)
def test_what_is_drawn_on_purpose_stays_quiet(tmp_path, how):
    vios, seen = _planted(tmp_path, **how)
    assert vios == [] and seen["thin"] == []


def test_a_resistor_to_ground_counts_like_a_capacitor(tmp_path):
    (v,), _seen = _planted(tmp_path, ref="R90", value="10k")
    assert v["pads"] == ["R90"]


def test_thin_tracks_are_only_listed(tmp_path):
    vios, seen = _planted(tmp_path, width=0.3)
    assert vios == [] and seen["thin"] == ["+12V at C90"]


# ------------------------------------------------- small boards, with pours

def _pad(ref, x, net="+5V", w=1.0, h=1.4, kind="smd", y=10):
    """A part with its supply pad at (X, Y) and, 3 mm up, a ground pad."""
    extra = "(drill 1)" if kind == "thru_hole" else ""
    layers = '"*.Cu" "*.Mask"' if extra else '"F.Cu" "F.Mask"'
    return (f'(footprint "Lib:{ref}" (layer "F.Cu") (at {x} {y})\n'
            f' (property "Reference" "{ref}" (at 0 0) (layer "F.Fab"))\n'
            f' (pad "1" {kind} rect (at 0 0) (size {w} {h}) {extra} '
            f'(layers {layers}) (net "{net}"))\n'
            f' (pad "2" {kind} rect (at 0 -3) (size {w} {h}) {extra} '
            f'(layers {layers}) (net "GND")))\n')


def _pour(x0, x1, net="+5V", y0=8.5, y1=11.5, filled=True):
    pts = f"(xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1})"
    fill = f'(filled_polygon (layer "F.Cu") (pts {pts}))' if filled else ""
    return (f'(zone (net "{net}") (layer "F.Cu") (hatch edge 0.5) '
            f'(min_thickness 0.25) (fill yes) (polygon (pts {pts})) {fill})\n')


def _small(tmp_path, *items):
    pcb = tmp_path / "s.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20241229) (generator "pcbnew")\n'
        f'(general (thickness 1.6)) (paper "A4")\n{LAYERS}\n(setup)\n'
        '(gr_rect (start 0 0) (end 60 20) (stroke (width 0.1) (type solid)) '
        '(fill no) (layer "Edge.Cuts"))\n' + "".join(items) + ")\n",
        encoding="utf-8")
    return pad_chain.check(load_board(pcb))


LEFT, RIGHT = _pour(3, 19.8), _pour(20.2, 40)
ENDS = _pad("J1", 5) + _pad("U1", 12) + _pad("J2", 35) + _pad("D1", 28)


def _refs(found):
    return [(v["net"], v["pads"], v["connectors"]) for v in found[0]]


def test_two_pours_that_only_share_a_pad(tmp_path):
    assert _refs(_small(tmp_path, ENDS, _pad("C1", 20), LEFT, RIGHT)) == [
        ("+5V", ["C1"], ["J1"])]


@pytest.mark.parametrize("items", [
    (_pad("C1", 20), LEFT, _pour(19, 40)),          # the pours overlap
    (_pad("C1", 20, w=2.0, h=1.8), LEFT, RIGHT),    # a bulk capacitor's pad
    (_pad("C1", 20, kind="thru_hole"), LEFT, RIGHT),
    (_pad("J3", 20), LEFT, RIGHT),                  # not a small part
    (_pad("C1", 20), _pad("C2", 20, y=11), LEFT, RIGHT),    # two pads carry it
], ids=["overlap", "bulk", "plated", "connector", "two pads"])
def test_pours_joined_another_way_stay_quiet(tmp_path, items):
    assert _refs(_small(tmp_path, ENDS, *items)) == []


@pytest.mark.parametrize("net", ["GND", "SDA"])
def test_only_supplies_are_judged(tmp_path, net):
    items = "".join((ENDS, _pad("C1", 20), LEFT, RIGHT)).replace(
        '"GND"', '"N9"').replace('"+5V"', f'"{net}"')
    assert _refs(_small(tmp_path, items)) == []


def test_a_connector_with_the_net_on_both_sides_still_works(tmp_path):
    both = (ENDS + _pad("C1", 20)).replace(
        ' (pad "2" smd rect (at 0 -3) (size 1.0 1.4)  (layers "F.Cu" "F.Mask") '
        '(net "GND")))\n(footprint "Lib:U1"',
        ' (pad "2" smd rect (at 33 0) (size 1.0 1.4)  (layers "F.Cu" "F.Mask") '
        '(net "+5V")))\n(footprint "Lib:U1"')
    assert both.count('(at 33 0)') == 1
    # J1 has the supply on both sides; J2 is still cut from U1's side
    assert _refs(_small(tmp_path, both, LEFT, RIGHT)) == [
        ("+5V", ["C1"], ["J2"])]


def test_a_teardrop_is_no_pour(tmp_path):
    thin = ('(segment (start 5 10) (end 19.3 10) (width 0.25) (layer "F.Cu") '
            '(net "+5V"))\n')
    drop = _pour(18.5, 19.8, y0=9.6, y1=10.4)
    found = _small(tmp_path, ENDS, _pad("C1", 20), thin, drop, RIGHT)
    assert found[0] == [] and found[1]["thin"] == ["+5V at C1"]


def test_an_unfilled_zone_is_named_not_judged(tmp_path):
    found = _small(tmp_path, ENDS, _pad("C1", 20), LEFT,
                   _pour(20.2, 40, filled=False))
    assert found[0] == [] and len(found[1]["not_judged"]) == 1


# --------------------------------------------- whole boards, through run()

@pytest.mark.parametrize("how, hits", [({}, 1), ({"gap": 0}, 0)])
def test_dfm_check_finds_it_on_a_board(tmp_path, how, hits):
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text(plant.surgery(mutlib.load_golden("blinky2"), **how)[0],
                   encoding="utf-8")
    drop = tuple(f for f in dfm_check.DFM_FAMILIES if f != "pad_chain")
    found = [v for v in dfm_check.run(pcb, skip=drop)["violations"]
             if v["kind"] in pad_chain.KINDS]
    assert len(found) == hits

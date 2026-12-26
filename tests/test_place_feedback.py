"""#2015: a regulator's feedback divider and feed-forward capacitor are seated
at its feedback pin with no entry in the sidecar, as decouplers are."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import place_anneal  # noqa: E402
import place_seed  # noqa: E402
import placelib  # noqa: E402


def _part(ref, x, y, pads, half=1.0, tall=None):
    tall = tall or half
    body = "".join(
        f'    (pad "{n}" smd rect (at {px} {py}) (size 0.6 0.6)'
        f' (layers "F.Cu") (net "{net}")'
        + (f' (pinfunction "{fn}")' if fn else "") + ")\n"
        for n, px, py, net, fn in pads)
    return (f'  (footprint "t:{ref}" (layer "F.Cu") (at {x} {y})\n'
            f'    (property "Reference" "{ref}" (at 0 0 0)) (attr smd)\n'
            f'    (fp_rect (start -{half} -{tall}) (end {half} {tall})'
            f' (stroke (width 0.05)) (fill no) (layer "F.CrtYd"))\n'
            f"{body})\n")


def _two(ref, x, y, a, b):  # an 0402's courtyard
    return _part(ref, x, y, [("1", -0.5, 0, a, ""), ("2", 0.5, 0, b, "")],
                 half=0.93, tall=0.47)


def _board(tmp_path, fb="FB_3", net="/FB", extra="", r=(45, 5)):
    body = _part("U1", 12, 15, [("1", -2.5, 0, "VIN", "VIN"),
                                ("2", 2.5, -1, "GND", "GND"),
                                ("3", 2.5, 1, net, fb)], half=3)
    body += _two("R1", *r, "+5V", net) + _two("R2", 45, 12, net, "GND")
    body += _two("C1", 45, 20, "+5V", net) + _two("R9", 30, 25, "+5V", "/LED")
    p = tmp_path / "b.kicad_pcb"
    p.write_text(f"""(kicad_pcb (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 50 30) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body}{extra})
""", encoding="utf-8")
    return p


def _parts(pcb):
    return placelib.feedback_parts(placelib.PlaceModel(pcb))


@pytest.mark.parametrize("fb", ["FB_3", "FB", "VFB", "ADJ", "VSENSE_3"])
def test_the_divider_and_feed_forward_cap_are_found(tmp_path, fb):
    assert _parts(_board(tmp_path, fb)) == [
        ("C1", "U1", "3"), ("R1", "U1", "3"), ("R2", "U1", "3")]


@pytest.mark.parametrize("kw", [
    {"fb": "EN_3"},                                  # not a feedback pin
    {"extra": _two("L1", 25, 5, "/SW", "/FB")},      # a fixed part's output
    {"extra": "".join(_two(f"C{n}", 20 + 2 * n, 27, "/FB", "GND")
                      for n in range(2, 6))},        # a rail's pad count
    {"extra": _part("U2", 25, 8, [("1", -2, 0, "VIN", "VIN"),
                                  ("2", 2, 0, "GND", "GND"),
                                  ("3", 2, 1, "/FB", "FB_3")], half=3)},
])
def test_a_net_that_is_no_divider_tap_is_left_alone(tmp_path, kw):
    assert _parts(_board(tmp_path, **kw)) == []


def _dist(model, ref):
    pin = model.footprints["U1"].to_abs((2.5, 1))
    f = model.footprints[ref]
    return min(math.dist(f.to_abs(p.local), pin) for p in f.pads
               if p.net == "/FB")


def test_the_seed_puts_them_at_the_feedback_pin(tmp_path):
    _ops, viol, _f, model = place_seed.seed(_board(tmp_path), {}, {}, 1.0, 0.8)
    assert not viol, viol
    for ref in ("R1", "R2", "C1"):
        assert _dist(model, ref) < placelib.FEEDBACK_NEAR_MM, ref


def test_a_group_that_names_the_part_wins(tmp_path):
    m = placelib.PlaceModel(_board(tmp_path))
    groups = [{"name": "led", "anchor": "R9", "members": ["R1"]}]
    clusters, warnings = placelib.build_clusters(m, {}, {"groups": groups})
    by = {c.anchor: [s.ref for s in c.satellites] for c in clusters}
    assert by["R9"] == ["R1"] and by["U1"] == ["C1", "R2"]
    assert warnings == []


def test_the_anneal_reseats_a_far_part_and_keeps_a_near_one(tmp_path):
    m = placelib.PlaceModel(_board(tmp_path, r=(17, 16)))
    clusters, warnings = placelib.build_clusters(m, {}, {})
    moved: list[str] = []
    place_anneal._build_bodies(m, clusters, warnings, margin_mm=0.0,
                               decoupling={}, reslotted=moved)
    assert sorted(moved) == ["C1", "R2"]
    assert any("feedback pin" in w for w in warnings)

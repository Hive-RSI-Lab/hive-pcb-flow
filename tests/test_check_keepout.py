"""check_keepout: a declared copper keep-out has a rule area on the board and
holds no copper (#1608)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import check_keepout as ck  # noqa: E402

GOLDEN = ROOT / "tests" / "golden"
MUTANT = GOLDEN / "mutants" / "keepout-words-only"
CARRIER = ROOT / "tests" / "fixtures" / "stages" / "lumina_carrier"
CU = ["F.Cu", "In1.Cu", "B.Cu"]
R = [0, 0, 5, 5]


def _entries(*keeps):
    return ck.copper_entries({"placement": {"keepouts": list(keeps)}}, CU)


@pytest.mark.smoke
@pytest.mark.parametrize("entry, counts, declared", [
    ({"copper": True}, True, True),
    ({"copper": {"tracks": True}}, True, True),
    ({"reason": "ESP32 antenna overhang"}, True, False),
    ({"name": "u5_antenna"}, True, False),
    ({"reason": "no copper under the coil"}, True, False),
    ({"reason": "no parts or copper here"}, True, False),
    ({"reason": "antenna, parts only", "copper": False}, False, None),
    ({"reason": "FPC tail lies here"}, False, None),
    ({"reason": "10 mm from the copper bar"}, False, None),
    ({"reason": "heatsink land, and no copper cutout prevents it"}, False, None),
    ({"reason": "no copper cut-out here"}, False, None),
    ({"reason": "no copper, cutout above"}, True, False),
])
def test_which_entries_keep_copper_out(entry, counts, declared):
    got = _entries(dict(entry, rect=R))
    assert [e["declared"] for e in got] == ([declared] if counts else [])


@pytest.mark.smoke
def test_layers_of_a_worded_entry():
    a, b, c = _entries(
        {"rect": R, "side": "front", "reason": "antenna: no copper, any layer"},
        {"rect": R, "side": "back", "reason": "antenna"},
        {"rect": R, "layers": ["In1.Cu"], "reason": "antenna, all layers"})
    assert a["layers"] == CU
    assert b["layers"] == ["B.Cu"] and c["layers"] == ["In1.Cu"]
    assert [e["index"] for e in (a, b, c)] == [0, 1, 2]


# ------------------------------------------------------------ on a board

VIA = ('(via (at 15 15) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu")'
       ' (net 1))')
SEG = ('(segment (start 11 11) (end 19 11) (width 0.3) (layer "{la}")'
       ' (net 1))')
FILL = ('(zone (net 1) (net_name "GND") (layer "B.Cu") (hatch edge 0.5)'
        ' (connect_pads (clearance 0.2)) (min_thickness 0.2)'
        ' (fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3))'
        ' (polygon (pts (xy 10 10) (xy 20 10) (xy 20 20) (xy 10 20)))'
        ' (filled_polygon (layer "B.Cu")'
        ' (pts (xy 10 10) (xy 20 10) (xy 20 20) (xy 10 20))))')


def _rule_area(x2=20, pours="not_allowed"):
    return (f'(zone (net 0) (net_name "") (layers "F.Cu" "B.Cu") (name "k")'
            f' (hatch edge 0.5) (connect_pads (clearance 0))'
            f' (min_thickness 0.25) (keepout (tracks not_allowed)'
            f' (vias not_allowed) (pads allowed) (copperpour {pours})'
            f' (footprints allowed)) (fill)'
            f' (polygon (pts (xy 10 10) (xy {x2} 10) (xy {x2} 20)'
            f' (xy 10 20))))')


def _run(tmp_path, *items, keep=None):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20240108) (generator "t") (general (thickness'
        ' 1.6)) (paper "A4") (layers (0 "F.Cu" signal) (31 "B.Cu" signal)'
        ' (44 "Edge.Cuts" user)) (net 0 "") (net 1 "GND")'
        ' (gr_rect (start 0 0) (end 40 30) (stroke (width 0.1) (type solid))'
        ' (fill none) (layer "Edge.Cuts")) ' + " ".join(items) + ")\n",
        encoding="utf-8")
    (tmp_path / "constraints.json").write_text(json.dumps({"placement": {
        "keepouts": [keep or {"rect": [10, 10, 20, 20], "side": "both",
                              "copper": True, "reason": "antenna"}]}}),
        encoding="utf-8")
    return ck.run(["--pcb", str(pcb)])[0]


def _one(rep):
    (v,) = rep["violations"]
    assert (v["check"], v["kind"], v["severity"]) == (
        "keepout_uncovered", "keepout_uncovered", "warning")
    return v


def test_a_drawn_empty_area_passes(tmp_path):
    rep = _run(tmp_path, _rule_area())
    assert rep["status"] == "pass" and not rep["violations"]
    assert "nothing_to_judge" not in rep or not rep["nothing_to_judge"]


def test_no_rule_area_and_half_a_rule_area(tmp_path):
    v = _one(_run(tmp_path))
    assert v["uncovered_mm2"] == {"F.Cu": 100.0, "B.Cu": 100.0}
    assert v["copper_inside"] == {} and "Run keepout_gen" in v["msg"]
    v = _one(_run(tmp_path, _rule_area(x2=15)))
    assert v["uncovered_mm2"] == {"F.Cu": 50.0, "B.Cu": 50.0}


def test_a_rule_area_that_lets_pours_in_does_not_cover(tmp_path):
    assert _one(_run(tmp_path, _rule_area(pours="allowed")))["uncovered_mm2"]
    keep = {"rect": [10, 10, 20, 20], "side": "both",
            "copper": {"tracks": True, "vias": True, "pours": False}}
    assert _run(tmp_path, _rule_area(pours="allowed"),
                keep=keep)["status"] == "pass"


def test_copper_inside_a_covered_area(tmp_path):
    v = _one(_run(tmp_path, _rule_area(), VIA, SEG.format(la="F.Cu")))
    assert v["uncovered_mm2"] == {}
    assert v["copper_inside"] == {"F.Cu": {"tracks": 1, "vias": 1},
                                  "B.Cu": {"vias": 1}}
    assert "Move the copper out" in v["msg"]


def test_a_keepout_past_the_edge_is_cut_to_the_board(tmp_path):
    keep = {"rect": [-10, 10, 5, 20], "side": "front", "copper": True}
    assert _one(_run(tmp_path, keep=keep))["uncovered_mm2"] == {"F.Cu": 50.0}
    keep["rect"] = [-10, 10, -1, 20]
    rep = _run(tmp_path, keep=keep)
    assert rep["status"] == "pass" and "off the board" in rep[
        "nothing_to_judge"]


def test_no_copper_keepout_is_nothing_to_judge(tmp_path):
    rep = _run(tmp_path, SEG.format(la="F.Cu"),
               keep={"rect": [10, 10, 20, 20], "reason": "FPC tail"})
    assert rep["status"] == "pass" and rep["nothing_to_judge"]


def test_the_message_cuts_a_long_reason(tmp_path):
    keep = {"rect": [10, 10, 20, 20], "reason": "antenna " + "x" * 300}
    msg = _one(_run(tmp_path, keep=keep))["msg"]
    assert "x..." in msg and "x" * 80 not in msg
    assert '"copper": true' in msg


# ------------------------------------------------------------ real boards

def test_the_mutant_is_caught_and_its_golden_is_not():
    v = _one(ck.run(["--pcb", str(MUTANT / "blinky2.kicad_pcb")])[0])
    assert v["declared"] is False and v["pos"] == [129.0, 116.0]
    assert v["copper_inside"] == {"B.Cu": {"pours": 24.0}}
    rep = ck.run(["--pcb", str(GOLDEN / "blinky2" / "blinky2.kicad_pcb")])[0]
    assert rep["status"] == "pass" and rep["nothing_to_judge"]


def test_the_carriers_worded_antenna_keepout():
    """Its keep-out says no copper on any layer in words only: no rule area
    was drawn, and tracks and vias of every layer cross it."""
    v = _one(ck.run(["--pcb", str(CARRIER / "routed.kicad_pcb"),
                     "--constraints", str(CARRIER / "constraints.json")])[0])
    assert v["declared"] is False
    assert set(v["uncovered_mm2"]) == {"F.Cu", "In1.Cu", "In2.Cu", "B.Cu"}
    assert v["copper_inside"]["F.Cu"]["tracks"] == 13
    assert v["copper_inside"]["In1.Cu"] == {"vias": 2}

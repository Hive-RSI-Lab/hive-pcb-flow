"""lib/thermal_load.py's three rules from issue #1635: a hot part beside one
that heat upsets, a switching FET's loss, and an entry judged below the rated
output.

Synthetic boards and pure sums; no toolchain. The seeded faults on a real
board are tests/golden/manifest.d/check_thermal.yaml.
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
import check_thermal  # noqa: E402
import thermal_load as tl  # noqa: E402
from checklib import CheckError  # noqa: E402

KINDS = {"thermal_neighbour", "fet_loss", "thermal_power_below_rated"}
POINT = {"refs": "Q1", "vds_v": 24, "current_a": 6, "fsw_khz": 400,
         "vg_v": 10, "dead_ns": 30}
FIGS = {"rds_on_mohm": 15, "qg_nc": 55, "tr_ns": 20, "tf_ns": 30, "vf_v": 1,
        "theta_ja_c_w": 75, "tj_max_c": 150, "source": "datasheet table 5"}


def _fp(ref, x, y, value="IC", lib="t:QFN", pads=(("1", "GND", ""),),
        layer="F.Cu"):
    s = (f'  (footprint "{lib}" (at {x} {y}) (layer "{layer}")\n'
         f'    (property "Reference" "{ref}" (at 0 0 0) (layer "F.Fab"))\n'
         f'    (property "Value" "{value}" (at 0 0 0) (layer "F.Fab"))\n')
    for i, (num, net, fn) in enumerate(pads):
        s += (f'    (pad "{num}" smd rect (at {i * 3} 0) (size 2 2) '
              f'(layers "{layer}") (net "{net}")'
              + (f' (pinfunction "{fn}")' if fn else "") + ")\n")
    return s + "  )\n"


def _fet(ref, x, y, g, d, s, value="AO4485"):
    return _fp(ref, x, y, value, "t:SO-8",
               (("1", s, "S"), ("2", g, "G"), ("3", d, "D")))


def _run(tmp_path, body, parts=None, requirements=None, **cons):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20260206) (generator "test")\n'
        '  (general (thickness 1.6)) (layers (0 "F.Cu" signal) '
        '(2 "B.Cu" signal) (44 "Edge.Cuts" user))\n'
        '  (gr_rect (start 0 0) (end 80 80) (stroke (width 0.1)) '
        '(layer "Edge.Cuts"))\n' + body + ")\n")
    (tmp_path / "constraints.json").write_text(json.dumps(cons))
    if requirements:
        (tmp_path / "requirements.md").write_text(requirements)
    out = tmp_path / "o.json"
    check_thermal.main(["--pcb", str(pcb), "--constraints",
                        str(tmp_path / "constraints.json"), "--out", str(out),
                        *(["--parts", str(parts)] if parts else [])])
    rep = json.loads(out.read_text())
    return [v for v in rep["violations"] if v.get("kind") in KINDS], rep


HOT = {"ref": "U1", "power_w": 0.6, "net": "GND", "dt_c": 400}


# ------------------------------------------------------- thermal_neighbour

@pytest.mark.parametrize("ref,value,lib,kind", [
    ("Y1", "8MHz", "Crystal:Crystal_SMD_3225-4Pin", "crystal"),
    ("X2", "TCXO", "Oscillator:Oscillator_SMD", "crystal"),
    ("TH1", "10k", "Resistor_SMD:R_0603", "ntc"),
    ("R7", "NTC 10k", "Resistor_SMD:R_0603", "ntc"),
    ("U3", "ADR4520B", "t:SOIC-8", "vref"),
    ("U3", "REF3030", "t:SOT-23", "vref"),
    ("BT1", "CR2032", "Battery:Holder", "battery"),
    ("C9", "470uF 35V", "Capacitor_THT:CP_Radial_D8.0mm", "electrolytic"),
])
def test_a_part_heat_upsets_beside_a_hot_one_warns(tmp_path, ref, value, lib,
                                                   kind):
    vs, _ = _run(tmp_path, _fp("U1", 20, 20) + _fp(ref, 27, 20, value, lib),
                 thermal=[HOT])
    assert [(v["kind"], v["severity"], v["refs"], v["near_class"], v["gap_mm"])
            for v in vs] == [("thermal_neighbour", "warning", 
                              sorted(["U1", ref]), kind, vs[0]["gap_mm"])]
    assert 4 <= vs[0]["gap_mm"] <= 5


@pytest.mark.parametrize("ref,value,lib", [
    ("C9", "10uF 25V X7R", "Capacitor_SMD:C_1206"),
    ("U3", "TL431", "t:SOT-23"),
    ("J2", "NTC", "Connector:Conn_01x02"),
    ("TH1", "Tooling_Hole", "t:Tooling_Hole"),
    ("R7", "10k", "Resistor_SMD:R_0603"),
])
def test_other_parts_beside_a_hot_one_pass(tmp_path, ref, value, lib):
    vs, _ = _run(tmp_path, _fp("U1", 20, 20) + _fp(ref, 27, 20, value, lib),
                 thermal=[HOT])
    assert vs == []


@pytest.mark.parametrize("value,lib,says", [
    ("MOV", "parts:R_0805", None),
    ("14D471K", "Varistor:RV_Disc_D15.5mm", None),
    ("MLVC08V018C360", "parts:R_0805", "Multilayer varistor, 18 V, 0805"),
])
def test_a_surge_part_named_th_is_no_sensor(tmp_path, value, lib, says):
    body = _fp("U1", 20, 20) + _fp("TH1", 27, 20, value, lib)
    assert _run(tmp_path, body, _says(tmp_path, value, says), thermal=[HOT])[0] == []


@pytest.mark.parametrize("value,says", [
    ("NCP18XH103F03RB", "NTC thermistor, 10 k, 0603"),
    ("NTC5D-9", "NTC inrush limiter, used beside a varistor"),
    ("NCP18XH103F03RB", None),
])
def test_an_ntc_named_th_still_warns(tmp_path, value, says):
    body = _fp("U1", 20, 20) + _fp("TH1", 27, 20, value, "R:R_0603")
    vs, _ = _run(tmp_path, body, _says(tmp_path, value, says), thermal=[HOT])
    assert [v["near_class"] for v in vs] == ["ntc"]


def _says(tmp_path, mpn, description):
    """A parts folder whose record of `mpn` has this description, or None."""
    if description is None:
        return None
    d = tmp_path / "parts"
    d.mkdir()
    (d / f"{mpn}.json").write_text(
        json.dumps({"mpn": mpn, "description": description}))
    return d


def test_far_off_or_cool_passes_and_the_far_side_does_not(tmp_path):
    y = ("8MHz", "Crystal:Crystal_SMD")
    assert not _run(tmp_path, _fp("U1", 20, 20) + _fp("Y1", 34, 20, *y),
                    thermal=[HOT])[0]
    assert not _run(tmp_path, _fp("U1", 20, 20) + _fp("Y1", 27, 20, *y),
                    thermal=[{**HOT, "power_w": 0.4}])[0]
    vs, _ = _run(tmp_path, _fp("U1", 20, 20)
                 + _fp("Y1", 20, 20, *y, layer="B.Cu"), thermal=[HOT])
    assert vs[0]["gap_mm"] == 0


def test_near_ok_names_a_part_meant_to_be_there(tmp_path):
    body = (_fp("U1", 20, 20) + _fp("TH1", 27, 20, "10k", "R:R_0603")
            + _fp("Y1", 20, 27, "8MHz", "Crystal:Crystal_SMD"))
    vs, rep = _run(tmp_path, body, thermal=[
        {**HOT, "near_ok": {"TH1": "reads U1's case"}}])
    assert [v["refs"] for v in vs] == [["U1", "Y1"]]
    assert {f["near"]: f.get("near_ok") for f in rep["neighbours"]} == {
        "TH1": "reads U1's case", "Y1": None}


def test_near_ok_needs_its_reason(tmp_path):
    bg = check_thermal.geom
    pcb = tmp_path / "b.kicad_pcb"
    _run(tmp_path, _fp("U1", 20, 20) + _fp("Y1", 27, 20, "8MHz"),
         thermal=[HOT])
    board, _ = bg.fresh_board(pcb)
    for bad in ({"Y1": ""}, ["Y1"]):
        with pytest.raises(CheckError, match="near_ok"):
            tl.check_neighbours("t", pcb, board, [{**HOT, "near_ok": bad}], [])


def test_a_loss_worked_out_from_the_load_counts_as_hot():
    got = tl.hot_parts([{"ref": "U1", "power_w": 0.2}],
                       [{"ref": "U1", "power_w": 2}, {"ref": "U2",
                                                      "power_w": 1.5}])
    assert got == {"U2": (1.5, "the load on its rail")}


# ---------------------------------------------------------------- fet_loss

def test_the_loss_terms():
    t = tl.fet_loss_w(24, 6, 400e3, rds_ohm=0.015, qg_c=55e-9, vg=10,
                      tr_s=20e-9, tf_s=30e-9, vf=1.0, dead_s=30e-9)
    assert t == {"conduction": pytest.approx(0.81),
                 "overlap": pytest.approx(1.44),
                 "gate": pytest.approx(0.22),
                 "dead_time": pytest.approx(0.144)}
    assert tl.fet_loss_w(24, 6, 400e3, rds_ohm=0.015, duty=0.5) == {
        "conduction": pytest.approx(0.405), "overlap": None, "gate": None,
        "dead_time": None}


def _q1(tmp_path, value="AO4485", **entry):
    return _run(tmp_path, _fet("Q1", 20, 20, "G1", "VIN", "SW", value),
                fet_switching=[{**POINT, **entry}])


def test_a_fet_past_its_junction_limit_is_an_error(tmp_path):
    # the figures come from fet_power.yaml: 2.61 W x 75 C/W + 25 C
    vs, rep = _q1(tmp_path)
    assert [(v["kind"], v["severity"], v["refs"]) for v in vs] == [
        ("fet_loss", "error", ["Q1"])]
    assert vs[0]["tj_c"] == pytest.approx(25 + 2.614 * 75, abs=0.5)
    assert rep["fet_loss"][0]["terms_w"]["overlap"] == pytest.approx(1.44)
    # the entry's own figures win over the table's: 1.32 W x 20 C/W
    assert not _q1(tmp_path, theta_ja_c_w=20, tr_ns=5, tf_ns=5,
                   source="s")[0]


def test_a_slower_switch_passes_and_says_nothing(tmp_path):
    vs, rep = _q1(tmp_path, fsw_khz=50)
    assert vs == [] and not rep.get("not_judged")


def test_a_missing_figure_is_named_and_never_hides_an_error(tmp_path):
    few = {k: FIGS[k] for k in ("rds_on_mohm", "theta_ja_c_w", "tj_max_c",
                                "source")}
    vs, rep = _q1(tmp_path, "XYZ123", **few)
    assert vs == []
    assert any("Qg, tr, tf, Vf" in n for n in rep["not_judged"])
    vs, _ = _q1(tmp_path, "XYZ123", **{**few, "rds_on_mohm": 60})
    assert [v["kind"] for v in vs] == ["fet_loss"]
    assert "not counted for want of Qg" in vs[0]["msg"]
    vs, rep = _q1(tmp_path, "XYZ123")
    assert vs == [] and any("no theta_JA" in n for n in rep["not_judged"])


@pytest.mark.parametrize("bad", [
    {"refs": "Q9"}, {"refs": []}, {"vds_v": None}, {"fsw_khz": "400k"},
    {"duty": 1.5}, {"qg_nc": 20},
])
def test_an_unusable_entry_is_refused(tmp_path, bad):
    pcb = tmp_path / "b.kicad_pcb"
    _run(tmp_path, _fet("Q1", 20, 20, "G1", "VIN", "SW"))
    bg, _ = check_thermal.geom.fresh_board(pcb)
    with pytest.raises(CheckError, match="fet_switching"):
        tl.check_fet_loss("t", bg, {"fet_switching": [{**POINT, **bad}]}, [],
                          25)


def test_a_judged_thermal_entry_gives_the_theta(tmp_path):
    pcb = tmp_path / "b.kicad_pcb"
    _run(tmp_path, _fet("Q1", 20, 20, "G1", "VIN", "SW"))
    bg, _ = check_thermal.geom.fresh_board(pcb)
    vs, facts, _ = tl.check_fet_loss(
        "t", bg, {"fet_switching": [POINT]},
        [({}, {"ref": "Q1", "theta_ja": 20.0})], 25)
    assert vs == [] and facts[0]["theta_ja"] == 20.0


def test_a_half_bridge_nobody_gave_a_point_is_listed(tmp_path):
    pair = (_fet("Q1", 20, 20, "GH", "VIN", "SW")
            + _fet("Q2", 20, 40, "GL", "SW", "GND"))
    _, rep = _run(tmp_path, pair, thermal=[])
    assert any(n.startswith("Q1/Q2: a half bridge on SW")
               for n in rep["not_judged"])
    _, rep = _run(tmp_path, pair, fet_switching=[
        {**POINT, "refs": ["Q1", "Q2"], "fsw_khz": 50}])
    assert not rep.get("not_judged")
    # back-to-back load switches share a source and a gate: no half bridge
    _, rep = _run(tmp_path, _fet("Q1", 20, 20, "G", "VIN", "MID")
                  + _fet("Q2", 20, 40, "G", "OUT", "MID"), thermal=[])
    assert not rep.get("not_judged")


# ----------------------------------------------- thermal_power_below_rated

RATED = {"output_w": 100, "efficiency": 0.9, "source": "datasheet fig. 12"}
REQ = """# Amp
## 2. Power
- 24 V input, 120 W continuous output adapter
## 3. Interfaces
- Speaker: {line}
## 4. Mechanical
"""


def _amp(tmp_path, req=None, **entry):
    return _run(tmp_path, _fp("U1", 20, 20), requirements=req,
                thermal=[{**HOT, "power_w": 3.5, **entry}])


def test_an_entry_judged_below_the_rated_loss_is_an_error(tmp_path):
    vs, rep = _amp(tmp_path, rated=RATED)
    assert [(v["kind"], v["severity"]) for v in vs] == [
        ("thermal_power_below_rated", "error")]
    assert vs[0]["rated_loss_w"] == pytest.approx(11.11, abs=0.01)
    assert rep["rated"][0]["judged_at_w"] == 3.5


@pytest.mark.parametrize("entry", [
    {"rated": {**RATED, "output_w": 30}},
    {"rated": RATED, "power_max_w": 11.2, "governor": "limiter"},
    {"rated": RATED, "governor": "firmware holds 1/8 power"},
    {},
])
def test_an_entry_that_covers_it_or_names_a_governor_passes(tmp_path, entry):
    assert _amp(tmp_path, **entry)[0] == []


@pytest.mark.parametrize("bad", [
    {"output_w": 100, "source": "s"}, {**RATED, "loss_w": 5},
    {**RATED, "efficiency": 90}, {**RATED, "source": " "}, 100,
])
def test_an_unusable_rated_block_is_refused(tmp_path, bad):
    pcb = tmp_path / "b.kicad_pcb"
    _amp(tmp_path)
    bg, _ = check_thermal.geom.fresh_board(pcb)
    with pytest.raises(CheckError, match="rated"):
        tl.check_rated("t", bg, pcb, [{**HOT, "rated": bad}])


@pytest.mark.parametrize("line,watts", [
    ("2 x 50 W rated output into 4 ohm", 100),
    ("continuous output 60 W, 150 W peak", 60),
    ("output 40 W typical, continuous output 25 W", 25),
    ("150 W peak output", None),
    ("rated 24 V input", None),
    ("rated output 5 V", None),
])
def test_the_rated_output_is_read_from_section_3(line, watts):
    got = tl.rated_output(REQ.format(line=line))
    assert (got and got[0]) == watts


def test_requirements_raise_the_output_an_entry_is_held_to(tmp_path):
    req = REQ.format(line="2 x 50 W rated output")
    low = {"output_w": 30, "source": "datasheet"}
    vs, _ = _amp(tmp_path, req, rated={**low, "efficiency": 0.9})
    assert vs[0]["rated_output_w"] == 100
    vs, rep = _amp(tmp_path, req, rated={**low, "loss_w": 3})
    assert vs == [] and any("rates the product at 100 W" in n
                            for n in rep["not_judged"])
    vs, rep = _amp(tmp_path, req)
    assert vs == [] and any("rated output of 100 W" in n
                            for n in rep["not_judged"])

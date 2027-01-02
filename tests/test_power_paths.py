"""hwde's power-path checks: check_power_path (current through each
pad-track-via chain), lib/soa + soa_check (a switch's turn-on SOA as a
junction temperature), lib/pdsource + sim_inrush (load switches against a
USB PD source) and lib/mlcc + mlcc_dcbias (MLCC DC bias).

Each was done by hand in hifi-receiver-2's first-spin power review
(docs/review-2/power.md, POWER-1..11); the worked numbers here are that
review's, so a change to a model that moves them away from what the
reviewer found shows up. The sim_inrush engine test runs wherever the
KiCad-bundled ngspice is (bin/hwde test exports it); it skips elsewhere.
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import check_power_path  # noqa: E402
import checklib  # noqa: E402
import geom  # noqa: E402
import mlcc  # noqa: E402
import pdsource  # noqa: E402
import sim_inrush  # noqa: E402
import soa  # noqa: E402
from lib import env  # noqa: E402


def _cli(script: str, *args) -> tuple[int, dict]:
    cp = subprocess.run([sys.executable, str(SCRIPTS / script), *args],
                        capture_output=True, text=True, timeout=600)
    return cp.returncode, json.loads(cp.stdout)


# ------------------------------------------------------------------ mlcc

@pytest.mark.parametrize("c,pkg,rated,vdc,lo,hi", [
    # review-2 readings: 10u/10V 0603 at 5.2 V ~ 50 %; 2 x 22u/25V 0805 at
    # 5.2 V ~ 22 uF; 10u/50V 1206 at 28 V ~ 3-4 uF; 1u/10V 0402 3.3 V ~ 70 %
    (10e-6, "0603", 10, 5.2, 0.30, 0.65),
    (22e-6, "0805", 25, 5.2, 0.40, 0.70),
    (10e-6, "1206", 50, 28.0, 0.20, 0.45),
    (1e-6, "0402", 10, 3.3, 0.60, 0.90)])
def test_mlcc_generic_curve_matches_review(c, pkg, rated, vdc, lo, hi):
    r = mlcc.c_eff(c, vdc, footprint=f"C_{pkg}", value="", rated_v=rated,
                   table=[])
    assert r["curve"] == "generic" and r["kind"] == "class2"
    assert lo < r["fraction"] < hi
    assert r["c_eff_low"] < r["c_eff"] < c


def test_mlcc_kinds_temperature_and_table():
    assert mlcc.classify("100pF", "C_0402")["kind"] == "class1"
    assert mlcc.classify("10uF X7R", "C_0805")["dielectric"] == "X7R"
    assert mlcc.classify("470uF", "CP_Elec_8x10")["kind"] == "electrolytic"
    assert mlcc.c_eff(470e-6, 20, footprint="CP_Elec_8x10")["c_eff"] == 470e-6
    assert mlcc.classify("1uF", "C_0603")["assumed"]
    hot = mlcc.c_eff(10e-6, 0, footprint="C_0805", text="X5R", temp_c=85,
                     table=[])
    assert hot["fraction"] == pytest.approx(0.85)
    row = {"match": "^GRM21BR61E226", "curve": [[0, 1.0], [5, 0.5],
                                                 [10, 0.3]], "source": "t"}
    r = mlcc.c_eff(22e-6, 7.5, footprint="C_0805", mpn="GRM21BR61E226ME44",
                   table=[row])
    assert r["fraction"] == pytest.approx(0.4) and r["curve"].startswith(
        "table")


# ------------------------------------------------------------------- soa

def test_soa_zth_and_hotswap_energy():
    row = soa.find("AO4485")
    assert row and not row["generic"]
    assert soa.zth(row, 1e-3) == pytest.approx(2.5)
    assert soa.zth(row, 1e-2) == pytest.approx(6.25)
    assert soa.zth(row, 0.25e-3) == pytest.approx(1.25)       # sqrt(t)
    assert soa.soa_power(row, 10e-3) == pytest.approx(20.0)
    ts, ps = soa.hotswap_profile(940e-6, 28, t_ramp=10e-3)
    res = soa.junction(row, ts, ps)
    assert res["energy_j"] == pytest.approx(0.5 * 940e-6 * 28 ** 2, rel=1e-3)
    assert soa.find("", "XYZ123", "Package_SO:SOIC-8")["generic"]
    assert soa.find("", "XYZ123", "") is None


@pytest.mark.parametrize("c,v,ramp,sev", [
    (940e-6, 28, 10e-3, "error"),     # POWER-2: core, 940 uF in ~10 ms
    (690e-6, 20, 5.75e-3, "warning"),  # POWER-4: Lite, marginal
    (940e-6, 28, 60e-3, None),        # the review's core fix: ~60 ms
    (690e-6, 20, 35e-3, None)])       # the review's Lite fix: ~28 ms 10-90
def test_soa_review_cases(c, v, ramp, sev):
    row = soa.find("AO4485")
    ts, ps = soa.hotswap_profile(c, v, t_ramp=ramp)
    got, _why = soa.judge(row, soa.junction(row, ts, ps))
    assert got == sev


def test_soa_check_cli(tmp_path):
    rc, rep = _cli("soa_check.py", "--fet", "AO4485", "--hotswap", "--c",
                   "940u", "--v", "28", "--t-ramp", "10m")
    assert rc == 1
    (v,) = rep["violations"]
    assert v["kind"] == "fet_soa" and v["severity"] == "error"
    csv = tmp_path / "p.csv"
    csv.write_text("t,vds,id\n0,20,0.1\n0.001,10,0.1\n0.002,0,0.1\n",
                   encoding="utf-8")
    rc, rep = _cli("soa_check.py", "--fet", "AO4485", "--csv", str(csv))
    assert rc == 0 and rep["result"]["energy_j"] == pytest.approx(0.002,
                                                                   rel=0.01)
    rc, rep = _cli("soa_check.py", "--fet", "AO4485", "--at", "10m")
    assert rep["soa_power_w"] == pytest.approx(20.0)


# -------------------------------------------------------------- pdsource

def test_pd_scenarios_are_well_formed():
    scs = pdsource.scenarios(20.0)
    names = [s["name"] for s in scs]
    assert names == ["attach", "step_0.5", "step_3", "step_30", "fw_on",
                     "hard_reset"]
    for sc in scs:
        for key in ("src", "fw", "pg", "discharge"):
            pts = pdsource._edges(sc[key])
            assert all(b[0] > a[0] for a, b in zip(pts, pts[1:])), (sc, key)
        assert sc["src"][-1][0] <= sc["tstop"]
    step = scs[3]
    t0, t1 = step["src"][-2][0], step["src"][-1][0]
    assert (20.0 - 5.0) / ((t1 - t0) * 1e3) == pytest.approx(30.0)
    lines = pdsource.source_lines("vbus", step)
    assert any(ln.startswith("DPD ") for ln in lines)   # cannot sink


# ------------------------------------------------------ check_power_path

def _board(tmp_path, body: str) -> Path:
    p = tmp_path / "b.kicad_pcb"
    p.write_text(f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 30 10) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
  (footprint "t:J" (at 2 5) (layer "F.Cu")
    (property "Reference" "J1" (at 0 0 0)) (property "Value" "USB-C" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 2 2) (layers "F.Cu") (net "VBUS")))
  (footprint "t:Q" (at 28 5) (layer "F.Cu")
    (property "Reference" "Q1" (at 0 0 0)) (property "Value" "AO4485" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 2 2) (layers "F.Cu") (net "VBUS")))
  (footprint "t:C" (at 15 8) (layer "F.Cu")
    (property "Reference" "C1" (at 0 0 0)) (property "Value" "10u" (at 0 0 0))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "VBUS")))
{body})
""", encoding="utf-8")
    return p


# J1 -> 0.25 mm F.Cu -> two vias -> 2 mm B.Cu -> two vias -> 3 mm F.Cu -> Q1
CHAIN = """  (segment (start 2 5) (end 10 5) (width 0.25) (layer "F.Cu") (net "VBUS"))
  (segment (start 2 5.6) (end 10 5.6) (width 0.25) (layer "F.Cu") (net "VBUS"))
  (via (at 10 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "VBUS"))
  (via (at 10 5.6) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "VBUS"))
  (segment (start 10 5) (end 20 5) (width 2) (layer "B.Cu") (net "VBUS"))
  (segment (start 10 5.6) (end 10 5) (width 2) (layer "B.Cu") (net "VBUS"))
  (via (at 20 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "VBUS"))
  (segment (start 20 5) (end 28 5) (width 3) (layer "F.Cu") (net "VBUS"))
"""


def test_power_path_bottleneck_is_the_min_cut(tmp_path):
    bg = geom.BoardGeom.from_file(_board(tmp_path, CHAIN))
    r = check_power_path.path_flow(bg, "VBUS", "J1", "Q1", 10, None, 0.02)
    one_via = check_power_path.via_amps(0.3, 0.02, 10)
    two_tracks = 2 * check_power_path.amps_for_width(0.25, 0.035, 10)
    # the two 0.25 mm tracks (~1 A) are narrower than one 0.3 mm via
    assert r["amps"] == pytest.approx(min(two_tracks, one_via), rel=1e-6)
    assert one_via == pytest.approx(1.06, abs=0.05)
    # amps_for_width inverts check_current's required width
    import check_current
    for i in (0.4, 1.0, 3.0, 8.0):
        w = check_current.required_width_mm(i, 10, 0.035)
        assert check_power_path.amps_for_width(w, 0.035, 10) == \
            pytest.approx(i, rel=1e-6)


def test_power_path_cli_judges_budget_and_paths(tmp_path):
    pcb = _board(tmp_path, CHAIN)
    cons = tmp_path / "constraints.json"
    cons.write_text(json.dumps({"power": [{"net": "VBUS", "current_a": 0.5}],
                                "power_paths": []}), encoding="utf-8")
    rc, rep = _cli("check_power_path.py", "--pcb", str(pcb),
                   "--constraints", str(cons))
    # the budget path Q1 -> J1 (a transistor is the likelier source; C1 is
    # not a power part) passes 0.5 A
    assert rc == 0, rep
    assert [(p["from"], p["to"]) for p in rep["paths"]] == [("Q1", "J1")]
    rc, rep = _cli("check_power_path.py", "--pcb", str(pcb),
                   "--path", "VBUS:J1:Q1:5")
    assert rc == 1
    (v,) = rep["violations"]
    assert v["kind"] == "path_capacity" and v["severity"] == "error"
    assert {t["width_mm"] for t in v["neck_tracks"]} == {0.25}


def _fp(ref, val, x, y, *pads):
    rows = "".join(f'    (pad "{n}" smd rect (at {dx} 0) (size 2 2) (layers "F.Cu") '
                   f'(net "{net}"))\n' for n, dx, net in pads)
    return (f'  (footprint "t:X" (at {x} {y}) (layer "F.Cu")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0)) '
            f'(property "Value" "{val}" (at 0 0 0))\n{rows}  )\n')


def _track(net, x0, x1, w):
    return (f'  (segment (start {x0} 5) (end {x1} 5) (width {w}) '
            f'(layer "F.Cu") (net "{net}"))\n')


def _series_board(tmp_path, extra="", neck=0.2):
    # J2 =wide= R1 (2m) =neck= L1 (the list only names the J2 -> R1 side)
    p = tmp_path / "s.kicad_pcb"
    p.write_text(f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 60 20) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{_fp("J2", "XT60", 4, 5, ("1", 0, "OUT"))}
{_fp("R1", "2m", 20, 5, ("1", -2, "OUT"), ("2", 2, "IL"))}
{_fp("L1", "4.7uH", 34, 5, ("1", -2, "IL"), ("2", 2, "SW"))}
{_track("OUT", 4, 18, 14)}{_track("IL", 22, 32, neck)}
{extra})
""", encoding="utf-8")
    return p


def _plan(pcb, paths=None, power=None):
    bg = geom.BoardGeom.from_file(pcb)
    cons = {"power_paths": paths or [{"net": "OUT", "from": "J2", "to": "R1",
                                      "current_a": 12.5}],
            "power": power or []}
    return bg, check_power_path.planned_paths(bg, cons, [], 30.0)


def test_declared_current_carries_on_through_a_series_part(tmp_path):
    """hc-power: "+12V from R104", and IL_A from L10 to R104 was 0.2 mm at 12.5 A."""
    pcb = _series_board(tmp_path)
    _, plan = _plan(pcb)
    hop = [p for p in plan if p["origin"].startswith("series")]
    assert [(p["net"], p["from"], p["to"], p["current_a"]) for p in hop] == [
        ("IL", "R1", "L1", 12.5)]
    assert not hop[0]["derived"]
    cons = pcb.parent / "c.json"
    cons.write_text(json.dumps({"power_paths": [
        {"net": "OUT", "from": "J2", "to": "R1", "current_a": 12.5, "dt_c": 30}]}))
    rc, rep = _cli("check_power_path.py", "--pcb", str(pcb), "--constraints", str(cons))
    assert rc == 1, rep
    (v,) = [v for v in rep["violations"] if v["net"] == "IL"]
    assert v["severity"] == "error" and {t["width_mm"] for t in v["neck_tracks"]} == {0.2}
    rc, rep = _cli("check_power_path.py", "--pcb", str(pcb), "--constraints", str(cons),
                   "--no-series")
    assert rc == 0, rep


def test_a_sense_tap_does_not_end_the_walk(tmp_path):
    tap = _fp("R2", "0R", 26, 12, ("1", -2, "IL"), ("2", 2, "IL_K")) \
        + _fp("U1", "INA240", 34, 12, ("1", 0, "IL_K"))
    _, plan = _plan(_series_board(tmp_path, tap))
    assert [(p["net"], p["to"]) for p in plan if p["origin"].startswith("series")] \
        == [("IL", "L1")]


def test_fan_out_stops_the_walk_and_a_twin_shares_the_current(tmp_path):
    fan = _fp("L2", "4.7uH", 26, 12, ("1", -2, "IL"), ("2", 2, "SW2"))
    _, plan = _plan(_series_board(tmp_path, fan))
    assert not [p for p in plan if p["origin"].startswith("series")]
    twin = _fp("R3", "2m", 20, 12, ("1", -2, "OUT"), ("2", 2, "IL"))
    _, plan = _plan(_series_board(tmp_path, twin))
    assert [(p["net"], p["current_a"]) for p in plan
            if p["origin"].startswith("series")] == [("IL", 6.25)]


def _past_r1(pcb, **power):
    bg = geom.BoardGeom.from_file(pcb)
    plan = check_power_path.planned_paths(
        bg, {"power": [{"net": "OUT", "current_a": 12.5, **power}]}, [], 30.0)
    assert [p for p in plan if p["net"] == "OUT"]
    return [p for p in plan if p["net"] == "IL"]


def test_a_rail_budget_carries_on_only_where_all_of_it_must(tmp_path):
    """A budget is the whole rail's, not what one branch passes."""
    # J2 is OUT's only other part: whatever comes in leaves through R1
    (p,) = _past_r1(_series_board(tmp_path))
    assert (p["from"], p["to"], p["current_a"]) == ("R1", "L1", 12.5)
    # a transistor on OUT takes an unknown share: nothing is known past R1
    assert not _past_r1(_series_board(
        tmp_path, _fp("Q5", "FET", 10, 14, ("1", 0, "OUT"))))
    # two parts past R1: the share of each is not known
    assert not _past_r1(_series_board(
        tmp_path, _fp("Q5", "FET", 28, 14, ("1", 0, "IL"))))


def _ic(ref, x, y, *pads):
    """An IC with named pins: (number, name, dx, net)."""
    out = _fp(ref, "IC", x, y, *[(n, dx, net) for n, _, dx, net in pads])
    for n, name, _, net in pads:
        old = f'(net "{net}")'
        i = out.index(old, out.index(f'(pad "{n}"'))
        out = out[:i] + old + f' (pinfunction "{name}")' + out[i + len(old):]
    return out


def _rail(tmp_path, *parts):
    p = tmp_path / "r.kicad_pcb"
    p.write_text("""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 90 40) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
""" + "\n".join(parts) + "\n)\n", encoding="utf-8")
    return geom.BoardGeom.from_file(p)


def test_an_efuse_output_before_its_shunt_is_judged(tmp_path):
    """The optics tester's EF_OUT nets: IN and OUT of the eFuse on one pin
    each, OUT on no list, 7.5 A through a 0.2 mm track and no finding."""
    bg = _rail(tmp_path,
               _fp("L1", "1uH", 4, 5, ("1", 0, "SW"), ("2", 3, "3V3")),
               _ic("U1", 20, 5, ("5", "IN", -2, "3V3"), ("6", "OUT", 2, "EF"),
                   ("1", "GND", 5, "GND")),
               _fp("R1", "2m", 40, 5, ("1", -2, "EF"), ("2", 2, "VSW")),
               # a current monitor across R1, and its bus-voltage pin
               _ic("U2", 40, 15, ("10", "VIN+", -4, "EF"),
                   ("9", "VIN-", 0, "VSW"), ("8", "VBUS", 4, "VSW")),
               _fp("J1", "CAGE", 60, 5, ("1", -2, "VSW"), ("2", 2, "VSW")))
    cons = {"power": [{"net": "3V3", "current_a": 9.0},
                      {"net": "VSW", "current_a": 7.5}]}
    left = []
    plan = check_power_path.planned_paths(bg, cons, [], 20.0, left=left)
    got = {(p["net"], p["from"], p["to"]): p["current_a"] for p in plan}
    assert got == {("3V3", "L1", "U1"): 7.5,      # not the rail's 9
                   ("VSW", "R1", "J1"): 7.5, ("EF", "R1", "U1"): 7.5}
    assert {(x["net"], x["ref"], x["why"]) for x in left} == {
        ("VSW", "U2", "sense tap")}
    # with no budget anywhere near it the net is named, not passed over
    assert check_power_path.unlisted_nets(bg, set())[0]["net"] == "3V3"


@pytest.mark.parametrize("extra,entry,want", [
    ({}, {}, 8 * 3.3 / (0.8 * 0.75 * 16)),        # the voltage as a maximum
    ({"min": 10}, {}, 8 * 3.3 / (0.8 * 10)),
    ({"min": 10}, {"loads": {"U1": 1.5}}, 1.5)])
def test_a_bucks_input_is_judged_at_its_own_draw(tmp_path, extra, entry, want):
    bg = _rail(tmp_path,
               _fp("Q1", "FET", 4, 5, ("1", 0, "12V"), ("2", 3, "RAW")),
               _ic("U1", 20, 5, ("2", "VIN", -2, "12V"), ("3", "VIN", 0, "12V"),
                   ("6", "SW", 3, "SW")),
               _fp("L1", "1uH", 40, 5, ("1", -2, "SW"), ("2", 2, "3V3")),
               _fp("J3", "FAN", 60, 5, ("1", 0, "12V")))
    cons = {"power": [{"net": "12V", "current_a": 6.5, **entry},
                      {"net": "SW", "current_a": 8}],
            "voltages": [{"net": "12V", "voltage": 16, **extra},
                         {"net": "3V3", "voltage": 3.3}]}
    plan = check_power_path.planned_paths(bg, cons, [], 20.0)
    got = {p["to"]: p for p in plan if p["net"] == "12V"}
    assert got["U1"]["current_a"] == pytest.approx(want)
    assert got["J3"]["current_a"] == 6.5 and got["J3"]["unbounded"]


def _shared_rail(tmp_path, trunk, branch=2.0, loads=None, amps=4.88, extra=""):
    """L1 = trunk = a fork, U1 and U2 one branch each: (rc, report)."""
    _rail(tmp_path,
          _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
          _fp("U1", "IC", 50, 5, ("1", 0, "3V3"), ("2", 3, "3V3")),
          _fp("U2", "IC", 30, 20, ("1", 0, "3V3"), ("2", 3, "3V3")),
          _track("3V3", 4, 30, trunk), _track("3V3", 30, 53, branch),
          _track("3V3", 30, 33, branch).replace("(end 33 5)", "(end 30 20)"),
          extra)
    cons = tmp_path / "c.json"
    cons.write_text(json.dumps({"power": [{
        "net": "3V3", "current_a": amps, "dt_c": 20,
        **({"loads": loads} if loads else {})}]}), encoding="utf-8")
    return _cli("check_power_path.py", "--pcb", str(tmp_path / "r.kicad_pcb"),
                "--constraints", str(cons))


def _amps(w, dt=20):
    return check_power_path.amps_for_width(w, 0.035, dt)


def test_loads_that_share_copper_are_judged_together(tmp_path):
    """Two 2.44 A loads, each fine alone, through one join that carries one of
    them: nothing was reported while each load was judged by itself."""
    both = {"U1": 2.44, "U2": 2.44}
    trunk = 1.0
    assert 2.44 < _amps(trunk) < 4.88 < _amps(4)
    rc, rep = _shared_rail(tmp_path, trunk, loads=both)
    assert rc == 1, rep
    (v,) = rep["violations"]
    assert v["kind"] == "path_shared" and v["severity"] == "error"
    assert v["loads"] == ["U1", "U2"] and v["current_a"] == 4.88
    assert v["amps"] == pytest.approx(_amps(trunk), rel=1e-3)
    assert {t["width_mm"] for t in v["neck_tracks"]} == {trunk}
    # wide enough for both, or a second trunk beside the first
    rc, rep = _shared_rail(tmp_path, 4, loads=both)
    assert rc == 0, rep["violations"]
    # the rail's budget is the most the two draw at once
    rc, rep = _shared_rail(tmp_path, trunk, loads=both, amps=2.45)
    assert rc == 0, rep["violations"]


def test_a_source_nothing_leaves_is_open(tmp_path):
    """U1's copper stops 5 mm short of a part the entry does not list, the
    only other one: that part was in no path, so nothing was said."""
    odd = _fp("X9", "LUG", 4, 5, ("1", 0, "3V3"))
    rc, got, rep = _entry(tmp_path, odd, source="U1",
                          copper=_track("3V3", 10, 53, 4))
    assert rc == 1 and got == [("path_open", ["U1"])]
    assert "no copper path from it to X9" in rep["violations"][0]["msg"]
    rc, got, _ = _entry(tmp_path, odd, source="U1",
                        copper=_track("3V3", 4, 53, 4))
    assert rc == 0 and got == []


def test_a_source_that_was_only_assumed_is_said_so(tmp_path):
    """A bead from another supply outranks the IC guess; where the IC does
    feed the rail, the message is how the reader finds out."""
    bead = _fp("FB1", "600R", 4, 5, ("1", 0, "3V3"), ("2", -3, "RAW"))
    plug = _fp("J9", "PWR", 4, 20, ("1", 0, "RAW"))
    rc, got, rep = _entry(tmp_path, bead, plug, loads={"U1": 3})
    assert rc == 1 and got == [("path_capacity", ["FB1", "U1"])]
    assert "FB1 was taken as the rail's source" in rep["violations"][0]["msg"]
    rc, got, rep = _entry(tmp_path, bead, plug, loads={"U1": 3}, source="FB1")
    assert rc == 1 and "was taken as" not in rep["violations"][0]["msg"]


def test_a_part_named_as_source_and_as_load_is_said_so(tmp_path):
    rc, _, rep = _entry(tmp_path, _fp("J1", "PWR", 4, 5, ("1", 0, "3V3")),
                        source="J1", loads={"U1": 3, "J1": 1})
    assert rc == 1
    assert [(x["ref"], "taken as the source" in x["why"])
            for x in rep["not_judged"]] == [("J1", True)]


def test_a_bead_listed_as_a_load_is_not_the_source(tmp_path):
    bead = _fp("FB1", "600R", 4, 5, ("1", 0, "3V3"), ("2", -3, "RAW"))
    plug = _fp("J9", "PWR", 4, 20, ("1", 0, "RAW"))
    jack = _fp("J1", "PWR", 20, 5, ("1", 0, "3V3"))
    _, got, _ = _entry(tmp_path, bead, plug, jack, loads={"FB1": 1, "U1": 3})
    assert got == [("path_capacity", ["J1", "U1"]),
                   ("path_capacity", ["FB1", "J1"])]


def test_a_bead_listed_as_a_load_is_not_assumed_the_source(tmp_path):
    """The bead takes 3V3 on to RAW, and nothing else here can feed 3V3."""
    bead = _fp("FB1", "600R", 4, 5, ("1", 0, "3V3"), ("2", -3, "RAW"))
    plug = _fp("J9", "PWR", 4, 20, ("1", 0, "RAW"))
    _, got, _ = _entry(tmp_path, bead, plug, loads={"FB1": 1, "U1": 3})
    assert "source_unknown" in [k for k, _r in got]
    _, got, _ = _entry(tmp_path, bead, plug, loads={"U1": 3})
    assert "source_unknown" not in [k for k, _r in got]


@pytest.mark.parametrize("over, fails", [(1.03, True), (0.99, False)])
def test_shared_copper_has_no_slack(tmp_path, over, fails):
    """A few percent short of what the loads draw together is short."""
    each = round(_amps(1.0) * over / 2, 3)
    rc, rep = _shared_rail(tmp_path, 1.0, loads={"U1": each, "U2": each})
    assert [v["kind"] for v in rep["violations"]] == \
        (["path_shared"] if fails else []), rep


def test_a_shared_neck_behind_a_tighter_single_load_is_found(tmp_path):
    """The rail's first min cut is not the only one: here all three loads'
    trunk is wide enough and two of them share a thin piece after it."""
    third = _fp("U3", "IC", 14, 20, ("1", 0, "3V3"), ("2", 3, "3V3")) + \
        _track("3V3", 14, 15, 2).replace("(end 15 5)", "(end 14 20)")
    neck = _track("3V3", 14, 30, 1.0)
    bg = _rail(tmp_path,
               _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
               _fp("U1", "IC", 50, 5, ("1", 0, "3V3"), ("2", 3, "3V3")),
               _fp("U2", "IC", 30, 20, ("1", 0, "3V3"), ("2", 3, "3V3")),
               _track("3V3", 4, 14, 3), neck, _track("3V3", 30, 53, 2),
               _track("3V3", 30, 33, 2).replace("(end 33 5)", "(end 30 20)"),
               third)
    group = {"net": "3V3", "sources": ["L1"], "rail_a": 9.0, "dt_c": 20.0,
             "loads": {"U1": 2.44, "U2": 2.44, "U3": 1.0}}
    (r,) = check_power_path.shared_flow(bg, group, None, 0.02)
    assert r["loads"] == ["U1", "U2"]
    # a trunk short of all three by less than the neck is short of its two
    group["loads"]["U3"] = _amps(3) - 2 * 2.44 + 0.5
    got = check_power_path.shared_flow(bg, group, None, 0.02)
    assert [r["loads"] for r in got] in (
        [["U1", "U2"], ["U1", "U2", "U3"]], [["U1", "U2", "U3"], ["U1", "U2"]],
        [["U1", "U2"]])
    # the graph it was lent is given back as it was
    graphs = {}
    first = check_power_path.shared_flow(bg, group, None, 0.02, graphs)
    assert check_power_path.shared_flow(bg, group, None, 0.02, graphs) == first


def test_a_loads_own_pads_do_not_join_copper(tmp_path):
    """U1 bridges two pieces of the net by its two pads; what U2 draws does
    not flow through U1."""
    bg = _rail(tmp_path,
               _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
               _fp("U1", "IC", 20, 5, ("1", 0, "3V3"), ("2", 8, "3V3")),
               _fp("U2", "IC", 50, 5, ("1", 0, "3V3")),
               _track("3V3", 4, 20, 3), _track("3V3", 28, 50, 3))
    group = {"net": "3V3", "sources": ["L1"], "rail_a": 9.0, "dt_c": 20.0,
             "loads": {"U1": 1.0, "U2": 1.0}}
    # U2 is open: path_flow says so, and there is nothing shared to report
    assert check_power_path.path_flow(bg, "3V3", "L1", "U2", 20, None,
                                      0.02)["amps"] == 0
    assert check_power_path.shared_flow(bg, group, None, 0.02) == []


def test_the_rails_total_is_judged_where_a_draw_is_unknown(tmp_path):
    """U1's draw is listed, U3's one supply pin's is not: the copper leaving
    the source still has to carry the rail."""
    u3 = _fp("U3", "IC", 40, 20, ("1", 0, "3V3")) + \
        _track("3V3", 40, 41, 0.3).replace("(end 41 5)", "(end 40 20)")
    loads = {"U1": 1.0, "U2": 1.0}
    rc, rep = _shared_rail(tmp_path, 1.0, loads=loads, extra=u3)
    assert rc == 1, rep
    (v,) = rep["violations"]
    assert v["kind"] == "path_shared" and v["current_a"] == 4.88
    assert "U3" in v["loads"] and "loads" in v["msg"]
    rc, rep = _shared_rail(tmp_path, 4, branch=3, loads=loads, extra=u3)
    assert rc == 0, rep["violations"]
    # every part's draw known: their sum is what the copper carries
    rc, rep = _shared_rail(tmp_path, 1.0, extra=u3,
                           loads={**loads, "U3": 0.1})
    assert rc == 0, rep["violations"]
    assert "U3" in {p["to"] for p in rep["paths"]}


@pytest.mark.parametrize("first", ["IC", "CONN"])
def test_a_one_pin_regulator_is_the_source_not_the_first_load(tmp_path, first):
    """An LDO feeds its rail through one VOUT pin; U1 takes it in on two pads
    (or J1 on one) and ranks ahead of it. The load stood as a second source,
    so 4.88 A through 0.15 mm came back clean."""
    a = _fp("U1", "IC", 50, 5, ("1", 0, "3V3"), ("2", 3, "3V3")) \
        if first == "IC" else _fp("J1", "HDR", 50, 5, ("1", 0, "3V3"))
    ref = "U1" if first == "IC" else "J1"
    bg = _rail(tmp_path,
               _ic("U9", 4, 5, ("1", "VOUT", 0, "3V3"),
                   ("2", "VIN", -3, "12V")), a,
               _fp("U2", "IC", 30, 20, ("1", 0, "3V3"), ("2", 3, "3V3")),
               _track("3V3", 4, 30, 0.15), _track("3V3", 30, 53, 2),
               _track("3V3", 30, 33, 2).replace("(end 33 5)", "(end 30 20)"))
    cons = {"power": [{"net": "3V3", "current_a": 4.88, "dt_c": 20,
                       "loads": {ref: 2.44, "U2": 2.44}}]}
    left, groups = [], []
    plan = check_power_path.planned_paths(bg, cons, [], 20.0, left=left,
                                          groups=groups)
    assert {(p["from"], p["to"]) for p in plan} == {("U9", ref), ("U9", "U2")}
    assert groups[0]["sources"] == ["U9"] and not left
    (r,) = check_power_path.shared_flow(bg, groups[0], None, 0.02)
    assert r["loads"] == sorted([ref, "U2"])
    assert r["amps"] == pytest.approx(_amps(0.15), rel=1e-3)


def test_a_source_that_is_only_a_guess_is_said(tmp_path):
    """No part on the rail is known to feed it: the first is taken, and the
    report says so."""
    bg = _rail(tmp_path,
               *[_fp(f"U{n}", "IC", x, 5, ("1", 0, "3V3"), ("2", 3, "3V3"))
                 for n, x in ((1, 4), (2, 30))])
    left = []
    check_power_path.planned_paths(
        bg, {"power": [{"net": "3V3", "current_a": 2}]}, [], 20.0, left=left)
    assert [(x["ref"], "known to feed" in x["why"]) for x in left] == [
        ("U1", True)]


THIN = _track("3V3", 4, 53, 0.3)       # 0.81 A at dT 20
LOAD = _fp("U1", "IC", 50, 5, ("1", 0, "3V3"), ("2", 3, "3V3"))


def _entry(tmp_path, *parts, amps=3.0, copper=THIN, **entry):
    """The CLI on parts at the thin end of a rail that U1 loads: its
    (kind, refs) findings at `amps`, and the report."""
    _rail(tmp_path, *parts, LOAD, copper)
    cons = tmp_path / "c.json"
    cons.write_text(json.dumps({"power": [{
        "net": "3V3", "current_a": amps, "dt_c": 20, **entry}]}),
        encoding="utf-8")
    rc, rep = _cli("check_power_path.py", "--pcb",
                   str(tmp_path / "r.kicad_pcb"), "--constraints", str(cons))
    return rc, [(v["kind"], sorted(v["refs"])) for v in rep["violations"]], rep


@pytest.mark.parametrize("ref", ["J1", "CN1", "P1", "USB1", "TB1", "CON1",
                                 "DC1", "BT1", "BAT1", "PS1"])
def test_every_kind_of_entry_part_is_a_source(tmp_path, ref):
    """A thin track out of a CN1 or a battery holder was judged from the load
    to nowhere: no path, no finding, exit 0."""
    rc, got, rep = _entry(tmp_path, _fp(ref, "PWR", 4, 5, ("1", 0, "3V3")))
    assert rc == 1 and got == [("path_capacity", sorted([ref, "U1"]))]
    assert rep["violations"][0]["amps"] == pytest.approx(_amps(0.3), rel=1e-3)
    assert "not_judged" not in rep


@pytest.mark.parametrize("ref,pads", [
    ("D1", (("1", 0, "3V3"), ("2", -3, "RAW"))),        # an OR-ing diode
    ("FB1", (("1", 0, "3V3"), ("2", -3, "RAW")))])      # an input bead
def test_a_diode_or_bead_from_a_supplied_net_is_a_source(tmp_path, ref, pads):
    part = _fp(ref, "X", 4, 5, *pads)
    plug = _fp("J1", "PWR", 4, 20, ("1", 0, "RAW"))
    rc, got, _ = _entry(tmp_path, part, plug)
    assert rc == 1 and got == [("path_capacity", sorted([ref, "U1"]))]
    # nothing is known to feed the far net: the rail has no known source
    rc, got, _ = _entry(tmp_path, part)
    assert rc == 1 and [k for k, _ in got] == ["source_unknown"]


def test_a_diode_whose_anode_is_on_the_rail_does_not_feed_it(tmp_path):
    rc, got, _ = _entry(
        tmp_path, _fp("D1", "SS54", 4, 5, ("2", 0, "3V3"), ("1", -3, "RAW")),
        _fp("J1", "PWR", 4, 20, ("1", 0, "RAW")))
    assert rc == 1 and [k for k, _ in got] == ["source_unknown"]


@pytest.mark.parametrize("source", ["X9", ["X9"]])
def test_a_named_source_is_the_source(tmp_path, source):
    """A part whose reference says nothing: refused until it is named, then
    judged from it."""
    odd = _fp("X9", "LUG", 4, 5, ("1", 0, "3V3"))
    rc, got, rep = _entry(tmp_path, odd)
    assert rc == 1 and got == [("source_unknown", ["U1"])]
    assert "\"source\"" in rep["violations"][0]["msg"]
    assert rep["violations"][0]["current_a"] == 3.0
    rc, got, rep = _entry(tmp_path, odd, source=source)
    assert rc == 1 and got == [("path_capacity", ["U1", "X9"])]


def test_a_named_source_that_is_not_on_the_net_is_an_error(tmp_path):
    bg = _rail(tmp_path, _fp("J1", "PWR", 4, 5, ("1", 0, "3V3")), LOAD, THIN)
    with pytest.raises(check_power_path.checklib.CheckError, match="J7"):
        check_power_path.planned_paths(bg, {"power": [
            {"net": "3V3", "current_a": 3, "source": "J7"}]}, [], 20.0)


def test_an_unknown_source_is_no_fault_where_any_route_would_do(tmp_path):
    """0.8 A through copper that carries 0.81 A wherever it comes in."""
    odd = _fp("X9", "LUG", 4, 5, ("1", 0, "3V3"))
    assert _entry(tmp_path, odd, amps=0.8)[:2] == (0, [])
    assert _entry(tmp_path, odd, amps=0.83)[0] == 1
    # one via too small for it is enough to need the source
    via = ('  (via (at 30 5) (size 0.4) (drill 0.2) (layers "F.Cu" "B.Cu") '
           '(net "3V3"))\n')
    wide = _track("3V3", 4, 53, 4)
    small = check_power_path.via_amps(0.2, 0.02, 20)
    assert _entry(tmp_path, odd, copper=wide + via, amps=small * 0.99)[0] == 0
    assert _entry(tmp_path, odd, copper=wide + via, amps=small * 1.01)[0] == 1


@pytest.mark.parametrize("load", ["J2", "PS1"])
@pytest.mark.parametrize("ref", ["D1", "FB1"])
def test_a_listed_load_is_not_the_source(tmp_path, ref, load):
    """3 A in through a diode and a thin track, a header and U1 as its loads:
    the header was taken as the source, so the thin track was not judged."""
    feed = [_fp(ref, "X", 4, 5, ("1", 0, "3V3"), ("2", -3, "RAW")),
            _fp("J1", "PWR", 4, 20, ("1", 0, "RAW"))]
    out = _fp(load, "OUT", 40, 5, ("1", 0, "3V3"))
    rc, got, rep = _entry(tmp_path, *feed, out,
                          loads={"U1": 2.0, load: 1.0})
    assert rc == 1 and ("path_capacity", sorted([ref, "U1"])) in got
    assert ("path_capacity", sorted([ref, load])) in got
    assert "not_judged" not in rep


def test_a_rail_of_loads_only_has_no_source(tmp_path):
    odd = _fp("X9", "LUG", 4, 5, ("1", 0, "3V3"))
    rc, got, rep = _entry(tmp_path, odd, loads={"U1": 3.0})
    assert rc == 1 and [k for k, _ in got] == ["source_unknown"]
    assert "in the entry's loads" in rep["not_judged"][0]["why"]


def test_a_rail_with_only_its_source_found_is_said(tmp_path):
    """The named source and nothing it feeds: a pass that judged no path."""
    cap = _fp("C9", "10u", 4, 5, ("1", 0, "3V3"))
    rc, got, rep = _entry(tmp_path, cap, source="U1")
    assert rc == 0 and got == [] and rep["paths"] == []
    assert "only the source was found" in rep["not_judged"][0]["why"]


def test_a_part_of_no_known_kind_still_loads_the_named_source(tmp_path):
    odd = _fp("X9", "LUG", 4, 5, ("1", 0, "3V3"))
    rc, got, rep = _entry(tmp_path, odd, source="U1")
    assert rc == 1 and got == [("path_shared", ["U1"])]
    assert "not_judged" not in rep


NAN, WHOLE = float("nan"), {"net": "3V3", "current_a": 3}


@pytest.mark.parametrize("power, says", [
    *[([{**WHOLE, "loads": x}], "loads must be")
      for x in (5, "U1", ["U1"], [], 0)],
    *[([{**WHOLE, "loads": {"U1": 3, "J2": x}}], "loads: J2")
      for x in ("1A", None, -1, [1], "nan", NAN, True)],
    # -3 A on a negative rail read as a placeholder: nothing was judged
    *[([{**WHOLE, "current_a": x}], "current_a")
      for x in (-3, "3A", "nan", "", [3], True, float("inf"))],
    *[([{**WHOLE, "dt_c": x}], "dt_c")
      for x in ("x", 0, -5, NAN, [20], True)],
    *[([{**WHOLE, "source": x}], "source")
      for x in (5, {"U1": 1}, ["U1", 5])],
    *[([{**WHOLE, "net": x}], "net") for x in (5, None, "")],
    ([{"current_a": 3}], "net"),
    ([WHOLE, "3V3"], "not an entry"), ([None], "not an entry"),
    (5, "must be a list"), (WHOLE, "must be a list")])
def test_a_power_entry_nobody_can_read_is_refused(tmp_path, power, says):
    """Each was passed over without a word, or ended in a raw TypeError: with
    J2's draw left out of the sum, the shared copper read as wide enough."""
    bg = _rail(tmp_path, _fp("J1", "PWR", 4, 5, ("1", 0, "3V3")), LOAD, THIN)
    with pytest.raises(check_power_path.checklib.CheckError, match=says):
        check_power_path.planned_paths(bg, {"power": power}, [], 20.0)


PATH = {"net": "3V3", "from": "J1", "to": "U1", "current_a": 3}


@pytest.mark.parametrize("paths, says", [
    *[([{**PATH, "current_a": x}], "current_a")
      for x in ("nan", -1, 0, "abc", None, True, [3], float("inf"))],
    *[([{**PATH, "dt_c": x}], "dt_c") for x in ("x", 0, -5, NAN, True)],
    *[([{**PATH, key: x}], key)
      for key in ("net", "from", "to") for x in (None, "", 5, ["U1"])],
    ([{"net": "3V3", "to": "U1", "current_a": 3}], "from"),
    ([PATH, "3V3"], "not a path"), (PATH, "must be a list"),
    ("3V3:J1:U1:3", "must be a list")])
def test_a_declared_path_nobody_can_read_is_refused(tmp_path, paths, says):
    """"nan" and -1 A passed over any copper; the rest were a raw KeyError."""
    bg = _rail(tmp_path, _fp("J1", "PWR", 4, 5, ("1", 0, "3V3")), LOAD, THIN)
    with pytest.raises(check_power_path.checklib.CheckError, match=says):
        check_power_path.planned_paths(bg, {"power_paths": paths}, [], 20.0)


@pytest.mark.parametrize("amps", ["nan", "-1", "0", "abc", ""])
def test_a_path_argument_without_a_current_is_refused(tmp_path, amps):
    bg = _rail(tmp_path, _fp("J1", "PWR", 4, 5, ("1", 0, "3V3")), LOAD, THIN)
    with pytest.raises(check_power_path.checklib.CheckError, match="--path"):
        check_power_path.planned_paths(bg, {}, [f"3V3:J1:U1:{amps}"], 20.0)


@pytest.mark.parametrize("path", [
    {}, {"current_a": "3"}, {"dt_c": None}, {"dt_c": "20"}])
def test_a_readable_way_to_write_a_path_is_judged(tmp_path, path):
    bg = _rail(tmp_path, _fp("J1", "PWR", 4, 5, ("1", 0, "3V3")), LOAD, THIN)
    got, = check_power_path.planned_paths(
        bg, {"power_paths": [{**PATH, **path}]}, [], 20.0)
    assert (got["current_a"], got["dt_c"]) == (3, 20)


@pytest.mark.parametrize("entry, says", [
    ({"net": "3V8", "current_a": 3}, "no such net"),
    ({"net": "3V3", "loads": {"U1": 3}}, "no current_a"),
    ({"net": "3V3", "current_a": 0, "loads": {"U1": 3}}, "no current_a")])
def test_an_entry_that_judges_nothing_says_so(tmp_path, entry, says):
    bg = _rail(tmp_path, _fp("J1", "PWR", 4, 5, ("1", 0, "3V3")), LOAD, THIN)
    left = []
    assert check_power_path.planned_paths(
        bg, {"power": [entry]}, [], 20.0, left=left) == []
    assert [e["net"] for e in left] == [entry["net"]]
    assert says in left[0]["why"]


@pytest.mark.parametrize("entry", [
    {"net": "3V3"}, {"net": "3V3", "current_a": None},
    {"net": "3V3", "current_a": 0}, {"net": "3V3", "current_a": "0"}])
def test_an_entry_not_filled_in_yet_is_left_alone(tmp_path, entry):
    bg = _rail(tmp_path, _fp("J1", "PWR", 4, 5, ("1", 0, "3V3")), LOAD, THIN)
    assert check_power_path.planned_paths(bg, {"power": [entry]}, [], 20) == []


@pytest.mark.parametrize("entry", [
    {"current_a": "3"}, {"dt_c": None}, {"dt_c": "20"}, {"loads": None},
    {"loads": {"U1": "3"}}, {"source": None}])
def test_a_readable_way_to_write_an_entry_is_judged(tmp_path, entry):
    rc, got, _ = _entry(tmp_path, _fp("J1", "PWR", 4, 5, ("1", 0, "3V3")),
                        **entry)
    assert rc == 1 and got == [("path_capacity", ["J1", "U1"])]


@pytest.mark.parametrize("tracks,width", [
    ([(4, 50, 5, .3), (4, 50, 5, .3)], .3),           # the same track twice
    ([(4, 30, 5, .3), (20, 50, 5, .3)], .3),          # halves that overlap
    ([(4, 30, 5, .3), (20, 50, 5.2, .3)], .3),        # and beside each other
    ([(4, 50, 5, .3), (4, 50, 5.2, .3)], .5),         # 0.1 mm in common
    ([(4, 50, 5, .3), (4, 50, 5.1, .3)], .4),         # 0.2 mm in common
    ([(4, 50, 5, .3), (4, 50, 5.2, .3), (4, 50, 4.8, .3)], .7),
    ([(4, 50, 5, 1), (4, 50, 5.1, .3)], 1),           # one inside the other
    # a 0.3 mm neck with a 0.8 mm track laid over it
    ([(4, 20, 5, 1), (20, 30, 5, .3), (30, 50, 5, 1), (15, 35, 5, .8)], .8)])
def test_tracks_over_one_another_are_one_piece_of_copper(tmp_path, tracks,
                                                         width):
    """Two 0.3 mm tracks in the same place read as 0.6 mm of copper."""
    bg = _rail(tmp_path,
               _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
               _fp("U1", "IC", 50, 5, ("1", 0, "3V3")),
               *[_track("3V3", a, b, w).replace(" 5)", f" {y})")
                 for a, b, y, w in tracks])
    got = check_power_path.path_flow(bg, "3V3", "L1", "U1", 20, None, .02)
    assert got["amps"] == pytest.approx(_amps(width), rel=1e-3)


@pytest.mark.parametrize("step", [2, 0.4, 0.25, 0.1])
@pytest.mark.parametrize("times", [1, 2])
@pytest.mark.parametrize("width", [0.3, 0.5])
def test_a_track_in_short_steps_is_no_wider(tmp_path, step, times, width):
    """0.3 mm in 0.1 mm steps read as 7.5 A of copper: each piece overlaps the
    next few, and every overlap counted as another way through."""
    n = round(20 / step)
    steps = [_track("3V3", round(15 + i * step, 4),
                    round(15 + (i + 1) * step, 4), width) for i in range(n)]
    bg = _rail(tmp_path,
               _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
               _fp("U1", "IC", 50, 5, ("1", 0, "3V3")),
               _track("3V3", 4, 15, 4), _track("3V3", 35, 50, 4),
               *steps * times)
    got = check_power_path.path_flow(bg, "3V3", "L1", "U1", 20, None, .02)
    assert got["amps"] == pytest.approx(_amps(width), rel=1e-3)


def _between_pads(tmp_path, *tracks):
    """Amps from L1 at 4 mm to U1 at 50 mm along `tracks`."""
    bg = _rail(tmp_path,
               _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
               _fp("U1", "IC", 50, 5, ("1", 0, "3V3")), *tracks)
    return check_power_path.path_flow(
        bg, "3V3", "L1", "U1", 20, None, .02)["amps"]


@pytest.mark.parametrize("width, long, pitch", [
    (.3, .4, .2), (1, 1, .5), (2, 1, .25), (.3, .08, .04)])
def test_pieces_that_cover_half_the_next_are_one_track(tmp_path, width, long,
                                                       pitch):
    """Each piece reaches past the next one's start, so two lie side by side
    everywhere: 1 mm of copper read as 2 mm."""
    n = round((46 - long) / pitch) + 1
    pieces = [_track("3V3", round(4 + i * pitch, 4),
                     round(4 + i * pitch + long, 4), width)
              for i in range(n)]
    assert _between_pads(tmp_path, *pieces) == pytest.approx(_amps(width),
                                                             rel=1e-3)


@pytest.mark.parametrize("gap", [.4, 2])
def test_a_gap_between_pieces_of_a_line_stays_a_gap(tmp_path, gap):
    assert _between_pads(tmp_path, _track("3V3", 4, 24, .3),
                         _track("3V3", 24 + gap, 50, .3)) == 0


def test_two_pieces_that_meet_in_a_pour_still_feed_it(tmp_path):
    """Read as one track from 4 to 50 mm, neither end is in the pour."""
    pour = """  (zone (net "3V3") (layer "F.Cu")
    (polygon (pts (xy 20 4) (xy 30 4) (xy 30 14) (xy 20 14)))
    (filled_polygon (layer "F.Cu")
      (pts (xy 20 4) (xy 30 4) (xy 30 14) (xy 20 14))))
"""
    bg = _rail(tmp_path,
               _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
               _fp("U1", "IC", 25, 12, ("1", 0, "3V3")), pour,
               _track("3V3", 4, 25, .3), _track("3V3", 25, 50, .3))
    got = check_power_path.path_flow(bg, "3V3", "L1", "U1", 20, None, .02)
    assert got["amps"] == pytest.approx(_amps(.3), rel=1e-3)


def _arc(a, b, w, back=False):
    """The part from `a` to `b` degrees of a quarter turn of 10 mm radius,
    from (14, 5) heading right to (24, 15) heading down."""
    at = [(round(14 + 10 * math.sin(math.radians(d)), 6),
           round(15 - 10 * math.cos(math.radians(d)), 6))
          for d in (a, (a + b) / 2, b)]
    (x0, y0), (x1, y1), (x2, y2) = at[::-1] if back else at
    return (f'  (arc (start {x0} {y0}) (mid {x1} {y1}) (end {x2} {y2}) '
            f'(width {w}) (layer "F.Cu") (net "3V3"))\n')


@pytest.mark.parametrize("arcs, width", [
    ([(0, 90, .3)], .3),
    ([(0, 45, .3), (45, 90, .3)], .3),
    ([(0, 90, .3), (0, 90, .3)], .3),
    ([(0, 90, .3), (0, 90, .3, True)], .3),               # from either end
    ([(0, 90, .3), (0, 45, .3), (45, 90, .3)], .3),       # and as two halves
    ([(0, 30, .3), (30, 90, .3, True), (0, 90, .3)], .3),
    ([(0, 30, .3), (0, 90, .3)], .3),                     # and as its start
    ([(0, 45, .8), (0, 90, .3), (45, 90, .8)], .8),       # two wide halves
    ([(0, 90, .3), (0, 90, .8)], .8),                     # the widest counts
    ([(0, 90, .8, True), (0, 90, .3)], .8),
    ([(0, 90, .3), (0, 45, .8)], .3)])                    # a wide half only
def test_a_rounded_corner_carries_what_its_width_does(tmp_path, arcs, width):
    """An arc stopped the check with a TypeError; one arc drawn from both ends
    read as two."""
    bg = _rail(tmp_path,
               _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
               _fp("U1", "IC", 24, 25, ("1", 0, "3V3")),
               _seg(4, 5, 14, 5, 2), _seg(24, 15, 24, 25, 2),
               *[_arc(*a) for a in arcs])
    got = check_power_path.path_flow(bg, "3V3", "L1", "U1", 20, None, .02)
    assert got["amps"] == pytest.approx(_amps(width), rel=1e-3)


def test_two_arcs_side_by_side_are_two_tracks(tmp_path):
    other = _arc(0, 90, .3).replace("(start 14.0 5.0)", "(start 14 6)") \
        .replace("(end 24.0 15.0)", "(end 23 15)") \
        .replace("(mid 21.071068 7.928932)", "(mid 20.363961 8.636039)")
    assert other.count("14 6)") == other.count("23 15)") == 1
    assert "20.363961" in other
    bg = _rail(tmp_path,
               _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
               _fp("U1", "IC", 24, 25, ("1", 0, "3V3")),
               _seg(4, 5, 14, 5, 3), _seg(24, 15, 24, 25, 3),
               _arc(0, 90, .3), other)
    got = check_power_path.path_flow(bg, "3V3", "L1", "U1", 20, None, .02)
    assert got["amps"] == pytest.approx(2 * _amps(.3), rel=1e-3)


def test_one_arc_on_two_layers_is_two_tracks(tmp_path):
    back = _arc(0, 90, .3).replace("F.Cu", "B.Cu")
    vias = "".join(f'  (via (at {x} {y}) (size 2) (drill 1) '
                   '(layers "F.Cu" "B.Cu") (net "3V3"))\n'
                   for x, y in ((14, 5), (24, 15)))
    bg = _rail(tmp_path,
               _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
               _fp("U1", "IC", 24, 25, ("1", 0, "3V3")),
               _seg(4, 5, 14, 5, 3), _seg(24, 15, 24, 25, 3),
               _arc(0, 90, .3), back, vias)
    got = check_power_path.path_flow(bg, "3V3", "L1", "U1", 20, None, .02)
    assert got["amps"] == pytest.approx(2 * _amps(.3), rel=1e-3)


def _seg(x0, y0, x1, y1, w):
    return (f'  (segment (start {x0} {y0}) (end {x1} {y1}) (width {w}) '
            '(layer "F.Cu") (net "3V3"))\n')


@pytest.mark.parametrize("off, lap", [(.4, .1), (.65, .2), (.65, .8), (.8, .4)])
def test_two_ends_lapped_side_by_side_carry_the_track(tmp_path, off, lap):
    """Two 1 mm tracks, the next starting beside the last one's end: the
    copper is never narrower than 1 mm. Lapped .8 mm it read as open."""
    bg = _rail(tmp_path,
               _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
               _fp("U1", "IC", 40, 5 + off, ("1", 0, "3V3")),
               _seg(4, 5, 20, 5, 1), _seg(20 - lap, 5 + off, 40, 5 + off, 1))
    got = check_power_path.path_flow(bg, "3V3", "L1", "U1", 20, None, .02)
    assert got["amps"] == pytest.approx(_amps(1), rel=1e-3)


# two 2 mm tracks whose round ends overlap 1.323 mm wide, 1.5 mm apart
GRAZING = (_track("3V3", 4, 20, 2), _track("3V3", 21.5, 50, 2))


def test_a_thin_track_across_an_overlap_does_not_replace_it(tmp_path):
    got = _between_pads(tmp_path, *GRAZING, _track("3V3", 20, 21.5, .2))
    assert got > _amps(1.3)


def test_a_way_round_an_overlap_does_not_replace_it(tmp_path):
    round_it = (_seg(20, 5, 20, 25, 1.4), _seg(20, 25, 21.5, 25, 1.4),
                _seg(21.5, 25, 21.5, 5, 1.4))
    assert _between_pads(tmp_path, *GRAZING) < _amps(1.4)
    assert _between_pads(tmp_path, *GRAZING, *round_it) == pytest.approx(
        _amps(2), rel=1e-3)


def test_two_tracks_in_a_narrow_v_are_not_two_widths_at_its_tip(tmp_path):
    """At L1's pad edge the two 0.25 mm tracks cover about 0.33 mm."""
    bg = _rail(tmp_path,
               _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
               _fp("U1", "IC", 12, 5.3, ("1", 0, "3V3")),
               _seg(4, 5, 12, 5, .25), _seg(4, 5, 12, 5.6, .25))
    got = check_power_path.path_flow(bg, "3V3", "L1", "U1", 20, None, .02)
    assert _amps(.25) < got["amps"] < 1.5 * _amps(.25)


@pytest.mark.parametrize("piece", [99, .5, .3, .15])
def test_two_crossing_ways_read_the_same_in_short_pieces(tmp_path, piece):
    """Cut into 0.15 mm pieces, these two crossing ways lost 70 % of their
    copper: the stretch they share was joined on one of them only."""
    ways = [(3.8, 4.67, 6.54, 6.74, 3), (6.54, 6.74, 7.3, 2.5, .3),
            (7.3, 2.5, 8.18, 4.95, .3), (8.18, 4.95, 11.88, 4.27, .3),
            (4.38, 4.79, 6.22, 5.68, .8), (6.22, 5.68, 11.84, 5.47, .8)]
    parts = []
    for x0, y0, x1, y1, w in ways:
        n = max(1, round(((x1 - x0) ** 2 + (y1 - y0) ** 2) ** .5 / piece))
        at = [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n)
              for i in range(n + 1)]
        parts += [_seg(*a, *b, w) for a, b in zip(at, at[1:])]
    bg = _rail(tmp_path, _fp("J1", "PWR", 4, 5, ("1", 0, "3V3")),
               _fp("U1", "IC", 12, 5, ("1", 0, "3V3")), *parts)
    got = check_power_path.path_flow(bg, "3V3", "J1", "U1", 20, None, .02)
    assert got["amps"] == pytest.approx(2.849, rel=1e-3)


def test_two_tracks_that_never_touch_are_open(tmp_path):
    """0.1 mm apart along 26 mm, one from the source and one to the load. The
    wide track widens the search for neighbours past the gap."""
    bg = _rail(tmp_path,
               _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
               _fp("U1", "IC", 50, 5.4, ("1", 0, "3V3")),
               _seg(4, 5, 4, 30, 3),
               _seg(4, 5, 40, 5, .3), _seg(14, 5.4, 50, 5.4, .3))
    got = check_power_path.path_flow(bg, "3V3", "L1", "U1", 20, None, .02)
    assert got["amps"] == 0


def test_tracks_side_by_side_still_add_up(tmp_path):
    bg = _rail(tmp_path,
               _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
               _fp("U1", "IC", 50, 5, ("1", 0, "3V3")),
               _track("3V3", 4, 50, .3),
               _track("3V3", 4, 50, .3).replace(" 5)", " 5.4)"))
    got = check_power_path.path_flow(bg, "3V3", "L1", "U1", 20, None, .02)
    assert got["amps"] == pytest.approx(2 * _amps(.3), rel=1e-3)


def test_a_second_source_shares_the_load(tmp_path):
    """Two phases feed one rail: both inductors are found as its sources."""
    ph2 = _fp("L2", "1uH", 50, 30, ("1", 0, "3V3"), ("2", -3, "SW2"))
    bg = _rail(tmp_path, _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"),
                             ("2", -3, "SW1")), ph2,
               *[_ic(f"U{n}", 4, y, ("1", "SW", 0, f"SW{n - 8}"),
                     ("2", "VIN", 3, "12V"))
                 for n, y in ((9, 30), (10, 36))])
    assert check_power_path.feeders(bg, "3V3", []) == {"L1", "L2"}


def test_two_track_ends_that_graze_carry_the_overlap(tmp_path):
    """Two 3 mm tracks whose round ends overlap by 0.2 mm read as one 3 mm
    track: 0.2 mm apart from touching nothing, and 7 A on paper."""
    def amps(gap, w=3.0):
        bg = _rail(tmp_path,
                   _fp("L1", "1uH", 4, 5, ("1", 0, "3V3"), ("2", -3, "SW")),
                   _fp("U1", "IC", 50, 5, ("1", 0, "3V3")),
                   _track("3V3", 4, 20, w), _track("3V3", 20 + gap, 50, w))
        return check_power_path.path_flow(bg, "3V3", "L1", "U1", 20, None, .02)

    whole = amps(0)
    assert whole["amps"] == pytest.approx(_amps(3), rel=1e-3)
    graze = amps(2.8)
    wide = 2 * (1.5 ** 2 - 1.4 ** 2) ** 0.5
    assert graze["amps"] == pytest.approx(_amps(wide), rel=1e-3)
    (neck,) = graze["neck_tracks"]
    assert neck["overlaps_track"] and neck["width_mm"] == round(wide, 3)
    # a gap a rounding error wide is not a neck
    assert amps(0.02)["amps"] == whole["amps"]
    # not touching at all
    assert amps(3.2)["amps"] == 0


def test_overlap_width_of_two_round_ends():
    f = check_power_path.overlap_width
    assert f(1, 1, 0) == 2 and f(1, 1, 2) == 0 and f(1, 1, 3) == 0
    assert f(1, 1, 1) == pytest.approx(3 ** 0.5)
    assert f(2, 0.5, 1.9) == 1.0             # the small end is in the big one
    assert 0 < f(2, 0.5, 2.3) < 1.0


def test_ground_is_left_to_check_current(tmp_path):
    bg = _rail(tmp_path, _fp("J1", "IN", 4, 5, ("1", 0, "GND")),
               _fp("Q1", "FET", 20, 5, ("1", 0, "GND")))
    left = []
    assert not check_power_path.planned_paths(
        bg, {"power": [{"net": "GND", "current_a": 8}]}, [], 20.0, left=left)
    assert left[0]["net"] == "GND"


def test_a_wide_track_end_over_a_pad_joins_it_through_the_overlap(tmp_path):
    """A 4 mm track ending 1.7 mm short of a pad's edge covers it: read as
    open on the optics tester (L201, F101), three false errors."""
    def amps(end, w):
        bg = geom.BoardGeom.from_file(_board(tmp_path, f"""  (segment (start 2 5)
    (end {end} 5) (width {w}) (layer "F.Cu") (net "VBUS"))\n"""))
        # Q1's pad is 27..29 x 4..6
        return check_power_path.path_flow(bg, "VBUS", "J1", "Q1", 10, None,
                                          0.02)
    inside = check_power_path.amps_for_width(4, 0.035, 10)
    assert amps(28, 4)["amps"] == pytest.approx(inside, rel=1e-3)
    r = amps(25.3, 4)
    assert 0 < r["amps"] < inside
    (neck,) = r["neck_tracks"]
    assert neck["overlaps_pad"] == "Q1.1" and 1.5 < neck["width_mm"] <= 2.6
    assert amps(24.9, 4)["amps"] == 0.0          # 0.1 mm of air


def test_power_path_via_on_a_tracks_body_joins_it(tmp_path):
    # J1 -> F.Cu A -> two vias on A's and B's bodies -> B.Cu B -> one via
    # on B's and C's bodies, off their centrelines -> F.Cu C -> Q1;
    # no via sits at a track's end
    body = """  (segment (start 2 5) (end 14 5) (width 2) (layer "F.Cu") (net "VBUS"))
  (segment (start 10 5) (end 20 5) (width 2) (layer "B.Cu") (net "VBUS"))
  (segment (start 17 5) (end 28 5) (width 2) (layer "F.Cu") (net "VBUS"))
  (via (at 12 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "VBUS"))
  (via (at 13 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "VBUS"))
  (via (at 18 5.6) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "VBUS"))
"""
    bg = geom.BoardGeom.from_file(_board(tmp_path, body))
    r = check_power_path.path_flow(bg, "VBUS", "J1", "Q1", 10, 0.5, 0.02)
    assert r["amps"] == pytest.approx(0.5)  # the lone via is the cut; the pair adds up
    assert [v["at"] for v in r["neck_vias"]] == [[18, 5.6]]
    # a via whose pad only grazes a track's edge is not joined to it
    grazing = body.replace("(at 18 5.6)", "(at 18 6.2)")
    bg = geom.BoardGeom.from_file(_board(tmp_path, grazing))
    r = check_power_path.path_flow(bg, "VBUS", "J1", "Q1", 10, 0.5, 0.02)
    assert r["amps"] == 0.0


def test_power_path_stacked_vias_join_with_no_track_between(tmp_path):
    """hdi-bga: each BGA ball drops through a microvia, a buried via and a
    second microvia at one spot; every ball read as open."""
    body = """  (via micro (at 2 5) (size 0.3) (drill 0.1) (layers "F.Cu" "In1.Cu") (net "VBUS"))
  (via blind (at {x} 5) (size 0.4) (drill 0.2) (layers "In1.Cu" "B.Cu") (net "VBUS"))
  (segment (start {x} 5) (end 27 5) (width 2) (layer "B.Cu") (net "VBUS"))
  (via (at 27 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "VBUS"))
"""

    def amps(x):
        pcb = _board(tmp_path, body.format(x=x))
        pcb.write_text(pcb.read_text().replace(
            '(2 "B.Cu" signal)', '(4 "In1.Cu" signal) (2 "B.Cu" signal)'))
        bg = geom.BoardGeom.from_file(pcb)
        return check_power_path.path_flow(bg, "VBUS", "J1", "Q1", 10, 0.5,
                                          0.02)["amps"]
    assert amps(2) == pytest.approx(0.5)     # stacked: each via carries it once
    assert amps(2.15) == pytest.approx(0.5)  # off centre, still in the pad
    assert amps(2.34) == 0.0                 # the pads only graze


def test_power_path_track_through_a_pad_joins_it(tmp_path):
    """#785, hc-power: +5V_AUX L1 -> D2 read as open, the F.Cu track running
    through D2's pad 2 with both ends outside it."""
    # J1 -> F.Cu dogleg -> a track through C1's pad (14.5..15.5, 7.5..8.5),
    # neither of its ends in the pad
    lead = '  (segment (start 2 5) (end 10 {y}) (width 0.5) (layer "F.Cu") (net "VBUS"))\n'
    run = '  (segment (start 10 {y}) (end 20 {y}) (width 0.5) (layer "F.Cu") (net "VBUS"))\n'
    through = (lead + run).format(y=8)
    bg = geom.BoardGeom.from_file(_board(tmp_path, through))
    r = check_power_path.path_flow(bg, "VBUS", "J1", "C1", 10, None, 0.02)
    assert r["amps"] == pytest.approx(
        check_power_path.amps_for_width(0.5, 0.035, 10), rel=1e-6)
    rc, rep = _cli("check_power_path.py", "--pcb", str(_board(tmp_path, through)),
                   "--path", "VBUS:J1:C1:0.5")
    assert rc == 0, rep
    assert not [v for v in rep["violations"] if v["kind"] == "path_open"]
    # the quiet twin: the same track run beside the pad, its copper clear
    # of it, is still open
    beside = (lead + run).format(y=9.2)
    rc, rep = _cli("check_power_path.py", "--pcb", str(_board(tmp_path, beside)),
                   "--path", "VBUS:J1:C1:0.5")
    assert rc == 1
    assert [v["kind"] for v in rep["violations"]] == ["path_open"]
    # and one whose copper only grazes the pad's edge is not joined either,
    # as for a via
    grazing = (lead + run).format(y=8.6)
    bg = geom.BoardGeom.from_file(_board(tmp_path, grazing))
    r = check_power_path.path_flow(bg, "VBUS", "J1", "C1", 10, None, 0.02)
    assert r["amps"] == 0.0


def test_power_path_track_through_a_pour_joins_it(tmp_path):
    """PCB-0007-A: /SW L202 -> Q201 read as open, the drain tracks running
    through the /SW pour with both ends outside it."""
    # J1 -> a pour (x 4..6, y 4..9) crossed by a track that ends at C1
    body = '''  (segment (start 2 5) (end 5 5) (width 1) (layer "F.Cu") (net "VBUS"))
  (segment (start {x} 8) (end 15 8) (width 0.5) (layer "F.Cu") (net "VBUS"))
  (zone (net "VBUS") (layer "{layer}")
    (polygon (pts (xy 4 4) (xy 6 4) (xy 6 9) (xy 4 9)))
    (filled_polygon (layer "{layer}") (pts (xy 4 4) (xy 6 4) (xy 6 9) (xy 4 9))))
'''

    def amps(x, layer="F.Cu"):
        bg = geom.BoardGeom.from_file(
            _board(tmp_path, body.format(x=x, layer=layer)))
        return check_power_path.path_flow(
            bg, "VBUS", "J1", "C1", 10, None, 0.02)["amps"]

    full = pytest.approx(
        check_power_path.amps_for_width(0.5, 0.035, 10), rel=1e-6)
    assert amps(5) == full      # an end in the pour
    assert amps(2) == full      # it runs through, neither end in the pour
    assert amps(6.5) == 0.0     # quiet twin: it stops short of the pour
    assert amps(2, "B.Cu") == 0.0   # and a pour on another layer


def test_power_path_vias_and_overlapping_pours(tmp_path):
    # J1 -> F.Cu pour -> 1 via -> two overlapping B.Cu pours -> via -> Q1
    body = """  (zone (net "VBUS") (layer "F.Cu")
    (polygon (pts (xy 1 4) (xy 8 4) (xy 8 6) (xy 1 6)))
    (filled_polygon (layer "F.Cu") (pts (xy 1 4) (xy 8 4) (xy 8 6) (xy 1 6))))
  (zone (net "VBUS") (layer "B.Cu")
    (polygon (pts (xy 6 4) (xy 16 4) (xy 16 6) (xy 6 6)))
    (filled_polygon (layer "B.Cu") (pts (xy 6 4) (xy 16 4) (xy 16 6) (xy 6 6))))
  (zone (net "VBUS") (layer "B.Cu")
    (polygon (pts (xy 15 4) (xy 25 4) (xy 25 6) (xy 15 6)))
    (filled_polygon (layer "B.Cu") (pts (xy 15 4) (xy 25 4) (xy 25 6) (xy 15 6))))
  (via (at 7 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "VBUS"))
  (via (at 24 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "VBUS"))
  (segment (start 24 5) (end 28 5) (width 3) (layer "F.Cu") (net "VBUS"))
"""
    bg = geom.BoardGeom.from_file(_board(tmp_path, body))
    r = check_power_path.path_flow(bg, "VBUS", "J1", "Q1", 10, 2.0, 0.02)
    assert r["amps"] == pytest.approx(2.0)          # one via per transition
    assert len(r["neck_vias"]) == 1
    r = check_power_path.path_flow(bg, "VBUS", "J1", "C1", 10, 2.0, 0.02)
    assert r["amps"] == 0.0                         # C1's pad is off the pours


# ------------------------------------------------------------ sim_inrush

def write_net(path: Path, board) -> Path:
    comps, nets = [], {}
    for ref, value, fp, pins in board:
        comps.append(f'(comp (ref "{ref}") (value "{value}") '
                     f'(footprint "{fp}"))')
        for pin, (net, fn) in pins.items():
            nets.setdefault(net, []).append(
                f'(node (ref "{ref}") (pin "{pin}") (pinfunction "{fn}") '
                f'(pintype "passive"))')
    body = "\n".join(f'(net (code "{i}") (name "{n}") {" ".join(nd)})'
                     for i, (n, nd) in enumerate(sorted(nets.items()), 1))
    path.write_text(f'(export (version "E") (components {" ".join(comps)}) '
                    f'(nets {body}))\n', encoding="utf-8")
    return path


# The Lite PVDD switch as built (POWER-3/4): AO4485 with its gate pulled to
# VBUS by 100k, a 100n Miller cap gate -> PVDD (through 1k), firmware
# pulling the gate down through 47k and an NPN, 470u + 220u of bulk.
LITE_SWITCH = [
    ("J1", "USB-C", "USB_C_Receptacle", {"1": ("VBUS", "VBUS"),
                                         "2": ("GND", "GND")}),
    ("C1", "10uF 50V X5R", "C_1206_3216Metric", {"1": ("VBUS", ""),
                                                 "2": ("GND", "")}),
    ("Q1", "AO4485", "SOIC-8", {"1": ("VBUS", "S"), "2": ("/PSW_G", "G"),
                                "3": ("PVDD", "D")}),
    ("R5", "100k", "R_0402", {"1": ("VBUS", ""), "2": ("/PSW_G", "")}),
    ("R15", "1k", "R_0402", {"1": ("/PSW_G", ""), "2": ("/MIL", "")}),
    ("C2", "100nF 50V X7R", "C_0603", {"1": ("/MIL", ""), "2": ("PVDD", "")}),
    ("R6", "47k", "R_0402", {"1": ("/PSW_G", ""), "2": ("/PULL", "")}),
    ("Q4", "MMBT3904", "SOT-23", {"1": ("/B", "B"), "2": ("GND", "E"),
                                  "3": ("/PULL", "C")}),
    ("R7", "10k", "R_0402", {"1": ("/EN", ""), "2": ("/B", "")}),
    ("R8", "100k", "R_0402", {"1": ("/EN", ""), "2": ("GND", "")}),
    ("U2", "MCU", "QFN-32", {"1": ("+3V3", "VDD"), "2": ("GND", "GND"),
                             "3": ("/EN", "IO5")}),
    ("C58", "470uF", "CP_Elec_10x10", {"1": ("PVDD", ""), "2": ("GND", "")}),
    ("C59", "220uF", "CP_Elec_8x10", {"1": ("PVDD", ""), "2": ("GND", "")}),
    ("R16", "22k", "R_0402", {"1": ("PVDD", ""), "2": ("GND", "")}),
]


def test_inrush_finds_the_switch_and_entry(tmp_path):
    import sim_board
    net = write_net(tmp_path / "b.net", LITE_SWITCH)
    board = sim_board.load_board(net)
    rails = sim_board.resolve_rails(board, {}, None, None,
                                    {"VBUS": 20.0})
    model = sim_board.build_model(board, {}, rails)
    sws = sim_inrush.find_switches(board, {}, rails, model, soa.load())
    assert [(s["ref"], s["in"], s["out"]) for s in sws] == \
        [("Q1", "VBUS", "PVDD")]
    assert sws[0]["bulk_f"] == pytest.approx(690e-6)
    assert sim_inrush.entry_net(board, model, sws, None) == "VBUS"


@pytest.fixture(scope="module")
def inrush(tmp_path_factory):
    if env.find_ngspice_dll() is None:
        pytest.skip("no ngspice shared library (KiCad bundle or "
                    "HWDE_NGSPICE_DLL)")
    d = tmp_path_factory.mktemp("inrush")
    net = write_net(d / "b.net", LITE_SWITCH)
    out = d / "r.json"
    cp = subprocess.run([sys.executable, str(SCRIPTS / "sim_inrush.py"),
                         "--net", str(net), "--rail", "VBUS=20",
                         "--slews", "3,30", "--window-ms", "150",
                         "--out", str(out)],
                        capture_output=True, text=True, timeout=900)
    assert cp.returncode == 1, cp.stdout + cp.stderr
    return json.loads(out.read_text(encoding="utf-8"))


def _scenario(rep, name):
    return next(s for s in rep["scenarios"] if s["scenario"] == name)


def test_inrush_reproduces_the_lite_review(inrush):
    # POWER-3: the Miller cap turns Q1 on at the 30 V/ms step, firmware off:
    # ~20 A from the source (the review's bench: 20.6 A, PVDD 15.6 V)
    st = _scenario(inrush, "step_30")
    assert 12 < st["src_peak_a"] < 30
    assert st["switches"]["Q1"]["out_peak_v"] > 10
    kinds = {(v["kind"], v["scenario"], v["severity"])
             for v in inrush["violations"]}
    assert ("pd_overcurrent", "step_30", "error") in kinds
    assert ("switch_on_fw_off", "step_30", "error") in kinds
    # POWER-4: firmware on, 690 uF in ~5 ms: ~0.14 J, Tj near or over max
    on = _scenario(inrush, "fw_on")["switches"]["Q1"]
    assert 0.10 < on["energy_j"] < 0.20
    assert on["tj_peak_c"] > 125
    assert 2e-3 < on["rise_10_90_s"] < 10e-3
    assert any(v["kind"] == "fet_soa" and v["scenario"] == "fw_on"
               for v in inrush["violations"])
    # Vth corners of the fitted model run on the fastest step
    assert {s["scenario"] for s in inrush["scenarios"]} >= {
        "step_30_Q1_vth1.7", "step_30_Q1_vth2.5"}


def test_inrush_review_fix_passes(tmp_path):
    """The review's Lite fix (R6 220k, 2.2u gate-source hold-off) clears
    the step and keeps turn-on inside the SOA."""
    if env.find_ngspice_dll() is None:
        pytest.skip("no ngspice shared library")
    board = [r for r in LITE_SWITCH if r[0] != "R6"] + [
        ("R6", "220k", "R_0402", {"1": ("/PSW_G", ""), "2": ("/PULL", "")}),
        ("C60", "2.2uF 25V X5R", "C_0603", {"1": ("VBUS", ""),
                                            "2": ("/PSW_G", "")})]
    net = write_net(tmp_path / "b.net", board)
    out = tmp_path / "r.json"
    subprocess.run([sys.executable, str(SCRIPTS / "sim_inrush.py"), "--net",
                    str(net), "--rail", "VBUS=20", "--slews", "30",
                    "--window-ms", "250", "--out", str(out)],
                   capture_output=True, text=True, timeout=900)
    rep = json.loads(out.read_text(encoding="utf-8"))
    bad = [v for v in rep["violations"] if v["severity"] == "error"
           and v["scenario"] in ("step_30", "fw_on")]
    assert bad == [], bad
    assert _scenario(rep, "step_30")["src_peak_a"] < 3.0


# ------------------------------------------------------------ hot-plug

# bms-4s's charger entry (#430): a VBUS pin straight onto a BQ25798's
# VBUS/VAC pins with ceramics only and the data sheet's 2 R + 2.2 uF RC -
# no load switch, so the switch scenarios have nothing to judge. The
# connector is a keyed one that brings its 20 V at the plug-in; a USB-C
# socket gets 5 V there (USB_C_J1).
CERAMIC_ENTRY = [
    ("J1", "Charge dock", "Dock_1x02", {"1": ("VBUS", "VBUS"),
                                        "2": ("GND", "GND")}),
    ("C1", "10uF 50V X5R", "C_1206_3216Metric", {"1": ("VBUS", ""),
                                                 "2": ("GND", "")}),
    ("C2", "10uF 50V X5R", "C_1206_3216Metric", {"1": ("VBUS", ""),
                                                 "2": ("GND", "")}),
    ("C3", "1uF 50V X5R", "C_0603_1608Metric", {"1": ("VBUS", ""),
                                                "2": ("GND", "")}),
    ("R1", "2", "R_0603", {"1": ("VBUS", ""), "2": ("/SNUB", "")}),
    ("C4", "2.2uF 50V X5R", "C_0805_2012Metric", {"1": ("/SNUB", ""),
                                                  "2": ("GND", "")}),
    ("U1", "BQ25798", "QFN-29", {"2": ("VBUS", "VBUS"), "8": ("VBUS", "VAC2"),
                                 "9": ("VBUS", "VAC1"), "20": ("GND", "GND"),
                                 "11": ("/STAT", "STAT")}),
    ("U2", "XYZ123", "SOT-23-6", {"1": ("VBUS", "VIN"), "2": ("GND", "GND")}),
]
USB_C_J1 = ("J1", "USB-C", "USB_C_Receptacle", {"1": ("VBUS", "VBUS"),
                                                "2": ("GND", "GND")})


def test_tvs_card_has_its_clamp_resistance(tmp_path):
    import sim_board
    board = sim_board.load_board(write_net(tmp_path / "t.net", [
        ("D1", "SMAJ24A", "D_SMA", {"1": ("VBUS", "K"), "2": ("GND", "A")})]))
    e = {"ref": "D1", "bv": 24 * 1.11}
    card = sim_inrush.tvs_card(e, board, {})
    # SMAJ24A: Vc 38.9 V at Ipp 10.3 A, Vbr 26.7 V: RS ~1.2 ohm
    rs = float(card.split("RS=")[1].rstrip(")"))
    assert 1.0 < rs < 1.4
    assert sim_inrush.tvs_card({"ref": "D1", "bv": None}, board, {}) is None


def test_pin_abs_max_from_the_table(tmp_path):
    import sim_board
    board = sim_board.load_board(write_net(tmp_path / "b.net",
                                           CERAMIC_ENTRY))
    rated, unrated = sim_inrush.pin_abs_max(board, {}, None, {"VBUS"})
    assert {(r["ref"], r["fn"], r["max_v"]) for r in rated} == {
        ("U1", "VBUS", 30.0), ("U1", "VAC1", 30.0), ("U1", "VAC2", 30.0)}
    assert [(u["ref"], u["fn"]) for u in unrated] == [("U2", "VIN")]


@pytest.mark.parametrize("row,field", [
    ({"lcsc": "C9", "refdes": ["U2"]}, None),       # the row names the part
    ({"lcsc": "C9"}, "C9"),                         # as part-sourcer writes it
    (None, "C9")])                                  # no parts.json at all
def test_pin_abs_max_finds_the_extraction_by_lcsc(tmp_path, row, field):
    """A parts.json row names no refdes (agents/part-sourcer.md), so the
    part's own LCSC field has to lead to its extraction. It read "no
    extraction" and the regulator's peak went unjudged."""
    import sim_board
    net = write_net(tmp_path / "b.net", CERAMIC_ENTRY)
    if field:
        s = net.read_text(encoding="utf-8")
        old = '(comp (ref "U2") (value "XYZ123") '
        assert old in s
        net.write_text(s.replace(old, old + "(fields (field (name "
                                 f'"LCSC Part") "{field}")) '),
                       encoding="utf-8")
    parts_dir = tmp_path / "parts"
    parts_dir.mkdir()
    (parts_dir / "C9.json").write_text(json.dumps({
        "mpn": "XYZ123", "pinout": [
            {"pin": "1", "name": "VIN", "type": "power_in"},
            {"pin": "2", "name": "GND", "type": "ground"}],
        "abs_max": [{"param": "VIN to GND", "value": 20, "unit": "V"}]}), encoding="utf-8")
    if row:
        (parts_dir / "parts.json").write_text(
            json.dumps({"parts": [row]}), encoding="utf-8")
    board = sim_board.load_board(net)
    parts = sim_board.load_parts(parts_dir, board)
    rated, unrated = sim_inrush.pin_abs_max(board, parts, parts_dir, {"VBUS"})
    assert ("U2", 20.0) in {(r["ref"], r["max_v"]) for r in rated}, unrated
    assert unrated == []

def _hotplug(tmp_path, board, *argv):
    if env.find_ngspice_dll() is None:
        pytest.skip("no ngspice shared library")
    net = write_net(tmp_path / "b.net", board)
    out = tmp_path / "r.json"
    subprocess.run([sys.executable, str(SCRIPTS / "sim_inrush.py"), "--net",
                    str(net), "--rail", "VBUS=20", "--out", str(out), *argv],
                   capture_output=True, text=True, timeout=900)
    return json.loads(out.read_text(encoding="utf-8"))


def test_pin_abs_max_reads_a_limit_given_to_ground(tmp_path):
    """"VIN to GND" with the ground pin as its reference was dropped, and the
    pin reported as having no extraction (PCB-0023-A's LM3409HV). A limit to
    another pin is still no limit to ground, and says so."""
    import sim_board
    board = sim_board.load_board(write_net(tmp_path / "b.net", [
        ("U1", "XYZ", "SOT-23-6", {
            "1": ("VBUS", "VIN"), "2": ("GND", "GND"), "3": ("VBUS", "CSN"),
            "4": ("VBUS", "BAT"), "5": ("VBUS", "EN"), "6": ("/SW", "SW")})]))
    board["comps"]["U1"]["lcsc"] = "C7"
    (tmp_path / "C7.json").write_text(json.dumps({
        "pinout": [{"pin": str(i), "name": n, "type": ty} for i, n, ty in (
            (1, "VIN", "power_in"), (2, "GND", "ground"),
            (3, "CSN", "input"), (4, "BAT", "input"), (5, "EN", "input"),
            (6, "SW", "power_out"))],
        "pin_ratings": [
            {"pins": [pin], "kind": "voltage", "level": "abs_max",
             "max": hi, "ref": ref} for pin, hi, ref in (
                 ("1", 65, "2"), ("3", 7, "SW"), ("4", "VIN+0.3", "GND"),
                 ("5", 20, "GND"))]}), encoding="utf-8")
    rated, unrated = sim_inrush.pin_abs_max(board, {}, tmp_path, {"VBUS"})
    assert {r["fn"]: r["max_v"] for r in rated} == {"VIN": 65.0, "EN": 20.0}
    assert {u["fn"]: u["why"] for u in unrated} == {
        "CSN": "its limit is 7 V to SW", "BAT": "its limit is VIN + 0.3 V"}
    # the "ground" pin is on no ground net here: the limit is to that net
    board["comps"]["U1"]["pins"]["2"]["net"] = "/LIFTED"
    rated, _ = sim_inrush.pin_abs_max(board, {}, tmp_path, {"VBUS"})
    assert rated == []


def test_hotplug_rings_a_ceramic_entry_over_abs_max(tmp_path):
    rep = _hotplug(tmp_path, CERAMIC_ENTRY)
    assert rep["switches"] == []
    hits = [v for v in rep["violations"] if v["kind"] == "hotplug_overvoltage"]
    assert [(v["refs"], v["net"]) for v in hits] == [(["U1"], "VBUS")]
    assert all(v["severity"] == "error" for v in hits)
    # a separate RK4 of the same ring, C(v) from mlcc.c_eff, gives 37.8, 42.9
    # and 48.1 V (a deck with the capacitors held gave 32 to 33)
    assert [r["peak_v"]["VBUS"] for r in rep["hotplug"]["runs"]] == \
        pytest.approx([37.8, 42.9, 48.1], rel=0.02)
    assert any(k["ref"] == "U2" and k["what"] == "pin abs max"
               for k in rep["known_unknowns"])


def test_hotplug_damped_entry_passes(tmp_path):
    # bms-4s as built: 0.5 R + 47 uF polymer across VBUS and an SMAJ24A
    board = [r for r in CERAMIC_ENTRY if r[0] not in ("R1", "C4")] + [
        ("R1", "0.5", "R_2512", {"1": ("VBUS", ""), "2": ("/SNUB", "")}),
        ("C4", "47uF/35V polymer", "CP_Elec_6.3x5.8",
         {"1": ("/SNUB", ""), "2": ("GND", "")}),
        ("D1", "SMAJ24A", "D_SMA", {"1": ("VBUS", "K"), "2": ("GND", "A")})]
    rep = _hotplug(tmp_path, board)
    assert not [v for v in rep["violations"]
                if v["kind"] == "hotplug_overvoltage"]
    peak = max(r["peak_v"]["VBUS"] for r in rep["hotplug"]["runs"])
    assert 20 < peak < 27


def test_hotplug_names_the_smallest_damper_that_works(tmp_path):
    """The BQ25798's 30 V pins ask for a peak of 22.2 V or less. The part it
    names, built onto the board, clears the finding and leaves that margin;
    the next smaller one leaves less."""
    import dampers
    rep = _hotplug(tmp_path, CERAMIC_ENTRY)
    (d,) = rep["hotplug"]["dampers"]
    named = d["named"]
    assert d["entry"] == "VBUS" and named["passes"], d
    assert d["bare_peak_v"] == pytest.approx(48.1, rel=0.02)
    smaller = [t for t in d["tried"] if t["area_mm2"] < named["area_mm2"]]
    assert smaller and not any(t["passes"] for t in smaller)
    hit = next(v for v in rep["violations"]
               if v["kind"] == "hotplug_overvoltage")
    assert f"fit {named['part']} across VBUS" in hit["msg"]

    cands = {c["name"]: c for c in dampers.candidates(20.0, False)}

    def fitted(part):
        c = cands[part]
        assert c["kind"] == "electrolytic", part
        board = CERAMIC_ENTRY + [
            ("R9", f"{c['esr_ohm']:g}", "R_2512",
             {"1": ("VBUS", ""), "2": ("/ESR", "")}),
            ("C9", f"{c['c_f'] * 1e6:g}uF/{c['rated_v']:g}V polymer",
             "CP_Elec_6.3x5.8", {"1": ("/ESR", ""), "2": ("GND", "")})]
        r = _hotplug(tmp_path, board)
        return r, max(x["peak_v"]["VBUS"] for x in r["hotplug"]["runs"])

    rep2, peak = fitted(named["part"])
    assert not [v for v in rep2["violations"]
                if v["kind"].startswith("hotplug")]
    assert rep2["hotplug"]["dampers"] == []
    assert peak * dampers.MARGIN <= 30
    assert peak == pytest.approx(named["entry_peak_v"], rel=0.02)
    below = [t for t in smaller if t["kind"] == "electrolytic"][-1]
    assert fitted(below["part"])[1] * dampers.MARGIN > 30


def test_hotplug_says_when_no_damper_is_enough(tmp_path):
    """A 25 V capacitor on a 20 V entry has under 35 % before it rings."""
    board = [(r[0], "1uF 25V X5R", *r[2:]) if r[0] == "C3" else r
             for r in CERAMIC_ENTRY]
    rep = _hotplug(tmp_path, board)
    (d,) = rep["hotplug"]["dampers"]
    assert d["named"] is None and d["tried"]
    assert d["limit_too_low"]["ref"] == "C3"
    msg = next(v["msg"] for v in rep["violations"]
               if v["kind"] == "hotplug_cap_overvoltage" and v["refs"] == ["C3"])
    assert "none of" in msg and "C3's 25 V is not 35 % over" in msg
    assert "damp the entry" not in msg


def test_dampers_suit_the_source():
    import dampers
    one, two = (dampers.candidates(20.0, rev) for rev in (False, True))
    assert {c["kind"] for c in one} == {"electrolytic", "rc", "tvs"}
    assert {c["kind"] for c in two} == {"rc", "tvs"}     # none polarised
    assert all(c["both_ways"] for c in two if c["kind"] == "tvs")
    for c in one:
        assert c.get("rated_v", 99) >= 27 and c.get("bv", 99) > 20
    sizes = [c["area_mm2"] for c in one]
    assert sizes == sorted(sizes)


def test_an_entry_is_plugged_at_its_own_voltage(tmp_path):
    """A 5 V USB socket on a board whose load switch sits on a 26 V jack: the
    switch's 26 V was put on the socket."""
    if env.find_ngspice_dll() is None:
        pytest.skip("no ngspice shared library")
    board = [
        ("J1", "USB-C", "USB_C_Receptacle", {"1": ("VBUS", "VBUS"),
                                             "2": ("GND", "GND")}),
        ("C1", "10uF 25V X5R", "C_0805_2012Metric", {"1": ("VBUS", ""),
                                                     "2": ("GND", "")}),
        ("J2", "Jack", "BarrelJack", {"1": ("VIN", ""), "2": ("GND", "")}),
        ("Q1", "AO4407A", "SOIC-8", {
            "1": ("VIN", "S"), "2": ("VIN", "S"), "3": ("VIN", "S"),
            "4": ("/G", "G"), "5": ("VOUT", "D"), "6": ("VOUT", "D"),
            "7": ("VOUT", "D"), "8": ("VOUT", "D")}),
        ("R1", "100k", "R_0603", {"1": ("VIN", ""), "2": ("/G", "")}),
        ("C2", "22uF 50V X5R", "C_1210_3225Metric", {"1": ("VOUT", ""),
                                                     "2": ("GND", "")})]
    net = write_net(tmp_path / "b.net", board)
    out = tmp_path / "r.json"
    subprocess.run([sys.executable, str(SCRIPTS / "sim_inrush.py"), "--net",
                    str(net), "--rail", "VBUS=5", "--rail", "VIN=26",
                    "--rail", "VOUT=26", "--out", str(out)],
                   capture_output=True, text=True, timeout=900)
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert [s["ref"] for s in rep["switches"]] == ["Q1"], rep
    volts = {r["entry"]: r["source_v"] for r in rep["hotplug"]["runs"]}
    assert volts["VBUS"] == 5.0


# a 1-cell pack whose minus reaches ground through an N-FET the pack turns on
GUARDED = [
    ("J2", "JST PH", "JST_PH_B2B", {"1": ("VBAT", ""), "2": ("/CELL_N", "")}),
    ("Q2", "AO3400A", "SOT-23", {"1": ("/G", "G"), "2": ("GND", "S"),
                                 "3": ("/CELL_N", "D")}),
    ("R1", "100", "R_0402", {"1": ("VBAT", ""), "2": ("/G", "")}),
    ("C1", "10uF 25V X5R", "C_0805_2012Metric", {"1": ("VBAT", ""),
                                                 "2": ("GND", "")})]


def test_a_battery_behind_a_guard_in_its_ground_lead_is_plugged_in(tmp_path):
    """PCB-0020-B's battery connector has no ground pad, so it was never
    plugged in and its ring never seen."""
    if env.find_ngspice_dll() is None:
        pytest.skip("no ngspice shared library")
    plugs, _ = _plugs(tmp_path, GUARDED, volts={"VBAT": 4.2})
    assert plugs == {"J2": (4.2, True)}
    out = tmp_path / "r.json"
    subprocess.run([sys.executable, str(SCRIPTS / "sim_inrush.py"), "--net",
                    str(tmp_path / "b.net"), "--rail", "VBAT=4.2", "--out",
                    str(out)], capture_output=True, text=True, timeout=900)
    rep = json.loads(out.read_text(encoding="utf-8"))["hotplug"]
    fwd, back = rep["runs"], rep["reversed"]
    # the guard lets the pack in, and keeps a reversed one off the board
    assert fwd and all(r["peak_v"]["VBAT"] > 4.1 for r in fwd), fwd
    assert back and all(abs(r["peak_v"]["VBAT"]) < 0.5 for r in back), back


@pytest.mark.parametrize("gate", ["/EN", "+3V3"])
def test_a_load_a_low_side_fet_switches_is_not_plugged_in(tmp_path, gate):
    """The same FET with a chip's pin or another rail on its gate: the
    connector is a lamp's or a motor's, and gives volts out."""
    board = [GUARDED[0], ("Q2", "AO3400A", "SOT-23", {
        "1": (gate, "G"), "2": ("GND", "S"), "3": ("/CELL_N", "D")}),
        GUARDED[3]]
    plugs, _ = _plugs(tmp_path, board, volts={"VBAT": 4.2, "+3V3": 3.3})
    assert "J2" not in plugs


# USB feeds the 5 V rail through a diode; the load switch hangs on a jack
TWO_INPUTS = [
    USB_C_J1,
    ("J2", "DC jack", "BarrelJack", {"1": ("VIN", ""), "2": ("GND", "")}),
    ("C4", "100uF 50V", "CP_Elec_8x10", {"1": ("VIN", ""), "2": ("GND", "")}),
    ("C1", "10uF 25V X5R", "C_0805_2012Metric", {"1": ("VBUS", ""),
                                                 "2": ("GND", "")}),
    ("D1", "SS34", "D_SMA", {"1": ("+5V", "K"), "2": ("VBUS", "A")}),
    ("C2", "10uF 25V X5R", "C_0805_2012Metric", {"1": ("+5V", ""),
                                                 "2": ("GND", "")}),
    ("Q1", "AO4407A", "SOIC-8", {"1": ("VIN", "S"), "4": ("/G", "G"),
                                 "5": ("VOUT", "D")}),
    ("R1", "100k", "R_0603", {"1": ("VIN", ""), "2": ("/G", "")}),
    ("C3", "22uF 50V X5R", "C_1210_3225Metric", {"1": ("VOUT", ""),
                                                 "2": ("GND", "")})]


def test_a_rail_only_the_entry_feeds_is_not_held_up(tmp_path):
    """PCB-0022-A: the 5 V rail was an ideal source behind the USB diode while
    the USB pin stepped to the jack's 26 V, and read as 17.8 A out of a 3 A
    charger. PCB-0020-A: held up with no USB, it fed the battery."""
    if env.find_ngspice_dll() is None:
        pytest.skip("no ngspice shared library")
    out = tmp_path / "r.json"
    net = write_net(tmp_path / "b.net", TWO_INPUTS)
    subprocess.run([sys.executable, str(SCRIPTS / "sim_inrush.py"), "--net",
                    str(net), "--entry", "VBUS", *(x for r in (
                        "VBUS=5", "+5V=5", "VIN=26", "VOUT=26")
                        for x in ("--rail", r)), "--out", str(out)],
                   capture_output=True, text=True, timeout=900)
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["contract"]["v"] == 5.0, rep
    assert not [v for v in rep["violations"] if "contract" in v["msg"]]


def test_what_the_entry_feeds(tmp_path):
    import sim_board
    rails = {n: (v, "test") for n, v in
             {"VBUS": 5.0, "+5V": 5.0, "VIN": 26.0, "VOUT": 26.0}.items()}

    def fed(*more):
        b = sim_board.load_board(write_net(
            tmp_path / "b.net", [*TWO_INPUTS, *more]))
        model = sim_board.build_model(b, {}, rails)
        return sim_inrush.fed_by_entry(b, model, rails, "VBUS",
                                       [{"ref": "Q1"}], {"VBUS", "VIN"})
    assert fed() == {"+5V"}
    # the jack feeds it too: it can be up with no USB
    assert fed(("D2", "SS34", "D_SMA", {"1": ("+5V", "K"),
                                        "2": ("VIN", "A")})) == set()


@pytest.mark.parametrize("argv", [(), ("--contract-v", "20")])
def test_a_usb_c_socket_is_plugged_in_at_5_v(tmp_path, argv):
    """A charger gives a USB-C socket 5 V at the plug-in and raises it to the
    contract later. The 20 V of the contract was put on the plug, so the
    ring read 48 V on 30 V pins."""
    rep = _hotplug(tmp_path, [USB_C_J1, *CERAMIC_ENTRY[1:]], *argv)
    runs = rep["hotplug"]["runs"]
    assert {r["source_v"] for r in runs} == {5.0}
    assert 5 < max(r["peak_v"]["VBUS"] for r in runs) < 15
    assert not [v for v in rep["violations"]
                if v["kind"].startswith("hotplug")]


# a PD trigger: a USB-C socket and a 2-pin terminal on one VBUS net
OUT_J2 = ("J2", "OUT", "TerminalBlock_1x02", {"1": ("VBUS", ""),
                                              "2": ("GND", "")})


def _plugs(tmp_path, board, cons=None, volts=None):
    import sim_board
    b = sim_board.load_board(write_net(tmp_path / "b.net", board))
    rails = {n: (v, "test") for n, v in
             {"VBUS": 20.0, **(volts or {})}.items()}
    model = sim_board.build_model(b, {}, rails)
    plugs, skipped = sim_inrush.plug_inputs(b, model, rails, cons)
    return ({c: (p["v"], p["reversible"]) for p in plugs
             for c in p["connectors"]}, skipped)


def test_a_2_pin_output_beside_a_usb_socket_is_not_plugged_in(tmp_path):
    """The terminal a PD trigger gives its volts out of was plugged with a
    supply, reversed too."""
    plugs, skipped = _plugs(tmp_path, [USB_C_J1, OUT_J2, CERAMIC_ENTRY[1]])
    assert plugs == {"J1": (5.0, False)}
    (s,) = skipped
    assert (s["connector"], s["rail"]) == ("J2", "VBUS")
    assert "an output" in s["why"] and "J1" in s["why"]


def test_a_2_pin_input_beside_a_usb_socket_stays_one(tmp_path):
    """Named in the constraints, or a jack or a battery by its own name: it
    is plugged both ways round, at the rail's volts."""
    named = {"hotplug": {"inputs": ["J2"]}}
    plugs, skipped = _plugs(tmp_path, [USB_C_J1, OUT_J2, CERAMIC_ENTRY[1]],
                            named)
    assert plugs["J2"][0] == 20.0 and skipped == []
    for row in (("J2", "DC jack", "BarrelJack", OUT_J2[3]),
                ("BT1", "2S pack", "Conn_1x02", OUT_J2[3])):
        plugs, skipped = _plugs(tmp_path, [USB_C_J1, row, CERAMIC_ENTRY[1]])
        assert plugs[row[0]][0] == 20.0 and skipped == [], row
    with pytest.raises(sim_inrush.checklib.CheckError, match="J9"):
        _plugs(tmp_path, [USB_C_J1, OUT_J2],
               {"hotplug": {"inputs": ["J9"]}})


# one supply, a data line and ground on a terminal (LED strip, sensor lead)
def _terminal(ref, *nets):
    return (ref, "terminal", "TerminalBlock_1x%02d" % len(nets),
            {str(i): (n, "") for i, n in enumerate(nets, 1)})


def test_a_connector_that_brings_power_beside_a_signal_is_plugged_in(
        tmp_path):
    """PCB-0023-A and PCB-0024-A take 24 V at a 3-way terminal with the data
    line between, PCB-0014-A 3.3 V at a 6-pin header. Only 2-net connectors
    were plugged, so their supply never was. Never reversed: only the data
    line's pin would say what that does."""
    plugs, skipped = _plugs(tmp_path, [
        _terminal("J1", "VBUS", "/DATA", "GND"), CERAMIC_ENTRY[1]])
    assert plugs == {"J1": (20.0, False)} and skipped == []
    # no ground, or no rail with a known voltage: nothing to plug
    for nets in (("VBUS", "/DATA", "/CLK"), ("/EN", "/DATA", "GND")):
        assert _plugs(tmp_path, [_terminal("J1", *nets),
                                 CERAMIC_ENTRY[1]]) == ({}, []), nets


def test_a_signal_header_on_a_fed_rail_is_an_output(tmp_path):
    """A header with the board's supply on one pin: the USB socket, the jack
    or the rail through a diode feeds it. Plugged in itself it put the
    contract's 20 V on the 5 V socket (PCB-0020-A)."""
    head = _terminal("J5", "VBUS", "/DATA", "GND")
    plugs, skipped = _plugs(tmp_path, [USB_C_J1, head, CERAMIC_ENTRY[1]])
    assert plugs == {"J1": (5.0, False)}
    assert [s["connector"] for s in skipped] == ["J5"]
    assert "an output: USB socket J1" in skipped[0]["why"]
    jack = ("J1", "DC jack", "BarrelJack", OUT_J2[3])
    plugs, skipped = _plugs(tmp_path, [jack, head, CERAMIC_ENTRY[1]])
    assert plugs == {"J1": (20.0, True)}
    assert skipped[0]["why"] == "an output: J1 feeds it"
    pack = ("BT1", "1S pack with NTC", *head[2:])
    assert "BT1" in _plugs(tmp_path, [jack, pack, CERAMIC_ENTRY[1]])[0]
    behind = [jack, _terminal("J5", "VSYS", "/DATA", "GND"),
              ("D1", "SS34", "D_SMA", {"1": ("VSYS", "K"),
                                       "2": ("VBUS", "A")})]
    plugs, skipped = _plugs(tmp_path, behind, volts={"VSYS": 19.5})
    assert plugs == {"J1": (20.0, True)}
    assert skipped[0]["why"] == "an output: VBUS feeds it"
    plugs, skipped = _plugs(tmp_path, behind, volts={"VSYS": 19.5}, cons={
        "hotplug": {"inputs": ["J5"]}})
    assert plugs == {"J1": (20.0, True), "J5": (19.5, False)}
    assert skipped == []


def test_a_connector_with_several_supplies_is_named_not_plugged(tmp_path):
    plugs, skipped = _plugs(tmp_path, [
        _terminal("J3", "VBUS", "+3V3", "/DATA", "GND"), CERAMIC_ENTRY[1]],
        volts={"+3V3": 3.3})
    assert plugs == {}
    assert (skipped[0]["connector"], skipped[0]["rail"]) == \
        ("J3", "+3V3, VBUS")
    assert "2 supplies" in skipped[0]["why"]


def test_a_fuse_holder_with_two_pins_a_side_is_a_fuse(tmp_path):
    """PCB-0022-A's blade holder has four pins on two nets. Read as an open
    part, the plug-in stopped at the fuse."""
    reach = _reach(tmp_path, ("SW1", "fuse", "x", {"1": ("GND", "")}), (
        "F1", "15A", "Fuseholder_Blade", {"1": ("+VDC", ""), "2": ("+VDC", ""),
                                          "3": ("VIN", ""), "4": ("VIN", "")}))
    assert "VIN" in reach[0]


# A bench supply's way in: a jack, a hand switch, then the board.
SWITCHED = [
    ("J1", "DC jack", "BarrelJack", {"1": ("+VDC", ""), "2": ("GND", "")}),
    ("SW1", "SPST", "SW_Slide_SPST", {"1": ("+VDC", "A"),
                                      "2": ("VIN", "B")}),
    ("C1", "10uF 50V X5R", "C_1206_3216Metric", {"1": ("VIN", ""),
                                                 "2": ("GND", "")}),
    ("U1", "XYZ123", "SIP-3", {"1": ("VIN", "VIN"), "2": ("GND", "GND"),
                               "3": ("+5V", "VOUT")})]


def _reach(tmp_path, *instead, volts=None):
    """(nets a plug-in at J1 charges, contacts closed, contacts left open)
    on SWITCHED with the rows `instead` put in by ref."""
    import sim_board
    rows = {r[0]: r for r in [*SWITCHED, *instead]}
    b = sim_board.load_board(write_net(tmp_path / "b.net", rows.values()))
    rails = {n: (v, "test") for n, v in (volts or {"+VDC": 20.0}).items()}
    model = sim_inrush.with_fuses(
        b, sim_board.build_model(b, {}, rails), rails)
    return (sim_inrush.plug_path(b, model, "+VDC")[0], model["contacts"],
            model["open_contacts"])


@pytest.mark.parametrize("ref,value,fp", [
    ("SW1", "SPST", "SW_Slide_SPST"),
    ("S1", "KCD1", "Rocker_Panel"),
    ("JP1", "Jumper_2_Open", "PinHeader_1x02_P2.54mm_Vertical"),
    ("JP1", "SolderJumper_2_Bridged", "SolderJumper-2_P1.3mm_Bridged")])
def test_a_plug_in_goes_past_a_hand_switch_or_jumper(tmp_path, ref, value,
                                                     fp):
    """layout-test's supply board: the jack's net ended at SW1, so nothing
    behind the switch was judged."""
    here = [("SW1", "0", "R_0603", {}), (ref, value, fp, SWITCHED[1][3])]
    nets, on, left = _reach(tmp_path, *here)
    assert "VIN" in nets and list(on) == [ref] and left == {}


@pytest.mark.parametrize("row,volts,why", [
    (("SW1", "Tactile", "SW_Push_1P1T", SWITCHED[1][3]), None, None),
    (("SW1", "TPS22918", "SOT-23-6", {
        "1": ("+VDC", "VIN"), "2": ("VIN", "VOUT")}), None, None),
    (("SW1", "SolderJumper_2_Open", "SolderJumper-2_P1.3mm_Open",
      SWITCHED[1][3]), None, None),
    (("SW1", "SPDT", "SW_Slide_SPDT", {
        "1": ("+VDC", "A"), "2": ("VIN", "B"), "3": ("+3V3", "C")}), None,
     "3 nets"),
    (("SW1", "SPST", "SW_Slide_SPST", SWITCHED[1][3]),
     {"+VDC": 20.0, "VIN": 5.0}, "20 V")])
def test_a_plug_in_stops_at_a_contact_that_feeds_nothing(tmp_path, row,
                                                         volts, why):
    """The quiet twins: a push button, a load switch chip, an open solder
    jumper, a selector, and a contact between rails of different volts."""
    if "Open" in row[1]:
        row = ("JP1", *row[1:])
        nets, on, left = _reach(tmp_path, ("SW1", "0", "R_0603", {}), row,
                                volts=volts)
        why = "drawn open"
    else:
        nets, on, left = _reach(tmp_path, row, volts=volts)
    assert "VIN" not in nets and on == {}
    if why:
        assert why in left[row[0]]["why"]
    else:
        assert left == {}


def test_hotplug_judges_a_pin_behind_a_hand_switch(tmp_path):
    board = [("J1", "Charge dock", "Dock_1x02", {
        "1": ("+VDC", ""), "2": ("GND", "")}),
        ("SW1", "SPST", "SW_Slide_SPST", {"1": ("+VDC", "A"),
                                          "2": ("VBUS", "B")}),
        *CERAMIC_ENTRY[1:]]
    rep = _hotplug(tmp_path, board, "--rail", "+VDC=20")
    (hit,) = [v for v in rep["violations"]
              if v["kind"] == "hotplug_overvoltage"]
    assert (hit["refs"], hit["net"]) == (["U1"], "VBUS")
    assert "SW1 closed" in hit["msg"]
    assert rep["hotplug"]["contacts_closed"] == ["SW1"]


def test_an_input_with_no_known_voltage_is_not_a_pass(tmp_path):
    """It reported a pass with nothing plugged in and nothing said."""
    net = write_net(tmp_path / "b.net", [
        *SWITCHED, ("J3", "Screw terminal", "TerminalBlock_1x02",
                    SWITCHED[0][3])])
    rc, rep = _cli("sim_inrush.py", "--net", str(net))
    assert rc == 0 and rep["violations"] == []
    said = rep["nothing_to_judge"]
    assert "J1/J3" in said and "+VDC" in said and "VIN" in said
    assert said.count("no voltage is known") == 1
    assert {s["connector"] for s in rep["inputs_skipped"]} == {"J1", "J3"}


def test_a_signals_header_is_not_an_input_with_no_voltage(tmp_path):
    """The quiet twin: a 2-pin header on a sensor line, and one on the rail
    a regulator makes."""
    net = write_net(tmp_path / "b.net", [
        ("J5", "Probe", "Conn_1x02", {"1": ("/SENSE", ""),
                                      "2": ("GND", "")}),
        ("J6", "5V out", "Conn_1x02", {"1": ("+5V", ""), "2": ("GND", "")}),
        ("U2", "MCU", "QFN-32", {"1": ("+5V", "VDD"), "2": ("GND", "GND"),
                                 "3": ("/SENSE", "IO5")}),
        SWITCHED[3]])
    rc, rep = _cli("sim_inrush.py", "--net", str(net))
    assert rc == 0 and not rep.get("nothing_to_judge"), rep
    assert "J5" not in {s["connector"] for s in rep["inputs_skipped"]}


def _allowed(tmp_path, spec):
    """CERAMIC_ENTRY less U1, U2 a converter with the extraction `spec`,
    named in parts.json by `refs` and MPN alone."""
    d = tmp_path / "parts"
    d.mkdir(exist_ok=True)
    (d / "K7812-1000R3.json").write_text(json.dumps({
        "mpn": "K7812-1000R3", "pinout": [
            {"pin": "1", "name": "VIN", "type": "power_in"},
            {"pin": "2", "name": "GND", "type": "ground"}],
        "abs_max": [spec]}), encoding="utf-8")
    (d / "parts.json").write_text(json.dumps({"parts": [
        {"refs": ["U2"], "mpn": "K7812-1000R3"}]}), encoding="utf-8")
    return _hotplug(tmp_path, [r for r in CERAMIC_ENTRY if r[0] != "U1"],
                    "--parts", str(d))


def test_a_record_named_by_mpn_is_found_and_its_range_warns(tmp_path):
    """A part with no LCSC number read "no extraction", and one whose maker
    gives only an allowed range was never judged. Past that range is a
    warning: what the part stands is not known."""
    rep = _allowed(tmp_path, {
        "param": "Recommended input voltage VIN", "value": "16 to 36",
        "unit": "V"})
    (hit,) = [v for v in rep["violations"] if v["refs"] == ["U2"]]
    assert (hit["kind"], hit["severity"]) == ("hotplug_over_allowed",
                                              "warning")
    assert hit["rec_max_v"] == 36 and hit["peak_v"] > 36
    assert "no abs max" in hit["msg"] and "K7812-1000R3.json" in hit["msg"]
    assert not any(k["ref"] == "U2" and k["what"] == "pin abs max"
                   for k in rep["known_unknowns"])
    rep = _allowed(tmp_path, {
        "param": "Recommended input voltage VIN", "value": "16 to 60",
        "unit": "V"})
    assert not [v for v in rep["violations"] if v["refs"] == ["U2"]]


def test_an_abs_max_by_mpn_is_still_an_error(tmp_path):
    rep = _allowed(tmp_path, {
        "param": "VIN to GND", "value": 36, "unit": "V"})
    (hit,) = [v for v in rep["violations"] if v["refs"] == ["U2"]]
    assert (hit["kind"], hit["severity"]) == ("hotplug_overvoltage", "error")


def test_a_clamps_stand_off_voltage_is_no_limit(tmp_path):
    """PCB-0002-A's USBLC6-2SC6 files its 5 V stand-off and its breakdown
    under abs_max. Both say where it conducts, which is its job; a real limit
    beside them still counts."""
    import sim_board
    board = sim_board.load_board(write_net(tmp_path / "b.net", [
        ("U3", "USBLC6-2SC6", "SOT-23-6", {"5": ("VBUS", "VBUS"),
                                           "2": ("GND", "GND")})]))
    board["comps"]["U3"]["lcsc"] = "C7"
    clamp = [{"param": "Reverse stand-off voltage VRWM (VBUS to GND), max",
              "value": 5, "unit": "V"},
             {"param": "Breakdown voltage VBR (VBUS to GND)", "value": 9,
              "unit": "V"}]

    def look(*more):
        (tmp_path / "C7.json").write_text(json.dumps({
            "pinout": [{"pin": "5", "name": "VBUS", "type": "power_in"},
                       {"pin": "2", "name": "GND", "type": "ground"}],
            "abs_max": [*clamp, *more]}), encoding="utf-8")
        return sim_inrush.pin_abs_max(board, {}, tmp_path, {"VBUS"})
    rated, (u,) = look()
    assert rated == [] and u["rec_max_v"] == 5
    (r,), unrated = look({"param": "VBUS to GND", "value": 30, "unit": "V"})
    assert r["max_v"] == 30 and unrated == []


def test_a_header_behind_the_usb_sockets_fuse_is_an_output(tmp_path):
    """PCB-0003-B's 12 to 20 V output sits behind a fuse from VBUS. It was
    plugged with 20 V, reversed too, and the socket at 5 V never was."""
    fuse = ("F1", "5A", "Fuse_1206", {"1": ("VBUS", ""), "2": ("/VAUX", "")})
    out = ("J3", "AUX", "Conn_1x02", {"1": ("/VAUX", ""), "2": ("GND", "")})
    rows = [USB_C_J1, fuse, out, CERAMIC_ENTRY[1]]
    plugs, skipped = _plugs(tmp_path, rows, volts={"/VAUX": 20.0})
    assert plugs == {"J1": (5.0, False)}
    assert [s["connector"] for s in skipped] == ["J3"]
    assert "USB socket J1 feeds /VAUX" in skipped[0]["why"]
    plugs, _ = _plugs(tmp_path, rows, {"hotplug": {"inputs": ["J3"]}},
                      volts={"/VAUX": 20.0})
    assert plugs["J3"] == (20.0, True)


def test_an_input_never_plugged_in_live_is_accepted_with_its_numbers(
        tmp_path):
    """PCB-0011-A's terminal is wired with the supply off. The ring is still
    worked out and shown, under the name of who agreed."""
    row = {"net": "VBUS", "why": "wired with the supply off (README)",
           "signed_by": "someone else"}
    plain = _hotplug(tmp_path, CERAMIC_ENTRY)
    want = [v for v in plain["violations"] if v["kind"].startswith("hotplug")]
    assert want and plain["hotplug"]["accepted"] == []
    cons = tmp_path / "c.json"
    cons.write_text(json.dumps({"hotplug": {"not_live": [row]}}),
                    encoding="utf-8")
    rep = _hotplug(tmp_path, CERAMIC_ENTRY, "--constraints", str(cons))
    assert not [v for v in rep["violations"]
                if v["kind"].startswith("hotplug")]
    (got,) = rep["hotplug"]["accepted"]
    assert {k: got[k] for k in row} == row
    assert [v["peak_v"] for v in got["findings"]] == \
        [v["peak_v"] for v in want]
    assert "thin" not in rep


def test_an_accepted_input_needs_a_reason_a_name_and_a_plug():
    plugs = [{"entry": "VBUS"}]
    row = {"net": "VBUS", "why": "w", "signed_by": "s"}
    for bad, word in (([dict(row, why=" ")], "why"),
                      ([{"net": "VBUS", "why": "w"}], "signed_by"),
                      ([dict(row, net="+5V")], "inputs are VBUS"),
                      ([row, row], "twice")):
        with pytest.raises(sim_inrush.checklib.CheckError, match=word):
            sim_inrush.accept_plugs(plugs, {"hotplug": {"not_live": bad}})


def test_a_terminal_on_a_net_the_usb_socket_does_not_feed_stays(tmp_path):
    """A socket the board powers (CC pulled up, or USB-A) feeds nothing, so
    the terminal beside it is the way in."""
    host = ("J1", "USB-C", "USB_C_Receptacle", {
        "1": ("VBUS", "VBUS"), "2": ("GND", "GND"), "3": ("/CC1", "CC1")})
    pull = ("R9", "56k", "R_0603", {"1": ("VBUS", ""), "2": ("/CC1", "")})
    usb_a = ("J1", "USB_A", "USB_A_Receptacle", USB_C_J1[3])
    for board in ([host, pull, OUT_J2], [usb_a, OUT_J2]):
        plugs, skipped = _plugs(tmp_path, [*board, CERAMIC_ENTRY[1]])
        assert plugs["J2"][0] == 20.0 and skipped == [], board


# A 24 V supply lead on a 2-pin header: 1 uF ahead of a P-FET reverse
# protection (drain to the input, source to the board, gate to ground
# through 10k), bulk behind it.
LEAD_ENTRY = [
    ("J1", "Conn_01x02", "PinHeader_1x02", {"1": ("+24V", "Pin_1"),
                                            "2": ("GND", "Pin_2")}),
    ("C1", "1uF 100V X7R", "C_1206_3216Metric", {"1": ("+24V", ""),
                                                 "2": ("GND", "")}),
    ("Q1", "AO4485", "SOIC-8", {"1": ("VSYS", "S"), "2": ("/G", "G"),
                                "3": ("+24V", "D")}),
    ("R1", "10k", "R_0402", {"1": ("/G", ""), "2": ("GND", "")}),
    # holds the gate at the source against the drain's Miller current
    ("C3", "100nF 50V X7R", "C_0603", {"1": ("VSYS", ""), "2": ("/G", "")}),
    ("C2", "470uF 100V", "CP_Elec_10x10", {"1": ("VSYS", ""),
                                           "2": ("GND", "")}),
]


def _lead(tmp_path, board, abs_max=(), cons=None, inside=False):
    """sim_inrush on a board whose Q1 has the given extraction rows;
    `inside` runs it in this process, where a test can patch it."""
    if env.find_ngspice_dll() is None:
        pytest.skip("no ngspice shared library")
    parts = tmp_path / "parts"
    parts.mkdir()
    (parts / "parts.json").write_text(json.dumps({"parts": [
        {"refdes": ["Q1"], "mpn": "TESTFET", "lcsc": "C1",
         "description": "P-Channel MOSFET"}]}), encoding="utf-8")
    (parts / "C1.json").write_text(json.dumps({"abs_max": [
        {"param": n, "value": v, "unit": u} for n, v, u in abs_max]}),
        encoding="utf-8")
    con = tmp_path / "constraints.json"
    con.write_text(json.dumps(dict(
        {"voltages": [{"net": "+24V", "voltage": 24}]}, **(cons or {}))),
        encoding="utf-8")
    out = tmp_path / "r.json"
    args = ["--net", str(write_net(tmp_path / "b.net", board)), "--parts",
            str(parts), "--constraints", str(con), "--out", str(out)]
    if inside:
        sim_inrush.main(args)
    else:
        cp = subprocess.run([
            sys.executable, str(SCRIPTS / "sim_inrush.py"), *args],
            capture_output=True, text=True, timeout=900)
        assert out.is_file(), cp.stdout + cp.stderr
    return json.loads(out.read_text(encoding="utf-8"))


def test_an_esd_array_is_not_held_to_its_working_voltage(tmp_path):
    """The USBLC6 on VBUS clamps the ring: 5.25 V is where its leakage is
    given, and the plug-in was called over it (PCB-0020-B)."""
    d = tmp_path / "x"
    d.mkdir()
    board = [*LEAD_ENTRY, ("U4", "USBLC6-2SC6", "SOT-23-6", {
        "5": ("+24V", "VBUS"), "2": ("GND", "GND")})]
    real = sim_inrush.pin_abs_max

    def allowed(*a, **k):
        rated, un = real(*a, **k)
        return rated, [dict(u, rec_max_v=5.25, source="t") for u in un]
    sim_inrush.pin_abs_max = allowed
    try:
        rep = _lead(d, board, inside=True)
    finally:
        sim_inrush.pin_abs_max = real
    assert not _of(rep, "hotplug_over_allowed")
    (u,) = [u for u in rep["known_unknowns"] if u["ref"] == "U4"]
    assert "a clamp" in u["why"]


def _of(rep, kind):
    return [v for v in rep["violations"] if v["kind"] == kind]


DAMPED = (("C1", "1uF 100V X7R", "C_1210_3225Metric"),
          ("R1", "2", "R_2512"))


def _entry_runs(tmp_path, *parts, rail=24, inside=False):
    """The forward runs of a 2-pin header on +24V with `parts` across it."""
    tmp_path.mkdir(exist_ok=True)
    board = [LEAD_ENTRY[0]] + [
        (ref, val, fp, {"1": ("+24V", "K"), "2": ("GND", "A")})
        for ref, val, fp in parts]
    rep = _lead(tmp_path, board, cons={
        "voltages": [{"net": "+24V", "voltage": rail}]}, inside=inside)
    return rep, rep["hotplug"]["runs"]


def test_hotplug_runs_until_a_big_capacitor_has_peaked(tmp_path):
    """2.2 mF behind 0.08 + 0.02 ohm and L: series RLC, whose peak is
    V (1 + exp(-pi a / w)) or, overdamped, V. Its time constant is 220 us,
    so a 100 us run ended at under half of 24 V."""
    import math
    rep, runs = _entry_runs(tmp_path, ("C1", "2200uF 63V", "CP_Radial_D16"))
    for r in runs:
        ind = r["cable_l_h"]
        a, w2 = 0.1 / (2 * ind), 1 / (ind * 2.2e-3) - (0.1 / (2 * ind)) ** 2
        want = 24 * (1 + (math.exp(-math.pi * a / math.sqrt(w2))
                          if w2 > 0 else 0))
        assert r["peak_v"]["+24V"] == pytest.approx(want, rel=0.01), r
        assert r["run_us"] > 400
        assert r["still_climbing"] == []
        assert r["held_under_source"] is None
    # a small ceramic has peaked in the first 100 us: nothing runs longer
    d = tmp_path / "small"
    d.mkdir()
    _rep, runs = _entry_runs(d, ("C1", "1uF 100V X7R", "C_1206_3216Metric"))
    assert {r["run_us"] for r in runs} == {100}
    assert all(r["peak_v"]["+24V"] > 40 for r in runs)


def test_hotplug_names_what_holds_an_entry_under_its_source(tmp_path):
    """A clamp or a load that keeps the entry under the source is named with
    its current; a clamp's steady current is a known unknown."""
    bulk = ("C1", "470uF 63V", "CP_Radial_D16")
    for i, (part, kind) in enumerate((
            (("D1", "SMCJ28A", "D_SMC"), "TVS"),
            (("R1", "1", "R_2512"), "resistor"))):
        d = tmp_path / str(i)
        d.mkdir()
        rep, runs = _entry_runs(d, bulk, part, rail=45)
        for r in runs:
            text = r["held_under_source"]
            assert f"held by {part[0]} ({kind}, " in text, text
            amps = float(text.split(f"({kind}, ")[1].split(" A")[0])
            volts = float(text.split("settles at ")[1].split(" V")[0])
            # Ohm's law on the cable, and the part takes all of it
            assert amps == pytest.approx((45 - volts) / 0.08, rel=0.02)
            assert r["still_climbing"] == []
        steady = [k["ref"] for k in rep["known_unknowns"]
                  if k["what"] == "clamp's steady current"]
        # the header goes in reversed too, the TVS then conducting forward
        assert steady == (["D1", "D1"] if kind == "TVS" else [])


def test_hotplug_says_when_its_longest_run_was_too_short(tmp_path):
    rep, runs = _entry_runs(tmp_path, ("C1", "1F 63V", "CP_Radial_D16"))
    assert all("not settled after 25.6 ms" in r["held_under_source"]
               for r in runs)
    assert [k for k in rep["known_unknowns"] if k["what"] == "plug-in peak"]


def test_hotplug_says_when_the_engine_quit_early(tmp_path, monkeypatch):
    """ngspice can stop a run part-way without an error. Its cut-off climb is
    not a net still climbing, and its peaks are not to be relied on."""
    asked = []

    def cut(decks, dll, timeout):
        plots, v = engine(decks, dll, timeout)
        plug = [d.startswith("* sim_inrush hotplug") for d in decks]
        asked.extend(p for p in plug if p)
        return [{k: x[:len(x) // 50] for k, x in p.items()} if h else p
                for p, h in zip(plots, plug)], v

    engine = sim_inrush.sim_board.run_engine
    monkeypatch.setattr(sim_inrush.sim_board, "run_engine", cut)
    rep, runs = _entry_runs(tmp_path, ("C1", "470uF 63V", "CP_Radial_D16"),
                            inside=True)
    for r in runs:
        assert 0 < r["quit_at_us"] < 10
        assert r["run_us"] == r["quit_at_us"]
        assert r["still_climbing"] == []
    # three cables, each way round, each tried once more with Gear
    assert len(asked) == 12
    quits = [k for k in rep["known_unknowns"] if k["what"] == "plug-in run"]
    assert len(quits) == 6
    assert all("gave up at" in k["why"] for k in quits)


def test_hotplug_tries_a_run_that_quit_again_with_gear(tmp_path, monkeypatch):
    """PCB-0021-A, 4.2 V through 0.1 uH: the engine gave up, and the 14.3 V
    it stopped at became an error where 0.09 and 0.11 uH read 4.5 and 4.6 V.
    The Gear run stands in for the one that quit, and reads the same peak."""
    gear = ".options method=gear"
    monkeypatch.setattr(sim_inrush, "HOTPLUG_TMAX", sim_inrush.HOTPLUG_TSTOP)
    whole, cut_ = {}, {}
    engine = sim_inrush.sim_board.run_engine

    def cut(decks, dll, timeout):
        plots, v = engine(decks, dll, timeout)
        plug = [d.startswith("* sim_inrush hotplug") and gear not in d
                for d in decks]
        bad = [{k: [9e3 if k.startswith("v(") else y for y in x[:9]]
                if k != "time" else x[:9] for k, x in p.items()}
               for p in plots]
        return [b if h else p for p, b, h in zip(plots, bad, plug)], v

    for d, got, run in ((tmp_path / "a", whole, engine),
                        (tmp_path / "b", cut_, cut)):
        d.mkdir()
        monkeypatch.setattr(sim_inrush.sim_board, "run_engine", run)
        rep, runs = _entry_runs(d, ("C1", "10uF 50V X7R", "C_1210_3225Metric"),
                                inside=True)
        assert not [k for k in rep["known_unknowns"]
                    if k["what"] == "plug-in run"]
        got.update({r["scenario"]: r["peak_v"]["+24V"] for r in runs})
    assert whole and cut_ == pytest.approx(whole, rel=0.01)


def test_hotplug_drops_the_steps_the_engine_diverged_on(tmp_path,
                                                        monkeypatch):
    """PCB-0021-A at 0.2 uH: 4.2 V, at rest for 70 us, then 6.58 V in the last
    picoseconds before the engine gave up, with Gear too. The board never saw
    that. A run whose nets were at rest by then has shown its peak."""
    engine = sim_inrush.sim_board.run_engine
    monkeypatch.setattr(sim_inrush, "HOTPLUG_TMAX", sim_inrush.HOTPLUG_TSTOP)
    rep, whole = _entry_runs(tmp_path / "a", *DAMPED, inside=True)

    def blown(decks, dll, timeout):
        plots, v = engine(decks, dll, timeout)
        out = []
        for p in plots:
            n = int(len(p["time"]) * 0.9)
            end = p["time"][n - 1]
            out.append({k: x[:n] + ([end + 1e-12, end + 2e-12] if k == "time"
                                    else [x[n - 1], 9e3])
                        for k, x in p.items()})
        return out, v

    monkeypatch.setattr(sim_inrush.sim_board, "run_engine", blown)
    rep, runs = _entry_runs(tmp_path / "b", *DAMPED, inside=True)
    for r, w in zip(runs, whole):
        assert r["quit_at_us"] < 95
        assert r["peak_v"]["+24V"] == pytest.approx(w["peak_v"]["+24V"])
    assert not [k for k in rep["known_unknowns"]
                if k["what"] == "plug-in run"]


def _bench(**s):
    return {"voltages": [{"net": "+24V", "voltage": 51}],
            "hotplug": {"supplies": [dict({"net": "+24V"}, **s)]}}


def test_hotplug_stated_supply_replaces_the_nets_peak(tmp_path):
    """PCB-0007-A: +40V is held to 51 V, the peak it rings to, and the
    plug-in rang a 51 V supply up once more. The supply is 36 V."""
    board = [LEAD_ENTRY[0], ("C1", "10uF 100V X7R", "C_2220_5750Metric",
                             {"1": ("+24V", "1"), "2": ("GND", "2")})]
    got = []
    for k, cons in enumerate((
            {"voltages": [{"net": "+24V", "voltage": 51}]},
            _bench(source_v=36, why="bench supply, 36 V max"),
            _bench(cable_l_uh=0.2, cable_r_ohm=[0.3, 0.2], why="10 cm"))):
        d = tmp_path / str(k)
        d.mkdir()
        got.append(_lead(d, board, cons=cons)["hotplug"])
    rail, bench, lead = got
    assert rail["source_v"] == 51 and rail["supplies"] == []
    assert bench["source_v"] == bench["inputs"][0]["source_v"] == 36
    assert {r["source_v"] for r in bench["runs"]} == {36}
    assert {r["source_v"] for r in bench["reversed"]} == {-36}
    assert bench["supplies"] == [{
        "net": "+24V", "source_v": 36, "instead_of_v": 51,
        "cable_r_ohm": 0.08, "cable_l_uh": [0.5, 1, 2],
        "why": "bench supply, 36 V max"}]
    assert lead["source_v"] == 51 and lead["cable_r_ohm"] == 0.2
    assert [r["cable_l_h"] for r in lead["runs"]] == pytest.approx([0.2e-6])


@pytest.mark.parametrize("rows, words", [
    ([{"net": "+5V", "source_v": 5, "why": "x"}], "nothing is plugged in"),
    ([{"net": "+24V", "source_v": 5}], "why is missing"),
    ([{"net": "+24V", "source_v": 0, "why": "x"}], "above 0 V"),
    ([{"net": "+24V", "cable_l_uh": -1, "why": "x"}], "positive numbers"),
    ([{"net": "+24V", "why": "x"}] * 2, "given twice")])
def test_hotplug_refuses_a_supply_it_cannot_use(rows, words):
    plugs = [{"entry": "+24V", "v": 24.0}]
    with pytest.raises(checklib.CheckError, match=words):
        sim_inrush.state_supplies(plugs, {"hotplug": {"supplies": rows}})


def test_hotplug_starts_from_a_dead_board(tmp_path):
    """Nothing but the plug feeds the ring. A 12 V rail held behind a diode
    charged the entry first and hid part of its ring (PCB-0022-A's +3V3); a
    bridge with its gate and switch nets held fed it 14 A (PCB-0018-A)."""
    bare = [LEAD_ENTRY[0], ("C1", "10uF 100V X7R", "C_2220_5750Metric",
                            {"1": ("+24V", "1"), "2": ("GND", "2")})]
    diode = ("D1", "SS34", "D_SMA", {"1": ("+24V", "K"), "2": ("+12V", "A")})
    bridge = [("Q2", "NMOS 60V", "SOIC-8", {"1": ("/SW", "S"), "2": ("/GH", "G"),
                                            "3": ("+24V", "D")}),
              ("Q3", "NMOS 60V", "SOIC-8", {"1": ("GND", "S"), "2": ("/GL", "G"),
                                            "3": ("/SW", "D")})]
    volts = {"voltages": [{"net": n, "voltage": v} for n, v in (
        ("+24V", 24), ("+12V", 12), ("/SW", 24), ("/GH", 34), ("/GL", 10))]}
    got = []
    for k, more in enumerate(([], [diode], bridge)):
        d = tmp_path / str(k)
        d.mkdir()
        got.append(_lead(d, bare + more, cons=volts)["hotplug"])
    alone = [r["peak_v"]["+24V"] for r in got[0]["runs"]]
    assert alone[-1] > 36
    for hp in got[1:]:
        assert [r["quit_at_us"] for r in hp["runs"]] == [None] * 3
        assert [r["peak_v"]["+24V"] for r in hp["runs"]] == \
            pytest.approx(alone, rel=0.02)
    assert [hp["gates_off"] for hp in got] == [[], [], ["Q2", "Q3"]]


def test_idle_gates_are_those_only_a_chip_drives():
    def fet(ref, g, d, s, typ="nmos"):
        return {"ref": ref, "kind": "Q", "type": typ, "nets": [g, d, s],
                "roles": {"G": g, "D": d, "S": s}}

    def res(ref, a, b):
        return {"ref": ref, "kind": "R", "nets": [a, b]}

    elems = [fet("Q1", "GH", "VM", "SW"), res("R1", "GH", "DRV"),  # a driver
             fet("Q2", "G2", "VM", "OUT"), res("R2", "G2", "GND"),  # pulled
             fet("Q3", "G3", "VM", "OUT"), res("R3", "G3", "VIN"),  # entry
             fet("Q4", "G4", "VM", "OUT"), fet("Q5", "G5", "G4", "GND"),
             {"ref": "Q6", "kind": "Q", "type": "npn",
              "nets": ["B6", "VM", "OUT"],
              "roles": {"B": "B6", "C": "VM", "E": "OUT"}}]
    nets = {n for e in elems for n in e["nets"]}
    model = {"elems": elems, "grounds": ["GND"],
             "node": {n: n.lower() for n in nets}}
    # Q4's gate is Q5's drain: that FET decides it, not a chip
    assert sim_inrush.idle_gates(model, {"VIN"}) == ["Q1", "Q5"]


def test_hotplug_runs_through_a_net_fed_by_a_rectifier(tmp_path):
    """Two ceramics behind a Schottky with no junction capacitance made the
    engine quit at 11 us. Every run reaches its end, and the net peaks a
    diode drop under the entry, never over it (PCB-0022-A)."""
    board = [LEAD_ENTRY[0],
             ("C1", "10uF 50V X7R", "C_1210_3225Metric",
              {"1": ("+24V", "1"), "2": ("GND", "2")}),
             ("D1", "SS34", "D_SMA", {"1": ("+5V", "K"), "2": ("+24V", "A")}),
             ("C2", "10uF 10V X5R", "C_0603_1608Metric",
              {"1": ("+5V", "1"), "2": ("GND", "2")}),
             ("C3", "100nF 50V X7R", "C_0603_1608Metric",
              {"1": ("+5V", "1"), "2": ("GND", "2")})]
    rep = _lead(tmp_path, board, cons={"voltages": [
        {"net": "+24V", "voltage": 24}, {"net": "+5V", "voltage": 5}]})
    for r in rep["hotplug"]["runs"]:
        assert r["quit_at_us"] is None, r
        assert r["peak_v"]["+5V"] < r["peak_v"]["+24V"], r


def test_hotplug_fet_peak_current_against_idm(tmp_path):
    for i, (idm, cable_r, fails) in enumerate((
            (-40, None, True), (-400, None, False),
            # the lowest declared resistance is the one judged
            (-40, [2.0, 0.05], True), (-40, 2.0, False))):
        d = tmp_path / str(i)
        d.mkdir()
        rep = _lead(d, LEAD_ENTRY,
                    [("IDM pulsed drain current", idm, "A"),
                     ("VDS drain-source voltage", -200, "V")],
                    {"hotplug": {"cable_r_ohm": cable_r}} if cable_r else {})
        hits = _of(rep, "hotplug_fet_idm")
        assert bool(hits) is fails, (idm, cable_r, rep)
        assert [f["idm"] for f in rep["hotplug"]["fets"]] == [abs(idm)]
        if fails:
            assert hits[0]["refs"] == ["Q1"]
            assert hits[0]["severity"] == "error"
            assert hits[0]["peak_a"] > 40
    d = tmp_path / "none"
    d.mkdir()
    rep = _lead(d, LEAD_ENTRY)
    assert not _of(rep, "hotplug_fet_idm")
    assert any(k["ref"] == "Q1" and k["what"] == "FET pulsed current"
               for k in rep["known_unknowns"])


def test_a_fet_close_under_its_idm_at_plug_in_is_thin(tmp_path):
    """The real current was up to 5 % over the block's on twelve of thirteen
    plots, so a FET with less room than that is named, and passes."""
    def rep(name, idm):
        d = tmp_path / name
        d.mkdir()
        return _lead(d, LEAD_ENTRY,
                     [("IDM pulsed drain current", -idm, "A"),
                      ("VDS drain-source voltage", -200, "V")])
    peak = _of(rep("low", 1), "hotplug_fet_idm")[0]["peak_a"]
    for name, room, thin in (("near", 1.03, True), ("far", 1.08, False)):
        r = rep(name, round(peak * room, 2))
        assert not _of(r, "hotplug_fet_idm")
        hits = [t for t in r.get("thin", []) if t["kind"] == "hotplug_fet_idm"]
        assert bool(hits) is thin, (name, hits)
        if thin:
            assert hits[0]["refs"] == ["Q1"] and "A at plug-in" in hits[0]["msg"]


def test_hotplug_reversed_source_against_bvdss(tmp_path):
    for i, (rows, sev) in enumerate((
            ([("VDS drain-source voltage", -30, "V")], "error"),
            ([("VDS drain-source voltage", -30, "V"),
              ("EAR repetitive avalanche energy", 50, "mJ")], "warning"),
            ([("VDS drain-source voltage", -30, "V"),
              ("EAS single pulse avalanche energy", 50, "mJ")], "error"),
            # the source itself is over BVdss: no EAR rides that out
            ([("VDS drain-source voltage", -20, "V"),
              ("EAR repetitive avalanche energy", 50, "mJ")], "error"),
            ([("VDS drain-source voltage", -100, "V")], None),
            # a threshold's test condition names VDS: not a 3 V FET
            ([("VDS drain-source voltage", -100, "V"),
              ("Gate Threshold Voltage VGS(th), VDS=VGS, ID=-250uA",
               "-1.7 / -2.3 / -3", "V")], None),
            ([("VDS drain-source voltage", -100, "V"),
              ("Vth, VDS = 10 V, ID = 1 mA", "0.8 to 2.0", "V")], None))):
        d = tmp_path / str(i)
        d.mkdir()
        rep = _lead(d, LEAD_ENTRY, rows)
        hits = _of(rep, "hotplug_reverse_overvoltage")
        assert [v["severity"] for v in hits] == ([sev] if sev else []), rows
        assert all(r["source_v"] == -24 for r in rep["hotplug"]["reversed"])
        assert len(rep["hotplug"]["reversed"]) == 3
        if sev:
            assert hits[0]["refs"] == ["Q1"]
            assert 30 < hits[0]["peak_v"] < 50


def test_hotplug_input_caps_against_their_rating(tmp_path):
    def rated(v):
        return [(r, f"1uF {v}V X7R" if r == "C1" else val, fp, pins)
                for r, val, fp, pins in LEAD_ENTRY]

    for v, fails in ((35, True), (100, False)):
        d = tmp_path / str(v)
        d.mkdir()
        hits = _of(_lead(d, rated(v)), "hotplug_cap_overvoltage")
        assert bool(hits) is fails, hits
        if fails:
            assert [(h["refs"], h["severity"], h["rated_v"])
                    for h in hits] == [(["C1"], "error", 35)]
            assert hits[0]["past_rating"] == ["C1"]
            assert "past the rating, size unknown" in hits[0]["msg"]
            # RK4 of the 1 uF alone behind 2 uH, the FET off: 52.4 V
            assert hits[0]["peak_v"] == pytest.approx(52.4, rel=0.02)


def test_hotplug_ceramic_shrinks_as_it_rings(tmp_path):
    """TI SLLY019 Fig 3 and 4: 18 V through 1.5 uH of cable onto 1 uF. The
    50 V part rang to 56.3 V, over twice the supply, which no fixed value
    can; the 100 V part to 32.7. C1 either way round has to read the same."""
    fwd = {"1": ("+18V", ""), "2": ("GND", "")}
    rev = {"1": ("GND", ""), "2": ("+18V", "")}
    for k, (val, fp, pins, meas, tol) in enumerate((
            ("1uF 50V X7R", "C_0603_1608Metric", fwd, 56.31, 0.10),
            ("1uF 50V X7R", "C_0603_1608Metric", rev, 56.31, 0.10),
            ("1uF 100V X7R", "C_1206_3216Metric", fwd, 32.67, 0.15))):
        d = tmp_path / str(k)
        d.mkdir()
        board = [("J1", "Conn_01x02", "PinHeader_1x02",
                  {"1": ("+18V", "Pin_1"), "2": ("GND", "Pin_2")}),
                 ("C1", val, fp, pins)]
        rep = _lead(d, board, cons={
            "voltages": [{"net": "+18V", "voltage": 18}],
            "hotplug": {"cable_r_ohm": 0.042, "cable_l_uh": 1.5}})
        for run in rep["hotplug"]["runs"] + rep["hotplug"]["reversed"]:
            assert run["peak_v"]["+18V"] == pytest.approx(meas, rel=tol)
        assert bool(_of(rep, "hotplug_cap_overvoltage")) is (meas > 50)
        assert any(r["past_rating"] == ["C1"]
                   for r in rep["hotplug"]["runs"]) is (meas > 50)


def test_hotplug_c0g_past_its_rating_keeps_its_peak(tmp_path):
    """A C0G keeps its value at any voltage: over its rating it is a finding
    like any other, and its peak is not called unknown."""
    board = [("J1", "Conn_01x02", "PinHeader_1x02",
              {"1": ("+18V", "Pin_1"), "2": ("GND", "Pin_2")}),
             ("C1", "100nF 25V C0G", "C_1206_3216Metric",
              {"1": ("+18V", ""), "2": ("GND", "")})]
    rep = _lead(tmp_path, board, cons={
        "voltages": [{"net": "+18V", "voltage": 18}],
        "hotplug": {"cable_r_ohm": 0.042, "cable_l_uh": 1.5}})
    hit, = _of(rep, "hotplug_cap_overvoltage")
    assert hit["past_rating"] == []
    assert "size unknown" not in hit["msg"]


def test_hotplug_pin_limit_above_a_ceramic_past_its_rating():
    """A limit under the capacitor's rating is passed for certain; one above
    it may or may not be."""
    import sim_inrush
    run = {"past_rating": {"C1": 50.0, "C2": 100.0}}
    refs, words = sim_inrush._past(run, 76.0, 38.0)
    assert refs == ["C1"] and "is not known" not in words
    refs, words = sim_inrush._past(run, 76.0, 60.0)
    assert refs == ["C1"] and "whether 60 V is reached is not known" in words
    assert sim_inrush._past(run, 45.0, 38.0) == ([], "")


def test_charge_expr_is_the_integral_of_c_eff():
    """The charge a deck gives a ceramic, differentiated, is c_eff at that
    voltage: the generic curve and a maker's table row, either node order."""
    import math

    import mlcc

    def slope(expr, u):
        f = [eval(expr.replace("v(n)", f"({x})"),  # noqa: S307
                  {"atan": math.atan, "pwl": lambda x, *p: _pwl(x, p)})
             for x in (u - 1e-3, u + 1e-3)]
        return (f[1] - f[0]) / 2e-3

    def _pwl(x, p):
        pts = list(zip(p[::2], p[1::2]))
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            if x <= x1:
                return y0 + (x - x0) / (x1 - x0) * (y1 - y0)
        raise AssertionError(x)

    for kw, c, volts in (
            ({"footprint": "C_0603", "value": "1uF 50V X7R",
              "rated_v": 50.0}, 1e-6, (0.5, 18.0, 56.0)),
            ({"footprint": "C_1210", "value": "47uF",
              "mpn": "CL32A476MPJNNNE"}, 47e-6, (0.6, 5.1, 9.9, 14.0))):
        for u in volts:
            want = mlcc.c_eff(c, u, **kw)["c_eff"]
            for x in (u, -u):
                q = mlcc.charge_expr(c, "n", "0", **kw)
                assert slope(q, x) == pytest.approx(want, rel=0.02), x
                q = mlcc.charge_expr(c, "0", "n", **kw)
                assert slope(q, x) == pytest.approx(-want, rel=0.02), x
    for kw in ({"footprint": "CP_Elec_8x10", "value": "220uF"},
               {"footprint": "C_0603", "value": "10nF C0G"}):
        assert mlcc.charge_expr(1e-6, "n", "0", **kw) is None


def test_hotplug_reaches_caps_behind_a_fuse_and_diode(tmp_path):
    board = [
        ("J1", "DC jack", "DC-005", {"1": ("+24V", "1"), "2": ("GND", "2"),
                                     "3": ("GND", "3")}),
        ("F1", "1.5A PTC", "Fuse_1812", {"1": ("+24V", ""),
                                         "2": ("/FUSED", "")}),
        ("D1", "SS54", "D_SMA", {"1": ("/VIN", "K"), "2": ("/FUSED", "A")}),
        ("C1", "1uF 35V X7R", "C_1206", {"1": ("/VIN", ""),
                                         "2": ("GND", "")})]
    rep = _lead(tmp_path, board)
    assert [(v["refs"], v["net"]) for v in rep["violations"]
            if v["kind"] == "hotplug_cap_overvoltage"] == [(["C1"], "/VIN")]
    # the diode keeps the reversed source off everything behind it
    assert max(r["peak_v"]["/VIN"] for r in rep["hotplug"]["reversed"]) < 1


def test_hotplug_skips_a_rail_the_board_makes(tmp_path):
    # the same header on a regulator's output: nothing is plugged in there
    board = [r for r in LEAD_ENTRY if r[0] in ("J1", "C1")] + [
        ("U1", "XYZ5024", "SOT-223", {"1": ("+36V", "VIN"),
                                      "2": ("+24V", "VOUT"),
                                      "3": ("GND", "GND")})]
    rep = _lead(tmp_path, board)
    assert rep["violations"] == []
    assert [(s["connector"], s["rail"]) for s in rep["inputs_skipped"]] == [
        ("J1", "+24V")]


def test_bsc010n04ls_row():
    t = soa.load()
    row = soa.find("BSC010N04LSATMA1", "", "", t)
    assert row and not row.get("generic") and row["tj_max"] == 175
    # diagram 3: ~0.86 A at 40 V for 1 ms -> ~34 W
    assert 25 < soa.soa_power(row, 1e-3) < 45
    assert soa.find("BSC010N04LS6ATMA1", "", "", t) is None


def test_soa_scales_to_the_pulse_vds():
    # #453: BSC010N04LS's zth is its 40 V SOA; at 20 V the part takes twice
    # the power, below the 2 V knee no more than at 2 V
    row = soa.find("BSC010N04LS")
    assert soa.vds_scale(row, 40) == pytest.approx(1.0)
    assert soa.vds_scale(row, 20) == pytest.approx(0.5)
    assert soa.vds_scale(row, 0.5) == pytest.approx(2.0 / 40)
    ts = [k * 1e-5 for k in range(101)]
    ps = [30.0] * len(ts)
    at40 = soa.junction(row, ts, ps, vds=[40.0] * len(ts))
    at20 = soa.junction(row, ts, ps, vds=[20.0] * len(ts))
    assert at40["vds_scaled"] and not soa.junction(row, ts, ps)["vds_scaled"]
    assert at20["tj_peak_c"] - 25 == pytest.approx(
        (at40["tj_peak_c"] - 25) / 2, rel=1e-6)
    assert at20["energy_j"] == at40["energy_j"]
    # a row without soa_vds ignores vds
    ao = soa.find("AO4485")
    assert soa.junction(ao, ts, ps, vds=[5.0] * len(ts))["tj_peak_c"] == \
        soa.junction(ao, ts, ps)["tj_peak_c"]


def test_soa_check_hotswap_uses_the_ramp_vds():
    rc, rep = _cli("soa_check.py", "--fet", "BSC010N04LS", "--hotswap",
                   "--c", "470u", "--v", "16.8", "--t-ramp", "2m")
    assert rep["result"]["vds_scaled"] is True
    # unscaled (40 V basis) this ramp read 256 C
    assert rep["result"]["tj_peak_c"] < 175, rep["result"]
    _rc, at = _cli("soa_check.py", "--fet", "BSC010N04LS", "--at", "1m",
                   "--vds", "20")
    assert at["soa_power_w"] == pytest.approx(2 * 150 / 4.4, rel=1e-3)


# ------------------------------------------------------- mlcc_dcbias floor

def _mlcc_board(tmp_path, cap=("22uF 10V X5R", "C_0805_2012Metric"),
                ldo=None):
    """+3V3 (named rail, 3.3 V) with one cap; ldo=(value, cap) adds an
    LDO from +3V3 onto +1V8 with that one output cap."""
    board = [("J1", "CONN", "Conn", {"1": ("+3V3", "VCC"),
                                     "2": ("GND", "GND")}),
             ("C1", cap[0], cap[1], {"1": ("+3V3", ""), "2": ("GND", "")})]
    if ldo:
        board += [("U9", ldo[0], "X2SON-4", {"4": ("+3V3", "IN"),
                                             "2": ("GND", "GND"),
                                             "1": ("+1V8", "OUT")}),
                  ("C9", ldo[1][0], ldo[1][1], {"1": ("+1V8", ""),
                                                "2": ("GND", "")})]
    return write_net(tmp_path / "b.net", board)


def _mlcc(*args):
    import mlcc_dcbias
    payload, _ = mlcc_dcbias.run([*map(str, args)])
    return payload


def _kinds(p, sev=None):
    return [(v["kind"], v["severity"]) for v in p["violations"]
            if sev is None or v["severity"] == sev]


def test_mlcc_floor_from_constraints_catches_the_issue_case(tmp_path):
    # #1067: 15 uF effective asked; one 22u 0805 X5R 10V at 3.3 V keeps
    # ~15.1 uF typical, ~12.5 uF low: below on the low curve, no --min-c
    net = _mlcc_board(tmp_path)
    cons = tmp_path / "c.json"
    cons.write_text(json.dumps({"power": [
        {"net": "+3V3", "current_a": 0.5, "voltage": 3.3,
         "min_cout": 15e-6}]}))
    p = _mlcc("--net", net, "--constraints", cons)
    assert ("rail_c_below_min", "warning") in _kinds(p)
    assert p["floors"]["+3V3"]["source"].startswith("constraints")
    t = p["rail_totals"]["+3V3"]
    assert 14e-6 < t["c_eff"] < 16e-6 and t["c_eff_low"] < 15e-6
    # the twin: a 10 uF floor holds on the low curve; no finding
    cons.write_text(json.dumps({"power": [
        {"net": "+3V3", "current_a": 0.5, "voltage": 3.3,
         "min_cout": 10e-6}]}))
    p = _mlcc("--net", net, "--constraints", cons)
    assert not _kinds(p, "error") and not _kinds(p, "warning")


def test_mlcc_floor_from_the_regulator_row(tmp_path):
    bad = _mlcc_board(tmp_path, ldo=("TPS7A2018PDQNR",
                                     ("0.47uF 6.3V X5R", "C_0201_0603Metric")))
    p = _mlcc("--net", bad)
    errs = [v for v in p["violations"] if v["kind"] == "rail_c_below_min"]
    assert errs and errs[0]["severity"] == "error"
    assert "U9" in errs[0]["refs"] and errs[0]["net"] == "+1V8"
    good = _mlcc_board(tmp_path, ldo=("TPS7A2018PDQNR",
                                      ("1uF 6.3V X5R", "C_0402_1005Metric")))
    p = _mlcc("--net", good)
    assert not _kinds(p, "error") and not _kinds(p, "warning")
    assert "+1V8" in p["floors"]


def _amp_board(tmp_path, caps):
    """#1567: a TPA3116D2 on USB_VBUS (20 V from USB PD) with these
    [(value, footprint)] capacitors from PVCC to GND."""
    board = [("J1", "CONN", "Conn", {"1": ("USB_VBUS", "VBUS"),
                                     "2": ("GND", "GND")}),
             ("U1", "TPA3116D2", "HTSSOP-32", {
                 "18": ("USB_VBUS", "PVCC"), "19": ("USB_VBUS", "PVCC"),
                 "31": ("USB_VBUS", "PVCC"), "32": ("USB_VBUS", "PVCC"),
                 "17": ("USB_VBUS", "AVCC"), "9": ("GND", "GND"),
                 "22": ("GND", "GND")})]
    board += [(f"C{i}", v, fp, {"1": ("USB_VBUS", ""), "2": ("GND", "")})
              for i, (v, fp) in enumerate(caps, 1)]
    return write_net(tmp_path / "amp.net", board)


def test_mlcc_class_d_pvcc_bulk_floor(tmp_path):
    # #1567: the outside amp's PVCC: 2x10u 1206 + 0.47u, 25 V X5R, no
    # bulk; ~9 uF at 20 V against the datasheet's 100 uF or greater
    bad = _amp_board(tmp_path, [("10uF 25V X5R", "C_1206_3216Metric")] * 2
                     + [("0.47uF 25V X5R", "C_0603_1608Metric")])
    p = _mlcc("--net", bad, "--rail", "USB_VBUS=20")
    errs = [v for v in p["violations"] if v["kind"] == "rail_c_below_min"]
    assert errs and errs[0]["severity"] == "error", _kinds(p)
    assert errs[0]["net"] == "USB_VBUS" and "U1" in errs[0]["refs"]
    fl = p["floors"]["USB_VBUS"]
    assert fl["min_c"] == 100e-6 and "TPA3116D2 CBULK" in fl["source"]
    # the twin: a 220 uF electrolytic (no DC-bias loss) holds it
    good = _amp_board(tmp_path, [("10uF 25V X5R", "C_1206_3216Metric")] * 2
                      + [("220uF 35V", "CP_Elec_8x10")])
    p = _mlcc("--net", good, "--rail", "USB_VBUS=20")
    assert not _kinds(p, "error") and not _kinds(p, "warning"), _kinds(p)


def test_pin_part_missing_class_d_pvcc_bulk(tmp_path):
    # #1567: netlist_audit judges the same row nominally, summed per net
    import netlist_audit
    specs = [r for r in netlist_audit.load_pin_requirements()
             if r["mpn"] == "TPA3116D2"]
    assert specs and specs[0]["requires"][0]["bulk"] is True

    def miss(caps):
        parsed = netlist_audit.parse_netlist(_amp_board(tmp_path, caps))
        viol, _ = netlist_audit.audit(parsed, {}, None,
                                      pin_requirements=specs)
        return [v for v in viol if v["kind"] == "pin_part_missing"]
    v = miss([("10uF 25V X5R", "C_1206_3216Metric")] * 2)
    assert v and "below its 100 uF minimum" in v[0]["msg"] and \
        "mlcc_dcbias judges it derated" in v[0]["msg"]
    assert not miss([("100uF 35V", "CP_Elec_6.3x7.7")] * 2)


def test_mlcc_no_floor_is_not_judged_and_50pct_is_info(tmp_path):
    # an LDO with no pin_requirements row: its rail is not judged; a part
    # under the generic 50 % line with no floor is info, not a warning
    net = _mlcc_board(tmp_path, cap=("10uF 6.3V X5R", "C_0402_1005Metric"),
                      ldo=("XYZ123LDO", ("1uF 6.3V X5R",
                                          "C_0402_1005Metric")))
    p = _mlcc("--net", net)
    assert any(s.startswith("+1V8: fed by U9") for s in p["not_judged"])
    assert not _kinds(p, "warning") and not _kinds(p, "error")
    assert ("cap_dc_bias_low", "info") in _kinds(p)


def test_mlcc_min_c_overrides_and_run_contract(tmp_path):
    import mlcc_dcbias
    net = _mlcc_board(tmp_path)
    payload, out = mlcc_dcbias.run(["--net", str(net), "--min-c",
                                    "+3V3=20u", "--out", "x.json"])
    assert out == "x.json"
    assert payload["floors"]["+3V3"]["source"] == "--min-c"
    assert ("rail_c_below_min", "error") in _kinds(payload)


def _vcc_board(tmp_path, cap, vcc_net="VCC"):
    """#1610: an LM5017 off +12V with one capacitor (value, footprint)
    from its VCC pin to RTN; its row asks 1 uF there, no `effective`."""
    board = [("J1", "CONN", "Conn", {"1": ("+12V", "VIN"),
                                     "2": ("GND", "GND")}),
             ("U1", "LM5017MRE/NOPB", "SOIC-8", {
                 "1": ("GND", "RTN"), "2": ("+12V", "VIN"),
                 "8": (vcc_net, "VCC")}),
             ("C1", cap[0], cap[1], {"1": (vcc_net, ""), "2": ("GND", "")})]
    return write_net(tmp_path / "vcc.net", board)


def _pin_warn(p):
    return [v for v in p["violations"] if v["kind"] == "pin_cap_dc_bias_low"]


def test_mlcc_pin_cap_value_derated_under_70pct(tmp_path):
    # #1610: 1 uF 0402 16 V X5R on the 7.6 V VCC keeps ~0.35 uF on the low
    # curve, under 70 % of the 1 uF the LM5017 row asks: a warning, though
    # the row is a plain value (pin_part_missing passes it nominally)
    p = _mlcc("--net", _vcc_board(tmp_path, ("1uF 16V X5R",
                                             "C_0402_1005Metric")),
              "--rail", "VCC=7.6")
    w = _pin_warn(p)
    assert len(w) == 1 and w[0]["severity"] == "warning", _kinds(p)
    assert w[0]["net"] == "VCC" and w[0]["refs"] == ["C1", "U1"]
    assert w[0]["nominal_c"] == 1e-6 and w[0]["c_eff_low"] < 0.7e-6
    assert "LM5017 CVCC" in w[0]["req_source"]
    assert "VCC" not in p["floors"]
    # the twin: 1 uF 0805 25 V X7R keeps ~0.9 uF low; no finding
    p = _mlcc("--net", _vcc_board(tmp_path, ("1uF 25V X7R",
                                             "C_0805_2012Metric")),
              "--rail", "VCC=7.6")
    assert not _pin_warn(p) and not _kinds(p, "warning"), _kinds(p)


def test_mlcc_pin_cap_value_nominal_short_or_dc_unknown(tmp_path):
    # a 0.1 uF part is short before any derating: pin_part_missing's, not
    # this rule's; a VCC net with no known DC is not judged, and says so
    p = _mlcc("--net", _vcc_board(tmp_path, ("100nF 16V X7R",
                                             "C_0402_1005Metric")),
              "--rail", "VCC=7.6")
    assert not _pin_warn(p)
    p = _mlcc("--net", _vcc_board(tmp_path, ("1uF 16V X5R",
                                             "C_0402_1005Metric"),
                                  vcc_net="Net-(U1-VCC)"))
    assert not _pin_warn(p)
    assert any(s.startswith("Net-(U1-VCC): U1 LM5017 CVCC") and
               "DC is unknown" in s for s in p["not_judged"]), p["not_judged"]


# ------------------------------------------------------ mlcc_dcbias ceiling

def _ldo_window_board(tmp_path, out_caps, far_caps=(), link=None):
    """gap 10: an LP5907 (0.7-10 uF effective COUT) from +5V onto 3V3_RF
    with these [(value, footprint)] caps; far_caps sit on 3V3_RF_A, reached
    through `link` (ref, value, footprint)."""
    board = [("J1", "CONN", "Conn", {"1": ("+5V", "VCC"),
                                     "2": ("GND", "GND")}),
             ("U1", "LP5907MFX-3.3", "SOT-23-5", {
                 "1": ("+5V", "IN"), "3": ("+5V", "EN"),
                 "2": ("GND", "GND"), "5": ("3V3_RF", "OUT")})]
    board += [(f"C{i}", v, fp, {"1": ("3V3_RF", ""), "2": ("GND", "")})
              for i, (v, fp) in enumerate(out_caps, 1)]
    if link:
        board.append((link[0], link[1], link[2], {"1": ("3V3_RF", ""),
                                                  "2": ("3V3_RF_A", "")}))
    board += [(f"C{i}", v, fp, {"1": ("3V3_RF_A", ""), "2": ("GND", "")})
              for i, (v, fp) in enumerate(far_caps, 20)]
    return write_net(tmp_path / "ldo.net", board)


def test_mlcc_ceiling_catches_the_vna_ldo_rail(tmp_path):
    # vna PARTS-2: 3V3_RF on an LP5907 carried 10u + 3x4.7u + 2x1u + 8x0.1u
    # (26.9 uF nominal, ~16.5 uF at 3.3 V) against its 10 uF maximum
    caps = ([("10uF 10V X5R", "C_0805_2012Metric")]
            + [("4.7uF 10V X5R", "C_0603_1608Metric")] * 3
            + [("1uF 10V X5R", "C_0402_1005Metric")] * 2
            + [("100nF 16V X7R", "C_0402_1005Metric")] * 8)
    p = _mlcc("--net", _ldo_window_board(tmp_path, caps),
              "--rail", "3V3_RF=3.3")
    errs = [v for v in p["violations"] if v["kind"] == "rail_c_above_max"]
    assert errs and errs[0]["severity"] == "error", _kinds(p)
    assert errs[0]["net"] == "3V3_RF" and "U1" in errs[0]["refs"]
    assert errs[0]["c_nom"] == pytest.approx(26.9e-6)
    assert 10e-6 < errs[0]["c_eff"] < errs[0]["c_nom"]
    cl = p["ceilings"]["3V3_RF"]
    assert cl["max_c"] == 10e-6 and "LP5907 COUT" in cl["source"]
    # the floor from the same row holds: no rail_c_below_min
    assert "rail_c_below_min" not in [k for k, _ in _kinds(p)]


def test_mlcc_ceiling_quiet_inside_the_window(tmp_path):
    # one 10 uF X5R 0603 6.3 V at 0 V bias is 10 uF: inside 1-10 uF
    import mlcc
    r = mlcc.c_eff(10e-6, 0.0, footprint="C_0603_1608Metric", value="10uF",
                   text="X5R", rated_v=6.3, table=mlcc.load_table())
    assert r["c_eff"] == pytest.approx(10e-6, rel=0.01)
    p = _mlcc("--net", _ldo_window_board(
        tmp_path, [("10uF 6.3V X5R", "C_0603_1608Metric")]),
        "--max-c", "3V3_RF=10u", "--min-c", "3V3_RF=1u",
        "--rail", "3V3_RF=3.3")
    assert not _kinds(p, "error") and not _kinds(p, "warning"), _kinds(p)
    assert p["ceilings"]["3V3_RF"]["source"] == "--max-c"
    # two 1 uF on the LP5907's own row: quiet too
    p = _mlcc("--net", _ldo_window_board(
        tmp_path, [("1uF 10V X5R", "C_0402_1005Metric")] * 2),
        "--rail", "3V3_RF=3.3")
    assert not _kinds(p, "error") and not _kinds(p, "warning"), _kinds(p)


def test_mlcc_ceiling_counts_across_a_ferrite_and_a_0r(tmp_path):
    # 4.7u on the LDO plus 2x4.7u behind a bead: over 10 uF only together
    near = [("4.7uF 10V X7R", "C_0805_2012Metric")]
    far = [("4.7uF 10V X7R", "C_0805_2012Metric")] * 2
    alone = _mlcc("--net", _ldo_window_board(tmp_path, near, far),
                  "--rail", "3V3_RF=3.3")
    assert "rail_c_above_max" not in [k for k, _ in _kinds(alone)]
    for link in (("FB1", "600R@100MHz", "L_0603_1608Metric"),
                 ("L2", "BLM18PG221", "L_0603_1608Metric"),
                 ("L3", "600R", "L_0603_1608Metric"),
                 ("E1", "120R", "L_0603_1608Metric"),
                 ("L4", "1uH", "L_0805_2012Metric"),
                 ("R5", "0R", "R_0402_1005Metric")):
        p = _mlcc("--net", _ldo_window_board(tmp_path, near, far, link),
                  "--rail", "3V3_RF=3.3")
        errs = [v for v in p["violations"]
                if v["kind"] == "rail_c_above_max"]
        assert errs, (link, _kinds(p))
        assert errs[0]["via"] == {"C20": [link[0]], "C21": [link[0]]}
        assert f"C20 via {link[0]}" in errs[0]["msg"]
    # a 10 ohm resistor is not a link
    for link in (("R5", "10R", "R_0402_1005Metric"),):
        p = _mlcc("--net", _ldo_window_board(tmp_path, near, far, link),
                  "--rail", "3V3_RF=3.3")
        assert "rail_c_above_max" not in [k for k, _ in _kinds(p)], link


def test_mlcc_ceiling_walk_stops_at_other_rails(tmp_path):
    import mlcc_dcbias
    near = [("4.7uF 10V X7R", "C_0805_2012Metric")]
    big = [("22uF 10V X5R", "C_0805_2012Metric")]
    # a 0R bypassing the LDO from +5V: +5V's 22u is not the LDO's load,
    # whether +5V's DC is known (5 V) or not (it is the LDO's IN net)
    for rails, in_fn in ((["--rail", "3V3_RF=3.3", "--rail", "+5V=5"], "IN"),
                         (["--rail", "3V3_RF=3.3"], "IN"),
                         (["--rail", "3V3_RF=3.3"], "VCC")):
        board = sim_board_like(tmp_path, near, big)
        board.write_text(board.read_text().replace(
            '(pinfunction "IN")', f'(pinfunction "{in_fn}")'))
        p = _mlcc("--net", board, *rails)
        assert "rail_c_above_max" not in [k for k, _ in _kinds(p)], \
            (rails, _kinds(p))
    # a buck's power inductor touches SW: never a link, whatever its
    # description says
    b = {"comps": {
        "U2": {"ref": "U2", "kind": "U", "value": "TPS62", "pins": {
            "1": {"net": "SW", "fn": ["SW"]}}},
        "L5": {"ref": "L5", "kind": "L", "value": "4.7uH", "pins": {
            "1": {"net": "SW", "fn": []}, "2": {"net": "3V3", "fn": []}}}}}
    assert not mlcc_dcbias._is_link(b["comps"]["L5"],
                                    mlcc_dcbias._sw_nets(b))


def sim_board_like(tmp_path, near, plus5):
    """the LDO board with `plus5` caps on +5V and R9 0R from +5V to 3V3_RF"""
    board = [("J1", "CONN", "Conn", {"1": ("+5V", "VCC"),
                                     "2": ("GND", "GND")}),
             ("U1", "LP5907MFX-3.3", "SOT-23-5", {
                 "1": ("+5V", "IN"), "3": ("+5V", "EN"),
                 "2": ("GND", "GND"), "5": ("3V3_RF", "OUT")}),
             ("R9", "0R", "R_0402_1005Metric", {"1": ("+5V", ""),
                                                "2": ("3V3_RF", "")})]
    board += [(f"C{i}", v, fp, {"1": ("3V3_RF", ""), "2": ("GND", "")})
              for i, (v, fp) in enumerate(near, 1)]
    board += [(f"C{i}", v, fp, {"1": ("+5V", ""), "2": ("GND", "")})
              for i, (v, fp) in enumerate(plus5, 30)]
    return write_net(tmp_path / "bypass.net", board)


def test_mlcc_ceiling_warns_when_the_rail_dc_is_unknown(tmp_path):
    # 3x22u on an LP5907 output with no rail voltage: 66 uF nominal
    # (a plain "LP5907" value and a net named VLDO give no voltage)
    caps = [("22uF 10V X5R", "C_0805_2012Metric")] * 3
    net = _ldo_window_board(tmp_path, caps)
    net.write_text(net.read_text().replace("LP5907MFX-3.3", "LP5907")
                   .replace("3V3_RF", "VLDO"))
    p = _mlcc("--net", net)
    w = [v for v in p["violations"] if v["kind"] == "rail_c_above_max"]
    assert w and w[0]["severity"] == "warning", _kinds(p)
    assert w[0]["dc_unknown"] == ["C1", "C2", "C3"]
    assert "not judged" in w[0]["msg"]


def test_mlcc_ceiling_from_constraints_and_rows_without_effective(tmp_path):
    import constraints_lint
    f = tmp_path / "constraints.json"
    f.write_text(json.dumps({"power": [
        {"net": "+3V3", "current_a": 0.5, "voltage": 3.3,
         "max_cout": 10e-6}]}))
    vios, _ = constraints_lint.lint_file(f)
    assert vios == []
    net = _mlcc_board(tmp_path)   # one 22u 0805 at 3.3 V, ~15 uF
    p = _mlcc("--net", net, "--constraints", f)
    assert ("rail_c_above_max", "error") in _kinds(p)
    # BQ24074 OUT 4.7-47 uF has no `effective`: no ceiling from it
    import mlcc_dcbias
    reqs = [r for r in mlcc_dcbias.load_pin_requirements()
            if r["mpn"] == "BQ24074"]
    board = {"comps": {"U1": {"ref": "U1", "kind": "U", "value": "BQ24074",
                              "pins": {"1": {"net": "SYS", "fn": ["OUT"]}}}}}
    assert mlcc_dcbias.regulator_ceilings(board, {}, reqs) == {}


def test_constraints_lint_knows_min_cout(tmp_path):
    import constraints_lint
    f = tmp_path / "constraints.json"
    f.write_text(json.dumps({"power": [
        {"net": "+3V3", "current_a": 0.5, "voltage": 3.3,
         "min_cout": 15e-6}]}))
    vios, _ = constraints_lint.lint_file(f)
    assert vios == []


def test_ldo_mutant_twin_is_quiet(tmp_path):
    sys.path.insert(0, str(REPO / "tests" / "golden" / "mutations"))
    import ldo_cout_derated_below_min as m
    for quiet, bad in ((False, True), (True, False)):
        net = tmp_path / f"q{int(quiet)}.net"
        net.write_text(m.netlist(quiet=quiet), encoding="utf-8")
        p = _mlcc("--net", net)
        hit = [v for v in p["violations"] if v["kind"] == "rail_c_below_min"
               and "U97" in v["refs"]]
        assert bool(hit) is bad


_MPN_NET = """(export (version "E") (components
 (comp (ref "J1") (value "CONN") (footprint "Conn"))
 (comp (ref "C1") (value "22uF") (footprint "C_0805_2012Metric")
  (fields (field (name "MPN") "GRM21BR60G226ME39L"))))
 (nets (net (code "1") (name "+3V3")
  (node (ref "J1") (pin "1") (pinfunction "VCC") (pintype "passive"))
  (node (ref "C1") (pin "1") (pinfunction "") (pintype "passive")))
 (net (code "2") (name "GND")
  (node (ref "J1") (pin "2") (pinfunction "GND") (pintype "passive"))
  (node (ref "C1") (pin "2") (pinfunction "") (pintype "passive")))))
"""


def _mlcc_by_mpn(tmp_path, row_mpn):
    """C1 says only "22uF" on the board; its MPN is a netlist field. The
    parts.json row has no refdes: only an MPN (written lower case) with a
    4 V rating and X5R. A 10 uF floor on +3V3 at 3.3 V (#1260)."""
    net = tmp_path / "b.net"
    net.write_text(_MPN_NET, encoding="utf-8")
    parts = tmp_path / "parts"
    parts.mkdir(exist_ok=True)
    (parts / "parts.json").write_text(json.dumps({"parts": [
        {"mpn": row_mpn, "attributes": [
            {"name": "Voltage Rated", "value": "4V"},
            {"name": "Dielectric", "value": "X5R"}]}]}))
    cons = tmp_path / "c.json"
    cons.write_text(json.dumps({"power": [
        {"net": "+3V3", "current_a": 0.5, "voltage": 3.3,
         "min_cout": 10e-6}]}))
    return _mlcc("--net", net, "--parts", parts, "--constraints", cons)


def test_mlcc_row_matched_by_mpn_finds_the_4v_cap(tmp_path):
    # planted: a 4 V 22 uF X5R at 3.3 V keeps well under 10 uF; the row
    # reaches C1 only through its MPN, so before #1260 it went unread
    p = _mlcc_by_mpn(tmp_path, "grm21br60g226me39l")
    assert ("rail_c_below_min", "warning") in _kinds(p)
    assert ("cap_dc_bias_low", "warning") in _kinds(p)
    c1 = next(c for c in p["capacitors"] if c["ref"] == "C1")
    assert c1["rated_v"] == 4.0
    assert not any("parts.json row" in k["what"] for k in p["known_unknowns"])


def test_mlcc_row_with_an_mpn_on_no_part_stays_quiet_and_is_listed(tmp_path):
    # the twin: the same row under an MPN no part carries reaches nothing;
    # C1 is judged on the generic curve (no finding) and the row is named
    p = _mlcc_by_mpn(tmp_path, "NOPE123")
    assert not _kinds(p, "error") and not _kinds(p, "warning")
    c1 = next(c for c in p["capacitors"] if c["ref"] == "C1")
    assert c1["rated_v"] is None
    assert any(k["what"] == "parts.json row NOPE123"
               for k in p["known_unknowns"])


def test_mlcc_floor_on_a_rail_of_unknown_dc_is_not_judged():
    # glasgow revD0/D1 VDDA (corpus sweep): U19 TPS7A20 states 0.47 uF,
    # 25 uF nominal sits on the rail but its DC is not named. That is
    # not_judged, not a missing-capacitor error; a rail with no cap is.
    import mlcc_dcbias
    caps = [{"ref": "C24", "nets": ["GND", "VDDA"], "vdc": None,
             "c_nom": 4.7e-6, "kind": "class2"}]
    fl = {"VDDA": {"min_c": 0.47e-6, "source": "U19 row", "refs": ["U19"]}}
    skipped = []
    vios, _ = mlcc_dcbias.findings(caps, fl, skipped)
    assert vios == [] and skipped and skipped[0].startswith("VDDA:")
    vios, _ = mlcc_dcbias.findings([], fl, [])
    assert [(v["kind"], v["severity"]) for v in vios] == [
        ("rail_c_below_min", "error")]


def test_a_plug_in_peak_with_too_little_room_is_thin(tmp_path):
    """Two 470 nF parts ring to twice 24 V: 63 V holds them with 20 % of
    room, under the 35 % the simulation needs; 100 V has it. Both parts are in
    one entry."""
    def board(volts):
        return [LEAD_ENTRY[0], *LEAD_ENTRY[2:], *(
            (c, f"470nF {volts}V X7R", "C_1206_3216Metric",
             {"1": ("+24V", ""), "2": ("GND", "")}) for c in ("C1", "C4"))]
    got = {}
    for volts in (35, 63, 100):
        d = tmp_path / str(volts)
        d.mkdir()
        rep = _lead(d, board(volts))
        got[volts] = [t for t in rep.get("thin", [])
                      if t["kind"] == "hotplug_cap" and "C1" in t["refs"]]
        assert bool(_of(rep, "hotplug_cap_overvoltage")) is (volts == 35)
    assert got[35] == got[100] == []
    [t] = got[63]
    assert t["want"] == pytest.approx(63 / 1.35, rel=1e-3)
    assert t["want"] < t["value"] <= t["limit"] == 63
    assert t["refs"] == ["C1", "C4"]
    assert "35%" in t["msg"] and "C1, C4 see" in t["msg"]


def test_the_kinds_of_thin_pass_sim_inrush_lists():
    """A pin, a reversed FET and the source's contract, each once inside its
    margin and once outside."""
    def source(amps):
        return sim_inrush.thin_contract(
            [{"scenario": "a", "src_peak_a": 0.1, "switches": {"U1": {}}},
             {"scenario": "b", "src_peak_a": amps, "switches": {"U2": {}}}],
            3.0)
    assert source(2.0) == [] == source(3.1)
    [t] = source(2.5)
    assert (t["refs"], t["scenario"], t["value"]) == (["U2"], "b", 2.5)
    assert t["want"] == pytest.approx(3 / 1.4, rel=1e-3)
    for rule, kind in (("plug", "hotplug_pin"), ("plug", "hotplug_fet_vds")):
        def one(v):
            return sim_inrush._thin(kind, rule, ["U1"], "+24V", "s", v, 40.0,
                                    "U1 sees {} V")
        assert one(29.0) == [] == one(41.0)
        assert [x["kind"] for x in one(31.0)] == [kind]


# A motor driver in small: the supply lands on a solder pad, an ideal-diode
# FET sits behind it, and a gate driver switches one half bridge. The gate
# nets and the phase carry a voltages row, as spacing and ratings need.
def _n(ref, d, g, s):
    return (ref, "AO3400A", "SOT-23", {"1": (g, "G"), "2": (s, "S"), "3": (d, "D")})


MOTOR = [
    ("TP1", "VM_IN", "SolderWirePad_1x01", {"1": ("VM_IN", "")}),
    ("TP2", "GND", "SolderWirePad_1x01", {"1": ("GND", "")}),
    _n("Q9", "VM", "/IDG", "VM_IN"),
    ("U1", "LM74500-Q1", "SOT-23-8", {"1": ("VM_IN", "A"), "2": ("/IDG", "GATE"), "3": ("GND", "GND")}),
    ("C1", "470uF", "CP_Elec_10x10", {"1": ("VM", ""), "2": ("GND", "")}),
    _n("Q2", "VM", "/GH", "/PH"), _n("Q3", "/PH", "/GL", "GND"),
    ("R1", "22", "R_0402", {"1": ("/HO", ""), "2": ("/GH", "")}),
    ("R2", "10k", "R_0402", {"1": ("/GH", ""), "2": ("/PH", "")}),
    ("U2", "DRIVER", "QFN-32", {"1": ("VM", "VM"), "2": ("GND", "GND"), "3": ("/HO", "GHA"),
                                "4": ("/GL", "GLA"), "5": ("/PH", "SHA")})]
MOTOR_V = {"VM_IN": 45.0, "VM": 45.0, "/PH": 45.0, "/GH": 57.0, "/GL": 12.0}
MOTOR_CONS = {
    "voltages": [{"net": n, "voltage": v} for n, v in MOTOR_V.items()],
    "hotplug": {"supplies": [{"net": "VM_IN", "source_v": 24, "why": "requirements: 24 V"}]}}


def _model(tmp_path, rows, volts):
    import sim_board
    b = sim_board.load_board(write_net(tmp_path / "b.net", rows))
    rails = {n: (v, "test") for n, v in volts.items()}
    return b, sim_board.build_model(b, {}, rails), rails


def test_a_gate_the_driver_switches_is_no_supply(tmp_path):
    """PCB-0018-A: 57 V listed on a high side's gate net was held there as a
    supply, and the check itself turned the motor FETs on."""
    b, model, rails = _model(tmp_path, MOTOR, MOTOR_V)
    assert sim_inrush.entry_net(b, model, [], None, MOTOR_CONS) == "VM_IN"
    assert [s["ref"] for s in sim_inrush.reverse_fets(model, "VM_IN")] == ["Q9"]
    sws = sim_inrush.find_switches(b, {}, rails, model, soa.load(), "VM_IN")
    assert [s["ref"] for s in sws] == ["Q2"]
    gates = sim_inrush.driven_gates(b, model, rails, sws)
    assert gates == {"Q2": {"nets": {"/GH", "/HO"}, "on_v": None}}


def test_a_listed_gate_of_a_single_switch_turns_on_with_the_firmware(tmp_path):
    """A charge pump's gate on a plain high side: off, then its row's voltage
    over the source. A rail with its own capacitors stays a supply, and so
    does a gate no chip is on."""
    rows = [r for r in MOTOR if r[0] != "Q3"]

    def gates(*more, drop=()):
        b, model, rails = _model(tmp_path, [r for r in [*rows, *more] if r[0] not in drop], MOTOR_V)
        sws = sim_inrush.find_switches(b, {}, rails, model, soa.load(), "VM_IN")
        return {r: g["on_v"] for r, g in sim_inrush.driven_gates(b, model, rails, sws).items()}
    assert gates() == {"Q2": 12.0}
    assert gates(("C2", "10uF", "C_0805", {"1": ("/GH", ""), "2": ("GND", "")})) == {}
    assert gates(drop=("U2",)) == {}


@pytest.mark.parametrize("rows,entry,usb", [
    (MOTOR, "VM_IN", False), ([USB_C_J1, *CERAMIC_ENTRY[1:]], "VBUS", True)])
def test_only_a_usb_entry_has_a_contract_to_default_to(tmp_path, rows, entry, usb):
    b, model, _r = _model(tmp_path, rows, {entry: 20.0})
    assert sim_inrush.usb_fed(b, model, entry) is usb


def test_a_plug_in_passes_a_driven_fet_by_its_body_diode_alone(tmp_path):
    """The driver has no supply yet, so its FET's channel is open. The body
    diode of an ideal diode points in; the bridge's points back."""
    b, model, _r = _model(tmp_path, MOTOR, MOTOR_V)
    nets, fets, undriven = sim_inrush.plug_path(b, model, "VM_IN")
    assert "VM" in nets and "/PH" not in nets
    assert [e["ref"] for e in fets] == ["Q9"]
    assert [e["ref"] for e in undriven] == ["Q2"]


def test_a_motor_board_on_a_bench_supply_is_quiet(tmp_path):
    """End to end: 24 V on the pad, nothing through the bridge with the
    firmware off, no 3 A limit on a supply that has no contract."""
    rep = _lead(tmp_path, MOTOR, cons=MOTOR_CONS)
    assert rep["entry"] == "VM_IN"
    assert (rep["contract"]["v"], rep["contract"]["a"]) == (24, None)
    assert not [v for v in rep["violations"] if v["kind"] in ("switch_on_fw_off", "pd_overcurrent")]
    for sc in rep["scenarios"]:
        assert sc["switches"]["Q2"]["i_peak_a"] < 1e-3, sc["scenario"]
    assert max(s["src_peak_a"] for s in rep["scenarios"]) > 6.0
    assert "source current" in {u["what"] for u in rep["known_unknowns"]}


def test_two_listed_nets_across_a_choke_still_solve(tmp_path):
    """A buck's switch node listed for its peak: held beside its output, the
    choke shorted two sources and the matrix was singular."""
    buck = [("L1", "10uH", "L_1210", {"1": ("/SW", ""), "2": ("+5V", "")}),
            ("C5", "22uF", "C_1206", {"1": ("+5V", ""), "2": ("GND", "")})]
    rep = _lead(tmp_path, [*MOTOR, *buck], cons=dict(MOTOR_CONS, voltages=[
        *MOTOR_CONS["voltages"], {"net": "/SW", "voltage": 45}, {"net": "+5V", "voltage": 5}]))
    assert rep["scenarios"] and "error" not in rep

"""The block benches run end to end in ngspice (skipped without it).

Nominal runs only (tolerance off), each against a value it must reproduce:
a first-order RC's corner, a buck's set point and loop, a TVS clamp under
its own rated pulse, and a sequenced pair's order.
"""
import math

import pytest

from eng import sim
from eng.sim import blocks
from eng.sim.bench import run_bench

try:
    SOLVER = sim.get("ngspice")
    UP = SOLVER.available()
except Exception:  # noqa: BLE001 - no solver is a skip, not a failure
    UP = False
pytestmark = pytest.mark.skipif(not UP, reason="ngspice library not found "
                                "(set ENG_NGSPICE_LIB)")
NOM = {"analysis": None}


def run(kind, p):
    r = run_bench(blocks.bench(kind, {**p, "tolerance": NOM}), solver=SOLVER,
                  workers=2)
    assert r["status"] != "error", r.get("error")
    return r


def test_stage_rc_corner():
    r, c = 1e3, 1e-7
    out = run("stage", {"in": "IN", "out": "OUT", "temps": [25], "parts": [
        {"ref": "R1", "kind": "R", "nodes": ["IN", "OUT"], "value": r},
        {"ref": "C1", "kind": "C", "nodes": ["OUT", "GND"], "value": c,
         "dielectric": "C0G"}]})
    n = out["nominal"]
    assert n["ac_gain_db"] == pytest.approx(0, abs=0.01)
    # band_edges reads -3 dB, which is 0.9976 of the half-power corner
    assert n["ac_f_hi_hz"] == pytest.approx(
        math.sqrt(10 ** 0.3 - 1) / (2 * math.pi * r * c), rel=0.01)


def test_buck_regulates_and_has_a_loop():
    out = run("regulator", {"topology": "buck", "vin": 12, "vout": 3.3,
                            "iout": 2, "l": 4.7e-6, "cout": 22e-6,
                            "fsw": 1e6, "isat": 3.5})
    n = out["nominal"]
    assert n["vout_ss"] == pytest.approx(3.3, rel=0.02)
    assert 0 < n["t_start"] < 0.01
    assert n["loop_fc_hz"] == pytest.approx(1e5, rel=0.5)  # designed at fsw/10
    assert 30 < n["loop_pm_deg"] < 120


def test_tvs_clamps_a_surge():
    out = run("protect", {
        "line": "VBUS_IN", "temps": [25],
        "protected": {"node": "PIN", "rail": None, "vmax": 12, "c": 10e-12},
        "parts": [{"ref": "R1", "kind": "R", "nodes": ["VBUS_IN", "PIN"],
                   "value": 0.01}],
        "clamps": [{"ref": "D1", "nodes": ["VBUS_IN", "GND"], "vbr_min": 6.4,
                    "vbr_max": 7.07, "it": 10e-3, "vc": 9.2, "ipp": 43.5,
                    "cj": 1e-9, "vrwm": 5.0, "esd_kv": 30}],
        "v_work": 5.0, "esd": None, "surge": {"kv": 0.05, "z": 2}})
    n = out["nominal"]
    # 50 V behind 2 ohm drives at most 25 A, under the 43.5 A rating: the
    # pin sits between breakdown and the rated clamp voltage
    assert 6.4 < n["surge_vpin_p"] < 9.2
    assert 10 < n["surge_d1_ipk"] < 25
    assert n["d1_standoff"] == pytest.approx(0.0)
    assert out["status"] == "pass"


def test_tvs_overstressed_is_a_finding():
    out = run("protect", {
        "line": "L", "temps": [25],
        "protected": {"node": "L", "rail": None, "vmax": 12},
        "clamps": [{"ref": "D1", "nodes": ["L", "GND"], "vbr_min": 6.4,
                    "vbr_max": 7.07, "it": 10e-3, "vc": 9.2, "ipp": 43.5,
                    "vrwm": 5.0}],
        "v_work": 5.0, "esd": None, "surge": {"kv": 0.5, "z": 2}})
    # 500 V behind 2 ohm is about 240 A into a 43.5 A part: a finding with
    # the margin, not an error
    assert out["status"] == "finding"
    bad = {m["measure"] for m in out["checks"] if not m["ok"]}
    assert {"surge_d1_ipk", "surge_vpin_p"} <= bad


def test_sequence_follows_power_good():
    out = run("sequence", {"vin": 5.0, "rails": [
        {"name": "+3V3", "vout": 3.3, "tss": 1e-3, "pg_delay": 0.2e-3},
        {"name": "+1V8", "vout": 1.8, "input": "+3V3", "tss": 0.5e-3,
         "en": {"node": "PG:+3V3"}}], "order": [["+3V3", "+1V8"]]})
    n = out["nominal"]
    # "+3V3" is not an identifier: ident() makes it "_3v3"
    assert n["gap__3v3__1v8"] > 0.15e-3
    assert n["_3v3_tpg"] < n["_1v8_t10"]
    assert n["t_all"] == pytest.approx(n["_1v8_tpg"])
    assert out["status"] == "pass"

"""The design ledger gate: drift, missing values, margins, overrides."""
import copy

import pytest

from eng import ledger as L

BUCK = {
    "schema": "eng-ledger/1",
    "subject": "tps54331-example",
    "entries": [
        {"id": "l-main", "req": "3.3 V 3 A from 28 V, ripple <= 40 %",
         "calc": "buck",
         "args": {"vin_max": 28, "vout": 3.3, "iout": 3, "fsw": "570k",
                  "l": "@L1", "l_derate": 0.8},
         "sets": {"L1": "6.8u"},
         "limits": [{"key": "ripple_frac", "max": 0.4},
                    {"key": "il_peak_a", "max": 4.0, "why": "L1 Isat"}]},
        {"id": "fb", "req": "Vout 3.3 V +-5 %", "calc": "fb",
         "args": {"vref": 0.8, "r_top": "@R5", "vout": 3.3},
         "sets": {"R5": "10.2k",
                  "R6": {"value": "3.24k", "from": "r_bot_for_vout_ohm",
                         "tol": 0.02}},
         "limits": [{"key": "vout_max_v", "max": 3.465},
                    {"key": "vout_min_v", "min": 3.135}]},
        {"id": "decoupling", "fixed": ["C3", "C4"],
         "why": "100 nF per VIN pin as the data sheet layout shows"},
    ],
}
ACT = {"L1": 6.8e-6, "R5": 10.2e3, "R6": 3.24e3, "C3": 1e-7, "C4": 1e-7}
REQ = ["L1", "R5", "R6", "C3", "C4"]


def kinds(res, sev="error"):
    return sorted(f["kind"] for f in res["findings"] if f["severity"] == sev)


def test_clean_ledger_passes():
    res = L.check(BUCK, ACT, REQ)
    assert kinds(res) == [] and kinds(res, "warn") == []
    s = res["summary"]
    assert s["backed_by_calc"] == 3 and s["fixed_or_exempt"] == 2
    assert s["backed_frac"] == 0.6 and s["missing"] == 0
    assert s["min_margin"] > 0


def test_planted_drift_fails():
    act = dict(ACT, R6=3.6e3)            # someone changed R6 after the calc
    res = L.check(BUCK, act, REQ)
    drift = [f for f in res["findings"] if f["kind"] == "value_drift"]
    assert [f["target"] for f in drift] == ["R6"]
    assert res["summary"]["errors"] >= 1


def test_drifted_value_reruns_with_the_actual():
    # "@L1" reads the design's L1: a smaller L breaks the ripple limit too
    res = L.check(BUCK, dict(ACT, L1=3.3e-6), REQ)
    assert {"value_drift", "margin_negative"} <= set(kinds(res))


def test_value_with_no_calc_fails():
    res = L.check(BUCK, dict(ACT, R9=1e3), REQ + ["R9"])
    miss = [f for f in res["findings"] if f["kind"] == "value_missing"]
    assert [f["target"] for f in miss] == ["R9"]


def test_negative_margin_fails_and_override_needs_a_reason():
    led = copy.deepcopy(BUCK)
    led["entries"][0]["limits"][0]["max"] = 0.2
    assert "margin_negative" in kinds(L.check(led, ACT, REQ))
    led["entries"][0]["decision"] = "override"
    res = L.check(led, ACT, REQ)
    assert "override_without_reason" in kinds(res)
    led["entries"][0]["reason"] = ("31 % ripple is fine: the output caps "
                                   "were sized for 40 %")
    res = L.check(led, ACT, REQ)
    assert kinds(res) == []
    assert "margin_negative" in kinds(res, "info")


def test_value_off_its_calc():
    led = copy.deepcopy(BUCK)
    led["entries"][1]["sets"]["R6"]["value"] = "3.6k"
    res = L.check(led, dict(ACT, R6=3.6e3), REQ)
    assert "value_off_calc" in kinds(res)


def test_calc_error_and_missing_target():
    led = copy.deepcopy(BUCK)
    led["entries"][0]["calc"] = "no_such"
    res = L.check(led, {k: v for k, v in ACT.items() if k != "R5"}, REQ)
    assert "calc_error" in kinds(res)
    assert "target_missing" in kinds(res, "warn")


def test_fixed_needs_a_why():
    led = copy.deepcopy(BUCK)
    led["entries"][2]["why"] = ""
    assert "entry_invalid" in kinds(L.check(led, ACT, REQ))


def test_fill_records_results_and_stale_is_flagged(tmp_path):
    filled = L.fill(BUCK, ACT)
    e = filled["entries"][0]
    assert e["result"]["il_peak_a"] == pytest.approx(3.47, rel=0.01)
    assert e["margin"]["ripple_frac"] > 0 and e["decision"] == "accept"
    p = tmp_path / "calcs.yaml"
    L.dump(filled, p)
    back = L.load(p)
    assert L.check(back, ACT, REQ)["summary"]["errors"] == 0
    back["entries"][0]["result"]["il_peak_a"] = 9.9
    assert "result_stale" in kinds(L.check(back, ACT, REQ), "warn")


def test_non_pcb_ledger():
    # D9: the same gate on a mechanical design; targets are any names
    beam = {"entries": [{
        "id": "arm", "req": "tip deflects < 0.5 mm under 100 N",
        "calc": "cantilever",
        "args": {"e": 200e9, "b": 0.01, "h": "@arm.h", "length": 0.1,
                 "f": 100, "defl_allow": 0.5e-3},
        "sets": {"arm.h": 0.01},
        "limits": [{"key": "deflection_m", "max": 0.5e-3}]}]}
    assert L.check(beam, {"arm.h": 0.01}, ["arm.h"])["summary"]["errors"] == 0
    thin = L.check(beam, {"arm.h": 0.006}, ["arm.h"])
    assert {"value_drift", "margin_negative"} <= set(kinds(thin))


def test_sim_entry_with_and_without_a_runner():
    led = {"entries": [{
        "id": "loop", "req": "phase margin >= 45 deg", "sim": "regulator",
        "args": {"c": "@C9"}, "sets": {"C9": "22n"},
        "limits": [{"key": "pm_deg", "min": 45}],
        "result": {"pm_deg": 52.0}}]}
    act = {"C9": 22e-9}
    res = L.check(led, act, ["C9"])          # no sim runner: recorded stands
    assert kinds(res) == [] and kinds(res, "info") == ["not_rerun"]
    assert res["summary"]["backed_by_calc"] == 1
    assert res["summary"]["backed_by_sim"] == 1

    def sim(name, args):                     # a solver that finds 40 deg
        assert name == "regulator" and args == {"c": 22e-9}
        return {"pm_deg": 40.0}
    res = L.check(led, act, ["C9"], sim_runner=sim)
    assert "margin_negative" in kinds(res)
    assert L.fill(led, act, sim_runner=sim)["entries"][0]["result"] == {
        "pm_deg": 40.0}


def test_load_all_joins_parts(tmp_path):
    a, b = tmp_path / "calcs.yaml", tmp_path / "part.json"
    L.dump({"schema": "eng-ledger/1", "subject": "x",
                 "entries": [{"id": "a", "fixed": ["R1"],
                              "why": "a rule from the data sheet"}]}, a)
    L.dump({"schema": "eng-ledger/1",
                 "entries": [{"id": "a", "fixed": ["R2"],
                              "why": "a rule from the data sheet"}]}, b)
    led = L.load_all([a, b])
    assert led["subject"] == "x" and len(led["entries"]) == 2
    kinds = [f["msg"] for f in L.check(led, {"R1": 1, "R2": 1})[
        "findings"]]
    assert any("duplicate" in m for m in kinds)

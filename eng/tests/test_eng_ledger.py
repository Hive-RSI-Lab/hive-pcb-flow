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
         "args": {"vref": 0.8, "r_top": "@R5", "r_bot": "@R6", "vout": 3.3},
         "sets": {"R5": "10.2k",
                  "R6": {"value": "3.24k", "from": "r_bot_for_vout_ohm",
                         "tol": 0.02}},
         "limits": [{"key": "vout_max_v", "max": 3.465},
                    {"key": "vout_min_v", "min": 3.135}]},
        {"id": "decoupling", "fixed": {"C3": "100n", "C4": "100n"},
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
    assert s["exempt"] == 0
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
    assert kinds(res) == ["margin_negative"]     # no override_keys: still
    led["entries"][0]["override_keys"] = ["ripple_frac"]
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
    res = L.check(led, act, ["C9"])          # no sim runner: nothing reran it
    assert kinds(res) == ["not_rerun"]
    over = dict(led["entries"][0], decision="override",
                reason="loop measured on the bench at 52 deg")
    res = L.check({"entries": [over]}, act, ["C9"])   # the record stands
    assert kinds(res) == [] and kinds(res, "info") == ["not_rerun"]
    assert res["summary"]["backed_by_calc"] == 1
    assert res["summary"]["backed_by_sim"] == 1
    bare = dict(over, result={})             # and a limit with no record
    assert "entry_invalid" in kinds(L.check({"entries": [bare]}, act,
                                            ["C9"]))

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
                 "entries": [{"id": "a", "fixed": {"R1": 1},
                              "why": "a rule from the data sheet"}]}, a)
    L.dump({"schema": "eng-ledger/1",
                 "entries": [{"id": "a", "fixed": {"R2": 1},
                              "why": "a rule from the data sheet"}]}, b)
    led = L.load_all([a, b])
    assert led["subject"] == "x" and len(led["entries"]) == 2
    kinds = [f["msg"] for f in L.check(led, {"R1": 1, "R2": 1})[
        "findings"]]
    assert any("duplicate" in m for m in kinds)


def test_a_drifted_r6_moves_the_fb_corners():
    # "@R6" feeds the actual R6 into the corners, not the calc's own pick
    res = L.check(BUCK, dict(ACT, R6=2.7e3), REQ)
    assert {"value_drift", "margin_negative"} <= set(
        kinds(res))


def test_a_target_the_calc_never_sees_is_invalid():
    led = copy.deepcopy(BUCK)
    led["entries"][0]["sets"]["C7"] = "22u"       # buck never reads C7
    res = L.check(led, dict(ACT, C7=22e-6), REQ + ["C7"])
    bad = [f for f in res["findings"] if f["kind"] == "entry_invalid"]
    assert [f["target"] for f in bad] == ["C7"]


def test_margin_checks_both_bounds():
    assert L.margin(3.0, {"min": 3.135, "max": 3.465}) < 0
    assert L.margin(3.6, {"min": 3.135, "max": 3.465}) < 0
    assert L.margin(3.3, {"min": 3.135, "max": 3.465}) == pytest.approx(
        min((3.465 - 3.3) / 3.465, (3.3 - 3.135) / 3.135))
    led = copy.deepcopy(BUCK)
    led["entries"][1]["limits"] = [{"key": "vout_v", "min": 3.4, "max": 3.5}]
    assert "margin_negative" in kinds(L.check(led, ACT, REQ))


def test_negative_headroom_fails_without_a_limit():
    led = {"entries": [{
        "id": "ldo", "req": "LDO stays below 125 C at 60 C ambient",
        "calc": "ldo", "args": {"vin": 12, "vout": 3.3, "iout": 0.2,
                                "theta_ja": "@U3.theta", "t_amb": 60},
        "sets": {"U3.theta": 180}}]}
    res = L.check(led, {"U3.theta": 180}, ["U3.theta"])
    neg = [f for f in res["findings"] if f["kind"] == "margin_negative"]
    assert [f["key"] for f in neg] == ["tj_headroom_c"]
    ok = L.check(led, {"U3.theta": 30}, [])
    assert "margin_negative" not in kinds(ok) and "value_drift" in kinds(ok)


@pytest.mark.parametrize("entry", [
    {"id": "f", "fixed": "C3", "why": "a rule from the data sheet"},
    {"id": "s", "calc": "fb", "args": {"vref": 0.8}, "sets": ["R5"]},
    {"id": "l", "calc": "fb", "args": {"vref": 0.8, "r_top": 1e4},
     "limits": {"key": "vout_v", "max": 4}},
    {"id": "v", "calc": "fb", "args": {"r_top": "@R5"},
     "sets": {"R5": {"from": "r_top"}}},
])
def test_malformed_entries_are_invalid(entry):
    assert "entry_invalid" in kinds(L.check({"entries": [entry]}, {}, []))


def test_bad_yaml_is_a_value_error(tmp_path):
    p = tmp_path / "calcs.yaml"
    p.write_text("entries: [\n  - id: a\n")
    with pytest.raises(ValueError):
        L.load(p)


def test_an_entry_that_cannot_fail_backs_nothing():
    """Reading @R5 with no limit, headroom or from: tie lets any R5 pass."""
    led = {"entries": [{"id": "fb", "calc": "fb",
                        "args": {"vref": 0.8, "r_top": "@R5", "vout": 3.3},
                        "sets": {"R5": 1}}]}
    res = L.check(led, {"R5": 1}, ["R5"])
    assert kinds(res) == ["entry_invalid"]
    assert "nothing here can fail" in res["findings"][0]["msg"]


def test_a_read_target_must_move_a_checked_result():
    """The buck's duty limit does not depend on L1, so it backs no L1."""
    led = {"entries": [{"id": "l", "calc": "buck",
                        "args": {"vin_max": 28, "vout": 3.3, "iout": 3,
                                 "fsw": "570k", "l": "@L1"},
                        "sets": {"L1": "6.8u"},
                        "limits": [{"key": "d_max", "max": 0.9}]}]}
    res = L.check(led, {"L1": 6.8e-6}, ["L1"])
    bad = [f for f in res["findings"] if f["kind"] == "entry_invalid"]
    assert [f["target"] for f in bad] == ["L1"]
    led["entries"][0]["limits"].append({"key": "ripple_frac", "max": 0.4})
    assert kinds(L.check(led, {"L1": 6.8e-6}, ["L1"])) == []


def test_a_sim_override_covers_not_rerun_only():
    """The override lets the recorded result stand; it still has to meet
    its limits unless overrides: names margin_negative and override_keys
    the limit."""
    e = {"id": "loop", "sim": "regulator", "args": {"c": "@C9"},
         "sets": {"C9": "22n"}, "limits": [{"key": "pm_deg", "min": 45}],
         "result": {"pm_deg": 30.0}, "decision": "override",
         "reason": "loop measured on the bench, see the log"}
    res = L.check({"entries": [e]}, {"C9": 22e-9}, ["C9"])
    assert kinds(res) == ["margin_negative"]
    assert kinds(res, "info") == ["not_rerun"]
    e2 = dict(e, overrides=["not_rerun", "margin_negative"],
              override_keys=["pm_deg"])
    res = L.check({"entries": [e2]}, {"C9": 22e-9}, ["C9"])
    assert kinds(res) == []
    bad = dict(e, overrides=["value_drift"])
    assert kinds(L.check({"entries": [bad]}, {"C9": 22e-9}, ["C9"])) == [
        "entry_invalid", "value_missing"]


def test_a_max_only_limit_keeps_the_headroom_check():
    """theta 40 puts Tj at 129.6 C, 4.6 C over: a max-only limit keeps the
    auto headroom >= 0 check; a user min of -10 replaces it."""
    led = {"entries": [{
        "id": "ldo", "calc": "ldo",
        "args": {"vin": 12, "vout": 3.3, "iout": 0.2,
                 "theta_ja": "@U3.theta", "t_amb": 60},
        "sets": {"U3.theta": 40},
        "limits": [{"key": "tj_headroom_c", "max": 100}]}]}
    res = L.check(led, {"U3.theta": 40}, [])
    assert "margin_negative" in kinds(res)
    led["entries"][0]["limits"] = [{"key": "tj_headroom_c", "min": -10}]
    assert "margin_negative" not in kinds(L.check(led, {"U3.theta": 40}, []))


def test_tol_is_capped():
    led = copy.deepcopy(BUCK)
    led["entries"][1]["sets"]["R6"] = {"value": 1, "tol": 1e9,
                                       "from": "r_bot_for_vout_ohm"}
    res = L.check(led, dict(ACT, R6=1), REQ)
    assert any(f["kind"] == "entry_invalid" and "tol" in f["msg"]
               for f in res["findings"])


@pytest.mark.parametrize("pm, bound, msg", [
    (None, 45, "does not return a number"),
    ("52 deg", 45, "does not return a number"),
    (52.0, "abc", "bound is not a number"),
])
def test_a_non_number_is_a_finding_not_a_crash(pm, bound, msg):
    e = {"id": "loop", "sim": "regulator", "args": {"c": "@C9"},
         "sets": {"C9": "22n"}, "limits": [{"key": "pm_deg", "min": bound}],
         "result": {"pm_deg": pm}, "decision": "override",
         "reason": "loop measured on the bench, see the log"}
    res = L.check({"entries": [e]}, {"C9": 22e-9}, ["C9"])
    assert any(f["kind"] == "entry_invalid" and msg in f["msg"]
               for f in res["findings"])
    L.fill({"entries": [e]}, {"C9": 22e-9},
           sim_runner=lambda n, a: {"pm_deg": pm})


def test_fixed_values_are_drift_checked():
    led = copy.deepcopy(BUCK)
    led["entries"][2]["fixed"] = {"C3": "100n", "C4": "100n"}
    assert kinds(L.check(led, ACT, REQ)) == []
    drift = L.check(led, dict(ACT, C4=1e-8), REQ)
    assert [(f["kind"], f.get("target")) for f in drift["findings"]] == [
        ("value_drift", "C4")]
    led["entries"][2]["fixed"]["C3"] = "big"
    assert "entry_invalid" in kinds(L.check(led, ACT, REQ))


def test_a_bare_fixed_list_names_no_value():
    led = copy.deepcopy(BUCK)
    led["entries"][2]["fixed"] = ["C3", "C4"]
    res = L.check(led, ACT, REQ)
    assert any(f["kind"] == "entry_invalid" and "fixed must be" in f["msg"]
               for f in res["findings"])


@pytest.mark.parametrize("ov", [[{"a": 1}], ["value_drift"], "margin_negative"])
def test_overrides_must_name_overridable_kinds(ov):
    led = copy.deepcopy(BUCK)
    led["entries"][1].update(decision="override", overrides=ov,
                             reason="kept by the data sheet circuit")
    res = L.check(led, ACT, REQ)
    assert any(f["kind"] == "entry_invalid" and "overrides" in f["msg"]
               for f in res["findings"])


def test_an_empty_overrides_list_overrides_nothing():
    led = copy.deepcopy(BUCK)
    led["entries"][1]["limits"] = [{"key": "vout_max_v", "max": 3.0}]
    led["entries"][1].update(decision="override", overrides=[],
                             override_keys=["vout_max_v"],
                             reason="kept by the data sheet circuit")
    assert "margin_negative" in kinds(L.check(led, ACT, REQ))
    del led["entries"][1]["overrides"]
    assert "margin_negative" not in kinds(L.check(led, ACT, REQ))


def test_an_override_covers_only_the_limits_it_names():
    # the reason was written for a ripple over 40 %; L1 later shrinks and
    # its peak current passes Isat too, which the reason never saw
    led = copy.deepcopy(BUCK)
    led["entries"][0]["limits"][0]["max"] = 0.2
    led["entries"][0].update(decision="override",
                             override_keys=["ripple_frac"],
                             reason="ripple accepted: the LDO after it "
                                    "rejects it")
    res = L.check(led, ACT, REQ)
    assert kinds(res) == [] and kinds(res, "info") == ["margin_negative"]
    led["entries"][0]["limits"][1]["max"] = 3.2      # Isat now broken
    res = L.check(led, ACT, REQ)
    err = [f for f in res["findings"] if f["severity"] == "error"]
    assert [(f["kind"], f["key"]) for f in err] == [
        ("margin_negative", "il_peak_a")]
    assert "override_keys" in err[0]["msg"]
    del led["entries"][0]["override_keys"]          # a bare override
    assert kinds(L.check(led, ACT, REQ)).count("margin_negative") == 2


@pytest.mark.parametrize("ok", ["ripple_frac", [1]])
def test_override_keys_must_be_a_list_of_keys(ok):
    led = copy.deepcopy(BUCK)
    led["entries"][0].update(decision="override", override_keys=ok,
                             reason="kept by the data sheet circuit")
    assert any(f["kind"] == "entry_invalid" and "override_keys" in f["msg"]
               for f in L.check(led, ACT, REQ)["findings"])


def test_exempt_targets_are_counted_on_their_own():
    """exempt: waives every value check on its targets, so the summary
    counts them apart from fixed ones (one why can cover many)."""
    led = {"schema": L.SCHEMA, "entries": [
        e for e in BUCK["entries"] if e["id"] != "decoupling"] + [
        {"id": "x", "exempt": ["C3", "C4"], "why": "test-point caps only"}]}
    s = L.check(led, ACT, REQ)["summary"]
    assert s["exempt"] == 2 and s["fixed_or_exempt"] == 2

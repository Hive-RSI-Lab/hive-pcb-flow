"""The block benches run end to end in ngspice (skipped without it).

Nominal runs only (tolerance off), each against a value it must reproduce:
a first-order RC's corner, a buck's set point and loop, a TVS clamp under
its own rated pulse, and a sequenced pair's order. Covers
eng.sim.blocks.stage, eng.sim.blocks.regulator, eng.sim.blocks.protect,
eng.sim.blocks.sequence and the eng.sim.ngspice worker.
"""
import math

import pytest

from eng import sim
from eng.sim import blocks
from eng.sim.bench import run_bench
from eng.sim.blocks import protect, regulator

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


def test_a_buck_in_another_mode_reads_its_steady_state_alone():
    """The same buck twice. Naming a mode the block does not have takes the
    numbers its loop decides away and leaves the rest where they were."""
    p = {"topology": "buck", "vin": 12, "vout": 3.3, "iout": 2, "l": 4.7e-6,
         "cout": 22e-6, "fsw": 1e6, "isat": 3.5, "tss": 3e-3}
    peak = run("regulator", {**p, "control": "peak current"})
    cot = run("regulator", {**p, "control": "constant on-time"})
    assert "not_checked" not in peak and "loop_pm_deg" in peak["nominal"]
    n, m = peak["nominal"], cot["nominal"]
    for k in ("vout_ss", "vout_hi", "t_start", "ripple", "iin_pk"):
        assert m[k] == pytest.approx(n[k], rel=1e-3), k
    assert 2 <= m["il_pk"] <= n["il_pk"] * 1.001
    assert not {"step_dip", "step_ovs", "ts_step", "vout_su_max",
                "loop_pm_deg", "loop_fc_hz"} & set(m)
    assert {c["measure"] for c in cot["checks"]} == {
        "vout_ss", "vout_hi", "t_start", "il_pk"}
    assert cot["status"] == "reported" and len(cot["not_checked"]) == 3


DCAP2 = {"topology": "buck", "mpn": "TPS563201", "control": "D-CAP2",
         "vin": 12, "vout": 5, "iout": 3, "i_lo": 1, "slew": 0.25e6,
         "vref": 0.768, "l": 2.2e-6, "dcr": 0.099, "cout": 38e-6,
         "esr": 0.001, "fsw": 580e3, "ilim": 4.2, "tss": 1e-3}


def test_the_dcap2_loop_runs_only_when_a_spec_asks_for_it():
    """The loop failed its blind test (MEASURED.md, "A D-CAP2 buck"), so the
    chip's name and mode alone must not bring its load step into a report."""
    off = run("regulator", DCAP2)
    assert not {"step_dip", "step_ovs", "loop_fc_hz"} & set(off["nominal"])
    assert "load step" in [x["what"] for x in off["not_checked"]]
    # asked for on a chip with no constants: still nothing
    other = run("regulator", {**DCAP2, "mpn": "TPS562200", "dcap2": True})
    assert not {"step_dip", "step_ovs", "loop_fc_hz"} & set(other["nominal"])


def test_the_dcap2_loop_is_the_one_that_was_fitted():
    """Crossover against the formula the constants were fitted with, and a
    start-up that settles with no overshoot from the integrator."""
    n = run("regulator", {**DCAP2, "dcap2": True})["nominal"]
    acp, tz, _, _ = regulator.DCAP2["TPS563201"]
    fc = regulator._dcap2_fc(acp, tz, 0.768 / 5, 2.2e-6, 38e-6, 0.001, 0, 0)
    assert n["loop_fc_hz"] == pytest.approx(fc, rel=0.1)
    assert n["loop_pm_deg"] > 20
    assert n["vout_ss"] == pytest.approx(5, rel=0.01)
    assert n["vout_su_max"] < 5 * 1.01
    # the block's peak current loop gives far more on this chip
    peak = run("regulator", {**DCAP2, "control": "peak current"})["nominal"]
    assert 0 < n["step_dip"] < peak["step_dip"]


def test_the_dcap2_droop_moves_the_level_and_not_the_loop():
    """20 mV/A off the sheet's load regulation: the output settles 40 mV
    lower at 3 A than at 1 A, and the dip, counted from the settled level,
    gets smaller by no more than that. The loop plots stay as fitted."""
    flat = run("regulator", {**DCAP2, "dcap2": True})["nominal"]
    n = run("regulator", {**DCAP2, "dcap2": True, "droop": 0.02})["nominal"]
    for level, amps in (("vout_ss", 1), ("vout_hi", 3)):
        assert flat[level] - n[level] == pytest.approx(0.02 * amps, abs=0.002)
    assert n["loop_fc_hz"] == pytest.approx(flat["loop_fc_hz"], rel=0.01)
    assert n["loop_pm_deg"] == pytest.approx(flat["loop_pm_deg"], abs=0.5)
    lost = 5 * (flat["step_dip"] - n["step_dip"])
    assert 0 < lost < 0.04
    with pytest.raises(ValueError, match="droop"):
        blocks.bench("regulator", {**DCAP2, "droop": 0.02})


def test_a_chip_without_a_clock_gets_its_output_voltage_alone():
    """PFM: ripple, inductor peak and the load it can carry come from the
    chip's own pulses. The averaged model has none, so it gives no number."""
    out = run("regulator", {"topology": "boost", "vin": 5, "vout": 11.9,
                            "vref": 1.233, "rtop": 86.6e3, "rbot": 10e3,
                            "iout": 0.05, "l": 22e-6, "cout": 10e-6,
                            "fsw": 5e5, "isat": 0.1, "control": "PFM"})
    n = out["nominal"]
    assert n["vout_ss"] == pytest.approx(11.9, rel=0.01)
    assert not {"ripple", "il_pk", "step_dip", "step_ovs", "loop_pm_deg",
                "vout_su_max"} & (set(n) | set(out["spread"]))
    # an inductor far too small for its chip is not passed or failed on it
    assert {c["measure"] for c in out["checks"]} == {"vout_ss", "t_start"}
    assert [x["what"] for x in out["not_checked"]] == [
        "load step", "loop", "start-up overshoot", "output ripple",
        "inductor peak current", "output at full load"]
    assert all("PFM" in x["why"] for x in out["not_checked"])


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


def test_a_surge_current_passes_only_under_the_generators_own_limit():
    """The current was measured on one part only, so a pass needs a clamp that
    carries the generator's short circuit: 100 V behind 2 ohm, 55 A with the
    10 % a generator may be over."""
    def ipk(ipp):
        out = run("protect", {
            "line": "L", "temps": [25],
            "protected": {"node": "L", "rail": None, "vmax": 30},
            "clamps": [{"ref": "D1", "nodes": ["L", "GND"], "vbr_min": 6.4,
                        "vbr_max": 7.07, "it": 10e-3, "vc": 9.2, "ipp": ipp,
                        "vrwm": 5.0}],
            "v_work": 5.0, "esd": None, "surge": {"kv": 0.1, "z": 2}})
        [c] = [c for c in out["checks"] + out.get("reported_checks", [])
               if c["measure"] == "surge_d1_ipk"]
        return c
    assert ipk(60)["ok"] is True
    near = ipk(54)
    assert near["ok"] is None and "short-circuit current" in near["note"]
    assert ipk(20)["ok"] is False


def test_the_line_is_read_30_ns_into_a_strike():
    """An 8 kV strike is 16 A at 30 ns, falling about 0.3 A per ns: the
    line is then the clamp's own 16 A voltage, 0.5 V of diode knee on top
    and the inductance's share gone. At the first peak that share is most
    of it."""
    out = run("protect", {
        "line": "L", "temps": [25],
        "protected": {"node": "L", "rail": None, "vmax": 100},
        "clamps": [{"ref": "D1", "nodes": ["L", "GND"], "vbr": 6.0,
                    "vc": 10.0, "ipp": 16, "cj": 1e-12, "vrwm": 5.0}],
        "v_work": 5.0, "esd": {"kv": 8}, "surge": None})
    n = out["nominal"]
    assert 9.7 < n["esd_vline_30"] < 10.7
    assert n["esd_vline_max"] > 1.5 * n["esd_vline_30"]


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


@pytest.mark.parametrize("en, gmin, ok", [
    ({"node": "PG:a"}, 0, True), ({"node": "pg:A"}, 0, True),
    # a length, or two timers side by side: reported, never a pass
    ({"node": "PG:a"}, 1e-4, None), ({"delay": 5e-3}, 0, None),
    ({"delay": 0}, 0, False)])
def test_a_rail_gap_passes_only_when_power_good_makes_it(en, gmin, ok):
    out = run("sequence", {"vin": 5.0, "order": [["a", "b", gmin]], "rails": [
        {"name": "a", "vout": 3.3, "tss": 1e-3, "pg_delay": 0.5e-3,
         "en": {"delay": 0}},
        {"name": "b", "vout": 1.8, "tss": 1e-3, "pg_delay": 0, "en": en}]})
    [c] = [c for c in out["checks"] + out.get("reported_checks", [])
           if c["measure"] == "gap_a_b"]
    assert c["ok"] is ok, c
    assert ("power good" in c.get("note", "")) is (ok is None)


def test_a_linear_rail_draws_its_output_current():
    """Two eFuses charging 1 mF at 1 V/ms, the second as the first ends: each
    draws C dv/dt from its first volt, where a switcher at a tenth of its
    output would draw a tenth of it."""
    def rail(name, **kw):
        return {"name": name, "vout": 10.0, "tss": 10e-3, "cout": 1e-3,
                "dropout": 0.0, "eff": 1.0, "en": {"th": 8.0}, **kw}
    spec = {"vin": 10.0, "rsrc": 1e-3, "cin": 1e-7, "rails": [
        rail("a"), rail("b", en={"th": 8.0, "delay": 8e-3})]}
    power = run("sequence", spec)["nominal"]
    for r in spec["rails"]:
        r["linear"] = True
    linear = run("sequence", spec)["nominal"]
    assert linear["a_rise"] == pytest.approx(8e-3, rel=0.02)
    # overlap at t = 8 to 10 ms: 1 A + 1 A, against 1 A + 0.2 A by power
    assert linear["iin_pk"] == pytest.approx(2.0, rel=0.03)
    assert power["iin_pk"] == pytest.approx(1.2, rel=0.05)


def _boosted(boost=None, order=None, **en):
    """5 V from 12 V in, and a 12 V rail made from the 5 V."""
    top = {"name": "+12V", "vout": 12.0, "input": "+5V", "iout": 0.02,
           "tss": 1e-3, "pg_delay": 0, "en": {"delay": 1e-3, **en}}
    if boost:
        top["boost"] = boost
    return run("sequence", {"vin": 12.0, **({"order": order} if order else {}),
                            "rails": [{"name": "+5V", "vout": 5.0, "tss": 2e-3,
                                       "pg_delay": 0, "en": {"delay": 0}},
                                      top]})


@pytest.mark.parametrize("boost", [None, "sync"])
def test_a_boosts_start_current_under_its_limit_is_no_pass(boost):
    """One measured boost of three drew 2.9 times the block's current."""
    rail = {"name": "a", "vout": 12.0 if boost else 3.3, "tss": 5e-3,
            "cout": 20e-6, "iout": 0.1, "en": {"th": 3.0}}
    spec = {"vin": 5.0, "rsrc": 1e-2, "cin": 1e-6, "iin_max": 50.0,
            "rails": [{**rail, **({"boost": boost} if boost else {})}]}
    out = run("sequence", spec)
    [c] = [c for c in out["checks"] + out.get("reported_checks", [])
           if c["measure"] == "iin_pk"]
    assert c["ok"] is (None if boost else True)
    assert ("2.9 times" in c.get("note", "")) is bool(boost)
    out = run("sequence", {**spec, "iin_max": 0.01})
    [c] = [c for c in out["checks"] if c["measure"] == "iin_pk"]
    assert c["ok"] is False


def test_a_boost_rail_comes_up_above_its_input():
    """Every rail was held under its input, so a board's 12 V boost from 5 V
    "never reached power good"."""
    out = _boosted("sync")
    n = out["nominal"]
    assert out["status"] == "pass"
    # its input is up, then its 1 ms delay, then its ramp
    assert n["_12v_t10"] > n["_5v_t90"]
    assert n["_12v_rise"] == pytest.approx(0.8e-3, rel=0.05)
    assert any("+12V" in x and "cut off from its input" in x
               for x in out["assumed"])
    # a step-down rail still cannot pass its input
    assert _boosted()["nominal"].get("_12v_tpg") is None
    with pytest.raises(ValueError, match="boost 'yes'"):
        _boosted("yes")


def test_a_boost_with_its_own_diode_follows_its_input_before_it_starts():
    """The inductor and the diode join input and output, so the rail is up at
    the input less a diode before the chip is enabled."""
    n = _boosted("diode", delay=5e-3)["nominal"]
    assert n["_12v_t10"] < n["_5v_t90"] < n["_12v_t90"]
    # 4.7 V is there from the start, so the ramp shows from there up only
    assert n["_12v_t90"] == pytest.approx(
        _boosted("sync", delay=5e-3)["nominal"]["_12v_t90"], rel=0.01)


def test_no_enable_delay_moves_the_start_of_a_boost_with_a_diode():
    """Its first volts come through the diode: a delay on its own enable
    cannot open the gap, so the missing one does not decide it."""
    order = [["+5V", "+12V"]]
    d = _boosted("diode", order, delay=None)
    assert "missing_inputs" not in d and not d.get("undecided")
    assert d["status"] == "finding" and [
        c["measure"] for c in d["checks"] if not c["ok"]] == ["gap__5v__12v"]
    s = _boosted("sync", order, delay=None)
    assert s["missing_inputs"][0]["effects"]["gap__5v__12v"] == "low"


RC = "* rc\nV1 a 0 PULSE(0 1 0 1n 1n 1 2)\nR1 a b 1k\nC1 b 0 1u\n"


def test_a_hung_deck_keeps_the_batch(monkeypatch):
    from eng.sim import ngspice
    monkeypatch.setattr(ngspice, "GRACE_S", 2.0)
    ok = RC + ".tran 1u 1m\n.meas tran vb FIND v(b) AT=1m\n.end\n"
    # about 1 s of solving a millisecond: 50 ms takes far past the limit
    slow = RC + ".tran 1n 50m 0 1n\n.meas tran vb MAX v(b)\n.end\n"
    runs = SOLVER.run_many([ok, slow, ok], timeout=2.0)
    assert [r["status"] for r in runs] == ["ok", "error", "ok"]
    assert "timeout" in runs[1]["error"]
    assert runs[2]["measures"]["vb"] == pytest.approx(1 - math.exp(-1),
                                                      rel=1e-2)


def test_a_worker_that_never_starts_fails_the_batch_once(tmp_path, monkeypatch):
    """A library that does not load gives no version line: the batch is
    one error at once, not a fresh worker per deck."""
    from eng.sim import ngspice
    calls = []
    real = ngspice._worker
    monkeypatch.setattr(ngspice, "_worker",
                        lambda *a, **k: calls.append(1) or real(*a, **k))
    bad = tmp_path / "libngspice.so"
    bad.write_text("not a library")
    b = ngspice.run_batch([RC + ".op\n.end\n"] * 40, bad, timeout=5.0)
    assert b["status"] == "error" and len(calls) == 1, b


def test_hung_decks_cost_one_timeout_each(monkeypatch):
    """The clock restarts at every finished run: two hung decks cost about
    two timeouts, not a fresh budget for the whole rest each time."""
    import time

    from eng.sim import ngspice
    monkeypatch.setattr(ngspice, "GRACE_S", 2.0)
    slow = RC + ".tran 1n 50m 0 1n\n.meas tran vb MAX v(b)\n.end\n"
    ok = RC + ".tran 1u 1m\n.meas tran vb FIND v(b) AT=1m\n.end\n"
    t0 = time.monotonic()
    runs = SOLVER.run_many([slow, slow, ok, ok, ok, ok], timeout=2.0)
    took = time.monotonic() - t0
    assert [r["status"] for r in runs] == ["error", "error"] + ["ok"] * 4
    # per deck: 2 hangs x (2 s + 2 s grace) + start-ups; the old budget
    # (timeout x decks left) was 14 s + 12 s
    assert took < 16, took


def test_stray_library_text_does_not_drop_later_runs():
    from eng.sim import ngspice
    got = ngspice._lines('{"version": "45"}\nNote: stray\n{"measures": {}}\n'
                         '[1]\n{"measures": {"a": 1}}\n')
    assert [list(d) for d in got] == [["version"], ["measures"],
                                      ["measures"]]


TOY = """* a toy vendor op-amp: gain 1e5, one pole, an input offset {off} V
.subckt TOYOA inp inn out vcc vee
Rin inp inn 1e9
Vos inp ip2 DC {off}
E1 x 0 ip2 inn 1e5
R1 x xo 1k
C1 xo 0 159n
Eo out 0 xo 0 1
.ends
"""


def _toy_spec(tmp_path, off):
    """A unity buffer on a toy vendor model, rails +-5 V (no ground
    shift)."""
    lib = tmp_path / f"toy{off}.lib"
    lib.write_text(TOY.format(off=off))
    return {
        "in": "IN", "out": "OUT", "temps": [25],
        "rails": {"VP": 5, "VN": -5},
        "parts": [{"ref": "R1", "kind": "R", "nodes": ["OUT", "GND"],
                   "value": 1e4}],
        "opamps": [{"ref": "U1", "inp": "IN", "inn": "OUT", "out": "OUT",
                    "gbw_hz": 1e8, "vcc": "VP", "vee": "VN",
                    "model": {"lib": str(lib), "subckt": "TOYOA",
                              "pins": ["inp", "inn", "out", "vcc",
                                       "vee"]}}]}


def test_a_vendor_stage_in_linear_operation_passes_the_op_guard(tmp_path):
    """#1699: a vendor model whose inputs sit together at the operating
    point is measured as before, with no retry."""
    spec = blocks.bench("stage", {**_toy_spec(tmp_path, 0),
                                  "tolerance": NOM})
    assert spec["op_guard"][0]["why"] == "U1 inputs (+ less -)"
    r = run_bench(spec, solver=SOLVER, workers=2)
    assert r["nominal"]["ac_gain_db"] == pytest.approx(0, abs=0.01)
    assert "converge" not in r and not r["warnings"]
    # ac, noise and loop share one operating point: one .op checks them
    assert r["runs"] == len(spec["analyses"]) + 1


def test_a_vendor_stage_with_its_inputs_apart_is_not_measured(tmp_path):
    """#1699: inputs 0.2 V apart at the operating point (as OPA1678's
    false DC point, here a toy offset no retry can fix) is an error with
    the reason, not a gain."""
    r = run_bench(blocks.bench("stage", {**_toy_spec(tmp_path, 0.2),
                                        "tolerance": NOM}),
                  solver=SOLVER, workers=2)
    assert r["status"] == "error"
    assert "U1 inputs (+ less -) = 0.2 V" in r["error"]
    assert r["converge"]["false_point"] == r["converge"]["op_retried"] > 0
    assert r["converge"]["op_rescued"] == 0


USBLC6 = {"vbr": 6.1, "vc": 17.0, "ipp": 5.0, "vrwm": 5.25, "cj": 0.8e-12,
          "kind": "array"}


def test_esd_array_line_clamps_at_its_rated_vc_with_the_rail_open():
    """The datasheet's vc is line to ground at ipp: the upper steering
    diode and the central clamp in series. 500 V behind 100 ohm is a 5 A
    8/20 pulse, the rating's own test. The fit puts the central clamp's
    rd at that point, so this checks the deck carries the fit through
    (the steering diode's drop included) within 3 %."""
    out = run("protect", {
        "line": "L", "temps": [25],
        "protected": {"node": "L", "rail": None, "vmax": 30},
        "clamps": [{**USBLC6, "ref": "U2", "nodes": ["L", "GND"],
                    "rail": None}],
        "v_work": 5.0, "esd": None, "surge": {"kv": 0.5, "z": 100}})
    n = out["nominal"]
    assert n["surge_u2_ipk"] == pytest.approx(5.0, rel=0.03)
    assert n["surge_vline_max"] == pytest.approx(17.0, rel=0.03)


def _array_on_rail(c, prot, esl=0):
    rl = {"node": "+5V", "v": 5.0, "c": c, "esr": 0.01, "vmax": 5.5}
    if esl is not None:
        rl["esl"] = esl
    return run("protect", {
        "line": "L", "temps": [25], "protected": prot,
        "clamps": [{**USBLC6, "ref": "U2", "nodes": ["L", "GND"],
                    "rail": "+5V"}],
        "rails": [rl],
        "v_work": 5.0, "esd": {"kv": 8}, "surge": None})


def test_esd_array_pumps_its_rail_by_the_strike_charge():
    """A positive strike goes up the steering diode into the rail, whose
    caps keep its charge: 8 kV is 1.17 uC, 11.7 mV on 100 uF. Both
    polarities converge."""
    out = _array_on_rail(100e-6, {"node": "L", "rail": None, "vmax": 30})
    assert "run_errors" not in out, out.get("run_errors")
    n = out["nominal"]
    q = 8 * protect.ESD_Q_PER_KV
    assert n["esd__5v_vend"] - 5.0 == pytest.approx(q / 100e-6, rel=0.15)
    assert n["esd__5v_vend_max"] == pytest.approx(5.0 + q / 100e-6)
    # the negative strike's 30 A peak goes through the lower diode alone
    assert n["esd_u2_in"] == pytest.approx(-30, rel=0.1)
    assert out["status"] == "pass"


def test_esd_array_on_a_small_rail_is_a_finding():
    """1 uF takes the whole 1.17 uC to 6.2 V, over a 5.5 V maximum. The
    pin's own diodes to its 3.3 V supply share the charge by an r_on
    nobody gave, so the rail is judged as if it took all of it. The pin
    sits on the line itself, so its diodes take amps at both ends of the
    r_on range: over its HBM peak at the low end, under it at the high
    (#1725: its second peak, 10 to 400 ns, against the HBM's stand-in for
    its 100 ns TLP It2), so reported, not judged."""
    out = _array_on_rail(1e-6, {"node": "L", "rail": 3.3})
    assert out["status"] == "finding"
    bad = {m["measure"] for m in out["checks"] if m["ok"] is False}
    assert bad == {"esd__5v_vend_max"}, out["checks"]
    (c,) = _iic(out)
    assert c["ok"] is None and c["straddle"]
    assert out["nominal"]["esd__5v_vend_max"] == pytest.approx(
        5.0 + 8 * protect.ESD_Q_PER_KV / 1e-6)


def test_esd_array_the_issue_s_own_case():
    """#1683's case: USBLC6-2 on a 5 V rail with 1 uF (its ESR and ESL
    assumed), 8 kV on the line, the IC's own diodes on the same rail. The
    rail keeps the strike's charge, 5 V + Q/C, and that is a finding. The
    datasheet's 17 V is at 5 A 8/20 (the test above), not at the 30 A
    peak of an 8 kV strike: the line's peak here is reported. The IC's
    pin on the bare line: its first peak, over its HBM peak at both ends
    of the r_on range with no VF-TLP current given, is reported; its
    second straddles its HBM peak (#1725)."""
    out = _array_on_rail(1e-6, {"node": "L", "rail": 5.0,
                                "rail_node": "+5V"}, esl=None)
    assert "run_errors" not in out, out.get("run_errors")
    n = out["nominal"]
    q = 8 * protect.ESD_Q_PER_KV
    assert n["esd__5v_vend"] - 5.0 == pytest.approx(q / 1e-6, rel=0.15)
    assert out["status"] == "finding"
    bad = {m["measure"] for m in out["checks"] if m["ok"] is False}
    assert bad == {"esd__5v_vend"}, out["checks"]
    (c,) = _iic(out)
    assert c["ok"] is None and c["straddle"]
    (c,) = [c for c in out["reported_checks"]
            if c["measure"] == "esd_iic_pk"]
    assert c["ok"] is None and c["reported"] and "vf_it2_a" in c["note"]
    assert n["esd_iic_pk"] > 10


def _pin_behind(r, **prot):
    """#1684: the IC's pin P behind a series r from the protected line,
    the array's rail on 100 uF so only the pin is judged."""
    return run("protect", {
        "line": "L", "temps": [25],
        "protected": {"node": "P", "rail": 3.3, **prot},
        "parts": [{"ref": "R1", "kind": "R", "nodes": ["L", "P"],
                   "value": r}],
        "clamps": [{**USBLC6, "ref": "U2", "nodes": ["L", "GND"],
                    "rail": "+5V"}],
        "rails": [{"node": "+5V", "v": 5.0, "c": 100e-6, "vmax": 5.5}],
        "v_work": 5.0, "esd": {"kv": 8}, "surge": None})


def _iic(out):
    return [c for c in out["checks"] + out.get("reported_checks", [])
            if c["measure"] == "esd_iic_tlp"]


def test_esd_pin_judged_across_its_r_on_range():
    """#1684: the pin's diodes are judged at both ends of R_ON_ENDS, each
    end's source in the note. #1725: like with like, the strike's second
    peak (TLP_FROM to the run's end) against the pin's 100 ns TLP It2, its HBM
    peak (1.33 A at 2 kV) when none is given. 50 ohm keeps the pin under
    it even at 1.15 ohm: a pass. 5 ohm straddles (about 1.67 A at the low
    end, 0.66 A at the high): reported, not judged, naming the end that
    failed. 3 ohm against a 0.5 A It2 is over it at both: a finding."""
    lo, hi = protect.R_ON_ENDS
    out = _pin_behind(50)
    (c,) = _iic(out)
    assert c["ok"] is True and out["status"] == "pass"
    assert c["ends"]["at"] == [f"r_on {lo:g} ohm", f"r_on {hi:g} ohm"]
    assert "SLAA530B" in c["ends"]["what"] and "Ward" in c["ends"]["what"]
    # the pass says what it assumed: the HBM and the range, with sources
    assert "assumed" in c["why"] and c["ends"]["what"] in c["why"]
    win = f"{protect.TLP_FROM * 1e9:g} to {protect.ESD_END * 1e9:g} ns"
    assert win in c["why"] and "TLP" in c["why"]
    out = _pin_behind(5)
    assert not any(c["measure"] == "esd_iic_tlp" for c in out["checks"])
    (c,) = _iic(out)
    assert c["ok"] is None and c["straddle"]
    assert out["status"] == "reported"  # the other bounds pass: not a pass
    assert out["nominal"]["esd_iic_tlp"] > 4 / 3 > out["nominal"][
        "esdhi_iic_tlp"]
    assert c["note"].startswith(
        f"reported, not judged: fails at r_on {lo:g} ohm, passes at "
        f"r_on {hi:g} ohm")
    out = _pin_behind(3, it2_a=0.5)
    (c,) = _iic(out)
    assert c["ok"] is False and out["status"] == "finding"
    assert c["hi_bound"] == 0.5 and "It2 0.5 A" in c["why"]
    assert out["nominal"]["esdhi_iic_tlp"] > 0.5


def test_esd_pin_first_peak_judged_only_by_its_vf_tlp_current():
    """#1725: the ~1 ns first peak is a VF-TLP stress an HBM rating does
    not describe. With no vf_it2_a it passes under the 100 ns limit (a
    pin fails a ~1 ns pulse at a higher current) and over it is reported,
    never a finding: 10 ohm, whose first peak (4.9 A at the low r_on, 2.7
    A at the high) the old HBM bound called a finding, passes on its
    second peak and is reported on its first. Given vf_it2_a, the peak is
    judged across the range against it, and under it is reported."""
    out = _pin_behind(10)
    assert out["status"] == "reported", out["checks"]
    assert all(c["ok"] for c in out["checks"])
    (c,) = out["reported_checks"]
    assert c["measure"] == "esd_iic_pk" and c["reported"]
    assert c["hi_bound"] == pytest.approx(4 / 3)
    assert c["ends"]["measure"] == "esdhi_iic_pk"
    assert "vf_it2_a" in c["note"]
    assert any("vf_it2_a" in a for a in out["assumed"]), out["assumed"]
    out = _pin_behind(50)
    (c,) = [c for c in out["checks"] if c["measure"] == "esd_iic_pk"]
    assert c["ok"] is True and out["status"] == "pass"
    out = _pin_behind(10, vf_it2_a=1.0)
    (c,) = [c for c in out["checks"] if c["measure"] == "esd_iic_pk"]
    assert c["ok"] is False and c["hi_bound"] == 1.0
    assert c["ends"]["measure"] == "esdhi_iic_pk"
    assert not any("vf_it2_a" in a for a in out["assumed"])
    # under it is no pass: the first peak is not to be relied on
    out = _pin_behind(10, vf_it2_a=100.0)
    (c,) = [c for c in out["reported_checks"]
            if c["measure"] == "esd_iic_pk"]
    assert c["ok"] is None and "not to be relied on" in c["note"]
    for lim, ok in ((1.0, False), (1e4, None)):
        out = _pin_behind(10, vmax_esd=lim)
        (c,) = [c for c in out["checks"] + out["reported_checks"]
                if c["measure"] == "esd_vpin_p"]
        assert c["ok"] is ok and c["hi_bound"] == lim


def _pin_behind_l(l, **prot):
    """#1725 review: the pin P behind a series inductor l, which delays
    and widens its current, the array's rail on 100 uF."""
    return run("protect", {
        "line": "L", "temps": [25],
        "protected": {"node": "P", "rail": 3.3, **prot},
        "parts": [{"ref": "L1", "kind": "L", "nodes": ["L", "P"],
                   "value": l}],
        "clamps": [{**USBLC6, "ref": "U2", "nodes": ["L", "GND"],
                    "rail": "+5V"}],
        "rails": [{"node": "+5V", "v": 5.0, "c": 100e-6, "vmax": 5.5}],
        "v_work": 5.0, "esd": {"kv": 8}, "surge": None})


def test_esd_pin_current_still_rising_at_the_run_s_end_is_reported(
        monkeypatch):
    """#1725 review: 2.2 uH into a 1.15 ohm pin with It2 0.66 A. Run to
    150 ns its current is still rising at the end (its peak unseen), so
    the pin is reported, not passed, though its window max (0.33 A) and
    I2t are under the It2. Run to ESD_END its peak is seen and passes."""
    def tend(out):
        (c,) = [c for c in out["checks"] + out.get("reported_checks", [])
                if c["measure"] == "esd_iic_tend"]
        return c
    monkeypatch.setattr(protect, "ESD_END", 150e-9)
    out = _pin_behind_l(2.2e-6, it2_a=0.66, r_on=1.15)
    assert out["nominal"]["esd_iic_tend"] > protect.TLP_RISING
    c = tend(out)
    assert c["ok"] is None and c["reported"] and "150 ns" in c["note"]
    assert all(c["ok"] for c in out["checks"]), out["checks"]
    assert out["status"] == "reported"
    monkeypatch.undo()
    out = _pin_behind_l(2.2e-6, it2_a=0.66, r_on=1.15)
    assert tend(out)["ok"] is True and out["status"] == "pass"
    # a pin whose current has passed its peak by the run's end: judged
    (c,) = [c for c in _pin_behind(50)["checks"]
            if c["measure"] == "esd_iic_tend"]
    assert c["ok"] is True
    # #1725 review: a pin behind 1 Mohm never turns its diodes on; its
    # leakage is flat to the end, not rising, and passes as on main
    out = _pin_behind(1e6)
    assert out["nominal"]["esd_iic_tlp"] < 1e-9
    assert out["nominal"]["esd_iic_tend"] < 0.01
    assert out["status"] == "pass", out.get("reported_checks")


def test_esd_pin_wide_pulse_judged_by_its_i2t_too():
    """#1725 review: 680 nH into a 1.15 ohm pin with It2 1.0 A widens its
    current: its peak (0.95 A) is under the It2, but its I2t over the
    window is a 100 ns rectangle of about 1.06 A. A wider pulse needs
    somewhat more energy than the TLP's to fail a pin (Wunsch-Bell), so
    that is reported, not judged, saying how far over, never a finding.
    The I2t of 50 ohm's narrow pulse, under the limit, passes."""
    out = _pin_behind_l(680e-9, it2_a=1.0, r_on=1.15)
    n = out["nominal"]
    assert n["esd_iic_tlp"] < 1.0 < n["esd_iic_t100"] < 1.2
    assert n["esd_iic_t100"] == pytest.approx(
        math.sqrt(max(n["esd_iic_i2t_p"], n["esd_iic_i2t_n"])
                  / protect.TLP_WIDTH))
    assert all(c["ok"] for c in out["checks"]), out["checks"]
    (c,) = out["reported_checks"]
    assert c["measure"] == "esd_iic_t100" and c["reported"]
    assert "Wunsch-Bell" in c["note"] and "x its bound" in c["note"]
    assert out["status"] == "reported"
    out = _pin_behind(50)
    (c,) = [c for c in out["checks"] if c["measure"] == "esd_iic_t100"]
    assert c["ok"] is True and out["nominal"]["esd_iic_t100"] < 0.5


def test_esd_pin_r_on_range_none_is_reported():
    """#1684: r_on_range None is the old way: no range, so the pin's
    current is reported, never judged; the range's own deck is not run."""
    out = _pin_behind(10, r_on_range=None)
    assert not _iic(out)
    assert "esdhi_iic_tlp" not in out["nominal"]
    assert out["nominal"]["esd_iic_pk"] > 4 / 3
    assert out["nominal"]["esd_iic_tlp"] > 0


def test_esd_pin_given_range_names_its_source_and_given_r_on_no_range():
    """A given r_on_range carries its r_on_src into the verdict (or says
    none was given); a given r_on is the pin's own, so no range runs."""
    out = _pin_behind(50, r_on_range=[2, 20], r_on_src="vendor TLP, x")
    (c,) = _iic(out)
    assert c["ends"]["what"] == ("pin r_on 2 to 20 ohm (r_on_range: "
                                 "vendor TLP, x)")
    assert c["ends"]["what"] in c["why"]
    (c,) = _iic(_pin_behind(50, r_on_range=[2, 20]))
    assert "source not given" in c["why"]
    out = _pin_behind(50, r_on=3.0)
    assert not any(k.startswith("esdhi_") for k in out["nominal"])
    assert not any(c.get("ends") for c in out["checks"])


def test_esd_array_rail_supply_cannot_sink_the_charge():
    """On 10 nF the strike's charge holds the rail far over its maximum:
    the supply cannot pull it back down, so it is a finding, not a ring
    read at the window's end. A rail with no caps is reported, not
    judged."""
    out = _array_on_rail(10e-9, {"node": "L", "rail": 5.0,
                                 "rail_node": "+5V"})
    assert "run_errors" not in out, out.get("run_errors")
    assert out["nominal"]["esd__5v_vend"] > 10
    assert out["status"] == "finding"
    out = _array_on_rail(0, {"node": "L", "rail": 5.0, "rail_node": "+5V"})
    assert "run_errors" not in out, out.get("run_errors")
    assert not any("_5v_vend" in m["measure"] for m in out["checks"])
    assert any("no caps" in a for a in out["assumed"]), out["assumed"]


def test_a_loop_whose_low_poles_sit_under_fc_still_reads_its_margins():
    # TPS54331EVM-232: amp pole 18 Hz, load pole beside it. A sweep from
    # fc/1000 = 57 Hz began at -138 deg and no margin was reported.
    r = run("regulator", {
        "topology": "buck", "vin": 15, "vout": 3.319, "iout": 1.5,
        "vref": 0.8, "rtop": 10.2e3, "rbot": 3.24e3, "l": 6.8e-6,
        "cout": 64.1e-6, "fsw": 570e3, "gm": 92e-6, "ro_ea": 8.7e6,
        "rc": 29.4e3, "cc": 1e-9, "chf": 47e-12, "ri": 0.08333,
        "ilim": 5.8, "temps": [25]})
    n = r["nominal"]
    assert 10e3 < n["loop_fc_hz"] < 40e3
    assert 45 < n["loop_pm_deg"] < 90


def test_the_bench_s_own_network_crosses_over_with_a_large_output_bank():
    """2.8 mF at 5 mohm puts the ESR zero at 11 kHz, far under the 50 kHz
    crossover: the gain went flat above it and never reached unity, so the
    phase margin came back empty and a good core rail read as a finding."""
    r = run("regulator", {
        "topology": "buck", "vin": 12, "vout": 0.85, "iout": 12,
        "vref": 0.8, "l": 0.33e-6, "cout": 2.824e-3, "fsw": 500e3})
    n = r["nominal"]
    assert n["loop_fc_hz"] == pytest.approx(50e3, rel=0.4)
    assert n["loop_pm_deg"] > 40


@pytest.mark.parametrize("spec", [
    {"vout": 1.8, "iout": 1.0, "i_lo": 0.01, "cout": 48.4e-6},
    {"vout": 3.3, "iout": 0.3, "cout": 10e-6},
])
def test_ldo_dips_recovers_and_reads_its_loop(spec):
    """A load step dips the rail and the rail comes back. With a flat error
    amp gain it sagged and stayed there, so the dip against the settled rail
    read 0 (TPS7A47 board: 20 mV measured, 0.0 predicted)."""
    n = run("regulator", {"topology": "ldo", "vin": 5, "temps": [25],
                          **spec})["nominal"]
    assert n["step_dip"] > 2e-3
    assert n["step_ovs"] > 2e-3
    assert abs(n["load_reg"]) < 1e-3
    assert n["loop_fc_hz"] == pytest.approx(300e3, rel=0.15)
    assert n["loop_pm_deg"] > 45


@pytest.mark.parametrize("cout,esr", [(220e-6, 0.025), (47e-6, 0.035)])
def test_an_ldo_with_a_tantalum_output_dips_by_its_esr(cout, esr):
    """The capacitor's zero comes a decade or more before `ugf`. The gain
    went flat there and never crossed one at `ugf`, so a 3 A edge dipped
    5.6 mV where the capacitor's own ESR drops 75 mV (ISL75051A board:
    67 mV measured)."""
    n = run("regulator", {"topology": "ldo", "vin": 3.3, "vout": 2.5,
                          "iout": 3, "i_lo": 0, "cout": cout, "esr": esr,
                          "slew": 30e6, "temps": [25]})["nominal"]
    assert n["loop_fc_hz"] == pytest.approx(300e3, rel=0.15)
    assert n["loop_pm_deg"] > 60
    assert 0.7 * 3 * esr < n["step_dip"] * 2.5 < 1.3 * 3 * esr


@pytest.mark.parametrize("top", ["ldo", "buck"])
def test_a_second_branch_split_from_one_bank_changes_nothing(top):
    """Two equal ceramics as one lump, or one of them as the fast branch,
    are the same circuit."""
    p = {"vin": 5, "vout": 3.3, "iout": 1, "temps": [25], "topology": top}
    if top == "buck":
        p |= {"l": 4.7e-6, "fsw": 500e3}
    one = run("regulator", {**p, "cout": 44e-6, "esr": 0.005})["nominal"]
    two = run("regulator", {**p, "cout": 22e-6, "esr": 0.01, "cfast": 22e-6,
                            "esr_fast": 0.01})["nominal"]
    for k in ("step_dip", "step_ovs", "loop_pm_deg", "loop_fc_hz"):
        assert two[k] == pytest.approx(one[k], rel=0.03), k


def test_a_feed_forward_capacitor_speeds_the_loop_up():
    """Across the upper divider resistor it passes fast changes whole, so the
    loop crosses higher and dips less; one too small to matter does nothing."""
    p = {"topology": "buck", "vin": 24, "vout": 5.077, "iout": 3,
         "vref": 0.596, "rtop": 100e3, "rbot": 13.3e3, "l": 10e-6,
         "cout": 40e-6, "fsw": 400e3, "gm": 240e-6, "rc": 44.8e3,
         "cc": 1.22e-9, "temps": [25]}
    none = run("regulator", p)["nominal"]
    tiny = run("regulator", {**p, "cff": 1e-15})["nominal"]
    some = run("regulator", {**p, "cff": 75e-12})["nominal"]
    for k in ("step_dip", "loop_fc_hz"):
        assert tiny[k] == pytest.approx(none[k], rel=0.01), k
    assert some["loop_fc_hz"] > 1.5 * none["loop_fc_hz"]
    assert some["step_dip"] < 0.9 * none["step_dip"]


def test_a_loop_with_a_feed_forward_capacitor_is_no_pass():
    """The board's own network gets a verdict, and with the capacitor none:
    no measured buck loop with one came inside (eng/sim/MEASURED.md)."""
    p = {"topology": "buck", "vin": 24, "vout": 5.077, "iout": 3,
         "vref": 0.596, "rtop": 100e3, "rbot": 13.3e3, "l": 10e-6,
         "cout": 40e-6, "fsw": 400e3, "gm": 240e-6, "rc": 44.8e3,
         "cc": 1.22e-9, "temps": [25]}

    def pm(where, **more):
        return [c for c in run("regulator", {**p, **more}).get(where, [])
                if c["measure"] == "loop_pm_deg"]
    assert pm("checks")[0]["ok"] is True
    (c,) = pm("reported_checks", cff=75e-12)
    assert c["ok"] is None and "not to be relied on" in c["note"]


def test_a_whole_feedback_network_goes_into_the_loop():
    """The resistor in series with cff, the capacitor across rbot and the
    resistor above them change the loop by what the network passes at the
    crossover; at values too small to matter they change nothing."""
    p = {"topology": "boost", "vin": 12, "vout": 28, "iout": 0.1,
         "vref": 1.229, "rtop": 49.9e3, "rbot": 2.32e3, "cff": 0.1e-6,
         "l": 33e-6, "cout": 990e-6, "esr": 0.497, "cfast": 4.46e-6,
         "fsw": 1006e3, "gm": 360e-6, "rc": 1.5e3, "cc": 0.47e-6,
         "ri": 0.015, "ilim": 6.6, "q_sample": 0.0162, "temps": [25]}
    none = run("regulator", {**p, "cff": 1e-12})["nominal"]
    tiny = run("regulator", {**p, "cff": 1e-12, "rser": 0.01})["nominal"]
    for k in ("step_dip", "loop_fc_hz"):
        assert tiny[k] == pytest.approx(none[k], rel=0.01), k
    lower = run("regulator", {**p, "rff": 3.01e3, "cbot": 0.1e-6,
                              "rser": 634})["nominal"]
    alone = run("regulator", {**p, "rff": 3.01e3})["nominal"]
    assert lower["loop_fc_hz"] < 0.5 * alone["loop_fc_hz"]
    with pytest.raises(ValueError, match="give cff"):
        run("regulator", {**p, "cff": 0, "rff": 3.01e3})


def test_a_ceramic_beside_a_tantalum_takes_the_edge():
    p = {"topology": "ldo", "vin": 5, "vout": 3.3, "iout": 0.3,
         "cout": 22e-6, "esr": 2.3, "temps": [25]}
    alone = run("regulator", p)["nominal"]
    both = run("regulator", {**p, "cfast": 20e-6})["nominal"]
    assert alone["step_dip"] > 5 * both["step_dip"]
    assert both["loop_fc_hz"] == pytest.approx(300e3, rel=0.15)


def test_an_ldos_load_step_is_never_a_pass():
    """Under the limit it is reported, over it a finding, `ugf` and ESR given
    or not: the model read the step up to 21 times too small on a board where
    both were given (ISL75055SLH)."""
    def step(limit, **k):
        r = run("regulator", {**LDO, "step_dv": limit, **k})
        rows = r["checks"] + r.get("reported_checks", [])
        return r["status"], {c["ok"] for c in rows
                             if c["measure"] in ("step_dip", "step_ovs")}
    for given in ({}, {"ugf": 196e3, "esr": 0.0075, "slew": 1e6}):
        assert step(0.5, **given) == ("reported", {None})
        assert step(1e-4, **given) == ("finding", {False})
    # nothing else about the LDO stops being judged
    r = run("regulator", LDO)
    assert {"vout_ss", "t_start"} <= {c["measure"] for c in r["checks"]}


def test_an_unknown_esr_is_reported_and_never_passes():
    p = {"topology": "ldo", "vin": 5, "vout": 3.3, "iout": 0.3,
         "cout": 22e-6, "esr": 0.1, "temps": [25]}
    known = run("regulator", {**p, "step_dv": 1e-4})
    assert known["status"] == "finding"
    r = run("regulator", {**p, "step_dv": 1e-4,
                          "esr_unknown": "C3 (22uF tantalum)"})
    assert r["status"] == "reported"
    said = {c["measure"] for c in r["reported_checks"]}
    assert {"step_dip", "step_ovs"} <= said
    assert "C3" in str(r["reported_checks"])


def test_the_default_sampling_q_lowers_the_phase_margin_and_is_assumed():
    p = {"topology": "buck", "vin": 12, "vout": 3.3, "iout": 2, "l": 4.7e-6,
         "cout": 44e-6, "fsw": 500e3, "rc": 60e3, "cc": 4.7e-9,
         "temps": [25]}
    b = blocks.bench("regulator", p)
    assert any("q_sample" in a or "sampling Q" in a for a in b["assumed"])
    pm = {q: run("regulator", {**p, **q_})["nominal"]["loop_pm_deg"]
          for q, q_ in (("default", {}), ("one", {"q_sample": 1.0}),
                        ("same", {"q_sample": 0.45}))}
    assert pm["default"] == pytest.approx(pm["same"], abs=1e-6)
    # the crossover is about 1/15 of the switching rate; far below that the
    # sampling pole adds almost no phase and Q hardly matters
    assert pm["default"] < pm["one"] - 3


def _follower(**amp):
    return {"in": "IN", "out": "OUT", "temps": [25], "f_ref": 1,
            "f_start": 0.1, "f_stop": 10, "parts": [
                {"ref": "RL", "kind": "R", "nodes": ["OUT", "GND"],
                 "value": 1e5}],
            "opamps": [{"ref": "U1", "inp": "IN", "inn": "OUT", "out": "OUT",
                        "gbw_hz": 10e6, "en": 4e-9, "in": 1e-15, **amp}]}


def test_low_frequency_noise_adds_the_sheet_s_peak_to_peak():
    """en_lf_pp is the sheet's 0.1 to 10 Hz figure, 6.6 sigma: a follower
    must give it back over that band."""
    r = run("stage", _follower(en_lf_pp=250e-9))
    assert r["nominal"]["noise_rms"] == pytest.approx(250e-9 / 6.6, rel=0.05)
    w = run("stage", _follower())
    assert w["nominal"]["noise_rms"] == pytest.approx(4e-9 * 9.9 ** 0.5,
                                                      rel=0.05)
    b = blocks.bench("stage", _follower())
    assert any("no 1/f noise" in a for a in b["assumed"])


def _clamp(**k):
    return {"line": "LINE", "temps": [25],
            "protected": {"node": "LINE", "vmax": 100, "c": 5e-12},
            "parts": [{"ref": "C1", "kind": "C", "nodes": ["LINE", "GND"],
                       "value": 1e-6}],
            "clamps": [{"ref": "D1", "nodes": ["LINE", "GND"],
                        "vbr_min": 36.7, "vbr_max": 40.6, "it": 1e-3,
                        "vc": 53.3, "ipp": 7.5, "vrwm": 33, **k}],
            "v_work": 24, "esd": None, "surge": {"kv": 0.5, "z": 42}}


def test_a_10_1000_rating_is_converted_to_the_8_20_surge():
    """Vc at the long pulse's current reads a hotter junction than an 8/20
    surge makes: the same numbers clamp lower, and may carry 4 x the
    current. The breakdown under it does not move."""
    long = run("protect", _clamp(ipp_wave="10/1000"))["nominal"]
    short = run("protect", _clamp(ipp_wave="8/20"))["nominal"]
    bare = run("protect", _clamp())["nominal"]
    assert bare["surge_vpin_p"] == pytest.approx(short["surge_vpin_p"])
    assert 40.6 < long["surge_vpin_p"] < short["surge_vpin_p"] - 3

    def cap(**k):
        b = blocks.bench("protect", _clamp(**k))
        return b, [x["max"] for x in b["bounds"]
                   if x["measure"].startswith("surge_d1_ipk")]
    b8, m8 = cap(ipp_wave="8/20")
    b10, m10 = cap(ipp_wave="10/1000")
    assert m8[0] == pytest.approx(7.5) and m10[0] == pytest.approx(30)
    assert not any("ipp_wave" in a for a in b8["assumed"] + b10["assumed"])
    assert any("ipp_wave" in a for a in cap()[0]["assumed"])
    with pytest.raises(ValueError, match="ipp_wave"):
        cap(ipp_wave="10/700")


def gaps(r):
    """input -> the measures whose verdict it could change; every missing
    input has its warning."""
    out = {g["input"]: {f["measure"] for f in g["flips"]}
           for g in r.get("missing_inputs", [])}
    for name in out:
        assert any(w.startswith(f"{name} not given") for w in r["warnings"])
    return out


BUCK = {"topology": "buck", "vin": 12, "vout": 3.3, "iout": 3, "l": 4.7e-6,
        "cout": 94e-6, "fsw": 500e3, "rc": 127e3, "cc": 200e-12,
        "gm": 200e-6, "temps": [25]}
LDO = {"topology": "ldo", "vin": 5, "vout": 3.3, "iout": 0.5, "cout": 10e-6,
       "temps": [25]}


def test_a_missing_load_edge_is_said_and_a_given_one_is_not():
    # 1 A/us is an instant to this loop: a pass stands
    assert gaps(run("regulator", BUCK)) == {"slew": set()}
    # and a failure may be the default's own (TPS54331 board: a 90 us edge)
    assert gaps(run("regulator", {**BUCK, "step_dv": 0.01})) == {
        "slew": {"step_dip", "step_ovs"}}
    assert gaps(run("regulator", {**BUCK, "slew": 1e6})) == {}


def _pm(r):
    return next(c for c in r["checks"] + r.get("reported_checks", [])
                if c["measure"] == "loop_pm_deg")


@pytest.mark.parametrize("floor", [5, 89])
def test_a_network_the_bench_designed_is_not_judged(floor):
    """Without rc and cc the margin is the bench's own design's: over the
    floor or under it, that says nothing about the board."""
    p = {**BUCK, "slew": 1e6, "pm_min": floor}
    given = run("regulator", p)
    assert _pm(given)["ok"] is (floor == 5)
    assert gaps(given) == {}
    for lost in (("rc", "cc"), ("cc",)):
        r = run("regulator", {k: v for k, v in p.items() if k not in lost})
        c = _pm(r)
        assert c["ok"] is None and c["reported"]
        assert "not the board's" in c["note"]
        assert c not in r["checks"] and r["status"] == "reported"
        # nor is its load step a pass; one over its limit stays a finding
        for m in ("step_dip", "step_ovs"):
            assert not [x for x in r["checks"] if x["measure"] == m]
            [x] = [x for x in r["reported_checks"] if x["measure"] == m]
            assert "Measure the step" in x["note"]
        assert gaps(r) == {"rc, cc": set()}
        r = run("regulator", {**{k: v for k, v in p.items()
                                 if k not in lost}, "step_dv": 1e-4})
        assert r["status"] == "finding"
        assert gaps(r) == {"rc, cc": {"step_dip", "step_ovs"}}


SHEET = {"topology": "buck", "vin": 5, "vout": 3.3, "iout": 2, "l": 3.9e-6,
         "cout": 39.5e-6, "fsw": 1.1e6, "ilim": 2.8, "tss": 4e-3, "rc": 18e3,
         "cc": 7.6e-9, "ri": 0.2, "q_sample": 0.2, "slew": 1e6, "temps": [25],
         "loop_src": "the sheet's block diagram"}


@pytest.mark.parametrize("floor", [5, 89])
def test_a_loop_read_off_a_data_sheet_gives_no_margin_verdict(floor):
    r = run("regulator", {**SHEET, "gm": 300e-6, "pm_min": floor})
    c = _pm(r)
    assert c["ok"] is None and "no measured loop has checked" in c["note"]
    assert c not in r["checks"] and gaps(r) == {}
    # its load step is judged, on the loop given
    assert {"step_dip", "step_ovs"} <= {c["measure"] for c in r["checks"]}


def test_a_gm_nobody_gave_is_said_with_the_value_that_passes():
    r = run("regulator", {**SHEET, "step_dv": 0.08})
    assert gaps(r) == {"gm": {"step_dip", "step_ovs"}}
    [g] = r["missing_inputs"]
    assert g["taken"] == "200 uA/V"
    [need] = [f["passes_above"] for f in g["flips"]
              if f["measure"] == "step_dip"]
    dip = run("regulator", {**SHEET, "gm": need})["nominal"]["step_dip"]
    assert dip == pytest.approx(0.08, rel=0.1)


def test_a_slow_loop_has_settled_before_the_rail_is_read():
    """The AP63203's own loop crosses at 17 kHz, not at fsw/10. The bench
    held each load for 40 cycles of fsw/10 and read the full-load rail 50 mV
    low, on its way back: a false finding on one of our boards."""
    n = run("regulator", {**SHEET, "gm": 200e-6})["nominal"]
    assert n["loop_fc_hz"] < 20e3
    assert n["vout_hi"] == pytest.approx(3.3, rel=2e-3)
    assert n["step_dip"] == pytest.approx(n["step_ovs"], rel=0.02)


def test_a_faster_edge_than_the_default_adds_little():
    from eng.sim.blocks.regulator import FAST_EDGE
    dip = {}
    for x in (FAST_EDGE, 0.03):
        tr = x / (2 * math.pi * 46e3)
        dip[x] = run("regulator", {**BUCK, "slew": 2.7 / tr})[
            "nominal"]["step_dip"]
    assert dip[FAST_EDGE] < dip[0.03] < 1.05 * dip[FAST_EDGE]


def test_a_missing_ldo_bandwidth_is_said_with_the_value_that_passes():
    # met, the step is only reported: no verdict for the bandwidth to change
    p = {**LDO, "slew": 1e6}
    assert gaps(run("regulator", p)) == {"ugf": set()}
    p["step_dv"] = 0.9 * run("regulator", p)["nominal"]["step_dip"]
    r = run("regulator", p)
    assert "step_dip" in gaps(r)["ugf"]
    f = next(f for f in r["missing_inputs"][0]["flips"]
             if f["measure"] == "step_dip")
    assert not f["ok"] and f["passes_above"] > 300e3
    # the bandwidth it names is about right: still a finding at half of it
    at = {k: run("regulator", {**p, "ugf": k * f["passes_above"]})
          for k in (.5, 2)}
    ok = {k: next(c["ok"] for c in v["checks"] + v.get("reported_checks", [])
                  if c["measure"] == "step_dip") for k, v in at.items()}
    assert ok == {.5: False, 2: None}
    assert gaps(at[2]) == {}


def test_missing_turn_on_delays_are_said_and_given_ones_are_not():
    def rails(a=None, pg=None, b=None):
        return {"vin": 5.0, "order": [["a", "b"]], "t_max": 0.01, "rails": [
            {"name": "a", "vout": 3.3, "pg_delay": pg, "en": {"delay": a}},
            {"name": "b", "vout": 1.8, "en": {"node": "PG:a", "delay": b}}]}
    # b waits for a, so a longer delay only widens the gap: just t_all
    r = run("sequence", rails())
    assert gaps(r) == {"enable delay of a, b": {"t_all"},
                       "pg_delay of a, b": {"t_all"}}
    assert r["missing_inputs"][0]["effects"]["gap_a_b"] == "low"
    # 0 is a value: it was looked up
    assert gaps(run("sequence", rails(0, 0, 0))) == {
        "pg_delay of b": {"t_all"}}
    # side by side, a's own delay eats the gap
    p = rails(None, 0, 2e-3)
    p["rails"][1].update(en={"delay": 2e-3}, pg_delay=0)
    r = run("sequence", p)
    # (the gap itself is reported, never passed: two timers set it)
    assert gaps(r) == {"enable delay of a": {"t_all"}}
    assert r["missing_inputs"][0]["effects"]["gap_a_b"] == "high"


def test_a_small_ldo_is_measured_after_its_output_cap_has_charged():
    """10 mA into 8 uF: the guessed 16 mA limit takes about 1.4 ms to bring
    the rail up, far past the 0.2 ms soft start. Read before that, a sound
    2.5 V rail showed 0.88 V."""
    n = run("regulator", {"topology": "ldo", "vin": 5.25, "vout": 2.5,
                          "iout": 0.01, "cout": 8e-6, "temps": [25]})["nominal"]
    assert n["vout_ss"] == pytest.approx(2.5, rel=0.01)
    assert n["step_dip"] < 0.05


def test_a_ripple_on_an_unknown_esr_is_reported_and_never_passes():
    p = {**BUCK, "slew": 1e6, "ripple_max": 1.0}
    for given, ok in (({}, True), ({"esr_unknown": "C3 (tantalum)"}, None)):
        r = run("regulator", {**p, **given})
        [c] = [c for c in r["checks"] + r.get("reported_checks", [])
               if c["measure"] == "ripple"]
        assert c["ok"] is ok


def _thin(out):
    return {c["measure"]: c["thin"] for c in out["checks"]
            if c.get("thin") is not None}


def _room_cases():
    """(block, spec, the measure, the key of its limit, its margin)"""
    surge = {"line": "L", "temps": [25],
             "protected": {"node": "L", "rail": None, "vmax": 30},
             "clamps": [{**USBLC6, "ref": "U2", "nodes": ["L", "GND"],
                         "rail": None}],
             "v_work": 5.0, "esd": None, "surge": {"kv": 0.5, "z": 100}}
    rail = {"name": "a", "vout": 3.3, "tss": 5e-3, "cout": 200e-6,
            "iout": 0.1, "en": {"th": 3.0}}
    source = {"vin": 5.0, "rsrc": 1e-2, "cin": 1e-6, "iin_max": 50.0}
    own = {**BUCK, "slew": 1e6, "ripple_max": 1.0}
    return {
        "surge clamp": ("protect", surge, "surge_vpin_p", "vmax", 0.15),
        "inrush, buck": ("sequence", {**source, "rails": [rail]}, "iin_pk",
                         "iin_max", 0.4),
        "inrush, switch": ("sequence", {**source, "rails": [
            {**rail, "linear": True}]}, "iin_pk", "iin_max", 0.4),
        "ripple": ("regulator", own, "ripple", "ripple_max", 1.5),
        "buck step, own loop": ("regulator", own, "step_dip", "step_dv",
                                0.35),
        "buck step, sheet's loop": ("regulator", {**SHEET, "gm": 300e-6},
                                    "step_dip", "step_dv", 0.4)}


@pytest.mark.parametrize("kind", [
    "surge clamp", "inrush, buck", "inrush, switch", "ripple",
    "buck step, own loop", "buck step, sheet's loop"])
def test_a_pass_with_less_room_than_its_kind_needs_is_thin(kind):
    """A limit 5 % further off than the margin is a plain pass, one 5 % nearer
    a thin one, and one the number breaks a finding."""
    block, p, measure, key, margin = _room_cases()[kind]

    def at(limit):
        if key == "vmax":
            return run(block, {**p, "protected": {**p["protected"],
                                                  key: limit}})
        return run(block, {**p, key: limit})
    value = at(1e3)["nominal"][measure]
    assert value > 0
    limit = value * (1 + margin)
    roomy, tight = at(1.05 * limit), at(0.95 * limit)
    assert measure not in _thin(roomy)
    assert _thin(tight)[measure] == pytest.approx(0.95 * value, rel=1e-3)
    for r in (roomy, tight):
        [c] = [c for c in r["checks"] if c["measure"] == measure]
        assert c["ok"] is True
    broken = at(0.9 * value)
    assert measure not in _thin(broken)
    assert [c["ok"] for c in broken["checks"]
            if c["measure"] == measure] == [False]


def test_a_ripple_without_a_stated_limit_gets_no_verdict():
    r = run("regulator", {**BUCK, "slew": 1e6})
    assert "ripple" in r["nominal"]
    assert not [c for c in r["checks"] + r.get("reported_checks", [])
                if c["measure"] == "ripple"]

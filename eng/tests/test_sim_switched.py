"""The averaged buck model against the same circuit stepped cycle by cycle."""
import pytest

pytest.importorskip("numpy")

from eng import sim  # noqa: E402
from eng.sim import bench, blocks, measured, post, switched  # noqa: E402

needs_ngspice = pytest.mark.skipif(not sim.get("ngspice").available(),
                                   reason="ngspice not installed")
BOOST_ROWS = ("fc_12v", "pm_12v")


@needs_ngspice
def test_the_averaged_buck_agrees_with_the_switched_circuit():
    case = measured.load_case("tps54331-evm")
    case["rows"] = [r for r in case["rows"] if r["key"] in ("fc", "pm", "gm")]
    case["spec"]["esr"] = 2e-3
    ref = switched.margins(*switched.loop_gain(
        [case["spec"]], [2e-3], points=14, steps=120, cycles=500)[0])
    got = measured.predict(case)
    assert got["fc"] == pytest.approx(ref["fc"], rel=0.05)
    assert got["pm"] == pytest.approx(ref["pm"], abs=2)
    assert got["gm"] == pytest.approx(ref["gm"], abs=2)


@needs_ngspice
def test_every_buck_agrees_with_the_switched_circuit_at_every_ramp():
    """Without its current loop's output resistance the block read up to
    8 deg low with a steep ramp. No board's measurement is used here."""
    got = switched.every_ramp(points=16, steps=100, cycles=500)
    assert {cid for cid, _ in got} == set(switched.RAMPS)
    assert len(got) == 14 + sum(a is not None for v in
                                switched.RAMPS.values() for a in v)
    for key, (block, ref) in got.items():
        assert block["pm"] == pytest.approx(ref["pm"], abs=2), key
        assert block["fc"] == pytest.approx(ref["fc"], rel=0.02), key


def test_the_switched_circuit_does_not_depend_on_its_step_or_tone():
    """The TPS54620's switch turns off on a step's edge; its margin moved
    by 4 deg with the size of the tone."""
    spec = {"ro_ea": 10e6, **measured.load_case("tps54620-evm")["spec"]}
    pm = [switched.margins(*switched.loop_gain(
        [spec], [5e-3], points=14, steps=n, cycles=500, amp=a,
        low=0.05)[0])["pm"] for n, a in ((100, 7e-4), (200, 2e-4))]
    assert pm[0] == pytest.approx(pm[1], abs=0.5)


@needs_ngspice
def test_the_averaged_boost_agrees_with_the_switched_circuit():
    """So a boost's miss is in its inputs or its board, not the averaging."""
    case = measured.load_case("tps55340-evm")
    case["rows"] = [r for r in case["rows"] if r["key"] in BOOST_ROWS]
    esr = 4e-3 / 3
    case["spec"]["esr"] = esr
    ref = switched.margins(*switched.loop_gain(
        [case["spec"]], [esr], points=14, steps=120, cycles=500,
        low=0.005)[0])
    got = measured.predict(case)
    fc, pm = (got[k] for k in BOOST_ROWS)
    assert fc == pytest.approx(ref["fc"], rel=0.12)
    assert pm == pytest.approx(ref["pm"], abs=4)


@needs_ngspice
def test_a_boosts_phase_margin_is_never_a_pass():
    """Over the floor it is reported, under it a finding; a buck's passes."""
    def pm(case, floor):
        spec = {**measured.load_case(case)["spec"], "pm_min": floor}
        r = bench.run_bench(blocks.bench("regulator", spec), workers=2)
        rows = r["checks"] + r.get("reported_checks", [])
        return r["status"], next(c["ok"] for c in rows
                                 if c["measure"] == "loop_pm_deg")
    status, ok = pm("tps55340-evm", 5)
    assert ok is None and status != "pass"
    assert pm("tps55340-evm", 60) == ("finding", False)
    assert pm("tps54331-evm", 5)[1] is True


@needs_ngspice
def test_tps54424_cannot_pass_a_floor_the_real_board_misses():
    spec = measured.load_case("tps54424-evm")["spec"]

    def margin(floor):
        p = {**spec, "mpn": "TPS54424RNVR", "pm_min": floor,
             "temps": [25], "tolerance": {"analysis": None}}
        r = bench.run_bench(blocks.bench("regulator", p), workers=2)
        return next(c for c in r["checks"] + r.get("reported_checks", [])
                    if c["measure"] == "loop_pm_deg")

    c = margin(55)
    assert c["nom"] > 55 and c["ok"] is None and c["reported"]
    assert "49.5" in c["note"] and "SLVUB56A" in c["note"]
    assert margin(70)["ok"] is False


@needs_ngspice
def test_a_boosts_load_step_near_its_limit_is_a_thin_pass():
    """The real one was up to 1.52 times the block's (tps55340-pmp10486)."""
    spec = {**measured.load_case("tps55340-pmp10486")["spec"], "i_lo": 0.25}

    def dip(limit):
        r = bench.run_bench(blocks.bench("regulator",
                                         {**spec, "step_dv": limit}),
                            workers=2)
        c = next(c for c in r["checks"] if c["measure"] == "step_dip")
        return c["ok"], c.get("thin")
    ok, thin = dip(0.015)
    assert ok is True and thin == pytest.approx(0.015 / 1.6)
    assert dip(0.05) == (True, None)


def test_a_chips_ramp_in_amps_is_the_ramp_the_circuit_gets():
    for case, (average, _) in switched.RAMPS.items():
        if average:
            spec = measured.load_case(case)["spec"]
            q = switched.q_of_ramp(spec, average)
            cell = switched._Cell([{"chf": 0, "ro_ea": 10e6, **spec,
                                    "q_sample": q}], [5e-3], 1, None, 100)
            assert cell.ramp[0] / cell.ri[0] / spec["fsw"] == \
                pytest.approx(average)


def test_a_buck_takes_its_chips_own_ramp_by_part_name():
    from eng.sim.blocks import regulator
    for case, (average, _) in switched.RAMPS.items():
        spec = measured.load_case(case)["spec"]
        assert regulator.sampling_q(spec)[0] == pytest.approx(
            switched.q_of_ramp(spec, average) if average
            else regulator.Q_SAMPLE), case
    spec = measured.load_case("tps54318-evm")["spec"]

    def said(**kw):
        return "; ".join(blocks.bench("regulator", {**spec, **kw})["assumed"])
    own = "TI's average model of the TPS54318"
    assert own in said() and own in said(mpn="tps54318RTER")
    # another part, a boost, and a Q given by hand
    assert own not in said(mpn="TPS543180") and own not in said(mpn=None)
    assert "fitted on bucks" in said(topology="boost", vout=12)
    assert "sampling Q" not in said(q_sample=0.3) + said(q_sample=0.3)
    assert own not in said(q_sample=0.3)
    with pytest.raises(ValueError, match="half the switching frequency"):
        said(vout=0.95 * spec["vin"], l=spec["l"] / 100)


def test_an_error_amps_own_capacitance_comes_from_its_part_name():
    """gm / (2 pi bandwidth), as the TPS54360 data sheet's equation 16."""
    from eng.sim.blocks.regulator import comp_cap

    def pf(**kw):
        return 1e12 * comp_cap({"rc": 10e3, "fsw": 500e3, "chf": 47e-12,
                                **kw}) - 47
    for mpn, want in (("TPS54340QDDARQ1", 22.3), ("TPS54360DDA", 22.3),
                      ("tps54361", 22.3), ("TPS54561DPRR", 22.3),
                      ("TPS54331DR", 0.42), ("TPS43061RTER", 87.5),
                      ("TPS55340RTET", 114.6), ("LM5155DSSR", 45.5)):
        assert pf(mpn=mpn) == pytest.approx(want, rel=0.01), mpn
    # not on the list, a longer part number, one given by hand
    assert pf(mpn="TPS54620RGYR") == pf(mpn="TPS543600") == pf() == \
        pytest.approx(0, abs=1e-9)
    assert pf(mpn="TPS54360", c_ea=5e-12) == pytest.approx(5)
    assert pf(mpn="TPS54360", c_ea=0) == pytest.approx(0, abs=1e-9)
    # without chf the pole at half the switching frequency stands for both,
    # unless the amp's own is more
    bare = {"rc": 10e3, "fsw": 500e3}
    assert comp_cap(bare) == pytest.approx(63.7e-12, rel=0.01)
    assert comp_cap({**bare, "mpn": "TPS54360"}) == comp_cap(bare)
    assert comp_cap({**bare, "mpn": "TPS55340"}) == \
        pytest.approx(114.6e-12, rel=0.01)


def test_every_chip_on_the_bandwidth_list_is_on_a_measured_board():
    from eng.sim.blocks import regulator
    seen = {regulator._chip(c["spec"]) for c in measured.load_cases()}
    assert set(regulator.EA_BW) <= seen


def test_the_ripple_agrees_with_the_switched_circuit():
    todo = [("tps54331-evm", {"iout": 3}), ("tps54360-evm", {}),
            ("tps54424-evm", {"iout": 4}), ("tps54620-evm", {}),
            ("tps55340-evm", {}), ("lm3478-boost", {})]
    specs = [{**measured.load_case(c)["spec"], **w} for c, w in todo]
    esr = [s["esr"] for s in specs]
    for (cid, _), s, e, ref in zip(todo, specs, esr,
                                    switched.ripple(specs, esr)):
        got = post.ripple_pp(*[s[k] for k in (
            "topology", "vin", "vout", "iout", "l", "fsw", "cout")], e)
        assert got == pytest.approx(ref, rel=0.05), cid

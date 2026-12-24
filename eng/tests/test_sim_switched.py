"""The averaged buck model against the same circuit stepped cycle by cycle."""
import pytest

pytest.importorskip("numpy")

from eng import sim  # noqa: E402
from eng.sim import bench, blocks, measured, switched  # noqa: E402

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
    assert got["pm"] == pytest.approx(ref["pm"], abs=4)
    assert got["gm"] == pytest.approx(ref["gm"], abs=2)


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

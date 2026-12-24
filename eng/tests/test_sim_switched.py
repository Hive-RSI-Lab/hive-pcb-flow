"""The averaged buck model against the same circuit stepped cycle by cycle."""
import pytest

pytest.importorskip("numpy")

from eng import sim  # noqa: E402
from eng.sim import measured, switched  # noqa: E402


@pytest.mark.skipif(not sim.get("ngspice").available(),
                    reason="ngspice not installed")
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

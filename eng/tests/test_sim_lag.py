"""The lag a measured buck has beyond the simulated one, and its shapes."""
import pytest

np = pytest.importorskip("numpy")

from eng import sim  # noqa: E402
from eng.sim import lag, measured  # noqa: E402

needs_ngspice = pytest.mark.skipif(not sim.get("ngspice").available(),
                                   reason="ngspice not installed")
FSW, Q = 500e3, 0.25
F = np.geomspace(40e3, 0.4 * FSW, 5)


@pytest.mark.parametrize("shape, number, missing", [
    ("delay", 400e-9, 360 * F * 400e-9),
    ("pole", 300e3, np.degrees(np.arctan(F / 300e3))),
    ("ramp", 0.1, lag._sampling_lag(F, FSW, 0.1)
     - lag._sampling_lag(F, FSW, Q))])
def test_each_shape_finds_its_own_number(shape, number, missing):
    got, off = lag.fits(F, missing, FSW, Q)[shape]
    assert got == pytest.approx(number, rel=0.02)
    assert off < 0.5
    assert shape in lag.verdict(missing, {shape: (got, off)})


def test_a_board_that_lags_little_or_less_has_nothing_to_explain():
    for missing in (np.full(5, 4.9), np.full(5, -20.0)):
        assert lag.verdict(missing, {"delay": (0.0, 20.0)}) == "nothing"
    assert lag.verdict(np.array([0, 5.1]), {"delay": (0.0, 3.1)}) == "none"


def test_the_read_phases_follow_the_rule_and_their_cases():
    boards = lag.boards()
    assert len(boards) >= 8
    for cid, b in boards.items():
        rows = {r["key"]: r for r in measured.load_case(cid)["rows"]}
        f, spec = np.array(b["khz"]) * 1e3, lag.spec_of(cid, b["ceramics"])
        assert len(f) == len(b["phase"]) == 5, cid
        assert f[-1] <= 0.4 * spec["fsw"] * 1.001, cid
        assert np.ptp(np.diff(np.log(f))) < 0.02, cid
        # A plot counts only when it gives back what the case has.
        assert f[0] == pytest.approx(rows["fc"]["meas"], rel=0.05), cid
        assert b["phase"][0] == pytest.approx(rows["pm"]["meas"], abs=2), cid


@needs_ngspice
def test_the_block_phase_is_the_phase_margin_at_its_crossover():
    cid = "tps54331-evm"
    case = measured.load_case(cid)
    case["rows"] = [r for r in case["rows"] if r["key"] in ("fc", "pm")]
    case["spec"] = spec = lag.spec_of(cid, 2)
    got = measured.predict(case)
    (phase,) = lag.block_phase([spec], [np.array([got["fc"]])])
    assert phase[0] == pytest.approx(got["pm"], abs=0.5)

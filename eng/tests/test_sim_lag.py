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
        f, spec = np.array(b["khz"]) * 1e3, lag.spec_of(cid)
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
    case["spec"] = spec = lag.spec_of(cid)
    got = measured.predict(case)
    (phase,) = lag.block_phase([spec], [np.array([got["fc"]])])
    assert phase[0] == pytest.approx(got["pm"], abs=0.5)


def test_step_gain_is_charge_balance_with_both_compensation_caps():
    # beta = 1/4, 10 nF in total. 1 V us delivers gm * 0.25 uV s.
    spec = dict(topology="buck", rtop=3e3, rbot=1e3, rc=2e3, cc=9e-9,
                chf=900e-12, c_ea=100e-12)
    assert lag.step_gain(spec, 2, 1e-6) == pytest.approx(0.08)
    for bad in ({"topology": "boost"}, {"control": "D-CAP2"},
                {"cff": 1e-12}, {"chf": None}):
        with pytest.raises(ValueError):
            lag.step_gain({**spec, **bad}, 2, 1e-6)
    for bad in (0, -1, np.inf, np.nan):
        with pytest.raises(ValueError):
            lag.step_gain(spec, 2, bad)


@needs_ngspice
def test_tps54424_step_estimate_is_separate_from_nominal():
    cid = "tps54424-evm"
    spec = lag.spec_of(cid)
    before = spec.copy()
    got = lag.step_loop(spec, **lag.boards()[cid]["step"])
    assert spec == before
    assert spec["esr"] == pytest.approx(0.002)
    assert spec["gm"] == pytest.approx(0.0011)
    assert got["mean"]["gain"] == pytest.approx(0.02729, rel=0.001)
    # Both edges on their own, as well as the mean, must reproduce all
    # three readings of the separate loop plot to the original limits.
    rules = measured.allowed()
    for row in measured.load_case(cid)["rows"]:
        if row["key"] in ("fc", "pm", "gm"):
            for result in got.values():
                error = measured.error(row["kind"], result[row["key"]],
                                       row["meas"], rules)
                assert abs(error) <= rules[row["kind"]]["max"]

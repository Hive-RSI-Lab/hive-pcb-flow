"""The loop rule for the first peak of an ESD strike: package plus board."""
import pytest

pytest.importorskip("numpy")
from eng import sim  # noqa: E402
from eng.sim import esd_loop, measured  # noqa: E402

try:
    UP = sim.get("ngspice").available()
except Exception:
    UP = False
needs_ngspice = pytest.mark.skipif(not UP, reason="ngspice not installed")


def test_a_loop_is_its_package_plus_its_board():
    assert esd_loop.loop_l("0402") == pytest.approx(0.7e-9)
    assert esd_loop.loop_l("SOD-323", mm=1, vias=2) == pytest.approx(3.4e-9)
    assert esd_loop.loop_l("0201", mm=0, vias=0) == pytest.approx(0.2e-9)
    with pytest.raises(KeyError):
        esd_loop.loop_l("0603")


@needs_ngspice
def test_with_1_nh_it_is_the_block_every_esd_case_records():
    rows = {(r["case"], r["row"]): r for r in esd_loop.table()}
    want = [(c["id"], r) for c in measured.load_cases()
            for r in c["rows"] if r["kind"] == "v_esd_peak"]
    assert {k for k in rows if rows[k]["kind"] == "v_esd_peak"} == {
        (c, r["key"]) for c, r in want}
    for c, r in want:
        if r.get("err") is not None:
            assert rows[c, r["key"]]["err"][0] == pytest.approx(r["err"],
                                                                abs=2e-3)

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
    assert esd_loop.loop_l("DFN-0402") == pytest.approx(0.7e-9)
    assert esd_loop.loop_l("SOD-323", mm=1, vias=2) == pytest.approx(3.4e-9)
    assert esd_loop.loop_l("DFN-0201", mm=0, vias=0) == pytest.approx(0.2e-9)
    with pytest.raises(KeyError):
        esd_loop.loop_l("0603")


def test_a_footprint_name_gives_its_outline():
    for fp, want in {
            "aiee:SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BL": "SOT-23-6",
            "aiee:SOT-23-3_L2.9-W1.3-P1.90-LS2.4-BR": "SOT-23",
            "Package_TO_SOT_SMD:SOT-23": "SOT-23",
            "aiee:TSOT-26_L2.9-W1.6-P0.95-LS2.8-BL": "SOT-23-6",
            "Diode_SMD:D_SOD-323": "SOD-323",
            "aiee:SOD-323_L1.7-W1.3-LS2.6-BI": "SOD-323",
            "Diode_SMD:D_0402_1005Metric": "DFN-0402",
            "aiee:SOT-23-5_L2.9-W1.6-P0.95-LS2.8-BL": None,
            "aiee:SOT-23F_L2.9-W1.8-P1.90-LS2.4-BR": None,
            "aiee:SOT-223-3_L6.5-W3.4-P2.30-LS7.0-BR": None,
            "aiee:SOD-123_L2.7-W1.8-LS3.7-RD": None,
            "aiee:SMB_L4.6-W3.6-LS5.3-RD": None, "": None}.items():
        assert esd_loop.package_of(fp) == want, fp


def test_a_clamps_loop_comes_from_its_package():
    def nh(**c):
        got = esd_loop.clamp_l(c)
        return got and round(1e9 * got[0], 3)
    assert nh(package="SOD-323") == 3.0
    assert nh(package="SOD-323", loop_mm=2, loop_vias=2) == 4.4
    assert nh(package="DFN-0402", test_board=True) == 0.7
    assert nh() is None
    with pytest.raises(ValueError, match="give l_pkg"):
        nh(package="SMB")


@needs_ngspice
def test_1_nh_is_every_esd_cases_blind_number_and_the_rule_is_the_block():
    got = {(r["case"], r["row"]): r for r in esd_loop.table()}
    want = {(c["id"], r["key"]): r for c in measured.load_cases()
            for r in c["rows"] if r["kind"] == "v_esd_peak"}
    assert {k for k in got if got[k]["kind"] == "v_esd_peak"} == set(want)
    # frozen after the rule went into the block: its own number is the rule's
    later = {"esdm3551-esd", "tpd1e10b06-esd"}
    for k, r in want.items():
        assert got[k]["sim"][k[0] in later] == \
            pytest.approx(r["blind"], rel=3e-3)
        if r.get("err") is not None:
            assert got[k]["err"][1] == pytest.approx(r["err"], abs=2e-3)

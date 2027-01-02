"""The gate rule for a small regulator's load step: set from two plots."""
import pytest

from eng.sim import ldo_gate as G, measured


def test_more_load_a_faster_edge_and_no_load_all_dip_deeper():
    def dip(a, b, tr, wait=0.1):
        return G.step(0.2, 0.015, 1e-6, a, b, tr, 2.7e6, 4.9e6, wait)
    base = dip(1e-3, 0.1, 1e-6)
    assert dip(1e-3, 0.2, 1e-6) > base > dip(1e-3, 0.1, 5e-6)
    assert dip(0, 0.1, 1e-6) > base + 0.05
    assert dip(0, 0.1, 1e-6) > dip(0, 0.1, 1e-6, wait=0.0)


def test_the_setting_gives_back_the_plots_it_was_read_from():
    light, none = ((1e-3, 0.1, 1e-6, 1e-6, 0.113, 0.061),
                   (0, 0.1, 1e-6, 1e-6, 0.195, 0.065))
    _, out = G.predict(0.2, 0.015, light, none, [light, none])
    assert out[0][0] == pytest.approx(0.113, rel=0.02)
    assert out[1][0] == pytest.approx(0.195, rel=0.02)
    assert out[0][1] * out[1][1] == pytest.approx(0.061 * 0.065, rel=0.04)


def test_the_plots_it_was_shaped_on():
    assert G.known() == (3, 0, 6)


@pytest.mark.parametrize("cid", G.CASES)
def test_the_rule_still_gives_what_was_written_before_the_reading(cid):
    """`gate` is frozen: the same two plots must still give the same numbers."""
    c = measured.load_case(cid)
    g, s = c["gate"], c["spec"]
    f = {k: [float(x) for x in v] for k, v in g["read_first"].items()}
    a, b = {"tps7a21-ds": (1e-3, 0.5)}.get(cid, (1e-3, 0.1))
    tr = 0.99e-6 if cid == "tps7a05-ds" else 1e-6
    plot = [(a, b, tr, s["cout"], *f["light"]),
            (0, b, 1e-6, s["cout"], *f["none"])]
    rows = [r for r in c["rows"] if r["metric"] == "step_dip"]
    w = [{**s, **r["with"]} for r in rows]
    w = [{k: float(v) for k, v in x.items() if k != "topology"} for x in w]
    _, out = G.predict(s["iout"], s["esr"], *plot, [
        (x["i_lo"], x["iout"], (x["iout"] - x["i_lo"]) / x["slew"],
         x["cout"]) for x in w])
    for r, (dip, ovs) in zip(rows, out):
        tag = r["key"][3:]
        assert dip == pytest.approx(float(g["dip" + tag]), rel=0.01), tag
        assert ovs == pytest.approx(float(g["ovs" + tag]), rel=0.01), tag


def test_the_result_in_measured_md_and_that_the_block_does_not_use_it():
    rows = G.table()
    assert G.score(rows, "gate") == (17, 7, 27)
    assert G.score(rows, "block") == (4, 22, 27)
    assert not G.passes(rows)
    from eng.sim.blocks import regulator
    assert "ldo_gate" not in open(regulator.__file__, encoding="utf-8").read()


def test_the_bar_needs_all_three_parts():
    good = [{"meas": 1.0, "block": 9.0, "gate": 1.1}] * 2
    off = [{"meas": 1.0, "block": 9.0, "gate": 2.0}]
    low = [{"meas": 1.0, "block": 9.0, "gate": 0.5}]
    assert G.passes(good + off) and not G.passes(good + low)
    assert not G.passes(good + off * 2)

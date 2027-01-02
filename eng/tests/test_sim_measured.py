"""The simulator held to published measurements (eng/sim/cases).

Parent: validation of a numerical model against published measurements

Every case is simulated again and each number must be no further from what
was measured than the error recorded in the case (`err`), give or take a
tenth of what cases/allowed.yaml allows its kind. A change that brings a
number closer passes; record it with `python -m eng.sim.measured accept ID`.
"""
from __future__ import annotations

import os

import pytest

from eng import sim
from eng.sim import measured

CASES = {c["id"]: c for c in measured.load_cases()}
RULES = measured.allowed()
try:
    UP = sim.get("ngspice").available()
except Exception:  # noqa: BLE001 - no library is a skip, not a failure
    UP = False


@pytest.mark.parametrize("cid", CASES)
def test_the_case_file_is_whole(cid):
    c = CASES[cid]
    assert c["group"] in ("find", "hold") and c["url"].startswith("https://")
    assert c["qualifies"] and c["schematic"] and c["plot"]
    keys = [r["key"] for r in c["rows"]]
    assert len(keys) == len(set(keys))
    for r in c["rows"]:
        assert r["kind"] in RULES and r["defn"], r["key"]
        if r["blind"] is None:
            assert r.get("cause"), f"{r['key']}: never predicted, no reason"
        if r.get("meas") is None:
            assert r.get("cause"), f"{r['key']}: no reading and no reason"
        else:
            assert r.get("err") is not None or r["blind"] is None, r["key"]
            e = measured.error(r["kind"], r["blind"], r["meas"], RULES)
            ok = e is not None and abs(e) <= RULES[r["kind"]]["max"]
            assert ok or r.get("cause"), f"{r['key']} missed, no cause given"


def _one_plot(cases) -> list:
    """Pairs of cases whose loop plots are the same one, as near as a plot
    can be read: crossover within 2 %, phase margin 1.5 deg, gain margin
    0.3 dB."""
    got = [(c["id"], {r["kind"]: r["meas"] for r in c["rows"]
                      if r["kind"] in ("loop_fc", "loop_pm", "loop_gm")
                      and r.get("meas") is not None}) for c in cases]
    got = [(i, m) for i, m in got if len(m) == 3]
    return [(i, j) for n, (i, a) in enumerate(got) for j, b in got[n + 1:]
            if abs(a["loop_fc"] / b["loop_fc"] - 1) < 0.02
            and abs(a["loop_pm"] - b["loop_pm"]) < 1.5
            and abs(a["loop_gm"] - b["loop_gm"]) < 0.3]


def test_no_loop_plot_counts_twice():
    """TI printed one chip's plot in another's guide twice (TPS54623,
    TPS54318). Compare the two pictures before counting such a pair."""
    assert _one_plot(CASES.values()) == []
    twin = dict(CASES["tps54318-evm"], rows=[
        {"kind": "loop_fc", "meas": 45300}, {"kind": "loop_pm", "meas": 53.8},
        {"kind": "loop_gm", "meas": 17.8}])
    assert _one_plot([CASES["tps54218-evm"], twin]) == [
        ("tps54218-evm", "tps54318-evm")]


def test_ci_runs_the_comparison():
    """Without the library the comparison below skips and guards nothing."""
    assert UP or not os.environ.get("CI"), "no ngspice library in CI"


def test_accept_does_not_loosen_the_level(monkeypatch, tmp_path):
    (tmp_path / "x.yaml").write_text(
        "id: x\nspec: {}\nrows:\n  - key: a\n    kind: gain\n"
        "    metric: m\n    meas: 1.0\n    err: 0.1\n", "utf-8")
    monkeypatch.setattr(measured, "CASES", tmp_path)
    monkeypatch.setattr(measured, "allowed", lambda: RULES)

    def level(v, **k):
        monkeypatch.setattr(measured, "predict", lambda c: {"a": v})
        measured.accept("x", **k)
        return measured.load_case("x")["rows"][0]["err"]
    for bad in (1.2, 0.8, None):
        with pytest.raises(SystemExit, match="further"):
            level(bad)
    assert level(1.05) == pytest.approx(0.05)
    assert level(1.2, worse=True) == pytest.approx(0.2)


def test_freeze_fills_only_rows_never_predicted_or_read(monkeypatch,
                                                        tmp_path):
    row = "  - key: {}\n    kind: gain\n    metric: m\n"
    (tmp_path / "x.yaml").write_text(
        "id: x\nspec: {}\nrows:\n" + row.format("a") + "    blind: 1.0\n"
        + row.format("b") + "    meas: 1.0\n" + row.format("c")
        + row.format("d") + "    blind: null\n", "utf-8")
    monkeypatch.setattr(measured, "CASES", tmp_path)
    monkeypatch.setattr(measured, "predict",
                        lambda c: dict.fromkeys("abcd", 7.0))
    assert measured.freeze("x") == {"c": 7.0}
    got = {r["key"]: r.get("blind") for r in measured.load_case("x")["rows"]}
    assert got == {"a": 1.0, "b": None, "c": 7.0, "d": None}
    with pytest.raises(SystemExit, match="not blind"):
        measured.freeze("x")


@pytest.mark.skipif(not UP, reason="ngspice library not found "
                    "(set ENG_NGSPICE_LIB)")
@pytest.mark.parametrize("cid", CASES)
def test_no_further_from_the_measurement_than_recorded(cid):
    c = CASES[cid]
    now = measured.predict(c)
    for r in c["rows"]:
        if r.get("meas") is None:
            continue
        e = measured.error(r["kind"], now[r["key"]], r["meas"], RULES)
        if r.get("err") is None:
            assert now[r["key"]] is None, \
                f"{r['key']} has a value now: accept it"
            continue
        room = abs(r["err"]) + 0.1 * RULES[r["kind"]]["max"]
        assert e is not None and abs(e) <= room, \
            (r["key"], now[r["key"]], r["meas"], f"error was {r['err']}")


@pytest.mark.skipif(not UP, reason="ngspice library not found "
                    "(set ENG_NGSPICE_LIB)")
@pytest.mark.parametrize("cid, name", [
    ("tps54331-evm", "slew"), ("tps7a47-evm", "ugf"),
    ("lm3881-seq", "enable delay of v1v1, v1v325")])
def test_the_misses_an_input_explains_come_with_its_warning(cid, name):
    from eng.sim import blocks
    from eng.sim.bench import run_bench
    c = CASES[cid]
    r = run_bench(blocks.bench(c["block"], {
        "temps": [25], **c["spec"], "tolerance": {"analysis": None}}),
        workers=2)
    assert any(w.startswith(f"{name} not given") for w in r["warnings"])


GOT = measured.beyond(list(CASES.values()))


@pytest.mark.parametrize("kind", GOT)
def test_a_pass_with_its_margin_is_wrong_one_time_in_ten_at_most(kind):
    """A kind that fails here needs a larger margin in margins.yaml or
    `rely: false` there, in MEASURED.md and in the report's text."""
    d = GOT[kind]
    assert d["blind"]["n"] and d["now"]["n"], "no case left to count"
    if d["rule"]["rely"]:
        assert not measured.too_often(d), d
    else:
        assert d["rule"]["why"]


def test_every_number_a_report_judges_is_counted():
    """A new row of a judged kind must land in a kind of margins.yaml."""
    judged = {"step_dv", "loop_pm", "ripple", "v_clamp", "v_esd_peak",
              "v_plug", "i_inrush", "i_plug", "i_surge", "t_gap"}
    assert judged <= set(RULES)
    for c in CASES.values():
        for r in c["rows"]:
            k = measured.margin_kind(c, r)
            assert (k in GOT) if r["kind"] in judged else k is None, \
                (c["id"], r["key"], k)


def _clamps(*reals):
    """Surge clamps, each predicted at 10 V and measured at a real value."""
    return [{"id": f"x{n}", "block": "protect", "spec": {}, "rows": [
        {"key": "v", "kind": "v_clamp", "metric": "surge_vline_max",
         "blind": 10.0, "meas": v, "err": (10.0 - v) / v}]}
        for n, v in enumerate(reals)]


def test_a_kind_that_passes_too_often_trips_the_count(monkeypatch, capsys):
    ok = _clamps(*[11.0] * 9, 11.6)
    d = measured.beyond(ok)["surge_clamp"]
    assert (d["blind"]["k"], d["now"]["k"], d["blind"]["n"]) == (1, 1, 10)
    assert not measured.too_often(d)
    bad = _clamps(*[11.0] * 8, 11.6, 12.0)
    d = measured.beyond(bad)["surge_clamp"]
    assert d["blind"]["bad"] == 2 and measured.too_often(d)
    monkeypatch.setattr(measured, "load_cases", lambda: bad)
    assert measured.main(["margins"]) == 1
    assert "surge_clamp: more than 1 in 10" in capsys.readouterr().out


def test_worse_is_the_side_that_hurts():
    high, low = {"worse": "high"}, {"worse": "low", "deg": 45}
    assert measured.worse_by(high, 2.0, 3.0) == pytest.approx(0.5)
    assert measured.worse_by(high, 2.0, 1.0) == pytest.approx(-0.5)
    assert measured.worse_by(low, 60, 50) == 10
    # a dip where none was predicted is beyond any margin
    assert measured.worse_by(high, 0.0, 0.1) > 1e9


def test_few_boards_say_little():
    # 0 of n: 1 - 0.05 ** (1 / n)
    assert measured.at_most(0, 5) == pytest.approx(0.4507, abs=1e-3)
    assert measured.at_most(0, 29) < 0.1 < measured.at_most(0, 28)
    assert measured.at_most(3, 3) == 1.0


def test_the_page_and_the_code_keep_the_same_margins():
    from eng.sim.blocks import regulator
    page = measured.TABLE.read_text("utf-8")
    shown = page.split(measured.MARK[0])[1].split(measured.MARK[1])[0]
    assert shown.strip() == measured.margins_markdown(GOT).strip(), \
        "run `python -m eng.sim.measured margins --write`"
    rule = {k: d["rule"] for k, d in GOT.items()}
    assert regulator.BOOST_STEP == 1 + rule["boost_step"]["margin"]
    assert regulator.WANT_BUCK_PM == 45 + rule["buck_pm"]["deg"]
    dampers = (measured.HERE.parents[1] / "scripts" / "lib"
               / "dampers.py").read_text("utf-8")
    assert f"\nMARGIN = {1 + rule['plug']['margin']:g}\n" in dampers

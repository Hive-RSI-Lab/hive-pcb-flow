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

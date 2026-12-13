"""D9: a mechanical job's ledger checked through eng/ with no PCB code.

The ledger (data/mech_lite_box.calcs.yaml) records a 3D-printed
enclosure's values: the lid screw's assembly torque backed by a preload
calc with a strip limit, and three values set by rule. The actuals are the
enclosure's own constants (data/mech_lite_box.actuals.json, mm, pinned from
the mech job's source); the adapter here only converts mm to m.
"""
import json
from pathlib import Path

from eng import ledger as L

DATA = Path(__file__).parent / "data"


def actuals() -> dict:
    a = json.loads((DATA / "mech_lite_box.actuals.json").read_text())
    out = {k: v * 1e-3 for k, v in a["mm"].items()}
    out.update(a["si"])
    return out


def kinds(res):
    return sorted({f["kind"] for f in res["findings"]
                   if f["severity"] == "error"})


def check(act):
    led = L.load(DATA / "mech_lite_box.calcs.yaml")
    return L.check(led, act, list(actuals()))


def test_mech_job_ledger_passes():
    res = check(actuals())
    assert kinds(res) == [] and res["summary"]["warnings"] == 0
    s = res["summary"]
    assert s["backed_by_calc"] == 1 and s["fixed_or_exempt"] == 3
    assert s["missing"] == 0 and 0 < s["min_margin"] < 0.5


def test_mech_job_overtorque_strips_the_thread():
    res = check(dict(actuals(), **{"lid_screw.torque": 0.6}))
    assert kinds(res) == ["margin_negative", "value_drift"]


def test_mech_job_drifted_wall_is_caught():
    res = check(dict(actuals(), WALL=1.6e-3))
    assert kinds(res) == ["value_drift"]


def test_mech_job_value_nothing_sets_is_missing():
    act = dict(actuals(), FLOOR=2.0e-3)
    led = L.load(DATA / "mech_lite_box.calcs.yaml")
    res = L.check(led, act, list(act))
    assert kinds(res) == ["value_missing"]


def test_mech_job_fill_round_trip(tmp_path):
    led = L.load(DATA / "mech_lite_box.calcs.yaml")
    filled = L.fill(led, actuals())
    e = filled["entries"][0]
    assert abs(e["result"]["preload_n"] - 0.4 / (0.2 * 3e-3)) < 1e-3
    p = tmp_path / "calcs.yaml"
    L.dump(filled, p)
    assert kinds(L.check(L.load(p), actuals(), list(actuals()))) == []

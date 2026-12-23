"""#1629: a gate driver's lowest supply against its undervoltage lockout."""
import json
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT / "scripts", ROOT / "tests"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import check_ratings as cr  # noqa: E402
import datasheet_extract  # noqa: E402
from test_check_ratings import _run, _ws  # noqa: E402

pytestmark = pytest.mark.smoke

PINS = [{"pin": "1", "name": "VDD", "type": "power_in"},
        {"pin": "2", "name": "GND", "type": "ground"},
        {"pin": "3", "name": "OUT", "type": "output"},
        {"pin": "4", "name": "HB", "type": "power_in"},
        {"pin": "5", "name": "HS", "type": "bidirectional"}]
PADS = {"1": "+5V", "2": "GND", "3": "/GATE"}


def _drv(rising=4.65, **kw):
    ext = {"mpn": "DRV", "description": "dual low-side gate driver",
           "pinout": PINS}
    if rising is not None:
        ext["uvlo"] = [{"pins": ["VDD"], "rising_max_v": rising,
                        "source": "p.7"}]
    return {**ext, **kw}


def _go(tmp_path, ext, voltages=None, pads=PADS, ref="U1", extra=(), bom=None,
        **cons):
    ws = _ws(tmp_path, [(ref, "C1", pads), *extra],
             {"C1": ext} if ext else {}, bom=bom)
    con = tmp_path / "constraints.json"
    con.write_text(json.dumps({"voltages": voltages or [], **cons}))
    p = _run(ws, con)
    hits = [v for v in p["violations"] if v["kind"] == "driver_uvlo_margin"]
    skipped = [s for s in p["not_judged"]
               if "undervoltage lockout" in str(s)]
    return hits, p["driver_uvlo"], skipped


def test_a_nominal_rail_too_near_the_lockout_warns_and_says_it_is_nominal(tmp_path):
    hits, judged, _ = _go(tmp_path, _drv())
    assert [(h["severity"], h["refs"], h["pin"], h["net_v"]) for h in hits] == \
        [("warning", ["U1"], "U1.1", 5.0)]
    assert hits[0]["limit_v"] == pytest.approx(5.115)
    assert "no minimum stated" in hits[0]["msg"]
    assert "can lock it out" in hits[0]["msg"]
    assert judged[0]["ok"] is False and judged[0]["supply_is_minimum"] is False


def test_exactly_ten_percent_passes_and_just_under_does_not(tmp_path):
    for i, (vmin, n) in enumerate([(5.115, 0), (5.11, 1)]):
        hits, judged, _ = _go(tmp_path / str(i), _drv(),
                              [{"net": "+5V", "voltage": 5.5, "min": vmin}])
        assert (len(hits), len(judged)) == (n, 1), vmin


def test_the_stated_minimum_is_judged_not_the_nominal(tmp_path):
    hits, judged, _ = _go(tmp_path, _drv(4.4),
                          [{"net": "+5V", "voltage": 5.0, "min": 4.3}])
    assert judged[0]["supply_v"] == 4.3 and judged[0]["supply_is_minimum"]
    assert "at its lowest" in hits[0]["msg"]
    assert "it may never start" in hits[0]["msg"]


def test_a_rail_budget_source_minimum_is_read(tmp_path):
    reg = {"mpn": "REG", "description": "LDO", "pinout": [
        {"pin": "1", "name": "VOUT", "type": "power_out"},
        {"pin": "2", "name": "GND", "type": "ground"}]}
    ws = _ws(tmp_path, [("U1", "C1", PADS), ("U2", "C2", {"1": "+5V", "2": "GND"})],
             {"C1": _drv(4.4), "C2": reg})
    con = tmp_path / "constraints.json"
    con.write_text(json.dumps({"rail_budget": {"sources": {
        "U2": {"pins": "VOUT", "vout_min_v": 4.75}}}}))
    judged = _run(ws, con)["driver_uvlo"]
    assert [(j["supply_v"], j["supply_from"], j["ok"]) for j in judged] == \
        [(4.75, "rail_budget U2 vout_min_v", False)]


def test_the_supply_is_taken_through_a_bead(tmp_path):
    hits, judged, _ = _go(
        tmp_path, _drv(), [{"net": "+5V", "voltage": 5.0}],
        pads={**PADS, "1": "/VDRV"},
        extra=[("FB1", "C9", {"1": "+5V", "2": "/VDRV"})])
    assert len(hits) == 1 and "through a bead from +5V" in judged[0]["supply_from"]


def test_the_supply_is_measured_from_the_drivers_own_ground(tmp_path):
    # 5 V over a -5 V ground pin is a 10 V supply
    hits, judged, _ = _go(tmp_path, _drv(),
                          [{"net": "+5V", "voltage": 5.0},
                           {"net": "VNEG", "voltage": -5.0}],
                          pads={**PADS, "2": "VNEG"})
    assert not hits and judged[0]["supply_v"] == 10.0


@pytest.mark.parametrize("param,value,v", [
    ("VDD UVLO rising threshold (min/typ/max)", "3.8/4.2/4.65", 4.65),
    ("VDD undervoltage lockout, rising, max", 4.65, 4.65),
    ("VDD UVLO turn-on threshold", "3.9 to 4.65", 4.65),
    ("VDD UVLO rising threshold (typ)", 4.2, None),
    ("VDD UVLO rising threshold", 4.2, None),
    ("VDD UVLO falling threshold max", 4.4, None),
    ("VDD UVLO rising hysteresis max", 0.4, None)])
def test_a_lockout_row_counts_only_when_it_states_a_rising_maximum(param, value, v):
    rows, why = cr.uvlo_lockouts(_drv(None, abs_max=[
        {"param": param, "value": value, "unit": "V"}]))
    if v is None:
        assert not rows and why
    else:
        assert [r["v"] for r in rows] == [v]


def test_what_cannot_be_judged_is_named_not_passed(tmp_path):
    cases = {
        "no lockout threshold": dict(ext=_drv(None)),
        "no datasheet extraction": dict(ext=None, bom=[
            {"lcsc": "C1", "category": "Gate Driver ICs"}]),
        "no known voltage": dict(ext=_drv(), pads={**PADS, "1": "/VDRV"}),
        "ground pin is not known": dict(ext=_drv(), pads={**PADS, "2": "/ISO"}),
        "no pad on the board": dict(ext=_drv(), pads={"2": "GND", "3": "/GATE"}),
    }
    for i, (says, kw) in enumerate(cases.items()):
        hits, judged, skipped = _go(tmp_path / str(i), **kw)
        assert not hits and not judged, says
        assert len(skipped) == 1 and says in skipped[0], (says, skipped)


def test_a_bootstrap_lockout_is_named_when_its_supply_floats(tmp_path):
    ext = _drv(uvlo=[{"pins": ["HB"], "rising_max_v": 4.5, "ref": "HS"}])
    hits, judged, skipped = _go(tmp_path, ext,
                                pads={**PADS, "4": "/BST", "5": "/SW"})
    assert not hits and not judged
    assert "HS pin is not known" in skipped[0]


@pytest.mark.parametrize("ref,text", [
    ("U1", "synchronous buck converter with integrated gate driver"),
    ("U1", "LED driver"),
    ("U1", "Op amp. Can drive a MOSFET driver"),
    ("Q1", "N-channel FET for gate driver use")])
def test_only_gate_drivers_are_judged(tmp_path, ref, text):
    hits, judged, skipped = _go(tmp_path, _drv(description=text), ref=ref)
    assert not hits and not judged and not skipped


def test_the_extraction_schema_takes_the_field_and_no_strays():
    schema = datasheet_extract.DATASHEET_SCHEMA["properties"]["uvlo"]
    ok = {"pins": ["VDD"], "rising_max_v": 4.65, "source": "p.7"}
    jsonschema.validate([ok], schema)
    for bad in ({**ok, "falling_v": 4}, {"pins": ["VDD"]},
                {**ok, "rising_max_v": 0}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate([bad], schema)

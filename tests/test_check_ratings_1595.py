"""#1595: gate resistors in parallel against the driver's floor (item 4), and
a part's value less its tolerance against the least it may be (item 8), a
short in the cable against a chip input's absolute maximum (item 2), and an
off-time pin that can't reach its trip voltage (item 1), and a capacitor whose
words claim an ESR or a ripple current its data doesn't carry (item 9)."""
import json
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT / "scripts", ROOT / "scripts" / "lib", ROOT / "tests"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import cap_claims  # noqa: E402
import check_ratings as cr  # noqa: E402
import datasheet_extract  # noqa: E402
from test_check_ratings import _run, _ws  # noqa: E402

pytestmark = pytest.mark.smoke

DRV = {"mpn": "DRV", "description": "low-side gate driver", "pinout": [
    {"pin": "1", "name": "VDD", "type": "power_in"},
    {"pin": "2", "name": "GND", "type": "ground"},
    {"pin": "3", "name": "OUTH", "type": "output"},
    {"pin": "4", "name": "OUTL", "type": "output"}]}
FLOOR = [{"pins": ["OUTH", "OUTL"], "min_ohm": 2, "source": "p.10"}]
FET = {"mpn": "FET", "pinout": [
    {"pin": "1", "name": "G", "type": "input"},
    {"pin": "2", "name": "D", "type": "passive"},
    {"pin": "3", "name": "S", "type": "passive"}]}


def _r(ref, a, b, value="3.3"):
    return (ref, "", {"1": a, "2": b}, "R_0402", value)


def _q(ref, gate, lcsc="C2"):
    return (ref, lcsc, {"1": gate, "2": "/SW", "3": "GND"})


def _gate(tmp_path, *parts, floor=FLOOR, fet=FET):
    ext = dict(DRV) if floor is None else {**DRV, "gate_r_min": floor}
    ws = _ws(tmp_path, [
        ("U1", "C1", {"1": "+5V", "2": "GND", "3": "/OH", "4": "/OL"}),
        *parts], {"C1": ext, **({"C2": fet} if fet else {})})
    con = tmp_path / "constraints.json"
    con.write_text(json.dumps({"voltages": [{"net": "+5V", "voltage": 5}]}))
    p = _run(ws, con)
    return ([v for v in p["violations"] if v["kind"] == "gate_r_below_floor"],
            {j["net"]: j for j in p["gate_resistance"]},
            [s for s in p.get("not_judged", []) if "gate resistance" in str(s)])


def test_two_resistors_that_each_pass_fail_together(tmp_path):
    hits, judged, _ = _gate(tmp_path, _r("R1", "/OH", "/G1"), _q("Q1", "/G1"),
                            _r("R2", "/OH", "/G2"), _q("Q2", "/G2"))
    assert [(h["severity"], h["refs"], h["pin"], h["net"]) for h in hits] == \
        [("error", ["U1"], "U1.3", "/OH")]
    assert hits[0]["ohms"] == pytest.approx(1.65)
    assert "R1, R2" in hits[0]["msg"] and "at least 2 ohm" in hits[0]["msg"]
    assert judged["/OH"]["gates"] == ["Q1.1", "Q2.1"]


def test_one_of_them_alone_passes(tmp_path):
    hits, judged, _ = _gate(tmp_path, _r("R1", "/OH", "/G1"), _q("Q1", "/G1"))
    assert not hits and judged["/OH"]["ok"] and judged["/OH"]["ohms"] == 3.3


def test_exactly_the_floor_passes(tmp_path):
    hits, judged, _ = _gate(tmp_path, _r("R1", "/OH", "/G1", "4"),
                            _r("R2", "/OH", "/G1", "4"), _q("Q1", "/G1"))
    assert not hits and judged["/OH"]["ohms"] == 2


def test_resistors_in_a_row_add_and_a_shared_one_counts_once(tmp_path):
    hits, judged, _ = _gate(
        tmp_path, _r("R0", "/OH", "/M", "1"), _r("R1", "/M", "/G1", "3"),
        _r("R2", "/M", "/G2", "3"), _q("Q1", "/G1"), _q("Q2", "/G2"))
    assert not hits and judged["/OH"]["ohms"] == 2.5


def test_a_pull_down_and_an_unfitted_resistor_are_not_paths(tmp_path):
    hits, judged, _ = _gate(
        tmp_path, _r("R1", "/OH", "/G1"), _r("R3", "/OH", "GND", "1"),
        _r("R4", "/OH", "/G1", "DNP"), _q("Q1", "/G1"))
    assert not hits and judged["/OH"]["parts"] == ["R1"]


@pytest.mark.parametrize("optional", [False, True])
def test_a_gate_straight_on_the_output(tmp_path, optional):
    floor = [{**FLOOR[0], "optional": optional}]
    hits, judged, _ = _gate(tmp_path, _q("Q1", "/OH"), floor=floor)
    assert len(hits) == (0 if optional else 1)
    assert judged["/OH"]["ohms"] == 0
    if hits:
        assert "no resistor between" in hits[0]["msg"]


def test_optional_still_holds_a_resistor_that_is_fitted(tmp_path):
    hits, _, _ = _gate(tmp_path, _r("R1", "/OH", "/G1", "1"), _q("Q1", "/G1"),
                       floor=[{**FLOOR[0], "optional": True}])
    assert [h["ohms"] for h in hits] == [1]


@pytest.mark.parametrize("why, parts, kw", [
    ("add `gate_r_min`", [_r("R1", "/OH", "/G1"), _q("Q1", "/G1")],
     {"floor": None}),
    ("no value to read", [_r("R1", "/OH", "/G1", "x"), _q("Q1", "/G1")], {}),
    ("no FET gate found", [_r("R1", "/OH", "/G1")], {}),
    ("Q1 is the gate is not known", [_r("R1", "/OH", "/G1"), _q("Q1", "/G1")],
     {"fet": None}),
    ("the path through D1", [_r("R1", "/OH", "/G1"), _q("Q1", "/G1"),
                             ("D1", "", {"1": "/OH", "2": "/G1"})], {}),
])
def test_what_cannot_be_judged_is_named(tmp_path, why, parts, kw):
    hits, _, skipped = _gate(tmp_path, *parts, **kw)
    assert not hits and any(why in s for s in skipped), skipped


def test_an_empty_list_is_read_as_no_minimum_stated(tmp_path):
    hits, judged, skipped = _gate(tmp_path, _q("Q1", "/OH"), floor=[])
    assert (hits, judged, skipped) == ([], {}, [])


def test_the_schema_takes_the_floor_and_its_number_must_be_quoted():
    row = {"pins": ["OUTH"], "min_ohm": 2}
    jsonschema.validate([row], datasheet_extract.DATASHEET_SCHEMA["properties"]["gate_r_min"])
    good = {**row, "source": 'p.10 "at least a 2-\u03a9 resistor at each OUTH"'}
    bad = {**good, "min_ohm": 3}
    assert datasheet_extract.unquoted_limits({"gate_r_min": [good]}) == ([], [])
    assert len(datasheet_extract.unquoted_limits({"gate_r_min": [bad]})[0]) == 1


# --- item 8 ---------------------------------------------------------------

def _vmin(tmp_path, value, ref="C1", **row):
    ws = _ws(tmp_path, [(ref, "C9", {"1": "+3V3", "2": "GND"}, "C_0603", value)],
             {}, bom=[{"lcsc": "C9", "refdes": [ref], "value": value, **row}])
    p = _run(ws)
    return ([v for v in p["violations"] if v["kind"] == "value_below_minimum"],
            p["value_minimums"],
            [s for s in p.get("not_judged", []) if "value_min" in str(s)])


def test_a_1u_ten_percent_part_is_under_a_1u_minimum(tmp_path):
    hits, judged, _ = _vmin(tmp_path, "1uF", value_min="1uF",
                            attributes=[{"name": "Tolerance",
                                             "value": "±10%"}])
    assert [(h["severity"], h["refs"]) for h in hits] == [("error", ["C1"])]
    assert "900 nF" in hits[0]["msg"] and "1 uF" in hits[0]["msg"]
    assert judged[0]["ok"] is False


def test_a_part_that_clears_it_passes_with_number_or_text(tmp_path):
    for i, need in enumerate(["1uF", 1e-6]):
        hits, judged, _ = _vmin(tmp_path / str(i), "2.2uF", value_min=need,
                                attributes=[{"name": "Tolerance",
                                             "value": "±20%"}])
        assert not hits and judged[0]["ok"]


def test_the_part_number_gives_the_tolerance_only_beside_its_own_value(tmp_path):
    k, _, _ = _vmin(tmp_path / "k", "1uF", value_min=0.85e-6,
                    mpn="CL10B105MO8NNNC")
    assert "part number CL10B105MO8NNNC" in k[0]["msg"]
    assert k[0]["low"] == pytest.approx(0.8e-6)
    other, judged, _ = _vmin(tmp_path / "o", "1uF", value_min=0.85e-6,
                             mpn="CL10B104MO8NNNC")
    assert not other and "assumed" in judged[0]["tolerance_from"]


def test_a_resistor_part_number(tmp_path):
    _, judged, _ = _vmin(tmp_path, "10k", ref="R1", value_min=9000,
                         mpn="RC0603JR-0710KL")
    assert judged[0]["low"] == pytest.approx(9500)


@pytest.mark.parametrize("ref, value, need", [
    ("C1", "seen on site", "1uF"), ("U1", "1uF", "1uF"), ("C1", "1uF", "lots")])
def test_a_minimum_it_cannot_judge_is_named(tmp_path, ref, value, need):
    hits, judged, skipped = _vmin(tmp_path, value, ref=ref, value_min=need)
    assert not hits and not judged and len(skipped) == 1


def test_a_row_without_a_minimum_says_nothing(tmp_path):
    assert _vmin(tmp_path, "1uF") == ([], [], [])


def test_the_kinds_have_a_page_and_a_cluster():
    import cluster_violations as cv
    for kind in ("gate_r_below_floor", "value_below_minimum",
                 "harness_short_unprotected", "coff_never_trips",
                 "cap_claim_unbacked"):
        assert (ROOT / "reference" / "remediations" / f"{kind}.md").is_file()
        assert kind in Path(cv.__file__).read_text()
    assert cr.gate_r_findings and cr.value_min_findings


CC = {"mpn": "PDC", "pinout": [
    {"pin": "1", "name": "VDD", "type": "power_in"},
    {"pin": "2", "name": "GND", "type": "ground"},
    {"pin": "3", "name": "CC1", "type": "bidirectional"},
    {"pin": "4", "name": "EN", "type": "input"}],
    "abs_max": [{"param": "Voltage on CC1", "value": "-0.3 to 8", "unit": "V"},
                {"param": "Voltage on EN", "value": "-0.3 to VDD+0.3",
                 "unit": "V"}]}


def _short(tmp_path, *parts, pin="/CC1", ext=CC, vbus=20, conn="USB_C",
           en="/EN", **con):
    """J1: 1 VBUS, 2 /CC1, 3 GND; U1's CC1 on `pin`."""
    ws = _ws(tmp_path, [
        ("J1", "", {"1": "VBUS", "2": "/CC1", "3": "GND"}, conn),
        ("U1", "C1", {"1": "+3V3", "2": "GND", "3": pin, "4": en}),
        *parts], {"C1": ext} if ext else {})
    c = tmp_path / "constraints.json"
    c.write_text(json.dumps({"voltages": [
        {"net": "VBUS", "voltage": vbus}, {"net": "+3V3", "voltage": 3.3}],
        **con}))
    p = _run(ws, c)
    return ([v for v in p["violations"]
             if v["kind"] == "harness_short_unprotected"],
            {j["pin"]: j for j in p["harness_shorts"]},
            [s for s in p.get("not_judged", [])
             if "short in the cable" in str(s)])


def test_an_input_beside_a_higher_voltage_is_an_error(tmp_path):
    hits, judged, _ = _short(tmp_path)
    assert [(h["severity"], h["refs"], h["pin"], h["connector_pin"],
             h["short_to"], h["short_v"], h["limit_v"]) for h in hits] == \
        [("error", ["U1"], "U1.3", "J1.2", "J1.1", 20, 8)]
    assert judged["U1.3"]["ok"] is False


def test_a_neighbour_within_the_rating_passes(tmp_path):
    hits, judged, _ = _short(tmp_path, vbus=5)
    assert not hits and judged["U1.3"]["ok"] is True


@pytest.mark.parametrize("part, hit", [
    (("R1", "", {"1": "/CC1", "2": "/A"}, "R_0402", "1k"), False),
    (("R1", "", {"1": "/CC1", "2": "/A"}, "R_0402", "0"), True),
    (("FB1", "", {"1": "/CC1", "2": "/A"}, "L_0402", "600R"), True),
    (("F1", "", {"1": "/CC1", "2": "/A"}, "Fuse_0603", "100mA"), True)])
def test_only_a_resistor_in_series_protects(tmp_path, part, hit):
    hits, _, _ = _short(tmp_path, part, pin="/A")
    assert bool(hits) is hit


@pytest.mark.parametrize("part, hit", [
    (("D1", "", {"1": "/CC1", "2": "GND"}, "D_SOD-323", "PESD5V0S1BA"), False),
    (("D1", "", {"1": "+3V3", "2": "/CC1"}, "D_SOD-323", "BAT54"), False),
    (("D1", "", {"1": "/CC1", "2": "GND"}, "LED_0603", "LED_red"), True),
    (("C1", "", {"1": "/CC1", "2": "GND"}, "C_0402", "330pF"), True)])
def test_a_clamp_protects_and_a_led_or_a_capacitor_does_not(
        tmp_path, part, hit):
    hits, _, _ = _short(tmp_path, part)
    assert bool(hits) is hit


def test_a_connector_inside_the_product_is_left_out(tmp_path):
    assert _short(tmp_path / "a", esd={"internal": ["J1"]})[:2] == ([], {})
    ffc = "Connector_FFC-FPC:FFC_1x03"
    assert not _short(tmp_path / "b", conn=ffc)[0]
    assert _short(tmp_path / "c", conn=ffc, esd={"external": ["J1"]})[0]


def test_an_input_on_a_supply_rail_is_listed_and_not_raised(tmp_path):
    hits, judged, _ = _short(
        tmp_path, ("J2", "", {"1": "VBUS", "2": "+3V3"}, "JST"), en="+3V3")
    assert [h["pin"] for h in hits] == ["U1.3"]
    assert judged["U1.4"]["ok"] is None and judged["U1.4"]["rail"]


def test_a_limit_that_follows_a_supply(tmp_path):
    _, judged, _ = _short(tmp_path / "a", pin="/X", en="/CC1")
    assert judged["U1.4"]["limit_v"] == pytest.approx(3.6)
    assert judged["U1.4"]["ok"] is False


def test_an_input_with_no_rating_is_named(tmp_path):
    hits, judged, skipped = _short(tmp_path, ext={**CC, "abs_max": []})
    assert not hits and not judged
    assert len(skipped) == 1 and "J1.2" in skipped[0]
    assert "no absolute maximum" in skipped[0]


BUCK = {"mpn": "BUCK", "description": "constant off-time LED driver",
        "pinout": [{"pin": "1", "name": "COFF", "type": "input"},
                   {"pin": "2", "name": "VCC", "type": "power_out"},
                   {"pin": "3", "name": "GND", "type": "ground"},
                   {"pin": "4", "name": "SW", "type": "output"}]}
TRIP = [{"pins": ["COFF"], "trip_max_v": 1.05, "supply_pins": ["VCC"],
         "supply_min_v": 4.8, "source": "p.6"}]
SHUNT = ("Q1", "C2", {"1": "/PWM", "2": "/LEDA", "3": "GND"})
CAP = ("C1", "", {"1": "/COFF", "2": "GND"}, "C_0402", "470p")
ROFF1 = _r("R1", "/COFF", "/LEDA", "10k")


def _coff(tmp_path, *parts, trip=TRIP, fet=FET, min5=None):
    ext = dict(BUCK) if trip is None else {**BUCK, "off_timer": trip}
    ws = _ws(tmp_path, [
        ("U1", "C1", {"1": "/COFF", "2": "/VCC", "3": "GND", "4": "/SW"}),
        ("L1", "", {"1": "/SW", "2": "/LEDA"}, "L_1210", "22u"), CAP,
        *parts], {"C1": ext, **({"C2": fet} if fet else {})})
    con = tmp_path / "constraints.json"
    con.write_text(json.dumps({"voltages": [
        {"net": "+5V", "voltage": 5, **({"min": min5} if min5 else {})}]}))
    p = _run(ws, con)
    return ([v for v in p["violations"] if v["kind"] == "coff_never_trips"],
            {j["ref"]: j for j in p["off_timers"]},
            [s for s in p.get("not_judged", []) if "off-time pin" in str(s)])


def test_a_shorted_output_with_no_second_resistor_never_trips(tmp_path):
    hits, judged, skipped = _coff(tmp_path, ROFF1, SHUNT)
    assert [(h["severity"], h["refs"], h["pin"], h["net"], h["settles_v"],
             h["limit_v"]) for h in hits] == \
        [("error", ["U1"], "U1.1", "/COFF", 0, 1.05)]
    assert "nothing else charges the pin" in hits[0]["msg"]
    assert judged["U1"]["ok"] is False and not skipped


@pytest.mark.parametrize("ohm, hit", [("30k", False), ("33k", False),
                                      ("36k", True), ("47k", True)])
def test_the_divider_is_taken_at_its_worst_corner(tmp_path, ohm, hit):
    """33k: 1.099 V from 4.8 V at 1 %. 36k: 1.03 V there, though 5 V and
    nominal resistors give 1.09 V. 47k: what the first PAR light had."""
    hits, judged, _ = _coff(tmp_path, ROFF1, SHUNT,
                            _r("R2", "/COFF", "/VCC", ohm))
    assert bool(hits) is hit
    r1, r2 = 9900, float(ohm[:-1]) * 1010
    assert judged["U1"]["settles_v"] == \
        pytest.approx(4.8 * r1 / (r1 + r2), abs=1e-3)


def _d(ref, k, a):
    return (ref, "", {"1": k, "2": a}, "D_SOD-323", "1N4148")


def test_a_diode_keeps_the_shorted_output_off_the_pin(tmp_path):
    feed = _r("R2", "/COFF", "/VCC", "750k")
    held = _r("R1", "/M", "/LEDA", "56k")
    assert not _coff(tmp_path / "a", held, _d("D1", "/COFF", "/M"), SHUNT,
                     feed)[0]
    assert _coff(tmp_path / "b", held, _d("D1", "/M", "/COFF"), SHUNT,
                 feed)[0]
    hits, _, _ = _coff(tmp_path / "c", held, _d("D1", "/COFF", "/M"), SHUNT)
    assert hits and hits[0]["settles_v"] == 0


def test_a_feed_through_a_diode_loses_its_drop(tmp_path):
    parts = (_r("R1", "/M", "/LEDA", "56k"), _d("D1", "/COFF", "/M"), SHUNT,
             _r("R2", "/N", "+5V", "750k"), _d("D2", "/COFF", "/N"))
    hits, judged, _ = _coff(tmp_path / "a", *parts, min5=4.5)
    assert not hits
    assert judged["U1"]["settles_v"] == pytest.approx(3.8, abs=1e-3)
    assert _coff(tmp_path / "b", *parts, min5=1.7)[0]


def test_an_unfitted_second_resistor_does_not_count(tmp_path):
    assert _coff(tmp_path, ROFF1, SHUNT, _r("R2", "/COFF", "/VCC", "DNP"))[0]


def test_a_short_carries_through_a_bead(tmp_path):
    assert _coff(tmp_path, ROFF1,
                 ("FB1", "", {"1": "/LEDA", "2": "/OUT"}, "L_0603", "600R"),
                 ("Q1", "C2", {"1": "/PWM", "2": "/OUT", "3": "GND"}))[0]


def test_a_driver_with_no_shunt_fet_is_listed_and_not_raised(tmp_path):
    hits, judged, skipped = _coff(tmp_path, ROFF1)
    assert not hits and not skipped and judged["U1"]["ok"] is None


@pytest.mark.parametrize("why, parts, kw", [
    ("add `off_timer`", (ROFF1, SHUNT), {"trip": None}),
    ("no value to read on R2",
     (ROFF1, SHUNT, _r("R2", "/COFF", "/VCC", "TBD")), {}),
    ("what D1 does on /COFF", (ROFF1, SHUNT, (
        "D1", "", {"1": "/COFF", "2": "/VCC", "3": "GND"}, "SOT-23",
        "BAT54S")), {}),
    ("what /N sits at", (ROFF1, SHUNT, _r("R2", "/COFF", "/N", "10k"),
                         _r("R3", "/N", "/VCC", "10k"),
                         _r("R4", "/N", "GND", "10k")), {}),
    ("which pin of Q1", (ROFF1, SHUNT), {"fet": None})])
def test_an_off_timer_it_cannot_judge_is_named(tmp_path, why, parts, kw):
    hits, judged, skipped = _coff(tmp_path, *parts, **kw)
    assert not hits and not judged
    assert len(skipped) == 1 and why in skipped[0]


def test_an_empty_off_timer_list_says_nothing(tmp_path):
    assert _coff(tmp_path, ROFF1, SHUNT, trip=[]) == ([], {}, [])


def test_the_schema_takes_the_off_timer_and_wants_its_numbers_quoted():
    row = {**TRIP[0], "source": "p.6: 'VOFT 0.95 1.00 1.05 V; VCC 4.8 5.2 V'"}
    prop = datasheet_extract.DATASHEET_SCHEMA["properties"]["off_timer"]
    jsonschema.validate([row], prop)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate([{k: v for k, v in row.items()
                              if k != "supply_min_v"}], prop)
    assert datasheet_extract.unquoted_limits({"off_timer": [row]}) == ([], [])
    errors, _ = datasheet_extract.unquoted_limits(
        {"off_timer": [{**row, "trip_max_v": 1.5}]})
    assert [e["path"] for e in errors] == ["off_timer/0/trip_max_v"]


# --- item 9 ---------------------------------------------------------------

ESR, RIPPLE = "Equivalent Series Resistance(ESR)", "Ripple Current"


def _claim(tmp_path, role, attrs=None, value="100uF", ext=None, fp="CP_Elec_8x10",
           ref="C1", **row):
    ws = _ws(tmp_path, [(ref, "C9", {"1": "+5V", "2": "GND"}, fp, value)],
             {"C9": ext} if ext else {},
             bom=[{"lcsc": "C9", "refdes": [ref], "value": value, "role": role,
                   "attributes": [{"name": k, "value": v}
                                  for k, v in (attrs or {}).items()], **row}])
    p = _run(ws)
    return ([v for v in p["violations"] if v["kind"] == "cap_claim_unbacked"],
            p["cap_claims"],
            [s for s in p.get("not_judged", []) if "text says" in str(s)])


@pytest.mark.parametrize("role, quantity, claimed", [
    ("tantalum, 3 ohm@100kHz ESR", "esr", 3.0),
    ("bulk, ESR max 30 m\u03a9", "esr", 0.03),
    ("bulk, 200mA@120Hz ripple rating", "ripple", 0.2),
    ("output, 1.51A RMS ripple", "ripple", 1.51),
    ("low-ESR bulk", "esr", None)])
def test_a_claim_with_no_attribute_is_a_warning(tmp_path, role, quantity, claimed):
    [h], [j], _ = _claim(tmp_path, role, {"Voltage Rated": "25V"})
    assert (h["severity"], h["refs"], h["quantity"], h["claimed"]) == \
        ("warning", ["C1"], quantity, pytest.approx(claimed) if claimed else None)
    assert cap_claims.ADD[quantity] in h["msg"] and j["ok"] is False


@pytest.mark.parametrize("role, attrs, ok", [
    ("ESR 30mOhm@100kHz", {ESR: "30m\u03a9@100kHz"}, True),
    ("ESR 30mOhm@100kHz", {ESR: "28m\u03a9@100kHz"}, True),
    ("ESR 30mOhm@100kHz", {ESR: "80m\u03a9@100kHz"}, False),
    ("ripple 2.9A@100kHz", {RIPPLE: "2.9A@100kHz"}, True),
    ("ripple 2.9A@100kHz", {RIPPLE: "1.2A@100kHz"}, False),
    ("low ESR", {ESR: "360m\u03a9@100kHz"}, True),
    # each quantity needs its own
    ("ESR 30mOhm", {RIPPLE: "2.9A"}, False),
    ("ESR 30mOhm", {ESR: "-"}, False)])
def test_the_attribute_must_say_as_much(tmp_path, role, attrs, ok):
    hits, [j], _ = _claim(tmp_path, role, attrs)
    assert bool(hits) is not ok and j["ok"] is ok


@pytest.mark.parametrize("claim, attrs, ok", [
    # ESR falls and the ripple rating rises with frequency
    ("ESR 100mOhm@100kHz", {ESR: "90m\u03a9@120Hz"}, True),
    ("ESR 100mOhm@120Hz", {ESR: "200m\u03a9@100kHz"}, False),
    ("ESR 100mOhm@100kHz", {ESR: "200m\u03a9@120Hz"}, None),
    ("ripple 1A@100kHz", {RIPPLE: "1.2A@120Hz"}, True),
    ("ripple 1A@120Hz", {RIPPLE: "0.8A@100kHz"}, False),
    ("ripple 1A@120Hz", {RIPPLE: "1.4A@100kHz"}, None)])
def test_two_frequencies(tmp_path, claim, attrs, ok):
    hits, judged, skipped = _claim(tmp_path, claim, attrs)
    assert bool(hits) is (ok is False)
    assert [j["ok"] for j in judged] == ([] if ok is None else [ok])
    assert len(skipped) == (ok is None)


def test_an_extraction_row_is_data_too(tmp_path):
    ext = {"mpn": "CAP", "abs_max": [
        {"param": "Ripple current (100 kHz)", "value": 2.9, "unit": "A"}]}
    assert not _claim(tmp_path / "a", "ripple 2.9 A", ext=ext)[0]
    assert _claim(tmp_path / "b", "ripple 3.5 A", ext=ext)[0]


def test_a_ceramic_called_low_esr_passes_but_not_with_a_figure(tmp_path):
    for i, kw in enumerate([{"value": "10uF X7R"}, {"fp": "C_0805_2012Metric"}]):
        hits, [j], _ = _claim(tmp_path / str(i), "low-ESR bypass", **kw)
        assert not hits and j["why"] == "a ceramic"
    assert _claim(tmp_path / "f", "ESR 5mOhm", value="10uF X7R")[0]


@pytest.mark.parametrize("role", [
    "output cap, ESR window 0.3-22 ohm", "regulator wants ESR at least 0.3 ohm",
    "do not swap for a lower-ESR part", "not a low-ESR type",
    "in parallel with low-ESR ceramics", "takes the 447mA-class ripple",
    "smooths a 12 A channel ripple", "ripple-current/ESR/ESL per datasheet",
    "no stated ESR", "50mV ripple target", "5 V output bulk"])
def test_words_that_are_no_claim(tmp_path, role):
    assert _claim(tmp_path, role) == ([], [], [])


def test_only_a_fitted_capacitor_is_read(tmp_path):
    assert _claim(tmp_path, "ripple 2A, 30 mohm ESR", ref="L1") == ([], [], [])


def test_one_finding_for_each_quantity(tmp_path):
    hits, judged, _ = _claim(tmp_path, "low-ESR, ESR 30mOhm, ripple 2.9A",
                             value="100uF ESR 30mOhm")
    assert sorted(h["quantity"] for h in hits) == ["esr", "ripple"]
    assert len(judged) == 4


def test_the_boards_own_value_field_is_read(tmp_path):
    ws = _ws(tmp_path, [("C1", "C9", {"1": "+5V", "2": "GND"}, "CP_Elec_8x10",
                         "100uF low-ESR")], {},
             bom=[{"lcsc": "C9", "value": "100uF", "attributes": []}])
    [h] = [v for v in _run(ws)["violations"] if v["kind"] == "cap_claim_unbacked"]
    assert "board value" in h["msg"]

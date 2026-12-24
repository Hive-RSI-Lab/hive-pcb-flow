"""#2153: a connector's rated data rate against the lane it carries."""
import json
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT / "scripts", ROOT / "scripts" / "lib", ROOT / "tests"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import datasheet_extract  # noqa: E402
import lanerate  # noqa: E402
import layoutimpl  # noqa: E402
from test_check_ratings import _run, _ws  # noqa: E402

pytestmark = pytest.mark.smoke

KINDS = ("connector_rate_low", "connector_rate_unread")
PADS = {"1": "/TX_P", "2": "/TX_N", "3": "GND"}


def _conn(**rating):
    ext = {"mpn": "CONN", "description": "connector"}
    return {**ext, "lane_rating": {"source": "p.3", **rating}} if rating else ext


def _pair(mbps, **kw):
    return {"p": "/TX_P", "n": "/TX_N", "data_rate_mbps": mbps, **kw}


def _go(tmp_path, ext, pairs, fps=(("J1", "C1", PADS),), **cons):
    ws = _ws(tmp_path, list(fps), {"C1": ext} if ext else {})
    con = tmp_path / "constraints.json"
    con.write_text(json.dumps({"diff_pairs": pairs, **cons}))
    p = _run(ws, con)
    return [v for v in p["violations"] if v["kind"] in KINDS], p


def test_the_issues_case_a_56g_part_on_a_106g_lane_is_an_error(tmp_path):
    hits, p = _go(tmp_path, _conn(rated_gbps_per_lane=56), [_pair(106250)])
    assert [(h["kind"], h["severity"], h["refs"], h["net"]) for h in hits] == \
        [("connector_rate_low", "error", ["J1"], "/TX_P")]
    msg = hits[0]["msg"]
    assert "56 Gb/s" in msg and "106.25" in msg and "p.3" in msg
    assert "different host pads" in msg
    assert p["connector_lanes"][0]["verdict"] == "low"


def test_no_rating_warns_on_a_fast_lane_and_is_quiet_on_a_slow_one(tmp_path):
    for i, (mbps, n) in enumerate([(8000, 1), (5001, 1), (5000, 0), (480, 0)]):
        hits, _ = _go(tmp_path / str(i), _conn(), [_pair(mbps)])
        assert len(hits) == n, mbps
        for h in hits:
            assert h["kind"] == "connector_rate_unread"
            assert h["severity"] == "warning" and "rate not read" in h["msg"]


def test_a_part_with_no_extraction_at_all_warns_too(tmp_path):
    hits, _ = _go(tmp_path, None, [_pair(25781)])
    assert [h["kind"] for h in hits] == ["connector_rate_unread"]


@pytest.mark.parametrize("rated,mbps,low", [
    (25, 25781, 0), (10, 10312.5, 0), (100, 106250, 0), (50, 53125, 0),
    (25, 28050, 1), (56, 64000, 1)])
def test_a_class_name_covers_its_own_line_rate_and_no_more(
        tmp_path, rated, mbps, low):
    hits, _ = _go(tmp_path, _conn(rated_gbps_per_lane=rated), [_pair(mbps)])
    assert len(hits) == low


@pytest.mark.parametrize("rating,mbps,mod,verdict", [
    # "56G" that means PAM4 is 28 GBd: a 56 Gb/s NRZ lane is twice that
    ({"rated_gbps_per_lane": 56, "modulation": "pam4"}, 56000, "nrz", "low"),
    ({"rated_gbps_per_lane": 56, "modulation": "pam4"}, 56000, "pam4", "ok"),
    ({"rated_gbps_per_lane": 56, "modulation": "pam4"}, 56000, None, "unclear"),
    ({"rated_gbps_per_lane": 56, "modulation": "pam4"}, 25781, None, "ok"),
    ({"rated_gbd": 28}, 56000, "pam4", "ok"),
    ({"rated_gbd": 28}, 56000, "nrz", "low"),
    # past any NRZ standard the lane is PAM4 without saying so
    ({"rated_gbps_per_lane": 112, "modulation": "pam4"}, 106250, None, "ok"),
    ({"rated_gbd": 28}, 106250, None, "low"),
    ({"rated_gbps_per_lane": 56}, 56000, "nrz", "ok")])
def test_the_symbol_rate_is_compared_when_the_record_states_it(
        rating, mbps, mod, verdict):
    [lane] = lanerate.lanes({"diff_pairs": [_pair(mbps, modulation=mod)]})
    assert lanerate.compare(lane, _conn(**rating))["verdict"] == verdict


def test_an_unstated_modulation_that_matters_is_a_warning(tmp_path):
    hits, _ = _go(tmp_path, _conn(rated_gbd=28), [_pair(56000)])
    assert [h["kind"] for h in hits] == ["connector_rate_unread"]
    assert "modulation" in hits[0]["msg"]


FAR = {"1": "/C_P", "2": "/C_N", "3": "GND"}


def test_the_lane_is_followed_through_its_series_parts(tmp_path):
    caps = [("C1", "C9", {"1": "/TX_P", "2": "/M_P"}),
            ("C2", "C9", {"1": "/TX_N", "2": "/M_N"}),
            ("L1", "C8", {"1": "/M_P", "2": "/M_N", "3": "/C_N", "4": "/C_P"})]
    hits, _ = _go(tmp_path, _conn(rated_gbps_per_lane=10), [_pair(25781)],
                  [("J1", "C1", FAR), *caps])
    assert [h["refs"] for h in hits] == [["J1"]]


def test_ground_a_rail_and_a_shared_node_end_the_lane(tmp_path):
    others = {"1": "GND", "2": "+3V3", "3": "/BIAS"}
    fps = [("J2", "C1", others),
           ("R1", "C9", {"1": "/TX_P", "2": "GND"}),
           ("R2", "C9", {"1": "/TX_P", "2": "+3V3"}),
           *((f"R{i}", "C9", {"1": "/TX_P" if i == 3 else f"/N{i}",
                              "2": "/BIAS"}) for i in range(3, 8))]
    hits, p = _go(tmp_path, _conn(rated_gbps_per_lane=1), [_pair(25781)], fps)
    assert hits == [] and p["connector_lanes"] == []


def test_one_finding_per_connector_on_its_fastest_lane(tmp_path):
    pads = {**PADS, "4": "/RX_P", "5": "/RX_N"}
    hits, _ = _go(tmp_path, _conn(rated_gbps_per_lane=5),
                  [_pair(8000), {"p": "/RX_P", "n": "/RX_N",
                                 "data_rate_mbps": 16000}],
                  [("J1", "C1", pads)])
    assert [(h["net"], h["lane_gbps"], h["lanes"]) for h in hits] == \
        [("/RX_P", 16.0, ["/RX_P", "/TX_P"])]


def test_a_card_edge_is_named_not_judged(tmp_path):
    hits, p = _go(tmp_path, None, [_pair(8000)],
                  [("J1", "", PADS, "Connector_PCBEdge:BUS_PCIexpress_x8")])
    assert hits == []
    assert any("card edge" in str(s) for s in p["not_judged"])


def test_a_connector_left_out_of_the_bom_is_named_not_judged(tmp_path):
    ws = _ws(tmp_path, [("J1", "C1", PADS)], {})
    pcb = ws / "kicad" / "board.kicad_pcb"
    pcb.write_text(pcb.read_text().replace(
        '(property "Reference"', '(attr smd exclude_from_bom) '
        '(property "Reference"', 1))
    con = tmp_path / "constraints.json"
    con.write_text(json.dumps({"diff_pairs": [_pair(25781)]}))
    p = _run(ws, con)
    assert p["connector_lanes"] == []
    assert any("left out of the BOM" in str(s) for s in p["not_judged"])


def test_a_named_connector_that_is_not_on_the_board_is_said(tmp_path):
    _, p = _go(tmp_path, _conn(), [_pair(480, connectors=["J9"])])
    assert any("J9" in str(s) for s in p["not_judged"])


# ---------------------------------------------------- P3, before a netlist

def _screen(tmp_path, ext, pairs, role="J1, the module port"):
    (tmp_path / "parts").mkdir(parents=True)
    (tmp_path / "architecture").mkdir()
    (tmp_path / "parts" / "parts.json").write_text(json.dumps(
        {"parts": [{"lcsc": "C1", "mpn": "CONN", "role": role}]}))
    (tmp_path / "parts" / "C1.json").write_text(json.dumps(ext))
    (tmp_path / "architecture" / "constraints.json").write_text(
        json.dumps({"diff_pairs": pairs}))
    return layoutimpl.screen(tmp_path)


def test_part_selection_stops_on_a_slow_named_connector(tmp_path):
    res = _screen(tmp_path, _conn(rated_gbps_per_lane=56),
                  [_pair(106250, connectors=["J1"])])
    assert [(c["kind"], c["ref"]) for c in res["conflicts"]] == \
        [("connector_rate_low", "J1")]
    assert "different host pads" in res["conflicts"][0]["detail"]


def test_part_selection_notes_what_it_cannot_judge(tmp_path):
    slow = _conn(rated_gbps_per_lane=56)
    cases = [
        (_conn(), [_pair(106250, connectors=["J1"])],
         "connector_rate_unread", "rate not read"),
        (slow, [_pair(106250, connectors=["J7"])],
         "connector_rate_unread", "no parts.json row"),
        (slow, [_pair(106250)], "lane_connectors_unnamed", "J1 would be")]
    for i, (ext, pairs, kind, says) in enumerate(cases):
        res = _screen(tmp_path / str(i), ext, pairs)
        assert res["conflicts"] == []
        assert [n["kind"] for n in res["lane_notes"]] == [kind]
        assert says in res["lane_notes"][0]["detail"]


def test_part_selection_is_silent_when_the_part_is_fast_enough(tmp_path):
    res = _screen(tmp_path, _conn(rated_gbps_per_lane=112),
                  [_pair(106250, connectors=["J1"]), _pair(480)])
    assert res["conflicts"] == [] and res["lane_notes"] == []


def test_the_extraction_schema_takes_the_field_and_no_strays():
    schema = datasheet_extract.DATASHEET_SCHEMA["properties"]["lane_rating"]
    ok = {"rated_gbps_per_lane": 56, "modulation": "pam4", "source": "p.3"}
    jsonschema.validate(ok, schema)
    jsonschema.validate({"rated_gbd": 28}, schema)
    for bad in ({**ok, "total_gbps": 400}, {"source": "p.3"},
                {**ok, "modulation": "PAM-4"}, {"rated_gbd": 0}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, schema)

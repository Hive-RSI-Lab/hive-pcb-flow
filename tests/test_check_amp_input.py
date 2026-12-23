"""check_amp_input: an amplifier's input capacitor settles inside its
DC-detect window (#1612)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import check_amp_input as cai  # noqa: E402

from test_check_cap_load import PCB, _netlist  # noqa: E402

V12 = {"voltages": [{"net": "PVDD", "voltage": 12}]}


def _amp(tmp_path, cap="1.5uF 20%", r_gnd="5.6k", r_top=None, series=None,
         part="TPA3118D2DAPR", rail="+12V", other_net="GND", dnp=False,
         extra=None):
    """A TPA3118 with a capacitor on LINP; LINN tied to other_net."""
    comps = {"U1": part, "C1": cap}
    nets = {rail: [("U1", "31", "PVCC_31"), ("U1", "32", "PVCC_32")],
            "GND": [("U1", "9", "GND")],
            "/GVDD": [("U1", "7", "GVDD")],
            "/GAIN": [("U1", "8", "GAIN/SLV_8")],
            "/LP": [("U1", "10", "LINP")], "/SRC": [("C1", "2", "")]}
    nets.setdefault(other_net, []).append(("U1", "11", "LINN"))
    if r_gnd:
        comps["R1"] = r_gnd
        nets["/GAIN"].append(("R1", "1", ""))
        nets["GND"].append(("R1", "2", ""))
    if r_top:
        comps["R2"] = r_top
        nets["/GAIN"].append(("R2", "1", ""))
        nets["/GVDD"].append(("R2", "2", ""))
    if series:
        comps["R3"] = series
        nets["/LP"].append(("R3", "1", ""))
        nets["/MID"] = [("R3", "2", ""), ("C1", "1", "")]
    else:
        nets["/LP"].append(("C1", "1", ""))
    for ref, value in (extra or {}).items():
        comps[ref] = value
        nets["/LP"].append((ref, "1", ""))
        nets["GND"].append((ref, "2", ""))
    p = _netlist(tmp_path, comps, nets)
    if dnp:
        text = p.read_text(encoding="utf-8")
        p.write_text(text.replace(f'(value "{cap}")', f'(value "{cap}") '
                                  '(property (name "dnp"))'), encoding="utf-8")
    return p


def _ms(records):
    return [round(r["settle_s"] * 1e3) for r in records]


def test_the_boards_2u2_trips_the_dc_detect(tmp_path):
    viols, recs, nj, why = cai.check(PCB, _amp(tmp_path, "2.2uF 20%"))
    assert [(v["kind"], v["severity"], v["refs"]) for v in viols] == [
        ("dc_detect_slow_input", "warning", ["C1", "U1"])]
    v = viols[0]
    assert v["settle_ms"] == 465 and v["window_ms"] == 420
    assert v["gain_db"] == 20 and v["supply_v"] == 12
    assert v["c_fits_uf"] == pytest.approx(2.39, abs=0.01)
    assert "LINP" in v["msg"] and "465 ms" in v["msg"]
    assert "own table lists 1.5 uF" in v["msg"]
    assert not nj and why is None


@pytest.mark.parametrize("cap,ms", [("1uF 20%", 211), ("1.5uF 20%", 317)])
def test_the_datasheets_20_db_capacitors_pass(tmp_path, cap, ms):
    viols, recs, _, _ = cai.check(PCB, _amp(tmp_path, cap))
    assert viols == [] and _ms(recs) == [ms]


def test_the_tolerance_decides_and_can_come_from_parts_json(tmp_path):
    nl = _amp(tmp_path, "2.2uF")
    parts = tmp_path / "parts"
    parts.mkdir()

    def judged(row):
        (parts / "parts.json").write_text(json.dumps(
            {"parts": [{"refs": ["C1"], **row}]}), encoding="utf-8")
        return cai.check(PCB, nl, parts_dir=parts)

    assert _ms(judged({"value": "2.2uF, X7R, 50V, +/-10%"})[1]) == [426]
    assert _ms(judged({"attributes": [
        {"name": "Tolerance", "value": "±5%"}]})[1]) == [407]
    assert judged({"attributes": [
        {"name": "Tolerance", "value": "±5%"}]})[0] == []


@pytest.mark.parametrize("r_gnd,r_top,gain", [
    ("5.6k", None, 20), ("20k", "100k", 26), ("39k", "100k", 32),
    ("47k", "75k", 36), ("51k", "51k", 20), ("75k", "47k", 26),
    ("100k", "39k", 32), ("100k", "16k", 36)])
def test_every_gain_divider_is_read(tmp_path, r_gnd, r_top, gain):
    _, recs, _, _ = cai.check(PCB, _amp(tmp_path, r_gnd=r_gnd, r_top=r_top))
    assert recs[0]["gain_db"] == gain and recs[0]["assumed"] == []


@pytest.mark.parametrize("r_gnd,r_top", [(None, None), (None, "100k"),
                                         ("10k", "100k")])
def test_an_unread_gain_takes_the_slowest_and_says_so(tmp_path, r_gnd, r_top):
    viols, recs, _, _ = cai.check(
        PCB, _amp(tmp_path, "2.2uF 20%", r_gnd=r_gnd, r_top=r_top))
    assert recs[0]["gain_db"] == 20
    assert "wasn't read" in viols[0]["msg"]


def test_a_supply_it_cannot_read_takes_the_tables_lowest(tmp_path):
    nl = _amp(tmp_path, "1.5uF 20%", rail="PVDD")
    viols, recs, _, _ = cai.check(PCB, nl)
    assert _ms(recs) == [446] and recs[0]["supply_v"] is None
    assert "4.5 V was used" in viols[0]["msg"]
    viols, recs, _, _ = cai.check(PCB, nl, V12)
    assert viols == [] and recs[0]["supply_v"] == 12


def test_the_lower_of_the_rails_two_voltages_counts(tmp_path):
    cons = {"voltages": [{"net": "+12V", "voltage": 13.2}]}
    _, recs, _, _ = cai.check(PCB, _amp(tmp_path), cons)
    assert recs[0]["supply_v"] == 12


def test_threshold_between_and_past_the_tables_points():
    pts = cai.load_table()[0]["threshold"]["points"]
    assert cai.output_threshold(pts, 9) == pytest.approx(1.95)
    assert cai.output_threshold(pts, 24) == 3.9
    assert cai.output_threshold(pts, 3.3) == 0.96


def test_parallel_and_series_parts_count(tmp_path):
    _, recs, _, _ = cai.check(PCB, _amp(tmp_path, "1uF 20%",
                                        extra={"C2": "1uF 20%"}))
    assert recs[0]["caps"] == ["C1", "C2"] and _ms(recs) == [423]
    _, recs, _, _ = cai.check(PCB, _amp(tmp_path, "1uF 20%", series="10k"))
    assert recs[0]["series"] == ["R3"]
    assert recs[0]["zi_max_ohm"] == 82000


def test_an_unfitted_capacitor_is_not_there(tmp_path):
    viols, recs, _, why = cai.check(PCB, _amp(tmp_path, "2.2uF 20%", dnp=True))
    assert viols == [] and recs == [] and "coupling capacitor" in why


def test_an_unreadable_capacitor_is_not_judged(tmp_path):
    viols, recs, nj, why = cai.check(PCB, _amp(tmp_path, "TBD"))
    assert viols == [] and recs == [] and why
    assert nj == ["U1 LINP: can't read the value of C1"]


def test_an_unverified_row_is_not_judged(tmp_path):
    table = cai.load_table()
    table[0].pop("verified")
    viols, _, nj, _ = cai.check(PCB, _amp(tmp_path, "2.2uF 20%"), table=table)
    assert viols == [] and "unverified" in nj[0]


def test_no_amplifier_and_no_netlist_judge_nothing(tmp_path):
    _, _, _, why = cai.check(PCB, _amp(tmp_path, part="PAM8403"))
    assert "no amplifier" in why
    pcb = tmp_path / "b.kicad_pcb"
    text = PCB.read_text(encoding="utf-8")
    pcb.write_text(text.replace('"Value" "AP63203WU"', '"Value" "TPA3116D2"'),
                   encoding="utf-8")
    (tmp_path / "t.net").unlink()
    viols, _, _, why = cai.check(pcb)
    assert viols == [] and "no netlist" in why and "U" in why


def test_every_row_cites_its_numbers():
    for row in cai.load_table():
        assert row["verified"] is True and row["source"]
        cited = {f for c in row["cite"] for f in c["fields"]}
        assert {"gain", "zi_tol", "bias_v", "window_s",
                "threshold"} <= cited


def test_cli(tmp_path, capsys):
    nl = _amp(tmp_path, "2.2uF 20%")
    out = tmp_path / "r.json"
    assert cai.main(["--pcb", str(PCB), "--netlist", str(nl),
                     "--out", str(out)]) == 1
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["violations"][0]["kind"] == "dc_detect_slow_input"
    assert cai.main(["--pcb", str(PCB), "--netlist",
                     str(tmp_path / "none.net")]) == 2

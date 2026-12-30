"""check_converter (#355): a buck's or boost's inductor and switch against the
IC's current limits and minimum on-time, on synthetic boards.

Expected figures are worked by hand from the formulas the check cites:
TI SLVA477C eq. 1 to 4 (buck), TI SLVA372D eq. 2 to 4 (boost)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
import geom  # noqa: E402
import check_converter as cv  # noqa: E402


def _board(tmp_path_factory, name: str, body: str) -> geom.BoardGeom:
    text = f"""(kicad_pcb
  (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 60 10) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts"))
{body})
"""
    p = tmp_path_factory.mktemp(name) / f"{name}.kicad_pcb"
    p.write_text(text, encoding="utf-8")
    return geom.load_board(p)


def _rpart(ref, x, pads, value=""):
    val = f'    (property "Value" "{value}" (at 0 0 0))\n' if value else ""
    body = "".join(
        f'    (pad "{i}" smd rect (at {i - 1} 0) (size 0.5 1) (layers "F.Cu") '
        f'(net "{net}")' + (f' (pinfunction "{fn}")' if fn else "") + ")\n"
        for i, (net, fn) in enumerate(pads, 1))
    return (f'  (footprint "t:{ref[0]}" (at {x} 8)\n    (layer "F.Cu")\n'
            f'    (property "Reference" "{ref}" (at 0 0 0))\n{val}{body}  )\n')


def _buck(tmp_path_factory, name, ic="AP63203WU", henries="4.7uH"):
    """U1 bucks IN to OUT through L1 on /SW."""
    return _board(tmp_path_factory, name,
                  _rpart("U1", 10, [("IN", "VIN"), ("/SW", "SW"), ("GND", "GND"),
                                    ("OUT", "FB")], ic)
                  + _rpart("L1", 20, [("/SW", ""), ("OUT", "")], henries))


def _cons(vin=5, vout=3.3, iout=2.0, topology="buck", **op):
    out = "OUT"
    return {"voltages": [{"net": "IN", "voltage": vin},
                         {"net": out, "voltage": vout},
                         {"net": "GND", "voltage": 0}],
            "power": [{"net": out, "current_a": iout}] if iout is not None else [],
            "blocks": [{"topology": topology, "block": "B1",
                        "operating_point": dict(vout_v=vout, **op)}]}


def _kinds(vs, kind):
    return [v for v in vs if v["kind"] == kind]


TABLE = cv.load_table()


def test_buck_isat_below_peak_is_an_error(tmp_path_factory):
    # 5 V to 3.3 V, 4.7 uH, 1.1 MHz: dI = 1.7 * 3.3 / (5 * 1.1e6 * 4.7e-6)
    # = 0.217 A; Ipeak = 2 + 0.109 = 2.109 A, above a 2.0 A Isat.
    bg = _buck(tmp_path_factory, "isatlow")
    viols, recs, nj = cv.judge(bg, _cons(inductor_isat_a=2.0, vin_max_v=5.5),
                               TABLE)
    hit, = _kinds(viols, "converter_isat_low")
    assert hit["severity"] == "error" and hit["refs"] == ["L1", "U1"]
    assert hit["peak_a"] == pytest.approx(2.1085, abs=1e-3)
    assert recs[0]["ripple_a"] == pytest.approx(0.217, abs=1e-3)
    # 2.0 A is also under the AP63203's 2.8 A typical peak limit: a warning.
    assert _kinds(viols, "converter_isat_below_limit")[0]["severity"] == "warning"


def test_buck_quiet_twin(tmp_path_factory):
    bg = _buck(tmp_path_factory, "quiet")
    viols, recs, nj = cv.judge(bg, _cons(inductor_isat_a=3.5, vin_max_v=5.5),
                               TABLE)
    assert viols == [] and nj == []
    rec, = recs
    assert rec["status"] == "checked" and rec["limits_row"].startswith("AP6320")
    # Max load: peak limit 2.5 A min - dI/2 = 2.39 A (valley 2.5 + 0.11 is more).
    assert rec["iout_max_a"] == pytest.approx(2.3915, abs=1e-3)
    # 0.217 / 2 A rated = 11 %, under the datasheet's 30-50 %: noted, no finding.
    assert rec["ripple_in_band"] is False and rec["ripple_ratio"] == pytest.approx(0.109, abs=1e-3)


def test_buck_overload(tmp_path_factory):
    bg = _buck(tmp_path_factory, "overload")
    viols, _, _ = cv.judge(bg, _cons(iout=2.5, inductor_isat_a=4.0,
                                     vin_max_v=5.5), TABLE)
    hit, = _kinds(viols, "converter_overload")
    assert hit["severity"] == "error" and hit["iout_max_a"] < 2.5


def test_buck_min_on_time_at_vin_max(tmp_path_factory):
    # 12 V to 1.2 V at 1.1 MHz: 91 ns nominal passes 80 ns; at 15 V in it
    # is 73 ns.
    bg = _buck(tmp_path_factory, "ton")
    viols, recs, nj = cv.judge(bg, _cons(vin=12, vout=1.2, iout=1.0,
                                         inductor_isat_a=4.0, vin_max_v=15),
                               TABLE)
    hit, = _kinds(viols, "converter_min_on_time")
    assert hit["severity"] == "warning" and hit["ton_ns"] == pytest.approx(72.7, abs=0.1)
    assert "typical" in hit["msg"]
    viols, _, nj = cv.judge(bg, _cons(vin=12, vout=1.2, iout=1.0,
                                      inductor_isat_a=4.0), TABLE)
    assert not _kinds(viols, "converter_min_on_time")
    assert any("vin_max_v" in n for n in nj)


def _tolerance_board(tmp_path_factory, name, **block):
    """A 3.4 V rail (the top of its tolerance) whose block says 3.3 V."""
    cons = _cons(vout=3.4, inductor_isat_a=4.0)
    cons["blocks"] = [{"topology": "buck", "operating_point": {
        "vout_v": 3.3, "vin_max_v": 5.5, **block.pop("op", {})}, **block}]
    return cv.judge(_buck(tmp_path_factory, name), cons, TABLE)


@pytest.mark.parametrize("block", [
    {"ref": "U1"}, {"refs": ["U1", "C1"]}, {"op": {"inductor": "L1"}}])
def test_a_block_naming_the_part_matches_within_tolerance(tmp_path_factory, block):
    # PCB-0024-A: rail declared 12.4 V, block "ref": "U1" at its 12 V design.
    _, (rec,), nj = _tolerance_board(tmp_path_factory, "named", **block)
    assert not any("vin_max_v" in n for n in nj)
    assert rec["ton_s"] == pytest.approx(3.4 / (5.5 * 1.1e6))


@pytest.mark.parametrize("block", [
    {}, {"ref": "U2"}, {"ref": "U1", "op": {"inductor": "L9"}},
    {"ref": "U1", "op": {"vout_v": 5.0}}])
def test_a_block_that_is_not_this_converters_is_left_alone(tmp_path_factory, block):
    # no name, another IC, another inductor, or an output 47% off the rail
    _, _, nj = _tolerance_board(tmp_path_factory, "notours", **block)
    assert any("vin_max_v" in n for n in nj)


def test_missing_inputs_are_named(tmp_path_factory):
    bg = _buck(tmp_path_factory, "missing")
    viols, recs, nj = cv.judge(bg, _cons(iout=None), TABLE)
    assert viols == []
    assert any("no power entry current_a" in n for n in nj)
    viols, recs, nj = cv.judge(bg, {}, TABLE)
    assert recs == [] and nj == [
        "L1 on /SW: OUT has no voltage: none declared, no feedback divider "
        "sets it, and its name gives none"]


def test_unlisted_ic_names_the_table(tmp_path_factory):
    bg = _buck(tmp_path_factory, "unlisted", ic="XYZ1234")
    viols, recs, nj = cv.judge(bg, _cons(inductor_isat_a=1.0, vin_max_v=5.5,
                                         fsw_khz=1000), TABLE)
    # Isat against the peak needs no row; the switch limits do.
    assert _kinds(viols, "converter_isat_low")
    assert any("no row in reference/converter_limits.yaml" in n for n in nj)


def test_lmr33630_isat_floor_quotes_the_datasheet(tmp_path_factory):
    # LMR33630B, 1.4 MHz: Isat 2.5 A clears a 1 A load's peak but is under the
    # 2.9 A low-side limit p. 22 says it must not be below.
    bg = _buck(tmp_path_factory, "lmr", ic="LMR33630BDDA", henries="4.7uH")
    viols, _, _ = cv.judge(bg, _cons(vin=12, vout=5, iout=1.0,
                                     inductor_isat_a=2.5, vin_max_v=13),
                           TABLE)
    assert not _kinds(viols, "converter_isat_low")
    hit, = _kinds(viols, "converter_isat_below_limit")
    assert hit["limit_a"] == 2.9 and "must not be less than" in hit["msg"]


def test_unverified_row_is_not_judged(tmp_path_factory, tmp_path):
    rows = [dict(r, verified=False) for r in TABLE]
    bg = _buck(tmp_path_factory, "unverified")
    viols, recs, nj = cv.judge(bg, _cons(iout=2.5, inductor_isat_a=4.0,
                                         vin_max_v=5.5), rows)
    assert viols == [] and recs[0]["status"] == "not_judged"
    assert any("[unverified:" in n for n in nj)


def _boost(tmp_path_factory, name, ic=""):
    """U9 boosts IN to OUT through L9 (10 uH) and D9."""
    return _board(tmp_path_factory, name,
                  _rpart("U9", 10, [("IN", "VIN"), ("/SW", "SW")], ic)
                  + _rpart("L9", 20, [("IN", ""), ("/SW", "")], "10uH")
                  + _rpart("D9", 30, [("/SW", ""), ("OUT", "")]))


def test_boost_peak_and_rhp_zero(tmp_path_factory):
    # D = 1 - 5/12 = 0.583; dI = 5 * 0.583 / (5e5 * 10e-6) = 0.583 A;
    # Ipeak = 0.292 + 0.5 / 0.417 = 1.492 A; RHP zero = 12 * 0.417^2 /
    # (2 pi * 10e-6 * 0.5) = 66.3 kHz.
    bg = _boost(tmp_path_factory, "boost")
    cons = _cons(vin=5, vout=12, iout=0.5, topology="boost", fsw_khz=500,
                 inductor_isat_a=1.2)
    viols, recs, nj = cv.judge(bg, cons, TABLE)
    hit, = _kinds(viols, "converter_isat_low")
    assert hit["peak_a"] == pytest.approx(1.4917, abs=1e-3)
    assert recs[0]["topology"] == "boost"
    assert recs[0]["rhp_zero_hz"] == pytest.approx(66315, rel=1e-3)
    cons["blocks"][0]["operating_point"]["inductor_isat_a"] = 2.0
    viols, _, _ = cv.judge(bg, cons, TABLE)
    assert viols == []


def test_cli_exit_codes(tmp_path_factory, tmp_path):
    bg = _buck(tmp_path_factory, "cli")
    c = tmp_path / "c.json"
    c.write_text(json.dumps(_cons(inductor_isat_a=2.0, vin_max_v=5.5)))
    out = tmp_path / "r.json"
    assert cv.main(["--pcb", str(bg.path), "--constraints", str(c),
                    "--out", str(out)]) == 1
    rep = json.loads(out.read_text())
    assert rep["converters"][0]["inductor"] == "L1"
    # #1581 item 3: the layout is not judged, and the report says so
    assert rep["converters"][0]["layout"] == "not judged"
    assert rep["layout"].startswith("layout not judged (switch-node copper")
    c.write_text(json.dumps(_cons(inductor_isat_a=3.5, vin_max_v=5.5)))
    assert cv.main(["--pcb", str(bg.path), "--constraints", str(c),
                    "--out", str(out)]) == 0
    assert cv.main(["--pcb", str(tmp_path / "none.kicad_pcb")]) == 2


def test_golden_quiet_twin():
    """The planted mutant's board and constraints with L1's Isat at 1.5 A, a
    fit part for a 0.509 A peak but still under the AP63203's 2.8 A typical
    peak limit: only that part-dependent warning remains."""
    d = ROOT / "tests" / "golden" / "mutants" / "buck-inductor-isat-low"
    cons = json.loads((d / "constraints.json").read_text())
    cons["blocks"][0]["operating_point"]["inductor_isat_a"] = 1.5
    bg = geom.load_board(d / "usbbuck4.kicad_pcb")
    viols, recs, nj = cv.judge(bg, cons, TABLE)
    assert [v["kind"] for v in viols] == ["converter_isat_below_limit"]
    assert recs[0]["peak_a"] == pytest.approx(0.5085, abs=1e-3) and nj == []
    cons["blocks"][0]["operating_point"]["inductor_isat_a"] = 3.0
    assert cv.judge(bg, cons, TABLE)[0] == []


# The rows added for switcher families the corpus had none for. Each figure
# is worked from the row and the formulas above.

NEW_ROWS = ("TLV62569DBV/TLV62569PDDC", "TLV62569DRL/TLV62569PDRL", "TPS629203",
            "TPS62A01/TPS62A01A", "SY7208C", "LM5158", "LM51581", "LMR54406",
            "TLV61070A", "LMR38010", "SY8301", "SY7200A", "SCT2A25",
            "TPS563201", "LM5164", "TPS61040", "LM5017", "AP64350",
            "TPS54360")


def test_new_rows_are_verified_and_cite_a_hashed_datasheet():
    by = {r["mpn"]: r for r in TABLE}
    for mpn in NEW_ROWS:
        r = by[mpn]
        assert r["verified"] is True and "sha256" in r["source"], mpn
        assert r.get("peak_limit_a") or r.get("valley_limit_a") \
            or r.get("load_limit_a"), mpn


def test_a_load_limit_states_the_circuit_it_was_measured_in():
    rows = [r for r in TABLE if r.get("load_limit_a")]
    assert rows
    for r in rows:
        assert set(r["load_limit_at"]) == {"vin_v", "vout_v", "L_h", "fsw_hz"}
        assert not r.get("peak_limit_a") and not r.get("valley_limit_a")


def test_tps563201_dc_limit_moves_with_the_ripple(tmp_path_factory):
    # SLVSD90B p. 6 states 3.3 A min of load at 12 V to 1.05 V, 1.5 uH, 580
    # kHz: dI = 10.95 * 1.05 / (12 * 580e3 * 1.5e-6) = 1.1013 A. Here 12 V to
    # 3.3 V, 4.7 uH: dI = 8.7 * 3.3 / (12 * 580e3 * 4.7e-6) = 0.8777 A.
    # 3.3 - 1.1013/2 + 0.8777/2 = 3.1882 A.
    bg = _buck(tmp_path_factory, "tps563201", ic="TPS563201DDCR")
    over = _cons(vin=12, iout=3.25, inductor_isat_a=6.0, vin_max_v=12)
    viols, recs, nj = cv.judge(bg, over, TABLE)
    hit, = _kinds(viols, "converter_overload")
    assert hit["iout_max_a"] == pytest.approx(3.1882, abs=1e-3)
    assert "DC limit 3.3 A min" in hit["msg"]
    assert recs[0]["limits_row"] == "TPS563201"
    quiet = _cons(vin=12, iout=3.1, inductor_isat_a=6.0, vin_max_v=12)
    viols, recs, nj = cv.judge(bg, quiet, TABLE)
    assert _kinds(viols, "converter_overload") == [] and nj == []


def test_sct2a25_isat_under_its_typical_limit_and_quiet_twin(tmp_path_factory):
    bg = _buck(tmp_path_factory, "sct2a25", ic="SCT2A25STER", henries="68uH")
    kw = dict(vin=57, vout=12, iout=2.0, fsw_khz=300, vin_max_v=57)
    viols, recs, nj = cv.judge(bg, _cons(inductor_isat_a=3.6, **kw), TABLE)
    hit, = viols
    assert hit["kind"] == "converter_isat_below_limit" and hit["limit_a"] == 4.0
    # dI = 45 * 12 / (57 * 300e3 * 68e-6) = 0.4644 A; 3.3 - 0.2322 = 3.0678 A
    assert recs[0]["iout_max_a"] == pytest.approx(3.0678, abs=1e-3)
    viols, recs, nj = cv.judge(bg, _cons(inductor_isat_a=4.5, **kw), TABLE)
    assert viols == [] and nj == []


def _lm5164(tmp_path_factory, name, cap_to="/SW", extra=""):
    """U1 bucks IN to OUT with its bootstrap pin on /BST and C9 from /BST to
    `cap_to`. The pads carry no pin names."""
    return _board(tmp_path_factory, name,
                  _rpart("U1", 10, [("IN", ""), ("/SW", ""), ("GND", ""),
                                    ("/BST", "")], "LM5164")
                  + _rpart("L1", 20, [("/SW", ""), ("OUT", "")], "22uH")
                  + _rpart("C9", 30, [("/BST", ""), (cap_to, "")], "2.2nF")
                  + extra)


def _lm5164_cons(iout=0.65):
    c = _cons(vin=45, vout=5, iout=iout, fsw_khz=400, inductor_isat_a=2.0,
              vin_max_v=45)
    c["voltages"].append({"net": "/BST", "voltage": 50})
    return c


def _unnamed_buck(tmp_path_factory, name, ic, nets, henries, res):
    """A buck on an SO-8 whose pads carry no pin names, with `res` = (ohms,
    far net) on /RT."""
    return _board(tmp_path_factory, name,
                  _chip("U1", 10, nets, ic, "aiee:SO-8_L4.9-W3.9")
                  + _rpart("L1", 20, [("/SW", ""), ("OUT", "")], henries)
                  + (_chip("R9", 30, ["/RT", res[1]], res[0], R0603)
                     if res else ""))


AP_NETS = ["/BST", "IN", "/EN", "/RT", "/FB", "/COMP", "GND", "/SW"]
LM_NETS = ["GND", "IN", "/UVLO", "/RT", "/FB", "/VCC", "/BST", "/SW"]


@pytest.mark.parametrize("ic, nets, henries, res, vin, vout, fsw, imax", [
    # PCB-0008-B U1: 1e11 / 200k = 500 kHz; dI = 21 * 5 / (26 * 500e3 *
    # 6.8e-6) = 1.1878 A; 4.25 - 0.5939 = 3.6561 A
    ("AP64350SP-13", AP_NETS, "6.8uH", ("200k", "GND"), 26, 5, 500e3, 3.6561),
    # PCB-0007-A U101, resistor to VIN: 5 / (9e-11 * 100k) = 555.6 kHz;
    # dI = 46 * 5 / (51 * 555.6e3 * 22e-6) = 0.3690 A; 0.7 - 0.1845 = 0.5155 A
    ("LM5017 100V sync COT buck", LM_NETS, "22uH", ("100k", "IN"), 51, 5,
     555.55e3, 0.5155),
    # PCB-0022-A U3: 92417 / 162^0.991 = 597.2 kHz; dI = 20.7 * 5.3 / (26 *
    # 597.2e3 * 22e-6) = 0.3212 A; 4.5 - 0.1606 = 4.3394 A
    ("TPS54360DDAR", AP_NETS, "22uH", ("162k", "GND"), 26, 5.3, 597.2e3,
     4.3394)])
def test_an_unnamed_buck_reads_its_frequency_resistor_from_the_pin_table(
        tmp_path_factory, ic, nets, henries, res, vin, vout, fsw, imax):
    bg = _unnamed_buck(tmp_path_factory, ic[:7], ic, nets, henries, res)
    _, recs, nj = cv.judge(bg, _cons(vin=vin, vout=vout, iout=0.3), TABLE)
    rec, = recs
    assert rec["fsw_hz"] == pytest.approx(fsw, rel=1e-3)
    assert rec["fsw_source"].startswith("R9 ")
    assert rec["iout_max_a"] == pytest.approx(imax, abs=1e-3)
    assert not [n for n in nj if "switching frequency" in n
                or "converter_limits" in n]
    # The resistor on the wrong net, or missing, is a gap even with a declared
    # frequency: the pin is known, so the board can be read.
    wrong = (res[0], "IN" if res[1] == "GND" else "GND")
    for tag, r in (("w", wrong), ("m", None)):
        bg = _unnamed_buck(tmp_path_factory, ic[:7] + tag, ic, nets, henries, r)
        _, recs, nj = cv.judge(
            bg, _cons(vin=vin, vout=vout, iout=0.3, fsw_khz=600), TABLE)
        assert any("isn't one fitted resistor to" in n for n in nj), nj


def test_tps54360_isat_under_its_typical_limit_and_quiet_twin(tmp_path_factory):
    # PCB-0022-A's L1: 1.6 A Isat against the 5.5 A typical peak limit
    bg = _unnamed_buck(tmp_path_factory, "tps54360i", "TPS54360DDAR", AP_NETS,
                       "22uH", ("162k", "GND"))
    kw = dict(vin=26, vout=5.3, iout=0.8, vin_max_v=28.8)
    viols, _, nj = cv.judge(bg, _cons(inductor_isat_a=1.6, **kw), TABLE)
    hit, = viols
    assert hit["kind"] == "converter_isat_below_limit" and hit["limit_a"] == 5.5
    assert hit["severity"] == "warning" and nj == []
    assert cv.judge(bg, _cons(inductor_isat_a=6.0, **kw), TABLE)[0] == []


@pytest.mark.parametrize("cinj", [True, False])
def test_unnamed_lm5164_finds_its_fb_pad_in_the_pin_table(
        tmp_path_factory, cinj):
    # PCB-0018-A's U201: 31.6k over 10k on pad 5, no pin names on the board.
    # C5 from /FB to an RC on the switch node is recorded as an injection.
    # Without it dI 0.5051 A in 2 x 10 uF ceramics leaves far under 20 mV.
    body = (_chip("U1", 10, ["GND", "IN", "IN", "/RON", "/FB", "/PG", "/BST",
                             "/SW"], "LM5164", "aiee:SO-8_L4.9-W3.9")
            + _rpart("L1", 20, [("/SW", ""), ("OUT", "")], "22uH")
            + _chip("C9", 25, ["/BST", "/SW"], "2.2nF", C0603)
            + _chip("R1", 30, ["OUT", "/FB"], "31.6k", R0603)
            + _chip("R2", 35, ["/FB", "GND"], "10k", R0603)
            + _chip("R3", 50, ["/RON", "GND"], "31.25k", R0603)    # 400 kHz
            + "".join(_chip(r, 40 + 5 * i, n, v, f)
                      for i, (r, n, v, f) in enumerate(CER))
            + (_chip("C5", 55, ["/INJ", "/FB"], "100nF", C0603) if cinj else ""))
    viols, recs, nj = cv.judge(_board(tmp_path_factory, "lm5164fb", body),
                               _lm5164_cons(), TABLE)
    fb = recs[0]["fb_ripple"]
    assert fb["fb"] == "/FB" and nj == []
    assert fb.get("injection") == (["C5"] if cinj else None)
    assert [v["kind"] for v in viols] == (
        [] if cinj else ["converter_fb_ripple_low"])


def test_a_declared_bootstrap_net_is_no_input_rail(tmp_path_factory):
    # dI = 40 * 5 / (45 * 400e3 * 22e-6) = 0.5051 A; 1.25 - 0.2525 = 0.9975 A
    bg = _lm5164(tmp_path_factory, "bst")
    viols, recs, nj = cv.judge(bg, _lm5164_cons(), TABLE)
    assert viols == [] and recs[0]["vin_net"] == "IN"
    assert recs[0]["iout_max_a"] == pytest.approx(0.9975, abs=1e-3)
    line, = nj
    assert "no pin names" in line
    viols, recs, nj = cv.judge(bg, _lm5164_cons(iout=1.0), TABLE)
    assert [v["kind"] for v in viols] == ["converter_overload"]


@pytest.mark.parametrize("name, kw", [
    ("bst_gnd", {"cap_to": "GND"}),
    ("bst_fed", {"extra": _rpart("R9", 40, [("/BST", ""), ("X", "")], "1k")})])
def test_a_second_rail_that_is_no_bootstrap_still_stops_the_read(
        tmp_path_factory, name, kw):
    # Its capacitor goes to ground, or something else feeds it.
    viols, recs, nj = cv.judge(_lm5164(tmp_path_factory, name, **kw),
                               _lm5164_cons(), TABLE)
    assert recs == [] and "2 declared rails above OUT" in nj[0]


def test_tps61040_ceiling(tmp_path_factory):
    row, = [r for r in TABLE if re.search(r["match"], "TPS61040DBVR")]
    cap, why, _ = cv._ceiling(row, "boost", 0.1326, 1 - 5 / 12, "x")
    # (0.35 - 0.0663) * 5/12 = 0.1182 A
    assert cap == pytest.approx(0.1182, abs=1e-3) and "(1 - D)" in why


def test_tps629203_overload_and_quiet_twin(tmp_path_factory):
    # 5 V to 3.3 V, 1 uH at 2.5 MHz (set by the MODE pin, so no fsw row and
    # the block states it): dI = 1.7 * 3.3 / (5 * 2.5e6 * 1e-6) = 0.4488 A.
    # Peak limit 0.8 A min less dI/2 = 0.5756 A (valley 0.5 + 0.2244 is more).
    bg = _buck(tmp_path_factory, "tps629203", ic="TPS629203DRL", henries="1uH")
    over = _cons(iout=0.7, inductor_isat_a=2.0, vin_max_v=5.5, fsw_khz=2500)
    viols, recs, nj = cv.judge(bg, over, TABLE)
    hit, = _kinds(viols, "converter_overload")
    assert hit["iout_max_a"] == pytest.approx(0.5756, abs=1e-3)
    assert recs[0]["limits_row"] == "TPS629203"
    quiet = _cons(iout=0.3, inductor_isat_a=2.0, vin_max_v=5.5, fsw_khz=2500)
    viols, recs, nj = cv.judge(bg, quiet, TABLE)
    assert viols == [] and nj == []
    # 240 ns on at 5.5 V in clears the 40 ns typical minimum.
    assert recs[0]["ton_s"] == pytest.approx(3.3 / (5.5 * 2.5e6), rel=1e-6)


def test_tlv62569_package_sets_the_limit(tmp_path_factory):
    # 1.5 MHz from converter_fsw.yaml; 2.2 uH: dI = 5.61 / 16.5 = 0.34 A.
    # At 2.5 A out the DBV's 3.0 A limit allows 2.83 A, the DRL's 2.5 A only
    # 2.33 A.
    cons = _cons(iout=2.5, inductor_isat_a=4.0, vin_max_v=5.5)
    dbv = _buck(tmp_path_factory, "dbv", ic="TLV62569DBVR", henries="2.2uH")
    viols, recs, _ = cv.judge(dbv, cons, TABLE)
    assert not _kinds(viols, "converter_overload")
    assert recs[0]["fsw_hz"] == 1.5e6
    assert recs[0]["iout_max_a"] == pytest.approx(2.83, abs=1e-3)
    drl = _buck(tmp_path_factory, "drl", ic="TLV62569DRLR", henries="2.2uH")
    hit, = _kinds(cv.judge(drl, cons, TABLE)[0], "converter_overload")
    assert hit["iout_max_a"] == pytest.approx(2.33, abs=1e-3)


def test_valley_only_boost_overload_and_quiet_twin(tmp_path_factory):
    # TLV61070A, 3.3 V to 5 V, 10 uH at 1 MHz: D = 0.34, dI = 3.3 * 0.34 /
    # (1e6 * 10e-6) = 0.1122 A. SLVSGK6B eq. 1: (1.80 + 0.0561) * 0.66
    # = 1.2251 A.
    bg = _boost(tmp_path_factory, "tlv61070a", ic="TLV61070ADBVR")
    cons = _cons(vin=3.3, vout=5, iout=1.5, topology="boost", fsw_khz=1000,
                 inductor_isat_a=3.0)
    viols, recs, _ = cv.judge(bg, cons, TABLE)
    hit, = viols
    assert hit["kind"] == "converter_overload"
    assert hit["iout_max_a"] == pytest.approx(1.2251, abs=1e-3)
    assert "SLVSGK6B eq. 1" in hit["msg"] and "valley limit 1.8 A" in hit["msg"]
    cons["power"][0]["current_a"] = 0.5
    viols, recs, _ = cv.judge(bg, cons, TABLE)
    assert viols == [] and recs[0]["limits_row"] == "TLV61070A"


def test_lmr54406_isat_floor_and_ripple_band(tmp_path_factory):
    # 12 V to 3.3 V, 10 uH at 1.1 MHz: dI = 8.7 * 3.3 / (12 * 1.1e6 * 10e-6)
    # = 0.2175 A, 36 % of the rated 0.6 A (inside p. 20's 20-60 %). p. 20's
    # floor is the high-side limit, 0.85 A min: Isat 1.0 A passes, 0.8 A
    # (still above the 0.609 A peak) does not.
    bg = _buck(tmp_path_factory, "lmr54406", ic="LMR54406FDBVR", henries="10uH")
    cons = _cons(vin=12, vout=3.3, iout=0.5, inductor_isat_a=1.0, vin_max_v=13)
    viols, recs, nj = cv.judge(bg, cons, TABLE)
    assert viols == [] and nj == [] and recs[0]["ripple_in_band"] is True
    cons["blocks"][0]["operating_point"]["inductor_isat_a"] = 0.8
    hit, = cv.judge(bg, cons, TABLE)[0]
    assert hit["kind"] == "converter_isat_below_limit" and hit["limit_a"] == 0.85
    assert "must be higher than peak" in hit["msg"]


# Rail voltages read from the board (#1433): an LMR54406 (Vref 0.8 V +-1.25 %,
# SNVSBN2 p. 6) from IN through L1 to an output its FB divider sets.
def _fb_buck(tmp_path_factory, name, top="31.6k", bottom="10k", vin="IN",
             out="OUT"):
    return _board(tmp_path_factory, name,
                  _rpart("U1", 10, [(vin, "VIN"), ("/SW", "SW"), ("GND", "GND"),
                                    ("/FB", "FB")], "LMR54406FDBVR")
                  + _rpart("L1", 20, [("/SW", ""), (out, "")], "10uH")
                  + _rpart("R1", 30, [(out, ""), ("/FB", "")], top)
                  + _rpart("R2", 40, [("/FB", ""), ("GND", "")], bottom))


def _fb_cons(vin=24.0, iout=0.5, out="OUT"):
    return {"voltages": [{"net": "IN", "voltage": vin}] if vin else [],
            "power": [{"net": out, "current_a": iout}]}


def test_divider_sets_vout_planted_swap_and_quiet_twin(tmp_path_factory):
    # Quiet: 0.8 * (1 + 31.6 / 10) = 3.328 V; at 24 V in and 1.1 MHz the
    # on-time is 3.328 / (24 * 1.1e6) = 126 ns, over the 60 ns minimum.
    bg = _fb_buck(tmp_path_factory, "fbquiet")
    viols, recs, nj = cv.judge(bg, _fb_cons(), TABLE)
    assert viols == [] and not any("divider" in n for n in nj)
    rec, = recs
    assert rec["status"] == "checked" and rec["vout_source"] == "divider"
    assert rec["vout_v"] == pytest.approx(3.328, abs=1e-3)
    assert rec["vin_source"] == "declared"
    inf = rec["vout_inferred"]
    assert inf["parts"] == ["R1", "R2"] and inf["ic"] == "U1"
    assert "R1 31.6k / R2 10k" in inf["how"] and "inferred" in inf["how"]
    # Vref 0.79-0.81 V with 1 % resistors: 0.79 * (1 + 31.284 / 10.1) = 3.237,
    # 0.81 * (1 + 31.916 / 9.9) = 3.421.
    assert inf["window_v"] == pytest.approx([3.237, 3.421], abs=1e-3)
    # Planted: Rtop and Rbottom swapped, 0.8 * (1 + 10 / 31.6) = 1.053 V;
    # 1.053 / (24 * 1.1e6) = 39.9 ns, under 60 ns.
    bg = _fb_buck(tmp_path_factory, "fbswap", top="10k", bottom="31.6k")
    viols, recs, _ = cv.judge(bg, _fb_cons(), TABLE)
    hit, = viols
    assert hit["kind"] == "converter_min_on_time"
    assert hit["ton_ns"] == pytest.approx(39.9, abs=0.1)
    assert hit["voltage_basis"] == {"vin": "declared", "vout": "divider"}
    assert "inferred from U1's divider R1 10k / R2 31.6k" in hit["msg"]
    assert recs[0]["vout_v"] == pytest.approx(1.0532, abs=1e-3)


def test_divider_overload_is_an_error_name_only_is_a_warning(tmp_path_factory):
    # 24 V to 3.328 V, 10 uH, 1.1 MHz: D = 0.1387, dI = 20.67 * 0.1387 / 11
    # = 0.2606 A; peak 0.85 A min - 0.1303 = 0.7197 A allowed, under 0.8 A.
    bg = _fb_buck(tmp_path_factory, "fbover")
    hit, = cv.judge(bg, _fb_cons(iout=0.8), TABLE)[0]
    assert hit["kind"] == "converter_overload" and hit["severity"] == "error"
    assert hit["iout_max_a"] == pytest.approx(0.7197, abs=1e-3)
    # The same input read from its name "+24V" only: a warning, not an error.
    bg = _fb_buck(tmp_path_factory, "fbovername", vin="+24V")
    hit, = cv.judge(bg, _fb_cons(vin=None, iout=0.8), TABLE)[0]
    assert hit["kind"] == "converter_overload" and hit["severity"] == "warning"
    assert hit["voltage_basis"] == {"vin": "net name", "vout": "divider"}
    assert "(a warning, not an error: it rests on +24V read from the net name only)" in hit["msg"]


def test_name_and_divider_disagree_is_not_judged(tmp_path_factory):
    # The output is named 5V but the divider sets 3.33 V: neither is used.
    bg = _fb_buck(tmp_path_factory, "fbclash", out="+5V")
    viols, recs, nj = cv.judge(bg, _fb_cons(out="+5V"), TABLE)
    assert viols == [] and recs == []
    assert any("+5V's name says 5 V but U1's divider R1 31.6k / R2 10k on /FB "
               "sets 3.33 V (3.24-3.42 V at Vref 0.8 V), so its voltage is "
               "unknown" in n for n in nj)


def test_unread_input_stays_not_judged(tmp_path_factory):
    bg = _fb_buck(tmp_path_factory, "fbnovin", vin="VSUP")
    viols, recs, nj = cv.judge(bg, _fb_cons(vin=None), TABLE)
    assert viols == [] and recs == []
    assert any("U1's VIN pin: VSUP has no voltage: none declared, no "
               "feedback divider sets it, and its name gives none" in n
               for n in nj)


def _sync_boost(tmp_path_factory, name, fns):
    """U9 (TLV61070A) boosts IN to OUT through L9 with no diode: its output
    pin is the only sign it's a boost. `fns` names U9's IN, SW and OUT pins."""
    vin, sw, vout = fns
    return _board(tmp_path_factory, name,
                  _rpart("U9", 10, [("IN", vin), ("/SW", sw), ("OUT", vout)],
                         "TLV61070ADBVR")
                  + _rpart("L9", 20, [("IN", ""), ("/SW", "")], "10uH"))


@pytest.mark.parametrize("fns", [
    ("V_{IN}_1", "SW_2", "V_{OUT}_3"),     # the TLV61070A's symbol (#1460)
    ("V^{IN}", "~{SW}", "V_{OUT}"),
    ("VIN", "SW", "VOUT"),                 # plain names, read as before
])
def test_subscript_pin_names_read_a_synchronous_boost(tmp_path_factory, fns):
    # #1460: KiCad's V_{OUT} pin read as "V_{OUT}" never matched the output
    # pin pattern, so a synchronous boost with no diode read as a buck and
    # came back not_judged. Same figures as the valley-only test above:
    # 1.5 A out is over its 1.2251 A ceiling (planted); 0.5 A is quiet.
    bg = _sync_boost(tmp_path_factory, "syncboost", fns)
    cons = _cons(vin=3.3, vout=5, iout=1.5, topology="boost", fsw_khz=1000,
                 inductor_isat_a=3.0)
    viols, recs, nj = cv.judge(bg, cons, TABLE)
    assert [v["kind"] for v in viols] == ["converter_overload"], nj
    assert recs[0]["topology"] == "boost" and nj == []
    cons["power"][0]["current_a"] = 0.5
    viols, recs, nj = cv.judge(bg, cons, TABLE)
    assert viols == [] and nj == [] and recs[0]["topology"] == "boost"


def _unnamed_boost(tmp_path_factory, name, footprint, value="TPS61023DRLR"):
    """PCB-0021-A's U2: TPS61023 pads 1 FB, 2 EN, 3 VIN, 4 GND, 5 SW, 6 VOUT
    with no pin names in the board file, 1 uH from IN to /SW."""
    ic = _rpart("U2", 10, [("/FB", ""), ("/EN", ""), ("IN", ""), ("GND", ""),
                           ("/SW", ""), ("OUT", "")], value)
    return _board(tmp_path_factory, name,
                  ic.replace('"t:U"', f'"{footprint}"')
                  + _rpart("L1", 30, [("IN", ""), ("/SW", "")], "1uH"))


def test_unnamed_pads_read_a_boost_from_the_datasheet_pin_table(
        tmp_path_factory):
    # PCB-0021-A was judged as a buck from 5.25 V to 4.4 V. As a boost:
    # D = 1 - 4.4 / 5.25 = 0.1619, dI = 4.4 * 0.1619 / (1 uH * 1 MHz) =
    # 0.7124 A, ceiling (2.7 + 0.3562) * 4.4 / 5.25 = 2.5614 A.
    bg = _unnamed_boost(tmp_path_factory, "nonames",
                        "aiee:SOT-563_L1.6-W1.2-P0.50-LS1.6-BR")
    cons = _cons(vin=4.4, vout=5.25, iout=1.3, topology="boost",
                 fsw_khz=1000, inductor_isat_a=5.0)
    viols, recs, nj = cv.judge(bg, cons, TABLE)
    assert viols == [] and nj == []
    assert recs[0]["topology"] == "boost" and recs[0]["ic"] == "U2"
    assert recs[0]["ripple_a"] == pytest.approx(0.7124, abs=1e-4)
    assert recs[0]["iout_max_a"] == pytest.approx(2.5614, abs=1e-4)
    # Planted: 3 A is over that ceiling.
    cons["power"][0]["current_a"] = 3.0
    viols, recs, nj = cv.judge(bg, cons, TABLE)
    assert [v["kind"] for v in viols] == ["converter_overload"]


def _battery_boost(tmp_path_factory, name, low, iout=1.3, isat=5.0):
    """PCB-0021-A's boost with the battery rail's declared minimum `low`."""
    bg = _unnamed_boost(tmp_path_factory, name,
                        "aiee:SOT-563_L1.6-W1.2-P0.50-LS1.6-BR")
    cons = _cons(vin=4.4, vout=5.25, iout=iout, topology="boost",
                 fsw_khz=1000, inductor_isat_a=isat)
    if low is not None:
        cons["voltages"][0]["min"] = low
    return cv.judge(bg, cons, TABLE)


def test_boost_is_judged_at_its_lowest_declared_input_too(tmp_path_factory):
    # At 3.0 V: D = 1 - 3 / 5.25 = 0.4286, dI = 3 * 0.4286 / (1 uH * 1 MHz)
    # = 1.2857 A, peak 0.6429 + 1.3 * 5.25 / 3 = 2.9179 A, ceiling
    # (2.7 + 0.6429) * 3 / 5.25 = 1.9102 A. dI is the most at 5.25 / 2 V in.
    viols, recs, nj = _battery_boost(tmp_path_factory, "low", 3.0)
    assert viols == [] and nj == []
    low = recs[0]["low_input"]
    assert low["vin_v"] == 3.0
    assert low["ripple_a"] == pytest.approx(1.2857, abs=1e-4)
    assert low["peak_a"] == pytest.approx(2.9179, abs=1e-4)
    assert low["iout_max_a"] == pytest.approx(1.9102, abs=1e-4)
    # the figures at the stated input stay where they were
    assert recs[0]["peak_a"] == pytest.approx(1.9073, abs=1e-4)
    assert recs[0]["iout_max_a"] == pytest.approx(2.5614, abs=1e-4)


def test_boost_fine_at_the_top_input_fails_at_the_declared_minimum(
        tmp_path_factory):
    # 2.2 A is under the 2.5614 A ceiling at 4.4 V and over 1.9102 A at 3 V.
    viols, recs, _ = _battery_boost(tmp_path_factory, "load", 3.0, iout=2.2,
                                    isat=6.0)
    hit, = viols
    assert hit["kind"] == "converter_overload" and hit["at_vin_v"] == 3.0
    assert hit["iout_max_a"] == pytest.approx(1.9102, abs=1e-4)
    assert "IN at its declared minimum 3 V (2.56 A at 4.4 V)" in hit["msg"]
    assert recs[0]["status"] == "fail"
    # Isat 2.5 A is over the 1.9073 A peak at 4.4 V, under 2.9179 A at 3 V.
    viols, _, _ = _battery_boost(tmp_path_factory, "isat", 3.0, isat=2.5)
    hit, = _kinds(viols, "converter_isat_low")
    assert hit["peak_a"] == pytest.approx(2.9179, abs=1e-4)
    assert hit["at_vin_v"] == 3.0
    # Quiet twins: the same two with no minimum declared, and the record says
    # the lowest input wasn't judged.
    for name, kw in (("load0", {"iout": 2.2, "isat": 6.0}),
                     ("isat0", {"isat": 2.5})):
        viols, recs, _ = _battery_boost(tmp_path_factory, name, None, **kw)
        assert not _kinds(viols, "converter_overload")
        assert not _kinds(viols, "converter_isat_low")
        assert recs[0]["low_input"].startswith("not judged: IN has no declared")


@pytest.mark.parametrize("low", [4.4, 5.0, 0, -0.3])
def test_a_minimum_that_is_no_lower_input_changes_nothing(
        tmp_path_factory, low):
    viols, recs, _ = _battery_boost(tmp_path_factory, "same", low, iout=2.2,
                                    isat=6.0)
    assert viols == [] and isinstance(recs[0]["low_input"], str)


def test_boost_no_load_ripple_is_taken_at_its_worst_input(tmp_path_factory):
    # dI peaks at 2.625 V in: 2.625 * 0.5 = 1.3125 A. Isat 0.65 A is under
    # half of it (0.6563 A) and over half of the 1.2857 A at 3 V (0.6429 A).
    viols, recs, _ = _battery_boost(tmp_path_factory, "worst", 2.0, isat=0.65)
    hit, = _kinds(viols, "converter_ripple_over_isat")
    assert hit["ripple_peak_a"] == pytest.approx(0.6563, abs=1e-4)
    assert recs[0]["ripple_max_a"] == pytest.approx(1.3125, abs=1e-4)
    viols, _, _ = _battery_boost(tmp_path_factory, "worst3", 3.0, isat=0.65)
    assert not _kinds(viols, "converter_ripple_over_isat")


@pytest.mark.parametrize("footprint, value", [
    ("t:WSON-8", "TPS61023DRLR"),          # another package: not its table
    ("aiee:SOT-563_L1.6", "XYZ1234"),      # a part with no row
])
def test_unnamed_boost_with_no_pin_table_is_not_called_a_buck(
        tmp_path_factory, footprint, value):
    bg = _unnamed_boost(tmp_path_factory, "notable", footprint, value)
    cons = _cons(vin=4.4, vout=5.25, topology="boost", fsw_khz=1000)
    viols, recs, nj = cv.judge(bg, cons, TABLE)
    assert viols == [] and recs == []
    assert any("can't tell a boost from 4.4 V from a buck" in n for n in nj)
    # Quiet twin: a buck block at the lower rail says which way it runs.
    cons["blocks"] = [{"topology": "buck", "operating_point": {
        "vin_v": 5.25, "vout_v": 4.4, "fsw_khz": 1000}}] + cons["blocks"]
    _, recs, nj = cv.judge(bg, cons, TABLE)
    assert [r["topology"] for r in recs] == ["buck"], nj


def test_limits_row_with_no_minimum_says_the_load_is_not_judged(
        tmp_path_factory):
    # The LMR16006's sheet gives its peak limit as 1.2 A typical, 1.7 A max.
    bg = _board(tmp_path_factory, "lmr16006",
                _rpart("U1", 10, [("IN", "VIN"), ("/SW", "SW"), ("GND", "GND")],
                       "LMR16006XDDCR")
                + _rpart("L1", 20, [("/SW", ""), ("OUT", "")], "47uH"))
    cons = _cons(vin=26, vout=4.94, iout=0.1, vin_max_v=28, fsw_khz=700,
                 inductor_isat_a=1.4)
    viols, recs, nj = cv.judge(bg, cons, TABLE)
    assert viols == [] and "iout_max_a" not in recs[0]
    assert recs[0]["ton_min_s"] == pytest.approx(80e-9)
    assert any("LMR16006's row in reference/converter_limits.yaml has no "
               "minimum current limit" in n for n in nj)
    # Planted: a 1.0 A inductor is under the 1.2 A typical limit.
    cons["blocks"][0]["operating_point"]["inductor_isat_a"] = 1.0
    viols, _, _ = cv.judge(bg, cons, TABLE)
    assert [v["kind"] for v in viols] == ["converter_isat_below_limit"]


def test_unmarked_drops_nested_markup_and_keeps_plain_names():
    un = cv.cc.unmarked
    assert un("~{V_{OUT}}") == "VOUT" and un("V_{IN}") == "VIN"
    assert un("V^{2}") == "V2" and un("SW") == "SW" and un("EN_1") == "EN_1"


# #1458: an inverter's divider, pin names with pad numbers and subscripts, an
# RT-set frequency, and the Vref rows read for the not_judged converters.

def test_inverter_ground_off_board_ground_sets_no_rail(tmp_path_factory):
    # Planted: U1's GND pin on NEG (an inverter's ground is its negative
    # output), so the 3.33 V its divider would give is not a rail voltage.
    bg = _board(tmp_path_factory, "fbinv",
                _rpart("U1", 10, [("IN", "VIN"), ("/SW", "SW"), ("NEG", "GND"),
                                  ("/FB", "FB")], "LMR54406FDBVR")
                + _rpart("L1", 20, [("/SW", ""), ("OUT", "")], "10uH")
                + _rpart("R1", 30, [("OUT", ""), ("/FB", "")], "31.6k")
                + _rpart("R2", 40, [("/FB", ""), ("GND", "")], "10k"))
    volts, basis, conflicts = cv.rail_volts(bg, _fb_cons())
    assert "OUT" not in volts
    assert conflicts["OUT"].startswith("U1's ground pin is on NEG, not board "
                                       "ground, so its divider R1 31.6k / R2 "
                                       "10k")
    assert conflicts["OUT"].endswith("(an inverting converter)")
    viols, recs, nj = cv.judge(bg, _fb_cons(), TABLE)
    assert viols == [] and recs == []
    assert any("an inverting converter" in n for n in nj)
    # Quiet twin: the same IC with its GND pin on board ground.
    volts, basis, conflicts = cv.rail_volts(
        _fb_buck(tmp_path_factory, "fbinvquiet"), _fb_cons())
    assert volts["OUT"] == pytest.approx(3.328, abs=1e-3) and conflicts == {}
    # A declared voltage on the output still stands.
    cons = _fb_cons()
    cons["voltages"].append({"net": "OUT", "voltage": -3.3})
    volts, basis, conflicts = cv.rail_volts(bg, cons)
    assert volts["OUT"] == -3.3 and "OUT" not in conflicts


@pytest.mark.parametrize("name,pad", [("VIN_1", "1"), ("V_{IN}_1", "1"),
                                      ("~{VIN}", "1"), ("VIN", "1")])
def test_pin_name_drops_pad_number_and_subscripts(name, pad):
    class P:
        pinfunction, number = name, pad
    assert cv._pin(P) == "VIN" and cv.VIN_PIN.fullmatch(cv._pin(P))


def test_pin_name_keeps_a_number_that_is_not_the_pad():
    class P:
        pinfunction, number = "VIN_2", "7"
    assert cv._pin(P) == "VIN_2"


def _rt_boost(tmp_path_factory, name, rt="20k", rt_to="GND"):
    """U9 (LM5158) boosts IN to OUT through L9 and D9; R1 110k / R2 10k on FB
    (Vref 1.0 V: 12 V); R3 from RT to `rt_to` sets the frequency."""
    body = (_rpart("U9", 10, [("IN", "VIN"), ("/SW", "SW"), ("/FB", "FB"),
                              ("/RT", "RT"), ("GND", "AGND")], "LM5158DPRR")
            + _rpart("L9", 20, [("IN", ""), ("/SW", "")], "10uH")
            + _rpart("D9", 30, [("/SW", ""), ("OUT", "")])
            + _rpart("R1", 40, [("OUT", ""), ("/FB", "")], "110k")
            + _rpart("R2", 45, [("/FB", ""), ("GND", "")], "10k"))
    if rt:
        body += _rpart("R3", 50, [("/RT", ""), (rt_to, "")], rt)
    return _board(tmp_path_factory, name, body)


def test_rt_resistor_sets_the_frequency_and_quiet_twins(tmp_path_factory):
    # SNVSBZ7 Eq. 5: fsw = 2.21e10 / (20000 + 955) = 1.0546 MHz. 5 V to 12 V
    # (1.0 * (1 + 110 / 10)), 10 uH: D = 0.5833, dI = 5 * 0.5833 /
    # (1.0546e6 * 10e-6) = 0.2766 A; Ipeak = 0.1383 + 0.5 / 0.4167 = 1.338 A,
    # under the 3.26 A minimum switch limit.
    cons = {"voltages": [{"net": "IN", "voltage": 5.0}],
            "power": [{"net": "OUT", "current_a": 0.5}]}
    bg = _rt_boost(tmp_path_factory, "rt20k")
    viols, recs, nj = cv.judge(bg, cons, TABLE)
    rec, = recs
    assert rec["vout_v"] == pytest.approx(12.0) and rec["vout_source"] == "divider"
    assert rec["fsw_hz"] == pytest.approx(2.21e10 / 20955, rel=1e-9)
    assert rec["fsw_source"].startswith("R3 20000 ohm on U9's RT pin: fsw = "
                                        "2.21e+10 / (R + 955) (TI SNVSBZ7")
    assert rec["ripple_a"] == pytest.approx(0.2766, abs=1e-3)
    assert rec["limits_row"] == "LM5158"
    # Planted: 4.7 k gives 2.21e10 / 5655 = 3.908 MHz, past the 2.2 MHz top.
    viols, recs, nj = cv.judge(_rt_boost(tmp_path_factory, "rt4k7", rt="4.7k"),
                               cons, TABLE)
    assert viols == [] and recs == []
    assert any("U9's RT resistor R3 4700 ohm gives 3908 kHz, outside the "
               "datasheet's 100-2200 kHz" in n for n in nj)
    # No resistor on RT, or one to a rail rather than ground: not judged.
    for nm, kw in (("rtnone", {"rt": ""}), ("rtrail", {"rt_to": "IN"})):
        viols, recs, nj = cv.judge(_rt_boost(tmp_path_factory, nm, **kw),
                                   cons, TABLE)
        assert viols == [] and recs == [], nm
        assert any("isn't one fitted resistor to ground" in n for n in nj), nm


VREF_ROWS = {"TLV61070ADBVR": 0.5, "SY7208DBC": 0.6, "SY8301ABC": 0.8,
             "SY7208BDBC": None, "SY7200AAAC": None}


def test_vref_rows_read_for_the_not_judged_converters():
    import check_ratings as cr
    rows = cr.load_vrefs()
    for mpn, want in VREF_ROWS.items():
        got = cr.find_vref([mpn], rows)
        if want is None:
            assert got is None, mpn
            continue
        vref, tol, src, verified = got
        assert vref == want and verified is True, mpn
        assert "sha256" in src and "p." in src, mpn


# #1459: a converter's input read across a net tie from the rail upstream.
def _chain(tmp_path_factory, name, up_in="+24V", tie=True, up_top="140k",
           extra=""):
    """U2 (LMR54406) bucks up_in to MID, 0.8 * (1 + 140 / 10) = 12 V by its
    divider R3 / R4; NT1 ties MID to VSUP, the input of the _fb_buck U1."""
    return _board(tmp_path_factory, name,
                  _rpart("U1", 10, [("VSUP", "VIN"), ("/SW", "SW"),
                                    ("GND", "GND"), ("/FB", "FB")],
                         "LMR54406FDBVR")
                  + _rpart("L1", 20, [("/SW", ""), ("OUT", "")], "10uH")
                  + _rpart("R1", 30, [("OUT", ""), ("/FB", "")], "31.6k")
                  + _rpart("R2", 40, [("/FB", ""), ("GND", "")], "10k")
                  + _rpart("U2", 50, [(up_in, "VIN"), ("/SW2", "SW"),
                                      ("GND", "GND"), ("/FB2", "FB")],
                           "LMR54406FDBVR")
                  + _rpart("L2", 60, [("/SW2", ""), ("MID", "")], "10uH")
                  + _rpart("R3", 70, [("MID", ""), ("/FB2", "")], up_top)
                  + _rpart("R4", 80, [("/FB2", ""), ("GND", "")], "10k")
                  + (_rpart("NT1", 90, [("MID", ""), ("VSUP", "")])
                     if tie else "") + extra)


def test_input_tied_to_an_upstream_divider_planted_and_quiet(tmp_path_factory):
    # Planted: 12 V to 3.328 V, 10 uH, 1.1 MHz: dI = 8.672 * 3.328 / (12 *
    # 1.1e6 * 10e-6) = 0.2186 A; 0.85 - 0.1093 = 0.7407 A allowed, under 0.8.
    bg = _chain(tmp_path_factory, "tieover")
    viols, recs, _ = cv.judge(bg, _fb_cons(vin=None, iout=0.8), TABLE)
    hit, = viols
    assert hit["kind"] == "converter_overload" and hit["severity"] == "error"
    assert hit["iout_max_a"] == pytest.approx(0.7407, abs=1e-3)
    assert hit["voltage_basis"] == {"vin": "divider", "vout": "divider"}
    assert ("Vin 12 V on VSUP inferred from U2's divider R3 140k / R4 10k"
            in hit["msg"])
    assert "carried from MID across NT1" in hit["msg"]
    rec = next(r for r in recs if r["ic"] == "U1")
    inf = rec["vin_inferred"]
    assert inf["ic"] == "U2" and inf["parts"] == ["R3", "R4"]
    assert inf["tied_from"] == "MID" and inf["ties"] == "NT1"
    # Quiet twin: the same chain at 0.5 A out.
    viols, recs, _ = cv.judge(bg, _fb_cons(vin=None, iout=0.5), TABLE)
    assert viols == []
    assert next(r for r in recs if r["ic"] == "U1")["vin_v"] == \
        pytest.approx(12.0, abs=1e-3)
    # Without the tie the input has no voltage, as before.
    bg = _chain(tmp_path_factory, "tienone", tie=False)
    viols, recs, nj = cv.judge(bg, _fb_cons(vin=None, iout=0.8), TABLE)
    assert viols == [] and not any(r["ic"] == "U1" for r in recs)
    assert any("VSUP has no voltage" in n for n in nj)


def test_input_tied_to_a_name_only_rail_is_a_warning(tmp_path_factory):
    # +12V is read from its name only, so the overload is a warning.
    bg = _board(
        tmp_path_factory, "tiename",
        _rpart("U1", 10, [("VSUP", "VIN"), ("/SW", "SW"), ("GND", "GND"),
                          ("/FB", "FB")], "LMR54406FDBVR")
        + _rpart("L1", 20, [("/SW", ""), ("OUT", "")], "10uH")
        + _rpart("R1", 30, [("OUT", ""), ("/FB", "")], "31.6k")
        + _rpart("R2", 40, [("/FB", ""), ("GND", "")], "10k")
        + _rpart("NT1", 50, [("+12V", ""), ("VSUP", "")]))
    hit, = cv.judge(bg, _fb_cons(vin=None, iout=0.8), TABLE)[0]
    assert hit["kind"] == "converter_overload" and hit["severity"] == "warning"
    assert hit["voltage_basis"] == {"vin": "net name", "vout": "divider"}
    assert ("read from the net name +12V only, carried from +12V across NT1"
            in hit["msg"])
    assert "it rests on VSUP read from the net name only" in hit["msg"]


def test_tied_rails_that_disagree_are_not_judged(tmp_path_factory):
    # NT1 ties VSUP to +12V and NT2 to +5V: two names, no voltage.
    bg = _board(
        tmp_path_factory, "tienames",
        _rpart("U1", 10, [("VSUP", "VIN"), ("/SW", "SW"), ("GND", "GND"),
                          ("/FB", "FB")], "LMR54406FDBVR")
        + _rpart("L1", 20, [("/SW", ""), ("OUT", "")], "10uH")
        + _rpart("R1", 30, [("OUT", ""), ("/FB", "")], "31.6k")
        + _rpart("R2", 40, [("/FB", ""), ("GND", "")], "10k")
        + _rpart("NT1", 50, [("+12V", ""), ("VSUP", "")])
        + _rpart("NT2", 60, [("+5V", ""), ("VSUP", "")]))
    volts, basis, conflicts = cv.rail_volts(bg, _fb_cons(vin=None))
    assert "VSUP" not in volts
    assert conflicts["VSUP"] == (
        "VSUP is tied to nets that disagree: +12V 12 V (net name, across "
        "NT1), +5V 5 V (net name, across NT2), so its voltage is unknown")
    viols, recs, nj = cv.judge(bg, _fb_cons(vin=None, iout=0.8), TABLE)
    assert viols == [] and recs == []
    assert any("VSUP is tied to nets that disagree" in n for n in nj)
    # MID is 12 V by U2's divider, but NT2 also ties VSUP to +5V, whose name
    # then clashes with that divider: VSUP gets no voltage either.
    bg = _chain(tmp_path_factory, "tieclash",
                extra=_rpart("NT2", 100, [("+5V", ""), ("VSUP", "")]))
    volts, basis, conflicts = cv.rail_volts(bg, _fb_cons(vin=None))
    assert "VSUP" not in volts and volts["MID"] == pytest.approx(12.0)
    assert conflicts["VSUP"].startswith(
        "VSUP is tied across NT2 to +5V, whose voltage is unknown: +5V's "
        "name says 5 V but U2's divider R3 140k / R4 10k")
    viols, recs, nj = cv.judge(bg, _fb_cons(vin=None, iout=0.8), TABLE)
    assert viols == [] and not any(r["ic"] == "U1" for r in recs)


# -- what needs no load current (#1497) --------------------------------------

def _mpn_board(tmp_path_factory, name, body, ref, mpn, prop="MPN"):
    """`body` with a part number property, `prop`, on `ref`."""
    tag = f'(property "Reference" "{ref}" (at 0 0 0))\n'
    assert tag in body
    return _board(tmp_path_factory, name, body.replace(
        tag, tag + f'    (property "{prop}" "{mpn}" (at 0 0 0))\n'))


def _lm5158_body(rt="20k"):
    body = (_rpart("U9", 10, [("IN", "VIN"), ("/SW", "SW"), ("/FB", "FB"),
                              ("/RT", "RT"), ("GND", "AGND")], "LM5158DPRR")
            + _rpart("L9", 20, [("IN", ""), ("/SW", "")], "10uH")
            + _rpart("D9", 30, [("/SW", ""), ("OUT", "")])
            + _rpart("R1", 40, [("OUT", ""), ("/FB", "")], "110k")
            + _rpart("R2", 45, [("/FB", ""), ("GND", "")], "10k")
            + _rpart("R3", 50, [("/RT", ""), ("GND", "")], rt))
    return body


def test_isat_from_the_inductor_mpn_with_no_load(tmp_path_factory):
    # No current_a anywhere. Würth 7447714220 (Isat 3.6 A typ, |dL/L| < 10 %)
    # on an LM5158 (switch limit 3.26 / 3.75 / 4.24 A): under the typical
    # limit a short drives it to, a warning. 7447714150 (4.1 A) is the twin.
    cons = {"voltages": [{"net": "IN", "voltage": 5.0}]}
    bg = _mpn_board(tmp_path_factory, "we220", _lm5158_body(), "L9",
                    "7447714220")
    viols, recs, nj = cv.judge(bg, cons, TABLE)
    hit, = _kinds(viols, "converter_isat_below_limit")
    assert hit["severity"] == "warning" and hit["isat_a"] == 3.6
    assert hit["limit_a"] == 3.75 and "7447714220" in hit["msg"]
    # the limit is said once, and the divider's Vout note every finding
    # carries is kept (a local once shadowed it with the limit clause)
    assert hit["msg"].count("typical peak limit") == 1
    assert "; Vout " in hit["msg"] and " on OUT " in hit["msg"]
    rec, = recs
    assert rec["isat_a"] == 3.6 and "inductor_ratings.yaml" in rec["isat_source"]
    # the load the switch allows, with none stated: (3.26 - 0.2766 / 2) *
    # (1 - 0.5833) = 1.3007 A, and the not_judged line names it
    assert rec["iout_max_a"] == pytest.approx(1.3007, abs=1e-3)
    assert any("no power entry current_a, so the full-load checks can't run"
               in n and "allows up to 1.3 A" in n for n in nj)
    assert not any("states no saturation current" in n for n in nj)
    bg = _mpn_board(tmp_path_factory, "we150", _lm5158_body(), "L9",
                    "7447714150")
    viols, recs, nj = cv.judge(bg, cons, TABLE)
    assert viols == [] and recs[0]["isat_a"] == 4.1


def test_isat_from_an_lcsc_number_alone(tmp_path_factory):
    # Our boards name an inductor by its LCSC number, with no MPN: C602028 is
    # cjiang's FHD4020S-1R0MT, Isat 8.70 A max. C6020281 is another part.
    cons = {"voltages": [{"net": "IN", "voltage": 5.0}]}
    for name, num, isat in (("lcsc", "C602028", 8.7),
                            ("lcscx", "C6020281", None)):
        bg = _mpn_board(tmp_path_factory, name, _lm5158_body(), "L9", num,
                        "LCSC Part")
        _, (rec,), nj = cv.judge(bg, cons, TABLE)
        assert rec.get("isat_a") == isat
        assert any("states no saturation current" in n for n in nj) == (
            isat is None)


def test_each_inductor_row_matches_the_part_it_names():
    # one row per part: a second match would take the lower Isat of the two
    rows = cv.load_inductors()
    for r in rows:
        assert r["source"].strip() and r["isat_condition"], r["mpn"]
        words = re.findall(r"[\w.=/-]+", r["mpn"])
        assert any(r["rx"].match(w) for w in words), r["mpn"]
        others = [o["mpn"] for o in rows if o is not r
                  and any(o["rx"].match(w) for w in words)]
        assert not others, (r["mpn"], others)


def test_no_isat_anywhere_is_named(tmp_path_factory):
    viols, recs, nj = cv.judge(_buck(tmp_path_factory, "noisat"),
                               _cons(iout=None), TABLE)
    assert viols == [] and "isat_a" not in recs[0]
    assert any("L1 states no saturation current" in n for n in nj)


def test_unverified_inductor_row_holds_only_the_isat_findings(tmp_path_factory):
    # A distributor-only Isat (verified: false) below the AP63203's 2.8 A
    # typical: that warning goes to not_judged; the overload, which needs no
    # Isat, is still a violation.
    rows = cv.load_inductors() + [{"match": "^TESTL2A", "mpn": "test 2 A",
                                   "isat_a": 2.0, "verified": False,
                                   "rx": re.compile("^TESTL2A")}]
    bg = _mpn_board(tmp_path_factory, "unvl",
                    _rpart("U1", 10, [("IN", "VIN"), ("/SW", "SW"),
                                      ("GND", "GND"), ("OUT", "FB")],
                           "AP63203WU")
                    + _rpart("L1", 20, [("/SW", ""), ("OUT", "")], "4.7uH"),
                    "L1", "TESTL2A-01")
    viols, recs, nj = cv.judge(bg, _cons(iout=2.5, vin_max_v=5.5), TABLE, rows)
    assert [v["kind"] for v in viols] == ["converter_overload"]
    assert any("Isat 2 A" in n and "[unverified: test 2 A]" in n for n in nj)
    rec, = recs
    assert rec["status"] == "fail" and "(unverified)" in rec["isat_source"]


def test_ripple_over_isat_at_no_load_and_quiet_twin(tmp_path_factory):
    # 5 V to 3.3 V, 4.7 uH, 1.1 MHz; at vin_max 5.5 V dI = 2.2 * 3.3 /
    # (5.5 * 1.1e6 * 4.7e-6) = 0.2553 A, half 0.1277 A over a 0.1 A Isat.
    bg = _buck(tmp_path_factory, "ripisat")
    viols, recs, nj = cv.judge(bg, _cons(iout=None, inductor_isat_a=0.1,
                                         vin_max_v=5.5), TABLE)
    hit, = _kinds(viols, "converter_ripple_over_isat")
    assert hit["severity"] == "error" and "at 5.5 V in" in hit["msg"]
    assert hit["ripple_peak_a"] == pytest.approx(0.1277, abs=1e-3)
    assert recs[0]["ripple_max_a"] == pytest.approx(0.2553, abs=1e-3)
    # the output cap's RMS ripple, dI / sqrt(12), is recorded
    assert recs[0]["cout_ripple_rms_a"] == pytest.approx(0.2553 / 12 ** 0.5,
                                                         abs=1e-4)
    viols, _, _ = cv.judge(bg, _cons(iout=None, inductor_isat_a=0.2,
                                     vin_max_v=5.5), TABLE)
    assert not _kinds(viols, "converter_ripple_over_isat")


def test_no_headroom_when_ripple_alone_hits_the_limit(tmp_path_factory):
    # 0.2 uH: at 5.5 V in dI = 2.2 * 3.3 / (5.5 * 1.1e6 * 0.2e-6) = 6.0 A, half
    # 3.0 A, over the AP63203's 2.5 A minimum peak limit, with no load stated.
    bg = _buck(tmp_path_factory, "nohead", henries="0.2uH")
    viols, recs, _ = cv.judge(bg, _cons(iout=None, vin_max_v=5.5), TABLE)
    hit, = _kinds(viols, "converter_no_headroom")
    assert hit["severity"] == "error" and hit["limit_a"] == 2.5
    assert hit["ripple_peak_a"] == pytest.approx(3.0, abs=1e-3)
    assert "at 5.5 V in" in hit["msg"]
    assert recs[0]["iout_max_a"] == 0.0
    viols, recs, _ = cv.judge(_buck(tmp_path_factory, "head"),
                              _cons(iout=None, vin_max_v=5.5), TABLE)
    assert viols == [] and recs[0]["iout_max_a"] == pytest.approx(2.3915,
                                                                  abs=1e-3)


# -- Murata DFE322520F / DFE322520FD rows (#1532) ----------------------------

def _dfe_board(tmp_path_factory, name, ic, mpn):
    return _mpn_board(tmp_path_factory, name,
                      _rpart("U1", 10, [("IN", "VIN"), ("/SW", "SW"),
                                        ("GND", "GND"), ("OUT", "FB")], ic)
                      + _rpart("L1", 20, [("/SW", ""), ("OUT", "")], "2.2uH"),
                      "L1", mpn)


def test_murata_dfe322520_rows_split_f_from_fd(tmp_path_factory):
    # The consumer F part is Isat 4.4 A, the automotive FD 5.0 A (both
    # "max." in Murata's spec sheets). On a buck whose typical peak limit is
    # 4.7 A (a test row with the AP63203's other values), the F warns and
    # the FD is quiet; '^DFE322520F-' must not catch the FD.
    rows = TABLE + [dict(r, match="^TESTBUCK47", mpn="test 4.7 A",
                         peak_limit_a={"min": 4.0, "typ": 4.7, "max": 5.4},
                         rx=re.compile("^TESTBUCK47"))
                    for r in TABLE if r["match"] == "^AP6320[0135]"]
    cons = _cons(iout=1.0, vin_max_v=5.5, fsw_khz=1100)  # no fsw row
    bg = _dfe_board(tmp_path_factory, "dfef", "TESTBUCK47", "DFE322520F-2R2M=P2")
    viols, recs, _ = cv.judge(bg, cons, rows)
    hit, = _kinds(viols, "converter_isat_below_limit")
    assert hit["isat_a"] == 4.4 and hit["limit_a"] == 4.7
    assert "DFE322520F-2R2M" in recs[0]["isat_source"]
    bg = _dfe_board(tmp_path_factory, "dfefd", "TESTBUCK47",
                    "DFE322520FD-2R2M=P2")
    viols, recs, _ = cv.judge(bg, cons, rows)
    assert viols == [] and recs[0]["isat_a"] == 5.0
    # the board these rows came for: a TLV62569DBV (peak limit 3.0 A min)
    # now has an Isat to judge, and clears it
    bg = _dfe_board(tmp_path_factory, "dfetlv", "TLV62569DBV",
                    "DFE322520FD-2R2M=P2")
    viols, recs, nj = cv.judge(bg, _cons(iout=None, vin_max_v=5.5), TABLE)
    assert not _kinds(viols, "converter_isat_below_limit")
    assert recs[0]["isat_a"] == 5.0
    assert not any("states no saturation current" in n for n in nj)


def _chip(ref, x, nets, value, lib, dnp=False):
    attr = "    (attr smd dnp)\n" if dnp else ""
    body = "".join(
        f'    (pad "{i}" smd rect (at {i - 1} 0) (size 0.5 1) (layers "F.Cu") '
        f'(net "{net}"))\n' for i, net in enumerate(nets, 1))
    return (f'  (footprint "{lib}" (at {x} 8)\n    (layer "F.Cu")\n{attr}'
            f'    (property "Reference" "{ref}" (at 0 0 0))\n'
            f'    (property "Value" "{value}" (at 0 0 0))\n{body}  )\n')


R0603 = "Resistor_SMD:R_0603_1608Metric"
C0603 = "Capacitor_SMD:C_0603_1608Metric"


def _snub_buck(tmp_path_factory, name, cval="1nF", c_first=False, dnp=False):
    """_buck's U1/L1 plus an RC snubber /SW-R5-SN-C5-GND (or C first) and a
    bootstrap cap C9 from /SW to U1's BST pin, which is no snubber."""
    a, b = (("C5", C0603, cval), ("R5", R0603, "4.7")) if c_first else \
        (("R5", R0603, "4.7"), ("C5", C0603, cval))
    return _board(tmp_path_factory, name,
                  _rpart("U1", 10, [("IN", "VIN"), ("/SW", "SW"),
                                    ("GND", "GND"), ("OUT", "FB"),
                                    ("BST", "BST")], "AP63203WU")
                  + _rpart("L1", 20, [("/SW", ""), ("OUT", "")], "4.7uH")
                  + _chip(a[0], 30, ["/SW", "SN"], a[2], a[1], dnp=dnp)
                  + _chip(b[0], 35, ["SN", "GND"], b[2], b[1])
                  + _chip("C9", 40, ["/SW", "BST"], "100nF", C0603))


def test_snubber_r_over_its_rating_is_an_error(tmp_path_factory):
    # 1 nF swung 0 to 24 V at 1.1 MHz: P = 1e-9 * 24^2 * 1.1e6 = 0.634 W in
    # an 0603 (0.1 W at 70 C); the bootstrap cap C9 is not a snubber
    bg = _snub_buck(tmp_path_factory, "snub")
    viols, recs, _ = cv.judge(bg, _cons(vin=12, iout=None, vin_max_v=24),
                              TABLE)
    hit, = _kinds(viols, "converter_snubber_overpower")
    assert hit["severity"] == "error" and hit["refs"] == ["C5", "L1", "R5"]
    assert hit["p_w"] == pytest.approx(0.6336, abs=1e-4)
    assert hit["allowed_w"] == 0.1 and hit["swing_v"] == 24
    assert "constraints state no ambient_c" in hit["msg"]
    snub, = recs[0]["snubbers"]
    assert snub["r"] == "R5" and snub["c"] == "C5" and snub["to"] == "GND"
    assert recs[0]["status"] == "fail"
    # C first, and the C marked DNP: still judged, and the DNP is named
    bg = _snub_buck(tmp_path_factory, "snubdnp", c_first=True, dnp=True)
    viols, _, _ = cv.judge(bg, _cons(vin=12, iout=None, vin_max_v=24), TABLE)
    hit, = _kinds(viols, "converter_snubber_overpower")
    assert "C5 marked DNP" in hit["msg"]


def test_snubber_within_rating_passes_until_the_ambient_derates_it(
        tmp_path_factory):
    # 1 nF at 5.5 V, 1.1 MHz: 33.3 mW, under 0.1 W at 25 C; at 130 C the
    # 0603 keeps (155 - 130) / 85 = 29 % of it, 29.4 mW
    bg = _snub_buck(tmp_path_factory, "snubok")
    viols, recs, _ = cv.judge(bg, _cons(iout=None, vin_max_v=5.5), TABLE)
    assert not _kinds(viols, "converter_snubber_overpower")
    assert recs[0]["snubbers"][0]["p_w"] == pytest.approx(0.0333, abs=1e-4)
    hot = dict(_cons(iout=None, vin_max_v=5.5), ambient_c=130)
    viols, _, _ = cv.judge(bg, hot, TABLE)
    hit, = _kinds(viols, "converter_snubber_overpower")
    assert hit["allowed_w"] == pytest.approx(0.0294, abs=1e-4)
    assert "130 C ambient" in hit["msg"]
    # a C value that can't be read is not judged, and says so
    bg = _snub_buck(tmp_path_factory, "snubnoval", cval="DNP")
    viols, _, nj = cv.judge(bg, _cons(iout=None, vin_max_v=5.5), TABLE)
    assert not _kinds(viols, "converter_snubber_overpower")
    assert any("C5's value can't be read" in n for n in nj)


C1210 = "Capacitor_SMD:C_1210_3225Metric"


def _cout_buck(tmp_path_factory, name, caps, out="OUT", ic="LMR33630BDDA"):
    """An LMR33630B (1.4 MHz) bucks IN to `out` through L1; `caps` are
    (ref, value, dnp) capacitors from `out` to GND."""
    return _board(tmp_path_factory, name,
                  _rpart("U1", 10, [("IN", "VIN"), ("/SW", "SW"),
                                    ("GND", "GND"), (out, "FB")], ic)
                  + _rpart("L1", 20, [("/SW", ""), (out, "")], "4.7uH")
                  + "".join(_chip(ref, 30 + 5 * i, [out, "GND"], val, C1210,
                                  dnp=dnp)
                            for i, (ref, val, dnp) in enumerate(caps)))


def _cout_cons(vout=5):
    return _cons(vin=12, vout=vout, iout=1.0, inductor_isat_a=4.0,
                 vin_max_v=13)


def test_cout_below_the_datasheet_table_row_is_an_error(tmp_path_factory):
    # SNVSAN3F p. 20 Table 9-2: 1400 kHz, 5 V wants 2 x 22 uF rated; one
    # 22 uF fitted and the second DNP leaves 22 uF
    bg = _cout_buck(tmp_path_factory, "coutlow",
                    [("C1", "22uF", False), ("C2", "22uF", True),
                     ("C3", "100nF", False)])
    viols, recs, nj = cv.judge(bg, _cout_cons(), TABLE)
    hit, = _kinds(viols, "converter_cout_low")
    assert hit["severity"] == "error" and hit["net"] == "OUT"
    assert hit["cout_f"] == pytest.approx(22.1e-6)
    assert hit["need_f"] == pytest.approx(44e-6)
    assert "2 x 22 uF = 44 uF" in hit["msg"] and "Table 9-2" in hit["msg"]
    assert "C2 marked DNP, not counted" in hit["msg"]
    assert recs[0]["cout"]["caps"] == ["C1", "C3"]
    assert recs[0]["status"] == "fail" and nj == []
    # the quiet twin: both 22 uF fitted
    bg = _cout_buck(tmp_path_factory, "coutok",
                    [("C1", "22uF", False), ("C2", "22uF", False)])
    viols, recs, nj = cv.judge(bg, _cout_cons(), TABLE)
    assert viols == [] and nj == [] and recs[0]["status"] == "checked"
    assert recs[0]["cout"]["rated_f"] == pytest.approx(44e-6)


def test_cout_with_no_table_row_near_the_board_is_not_judged(
        tmp_path_factory):
    # 1.8 V out is no row of Table 9-2: said, with the rows it has
    bg = _cout_buck(tmp_path_factory, "coutoff", [("C1", "22uF", False)])
    viols, _, nj = cv.judge(bg, _cout_cons(vout=1.8), TABLE)
    assert not _kinds(viols, "converter_cout_low")
    assert any("has no row within 10% of 1400 kHz and 5% of 1.8 V" in n
               and "1400 kHz 5 V" in n for n in nj)
    # a value that can't be read is not judged either
    bg = _cout_buck(tmp_path_factory, "coutunread",
                    [("C1", "22uF", False), ("C2", "X7R", False)])
    viols, _, nj = cv.judge(bg, _cout_cons(), TABLE)
    assert not _kinds(viols, "converter_cout_low")
    assert any("C2 on OUT: value can't be read" in n for n in nj)
    # an IC with no row is recorded only, and an unverified row holds it
    bg = _cout_buck(tmp_path_factory, "coutnorow", [], ic="AP63203WU")
    viols, recs, _ = cv.judge(bg, _cout_cons(), TABLE)
    assert recs[0]["cout"].startswith("not judged: no row")
    bg = _cout_buck(tmp_path_factory, "coutunv", [("C1", "22uF", False)])
    rows = [dict(r, verified=False) for r in cv.load_cout()]
    viols, _, nj = cv.judge(bg, _cout_cons(), TABLE, couts=rows)
    assert not _kinds(viols, "converter_cout_low")
    assert any("Table 9-2" in n and "[unverified: LMR33630]" in n for n in nj)


def test_cout_rows_are_verified_and_cite_a_hashed_datasheet():
    for r in cv.load_cout():
        assert r["verified"] is True and re.search(r"[0-9a-f]{64}", r["source"])
        assert r["rows"] and all(p["cout"]["count"] > 0 for p in r["rows"])


# A constant on-time buck regulates on the ripple at FB (#1584 item 3):
# TI SNVS783K p. 10 asks for at least 25 mV there on the LM5017, set by
# VOUT = 1.225 V x (RFB2 + RFB1) / RFB1. 48 V to 12 V, 47 uH at 500 kHz:
# dI = 36 x 12 / (48 x 500e3 x 47e-6) = 0.383 A. R1 88.7k / R2 10k is
# Vout/Vfb 9.87, 9.69 at the 1 % band's low end.
def _cot_buck(tmp_path_factory, name, parts, ic="LM5017MRX"):
    """U1 bucks IN to OUT through L1, R1/R2 from OUT to /FB to GND; `parts`
    are (ref, [nets], value, lib) chips added to it. R9 from RON to IN sets
    the LM5017's 500 kHz: 12 V / (9e-11 x 267 kohm), SNVS783K eq. 1."""
    return _board(tmp_path_factory, name,
                  _rpart("U1", 10, [("IN", "VIN"), ("/SW", "SW"),
                                    ("GND", "GND"), ("/FB", "FB"),
                                    ("/RON", "RON")], ic)
                  + _rpart("L1", 15, [("/SW", ""), ("OUT", "")], "47uH")
                  + _chip("R9", 18, ["/RON", "IN"], "267k", R0603)
                  + _chip("R1", 20, ["OUT", "/FB"], "88.7k", R0603)
                  + _chip("R2", 24, ["/FB", "GND"], "10k", R0603)
                  + "".join(_chip(ref, 30 + 5 * i, nets, val, lib)
                            for i, (ref, nets, val, lib) in enumerate(parts)))


def _cot_cons(**extra):
    c = _cons(vin=48, vout=12, iout=0.3, fsw_khz=500, inductor_isat_a=2.0,
              vin_max_v=48)
    c.update(extra)
    return c


CER = [("C1", ["OUT", "GND"], "10uF", C1210),
       ("C2", ["OUT", "GND"], "10uF", C1210)]


def test_cot_fb_ripple_below_the_datasheet_minimum_is_an_error(
        tmp_path_factory):
    # two 10 uF ceramics at their 6 mOhm class default: 3 mOhm, so
    # 0.383 x 0.003 / 9.694 = 0.119 mV at FB, far below 25 mV
    bg = _cot_buck(tmp_path_factory, "cotlow", CER)
    viols, recs, nj = cv.judge(bg, _cot_cons(), TABLE)
    hit, = _kinds(viols, "converter_fb_ripple_low")
    assert hit["severity"] == "error" and hit["net"] == "/FB"
    assert hit["need_mv"] == 25 and hit["esr_ohm"] == pytest.approx(0.003)
    assert hit["ripple_mv"] == pytest.approx(0.383 * 0.003 / 9.694 * 1e3,
                                             rel=0.01)
    assert "ceramic class default" in hit["msg"]
    assert "no injection network" in hit["msg"]
    assert recs[0]["status"] == "fail"
    assert not any("ripple" in n and "FB" in n for n in nj)
    # Type 1 (SNVS783K Table 7-1): R3 1 ohm in series with the one 10 uF,
    # over 25 mV / 0.383 A x 9.8 = 0.64 ohm; 0.383 x 1.006 / 9.694 = 39.7 mV
    bg = _cot_buck(tmp_path_factory, "cotesr",
                   [("R3", ["OUT", "ESR"], "1", R0603),
                    ("C1", ["ESR", "GND"], "10uF", C1210)])
    viols, recs, _ = cv.judge(bg, _cot_cons(), TABLE)
    assert not _kinds(viols, "converter_fb_ripple_low")
    assert recs[0]["fb_ripple"]["ripple_mv"] == pytest.approx(39.7, abs=0.3)
    # a ceramic straight across it as well shunts that ripple away
    bg = _cot_buck(tmp_path_factory, "cotshunt",
                   [("R3", ["OUT", "ESR"], "1", R0603),
                    ("C1", ["ESR", "GND"], "10uF", C1210),
                    ("C2", ["OUT", "GND"], "10uF", C1210)])
    viols, _, _ = cv.judge(bg, _cot_cons(), TABLE)
    assert _kinds(viols, "converter_fb_ripple_low")


def test_cot_fb_ripple_with_injection_or_no_row_is_not_an_error(
        tmp_path_factory):
    # Type 2: C3 across R1 feeds the output ripple straight to FB: recorded
    bg = _cot_buck(tmp_path_factory, "cotcac",
                   CER + [("C3", ["OUT", "/FB"], "1nF", C0603)])
    viols, recs, _ = cv.judge(bg, _cot_cons(), TABLE)
    assert not _kinds(viols, "converter_fb_ripple_low")
    assert recs[0]["fb_ripple"]["injection"] == ["C3"]
    # a declared ESR is used over the class default: 2 x 1 ohm = 0.5 ohm,
    # 0.383 x 0.5 / 9.694 = 19.8 mV, still below 25 mV
    caps = {"C1": {"esr_ohm": 1.0}, "C2": {"esr_ohm": 1.0}}
    bg = _cot_buck(tmp_path_factory, "cotdecl", CER)
    viols, _, _ = cv.judge(bg, _cot_cons(ldo_caps=caps), TABLE)
    hit, = _kinds(viols, "converter_fb_ripple_low")
    assert hit["esr_ohm"] == pytest.approx(0.5)
    assert "constraints ldo_caps" in hit["msg"]
    # an electrolytic with no stated ESR is not judged, and says so
    bg = _cot_buck(tmp_path_factory, "cotelec",
                   [("C1", ["OUT", "GND"], "100uF electrolytic", C1210)])
    viols, _, nj = cv.judge(bg, _cot_cons(), TABLE)
    assert not _kinds(viols, "converter_fb_ripple_low")
    assert any("C1's ESR isn't stated" in n and "25 mV" in n for n in nj)
    # an unverified row holds the finding
    rows = [dict(r, verified=False) if r["mpn"] == "LM5017" else r
            for r in TABLE]
    bg = _cot_buck(tmp_path_factory, "cotunv", CER)
    viols, _, nj = cv.judge(bg, _cot_cons(), rows)
    assert not _kinds(viols, "converter_fb_ripple_low")
    assert any("reaches FB" in n and "[unverified: LM5017]" in n for n in nj)
    # a peak-current-mode part (no control: cot) is not judged for it
    bg = _cot_buck(tmp_path_factory, "cotpcm", CER, ic="LMR54406FDBVR")
    viols, recs, _ = cv.judge(bg, _cot_cons(fsw_khz=1100), TABLE)
    assert not _kinds(viols, "converter_fb_ripple_low")
    assert "fb_ripple" not in recs[0]


@pytest.mark.parametrize("prop, number, isat", [
    ("LCSC", "C83472", 1.3), ("MPN", "SWPA4030S220MT", 1.3),
    ("LCSC", "C5298292", 12.3), ("MPN", "FAUL1050-6R8MT", 12.3),
    ("LCSC", "C2849539", 3.0), ("MPN", "PNLS6045-220M", 3.0),
    ("LCSC", "C834721", None), ("MPN", "SWPA4030S221MT", None)])
def test_isat_from_an_order_number(tmp_path_factory, prop, number, isat):
    # PCB-0018-A L201, PCB-0008-B L1 and PCB-0007-A L101 carry only an LCSC
    # number. One digit more, or the 220 uH part, is another inductor.
    bg = _mpn_board(tmp_path_factory, f"order_{number}", _lm5158_body(), "L9",
                    number, prop)
    _v, (rec,), nj = cv.judge(
        bg, {"voltages": [{"net": "IN", "voltage": 5.0}]}, TABLE)
    assert rec.get("isat_a") == isat
    assert any("states no saturation current" in n for n in nj) == (isat is None)


def test_cot_rows_state_their_fb_ripple_minimum():
    cot = [r for r in TABLE if r.get("control") == "cot"]
    assert cot and all(r.get("fb_ripple_min_mv") and r["verified"] is True
                       for r in cot)
    assert all(r.get("control") in (None, "cot") for r in TABLE)

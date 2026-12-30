"""parts_list_check: a parts list is judged on what JLC can sell and on each
part's pitch against its footprint, before a person is shown it. The rows are
the three a live run got wrong on 2026-12-27; the records are cut from JLC's
answers of 2026-12-30."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import parts_list_check as plc  # noqa: E402
import stocklib  # noqa: E402


def rec(model, listed, can_sell, package, describe="", sale="1",
        kind="ICs"):
    return dict(componentModelEn=model, componentLibraryType="expand",
                stockCount=listed, canPresaleNumber=can_sell,
                isBuyComponent=sale, minPurchaseNum=1, lossNumber=0,
                leastPatchNumber=0, describe=describe, componentTypeEn=kind,
                componentSpecificationEn=package,
                componentPrices=[{"startNumber": 1, "productPrice": 0.5}])


JLC = {
    "C2864392": rec("TVS3301DRBR", 1243, -46, "SON-8(3x3)",
                    kind="Surge Protection Devices (SPDs)"),
    "C3293144": rec("DSHP04TSGER", 60797, 57611, "SMD,P=1.27mm",
                    kind="DIP Switches"),
    "C3293141": rec("DSHP01TSGER", 35191, 34398, "SMD", kind="DIP Switches"),
    "C2671345": rec("THVD1410DR", 8624, 8538, "SOIC-8"),
    "C84681": rec("CH340C", 500, 500, "SOP-16", sale="0"),
    "C7": rec("BIGBGA-1", 3, 3, "BGA-256"),
}
FIRST = """Refs,MPN,Maker,Package,JLC code,JLC stock,Qty for 5
D4 D8 D9 D10,TVS3301DRBR,Texas Instruments,VSON-8 3x3,C2864392,1243,20
SW1,DSHP04TSGER,kangshen,SMD 1.27 mm,C3293144,61296,5
SW2,DSHP01TSGER,kangshen,SMD 1.27 mm,C3293141,35951,5
U3,THVD1410DR,Texas Instruments,SOIC-8,C2671345,8694,5
"""
FINAL = """Comment,Designator,Footprint,LCSC Part #
DNP TVS3301DRBR (hand fit),"D4,D8,D9,D10",VSON-8_L3.0-W3.0-P0.65-BL-EP,
DSHP04TSGER,SW1,SW-SMD_8P-L6.7-W5.4-P1.27-LS8.4,C3293144
DSHP01TSGER,SW2,SW-SMD_DSHP01TSGER,C3293141
THVD1410DR,U3,SOIC-8_3.9x4.9mm_P1.27mm,C2671345
"""
SW_254 = "Button_Switch_SMD:SW_DIP_SPSTx0{n}_Slide_W8.61mm_P2.54mm_LowProfile"
FP_FIRST = {"D4": "aiee:VSON-8_L3.0-W3.0-P0.65-BL-EP",
            "SW1": SW_254.format(n=4), "SW2": SW_254.format(n=1),
            "U3": "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm"}
FP_FINAL = {"D4": "aiee:VSON-8_L3.0-W3.0-P0.65-BL-EP",
            "SW1": "aiee:SW-SMD_8P-L6.7-W5.4-P1.27-LS8.4",
            "SW2": "aiee:SW-SMD_DSHP01TSGER",
            "U3": "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm"}


def fetch(method, url, body=None):
    if method == "POST":
        key = (body or {}).get("keyword", "")
        rows = [dict(v, componentCode=k) for k, v in JLC.items()
                if k == key or v["componentModelEn"] == key]
        return {"code": 200, "data": {"componentPageInfo": {"list": rows}}}
    raise stocklib.SourceError("no LCSC page in this test")


def sch(fps: dict) -> str:
    syms = "".join(
        f'\t(symbol (lib_id "Device:X")\n'
        f'\t\t(property "Reference" "{ref}")\n'
        f'\t\t(property "Footprint" "{fp}")\n\t)\n' for ref, fp in fps.items())
    return f"(kicad_sch (version 20250114)\n{syms})\n"


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(stocklib, "http_fetch", fetch)
    monkeypatch.delenv("HWDE_STOCK_OFFLINE", raising=False)


def run(tmp_path, text, fps=None, capsys=None):
    lst = tmp_path / "list.csv"
    lst.write_text(text, encoding="utf-8")
    argv = [str(lst), "--boards", "5", "--json"]
    if fps is not None:
        s = tmp_path / "board.kicad_sch"
        s.write_text(sch(fps), encoding="utf-8")
        argv += ["--sch", str(s)]
    rc = plc.main(argv)
    return rc, json.loads(capsys.readouterr().out)


def kinds(rep):
    return {(f["kind"], " ".join(f["refs"])) for f in rep["findings"]}


def test_first_list_flags_the_part_jlc_cannot_sell_and_both_switches(
        tmp_path, live, capsys):
    rc, rep = run(tmp_path, FIRST, FP_FIRST, capsys)
    assert rc == 1 and rep["status"] == "fail"
    assert kinds(rep) == {("short", "D4 D8 D9 D10"),
                          ("pitch_mismatch", "SW1"),
                          ("pitch_mismatch", "SW2")}
    assert rep["rows"] == 4 and rep["can_buy"] == 3
    assert "do not say every part is in stock" in rep["text"]
    short = next(f for f in rep["findings"] if f["kind"] == "short")
    assert "The list says 1,243 in stock; JLC can sell -46" in short["why"]
    # the first thing to offer is fitting it by hand, and how
    assert short["offers"][0].startswith("leave it off the factory order")
    assert "hot air" in short["offers"][0]
    assert len(short["offers"]) == 3


def test_pitch_comes_from_the_list_when_jlc_names_none(tmp_path, live,
                                                       capsys):
    _, rep = run(tmp_path, FIRST, FP_FIRST, capsys)
    why = {f["refs"][0]: f["why"] for f in rep["findings"]
           if f["kind"] == "pitch_mismatch"}
    assert "JLC's record (SMD,P=1.27mm)" in why["SW1"]
    assert 'the list ("SMD 1.27 mm")' in why["SW2"]
    assert "2.54 mm apart" in why["SW2"]


def test_final_files_flag_nothing(tmp_path, live, capsys):
    rc, rep = run(tmp_path, FINAL, FP_FINAL, capsys)
    assert rc == 0 and rep["findings"] == []
    assert rep["left_off"] == [{"refs": ["D4", "D8", "D9", "D10"],
                                "comment": "DNP TVS3301DRBR (hand fit)"}]
    assert "JLC can sell every part on the list" in rep["text"]
    # SW2's footprint names no pitch: it is counted as not compared
    assert "SW2" in rep["pitch"]["no_pitch"]
    assert rep["pitch"]["compared"] == 2


def test_without_a_schematic_it_says_no_footprint_was_compared(
        tmp_path, live, capsys):
    rc, rep = run(tmp_path, FIRST, None, capsys)
    assert rc == 1 and kinds(rep) == {("short", "D4 D8 D9 D10")}
    assert rep["pitch"] is None
    assert "no schematic given" in rep["text"]


def test_a_code_less_row_that_is_not_left_off_is_flagged(tmp_path, live,
                                                         capsys):
    rc, rep = run(tmp_path, "Comment,Designator,Footprint,LCSC Part #\n"
                            "TVS3301DRBR,D4,VSON-8,\n", None, capsys)
    assert rc == 1 and kinds(rep) == {("stock_not_read", "D4")}
    assert rep["can_buy"] == 0


@pytest.mark.parametrize("package,ok,word", [
    ("SON-8(3x3)", True, "hot air"),
    ("SOIC-8", True, "soldering iron"),
    ("BGA-256", False, "ball grid"),
    ("WLCSP-6", False, "chip-scale"),
    ("0201", False, "too small"),
    ("0603", True, "soldering iron"),
    ("SMD", None, "datasheet"),
])
def test_hand_fit_goes_by_the_package(package, ok, word):
    hf = plc.hand_fit(package)
    assert hf["ok"] is ok and word in hf["how"]


def test_a_part_that_cannot_be_hand_soldered_is_not_offered_it(
        tmp_path, live, capsys):
    _, rep = run(tmp_path, "Refs,MPN,Package,JLC code\n"
                           "U1,BIGBGA-1,BGA-256,C7\n"
                           "U2,CH340C,SOP-16,C84681\n", None, capsys)
    by = {f["refs"][0]: f for f in rep["findings"]}
    assert by["U1"]["kind"] == "short"
    assert not any("by hand" in o for o in by["U1"]["offers"])
    assert by["U2"]["kind"] == "not_for_sale"
    assert "soldering iron" in by["U2"]["offers"][0]


def test_a_bare_mm_figure_is_a_pitch_only_when_it_is_a_usual_one():
    assert plc.part_pitch(None, "SMD 1.27 mm")[0] == 1.27
    assert plc.part_pitch(None, "SMD 3.3 mm")[0] is None
    assert plc.part_pitch(None, "SMD 5x3.5 mm")[0] is None
    assert plc.part_pitch({"package": "SMD,P=2.54mm"}, "SMD 1.27 mm")[0] \
        == 2.54


def test_sheets_named_by_the_root_are_read(tmp_path):
    (tmp_path / "io.kicad_sch").write_text(sch({"SW2": "x:SW_P2.54mm"}))
    root = tmp_path / "root.kicad_sch"
    root.write_text(sch({"SW1": "x:SW_P1.27mm"}).replace(
        "(kicad_sch", '(kicad_sch (sheet (property "Sheetfile" '
                      '"io.kicad_sch"))', 1))
    assert plc.sch_footprints([root]) == {"SW1": "x:SW_P1.27mm",
                                          "SW2": "x:SW_P2.54mm"}


def test_errors_exit_2(tmp_path, live, capsys, monkeypatch):
    bad = tmp_path / "l.csv"
    bad.write_text("Refs,MPN\nU1,X\n")
    assert plc.main([str(bad), "--boards", "5"]) == 2
    assert "no column with JLC's part code" in capsys.readouterr().out
    monkeypatch.setenv("HWDE_STOCK_OFFLINE", "1")
    assert plc.main([str(bad), "--boards", "5"]) == 2


def test_a_label_on_a_switch_is_not_read_as_a_value(tmp_path, live, capsys):
    # the final BOM of the live run names SW2 by what it does
    rc, rep = run(tmp_path, "Comment,Designator,Footprint,LCSC Part #\n"
                            "120R termination,SW2,SW-SMD_DSHP01TSGER,C3293141"
                            "\n", None, capsys)
    assert rc == 0 and rep["findings"] == [] and rep["can_buy"] == 1
    assert "name read as a label" in rep["stock"][0]["notes"][-1]


def test_a_label_does_not_hide_short_stock(tmp_path, live, capsys,
                                           monkeypatch):
    monkeypatch.setitem(JLC, "C3293141", dict(JLC["C3293141"],
                                              canPresaleNumber=2))
    rc, rep = run(tmp_path, "Comment,Designator,Footprint,LCSC Part #\n"
                            "120R termination,SW2,SW-SMD_DSHP01TSGER,C3293141"
                            "\n", None, capsys)
    assert rc == 1 and kinds(rep) == {("short", "SW2")}


def test_a_wrong_value_on_a_resistor_is_still_flagged(tmp_path, live, capsys,
                                                      monkeypatch):
    monkeypatch.setitem(JLC, "C22775", rec("0603WAF1000T5E", 9000, 9000,
                                           "0603", describe="100Ω 1% 0603",
                                           kind="Chip Resistor"))
    rc, rep = run(tmp_path, "Comment,Designator,Footprint,LCSC Part #\n"
                            "120R,R1,R_0603_1608Metric,C22775\n", None, capsys)
    assert rc == 1 and kinds(rep) == {("mismatch", "R1")}


def netfile(tmp_path, clamp):
    """J2 pin 1, U2 FORCE+ and a clamp D4 on one net; U2 SDO on another."""
    def comp(ref, value):
        return (f'(comp (ref "{ref}") (value "{value}") '
                f'(footprint "aiee:X") (fields))')

    def node(ref, pin, fn=""):
        f = f' (pinfunction "{fn}")' if fn else ""
        return f'(node (ref "{ref}") (pin "{pin}"){f} (pintype "passive"))'
    comps = [comp("J2", "RTD"), comp("U2", "MAX31865ATP+T")]
    nodes = [node("J2", "1"), node("U2", "5", "FORCE+_5")]
    if clamp:
        comps.append(comp("D4", clamp))
        nodes.append(node("D4", "1", "IO1_1"))
    p = tmp_path / "board.net"
    p.write_text(
        '(export (version "E") (components ' + " ".join(comps) + ") (nets "
        '(net (code "1") (name "/RTD_F+") ' + " ".join(nodes) + ") "
        '(net (code "2") (name "/SDO") '
        + node("U2", "14", "SDO_14") + ")))\n", encoding="utf-8")
    return p


def test_a_5v_clamp_on_a_45v_pin_is_flagged_at_a_24v_supply(tmp_path):
    found, info = plc.clamp_findings(netfile(tmp_path, "TPD4E05U06"), 24.0)
    assert [(f["kind"], f["refs"]) for f in found] == [
        ("clamp_under_supply", ["D4"])]
    assert "5.5 V" in found[0]["why"] and "45 V" in found[0]["why"]
    assert info["supply_v"] == 24.0 and info["judged"] == ["D4 on /RTD_F+"]
    # under the clamp's own standoff the supply can't go through it
    assert plc.clamp_findings(netfile(tmp_path, "TPD4E05U06"), 5.0)[0] == []


def test_a_33v_clamp_that_stays_under_the_pin_is_not_flagged(tmp_path):
    found, info = plc.clamp_findings(netfile(tmp_path, "TVS3301DRBR"), 30.0)
    assert found == [] and info["judged"] == ["D4 on /RTD_F+"]


def test_a_clamp_is_not_judged_without_the_supply(tmp_path):
    found, _ = plc.clamp_findings(netfile(tmp_path, "TPD4E05U06"), None)
    assert [f["kind"] for f in found] == ["clamp_not_judged"]
    assert "--supply-v" in found[0]["why"]


def test_a_clamp_that_lets_more_through_than_the_pin_takes(tmp_path):
    tab = tmp_path / "t.yaml"
    tab.write_text(
        "inputs:\n- match: '^MAX31865'\n  pins: '^FORCE'\n"
        "  protected_v: 45\nclamps:\n- match: '^BIGTVS'\n  vrwm: 48\n"
        "  vclamp_max: 77\n", encoding="utf-8")
    found, _ = plc.clamp_findings(netfile(tmp_path, "BIGTVS"), 24.0, tab)
    assert [f["kind"] for f in found] == ["clamp_over_pin"]


def test_no_clamp_or_an_unknown_part_is_nothing_to_judge(tmp_path):
    assert plc.clamp_findings(netfile(tmp_path, ""), 24.0) == (
        [], {"judged": [], "supply_v": 24.0})
    found, info = plc.clamp_findings(netfile(tmp_path, "SMAJ33CA"), 24.0)
    assert found == [] and info["judged"] == []


def test_the_supply_is_the_highest_voltage_in_the_constraints(tmp_path):
    c = tmp_path / "constraints.json"
    c.write_text(json.dumps({"voltages": [{"voltage": 3.3},
                                          {"voltage": 30}]}))
    assert plc.supply_from(c) == 30.0
    c.write_text("{}")
    assert plc.supply_from(c) is None


def test_the_clamp_finding_reaches_the_report(tmp_path, live, capsys):
    lst = tmp_path / "list.csv"
    lst.write_text(FINAL, encoding="utf-8")
    net = netfile(tmp_path, "TPD4E05U06")
    rc = plc.main([str(lst), "--boards", "5", "--json", "--netlist",
                   str(net), "--supply-v", "24"])
    rep = json.loads(capsys.readouterr().out)
    assert rc == 1 and ("clamp_under_supply", "D4") in kinds(rep)
    assert rep["clamps"]["judged"] == ["D4 on /RTD_F+"]

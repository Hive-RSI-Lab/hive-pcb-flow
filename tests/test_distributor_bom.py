"""DigiKey / Mouser BOMs beside the JLC fab files (distributor_bom.py, bom_cpl).

Hermetic: synthetic BOM-full rows, the distributors' injectable transport for
the keyed path, no network and no kicad-cli.
"""
from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import bom_cpl  # noqa: E402
import distributor_bom as db  # noqa: E402
import distributors  # noqa: E402

KEY_VARS = ("HWDE_DIGIKEY_CLIENT_ID", "HWDE_DIGIKEY_CLIENT_SECRET",
            "HWDE_DIGIKEY_SANDBOX", "HWDE_MOUSER_API_KEY")


def _row(comment, des, qty, mpn, lcsc, cls, fp="R0603"):
    return {"Comment": comment, "Designator": des, "Qty Per Board": str(qty),
            "Footprint": fp, "MPN": mpn, "LCSC": lcsc,
            "Assembly Class": cls, "Instructions": ""}


BOM_FULL = [
    _row("100R", "R1,R2", 2, "0603WAF1000T5E", "C22775", "smt_placed"),
    _row("LED", "D1", 1, "", "C2286", "smt_placed"),          # MPN from parts/
    _row("MYSTERY", "U9", 1, "", "C999", "smt_placed"),       # stays blank
    _row("100R", "R5", 1, "0603WAF1000T5E", "C22775", "hand_install"),
    _row("trim", "C2", 1, "CL10C220JB8NNNC", "C1653", "dnp"),
    _row("", "L1", 1, "", "", "board_feature"),
    _row("Screw", "", 4, "M3x6", "", "customer_supplied", fp=""),
]


@pytest.fixture
def no_keys(monkeypatch):
    for v in KEY_VARS:
        monkeypatch.delenv(v, raising=False)
        monkeypatch.delenv("AIEE_" + v[len("HWDE_"):], raising=False)


@pytest.fixture
def parts_dir(tmp_path):
    d = tmp_path / "ws" / "parts"
    d.mkdir(parents=True)
    (d / "C2286.json").write_text(json.dumps(
        {"mpn": "KT-0603R", "lcsc": "C2286", "package": "0603 LED"}))
    (d / "parts.json").write_text(json.dumps({"parts": [
        {"lcsc": "C22775", "mpn": "0603WAF1000T5E", "brand": "UNI-ROYAL"}]}))
    return d


def _read(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


# ------------------------------------------------------------- build_lines
def test_lines_merge_by_mpn_skip_unbought_and_fill_from_lcsc(parts_dir):
    lines = db.build_lines(BOM_FULL, db.lcsc_index(parts_dir), boards=3)
    by_mpn = {ln["mpn"]: ln for ln in lines}
    assert "CL10C220JB8NNNC" not in by_mpn            # dnp: nothing to buy
    assert all("L1" not in ln["refs"] for ln in lines)  # board_feature
    r = by_mpn["0603WAF1000T5E"]                      # one row, two classes
    assert r["refs"] == ["R1", "R2", "R5"] and r["qty_per_board"] == 3
    assert r["qty"] == 9 and r["classes"] == ["smt_placed", "hand_install"]
    assert r["manufacturer"] == "UNI-ROYAL"
    led = by_mpn["KT-0603R"]
    assert led["mpn_source"] == "lcsc" and led["refs"] == ["D1"]
    blank = [ln for ln in lines if not ln["mpn"]]
    assert [ln["refs"] for ln in blank] == [["U9"]]
    assert by_mpn["M3x6"]["qty"] == 12 and by_mpn["M3x6"]["refs"] == []


def test_price_at_breaks():
    br = [{"qty": 10, "unit_price": 0.1}, {"qty": 100, "unit_price": 0.05},
          {"qty": 1, "unit_price": 0.2}]
    assert db.price_at(br, 1) == (0.2, 1)
    assert db.price_at(br, 50) == (0.1, 50)
    assert db.price_at(br, 100) == (0.05, 100)
    assert db.price_at(br[:2], 4) == (0.1, 10)        # below MOQ -> buy MOQ
    assert db.price_at([], 4) == (None, 4)


# ------------------------------------------------------------- without keys
def test_no_keys_writes_by_mpn_files_and_warns(tmp_path, parts_dir, no_keys):
    def boom(*a, **k):
        raise AssertionError("no transport call without keys")
    out = tmp_path / "ws" / "fab"
    rep = db.write(BOM_FULL, out, "PCB-0099-A_demo", parts_dir=parts_dir,
                   transport=boom)
    dk = _read(out / "PCB-0099-A_demo_BOM_digikey.csv")
    mo = _read(out / "PCB-0099-A_demo_BOM_mouser.csv")
    assert list(dk[0]) == db.DIGIKEY_FIELDS and list(mo[0]) == db.MOUSER_FIELDS
    assert dk[0]["Manufacturer Part Number"] == "0603WAF1000T5E"
    assert dk[0]["Customer Reference"] == "R1,R2,R5"
    assert dk[0]["Quantity 1"] == "3" and dk[0]["Digi-Key Part Number"] == ""
    assert dk[0]["Notes"] == "smt_placed; hand_install"
    assert mo[1]["Notes"] == "smt_placed; MPN from LCSC data"
    assert mo[1]["Customer Part Number"] == "D1"
    assert len(dk) == 4 and len(mo) == 4
    assert not (out / "PCB-0099-A_demo_BOM_cost.json").exists()
    assert rep["cost"] is None and rep["priced"] == {"digikey": False,
                                                     "mouser": False}
    assert rep["missing_mpn"] == ["U9"]
    joined = "\n".join(rep["warnings"])
    assert "no MPN" in joined and "U9" in joined
    assert "digikey: prices not looked up" in joined
    assert "HWDE_MOUSER_API_KEY" in joined


# ------------------------------------------------------------- with keys
def _fake_transport(calls, mouser_errors=False):
    def fake(method, url, headers=None, data=None, json_body=None):
        calls.append((method, url, json_body))
        if url.endswith("/v1/oauth2/token"):
            return {"status": 200, "json": {"access_token": "tok"}, "text": ""}
        if "digikey" in url:
            mpn = json_body["Keywords"]
            return {"status": 200, "text": "", "json": {"Products": [
                {"ManufacturerProductNumber": mpn + "-ALT",
                 "ProductVariations": [{"DigiKeyProductNumber": "WRONG-ND"}]},
                {"ManufacturerProductNumber": mpn,
                 "Manufacturer": {"Name": "DK Maker"},
                 "QuantityAvailable": 5000,
                 "ProductVariations": [{
                     "DigiKeyProductNumber": f"{mpn}-ND",
                     "StandardPricing": [
                         {"BreakQuantity": 1, "UnitPrice": 0.10},
                         {"BreakQuantity": 10, "UnitPrice": 0.05}]}]}]}}
        mpn = json_body["SearchByPartRequest"]["mouserPartNumber"]
        if mouser_errors and mpn == "KT-0603R":
            return {"status": 200, "text": "", "json": {
                "Errors": [{"Message": "bad"}], "SearchResults": None}}
        return {"status": 200, "text": "", "json": {"Errors": [],
                "SearchResults": {"NumberOfResult": 1, "Parts": [{
                    "ManufacturerPartNumber": mpn, "Manufacturer": "MO Maker",
                    "MouserPartNumber": f"71-{mpn}",
                    "AvailabilityInStock": "2",
                    "PriceBreaks": [{"Quantity": 1, "Price": "$0.20",
                                     "Currency": "USD"}]}]}}}
    return fake


def test_keys_fill_pn_stock_price_and_cost(tmp_path, parts_dir, no_keys,
                                          monkeypatch):
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_ID", "cid")
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_SECRET", "sec")
    monkeypatch.setenv("HWDE_MOUSER_API_KEY", "k")
    calls = []
    out = tmp_path / "out"
    rep = db.write(BOM_FULL, out, "WS", parts_dir=parts_dir, boards=4,
                   transport=_fake_transport(calls, mouser_errors=True))
    dk = {r["Manufacturer Part Number"]: r
          for r in _read(out / "WS_BOM_digikey.csv")}
    mo = {r["Manufacturer Part Number"]: r
          for r in _read(out / "WS_BOM_mouser.csv")}
    r = dk["0603WAF1000T5E"]                  # 3/board x 4 = 12 -> 10 break
    assert r["Digi-Key Part Number"] == "0603WAF1000T5E-ND"   # exact MPN hit
    assert r["Quantity 1"] == "12" and r["Stock"] == "5000"
    assert r["Unit Price (USD)"] == "0.05" and r["Extended Price (USD)"] == "0.6"
    assert r["Manufacturer Name"] == "DK Maker"   # whose part the -ND is
    assert "ours is UNI-ROYAL's" in r["Notes"]
    assert dk[""]["Digi-Key Part Number"] == ""    # no MPN: never queried
    assert mo["0603WAF1000T5E"]["Mouser Part Number"] == "71-0603WAF1000T5E"
    assert mo["KT-0603R"]["Mouser Part Number"] == ""   # business error row
    assert mo["KT-0603R"]["Manufacturer"] == ""
    assert not any(c[2] and "U9" in json.dumps(c[2]) for c in calls)
    assert sum(1 for c in calls if c[1].endswith("/oauth2/token")) == 1

    cost = json.loads((out / "WS_BOM_cost.json").read_text())
    assert cost["boards"] == 4 and cost["lines"] == 4
    # digikey: 12x0.05 + 4x0.10 + 16x0.05 = 1.8
    assert cost["digikey"]["total_usd"] == 1.8
    # mouser: 12x0.2 + 16x0.2 (LED errored) = 5.6
    assert cost["mouser"]["total_usd"] == 5.6
    assert cost["mouser"]["lines_unpriced"] == ["D1"]
    assert "0603WAF1000T5E" in cost["mouser"]["short_stock"]
    assert cost["cheaper"] == "digikey"
    assert rep["priced"] == {"digikey": True, "mouser": True}
    assert any("mouser: KT-0603R (D1) not priced" in w for w in rep["warnings"])


def _digikey_answers(products, exact=()):
    def prod(mpn, pn, maker=None):
        return {"ManufacturerProductNumber": mpn, "QuantityAvailable": 900,
                "Manufacturer": {"Name": maker},
                "ProductVariations": [{
                    "DigiKeyProductNumber": pn, "StandardPricing": [
                        {"BreakQuantity": 1, "UnitPrice": 0.02}]}]}

    def fake(method, url, headers=None, data=None, json_body=None):
        if url.endswith("/v1/oauth2/token"):
            return {"status": 200, "json": {"access_token": "tok"}, "text": ""}
        return {"status": 200, "text": "", "json": {
            "Products": [prod(*p) for p in products],
            "ExactMatches": [prod(*p) for p in exact]}}
    return fake


def _shunt_row(tmp_path, monkeypatch, mpn, transport):
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_ID", "cid")
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_SECRET", "sec")
    rep = db.write([_row("10m", "R15", 1, mpn, "C192580", "smt_placed")],
                   tmp_path, "WS", transport=transport)
    (row,) = _read(tmp_path / "WS_BOM_digikey.csv")
    return rep, row


@pytest.mark.parametrize("mpn", ["10m", "RLM25FEER010"])
def test_a_hit_with_another_part_number_is_no_match(
        tmp_path, no_keys, monkeypatch, mpn):
    """mains-psu's 10 mohm shunt was listed as Digi-Key's cable tie: the first
    search hit was taken when none had the part number."""
    rep, row = _shunt_row(tmp_path, monkeypatch, mpn, _digikey_answers(
        [("AL-06-18-0-M", "2162-AL-06-18-0-M-ND"),
         (mpn + "-T", "NEAR-ND")]))
    assert row["Manufacturer Part Number"] == mpn
    for col in ("Digi-Key Part Number", "Manufacturer Name", "Stock",
                "Unit Price (USD)", "Extended Price (USD)"):
        assert row[col] == "", col
    assert [s["refs"] for s in rep["no_stock"]] == [["R15"]]
    assert any(f"digikey: {mpn} (R15) not priced: no match "
               "(nearest, not taken: AL-06-18-0-M)" in w
               for w in rep["warnings"])


def test_the_exact_part_is_found_in_either_list_whatever_its_case(
        tmp_path, no_keys, monkeypatch):
    near, own = ("TL431BIDBZR", "WRONG-ND"), ("tl431 ", "OWN-ND")
    for i, fake in enumerate((_digikey_answers([near, own]),
                              _digikey_answers([near], exact=[own]))):
        _, row = _shunt_row(tmp_path / str(i), monkeypatch, "TL431", fake)
        assert row["Digi-Key Part Number"] == "OWN-ND"


def _maker_row(tmp_path, monkeypatch, brand, mpn, *sold_by):
    """The Digi-Key row of a line of `brand`'s when `sold_by` sell its number."""
    (tmp_path / "parts").mkdir()
    (tmp_path / "parts" / "parts.json").write_text(json.dumps(
        {"parts": [{"lcsc": "C1", "mpn": mpn, "brand": brand}]}))
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_ID", "cid")
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_SECRET", "sec")
    rep = db.write([_row("x", "U3", 1, mpn, "C1", "smt_placed")], tmp_path,
                   "WS", parts_dir=tmp_path / "parts",
                   transport=_digikey_answers(
                       [(mpn, f"PN{i}-ND", m) for i, m in enumerate(sold_by)]))
    (row,) = _read(tmp_path / "WS_BOM_digikey.csv")
    return row, [w for w in rep["warnings"] if "compare the pinouts" in w]


def test_our_makers_part_is_taken_before_another_makers(
        tmp_path, no_keys, monkeypatch):
    """mains-psu's C15 is Samsung's; Digi-Key answers Suntsu's first."""
    row, warned = _maker_row(
        tmp_path, monkeypatch, "SAMSUNG", "CL10A106KP8NNNC",
        "Suntsu Electronics, Inc", "Samsung Electro-Mechanics")
    assert row["Digi-Key Part Number"] == "PN1-ND"
    assert row["Notes"] == "smt_placed" and not warned


def test_another_makers_part_is_named_as_one(tmp_path, no_keys, monkeypatch):
    """mains-psu's U3 is UMW's TL431; Digi-Key sells EVVO's by that number."""
    row, warned = _maker_row(
        tmp_path, monkeypatch, "UMW(Youtai Semiconductor Co., Ltd.)", "TL431",
        "EVVO", "GOODWORK")
    assert row["Digi-Key Part Number"] == "PN0-ND"
    assert row["Manufacturer Name"] == "EVVO"
    assert "OTHER MAKER: this is EVVO's, ours is UMW" in row["Notes"]
    assert len(warned) == 1 and "TL431 (U3) is EVVO's part" in warned[0]


@pytest.mark.parametrize("sold_by,noted", [
    (("EVVO", "GOODWORK"), True), (("EVVO",), False),
    (("EVVO", "EVVO"), False)])
def test_a_line_with_no_maker_says_when_several_sell_its_number(
        tmp_path, no_keys, monkeypatch, sold_by, noted):
    row, warned = _maker_row(tmp_path, monkeypatch, "", "TL431", *sold_by)
    assert not warned
    assert ("MAKER NOT CHECKED: sold under this number by EVVO, GOODWORK"
            in row["Notes"]) is noted


def _sold(mpn, pn, maker, mount="", case=""):
    return {"ManufacturerProductNumber": mpn, "QuantityAvailable": 900,
            "Manufacturer": {"Name": maker},
            "Parameters": [
                {"ParameterText": "Mounting Type", "ValueText": mount},
                {"ParameterText": "Package / Case", "ValueText": case}],
            "ProductVariations": [{"DigiKeyProductNumber": pn,
                                   "StandardPricing": [
                                       {"BreakQuantity": 1, "UnitPrice": 0.5}]}]}


SOT23 = "SOT-23-3_L2.9-W1.3-P1.90-LS2.4-BR"
EVVO = _sold("TL431", "5272-TL431-ND", "EVVO", "Through Hole",
             "TO-226-3, TO-92-3 (TO-226AA)")


def _u3(tmp_path, monkeypatch, sold, **line):
    """The report and Digi-Key row of a SOT-23 TL431 when `sold` is sold."""
    parts = tmp_path / "parts"
    parts.mkdir()
    (parts / "parts.json").write_text(json.dumps({"parts": [
        {"lcsc": "C5447658", "mpn": "TL431", "brand": "UMW", **line}]}))
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_ID", "cid")
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_SECRET", "sec")
    asked = []

    def fake(method, url, headers=None, data=None, json_body=None):
        if url.endswith("/v1/oauth2/token"):
            return {"status": 200, "json": {"access_token": "t"}, "text": ""}
        asked.append(json_body["Keywords"])
        return {"status": 200, "text": "", "json": {"Products": sold}}
    rep = db.write([_row("TL431", "U3", 1, "TL431", "C5447658", "smt_placed",
                         fp=SOT23)], tmp_path, "WS", parts_dir=parts,
                   transport=fake)
    (row,) = _read(tmp_path / "WS_BOM_digikey.csv")
    return rep, row, asked


def test_a_part_in_another_package_gets_no_order_number(
        tmp_path, no_keys, monkeypatch):
    """mains-psu's U3 is a SOT-23; the list ordered EVVO's TO-92 TL431."""
    rep, row, _ = _u3(tmp_path, monkeypatch, [EVVO])
    assert row["Digi-Key Part Number"] == row["Unit Price (USD)"] == ""
    assert "WRONG PACKAGE, not taken: EVVO's 5272-TL431-ND: the part is " \
        "through hole, the footprint surface mount" in row["Notes"]
    assert any("TL431 (U3) not priced, WRONG PACKAGE" in w
               for w in rep["warnings"])
    assert [s["refs"] for s in rep["no_stock"]] == [["U3"]]


def test_the_hit_in_our_package_is_taken_over_one_that_is_not(
        tmp_path, no_keys, monkeypatch):
    _, row, _ = _u3(tmp_path, monkeypatch, [EVVO, _sold(
        "TL431", "SMD-ND", "GOODWORK", "Surface Mount",
        "TO-236-3, SC-59, SOT-23-3")])
    assert row["Digi-Key Part Number"] == "SMD-ND"
    assert "WRONG PACKAGE" not in row["Notes"]


@pytest.mark.parametrize("footprint,mount,case,wrong", [
    (SOT23, "Surface Mount", "TO-236-3, SC-59, SOT-23-3", False),
    (SOT23, "Surface Mount", "SC-70, SOT-323", True),
    (SOT23, "", "", False),                             # nothing said
    ("SMB_L4.6-W3.6-LS5.3-RD", "Surface Mount", "DO-214AA, SMB", False),
    ("SMB_L4.6-W3.6-LS5.3-RD", "Surface Mount", "DO-214AC, SMA", True),
    ("C0603", "Surface Mount, MLCC", "0603 (1608 Metric)", False),
    ("C0603", "Surface Mount, MLCC", "0805 (2012 Metric)", True),
    ("SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL", "Surface Mount",
     '8-SOIC (0.154", 3.90mm Width)', False),
    ("TO-252-3_L6.5-W5.8-P4.58-BL", "Surface Mount",
     "TO-252-3, DPAK (2 Leads + Tab), SC-63", False),
    ("D_DO-201AD_P5.08mm_Vertical_CathodeUp", "Through Hole",
     "DO-201AA, DO-27, Axial", False),
    ("CAP-TH_BD10.0-P5.00-D0.6-FD_2", "Through Hole", "Radial, Can", False),
    ("CAP-TH_BD10.0-P5.00-D0.6-FD_2", "Surface Mount", "Radial, Can - SMD",
     True),
    ("USB-C-SMD_16P", "Surface Mount, Through Hole", "", False)])
def test_a_package_is_wrong_only_when_both_sides_say_so(
        footprint, mount, case, wrong):
    hit = {"parameters": {"Mounting Type": mount, "Package / Case": case}}
    assert bool(db._wrong_package(hit, footprint)) is wrong


# iso-io's D401 as LCSC lists it, and UMW's part under the same number
PSM712 = {"Peak Pulse Power Dissipation (Ppp)": "600W@8/20us",
          "Peak Pulse Current (Ipp)": "30A@8/20us\u300134A@8/20us",
          "Reverse Stand-Off Voltage (Vrwm)": "12V"}
UMW_PSM712 = {"Power - Peak Pulse": "150W",
              "Current - Peak Pulse (10/1000\u00b5s)": "7A (8/20\u00b5s)",
              "Voltage - Reverse Standoff (Typ)": "12V (Max), 7V (Max)"}


def _d401(tmp_path, monkeypatch, *sold):
    """The report and row of iso-io's clamp when `sold` (order number, maker,
    parameters) share its number."""
    hits = []
    for pn, maker, params in sold:
        hits.append(_sold("TL431", pn, maker))
        hits[-1]["Parameters"] += [{"ParameterText": k, "ValueText": v}
                                   for k, v in params.items()]
    rep, row, _ = _u3(tmp_path, monkeypatch, hits, brand="ProTek Devices",
                      attributes=[{"name": k, "value": v}
                                  for k, v in PSM712.items()])
    return rep, row


def test_another_makers_weaker_part_is_called_weaker(
        tmp_path, no_keys, monkeypatch):
    """iso-io's list ordered a 150 W clamp for a 600 W one and only said the
    maker was another."""
    rep, row = _d401(tmp_path, monkeypatch, ("UMW-ND", "UMW", UMW_PSM712))
    said = ("WEAKER: surge power 150W, ours 600W@8/20us; surge current "
            "7A (8/20\u00b5s), ours 30A@8/20us\u300134A@8/20us")
    assert row["Notes"].endswith(said) and "OTHER MAKER" in row["Notes"]
    assert any(f"(U3) from UMW is {said}" in w for w in rep["warnings"])


def test_a_part_as_strong_is_taken_before_a_weaker_one(
        tmp_path, no_keys, monkeypatch):
    _, row = _d401(tmp_path, monkeypatch, ("UMW-ND", "UMW", UMW_PSM712),
                   ("SAME-ND", "EVVO", {**UMW_PSM712,
                                        "Power - Peak Pulse": "600W",
                                        "Current - Peak Pulse (10/1000\u00b5s)":
                                        "34A (8/20\u00b5s)"}))
    assert row["Digi-Key Part Number"] == "SAME-ND"
    assert "WEAKER" not in row["Notes"]


def test_our_own_makers_part_is_never_called_weaker(
        tmp_path, no_keys, monkeypatch):
    _, row = _d401(tmp_path, monkeypatch, ("OWN-ND", "ProTek Devices",
                                           UMW_PSM712))
    assert "WEAKER" not in row["Notes"]


def _packed(pn, maker, start, price, stock=900):
    hit = _sold("TL431", pn, maker)
    hit["QuantityAvailable"] = stock
    hit["ProductVariations"][0]["StandardPricing"] = [
        {"BreakQuantity": start, "UnitPrice": price}]
    return hit


@pytest.mark.parametrize("sold,pn,note", [
    # precision-daq's SMAJ5.0A: MDD's own only by the 5000
    ([("MDD-ND", "UMW", 5000, 0.1598), ("LF-ND", "Littelfuse", 1, 0.48)],
     "LF-ND", "ours is UMW's, sold from 5000 up for $799.00"),
    # a small minimum of our own part is bought
    ([("OWN-ND", "UMW", 10, 0.26), ("LF-ND", "Littelfuse", 1, 0.48)],
     "OWN-ND", "MINIMUM ORDER 10"),
    # the other maker has none, or sells reels too
    ([("OWN-ND", "UMW", 5000, 0.16), ("LF-ND", "Littelfuse", 1, 0.48, 0)],
     "OWN-ND", "MINIMUM ORDER 5000"),
    ([("OWN-ND", "UMW", 5000, 0.16), ("LF-ND", "Littelfuse", 3000, 0.1)],
     "OWN-ND", "MINIMUM ORDER 5000"),
    # electrometer's 1N4148WS: of others' parts, not the 12000 reel
    ([("REEL-ND", "MDD", 12000, 0.0686), ("GONE-ND", "EVVO", 1, 0.1, 0),
      ("CUT-ND", "Huixin", 1, 0.11)], "CUT-ND", "this is Huixin's"),
])
def test_a_reel_is_not_bought_for_one_part(
        tmp_path, no_keys, monkeypatch, sold, pn, note):
    _, row, _ = _u3(tmp_path, monkeypatch, [_packed(*s) for s in sold])
    assert row["Digi-Key Part Number"] == pn
    assert note in row["Notes"]


def test_a_weaker_part_never_replaces_our_own_reel(
        tmp_path, no_keys, monkeypatch):
    weak = _packed("LF-ND", "Littelfuse", 1, 0.48)
    weak["Parameters"].append({"ParameterText": "Power - Peak Pulse",
                               "ValueText": "150W"})
    _, row, _ = _u3(tmp_path, monkeypatch,
                    [_packed("OWN-ND", "UMW", 5000, 0.16), weak],
                    attributes=[{"name": "Peak Pulse Power Dissipation (Ppp)",
                                 "value": "400W"}])
    assert row["Digi-Key Part Number"] == "OWN-ND"
    assert "MINIMUM ORDER 5000" in row["Notes"]


IPP = "Current - Peak Pulse (10/1000\u00b5s)"
VC = "Voltage - Clamping (Max) @ Ipp"
OUR_7A = {"Peak Pulse Current (Ipp)": "7A@10/1000us"}
ID, PD = "Current - Continuous Drain(Id)", "Pd - Power Dissipation"
DK_ID = "Current - Continuous Drain (Id) @ 25\u00b0C"


@pytest.mark.parametrize("ours,theirs,weaker", [
    ({"Peak Pulse Power Dissipation (Ppp)": "1.5kW"},
     {"Power - Peak Pulse": "1500W (1.5kW)"}, False),
    ({"Peak Pulse Power Dissipation (Ppp)": "1.5kW"},
     {"Power - Peak Pulse": "400W"}, True),
    # another surge shape: 8/20 figures are far above 10/1000 ones
    ({"Peak Pulse Current (Ipp)": "30A@8/20us"}, {IPP: "7A"}, False),
    ({"Peak Pulse Power Dissipation (Ppp)": "600W@8/20us"},
     {"Power - Peak Pulse": "200W", IPP: "7A"}, False),
    ({"Peak Pulse Current (Ipp)": "10.3A@10/1000us"}, {IPP: "7A"}, True),
    ({"Reverse Stand-Off Voltage (Vrwm)": "24V"},
     {"Voltage - Reverse Standoff (Typ)": "18V"}, True),
    ({"Voltage - DC Reverse(Vr)": "40V"},
     {"Voltage - DC Reverse (Vr) (Max)": "30 V"}, True),
    ({"Current - Rectified": "500mA"},
     {"Current - Average Rectified (Io)": "1A"}, False),
    ({"Drain to Source Voltage": "60V"},
     {"Drain to Source Voltage (Vdss)": "30 V"}, True),
    ({"Voltage Rated": "25V"}, {"Voltage - Rated": "16V"}, True),
    ({"Power(Watts)": "62.5mW"}, {"Power (Watts)": "0.063W, 1/16W"}, False),
    ({"Power(Watts)": "125mW"}, {"Power (Watts)": "0.063W, 1/16W"}, True),
    ({"Power(Watts)": "125mW"}, {}, False),              # nothing said
    ({}, {"Power (Watts)": "0.063W, 1/16W"}, False),
    ({"Power(Watts)": "-"}, {"Power (Watts)": "-"}, False),
    # a clamp is worse when it lets more through, at no more current
    ({"Clamping Voltage": "20V", **OUR_7A}, {VC: "26V", IPP: "7A"}, True),
    ({"Clamping Voltage": "20V", **OUR_7A}, {VC: "20.1V", IPP: "7A"}, False),
    ({"Clamping Voltage": "20V", **OUR_7A}, {VC: "15V", IPP: "7A"}, False),
    ({"Clamping Voltage": "20V", **OUR_7A}, {VC: "26V", IPP: "12A"}, False),
    ({"Clamping Voltage": "20V", **OUR_7A}, {VC: "26V"}, False),
    ({"Clamping Voltage": "20V", "Peak Pulse Current (Ipp)": "7A@8/20us"},
     {VC: "26V", IPP: "7A"}, False),
    ({"Current - Collector(Ic)": "600mA"},
     {"Current - Collector (Ic) (Max)": "200 mA"}, True),
    ({"Current - Collector(Ic)": "200mA"},
     {"Current - Collector (Ic) (Max)": "200 mA"}, False),
    ({"Collector - Emitter Voltage VCEO": "80V"},
     {"Voltage - Collector Emitter Breakdown (Max)": "40 V"}, True),
    ({"Pd - Power Dissipation": "350mW"}, {"Power - Max": "200 mW"}, True),
    # a drain current and power: with the air or the case at 25 C
    ({ID: "5.7A", PD: "1.4W"}, {DK_ID: "3A (Ta)"}, True),
    ({ID: "5.7A", PD: "1.4W"}, {DK_ID: "5.8A (Ta)"}, False),
    ({ID: "5.7A", PD: "1.4W"}, {DK_ID: "3A (Ta), 9A (Tc)"}, True),
    ({ID: "5.7A", PD: "1.4W"}, {DK_ID: "4A (Tc)"}, True),
    ({ID: "50A", PD: "60W"}, {DK_ID: "12A (Ta), 50A (Tc)"}, False),
    ({ID: "50A", PD: "60W"}, {DK_ID: "12A (Ta), 30A (Tc)"}, True),
    ({ID: "50A", PD: "60W"}, {DK_ID: "12A (Ta)"}, False),
    ({ID: "5.7A"}, {DK_ID: "3A (Ta)"}, False),
    ({ID: "5.7A"}, {DK_ID: "3A (Tc)"}, True),
    ({PD: "1.4W"}, {"Power Dissipation (Max)": "350mW (Ta)"}, True),
    ({PD: "60W"}, {"Power Dissipation (Max)": "2W (Ta), 60W (Tc)"}, False)])
def test_a_rating_is_weaker_only_when_both_sides_state_it(
        ours, theirs, weaker):
    assert bool(db._weaker({"parameters": theirs}, ours)) is weaker


def test_a_second_part_is_ordered_at_digi_key_and_nowhere_else(
        tmp_path, no_keys, monkeypatch):
    """mains-psu's U3 again: TI's TL432 has the UMW part's pins."""
    rep, row, asked = _u3(
        tmp_path, monkeypatch,
        [_sold("TL432BIDBZR", "296-18878-1-ND", "Texas Instruments",
               "Surface Mount", "TO-236-3, SC-59, SOT-23-3")],
        digikey={"mpn": "TL432BIDBZR", "manufacturer": "Texas Instruments",
                 "why": "same pins"})
    assert asked == ["TL432BIDBZR"]
    assert row["Digi-Key Part Number"] == "296-18878-1-ND"
    assert row["Manufacturer Part Number"] == "TL432BIDBZR"
    assert row["Manufacturer Name"] == "Texas Instruments"
    assert row["Notes"] == ("smt_placed; SECOND PART: in place of UMW TL431, "
                            "same pins")
    (mouser,) = _read(tmp_path / "WS_BOM_mouser.csv")
    assert mouser["Manufacturer Part Number"] == "TL431"
    assert mouser["Notes"] == "smt_placed" and not rep["no_stock"]


def test_a_second_part_without_its_maker_is_refused(
        tmp_path, no_keys, monkeypatch):
    with pytest.raises(ValueError, match="C5447658.*manufacturer"):
        _u3(tmp_path, monkeypatch, [], digikey={"mpn": "TL432BIDBZR"})


@pytest.mark.parametrize("a,b,same", [
    ("SAMSUNG", "Samsung Electro-Mechanics", True),
    ("UMW(Youtai Semiconductor Co., Ltd.)", "UMW", True),
    ("TI(德州仪器)", "Texas Instruments", True),
    ("LITTELFUSE", "Littelfuse Inc.", True),
    ("onsemi", "ON Semiconductor", True),
    ("RUILON(Shenzhen Ruilongyuan Elec)",
     "Shenzhen Ruilongyuan Electronics Co.Ltd", True),
    ("Wurth Elektronik", "W\u00fcrth Elektronik", True),
    ("Wurth Elektronik", "Wu\u0308rth Elektronik", True),
    ("Vishay Intertech", "Vishay Dale", True),
    ("VISHAY", "Vishay Siliconix", True),
    ("Vishay Intertech", "Diotec Semiconductor", False),
    ("Diodes Incorporated", "Diotec Semiconductor", False),
    ("Diodes Incorporated", "SMC Diode Solutions", False),
    ("Good-Ark Semiconductor", "GOODWORK", False),
    ("Shenzhen Slkormicro Semicon Co., Ltd.",
     "Shenzhen Ruilongyuan Electronics Co.Ltd", False),
    ("Texas Instruments", "EVVO", False)])
def test_same_maker(a, b, same):
    table = db.dsresolve.load_makers()
    assert db.same_maker(a, b, table) is same
    assert db.same_maker(b, a, table) is same


def _status_by_mpn(calls, status):
    """Digi-Key sells every part but NONE; `status` gives an MPN's HTTP code."""
    def fake(method, url, headers=None, data=None, json_body=None):
        if url.endswith("/v1/oauth2/token"):
            return {"status": 200, "json": {"access_token": "tok"}, "text": ""}
        mpn = json_body["Keywords"]
        calls.append(mpn)
        if status.get(mpn, 200) != 200:
            return {"status": status[mpn], "json": {"title": "no"}, "text": ""}
        own = [] if mpn == "NONE" else [{
            "ManufacturerProductNumber": mpn, "QuantityAvailable": 900,
            "ProductVariations": [{
                "DigiKeyProductNumber": mpn + "-ND", "StandardPricing": [
                    {"BreakQuantity": 1, "UnitPrice": 0.5}]}]}]
        return {"status": 200, "text": "", "json": {"Products": own}}
    return fake


def _list_of(tmp_path, monkeypatch, mpns, status):
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_ID", "cid")
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_SECRET", "sec")
    calls = []
    rep = db.write([_row(m, f"U{i}", 1, m, f"C{i}", "smt_placed")
                    for i, m in enumerate(mpns, 1)], tmp_path, "WS",
                   transport=_status_by_mpn(calls, status))
    rows = {r["Manufacturer Part Number"]: r
            for r in _read(tmp_path / "WS_BOM_digikey.csv")}
    cost = json.loads((tmp_path / "WS_BOM_cost.json").read_text())
    return rep, rows, cost, calls


def test_a_row_past_the_daily_limit_says_it_was_not_looked_up(
        tmp_path, no_keys, monkeypatch):
    """bldc-drive's list, 2026-12-28: DigiKey's 1000 lookups a day ran out
    partway and 40 rows were left blank, as if it had no such part."""
    rep, rows, cost, calls = _list_of(
        tmp_path, monkeypatch, ["AAA", "NONE", "BBB", "CCC"], {"BBB": 429})
    assert calls == ["AAA", "NONE", "BBB"]      # none after the refusal
    assert rows["AAA"]["Digi-Key Part Number"] == "AAA-ND"
    assert rows["AAA"]["Notes"] == rows["NONE"]["Notes"] == "smt_placed"
    for mpn in ("BBB", "CCC"):
        assert rows[mpn]["Digi-Key Part Number"] == ""
        assert "NOT LOOKED UP: HTTP 429" in rows[mpn]["Notes"]
    (w,) = [w for w in rep["warnings"] if "NOT LOOKED UP" in w]
    assert "2 of 4 lines" in w and w.endswith("U3; U4")
    # not called out of stock: nobody asked
    assert [s["mpn"] for s in rep["no_stock"]] == ["NONE"]
    assert cost["digikey"]["not_looked_up"] == ["U3", "U4"]
    assert cost["digikey"]["lines_unpriced"] == ["U2", "U3", "U4"]


def test_the_daily_limit_says_when_it_ends(tmp_path, no_keys, monkeypatch):
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_ID", "cid")
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_SECRET", "sec")
    inner = _status_by_mpn([], {"AAA": 429})

    def fake(method, url, **kw):
        r = inner(method, url, **kw)
        return {**r, "resets": "2027-01-02T00:00Z"} if r["status"] == 429 \
            else r
    db.write([_row("x", "U1", 1, "AAA", "C1", "smt_placed")], tmp_path, "WS",
             transport=fake)
    (row,) = _read(tmp_path / "WS_BOM_digikey.csv")
    assert "limit reached until 2027-01-02T00:00Z" in row["Notes"]


def test_an_unchanged_list_is_not_looked_up_again(
        tmp_path, no_keys, monkeypatch):
    """PCB-0024-A, 2027-01-01: five rebuilds looked the same 74 lines up five
    times, and the day's 1000 calls were gone by 09:30 UTC."""
    first, rows, _, calls = _list_of(tmp_path, monkeypatch, ["AAA", "BBB"], {})
    assert calls == ["AAA", "BBB"] and first["kept"] is None
    files = sorted(tmp_path.glob("WS_BOM_*"))
    before = [f.read_bytes() for f in files]
    again, _, cost, calls = _list_of(tmp_path, monkeypatch, ["AAA", "BBB"], {})
    assert calls == [] and again["kept"] == cost["made"]["at"]
    assert [f.read_bytes() for f in files] == before and len(files) == 3
    assert any("--refresh-prices" in w for w in again["warnings"])
    for k in ("digikey", "mouser", "cost", "lines", "priced", "missing_mpn",
              "no_stock"):
        assert again[k] == first[k], k
    # lookups off: the priced list isn't swapped for a blank one
    off = db.write([_row(m, f"U{i}", 1, m, f"C{i}", "smt_placed")
                    for i, m in enumerate(["AAA", "BBB"], 1)], tmp_path, "WS",
                   lookup_prices=False)
    assert off["kept"] and [f.read_bytes() for f in files] == before


@pytest.mark.parametrize("change", ["line", "boards", "refresh", "old",
                                    "edited", "refused", "error"])
def test_a_list_is_looked_up_again_when_it_should_be(
        tmp_path, no_keys, monkeypatch, change):
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_ID", "cid")
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_SECRET", "sec")
    calls = []

    def run(mpns, statuses=None, **kw):
        calls.clear()
        return db.write(
            [_row(m, f"U{i}", 1, m, f"C{i}", "smt_placed")
             for i, m in enumerate(mpns, 1)], tmp_path, "WS",
            transport=_status_by_mpn(calls, statuses or {}), **kw)
    run(["AAA", "BBB"], {"refused": {"BBB": 429}, "error": {"AAA": 500}}
        .get(change))
    mpns, kw = ["AAA", "BBB"], {}
    if change == "line":
        mpns = ["AAA", "CCC"]
    elif change == "boards":
        kw = {"boards": 2}
    elif change == "refresh":
        kw = {"refresh": True}
    elif change == "edited":
        f = tmp_path / "WS_BOM_digikey.csv"
        f.write_text(f.read_text() + "\n")
    elif change == "old":
        f = tmp_path / "WS_BOM_cost.json"
        cost = json.loads(f.read_text())
        cost["made"]["at"] = "2026-12-31T00:00:00+00:00"
        f.write_text(json.dumps(cost))
    rep = run(mpns, **kw)
    assert calls == mpns and rep["kept"] is None


def test_offline_build_asks_no_distributor(tmp_path, no_keys, monkeypatch):
    """--offline used to skip only the JLC stock check."""
    seen = {}

    def run(*a, **kw):
        seen.update(kw)
        raise RuntimeError("far enough")
    monkeypatch.setattr(bom_cpl, "run", run)
    base = ["--pcb", "x.kicad_pcb", "--out-dir", str(tmp_path)]
    for extra, looks in (([], True), (["--offline"], False),
                         (["--no-price-lookup"], False)):
        seen.clear()
        bom_cpl.main(base + extra)
        assert seen["lookup_prices"] is looks, extra
        assert seen["refresh_prices"] is False
    bom_cpl.main(base + ["--refresh-prices"])
    assert seen["refresh_prices"] is True


# ------------------------------------------------- the count of DigiKey calls
def test_calls_are_counted_by_day_agent_and_program(tmp_path, monkeypatch):
    log = tmp_path / "calls.tsv"
    monkeypatch.setenv("HWDE_DIGIKEY_CALLS", str(log))
    monkeypatch.setenv("H2_NAME", "a\tb")
    monkeypatch.setattr(sys, "argv", ["/x/some_tool.py"])
    find = f"{distributors.DIGIKEY_BASE}/products/v4/search/SECRET-9/details"
    for status in (200, 200, 429):
        distributors.note_call(find, status)
    distributors.note_call(f"{distributors.DIGIKEY_BASE}/v1/oauth2/token", 200)
    distributors.note_call("https://api.mouser.com/api/v1/search", 200)
    assert "SECRET" not in log.read_text()
    with log.open("a") as f:
        f.write("2020-01-01T00:00:00Z\tz\tt.py\t200\nbroken line\n")
    new, old = distributors.calls_by_day()
    assert new[1:] == ("a_b", "some_tool.py", 2, 1)
    assert old == ("2020-01-01", "z", "t.py", 1, 0)
    # a count that can't be written never fails a lookup
    monkeypatch.setenv("HWDE_DIGIKEY_CALLS", str(tmp_path))
    distributors.note_call(find, 200)
    assert distributors.calls_by_day() == []


def test_reset_time_is_read_from_the_refusal():
    at = distributors.reset_time
    assert at({"X-RateLimit-ResetTime": "2027-01-02T00:00:00.000Z",
               "Retry-After": "5"}) == "2027-01-02T00:00Z"
    assert at({"retry-after": "3600"}).endswith("Z")
    for none in (None, {}, {"retry-after": "soon"}, {"retry-after": "-1"}):
        assert at(none) == ""


def test_a_server_error_marks_its_own_row_and_the_rest_go_on(
        tmp_path, no_keys, monkeypatch):
    rep, rows, _, calls = _list_of(
        tmp_path, monkeypatch, ["AAA", "BBB", "CCC"], {"BBB": 500})
    assert calls == ["AAA", "BBB", "CCC"]
    assert "NOT LOOKED UP: HTTP 500" in rows["BBB"]["Notes"]
    assert rows["CCC"]["Digi-Key Part Number"] == "CCC-ND"
    assert rep["no_stock"] == []


def test_a_total_with_lines_not_looked_up_is_not_called_cheaper(
        tmp_path, parts_dir, no_keys, monkeypatch):
    for k in ("HWDE_DIGIKEY_CLIENT_ID", "HWDE_DIGIKEY_CLIENT_SECRET",
              "HWDE_MOUSER_API_KEY"):
        monkeypatch.setenv(k, "x")
    both = _fake_transport([])

    def limited(method, url, **kw):
        if "keyword" in url and kw["json_body"]["Keywords"] == "KT-0603R":
            return {"status": 429, "json": None, "text": ""}
        return both(method, url, **kw)
    db.write(BOM_FULL, tmp_path, "WS", parts_dir=parts_dir, boards=4,
             transport=limited)
    cost = json.loads((tmp_path / "WS_BOM_cost.json").read_text())
    assert cost["digikey"]["total_usd"] < cost["mouser"]["total_usd"]
    assert cost["cheaper"] is None


REEL = ("311-1344-2-ND", "Tape & Reel (TR)", [(4000, 0.02563)])
CUT = ("311-1344-1-ND", "Cut Tape (CT)", [(1, 0.14), (10, 0.08)])
DIGI = ("311-1344-6-ND", "Digi-Reel\u00ae", [(1, 0.13), (10, 0.08)])


@pytest.mark.parametrize("qty,packs,pn,unit,ext,minimum", [
    (4, [REEL, CUT, DIGI], "311-1344-1-ND", "0.14", "0.56", ""),
    (4, [REEL, DIGI, CUT], "311-1344-1-ND", "0.14", "0.56", ""),
    (4000, [REEL, CUT, DIGI], "311-1344-2-ND", "0.0256", "102.52", ""),
    (4, [REEL, DIGI], "311-1344-6-ND", "0.13", "0.52", ""),
    (4, [REEL], "311-1344-2-ND", "0.0256", "102.52", "MINIMUM ORDER 4000")])
def test_the_order_number_is_the_pack_whose_price_is_shown(
        tmp_path, no_keys, monkeypatch, qty, packs, pn, unit, ext, minimum):
    """mains-psu's C10 showed the 4000 reel's number at the cut-tape price."""
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_ID", "cid")
    monkeypatch.setenv("HWDE_DIGIKEY_CLIENT_SECRET", "sec")

    def fake(method, url, headers=None, data=None, json_body=None):
        if url.endswith("/v1/oauth2/token"):
            return {"status": 200, "json": {"access_token": "tok"}, "text": ""}
        return {"status": 200, "text": "", "json": {"Products": [{
            "ManufacturerProductNumber": "CC0603", "QuantityAvailable": 9000,
            "ProductVariations": [{
                "DigiKeyProductNumber": n, "PackageType": {"Name": kind},
                "StandardPricing": [{"BreakQuantity": q, "UnitPrice": p}
                                    for q, p in prices]}
                for n, kind, prices in packs]}]}}
    rep = db.write([_row("100nF", "C10", qty, "CC0603", "C1", "smt_placed")],
                   tmp_path, "WS", transport=fake)
    (row,) = _read(tmp_path / "WS_BOM_digikey.csv")
    assert (row["Digi-Key Part Number"], row["Unit Price (USD)"],
            row["Extended Price (USD)"]) == (pn, unit, ext)
    assert row["Notes"] == "smt_placed" + (minimum and "; " + minimum)
    assert any("is sold from 4000 up, $102.52; the build needs 4" in w
               for w in rep["warnings"]) is bool(minimum)


def test_one_provider_keyed_and_transport_failure_never_raise(
        tmp_path, parts_dir, no_keys, monkeypatch):
    monkeypatch.setenv("HWDE_MOUSER_API_KEY", "k")

    def down(*a, **k):
        raise distributors.DistributorError("transport failure: ConnectError")
    rep = db.write(BOM_FULL, tmp_path, "WS", parts_dir=parts_dir,
                   transport=down)
    assert rep["priced"] == {"digikey": False, "mouser": False}
    assert rep["cost"] is None
    assert any("mouser: prices not looked up" in w and "ConnectError" in w
               for w in rep["warnings"])

    calls = []
    rep = db.write(BOM_FULL, tmp_path, "WS", parts_dir=parts_dir,
                   transport=_fake_transport(calls))
    cost = json.loads((tmp_path / "WS_BOM_cost.json").read_text())
    assert cost["digikey"] == {"looked_up": False}
    assert cost["mouser"]["looked_up"] and cost["cheaper"] is None
    assert not any("digikey" in c[1] for c in calls)


def test_a_line_no_distributor_stocks_at_the_build_qty_is_warned(
        tmp_path, parts_dir, no_keys, monkeypatch):
    """#1603: Mouser alone is keyed and holds 2 of each; at 4 boards the
    resistor (12) and the LED (4) cannot be bought there, so both are named
    with refs, value and quantity; the blank-MPN U9 and the customer's
    screws (16 > 2, but not placed) are never judged."""
    monkeypatch.setenv("HWDE_MOUSER_API_KEY", "k")
    rep = db.write(BOM_FULL, tmp_path, "WS", parts_dir=parts_dir, boards=4,
                   transport=_fake_transport([]))
    got = {s["mpn"]: s for s in rep["no_stock"]}
    assert set(got) == {"0603WAF1000T5E", "KT-0603R"}
    r = got["0603WAF1000T5E"]
    assert (r["refs"], r["value"], r["qty"]) == (["R1", "R2", "R5"], "100R", 12)
    assert r["stock"] == {"mouser": 2}
    (w,) = [w for w in rep["warnings"] if w.startswith("no in-stock")]
    assert "no in-stock Mouser offer" in w
    assert "0603WAF1000T5E (R1,R2,R5, 100R, 12 needed)" in w
    cost = json.loads((tmp_path / "WS_BOM_cost.json").read_text())
    assert cost["no_stock"] == rep["no_stock"]

    # one board: 3 resistors > 2 still short, 1 LED <= 2 is in stock
    rep = db.write(BOM_FULL, tmp_path, "WS", parts_dir=parts_dir,
                   transport=_fake_transport([]))
    assert [s["mpn"] for s in rep["no_stock"]] == ["0603WAF1000T5E"]


def test_one_distributor_in_stock_is_enough_and_no_lookup_judges_nothing(
        tmp_path, parts_dir, no_keys, monkeypatch):
    """Digi-Key holds 5000 where Mouser holds 2 and errors on the LED: every
    line is buyable somewhere. Without a lookup nothing is called short."""
    for k, v in (("HWDE_DIGIKEY_CLIENT_ID", "cid"),
                 ("HWDE_DIGIKEY_CLIENT_SECRET", "sec"),
                 ("HWDE_MOUSER_API_KEY", "k")):
        monkeypatch.setenv(k, v)
    rep = db.write(BOM_FULL, tmp_path, "WS", parts_dir=parts_dir, boards=4,
                   transport=_fake_transport([], mouser_errors=True))
    assert rep["no_stock"] == []
    assert not any(w.startswith("no in-stock") for w in rep["warnings"])
    rep = db.write(BOM_FULL, tmp_path, "WS", parts_dir=parts_dir, boards=4,
                   lookup_prices=False)
    assert rep["no_stock"] == []


def test_no_stock_counts_a_miss_as_no_offer_and_unstated_stock_as_one():
    lines = [{"mpn": m, "refs": [r], "comment": "", "qty": 10}
             for m, r in (("A", "U1"), ("B", "U2"), ("C", "U3"))]
    priced = {"digikey": {1: {"stock": None, "buy_qty": 10}},   # A: no match
              "mouser": {2: {"stock": 9, "buy_qty": 10}},       # C: short
              "other": None}                                    # not looked up
    got = db.no_stock(lines, priced)
    assert [(s["mpn"], s["stock"]) for s in got] == [
        ("A", {"digikey": None, "mouser": None}),
        ("C", {"digikey": None, "mouser": 9})]
    assert db.no_stock(lines, {"digikey": None, "mouser": None}) == []


# ------------------------------------------------------------- via bom_cpl
POS = """Ref,Val,Package,PosX,PosY,Rot,Side
R1,100R,R_0603,1,1,0,top
D1,LED,LED_0603,2,2,0,top
"""


def _workspace(tmp_path):
    ws = tmp_path / "PCB-0099-A_demo"
    (ws / "kicad").mkdir(parents=True)
    (ws / "parts").mkdir()
    (ws / "parts" / "C2286.json").write_text(json.dumps(
        {"mpn": "KT-0603R", "lcsc": "C2286"}))
    pj = ws / "parts" / "parts.json"
    pj.write_text(json.dumps({"parts": [
        {"refdes": ["R1"], "lcsc": "C22775", "mpn": "0603WAF1000T5E"},
        {"refdes": ["D1"], "lcsc": "C2286"}]}))
    pos = tmp_path / "pos.csv"
    pos.write_text(POS)
    return ws, pj, pos


def test_bom_cpl_run_writes_distributor_boms_without_lookup(tmp_path, no_keys,
                                                           monkeypatch):
    monkeypatch.setenv("HWDE_MOUSER_API_KEY", "k")   # keyed, but run() is off

    def boom(*a, **k):
        raise AssertionError("run() must not look prices up by default")
    ws, pj, pos = _workspace(tmp_path)
    rep = bom_cpl.run(ws / "kicad" / "demo.kicad_pcb", ws / "fab", pos=pos,
                      parts_json=pj, transport=boom)
    d = rep["distributor_boms"]
    assert d["digikey"].endswith("fab/PCB-0099-A_demo_BOM_digikey.csv")
    rows = _read(d["mouser"])
    assert [r["Manufacturer Part Number"] for r in rows] == \
        ["KT-0603R", "0603WAF1000T5E"]
    assert d["cost"] is None
    rep = bom_cpl.run(ws / "kicad" / "demo.kicad_pcb", tmp_path / "elsewhere",
                      pos=pos, parts_json=pj, ws_name="custom", boards=2)
    assert Path(rep["distributor_boms"]["mouser"]).name == \
        "custom_BOM_mouser.csv"
    assert _read(rep["distributor_boms"]["mouser"])[0]["Quantity"] == "2"


def test_bom_cpl_cli_says_on_stderr_that_prices_were_not_looked_up(tmp_path):
    ws, pj, pos = _workspace(tmp_path)
    env = {k: v for k, v in os.environ.items()
           if not any(k.endswith(v2[len("HWDE_"):]) for v2 in KEY_VARS)}
    res = subprocess.run(
        [sys.executable, str(SCRIPTS / "bom_cpl.py"),
         "--pcb", str(ws / "kicad" / "demo.kicad_pcb"),
         "--out-dir", str(ws / "fab"), "--pos", str(pos),
         "--parts", str(pj), "--boards", "3"],
        capture_output=True, text=True, env=env)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "bom_cpl: digikey: prices not looked up" in res.stderr
    assert "HWDE_MOUSER_API_KEY" in res.stderr
    rep = json.loads(res.stdout)
    assert rep["distributor_boms"]["boards"] == 3
    assert (ws / "fab" / "PCB-0099-A_demo_BOM_digikey.csv").is_file()
    assert not (ws / "fab" / "PCB-0099-A_demo_BOM_cost.json").exists()


def test_standalone_cli_reads_bom_full_and_defaults_ws_name(tmp_path, no_keys):
    ws, pj, pos = _workspace(tmp_path)
    bom_cpl.run(ws / "kicad" / "demo.kicad_pcb", ws / "fab", pos=pos,
                parts_json=pj)
    out = tmp_path / "scratch"
    rc = db.main(["--bom-full", str(ws / "fab" / "BOM-full.csv"),
                  "--out-dir", str(out), "--out", str(tmp_path / "r.json")])
    rep = json.loads((tmp_path / "r.json").read_text())
    assert rc == 0 and rep["status"] == "pass"
    assert (out / "PCB-0099-A_demo_BOM_digikey.csv").is_file()
    assert db.main(["--bom-full", str(tmp_path / "missing.csv"),
                    "--out-dir", str(out), "--out",
                    str(tmp_path / "e.json")]) == 2

"""price_table: the first price stands on JLC's listed part prices, and says
which lines don't. The records are cut from JLC's answers of 2026-12-27."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import price_table  # noqa: E402
import stocklib  # noqa: E402


def rec(model, prices, sale="1", loss=0, least=0, describe="", kind="ICs"):
    return dict(componentModelEn=model, componentLibraryType="expand",
                stockCount=90000, canPresaleNumber=90000, isBuyComponent=sale,
                minPurchaseNum=1, lossNumber=loss, leastPatchNumber=least,
                describe=describe, componentTypeEn=kind,
                componentPrices=[{"startNumber": q, "productPrice": p}
                                 for q, p in prices])


JLC = {
    "C2913202": rec("ESP32-S3-WROOM-1-N16R8", [(10, 4.7709), (1, 5.4376)],
                    kind="WiFi Modules"),
    "C1525": rec("CL05B104KO5NNNC", [(1, 0.0024), (1000, 0.0018)], loss=15,
                 least=20, describe="100nF 16V X7R 0402",
                 kind="Multilayer Ceramic Capacitors MLCC - SMD/SMT"),
    "C318884": rec("TS-1187A-B-A-B", [(1, 0.02)], kind="Tactile Switches"),
    "C84681": rec("CH340C", [(1, 0.5)], sale="0"),
    "C9": rec("NOPRICE-1", []),
}
BOM = """Comment,Designator,Footprint,LCSC Part #
ESP32-S3-WROOM-1-N16R8,U1,M,C2913202
100nF,"C1,C2",C_0402_1005Metric,C1525
100nF,C3,C_0402_1005Metric,C1525
BOOT,SW1,SW,C318884
CH340C,U2,S,C84681
NOPRICE-1,U3,S,C9
LM358,U4,S,C2913202X
AMS1117,U5,S,
"""


def fetch(method, url, body=None):
    if method != "POST":
        return {"code": 404, "result": None}
    rows = [{"componentCode": c, **r} for c, r in JLC.items()
            if c == body["keyword"]]
    return {"code": 200, "data": {"componentPageInfo": {"list": rows}}}


@pytest.fixture
def bom(tmp_path, monkeypatch):
    monkeypatch.delenv("HWDE_STOCK_OFFLINE", raising=False)
    monkeypatch.setattr(stocklib, "http_fetch", fetch)
    f = tmp_path / "BOM.csv"
    f.write_text(BOM, encoding="utf-8")
    return f


def run(bom, capsys, *a):
    code = price_table.main(["--bom", str(bom), "--boards", "5", *a])
    return code, capsys.readouterr().out


def test_listed_price_carries_its_step_and_its_page(bom, capsys):
    code, out = run(bom, capsys, "--json")
    rows = {r["lcsc"]: r for r in json.loads(out)["rows"]}
    assert code == 1                          # some parts have no listed price
    assert rows["C2913202"]["unit_usd"] == 5.4376      # 5 is under the 10 step
    assert rows["C2913202"]["url"].endswith("/partdetail/C2913202")
    # two rows of one code are bought together: 3 x 5, plus 15 for attrition
    assert rows["C1525"]["buy"] == 30
    assert rows["C1525"]["refs"] == ["C1", "C2", "C3"]


def test_ten_boards_reach_the_next_price_step(bom, capsys):
    price_table.main(["--bom", str(bom), "--boards", "10", "--json"])
    rows = {r["lcsc"]: r for r in json.loads(capsys.readouterr().out)["rows"]}
    assert rows["C2913202"]["unit_usd"] == 4.7709


def test_label_for_a_value_is_priced_and_named_by_its_model(bom, capsys):
    _, out = run(bom, capsys)
    assert "| BOOT, TS-1187A-B-A-B (Tactile Switches) | 5 |" in out


def test_no_listed_price_is_never_called_listed(bom, tmp_path, capsys):
    parts = tmp_path / "parts.json"
    parts.write_text(json.dumps({"parts": [
        {"lcsc": "C84681", "mpn": "CH340C", "price": 0.6}]}))
    code, out = run(bom, capsys, "--parts", str(parts), "--extra",
                    "Shipping=50", "--extra", "Cable=14.99=https://s.example/c")
    lines = out.splitlines()
    assert code == 1
    assert [x for x in lines if x.startswith("| CH340C")][0].endswith(
        "| 3.00 | estimate |")
    assert "| Cable | | | 14.99 | [listed](https://s.example/c) |" in lines
    est = [x for x in lines if x.startswith("Still estimates:")][0]
    assert "CH340C" in est and "Shipping" in est and "Cable" not in est
    none = [x for x in lines if x.startswith("Not in the total")][0]
    assert all(n in none for n in ("NOPRICE-1", "LM358", "AMS1117"))
    assert "3 of 7 parts have the factory's listed price" in out


def test_wrong_part_gets_no_listed_price(bom, capsys):
    bom.write_text("Comment,Designator,Footprint,LCSC Part #\n"
                   "10nF,C1,C_0402_1005Metric,C1525\n", encoding="utf-8")
    code, out = run(bom, capsys)
    assert code == 1 and "listed](" not in out and "no price yet" in out


def test_top_adds_the_rest_up_and_keeps_the_total(bom, capsys):
    _, full = run(bom, capsys)
    _, short = run(bom, capsys, "--top", "1")
    total = [x for x in full.splitlines() if x.startswith("| **Total**")]
    assert total == [x for x in short.splitlines()
                     if x.startswith("| **Total**")]
    assert "| 2 more parts, each cheaper | | |" in short
    assert "NOPRICE-1" in short


def test_source_down_is_no_price_not_a_guess(bom, monkeypatch, capsys):
    def down(*a, **k):
        raise stocklib.SourceError("HTTP 503")
    monkeypatch.setattr(stocklib, "http_fetch", down)
    code, out = run(bom, capsys)
    assert code == 1 and "0 of 7 parts" in out


def test_refusals(bom, monkeypatch, capsys):
    assert run(bom, capsys, "--currency", "CA$")[0] == 2      # no rate
    assert run(bom, capsys, "--extra", "Shipping")[0] == 2
    monkeypatch.setenv("HWDE_STOCK_OFFLINE", "1")
    assert run(bom, capsys)[0] == 2

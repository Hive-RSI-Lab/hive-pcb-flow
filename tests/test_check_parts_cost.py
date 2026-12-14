"""check_parts_cost.py (D6f): cheaper-fit checks over parts.json.

Regression: d6-opus2 (usbc_ldo, main d3c199ed) kept a $2.06 SOT-223 LDO
because P2 fixed its package and tab net; the parts row's own alternates
held a $0.48 TSOT-23-5 and a $1.03 WDFN part, and its why_not_cheapest
answered only same-package candidates. Cost scored 0.

Criteria -> tests:
  - the opus2 row (trimmed copy) fails with cheaper_alternate_unanswered
    for both cross-package alternates   -> test_opus2_ldo_regression
  - answering each alternate by MPN passes; the model keeps the
    choice                               -> test_answered_alternates_pass
  - a dear pick with no why_not_cheapest -> no_cheaper_fit_check
                                         -> test_missing_why
  - within 1.5x, or no alternates: pass  -> test_within_ratio_and_no_alts
  - landed cost uses the build-qty price break plus the Extended fee /
    qty; Basic pays no fee; --target    -> test_landed_and_target
  - cheaper_considered is read; an entry without a price is an error;
    a candidate's fee follows its type (Basic, Preferred, on the BOM:
    none; unknown: as the pick)                     -> test_cheaper_considered
  - matching is by whole MPN/LCSC token, not substring or package
                                         -> test_token_match
  - counts: qty_per_board, refdes, qty; 0 is 0; none is a lower bound
                                         -> test_counts
  - bad prices or rows do not crash; --build-qty < 1 exits 2
                                         -> test_bad_input
  - price breaks: below the first break, exact break, string values
                                         -> test_price_breaks
  - the agent prompts carry the rule     -> test_prompts_name_the_rule
"""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "parts_cost", ROOT / "scripts" / "check_parts_cost.py")
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)

OPUS2_U1 = {
    "lcsc": "C638611", "mpn": "MCP1755S-3302E/DB", "package": "SOT-223-3",
    "type": "Extended", "basic": False, "price": 2.0617,
    "price_breaks": [{"qty": 1, "price": 2.0617}, {"qty": 10, "price": 1.7562}],
    "refdes": ["U1"],
    "alternates": [
        {"mpn": "NCP718AMT330TBG", "lcsc": "C603783",
         "package": "WDFN-6(2x2)", "price": 1.0309},
        {"mpn": "NCP718ASN330T1G", "lcsc": "C603785",
         "package": "TSOT-23-5", "price": 0.4787},
    ],
    "why_not_cheapest": (
        "cheaper SOT-223 3.3 V parts miss a slot number: AMS1117/AZ1117/"
        "TLV1117 dropout >=1.1 V at 300 mA (needs <=0.5 V) and tab = VOUT; "
        "AP2114H/MCP1825 VIN max 6 V < TVS clamp 10.3 V; SPX3940 needs 10 uF "
        "Al/tantalum output cap"),
}


def _row(**kw):
    r = json.loads(json.dumps(OPUS2_U1))
    r.update(kw)
    return r


def test_opus2_ldo_regression():
    out = pc.check([_row()], 5, 3.0, None)
    assert out["status"] == "fail"
    kinds = {(f["kind"], f["alternate"]) for f in out["findings"]}
    assert kinds == {("cheaper_alternate_unanswered", "NCP718AMT330TBG"),
                     ("cheaper_alternate_unanswered", "NCP718ASN330T1G")}


def test_answered_alternates_pass():
    why = OPUS2_U1["why_not_cheapest"] + (
        "; NCP718ASN330T1G TSOT-23-5: 0.59 W at 5.25 V in x 200 C/W = 118 C "
        "rise > 60 C budget; NCP718AMT330TBG WDFN-6(2x2): 0.5 mm pitch, hand rework refused "
        "in requirements.md")
    out = pc.check([_row(why_not_cheapest=why)], 5, 3.0, None)
    assert out["status"] == "pass", out["findings"]


def test_missing_why():
    out = pc.check([_row(why_not_cheapest="")], 5, 3.0, None)
    assert [f["kind"] for f in out["findings"]] == ["no_cheaper_fit_check"]
    assert out["findings"][0]["cheapest_candidate"] == "NCP718ASN330T1G"


def test_within_ratio_and_no_alts(tmp_path):
    near = _row(why_not_cheapest="", alternates=[
        {"mpn": "X", "package": "SOT-223", "price": 1.9}])
    bare = _row(why_not_cheapest="", alternates=[])
    assert pc.check([near, bare], 5, 3.0, None)["status"] == "pass"
    p = tmp_path / "parts.json"
    p.write_text(json.dumps({"parts": [near]}))
    assert pc.main(["--parts", str(p)]) == 0
    p.write_text(json.dumps({"parts": [_row()]}))
    assert pc.main(["--parts", str(p)]) == 1
    p.write_text("{")
    assert pc.main(["--parts", str(p)]) == 2


def test_landed_and_target():
    row = _row()
    assert abs(pc.landed(row, 5, 3.0) - (2.0617 + 0.6)) < 1e-9
    assert abs(pc.landed(row, 10, 3.0) - (1.7562 + 0.3)) < 1e-9
    basic = {"price": 0.01, "basic": True, "refdes": ["R1", "R2"]}
    assert pc.landed(basic, 5, 3.0) == 0.01
    out = pc.check([basic], 5, 3.0, 0.01)
    assert out["total_landed"] == 0.02
    assert [f["kind"] for f in out["findings"]] == ["over_target"]


def test_cheaper_considered():
    cand = {"mpn": "LDL1117S33R", "lcsc": "C435835", "package": "SOT-223",
            "type": "Extended", "price": 0.64}
    out = pc.check([_row(alternates=[], cheaper_considered=[cand])],
                   5, 3.0, None)
    assert [f["kind"] for f in out["findings"]] == [
        "cheaper_alternate_unanswered"]
    # unpriced entry: flagged, never a silent pass
    out = pc.check([_row(alternates=[], cheaper_considered=[
        {"mpn": "LDL1117S33R", "lcsc": "C435835"}])], 5, 3.0, None)
    assert [f["kind"] for f in out["findings"]] == ["unpriced_candidate"]
    # unpriced rule-4 alternates are drop-ins: no finding
    out = pc.check([_row(alternates=[{"mpn": "A", "lcsc": "C1"}])],
                   5, 3.0, None)
    assert out["status"] == "pass"
    # fee: Extended pays, Basic/Preferred/unknown/on-BOM do not
    on_bom = {"C9"}
    assert pc.landed({"price": 1.0, "type": "Extended"}, 5, 3.0) == 1.6
    for row in ({"price": 1.0, "type": "Basic"},
                {"price": 1.0, "type": "Preferred"},
                {"price": 1.0, "type": "Extended", "lcsc": "C9"}):
        assert pc.landed(row, 5, 3.0, on_bom) == 1.0
    assert pc.landed({"price": 1.0}, 5, 3.0, on_bom, False) == 1.0
    assert pc.landed({"price": 1.0}, 5, 3.0, on_bom, True) == 1.6
    # opus2 SMF6.0A: Extended $0.0183 pick vs an untyped $0.0228 alternate
    # is not a finding on the fee alone
    tvs = {"mpn": "SMF6.0A", "type": "Extended", "price": 0.0183,
           "alternates": [{"mpn": "SMF6.0A-B", "price": 0.0228}]}
    assert pc.check([tvs], 5, 3.0, None)["status"] == "pass"
    # 1.5x but under $0.05 apart (d6c-g3 passives): not a finding
    cap = {"mpn": "CL21", "type": "Basic", "price": 0.0275,
           "alternates": [{"mpn": "CL10", "type": "Basic", "price": 0.0082}]}
    assert pc.check([cap], 5, 3.0, None)["status"] == "pass"
    # pick $1.40 Basic vs an $0.80 Extended candidate: 0.80 + 0.6 fee is
    # not under 1.40 / 1.5, so no finding
    pick = {"mpn": "P", "price": 1.4, "type": "Basic", "cheaper_considered":
            [{"mpn": "Q", "lcsc": "C2", "price": 0.8, "type": "Extended"}]}
    assert pc.check([pick], 5, 3.0, None)["status"] == "pass"
    # same candidate already on the BOM pays no fee: now it is due
    other = {"mpn": "Q", "lcsc": "C2", "price": 0.8, "type": "Extended"}
    out = pc.check([pick, other], 5, 3.0, None)
    assert [f["kind"] for f in out["findings"]] == ["no_cheaper_fit_check"]


def test_token_match():
    sot23 = {"mpn": "AP2112K-3.3", "lcsc": "C51118", "package": "SOT-23-5"}
    assert not pc.named_in(sot23, "SOT-23-5 parts miss the dropout")
    assert pc.named_in(sot23, "AP2112K-3.3: VIN max 6 V")
    assert pc.named_in(sot23, "C51118 misses VIN")
    assert not pc.named_in({"mpn": "NCP718ASN330T1G"}, "NCP718 too hot")
    assert not pc.named_in({"mpn": "TLV7"}, "TLV755P is out")
    assert not pc.named_in({"mpn": "", "lcsc": ""}, "anything")
    assert not pc.named_in({"mpn": "AP2112K"}, "AP2112K-3.3TRG1: 6 V max")
    assert pc.named_in({"mpn": "AP2112K"}, "AP2112K-: see above; AP2112K.")


def test_counts():
    assert pc.per_board({"qty_per_board": 0, "refdes": ["R1"]}) == (0, True)
    assert pc.per_board({"refdes": ["R1", "R2"]}) == (2, True)
    assert pc.per_board({"qty": 3}) == (3, True)
    assert pc.per_board({"qty": 0}) == (0, True)
    assert pc.per_board({}) == (1, False)
    assert pc.per_board({"qty_per_board_populated": 1,
                         "qty_per_board": 2}) == (1, True)
    out = pc.check([{"price": 1.0, "type": "Basic"}], 5, 3.0, None)
    assert out["total_is_lower_bound"] is True
    out = pc.check([{"price": 1.0, "type": "Basic", "qty": 0}], 5, 3.0, 0.5)
    assert out["total_landed"] == 0 and out["status"] == "pass"


def test_bad_input(tmp_path):
    rows = [{"mpn": "A", "price": "n/a"},
            {"mpn": "B", "price": "$2.0", "price_breaks": [
                {"qty": "10", "price": "1.5"}, {"qty": None}, "x"],
             "alternates": [{"mpn": "C", "price": "bad"}],
             "cheaper_considered": ["x", {"mpn": "D", "price": 0.1}]}]
    out = pc.check(rows, 5, 3.0, None)
    assert {f["kind"] for f in out["findings"]} == {"no_cheaper_fit_check"}
    p = tmp_path / "parts.json"
    p.write_text(json.dumps({"parts": ["not a row"]}))
    assert pc.main(["--parts", str(p)]) == 2
    p.write_text(json.dumps({"parts": []}))
    assert pc.main(["--parts", str(p), "--build-qty", "0"]) == 2
    assert pc.main(["--parts", str(p)]) == 0


def test_price_breaks():
    row = {"price": 9.0, "price_breaks": [
        {"qty": 10, "price": 1.0}, {"qty": "100", "price": "$0.5"}]}
    assert pc.unit_price(row, 1) == 1.0      # below the first break
    assert pc.unit_price(row, 10) == 1.0     # exact break
    assert pc.unit_price(row, 99) == 1.0
    assert pc.unit_price(row, 100) == 0.5    # string qty and price
    assert pc.unit_price({"price": "$2.06"}, 5) == 2.06
    assert pc.unit_price({"price": "n/a"}, 5) is None
    assert pc.unit_price({"price": "nan"}, 5) is None
    assert pc.unit_price({"price": float("inf")}, 5) is None


def test_prompts_name_the_rule():
    ps = (ROOT / "agents" / "part-sourcer.md").read_text(encoding="utf-8")
    assert "scripts/check_parts_cost.py" in ps
    assert "preference" in ps
    assert "cheaper_considered" in ps and "why_not_cheapest" in ps
    ar = (ROOT / "agents" / "architect.md").read_text(encoding="utf-8")
    assert "preference" in ar

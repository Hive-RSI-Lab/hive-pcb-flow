"""parts_cost.py (D6f): cheaper-fit checks over parts.json.

Regression: d6-opus2 (usbc_ldo, main d3c199ed) kept a $2.06 SOT-223 LDO
because P2 fixed its package and tab net; the parts row's own alternates
held a $0.48 TSOT-23-5 and a $1.03 WDFN part, and its why_not_cheapest
answered only same-package candidates. Cost scored 0.

Criteria -> tests:
  - the opus2 row (trimmed copy) fails with cheaper_alternate_unanswered
    for both cross-package alternates   -> test_opus2_ldo_regression
  - answering each alternate by MPN or package passes; the model keeps
    the choice                           -> test_answered_alternates_pass
  - a dear pick with no why_not_cheapest -> no_cheaper_fit_check
                                         -> test_missing_why
  - within 1.5x, or no alternates: pass  -> test_within_ratio_and_no_alts
  - landed cost uses the build-qty price break plus the Extended fee /
    qty; Basic pays no fee; --target    -> test_landed_and_target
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
        "rise > 60 C budget; WDFN-6(2x2): 0.5 mm pitch, hand rework refused "
        "in requirements.md")
    out = pc.check([_row(why_not_cheapest=why)], 5, 3.0, None)
    assert out["status"] == "pass", out["findings"]


def test_missing_why():
    out = pc.check([_row(why_not_cheapest="")], 5, 3.0, None)
    assert [f["kind"] for f in out["findings"]] == ["no_cheaper_fit_check"]
    assert out["findings"][0]["cheapest_alternate"] == "NCP718ASN330T1G"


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


def test_prompts_name_the_rule():
    ps = (ROOT / "agents" / "part-sourcer.md").read_text(encoding="utf-8")
    assert "scripts/check_parts_cost.py" in ps
    assert "preference" in ps
    ar = (ROOT / "agents" / "architect.md").read_text(encoding="utf-8")
    assert "preference" in ar

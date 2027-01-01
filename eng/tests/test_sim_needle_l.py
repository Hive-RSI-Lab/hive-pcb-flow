"""The inductance rule for a fast load step: from package and count only."""
import pytest
import yaml

pytest.importorskip("numpy")
from eng.sim import measured, needle_l  # noqa: E402
from eng.sim.blocks import bench  # noqa: E402

DOC = yaml.safe_load(needle_l.CAPS.read_text("utf-8"))
SPEC = {"topology": "ldo", "vin": 2, "vout": 1, "iout": 1, "cout": 1e-5}


def deck(**kw):
    return str(bench("regulator", {**SPEC, **kw}))


def test_the_block_has_no_inductance_unless_asked():
    assert "Lesl" not in deck(cfast=1e-6)
    got = deck(cfast=1e-6, esl=1e-9, esl_fast=1e-9)
    assert got.count("Lesl out cl ") == got.count("Leslf out clf ") > 0
    assert "Cout out ce" not in got and "Cfast out cf " not in got


def test_every_case_finds_its_bank():
    for cid, c in DOC["cases"].items():
        for r in measured.load_case(cid)["rows"]:
            assert r.get("bank", next(iter(c["banks"]))) in c["banks"]


def test_the_table_is_the_cases_and_the_frozen_predictions():
    new = [r for r in needle_l.table() if not r["known"]]
    assert len(new) == 16
    for r in new:
        want = {x["key"]: x for x in measured.load_case(r["case"])["rows"]}
        assert r["err"][0] == pytest.approx(want[r["row"]]["err"], abs=5e-3)
        assert r["sim"][1] == pytest.approx(
            DOC["needle_2027_01_01"][r["case"]][r["row"]], rel=5e-3)
    inside = [sum(abs(r["err"][i]) <= 0.3 for r in new) for i in (0, 1)]
    assert inside == [4, 5]

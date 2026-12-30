"""The inductance rule for output ripple: from package and count only."""
import pytest

pytest.importorskip("numpy")
from eng.sim import measured, ripple_l  # noqa: E402


def test_a_bank_is_its_parts_in_parallel():
    assert ripple_l.bank_l({"1210": 2}) == pytest.approx(0.95e-9)
    assert ripple_l.bank_l({"can": 1}) == pytest.approx(4e-9)
    assert ripple_l.bank_l(None) == 0


def test_with_the_rule_off_it_is_the_ripple_the_cases_record():
    rows = {(r["case"], r["row"]): r for r in ripple_l.table()}
    want = [(c["id"], r) for c in measured.load_cases() if c.get("block")
            for r in c["rows"] if r["kind"] == "ripple" and r.get("meas")]
    assert set(rows) == {(c, r["key"]) for c, r in want}
    for c, r in want:
        assert rows[c, r["key"]]["err"][0] == pytest.approx(r["err"], abs=2e-3)

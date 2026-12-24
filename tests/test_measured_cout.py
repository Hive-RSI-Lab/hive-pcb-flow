"""The measured buck boards' output capacitance is the makers', not a fit."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import mlcc  # noqa: E402


@pytest.mark.parametrize("cid, mpn, nominal, vdc", [
    ("tps54331-evm", "CL31A476MQHNNN", 94e-6, 3.3),
    ("tps54360-evm", "CL32A476MPJNNN", 94e-6, 5.0),
    ("tps54424-evm", "GRM32ER60J107ME20", 100e-6, 1.8),
    ("tps54620-evm", "CL32A107MQVNNN", 200e-6, 3.3)])
def test_the_bucks_cout_is_the_makers_curve(cid, mpn, nominal, vdc):
    """Nominal x DC-bias fraction x fraction at 10 mVrms, all from the
    maker's sheet, so nobody can tune the input to the board."""
    case = yaml.safe_load((ROOT / "eng/sim/cases" / f"{cid}.yaml").read_text(
        encoding="utf-8"))
    row = next(r for r in mlcc.load_table() if r["match"] == mpn)
    want = nominal * mlcc._table_fraction(row, vdc) * row["ac_10mv"]
    assert case["spec"]["cout"] == pytest.approx(want, rel=2e-3)
    head = (ROOT / "eng/sim/MEASURED.md").read_text(encoding="utf-8")
    assert row["source"].split(",")[0].split()[0] in head

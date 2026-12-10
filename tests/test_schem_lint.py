"""schem_lint: counts of what makes a drawn sheet hard to read."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "tests"))

import schem_layout as sl  # noqa: E402
import schem_lint  # noqa: E402
from test_schem_layout import _fets  # noqa: E402


@pytest.mark.skipif(sl.env.find_kicad_cli() is None or shutil.which("pdftotext") is None,
                    reason="no kicad-cli or pdftotext")
def test_not_upright_counts_upside_down_transistors(tmp_path):
    path = _fets(tmp_path)
    m = schem_lint.measure(path, sl._cli())
    assert m["not_upright"] == 2 and m["examples"]["not_upright"] == ["Q1", "Q2"]
    sl.run(path)
    assert schem_lint.measure(path, sl._cli())["not_upright"] == 0

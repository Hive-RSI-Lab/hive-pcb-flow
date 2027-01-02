"""lib/mpn_value.py: the value a maker's part number spells, and the value a
Value field states (reference/mpn_values.yaml)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import mpn_value  # noqa: E402


@pytest.mark.parametrize("mpn, kind, value", [
    ("CBC3225T101KR", "L", 100e-6), ("CBC2518T1R0M", "L", 1e-6),
    ("CBC2016TR47M", "L", 0.47e-6), ("CL10A106MP8NNNC", "C", 10e-6),
    ("0402WGF1003TCE", "R", 100e3), ("0402WGJ0103TCE", "R", 10e3),
    ("0402WGF499JTCE", "R", 49.9), ("RC0402JR-07100RL", "R", 100.0)])
def test_decode(mpn, kind, value):
    got = mpn_value.decode(mpn)
    assert got["kind"] == kind and got["value"] == pytest.approx(value)
    assert got["source"]


@pytest.mark.parametrize("mpn", [None, "", "LM358", "CBC3225", "GRM", "100nF"])
def test_a_number_no_row_matches_is_not_guessed(mpn):
    assert mpn_value.decode(mpn) is None


@pytest.mark.parametrize("kind, text, value", [
    ("L", "10uH", 10e-6), ("C", "4u7", 4.7e-6), ("C", "2.2 \u03bcF", 2.2e-6),
    ("C", "C_100n_0402", 100e-9), ("L", "IND_10UH_20%", 10e-6),
    ("R", "1.2k 0603 1%", 1200.0)])
def test_stated(kind, text, value):
    assert mpn_value.stated(kind, text) == pytest.approx(value)


@pytest.mark.parametrize("kind, text", [
    ("C", "100"), ("L", "10"), ("C", "DNP"), ("C", ""), ("C", "C_10n_100n")])
def test_stated_nothing(kind, text):
    assert mpn_value.stated(kind, text) is None


def test_every_series_names_its_source():
    rows = mpn_value.load()
    assert rows
    for row in rows:
        assert row["kind"] in "RCL" and row["source"] and "v" in row["re"].groupindex

"""engcalc.parse_value on BOM-style values: a chip case code before the
value ("0805,R4K7"), R-notation ("R4K7", "4R7", "R47") and a field that is
only a case code (None). The plain values it read before read the same,
and a strap divider fed through a "0805,R4K7" pull-up reports true volts."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import engcalc  # noqa: E402
from test_straps_modules import _board, _kinds  # noqa: E402


@pytest.mark.parametrize("text,want", [
    ("0805,R4K7", 4700), ("0805 R4K7", 4700), ("0805/R4K7", 4700),
    ("0805_R4K7", 4700), ("0603,10k", 1e4), ("0402 100n", 1e-7),
    ("1206/4.7uF", 4.7e-6), ("R0402_10k", 1e4), ("1608,2K2", 2200),
    ("2512, 0R", 0), ("R4K7", 4700), ("R10K", 1e4), ("4R7", 4.7),
    ("R47", 0.47), ("R100", 0.1), ("2K2", 2200), ("1M0", 1e6)])
def test_case_code_and_r_notation(text, want):
    assert engcalc.parse_value(text) == pytest.approx(want)


@pytest.mark.parametrize("text", ["0201", "0402", "0603", "0805", "1206",
                                  "1210", "2512", "01005", "1005", "1608",
                                  "2012", "3216", "R0603", "0805,", "0805 _"])
def test_case_code_alone_is_no_value(text):
    assert engcalc.parse_value(text) is None


# Plain values and what parse_value read for them before case codes and
# R-notation: each still reads the same.
UNCHANGED = [
    ("4k7", 4700), ("4K7", 4700), ("2.2k", 2200), ("100R", 100), ("0R", 0),
    ("2R2", 2.2), ("1M", 1e6), ("1meg", 1e6), ("100nF", 1e-7),
    ("2.2u", 2.2e-6), ("10uH 8A", 1e-5), ("470uF/50V", 4.7e-4),
    ("22pF", 22e-12), ("49.9R", 49.9), ("100", 100), ("1000", 1000),
    ("10", 10), ("0", 0), ("4.7k", 4700), ("10k 1%", 1e4), ("1k;0402", 1e3),
    ("100mΩ", 0.1), ("330 ohm", 330), ("1.5m", 1.5e-3), ("12pF", 12e-12),
    ("red", None), ("", None), (None, None), ("C_*", None), ("R", None),
    ("DNP", None), ("4.7.1k", None), ("1k2.5", None)]


@pytest.mark.parametrize("text,want", UNCHANGED)
def test_plain_values_unchanged(text, want):
    got = engcalc.parse_value(text)
    assert got == pytest.approx(want) if want is not None else got is None


def _divider(tmp_path, r_up, r_down="10k"):
    """ESP-WROOM-02 IO15 (must read low) on a divider: R1 r_up to +3V3,
    R4 r_down to GND. TP1 and TP2: a way in to reset and the bootloader
    (#1633)."""
    comps = {"U1": "ESP-WROOM-02", "R1": r_up, "R4": r_down, "R2": "10k",
             "TP1": "EN", "TP2": "IO0"}
    nets = {"+3V3": [("U1", "1", "3V3"), ("R1", "2", ""), ("R2", "2", "")],
            "GND": [("U1", "9", "GND"), ("R4", "2", "")],
            "/IO15": [("U1", "15", "GPIO15"), ("R1", "1", ""),
                      ("R4", "1", "")],
            "/EN": [("U1", "3", "EN"), ("R2", "1", ""), ("TP1", "1", "")],
            "/IO0": [("U1", "18", "GPIO0"), ("TP2", "1", "")],
            "/IO2": [("U1", "17", "GPIO2")]}
    return _board(tmp_path, comps, nets)


def test_planted_case_code_pull_up_gives_true_volts(tmp_path):
    """3.3 V x 10k / (4.7k + 10k) = 2.24 V. Read as 805 ohm it was 3.05 V."""
    (v,) = _kinds(_divider(tmp_path, "0805,R4K7"))["strap_level"]
    assert v["strap"] == "IO15" and "2.24 V" in v["msg"]
    assert "4.7 k" in v["msg"] and "3.05 V" not in v["msg"]


def test_plain_value_twin_reads_the_same(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    a = _kinds(_divider(tmp_path / "a", "0805,R4K7"))["strap_level"]
    b = _kinds(_divider(tmp_path / "b", "4.7k"))["strap_level"]
    assert [x["msg"] for x in a] == [x["msg"] for x in b]


def test_case_code_pull_up_on_a_low_divider_is_quiet(tmp_path):
    """3.3 V x 1k / 5.7k = 0.58 V: low, as IO15 needs."""
    assert _divider(tmp_path, "0805,R4K7", "1k")["violations"] == []


def test_calc_arguments_still_read_plain_numbers():
    """eng_calc and soa_check read CLI numbers through parse_value; a
    number shaped like a case code ("1206") is still that number there."""
    import eng_calc
    import soa_check
    assert eng_calc.num("1206") == 1206 and eng_calc.num("4k7") == 4700
    assert soa_check._val("1608", "--at") == 1608
    assert soa_check._val("2m", "--at") == pytest.approx(2e-3)

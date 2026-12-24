"""A class-D amplifier is drawn as one: each output wired to its speaker."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
sys.path.insert(0, str(ROOT / "tests"))

import schem_layout as sl  # noqa: E402
import schem_lint as sl_  # noqa: E402
from test_schem_power_path import _box, _drawn, _joined, _saved  # noqa: E402

R, C, L = "Device:R", "Device:C", "Device:L"
PLUG = "Connector_Generic:Conn_01x02"
AMP = (["1:SDZ", "2:RINP", "3:RINN", "4:GVDD", "5:GAIN", "6:LINP", "7:LINN", "8:SYNC", "9:GND"],
       ["28:EP", "27:PVCC", "26:PVCC", "25:BSPR", "24:OUTPR", "23:GND", "22:OUTNR", "21:BSNR", "20:GND",
        "19:BSPL", "18:OUTPL", "17:GND", "16:OUTNL", "15:BSNL", "14:PVCC", "13:PVCC"])
OUTS = ("PR", "NR", "PL", "NL")


def _amp(tmp_path: Path, change: dict | None = None, nets: dict | None = None) -> Path:
    """The chip, its line input, four outputs with their filters, two speakers."""
    pins = {"1": "SDZ", "2": "RINP", "3": "RINN", "4": "GVDD", "5": "GAIN", "6": "LINP", "7": "LINN", "8": "GND", "9": "GND",
            **dict.fromkeys(("28", "23", "20", "17"), "GND"), **dict.fromkeys(("27", "26", "14", "13"), "+12V"),
            "25": "BSPR", "24": "OUTPR", "22": "OUTNR", "21": "BSNR", "19": "BSPL", "18": "OUTPL", "16": "OUTNL",
            "15": "BSNL", **(nets or {})}
    parts = {
        "U1": ("pw:CLASSD", "CLASSD", pins),
        "J1": (PLUG, "12V", {"1": "+12V", "2": "GND"}),
        "J2": ("Connector_Generic:Conn_01x03", "LINE", {"1": "IN_R", "2": "GND", "3": "IN_L"}),
        "J3": (PLUG, "LEFT", {"1": "SPK_L_P", "2": "SPK_L_N"}), "J4": (PLUG, "RIGHT", {"1": "SPK_R_P", "2": "SPK_R_N"}),
        "C1": (C, "1u", {"1": "IN_L", "2": "LINP"}), "C3": (C, "1u", {"1": "IN_R", "2": "RINP"}),
        "C2": (C, "1u", {"1": "LINN", "2": "GND"}), "C4": (C, "1u", {"1": "RINN", "2": "GND"}),
        "C5": (C, "1u", {"1": "GVDD", "2": "GND"}), "R1": (R, "20k", {"1": "GAIN", "2": "GND"}),
        "R2": (R, "100k", {"1": "SDZ", "2": "+12V"}),
        "C6": (C, "220u", {"1": "+12V", "2": "GND"}), "C7": (C, "100n", {"1": "+12V", "2": "GND"})}
    for i, x in enumerate(OUTS, 1):
        parts |= {f"L{i}": (L, "10u", {"1": f"OUT{x}", "2": f"SPK_{x[1]}_{x[0]}"}),
                  f"C{10 + i}": (C, "220n", {"1": f"BS{x}", "2": f"OUT{x}"}),
                  f"C{20 + i}": (C, "680n", {"1": f"SPK_{x[1]}_{x[0]}", "2": "GND"}),
                  f"R{20 + i}": (R, "10", {"1": f"SPK_{x[1]}_{x[0]}", "2": f"Z{x}"}),
                  f"C{30 + i}": (C, "330p", {"1": f"Z{x}", "2": "GND"})}
    return _saved(tmp_path, [_box("CLASSD", AMP)], {**parts, **(change or {})}, ("+12V", "GND"))


def _pin(sheet: sl.Sheet, ref: str, num: str) -> tuple:
    s = next(s for s in sheet.syms if s.ref == ref)
    return s.pin_page(next(p for p in s.pins if p.num == num))


def _wired(sheet: sl.Sheet, *ends: str) -> bool:
    a, b = (_pin(sheet, *e.split(".")) for e in ends)
    return _joined(sheet, a, b)


def _both(path: Path, tmp_path: Path) -> sl.Sheet:
    """The new drawing, on the same nets as the old one."""
    was = sl._partition(sl.Sheet(path)).keys()
    _out, new = _drawn(path, tmp_path)
    assert sl._partition(new).keys() == was
    return new


@pytest.fixture(scope="module")
def new(tmp_path_factory) -> sl.Sheet:
    """The plain amplifier's drawing, only looked at by the tests that share it."""
    d = tmp_path_factory.mktemp("amp")
    return _both(_amp(d), d)


def test_every_output_runs_on_a_wire_from_the_chip_to_its_speaker(new):
    ends = [("U1.24", "L1.1"), ("U1.22", "L2.1"), ("U1.18", "L3.1"), ("U1.16", "L4.1"),
            ("L1.2", "J4.1"), ("L2.2", "J4.2"), ("L3.2", "J3.1"), ("L4.2", "J3.2")]
    assert [e for e in ends if not _wired(new, *e)] == []


def test_no_row_starts_in_line_with_another_nets_pin_wire(new):
    # GAIN's pin wire ended one step before LINP's row, at one height, and
    # OUTPL's before BSPL's: the eye read each pair as one wire
    assert [g for g in sl_.gap_wires(new, sl_._segs(new)) if g[1] == g[3]] == []


def test_a_bootstrap_capacitor_is_wired_between_its_pin_and_its_output(new):
    ends = [("U1.25", "C11.1"), ("U1.24", "C11.2"), ("U1.21", "C12.1"), ("U1.22", "C12.2"),
            ("U1.19", "C13.1"), ("U1.18", "C13.2"), ("U1.15", "C14.1"), ("U1.16", "C14.2")]
    assert [e for e in ends if not _wired(new, *e)] == []


def test_the_line_input_is_wired_through_its_capacitors(new):
    ends = [("J2.1", "C3.1"), ("C3.2", "U1.2"), ("J2.3", "C1.1"), ("C1.2", "U1.6")]
    assert [e for e in ends if not _wired(new, *e)] == []


def test_the_signal_runs_left_to_right(new):
    x = {s.ref: s.at[0] for s in new.syms}
    assert x["J2"] < x["C3"] < x["U1"] < x["L1"] < x["J4"]
    assert x["L1"] == x["L2"] == x["L3"] == x["L4"]
    y = {s.ref: s.at[1] for s in new.syms}
    assert y["L1"] < y["L2"] < y["L3"] < y["L4"]


def test_the_blocks_say_which_speaker_is_which(new):
    got = {t: {s.ref for s in own} for t, own in sl._block_titles(new)}
    assert {"J4", "L1", "L2"} <= got["Right speaker"] and {"J3", "L3", "L4"} <= got["Left speaker"]
    assert {"J2", "C1", "C3"} <= got["Line input"] and "U1" in got["Class-D amplifier"]


# what the shape doesn't know, it leaves to the drawing every sheet gets
ODD = {
    "a part more on an output": ({"C40": (C, "1n", {"1": "OUTPR", "2": "GND"})}, {}),
    "a speaker's plug the other way up": ({"J4": (PLUG, "RIGHT", {"1": "SPK_R_N", "2": "SPK_R_P"})}, {}),
    "a bootstrap on another output": ({"C11": (C, "220n", {"1": "BSPR", "2": "OUTNR"}),
                                       "C12": (C, "220n", {"1": "BSNR", "2": "OUTPR"})}, {}),
    "two outputs tied together": ({}, {"22": "OUTPR"}),
    "an output with no inductor": ({"L2": None, "R40": (R, "0", {"1": "OUTNR", "2": "SPK_R_N"})}, {}),
    "a pin of the input side that leads elsewhere": ({"R1": (R, "20k", {"1": "GAIN", "2": "SDZ"})}, {}),
    "no line input": ({"C1": (C, "1u", {"1": "GND", "2": "LINP"}), "C3": (C, "1u", {"1": "GND", "2": "RINP"})}, {}),
}


@pytest.mark.parametrize("name", ODD)
def test_an_amplifier_wired_another_way_is_not_drawn_as_one(tmp_path, name):
    new = _both(_amp(tmp_path, *ODD[name]), tmp_path)
    assert "Class-D amplifier" not in {t for t, _own in sl._block_titles(new)}


def test_speakers_with_no_side_in_their_names_are_numbered(tmp_path):
    nets = {f"SPK_{x[1]}_{x[0]}": f"SPK{i}" for i, x in enumerate(OUTS)}
    change = {}
    for i, x in enumerate(OUTS, 1):
        n = nets[f"SPK_{x[1]}_{x[0]}"]
        change |= {f"L{i}": (L, "10u", {"1": f"OUT{x}", "2": n}), f"C{20 + i}": (C, "680n", {"1": n, "2": "GND"}),
                   f"R{20 + i}": (R, "10", {"1": n, "2": f"Z{x}"})}
    change |= {"J4": (PLUG, "OUT", {"1": "SPK0", "2": "SPK1"}), "J3": (PLUG, "OUT", {"1": "SPK2", "2": "SPK3"})}
    new = _both(_amp(tmp_path, change), tmp_path)
    assert {"Speaker 1", "Speaker 2"} <= {t for t, _own in sl._block_titles(new)}


def test_the_way_in_has_one_heading(tmp_path):
    """The plug's own value says power comes in; the shape says so too, with the clamp."""
    clamp = {"D1": ("Device:D_TVS", "SMBJ15A", {"1": "+12V", "2": "GND"}),
             "J1": (PLUG, "12V IN +/GND", {"1": "+12V", "2": "GND"})}
    new = _both(_amp(tmp_path, clamp), tmp_path)
    got = [{s.ref for s in own} for t, own in sl._block_titles(new) if t == "Power in"]
    assert got == [{"J1", "D1"}]

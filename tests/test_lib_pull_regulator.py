"""lib_pull names a pulled regulator whose output no pin is typed for (#1934)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import lib_pull  # noqa: E402


def _lib(tmp_path, pins, ref="U"):
    body = "".join(
        f'(pin {typ} line (at 0 0 0) (length 2.54) (name "{name}" (effects))'
        f' (number "{i}" (effects)))' for i, (name, typ) in enumerate(pins, 1))
    f = tmp_path / "x.kicad_sym"
    f.write_text(f'(kicad_symbol_lib (version 20231120) (generator "t") '
                 f'(symbol "REG" (property "Reference" "{ref}" (at 0 0 0)) '
                 f'(symbol "REG_1_1" {body})))', encoding="utf-8")
    return f


TPS70950 = [("IN", "passive"), ("GND", "power_in"), ("EN", "passive"),
            ("NC", "passive"), ("OUT", "passive")]


def _flag(tmp_path, pins, status="pulled", **kw):
    rows = [{"lcsc": "C1", "symbol": "REG", "status": status}]
    got = lib_pull._regulator_outputs(_lib(tmp_path, pins, **kw), rows)
    assert bool(got) == bool(rows[0].get("warnings"))
    return got, rows[0].get("warnings", [""])[0]


def test_a_regulator_with_a_passive_output_is_named(tmp_path):
    got, warning = _flag(tmp_path, TPS70950)
    assert got == [{"symbol": "REG", "lcsc": "C1", "output_pins": ["5"]}]
    assert "pin 5" in warning and "PWR_FLAG" in warning


@pytest.mark.parametrize("pins, kw", [
    (TPS70950[:4] + [("OUT", "power_out")], {}),        # typed already
    (TPS70950 + [("VCC", "power_in")], {}),             # a buffer, not a supply
    ([("IN+", "passive"), ("IN-", "passive"), ("GND", "power_in"),
      ("OUT", "passive")], {}),                         # an op-amp
    (TPS70950, {"ref": "J"}),                           # a connector
    (TPS70950, {"status": "exists"})])                  # not pulled now
def test_everything_else_is_quiet(tmp_path, pins, kw):
    assert _flag(tmp_path, pins, **kw)[0] == []


def test_no_library_is_quiet(tmp_path):
    rows = [{"lcsc": "C1", "symbol": "REG", "status": "pulled"}]
    assert lib_pull._regulator_outputs(tmp_path / "none.kicad_sym", rows) == []

"""datasheet_extract --validate names each supply pin with no recommended
minimum. check_ratings holds a rail's lowest volts to that figure and says
nothing about a pin without one, and none of our own boards' part files had
one (2026-12-27)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import datasheet_extract  # noqa: E402

RANGE = {"pins": ["VIN"], "kind": "voltage", "level": "recommended",
         "min": 16, "max": 36, "source": "p.4 6.3: 'VIN 16 36 V'"}


def _validate(tmp_path, rows=(), abs_max=(), **extra):
    part = {"mpn": "X1", "pinout": [
                {"pin": "1", "name": "VIN", "type": "power_in"},
                {"pin": "2", "name": "GND", "type": "ground"},
                {"pin": "3", "name": "EN", "type": "input"}],
            "abs_max": list(abs_max), "pin_ratings": list(rows), **extra}
    f = tmp_path / "C7.json"
    f.write_text(json.dumps(part), encoding="utf-8")
    return datasheet_extract.do_validate(argparse.Namespace(validate=str(f)))


def _bare(payload):
    return [pin for n in payload.get("not_judged", [])
            if n["check"] == "supply_has_a_range" for pin in n["at"]]


@pytest.mark.parametrize("rows,abs_max,want", [
    ([], [], ["1 VIN"]),
    ([RANGE], [], []),
    ([{**RANGE, "pins": ["1"]}], [], []),               # by number
    ([{**RANGE, "level": "abs_max"}], [], ["1 VIN"]),
    ([{**RANGE, "kind": "current", "source": "p.4: 'VIN 16 36 A'"}], [],
     ["1 VIN"]),
    ([{k: v for k, v in RANGE.items() if k != "min"}], [], ["1 VIN"]),
    ([{**RANGE, "pins": ["EN"]}], [], ["1 VIN"]),
    # check_ratings reads a recommended row out of abs_max too
    ([], [{"param": "Recommended VIN", "value": "16 to 36", "unit": "V"}], []),
], ids=["none", "by-name", "by-number", "abs-max", "current", "no-min",
        "other-pin", "abs-max-text"])
def test_a_supply_pin_with_no_recommended_minimum_is_named(tmp_path, rows,
                                                           abs_max, want):
    payload, code = _validate(tmp_path, rows, abs_max)
    assert code == 0, payload       # said, never failed
    assert _bare(payload) == want


def test_it_is_said_beside_a_limit_its_quote_does_not_print(tmp_path):
    payload, code = _validate(tmp_path, [{**RANGE, "pins": ["EN"], "min": 15}])
    assert code == 1 and payload["status"] == "invalid"
    assert _bare(payload) == ["1 VIN"]


def test_a_file_the_schema_refuses_is_not_read_for_ranges(tmp_path):
    payload, code = _validate(tmp_path, pinout=[{"name": "VIN"}])
    assert code == 1 and "not_judged" not in payload

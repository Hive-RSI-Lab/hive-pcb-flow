"""The ERC gate says when its 0/0 checked no pin conflicts.

lite-main (hifi-receiver-2) passed ERC 0/0 with every pulled pin typed
`passive` by lib_pin_types (no datasheet extracts), so ERC compared no
drivers or outputs at all; only a reviewer noticed (snag 13).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import gate  # noqa: E402


def _sym(name: str, types: list[str]) -> str:
    pins = "".join(f'(pin {t} line (at 0 {i} 0) (length 2.54) (name "P{i}") (number "{i}"))'
                   for i, t in enumerate(types, 1))
    return f'(symbol "{name}" (symbol "{name.split(":")[1]}_1_1" {pins}))'


def _sch(path: Path, syms: list[str], sheets: list[str] = ()) -> Path:
    sub = "".join(f'(sheet (property "Sheetfile" "{s}"))' for s in sheets)
    path.write_text(f"(kicad_sch (version 20250114) (lib_symbols {''.join(syms)}) {sub})\n")
    return path


def test_all_passive_warns(tmp_path):
    sch = _sch(tmp_path / "a.kicad_sch", [
        _sym("aiee:CH224Q", ["passive"] * 11),
        _sym("aiee:TPA3118", ["passive"] * 33),
        _sym("Device:R", ["passive"] * 2),          # 2-pin: not counted
        _sym("power:GND", ["power_in"]),            # power: not counted
    ])
    cov = gate.pin_type_coverage(sch)
    assert cov["symbols"] == 2 and cov["pins"] == 44 and cov["typed"] == 0
    assert cov["untyped"] == ["aiee:CH224Q", "aiee:TPA3118"]
    assert "checked no pin conflicts" in cov["warning"]


def test_typed_pins_anywhere_in_the_hierarchy_clear_the_warning(tmp_path):
    _sch(tmp_path / "power.kicad_sch", [
        _sym("aiee:TPS54302", ["power_in", "input", "output", "power_out"] * 2)])
    sch = _sch(tmp_path / "root.kicad_sch",
               [_sym("aiee:CH224Q", ["passive"] * 11)], sheets=["power.kicad_sch"])
    cov = gate.pin_type_coverage(sch)
    assert cov["pins"] == 19 and cov["typed"] == 8
    assert cov["untyped"] == ["aiee:CH224Q"]
    assert "warning" not in cov


def test_golden_board_is_typed():
    cov = gate.pin_type_coverage(ROOT / "tests" / "golden" / "blinky2" / "blinky2.kicad_sch")
    assert cov["typed"] > 0 and "warning" not in cov


# ---- #1605: some pins typed, most not (44 of 56 passive passed in silence)

def _ref(sym: str, ref: str) -> str:
    """The symbol with its library Reference property."""
    return sym.replace(' (symbol "', f' (property "Reference" "{ref}") (symbol "', 1)


def test_mostly_passive_ics_warn_and_the_bare_one_is_named(tmp_path):
    sch = _sch(tmp_path / "a.kicad_sch", [
        _ref(_sym("aiee:MCU", ["input"] * 12 + ["passive"] * 33), "U"),
        _ref(_sym("aiee:LDO", ["passive"] * 11), "U"),
    ])
    cov = gate.pin_type_coverage(sch)
    assert "44 of the 56 pins on the 2 ICs" in cov["warning"]
    assert len(cov["untyped_warnings"]) == 1
    assert "aiee:LDO's 11 pins" in cov["untyped_warnings"][0]


def test_well_typed_ics_do_not_warn_for_passive_connectors(tmp_path):
    """Connectors and transistors are passive by nature: neither counted in
    the share nor named."""
    sch = _sch(tmp_path / "a.kicad_sch", [
        _ref(_sym("aiee:MCU", ["input"] * 10 + ["passive"] * 10), "U"),
        _ref(_sym("aiee:HDR", ["passive"] * 40), "J"),
        _ref(_sym("aiee:BC847", ["passive"] * 3), "Q"),
    ])
    cov = gate.pin_type_coverage(sch)
    assert "warning" not in cov and "untyped_warnings" not in cov


def test_the_placed_reference_beats_the_library_one(tmp_path):
    """A pulled header can say "U" in its own symbol and be placed as J1."""
    sch = _sch(tmp_path / "a.kicad_sch", [
        _ref(_sym("aiee:MCU", ["input"] * 10), "U"),
        _ref(_sym("aiee:HDR", ["passive"] * 4), "U"),
    ])
    assert len(gate.pin_type_coverage(sch)["untyped_warnings"]) == 1
    text = sch.read_text().rstrip().removesuffix(")")
    sch.write_text(text + '(symbol (lib_id "aiee:HDR") (property "Reference" "J1")))\n')
    assert "untyped_warnings" not in gate.pin_type_coverage(sch)

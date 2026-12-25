"""Where a schematic note's box stands about its anchor, as KiCad draws it."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import schem_refdes as sr  # noqa: E402

X, Y = 100.0, 80.0


def _box(tmp_path, kind, angle, justify):
    just = f" (justify {justify})" if justify else ""
    sch = tmp_path / "s.kicad_sch"
    sch.write_text(f'(kicad_sch (version 20250114) ({kind} "ONE LONG NOTE" (at {X} {Y} {angle}) '
                   f"(effects (font (size 1.27 1.27)){just})))", encoding="utf-8")
    [(_kind, geom, _name)] = sr.Sheet(sch).statics
    return geom.bounds


@pytest.mark.parametrize("justify", ["", "top", "bottom"])
@pytest.mark.parametrize("angle", [0, 90, 180, 270])
def test_a_note_with_no_side_named_is_centred_on_its_anchor(tmp_path, angle, justify):
    x0, y0, x1, y1 = _box(tmp_path, "text", angle, justify)
    assert (x0 + x1) / 2 == pytest.approx(X)
    assert (y0 + y1) / 2 == pytest.approx(Y)
    long, short = (x1 - x0, y1 - y0) if angle % 180 == 0 else (y1 - y0, x1 - x0)
    assert long > 5 * short


def test_a_note_with_a_side_named_hangs_off_its_anchor(tmp_path):
    assert _box(tmp_path, "text", 0, "left")[0] == pytest.approx(X)
    assert _box(tmp_path, "text", 0, "right")[2] == pytest.approx(X)


def test_a_label_with_no_side_named_still_hangs_off_its_anchor(tmp_path):
    assert _box(tmp_path, "global_label", 0, "")[0] == pytest.approx(X)
    assert _box(tmp_path, "global_label", 180, "")[2] == pytest.approx(X)

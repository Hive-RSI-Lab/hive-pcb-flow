"""The text audit's idea of where a net label and a pin's number are printed."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import schem_refdes as sr  # noqa: E402

SHEET = '''(kicad_sch (version 20250114) (generator "eeschema") (paper "A4")
 (lib_symbols (symbol "T:LED"
  (symbol "LED_0_1" (rectangle (start -1.27 -1.27) (end 1.27 1.27)
   (stroke (width 0) (type default)) (fill (type none))))
  (symbol "LED_1_1"
   (pin passive line (at 0 3.81 270) (length 2.54) (name "A") (number "1"))
   (pin passive line (at 0 -3.81 90) (length 2.54) (name "K") (number "2")))))
 (label "LED_A" (at {at}) (effects (font (size 1.27 1.27)) (justify {just} bottom)))
 (symbol (lib_id "T:LED") (at 100 100 {turn}) (unit 1)
  (property "Reference" "D1" (at 110 110 0) (effects (font (size 1.27 1.27))))))
'''


def _sheet(tmp_path, at, just="left", turn=0):
    p = tmp_path / "t.kicad_sch"
    p.write_text(SHEET.format(at=at, just=just, turn=turn), encoding="utf-8")
    return sr.Sheet(p)


def test_a_net_label_is_boxed_on_its_wire_not_across_it(tmp_path):
    def label(at, just):
        return next(g for k, g, _n in _sheet(tmp_path, at, just).statics if k == "label").bounds
    level = label("50 60 0", "left")
    assert level[0] == 50 and 58 < level[1] and level[3] < 60
    upright = label("50 60 90", "left")
    assert 48 < upright[0] and upright[2] < 50 and upright[3] == 60


def test_a_name_on_the_wire_above_a_hanging_part_is_clear(tmp_path):
    # LED_A over D1, whose pin 1 hangs from the wire at y 96.19 (blinky2)
    assert sr.audit_sheet(_sheet(tmp_path, "97 96.19 0")) == []


@pytest.mark.parametrize("at,turn", [
    ("97 97.8 0", 0),       # across the pin itself
    ("95 100 0", 90),       # over a level pin, on its number
])
def test_a_name_over_a_pin_is_still_counted(tmp_path, at, turn):
    assert sr.audit_sheet(_sheet(tmp_path, at, turn=turn)) == [
        {"field": "label LED_A", "collides_with": "D1"}]

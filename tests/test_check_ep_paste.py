"""check_ep_paste on a custom-shape exposed pad (#1580 item 8): KiCad offsets
the merged anchor and primitives by the paste margin (checked against the
gerbers of KiCad 10.0.6), so a tiny anchor must not empty the paste."""
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import check_ep_paste  # noqa: E402

# the reported pad: a 0.005 mm anchor under a stroked 1.45 mm chamfered poly
POLY = ("(gr_poly (pts (xy -0.725 -0.125) (xy -0.125 -0.725) (xy 0.725 -0.725)"
        " (xy 0.725 0.725) (xy -0.725 0.725)) (width 0.1) (fill yes))")


def _paste(tmp_path, margin="", size="0.005 0.005", anchor="circle",
           prim=POLY, angle=0):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20241229) (generator "t")\n'
        f'  (footprint "x:y" (layer "F.Cu") (at 10 10 {angle})\n'
        '    (property "Reference" "U1")\n'
        f'    (pad "EP" smd custom (at 0 0 {angle}) (size {size})\n'
        f'      (layers "F.Cu" "F.Paste" "F.Mask") {margin}\n'
        f'      (options (clearance outline) (anchor {anchor}))\n'
        f'      (primitives {prim}))))\n', encoding="utf-8")
    pads, _ = check_ep_paste.load(pcb)
    return pads[0].paste_poly()


@pytest.mark.parametrize("margin,side", [
    ("", 1.55), ("(solder_paste_margin -0.1)", 1.35),
    ("(solder_paste_margin 0.1)", 1.75)])
def test_margin_offsets_the_merged_shape(tmp_path, margin, side):
    x0, y0, x1, y1 = _paste(tmp_path, margin).bounds
    assert (x1 - x0, y1 - y0) == pytest.approx((side, side), abs=0.01)


def test_ratio_uses_the_anchors_x_size_on_every_side(tmp_path):
    p = _paste(tmp_path, "(solder_paste_margin_ratio -0.15)",
               size="1 0.2", anchor="rect")
    x0, y0, x1, y1 = p.bounds
    assert (x1 - x0, y1 - y0) == pytest.approx((1.25, 1.25), abs=0.01)


def test_margin_past_the_shape_leaves_no_paste(tmp_path):
    assert _paste(tmp_path, "(solder_paste_margin -0.8)").is_empty


def test_non_poly_primitives_and_rotation(tmp_path):
    p = _paste(tmp_path, prim="(gr_rect (start 0 -0.5) (end 2 0.5) (width 0)"
                              " (fill yes))", angle=90)
    assert p.bounds == pytest.approx((9.5, 8.0, 10.5, 10.0), abs=0.01)

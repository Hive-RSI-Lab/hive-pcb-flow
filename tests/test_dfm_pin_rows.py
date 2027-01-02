"""dfm_check's pin_rows family (scripts/lib/pin_rows.py): a header whose holes are
too far off their line, and a box header's key drawn on the wrong side."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in ("scripts", "scripts/lib", "tests/golden/mutations"):
    sys.path.insert(0, str(ROOT / p))

import dfm_check  # noqa: E402
import header_off_its_line as off  # noqa: E402
import key_gap_away_from_pin_1 as key  # noqa: E402
import mutlib  # noqa: E402
import pin_rows  # noqa: E402

GOLDEN = ROOT / "tests" / "golden" / "blinky2" / "blinky2.kicad_pcb"


def _planted(tmp_path, plant, **how):
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text(plant.surgery(mutlib.load_golden("blinky2"), **how)[0],
                   encoding="utf-8")
    return pin_rows.check(pcb)


def test_the_golden_board_is_quiet():
    vios, facts = pin_rows.check(GOLDEN)
    assert vios == [] and facts["pin_headers"] == 1     # the 1x04


def test_holes_too_far_off_the_line(tmp_path):
    (v,), _ = _planted(tmp_path, off)
    assert (v["kind"], v["severity"], v["refs"], v["pos"]) == (
        "pin_row_off_line", "warning", ["J90"], [118.0, 137.5])
    assert (v["shift_mm"], v["room_mm"]) == (0.254, 0.064)
    assert "0.25 mm to each side" in v["msg"] and "1 mm hole" in v["msg"]


@pytest.mark.parametrize("how", [
    {"shift": 0}, {"shift": 0.127},         # a header that holds itself
    {"hole": 1.45},                         # a hole the shift still fits
    {"lib": "Connector_RJ:RJ45_Conn"}, {"lib": "Coil:L_Spiral"},
], ids=str)
def test_rows_a_header_goes_into(tmp_path, how):
    assert _planted(tmp_path, off, **how)[0] == []


def test_the_room_of_a_square_pin():
    """A pin that far off the middle has two corners on the hole's wall."""
    at = pin_rows.room(1.1)
    assert (at + 0.32) ** 2 + 0.32 ** 2 == pytest.approx(0.55 ** 2)


@pytest.mark.parametrize("away, named", [
    (("F.SilkS", "F.Fab"), ["print", "Fab drawing"]),
    (("F.SilkS",), ["print"]), (("F.Fab",), ["Fab drawing"])])
def test_a_key_drawn_away_from_pin_1(tmp_path, away, named):
    (v,), _ = _planted(tmp_path, key, away=away)
    assert (v["kind"], v["severity"], v["refs"], v["drawn_on"]) == (
        "key_gap_wrong_side", "warning", ["J90"], named)


@pytest.mark.parametrize("how", [
    {"away": ()}, {"lib": "Connector_RJ:RJ45_Conn"}], ids=str)
def test_keys_left_alone(tmp_path, how):
    assert _planted(tmp_path, key, **how)[0] == []


def test_dfm_check_runs_the_family(tmp_path):
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text(off.surgery(mutlib.load_golden("blinky2"))[0],
                   encoding="utf-8")
    assert "pin_rows" in dfm_check.DFM_FAMILIES
    rest = ",".join(f for f in dfm_check.DFM_FAMILIES if f != "pin_rows")
    rep = dfm_check.run(pcb, skip=rest.split(","))
    assert "pin_row_off_line" in [v.get("kind") for v in rep["violations"]]

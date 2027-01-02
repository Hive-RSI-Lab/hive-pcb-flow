"""dfm_check's plot_settings family (scripts/lib/plot_settings.py): plot choices
saved in the board file that spoil the Gerbers, and a print in its mask's colour."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in ("scripts", "scripts/lib", "tests/golden/mutations"):
    sys.path.insert(0, str(ROOT / p))

import dfm_check  # noqa: E402
import drawing_on_every_layer as on_all  # noqa: E402
import gerbers_from_another_origin as moved  # noqa: E402
import mutlib  # noqa: E402
import plot_settings as ps  # noqa: E402
import plot_without_back_mask as left  # noqa: E402
import white_print_on_white as white  # noqa: E402

TEXT = mutlib.load_golden("blinky2")


def _check(tmp_path, text):
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text(text, encoding="utf-8")
    return ps.check(pcb)


def _planted(tmp_path, plant, **how):
    return _check(tmp_path, plant.surgery(TEXT, **how)[0])


def test_the_golden_board_is_quiet(tmp_path):
    assert _check(tmp_path, TEXT) == ([], {})


@pytest.mark.parametrize("numbers, layers", [
    ((3,), ["B.Mask"]), ((0, 25), ["F.Cu", "Edge.Cuts"])])
def test_a_layer_left_out(tmp_path, numbers, layers):
    (v,), _ = _planted(tmp_path, left, numbers=numbers)
    assert (v["kind"], v["severity"], v["layers"]) == (
        ps.LEFT_OUT, "warning", layers)
    assert " and ".join(layers) in v["msg"] and "Plot window" in v["msg"]


def test_paste_and_print_left_out_are_only_listed(tmp_path):
    vios, facts = _planted(tmp_path, left, numbers=(7, 13, 15))
    assert vios == []
    assert facts == {"plot_leaves_out": ["F.Paste", "B.Paste", "B.SilkS"]}


def test_a_drawing_on_every_layer(tmp_path):
    (v,), _ = _planted(tmp_path, on_all)
    assert (v["kind"], v["layers"]) == (ps.ON_ALL, ["F.Fab"])


def test_the_outline_on_every_layer(tmp_path):
    """Plotted onto the others, the outline needs no file of its own."""
    text = left.surgery(TEXT, numbers=(25,))[0]
    assert _check(tmp_path, on_all.surgery(text, number=25)[0])[0] == []
    old = text.replace("(plotframeref no)",
                       "(excludeedgelayer false)\n(plotframeref no)")
    assert old != text and _check(tmp_path, old)[0] == []


def test_gerbers_from_another_origin(tmp_path):
    (v,), _ = _planted(tmp_path, moved)
    assert (v["kind"], v["pos"]) == (ps.ORIGIN, [100.0, 150.0])


@pytest.mark.parametrize("how", [
    {"use": "no"}, {"at": None}, {"at": (0, 0)}], ids=str)
def test_origins_that_line_up(tmp_path, how):
    assert _planted(tmp_path, moved, **how)[0] == []


@pytest.mark.parametrize("silk, mask", [
    ("White", "White"), ("#FFFFFFFF", "#F0F0F0D4"), ("Black", "#101010")])
def test_a_print_nobody_can_read(tmp_path, silk, mask):
    vios, _ = _planted(tmp_path, white, silk=silk, mask=mask)
    assert [(v["kind"], v["layer"]) for v in vios] == [
        (ps.COLOUR, "F.SilkS"), (ps.COLOUR, "B.SilkS")]


@pytest.mark.parametrize("silk, mask", [
    ("White", "Blue"), ("Black", "White"), ("White", "Not specified"),
    ("Not specified", "Not specified"), ("Warm grey", "#808080")])
def test_a_print_that_can_be_read(tmp_path, silk, mask):
    assert _planted(tmp_path, white, silk=silk, mask=mask)[0] == []


def test_a_board_without_plot_settings(tmp_path):
    bare = TEXT.replace(ps.block(TEXT, "pcbplotparams"), "")
    vios, facts = _check(tmp_path, bare)
    assert vios == [] and "no saved plot settings" in facts["not_judged"][0]


def test_dfm_check_runs_the_family(tmp_path):
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text(left.surgery(TEXT)[0], encoding="utf-8")
    rest = [f for f in dfm_check.DFM_FAMILIES if f != "plot_settings"]
    assert len(rest) + 1 == len(dfm_check.DFM_FAMILIES)
    rep = dfm_check.run(pcb, skip=rest)
    assert ps.LEFT_OUT in [v.get("kind") for v in rep["violations"]]

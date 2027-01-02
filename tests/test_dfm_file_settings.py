"""dfm_check's plot_settings family, second half (scripts/lib/file_settings.py): every
saved setting of the board file against a list of good values."""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in ("scripts", "scripts/lib", "tests/golden/mutations"):
    sys.path.insert(0, str(ROOT / p))

import copper_names_swapped as named  # noqa: E402
import dfm_check  # noqa: E402
import file_settings as fs  # noqa: E402
import gerbers_with_drawing_sheet as sheet  # noqa: E402
import mask_over_every_pad as over  # noqa: E402
import mask_webs_left_out as webs  # noqa: E402
import mutlib  # noqa: E402
import plated_edges_without_copper as plated  # noqa: E402

TEXT = mutlib.load_golden("blinky2")
CASTELLATED = ROOT / "tests/fixtures/castellated/castellated_edge.kicad_pcb"


def _check(tmp_path, text):
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text(text, encoding="utf-8")
    return fs.check(pcb)


def _planted(tmp_path, plant, **how):
    return _check(tmp_path, plant.surgery(TEXT, **how)[0])[0]


@pytest.mark.parametrize("board", ["blinky2", "rf4", "usbbuck4"])
def test_the_golden_boards_are_quiet(board):
    assert fs.check(ROOT / f"tests/golden/{board}/{board}.kicad_pcb") == ([], {})


@pytest.mark.parametrize("key, old, new, says", [
    ("plotframeref", "no", "yes", "title block"),
    ("psnegative", "no", "yes", "negative"),
    ("outputformat", "1", "4", "PDF"), ("outputformat", "1", "9", "format 9")])
def test_a_plot_setting_that_spoils_every_file(tmp_path, key, old, new, says):
    (v,) = _planted(tmp_path, sheet, key=key, old=old, new=new)
    assert (v["kind"], v["severity"], v["setting"]) == (fs.SPOILS, "warning", key)
    assert says in v["msg"] and "Plot window" in v["msg"]


@pytest.mark.parametrize("key, old, new", [
    ("usegerberattributes", "yes", "no"), ("usegerberextensions", "no", "yes"),
    ("subtractmaskfromsilk", "no", "yes"), ("plotpadnumbers", "no", "yes"),
    ("plotframeref", "no", "false")])
def test_settings_that_keep_the_picture(tmp_path, key, old, new):
    assert _planted(tmp_path, sheet, key=key, old=old, new=new) == []


@pytest.mark.parametrize("digits, named", [("5", False), ("6", False), ("4", True)])
def test_the_digits_in_a_gerber(tmp_path, digits, named):
    # 5 is the other choice KiCad's Plot window gives: its last digit is 10 nm
    old = re.search(r"\(gerberprecision \d\)", TEXT)
    text = (TEXT.replace(old[0], f"(gerberprecision {digits})") if old else
            TEXT.replace("(pcbplotparams", f"(pcbplotparams (gerberprecision {digits})", 1))
    assert f"(gerberprecision {digits})" in text
    vios = _check(tmp_path, text)[0]
    assert [v["settings"] for v in vios] == ([[["gerberprecision", digits]]] if named else [])


@pytest.mark.parametrize("mm, kinds", [
    ("-0.15", [fs.COVERS]), ("-0.01", [fs.COVERS]), ("0", []), ("0.05", []),
    ("0.1", []), ("0.3", [fs.UNUSUAL])])
def test_the_mask_expansion(tmp_path, mm, kinds):
    vios = _planted(tmp_path, over, mm=mm)
    assert [v["kind"] for v in vios] == kinds
    assert [v["severity"] for v in vios] == [
        "error" if k == fs.COVERS else "warning" for k in kinds]


@pytest.mark.parametrize("line, named", [
    ("solder_mask_min_width 0.4", True), ("solder_mask_min_width 0.1", False),
    ("pad_to_paste_clearance -0.3", True), ("pad_to_paste_clearance -0.05", False),
    ("pad_to_paste_clearance_ratio -0.4", True),
    ("pad_to_paste_clearance_ratio -0.1", False),
    ("tenting none", False), ("capping yes", False)])
def test_any_other_setting(tmp_path, line, named):
    vios = _planted(tmp_path, webs, line=line)
    assert [v["settings"] for v in vios] == ([[line.split()]] if named else [])


def test_odd_settings_come_in_one_finding(tmp_path):
    text = webs.surgery(TEXT)[0].replace("(disableapertmacros no)",
                                         "(disableapertmacros yes)")
    (v,), _ = _check(tmp_path, text)
    assert dict(v["settings"]) == {"solder_mask_min_width": "0.4",
                                   "disableapertmacros": "yes"}


def test_a_setting_the_list_does_not_know(tmp_path):
    vios, facts = _check(tmp_path, webs.surgery(TEXT, line="new_in_kicad_12 yes")[0])
    assert vios == [] and facts == {"settings_not_known": ["new_in_kicad_12"]}


@pytest.mark.parametrize("option", [
    "edge_plating yes", "castellated_pads yes", "edge_connector yes",
    "edge_connector bevelled"])
def test_a_stack_option_the_board_has_no_copper_for(tmp_path, option):
    (v,) = _planted(tmp_path, plated, option=option)
    assert (v["kind"], [v["setting"], v["value"]]) == (fs.UNUSED, option.split())


def _with(text, item):
    return text.rstrip().removesuffix(")") + item + ")\n"


def test_edge_plating_with_copper_to_the_edge(tmp_path):
    text = plated.surgery(TEXT)[0]
    x, y = map(float, re.search(
        r'\(gr_(?:rect|line)\s+\(start ([\d.]+) ([\d.]+)\)(?:(?!\(gr_).)*?"Edge\.Cuts"',
        text, re.S).groups())
    track = (f'(segment (start {x} {y}) (end {x + 2} {y + 2}) (width 0.5) '
             '(layer "F.Cu") (net 0) (uuid "00000000-0000-4000-8000-0000000000e1"))')
    assert _check(tmp_path, _with(text, track))[0] == []


def test_an_edge_connector_with_its_fingers(tmp_path):
    text = plated.surgery(TEXT, option="edge_connector bevelled")[0]
    b = fs.geom.load_board(ROOT / "tests/golden/blinky2/blinky2.kicad_pcb")
    x0, y0, x1, _ = b.outline.bounds
    pads = "".join(f'(pad "{i}" smd rect (at {i * 1.5} 0) (size 1 2) '
                   '(layers "F.Cu" "F.Mask"))' for i in range(4))
    card = (f'(footprint "card" (layer "F.Cu") (at {(x0 + x1) / 2} {y0 + 1.3})'
            f'(property "Reference" "J9" (at 0 0) (layer "F.SilkS")){pads})')
    assert _check(tmp_path, _with(text, card))[0] == []


@pytest.mark.parametrize("marked", [True, False])
def test_castellated_pads_that_are_there(tmp_path, marked):
    text = CASTELLATED.read_text(encoding="utf-8")
    if not marked:
        text = text.replace("(property pad_prop_castellated)", "")
    text = re.sub(r"\(setup\b", "(setup (stackup (castellated_pads yes))", text, count=1)
    assert "castellated_pads yes" in text
    assert _check(tmp_path, text)[0] == []


def test_the_stack_s_own_numbers(tmp_path):
    text = plated.surgery(TEXT, option="edge_plating no")[0]
    (v,), _ = _check(tmp_path, text.replace("(epsilon_r 4.5)", "(epsilon_r 45)"))
    assert v["settings"] == [["dielectric 1 epsilon_r", "45"]]


def test_dfm_check_runs_it(tmp_path):
    pcb = tmp_path / "blinky2.kicad_pcb"
    pcb.write_text(over.surgery(TEXT)[0], encoding="utf-8")
    rest = [f for f in dfm_check.DFM_FAMILIES if f != "plot_settings"]
    rep = dfm_check.run(pcb, skip=rest)
    assert fs.COVERS in [v.get("kind") for v in rep["violations"]]


@pytest.mark.parametrize("front, back, wrong", [
    ("Bottom", "Top", 2), ("bottom_copper", "B.Cu copper", 1), ("Dessous", "Dessus", 2),
    ("BOT", "L2TOP", 2), ("Top", "Bottom", 0), ("Dessus", "Dessous", 0),
    ("TopCu", "BottomCu", 0), ("Signal", "GND", 0), ("Top, seen from bottom", "GND", 0)])
def test_a_copper_layer_called_the_other_side(tmp_path, front, back, wrong):
    vios = _planted(tmp_path, named, front=front, back=back)
    assert [(v["kind"], v["severity"], len(v["names"])) for v in vios] == (
        [(fs.NAMED, "warning", wrong)] if wrong else [])
    if wrong:
        assert f'F.Cu is the front and is called "{front}"' in vios[0]["msg"]


def test_a_print_layer_called_the_other_side(tmp_path):
    text = TEXT.replace('"F.Silkscreen"', '"Bottom Overlay"', 1)
    (v,) = _check(tmp_path, text)[0]
    assert v["names"] == [["F.SilkS", "Bottom Overlay"]]


@pytest.mark.parametrize("names, wrong", [
    (("L1", "L2GND", "L3PWR", "L4"), False), (("L1", "L3PWR", "L2GND", "L4"), True),
    (("L1", "GND", "PWR", "L4"), False), (("L4", "GND", "PWR", "L1"), True),
    (("Layer 1", "Layer 2", "Layer 2", "Layer 4"), True)])
def test_copper_layers_numbered_out_of_order(names, wrong):
    rows = zip((0, 4, 6, 2), ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu"), names)
    text = "(kicad_pcb (layers " + " ".join(
        f'({n} "{k}" signal "{own}")' for n, k, own in rows) + "))"
    got = fs.wrong_names(text)
    assert bool(got) == wrong
    assert not wrong or "out of order" in got[0]


def test_layer_names_of_an_old_file():
    # KiCad 5 writes a renamed copper layer's own name alone
    old = "(kicad_pcb (layers (0 {} signal) (31 {} signal hide) (36 B.SilkS user hide)))"
    assert fs.layer_names(old.format("F.Cu", "B.Cu")) == {}
    assert fs.wrong_names(old.format("Top", "Bottom")) is None
    assert fs.wrong_names(old.format("Bottom", "Top"))[1] == [["F.Cu", "Bottom"],
                                                            ["B.Cu", "Top"]]

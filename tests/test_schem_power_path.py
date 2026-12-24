"""schem_layout: a step-down converter's main power path, a battery boost's and
a battery node's with load sharing, each as one wired line."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import schem_layout as sl  # noqa: E402
import schem_lint as lint  # noqa: E402
import schlib  # noqa: E402

R, C, L, D = "Device:R", "Device:C", "Device:L", "Device:D_Zener"
TP, JACK = "Connector:TestPoint", "Connector:Conn_01x02_Pin"
LINE = ["J1", "F1", "Q1", "U1", "L1", "J2"]
UP = ["J1", "C1", "U1", "C2", "U2", "C11", "J4"]
SHARE = ["J1", "D3", "C3", "U3", "C4"]      # the input's way to the output
CELL = ["J1", "U2", "C2", "Q1", "J2"]       # the battery's line, charger to cell


BUCK = (["1:BST", "2:VIN", "3:EN", "4:RT"], ["8:SW", "7:GND", "6:COMP", "5:FB"])
CHARGER = (["1:IN", "2:ILIM", "3:ISET", "4:BAT"], ["10:OUT", "9:CHG", "8:PGOOD", "7:TMR", "6:VSS"])
PLAIN = (CHARGER[0], ["10:OUT", "7:TMR", "6:VSS"])
JACK_L = (["1:VCC", "2:GND"], [])         # its pins look left, as many jacks are drawn
BOOST = (["1:FB", "2:EN", "3:VIN"], ["6:VOUT", "5:SW", "4:GND"])
DETECT = (["1:VOUT", "2:VSS", "3:VIN"], [])
TAPS = ([], ["1:1", "2:2", "3:3", "4:4", "5:5", "6:6"])

USB = (["1:GND", "2:VBUS", "3:SBU2", "4:CC1", "5:DN2", "6:DP1", "7:DN1", "8:DP2", "9:SBU1", "10:CC2",
        "11:VBUS", "12:GND"], [])
CELLS = (["1:STAT", "2:VSS", "3:VBAT"], ["5:PROG", "6:NC", "4:VDD"])
LDO = (["1:VIN", "2:GND", "3:EN"], ["5:VOUT", "4:NC"])
SURGE = (["1:IO1", "2:GND", "3:IO2"], ["6:IO1", "5:VBUS", "4:IO2"])


def _box(name: str = "BUCK", sides: tuple = BUCK) -> str:
    """A part drawn as a box, its pins in rows from the top of each side."""
    pins = []
    font = "(effects (font (size 1.27 1.27)))"
    for x, turn, side in ((-7.62, 0, sides[0]), (7.62, 180, sides[1])):
        for i, pin in enumerate(side):
            num, pname = pin.split(":")
            pins.append(f'(pin passive line (at {x} {round(5.08 - 2.54 * i, 2)} {turn}) (length 2.54)'
                        f' (name "{pname}" {font}) (number "{num}" {font}))')
    foot = round(5.08 - 2.54 * max(map(len, sides)), 2)
    props = "".join(f'(property "{k}" "{v}" (at 0 {y} 0) {font})'
                    for k, v, y in (("Reference", "U", 10.16), ("Value", name, foot - 2.54)))
    return (f'(symbol "{name}" (exclude_from_sim no) (in_bom yes) (on_board yes) {props}'
            f'(symbol "{name}_0_1" (rectangle (start -5.08 7.62) (end 5.08 {foot})'
            ' (stroke (width 0.254) (type default)) (fill (type background))))'
            f'(symbol "{name}_1_1" {" ".join(pins)}))')


def _saved(tmp_path: Path, boxes: list[str], parts: dict, rails: tuple) -> Path:
    """The parts on a sheet of their own, every pin on its net by name."""
    (tmp_path / "pw.kicad_sym").write_text(
        "(kicad_symbol_lib (version 20241209) (generator test)\n" + "\n".join(boxes) + ")\n",
        encoding="utf-8")
    (tmp_path / "sym-lib-table").write_text(
        '(sym_lib_table (version 7)\n (lib (name "pw") (type "KiCad")'
        ' (uri "${KIPRJMOD}/pw.kicad_sym") (options "") (descr "")))\n', encoding="utf-8")
    schlib.use_project_libs(tmp_path)
    s = schlib.Sheet("b")
    for i, (ref, part) in enumerate((r, p) for r, p in parts.items() if p):
        lib, value, nets = part
        s.add_component(lib, ref, value, (50.8 + 38.1 * (i % 9), 50.8 + 38.1 * (i // 9)))
        s.wire_pins(ref, nets)
    for i, name in enumerate(rails):
        s.power_flag(name, (50.8 + 25.4 * i, 254.0), sym=f"power:{name}")
    return s.save(tmp_path, readable=False)


def _buck(tmp_path: Path, change: dict | None = None) -> Path:
    """An input connector, a fuse, a reverse-polarity transistor, a converter
    with its small parts, its inductor and the output connector."""
    parts = {
        "J1": (JACK, "IN", {"1": "VRAW", "2": "GND"}),
        "F1": ("Device:Fuse", "5A", {"1": "VRAW", "2": "VFUSED"}),
        "Q1": ("Device:Q_PMOS", "PMOS", {"D": "VFUSED", "G": "QGATE", "S": "+12V"}),
        "R1": (R, "100k", {"1": "QGATE", "2": "GND"}),
        "D2": (D, "15V", {"1": "+12V", "2": "QGATE"}),
        "U1": ("pw:BUCK", "BUCK", {"1": "BST", "2": "+12V", "3": "EN", "4": "RT",
                                   "5": "FB", "6": "COMP", "7": "GND", "8": "SW"}),
        **{f"C{i}": (C, "4.7u", {"1": "+12V", "2": "GND"}) for i in range(4, 10)},
        "R2": (R, "105k", {"1": "+12V", "2": "EN"}), "R3": (R, "24k", {"1": "EN", "2": "GND"}),
        "R4": (R, "200k", {"1": "RT", "2": "GND"}),
        "C1": (C, "100n", {"1": "BST", "2": "SW"}),
        "L1": (L, "6.8u", {"1": "SW", "2": "+5V"}),
        "R9": (R, "22", {"1": "SW", "2": "SNUB"}), "C16": (C, "470p", {"1": "SNUB", "2": "GND"}),
        "R5": (R, "75k", {"1": "COMP", "2": "CZ"}), "C2": (C, "3.3n", {"1": "CZ", "2": "GND"}),
        "C3": (C, "10p", {"1": "COMP", "2": "GND"}),
        "R6": (R, "105k", {"1": "+5V", "2": "FB"}), "R7": (R, "20k", {"1": "FB", "2": "GND"}),
        "C10": (C, "22u", {"1": "+5V", "2": "GND"}), "C11": (C, "22u", {"1": "+5V", "2": "GND"}),
        "R8": (R, "2.2k", {"1": "+5V", "2": "LEDA"}),
        "D1": ("Device:LED", "GREEN", {"2": "LEDA", "1": "GND"}),
        "J2": (JACK, "OUT", {"1": "+5V", "2": "GND"}),
        "TP2": (TP, "SW", {"1": "SW"}), "TP4": (TP, "FB", {"1": "FB"}),
        "TP5": (TP, "EN", {"1": "EN"}),
        **(change or {})}
    return _saved(tmp_path, [_box()], parts, ("+12V", "+5V", "GND"))


def _boost(tmp_path: Path, change: dict | None = None) -> Path:
    """A connector, a battery charger with its lamps and its battery, a
    converter that steps the shared rail up, and the output connector."""
    parts = {
        "J1": (JACK, "IN", {"1": "VBUS", "2": "GND"}),
        "C1": (C, "4.7u", {"1": "VBUS", "2": "GND"}), "C4": (C, "100n", {"1": "VBUS", "2": "GND"}),
        "U1": ("pw:CHARGER", "CHARGER", {"1": "VBUS", "2": "ILIM", "3": "ISET", "4": "VBAT", "6": "GND",
                                         "7": "TMR", "8": "PGOOD", "9": "CHG", "10": "VSYS"}),
        "R1": (R, "1.1k", {"1": "ILIM", "2": "GND"}), "R2": (R, "1k", {"1": "ISET", "2": "GND"}),
        "R3": (R, "47k", {"1": "TMR", "2": "GND"}),
        "J2": (JACK, "CELL", {"1": "VBAT", "2": "GND"}),
        "C3": (C, "4.7u", {"1": "VBAT", "2": "GND"}),
        "R5": (R, "1k", {"1": "VSYS", "2": "CHG_A"}),
        "D1": ("Device:LED", "RED", {"2": "CHG_A", "1": "CHG"}),
        "R8": (R, "100k", {"1": "VSYS", "2": "CHG"}),
        "R6": (R, "1k", {"1": "VSYS", "2": "DONE_A"}),
        "D2": ("Device:LED", "GREEN", {"2": "DONE_A", "1": "DONE_K"}),
        "Q1": ("Device:Q_NMOS", "NMOS", {"D": "DONE_K", "G": "CHG", "S": "PGOOD"}),
        "C2": (C, "4.7u", {"1": "VSYS", "2": "GND"}), "C10": (C, "10u", {"1": "VSYS", "2": "GND"}),
        "U2": ("pw:BOOST", "BOOST", {"1": "FB", "2": "EN", "3": "VSYS", "4": "GND", "5": "SW", "6": "+5V"}),
        "R9": (R, "100k", {"1": "VSYS", "2": "EN"}),
        "L1": (L, "1u", {"1": "VSYS", "2": "SW"}),
        "R10": (R, "732k", {"1": "+5V", "2": "FB"}), "R11": (R, "100k", {"1": "FB", "2": "GND"}),
        "C11": (C, "22u", {"1": "+5V", "2": "GND"}), "C12": (C, "22u", {"1": "+5V", "2": "GND"}),
        "J4": (JACK, "OUT", {"1": "+5V", "2": "GND"}),
        **(change or {})}
    return _saved(tmp_path, [_box("CHARGER", CHARGER), _box("PLAIN", PLAIN), _box("BOOST", BOOST),
                             _box("JACK_L", JACK_L), _box("DETECT", DETECT), _box("TAPS", TAPS)], parts,
                  ("VBUS", "+5V", "GND"))


def _share(tmp_path: Path, change: dict | None = None) -> Path:
    """A USB connector, a battery charger with its lamp and its cell, a diode
    and a transistor that share the load, and the regulator they feed."""
    parts = {
        "J1": ("pw:USB", "USB", {"1": "GND", "2": "VBUS", "3": "NC", "4": "CC1", "5": "USB_DM",
                                 "6": "USB_DP", "7": "USB_DM", "8": "USB_DP", "9": "NC", "10": "CC2",
                                 "11": "VBUS", "12": "GND"}),
        "R1": (R, "5.1k", {"1": "CC1", "2": "GND"}), "R2": (R, "5.1k", {"1": "CC2", "2": "GND"}),
        "D1": (D, "5V", {"1": "VBUS", "2": "GND"}),
        "C1": (C, "4.7u", {"1": "VBUS", "2": "GND"}), "R5": (R, "100k", {"1": "VBUS", "2": "GND"}),
        "U4": ("pw:SURGE", "SURGE", {"1": "USB_DP", "2": "GND", "3": "USB_DM", "4": "USB_DM",
                                     "5": "VBUS", "6": "USB_DP"}),
        "U2": ("pw:CELLS", "CELLS", {"1": "STAT", "2": "GND", "3": "VBAT", "4": "VBUS", "5": "PROG",
                                     "6": "NC"}),
        "R3": (R, "5.1k", {"1": "PROG", "2": "GND"}),
        "R4": (R, "1k", {"1": "VBUS", "2": "LAMP"}),
        "D2": ("Device:LED", "RED", {"2": "LAMP", "1": "STAT"}),
        "C2": (C, "4.7u", {"1": "VBAT", "2": "GND"}),
        "J2": (JACK, "CELL", {"1": "VBAT", "2": "GND"}),
        "R6": (R, "1M", {"1": "VBAT", "2": "SENSE"}), "R7": (R, "1M", {"1": "SENSE", "2": "GND"}),
        "C5": (C, "100n", {"1": "SENSE", "2": "GND"}), "TP1": (TP, "SENSE", {"1": "SENSE"}),
        "TP2": (TP, "STAT", {"1": "STAT"}),
        "Q1": ("Device:Q_PMOS", "PMOS", {"G": "VBUS", "D": "VBAT", "S": "VSYS"}),
        "D3": ("Device:D_Schottky", "1A", {"2": "VBUS", "1": "VSYS"}),
        "C3": (C, "1u", {"1": "VSYS", "2": "GND"}),
        "U3": ("pw:LDO", "LDO", {"1": "VSYS", "2": "GND", "3": "VSYS", "4": "NC", "5": "+3V3"}),
        "C4": (C, "1u", {"1": "+3V3", "2": "GND"}),
        **(change or {})}
    return _saved(tmp_path, [_box("USB", USB), _box("CELLS", CELLS), _box("LDO", LDO), _box("SURGE", SURGE)],
                  parts, ("VBUS", "+3V3", "GND"))


def _power_of(path: Path):
    sheet = sl.Sheet(path)
    return next((m for s in sheet.syms if (m := sl._layout_power(sheet, s))), None)


def _drawn(path: Path, tmp_path: Path) -> tuple[Path, sl.Sheet]:
    text = sl.redraw(sl.Sheet(path), crossless=True)[0]
    out = tmp_path / "out.kicad_sch"
    out.write_text(text, encoding="utf-8")
    return out, sl.Sheet(out)


def _joined(sheet: sl.Sheet, a: tuple, b: tuple) -> bool:
    """A wire runs from one place to the other, over wires alone: no name or
    rail symbol makes the join."""
    segs = [(s[:2], s[2:]) for s in lint._segs(sheet)]

    def on(p, s):
        (x1, y1), (x2, y2) = s[0], s[1]
        return (min(x1, x2) - .01 <= p[0] <= max(x1, x2) + .01
                and min(y1, y2) - .01 <= p[1] <= max(y1, y2) + .01)
    seen, todo = set(), [a]
    while todo:
        p = todo.pop()
        if abs(p[0] - b[0]) < .01 and abs(p[1] - b[1]) < .01:
            return True
        for i, s in enumerate(segs):
            if i in seen or not (on(p, s) or on(s[0], (p, p)) or on(s[1], (p, p))):
                continue
            seen.add(i)
            todo += [s[0], s[1]] + [e for t in segs for e in t[:2] if on(e, s)]
            if on(b, s):
                return True
    return False


def _breaks(sheet: sl.Sheet, line: list[str] = LINE) -> list[str]:
    """Where the main path is not one wired line from left to right."""
    at = {s.ref: s for s in sheet.syms}
    out = [f"{a} is not left of {b}" for a, b in zip(line, line[1:])
           if at[a].at[0] >= at[b].at[0]]
    nets = {(s.ref, p.num): n.id for n in sheet.nets for s, p in n.pins}
    ground = {n.id for n in sheet.nets if n.ground}
    for a, b in zip(line, line[1:]):
        ends = [(p, q) for p in at[a].visible_pins() for q in at[b].visible_pins()
                if nets.get((a, p.num)) == nets.get((b, q.num)) is not None
                and nets[(a, p.num)] not in ground]
        if not any(_joined(sheet, at[a].pin_page(p), at[b].pin_page(q)) for p, q in ends):
            out.append(f"no wire joins {a} to {b}")
    return out


def test_the_main_path_is_one_wired_line(tmp_path):
    path = _buck(tmp_path)
    out, new = _drawn(path, tmp_path)
    assert _breaks(new) == []
    assert sl._partition(sl.Sheet(path)).keys() == sl._partition(new).keys()


def test_without_the_rule_the_path_is_cut(tmp_path, monkeypatch):
    path = _buck(tmp_path)
    monkeypatch.setattr(sl, "_layout_power", lambda *_a: None)
    assert _breaks(_drawn(path, tmp_path)[1])


def test_the_bootstrap_cap_stands_over_the_chip_and_the_lamp_stays_out(tmp_path):
    m = _power_of(_buck(tmp_path))
    at = {s.ref: s.new_at for s in m.b.syms}
    assert at["C1"][1] < at["U1"][1]
    assert "D1" not in at and "R8" not in at
    assert {"R9", "C16", "R6", "R7", "TP2", "TP4", "TP5"} <= at.keys()


@pytest.mark.parametrize("change", [
    {"L1": None},                                                    # no inductor
    {"J1": None},                                                    # nothing to come in by
    {"D2": None},                                                    # a gate nothing holds up
    {"R10": (R, "1k", {"1": "EN", "2": "CTRL"}),
     "J3": (JACK, "CTRL", {"1": "CTRL", "2": "GND"})},               # a pin of a shape not known
    {"L2": (L, "1u", {"1": "SW", "2": "+5V"})},                      # two inductors
])
def test_a_path_that_is_not_whole_is_left_alone(tmp_path, change):
    assert _power_of(_buck(tmp_path, change)) is None


def test_the_clean_up_runs_though_no_name_is_left(tmp_path, monkeypatch):
    """The passes that set the page and the ground marks ran only where a name
    stood in for a wire; the path leaves none, so they never ran on it."""
    ran = []
    monkeypatch.setattr(sl, "_site_wire_redrawn", lambda *a: ran.append(a[3]))
    src = tmp_path / "src"
    src.mkdir()
    path = _buck(src)
    rep, _ = sl._redraw_sheet(path, path, sl.netlist(path), 9000, True)
    assert rep["power_path"] and not rep["labelled_nets"]
    assert len(ran) == 1


def test_a_battery_boosts_path_is_one_wired_line(tmp_path):
    path = _boost(tmp_path)
    out, new = _drawn(path, tmp_path)
    assert _breaks(new, UP) == []
    at = {s.ref: s for s in new.syms}
    for a, b in (("U1", "J2"), ("C2", "R5"), ("C2", "D2"), ("U2", "L1")):
        assert at[a].at[1] < at[b].at[1], f"{b} is not under {a}"
    assert sl._partition(sl.Sheet(path)).keys() == sl._partition(new).keys()


def _with_header(tmp_path):
    """The boost, with a lamp and a header that says EN too."""
    return _boost(tmp_path, {
        "J3": (JACK, "TAPS", {"1": "EN", "2": "LBO"}),
        "R7": (R, "1k", {"1": "VSYS", "2": "LB_A"}),
        "D3": ("Device:LED", "RED", {"2": "LB_A", "1": "LBO"})})


def test_what_is_beside_a_wide_path_goes_under_it(tmp_path, monkeypatch):
    path = _with_header(tmp_path)
    monkeypatch.setattr(sl, "A3_ROW", 200.0)        # this path is shorter than a real board's
    _out, sheet = _drawn(path, tmp_path)
    at = {s.ref: s.at for s in sheet.syms}
    side = ("J3", "R7", "D3")
    assert min(at[r][1] for r in side) > max(y for r, (_x, y, _a) in at.items()
                                             if r not in side and r[0] != "#")
    assert min(at[r][0] for r in side) >= at["J1"][0] - 2 * sl.STUB
    monkeypatch.setattr(sl, "A3_ROW", 1000.0)       # with room beside it, nothing is moved
    _out, sheet = _drawn(path, tmp_path)
    at = {s.ref: s.at for s in sheet.syms}
    assert min(at[r][1] for r in side) < at["C3"][1]


WATCH = {"U3": ("pw:DETECT", "3.3V", {"1": "LBO", "2": "GND", "3": "VBAT"}),
         "R7": (R, "1k", {"1": "VSYS", "2": "LB_A"}),
         "D3": ("Device:LED", "RED", {"2": "LB_A", "1": "LBO"}),
         "J3": ("pw:TAPS", "TAPS", {"1": "GND", "2": "VBAT", "3": "VSYS", "4": "+5V", "5": "LBO", "6": "EN"})}


def test_a_battery_detector_stands_with_its_lamp_under_the_converter(tmp_path):
    path = _boost(tmp_path, WATCH)
    _out, new = _drawn(path, tmp_path)
    at = {s.ref: s.at for s in new.syms}
    syms = {s.ref: s for s in new.syms}
    ends = [next(syms[r].pin_page(p) for p in syms[r].pins if p.num == n)
            for r, n in (("R7", "2"), ("D3", "2"), ("D3", "1"), ("U3", "1"))]
    assert _joined(new, *ends[:2]) and _joined(new, *ends[2:])
    assert at["R7"][0] == at["D3"][0] < at["U3"][0] < at["J4"][0]
    assert at["L1"][1] < at["R7"][1] < at["D3"][1]
    assert sl._partition(sl.Sheet(path)).keys() == sl._partition(new).keys()
    named = {t: sorted(s.ref for s in own) for t, own in sl._block_titles(new)}
    assert named["Low-battery lamp"] == ["D3", "R7", "U3"]
    assert (named["Power in"], named["Power out"], named["Breakout header"]) == (["J1"], ["J4"], ["J3"])


@pytest.mark.parametrize("change", [
    {"D3": ("Device:LED", "RED", {"1": "LB_A", "2": "LBO"})},        # lit when the output is high, if at all
    {"U3": ("pw:DETECT", "3.3V", {"1": "LBO", "2": "GND", "3": "VBUS"})},      # not on the battery
    {"R13": (R, "10k", {"1": "LBO", "2": "GND"})},                   # something more on the output
])
def test_another_detector_is_not_called_a_low_battery_lamp(tmp_path, change):
    _out, new = _drawn(_boost(tmp_path, WATCH | change), tmp_path)
    assert _breaks(new, UP) == []
    assert "Low-battery lamp" not in {t for t, _own in sl._block_titles(new)}


def test_a_header_that_taps_the_rails_is_no_end_of_a_drawn_path(tmp_path):
    sheet = sl.Sheet(_boost(tmp_path, WATCH))
    assert "+5V" in {n.name() for n in sl._rail_tie_nets(sheet)}
    assert "+5V" not in {n.name() for n in sl._rail_tie_nets(sheet, path=True)}


def test_the_enable_net_is_named_once_at_the_converter(tmp_path):
    out, sheet = _drawn(_with_header(tmp_path), tmp_path)
    r9 = next(s for s in sheet.syms if s.ref == "R9")
    near = re.findall(r'\(label "EN"\s+\(at ([-\d.]+)', out.read_text(encoding="utf-8"))
    assert len([x for x in near if abs(float(x) - r9.at[0]) < 25.4]) == 1


def test_the_drawn_boost_still_has_its_titles(tmp_path):
    """The redraw mirrors the way in and the battery; the titles are read off its drawing."""
    _out, drawn = _drawn(_boost(tmp_path, {
        "J1": ("pw:JACK_L", "IN", {"1": "VBUS", "2": "GND"}),
        "J2": ("pw:JACK_L", "CELL", {"1": "VBAT", "2": "GND"})}), tmp_path)
    was = [(s.ref, s.at, s.mirror) for s in drawn.syms]
    assert any(m for r, _a, m in was if r in ("J1", "J2"))
    assert {"Battery charger", "Battery", "Boost converter"} <= {t for t, _own in sl._block_titles(drawn)}
    assert [(s.ref, s.at, s.mirror) for s in drawn.syms] == was


def test_a_group_of_marks_alone_gets_its_heading(tmp_path, monkeypatch):
    """pcb-0021-a's supply flags: no part among them, and the whole sheet went back undrawn."""
    path = _drawn(_boost(tmp_path), tmp_path)[0]
    monkeypatch.setattr(sl, "_block_titles", lambda sheet: [
        ("Supply flags", [next(s for s in sheet.syms if s.is_power)]), ("Nothing", [])])
    assert sl._title_blocks(path, path, sl.netlist(path)) == ["Supply flags"]


def test_without_the_rule_the_boosts_path_is_cut(tmp_path, monkeypatch):
    path = _boost(tmp_path)
    monkeypatch.setattr(sl, "_layout_power", lambda *_a: None)
    assert _breaks(_drawn(path, tmp_path)[1], UP)


def test_a_boost_without_charge_lamps_is_drawn_too(tmp_path):
    path = _boost(tmp_path, dict.fromkeys(("R5", "D1", "R8", "R6", "D2", "Q1"))
                  | {"U1": ("pw:PLAIN", "PLAIN", {"1": "VBUS", "2": "ILIM", "3": "ISET", "4": "VBAT",
                                                  "6": "GND", "7": "TMR", "10": "VSYS"})})
    assert _breaks(_drawn(path, tmp_path)[1], UP) == []


@pytest.mark.parametrize("change", [
    {"L1": None},                                                    # no inductor
    {"J2": None},                                                    # no battery
    {"J4": None},                                                    # nowhere to go
    {"R11": None},                                                   # an output nothing sets
    {"R12": (R, "1k", {"1": "SW", "2": "GND"})},                     # more on the switch node
    {"R12": (R, "1k", {"1": "PGOOD", "2": "GND"})},                  # a lamp driver of another shape
])
def test_a_boost_that_is_not_whole_is_left_alone(tmp_path, change):
    assert _power_of(_boost(tmp_path, change)) is None


def test_a_load_sharing_supply_is_one_wired_path(tmp_path):
    path = _share(tmp_path)
    assert isinstance(_power_of(path), sl._Share)
    _out, new = _drawn(path, tmp_path)
    assert _breaks(new, SHARE) == []
    assert _breaks(new, CELL) == []
    at = {s.ref: s for s in new.syms}
    for a, b in (("D3", "Q1"), ("Q1", "J2"), ("U2", "R3"), ("J1", "D2")):
        assert at[a].at[1] < at[b].at[1], f"{b} is not under {a}"
    assert sl._partition(sl.Sheet(path)).keys() == sl._partition(new).keys()


def test_the_drawn_shared_supply_still_has_its_titles(tmp_path):
    """The redraw turns the charger and flips the transistor; the titles are read off its drawing."""
    _out, drawn = _drawn(_share(tmp_path), tmp_path)
    was = [(s.ref, s.at, s.mirror) for s in drawn.syms]
    assert any(a[2] for r, a, _m in was if r == "U2") and any(m for r, _a, m in was if r == "Q1")
    got = {t: [s.ref for s in own] for t, own in sl._block_titles(drawn)}
    assert {"Battery charger", "Charge lamp", "Battery", "USB or battery", "Regulator"} <= set(got)
    assert got["Surge protection"] == ["U4"]
    assert [(s.ref, s.at, s.mirror) for s in drawn.syms] == was


def test_without_the_rule_the_shared_path_is_cut(tmp_path, monkeypatch):
    path = _share(tmp_path)
    monkeypatch.setattr(sl, "_layout_power", lambda *_a: None)
    new = _drawn(path, tmp_path)[1]
    assert _breaks(new, SHARE) and _breaks(new, CELL)


def test_the_connectors_data_pins_carry_their_names(tmp_path):
    """Wired from the inlet to the surge part they ran through its names."""
    out, new = _drawn(_share(tmp_path), tmp_path)
    j = next(s for s in new.syms if s.ref == "J1")
    pins = {p.num: j.pin_page(p) for p in j.visible_pins()}
    text = out.read_text(encoding="utf-8")
    for name, nums in (("USB_DM", "57"), ("USB_DP", "68")):
        spots = [(float(x), float(y)) for x, y in
                 re.findall(rf'\(label "{name}"\s+\(at ([-\d.]+) ([-\d.]+)', text)]
        for num in nums:
            x, y = pins[num]
            assert len([1 for a, b in spots if abs(a - x) < 5.1 and abs(b - y) < .01]) == 1
        assert not _joined(new, pins[nums[0]], pins[nums[1]])


@pytest.mark.parametrize("change", [
    {"D3": None},                                                    # nothing from the input
    {"Q1": None},                                                    # nothing from the battery
    {"J2": None},                                                    # no battery
    {"R3": None},                                                    # a charger nothing sets
    {"R8": (R, "1k", {"1": "PROG", "2": "VBAT"})},                   # more on that pin
    {"D3": ("Device:D_Schottky", "1A", {"1": "VBUS", "2": "VSYS"})},  # the diode the other way
    {"Q1": ("Device:Q_PMOS", "PMOS", {"G": "GND", "D": "VBAT", "S": "VSYS"})},   # always on
])
def test_a_shared_supply_that_is_not_whole_is_left_alone(tmp_path, change):
    assert _power_of(_share(tmp_path, change)) is None


@pytest.mark.parametrize("value, want", [
    ("AO3401A", "P"), ("AO3407A PDSG", "P"), ("AO4407A", "P"), ("AO4485", "P"), ("BCP53-16", "P"),
    ("MMBT3906", "P"), ("SS8550", "P"), ("NCE01P13K -100V P-MOSFET TO-252", "P"), ("AO3400A", "N"),
    ("SSM3K2615R 60V 2A N-FET", "N"), ("2N7002", "N"), ("MMBT3904", "N"), ("S8050", "N"),
    ("BC847BS", "N"), ("CSD17577Q3A", "N"), ("BSS123 100V N-MOSFET SOT-23", "N"), ("EPC2307", "N")])
def test_a_transistor_is_p_or_n_by_its_part_number_too(tmp_path, value, want):
    # pcb-0020-a's AO3401A was judged as an N part: upside down it passed the
    # lint, and drawn right, source on top, it was flagged
    s = schlib.Sheet("one")
    s.add_component("Transistor_FET:AO3401A", "Q1", value, (76.2, 76.2))
    q = next(x for x in sl.Sheet(s.save(tmp_path, readable=False)).syms if x.ref == "Q1")
    q.lib_id = "aiee:" + value.split()[0]
    assert sl.q_polarity(q) == want
    pins = {p.name: q.pin_page(p, q.at)[1] for p in q.visible_pins()}
    assert sl.q_upright(q, q.at) is ((pins["S"] < pins["D"]) == (want == "P"))


@pytest.mark.parametrize("turn, against", [(0, True), (90, False), (180, False), (270, False)])
def test_a_transistor_lying_in_a_line_is_not_against_the_current(tmp_path, turn, against):
    # pcb-0008-b's reverse-polarity switch lies in the supply's line
    s = schlib.Sheet("one")
    s.add_component("Transistor_FET:AO3401A", "Q1", "AO3401A", (76.2, 76.2), rotation=turn)
    q = next(x for x in sl.Sheet(s.save(tmp_path, readable=False)).syms if x.ref == "Q1")
    assert sl.q_against(q) is against

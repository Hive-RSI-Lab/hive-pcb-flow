"""schem_layout: a step-down converter's main power path as one wired line."""
from __future__ import annotations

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


def _box() -> str:
    pins = []
    sides = ((-7.62, 0, ["1:BST", "2:VIN", "3:EN", "4:RT"]),
             (7.62, 180, ["8:SW", "7:GND", "6:COMP", "5:FB"]))
    font = "(effects (font (size 1.27 1.27)))"
    for x, turn, side in sides:
        for i, pin in enumerate(side):
            num, name = pin.split(":")
            pins.append(f'(pin passive line (at {x} {round(5.08 - 2.54 * i, 2)} {turn}) (length 2.54)'
                        f' (name "{name}" {font}) (number "{num}" {font}))')
    props = "".join(f'(property "{k}" "{v}" (at 0 {y} 0) {font})'
                    for k, v, y in (("Reference", "U", 10.16), ("Value", "BUCK", -7.62)))
    return ('(kicad_symbol_lib (version 20241209) (generator test)\n'
            f'(symbol "BUCK" (exclude_from_sim no) (in_bom yes) (on_board yes) {props}'
            '(symbol "BUCK_0_1" (rectangle (start -5.08 7.62) (end 5.08 -5.08)'
            ' (stroke (width 0.254) (type default)) (fill (type background))))'
            f'(symbol "BUCK_1_1" {" ".join(pins)})))\n')


def _buck(tmp_path: Path, change: dict | None = None) -> Path:
    """An input connector, a fuse, a reverse-polarity transistor, a converter
    with its small parts, its inductor and the output connector."""
    (tmp_path / "pw.kicad_sym").write_text(_box(), encoding="utf-8")
    (tmp_path / "sym-lib-table").write_text(
        '(sym_lib_table (version 7)\n (lib (name "pw") (type "KiCad")'
        ' (uri "${KIPRJMOD}/pw.kicad_sym") (options "") (descr "")))\n', encoding="utf-8")
    schlib.use_project_libs(tmp_path)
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
    s = schlib.Sheet("b")
    for i, (ref, part) in enumerate((r, p) for r, p in parts.items() if p):
        lib, value, nets = part
        s.add_component(lib, ref, value, (50.8 + 38.1 * (i % 9), 50.8 + 38.1 * (i // 9)))
        s.wire_pins(ref, nets)
    for i, (name, sym) in enumerate((("+12V", "power:+12V"), ("+5V", "power:+5V"),
                                     ("GND", "power:GND"))):
        s.power_flag(name, (50.8 + 25.4 * i, 254.0), sym=sym)
    return s.save(tmp_path, readable=False)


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


def _breaks(sheet: sl.Sheet) -> list[str]:
    """Where the main path is not one wired line from left to right."""
    at = {s.ref: s for s in sheet.syms}
    out = [f"{a} is not left of {b}" for a, b in zip(LINE, LINE[1:])
           if at[a].at[0] >= at[b].at[0]]
    nets = {(s.ref, p.num): n.id for n in sheet.nets for s, p in n.pins}
    for a, b in zip(LINE, LINE[1:]):
        ends = [(p, q) for p in at[a].visible_pins() for q in at[b].visible_pins()
                if nets.get((a, p.num)) == nets.get((b, q.num)) is not None
                and p.name != "GND"
                and nets.get((a, p.num)) != nets.get(("U1", "7"))]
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

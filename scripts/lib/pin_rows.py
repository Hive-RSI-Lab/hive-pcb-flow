"""pin_rows.py - 2.54 mm pin headers that don't go in, or go in back to front.

`pin_row_off_line` (warning, one per header): the holes of a row stand so far to
each side of the row's line that a straight pin can't pass. Shifting them a
little by turns is a known way to make a header hold itself while it is soldered;
SparkFun tried 0.002 to 0.005 inch and kept 0.005 (0.127 mm), "Just snug enough":
https://www.sparkfun.com/tutorials/114 (read 2027-01-01). Too far, and the
header has to be forced or its pins bent.
A PIN_MM square pin on the line has room to sit sqrt((d/2)^2 - a^2) - a off the
middle of a hole of diameter d, with a half the pin's side. Pins and plastic give
a little, so a row is named when it is more than GIVE_MM past that.

`key_gap_wrong_side` (warning, one per header): a two-row box header's wall is
drawn with its opening for the cable's key on the side away from pin 1's row.
Box headers have it on pin 1's side: all 70 of KiCad 10's 2.54 mm headers whose
wall shows a gap do. Who solders the part by that print turns it half round, and the
cable joins every pin to the wrong one. Silkscreen and Fab drawings are each read.

Only 2.54 mm headers, by name and pitch: other families put rows out of line and
keys on either side on purpose. Not judged: pins that aren't 0.64 mm square, a
wall with no gap drawn in it, and the key of the part as bought.

dfm_check.py runs it as the `pin_rows` family over the board file. Millimetres.
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[1]
for _p in (_SCRIPTS, _SCRIPTS / "lib"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import checklib  # noqa: E402
import check_fp_geometry as fpg  # noqa: E402

CHECK = "dfm"
SOURCE = "check.dfm"
OFF_LINE, KEY = KINDS = ("pin_row_off_line", "key_gap_wrong_side")
PITCH_MM = 2.54
STEP_MM = 0.03          # so a 2.50 mm part isn't taken for a header
PIN_MM = 0.64
GIVE_MM = 0.1
ROW_MM = 1.0            # holes this near in the cross direction are one row
KEY_GAP_MM = (2.5, 7.0)
_HEADER = re.compile(r"header|socket|idc|shroud|eurorack|box|pin_?strip|\bconn",
                     re.I)
_OTHER = re.compile(r"rj-?\d|usb|jack|magjack|ethernet", re.I)
_LAYERS = {"print": (".SilkS", ".Silkscreen"), "Fab drawing": (".Fab",)}


def _words(fp) -> str:
    return " ".join([fp.fpid, *(str(fpg._t(k[1])) for h in ("descr", "tags")
                                for k in fpg._kids(fp.node, h) if len(k) > 1)])


def header_rows(fp) -> tuple[int, list] | None:
    """(axis the rows run along, [pads of each row, in order]) of a 2.54 mm pin
    header or socket of one or two rows, else None. Axis 0 is the footprint's x."""
    pins = [p for p in fp.pads if p.drill and not p.slot and p.number]
    words = _words(fp)
    if len(pins) < 3 or not _HEADER.search(words) or _OTHER.search(words):
        return None
    for ax in (0, 1):
        pins.sort(key=lambda p: (p.y, p.x)[ax])
        rows = [[pins[0]]]
        for p in pins[1:]:
            near = (p.y, p.x)[ax] - (rows[-1][-1].y, rows[-1][-1].x)[ax]
            if near <= ROW_MM:
                rows[-1].append(p)
            else:
                rows.append([p])
        if len(rows) > 2 or min(len(r) for r in rows) < 3:
            continue
        for r in rows:
            r.sort(key=lambda p: (p.x, p.y)[ax])
        steps = [(b.x - a.x, b.y - a.y)[ax] for r in rows for a, b in zip(r, r[1:])]
        # a pin left out as a key leaves a step of two
        if all(abs(s - PITCH_MM * max(1, round(s / PITCH_MM))) < STEP_MM
               for s in steps):
            return ax, rows
    return None


def room(hole: float) -> float:
    """How far off the middle of a round hole a PIN_MM square pin can stand."""
    a = PIN_MM / 2
    return math.sqrt(max((hole / 2) ** 2 - a * a, 0.0)) - a


def off_line(ax: int, rows: list) -> tuple[float, float, list] | None:
    """(shift each way, smallest hole, the row) of the row a pin passes worst,
    or None when a straight header goes in."""
    worst = None
    for r in rows:
        cross = [(p.y, p.x)[ax] for p in r]
        shift, hole = (max(cross) - min(cross)) / 2, min(p.drill for p in r)
        over = shift - max(room(hole), 0.0)
        if over > GIVE_MM + 1e-6 and (worst is None or over > worst[0]):
            worst = over, shift, hole, r
    return worst and worst[1:]


def _lines(node, ends: tuple) -> list:
    """The straight edges drawn on the layers that end so, footprint frame."""
    out = []
    for head in ("fp_line", "fp_rect", "fp_poly"):
        for g in fpg._kids(node, head):
            if not str(fpg._t((fpg._kid(g, "layer") or [None, ""])[1])).endswith(ends):
                continue
            if head == "fp_poly":
                p = [tuple(fpg._nums(q)[:2])
                     for q in fpg._kids(fpg._kid(g, "pts") or [], "xy")]
            else:
                (a, b), (c, d) = (fpg._nums(fpg._kid(g, k))[:2]
                                  for k in ("start", "end"))
                p = [(a, b), (c, d)] if head == "fp_line" else \
                    [(a, b), (c, b), (c, d), (a, d)]
            out += list(zip(p, p[1:] + p[:1] if len(p) > 2 else p[1:]))
    return out


def key_sides(fp, ax: int, rows: list, ends: tuple) -> set[int]:
    """The rows (0, 1) whose side of the wall has a gap for a key, across the
    middle of the header."""
    line = [sum((p.y, p.x)[ax] for p in r) / len(r) for r in rows]
    along = [(p.x, p.y)[ax] for r in rows for p in r]
    mid = (min(along) + max(along)) / 2
    walls: dict[tuple, list] = {}
    for a, b in _lines(fp.node, ends):
        if ax:
            a, b = a[::-1], b[::-1]
        if abs(a[1] - b[1]) > 0.02 or abs(a[0] - b[0]) < 0.3:
            continue
        for k, sign in ((0, -1), (1, 1)):
            if (a[1] - line[k]) * sign > 1.0:       # past the pins' own pads
                walls.setdefault((k, round(a[1], 1)), []).append(
                    sorted((a[0], b[0])))
    out = set()
    for (k, _at), spans in walls.items():
        end = None
        for lo, hi in sorted(spans):
            if end is not None and KEY_GAP_MM[0] <= lo - end <= KEY_GAP_MM[1] \
                    and abs((lo + end) / 2 - mid) < 1.0:
                out.add(k)
            end = hi if end is None else max(end, hi)
    return out


def _off_line_finding(fp, hit) -> dict:
    shift, hole, row = hit
    can = max(room(hole), 0.0)
    return checklib.violation(
        CHECK, "warning", list(fp.at), fp.layer, None, [fp.ref],
        f"{fp.ref}: the holes of a pin row stand {shift:.2f} mm to each side of its "
        f"line. A straight {PIN_MM:g} mm square pin has {can:.2f} mm in a "
        f"{hole:g} mm hole, so the header has to be forced in or its pins bent. "
        "Put the holes on the line, or at most 0.1 mm to each side where the "
        "header should hold itself for soldering",
        SOURCE, kind=OFF_LINE, shift_mm=checklib.rnd(shift, 3),
        room_mm=checklib.rnd(can, 3), hole_mm=hole,
        pins=[p.number for p in row])


def _key_finding(fp, where: list[str]) -> dict:
    return checklib.violation(
        CHECK, "warning", list(fp.at), fp.layer, None, [fp.ref],
        f"{fp.ref}: the opening for the cable's key is drawn on the side away from "
        f"pin 1, in the {' and the '.join(where)}. A box header has it on pin 1's side. "
        "Who solders the part by this drawing turns it half round, and the cable "
        "then joins every pin to the wrong one. Move the opening to pin 1's side",
        SOURCE, kind=KEY, drawn_on=where)


def check(pcb) -> tuple[list[dict], dict]:
    """-> (violations, {"pin_headers": how many were looked at})."""
    vios, seen = [], 0
    for fp in fpg.board_footprints(Path(pcb)):
        got = header_rows(fp)
        if got is None:
            continue
        seen += 1
        ax, rows = got
        hit = off_line(ax, rows)
        if hit:
            vios.append(_off_line_finding(fp, hit))
        if len(rows) != 2 or len(rows[0]) != len(rows[1]):
            continue
        one = [k for k, r in enumerate(rows) for p in r if p.number == "1"]
        if len(one) == 1:
            where = [name for name, ends in _LAYERS.items()
                     if key_sides(fp, ax, rows, ends) == {1 - one[0]}]
            if where:
                vios.append(_key_finding(fp, where))
    return vios, {"pin_headers": seen}

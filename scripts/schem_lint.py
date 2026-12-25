#!/usr/bin/env python
"""schem_lint.py - what makes a drawn schematic hard to read, as numbers.

Draws each sheet with kicad-cli and reads the text boxes back from the PDF, so
the count is of what a person sees (pin names and numbers included), not of
what the layout code thinks it placed. Counts per sheet:

  text_text   two words overlap
  text_touch  two words whose ink meets, side by side for at least
              MIN_OVERLAP but less than MIN_OVERLAP deep, or clear by less
              than TOUCH: one name's letters on the next's read as one smudge
              (electrometer U203: GND_S 0.02 mm under -2V5A counted nowhere;
              a part's ref beside its value, 0.06 mm and more, reads fine)
  text_wire   a wire runs through a word, or through the arrow a port's name
              hangs on (a wire that ends on the arrow's tip is its own)
  text_part   a word sits on a two-pin part's body
  close_wires two parallel wires less than MIN_PITCH apart
  not_upright a transistor drawn against the current: an N part's drain or
              collector below its source or emitter, a P part's above
              (dual parts, box symbols and one lying in a line are not judged)
  mark_wire   a power symbol, or its name, on another net's wire
  mark_stray  a power symbol's name nearer another part than its own glyph, so
              it reads as that part's
  gap_wires   two nets' wires in one line, end to end with a short empty gap
  detours     pin or branch runs at least 50% and 10.16 mm over Manhattan distance
  wire_cross  two nets' wires crossing
  wire_touch  a wire's end or a pin on the middle of a wire, with no junction:
              it reads as joined, and KiCad's netlist says it is not
  label_twin  one local label name said twice on one wired node, within
              TWIN_NEAR of each other: a reader takes the two for two nets
  off_page    a wire, part, label or word past the edge of the paper: it is cut
              off in print (hv-ballast's row of resistors, 1.6 m on an A0)

and for the whole project:

  pair_split  a transistor pair (same polarity, one shared gate/base net and
              one shared source/emitter net, neither a supply) drawn on two
              sheets, more than PAIR_MM apart, or with another part between

Contract (SPEC section 6): argparse, JSON to stdout or --out, exit 0/1/2.
  0 = measured, and within --max-* if any were given
  1 = over a limit
  2 = internal error / bad arguments

Example:
  schem_lint.py --sch boards/b/kicad/b.kicad_sch --max-text-text 0
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))

import schem_layout as sl  # noqa: E402
import schem_refdes as sr  # noqa: E402

PT_PER_MM = 72 / 25.4
MIN_PITCH = 2.54         # mm: the pitch of a symbol's pins
MIN_OVERLAP = 0.25       # mm: both ways, so a kerning touch isn't an overlap
TOUCH = 0.05             # mm: two words nearer than this read as touching
TITLE_W, TITLE_H = 115.0, 45.0   # the title block, up from the page's corner
FRAME = 13.0             # the page frame and its tick labels
MARK_PAD = 0.5           # mm: a power symbol nearer than this to another net's wire sits on it
                         # (a neighbour pin's wire at pin pitch clears a GND body by 1.27)
TOUCH_WIRE = 0.8         # mm: a power symbol's name nearer than this to another net's wire
                         # (pd-trigger's J1 GND 0.5 mm off a VBUS run read as VBUS tied to
                         # GND to all three reviewers; a text height, 1.27, flags some 400
                         # names on 57 boards, too many for the passes to clear)
PHRASE_GAP = 0.9         # text heights: words closer than this read as one phrase
STRAY_OWN = 0.5          # mm: a power name not this much nearer its own glyph than another part reads as that part's
TIP_OWN = 0.05           # mm: a pin tip this near a mark's glyph is the pin it stands on
EDGE = 0.1               # mm: ink this far past the paper's edge is off it
NAME_REACH = 6.0         # mm: how far from its symbol a power symbol's name is looked for
GAP_MM = 7.62            # mm: two nets' runs in one line nearer than this read as one wire
PAIR_MM = 38.1           # clear gap between a pair's bodies past which it doesn't read as one


def _mul(a, b):
    """The PDF matrix product a x b, as six numbers."""
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
            a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


class _Font:
    """A Type 3 font as kicad-cli writes it: each glyph's advance, its ink box
    (the `d1` operator opening its CharProc) and the character it stands for."""

    def __init__(self, f):
        f = f.get_object()
        self.mat = tuple(float(v) for v in f.get("/FontMatrix", (0.001, 0, 0, 0.001, 0, 0)))
        first = int(f.get("/FirstChar", 0))
        self.adv = {first + i: float(w) for i, w in enumerate(f.get("/Widths", []))}
        names = {}
        code = 0
        enc = f.get("/Encoding")
        for d in (enc.get_object().get("/Differences", []) if enc is not None else []):
            if isinstance(d, (int, float)):
                code = int(d)
            else:
                names[code] = str(d)
                code += 1
        procs = f["/CharProcs"].get_object() if "/CharProcs" in f else {}
        self.ink = {}
        for code, name in names.items():
            if name in procs:
                head = procs[name].get_object().get_data()[:200].decode("latin-1").split()
                if "d1" in head and head.index("d1") >= 6:
                    i = head.index("d1")
                    self.ink[code] = tuple(float(v) for v in head[i - 4:i])
        self.uni = {}
        if "/ToUnicode" in f:
            cmap = f["/ToUnicode"].get_object().get_data().decode("latin-1")
            for blk in re.findall(r"beginbfchar(.*?)endbfchar", cmap, re.S):
                for a, b in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", blk):
                    self.uni[int(a, 16)] = bytes.fromhex(b).decode("utf-16-be", "replace")
            for blk in re.findall(r"beginbfrange(.*?)endbfrange", cmap, re.S):
                for a, b, c in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", blk):
                    for k in range(int(a, 16), int(b, 16) + 1):
                        self.uni[k] = chr(int(c, 16) + k - int(a, 16))


def words(pdf: Path) -> list[tuple]:
    """(x0, y0, x1, y1, text) in mm from the page's top left, one per word on
    page 1, boxed to the glyphs' ink.

    The ink comes from the PDF's own fonts, not from a text extractor's line
    box: poppler sizes a Type 3 font by guessing from its first glyph's width,
    and kicad-cli's font subsets order their glyphs by first use, so the same
    text got a box 2.5 mm tall on one sheet and 4.1 mm on the next."""
    from pypdf import PdfReader
    from pypdf.generic import ContentStream

    page = PdfReader(str(pdf)).pages[0]
    pw, ph = float(page.mediabox.width), float(page.mediabox.height)
    fonts = {}
    res = page.get("/Resources")
    for name, f in ((res.get_object().get("/Font") or {}) if res is not None else {}).items():
        try:
            fonts[name] = _Font(f)
        except (KeyError, ValueError, TypeError):
            continue
    ident = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    ctm, stack, tm, lm = ident, [], ident, ident
    font, size, hscale, cspace, wspace = None, 0.0, 1.0, 0.0, 0.0
    out = []

    def show(data: bytes):
        nonlocal tm
        word, box = [], None

        def flush():
            nonlocal word, box
            if word and box:
                x0, x1 = box[0] / PT_PER_MM, box[2] / PT_PER_MM
                y0, y1 = (ph - box[3]) / PT_PER_MM, (ph - box[1]) / PT_PER_MM
                out.append((x0, y0, x1, y1, "".join(word)))
            word, box = [], None
        for code in data:
            ch = font.uni.get(code, "")
            trm = _mul(_mul((size * hscale, 0, 0, size, 0, 0), tm), ctm)
            g = _mul(font.mat, trm)
            if ch.isspace() or not ch:
                flush()
            elif code in font.ink:
                lx, ly, ux, uy = font.ink[code]
                pts = [(x * g[0] + y * g[2] + g[4], x * g[1] + y * g[3] + g[5])
                       for x in (lx, ux) for y in (ly, uy)]
                b = (min(p[0] for p in pts), min(p[1] for p in pts),
                     max(p[0] for p in pts), max(p[1] for p in pts))
                box = b if box is None else (min(box[0], b[0]), min(box[1], b[1]),
                                             max(box[2], b[2]), max(box[3], b[3]))
                word.append(ch)
            adv = font.adv.get(code, 0.0) * font.mat[0] * size + cspace + (wspace if code == 32 else 0)
            tm = _mul((1, 0, 0, 1, adv * hscale, 0), tm)
        flush()

    for ops, op in ContentStream(page.get_contents(), page.pdf).operations:
        if op == b"q":
            stack.append(ctm)
        elif op == b"Q":
            ctm = stack.pop() if stack else ident
        elif op == b"cm":
            ctm = _mul(tuple(float(v) for v in ops), ctm)
        elif op == b"BT":
            tm = lm = ident
        elif op == b"Tf":
            font, size = fonts.get(ops[0]), float(ops[1])
        elif op == b"Tz":
            hscale = float(ops[0]) / 100
        elif op == b"Tc":
            cspace = float(ops[0])
        elif op == b"Tw":
            wspace = float(ops[0])
        elif op == b"Tm":
            tm = lm = tuple(float(v) for v in ops)
        elif op == b"Td":
            tm = lm = _mul((1, 0, 0, 1, float(ops[0]), float(ops[1])), lm)
        elif op == b"Tj" and font is not None:
            show(bytes(ops[0].original_bytes if hasattr(ops[0], "original_bytes") else ops[0]))
        elif op == b"TJ" and font is not None:
            for item in ops[0]:
                if isinstance(item, (int, float)) or type(item).__name__ in ("FloatObject", "NumberObject"):
                    tm = _mul((1, 0, 0, 1, -float(item) / 1000 * size * hscale, 0), tm)
                else:
                    show(bytes(item.original_bytes if hasattr(item, "original_bytes") else item))
    pw_mm, ph_mm = pw / PT_PER_MM, ph / PT_PER_MM
    keep, seen = [], set()
    for x0, y0, x1, y1, t in out:
        # kicad-cli draws some fields twice on the same spot: that's one word
        key = (t, round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1))
        if key in seen:
            continue
        seen.add(key)
        if x0 < FRAME or y0 < FRAME or x1 > pw_mm - FRAME or y1 > ph_mm - FRAME:
            continue
        if x1 > pw_mm - TITLE_W and y1 > ph_mm - TITLE_H:
            continue
        keep.append((x0, y0, x1, y1, t))
    return keep


def _hit(a, b, m=MIN_OVERLAP) -> bool:
    return min(a[2], b[2]) - max(a[0], b[0]) > m and min(a[3], b[3]) - max(a[1], b[1]) > m


def _touch(a, b) -> bool:
    """Not an overlap, but closer than TOUCH across while side by side along."""
    if _hit(a, b):
        return False
    ox = min(a[2], b[2]) - max(a[0], b[0])
    oy = min(a[3], b[3]) - max(a[1], b[1])
    return (ox > MIN_OVERLAP and oy > -TOUCH) or (oy > MIN_OVERLAP and ox > -TOUCH)


def _segs(sheet: sl.Sheet) -> list[tuple]:
    out = []
    for pts in sheet.wires:
        for a, b in zip(pts, pts[1:]):
            out.append((min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])))
    return out


def close_wires(segs: list[tuple]) -> list[tuple]:
    """Parallel pairs nearer than MIN_PITCH, running side by side for at least
    a pin pitch: a wire stepping past another's end isn't a pair."""
    bad = []
    hs = [s for s in segs if s[1] == s[3] and s[0] != s[2]]
    vs = [s for s in segs if s[0] == s[2] and s[1] != s[3]]
    for group, along, across in ((hs, 0, 1), (vs, 1, 0)):
        group = sorted(group, key=lambda s: s[across])
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                gap = b[across] - a[across]
                if gap >= MIN_PITCH - 1e-3:
                    break
                if gap < 1e-3:
                    continue
                run = min(a[along + 2], b[along + 2]) - max(a[along], b[along])
                if run >= MIN_PITCH - 1e-3:
                    bad.append((a, b, round(gap, 2), round(run, 2)))
    return bad


def detours(wires, pins, paths=None) -> list[tuple]:
    """Count each run between pins or branches once. A branch is a fixed
    endpoint too: moving through it would disconnect the third leg. Ignore
    short pin escapes and straight runs with a small jog. Coordinates in mm.
    Only explicit wire vertices join, never an unmarked crossing."""
    def point(p):
        return round(p[0], 4), round(p[1], 4)

    graph = {}
    for wire in wires:
        for a, b in zip(wire, wire[1:]):
            a, b = point(a), point(b)
            if a != b:
                graph.setdefault(a, set()).add(b)
                graph.setdefault(b, set()).add(a)
    stops = {point(p) for p in pins}
    stops.update(p for p, neighbours in graph.items() if len(neighbours) > 2)
    bad = []
    for start in sorted(stops):
        for end in sorted(graph.get(start, ())):
            prev = start
            chain = [start, end]
            length = math.dist(start, end)
            while end not in stops and len(graph[end]) == 2:
                prev, end = end, next(iter(graph[end] - {prev}))
                chain.append(end)
                length += math.dist(prev, end)
            if end in stops and start < end:
                direct = sum(abs(a - b) for a, b in zip(start, end))
                if length >= max(1.5 * direct, direct + 10.16) - 1e-6:
                    bad.append((start, end, round(length, 3), round(direct, 3)))
                    if paths is not None:
                        paths.append(chain)
    return bad


def wire_cross(segs: list[tuple]) -> list[tuple]:
    """A level and an upright wire that cross, neither ending on the other:
    no join, but the eye must check the missing dot (pd-trigger's D5_A
    riser through ZBIAS)."""
    e = 1e-3
    hs = [s for s in segs if abs(s[1] - s[3]) < e and s[2] - s[0] > e]
    vs = [s for s in segs if abs(s[0] - s[2]) < e and s[3] - s[1] > e]
    return [((v[0], h[1]), h, v) for h in hs for v in vs
            if h[0] + e < v[0] < h[2] - e and v[1] + e < h[1] < v[3] - e]


def wire_touch(sheet: sl.Sheet, segs: list[tuple]) -> list[tuple]:
    """Wire ends and pins that lie strictly inside a wire with no junction
    there: (point, wire). KiCad joins nothing at such a point, so no netlist
    check sees it, but it reads as a join, and adding the dot makes it one:
    pd-trigger's GND mark at J1 stood on the middle of a VBUS wire."""
    e = 1e-3

    def key(p):
        return (round(p[0], 2), round(p[1], 2))
    dots = {key(sl.sr._nums(sl.sr._kid(j, "at"))) for j in sl.sr._kids(sheet.root, "junction")}
    pts = {key(p) for w in sheet.wires for p in (w[0], w[-1])}
    pts |= {key(s.pin_page(p)) for s in sheet.syms for p in s.visible_pins()}
    bad = []
    for x, y in sorted(pts - dots):
        for s in segs:
            if (abs(s[1] - s[3]) < e and abs(y - s[1]) < 0.01 and s[0] + 0.01 < x < s[2] - 0.01) or \
               (abs(s[0] - s[2]) < e and abs(x - s[0]) < 0.01 and s[1] + 0.01 < y < s[3] - 0.01):
                bad.append(((x, y), tuple(round(v, 2) for v in s)))
                break
    return bad


SPACE_MM = 1.5           # mm: two words of one line nearer than this are one phrase


def _joins(ws: list[tuple], phrases: set) -> list[tuple]:
    """The spaces inside a phrase: one box per pair of words drawn one after
    the other on one line, less than SPACE_MM apart, that one text of the
    sheet holds as "a b" (PHRASES: the sheet's strings). pd-trigger's F1 leg
    ran down between "50V" and "X5R" of C1B's value and touched neither
    word; two labels side by side ("CC2", "CC1") are not a phrase."""
    out = []
    for a, b in zip(ws, ws[1:]):
        if not any(f"{a[4]} {b[4]}" in t for t in phrases):
            continue
        if abs(a[1] - b[1]) < 0.3 and abs(a[3] - b[3]) < 0.3 and 0 < b[0] - a[2] < SPACE_MM:
            out.append((a[2], max(a[1], b[1]), b[0], min(a[3], b[3]), a[4] + " " + b[4]))
        elif abs(a[0] - b[0]) < 0.3 and abs(a[2] - b[2]) < 0.3 and 0 < a[1] - b[3] < SPACE_MM:
            # upright text reads bottom to top: the next word sits above
            out.append((max(a[0], b[0]), b[3], min(a[2], b[2]), a[1], a[4] + " " + b[4]))
    return out


def text_wire(ws: list[tuple], segs: list[tuple], joins: list = ()) -> list[tuple]:
    bad = []
    for w in ws + list(joins):
        for s in segs:
            # a wire is a line: pad it so the box test sees it
            if _hit(w, (s[0] - 0.13, s[1] - 0.13, s[2] + 0.13, s[3] + 0.13), 0.2):
                bad.append((w[4], tuple(round(v, 2) for v in s)))
                break
    return bad


PORT_NAME = 1.16  # text sizes from a port's tip to its first letter: 1.48 mm at 1.27, measured


def port_arrows(sheet: sl.Sheet) -> list[tuple]:
    """The arrow each hierarchical or global label draws between its tip and
    its name, as (x0, y0, x1, y1, name). KiCad prints it one text size wide and
    long; the box runs on to the first letter, because a wire one grid step from
    the tip lies on the arrow's back. It is no word, so vna mcu's upright wire
    down the backs of RX_LF and SW_SRC_BAND counted nowhere."""
    out = []
    for kind in ("hierarchical_label", "global_label"):
        for lb in sr._kids(sheet.root, kind):
            at = sr._nums(sr._kid(lb, "at"))
            size, _thick, _just, hidden = sr._effects(lb)
            if hidden or len(at) < 2:
                continue
            x, y, long, half = at[0], at[1], size[0] * PORT_NAME, size[0] / 2
            box = {0: (x, y - half, x + long, y + half),
                   90: (x - half, y - long, x + half, y),
                   180: (x - long, y - half, x, y + half),
                   270: (x - half, y, x + half, y + long)}[int(at[2] if len(at) > 2 else 0) % 360]
            out.append((*box, str(sr._tok(lb[1]))))
    return out


def _near(box: tuple, s: tuple, pad: float) -> bool:
    """A wire run (x0, y0, x1, y1) within PAD of BOX."""
    return (s[0] - pad < box[2] and s[2] + pad > box[0]
            and s[1] - pad < box[3] and s[3] + pad > box[1])


def mark_wire(sheet: sl.Sheet, ws: list[tuple], segs: list[tuple]) -> list[tuple]:
    """Power symbols drawn on another net's wire: the symbol within MARK_PAD of
    a run that is not its own net's, or its name within TOUCH_WIRE of one.
    pd-trigger's D1 GND sat by the VBUS trunk's junction with "GND" on the
    VBUS wire: it read as GND tied to VBUS, and no word crossed a line."""
    bad = []
    nets = getattr(sheet, "seg_net", None)
    if nets is None or len(nets) != len(segs):
        return bad
    for s in sheet.syms:
        if not s.is_power or s.is_flag:
            continue
        own = sheet.sym_net.get(id(s))
        body = s.body_box()
        cx, cy = (body[0] + body[2]) / 2, (body[1] + body[3]) / 2
        name = _name_of(s, ws)
        # ... and the way from its body to its name, which another net's wire
        # must not cut: pd-trigger's J1 GND printed left of the CC1 wire with
        # its arrow right of it, and read as naming CC1
        way = None if name is None else (
            (cx, cy), ((name[0] + name[2]) / 2, (name[1] + name[3]) / 2))
        for k, g in enumerate(segs):
            if nets[k] is own:
                continue
            if _near(body, g, MARK_PAD) or (name is not None and _near(name[:4], g, TOUCH_WIRE)) \
                    or (way is not None and _cuts(way, g)):
                bad.append((s.value, s.ref, tuple(round(v, 2) for v in g)))
                break
    return bad


def _cuts(way: tuple, g: tuple) -> bool:
    """Does the straight way ((x0, y0), (x1, y1)) cross the level or upright
    run G (x0, y0, x1, y1) strictly inside both?"""
    (ax, ay), (bx, by) = way
    if g[1] == g[3]:
        y = g[1]
        if (ay - y) * (by - y) >= 0 or ay == by:
            return False
        x = ax + (bx - ax) * (y - ay) / (by - ay)
        return g[0] < x < g[2]
    if g[0] == g[2]:
        x = g[0]
        if (ax - x) * (bx - x) >= 0 or ax == bx:
            return False
        y = ay + (by - ay) * (x - ax) / (bx - ax)
        return g[1] < y < g[3]
    return False


def gap_wires(sheet: sl.Sheet, segs: list[tuple]) -> list[tuple]:
    """Two runs of different nets in one line, end to end with a gap under
    GAP_MM and nothing drawn in it: the eye joins them into one wire.
    pd-trigger's VSENSE ran into CFG2 at one height, 5 mm apart, with the
    VSENSE label over the gap."""
    bad = []
    nets = getattr(sheet, "seg_net", None)
    if nets is None or len(nets) != len(segs):
        return bad
    things = [s.body_box() for s in sheet.syms]
    for i, a in enumerate(segs):
        for j in range(i + 1, len(segs)):
            b = segs[j]
            if nets[i] is nets[j]:
                continue
            for along, across in ((0, 1), (1, 0)):
                if not (a[across] == a[across + 2] == b[across] == b[across + 2]):
                    continue
                if a[along] == a[along + 2] or b[along] == b[along + 2]:
                    continue
                lo, hi = (a, b) if a[along] < b[along] else (b, a)
                gap = hi[along] - lo[along + 2]
                # a gap of just GAP_MM must read the same wherever the sheet is
                # shifted to: core's amp_a gained one by rounding, 1.27 mm lower
                if not 0 < gap < GAP_MM - 0.01:
                    continue
                y = a[across]
                box = [0.0] * 4
                box[along], box[along + 2] = lo[along + 2] + 0.01, hi[along] - 0.01
                box[across], box[across + 2] = y - 0.01, y + 0.01
                if any(_near(box, t, 0.0) for t in things):
                    continue
                bad.append(tuple(round(v, 2) for v in (*lo[:2], *hi[2:])))
    return bad


def _name_of(s, ws: list[tuple]):
    """A power symbol's name: the nearest word that spells it, within NAME_REACH."""
    body = s.body_box()
    cx, cy = (body[0] + body[2]) / 2, (body[1] + body[3]) / 2
    # a word inside a phrase is someone's note, not this mark's name:
    # pcb-0009's R1 prints "GND via 2x flange straps" just above its GND
    said = [w for w in ws if w[4] == s.value]
    # A centred value field identifies its own ink even beyond NAME_REACH.
    # J3's GND was 6.4 mm away across VAUX, with other GNDs on the sheet.
    at = getattr(s, "value_at", None)
    if at:
        for w in said:
            if math.dist(at, ((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)) < 0.25:
                return w
    name = min([w for w in said if _lone(w, ws)] or said,
               key=lambda w: math.hypot((w[0] + w[2]) / 2 - cx, (w[1] + w[3]) / 2 - cy),
               default=None)
    if name is not None and math.hypot((name[0] + name[2]) / 2 - cx,
                                       (name[1] + name[3]) / 2 - cy) > NAME_REACH:
        return None
    return name


def _lone(w: tuple, ws: list[tuple]) -> bool:
    """Whether a word stands alone on its line: no word a space away
    before or after it."""
    h = w[3] - w[1]
    cy = (w[1] + w[3]) / 2
    for o in ws:
        if o is w or abs((o[1] + o[3]) / 2 - cy) > h / 2:
            continue
        if max(o[0] - w[2], w[0] - o[2]) < PHRASE_GAP * max(h, o[3] - o[1]):
            return False
    return True


def mark_stray(sheet: sl.Sheet, ws: list[tuple]) -> list[tuple]:
    """Power symbols whose name is not clearly nearer its own glyph (by
    STRAY_OWN) than another part's body or pin tip, where a no-connect or a
    wire meets it, or another rail's glyph. pd-trigger's
    sideways GND marks printed their name past the glyph's tip: U1's GND read
    as J1's no-connects', D1's as R14's VIND. One entry per symbol: its name,
    its ref and the part it reads as naming."""
    bad = []
    marks = [s for s in sheet.syms if s.is_power and not s.is_flag]
    # every box once, not once per mark: it was 60 % of an hour's redraw of lite-main
    glyphs = [(s, s.body_box(notes=False)) for s in marks]
    parts = [(o.ref, o.body_box(notes=False), [(*at, *at) for at in map(o.pin_page, o.visible_pins())])
             for o in sheet.syms if not o.is_power] if marks else []
    for s, glyph in glyphs:
        name = _name_of(s, ws)
        if name is None:
            continue
        box = name[:4]
        mine = _box_gap(box, glyph)
        # a name in line with its glyph (across its middle) reads as its
        # own against one out of line: pcb-0020's GND on its pin's row by
        # U5, as near the long +3V3 arrow a row up as its small triangle
        lined = _lined_up(box, glyph)

        def gap(ob) -> float:
            if lined and not _lined_up(box, ob):
                return math.inf
            return _box_gap(box, ob)

        near = None
        for ref, body, tips in parts:
            # the tip the mark stands on is its own, not another part's
            d = min([gap(body)] + [gap(tp) for tp in tips if _box_gap(tp, glyph) > TIP_OWN])
            if d < mine + STRAY_OWN and (near is None or d < near[0]):
                near = (d, ref)
        for o, other in glyphs:
            if o is s or o.value == s.value:
                continue
            d = gap(other)
            if d < mine + STRAY_OWN and (near is None or d < near[0]):
                near = (d, o.value)
        if near is not None:
            bad.append((s.value, s.ref, near[1]))
    return bad


def _lined_up(box: tuple, other: tuple) -> bool:
    """Whether a box runs across the other's middle, across or down."""
    cx, cy = (other[0] + other[2]) / 2, (other[1] + other[3]) / 2
    return box[0] <= cx <= box[2] or box[1] <= cy <= box[3]


def _box_gap(a: tuple, b: tuple) -> float:
    """Clear distance between two (x0, y0, x1, y1) boxes, 0 if they touch."""
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


def _between(a: tuple, b: tuple, others: list) -> bool:
    """Another part's body inside the box that spans a and b."""
    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
    x1, y1 = max(a[2], b[2]), max(a[3], b[3])
    return any(o[0] < x1 and o[2] > x0 and o[1] < y1 and o[3] > y0 for o in others)


def pair_split(files: list[Path]) -> list[tuple]:
    """Transistor pairs drawn apart. Paired parts form groups (a pair of pairs
    is one group); each group should be one chain of neighbours. Neighbours
    are on one sheet, no other part between them, their bodies (pins
    included) within PAIR_MM. One entry per break in a chain: the refs on each
    side and how they are apart. Covers parallel and back-to-back sets only
    (a shared gate and a shared source, see sl.is_pair): a differential pair
    (shared tail, separate gates) or a mirror off a rail never matches, so 0
    here says nothing about those; they are a later rung."""
    qs, boxes = [], {}
    for f in files:
        sheet = sl.Sheet(f)
        for s in sheet.syms:
            if s.is_power:
                continue
            boxes.setdefault(f.name, []).append((s.ref, s.body_box()))
            if s.ref.startswith("Q"):
                qs.append((s.ref, f.name, s.body_box(), (sl.q_polarity(s), sl.q_roles(sheet, s, f.name))))
    near = list(range(len(qs)))

    def find(i):
        while near[i] != i:
            i = near[i]
        return i
    gaps = {}
    for i, a in enumerate(qs):
        for j in range(i + 1, len(qs)):
            b = qs[j]
            if not sl.is_pair(a[3], b[3]):
                continue
            d = _box_gap(a[2], b[2]) if a[1] == b[1] else math.inf
            others = [bx for r, bx in boxes.get(a[1], []) if r not in (a[0], b[0])]
            if d <= PAIR_MM and not _between(a[2], b[2], others):
                near[find(j)] = find(i)
            else:
                gaps[(i, j)] = d
    bad = []
    # the shortest gap first, so a break is named by the two parts nearest across it
    for (i, j), d in sorted(gaps.items(), key=lambda kv: (kv[1], qs[kv[0][0]][0], qs[kv[0][1]][0])):
        ci, cj = find(i), find(j)
        if ci != cj:     # a break: join the two sides, so each break counts once
            near[cj] = ci
            bad.append((qs[i][0], qs[j][0], "other sheet" if d == math.inf
                        else f"{d:.1f} mm" if d > PAIR_MM else "parts between"))
    return bad


def off_page(sheet: sl.Sheet, ws: list[tuple]) -> list[tuple]:
    """(what, x, y) for each wire, part, label and printed word that runs past
    the paper's edge; none if the sheet does not say its paper."""
    size = sl._paper_size(sheet.root)
    if size is None:
        return []

    def out(x0, y0, x1, y1):
        return (min(x0, x1) < -EDGE or min(y0, y1) < -EDGE
                or max(x0, x1) > size[0] + EDGE or max(y0, y1) > size[1] + EDGE)
    found = [("wire", round(a[0], 1), round(a[1], 1)) for pts in sheet.wires
             for a, b in zip(pts, pts[1:]) if out(*a, *b)]
    found += [(s.ref, round(s.at[0], 1), round(s.at[1], 1)) for s in sheet.syms
              if out(*s.body_box())]
    for k in ("label", "global_label", "hierarchical_label"):
        for lab in sl.sr._kids(sheet.root, k):
            x, y = (float(v) for v in sl.sr._kid(lab, "at")[1:3])
            if out(x, y, x, y):
                found.append((str(lab[1]), round(x, 1), round(y, 1)))
    return found + [(w[4], round(w[0], 1), round(w[1], 1)) for w in ws if out(*w[:4])]


def measure(sch: Path, cli: str) -> dict:
    sheet = sl.Sheet(sch)
    with tempfile.TemporaryDirectory() as td:
        pdf = Path(td) / "s.pdf"
        sl.kicad([cli, "sch", "export", "pdf", "-o", str(pdf), str(sch)], check=True)
        ws = words(pdf)
    joins = _joins(ws, {t for t in re.findall(r'"([^"\n]* [^"\n]*)"', Path(sch).read_text())})
    # what a library symbol prints inside its own body is the library's, not the layout's
    ics = [s.body_box() for s in sheet.syms if not s.is_power and not sl.passive_like(s)]
    # ... and a note's own lines are its author's
    for h, s, e in sl.forms(sheet.text, *sheet.body):
        if h == "text_box":
            m = re.search(r'\(at (\S+) (\S+)[^()]*\)\s*\(size (\S+) (\S+)\)', sheet.text[s:e])
            if m:
                x, y, bw, bh = map(float, m.groups())
                ics.append((x, y, x + bw, y + bh))
    inside = [any(b[0] <= (w[0] + w[2]) / 2 <= b[2] and b[1] <= (w[1] + w[3]) / 2 <= b[3]
                  for b in ics) for w in ws]
    tt, tc = [], []
    for i, a in enumerate(ws):
        for j, b in enumerate(ws[i + 1:], i + 1):
            if inside[i] and inside[j]:
                continue
            if _hit(a, b):
                tt.append((a[4], b[4], round(a[0], 1), round(a[1], 1)))
            elif _touch(a, b):
                tc.append((a[4], b[4], round(a[0], 1), round(a[1], 1)))
    segs = _segs(sheet)
    bodies, legs = [], []
    for s in sheet.syms:
        if not s.is_power and sl.passive_like(s) and s.geo:
            # the drawn body only: a pin's own line may carry text beside it,
            # and a note written in the symbol is text, not body (its words
            # lay on the box it stretched, five hits from one resistor)
            pts = [sr._xform_geom(g, s.at, s.mirror).bounds for g in sr.lib_shape(s.geo)]
            if pts:
                bodies.append((min(p[0] for p in pts), min(p[1] for p in pts),
                               max(p[2] for p in pts), max(p[3] for p in pts)))
            # its pin lines carry its own text, but not a neighbour's:
            # pd-trigger's C1B value ran across F1's leg, "50V |X5R"
            own = set(f"{s.ref} {s.value}".split())
            for pin in s.visible_pins():
                tip, (ox, oy) = s.pin_page(pin), s.pin_out(pin)
                inner = (tip[0] - ox * pin.length, tip[1] - oy * pin.length)
                legs.append(((min(tip[0], inner[0]) - 0.13, min(tip[1], inner[1]) - 0.13,
                              max(tip[0], inner[0]) + 0.13, max(tip[1], inner[1]) + 0.13), own))
    tp = [w[4] for w in ws if any(_hit(w, b) for b in bodies)
          or any(w[4] not in own and _hit(w, g, 0.1) for g, own in legs)]
    tw = text_wire(ws, segs, joins + port_arrows(sheet))
    cw = close_wires(segs)
    dt = detours(sheet.wires, (s.pin_page(p) for s in sheet.syms for p in s.visible_pins()))
    xw = wire_cross(segs)
    xt = wire_touch(sheet, segs)
    lt = [(n, at) for n, at, _s in sl.label_twins(sheet)]
    nu = sorted(s.ref for s in sheet.syms if sl.q_against(s))
    mw = mark_wire(sheet, ws, segs)
    gw = gap_wires(sheet, segs)
    ms = mark_stray(sheet, ws)
    # this sheet's pairs alone, so every layout pass's gate (they read only
    # this dict) refuses a move that puts a part between paired transistors
    ps = pair_split([sch])
    op = off_page(sheet, ws)
    return {"words": len(ws), "text_text": len(tt), "text_touch": len(tc),
            "text_wire": len(tw), "text_part": len(tp),
            "close_wires": len(cw), "wire_cross": len(xw), "wire_touch": len(xt),
            "label_twin": len(lt), "not_upright": len(nu),
            "mark_wire": len(mw), "mark_stray": len(ms), "gap_wires": len(gw),
            "pair_split": len(ps), "detours": len(dt),
            "off_page": len(op),
            "examples": {"text_text": tt[:8], "text_touch": tc[:8], "text_wire": tw[:8],
                         "text_part": tp[:8], "close_wires": cw[:6], "wire_cross": xw[:6], "wire_touch": xt[:6],
                         "label_twin": lt[:6], "detours": dt[:6],
                         "not_upright": nu[:8],
                         "mark_wire": mw[:8], "mark_stray": ms[:8], "gap_wires": gw[:6],
                         "off_page": op[:8]}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sch", required=True, type=Path)
    ap.add_argument("--out", type=Path)
    for k in ("text-text", "text-touch", "text-wire", "text-part", "close-wires", "not-upright",
              "mark-wire", "mark-stray", "gap-wires", "wire-cross", "wire-touch", "label-twin",
              "pair-split", "detours", "off-page"):
        ap.add_argument(f"--max-{k}", type=int)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    try:
        cli = sl._cli()
        res = {"sheets": {}}
        for f in sl.sheet_files(a.sch):
            res["sheets"][f.name] = measure(f, cli)
        tot = {k: sum(s[k] for s in res["sheets"].values())
               for k in ("words", "text_text", "text_touch", "text_wire", "text_part", "close_wires",
                         "not_upright", "mark_wire", "mark_stray", "gap_wires", "wire_cross",
                         "wire_touch", "label_twin", "detours", "off_page")}
        ps = pair_split(sl.sheet_files(a.sch))
        tot["pair_split"] = len(ps)
        res["pair_split"] = ps
        res["total"] = tot
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": str(e)}))
        return 2
    text = json.dumps(res, indent=1)
    if a.out:
        a.out.write_text(text, encoding="utf-8")
    else:
        print(text)
    over = [k for k, lim in (("text_text", a.max_text_text), ("text_touch", a.max_text_touch),
                             ("text_wire", a.max_text_wire),
                             ("text_part", a.max_text_part), ("close_wires", a.max_close_wires),
                             ("not_upright", a.max_not_upright), ("mark_wire", a.max_mark_wire),
                             ("mark_stray", a.max_mark_stray),
                             ("gap_wires", a.max_gap_wires), ("wire_cross", a.max_wire_cross),
                             ("wire_touch", a.max_wire_touch),
                             ("label_twin", a.max_label_twin),
                             ("detours", a.max_detours),
                             ("off_page", a.max_off_page),
                             ("pair_split", a.max_pair_split))
            if lim is not None and tot[k] > lim]
    return 1 if over else 0


if __name__ == "__main__":
    sys.exit(main())

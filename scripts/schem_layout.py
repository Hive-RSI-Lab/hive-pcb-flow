#!/usr/bin/env python
"""schem_layout.py - redraw a generated schematic so a person can read it.

schlib's generators give every pin a short stub and a net label, and put parts
in whatever grid the generator chose, so the sheet says which pin goes where
only through matching text. This pass redraws a finished .kicad_sch:

- each IC or connector is a block, with its passives around it: series parts in
  line with the pin they serve, shunts hanging off that line, decoupling caps
  in banks above it, one bank per rail, on a shared rail and ground wire;
- nets inside a block, and short nets between blocks, are drawn as real wires
  (a maze router, so wires go around parts and cross as little as they can);
- rails end in their power symbols, ground down and supplies up;
- blocks run left to right by signal direction;
- only Reference and Value stay visible.

A net that cannot be wired sensibly, or that spreads over many blocks, keeps
its labels: that is what a person would draw for an SPI bus too.

It changes the drawing and nothing else. Every symbol keeps its UUID (the PCB's
footprint paths use them), every net keeps every name it had, and the run is
gated on the kicad-cli netlist: same net names, same pins on each, same part
stamps. A sheet that fails the gate is left as it was, and if ERC finds more
errors than before, all of them are, so a bad redraw can't reach a board. Sheets
that a person drew (real wires already), and root sheets with sheet boxes, are
not redrawn. On a root sheet the only change is that a label at the outer end
of a sheet pin's stub is turned to read away from the box, when its text on
that side is clear of wires, labels, boxes and the page frame; the netlist gate
holds for that too. In a --out-dir copy, a dual transistor drawn in one body may
be drawn as its two units, when fewer signals then run right to left; its second
unit adds one stamp to the part's entry, and every net stays as it was.

Contract (SPEC section 6): argparse, JSON to stdout or --out, exit 0/1/2.
  0 = every sheet redrawn or rightly skipped, netlist identical
  1 = at least one sheet failed its gate and was left as it was
  2 = internal error / bad arguments

Examples:
  schem_layout.py --sch boards/b/kicad/b.kicad_sch               # in place
  schem_layout.py --sch b.kicad_sch --out-dir /tmp/view          # a redrawn copy

--out-dir copies only the sheet, project and lib-table files, not the board's
../lib. ERC on the copy then shows lib_symbol_issues and footprint_link_issues
warnings for every part; they come from the copy, not the redraw (the report's
copy_libs_missing names the paths). Compare ERC errors only, as the gate does.
"""
from __future__ import annotations

import argparse
import heapq
import itertools
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import sexpdata  # noqa: E402

import env  # noqa: E402
import schem_refdes as sr  # noqa: E402

G = 1.27                 # the schematic grid, mm
STUB = 2.54              # pin stub
PART_GAP = 5.08          # between neighbours on a strip
ROW_GAP = 2.54           # between strips
STRIP_FAN = 6            # a strip ends at a net whose parts lead this many ways
BLOCK_GAP = 15.24        # between blocks
A3_ROW = 390.0           # mm: the widest drawing an A3 takes, inside its frame
PAIR_GAP = 12.7          # between the halves of a transistor pair, plus the names that face
LABEL_ARROW = 3.81       # a global label's arrow and the stub before it, past its text
BANK_GAP = 7.62          # between decoupling banks
TEXT_W = 1.1             # mm per character, as kicad-cli draws 1.27 mm text
NS = uuid.UUID("6f0c2f9e-52a5-4c3e-9d7f-3b1d3c1e7a11")

MAX_LABEL_PINS = 5       # a net on more pins than this between blocks keeps labels
MAX_WIRE_MM = 90.0       # ... and so does one longer than this
MAX_CROSSINGS = 2        # ... or one that would cross more wires than this
TURN_NAME = 8.0          # a name longer than this reads level off a vertical pin
MERGE_RAIL = 7.62        # rail pins this close on a side share one symbol
SNUG = 0.7               # router's extra cost a cell for running one pitch from a wire
NAME_ROOM = (4, 8)       # cells out from a pin a name may need, past its reserved stub
NAME_REACH_MAX = 18      # the furthest a pin's name room runs, however long the name
FRONT = 3.0              # router's extra cost a cell for taking another pin's name room:
                         # past a pin row's names a short detour beats a wire under them
FRONT_CUT = 6.0          # ... and more for a wire across that room, not along it: such a
                         # wire cuts the name in two. rf-plasma's CTRL_EN_C looped round
                         # four cells off its pins, across HW_RF_EN's and CTRL_EN_B's names
FRONT_CUT_LEFT = 2.0     # ... and a cell's worth for each cell of the name still ahead:
                         # cutting a long name should never beat going round its end
TEXT_H = 1.27            # what a line of text takes, across its run
TEXT_PAD = 0.3           # clear room kept round text when it is placed
REAL_HIT = 1.0           # what text costs for lying on a thing, not just near it
INK_CLEAR = 0.21         # mm two names' boxes keep apart for their ink to: 0.075 over
                         # a name's box each side, 0.135 for one with an underscore
NOTES_IN_FIELD_BOX = False  # a note written in a symbol is text to clear, not part body
OFF_GRID = 0.635         # half a grid step: wires run on the grid, text ending on it touches them
SHUNT_TEXT = 4.87        # a shunt's text offset 2.54, the next body's half width 2.03, TEXT_PAD

_GND = re.compile(r"(^|[/_.])(A|D|P|S|C|E|R|H)?(GND|VSS|VEE|0V(?!\d))([A-Z0-9_]*)$", re.I)
_RAIL = re.compile(r"^(\+|-)?\d+V\d*|^\+|^V(CC|DD|BUS|IN|BAT|SYS|REF|OUT|S)\b"
                   r"|^V(CC|DD)|^(\+?)\d+V\d*", re.I)
_NEG_RAIL = re.compile(r"^-\d|^V?_?NEG(_?\d|$)|^VN\d", re.I)     # a supply below ground
_NOT_RAIL = re.compile(r"(^|[/_])(SW|LX|PH|PHASE|BST|BOOT|HO|LO|FB|COMP|SS|EN)\d*$", re.I)
_SIDES = {(-1, 0): "L", (1, 0): "R", (0, -1): "T", (0, 1): "B"}


class LayoutError(RuntimeError):
    """This sheet can't be redrawn; it stays as it was."""


def snap(v: float, g: float = G) -> float:
    return round(round(v / g) * g, 4)


def cell(p) -> tuple[int, int]:
    return (round(p[0] / G), round(p[1] / G))


def pos(c) -> tuple[float, float]:
    return (round(c[0] * G, 4), round(c[1] * G, 4))


def snap_up(v: float, g: float = 2.54) -> float:
    return round(math.ceil(v / g - 1e-6) * g, 4)


def fmt(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _uuid(*parts) -> str:
    return str(uuid.uuid5(NS, "/".join(str(p) for p in parts)))


def text_w(s: str) -> float:
    """Room to leave for a line of text when laying parts out."""
    return max(len(s), 1) * TEXT_W + 0.3


# kicad-cli's stroke font: each glyph's advance, per mm of text size, read
# from the Type 3 fonts in its PDFs. A word's ink, as schem_lint measures it,
# is the advances times the size plus the pen, to the hundredth of a mm.
_ADV = {}
for _a, _cs in ((0.381, "`"), (0.4762, "!',.:;Iij"), (0.5238, "l"), (0.5714, "^ft"),
                (0.619, "r"), (0.6667, "()[]{}"), (0.7143, "~"), (0.7619, " *JT_vy"),
                (0.8095, "Lksxz"), (0.8571, "?AFVYce"), (0.9048, "Eabdghnopqu"),
                (0.9524, "$0123456789SXZ|"), (1.0, "#BCDGKPR"), (1.0476, "/HNOQUw"),
                (1.1429, "%MW"), (1.2381, "&+-<=>"), (1.2857, "@"), (1.3333, "m")):
    _ADV.update(dict.fromkeys(_cs, _a))
TEXT_SIZE = 1.27
INK_PEN = 0.1524         # the pen's width, half of it past each end of the word


def ink_w(s: str) -> float:
    """How wide a line of 1.27 mm text is drawn. text_w guesses 1.1 mm a
    letter: +3V3 is 5.2 mm of ink against 4.7 guessed, 1111 is 4.8 against
    4.7, IiIi is 2.6 against 4.7, so a name was boxed narrower or wider than
    it is and placed by a box that wasn't its own."""
    return TEXT_SIZE * sum(_ADV.get(c, 1.1) for c in s) + INK_PEN


# ------------------------------------------------------------------ text forms

def forms(text: str, start: int = 0, end: int | None = None):
    """(head, open, close) of each top-level form of text[start:end]."""
    end = len(text) if end is None else end
    depth, i, open_at = 0, start, -1
    while i < end:
        ch = text[i]
        if ch == '"':
            i += 1
            while i < end and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif ch == "(":
            if depth == 0:
                open_at = i
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                m = re.match(r"\(([^\s()]+)", text[open_at:open_at + 40])
                yield (m.group(1) if m else "", open_at, i + 1)
        i += 1


def q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


# ---------------------------------------------------------------------- parse

class Pin:
    __slots__ = ("num", "name", "type", "lx", "ly", "ang", "unit", "hidden", "length")

    def __init__(self, num, name, typ, lx, ly, ang, unit, hidden, length=2.54):
        self.num, self.name, self.type = num, name, typ
        self.lx, self.ly, self.ang = lx, ly, ang
        self.unit, self.hidden = unit, hidden
        self.length = length


def _lib_pins(sym) -> list[Pin]:
    """The pins of an embedded library symbol, with their unit (0 = all)."""
    out = []
    name = str(sr._tok(sym[1]))
    short = name.split(":")[-1]
    for sub in sr._kids(sym, "symbol"):
        sub_name = str(sr._tok(sub[1]))
        m = re.match(re.escape(short) + r"_(\d+)_(\d+)$", sub_name)
        unit = int(m.group(1)) if m else 0
        if m and int(m.group(2)) > 1:   # a De Morgan alternate draws the same pins
            continue
        for p in sr._kids(sub, "pin"):
            at = sr._nums(sr._kid(p, "at"))
            nm = sr._kid(p, "name")
            no = sr._kid(p, "number")
            ln = sr._kid(p, "length")
            hidden = sr._yes(p, "hide") or any(
                sr._tok(x) == "hide" for x in p[1:] if not isinstance(x, list))
            out.append(Pin(str(sr._tok(no[1])) if no else "?",
                           str(sr._tok(nm[1])) if nm else "",
                           str(sr._tok(p[1])), at[0], at[1],
                           at[2] if len(at) > 2 else 0.0, unit, hidden,
                           sr._nums(ln)[0] if ln is not None else 2.54))
    return out


def _pin_text_style(sym) -> tuple[bool, bool]:
    """(numbers shown, names drawn outside the body) for a library symbol.
    A names offset of 0 puts the name over the pin line and the number under it."""
    pn = sr._kid(sym, "pin_numbers")
    shown = not (pn is not None and (sr._yes(pn, "hide") or any(
        sr._tok(x) == "hide" for x in pn[1:] if not isinstance(x, list))))
    pm = sr._kid(sym, "pin_names")
    off = sr._kid(pm, "offset") if pm is not None else None
    outside = off is not None and abs(sr._nums(off)[0]) < 1e-6
    return shown, outside


class Sym:
    """One placed symbol: where it was, where it goes, what its pins do."""

    inward = False  # both pins of a two-pin part say their wire leaves inward

    text_dx: float | None = None  # where a drawing left room for its name: right of its middle

    def __init__(self, raw, form_text, libs_pins, libs_geo):
        self.text = form_text
        self.ref = "?"
        self.turn_pin = None  # a staircase pull-up's pin: its wire turns a cell out
        self.stair_rows: set = set()  # its pins a staircase row runs along: no name off them
        self.value = ""
        for p in sr._kids(raw, "property"):
            k = str(sr._tok(p[1]))
            if k == "Reference":
                self.ref = str(sr._tok(p[2]))
            elif k == "Value":
                self.value = str(sr._tok(p[2]))
                anchor = sr._kid(p, "at")
                if anchor is not None and sr._kid(p, "hide") is None:
                    self.value_at = tuple(sr._nums(anchor)[:2])
        self.lib_id = str(sr._tok(sr._kid(raw, "lib_id")[1]))
        at = sr._nums(sr._kid(raw, "at"))
        self.at = (at[0], at[1], at[2] if len(at) > 2 else 0.0)
        mir = sr._kid(raw, "mirror")
        self.mirror = str(sr._tok(mir[1])) if mir is not None else None
        self.mirror0 = self.mirror
        u = sr._kid(raw, "unit")
        self.unit = int(sr._nums(u)[0]) if u is not None else 1
        self.uuid = str(sr._tok(sr._kid(raw, "uuid")[1]))
        self.pins = [p for p in libs_pins.get(self.lib_id, [])
                     if p.unit in (0, self.unit)]
        self.geo = libs_geo.get(self.lib_id)
        self.new_at: tuple | None = None
        self.placed = False
        self.is_power = self.lib_id.startswith("power:") or self.ref.startswith(("#PWR", "#FLG"))
        self.is_flag = self.is_power and "PWR_FLAG" in self.lib_id
        self.numbers_shown, self.names_outside = True, False
        self.inward = self._pins_face_in()

    def _pins_face_in(self) -> bool:
        """Whether both pins of a two-pin part say their wire leaves toward
        the other pin. Some vendor symbols have both angles half a turn out, so
        a bank stood the part upside down and drew its rail and its ground
        along one row (mains-psu's C3). Where the pins sit is right."""
        pins = self.visible_pins()
        if len(pins) != 2:
            return False
        a, b = pins
        dx, dy = b.lx - a.lx, b.ly - a.ly

        def toward(p, sx, sy):   # a wire leaves against the pin's angle
            r = math.radians(p.ang)
            return -(math.cos(r) * sx + math.sin(r) * sy) > 0.01

        return toward(a, dx, dy) and toward(b, -dx, -dy)

    def key(self):
        return (self.ref, self.unit)

    def visible_pins(self):
        return [p for p in self.pins if not p.hidden or self.is_power]

    def pin_page(self, pin: Pin, at=None, mirror="keep"):
        at = at or self.new_at or self.at
        mir = self.mirror if mirror == "keep" else mirror
        return sr.to_page(pin.lx, pin.ly, at, mir)

    def pin_out(self, pin: Pin, at=None) -> tuple[int, int]:
        """Page direction a wire leaves this pin."""
        a = math.radians(pin.ang)
        at = at or self.new_at or self.at
        tip = sr.to_page(pin.lx, pin.ly, at, self.mirror)
        inner = sr.to_page(pin.lx + math.cos(a), pin.ly + math.sin(a), at, self.mirror)
        k = -1 if self.inward else 1
        return (k * round(tip[0] - inner[0]), k * round(tip[1] - inner[1]))

    def body_box(self, at=None, notes: bool = True):
        """(x0, y0, x1, y1) of the graphics and pins at this placement. With
        notes=False, without text written in the symbol: a note beside a
        resistor ("GND via 2x flange straps") stretched the box its name was
        placed round, so the name went down onto the note."""
        at = at or self.new_at or self.at
        pts = []
        if self.geo:
            geo = sr.lib_unit(self.geo, self.unit)
            drawn = geo["graphics"] if notes else sr.lib_shape(geo)
            for g in drawn + geo["pins"]:
                x0, y0, x1, y1 = sr._xform_geom(g, at, self.mirror).bounds
                pts += [(x0, y0), (x1, y1)]
        if not pts:
            pts = [(at[0], at[1])]
        return (min(p[0] for p in pts), min(p[1] for p in pts),
                max(p[0] for p in pts), max(p[1] for p in pts))

    def note_boxes(self, at=None) -> list:
        """Page boxes of text written in the symbol, each on its own."""
        at = at or self.new_at or self.at
        if not self.geo:
            return []
        geo = sr.lib_unit(self.geo, self.unit)
        return [tuple(sr._xform_geom(g, at, self.mirror).bounds) for g in geo.get("notes", ())]


class Net:
    def __init__(self, nid):
        self.id = nid
        self.pins: list[tuple[Sym, Pin]] = []
        self.locals: list[str] = []
        self.plain_too: list = []        # names it writes both as a port and as a plain label
        self.globals: list[tuple[str, str]] = []
        self.hiers: list[tuple[str, str]] = []
        self.power: list[Sym] = []
        self.flags: list[Sym] = []
        self.ground = False
        self.rail = False
        self.level = 2       # where a person hangs it: 2 a supply, 1 ground, 0 under it
        self.anchored = False

    @property
    def low(self) -> bool:
        """Drawn at the bottom of the parts on it: ground, a pack's return
        (bms-4s's BAT_N) or a supply below ground (electrometer's -2V5A)."""
        return self.level < 2

    def names(self):
        return (self.locals + [g[0] for g in self.globals] + [h[0] for h in self.hiers]
                + [s.value for s in self.power])

    def name(self) -> str:
        n = self.names()
        return n[0] if n else f"#{self.id}"


class Sheet:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.text = self._read()
        self.root = sexpdata.loads(self.text)
        block = sr._kid(self.root, "lib_symbols")
        libs_pins, styles = {}, {}
        for s in (sr._kids(block, "symbol") if block else []):
            libs_pins[str(sr._tok(s[1]))] = _lib_pins(s)
            styles[str(sr._tok(s[1]))] = _pin_text_style(s)
        self.geo = sr.parse_lib_symbols(self.root)
        top = next(forms(self.text))
        self.body = (top[1] + 1, top[2] - 1)
        self.top_forms = list(forms(self.text, *self.body))
        raw_syms = sr._kids(self.root, "symbol")
        sym_texts = [self.text[a:b] for h, a, b in self.top_forms if h == "symbol"]
        if len(raw_syms) != len(sym_texts):
            raise LayoutError("symbol forms don't line up")
        self.syms = [Sym(r, t, libs_pins, self.geo) for r, t in zip(raw_syms, sym_texts)]
        for s in self.syms:
            s.numbers_shown, s.names_outside = styles.get(s.lib_id, (True, False))
        self.wires = [sr._pts(w) for w in sr._kids(self.root, "wire")]
        self.has_sheets = bool(sr._kids(self.root, "sheet"))
        self.has_bus = bool(sr._kids(self.root, "bus"))
        self.nets: list[Net] = []
        self.pin_net: dict[tuple, Net] = {}
        self.nc_pins: list[tuple[Sym, Pin]] = []
        self._connect()

    def _read(self) -> str:
        return self.path.read_text(encoding="utf-8")

    def _connect(self):
        parent: dict = {}

        def find(a):
            parent.setdefault(a, a)
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        def union(a, b):
            parent[find(a)] = find(b)

        segs = []
        for pts in self.wires:
            for a, b in zip(pts, pts[1:]):
                ca, cb = cell(a), cell(b)
                segs.append((ca, cb))
                union(("c", ca), ("c", cb))

        def on_wires(c):
            """A point joins every wire it touches."""
            for a, b in segs:
                if (a[0] == b[0] == c[0] and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])) or \
                   (a[1] == b[1] == c[1] and min(a[0], b[0]) <= c[0] <= max(a[0], b[0])):
                    union(("c", c), ("c", a))

        # a wire's end on another wire's span is a connection (a crossing isn't)
        for a, b in segs:
            on_wires(a)
            on_wires(b)
        for j in sr._kids(self.root, "junction"):
            on_wires(cell(sr._nums(sr._kid(j, "at"))))

        tags = defaultdict(list)
        for kind in ("label", "global_label", "hierarchical_label"):
            for lb in sr._kids(self.root, kind):
                c = cell(sr._nums(sr._kid(lb, "at")))
                on_wires(c)
                name = str(sr._tok(lb[1]))
                shape = sr._kid(lb, "shape")
                shape = str(sr._tok(shape[1])) if shape is not None else ""
                tags[("c", c)].append((kind, name, shape))
                # the same name on one sheet is one net
                union(("c", c), ("sheet" if kind != "global_label" else kind, name))

        attach = []
        for s in self.syms:
            for p in s.visible_pins():
                c = cell(s.pin_page(p))
                on_wires(c)
                attach.append((("c", c), s, p))
                if s.is_power and not s.is_flag:
                    union(("c", c), ("power", s.value))

        by_root: dict = {}

        def net_of(key):
            r = find(key)
            if r not in by_root:
                by_root[r] = Net(len(by_root))
                self.nets.append(by_root[r])
            return by_root[r]

        for key, items in sorted(tags.items(), key=lambda kv: kv[0][1]):
            n = net_of(key)
            for kind, name, shape in items:
                if kind == "label" and name not in n.locals:
                    n.locals.append(name)
                elif kind == "global_label" and (name, shape) not in n.globals:
                    n.globals.append((name, shape))
                elif kind == "hierarchical_label" and (name, shape) not in n.hiers:
                    n.hiers.append((name, shape))

        nc = {cell(sr._nums(sr._kid(x, "at"))) for x in sr._kids(self.root, "no_connect")}
        # a hidden pin isn't drawn on, but its no-connect flag is still wanted
        for s in self.syms:
            if not s.is_power:
                for p in s.pins:
                    if p.hidden and cell(s.pin_page(p)) in nc:
                        self.nc_pins.append((s, p))
        for key, s, p in attach:
            n = net_of(key)
            if s.is_flag:
                n.flags.append(s)
            elif s.is_power:
                n.power.append(s)
            elif key[1] in nc:
                self.nc_pins.append((s, p))
            else:
                n.pins.append((s, p))
                self.pin_net[(s.key(), p.num)] = n

        # what schem_lint asks of the drawing: whose net each wire run and
        # each power symbol is on (the same Net object is the same net)
        self.seg_net = [net_of(("c", a)) for a, _b in segs]
        self.sym_net = {id(s): net_of(key) for key, s, _p in attach if s.is_power}
        self.nets = [n for n in self.nets if n.pins or n.power or n.flags or n.names()]
        for n in self.nets:
            # a local label named like the net's port or symbol adds nothing
            stronger = {x[0] for x in n.hiers + n.globals} | {s.value for s in n.power}
            n.plain_too = [x for x in n.locals if x in stronger]
            n.locals = [x for x in n.locals if x not in stronger]
        for n in self.nets:
            names = n.names()
            n.ground = any(_GND.search(x) for x in names) or \
                any("GND" in s.lib_id.upper() for s in n.power)
            n.rail = n.ground or bool(n.power) or any(_RAIL.search(x) for x in names)
        supplies = {s.value for n in self.nets for s in n.power}
        for n in self.nets:
            vals = {s.value for s in n.power}
            if n.ground or any(v.endswith("_N") and v[:-1] + "P" in supplies for v in vals):
                n.level = 1
            elif any(_NEG_RAIL.search(v) for v in vals):
                n.level = 0
        # a supply no symbol or name gives away: several parts draw on it, or it
        # is bypassed to ground. One power pin alone may be a switch node or a
        # bootstrap, which a datasheet types as power but a person draws as signal.
        for n in self.nets:
            if n.rail or any(_NOT_RAIL.search(x) for x in n.names()):
                continue
            power = sum(1 for s, p in n.pins
                        if p.type in ("power_in", "power_out") and len(s.pins) > 2)
            if power >= 2:
                n.rail = True
            elif power == 1:
                for s, p in n.pins:
                    if len(s.pins) == 2:
                        o = next((q2 for q2 in s.pins if q2 is not p), None)
                        other = self.pin_net.get((s.key(), o.num)) if o else None
                        if other is not None and other.ground:
                            n.rail = True

    def hand_drawn(self) -> bool:
        """True when wires already join pins: nothing here for this pass."""
        pins = defaultdict(int)
        for s in self.syms:
            if s.is_power:
                continue
            for p in s.visible_pins():
                pins[cell(s.pin_page(p))] += 1
        joined = 0
        for pts in self.wires:
            ends = [cell(pts[0]), cell(pts[-1])]
            if sum(1 for e in ends if e in pins) == 2:
                joined += 1
        # the generators never tee a wire or run one pin to another
        return bool(sr._kids(self.root, "junction")) or joined > 0.05 * len(self.wires)


# --------------------------------------------------------------------- drawing

class Drawing:
    """What a redraw puts on the sheet, in page coordinates."""

    def __init__(self, sheet: Sheet, power_base: int):
        self.sheet = sheet
        self.power_i = power_base
        self.clones: list[str] = []
        self.wires: dict = {}        # net id -> set of (cell, cell) unit steps
        self.labels: list[dict] = []
        self.ncs: list[tuple] = []
        self.blocked: dict = {}      # cell -> kind
        self.pin_cells: dict = {}    # cell -> net id (a pin: others may not touch)
        self.stub_cells: dict = {}   # of those, a pin's own stub -> cells past its tip
        self.fronts: dict = {}       # cell -> net id: room out from a pin for its name
        self.front_level: dict = {}  # cell -> True when that name reads level
        self.front_left: dict = {}   # cell -> cells of that name still to run past it
        self.rooms: dict = {}        # cell -> set of (part, pin) whose name room it is
        self.hwires: dict = {}       # cell -> net id, a horizontal wire through it
        self.vwires: dict = {}
        self.nodes: dict = {}        # cell -> net id: wire ends, bends, pins
        self.power_pins: set = set()
        self.fixed_text: list = []   # boxes of text that sits where it sits
        self.power_boxes: list = []  # boxes of the power symbols drawn
        self.body_boxes: list = []   # boxes of the parts' bodies, as drawn

    # -- obstacles
    def block_box(self, box, kind="body", pad=0.0):
        x0, y0, x1, y1 = box
        if kind == "body":
            self.body_boxes.append(box)
        cx0, cy0 = cell((x0 - pad, y0 - pad))
        cx1, cy1 = cell((x1 + pad, y1 + pad))
        for x in range(cx0, cx1 + 1):
            for y in range(cy0, cy1 + 1):
                self.blocked.setdefault((x, y), kind)

    def block_text(self, s: str, at, justify: str | None, vertical=False, fixed=True,
                   pad=0.0):
        box = text_box(s, at, justify, vertical)
        self.block_box(box, "text", pad=pad)
        if fixed:
            self.fixed_text.append(box)

    def text_hits(self, box, net_id: int) -> int:
        """Cells of this box something else already takes."""
        hits = 0
        cx0, cy0 = cell((box[0], box[1]))
        cx1, cy1 = cell((box[2], box[3]))
        for x in range(cx0, cx1 + 1):
            for y in range(cy0, cy1 + 1):
                c = (x, y)
                if c in self.blocked or self.hwires.get(c, net_id) != net_id \
                        or self.vwires.get(c, net_id) != net_id:
                    hits += 1
        return hits

    # -- wires
    def add_path(self, net: Net, cells: list[tuple]) -> None:
        steps = self.wires.setdefault(net.id, set())
        for a, b in zip(cells, cells[1:]):
            steps.add((min(a, b), max(a, b)))
            table = self.hwires if a[1] == b[1] else self.vwires
            lo, hi = min(a, b), max(a, b)
            for x in range(lo[0], hi[0] + 1):
                for y in range(lo[1], hi[1] + 1):
                    table[(x, y)] = net.id
        for c in (cells[0], cells[-1]):
            self.nodes[c] = net.id
        for a, b, d in zip(cells, cells[1:], cells[2:]):
            if (a[0] == b[0]) != (b[0] == d[0]):
                self.nodes[b] = net.id

    def wire(self, net: Net, p, q2) -> None:
        """A straight wire; the caller knows this run is clear."""
        a, b = cell(p), cell(q2)
        if a == b:
            return
        path = [a]
        dx = (b[0] > a[0]) - (b[0] < a[0])
        dy = (b[1] > a[1]) - (b[1] < a[1])
        c = a
        while c != b:
            c = (c[0] + dx, c[1] + dy)
            path.append(c)
        self.add_path(net, path)

    # -- net ends
    def label(self, kind: str, name: str, at, d: tuple[int, int], shape: str = "") -> None:
        ang = {(1, 0): 0, (-1, 0): 180, (0, -1): 90, (0, 1): 270}[d]
        just = "left" if ang in (0, 90) else "right"
        self.labels.append({"kind": kind, "name": name, "at": at, "ang": ang,
                            "just": just, "shape": shape})
        off = PORT_TEXT[kind]
        tx = (at[0] + d[0] * off, at[1] + d[1] * off)
        vertical = ang in (90, 270)
        if kind != "label":
            # its text is one cell high, centred on the wire: its edges sit
            # on the half-cell lines, so a box as drawn rounds into the rows
            # either side too. The row below is where the next pin's plain
            # label draws its text, 0.2 mm clear of this one, so that name
            # ran its stub out across another net's upright wire instead
            # (iso-io's MCU_SWDIO under the USB_DP port). Inset a hair so
            # it takes its own row only, if its ink stays there (row_pad).
            box = text_box(name, tx, just, vertical)
            self.block_box(box, "text", pad=row_pad(name))
            self.fixed_text.append(box)
        else:
            # KiCad draws the text 1.1 mm off the wire: block where it is
            # drawn, so a wire routed later keeps off its letters. Not a box
            # centred on the wire as well: that one reached the row below,
            # the text row of the next pin's name, which then ran its stub
            # out past it and across another net's upright wire
            # (bldc-drive's MCU_SWCLK under MCU_SWDIO)
            lifted = label_text_box(name, at, just, vertical)
            self.block_box(lifted, "text")
            self.fixed_text.append(lifted)

    def power_clone(self, proto: Sym, at, d: tuple[int, int]) -> None:
        """Another copy of this rail's power symbol, its pin at `at`, its body
        running along d."""
        self.power_i += 1
        ref = f"#PWR{self.power_i}"
        lx, ly = 0.0, 0.0
        if proto.pins:
            lx, ly = proto.pins[0].lx, proto.pins[0].ly
        down = _power_points_down(proto)
        # the angle that points the body along d
        if down:
            ang = {(0, 1): 0, (1, 0): 90, (0, -1): 180, (-1, 0): 270}[d]
        else:
            ang = {(0, -1): 0, (-1, 0): 90, (0, 1): 180, (1, 0): 270}[d]
        ox, oy = sr.to_page(lx, ly, (0.0, 0.0, float(ang)), None)
        sym_at = (round(at[0] - ox, 4), round(at[1] - oy, 4), float(ang))
        # the text sits past the end of the body
        reach = 5.08
        tx, ty = at[0] + d[0] * reach, at[1] + d[1] * reach
        just = {(1, 0): "left", (-1, 0): "right"}.get(d)
        if d[1] == -1:
            ty = at[1] - 4.57
        if d[1] == 1:
            ty = at[1] + 5.08
        if d[1] == 0:
            # set off its row the way a net label's text is, not centred on
            # it: the next pin's label lifts its text toward this row, and a
            # rail name centred on its own wire was drawn 0.02 mm from it
            # (blinky's GND over SWDIO, about 30 boards alike). Lifted, the
            # two sit a cell apart like any two labels.
            ty = round(at[1] - LABEL_LIFT, 4)
        self.power_pins.add(cell(at))
        ext = 3.81
        x0, x1 = sorted((at[0], at[0] + d[0] * ext))
        y0, y1 = sorted((at[1], at[1] + d[1] * ext))
        box = (x0 - 1.27 * abs(d[1]), y0 - 1.27 * abs(d[0]),
               x1 + 1.27 * abs(d[1]), y1 + 1.27 * abs(d[0]))
        self.block_box(box, "power")
        self.power_boxes.append(box)
        # a rail's name is one cell high too, set 2.54 or 5.08 off the pin:
        # its edges sit a hair past half-cell lines, and a box as drawn took
        # the row next to it as well. A label drawn there, 0.6 mm clear,
        # counted as lying on it and ran its stub far out (electrometer's
        # AIN3_F under -2V5A by U203). Inset like a port's name.
        self.block_text(proto.value, (tx, ty), just, fixed=False,
                        pad=row_pad(proto.value) if d[1] else 0.0)
        # its text is settled, and the symbol written, once everything is drawn
        self.clones.append({"proto": proto, "ref": ref, "at": sym_at, "text": (tx, ty, just),
                            "n": self.power_i, "pin": at, "d": d})

    def drop(self, net: Net, at, d: tuple[int, int]) -> None:
        """End this wire on the net's own symbol or name. The first end on a
        net carries every name it has, so none is lost and all stay one net."""
        extra = []
        self.nodes[cell(at)] = net.id
        if not net.anchored:
            net.anchored = True
            power_vals = {s.value for s in net.power}
            extra = [("label", n, "") for n in net.locals if n not in power_vals]
            extra += [("global_label", n, sh) for n, sh in net.globals]
            extra += [("hierarchical_label", n, sh) for n, sh in net.hiers]
            if net.power:
                # a label sharing the symbol's run carries the local names
                pass
        # further names sit along a run out to the end, so nothing branches off
        # sideways into a neighbouring pin's stub
        p = at
        last = None if net.power else (extra[-1] if extra else None)
        for kind, name, shape in (extra if net.power else extra[:-1]):
            nxt = (round(p[0] + d[0] * STUB * 2, 4), round(p[1] + d[1] * STUB * 2, 4))
            self.wire(net, p, nxt)
            self.nodes[cell(p)] = net.id
            self.label(kind, name, p, (0, -1) if d[0] else (1, 0), shape)
            p = nxt
        if net.power:
            self.power_clone(net.power[0], p, d)
            return
        if last is None:
            if net.locals:
                self.label("label", net.locals[0], p, d)
            elif net.hiers:
                self.label("hierarchical_label", net.hiers[0][0], p, d, net.hiers[0][1])
            elif net.globals:
                self.label("global_label", net.globals[0][0], p, d, net.globals[0][1])
            else:
                raise LayoutError(f"net {net.id} needs a name to end on and has none")
            return
        self.nodes[cell(p)] = net.id
        self.label(last[0], last[1], p, d, last[2])


def text_box(s: str, at, justify: str | None, vertical=False) -> tuple:
    """(x0, y0, x1, y1) of a line of text at this anchor."""
    w, h = ink_w(s), TEXT_H
    x, y = at
    p = INK_PEN / 2         # justified text starts its ink half a pen before the anchor
    if vertical:
        if justify == "left":     # runs upward
            return (x - h / 2, y - w + p, x + h / 2, y + p)
        if justify == "right":
            return (x - h / 2, y - p, x + h / 2, y + w - p)
        return (x - h / 2, y - w / 2, x + h / 2, y + w / 2)
    if justify == "left":
        return (x - p, y - h / 2, x + w - p, y + h / 2)
    if justify == "right":
        return (x - w + p, y - h / 2, x + p, y + h / 2)
    return (x - w / 2, y - h / 2, x + w / 2, y + h / 2)


CELL_EDGE = 0.05         # inset off a box whose edge sits on a half-cell line


def row_pad(s: str) -> float:
    """Pad for a name centred on a row, so it takes that row only when its
    ink stays inside it. Measured off a drawn sheet, a name without an
    underscore inks 1.42 mm high and one with it 1.54 mm, 0.13 mm past each
    half-cell line: two such names a row apart overlap by 0.27 mm (fmcw's
    LVL_OE_N port moved in between RADAR_MOSI and RADAR_RST_N), so those
    keep the rows either side."""
    return 0.0 if "_" in s else -CELL_EDGE
# how far past its tip a name's text is set. Measured off drawn sheets a port's
# ink starts 1.48 mm out, past its arrow. Taken as 2.54, the row a port's first
# letters sit in looked empty, and LED_STATUS ran under HALL_C's H (bldc-drive
# mcu). A global name's text starts nearer still, but its outline runs on past
# the last letter, so that one keeps the longer reach
PORT_TEXT = {"label": 0.0, "hierarchical_label": 1.56, "global_label": 2.54}
UNDER_ROW = 0.25         # how far an underline's ink hangs below a line of text
LABEL_LIFT = sr.LABEL_LIFT


def label_text_box(s: str, at, justify: str, vertical: bool) -> tuple:
    """Where a net label's text is drawn. KiCad sets it on the wire, not
    across it: above a level wire, left of an upright one, its centre about
    1.1 mm off. A box centred on the wire put the text 1.1 mm lower than it
    is, so a part's value set just above the label looked clear and landed
    on its letters."""
    x, y = at
    if vertical:
        return text_box(s, (x - LABEL_LIFT, y), justify, True)
    return text_box(s, (x, y - LABEL_LIFT), justify)


PIN_NUM_LIFT = 1.16     # a pin's number sits this far off its line, centre to line


def pin_number_boxes(s: Sym) -> list[tuple]:
    """Where KiCad prints each pin's number: halfway along the pin, over a
    level pin or left of an upright one (under or right when the names sit
    outside). Measured off a drawn switch, the "1" runs 0.44 to 1.87 mm over
    its line. The layout didn't know the number was there, so a switch's
    reference set just above its top pins was printed across their numbers."""
    if s.is_power or not s.numbers_shown or passive_like(s):
        return []
    out = []
    side = -1 if not s.names_outside else 1
    for p in s.pins:
        if p.hidden or p.length <= 0:
            continue
        tx, ty = s.pin_page(p)
        dx, dy = s.pin_out(p)
        mx, my = tx - dx * p.length / 2, ty - dy * p.length / 2
        if dy == 0:
            out.append(text_box(p.num, (mx, my + side * PIN_NUM_LIFT), None))
        else:
            out.append(text_box(p.num, (mx + side * PIN_NUM_LIFT, my), None, True))
    return out


def _power_points_down(proto: Sym) -> bool:
    """Whether this power symbol's body hangs below its pin at angle 0."""
    if proto.geo and proto.pins:
        p = proto.pins[0]
        boxes = [g.bounds for g in proto.geo["graphics"]]
        if boxes:
            cy = (min(b[1] for b in boxes) + max(b[3] for b in boxes)) / 2
            return cy < p.ly   # library y is up
    return "GND" in proto.lib_id.upper()


def _clone_text(proto: Sym, ref: str, at, text_at, just, stem: str, n: int) -> str:
    t = proto.text
    t = re.sub(r'\(reference "[^"]*"\)', f'(reference {q(ref)})', t)
    head_end = t.find('(property')
    head = re.sub(r'\(at \S+ \S+(?: \S+)?\)', f'(at {fmt(at[0])} {fmt(at[1])} {fmt(at[2])})',
                  t[:head_end], count=1)
    t = head + t[head_end:]
    t = _rewrite_property(t, "Reference", ref, at[:2], None, True, at[2])
    t = _rewrite_property(t, "Value", proto.value, text_at, just, False, at[2])
    # every uuid in the clone is its own, and stable from run to run
    i = 0

    def fresh(_m):
        nonlocal i
        i += 1
        return f'(uuid "{_uuid(stem, ref, i)}")'
    return re.sub(r'\(uuid "[^"]*"\)', fresh, t)


def _rewrite_property(t: str, field: str, value, at, just, hide: bool,
                      sym_angle: float = 0.0) -> str:
    """Replace one property form of a symbol's text."""
    m = re.search(r'\(property "' + re.escape(field) + r'"', t)
    if m is None:
        return t
    for _h, a, b in forms(t, m.start()):
        repl = _property_form(field, value, at, just, hide, sym_angle)
        return t[:a] + repl + t[b:]
    return t


def _property_form(field, value, at, just, hide, sym_angle: float = 0.0) -> str:
    """KiCad turns a field with its symbol, and its justification with it, so
    a field on a turned symbol takes 90 degrees to read level, and every field
    is written centred on the box the plan wants: then the turn can't move it.
    Centred by its drawn width, as text_box planned it: by text_w's 1.1 mm a
    letter pcb-0005-a's "10k B3950 +-1% NTC 0603", 2.3 mm wider drawn than
    guessed, started 1.2 mm left of its spot, on RT401's body."""
    x, y = at
    w = ink_w(value) - INK_PEN    # text_box's anchor is half a pen inside the ink
    if just == "left":
        x += w / 2
    elif just == "right":
        x -= w / 2
    ang = 90 if sym_angle % 180 else 0
    h = " (hide yes)" if hide else ""
    return (f'(property {q(field)} {q(value)} (at {fmt(x)} {fmt(y)} {ang}) '
            f'(effects (font (size 1.27 1.27)){h}))')


# ------------------------------------------------------------------- placement

def passive_like(s: Sym) -> bool:
    """Two pins, opposite each other: can be turned and laid in a line."""
    pins = s.visible_pins()
    if len(pins) != 2 or s.mirror:
        return False
    a, b = s.pin_out(pins[0]), s.pin_out(pins[1])
    return a == (-b[0], -b[1])


_Q_ROLE = {"G": "ctl", "B": "ctl", "S": "src", "E": "src", "D": "drn", "C": "drn"}
_P_TYPE = re.compile(r"PMOS|PNP|P-CH|PCH|P-MOSFET|P-FET|PFET|_P\b|Q_P", re.I)
# P parts whose name says nothing of it: pcb-0020-a's AO3401A was judged as an
# N part, so its battery switch passed upside down and was flagged once upright
_P_PART = re.compile(
    r"(?<![A-Z0-9])(?:AO34(?:01|07|15)|AO44(?:07|85)|SI23(?:01|05|23)|BSS84|DMP\d{3,}|IRLML(?:6302|640[12])"
    r"|BCP5[123]|BC(?:80[78]|85[678])|(?:MMBT|PZT|2N)(?:3906|2907|4403)|S?S8550)", re.I)


def q_pins(s: Sym) -> dict | None:
    """A transistor's pins by role (ctl, src, drn), or None: a Q part with one
    gate or base and a source/emitter and drain/collector. A dual part (two
    gates in one symbol) and a box symbol (an 8-pin power FET, drain and
    source on its sides) have no single up, so they are None too."""
    if s.is_power or not s.ref.upper().startswith("Q"):
        return None
    roles: dict = {}
    for p in s.visible_pins():
        r = _Q_ROLE.get(p.name.strip().upper())
        if r:
            roles.setdefault(r, []).append(p)
    if len(roles.get("ctl", [])) != 1 or not roles.get("src") or not roles.get("drn"):
        return None
    src, drn = (_mean([(p.lx, p.ly) for p in roles[r]]) for r in ("src", "drn"))
    if abs(drn[0] - src[0]) >= abs(drn[1] - src[1]):
        return None
    return roles


def _mean(pts):
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def q_upright(s: Sym, at=None, mirror="keep") -> bool | None:
    """True if the transistor is drawn the way current flows down the page: an
    N part's drain or collector above its source or emitter, a P part's source
    or emitter above its drain or collector. None if it isn't one q_pins judges."""
    roles = q_pins(s)
    if roles is None:
        return None
    src, drn = (_mean([s.pin_page(p, at, mirror) for p in roles[r]]) for r in ("src", "drn"))
    return src[1] < drn[1] if q_polarity(s) == "P" else drn[1] < src[1]


def q_against(s: Sym) -> bool:
    """True if the transistor is drawn against the current. One lying in a
    line, a supply's reverse-polarity switch, has no up: pcb-0008-b's AO4407A,
    three source pins and four drain pins, was flagged for half a pin's pitch."""
    if q_upright(s, s.at) is not False:
        return False
    roles = q_pins(s)
    src, drn = (_mean([s.pin_page(p, s.at) for p in roles[r]]) for r in ("src", "drn"))
    return abs(drn[1] - src[1]) >= abs(drn[0] - src[0])


def _upright(s: Sym) -> tuple[float, str | None]:
    """The angle and mirror to draw a transistor at: as it was if it was upright,
    else the nearest turn or flip that is, its gate or base to the left if it can."""
    ang0 = s.at[2]
    if q_upright(s, (0.0, 0.0, ang0)) is not False:
        return ang0, s.mirror
    ctl = q_pins(s)["ctl"][0]
    best = None
    for mir in (s.mirror, None, "x", "y"):
        for ang in (ang0, 0.0, 90.0, 180.0, 270.0):
            at = (0.0, 0.0, ang)
            if not q_upright(s, at, mir):
                continue
            saved, s.mirror = s.mirror, mir
            left = s.pin_out(ctl, at) == (-1, 0)
            s.mirror = saved
            score = (not left, mir != s.mirror, ang != ang0)
            if best is None or score < best[0]:
                best = (score, ang, mir)
    return (best[1], best[2]) if best else (ang0, s.mirror)


def _ref_num(ref: str) -> int:
    m = re.search(r"(\d+)", ref)
    return int(m.group(1)) if m else 0


def _turn(s: Sym, pin: Pin, want: tuple[int, int], at_xy) -> tuple:
    """The rotation of a two-pin part that points `pin` along `want`,
    with that pin at at_xy. Returns the new (x, y, angle)."""
    for ang in (0.0, 90.0, 180.0, 270.0):
        if s.pin_out(pin, (0.0, 0.0, ang)) == want:
            ox, oy = sr.to_page(pin.lx, pin.ly, (0.0, 0.0, ang), s.mirror)
            return (round(at_xy[0] - ox, 4), round(at_xy[1] - oy, 4), ang)
    raise LayoutError(f"{s.ref}: no rotation points pin {pin.num} along {want}")


def _span(s: Sym) -> float:
    a, b = s.visible_pins()
    return round(abs(a.lx - b.lx) + abs(a.ly - b.ly), 4)


class Block:
    """A part and what hangs off it, drawn around (0, 0), moved in one piece."""

    def __init__(self, title: str):
        self.title = title
        self.parts: list[tuple[Sym, tuple]] = []  # local placements
        self.ops: list = []                       # deferred drawing, local coords
        self.box = [0.0, 0.0, 0.0, 0.0]
        self.keys: list = []                      # (signal) nets touched
        self.syms: list[Sym] = []

    def grow(self, box):
        self.box = [min(self.box[0], box[0]), min(self.box[1], box[1]),
                    max(self.box[2], box[2]), max(self.box[3], box[3])]

    def place(self, s: Sym, at: tuple) -> None:
        s.new_at = at
        self.parts.append((s, at))
        self.syms.append(s)
        b = s.body_box(at)
        self.grow(b)
        pad = 1.27
        self.grow((b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad))
        vertical = s_vertical(s, at)
        if passive_like(s):
            if vertical:
                w = max(text_w(s.ref), text_w(s.value)) + 2.54
                self.grow((b[0], b[1], b[2] + w, b[3]))
            else:
                self.grow((b[0], b[1] - 3.81, b[2], b[3] + 3.81))
        else:
            w = text_w(s.value) + 2.54
            self.grow((b[0], b[1] - 5.08, max(b[2], b[0] + w), b[3] + 5.08))


def s_vertical(s: Sym, at) -> bool:
    pins = s.visible_pins()
    return bool(pins) and s.pin_out(pins[0], at)[0] == 0


def _other(sheet: Sheet, s: Sym, pin: Pin):
    pins = s.visible_pins()
    o = pins[1] if pins[0] is pin else pins[0]
    return o, sheet.pin_net.get((s.key(), o.num))


def _passives_on(net: Net, used: set) -> list[tuple[Sym, Pin]]:
    out = [(s, p) for s, p in net.pins
           if s.key() not in used and passive_like(s)]
    out.sort(key=lambda sp: _ref_key(sp[0].ref))
    return out


def _ref_key(ref: str):
    m = re.match(r"([A-Za-z#]*)(\d*)", ref)
    return (m.group(1), int(m.group(2) or 0), ref)


class Strip:
    """One line of parts leaving a pin (or a block's label)."""

    def __init__(self):
        self.items: list = []   # ("series"|"up"|"down", sym, inner pin, next net)
        self.up = 3.81
        self.down = 3.81
        self.cut = None         # the many-way net the strip stops at, named past its end


def _fan_out(sheet: Sheet, net: Net) -> int:
    """How many different ways a net's parts lead: each two-pin part to the
    net (or rail) at its other end, each bigger part to itself."""
    ways = set()
    for s, p in net.pins:
        if passive_like(s):
            _, other = _other(sheet, s, p)
            ways.add("rail" if other is None or other.rail else other.id)
        else:
            ways.add(("part", s.key()))
    return len(ways)


def _build_strips(sheet: Sheet, net: Net, used: set) -> list[Strip]:
    """Everything reachable from a signal net through two-pin parts."""
    strip = Strip()
    extra: list[Strip] = []
    cur = net
    seen = {net.id}
    while cur is not None:
        nxt, onward = None, False
        for s, p in _passives_on(cur, used):
            o, other = _other(sheet, s, p)
            if other is None or other.rail:
                used.add(s.key())
                # a shunt to a supply goes up, to ground goes down
                up = other is not None and not other.low
                strip.items.append(("up" if up else "down", s, p, other))
                if up:
                    strip.up = max(strip.up, _span(s) + 10.16)
                else:
                    strip.down = max(strip.down, _span(s) + 8.89)
        for s, p in _passives_on(cur, used):
            o, other = _other(sheet, s, p)
            used.add(s.key())
            if other is not None and other.id not in seen and not onward:
                onward = True
                seen.add(other.id)
                strip.items.append(("series", s, p, other))
                # a net whose parts lead many ways is a supply in all but name:
                # the strip stops at it and it is labelled there (pd-trigger's
                # VIND once pulled its whole fan into Q1's block). A bank of
                # parts in parallel leads only two ways and is still followed.
                # (the line still ends here when it stops: the next part on
                # this net is a branch of its own, not a link past the stop)
                nxt = other if _fan_out(sheet, other) < STRIP_FAN else None
                if nxt is None:
                    strip.cut = other
            else:
                # a second branch off this net gets its own line below
                b = Strip()
                b.items.append(("series", s, p, other))
                if other is not None and other.id not in seen:
                    seen.add(other.id)
                    if _fan_out(sheet, other) < STRIP_FAN:
                        extra.extend(_build_strips(sheet, other, used))
                extra.append(b)
        cur = nxt
    return [strip] + extra


def _lay_strip(block: Block, strip: Strip, x0: float, y: float, side: int,
               sheet: Sheet) -> float:
    """Lay a strip outward from x0 along row y. Returns the far x."""
    x = x0
    for kind, s, p, other in strip.items:
        if kind == "series":
            sp = _span(s)
            # the text sits centred over the part: it may be wider than the part
            pad = snap(max(0.0, (max(text_w(s.ref), text_w(s.value)) - sp) / 2 + 1.27), 2.54)
            x = round(x + side * pad, 4)
            at = _turn(s, p, (-side, 0), (x, y))
            block.place(s, at)
            x = round(x + side * sp, 4)
            block.grow((min(x0, x), y - 3.81, max(x0, x), y + 3.81))
            end = x
            x = round(x + side * (PART_GAP + pad), 4)
        else:
            want = (0, 1) if kind == "up" else (0, -1)  # the signal pin's way out
            at = _turn(s, p, want, (x, y))
            block.place(s, at)
            o = next(q2 for q2 in s.visible_pins() if q2 is not p)
            if other is not None:
                block.ops.append(("drop", other, _local_pin(s, o, at),
                                  (0, -1) if kind == "up" else (0, 1)))
                reach = -13.97 if kind == "up" else 13.97
                ep = _local_pin(s, o, at)
                block.grow((ep[0] - 2.54, min(ep[1], ep[1] + reach), ep[0] + 2.54,
                            max(ep[1], ep[1] + reach)))
            x = round(x + side * _shunt_pitch(s), 4)
    if strip.cut is not None and strip.items and strip.items[-1][0] == "series":
        # the net the strip stops at is named past its last part: keep that
        # room in the block, or the next block packs against the pin
        # (pcb-0005-a's HYS_LED name once ran into R409's line)
        far = round(end + side * (len(strip.cut.name()) * TEXT_W + 2 * STUB), 4)
        block.grow((min(end, far), y - 3.81, max(end, far), y + 3.81))
        x = far if side * (far - x) > 0 else x
    return x


def _shunt_pitch(s: Sym) -> float:
    """From a hanging part to the next one, with this one's text between, by
    the text's drawn width: by text_w's guess pcb-0007-a's R201, its value
    "100R 2010 1% 750mW" 22.2 mm drawn against 20.1 guessed, hung 25.4 mm
    from R202 and its value ran 0.6 mm onto R202's body."""
    return max(snap_up(max(ink_w(s.ref), ink_w(s.value)) + SHUNT_TEXT), 7.62)


def _local_pin(s: Sym, pin: Pin, at) -> tuple:
    x, y = sr.to_page(pin.lx, pin.ly, at, s.mirror)
    return (round(x, 4), round(y, 4))


def _bank_owner(sheet: Sheet, cap: Sym, rail: Net, owners: dict) -> Sym | None:
    """The part this cap decouples: the closest ref on the same rail."""
    best = None
    for s, p in rail.pins:
        if s.key() in owners and p.type in ("power_in", "power_out", "passive"):
            score = (p.type == "passive", abs(_ref_num(s.ref) - _ref_num(cap.ref)),
                     _ref_key(s.ref))
            if best is None or score < best[0]:
                best = (score, s)
    return best[1] if best else None


def _lay_bank(block: Block, caps: list[tuple[Sym, Pin, Pin]], rail: Net, gnd: Net,
              x0: float, y_top: float) -> float:
    """Decoupling caps in a row: rail wire along the top, ground along the bottom."""
    x = x0 + 5.08
    xs = []
    y_bot = y_top
    for s, top, bot in caps:
        at = _turn(s, top, (0, -1), (x, y_top))
        block.place(s, at)
        y_bot = max(y_bot, _local_pin(s, bot, at)[1])
        xs.append((x, s, bot, at))
        x = round(x + _shunt_pitch(s), 4)
    last = xs[-1][0]
    block.ops.append(("wire", rail, (x0, y_top), (last, y_top)))
    block.ops.append(("drop", rail, (x0, y_top), (0, -1)))
    for bx, s, bot, at in xs:
        p = _local_pin(s, bot, at)
        if p[1] != y_bot:
            block.ops.append(("wire", gnd, p, (bx, y_bot)))
    block.ops.append(("wire", gnd, (x0, y_bot), (last, y_bot)))
    block.ops.append(("drop", gnd, (x0, y_bot), (0, 1)))
    # the last cap's text runs out to its right, past the rail's end
    room = max(BANK_GAP, _shunt_pitch(xs[-1][1]))
    block.grow((x0 - text_w(rail.name()) / 2 - 1.27, y_top - 7.62, last + room, y_bot + 7.62))
    return last + room


def _feedback(sheet: Sheet, part: Sym) -> set:
    """The two-pin parts wired from this part's output back to one of its
    inputs (an op-amp's feedback), as keys. A bootstrap cap or a sense
    resistor across two pins that aren't an output and an input is not."""
    outs, ins = set(), set()
    for p in part.visible_pins():
        n = sheet.pin_net.get((part.key(), p.num))
        if n is None or n.rail:
            continue
        # by type, or by name where the library draws them all passive
        # (electrometer's ADA4530: OUT and -IN)
        name = p.name.replace("\u2013", "-").replace("~", "").upper()
        if p.type in ("output", "tri_state") or re.fullmatch(r"V?OUT[A-D]?", name):
            outs.add(n.id)
        elif p.type == "input" or re.fullmatch(r"-IN[A-D]?|IN[A-D]?-|INN[A-D]?", name):
            ins.add(n.id)
    found = set()
    if not outs or not ins:
        return found
    for s in sheet.syms:
        if s.is_power or not passive_like(s) or s is part:
            continue
        ends = [sheet.pin_net.get((s.key(), p.num)) for p in s.visible_pins()]
        if len(ends) != 2 or any(n is None for n in ends):
            continue
        a, b = ends[0].id, ends[1].id
        if (a in outs and b in ins) or (b in outs and a in ins):
            found.add(s.key())
    return found


def _side_turn(sheet: Sheet, part: Sym) -> float:
    """The angle to draw a transistor q_pins can't stand upright (a dual
    part) at: as it is, unless more of its signal pins face up and down than
    sideways, then a quarter turn. Other parts stay as they are: a zener
    drawn on its side once took a supply's whole fan of parts off it. Strips leave only from a part's sides, so a dual
    transistor drawn with every pin on its top and bottom (pd-trigger's Q1)
    got none: each of its partners was drawn alone and every tie between
    them was a pair of labels."""
    ang0 = part.at[2]
    if not part.ref.upper().startswith("Q"):
        return ang0

    def sideways(ang):
        n = 0
        for p in part.visible_pins():
            net = sheet.pin_net.get((part.key(), p.num))
            if net is not None and not net.rail and part.pin_out(p, (0.0, 0.0, ang))[0]:
                n += 1
        return n

    turned = (ang0 + 90.0) % 360.0
    return turned if sideways(turned) > 2 * sideways(ang0) else ang0


def _layout_part(sheet: Sheet, part: Sym, used: set, banks: dict) -> Block:
    """A multi-pin part with its strips and banks."""
    block = Block(part.ref)
    ang, part.mirror = _upright(part) if q_pins(part) else (_side_turn(sheet, part),
                                                            part.mirror)
    at = (0.0, 0.0, ang)
    block.place(part, at)
    box0 = part.body_box(at)

    sides: dict = {"L": [], "R": [], "T": [], "B": []}
    for p in part.visible_pins():
        d = part.pin_out(p, at)
        sides.setdefault(_SIDES.get(d, "R"), []).append(p)

    nc = {(s.key(), p.num) for s, p in sheet.nc_pins}
    # the strips, in pin order, so their wires needn't cross
    for side_name, sgn in (("L", -1), ("R", 1)):
        pins = sorted(sides[side_name], key=lambda p: part.pin_page(p, at)[1])
        rows = []
        for p in pins:
            if (part.key(), p.num) in nc:
                continue
            net = sheet.pin_net.get((part.key(), p.num))
            if net is None or net.rail:
                continue
            strips = _build_strips(sheet, net, used)
            if any(s.items for s in strips):
                rows.append((p, net, [s for s in strips if s.items]))
        if not rows:
            continue
        # keep the strips clear of the names on the pins
        names = [len(sheet.pin_net[(part.key(), p.num)].name()) for p in pins
                 if (part.key(), p.num) in sheet.pin_net]
        label_room = (max(names) if names else 0) * TEXT_W + 2 * STUB
        edge = box0[0] if sgn < 0 else box0[2]
        x0 = snap(edge + sgn * (label_room + 5.08 + 1.27 * 2 * len(rows)), 2.54)
        lines = [(p, s) for p, _n, ss in rows for s in ss]
        kind = _stair_kind(rows)
        if kind:
            # one pull-up (or pull-down) per pin: each on its own pin's row,
            # stepped out from the part, the one nearest its rail closest in,
            # so no row runs under another's part. Stacked as rows of their
            # own, pd-trigger's three DIP-switch pull-ups stood 80 mm tall
            # beside a 10 mm switch, each joined to its pin by a long jog
            x = x0
            centred = {p.num for p, n, _ss in rows if n.globals or n.hiers}
            for p, s in (lines if kind == "up" else lines[::-1]):
                # on the pin's own row, not snapped: a switch's pins sit
                # off the grid's half and a snapped row is a jog per pin
                row = round(part.pin_page(p, at)[1], 4)
                # the shunt's pin tip a cell off the row, so its wire turns
                # onto the row at the tip's way out: a body's box takes the
                # cells either side of its tip, and a tip on the row was left
                # by a cell down and a 1.27 mm jog, which then crowded the
                # next pin's row (fmcw-radar io's I2C_SCL went to a label)
                lift = -G if kind == "up" else G
                # and its stub keeps one cell, the turn: the usual three ran
                # down across the next pin's row (`_reserve_pins`)
                _k, shunt, sp, _o = s.items[0]
                shunt.turn_pin = sp.num
                if p.num in centred:
                    # but a port or global name is drawn across its wire's
                    # end: off the pin, the row ran on through it (core mcu's
                    # AMP_B_RST, struck through). It goes off the pull-up's
                    # tip instead, and stepped back onto the tip's row the
                    # run crowded the next pin's wire (`_name_tree`)
                    shunt.turn_pin = None
                    part.stair_rows = getattr(part, "stair_rows", set()) | {p.num}
                far = _lay_strip(block, s, x, round(row + lift, 4), sgn, sheet)
                block.grow((min(x, far), row - s.up, max(x, far), row + s.down))
                x = far
            continue
        total = sum(s.up + s.down + ROW_GAP for _p, s in lines)
        first_pin_y = part.pin_page(lines[0][0], at)[1]
        last_pin_y = part.pin_page(lines[-1][0], at)[1]
        y = (first_pin_y + last_pin_y) / 2 - total / 2
        for p, s in lines:
            row = snap(max(y + s.up, -1e9), 2.54)
            far = _lay_strip(block, s, x0, row, sgn, sheet)
            block.grow((min(x0, far), row - s.up, max(x0, far), row + s.down))
            y = row + s.down + ROW_GAP

    # banks over the part
    own = banks.get(part.key(), [])
    if own:
        by_rail: dict = defaultdict(list)
        for s, top, bot, rail, gnd in own:
            by_rail[rail.id, gnd.id].append((s, top, bot, rail, gnd))
        bank_h = 0.0
        for items in by_rail.values():
            bank_h = max(bank_h, max(_span(s) for s, *_ in items))
        ytop = snap(block.box[1] - bank_h - 12.7, 2.54)
        x = snap(block.box[0], 2.54)
        wrap = max(block.box[2] - block.box[0], 120.0) + x
        for rid in sorted(by_rail, key=lambda r: min(_ref_key(i[0].ref) for i in by_rail[r])):
            items = by_rail[rid]
            items.sort(key=lambda i: _ref_key(i[0].ref))
            rail, gnd = items[0][3], items[0][4]
            # wrap when this bank would end past the edge, not only once a row
            # already has: electrometer U203's two six-cap banks ran 30 mm past
            # it, the sheet came out 10 mm too wide for A3 and went on an A2
            w = 5.08 + sum(_shunt_pitch(i[0]) for i in items) + BANK_GAP
            if x > snap(block.box[0], 2.54) and x + w > wrap:
                x = snap(block.box[0], 2.54)
                ytop = snap(ytop - bank_h - 22.86, 2.54)
            x = snap(_lay_bank(block, [(s, t, b) for s, t, b, *_ in items], rail, gnd,
                               x, ytop), 2.54)
    return block


def _stair_kind(rows: list) -> str | None:
    """"up" or "down" when every pin on a side has one strip of one shunt,
    all to a supply or all to ground, and there are at least two: the side
    is a column of pull-ups (or pull-downs) to step out, not to stack."""
    kinds = set()
    for _p, _n, ss in rows:
        if len(ss) != 1 or len(ss[0].items) != 1 or ss[0].cut is not None:
            return None
        kinds.add(ss[0].items[0][0])
    if len(rows) < 2 or len(kinds) != 1 or kinds == {"series"}:
        return None
    return kinds.pop()


def _layout_links(sheet: Sheet, used: set) -> Block | None:
    """Parts between two rails (ferrites, sense resistors) in a row of their own."""
    block = Block("links")
    x, y = 0.0, 0.0
    any_ = False
    for s in sorted((s for s in sheet.syms if passive_like(s) and not s.is_power
                     and s.key() not in used), key=lambda s: _ref_key(s.ref)):
        a, b = s.visible_pins()
        na, nb = sheet.pin_net.get((s.key(), a.num)), sheet.pin_net.get((s.key(), b.num))
        if not (na and nb and na.rail and nb.rail) or na.ground or nb.ground:
            continue
        used.add(s.key())
        any_ = True
        at = _turn(s, a, (-1, 0), (x + 7.62, y))
        block.place(s, at)
        pa, pb = _local_pin(s, a, at), _local_pin(s, b, at)
        block.ops.append(("wire", na, (x, y), pa))
        block.ops.append(("drop", na, (x, y), (0, -1)))
        block.ops.append(("wire", nb, pb, (pb[0] + 5.08, y)))
        block.ops.append(("drop", nb, (pb[0] + 5.08, y), (0, -1)))
        block.grow((x - 5.08, y - 12.7, pb[0] + 15.24, y + 5.08))
        x = snap(pb[0] + 22.86, 2.54)
    return block if any_ else None


def _layout_leftovers(sheet: Sheet, used: set, banks_left: list) -> list[Block]:
    """Rail caps nobody owns, chains that reach no part, one-pin parts."""
    out = []
    if banks_left:
        block = Block("rails")
        by_rail: dict = defaultdict(list)
        for it in banks_left:
            by_rail[it[3].id, it[4].id].append(it)
        x = 0.0
        for rid in sorted(by_rail):
            items = sorted(by_rail[rid], key=lambda i: _ref_key(i[0].ref))
            x = snap(_lay_bank(block, [(s, t, b) for s, t, b, *_ in items],
                               items[0][3], items[0][4], x, 0.0), 2.54)
        out.append(block)
    chains = Block("chains")
    y = 0.0
    n = 0
    for s in sorted((s for s in sheet.syms if passive_like(s) and not s.is_power
                     and s.key() not in used), key=lambda s: _ref_key(s.ref)):
        if s.key() in used:
            continue
        a, b = s.visible_pins()
        net = sheet.pin_net.get((s.key(), a.num)) or sheet.pin_net.get((s.key(), b.num))
        if net is None:
            continue
        if net.rail:
            other = sheet.pin_net.get((s.key(), b.num))
            if other is not None and not other.rail:
                net = other
        strips = _build_strips(sheet, net, used)
        for st in strips:
            if not st.items:
                continue
            row = snap(y + st.up, 2.54)
            far = _lay_strip(chains, st, 15.24, row, 1, sheet)
            chains.grow((0.0, row - st.up, far, row + st.down))
            y = row + st.down + ROW_GAP
            n += 1
    if n:
        out.append(chains)
    return out


def _layout_singles(sheet: Sheet, used: set) -> Block | None:
    """Test points, mounting holes, fiducials."""
    block = Block("misc")
    x = 0.0
    any_ = False
    for s in sorted((s for s in sheet.syms if not s.is_power and len(s.visible_pins()) <= 1
                     and s.key() not in used), key=lambda s: _ref_key(s.ref)):
        used.add(s.key())
        any_ = True
        at = (x, 0.0, 0.0)
        s0 = s.body_box((0.0, 0.0, 0.0))
        block.place(s, at)
        x = snap(x + (s0[2] - s0[0]) + max(text_w(s.ref), text_w(s.value)) + 7.62, 2.54)
    return block if any_ else None


# ------------------------------------------------------------------ pairs

_PAIR_ROLE = {"G": "ctl", "B": "ctl", "S": "src", "E": "src", "D": "drn", "C": "drn",
            "GATE": "ctl", "BASE": "ctl", "SOURCE": "src", "EMITTER": "src", "DRAIN": "drn", "COLLECTOR": "drn"}


def q_polarity(s: Sym) -> str:
    """P by a word in its library name or value, or by a part number known to be one."""
    t = s.lib_id + " " + s.value
    return "P" if _P_TYPE.search(t) or _P_PART.search(t) else "N"


def q_roles(sheet: Sheet, s: Sym, where: str = "") -> dict:
    """A transistor's control and source nets: role -> (key, a supply). A net
    with a global, hierarchical or power name is keyed by that name, so the
    same net matches across sheets; any other net by (where, its id)."""
    roles: dict = {}
    for p in s.visible_pins():
        r = _PAIR_ROLE.get(p.name.strip().upper())
        net = sheet.pin_net.get((s.key(), p.num))
        if r is None or net is None or r in roles:
            continue
        named = [g[0] for g in net.globals] + [h[0] for h in net.hiers] + [x.value for x in net.power]
        roles[r] = (named[0] if named else (where, net.id), _supply(net))
    return roles


def _supply(net: Net) -> bool:
    """Ground or a net with a supply's name. Not the layout's wider `rail`
    flag, which also takes a net several power pins share and so marks the
    common source of a back-to-back load switch; nor a power symbol alone,
    since a redraw draws such a net with power symbols of its own name."""
    return bool(net.ground or any(_RAIL.search(x) for x in net.names()))


def is_pair(a: tuple, b: tuple) -> bool:
    """Two (polarity, roles): same polarity, one shared control net and one
    shared source net, neither a supply nor ground. A shared gate alone (a
    mirror off a rail) is not a pair, nor is a differential pair (shared
    tail, separate gates): those are a later rung."""
    (pa, ra), (pb, rb) = a, b
    return (pa == pb and "ctl" in ra and "src" in ra and ra["ctl"] == rb.get("ctl")
            and ra["src"] == rb.get("src") and not ra["ctl"][1] and not ra["src"][1])


def _pair_groups(sheet: Sheet, parts: list[Sym]) -> list[list[Sym]]:
    """Paired transistors on this sheet, joined into groups (a pair of pairs
    is one group of three or four), in ref order."""
    qs = [(s, (q_polarity(s), q_roles(sheet, s))) for s in parts if s.ref.startswith("Q")]
    up = {s.key(): s.key() for s, _ in qs}

    def find(k):
        while up[k] != k:
            k = up[k]
        return k
    for i, (a, ka) in enumerate(qs):
        for b, kb in qs[i + 1:]:
            if is_pair(ka, kb):
                up[find(b.key())] = find(a.key())
    groups: dict = defaultdict(list)
    for s, _ in qs:
        groups[find(s.key())].append(s)
    return [sorted(g, key=lambda s: _ref_key(s.ref)) for g in groups.values() if len(g) > 1]


def _stage_pairs(sheet: Sheet, parts: list[Sym]) -> list[tuple[Sym, Sym, float]]:
    """The two units of a dual transistor where one drives the other: the first
    one's collector or drain reaches the second one's base or gate, straight or
    through one two-pin part. (driver, driven, how far the driven one is raised
    so its base row leaves from just above the driver's collector)."""
    by_ref: dict = defaultdict(list)
    for s in parts:
        if q_pins(s):
            by_ref[s.ref].append(s)
    out = []
    for units in by_ref.values():
        if len(units) != 2:
            continue
        for a, b in (units, units[::-1]):
            drn, ctl = q_pins(a)["drn"][0], q_pins(b)["ctl"][0]
            na = sheet.pin_net.get((a.key(), drn.num))
            nb = sheet.pin_net.get((b.key(), ctl.num))
            if na is None or nb is None or na.rail or nb.rail:
                continue
            ends = {s.key() for s, _p in na.pins if passive_like(s)}
            if na is nb or any(s.key() in ends for s, _p in nb.pins):
                out.append((a, b, snap(STUB + abs(drn.ly - ctl.ly), 1.27)))
                break
    return out


def _load_chain(sheet: Sheet, net: Net, s: Sym, p: Pin, used: set) -> list | None:
    """The two-pin parts in line from a net up to its supply (a resistor, or
    an indicator and its resistor), nearest first: [(part, near pin, net past
    it)]. None when the line forks, ends elsewhere or goes to ground."""
    out: list = []
    seen = {net.id}
    while True:
        if s.key() in used or not passive_like(s):
            return None
        _o, far = _other(sheet, s, p)
        if far is None or far.ground or far.id in seen:
            return None
        out.append((s, p, far))
        if far.rail or _fan_out(sheet, far) >= STRIP_FAN:
            return out
        on = [(q, r) for q, r in far.pins if q is not s and not q.is_power]
        if len(on) != 1:
            return None
        seen.add(far.id)
        s, p = on[0]


def _stage_loads(sheet: Sheet, a: Sym, b: Sym, used: set) -> dict | None:
    """What hangs on the collectors of a stage and the one it drives: the
    loads of each up to a supply, and the part between them, if there is one.
    None unless every two-pin part on the first collector is one of these."""
    if q_polarity(a) != "N" or q_polarity(b) != "N":
        return None
    na, nb = (sheet.pin_net[(s.key(), q_pins(s)[r][0].num)]
              for s, r in ((a, "drn"), (b, "ctl")))
    nc = sheet.pin_net.get((b.key(), q_pins(b)["drn"][0].num))
    link, first, second = None, [], []
    for s, p in _passives_on(na, used):
        if _other(sheet, s, p)[1] is nb and link is None:
            link = (s, p)
            continue
        chain = _load_chain(sheet, na, s, p, used)
        if chain is None:
            return None
        first.append(chain)
    if nc is not None and not nc.rail:
        for s, p in _passives_on(nc, used):
            chain = _load_chain(sheet, nc, s, p, used)
            if chain is None:
                return None
            second.append(chain)
    keys = [s.key() for c in first + second for s, _p, _n in c]
    if len(keys) != len(set(keys)):
        return None
    # the shortest line stands over the collector, the next ones to its right
    for loads in (first, second):
        loads.sort(key=lambda c: (len(c), _ref_key(c[0][0].ref)))
    return {"link": link, "first": first, "second": second, "keys": keys}


def _stand_loads(block: Block, q: Sym, loads: list, x: float, y: float) -> float:
    """Stand each load line on row y, the first over x, up to its supply's
    name. Returns the column after the last."""
    for chain in loads:
        at_y, pitch = y, 0.0
        for s, p, far in chain:
            at = _turn(s, p, (0, 1), (x, at_y))
            block.place(s, at)
            pitch = max(pitch, _shunt_pitch(s))
            at_y = round(at_y - _span(s) - PART_GAP, 4)
        top = round(at_y + PART_GAP, 4)
        if far.rail:
            block.ops.append(("drop", far, (x, top), (0, -1)))
        room = 13.97 if far.rail else len(far.name()) * TEXT_W + 2 * STUB
        block.grow((x - 2.54, top - room, x + pitch, y))
        x = snap_up(x + pitch)
    return x


def _join_stage(sheet: Sheet, a: Sym, b: Sym, ba: Block, bb: Block, loads: dict) -> Block:
    """A stage and the one it drives in one block, as a textbook draws them:
    each collector's loads stand over it up to their supply, and the first
    collector's row runs right, through the part between, to the second base."""
    def tip(blk, s, role):
        at = next(at for q, at in blk.parts if q is s)
        return s.pin_page(q_pins(s)[role][0], at)

    cx, cy = tip(ba, a, "drn")
    row = round(cy - STUB, 4)
    x = _stand_loads(ba, a, loads["first"], cx, row)
    if loads["link"] is not None:
        s, p = loads["link"]
        x = max(x, snap_up(cx + PART_GAP + 2.54))
        ba.place(s, _turn(s, p, (-1, 0), (x, row)))
        x = round(x + _span(s), 4)
    dx, dy = tip(bb, b, "drn")
    _stand_loads(bb, b, loads["second"], dx, round(dy - STUB, 4))
    out = Block(ba.title)
    name = sheet.pin_net[(b.key(), q_pins(b)["ctl"][0].num)].name()
    bx, by = tip(bb, b, "ctl")
    # the second base on the row, clear of the first block and its own name
    sx = snap_up(max(x + text_w(name) + 2 * STUB - bx,
                     ba.box[0] + PART_GAP - bb.box[0]))
    sy = round(row - by, 4)
    for blk, mx, my in ((ba, 0.0, 0.0), (bb, sx, sy)):
        _put_block(out, blk, mx, my)
    return out


def _feeder(sheet: Sheet, block: Block, by_part: dict) -> tuple[str, float, float] | None:
    """The small part drawn alone that the block's leftmost part leads to, and
    nothing else does: (its key, and how far to shift its block to stand just
    left of that part). Only a part of three pins or fewer whose pin faces down or right."""
    best = None
    for s, at in block.parts:
        if not passive_like(s):
            continue
        for p in s.visible_pins():
            if s.pin_out(p, at) != (-1, 0):
                continue
            tx, ty = s.pin_page(p, at)
            if best is None or tx < best[0]:
                best = (tx, ty, sheet.pin_net.get((s.key(), p.num)), s)
    if best is None or best[2] is None or best[2].rail:
        return None
    tx, ty, net, near = best
    on = [(s, p) for s, p in net.pins if s is not near and not s.is_power]
    if len(on) != 1:
        return None
    c, pin = on[0]
    own = by_part.get(c.key())
    if own is None or len(own.parts) != 1 or len(c.visible_pins()) > 3 \
            or c.ref.upper().startswith(("Q", "J", "P")):
        return None
    at = own.parts[0][1]
    way, (px, py) = c.pin_out(pin, at), c.pin_page(pin, at)
    room = text_w(net.name()) + 2 * STUB
    if way == (1, 0):
        dx, dy = tx - room - px, ty - py
    elif way == (0, 1):
        dx, dy = min(tx - room - px, tx - 2 * STUB - own.box[2]), ty - STUB - py
    else:
        return None
    return c.key(), round(snap(dx, 2.54), 4), round(dy, 4)


def _put_block(out: Block, b: Block, dx: float, dy: float) -> None:
    """Move a block's parts and wires into another, shifted."""
    for s, at in b.parts:
        out.place(s, (round(at[0] + dx, 4), round(at[1] + dy, 4), at[2]))
    for op in b.ops:
        if op[0] == "wire":
            _, net, p, q2 = op
            out.ops.append(("wire", net, (p[0] + dx, p[1] + dy), (q2[0] + dx, q2[1] + dy)))
        else:
            _, net, p, d = op
            out.ops.append((op[0], net, (p[0] + dx, p[1] + dy), d))
    out.grow((b.box[0] + dx, b.box[1] + dy, b.box[2] + dx, b.box[3] + dy))
    out.keys += b.keys


def _facing_names(sheet: Sheet, b: Block, side: int) -> float:
    """Width of the longest net name on a pin of this block that points to
    `side` (+1 right, -1 left): the text a neighbour must leave room for."""
    w = 0.0
    for s in b.syms:
        for p in s.visible_pins():
            net = sheet.pin_net.get((s.key(), p.num))
            if net is not None and s.pin_out(p)[0] == side:
                w = max(w, text_w(net.name()) + LABEL_ARROW)
    return w


def _join_blocks(group: list[Block], sheet: Sheet, rise: float = 0.0) -> Block:
    """Blocks side by side in one, their parts on one row, so a pair reads as
    a pair and moves as one. Between two halves: PAIR_GAP and the names each
    side's pins carry toward the other. `rise` sets each block that much higher
    than the one on its left (a stage and the one it drives)."""
    out = Block(group[0].title)
    x = 0.0
    for i, b in enumerate(group):
        dy = round(-rise * i, 4)
        if i:
            x += _facing_names(sheet, group[i - 1], 1) + _facing_names(sheet, b, -1)
        dx = snap(x - b.box[0], 2.54)
        _put_block(out, b, dx, dy)
        x = b.box[2] + dx + PAIR_GAP
    return out


# --------------------------------------------------------------- block ordering

def _under_path(cols: list, mon) -> list[list[Block]]:
    """The columns that go in a row under a power path drawn as one line, when
    beside it they would pass an A3's width; else none. pcb-0021-a's low-battery
    lamp and header stood left of the input jack, and the sheet went to A2."""
    if not isinstance(mon, _Power):
        return []
    rest = [c for c in ([b for b in col if b is not mon.b] for col in cols) if c]
    wide = [max(b.box[2] - b.box[0] for b in c) for c in [[mon.b], *rest]]
    return rest if sum(wide) + 1.5 * BLOCK_GAP * len(rest) > A3_ROW else []


def _block_order(blocks: list[Block], sheet: Sheet) -> list[list[Block]]:
    """Blocks into left-to-right columns by which way their signals run."""
    owner = {}
    for b in blocks:
        for s in b.syms:
            owner[s.key()] = b
    edges = defaultdict(set)
    weight = defaultdict(int)
    sources, sinks = set(), set()
    for n in sheet.nets:
        if n.rail:
            continue
        ends = [(owner.get(s.key()), p) for s, p in n.pins if owner.get(s.key())]
        drivers = {id(b) for b, p in ends if p.type in ("output", "power_out", "tri_state")}
        loads = {id(b) for b, p in ends if p.type == "input"}
        for b, _p in ends:
            for c, _q in ends:
                if b is not c:
                    weight[(id(b), id(c))] += 1
        for d in drivers:
            for x in loads:
                if d != x:
                    edges[d].add(x)
    for b in blocks:
        if b.title.startswith("J") or b.title.startswith("P"):
            # a connector with nothing else to say sits at an edge
            sources.add(id(b))
    by_id = {id(b): b for b in blocks}
    # longest path, breaking cycles by visiting order
    layer: dict = {}
    state: dict = {}

    def visit(i):
        if state.get(i) == 2:
            return layer[i]
        if state.get(i) == 1:
            return -1     # a back edge: ignore it
        state[i] = 1
        best = 0
        for pre in sorted(preds[i], key=lambda z: by_id[z].title):
            best = max(best, visit(pre) + 1)
        state[i] = 2
        layer[i] = best
        return best

    preds = defaultdict(set)
    for a, bs in edges.items():
        for b in bs:
            preds[b].add(a)
    for b in blocks:
        visit(id(b))
    # blocks with no direction go beside what they talk to
    for b in sorted(blocks, key=lambda b: _ref_key(b.title)):
        i = id(b)
        if not preds[i] and not edges[i]:
            peers = [(w, layer[j]) for (a, j), w in weight.items() if a == i and j in layer]
            if peers and i not in sources:
                layer[i] = max(peers)[1]
    if layer and any(id(b) in sources for b in blocks):
        for b in blocks:
            if id(b) in sources and not preds[id(b)] and not edges[id(b)]:
                peers = [layer[j] for (a, j), _w in weight.items() if a == id(b) and j in layer]
                # an input-side connector left of its part, the rest right of it
                layer[id(b)] = (min(peers) - 1) if peers else 0
    lo = min(layer.values()) if layer else 0
    cols: dict = defaultdict(list)
    for b in blocks:
        cols[layer[id(b)] - lo].append(b)
    return [sorted(cols[k], key=lambda b: _ref_key(b.title)) for k in sorted(cols)]


# ---------------------------------------------------------------------- router

def _route(dr: Drawing, net: Net, starts: set, goal: tuple, bound, max_cost: float,
           max_cross: int):
    """Cheapest orthogonal path from goal back onto `starts` (a set of cells on
    this net): few bends, fewer crossings. Returns (path, crossings) or None."""
    x0, y0, x1, y1 = bound
    BEND, CROSS = 6.0, 30.0
    nid = net.id
    heap = []
    seen = {}
    for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        heapq.heappush(heap, (0.0, 0.0, goal, d, 0, None))
    came = {}
    tick = 0
    limit = 200000

    def h(c):
        return min(abs(c[0] - s[0]) + abs(c[1] - s[1]) for s in sample)

    sample = list(starts)[:32]
    while heap and tick < limit:
        tick += 1
        f, g0, c, d, cr, prev = heapq.heappop(heap)
        k = (c, d)
        if k in seen and seen[k] <= (g0, cr):
            continue
        seen[k] = (g0, cr)
        came[k] = prev
        if c in starts and prev is not None and \
                dr.hwires.get(c, nid) == nid and dr.vwires.get(c, nid) == nid:
            path = [c]
            st = prev
            while st is not None:
                path.append(st[0])
                st = came.get(st)
            return path, cr
        for nd in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if nd == (-d[0], -d[1]):
                continue
            n = (c[0] + nd[0], c[1] + nd[1])
            if not (x0 <= n[0] <= x1 and y0 <= n[1] <= y1):
                continue
            kind = dr.blocked.get(n)
            if kind is not None and n not in starts:
                continue
            pin = dr.pin_cells.get(n)
            if pin is not None and pin != nid:
                continue
            node = dr.nodes.get(n)
            if node is not None and node != nid:
                continue
            horiz = nd[1] == 0
            same = dr.hwires if horiz else dr.vwires
            cross = dr.vwires if horiz else dr.hwires
            if same.get(n, nid) != nid:
                continue
            # never alongside another net nearer than a pin pitch: past that a
            # label reads better; and give it room when there is room
            side = (0, 1) if horiz else (1, 0)
            if pin != nid and (same.get((n[0] + side[0], n[1] + side[1]), nid) != nid
                               or same.get((n[0] - side[0], n[1] - side[1]), nid) != nid):
                continue
            if nd != d and prev is not None:
                # may not turn on someone else's wire
                if dr.hwires.get(c, nid) != nid or dr.vwires.get(c, nid) != nid:
                    continue
            ncr = cr
            cost = 1.0
            # but not on the row (or column) of the pin it runs to: pins a
            # pitch apart have wires two cells apart, and core mcu's DAC_EN
            # went a row up and back down to keep off PHY_RST's
            on_goal = n[1] == goal[1] if horiz else n[0] == goal[0]
            if not on_goal and (
                    same.get((n[0] + 2 * side[0], n[1] + 2 * side[1]), nid) != nid
                    or same.get((n[0] - 2 * side[0], n[1] - 2 * side[1]), nid) != nid):
                cost += SNUG
            if dr.fronts.get(n, nid) != nid:
                cost += FRONT
                level = dr.front_level.get(n)
                if level is not None and level != horiz:
                    # cutting a name should never beat going round its end
                    cost += FRONT_CUT + FRONT_CUT_LEFT * dr.front_left.get(n, 0)
            if cross.get(n, nid) != nid:
                ncr += 1
                cost += CROSS
                if ncr > max_cross:
                    continue
            if nd != d and prev is not None:
                cost += BEND
            ng = g0 + cost
            if ng > max_cost:
                continue
            if (n, nd) in seen and seen[(n, nd)] <= (ng, ncr):
                continue
            heapq.heappush(heap, (ng + h(n), ng, n, nd, ncr, (c, d)))
    return None


def _reserve_pins(dr: Drawing, sheet: Sheet) -> None:
    tips: set = set()
    for s in sheet.syms:
        if s.is_power or not s.placed:
            continue
        for p in s.visible_pins():
            c = cell(s.pin_page(p))
            n = sheet.pin_net.get((s.key(), p.num))
            nid = n.id if n else -1
            if dr.pin_cells.get(c, nid) != nid and c in tips:
                raise LayoutError(f"{s.ref}.{p.num} lands on another net's pin at {pos(c)}")
            tips.add(c)
            dr.pin_cells[c] = nid
            if n is None:
                continue
            d = s.pin_out(p)
            dr.blocked.pop(c, None)
            if getattr(s, "turn_pin", None) == p.num:
                # a staircase pull-up's tip: its wire turns onto the row
                # one cell out (`_layout_part`), and no name goes there
                nxt = (c[0] + d[0], c[1] + d[1])
                dr.pin_cells.setdefault(nxt, n.id)
                dr.blocked.pop(nxt, None)
                continue
            # room for the pin's own stub and name: other nets keep out
            dr.stub_cells[c] = 0
            for i in (1, 2, 3):
                nxt = (c[0] + d[0] * i, c[1] + d[1] * i)
                dr.pin_cells.setdefault(nxt, n.id)
                dr.stub_cells.setdefault(nxt, i)
                if dr.blocked.get(nxt) == "body":
                    dr.blocked.pop(nxt, None)
            # past the stub, the room a name would take if the pin ends up
            # labelled: a wire of another net there is one the name would sit
            # on. A long name reaches past the usual room: bldc-drive's
            # MCU_NRST ran out to an upright wire routed 9 cells off its pin
            reach = _name_reach(n)
            for i in range(NAME_ROOM[0], reach + 1):
                f = (c[0] + d[0] * i, c[1] + d[1] * i)
                dr.fronts.setdefault(f, n.id)
                dr.front_level.setdefault(f, d[1] == 0)
                dr.front_left.setdefault(f, reach - i)
            # a level name's text sits a row above its wire, so that row is
            # the name's too: rf-plasma's CTRL_LED_RF ran along it, right
            # through CTRL_ESTOP_OK's text. Only a plain label's: a port or
            # global name is drawn in line with its stub (`Drawing.label`)
            if d[1] == 0 and not n.rail and _first_name(n)[0] == "label":
                for i in range(2, reach + 1):
                    f = (c[0] + d[0] * i, c[1] - 1)
                    dr.fronts.setdefault(f, n.id)
                    dr.front_level.setdefault(f, True)
                    dr.front_left.setdefault(f, reach - i)
            # the stub and name a pin may still draw, whoever's net it is
            for i in range(1, NAME_ROOM[1] + 1):
                dr.rooms.setdefault((c[0] + d[0] * i, c[1] + d[1] * i), set()).add(
                    (s.key(), p.num))


def _name_reach(net: Net) -> int:
    """Cells out from a pin the end of its name may reach, stub and all."""
    if net.rail or not net.names():
        return NAME_ROOM[1]
    _kind, name = _first_name(net)
    return min(max(NAME_ROOM[1], 3 + math.ceil(text_w(name) / G)), NAME_REACH_MAX)


def _clear_pin_way(dr: Drawing, s: Sym, p: Pin) -> None:
    c = cell(s.pin_page(p))
    d = s.pin_out(p)
    for i in range(0, 3):
        dr.blocked.pop((c[0] + d[0] * i, c[1] + d[1] * i), None)


def _pin_groups(dr: Drawing, net: Net) -> list[tuple]:
    """A net's pins, nearest first, as (cell, sym, pin)."""
    out = [(cell(s.pin_page(p)), s, p) for s, p in net.pins]
    out.sort(key=lambda t: (t[0][0], t[0][1]))
    return out


def _route_net(dr: Drawing, net: Net, bound, max_cost: float, max_cross: int,
               only: list | None = None, keep_cross: int | None = None) -> list:
    """Wire what can be wired (of `only`, when given, the net's pins in one
    island). Returns the pins left over as [(sym, pin)].

    `keep_cross`: a path found with more crossings than this is not drawn and
    its pin is left over (to be labelled)."""
    pins = _pin_groups(dr, net)
    if only is not None:
        pins = [t for t in pins if (t[1], t[2]) in only]
    if len(pins) < 2:
        return [(s, p) for _c, s, p in pins]
    # wires this net already has, from a bank or a drop, count as reached
    tree = set()
    # start at the pin nearest the middle
    mx = sum(c[0] for c, *_ in pins) / len(pins)
    my = sum(c[1] for c, *_ in pins) / len(pins)
    pins.sort(key=lambda t: abs(t[0][0] - mx) + abs(t[0][1] - my))
    tree.add(pins[0][0])
    left = pins[1:]
    missed = []
    while left:
        left.sort(key=lambda t: min(abs(t[0][0] - c[0]) + abs(t[0][1] - c[1]) for c in tree))
        c, s, p = left.pop(0)
        if c in tree:
            continue
        res = _route(dr, net, tree, c, bound, max_cost, max_cross)
        if res is None:
            missed.append((s, p))
            continue
        path, cr = res
        if keep_cross is not None and cr > keep_cross:
            missed.append((s, p))
            continue
        dr.add_path(net, path)
        tree.update(path)
    return missed


def _clear_for(dr: Drawing, net: Net, c) -> bool:
    """May this net put a wire end on this cell?"""
    for table in (dr.hwires, dr.vwires, dr.nodes, dr.pin_cells):
        if table.get(c, net.id) != net.id:
            return False
    return True


def _first_name(net: Net) -> tuple:
    """The name `Drawing.drop` will put at the end of a stub: (kind, name)."""
    if net.power:
        return ("power", net.power[0].value)
    if net.anchored:
        if net.locals:
            return ("label", net.locals[0])
        if net.hiers:
            return ("hierarchical_label", net.hiers[0][0])
        return ("global_label", net.globals[0][0] if net.globals else net.name())
    names = [("label", x) for x in net.locals] + [("global_label", g[0]) for g in net.globals] \
        + [("hierarchical_label", h[0]) for h in net.hiers]
    return names[-1] if names else ("label", net.name())


def _name_box(kind: str, name: str, at, d: tuple[int, int]) -> tuple:
    """Where a name at the end of a stub is drawn. A net label's text sits off
    its wire (`label_text_box`); scored on the wire, the text of a label by a
    level part looked clear of the part's body, which reaches a pitch above
    the wire, and was drawn across it."""
    off = PORT_TEXT[kind]
    ang = {(1, 0): 0, (-1, 0): 180, (0, -1): 90, (0, 1): 270}[d]
    just = "left" if ang in (0, 90) else "right"
    if kind == "label":
        return label_text_box(name, at, just, ang in (90, 270))
    return text_box(name, (at[0] + d[0] * off, at[1] + d[1] * off), just, ang in (90, 270))


def _beside_wire(dr: Drawing, net: Net, c: tuple, d: tuple) -> bool:
    """A wire of this net through c, going d, would run next to another net's."""
    table, side = (dr.hwires, (0, 1)) if d[1] == 0 else (dr.vwires, (1, 0))
    return table.get((c[0] + side[0], c[1] + side[1]), net.id) != net.id \
        or table.get((c[0] - side[0], c[1] - side[1]), net.id) != net.id


def _on_own_wire(dr: Drawing, net: Net, kind: str, box) -> int:
    """Cells of a name box that sit on this net's own wires. A label's text
    reads above its wire, but a port or global name is drawn in line with its
    stub, so on a wire the net already has it runs along that wire and the
    line goes through the letters."""
    if kind not in ("hierarchical_label", "global_label"):
        return 0
    cx0, cy0 = cell((box[0], box[1]))
    cx1, cy1 = cell((box[2], box[3]))
    return sum(1 for x in range(cx0, cx1 + 1) for y in range(cy0, cy1 + 1)
               if dr.hwires.get((x, y)) == net.id or dr.vwires.get((x, y)) == net.id)


def _beside_own(dr: Drawing, net: Net, c: tuple, d: tuple) -> bool:
    """A wire of this net through c, going d, would run one pitch from a
    parallel wire of the same net: two lines that close read as two nets."""
    table, side = (dr.hwires, (0, 1)) if d[1] == 0 else (dr.vwires, (1, 0))
    return table.get((c[0] + side[0], c[1] + side[1])) == net.id \
        or table.get((c[0] - side[0], c[1] - side[1])) == net.id


def _past_text(dr: Drawing, c: tuple) -> bool:
    """A level neighbour of this cell is text: an upright wire here runs
    past the end of a name, close enough to read as part of it."""
    return dr.blocked.get((c[0] + 1, c[1])) == "text" or dr.blocked.get((c[0] - 1, c[1])) == "text"


def _in_rooms(dr: Drawing, me: tuple, cells) -> int:
    """Other pins whose stub and name room the cells cross. A stub turned
    level off a row of pins runs under its neighbours, and their names, drawn
    later straight out, would land on its text. One hit per pin, as a text
    hit is one per text: counting cells made a long name dodge rooms by
    landing on a part's value instead."""
    pins = set()
    for c in cells:
        pins |= dr.rooms.get(c, set())
    pins.discard(me)
    return len(pins)


def _box_cells(box) -> list:
    cx0, cy0 = cell((box[0], box[1]))
    cx1, cy1 = cell((box[2], box[3]))
    return [(x, y) for x in range(cx0, cx1 + 1) for y in range(cy0, cy1 + 1)]


def _clear_as_drawn(dr: Drawing, net: Net, box) -> bool:
    """Nothing is on this level name's own row, and no other text or part
    overlaps it. `text_hits` counts whole cells, and a line of text is one cell
    high with its edges on the half-cell lines: on some rows it rounds to one
    row of cells and on others to three, so the name of the next pin, clear of
    it on paper, counts as a hit all along."""
    inset = (box[0], box[1] + 0.1, box[2], box[3] - 0.1)
    return dr.text_hits(inset, net.id) == 0 and not any(
        _overlap(box, b) for b in dr.fixed_text + dr.body_boxes)


# what a riser or an upright name adds to a stub's hits: it ranks clear stubs
# against each other, a straight one winning over a turned one as clear
RISE_COST = 0.5


def _whole_hits(plan: tuple) -> float:
    """A stub plan's hits without the cost of its riser or upright name."""
    turn = plan[3]
    if isinstance(turn, tuple) and isinstance(turn[0], str):
        return plan[0] - RISE_COST
    return plan[0]


def _worse_than_old(plan: tuple, old: tuple) -> bool:
    """Keeping a name off its own wire is worth a longer or turned stub, not
    one that lands the name on other text: the new plan stands only if it
    clears its own wire and is no worse on everything else. Whole hits are
    compared: the half a riser or an upright name costs only ranks clear
    stubs against each other, and it kept lumina-par's LED3_A port on the
    wire it shares with the next part, its own line through its letters."""
    return plan[4] > 0 or _whole_hits(plan) > _whole_hits(old)


def _plan_stub(dr: Drawing, net: Net, s: Sym, p: Pin, kind: str, name: str,
               own: bool = True) -> tuple:
    """How a pin's stub reaches room for its name: (hits, run, end cell, turn,
    own-wire hits).
    It stretches past anything of another net (a name on someone else's wire
    would join them); a vertical stub with no room turns aside so the name can
    read level, as a name along a column of parts would run over them."""
    d = s.pin_out(p)
    c = cell(s.pin_page(p))
    best = near = None
    best_through = 0
    for n in range(1, 25):
        cur = (c[0] + d[0] * n, c[1] + d[1] * n)
        if not _clear_for(dr, net, cur) or dr.blocked.get(cur) == "body":
            if n > 2 and best is not None:
                break
            what = dr.pin_cells.get(cur), dr.hwires.get(cur), dr.vwires.get(cur), \
                dr.nodes.get(cur), dr.blocked.get(cur), net.id
            raise LayoutError(f"{s.ref}.{p.num}: no room for a stub to name {name} "
                              f"at {pos(cur)}: {what}")
        if n < 2:
            continue
        # a stub through someone's text counts against it, as the name does
        crossed = sum(1 for i in range(1, n + 1)
                      if (c[0] + d[0] * i, c[1] + d[1] * i) in dr.blocked)
        crossed += sum(1 for i in range(1, n + 1)
                       if _beside_wire(dr, net, (c[0] + d[0] * i, c[1] + d[1] * i), d))
        box = _name_box(kind, name, pos(cur), d)
        mine = _on_own_wire(dr, net, kind, box) if own else 0
        # a straight stub one pitch under a wire of its own net reads as two
        mine += 2 * sum(1 for i in range(1, n + 1)
                        if _beside_own(dr, net, (c[0] + d[0] * i, c[1] + d[1] * i), d)
                        and not _beside_wire(dr, net, (c[0] + d[0] * i, c[1] + d[1] * i), d))
        through = _wire_in_name(dr, net, box)
        hits = crossed * 2 + dr.text_hits(box, net.id) + through + mine
        # of two as crowded, the one with no wire through its letters
        # (linux-computer storage's SD2_D7)
        if best is None or (hits, through) < (best[0], best_through):
            best, best_through = (hits, n, cur, None, mine), through
        if hits == 0:
            break
        if near is None and d[1] == 0 and not crossed and not mine \
                and not through and _clear_as_drawn(dr, net, box):
            near = (0, n, cur, None, 0)
    if near and best[1] > NAME_ROOM[1]:
        # sent far out only by cells the text next door shares, into the room
        # another pin needs for its own name: bldc-drive's UART_TX went out 14
        # cells and the LED_STATUS of the part across the sheet landed on it
        def taken(plan):
            way = [(c[0] + d[0] * i, c[1]) for i in range(1, plan[1] + 1)]
            return _in_rooms(dr, (s.key(), p.num),
                             way + _box_cells(_name_box(kind, name, pos(plan[2]), d)))
        if taken(near) < taken(best):
            best = near
    if d[0] == 0 and (best[0] > 0 or text_w(name) > TURN_NAME):
        for sgn in (1, -1):
            for n in (2, 3, 4):
                corner = (c[0] + d[0] * n, c[1] + d[1] * n)
                way = [(c[0] + d[0] * i, c[1] + d[1] * i) for i in range(1, n + 1)]
                way += [(corner[0] + sgn * i, corner[1]) for i in (1, 2)]
                if not all(_clear_for(dr, net, w) and w not in dr.blocked for w in way):
                    continue
                box = _name_box(kind, name, pos(way[-1]), (sgn, 0))
                mine = _on_own_wire(dr, net, kind, box) if own else 0
                mine += 2 * sum(1 for w in way[n:] if _beside_own(dr, net, w, (sgn, 0))
                                and not _beside_wire(dr, net, w, (sgn, 0)))
                hits = dr.text_hits(box, net.id) + _wire_in_name(dr, net, box) + mine
                hits += _in_rooms(dr, (s.key(), p.num), way[n:] + _box_cells(box))
                hits += 2 * sum(1 for w in way[:n] if _beside_wire(dr, net, w, d))
                hits += 2 * sum(1 for w in way[n:] if _beside_wire(dr, net, w, (sgn, 0)))
                if hits < best[0] or (hits == best[0] and best[3] is None):
                    best = (hits, n, way[-1], (sgn, 0), mine)
    if d[1] == 0 and best[0] > 0:
        # a level pin in a row of level parts: straight out, its name runs
        # over the next part's body, or, where the pin is wired on along the
        # row, along that wire. Step up or down off the row, then out, so the
        # name reads level clear of the parts and of its own line.
        for sgn in (-1, 1):
            for n in (1, 2):
                for m in (2, 3, 4, 5, 6):
                    way = [(c[0] + d[0] * i, c[1]) for i in range(1, n + 1)]
                    corner = way[-1]
                    way += [(corner[0], corner[1] + sgn * j) for j in range(1, m + 1)]
                    top = way[-1]
                    way += [(top[0] + d[0] * i, top[1]) for i in (1, 2)]
                    if not all(_clear_for(dr, net, w) and w not in dr.blocked for w in way):
                        continue
                    # a riser up through its own level wire crosses its own
                    # line, and one up its own upright wire runs along it:
                    # the side away from that wire is the one to take
                    if any(dr.hwires.get(w) == net.id for w in way[n:]) or \
                            any(dr.vwires.get(w) == net.id for w in way[n:n + m]):
                        continue
                    box = _name_box(kind, name, pos(way[-1]), d)
                    mine = _on_own_wire(dr, net, kind, box) if own else 0
                    mine += 2 * sum(1 for w in way[n + m:] if _beside_own(dr, net, w, d)
                                    and not _beside_wire(dr, net, w, d))
                    hits = dr.text_hits(box, net.id) + _wire_in_name(dr, net, box) + mine
                    hits += _in_rooms(dr, (s.key(), p.num), way[n:] + _box_cells(box))
                    hits += 2 * sum(1 for w in way[:n] + way[n + m:] if _beside_wire(dr, net, w, d))
                    hits += 2 * sum(1 for w in way[n:n + m] if _beside_wire(dr, net, w, (0, sgn)))
                    # a riser one pitch from another riser of its net reads as
                    # two wires of two nets, and one past the end of a name
                    # runs on into its letters
                    hits += 2 * sum(1 for w in way[n:n + m] if _beside_own(dr, net, w, (0, sgn)))
                    hits += sum(1 for w in way[n:n + m] if _past_text(dr, w))
                    # the riser costs a little, so a straight stub as clear wins
                    hits += RISE_COST
                    if hits < best[0]:
                        best = (hits, n, way[-1], ("rise", sgn, m), mine)
    if d[1] == 0 and best[3] is None and _crosses_vwire(dr, net, _name_box(kind, name, pos(best[2]), d)):
        # a level name whose text runs across another net's upright wire
        # (the gap to it is shorter than the name) reads as cut in two and
        # as joined to that wire. Out a little, then up or down a riser with
        # the name upright along it, in the gap the wire leaves.
        for sgn in (-1, 1):
            for n in (1, 2):
                for m in (1, 2):
                    way = [(c[0] + d[0] * i, c[1]) for i in range(1, n + 1)]
                    corner = way[-1]
                    way += [(corner[0], corner[1] + sgn * j) for j in range(1, m + 1)]
                    if not all(_clear_for(dr, net, w) and w not in dr.blocked for w in way):
                        continue
                    box = _name_box(kind, name, pos(way[-1]), (0, sgn))
                    if _crosses_vwire(dr, net, box) or _wire_near(dr, net, box):
                        continue
                    mine = _on_own_wire(dr, net, kind, box) if own else 0
                    hits = dr.text_hits(box, net.id) + _wire_in_name(dr, net, box) + mine
                    hits += _in_rooms(dr, (s.key(), p.num), way[n:] + _box_cells(box))
                    hits += 2 * sum(1 for w in way[:n] if _beside_wire(dr, net, w, d))
                    hits += 2 * sum(1 for w in way[n:] if _beside_wire(dr, net, w, (0, sgn)))
                    hits += 2 * sum(1 for w in way[n:] if _beside_own(dr, net, w, (0, sgn)))
                    # an upright name reads worse than a level one: only a
                    # clean one, with a clear cell beside it, wins
                    if hits:
                        continue
                    hits += RISE_COST
                    if hits < best[0]:
                        best = (hits, n, way[-1], ("upright", sgn, m), mine)
    return best


def _wire_in_name(dr: Drawing, net: Net, box) -> int:
    """Another net's wire inside a name's text box. `text_hits` counts it
    once, as it does a cell of other text, but a line through the letters
    reads worse than two texts touching, and the lint counts it: one more
    here, so a step off the row with a little text overlap wins over a stub
    whose name runs across another net's wire (electrometer AIN3_F over the
    ADC_CS port stub)."""
    # an upright wire just short of a level name's first letter shares its cell
    # and not its ink: counted, core mcu's DJ_DIRECT stopped its stub sooner
    # and the wire went through its C
    level = box[2] - box[0] > box[3] - box[1]

    def through(c):
        return not level or box[0] <= pos(c)[0] <= box[2]
    return sum(1 for c in _box_cells(box) if dr.hwires.get(c, net.id) != net.id
               or (dr.vwires.get(c, net.id) != net.id and through(c)))


def _wire_near(dr: Drawing, net: Net, box) -> bool:
    """Another net's wire in or one cell around a text box."""
    cx0, cy0 = cell((box[0], box[1]))
    cx1, cy1 = cell((box[2], box[3]))
    return any(t.get((x, y), net.id) != net.id for t in (dr.hwires, dr.vwires)
               for x in range(cx0 - 1, cx1 + 2) for y in range(cy0 - 1, cy1 + 2))


def _crosses_vwire(dr: Drawing, net: Net, box) -> bool:
    """A level text box with another net's upright wire running through it."""
    cx0, cy0 = cell((box[0], box[1]))
    cx1, cy1 = cell((box[2], box[3]))
    return any(dr.vwires.get((x, y), net.id) != net.id
               for x in range(cx0, cx1 + 1) for y in range(cy0, cy1 + 1)
               if (x, y - 1) in dr.vwires and (x, y + 1) in dr.vwires
               and dr.vwires[(x, y - 1)] == dr.vwires[(x, y)] == dr.vwires[(x, y + 1)])


def _draw_stub(dr: Drawing, net: Net, s: Sym, p: Pin, plan: tuple) -> tuple:
    """The wires of a planned stub; returns where its name goes and which way."""
    _hits, run, end, turn = plan[:4]
    d = s.pin_out(p)
    a = s.pin_page(p)
    c = cell(a)
    corner = pos((c[0] + d[0] * run, c[1] + d[1] * run))
    dr.wire(net, a, corner)
    if turn is None:
        return corner, d
    if turn[0] == "upright":
        top = pos((cell(corner)[0], cell(corner)[1] + turn[1] * turn[2]))
        dr.wire(net, corner, top)
        return top, (0, turn[1])
    if turn[0] == "rise":
        top = pos((cell(corner)[0], cell(corner)[1] + turn[1] * turn[2]))
        dr.wire(net, corner, top)
        dr.wire(net, top, pos(end))
        dr.nodes[cell(top)] = net.id
        return pos(end), d
    dr.wire(net, corner, pos(end))
    return pos(end), turn


def _stub_labels(dr: Drawing, net: Net, pins: list) -> None:
    """Each pin of a labelled net gets a stub and the name, except two that
    face each other across a short clear run: they are one wire with one
    name. lumina-par's thermal FAULT pins each kept a stub, and each name
    lay across the other's stub."""
    for s, p in _join_facing(dr, net, pins):
        _stub_label(dr, net, s, p)


def _join_facing(dr: Drawing, net: Net, missed: list) -> list:
    """Two pins the router left that face each other across a clear run, as
    two parts in series do, are joined by a straight wire. Each kept a stub
    of its own, the two stubs met on one cell, and two labels of the one net
    were drawn there, one across the other part. Returns the pins still left."""
    left = list(missed)
    for s, p in list(left):
        if (s, p) not in left:
            continue
        a, d = cell(s.pin_page(p)), s.pin_out(p)
        for s2, p2 in left:
            if (s2, p2) == (s, p):
                continue
            b, d2 = cell(s2.pin_page(p2)), s2.pin_out(p2)
            if d2 != (-d[0], -d[1]):
                continue
            k = (b[0] - a[0]) * d[0] + (b[1] - a[1]) * d[1]
            if not (2 <= k <= 12) or (a[0] + d[0] * k, a[1] + d[1] * k) != b:
                continue
            way = [(a[0] + d[0] * i, a[1] + d[1] * i) for i in range(1, k)]
            if not all(_clear_for(dr, net, w) and w not in dr.blocked for w in way):
                continue
            dr.wire(net, s.pin_page(p), s2.pin_page(p2))
            left.remove((s2, p2))
            if not net.anchored and len(net.pins) == 2:
                # the pair is the whole net: it is named on its own wire
                left.remove((s, p))
                _name_tree(dr, net, [(s, p), (s2, p2)])
            # else the pair is an island of a bigger net: one stub still
            # carries the name, where there were two
            break
    return left


def _wired_from(dr: Drawing, net: Net, c) -> set:
    """Cells of this net's wire reachable from c."""
    nb: dict = {}
    for a, b in dr.wires.get(net.id, ()):
        nb.setdefault(a, []).append(b)
        nb.setdefault(b, []).append(a)
    seen, todo = {c}, [c]
    while todo:
        for n2 in nb.get(todo.pop(), ()):
            if n2 not in seen:
                seen.add(n2)
                todo.append(n2)
    return seen


def _drop_crossed_names(dr: Drawing, net: Net) -> None:
    """Two pins of one net a pitch or two apart each take a stub and the name,
    and the level one's text runs across the other's riser: the name twice,
    one cut by its own wire. The level stub runs on under its text to the
    riser instead, and the riser's name serves both."""
    if not net.locals:
        return
    name = net.locals[0]
    for lab in [x for x in dr.labels if x["kind"] == "label" and x["name"] == name
                and x["ang"] in (0, 180)]:
        if sum(1 for x in dr.labels if x["kind"] == "label" and x["name"] == name) < 2:
            return
        box = label_text_box(name, lab["at"], lab["just"], False)
        a = cell(lab["at"])
        cols = sorted({c[0] for c, nid in dr.vwires.items() if nid == net.id
                       and box[0] < pos(c)[0] < box[2] and box[1] < pos(c)[1] < box[3]},
                      key=lambda x: abs(x - a[0]))
        if not cols:
            continue
        xr = cols[0]
        meet = (xr, a[1])
        if dr.vwires.get(meet) != net.id:
            continue        # the riser stops short of the stub's row
        step = 1 if xr > a[0] else -1
        run = [(x, a[1]) for x in range(a[0] + step, xr, step)]
        if any(c in dr.pin_cells or not _clear_for(dr, net, c) or dr.blocked.get(c) == "body"
               for c in run):
            continue
        if meet in _wired_from(dr, net, a):
            continue        # one stub bent round: its name is the only one it has
        island = _wired_from(dr, net, meet)
        if not any(x is not lab and x["kind"] == "label" and x["name"] == name
                   and cell(x["at"]) in island for x in dr.labels):
            continue        # the riser has no name of its own: dropping this one splits the net
        dr.labels.remove(lab)
        lifted = label_text_box(name, lab["at"], lab["just"], False)
        if lifted in dr.fixed_text:
            dr.fixed_text.remove(lifted)
        dr.wire(net, lab["at"], pos(meet))
        dr.nodes[meet] = net.id


def _stub_label(dr: Drawing, net: Net, s: Sym, p: Pin) -> None:
    """A pin that keeps a name instead of a wire."""
    kind, name = _first_name(net)
    plan = _plan_stub(dr, net, s, p, kind, name)
    old = _plan_stub(dr, net, s, p, kind, name, own=False)
    if _worse_than_old(plan, old):
        plan = old
    at, d = _draw_stub(dr, net, s, p, plan)
    dr.drop(net, at, d)


def _meets_name(dr: Drawing, box) -> bool:
    """A name already placed is on this one, or so near above or below that
    an underline or a J's tail meets it."""
    near = (box[0], box[1] - UNDER_ROW, box[2], box[3] + UNDER_ROW)
    way = {0: (1, 0), 180: (-1, 0), 90: (0, -1), 270: (0, 1)}
    return any(_overlap(near, _name_box(lb["kind"], lb["name"], lb["at"], way[lb["ang"]]))
               for lb in dr.labels)


def _label_spot(dr: Drawing, net: Net, name: str):
    """The cell on this net's level wires whose label text has the most clear
    room above it: text over a part is what makes a redraw hard to read."""
    # every column whose centre the drawn text reaches: counted from text_w
    # alone it came one short, and ADC_REFOUT's last letters ran 0.4 mm over
    # a riser in the column no check looked at (precision-daq adc)
    need = math.ceil(label_text_box(name, (0.0, 0.0), "left", False)[2] / G - 1e-6)
    best = None
    for c in sorted({x for st in dr.wires.get(net.id, ()) for x in st}):
        if (c in dr.pin_cells and c not in dr.stub_cells) or not _clear_for(dr, net, c):
            continue
        right = (c[0] + 1, c[1]) in {x for st in dr.wires[net.id] for x in st} or \
            ((c, (c[0] + 1, c[1])) in dr.wires[net.id])
        if not right:
            continue
        # a wire rising through the text can't be read past, however clear the
        # rest is (one at the anchor only touches the text's end)
        if any((c[0] + i, c[1] - 1) in dr.vwires for i in range(1, need)):
            continue
        # the cells round a word's end off: "SW" ran 0.2 mm past its two
        # cells into a coil set just beyond them (lipo-boost's L1), so the
        # drawn words are checked against the drawn bodies as well
        # A name at a pin's tip starts half a pen inside the part's box
        box = label_text_box(name, pos(c), "left", False)
        box = (box[0] + INK_PEN, *box[1:])
        if any(_overlap(box, b) for b in dr.body_boxes):
            continue
        hits = sum(1 for i in range(need) for j in (1, 2)
                   if (c[0] + i, c[1] - j) in dr.blocked
                   or (c[0] + i, c[1] - j) in dr.hwires)
        # nor in the room a pin's own name takes, drawn after this one, as
        # far out as that name is long: the wired BSTB's label sat where the
        # driver's PHASE_A pin names its stub, with clear wire further along
        # (bldc-drive gate_driver). A net already wired needs no such room.
        # An upright pin's room counts too: its stub is drawn up through the
        # letters (hdi-bga dut's LF_PA0_PA1 over F411_VCAP's pin)
        for at in ((c[0] + i, c[1] - j) for i in range(need) for j in (1, 2)):
            # a pin's first cells are its own stub, its name's room starts past them
            of = dr.pin_cells.get(at) if at in dr.stub_cells else dr.fronts.get(at)
            if at not in dr.blocked and of not in (None, net.id) and not dr.wires.get(of):
                hits += 1
        # by the pin only where no open wire holds the name clear as drawn:
        # LED_STATUS fits there and nowhere else beside HALL_C's name
        # (bldc-drive mcu), while BLEED_X, moved there for a hit that rounding
        # made, sent the bridge's wire all the way round it (mains-psu)
        meets = _meets_name(dr, box)
        crossed = any((c[0] + i, c[1] - 1) in dr.hwires for i in range(need))
        fits = c not in dr.stub_cells and not (
            meets or crossed or any(_overlap(box, b) for b in dr.fixed_text))
        at_tip = dr.stub_cells.get(c, 4) == 0
        # A pin hanging down from the wire leaves the room above it free. By any
        # other tip the name must end on the wire: on a short one it would
        # start on the pin's own number, NB on R1's (test_schgen's "fit")
        def hangs(x: int) -> bool:
            return dr.stub_cells.get((x, c[1] - 1)) == 1
        if at_tip and not hangs(c[0]) and _seat_name(dr, net, name, c)["just"] == "left":
            continue
        # nor may it leave a stub over the next part's pin: LED_A ran past its
        # short wire onto D1's (blinky2)
        if c in dr.stub_cells and any(
                dr.stub_cells.get((x, c[1])) == 0 and not hangs(x)
                for x in range(c[0] + 1, c[0] + need)):
            continue
        score = (not fits, hits, meets, at_tip, c in dr.stub_cells, c[1], c[0])
        if best is None or score < best[0]:
            best = (score, c)
    return best[1] if best else None


def _seat_name(dr: Drawing, net: Net, name: str, c: tuple) -> dict:
    """The label for a name whose best spot is c. At a pin's tip its first
    letter all but meets the pin's number, "25LED_STATUS" (bldc-drive mcu):
    there it ends at a point on the wire instead, less than a cell further
    out, unless it would meet the next word that way."""
    out = {"kind": "label", "name": name, "at": pos(c), "ang": 0, "just": "left", "shape": ""}
    if dr.stub_cells.get(c) != 0:
        return out
    here = label_text_box(name, pos(c), "left", False)
    end = c[0]
    while label_text_box(name, pos((end, c[1])), "right", False)[0] < here[0] + INK_PEN:
        if (dr.hwires.get((end + 1, c[1]), net.id) != net.id
                or (end + 1, c[1]) not in dr.hwires):
            return out
        end += 1
    box = label_text_box(name, pos((end, c[1])), "right", False)
    if _meets_name(dr, box) or any(_overlap(box, b) for b in dr.fixed_text + dr.body_boxes):
        return out
    return {**out, "at": pos((end, c[1])), "ang": 180, "just": "right"}


def _name_tree(dr: Drawing, net: Net, tree_pins: list) -> None:
    """A wired net keeps every name it had: the first sits on one of its own
    level wires, any others on stubs off its pins."""
    spot = None
    names = [("label", x, "") for x in net.locals]
    names += [("global_label", x, sh) for x, sh in net.globals]
    names += [("hierarchical_label", x, sh) for x, sh in net.hiers]
    if not names:
        net.anchored = True
        return
    net.anchored = True
    if names[0][0] == "label":
        spot = _label_spot(dr, net, names[0][1])
    if spot is not None:
        kind, name, shape = names[0]
        if kind == "label":
            names = names[1:]
            lb = _seat_name(dr, net, name, spot)
            at = lb["at"]
            dr.nodes[cell(at)] = net.id
            dr.labels.append(lb)
            dr.block_text(name, (at[0], at[1] - 1.27), lb["just"])
    pins = sorted(tree_pins, key=lambda sp: _ref_key(sp[0].ref))
    # not off a staircase pull-up's tip while another pin can take it: that
    # tip's one free cell is its turn, and core mcu's PHY_RST stub ran up
    # from R45 into DAC_EN's row and sent DAC_EN round over the top
    if any(getattr(s, "turn_pin", None) != p.num for s, p in pins):
        pins = [(s, p) for s, p in pins if getattr(s, "turn_pin", None) != p.num]
    # nor off a pin a staircase row runs along: the name sat on its stub
    # with the row going on through it (fmcw-radar io's I2C_SDA by J2)
    if any(p.num not in getattr(s, "stair_rows", ()) for s, p in pins):
        pins = [(s, p) for s, p in pins if p.num not in getattr(s, "stair_rows", ())]
    for kind, name, shape in names:
        # off whichever pin has the most room for it
        picks = []
        for own in (True, False):
            best = None
            for s, p in pins:
                try:
                    plan = _plan_stub(dr, net, s, p, kind, name, own)
                except LayoutError:
                    continue
                if best is None or plan[0] < best[0][0]:
                    best = (plan, s, p)
                if plan[0] == 0:
                    break
            picks.append(best)
        best = picks[0]
        if best is not None and _worse_than_old(best[0], picks[1][0]):
            best = picks[1]
        if best is None:
            raise LayoutError(f"{pins[0][0].ref}: no room to name {name}")
        plan, s, p = best
        pins.remove((s, p))
        at, d = _draw_stub(dr, net, s, p, plan)
        dr.label(kind, name, at, d, shape)


def _merge_rail_pins(part: Sym, pins: list[Pin], sheet: Sheet) -> list[list[Pin]]:
    """Rail pins near each other on one side share one stub, as long as no other
    pin comes out between them: a symbol each would only stack their text."""
    groups: list[list[Pin]] = []
    tips = {p.num: part.pin_page(p) for p in part.visible_pins()}
    for p in sorted(pins, key=lambda p: (part.pin_out(p), part.pin_page(p))):
        n = sheet.pin_net.get((part.key(), p.num))
        if groups and n is not None:
            last = groups[-1][-1]
            la, a = part.pin_page(last), part.pin_page(p)
            if sheet.pin_net.get((part.key(), last.num)) is n and part.pin_out(last) == part.pin_out(p) \
                    and abs(la[0] - a[0]) + abs(la[1] - a[1]) <= MERGE_RAIL + 1e-6 \
                    and not any(q2.num not in (last.num, p.num) and part.pin_out(q2) == part.pin_out(p)
                                and _between(tips[q2.num], la, a) for q2 in part.visible_pins()):
                groups[-1].append(p)
                continue
        groups.append([p])
    return groups


def _between(c, a, b) -> bool:
    """c lies on the straight run from a to b, or would be crossed by a rail along it."""
    if a[0] == b[0]:
        return min(a[1], b[1]) <= c[1] <= max(a[1], b[1])
    return min(a[0], b[0]) <= c[0] <= max(a[0], b[0])


# ---------------------------------------------------------------------- redraw

# ---- a chip that watches a string of cells ----

ROW_PITCH = 12.7        # two filter rows with a capacitor standing between them


def _to_low(sheet: Sheet, s: Sym, pin: Pin) -> bool:
    far = _other(sheet, s, pin)[1]
    return far is not None and (far.ground or far.low)


def _cap_chains(sheet: Sheet, chip: Sym) -> list[list[Net]]:
    """The chip's signal nets that capacitors join one to the next, in order:
    a line of filters. A net with a branch or a ring is none."""
    mine = {n.id: n for (k, _p), n in sheet.pin_net.items() if k == chip.key() and not n.rail}
    ways: dict = defaultdict(set)
    for n in mine.values():
        for s, p in _passives_on(n, set()):
            far = _other(sheet, s, p)[1]
            if s.ref.upper().startswith("C") and far is not None \
                    and far.id in mine and far is not n:
                ways[n.id].add(far.id)
    out, seen = [], set()
    for k in ways:
        if k in seen or len(ways[k]) != 1:
            continue
        line, at = [k], k
        while True:
            seen.add(at)
            on = [w for w in ways[at] if w not in line]
            if len(on) != 1 or len(ways[at]) > 2:
                break
            at = on[0]
            line.append(at)
        if all(len(ways[w]) <= 2 for w in line) and len(ways[line[-1]]) == 1:
            out.append([mine[w] for w in line])
    return out


class _Monitor:
    """A chip that measures a string of cells, with its filters drawn as a
    datasheet draws them: one row per cell, the capacitors standing between
    the rows, and the other small parts at the pins they serve.

    Every net it draws, it draws whole: `drawn` holds their ids, and nothing
    is routed or named on them later but a name along a wire. What doesn't
    match a shape here is left in the sheet for the usual layout."""

    def __init__(self, sheet: Sheet, chip: Sym):
        self.sheet, self.chip = sheet, chip
        self.b = Block(chip.ref)
        self.at = (0.0, 0.0, 0.0)
        self.used: set = set()
        self.drawn: set = set()
        self.done: set = set()       # the chip's supply pins wired here
        self.named: set = set()      # nets whose pins here carry their names
        self.pins: dict = defaultdict(list)   # net id -> [(side, x, y)]
        self.edge = {-1: 0.0, 1: 0.0}
        self.odd = False
        self.ends: dict = {}
        self.groups: list = []       # (title, parts) of what was recognised
        self.tucked: list[str] = []          # parts later passes leave where they are
        for p in chip.visible_pins():
            n = sheet.pin_net.get((chip.key(), p.num))
            d = chip.pin_out(p, self.at)
            x, y = _local_pin(chip, p, self.at)
            if d[1]:
                self.odd = True      # a pin on its top or foot: not this shape
                continue
            self.edge[d[0]] = x
            if n is not None:
                self.pins[n.id].append((d[0], x, y))

    # -- drawing
    def wire(self, net: Net, *pts) -> None:
        for a, b in zip(pts, pts[1:]):
            if a != b:
                self.b.ops.append(("wire", net, a, b))

    def drop(self, net: Net, at, d) -> None:
        self.b.ops.append(("drop", net, at, d))
        long = 13.97 if net.rail else text_w(net.name()) + 2 * STUB
        self.b.grow((at[0] + min(0, d[0]) * long - 2.54, at[1] + min(0, d[1]) * long - 2.54,
                     at[0] + max(0, d[0]) * long + 2.54, at[1] + max(0, d[1]) * long + 2.54))

    def name(self, net: Net, at) -> None:
        """The net's name along a wire, where nothing else reaches; only for a
        net whose one name is its own."""
        if len(net.names()) == 1 and net.locals:
            self.b.ops.append(("name", net, at, None))

    def put(self, s: Sym, pin: Pin, want, tip) -> tuple:
        """Lay a two-pin part with `pin` at `tip` facing `want`; the far pin's place."""
        self.b.place(s, _turn(s, pin, want, tip))
        self.used.add(s.key())
        span = _span(s)
        return (round(tip[0] - want[0] * span, 4), round(tip[1] - want[1] * span, 4))

    def hang(self, net: Net, s: Sym, pin: Pin, x: float, row: float, top: float,
             end: bool = True) -> tuple:
        """Hang a part to the low rail at x under a row, its upper pin at `top`."""
        self.wire(net, (x, row), (x, top))
        foot = self.put(s, pin, (0, -1), (x, top))
        if end:
            low = _other(self.sheet, s, pin)[1]
            e = (foot[0], round(foot[1] + STUB, 4))
            self.wire(low, foot, e)
            self.drop(low, e, (0, 1))
        return foot

    # -- finding
    def one(self, net: Net, side: int):
        """The one pin the chip has on this net, if it's on this side."""
        got = self.pins.get(net.id, [])
        return got[0][1:] if len(got) == 1 and got[0][0] == side else None

    def on(self, net: Net) -> list:
        return [(s, p) for s, p in net.pins if s is not self.chip and s.key() not in self.used]

    def series(self, net: Net) -> tuple | None:
        """The one resistor that feeds this net from outside: (part, near pin, far net)."""
        got = [(s, p, _other(self.sheet, s, p)[1]) for s, p in self.on(net)
               if passive_like(s) and s.ref.upper().startswith("R")]
        return got[0] if len(got) == 1 and got[0][2] is not None else None

    def plan_filter(self, line: list[Net]) -> list | None:
        """What stands on each net of a line of filters: its series resistor
        and the capacitors on to the next net. None if anything else does."""
        out = []
        for i, n in enumerate(line):
            r = self.series(n)
            if r is None or r[2] in line:
                return None
            caps = [(s, p) for s, p in self.on(n) if s is not r[0]]
            for s, p in caps:
                far = _other(self.sheet, s, p)[1] if passive_like(s) else None
                if far is None or far not in line[max(0, i - 1):i + 2]:
                    return None
            nxt = line[i + 1] if i + 1 < len(line) else None
            up = [(s, p) for s, p in caps if _other(self.sheet, s, p)[1] is nxt] if nxt else []
            up.sort(key=lambda sp: _ref_key(sp[0].ref))
            out.append((n, r, up))
        return out

    def port(self, net: Net, at, side: int) -> None:
        """The outer end of a row: a supply's symbol or the net's name."""
        e = (round(at[0] + side * STUB, 4), at[1])
        self.wire(net, at, e)
        self.drop(net, e, (0, 1) if net.ground or net.low else (side, 0))

    def ladder(self, line: list[Net]) -> bool:
        """The cell filter, left of the chip: the lowest cell's row on its own
        pin, each next one a row up, the top one over the chip if its pin is
        on the other side."""
        rows = self.plan_filter(line)
        if rows is None:
            return False
        left = [n for n in line if all(t[0] == -1 for t in self.pins[n.id])]
        if left != line and (left != line[:-1] or self.one(line[-1], 1) is None):
            return False
        spans = [(min(t[2] for t in self.pins[n.id]), max(t[2] for t in self.pins[n.id]))
                 for n in left]
        # each net's pins above the one before it, the lowest one a single pin
        if spans[0][0] != spans[0][1] or any(a[0] <= b[1] for a, b in zip(spans, spans[1:])):
            return False
        ex, base = self.edge[-1], spans[0][0]
        top_pin = min(y for t in self.pins.values() for _s, _x, y in t)
        if base - ROW_PITCH * (len(line) - 1) > top_pin - 7.62 and left != line:
            return False
        # a net on a column of pins has a short wire at each: the rows that end
        # beside that column turn down clear of it, or they read as one wire
        comb = 3 if spans[-1][0] != spans[-1][1] else 0
        xc = round(ex - STUB * (len(left) + comb + 3), 4)
        xr = round(xc - 10.16, 4)
        for i, (n, (r, rp, far), caps) in enumerate(rows):
            y = round(base - ROW_PITCH * i, 4)
            if i < len(left):
                xv = round(ex - STUB * (len(left) - i + (comb if i < len(left) - 1 else 0)), 4)
                ys = [t[2] for t in self.pins[n.id]]
                for py in ys:
                    self.wire(n, (ex, py), (xv, py))
                self.wire(n, (xv, min(*ys, y)), (xv, max(*ys, y)))
                start = xv
            else:
                x, py = self.one(n, 1)
                out = round(x + STUB, 4)
                self.wire(n, (x, py), (out, py), (out, y))
                start = out
            wide = round(xc - ROW_PITCH * max(0, len(caps) - 1), 4)
            self.wire(n, (start, y), (min(xr, round(wide - STUB, 4)), y))
            xe = min(xr, round(wide - STUB, 4))
            for j, (c, cp) in enumerate(caps):
                x = round(xc - ROW_PITCH * j, 4)
                self.wire(n, (x, y), (x, round(y - STUB, 4)))
                up = self.put(c, cp, (0, 1), (x, round(y - STUB, 4)))
                self.wire(line[i + 1], up, (x, round(y - ROW_PITCH, 4)))
            self.port(far, self.put(r, rp, (1, 0), (xe, y)), -1)
            self.drawn.add(n.id)
        self.foot = base
        self.groups.append(("Cell filter", [s for _n, r, caps in rows
                                            for s in (r[0], *(c for c, _p in caps))]))
        return True

    def sense(self, line: list[Net], xv: float) -> float | None:
        """The current-sense filter, under the cell filter: a row per input,
        the capacitors between. Returns the lower row's y."""
        a, b = sorted(line, key=lambda n: min((t[2] for t in self.pins[n.id]), default=0.0))
        pa, pb = self.one(a, -1), self.one(b, -1)
        rows = self.plan_filter([a, b])
        if pa is None or pb is None or rows is None or pa[1] <= self.foot:
            return None
        # half a pin off the chip's own rows, so no pin's wire lines up with it
        ya = round(self.foot + ROW_PITCH + G, 4)
        yb = round(ya + ROW_PITCH, 4)
        caps = rows[0][2]
        xc = round(xv - STUB * 4, 4)
        xe = round(xc - ROW_PITCH * len(caps) + STUB * 3, 4)
        for (n, (r, rp, far), _c), (px, py), x, y, tap in (
                (rows[0], pa, xv, ya, -1), (rows[1], pb, round(xv + STUB, 4), yb, 1)):
            self.wire(n, (px, py), (x, py), (x, y), (xe, y))
            self.port(far, self.put(r, rp, (1, 0), (xe, y)), -1)
            if n.hiers or n.globals:
                t = round(y + tap * 2 * STUB, 4)
                at = round(xv - 2 * STUB, 4)
                self.wire(n, (at, y), (at, t))
                self.drop(n, (at, t), (-1, 0))
            self.drawn.add(n.id)
        for j, (c, cp) in enumerate(caps):
            x = round(xc - ROW_PITCH * j, 4)
            self.wire(a, (x, ya), (x, round(ya + STUB, 4)))
            low = self.put(c, cp, (0, -1), (x, round(ya + STUB, 4)))
            self.wire(b, low, (x, yb))
        self.groups.append(("Current-sense filter",
                            [rows[0][1][0], rows[1][1][0], *(c for c, _p in caps)]))
        return yb

    def hung(self, net: Net):
        """What hangs from this net alone: ("part", part, pin) for one part to
        the low rail, ("switch", transistor) for one that pulls it there."""
        on = self.on(net)
        if len(on) != 1:
            return None
        s, p = on[0]
        if passive_like(s):
            return ("part", s, p) if _to_low(self.sheet, s, p) else None
        roles = q_pins(s)
        if roles is None or p not in roles["drn"] or q_polarity(s) != "N":
            return None
        src = self.sheet.pin_net.get((s.key(), roles["src"][0].num))
        gate = self.sheet.pin_net.get((s.key(), roles["ctl"][0].num))
        if src is None or gate is None or not (src.ground or src.low) or gate.rail:
            return None
        down = [(r, q) for r, q in self.on(gate) if r is not s]
        if len(down) != 1 or not passive_like(down[0][0]) or not _to_low(self.sheet, *down[0]):
            return None
        ang, mir = _upright(s)
        saved, s.mirror = s.mirror, mir
        level = s.pin_out(roles["ctl"][0], (0.0, 0.0, ang)) == (-1, 0)
        s.mirror = saved
        return ("switch", s, gate, down[0], ang, mir) if level else None

    def tuck(self) -> float:
        """The capacitor of the lowest pin on the left, on that pin beside the
        chip's foot, its net's name over the wire. Returns how far out it reaches."""
        ex = self.edge[-1]
        _s, _x, py = max((t for ts in self.pins.values() for t in ts if t[0] == -1),
                         key=lambda t: t[2])
        n = next(n for n in self.sheet.nets
                 if any(t[0] == -1 and t[2] == py for t in self.pins.get(n.id, ())))
        h = self.hung(n) if self.one(n, -1) is not None else None
        if h is None or h[0] != "part" or not h[1].ref.upper().startswith("C") \
                or n.rail or n.hiers or n.globals or n.id in self.drawn:
            return ex
        x = -snap_up(-(ex - text_w(n.name()) - STUB))
        low = _other(self.sheet, h[1], h[2])[1]
        self.wire(n, (ex, py), (x, py))
        self.hang(n, h[1], h[2], x, py, round(py + 2 * STUB, 4))
        self.drawn.add(n.id)
        self.tucked.append(h[1].ref)
        return round(x - snap_up(text_w(low.name()) / 2 + G), 4)

    def feet(self, side: int, y0: float, xv: float) -> None:
        """The small parts to the low rail on one side, hung in a line under
        the chip: the lowest pin's nearest to it, so no run crosses another."""
        got = []
        for k, places in self.pins.items():
            n = next(n for n in self.sheet.nets if n.id == k)
            if n.rail or k in self.drawn or self.one(n, side) is None:
                continue
            h = self.hung(n)
            if h is not None:
                got.append((places[0][2], n, h))
        got.sort(key=lambda t: -t[0])
        if not got:
            return
        foot = round(y0 + 2 * STUB * (len(got) - 1), 4)
        top = round(foot + 2 * STUB, 4)
        x = round(xv + side * 2 * STUB * 2, 4)
        shared = all(h[0] == "part" for _y, _n, h in got) and side == 1
        feet = []
        for i, (py, n, h) in enumerate(got):
            run = round(xv + side * STUB * i, 4)
            row = round(foot - 2 * STUB * i, 4)
            named = bool(n.hiers or n.globals)
            name = text_w(n.name()) + STUB if named else 0.0
            x = side * max(side * x, side * run + (0.0 if named else text_w(n.name()) + STUB))
            x = side * snap_up(side * x)
            self.wire(n, (self.edge[side], py), (run, py), (run, row), (x, row))
            if h[0] == "part":
                feet.append((h, x, self.hang(n, h[1], h[2], x, row, top, end=not shared)))
                far = x
            else:
                far = self.switch(n, h, x, row, top)
            if named:
                e = (round(x + side * STUB, 4), row)
                self.wire(n, (x, row), e)
                self.drop(n, e, (side, 0))
                far = side * max(side * far, side * e[0] + name)
            # past this one's name, or its value if that is what sticks out
            here = text_w(h[1].value) + 2 * STUB
            nxt = text_w(got[i + 1][2][1].value) + 2 * STUB if i + 1 < len(got) else 0.0
            x = far + side * max(STUB, (here if side == 1 else nxt) if far == x or side == -1
                                 else 0.0)
            self.drawn.add(n.id)
        if shared:
            low = _other(self.sheet, feet[0][0][1], feet[0][0][2])[1]
            y = round(max(f[2][1] for f in feet) + STUB, 4)
            for _h, fx, f in feet:
                self.wire(low, f, (fx, y))
            xs = [fx for _h, fx, _f in feet]
            self.wire(low, (xs[0], y), (xs[-1], y))
            self.drop(low, (xs[0], y), (0, 1))

    def switch(self, net: Net, h: tuple, x: float, row: float, top: float) -> float:
        _k, q, gate, (r, rp), ang, mir = h
        roles = q_pins(q)
        q.mirror = mir
        dx, dy = _local_pin(q, roles["drn"][0], (0.0, 0.0, ang))
        at = (round(x - dx, 4), round(top - dy, 4), ang)
        self.wire(net, (x, row), (x, top))
        self.b.place(q, at)
        self.used.add(q.key())
        gx, gy = _local_pin(q, roles["ctl"][0], at)
        rx = round(gx - STUB - text_w(r.value) - STUB, 4)
        rx = -snap_up(-rx)
        self.wire(gate, (gx, gy), (rx, gy))
        self.hang(gate, r, rp, rx, gy, round(gy + STUB, 4))
        e = (round(rx - STUB, 4), gy)
        self.wire(gate, (rx, gy), e)
        self.drop(gate, e, (-1, 0))
        self.drawn.add(gate.id)
        if re.search(r"WAKE", gate.name(), re.I):
            self.groups.append(("Wake switch", [q, r]))
        return round(e[0] - text_w(gate.name()) - STUB, 4)

    # -- the chip's supplies, on its right
    def dual_diode(self, net: Net, skip: Sym | None = None):
        """The three-pin diode whose common cathode is on this net."""
        got = [(s, p) for s, p in self.on(net) if s is not skip and not passive_like(s)]
        if len(got) != 1:
            return None
        s, p = got[0]
        vis = s.visible_pins()
        if not s.ref.upper().startswith("D") or len(vis) != 3 or s.mirror \
                or s.pin_out(p, self.at) != (0, 1) \
                or {s.pin_out(o, self.at) for o in vis if o is not p} != {(-1, 0), (1, 0)}:
            return None
        return s, p

    def put_diode(self, d: Sym, k: Pin, tip) -> dict:
        lx, ly = _local_pin(d, k, self.at)
        at = (round(tip[0] - lx, 4), round(tip[1] - ly, 4), 0.0)
        self.b.place(d, at)
        self.used.add(d.key())
        return {d.pin_out(o, at): (self.sheet.pin_net.get((d.key(), o.num)),
                                   _local_pin(d, o, at))
                for o in d.visible_pins() if o is not k}

    def supplies(self) -> None:
        ex = self.edge[1]
        col = round(ex + 66.04, 4)      # the column the diodes and the transistor share
        ends = []
        for f in (self.main_supply, self.regulator):
            got = f(ex, col)
            if got is not None:
                ends.append(got)
        # an anode of each on one net: wired between them, and named there
        if len(ends) == 2 and ends[0][0] is ends[1][0] and not ends[0][0].rail:
            n, (x, ya), (_x, yb) = ends[0][0], ends[0][1], ends[1][1]
            xw = round(x + STUB, 4)
            self.wire(n, (x, ya), (xw, ya), (xw, yb), (x, yb))
            mid = snap((ya + yb) / 2, G)
            self.wire(n, (xw, mid), (round(xw + STUB, 4), mid))
            self.drop(n, (round(xw + STUB, 4), mid), (1, 0))
            self.ends = {n.id: 2}
        else:
            for n, at in ends:
                if not n.rail:
                    self.port(n, at, 1)
                    self.ends[n.id] = self.ends.get(n.id, 0) + 1

    def main_supply(self, ex: float, col: float):
        """The chip's own supply: a series resistor off a diode, capacitors to
        the low rail, and the charge pump's back to the next pin down."""
        for k in list(self.pins):
            n = next(n for n in self.sheet.nets if n.id == k)
            pin = self.one(n, 1)
            r = self.series(n) if pin is not None and k not in self.drawn else None
            if r is None or n.rail:
                continue
            rest = [(s, p) for s, p in self.on(n) if s is not r[0]]
            low = [(s, p) for s, p in rest if passive_like(s) and _to_low(self.sheet, s, p)]
            pump = [(s, p) for s, p in rest if (s, p) not in low]
            d = self.dual_diode(r[2])
            if not low or len(pump) > 1 or d is None or r[2].rail or len(r[2].pins) != 2:
                continue
            cp = None
            if pump:
                far = _other(self.sheet, *pump[0])[1] if passive_like(pump[0][0]) else None
                cp = self.one(far, 1) if far is not None and len(far.pins) == 2 else None
                if cp is None or cp[1] <= pin[1]:
                    continue
            row = round(pin[1] - 17.78, 4)
            x0 = round(ex + 2 * STUB, 4)
            xe = round(col - 20.32, 4)      # its name fits between it and the diode
            self.wire(n, (ex, pin[1]), (x0, pin[1]), (x0, row), (xe, row))
            if pump:
                s, p = pump[0]
                x = round(x0 + 3 * STUB, 4)
                self.wire(n, (x, row), (x, round(row + 2 * STUB, 4)))
                foot = self.put(s, p, (0, -1), (x, round(row + 2 * STUB, 4)))
                self.wire(far, foot, (x, cp[1]), (ex, cp[1]))
                self.drawn.add(far.id)
            for j, (s, p) in enumerate(sorted(low, key=lambda sp: _ref_key(sp[0].ref))):
                self.hang(n, s, p, round(x0 + 8 * STUB + ROW_PITCH * j, 4), row,
                          round(row + STUB, 4))
            near = self.put(r[0], r[1], (-1, 0), (xe, row))
            k_at = (col, round(row - STUB, 4))
            self.wire(r[2], near, (col, row), k_at)
            tips = self.put_diode(*d, k_at)
            self.drawn |= {n.id, r[2].id}
            self.groups.append(("Chip supply", [d[0], r[0], *(s for s, _p in rest)]))
            return tips[(1, 0)]
        return None

    def regulator(self, ex: float, col: float):
        """A pass transistor whose base and emitter are pins of the chip: the
        base on its pin's row, the diode over it, the capacitor under it."""
        for q in self.sheet.syms:
            roles = q_pins(q)
            if roles is None or q_polarity(q) != "N" or q.key() in self.used or q.at[2] or q.mirror:
                continue
            nb, ne, nc = (self.sheet.pin_net.get((q.key(), roles[r][0].num))
                          for r in ("ctl", "src", "drn"))
            if None in (nb, ne, nc) or nb.rail or ne.rail or nc.rail:
                continue
            pb, pe, d = self.one(nb, 1), self.one(ne, 1), self.dual_diode(nc, q)
            caps = [(s, p) for s, p in self.on(ne) if s is not q]
            if pb is None or pe is None or pe[1] <= pb[1] or d is None or len(nb.pins) != 2 \
                    or len(nc.pins) != 2 or len(caps) != 1 or not passive_like(caps[0][0]) \
                    or not _to_low(self.sheet, *caps[0]):
                continue
            lc = _local_pin(q, roles["drn"][0], self.at)
            lb = _local_pin(q, roles["ctl"][0], self.at)
            le = _local_pin(q, roles["src"][0], self.at)
            if q.pin_out(roles["ctl"][0], self.at) != (-1, 0) or lc[0] != le[0] or le[1] < lb[1]:
                continue
            at = (round(col - lc[0], 4), round(pb[1] - lb[1], 4), 0.0)
            self.b.place(q, at)
            self.used.add(q.key())
            self.wire(nb, (ex, pb[1]), _local_pin(q, roles["ctl"][0], at))
            e = _local_pin(q, roles["src"][0], at)
            y = round(e[1] + STUB, 4)
            xj = round(col + lb[0] - lc[0] - 2 * STUB, 4)
            self.wire(ne, (ex, pe[1]), (xj, pe[1]), (xj, y), (col, y), e)
            self.hang(ne, *caps[0], col, y, round(y + STUB, 4))
            c = _local_pin(q, roles["drn"][0], at)
            k_at = (col, round(c[1] - 3 * STUB, 4))
            self.wire(nc, c, k_at)
            self.drop(nc, (col, round(c[1] - STUB, 4)), (1, 0))
            tips = self.put_diode(*d, k_at)
            self.drawn |= {nb.id, ne.id, nc.id}
            self.groups.append(("Pre-regulator", [d[0], q, caps[0][0]]))
            return tips[(1, 0)]
        return None

    def pair_up(self) -> None:
        """Two neighbouring pins, each through a resistor to one supply."""
        got = []
        for k in self.pins:
            n = next(n for n in self.sheet.nets if n.id == k)
            pin = self.one(n, 1)
            if pin is None or n.rail or k in self.drawn or len(n.pins) != 2:
                continue
            r = self.series(n)
            if r is not None and r[2].rail and not (r[2].ground or r[2].low):
                got.append((pin[1], n, r))
        got.sort(key=lambda t: t[0])
        if len(got) != 2 or got[0][2][2] is not got[1][2][2] or got[1][0] - got[0][0] > 2.6:
            return
        ex = self.edge[1]
        ya, yb = got[0][0], round(got[1][0] + 2 * STUB, 4)
        xj, xr = round(ex + 7 * STUB, 4), round(ex + 12 * STUB, 4)
        for (py, n, (r, rp, far)), y in zip(got, (ya, yb)):
            self.wire(n, (ex, py), (xj, py), (xj, y), (xr, y))
            tip = self.put(r, rp, (-1, 0), (xr, y))
            x = round(tip[0] + STUB, 4)
            self.wire(far, tip, (x, y))
            self.drawn.add(n.id)
            self.name(n, (round(xj + G, 4), y))
        self.wire(far, (x, ya), (x, yb))
        e = (round(x + STUB, 4), round(ya + STUB, 4))
        self.wire(far, (x, e[1]), e)
        self.drop(far, e, (1, 0))

    def rail_cap(self, x: float) -> None:
        """The capacitor of a supply the chip makes, at the pin that makes it."""
        for k in self.pins:
            n = next(n for n in self.sheet.nets if n.id == k)
            pin = self.one(n, 1)
            on = self.on(n)
            if pin is None or not n.rail or n.ground or n.low or len(on) != 1 \
                    or not passive_like(on[0][0]) or not _to_low(self.sheet, *on[0]):
                continue
            num = next(p.num for s, p in n.pins if s is self.chip)
            self.wire(n, (self.edge[1], pin[1]), (round(x + STUB, 4), pin[1]))
            self.hang(n, *on[0], x, pin[1], round(pin[1] + STUB, 4))
            self.drop(n, (round(x + STUB, 4), pin[1]), (1, 0))
            self.done.add((self.chip.key(), num))
            return


def _layout_monitor(sheet: Sheet, chip: Sym) -> _Monitor | None:
    """A chip with a cell filter of three or more rows, and what serves it, as
    one block; None if it has none."""
    if chip.mirror or chip.at[2] or len(chip.visible_pins()) < 16:
        return None
    chains = _cap_chains(sheet, chip)
    long = [c for c in chains if len(c) >= 4]
    if len(long) != 1:
        return None
    m = _Monitor(sheet, chip)
    if m.odd:
        return None

    def low(n):
        return max((t[2] for t in m.pins[n.id] if t[0] == -1), default=-1e9)
    line = long[0] if low(long[0][0]) > low(long[0][-1]) else long[0][::-1]
    m.b.place(chip, m.at)
    m.used.add(chip.key())
    if not m.ladder(line):
        return None
    left, right = m.edge[-1], m.edge[1]
    foot = max(t[2] for ts in m.pins.values() for t in ts)
    inner = m.tuck()
    xv = round(inner - 7 * STUB, 4)
    y = None
    for c in chains:
        if len(c) == 2 and y is None:
            y = m.sense(c, xv)
    m.supplies()
    m.pair_up()
    m.feet(-1, round(max(foot, y or foot) + 5 * STUB, 4), round(inner - 2 * STUB, 4))
    names = [text_w(n.name()) for n in sheet.nets if not n.rail and len(n.pins) == 1
             and m.one(n, 1) is not None]
    xr = snap_up(right + max(names, default=0.0) + 3 * STUB)
    m.feet(1, round(foot + 4 * STUB, 4), xr)
    m.rail_cap(round(xr + 5 * STUB, 4))
    m.b.keys = [n.id for n in sheet.nets if not n.rail and any(s in m.b.syms for s, _p in n.pins)]
    # a net that leaves the block by a name: its far ends are named there
    for n in sheet.nets:
        if n.id not in m.drawn and not n.rail and n.pins \
                and all(s.key() in m.used and s is not chip for s, _p in n.pins):
            m.drawn.add(n.id)
    return m


def _pin_named(s: Sym, rx: str) -> list[Pin]:
    """The part's pins whose whole name matches, dashes and case evened out."""
    return [p for p in s.visible_pins()
            if re.fullmatch(rx, p.name.replace("\u2013", "-").replace("\u2212", "-")
                            .replace("~", "").strip().upper())]


# what _Front.supplies titles, from the converter down
_FRONT_ROWS = re.compile(r"Converter \S+ supply|Supply capacitors|Ground link")
_HUMIDITY = re.compile(r"\bSHT[34]\d", re.I)          # parts that are humidity sensors


class _Front(_Monitor):
    """The front end of an instrument that measures very small currents: an
    amplifier with guard pins that turns the current into a voltage, a second
    one that follows a voltage, the relay that switches the guard, the test
    pieces on the summing node, and the converter both feed. Drawn as three
    rows: current in at the top, its guard under it, the voltage at the foot.

    `find` names every part by what it is wired to, and gives up unless all
    of it is there; nothing is placed until then."""

    def net(self, s: Sym, p: Pin) -> Net | None:
        return self.sheet.pin_net.get((s.key(), p.num))

    def twos(self, n: Net, kind: str = "RC") -> list:
        """(part, near pin, far net) of the two-pin R or C parts on a net."""
        got = [(s, p, _other(self.sheet, s, p)[1]) for s, p in n.pins
               if passive_like(s) and s.ref[:1].upper() in kind]
        return sorted(got, key=lambda t: _ref_key(t[0].ref))

    def big(self, n: Net, but=()) -> list:
        """(part, pin) of the other parts on a net."""
        return [(s, p) for s, p in n.pins if not passive_like(s) and s not in but]

    def amp(self, s: Sym) -> dict | None:
        """A guarded amplifier's pins: both inputs, the output, two guards."""
        pos, neg, out = (_pin_named(s, r) for r in (r"\+IN|IN\+", r"-IN|IN-", r"V?OUT"))
        grd = _pin_named(s, r"GRD|GUARD")
        if any(len(g) != 1 for g in (pos, neg, out)) or len(grd) != 2 or s.mirror or s.at[2]:
            return None
        nets = {k: self.net(s, g[0]) for k, g in (("pos", pos), ("neg", neg), ("out", out))}
        g = {self.net(s, p) for p in grd}
        if None in nets.values() or len(g) != 1 or None in g:
            return None
        side = [s.pin_out(p, self.at)[0] for p in (*pos, *neg, *out)]
        if side != [-1, 1, 1] or len({s.pin_out(p, self.at)[0] for p in grd}) != 2:
            return None
        return dict(nets, sym=s, guard=g.pop(), pins=dict(pos=pos[0], neg=neg[0], out=out[0]),
                    grd={s.pin_out(p, self.at)[0]: p for p in grd})

    def filt(self, out: Net):
        """An output's filter: (R, its pin, C, its pin, the filtered net, converter, pin)."""
        for r, p, far in self.twos(out, "R"):
            if far is None or far.rail:
                continue
            caps = [t for t in self.twos(far, "C") if t[2] is not None and t[2].ground]
            ics = self.big(far)
            if len(caps) == 1 and len(ics) == 1 and len(far.pins) == 3:
                return r, p, caps[0][0], caps[0][1], far, *ics[0]
        return None

    def jack(self, n: Net):
        """The connector whose signal comes in over one resistor: (R, its pin
        on the net, the outer net, connector, its pin)."""
        for r, p, far in self.twos(n, "R"):
            if far is None or far.rail or len(far.pins) != 2:
                continue
            j = self.big(far)
            if len(j) == 1 and _CONNECTOR.match(j[0][0].ref) \
                    and j[0][0].pin_out(j[0][1], self.at) == (1, 0):
                return r, p, far, *j[0]
        return None

    def tap(self, n: Net, but=()):
        """A divider that sets a net: from a one-pin net over a resistor, with
        a resistor to a rail and maybe a capacitor. (R in, its pin, outer
        net, [(part, pin) hung])."""
        two = [t for t in self.twos(n) if t[0] not in but]
        ins = [t for t in two if t[2] is not None and not t[2].rail and len(t[2].pins) == 1]
        low = [t for t in two if t[2] is not None and t[2].rail]
        if len(ins) != 1 or len(low) + 1 != len(two) or not low or len(low) > 2 \
                or not any(t[0].ref[:1].upper() == "R" for t in low):
            return None
        low.sort(key=lambda t: (t[0].ref[:1].upper() != "R", _ref_key(t[0].ref)))
        return ins[0][0], ins[0][1], ins[0][2], [(t[0], t[1]) for t in low]

    def relay(self, s: Sym, com: Net) -> dict | None:
        """A relay's first contact: its pins by role, if they stand on its
        right with the common on top."""
        c, nc, no = (_pin_named(s, r) for r in (r"COM1?", r"NC1?", r"NO1?"))
        if any(len(g) != 1 for g in (c, nc, no)) or self.net(s, c[0]) is not com \
                or s.mirror or s.at[2] or not s.ref.upper().startswith("K"):
            return None
        at = [_local_pin(s, g[0], self.at) for g in (c, nc, no)]
        if any(s.pin_out(g[0], self.at) != (1, 0) for g in (c, nc, no)) \
                or not at[0][1] < at[1][1] < at[2][1]:
            return None
        return dict(sym=s, com=c[0], nc=nc[0], no=no[0], nets=[self.net(s, g[0]) for g in (c, nc, no)])

    def find(self) -> dict | None:
        sheet = self.sheet
        a = self.amp(self.chip)
        others = [self.amp(s) for s in sheet.syms
                  if s is not self.chip and not s.is_power and len(s.visible_pins()) == 8]
        others = [o for o in others if o]
        if a is None or len(others) != 1 or not a["pos"].rail or a["neg"].rail:
            return None
        b, sm = others[0], a["neg"]
        if b["neg"] is not b["out"] or b["pos"].rail:
            return None
        fb = [t for t in self.twos(sm) if t[2] is a["out"]]
        fa, fv, ja, jv = self.filt(a["out"]), self.filt(b["out"]), self.jack(sm), self.jack(b["pos"])
        if not 1 <= len(fb) <= 2 or None in (fa, fv, ja, jv) or fa[5] is not fv[5] \
                or len(a["out"].pins) != 2 + len(fb) or len(b["out"].pins) != 3:
            return None
        conv = fa[5]
        pa, pv = (_local_pin(conv, f[6], self.at) for f in (fa, fv))
        # as its library draws it, or turned by an earlier run
        if conv.mirror not in (None, "y") or conv.at[2] or not pa[1] < pv[1] \
                or any(conv.pin_out(f[6], self.at) != (-1 if conv.mirror else 1, 0)
                       for f in (fa, fv)):
            return None
        # the voltage's wire climbs past every pin under its own
        if any(self.net(conv, q) is not None and _local_pin(conv, q, self.at)[1] > pv[1]
               and conv.pin_out(q, self.at) == conv.pin_out(fv[6], self.at)
               for q in conv.visible_pins()):
            return None
        # the calibration current: a big resistor off a small divider
        cal = [t for t in self.twos(sm, "R") if t not in fb and t[0] is not ja[0]]
        if len(cal) != 1 or cal[0][2] is None or cal[0][2].rail:
            return None
        calt = self.tap(cal[0][2], (cal[0][0],))
        # the test pieces: a plain one, and one with a guard ring
        cps = [(s, p) for s, p in self.big(sm, (a["sym"],))]
        if calt is None or len(cps) != 2 or len(sm.pins) != 5 + len(fb):
            return None
        cps.sort(key=lambda t: len(t[0].visible_pins()))
        out = []
        for (s, p), k in zip(cps, (2, 3)):
            vis = sorted(s.visible_pins(), key=lambda q: _local_pin(s, q, self.at)[1])
            if len(vis) != k or vis[0] is not p or s.mirror or s.at[2] \
                    or any(s.pin_out(q, self.at) != (-1, 0) for q in vis):
                return None
            out.append((s, vis, [self.net(s, q) for q in vis]))
        plain, ring = out
        ut = self.tap(plain[2][1])
        if ut is None or len(plain[2][1].pins) != 2 + len(ut[3]):
            return None
        ks = [self.relay(s, ring[2][1]) for s, _p in self.big(ring[2][1], (ring[0],))]
        if len(ks) != 1 or ks[0] is None or ks[0]["nets"][1] is not a["guard"] \
                or ks[0]["nets"][2] is not ring[2][2] or len(ring[2][1].pins) != 2:
            return None
        gt = self.tap(ring[2][2])
        gr = [t for t in self.twos(a["guard"], "R")]
        if gt is None or len(ring[2][2].pins) != 3 + len(gt[3]) or len(gr) != 1 \
                or len(a["guard"].pins) != 4 or len(b["guard"].pins) != 2 or gr[0][2] is None \
                or {s for s, _p in gr[0][2].pins} != {gr[0][0], conv}:
            return None
        # what zeroes the voltage input
        zs = [(s, p) for s, p in self.big(b["pos"], (b["sym"],))]
        caps = [t for t in self.twos(b["pos"], "C") if t[2] is not None and t[2].ground]
        if len(zs) != 1 or len(caps) != 1 or len(b["pos"].pins) != 4:
            return None
        com = _pin_named(zs[0][0], r"COM1?")
        z = self.relay(zs[0][0], self.net(zs[0][0], com[0])) if len(com) == 1 else None
        zt = self.tap(z["nets"][0]) if z and z["nets"][0] is not None else None
        if zt is None or z["nets"][2] is not b["pos"] or z["nets"][1] is not None \
                or len(z["nets"][0].pins) != 2 + len(zt[3]):
            return None
        return dict(a=a, b=b, sm=sm, fb=fb, fa=fa, fv=fv, ja=ja, jv=jv, conv=conv, cal=cal[0],
                    calt=calt, plain=plain, ring=ring, ut=ut, k=ks[0], gt=gt, gr=gr[0], z=z, zt=zt,
                    cin=caps[0])

    # -- drawing
    def set(self, s: Sym, pin: Pin, tip) -> dict:
        """Place a part unturned with `pin` at tip; where all its pins are."""
        lx, ly = _local_pin(s, pin, self.at)
        at = (round(tip[0] - lx, 4), round(tip[1] - ly, 4), 0.0)
        self.b.place(s, at)
        self.used.add(s.key())
        return {p.num: _local_pin(s, p, at) for p in s.visible_pins()}

    def feed(self, tap, n: Net, x: float, y: float, gap: float) -> None:
        """A divider on a row: what hangs from it, the last at x, then the
        resistor its name comes in by, on the left."""
        r, p, outer, low = tap
        for s, q in reversed(low):
            self.hang(n, s, q, x, y, y + STUB)
            x -= gap
        x = x + gap - 2 * STUB
        end = self.put(r, p, (1, 0), (x, y))
        self.wire(n, (x, y), (x + 2 * STUB + gap * (len(low) - 1), y))
        self.port(outer, end, -1)
        self.drawn |= {n.id, outer.id}

    def out_row(self, f, n: Net, x: float, y: float) -> tuple:
        """An output's filter to the right of x; where the filtered net goes on."""
        r, p, c, q, far = f[:5]
        t = (x + 2 * STUB, y)
        self.wire(n, (x, y), t)
        end = self.put(r, p, (-1, 0), t)
        xc = round(end[0] + 2 * STUB, 4)
        self.wire(far, end, (xc, y))
        self.hang(far, c, q, xc, y, y + STUB)
        self.drawn |= {n.id, far.id}
        return xc, y

    def draw(self, f: dict) -> None:
        S = STUB
        a, b, sm, chip = f["a"], f["b"], f["sm"], self.chip
        P = self.set(chip, a["pins"]["pos"], _local_pin(chip, a["pins"]["pos"], self.at))
        neg, out = P[a["pins"]["neg"].num], P[a["pins"]["out"].num]
        gl, gr = P[a["grd"][-1].num], P[a["grd"][1].num]
        y0 = round(neg[1] - 5 * S, 4)                 # the summing node's row
        # feedback, over the output
        xs = round(neg[0] + 3 * S, 4)
        xo = xs
        for i, (s, p, _n) in enumerate(f["fb"]):
            y = round(y0 - 3 * S * i, 4)
            t = (round(xs + S, 4), y)
            self.wire(sm, (xs, y0), (xs, y), t)
            end = self.put(s, p, (-1, 0), t)
            xo = round(end[0] + S, 4)
            self.wire(a["out"], end, (xo, y))
        top = round(y0 - 3 * S * (len(f["fb"]) - 1), 4)
        self.wire(sm, neg, (xs, neg[1]), (xs, y0))
        self.wire(a["out"], (xo, top), (xo, y0), (xo, out[1]))
        self.wire(a["out"], out, (xo, out[1]))
        self.name(a["out"], (out[0] + S, out[1]))
        x, y = self.out_row(f["fa"], a["out"], xo, out[1])
        # the converter, its inputs turned to face the amplifiers
        conv = f["conv"]
        conv.mirror = "y"
        words = [text_w(n.name()) for q in conv.visible_pins()
                 if conv.pin_out(q, self.at)[0] < 0 and (n := self.net(conv, q)) is not None]
        xa = snap_up(x + 5 * S + max(words, default=0.0) + 2 * S)
        C = self.set(conv, f["fa"][6], (xa, y))
        self.wire(f["fa"][4], (x, y), (xa, y))
        self.name(f["fa"][4], (x + S, y))
        # the guard's row
        g = a["guard"]
        xg = round(gl[0] - 7 * S, 4)
        ring, rp, rn = f["ring"]
        xr = round(xg - 2 * S - ring.body_box(self.at)[2]
                   + _local_pin(ring, rp[0], self.at)[0], 4)
        x2 = round(xr - S, 4)
        plain, pp, pn = f["plain"]
        xp = round(x2 - 2 * S - plain.body_box(self.at)[2]
                   + _local_pin(plain, pp[0], self.at)[0], 4)
        x1 = round(xp - S, 4)
        yp = round(y0 + 7 * S, 4)
        T = self.set(plain, pp[0], (xp, yp))
        self.wire(sm, (x1, y0), (x1, yp), (xp, yp))
        yu = T[pp[1].num][1]
        xt = round(x1 - 6 * S, 4)
        self.feed(f["ut"], pn[1], xt, yu, 5 * S)
        self.wire(pn[1], (xt, yu), (x1, yu), (xp, yu))
        if pn[1].hiers or pn[1].globals:
            self.wire(pn[1], (x1, yu), (x1, yu + 4 * S), (x1 + S, yu + 4 * S))
            self.drop(pn[1], (x1 + S, yu + 4 * S), (1, 0))
        k = f["k"]
        kl = {n: _local_pin(k["sym"], k[n], self.at) for n in ("com", "nc", "no")}
        yc = round(yu + 7 * S + 6 * S + kl["com"][1] - k["sym"].body_box(self.at)[1], 4)
        K = {}
        xb = x2
        xn = round(xb - 2 * S, 4)
        xd = round(xn - 2 * S, 4)
        kr = round(xd - 6 * S, 4)
        # two steps under the ring, so its three wires climb as a stair
        yk1 = round(yc + 2 * S, 4)
        K = self.set(k["sym"], k["com"], (kr, yk1))
        G = self.set(ring, rp[1], (xr, yc))
        rin, rg, rb = (G[q.num] for q in rp)
        self.wire(sm, (x2, y0), (x2, rin[1]), rin)
        self.wire(rn[1], K[k["com"].num], (xb - S, yk1), (xb - S, yc), rg)
        self.name(rn[1], (kr + S, yk1))
        self.drawn |= {rn[1].id, sm.id}
        no, nc = K[k["no"].num], K[k["nc"].num]
        self.wire(rn[2], no, (xd, no[1]), (xb, no[1]), (xb, rb[1]), rb)
        foot = K[max(K, key=lambda n: K[n][1])][1]
        yd = round(foot + 5 * S, 4)
        self.wire(rn[2], (xd, no[1]), (xd, yd))
        self.feed(f["gt"], rn[2], xd, yd, 5 * S)
        if rn[2].hiers or rn[2].globals:
            self.wire(rn[2], (xd, yd), (xd + 4 * S, yd))
            self.drop(rn[2], (xd + 4 * S, yd), (1, 0))
        yg = round(no[1] + 3 * S, 4)
        self.wire(g, nc, (xn, nc[1]), (xn, yg), (xg, yg), (xg, gl[1]), gl)
        self.wire(g, gr, (gr[0] + S, gr[1]))
        self.drop(g, (gr[0] + S, gr[1]), (1, 0))
        self.name(g, (xn + S, yg))
        past = self.apart(conv, C)
        r, p, far = f["gr"]
        reads = [q for q in conv.visible_pins() if self.net(conv, q) is far]
        if len(reads) == 1 and conv.pin_out(reads[0], self.at) == (1, 0):
            self.read_guard(conv, C, reads[0], f["gr"], g, past)
        else:
            end = self.put(r, p, (-1, 0), (xg + 2 * S, yg))
            self.wire(g, (xg, yg), (xg + 2 * S, yg))
            self.port(far, end, 1)
            for q in reads:                  # and its name at the converter
                d = conv.pin_out(q, self.at)
                e = (round(C[q.num][0] + d[0] * S, 4), C[q.num][1])
                self.wire(far, C[q.num], e)
                self.drop(far, e, d)
        self.drawn |= {g.id, far.id}
        # current in, and the calibration over it
        xq = round(x1 - 3 * S, 4)
        r, p, far, j, jp = f["ja"]
        t = (round(xq - 2 * S, 4), y0)
        end = self.put(r, p, (1, 0), t)
        self.wire(sm, t, (xq, y0), (x1, y0), (x2, y0), (xs, y0))
        self.name(sm, (x1 + S, y0))
        xj = round(end[0] - 5 * S, 4)
        self.set(j, jp, (xj, y0))
        self.wire(far, (xj, y0), end)
        self.name(far, (xj, y0))
        yk = round(y0 - 10 * S, 4)
        r, p, far2 = f["cal"]
        end = self.put(r, p, (1, 0), (xq, yk))
        self.wire(sm, (xq, yk), (xq, y0))
        xe = round(end[0] - 4 * S, 4)
        self.feed(f["calt"], far2, xe, yk, 5 * S)
        self.wire(far2, (xe, yk), end)
        self.name(far2, (xe + S, yk))
        self.drawn |= {far.id, far2.id, a["out"].id}
        # the voltage's row
        z, zs = f["z"], f["z"]["sym"]
        zb = zs.body_box(self.at)
        zc = _local_pin(zs, z["com"], self.at)
        vin = b["pos"]
        yz = round(yd + 13 * S + zc[1] - zb[1], 4)      # its common contact
        xv = round(gl[0] - 8 * S, 4)
        zr = round(xv - 6 * S, 4)
        Z = self.set(zs, z["com"], (zr, yz))
        y1 = snap_up(yz - zc[1] + zb[3] + 4 * S)
        y1 = round(y0 + round((y1 - y0) / S) * S, 4)
        p = b["pins"]["pos"]
        B = self.set(b["sym"], p, (P[a["pins"]["pos"].num][0], y1))
        zo = Z[z["no"].num]
        self.wire(vin, zo, (xv, zo[1]), (xv, y1))
        r, p2, outer, low = f["zt"]
        n = z["nets"][0]
        xh = round(xv + 2 * S, 4)
        self.wire(n, Z[z["com"].num], (xh, yz))
        for s, q in low:
            self.hang(n, s, q, xh, yz, yz + S)
            xh = round(xh + 5 * S, 4)
        xh = round(xh - 3 * S, 4)
        end = self.put(r, p2, (-1, 0), (xh, yz))
        self.wire(n, (xv + 2 * S, yz), (xh, yz))
        self.name(n, (zr + S, yz))
        self.port(outer, end, 1)
        self.drawn |= {n.id, outer.id}
        s, q, _g = f["cin"]
        xc = round(xv - 5 * S, 4)
        self.hang(vin, s, q, xc, y1, y1 + S)
        r, p2, far, j, jp = f["jv"]
        end = self.put(r, p2, (1, 0), (xc - 2 * S, y1))
        self.wire(vin, (xc - 2 * S, y1), (xc, y1), (xv, y1), B[p.num])
        self.name(vin, (xv + S, y1))
        xj = round(min(end[0] - 5 * S, zr + zb[0] - zc[0] - 6 * S), 4)
        self.set(j, jp, (xj, y1))
        self.wire(far, (xj, y1), end)
        self.name(far, (xj, y1))
        self.drawn |= {vin.id, far.id}
        # the follower: its output wired back to its input, round the guard's name
        neg, out = B[b["pins"]["neg"].num], B[b["pins"]["out"].num]
        self.wire(b["out"], out, (xo, out[1]))
        self.wire(b["out"], neg, (xo, neg[1]), (xo, out[1]))
        self.name(b["out"], (out[0] + S, out[1]))
        for d in (-1, 1):
            at = B[b["grd"][d].num]
            e = (round(at[0] + d * S, 4), at[1])
            self.wire(b["guard"], at, e)
            self.drop(b["guard"], e, (d, 0))
        self.drawn.add(b["guard"].id)
        x, y = self.out_row(f["fv"], b["out"], xo, out[1])
        e = C[f["fv"][6].num]
        xu = round(xa - S, 4)
        self.wire(f["fv"][4], (x, y), (xu, y), (xu, e[1]), e)
        self.name(f["fv"][4], (x + S, y))
        self.groups += [
            ("Current input", [f["ja"][3], f["ja"][0]]),
            ("Calibration current", [f["cal"][0], f["calt"][0], *(s for s, _ in f["calt"][3])]),
            ("Current to voltage", [chip, *(t[0] for t in f["fb"]), f["fa"][0], f["fa"][2]]),
            # each test piece apart from what biases it: one title for both
            # stood over the bias parts, and the guarded piece had none
            ("Leak test", [plain]),
            ("Leak test bias", [f["ut"][0], *(s for s, _ in f["ut"][3])]),
            ("Guard test", [ring]),
            ("Guard switch", [k["sym"]]),
            ("Guard test bias", [f["gt"][0], *(s for s, _ in f["gt"][3])]),
            ("Guard reading", [f["gr"][0]]),
            ("Voltage input", [f["jv"][3], f["jv"][0], f["cin"][0]]),
            ("Input zero check", [zs, f["zt"][0], *(s for s, _ in f["zt"][3])]),
            ("Voltage buffer", [b["sym"], f["fv"][0], f["fv"][2]]),
            ("Converter", [conv, *self.pull_up(conv, C)]),
        ]
        self.own_cap(conv, C)
        # clear of the buffer's wire, which climbs a stub left of the pins: the
        # ground link's name stood against it
        self.supplies(conv, round(xa + 2 * S, 4),
                      round(max(e[1] for e in C.values()) + 9 * S, 4))

    def read_guard(self, conv: Sym, tips: dict, q: Pin, gr: tuple, guard: Net,
                   past: float) -> None:
        """The resistor the guard is read through, on the row of the converter
        pin that reads it, past the names of the other pins there. By the
        amplifier electrometer's R211 was joined to the converter by name
        alone, the width of the page away."""
        r, _p, far = gr
        x0, y = tips[q.num]
        names = [text_w(n.name()) for o in conv.visible_pins()
                 if o is not q and conv.pin_out(o, self.at) == (1, 0)
                 and (n := self.net(conv, o)) is not None]
        x = round(x0 + math.ceil((max(names, default=0.0) + 4 * STUB) / STUB) * STUB, 4)
        x = max(x, round(x0 + math.ceil((past - x0) / STUB + 2) * STUB, 4))
        near = next(k for k in r.visible_pins() if self.net(r, k) is far)
        end = self.put(r, near, (-1, 0), (x, y))
        self.wire(far, (x0, y), (x, y))
        self.name(far, (round(x0 + STUB, 4), y))
        self.port(guard, end, 1)

    def apart(self, conv: Sym, tips: dict) -> float:
        """A ground that ends on a name, on the row next to a supply's symbol:
        the name goes out past the symbol, which is wider than a row is high.
        electrometer's GND_S read as part of the -2V5A over it. How far out
        the names carried so reach; the converter's edge if there are none."""
        side = [(q, n) for q in conv.visible_pins() if conv.pin_out(q, self.at) == (1, 0)
                and (n := self.net(conv, q)) is not None and n.rail]
        signs = [tips[q.num][1] for q, n in side if _first_name(n)[0] == "power"]
        out = conv.body_box(self.at)[2]
        for q, n in side:
            x0, y = tips[q.num]
            if _first_name(n)[0] == "power" or all(abs(y - at) >= 2 * STUB for at in signs):
                continue
            # the symbol stands a stub out, as long as `drop` makes room for
            e = (round(x0 + math.ceil((STUB + 13.97) / STUB) * STUB, 4), y)
            self.wire(n, (x0, y), e)
            self.drop(n, e, (1, 0))
            self.done.add((conv.key(), q.num))
            out = max(out, e[0] + text_w(n.name()))
        return out

    def own_cap(self, conv: Sym, tips: dict) -> None:
        """The converter's own capacitor off a supply it shares, wired to that
        supply's pin on the side the signals come in: the wire goes out past
        the names there and up, and the capacitor hangs from its top, over the
        signal's row. Where it does not fit so, `supplies` stands it below."""
        S = STUB
        mine = [(n, c) for (n, c), s in self.shared(conv).items() if s is conv]
        if len(mine) != 1:
            return
        rail = next(n for n in self.sheet.nets if n.id == mine[0][0])
        cap = next(s for s in self.sheet.syms if s.key() == mine[0][1])
        side = [(q, n) for q in conv.visible_pins() if conv.pin_out(q, self.at) == (-1, 0)
                and (n := self.net(conv, q)) is not None]
        pins = [q for q, n in side if n is rail]
        if len(pins) != 1 or rail.low or cap.key() in self.used:
            return
        x0, y = tips[pins[0].num]
        words = [text_w(n.name()) for q, n in side if tips[q.num][1] < y]
        x = round(x0 - math.ceil((max(words, default=0.0) + 3 * S) / S) * S, 4)
        top = round(y - 6 * S, 4)
        self.wire(rail, (x0, y), (x, y), (x, top))
        self.hang(rail, cap, next(k for k in cap.visible_pins() if self.net(cap, k) is rail),
                  round(x - 4 * S, 4), top, top)
        self.wire(rail, (x, top), (round(x - 4 * S, 4), top))
        self.wire(rail, (x, top), (x, round(top - S, 4)))
        self.drop(rail, (x, round(top - S, 4)), (0, -1))
        self.done.add((conv.key(), pins[0].num))
        self.groups.append((f"Converter {conv.ref} supply", [cap]))

    def pull_up(self, conv: Sym, tips: dict) -> list:
        """The one resistor that holds a converter pin at a supply, stood up
        from that pin's own wire, past the names of the pins over it.
        electrometer's R213 stood in the sensor's column, a page away from the
        chip select it holds. Two would cross each other's wires: left alone."""
        side = [q for q in conv.visible_pins() if conv.pin_out(q, self.at) == (1, 0)]
        box = conv.body_box(conv.new_at)
        self.pull, self.over = box[2], box[1]      # what stands over it keeps clear of these
        got = []
        for q in side:
            n = self.net(conv, q)
            if n is None or n.rail or len(n.pins) != 2 or n.id in self.drawn:
                continue
            got += [(q, n, s, p, up) for s, p, up in self.twos(n, "R")
                    if s.key() not in self.used and up is not None
                    and up.rail and not (up.ground or up.low)]
        if len(got) != 1:
            return []
        q, n, s, p, up = got[0]
        x0, y = tips[q.num]
        over = [text_w(m.name()) for o in side if tips[o.num][1] < y
                and (m := self.net(conv, o)) is not None]
        x = snap_up(x0 + max(over, default=0.0) + 4 * STUB)
        x = round(x0 + math.ceil((x - x0) / STUB) * STUB, 4)
        top = self.put(s, p, (0, 1), (x, round(y - STUB, 4)))
        self.pull = x
        self.wire(n, (x, y), (x, round(y - STUB, 4)))
        e = (top[0], round(top[1] - STUB, 4))
        self.wire(up, top, e)
        self.drop(up, e, (0, -1))
        end = (round(x + 2 * STUB, 4), y)
        self.wire(n, (x0, y), (x, y), end)
        self.drop(n, end, (1, 0))
        self.drawn.add(n.id)
        return [s]

    def shared(self, conv: Sym) -> dict:
        """The capacitor of each chip on a supply the converter shares with
        chips outside the front end, {(net, capacitor): chip}: only when there
        is one alike for each, given out in the order they are numbered."""
        got = {}
        for n in {m.id: m for q in conv.visible_pins()
                  if (m := self.net(conv, q)) is not None and m.rail and not m.ground}.values():
            chips = {s.key(): s for s, _p in n.pins if not passive_like(s) and not s.is_power}
            if len(chips) < 2 or any(k in self.used and s is not conv for k, s in chips.items()):
                continue
            caps = [t[0] for t in self.twos(n, "C") if t[2] is not None and t[2].ground]
            if len(caps) == len(chips) and len({c.value for c in caps}) == 1:
                order = sorted(chips.values(), key=lambda s: _ref_key(s.ref))
                got |= {(n.id, c.key()): s for c, s in zip(caps, order)}
        return got

    def supplies(self, conv: Sym, x: float, y: float) -> None:
        """Under the converter, its own capacitor off a supply it shares, by a
        title of its own: among the amplifiers' rows electrometer's C222 did
        not say which chip it serves. Then a row for each supply that only the
        front end uses, and the 0 ohm link between the converter's ground and
        the board's. Left to the packing, electrometer's -2V5A row stood
        across the page from what it serves, and the link alone beside it."""
        sheet = self.sheet
        ours = set(self.used)
        fed = {n.id for n in sheet.nets if n.rail
               and any(s.key() in ours and not passive_like(s) for s, _p in n.pins)
               and all(s.key() in ours or s.is_power or passive_like(s) for s, _p in n.pins)}
        read = {n.id for q in conv.visible_pins() if (n := self.net(conv, q)) is not None}
        shared = self.shared(conv)
        rows: dict = defaultdict(list)
        own: dict = defaultdict(list)
        links = []
        for s in sorted((s for s in sheet.syms if passive_like(s) and not s.is_power
                         and s.key() not in ours), key=lambda s: _ref_key(s.ref)):
            p, q = s.visible_pins()
            n, m = self.net(s, p), self.net(s, q)
            if n is None or m is None or n is m or not (n.rail and m.rail):
                continue
            if n.ground and m.ground:
                if read & {n.id, m.id} and s.value.upper() in ("0", "0R", "0Ω"):
                    # the board's ground, the one with more on it, at the bottom
                    links.append((s, p, q, n, m) if len(n.pins) <= len(m.pins) else (s, q, p, m, n))
            elif s.ref[:1].upper() == "C" and n.ground != m.ground:
                if n.ground:
                    p, q, n, m = q, p, m, n
                mine = shared.get((n.id, s.key())) is conv
                if n.id in fed or mine:    # the lower of the two at the bottom
                    (own if mine else rows)[n.low, n.name(), m.id].append(
                        (s, q, p, m, n) if n.low else (s, p, q, n, m))
        first, caps = ([d[k] for k in sorted(d)] for d in (own, rows))
        for row in first + caps + [[t] for t in links]:
            _lay_bank(self.b, [t[:3] for t in row], *row[0][3:], x, y)
            self.used |= {t[0].key() for t in row}
            y = snap_up(max(_local_pin(s, q, s.new_at)[1] for s, _p, q, *_ in row) + 8 * STUB)
        for name, got in zip((f"Converter {conv.ref} supply", "Supply capacitors", "Ground link"),
                             (first, caps, [links])):
            if any(got):
                self.groups.append((name, [t[0] for row in got for t in row]))
        for (n, c), s in shared.items():
            if s is not conv and _HUMIDITY.search(s.value):
                cap = next(t for t in sheet.syms if t.key() == c)
                self.sensor(conv, s, cap, next(m for m in sheet.nets if m.id == n))
                self.groups.append(("Humidity sensor", [s, cap]))

    def sensor(self, conv: Sym, s: Sym, cap: Sym, rail: Net) -> None:
        """A small sensor over the converter with its capacitor wired across
        its two supply pins, the supply's row on top: by names alone nothing
        said electrometer's C223 is U204's. Only where those two pins stand
        next to each other on the right and nothing else there is wired; else
        it is left to the packing."""
        S = STUB
        wired = [(q, n) for q in s.visible_pins() if (n := self.net(s, q)) is not None]
        ups = [q for q, n in wired if n is rail]
        low = [(q, n) for q, n in wired if n.ground]
        rest = [q for q, n in wired if n is not rail and not n.ground]
        top = next(q for q in cap.visible_pins() if self.net(cap, q) is rail)
        gnd = _other(self.sheet, cap, top)[1]
        was = s.mirror
        for s.mirror in (None, "x"):       # the supply over the ground
            if len(ups) == len(low) == 1 and low[0][1] is gnd \
                    and all(s.pin_out(q, self.at) == (1, 0) for q in (ups[0], low[0][0])) \
                    and all(s.pin_out(q, self.at) == (-1, 0) for q in rest):
                a, b = (_local_pin(s, q, self.at) for q in (ups[0], low[0][0]))
                if a[0] == b[0] and round(b[1] - a[1], 4) == S:
                    break
        else:
            s.mirror = was
            return
        # its feet clear of the converter, its capacitor short of the pull-up,
        # on the grid: an outline need not be, and the wires are
        x = round(-snap_up(6 * S - self.pull), 4)
        y = round(-snap_up(4 * S + _span(cap) - self.over), 4)
        x0 = round(x - 5 * S, 4)
        tips = self.set(s, ups[0], (x0, y))
        self.done |= {(s.key(), ups[0].num), (s.key(), low[0][0].num)}
        end = self.put(cap, top, (0, -1), (x, y))
        self.wire(rail, (x0, y), (x, y))
        self.wire(rail, (x, y), (x, round(y - S, 4)))
        self.drop(rail, (x, round(y - S, 4)), (0, -1))
        xg = round(x0 + 2 * S, 4)
        self.wire(gnd, tips[low[0][0].num], (xg, tips[low[0][0].num][1]), (xg, end[1]), end)
        self.wire(gnd, (xg, end[1]), (xg, round(end[1] + S, 4)))
        self.drop(gnd, (xg, round(end[1] + S, 4)), (0, 1))


def _layout_front(sheet: Sheet, chip: Sym) -> _Front | None:
    """A guarded current input and its voltage channel as one block; None if
    any part of the shape is missing."""
    if chip.mirror or chip.at[2] or len(chip.visible_pins()) != 8:
        return None
    m = _Front(sheet, chip)
    f = None if m.odd else m.find()
    if f is None:
        return None
    m.draw(f)
    m.b.keys = [n.id for n in sheet.nets if not n.rail and any(s in m.b.syms for s, _p in n.pins)]
    return m


_SW_PIN = re.compile(r"^(SW|LX|PH|PHASE|VSW)\d*$", re.I)
_BOOT_PIN = re.compile(r"^(C?BO?O?ST|BOOT|BS|CB|VBST|C?BOOT\d?)$", re.I)


class _Power(_Front):
    """A step-down converter's main power path as one wired line, left to
    right: the input connector, what the current runs through (a fuse, a pass
    transistor), the converter, its inductor, the output connector. What
    decouples or divides a net of that line hangs under it where it is, and
    the bootstrap capacitor stands over the chip.

    `find` gives up unless the line is whole and every signal pin of the chip
    has a shape known here; nothing is placed until then."""

    GAP = 4 * STUB

    # -- finding
    def lone(self, n: Net) -> list:
        """The one-pin parts (test points) on a net."""
        return [(s, p) for s, p in n.pins if len(s.visible_pins()) == 1]

    def legs(self, n: Net, but=()) -> list:
        """Two-pin parts from a net to the low rail, each alone or with one more
        in series: [[(part, upper pin, its net)], ...]."""
        out = []
        for s, p in n.pins:
            if s in but or not passive_like(s):
                continue
            q, far = _other(self.sheet, s, p)
            if far is None or far is n:
                continue
            if far.ground or far.low:
                out.append([(s, p, n)])
            elif not far.rail and len(far.pins) == 2:
                t, tp = next(((a, b) for a, b in far.pins if a is not s), (None, None))
                if t is not None and passive_like(t) and _to_low(self.sheet, t, tp):
                    out.append([(s, p, n), (t, tp, far)])
        return sorted(out, key=lambda c: _ref_key(c[0][0].ref))

    def whole(self, n: Net, parts) -> bool:
        """Nothing is on the net but these parts and test points."""
        return all(s in parts or len(s.visible_pins()) == 1 for s, _p in n.pins)

    def hung(self, n: Net, but=()) -> list:
        """What a net of the line carries here: the legs that serve its own parts.
        A lamp on a rail is no part of the path; it stays with the others' own."""
        owners = {s.key(): s for s in self.sheet.syms
                  if not s.is_power and not passive_like(s) and len(s.visible_pins()) > 1}
        mine = {s.key() for s in self.line}
        got = []
        for leg in self.legs(n, but):
            if n.rail and len(leg) > 1 and any(s.ref[:1].upper() == "D" for s, _p, _n in leg):
                continue
            own = _bank_owner(self.sheet, leg[0][0], n, owners) if n.rail else None
            if own is None or own.key() in mine:
                got.append(leg)
        return got

    def through(self, n: Net, seen: tuple) -> list | None:
        """The parts the current runs through from a connector to this net:
        [(part, pins on the far side, pins on this side)], the connector first."""
        for s, p in sorted(n.pins, key=lambda t: _ref_key(t[0].ref)):
            if _CONNECTOR.match(s.ref) and s not in seen and len(s.visible_pins()) == 2 \
                    and not s.mirror and s.pin_out(p, self.at)[0] and _to_low(self.sheet, s, p):
                return [(s, [], [p])]
        for s, p in sorted(n.pins, key=lambda t: _ref_key(t[0].ref)):
            if s in seen or s is self.chip:
                continue
            roles = q_pins(s)
            if roles is not None:
                ends = [roles["drn"], roles["src"]]
                near = next((e for e in ends if p in e), None)
                if near is None:
                    continue
                far = ends[1 - ends.index(near)]
                nets = [{(self.net(s, q) or n).id for q in e} for e in (near, far)]
                m = self.net(s, far[0])
                if nets[0] != {n.id} or len(nets[1]) != 1 or m is None:
                    continue
            elif passive_like(s) and s.ref[:1].upper() in "FLDR":
                q, m = _other(self.sheet, s, p)
                near, far = [p], [q]
            else:
                continue
            if m is None or m is n or m.ground or m.low:
                continue
            back = self.through(m, (*seen, s))
            if back is not None:
                return [*back, (s, far, near)]
        return None

    def gate(self, q: Sym) -> dict | None:
        """What holds a pass transistor's gate: parts up to its output side, legs down."""
        pin = q_pins(q)["ctl"][0]
        g = self.net(q, pin)
        if g is None or g.rail:
            return None
        _s, _far, near = next(t for t in self.path if t[0] is q)
        out = self.net(q, near[0])
        ups = [(s, _other(self.sheet, s, p)[0], p) for s, p in g.pins
               if passive_like(s) and _other(self.sheet, s, p)[1] is out]
        legs = self.legs(g)
        parts = {q, *(u[0] for u in ups), *(leg[0][0] for leg in legs)}
        if not ups or not legs or not self.whole(g, parts):
            return None
        return {"net": g, "pin": pin, "ups": ups, "legs": legs}

    def find(self) -> dict | None:
        chip, sheet = self.chip, self.sheet
        pins = [(p, self.net(chip, p)) for p in chip.visible_pins()]
        sw = [(p, n) for p, n in pins if _SW_PIN.match(p.name.strip()) and n is not None]
        if not sw or len({n.id for _p, n in sw}) != 1 or sw[0][1].rail:
            return None
        n_sw = sw[0][1]
        coil = [(s, p, *_other(sheet, s, p)) for s, p in n_sw.pins
                if passive_like(s) and s.ref.upper().startswith("L")]
        if len(coil) != 1 or coil[0][3] is None or not coil[0][3].rail or coil[0][3].low:
            return None
        n_out = coil[0][3]
        dest = [(s, p) for s, p in n_out.pins if _CONNECTOR.match(s.ref)
                and len(s.visible_pins()) == 2 and not s.mirror and not s.at[2]
                and s.pin_out(p, self.at)[0] and _to_low(sheet, s, p)]
        vin = [(p, n) for p, n in pins if n is not None and n.rail and not n.low
               and not n.ground and n is not n_out and chip.pin_out(p, self.at) == (-1, 0)]
        if len(dest) != 1 or not vin or len({n.id for _p, n in vin}) != 1:
            return None
        n_in = vin[0][1]
        self.path = self.through(n_in, (dest[0][0],))
        if self.path is None or len(self.path) < 2:
            return None
        self.line = [chip, dest[0][0], *(t[0] for t in self.path)]
        gates = {}
        for s, _far, _near in self.path:
            if q_pins(s) is not None:
                gates[s.key()] = self.gate(s)
                if gates[s.key()] is None:
                    return None
        at = {p.num: _local_pin(chip, p, self.at) for p in chip.visible_pins()}
        y_in = min(at[p.num][1] for p, _n in vin)
        y_sw = min(at[p.num][1] for p, _n in sw)
        if len(sw) > 1 or any(chip.pin_out(p, self.at) != (1, 0) for p, _n in sw):
            return None
        boot, sides, known = None, {-1: [], 1: []}, {coil[0][0]}
        for p, n in pins:
            if n is None or n.rail or n is n_sw:
                continue
            d = chip.pin_out(p, self.at)
            if d[1]:
                return None
            y = at[p.num][1]
            tie = [(s, q) for s, q in n.pins if passive_like(s) and s.ref.upper().startswith("C")
                   and _other(sheet, s, q)[1] is n_sw]
            if _BOOT_PIN.match(p.name.strip()):
                if boot or len(tie) != 1 or not self.whole(n, {chip, tie[0][0]}) \
                        or d != (-1, 0) or y >= y_in:
                    return None
                boot = (p, n, *tie[0])
                known.add(tie[0][0])
                continue
            rail = n_in if d[0] < 0 else n_out
            ups = [(s, _other(sheet, s, q)[0], q) for s, q in n.pins
                   if passive_like(s) and _other(sheet, s, q)[1] is rail]
            legs = self.legs(n)
            if y <= (y_in if d[0] < 0 else y_sw) or not legs or len(ups) > 1 \
                    or (ups and any(len(leg) > 1 for leg in legs)) \
                    or not self.whole(n, {chip, *(u[0] for u in ups), *(g[0][0] for g in legs)}):
                return None
            sides[d[0]].append({"pin": p, "net": n, "y": y, "ups": ups, "legs": legs})
        if any(sum(bool(e["ups"]) for e in sides[k]) > 1 for k in sides):
            return None
        damp = self.legs(n_sw)
        known |= {leg[0][0] for leg in damp}
        if not self.whole(n_sw, {chip, *known}):
            return None
        return {"sw": (sw[0][0], n_sw), "coil": coil[0], "out": n_out, "dest": dest[0],
                "vin": min(vin, key=lambda t: at[t[0].num][1])[0], "in": n_in, "boot": boot,
                "sides": sides, "gates": gates, "damp": damp}

    # -- drawing
    def wide(self, s: Sym) -> float:
        """The room a standing part's own text needs on its right."""
        return snap_up(max(text_w(s.ref), text_w(s.value)) + 2 * STUB, STUB)

    def pitch(self, leg: list) -> float:
        return max(self.wide(t[0]) for t in leg)

    def leg(self, leg: list, x: float, row: float, top: float) -> float:
        """Stand a leg under a row; how far down it reaches."""
        n = leg[0][2]
        self.wire(n, (x, row), (x, top))
        foot = (x, top)
        for i, (s, p, m) in enumerate(leg):
            if i:
                self.wire(m, foot, (x, round(foot[1] + STUB, 4)))
                foot = (x, round(foot[1] + STUB, 4))
                self.name(m, foot)
                self.drawn.add(m.id)
            foot = self.put(s, p, (0, -1), foot)
        low = _other(self.sheet, *leg[-1][:2])[1]
        e = (x, round(foot[1] + STUB, 4))
        self.wire(low, foot, e)
        self.drop(low, e, (0, 1))
        return e[1]

    def half(self, t: Sym) -> float:
        """Half the room a test point's text takes: its value and its name in a line."""
        return snap_up(text_w(t.value + " " + t.ref) / 2 + STUB / 2, STUB)

    def points(self, n: Net, x: float, y: float) -> float:
        """Stand a net's test points on its row, from x on; the last one's place."""
        for s, p in self.lone(n):
            if s.key() in self.used:
                continue
            half = self.half(s)
            self.b.place(s, _turn(s, p, (0, 1), (x + half, round(y - STUB, 4))))
            self.used.add(s.key())
            self.wire(n, (x + half, round(y - STUB, 4)), (x + half, y))
            self.done.add((s.key(), p.num))
            x = round(x + 2 * half, 4)
        return x

    def bank(self, n: Net, legs: list, x: float, y: float) -> float:
        """The capacitors of a row in strips of their own under it, three when
        there are many; the longer legs after them. Where the row goes on."""
        caps = [leg[0] for leg in legs if len(leg) == 1]
        rest = [leg for leg in legs if len(leg) > 1]
        per = len(caps) if len(caps) < 5 else (len(caps) + 2) // 3
        right, foot = x, y
        for k in range(0, len(caps), per or 1):
            strip = caps[k:k + per]
            row = y if not k else round(foot + 4 * STUB, 4)
            cx = round(x + 2 * STUB, 4)
            if k:
                self.wire(n, (x, y), (x, row))
            ends = []
            for s, p, _n in strip:
                self.wire(n, (cx, row), (cx, round(row + STUB, 4)))
                ends.append(self.put(s, p, (0, -1), (cx, round(row + STUB, 4))))
                last, cx = cx, round(cx + self.wide(s), 4)
            if k:
                self.wire(n, (x, row), (last, row))
            foot = round(max(e[1] for e in ends) + STUB, 4)
            low = _other(self.sheet, *strip[0][:2])[1]
            for e in ends:
                self.wire(low, e, (e[0], foot))
            self.wire(low, (ends[0][0], foot), (ends[-1][0], foot))
            self.drop(low, (ends[-1][0], foot), (0, 1))
            right = max(right, cx)
        for leg in rest:
            self.leg(leg, right, y, round(y + STUB, 4))
            right = round(right + self.pitch(leg), 4)
        return right

    def reservoir(self, n: Net, caps: list, x: float, y: float, limit: float) -> None:
        """The supply's capacitors in rows, each up to a limit across."""
        S, i = STUB, 0
        while i < len(caps):
            cx, ends, xs = round(snap_up(x, S) + S, 4), [], []
            while i < len(caps) and (not xs or cx + self.wide(caps[i][0][0]) <= limit):
                s, p, _n = caps[i][0]
                self.wire(n, (cx, y), (cx, round(y + S, 4)))
                ends.append(self.put(s, p, (0, -1), (cx, round(y + S, 4))))
                xs.append(cx)
                cx = round(cx + self.wide(s), 4)
                i += 1
            low = _other(self.sheet, *caps[i - 1][0][:2])[1]
            foot = round(max(e[1] for e in ends) + S, 4)
            for e in ends:
                self.wire(low, e, (e[0], foot))
            self.wire(low, (xs[0], foot), (xs[-1], foot))
            self.drop(low, (xs[-1], foot), (0, 1))
            self.wire(n, (xs[0], y), (xs[-1], y))
            self.wire(n, (xs[0], y), (xs[0], round(y - S, 4)))
            self.drop(n, (xs[0], round(y - S, 4)), (0, -1))
            y = round(foot + 8 * S, 4)

    def reach(self, side: int, entries: list) -> tuple[list, float]:
        """How far from the chip each pin's parts stand, the lowest pin's
        nearest; the divider beyond them all. (columns, how far that is)"""
        # on the right the divider's wire goes down one step out: a step clear of it
        d, cols = (3 if side > 0 else 2) * STUB, []
        for e in sorted(entries, key=lambda e: (bool(e["ups"]), -e["y"])):
            for leg in ([e["ups"], *e["legs"]] if e["ups"] else e["legs"]):
                w = max(self.wide(t[0]) for t in leg)
                if e["ups"]:
                    w = max([w, *(self.wide(g[0][0]) for g in e["legs"])])
                if side < 0:
                    d = round(d + w, 4)
                cols.append((e, leg, d))
                if side > 0:
                    d = round(d + w, 4)
                if e["ups"]:
                    break
        return cols, d

    def serve(self, side: int, cols: list, x0: float, y0: float, row: float, rail: Net) -> None:
        """Stand the parts of the chip's pins on one side under the row."""
        deep = y0 + self.chip.body_box(self.at)[3]
        for e, leg, d in cols:
            if e["ups"]:
                continue
            x, y = round(x0 + side * d, 4), round(y0 + e["y"], 4)
            self.wire(e["net"], (x0, y), (x, y))
            deep = max(deep, self.leg(leg, x, y, round(max(y + STUB, row + 4 * STUB), 4)))
            self.drawn.add(e["net"].id)
        for e, _leg, d in cols:
            if not e["ups"]:
                continue
            x, y, n = round(x0 + side * d, 4), round(y0 + e["y"], 4), e["net"]
            low = max((o["y"] for o, _l, _d in cols if o is not e), default=None)
            s, p, _q = e["ups"][0]
            node = round(row + 2 * STUB + _span(s) + STUB, 4)
            self.wire(rail, (x, row), (x, round(row + 2 * STUB, 4)))
            foot = self.put(s, p, (0, -1), (x, round(row + 2 * STUB, 4)))
            if low is not None and low < e["y"]:           # under the others' feet
                node = round(max(node, snap_up(deep + 3 * STUB, STUB)), 4)
                bend = round(x0 + side * STUB, 4)
            else:                                          # over the others
                bend = round(x0 + side * (d - 2 * STUB if side > 0 else
                                          max([STUB, *(c[2] + STUB for c in cols if c[0] is not e)])), 4)
            self.wire(n, (x0, y), (bend, y), (bend, node), (x, node))
            self.wire(n, foot, (x, node))
            at = x
            for i, g in enumerate(e["legs"]):
                if i:
                    step = round(at + side * self.wide(g[0][0]), 4)
                    self.wire(n, (at, node), (step, node))
                    at = step
                self.leg(g, at, node, round(node + STUB, 4))
            under = low is not None and low < e["y"]
            for t, q in self.lone(n):
                # on the wire that comes in under the others, else past the divider
                far = round((x if under else at) + side * self.half(t) * (-1 if under else 1), 4)
                self.wire(n, (at, node), (far, node), (far, round(node - STUB, 4)))
                self.b.place(t, _turn(t, q, (0, 1), (far, round(node - STUB, 4))))
                self.used.add(t.key())
                self.done.add((t.key(), q.num))
                x, at = (far, at) if under else (x, far)
            self.drawn.add(n.id)

    def pass_part(self, s: Sym, far: list, near: list, x: float, y: float) -> float:
        """Lay a pass transistor in the row, its input side to the left; the
        gate's parts under it. Where the row goes on."""
        g = self.gate_of[s.key()]
        for s.mirror in (None, "x", "y"):
            ang = next((a for a in (0.0, 90.0, 180.0, 270.0)
                        if s.pin_out(far[0], (0.0, 0.0, a)) == (-1, 0)
                        and s.pin_out(g["pin"], (0.0, 0.0, a)) == (0, 1)), None)
            if ang is not None:
                break
        else:
            raise LayoutError(f"{s.ref}: can't be laid in the row with its gate down")
        where = {p.num: _local_pin(s, p, (0.0, 0.0, ang)) for p in s.visible_pins()}
        ys = {where[p.num][1] for p in far} & {where[p.num][1] for p in near}
        if not ys:
            raise LayoutError(f"{s.ref}: its ends don't face each other")
        mid = min(ys, key=lambda v: (abs(v), v))
        at = (round(x + STUB - where[far[0].num][0], 4), round(y - mid, 4), ang)
        self.b.place(s, at)
        self.used.add(s.key())
        for pins, side in ((far, -1), (near, 1)):
            n = self.net(s, pins[0])
            tips = [_local_pin(s, p, at) for p in pins]
            bus = round(tips[0][0] + side * STUB, 4)
            for p, t in zip(pins, tips):
                self.wire(n, t, (bus, t[1]))
                self.done.add((s.key(), p.num))
            self.wire(n, (bus, min(t[1] for t in tips)), (bus, max(t[1] for t in tips)))
        n = g["net"]
        tip = _local_pin(s, g["pin"], at)
        x = round(bus + 2 * STUB, 4)
        node = round(max(tip[1] + STUB, y + 2 * STUB + max(_span(u[0]) for u in g["ups"])), 4)
        self.wire(n, tip, (tip[0], node))
        out = self.net(s, near[0])
        self.wire(out, (bus, y), (x, y))
        for u, p, _q in g["ups"]:
            top = round(node - _span(u) - STUB, 4)
            self.wire(out, (x, y), (x, top))
            foot = self.put(u, p, (0, -1), (x, top))
            self.wire(n, foot, (x, node))
            last, x = x, round(x + self.wide(u), 4)
            self.wire(out, (last, y), (x, y))
        self.wire(n, (tip[0], node), (last, node))
        lx = tip[0]
        for leg in g["legs"]:
            self.leg(leg, lx, node, round(node + STUB, 4))
            lx = round(lx + self.pitch(leg), 4)
        self.drawn.add(n.id)
        return x

    def draw(self, f: dict) -> None:
        S, chip = STUB, self.chip
        self.gate_of = f["gates"]
        # the way in
        first, _none, near = self.path[0]
        first.mirror = "y" if first.pin_out(near[0], self.at)[0] < 0 else None
        P = self.set(first, near[0], (0.0, 0.0))
        self.ground(first, near[0], P, 1)
        x, y = 0.0, 0.0
        n = self.net(first, near[0])
        for s, far, near in self.path[1:]:
            self.done.add((first.key(), self.path[0][2][0].num))
            x = self.row_net(n, x, y)
            if q_pins(s) is not None:
                x = self.pass_part(s, far, near, x, y)
            else:
                self.wire(n, (x, y), (round(x + S, 4), y))
                x = self.put(s, far[0], (-1, 0), (round(x + S, 4), y))[0]
            n = self.net(s, near[0])
        x = self.row_net(n, x, y)
        # the converter
        cols, d = self.reach(-1, f["sides"][-1])
        words = max((text_w(t.ref + t.value) for e in f["sides"][-1] for t, _q in self.lone(e["net"])),
                    default=0.0)
        tip = (snap_up(x + d + words, S), y)
        P = self.set(chip, f["vin"], tip)
        self.wire(n, (x, y), tip)
        self.done.add((chip.key(), f["vin"].num))
        y0 = round(y - _local_pin(chip, f["vin"], self.at)[1], 4)
        self.serve(-1, cols, tip[0], y0, y, n)
        # its switch node, the inductor, the way out
        p_sw, n_sw = f["sw"]
        xs, ys = P[p_sw.num]
        x = round(xs + S, 4)
        self.wire(n_sw, (xs, ys), (x, ys))
        if f["boot"] is not None:
            p, m, cap, q = f["boot"]
            bx, by = P[p.num]
            top = min(y0 + chip.body_box(self.at)[1],
                      *(v[1] for v in P.values()))
            loop = snap(top - 6 * S, S)
            left = round(bx - S, 4)
            c0 = snap((left + x) / 2 - _span(cap) / 2, S)
            end = self.put(cap, q, (-1, 0), (c0, loop))
            self.wire(m, (bx, by), (left, by), (left, loop), (c0, loop))
            self.wire(n_sw, end, (x, loop), (x, ys))
            self.drawn.add(m.id)
        cols, d = self.reach(1, f["sides"][1])
        inner = max([c[2] + self.pitch(c[1]) for c in cols if not c[0]["ups"]], default=2 * S)
        on = self.points(n_sw, round(x + S, 4), ys)
        far = snap_up(max(on, xs + inner), S)
        self.wire(n_sw, (x, ys), (far, ys))
        clear = far
        for leg in f["damp"]:                       # the coil stands over the last one's text
            self.wire(n_sw, (far, ys), (clear, ys))
            far = clear
            self.leg(leg, far, ys, round(ys + S, 4))
            clear = round(far + self.pitch(leg), 4)
        self.drawn.add(n_sw.id)
        coil, cp, _cq, n_out = f["coil"]
        self.wire(n_sw, (far, ys), (round(far + S, 4), ys))
        x = self.put(coil, cp, (-1, 0), (round(far + S, 4), ys))[0]
        # the divider that sets the output stands at the output
        x1 = snap_up(max(x + 2 * S, clear), S)
        cols = [(e, leg, round(x1 - xs, 4) if e["ups"] else d) for e, leg, d in cols]
        self.serve(1, cols, xs, y0, ys, n_out)
        x2 = x1
        for e, _leg, _d in cols:
            if e["ups"]:
                x2 = round(x1 + max(self.wide(e["ups"][0][0]), self.wide(e["legs"][0][0][0])), 4)
        self.wire(n_out, (x, ys), (x2, ys))
        x = self.row_net(n_out, x2, ys)
        j, jp = f["dest"]
        j.mirror = "y" if j.pin_out(jp, self.at)[0] > 0 else None
        self.wire(n_out, (x, ys), (round(x + S, 4), ys))
        P = self.set(j, jp, (round(x + S, 4), ys))
        self.done.add((j.key(), jp.num))
        self.ground(j, jp, P, -1)

    def ground(self, j: Sym, p: Pin, tips: dict, side: int) -> None:
        """A connector's return pin to the low rail, down beside it."""
        q, low = _other(self.sheet, j, p)
        a = tips[q.num]
        e = (round(a[0] + side * STUB, 4), a[1])
        f = (e[0], round(a[1] + STUB, 4))
        self.wire(low, a, e, f)
        self.drop(low, f, (0, 1))
        self.done.add((j.key(), q.num))

    def row_net(self, n: Net, x: float, y: float) -> float:
        """One net of the line from x on: its name, its test points, what hangs."""
        x0 = x
        x = round(x + 2 * STUB, 4)
        if n.rail and n.power:
            self.wire(n, (x, y), (x, round(y - STUB, 4)))
            self.drop(n, (x, round(y - STUB, 4)), (0, -1))
            up = round(x + snap_up(text_w(n.name()) + STUB, STUB), 4)
        else:
            self.name(n, (round(x - STUB, 4), y))
            up = round(x + snap_up(text_w(n.name()), STUB), 4)
        up = self.points(n, up, y)
        x = self.bank(n, self.hung(n, but=self.line), x, y)
        x = snap_up(max(x, up), STUB)
        self.wire(n, (x0, y), (x, y))
        self.drawn.add(n.id) if not n.rail else None
        return x


class _Boost(_Power):
    """A battery supply's main power path as one wired line, left to right: the
    input connector, the charger with its battery under it, the rail the two
    share, the step-up converter over its inductor, the output connector. The
    charger's lamps hang from the shared rail, the output's divider stands over
    its row.

    `find` gives up on any pin whose shape isn't known here."""

    def spare(self, s: Sym, p: Pin) -> bool:
        """A pin that goes nowhere."""
        n = self.net(s, p)
        return n is None or (len(n.pins) == 1 and not n.rail)

    def jack(self, n: Net, seen=()) -> dict | None:
        """The connector that brings a rail in or takes it out and does nothing
        else: its other pins are ground, empty, or two data pins tied together."""
        got = []
        for s, p in n.pins:
            if not _CONNECTOR.match(s.ref) or s in seen or s.mirror or s.at[2] \
                    or not s.pin_out(p, self.at)[0]:
                continue
            lows, data, ok = [], [], True
            for q in s.visible_pins():
                m = self.net(s, q)
                if q is p or self.spare(s, q):
                    continue
                if m.ground or m.low:
                    lows.append(q)
                elif m.rail or s.pin_out(q, self.at) != s.pin_out(p, self.at):
                    ok = False
                else:
                    data.append(q)
            tie = None
            if ok and data:
                a, b = (self.net(s, q) for q in (data[0], data[-1]))
                ties = [(t, q) for t, q in a.pins if passive_like(t) and _other(self.sheet, t, q)[1] is b]
                ok = (len(data) == 2 and len(ties) == 1 and a is not b
                      and self.whole(a, {s, ties[0][0]}) and self.whole(b, {s, ties[0][0]}))
                tie = ok and ties[0]
            if ok and lows:
                got.append({"part": s, "pin": p, "lows": lows, "data": data, "tie": tie})
        return got[0] if len(got) == 1 else None

    def lamps(self, n: Net, rail: Net) -> list:
        """What reaches up from a net to a rail through one or two parts, the
        upper first: [[(part, upper pin), ...], ...]."""
        out = []
        for s, p in sorted(n.pins, key=lambda t: _ref_key(t[0].ref)):
            if not passive_like(s):
                continue
            q, m = _other(self.sheet, s, p)
            if m is rail:
                out.append([(s, q)])
            elif m is not None and not m.rail and len(m.pins) == 2:
                t, tp = next(((a, b) for a, b in m.pins if a is not s), (None, None))
                if t is not None and passive_like(t) and _other(self.sheet, t, tp)[1] is rail:
                    out.append([(t, _other(self.sheet, t, tp)[0]), (s, q)])
        return out

    def status(self, u: Sym, sides: list, rail: Net) -> dict | None:
        """The charger's lamp pins: one with lamps up to the rail, and maybe a
        transistor on it whose source is the next pin and whose drain has a lamp."""
        if not sides:
            return {}
        p, n = sides[0]
        ups = self.lamps(n, rail)
        parts = {u, *(t[0] for c in ups for t in c)}
        rest = [s for s, _p in n.pins if s not in parts]
        if not ups or len(rest) > 1 or len(sides) != 1 + len(rest):
            return None
        got = {"pin": p, "net": n, "ups": ups, "q": None}
        if rest:
            q = rest[0]
            roles = q_pins(q)
            if roles is None or q.mirror or any(len(roles[k]) != 1 for k in roles):
                return None
            ctl, drn, src = (roles[k][0] for k in ("ctl", "drn", "src"))
            up = self.net(q, drn)
            if self.net(q, ctl) is not n or self.net(q, src) is not sides[1][1] or up is None or up.rail \
                    or not self.whole(sides[1][1], {u, q}) \
                    or [q.pin_out(t, self.at) for t in (ctl, drn, src)] != [(-1, 0), (0, -1), (0, 1)]:
                return None
            chain = self.lamps(up, rail)
            if len(chain) != 1 or not self.whole(up, {q, *(t[0] for t in chain[0])}):
                return None
            got.update(q=q, ctl=ctl, drn=drn, src=src, up=up, chain=chain[0], low=sides[1])
        return got

    def charger(self, n_sys: Net, out: dict) -> dict | None:
        """The part that feeds the shared rail, from a connector and a battery."""
        got = []
        for u in {s.key(): s for s, _p in n_sys.pins}.values():
            if u is self.chip or u is out["part"] or passive_like(u) or _CONNECTOR.match(u.ref) \
                    or len(u.visible_pins()) < 6 or u.mirror or u.at[2]:
                continue
            at = {p.num: _local_pin(u, p, self.at) for p in u.visible_pins()}
            pins = sorted(u.visible_pins(), key=lambda p: at[p.num][1])
            side = {p.num: u.pin_out(p, self.at) for p in pins}
            if any(d[1] for d in side.values()):
                continue
            feed = [p for p in pins if self.net(u, p) is n_sys and re.match(r"V?(OUT|SYS)", p.name.strip(), re.I)]
            left = [(p, self.net(u, p)) for p in pins if side[p.num][0] < 0 and not self.spare(u, p)]
            rails = [t for t in left if t[1].rail and not (t[1].low or t[1].ground)]
            nets = list({t[1].id: t[1] for t in rails}.values())
            if not feed or any(side[p.num][0] < 0 for p in feed) or len(nets) != 2 or n_sys in nets:
                continue
            n_in, n_bat = nets
            ins, bats = ([p for p, n in rails if n is m] for m in nets)
            if len(ins) != 1 or at[ins[0].num][1] != at[feed[0].num][1] or left[0][0] is not ins[0]:
                continue
            src = self.jack(n_in, (out["part"],))
            bat = self.jack(n_bat, (out["part"],))
            if src is None or bat is None or src["data"] or bat["data"] or src["part"] is bat["part"]:
                continue
            legs = {-1: [], 1: []}
            lit, ok = [], True
            for p in pins:
                n = self.net(u, p)
                if self.spare(u, p) or n.rail or n.ground or n.low:
                    continue
                own = self.legs(n)
                if len(own) == 1 and self.whole(n, {u, own[0][0][0]}):
                    legs[side[p.num][0]].append({"pin": p, "net": n, "y": at[p.num][1],
                                                 "ups": [], "legs": own})
                elif side[p.num][0] > 0:
                    lit.append((p, n))
                else:
                    ok = False
            lamps = self.status(u, lit, n_sys) if ok else None
            if lamps is None or any(e["y"] >= at[bats[0].num][1] for e in legs[-1]) \
                    or any(e["y"] <= at[p.num][1] for e in legs[1] for p, _n in lit):
                continue
            got.append({"part": u, "in": n_in, "pin": ins[0], "feed": feed, "bat": n_bat, "bats": bats,
                        "src": src, "cell": bat, "legs": legs, "lamps": lamps})
        return got[0] if len(got) == 1 else None

    def watch(self, n_bat: Net, n_sys: Net) -> dict | None:
        """A three-pin detector on the battery whose output sinks one lamp from
        the shared rail; the output may also go to a header."""
        got = []
        for u, _p in n_bat.pins:
            pins = u.visible_pins()
            if passive_like(u) or _CONNECTOR.match(u.ref) or q_pins(u) or u.mirror or len(pins) != 3 \
                    or any(u.pin_out(p, self.at) != (-1, 0) or self.net(u, p) is None for p in pins):
                continue
            p, *rest = sorted(pins, key=lambda q: _local_pin(u, q, self.at)[1])
            n, others = self.net(u, p), [self.net(u, q) for q in rest]
            if n.rail or n_bat not in others or not any(m.ground or m.low for m in others):
                continue
            ups = self.lamps(n, n_sys)
            if len(ups) != 1 or len(ups[0]) != 2:
                continue
            own = [s for s, _q in ups[0]]
            # lit when the output pulls low: the lamp's anode is its upper end
            lit = [q.name.strip().upper() != "K" for s, q in ups[0] if s.ref[:1].upper() == "D"]
            if lit == [True] and all(
                    s in (u, *own) or _CONNECTOR.match(s.ref) or len(s.visible_pins()) == 1 for s, _q in n.pins):
                got.append({"part": u, "pin": p, "net": n, "chain": ups[0]})
        return got[0] if len(got) == 1 else None

    def find(self) -> dict | None:
        chip, sheet = self.chip, self.sheet
        at = {p.num: _local_pin(chip, p, self.at) for p in chip.visible_pins()}
        pins = [(p, self.net(chip, p), chip.pin_out(p, self.at)) for p in chip.visible_pins()
                if not self.spare(chip, p)]
        sw = [(p, n) for p, n, d in pins if _SW_PIN.match(p.name.strip()) and d == (1, 0)]
        if len(sw) != 1 or sw[0][1].rail or any(d[1] for _p, _n, d in pins):
            return None
        p_sw, n_sw = sw[0]
        coil = [(s, p, *_other(sheet, s, p)) for s, p in n_sw.pins
                if passive_like(s) and s.ref.upper().startswith("L")]
        if len(coil) != 1 or coil[0][3] is None or not coil[0][3].rail or coil[0][3].low \
                or not self.whole(n_sw, {chip, coil[0][0]}):
            return None
        n_sys = coil[0][3]
        rails = [(p, n, d) for p, n, d in pins if n.rail and not n.ground and not n.low]
        vin = [p for p, n, d in rails if n is n_sys and d == (-1, 0)]
        vout = [(p, n) for p, n, d in rails if n is not n_sys and d == (1, 0)]
        lows = [p for p, n, d in pins if n.ground or n.low]
        if len(vin) != 1 or len(vout) != 1 or len(rails) != 2 or len(lows) != 1 \
                or chip.pin_out(lows[0], self.at) != (1, 0) \
                or not at[vout[0][0].num][1] < at[p_sw.num][1] < at[lows[0].num][1]:
            return None
        n_out = vout[0][1]
        fb = en = None
        for p, n, d in pins:
            if n.rail or n.ground or n.low or n is n_sw:
                continue
            ups = [(s, _other(sheet, s, q)[0]) for s, q in n.pins if passive_like(s)]
            to = [_other(sheet, s, q)[1] for s, q in n.pins if passive_like(s)]
            legs = self.legs(n)
            if d != (-1, 0):
                return None
            if fb is None and len(ups) == 2 and n_out in to and len(legs) == 1 and len(legs[0]) == 1 \
                    and self.whole(n, {chip, *(u[0] for u in ups)}):
                fb = {"pin": p, "net": n, "up": ups[to.index(n_out)], "leg": legs[0]}
            elif en is None and len(ups) == 1 and to[0] is n_sys:
                en = {"pin": p, "net": n, "up": ups[0]}
            else:
                return None
        if fb is None or en is None \
                or not at[fb["pin"].num][1] < at[en["pin"].num][1] < at[vin[0].num][1]:
            return None
        out = self.jack(n_out)
        if out is None:
            return None
        ch = self.charger(n_sys, out)
        if ch is None:
            return None
        self.line = [chip, out["part"], ch["part"], ch["src"]["part"], ch["cell"]["part"]]
        return {"sw": p_sw, "n_sw": n_sw, "coil": coil[0], "sys": n_sys, "vin": vin[0], "vout": vout[0][0],
                "out": n_out, "low": lows[0], "fb": fb, "en": en, "dest": out, "ch": ch,
                "watch": self.watch(ch["bat"], n_sys)}

    def hung(self, n: Net, but=()) -> list:
        """The capacitors of a rail; the nearest one if all are someone else's."""
        caps = [leg for leg in self.legs(n, but) if len(leg) == 1 and leg[0][0].ref[:1].upper() == "C"]
        mine = [leg for leg in super().hung(n, but) if leg in caps]
        return mine or caps[:1]

    def room(self, n: Net) -> float:
        """How long `row_net` makes a row."""
        caps = sum(self.wide(leg[0][0]) for leg in self.hung(n, but=self.line))
        name = snap_up(text_w(n.name()) + STUB, STUB)
        return snap_up(2 * STUB + max(name, 2 * STUB + caps), STUB)

    def chain(self, parts: list, rail: Net, x: float, row: float, top: float) -> tuple:
        """Hang a string of parts under a row; its lower end."""
        self.wire(rail, (x, row), (x, top))
        foot = (x, top)
        for i, (s, p) in enumerate(parts):
            if i:
                n = self.net(s, p)
                e = (x, round(foot[1] + 2 * STUB, 4))
                self.wire(n, foot, e)
                self.name(n, (x, round(foot[1] + STUB, 4)))
                self.drawn.add(n.id)
                foot = e
            foot = self.put(s, p, (0, -1), foot)
        return foot

    def down(self, s: Sym, p: Pin, tip, side: int) -> None:
        """A pin's own ground mark, one step out and one down."""
        n = self.net(s, p)
        e = (round(tip[0] + side * STUB, 4), tip[1])
        self.wire(n, tip, e, (e[0], round(tip[1] + STUB, 4)))
        self.drop(n, (e[0], round(tip[1] + STUB, 4)), (0, 1))
        self.done.add((s.key(), p.num))

    def rail_row(self, n: Net, x: float, y: float, clear: float | None = None) -> float:
        """`row_net` with the net's mark over what hangs, not before it: this
        line is long, and each mark in it costs a step or two. `clear`: where
        the room over the row begins."""
        if not n.power or not self.hung(n, but=self.line) or self.lone(n):
            return self.row_net(n, x if clear is None else max(x, clear), y)
        S = STUB
        at = round(max(x + 4 * S, x if clear is None else clear + S), 4)
        end = self.bank(n, self.hung(n, but=self.line), x, y)
        self.wire(n, (at, y), (at, round(y - S, 4)))
        self.drop(n, (at, round(y - S, 4)), (0, -1))
        end = snap_up(max(end, at + snap_up(text_w(n.name()) + S, S)), S)
        self.wire(n, (x, y), (end, y))
        return end

    def under(self, n: Net) -> float:
        """How far under its row what hangs on it reaches, its ground mark's
        name too."""
        legs = self.hung(n, but=self.line)
        return snap_up(max([sum(_span(t[0]) for t in leg) for leg in legs], default=0.0) + 7 * STUB, STUB)

    def draw_lamps(self, u: Sym, f: dict, P: dict, x: float, row: float, rail: Net) -> tuple:
        """The charger's lamps on a branch of the shared rail, under what else
        hangs on it, so the main line stays short. (where the branch leaves
        the rail, how far right the lamps reach)"""
        S, n = STUB, f["net"]
        a = P[f["pin"].num]
        low = f["low"] if f["q"] is not None else None
        bus = round(x + (S if low else 0), 4)
        off = round(bus + 2 * S, 4)
        sub = round(row + self.under(rail), 4)
        top = round(sub + S, 4)
        at, feet = off, []
        for c in f["ups"]:
            feet.append(self.chain(c, rail, at, sub, top))
            last, at = at, round(at + max(self.wide(t[0]) for t in c), 4)
        node = max(e[1] for e in feet) + S
        if low:
            q = f["q"]
            dx, dy = _local_pin(q, f["drn"], self.at)
            gx, gy = _local_pin(q, f["ctl"], self.at)
            last = round(at + S + dx - gx, 4)
            foot = self.chain(f["chain"], rail, last, sub, top)
            node = max(node, foot[1] + 2 * S + gy - dy)
        node = snap_up(max(node, a[1] + S), S)
        self.wire(rail, (off, row), (off, sub), (last, sub))
        for e in feet:
            self.wire(n, e, (e[0], node))
        self.wire(n, a, (bus, a[1]), (bus, node), (feet[-1][0], node))
        self.name(n, (bus, a[1]))
        self.drawn.add(n.id)
        if low:
            g = (round(at + S, 4), node)
            Q = self.set(q, f["ctl"], g)
            self.wire(n, (feet[-1][0], node), g)
            self.wire(f["up"], foot, Q[f["drn"].num])
            self.name(f["up"], (foot[0], round(foot[1] + S, 4)))
            p2, m = low
            b, e = P[p2.num], Q[f["src"].num]
            y = round(e[1] + S, 4)
            self.wire(m, b, (x, b[1]), (x, y), (e[0], y), e)
            self.name(m, (x, y))
            self.drawn |= {f["up"].id, m.id}
            at = round(e[0] + max(self.wide(t) for t in (q, *(t[0] for t in f["chain"]))), 4)
        return off, at

    def draw(self, f: dict) -> None:
        S, chip, ch = STUB, self.chip, f["ch"]
        # the way in
        n_in, src, u = ch["in"], ch["src"], ch["part"]
        j, jp = src["part"], src["pin"]
        j.mirror = "y" if j.pin_out(jp, self.at)[0] < 0 else None
        self.set(j, jp, (0.0, 0.0))
        self.done.add((j.key(), jp.num))
        x = self.rail_row(n_in, 0.0, 0.0)
        # the charger
        cols, d = self.reach(-1, ch["legs"][-1])
        P = self.set(u, ch["pin"], (snap_up(x + d, S), 0.0))
        xi = P[ch["pin"].num][0]
        self.wire(n_in, (x, 0.0), (xi, 0.0))
        self.done.add((u.key(), ch["pin"].num))
        y0 = round(-_local_pin(u, ch["pin"], self.at)[1], 4)
        self.serve(-1, cols, xi, y0, 0.0, n_in)
        # its battery, under the parts of its other pins
        n_bat, cell = ch["bat"], ch["cell"]
        deep = max([P[p.num][1] for p in ch["bats"]]
                   + [y0 + e["y"] + 2 * S + sum(_span(t[0]) for t in e["legs"][0]) + S for e, _l, _d in cols])
        row = snap_up(deep + 7 * S, S)
        bus = round(xi - S, 4)
        for p in ch["bats"]:
            self.wire(n_bat, P[p.num], (bus, P[p.num][1]))
            self.done.add((u.key(), p.num))
        x0 = round(bus - self.room(n_bat) - 2 * S, 4)
        x = self.row_net(n_bat, x0, row)
        self.wire(n_bat, (bus, min(P[p.num][1] for p in ch["bats"])), (bus, row), (x, row))
        j, jp = cell["part"], cell["pin"]
        j.mirror = "y" if j.pin_out(jp, self.at)[0] < 0 else None
        Q = self.set(j, jp, (x0, row))
        self.done.add((j.key(), jp.num))
        for q in cell["lows"]:
            if j.pin_out(q, self.at) == (1, 0) and Q[q.num][1] > row:
                self.down(j, q, Q[q.num], 1)
        # the rail it shares with the converter
        n = f["sys"]
        xo = P[ch["feed"][0].num][0]
        for p in ch["feed"]:
            a = P[p.num]
            self.wire(n, a, (round(xo + S, 4), a[1]))
            self.wire(n, (round(xo + S, 4), a[1]), (round(xo + S, 4), 0.0))
            self.done.add((u.key(), p.num))
        cols, _d = self.reach(1, ch["legs"][1])
        cols = [(e, leg, round(d + 3 * S, 4)) for e, leg, d in cols]       # clear of the rail names
        self.serve(1, cols, xo, y0, 0.0, n)
        x = snap_up(xo + max([d + self.pitch(leg) for _e, leg, d in cols], default=5 * S), S)
        end = x
        if ch["lamps"]:
            x, end = self.draw_lamps(u, ch["lamps"], P, x, 0.0, n)
        self.wire(n, (xo, 0.0), (x, 0.0))
        x = snap_up(max(self.rail_row(n, x, 0.0), end), S)
        self.wire(n, (xo, 0.0), (x, 0.0))
        # the converter, a step under the rail
        en, fb = f["en"], f["fb"]
        r, rp = en["up"]
        y_en = snap_up(3 * S + _span(r), S)
        xa, xb = x, round(x + 2 * S, 4)
        self.wire(n, (x, 0.0), (xb, 0.0))
        e = self.chain([(r, rp)], n, xb, 0.0, 2 * S)
        P = self.set(chip, en["pin"], (snap_up(xb + self.wide(r) + S, S), y_en))
        self.wire(en["net"], e, (xb, y_en), P[en["pin"].num])
        a = P[f["vin"].num]
        self.wire(n, (xa, 0.0), (xa, a[1]), a)
        self.done |= {(chip.key(), f["vin"].num), (chip.key(), f["vout"].num)}
        yc = round(y_en - _local_pin(chip, en["pin"], self.at)[1], 4)
        # its inductor, under it
        box = chip.body_box(self.at)
        coil, cp, cq, _n = f["coil"]
        w = P[f["sw"].num]
        yl = snap_up(max(yc + box[3], P[f["low"].num][1] + S) + 3 * S, S)
        xs = round(w[0] + 3 * S, 4)
        # its far end near the switch pin's own wire, or that wire doubles back
        xl = max(snap((a[0] + w[0]) / 2 - _span(coil) / 2, S), snap(xs - S - _span(coil), S))
        end = self.put(coil, cq, (-1, 0), (xl, yl))
        self.wire(n, (xa, a[1]), (xa, yl), (xl, yl))
        self.wire(f["n_sw"], end, (xs, yl), (xs, w[1]), w)
        self.name(f["n_sw"], (round(xs - S, 4), w[1]))
        self.drawn.add(f["n_sw"].id)
        self.down(chip, f["low"], P[f["low"].num], 1)
        # the divider that sets the output, over the output's row
        n_out, m = f["out"], fb["net"]
        v, b = P[f["vout"].num], P[fb["pin"].num]
        up, upin = fb["up"]
        s, p, _m = fb["leg"][0]
        node = snap(min(yc + box[1] - 3 * S, v[1] - _span(s) - 5 * S), S)
        xd = round(xs + S, 4)
        self.wire(m, b, (round(b[0] - S, 4), b[1]), (round(b[0] - S, 4), node), (xd, node))
        self.name(m, (round(b[0], 4), node))
        self.leg(fb["leg"], xd, node, round(node + S, 4))
        head = round(node - _span(up) - S, 4)
        self.wire(m, self.put(up, upin, (0, -1), (xd, head)), (xd, node))
        xr = round(xd + max(self.wide(up), self.wide(s)), 4)
        self.wire(n_out, (xd, head), (xd, round(head - S, 4)), (xr, round(head - S, 4)), (xr, v[1]))
        self.drawn.add(m.id)
        # the way out
        self.wire(n_out, v, (xr, v[1]))
        x = max(xr, self.rail_row(n_out, xs, v[1], xr))
        self.wire(n_out, (xr, v[1]), (x, v[1]))
        self.way_out(n_out, f["dest"], x, v[1])
        if f["watch"]:
            self.draw_watch(f["watch"], n, xa, round(yl + 10 * S, 4))
        lit = ch["lamps"]
        shown = [t[0] for c in ([*lit["ups"], lit["chain"]] if lit and lit["q"] else lit.get("ups", []))
                 for t in c if t[0].ref[:1].upper() == "D"]
        self.groups = [("Power in", [src["part"]]), ("Battery charger", [u]), ("Battery", [cell["part"]]),
                       *([("Charge lamps", shown)] if shown else []),
                       ("Boost converter", [chip, coil]), ("Power out", [f["dest"]["part"]])]
        if f["watch"]:
            self.groups.append(("Low-battery lamp", [t[0] for t in f["watch"]["chain"]] + [f["watch"]["part"]]))
        taps = [s for s in self.sheet.syms if s not in self.line and _taps_rails(self.sheet, s)]
        if len(taps) == 1:
            self.groups.append(("Breakout header", taps))
        flags = [s for s in self.sheet.syms if s.is_flag]
        if flags:
            self.groups.append(("Supply flags for the rule check", flags))

    def draw_watch(self, w: dict, rail: Net, x: float, y: float) -> None:
        """The low-battery lamp, clear of the path: the lamp's string on the
        left with the rail's own mark, the detector on its right."""
        S, n = STUB, w["net"]
        self.drop(rail, (x, y), (0, -1))
        foot = self.chain(w["chain"], rail, x, y, round(y + S, 4))
        row = snap_up(foot[1] + S, S)
        gap = max(8 * S, *(self.wide(t[0]) + S for t in w["chain"]))
        P = self.set(w["part"], w["pin"], (round(x + gap, 4), row))
        self.wire(n, foot, (x, row), P[w["pin"].num])

    def way_out(self, n: Net, dest: dict, x: float, y: float) -> None:
        """The output connector at the end of its row, two tied data pins beside it."""
        S, j = STUB, dest["part"]
        j.mirror = "y" if j.pin_out(dest["pin"], self.at)[0] > 0 else None
        far = 0.0
        if dest["tie"]:
            t, tp = dest["tie"]
            far = 2 * S + self.wide(t)
        P = self.set(j, dest["pin"], (snap_up(x + far + S, S), y))
        tip = P[dest["pin"].num]
        self.wire(n, (x, y), tip)
        self.done.add((j.key(), dest["pin"].num))
        foot = max(p[1] for p in P.values())
        for q in dest["lows"]:
            if j.pin_out(q, self.at) == (-1, 0) and P[q.num][1] == foot:
                self.down(j, q, P[q.num], -1)
        right = [q for q in dest["lows"] if j.pin_out(q, self.at) == (1, 0)]
        # their mark below: beside, its name widens the sheet
        if right and all(self.net(j, q) is self.net(j, right[0]) for q in right):
            xg = round(P[right[0].num][0] + S, 4)
            low = max(P[q.num][1] for q in right)
            for q in right:
                n_low, a = self.net(j, q), P[q.num]
                self.wire(n_low, a, (xg, a[1]), (xg, round(low + S, 4)))
                self.done.add((j.key(), q.num))
            self.drop(n_low, (xg, round(low + S, 4)), (0, 1))
        if dest["tie"]:
            q1, q2 = sorted(dest["data"], key=lambda q: P[q.num][1])
            n1, n2 = self.net(j, q1), self.net(j, q2)
            a, b = P[q1.num], P[q2.num]
            if self.net(t, tp) is not n1:
                tp = _other(self.sheet, t, tp)[0]
            xt = round(tip[0] - far, 4)
            top = round(a[1] + S, 4)
            end = self.put(t, tp, (0, -1), (xt, top))
            self.wire(n1, a, (xt, a[1]), (xt, top))
            low = round(max(end[1], foot + 2 * S) + S, 4)
            self.wire(n2, b, (round(b[0] - 2 * S, 4), b[1]), (round(b[0] - 2 * S, 4), low), (xt, low), end)
            self.name(n1, (round(xt + S, 4), a[1]))
            self.name(n2, (round(xt + S, 4), low))
            self.drawn |= {n1.id, n2.id}


class _Share(_Boost):
    """A battery node's supply with load sharing as one wired path. On the top
    line, left to right: the USB connector, the diode, the rail that diode and
    battery share, the regulator, its output. Under it the charger, the
    battery's own line and the battery, with the pass transistor standing
    between the two lines where it joins them.

    `find` gives up on any pin whose shape isn't known here."""

    def hung(self, n: Net, but=()) -> list:
        """Every single part from the input to ground: the clamp and the
        bleeder belong to the path as the capacitor does."""
        if n is self.feed:
            return [leg for leg in self.legs(n, but) if len(leg) == 1]
        return super().hung(n, but)

    def pinned(self, n: Net) -> bool:
        """Its test points, if any, can be joined by a name on its wire."""
        return not self.lone(n) or (bool(n.locals) and len(n.names()) == 1)

    def settle(self, n: Net) -> None:
        """This net is drawn, all but its test points: those carry its name."""
        lone = {s.key() for s, _p in self.lone(n)}
        if lone:
            self.named.add(n.id)
            self.done |= {(s.key(), p.num) for s, p in n.pins if s.key() not in lone}
        else:
            self.drawn.add(n.id)

    def inlet(self, n: Net) -> dict | None:
        """The connector that brings the input in, all its supply and signal
        pins down one side: resistors to ground on some, names on the rest."""
        got = []
        for s in {s.key(): s for s, _p in n.pins}.values():
            if not _CONNECTOR.match(s.ref) or s.mirror or s.at[2]:
                continue
            pins = [(p, self.net(s, p), s.pin_out(p, self.at)) for p in s.visible_pins()
                    if not self.spare(s, p)]
            live = [t for t in pins if not (t[1].ground or t[1].low)]
            at = {p.num: _local_pin(s, p, self.at) for p, _n, _d in pins}
            side = live[0][2]
            if not side[0] or any(d != side or (m.rail and m is not n) for _p, m, d in live):
                continue
            own = [p for p, m, _d in live if m is n]
            top = min(own, key=lambda p: at[p.num][1])
            legs, names = [], []
            for p, m, _d in live:
                if m is n:
                    continue
                leg = self.legs(m)
                if len(leg) == 1 and self.whole(m, {s, leg[0][0][0]}) and len(m.pins) == 2:
                    legs.append({"pin": p, "net": m, "y": round(at[p.num][1] - at[top.num][1], 4),
                                 "ups": [], "legs": leg})
                else:
                    names.append((p, m))
            if any(at[p.num][1] < at[top.num][1] for p, _m, _d in live) or len(live) == len(own):
                continue
            got.append({"part": s, "pin": top, "legs": legs, "names": names})
        return got[0] if len(got) == 1 else None

    def charger(self, n_in: Net, n_bat: Net) -> dict | None:
        """The part between input and battery, drawn half a turn round so that
        both are its top row: the resistor that sets its current is under the
        input, its lamp's pin under the battery."""
        half, got = (0.0, 0.0, 180.0), []
        for u in {s.key(): s for s, _p in n_bat.pins}.values():
            if passive_like(u) or _CONNECTOR.match(u.ref) or q_pins(u) or u.mirror or u.at[2]:
                continue
            pins = [(p, self.net(u, p), u.pin_out(p, half)[0]) for p in u.visible_pins()
                    if not self.spare(u, p)]
            at = {p.num: _local_pin(u, p, half) for p, _n, _d in pins}
            f: dict = {"part": u, "lows": []}
            for p, n, d in sorted(pins, key=lambda t: at[t[0].num][1]):
                legs = self.legs(n)
                ups = self.lamps(n, n_in)
                if n is n_in and d < 0:
                    k, v = "in", p
                elif n is n_bat and d > 0:
                    k, v = "bat", p
                elif (n.ground or n.low) and d > 0:
                    f["lows"].append(p)
                    continue
                elif d < 0 and not n.rail and len(legs) == 1 and len(legs[0]) == 1 \
                        and self.whole(n, {u, legs[0][0][0]}) and self.pinned(n):
                    k, v = "prog", {"pin": p, "net": n, "leg": legs[0]}
                elif d > 0 and not n.rail and len(ups) == 1 and len(ups[0]) == 2 \
                        and self.whole(n, {u, ups[0][1][0]}) and self.pinned(n):
                    k, v = "stat", {"pin": p, "net": n, "chain": ups[0]}
                else:
                    break
                if k in f:
                    break
                f[k] = v
            else:
                if {"in", "bat", "prog", "stat"} <= set(f):
                    y = [at[p.num][1] for p in (f["in"], f["bat"], f["prog"]["pin"], f["stat"]["pin"])]
                    if y[0] == y[1] < min(y[2:]) and all(y[1] < at[p.num][1] < y[3] for p in f["lows"]):
                        got.append(f)
        return got[0] if len(got) == 1 else None

    def sense(self, n_bat: Net) -> dict | None:
        """The divider that measures the battery: one part from it to a net,
        the rest from there to ground."""
        got = []
        for s, p in n_bat.pins:
            if not passive_like(s) or s.ref[:1].upper() != "R":
                continue
            _q, n = _other(self.sheet, s, p)
            if n is None or n.rail or n.ground or n.low:
                continue
            legs = self.legs(n)
            if 1 <= len(legs) <= 2 and all(len(g) == 1 for g in legs) and n.names() \
                    and self.whole(n, {s, *(g[0][0] for g in legs)}):
                got.append({"net": n, "up": (s, p), "legs": legs})
        return got[0] if len(got) == 1 else None

    def find(self) -> dict | None:
        chip, sheet = self.chip, self.sheet
        self.feed = None
        at = {p.num: _local_pin(chip, p, self.at) for p in chip.visible_pins()}
        pins = [(p, self.net(chip, p), chip.pin_out(p, self.at)) for p in chip.visible_pins()
                if not self.spare(chip, p)]
        rails = [(p, n, d) for p, n, d in pins if n.rail and not n.ground and not n.low]
        lows = [(p, d) for p, n, d in pins if n.ground or n.low]
        vout = [(p, n) for p, n, d in rails if d == (1, 0)]
        vin = sorted((p for p, _n, d in rails if d == (-1, 0)), key=lambda p: at[p.num][1])
        if len(rails) + len(lows) != len(pins) or len(vout) != 1 or not 1 <= len(vin) <= 2 or not lows \
                or len(rails) != 1 + len(vin) or len({self.net(chip, p).id for p in vin}) != 1 \
                or at[vin[0].num][1] != at[vout[0][0].num][1] \
                or any(d == (-1, 0) and at[p.num][1] < at[vin[0].num][1] for p, d in lows):
            return None
        n_sys, n_out = self.net(chip, vin[0]), vout[0][1]
        if n_sys is n_out:
            return None
        # the diode from the input, the transistor from the battery
        dio = [(s, *_other(sheet, s, p), p) for s, p in n_sys.pins
               if passive_like(s) and s.ref[:1].upper() == "D"]
        dio = [t for t in dio if t[2] is not None and t[2].rail and not (t[2].ground or t[2].low)]
        fets = [(s, q_pins(s)) for s, _p in n_sys.pins if q_pins(s)]
        if len(dio) != 1 or len(fets) != 1 or dio[0][3].name.strip().upper() not in ("K", "-", "C") \
                or not (dio[0][0].pins and n_out is not dio[0][2]):
            return None
        d, dp, n_in, _dk = dio[0]
        q, roles = fets[0]
        if q.mirror or any(len(roles[k]) != 1 for k in ("ctl", "drn", "src")):
            return None
        ctl, drn, src = (roles[k][0] for k in ("ctl", "drn", "src"))
        n_bat = self.net(q, drn)
        if self.net(q, src) is not n_sys or self.net(q, ctl) is not n_in or n_bat is None or not n_bat.rail \
                or n_bat.ground or n_bat.low or n_bat in (n_in, n_sys, n_out) \
                or [q.pin_out(p, self.at) for p in (ctl, drn, src)] != [(-1, 0), (0, -1), (0, 1)]:
            return None
        inlet, ch, cell = self.inlet(n_in), self.charger(n_in, n_bat), self.jack(n_bat)
        if inlet is None or ch is None or cell is None or cell["data"] or cell["part"] is inlet["part"]:
            return None
        self.feed = n_in
        self.line = [chip, inlet["part"], ch["part"], cell["part"], q]
        return {"vin": vin, "vout": vout[0][0], "lows": lows, "in": n_in, "sys": n_sys, "bat": n_bat,
                "out": n_out, "d": (d, dp), "q": (q, ctl, drn, src), "inlet": inlet, "ch": ch,
                "cell": cell, "sense": self.sense(n_bat)}

    def draw(self, f: dict) -> None:
        S, chip, ch = STUB, self.chip, f["ch"]
        n_in, n_sys, n_bat, n_out = (f[k] for k in ("in", "sys", "bat", "out"))
        # the way in, its resistors to ground clear of the names beside them
        j, jp = f["inlet"]["part"], f["inlet"]["pin"]
        j.mirror = "y" if j.pin_out(jp, self.at)[0] < 0 else None
        J = self.set(j, jp, (0.0, 0.0))
        self.done.add((j.key(), jp.num))
        names = f["inlet"]["names"]
        gap = snap_up(max(text_w(n.name()) for n in [n_in, *(n for _p, n in names)]) + 4 * S, S)
        for p, n in names:                       # each on its own pin, not looped past the others
            e = (round(J[p.num][0] + S, 4), J[p.num][1])
            self.wire(n, J[p.num], e)
            self.drop(n, e, (1, 0))
            self.named.add(n.id)
            self.done.add((j.key(), p.num))
        cols, _d = self.reach(1, f["inlet"]["legs"])
        cols = [(e, leg, round(d - 3 * S + gap, 4)) for e, leg, d in cols]
        self.serve(1, cols, 0.0, 0.0, 0.0, n_in)
        self.done |= {(j.key(), e["pin"].num) for e, _l, _d in cols}
        lamp = ch["stat"]["chain"]
        x = max([gap, *(d + self.pitch(leg) for _e, leg, d in cols)])
        xb = snap_up(x + max(self.wide(t[0]) for t in lamp), S)
        self.wire(n_in, (0.0, 0.0), (xb, 0.0))
        right = self.rail_row(n_in, xb, 0.0)
        # the charger on the line under it, half a turn round
        q, ctl, drn, src = f["q"]
        yq = 5 * S
        y1 = snap_up(max(self.under(n_in), yq + 5 * S), S)
        u, prog, stat = ch["part"], ch["prog"], ch["stat"]
        r, rp, _n = prog["leg"][0]
        lx, ly = _local_pin(u, ch["in"], (0.0, 0.0, 180.0))
        tip = snap_up(xb + 2 * S + self.wide(r) + S, S)
        at = (round(tip - lx, 4), round(y1 - ly, 4), 180.0)
        self.b.place(u, at)
        self.used.add(u.key())
        P = {p.num: _local_pin(u, p, at) for p in u.visible_pins()}
        self.wire(n_in, (xb, 0.0), (xb, y1), P[ch["in"].num])
        a = P[prog["pin"].num]
        xr = round(xb + 2 * S, 4)
        self.wire(prog["net"], a, (xr, a[1]))
        self.name(prog["net"], (round(xr + 2 * S, 4), a[1]))
        low = self.leg(prog["leg"], xr, a[1], round(a[1] + S, 4))
        # its lamp, from the input down and back under the charger
        xl = round(xb - max(self.wide(t[0]) for t in lamp), 4)
        self.wire(n_in, (xb, y1), (xl, y1))
        foot = self.chain(lamp, n_in, xl, y1, round(y1 + S, 4))
        a = P[stat["pin"].num]
        y = snap_up(max(foot[1], low + 2 * S) + S, S)
        xs = round(a[0] + S, 4)
        self.wire(stat["net"], foot, (xl, y), (xs, y), (xs, a[1]), a)
        self.name(stat["net"], (round(xl + S, 4), y))
        self.settle(prog["net"])
        self.settle(stat["net"])
        self.done |= {(u.key(), p.num) for p in (ch["in"], ch["bat"], prog["pin"], stat["pin"])}
        # the battery's line
        b = P[ch["bat"].num]
        x0 = round(b[0] + 5 * S, 4)              # past the ground pin's own mark
        x = self.rail_row(n_bat, x0, y1)
        self.wire(n_bat, b, (x0, y1))
        sen, end = f["sense"], x
        if sen:
            up, upin = sen["up"]
            n = sen["net"]
            self.wire(n_bat, (x, y1), (x, round(y1 + S, 4)))
            foot = self.put(up, upin, (0, -1), (x, round(y1 + S, 4)))
            node = round(foot[1] + S, 4)
            self.wire(n, foot, (x, node))
            xc = x
            for i, g in enumerate(sorted(sen["legs"], key=lambda g: g[0][0].ref[:1].upper() == "C")):
                if i:
                    self.wire(n, (xc, node), (x, node))
                self.leg(g, x, node, round(node + S, 4))
                xc, x = x, round(x + self.pitch(g), 4)
            e = (round(xc + 2 * S, 4), node)
            self.wire(n, (xc, node), e)
            self.drop(n, e, (1, 0))
            self.settle(n)
            end = round(end + self.wide(up), 4)
        # the transistor between the lines, the diode before it on the upper one
        d, dp = f["d"]
        span = _span(d)
        xq = snap_up(max(end + S, right + span + 3 * S), S)
        q.mirror = "x"
        dx, dy = _local_pin(q, src, self.at)
        gx, gy = _local_pin(q, ctl, self.at)
        Q = self.set(q, src, (xq, round(yq + dy, 4)))
        self.wire(n_sys, (xq, 0.0), Q[src.num])
        self.wire(n_bat, Q[drn.num], (xq, y1))
        self.wire(n_bat, (end if sen else x, y1), (xq, y1))
        if sen:
            self.wire(n_bat, (round(end - self.wide(up), 4), y1), (end, y1))
        xd = round(xq - S - span, 4)
        xg = round(min(xd - S, Q[ctl.num][0] - S), 4)
        self.wire(n_in, (right, 0.0), (xg, 0.0), (xd, 0.0))
        self.wire(n_in, (xg, 0.0), (xg, Q[ctl.num][1]), Q[ctl.num])
        e = self.put(d, dp, (-1, 0), (xd, 0.0))
        self.wire(n_sys, e, (xq, 0.0))
        self.done |= {(q.key(), p.num) for p in (ctl, drn, src)}
        # the battery at the end of its line
        j2, bp = f["cell"]["part"], f["cell"]["pin"]
        j2.mirror = "y" if j2.pin_out(bp, self.at)[0] > 0 else None
        C = self.set(j2, bp, (round(xq + 5 * S, 4), y1))
        self.wire(n_bat, (xq, y1), C[bp.num])
        self.done.add((j2.key(), bp.num))
        for p in f["cell"]["lows"]:
            if j2.pin_out(p, self.at) == (-1, 0) and C[p.num][1] > y1:
                self.down(j2, p, C[p.num], -1)
        # the shared rail and the regulator, its enable tied round its ground mark
        x = self.rail_row(n_sys, xq, 0.0)
        side = any(d == (-1, 0) for _p, d in f["lows"])
        gap = snap_up(text_w("GND") + 4 * S, S) if side and len(f["vin"]) > 1 else 2 * S
        P = self.set(chip, f["vin"][0], (round(x + gap, 4), 0.0))
        self.wire(n_sys, (x, 0.0), P[f["vin"][0].num])
        for p in f["vin"][1:]:
            self.wire(n_sys, (x, 0.0), (x, P[p.num][1]), P[p.num])
        self.done |= {(chip.key(), p.num) for p in (*f["vin"], f["vout"])}
        v = P[f["vout"].num]
        x = max(self.bank(n_out, self.hung(n_out, but=self.line), v[0], 0.0), round(v[0] + 3 * S, 4))
        self.wire(n_out, v, (x, 0.0), (x, -S))
        self.drop(n_out, (x, -S), (0, -1))
        self.groups = [("USB-C power in" if "TYPE-C" in j.value.upper() or "USB" in j.value.upper()
                        else "Power in", [j]),
                       ("Battery charger", [u]), ("Charge lamp", [t[0] for t in lamp if t[0].ref[:1].upper() == "D"]),
                       ("Battery", [j2]), ("USB or battery", [d, q]), ("Regulator", [chip])]
        if sen:
            self.groups.append(("Battery voltage sense", [t[0][0] for t in sen["legs"]]))
        # a part with every pin on the connector's signals, its supply or ground can only clamp them
        data = {m.id for _p, m in names}
        for s in self.sheet.syms:
            on = [self.net(s, p) for p in s.visible_pins()]
            if s.is_power or s is j or passive_like(s) or _CONNECTOR.match(s.ref) or None in on:
                continue
            if len({n.id for n in on if n.id in data}) > 1 \
                    and all(n.id in data or n is n_in or n.ground or n.low for n in on):
                self.groups.append(("Surge protection", [s]))
        flags = [s for s in self.sheet.syms if s.is_flag]
        if flags:
            self.groups.append(("Supply flags for the rule check", flags))


class _Bridge(_Power):
    """Half-bridges as a textbook stacks them: the supply along the top, the
    high-side transistor over the low-side one with the phase node wired
    between them, and the current shunt under both. Each gate's resistors
    stand on its left, the snubbers and the phase's name on its right.

    Every pair of one supply goes in one drawing, side by side. `find` gives
    up unless each part on a pair's gates has a place here."""

    # -- finding
    def role(self, q: Sym, r: str) -> Net | None:
        """The one net a transistor's pins of a role are on."""
        nets = {id(n): n for n in (self.net(q, p) for p in q_pins(q)[r])}
        return next(iter(nets.values())) if len(nets) == 1 else None

    def upright(self, q: Sym) -> bool:
        """Drawn unturned with its drain on top and its gate where a wire can
        leave it to the left, mirrored if need be."""
        r = q_pins(q)
        ys = {k: [_local_pin(q, p, self.at)[1] for p in r[k]] for k in ("drn", "src")}
        if min(ys["src"]) <= max(ys["drn"]) or any(q.pin_out(p, self.at) != (0, 1) for p in r["src"]) \
                or not any(q.pin_out(p, self.at) == (0, -1) for p in r["drn"]):
            return False
        g, d = r["ctl"][0], q.pin_out(r["ctl"][0], self.at)
        x, xs = _local_pin(q, g, self.at)[0], [_local_pin(q, p, self.at)[0] for p in r["src"]]
        return d[0] != 0 or (d == (0, 1) and (x < min(xs) or x > max(xs)))

    def drive(self, q: Sym) -> dict | None:
        """A gate's own parts: the resistor it is driven through, and the one
        that holds it to its source."""
        g, src = self.role(q, "ctl"), self.role(q, "src")
        if g is None or g.rail:
            return None
        got: dict = {"net": g, "in": None, "hold": None}
        for s, p in g.pins:
            if s is q:
                continue
            if not passive_like(s) or not s.ref.upper().startswith("R"):
                return None
            o, far = _other(self.sheet, s, p)
            slot = "hold" if far is src else "in"
            if far is None or got[slot] is not None or (slot == "in" and (far.rail or not far.names())):
                return None
            got[slot] = (s, p, o, far)
        return got if got["in"] else None

    def snub(self, a: Net, b: Net) -> list | None:
        """Two parts in series from one net down to another."""
        for s, p in sorted(a.pins, key=lambda t: _ref_key(t[0].ref)):
            if not passive_like(s):
                continue
            _q, m = _other(self.sheet, s, p)
            if m is None or m.rail or len(m.pins) != 2:
                continue
            t, tp = next(((u, v) for u, v in m.pins if u is not s), (None, None))
            if t is not None and passive_like(t) and _other(self.sheet, t, tp)[1] is b \
                    and {s.ref[:1].upper(), t.ref[:1].upper()} == {"R", "C"}:
                return [(s, p, a), (t, tp, m)]
        return None

    def ties(self, n: Net) -> list:
        """The net ties on a net: [(part, near pin, far net)]."""
        return [(s, p, _other(self.sheet, s, p)[1]) for s, p in sorted(n.pins, key=lambda t: _ref_key(t[0].ref))
                if passive_like(s) and s.ref.upper().startswith("NT")
                and _other(self.sheet, s, p)[1] is not None]

    def pair(self, h: Sym, lo: Sym) -> dict | None:
        """One half-bridge with what belongs to it."""
        mid, foot = self.role(h, "src"), self.role(lo, "src")
        gates = [self.drive(h), self.drive(lo)]
        if foot is None or None in gates or not mid.names():
            return None
        shunt = None
        if not foot.ground and not foot.low:
            low = [(s, p) for s, p in foot.pins if passive_like(s) and s.ref.upper().startswith("R")
                   and s is not (gates[1]["hold"] or (None,))[0] and _to_low(self.sheet, s, p)]
            if len(low) != 1 or foot.rail:
                return None
            shunt = low[0]
        snubs = [self.snub(self.role(h, "drn"), mid), self.snub(mid, foot)]
        sense = []
        if shunt is not None:
            up = self.ties(foot)
            gnd = _other(self.sheet, *shunt)[1]
            stem = {re.sub(r"(_?P|\+)$", "", m.name()) for _s, _p, m in up}
            down = [t for t in self.ties(gnd) if re.sub(r"(_?N|-)$", "", t[2].name()) in stem]
            if len(up) == 1 and len(down) <= 1 and up[0][2].names():
                sense = [up[0], *down]
        mine = {h, lo, *(g[k][0] for g in gates for k in ("in", "hold") if g[k]),
                *(t[0] for sn in snubs if sn for t in sn), *(t[0] for t in sense)}
        if shunt is not None:
            mine.add(shunt[0])
            if not self.whole(foot, mine) and not foot.names():
                return None
        return {"h": h, "l": lo, "mid": mid, "foot": foot, "gates": gates, "shunt": shunt,
                "snubs": snubs, "sense": sense, "mine": mine}

    def find(self) -> dict | None:
        qs = [s for s in self.sheet.syms if q_pins(s) is not None and q_polarity(s) == "N"
              and passive_like(s) is False]
        qs.sort(key=lambda s: _ref_key(s.ref))
        pairs, top = [], self.role(self.chip, "drn") if q_pins(self.chip) else None
        if top is None or not top.rail or top.ground or top.low:
            return None
        for h in qs:
            mid = self.role(h, "src")
            if self.role(h, "drn") is not top or mid is None or mid.rail:
                continue
            lows = [q for q in qs if q is not h and self.role(q, "drn") is mid]
            if len(lows) != 1 or not self.upright(h) or not self.upright(lows[0]):
                return None
            got = self.pair(h, lows[0])
            if got is None:
                return None
            pairs.append(got)
        if not pairs or pairs[0]["h"] is not self.chip:
            return None
        return {"top": top, "pairs": pairs}

    # -- drawing
    def fet(self, q: Sym, y: float) -> dict:
        """Place a transistor with its middle on x = self.x; its pins' places."""
        r = q_pins(q)
        g = r["ctl"][0]
        q.mirror = None
        xs = [_local_pin(q, p, self.at)[0] for p in r["src"]]
        if q.pin_out(g, self.at)[0] > 0 or (q.pin_out(g, self.at)[1] and _local_pin(q, g, self.at)[0] > max(xs)):
            q.mirror = "y"
        at = (self.x, y, 0.0)
        self.b.place(q, at)
        self.used.add(q.key())
        self.done |= {(q.key(), p.num) for p in q.visible_pins()}
        got = {k: [(*_local_pin(q, p, at), q.pin_out(p, at)) for p in r[k]] for k in r}
        # its name and type right of the wires round it, short of the snubber
        q.text_dx = max(x + d[0] * STUB for x, _y, d in got["drn"]) - self.x + 1.27
        return got

    def drains(self, n: Net, at: list, row: float) -> list[float]:
        """Every drain pin up to a row; where they meet it."""
        xs = []
        for x, y, d in at:
            e = round(x + d[0] * STUB, 4)
            self.wire(n, (x, y), (e, y), (e, row))
            xs.append(e)
        return xs

    def under_gate(self, at: dict) -> float:
        """The row a gate's resistors stand on."""
        x, y, d = at["ctl"][0]
        return round(y + 2 * STUB, 4) if d[1] else y

    def gate_row(self, g: dict, at: dict, foot: float) -> None:
        """A gate's resistors on its left: the one it is driven through in the
        row, the one to its source down to the source's own row."""
        S, n = STUB, g["net"]
        x, y, _d = at["ctl"][0]
        row = self.under_gate(at)
        xh = snap_up(self.x - self.left - 2 * S)
        self.wire(n, (x, y), (x, row), (xh, row))
        if g["hold"]:
            s, p, _o, src = g["hold"]
            end = self.put(s, p, (0, -1), (xh, round(foot - S - _span(s), 4)))
            self.wire(n, (xh, row), (xh, round(foot - S - _span(s), 4)))
            self.wire(src, end, (xh, foot))
        s, p, _o, out = g["in"]
        self.name(n, (round(xh + S / 2, 4), row))
        t = (round(xh - 2 * S, 4), row)
        self.wire(n, (xh, row), t)
        self.port(out, self.put(s, p, (1, 0), t), -1)
        self.drawn.add(n.id)
        self.settle(out, {s})

    def settle(self, n: Net, mine) -> None:
        """A net wired here: whole, or named here and at its other pins."""
        if self.whole(n, mine):
            self.drawn.add(n.id)
        else:
            self.named.add(n.id)
            self.done |= {(s.key(), p.num) for s, p in n.pins if s in mine}

    def stack(self, leg: list, low: Net, x: float, a: float, b: float) -> None:
        """A snubber's two parts from one row down to the next."""
        n, m = leg[0][2], leg[1][2]
        spans = [_span(t[0]) for t in leg]
        gap = snap((b - a - sum(spans)) / 3)
        end = self.put(*leg[0][:2], (0, -1), (x, round(a + gap, 4)))
        self.wire(n, (x, a), (x, round(a + gap, 4)))
        t = (x, round(end[1] + gap, 4))
        self.wire(m, end, t)
        self.name(m, (x, round(end[1] + gap / 2 + TEXT_SIZE / 2, 4)))
        self.drawn.add(m.id)
        self.wire(low, self.put(*leg[1][:2], (0, -1), t), (x, b))

    def draw(self, f: dict) -> None:
        S, top = STUB, f["top"]
        self.x, tops, floor, right = 0.0, [], 0.0, 0.0
        for i, pr in enumerate(f["pairs"]):
            h, lo, mid, foot = pr["h"], pr["l"], pr["mid"], pr["foot"]
            box = [q.body_box(self.at) for q in (h, lo)]
            half = max(max(-b[0], b[2]) for b in box)
            self.left = snap_up(half + S)
            for q, d in zip((h, lo), pr["gates"]):      # a gate's name ends before its pin's number
                g = q_pins(q)["ctl"][0]
                if q.pin_out(g, self.at)[0]:
                    self.left = max(self.left, snap_up(
                        abs(_local_pin(q, g, self.at)[0]) + text_w(d["net"].name()) - 1.5 * S))
            if i:
                g = [d["in"] for d in pr["gates"]]
                need = self.left + 4 * S + max(_span(t[0]) + text_w(t[3].name()) for t in g) + 2 * S
                self.x = snap_up(right + need, S)
            H = self.fet(h, 0.0)
            vm = round(min(y for _x, y, _d in H["drn"]) - 2 * S, 4)
            tops += self.drains(top, H["drn"], vm)
            node = self.row_after(pr["gates"][0], H)
            down = max(-_local_pin(lo, p, self.at)[1] for p in q_pins(lo)["drn"])
            L = self.fet(lo, round(node + 2 * S + down, 4))
            low_x = self.drains(mid, L["drn"], node)
            base = self.row_after(pr["gates"][1], L)
            xt = self.sources(mid, H, node)
            xs = self.sources(foot, L, base)
            self.gate_row(pr["gates"][0], H, node)
            self.gate_row(pr["gates"][1], L, base)
            # the snubbers, right of the pair and its text
            x = snap_up(self.x + self.left + max(self.wide(h), self.wide(lo)) - S, S)
            end = x
            ends = {top.id: [], mid.id: [], foot.id: []}
            for sn, (a, b), (na, nb) in zip(pr["snubs"], ((vm, node), (node, base)), ((top, mid), (mid, foot))):
                if sn:
                    self.stack(sn, nb, x, a, b)
                    ends[na.id].append(x)
                    ends[nb.id].append(x)
                    end = max(end, round(x + max(self.wide(t[0]) for t in sn), 4))
            tops += ends[top.id]
            holds = [snap_up(self.x - self.left - 2 * S)] if pr["gates"][0]["hold"] else []
            tps = [s for s, _p in self.lone(mid) if s.key() not in self.used]
            e = self.points(mid, end, node)
            if tps:       # its text stands over the row, so the name may start under it
                e = round(e - self.half(tps[-1]) + S, 4)
            self.wire(mid, (min([xt, *low_x, *holds]), node), (e, node))
            self.port(mid, (e, node), 1)
            self.settle(mid, pr["mine"] | {s for s, _p in self.lone(mid)})
            holds = [snap_up(self.x - self.left - 2 * S)] if pr["gates"][1]["hold"] else []
            row = [xs, *holds, *ends[foot.id]]
            if pr["shunt"] and foot.names():        # the wire its name stands on, snubber or not
                row.append(round(xs + STUB, 4))
            self.wire(foot, (min(row), base), (max(row), base))
            floor = max(floor, self.foot(pr, xs, base))
            right = max(right, self.b.box[2] if self.b.box else e, e + 2 * S + text_w(mid.name()))
        self.wire(top, (min(tops), vm), (max(tops), vm))
        self.x = 0.0
        mark = max(0.0, min(tops))
        self.wire(top, (mark, vm), (mark, round(vm - S, 4)))
        self.drop(top, (mark, round(vm - S, 4)), (0, -1))
        self.line = [q for pr in f["pairs"] for q in (pr["h"], pr["l"])]
        caps = [leg for leg in self.hung(top, but=()) if len(leg) == 1 and leg[0][0].ref[:1].upper() == "C"]
        x0 = self.b.box[0]
        if caps:
            self.reservoir(top, caps, x0, round(floor + 8 * S, 4), self.b.box[2])
        names = [_phase_name(pr["mid"].name(), i) for i, pr in enumerate(f["pairs"])]
        self.groups = [(nm, sorted(pr["mine"], key=lambda s: _ref_key(s.ref))) for nm, pr in zip(names, f["pairs"])]
        if caps:
            self.groups.append(("Bus capacitors", [leg[0][0] for leg in caps]))

    def row_after(self, g: dict, at: dict) -> float:
        """The row under a transistor its source and its gate's holding
        resistor both come down to."""
        y = max(y for _x, y, _d in at["src"]) + 4 * STUB
        if g["hold"]:
            y = max(y, self.under_gate(at) + 2 * STUB + _span(g["hold"][0]))
        return round(snap_up(y, STUB), 4)

    def sources(self, n: Net, at: dict, row: float) -> float:
        """The source pins joined, and one wire from them down to a row."""
        pts = sorted((x, y) for x, y, _d in at["src"])
        y = round(pts[0][1] + STUB, 4)
        for x, py in pts:
            self.wire(n, (x, py), (x, y))
        self.wire(n, (pts[0][0], y), (pts[-1][0], y))
        x = pts[len(pts) // 2][0]
        self.wire(n, (x, y), (x, row))
        return x

    def foot(self, pr: dict, x: float, y: float) -> float:
        """What stands under a low side: its shunt and the shunt's two sense
        ties, or just the ground mark. How far down it goes."""
        S, foot = STUB, pr["foot"]
        if pr["shunt"] is None:
            self.wire(foot, (x, y), (x, round(y + S, 4)))
            self.drop(foot, (x, round(y + S, 4)), (0, 1))
            return y + 4 * S
        s, p = pr["shunt"]
        low = _other(self.sheet, s, p)[1]
        a = (x, round(y + 3 * S, 4))
        self.wire(foot, (x, y), a)
        end = self.put(s, p, (0, -1), a)
        g = (x, round(end[1] + 2 * S, 4))
        self.wire(low, end, g)
        self.drop(low, g, (0, 1))
        self.name(foot, (round(x + S / 2, 4), y))
        for (t, q, far), n, row in zip(pr["sense"], (foot, low), (a[1] - S, end[1] + S)):
            e = (round(x + 5 * S, 4), round(row, 4))
            self.wire(n, (x, e[1]), e)
            self.port(far, self.put(t, q, (-1, 0), e), 1)
            self.settle(far, {t})
            self.done.add((t.key(), q.num))
        self.settle(foot, pr["mine"])
        return g[1] + 3 * S


class _ClassD(_Power):
    """A class-D amplifier with bridged speakers, drawn as its datasheet does:
    the line input on the left, the chip, then each output straight through its
    inductor to the speaker's connector on the right. A bootstrap capacitor
    stands on the output it lifts, the filter hangs under the speaker's wire.

    The chip's pins are closer together than the rows, so its wires fan out:
    those going up turn off in pin order from the chip outwards, those going
    down in the opposite order, and none crosses another."""

    MARKS = 6      # stubs kept free beside the chip for its supply pins' marks

    # -- finding
    def exact(self, n: Net, parts) -> bool:
        """These parts are all there is on a net, and it stays on this sheet."""
        return {s.key() for s, _p in n.pins} == {s.key() for s in parts} and not (n.hiers or n.globals)

    def rows_of(self, side: int) -> list | None:
        """The chip's nets on one side, top to bottom: [(net, its pins)]."""
        got: list = []
        pins = [p for p in self.chip.visible_pins() if self.chip.pin_out(p, self.at)[0] == side]
        for p in sorted(pins, key=lambda p: _local_pin(self.chip, p, self.at)[1]):
            n = self.net(self.chip, p)
            if n is None:
                continue
            if got and got[-1][0] is n:
                got[-1][1].append(p)
            else:
                got.append((n, [p]))
        for n, own in got:
            if not n.rail and sum(s is self.chip for s, _p in n.pins) != len(own):
                return None            # on two places of the chip
        return got

    def served(self, n: Net) -> dict | None:
        """The one part of a pin on the input side, by where it leads."""
        rest = [(s, p) for s, p in n.pins if s is not self.chip]
        if len(rest) != 1 or not passive_like(rest[0][0]) or not self.exact(n, {self.chip, rest[0][0]}):
            return None
        s, p = rest[0]
        far = _other(self.sheet, s, p)[1]
        if far is None:
            return None
        row = {"net": n, "part": s, "pin": p, "far": far}
        if far.ground or far.low:
            return {**row, "kind": "low"}
        if far.rail:
            return {**row, "kind": "up"} if s.ref[:1].upper() == "R" else None
        jacks = [(j, q) for j, q in far.pins if _CONNECTOR.match(j.ref)]
        if s.ref[:1].upper() != "C" or len(jacks) != 1 or not self.exact(far, {s, jacks[0][0]}) \
                or len(far.pins) != 2:
            return None
        return {**row, "kind": "in", "jack": jacks[0]}

    def outlet(self, i: int, sigs: list) -> dict | None:
        """One output: its bootstrap capacitor, its inductor, its filter, its plug."""
        n, pins = sigs[i]
        boot = coil = None
        for s, p in n.pins:
            if s is self.chip:
                continue
            q, far = _other(self.sheet, s, p) if passive_like(s) else (None, None)
            kind = s.ref[:1].upper()
            if far is None or far.rail or far.ground or far.low:
                return None
            if kind == "C" and boot is None:
                k = next((k for k in (i - 1, i + 1) if 0 <= k < len(sigs) and sigs[k][0] is far), None)
                if k is None or not self.exact(far, {self.chip, s}):
                    return None
                boot = {"part": s, "pin": p, "net": far, "pins": sigs[k][1], "up": k < i, "at": k}
            elif kind == "L" and coil is None:
                coil = {"part": s, "pin": p, "net": far}
            else:
                return None
        if boot is None or coil is None or not self.exact(n, {self.chip, boot["part"], coil["part"]}):
            return None
        m = coil["net"]
        legs = sorted(self.legs(m), key=len)
        plugs = [(s, p) for s, p in m.pins if _CONNECTOR.match(s.ref)]
        if len(plugs) != 1 or not self.exact(m, {coil["part"], plugs[0][0], *(leg[0][0] for leg in legs)}):
            return None
        return {"net": n, "pins": pins, "boot": boot, "coil": coil, "out": m, "legs": legs, "plug": plugs[0], "at": i}

    def find(self) -> dict | None:
        if self.odd:
            return None
        right, left = self.rows_of(1), self.rows_of(-1)
        if right is None or left is None:
            return None
        # the outputs, two and two to a plug
        sigs = [r for r in right if not r[0].rail]
        outs = [self.outlet(i, sigs) for i, (n, _p) in enumerate(sigs)
                if any(s.ref[:1].upper() == "L" for s, _q in n.pins)]
        if len(outs) < 2 or len(outs) % 2 or None in outs \
                or {i for o in outs for i in (o["at"], o["boot"]["at"])} != set(range(len(sigs))):
            return None
        pairs = list(zip(outs[::2], outs[1::2]))
        for a, b in pairs:
            j, pins = a["plug"][0], a["plug"][0].visible_pins()
            if b["plug"][0] is not j or len(pins) != 2 or j.mirror or j.at[2] \
                    or any(j.pin_out(p, self.at) != (-1, 0) for p in pins) \
                    or _local_pin(j, a["plug"][1], self.at)[1] >= _local_pin(j, b["plug"][1], self.at)[1]:
                return None
        if len({a["plug"][0].key() for a, _b in pairs}) != len(pairs):
            return None
        # what serves the other side
        rows = []
        for n, pins in left:
            if n.ground or n.low:
                continue
            got = self.served(n)
            if got is None:
                if n.rail:
                    continue           # a supply from elsewhere: its mark
                return None
            rows.append({**got, "pins": pins})
        ins = [r for r in rows if r["kind"] == "in"]
        if not 1 <= len(ins) <= 2 or len({r["part"].key() for r in rows}) != len(rows):
            return None
        j = ins[0]["jack"][0]
        ys = [_local_pin(j, r["jack"][1], self.at)[1] for r in ins]
        own = {q.num for r in ins for q in (r["jack"][1],)}
        if any(r["jack"][0] is not j for r in ins) or ys != sorted(set(ys)) or j.mirror or j.at[2] \
                or len({j.pin_out(q, self.at) for q in j.visible_pins()}) != 1 \
                or not j.pin_out(j.visible_pins()[0], self.at)[0]:
            return None
        for q in j.visible_pins():
            m = self.net(j, q)
            if q.num not in own and (m is None or not (m.ground or m.low)):
                return None
        return {"pairs": pairs, "rows": rows, "ins": ins, "jack": j, "feed": self.feed_in(right)}

    def feed_in(self, right: list) -> dict | None:
        """The plug that brings the output stage's supply, and what stands on it."""
        ups = {n.id: n for n, _p in right if n.rail and not (n.ground or n.low)}
        if len(ups) != 1:
            return None
        n = next(iter(ups.values()))
        jacks = [(s, p) for s, p in n.pins if _CONNECTOR.match(s.ref) and len(s.visible_pins()) == 2
                 and not s.mirror and not s.at[2] and s.pin_out(p, self.at)[0] and _to_low(self.sheet, s, p)]
        if len(jacks) != 1:
            return None
        self.line = [self.chip, jacks[0][0]]
        legs = [leg for leg in self.hung(n) if len(leg) == 1]
        if not legs:
            return None
        legs.sort(key=lambda g: g[0][0].ref[:1].upper() != "D")      # the clamp first, by the plug
        return {"net": n, "plug": jacks[0], "legs": legs}

    # -- drawing
    def runs(self, side: int, rows: list) -> tuple[list, float]:
        """Wires from the chip's pins to rows further apart, rows [(net, pins, y)]:
        [(net, points)], and the x where every row runs free."""
        S, edge = STUB, self.edge[side]
        ups, downs, out = [], [], []
        for n, pins, y in rows:
            ys = [_local_pin(self.chip, p, self.at)[1] for p in pins]
            j = round(edge + side * S, 4)
            for v in ys[:-1] if y > ys[0] else ys[1:]:
                out.append((n, [(edge, v), (j, v)]))
            if len(ys) > 1:
                out.append((n, [(j, ys[0]), (j, ys[-1])]))
            v = ys[-1] if y > ys[0] else ys[0]
            (ups if y <= v else downs).append((v, y, n))
        ups.sort(key=lambda t: t[0])
        downs.sort(key=lambda t: -t[0])
        end = round(edge + side * (self.MARKS + max(len(ups), len(downs))) * S, 4)
        for way in (ups, downs):
            for k, (v, y, n) in enumerate(way):
                x = round(edge + side * (self.MARKS + k) * S, 4)
                out.append((n, [(edge, v), (x, v), (x, y), (end, y)]))
        return out, end

    def nudge(self, side: int, rows: list) -> float:
        """How far to move the rows, all together, so that none starts in line
        with the end of another net's pin wire: the eye reads the two as one.
        Half a step always clears the pins, at the cost of a small jog."""
        S = STUB
        for d in (0.0, S, -S, 2 * S, -2 * S, 3 * S, -3 * S):
            flat = [(n, a[1], min(a[0], b[0]), max(a[0], b[0]))
                    for n, pts in self.runs(side, [(n, p, round(y + d, 4)) for n, p, y in rows])[0]
                    for a, b in zip(pts, pts[1:]) if a[1] == b[1] and a[0] != b[0]]
            if not any(a[0] is not b[0] and a[1] == b[1] and max(a[2], b[2]) - min(a[3], b[3]) < 3 * S - 0.01
                       for i, a in enumerate(flat) for b in flat[i + 1:]):
                return d
        return S / 2

    def fan(self, side: int, rows: list) -> float:
        """Draw those wires; the x where every row runs free."""
        out, end = self.runs(side, rows)
        for n, pts in out:
            self.wire(n, *pts)
        self.done |= {(self.chip.key(), p.num) for _n, pins, _y in rows for p in pins}
        return end

    def deep(self, legs: list) -> float:
        """How far under its row the longest leg reaches, its ground mark too."""
        return max([(len(g) + 1) * STUB + sum(_span(t[0]) for t in g) for g in legs], default=0.0) + 3 * STUB

    def draw(self, f: dict) -> None:
        S, chip = STUB, self.chip
        self.b.place(chip, self.at)
        self.used.add(chip.key())
        self.outputs(f["pairs"])
        self.inputs(f)
        self.groups = [("Class-D amplifier", [chip]),
                       ("Line input", [f["jack"], *(r["part"] for r in f["ins"])])]
        for i, (a, b) in enumerate(f["pairs"]):
            mine = [t["part"] for o in (a, b) for t in (o["boot"], o["coil"])]
            mine += [t[0] for o in (a, b) for leg in o["legs"] for t in leg] + [a["plug"][0]]
            self.groups.append((_speaker_name(a["out"].name(), b["out"].name(), i, len(f["pairs"])), mine))
        if f["feed"]:
            self.feed_row(f["feed"], self.b.box[0], self.b.box[2], snap(self.b.box[1] - 14 * S, S))

    def outputs(self, pairs: list) -> None:
        S, outs = STUB, [o for pr in pairs for o in pr]
        # each row clears the filter of the one above it, and both bootstraps between
        ys = [0.0]
        for a, b in zip(outs, outs[1:]):
            boots = [_span(o["boot"]["part"]) for o, up in ((a, False), (b, True)) if o["boot"]["up"] is up]
            ys.append(round(ys[-1] + snap_up(max(self.deep(a["legs"]), sum(boots) + 2 * S), S), 4))
        mid = snap(ys[-1] / 2, S)
        for o, y in zip(outs, ys):
            o["y"] = round(y - mid, 4)
        rows = []
        for o in outs:
            bt = o["boot"]
            bt["y"] = round(o["y"] + (-1 if bt["up"] else 1) * _span(bt["part"]), 4)
            rows += [(o["net"], o["pins"], o["y"]), (bt["net"], bt["pins"], bt["y"])]
        d = self.nudge(1, rows)
        for o in outs:
            o["y"], o["boot"]["y"] = round(o["y"] + d, 4), round(o["boot"]["y"] + d, 4)
        x0 = self.fan(1, [(n, p, round(y + d, 4)) for n, p, y in rows])
        xb = round(x0 + snap_up(max(text_w(n.name()) for n, _p, _y in rows), S) + 2 * S, 4)
        xl = round(xb + max(self.wide(o["boot"]["part"]) for o in outs), 4)
        for o in outs:
            y, bt, coil, m = o["y"], o["boot"], o["coil"], o["out"]
            self.put(bt["part"], bt["pin"], (0, 1 if bt["up"] else -1), (xb, y))
            self.wire(bt["net"], (x0, bt["y"]), (xb, bt["y"]))
            self.wire(o["net"], (x0, y), (xb, y), (xl, y))
            self.name(bt["net"], (round(x0 + S, 4), bt["y"]))
            self.name(o["net"], (round(x0 + S, 4), y))
            self.drawn |= {o["net"].id, bt["net"].id}
            o["x"] = self.put(coil["part"], coil["pin"], (-1, 0), (xl, y))[0]
            self.name(m, (round(o["x"] + S, 4), y))
        xc = round(max(o["x"] + snap_up(text_w(o["out"].name()), S) for o in outs) + 2 * S, 4)
        xe = xc
        for o in outs:
            x = xc
            for leg in o["legs"]:
                self.leg(leg, x, o["y"], round(o["y"] + S, 4))
                x = round(x + self.pitch(leg), 4)
            xe = max(xe, x)
        for a, b in pairs:
            j, p = a["plug"]
            q = b["plug"][1]
            lift = (_local_pin(j, q, self.at)[1] - _local_pin(j, p, self.at)[1]) / 2
            tips = self.set(j, p, (round(xe + 2 * S, 4), snap((a["y"] + b["y"]) / 2 - lift, S)))
            for o, pin in ((a, p), (b, q)):
                self.wire(o["out"], (o["x"], o["y"]), (xe, o["y"]), (xe, tips[pin.num][1]), tips[pin.num])
                self.drawn.add(o["out"].id)

    def inputs(self, f: dict) -> None:
        S, rows = STUB, f["rows"]
        y = 0.0
        for i, r in enumerate(rows):
            y = round(y + (0 if not i else 6 * S if r["kind"] == "up" else 4 * S), 4)
            r["y"] = y
        mid = snap(y / 2, S)
        for r in rows:
            r["y"] = round(r["y"] - mid, 4)
        d = self.nudge(-1, [(r["net"], r["pins"], r["y"]) for r in rows])
        for r in rows:
            r["y"] = round(r["y"] + d, 4)
        x0 = self.fan(-1, [(r["net"], r["pins"], r["y"]) for r in rows])
        xp = round(x0 - snap_up(max(text_w(r["net"].name()) for r in rows), S) - S, 4)
        ends = []
        for r in rows:
            n, y, far = r["net"], r["y"], r["far"]
            self.wire(n, (x0, y), (xp, y))
            self.name(n, (round(xp + S, 4), y))
            self.drawn.add(n.id) if not n.rail else None
            e = r["end"] = self.put(r["part"], r["pin"], (1, 0), (xp, y))
            ends.append(e[0])
            if r["kind"] == "low":
                self.port(far, e, -1)
            elif r["kind"] == "up":
                up = (round(e[0] - S, 4), y)
                self.wire(far, e, up)
                self.drop(far, up, (0, -1))
        # the plug, its pins between the rows they feed
        j, ins = f["jack"], f["ins"]
        xv = round(min(ends) - 2 * S - snap_up(max(text_w(r["far"].name()) for r in ins), S), 4)
        j.mirror = "y" if j.pin_out(ins[0]["jack"][1], self.at)[0] < 0 else None
        ly = [_local_pin(j, r["jack"][1], self.at)[1] for r in ins]
        top = snap((ins[0]["y"] + ins[-1]["y"]) / 2 - (ly[-1] - ly[0]) / 2, S)
        tips = self.set(j, ins[0]["jack"][1], (round(xv - (self.MARKS + 1) * S, 4), top))
        for r in ins:
            tip = tips[r["jack"][1].num]
            self.wire(r["far"], r["end"], (xv, r["y"]), (xv, tip[1]), tip)
            self.name(r["far"], (round(xv + S, 4), r["y"]))
            self.drawn.add(r["far"].id)

    def feed_row(self, w: dict, x: float, right: float, y: float) -> None:
        """The supply's plug and everything across it, in a row over the amplifier."""
        S, n, (j, p) = STUB, w["net"], w["plug"]
        j.mirror = "y" if j.pin_out(p, self.at)[0] < 0 else None
        x = snap_up(x - j.body_box(self.at)[0], S)
        tips = self.set(j, p, (x, y))
        self.ground(j, p, tips, 1)
        self.done.add((j.key(), p.num))
        first = round(x + 4 * S, 4)
        self.wire(n, (x, y), (round(snap_up(first, S) + S, 4), y))
        self.reservoir(n, w["legs"], first, y, max(right, first + self.wide(w["legs"][0][0][0])))
        clamps = [g[0][0] for g in w["legs"] if g[0][0].ref[:1].upper() != "C"]
        caps = [g[0][0] for g in w["legs"] if g[0][0].ref[:1].upper() == "C"]
        self.groups.append(("Power in", [j, *clamps]))
        if caps:
            self.groups.append(("Supply capacitors", caps))


def _speaker_name(a: str, b: str, i: int, many: int) -> str:
    """A bridged output's heading, from what its two nets' names share."""
    stem = re.split(r"[_\W]+", os.path.commonprefix([a, b]).upper().split("/")[-1].strip("_"))[-1]
    for side, word in (("R", "Right speaker"), ("L", "Left speaker")):
        if stem in (side, "OUT" + side, "SPK" + side, word.split()[0].upper()):
            return word
    return "Speaker" if many == 1 else f"Speaker {i + 1}"


def _phase_name(net: str, i: int) -> str:
    """A half-bridge's heading, from its output net's last letter when it has one."""
    m = re.search(r"(?:PH(?:ASE)?|OUT|SW)_?([A-CU-W1-4])$", net.upper().split("/")[-1])
    return f"Phase {m.group(1)}" if m else f"Half-bridge {i + 1}"


def _layout_bridge(sheet: Sheet, parts: list[Sym]) -> _Bridge | None:
    """A sheet's half-bridges as one block, or None."""
    for q in parts:
        if q_pins(q) is None:
            continue
        m = _Bridge(sheet, q)
        f = m.find()
        if f is not None:
            m.draw(f)
            m.b.keys = [n.id for n in sheet.nets if not n.rail and any(s in m.b.syms for s, _p in n.pins)]
            return m
    return None


def _layout_power(sheet: Sheet, chip: Sym) -> _Power | None:
    """A converter and its main power path as one block; None if any part of
    the shape is missing."""
    if chip.mirror or chip.at[2]:
        return None
    for kind in (_Power, _Boost, _Share, _ClassD):
        m = kind(sheet, chip)
        f = m.find()
        if f is not None:
            break
    else:
        return None
    m.draw(f)
    m.b.keys = [n.id for n in sheet.nets if not n.rail and any(s in m.b.syms for s, _p in n.pins)]
    return m


def redraw(sheet: Sheet, power_base: int = 9000, crossless: bool = False) -> tuple[str, dict]:
    """The sheet's new text and a report. Raises LayoutError to leave it alone.

    `crossless` (the site's copy): a named net is never wired across another
    net's wire, it is labelled instead; only a net with no name to label it
    by may still cross. Over 57 boards the redraw's own wiring put 1 to 7
    crossings on 42 sheets whose source drew none.

    Wires are first kept out of the room in front of each pin a name may need
    (`FRONT`). That can push a wire round to where a pin that ends up labelled
    after all puts its name on it, so when any name lands on another net's
    wire, the sheet is drawn again without that room and the drawing with fewer
    names on wires or on each other is kept."""
    text, rep, base = _redraw_once(sheet, power_base, True, crossless)
    if not rep["name_hits"] or not sheet.path.exists():
        return text, rep, base
    try:
        alt = _redraw_once(Sheet(sheet.path), power_base, False, crossless)
    except LayoutError:
        return text, rep, base
    return alt if alt[1]["name_hits"] < rep["name_hits"] else (text, rep, base)


def _feed_links(sheet: Sheet) -> list[Net]:
    """The nets a supply's name alone makes a rail that join one part to the
    next: two pins, one of them a two-pin part's, a local name, no power
    symbol. rf-load's 12V_IN and 12V_F run from the 12 V jack to the fuse to
    the diode, and drawn as rails they left the three in three places."""
    return [n for n in sheet.nets
            if n.rail and not (n.ground or n.power or n.globals or n.hiers or n.flags)
            and len(n.pins) == 2 and n.pins[0][0] is not n.pins[1][0]
            and any(passive_like(s) for s, _p in n.pins)
            and all(passive_like(s) or _CONNECTOR.match(s.ref) for s, _p in n.pins)]


def _name_hits(dr: Drawing, sheet: Sheet) -> int:
    """Names on another net's wire, once a net, and pairs of names on each other."""
    ids: dict = {}
    for n in sheet.nets:
        for nm in n.names():
            ids.setdefault(nm, set()).add(n.id)
    hits, boxes = 0, []
    on: set = set()
    for k, lb in enumerate(dr.labels):
        d = {0: (1, 0), 180: (-1, 0), 90: (0, -1), 270: (0, 1)}[lb["ang"]]
        off = PORT_TEXT[lb["kind"]]
        at = (lb["at"][0] + d[0] * off, lb["at"][1] + d[1] * off)
        if lb["kind"] == "label":
            # where KiCad draws it, 1.1 mm off the wire: a box centred on the
            # wire counted the wrong row and kept the drawing with more
            box = label_text_box(lb["name"], at, lb["just"], lb["ang"] in (90, 270))
        else:
            box = text_box(lb["name"], at, lb["just"], lb["ang"] in (90, 270))
        boxes.append(box)
        mine = ids.get(lb["name"], set())
        # only cells the text covers, not ones it reaches toward
        cx0, cy0 = math.ceil(box[0] / G), math.ceil(box[1] / G)
        cx1, cy1 = math.floor(box[2] / G), math.floor(box[3] / G)
        for x in range(cx0, cx1 + 1):
            for y in range(cy0, cy1 + 1):
                for w in (dr.hwires.get((x, y)), dr.vwires.get((x, y))):
                    if w is not None and w not in mine:
                        on.add((k, w))
    # a name once for each net it lies on, as the lint counts it: counted a
    # cell at a time, rf-plasma's CTRL_ESTOP_OK along one wire weighed 11 and
    # kept the drawing with five more names across wires
    hits = len(on)
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                hits += 1
    return hits


def _inlets(sheet: Sheet, cols: list[list[Block]]) -> dict:
    """What to draw another way round so an input reads left to right, by
    symbol key.

    A connector in the first of several columns whose value says it is an
    input, that leads into a series part (a fuse, a resistor) with every
    signal pin pointing left: its line runs out to the left, away from what
    it feeds. mains-psu's inlet stood right of its own fuse. It is flipped
    (value: None). A generic connector symbol has its pins on the left
    wherever it is used, and boards seldom give its nets a direction, so only
    the value tells an input from an output: flipped as well, pcb-0017-a's
    speaker outputs stood left of the amplifier with their filters running
    back round them.

    A choke after it with one end from the inlet and one end going on, on
    each of its sides: the line comes in and leaves on the same side. It gets
    a quarter turn and a column of its own (value: the pins the inlet feeds,
    which go left). A transformer has both inlet pins on one side, a choke
    drawn across has them both on its left: neither is touched."""
    out: dict = {}
    if len(cols) < 2:
        return out

    def nets(b):
        return {n.id for s in b.syms for p in s.visible_pins()
                if (n := sheet.pin_net.get((s.key(), p.num))) is not None and not n.rail}

    for b in cols[0]:
        s, at = b.parts[0]
        if s.ref != b.title or not _CONNECTOR.match(s.ref):
            continue
        if not _INPUT.search(s.value) or _OUTPUT.search(s.value) or not any(
                passive_like(o) and not s_vertical(o, a) for o, a in b.parts[1:]):
            continue
        if {s.pin_out(p, at) for p in s.visible_pins()
                if (s.key(), p.num) in sheet.pin_net} != {(-1, 0)}:
            continue
        out[s.key()] = None
        mine = nets(b)
        for c in (c for col in cols[1:] for c in col):
            k, kat = c.parts[0]
            pins = k.visible_pins()
            if k.ref != c.title or not _CHOKE.match(k.ref) or len(pins) != 4:
                continue
            ends = [sheet.pin_net.get((k.key(), p.num)) for p in pins]
            if any(n is None or n.rail for n in ends) or len({n.id for n in ends}) != 4:
                continue
            fed = {p.num for p, n in zip(pins, ends) if n.id in mine}
            sides = sorted((k.pin_out(p, kat), p.num in fed) for p in pins)
            if sides == [((-1, 0), False), ((-1, 0), True), ((1, 0), False), ((1, 0), True)]:
                out[k.key()] = fed
    return out


def _through(s: Sym, fed: set) -> tuple[float, str | None]:
    """The (angle, mirror) that stands a choke's pins up and down with the FED
    ones on the left, the lowest numbered of them on top."""
    first = min(fed, key=lambda n: (len(n), n))
    for ang in (90.0, 270.0):
        for mirror in (None, "x", "y"):
            s.mirror = mirror
            at = {p.num: _local_pin(s, p, (0.0, 0.0, ang)) for p in s.visible_pins()}
            if (max(at[n][0] for n in fed) < min(at[n][0] for n in at if n not in fed)
                    and at[first][1] == min(y for _x, y in at.values())):
                return ang, mirror
    raise LayoutError(f"{s.ref}: no turn puts its fed pins on the left")


def _choke_drop(sheet: Sheet, col: list[Block], choke: Block, faced: dict) -> float:
    """How far below the top of its column a turned choke starts: its first
    fed pin a stub under the lane below the inlet's parts, so the line runs in
    level and drops onto the pin instead of down past the pin's number."""
    k, kat = choke.parts[0]
    fed = [p for p in k.visible_pins() if p.num in faced[k.key()]]
    pin = min(fed, key=lambda p: _local_pin(k, p, kat)[1])
    net = sheet.pin_net[(k.key(), pin.num)]
    y = 0.0
    for b in col:
        rows = [_local_pin(s, p, at)[1] for s, at in b.parts[1:] for p in s.visible_pins()
                if sheet.pin_net.get((s.key(), p.num)) is net]
        if rows:
            lane = y + min(rows) - b.box[1] + 2 * STUB
            return max(0.0, snap_up(lane + STUB - (_local_pin(k, pin, kat)[1] - choke.box[1])))
        y += b.box[3] - b.box[1] + BLOCK_GAP
    return 0.0


def _redraw_once(sheet: Sheet, power_base: int, fronts: bool,
                 crossless: bool = False, faced: dict | None = None) -> tuple[str, dict]:
    """One drawing of the sheet. FACED: what to draw another way round (see
    `_inlets`); None finds it, on the site's copy only."""
    used: set = set()
    for s in sheet.syms:
        if faced and s.key() in faced:
            if faced[s.key()] is None:
                s.mirror = None if s.mirror == "y" else "y"
            else:
                ang, s.mirror = _through(s, faced[s.key()])
                s.at = (*s.at[:2], ang)
    if crossless:
        for n in _feed_links(sheet):
            n.rail = False
    dr = Drawing(sheet, power_base)
    parts = [s for s in sheet.syms if not s.is_power and not passive_like(s)
             and len(s.visible_pins()) > 1]
    parts.sort(key=lambda s: _ref_key(s.ref))

    # a chip that watches a string of cells is one block, with what serves it
    mon = None
    if crossless:
        for s in parts:
            mon = (_layout_monitor(sheet, s) or _layout_front(sheet, s)
                   or _layout_power(sheet, s))
            if mon is not None:
                break
        mon = mon or _layout_bridge(sheet, parts)
        if mon is not None:
            used |= mon.used
    drawn = mon.drawn if mon is not None else set()
    free = [s for s in parts if s.key() not in used]
    owners = {s.key(): s for s in free}      # its own bank is drawn; others stand alone

    # who decouples what: passives between a supply and ground
    banks: dict = defaultdict(list)
    banks_left = []
    for s in sorted((s for s in sheet.syms if passive_like(s) and not s.is_power),
                    key=lambda s: _ref_key(s.ref)):
        a, b = s.visible_pins()
        na, nb = sheet.pin_net.get((s.key(), a.num)), sheet.pin_net.get((s.key(), b.num))
        if s.key() in used or na is None or nb is None or not (na.rail and nb.rail):
            continue
        if na.ground == nb.ground and na.low == nb.low:
            continue
        # the lower of the two at the bottom: GND over -2V5A, +2V5A over both
        under = nb.ground if na.level == nb.level else nb.level < na.level
        top, bot, rail, gnd = (a, b, na, nb) if under else (b, a, nb, na)
        used.add(s.key())
        own = _bank_owner(sheet, s, gnd if rail.ground else rail, owners)
        item = (s, top, bot, rail, gnd)
        if own is not None:
            banks[own.key()].append(item)
        else:
            banks_left.append(item)

    links = _layout_links(sheet, used)
    # a passive across two of a part's own signal pins (an op-amp's
    # feedback) is kept for that part: in ref order electrometer CP201, a
    # guard coupon on SUM1, took U201's R201/C201 into its own column and
    # the TIA loop was left to labels. Nothing else changes hands.
    kept = {}
    for p in free:
        for k in _feedback(sheet, p):
            kept.setdefault(k, p.key())
    # a stage's loads are stood over its collectors, not run out from its side
    stages = []
    for a, b, rise in _stage_pairs(sheet, free):
        loads = _stage_loads(sheet, a, b, used)
        if loads is not None:
            used.update(loads["keys"])
            if loads["link"] is not None:
                used.add(loads["link"][0].key())
        stages.append((a, b, rise, loads))
    blocks = []
    for p in free:
        hold = {k for k, o in kept.items() if o != p.key()} - used
        used |= hold
        blocks.append(_layout_part(sheet, p, used, banks))
        used -= hold
    # the nets of those loops, whose pins in one block are wired there
    loop_nets = {sheet.pin_net[(s.key(), q.num)].id for s in sheet.syms
                 if s.key() in kept for q in s.visible_pins()
                 if (s.key(), q.num) in sheet.pin_net}
    # a pair of transistors (shared gate, shared source) side by side, as one
    by_part = {b.syms[0].key(): b for b in blocks}
    for grp in _pair_groups(sheet, free):
        members = [by_part.pop(s.key()) for s in grp]
        by_part[grp[0].key()] = _join_blocks(members, sheet)
    # a stage and the one it drives, once one dual part, left to right
    for a, b, rise, loads in stages:
        if a.key() in by_part and b.key() in by_part:
            ba, bb = by_part.pop(a.key()), by_part.pop(b.key())
            by_part[a.key()] = (_join_blocks([ba, bb], sheet, rise) if loads is None
                                else _join_stage(sheet, a, b, ba, bb, loads))
            fed = _feeder(sheet, by_part[a.key()], by_part) if loads is not None else None
            if fed is not None:
                key, dx, dy = fed
                _put_block(by_part[a.key()], by_part.pop(key), dx, dy)
        elif loads is not None:
            raise LayoutError(f"{a.ref}: its stage's loads have no block")
    if mon is not None:
        by_part[mon.chip.key()] = mon.b
    blocks = [by_part[p.key()] for p in parts if p.key() in by_part]
    blocks += _layout_leftovers(sheet, used, banks_left)
    if links is not None:
        blocks.append(links)
    singles = _layout_singles(sheet, used)

    # columns, wrapped so the page stays landscape
    cols = _block_order(blocks, sheet)
    if faced is None and crossless and sheet.path.exists():
        turn = _inlets(sheet, cols)
        if turn:
            return _redraw_once(Sheet(sheet.path), power_base, fronts, crossless, turn)
    chokes = [b for col in cols for b in col if (faced or {}).get(b.syms[0].key())]
    if chokes:
        cols = [[b for b in col if b not in chokes] for col in cols]
        cols = [c for c in [cols[0], chokes, *cols[1:]] if c]
    under = _under_path(cols, mon)
    if under:
        cols = [[mon.b], *under]
    area = sum((b.box[2] - b.box[0] + BLOCK_GAP) * (b.box[3] - b.box[1] + BLOCK_GAP)
               for b in blocks) or 1.0
    max_h = max(area ** 0.5 / 1.2, max((b.box[3] - b.box[1] for b in blocks), default=0.0))
    x = 0.0
    top = 0.0
    bottom = 0.0
    moves = []
    for i, col in enumerate(cols):
        if under and i == 1:         # the rest in a row below the power path
            x, top = 0.0, bottom
        y = top
        if chokes and col is chokes:
            y += _choke_drop(sheet, cols[0], col[0], faced)
        col_w = 0.0
        for b in col:
            h = b.box[3] - b.box[1]
            w = b.box[2] - b.box[0]
            if y > top and y + h > top + max_h:
                x = snap(x + col_w + BLOCK_GAP, 2.54)
                y = top
                col_w = 0.0
            moves.append((b, snap(x - b.box[0], 2.54), snap(y - b.box[1], 2.54)))
            col_w = max(col_w, w)
            y += h + BLOCK_GAP
            bottom = max(bottom, y)
        x = snap(x + col_w + BLOCK_GAP * 1.5, 2.54)

    placed_all = []
    for b, dx, dy in moves:
        for s, at in b.parts:
            s.new_at = (round(at[0] + dx, 4), round(at[1] + dy, 4), at[2])
            s.placed = True
            placed_all.append(s)
    if singles is not None:
        for s, at in singles.parts:
            s.new_at = (round(at[0], 4), round(at[1] + snap(bottom, 2.54) + 12.7, 4), at[2])
            s.placed = True
            placed_all.append(s)
        bottom = snap(bottom, 2.54) + 30.48

    for s in sheet.syms:
        if not s.is_power and not s.placed:
            raise LayoutError(f"{s.ref} wasn't placed")

    # fields and obstacles
    fields: dict = {}
    for s in placed_all:
        dr.block_box(s.body_box(), "body", pad=0.0)
    for s in placed_all:
        fields[s.uuid] = _field_spots(s)
        for name, (fx, fy, just) in fields[s.uuid].items():
            txt = s.ref if name == "Reference" else s.value
            dr.block_text(txt, (fx, fy), just, fixed=False)
    for s in placed_all:
        for p in s.visible_pins():
            _clear_pin_way(dr, s, p)
    _reserve_pins(dr, sheet)
    if not fronts:
        dr.fronts.clear()
        dr.front_level.clear()
        dr.front_left.clear()

    # block-owned wires and drops, then rail pins on parts
    for b, dx, dy in moves:
        for op in b.ops:
            if op[0] == "wire":
                _, net, p, q2 = op
                dr.wire(net, (p[0] + dx, p[1] + dy), (q2[0] + dx, q2[1] + dy))
    for b, dx, dy in moves:
        for op in b.ops:
            if op[0] == "drop":
                _, net, p, d = op
                dr.drop(net, (round(p[0] + dx, 4), round(p[1] + dy, 4)), d)
            elif op[0] == "name":
                _, net, p, _d = op
                at = (round(p[0] + dx, 4), round(p[1] + dy, 4))
                dr.nodes[cell(at)] = net.id
                dr.labels.append({"kind": "label", "name": net.locals[0], "at": at, "ang": 0,
                                  "just": "left", "shape": ""})
                dr.block_text(net.locals[0], (at[0], at[1] - 1.27), "left")
                net.anchored = True

    wired = {"labelled": [], "wired": 0}
    # supply pins on parts: a stub and the rail's symbol; side by side they share one
    rail_pins_done = set(mon.done) if mon is not None else set()
    for s in parts:
        rail_pins = [p for p in s.visible_pins()
                     if (s.key(), p.num) in sheet.pin_net
                     and (s.key(), p.num) not in rail_pins_done
                     and sheet.pin_net[(s.key(), p.num)].rail]
        for grp in _merge_rail_pins(s, rail_pins, sheet):
            net = sheet.pin_net[(s.key(), grp[0].num)]
            d = s.pin_out(grp[0])
            ends = []
            for p in grp:
                a = s.pin_page(p)
                e = (round(a[0] + d[0] * STUB, 4), round(a[1] + d[1] * STUB, 4))
                dr.wire(net, a, e)
                ends.append(e)
                rail_pins_done.add((s.key(), p.num))
            if len(ends) > 1:
                dr.wire(net, ends[0], ends[-1])
            dr.drop(net, ends[len(ends) // 2], d)

    # passives' rail pins that the strips didn't take (series parts that end on a rail)
    for s in sheet.syms:
        if s.is_power:
            continue
        for p in s.visible_pins():
            n = sheet.pin_net.get((s.key(), p.num))
            if n is None or not n.rail or (s.key(), p.num) in rail_pins_done:
                continue
            c = cell(s.pin_page(p))
            if c in dr.nodes or c in dr.hwires or c in dr.vwires:
                continue
            a = s.pin_page(p)
            d = s.pin_out(p)
            e = (round(a[0] + d[0] * STUB, 4), round(a[1] + d[1] * STUB, 4))
            dr.wire(n, a, e)
            dr.drop(n, e, d)

    # signal nets: shortest first, inside blocks before between them
    owner = {}
    for b, _dx, _dy in moves:
        for s in b.syms:
            owner[s.key()] = id(b)
    signals = [n for n in sheet.nets if not n.rail and n.id not in drawn]

    def spread(n):
        cs = [cell(s.pin_page(p)) for s, p in n.pins] or [(0, 0)]
        return (max(c[0] for c in cs) - min(c[0] for c in cs)) + \
               (max(c[1] for c in cs) - min(c[1] for c in cs))

    signals.sort(key=lambda n: (len({owner.get(s.key()) for s, _p in n.pins}) > 1,
                                spread(n), n.name()))

    all_cells = list(dr.blocked) + list(dr.pin_cells) + list(dr.hwires) + list(dr.vwires)
    if all_cells:
        bx0 = min(c[0] for c in all_cells) - 12
        by0 = min(c[1] for c in all_cells) - 12
        bx1 = max(c[0] for c in all_cells) + 12
        by1 = max(c[1] for c in all_cells) + 12
    else:
        bx0, by0, bx1, by1 = 0, 0, 10, 10
    bound = (bx0, by0, bx1, by1)
    # nets that keep labels get their stubs first, so wires go round the text
    for n in sheet.nets:
        if n.id in drawn and n.names() and not n.anchored:
            _name_tree(dr, n, n.pins)
    to_route = []
    islands_to_route = []
    for n in signals:
        if not n.pins:
            continue
        if mon is not None and n.id in mon.named:
            wired["labelled"].append(n.name())
            _stub_labels(dr, n, [(s, p) for s, p in n.pins if (s.key(), p.num) not in mon.done])
            continue
        blocks_on = {owner.get(s.key()) for s, _p in n.pins}
        if len(n.pins) >= 2 and not (len(n.pins) > MAX_LABEL_PINS and len(blocks_on) > 1):
            to_route.append((n, len(blocks_on) > 1))
            continue
        if not n.names():
            raise LayoutError(f"{n.pins[0][0].ref}.{n.pins[0][1].num}: unnamed lone pin")
        wired["labelled"].append(n.name())
        # too big to wire across blocks, but the pins it has in one block are
        # wired there and named once: electrometer's SUM1 is on seven pins in
        # four blocks, and U201's -IN, R201, C201 and R202, side by side,
        # each carried a label of their own instead of the TIA's loop
        by_block: dict = defaultdict(list)
        for s, p in n.pins:
            by_block[owner.get(s.key())].append((s, p))
        islands = [g for k, g in by_block.items()
                   if k is not None and len(g) >= 2 and n.id in loop_nets]
        inland = {sp for g in islands for sp in g}
        _stub_labels(dr, n, [sp for sp in n.pins if sp not in inland])
        _drop_crossed_names(dr, n)
        for g in islands:
            islands_to_route.append((n, g))
    for n, g in islands_to_route:
        missed = _route_net(dr, n, bound, 160.0 / G + 60, 4, only=g,
                            keep_cross=0 if crossless else None)
        got = [sp for sp in g if sp not in missed]
        if len(got) >= 2:
            # the wired island is named once, off the pin with the most room
            kind, name = _first_name(n)
            best = None
            for s, p in got:
                try:
                    cost = _plan_stub(dr, n, s, p, kind, name)[0]
                except LayoutError:
                    continue
                if best is None or cost < best[0]:
                    best = (cost, (s, p))
            missed = missed + [best[1] if best is not None else got[0]]
        else:
            missed = g
        for s, p in missed:
            _stub_label(dr, n, s, p)
        _drop_crossed_names(dr, n)
    for n, between in to_route:
        max_cost = (MAX_WIRE_MM if between else 160.0) / G + 60
        cap = MAX_CROSSINGS if between else 4
        missed = _route_net(dr, n, bound, max_cost, cap,
                            keep_cross=0 if crossless and n.names() else None)
        wired["wired"] += 1
        got = [(s, p) for s, p in n.pins if (s, p) not in missed]
        if missed and not n.names():
            raise LayoutError(f"net of {n.pins[0][0].ref}.{n.pins[0][1].num} has no "
                              "name and couldn't be wired")
        if len(got) >= 2:
            _name_tree(dr, n, got)
        elif got:
            missed = missed + got
        if missed:
            wired["labelled"].append(n.name())
        missed = _join_facing(dr, n, missed)
        for s, p in missed:
            _stub_label(dr, n, s, p)
        _drop_crossed_names(dr, n)

    # names with nothing to hang on (a net with only labels and flags)
    for n in sheet.nets:
        if not n.anchored and n.names() and not n.pins and not n.flags:
            raise LayoutError(f"net {n.name()} has a name but no pins")

    # power flags in a row: a rail's symbol and its flag on one wire
    flag_y = snap(bottom, 2.54) + 12.7
    fx = 0.0
    for n in sheet.nets:
        if not n.flags:
            continue
        for fl in n.flags:
            a = (fx, flag_y)
            b = (fx + 7.62, flag_y)
            dr.wire(n, a, b)
            dr.drop(n, a, (0, 1) if n.low else (-1, 0))
            pin = fl.pins[0] if fl.pins else None
            lx, ly = (pin.lx, pin.ly) if pin else (0.0, 0.0)
            ox, oy = sr.to_page(lx, ly, (0.0, 0.0, 0.0), None)
            fl.new_at = (round(b[0] - ox, 4), round(b[1] - oy, 4), 0.0)
            fl.placed = True
            fields[fl.uuid] = {"Value": (b[0] + 1.27, b[1] - 5.08, "left")}
            fx = snap(fx + 25.4 + text_w(n.name()), 2.54)

    # power symbols with nothing left on them keep their net alive
    for n in sheet.nets:
        if n.power and not n.anchored:
            if not n.pins and not n.flags:
                raise LayoutError(f"rail {n.name()}: power symbol on nothing")

    _settle_text(dr, fields, placed_all)
    dr.notes_at = snap(flag_y + (12.7 if fx else 0.0), 2.54)
    text = _write(sheet, dr, fields, placed_all)
    _self_check(sheet, text)
    report = {"parts": len(placed_all), "blocks": len(blocks),
              "wired_nets": wired["wired"], "labelled_nets": sorted(set(wired["labelled"])),
              "power_symbols_added": dr.power_i - power_base,
              "name_hits": _name_hits(dr, sheet)}
    if mon is not None and mon.tucked:
        report["tucked"] = mon.tucked
    if isinstance(mon, _Power):
        report["power_path"] = True
    return text, report, dr.power_i


def _partition(sheet: Sheet) -> dict:
    """frozenset of (ref, unit, pin) per net, with the net's label names."""
    out = {}
    for n in sheet.nets:
        pins = frozenset((s.ref, s.unit, p.num) for s, p in n.pins)
        if pins:
            out[pins] = set(n.names())
    return out


def _self_check(old: Sheet, text: str) -> None:
    """The sheet's own connectivity, before the slower kicad-cli gate."""
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / old.path.name
        p.write_text(text, encoding="utf-8")
        new = Sheet(p)
    a, b = _partition(old), _partition(new)
    if a.keys() != b.keys():
        gone = [sorted(x)[:6] for x in a.keys() - b.keys()][:4]
        made = [sorted(x)[:6] for x in b.keys() - a.keys()][:4]
        raise LayoutError(f"self-check: nets differ; were {gone}; now {made}")
    for k, names in a.items():
        if not names <= b[k]:
            raise LayoutError(f"self-check: {sorted(k)[:3]} lost names {names - b[k]}")


def _passive_rows(b) -> tuple[float, float]:
    """The rows a level two-pin part's text goes on, above and below it:
    3.05 mm off its middle, or clear of its body where that is taller. An
    LED's arrows and bar reach 3.05 mm, so text that far off sat half on
    them, its own name over its own symbol."""
    cy = (b[1] + b[3]) / 2
    room = TEXT_H / 2 + TEXT_PAD
    return (round(min(cy - 3.05, b[1] - room), 4),
            round(max(cy + 3.05, b[3] + room), 4))


def _field_spots(s: Sym) -> dict:
    """Where Reference and Value go, by how the part sits."""
    b = s.body_box(notes=NOTES_IN_FIELD_BOX)
    if passive_like(s):
        pins = s.visible_pins()
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if s.pin_out(pins[0])[0] == 0:   # vertical: text to the right
            x = snap(cx + 1.27 + 1.27)
            return {"Reference": (x, round(cy - 1.27, 4), "left"),
                    "Value": (x, round(cy + 1.27, 4), "left")}
        up, dn = _passive_rows(b)
        return {"Reference": (round(cx, 4), up, None),
                "Value": (round(cx, 4), dn, None)}
    return {"Reference": (round(b[0], 4), round(b[1] - 1.91, 4), "left"),
            "Value": (round(b[0], 4), round(b[3] + 1.91, 4), "left")}


# ------------------------------------------------------------------------- text

class Boxes:
    """Boxes on the page, found by bucket."""
    SIZE = 10.0

    def __init__(self):
        self.buckets: dict = defaultdict(list)

    def _keys(self, b):
        for x in range(int(b[0] // self.SIZE), int(b[2] // self.SIZE) + 1):
            for y in range(int(b[1] // self.SIZE), int(b[3] // self.SIZE) + 1):
                yield (x, y)

    def add(self, b) -> None:
        for k in self._keys(b):
            self.buckets[k].append(b)

    def hits(self, b, pad: float = TEXT_PAD) -> float:
        """How much of the box, padded, lies on what's there, and REAL_HIT
        more for each thing the box itself lies on. By area alone a wire,
        0.1 mm wide, cost a name less to cross than the margin round a
        label it only came near, so where every spot touched something
        the name went onto the wire."""
        area = 0.0
        seen = set()
        g = (b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad)
        for k in self._keys(g):
            for o in self.buckets.get(k, ()):
                w = min(g[2], o[2]) - max(g[0], o[0])
                h = min(g[3], o[3]) - max(g[1], o[1])
                if w > 0 and h > 0 and o not in seen:
                    seen.add(o)
                    area += max(w * h, 0.05)
                    if min(b[2], o[2]) > max(b[0], o[0]) and min(b[3], o[3]) > max(b[1], o[1]):
                        area += REAL_HIT
        return area


def _part_field_places(s: Sym) -> list[dict]:
    """Where a part's Reference and Value may go, the usual place first."""
    b = s.body_box(notes=NOTES_IN_FIELD_BOX)
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    usual = _field_spots(s)
    out = [usual]
    if s.text_dx is not None:        # a drawing that left room for them beside the part
        x = round(cx + s.text_dx, 4)
        out.insert(0, {"Reference": (x, round(cy - 1.27, 4), "left"),
                       "Value": (x, round(cy + 1.27, 4), "left")})
    if passive_like(s):
        if s.pin_out(s.visible_pins()[0])[0] == 0:
            rx, lx = snap(cx + 2.54), snap(cx - 2.54)
            # half a step further out the text ends off the grid, clear of a
            # wire on it: pcb-0007-a's R201, its value ending on the line of
            # the wire beside it, had only spots that touched the wire or ran
            # onto the connector
            sides = ((rx, "left"), (lx, "right"),
                     (round(rx + OFF_GRID, 4), "left"), (round(lx - OFF_GRID, 4), "right"))
            for dy in (0.0, -2.54, 2.54, -5.08, 5.08):
                for x, j in sides:
                    out.append({"Reference": (x, round(cy - 1.27 + dy, 4), j),
                                "Value": (x, round(cy + 1.27 + dy, 4), j)})
        else:
            up, dn = _passive_rows(b)
            for dx in (0.0, 2.54, -2.54, 5.08, -5.08):
                x = round(cx + dx, 4)
                out.append({"Reference": (x, up, None), "Value": (x, dn, None)})
                out.append({"Reference": (x, round(up - 2.54, 4), None), "Value": (x, up, None)})
                out.append({"Reference": (x, dn, None), "Value": (x, round(dn + 2.54, 4), None)})
        return out
    x0, y0, x1, y1 = b
    spots = [(x0, y0 - 1.91, "left"), (x1, y0 - 1.91, "right"), (x0, y1 + 1.91, "left"),
             (x0 - 1.27, y0 - 1.91, "right"), (x1 + 1.27, y1 + 1.91, "left"),
             (x0, y0 - 7.62, "left"), (x0, y1 + 7.62, "left"),
             (x1, y1 + 1.91, "right"), (x0, y0 - 4.45, "left"), (x1, y0 - 4.45, "right"),
             (x0, y1 + 4.45, "left"), (x1, y1 + 4.45, "right"), (x1 + 1.27, y0, "left"),
             (x0 - 1.27, y0, "right"), (x1 + 1.27, y1, "left"), (x0 - 1.27, y1, "right")]
    spots = [(round(x, 4), round(y, 4), j) for x, y, j in spots]
    for r in spots:
        for v in spots:
            if r != v:
                out.append({"Reference": r, "Value": v})
    return out


def _power_text_places(c: dict) -> list[tuple]:
    """Where a power symbol's name may go, the usual place first."""
    x, y = c["pin"]
    d = c["d"]
    out = [c["text"]]
    if d[1]:
        ty = c["text"][1]
        far = round(ty + d[1] * 2.54, 4)
        mid = round(y + d[1] * 3.81, 4)
        out += [(round(x + 2.54, 4), mid, "left"), (round(x - 2.54, 4), mid, "right"),
                (x, far, None)]
        out += [(round(x + 2.54, 4), ty, "left"), (round(x - 2.54, 4), ty, "right")]
    else:
        # lifted off its row like a label first, centred on it next (where
        # the lift would print it on a label's ink), the rows either side of
        # it after: two rails facing each other on one row (precision-daq's
        # AVDD and GND) need a whole row's step to clear
        tx, ty, just = c["text"]
        out += [(tx, y, just), (tx, round(y + LABEL_LIFT, 4), just),
                (tx, round(ty - 2.54, 4), just), (tx, round(ty + 2.54, 4), just),
                (tx, round(y - 2.54, 4), just), (tx, round(y + 2.54, 4), just),
                (round(tx + d[0] * 2.54, 4), ty, just)]
        # and centred over or under the glyph, where the lifted name, past
        # its tip, reads as the next part's (`_stray_mark`)
        gx = round(x + d[0] * 2.54, 4)
        out += [(gx, round(y - 2.54, 4), None), (gx, round(y + 2.54, 4), None)]
    return out


def _clone_glyph(c: dict) -> tuple:
    """A placed power symbol's glyph, as schem_lint boxes it; its pin's
    point where the symbol has no drawing to box."""
    if not hasattr(c["proto"], "body_box") or "at" not in c:
        x, y = c.get("at", c["text"])[:2]
        return (x, y, x, y)
    return tuple(c["proto"].body_box(at=c["at"], notes=False))


def _stray_mark(box, own, others) -> bool:
    """A power name not clearly nearer its own glyph (by WIRED_OWN) than
    another part's body or pin tip, or another rail's glyph, reads as naming
    that: pd-trigger's sideways GND marks printed past their tips, U1's by
    J1's no-connects and D1's by R14 (schem_lint's mark_stray)."""
    mine = _box_gap(box, own)
    lined = _in_line(box, own)
    return any(_box_gap(box, o) < mine + WIRED_OWN for o in others
               if not _own_tip(o, own) and not (lined and not _in_line(box, o)))


def _in_line(box, other) -> bool:
    """schem_lint's `_lined_up`: a box across the other's middle, across
    or down; a power name so in line with its glyph reads as its own."""
    cx, cy = (other[0] + other[2]) / 2, (other[1] + other[3]) / 2
    return box[0] <= cx <= box[2] or box[1] <= cy <= box[3]


def _own_tip(o, glyph) -> bool:
    """A pin tip (a point box) on a mark's glyph is the pin the mark stands
    on, not another part's: pd-trigger's J1 GND, flagged by its own pin."""
    return o[0] == o[2] and o[1] == o[3] and _box_gap(o, glyph) <= 0.05


def _settle_text(dr: Drawing, fields: dict, placed: list[Sym]) -> None:
    """Everything is drawn: put each movable piece of text where it is clearest.
    Bodies, wires and names on wires stay; these go round them, and each other."""
    ob = Boxes()
    for s in placed:
        ob.add(tuple(s.body_box(notes=NOTES_IN_FIELD_BOX)))
        for box in s.note_boxes():
            ob.add(box)
        for box in pin_number_boxes(s):
            ob.add(box)
    for box in dr.power_boxes + dr.fixed_text:
        ob.add(box)
    for steps in dr.wires.values():
        for a, b in steps:
            pa, pb = pos(a), pos(b)
            ob.add((min(pa[0], pb[0]) - 0.05, min(pa[1], pb[1]) - 0.05,
                    max(pa[0], pb[0]) + 0.05, max(pa[1], pb[1]) + 0.05))
    inks = Boxes()
    for box in dr.fixed_text:
        inks.add(box)
    # what a power name must sit clearly nearer its own glyph than
    near = []
    for s in placed:
        if s.is_power:
            continue
        near.append((None, tuple(s.body_box(notes=False))))
        for p in s.visible_pins():
            px, py = s.pin_page(p)
            near.append((None, (px, py, px, py)))
    glyphs = [_clone_glyph(c) for c in dr.clones]
    for k, c in enumerate(dr.clones):
        near.append((c["proto"].value, glyphs[k]))
    for k, c in enumerate(dr.clones):
        own = glyphs[k]
        others = [b for v, b in near if v != c["proto"].value]
        best = None
        for i, place in enumerate(_power_text_places(c)):
            box = text_box(c["proto"].value, place[:2], place[2])
            if i == 0 and c["d"][1] == 0 and inks.hits(box, pad=INK_CLEAR):
                # lifted only where its ink clears: a name's ink runs past
                # its box, and an underscore further, so 0.17 mm between
                # boxes printed rf-plasma's GND across PA_C_R1 above it;
                # left on its row, it touched the label below instead
                continue
            # a name read as another part's costs what lying on a thing does
            score = ob.hits(box) + (REAL_HIT if _stray_mark(box, own, others) else 0.0)
            if inks.hits(box, pad=INK_CLEAR):
                # ink meeting a label's reads as one word: pcb-0021-a's +SYS
                # beside LBO, where every other spot cost a little more
                score += REAL_HIT
            if best is None or score < best[0] - 1e-9:
                best = (score, place, box)
            if score == 0:
                break
        c["text"] = best[1]
        ob.add(best[2])
        inks.add(best[2])
    # parts with least room first would be better; ref order keeps it the same each run
    for s in placed:
        if s.uuid not in fields:
            continue
        best = None
        for place in _part_field_places(s):
            boxes = []
            for name, (x, y, just) in place.items():
                txt = s.ref if name == "Reference" else s.value
                boxes.append(text_box(txt, (x, y), just))
            score = sum(ob.hits(b) for b in boxes)
            if len(boxes) == 2 and _overlap(boxes[0], boxes[1]):
                score += 100.0
            if best is None or score < best[0] - 1e-9:
                best = (score, place, boxes)
            if score == 0:
                break
        fields[s.uuid] = best[1]
        for b in best[2]:
            ob.add(b)


def _overlap(a, b) -> bool:
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


# ---------------------------------------------------------------------- output

def _rewrite_symbol(s: Sym, spots: dict | None) -> str:
    """The symbol's text at its new place: only Reference and Value show."""
    t = s.text
    head_end = t.find("(property")
    head = t[:head_end]
    at = s.new_at
    head = re.sub(r'\(at \S+ \S+(?: \S+)?\)',
                  f'(at {fmt(at[0])} {fmt(at[1])} {fmt(at[2])})', head, count=1)
    if passive_like(s):
        head = re.sub(r'\s*\(mirror \S+\)', "", head)
    elif s.mirror != s.mirror0:      # turned upright by a flip
        head = re.sub(r'\s*\(mirror \S+\)', "", head)
        if s.mirror:
            head = re.sub(r'(\(at \S+ \S+ \S+\))', rf'\1 (mirror {s.mirror})', head, count=1)
    head = re.sub(r'\(fields_autoplaced \S+\)', "(fields_autoplaced no)", head)
    body = t[head_end:]
    out, last = [], 0
    for h, a, b in forms(body):
        if h != "property":
            continue
        out.append(body[last:a])
        m = re.match(r'\(property\s+"((?:[^"\\]|\\.)*)"\s+"((?:[^"\\]|\\.)*)"', body[a:b])
        name, val = m.group(1), m.group(2)
        val = val.replace('\\"', '"').replace("\\\\", "\\")
        spot = (spots or {}).get(name)
        hide = name not in ("Reference", "Value") or spot is None
        if s.is_flag and name == "Value":
            hide = True
        if s.is_power and name == "Reference":
            hide = True
        if spot is None:
            spot = (at[0], at[1], None)
        out.append(_property_form(name, val, spot[:2], spot[2], hide, at[2]))
        last = b
    out.append(body[last:])
    return head + "".join(out)


def _wire_runs(dr: Drawing) -> tuple[list, list]:
    """Unit steps -> straight runs broken at every pin, bend and tee, and the
    junctions a tee needs. (Pins only connect at a wire's end.)"""
    runs, junctions = [], []
    for nid, steps in sorted(dr.wires.items()):
        adj = defaultdict(set)
        for a, b in steps:
            lo, hi = a, b
            dx = (hi[0] > lo[0]) - (hi[0] < lo[0])
            dy = (hi[1] > lo[1]) - (hi[1] < lo[1])
            c = lo
            while c != hi:
                n = (c[0] + dx, c[1] + dy)
                adj[c].add(n)
                adj[n].add(c)
                c = n
        stops = set()
        for c, ns in adj.items():
            if len(ns) != 2:
                stops.add(c)
            else:
                u, v = sorted(ns)
                if (u[0] == v[0]) != (c[0] == u[0]) or (u[1] == v[1]) != (c[1] == u[1]):
                    stops.add(c)
            if c in dr.pin_only:
                stops.add(c)
        for c, ns in adj.items():
            if len(ns) >= 3:
                junctions.append(c)
            elif c in dr.pin_only and len(ns) == 2:
                junctions.append(c)
        done = set()
        for c in sorted(stops):
            for n in sorted(adj[c]):
                if (c, n) in done:
                    continue
                d = (n[0] - c[0], n[1] - c[1])
                cur = n
                while cur not in stops:
                    cur = (cur[0] + d[0], cur[1] + d[1])
                done.add((c, n))
                back = (cur[0] - d[0], cur[1] - d[1])
                done.add((cur, back))
                runs.append((c, cur))
        # a closed loop has no stops: nothing we draw makes one
    return runs, junctions


def _write(sheet: Sheet, dr: Drawing, fields: dict, placed: list[Sym]) -> str:
    dr.pin_only = set(dr.power_pins)
    for fl in (s for s in sheet.syms if s.is_flag and s.new_at):
        for p in fl.pins:
            dr.pin_only.add(cell(fl.pin_page(p)))
    for s in placed:
        for p in s.visible_pins():
            dr.pin_only.add(cell(s.pin_page(p)))
    # labels and power pins sit on wires too: they don't need a wire end, but a
    # power symbol's pin does
    for s, p in sheet.nc_pins:
        dr.ncs.append(s.pin_page(p))
    runs, junctions = _wire_runs(dr)

    keep = []
    last = sheet.body[0]
    sym_i = 0
    stem = sheet.path.stem
    note_y = dr.notes_at
    for h, a, b in sheet.top_forms:
        keep.append(sheet.text[last:a])
        last = b
        if h in ("text", "text_box"):
            # its parts have moved: a note lands on them if it stays put
            form, note_y = _move_note(sheet.text[a:b], h, note_y)
            keep.append(form)
            continue
        if h == "symbol":
            s = sheet.syms[sym_i]
            sym_i += 1
            if s.is_power and not s.is_flag:
                continue    # its clones stand in for it
            keep.append(_rewrite_symbol(s, fields.get(s.uuid)))
        elif h in ("wire", "junction", "label", "global_label", "hierarchical_label",
                   "no_connect"):
            continue
        else:
            keep.append(sheet.text[a:b])
    tail = sheet.text[last:]

    new = [_clone_text(c["proto"], c["ref"], c["at"], c["text"][:2], c["text"][2], stem, c["n"])
           for c in dr.clones]
    for i, (a, b) in enumerate(runs):
        pa, pb = pos(a), pos(b)
        new.append(f'(wire (pts (xy {fmt(pa[0])} {fmt(pa[1])}) (xy {fmt(pb[0])} {fmt(pb[1])})) '
                   f'(stroke (width 0) (type default)) (uuid "{_uuid(stem, "w", a, b)}"))')
    for c in sorted(set(junctions)):
        p = pos(c)
        new.append(f'(junction (at {fmt(p[0])} {fmt(p[1])}) (diameter 0) (color 0 0 0 0) '
                   f'(uuid "{_uuid(stem, "j", c)}"))')
    for lb in dr.labels:
        at = lb["at"]
        name = q(lb["name"])
        sh = f'(shape {lb["shape"] or "passive"}) ' if lb["kind"] != "label" else ""
        just = "left bottom" if lb["kind"] == "label" and lb["just"] == "left" else \
            "right bottom" if lb["kind"] == "label" else lb["just"]
        new.append(f'({lb["kind"]} {name} {sh}(at {fmt(at[0])} {fmt(at[1])} {lb["ang"]}) '
                   f'(effects (font (size 1.27 1.27)) (justify {just})) '
                   f'(uuid "{_uuid(stem, "l", lb["kind"], lb["name"], at)}"))')
    for p in dr.ncs:
        new.append(f'(no_connect (at {fmt(p[0])} {fmt(p[1])}) '
                   f'(uuid "{_uuid(stem, "nc", p)}"))')
    # new items go before sheet_instances, where KiCad writes its drawing items
    joined = "".join(keep).rstrip()
    m = re.search(r'\(sheet_instances', joined)
    block = "\n\t".join(new)
    if m:
        joined = joined[:m.start()] + block + "\n\t" + joined[m.start():]
    else:
        tail = "\n\t" + block + "\n" + tail
    return _hide_two_pin_numbers(sheet.text[:sheet.body[0]] + joined + tail, sheet)


def _move_note(form: str, kind: str, y: float) -> tuple[str, float]:
    """A note, moved to the left edge with its top at y: the form, and the y
    below it."""
    head = re.match(r'\(\s*' + kind + r'\s+"((?:[^"\\]|\\.)*)"', form)
    at = re.compile(r'\(at \S+ \S+(?: \S+)?\)').search(form, head.end())
    if at is None:
        return form, y
    size = re.search(r'\(font\s*(?:\(face "[^"]*"\)\s*)?\(size (\S+) (\S+)\)', form)
    fs = float(size.group(1)) if size else 1.27
    lines = head.group(1).split("\\n")
    w = max(len(ln) for ln in lines) * fs * TEXT_W / 1.27
    if kind == "text_box":
        box = re.search(r'\(size (\S+) (\S+)\)', form[at.end():])
        h = float(box.group(2)) if box else len(lines) * fs * 1.7
        ax, ay = 0.0, y
    else:
        h = len(lines) * fs * 1.7
        just = re.search(r'\(justify ([^()]*)\)', form)
        just = just.group(1).split() if just else []
        ax = w if "right" in just else 0.0 if "left" in just else w / 2
        ay = y + h if "bottom" in just else y if "top" in just else y + h / 2
    x, ay = snap(ax), snap(ay)
    return (form[:at.start()] + f'(at {fmt(x)} {fmt(ay)} 0)' + form[at.end():],
            snap_up(y + h + 2.54))


def _hide_two_pin_numbers(text: str, sheet: Sheet) -> str:
    """A resistor doesn't need its pins' numbers or names printed (imported
    symbols name theirs 1 and 2); the embedded symbol says so. Polarity marks are
    in the graphics, so diodes lose nothing."""
    ids = {s.lib_id for s in sheet.syms if not s.is_power and passive_like(s)}
    m = re.search(r"\(lib_symbols", text)
    if not m or not ids:
        return text
    for _h, a, b in forms(text, m.start()):
        block = text[a:b]
        out, last = [], 0
        inner_start = block.find("(symbol")
        for h2, c, d in forms(block, inner_start, len(block) - 1):
            mm = re.match(r'\(symbol\s+"([^"]+)"', block[c:d])
            if h2 == "symbol" and mm and mm.group(1) in ids:
                f = block[c:d]
                f2 = re.sub(r'\(pin_numbers[^()]*(\(hide [^()]*\))?[^()]*\)\s*', "", f, count=1)
                head = re.match(r'\(symbol\s+"[^"]+"', f2)
                f2 = re.sub(r'\(pin_names[^()]*(\([^()]*\)[^()]*)*\)\s*', "", f2, count=1)
                f2 = f2[:head.end()] + " (pin_numbers (hide yes)) (pin_names (hide yes))" \
                    + f2[head.end():]
                out.append(block[last:c])
                out.append(f2)
                last = d
        out.append(block[last:])
        return text[:a] + "".join(out) + text[b:]
    return text


# ------------------------------------------------------------------ dual parts

_DUAL_ROLE = {"B": "ctl", "G": "ctl", "C": "drn", "D": "drn", "E": "src", "S": "src"}


def _dual_halves(sym) -> list[dict] | None:
    """The two transistors of a dual part drawn in one body, from its parsed
    library symbol: each half's pins by role and its own lines, or None when
    the symbol isn't exactly that. Which pins make one transistor is read off
    the drawing (the lines that touch), never guessed from pin numbers."""
    subs = [s for s in sr._kids(sym, "symbol")]
    held = [s for s in subs if sr._kids(s, "pin")]
    drawn = [k for s in subs for k in s[2:] if isinstance(k, list)
             and str(sr._tok(k[0])) not in ("pin", "rectangle")]
    if len(held) != 1 or any(str(sr._tok(k[0])) != "polyline" for k in drawn):
        return None
    pins = []
    for p in _lib_pins(sym):
        role = _DUAL_ROLE.get(p.name.strip().upper())
        if role is None or p.hidden:
            return None
        a = math.radians(p.ang)
        pins.append((p, role, (round(p.lx + p.length * math.cos(a), 3),
                               round(p.ly + p.length * math.sin(a), 3))))
    if len(pins) != 6:
        return None
    lines = [[tuple(q) for q in sr._pts(k)] for k in drawn]

    def on(c, pts):
        for a, b in zip(pts, pts[1:]):
            long = math.dist(a, b)
            if long < 1e-6:
                continue
            t = ((c[0] - a[0]) * (b[0] - a[0]) + (c[1] - a[1]) * (b[1] - a[1])) / long ** 2
            t = min(1.0, max(0.0, t))
            if math.dist(c, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))) < 0.05:
                return True
        return False

    group = list(range(len(lines)))
    for i, a in enumerate(lines):
        for j in range(i):
            if any(on(c, lines[j]) for c in a) or any(on(c, a) for c in lines[j]):
                gi, gj = group[i], group[j]
                group = [gj if g == gi else g for g in group]
    halves = []
    for g in sorted(set(group)):
        own = [ln for ln, k in zip(lines, group) if k == g]
        mine = {role: (p, tip) for p, role, tip in pins if any(on(tip, ln) for ln in own)}
        n = sum(1 for _p, _r, tip in pins if any(on(tip, ln) for ln in own))
        if n != 3 or set(mine) != {"ctl", "drn", "src"}:
            return None
        halves.append({"pins": mine, "lines": own})
    if len(halves) != 2 or len({h["pins"][r][0].num for h in halves for r in h["pins"]}) != 6:
        return None
    halves.sort(key=lambda h: min(_ref_num(h["pins"][r][0].num) for r in h["pins"]))
    return halves


def _dual_unit(half: dict) -> tuple[list, dict] | None:
    """One half redrawn as a transistor of its own: base or gate on the left,
    collector or drain at the top, emitter or source at the bottom. (lines,
    {pin number: (x, y, angle, length)}), or None if its shape isn't known."""
    ctl, ctl_in = half["pins"]["ctl"]
    drn, src = half["pins"]["drn"][0], half["pins"]["src"][0]
    if drn.lx != src.lx or drn.ly * src.ly >= 0 or {drn.ang, src.ang} != {90.0, 270.0}:
        return None
    # the bar the base's lead ends on, a plain upright line
    lead = [ln for ln in half["lines"] if ctl_in in (ln[0], ln[-1])]
    if len(lead) != 1:
        return None
    end = lead[0][-1] if lead[0][0] == ctl_in else lead[0][0]
    bars = [ln for ln in half["lines"] if len(ln) == 2 and ln[0][0] == ln[1][0] == end[0]
            and min(ln[0][1], ln[1][1]) <= end[1] <= max(ln[0][1], ln[1][1])]
    if len(bars) != 1 or bars[0][0][0] == drn.lx:
        return None
    sx = 1 if drn.lx > end[0] else -1
    sy = 1 if drn.ly > src.ly else -1

    def turn(c):
        return (round(sx * (c[0] - end[0]), 3) + 0.0, round(sy * c[1], 3) + 0.0)

    lines = [[turn(c) for c in ln] for ln in half["lines"] if ln is not lead[0]]
    lines.append([(-2.54, 0.0), (0.0, 0.0)])
    out = {ctl.num: (-5.08, 0.0, 0, 2.54)}
    for p in (drn, src):
        x, y = turn((p.lx, p.ly))
        if any(abs(v / G - round(v / G)) > 1e-6 for v in (x, y)):
            return None
        out[p.num] = (x, y, 270 if y > 0 else 90, p.length)
    return lines, out


def _split_duals(path: Path) -> list[str]:
    """Draw each dual transistor that shares one body as its two transistors.
    In one body the halves face opposite ways, so whichever way the part is
    turned one of them reads right to left: pd-trigger's HV_OK stage and the
    stage it drives ran back and forth through Q1. As two units each can have
    its base on the left. The units are set below the page, each pin tied by a
    wire to where it was, so the nets stay as they were for the redraw, which
    places the parts and draws every wire afresh. Returns the parts split;
    the caller checks the netlist."""
    text = path.read_text(encoding="utf-8")
    root = sexpdata.loads(text)
    block = sr._kid(root, "lib_symbols")
    units = {}
    for s in (sr._kids(block, "symbol") if block else []):
        halves = _dual_halves(s)
        drawn = [_dual_unit(h) for h in halves] if halves else [None]
        if None not in drawn:
            units[str(sr._tok(s[1]))] = drawn
    sheet = Sheet(path)
    todo = [s for s in sheet.syms if s.lib_id in units and not s.is_power]
    if not todo:
        return []
    used = {s.lib_id for s in todo}
    edits, extra = [], []        # (start, end, text) in the sheet, and its new wires
    low = snap(max(c[1] for s in sheet.syms for c in [s.at]) + 254.0, 2.54)
    x = 50.8
    lib = next(f for f in sheet.top_forms if f[0] == "lib_symbols")
    for h, a, b in forms(text, lib[1] + 1, lib[2] - 1):
        m = re.match(r'\(symbol\s+"([^"]+)"', text[a:b])
        if h != "symbol" or not m or m.group(1) not in used:
            continue
        short = m.group(1).split(":")[-1]
        inner = [f for f in forms(text, a + 1, b - 1) if f[0] == "symbol"]
        pin_text = {}
        for _h, c, d in inner:
            for hp, e, f in forms(text, c + 1, d - 1):
                if hp == "pin":
                    num = re.search(r'\(number\s+"([^"]*)"', text[e:f]).group(1)
                    pin_text[num] = text[e:f]
        new = []
        for i, (lines, pins) in enumerate(units[m.group(1)], 1):
            parts = []
            for ln in lines:
                pts = " ".join(f"(xy {fmt(px)} {fmt(py)})" for px, py in ln)
                fill = "outline" if len(ln) > 2 and ln[0] == ln[-1] else "none"
                parts.append(f"(polyline (pts {pts}) (stroke (width 0) (type default)) "
                             f"(fill (type {fill})))")
            for num, (px, py, ang, long) in pins.items():
                t = re.sub(r'\(at [^)]*\)', f"(at {fmt(px)} {fmt(py)} {ang})",
                           pin_text[num], count=1)
                parts.append(re.sub(r'\(length [^)]*\)', f"(length {fmt(long)})", t, count=1))
            new.append(f'(symbol "{short}_{i}_1" ' + " ".join(parts) + ")")
        edits.append((inner[0][1], inner[-1][2], "\n".join(new)))
    spans = [(a, b) for h, a, b in sheet.top_forms if h == "symbol"]
    moved = {}
    for s, (a, b) in zip(sheet.syms, spans):
        if s not in todo:
            continue
        old = {p.num: s.pin_page(p) for p in s.pins}
        forms_ = []
        for i, (_lines, pins) in enumerate(units[s.lib_id], 1):
            t = re.sub(r'\(at [^)]*\)', f"(at {fmt(x)} {fmt(low)} 0)", s.text, count=1)
            t = re.sub(r'\s*\(mirror \S+\)', "", t, count=1)
            t = re.sub(r'\(unit \d+\)', f"(unit {i})", t)
            cut = [(c, d) for hp, c, d in forms(t, 1, len(t) - 1) if hp == "pin"
                   and re.match(r'\(pin\s+"([^"]*)"', t[c:d]).group(1) not in pins]
            for c, d in reversed(cut):
                t = t[:c] + t[d:]
            if i > 1:
                t = t.replace(f'"{s.uuid}"', f'"{_uuid(s.uuid, "unit", i)}"', 1)
            forms_.append(t)
            for num, (px, py, _ang, _long) in pins.items():
                to = (round(x + px, 4), round(low - py, 4))
                moved[cell(old[num])] = to
                extra.append((old[num], to))
            x += 25.4
        edits.append((a, b, "\n\t".join(forms_)))
    # a no-connect flag goes with its pin
    ncs = set()
    for h, a, b in sheet.top_forms:
        if h == "no_connect":
            c = cell([float(v) for v in re.search(r'\(at (\S+) ([^\s)]+)', text[a:b]).groups()])
            if c in moved:
                ncs.add(c)
                edits.append((a, b, re.sub(r'\(at [^)]*\)', f"(at {fmt(moved[c][0])} "
                                           f"{fmt(moved[c][1])})", text[a:b], count=1)))
    wires = "".join(f'\n\t(wire (pts (xy {fmt(p[0])} {fmt(p[1])}) (xy {fmt(t[0])} {fmt(t[1])})) '
                    f'(stroke (width 0) (type default)) (uuid "{_uuid("dual", p, t)}"))'
                    for p, t in extra if cell(p) not in ncs)
    last = max(b for h, a, b in sheet.top_forms if h == "symbol")
    edits.append((last, last, wires))
    for a, b, t in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
        text = text[:a] + t + text[b:]
    path.write_text(text, encoding="utf-8")
    return sorted((s.ref for s in todo), key=_ref_key)


# an N-channel transistor drawn as KiCad's own library draws one: gate on the
# left, drain at the top, source at the bottom, the body diode beside the channel
_NMOS = [([(-2.54, 0), (0.254, 0)], 0), ([(0.254, 1.905), (0.254, -1.905)], 0),
         ([(0.762, -1.27), (0.762, -2.286)], 0), ([(0.762, 0.508), (0.762, -0.508)], 0),
         ([(0.762, 2.286), (0.762, 1.27)], 0), ([(2.54, 2.54), (2.54, 1.778)], 0),
         ([(2.54, -2.54), (2.54, 0), (0.762, 0)], 0),
         ([(0.762, -1.778), (3.302, -1.778), (3.302, 1.778), (0.762, 1.778)], 0),
         ([(1.016, 0), (2.032, 0.381), (2.032, -0.381), (1.016, 0)], 1),
         ([(2.794, 0.508), (2.921, 0.381), (3.683, 0.381), (3.81, 0.254)], 0),
         ([(3.302, 0.381), (2.921, -0.254), (3.683, -0.254), (3.302, 0.381)], 0)]
_NMOS_PIN = {"ctl": (-5.08, 0.0, 0), "drn": (2.54, 5.08, 270), "src": (2.54, -5.08, 90)}


def _box_fet(sym) -> dict | None:
    """A library symbol that is a transistor drawn as a plain box: its pin
    numbers by role, or None. Every pin must be a gate, source or drain."""
    subs = sr._kids(sym, "symbol")
    drawn = {str(sr._tok(k[0])) for s in subs for k in s[2:] if isinstance(k, list)}
    if "rectangle" not in drawn or drawn - {"rectangle", "circle", "pin"}:
        return None
    roles: dict = {}
    for p in _lib_pins(sym):
        r = _Q_ROLE.get(p.name.strip().upper())
        if r is None or p.hidden or p.unit > 1 or p.name.strip().upper() not in ("G", "S", "D"):
            return None
        if p.num not in roles.setdefault(r, []):
            roles[r].append(p.num)
    return roles if len(roles) == 3 and len(roles["ctl"]) == 1 else None


def _draw_box_fets(path: Path) -> list[str]:
    """Draw the box symbols of a half-bridge's transistors as transistors. As a
    box with four drain pins, a pair stacked and wired still didn't look like
    one. Pins of one role go in one place, the first one's number shown.

    A part's type is not taken from its name: it is N-channel because one of
    them has its drain on a supply and its source on the next one's drain, and
    a P-channel part there would conduct through its body diode. The parts are
    set below the page, each pin tied by a wire to where it was, as
    `_split_duals` does. Returns the parts redrawn; the caller checks the
    netlist."""
    sheet = Sheet(path)
    block = sr._kid(sheet.root, "lib_symbols")
    boxes = {str(sr._tok(s[1])): _box_fet(s) for s in (sr._kids(block, "symbol") if block else [])}
    qs = [s for s in sheet.syms if boxes.get(s.lib_id) and s.ref.upper().startswith("Q")]
    nets = {}
    for q in qs:
        for r, nums in boxes[q.lib_id].items():
            on = {id(n): n for n in (sheet.pin_net.get((q.key(), k)) for k in nums)}
            nets[q.key(), r] = next(iter(on.values())) if len(on) == 1 else None
    ok = set()
    for h in qs:
        top, mid = nets[h.key(), "drn"], nets[h.key(), "src"]
        if top is None or mid is None or not top.rail or top.ground or top.low or mid.rail:
            continue
        if any(q is not h and q.lib_id == h.lib_id and nets[q.key(), "drn"] is mid for q in qs):
            ok.add(h.lib_id)
    ok = {i for i in ok if all(nets[q.key(), r] for q in qs if q.lib_id == i for r in _NMOS_PIN)
          and all(s in qs and q_polarity(s) == "N" for s in sheet.syms if s.lib_id == i)}
    if not ok:
        return []
    text, edits, ties = sheet.text, [], []
    lib = next(f for f in sheet.top_forms if f[0] == "lib_symbols")
    for h, a, b in forms(text, lib[1] + 1, lib[2] - 1):
        m = re.match(r'\(symbol\s+"([^"]+)"', text[a:b])
        if h != "symbol" or not m or m.group(1) not in ok:
            continue
        inner = [f for f in forms(text, a + 1, b - 1) if f[0] == "symbol"]
        old = {}
        for _h, c, d in inner:
            for hp, e, f in forms(text, c + 1, d - 1):
                if hp == "pin":
                    old.setdefault(re.search(r'\(number\s+"([^"]*)"', text[e:f]).group(1), text[e:f])
        parts = ["(circle (center 1.651 0) (radius 2.794) (stroke (width 0.254) (type default)) "
                 "(fill (type none)))"]
        for ln, full in _NMOS:
            pts = " ".join(f"(xy {fmt(x)} {fmt(y)})" for x, y in ln)
            parts.append(f"(polyline (pts {pts}) (stroke (width 0) (type default)) "
                         f"(fill (type {'outline' if full else 'none'})))")
        for r, nums in boxes[m.group(1)].items():
            x, y, ang = _NMOS_PIN[r]
            for i, num in enumerate(nums):
                t = re.sub(r'\(at [^)]*\)', f"(at {fmt(x)} {fmt(y)} {ang})", old[num], count=1)
                t = re.sub(r'\(length [^)]*\)', "(length 2.54)" + (" (hide yes)" if i else ""), t, count=1)
                parts.append(t)
        short = m.group(1).split(":")[-1]
        edits.append((inner[0][1], inner[-1][2], f'(symbol "{short}_1_1" ' + "\n".join(parts) + ")"))
        end = a + m.end()
        head = re.sub(r'\(pin_names[^()]*(\([^()]*\)[^()]*)*\)\s*', "", text[end:inner[0][1]], count=1)
        edits.append((end, inner[0][1], " (pin_names (hide yes))" + head))
    low = snap(max(s.at[1] for s in sheet.syms) + 254.0, 2.54)
    x, done = 50.8, []
    for s, (_h, a, b) in zip(sheet.syms, [f for f in sheet.top_forms if f[0] == "symbol"]):
        if s.lib_id not in ok:
            continue
        t = re.sub(r'\(at [^)]*\)', f"(at {fmt(x)} {fmt(low)} 0)", s.text, count=1)
        edits.append((a, b, re.sub(r'\s*\(mirror \S+\)', "", t, count=1)))
        role = {num: r for r, nums in boxes[s.lib_id].items() for num in nums}
        for p in s.pins:
            px, py, _ang = _NMOS_PIN[role[p.num]]
            ties.append((s.pin_page(p), (round(x + px, 4), round(low - py, 4))))
        done.append(s.ref)
        x += 25.4
    last = max(b for h, _a, b in sheet.top_forms if h == "symbol")
    edits.append((last, last, "".join(
        f'\n\t(wire (pts (xy {fmt(p[0])} {fmt(p[1])}) (xy {fmt(q[0])} {fmt(q[1])})) '
        f'(stroke (width 0) (type default)) (uuid "{_uuid("fet", p, q)}"))' for p, q in ties)))
    for a, b, t in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
        text = text[:a] + t + text[b:]
    path.write_text(text, encoding="utf-8")
    return sorted(done, key=_ref_key)


def _backward_signals(path: Path) -> list[str]:
    """The wires of a sheet that carry a signal right to left into a part, one
    entry each: a base or gate on the far side of its own collector or drain
    (its wire comes in from the right), a series part a signal crosses leftward
    on its way to one, and a stage's output that has to go back left to the
    part or stage it feeds."""
    sheet = Sheet(path)
    block = sr._kid(sexpdata.loads(sheet.text), "lib_symbols")
    halves = {str(sr._tok(s[1])): _dual_halves(s) for s in
              (sr._kids(block, "symbol") if block else [])}
    stages = []                 # (name, symbol, control pin, output pin)
    for s in sheet.syms:
        if s.is_power:
            continue
        roles = q_pins(s)
        if roles:
            stages.append((s, roles["ctl"][0].num, roles["drn"][0].num))
        elif s.ref.upper().startswith("Q"):
            stages += [(s, h["pins"]["ctl"][0].num, h["pins"]["drn"][0].num)
                       for h in halves.get(s.lib_id) or []]
    out = []
    at = {(s.key(), p.num): s.pin_page(p) for s, _c, _d in stages for p in s.pins}
    for s, ctl, drn in stages:
        if at[(s.key(), ctl)][0] > at[(s.key(), drn)][0] + G / 2:
            out.append(f"{s.ref}.{ctl} faces right")
    outs = {}                   # net -> the outputs that drive it
    for s, _ctl, drn in stages:
        n = sheet.pin_net.get((s.key(), drn))
        if n is not None and not n.rail:
            outs.setdefault(id(n), []).append((s, drn))
    for s, ctl, drn in stages:
        n = sheet.pin_net.get((s.key(), ctl))
        if n is None or n.rail:
            continue
        ins = [(n, at[(s.key(), ctl)][0], f"{s.ref}.{ctl}")]
        for part, pin in n.pins:
            if not passive_like(part) or len(part.pins) != 2:
                continue
            far = next(p for p in part.pins if p.num != pin.num)
            fed = sheet.pin_net.get((part.key(), far.num))
            if fed is None or fed is n or fed.rail or _fan_out(sheet, fed) >= STRIP_FAN \
                    or fed is sheet.pin_net.get((s.key(), drn)):
                continue
            x0, x1 = part.pin_page(far)[0], part.pin_page(pin)[0]
            if x0 > x1 + G / 2:
                out.append(f"{part.ref} is crossed leftward")
            ins.append((fed, x0, f"{part.ref}.{far.num}"))
        for net, x, what in ins:
            out += [f"{q.ref}.{o} goes back left to {what}" for q, o in outs.get(id(net), [])
                    if (q.key(), o) != (s.key(), drn)
                    and x < at[(q.key(), o)][0] - G / 2]
    return sorted(out)


def _same_but_split(before: dict, now: dict, split: list[str]) -> bool:
    """Whether a netlist is the old one but for one more unit's stamp on each
    part split: every net, pin and part otherwise as it was."""
    for k in set(before) | set(now):
        a, b = before.get(k), now.get(k)
        if a == b:
            continue
        if not k.startswith("#comp ") or k[6:] not in split or not a or not b:
            return False
        # the units' stamps, then the sheet's
        if len(b) != len(a) + 1 or a[-1] != b[-1] or not set(a[:-1]) < set(b[:-1]):
            return False
    return True


def _split_if_forward(path: Path, top: Path, before, original: str, rep: dict, base: int,
                      errors: int) -> tuple[tuple[dict, dict] | None, int]:
    """Redraw a sheet with its dual transistors as two units each, and keep it
    only where fewer signals then run backwards, the netlist is the same, and
    no lint count, page or ERC error is worse; else the drawing is left as it
    was. ((report entry, the netlist to hold it to) or None, next power number)."""
    drawn = path.read_text(encoding="utf-8")
    back = _backward_signals(path)
    if not back:
        return None, base
    import schem_lint as lint
    try:
        path.write_text(original, encoding="utf-8")
        split = _split_duals(path)
        if split:
            now = netlist(top)
            if _same_but_split(before, now, split):
                new, base = _redraw_sheet(path, top, now, base, True)
                left = _backward_signals(path)
                text = path.read_text(encoding="utf-8")
                got = lint.measure(path, _cli())
                errs = erc_errors(top)
                path.write_text(drawn, encoding="utf-8")
                was = lint.measure(path, _cli())
                worse = [k for k, v in got.items() if isinstance(v, int) and k != "words"
                         and v > was.get(k, 0)]
                if len(left) < len(back) and not worse and errs <= errors \
                        and _paper_area(text) <= _paper_area(drawn):
                    path.write_text(text, encoding="utf-8")
                    new["duals_split"] = split
                    new["backward_signals"] = [len(back), len(left)]
                    return (new, now), base
    except Exception as exc:  # noqa: BLE001 - the drawing in hand stands
        rep["duals_unsplit"] = f"{type(exc).__name__}: {exc}"
    path.write_text(drawn, encoding="utf-8")
    return None, base


TITLE_SIZE = 2.0         # mm, a block title: bigger than any name on the sheet
TITLE_AIR = 1.0          # mm kept clear round it
TITLE_REACH = 15.0       # mm from its block, past which it would name nothing
_FEEDS_IN = re.compile(r"\bV?IN\b|VIN|DC-?00\d|JACK.*DC|DC.*JACK|BARREL", re.I)
_USB_C = re.compile(r"USB.?C\b|TYPE.?C|USB4\d{3}", re.I)
_PD_SINK = re.compile(r"CH224|HUSB238|STUSB4500|AP3377\d|IP2721|CYPD3177", re.I)
_SETS = re.compile(r"^(CFG|CONF|ADDR|MODE|BOOT|V?SEL)[A-Z]*_?\d*$", re.I)
_ZENER = re.compile(r"BZ[XTVG]\d|MMSZ|MM3Z|1N47\d\d|ZENER", re.I)
# a diode's value that is only a colour is an LED too
_LED = re.compile(r"\bLED\b|^(RED|GREEN|BLUE|YELLOW|AMBER|ORANGE|WHITE)\b", re.I)
_WATTS = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*W\b")
LOAD_WATTS = 5.0         # a resistor to ground rated this or more is there to take power


def _block_titles(sheet: Sheet) -> list[tuple[str, list[Sym]]]:
    """(title, its parts) for each block whose job the nets or the main part
    settle. A block with any doubt gets no title: a wrong one sends the reader
    the wrong way, and none only leaves them where they were."""
    parts = [s for s in sheet.syms if not s.is_power]
    of, on = {}, defaultdict(list)
    for n in sheet.nets:
        for s, p in n.pins:
            of[(id(s), p.num)] = n
            if not s.is_power:
                on[n.id].append((s, p))
    units = defaultdict(list)
    for s in parts:
        units[s.ref].append(s)

    def nets(s):
        got = {of[(id(s), p.num)].id: of[(id(s), p.num)] for p in s.pins if (id(s), p.num) in of}
        return list(got.values())

    def far(s, n):
        """The other net of a two-net part."""
        rest = [m for m in nets(s) if m.id != n.id]
        return rest[0] if len(rest) == 1 and len(nets(s)) == 2 else None

    def is_r(s):
        return bool(re.match(r"^R\d", s.ref))

    def is_ic(s):
        return bool(re.match(r"^(U|IC)\d", s.ref))

    def says(s):
        return f"{s.value} {s.lib_id}"

    def is_led(s):
        return bool(re.match(r"^(D|LED)\d", s.ref)) and len(nets(s)) == 2 and bool(_LED.search(says(s)))

    out = []
    sinks = [s for s in parts if is_ic(s) and _PD_SINK.search(says(s))
             and {"CC1", "CC2"} <= {p.name for p in s.pins}]
    ways_in = []
    for s in parts:
        if not _CONNECTOR.match(s.ref) or len(units[s.ref]) > 1:
            continue
        feeds = [n for n in nets(s) if n.rail and not n.ground]
        if len(feeds) != 1:
            continue
        if _USB_C.search(says(s)):
            # a USB-C port takes power when each CC pin says so: pulled down
            # through a resistor, or read by a PD sink part
            cc = [of.get((id(s), p.num)) for p in s.pins if re.fullmatch(r"CC[12]", p.name)]
            sure = len(cc) == 2 and all(n is not None and any(
                x in sinks or (is_r(x) and (m := far(x, n)) is not None and m.ground)
                for x, _p in on[n.id]) for n in cc)
        else:
            sure = bool(_FEEDS_IN.search(s.value)) and all(n.ground or n is feeds[0] for n in nets(s))
        if sure:
            ways_in.append((s, feeds[0]))
    if len(ways_in) == 1:
        port, trunk = ways_in[0]
        out.append(("USB-C power in" if _USB_C.search(says(port)) else "Power in", [port]))
        # what only carries that supply and ground, the supply straight on or
        # through a series fuse, takes it off the board
        for s in parts:
            if s is port or not _CONNECTOR.match(s.ref) or len(units[s.ref]) > 1 \
                    or _FLOW_IN.search(says(s)):
                continue
            hot = [n for n in nets(s) if not n.ground]
            if len(hot) != 1 or len(nets(s)) != 2:
                continue
            if hot[0] is trunk:
                out.append(("Power out", [s]))
                continue
            fuse = [x for x, _p in on[hot[0].id] if re.match(r"^F\d", x.ref) and far(x, hot[0]) is trunk]
            if len(fuse) == 1 and all(x in (s, fuse[0]) or re.match(r"^C\d", x.ref) for x, _p in on[hot[0].id]):
                out.append(("Fused power out", [fuse[0], s]))
    if len(sinks) == 1:
        out.append(("USB PD controller", sinks))
    for s in parts:
        if not re.match(r"^(SW|S|DIP)\d", s.ref) or len(units[s.ref]) > 1:
            continue
        sig = [n for n in nets(s) if not n.rail]
        if sig and all(any(is_ic(x) and _SETS.match(p.name) for x, p in on[n.id])
                       and all(x is s or is_r(x) or (is_ic(x) and _SETS.match(p.name))
                               for x, p in on[n.id]) for n in sig):
            pins = [p.name for n in sig for x, p in on[n.id] if is_ic(x)]
            boot = all(re.match(r"BOOT", name, re.I) for name in pins)
            out.append(("Boot switch" if boot else "Configuration switch", [s]))
    out += _led_titles(parts, on, of, nets, far, is_r, is_led, says)
    out += _load_titles(parts, on, nets, far, is_r)
    fans = [s for s in parts if _CONNECTOR.match(s.ref) and re.fullmatch(r"FAN\s*\d*", s.value, re.I)
            and len(nets(s)) == 2 and all(n.rail for n in nets(s)) and any(n.ground for n in nets(s))]
    if len(fans) == 1:       # says more than a plain way out would
        out = [(name, own) for name, own in out if name != "Power out" or own != fans]
        out.append(("Fan supply", fans))
    holes = [s for s in parts if "mountinghole" in s.lib_id.lower() and len(s.pins) <= 1]
    if len(holes) >= 2:
        out.append(("Mounting holes", holes))
    was = [(s, s.at, s.new_at, s.mirror) for s in sheet.syms]
    drawn = False
    for s in parts:
        mon = _layout_monitor(sheet, s) or _layout_front(sheet, s)
        if mon is None:
            for j in parts:          # a power path turns its own connectors to face it
                if _CONNECTOR.match(j.ref):
                    j.mirror = None
            mon = _layout_power(sheet, s)
        if mon is None:
            for j in parts:          # and a shared supply its charger and transistor
                if not passive_like(j):
                    j.at, j.mirror = (*j.at[:2], 0.0), None
            mon = _layout_power(sheet, s)
        for j, at, new_at, mirror in was:    # only asked what it is, not to move it
            j.at, j.new_at, j.mirror = at, new_at, mirror
        drawn = drawn or mon is not None
        for name, own in mon.groups if mon else []:
            if any(own == had for _t, had in out):       # named already
                continue
            # the same name on fewer of its parts gives way
            out = [(t, had) for t, had in out if t != name or not {s.key() for s in had} <= {s.key() for s in own}]
            out.append((name, own))
    if drawn:
        return out
    mon = _layout_bridge(sheet, sorted((s for s in parts if not passive_like(s)), key=lambda s: _ref_key(s.ref)))
    for j, at, new_at, mirror in was:
        j.at, j.new_at, j.mirror = at, new_at, mirror
    return out + (mon.groups if mon else [])


def _load_titles(parts, on, nets, far, is_r) -> list[tuple[str, list[Sym]]]:
    """The titles of a power load (a connector's line ending in one resistor
    to ground rated in watts) and of the tap off it: a string of resistors in
    series down to a second connector, one resistor to ground beside it."""
    def is_jack(s):
        return bool(_CONNECTOR.match(s.ref))

    def watts(s):
        m = _WATTS.search(s.value)
        return float(m.group(1)) if m else 0.0

    def grounded(s, n):
        m = far(s, n)
        return is_r(s) and m is not None and m.ground

    loads = []
    for r in parts:
        if not is_r(r) or watts(r) < LOAD_WATTS or len(nets(r)) != 2:
            continue
        for n in nets(r):
            jacks = [s for s, _p in on[n.id] if is_jack(s)]
            if not n.rail and grounded(r, n) and len(jacks) == 1 \
                    and all(m is n or m.ground for m in nets(jacks[0])):
                loads.append((n, jacks[0], r))
    if len(loads) != 1:
        return []
    line, jack, r = loads[0]
    out = [("Power load", [jack, r])]
    taps = []
    for s, _p in on[line.id]:
        if s in (jack, r) or not is_r(s):
            continue
        run, n = [s], far(s, line)
        while n is not None and not n.rail and len(on[n.id]) == 2:
            s = next((x for x, _q in on[n.id] if x is not run[-1]), None)
            if s is None or not is_r(s) or s in run:
                break
            run.append(s)
            n = far(s, n)
        if n is None or n.rail:
            continue
        rest = [x for x, _q in on[n.id] if x is not run[-1]]
        ends = [x for x in rest if is_jack(x)]
        feet = [x for x in rest if grounded(x, n)]
        if len(rest) == 2 and len(ends) == len(feet) == 1 \
                and all(m is n or m.ground for m in nets(ends[0])):
            taps.append(run + feet + ends)
    if len(taps) == 1:
        out.append(("Signal tap", taps[0]))
    return out


def _led_titles(parts, on, of, nets, far, is_r, is_led, says) -> list[tuple[str, list[Sym]]]:
    """The titles of LEDs: one lit from a supply through a resistor alone, and
    those a transistor switches (with a zener into its base, by the voltage)."""
    out, driven, stages, sensed = [], [], [], []
    # a supply also runs on past a 0 ohm link
    supply = {n.id for s in parts for n in nets(s) if n.rail and not n.ground}
    for s in parts:
        if is_r(s) and re.match(r"^0(R|\s*(ohm|\u03a9))?\b", s.value, re.I) and len(nets(s)) == 2:
            a, b = nets(s)
            if a.id in supply or b.id in supply:
                supply |= {n.id for n in (a, b) if not n.ground}
    qs = [s for s in parts if q_pins(s)]
    collectors = {of[(id(q), p.num)].id: q for q in qs
                  for p in q_pins(q)["drn"] if (id(q), p.num) in of
                  and not of[(id(q), p.num)].rail}   # sharing ground drives nothing
    lone = []
    for d in (s for s in parts if is_led(s)):
        q = next((collectors[n.id] for n in nets(d) if n.id in collectors), None)
        if q is not None:
            driven.append(d)
            if q not in stages:
                stages.append(q)
            continue
        for n in nets(d):
            series = [x for x, _p in on[n.id] if x is not d]
            other = far(d, n)
            if other is not None and other.ground and len(series) == 1 and is_r(series[0]) \
                    and (up := far(series[0], n)) is not None and up.id in supply:
                lone.append([series[0], d])
    if len(lone) == 1:       # two would need telling apart
        out.append(("Power LED", lone[0]))
    if not driven:
        return out
    for q in stages:
        for p in q_pins(q)["ctl"]:
            b = of.get((id(q), p.num))
            for r in [x for x, _p in on[b.id] if is_r(x)] if b is not None else []:
                mid = far(r, b)
                if mid is None or mid.ground:
                    continue
                for z, _p in on[mid.id]:
                    top = far(z, mid)
                    if _ZENER.search(says(z)) and top is not None and top.id in supply:
                        sensed += [z, r]
    out.append(("Voltage indicator" if sensed else "LED driver", sensed + stages + driven))
    return out


def _title_box(name: str, x: float, y: float) -> tuple:
    """A title left-justified with its middle on y, bold."""
    return (x, y - TITLE_SIZE / 2, x + ink_w(name) * TITLE_SIZE / TEXT_SIZE * 1.08, y + TITLE_SIZE / 2)


def _title_spot(name: str, own: list, others: list, ink: list, area: tuple, corner: tuple):
    """(x, y) for a block's title: clear of all ink, over the block if there
    is room and under it if not, and nearer to it than to any other part.
    None when nothing is."""
    best = None
    left = min(b[0] for b in own)
    for b in own:
        for k in range(2 * int(TITLE_REACH / G)):
            up = k < int(TITLE_REACH / G)
            step = (k % int(TITLE_REACH / G)) * G + TITLE_SIZE / 2 + TITLE_AIR
            y = round((b[1] - step if up else b[3] + step) / G) * G
            for i in range(-8, 13):
                x = round(b[0] / G) * G + i * G
                t = _title_box(name, x, y)
                w = (t[0] - TITLE_AIR, t[1] - TITLE_AIR, t[2] + TITLE_AIR, t[3] + TITLE_AIR)
                if w[0] < area[0] or w[1] < area[1] or w[2] > area[2] or w[3] > area[3] \
                        or _boxes_hit(w, corner) or any(_boxes_hit(w, i_) for i_ in ink):
                    continue
                near = min(_box_gap(t, o) for o in own)
                if near > TITLE_REACH or any(_box_gap(t, o) <= near for o in others):
                    continue
                cost = near + 0.3 * abs(x - left) + (0 if up else 4)
                if best is None or cost < best[0] - 1e-9:
                    best = (cost, x, y)
    return best and (best[1], best[2])


def _title_blocks(path: Path, top: Path, before) -> list[str]:
    """On the site's copy, write a short title by each block _block_titles is
    sure of: three cold readers of pd-trigger each missed them. A title that
    finds no clear spot is left out, and so is one that raises a schem_lint
    count; all go if the netlist moves. Returns the titles written."""
    import schem_lint as lint     # it imports this module: here, not at the top
    got = _sheet_items(path)
    size = _paper_size(sexpdata.loads(path.read_text(encoding="utf-8")))
    if got is None or size is None:
        return []
    sheet, items = got
    if any(head == "text" for head, *_ in items):
        return []             # its author's notes already say what is what
    titles = _block_titles(sheet)
    if not titles:
        return []
    # the paper inside the frame lint reads words in, less the title block
    area = (lint.FRAME, lint.FRAME, size[0] - lint.FRAME, size[1] - lint.FRAME)
    corner = (size[0] - lint.TITLE_W, size[1] - lint.TITLE_H, size[0], size[1])
    ink = [b for _h, _sp, _pts, boxes, _s in items for b in boxes]
    # a mark counts where a group is made of marks: the supply flags have no part among them
    named = {id(s) for _name, own in titles for s in own}
    bodies = [(s, s.body_box()) for s in sheet.syms if not s.is_power or id(s) in named]
    was = _measure(lint, path, _cli())
    kept = []
    for name, own in titles:
        ids = {id(s) for s in own}
        mine = [b for s, b in bodies if id(s) in ids]
        others = [b for s, b in bodies if id(s) not in ids]
        if not mine:
            continue
        spot = None
        if _FRONT_ROWS.fullmatch(name):       # over the first row: over a lower one it named that alone
            y = min(b[1] for b in mine)
            first = [b for b in mine if b[1] < y + STUB]
            spot = _title_spot(name, first, others + [b for b in mine if b[1] >= y + STUB],
                               ink, area, corner)
        spot = spot or _title_spot(name, mine, others, ink, area, corner)
        if spot is None:
            continue
        text = path.read_text(encoding="utf-8")
        uid = _uuid(path.name, "title", name, own[0].ref)
        form = (f'\t(text "{name}" (exclude_from_sim no) (at {spot[0]:.2f} {spot[1]:.2f} 0)'
                f' (effects (font (size {TITLE_SIZE} {TITLE_SIZE}) (bold yes)) (justify left))'
                f' (uuid "{uid}"))\n')
        end = text.rstrip().rfind(")")
        path.write_text(text[:end] + form + text[end:], encoding="utf-8")
        now = _measure(lint, path, _cli())
        if any(v > was[k] for k, v in now.items() if isinstance(v, int) and k != "words") \
                or diff_netlists(before, netlist(top)):
            path.write_text(text, encoding="utf-8")
            continue
        kept.append(name)
        ink.append(_title_box(name, *spot))
    return kept


# ---------------------------------------------------------------------- netlist

KICAD_SECS = (300, 1200)  # a kicad-cli run's limit, then its retry's


def _cli() -> str:
    cli = env.find_kicad_cli()
    if cli is None:
        raise LayoutError("no kicad-cli")
    return str(cli)


def kicad(args: list, check: bool = False) -> subprocess.CompletedProcess:
    """Run kicad-cli, once more with a longer limit when it runs out of time.
    A loaded machine is not a finding about the sheet: six sheets came out of
    a sweep with their site passes undone for one slow export each."""
    for limit in KICAD_SECS:
        try:
            return subprocess.run(args, capture_output=True, text=True,
                                  check=check, timeout=limit)
        except subprocess.TimeoutExpired:
            if limit == KICAD_SECS[-1]:
                raise
    raise AssertionError("KICAD_SECS is empty")


def netlist(sch: Path) -> dict:
    """{net name: sorted (ref, pin)} from kicad-cli."""
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "n.net"
        cp = kicad([_cli(), "sch", "export", "netlist", "--format", "kicadsexpr",
                    "-o", str(out), str(sch)])
        if cp.returncode != 0 or not out.exists():
            raise LayoutError(f"netlist export failed: {cp.stderr[-300:]}")
        root = sexpdata.loads(out.read_text(encoding="utf-8"))
    nets = {}
    for n in sr._kids(sr._kid(root, "nets"), "net"):
        name = str(sr._tok(sr._kid(n, "name")[1]))
        nodes = sorted((str(sr._tok(sr._kid(x, "ref")[1])), str(sr._tok(sr._kid(x, "pin")[1])))
                       for x in sr._kids(n, "node"))
        nets[name] = nodes
    # the PCB finds its parts by these: a redraw must not change one
    for c in sr._kids(sr._kid(root, "components"), "comp"):
        ref = str(sr._tok(sr._kid(c, "ref")[1]))
        stamps = sr._kid(c, "tstamps")
        path = sr._kid(c, "sheetpath")
        # kicad-cli lists a multi-unit part's units in page order, which moves
        # when a redraw moves them; the set of stamps is what must still match
        ids = [str(sr._tok(x)) for x in (stamps or [])[1:]]
        nets[f"#comp {ref}"] = sorted(ids) + \
            [str(sr._tok(sr._kid(path, "tstamps")[1]))] if path is not None else []
    return nets


def diff_netlists(a: dict, b: dict) -> list[str]:
    out = []
    for k in sorted(set(a) | set(b)):
        if a.get(k) != b.get(k):
            out.append(f"{k}: {a.get(k)} -> {b.get(k)}")
    return out


def erc_errors(sch: Path) -> int:
    """How many errors kicad-cli's ERC finds."""
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "erc.json"
        cp = kicad([_cli(), "sch", "erc", "--format", "json", "--severity-error",
                    "-o", str(out), str(sch)])
        if not out.exists():
            raise LayoutError(f"erc failed: {cp.stderr[-300:]}")
        data = json.loads(out.read_text(encoding="utf-8"))
    return sum(len(s.get("violations", [])) for s in data.get("sheets", []))


def sheet_files(top: Path) -> list[Path]:
    """The top file and every sheet under it."""
    seen, todo = [], [Path(top)]
    while todo:
        p = todo.pop(0)
        if p in seen or not p.exists():
            continue
        seen.append(p)
        for f in re.findall(r'\(property "Sheetfile" "([^"]+)"', p.read_text(encoding="utf-8")):
            todo.append(p.parent / f)
    return seen


def from_plan(text: str) -> bool:
    """Drawn by schem_draw.py: every part is placed on purpose, so nothing here moves it."""
    return '(lib_id "drawn:' in text or '(generator "schem_draw")' in text


def _fit(path: Path) -> None:
    import schlib
    schlib.fit_sheet(path, "auto")


_LABEL_HEAD = re.compile(r'\(label "((?:[^"\\]|\\.)*)"')
_AT = re.compile(r'\(at ([-\d.]+) ([-\d.]+) ([-\d.]+)\)')


def _close(text: str, i: int) -> int:
    """Index just past the s-expression opening at text[i] == '('."""
    depth, q = 0, False
    while i < len(text):
        c = text[i]
        if q:
            if c == "\\":
                i += 1
            elif c == '"':
                q = False
        elif c == '"':
            q = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


def _label_spans(text: str) -> list[tuple]:
    """Every local label as (start, end, name, at-match or None). The whole
    label is spanned, so `fields_autoplaced`, `exclude_from_sim` or a missing
    justify between its parts does not hide it."""
    out = []
    for m in _LABEL_HEAD.finditer(text):
        end = _close(text, m.start())
        if end < 0:
            continue
        out.append((m.start(), end, m.group(1), _AT.search(text, m.end(), end)))
    return out


def _turn_label(s: str, goal: int) -> str:
    """One label's text with its angle set to goal and its justify to match;
    a justify is added when the label had none."""
    just = "left" if goal == 0 else "right"
    s = _AT.sub(lambda m: f"(at {m.group(1)} {m.group(2)} {goal})", s, count=1)
    j = re.search(r'\(justify([^()]*)\)', s)
    if j:
        rest = [w for w in j.group(1).split() if w not in ("left", "right")]
        return s[:j.start()] + f"(justify {' '.join([just, *rest])})" + s[j.end():]
    e = s.find("(effects")
    if e >= 0:
        ee = _close(s, e)
        return s[:ee - 1] + f" (justify {just})" + s[ee - 1:]
    a = _AT.search(s)
    return s[:a.end()] + f" (effects (font (size 1.27 1.27)) (justify {just}))" + s[a.end():]


_ANY_LABEL_HEAD = re.compile(r'\((?:label|global_label|hierarchical_label) "')
_JUSTIFY = re.compile(r'\(justify([^()]*)\)')


def match_label_justify(text: str) -> tuple[str, int]:
    """Every label whose justify contradicts its angle, or leaves it centred,
    gets the justify the angle wants (0 and 90 left, 180 and 270 right),
    other justify words kept.
    kicad-cli draws a label by its justify, so a label at 180 left-justified
    writes its name back over its own wire: pd-trigger-epr's mcu sheet had
    five, four of them lying on other nets' wires."""
    edits = []
    for m in _ANY_LABEL_HEAD.finditer(text):
        end = _close(text, m.start())
        if end < 0:
            continue
        a = _AT.search(text, m.end(), end)
        # the label's own effects only, never a property's (a global_label's
        # Intersheetrefs carries a justify of its own)
        prop = text.find("(property", m.end(), end)
        own = prop if prop >= 0 else end
        j = _JUSTIFY.search(text, m.end(), own)
        if not a:
            continue
        try:
            ang = round(float(a.group(3))) % 360
        except ValueError:
            continue
        if ang not in (0, 90, 180, 270):
            continue
        want = "left" if ang in (0, 90) else "right"
        if not j:
            # kicad-cli 10 draws a label with no effects of its own from its
            # anchor (left), but one whose effects have no justify centred,
            # half its name back over its wire. Effects get the justify the
            # angle wants; a bare label at 180 or 270 gets effects of its own
            e = text.find("(effects", m.end(), own)
            if e >= 0:
                ee = _close(text, e)
                if ee < 0:
                    continue
                edits.append((ee - 1, ee - 1, f" (justify {want})"))
            elif want == "right":
                edits.append((a.end(), a.end(),
                              " (effects (font (size 1.27 1.27)) (justify right))"))
            continue
        words = j.group(1).split()
        have = [w for w in words if w in ("left", "right")]
        # a justify with neither word (bottom, say) is centred across
        if have == [want]:
            continue
        rest = [w for w in words if w not in ("left", "right")]
        edits.append((j.start(), j.end(), f"(justify {' '.join([want, *rest])})"))
    for a, b, new in reversed(edits):
        text = text[:a] + new + text[b:]
    return text, len(edits)


def _justify_sheet(path: Path, top: Path, before) -> int:
    """match_label_justify on one sheet file, undone if the netlist moves."""
    old = path.read_text(encoding="utf-8")
    new, n = match_label_justify(old)
    if not n:
        return 0
    path.write_text(new, encoding="utf-8")
    if diff_netlists(before, netlist(top)):
        path.write_text(old, encoding="utf-8")
        return 0
    return n



# ------------------------------------------------- text on already-wired sheets

WIRED_STEP = 0.635       # mm: a moved field steps a quarter pin pitch at a time
WIRED_REACH = 5.08       # mm: and goes no further than two pitches from where it was
WIRED_CLEAR = 0.25       # mm: clear room it keeps from other ink once moved
WIRED_OWN = 0.5          # mm: a part's text this much nearer its own body than any other's
WIRED_OFF = 0.1          # mm: and this far off its own body, from the edge of the drawn line
WIRED_NUDGE = 0.05       # mm: the finer step off its own body when no whole step is clear
WIRED_ONE_BY_ONE = 24    # moves tried one at a time when all at once raised a count
WIRED_ALTS = 3           # further clear spots tried for a move lint refused
WIRE_HALF = 0.13         # mm: half a wire's drawn width, as schem_lint pads it


def _wired_fields(sheet: Sheet) -> list[dict]:
    """Each shown Reference and Value on the sheet: its symbol, its text, the
    span of its `(at ...)` in the file, and where that puts it."""
    spans = [(a, b) for h, a, b in sheet.top_forms if h == "symbol"]
    out = []
    for s, (a, b) in zip(sheet.syms, spans):
        for h, pa, pb in forms(sheet.text, a + 1, b - 1):
            if h != "property":
                continue
            f = sheet.text[pa:pb]
            m = re.match(r'\(property\s+"(Reference|Value)"\s+"((?:[^"\\]|\\.)*)"', f)
            if m is None or re.search(r'\(hide yes\)|\bhide\)', f):
                continue
            name, val = m.group(1), m.group(2).replace('\\"', '"').replace("\\\\", "\\")
            if not val.strip() or val == "~":
                continue
            am = re.search(r'\(at (\S+) (\S+)( \S+)?\)', f)
            if am is None:
                continue
            out.append({"sym": s, "name": name, "value": val,
                        "at": (float(am.group(1)), float(am.group(2))),
                        "span": (pa + am.start(), pa + am.end()), "rest": am.group(3) or "",
                        "head": a, "words": []})
    return out


def _wired_ink(sheet: Sheet, fields: list[dict], ws: list[tuple]) -> list[tuple]:
    """Tie each field to the words kicad-cli printed for it (the nearest of
    each of its words to its anchor), and return the words no field owns.
    Nearest by the word's box, then by its middle: a long value printed from
    its anchor out has its middle nearer the next part's anchor, and
    pcb-0023-a's H3 was tied to the "MountingHole_M3_Pad" H2 starts.
    A field not found on the page (off it, or under the title block) keeps
    no words and so is never moved."""
    used = set()
    for fd in fields:
        reach = ink_w(fd["value"]) + 1.5
        got = []
        for tok in fd["value"].split():
            best = None
            for i, w in enumerate(ws):
                if i in used or w[4] != tok:
                    continue
                x, y = fd["at"]
                d = math.hypot((w[0] + w[2]) / 2 - x, (w[1] + w[3]) / 2 - y)
                near = (round(_box_gap(w[:4], (x, y, x, y)), 2), d, i)
                if d <= reach and (best is None or near < best):
                    best = near
            if best is None:
                got = []
                break
            got.append(best[2])
            used.add(best[2])
        if got:
            fd["words"] = [ws[i][:4] for i in got]
        else:
            for i in got:
                used.discard(i)
    return [w[:4] for i, w in enumerate(ws) if i not in used]


def _wired_fixed(sheet: Sheet) -> tuple[list, list]:
    """What text may not sit on: wires, buses, sheet boxes' edges and pin
    lines (as thin boxes), and the drawn bodies of parts and power symbols
    (box, symbol)."""
    lines, bodies = [], []
    runs = list(sheet.wires) + [sr._pts(b) for b in sr._kids(sheet.root, "bus")]
    for f in sr._kids(sheet.root, "sheet"):
        (x, y), (w, h) = sr._nums(sr._kid(f, "at"))[:2], sr._nums(sr._kid(f, "size"))[:2]
        runs.append([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)])
    for pts in runs:
        for a, b in zip(pts, pts[1:]):
            lines.append((min(a[0], b[0]) - WIRE_HALF, min(a[1], b[1]) - WIRE_HALF,
                          max(a[0], b[0]) + WIRE_HALF, max(a[1], b[1]) + WIRE_HALF))
    for s in sheet.syms:
        for p in s.pins:
            if p.hidden or p.length <= 0:
                continue
            tx, ty = s.pin_page(p)
            dx, dy = s.pin_out(p)
            ix, iy = tx - dx * p.length, ty - dy * p.length
            lines.append((min(tx, ix) - WIRE_HALF, min(ty, iy) - WIRE_HALF,
                          max(tx, ix) + WIRE_HALF, max(ty, iy) + WIRE_HALF))
        if s.geo:
            geo = sr.lib_unit(s.geo, s.unit)
            pts = [sr._xform_geom(g, s.at, s.mirror).bounds for g in sr.lib_shape(geo)]
            if pts:
                bodies.append(((min(p[0] for p in pts), min(p[1] for p in pts),
                                max(p[2] for p in pts), max(p[3] for p in pts)), s))
    return lines, bodies


def _own_ink(sheet: Sheet) -> dict:
    """Each symbol's body out to the edge of its drawn lines, by id."""
    out = {}
    for s in sheet.syms:
        pts = sr.lib_ink(sr.lib_unit(s.geo, s.unit), s.at, s.mirror) if s.geo else []
        if pts:
            out[id(s)] = (min(p[0] for p in pts), min(p[1] for p in pts),
                          max(p[2] for p in pts), max(p[3] for p in pts))
    return out


def _box_gap(a, b) -> float:
    """The clear distance between two boxes, 0 where they meet."""
    return math.hypot(max(0.0, a[0] - b[2], b[0] - a[2]), max(0.0, a[1] - b[3], b[1] - a[3]))


def _strays(boxes, sym, bodies, tips=()) -> bool:
    """A part's text that is not clearly nearer its own body than another
    part's reads as the other's: pd-trigger's R13 value "4.7k" printed
    between R13 and D6 and read as D6's. A power symbol's name is held to
    the other parts' pin TIPS (box, symbol) too, and to other rails'
    glyphs, as schem_lint's mark_stray holds it: pd-trigger's sideways GND
    marks, their names past the tip, read as J1's no-connects' and R14's."""
    if not boxes:
        return False
    own = [bd for bd, s in bodies if s is sym]
    if not own:
        return False
    near = min(_box_gap(b, bd) for b in boxes for bd in own)
    if sym.is_power:
        rest = [bd for bd, s in list(bodies) + list(tips) if s is not sym
                and not (s.is_power and (s.is_flag or s.value == sym.value))
                and not any(_own_tip(bd, g) for g in own)]
        # one in line with its glyph is held only to what is in line too
        rest = [bd for bd in rest
                if not any(_in_line(b, g) and not _in_line(b, bd)
                           for b in boxes for g in own)]
    else:
        rest = [bd for bd, s in bodies if s is not sym and not s.is_power]
    other = min((_box_gap(b, bd) for b in boxes for bd in rest), default=math.inf)
    return other < near + WIRED_OWN


def _ink_meets(a, b, gap: float) -> bool:
    return min(a[2], b[2]) - max(a[0], b[0]) > -gap and min(a[3], b[3]) - max(a[1], b[1]) > -gap


def _measure(lint, path: Path, cli: str) -> dict:
    """Part and wire moves must preserve every count, including mark_stray."""
    return lint.measure(path, cli)


def _settle_wired_text(path: Path, top: Path, before, air: float = 0.0) -> int:
    """On the site's copy of a sheet drawn by hand, step each part name, value
    and power name that sits on other text, a wire, a pin or a part (or
    nearer another part than its own, `_strays`) off it, to
    the nearest spot within WIRED_REACH where its printed ink is clear. Only a
    field's `(at x y)` changes: no wire, label, pin or symbol moves, so no
    connection can. The ink is what kicad-cli prints, read back the way
    schem_lint reads it, so the pass sees the words lint counts. Undone if the
    netlist moves or any of schem_lint's text counts on the sheet rises.
    With AIR, only power names nearer than that to another net's wire move,
    and only to a spot that keeps it. Returns how many fields moved."""
    import schem_lint as lint     # it imports this module: here, not at the top

    old = path.read_text(encoding="utf-8")
    sheet = Sheet(path)
    fields = _wired_fields(sheet)
    if not fields:
        return 0
    cli = _cli()
    with tempfile.TemporaryDirectory() as td:
        pdf = Path(td) / "s.pdf"
        kicad([cli, "sch", "export", "pdf", "-o", str(pdf), str(path)], check=True)
        ws = lint.words(pdf)
        from pypdf import PdfReader
        box = PdfReader(str(pdf)).pages[0].mediabox
        pw, ph = float(box.width) / lint.PT_PER_MM, float(box.height) / lint.PT_PER_MM
    others = _wired_ink(sheet, fields, ws)
    lines, bodies = _wired_fixed(sheet)
    drawn = _own_ink(sheet)

    segs = lint._segs(sheet)

    def separated(sym, box):
        if not sym.is_power:
            return False
        x, y, u, v = sym.body_box()
        way = (((x + u) / 2, (y + v) / 2), ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2))
        return any(net is not sheet.sym_net.get(id(sym)) and lint._cuts(way, seg)
                   for net, seg in zip(sheet.seg_net, segs))

    sep = [True]   # off for the fallback search below

    def clash(boxes, own, ink=None) -> bool:
        """Whether these word boxes touch another's ink, a line or a body.
        INK: the same words ungrown, which is what its own part's body is
        held to: a value printed just under its LED keeps that, while the
        room it keeps from the rest stays WIRED_CLEAR (pd-trigger's D5).
        That body runs to the edge of its lines: electrometer's C201 had its
        "10pF" on its plates, clear of their centre line by half their width."""
        own_net = sheet.sym_net.get(id(own["sym"])) if own["sym"].is_power else None
        # a power name keeps TOUCH_WIRE (0.8 mm) from other nets' wires, as
        # lint's mark_wire holds it: Q1's GND by the FB_B jog read as FB_B's.
        # Its ink ungrown: with WIRED_CLEAR on top, vna's 3V3_D had no spot
        # beside J201 and NRST kept its way round
        if own_net is not None and any(
                net is not own_net and lint._near(b[:4], seg, air or lint.TOUCH_WIRE)
                for b in (ink or boxes) for net, seg in zip(sheet.seg_net, segs)):
            return True
        for b in boxes:
            if sep[0] and separated(own["sym"], b):
                return True
            for o in others:
                if _ink_meets(b, o, lint.TOUCH):
                    return True
            for fd in fields:
                if fd is own:
                    continue
                for o in fd["words"]:
                    if _ink_meets(b, o, lint.TOUCH):
                        return True
            if any(_ink_meets(b, ln, 0.0) for ln in lines):
                return True
            if any(_ink_meets(b, bd, 0.0) for bd, s in bodies if s is not own["sym"]):
                return True
        body = drawn.get(id(own["sym"]))
        return body is not None and any(_ink_meets(b, body, WIRED_OFF) for b in (ink or boxes))

    def clear(boxes, own) -> bool:
        """Clash-free with room to spare, and on the page."""
        for b in boxes:
            if b[0] < lint.FRAME or b[1] < lint.FRAME or b[2] > pw - lint.FRAME \
                    or b[3] > ph - lint.FRAME:
                return False
            if b[2] > pw - lint.TITLE_W and b[3] > ph - lint.TITLE_H:
                return False
        grown = [(b[0] - WIRED_CLEAR, b[1] - WIRED_CLEAR, b[2] + WIRED_CLEAR, b[3] + WIRED_CLEAR)
                 for b in boxes]
        return not clash(grown, own, boxes)

    n = int(WIRED_REACH / WIRED_STEP)
    steps = sorted(((i * WIRED_STEP, j * WIRED_STEP) for i in range(-n, n + 1)
                    for j in range(-n, n + 1) if (i or j)),
                   key=lambda d: (math.hypot(*d), abs(d[1]), d[0], d[1]))
    steps = [d for d in steps if math.hypot(*d) <= WIRED_REACH + 1e-6]
    tips = []
    for s in sheet.syms:
        if not s.is_power:
            # its pins too, as schem_lint's body box holds them: J1's GND name
            # printed over its pin 1, clear of the rectangle `bodies` keeps
            tips.append((tuple(s.body_box(notes=False)), s))
            for p in s.visible_pins():
                px, py = s.pin_page(p)
                tips.append(((px, py, px, py), s))
    moves, spares, alts = [], [], {}

    def nudge(fd):
        """The least step that takes a part's text off its own body when no
        whole step is clear: pcb-0023-a's C566 value lay 0.003 mm on its
        plates, with a wire a step below it."""
        for i in range(1, round(WIRED_STEP / WIRED_NUDGE)):
            for dx, dy in ((0, i), (0, -i), (i, 0), (-i, 0)):
                dx, dy = dx * WIRED_NUDGE, dy * WIRED_NUDGE
                moved = [(b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy) for b in fd["words"]]
                if not clash(moved, fd) and not _strays(moved, fd["sym"], bodies, tips):
                    return moved, dx, dy
        return None

    for fd in fields:
        if not fd["words"] or (air and not fd["sym"].is_power):
            continue
        stray = _strays(fd["words"], fd["sym"], bodies, tips)
        if not stray and not clash(fd["words"], fd):
            continue
        spare = None
        choices = steps
        if separated(fd["sym"], fd["words"][0]):
            # Search around the glyph when the name needs to cross a wire.
            x, y, u, v = fd["sym"].body_box()
            a, b, c, d = fd["words"][0][:4]
            choices = [((x + u - a - c) / 2 + dx, (y + v - b - d) / 2 + dy)
                       for dx, dy in steps]
        # a name with no spot clear of other nets' wires on its way to the
        # glyph still steps off the ink it sits on, as before that rule:
        # vna's 3V3_CLK, left on a wire when every spot crossed one
        for rule in (True,) if air else (True, False):
            sep[0] = rule
            if not rule:
                if not stray and not clash(fd["words"], fd):
                    break
                choices = steps
            found = None
            for dx, dy in choices:
                moved = [(b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy) for b in fd["words"]]
                if not clear(moved, fd):
                    continue
                if not _strays(moved, fd["sym"], bodies, tips):
                    if found:
                        # the next clear spots, for when lint refuses the
                        # nearest (a spot clear of ink can still sit on a
                        # wire lint reads as the mark's own)
                        alts[id(fd)].append((dx, dy))
                        if len(alts[id(fd)]) >= WIRED_ALTS:
                            break
                        continue
                    found = moved
                    moves.append((fd, dx, dy))
                    alts[id(fd)] = []
                    continue
                if found:
                    continue
                if not spare:
                    spare, srule = (dx, dy), rule
            if found:
                fd["words"] = found
                break
            if spare:
                break
        if not found and not fd["sym"].is_power:
            least = nudge(fd)
            if least:
                fd["words"], dx, dy = least
                moves.append((fd, dx, dy))
                alts[id(fd)] = []
                spare = None
        if spare and not air and not (moves and moves[-1][0] is fd):
            spares.append((fd, *spare, srule))
        sep[0] = True
    for fd, dx, dy, rule in spares:
        sep[0] = rule
        # a name on ink with no spot clear of others' tips still steps off it;
        # lint's mark_stray vets the spot below: iso-io's +3V3, every step off
        # INA_P2's wire a cell nearer a pin than its glyph. Only once the rest
        # have moved: harvest's VSTOR took such a spot first, GND beside it
        # then had nothing to step off, and lint refused the spot.
        moved = [(b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy) for b in fd["words"]]
        if clash(fd["words"], fd) and clear(moved, fd):
            fd["words"] = moved
            moves.append((fd, dx, dy))
    sep[0] = True
    if not moves:
        return 0
    was = lint.measure(path, cli)
    keys = ("text_text", "text_touch", "text_wire", "text_part", "mark_stray", "mark_wire")

    def tries(kept, base):
        """The sheet's counts with these moves made, or None when the
        netlist moves or any count rises over BASE."""
        path.write_text(_wired_moved(old, kept), encoding="utf-8")
        if diff_netlists(before, netlist(top)):
            return None
        now = lint.measure(path, cli)
        return None if any(now[k] > base[k] for k in keys) else now

    if tries(moves, was):
        return len(moves)
    # one move that lands on what the pass cannot see (a power name stepped
    # onto a wire's end) undid them all: pcb-0020's three stray rail names,
    # each mended, stayed put for one mark_wire. Keep each that raises nothing
    # over the moves kept before it: held to the counts before the pass, a
    # move onto a wire rode on one before it that cleared a touch (iso-io's
    # +3V3 stepped onto INA_P2's wire).
    kept = []
    for fd, dx, dy in moves[:WIRED_ONE_BY_ONE]:
        for d in [(dx, dy)] + alts.get(id(fd), []):
            now = tries(kept + [(fd, *d)], was)
            if now:
                kept.append((fd, *d))
                was = now
                break
    path.write_text(_wired_moved(old, kept) if kept else old, encoding="utf-8")
    return len(kept)


def _wired_moved(old: str, moves: list) -> str:
    """The sheet's text with these field moves ((field, dx, dy)) made."""
    text = old
    heads = set()
    for fd, dx, dy in sorted(moves, key=lambda m: -m[0]["span"][0]):
        a, b = fd["span"]
        x, y = fd["at"]
        text = text[:a] + f'(at {fmt(x + dx)} {fmt(y + dy)}{fd["rest"]})' + text[b:]
        heads.add(fd["head"])
    for h in sorted(heads, reverse=True):
        # a field put by hand: KiCad must not put it back on its next autoplace
        end = text.find("(property", h)
        text = text[:h] + re.sub(r'\(fields_autoplaced \S+\)', "(fields_autoplaced no)",
                                 text[h:end]) + text[end:]
    return text

# ------------------------------------------- label-only loops on wired sheets

LOOP_BEND = 4            # cells a turn costs a run of wire: fewer, longer legs
LOOP_MAX = 300           # a run costing more (cells, turns) stays a label
LOOP_PAD = 0.4           # mm a run keeps from a body, a pin's text, a name
LOOP_STEPS = 60          # runs drawn on one sheet at most
LOOP_ROOM = 16           # cells a run may stray past its two ends' box
LOOP_FAN = 4             # pieces of one name that make it a supply drawn as labels
LOOP_NEAR = 30           # its LOOP_MAX on a redrawn sheet: only labels side by side
LOOP_SHORT = 80          # LOOP_MAX on a redrawn sheet: only short ties become wires
LOOP_RAIL = 60           # LOOP_MAX from a seated supply link to the labels it feeds
                         # (pd-trigger's CC2 crosses CC1 and VBUS by J1: 60 left it a label)


def _wired_parts(sheet: Sheet) -> tuple[dict, dict]:
    """The wire-joined pieces of a drawn sheet, labels left out: cell -> piece
    id for every cell a wire runs through or a pin ends on, and piece id ->
    the local label names on it."""
    d = _Drawn(sheet)
    return _parts(d.wires, d.joints, [p[0] for p in d.pins], d.labels)


class _Drawn:
    """What _wire_label_loops reads off a drawn sheet, kept up to date as runs
    go in rather than parsed again for each: its text, its wires (point
    lists), junctions and local labels ((name, at)) in mm, and its pins as
    (cell, symbol index, pins the symbol shows, is a power symbol)."""

    def __init__(self, sheet: "Sheet"):
        self.text = sheet.text
        self.wires = [list(w) for w in sheet.wires]
        self.joints = [tuple(sr._nums(sr._kid(j, "at"))[:2])
                       for j in sr._kids(sheet.root, "junction")]
        self.labels = [(str(sr._tok(lb[1])), tuple(sr._nums(sr._kid(lb, "at"))[:2]))
                       for lb in sr._kids(sheet.root, "label")]
        self.pins = []
        for i, s in enumerate(sheet.syms):
            vis = s.visible_pins()
            for q in vis:
                self.pins.append((cell(s.pin_page(q)), i, len(vis), s.is_power))


def _parts(wires: list, joints: list, pins: list, labels: list) -> tuple[dict, dict]:
    """_wired_parts on _Drawn's lists; PINS are cells."""
    parent: dict = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    segs = []
    for pts in wires:
        for a, b in zip(pts, pts[1:]):
            segs.append((cell(a), cell(b)))
    cells = {}
    on = defaultdict(list)       # cell -> an end of every wire through it
    for a, b in segs:
        for c in _run_cells(a, b):
            cells[c] = True
            on[c].append(a)
        parent[find(a)] = find(b)

    def join_at(c):
        for a in on.get(c, ()):
            parent[find(c)] = find(a)

    for a, b in segs:
        join_at(a)
        join_at(b)
    for j in joints:
        join_at(cell(j))
    for c in pins:
        cells[c] = True
        join_at(c)
        find(c)
    piece = {c: find(c) for c in cells}
    names = defaultdict(set)
    for n, at in labels:
        c = cell(at)
        if c in piece:
            names[piece[c]].add(n)
    return piece, names


def _run_cells(a, b) -> list:
    """The cells of one straight wire (both ends); a slant gives its ends."""
    if a[0] == b[0]:
        lo, hi = sorted((a[1], b[1]))
        return [(a[0], y) for y in range(lo, hi + 1)]
    if a[1] == b[1]:
        lo, hi = sorted((a[0], b[0]))
        return [(x, a[1]) for x in range(lo, hi + 1)]
    return [a, b]


def _cells_of(bounds, pad: float = LOOP_PAD) -> set:
    x0, y0, x1, y1 = bounds
    cx0, cy0 = math.ceil((x0 - pad) / G - 1e-6), math.ceil((y0 - pad) / G - 1e-6)
    cx1, cy1 = math.floor((x1 + pad) / G + 1e-6), math.floor((y1 + pad) / G + 1e-6)
    return {(x, y) for x in range(cx0, cx1 + 1) for y in range(cy0, cy1 + 1)}


def _loop_words(path: Path) -> list:
    """The words of a sheet as KiCad prints them: a field's angle on a
    turned symbol is KiCad's to resolve, and schem_lint counts what's
    printed. A wire adds none, so one export serves a sheet's every run."""
    import schem_lint as lint     # it imports this module: here, not at the top

    with tempfile.TemporaryDirectory() as td:
        pdf = Path(td) / "s.pdf"
        kicad([_cli(), "sch", "export", "pdf", "-o", str(pdf), str(path)], check=True)
        return lint.words(pdf)


def _loop_fixed(path: Path, skip: frozenset = frozenset()) -> set:
    """The cells every body with its pin text and every no-connect covers,
    padded: what no added wire moves, so worked out once a sheet. Symbols
    whose ref is in SKIP are left out."""
    rs = sr.Sheet(path)
    boxes = [g.bounds for k, g, n in rs.statics if k == "no_connect"]
    for sym in rs.symbols:
        if sym["ref"] in skip:
            continue
        ob = rs.body_obstacle(sym)
        if ob is not None and not ob.is_empty:
            boxes.append(ob.bounds)
    out = set()
    for b in boxes:
        out |= _cells_of(b)
    return out


def _loop_marks(sheet: Sheet, ws: list) -> set:
    """The cells within schem_lint's mark_wire reach of each power symbol: its
    body, its name in WS and the way between them. LOOP_PAD is less than that
    reach, so a run routed by it alone was drawn beside a GND, counted and
    barred for good, when a way round was there (rf-plasma's ctrl left
    CTRL_CMP_CAL_OK as labels, one of them on a wire)."""
    import schem_lint as lint     # it imports this module: here, not at the top

    out = set()
    for s in sheet.syms:
        if not s.is_power or s.is_flag:
            continue
        body = s.body_box()
        out |= _cells_of(body, lint.MARK_PAD)
        name = lint._name_of(s, ws)
        if name is None:
            continue
        out |= _cells_of(name[:4], lint.TOUCH_WIRE)
        x, y = (body[0] + body[2]) / 2, (body[1] + body[3]) / 2
        u, v = (name[0] + name[2]) / 2, (name[1] + name[3]) / 2
        n = max(1, math.ceil(math.hypot(u - x, v - y) / (G / 2)))
        for k in range(n + 1):
            out |= _cells_of((x + (u - x) * k / n, y + (v - y) * k / n) * 2, G / 2)
    return out


def _loop_blocked(path: Path, name: str, ws: list | None = None,
                  drawn: "_Drawn | None" = None, fixed: set | None = None,
                  memo: dict | None = None) -> tuple[set, dict]:
    """Cells a new run may not pass through: every body with its pin text
    and no-connect (FIXED, _loop_fixed's), every printed field and name
    (WS, _loop_words'), every junction, padded. The run's own labels don't
    block it (a run may leave a pin's stub straight through its name; that
    label then goes, the wire saying it instead): returned apart, anchor
    cell -> the cells its text covers. DRAWN is PATH read, if it is; MEMO,
    a dict kept across calls on one WS, holds what doesn't hang on NAME."""
    if drawn is None:
        drawn = _Drawn(Sheet(path))
    if fixed is None:
        fixed = _loop_fixed(path)
    if ws is None:
        ws = _loop_words(path)
    if memo is None or memo.get("ws") is not ws or memo.get("fixed") is not fixed:
        cover: dict = defaultdict(int)
        cells = []
        for w in ws:
            cs = _cells_of(w[:4])
            cells.append(cs)
            for c in cs:
                cover[c] += 1
        base = set(fixed)
        base.update(cover)
        if memo is None:
            memo = {}
        memo.update(ws=ws, fixed=fixed, cells=cells, cover=cover, base=base)
    cells, cover, base = memo["cells"], memo["cover"], memo["base"]
    anchors = [at for n, at in drawn.labels if n == name]
    own = {cell(a): set() for a in anchors}
    mine: dict = defaultdict(int)
    for i, w in enumerate(ws):
        if w[4] != name or not anchors:
            continue
        g = sr.box(*w[:4])
        near_ = [a for a in anchors if g.distance(sr.Point(a[0], a[1])) < 2.0]
        if near_:
            a = min(near_, key=lambda a: g.distance(sr.Point(a[0], a[1])))
            own[cell(a)] |= _cells_of(w[:4], 0.2)
            for c in cells[i]:
                mine[c] += 1
    out = base - {c for c, k in mine.items() if k == cover[c] and c not in fixed}
    for x, y in drawn.joints:
        out |= _cells_of((x - 0.5, y - 0.5, x + 0.5, y + 0.5))
    return out, own


def _loop_route(src: set, dst: set, wires: dict, stops: set, near: dict,
                blocked: set, ok_near: set, box, cap: int = LOOP_MAX) -> list | None:
    """Cheapest run of cells from a src cell to a dst cell. It never lies on,
    beside or across a wire of another piece (a crossing with no dot is
    schem_lint's wire_cross, and every site pass is gated on it: drawn, each
    one cost a round of kicad-cli calls to find and bar, and rf-plasma's
    layout went from 47 s to 873 s); never through what is blocked; turns cost
    LOOP_BEND. None when there's none under CAP (LOOP_MAX). Searched A*-wise, by
    the cells left to DST's box: a run that can't be had is given up once
    every way costs past LOOP_MAX, not after the whole sheet."""
    steps = ((1, 0), (-1, 0), (0, 1), (0, -1))
    if not dst:
        return None
    dx0, dx1 = min(c[0] for c in dst), max(c[0] for c in dst)
    dy0, dy1 = min(c[1] for c in dst), max(c[1] for c in dst)

    def left(c):
        return max(dx0 - c[0], 0, c[0] - dx1) + max(dy0 - c[1], 0, c[1] - dy1)

    heap, best, back = [], {}, {}
    for c in src:
        for d in steps:
            heapq.heappush(heap, (left(c), 0, c, d))
            best[(c, d)] = 0
            back[(c, d)] = None
    while heap:
        _f, cost, c, d = heapq.heappop(heap)
        if cost > best.get((c, d), 1e9) or _f > cap:
            continue
        if c in dst and back[(c, d)] is not None:
            out, k = [], (c, d)
            while k is not None:
                out.append(k[0])
                k = back[k]
            return out[::-1]
        for nd in steps:
            if nd == (-d[0], -d[1]):
                continue
            n = (c[0] + nd[0], c[1] + nd[1])
            if not (box[0] <= n[0] <= box[2] and box[1] <= n[1] <= box[3]):
                continue
            along = "h" if nd[1] == 0 else "v"
            if n not in dst:
                if n in blocked or n in src or n in stops or n in wires:
                    continue
                if any(o == along for p_, o in near.get(n, ()) if p_ not in ok_near):
                    continue
            nc = cost + 1 + (LOOP_BEND if nd != d and back[(c, d)] is not None else 0)
            if nc < best.get((n, nd), 1e9) and nc + left(n) <= cap:
                best[(n, nd)] = nc
                back[(n, nd)] = (c, d)
                heapq.heappush(heap, (nc + left(n), nc, n, nd))
    return None


def _loop_legs(run: list) -> list:
    """A run of cells as its straight legs, (from cell, to cell)."""
    legs, start = [], run[0]
    for i in range(1, len(run) - 1):
        a, b, c = run[i - 1], run[i], run[i + 1]
        if (b[0] - a[0], b[1] - a[1]) != (c[0] - b[0], c[1] - b[1]):
            legs.append((start, b))
            start = b
    legs.append((start, run[-1]))
    return legs


def _loop_joints(run: list, joined, ends: dict) -> list:
    """The ends of a run that need a junction: on a wire's middle, or on a
    point that already joins two things."""
    return [c for c in (run[0], run[-1]) if c in joined and ends.get(c, 0) != 1]


def _loop_forms(run: list, joined: set, ends: dict, stem: str) -> list[str]:
    """Wire forms for one run of cells, a junction where it lands on a wire's
    middle or on a point that already joins two things."""
    out = []
    for a, b in _loop_legs(run):
        pa, pb = pos(a), pos(b)
        out.append(f'(wire (pts (xy {fmt(pa[0])} {fmt(pa[1])}) (xy {fmt(pb[0])} {fmt(pb[1])})) '
                   f'(stroke (width 0) (type default)) (uuid "{_uuid(stem, "lw", a, b)}"))')
    for c in _loop_joints(run, joined, ends):
        p = pos(c)
        out.append(f'(junction (at {fmt(p[0])} {fmt(p[1])}) (diameter 0) '
                   f'(color 0 0 0 0) (uuid "{_uuid(stem, "lj", c)}"))')
    return out


def _drop_label(text: str, name: str, at) -> str:
    """The text without the local label NAME anchored at AT."""
    pat = re.compile(r'\(label\s+"%s"\s*\(at\s+([-\d.]+)\s+([-\d.]+)' % re.escape(name))
    for m in pat.finditer(text):
        if abs(float(m.group(1)) - at[0]) < 0.01 and abs(float(m.group(2)) - at[1]) < 0.01:
            i, depth = m.start(), 0
            for j in range(i, len(text)):
                depth += {"(": 1, ")": -1}.get(text[j], 0)
                if depth == 0:
                    k = j + 1
                    while i > 0 and text[i - 1] in " \t":
                        i -= 1
                    if k < len(text) and text[k] == "\n":
                        k += 1
                    return text[:i] + text[k:]
    return text


TWIN_NEAR = 20.32        # mm: one name twice on one wired piece, this near, is drawn twice


def _ends_at(d: "_Drawn") -> dict:
    """cell -> how many wire ends and pins meet there, plus two for each wire
    that runs on through it."""
    n: dict = defaultdict(int)
    for w in d.wires:
        for a, b in zip(w, w[1:]):
            for c in _run_cells(cell(a), cell(b))[1:-1]:
                n[c] += 2
        n[cell(w[0])] += 1
        n[cell(w[-1])] += 1
    for p in d.pins:
        n[p[0]] += 1
    return n


def label_twins(sheet: "Sheet") -> list[tuple]:
    """The local labels that say a name already said on the same wired piece
    within TWIN_NEAR: (name, at, stub), STUB the two-point wire the label
    alone ends, or None. Of each such pair one stays: a label at the tip of
    a stub of its own over one on the node itself, then the first. pd-trigger's
    site copy named the R14/R1 node VIND at the junction and again on a stub
    2.54 mm below it; a reader takes the two for two nets. One name at both
    ends of a long wire is left: it says where the wire goes."""
    d = _Drawn(sheet)
    piece, _ = _parts(d.wires, d.joints, [p[0] for p in d.pins], d.labels)
    meet = _ends_at(d)
    stub_of = {}
    for w in d.wires:
        if len(w) == 2:
            for tip in (w[0], w[1]):
                if meet[cell(tip)] == 1:
                    stub_of[cell(tip)] = tuple(map(tuple, w))
    groups: dict = defaultdict(list)
    for n, at in d.labels:
        c = cell(at)
        if c in piece:
            groups[(piece[c], n)].append(at)
    out = []
    for (_p, n), ats in groups.items():
        # keep stub tips first: a stub left with no name on it reads as a loose end
        ats = sorted(ats, key=lambda a: cell(a) not in stub_of)
        kept: list = []
        for at in ats:
            if any(math.dist(at, k) <= TWIN_NEAR for k in kept):
                out.append((n, at, stub_of.get(cell(at))))
            else:
                kept.append(at)
    return out


def _drop_forms(text: str, start: int, end: int, test) -> str:
    """TEXT without the top-level forms in [start, end) for which
    test(head, form text) holds, each with its own line."""
    cut = [(s, e) for h, s, e in forms(text, start, end) if test(h, text[s:e])]
    for s, e in reversed(cut):
        while s > 0 and text[s - 1] in " \t":
            s -= 1
        if e < len(text) and text[e] == "\n":
            e += 1
        text = text[:s] + text[e:]
    return text


def _drop_label_twins(path: Path, top: Path, before) -> list[str]:
    """On the site's copy, a name drawn twice on one wired node goes once
    (label_twins); a stub that only carried the dropped label goes with it,
    and a dot left joining fewer than three goes too. All at once, then the
    netlist and every schem_lint count are checked; if one moves the sheet
    goes back and each name is tried on its own (rf-plasma's match sheet
    kept three names drawn twice under the all-at-once try alone). Returns
    the names dropped."""
    import schem_lint as lint     # it imports this module: here, not at the top

    twins = label_twins(Sheet(path))
    if not twins:
        return []
    cli = _cli()
    names = sorted({n for n, _at, _s in twins})
    if _drop_twins_of(path, top, before, lint, cli, set(names)):
        return names
    if len(names) == 1:
        return []
    return [n for n in names if _drop_twins_of(path, top, before, lint, cli, {n})]


def _drop_twins_of(path: Path, top: Path, before, lint, cli, keep: set) -> bool:
    """_drop_label_twins' one try: drop the twins named in KEEP; the sheet
    stays changed only if the netlist holds and no schem_lint count rises."""
    twins = [t for t in label_twins(Sheet(path)) if t[0] in keep]
    if not twins:
        return False
    was_text = path.read_text(encoding="utf-8")
    was = _measure(lint, path, cli)
    text = was_text
    stubs = set()
    for n, at, stub in twins:
        text = _drop_label(text, n, at)
        if stub:
            stubs.add(frozenset(cell(p) for p in stub))

    def nums(form, key):
        m = re.search(r"\(%s\s+([-\d.]+)\s+([-\d.]+)" % key, form)
        return (float(m.group(1)), float(m.group(2))) if m else None

    def is_stub(h, form):
        if h != "wire":
            return False
        pts = re.findall(r"\(xy\s+([-\d.]+)\s+([-\d.]+)\)", form)
        return len(pts) == 2 and frozenset(cell((float(x), float(y))) for x, y in pts) in stubs

    if stubs:
        path.write_text(text, encoding="utf-8")
        text = _drop_forms(text, *Sheet(path).body, is_stub)
        path.write_text(text, encoding="utf-8")
        meet = _ends_at(_Drawn(Sheet(path)))

        def is_lone_dot(h, form):
            return h == "junction" and meet[cell(nums(form, "at"))] < 3
        text = _drop_forms(text, *Sheet(path).body, is_lone_dot)
    path.write_text(text, encoding="utf-8")
    ok = not diff_netlists(before, netlist(top))
    if ok:
        now = _measure(lint, path, cli)
        ok = not any(now[k] > was[k] for k in now if isinstance(now[k], int))
    if not ok:
        path.write_text(was_text, encoding="utf-8")
    return ok


def _wire_label_loops(path: Path, top: Path, before,
                      cap: int = LOOP_MAX, fan_cap: int | None = None,
                      free=None) -> list[str]:
    """On the site's copy of a drawn sheet, a signal whose pieces are joined
    only by a local label gets a wire between them where a clear run exists:
    electrometer's TIA drew U201's feedback R201/R202/C201 far left of it,
    tied on by the SUM1 and OUT1 labels alone. Each run goes round every
    body, name and field and never crosses or runs beside another wire.
    A label stays unless a run leaves through its own name; then it goes
    and the wire says it, but the joined net always keeps one label the run
    leaves clear (its name, and its tie to any third piece), or no run is
    drawn. Rails and grounds are left to their symbols.

    The runs are all drawn first, then the netlist and every schem_lint
    count on the sheet are checked once (kicad-cli takes seconds a call,
    and rf-plasma's ctrl sheet has dozens of runs). If the netlist moves or
    a count rises, the longest run of steps that passes is found by halving,
    the step after it is barred, and the drawing goes on from there. At
    most LOOP_STEPS runs a sheet, none costing past CAP; with FAN_CAP, a
    name split in LOOP_FAN pieces or more (a supply drawn as labels, as
    pd-trigger's VIND) costs at most that. With FREE, only those names are
    wired, each from the piece on its own pin cells (a dict of name to
    cells), chip or none: a seated supply link's output (pd-trigger's R14
    feeding R13, R10, R8 on VIND) has no chip on it. Returns the names
    wired."""
    import schem_lint as lint     # it imports this module: here, not at the top

    cli = _cli()
    sheet = Sheet(path)
    piece, names = _wired_parts(sheet)
    by_name = defaultdict(set)
    for p, ns in names.items():
        for n in ns:
            if not (_GND.search(n) or _RAIL.search(n)) or _NOT_RAIL.search(n):
                by_name[n].add(p)
    todo = sorted(n for n, ps in by_name.items() if len(ps) >= 2
                  and (free is None or n in free))
    if not todo:
        return []
    caps = {n: min(cap, fan_cap) for n, ps in by_name.items()
            if fan_cap is not None and len(ps) >= LOOP_FAN}
    ws = _loop_words(path)
    # a name printed on a wire goes first: its run takes that label away, and
    # an earlier name's run can fill the only room it has (bldc-drive's
    # MCU_HSE_XO walled in MCU_NRST, whose label then stayed on a wire). It
    # can cost another name its room too (bldc-drive's IO_CANL took
    # IO_CANH's, whose labels overlap), so where the two orders differ both
    # are drawn and the sheet with the lower counts stays.
    struck = {w for w, _s in lint.text_wire([w for w in ws if w[4] in todo], [
        _seg_box(a, b) for pts in sheet.wires for a, b in zip(pts, pts[1:])])}
    came = path.read_text(encoding="utf-8")
    best = None
    for order in (sorted(todo, key=lambda n: (n not in struck, n)), todo):
        path.write_text(came, encoding="utf-8")
        got = _loops_in_order(path, top, before, order, list(ws), cap, caps, free)
        if order == todo and best is None:
            return got        # one order only: nothing to weigh
        cost = sum(v for v in _measure(lint, path, cli).values() if isinstance(v, int))
        if best is None or (cost, -len(got)) < best[0]:
            best = ((cost, -len(got)), got, path.read_text(encoding="utf-8"))
    path.write_text(best[2], encoding="utf-8")
    return best[1]


def _loops_in_order(path: Path, top: Path, before, todo: list, ws: list,
                    cap: int, caps: dict, free) -> list[str]:
    """_wire_label_loops' runs, drawn in TODO's order and checked."""
    import schem_lint as lint     # it imports this module: here, not at the top

    cli = _cli()
    barred: set = set()
    was = None

    def good() -> bool:
        if diff_netlists(before, netlist(top)):
            return False
        now = _measure(lint, path, cli)
        # a run that joins two labelled pieces leaves the name said twice on
        # the one node (bms-4s's AFE_VC3: 12 runs refused for it); that is
        # _drop_label_twins' to tidy, run on the result below
        return not any(now[k] > was[k] for k in now
                       if isinstance(now[k], int) and k != "label_twin")

    steps: list = []          # (text before, name index, name, (src, hit), words before)
    first = 0
    for _round in range(LOOP_STEPS):
        _draw_loops(path, todo, first, ws, barred, steps, cap, caps, free)
        if not steps:
            return []
        if was is None:       # the sheet as it came: only once there are runs
            drawn = path.read_text(encoding="utf-8")
            path.write_text(steps[0][0], encoding="utf-8")
            was = _measure(lint, path, cli)
            path.write_text(drawn, encoding="utf-8")
        if good():
            break
        # steps[:lo] pass, steps[:hi] don't
        lo, hi = 0, len(steps)
        while hi - lo > 1:
            mid = (lo + hi) // 2
            path.write_text(steps[mid][0], encoding="utf-8")
            if good():
                lo = mid
            else:
                hi = mid
        bad = steps[hi - 1]
        path.write_text(bad[0], encoding="utf-8")
        barred.add((bad[2], bad[3]))
        first, ws = bad[1], bad[4]
        del steps[hi - 1:]
    # (out of rounds, the sheet holds steps[:lo], which passed)
    if steps:
        _drop_label_twins(path, top, before)
        # good() let a name said twice through for that tidy; if any is
        # left past what the sheet came with, no run stays
        if _measure(lint, path, cli)["label_twin"] > was["label_twin"]:
            path.write_text(steps[0][0], encoding="utf-8")
            return []
    return [s[2] for s in steps]


def _level(cells: set) -> bool:
    """Whether a name's text cells lie wider than tall: printed level."""
    if not cells:
        return False
    xs = [c[0] for c in cells]
    ys = [c[1] for c in cells]
    return max(xs) - min(xs) > max(ys) - min(ys)


def _seg_box(a: tuple, b: tuple) -> tuple:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))


def _crosses(name: str, at: tuple, ws: list, legs: list) -> bool:
    """Whether a leg in LEGS runs through the printed words of NAME's label
    at AT, by schem_lint's text_wire test."""
    import schem_lint as lint     # it imports this module: here, not at the top

    mine = [w for w in ws if w[4] == name
            and sr.box(*w[:4]).distance(sr.Point(at[0], at[1])) < 2.0]
    return bool(lint.text_wire(mine, legs))


def _draw_loops(path: Path, todo: list, first: int, ws: list, barred: set,
                steps: list, cap: int = LOOP_MAX, caps=None, free=None) -> None:
    """_wire_label_loops' drawing, from name TODO[FIRST] on: each run is
    logged in STEPS and the sheet written to PATH at the end; WS, the
    printed words, loses each label a run takes over. A (name, (src, hit))
    pair in BARRED is never drawn; CAPS holds a name's own CAP; a name in
    FREE starts from the piece on its given pin cells, chip or none."""
    sheet = Sheet(path)
    fixed = _loop_fixed(path) | _loop_marks(sheet, ws)
    d = _Drawn(sheet)
    memo: dict = {}
    pin_cells = [q[0] for q in d.pins]
    for ni in range(first, len(todo)):
        name = todo[ni]
        tried = set()
        while len(steps) < LOOP_STEPS:
            piece, names = _parts(d.wires, d.joints, pin_cells, d.labels)
            mine = defaultdict(set)
            for c, p in piece.items():
                if name in names.get(p, ()):
                    mine[p].add(c)
            if len(mine) < 2:
                break
            pins = defaultdict(int)
            ic_piece, jacks, reach = set(), set(), cap
            for c, i, shown, power in d.pins:
                if c in piece:
                    pins[piece[c]] += 1
                    if _CONNECTOR.match(sheet.syms[i].ref):
                        jacks.add(piece[c])
                    if shown >= 3 and not power:
                        ic_piece.add(piece[c])
            # from a chip pin's piece (the op-amp's) outward, and only then:
            # a loop back to a chip (a feedback, a sense line) reads as a
            # wire; wiring every split name crosses the sheet with long runs
            order = sorted(mine, key=lambda p: (p not in ic_piece, -pins[p],
                                                min(mine[p])))
            # a FREE name starts from its own given pin (the link's output),
            # then, if no run from there fits, from each other piece in turn
            # (pd-trigger's R10 to R8 on VIND, R14 boxed off by text)
            start = [piece[c] for c in (free or {}).get(name, ()) if piece.get(c) in mine]
            if start:
                srcs = list(dict.fromkeys(start + order))
            elif order[0] in ic_piece:
                srcs = order[:1]
            elif len(mine) == 2 and jacks & mine.keys():
                # no chip, but one run takes the name to its connector
                # (rf-load's TAP, from the divider to the SMA)
                srcs, reach = order[:1], min(cap, LOOP_SHORT)
            else:
                break
            wires, stops, near = _wire_maps(d, piece, pin_cells)
            blocked0, own = _loop_blocked(path, name, ws, d, fixed, memo)
            run = None
            for src_p in srcs:
                others = [p for p in order if p != src_p and (src_p, p) not in tried
                          and (name, (src_p, p)) not in barred]
                if not others:
                    continue
                blocked = set(blocked0)
                for c, cs in own.items():
                    if c not in piece or not (piece[c] == src_p or piece[c] in others):
                        blocked |= cs
                dst = set().union(*(mine[p] for p in others))
                # a run strays at most LOOP_ROOM cells past its ends' box: past
                # that it is a long way round, and a failed search stays small
                ends_ = mine[src_p] | dst
                xs = [c[0] for c in ends_]
                ys = [c[1] for c in ends_]
                box = (min(xs) - LOOP_ROOM, min(ys) - LOOP_ROOM,
                       max(xs) + LOOP_ROOM, max(ys) + LOOP_ROOM)
                run = _loop_route(mine[src_p], dst, wires, stops - dst, near, blocked,
                                  {src_p, *others}, box, (caps or {}).get(name, reach))
                if run is not None:
                    break
            if run is None:
                break
            hit = piece[run[-1]]
            tried.add((src_p, hit))
            ends = defaultdict(int)
            for pts in d.wires:
                for a in (pts[0], pts[-1]):
                    ends[cell(a)] += 1
            for c in pin_cells:
                ends[c] += 1
            text = d.text
            forms_ = _loop_forms(run, wires, ends, f"{path.name}/{name}")
            m = text.rfind("(sheet_instances")
            at = m if m >= 0 else text.rstrip().rfind(")")
            new = text[:at] + "\n\t".join(forms_) + "\n\t" + text[at:]
            ran = set(run)
            drop = sorted(c for c, cs in own.items() if (cs - {c}) & ran)
            # the joined pair keeps a label its run leaves clear: with none
            # left its net is renamed and a third piece of the name is cut
            # off from it (rf-plasma's M_C1_3); one the run lies along is a
            # text_wire hit
            if not any(piece.get(c) in (src_p, hit) for c in own if c not in drop):
                # all would go: a level name the run only grazes may stay
                # (pd-trigger's HV_OK, run up through Q1's turned name and
                # in under D6's), if no leg of the run crosses its words:
                # the sheet's lint check alone misses a hit another run's
                # dropped label makes up for (iso-io's USB_UDN)
                legs = [_seg_box(pos(a), pos(b)) for a, b in _loop_legs(run)]
                keep = [c for c in drop if piece.get(c) in (src_p, hit)
                        and _level(own[c]) and not _crosses(name, pos(c), ws, legs)]
                if not keep:
                    continue
                drop = [c for c in drop if c != keep[0]]
            gone = []
            for c in drop:
                new = _drop_label(new, name, pos(c))
                gone.append(pos(c))
            steps.append((text, ni, name, (src_p, hit), ws))
            d.text = new
            d.wires += [[pos(a), pos(b)] for a, b in _loop_legs(run)]
            d.joints += [pos(c) for c in _loop_joints(run, wires, ends)]
            if gone:
                d.labels = [(n, at) for n, at in d.labels if not (n == name and any(
                    abs(at[0] - g[0]) < 0.01 and abs(at[1] - g[1]) < 0.01 for g in gone))]
                ws = [w for w in ws if not (w[4] == name and any(
                    sr.box(*w[:4]).distance(sr.Point(g[0], g[1])) < 2.0 for g in gone))]
    path.write_text(d.text, encoding="utf-8")


RAIL_TIE_MAX = 200       # LOOP_MAX for a rail's run between connectors
_CHOKE = re.compile(r"^F?L\d", re.I)
_CARRIES = re.compile(r"^(F|D|L|FB|FL)\d", re.I)   # a part a supply runs through
_CONNECTOR = re.compile(r"^(J|P|CN|X|USB)\d", re.I)
# a connector's value that says it is an input ("MAINS IN", "LINE IN R/GND/L"),
# in capitals: "in" is also inches
_INPUT = re.compile(r"(?<![A-Za-z0-9])(V?IN|INPUT|INLET)(?![A-Za-z])")
_OUTPUT = re.compile(r"(?<![A-Za-z0-9])(V?OUT|OUTPUT|OUTLET)(?![A-Za-z])")


def _taps_rails(sheet: Sheet, s: Sym) -> bool:
    """A connector that brings out three supplies or more: a header to measure
    at or borrow from, not a way in or out."""
    nets = [sheet.pin_net.get((s.key(), p.num)) for p in s.pins]
    return bool(_CONNECTOR.match(s.ref)) and len(
        {n.id for n in nets if n is not None and n.rail and not n.ground and not n.low}) >= 3


def _rail_tie_nets(sheet: Sheet, path: bool = False) -> list:
    """Supply rails (not grounds) with two or more ports (_rail_ports): a
    power path through the board, drawn only as its rail's arrows.
    pd-trigger's VBUS ran J1 to J2 as eight arrows and no wire. `path`: the
    main path is drawn already, so a header that only taps it is no port
    (pcb-0021-a's battery rail ran a long way round to its header)."""
    out = []
    for n in sheet.nets:
        if not n.rail or n.ground or not n.power:
            continue
        if len({s.ref for s, _p in _rail_ports(sheet, n) if not (path and _taps_rails(sheet, s))}) >= 2:
            out.append(n)
    return out


def _rail_ports(sheet: Sheet, net) -> list[tuple[Sym, Pin]]:
    """The pins a supply rail enters or leaves the board by: a connector's,
    and that of a fuse or diode fed from a connector through nothing but
    parts in series (rf-load's J3, F1, D1 to +12V)."""
    out = []
    for s, p in net.pins:
        if s.is_power:
            continue
        if _CONNECTOR.match(s.ref):
            out.append((s, p))
            continue
        at, pin, seen = s, p, set()
        while _CARRIES.match(at.ref) and not _LED.search(at.value) and len(at.pins) == 2 \
                and at.key() not in seen:
            seen.add(at.key())
            far = next(q for q in at.pins if q.num != pin.num)
            n = sheet.pin_net.get((at.key(), far.num))
            if n is None or n is net or n.ground or n.power or len(n.pins) != 2:
                break
            at, pin = next(((x, q) for x, q in n.pins if x is not at), (at, far))
            if _CONNECTOR.match(at.ref):
                out.append((s, p))
                break
    return out


def _rail_syms(path: Path, sheet: Sheet, net) -> list[dict]:
    """NET's power symbols on PATH: ref, pin cell, the cells its body and
    printed name cover (padded), and its form's span in the text."""
    rs = sr.Sheet(path)
    props = {(d["ref"], round(d["at"][0], 2), round(d["at"][1], 2)): d for d in rs.symbols}
    spans = {}
    for head, a, b in sheet.top_forms:
        if head == "symbol":
            m = re.search(r'\(uuid "?([^")\s]+)"?\)', sheet.text[a:b])
            if m:
                spans.setdefault(m.group(1), (a, b))
    out = []
    for s in net.power:
        if s.is_flag or s.uuid not in spans:
            continue
        pins = s.visible_pins()
        if len(pins) != 1:
            continue
        body = set()
        d = props.get((s.ref, round(s.at[0], 2), round(s.at[1], 2)))
        texts = []
        mid = cell(s.pin_page(pins[0]))
        if d is not None:
            ob = rs.body_obstacle(d)
            if ob is not None and not ob.is_empty:
                body |= _cells_of(ob.bounds)
                mid = ((ob.bounds[0] + ob.bounds[2]) / 2 / G, (ob.bounds[1] + ob.bounds[3]) / 2 / G)
            for p in d["props"].values():
                if p["hidden"] or p["at"] is None or not p["value"]:
                    continue
                tb = sr.text_box(p["value"], p["at"], p["size"], p["thick"],
                                 p["justify"], p["angle"]).bounds
                texts.append(tb)
                body |= _cells_of(tb)
        out.append(dict(ref=s.ref, pin=cell(s.pin_page(pins[0])), cells=body, mid=mid,
                        texts=texts, span=spans[s.uuid]))
    return out


def _cut_span(text: str, a: int, b: int) -> str:
    """TEXT without the form at [a, b) and the blank it sat on."""
    while a > 0 and text[a - 1] in " \t":
        a -= 1
    if b < len(text) and text[b] == "\n":
        b += 1
    return text[:a] + text[b:]


def _wire_maps(d: "_Drawn", piece: dict, pin_cells: list) -> tuple[dict, set, dict]:
    """Cell -> the ways a wire runs through it; the cells a new run may not
    pass (wire ends, joints, pins); cell -> (piece, way) of each wire beside
    it."""
    wires = defaultdict(set)
    stops = set()
    for pts in d.wires:
        for a, b in zip(pts, pts[1:]):
            ca, cb = cell(a), cell(b)
            o = "h" if ca[1] == cb[1] else "v" if ca[0] == cb[0] else "s"
            for c in _run_cells(ca, cb):
                wires[c].add(o)
            stops.update((ca, cb))
    stops.update(cell(j) for j in d.joints)
    stops.update(pin_cells)
    near = defaultdict(set)
    for c, os_ in wires.items():
        for dd in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for o in os_:
                near[(c[0] + dd[0], c[1] + dd[1])].add((piece.get(c), o))
    return wires, stops, near


def _at_foot(arrow: dict, ran: set) -> bool:
    """Whether a run meets ARROW only on the line through its pin, square to
    the way it points."""
    (px, py), (ax, ay) = arrow["pin"], arrow["mid"]
    up = abs(ay - py) > abs(ax - px)
    return all((c[1] == py) if up else (c[0] == px) for c in arrow["cells"] & ran)


def _rail_tie_step(path: Path, net, tried: set, cap: int) -> str | None:
    """One run of NET's rail on PATH from a port's piece to another of
    the rail's pieces, or None. An arrow the run passes through goes, the
    wire carrying the rail on from its pin, so a run must take in the pin of
    each arrow it touches and leave every joined piece one arrow."""
    sheet = Sheet(path)
    name = net.name()
    syms = _rail_syms(path, sheet, net)
    if not syms:
        return None
    d = _Drawn(sheet)
    pin_cells = [q[0] for q in d.pins]
    piece, _names = _parts(d.wires, d.joints, pin_cells, [])
    conn = set()
    ports = _rail_ports(sheet, net)
    for s, p in ports:
        c = cell(s.pin_page(p))
        if c in piece:
            conn.add(piece[c])
    if len(conn) < 2:
        return None
    arrows = defaultdict(list)
    for a in syms:
        if a["pin"] in piece:
            arrows[piece[a["pin"]]].append(a)
    cells_of = defaultdict(set)
    for c, p in piece.items():
        cells_of[p].add(c)
    rail_pieces = set(arrows) | conn
    ws = [w for w in _loop_words(path)
          if not (w[4] == name and any(_overlap(w[:4], t) for a in syms for t in a["texts"]))]
    fixed = _loop_fixed(path, frozenset(a["ref"] for a in syms))
    blocked = set(fixed)
    # a part's own padding walls in the tip of its pin: a run may leave a fuse's
    # or diode's square to the pin, a pin's length off the body
    for s, p in ports:
        if _CONNECTOR.match(s.ref) or len(s.pins) != 2:
            continue
        x, y = cell(s.pin_page(p))
        ox, oy = cell(s.pin_page(next(q for q in s.pins if q.num != p.num)))
        blocked -= {(x - 1, y), (x + 1, y)} if x == ox else {(x, y - 1), (x, y + 1)} if y == oy else set()
    for w in ws:
        blocked |= _cells_of(w[:4])
    for x, y in d.joints:
        blocked |= _cells_of((x - 0.5, y - 0.5, x + 0.5, y + 0.5))
    wires, stops, near = _wire_maps(d, piece, pin_cells)
    for src_p in sorted(conn, key=lambda p: min(cells_of[p])):
        others = [p for p in rail_pieces if p != src_p and (src_p, p) not in tried]
        if not others:
            continue
        mine = {src_p, *others}
        # the arrows of pieces the run can't join block it; its own may go
        bl = set(blocked)
        for p in rail_pieces:
            if p not in mine:
                for a in arrows.get(p, ()):
                    bl |= a["cells"]
        dst = set().union(*(cells_of[p] for p in others))
        ends_ = cells_of[src_p] | dst
        xs = [c[0] for c in ends_]
        ys = [c[1] for c in ends_]
        box = (min(xs) - LOOP_ROOM, min(ys) - LOOP_ROOM, max(xs) + LOOP_ROOM, max(ys) + LOOP_ROOM)
        run = _loop_route(cells_of[src_p], dst, wires, stops - dst, near, bl,
                          mine, box, cap)
        if run is None:
            continue
        hit = piece[run[-1]]
        tried.add((src_p, hit))
        ran = set(run)
        drop = [a for p in (src_p, hit) for a in arrows.get(p, ()) if a["cells"] & ran]
        if any(a["pin"] not in ran for a in drop):
            return ""
        if not [a for a in arrows.get(src_p, []) + arrows.get(hit, []) if a not in drop]:
            # a run along the foot of an arrow can keep it: the wire only
            # passes its pin (rf-load's D1 to C1, each with its own +12V)
            stay = next((a for a in drop if _at_foot(a, ran)), None)
            if stay is None:
                return ""
            drop.remove(stay)
        dropped = {a["pin"] for a in drop}
        ends = defaultdict(int)
        for pts in d.wires:
            for e in (pts[0], pts[-1]):
                ends[cell(e)] += 1
        for c, _i, _shown, power in d.pins:
            if not (power and c in dropped):
                ends[c] += 1
        text = d.text
        for a in sorted(drop, key=lambda a: -a["span"][0]):
            text = _cut_span(text, *a["span"])
        forms_ = _loop_forms(run, wires, ends, f"{path.name}/rail/{name}")
        m = text.rfind("(sheet_instances")
        at = m if m >= 0 else text.rstrip().rfind(")")
        return text[:at] + "\n\t".join(forms_) + "\n\t" + text[at:]
    return None


def _wire_rail_ties(path: Path, top: Path, before, cap: int = RAIL_TIE_MAX,
                    drawn: bool = False) -> list[str]:
    """On the site's copy, a supply rail that runs between connectors gets a
    wire where a clear run joins its pieces, connector first: a pass-through
    reads as a wire, not as arrows far apart. Each run is kept only if the
    netlist holds and no schem_lint count rises. Returns the rails wired."""
    import schem_lint as lint     # it imports this module: here, not at the top

    cli = _cli()
    done = []
    was = None
    for net_name in [n.name() for n in _rail_tie_nets(Sheet(path), drawn)]:
        tried: set = set()
        for _step in range(LOOP_STEPS):
            nets = [n for n in _rail_tie_nets(Sheet(path), drawn) if n.name() == net_name]
            if not nets:
                break
            old = path.read_text(encoding="utf-8")
            new = _rail_tie_step(path, nets[0], tried, cap)
            if new is None:
                break
            if not new:
                continue
            if was is None:
                was = _measure(lint, path, cli)
            path.write_text(new, encoding="utf-8")
            now = _measure(lint, path, cli)
            if diff_netlists(before, netlist(top)) or any(
                    now[k] > was[k] for k in now if isinstance(now[k], int)):
                if diff_netlists(before, netlist(top)) or not _mended(path, top, before, was, now, cli):
                    path.write_text(old, encoding="utf-8")
                    continue
                now = _measure(lint, path, cli)
            was = now
            if net_name not in done:
                done.append(net_name)
    return done


REPACK_PAD = 2.54     # clear space kept round a moved group, mm


def _sheet_items(path: Path):
    """Each placed form of a drawn sheet, as (head, (a, b) its span, its
    points, its ink boxes, its Sym or None), with the Sheet read: what
    _wired_groups joins and _pull_tails moves. None when the sheet holds a
    form this does not know how to bound (a drawn line, an image, a bus
    entry)."""
    from shapely.geometry import LineString, box as sbox
    sheet = Sheet(path)
    rs = sr.Sheet(path)
    text = sheet.text
    props = {}
    for d in rs.symbols:
        props[(d["ref"], d["unit"], round(d["at"][0], 2), round(d["at"][1], 2))] = d
    by_uuid = {s.uuid: s for s in sheet.syms}
    items = []
    for head, a, b in sheet.top_forms:
        f = text[a:b]
        if head in ("lib_symbols", "title_block", "paper", "uuid", "version",
                    "generator", "generator_version", "sheet_instances",
                    "symbol_instances", "embedded_fonts"):
            continue
        if head == "symbol":
            s = None
            for m in re.finditer(r'\(uuid "?([^")\s]+)"?\)', f):
                if m.group(1) in by_uuid:
                    s = by_uuid[m.group(1)]
                    break
            if s is None:
                return None
            pts = [s.pin_page(p) for p in s.visible_pins()]
            ink = [s.body_box()]
            d = props.get((s.ref, s.unit, round(s.at[0], 2), round(s.at[1], 2)))
            if d is not None:
                for p in d["props"].values():
                    if p["hidden"] or p["at"] is None or not p["value"]:
                        continue
                    ink.append(sr.text_box(p["value"], p["at"], p["size"], p["thick"],
                                           p["justify"], p["angle"]).bounds)
            items.append((head, (a, b), pts, ink, s))
        elif head == "wire":
            pts = [tuple(map(float, m)) for m in
                   re.findall(r'\(xy (-?[\d.]+) (-?[\d.]+)\)', f)]
            items.append((head, (a, b), pts, [LineString(pts).bounds], None))
        elif head in ("junction", "no_connect", "label", "global_label",
                      "hierarchical_label", "text"):
            m = re.search(r'\(at (-?[\d.]+) (-?[\d.]+)', f)
            if not m:
                return None
            at = (float(m.group(1)), float(m.group(2)))
            ink = [(at[0] - 1, at[1] - 1, at[0] + 1, at[1] + 1)]
            if head not in ("junction", "no_connect"):
                for k, g, n in rs.statics:
                    if k == head and g.intersects(sbox(at[0] - 0.3, at[1] - 0.3,
                                                  at[0] + 0.3, at[1] + 0.3)) \
                            and n.split(" ", 1)[-1] == re.match(r'\(\w+ "((?:[^"\\]|\\.)*)"', f).group(1):
                        ink.append(g.bounds)
            items.append((head, (a, b), [] if head == "text" else [at], ink, None))
        else:
            return None
    return sheet, items


NOTE_LEAD = 4.0       # mm between two text lines that read as one note


def _wired_groups(path: Path):
    """The wire-joined groups of a drawn sheet, for moving whole: a list of
    (form spans, cells the group's ink covers). A group is the symbols, wires,
    junctions, no-connects and labels joined through their points; a note is a
    group of its own, its lines (texts overlapping in x, NOTE_LEAD or less
    apart) one group. None when the sheet holds a form this does not know how
    to bound (a drawn line, an image, a bus entry): nothing is moved then."""
    got = _sheet_items(path)
    if got is None:
        return None
    parent: dict = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    items = [(span, pts, ink) for _h, span, pts, ink, _s in got[1]]
    segs = []
    for head, _span, pts, _ink, _s in got[1]:
        if head == "wire":
            for p, q in zip(pts, pts[1:]):
                segs.append((cell(p), cell(q)))
    # joins: shared points, and a point lying on a wire run
    on_run = {}
    for k, (p, q) in enumerate(segs):
        for c in _run_cells(p, q):
            on_run.setdefault(c, []).append(k)
    seg_key = {k: ("s", k) for k in range(len(segs))}
    for k, (p, q) in enumerate(segs):
        parent[find(("s", k))] = find(p)
        parent[find(q)] = find(p)
    groups = defaultdict(list)
    for i, (span, pts, ink) in enumerate(items):
        key = ("i", i)
        find(key)
        for p in pts:
            c = cell(p)
            parent[find(c)] = find(key)
            for k in on_run.get(c, ()):
                parent[find(seg_key[k])] = find(key)
    # a note's lines are one paragraph: pcb-0005-a's power note, one text per
    # line, was packed with its last line set beside the line above it
    lines = [(i, (min(b[0] for b in ink), min(b[1] for b in ink),
                  max(b[2] for b in ink), max(b[3] for b in ink)))
             for i, (head, _sp, _p, ink, _s) in enumerate(got[1]) if head == "text"]
    for i, a in lines:
        for j, b in lines:
            if i < j and a[0] < b[2] and b[0] < a[2] \
                    and max(a[1], b[1]) - min(a[3], b[3]) <= NOTE_LEAD:
                parent[find(("i", j))] = find(("i", i))
    for i, it in enumerate(items):
        groups[find(("i", i))].append(it)
    out = []
    for its in groups.values():
        cells = set()
        for _span, _pts, ink in its:
            for bx in ink:
                cells |= _cells_of(bx, 0.0)
        out.append(([it[0] for it in its], cells))
    return out


_POINT = re.compile(r"\((at|xy|start|end|center|mid) (-?[\d.]+) (-?[\d.]+)")


def _shift_form(form: str, dx: float, dy: float) -> str:
    """One placed form's text moved by (dx, dy)."""
    def num(v):
        t = f"{v:.4f}".rstrip("0").rstrip(".")
        return "0" if t in ("-0", "") else t
    return _POINT.sub(lambda m: f"({m.group(1)} {num(float(m.group(2)) + dx)} "
                                f"{num(float(m.group(3)) + dy)}", form)


def _repack_wired(path: Path, top: Path, before, *, after_shortcut=False) -> str | None:
    """On the site's copy of a drawn sheet, the groups that hang past the
    next smaller paper move inside it, to the nearest clear spot, and the sheet
    is fitted: electrometer's analog sheet sat on A2 for a row of decoupling
    caps 30 mm past an A3's edge, with room for them below the ADC. A group
    moves whole, by whole grid steps, so nothing it joins changes; the move
    is undone if the netlist moves or any schem_lint count rises. Returns
    the paper it ends on, or None when it stays as it was."""
    import schlib
    import schem_lint as lint     # it imports this module: here, not at the top
    text = path.read_text(encoding="utf-8")
    bb = schlib.drawn_bounds(path)
    if bb is None:
        return None
    dw = bb[2] - bb[0] + 2 * schlib.FIT_MARGIN
    dh = bb[3] - bb[1] + 2 * schlib.FIT_MARGIN
    now = next((i for i, (n, w, h) in enumerate(schlib.PAPERS)
                if schlib._area_for(w, h, dw, dh)), len(schlib.PAPERS))
    if now == 0:
        return None
    groups = _wired_groups(path)
    if not groups:
        return None
    pad = round(REPACK_PAD / G)
    _n, w, h = schlib.PAPERS[now - 1]
    names = {id(spans): {m.group(1) for a, b in spans for m in [re.match(
        r'\((?:label|global_label|hierarchical_label) "([^"]*)"', text[a:b])] if m}
        for spans, _c in groups}
    # a name on many groups is a rail here too: pd-trigger's VIND, on the
    # CH224K's group, drew Q1's tied block to the controller, a page away
    fan = {}
    for v in names.values():
        for n in v:
            fan[n] = fan.get(n, 0) + 1
    names = {k: {n for n in v if fan[n] < GATHER_FAN} for k, v in names.items()}
    # the window holds on the biggest circuit, not a note: rf-de-20m's hk
    # note, 28 lines in one group, outweighed the buck and took the window,
    # the sheet stayed on A1 and the buck's FB tie grew too long to wire
    parts = [c for spans, c in groups
             if any(text.startswith("(symbol", a) for a, _b in spans)]
    anchor = max(parts, key=len) if parts else None
    was = None
    # a group's ink here is an estimate of what the fit measures: plan in a
    # window cut in by a few cells, and wider cuts when the fit says no
    # tied groups whole first; if that leaves no room, each on its own
    for cut, ties in ((2, names), (2, None), (4, names), (4, None),
                      (8, names), (8, None)):
        best = _repack_plan(groups, w, h, cut, pad, ties, anchor, after_shortcut=after_shortcut)
        if best is None:
            continue
        new = text
        for a, b, d in sorted(((a, b, d) for spans, d in best for a, b in spans),
                              reverse=True):
            new = new[:a] + _shift_form(new[a:b], d[0] * G, d[1] * G) + new[b:]
        if was is None:
            was = _measure(lint, path, _cli())
        path.write_text(new, encoding="utf-8")
        _fit(path)
        m = re.search(r'\(paper "([^"]*)"\)', path.read_text(encoding="utf-8"))
        paper = m.group(1) if m else ""
        smaller = paper in [n for n, _w, _h in schlib.PAPERS[:now]]
        if not smaller or diff_netlists(before, netlist(top)):
            path.write_text(text, encoding="utf-8")
            continue
        up = [k for k, v in _measure(lint, path, _cli()).items()
              if isinstance(v, int) and v > was[k]]
        if up and ties is not None and all(k.startswith("text_") for k in up):
            # a tied block moved whole may land a name on a neighbour's:
            # pd-trigger's Q1 block, one text_touch from staying together
            _settle_wired_text(path, top, before)
            up = [k for k, v in _measure(lint, path, _cli()).items()
                  if isinstance(v, int) and v > was[k]]
        if not up and not diff_netlists(before, netlist(top)):
            return paper
        path.write_text(text, encoding="utf-8")
    return None


def _mirrored_form(form: str, head: str, y0: float, slide: bool = False) -> str:
    """One placed form's text mirrored top to bottom about the line y = y0: a
    wire, junction or label, or a power symbol, which is the same left to
    right and so only turns. Its words stay upright. With SLIDE a power symbol
    goes across as it is, without turning."""
    if slide:
        dy = 2 * (y0 - float(_POINT.search(form).group(3)))
        return _POINT.sub(lambda m: f"({m.group(1)} {m.group(2)} "
                                    f"{fmt(round(float(m.group(3)) + dy, 4))}", form)
    form = _POINT.sub(lambda m: f"({m.group(1)} {m.group(2)} "
                                f"{fmt(round(2 * y0 - float(m.group(3)), 4))}", form)
    if head == "symbol":
        turns = {0: 180, 180: 0}
    elif head.endswith("label"):
        turns = {90: 270, 270: 90}
    else:
        return form
    form = re.sub(r"(\(at \S+ \S+ )(-?[\d.]+)\)", lambda m: m.group(1) + fmt(
        turns.get(round(float(m.group(2))) % 360, float(m.group(2)))) + ")", form, count=1)
    return match_label_justify(form)[0] if head != "symbol" else form


def _flip_edits(path: Path, s: Sym, tuck: bool = False) -> list[tuple[int, int, str]] | None:
    """The edits that turn one wired transistor over where it stands: the part
    mirrored about its gate, and the stubs on its drain and source, with the
    marks and names they end in, mirrored with it. None unless the gate stays
    put, source and drain change places, and the stubs hold no other part.
    With TUCK a name that ends a bent stub is pulled level with the pin, so no
    tail points on at the wire below: electrometer's K1_COIL then lined up with
    the gate's wire, 6 mm further down."""
    got = _sheet_items(path)
    roles = q_pins(s)
    if got is None or roles is None or s.mirror or s.at[2] % 180:
        return None
    sheet, items = got
    y0 = s.at[1]
    at = {r: {cell(s.pin_page(p)) for p in ps} for r, ps in roles.items()}
    swap = {"ctl": "ctl", "src": "drn", "drn": "src"}
    mirror = next((m for m in ("x", "y")
                   if all({cell(s.pin_page(p, s.at, m)) for p in ps} == at[swap[r]]
                          for r, ps in roles.items())), None)
    if mirror is None:
        return None
    piece, _names = _wired_parts(sheet)
    ends = {piece.get(c) for r in ("src", "drn") for c in at[r]}
    if None in ends or ends & {piece.get(c) for c in at["ctl"]}:
        return None
    held = {piece[cell(q)] for _h, _s, pts, _i, sym in items if sym is not None and sym.is_power
            for q in pts if piece.get(cell(q)) in ends}
    level = {piece[c]: 2 * y0 - s.pin_page(roles[r][0])[1] for r in ("src", "drn")
             for c in at[r] if piece[c] not in held} if tuck else {}
    if tuck and not level:
        return None
    edits = []
    for head, (a, b), pts, _ink, sym in items:
        on = next((piece[cell(q)] for q in pts if piece.get(cell(q)) in ends), None)
        if on is None:
            continue
        form = sheet.text[a:b]
        if sym is not None and not sym.is_power:
            if sym.uuid != s.uuid:
                return None
            form = re.sub(r"(\(at \S+ \S+ \S+\))", rf"\1 (mirror {mirror})", form, count=1)
        else:
            # a mark that points back at the part ends pointing away from it
            up = sym is not None and _power_points_down(sym) == (sym.at[2] % 360 == 180)
            slide = sym is not None and sym.at[2] % 180 == 0 and up == (sym.at[1] > y0)
            form = _mirrored_form(form, head, y0, slide)
            if on in level:
                form = _POINT.sub(lambda m: f"({m.group(1)} {m.group(2)} {fmt(level[on])}", form)
                ends_at = {m.group(0).split(" ", 1)[1] for m in _POINT.finditer(form)}
                if head == "wire" and len(ends_at) == 1:
                    form = ""       # nothing left of the tail
        edits.append((a, b, form))
    return edits


def _flip_wired_parts(path: Path, top: Path, before) -> list[str]:
    """On the site's copy of a drawn sheet, a transistor drawn against the
    current is turned over where it stands, its supply arrow and its load
    changing places with it: hc-power's Q31, a P part, had +12V_SH hanging
    under it and the heater it feeds above. The redraw does this for the
    sheets it places, and an already wired one kept seven such parts. Each is
    left as it was if the netlist moves or any schem_lint count rises, after a
    second try with the names on its pins pulled in.
    Returns the parts turned."""
    import schem_lint as lint     # it imports this module: here, not at the top
    was, turned = None, []
    todo = [(s.uuid, tuck) for s in Sheet(path).syms if q_against(s) for tuck in (False, True)]
    for uid, tuck in todo:
        s = next(q for q in Sheet(path).syms if q.uuid == uid)
        edits = _flip_edits(path, s, tuck) if q_against(s) else None
        if not edits:
            continue
        old = new = path.read_text(encoding="utf-8")
        for a, b, form in sorted(edits, reverse=True):
            new = new[:a] + form + new[b:]
        if was is None:
            was = _measure(lint, path, _cli())
        path.write_text(new, encoding="utf-8")
        now = _measure(lint, path, _cli())
        if any(v > was.get(k, 0) for k, v in now.items() if isinstance(v, int) and k != "words") \
                or diff_netlists(before, netlist(top)):
            path.write_text(old, encoding="utf-8")
            continue
        was = now
        turned.append(s.ref)
    return turned


def _repack_and_settle(path: Path, top: Path, before) -> tuple[str | None, int]:
    """A drawn sheet's repack, then its text settled. The repack is checked
    against the sheet before any text is settled, so a tighter page that
    leaves the names no room could pass and end worse than the sheet settled
    where it stood (rf-plasma's ctrl, 9 name overlaps for 7). Then the names
    are settled first and the repack tried on that, and if that is worse too
    the sheet keeps its page. Returns the paper it moved to, if any, and how
    many fields moved."""
    import schem_lint as lint     # it imports this module: here, not at the top

    def worse(than: dict) -> bool:
        return any(v > than[k] for k, v in _measure(lint, path, _cli()).items()
                   if isinstance(v, int))

    old = path.read_text(encoding="utf-8")
    paper = _repack_wired(path, top, before)
    moved = _settle_wired_text(path, top, before)
    if not paper:
        return None, moved
    packed = path.read_text(encoding="utf-8")
    path.write_text(old, encoding="utf-8")
    stay = _settle_wired_text(path, top, before)
    settled, was = path.read_text(encoding="utf-8"), _measure(lint, path, _cli())
    path.write_text(packed, encoding="utf-8")
    if not worse(was):
        return paper, moved
    path.write_text(settled, encoding="utf-8")
    paper = _repack_wired(path, top, before)
    if paper:
        more = _settle_wired_text(path, top, before)
        if not worse(was):
            return paper, stay + more
        path.write_text(settled, encoding="utf-8")
    return None, stay


FOLD_TAIL = 2 * G     # a folded row's end wire runs this far past its parts, mm
FOLD_STEP = 2 * G     # every second one runs this much further
FOLD_GAP = 4 * G      # clear height between two rows; the return wire runs mid-way
FOLD_ENDS = 2 * (FOLD_TAIL + FOLD_STEP + G)   # what the end wires add to a row, mm


def _fold_boxes(path: Path, sheet: Sheet, items: list) -> list[tuple]:
    """The box each of _sheet_items' forms fills. Those pad a dot and a name's
    anchor by 1 mm, which hid every place hv-ballast's row could be cut."""
    from shapely.geometry import Point
    names = [(k, n.split(" ", 1)[-1], g) for k, g, n in sr.Sheet(path).statics
             if k.endswith("label")]
    out = []
    for head, (a, b), pts, ink, _sym in items:
        if head == "junction":
            ink = [(*pts[0], *pts[0])]
        elif head.endswith("label"):
            name = re.match(r'\(\w+ "((?:[^"\\]|\\.)*)"', sheet.text[a:b]).group(1)
            ink = [(*pts[0], *pts[0])] + [
                g.bounds for k, n, g in names if k == head and n == name
                and g.distance(Point(pts[0])) < LABEL_LIFT + 0.5]
        out.append(tuple(f(q[k] for q in ink) for k, f in enumerate((min, min, max, max))))
    return out


def _fold_cuts(items: list, boxes: list) -> list[tuple[float, int]]:
    """Where a drawn sheet can be cut from top to bottom through one level wire
    and nothing else: (x, which item the wire is), left to right. ITEMS are
    _sheet_items' forms and BOXES what each fills."""
    lo, hi = min(b[0] for b in boxes), max(b[2] for b in boxes)
    cuts = []
    for k in range(math.ceil(lo / G), math.floor(hi / G)):
        x = (k + 0.5) * G
        over = [i for i, b in enumerate(boxes) if b[0] < x < b[2]]
        if len(over) == 1 and items[over[0]][0] == "wire" \
                and boxes[over[0]][1] == boxes[over[0]][3]:
            cuts.append((x, over[0]))
    return cuts


def _fold_rows(cuts: list, lo: float, hi: float, wide: float) -> list | None:
    """The fewest of CUTS that leave no row longer than WIDE between LO and HI,
    the rows as even as they go; None if some stretch has no cut in it."""
    def rows(limit):
        took, at = [], lo
        while hi - at > limit:
            c = max((c for c in cuts if at < c[0] <= at + limit), default=None)
            if c is None:
                return None
            took.append(c)
            at = c[0]
        return took
    best = rows(wide)
    while best:
        wide -= G
        got = rows(wide)
        if got is None or len(got) > len(best):
            break
        best = got
    return best


def _folded(sheet: Sheet, items: list, boxes: list, took: list) -> tuple[str, float, float]:
    """The sheet's text with the drawing cut at TOOK and its pieces set under
    each other, and the width and height it then has. Each piece moves whole. A
    cut wire goes on from the end of its row, back between the rows, to the
    start of the next."""
    edges, ends = [x for x, _i in took], {w for _x, w in took}
    row_of = [sum(b[0] > x for x in edges) for b in boxes]
    ink = [[b for i, b in enumerate(boxes) if row_of[i] == r and i not in ends]
           for r in range(len(took) + 1)]
    box = [[f(b[k] for b in bs) for k, f in enumerate((min, min, max, max))] for bs in ink]
    left, moves, mids = snap(box[0][0]), [(0.0, 0.0)], []
    foot = box[0][3]
    for b in box[1:]:
        mids.append(snap(foot + FOLD_GAP / 2))
        dy = snap_up(foot + FOLD_GAP - b[1], G)
        moves.append((snap_up(left - b[0], G), dy))
        foot = b[3] + dy
    edits = []
    for i, (_h, (a, b), pts, _ink, _sym) in enumerate(items):
        if i not in ends:
            edits.append((a, b, _shift_form(sheet.text[a:b], *moves[row_of[i]])))
    # one wire may be cut twice, so its parts are written per cut, not per wire
    for w in ends:
        a, b = items[w][1]
        p, q = min(items[w][2]), max(items[w][2])
        here = [r for r, (_x, i) in enumerate(took) if i == w]
        path = [(p[0] + moves[here[0]][0], p[1] + moves[here[0]][1])]
        for r in here:
            # every second return is a step further out: in one column, two
            # nets' wires end to end read as one wire
            tail = FOLD_TAIL + r % 2 * FOLD_STEP
            right = snap_up(max(box[r][2], took[r][0]) + moves[r][0] + tail, G)
            back = left - tail
            path += [(right, p[1] + moves[r][1]), (right, mids[r]), (back, mids[r]),
                     (back, p[1] + moves[r + 1][1])]
        path.append((q[0] + moves[here[-1] + 1][0], q[1] + moves[here[-1] + 1][1]))
        runs = [f'(wire (pts (xy {fmt(s[0])} {fmt(s[1])}) (xy {fmt(e[0])} {fmt(e[1])})) '
                f'(stroke (width 0) (type default)) (uuid "{uuid.uuid4()}"))'
                for s, e in zip(path, path[1:]) if cell(s) != cell(e)]
        edits.append((a, b, "\n\t".join(runs)))
    text = sheet.text
    for a, b, form in sorted(edits, reverse=True):
        text = text[:a] + form + text[b:]
    wide = max(b[2] - b[0] for b in box) + FOLD_ENDS
    return text, wide, foot - box[0][1]


def _fold_wide(path: Path, top: Path, before) -> str | None:
    """On the site's copy, a drawing wider than an A0 is folded into rows, on
    the smallest paper that holds them: hv-ballast's 105 resistors in a line
    made a page 1.7 m wide and 0.1 m tall, with words too small to read. It is
    cut only where one level wire is all that joins the two sides
    (_fold_cuts), so the pieces move whole. Undone if the netlist moves or any
    schem_lint count rises. Returns the paper, or None."""
    if _paper_name(path) != "User":
        return None
    import schem_lint as lint     # it imports this module: here, not at the top
    import schlib
    got = _sheet_items(path)
    if got is None:
        return None
    sheet, items = got
    boxes = _fold_boxes(path, sheet, items)
    cuts = _fold_cuts(items, boxes)
    lo, hi = min(b[0] for b in boxes), max(b[2] for b in boxes)
    was, tried = None, []
    for _name, w, h in schlib.PAPERS:
        for area in (schlib._usable(w, h), schlib._beside(w, h)):
            wide = area[2] - area[0] - 2 * schlib.FIT_MARGIN
            took = _fold_rows(cuts, lo, hi, wide - FOLD_ENDS)
            if not took or took in tried:
                continue
            text, dw, dh = _folded(sheet, items, boxes, took)
            if dw > wide or dh > area[3] - area[1] - 2 * schlib.FIT_MARGIN:
                continue
            tried.append(took)
            was = was or _measure(lint, path, _cli())
            path.write_text(text, encoding="utf-8")
            _fit(path)
            up = [k for k, v in _measure(lint, path, _cli()).items()
                  if isinstance(v, int) and k != "words" and v > was.get(k, 0)]
            if not up and _paper_name(path) != "User" \
                    and not diff_netlists(before, netlist(top)):
                return _paper_name(path)
            path.write_text(sheet.text, encoding="utf-8")
            print(f"{path.name}: fold refused: {up or 'netlist or paper'}", file=sys.stderr)
    return None


GAP_KEEP = 8          # cells of an empty column or row kept between groups


def _gap_shifts(groups, axis: int, keep: int = GAP_KEEP) -> list:
    """Per group, the cells it slides back along AXIS (0 x, 1 y) so that no
    empty band across the whole sheet is wider than KEEP: a band no group
    reaches into is crossed by no wire, so everything past it moves as one.
    pd-trigger's site copy kept three such columns, 40, 21 and 19 mm wide,
    and the ninth review read its blocks as islands on an empty page."""
    spans = sorted((min(c[axis] for c in cells), max(c[axis] for c in cells), i)
                   for i, (_s, cells) in enumerate(groups) if cells)
    out = [0] * len(groups)
    shift, reach = 0, None
    for lo, hi, i in spans:
        if reach is not None and lo - reach - 1 > keep:
            shift += lo - reach - 1 - keep
        out[i] = shift
        reach = hi if reach is None else max(reach, hi)
    return out


def _close_gaps(path: Path, top: Path, before) -> list:
    """On the site's copy of a drawn sheet, close the empty columns and rows
    wider than GAP_KEEP that run across the whole drawing (_gap_shifts) and
    fit it again, which may take a smaller paper. Groups move whole, by
    whole grid steps; undone if the netlist moves or any schem_lint count
    rises but the word count, which the smaller page's frame changes by its
    own border letters: one letter more kept hv-inverter 276 mm too wide.
    Returns the axes closed, "x" and/or "y"."""
    import schem_lint as lint     # it imports this module: here, not at the top
    text = path.read_text(encoding="utf-8")
    groups = _wired_groups(path)
    if not groups or len(groups) < 2:
        return []
    was = None
    for axes in (("x", "y"), ("x",), ("y",)):
        dx = _gap_shifts(groups, 0) if "x" in axes else [0] * len(groups)
        dy = _gap_shifts(groups, 1) if "y" in axes else [0] * len(groups)
        if not any(dx) and not any(dy):
            continue
        new = text
        for a, b, d in sorted(((a, b, (dx[i], dy[i])) for i, (spans, _c) in enumerate(groups)
                               for a, b in spans if dx[i] or dy[i]), reverse=True):
            new = new[:a] + _shift_form(new[a:b], -d[0] * G, -d[1] * G) + new[b:]
        if was is None:
            was = _measure(lint, path, _cli())
        path.write_text(new, encoding="utf-8")
        _fit(path)
        if not diff_netlists(before, netlist(top)):
            up = [k for k, v in _measure(lint, path, _cli()).items()
                  if isinstance(v, int) and k != "words" and v > was[k]]
            if not up:
                return [a for a in axes if any(dx if a == "x" else dy)]
        path.write_text(text, encoding="utf-8")
    return []


GATHER_ROOM = 12      # cells past its partner's box a gathered group may land
GATHER_GAIN = 0.5     # a move must at least halve its ties' length
GATHER_SHARE = 0.1    # groups over this share of the sheet's ink stay put
GATHER_LONE = 0.25    # unless under this share and tied to one group by
GATHER_TIES = 3       # this many names: pd-trigger's CH224K, alone at the
                      # page's edge, tied to its CFG switch by three labels
GATHER_FAN = 4        # a name on this many groups is a rail: a group goes to
                      # a partner by its other names first (pd-trigger's
                      # VIND sent D5 to R2's corner, FB_K takes it to Q1)
GATHER_LEAD = 0.5     # the biggest group under this share that is tied to
GATHER_LEAD_TIES = 2  # a connector's group by this many names goes to it
                      # first: CH224K's CC1/CC2 ran a page from the USB-C jack


def _gather_plan(groups, pad: int = 2, anchors=()):
    """Where each small label-tied group goes so it sits by the group it is
    tied to: GROUPS is [(key, ink cells, [(name, cell) of its labels])];
    returns [(key, (dx, dy) in cells)]. A group under GATHER_SHARE of the ink,
    tied by a name to others, moves next to the one it shares most names
    with (the smaller on a tie, so a chain gathers before it joins the main
    group), to the clear spot nearest its partner labels; the two are one
    group from then on. pd-trigger's HV divider sat as islands at three
    corners: D2 (ZBIAS) gathers to R6/R7, and they to Q1 (HV_B). ANCHORS
    are the keys of groups holding a connector: before the rest, the biggest
    group that holds none, under GATHER_LEAD of the ink and tied to one by
    GATHER_LEAD_TIES names, goes to it, anywhere on the sheet the ties are
    halved. A name on GATHER_FAN groups or more is a rail: the partner
    is the one sharing most other names, then most names."""
    total = sum(len(g[1]) for g in groups) or 1
    fan = defaultdict(int)
    for g in groups:
        for n in {n for n, _ in g[2]}:
            fan[n] += 1
    rail = {n for n, k in fan.items() if k >= GATHER_FAN}
    cl = {i: {"keys": [g[0]], "cells": set(g[1]), "labels": list(g[2])}
          for i, g in enumerate(groups)}
    shift = {g[0]: (0, 0) for g in groups}
    allc = set().union(*(c["cells"] for c in cl.values())) if cl else set()
    if not allc:
        return []
    bx0, by0 = min(c[0] for c in allc), min(c[1] for c in allc)
    bx1, by1 = max(c[0] for c in allc), max(c[1] for c in allc)

    def names(c):
        return {n for n, _ in c["labels"]}

    def ties(a, b, d=(0, 0)):
        cost = 0
        for n, (x, y) in a["labels"]:
            far = [abs(x + d[0] - u) + abs(y + d[1] - v) for m, (u, v) in b["labels"] if m == n]
            if far:
                cost += min(far)
        return cost

    anchors = set(anchors)

    def anchored(c):
        return bool(anchors & set(c["keys"]))

    # first, before chains gather onto it: the biggest group that holds no
    # connector and is tied to one by GATHER_LEAD_TIES names goes to it
    lead = None
    leads = sorted(((len(c["cells"]), i) for i, c in cl.items()
                    if not anchored(c) and len(c["cells"]) <= total * GATHER_LEAD),
                   reverse=True)
    for _n, i in leads:
        tied = [(len(names(cl[i]) & names(c)), -len(c["cells"]), j)
                for j, c in cl.items() if j != i and anchored(c)]
        if tied and max(tied)[0] >= GATHER_LEAD_TIES:
            lead = (i, max(tied)[2])
            break

    for _round in range(len(groups) + 1):
        biggest = max(cl, key=lambda k: len(cl[k]["cells"]))
        if _round:
            # a lead move may take the drawing past where it was
            allc = set().union(*(c["cells"] for c in cl.values()))
            bx0, by0 = min(c[0] for c in allc), min(c[1] for c in allc)
            bx1, by1 = max(c[0] for c in allc), max(c[1] for c in allc)
        moved = False
        order = sorted(cl, key=lambda k: (len(cl[k]["cells"]), k))
        if lead is not None:
            # the lead's own small partners join it first, so it goes to
            # the connector whole: SW1 and its CFG resistors with CH224K
            def partner(k):
                shared = [(len(names(cl[k]) & names(cl[j])), -len(cl[j]["cells"]), j)
                          for j in cl if j != k and names(cl[k]) & names(cl[j])]
                return max(shared)[2] if shared else None
            order = [k for k in order if k != lead[0] and not anchored(cl[k])
                     and len(cl[k]["cells"]) <= total * GATHER_LONE
                     and partner(k) == lead[0]] + [lead[0]]
        for i in order:
            a = cl[i]
            if lead is not None and i == lead[0]:
                j = lead[1]
            elif lead is not None:
                j = lead[0]
            else:
                if i == biggest or len(a["cells"]) > total * GATHER_LONE:
                    continue
                # a group tied by rail names alone (pd-trigger's C5 on VDD)
                # goes to the biggest group on the rail, where the part it
                # serves is, not to a lone flag that shares the name
                only_rail = not names(a) - rail
                shared = [(len(names(a) & names(cl[j]) - rail), len(names(a) & names(cl[j])),
                           len(cl[j]["cells"]) if only_rail else -len(cl[j]["cells"]), j)
                          for j in cl if j != i and names(a) & names(cl[j])]
                if not shared:
                    continue
                if len(a["cells"]) > total * GATHER_SHARE and max(shared)[1] < GATHER_TIES:
                    continue
                j = max(shared)[3]
            b = cl[j]
            now = ties(a, b)
            if now == 0:
                continue
            taken = set()
            for k, c in cl.items():
                if k == i:
                    continue
                for x, y in c["cells"]:
                    for ex in range(-pad, pad + 1):
                        for ey in range(-pad, pad + 1):
                            taken.add((x + ex, y + ey))
            ax0, ay0 = min(c[0] for c in a["cells"]), min(c[1] for c in a["cells"])
            ax1, ay1 = max(c[0] for c in a["cells"]), max(c[1] for c in a["cells"])
            tx0 = min(c[0] for c in b["cells"]) - GATHER_ROOM - (ax1 - ax0)
            ty0 = min(c[1] for c in b["cells"]) - GATHER_ROOM - (ay1 - ay0)
            tx1 = max(c[0] for c in b["cells"]) + GATHER_ROOM
            ty1 = max(c[1] for c in b["cells"]) + GATHER_ROOM
            lo, hi = (bx0, by0), (bx1 - (ax1 - ax0), by1 - (ay1 - ay0))
            if lead is not None and i == lead[0]:
                # a big group finds no room by a connector's box: anywhere
                # on the sheet or past its edge by its own size (the fit
                # after takes the paper in), the ties' cost picks the spot
                lo = (bx0 - (ax1 - ax0), by0 - (ay1 - ay0))
                hi = (bx1, by1)
                tx0, ty0, tx1, ty1 = lo[0], lo[1], hi[0], hi[1]
            best = None
            for sx in range(max(tx0, lo[0]), min(tx1, hi[0]) + 1):
                for sy in range(max(ty0, lo[1]), min(ty1, hi[1]) + 1):
                    d = (sx - ax0, sy - ay0)
                    cost = ties(a, b, d)
                    if cost > now * GATHER_GAIN or (best and cost > best[0]):
                        continue
                    key = (cost, abs(d[0]) + abs(d[1]))
                    if best and key >= best[:2]:
                        continue
                    if any((x + d[0], y + d[1]) in taken for x, y in a["cells"]):
                        continue
                    best = (cost, abs(d[0]) + abs(d[1]), d)
            if best is None:
                continue
            if lead is not None and i == lead[0]:
                lead = None
            d = best[2]
            for k in a["keys"]:
                shift[k] = (shift[k][0] + d[0], shift[k][1] + d[1])
            b["keys"] += a["keys"]
            b["cells"] |= {(x + d[0], y + d[1]) for x, y in a["cells"]}
            # a name both share is tied now and drops, but a rail's stays:
            # it ties the joined group to the rest (C5 to CH224K's VDD)
            b["labels"] = [(n, c) for n, c in b["labels"] if n not in names(a) or n in rail] + \
                [(n, (x + d[0], y + d[1])) for n, (x, y) in a["labels"]
                 if n not in names(b) or n in rail]
            del cl[i]
            moved = True
            break
        if lead is not None and not moved:
            lead = None
            continue
        if not moved:
            break
    return [(k, d) for k, d in shift.items() if d != (0, 0)]


def _gather_islands(path: Path, top: Path, before) -> int:
    """On the site's copy of a redrawn sheet, the small groups tied to
    another only by a local label move beside it (see _gather_plan), so
    the label loop pass after has short runs to draw. Undone if the
    netlist moves or any schem_lint count rises. Returns groups moved."""
    import schem_lint as lint     # it imports this module: here, not at the top
    text = path.read_text(encoding="utf-8")
    groups = _wired_groups(path)
    if not groups:
        return 0
    lab = re.compile(r'\(label "((?:[^"\\]|\\.)*)" \(at (-?[\d.]+) (-?[\d.]+)')
    spec = []
    anchors = set()
    for k, (spans, cells) in enumerate(groups):
        labels = []
        for a, b in spans:
            ref = re.search(r'\(property "Reference" "([^"]*)"', text[a:b])
            if ref and text[a:b].startswith("(symbol") and _CONNECTOR.match(ref.group(1)):
                anchors.add(k)
            m = lab.match(text[a:b])
            if m and not ((_GND.search(m.group(1)) or _RAIL.search(m.group(1)))
                          and not _NOT_RAIL.search(m.group(1))):
                labels.append((m.group(1), cell((float(m.group(2)), float(m.group(3))))))
        spec.append((k, cells, labels))
    plan = _gather_plan(spec, anchors=anchors)
    if not plan:
        return 0
    # each move is kept only if the sheet still checks: one whose name
    # lands on another's text is dropped and the rest go on without it.
    # A power mark left off its wire by a move is _settle_wired_text's to
    # seat, late on: core's mcu lost its fifth group (and the UART_DTR
    # run it made short, one detour) to a stray the settle then cleared.
    # If the moves that lets through fail together (pd-trigger: the fit
    # after them puts a name on another), they go again, strays counted
    was = _measure(lint, path, _cli())

    def worse(skip) -> bool:
        return bool(diff_netlists(before, netlist(top))) or any(
            v > was[n] for n, v in _measure(lint, path, _cli()).items()
            if isinstance(v, int) and n not in skip)

    for skip in ({"mark_stray"}, set()):
        kept = 0
        for k, d in plan:
            cur = path.read_text(encoding="utf-8")
            spans = sorted(groups[k][0], reverse=True)
            # the spans index the text as it came, and a shift changes the
            # numbers' length: each form (it holds its uuid) is found again
            new = cur
            for a, b in spans:
                form = text[a:b]
                at = new.find(form)
                if at < 0:
                    new = None
                    break
                new = new[:at] + _shift_form(form, d[0] * G, d[1] * G) + new[at + len(form):]
            if new is None:
                continue
            path.write_text(new, encoding="utf-8")
            if worse(skip):
                path.write_text(cur, encoding="utf-8")
                continue
            kept += 1
        if not kept:
            return 0
        _fit(path)
        if not worse(skip):
            return kept
        path.write_text(text, encoding="utf-8")
    return 0



FLOW_GAP = 7        # clear cells between two groups on a row
FLOW_DROP = 6       # and between two rows
FLOW_PAD = 3        # and round a flag or note set in the space left
FLOW_SIDE = 2       # names besides the supply and ground a top-row group may hold
FLOW_BIG = 0.25     # a group over this share of the ink is no top-row group
FLOW_MOST = 24      # groups with parts on a sheet this lays out at most
FLOW_ALL = 6        # rows below are tried in every order up to this many groups
_FLOW_IN = re.compile(r"USB(?!.?A\b)|TYPE.?C|DC-?00\d|JACK.*DC|BARREL|\bV?IN\b|VIN|CELLS|BATT?\b|LIPO|POE", re.I)


def _flow_plan(groups, trunk: str, first, areas):
    """Where each group goes so the supply reads left to right. GROUPS is
    {key: {"cells", "names": [(name, cell)], "parts": bool, "conn": bool}},
    names being labels and supply symbols, ground left out; FIRST is the
    group of the connector the supply TRUNK comes in by; AREAS the (w, h) in
    cells the drawing may take, smallest first. The top row is FIRST, then
    the small groups on TRUNK (those that only hang on it, then those that
    make another net of it), then the connectors it leaves by. The rest go in
    rows below, in the order that keeps the runs between equal names short.
    Flags and notes go in the space left, by a mark of their name. Returns
    {key: (dx, dy) in cells}, or None when there is no such row or no area
    holds it."""
    box = {}
    for k, g in groups.items():
        xs, ys = [c[0] for c in g["cells"]], [c[1] for c in g["cells"]]
        box[k] = (min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
    ink = sum(len(g["cells"]) for g in groups.values())
    parts = [k for k, g in groups.items() if g["parts"]]
    if len(parts) > FLOW_MOST:
        return None

    def side(k):
        return {n for n, _ in groups[k]["names"]} - {trunk}

    on = [k for k in parts if k != first and trunk in {n for n, _ in groups[k]["names"]}
          and len(side(k)) <= FLOW_SIDE and len(groups[k]["cells"]) <= FLOW_BIG * ink]
    outs = [k for k in on if groups[k]["conn"] and not side(k)]
    if len(on) < 2:
        return None
    top = [first] + sorted((k for k in on if k not in outs), key=lambda k: (len(side(k)), box[k][0], k)) \
        + sorted(outs, key=lambda k: (box[k][0], k))
    below = [k for k in parts if k not in top]
    fan = defaultdict(int)
    for k in parts:
        for n in side(k):
            fan[n] += 1

    def rows(order, wide):
        """Top-left corners of the top row and ORDER's rows, or None."""
        at, x, y, tall = {}, 0, 0, 0
        for k in top:
            at[k] = (x, 0)
            x += box[k][2] + FLOW_GAP
            tall = max(tall, box[k][3])
        if x - FLOW_GAP > wide:
            return None
        x, y, tall = 0, tall + FLOW_DROP, 0
        for k in order:
            w, h = box[k][2:]
            if w > wide:
                return None
            if x and x + w > wide:
                x, y, tall = 0, y + tall + FLOW_DROP, 0
            at[k] = (x, y)
            x += w + FLOW_GAP
            tall = max(tall, h)
        return at, y + tall

    def cost(at, high):
        spots = defaultdict(list)
        for k, (x, y) in at.items():
            by = defaultdict(list)
            for n, c in groups[k]["names"]:
                if n != trunk:
                    by[n].append((c[0] - box[k][0] + x, c[1] - box[k][1] + y))
            for n, cs in by.items():
                spots[n].append(cs)
        total = float(high)
        for n, gs in spots.items():
            joined, left, run = list(gs[0]), gs[1:], 0
            while left:
                far, i = min((min(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a in joined for b in g), i)
                             for i, g in enumerate(left))
                run += far
                joined += left.pop(i)
            total += run * (0.5 if fan[n] >= GATHER_FAN else 1.0)
        return total

    def best_order(wide):
        def score(order):
            got = rows(order, wide)
            return (cost(*got), got) if got else (float("inf"), None)
        if len(below) <= FLOW_ALL:
            return min((score(o) for o in itertools.permutations(below)), key=lambda t: t[0])[1]
        # more than that: start by size, then move one group at a time while it helps
        order = sorted(below, key=lambda k: (-len(groups[k]["cells"]), k))
        now = score(order)
        for _ in range(len(below)):
            tries = []
            for i in range(len(order)):
                rest = order[:i] + order[i + 1:]
                for j in range(len(order)):
                    if j != i:
                        o = rest[:j] + [order[i]] + rest[j:]
                        tries.append((score(o), o))
            s, o = min(tries, key=lambda t: t[0][0])
            if s[0] >= now[0]:
                break
            now, order = s, o
        return now[1]

    for wide, tall in areas:
        got = best_order(wide)
        if got is None or got[1] > tall:
            continue
        at = dict(got[0])
        taken = set()

        def lay(k):
            dx, dy = at[k][0] - box[k][0], at[k][1] - box[k][1]
            for x, y in groups[k]["cells"]:
                for ex in range(-FLOW_PAD, FLOW_PAD + 1):
                    for ey in range(-FLOW_PAD, FLOW_PAD + 1):
                        taken.add((x + dx + ex, y + dy + ey))

        for k in at:
            lay(k)
        for k in sorted((k for k in groups if k not in at), key=lambda k: (-len(groups[k]["cells"]), k)):
            mine = groups[k]["names"]
            marks = [(c[0] - box[j][0] + at[j][0], c[1] - box[j][1] + at[j][1], m)
                     for j in at for n, c in groups[j]["names"] for m, _ in mine if m == n]
            goals = [(x, y) for x, y, _ in marks] or [(0, tall)]    # a note goes to the foot
            w, h = box[k][2:]
            spot = None
            for x in range(0, wide - w + 1):
                for y in range(0, tall - h + 1):
                    far = min(abs(x + w // 2 - gx) + abs(y + h // 2 - gy) for gx, gy in goals)
                    if spot and (far, y, x) >= spot[:3]:
                        continue
                    if any((cx - box[k][0] + x, cy - box[k][1] + y) in taken for cx, cy in groups[k]["cells"]):
                        continue
                    spot = (far, y, x)
            if spot is None:
                break
            at[k] = (spot[2], spot[1])
            lay(k)
        else:
            return {k: (at[k][0] - box[k][0], at[k][1] - box[k][1]) for k in groups}
    return None


def _flow_rows(path: Path, top: Path, before) -> tuple[str, str] | None:
    """On the site's copy of a redrawn sheet that a supply comes in on by a
    connector, the groups are laid out again so it reads left to right (see
    _flow_plan). pd-trigger's USB connector sat mid-page, its output
    terminal left of it and the fuse on the far side: three cold readers
    rated it 3 for a power path that runs backwards. Undone if the netlist
    moves, any schem_lint count rises or the paper grows. Returns (the supply
    laid out, the paper it fits), or None."""
    import schlib
    import schem_lint as lint     # it imports this module: here, not at the top
    text = path.read_text(encoding="utf-8")
    drawn = _wired_groups(path)
    bb = schlib.drawn_bounds(path)
    if not drawn or bb is None:
        return None
    lab = re.compile(r'\((?:label|global_label|hierarchical_label) "((?:[^"\\]|\\.)*)"[^(]*(?:\(shape \w+\)\s*)?\(at (-?[\d.]+) (-?[\d.]+)')
    pw = re.compile(r'\(symbol\s*\(lib_id "power:[^"]*"\)\s*\(at (-?[\d.]+) (-?[\d.]+)')
    groups, ways_in = {}, []
    for k, (spans, cells) in enumerate(drawn):
        g = groups[k] = {"cells": cells, "names": [], "parts": False, "conn": False}
        for a, b in spans:
            form = text[a:b]
            val = re.search(r'\(property "Value" "([^"]*)"', form)
            m = lab.match(form)
            if m:
                name, at = m.group(1), m.groups()[1:]
            elif (m := pw.match(form)):
                if val is None or val.group(1) == "PWR_FLAG":
                    continue
                name, at = val.group(1), m.groups()
            else:
                ref = re.search(r'\(property "Reference" "([^"]*)"', form)
                if form.startswith("(symbol") and ref:
                    g["parts"] = True
                    if _CONNECTOR.match(ref.group(1)):
                        g["conn"] = True
                        lib = re.search(r'\(lib_id "([^"]*)"', form)
                        if _FLOW_IN.search((val.group(1) if val else "") + " " + (lib.group(1) if lib else "")):
                            ways_in.append(k)
                continue
            if not _GND.search(name):
                g["names"].append((name, cell((float(at[0]), float(at[1])))))
    if len(set(ways_in)) != 1:
        return None      # none, or no telling which
    first = ways_in[0]
    fan = defaultdict(int)
    for g in groups.values():
        for n in {n for n, _ in g["names"]}:
            fan[n] += 1
    rails = [(fan[n], n) for n in {n for n, _ in groups[first]["names"]}
             if _RAIL.search(n) and not _NOT_RAIL.search(n) and fan[n] > 1]
    if not rails:
        return None
    trunk = max(rails)[1]
    # the papers up to the one the drawing needs now, each above its title block
    dw, dh = (bb[2] - bb[0] + 2 * schlib.FIT_MARGIN, bb[3] - bb[1] + 2 * schlib.FIT_MARGIN)
    areas = []
    for _n, w, h in schlib.PAPERS:
        u = schlib._usable(w, h)
        areas.append((int((u[2] - u[0] - 2 * schlib.FIT_MARGIN) / G) - 1,
                      int((u[3] - u[1] - 2 * schlib.FIT_MARGIN) / G) - 1))
        if schlib._area_for(w, h, dw, dh):
            break
    plan = _flow_plan(groups, trunk, first, areas)
    if plan is None:
        return None
    was = _measure(lint, path, _cli())
    new = text
    for a, b in sorted((sp for spans, _c in drawn for sp in spans), reverse=True):
        k = next(k for k, (spans, _c) in enumerate(drawn) if (a, b) in spans)
        new = new[:a] + _shift_form(text[a:b], plan[k][0] * G, plan[k][1] * G) + new[b:]
    path.write_text(new, encoding="utf-8")
    _fit(path)
    if diff_netlists(before, netlist(top)) or any(
            v > was[n] for n, v in _measure(lint, path, _cli()).items() if isinstance(v, int)):
        path.write_text(text, encoding="utf-8")
        return None
    size = re.search(r'\(paper "([^"]*)"', path.read_text(encoding="utf-8"))
    return trunk, size.group(1) if size else ""


LIFT_ROOM = 16     # cells round a same-net mark a lifted group may land in
LIFT_PAD = 2       # cells kept clear round other groups' ink
LIFT_TRIES = 3     # spots checked per group (a lint run each)


def _lift_feet(path: Path, top: Path, before) -> int:
    """On the site's copy of a redrawn sheet, a small group tied to the rest
    only by supply marks (no net name) moves beside a mark of its own supply
    in another group: pd-trigger's output terminal J2 and its PWR_FLAGs sat
    at the page's foot, 80 mm under D1's VBUS, the right third empty. A
    supply other than ground leads; a ground-only group goes to its nearest
    ground. The group moves whole, by whole cells, to the clear spot nearest
    that mark; undone if the netlist moves or any schem_lint count rises.
    Returns groups moved."""
    import schem_lint as lint     # it imports this module: here, not at the top
    groups = _wired_groups(path)
    if not groups or len(groups) < 2:
        return 0
    text = path.read_text(encoding="utf-8")
    total = sum(len(g[1]) for g in groups) or 1
    pw = re.compile(r'\(symbol\s*\(lib_id "power:[^"]*"\)\s*\(at (-?[\d.]+) (-?[\d.]+)')
    marks = []
    for k, (spans, _cells) in enumerate(groups):
        ms, named, parts = [], False, False
        for a, b in spans:
            f = text[a:b]
            lb = re.match(r'\((?:label|global_label|hierarchical_label) "([^"]*)" \(at (-?[\d.]+) (-?[\d.]+)', f)
            if lb:
                named = True
                ms.append((lb.group(1), cell((float(lb.group(2)), float(lb.group(3))))))
            if f.startswith("(symbol") and not re.match(r'\(symbol\s*\(lib_id "power:', f):
                parts = True
            m = pw.match(f)
            v = re.search(r'\(property "Value" "([^"]*)"', f)
            if m and v and v.group(1) != "PWR_FLAG":
                ms.append((v.group(1), cell((float(m.group(1)), float(m.group(2))))))
        marks.append((ms, named and parts))
    # a group named by a label keeps its place unless it holds nothing but
    # supply flags (pd-trigger's VDD PWR_FLAG on a lone label at the foot)
    # and a front end's supply rows stay under its converter, in their order
    # (electrometer's -2V5A row left the +2V5A one and its title behind)
    rows = {s.ref for name, own in _block_titles(Sheet(path)) if _FRONT_ROWS.fullmatch(name)
            for s in own}
    order = sorted((k for k, (ms, named) in enumerate(marks)
                    if ms and not named and len(groups[k][1]) < GATHER_SHARE * total
                    and not any(f'(property "Reference" "{ref}"' in text[a:b]
                                for a, b in groups[k][0] for ref in rows)),
                   key=lambda k: -len(groups[k][1]))
    movers = set(order)   # marks on groups that may move are no target: they chase each other
    ink = {k: set(c) for k, (_s, c) in enumerate(groups)}
    allc = set().union(*ink.values())
    bx0, by0 = min(c[0] for c in allc), min(c[1] for c in allc)
    bx1, by1 = max(c[0] for c in allc), max(c[1] for c in allc)
    was = None
    kept = 0
    for k in order:
        ms = marks[k][0]
        lead = [m for m in ms if not _GND.search(m[0])] or ms
        targets = sorted(((abs(c[0] - mc[0]) + abs(c[1] - mc[1]), mc, c)
                          for name, mc in lead
                          for j, (oms, _n) in enumerate(marks) if j not in movers
                          for oname, c in oms if oname == name))
        if not targets:
            continue
        far0, mc, tc = targets[0]
        taken = set()
        for j, cs in ink.items():
            if j != k:
                for x, y in cs:
                    for ex in range(-LIFT_PAD, LIFT_PAD + 1):
                        for ey in range(-LIFT_PAD, LIFT_PAD + 1):
                            taken.add((x + ex, y + ey))
        spots = []
        for ox in range(-LIFT_ROOM, LIFT_ROOM + 1):
            for oy in range(-LIFT_ROOM, LIFT_ROOM + 1):
                far = abs(ox) + abs(oy)
                if far * 2 > far0:
                    continue
                d = (tc[0] + ox - mc[0], tc[1] + oy - mc[1])
                sh = [(c[0] + d[0], c[1] + d[1]) for c in ink[k]]
                if any(c in taken or not (bx0 <= c[0] <= bx1 and by0 <= c[1] <= by1)
                       for c in sh):
                    continue
                spots.append((far, d))
        spots.sort()
        for _far, d in spots[:LIFT_TRIES]:
            cur = path.read_text(encoding="utf-8")
            new = cur
            for a, b in sorted(groups[k][0], reverse=True):
                form = text[a:b]
                at = new.find(form)
                if at < 0:
                    new = None
                    break
                new = new[:at] + _shift_form(form, d[0] * G, d[1] * G) + new[at + len(form):]
            if new is None:
                break
            if was is None:
                was = _measure(lint, path, _cli())
            path.write_text(new, encoding="utf-8")
            if diff_netlists(before, netlist(top)) or any(
                    v > was[n] for n, v in _measure(lint, path, _cli()).items()
                    if isinstance(v, int)):
                path.write_text(cur, encoding="utf-8")
                continue
            ink[k] = {(c[0] + d[0], c[1] + d[1]) for c in ink[k]}
            kept += 1
            break
    if kept:
        _fit(path)
        if diff_netlists(before, netlist(top)) or any(
                v > was[n] for n, v in _measure(lint, path, _cli()).items()
                if isinstance(v, int)):
            path.write_text(text, encoding="utf-8")
            return 0
    return kept


PULL_FAR = 8        # cells a two-pin part's lone wire runs before it is pulled in
PULL_PARTS = 4      # parts a pulled tail holds at most
PULL_ROOM = 10      # cells round the partner pin a tail may land in
PULL_WIDEN = 2      # times wider the ring looked in when that holds no clear spot
PULL_SPOTS = 40     # clear spots routed per tail, nearest first
PULL_TRIES = 3      # of those, the cheapest runs checked (a lint run each)
PULL_STEPS = 12     # tails pulled on one sheet at most
PULL_CAP = 40       # LOOP_MAX for the run back to the partner
PULL_TEXT = {"text_text", "text_touch", "text_wire", "text_part"}  # counts a text step may clear
PULL_SEATS = 4      # pulls on one sheet whose own marks or names may be re-seated
PULL_SEAT_TRIES = 8  # places tried per mark then (a lint run each; MARK_TRIES costs minutes)


def _pull_cands(path: Path, tried: set, links=()) -> list:
    """The tails _pull_tails may move, nearest win first. A tail is a
    two-pin part (and the parts and supply ties that hang on its far pin
    alone, PULL_PARTS at most) tied to the rest by one pin: by a long wire
    to one other pin only (an LED's resistor drawn across the sheet from
    it), by a signal name that sits on one other piece only (FB_K, D5's
    feedback to Q1), or, for a capacitor, by a supply name that a single
    chip draws (C5 on U1's VDD). Each is a dict: ref, the tie pin's cell,
    its way out, the partner pin's cell and way out, the spans to move and
    the spans to drop. A zero-ohm link in LINKS that carries its own supply
    symbol is also a tail on its output name alone (_seat_supply picks where
    it goes: its partner here is its own pin)."""
    got = _sheet_items(path)
    if got is None:
        return []
    sheet, items = got
    d = _Drawn(sheet)
    pin_cells = [q[0] for q in d.pins]
    piece, names = _parts(d.wires, d.joints, pin_cells, d.labels)
    syms = sheet.syms
    idx = {id(s): i for i, s in enumerate(syms)}
    pins_of = defaultdict(list)
    for i, s in enumerate(syms):
        for q in s.visible_pins():
            pins_of[piece[cell(s.pin_page(q))]].append((i, q))
    hard = set()
    for kind in ("global_label", "hierarchical_label"):
        for lb in sr._kids(sheet.root, kind):
            c = cell(sr._nums(sr._kid(lb, "at")))
            if c in piece:
                hard.add(piece[c])
    nc = {cell(sr._nums(sr._kid(x, "at"))) for x in sr._kids(sheet.root, "no_connect")}
    net_of = {}
    for n in sheet.nets:
        for s, q in n.pins:
            net_of[piece[cell(s.pin_page(q))]] = n
        for s in n.power:
            for q in s.visible_pins():
                net_of[piece[cell(s.pin_page(q))]] = n
    on_name = defaultdict(set)
    for p, ns in names.items():
        for n in ns:
            on_name[n].add(p)
    for p, ps in pins_of.items():
        for i, _q in ps:
            if syms[i].is_power and not syms[i].is_flag:
                on_name[syms[i].value].add(p)

    def tie_names(p):
        return set(names.get(p, ())) | {syms[i].value for i, _q in pins_of[p]
                                        if syms[i].is_power}

    def tail(si, o, tp, partner):
        """The parts and pieces hanging on SI's pin O, or None."""
        cl, power, seen = {si}, set(), set()
        stack = [piece[cell(syms[si].pin_page(o))]]
        while stack:
            p = stack.pop()
            if p in seen:
                continue
            if p == tp or p in hard:
                return None
            seen.add(p)
            for j, q in pins_of[p]:
                if j in cl or j in power:
                    continue
                sj = syms[j]
                if sj.is_power:
                    power.add(j)
                    continue
                vis = sj.visible_pins()
                if len(vis) != 2 or j == partner:
                    return None
                cl.add(j)
                if len(cl) > PULL_PARTS:
                    return None
                other = vis[1] if vis[0] is q else vis[0]
                stack.append(piece[cell(sj.pin_page(other))])
        return cl, power, seen

    seg_items = []                     # (cell a, cell b, item index) of each wire
    for k, (head, _span, pts, _ink, _s) in enumerate(items):
        if head == "wire" and pts and len(pts) >= 2:
            for a, b in zip(pts, pts[1:]):
                seg_items.append((cell(a), cell(b), k))
    ends_at, through = defaultdict(list), defaultdict(int)
    for n_, (a, b, _k) in enumerate(seg_items):
        ends_at[a].append(n_)
        ends_at[b].append(n_)
        for c in _run_cells(a, b)[1:-1]:
            through[c] += 1
    stop_cells = {cell(j) for j in d.joints} | {cell(at) for _n, at in d.labels}
    pin_count = defaultdict(int)
    for c in pin_cells:
        pin_count[c] += 1

    def spur(tc):
        """The bare run of wire from the pin at TC to where it first meets
        more of its net: (the cell it meets, its way out of there, the cells
        walked, the wire items) or None if the run carries anything (a name,
        a junction, a crossing on it) on the way."""
        if len(ends_at[tc]) != 1 or through[tc] or pin_count[tc] != 1:
            return None
        cur, came, walked, ks = tc, None, [tc], set()
        for _i in range(200):
            nxt = [n_ for n_ in ends_at[cur] if n_ != came]
            if cur != tc and (len(nxt) != 1 or pin_count[cur] or through[cur]
                              or cur in stop_cells):
                a, b, _k = seg_items[came]
                prev = b if a == cur else a
                way = (int(math.copysign(1, prev[0] - cur[0])) if prev[0] != cur[0] else 0,
                       int(math.copysign(1, prev[1] - cur[1])) if prev[1] != cur[1] else 0)
                return cur, way, walked, ks
            if not nxt:
                return None
            came = nxt[0]
            a, b, k = seg_items[came]
            ks.add(k)
            nc = b if a == cur else a
            walked += _run_cells(cur, nc)[1:]
            if any(c in stop_cells for c in walked[1:-1]):
                return None
            cur = nc
        return None

    out = []
    for si, s in enumerate(syms):
        vis = s.visible_pins()
        if s.is_power or len(vis) != 2 or _CONNECTOR.match(s.ref):
            continue
        for t, o in ((vis[0], vis[1]), (vis[1], vis[0])):
            if (s.ref, t.num) in tried:
                continue
            tc = cell(s.pin_page(t))
            tp = piece[tc]
            if tp in hard or tc in nc:
                continue
            others = [(j, q) for j, q in pins_of[tp] if j != si]
            real = [(j, q) for j, q in others if not syms[j].is_power]
            partner = None
            drop_label = False
            sp = None
            if len(real) >= 2:
                # a long bare spur off a net of several pins (R8 hung far
                # below HV_OK on a run the repack stretched): pull the tail
                # in beside where the spur meets the rest of the net
                sp = spur(tc)
                if sp is None or len(sp[2]) - 1 < PULL_FAR:
                    continue
                at_c, way, walked, ks = sp
                if at_c == tc or abs(at_c[0] - tc[0]) + abs(at_c[1] - tc[1]) >= len(walked) - 1 \
                        and len(walked) - 1 < 2 * PULL_FAR:
                    continue
                partner = (-1, None, set())
            elif len(real) == 1 and len(others) == 1 and all(
                    on_name[n] == {tp} for n in names.get(tp, ())):
                j, q = real[0]
                qc = cell(syms[j].pin_page(q))
                if abs(qc[0] - tc[0]) + abs(qc[1] - tc[1]) >= PULL_FAR:
                    partner = (j, q, {qc})
            elif not real and s.ref in links and names.get(tp) and (
                    net_of.get(tp) is not None and not net_of[tp].power):
                partner = (-1, None, set())
                drop_label = True
            elif not real:
                ns = tie_names(tp)
                if len(ns) != 1:
                    continue
                name = next(iter(ns))
                n = net_of.get(tp)
                if n is None:
                    continue
                far = on_name[name] - {tp}
                if not n.rail and len(far) == 1:
                    op = next(iter(far))
                    cands = [(j, q) for j, q in pins_of[op] if not syms[j].is_power]
                    if not cands or op in hard:
                        continue
                    j, q = max(cands, key=lambda jq: len(syms[jq[0]].visible_pins()))
                    partner = (j, q, {c for c, p in piece.items() if p == op})
                elif n.rail and not n.ground and s.ref.upper().startswith("C"):
                    chips = {}
                    for sj, q in n.pins:
                        if len(sj.visible_pins()) >= 3 and not _CONNECTOR.match(sj.ref):
                            chips.setdefault(idx[id(sj)], q)
                    if len(chips) != 1:
                        continue
                    j, q = next(iter(chips.items()))
                    op = piece[cell(syms[j].pin_page(q))]
                    if op in hard:
                        continue
                    partner = (j, q, {c for c, p in piece.items() if p == op})
                drop_label = True
            if partner is None:
                continue
            j, q, dst = partner
            got_t = tail(si, o, tp, j)
            if got_t is None:
                continue
            cl, power, seen = got_t
            pcs = cl | power
            cl_cells = {c for c, p in piece.items() if p in seen}
            cl_pins = {cell(syms[k].pin_page(qq)) for k in cl for qq in syms[k].visible_pins()}
            move, drop, relabel = [], [], []
            tie_cells = {c for c, p in piece.items() if p == tp}
            if sp is not None:
                tie_cells = set(sp[2]) - {sp[0]}
            tie_power = {i for i, _q in pins_of[tp] if syms[i].is_power}
            if sp is not None:
                tie_power = set()
            if any(syms[i].is_flag for i in tie_power | pcs):
                continue
            for k, (head, span, pts, _ink, sym) in enumerate(items):
                if head == "symbol":
                    i = idx[id(sym)]
                    if i in pcs:
                        move.append(k)
                    elif i in tie_power:
                        drop.append(k)
                    continue
                if not pts:
                    continue
                c0 = cell(pts[0])
                if head == "wire":
                    if c0 in cl_cells and (sp is None or k not in sp[3]):
                        move.append(k)
                    elif sp is not None:
                        if k in sp[3]:
                            drop.append(k)
                    elif c0 in tie_cells:
                        drop.append(k)
                elif head in ("junction", "label"):
                    if c0 in cl_cells:
                        move.append(k)
                    elif c0 in tie_cells and (head == "junction" or drop_label):
                        drop.append(k)
                    elif c0 in tie_cells:
                        relabel.append(k)
                elif head == "no_connect" and c0 in cl_pins:
                    move.append(k)
            if any(items[k][0] in ("global_label", "hierarchical_label") for k in move):
                continue
            if sp is not None:
                qc, qout, gain = sp[0], sp[1], len(sp[2]) - 1
            elif j < 0:
                qc, qout, gain = tc, s.pin_out(t), 0
            else:
                qc, qout = cell(syms[j].pin_page(q)), syms[j].pin_out(q)
                gain = abs(qc[0] - tc[0]) + abs(qc[1] - tc[1])
            out.append(dict(ref=s.ref, pin=t.num, tc=tc, tout=s.pin_out(t), qc=qc,
                            qout=qout, dst=dst, move=move, drop=drop,
                            relabel=relabel, gain=gain,
                            parts=sorted(syms[k].ref for k in cl),
                            marks=sorted(syms[k].ref for k in power),
                            labels=[m.group(1) for k in move if items[k][0] == "label"
                                    for m in [re.search(r'\(uuid "([^"]+)"\)', sheet.text[
                                        items[k][1][0]:items[k][1][1]])] if m]))
    out.sort(key=lambda c: (-c["gain"], c["ref"]))
    return out


def _pull_clear(mine, other, box, cand) -> list:
    """The clear spots (cost, shift) for a tail whose ink cells are MINE,
    by its partner pin, nearest first, PULL_SPOTS at most: the shifted ink
    misses OTHER and stays in BOX. With no clear spot round a crowded pin
    (pd-trigger's U1 VDD, between SW1, J1 and the VDD flag) the ring looked
    in grows PULL_WIDEN times."""
    bx0, by0, bx1, by1 = box
    tc, qc = cand["tc"], cand["qc"]
    to, qo = cand["tout"], cand["qout"]
    clear = []
    for room in (PULL_ROOM, PULL_ROOM * PULL_WIDEN):
        if clear:
            break
        spots = []
        for x in range(qc[0] - room, qc[0] + room + 1):
            for y in range(qc[1] - room, qc[1] + room + 1):
                d = (x - tc[0], y - tc[1])
                if d == (0, 0):
                    continue
                far = abs(x - qc[0]) + abs(y - qc[1])
                if far >= cand["gain"]:
                    continue
                cost = far
                # the tail sits out from the partner pin, its own pin facing it
                if (x - qc[0]) * qo[0] + (y - qc[1]) * qo[1] <= 0:
                    cost += 6
                if (qc[0] - x) * to[0] + (qc[1] - y) * to[1] <= 0:
                    cost += 6
                spots.append((cost, d))
        spots.sort()
        for cost, d in spots:
            sh = [(c[0] + d[0], c[1] + d[1]) for c in mine]
            if any(c in other or not (bx0 <= c[0] <= bx1 and by0 <= c[1] <= by1) for c in sh):
                continue
            clear.append((cost, d))
            if len(clear) >= PULL_SPOTS:
                break
    return clear


def _pull_texts(path: Path, cand: dict) -> list[str]:
    """The sheet's text with CAND's tail moved to a clear spot by its
    partner pin and wired to it, its old tie gone: the cheapest few runs
    (PULL_TRIES), cheapest first."""
    from types import SimpleNamespace
    got = _sheet_items(path)
    if got is None:
        return []
    sheet, items = got
    text = sheet.text
    move, drop = set(cand["move"]), set(cand["drop"]) | set(cand["relabel"])
    rs = sr.Sheet(path)
    obst = {}
    for dd in rs.symbols:
        ob = rs.body_obstacle(dd)
        if ob is not None and not ob.is_empty:
            obst[(dd["ref"], dd["unit"], round(dd["at"][0], 2), round(dd["at"][1], 2))] = \
                _cells_of(ob.bounds)
    ink_of, block_of = {}, {}
    allc, other = set(), set()
    for k, (head, _span, _pts, ink, s) in enumerate(items):
        cs = set()
        for bx in ink:
            cs |= _cells_of(bx, 0.0)
        ink_of[k] = cs
        allc |= cs
        bl = set()
        if head == "symbol":
            bl |= obst.get((s.ref, s.unit, round(s.at[0], 2), round(s.at[1], 2)), set())
            for bx in ink[1:]:
                bl |= _cells_of(bx)
        elif head in ("label", "global_label", "hierarchical_label", "text"):
            for bx in ink[1:]:
                bl |= _cells_of(bx)
        block_of[k] = bl
        if k in move or k in drop:
            continue
        for x, y in cs:
            for ex in (-1, 0, 1):
                for ey in (-1, 0, 1):
                    other.add((x + ex, y + ey))
    if not allc:
        return []
    bx0, by0 = min(c[0] for c in allc), min(c[1] for c in allc)
    bx1, by1 = max(c[0] for c in allc), max(c[1] for c in allc)
    mine = set().union(*(ink_of[k] for k in move))
    tc, qc = cand["tc"], cand["qc"]
    if "supply" in cand:
        glyph = _cells_of(cand["supply"][1])
        mine |= glyph
        block_of[next(iter(move))] |= glyph
    clear = _pull_clear(mine, other, (bx0, by0, bx1, by1), cand)
    runs = []
    for _cost, d in clear:
        def mv(p, k):
            return (p[0] + d[0] * G, p[1] + d[1] * G) if k in move else p
        wires, joints, pins, blocked = [], [], [], set()
        for k, (head, _span, pts, _ink, s) in enumerate(items):
            if k in drop:
                continue
            if head == "wire":
                wires.append([mv(p, k) for p in pts])
            elif head == "junction":
                joints.append(mv(pts[0], k))
            elif head == "symbol":
                pins += [cell(mv(p, k)) for p in pts]
            bl = block_of[k]
            if k in move:
                bl = {(c[0] + d[0], c[1] + d[1]) for c in bl}
            blocked |= bl
        for x, y in joints:
            blocked |= _cells_of((x - 0.5, y - 0.5, x + 0.5, y + 0.5))
        piece, _n = _parts(wires, joints, pins, [])
        T = (tc[0] + d[0], tc[1] + d[1])
        if T not in piece or qc not in piece:
            continue
        dst = {c for c, p in piece.items() if p == piece[qc]}
        wm, stops, near = _wire_maps(SimpleNamespace(wires=wires, joints=joints),
                                     piece, pins)
        xs = [c[0] for c in dst | {T}]
        ys = [c[1] for c in dst | {T}]
        box = (min(xs) - PULL_ROOM, min(ys) - PULL_ROOM,
               max(xs) + PULL_ROOM, max(ys) + PULL_ROOM)
        run = _loop_route({T}, dst, wm, stops - dst, near, blocked - {T} - dst,
                          {piece[T], piece[qc]}, box, PULL_CAP)
        if run is None:
            continue
        cost = len(run) + LOOP_BEND * (len(_loop_legs(run)) - 1)
        ends = defaultdict(int)
        for pts in wires:
            ends[cell(pts[0])] += 1
            ends[cell(pts[-1])] += 1
        for c in pins:
            ends[c] += 1
        runs.append((cost, d, run, wm, ends))
    runs.sort(key=lambda r: (r[0], r[1]))
    out = []
    for _cost, d, run, wm, ends in runs[:PULL_TRIES]:
        new = text
        for k in sorted(move | drop, key=lambda k: -items[k][1][0]):
            a, b = items[k][1]
            if k in drop:
                new = _cut_span(new, a, b)
            else:
                new = new[:a] + _shift_form(new[a:b], d[0] * G, d[1] * G) + new[b:]
        forms_ = _loop_forms(run, wm, ends, f"{path.name}/pull/{cand['ref']}")
        if "supply" in cand:
            forms_.extend(cand["flag_forms"])
            forms_.append(_shift_form(cand["supply"][0], d[0] * G, d[1] * G))
        # a name the old tie carried goes on the new wire's longest leg
        legs = sorted(_loop_legs(run), key=lambda ab: -(abs(ab[0][0] - ab[1][0])
                                                        + abs(ab[0][1] - ab[1][1])))
        for k in cand["relabel"]:
            a, b = items[k][1]
            la, lb = legs[0]
            if la[1] == lb[1]:
                at, ang = min(la, lb), 0
            else:
                at, ang = max(la, lb, key=lambda c: c[1]), 90
            p_ = pos(at)
            f = re.sub(r"\(at -?[\d.]+ -?[\d.]+(?: -?[\d.]+)?\)",
                       f"(at {fmt(p_[0])} {fmt(p_[1])} {ang})", text[a:b], count=1)
            f = re.sub(r"\(justify [^)]*\)", "(justify left bottom)", f, count=1)
            forms_.append(f)
        m = new.rfind("(sheet_instances")
        at = m if m >= 0 else new.rstrip().rfind(")")
        out.append(new[:at] + "\n\t".join(forms_) + "\n\t" + new[at:])
    return out


def _rail_cluster(users):
    """Rank load pins by neighbours within 30 grid steps, then local spread."""
    def rank(c):
        nearby = [math.dist(c, q) for q in users if math.dist(c, q) <= 30]
        return -len(nearby), sum(nearby), c
    return sorted(users, key=rank)


def _flag_spur(sheet, items, src, cand, tee_dots):
    """Give a crowded supply flag its own short branch at the vacated tee
    instead of leaving it in the bend beside the connector."""
    tee = cand["qc"]
    dx, dy = cand["qout"]
    end = (tee[0] + 5 * dx, tee[1] + 5 * dy)
    for k, (head, (a, b), pts, ink, sym) in enumerate(items):
        if head != "symbol" or sym not in src.flags or len(pts) != 1:
            continue
        old = cell(pts[0])
        if math.dist(old, tee) > 12 or old == tee:
            continue
        dots = [i for i, (h, _, ps, _, _) in enumerate(items)
                if h == "junction" and cell(ps[0]) == old]
        if len(dots) != 1 or sum(h == "wire" and old in map(cell, ps)
                                 for h, _, ps, _, _ in items) != 2:
            continue
        x, y = (end[0] - old[0]) * G, (end[1] - old[1]) * G
        area = set()
        for u, v, w, z in ink:
            area |= _cells_of((u+x, v+y, w+x, z+y))
        run = [(tee[0] + i*dx, tee[1] + i*dy) for i in range(6)]
        if area.intersection(run[:-2]):
            continue
        area.update(run[1:])
        if any(area & _cells_of(box) for i, (_, _, _, boxes, _) in enumerate(items)
               if i not in cand["drop"] and i != k and i not in tee_dots for box in boxes):
            continue
        return [k] + dots, [_shift_form(sheet.text[a:b], x, y)] + _loop_forms(run, set(), {}, sym.ref)
    return None


def _seat_supply(path: Path, top: Path, before) -> list:
    """A zero-ohm link on a long power spur feeding scattered local labels:
    put the link by the loads. Replace only its bare input spur with the
    same power symbol, and the lone output label with a real connection."""
    import schem_lint as lint

    got = _sheet_items(path)
    if not got:
        return []
    sheet, items = got
    links = {s.ref: s for s in sheet.syms if s.ref.startswith("R")
             and s.value.upper() in ("0", "0R", "0Ω") and len(s.visible_pins()) == 2}
    if not links:
        return []
    for cand in _pull_cands(path, set(), set(links)):
        link = links.get(cand["ref"])
        if link and cand["marks"] and cand["gain"] == 0:
            got = _seat_marked_link(path, top, before, sheet, items, link, cand)
            if got:
                return got
            continue
        if not link or cand["parts"] != [link.ref] or cand["marks"] or cand["relabel"]:
            continue
        if sorted(items[k][0] for k in cand["move"]) != ["label", "symbol", "wire"]:
            continue
        if not cand["drop"] or any(items[k][0] != "wire" for k in cand["drop"]):
            continue
        ip, op = sorted(link.visible_pins(), key=lambda p: p.num != cand["pin"])
        src = next((n for n in sheet.nets if (link, ip) in n.pins), None)
        dst = next((n for n in sheet.nets if (link, op) in n.pins), None)
        if not src or not src.power or src.ground or not dst or dst.power or len(dst.locals) != 1:
            continue
        users = {cell(s.pin_page(p)): s.pin_out(p) for s, p in dst.pins if s is not link}
        tc = cell(link.pin_page(op))
        if len(users) < 3 or min(math.dist(tc, q) for q in users) < 24:
            continue
        # Only a simple three-wire tee loses its dot. A fourth leg, pin
        # or crossing there needs the original junction.
        tee = cand["qc"]
        legs = [pts for h, _, pts, _, _ in items if h == "wire" and tee in map(cell, pts)]
        dots = [k for k, (h, _, pts, _, _) in enumerate(items)
                if h == "junction" and cell(pts[0]) == tee]
        if len(legs) != 3 or len(dots) != 1 or any(c == tee for c, *_ in _Drawn(sheet).pins):
            continue
        move = [k for k in cand["move"] if items[k][0] == "symbol"]
        extra, forms_ = _flag_spur(sheet, items, src, cand, dots) or (dots, [])
        drop = cand["drop"] + extra + [k for k in cand["move"] if k not in move]
        base = max([9000] + [int(v) for f in sheet_files(top) for v in
                             re.findall(r'\(property "Reference" "#PWR(\d+)"', f.read_text())])
        dr = Drawing(sheet, base)
        dr.power_clone(src.power[0], link.pin_page(ip), link.pin_out(ip))
        c = dr.clones[0]
        mark = _clone_text(c["proto"], c["ref"], c["at"], c["text"][:2], c["text"][2],
                           path.name, c["n"])
        was = lint.measure(path, _cli())
        for qc in _rail_cluster(users)[:3]:
            trial = dict(cand, tc=tc, tout=link.pin_out(op), qc=qc, qout=users[qc],
                         gain=16, move=move, drop=drop, flag_forms=forms_, supply=(mark, dr.power_boxes[0]))
            for new in _pull_texts(path, trial):
                path.write_text(new, encoding="utf-8")
                if not diff_netlists(before, netlist(top)):
                    _settle_wired_text(path, top, before)
                    _shorten_detours(path, top, before)
                    now = lint.measure(path, _cli())
                    if (all(v <= was[k] for k, v in now.items() if isinstance(v, int))
                            and not diff_netlists(before, netlist(top))):
                        return [link.ref]
                path.write_text(sheet.text, encoding="utf-8")
    return []


def _seat_marked_link(path, top, before, sheet, items, link, cand) -> list:
    """_seat_supply for a link that already has its own supply symbol (the
    power names' gap gives pd-trigger's R14 one, so no spur is left to
    trade): move the link and its symbol together beside its loads, and
    wire its output there in place of its lone label."""
    import schem_lint as lint
    if cand["parts"] != [link.ref] or cand["relabel"] or len(cand["marks"]) != 1:
        return []
    if any(items[k][0] not in ("symbol", "wire") for k in cand["move"]):
        return []
    if sorted(items[k][0] for k in cand["drop"]) not in (["label"], ["label", "wire"]):
        return []
    op = next(p for p in link.visible_pins() if p.num == cand["pin"])
    ip = next(p for p in link.visible_pins() if p is not op)
    src = next((n for n in sheet.nets if (link, ip) in n.pins), None)
    dst = next((n for n in sheet.nets if (link, op) in n.pins), None)
    if not src or not src.power or src.ground or not dst or dst.power or len(dst.locals) != 1:
        return []
    users = {cell(s.pin_page(p)): s.pin_out(p) for s, p in dst.pins if s is not link}
    tc = cand["tc"]
    if len(users) < 3 or min(math.dist(tc, q) for q in users) < 24:
        return []
    was = lint.measure(path, _cli())
    for qc in _rail_cluster(users)[:3]:
        trial = dict(cand, qc=qc, qout=users[qc], gain=16)
        for new in _pull_texts(path, trial):
            path.write_text(new, encoding="utf-8")
            if not diff_netlists(before, netlist(top)):
                _settle_wired_text(path, top, before)
                _shorten_detours(path, top, before)
                now = lint.measure(path, _cli())
                if (all(v <= was[k] for k, v in now.items() if isinstance(v, int))
                        and not diff_netlists(before, netlist(top))):
                    return [link.ref]
            path.write_text(sheet.text, encoding="utf-8")
    return []


def _supply_links(path: Path) -> list:
    """The zero-ohm links _seat_supply looks for, seated or not: a two-pin
    0R from a power net to a net with no symbol, one local label and three
    or more other pins (pd-trigger's R14, VBUS to VIND)."""
    sheet = Sheet(path)
    refs = []
    for s in sheet.syms:
        if not (s.ref.startswith("R") and s.value.upper() in ("0", "0R", "0Ω")
                and len(s.visible_pins()) == 2):
            continue
        nets = [next((n for n in sheet.nets if (s, p) in n.pins), None) for p in s.visible_pins()]
        if None in nets:
            continue
        src = [n for n in nets if n.power and not n.ground]
        dst = [n for n in nets if not n.power and not n.ground and len(n.locals) == 1
               and sum(o is not s for o, _ in n.pins) >= 3]
        if len(src) == 1 and len(dst) == 1:
            refs.append(s.ref)
    return refs


def _link_output_names(path: Path, refs: list) -> dict:
    """The label names on the output nets of the links REFS (_seat_supply's),
    each with the cell of the link's pin on it: a link's net with no power
    symbol is its output."""
    sheet = Sheet(path)
    out: dict = {}
    for n in sheet.nets:
        if n.power or n.ground:
            continue
        at = {cell(s.pin_page(p)) for s, p in n.pins if s.ref in refs}
        if at:
            for name in n.locals:
                out.setdefault(name, set()).update(at)
    return out


TURN_ROOM = 40       # cells each way from the link's pin a turned branch may land
TURN_TRIES = 6       # places tried for it, each a loop pass and two lint runs
TURN_APART = 3       # cells between two places worth trying apart


def _closed_branch(sheet: Sheet, items: list, name: str):
    """The small branches that hang off the net labelled NAME and end in
    ground: [(part, its pin on NAME, item numbers)], a two-pin part, one more
    two-pin part, a ground symbol and what joins them. pd-trigger's R10 and
    LED D3 on VIND."""
    out = []
    pts_at = defaultdict(set)      # cell -> items with a point there
    for i, (head, _sp, pts, _ink, _s) in enumerate(items):
        if head == "wire":
            for a, b in zip(pts, pts[1:]):
                for c in _run_cells(cell(a), cell(b)):
                    pts_at[c].add(i)
        elif head != "text":
            for p in pts:
                pts_at[cell(p)].add(i)
    ends = [set(map(cell, it[2])) for it in items]
    for k, (head, _sp, _pts, _ink, s) in enumerate(items):
        if head != "symbol" or s.is_power or len(s.visible_pins()) != 2:
            continue
        fp = [p for n in sheet.nets if name in n.locals for o, p in n.pins if o is s]
        if len(fp) != 1:
            continue
        far = next(p for p in s.visible_pins() if p is not fp[0])
        got, todo = {k}, [cell(s.pin_page(far))]
        seen = {cell(s.pin_page(fp[0]))}
        while todo:
            c = todo.pop()
            if c in seen:
                continue
            seen.add(c)
            for i in pts_at[c]:
                # a wire passing over C without an end or a point there is a crossing
                if c not in ends[i] and not any(c in ends[j] for j in pts_at[c] if j != i):
                    continue
                if i not in got:
                    got.add(i)
                    todo += ends[i]
                    if items[i][0] == "wire":
                        todo += [x for x, js in pts_at.items() if i in js
                                 and any(x in ends[j] for j in js)]
        syms = [items[i][4] for i in got if items[i][0] == "symbol"]
        marks = [x for x in syms if x.is_power]
        parts = [x for x in syms if not x.is_power]
        if (len(parts) == 2 and all(len(x.visible_pins()) == 2 for x in parts)
                and len(marks) == 1 and sheet.sym_net.get(id(marks[0])) is not None
                and sheet.sym_net[id(marks[0])].ground
                and all(items[i][0] in ("symbol", "wire", "junction", "label") for i in got)):
            out.append((s, fp[0], got))
    return out


def _flip_form(sheet: Sheet, rs, item, s2: float, dy: float):
    """One item's text with the page flipped left-right about S2 / 2 and moved
    down DY, and the ink it then covers. An upright part and a ground mark
    slide across as they are; a level part turns half round, so nothing is
    ever drawn mirrored. None for a part drawn neither way."""
    head, (a, b), pts, ink, s = item
    form = sheet.text[a:b]
    if head != "symbol":
        form = _POINT.sub(lambda m: f"({m.group(1)} {fmt(s2 - float(m.group(2)))} "
                                    f"{fmt(float(m.group(3)) + dy)}", form)
        boxes = [(s2 - x1, y0 + dy, s2 - x0, y1 + dy) for x0, y0, x1, y1 in ink]
        if head == "label":
            ang = _AT.search(form)
            turn = int(float(ang.group(3) or 0)) % 360 if ang else 0
            form = _turn_label(form, (180 - turn) % 360) if turn in (0, 180) else form
        return form, boxes
    out = [s.pin_out(p) for p in s.visible_pins()]
    # by its pins, not its origin: D3's lie a cell off the LED symbol's centre
    if all(o[0] == 0 for o in out) and all(abs(p[0] - pts[0][0]) < 0.01 for p in pts):
        dx = s2 - 2 * pts[0][0]
        return (_shift_form(form, dx, dy),
                [(x0 + dx, y0 + dy, x1 + dx, y1 + dy) for x0, y0, x1, y1 in ink])
    if s.is_power or any(o[1] for o in out) or any(abs(p[1] - pts[0][1]) > 0.01 for p in pts):
        return None
    at = (s2 - s.at[0], 2 * pts[0][1] - s.at[1] + dy, (s.at[2] + 180) % 360)
    form = _shift_form(form, at[0] - s.at[0], at[1] - s.at[1])
    cut = form.find("(property")
    form = _AT.sub(f"(at {fmt(at[0])} {fmt(at[1])} {fmt(at[2])})", form[:cut], count=1) + form[cut:]
    boxes = [s.body_box(at)]
    d = next((d for d in rs.symbols if d["ref"] == s.ref and d["unit"] == s.unit), None)
    for field, p in (d["props"].items() if d else ()):
        if p["hidden"] or p["at"] is None or not p["value"]:
            continue
        x0, y0, x1, y1 = sr.text_box(p["value"], p["at"], p["size"], p["thick"],
                                     p["justify"], p["angle"]).bounds
        if x1 - x0 < y1 - y0 and len(p["value"]) > 2 or abs(p["size"][0] - 1.27) > 0.01:
            return None
        mid = (s2 - (x0 + x1) / 2, (y0 + y1) / 2 + dy)
        form = _rewrite_property(form, field, p["value"], mid, None, False, at[2])
        boxes.append((s2 - x1, y0 + dy, s2 - x0, y1 + dy))
    return form, boxes


def _turn_fed_branch(path: Path, top: Path, before, fed: dict) -> list[str]:
    """After the fed names' loops: a branch that hangs off a link's output and
    ends in ground can wall its own label in, its fed pin facing away from the
    link (pd-trigger's R10 and D3 lay between R14 and R8, so VIND had no way
    past D3_A and D6_A). Turn it to face the link at a clear place near and
    draw the loops again. Kept only when the name is left in fewer pieces, the
    netlist holds and no schem_lint count rises. Returns the parts turned."""
    import schem_lint as lint     # it imports this module: here, not at the top

    done = []
    for name in sorted(fed):
        got = _sheet_items(path)
        if got is None:
            return done
        sheet, items = got

        def pieces(sh):
            return sum(name in ns for ns in _wired_parts(sh)[1].values())

        n0 = pieces(sheet)
        if n0 < 2:
            continue
        was = None
        rs = sr.Sheet(path)
        page = _paper_size(sheet.root)
        if page is None:
            return done
        pw, ph = page
        for s, pin, branch in _closed_branch(sheet, items, name):
            fp, way = cell(s.pin_page(pin)), s.pin_out(pin)[0]
            if not way or fp in fed[name]:
                continue
            forms_, gone = _unhook(sheet, items, branch, name, fp)
            if forms_ is None:
                continue
            taken = set()
            for i, it in enumerate(items):
                if i not in branch and i not in gone:
                    for bx in it[3]:
                        taken |= _cells_of(bx)
            spots = []
            for lx, ly in fed[name]:
                for fx in range(lx - TURN_ROOM, lx + TURN_ROOM + 1):
                    if (lx - fx) * -way < 0:      # it must face the link
                        continue
                    for fy in range(ly - TURN_ROOM, ly + TURN_ROOM + 1):
                        spots.append((abs(fx - lx) + abs(fy - ly), fx, fy))
            base = [_flip_form(sheet, rs, items[i], 0.0, 0.0) for i in sorted(branch)]
            if any(f is None for f in base):
                continue
            ink = set().union(*(_cells_of(bx) for _f, bxs in base for bx in bxs))
            tried: list = []
            fit: list = []
            for _c, fx, fy in sorted(spots):
                if len(tried) >= TURN_TRIES:
                    break
                if any(max(abs(fx - x), abs(fy - y)) < TURN_APART for x, y in tried):
                    continue
                sx, sy = fx + fp[0], fy - fp[1]
                if any((c[0] + sx, c[1] + sy) in taken for c in ink) \
                        or any((fx - way * k, fy) in taken for k in range(3)):
                    continue
                x0, y0, x1, y1 = (min(c[0] for c in ink) + sx, min(c[1] for c in ink) + sy,
                                  max(c[0] for c in ink) + sx, max(c[1] for c in ink) + sy)
                if min(x0, y0) * G < lint.FRAME or x1 * G > pw - lint.FRAME \
                        or y1 * G > ph - lint.FRAME \
                        or (x1 * G > pw - lint.TITLE_W and y1 * G > ph - lint.TITLE_H):
                    continue            # off the page, or on the title block
                tried.append((fx, fy))
                if was is None:
                    was = lint.measure(path, _cli())
                put = [_flip_form(sheet, rs, items[i], sx * G, sy * G)[0]
                       for i in sorted(branch)]
                put.append(forms_(pos((fx, fy)), 180 if way > 0 else 0))
                text = sheet.text
                for a, b in sorted((items[i][1] for i in branch | gone), reverse=True):
                    text = _cut_span(text, a, b)
                m = text.rfind("(sheet_instances")
                at = m if m >= 0 else text.rstrip().rfind(")")
                path.write_text(text[:at] + "\n\t".join(put) + "\n\t" + text[at:],
                                encoding="utf-8")
                if not diff_netlists(before, netlist(top)):
                    _wire_label_loops(path, top, before, LOOP_RAIL, LOOP_RAIL, {name: fed[name]})
                    n1 = pieces(Sheet(path))
                    if n1 < n0:
                        _settle_wired_text(path, top, before)
                        _shorten_detours(path, top, before)
                        now = lint.measure(path, _cli())
                        if (all(v <= was[k] for k, v in now.items() if isinstance(v, int))
                                and not diff_netlists(before, netlist(top))):
                            wires = Sheet(path).wires
                            fit.append((n1, sum(len(w) - 1 for w in wires),
                                        sum(math.dist(a, b) for w in wires
                                            for a, b in zip(w, w[1:])),
                                        path.read_text(encoding="utf-8")))
                path.write_text(sheet.text, encoding="utf-8")
            if fit:
                # the nearest place gave pd-trigger's R8 a run in four steps;
                # of those that pass, the fewest pieces, then legs, then mm
                path.write_text(min(fit)[-1], encoding="utf-8")
                done.append(s.ref)
                break
    return done


def _unhook(sheet: Sheet, items: list, branch: set, name: str, fp: tuple):
    """What a branch leaves behind when its pin at cell FP goes: (a maker of
    the label it takes along, given a point and an angle; the items to drop:
    a wire that only led to that pin, and a joint nothing needs then).
    (None, set()) when NAME has no local label to copy."""
    proto = next((sheet.text[a:b] for h, (a, b), _p, _i, _s in items
                  if h == "label" and re.match(r'\(label "%s"' % re.escape(name),
                                               sheet.text[a:b])), None)
    if proto is None:
        return None, set()

    def label(at, ang):
        t = _AT.sub(f"(at {fmt(at[0])} {fmt(at[1])} 0)", proto, count=1)
        return re.sub(r'\(uuid "?[^")\s]*"?\)',
                      f'(uuid "{_uuid("fed", name, cell(at))}")', _turn_label(t, ang))

    gone: set = set()
    at_fp = [i for i, it in enumerate(items) if i not in branch
             and any(cell(p) == fp for p in it[2])]
    wires = [i for i in at_fp if items[i][0] == "wire"]
    if not wires:
        gone = {i for i in at_fp if items[i][0] == "label"}
    elif len(at_fp) == 1 and len(items[wires[0]][2]) == 2:
        gone = {wires[0]}
        q = next(cell(p) for p in items[wires[0]][2] if cell(p) != fp)
        led = set(_run_cells(fp, q))
        left = [it for i, it in enumerate(items) if i not in gone and i not in branch
                and it[0] in ("wire", "symbol")]
        n = sum(cell(p) == q for it in left for p in (
            (it[2][0], it[2][-1]) if it[0] == "wire" else it[2]))
        thru = any(q in _run_cells(cell(a), cell(b))[1:-1] for it in left if it[0] == "wire"
                   for a, b in zip(it[2], it[2][1:]))
        # the name written along that wire goes with it, or it stays behind
        # with nothing under it (pd-trigger's VIND, where R10 had been)
        gone |= {i for i, it in enumerate(items) if it[0] == "label" and i not in branch
                 and cell(it[2][0]) in led and (cell(it[2][0]) != q or not (n or thru))}
        if n + 2 * thru < 3:
            gone |= {i for i, it in enumerate(items)
                     if it[0] == "junction" and cell(it[2][0]) == q}
    return label, gone


def _pull_tails(path: Path, top: Path, before, keep=()) -> list[str]:
    """On the site's copy of a redrawn sheet, a two-pin part tied by one
    pin to a far partner (see _pull_cands) moves beside that partner, with
    what hangs on its other pin, and a short wire ties it on: pd-trigger's
    LED resistors sat far below their LEDs, C5 away from U1's VDD pin with
    only the VDD name between them. Each move is undone if the netlist
    moves or any schem_lint count rises. KEEP: refs already set where they
    belong. Returns the refs moved."""
    import schem_lint as lint     # it imports this module: here, not at the top
    text = path.read_text(encoding="utf-8")
    was = None
    tried: set = {(ref, num) for ref in keep for num in ("1", "2")}
    out = []
    seats = 0
    for _step in range(PULL_STEPS):
        moved = False
        for cand in _pull_cands(path, tried):
            tried.add((cand["ref"], cand["pin"]))
            texts = _pull_texts(path, cand)
            if not texts:
                continue
            cur = path.read_text(encoding="utf-8")
            if was is None:
                was = _measure(lint, path, _cli())
            for new in texts:
                path.write_text(new, encoding="utf-8")
                if diff_netlists(before, netlist(top)):
                    path.write_text(cur, encoding="utf-8")
                    continue
                got = _measure(lint, path, _cli())
                up = {n for n, v in got.items() if isinstance(v, int) and v > was[n]}
                if up and up <= PULL_TEXT and _settle_wired_text(path, top, before):
                    # only words landed on something: step them clear, as
                    # the last pass would, and judge the move after that
                    got = _measure(lint, path, _cli())
                    up = {n for n, v in got.items() if isinstance(v, int) and v > was[n]}
                if up and up <= PULL_TEXT and seats < PULL_SEATS and (
                        cand.get("marks") or cand.get("labels")):
                    # or the tail's own supply or net name did: turn it (a
                    # few pulls a sheet, a few places each: on core each
                    # full try cost 15 s and none cleared)
                    seats += 1
                    if _reseat_clear(path, top, before, was, _cli(), cand.get("marks", ()),
                                     cand.get("labels", ()), PULL_SEAT_TRIES):
                        up = set()
                if not up and not diff_netlists(before, netlist(top)):
                    out.append(cand["ref"])
                    moved = True
                    break
                path.write_text(cur, encoding="utf-8")
            if moved:
                break
        if not moved:
            break
    if out:
        _fit(path)
        if diff_netlists(before, netlist(top)) or any(
                v > was[n] for n, v in _measure(lint, path, _cli()).items()
                if isinstance(v, int)):
            path.write_text(text, encoding="utf-8")
            return []
    return out


MARK_STEPS = 8     # power symbols re-seated on one sheet at most
MARK_REACH = 3     # cells of stub a re-seated power symbol may stand off its point
MARK_LONG = 10     # cells of stub that may carry its name past the labels beside it
MARK_SLIDE = 8     # cells along its own wires a power symbol may move to
MARK_TRIES = 40    # places tried per symbol


def _ways_taken(sheet: Sheet, pc, skip=None) -> set:
    """The ways a wire or another part's pin leaves cell PC."""
    taken = set()
    for pts in sheet.wires:
        for a, b in zip(pts, pts[1:]):
            ca, cb = cell(a), cell(b)
            for u, v in ((ca, cb), (cb, ca)):
                if u == pc and v != u:
                    taken.add(((v[0] > u[0]) - (v[0] < u[0]), (v[1] > u[1]) - (v[1] < u[1])))
            if (ca[0] == cb[0] == pc[0] and min(ca[1], cb[1]) < pc[1] < max(ca[1], cb[1])):
                taken |= {(0, 1), (0, -1)}
            if (ca[1] == cb[1] == pc[1] and min(ca[0], cb[0]) < pc[0] < max(ca[0], cb[0])):
                taken |= {(1, 0), (-1, 0)}
    for o in sheet.syms:
        if o is skip:
            continue
        for op in o.visible_pins():
            if cell(o.pin_page(op)) == pc:
                d = o.pin_out(op)
                taken.add((-d[0], -d[1]))
    return taken


def _own_wire_cells(sheet: Sheet, pc, reach: int) -> list:
    """Cells on the wires joined to PC, by steps along them, the nearest
    first, up to REACH steps: the points a power symbol may move to and
    stay on its net."""
    runs = []
    for pts in sheet.wires:
        for a, b in zip(pts, pts[1:]):
            ca, cb = cell(a), cell(b)
            if ca != cb and (ca[0] == cb[0] or ca[1] == cb[1]):
                runs.append((ca, cb))

    def on(c, r):
        (x0, y0), (x1, y1) = r
        return (min(x0, x1) <= c[0] <= max(x0, x1)) and (min(y0, y1) <= c[1] <= max(y0, y1)) \
            and (x0 == x1 == c[0] or y0 == y1 == c[1])

    def joined(c, r, r2):
        # a crossing without an end at C joins nothing
        return r2 == r or c in r or c in r2

    seen = {pc: 0}
    edge = [(pc, r) for r in runs if on(pc, r)]
    while edge:
        nxt = []
        for c, r in edge:
            for r2 in runs:
                if not on(c, r2) or not joined(c, r, r2):
                    continue
                for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    n = (c[0] + d[0], c[1] + d[1])
                    if n not in seen and on(n, r2) and seen[c] < reach:
                        seen[n] = seen[c] + 1
                        nxt.append((n, r2))
        edge = nxt
    return sorted(seen, key=lambda c: seen[c])


def _mark_tries(sheet: Sheet, s: Sym) -> list[tuple]:
    """Where power symbol S may stand instead, the nearest first: (its pin
    cell, the cell it joins at, the turn, the name's spot, things at the
    join). It joins its own point or a point along its own wires, facing a
    way none of that point's wires or pins take; a stand-off adds a
    straight stub from the point."""
    pins = s.visible_pins()
    if len(pins) != 1:
        return []
    pin = pins[0]
    pc = cell(s.pin_page(pin))
    # the way it hangs at angle 0 comes first, the way it faces now next
    net = sheet.sym_net.get(id(s))
    down = _power_points_down(s) or (net is not None and net.low)
    first = (0, 1) if down else (0, -1)
    bb = s.body_box()
    now = ((bb[0] + bb[2]) / 2 - pos(pc)[0], (bb[1] + bb[3]) / 2 - pos(pc)[1])
    dirs = sorted(((1, 0), (-1, 0), (0, 1), (0, -1)),
                  key=lambda d: (d != first, -(d[0] * now[0] + d[1] * now[1])))
    out = []
    for jc in _own_wire_cells(sheet, pc, MARK_SLIDE):
        taken = _ways_taken(sheet, jc, skip=s)
        for k in range(MARK_REACH + 1 if jc == pc else 2):
            for d in dirs:
                if d in taken:
                    continue
                nc = (jc[0] + d[0] * k, jc[1] + d[1] * k)
                np_ = pos(nc)
                best = None
                for ang in (0, 90, 180, 270):
                    off = s.pin_page(pin, at=(0.0, 0.0, float(ang)))
                    at = (round(np_[0] - off[0], 4), round(np_[1] - off[1], 4), float(ang))
                    b = s.body_box(at=at)
                    lean = ((b[0] + b[2]) / 2 - np_[0]) * d[0] + ((b[1] + b[3]) / 2 - np_[1]) * d[1]
                    if best is None or lean > best[0]:
                        best = (lean, at, b)
                if best is None or best[0] <= 0:
                    continue
                _lean, at, b = best
                if d[1]:
                    edge = b[3] if d[1] > 0 else b[1]
                    spots = [(np_[0], round(edge + d[1] * (0.4 + TEXT_H / 2), 4), None)]
                else:
                    edge = b[2] if d[0] > 0 else b[0]
                    just = "left" if d[0] > 0 else "right"
                    spots = [(round(edge + d[0] * 0.5, 4), np_[1], just),
                             (np_[0], round(b[1] - 0.4 - TEXT_H / 2, 4), None)]
                for sp in spots:
                    out.append((nc, jc, at, sp, len(taken)))
    return out[:MARK_TRIES]


def _mark_long_tries(sheet: Sheet, s: Sym) -> list[tuple]:
    """_mark_tries on a longer stub, straight on the way S faces now: past
    the labels of the pins beside it, where its name has room (core's encoder
    GND between the ENC_A and ENC_B labels)."""
    pins = s.visible_pins()
    if len(pins) != 1:
        return []
    pc = cell(s.pin_page(pins[0]))
    bb = s.body_box()
    way = ((bb[0] + bb[2]) / 2 - pos(pc)[0], (bb[1] + bb[3]) / 2 - pos(pc)[1])
    d = ((1 if way[0] > 0 else -1, 0) if abs(way[0]) > abs(way[1])
         else (0, 1 if way[1] > 0 else -1))
    taken = _ways_taken(sheet, pc, skip=s)
    if d in taken:
        return []
    ax, ay, ang = s.at[0], s.at[1], s.at[2]
    out = []
    for k in range(MARK_REACH + 1, MARK_LONG + 1):
        nc = (pc[0] + d[0] * k, pc[1] + d[1] * k)
        dx, dy = pos(nc)[0] - pos(pc)[0], pos(nc)[1] - pos(pc)[1]
        at = (round(ax + dx, 4), round(ay + dy, 4), ang)
        b = s.body_box(at=at)
        if d[1]:
            edge = b[3] if d[1] > 0 else b[1]
            sp = (pos(pc)[0], round(edge + d[1] * (0.4 + TEXT_H / 2), 4), None)
        else:
            edge = b[2] if d[0] > 0 else b[0]
            sp = (round(edge + d[0] * 0.5, 4), pos(pc)[1], "left" if d[0] > 0 else "right")
        out.append((nc, pc, at, sp, len(taken)))
    return out


def _mark_try_text(path: Path, base: str, span, s, home, tr) -> str:
    """BASE with power symbol S (its form at SPAN) re-seated as _mark_tries
    try TR says: turned at its point, or on a stub, with a junction where
    the point is busy."""
    nc, pc, at, sp, busy = tr
    a, b = span
    ref = s.ref
    s.new_at = at
    new = base[:a] + _rewrite_symbol(s, {"Value": sp}) + base[b:]
    if nc == pc and busy >= 2 and pc != home:
        pa = pos(pc)
        m = new.rfind("(sheet_instances")
        k = m if m >= 0 else new.rstrip().rfind(")")
        new = (new[:k] + f'(junction (at {fmt(pa[0])} {fmt(pa[1])}) (diameter 0) '
               f'(color 0 0 0 0) (uuid "{_uuid(path.name, "mark", ref, "j", pc)}"))\n\t' + new[k:])
    if nc != pc:
        pa, pb = pos(pc), pos(nc)
        stem = f"{path.name}/mark/{ref}"
        adds = [f'(wire (pts (xy {fmt(pa[0])} {fmt(pa[1])}) (xy {fmt(pb[0])} {fmt(pb[1])})) '
                f'(stroke (width 0) (type default)) (uuid "{_uuid(stem, "w", nc)}"))']
        if busy >= 2:
            adds.append(f'(junction (at {fmt(pa[0])} {fmt(pa[1])}) (diameter 0) '
                        f'(color 0 0 0 0) (uuid "{_uuid(stem, "j", pc)}"))')
        m = new.rfind("(sheet_instances")
        k = m if m >= 0 else new.rstrip().rfind(")")
        new = new[:k] + "\n\t".join(adds) + "\n\t" + new[k:]
    return new


LABEL_JUSTIFY = {0: "left bottom", 90: "left bottom", 180: "right bottom",
                 270: "right bottom"}   # how KiCad sets a local label each way


def _reseat_clear(path: Path, top: Path, before, ceil: dict, cli, refs,
                  labels=(), tries: int = MARK_TRIES) -> bool:
    """Re-seat power symbols REFS and turn the local labels with uuids in
    LABELS, one at a time, until no schem_lint count passes CEIL: a pulled
    tail's own name can land on a part, as pd-trigger's R8 VIND label did
    on R7 when R8 came up beside R9. Each try is kept only if the netlist
    holds and the counts over CEIL fall. Returns whether every count is
    back under CEIL. At most TRIES places are tried per symbol."""
    import schem_lint as lint     # it imports this module: here, not at the top

    def over(m):
        return sum(max(0, v - ceil[n]) for n, v in m.items() if isinstance(v, int))

    cur = _measure(lint, path, cli)
    for ref in refs:
        if not over(cur):
            break
        sheet = Sheet(path)
        spans = [(a, b) for h, a, b in sheet.top_forms if h == "symbol"]
        hit = [(i, s) for i, s in enumerate(sheet.syms) if s.ref == ref and s.is_power]
        if len(hit) != 1:
            continue
        i, s = hit[0]
        base = sheet.text
        home = cell(s.pin_page(s.visible_pins()[0]))
        for tr in _mark_tries(sheet, s)[:tries]:
            path.write_text(_mark_try_text(path, base, spans[i], s, home, tr), encoding="utf-8")
            if not diff_netlists(before, netlist(top)):
                got = _measure(lint, path, cli)
                if over(got) < over(cur):
                    cur = got
                    break
            path.write_text(base, encoding="utf-8")
    for u in labels:
        if not over(cur):
            break
        base = path.read_text(encoding="utf-8")
        m = re.search(r'\(label "[^"]*" \(at [-\d.]+ [-\d.]+ (\d+)\) \(effects \(font [^()]*'
                      r'(?:\([^()]*\))*[^()]*\) \(justify ([^()]*)\)\) \(uuid "'
                      + re.escape(u) + r'"\)\)', base)
        if not m:
            continue
        for ang in (90, 270, 180, 0):
            if ang == int(m.group(1)):
                continue
            form = (base[m.start():m.start(1)] + str(ang) + base[m.end(1):m.start(2)]
                    + LABEL_JUSTIFY[ang] + base[m.end(2):m.end()])
            path.write_text(base[:m.start()] + form + base[m.end():], encoding="utf-8")
            if not diff_netlists(before, netlist(top)):
                got = _measure(lint, path, cli)
                if over(got) < over(cur):
                    cur = got
                    break
            path.write_text(base, encoding="utf-8")
    return not over(cur)


def _reseat_step(path: Path, top: Path, before, ceil: dict, cli) -> list[str]:
    """Re-seat the power symbols schem_lint finds on another net's wire, one
    move at a time: each is kept only if the netlist holds, mark_wire falls
    and no other count passes CEIL. Returns the refs moved."""
    import schem_lint as lint     # it imports this module: here, not at the top
    cur = _measure(lint, path, cli)
    tried: set = set()
    out = []
    for _step in range(MARK_STEPS):
        refs = [e[1] for e in cur["examples"]["mark_wire"] if e[1] not in tried]
        if not refs:
            break
        ref = refs[0]
        tried.add(ref)
        sheet = Sheet(path)
        spans = [(a, b) for h, a, b in sheet.top_forms if h == "symbol"]
        hit = [(i, s) for i, s in enumerate(sheet.syms) if s.ref == ref and s.is_power]
        if len(hit) != 1:
            continue
        i, s = hit[0]
        a, b = spans[i]
        base = sheet.text
        home = cell(s.pin_page(s.visible_pins()[0]))
        for tr in _mark_tries(sheet, s):
            new = _mark_try_text(path, base, (a, b), s, home, tr)
            path.write_text(new, encoding="utf-8")
            if not diff_netlists(before, netlist(top)):
                got = _measure(lint, path, cli)
                if got["mark_wire"] < cur["mark_wire"] and not any(
                        v > ceil[n] for n, v in got.items()
                        if isinstance(v, int) and n != "mark_wire"):
                    out.append(ref)
                    cur = got
                    break
            path.write_text(base, encoding="utf-8")
        if out[-1:] != [ref] or not any(s.value in e[:2] for e in cur["examples"]["text_touch"]):
            continue
        # off the wire, but some word like its name still touches another:
        # a longer stub may carry it clear
        short = path.read_text(encoding="utf-8")
        s.new_at = None       # from where it stood, not the last place tried
        for tr in _mark_long_tries(sheet, s):
            path.write_text(_mark_try_text(path, base, (a, b), s, home, tr), encoding="utf-8")
            if not diff_netlists(before, netlist(top)):
                got = _measure(lint, path, cli)
                if got["text_touch"] < cur["text_touch"] and not any(
                        v > cur[n] for n, v in got.items() if isinstance(v, int)):
                    cur = got
                    break
            path.write_text(short, encoding="utf-8")
    return out


def _reseat_marks(path: Path, top: Path, before) -> list[str]:
    """On the site's copy, a power symbol drawn on another net's wire (a
    schem_lint mark_wire) turns to face a free way from its point, or stands
    off it on a short stub: pd-trigger's D1 GND sat by the VBUS trunk with
    its name on the VBUS wire, so it read as GND tied to VBUS. Each move is
    undone if the netlist moves or any schem_lint count rises, and kept only
    if mark_wire falls. Returns the refs moved."""
    import schem_lint as lint     # it imports this module: here, not at the top
    text = path.read_text(encoding="utf-8")
    cli = _cli()
    was = _measure(lint, path, cli)
    if not was["mark_wire"]:
        return []
    out = _reseat_step(path, top, before, was, cli)
    if out:
        _fit(path)
        if diff_netlists(before, netlist(top)) or any(
                v > was[n] for n, v in _measure(lint, path, cli).items() if isinstance(v, int)):
            path.write_text(text, encoding="utf-8")
            return []
    return out


def _mended(path: Path, top: Path, before, was: dict, now: dict, cli) -> bool:
    """A pass's edit that only put a power symbol on another net's wire
    stands if re-seating that symbol brings every count back under WAS: the
    VBUS run to F1 crossed by D1's GND would otherwise stay a far arrow."""
    import schem_lint as lint     # it imports this module: here, not at the top
    if now["mark_wire"] <= was["mark_wire"] or any(
            now[k] > was[k] for k in now if isinstance(now[k], int) and k != "mark_wire"):
        return False
    _reseat_step(path, top, before, was, cli)
    got = _measure(lint, path, cli)
    return not diff_netlists(before, netlist(top)) and not any(
        got[k] > was[k] for k in got if isinstance(got[k], int))


def _repack_ties(g, names):
    """Group G's signal names, its rail and ground names left out."""
    return {n for n in (names or {}).get(id(g[0]), ())
            if not (_GND.search(n) or _RAIL.search(n)) or _NOT_RAIL.search(n)}


def _repack_units(go, names):
    """GO's groups joined where they share a signal name (NAMES maps a
    group's spans to its label names; a rail or ground is no tie): each unit
    moves with one offset, so pd-trigger's Q1 block, three groups tied by
    HV_B, FB_B and ZBIAS, is not scattered over the free spots."""
    if not names:
        return [[g] for g in go]
    tag = [_repack_ties(g, names) for g in go]
    head = list(range(len(go)))

    def find(i):
        while head[i] != i:
            head[i] = head[head[i]]
            i = head[i]
        return i
    for i in range(len(go)):
        for j in range(i + 1, len(go)):
            if tag[i] & tag[j]:
                head[find(i)] = find(j)
    units = {}
    for i, g in enumerate(go):
        units.setdefault(find(i), []).append(g)
    return sorted(units.values(), key=lambda u: -sum(len(g[1]) for g in u))


def _mid(cells) -> tuple:
    """The mean cell of CELLS."""
    return (sum(c[0] for c in cells) / len(cells), sum(c[1] for c in cells) / len(cells))


def _split_far(placed, near=None) -> float:
    """A unit placed piece by piece, as (mid x, mid y, size) where each piece
    landed: its pieces' distance from the first, and with NEAR (its staying
    partner's cells) the unit's distance from it, in cells; the measure a
    unit moved whole adds to _repack_plan's cost."""
    if not placed:
        return 0.0
    hx, hy = placed[0][0], placed[0][1]
    far = sum(abs(x - hx) + abs(y - hy) for x, y, _n in placed[1:])
    if near:
        n = sum(k for _x, _y, k in placed)
        cx = sum(x * k for x, _y, k in placed) / n
        cy = sum(y * k for _x, y, k in placed) / n
        far += (abs(cx - sum(c[0] for c in near) / len(near))
                + abs(cy - sum(c[1] for c in near) / len(near)))
    return far


def _repack_plan(groups, w, h, cut, pad, names=None, anchor=None, *, after_shortcut=False):
    """Where each group that hangs past a w x h paper's drawing area goes:
    [(form spans, (dx, dy) in cells)], or None. Plans are ranked by how far
    tied units sit from their partners and the gaps inside them (whole or
    split, _split_far), then by the least total move. NAMES (id of a group's
    spans -> its label names) keeps tied groups together (_repack_units).
    ANCHOR: the cells the window holds where they are (default the biggest
    group's)."""
    import schlib
    best = None
    for area in (schlib._usable(w, h), schlib._beside(w, h)):
        tw = math.floor((area[2] - area[0] - 2 * schlib.FIT_MARGIN) / G) - 2 * cut
        th = math.floor((area[3] - area[1] - 2 * schlib.FIT_MARGIN) / G) - 2 * cut
        if tw <= 0 or th <= 0:
            continue
        # the window holds the biggest group where it is, at one corner or other
        big = anchor or max(groups, key=lambda g: len(g[1]))[1]
        x0, y0 = min(c[0] for c in big), min(c[1] for c in big)
        x1, y1 = max(c[0] for c in big), max(c[1] for c in big)
        for ox, oy in ((x0, y0), (x1 - tw, y0), (x0, y1 - th), (x1 - tw, y1 - th)):
            win = (ox, oy, ox + tw, oy + th)

            def inside(c):
                return win[0] <= c[0] <= win[2] and win[1] <= c[1] <= win[3]
            stay = [g for g in groups if all(inside(c) for c in g[1])]
            go = sorted((g for g in groups if g not in stay), key=lambda g: -len(g[1]))
            # After shortening, hold the main circuit still but allow the
            # smaller islands together to exceed the usual third of the ink.
            share = 0.65 if after_shortcut else 1 / 3
            if not go or sum(len(g[1]) for g in go) > sum(len(g[1]) for g in groups) * share:
                continue
            if after_shortcut and not all(inside(c) for c in big):
                continue
            taken = set()

            def take(cells, d):
                for c in cells:
                    for ex in range(-pad, pad + 1):
                        for ey in range(-pad, pad + 1):
                            taken.add((c[0] + d[0] + ex, c[1] + d[1] + ey))
            for g in stay:
                take(g[1], (0, 0))
            moves = []
            far = 0     # a tied unit's distance from its partner, in cells

            def spot(cells, near=None):
                cx0 = min(c[0] for c in cells)
                cx1 = max(c[0] for c in cells)
                cy0 = min(c[1] for c in cells)
                cy1 = max(c[1] for c in cells)
                spots = [(sx - cx0, sy - cy0)
                         for sx in range(win[0], win[2] - (cx1 - cx0) + 1)
                         for sy in range(win[1], win[3] - (cy1 - cy0) + 1)]
                if near:
                    # beside the staying group it is tied to, not where it was
                    mx, my = (cx0 + cx1) / 2, (cy0 + cy1) / 2
                    nx = sum(c[0] for c in near) / len(near)
                    ny = sum(c[1] for c in near) / len(near)
                    spots.sort(key=lambda d: (abs(mx + d[0] - nx) + abs(my + d[1] - ny), d))
                else:
                    spots.sort(key=lambda d: (abs(d[0]) + abs(d[1]), d))
                return next((d for d in spots
                             if not any((c[0] + d[0], c[1] + d[1]) in taken
                                        for c in cells)), None)
            for unit in _repack_units(go, names):
                cells = set().union(*(g[1] for g in unit))
                tie = set().union(*(_repack_ties(g, names) for g in unit)) if names else set()
                near = set().union(set(), *(g[1] for g in stay
                                            if tie & _repack_ties(g, names)))
                hit = spot(cells, near) if len(unit) > 1 or near else None
                if hit is not None:
                    moves += [(g[0], hit) for g in unit]
                    take(cells, hit)
                    # a unit moved whole keeps the gaps inside it
                    head_c = _mid(unit[0][1])
                    for g in unit[1:]:
                        m = _mid(g[1])
                        far += abs(m[0] - head_c[0]) + abs(m[1] - head_c[1])
                    if near:
                        far += (abs(sum(c[0] for c in cells) / len(cells) + hit[0]
                                    - sum(c[0] for c in near) / len(near))
                                + abs(sum(c[1] for c in cells) / len(cells) + hit[1]
                                      - sum(c[1] for c in near) / len(near)))
                    continue
                placed = []
                for spans, cells in unit:   # no room for it whole: one by one
                    hit = spot(cells)
                    if hit is None:
                        break
                    moves.append((spans, hit))
                    take(cells, hit)
                    m = _mid(cells)
                    placed.append((m[0] + hit[0], m[1] + hit[1], len(cells)))
                if hit is None:
                    break
                # a unit split up counts where its pieces landed, so a window
                # that splits a tied block can't outrank one keeping it whole
                far += _split_far(placed, near)
            else:
                # the window that sets tied units nearest their partners
                # first (pd-trigger's D5/D2 block 60 mm under Q1 moved least),
                # then the least move
                cost = (round(far), sum(abs(d[0]) + abs(d[1]) for _s, d in moves))
                if best is None or cost < best[0]:
                    best = (cost, moves)
    return None if best is None else best[1]


# paper sizes, landscape width x height in mm
_PAPER = {"A5": (210, 148), "A4": (297, 210), "A3": (420, 297), "A2": (594, 420),
          "A1": (841, 594), "A0": (1189, 841), "A": (279.4, 215.9),
          "B": (431.8, 279.4), "C": (558.8, 431.8), "D": (863.6, 558.8),
          "E": (1117.6, 863.6), "USLetter": (279.4, 215.9),
          "USLegal": (355.6, 215.9), "USLedger": (431.8, 279.4)}


def _paper_size(root) -> tuple[float, float] | None:
    """The page in mm: a User size gives it, portrait swaps the sides."""
    pp = sr._kid(root, "paper")
    if pp is None or len(pp) < 2:
        return None
    rest = [str(v) for v in pp[2:]]
    if str(pp[1]) == "User":
        try:
            return float(rest[0]), float(rest[1])
        except (IndexError, ValueError):
            return None
    wh = _PAPER.get(str(pp[1]))
    if wh is None:
        return None
    return (wh[1], wh[0]) if "portrait" in rest else wh


def _paper_area(text: str) -> float:
    """The page's area in mm2, to tell which of two pages is bigger. A page
    longer than an A0 counts as bigger than one whatever its own area:
    hv-inverter's redraw on an A0 lost to a 1523 x 626 mm drawing, as that
    strip is 5% less paper, though no printer takes it."""
    size = _paper_size(sexpdata.loads(text))
    if not size:
        return 0.0
    longest, shortest = _PAPER["A0"]
    over = longest * shortest if max(size) > longest else 0.0
    return size[0] * size[1] + over


def _paper_width(root) -> float | None:
    size = _paper_size(root)
    return size and size[0]


def _seg_hits(box, a, b, pad: float = 0.1) -> bool:
    """Whether segment a-b (horizontal or vertical) enters box."""
    x0, y0, x1, y1 = box[0] + pad, box[1] + pad, box[2] - pad, box[3] - pad
    return (min(a[0], b[0]) < x1 and max(a[0], b[0]) > x0
            and min(a[1], b[1]) < y1 and max(a[1], b[1]) > y0)


def _boxes_hit(p, q) -> bool:
    return p[0] < q[2] and q[0] < p[2] and p[1] < q[3] and q[1] < p[3]


def _label_box(name: str, x: float, y: float, ang: int) -> tuple:
    """A local label's text, bottom-justified on its anchor, for angle 0 or
    180 (the only two this pass writes)."""
    w = text_w(name)
    x0, x1 = (x, x + w) if ang == 0 else (x - w, x)
    return (x0, y - TEXT_H - 0.2, x1, y - 0.1)


FRAME = 10.0             # the page frame's border, mm in from the paper edge


def face_root_labels(text: str, frame: bool = True) -> tuple[str, int, int]:
    """Turn each local label at the outer end of a sheet pin's stub so its
    text runs away from the box. A label at angle 0 on the left of a box
    writes back along its stub, over the box edge and the pin names inside
    (lumina-carrier's root: all 70 did). Only the angle and justify change;
    the anchor stays on the wire end, so no connection can move.

    A label turns only when its text on the new side is clear: no wire but
    its own stub, no other label, no sheet box, and inside the page frame
    (with frame False, before the page is sized to the drawing, the frame
    is not asked). One that would land on a neighbour is left as it was. Returns the new
    text, how many labels turned, and how many labels could not be read (no
    `(at x y angle)`), so a skip is counted, never silent."""
    root = sexpdata.loads(text)
    pins, boxes = {}, []
    for sh in sr._kids(root, "sheet"):
        at = sr._nums(sr._kid(sh, "at"))
        sz = sr._nums(sr._kid(sh, "size"))
        if len(at) >= 2 and len(sz) >= 2:
            boxes.append((at[0], at[1], at[0] + sz[0], at[1] + sz[1]))
        for p in sr._kids(sh, "pin"):
            pa = sr._nums(sr._kid(p, "at"))
            if len(pa) >= 2:
                pins[cell(pa)] = pa[:2]
    if not pins:
        return text, 0, 0
    wires = [sr._pts(w) for w in sr._kids(root, "wire")]
    # the outer end of a straight horizontal stub off a pin -> wanted angle
    want, stub = {}, {}
    for pts in wires:
        if len(pts) != 2 or abs(pts[0][1] - pts[1][1]) > 1e-6:
            continue
        for a, b in (pts, pts[::-1]):
            if cell(b) in pins and cell(a) not in pins:
                want[cell(a)] = 180 if b[0] > a[0] else 0
                stub[cell(a)] = (a, b)
    labels, unparsed = [], 0
    spans = _label_spans(text)
    for start, end, n, at in spans:
        if at is None:
            unparsed += 1
            continue
        x, y = float(at.group(1)), float(at.group(2))
        labels.append((n, x, y, round(float(at.group(3))) % 360))
    placed = {(x, y): _label_box(n, x, y, ang) for n, x, y, ang in labels
              if ang in (0, 180)}
    paper_w = _paper_width(root)
    go = set()
    for n, x, y, ang in labels:
        goal = want.get(cell((x, y)))
        if goal is None or ang == goal:
            continue
        box = _label_box(n, x, y, goal)
        own = stub[cell((x, y))]
        clear = not frame or (box[0] >= FRAME
                              and (paper_w is None or box[2] <= paper_w - FRAME))
        clear = clear and not any(_boxes_hit(box, b) for b in boxes)
        clear = clear and not any(
            _seg_hits(box, pts[i], pts[i + 1])
            for pts in wires if not (len(pts) == 2 and {cell(pts[0]), cell(pts[1])}
                                     == {cell(own[0]), cell(own[1])})
            for i in range(len(pts) - 1))
        clear = clear and not any(_boxes_hit(box, q) for k, q in placed.items()
                                  if k != (x, y))
        if clear:
            go.add((x, y))
            placed[(x, y)] = box
    out, last, turned = [], 0, 0
    for start, end, _n, at in spans:
        if at is None or (float(at.group(1)), float(at.group(2))) not in go:
            continue
        goal = want[cell((float(at.group(1)), float(at.group(2))))]
        out += [text[last:start], _turn_label(text[start:end], goal)]
        last, turned = end, turned + 1
    out.append(text[last:])
    return "".join(out), turned, unparsed


def _face_labels(path: Path, frame: bool = True) -> tuple[int, int]:
    text = path.read_text(encoding="utf-8")
    new, n, unparsed = face_root_labels(text, frame)
    if n:
        path.write_text(new, encoding="utf-8")
    return n, unparsed


def unreached_libs(out_dir: Path) -> list[str]:
    """Project-relative library paths the copy's lib tables name but that
    are not beside the copy (the board's ../lib is not copied, #1559)."""
    missing = []
    for table in ("sym-lib-table", "fp-lib-table"):
        f = out_dir / table
        if not f.is_file():
            continue
        for uri in re.findall(r'\(uri\s+"?([^")]+)"?\)', f.read_text(encoding="utf-8")):
            if "${KIPRJMOD}" not in uri:
                continue
            rel = uri.replace("${KIPRJMOD}", "").lstrip("/\\")
            if not (out_dir / rel).exists() and rel not in missing:
                missing.append(rel)
    return missing


COPY_NOTE = ("the board's project libraries were not copied beside this copy, so "
             "ERC on it shows lib_symbol_issues and footprint_link_issues warnings "
             "that the board itself does not have; compare ERC errors only")


def _redraw_sheet(path: Path, top: Path, before, base: int, site: bool) -> tuple[dict, int]:
    """Redraw one sheet in place and run the site passes; LayoutError if the
    netlist moved. On the site's copy a half-bridge's box transistors are drawn
    as transistors first; if that costs the netlist or an ERC error the sheet is
    redrawn with its boxes. (the sheet's report entry, the next free power
    number)."""
    was = path.read_text(encoding="utf-8")
    why = None
    if site:
        try:
            fets = _draw_box_fets(path)
            if fets:
                drawn = path.read_text(encoding="utf-8")
                path.write_text(was, encoding="utf-8")
                errors = erc_errors(top)
                path.write_text(drawn, encoding="utf-8")
                rep, last = _redraw_once_whole(path, top, before, base, site)
                if erc_errors(top) <= errors:
                    return {**rep, "fets_drawn": fets}, last
                why = "ERC"
        except Exception as exc:  # noqa: BLE001 - the box drawing is still to be had
            why = f"{type(exc).__name__}: {exc}"
        path.write_text(was, encoding="utf-8")
    rep, base = _redraw_once_whole(path, top, before, base, site)
    if why:
        rep["fets_refused"] = why
    return rep, base


def _redraw_once_whole(path: Path, top: Path, before, base: int, site: bool) -> tuple[dict, int]:
    text, rep, base = redraw(Sheet(path), base, crossless=site)
    path.write_text(text, encoding="utf-8")
    _fit(path)
    diff = diff_netlists(before, netlist(top))
    if diff:
        raise LayoutError(f"netlist changed: {len(diff)} nets, first: {diff[:3]}")
    rep = {"status": "redrawn", **rep}
    if site and (rep.get("labelled_nets") or rep.get("power_path")):
        # the site's copy only: the block layout ties a chain that
        # crosses blocks by labels alone (pd-trigger's HV divider
        # D2-R6-R7-Q1 was four islands named ZBIAS, HV_B, FB_B);
        # the drawn-sheet passes wire what has a clear run
        _site_wire_redrawn(path, top, before, rep)
    return rep, base


def _front_redrawn(path: Path, top: Path, before, base: int,
                   errors: int) -> tuple[dict | None, int]:
    """Redraw a wired sheet that holds a guarded current input (`_layout_front`),
    and keep it only where the netlist is the same and no lint count, page or
    ERC error is worse; else the drawing is left as it was. The site's copy
    only. (report entry or None, next free power number)."""
    sheet = Sheet(path)
    if not any(_layout_front(sheet, s) for s in list(sheet.syms) if not s.is_power):
        return None, base
    import schem_lint as lint
    drawn = path.read_text(encoding="utf-8")
    try:
        was = _measure(lint, path, _cli())
        rep, last = _redraw_sheet(path, top, before, base, True)
        rep["titles"] = _title_blocks(path, top, before)
        got = _measure(lint, path, _cli())
        worse = [k for k, v in got.items() if isinstance(v, int) and k != "words"
                 and v > was.get(k, 0)]
        if not worse and not diff_netlists(before, netlist(top)) \
                and erc_errors(top) <= errors \
                and _paper_area(path.read_text(encoding="utf-8")) <= _paper_area(drawn):
            return rep, last
        why = {"front_refused": worse or "netlist, ERC or paper"}
    except Exception as exc:  # noqa: BLE001 - the drawing in hand stands
        why = {"front_refused": f"{type(exc).__name__}: {exc}"}
    path.write_text(drawn, encoding="utf-8")
    print(f"{path.name}: {why}", file=sys.stderr)
    return None, base


def _onto_page(path: Path, top: Path, before) -> str | None:
    """On the site's copy of a wired sheet, a drawing that runs off its paper is
    given a page that holds it: hv-inverter's was cut off on both sides of an
    A0. Everything moves by one offset, so no fault is made; the other counts
    may still rise, as the words cut off before were never printed and so never
    counted. Undone if the netlist moves or as much is still off the page.
    Returns the paper, or None where nothing was off it."""
    import schem_lint as lint
    was = _measure(lint, path, _cli())
    if not was.get("off_page"):
        return None
    text = path.read_text(encoding="utf-8")
    _fit(path)
    if _measure(lint, path, _cli())["off_page"] >= was["off_page"] \
            or diff_netlists(before, netlist(top)):
        path.write_text(text, encoding="utf-8")
        return None
    return _paper_name(path)


def _paper_name(path: Path) -> str:
    m = re.search(r'\(paper "([^"]*)"', path.read_text(encoding="utf-8"))
    return m.group(1) if m else ""


def _faults(got: dict) -> int:
    """A sheet's lint counts added up; what is off the page is judged apart."""
    return sum(v for k, v in got.items()
               if isinstance(v, int) and k not in ("words", "off_page"))


def _redraw_better(was: dict, got: dict, area_was: float, area_got: float) -> str | None:
    """Why a wired sheet's redraw is no better than the drawing in hand, or
    None if it is: fewer faults in all, no more of it off the page, and no
    bigger paper unless the drawing in hand runs off its own."""
    if got.get("off_page", 0) > was.get("off_page", 0):
        return f"off the page {was.get('off_page', 0)} -> {got['off_page']}"
    if _faults(got) >= _faults(was):
        return f"faults {_faults(was)} -> {_faults(got)}"
    if area_got > area_was and not was.get("off_page"):
        return "bigger paper"
    return None


def _wired_redrawn(path: Path, top: Path, before, base: int, errors: int, original: str,
                   ) -> tuple[dict | None, int]:
    """Redraw a sheet somebody wired from ORIGINAL, its text before any pass,
    and keep it over the tidied drawing in hand only where _redraw_better says
    so, the netlist is the same and ERC is no worse. The site's copy only:
    over eight such sheets the redraw took 302 faults down to 79. One count
    may rise where the sum falls. (report entry or None, next free power
    number)."""
    import schem_lint as lint
    drawn = path.read_text(encoding="utf-8")
    was = _measure(lint, path, _cli())
    if not _faults(was):
        return None, base
    try:
        path.write_text(original, encoding="utf-8")
        rep, last = _redraw_sheet(path, top, before, base, True)
        if _paper_name(path) == "User":     # wider than an A0: fold it, or pack it onto one
            paper = _fold_wide(path, top, before)
            if paper:
                rep["folded"] = True
            else:
                paper, _moved = _repack_and_settle(path, top, before)
            if paper:
                rep["paper"] = paper
        rep["titles"] = _title_blocks(path, top, before)
        got = _measure(lint, path, _cli())
        why = _redraw_better(was, got, _paper_area(drawn),
                             _paper_area(path.read_text(encoding="utf-8")))
        if why is None and diff_netlists(before, netlist(top)):
            why = "netlist"
        if why is None and erc_errors(top) > errors:
            why = "ERC"
        if why is None:
            rep["faults"] = [_faults(was), _faults(got)]
            return rep, last
    except Exception as exc:  # noqa: BLE001 - the drawing in hand stands
        why = f"{type(exc).__name__}: {exc}"
    path.write_text(drawn, encoding="utf-8")
    print(f"{path.name}: redraw refused: {why}", file=sys.stderr)
    return {"redraw_refused": why}, base


def _face_pins_out(path: Path) -> list[str]:
    """Turn the pin lines of a sheet's `inward` parts round, in the symbols
    embedded in the sheet, so each runs from its wire to the part. As the vendor
    drew them they ran away from it, and mains-psu's C3 stood in a gap as if
    nothing were connected to it. The wire ends of the pins stay where they are,
    so no net can change. Returns the parts drawn from a mended symbol."""
    from shapely.geometry import LineString, Point
    sheet = Sheet(path)
    todo = {s.lib_id: s for s in sheet.syms
            if s.inward and not s.is_power and len(s.pins) == 2}
    if not todo:
        return []
    text = sheet.text
    lib = next(f for f in sheet.top_forms if f[0] == "lib_symbols")
    edits, mended = [], set()
    for h, a, b in forms(text, lib[1] + 1, lib[2] - 1):
        m = re.match(r'\(symbol\s+"([^"]+)"', text[a:b])
        s = todo.get(m.group(1)) if h == "symbol" and m else None
        pins = [(e, f) for hs, c, d in forms(text, a + 1, b - 1) if hs == "symbol"
                for hp, e, f in forms(text, c + 1, d - 1) if hp == "pin"] if s else []
        if len(pins) != 2:      # other units or body styles: not a plain two-pin part
            continue
        tips = [(p.lx, p.ly) for p in s.pins]
        axis = LineString(tips)
        # the arcs of a curved plate meet on the axis, so allow for rounding
        met = [axis.intersection(g.buffer(0.02)) for g in sr.lib_shape(s.geo)]
        met = [g for g in met if not g.is_empty]
        for (e, f), p in zip(pins, s.pins):
            form = re.sub(r'\(at [^)]*\)', f"(at {fmt(p.lx)} {fmt(p.ly)} "
                          f"{fmt((p.ang + 180) % 360)})", text[e:f], count=1)
            if met:             # as long as it takes to reach the drawing
                reach = min(Point(p.lx, p.ly).distance(g) for g in met)
                form = re.sub(r'\(length [^)]*\)', f"(length {fmt(round(reach, 2))})",
                              form, count=1)
            edits.append((e, f, form))
        mended.add(s.lib_id)
    for e, f, form in sorted(edits, reverse=True):
        text = text[:e] + form + text[f:]
    if edits:
        path.write_text(text, encoding="utf-8")
    return sorted({s.ref for s in sheet.syms if s.lib_id in mended}, key=_ref_key)


TITLE_ROOM = 95.0        # mm the default title block leaves after "Title: "
NOTE_ROOM = 104.0        # mm it leaves a comment line
TITLE_SIZE, NOTE_SIZE = 2.0, 1.5       # mm, the text of each
TITLE_SHORT = 0.33       # of the room: a title cut shorter says too little


def _title_cut(text: str, room: float, size: float) -> tuple[str, str]:
    """TEXT in two where the first part fits ROOM mm of SIZE mm text: after
    the last ": " outside brackets if enough is left to say what the sheet
    is, else after the last ", " or "; " outside brackets, else at the last
    space. ("", TEXT) if no part of it fits."""
    def wide(s):
        return ink_w(s) * size / TEXT_SIZE
    if wide(text) <= room:
        return text, ""
    depth, at = 0, {"colon": [], "comma": [], "space": []}
    for i, c in enumerate(text):
        depth += (c == "(") - (c == ")")
        if c != " " or not 0 < i < len(text) - 1:
            continue
        if wide(text[:i].rstrip(" :")) > room:
            break
        at["space"].append(i)
        if depth <= 0 and text[i - 1] in ",;":
            at["comma"].append(i)
        if depth <= 0 and text[i - 1] == ":" and wide(text[:i]) >= TITLE_SHORT * room:
            at["colon"].append(i)
    if at["comma"] and wide(text[:at["comma"][-1]]) < TITLE_SHORT * room:
        at["comma"] = []
    cut = at["colon"] or at["comma"] or at["space"]
    if not cut:
        return "", text
    return text[:cut[-1]].rstrip(" :"), text[cut[-1]:].strip()


def _fit_title(text: str) -> str | None:
    """A sheet's text with a title too wide for the default title block cut
    to fit it, the rest on the comment lines above: mains-psu's supply sheet
    ran off the page at "NTC, bri", as 119 of the bench's 203 sheets would.
    None if it fits, has comments of its own, or can't be cut to fit."""
    root = next(iter(forms(text)), None)
    if root is None:
        return None
    block = next((f for f in forms(text, root[1] + 1, root[2] - 1)
                  if f[0] == "title_block"), None)
    if block is None:
        return None
    parts = list(forms(text, block[1] + 1, block[2] - 1))
    title = next((f for f in parts if f[0] == "title"), None)
    if title is None or any(f[0] == "comment" for f in parts):
        return None
    said = sexpdata.loads(text[title[1]:title[2]])[1]
    if not isinstance(said, str):
        return None
    head, rest = _title_cut(said, TITLE_ROOM, TITLE_SIZE)
    if not rest or not head:
        return None
    lines = []
    while rest and len(lines) < 4:
        line, rest = _title_cut(rest, NOTE_ROOM, NOTE_SIZE)
        if not line:
            return None
        lines.append(line)
    if rest:
        return None
    # comment 1 is the lowest line, so the first of the rest takes the highest
    notes = "".join(f"\n\t\t(comment {len(lines) - k} {q(s)})" for k, s in enumerate(lines))
    end = parts[-1][2]
    return (text[:title[1]] + f"(title {q(head)})" + text[title[2]:end] + notes + text[end:])


def _fit_titles(top: Path, out_dir: Path) -> list[str]:
    """On the site's copy, _fit_title on every sheet, drawn by hand or not;
    all go back if the netlist moves. A project with a drawing sheet of its
    own is left alone: its title may have more room, or less. Returns the
    sheets changed."""
    for pro in top.parent.glob("*.kicad_pro"):
        if re.search(r'"page_layout_descr_file"\s*:\s*"[^"]', pro.read_text(encoding="utf-8")):
            return []
    was = {}
    before = None
    for path in sheet_files(top):
        if not path.resolve().is_relative_to(out_dir):
            continue
        text = path.read_text(encoding="utf-8")
        new = _fit_title(text)
        if new is None:
            continue
        if before is None:
            before = netlist(top)
        was[path] = text
        path.write_text(new, encoding="utf-8")
    if was and diff_netlists(before, netlist(top)):
        for path, text in was.items():
            path.write_text(text, encoding="utf-8")
        return []
    return [p.name for p in was]


def run(top: Path, out_dir: Path | None = None) -> tuple[dict, int]:
    top = Path(top).resolve()
    if out_dir is not None:
        out_dir = Path(out_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        for f in top.parent.iterdir():
            if f.is_file() and f.suffix in (".kicad_sch", ".kicad_pro", ".kicad_sym", ".kicad_prl") \
                    or f.name in ("sym-lib-table", "fp-lib-table"):
                shutil.copy2(f, out_dir / f.name)
        top = out_dir / top.name
    before = netlist(top)
    errors = erc_errors(top)
    report = {"top": str(top), "sheets": {}}
    if out_dir is not None:
        missing = unreached_libs(out_dir)
        if missing:
            report["copy_libs_missing"] = missing
            report["copy_note"] = COPY_NOTE
        # the site's copy only: the board's own symbols are its library's to mend
        for path in sheet_files(top):
            if not path.resolve().is_relative_to(out_dir) or from_plan(path.read_text(encoding="utf-8")):
                continue
            try:
                turned = _face_pins_out(path)
            except Exception as exc:  # noqa: BLE001 - a sheet that won't parse is reported below
                report.setdefault("pins_unturned", {})[path.name] = f"{type(exc).__name__}: {exc}"
                continue
            if turned:
                report.setdefault("pins_turned", {})[path.name] = turned
    originals = {p: p.read_text(encoding="utf-8") for p in sheet_files(top)}
    code = 0
    base = 9000
    for path in sheet_files(top):
        name = path.name
        original = path.read_text(encoding="utf-8")
        try:
            if from_plan(original):
                report["sheets"][name] = {"status": "skipped", "why": "drawn from a plan"}
                continue
            sheet = Sheet(path)
            if sheet.has_sheets or sheet.has_bus:
                # its wiring stays, but the boxes should at least fit the page
                turned = unparsed = 0
                if not sheet.hand_drawn():
                    # turn first, so the page is sized to the labels as they
                    # end up: fitted first, esp32c3-node's root went on an A5
                    # with its labels 1 mm too close to the frame to turn, and
                    # they stayed written back over the boxes
                    turned, unparsed = _face_labels(path, frame=False)
                    _fit(path)
                    # then any the fit left clear of the frame
                    more, _ = _face_labels(path)
                    turned += more
                    if diff_netlists(before, netlist(top)):
                        path.write_text(original, encoding="utf-8")
                        turned = 0
                report["sheets"][name] = {"status": "skipped", "why": "has sheet boxes or buses"}
                justified = _justify_sheet(path, top, before)
                if justified:
                    report["sheets"][name]["labels_justified"] = justified
                if turned:
                    report["sheets"][name]["labels_turned"] = turned
                if unparsed:
                    report["sheets"][name]["labels_unparsed"] = unparsed
                if out_dir is not None:
                    # the site's copy only, as on a wired sheet below
                    moved = _settle_wired_text(path, top, before)
                    if moved:
                        report["sheets"][name]["text_moved"] = moved
                continue
            if not [s for s in sheet.syms if not s.is_power]:
                report["sheets"][name] = {"status": "skipped", "why": "no parts"}
                continue
            if sheet.hand_drawn():
                report["sheets"][name] = {"status": "skipped", "why": "already wired"}
                justified = _justify_sheet(path, top, before)
                if justified:
                    report["sheets"][name]["labels_justified"] = justified
                front = None
                if out_dir is not None:
                    # the site's copy only: the board's own source keeps its
                    # wiring, its paper and its text
                    front, base = _front_redrawn(path, top, before, base, errors)
                if front:
                    del report["sheets"][name]["why"]
                    report["sheets"][name].update(front)
                elif out_dir is not None:
                    onto = _onto_page(path, top, before)
                    if onto:
                        report["sheets"][name]["paper"] = onto
                    # turned first: a loop wired onto its drain would hold it
                    flipped = _flip_wired_parts(path, top, before)
                    if flipped:
                        report["sheets"][name]["turned_upright"] = flipped
                    loops = _wire_label_loops(path, top, before)
                    if loops:
                        report["sheets"][name]["loops_wired"] = loops
                    paper, moved = _repack_and_settle(path, top, before)
                    if paper:
                        report["sheets"][name]["paper"] = paper
                    if moved:
                        report["sheets"][name]["text_moved"] = moved
                    anew, base = _wired_redrawn(path, top, before, base, errors, original)
                    if anew and anew.get("status") == "redrawn":
                        report["sheets"][name] = anew
                    elif anew:
                        report["sheets"][name].update(anew)
                continue
            rep, base = _redraw_sheet(path, top, before, base, out_dir is not None)
            report["sheets"][name] = rep
            if out_dir is not None:
                split, base = _split_if_forward(path, top, before, original, rep, base, errors)
                if split:
                    # its second unit adds a stamp of its own to the part's
                    # entry, so the sheets after this one are held to that
                    report["sheets"][name], before = split
                titled = _title_blocks(path, top, before)
                if titled:
                    report["sheets"][name]["titles"] = titled
        except Exception as exc:  # noqa: BLE001 - the original goes back, whatever broke
            path.write_text(original, encoding="utf-8")
            report["sheets"][name] = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
            code = 1
    now = erc_errors(top)
    if now > errors:
        # netlist the same but ERC worse (a lost no-connect, say): take none of it
        for p, text in originals.items():
            p.write_text(text, encoding="utf-8")
        report["erc"] = f"errors {errors} -> {now}: every sheet restored"
        for v in report["sheets"].values():
            if v["status"] == "redrawn":
                v["status"] = "failed"
        code = 1
    if out_dir is not None:
        fitted = _fit_titles(top, out_dir)
        if fitted:
            report["titles_fitted"] = fitted
    return report, code


PIN_TEXT_DRAWN = 3     # polylines that make a symbol a drawing, not a box
PIN_NUM_LONG = 2.0     # a number wider than this many pin lengths overruns


def _crowded_pin_text(text: str) -> list[tuple[int, str]]:
    """Where the pin text of a sheet's embedded symbols prints over the
    symbol: names on a drawn part of three pins or more (pd-trigger's
    BC847BS printed E, B, C across its transistors, the DIP switch A1-A6
    across its levers), and numbers too long for the pin (USB4105's
    "A1-B12" ran into its own GND name). Returns (offset, text) inserts."""
    import schlib
    b0, b1 = schlib._body(text)
    lib = next((f for f in schlib._forms(text, b0, b1) if f[0] == "lib_symbols"),
               None)
    if lib is None:
        return []
    out = []
    for head, s0, s1 in schlib._forms(text, lib[1] + 1, lib[2] - 1):
        if head != "symbol":
            continue
        block = text[s0:s1]
        if re.search(r"\(power\b", block):
            continue
        pins = re.findall(r'\(pin \S+ \S+\s*\(at [^)]*\)\s*\(length (-?[\d.]+)\)'
                          r'.*?\(name "((?:[^"\\]|\\.)*)".*?\(number "((?:[^"\\]|\\.)*)"'
                          r'\s*\(effects\s*\(font\s*\(size (-?[\d.]+)', block, re.S)
        if len(pins) < 3:
            continue
        inner = list(schlib._forms(text, s0 + 1, s1 - 1))
        top_ = {f[0]: f for f in inner}
        add = []
        named = any(nm not in ("", "~", num) for _l, nm, num, _s in pins)
        pn = top_.get("pin_names")
        if named and block.count("(polyline") >= PIN_TEXT_DRAWN and not (
                pn and re.search(r"\(hide yes\)|\bhide\b", text[pn[1]:pn[2]])):
            add.append("pin_names")
        long_ = any(len(num) * float(sz) * 0.9 > PIN_NUM_LONG * float(ln)
                    for ln, _nm, num, sz in pins)
        pu = top_.get("pin_numbers")
        if long_ and not (pu and re.search(r"\(hide yes\)|\bhide\b", text[pu[1]:pu[2]])):
            add.append("pin_numbers")
        for k in add:
            f = top_.get(k)
            if f is None:
                at = inner[0][1] if inner else s1 - 1
                out.append((at, f"({k} (hide yes)) "))
            else:
                out.append((f[2] - 1, " (hide yes)"))
    return out


def _hide_crowded_pin_text(path: Path, top: Path, before) -> int:
    """On the site's copy, hide what _crowded_pin_text finds; undone if
    the netlist moves or a schem_lint count rises. Returns forms changed."""
    import schem_lint as lint     # it imports this module: here, not at the top
    text = path.read_text(encoding="utf-8")
    edits = _crowded_pin_text(text)
    if not edits:
        return 0
    new = text
    for at, s in sorted(edits, reverse=True):
        new = new[:at] + s + new[at:]
    cli = _cli()
    was = _measure(lint, path, cli)
    path.write_text(new, encoding="utf-8")
    now = _measure(lint, path, cli)
    if diff_netlists(before, netlist(top)) or any(
            v > was[k] for k, v in now.items() if isinstance(v, int)):
        path.write_text(text, encoding="utf-8")
        return 0
    return len(edits)


JOG_STEPS = (2.54, -2.54, 5.08, -5.08, 1.27, -1.27, 3.81, -3.81)  # mm a run tries
JOG_MAX = 12             # gaps one sheet tries at most: linux-computer's soc needs 9

_WIRE_FORM = re.compile(r'\(wire \(pts \(xy ([-\d.]+) ([-\d.]+)\) \(xy ([-\d.]+) ([-\d.]+)\)\)')
_JUNCTION_AT = re.compile(r'\(junction \(at ([-\d.]+) ([-\d.]+)\)')


def _jog_tries(text: str, run: tuple, stem: str) -> list[str]:
    """Texts with the straight wire RUN (x0, y0, x1, y1) shifted across its
    length by each JOG_STEPS: a wire that meets an end at a right angle
    stretches or shrinks to follow it, a junction there moves with it, and
    anything else at an end (a pin, a label, a wire in line) keeps a short
    stub back to the old point."""
    x0, y0, x1, y1 = run
    across = 0 if x0 == x1 else 1          # the axis the run moves along
    ends = [(x0, y0), (x1, y1)]
    wires = [(m, tuple(float(v) for v in m.groups())) for m in _WIRE_FORM.finditer(text)]
    me = [m for m, w in wires if {w[:2], w[2:]} == set(ends)]
    if len(me) != 1:
        return []
    out = []
    for d in JOG_STEPS:
        def moved(p):
            q = list(p)
            q[across] = round(q[across] + d, 4)
            return tuple(q)
        edits = []                         # (start, end, new text)
        stubs = []
        ok = True
        for end in ends:
            pulled = False
            for m, w in wires:
                if m is me[0]:
                    continue
                for k, (a, b) in enumerate((w[:2], w[2:])):
                    if (a, b) != end:
                        continue
                    other = w[2:] if k == 0 else w[:2]
                    if other[1 - across] != end[1 - across]:
                        continue           # in line with the run: keep, stub it
                    new_end = moved(end)
                    if (new_end[across] - other[across]) * (end[across] - other[across]) <= 0:
                        ok = False         # the arm would vanish or flip
                        break
                    pts = (new_end, other) if k == 0 else (other, new_end)
                    edits.append((m.start(), m.end(),
                                  f'(wire (pts (xy {fmt(pts[0][0])} {fmt(pts[0][1])}) '
                                  f'(xy {fmt(pts[1][0])} {fmt(pts[1][1])}))'))
                    pulled = True
                if not ok:
                    break
            if not ok:
                break
            for j in _JUNCTION_AT.finditer(text):
                if (float(j.group(1)), float(j.group(2))) == end:
                    n = moved(end)
                    edits.append((j.start(), j.end(), f'(junction (at {fmt(n[0])} {fmt(n[1])})'))
            if not pulled or any((float(j.group(1)), float(j.group(2))) == end
                                 for j in _JUNCTION_AT.finditer(text)):
                n = moved(end)
                stubs.append(f'(wire (pts (xy {fmt(end[0])} {fmt(end[1])}) (xy {fmt(n[0])} {fmt(n[1])})) '
                             f'(stroke (width 0) (type default)) (uuid "{_uuid(stem, d, end)}"))')
        if not ok:
            continue
        a, b = moved(ends[0]), moved(ends[1])
        edits.append((me[0].start(), me[0].end(),
                      f'(wire (pts (xy {fmt(a[0])} {fmt(a[1])}) (xy {fmt(b[0])} {fmt(b[1])}))'))
        new = text
        for s, e, t in sorted(edits, reverse=True):
            new = new[:s] + t + new[e:]
        if stubs:
            m = new.rfind("(sheet_instances")
            k = m if m >= 0 else new.rstrip().rfind(")")
            new = new[:k] + "\n\t".join(stubs) + "\n\t" + new[k:]
        out.append(new)
    return out


def _jog_gaps(path: Path, top: Path, before) -> int:
    """On the site's copy, two runs of different nets in one line with a
    short empty gap between (a schem_lint gap_wires) read as one wire:
    pd-trigger's CFG1 and CFG3 ran down one line either side of SW1's CFG2,
    as if CFG2 crossed a single wire. Shift one of the two runs off the line,
    a step at a time; each try is undone if the netlist moves or any count
    rises, and kept only if gap_wires falls. Returns the gaps closed."""
    import schem_lint as lint     # it imports this module: here, not at the top
    text = path.read_text(encoding="utf-8")
    cli = _cli()
    was = _measure(lint, path, cli)
    cur = was
    done = 0
    seen: set = set()
    for _step in range(JOG_MAX):
        gaps = [g for g in cur["examples"]["gap_wires"] if g not in seen]
        if not gaps:
            break
        g = gaps[0]
        seen.add(g)
        base = path.read_text(encoding="utf-8")
        wires = [tuple(float(v) for v in m.groups()) for m in _WIRE_FORM.finditer(base)]
        vert = g[0] == g[2]
        runs = []
        for w in wires:                    # the two runs whose far ends the gap names
            a, b = (w[:2], w[2:]) if (w[1] if vert else w[0]) <= (w[3] if vert else w[2]) else (w[2:], w[:2])
            if a == (g[0], g[1]) or b == (g[2], g[3]):
                if (a[0] == b[0]) == vert:
                    runs.append((*a, *b))
        hit = False
        for run in runs:
            for new in _jog_tries(base, run, f"{path.name}/jog/{run}"):
                path.write_text(new, encoding="utf-8")
                if diff_netlists(before, netlist(top)):
                    continue
                got = _measure(lint, path, cli)
                if got["gap_wires"] < cur["gap_wires"] and not any(
                        v > was[n] for n, v in got.items()
                        if isinstance(v, int) and n != "gap_wires"):
                    cur, hit = got, True
                    done += 1
                    break
            if hit:
                break
        if not hit:
            path.write_text(base, encoding="utf-8")
    if done:
        _fit(path)
        if diff_netlists(before, netlist(top)) or any(
                v > was[n] for n, v in _measure(lint, path, cli).items() if isinstance(v, int)):
            path.write_text(text, encoding="utf-8")
            return 0
    return done


def _shortcut(text, chain, pins, fixed, stem):
    """Replace one unbranched excursion. Let a tee slide along the remaining
    wire, leaving the old tee as an ordinary bend. Carry a local name along."""
    edges = {frozenset((a, b)) for a, b in zip(chain, chain[1:])}
    edits, kept, removed = [], [], set()
    for m in _WIRE_FORM.finditer(text):
        w = tuple(map(float, m.groups()))
        pair = w[:2], w[2:]
        if frozenset(pair) in edges:
            edits.append((m.start(), _close(text, m.start()), ""))
            removed.update(_run_cells(*map(cell, pair)))
        else:
            kept.append(pair)
    if len(edits) != len(edges):
        return
    a, b = cell(chain[0]), cell(chain[-1])
    if a not in pins:
        a, b = b, a
    if a not in pins:
        return
    occupied = {c for w in kept for c in _run_cells(*map(cell, w))}
    ends = [cell(p) for w in kept for p in w]
    targets = {b}
    if b not in pins and ends.count(b) == 2:
        for w in kept:
            if b in map(cell, w):
                targets.update(c for c in map(cell, w) if ends.count(c) == 2 and c not in pins)
    box = (min(a[0], b[0])-4, min(a[1], b[1])-4, max(a[0], b[0])+4, max(a[1], b[1])+4)
    run = _loop_route({a}, targets, {}, pins, {}, fixed | occupied, set(), box)
    if not run or len(run) >= len(removed):
        return
    if run[-1] != b:
        for m in _JUNCTION_AT.finditer(text):
            if cell(tuple(map(float, m.groups()))) == b:
                edits.append((m.start(), _close(text, m.start()), ""))
    forms_ = _loop_forms(run, {run[-1]} if run[-1] != b else set(), {}, stem)
    for i, j, _name, at in _label_spans(text):
        if at:
            x, y = float(at.group(1)), float(at.group(2))
            if cell((x, y)) in removed - occupied - set(run):
                legs = [(u, v) for u, v in _loop_legs(run) if u[1] == v[1]]
                if not legs:
                    return
                u, v = max(legs, key=lambda leg: abs(leg[0][0] - leg[1][0]))
                nx, ny = pos(min(u, v))
                nx += G
                edits.append((i, j, _shift_form(text[i:j], nx - x, ny - y)))
    for i, j, sub in sorted(edits, reverse=True):
        text = text[:i] + sub + text[j:]
    k = text.rstrip().rfind(")")
    return text[:k] + "\n".join(forms_) + "\n" + text[k:]


def _shortcut_variants(sheet, chain, pins, fixed):
    """If a bend crowds the approach to a tee, try shifting the adjacent
    elbow by one pin pitch. Only move a leg with a free bend at each end."""
    yield sheet.text
    tips = [cell(p) for w in sheet.wires for p in w]
    anchors = {cell(p) for _, p in _Drawn(sheet).labels}
    for end in (chain[0], chain[-1]):
        if cell(end) in pins:
            continue
        for wire in sheet.wires:
            if len(wire) != 2 or any(p in chain for p in wire):
                continue
            a, b = map(cell, wire)
            if any(c in pins or tips.count(c) != 2 for c in (a, b)):
                continue
            if min(math.dist(cell(end), c) for c in (a, b)) > 10:
                continue
            for trial in _jog_tries(sheet.text, (*wire[0], *wire[1]), sheet.path.name)[:2]:
                added = set(_WIRE_FORM.findall(trial)) - set(_WIRE_FORM.findall(sheet.text))
                carried = anchors & set(_run_cells(a, b))
                clear = True
                for leg in added:
                    xy = tuple(map(float, leg))
                    cells = _run_cells(cell(xy[:2]), cell(xy[2:]))
                    carried.difference_update(cells)
                    if (set(cells) - pins) & fixed:
                        clear = False
                if clear and not carried:
                    yield trial


def _port_cells(sheet: Sheet) -> set:
    """The cells each port's arrow and name cover, its tip left out: that is
    where its own wire ends. A run routed by the parts alone was drawn through
    the arrow of the port beside it (fmcw-radar io: I2C_SCL through I2C_SDA),
    and the way round was never tried."""
    import schem_lint as lint     # it imports this module: here, not at the top

    out = set()
    for kind in ("hierarchical_label", "global_label"):
        for lb in sr._kids(sheet.root, kind):
            at = sr._nums(sr._kid(lb, "at"))
            size, _thick, _just, hidden = sr._effects(lb)
            if hidden or len(at) < 2:
                continue
            dx, dy = {0: (1, 0), 90: (0, -1), 180: (-1, 0), 270: (0, 1)}[
                int(at[2] if len(at) > 2 else 0) % 360]
            x, y = cell(at[:2])
            long = size[0] * lint.PORT_NAME + ink_w(str(sr._tok(lb[1])))
            out |= {(x + dx * i, y + dy * i) for i in range(1, math.ceil(long / G) + 1)}
    return out


def _shorten_detours(path: Path, top: Path, before) -> int:
    """Bound the search on busy pages. Keep only a shorter drawing with
    every net unchanged and no other lint count higher, including mark_stray."""
    import schem_lint as lint

    sheet = Sheet(path)
    pins = [s.pin_page(p) for s in sheet.syms for p in s.visible_pins()]
    paths = []
    lint.detours(sheet.wires, pins, paths)
    if not paths:
        return 0
    fixed = _loop_fixed(path) | _port_cells(sheet)
    for sym in sheet.syms:
        if sym.is_power:
            x, y, u, v = sym.body_box()
            fixed.update(_cells_of((x - G, y, u + G, v)))
    pc = set(map(cell, pins))
    was = lint.measure(path, _cli())
    done = 0
    for chain in paths[:4]:
        if any(pos(cell(p)) != p for p in chain):
            continue
        for i, base in enumerate(_shortcut_variants(sheet, chain, pc, fixed)):
            if i >= 5:
                break
            trial = _shortcut(base, chain, pc, fixed, f"{path.name}-short-{chain[0]}")
            if trial is None:
                continue
            path.write_text(trial, encoding="utf-8")
            _settle_wired_text(path, top, before)
            got = lint.measure(path, _cli())
            if (got["detours"] < was["detours"]
                    and all(v <= was[k] for k, v in got.items() if isinstance(v, int))
                    and not diff_netlists(before, netlist(top))):
                sheet = Sheet(path)
                was = got
                done += 1
                break
            path.write_text(sheet.text, encoding="utf-8")
    return done


SEAT_ROOM = 12       # cells from the wire a walled-in part may be seated by
SEAT_TRIES = 6       # places tried for it, each a text pass and a lint run
SEAT_APART = 3       # cells between two places of one turn worth trying apart


def _series_ends(sheet: Sheet, items: list) -> list[tuple]:
    """The parts _seat_series may move, as (the part, its pin tied by name
    alone, that name, its other pin, the two-pin part and pin that one joins,
    the items its two nets' wires and labels are): R1 of mains-psu, a bleed
    resistor in line with R2 whose far end said AC_LF beside a wall of wires."""
    d = _Drawn(sheet)
    piece, names = _parts(d.wires, d.joints, [p[0] for p in d.pins], d.labels)
    on = defaultdict(list)       # piece -> (symbol index, cell) of its pins
    for c, i, _n, _pw in d.pins:
        on[piece[c]].append((i, c))
    said = defaultdict(set)      # local name -> its pieces
    for p, ns in names.items():
        for n in ns:
            said[n].add(p)
    other = {cell(it[2][0]) for it in items
             if it[0] in ("global_label", "hierarchical_label", "no_connect")}
    out = []
    for i, s in enumerate(sheet.syms):
        if s.is_power or not passive_like(s):
            continue
        for a, b in (s.visible_pins(), s.visible_pins()[::-1]):
            ca, cb = cell(s.pin_page(a)), cell(s.pin_page(b))
            pa, pb = piece[ca], piece[cb]
            if pa == pb or len(on[pa]) != 1 or len(on[pb]) != 2 or len(names[pa]) != 1:
                continue
            name = next(iter(names[pa]))
            if (_GND.search(name) or _RAIL.search(name)) and not _NOT_RAIL.search(name):
                continue
            if len(said[name]) != 2 or any(len(said[n]) > 1 for n in names[pb]):
                continue
            if any(piece.get(c) in (pa, pb) for c in other):
                continue
            # two pins on one spot, with no wire between, leave none to join
            j, cj = next((x for x in on[pb] if x[1] != cb), (i, cb))
            t = sheet.syms[j]
            if j == i or t.is_power or not passive_like(t):
                continue
            mine = {k for k, it in enumerate(items) if it[0] in ("wire", "junction", "label")
                    and piece.get(cell(it[2][0])) in (pa, pb)}
            out.append((s, a, name, b, t, cj, mine))
    return out


def _seat_form(sheet: Sheet, item, at: tuple, texts: dict):
    """A two-pin part's text at AT (x, y, angle), its shown fields set beside
    it upright, above and below it level, and the boxes of those fields."""
    s = item[4]
    form = _shift_form(sheet.text[item[1][0]:item[1][1]], at[0] - s.at[0], at[1] - s.at[1])
    cut = form.find("(property")
    form = _AT.sub(f"(at {fmt(at[0])} {fmt(at[1])} {fmt(at[2])})", form[:cut], count=1) + form[cut:]
    x0, y0, x1, y1 = s.body_box(at)
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    level = s.pin_out(s.visible_pins()[0], at)[1] == 0
    boxes = []
    for k, (field, value) in enumerate(texts.items()):
        w = ink_w(value)
        if level:
            x, y = mx, (y0 - TEXT_H if k == 0 else y1 + TEXT_H)
        else:
            x, y = x1 + G + w / 2, my + (k - (len(texts) - 1) / 2) * 2 * G
        form = _rewrite_property(form, field, value, (x, y), None, False, at[2])
        boxes.append((x - w / 2, y - TEXT_H / 2, x + w / 2, y + TEXT_H / 2))
    return form, boxes


def _name_spots(run: list, name: str) -> list[tuple]:
    """Where NAME's label can stand on a run of cells, (cell, angle, its
    ink), those whose words lie along the wire they name first."""
    w = ink_w(name)
    out = []
    for a, b in _loop_legs(run):
        long = math.dist(a, b) * G >= w
        for c in _run_cells(a, b):
            x, y = pos(c)
            if a[1] == b[1]:
                for ang, x0 in ((0, x), (180, x - w)):
                    whole = min(a[0], b[0]) * G <= x0 and x0 + w <= max(a[0], b[0]) * G
                    out.append((not (long and whole), c, ang, (x0, y - 1.9, x0 + w, y - 0.3)))
            else:
                for ang, y0 in ((90, y - w), (270, y)):
                    out.append((2, c, ang, (x - 1.9, y0, x - 0.3, y0 + w)))
    return [o[1:] for o in sorted(out, key=lambda o: o[0])]


def _seat_series(path: Path, top: Path, before) -> list[str]:
    """On the site's copy of a drawn sheet, a two-pin part in line with
    another, its far end tied to a wire of the sheet by a name alone because
    no run reaches it, moves (and turns) to a clear place by that wire, and
    both its ends are wired: mains-psu's R1, the second of two bleed resistors
    across C2, stood under R2 between two uprights with AC_LF on its far pin,
    so a reader had to look for the name to see what it bled. The place with
    the least wire wins. Kept only when the netlist holds and no schem_lint
    count rises. Returns the parts moved."""
    import schem_lint as lint     # it imports this module: here, not at the top

    done: list = []
    got = _sheet_items(path)
    if got is None:
        return done
    for ref in [c[0].ref for c in _series_ends(*got)]:
        sheet, items = _sheet_items(path)
        cand = next((c for c in _series_ends(sheet, items) if c[0].ref == ref), None)
        page = _paper_size(sheet.root)
        if cand is None or page is None:
            continue
        s, a, name, b, t, tc, mine = cand
        me = next(it for it in items if it[4] is s)
        d0 = next((x for x in sr.Sheet(path).symbols
                   if x["ref"] == s.ref and x["unit"] == s.unit), None)
        texts = {f: p["value"] for f, p in (d0["props"].items() if d0 else ())
                 if not p["hidden"] and p["at"] is not None and p["value"]}
        if not texts or len(texts) > 2:
            continue
        labels = [re.match(r'\(label "((?:[^"\\]|\\.)*)"', sheet.text[slice(*items[k][1])])
                  for k in mine if items[k][0] == "label"]
        kept = [(m.group(1), m.string) for m in labels if m and m.group(1) != name]
        text = sheet.text
        for x, y in sorted((it[1] for k, it in enumerate(items) if k in mine or it is me),
                           reverse=True):
            text = _cut_span(text, x, y)
        try:
            path.write_text(text, encoding="utf-8")
            fit = _seats(path, page, me, a, b, name, t, tc, texts, kept[:1], sheet)
            best = None
            was = None
            for cost, new in fit[:SEAT_TRIES]:
                if best is not None and cost >= best[0]:
                    break
                if was is None:
                    path.write_text(sheet.text, encoding="utf-8")
                    was = _measure(lint, path, _cli())
                path.write_text(new, encoding="utf-8")
                if diff_netlists(before, netlist(top)):
                    continue
                _settle_wired_text(path, top, before)
                now = _measure(lint, path, _cli())
                if all(v <= was[k] for k, v in now.items() if isinstance(v, int)):
                    best = (cost, path.read_text(encoding="utf-8"))
        finally:
            path.write_text(sheet.text, encoding="utf-8")
        if best is not None:
            path.write_text(best[1], encoding="utf-8")
            done.append(ref)
    return done


def _seats(path: Path, page: tuple, me, a, b, name: str, t: Sym, tc: tuple,
           texts: dict, kept: list, src: Sheet) -> list[tuple]:
    """_seat_series' places on PATH, the sheet without the part and its two
    nets: (what the wire costs, the sheet's text), the least first."""
    import schem_lint as lint     # it imports this module: here, not at the top

    s = me[4]
    sheet = Sheet(path)
    d = _Drawn(sheet)
    pin_cells = [p[0] for p in d.pins]
    piece, _names = _parts(d.wires, d.joints, pin_cells, [])
    # a wire's middle is a piece of its own to _parts: here the run may land on it
    through: dict = defaultdict(set)
    for w in d.wires:
        for u, v in zip(w, w[1:]):
            for c in _run_cells(cell(u), cell(v)):
                through[c].add(piece[cell(u)])
    piece.update((c, next(iter(ps))) for c, ps in through.items() if len(ps) == 1)
    names = defaultdict(set)
    for n, at in d.labels:
        names[piece.get(cell(at))].add(n)
    names.pop(None, None)
    goal = {c for c, p in piece.items() if name in names.get(p, ())}
    if not goal:
        return []
    wires, stops, near = _wire_maps(d, piece, pin_cells)
    ws = _loop_words(path)
    fixed = _loop_fixed(path) | _loop_marks(sheet, ws)
    full, _own = _loop_blocked(path, "", ws, d, fixed)
    # the neighbour's own name and value may step aside for the new run:
    # _settle_wired_text moves them, or the lint gate refuses the place
    own = {t.ref, t.value}
    x0, y0, x1, y1 = t.body_box()
    by_t = sr.box(x0 - 2 * WIRED_REACH, y0 - WIRED_REACH, x1 + 2 * WIRED_REACH, y1 + WIRED_REACH)
    easy, _own = _loop_blocked(path, "", [w for w in ws if not (
        w[4] in own and by_t.intersects(sr.box(*w[:4])))], d, fixed)
    line = set(_run_cells(*[cell(t.pin_page(p)) for p in t.visible_pins()]))
    # in line with a wire's end, a new run would read as that wire going on
    # (schem_lint's gap_wires): it keeps out of the gap, up to a drawn part
    far = math.ceil(lint.GAP_MM / G)
    for w in d.wires:
        for u, v in ((w[1], w[0]), (w[-2], w[-1])):
            (ux, uy), (vx, vy) = cell(u), cell(v)
            step = ((vx > ux) - (vx < ux), (vy > uy) - (vy < uy))
            for k in range(1, far + 1):
                c = (vx + k * step[0], vy + k * step[1])
                if c in fixed or c in wires or 0 not in step:
                    break
                near[c].add((piece[(vx, vy)], "v" if step[0] == 0 else "h"))
    ends = defaultdict(int)
    for w in d.wires:
        ends[cell(w[0])] += 1
        ends[cell(w[-1])] += 1
    for c in pin_cells:
        ends[c] += 1
    frame = (math.ceil(lint.FRAME / G), math.ceil(lint.FRAME / G),
             math.floor((page[0] - lint.FRAME) / G), math.floor((page[1] - lint.FRAME) / G))

    def on_page(cs) -> bool:
        return all(frame[0] <= x <= frame[2] and frame[1] <= y <= frame[3]
                   and not (x * G > page[0] - lint.TITLE_W and y * G > page[1] - lint.TITLE_H)
                   for x, y in cs)

    gx = [c[0] for c in goal] + [tc[0]]
    gy = [c[1] for c in goal] + [tc[1]]
    box = (min(gx) - LOOP_ROOM, min(gy) - LOOP_ROOM, max(gx) + LOOP_ROOM, max(gy) + LOOP_ROOM)
    close = {(x + i, y + j) for x, y in goal for i in range(-SEAT_ROOM, SEAT_ROOM + 1)
             for j in range(-SEAT_ROOM, SEAT_ROOM + 1) if abs(i) + abs(j) <= SEAT_ROOM}
    spots = []
    for ang in (0, 90, 180, 270):
        zero = (0.0, 0.0, ang)
        pa, pb = s.pin_page(a, zero), s.pin_page(b, zero)
        for c in close:
            at = (c[0] * G - pa[0], c[1] * G - pa[1], ang)
            cb = cell((pb[0] + at[0], pb[1] + at[1]))
            # no run can be shorter than the way straight there
            least = min(abs(c[0] - x) + abs(c[1] - y) for x, y in goal) \
                + abs(cb[0] - tc[0]) + abs(cb[1] - tc[1])
            if least <= LOOP_SHORT:
                spots.append((least, ang, c, cb, at))
    held = full | set(wires) | set(pin_cells)
    # the cells a run could come from at all, so a place walled off from
    # either end is dropped without a search of its own
    shut = easy | set(wires) | stops

    def reach(from_: set, bar: set) -> set:
        seen, todo = set(from_), list(from_)
        while todo:
            x, y = todo.pop()
            for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if n not in seen and n not in bar and box[0] <= n[0] <= box[2] \
                        and box[1] <= n[1] <= box[3]:
                    seen.add(n)
                    todo.append(n)
        return seen

    to_a, to_b = reach(goal, shut), reach({tc}, shut | line)
    out: list = []
    for least, _ang, ca, cb, at in sorted(spots):
        if len(out) >= SEAT_TRIES and least >= sorted(o[0] for o in out)[SEAT_TRIES - 1]:
            break
        if ca not in to_a or cb not in to_b:
            continue
        body = _cells_of(s.body_box(at)) | set(_run_cells(ca, cb))
        if body & held or not on_page(body):
            continue
        form, boxes = _seat_form(src, me, at, texts)
        said = set().union(*(_cells_of(bx) for bx in boxes))
        if not on_page(said):
            continue
        # its own name may start on something: the text pass moves it too
        tight = bool(said & held)
        run_a = None
        for keep in ((full, body | said), (easy, body)):
            if tight and keep[0] is full:
                continue
            blocked = keep[0] | keep[1]
            run_a = _loop_route({ca}, goal, wires, stops - goal, near, blocked,
                                {piece[c] for c in goal}, box, LOOP_SHORT)
            if run_a is not None:
                break
        if run_a is None:
            continue
        # the second run keeps off the first as off any wire
        w2, near2 = dict(wires), defaultdict(set, {k: set(v) for k, v in near.items()})
        for u, v in _loop_legs(run_a):
            o = "h" if u[1] == v[1] else "v"
            for c in _run_cells(u, v):
                w2[c] = {o}
                for dd in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    near2[(c[0] + dd[0], c[1] + dd[1])].add((None, o))
        for blocked in ((full | body | said, easy | body) if not tight else (easy | body,)):
            run_b = _loop_route({cb}, {tc}, w2, stops - {tc}, near2, blocked | line,
                                set(), box, LOOP_SHORT)
            if run_b is not None:
                break
        if run_b is None or not on_page(set(run_a) | set(run_b)):
            continue
        # a name goes on the new run where its words are clear
        forms_ = [form]
        if kept:
            bare = (blocked | set(w2)) - {cb}
            legs = set(run_b)
            spot = next(((c, turn) for c, turn, ink in _name_spots(run_b, kept[0][0])
                         if not (_cells_of(ink, 0.2) - {c}) & (bare | legs)), None)
            if spot is None:
                continue
            forms_.append(_turn_label(_AT.sub(
                f"(at {fmt(spot[0][0] * G)} {fmt(spot[0][1] * G)} 0)", kept[0][1], count=1), spot[1]))
        stem = f"{path.name}/seat/{s.ref}"
        forms_ += _loop_forms(run_a, wires, ends, stem + "/a")
        forms_ += _loop_forms(run_b, {}, {}, stem + "/b")
        cost = sum(len(r) - 1 + LOOP_BEND * (len(_loop_legs(r)) - 1) for r in (run_a, run_b)) + LOOP_BEND * tight
        if any(o[2][1] == at[2] and max(abs(o[2][0][0] - ca[0]), abs(o[2][0][1] - ca[1])) < SEAT_APART
               and o[0] <= cost for o in out):
            continue
        m = sheet.text.rfind("(sheet_instances")
        cutat = m if m >= 0 else sheet.text.rstrip().rfind(")")
        out.append((cost, sheet.text[:cutat] + "\n\t".join(forms_) + "\n\t" + sheet.text[cutat:],
                    (ca, at[2])))
    return [o[:2] for o in sorted(out, key=lambda o: o[0])]


def _site_wire_redrawn(path: Path, top: Path, before, rep: dict) -> None:
    """After a redraw, on the site's copy: wire the label-only ties that
    have a clear run, repack and settle the text, as on a drawn sheet. Each
    pass undoes itself if the netlist moves or a schem_lint count rises;
    if anything still differs at the end the redraw alone stays."""
    redrawn = path.read_text(encoding="utf-8")
    try:
        # first: the text it hides frees room for the runs after
        hidden = _hide_crowded_pin_text(path, top, before)
        if hidden:
            rep["pin_text_hidden"] = hidden
        gathered = _gather_islands(path, top, before)
        if gathered:
            rep["groups_gathered"] = gathered
        lifted = _lift_feet(path, top, before)
        if lifted:
            rep["groups_lifted"] = lifted
        pulled = _pull_tails(path, top, before, rep.get("tucked", ()))
        if pulled:
            rep["tails_pulled"] = pulled
        reseated = _reseat_marks(path, top, before)
        if reseated:
            rep["marks_reseated"] = reseated
        # while the groups are still small: wired up, they no longer move
        flow = _flow_rows(path, top, before)
        if flow:
            rep["flow_rows"], rep["paper"] = flow
        # a redraw's labels already read well: wire only the short ties,
        # a long run across the page reads worse than the label it replaces
        loops = _wire_label_loops(path, top, before, LOOP_SHORT, LOOP_NEAR)
        if loops:
            rep["loops_wired"] = loops
        # a name said twice on one node reads as two nets: say it once
        twins = _drop_label_twins(path, top, before)
        if twins:
            rep["twins_dropped"] = twins
        # repack before the rail ties too: a tie run to a part left far off
        # (pd-trigger's J2 at the page's foot) joins it to the main group,
        # which then can't move, and its long way round blocks the smaller page
        paper = _repack_wired(path, top, before)
        if paper:
            # a tied block repacked beside its partner (pd-trigger's D5 and
            # D2 by Q1) leaves short ties the first round found too long
            more = _wire_label_loops(path, top, before, LOOP_SHORT, LOOP_NEAR)
            if more:
                rep["loops_wired"] = rep.get("loops_wired", []) + more
        rails = _wire_rail_ties(path, top, before, drawn=bool(rep.get("power_path")))
        if rails:
            rep["rails_wired"] = rails
        # the blocks spread over empty columns read as islands: close them,
        # then the repack may find the smaller paper
        closed = _close_gaps(path, top, before)
        if closed:
            rep["gaps_closed"] = closed
        repacked = _repack_wired(path, top, before)
        if closed or repacked:
            # blocks closed up or repacked this late leave short ties the
            # rounds above found too long: rf-de-20m's hk sheet, its note one
            # block too tall for the first repack, lost the buck's FB wire
            more = _wire_label_loops(path, top, before, LOOP_SHORT, LOOP_NEAR)
            if more:
                rep["loops_wired"] = rep.get("loops_wired", []) + more
        paper = repacked or paper
        if paper:
            rep["paper"] = paper
        # the repack can stretch a wired tie into a long spur: pull again
        late = _pull_tails(path, top, before, rep.get("tucked", ()))
        if late:
            rep["tails_pulled"] = rep.get("tails_pulled", []) + late
        # a zero-ohm link left at the end of a long supply spur (pd-trigger's
        # R14 under VBUS) goes beside the loads its output labels feed
        seated = _seat_supply(path, top, before)
        if seated:
            rep["supply_seated"] = seated
        # the labels a supply link's output feeds within reach become drawn
        # rails (pd-trigger's VIND: R13, R10, R8 and R2A tied by name alone),
        # seated or not: a link already given its own power symbol keeps no
        # spur to seat but its loads are as scattered
        fed = _link_output_names(path, seated or _supply_links(path))
        if fed:
            railed = _wire_label_loops(path, top, before, LOOP_RAIL, LOOP_RAIL, fed)
            if railed:
                rep["loops_wired"] = rep.get("loops_wired", []) + railed
            # a branch lying across the way walls a label in: turn it round
            turned = _turn_fed_branch(path, top, before, fed)
            if turned:
                rep["branches_turned"] = turned
        jogged = _jog_gaps(path, top, before)
        if jogged:
            rep["gaps_jogged"] = jogged
        moved = _settle_wired_text(path, top, before)
        if moved:
            rep["text_moved"] = moved
        shorter = _shorten_detours(path, top, before)
        if shorter:
            rep["shortened"] = shorter
        # a seated supply link shortens its own wires before it is kept
        if shorter or seated:
            if not repacked:
                smaller = _repack_wired(path, top, before, after_shortcut=True)
                if smaller:
                    rep["paper"] = smaller
        if seated:
            # the seated link's moves and that repack can leave two runs
            # in one line that the jog above never saw
            late_jog = _jog_gaps(path, top, before)
            if late_jog:
                rep["gaps_jogged"] = rep.get("gaps_jogged", 0) + late_jog
        # the moves above open ways the first round of rail ties did not
        # have: pd-trigger's J1 to J2, its 5 A path, stayed arrows until its
        # blocks had settled. Last, as a part tied to the rail can't move
        late_rails = _wire_rail_ties(path, top, before, drawn=bool(rep.get("power_path")))
        if late_rails:
            rep["rails_wired"] = rep.get("rails_wired", []) + [
                r for r in late_rails if r not in rep.get("rails_wired", [])]
        # a part in line with another, its far end still a name beside a wall
        # of wires (mains-psu's R1), moves to where that end can be wired
        series = _seat_series(path, top, before)
        if series:
            rep["series_seated"] = series
        # with every wire in place, a power name steps a line of text off the
        # other nets' wires where it can: Q1's GND by the FB_B jog, 1.2 mm off,
        # was still named by all three readers of pd-trigger
        aired = _settle_wired_text(path, top, before, TEXT_H)
        if aired:
            rep["names_aired"] = aired
        if diff_netlists(before, netlist(top)):
            raise LayoutError("netlist changed after the site passes")
    except Exception as exc:  # noqa: BLE001 - fail closed to the redraw
        path.write_text(redrawn, encoding="utf-8")
        for k in ("groups_gathered", "flow_rows", "loops_wired", "paper", "text_moved",
                  "pin_text_hidden", "rails_wired", "tails_pulled", "marks_reseated",
                  "branches_turned",
                  "gaps_jogged", "twins_dropped", "gaps_closed", "groups_lifted", "shortened",
                  "names_aired", "series_seated"):
            rep.pop(k, None)
        rep["site_passes"] = f"undone: {type(exc).__name__}: {exc}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sch", required=True, help="top .kicad_sch")
    ap.add_argument("--out-dir", help="redraw a copy there; default is in place")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    try:
        report, code = run(Path(args.sch), Path(args.out_dir) if args.out_dir else None)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}))
        return 2
    text = json.dumps(report, indent=1)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())

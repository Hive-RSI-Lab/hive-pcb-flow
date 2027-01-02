#!/usr/bin/env python
"""schem_draw.py - draw a schematic the way a person would, from a plan.

schem_layout.py arranges parts by geometry alone, so it can't know that ten
parts are "the battery charger". Here somebody who understands the circuit (an
agent that read the design notes) writes a short plan in Python: which parts
make a section, where they sit, what the section is for, and the sums behind
its values. This module turns the plan into the .kicad_sch:

- every section is a box with a title and a line that says what it does;
- wires stay inside their section, and nets go between sections by name;
- an IC is redrawn as a box with the pins on the sides the plan gives
  (inputs left, outputs right, supply top, ground bottom);
- resistors, capacitors, diodes and transistors take the usual symbols;
- notes, tables and graphs are real KiCad text and lines, so they print sharp.

The plan never states connectivity. Each pin's net is read from the schematic
being redrawn, and whatever a plan leaves open is finished with a label, a
power symbol or a no-connect. The result is written only when kicad-cli's
netlist is the same as before (net names, pins, part stamps) and ERC finds no
more errors and no new wiring warnings, so a plan can be ugly but it can't be
wrong.

A plan is a file with a function draw(p); see docs/drawing-schematics.md. A
schematic of several sheets takes a folder with one plan for each, named like
its sheet, and is checked as a whole from the top sheet down.

  schem_draw.py --sch kicad/b.kicad_sch --list                              # what there is to draw
  schem_draw.py --sch kicad/b.kicad_sch --plan kicad/gen/drawing.py --out-dir OUT --png
  schem_draw.py --sch kicad/b.kicad_sch --plan kicad/gen/drawing.py          # in place
  schem_draw.py --sch kicad/b.kicad_sch --plan kicad/gen/drawing --only power --out-dir OUT --png

Contract (SPEC section 6): argparse, JSON to stdout or --out, exit 0/1/2.
  0 = drawn, netlist identical, no lint findings
  1 = drawn with lint findings, or refused by the gate (see "written")
  2 = internal error / bad plan
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import traceback
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))

import schem_blocks as sb  # noqa: E402
import schem_bus as sbus  # noqa: E402
import schem_layout as sl  # noqa: E402
import schem_refdes as sr  # noqa: E402

U = 2.54                 # one plan unit, mm: the pitch of an IC's pins
C = 1.27                 # the grid everything electrical sits on, mm
LIB = "drawn"            # the board library the redrawn symbols go to
INK = (30, 41, 59)       # body text
MUTED = (92, 104, 122)   # purpose lines, axes
ACCENT = (24, 78, 142)   # titles
FRAME = (120, 134, 156)  # section boxes
OUT = (200, 40, 40)      # the cross on a part that isn't fitted
SUPPLY = (176, 62, 20)   # supplies in a block diagram
SERIES = ((24, 78, 142), (200, 80, 30), (30, 130, 90), (140, 60, 140))
PAPERS = {"A4": (297, 210), "A3": (420, 297), "A2": (594, 420), "A1": (841, 594), "A0": (1189, 841)}
UPRIGHT = {f"{n} portrait": (h, w) for n, (w, h) in PAPERS.items()}      # p.upright(): each as wide as the next size down is
SIZES = {**PAPERS, **UPRIGHT}
MARGIN = 15.24           # page edge to the first box: outside KiCad's frame
GAP = 3.81               # between section boxes
STRETCH = 12.0           # mm a box in a stack may grow to end level with its neighbour
FLAG_ROW = 28            # grid units of power flags in a row, beside the title block
WIDEN, DEEPEN = 0.85, 0.7   # a box grows to the edge of its row only when it nearly reaches it anyway
PAD = 3.81               # inside a section box
NEAR = 0.15              # a word closer than this to a wire's middle line prints joined to it
TITLE_BLOCK = (111.76, 40.64)   # what KiCad's title block takes, bottom right
PAGE = "@page of {}@"      # stands for a sheet's page number until every sheet is placed
ON_PAGES = "@pages at {}@"  # the same for the pages a net goes on to, by each sheet's path
PORT_GAP, PORT_SIZE = 0.8, 1.0      # from a name's end to its page numbers, and their size, mm
PORT_OVER = 2.8            # how far they may reach into a box's margin (PAD)
DIRS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
ROT = {"down": 0, "right": 90, "up": 180, "left": 270}   # first pin at top when 0


class PlanError(RuntimeError):
    """The plan can't be drawn; the message says what to change."""


def q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def f(v: float) -> str:
    return sl.fmt(v)


def text_w(s: str, size: float = 1.27) -> float:
    return max((sl.ink_w(line) for line in s.split("\n")), default=0) * size / 1.27


def text_h(s: str, size: float = 1.27) -> float:
    n = s.count("\n") + 1
    return size + (n - 1) * size * 1.62


def plain(name: str) -> str:
    """A pin name as a plan writes it: ~{CHG} is CHG."""
    return re.sub(r"~\{([^}]*)\}", r"\1", name)


class Pt:
    """A point in a section, in plan units, with the net it is on if known."""

    def __init__(self, x, y, net=None, dir=None):
        self.x, self.y, self.net, self.dir = float(x), float(y), net, dir

    def _to(self, x, y):
        return Pt(x, y, self.net, self.dir)

    def left(self, n=1.0):
        return self._to(self.x - n, self.y)

    def right(self, n=1.0):
        return self._to(self.x + n, self.y)

    def up(self, n=1.0):
        return self._to(self.x, self.y - n)

    def down(self, n=1.0):
        return self._to(self.x, self.y + n)

    def to_x(self, x):
        return self._to(x.x if isinstance(x, Pt) else x, self.y)

    def to_y(self, y):
        return self._to(self.x, y.y if isinstance(y, Pt) else y)

    def out(self, n=1.0):
        """n units on, the way a wire leaves this pin."""
        dx, dy = DIRS[self.dir or "right"]
        return self._to(self.x + dx * n, self.y + dy * n)

    def __repr__(self):
        return f"({self.x:g}, {self.y:g})"


def pt(p) -> Pt:
    return p if isinstance(p, Pt) else Pt(*p)


def cell(p) -> tuple[int, int]:
    """Plan units -> grid steps. A point off the grid would not connect."""
    p = pt(p)
    cx, cy = p.x * 2, p.y * 2
    if abs(cx - round(cx)) > 1e-6 or abs(cy - round(cy)) > 1e-6:
        raise PlanError(f"point {p} is off the half-unit grid")
    return round(cx), round(cy)


# -------------------------------------------------------------------- symbols

def _poly(*pts, w=0.0, fill="none"):
    return ("poly", pts, w, fill)


def _circle(x, y, r, w=0.0, fill="none"):
    return ("circle", (x, y), r, w, fill)


def _arc(a, m, b, w=0.0):
    return ("arc", (a, m, b), w)


T = 0.2032               # a symbol's body line
PIN_ROOM = 1.6           # left of an upright pin, for its number
_LEAD = 3.81             # two-pin parts: pins at +-3.81, as KiCad's own Device parts


def _two(body: float) -> list:
    """Pins 1 (top) and 2 (bottom) of an upright two-pin part."""
    n = _LEAD - body
    return [(0, _LEAD, 270, n), (0, -_LEAD, 90, n)]


def _zigzag():
    pts, n = [(0, 2.54)], 6
    for i in range(n):
        pts.append(((1.016 if i % 2 == 0 else -1.016), 2.54 - (i + 0.5) * 5.08 / n))
    return _poly(*pts, (0, -2.54), w=T)


_COIL = [_arc((0, 2.54 - i * 1.27), (0.635, 1.905 - i * 1.27), (0, 1.27 - i * 1.27), w=T) for i in range(4)]
_TRI = _poly((-1.27, 1.27), (1.27, 1.27), (0, -1.27), (-1.27, 1.27), w=T)     # anode on top
_RAYS = [_poly((1.6, 0.6), (2.9, -0.4), w=0), _poly((2.4, -0.35), (2.9, -0.4), (2.75, 0.1), w=0),
         _poly((1.6, -0.5), (2.9, -1.5), w=0), _poly((2.4, -1.45), (2.9, -1.5), (2.75, -1.0), w=0)]

_LIGHT_IN = [_poly(*((x, y + d) for x, y in q), w=0) for d in (0, -1.143)
             for q in (((-3.429, 1.397), (-1.905, 0.508)), ((-2.413, 0.508), (-1.905, 0.508), (-2.159, 0.948)))]
# a small "-t" at a thermistor's side: its resistance falls as it warms


def _bar(*extra):
    return [_TRI, _poly((-1.27, -1.27), (1.27, -1.27), w=T), *extra]


TWO_PIN = {
    "r": ([_zigzag()], 2.54),
    "c": ([_poly((-2.032, 0.508), (2.032, 0.508), w=0.4), _poly((-2.032, -0.508), (2.032, -0.508), w=0.4)], 0.508),
    "cp": ([_poly((-2.032, 0.508), (2.032, 0.508), w=0.4), _arc((-2.032, -1.016), (0, -0.508), (2.032, -1.016), w=0.4),
            _poly((-1.778, 1.524), (-1.016, 1.524)), _poly((-1.397, 1.143), (-1.397, 1.905))], 0.508),
    "l": (_COIL, 2.54),
    "fb": ([_poly((-1.016, 2.032), (1.016, 2.032), (1.016, -2.032), (-1.016, -2.032), (-1.016, 2.032), w=T),
            _poly((-1.778, -0.762), (1.778, 0.762), w=T)], 2.032),
    "fuse": ([_poly((-0.762, 2.54), (0.762, 2.54), (0.762, -2.54), (-0.762, -2.54), (-0.762, 2.54), w=T),
              _poly((0, 2.54), (0, -2.54))], 2.54),
    "varistor": ([_poly((-0.762, 2.54), (0.762, 2.54), (0.762, -2.54), (-0.762, -2.54), (-0.762, 2.54), w=T),
                  _poly((-1.778, 2.54), (-1.778, 1.778), (1.778, -1.778), w=T)], 2.54),
    "ntc": ([_zigzag(), _poly((-2.032, -2.54), (-2.032, -1.778), (2.032, 1.778), w=T)], 2.54),
    "photo": ([_poly((-1.27, 1.905), (-1.27, -1.905), w=0.4), _poly((-1.27, 0.635), (0, 2.54), w=T), _poly((-1.27, -0.635), (0, -2.54), w=T),
               _poly((0, -2.54), (-0.873, -1.864), (-0.249, -1.448), (0, -2.54), fill="outline"), *_LIGHT_IN], 2.54),
    "d": (_bar(), 1.27),
    "led": (_bar(*_RAYS), 1.27),
    "zener": (_bar(_poly((-1.27, -1.27), (-1.27, -0.762), w=T), _poly((1.27, -1.27), (1.27, -1.778), w=T)), 1.27),
    "schottky": (_bar(_poly((-1.27, -1.27), (-1.27, -0.762), (-0.762, -0.762), w=T),
                      _poly((1.27, -1.27), (1.27, -1.778), (0.762, -1.778), w=T)), 1.27),
    "tvs": ([_poly((-1.27, 2.54), (1.27, 2.54), (-1.27, -2.54), (1.27, -2.54), (-1.27, 2.54), w=T),
             _poly((-1.778, 0.508), (-1.27, 0), (1.27, 0), (1.778, -0.508), w=T)], 2.54),
    "xtal": ([_poly((-1.27, 1.016), (1.27, 1.016), w=0.4), _poly((-1.27, -1.016), (1.27, -1.016), w=0.4),
              _poly((-1.143, 0.508), (1.143, 0.508), (1.143, -0.508), (-1.143, -0.508), (-1.143, 0.508), w=T)], 1.016),
    "sw": ([_circle(0, 2.032, 0.508, w=T), _circle(0, -2.032, 0.508, w=T),
            _poly((1.27, 2.54), (1.27, -2.54), w=T), _poly((1.27, 0), (2.54, 0), w=T)], 2.54),
    "jumper": ([_circle(0, 1.27, 0.508, w=T), _circle(0, -1.27, 0.508, w=T),
                _arc((0.6, 1.27), (1.27, 0), (0.6, -1.27), w=T)], 1.778),
}

_CASE = _poly((-1.905, 1.778), (1.905, 1.778), (1.905, -1.778), (-1.905, -1.778), (-1.905, 1.778))      # a crystal's can

_MOS_BODY = [
    _poly((-1.27, 1.905), (-1.27, -1.905), w=0.3),                     # gate plate
    _poly((-0.508, 2.286), (-0.508, 1.27), w=0.3), _poly((-0.508, 0.508), (-0.508, -0.508), w=0.3),
    _poly((-0.508, -1.27), (-0.508, -2.286), w=0.3),
    _poly((-0.508, 1.778), (1.27, 1.778), (1.27, 2.54)), _poly((-0.508, -1.778), (1.27, -1.778), (1.27, -2.54)),
    _poly((-0.508, 0), (1.27, 0), (1.27, -1.778)),
    _poly((1.27, 1.778), (2.794, 1.778), (2.794, -1.778), (1.27, -1.778))]
_NDIO = [_poly((2.286, -0.381), (3.302, -0.381), (2.794, 0.381), (2.286, -0.381), fill="outline"),
         _poly((2.286, 0.381), (3.302, 0.381))]
_PDIO = [_poly((2.286, 0.381), (3.302, 0.381), (2.794, -0.381), (2.286, 0.381), fill="outline"),
         _poly((2.286, -0.381), (3.302, -0.381))]
_NARR = _poly((-0.4, 0), (0.6, 0.45), (0.6, -0.45), (-0.4, 0), fill="outline")
_PARR = _poly((1.0, 0), (0.0, 0.45), (0.0, -0.45), (1.0, 0), fill="outline")
_BJT = [_poly((-1.27, 1.905), (-1.27, -1.905), w=0.4), _poly((-1.27, 0.635), (1.27, 2.54)),
        _poly((-1.27, -0.635), (1.27, -2.54))]
# control pin left at (-5.08, 0), the pin current enters at the top, both at x 1.27
_THREE = [(-5.08, 0, 0, 3.81), (1.27, 5.08, 270, 2.54), (1.27, -5.08, 90, 2.54)]
_KELVIN = (-5.08, -2.54, 0, 2.54)      # a second source pin, the gate drive's return, under the gate
_OPEN = ((-5.08, 2.54, 0, 2.54), _KELVIN)      # a pin joined to nothing: a stub over the control pin, or under it
_UPD = [_poly((0.254, 0.762), (2.286, 0.762), (1.27, 2.032), (0.254, 0.762), w=T), _poly((0.254, 2.032), (2.286, 2.032), w=T)]
_DND = [_poly((0.254, -2.032), (2.286, -2.032), (1.27, -0.762), (0.254, -2.032), w=T), _poly((0.254, -0.762), (2.286, -0.762), w=T)]
# two diodes in series, the signal straight through their middle: its pin is a point, so a wire can pass
_THROUGH = [(1.27, 0, 0, 0), _THREE[1], _THREE[2]]
_THROUGH_KINDS = ("clamp",)
# a changeover switch: the slider on the left, its two contacts on the right, the metal case under it
_CHANGEOVER = [(-5.08, 0, 0, 3.81), (5.08, 2.54, 180, 2.54), (5.08, -2.54, 180, 2.54)]
_SHELL = (0, -5.08, 90, 1.27)
_SHELL_BOX = _poly((-1.778, 3.81), (3.048, 3.81), (3.048, -3.81), (-1.778, -3.81), (-1.778, 3.81))
_ORDERED = {"clamp": _THROUGH, "shunt": _THREE, "spdt": _CHANGEOVER, "pot": _THREE}      # kinds that take pins= in this order
_ORDER_SAYS = {"spdt": "the slider, the contact it is drawn on, the other contact",
               "pot": "the wiper, the end drawn first, the other end"}
THREE_PIN = {
    "clamp": (_UPD + _DND + [_poly((1.27, 2.54), (1.27, -2.54), w=T), _circle(1.27, 0, 0.254, w=T, fill="outline")], ("COM", "K", "A")),
    "shunt": ([_poly((0.254, -1.016), (2.286, -1.016), (1.27, 1.016), (0.254, -1.016), w=T),
               _poly((-0.1, 0.6), (0.254, 1.016), (2.286, 1.016), (2.64, 1.43), w=T), _poly((-1.27, 0), (0.762, 0), w=T),
               _poly((1.27, 2.54), (1.27, -2.54), w=T)], ("REF", "K", "A")),
    "spdt": ([_circle(-0.762, 0, 0.508, w=T), _circle(2.032, 2.54, 0.508, w=T), _circle(2.032, -2.54, 0.508, w=T),
              _poly((-0.4, 0.36), (1.67, 2.18), w=T)], ("COM", "A", "B")),
    "pot": ([_poly(*((x + 1.27, y) for x, y in _zigzag()[1]), w=T),
             _poly((-1.27, 0), (-0.508, 0), w=T), _poly((0.254, 0), (-0.635, 0.45), (-0.635, -0.45), (0.254, 0), fill="outline")],
            ("W", "A", "B")),
    # kind: (graphics, pin names in the order of _THREE)
    "nmos": (_MOS_BODY + _NDIO + [_NARR], ("G", "D", "S")),
    "pmos": (_MOS_BODY + _PDIO + [_PARR], ("G", "D", "S")),
    "npn": (_BJT + [_poly((1.27, -2.54), (0.2, -2.25), (0.75, -1.55), (1.27, -2.54), fill="outline")], ("B", "C", "E")),
    "pnp": (_BJT + [_poly((-1.0, -0.84), (0.05, -1.15), (-0.5, -1.85), (-1.0, -0.84), fill="outline")], ("B", "C", "E")),
}
# an opto-isolator: the LED on the left, what its light switches on the right, a box round both
_OPTO_PINS = [(-7.62, 2.54, 0, 2.54), (-7.62, -2.54, 0, 2.54), (7.62, 2.54, 180, 2.54), (7.62, -2.54, 180, 2.54)]
_OPTO = [_poly((-5.08, 3.81), (5.08, 3.81), (5.08, -3.81), (-5.08, -3.81), (-5.08, 3.81), w=0.254),
         _poly((-5.08, 2.54), (-3.048, 2.54), (-3.048, 1.016), w=T), _poly((-3.048, -1.016), (-3.048, -2.54), (-5.08, -2.54), w=T),
         _poly((-4.191, 1.016), (-1.905, 1.016), (-3.048, -1.016), (-4.191, 1.016), w=T),
         _poly((-4.191, -1.016), (-1.905, -1.016), w=T),
         *(_poly(*q, w=T) for y in (0.762, -0.508)
           for q in (((-1.27, y), (0.254, y)), ((-0.254, y + 0.381), (0.254, y), (-0.254, y - 0.381))))]
_LIT = {
    "npn": [_poly((1.27, 1.651), (1.27, -1.651), w=0.4), _poly((1.27, 0.635), (3.048, 2.54), (5.08, 2.54), w=T),
            _poly((1.27, -0.635), (3.048, -2.54), (5.08, -2.54), w=T),
            _poly((3.048, -2.54), (2.05, -2.05), (2.65, -1.49), (3.048, -2.54), fill="outline")],
    "switch": [_circle(3.302, 1.27, 0.381, w=T), _circle(3.302, -1.27, 0.381, w=T),
               _poly((3.302, 1.651), (3.302, 2.54), (5.08, 2.54), w=T), _poly((3.302, -1.651), (3.302, -2.54), (5.08, -2.54), w=T),
               _poly((3.13, -0.93), (1.778, 1.397), w=T)],
}


def _moved(graphics, to):
    """The same lines with every point (x, y) taken to to(x, y); no fills or circles to turn."""
    return [(g[0], tuple(to(*p) for p in g[1]), *g[2:]) for g in graphics]


# two diodes in one case with an end in common: their own ends on the left, the shared one on the right
_PAIR_PINS = [(-5.08, 2.54, 0, 2.54), (-5.08, -2.54, 0, 2.54), (5.08, 0, 180, 2.54)]
_PAIR = [_poly((2.54, 2.54), (2.54, -2.54), w=T), _circle(2.54, 0, 0.254, w=T, fill="outline"),
         *(_poly((a, y), (b, y), w=T) for y in (2.54, -2.54) for a, b in ((-2.54, -1.27), (1.27, 2.54)))]
_PAIR_KINDS = ("d", "schottky", "zener", "tvs")      # tvs: two-way surge diodes, which have no cathode


def _pair(kind, common):
    turn = 1 if common == "cathode" else -1       # which way the arrows point
    ends = _PAIR[:2] if kind == "tvs" else _PAIR       # a tvs reaches both its pins, so it needs no leads
    return ends + [g for y0 in (2.54, -2.54) for g in _moved(TWO_PIN[kind][0], lambda x, y, y0=y0: (-turn * y, y0 + x))]


def _amp(wide, signs):
    """An amplifier's triangle, wide units across, and its signs: (sign, x, y)."""
    w, h = wide * U / 2, wide * U / 4
    out = [_poly((-w, h * 2), (w, 0), (-w, -h * 2), (-w, h * 2), w=0.254, fill="background")]
    for sign, x, y in signs:
        out.append(_poly((x - 0.6, y), (x + 0.6, y), w=T))
        if sign == "+":
            out.append(_poly((x, y - 0.6), (x, y + 0.6), w=T))
    return out


def _amp_sign(name: str) -> str:
    """"+" or "-" for an amplifier input whose name says which it is, else ""."""
    name = re.sub(r"[\u2013\u2212]", "-", plain(name)).upper()
    for sign, ends in (("-", ("INN", "INM", "NINV")), ("+", ("INP",))):
        if sign in name or name.rstrip("0123456789").endswith(ends):
            return sign
    return ""


_GATE = 1.5 * U          # a logic gate's body reaches this far from its middle, as in KiCad's own 74xx library
_GATES = {"buffer": (1, False), "not": (1, True), "and": (3, False), "nand": (3, True), "or": (3, False),
          "nor": (3, True), "xor": (2, False), "xnor": (2, True)}        # kind: (most inputs, a bubble on the output)
_BUBBLE = 0.508


def _round(cx, cy, r, a, b, n=24):
    """Points on a circle from angle a to b, in degrees: a filled outline can't hold an arc."""
    steps = [math.radians(a + (b - a) * i / n) for i in range(n + 1)]
    return [(cx + r * math.cos(t), cy + r * math.sin(t)) for t in steps]


def _gate_back(kind, y):
    """How far left of its middle a gate's body starts at the height y: an OR's back is hollow."""
    if kind not in ("or", "nor", "xor", "xnor"):
        return -_GATE
    r = 6.555
    return -2.589 - r + math.sqrt(r * r - y * y) - (0.889 if kind in ("xor", "xnor") else 0)


def _gate(kind, schmitt):
    """A logic gate's outline, then its marks."""
    g = _GATE
    if _GATES[kind][0] == 1:
        out = [_poly((-g, g), (g, 0), (-g, -g), (-g, g), w=0.254, fill="background")]
    elif kind in ("and", "nand"):
        out = [_poly((-g, g), *_round(0, 0, g, 90, -90), (-g, -g), (-g, g), w=0.254, fill="background")]
    else:
        r, x = 4.498, -0.635                    # each long side: a circle that leaves level and ends at the tip
        end = math.degrees(math.atan2(r - g, g - x))
        ys = [g * i / 12 for i in range(-12, 13)]
        back = [(_gate_back("or", y), y) for y in ys]
        out = [_poly(*back, *_round(x, g - r, r, 90, end), *_round(x, r - g, r, -end, -90), back[0], w=0.254, fill="background")]
        if kind in ("xor", "xnor"):
            out.append(_poly(*((_gate_back(kind, y), y) for y in ys), w=0.254))
    if schmitt:
        x, h = -g + 1.0 if _GATES[kind][0] == 1 else -1.4, 0.635
        out += [_poly((x, -h), (x + 1.5, -h), (x + 1.5, h), (x + 2.3, h), w=T), _poly((x + 0.8, -h), (x + 0.8, h), (x + 1.5, h), w=T)]
    if _GATES[kind][1]:
        out.append(_circle(g + _BUBBLE, 0, _BUBBLE, w=0.254))
    return out


# what the number in a 74-series name says: (kind, Schmitt inputs)
_LOGIC = {"00": ("nand", False), "02": ("nor", False), "04": ("not", False), "06": ("not", False), "07": ("buffer", False),
          "08": ("and", False), "10": ("nand", False), "11": ("and", False), "14": ("not", True), "17": ("buffer", True),
          "27": ("nor", False), "32": ("or", False), "34": ("buffer", False), "86": ("xor", False), "125": ("buffer", False),
          "126": ("buffer", False), "132": ("nand", True), "240": ("not", False), "244": ("buffer", False)}


def logic_of(value: str) -> tuple[str, bool] | None:
    """The gate a 74-series part name stands for, as (kind, Schmitt inputs), or None."""
    m = re.search(r"(?:(?<!\d)(?<!TPL)74[A-Z]{0,5}(?:[1-4]GU?|U)?|(?:NC|TC|NL[12])7(?:S[ZV]?|WZ))(\d{2,3})(?!\d)", value.upper())
    return _LOGIC.get(m.group(1)) if m else None


_SIDE_PIN = re.compile(r"[+-]?(V(CC|DD|SS|EE|S|CCA|DDA)?|AVDD|AVSS)[+-]?|A?GND|EP|PAD|NC|N/C|DNC|N?SHDN|N?SD|N?DIS|N?PD|EN|VOCM|REFCM")
# an input pair and an output under the same names as an op amp, in parts that people draw as a box
_NOT_AMP = re.compile(r"INA\d|TSC\d|MAX4(080|081|173|372)|LMP86|LT61|UCC|LMG|TPS|TC4\d|MIC4|IXD|IRS?\d")


def boxed_shape(value: str, names) -> str:
    """"gate" or "amp" when a box with these pins should be that shape, else "".

    A gate is known by its 74-series number, an op amp or a comparator by its
    pins: for each amplifier a plus input, a minus input and an output (or a
    plus and a minus one), and apart from those only supplies and an enable.
    A box that carries only the supplies of such a part is right as it is, and
    so is an octal buffer."""
    names = [re.sub(r"[\u2013\u2212]", "-", plain(n)).upper().replace("_", "").replace(" ", "") for n in names]
    signal = [n for n in names if not _SIDE_PIN.fullmatch(n) and not all(map(_SIDE_PIN.fullmatch, n.split("/")))]
    if not signal:
        return ""
    if logic_of(value):
        return "gate" if len(names) <= 16 else ""
    if _NOT_AMP.match(value.upper()):
        return ""
    amps: dict[str, list] = {}
    for n in signal:
        sign = "".join(c for c in n if c in "+-")
        m = re.fullmatch(r"(V?)([A-D1-4]?)(IN[PNM]?|OUT[PNM]?|O)([A-D1-4]?)", re.sub(r"[+-]", "", n))
        if not m or m[2] and m[4] or len(sign) > 1:
            return ""
        what, sign = m[3], sign or {"INP": "+", "OUTP": "+", "INN": "-", "INM": "-", "OUTN": "-", "OUTM": "-"}.get(m[3], "")
        if what[0] == "I" and not sign or what[0] == "O" and sign and m[1]:       # +VOUT and -VOUT: a power module
            return ""
        amps.setdefault(m[2] or m[4], []).append(what[0] + sign)
    return "amp" if all(sorted(a) in (["I+", "I-", "O"], ["I+", "I-", "O+", "O-"]) for a in amps.values()) else ""


# a bridge rectifier: two legs of two diodes, every arrow up to the + rail. The top AC pin
# meets the left leg, the lower one passes it (no dot) and meets the right leg
_BRIDGE_PINS = [(-7.62, 2.54, 0, 2.54), (-7.62, -2.54, 0, 2.54), (7.62, 7.62, 180, 2.54), (7.62, -7.62, 180, 2.54)]
_BRIDGE = [_poly((-2.54, 7.62), (5.08, 7.62), w=T), _poly((-2.54, -7.62), (5.08, -7.62), w=T),
           _poly((-5.08, 2.54), (-2.54, 2.54), w=T), _poly((-5.08, -2.54), (2.54, -2.54), w=T),
           *(_circle(x, y, 0.254, w=T, fill="outline") for x, y in ((-2.54, 2.54), (2.54, -2.54), (2.54, 7.62), (2.54, -7.62))),
           *(_poly((x, a), (x, b), w=T) for x in (-2.54, 2.54) for a, b in ((7.62, 6.35), (3.81, -3.81), (-6.35, -7.62))),
           *(g for x in (-2.54, 2.54) for y in (5.08, -5.08) for g in _moved(_bar(), lambda a, b, x=x, y=y: (x + a, y - b)))]

_TRIANGLES = ("amp", "buffer")      # kinds drawn as a triangle with its tip at the output
_CORE = 0.381            # a transformer's core: two lines, this far either side of its middle


def _coil(n, to):
    """n turns of 1.27 mm from (0, 0) down, their round side to +x, moved by to(x, y)."""
    return _moved([_arc((0, -i * 1.27), (0.635, -0.635 - i * 1.27), (0, -1.27 - i * 1.27), w=T) for i in range(n)], to)


_PIN_ALIASES = {"G": ("G", "GATE"), "D": ("D", "DRAIN"), "S": ("S", "SOURCE"),
                "B": ("B", "BASE"), "C": ("C", "COLLECTOR"), "E": ("E", "EMITTER")}
_ANODE = ("A", "+", "ANODE", "P", "POS")
_CATHODE = ("K", "C", "-", "CATHODE", "N", "NEG")


def _g_bounds(g):
    if g[0] == "poly":
        xs, ys = [p[0] for p in g[1]], [p[1] for p in g[1]]
    elif g[0] == "circle":
        (x, y), r = g[1], g[2]
        xs, ys = [x - r, x + r], [y - r, y + r]
    elif g[0] == "arc":
        xs, ys = [p[0] for p in g[1]], [p[1] for p in g[1]]
    else:
        (x0, y0), (x1, y1) = g[1]
        xs, ys = [x0, x1], [y0, y1]
    return min(xs), min(ys), max(xs), max(ys)


def _g_text(g) -> str:
    def st(w):
        return f"(stroke (width {f(w)}) (type default))"
    if g[0] == "poly":
        body = " ".join(f"(xy {f(x)} {f(y)})" for x, y in g[1])
        return f"(polyline (pts {body}) {st(g[2])} (fill (type {g[3]})))"
    if g[0] == "circle":
        (x, y), r = g[1], g[2]
        return f"(circle (center {f(x)} {f(y)}) (radius {f(r)}) {st(g[3])} (fill (type {g[4]})))"
    if g[0] == "arc":
        a, m, b = g[1]
        return (f"(arc (start {f(a[0])} {f(a[1])}) (mid {f(m[0])} {f(m[1])}) (end {f(b[0])} {f(b[1])}) "
                f"{st(g[2])} (fill (type none)))")
    (x0, y0), (x1, y1) = g[1]
    return (f"(rectangle (start {f(x0)} {f(y0)}) (end {f(x1)} {f(y1)}) {st(g[2])} (fill (type {g[3]})))")


class Shape:
    """One unit of a redrawn library symbol, in library coordinates (mm, y up)."""

    def __init__(self, graphics, pins, numbers=True, names=True, offset=0.508):
        self.graphics, self.pins = graphics, pins      # pins: (sl.Pin, x, y, angle, length)
        self.numbers, self.names, self.offset = numbers, names, offset
        self.groups: dict[str, list[str]] = {}         # a sheet box's pins that stand for several wires

    def key(self):
        return (tuple(map(str, self.graphics)), self.numbers, self.names, self.offset,
                tuple((p.num, p.name, p.type, x, y, a, n) for p, x, y, a, n in self.pins))


_FONT = "(effects (font (size 1.27 1.27)))"


def _lib_symbol(lib_id: str, ref: str, units: dict[int, Shape]) -> str:
    short = lib_id.split(":")[-1]
    first = next(iter(units.values()))
    out = [f"(symbol {q(lib_id)}"]
    if not first.numbers:
        out.append("(pin_numbers (hide yes))")
    out.append(f"(pin_names (offset {f(first.offset)}){'' if first.names else ' (hide yes)'})")
    out.append("(exclude_from_sim no) (in_bom yes) (on_board yes)")
    for name, val in (("Reference", ref), ("Value", short), ("Footprint", ""), ("Datasheet", ""), ("Description", "")):
        hide = "" if name in ("Reference", "Value") else " (hide yes)"
        out.append(f"(property {q(name)} {q(val)} (at 0 0 0) (effects (font (size 1.27 1.27)){hide}))")
    for u, sh in sorted(units.items()):
        out.append(f"(symbol {q(f'{short}_{u}_1')}")
        out += [_g_text(g) for g in sh.graphics]
        for p, x, y, a, n in sh.pins:
            out.append(f"(pin {p.type} line (at {f(x)} {f(y)} {f(a)}) (length {f(n)}) "
                       f"(name {q(p.name)} {_FONT}) (number {q(p.num)} {_FONT}))")
        out.append(")")
    out.append("(embedded_fonts no))")
    return "\n".join(out)


# --------------------------------------------------------------------- sheets

class SheetBox(sl.Sym):
    """The box on a sheet that stands for another sheet, read as a part whose
    pins are its sheet pins, so a net knows the sheets it runs into."""

    def __init__(self, raw, text):
        props = {str(sr._tok(p[1])): str(sr._tok(p[2])) for p in sr._kids(raw, "property")}
        self.text = text
        self.value = props.get("Sheetname", "")
        self.file = props.get("Sheetfile", "")
        self.ref = f"sheet {self.value}"
        self.lib_id, self.geo, self.unit = "", None, 1
        self.at, self.new_at, self.placed = (0.0, 0.0, 0.0), None, False
        self.mirror = self.mirror0 = None
        self.uuid = str(sr._tok(sr._kid(raw, "uuid")[1]))
        self.is_power = self.is_flag = False
        self.ways: dict[str, str] = {}           # pin -> the direction its label on the sheet has now
        self.pins = []
        for p in sr._kids(raw, "pin"):
            x, y, a = sr._nums(sr._kid(p, "at"))[:3]
            name = str(sr._tok(p[1]))
            self.pins.append(sl.Pin(name, name, str(sr._tok(p[2])), x, -y, (a + 180) % 360, 1, False, 0.0))


class Page(sl.Sheet):
    """A sheet whose sheet boxes are on its nets too, and whose chips are whole:
    a unit an earlier drawing split off is put back, so a plan can split it anew.
    A group of wires that runs as one line is read as its single wires (schem_bus)."""

    def _read(self):
        text, self.bundles = sbus.unbundle(super()._read())    # group -> (its wires, its name's shape), to the sheet above
        return text

    def _connect(self):
        texts = [self.text[a:b] for h, a, b in self.top_forms if h == "sheet"]
        self.boxes = [SheetBox(r, t) for r, t in zip(sr._kids(self.root, "sheet"), texts)]
        self.syms += self.boxes
        super()._connect()
        for s in [s for s in self.syms if s.unit > 1 and s.uuid == split_uuid(self.path.stem, s.ref, s.unit, 1)]:
            base = next((b for b in self.syms if b.ref == s.ref and b is not s
                         and b.uuid != split_uuid(self.path.stem, b.ref, b.unit, 1)), None)
            if base is None:
                continue
            for p in s.pins:
                if (s.key(), p.num) in self.pin_net:
                    self.pin_net[(base.key(), p.num)] = self.pin_net[(s.key(), p.num)]
            base.pins += s.pins
            spans = [(a, b) for h, a, b in sl.forms(base.text, 1, len(base.text) - 1) if h == "pin"]
            more = [s.text[a:b] for h, a, b in sl.forms(s.text, 1, len(s.text) - 1) if h == "pin"]
            if spans:
                both = sorted([base.text[a:b] for a, b in spans] + more, key=_pin_order)
                base.text = base.text[:spans[0][0]] + "\n\t\t".join(both) + base.text[spans[-1][1]:]
            self.syms.remove(s)


def _pin_order(form: str) -> list:
    """Pin 9 before pin 10, and A9 before B1."""
    num = re.match(r'\(pin\s+"((?:[^"\\]|\\.)*)"', form)[1]
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.findall(r"\d+|\D+", num)]


def split_uuid(stem: str, ref: str, unit: int, i: int) -> str:
    """The stamp of a unit that the drawing added: the sheet it came from has none."""
    return sl._uuid(stem, "unit", ref, unit, i)


_NOT_FITTED = re.compile(r'\(property\s+"Variant"\s+"DNP"', re.I)


def _unfitted(sym) -> bool:
    return "(dnp yes)" in sym.text or bool(_NOT_FITTED.search(sym.text))


def _cross_box(pl):
    """Where the red cross of a part that isn't fitted lies, or None."""
    if not _unfitted(pl.sym):
        return None
    x0, y0, x1, y1 = pl.box(pins=False)
    if "(dnp yes)" in pl.sym.text:           # as KiCad sizes its own: the body, and part of the pins
        a, b, c, d = pl.box()
        mx, my = max(x0 - a, c - x1), max(y0 - b, d - y1)
        mx, my = max(mx * 0.6, my * 0.3), max(my * 0.6, mx * 0.3)
    else:                                    # a thin body still gets a cross
        mx, my = max(0.0, 1.9 - (x1 - x0) / 2), max(0.0, 1.9 - (y1 - y0) / 2)
    return x0 - mx, y0 - my, x1 + mx, y1 + my


# --------------------------------------------------------------------- placing

class Placed:
    """A part on a section: where its pins landed, by number or by name."""

    def __init__(self, sec, sym, unit, shape, at, rot, mirror, kind):
        self.sec, self.sym, self.unit, self.shape = sec, sym, unit, shape
        self.at, self.rot, self.mirror, self.kind = at, rot, mirror, kind   # at in mm, section coordinates
        self.fields: dict[str, tuple] = {}
        self.cross = None                     # the red cross on a part that isn't fitted, mm
        self.lib_id = None
        self.pins: list[tuple[sl.Pin, Pt]] = []
        net_of = sec.plan.net_of
        for p, x, y, a, _n in shape.pins:
            px, py = self._page(x, y)
            r = math.radians(a)
            ix, iy = self._page(x + math.cos(r), y + math.sin(r))
            d = (round(px - ix), round(py - iy))
            dname = next((k for k, v in DIRS.items() if v == d), None)
            self.pins.append((p, Pt(px / U, py / U, net_of(sym, p), dname)))

    def _page(self, x, y):
        return sr.to_page(x, y, (*self.at, self.rot), self.mirror)

    def box(self, pins=True) -> tuple:
        pts = []
        for g in self.shape.graphics:
            x0, y0, x1, y1 = _g_bounds(g)
            pts += [self._page(x, y) for x in (x0, x1) for y in (y0, y1)]
        if pins or not pts:
            pts += [(p.x * U, p.y * U) for _q, p in self.pins]
        return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))

    def outline(self) -> tuple:
        """The box of its first line, the body: a gate's bubble stays out of it."""
        x0, y0, x1, y1 = _g_bounds(self.shape.graphics[0])
        xs, ys = zip(self._page(x0, y0), self._page(x1, y1))
        return min(xs), min(ys), max(xs), max(ys)

    def bodies(self) -> list[tuple]:
        """What its body covers: one box, or for a triangle a slice for each half unit, so its corners are free."""
        if self.kind not in _TRIANGLES:
            return [self.box(pins=False)]
        x0, y0, x1, y1 = self.outline()
        n, out = round((x1 - x0) / C), []
        for i in range(n):
            cut = (y1 - y0) / 2 * i / n
            a, b = (x1 - (i + 1) * C, x1 - i * C) if self.mirror else (x0 + i * C, x0 + (i + 1) * C)
            out.append((a, y0 + cut, b, y1 - cut))
        return out

    def number_boxes(self) -> list[tuple]:
        """Where KiCad prints the pin numbers: over a level pin, left of an upright one."""
        out = []
        for (p, at), (*_p, n) in zip(self.pins, self.shape.pins if self.shape.numbers else ()):
            if at.dir is None or n <= 0:
                continue
            dx, dy = DIRS[at.dir]
            x, y = at.x * U - dx * n / 2, at.y * U - dy * n / 2
            out.append((p.num, sl.text_box(p.num, (x, y - sl.PIN_NUM_LIFT), None) if dx else
                        sl.text_box(p.num, (x - sl.PIN_NUM_LIFT, y), None, True)))
        return out

    def leads(self) -> list[tuple]:
        """The line of each pin, end to body."""
        out = []
        for (p, at), (*_p, n) in zip(self.pins, self.shape.pins):
            if at.dir is not None and n > 0:
                dx, dy = DIRS[at.dir]
                x, y = at.x * U, at.y * U
                x1, y1 = x - dx * n, y - dy * n
                out.append((p.num, (min(x, x1), min(y, y1), max(x, x1), max(y, y1))))
        return out

    def __getitem__(self, name) -> Pt:
        name = str(name)
        for p, at in self.pins:
            if p.num == name:
                return at
        hits = [at for p, at in self.pins if plain(p.name) == name or p.name == name]
        if hits:
            return hits[0]
        hits = [at for _p, at in self.pins if at.net is not None and name in at.net.names()]
        if hits:
            return hits[0]
        raise PlanError(f"{self.sym.ref} has no pin or net called {name!r}; it has "
                        + ", ".join(f"{p.num}:{plain(p.name)}" for p, _a in self.pins))

    @property
    def a(self) -> Pt:
        return self.start

    @property
    def b(self) -> Pt:
        return self.end

    @property
    def x(self):
        return self.at[0] / U

    @property
    def y(self):
        return self.at[1] / U


class Section:
    def __init__(self, plan, name, title, purpose):
        self.plan, self.key, self.title, self.purpose = plan, name, title, purpose
        self.parts: list[Placed] = []
        self.segs: list[tuple] = []           # ((cx, cy), (cx, cy))
        self.ends: set = set()                # cells where a drawn wire ends
        self.labels: list[dict] = []
        self.powers: list[dict] = []
        self.ncs: list[tuple] = []
        self.texts: list[dict] = []           # mm
        self.shapes: list[tuple] = []         # graphics, mm, page y down
        self.below: list[tuple] = []          # (kind, args) stacked under the drawing
        self.beside: list[tuple] = []
        self.done = False

    # ---- parts

    def _sym(self, ref, unit=1):
        s = self.plan.syms.get((ref, unit)) or self.plan.syms.get((ref, 1))
        if s is None:
            raise PlanError(f"{ref} is not on this sheet")
        return s

    def _place(self, sym, unit, shape, at, rot, mirror, kind):
        self.plan.claim(sym, unit, shape, self)
        pl = Placed(self, sym, unit, shape, at, rot, mirror, kind)
        self.parts.append(pl)
        pl.cross = _cross_box(pl)
        if pl.cross and "(dnp yes)" not in sym.text:   # KiCad crosses out its own
            x0, y0, x1, y1 = pl.cross
            for ends in ([(x0, y0), (x1, y1)], [(x0, y1), (x1, y0)]):
                self.shapes.append(("line", ends, 0.35, OUT))
        return pl

    def put(self, ref, at, dir="down", pin=None, kind=None, text=None, flip=False, half=None,
            anode=None, pins=None) -> Placed:
        """Place a two-pin part from a point, leading away in a direction; or a
        transistor (dir is then the way its current pins run, top to bottom).

        For a two-pin part the pin at the point is the one on that point's net,
        else pin=, else the one drawn first by convention (supply side of a
        resistor, anode of a diode). For the rest pin= says which pin lands on
        the point, and flip=True mirrors it so the control pin is on the right.
        text= is where the name goes: right, left, above, below.
        anode="2" says which pin is a diode's anode (or an electrolytic's +)
        when its symbol only numbers them: take it from the datasheet.
        kind="pot" is a trimmer or potentiometer: pins= is the wiper, then the
        end drawn first, then the other end.
        kind="clamp" is a dual diode between two rails, kind="shunt" an adjustable
        shunt reference: pins="3 2 1" gives the middle (or REF), the top cathode,
        the bottom anode. A wire can pass straight through a clamp's middle.
        kind="photo" is a light sensor with two pins, a transistor that light
        turns on: collector first. kind="ntc" is a thermistor.
        kind="spdt" is a changeover switch, slider on the left (flip=True: right):
        pins="2 1 3" gives the slider, the contact it is drawn on, the other one.
        Pins of its metal case come out at the bottom.
        A 4-pin crystal is drawn as a crystal in its case, the two case pins on
        the left or below; flip=True puts them on the other side.
        .start is the end at the top with dir="down" and .end the other one, but on
        a transistor .start is always the drain or collector and .end the source
        or emitter. A P part has its source on top: write q["S"] and q["D"].
        half="2 6 1" draws one transistor of a pair: its gate or base, its
        drain or collector, its source or emitter. Call again for the other."""
        sym = self._sym(ref)
        at = pt(at)
        if kind is None and self.plan.crystal_ends(sym):
            kind = "xtal"
        kind = kind or guess_kind(sym, len(sym.pins) - self.plan.spare(sym))
        if kind == "tvs" and ONE_WAY.search(f"{sym.value} {sym.lib_id}".upper()):
            kind = "zener"
        if half is not None:
            if kind not in THREE_PIN:
                raise PlanError(f"{ref}: half= is for a pair of transistors; say kind= " + "/".join(THREE_PIN))
            return self._put_three(sym, at, dir, pin, kind, text, flip, half.split())
        if kind in _ORDERED:
            if not pins:
                raise PlanError(f"{ref}: kind={kind!r} needs pins= : "
                                + _ORDER_SAYS.get(kind, "middle (or REF), top cathode, bottom anode"))
            return self._put_three(sym, at, dir, pin, kind, text, flip, order=pins.split())
        if kind in TWO_PIN:
            return self._put_two(sym, at, dir, pin, kind, text, anode or self.plan.anode_pins.get(sym.ref), flip)
        if kind in THREE_PIN:
            return self._put_three(sym, at, dir, pin, kind, text, flip)
        if kind == "tp":
            p = sym.pins[0]
            sh = Shape([_circle(0, 3.302, 0.762, w=T)], [(p, 0, 0, 90, 2.54)], numbers=False, names=False)
            pl = self._place(sym, sym.unit, sh, (at.x * U, at.y * U), ROT_TP[dir], None, kind)
            pl.start = pl.end = pl.pins[0][1]
            self._fields(pl, text or ("right" if dir in ("up", "down") else "above"))
            return pl
        raise PlanError(f"{ref} is a {len(sym.pins)}-pin part with no usual symbol: draw it with ic(), "
                        "or say kind= " + "/".join([*TWO_PIN, *THREE_PIN, "tp"]))

    def _put_two(self, sym, at, dir, pin, kind, text, anode=None, flip=False):
        if len(sym.pins) < 2:
            raise PlanError(f"{sym.ref} has {len(sym.pins)} pins; kind {kind!r} needs two")
        first, second = two_ends(sym, kind, anode)
        case = self.plan.crystal_ends(sym) if kind == "xtal" else None
        if case:                          # a 4-pin crystal: its other two pins are the metal case
            first, second = case
        elif len(sym.pins) > 2 and not self.plan.spare(sym):   # a 4-pin button: pins 1 and 2 may be the same end
            n = self.plan.net_of(sym, first)
            second = next((p for p in sym.pins if self.plan.net_of(sym, p) not in (n, None)), second)
        graphics, body = TWO_PIN[kind]
        base = _two(body)
        pins = [(first, *base[0]), (second, *base[1])]
        extra = [p for p in sym.pins if p is not first and p is not second]
        bare = [p for p in extra if self.plan.net_of(sym, p) is None]
        for p in extra:       # a pin that repeats an end (a 4-pin button) sits on that end
            n = self.plan.net_of(sym, p)
            if case and n is not None:
                pins.append((p, -3.81, 0, 0, 1.905))
                continue
            if n is None and len(bare) <= 2:      # joined to nothing: a stub at the side, with its cross
                y = 0 if len(bare) == 1 else 1.27 if p is bare[0] else -1.27
                pins.append((p, -3.81, y, 0, 2.54))
                continue
            end = 0 if n is self.plan.net_of(sym, first) else 1
            if n is None or (end == 1 and n is not self.plan.net_of(sym, second)):
                raise PlanError(f"{sym.ref} pin {p.num} is on neither end's net: "
                                + ("say kind='spdt' if it is a changeover switch, else " if kind == "sw" else "")
                                + "draw it with ic()")
            pins.append((p, *base[end]))
        nets = [self.plan.net_of(sym, first), self.plan.net_of(sym, second)]
        start = 0
        if pin is not None:
            names = [{first.num, plain(first.name)}, {second.num, plain(second.name)}]
            for i in (0, 1):
                names[i] |= set(nets[i].names()) if nets[i] else set()
            hits = [i for i in (0, 1) if str(pin) in names[i]]
            if not hits:
                raise PlanError(f"{sym.ref} has no end {pin!r}: {sorted(names[0])} / {sorted(names[1])}")
            start = hits[0]
        elif at.net is not None and at.net in nets:
            start = nets.index(at.net)
        elif at.net is not None:
            raise PlanError(f"{sym.ref} isn't on {at.net.name()}: it joins "
                            f"{' and '.join(n.name() if n else 'nothing' for n in nets)}")
        elif kind in ("r", "c", "l", "fb", "fuse", "sw", "jumper", "cp", "varistor", "ntc") and all(nets):
            down = dir in ("down", "right")
            low = [n.low for n in nets]
            rail = [n.rail and not n.low for n in nets]
            if low[0] != low[1]:
                start = low.index(not down)
            elif rail[0] != rail[1]:
                start = rail.index(down)
        dx, dy = DIRS[dir]
        mid = ((at.x + 1.5 * dx) * U, (at.y + 1.5 * dy) * U)
        rot = (ROT[dir] + (180 if start else 0)) % 360
        if case:
            graphics = graphics + [_CASE]
            want = {True: ("right", "up"), False: ("left", "down")}[bool(flip)]
            probe = Placed(self, sym, sym.unit, Shape(graphics, pins), (0.0, 0.0), rot, None, kind)
            if len(pins) > 2 and probe.pins[2][1].dir not in want:      # the case leads to the left, or down
                pins = pins[:2] + [(p, -x, y, 180 - a, n) for p, x, y, a, n in pins[2:]]
        sh = Shape(graphics, pins, numbers=False, names=False)
        pl = self._place(sym, sym.unit, sh, mid, rot, None, kind)
        pl.start, pl.end = pl.pins[start][1], pl.pins[1 - start][1]
        names = ("left", "below") if case and flip else ("right", "above")      # clear of the case pins
        self._fields(pl, text or names[dir not in ("up", "down")])
        return pl

    def _put_three(self, sym, at, dir, pin, kind, text, flip, half=None, order=None):
        graphics, names = THREE_PIN[kind]
        used, pins = set(), []
        unit = sym.unit
        if half is not None:
            sym, unit = self.plan.unit_with(sym, half)
            by_num = {p.num: p for p in sym.pins if (sym.ref, p.num) not in self.plan.used_pins}
            if len(half) < 3 or any(n not in by_num for n in half):
                raise PlanError(f"{sym.ref}: half={' '.join(half)!r} isn't three of its free pins: {', '.join(by_num) or 'none left'}")
            mine = [by_num[n] for n in half]
            for want, p in zip(names, mine):
                if plain(p.name).upper().rstrip("0123456789") not in (*_PIN_ALIASES[want], "", p.num):
                    raise PlanError(f"{sym.ref} pin {p.num} is called {plain(p.name)}, not {want}: half= takes "
                                    f"the pins in the order {' '.join(names)}")
            pins = [(p, *base) for p, base in zip(mine, _THREE)]
            used = {p.num for p in sym.pins} - set(half[3:])
        if order is not None:
            by_num = {p.num: p for p in sym.pins}
            if len(order) != 3 or set(order) - set(by_num):
                raise PlanError(f"{sym.ref}: pins={' '.join(order)!r} isn't three of its pins: {', '.join(by_num)}")
            pins = [(by_num[n], *base) for n, base in zip(order, _ORDERED[kind])]
            used = set(order)
        for want, base in zip(names, _THREE) if half is None and order is None else ():
            hits = [p for p in sym.pins if p.num not in used
                    and plain(p.name).upper().rstrip("0123456789") in _PIN_ALIASES[want]]
            on = [self.plan.net_of(sym, p) for p in hits]      # most pins win: the odd source pin is the gate drive's return
            hit = max(hits, key=lambda p: on.count(self.plan.net_of(sym, p)), default=None)
            if hit is None:
                raise PlanError(f"{sym.ref} has no pin named {want}: draw it with ic()")
            used.add(hit.num)
            pins.append((hit, *base))
        def is_open(p):
            n = self.plan.net_of(sym, p)
            return n is None or (not n.names() and len(n.pins) == 1)
        for p in sorted(sym.pins, key=is_open):      # an open pin takes a place the joined ones leave
            if p.num not in used:
                n = self.plan.net_of(sym, p)
                twin = next((b for b in pins if self.plan.net_of(sym, b[0]) is n and n is not None), None)
                if twin is None and n is not None and names[2] == "S" and graphics is THREE_PIN[kind][0] \
                        and plain(p.name).upper().rstrip("0123456789") in ("S", "SOURCE", "KS", "SS", "K"):
                    graphics = graphics + [_poly((-2.54, -2.54), (1.27, -2.54))]
                    twin = (p, *_KELVIN)
                if twin is None and kind == "spdt" and not any(b[1:] == _SHELL for b in pins):   # its metal case
                    graphics = graphics + [_SHELL_BOX]
                    twin = (p, *_SHELL)
                if twin is None and is_open(p):
                    twin = next(((p, *at) for at in _OPEN if not any(b[1:] == at for b in pins)), None)
                if twin is None:
                    raise PlanError(f"{sym.ref} pin {p.num} has no place on a {kind}: draw it with ic()")
                pins.append((p, *twin[1:]))
        upright = kind in ("nmos", "npn", "clamp", "shunt", "spdt", "pot")
        # dir down: current runs down, so the drain of an N part and the source of a P part are up
        turn = {"down": 0, "up": 180, "right": 90, "left": 270}[dir]
        if not upright:
            turn = (turn + 180) % 360
        # half a turn puts the control pin on the right: mirror it back
        mirror = None
        if (turn == 180) != bool(flip):
            mirror = "y"
        if turn in (90, 270):
            mirror = "x" if flip else None
        sh = Shape(graphics, pins, numbers=kind == "pot", names=False)      # which end is which matters on a trimmer
        probe = Placed(self, sym, unit, sh, (0.0, 0.0), turn, mirror, kind)
        ref_pin = probe[pin] if pin is not None else (
            next((a for _p, a in probe.pins if at.net is not None and a.net is at.net), None) or probe.pins[0][1])
        pl = self._place(sym, unit, sh, ((at.x - ref_pin.x) * U, (at.y - ref_pin.y) * U), turn, mirror, kind)
        pl.start, pl.end = pl.pins[1][1], pl.pins[2][1]
        self._fields(pl, text or ("above" if kind == "spdt" and turn % 180 == 0 else "left" if flip and turn % 180 == 0 else "right"))
        return pl

    def _take(self, ref, asked):
        """The unit that has these pins, each named once, and its free pins by number."""
        sym, unit = self.plan.unit_with(self._sym(ref), asked)
        free = {p.num: p for p in sym.pins if (ref, p.num) not in self.plan.used_pins}
        lost = [n for n in asked if n not in free or asked.count(n) > 1]
        if lost:
            raise PlanError(f"{ref}: {', '.join(dict.fromkeys(lost))} isn't a free pin of it, or is named twice. "
                            f"Free: {', '.join(free) or 'none'}")
        return sym, unit, free

    def relay(self, ref, at, coil=None, contacts="", pin=None, flip=False, text="above") -> Placed:
        """A relay as its coil and its contacts, each contact drawn at rest.

        coil="1 8" is the coil's two pins. contacts="3 2 4 / 6 7 5" is one set
        for each arm: the arm's pin, the contact it rests on, the contact it
        moves to; "-" for a contact the relay doesn't have ("3 - 4" is a plain
        make contact). Take them from the datasheet's picture of the relay.
        The coil is on top, the sets under it, joined by a dashed line. Arms are
        on the left, flip=True puts them on the right. at is where the first
        arm's pin lands (the coil's first pin when only the coil is drawn), or
        the pin named by pin=. Call it again with the same ref for a set, or
        the coil, that belongs elsewhere on the sheet: that is a second unit."""
        ends = (coil or "").split()
        sets = [c.split() for c in contacts.split("/")] if contacts.strip() else []
        if not ends and not sets:
            raise PlanError(f"{ref}: relay() needs coil= or contacts=")
        if ends and len(ends) != 2:
            raise PlanError(f"{ref}: coil={coil!r} isn't the coil's two pins")
        for c in sets:
            if len(c) != 3 or c[0] == "-" or c[1:] == ["-", "-"]:
                raise PlanError(f"{ref}: contacts= takes three for each arm: its pin, the contact it rests on, "
                                f"the contact it moves to ('-' for none), not {' '.join(c)!r}")
        asked = [n for c in [ends, *sets] for n in c if n != "-"]
        sym, unit, free = self._take(ref, asked)
        graphics, pins, links = [], [], []
        if ends:
            graphics += [_poly((-3.81, 1.27), (3.81, 1.27), (3.81, -1.27), (-3.81, -1.27), (-3.81, 1.27), w=0.254),
                         _poly((-1.27, -1.27), (1.27, 1.27), w=T)]
            pins += [(free[ends[0]], -7.62, 0, 0, 3.81), (free[ends[1]], 7.62, 0, 180, 3.81)]
            links.append(-1.27)
        for i, (arm, rest, make) in enumerate(sets):
            y = -7.62 - 10.16 * i
            pins.append((free[arm], -7.62, y, 0, 3.81))
            both = rest != "-" and make != "-"
            for n, dy in ((rest, 2.54), (make, -2.54)):
                if n != "-":
                    dy = dy if both else 0
                    pins.append((free[n], 7.62, y + dy, 180, 3.81))
                    graphics.append(_circle(3.302, y + dy, 0.508, w=T))
            tip = (2.84, 2.32) if both else (2.794, 0) if make == "-" else (2.84, 2.03)
            graphics += [_circle(-3.302, y, 0.508, w=T), _poly((-2.82, y + 0.17 if tip[1] else y), (tip[0], y + tip[1]), w=T)]
            links.append(y + tip[1] / 2)
        top, low = links[0], links[-1]
        while top - low > 0.3:                 # the dashed line: what the coil moves
            graphics.append(_poly((0, top), (0, max(low, top - 0.762)), w=T))
            top -= 1.27
        sh = Shape(graphics, pins, names=False)
        mirror = "y" if flip else None
        probe = Placed(self, sym, unit, sh, (0.0, 0.0), 0, mirror, "relay")
        on = probe[pin if pin is not None else sets[0][0] if sets else ends[0]]
        at = pt(at)
        pl = self._place(sym, unit, sh, ((at.x - on.x) * U, (at.y - on.y) * U), 0, mirror, "relay")
        pl.start = pl[sets[0][0] if sets else ends[0]]
        pl.end = pl[next(n for n in sets[0][:0:-1] if n != "-") if sets else ends[1]]
        self._fields(pl, text)
        return pl

    def opto(self, ref, at, led, out, kind="npn", pin=None, flip=False, text="above") -> Placed:
        """An opto-isolator as its LED and what the LED's light switches on.

        led="1 2" is the LED's anode and cathode. out="4 3" is the other side,
        top pin first: a transistor's collector and emitter, or with
        kind="switch" the two contacts of a light-driven relay (photo-MOS),
        drawn open. Read them from the datasheet. The LED is on the left,
        flip=True puts it on the right. at is where the anode lands, or the pin
        named by pin=. For a chip with several channels call it again with the
        same ref: each channel is a unit of its own. .start and .end are the
        anode and the cathode."""
        ends, far = led.split(), out.split()
        if kind not in _LIT:
            raise PlanError(f"{ref}: kind={kind!r}: use " + " or ".join(_LIT))
        if len(ends) != 2:
            raise PlanError(f"{ref}: led={led!r} isn't the LED's anode and cathode")
        if len(far) != 2:
            raise PlanError(f"{ref}: out={out!r} isn't two pins: "
                            + ("the collector and the emitter" if kind == "npn" else "the switch's two contacts"))
        asked = [*ends, *far]
        sym, unit, free = self._take(ref, asked)
        pins = [(free[n], *base) for n, base in zip(asked, _OPTO_PINS)]
        return self._put_own(ref, at, Shape(_OPTO + _LIT[kind], pins, names=False), sym, unit, pin or ends[0], flip, text,
                             "opto", ends)

    def amp(self, ref, at, plus, minus, out, top="", bottom="", plus_up=False, says=None, pin=None, flip=False,
            text="above") -> Placed:
        """An op amp or a comparator as a triangle: inputs left, output right.

        plus="3", minus="2" and out="1" are pin numbers; out="1 8" is the plus
        and then the minus output of an amplifier that has both. Read them from
        the datasheet. The minus input is the upper one, plus_up=True swaps
        them, and the outputs with them. top="8" and bottom="4" are its
        supplies and any other pins, left to right, "-" leaves a gap; the
        triangle grows when there are more than three.
        says={"2 7": "guard"} writes what the first or the last of those are
        for, beside them. at is where the plus input lands, or the pin named by
        pin=. flip=True puts the output on the left. For a chip with several
        amplifiers call it again with the same ref, and give the supplies once.
        .start is the plus input and .end the (plus) output."""
        outs = out.split()
        if len(plus.split()) != 1 or len(minus.split()) != 1 or len(outs) not in (1, 2):
            raise PlanError(f"{ref}: plus={plus!r}, minus={minus!r}, out={out!r}: give one pin for each input, "
                            "and one output or the plus and the minus output")
        plus, minus = plus.strip(), minus.strip()
        edge = {"top": [], "bottom": []}
        for side, toks in (("top", top), ("bottom", bottom)):
            for tok in toks.split():
                edge[side] += [None] * len(tok) if set(tok) == {"-"} else [tok]
        asked = [plus, minus, *outs, *(n for row in edge.values() for n in row if n)]
        sym, unit, free = self._take(ref, asked)
        for n, sign, what in ((plus, "+", "plus"), (minus, "-", "minus")):
            if (_amp_sign(free[n].name) or sign) != sign:
                raise PlanError(f"{ref} pin {n} is called {plain(free[n].name)}, so it isn't the {what} input")
        slots = max(len(row) for row in edge.values())
        wide = 4 if slots <= 3 else (slots + 2) // 2 * 2            # even, so that every pin sits on the grid
        half, up = wide / 2, 1 if plus_up else -1
        pins = [(free[plus], -(half + 1) * U, up * U, 0, U), (free[minus], -(half + 1) * U, -up * U, 0, U)]
        signs = [("+", 1.3 - half * U, up * U), ("-", 1.3 - half * U, -up * U)]
        if len(outs) == 1:
            pins.append((free[outs[0]], (half + 1) * U, 0, 180, U))
        else:                            # level with the input of the other sign, where the feedback comes from
            for n, y in zip(outs, (-up, up)):
                pins.append((free[n], (half + 1) * U, y * U, 180, 3 * U))
                signs.append(("+" if n == outs[0] else "-", (half - 2) * U - 1.9, y * U))
        for side, row in edge.items():
            for i, n in enumerate(row):
                if n:
                    lead = (1 + (i + 1) / 2) * U         # from a level row of tips to the slope
                    pins.append((free[n], (i + 1 - half) * U, (half + 1) * U * (1 if side == "top" else -1),
                                 270 if side == "top" else 90, lead))
        beside = []
        for key, words in (says or {}).items():
            group = str(key).split()
            row = next((r for r in ([n for n in e if n] for e in edge.values()) if set(group) <= set(r)), None)
            if not row or row[0] not in group and row[-1] not in group:
                raise PlanError(f"{ref}: says= {key!r} isn't the first or the last of the pins at the top or the bottom")
            beside.append((row[-1] if row[-1] in group else row[0], row[-1] in group, words))
        pl = self._put_own(ref, at, Shape(_amp(wide, signs), pins, names=False), sym, unit, pin or plus, flip, text,
                           "amp", (plus, outs[0]))
        for n, after, words in beside:
            tip, right = pl[n], after != flip
            x = tip.x * U + (0.8 if right else -0.8 - PIN_ROOM)
            self._text(x, tip.y * U + (1.0 if tip.dir == "up" else -1.0 - text_h(words)), words, just="left" if right else "right")
        return pl

    def gate(self, ref, at, kind, inputs, out, top="", bottom="", low="", schmitt=False, pin=None, flip=False,
             text="above") -> Placed:
        """A logic gate or a buffer in its usual shape: inputs left, output right.

        kind is buffer, not, and, nand, or, nor, xor or xnor; schmitt=True adds
        the mark for Schmitt inputs. inputs="1 2" and out="3" are pin numbers,
        the upper input first. top="5" and bottom="3" are its supplies and an
        enable, up to three on each side, left to right; "-" leaves a gap.
        low="1" puts a bubble on an enable that works when it is low. Read all
        of it from the datasheet: a kind that the 74-series number in the
        part's value contradicts is refused. at is where the first input lands,
        or the pin named by pin=. flip=True puts the output on the left. For a
        chip with several gates call it again with the same ref, and give the
        supplies once. .start is the first input and .end the output."""
        if kind not in _GATES:
            raise PlanError(f"{ref}: kind={kind!r}: use " + ", ".join(_GATES))
        ins, outs, most = inputs.split(), out.split(), _GATES[kind][0]
        if len(outs) != 1 or not min(most, 2) <= len(ins) <= most:
            raise PlanError(f"{ref}: inputs={inputs!r}, out={out!r}: {kind!r} takes one output and "
                            + {1: "one input", 2: "two inputs", 3: "two or three inputs"}[most])
        edge = [[n for tok in side.split() for n in ([None] * len(tok) if set(tok) == {"-"} else [tok])] for side in (top, bottom)]
        if max(map(len, edge)) > 3:
            raise PlanError(f"{ref}: a gate has room for three pins at the top and three at the bottom")
        bad = [n for n in low.split() if n not in edge[0] + edge[1]]
        if bad:
            raise PlanError(f"{ref}: low= names {', '.join(bad)}, which isn't in top= or bottom=")
        sym, unit, free = self._take(ref, [*ins, *outs, *(n for row in edge for n in row if n)])
        said = logic_of(sym.value)
        if said and said != (kind, schmitt):
            raise PlanError(f"{ref} is a {sym.value}: that is kind={said[0]!r}, schmitt={said[1]}, not {kind!r}, schmitt={schmitt}")
        for n, wrong in [*((n, ("output", "tri_state", "open_collector")) for n in ins), (outs[0], ("input",))]:
            if free[n].type in wrong:
                raise PlanError(f"{ref} pin {n} is an {'input' if n == outs[0] else 'output'} in its symbol")
        rows = {1: [0], 2: [1, -1], 3: [1, 0, -1]}[len(ins)]
        pins = [(free[n], -3 * U, y * U, 0, 3 * U + _gate_back(kind, y * U)) for n, y in zip(ins, rows)]
        pins.append((free[outs[0]], 3 * U, 0, 180, 3 * U - _GATE - (2 * _BUBBLE if _GATES[kind][1] else 0)))
        graphics = _gate(kind, schmitt)
        for side, row in zip((1, -1), edge):
            for i, n in enumerate(row):
                if n:
                    x = (i - (len(row) > 1)) * U
                    y = ((_GATE - x) / 2 if most == 1 else _GATE if x < 0 else math.sqrt(_GATE ** 2 - x * x) if kind in ("and", "nand")
                         else _GATE - 4.498 + math.sqrt(4.498 ** 2 - (x + 0.635) ** 2))
                    if n in low.split():
                        graphics.append(_circle(x, side * (y + _BUBBLE), _BUBBLE, w=0.254))
                        y += 2 * _BUBBLE
                    pins.append((free[n], x, side * 3 * U, 270 if side > 0 else 90, 3 * U - y))
        return self._put_own(ref, at, Shape(graphics, pins, names=False), sym, unit, pin or ins[0], flip, text,
                             "buffer" if most == 1 else "gate", (ins[0], outs[0]))

    def pair(self, ref, at, ends, joined, common="cathode", kind="d", pin=None, flip=False, text="above") -> Placed:
        """Two diodes in one case that share an end, like a BAV70 or a BAW56.

        ends="1 2" is each diode's own pin, top one first; joined="3" is the
        pin they share, which common= says is the cathode or the anode. Read
        them from the datasheet. kind="schottky" or "zener" draws that sort.
        kind="tvs" is two two-way surge diodes, like a PESD5V0S2BT: those have
        no cathode, so common= says nothing.
        The shared pin is on the right, flip=True puts it on the left. at is
        where the first of ends lands, or the pin named by pin=. .start is the
        first of ends and .end the shared pin. Two diodes in a row between two
        rails, like a BAV99, are put(..., kind="clamp")."""
        own, one = ends.split(), joined.split()
        if len(own) != 2 or len(one) != 1:
            raise PlanError(f"{ref}: ends={ends!r}, joined={joined!r}: give each diode's own pin, then the one pin they share")
        if common not in ("cathode", "anode"):
            raise PlanError(f"{ref}: common={common!r}: use cathode or anode")
        if kind not in _PAIR_KINDS:
            raise PlanError(f"{ref}: kind={kind!r}: use " + ", ".join(_PAIR_KINDS))
        sym, unit, free = self._take(ref, [*own, *one])
        for n, role in [] if kind == "tvs" else [(own[0], common == "anode"), (own[1], common == "anode"), (one[0], common == "cathode")]:
            name = plain(free[n].name).upper().rstrip("0123456789")
            if name in (_ANODE if role else _CATHODE):       # role: this pin is a cathode
                raise PlanError(f"{ref} pin {n} is called {plain(free[n].name)}, so it isn't the {'cathode' if role else 'anode'}")
        pins = [(free[n], *base) for n, base in zip([*own, *one], _PAIR_PINS)]
        return self._put_own(ref, at, Shape(_pair(kind, common), pins, names=False), sym, unit, pin or own[0], flip,
                             text, "pair", (own[0], one[0]))

    def bridge(self, ref, at, ac, dc, pin=None, flip=False, text="above") -> Placed:
        """A bridge rectifier in one case, as its four diodes.

        ac="1 2" is the two AC pins, top one first; dc="3 4" is the plus and
        then the minus. Read them from the datasheet. The AC pins are on the
        left, 2 apart, and the DC pins on the right, 6 apart; flip=True swaps
        the sides. at is where the first AC pin lands, or the pin named by
        pin=. .start and .end are the plus and the minus."""
        inn, out = ac.split(), dc.split()
        if len(inn) != 2 or len(out) != 2:
            raise PlanError(f"{ref}: ac={ac!r}, dc={dc!r}: give the two AC pins, then the plus and the minus")
        sym, unit, free = self._take(ref, [*inn, *out])
        for n, wrong, role in ((out[0], "-", "plus"), (out[1], "+", "minus")):
            if plain(free[n].name) == wrong:
                raise PlanError(f"{ref} pin {n} is called {plain(free[n].name)}, so it isn't the {role}")
        pins = [(free[n], *base) for n, base in zip([*inn, *out], _BRIDGE_PINS)]
        return self._put_own(ref, at, Shape(_BRIDGE, pins, names=False), sym, unit, pin or inn[0], flip, text, "bridge", out)

    def coils(self, ref, at, left="", right="", across="", dots="", free="", core=True, pitch=2, pin=None,
              flip=False, text="above") -> Placed:
        """A transformer or a common-mode choke as its windings, side by side.

        left="1 2 3 / 5 4" is the windings on the left, top one first, each
        with its pins top to bottom: its two ends, and a tap between them if
        it has one. right= is the other side. across="1 2 / 4 3" lays the
        windings flat instead, one under the other, each with its left pin and
        its right pin: for a choke in two lines, or a current transformer.
        pitch= is how far apart those lie. dots="3 5 8" puts the dot at those
        ends: only where the datasheet does. free="6 / 7 9" is the pins that
        join nothing, left and right, under the windings. core=False leaves the
        core's lines out. at is where the first pin lands, or the pin named by
        pin=. flip=True swaps left and right. .start and .end are the ends of
        the first winding."""
        def windings(words):
            return [w.split() for w in words.split("/")] if words.strip() else []
        sides, rows = [windings(left), windings(right)], windings(across)
        spare = [w.split() for w in free.split("/")] if free else []
        if bool(rows) == bool(sides[0] or sides[1]):
            raise PlanError(f"{ref}: coils() takes left= and right=, or across=")
        for w in rows + sides[0] + sides[1]:
            if len(w) < 2 or rows and len(w) != 2:
                raise PlanError(f"{ref}: {' '.join(w)!r} isn't a winding: it needs its two ends"
                                + ("" if rows else ", and any tap between them"))
        if len(spare) > 2 or rows and spare:
            raise PlanError(f"{ref}: free= is the open pins on the left / on the right, with left= and right=")
        spare += [[]] * (2 - len(spare))
        wound = [n for w in rows + sides[0] + sides[1] for n in w]
        sym, unit, by = self._take(ref, wound + spare[0] + spare[1])
        lost = [n for n in dots.split() if n not in wound]
        if lost:
            raise PlanError(f"{ref}: dots= names {', '.join(lost)}, which is on no winding")
        used = [n for n in spare[0] + spare[1] if (net := self.plan.net_of(sym, by[n])) and len(net.pins) > 1]
        if used:
            raise PlanError(f"{ref}: free= names {', '.join(used)}, which joins something")
        dotted, graphics, pins = set(dots.split()), [], []

        def dot(x, y):
            graphics.append(_circle(x, y, 0.254, w=T, fill="outline"))
        if rows:
            for i, (a, b) in enumerate(rows):
                y = -i * pitch * U
                up = 1 if i == len(rows) - 1 and i else -1      # the last one's round side faces the core above it
                graphics += _coil(4, lambda cx, cy, y=y, up=up: (-2.54 - cy, y + up * cx))
                pins += [(by[a], -5.08, y, 0, 2.54), (by[b], 5.08, y, 180, 2.54)]
                for n, x in ((a, -1.905), (b, 1.905)):
                    if n in dotted:
                        dot(x, y - up * 0.762)
                if i and core:
                    graphics += [_poly((-2.54, y + pitch * U / 2 + c), (2.54, y + pitch * U / 2 + c), w=T) for c in (_CORE, -_CORE)]
        else:
            tall = [sum(2 * (len(w) - 1) for w in side) + max(len(side) - 1, 0) for side in sides]
            low = -max(tall) * U
            for side, out in zip((0, 1), (-1, 1)):
                y = -((max(tall) - tall[side]) // 2) * U
                for w in sides[side]:
                    for i, n in enumerate(w):
                        pins.append((by[n], out * 7.62, y, 0 if out < 0 else 180, 2.54))
                        graphics.append(_poly((out * 5.08, y), (out * 1.905, y), w=T))
                        if n in dotted:
                            dot(out * 2.667, y - 0.762 if i < len(w) - 1 else y + 0.762)
                        if i < len(w) - 1:
                            graphics += _coil(4, lambda cx, cy, y=y, out=out: (out * (1.905 - cx), y + cy))
                            y -= 2 * U
                    y -= U
                for i, n in enumerate(spare[side]):
                    pins.append((by[n], out * 7.62, low - (i + 1) * U, 0 if out < 0 else 180, 2.54))
            if core:
                graphics += [_poly((c, 0), (c, low), w=T) for c in (-_CORE, _CORE)]
            if any(spare):                     # an open pin ends on the case
                foot = low - (max(map(len, spare)) + 0.5) * U
                graphics.append(_poly((-5.08, 1.27), (5.08, 1.27), (5.08, foot), (-5.08, foot), (-5.08, 1.27)))
        first = (rows or sides[0] or sides[1])[0]
        return self._put_own(ref, at, Shape(graphics, pins, names=False), sym, unit, pin or first[0], flip, text,
                             "coils", (first[0], first[-1]))

    def _put_own(self, ref, at, sh, sym, unit, pin, flip, text, kind, ends):
        """Place a symbol that has a call of its own, with its pin on at."""
        mirror = "y" if flip else None
        on, at = Placed(self, sym, unit, sh, (0.0, 0.0), 0, mirror, kind)[pin], pt(at)
        pl = self._place(sym, unit, sh, ((at.x - on.x) * U, (at.y - on.y) * U), 0, mirror, kind)
        pl.start, pl.end = pl[ends[0]], pl[ends[1]]
        self._fields(pl, text)
        return pl

    def ic(self, ref, at, left="", right="", top="", bottom="", unit=None, w=None, h=None, pin=None,
           text=None, pitch=1.0, names=True, says=None) -> Placed:
        """Draw a part as a box with its pins where the plan says.

        Each side is a string of pin numbers or names, top to bottom or left to
        right; a name takes every pin with that name not already used, and "-"
        leaves a gap. at is the box's top left corner, or, with pin=, where
        that pin's tip lands. Call it again with the same ref for another part
        of the same chip (its power pins, a bank): that makes a second unit.
        says={"1": "5 V in"} writes what a pin is for inside the box: for a
        connector, whose symbol only numbers its pins. On the top and the
        bottom the words stand level at the pin, so keep them short, and
        says={"5 6 7 8": "V+"} writes them once for pins side by side."""
        says = {str(k): v for k, v in (says or {}).items()}
        groups = {k: k.split() for k in says}
        sides = {k: v.split() if isinstance(v, str) else list(v) for k, v in
                 (("left", left), ("right", right), ("top", top), ("bottom", bottom))}
        plan = self.plan
        asked = [t for toks in sides.values() for t in toks if set(t) != {"-"}]
        if unit is None:
            sym, unit = plan.unit_with(self._sym(ref), asked)
        else:
            sym = self._sym(ref, unit)
        pool = [p for p in sym.pins if (ref, p.num) not in plan.used_pins]
        placed: dict[str, list] = {}
        taken = set()
        for side, toks in sides.items():
            row = []
            for tok in toks:
                if set(tok) == {"-"}:
                    row += [None] * len(tok)
                    continue
                hit = [p for p in pool if p.num == tok and p.num not in taken]
                if not hit:
                    hit = [p for p in pool if p.num not in taken and tok in (plain(p.name), p.name)]
                if not hit:
                    left_over = ", ".join(f"{p.num}:{plain(p.name)}" for p in pool if p.num not in taken)
                    other = [k[1] for k, s in sorted(plan.syms.items()) if k[0] == ref and s is not sym
                             and any(tok in (p.num, p.name, plain(p.name)) for p in s.pins)]
                    raise PlanError(f"{ref} has no free pin {tok!r} in unit {sym.unit}"
                                    + (f": it is in unit {other[0]}, and one box takes the pins of one unit" if other else "")
                                    + f". Free: {left_over or 'none'}")
                taken |= {p.num for p in hit}
                row += hit
            placed[side] = row
        plan.used_pins |= {(ref, n) for n in taken}
        nl, nr, nt, nb = (len(placed[k]) for k in ("left", "right", "top", "bottom"))

        lost = sorted({n for g in groups.values() for n in g} - taken)
        if lost:
            raise PlanError(f"{ref}: says= names pins that aren't drawn here: {', '.join(lost)}")
        ends = {side: [p.num for p in placed[side] if p] for side in ("top", "bottom")}
        spoken = {side: [k for k, g in groups.items() if set(g) <= set(ends[side])] for side in ends}
        level = {k for ks in spoken.values() for k in ks}
        apart = sorted(k for k, g in groups.items() if len(g) > 1 and k not in level)
        if apart:
            raise PlanError(f"{ref}: says= takes several pins at once only on the top or the bottom, not {', '.join(apart)}")

        def nw(side):
            return max([text_w(plain(p.name)) for p in placed[side] if p is not None and names
                        and p.name != p.num] + [text_w(says[p.num]) for p in placed[side] if p and p.num in says] or [0.0])
        lw, rw, th, bh = nw("left"), nw("right"), nw("top"), nw("bottom")
        need_w = max(lw + rw + 5.08, (max(nt, nb) + 1) * pitch * U, 4 * U)
        if nt or nb:
            need_w = max(need_w, 2 * max(lw, rw) + (max(nt, nb) + 0.5) * pitch * U) if lw or rw else need_w
        width = max(math.ceil(need_w / U - 1e-6), w or 0)
        if (max(nt, nb) % 2 == 0) == (width % 2 == 0):      # so a middle pin sits on the grid
            width += 0 if width * 2 % 2 == 0 else 1
        head = math.ceil((th + 0.6) / U) if nt and (nl or nr) else 0
        foot = math.ceil((bh + 0.6) / U) if nb and (nl or nr) else 0
        if level:                # words that lie level need one line, and the names of the pins aren't drawn
            head, foot = (1 if spoken["top"] else 0), (1 if spoken["bottom"] else 0)
        rows = max(nl, nr) * pitch
        height = max(rows + head + foot, h or 0, 2 if (nl or nr) else 3)
        W, H = width * U, height * U
        # A number like H10 or A4-B9 is wider than a one-unit pin and would run over the box's edge.
        long = max((len(p.num) for row in placed.values() for p in row if p), default=0)
        # A no-connect cross sits on the pin's tip, so a two-digit number needs room beside it too.
        bare = any(p and plan.net_of(sym, p) is None for row in placed.values() for p in row)
        ln = max(1, math.ceil(long / 2), 2 if bare and long > 1 else 1) * U
        pins = []
        for side, row in placed.items():
            n = len(row)
            for i, p in enumerate(row):
                if p is None:
                    continue
                if side in ("left", "right"):
                    y = -(head + 0.5 + i * pitch) * U
                    pins.append((p, -ln if side == "left" else W + ln, y, 0 if side == "left" else 180, ln))
                else:
                    x0 = math.floor((width - (n - 1) * pitch) / 2 * 2) / 2
                    x = (x0 + i * pitch) * U
                    pins.append((p, x, ln if side == "top" else -H - ln, 270 if side == "top" else 90, ln))
        same = all(p.name == p.num or not p.name for p, *_ in pins) or bool(says)
        sh = Shape([("rect", ((0, 0), (W, -H)), 0.254, "background")], pins, names=names and not same)
        ox, oy = pt(at).x * U, pt(at).y * U
        if pin is not None:
            want = [t for t in pins if t[0].num == str(pin)] or [t for t in pins if plain(t[0].name) == str(pin)]
            if not want:
                raise PlanError(f"{ref} has no pin {pin!r} in this unit")
            ox, oy = ox - want[0][1], oy + want[0][2]
        else:                    # rows sit half a pitch in: keep pins on whole units
            oy -= U / 2
        pl = self._place(sym, unit, sh, (ox, oy), 0, None, "ic")
        pl.start = pl.end = pl.pins[0][1] if pl.pins else Pt(ox / U, oy / U)
        pl.size = (width, height)
        self._ic_fields(pl, text, nt, nb)
        at_x = {p.num: x for p, x, *_ in pins}
        for side, keys in spoken.items():
            for k in keys:
                xs = [at_x[n] for n in groups[k]]
                self._text(ox + (min(xs) + max(xs)) / 2, oy + (0.9 if side == "top" else H - 0.9 - 1.27), says[k], 1.27, False, INK, "center")
                self.texts[-1]["inside"] = True
        for p, x, y, _a, _n in pins:
            if p.num in says and p.num not in level:
                on_left = x < 0
                self._text(ox + (0.9 if on_left else W - 0.9), oy - y - 0.635, says[p.num], 1.27, False, INK,
                           "left" if on_left else "right")
                self.texts[-1]["inside"] = True
        return pl

    def _ic_fields(self, pl, text, nt, nb):
        x0, y0, x1, y1 = pl.box(pins=False)
        ref, val = pl.sym.ref, pl.sym.value
        mode = text or "above"
        if mode == "above":
            if nt:                       # beside the top pins
                left_pin = min(p.x for _q, p in pl.pins if p.dir == "up") * U
                need = max(text_w(ref), text_w(val)) + 1.5
                last = max((p for _q, p in pl.pins if p.dir == "up"), key=lambda p: p.x)
                wide = text_w(last.net.name()) / 2 + 0.9 if last.net and last.net.power else 0
                x = x0 if left_pin - x0 > need else last.x * U + max(1.9, wide)
            else:
                x = x0
            just = "left"
            if not nt and text_w(val) > x1 - x0 and not any(p.dir == "left" for _q, p in pl.pins):
                x, just = x1, "right"    # a long value runs away from the pins, not over them
            pl.fields = {"Reference": (x, y0 - 3.05, just), "Value": (x, y0 - 1.15, just)}
        elif mode == "below":
            pl.fields = {"Reference": (x0, y1 + 1.4, "left"), "Value": (x0, y1 + 3.3, "left")}
        elif mode == "right":
            pl.fields = {"Reference": (x1 + 1.27, (y0 + y1) / 2 - 1.0, "left"),
                         "Value": (x1 + 1.27, (y0 + y1) / 2 + 1.0, "left")}
        elif mode == "inside":
            pl.fields = {"Reference": ((x0 + x1) / 2, (y0 + y1) / 2 - 1.0, None),
                         "Value": ((x0 + x1) / 2, (y0 + y1) / 2 + 1.0, None)}
        else:
            raise PlanError(f"text={mode!r}: use above, below, right or inside")

    def _amp_fields(self, pl, side):
        """The reference and the value beside the last top or bottom pin, over the triangle's slope or the gate's edge."""
        if side not in ("above", "below"):
            raise PlanError(f"text={side!r}: use above or below")
        x0, y0, x1, y1 = pl.outline()
        flip, over = bool(pl.mirror), side == "above"
        tips = [p.x * U for _q, p in pl.pins if p.dir == ("up" if over else "down")]
        near = (x1 if flip else x0) if not tips else min(tips) - 0.9 - PIN_ROOM if flip else max(tips) + 0.9
        slope = (y1 - y0) / 2 * (1 - abs(near - (x1 if flip else x0)) / (x1 - x0) if pl.kind in _TRIANGLES else 1)
        if over and sum(p.dir == ("left" if flip else "right") for _q, p in pl.pins) > 1:
            slope = max(slope, U + 1.5)          # clear of the number on the upper of two outputs
        if over and pl.kind != "amp":
            slope = max(slope, 1.7)              # clear of the number on a gate's output
        mid, just = (y0 + y1) / 2, "right" if flip else "left"
        rows = [mid - slope - 3.1, mid - slope - 1.2] if over else [mid + slope + 1.2, mid + slope + 3.1]
        pl.fields = {"Reference": (near, rows[0], just), "Value": (near, rows[1], just)}
        if not pl.sym.value or pl.sym.value == pl.sym.ref:
            pl.fields = {"Reference": (near, rows[1 if over else 0], just)}

    def _fields(self, pl, side):
        if pl.kind in ("gate", *_TRIANGLES):
            return self._amp_fields(pl, side)
        x0, y0, x1, y1 = pl.cross or pl.box(pins=False)      # a name keeps clear of the cross
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        two = {"right": ((x1 + 0.9, cy - 0.98, "left"), (x1 + 0.9, cy + 0.98, "left")),
               "left": ((x0 - 0.9, cy - 0.98, "right"), (x0 - 0.9, cy + 0.98, "right")),
               "above": ((cx, y0 - 2.95, None), (cx, y0 - 1.05, None)),
               "below": ((cx, y1 + 1.05, None), (cx, y1 + 2.95, None)),
               "split": ((cx, y0 - 1.05, None), (cx, y1 + 1.05, None))}
        if pl.kind in _THROUGH_KINDS:       # the wire passes at its middle: both lines go above it
            two |= {k: ((two[k][0][0], cy - 3.1, two[k][0][2]), (two[k][1][0], cy - 1.2, two[k][1][2])) for k in ("left", "right")}
        if pl.kind == "relay":              # clear of the pin numbers, which stand beside its body
            two |= {k: tuple((x, y + d, j) for x, y, j in two[k]) for k, d in (("above", -1.8), ("below", 1.8))}
        if pl.kind in ("coils", "bridge"):              # its top line is a pin's, with the number standing on it
            two["above"] = tuple((x, y - 1.8, j) for x, y, j in two["above"])
        if pl.kind in ("opto", "pair"):     # a long part name reaches past the box, over the pin numbers
            two["above"] = tuple((x, y - 0.8, j) for x, y, j in two["above"])
        if side not in two:
            raise PlanError(f"text={side!r}: use " + ", ".join(two))
        val = pl.sym.value
        a, b = two[side]
        said = pl.kind == "tp" and (val.upper() in ("TESTPOINT", "TP") or any(n and val == n.name() for n in (q.net for _p, q in pl.pins)))
        if not val or val == pl.sym.ref or said:     # a test pad named for its net: the wire says it already
            pl.fields = {"Reference": (a[0], (a[1] + b[1]) / 2 if side in ("left", "right") else b[1], a[2])}
        else:
            pl.fields = {"Reference": a, "Value": b}

    def mark(self, ref, at, text="above") -> Placed:
        """A mounting hole, a logo or a fiducial. A hole that joins a net gets
        a pin at the bottom to wire from."""
        sym = self._sym(ref)
        nets = {self.plan.net_of(sym, p) for p in sym.pins}
        if len(nets) > 1:
            raise PlanError(f"{ref}: its pins are on different nets: draw it with ic()")
        wired = nets not in (set(), {None})
        pins = [(p, 0, -2.54, 90, 1.27) if wired else (p, 0, 0, 270, 0.0) for p in sym.pins]
        sh = Shape([_circle(0, 0, 1.27, w=T), _circle(0, 0, 0.635)], pins, numbers=False, names=False)
        p = pt(at)
        pl = self._place(sym, sym.unit, sh, (p.x * U, p.y * U), 0, None, "mark")
        pl.start = pl.end = pl.pins[0][1] if pl.pins else p
        self._fields(pl, text)
        return pl

    def sheet(self, name, at, title=None, says="", left="", right="", w=None) -> Placed:
        """The box for another sheet: its title, what is on it, and its pins on
        the sides given (left= and right= as for ic()). Pages are numbered in
        the order their boxes are placed. DATA[0..7] on a side is the eight wires
        DATA0 to DATA7 as one line, {NAME} the wires p.bus() put in that group."""
        sym = self._sym(f"sheet {name}")
        rows, groups = {}, {}
        by = {p.name: p for p in sym.pins}
        for side, toks in (("left", left), ("right", right)):
            row = rows[side] = []
            for tok in toks.split() if isinstance(toks, str) else toks:
                if set(tok) == {"-"}:
                    row += [None] * len(tok)
                elif tok not in by and (wires := self.plan.group(tok)):
                    lost = [w for w in wires if w not in by]
                    if lost:
                        raise PlanError(f"sheet {name}: {tok} holds {', '.join(lost)}, which "
                                        "the sheet has no pin for or which is placed already")
                    groups[tok] = wires
                    row.append(self.plan.group_pin(sym, tok, [by.pop(w) for w in wires]))
                elif tok not in by:
                    raise PlanError(f"sheet {name} has no pin {tok!r}; it has {', '.join(p.name for p in sym.pins)}")
                else:
                    row.append(by.pop(tok))
        if by:
            raise PlanError(f"sheet {name}: pins not placed: {', '.join(by)}")
        title = title or sym.value
        page = f"page {PAGE.format(sym.file)}"
        head = 2.0 + text_h(title, 1.8) + (1.3 + text_h(says) if says else 0) + 0.8
        head = math.ceil(head / U)
        n = max(len(rows["left"]), len(rows["right"]))
        names = [max([text_w(p.name) for p in rows[k] if p] or [0]) for k in rows]
        width = max(math.ceil((max(sum(names) + 9.0, text_w(title, 1.8) * 1.1 + 16, text_w(says) + 4)) / U), w or 0)
        W, H = width * U, (head + n + (0.5 if n else 0)) * U
        pins = [(p, 0 if side == "left" else W, -(head + 0.5 + i) * U, 0 if side == "left" else 180, 0.0)
                for side, row in rows.items() for i, p in enumerate(row) if p]
        sh = Shape([("rect", ((0, 0), (W, -H)), 0.2, "none")], pins)
        sh.groups = groups
        ox, oy = pt(at).x * U, (pt(at).y - 0.5) * U
        pl = self._place(sym, 1, sh, (ox, oy), 0, None, "sheet")
        pl.start = pl.end = pl.pins[0][1] if pl.pins else pt(at)
        pl.size = (width, H / U)
        self._text(ox + 2, oy + 1.8, title, 1.8, True, ACCENT)
        self.texts[-1]["inside"] = True
        self._text(ox + W - 2, oy + 2.1, page, 1.27, False, MUTED, "right")
        self.texts[-1]["inside"] = True
        if says:
            self._text(ox + 2, oy + 3.1 + text_h(title, 1.8), says)
            self.texts[-1]["inside"] = True
        return pl

    # ---- groups of parts

    def chain(self, at, refs, dir="down", gap=0.0, **kw) -> list[Placed]:
        """Two-pin parts in series from a point, each on the net the last ended on."""
        out, here = [], pt(at)
        for r in refs:
            pl = self.put(r, here, dir, **kw)
            out.append(pl)
            here = pl.end
            if gap and r is not refs[-1]:
                dx, dy = DIRS[dir]
                nxt = Pt(here.x + dx * gap, here.y + dy * gap, here.net)
                self.wire(here, nxt)
                here = nxt
        return out

    def bank(self, at, refs, pitch=None, text="right") -> list[Placed]:
        """Parts side by side between the same two nets: one wire along the
        top, one along the bottom, and one symbol for each. Without pitch=
        they stand as close as their values allow."""
        at = pt(at)
        if pitch is None:
            wide = max(max(text_w(self._sym(r).value), text_w(r)) for r in refs)
            cross = 2.0 if any(_unfitted(self._sym(r)) for r in refs) else 0.0     # it is wider than the part
            pitch = math.ceil((wide + 2 * 2.032 + 0.9 + 1.0 + cross) / U * 2) / 2
        out = []
        first = None
        for i, r in enumerate(refs):
            net = at.net if first is None else first.start.net
            pl = self.put(r, Pt(at.x + i * pitch, at.y, net), "down", text=text)
            if first is not None:
                if pl.end.net is not first.end.net:
                    raise PlanError(f"{r} and {refs[0]} don't join the same two nets: draw them apart")
                self.wire(out[-1].start, pl.start)
                self.wire(out[-1].end, pl.end)
            first = first or pl
            out.append(pl)
        return out

    # ---- wires and names

    def wire(self, *pts, route="hv") -> Pt:
        """A wire through these points. Where two aren't in line it turns once:
        level first (hv) or upright first (vh)."""
        pts = [pt(p) for p in pts]
        net = next((p.net for p in pts if p.net is not None), None)
        cs = [cell(p) for p in pts]
        self.ends |= {cs[0], cs[-1]} | set(cs)
        for a, b in zip(cs, cs[1:]):
            if a[0] != b[0] and a[1] != b[1]:
                k = (b[0], a[1]) if route == "hv" else (a[0], b[1])
                self.segs += [(a, k), (k, b)]
            elif a != b:
                self.segs.append((a, b))
        last = pts[-1]
        return Pt(last.x, last.y, net, last.dir)

    @staticmethod
    def _plain_too(net, name) -> bool:
        """Does this sheet write the net's page name as a plain name as well?"""
        return bool(net.hiers) and name in net.plain_too

    def label(self, at, side="right", stub=None, net=None, flag=False, turn="right") -> Pt:
        """This net's name, written over a stub that runs out from the point.
        From "up" or "down" the stub turns level to the right, or turn="left"."""
        at = pt(at)
        n = net or at.net
        if n is None:
            raise PlanError(f"label at {at}: this point's net isn't known; start from a pin")
        kind, name, shape = self.plan.tag(n)
        if kind == "hierarchical_label" and not flag and self._plain_too(n, name) and any(
                lb["net"] is n and lb["kind"] == kind for s in self.plan.sections.values() for lb in s.labels):
            kind = "label"                       # the first and every chip pin show the flag to the other pages
        dx, dy = DIRS[side]
        if kind in ("power",):
            return self.power(at if not stub else self.wire(at, at.out(stub)), side)
        w = text_w(name)
        if dy:                                   # turn level: a name reads best flat
            knee = at.down(1) if dy > 0 else at.up(1)
            self.wire(at, knee)
            return self.label(Pt(knee.x, knee.y, n), turn, stub, flag=flag)
        if kind == "label":
            length = stub if stub is not None else math.ceil((w + 0.6) / U * 2) / 2
            end = Pt(at.x + dx * length, at.y, n)
            if length:
                self.wire(at, end)
            # on the stub's free end, the name running back over the wire (or on
            # outward, when the stub is too short for it): a label at the pin
            # leaves that end bare, and ERC calls it unconnected
            back = (dx < 0) == (length * U >= w)
            self.labels.append(dict(net=n, kind=kind, name=name, shape=shape, c=cell(end),
                                    just="left" if back else "right", ang=0 if back else 180,
                                    room=length * U))
        else:
            length = stub if stub is not None else 1.0
            end = Pt(at.x + dx * length, at.y, n)
            if length:
                self.wire(at, end)
            self.labels.append(dict(net=n, kind=kind, name=name, shape=shape, c=cell(end),
                                    just="left" if dx > 0 else "right", ang=0 if dx > 0 else 180, room=None))
        return end

    def _step_off(self, c) -> tuple[tuple, str]:
        """(cell, justify) for a name on the upright wire through c: one cell off
        to the side with room, so its first letter doesn't sit on the wire."""
        flat = any(a[1] == b[1] == c[1] and min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and a != b for a, b in self.segs)
        up = any(a[0] == b[0] == c[0] and min(a[1], b[1]) <= c[1] <= max(a[1], b[1]) and a != b for a, b in self.segs)
        return (c, "left") if flat or not up else ((c[0] + 1, c[1]), "left")

    def _name_beside(self, c, **lb):
        """Write a name at c, or a cell to the side when c is on an upright wire."""
        spots = [self._step_off(c)]
        if spots[0][0] != c:
            spots.append(((c[0] - 1, c[1]), "right"))
        taken = [b for k, _w, b in self.boxes() if k not in ("art", "lead") and not (k == "wire" and b[0] == b[2] == c[0] * C)]

        def free(spot):
            x0, y0, x1, y1 = sl.label_text_box(lb["name"], (spot[0][0] * C, spot[0][1] * C), spot[1], False)
            return not any(min(x1, b[2]) - max(x0, b[0]) > 0.1 and min(y1, b[3]) - max(y0, b[1]) > 0.1 for b in taken)
        to, just = next((t for t in spots if free(t)), spots[0])
        if to != c:
            self.segs.append((c, to))
            self.ends |= {c, to}
        self.labels.append(dict(c=to, just=just, ang=0 if just == "left" else 180, **lb))

    def name(self, at) -> None:
        """This net's name on a wire that is already there, reading right from the point."""
        at = pt(at)
        if at.net is None:
            raise PlanError(f"name at {at}: this point's net isn't known")
        kind, name, shape = self.plan.tag(at.net)
        if self._plain_too(at.net, name):
            kind = "label"
        if kind != "label":
            raise PlanError(f"{name} is a {kind.replace('_', ' ')}: use label()")
        self.ends.add(cell(at))
        self._name_beside(cell(at), net=at.net, kind=kind, name=name, shape=shape, room=None)

    def power(self, at, side=None) -> Pt:
        """The power symbol of this point's net: supplies up, grounds down, or
        turned to a side where there is no room."""
        at = pt(at)
        if at.net is None or not at.net.power:
            raise PlanError(f"{at.net.name() if at.net else at} has no power symbol")
        side = side or ("down" if at.net.low else "up")
        self.powers.append(dict(net=at.net, proto=at.net.power[0], c=cell(at), side=side))
        self.ends.add(cell(at))
        return at

    gnd = power

    def nc(self, at):
        self.ncs.append(cell(at))

    # ---- words, tables, graphs

    def text(self, at, s, size=1.27, bold=False, color=INK, just="left", italic=False):
        """Text whose first line starts at a point (plan units)."""
        p = pt(at)
        self._text(p.x * U, p.y * U, s, size, bold, color, just, italic)

    def _text(self, x, y, s, size=1.27, bold=False, color=INK, just="left", italic=False):
        self.texts.append(dict(x=x, y=y, s=s, size=size, bold=bold, color=color, just=just, italic=italic))

    def note(self, s, title=None, at=None, side="below"):
        """A few lines that explain or work something out. Without at= it goes
        under the drawing (or side="right" of it)."""
        if at is not None:
            p = pt(at)
            return self._note(p.x * U, p.y * U, s, title)
        (self.below if side == "below" else self.beside).append(("note", (s, title)))

    def _note(self, x, y, s, title):
        """Draw it; returns its size in mm."""
        w, h = 0.0, 0.0
        if title:
            self._text(x, y, title, 1.27, True, ACCENT)
            w, h = text_w(title) * 1.08, 2.4
        s = s.strip("\n")
        self._text(x, y + h, s)
        return max(w, text_w(s)), h + text_h(s) + 0.6

    def table(self, rows, title=None, at=None, side="below"):
        """Rows of words; the first row is the heading."""
        rows = [[str(c) for c in r] for r in rows]
        if at is not None:
            p = pt(at)
            return self._table(p.x * U, p.y * U, rows, title)
        (self.below if side == "below" else self.beside).append(("table", (rows, title)))

    def _table(self, x, y, rows, title):
        top = y
        if title:
            self._text(x, y, title, 1.27, True, ACCENT)
            y += 2.6
        cols = [max(text_w(r[i]) for r in rows if i < len(r)) + 2.4 for i in range(max(map(len, rows)))]
        rh = 2.6
        w = sum(cols)
        self.shapes.append(("rect", (x, y), (x + w, y + rh), 0, FRAME, (226, 233, 243)))
        self.shapes.append(("rect", (x, y), (x + w, y + rh * len(rows)), 0.15, FRAME, None))
        for i in range(1, len(rows)):
            self.shapes.append(("line", [(x, y + rh * i), (x + w, y + rh * i)], 0.1, FRAME))
        cx = x
        for i, cw in enumerate(cols):
            if i:
                self.shapes.append(("line", [(cx, y), (cx, y + rh * len(rows))], 0.1, FRAME))
            for j, r in enumerate(rows):
                if i < len(r):
                    self._text(cx + 1.0, y + rh * j + 0.66, r[i], 1.27, j == 0)
            cx += cw
        return w, y + rh * len(rows) - top + 0.8

    def plot(self, curves, x="", y="", title=None, points=(), size=(20, 10), at=None, side="below",
             xlim=None, ylim=None):
        """A small line graph. curves: [(xs, ys, name)], points: [(x, y, words)]."""
        args = (curves, x, y, title, points, size, xlim, ylim)
        if at is not None:
            p = pt(at)
            return self._plot(p.x * U, p.y * U, *args)
        (self.below if side == "below" else self.beside).append(("plot", args))

    def _plot(self, x, y, curves, xl, yl, title, points, size, xlim, ylim):
        top = y
        if title:
            self._text(x, y, title, 1.27, True, ACCENT)
            y += 3.0
        xs = [v for c in curves for v in c[0]] + [p[0] for p in points]
        ys = [v for c in curves for v in c[1]] + [p[1] for p in points]
        xt, yt = nice_ticks(*(xlim or (min(xs), max(xs)))), nice_ticks(*(ylim or (min(ys), max(ys))))
        ylw = max(text_w(tick(v, yt)) for v in yt)
        w, h = size[0] * U, size[1] * U
        if yl:
            self._text(x, y, yl, 1.27, False, MUTED)
            y += 2.8
        x0, y1 = x + ylw + 1.4, y + h
        pw = w - ylw - 1.4

        def X(v):
            return x0 + (v - xt[0]) / (xt[-1] - xt[0]) * pw

        def Y(v):
            return y1 - (v - yt[0]) / (yt[-1] - yt[0]) * h
        for v in yt:
            self.shapes.append(("line", [(x0, Y(v)), (x0 + pw, Y(v))], 0.05, (205, 211, 221)))
            self._text(x0 - 0.9, Y(v) - 0.635, tick(v, yt), 1.27, False, MUTED, "right")
        for v in xt:
            self.shapes.append(("line", [(X(v), y), (X(v), y1)], 0.05, (205, 211, 221)))
            self._text(X(v), y1 + 0.9, tick(v, xt), 1.27, False, MUTED, "center")
        self.shapes.append(("line", [(x0, y), (x0, y1), (x0 + pw, y1)], 0.15, MUTED))
        if xl:
            self._text(x0 + pw / 2, y1 + 3.0, xl, 1.27, False, MUTED, "center")
        names: list = []
        for i, (cx, cy, name) in enumerate(curves):
            col = SERIES[i % len(SERIES)]
            self.shapes.append(("line", [(X(a), Y(b)) for a, b in zip(cx, cy)], 0.3, col))
            if name:
                names.append((name, col, [(X(a), Y(b)) for a, b in zip(cx, cy)]))
        busy: list[tuple] = []
        for px, py, words in points:
            near = [min(((X(a) - X(px)) ** 2 + (Y(b) - Y(py)) ** 2, i % len(SERIES)) for a, b in zip(cx, cy))
                    for i, (cx, cy, _name) in enumerate(curves)] if len(curves) > 1 else []
            hue = SERIES[min(near)[1]] if near and min(near)[0] < 4.0 else SERIES[1]
            self.shapes.append(("dot", (X(px), Y(py)), 0.55, hue))
            right = X(px) + 1.2 + text_w(words) > x0 + pw
            self._text(X(px) + (-1.2 if right else 1.2), Y(py) - 2.2, words, 1.27, True, hue,
                       "right" if right else "left")
            w = text_w(words) * 1.08
            left = X(px) - 1.2 - w if right else X(px) + 1.2
            busy.append((left, Y(py) - 2.2, left + w, Y(py) - 0.6))
        lines = [t for *_n, run in names for t in _dense(run)]
        for name, col, run in names:             # by its curve's right end, on no curve and no other word
            w, spots = text_w(name), []
            for a, b in reversed(run):
                right = min(a, x0 + pw) - 0.6
                spots += [(right, b - 2.4), (right, b + 0.8)]
            spots = [t for t in spots if t[0] - w >= x0 + 0.3 and t[1] >= y - 1.0 and t[1] + 1.4 <= y1] or spots[:1]

            def cost(t, w=w):
                box = (t[0] - w - 0.2, t[1] - 0.1, t[0] + 0.2, t[1] + 1.5)
                return sum(box[0] <= a <= box[2] and box[1] <= b <= box[3] for a, b in lines) + 50 * sum(
                    min(box[2], o[2]) > max(box[0], o[0]) and min(box[3], o[3]) > max(box[1], o[1]) for o in busy)
            tx, ty = min(spots, key=cost)        # the first of the best
            self._text(tx, ty, name, 1.27, False, col, "right")
            busy.append((tx - w, ty, tx, ty + 1.4))
        return w + 2, y1 - top + (4.8 if xl else 2.6)

    def flow(self, steps, at=None, side="below"):
        """A row of boxes with arrows between: [(title, words)] or titles."""
        if at is not None:
            p = pt(at)
            return self._flow(p.x * U, p.y * U, steps)
        (self.below if side == "below" else self.beside).append(("flow", (steps,)))

    def _flow(self, x, y, steps):
        steps = [(s, "") if isinstance(s, str) else s for s in steps]
        up = max(text_h(head) for head, _w in steps) - text_h(" ")       # a title of two lines pushes the words down
        cx, h = x, 6.3 + up + max(text_h(words or " ") for _h, words in steps)
        for i, (head, words) in enumerate(steps):
            w = max(text_w(head) * 1.08, text_w(words)) + 3.6
            self.shapes.append(("rect", (cx, y), (cx + w, y + h), 0.2, ACCENT, (240, 245, 251)))
            self._text(cx + w / 2, y + (1.6 if words else (h - text_h(head)) / 2), head, 1.27, True, ACCENT, "center")
            if words:
                self._text(cx + w / 2, y + 4.5 + up, words, 1.27, False, INK, "center")
            cx += w
            if i < len(steps) - 1:
                self.shapes.append(("line", [(cx, y + h / 2), (cx + 6, y + h / 2)], 0.25, ACCENT))
                self.shapes.append(("line", [(cx + 4.6, y + h / 2 - 0.8), (cx + 6, y + h / 2),
                                             (cx + 4.6, y + h / 2 + 0.8)], 0.25, ACCENT))
                cx += 6
        return cx - x, h + 1

    def blocks(self, grid, links, at=None, side="below", **what):
        """Boxes on a grid with arrows that branch and come back: how a signal
        and the supplies go through the board. grid: rows of names, "-" for an
        empty place. links: "a > b: words", "a <> b" both ways, "a => b" a
        supply, "a <=> b" a supply both ways. what: name=(title, words, sheet), sheet= gives its page number."""
        if at is not None:
            p = pt(at)
            return self._blocks(p.x * U, p.y * U, grid, links, what)
        (self.below if side == "below" else self.beside).append(("blocks", (grid, links, what)))

    def _blocks(self, x, y, grid, links, what):
        full = {}
        for k, v in what.items():
            head, words, sheet = ((v,) if isinstance(v, str) else tuple(v)) + ("",) * (3 - (1 if isinstance(v, str) else len(v)))
            full[k] = (head, words, f"page {PAGE.format(self._sym(f'sheet {sheet}').file)}" if sheet else "")
        try:
            boxes, lines, words, w, h = sb.layout(grid, full, links, text_w, text_h, ACCENT, SUPPLY)
        except sb.BlockError as e:
            raise PlanError(str(e)) from None
        for _k, x0, y0, x1, y1, head, says, rail in boxes:
            col = SUPPLY if rail else ACCENT
            self.shapes.append(("rect", (x + x0, y + y0), (x + x1, y + y1), 0.2, col, (252, 244, 238) if rail else (240, 245, 251)))
            tall = text_h(head) + (1.3 + text_h(says) if says else 0)
            top, mid = y + y0 + (y1 - y0 - tall) / 2, x + (x0 + x1) / 2
            self._text(mid, top, head, 1.27, True, col, "center")
            if says:
                self._text(mid, top + text_h(head) + 1.3, says, 1.27, False, INK, "center")
        for pts, col, wide in lines:
            self.shapes.append(("line", [(x + a, y + b) for a, b in pts], wide, col))
        for a, b, s, just, col in words:
            self._text(x + a, y + b, s, 1.27, False, col, just)
        if len({"=" in lk["how"] for lk in sb.parse(grid, full, links)[1]}) == 2:
            spot = sb.room(w, h, (36, 2), lines, boxes, words, text_w, text_h)
            kx, ky = spot or (0, h + 2.6)
            for i, (s, col, wide) in enumerate((("signal", ACCENT, 0.25), ("supply", SUPPLY, 0.45))):
                self.shapes.append(("line", [(x + kx + 20 * i, y + ky + 1), (x + kx + 20 * i + 6, y + ky + 1)], wide, col))
                self._text(x + kx + 20 * i + 7, y + ky + 0.35, s, 1.27, False, col)
            h += 0 if spot else 4.4
        return w, h + 1

    # ---- what the plan left open

    def _touch(self) -> dict:
        """cell -> how many pins of placed parts sit there."""
        t = defaultdict(int)
        for pl in self.parts:
            for _p, a in pl.pins:
                t[cell(a)] += 1
        return t

    def _on_wire(self, c) -> bool:
        return any((a[0] == b[0] == c[0] and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])) or
                   (a[1] == b[1] == c[1] and min(a[0], b[0]) <= c[0] <= max(a[0], b[0])) for a, b in self.segs)

    def finish(self):
        """End every pin nothing was drawn to: its power symbol, its name, or a
        no-connect. Neighbouring pins on one net share one end."""
        if self.done:
            return
        self.done = True
        tags = {lb["c"] for lb in self.labels} | {pw["c"] for pw in self.powers} | set(self.ncs)
        touch = self._touch()
        for pl in self.parts:
            todo = []
            for p, a in pl.pins:
                c = cell(a)
                if c in tags or self._on_wire(c) or (touch[c] > 1 and not all(
                        cell(a2) == c for _q, a2 in pl.pins if cell(a2) == c)):
                    continue
                if touch[c] > sum(1 for _q, a2 in pl.pins if cell(a2) == c):
                    continue                       # another part's pin meets it
                if a.net is None:
                    if c not in self.ncs:
                        self.ncs.append(c)
                    continue
                todo.append((p, a))
            seen = set()
            for i, (_p, a) in enumerate(todo):
                if i in seen:
                    continue
                run = [a]
                for j in range(i + 1, len(todo)):
                    b = todo[j][1]
                    last = run[-1]
                    near = abs(b.x - last.x) + abs(b.y - last.y) <= 1.01 and (b.x == last.x or b.y == last.y)
                    if b.net is a.net and b.dir == a.dir and near:
                        run.append(b)
                        seen.add(j)
                self._end(pl, run, [x[1] for x in todo])

    def _end(self, pl, run, others):
        a = run[0]
        net, d = a.net, a.dir
        if not net.names() and len(net.pins) == 1:
            return None                           # it was left open, and still is
        kind, _name, _shape = self.plan.tag(net)
        stub = 1.0
        if len(run) > 1:
            outs = [r.out(stub) for r in run]
            for r, o in zip(run, outs):
                self.wire(r, o)
            self.wire(outs[0], outs[-1])
            low = net.low
            pick = (outs[-1] if low else outs[0]) if d in ("left", "right") else outs[len(outs) // 2]
            a = Pt(pick.x, pick.y, net, d)
        if kind != "power":
            return self.label(a, d, flag=pl.kind == "ic")
        if d in ("up", "down"):
            want = "down" if net.low else "up"
            if want != d:                     # a ground on a top pin: hook round
                side = a.right(1.5)
                self.wire(a, a.out(0.5 if len(run) == 1 else 0), a.out(0.5 if len(run) == 1 else 0).to_x(side.x))
                return self.power(Pt(side.x, a.out(0.5 if len(run) == 1 else 0).y, net), want)
            return self.power(a, d)
        # a side pin: upright symbol when the rows beyond it are free, else on its side
        ys = [o.y for o in others if o.dir == d and o.net is not net] + \
             [o.y for _p, o in pl.pins if o.dir == d and o.net is not net]
        clear = not any(0 < (y - a.y) * (1 if net.low else -1) <= 2.01 for y in ys)
        if clear:
            if len(run) == 1:
                a = self.wire(a, a.out(stub))
            return self.power(Pt(a.x, a.y, net), None)
        return self.power(a, d)

    # ---- extent

    def boxes(self) -> list[tuple]:
        """(kind, what, box) of everything drawn, mm in section coordinates."""
        out = []
        for pl in self.parts:
            out += [("part", pl.sym.ref, b) for b in pl.bodies()]
            out.append(("art", None, pl.box()))              # its pins count for the frame, not for overlaps
            for nm, (x, y, just) in pl.fields.items():
                s = pl.sym.ref if nm == "Reference" else pl.sym.value
                out.append(("text", f"{pl.sym.ref} {nm.lower()} {s!r}", sl.text_box(s, (x, y), just)))
            for num, b in pl.number_boxes():
                out.append(("num", f"{pl.sym.ref}'s pin number {num}", b))
            for num, b in pl.leads():
                out.append(("lead", f"{pl.sym.ref}'s pin {num}", b))
        for a, b in self.segs:
            out.append(("wire", None, (min(a[0], b[0]) * C, min(a[1], b[1]) * C,
                                       max(a[0], b[0]) * C, max(a[1], b[1]) * C)))
        for c in self.ncs:
            out.append(("art", None, (c[0] * C - 0.7, c[1] * C - 0.7, c[0] * C + 0.7, c[1] * C + 0.7)))
        for lb in self.labels:
            x, y = lb["c"][0] * C, lb["c"][1] * C
            if lb["kind"] == "label":
                b = sl.label_text_box(lb["name"], (x, y), lb["just"], False)
            else:
                k = sl.PORT_TEXT[lb["kind"]]
                b = sl.text_box(lb["name"], (x + (k if lb["ang"] == 0 else -k), y), lb["just"])
                b = (min(b[0], x), b[1] - 0.3, max(b[2], x), b[3] + 0.3)
                if self.plan.grouped(lb):
                    far = _stub_end(lb)
                    b = sl.label_text_box(lb["name"], (far[0] * C, y), "left" if lb["ang"] else "right", False)
            out.append(("name", lb["name"], b))
            if lb.get("pages"):
                out.append(("name", f"{lb['name']} page numbers", _pages_box(lb)))
        for pw in self.powers:
            out.append(("power", pw["net"].name(), power_box(pw)))
        for t in self.texts:
            w = text_w(re.sub(r"@[^@]*@", "00", t["s"]), t["size"]) * (1.08 if t["bold"] else 1)    # a page number to come
            h = text_h(t["s"], t["size"])
            x = t["x"] - (w if t["just"] == "right" else w / 2 if t["just"] == "center" else 0)
            out.append(("art" if t.get("inside") else "text", t["s"].split("\n")[0][:40], (x, t["y"], x + w, t["y"] + h)))
        for s in self.shapes:
            pts = [s[1], s[2]] if s[0] == "rect" else s[1] if s[0] == "line" else [s[1]]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            out.append(("art", None, (min(xs), min(ys), max(xs), max(ys))))
        return out

    def _seat_pages(self):
        """Put the page numbers a name goes on to after it, or under or over it
        where something is in the way. With no room at all they are left off."""
        left, _y0, right, _y1 = self.extent()
        for lb in self.labels:
            if not _port_words(lb):
                continue
            lb["pages"] = None
            if self.plan.ports == "off":
                continue
            rest = [(b[0] - 0.05, b[1] - 0.05, b[2] + 0.05, b[3] + 0.05) if k == "wire" else b   # a wire's box is flat
                    for k, _w, b in self.boxes() if k != "art"]
            for spot in ("beside", "under", "over")[:2 if self.plan.grouped(lb) else 3]:     # its name is over the wire
                x0, y0, x1, y1 = _pages_box(lb | {"pages": spot})
                if self.plan.ports == "snug" and (x0 < left - PORT_OVER or x1 > right + PORT_OVER):
                    continue
                m = 0.3 if spot == "beside" else 0.05       # under a name the next row is close
                if not any(min(x1 + 0.45, b[2]) > max(x0 - 0.45, b[0]) and min(y1 + m, b[3]) > max(y0 - m, b[1]) for b in rest):
                    lb["pages"] = spot
                    break

    def extent(self) -> tuple:
        bs = [b for _k, _w, b in self.boxes() if not (_w or "").endswith(" page numbers")] or [(0, 0, 0, 0)]
        bs += [(b[0] + PORT_OVER, b[1], b[2], b[3]) if lb["ang"] else (b[0], b[1], b[2] - PORT_OVER, b[3])
               for lb in self.labels if lb.get("pages") for b in [_pages_box(lb)]]
        return (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))

    def close(self):
        """Finish the circuit, then set the notes that flow round it."""
        self.finish()
        self._seat_pages()
        draw = {"note": self._note, "table": self._table, "plot": self._plot, "flow": self._flow, "blocks": self._blocks}
        bare = not self.parts and not self.texts and not self.shapes
        order = ((self.beside, True), (self.below, False))
        for group, right in order[::-1] if bare else order:     # with no circuit the notes come first, on the left
            if not group:
                continue
            empty = not self.parts and not self.texts and not self.shapes
            x0, y0, x1, y1 = self.extent()
            x, y = (x1 + 6.35, y0) if right else (x0, y1 + (0 if empty else 4.4))
            for kind, args in group:
                _w, h = draw[kind](x, y, *args)
                y += h + 1.8
        x0, y0, x1, y1 = self.extent()
        head = 4.6 + (2.6 if self.purpose else 0)
        tw = max(text_w(self.title, 2.0) * 1.1, text_w(self.purpose or ""))
        self.head = head
        self.origin = (x0, y0)
        self.w = max(x1 - x0, tw) + 2 * PAD
        self.content_w = x1 - x0
        self.h = y1 - y0 + 2 * PAD + head
        self.natural = (self.w, self.h)


def _stub_end(lb) -> tuple:
    """Where the wire ends under a name that crosses pages in a group. The name is a plain
    one then, so it runs back over the wire, in the place its flag would have had."""
    n = int((sl.PORT_TEXT[lb["kind"]] + text_w(lb["name"])) / C)
    return lb["c"][0] + (-n if lb["ang"] else n), lb["c"][1]


def _port_words(lb) -> str:
    """What stands after a name that leaves the page: the pages it goes on to."""
    goes = getattr(lb["net"], "goes", None) if lb["kind"] == "hierarchical_label" else None
    if not goes:
        return ""
    return f"p {ON_PAGES.format('|'.join(goes))}" if len(goes) <= 4 else f"{len(goes)} pages"


def _pages_box(lb) -> tuple:
    """Where those words go; every page number has the room of the longest one."""
    s = re.sub(r"@[^@]*@", lambda m: ", ".join(["0" * lb["net"].digits] * (m[0].count("|") + 1)), _port_words(lb))
    w, h, d = text_w(s, PORT_SIZE), text_h("0", PORT_SIZE), -1 if lb["ang"] else 1
    k = sl.PORT_TEXT[lb["kind"]]
    a = lb["c"][0] * C + d * (k + (text_w(lb["name"]) + PORT_GAP if lb["pages"] == "beside" else 0))
    y = lb["c"][1] * C - h / 2 + {"beside": 0, "under": 1, "over": -1}[lb["pages"]] * (h / 2 + 1.25)
    return min(a, a + d * w), y, max(a, a + d * w), y + h


ROT_TP = {"up": 0, "left": 90, "down": 180, "right": 270}


def _power_reach(proto) -> tuple[float, float]:
    """How far from its pin a power symbol's name goes: with the symbol upright,
    and on its side. KiCad's own symbols are 2.54 mm tall or less, +VDC is not."""
    reach = 0.0
    if proto is not None and proto.geo and proto.pins:
        y = proto.pins[0].ly
        reach = max((abs(v - y) for g in proto.geo["graphics"] for v in (g.bounds[1], g.bounds[3])), default=0.0)
    return max(3.75, reach + 1.21), max(3.1, reach + 0.56)


def power_box(pw) -> tuple:
    """Box of a power symbol and its name, mm."""
    x, y = pw["c"][0] * C, pw["c"][1] * C
    dx, dy = DIRS[pw["side"]]
    s = pw["net"].name() if not pw.get("proto") else pw["proto"].value
    w = text_w(s)
    r = 1.27
    over, beside = _power_reach(pw.get("proto"))
    over, beside = over + 0.85, beside + 0.1 + w
    if dy:
        a = (x - max(w / 2, r), min(y, y + dy * over), x + max(w / 2, r), max(y, y + dy * over))
    else:
        a = (min(x, x + dx * beside), y - r, max(x, x + dx * beside), y + r)
    return a


def _dense(run) -> list[tuple]:
    """Points no more than 0.3 mm apart along a drawn curve."""
    out = list(run[:1])
    for (a, b), (c, d) in zip(run, run[1:]):
        n = max(1, math.ceil(max(abs(c - a), abs(d - b)) / 0.3))
        out += [(a + (c - a) * i / n, b + (d - b) * i / n) for i in range(1, n + 1)]
    return out


def nice_ticks(lo, hi, n=5):
    if hi == lo:
        hi = lo + 1
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw * 0.999)
    a = math.floor(lo / step + 1e-9) * step
    out = [a]
    while out[-1] < hi - step * 1e-6:
        out.append(out[-1] + step)
    return out


def tick(v, ticks) -> str:
    step = ticks[1] - ticks[0]
    d = max(0, -math.floor(math.log10(step) + 1e-9))
    if abs(step * 10 ** d - round(step * 10 ** d)) > 1e-6:
        d += 1
    return f"{v:.{d}f}"


def two_ends(sym, kind, anode=None):
    """The pin drawn first (top) and the other: anode first for a diode, + for
    an electrolytic, the lower pin number for the rest."""
    ps = sym.pins
    if anode is not None:
        a = next((p for p in ps if p.num == str(anode)), None)
        k = next((p for p in ps if p is not a), None)
        if a is None or k is None:
            raise PlanError(f"{sym.ref} has no pin {anode} for anode=: it has {', '.join(p.num for p in ps)}")
        return a, k
    if kind == "photo":
        by = {plain(p.name).upper(): p for p in ps}
        c, e = (next((by[n] for n in _PIN_ALIASES[k] if n in by), None) for k in "CE")
        if c is None or e is None:
            raise PlanError(f"{sym.ref}: can't tell its collector from its emitter ({', '.join(by)}): read which it is "
                            "in the datasheet and give the collector's number as anode=")
        return c, e
    if kind in ("d", "led", "zener", "schottky", "tvs", "cp"):
        up = [plain(p.name).upper() for p in ps]
        a = next((p for p, n in zip(ps, up) if n in _ANODE), None)
        k = next((p for p, n in zip(ps, up) if n in _CATHODE), None)
        if a is not None and k is not None and a is not k:
            return a, k
        if kind != "tvs" and kind != "cp":
            raise PlanError(f"{sym.ref}: can't tell its anode from its cathode ({', '.join(up)}): "
                            f"read which it is in the datasheet and say p.anodes({sym.ref}='2')")
    order = sorted(ps, key=lambda p: (len(p.num), p.num))
    first = order[0]
    second = next((p for p in order[1:]), None)
    return first, second


ONE_WAY = re.compile(r"\bSM[ABCDF]J?\d+(\.\d+)?A\b")      # SMBJ15A clamps one way, SMBJ15CA both


def guess_kind(sym, n=None) -> str:
    """The usual symbol for a part; n is how many of its pins join something."""
    pre = re.match(r"[A-Z]+", sym.ref.upper())
    pre = pre[0] if pre else ""
    n = n or len(sym.pins)
    words = f"{sym.value} {sym.lib_id}".upper()
    names = {plain(p.name).upper().rstrip("0123456789") for p in sym.pins}
    if pre == "TP" or n == 1:
        return "tp"
    if n == 2 or pre in ("SW", "S") and n == 4:
        table = {"R": "r", "C": "c", "L": "l", "FB": "fb", "F": "fuse", "D": "d", "LED": "led", "Y": "xtal", "X": "xtal",
                 "SW": "sw", "S": "sw", "JP": "jumper", "RT": "r", "RV": "varistor", "RS": "r", "TVS": "tvs", "Z": "zener"}
        k = table.get(pre, "ic")
        if pre in ("Q", "T") and names in ({"C", "E"}, {"COLLECTOR", "EMITTER"}):      # no base: light turns it on
            return "photo"
        if pre == "TH" and "PTC" not in words:
            return "ntc"
        if pre == "RV" and re.search(r"POT|TRIM", words):       # a trimmer wired as a resistor
            return "r"
        if k == "d":
            if re.search(r"LED|RED|GREEN|BLUE|ORANGE|YELLOW|WHITE|AMBER", words):
                return "led"
            if re.search(r"TVS|SMAJ|SMBJ|SMCJ|SMF\d|ESD|PESD", words):
                return "tvs"
            if re.search(r"BZT|BZX|MMSZ|ZENER", words):
                return "zener"
            if re.search(r"SCHOTTKY|SS\d\d|B5819|BAT\d|MBR|SK\d|PMEG|SB\d", words):
                return "schottky"
        return k
    if pre in ("Q", "M", "T") and {"G", "D", "S"} <= names:
        return "pmos" if re.search(r"P-?CH|PMOS|AO3401|SI2301|DMP|FDN\d+P|BSS84|IRLML6402|P-MOS", words) else "nmos"
    if pre in ("Q", "T") and {"B", "C", "E"} <= names:
        return "pnp" if re.search(r"PNP|3906|BC807|BC85[678]|SS8550|S8550", words) else "npn"
    return "ic"


# ------------------------------------------------------------------------ plan

_DRIVES = ("output", "power_out", "tri_state", "open_collector", "open_emitter")
_LISTENS = ("input", "power_in")
PLUG = re.compile(r"(J|P|CN|CON)\d")       # a connector's reference


def _way(here: str, ends: dict[str, dict]) -> str:
    """Which way a net goes at the edge of the sheet `here`: a label's shape.
    ends: sheet -> {"types": its pin types there, "shapes": its labels' shapes}.
    What the pins can't settle keeps a direction somebody gave it, when the
    sheets' labels differ and one of them sends: an "input" that no sheet sends to
    says nothing, and neither does the same "input" on every sheet.
    A connector's pin names its direction as seen from the card or from the cable, and libraries
    differ, so such a type ("plugs") counts only when nothing else settles it."""
    if any(e.get("plugs") for e in ends.values()):
        way = _way(here, {k: {**e, "plugs": None, "types": e["types"] | ({"passive"} if e.get("plugs") else set())}
                          for k, e in ends.items()})
        if way != "passive":
            return way
        ends = {k: {**e, "types": e["types"] | (e.get("plugs") or set())} for k, e in ends.items()}
    mine = ends[here]
    from_ = {k for k, e in ends.items() if e["types"] & set(_DRIVES)}
    talk = {k for k, e in ends.items() if e["types"] - set(_LISTENS)}
    if not from_ and len(talk) == 1:             # one side can drive it, the rest only listen
        from_ = talk
    if from_ and from_ != set(ends):
        return "output" if here in from_ else "input"
    if len(talk) > 1 and all("bidirectional" in ends[k]["types"] for k in talk):
        return "bidirectional"
    given = set().union(*(e["shapes"] for e in ends.values()))
    if len(given) > 1 and given - {"input", "passive"} and len(mine["shapes"]) == 1:
        return next(iter(mine["shapes"]))
    return "passive"


def link_pages(top: Path, sheets: dict[Path, Page]) -> None:
    """Give every net that leaves its sheet .goes, the paths of the other sheets
    with a part on it, and .way, the direction its label points."""
    root = re.search(r'\(uuid "([^"]+)"\)', sheets[top].text)[1]
    seats, up = [], {}                           # each time a sheet is used: (path, file)

    def find(a):
        while up.setdefault(a, a) != a:
            a = up[a]
        return a

    def walk(file, path):
        seats.append((path, file))
        ports = defaultdict(list)
        for n in sheets[file].nets:
            for name, _shape in n.hiers:
                ports[name].append(n)
            for name in {g[0] for g in n.globals}:
                up[find((path, id(n)))] = find(("global", name))
        for box in sheets[file].boxes:
            child = file.parent / box.file
            if child not in sheets:
                continue
            below = walk(child, f"{path}/{box.uuid}")
            for pin in box.pins:
                n = sheets[file].pin_net.get((box.key(), pin.num))
                for m in below.get(pin.name, ()) if n is not None else ():
                    up[find((f"{path}/{box.uuid}", id(m)))] = find((path, id(n)))
        return ports
    walk(top, f"/{root}")
    joined = defaultdict(dict)                   # net over the project -> sheet -> what it finds there
    for path, file in seats:
        for n in sheets[file].nets:
            ends = [(p.type, bool(PLUG.match(s.ref)) and p.type in ("input", "output")) for s, p in n.pins if not isinstance(s, SheetBox)]
            if ends and (n.hiers or n.globals or any(isinstance(s, SheetBox) for s, _p in n.pins)):
                e = joined[find((path, id(n)))].setdefault(path, {"types": set(), "plugs": set(), "shapes": set()})
                e["types"] |= {kind for kind, plug in ends if not plug}
                e["plugs"] |= {kind for kind, plug in ends if plug}
                e["shapes"] |= {x[1] for x in n.hiers}
    used = Counter(file for _path, file in seats)
    for path, file in seats:
        for n in sheets[file].nets:
            ends = joined.get(find((path, id(n))), {})
            if used[file] == 1 and path in ends and len(ends) > 1:     # a sheet used twice goes to other pages each time
                n.goes = [k for k in ends if k != path]
                n.digits = len(str(len(seats)))
                n.way = _way(path, ends)
    for file, sheet in sheets.items():           # a box's pins point the way the labels inside do
        for box in sheet.boxes:
            if used[child := file.parent / box.file] == 1:
                box.ways = {h[0]: n.way for n in sheets[child].nets if hasattr(n, "way") for h in n.hiers}


class Plan:
    """What draw(p) fills in: sections, and how they sit on the page."""

    def __init__(self, sheet: sl.Sheet, ports: str = "free"):
        self.sheet = sheet
        self.ports = ports                       # page numbers after names: "free", "snug" (no wider for them) or "off"
        self.syms = {s.key(): s for s in sheet.syms if not s.is_power}
        self.flags = [s for s in sheet.syms if s.is_flag]
        self.sections: dict[str, Section] = {}
        self.order: list = []
        self.used_pins: set = set()
        self.claims: dict[str, dict[int, tuple]] = defaultdict(dict)   # ref -> unit -> (sym, shape)
        self.heading = self.sub = None
        self.about_sec = None
        self.paper = None
        self.papers = PAPERS                     # what arrange() may pick from
        self.flags_across = None                 # nets in each row of the Power flags box
        self.draft = False                       # a picture of what is placed so far
        self.todo: list[str] = []                # what a draft still lacks
        self.over = ""                           # what would put it on the next smaller paper
        self.aux: Section | None = None
        self.anode_pins: dict[str, str] = {}
        self.aliases: dict[str, list[str]] = {}  # group -> its wires, as p.bus() says
        self.group_nets: dict[str, sl.Net] = {}  # the line each group is drawn as
        self.in_group = {w: g for g, (wires, _way) in sheet.bundles.items() for w in wires}   # wires the sheet above groups
        self._join_hidden()
        dup = len([s for s in sheet.syms if not s.is_power]) - len(self.syms)
        if dup:
            raise PlanError(f"{dup} parts share a reference: annotate the sheet first")

    def _join_hidden(self):
        """A symbol may stack its spare supply pins, hidden, on one that shows.
        KiCad joins them there, so they have that pin's net."""
        for s in self.sheet.syms:
            if s.is_power:
                continue
            shown = {sl.cell(s.pin_page(p)): self.sheet.pin_net.get((s.key(), p.num)) for p in s.visible_pins()}
            for p in s.pins:
                n = shown.get(sl.cell(s.pin_page(p))) if p.hidden else None
                if n is not None and (s.key(), p.num) not in self.sheet.pin_net:
                    self.sheet.pin_net[(s.key(), p.num)] = n
                    n.pins.append((s, p))

    # ---- used by plans

    def title(self, text, sub=""):
        self.heading, self.sub = text, sub

    def section(self, name, title, purpose="") -> Section:
        if name in self.sections:
            raise PlanError(f"two sections called {name!r}")
        s = self.sections[name] = Section(self, name, title, purpose)
        return s

    def about(self, title="About this board", purpose="") -> Section:
        """The box along the foot of the page, beside the title block."""
        self.about_sec = Section(self, "about", title, purpose)
        return self.about_sec

    def rows(self, *rows):
        """How the boxes sit: each row is a list of section names, left to
        right; a tuple inside a row is a stack, top to bottom. "flags" is the
        Power flags box, which sits at the foot of the page when no row names
        it (or beside a row, when that saves a paper size)."""
        self.order = [list(r) for r in rows]

    def flag_rows(self, across):
        """How many nets stand in each row of the Power flags box. A sheet with many
        supplies gets a flat box from 4 or 5; without this it has two or three to a row."""
        if across < 1:
            raise PlanError("flag_rows(across=) needs 1 or more")
        self.flags_across = across

    def upright(self):
        """Turn the paper on its short side: an A2 is then as wide as a level A3,
        so its text is as big on a screen, and the reader scrolls down. For a
        sheet too full for A3 whose own net names keep it from being split."""
        self.papers = UPRIGHT

    def anodes(self, **pins):
        """p.anodes(D1="2"): which pin is the anode, for diodes whose symbols
        only number them, wherever they are drawn (put, bank or chain)."""
        self.anode_pins.update({k: str(v) for k, v in pins.items()})

    def bus(self, name, wires):
        """Wires that run between sheet boxes as one line: put {NAME} on the boxes'
        sides instead of the wires. DATA[0..7] needs no p.bus(): its wires are
        DATA0 to DATA7. Each wire keeps its own name on the other sheets."""
        wires = wires.split() if isinstance(wires, str) else list(wires)
        if not re.fullmatch(r"[^\s{}\"\\]+", name) or len(wires) < 2 or len(set(wires)) < len(wires):
            raise PlanError(f"bus({name!r}): a group has a name without spaces or braces, and two wires or more, each once")
        self.aliases[name] = wires

    # ---- used by sections

    def group(self, name) -> list[str] | None:
        """The wires of a group, or None when nothing says what is in it."""
        return sbus.members(name, self.aliases)

    def group_pin(self, sym, name, pins) -> sl.Pin:
        """The one pin that stands for these, on the line of their group."""
        for p in pins:
            n = self.net_of(sym, p)
            if n is None or self.tag(n)[:2] != ("label", p.name):
                raise PlanError(f"{sym.ref}: {p.name} can't go in the group {name}: on this sheet its wire "
                                f"{'joins nothing' if n is None else 'is called ' + n.name()}")
        if name not in self.group_nets:
            net = self.group_nets[name] = sl.Net(0)
            net.locals = [name]
        self.sheet.pin_net[(sym.key(), name)] = self.group_nets[name]
        return sl.Pin(name, name, "passive", 0.0, 0.0, 0.0, 1, False, 0.0)

    def grouped(self, lb) -> bool:
        """Does this name's wire go to the sheet above in a group? KiCad then wants a plain name."""
        return lb["kind"] == "hierarchical_label" and lb["name"] in self.in_group

    def net_of(self, sym, pin):
        for u in {sym.unit, 1}:
            n = self.sheet.pin_net.get(((sym.ref, u), pin.num))
            if n is not None:
                return n
        return None

    def symbol_for(self, sym, drawn) -> str:
        """How to draw a diode, switch, transistor, thermistor, amplifier or gate that
        ic() made a plain box. drawn names the pins on that box that are joined to something."""
        if self.crystal_ends(sym):
            return "draw it with put()"
        names = [plain(p.name).upper().rstrip("0123456789") for p in sym.pins]
        if len(names) == 4 and {"+", "-"} < set(names) and set(names) <= {"+", "-", "~", "AC"}:
            return "draw it with bridge()"
        if re.match(r"(U|IC)\d", sym.ref.upper()):
            shape = boxed_shape(sym.value, drawn)
            return f"draw it with {shape}(), once for each {'gate' if shape == 'gate' else 'amplifier'} in it" if shape else ""
        if not re.match(r"(Q|D|SW|S|LED|TH)\d", sym.ref.upper()):
            return ""
        kind = guess_kind(sym, len(sym.pins) - self.spare(sym))
        for trio in ("GDS", "BCE"):
            if len(names) == 6 and all(names.count(c) == 2 for c in trio):
                return f"draw each half with put(..., half='{trio[0]} {trio[1]} {trio[2]} pin numbers')"
        if kind in THREE_PIN:
            return "draw it with put()"
        if kind in TWO_PIN:
            if kind in ("d", "led", "zener", "schottky"):
                try:
                    two_ends(sym, kind)
                except PlanError:
                    return ""                    # its pins don't say which end is which
            return "draw it with put()"
        return ""

    def crystal_ends(self, sym):
        """The two crystal pins of a 4-pin crystal whose other two are its case
        (on a ground, or joined to nothing); None for any other part."""
        ref, words = sym.ref.upper(), f"{sym.value} {sym.lib_id}"
        if len(sym.pins) != 4 or not (re.match(r"Y\d", ref) or
                                      re.match(r"X\d", ref) and re.search(r"xtal|crystal|[MK]Hz", words, re.I)):
            return None
        nets = [(p, self.net_of(sym, p)) for p in sym.pins]
        ends = [(p, n) for p, n in nets if n is not None and not n.low and not n.rail]
        case = [n for _p, n in nets if n is None or n.low]
        if len(ends) != 2 or len(case) != 2 or ends[0][1] is ends[1][1]:
            return None
        return ends[0][0], ends[1][0]

    def spare(self, sym) -> int:
        """1 for a three-pin part with one pin that joins nothing, else 0."""
        return int(len(sym.pins) == 3 and sum(self.net_of(sym, p) is None for p in sym.pins) == 1)

    def next_unit(self, ref):
        return max(self.claims[ref], default=0) + 1

    def unit_with(self, sym, toks) -> tuple:
        """(symbol, unit number) to draw these pins as. On a sheet that has the
        chip in several units it is the first one that still has them all."""
        units = [s for (ref, _u), s in sorted(self.syms.items()) if ref == sym.ref]
        if len(units) > 1:
            def free(s):
                return {t for p in s.pins if (s.ref, p.num) not in self.used_pins for t in (p.num, p.name, plain(p.name))}
            sym = next((s for s in units if set(toks) <= free(s)), sym)
            if sym.unit not in self.claims[sym.ref]:
                return sym, sym.unit
            return sym, max(self.next_unit(sym.ref), max(s.unit for s in units) + 1)
        return sym, self.next_unit(sym.ref)

    def claim(self, sym, unit, shape, sec):
        if unit in self.claims[sym.ref]:
            raise PlanError(f"{sym.ref} is drawn twice (again in section {sec.key})")
        self.claims[sym.ref][unit] = (sym, shape)
        self.used_pins |= {(sym.ref, p.num) for p, *_ in shape.pins}

    def tag(self, net):
        """(kind, name, shape) of the name to write for a net."""
        if net.power:
            return "power", net.power[0].value, ""
        if net.hiers:
            name, shape = net.hiers[0]
            return "hierarchical_label", name, getattr(net, "way", shape)
        if net.globals:
            return "global_label", *net.globals[0]
        if net.locals:
            return "label", net.locals[0], ""
        raise PlanError(f"the net at {', '.join(f'{s.ref}.{p.num}' for s, p in net.pins)} has no name, "
                        "so it can't leave its wire: draw all of it in one section")

    # ---- checks and completion

    def box(self, name) -> Section:
        """The box a row names: a section, or the Power flags."""
        return self.sections[name] if name in self.sections or not self.aux else self.aux

    def complete(self):
        bad = []
        missing = sorted({s.ref for k, s in self.syms.items()
                          if (s.ref not in self.claims) or (k[1] > 1 and k[1] not in self.claims[s.ref])})
        if missing:
            bad.append(f"not drawn: {', '.join(missing)}")
        for ref, units in self.claims.items():
            if ref in missing:
                continue
            pins = {p.num for k, s in self.syms.items() if k[0] == ref for p in s.pins}
            left = sorted(pins - {p.num for _s, sh in units.values() for p, *_ in sh.pins}
                          - {w for _s, sh in units.values() for wires in sh.groups.values() for w in wires})
            if left:
                names = {p.num: plain(p.name) for k, s in self.syms.items() if k[0] == ref for p in s.pins}
                bad.append(f"{ref}: pins not placed: " + ", ".join(f"{n}:{names[n]}" for n in left))
        flat = [n for r in self.order for n in _names(r) if n != "flags" or n in self.sections]
        if not self.order:
            self.order = [[n] for n in self.sections]
        elif len(flat) != len(set(flat)) or set(flat) - set(self.sections):
            twice = sorted({n for n in flat if flat.count(n) > 1})
            raise PlanError("rows() and the sections don't match: " + (f"{twice} listed twice" if twice else
                            f"no section called {sorted(set(flat) - set(self.sections))}"))
        elif set(self.sections) - set(flat):
            odd = [n for n in self.sections if n not in flat]
            bad.append(f"rows() and the sections don't match: {odd} not in rows()")
            self.order += [[n] for n in odd]
        if bad and not self.draft:
            raise PlanError("; ".join(bad))
        self.todo = bad
        for s in self.sections.values():
            s.finish()
        self._extras()
        if not self.aux and "flags" not in self.sections:      # a row named it, and this sheet needs none
            self.order = [r for r in (_without(r, "flags") for r in self.order) if r]
        self._name_wires()
        for s in self.all_sections():
            s.close()

    def _just_over(self, names, needs) -> str:
        """How far the page missed the next smaller paper, when a little tightening would do."""
        i = names.index(self.paper)
        if not i:
            return ""
        w, h = (d - 2 * MARGIN for d in SIZES[names[i - 1]])
        miss = min(((max(0.0, a - w), max(0.0, b - h)) for a, b, _fh in map(needs, (False, True) if self.order else (False,))), key=sum)
        if miss[0] > w * 0.15 or miss[1] > h * 0.15:
            return ""
        return f"{names[i - 1]} if it were " + " and ".join(
            f"{math.ceil(m)} mm {word}" for m, word in zip(miss, ("narrower", "shorter")) if m)

    def all_sections(self):
        return [*self.sections.values(), *([self.about_sec] if self.about_sec else []),
                *([self.aux] if self.aux else [])]

    def _groups(self, sec):
        """Connected pieces of a section: [(cells, pin nets, tag names)]."""
        parent: dict = {}

        def find(a):
            parent.setdefault(a, a)
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a
        nodes = set(sec.ends) | {lb["c"] for lb in sec.labels} | {p["c"] for p in sec.powers}
        pins = [(pl, p, a, cell(a)) for pl in sec.parts for p, a in pl.pins if a.net is not None]
        nodes |= {c for *_x, c in pins}
        for a, b in sec.segs:
            nodes |= {a, b}
        for a, b in sec.segs:
            parent[find(a)] = find(b)
            for c in nodes:
                if a[0] == b[0] == c[0] and min(a[1], b[1]) <= c[1] <= max(a[1], b[1]) or \
                   a[1] == b[1] == c[1] and min(a[0], b[0]) <= c[0] <= max(a[0], b[0]):
                    parent[find(c)] = find(a)
        out = defaultdict(lambda: dict(cells=set(), pins=[], tags=[], segs=[], at=[]))
        for c in nodes:
            out[find(c)]["cells"].add(c)
        for pl, p, a, c in pins:
            out[find(c)]["pins"].append((pl, p, a.net))
            out[find(c)]["at"].append((pl, p, a))
        for lb in sec.labels:
            out[find(lb["c"])]["tags"].append((lb["kind"], lb["name"], lb["net"]))
        for pw in sec.powers:
            out[find(pw["c"])]["tags"].append(("power", pw["proto"].value, pw["net"]))
        for a, b in sec.segs:
            out[find(a)]["segs"].append((a, b))
        return list(out.values())

    def _name_wires(self):
        """Refuse a wire that joins two nets, and name every piece of a net
        that has to be found by name."""
        pieces = defaultdict(list)
        for sec in [s for s in self.all_sections() if s is not self.about_sec]:
            for g in self._groups(sec):
                nets = {id(n): n for _pl, _p, n in g["pins"]}
                nets.update({id(t[2]): t[2] for t in g["tags"]})
                if len(nets) > 1:
                    where = ", ".join(f"{pl.sym.ref}.{plain(p.name) or p.num} ({n.name()})" for pl, p, n in g["pins"][:6])
                    raise PlanError(f"section {sec.key}: one wire joins {' and '.join(sorted(n.name() for n in nets.values()))}: {where}")
                if nets:
                    pieces[next(iter(nets))].append((sec, g, next(iter(nets.values()))))
        loose = [f"the net at {', '.join(f'{s.ref}.{p.num}' for s, p in it[0][2].pins)} has no name and is "
                 f"drawn in {len(it)} pieces: wire it together" for it in pieces.values() if len(it) > 1 and not it[0][2].names()]
        if loose and not self.draft:
            raise PlanError("; ".join(loose))
        self.todo += loose
        for items in pieces.values():
            net = items[0][2]
            named = bool(net.names())
            if not named:
                continue
            for sec, g, _n in items:
                if g["tags"]:
                    continue
                kind, name, _s = self.tag(net)
                if kind == "power":              # on the lowest wire for a ground, the highest for a supply
                    edge = (max if net.low else min)(c[1] for c in g["cells"])
                    row = sorted(c for c in g["cells"] if c[1] == edge)
                    # a supply sits on a part's upper pin, clear of a chip's name
                    over = [c for c in row if any(cell(a) == c and a.dir == "up" for _pl, _p, a in g["at"])]
                    c = row[len(row) // 2] if net.low else (over or row)[0]
                    sec.powers.append(dict(net=net, proto=net.power[0], c=c, side="down" if net.low else "up"))
                    continue
                if kind == "hierarchical_label" and any(k == kind for _s, h, _m in items for k, _nm, _t in h["tags"]):
                    kind = "label"               # the sheet label is drawn elsewhere: a plain name joins it
                if kind == "hierarchical_label":
                    where = ", ".join(f"{pl.sym.ref}.{plain(p.name) or p.num}" for pl, p, _x in g["pins"][:4])
                    raise PlanError(f"section {sec.key}: the wire at {where} is on {name} but nothing on it says so: "
                                    "end it with label()")
                flat = [(abs(a[0] - b[0]), min(a[0], b[0]), a[1]) for a, b in g["segs"] if a[1] == b[1]]
                w = text_w(name) / C
                tall = [(abs(a[1] - b[1]), a[0], (a[1] + b[1]) // 2) for a, b in g["segs"] if a[0] == b[0]]
                if flat and (max(flat)[0] >= w or not tall):
                    n, x, y = max(flat)
                    x += max(0, math.ceil((n - w) / 2))      # clear of the dot at its end when there is room
                elif tall:                       # beside an upright wire, reading right
                    n, x, y = max(tall)
                else:                            # two pins that meet
                    n, (x, y) = 0, min(g["cells"])
                sec.ends.add((x, y))
                sec._name_beside((x, y), net=net, kind=kind, name=name, shape=_s, room=n * C, auto=True)

    def _extras(self):
        """PWR_FLAGs, and names a net has beyond the one drawn, in a small box."""
        todo = []
        for n in sorted(self.sheet.nets, key=lambda n: (not n.low, n.name() if n.names() else "")):
            rails = dict.fromkeys(s.value for s in n.power)      # a global label named like one is the tag drawn below
            kinds = [("power", v, "") for v in rails] + [("hierarchical_label", h[0], getattr(n, "way", h[1])) for h in n.hiers] + \
                    [("global_label", *g) for g in n.globals if g[0] not in rails] + \
                    [("label", v, "") for v in n.locals]
            if len(kinds) > 1 or n.flags or (kinds and not n.pins):
                todo.append((n, kinds if len(kinds) > 1 else kinds[:1]))
        groups = self.sheet.bundles
        if not todo and not groups:
            return
        flags = "Not parts. They tell the rule check that these nets have power"
        lines = "One line to the other pages for all the wires named beside it"
        s = self.aux = Section(self, "power flags" if "flags" in self.sections else "flags",
                               "Power flags and wire groups" if todo and groups else "Wire groups" if groups else "Power flags",
                               lines if groups else flags)
        x, y = 0.0, 0.0
        for count, (n, kinds) in enumerate(todo):
            if count and (count % self.flags_across == 0 if self.flags_across else x > FLAG_ROW):
                x, y = 0.0, y + 5
            wide = max([text_w(k[1]) for k in kinds] + [text_w("PWR_FLAG") if n.flags else 0]) / U + 1
            half = text_w("PWR_FLAG") / 2 / U        # it is centred on the flag, so half of it reaches back to the name
            wide = max(wide, max(text_w(k[1]) for k in kinds) / U + half + 1) if n.flags and kinds else wide
            # No part on this sheet has the net: ERC calls the symbol unconnected until its wire has a name. A plain
            # label does it too, but KiCad 10.0.8 on warns of one named like a power symbol (same_local_global_label).
            bare = bool(n.power and not n.pins) and all(k[0] == "power" for k in kinds)
            at = Pt(x, y, n)
            here = at
            for k, (kind, name, shape) in enumerate(kinds):
                c = cell(here)
                if kind == "power":
                    proto = next(p for p in n.power if p.value == name)
                    s.powers.append(dict(net=n, proto=proto, c=c, side="down" if n.low else "up"))
                elif kind == "label":
                    s.labels.append(dict(net=n, kind=kind, name=name, shape=shape, c=c, just="left", ang=0, room=None))
                else:
                    s.labels.append(dict(net=n, kind=kind, name=name, shape=shape, c=c, just="right", ang=180, room=None))
                s.ends.add(c)
                nxt = here.right(math.ceil(wide))
                if k < len(kinds) - 1 or n.flags:
                    s.wire(here, nxt)
                here = nxt
            for i, fl in enumerate(n.flags):
                s.powers.append(dict(net=n, proto=fl, c=cell(here), side="up", flag=True))
                s.ends.add(cell(here))
                if i < len(n.flags) - 1:
                    s.wire(here, here.right(4))
                    here = here.right(4)
            if bare:
                end = here.right(2) if n.flags else here
                s.wire(here if n.flags else at, end)
                s.labels.append(dict(net=n, kind="global_label", name=kinds[-1][1], shape="", c=cell(end), just="left", ang=0, room=None))
                s.ends.add(cell(end))
                here = end
            x = here.x + math.ceil(wide) + 1
        y += 2 if todo else 0
        for name, (wires, way) in groups.items():
            ports = [n for n in self.sheet.nets if any(h[0] in wires for h in n.hiers)]
            lost = set(wires) - {h[0] for n in ports for h in n.hiers}
            if lost:
                raise PlanError(f"the sheet above has {', '.join(sorted(lost))} in the group {name}, and this sheet doesn't")
            net = self.group_nets[name] = sl.Net(0)
            net.hiers = [(name, way)]
            net.goes = sorted({g for n in ports for g in getattr(n, "goes", ())})
            net.digits = max((n.digits for n in ports if hasattr(n, "goes")), default=1)
            at = Pt(0.0, y, net)
            s.labels.append(dict(net=net, kind="hierarchical_label", name=name, shape=way, c=cell(at), just="right", ang=180, room=None))
            s.wire(at, at.right(4))
            says = "\n".join(textwrap.wrap(sbus.told(wires), 48))
            s._text(4.4 * U, y * U - 0.64, says)
            y += max(1, math.ceil((text_h(says) + 0.6) / U))

    # ---- page

    def arrange(self):
        """Give every section its place and size, mm on the page."""
        def size(item):
            if isinstance(item, str):
                s = self.box(item)
                return s.natural
            if isinstance(item, tuple):
                ws, hs = zip(*(size(i) for i in item))
                return max(ws), sum(hs) + GAP * (len(item) - 1)
            ws, hs = zip(*(size(i) for i in item))
            return sum(ws) + GAP * (len(item) - 1), max(hs)

        def put(item, x, y, w, h):
            if isinstance(item, str):
                s = self.box(item)
                nw, nh = s.natural               # a box mostly of air reads worse than paper beside it
                s.page = (x, y, w if nw >= WIDEN * w else nw, h if nh >= DEEPEN * h else nh)
                return
            sizes = [size(i) for i in item]
            if isinstance(item, tuple):
                extra = (h - sum(z[1] for z in sizes) - GAP * (len(item) - 1)) / len(item)
                if extra > STRETCH:              # half-empty boxes read worse than paper under the stack
                    extra = 0.0
                for i, z in zip(item, sizes):
                    put(i, x, y, w, z[1] + extra)
                    y += z[1] + extra + GAP
            else:
                short = w - sum(z[0] for z in sizes) - GAP * (len(item) - 1)
                extra = short / len(item) if short <= (1 - WIDEN) * w else 0.0
                for i, z in zip(item, sizes):
                    put(i, x, y, z[0] + extra, h)
                    x += z[0] + extra + GAP
        head = 12.0 if self.heading else 0.0
        names = [self.paper] if self.paper else list(self.papers)

        def fit(order):
            """Sizes, foot boxes, needs() and the smallest page for one way to order the rows."""
            sizes = [size(r) for r in order]
            foot_items = [s for s in (self.about_sec, self.aux) if s and s.key not in [n for r in order for n in _names(r)]]
            foot_h = max([TITLE_BLOCK[1]] + [s.h for s in foot_items])
            foot_w = sum(s.w + GAP for s in foot_items) + TITLE_BLOCK[0]

            def needs(low):
                """Width and height wanted; low puts the last row beside the title block."""
                up = sizes[:-1] if low else sizes
                fh, fw = (max(foot_h, sizes[-1][1] + 3.0), sizes[-1][0] + GAP + foot_w) if low else (foot_h, foot_w)
                return max([z[0] for z in up] + [fw]), head + sum(z[1] + GAP for z in up) + fh, fh
            tries = [(n, low, *needs(low)) for n in names for low in ((False, True) if order else (False,))]
            pick = next((t for t in tries if SIZES[t[0]][0] - 2 * MARGIN >= t[2] and SIZES[t[0]][1] - 2 * MARGIN >= t[3]), None)
            return sizes, foot_items, foot_w, needs, pick

        sizes, foot_items, foot_w, needs, pick = fit(self.order)
        if self.aux in foot_items and (pick is None or names.index(pick[0]) > 0):
            key, best = self.aux.key, pick       # the flags at the end of a row, when the paper is smaller for it
            for i, row in enumerate(list(self.order)):
                last = row[-1] if isinstance(row[-1], tuple) else (row[-1],)
                for new in ([*row, key], [*row[:-1], (*last, key)]):
                    order = [*self.order[:i], new, *self.order[i + 1:]]
                    got = fit(order)
                    if got[-1] and (best is None or names.index(got[-1][0]) < names.index(best[0])):
                        better, best = order, got[-1]
            if best is not pick:
                self.order = better
                sizes, foot_items, foot_w, needs, pick = fit(better)
        if pick is None:
            w, h, _fh = needs(False)
            raise PlanError(f"needs {w:.0f} x {h:.0f} mm: too big for {names[-1]}; split rows or sections")
        self.paper, low, need_w, need_h, foot_h = pick
        self.need = (math.ceil(need_w + 2 * MARGIN), math.ceil(need_h + 2 * MARGIN))      # paper, margins and all
        self.over = self._just_over(names, needs)
        pw, ph = SIZES[self.paper]
        x, y, inner = MARGIN, MARGIN + head, pw - 2 * MARGIN
        wide = max([z[0] for z in sizes[:len(sizes) - (1 if low else 0)]] + [0.0])
        if wide < WIDEN * inner:                 # rows end level with the widest one, not with the page
            inner_rows = wide
        else:
            inner_rows = inner
        n_up = len(sizes) - (1 if low else 0)
        for r, z in zip(self.order[:n_up], sizes):
            put(r, x, y, inner_rows, z[1])
            y += z[1] + GAP
        tall = max([s.h for s in foot_items] + ([sizes[-1][1]] if low else []) + [0.0])
        fy = min(y, ph - MARGIN - tall)          # beside the title block, never under it
        fx = MARGIN
        room = inner - foot_w
        if low:
            put(self.order[-1], fx, fy, room - GAP, tall)
            fx, room = fx + room, 0.0
        for s in foot_items:
            w = s.w + (room if s is self.about_sec and s.w >= WIDEN * (s.w + room) else 0)
            s.page = (fx, fy, w, tall if s.h >= DEEPEN * tall else s.h)
            fx += w + GAP
        for s in self.all_sections():
            px, py, w, h = s.page
            ox = px + PAD + max(0.0, (w - 2 * PAD - s.content_w) / 2 if s.parts and s is not self.aux else 0) - s.origin[0]
            oy = py + PAD + s.head - s.origin[1]
            s.off = (sl.snap(ox, C), sl.snap(oy, C))
        bare = ph - MARGIN - max(s.page[1] + s.page[3] for s in self.all_sections())
        if bare > ph * 0.25 and self.paper != names[0] and not self.over:
            self.over = (f"the bottom {bare:.0f} mm of the page is empty: narrower rows, and more of them, "
                         "may fit a smaller page")

    # ---- lint

    def lint(self) -> list[str]:
        out = []
        pw, ph = SIZES[self.paper]
        block = (pw - MARGIN + 5.0 - TITLE_BLOCK[0], ph - MARGIN + 5.0 - TITLE_BLOCK[1])
        pages = {s.key: s.page for s in self.all_sections()}
        for k, (x, y, w, h) in pages.items():
            if x < MARGIN - 0.1 or y < MARGIN - 0.1 or x + w > pw - MARGIN + 0.1 or y + h > ph - MARGIN + 0.1:
                out.append(f"{k}: its box leaves the page")
            if x + w > block[0] and y + h > block[1]:
                out.append(f"{k}: its box is over the title block")
            for k2, (x2, y2, w2, h2) in pages.items():
                if k < k2 and x < x2 + w2 and x2 < x + w and y < y2 + h2 and y2 < y + h:
                    out.append(f"{k}: its box is over the box {k2}")

        nums = [(int(m[1]), n) for r in self.order for n in _names(r) if (m := re.match(r"\s*(\d+)\b", self.box(n).title))]
        for (a, _k), (b, k) in zip(nums, nums[1:]):
            if b <= a:
                out.append(f"{k}: box {b} comes after box {a} on the page: number them in reading order")
        for s in self.sections.values():
            for pl in s.parts:
                if pl.kind == "ic" and (want := self.symbol_for(pl.sym, [p.name for p, at in pl.pins if at.net is not None])):
                    out.append(f"{s.key}: {pl.sym.ref} is a plain box: {want}")

        def hit(a, b, m=0.0):
            return min(a[2], b[2]) - max(a[0], b[0]) > m and min(a[3], b[3]) - max(a[1], b[1]) > m

        def beside(b, w):
            """The line w along the edge of the word b, so near that the two print as one."""
            i = 0 if w[0] == w[2] else 1         # across the line, then along it
            return (b[i] - NEAR < w[i] < b[i + 2] + NEAR
                    and min(b[3 - i], w[3 - i]) - max(b[1 - i], w[1 - i]) > 0.09)
        for s in self.all_sections():
            touch = s._touch()
            for lb in s.labels:
                if not s._on_wire(lb["c"]) and lb["c"] not in touch:
                    out.append(f"{s.key}: the name {lb['name']} is on no wire and no pin")
            bs = [(k, w, b) for k, w, b in s.boxes() if k != "art"]
            words = [(k, w, b) for k, w, b in bs if k in ("text", "name")]
            solid = [(k, w, b) for k, w, b in bs if k in ("part", "power")]
            wires = [b for k, _w, b in bs if k == "wire"]
            nums = [(w, b) for k, w, b in bs if k == "num"]
            leads = [(w, b) for k, w, b in bs if k == "lead"]
            through = {pl.sym.ref for pl in s.parts if pl.kind in _THROUGH_KINDS}
            for i, (k, w, b) in enumerate(words):
                for _k2, w2, b2 in words[i + 1:]:
                    if hit(b, b2, 0.25):
                        out.append(f"{s.key}: {w} is on {w2}")
                    elif w.split()[:1] != w2.split()[:1] and hit((b[0] - 0.4, b[1], b[2] + 0.4, b[3]), b2, 0.02):
                        out.append(f"{s.key}: {w} touches {w2}: leave a gap")
                    elif {k, _k2} == {"text", "name"} and hit((b[0], b[1] - 0.3, b[2], b[3] + 0.3), b2, 0.02):
                        out.append(f"{s.key}: {w} touches {w2}: leave a gap")
                for k2, w2, b2 in solid:
                    if hit(b, b2, 0.25):
                        out.append(f"{s.key}: {w} is on {k2} {w2}")
                for wb in wires:
                    if k == "name" and wb[0] == wb[2] and abs(wb[0] - b[0]) < 0.6:
                        continue                 # the upright wire this name starts on
                    if hit(b, (wb[0] - 0.05, wb[1] - 0.05, wb[2] + 0.05, wb[3] + 0.05), 0.09):
                        out.append(f"{s.key}: a wire runs through {w}")
                        break
                    if beside(b, wb) and not (k == "name" and min(abs(wb[0] - b[0]), abs(wb[0] - b[2])) < 0.01):
                        out.append(f"{s.key}: {w} touches a wire: leave a gap")
                        break
                for w2, b2 in leads:
                    if k == "name" and b2[0] == b2[2] and abs(b2[0] - b[0]) < 0.6:
                        continue                 # the upright pin this name starts on
                    if hit(b, (b2[0] - 0.05, b2[1] - 0.05, b2[2] + 0.05, b2[3] + 0.05), 0.09):
                        out.append(f"{s.key}: {w} is on {w2}")
                        break
                    if beside(b, b2):
                        out.append(f"{s.key}: {w} touches {w2}: leave a gap")
                        break
            for k, w, b in words + [t for t in solid if t[0] == "power"]:
                out += [f"{s.key}: {w} is on {w2}" for w2, b2 in nums if hit(b, b2, 0.25)]
            for w, b in leads:
                up = b[0] == b[2]
                for wb in wires:
                    level = wb[1] == wb[3]
                    if up == level:              # square to the pin: it may meet its tip, not cross it
                        on = wb[0] <= b[0] <= wb[2] and b[1] + 0.1 < wb[1] < b[3] - 0.1 if up else \
                            wb[1] <= b[1] <= wb[3] and b[0] + 0.1 < wb[0] < b[2] - 0.1
                    else:
                        on = hit(b, (wb[0] - 0.05, wb[1], wb[2] + 0.05, wb[3]) if up else
                                 (wb[0], wb[1] - 0.05, wb[2], wb[3] + 0.05), -0.01) and (
                            min(b[3], wb[3]) - max(b[1], wb[1]) if up else min(b[2], wb[2]) - max(b[0], wb[0])) > 0.1
                    if on:
                        out.append(f"{s.key}: a wire runs over {w}")
                        break
            for i, (k, w, b) in enumerate(solid):
                if k == "power" and any(hit(b, (wb[0] - 0.05, wb[1] - 0.05, wb[2] + 0.05, wb[3] + 0.05), 0.09) for wb in wires):
                    out.append(f"{s.key}: a wire runs through the {w} symbol")
                for k2, w2, b2 in solid[i + 1:]:
                    if hit(b, b2, 0.25):
                        out.append(f"{s.key}: {k} {w} is on {k2} {w2}")
                if k == "part":
                    for wb in wires:
                        if w in through and wb[1] == wb[3]:
                            continue
                        if hit(b, (wb[0] - 0.05, wb[1] - 0.05, wb[2] + 0.05, wb[3] + 0.05), 0.09):
                            out.append(f"{s.key}: a wire runs through {w}")
                            break
        return list(dict.fromkeys(out))


def _names(item):
    if isinstance(item, str):
        return [item]
    return [n for i in item for n in _names(i)]


def _without(item, name):
    """A row or stack less one name; empty when nothing is left of it."""
    if isinstance(item, str):
        return item
    return type(item)(k for i in item if i != name and (k := _without(i, name)))


# ------------------------------------------------------------------------ emit

def _rgb(c, a=1):
    return f"(color {c[0]} {c[1]} {c[2]} {a})"


def _runs(sec, segs=None) -> tuple[list, list]:
    """Wires split where something joins them, and the junction dots."""
    segs = sec.segs if segs is None else segs
    nodes = set(sec.ends)
    pins = defaultdict(int)
    for pl in sec.parts:
        for at in {cell(a) for _p, a in pl.pins}:
            pins[at] += 1
    for pw in sec.powers:
        pins[pw["c"]] += 1
    nodes |= set(pins) | {lb["c"] for lb in sec.labels}
    for a, b in segs:
        nodes |= {a, b}
    steps = set()
    for a, b in segs:
        if a[0] != b[0] and a[1] != b[1]:       # stepping along it would never reach the end
            raise PlanError(f"{sec.key}: a wire runs slanted from ({a[0] / 2:g}, {a[1] / 2:g}) to "
                            f"({b[0] / 2:g}, {b[1] / 2:g}); draw it with s.wire(), which turns a corner")
        d = (sl_sign(b[0] - a[0]), sl_sign(b[1] - a[1]))
        c = a
        while c != b:
            n = (c[0] + d[0], c[1] + d[1])
            steps.add((min(c, n), max(c, n)))
            c = n
    arms = defaultdict(set)
    for a, b in steps:
        arms[a].add(b)
        arms[b].add(a)
    joints = []
    for c in nodes:
        if len(arms[c]) + pins[c] >= 3 and arms[c]:
            joints.append(c)
    stop = {c for c in nodes if len(arms[c]) != 2 or c in pins or c in joints}
    for c, ar in arms.items():          # a corner
        if len(ar) == 2:
            (x0, y0), (x1, y1) = ar
            if x0 != x1 and y0 != y1:
                stop.add(c)
    runs, seen = [], set()
    for a, b in sorted(steps):
        if (a, b) in seen:
            continue
        d = (b[0] - a[0], b[1] - a[1])
        lo, hi = a, b
        seen.add((a, b))
        while lo not in stop:
            n = (lo[0] - d[0], lo[1] - d[1])
            if (n, lo) not in steps:
                break
            seen.add((n, lo))
            lo = n
        while hi not in stop:
            n = (hi[0] + d[0], hi[1] + d[1])
            if (hi, n) not in steps:
                break
            seen.add((hi, n))
            hi = n
        runs.append((lo, hi))
    return runs, sorted(joints)


def sl_sign(v):
    return (v > 0) - (v < 0)


class Drawn:
    """The symbols drawn so far, over every sheet of a project: one library."""

    def __init__(self):
        self.libs, self.names, self.by_key, self.n_pwr = [], {}, {}, [0]

    def text(self) -> str:
        return "(kicad_symbol_lib (version 20241209) (generator \"schem_draw\")\n" + \
            "\n".join(_lib_symbol(n, r, u) for n, r, u in self.libs) + "\n)\n"


def emit(plan: Plan, drawn: Drawn) -> str:
    """The sheet's text. The symbols it needs are added to the library."""
    sh = plan.sheet
    stem = sh.path.stem
    names, by_key, mine = drawn.names, drawn.by_key, set()
    for ref, units in sorted(plan.claims.items()):
        sym = units[min(units)][0]
        if isinstance(sym, SheetBox):
            continue
        shapes = {u: s for u, (_y, s) in units.items()}
        base = re.sub(r"[^A-Za-z0-9_.+-]", "_", sym.lib_id.split(":")[-1])
        key = (base, tuple((u, s.key()) for u, s in sorted(shapes.items())))
        if key not in by_key:
            n = base if base not in names else next(f"{base}_{i}" for i in range(2, 999) if f"{base}_{i}" not in names)
            names[n] = key
            by_key[key] = n
            drawn.libs.append((n, re.match(r"[A-Za-z#]*", ref)[0] or "U", shapes))
        mine.add(by_key[key])
        plan.claims[ref]["id"] = f"{LIB}:{by_key[key]}"
    out = [f'(kicad_sch\n(version 20250114)\n(generator "eeschema")\n(generator_version "9.0")']
    keep = {h: sh.text[a:b] for h, a, b in sh.top_forms}
    out.append(keep["uuid"])
    size, _, turned = plan.paper.partition(" ")
    out.append(f'(paper "{size}"{" " + turned if turned else ""})')
    if "title_block" in keep:
        out.append(re.sub(r'\(title "(?:[^"\\]|\\.)*"\)', lambda m: f"(title {q(plan.heading)})" if plan.heading else m[0],
                          keep["title_block"], count=1))
    out += filter(None, (sbus.alias_form(g, sh.bundles[g][0] if g in sh.bundles else plan.group(g)) for g in sorted(plan.group_nets)))
    out.append("(lib_symbols")
    out += [_lib_symbol(f"{LIB}:{n}", r, u) for n, r, u in drawn.libs if n in mine]
    used = {pw["proto"].lib_id for s in plan.all_sections() for pw in s.powers}
    block = next((a, b) for h, a, b in sh.top_forms if h == "lib_symbols")
    inner = sh.text[block[0] + 1:block[1] - 1]
    for h, a, b in sl.forms(inner):
        m = re.match(r'\(symbol "((?:[^"\\]|\\.)*)"', inner[a:b])
        if h == "symbol" and m and m[1] in used:
            out.append(inner[a:b])
    out.append(")")

    for s in plan.all_sections():
        ox, oy = s.off
        px, py, w, h = s.page
        uid = lambda *k: sl._uuid(stem, "draw", s.key, *k)  # noqa: E731
        out.append(_rect(px, py, px + w, py + h, 0.2, FRAME, None, uid("box")))
        out.append(_rect(px, py, px + w, py + s.head + 0.4, 0.2, FRAME, (236, 241, 248), uid("head")))
        out.append(_text(px + 2.4, py + 1.3, s.title, 2.0, True, ACCENT, "left", False, uid("title")))
        if s.purpose:
            out.append(_text(px + 2.4, py + 4.6, s.purpose, 1.27, False, MUTED, "left", False, uid("purpose")))
        for i, g in enumerate(s.shapes):
            out.append(_shape(g, ox, oy, uid("art", i)))
        for i, t in enumerate(s.texts):
            out.append(_text(t["x"] + ox, t["y"] + oy, t["s"], t["size"], t["bold"], t["color"], t["just"],
                             t["italic"], uid("text", i)))
        thick = {seg for g in plan._groups(s) for seg in g["segs"]
                 if any(n in plan.group_nets.values() for n in [x[-1] for x in g["pins"] + g["tags"]])} if plan.group_nets else set()
        thin, joints = _runs(s, [seg for seg in s.segs if seg not in thick])
        lines, more = _runs(s, list(thick)) if thick else ([], [])
        joints = sorted({*joints, *more})
        for a, b in thin + lines:
            out.append(f"({'bus' if (a, b) in lines else 'wire'} (pts (xy {f(a[0] * C + ox)} {f(a[1] * C + oy)}) (xy {f(b[0] * C + ox)} {f(b[1] * C + oy)})) "
                       f'(stroke (width 0) (type default)) (uuid "{uid("w", a, b)}"))')
        for c in joints:
            out.append(f"(junction (at {f(c[0] * C + ox)} {f(c[1] * C + oy)}) (diameter 0) (color 0 0 0 0) "
                       f'(uuid "{uid("j", c)}"))')
        for c in dict.fromkeys(s.ncs):
            out.append(f'(no_connect (at {f(c[0] * C + ox)} {f(c[1] * C + oy)}) (uuid "{uid("nc", c)}"))')
        for lb in s.labels:
            x, y = lb["c"][0] * C + ox, lb["c"][1] * C + oy
            if plan.grouped(lb):
                end, _y = _stub_end(lb)
                out.append(f"(wire (pts (xy {f(x)} {f(y)}) (xy {f(end * C + ox)} {f(y)})) (stroke (width 0) (type default)) "
                           f'(uuid "{uid("stub", lb["name"], lb["c"])}"))')
                out.append(f'(label {q(lb["name"])} (at {f(end * C + ox)} {f(y)} {180 - lb["ang"]}) {sbus.PORT} (effects (font (size 1.27 1.27)) '
                           f'(justify {"left" if lb["ang"] else "right"} bottom)) (uuid "{uid("l", lb["name"], lb["c"])}"))')
            shape = f'(shape {lb["shape"] or "passive"}) ' if lb["kind"] != "label" else ""
            just = lb["just"] + (" bottom" if lb["kind"] == "label" else "")
            if not plan.grouped(lb):
                out.append(f'({lb["kind"]} {q(lb["name"])} {shape}(at {f(x)} {f(y)} {lb["ang"]}) '
                           f'(effects (font (size 1.27 1.27)) (justify {just})) (uuid "{uid("l", lb["name"], lb["c"])}"))')
            if lb.get("pages"):
                x0, y0, x1, _y1 = _pages_box(lb)
                out.append(_text((x1 if lb["ang"] else x0) + ox, y0 + oy, _port_words(lb), PORT_SIZE, False, MUTED,
                                 "right" if lb["ang"] else "left", False, uid("pages", lb["name"], lb["c"])))
        for pl in s.parts:
            out.append(_sheet_box(pl, ox, oy, pl.sym.ways) if pl.kind == "sheet" else _instance(plan, pl, ox, oy, stem))
        for pw in s.powers:
            out.append(_power(pw, ox, oy, stem, drawn.n_pwr, s))
    if plan.heading:
        out.append(_text(MARGIN, MARGIN - 1.5, plan.heading, 3.5, True, INK, "left", False, sl._uuid(stem, "draw", "h1")))
        if plan.sub:
            out.append(_text(MARGIN, MARGIN + 5.2, plan.sub, 1.8, False, MUTED, "left", False, sl._uuid(stem, "draw", "h2")))
    for h in ("sheet_instances", "embedded_fonts"):
        if h in keep:
            out.append(keep[h])
    out.append(")\n")
    return "\n".join(out)


def _rect(x0, y0, x1, y1, w, col, fill, uid):
    fl = f"(fill (type color) {_rgb(fill)})" if fill else "(fill (type none))"
    st = f"(stroke (width {f(w)}) (type solid) {_rgb(col)})" if w else f"(stroke (width 0) (type solid) {_rgb(fill or col)})"
    return f'(rectangle (start {f(x0)} {f(y0)}) (end {f(x1)} {f(y1)}) {st} {fl} (uuid "{uid}"))'


def _shape(g, ox, oy, uid):
    if g[0] == "rect":
        _k, a, b, w, col, fill = g
        return _rect(a[0] + ox, a[1] + oy, b[0] + ox, b[1] + oy, w, col, fill, uid)
    if g[0] == "dot":
        _k, a, r, col = g
        return (f"(circle (center {f(a[0] + ox)} {f(a[1] + oy)}) (radius {f(r)}) (stroke (width 0) (type solid) {_rgb(col)}) "
                f'(fill (type color) {_rgb(col)}) (uuid "{uid}"))')
    _k, pts, w, col = g
    body = " ".join(f"(xy {f(x + ox)} {f(y + oy)})" for x, y in pts)
    return (f"(polyline (pts {body}) (stroke (width {f(w)}) (type solid) {_rgb(col)}) (fill (type none)) "
            f'(uuid "{uid}"))')


def _text(x, y, s, size, bold, col, just, italic, uid):
    j = {"left": "left top", "right": "right top", "center": "top"}[just]
    style = (" (bold yes)" if bold else "") + (" (italic yes)" if italic else "")
    return (f"(text {q(s)} (exclude_from_sim no) (at {f(x)} {f(y)} 0) (effects (font (size {f(size)} {f(size)}){style} "
            f'{_rgb(col)}) (justify {j})) (uuid "{uid}"))')


def _instance(plan, pl, ox, oy, stem) -> str:
    sym, t = pl.sym, pl.sym.text
    end = t.find("(property")
    head = t[:end]
    head = re.sub(r"\s*\(lib_name [^)]*\)", "", head)
    head = re.sub(r'\(lib_id "(?:[^"\\]|\\.)*"\)', lambda _m: f'(lib_id {q(plan.claims[sym.ref]["id"])})', head, count=1)
    head = re.sub(r"\s*\(mirror \S+\)", "", head)
    mir = f" (mirror {pl.mirror})" if pl.mirror else ""
    x, y = pl.at[0] + ox, pl.at[1] + oy
    head = re.sub(r"\(at \S+ \S+(?: \S+)?\)", f"(at {f(x)} {f(y)} {pl.rot}){mir}", head, count=1)
    body, extra = t[end:], pl.unit != sym.unit
    out, last = [], 0
    pins = {p.num for p, _a in pl.pins}
    for h, a, b in sl.forms(body):
        if h == "property":
            m = re.match(r'\(property\s+"((?:[^"\\]|\\.)*)"\s+"((?:[^"\\]|\\.)*)"', body[a:b])
            name = m[1]
            val = m[2].replace('\\"', '"').replace("\\\\", "\\")
            spot = pl.fields.get(name)
            at = (spot[0] + ox, spot[1] + oy) if spot else (x, y)
            out += [body[last:a], sl._property_form(name, val, at, spot[2] if spot else None, spot is None, pl.rot)]
            last = b
        elif h == "pin":
            m = re.match(r'\(pin\s+"((?:[^"\\]|\\.)*)"', body[a:b])
            if len(plan.claims[sym.ref]) > 2 and m and m[1] not in pins:
                out.append(body[last:a].rstrip())
                last = b
    out.append(body[last:])
    t = re.sub(r"\n[ \t]*(?=\n)", "", head + "".join(out))
    if extra:                    # a unit the source sheet didn't have
        t = re.sub(r"\(unit \d+\)", f"(unit {pl.unit})", t)
        i = [0]

        def fresh(_m):
            i[0] += 1
            return f'(uuid "{split_uuid(stem, sym.ref, pl.unit, i[0])}")'
        t = re.sub(r'\(uuid "[^"]*"\)', fresh, t)
    return t


def group_ways(pl) -> dict[str, tuple[list[str], str]]:
    """A sheet box's groups, with the direction their wires share; passive when they don't."""
    have = {p.name: pl.sym.ways.get(p.name, p.type) for p in pl.sym.pins}
    return {g: (wires, have[wires[0]] if len({have[w] for w in wires}) == 1 else "passive") for g, wires in pl.shape.groups.items()}


def hand_down(plan: Plan, sheets: dict[Path, Page], done) -> None:
    """Tell each sheet under this one which of its wires go in a group, before it is drawn."""
    said = {}
    for pl in [pl for s in plan.sections.values() for pl in s.parts if pl.kind == "sheet"]:
        child = plan.sheet.path.parent / pl.sym.file
        if child not in sheets:
            continue
        groups = group_ways(pl)
        if said.setdefault(child, groups) != groups:
            raise PlanError(f"{child.stem} has two boxes, and they group its wires differently")
        if child in done and groups != sheets[child].bundles:
            raise PlanError(f"{child.stem} is used on two sheets, and they group its wires differently")
        sheets[child].bundles = groups


def _sheet_box(pl, ox, oy, ways) -> str:
    """A sheet box at its new place: its id, file and page stay."""
    x0, y0, x1, y1 = (v + o for v, o in zip(pl.box(), (ox, oy, ox, oy)))
    at = {p.name: a for p, a in pl.pins}
    out = []
    ways = ways | {g: way for g, (_wires, way) in group_ways(pl).items()}

    def pin(name, way, uid):
        p = at[name]
        ang, just = (180, "left") if p.dir == "left" else (0, "right")
        return (f'(pin {q(name)} {ways.get(name, way)} (at {f(p.x * U + ox)} {f(p.y * U + oy)} {ang}) {uid} '
                f"(effects (font (size 1.27 1.27)) (justify {just})))")
    for h, a, b in sl.forms(pl.sym.text, 1, len(pl.sym.text) - 1):
        form = pl.sym.text[a:b]
        if h == "at":
            form = f"(at {f(x0)} {f(y0)})"
        elif h == "size":
            form = f"(size {f(x1 - x0)} {f(y1 - y0)})"
        elif h == "stroke":
            form = f"(stroke (width 0.2) (type solid) {_rgb(ACCENT)})"
        elif h == "fill":
            form = f"(fill {_rgb((240, 245, 251))})"
        elif h == "fields_autoplaced":
            continue
        elif h == "property":
            m = re.match(r'\(property\s+("(?:[^"\\]|\\.)*")\s+("(?:[^"\\]|\\.)*")', form)
            show = m[1] == '"Sheetfile"'
            form = (f"(property {m[1]} {m[2]} (at {f(x0)} {f(y1 + 0.8)} 0) (effects (font (size 1.27 1.27) {_rgb(MUTED)}) "
                    f"(justify left top){'' if show else ' (hide yes)'}))")
        elif h == "pin":
            m = re.match(r'\(pin\s+"((?:[^"\\]|\\.)*)"\s+(\S+)', form)
            if any(m[1] in wires for wires in pl.shape.groups.values()):
                continue
            uid = re.search(r'\(uuid "[^"]*"\)', form)[0]
            form = pin(m[1].replace('\\"', '"').replace("\\\\", "\\"), m[2], uid)
        out.append(form)
    for g in pl.shape.groups:
        out.append(pin(g, "passive", f'(uuid "{sl._uuid("group", pl.sym.uuid, g)}")'))
    return "(sheet " + "\n".join(out) + ")"


def number_pages(texts: dict[Path, str], top: Path) -> dict[Path, int]:
    """Number the pages in the order the sheet boxes come, in place. Returns
    each file's (first) page. Boards made by script had every sheet on page 2."""
    boxes: dict[Path, list] = {}
    for p, t in texts.items():
        a0, b0 = next(((a, b) for _h, a, b in sl.forms(t)))[:2]
        boxes[p] = []
        for h, a, b in sl.forms(t, a0 + 1, b0 - 1):
            if h == "sheet":
                uid = next(t[c + 7:d - 2] for k, c, d in sl.forms(t, a + 1, b - 1) if k == "uuid")
                name = re.search(r'\(property "Sheetfile" "([^"]+)"', t[a:b])
                boxes[p].append((a, b, uid, p.parent / name[1] if name else None))
    root = re.search(r'\(uuid "([^"]+)"\)', texts[top])[1]
    pages, number = {top: 1}, {}

    def walk(p, path):
        for _a, _b, uid, child in boxes.get(p, ()):
            n = number[(path, uid)] = len(number) + 2
            pages.setdefault(child, n)
            walk(child, f"{path}/{uid}")
    walk(top, f"/{root}")
    for p, items in boxes.items():
        t = texts[p]
        for a, b, uid, _c in reversed(items):
            new = re.sub(r'(\(path "([^"]*)"\s*\(page )"[^"]*"',
                         lambda m, u=uid: f'{m[1]}"{number[(m[2], u)]}"' if (m[2], u) in number else m[0], t[a:b])
            t = t[:a] + new + t[b:]
        for child, n in pages.items():
            t = t.replace(PAGE.format(os.path.relpath(child, p.parent)), str(n))
        seat = {f"{path}/{uid}": n for (path, uid), n in number.items()} | {f"/{root}": 1}
        texts[p] = re.sub(re.escape(ON_PAGES).replace(r"\{\}", "([^@]*)"),
                          lambda m: ", ".join(map(str, sorted(seat[k] for k in m[1].split("|")))), t)
    return pages


def _power(pw, ox, oy, stem, count, sec) -> str:
    proto, side = pw["proto"], pw["side"]
    x, y = pw["c"][0] * C + ox, pw["c"][1] * C + oy
    down = sl._power_points_down(proto)
    rot = {"up": 0, "left": 90, "down": 180, "right": 270}[side]
    if down:
        rot = (rot + 180) % 360
    dx, dy = DIRS[side]
    over, beside = _power_reach(proto)
    if dy:
        at, just = (x, y + dy * over), None
    else:
        at, just = (x + dx * beside, y), ("left" if dx > 0 else "right")
    if pw.get("flag"):
        t = proto.text
        end = t.find("(property")
        head = re.sub(r"\(at \S+ \S+(?: \S+)?\)", f"(at {f(x)} {f(y)} {rot})", t[:end], count=1)
        t = head + t[end:]
        t = sl._rewrite_property(t, "Reference", proto.ref, (x, y), None, True, rot)
        return sl._rewrite_property(t, "Value", proto.value, at, just, False, rot)
    count[0] += 1
    return sl._clone_text(proto, f"#PWR{count[0]:03d}", (x, y, rot), at, just, stem + "/draw/" + sec.key, count[0])


# ------------------------------------------------------------------------- run

def load(sch: Path, plan_file: Path, draft: bool = False, sheet: Page | None = None) -> Plan:
    sheet = sheet or Page(sch)
    code = compile(plan_file.read_text(encoding="utf-8"), str(plan_file), "exec")

    def draw(ports):
        plan = Plan(sheet, ports)
        plan.draft = draft
        scope = {"__file__": str(plan_file), "__name__": "schem_plan"}
        exec(code, scope)  # noqa: S102
        if "draw" not in scope:
            raise PlanError(f"{plan_file.name} has no draw(p)")
        scope["draw"](plan)
        plan.complete()
        plan.arrange()
        return plan
    if not any(getattr(n, "goes", None) for n in sheet.nets):
        return draw("free")
    bare = draw("off")                           # page numbers are not worth a bigger sheet of paper
    for ports in ("free", "snug"):
        try:
            plan = draw(ports)
        except PlanError:                        # it drew without them, so they made it too big
            continue
        if list(SIZES).index(plan.paper) <= list(SIZES).index(bare.paper):
            return plan
    return bare


def _same_parts(a: dict, b: dict) -> list[str]:
    """Netlist differences, less what a chip drawn in several parts adds: its
    extra stamps, and the A or B in the made-up name of a pin left open."""
    def named(n):
        return {f"open pin {v[0][0]}.{v[0][1]}" if k.startswith("unconnected-(") and len(v) == 1 else k: v
                for k, v in n.items()}
    a, b, out = named(a), named(b), []
    for k in sorted(set(a) | set(b)):
        x, y = a.get(k), b.get(k)
        if k.startswith("#comp ") and x and y and (set(x) <= set(y) or set(y) <= set(x)) and x[-1] == y[-1]:
            continue
        if x != y:
            out.append(f"{k}: {x} -> {y}")
    return out


def add_lib(folder: Path, lib_text: str) -> None:
    """Write the drawn symbols beside the sheet and list them in its table."""
    (folder / f"{LIB}.kicad_sym").write_text(lib_text, encoding="utf-8")
    table = folder / "sym-lib-table"
    t = table.read_text(encoding="utf-8") if table.exists() else "(sym_lib_table\n  (version 7)\n)\n"
    if f'(name "{LIB}")' not in t:
        row = f'  (lib (name "{LIB}")(type "KiCad")(uri "${{KIPRJMOD}}/{LIB}.kicad_sym")(options "")(descr "Symbols as schem_draw drew them"))\n'
        i = t.rstrip().rfind(")")
        t = t[:i].rstrip() + "\n" + row + ")\n"
        table.write_text(t, encoding="utf-8")


def pictures(top: Path, drawn: list[tuple[Path, int, Plan]], out: Path, dpi: int = 110) -> list[str]:
    """Each page drawn, and each section cut out of it, as PNG."""
    pdf = out / f"{top.stem}.pdf"
    sl.kicad([sl._cli(), "sch", "export", "pdf", "-o", str(pdf), str(top)])
    tool = shutil.which("mutool")
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None

    def one(job):
        sch, number, plan = job
        page = out / f"{sch.stem}.png"
        if tool:
            cmd = [tool, "draw", "-q", "-r", str(dpi * 2), "-o", str(page), str(pdf), str(number)]
        else:
            cmd = ["pdftoppm", "-r", str(dpi * 2), "-f", str(number), "-l", str(number), "-singlefile", "-png",
                   str(pdf), str(page.with_suffix(""))]
        subprocess.run(cmd, check=True)
        im = Image.open(page).convert("RGB")
        k = dpi * 2 / 25.4
        made = [str(page)]
        for s in plan.all_sections():
            x, y, w, h = s.page
            p = out / f"{sch.stem}.{s.key}.png"
            im.crop((int((x - 1) * k), int((y - 1) * k), int((x + w + 1) * k), int((y + h + 1) * k))).save(p)
            made.append(str(p))
        im.resize((im.width // 2, im.height // 2), Image.LANCZOS).save(page)
        return made
    with ThreadPoolExecutor(4) as ex:
        return [p for made in ex.map(one, drawn) for p in made]


def plans_for(files: list[Path], plan: Path, only: str | None) -> dict[Path, Path]:
    """Which plan draws which sheet."""
    if plan.is_dir():
        have = {p.stem: p for p in sorted(plan.glob("*.py")) if not p.stem.startswith("_")}
        odd = set(have) - {p.stem for p in files}
        if odd:
            raise PlanError(f"no sheet for the plan {', '.join(sorted(odd))}: the sheets are "
                            + ", ".join(p.stem for p in files))
        out = {p: have[p.stem] for p in files if p.stem in have}
    elif len(files) > 1:
        raise PlanError(f"{files[0].name} has {len(files) - 1} sheets under it: --plan takes a folder with "
                        + ", ".join(f"{p.stem}.py" for p in files))
    else:
        out = {files[0]: plan}
    if only:
        out = {p: v for p, v in out.items() if p.stem == only}
    if not out:
        raise PlanError(f"no plan to draw in {plan}")
    return out


# what a drawing can break without changing the netlist: the erc gate stops on these
# warnings as well as on errors
WIRING = ("unconnected_wire_endpoint", "wire_dangling", "label_dangling", "endpoint_off_grid",
          "no_connect_dangling", "no_connect_connected", "multiple_net_names", "similar_labels",
          "single_global_label", "isolated_pin_label", "four_way_junction", "label_multiple_wires")


def erc_counts(sch: Path) -> tuple[int, Counter]:
    """(errors, warnings about the wiring by type) in kicad-cli's ERC."""
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "erc.json"
        cp = sl.kicad([sl._cli(), "sch", "erc", "--format", "json", "--severity-all", "-o", str(out), str(sch)])
        if not out.exists():
            raise sl.LayoutError(f"erc failed: {cp.stderr[-300:]}")
        found = [v for s in json.loads(out.read_text(encoding="utf-8")).get("sheets", [])
                 for v in s.get("violations", [])]
    return (sum(v["severity"] == "error" for v in found),
            Counter(v["type"] for v in found if v["severity"] == "warning" and v["type"] in WIRING))


def listing(top: Path) -> dict:
    """What a plan has to place, sheet by sheet: parts, pins and the net on each."""
    out = {}
    for path in sl.sheet_files(top):
        plan = Plan(Page(path))
        parts = []
        for (ref, unit), s in sorted(plan.syms.items(), key=lambda kv: (sl._ref_key(kv[0][0]), kv[0][1])):
            pins = []
            for p in s.pins:
                n = plan.net_of(s, p)
                pins.append(" ".join([p.num, plain(p.name) if p.name not in ("~", p.num) else "-",
                                      p.type, "->", n.name() if n else "nc"]))
            parts.append({"ref": ref, "unit": unit, "value": s.value, "kind": "sheet" if isinstance(s, SheetBox) else guess_kind(s), "pins": pins})
        out[path.stem] = parts
    return {"sheet": str(top), "parts": out}


def run(top: Path, plan_file: Path, out_dir: Path | None, png: bool, only: str | None = None,
        draft: bool = False) -> tuple[dict, int]:
    """Draw, check, and with no out_dir replace the sheets. (report, exit code)"""
    if out_dir is not None:
        return _run(top, plan_file, out_dir, png, only, draft, out_dir.resolve())
    with tempfile.TemporaryDirectory(prefix=".draw-", dir=top.resolve().parent) as td:
        return _run(top, plan_file, None, png, only, draft, Path(td))


def _run(top: Path, plan_file: Path, out_dir: Path | None, png: bool, only: str | None,
         draft: bool, work: Path) -> tuple[dict, int]:
    files = sl.sheet_files(top)
    todo = plans_for(files, plan_file, only)
    left = [p.stem for p in files if p not in todo]
    if left and out_dir is None:
        raise PlanError(f"no plan for {', '.join(left)}: in place, every sheet is drawn at once")
    drawn = Drawn()
    sheets = {p: Page(p) for p in files}
    link_pages(files[0], sheets)
    plans = {}
    for p in sorted(todo, key=files.index):          # the sheet above first: it says which wires run as one line
        plans[p] = load(p, todo[p], draft, sheets[p])
        hand_down(plans[p], sheets, plans)
    texts = {p: p.read_text(encoding="utf-8") for p in files if p not in todo}
    texts.update({p: emit(plan, drawn) for p, plan in plans.items()})
    pages = number_pages(texts, top)
    findings = [(f"{p.stem}: " if len(files) > 1 else "") + s for p, plan in plans.items() for s in plan.lint()]
    work.mkdir(parents=True, exist_ok=True)
    new = {p: work / p.relative_to(top.parent) for p in files}
    if top.with_suffix(".kicad_pro").exists():
        shutil.copy(top.with_suffix(".kicad_pro"), work)
    for t in ("sym-lib-table", "fp-lib-table"):
        if (top.parent / t).exists():
            shutil.copy(top.parent / t, work / t)
    for p, t in texts.items():
        new[p].parent.mkdir(parents=True, exist_ok=True)
        new[p].write_text(t, encoding="utf-8")
    add_lib(work, drawn.text())
    with ThreadPoolExecutor(4) as ex:
        n0, n1 = ex.submit(sl.netlist, top), ex.submit(sl.netlist, new[top])
        r0, r1 = ex.submit(erc_counts, top), ex.submit(erc_counts, new[top])
        diff, (e0, w0), (e1, w1) = _same_parts(n0.result(), n1.result()), r0.result(), r1.result()
    more = {k: [w0[k], n] for k, n in sorted(w1.items()) if n > w0[k]}
    ok = not diff and e1 <= e0 and not more
    rep = {"sheet": str(top),
           "pages": [{"sheet": p.stem, "page": pages.get(p), "paper": plan.paper, "needs_mm": plan.need, "fits": plan.over,
                      "boxes_mm": {k: [round(v) for v in s.natural] for k, s in plan.sections.items()},
                      "sections": len(plan.sections), "parts": len(plan.claims) - len(plan.sheet.boxes)}
                     for p, plan in plans.items()],
           "no_room_for_pages": [(f"{p.stem}: " if len(files) > 1 else "") + f"{s.key}: {lb['name']}" for p, plan in plans.items()
                                 for s in plan.all_sections() for lb in s.labels if "pages" in lb and not lb["pages"]],
           "not_drawn": left, "netlist_changes": diff, "erc_errors": [e0, e1], "erc_new_warnings": more,
           "lint": findings, "written": None}
    if draft:                                    # parts are missing, so the netlist says nothing yet
        ok = False
        rep.update(draft=[(f"{p.stem}: " if len(files) > 1 else "") + s for p, plan in plans.items() for s in plan.todo])
        for k in ("netlist_changes", "erc_errors", "erc_new_warnings"):
            rep.pop(k)
    if png:                                      # in place, the pictures outlive the folder drawn in
        shots = work if out_dir else Path(tempfile.mkdtemp(prefix=f"{top.stem}-drawn-"))
        rep["pictures"] = pictures(new[top], [(p, pages.get(p, 1), plan) for p, plan in plans.items()], shots)
    if out_dir is not None:
        rep["written"] = str(new[top])
    elif ok:
        for p in files:
            os.replace(new[p], p)
        add_lib(top.parent, drawn.text())
        rep["written"] = str(top)
    else:
        rep["refused"] = [f"the drawing changes the netlist: {d}" for d in diff] + (
            [f"ERC errors go from {e0} to {e1}"] if e1 > e0 else []) + [
            f"ERC warnings of the kind {k} go from {a} to {b}" for k, (a, b) in more.items()]
    return rep, 0 if ok and not findings else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sch", required=True, type=Path)
    ap.add_argument("--plan", type=Path, help="a plan, or a folder of them named like the sheets")
    ap.add_argument("--list", action="store_true", help="list the parts, pins and nets a plan has to place")
    ap.add_argument("--out-dir", type=Path, help="write the drawing here, not over the sheet")
    ap.add_argument("--only", metavar="SHEET", help="with --out-dir: draw this one sheet of the project")
    ap.add_argument("--png", action="store_true", help="also cut pictures of the page and each section")
    ap.add_argument("--draft", action="store_true",
                    help="with --out-dir: draw what is placed so far and list what is missing; it never passes")
    ap.add_argument("--out", type=Path, help="write the JSON report here")
    a = ap.parse_args(argv)
    if not a.list and not a.plan:
        ap.error("say --plan, or --list to see what there is to draw")
    if a.draft and not a.out_dir:
        ap.error("--draft needs --out-dir: a half-drawn sheet never replaces the real one")
    try:
        rep, code = (listing(a.sch), 0) if a.list else run(a.sch, a.plan, a.out_dir, a.png, a.only, a.draft)
    except (PlanError, sl.LayoutError) as e:
        line = next((f"{Path(fr.filename).name}:{fr.lineno}" for fr in reversed(traceback.extract_tb(e.__traceback__))
                     if a.plan and fr.filename.startswith(str(a.plan))), None)
        rep, code = {"sheet": str(a.sch), "error": str(e), "plan_line": line, "written": None}, 2
    for why in rep.get("refused", []):
        print(f"not written: {why}", file=sys.stderr)
    s = json.dumps(rep, indent=2)
    if a.out:
        a.out.write_text(s + "\n", encoding="utf-8")
    else:
        print(s)
    return code


if __name__ == "__main__":
    sys.exit(main())

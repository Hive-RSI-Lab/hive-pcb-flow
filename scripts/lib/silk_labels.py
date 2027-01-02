"""silk_labels.py - what a person at the bench reads off the silk (#1599).

check_silk's older rules ask whether ink is in the wrong place. These ask
whether the words are there at all, and where a hand can see them:

 pin_labels_missing     a connector that is wired by hand (screw terminal,
                        JST, pin header) with a rail and a ground, a debug
                        pin, or three or more named nets, and pins no text
                        within LABEL_MM names. Text under the part's own body
                        does not count, nor one that also names a supply the
                        board has and the connector doesn't: that is a line of
                        ratings. A pin's own number beside it does.
 power_polarity_unmarked a two-wire power connector (one supply, one ground)
                        with nothing visible at it that says which wire is
                        +: no +, -, supply name or ground name nearer its own
                        pad than the other. Pole numbers don't say it. Asked
                        of plugs with a key too, whose cable can be made
                        backwards. Not raised where pin_labels_missing is,
                        nor where the sign is there but by the wrong pole.
 pin1_cue_hidden        the connector's pin 1 dot, arrow or "1" is under its
                        body, and nothing outside shows which end is pin 1.
                        (form "neighbour") a part's pin 1 mark is under the
                        part next to it, a quarter of it or more.
 silk_misattributed     (form "over") a reference printed on another part's
                        pads, whatever its distance from its own.
 silk_polarity_conflict one part's silk has two marks for its polarity or
                        pin 1, at opposite ends.
 silk_polarity_wrong    (form "text") a "K", "A", "+" or "-" printed on the
                        board beside the pad of the other polarity, or
                        beside the other pole of a two-wire power connector.
 silk_polarity_wrong    (form "end") a connector whose every pin 1 mark (a
                        block, dot, arrow or "1") is at the far end of its
                        rows. A ribbon header fitted to it goes in turned
                        round, and its key then forces the plug in backwards.
 polarity_mark_missing  a diode or LED whose silk is the same at both ends,
                        or isn't there: nothing shows the cathode.
 polarity_unverified    a polarised part whose silk shows no polarity and
                        whose parts.json row has no datasheet to read it in.
 silk_required_missing  a text constraints.json `silk.required` asks for is
                        not printed, or not beside the part it is for.
 led_legend_missing     indicator LEDs and switches with nothing but a
                        reference beside them. A word on the other side of
                        the board doesn't count, nor one that sits by a
                        connector and names nothing the LED is wired to, one
                        that names a connector's pin and stands nearer the
                        pin, one with another part's reference in it ("U3
                        HOT"), or only the name of a supply the LED isn't lit
                        from.
 led_legend_other_rail  an LED lit from one supply has another supply's name
                        nearer it than its own: +12V beside the -12V light.
 refdes_missing         a few parts have no reference on the silk, on a board
                        that prints nearly all of them.
 board_marking_missing  no board name, or no revision, on the board.
 hazard_marking_missing a bare test point, or a part in constraints.json
                        `silk.hazard_refs`, at 48 V or more with no warning
                        text within HAZARD_MM on its side.
 print_centre_sign, print_fuse_size, print_input_current
                        a printed rating that the part, the net or the rest of
                        the print contradicts: see lib/print_values.py.
 link_words_missing, side_word_wrong, coat_over_part
                        words that tell the builder what to do, gone or
                        wrong: see lib/builder_words.py.

`h` is check_silk itself: its parse, its name comparing and its text boxes
are the ones used here, so a label is measured one way only.
"""
from __future__ import annotations

import math
import re
from dataclasses import replace
from pathlib import Path

from shapely.geometry import LineString, Point
from shapely.ops import unary_union

import builder_words
import matinglib
import print_values
from checklib import rnd, violation

SCRIPT = "check_silk"
POLE_MM = 3.0          # a pole number counts this near its own pad
KEEP_OUT_MM = 1.0      # a courtyard is this much bigger than what it's for
CUE_MM = 2.0           # a pin 1 mark sits this near pad 1
BRACKET_MM = 3.0       # one line of a corner bracket
CUE_MAX_MM = 2.0       # and is no bigger than this
END_CUE_MM = 3.0       # a connector's pin 1 block may be this big
SAME_ROW_MM = 0.5      # pads this close along an axis are in one row
MIRROR_MM = 0.1        # silk this near its own mirror image marks no end
CUE_COVERED = 0.25     # a mark with this much of it under a neighbour is hidden
# copper, holes and drawings: nothing stands on the board there
NOT_FITTED = re.compile(r"^(AE|TP|FID|FD|MH|H|LOGO|NT|JP|SJ|SB|REF|G)\d*$", re.I)
# a tooling hole or a heatsink's land: nobody places a part there
COPPER_ONLY = {"board_only", "exclude_from_bom"}
TEXT_POLARITY_MM = 2.0  # a "K" or "+" this near a part's pad is that part's
REQUIRED_MM = 10.0     # silk.required text sits this near its ref's pads
HAZARD_MM = 10.0
HAZARD_V = 48.0
SHOCK_V = 60.0         # above 60 V DC is no longer safe to touch
MAX_PINS = 20          # more poles than this take a pinout, not labels
MAX_LEDS = 16          # more LEDs than this are an array, not indicators
NAMELESS_SHARE = 0.1   # more parts than this with no name were left so on purpose
OWNED_MM = 1.0         # a word this much nearer a connector is the connector's
CONNECTOR = re.compile(r"^(J|P|CN|CON|X)\d")
# its light comes out on the other side, so its word may be there
SHINES_THROUGH = re.compile(r"REVERSE", re.I)

# Connectors with a standard pinout and a keyed plug: nobody wires them pin
# by pin, so nobody needs the pins named (reference/connector_mating.yaml).
HAND_WIRED = {"wire_to_board_side", "wire_to_board_top",
              "header_right_angle", "pluggable_terminal",
              "screw_terminal_side", "pin_header"}
HAND_WIRED_FP = re.compile(
    r"TERMINAL|SCREW|JST|MOLEX|PIN_?HEADER|PIN_?SOCKET|(^|[^A-Z])HDR|WAGO|"
    r"PHOENIX|(^|[^A-Z])(KF|DB)\d{3}|WJ\d|(^|[^A-Z])XH-|(^|[^A-Z])PH-", re.I)
SUPPLY_REF = re.compile(r"^(J|CN|P|X|BT)\d", re.I)
# a USB plug's power pins are the standard's, whatever the board prints
FIXED_POLES = re.compile(r"USB", re.I)
TAG_CONNECT = re.compile(r"TAG-?CONNECT|(^|[^A-Z])TC20\d\d", re.I)
GROUND = re.compile(r"^(?:[ADPSC]?GND[A-Z0-9_]*|[A-Z0-9]+_GND|VSS[A-Z]?|"
                    r"0V|COM|GROUND|EARTH|PE|[A-Z]*BAT-|V-)$")
RAIL = re.compile(r"^(?:\+.*|\d+(?:\.\d+)?V.*|"
                  r"V(?:IN|OUT|CC|DD|BUS|BAT|SYS|MOT|M|S|EE|PP|AA|REF)?"
                  r"(?:[_\d].*)?|[A-Z]*BAT\+?|PWR.*|V\+)$")
DEBUG = re.compile(r"(?:^|_)(SWDIO|SWCLK|SWO|TCK|TMS|TDI|TDO|TRST|TXD?\d*|"
                   r"RXD?\d*|N?RST|N?RESET|UPDI|BOOT0?)(?:_?N)?$")
GROUND_WORDS = {"-", "GND", "G", "0V", "COM", "VSS", "GROUND", "V-", "PE",
                "EARTH", "RTN", "B-", "BAT-"}
RAIL_WORDS = {"+", "V+", "VIN", "PWR", "POWER", "VCC", "VDD", "BAT", "BAT+",
              "B+", "VBAT", "V"}
HAZARD = re.compile(
    r"(?<![A-Z])(?:HV|HIGH[ -]?VOLTAGE|DANGER|WARNING|CAUTION|HAZARD|SHOCK|"
    r"MAINS|LETHAL|LIVE)(?![A-Z])|[\u26a0\u26a1]", re.I)
VOLTS = re.compile(r"(?<![\w.])(\d{2,5}(?:\.\d+)?)\s?V(?:AC|DC|PK)?(?![A-Z0-9])",
                   re.I)
HAZARD_FP = re.compile(r"HIGH_?VOLTAGE|HAZARD|DANGER|WARNING", re.I)
# REV or VER takes a figure or a letter. A bare V or R takes a figure only: "RX"
# is a pin. Straight after a figure it is volts or ohms: "3V3", "50R 250W". After
# a figure and a space it needs its own straight behind it: "PCB-0022 V1.2" is a
# revision, "+12V 1A" and "5 V 3A" are not.
REVISION = re.compile(r"(?<![A-Z])(?:"
                      r"(?:REV(?:ISION)?|VER(?:SION)?)[ .:_-]{0,2}(?:\d|[A-Z](?![A-Z0-9]))"
                      r"|(?:(?<!\d)(?<!\d )[VR][ .:_-]{0,2}|(?<=\d )[VR])\d"
                      r")(?:(?<=\d)\d*(?:\.\d+)*[A-Z]?)?(?![A-Z0-9])"
                      r"|\$\{REVISION\}", re.I)
BOARD_ID = re.compile(r"PCB-?\d{3,}(?:-[A-Z0-9]+)?|\$\{(?:TITLE|PROJECTNAME)\}",
                      re.I)
STEM_NOISE = {"pcb", "board", "main", "rev", "kicad", "the", "and", "for",
              "final", "new", "project", "hardware"}


def _last(net) -> str:
    return re.sub(r"[~{}]", "", (net or "").rsplit("/", 1)[-1]).upper()


def _squash(text) -> str:
    return re.sub(r"[^A-Z0-9]+", "", (text or "").upper())


def _at(g) -> tuple[float, float]:
    c = g.centroid
    return (c.x, c.y)


class Part:
    """One footprint: what the labels need that geom and cpl_verify, which
    read copper and marks, leave out."""

    def __init__(self, h, node):
        self.fpid = next(iter(h._strs(node)), "")
        self.name = self.fpid.split(":", 1)[-1]
        self.props = {}
        for p in h._kids(node, "property"):
            s = h._strs(p)
            if len(s) >= 2:
                self.props[s[0]] = s[1]
        for t in h._kids(node, "fp_text"):
            s = h._strs(t)
            kind = h._tok(t[1]) if len(t) > 1 else None
            if kind in ("reference", "value") and s:
                self.props.setdefault(kind.capitalize(), s[-1])
        self.ref = self.props.get("Reference", "")
        self.value = self.props.get("Value", "")
        lay = h._kid(node, "layer")
        self.side = "B" if lay is not None and "B.Cu" in h._strs(lay) else "F"
        self.drawn = False      # is body the part itself, or a guess at it?
        self.body = self._outline(h, node)

    def _outline(self, h, node):
        """The hull of the part's Fab drawing on its own side, else its
        courtyard less KEEP_OUT_MM all round, else None. A Fab drawing far
        thinner than the courtyard is a line of it (EasyEDA's JST rows), not
        the body. The courtyard takes in the pads too, and ink beside a pad
        shows: only a Fab drawing says a pin 1 mark is covered."""
        at = h._kid(node, "at")
        n = h._nums(at) if at is not None else []
        x, y = (n + [0.0, 0.0])[:2]
        a = n[2] if len(n) > 2 else 0.0
        hulls = []
        for layer in (f"{self.side}.Fab", f"{self.side}.CrtYd"):
            got = []
            for kind in ("fp_line", "fp_rect", "fp_poly", "fp_circle",
                         "fp_arc"):
                for g in h._kids(node, kind):
                    ly = h._kid(g, "layer")
                    if ly is None or layer not in h._strs(ly):
                        continue
                    s = h._shape_geom(g, kind, 0.0, x, y, a)
                    if s is not None and not s.is_empty:
                        got.append(s)
            if got:
                hull = unary_union(got).convex_hull
                if hull.area > 0.5:
                    hulls.append(hull)
                    self.drawn = self.drawn or layer.endswith("Fab")
        if len(hulls) == 2 and _thin(hulls[0]) < _thin(hulls[1]) / 3:
            self.drawn = False
            hulls = hulls[1:]
        if not hulls:
            return None
        if self.drawn:
            return hulls[0]
        inner = hulls[0].buffer(-KEEP_OUT_MM)
        return None if inner.is_empty else inner


def _long(g) -> float:
    x0, y0, x1, y1 = g.bounds
    return max(x1 - x0, y1 - y0)


def _thin(g) -> float:
    x0, y0, x1, y1 = g.bounds
    return min(x1 - x0, y1 - y0)


class Board:
    def __init__(self, h, bg, root, silks, cons, rows, parts_dir=None):
        self.h, self.bg, self.root, self.silks = h, bg, root, silks
        self.cons, self.rows = cons or {}, rows or {}
        self.parts_dir = parts_dir
        self.parts = {}
        for node in h._kids(root, "footprint"):
            p = Part(h, node)
            if p.ref:
                self.parts.setdefault(p.ref, p)
        self.pads = {}
        for p in bg.pads_of():
            if p.ref:
                self.pads.setdefault(p.ref, []).append(p)
        self.copper = {r: unary_union([p.poly for p in ps])
                       for r, ps in self.pads.items()}
        self.texts = [(s, h._block(s)) for s in silks
                      if s.kind == "text" and s.text
                      and s.text.strip() not in self.parts]
        self.supplies = {_supply(h, p.net) for ps in self.pads.values()
                         for p in ps if p.net} - {None}
        silk = self.cons.get("silk")
        self.silk = silk if isinstance(silk, dict) else {}

    def near(self, g, mm, side=None):
        """[(text, its box)] within mm of a shape, references left out."""
        x0, y0, x1, y1 = g.bounds
        out = []
        for s, b in self.texts:
            if side and s.side != side:
                continue
            a0, b0, a1, b1 = b.bounds
            if a0 - mm > x1 or a1 + mm < x0 or b0 - mm > y1 or b1 + mm < y0:
                continue
            if b.distance(g) <= mm:
                out.append((s, b))
        return out

    def seen(self, ref, s, b) -> bool:
        """False for a text the part's own body covers once it is fitted."""
        part = self.parts.get(ref)
        return (part is None or part.body is None or s.side != part.side
                or not part.body.contains(b.centroid))


# ------------------------------------------------------------ connectors

def _tokens(text) -> list[str]:
    """A label's words. + and - stay on theirs: they say which pole."""
    out = []
    for w in re.split(r"[\s/|,:;()\[\]=]+", text or ""):
        w = re.sub(r"[~{}]", "", w).strip(".<>").upper()
        if w:
            out.append(w)
    return out


def _segments(net) -> list[str]:
    return [x for x in re.split(r"[_\-.]+", _last(net)) if x]


def names_pin(h, token, net) -> bool:
    """Does a silk word name this pin: its net, a part of the net's name (TX
    on MCU_TX), or its place in the supply (+, GND)?"""
    last = _last(net)
    if h._names(token, net):
        return True
    if GROUND.match(last):
        return token in GROUND_WORDS
    if RAIL.match(last) and token in RAIL_WORDS:
        return True
    segs = _segments(net)
    word = token.lstrip("+")
    if word in segs:
        return True
    flat, t = _squash(last), _squash(token)
    return len(t) >= 2 and (t == flat or (len(t) >= 3 and t in flat)
                            or (len(flat) >= 3 and flat in t))


def _pin_pitch(pads) -> float:
    cs = [p.center for p in pads]
    ds = [math.dist(a, b) for i, a in enumerate(cs) for b in cs[i + 1:]]
    ds = [d for d in ds if d > 0.05]
    return min(ds) if ds else 0.0


def hand_wired(b: Board, ref: str) -> tuple[bool, str]:
    """(is it wired pin by pin, why not)."""
    part, pads = b.parts[ref], [p for p in b.pads[ref] if p.number]
    if TAG_CONNECT.search(part.name) or TAG_CONNECT.search(part.value):
        return False, "a Tag-Connect cable's fixed pinout"
    fam, _on = matinglib.classify(ref, part.fpid, part.props, b.rows.get(ref))
    if fam is not None and fam["family"] not in HAND_WIRED:
        return False, f"a standard plug ({fam['family']})"
    if fam is None and not HAND_WIRED_FP.search(part.name):
        return False, "its footprint name says no connector type"
    mates = {str(e.get(k)) for e in b.cons.get("mating_pairs") or []
             if isinstance(e, dict) for k in ("ref", "mate_ref") if e.get(k)}
    if ref in mates:
        return False, "it mates with another board"
    if _pin_pitch(pads) < 1.5 and len({p.number for p in pads}) == 10 and any(
            DEBUG.search(_last(p.net)) for p in pads):
        return False, "the 10-pin debug cable's fixed pinout"
    if len({p.number for p in pads}) > MAX_PINS:
        return False, f"more than {MAX_PINS} pins"
    return True, ""


def poles(part, pads) -> list:
    """The pads a wire reaches: numbered, and not the tabs that hold the
    shell, which an import numbers after the last pole (CONN-SMD_2P's 3, 4)."""
    m = re.search(r"(?:^|[_-])(\d+)P(?=[-_]|$)|_\d+x(\d+)[_-].*MP", part.name)
    n = int(m.group(1) or m.group(2)) if m else 0
    return [p for p in pads if p.number.isdigit()
            and (not n or int(p.number) <= n)] or [p for p in pads if p.number]


def needed(b: Board, ref) -> tuple[dict, str]:
    """({pad number: net} to be named, why) for a hand-wired connector."""
    named = {}
    for p in poles(b.parts[ref], b.pads[ref]):
        if b.h._named(p.net):
            named.setdefault(p.number, p.net)
    lasts = {n: _last(net) for n, net in named.items()}
    ground = any(GROUND.match(v) for v in lasts.values())
    rail = any(RAIL.match(v) and not GROUND.match(v) for v in lasts.values())
    debug = any(DEBUG.search(v) for v in lasts.values())
    volts = {_supply(b.h, n) for n in named.values()} - {None}
    if ground and rail or len(volts) > 1:
        return named, "power can go in the wrong way round"
    if debug:
        return named, "the debug lines can go on the wrong pins"
    if len(set(named.values())) >= 3:
        return named, "the wires can go on the wrong pins"
    return {}, ""


def _telling(h, labels, want) -> set[str]:
    """The words that name one net of the connector. BR1 beside BR1_EP and
    BR1_SN says which plug it is, not which pin."""
    nets = {h._norm(n): n for n in want.values()}.values()
    return {t for s, _x in labels for t in _tokens(s.text)
            if sum(names_pin(h, t, n) for n in nets) == 1
            or any(h._names(t, n) for n in nets)}


def _other_supply(b: Board, text, nets) -> bool:
    """The text names one of these supplies and also one that is elsewhere on
    the board: "+12V 1A  +5V 0.5A" by a connector with no +5V."""
    said = {_supply(b.h, t) for t in _tokens(text)} - {None}
    own = {_supply(b.h, n) for n in nets}
    return bool(said & own and (said - own) & b.supplies)


def _labels(b: Board, ref):
    g = b.copper[ref]
    return [(s, x) for s, x in b.near(g, b.h.LABEL_MM) if b.seen(ref, s, x)]


def check_connectors(b: Board, skip: set[str]) -> tuple[list[dict], dict]:
    out, unjudged, judged = [], {}, 0
    for ref in sorted(b.pads):
        if ref not in b.parts or not b.h.CONNECTOR_REF.match(ref):
            continue
        if len({p.number for p in b.pads[ref] if p.number}) < 2:
            continue
        ok, why = hand_wired(b, ref)
        if not ok:
            unjudged.setdefault(why, []).append(ref)
            continue
        judged += 1
        if ref not in skip:
            v = _pins(b, ref)
            if v:
                out.append(v)
        v = _pin1(b, ref)
        if v:
            out.append(v)
    return out, {"judged": judged,
                 "not_judged": [{"why": w, "refs": r}
                                for w, r in sorted(unjudged.items())]}


def _pins(b: Board, ref):
    pads = b.pads[ref]
    want, risk = needed(b, ref)
    if not want:
        return None
    nets = {p.net for p in pads if p.net}
    labels = [(s, x) for s, x in _labels(b, ref)
              if not _other_supply(b, s.text, nets)]
    tokens = _telling(b.h, labels, want)
    left = {}
    for num, net in want.items():
        if any(names_pin(b.h, t, net) for t in tokens):
            continue
        own = [p.poly for p in pads if p.number == num]
        if any(num.upper() in _tokens(s.text)
               and min(x.distance(o) for o in own) <= POLE_MM
               for s, x in labels):
            continue
        left[num] = net
    if not left:
        return None
    hidden = sorted({s.text for s, x in b.near(b.copper[ref], b.h.LABEL_MM)
                     if not b.seen(ref, s, x) and any(
                         names_pin(b.h, t, n)
                         for t in _telling(b.h, [(s, x)], want)
                         for n in left.values())})
    lab = ", ".join(f"{n} {_last(net)}" for n, net in list(left.items())[:12])
    tail = (f"; {', '.join(repr(t) for t in hidden)} is under the part's body"
            if hidden else "")
    return violation(
        SCRIPT, "warning", _at(b.copper[ref]), None, None, [ref],
        f"{ref}: {len(left)} of its {len(want)} pins have no name on the silk "
        f"within {b.h.LABEL_MM:g} mm ({lab}){tail}. Wired from the board "
        f"alone, {risk}. Print each net's name, or the pin's number, beside "
        "its pin", SCRIPT, kind="pin_labels_missing", ref=ref,
        form="hidden" if hidden else "pins", pins=sorted(left),
        nets=[left[k] for k in sorted(left)], pins_needed=len(want))


def supply_poles(b: Board, ref) -> dict:
    """{"+": net, "-": net} of a connector or battery holder with one supply
    and one ground on its pads and nothing else; {} for any other part."""
    part = b.parts.get(ref)
    if part is None or not SUPPLY_REF.match(ref):
        return {}
    nets = {p.net for p in b.pads[ref] if p.number and b.h._named(p.net)}
    ground = [n for n in nets if GROUND.match(_last(n))]
    rail = [n for n in nets if RAIL.match(_last(n)) and n not in ground]
    if len(nets) != 2 or len(ground) != 1 or len(rail) != 1:
        return {}
    fam, _on = matinglib.classify(ref, part.fpid, part.props, b.rows.get(ref))
    if FIXED_POLES.search(f"{(fam or {}).get('family', '')} {part.name}"):
        return {}
    mates = {str(e.get(k)) for e in b.cons.get("mating_pairs") or []
             if isinstance(e, dict) for k in ("ref", "mate_ref") if e.get(k)}
    return {} if ref in mates else {"+": rail[0], "-": ground[0]}


def _contacts(b: Board, ref, net) -> list:
    """The pads that carry a pole. A plug's mounting legs are often tied to
    ground too (an XT60's two legs), and a "+" may well sit by one: a pad
    under half the size of the part's biggest is a leg, not the pole."""
    big = max(p.poly.area for p in b.pads[ref])
    on = [p for p in b.pads[ref] if p.net == net]
    return [p for p in on if p.poly.area >= 0.5 * big] or on


def _nearer(b: Board, ref, at, net, other) -> bool:
    """Is a mark LABEL_SLACK_MM nearer a pad on `net` than one on `other`?"""
    near = {n: min(math.dist(at, p.center) for p in _contacts(b, ref, n))
            for n in (net, other)}
    return near[other] - near[net] >= b.h.LABEL_SLACK_MM - 1e-6


def _pole_word(h, token, sign, net) -> bool:
    if sign == "+":
        return (token[0] == "+" or token[-1] == "+"
                or names_pin(h, token, net)) and token not in GROUND_WORDS
    return names_pin(h, token, net)


def _pole_marked(b: Board, cv, fps, ref, poles_) -> bool:
    """Does anything in sight say which pole is which?"""
    for s, x in _labels(b, ref):
        words = _tokens(s.text)
        said = {sign for sign, net in poles_.items()
                if any(_pole_word(b.h, w, sign, net) for w in words)}
        if len(said) == 2 or len(words) > 1 and {"+", "-"} & set(words):
            return True                      # "+ 12V -", "CENTRE +"
        for sign in said:
            other = poles_["-" if sign == "+" else "+"]
            if _nearer(b, ref, _at(x), poles_[sign], other):
                return True
    fp = fps.get(ref)
    if fp is None:
        return False
    fp = replace(fp, own_silk=fp.own_silk + fp.board_silk)
    # a drawn + is in the footprint's own frame; turn it onto the board
    turn = math.radians(fp.rot)
    cos, sin = math.cos(turn), math.sin(turn)
    body = b.parts[ref].body
    for ux, uy in ((1.0, 0.0), (0.0, 1.0)):
        for x, y in cv._plus_signs(fp, ux, uy):
            at = (fp.x + x * cos + y * sin, fp.y - x * sin + y * cos)
            if (_nearer(b, ref, at, poles_["+"], poles_["-"])
                    and not (body is not None and body.contains(Point(at)))):
                return True
    return False


def check_power_marks(b: Board, cv, fps, skip: set[str]) -> list[dict]:
    """A power connector whose silk doesn't say which wire is + (#1595)."""
    out = []
    for ref in sorted(b.pads):
        poles_ = {} if ref in skip else supply_poles(b, ref)
        if not poles_ or _pole_marked(b, cv, fps, ref, poles_):
            continue
        plus, minus = _last(poles_["+"]), _last(poles_["-"])
        nums = sorted({p.number for p in b.pads[ref]
                       if p.net == poles_["+"] and p.number})
        out.append(violation(
            SCRIPT, "warning", _at(b.copper[ref]), None, poles_["+"], [ref],
            f"{ref} takes power on two wires, {plus} and {minus}, and nothing "
            f"in sight within {b.h.LABEL_MM:g} mm says which is +. Wired or "
            f"plugged in backwards, {plus} goes negative. Print a + beside "
            f"pad {', '.join(nums)}, where the fitted part doesn't cover it",
            SCRIPT, kind="power_polarity_unmarked", ref=ref, plus_pads=nums,
            plus_net=poles_["+"], minus_net=poles_["-"]))
    return out


def _pin1_cues(b: Board, ref):
    """(pad 1, the other pads, the marks beside pad 1); None where the part
    has no one pad 1."""
    part = b.parts[ref]
    first = [p for p in b.pads[ref] if p.number in ("1", "A1")]
    if len(first) != 1:
        return None
    pad = first[0]
    others = [p for p in b.pads[ref] if p is not pad and p.number]
    cues = []
    for s in b.silks:
        if s.side != part.side or s.kind not in ("text", "circle", "poly"):
            continue
        if s.kind == "text" and (s.text or "").strip() not in ("1", "A1"):
            continue
        if s.kind != "text" and _long(s.geom) > CUE_MAX_MM:
            continue
        d = s.geom.distance(pad.poly)
        if d <= CUE_MM and all(s.geom.distance(o.poly) > d for o in others):
            cues.append(s)
    return pad, others, cues


def _pin1(b: Board, ref):
    part, got = b.parts[ref], _pin1_cues(b, ref)
    if part.body is None or not part.drawn or got is None:
        return None
    pad, others, cues = got
    if not cues or not all(part.body.intersection(s.geom).area
                           > 0.8 * s.geom.area for s in cues):
        return None
    if _bracketed(b, ref, pad, others):
        return None
    if _named(b, ref, pad):
        return None                         # its label says which end it is
    return violation(
        SCRIPT, "warning", pad.center, f"{part.side}.SilkS", pad.net, [ref],
        f"{ref}: its pin 1 mark is under its own body, where nobody sees it "
        "once the part is on. Print a dot or a 1 outside the outline", SCRIPT,
        kind="pin1_cue_hidden", ref=ref, cues=len(cues))


def _named(b: Board, ref, pad) -> bool:
    """A text beside the connector names pin 1's net."""
    want, _ = needed(b, ref)
    return pad.number in want and any(
        names_pin(b.h, t, want[pad.number]) for s, _x in _labels(b, ref)
        for t in _tokens(s.text))


def _fitted(b: Board, ref) -> bool:
    """A part stands on the board there."""
    return not NOT_FITTED.match(ref) and "dnp" not in (
        (b.bg.footprints.get(ref) or {}).get("attrs") or ())


def _covers(b: Board) -> dict:
    """{ref: (side, the board a fitted part covers)}: the hull of its body and
    its pads, since a chip part stands over the gap between its pads."""
    out = {}
    for ref, copper in b.copper.items():
        part = b.parts.get(ref)
        if part is None or not _fitted(b, ref):
            continue
        out[ref] = (part.side, unary_union(
            [g for g in (part.body, copper) if g is not None]).convex_hull)
    return out


def check_cue_under_neighbour(b: Board, cv, fps, done: set[str]) -> list[dict]:
    """Every pin 1 mark a part has is under the part next to it."""
    out, covers = [], _covers(b)
    for ref in sorted(covers, key=cv._natural):
        if ref in done or len({p.number for p in b.pads[ref] if p.number}) < 3:
            continue
        got = _pin1_cues(b, ref)
        if got is None:
            continue
        pad, others, cues = got
        part, own = b.parts[ref], b.copper[ref].centroid
        cues = [s for s in cues if s.ref in (None, "", ref)]
        near = {r: g for r, (side, g) in covers.items()
                if r != ref and side == part.side and not g.contains(own)
                and any(g.intersects(s.geom) for s in cues)}
        if not near:
            continue
        over, least = set(), 1.0
        for s in cues:
            under = {r for r, g in near.items()
                     if g.intersection(s.geom).area > 0.02 * s.geom.area}
            share = unary_union([near[r] for r in under]).intersection(
                s.geom).area / s.geom.area
            if share >= CUE_COVERED:
                over |= under
                least = min(least, share)
            elif part.body is None or not part.drawn or part.body.intersection(
                    s.geom).area <= 0.8 * s.geom.area:
                over = set()                # this mark shows
                break
        if not over or part.body is not None and _bracketed(
                b, ref, pad, others):
            continue
        if ref in fps and (b.h._notch(cv, fps[ref]) or ("", ""))[1] == "ok":
            continue                        # the outline's notch shows its end
        if b.h.CONNECTOR_REF.match(ref) and _named(b, ref, pad):
            continue
        names = sorted(over, key=cv._natural)
        at = _at(unary_union([s.geom for s in cues]))
        out.append(violation(
            SCRIPT, "warning", at, f"{part.side}.SilkS", pad.net,
            [ref, *names],
            f"{ref}: its pin 1 mark is under {' and '.join(names)}, "
            f"{100 * least:.0f}% of it, so it is hard to see or gone once "
            f"{'they are' if len(names) > 1 else 'that is'} on. Print a dot "
            f"or a 1 beside pad {pad.number} in the open", SCRIPT,
            kind="pin1_cue_hidden", ref=ref, form="neighbour", over=names,
            hidden_pct=round(100 * least), cues=len(cues)))
    return out


def _bracketed(b: Board, ref, pad, others) -> bool:
    """Short lines outside the body round pad 1 and round no other pad: the
    corner KiCad's pin headers draw at pin 1."""
    part = b.parts[ref]
    lines = [s.geom for s in b.silks
             if s.kind == "line" and s.ref == ref and s.side == part.side
             and _long(s.geom) <= BRACKET_MM
             and not part.body.contains(s.geom.centroid)]

    def by(p):
        rest = [q for q in [pad, *others] if q is not p]
        return sum(1 for g in lines if g.distance(p.poly) <= CUE_MM
                   and all(g.distance(q.poly) > g.distance(p.poly)
                           for q in rest))
    mine = by(pad)
    return mine > 0 and all(by(o) < mine for o in others)


def check_pin1_end(b: Board, cv) -> list[dict]:
    """Every pin 1 mark of a connector is by the last pins of its rows."""
    out = []
    for ref in sorted(b.pads, key=cv._natural):
        part = b.parts.get(ref)
        if part is None or not b.h.CONNECTOR_REF.match(ref):
            continue
        ends = _row_ends(b.pads[ref])
        if ends is None:
            continue
        first, last = ends
        marks = _end_marks(b, ref)
        by = [min(b.pads[ref], key=lambda p: s.geom.distance(p.poly)
                  if p.number else math.inf) for s in marks]
        if not marks or any(p not in last for p in by):
            continue
        pin = next(p for p in first if p.number == "1")
        if part.body is not None and _bracketed(
                b, ref, pin, [p for p in b.pads[ref] if p is not pin
                              and p.number]):
            continue
        at = _at(unary_union([s.geom for s in marks]))
        far = " and ".join(sorted({p.number for p in last}, key=cv._natural))
        out.append(violation(
            SCRIPT, "error", at, f"{part.side}.SilkS", None, [ref],
            f"{ref} ({part.name}): its pin 1 mark is on the silk at pin "
            f"{far}'s end, and pin 1 is at the other end. Fitted to the mark "
            "it goes on turned round, and its cable with it", SCRIPT,
            kind="silk_polarity_wrong", ref=ref, footprint=part.name,
            mark="end", mark_at=[rnd(at[0]), rnd(at[1])], pin="1"))
    return out


def _row_ends(pads):
    """(the pads at pin 1's end, the pads at the other end) of a part in one
    or two rows; None where it isn't, or pin 1 is not at an end."""
    pads = [p for p in pads if p.number]
    first = [p for p in pads if p.number == "1"]
    if len(first) != 1 or len(pads) < 2:
        return None
    xs, ys = [p.center[0] for p in pads], [p.center[1] for p in pads]
    along = 0 if max(xs) - min(xs) >= max(ys) - min(ys) else 1
    rows: list[float] = []
    for v in sorted(p.center[1 - along] for p in pads):
        if not rows or v - rows[-1] > SAME_ROW_MM:
            rows.append(v)
    if len(rows) > 2:
        return None
    at = [p.center[along] for p in pads]
    lo, hi = min(at), max(at)
    if hi - lo <= 2 * SAME_ROW_MM or len(rows) == 2 and len(pads) < 6:
        return None
    ends = [[p for p in pads if abs(p.center[along] - v) <= SAME_ROW_MM]
            for v in (lo, hi)]
    if first[0] in ends[1]:
        ends.reverse()
    return ends if first[0] in ends[0] else None


def _end_marks(b: Board, ref) -> list:
    """The small shapes and "1"s on the silk that are this part's."""
    out = []
    for s in b.silks:
        if s.side != b.parts[ref].side or s.ref not in (None, "", ref):
            continue
        if s.kind == "text":
            if (s.text or "").strip() not in ("1", "A1"):
                continue
        elif s.kind not in ("circle", "poly", "rect") \
                or _long(s.geom) > END_CUE_MM:
            continue
        d = min(s.geom.distance(p.poly) for p in b.pads[ref] if p.number)
        if d > CUE_MM or s.ref != ref and any(
                s.geom.distance(g) <= d for r, g in b.copper.items()
                if r != ref):
            continue
        out.append(s)
    return out


# ------------------------------------------------------------ references

def check_refdes_over(b: Board, done: set[str]) -> list[dict]:
    out = []
    boxes = b.h.pad_extent_boxes(b.bg)
    others = {side: b.h.pad_extent_boxes(b.bg, side) for side in ("F", "B")}
    for ref, s in b.h.refdes_texts(b.root):
        own = boxes.get(ref)
        if ref in done or own is None or ref not in b.parts:
            continue
        c = s.geom.centroid
        if own.distance(c) < 0.05:
            continue
        for other, ob in others[s.side].items():
            part = b.parts.get(other)
            if other == ref or part is None or part.side != s.side \
                    or not ob.contains(c) or ob.intersects(own) \
                    or other.startswith("AE"):      # copper, not a part
                continue
            if part.body is not None and not part.body.contains(c):
                continue
            if s.geom.intersection(ob).area < 0.5 * s.geom.area:
                continue
            out.append(violation(
                SCRIPT, "warning", s.pos, f"{s.side}.SilkS", None, [ref],
                f'refdes "{ref}" is printed on {other}, '
                f"{own.distance(s.geom):.2f} mm from its own pads: it reads "
                f"as {other}'s label, or {other} covers it. Move it beside "
                f"{ref} (place_edit.py move_text)", SCRIPT,
                kind="silk_misattributed", ref=ref, form="over",
                nearest_ref=other, nearest_mm=0.0,
                offset_mm=rnd(own.distance(s.geom))))
            break
    return out


# ------------------------------------------------------------ polarity

def _roles(cv, h, fp) -> dict:
    """{"K": pad, "A": pad} or {"+": pad, "-": pad}; {} where not known."""
    nums = {p.number for p in fp.pads if p.number}
    if len(nums) != 2 or not cv.is_polar(fp) or cv.is_keyed(fp) \
            or cv.is_switch(fp) or h._roles_guessed(cv, fp):
        return {}
    roles = {r: n for n, r in cv.board_roles(fp, None).items()}
    if cv._POLAR_REF.match(fp.ref) and set(roles) == {"+", "-"}:
        roles = {"A": roles["+"], "K": roles["-"]}
    return roles if set(roles) in ({"K", "A"}, {"+", "-"}) else {}


def _is_led(part) -> bool:
    return "LED" in part.name.upper() or "LED" in part.value.upper()


def _signs_in_line(b: Board, s, signs, ref, poles_) -> bool:
    """Do `s` and a sign of the other kind stand in one line along this
    connector's poles, each at one of them? Either way round: swapped signs
    are this connector's too."""
    for p in _contacts(b, ref, poles_["+"]):
        for q in _contacts(b, ref, poles_["-"]):
            (px, py), (qx, qy) = p.center, q.center
            pitch = math.hypot(qx - px, qy - py)
            if pitch < 0.05:
                continue
            ux, uy = (qx - px) / pitch, (qy - py) / pitch

            def spot(t):
                x, y = _at(t.geom)
                return ((x - px) * ux + (y - py) * uy,
                        (y - py) * ux - (x - px) * uy)
            at, off = spot(s)
            for t in signs:
                if t.side != s.side or t.text.strip() == s.text.strip():
                    continue
                at2, off2 = spot(t)
                ends = sorted((at, at2))
                if (abs(off2 - off) <= b.h.ROW_ACROSS_MM
                        and abs(ends[0]) <= pitch / 4
                        and abs(ends[1] - pitch) <= pitch / 4):
                    return True
    return False


def _sign_owner(b: Board, s, signs, near) -> str:
    """The part a "+" or "-" belongs to: the one power connector in reach
    whose two poles a pair of signs lines up with, else the nearest. A screw
    terminal's body keeps its signs 5 mm from its pads, and another
    connector's pad can come nearer."""
    lined = []
    for ref in dict.fromkeys(r for d, r in near if d <= b.h.LABEL_MM):
        poles_ = supply_poles(b, ref)
        if poles_ and _signs_in_line(b, s, signs, ref, poles_):
            lined.append(ref)
    return lined[0] if len(lined) == 1 else near[0][1]


def check_supply_signs(b: Board, cv, fps) -> list[dict]:
    """A "+" or "-" by a two-wire power connector's other pole. The sign is
    the connector's when it is one of a pair that lines up with its poles,
    or its pad is the nearest, and no polarised part is near enough for the
    sign to be that part's."""
    out = []
    signs = [s for s in b.silks
             if s.kind == "text" and (s.text or "").strip() in ("+", "-")]
    pads = [p for p in b.bg.pads_of() if p.ref and p.number]
    for s in signs:
        word = s.text.strip()
        near = sorted(((s.geom.distance(p.poly), p.ref) for p in pads
                       if s.side in b.h.pad_side(p)))
        if not near or near[0][0] > b.h.LABEL_MM:
            continue
        ref = _sign_owner(b, s, signs, near)
        poles_ = supply_poles(b, ref)
        if not poles_ or s.ref not in (None, "", ref):
            continue
        if any(r != ref and d <= max(TEXT_POLARITY_MM, near[0][0] + 1.0)
               and r in fps and cv.is_polar(fps[r]) for d, r in near):
            continue
        right = poles_[word]
        wrong = poles_["-" if word == "+" else "+"]
        if not _nearer(b, ref, _at(s.geom), wrong, right):
            continue
        nums = sorted({p.number for p in b.pads[ref]
                       if p.net == right and p.number})
        out.append(violation(
            SCRIPT, "error", s.pos, f"{s.side}.SilkS", None, [ref],
            f'{ref}: the "{word}" on the silk is beside its {_last(wrong)} '
            f"pad, and {_last(right)} is pad {', '.join(nums)}. Wired to the "
            "silk, the supply goes in backwards", SCRIPT,
            kind="silk_polarity_wrong", ref=ref, mark="text",
            mark_at=[rnd(s.pos[0]), rnd(s.pos[1])], pin=nums[0],
            footprint=b.parts[ref].name))
    return out


def check_polarity_text(b: Board, cv, fps) -> list[dict]:
    """A letter or sign printed on the board beside the wrong pad."""
    out = []
    marks = [s for s in b.silks if s.kind == "text"
             and (s.text or "").strip().upper() in ("K", "A", "+", "-")]
    if not marks:
        return out
    pads = [p for p in b.bg.pads_of() if p.ref and p.number]
    for s in marks:
        near = sorted((s.geom.distance(p.poly), p.ref, p.number)
                      for p in pads if s.side in b.h.pad_side(p))[:3]
        if not near or near[0][0] > TEXT_POLARITY_MM:
            continue
        d, ref, num = near[0]
        if ref not in fps or ref not in b.parts:
            continue
        roles = _roles(cv, b.h, fps[ref])
        word = s.text.strip().upper()
        if "K" in roles and word in "+-":
            if not _is_led(b.parts[ref]):
                continue                     # a rectifier's + may be its K
            word = "A" if word == "+" else "K"
        right = roles.get(word)
        if right is None or right == num:
            continue
        c = s.geom.centroid
        dr = min(c.distance(Point(p.center)) for p in b.pads[ref]
                 if p.number == right)
        dn = min(c.distance(Point(p.center)) for p in b.pads[ref]
                 if p.number == num)
        if dr - dn < b.h.LABEL_SLACK_MM:
            continue
        out.append(violation(
            SCRIPT, "error", s.pos, f"{s.side}.SilkS", None, [ref],
            f'{ref}: the "{s.text.strip()}" on the silk is beside pad {num}, '
            f"and {ref}'s {word} is pad {right}. Fitted to the silk, the part "
            "goes on backwards", SCRIPT, kind="silk_polarity_wrong", ref=ref,
            mark="text", mark_at=[rnd(s.pos[0]), rnd(s.pos[1])], pin=right,
            footprint=b.parts[ref].name))
    return out


def check_conflict(b: Board, cv, fps) -> list[dict]:
    """Two marks on one part that point to opposite ends."""
    out = []
    for ref in sorted(fps, key=cv._natural):
        fp = fps[ref]
        got = _cues(b, cv, fp)
        ends = {e for _w, e in got}
        if len(ends) != 2:
            continue
        said = "; ".join(f"the {w} is at pad {e}'s end" for w, e in got)
        out.append(violation(
            SCRIPT, "warning", (fp.x, fp.y),
            ("F" if fp.side == "top" else "B") + ".SilkS", None, [ref],
            f"{ref} ({fp.name}): its silk marks disagree: {said}. Whoever "
            "fits it can read either. Leave one, at the right end", SCRIPT,
            kind="silk_polarity_conflict", ref=ref, footprint=fp.name,
            cues=[{"mark": w, "pad": e} for w, e in got]))
    return out


def _cues(b: Board, cv, fp) -> list[tuple[str, str]]:
    """[(what, the pad it points at)]: a diode's cathode by its cut corners
    or bar and by a dot, or an IC's pin 1 end by its dot and by its notch."""
    roles = _roles(cv, b.h, fp)
    if "K" in roles:
        k, a = roles["K"], roles["A"]
        got = []
        m = cv.polarity_mark(replace(fp, plus_texts=[]))
        if m.get("state") in ("ok", "wrong") and m.get("form") != "plus":
            what = "cut corner" if m.get("form") == "cut" else "bar"
            got.append((what, k if m["state"] == "ok" else a))
        at = {n: (sum(p.x for p in fp.pads if p.number == n)
                  / sum(1 for p in fp.pads if p.number == n),
                  sum(p.y for p in fp.pads if p.number == n)
                  / sum(1 for p in fp.pads if p.number == n)) for n in (k, a)}
        near = {min((k, a), key=lambda n: math.dist(at[n], d))
                for d in fp.marks
                if abs(math.dist(at[k], d) - math.dist(at[a], d))
                > 0.3 * math.dist(at[k], at[a])}
        if len(near) == 1:
            got.append(("dot", near.pop()))
        return got if len(got) == 2 else []
    if not re.match(r"^(U|IC)\d", fp.ref) or len(fp.marks) != 1:
        return []
    notch = b.h._notch(cv, fp)
    dot = cv.silk_mark(replace(fp, board_marks=[], board_silk=[],
                               board_plus=[]))
    if notch is None or dot.get("state") not in ("ok", "wrong"):
        return []
    pads = [p for p in fp.pads if p.number]
    near = min(pads, key=lambda p: math.dist((p.x, p.y), fp.marks[0]))
    if near.number not in b.h._corner_pads(cv, fp):
        return []
    last = max(pads, key=lambda p: math.dist(
        (p.x, p.y), next((q.x, q.y) for q in pads if q.number == "1"))).number
    if (dot["state"] == "ok") == (notch[1] == "ok"):
        return []
    return [("dot", "1" if dot["state"] == "ok" else near.number),
            ("notch", "1" if notch[1] == "ok" else last)]


ROUND_CAP = re.compile(r"_BD\d|^CP_|Elec|Tantal|^CASE-[A-E]", re.I)
# a TVS with no polarity: SMAJ15CA, ESD101-B1, or its parts.json row says so
TWO_WAY = re.compile(r"\dCA(?![A-Z0-9])|ESD\d+-?B\d|\bBI-?DIR", re.I)
ONLY_FARADS = re.compile(r"[\d.]+ ?[pn]F", re.I)    # an ESD part's value, no name


def check_unverified(b: Board, cv, fact: dict) -> list[dict]:
    """polarity_unverified: polarised parts with nothing on the silk and
    nothing on file (datasheet, extraction, LCSC pin names) that says which
    end is which. One finding for the board."""
    if not b.rows:
        return []
    import easyeda
    cache = cv.default_cache(Path(b.parts_dir) / "parts.json")
    bare, seen = [], {}
    for ref in sorted({r for g in fact.get("not_judged_refs") or []
                       for r in g["refs"]}, key=cv._natural):
        row, part = b.rows.get(ref), b.parts.get(ref)
        if row is None or part is None or row.get("datasheet"):
            continue
        said = " ".join(str(row.get(k) or "") for k in ("value", "mpn"))
        if not (re.match(r"^(D|LED|CR)\d", ref) and not TWO_WAY.search(said)
                or re.match(r"^C\d", ref) and ROUND_CAP.search(part.name)):
            continue
        code = str(row.get("lcsc") or "")
        if code not in seen:
            model = easyeda.get(code, cache, fetch=False) if code else None
            seen[code] = bool(model and cv._role_pair(cv.model_roles(model)))
        if not seen[code]:
            bare.append(ref)
    if not bare:
        return []
    return [violation(
        SCRIPT, "warning", _at(b.copper[bare[0]]), None, None, bare,
        f"{', '.join(bare)}: polarised, with no polarity mark that can be "
        "read on the silk, and parts.json has no datasheet, so nothing "
        "shows which way they go on. Add the datasheet, or a mark at the "
        "cathode or +", SCRIPT, kind="polarity_unverified",
        ref=bare[0])]


def _marks_an_end(b: Board, cv, fp, pads) -> bool:
    """Anything on the silk that sets one end of a two-pad part apart from
    the other. The lines along its sides don't, however far each runs: only
    what is left when the part is turned end for end over itself does."""
    (ax, ay), (bx, by) = [
        (sum(p.x for p in ps) / len(ps), sum(p.y for p in ps) / len(ps))
        for ps in pads]
    span = math.dist((ax, ay), (bx, by))
    if span <= 0:
        return True
    ux, uy = (bx - ax) / span, (by - ay) / span
    mx, my = (ax + bx) / 2, (ay + by) / 2
    ink, turned = [], []
    for s in fp.own_silk + fp.board_silk:
        for p, q in zip(s, s[1:]):
            d = math.dist(p, q)
            if d == 0 or abs((q[0] - p[0]) * ux + (q[1] - p[1]) * uy) > 0.95 * d:
                continue
            ends = [((x - mx) * ux + (y - my) * uy, (y - my) * ux - (x - mx) * uy)
                    for x, y in (p, q)]
            ink.append(LineString(ends))
            turned.append(LineString([(-u, v) for u, v in ends]))
    if ink and unary_union(ink).difference(
            unary_union(turned).buffer(MIRROR_MM)).length > MIRROR_MM:
        return True
    return any(not re.fullmatch(r"[A-Z0-9 ._/-]{2,}|[BD-JL-Z02-9]",
                                s.text.strip(), re.I)
               for s, _x in b.near(b.copper[fp.ref], TEXT_POLARITY_MM,
                                   b.parts[fp.ref].side))


def check_mark_missing(b: Board, cv, fps, done: set[str]) -> list[dict]:
    """polarity_mark_missing: one finding for each kind of footprint."""
    bare: dict[tuple, list[str]] = {}
    for ref in sorted(fps, key=cv._natural):
        fp, part = fps[ref], b.parts.get(ref)
        nums = sorted({p.number for p in fp.pads if p.number})
        if ref in done or part is None or ref not in b.copper \
                or len(nums) != 2 or not cv._POLAR_REF.match(ref) \
                or cv.is_keyed(fp) or cv.is_switch(fp):
            continue
        said = {p.function for p in fp.pads if p.function}
        if not {"K", "A"} <= set(cv.board_roles(fp, None).values()) \
                or said and not cv.pin_roles(cv._pad_functions(fp)):
            continue                         # a two-way TVS, or not known
        row = b.rows.get(ref) or {}
        if TWO_WAY.search(" ".join([part.value, *(str(row.get(k) or "") for k in (
                "value", "mpn", "description", "attributes"))])):
            continue
        if not said and not row and ONLY_FARADS.fullmatch(part.value.strip()):
            continue                         # it may well block both ways
        if not _marks_an_end(b, cv, fp, [
                [p for p in fp.pads if p.number == n] for n in nums]):
            bare.setdefault((part.side, part.name), []).append(ref)
    return [violation(
        SCRIPT, "warning", _at(b.copper[refs[0]]), f"{side}.SilkS", None, refs,
        f"{', '.join(refs)} ({name}): no cathode mark on the silk, which is "
        "the same at both ends. Put in backwards it blocks. Print a bar or a "
        "K at the cathode's end", SCRIPT, kind="polarity_mark_missing",
        ref=refs[0], footprint=name) for (side, name), refs in bare.items()]


# ------------------------------------------------------------ legends

def check_required(b: Board) -> list[dict]:
    out = []
    items = b.silk.get("required")
    for e in items if isinstance(items, list) else []:
        e = {"text": e} if isinstance(e, str) else e
        if not isinstance(e, dict) or not e.get("text"):
            continue
        want, ref, layer = _plain(e["text"]), e.get("ref"), e.get("layer")
        side = {"F": "F", "B": "B"}.get(str(layer or "")[:1])
        hits = [(s, x) for s, x in b.texts
                if want in _plain(s.text) and (side is None or s.side == side)]
        where = f" on {layer}" if layer else ""
        if ref:
            where += f" within {REQUIRED_MM:g} mm of {ref}"
            g = b.copper.get(ref)
            hits = [(s, x) for s, x in hits
                    if g is not None and x.distance(g) <= REQUIRED_MM
                    and b.seen(ref, s, x)]
        if hits:
            continue
        g = b.copper.get(ref) if ref else None
        out.append(violation(
            SCRIPT, "error", _at(g) if g is not None else None, layer, None,
            [ref] if ref else [],
            f'constraints.json silk.required asks for "{e["text"]}"{where}, '
            "and it is not printed there"
            + (f" ({e['why']})" if e.get("why") else ""), SCRIPT,
            kind="silk_required_missing", ref=ref, required=e["text"]))
    return out


def _plain(text) -> str:
    return re.sub(r"\s+", "", str(text)).upper().replace("\u03a9", "OHM")


def _shows(b: Board, ref) -> set[str]:
    """The nets a light or button is wired to, and those one resistor on."""
    own = {p.net for p in b.pads[ref] if p.net}
    out = set(own)
    for r, pads in b.pads.items():
        nets = {p.net for p in pads if p.net}
        if re.match(r"^R\d", r) and len(nets) == 2 and any(
                n in own and not GROUND.match(_last(n)) for n in nets):
            out |= nets
    return {n for n in out if not GROUND.match(_last(n))}


def _is_a_connectors(b: Board, ref, s, box) -> bool:
    """The word stands by a connector, clearly nearer than to this part, and
    names nothing this part is wired to: DC OUT on a jack beside an LED that
    shows the input."""
    mine = box.distance(b.copper[ref]) - OWNED_MM
    if not any(CONNECTOR.match(r) and b.parts[r].side == s.side
               and g.distance(box) <= mine
               for r, g in b.copper.items() if r in b.parts):
        return False
    return not any(names_pin(b.h, t, n)
                   for t in _tokens(s.text) for n in _shows(b, ref))


def _is_a_pins(b: Board, ref, s, box) -> bool:
    """The word names a pin of a connector and stands nearer the connector:
    +5V between a header and a light. A light it nearly touches keeps it."""
    mine = box.distance(b.copper[ref])
    return mine > OWNED_MM and any(
        CONNECTOR.match(r) and r in b.parts and g.distance(box) < mine
        and any(names_pin(b.h, t, p.net) for t in _tokens(s.text)
                for p in b.pads[r] if b.h._named(p.net))
        for r, g in b.copper.items())


def _about_another(b: Board, ref, text) -> bool:
    """The words name another part ("U3 HOT"), or no more than a supply this
    light isn't lit from."""
    words = _tokens(text)
    if any(w in b.parts and w != ref for w in words):
        return True
    own = _lit_from(b, ref)
    said = [_supply(b.h, w) for w in words]
    return own is not None and own not in said and any(
        v in b.supplies for v in said) and not any(
        v is None and re.search(r"[A-Z]{2,}", w) for v, w in zip(said, words))


def _supply(h, name) -> float | None:
    """The volts a net or a word names (+3V3, 3.3V, -12V), else None. A bare
    number is a pin's number."""
    if not re.search(r"\dV|^[+-]\d", _last(name)):
        return None
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)V", h._norm(name))
    return float(m.group(1)) if m else None


def _lit_from(b: Board, ref) -> float | None:
    """The supply an LED shows: the one it is wired to on one side, directly
    or through a resistor, with ground on the other. None for a light that
    a pin or a transistor switches."""
    ends = set()
    for net in {p.net for p in b.pads[ref] if p.net}:
        far = {net}
        if not GROUND.match(_last(net)) and _supply(b.h, net) is None:
            far = {p.net for r, pads in b.pads.items()
                   if re.match(r"^R\d", r) and net in {q.net for q in pads}
                   for p in pads if p.net and p.net != net}
        ends |= {"GND" if GROUND.match(_last(n)) else _supply(b.h, n)
                 for n in far} or {None}
    volts = ends - {"GND"}
    return volts.pop() if len(ends) == 2 and len(volts) == 1 else None


def _other_rail_nearer(b: Board, leds, words) -> list[dict]:
    """led_legend_other_rail. `words` gives an LED's own list of words."""
    out = []
    rails = {_supply(b.h, p.net) for ps in b.pads.values() for p in ps}
    for ref in leds:
        own = _lit_from(b, ref)
        if own is None:
            continue
        mine, others = [], []
        for s, box in words(ref):
            said = {_supply(b.h, t) for t in _tokens(s.text)} - {None}
            at = (box.distance(b.copper[ref]), s.text.strip())
            if own in said:
                mine.append(at)
            elif said & rails:
                others.append(at)
        if not mine or not others:
            continue
        (d, right), (near, wrong) = min(mine), min(others)
        if d - near < b.h.LABEL_SLACK_MM:
            continue
        out.append(violation(
            SCRIPT, "warning", _at(b.copper[ref]), None, None, [ref],
            f'{ref} is lit from {own:+g} V, but "{wrong}" is printed '
            f'{near:.1f} mm from it and its own "{right}" {d:.1f} mm, so it '
            f'reads as the {wrong} light. Put "{right}" nearest it',
            SCRIPT, kind="led_legend_other_rail", ref=ref))
    return out


def check_legends(b: Board, cv, fps) -> list[dict]:
    """One finding for the board: its indicator LEDs and switches that have
    no word beside them. And one for each LED that another supply's name is
    nearer to than its own."""
    leds, keys = [], []
    for ref, part in b.parts.items():
        pads = b.pads.get(ref)
        if not pads:
            continue
        n = len({p.number for p in pads if p.number})
        if re.match(r"^(D|LED|DS)\d", ref) and _is_led(part) and 2 <= n <= 4 \
                and not re.search(r"WS28|SK68|APA10|NEOPIXEL", part.name
                                  + part.value, re.I):
            leds.append(ref)
        elif re.match(r"^(S|SW|BTN)\d", ref) and ref in fps \
                and cv.is_switch(fps[ref]):
            keys.append(ref)
    if len(leds) > MAX_LEDS:
        leds = []
    if len(keys) > MAX_LEDS:
        keys = []

    def words(ref):
        part = b.parts[ref]
        side = None if SHINES_THROUGH.search(part.name) else part.side
        return [(s, x) for s, x in b.near(b.copper[ref], b.h.LABEL_MM, side)
                if b.seen(ref, s, x) and s.ref in (None, ref)]
    out = _other_rail_nearer(b, sorted(leds, key=cv._natural), words)
    bare = []
    for ref in sorted(leds + keys, key=cv._natural):
        # a key may be marked A or +; beside an LED those are its polarity
        word = r"[A-Z0-9+<>-]" if ref in keys else r"[A-Z]{2,}|\d+V"
        light = ref in leds
        if not any(re.search(word, s.text, re.I)
                   and not _is_a_connectors(b, ref, s, x)
                   and not (light and (_is_a_pins(b, ref, s, x)
                                       or _about_another(b, ref, s.text)))
                   for s, x in words(ref)):
            bare.append(ref)
    if not bare:
        return out
    return out + [violation(
        SCRIPT, "warning", _at(b.copper[bare[0]]), None, None, bare,
        f"{', '.join(bare)}: no silk word within {b.h.LABEL_MM:g} mm says what "
        "the light shows or the button does. Print one (PWR, FAULT, RESET)",
        SCRIPT, kind="led_legend_missing", ref=bare[0])]


def check_names(b: Board, cv, off: list[dict]) -> list[dict]:
    """refdes_missing. `off` is check_silk's refdes_off_silk. A connector,
    switch or light with a word beside it is named by that word."""
    why = {d["ref"]: d["why"] for d in off}
    printed = {s.text.strip() for s in b.silks if s.kind == "text" and s.text}
    fitted, bare = 0, []
    for ref in b.parts:
        if not b.pads.get(ref) or not re.fullmatch(r"[A-Z]+\d+[A-Z]?", ref,
                                                   re.I) \
                or not _fitted(b, ref) or COPPER_ONLY & set(
                    (b.bg.footprints.get(ref) or {}).get("attrs") or ()):
            continue
        fitted += 1
        if ref not in why or ref in printed:
            continue
        if re.match(r"^(J|P|CN|CON|X|S|SW|BTN|D|LED|DS|BT)\d", ref) and any(
                re.search(r"[A-Z]{2,}|\d+V", s.text, re.I)
                for s, _x in _labels(b, ref)):
            continue
        bare.append(ref)
    if not bare or len(bare) > NAMELESS_SHARE * fitted:
        return []
    bare.sort(key=cv._natural)
    reasons = " or ".join(sorted({why[r] for r in bare}))
    return [violation(
        SCRIPT, "warning", _at(b.copper[bare[0]]), None, None, bare,
        f"{', '.join(bare)}: no reference printed ("
        f"{reasons}), on a board that prints the other "
        f"{fitted - len(bare)}. Whoever builds or mends it can't tell which "
        "part goes there. Show it beside the part",
        SCRIPT, kind="refdes_missing", ref=bare[0], why=[why[r] for r in bare])]


def _all_text(b: Board) -> str:
    """Every text drawn on the board itself, on silk, mask or outer copper."""
    out = [s.text for s, _x in b.texts]
    for node in b.h._kids(b.root, "gr_text"):
        ln = b.h._kid(node, "layer")
        if ln is not None and re.match(
                r"[FB]\.(Cu|Mask)", next(iter(b.h._strs(ln)), "")):
            out += b.h._strs(node)[:1]
    return "\n".join(out)


def check_marking(b: Board, pcb: Path) -> list[dict]:
    if len(b.pads) < 2:
        return []
    text = _all_text(b)
    title = b.h._kid(b.root, "title_block")
    names, rev = [Path(pcb).stem], ""
    if title is not None:
        for key in ("title", "rev"):
            k = b.h._kid(title, key)
            v = next(iter(b.h._strs(k)), "") if k is not None else ""
            if key == "title":
                names.append(v)
            else:
                rev = v
    flat = _squash(text)
    words = {_squash(w) for n in names for w in re.split(r"[\s_.\-/]+", n)}
    words = {w for w in words if len(w) >= 3
             and w.lower() not in STEM_NOISE and not w.isdigit()}
    whole = {_squash(n) for n in names if len(_squash(n)) >= 3}
    named = bool(BOARD_ID.search(text)) or any(w in flat for w in words | whole)
    lines = {ln.strip().upper() for ln in text.split("\n")}
    revved = bool(REVISION.search(text)) or bool(
        rev and rev.strip().upper() in lines)
    missing = [w for w, ok in (("its name", named), ("its revision", revved))
               if not ok]
    if not missing:
        return []
    return [violation(
        SCRIPT, "warning", None, None, None, [],
        f"nothing printed on the board gives {' or '.join(missing)}. Two "
        "revisions on one bench look the same. Print both on the silk "
        "(place_edit.py add_text)", SCRIPT, kind="board_marking_missing",
        missing=missing)]


# ------------------------------------------------------------ hazards

def _volts(b: Board) -> dict[str, float]:
    out = {}
    for e in b.cons.get("voltages") or []:
        if isinstance(e, dict) and e.get("net"):
            vs = [abs(v) for v in (e.get("voltage"), e.get("max"))
                  if isinstance(v, (int, float))]
            if vs:
                out[e["net"]] = max(vs)
    return out


def _is_hazard(text) -> bool:
    return bool(HAZARD.search(text or "")) or any(
        float(m) >= HAZARD_V for m in VOLTS.findall(text or ""))


def _net_volts(b: Board, net, volts) -> float:
    if net in volts:
        return volts[net]
    m = re.fullmatch(r"-?(\d+(?:\.\d+)?)V", b.h._norm(net)) if net else None
    return float(m.group(1)) if m else 0.0


def _sheets(pcb: Path) -> list[str]:
    return [p.read_text(encoding="utf-8", errors="replace")
            for p in sorted(Path(pcb).parent.glob("*.kicad_sch"))]


def check_hazard(b: Board, pcb: Path) -> list[dict]:
    volts = _volts(b)
    listed = [r for r in b.silk.get("hazard_refs") or [] if isinstance(r, str)]
    need = {}
    for ref, pads in b.pads.items():
        part = b.parts.get(ref)
        if part is None:
            continue
        v, net = max(((_net_volts(b, p.net, volts), p.net or "") for p in pads),
                     default=(0.0, ""))
        point = re.match(r"^TP\d", ref) or re.match(r"TEST_?POINT", part.name,
                                                    re.I)
        if ref in listed or (point and v >= HAZARD_V):
            need[ref] = (v, net)
    out = []
    high = {p.net: _net_volts(b, p.net, volts) for ps in b.pads.values()
            for p in ps if p.net}
    top = max(high, key=lambda n: high[n], default=None)
    if top and high[top] >= HAZARD_V and not any(
            _is_hazard(s.text) for s, _x in b.texts) and not any(
                HAZARD_FP.search(p.name) for p in b.parts.values()):
        out.append(violation(
            SCRIPT, "warning", None, None, top, [],
            f"{top} is at {high[top]:g} V and nothing printed on the board "
            "warns of it. Print the volts, or HV, on both sides", SCRIPT,
            kind="hazard_marking_missing", form="board", volts=high[top],
            missing=["silk"]))
    signs = [b.copper[r] for r, p in b.parts.items()
             if HAZARD_FP.search(p.name) and r in b.copper]
    sheets = _sheets(pcb) if listed else []
    for ref, (v, net) in sorted(need.items()):
        g, part = b.copper[ref], b.parts[ref]
        missing = []
        if not any(_is_hazard(s.text) for s, x in b.near(g, HAZARD_MM, part.side)
                   if b.seen(ref, s, x)) and not any(
                       g.distance(z) <= HAZARD_MM for z in signs):
            missing.append("silk")
        if ref in listed and sheets:
            mine = [t for t in sheets
                    if re.search(r'"Reference"\s+"%s"' % re.escape(ref), t)]
            if mine and not any(_is_hazard(w) for t in mine for w in re.findall(
                    r'\(text(?:_box)?\s+"((?:[^"\\]|\\.)*)"', t)):
                missing.append("schematic")
        if not missing:
            continue
        at = f"{net} at {v:g} V" if v else "a net the board calls hazardous"
        where = {"silk": f"within {HAZARD_MM:g} mm on the silk",
                 "schematic": "on its schematic sheet"}
        out.append(violation(
            SCRIPT, "error" if ref in listed or v > SHOCK_V else "warning",
            _at(g), f"{part.side}.SilkS", net or None, [ref],
            f"{ref} has bare metal on {at}, and no warning is printed "
            f"{' or '.join(where[m] for m in missing)}. Print the volts or HV "
            "beside it", SCRIPT, kind="hazard_marking_missing", ref=ref,
            volts=v, form="ref", missing=missing))
    return out


def unknown_refs(b: Board) -> list[str]:
    """Refs constraints.json `silk` names that the board doesn't have."""
    refs = [r for r in b.silk.get("hazard_refs") or [] if isinstance(r, str)]
    return sorted({r for r in refs if r not in b.parts})


# ------------------------------------------------------------ all of them

def findings(h, cv, pcb: Path, bg, root, silks, cons, rows, parts_dir,
             before: list[dict], polarity: dict) -> tuple[list[dict], dict]:
    """(violations, the pin_labels fact). `h` is check_silk and `cv` is
    cpl_verify, both handed in by the caller. `before` is what check_silk's
    older rules found: a part they named is not named twice."""
    b = Board(h, bg, root, silks, cons, rows, parts_dir)
    fps = cv.tree_footprints(root)

    def had(kind):
        return {r for v in before if v.get("kind") == kind
                for r in v.get("refs") or []}
    out, fact = check_connectors(b, had("pin_labels_missing"))
    signs = check_supply_signs(b, cv, fps)
    out += check_power_marks(
        b, cv, fps, had("pin_labels_missing") | {v["ref"] for v in signs}
        | {v["ref"] for v in out if v["kind"] == "pin_labels_missing"})
    out += check_cue_under_neighbour(
        b, cv, fps, {v["ref"] for v in out if v["kind"] == "pin1_cue_hidden"})
    out += check_refdes_over(b, had("silk_misattributed"))
    out += check_polarity_text(b, cv, fps)
    out += signs
    out += check_conflict(b, cv, fps)
    out += check_pin1_end(b, cv)
    unread = check_unverified(b, cv, polarity)
    out += unread
    out += check_mark_missing(b, cv, fps, {r for v in unread for r in v["refs"]})
    out += check_required(b)
    out += check_legends(b, cv, fps)
    out += check_names(b, cv, h.refdes_off_silk(root))
    out += check_marking(b, pcb)
    out += check_hazard(b, pcb)
    bad, printed = print_values.findings(b)
    out += bad
    if printed:
        fact["printed_ratings"] = printed
    bad, said = builder_words.findings(b)
    out += bad
    if said:
        fact["builder_words"] = said
    gone = unknown_refs(b)
    if gone:
        fact["hazard_refs_not_on_board"] = gone
    return out, fact

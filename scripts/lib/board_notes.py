"""board_notes.py - words on the board that disagree with the board's own file.

A note on a drawing layer tells the maker, or whoever drills the case, what the
board is. KiCad never compares it with the file, and the order follows the file.
Five findings, from every text drawn on the BOARD file:

- `note_stack_differs`: a note gives a thickness, a copper weight, a finish, a
  laminate or a number of layers that the file doesn't have. brief_fab reads the
  words, as it does for a brief. A phrase counts only when everything in it is
  understood ("2 OZ COPPER BOTH SIDES" does, "Flex copper 0.5 oz on L2" doesn't).
- `note_holes_differ`: a note gives a distance between screw holes, or a hole
  size, that no hole on the board has.
- `note_lines_differ`: a note asks for lines of a width that the tracks it is
  about don't have, or for ohms that such a line can't have on this stack. The
  ohms are held to the widest range the stack allows: the lowest with ground
  beside the line at SIDE_GROUND_MM and the nearest copper as its plane, the
  highest with nothing beside it and the farthest copper as its plane. A note
  for pairs is held to its width only.
- `printed_revision_differs`: the revision printed on the board isn't the one in
  the title block (the schematic's, when the board's has none), or isn't the
  letter of the part number in the file's name ("PCB-0008-B"). Only "4", "1.2"
  and "B" are compared, a letter never with a figure; a date or a tag is left alone. When another text gives
  the right revision, a wrong one counts only if it is the same text otherwise
  ("REV B DRIVE SITS HERE" on a jig of revision A is about something else).
- `vcut_round_corner` (vcut_lines.py): the notes ask for V-cuts along two sides
  that meet in a rounded corner, which a straight cut leaves square.

All are warnings: either side may be the right one. Not seen: a note in a
footprint, a dimension whose number was typed over, a drawing outside the board
file, and words in other languages than English.

dfm_check.py runs it as the `board_notes` family. Millimetres, board frame.
"""
from __future__ import annotations

import math
import re
from itertools import combinations
from pathlib import Path

import shapely

import brief_fab
import checklib
import fabmaterial
import impedance
import vcut_lines

CHECK = "dfm"
SOURCE = "check.dfm"
KINDS = ("note_stack_differs", "note_holes_differ", "note_lines_differ",
         "printed_revision_differs", vcut_lines.KIND)
HOLE_MIN_MM = 2.0       # the smallest hole taken for a screw hole
SPAN_MIN_MM = 5.0       # "4 x 3.2" is a count and a size, not a distance
PLACE_TOL_MM = 0.1
WIDTH_TOL = 0.05
OHM_TOL = 0.10          # when the note gives none
LINE_MAX_MM = 3.0       # "LINE 50mm" is a length, unless the note says width
SIDE_GROUND_MM = 0.1    # the nearest a fab puts ground beside a line

_TEXT = re.compile(r'\((?:gr_text|gr_text_box)\s+(?:locked\s+)?'
                   r'(?:"((?:[^"\\]|\\.)*)"|([^\s()"]+))')
_PLACE = re.compile(r"\((?:at|start)\s+(-?[\d.]+)\s+(-?[\d.]+)")
_LAYER = re.compile(r'\(layer\s+"?([^\s")]+)')     # KiCad 5 writes no quotes
_PRINTED = re.compile(r"[FB]\.(?:SilkS|Silkscreen|Cu|Mask)$")
_N = r"(\d+(?:\.\d+)?)"
_UNIT = r"(mm|mils?|inch(?:es)?|in\b|\")"
_SCALE = {"mm": 1.0, "mil": 0.0254, "mils": 0.0254}
_LIMIT = re.compile(r"\b(?:min(?:imum)?|max(?:imum)?|at (?:least|most)|under|over|"
                    r"less|more|up to|keep)\b|[<>\u2264\u2265]", re.I)

# ---- stack
_THICK = re.compile(rf"(?<![\w.]){_N}\s*mm\b", re.I)
_LAYERS = re.compile(r"(?<![\w.-])(\d{1,2})[\s-]*layers?\b", re.I)
_PART_OF = re.compile(r"\b(?:core|prepreg|copper|cu|foil|laminate|mask|inner|"
                      r"stiffener)\b", re.I)
_CELL = re.compile(r"\s*(?:[;|\n]|,(?!\d)|(?<!min)(?<!max)\.(?=\s|$)|(?<!\d)/|/(?!\d)|\s[-\u2013]\s)\s*")

# ---- holes
_HOLES = re.compile(r"\b(?:holes?|screws?|mounting|standoffs?)\b", re.I)
_APART = re.compile(r"\b(?:cent(?:er|re)s?|cent(?:er|re)[\s-]to[\s-]cent(?:er|re)|"
                    r"c[/-]c|apart|spacing|spaced|pitch|pattern|distance)\b", re.I)
_BY = re.compile(rf"(?<![\w.]){_N}\s*{_UNIT}?\s*[x\u00d7*]\s*{_N}\s*{_UNIT}?(?![\w.])",
                 re.I)
_ONE = re.compile(rf"(?<![\w.]){_N}\s*{_UNIT}", re.I)
# what follows a figure that isn't a hole's size: "HOLES 10 um" is the copper in
# them, "HOLES 4 PLACES" their number, "HOLES 90 deg" a countersink
_NOT_MM = (r"\s*(?:[u\u00b5\u03bc]m?\b|microns?\b|[nc]m\b|oz\b|deg(?:rees?)?\b|[\u00b0%]|"
           r"(?:places?|plcs?|pcs?|pieces?|off|of|total)\b|[AVWN]m?\b)")
_SIZE = re.compile(
    rf"(?:\bholes?|\bdrill(?:ed)?|\bdia(?:meter)?\.?|[\u00d8\u00f8\u2300])\s*"
    rf"(?:of|dia(?:meter)?\.?|[=:\u00d8\u00f8\u2300-]|\s)*{_N}(?![\d.]|{_NOT_MM})\s*{_UNIT}?"
    rf"|(?<![\w.]){_N}\s*{_UNIT}\s+(?:(?:clearance|mounting|screw|plated|unplated|"
    r"npth|pth|drilled|dia(?:meter)?\.?|round|through|thru)\s+){0,2}holes?\b", re.I)

# ---- lines
_LINE = r"(?:lines?|tracks?|traces?|microstrips?|striplines?|routes?)"
_WIDE = re.compile(
    rf"(?<![\w.]){_N}\s*(mm|mils?)\s*(?:wide\s+|width\s+)?{_LINE}\b"
    rf"|\b{_LINE}\s*(?:width|wide|are|is|of|with|[=:-]|\s)*{_N}\s*(mm|mils?)\b", re.I)
_OHM = re.compile(rf"(?<![\w.]){_N}\s*[- ]?(?:ohms?\b|\u03a9|\u2126)"
                  r"(?:\s*(?:\+\s*/?\s*-|\u00b1)\s*(\d+(?:\.\d+)?)\s*(%|ohms?\b|\u03a9|\u2126))?",
                  re.I)
_ABOUT_LINES = re.compile(rf"\b{_LINE}\b|\bimpedance\b", re.I)
_PAIR = re.compile(r"\bdiff|\bpairs?\b|\bZdiff", re.I)
_COMMON = {"and", "or", "to", "for", "in", "on", "all", "the", "of", "line", "lines",
           "track", "tracks", "trace", "traces", "ohm", "ohms", "mm", "mil", "wide",
           "width", "impedance", "net", "nets", "top", "bottom"}

# ---- revision
_REV = re.compile(r"(?<![A-Z])(?:REV(?:ISION)?|VER(?:SION)?)[ .:_-]{0,2}"
                  r"(\d+(?:\.\d+)*[A-Z]?|[A-Z]\d?)(?![A-Z0-9])", re.I)
_V = re.compile(r"(?<![A-Z0-9.])(?:V(\d+(?:\.\d+)*)|R(\d+(?:\.\d+)+))$", re.I)
_TITLE_REV = re.compile(r"(?:REV(?:ISION)?|VER(?:SION)?|V|R)?[ .:_-]*"
                        r"(\d{1,3}(?:\.\d+)*[A-Z]?|[A-Z]\d?)", re.I)
_PART_NO = re.compile(r"PCB-?\d{3,}-([A-Z])(?![A-Z0-9])", re.I)


def texts_of(pcb) -> list[tuple[str, tuple, str]]:
    """[(text, (x, y), layer)] of every text drawn on the board itself."""
    raw = Path(pcb).read_text(encoding="utf-8", errors="replace")
    out = []
    for m in _TEXT.finditer(raw):
        at = _PLACE.search(raw, m.end(), m.end() + 1000)
        layer = _LAYER.search(raw, m.end(), m.end() + 1000)
        if at and layer:
            text = m[1] if m[1] is not None else m[2]
            out.append((text.replace("\\n", "\n").replace('\\"', '"'),
                        (float(at[1]), float(at[2])), layer[1]))
    return out


def _mm(n: str, unit: str | None) -> float:
    u = (unit or "mm").lower()
    return float(n) * _SCALE.get(u, 25.4)


def _slack(n: str, unit: str | None) -> float:
    """What the note rounds away, and at least PLACE_TOL_MM."""
    places = len(n.partition(".")[2])
    return max(PLACE_TOL_MM, 0.5 * _mm("1", unit) * 10 ** -places) + 1e-6


def _short(text: str) -> str:
    one = " ".join(text.split())
    return f'"{one[:90]}{"..." if len(one) > 90 else ""}"'


# ------------------------------------------------------------------ stack

def stack_gaps(text: str, have: dict | None, thick: list, layers: int) -> list[str]:
    """What one note says of the stack that the file doesn't, in words.
    `have` is brief_fab.on_board's, `thick` the file's thicknesses."""
    cells = [c for c in _CELL.split(brief_fab.trim(text)) if c and brief_fab.whole(c)
             and not _LIMIT.search(c)]
    said: dict[str, list] = {}
    for c in cells:
        for kind, v, clear in brief_fab.values(c, "", c):
            if clear:
                said.setdefault(kind, []).append(v)
    # a bare "1.6 mm" is a thickness only beside other words on the stack
    sure = bool(said) or any(re.search(r"thick", c, re.I) or _LAYERS.search(c)
                             for c in cells)
    mms = [float(m[1]) for c in cells if sure and not _PART_OF.search(c)
           for m in _THICK.finditer(c)]
    counts = [int(m[1]) for c in cells for m in _LAYERS.finditer(c)]
    out = []
    if mms and thick and not any(
            fabmaterial.thickness_gap(a, b) <= fabmaterial.THICKNESS_TOLERANCE
            for a in mms for b in thick):
        out.append(f"{' or '.join(f'{m:g}' for m in mms)} mm thick, and the file "
                   f"says {thick[0]:g} mm")
    if counts and layers not in counts:
        out.append(f"{' or '.join(map(str, counts))} layers, and the file has "
                   f"{layers}")
    for kind, want in said.items():
        if not have or not have.get(kind) or brief_fab.fits(kind, have[kind], want):
            continue
        out.append(" or ".join(dict.fromkeys(brief_fab.say(kind, v) for v in want))
                   + ", and the file says "
                   + brief_fab.say_board(kind, have[kind], have["raw"]))
    return out


# ------------------------------------------------------------------ holes

def holes_of(bg) -> list[tuple[float, float, float, str]]:
    """[(x, y, diameter, ref)] of the round holes a screw could go in."""
    out = {}
    for p in [*bg.pads_of(), *bg.npth]:
        if p.drill and p.drill[0] == p.drill[1] >= HOLE_MIN_MM:
            out[round(p.center[0], 3), round(p.center[1], 3)] = (p.drill[0], p.ref)
    for f in bg.edge_faces[1:]:
        r = shapely.minimum_bounding_radius(f)
        if 2 * r >= HOLE_MIN_MM and f.area > 0.97 * math.pi * r * r:
            c = f.centroid
            out.setdefault((round(c.x, 3), round(c.y, 3)), (round(2 * r, 2), ""))
    return [(x, y, d, ref) for (x, y), (d, ref) in out.items()]


def _spans(hs: list, a: float, b: float | None, ta: float, tb: float) -> bool:
    """Whether two holes are `a` apart, or three make the corner of an a x b
    rectangle, or two lie across one that is straight on the board."""
    near = {"a": {}, "b": {}}
    for p, q in combinations(hs, 2):
        v = (q[0] - p[0], q[1] - p[1])
        d = math.hypot(*v)
        if b is None:
            if abs(d - a) <= ta:
                return True
            continue
        x, y = map(abs, v)
        if abs(x - a) <= ta and abs(y - b) <= tb or \
                abs(y - a) <= ta and abs(x - b) <= tb:
            return True
        for key, want, tol in (("a", a, ta), ("b", b, tb)):
            if abs(d - want) <= tol:
                near[key].setdefault(p, []).append(v)
                near[key].setdefault(q, []).append((-v[0], -v[1]))
    return any(abs(v[0] * w[0] + v[1] * w[1]) < 0.01 * a * b
               for p, vs in near["a"].items() for v in vs
               for w in near["b"].get(p, []))


def _hole_sets(hs: list) -> list[list]:
    """The holes of one size, those on parts called H or MH first."""
    by: dict = {}
    for h in hs:
        by.setdefault(round(h[2], 2), []).append(h)
    sets = [s for s in by.values() if 2 <= len(s) <= 12]
    return sorted(sets, key=lambda s: (-sum(
        bool(re.match(r"M?H\d|MK", h[3])) for h in s), -s[0][2]))


def hole_gaps(text: str, hs: list) -> tuple[list[str], list[str], bool]:
    """(what one note says of the holes that no hole has, the holes it is held
    to, whether it spoke of holes but couldn't be judged)."""
    if not _HOLES.search(text) or _LIMIT.search(text):
        return [], [], False
    out, refs, sets = [], [], _hole_sets(hs)
    apart = bool(_APART.search(text))
    pairs = [m for m in _BY.finditer(text) if apart and min(
        _mm(m[1], m[2] or m[4]), _mm(m[3], m[4] or m[2])) >= SPAN_MIN_MM]
    # "4 x 3.2 mm" is four holes of 3.2 mm
    rest = _BY.sub(lambda m: f" {m[3]} {m[4] or ''} " if m[1].isdigit()
                   and not m[2] and _mm(m[3], m[4]) < SPAN_MIN_MM else " ", text)
    sizes = [(m[1] or m[3], m[2] or m[4]) for m in _SIZE.finditer(rest)
             if not _APART.match(rest[m.end():].lstrip())]
    # a screw hole: 2 to 12 mm
    sizes = [(n, u) for n, u in sizes if HOLE_MIN_MM <= _mm(n, u) <= 12]
    singles = [] if pairs or not apart else [
        m for m in _ONE.finditer(rest) if _mm(m[1], m[2]) >= SPAN_MIN_MM
        and (m[1], m[2]) not in sizes]
    if (pairs or singles) and not sets:
        return [], [], True
    for m in pairs:
        ua, ub = m[2] or m[4], m[4] or m[2]
        a, b = _mm(m[1], ua), _mm(m[3], ub)
        if _spans(hs, a, b, _slack(m[1], ua), _slack(m[3], ub)):
            continue
        s = sets[0]
        w, h = (max(p[i] for p in s) - min(p[i] for p in s) for i in (0, 1))
        refs = sorted({p[3] for p in s if p[3]})
        out.append(f"{a:g} x {b:g} mm between holes, and the {len(s)} holes of "
                   f"{s[0][2]:g} mm are {w:.2f} x {h:.2f} mm apart")
    if singles and not any(_spans(hs, _mm(m[1], m[2]), None, _slack(m[1], m[2]), 0)
                           for m in singles):
        s = sets[0]
        ds = sorted({round(math.dist(p[:2], q[:2]), 2) for p, q in combinations(s, 2)})
        refs = sorted({p[3] for p in s if p[3]})
        out.append(" or ".join(f"{_mm(m[1], m[2]):g}" for m in singles)
                   + f" mm between holes, and the {len(s)} holes of {s[0][2]:g} mm are "
                   + ", ".join(f"{d:g}" for d in ds[:4]) + " mm apart")
    if sizes and hs and not any(abs(h[2] - _mm(n, u)) <= _slack(n, u)
                                for h in hs for n, u in sizes):
        have = sorted({h[2] for h in hs})
        out.append(" or ".join(f"{_mm(n, u):g}" for n, u in sizes)
                   + " mm holes, and the board's are "
                   + ", ".join(f"{d:g}" for d in have[:5]) + " mm")
    return out, refs, False


# ------------------------------------------------------------------ lines

def z_range(st, w: float) -> tuple[float, float] | None:
    """The lowest and highest ohms a line w mm wide can have on an outer layer
    of this stack. None with one copper layer or no solver."""
    if len(st.copper_layers) < 2 or not impedance.SOLVER_OK:
        return None
    lo, hi = math.inf, 0.0
    for top, near, far in ((st.copper_layers[0], st.copper_layers[1],
                            st.copper_layers[-1]),
                           (st.copper_layers[-1], st.copper_layers[-2],
                            st.copper_layers[0])):
        t = st.copper_thickness.get(top) or 0.035
        lo = min(lo, impedance.field_cpwg(
            w, SIDE_GROUND_MM, st.height_between(top, near), t,
            st.epsilon_between(top, near), mask=impedance.JLC_MASK)["z0"])
        hi = max(hi, impedance.field_microstrip(
            w, st.height_between(top, far), t, st.epsilon_between(top, far))["z0"])
    return lo, hi


def nets_named(text: str, nets) -> list[str]:
    """The nets a note names by the last part of their name."""
    words = {w.upper() for w in re.findall(r"[A-Z0-9_+~/-]+", text, re.I)
             if w.lower() not in _COMMON and len(w) > 1
             and re.search(r"[A-Z]", w, re.I)}
    return sorted(n for n in nets if n and n.rsplit("/", 1)[-1].upper() in words)


def line_gaps(text: str, bg) -> tuple[list[str], list[str], bool]:
    """(what one note says of the tracks that isn't so, the nets it names,
    whether it asks for ohms and couldn't be judged)."""
    if not _ABOUT_LINES.search(text) or _LIMIT.search(text):
        return [], [], False
    widths = [_mm(m[1] or m[3], m[2] or m[4]) for m in _WIDE.finditer(text)]
    if not re.search(r"\bwid(?:e|th)\b", text, re.I):
        widths = [w for w in widths if w <= LINE_MAX_MM]
    ohms = [(float(m[1]), (float(m[2]) / (100 if m[3] == "%" else float(m[1])))
             if m[2] else OHM_TOL) for m in _OHM.finditer(text) if float(m[1]) >= 10]
    nets = nets_named(text, bg.nets)
    if not widths and not (ohms and nets):
        return [], nets, bool(ohms)
    out = []
    laid = {n: sorted({round(t.width, 3) for t in bg.tracks_of(net=n)}) for n in nets}
    laid = {n: w for n, w in laid.items() if w}
    def same(a, b):
        return abs(a - b) <= max(WIDTH_TOL * b, 0.005)
    asked = " or ".join(f"{w:g}" for w in widths)
    if widths and laid:
        off = {n: ws for n, ws in laid.items()
               if not any(same(a, b) for a in ws for b in widths)}
        if off:
            out.append(f"{asked} mm lines, and the tracks are "
                       + ", ".join(f"{'/'.join(f'{w:g}' for w in ws[:4])} mm on {n}"
                                   for n, ws in off.items()))
    elif widths:
        every = sorted({round(t.width, 3) for t in bg.tracks_of()})
        if every and not any(same(a, b) for a in every for b in widths):
            out.append(f"{asked} mm lines, and the board has no track of that width")
    if ohms and not _PAIR.search(text) and not any(z > 75 for z, _ in ohms):
        for w in widths or sorted({max(ws) for ws in laid.values()}):
            r = z_range(bg.stackup, w)
            if r and not any(r[0] <= z * (1 + tol) and r[1] >= z * (1 - tol)
                             for z, tol in ohms):
                out.append(f"{' or '.join(f'{z:g}' for z, _ in ohms)} ohm, and a "
                           f"{w:g} mm line on this stack has {r[0]:.0f} ohm "
                           f"with ground {SIDE_GROUND_MM:g} mm beside it and up to "
                           f"{r[1]:.0f} ohm without")
    return out, nets, False


# --------------------------------------------------------------- revision

def _plain_rev(rev: str) -> str:
    return re.sub(r"(?:\.0)+$", "", rev.strip().lower())


def title_rev(path) -> str:
    """The title block's revision, "" when there is none."""
    p = Path(path)
    if not p.is_file():
        return ""
    with p.open(encoding="utf-8", errors="replace") as f:
        head = f.read(20000)
    m = re.search(r'\(title_block\b.*?\(rev\s+"([^"]*)"\)', head, re.S)
    return m[1] if m else ""


def revisions(text: str) -> list[tuple[str, str]]:
    """[(revision, the text without it)] printed in one text."""
    found = list(_REV.finditer(text)) or [
        m for ln in [text.strip()] for m in _V.finditer(ln)]
    flat = text.strip()
    return [(next(g for g in m.groups() if g),
             re.sub(r"\W+", " ", flat.replace(m[0], "")).strip().upper())
            for m in found]


def revision_gaps(texts: list, want: str) -> list[tuple]:
    """[(printed, text, (x, y), layer)] of the printed revisions that aren't
    `want`. Empty when `want` isn't a plain figure or letter. A letter isn't held
    to a figure: a board printed "REV A" under a title block that says 1 is at its
    first revision in both."""
    m = _TITLE_REV.fullmatch(want.strip())
    if not m:
        return []
    want = _plain_rev(m[1])
    seen = [(rev, rest, text, at, layer) for text, at, layer in texts
            if _PRINTED.search(layer) and "${" not in text
            for rev, rest in revisions(text) if rev[0].isdigit() == want[0].isdigit()]
    right = {rest for rev, rest, *_ in seen if _plain_rev(rev) == want}
    return [(rev, text, at, layer) for rev, rest, text, at, layer in seen
            if _plain_rev(rev) != want and (not right or rest in right)]


# ------------------------------------------------------------------ all

def check(bg, pcb=None) -> tuple[list[dict], dict]:
    """-> (violations, {"not_judged": [...]})."""
    pcb = Path(pcb or bg.path)
    texts, vios, left = texts_of(pcb), [], []
    have = brief_fab.on_board(pcb)
    thick = [t for t in (fabmaterial.board_general_mm(pcb),
                         fabmaterial.board_stack_sum_mm(pcb) if have else None) if t]
    hs = holes_of(bg)

    def add(kind, text, at, layer, gaps, ask, net=None, refs=(), **extras):
        vios.append(checklib.violation(
            CHECK, "warning", at, layer, net, list(refs),
            f"the note {_short(text)} says {'; it says '.join(gaps)}. {ask}",
            SOURCE, kind=kind, **extras))

    done = set()
    for text, at, layer in texts:
        if (text, layer) in done:
            continue
        done.add((text, layer))
        if gaps := stack_gaps(text, have, thick, len(bg.copper_layers)):
            add("note_stack_differs", text, at, layer, gaps,
                "The order follows the file, so one of the two is wrong: fix it "
                "before the fab asks")
        gaps, refs, unread = hole_gaps(text, hs)
        if gaps:
            add("note_holes_differ", text, at, layer, gaps,
                "A case drilled from the note won't fit. Correct the note, or "
                "move the holes", refs=refs)
        if unread:
            left.append(f"the note {_short(text)}: no set of screw holes to hold "
                        "it to")
        gaps, nets, unread = line_gaps(text, bg)
        if gaps:
            add("note_lines_differ", text, at, layer, gaps,
                "The fab can't meet it as drawn. Correct the note, the tracks or "
                "the stack", net=nets[0] if len(nets) == 1 else None, nets=nets)
        if unread:
            left.append(f"the note {_short(text)}: asks for ohms and names no net "
                        "or width")

    own = title_rev(pcb)
    sides = [(own, "the title block")] if own else [
        (title_rev(pcb.with_suffix(".kicad_sch")), "the schematic's title block")]
    if m := _PART_NO.search(pcb.stem):
        sides.append((m[1], f"the part number in the file's name ({m[0]})"))
    told = set()
    for want, where in sides:
        off: dict = {}
        for rev, text, at, layer in revision_gaps(texts, want):
            if (text, at) not in told:
                told.add((text, at))
                off.setdefault(rev, []).append((text, at, layer))
        for rev, prints in off.items():
            text, at, layer = prints[0]
            more = f" (and {len(prints) - 1} more like it)" if prints[1:] else ""
            vios.append(checklib.violation(
                CHECK, "warning", at, layer, None, [],
                f"{_short(text)} on {layer}{more} gives revision {rev}, and {where} "
                f"gives {want}. Whoever repairs the board takes the wrong drawing. "
                "Print the right one, or write ${REVISION} so that it follows the "
                "title block", SOURCE, kind="printed_revision_differs", printed=rev,
                expected=want, places=[list(p[1]) for p in prints]))
    vios += vcut_lines.check(bg.outline, texts, pcb, CHECK, SOURCE)
    return vios, {"not_judged": left}

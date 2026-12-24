#!/usr/bin/env python
"""check_brief.py - the finished board against its own brief and its own notes
(P8 verify; hive-pcb-flow #1706).

The hit: a controller whose brief asked for four corner holes and four
thermocouple converters reached release with two holes 16-21 mm in from their
corners and three converters, every gate green. constraints.json never held
either number, so no check read it. Its design notes also said 20 connections
were still open (there were none) and gave the trip point as both 1290 C and
1250 C.

This check reads the words themselves: requirements.md sections 1, 2 and 5
and the design notes, against the .kicad_pcb.

Only a plain demand can fail a board ("4 x M3 corner holes", "four MAX31856",
"Outline 90 x 60 mm"). The same number in any other sentence, one that denies,
hedges, counts spares or talks of the enclosure, goes to `not_judged` when the
board doesn't match it. So does every HARD, must, shall or required line of
every section, with what was judged in it: a script that read one number in a
line has not read the line. The verify reviewer reads those against the board.

Findings:

  brief_hole_missing (error, one per corner, or one for the count) "4 x M3
                     corner holes" or "mounting holes at the corners", and a
                     corner of the outline has no mounting hole in reach. In
                     reach is the edge distance the brief gives for the holes
                     plus CORNER_TOL_MM, else CORNER_FRAC of the side, held
                     between CORNER_MIN_MM and CORNER_MM, on both axes.
                     Without "corner" only the number of holes is judged.
  brief_part_count   (error) fewer on the board than the brief asks for: a
                     named part ("four MAX31856"), or a channel or connector
                     of reference/brief_counts.yaml ("4 type-K inputs"). A
                     part marked DNP is not on the board.
  brief_fact_off     (error) the outline or the number of copper layers is
                     none of those section 5 allows, or is over its cap.
  notes_count_off    (error) the notes say, as the board's present state, how
                     many parts are on the bottom side, or that connections
                     are still open, and the board says otherwise. Connections
                     are judged only against a board with every net joined.
  notes_two_values   (warning) one notes file gives two temperatures under
                     TRIP_NEAR apart for a trip point, cutout or limit. Two
                     further apart are two different trips.

More than the brief asks for passes. Counts and holes are read in sections 1, 2
and 5, or in the whole file when it has none of them.

Requirements are <workspace>/requirements.md, or --requirements. Notes are the
markdown files named design, notes, handoff or readme in the workspace root and
docs/, and *design-notes*.md one or two folders above a workspace that is the
only one there. A log or LEARNINGS.md tells what was, so it is not read.

CLI: --pcb board.kicad_pcb [--requirements F] [--notes F ...]
     [--out report.json]   exit 0 pass / 1 violations / 2 error (SPEC 6).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml
from shapely.geometry import Point

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import check_mounting  # noqa: E402
import checklib  # noqa: E402
import doctext  # noqa: E402
import geom  # noqa: E402
import reqtrace  # noqa: E402

SCRIPT = "check_brief"
SOURCE = SCRIPT
COUNTS = HERE.parent / "reference" / "brief_counts.yaml"

CORNER_MM = 10.0        # a "corner" hole's centre is at most this from each edge
CORNER_MIN_MM = 6.0     # and on a small board at least this is allowed
CORNER_FRAC = 0.2       # in between, this much of the side
CORNER_TOL_MM = 1.0     # over an edge distance the brief gives
CORNER_GONE_MM = 3.0    # the outline this far from its box's corner: cut away
RECT_FILL = 0.9         # an outline this full of its box has four corners
TEMP_TOL = 0.003        # 1298 C is 1300 C
TRIP_NEAR = 0.10        # further apart, two temperatures are two trips

_NUMS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
         "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12}
_N = (r"(?<![\w.,/+-])(?P<n>\d{1,3}|(?i:" + "|".join(_NUMS) + r"))"
      r"\s*(?:[x\u00d7]\s*|(?:pcs|off)\s+)?")
_HARD = re.compile(r"\bHARD\b|\bHard\s*:|\bhard\s+(?:limit|cap|constraint|"
                   r"requirement)|(?i:\b(?:must|shall|required?|mandatory)\b)")
# a sentence that asks for nothing firm on this board
_SOFT = re.compile(
    r"\b(?:optional(?:ly)?|nice\s+to\s+have|DNP|not|no|never|without|don't"
    r"|neither|nor|unpopulated|future|later\s+(?:rev\w*|version)|next\s+rev\w*"
    r"|up\s+to|at\s+most|max(?:imum)?|between|or\s+(?:fewer|more\s+likely)"
    r"|could|might|may|if|instead|rather\s+than|either|option\s+\w|alternative\w*"
    r"|external|had|old|previous|off-board|per\s+(?:channel|board|unit)|order|buy|spares?|stock"
    r"|panels?|in\s+total|boards)\b", re.I)
# "3 to 4", "3 or 4", "3-4", "Rev 5": the number is no plain count
_NO_COUNT = re.compile(r"(?:\b(?:to|or|than|rev(?:ision)?|version|type|step|item"
                                          r"|phase|section|figure|table)|\d\s*[-\u2013\u2014]"
                       r"|[~<>\u2264\u2265])\s*$", re.I)
# "the kiln has 4 ...": something that is not this board
_OTHER_OWNER = re.compile(
    r"\b(?:the|a|an|its|each|every)\s+(?!(?:board|pcb|module|device|unit|"
    r"controller|design|circuit)\b)[\w-]+\s+(?:has|have|holds|carries|comes|"
    r"needs|uses|contains)\b", re.I)
# "16 thermocouple connector pins", "4 thermocouple probes are supplied"
_OTHER_NOUN = re.compile(r"[\s-]*(?:\w+\s+)?(?:pins?|wires?|cables?|probes?|"
                         r"leads?|samples?|spares?|screws?)\b", re.I)
# said of the counted things in a later clause
_LEFT_OFF = re.compile(r"\b(?:spare|unpopulated|DNP|not\s+fitted|in\s+parallel)\b",
                       re.I)

# anywhere in the sentence: a wish or the agent's own guess, not a demand
_WISH = re.compile(r"\b(?:ASSUMED|RELAXABLE|SOFT|soft(?!-)|preference|optional"
                   r"|acceptable|about|roughly|approx\w*|target(?:s|ed)?"
                   r"|as\s+small\s+as|no\s+HARD)\b")


def number(word: str) -> int:
    return _NUMS.get(word.lower()) or int(word)


def clause_after(text: str) -> str:
    return re.split(r"[,;:()|]", text)[0]


def plain(said: str, m: re.Match) -> bool:
    """Whether the number match `m` of a sentence is a plain demand."""
    before = said[:m.start()]
    return not (_WISH.search(said) or _SOFT.search(before)
                or _SOFT.search(m[0]) or _NO_COUNT.search(before)
                or _OTHER_OWNER.search(before)
                or _SOFT.search(clause_after(said[m.end():]))
                or _LEFT_OFF.search(said, m.end())
                or _OTHER_NOUN.match(said, m.end()))


def _lines(body: str, first: int):
    for line_at, piece in doctext.sentences(body):
        lead = len(piece) - len(piece.lstrip())
        yield first + line_at(lead), " ".join(piece.split())


def demands(text: str) -> tuple[list[tuple[int, str]], bool]:
    """(line, sentence) of requirements sections 1, 2 and 5, and whether the
    file has any of them; without, every sentence."""
    out, any_ = [], False
    for n in (1, 2, 5):
        body, first = reqtrace.section(text, n)
        any_ |= bool(first)
        out += _lines(body, first)
    return (out if any_ else list(_lines(text, 0))), any_


def hard_lines(text: str) -> list[tuple[int, str]]:
    """Every HARD, must, shall or required sentence of the file. A bare "HARD."
    brings the sentence before it, and "HARD limits:" the list under it."""
    out, last, raw = {}, None, text.splitlines()
    for line, said in _lines(text, 0):
        if _HARD.search(said):
            if last and len(re.findall(r"\w+", said)) < 2:
                out[last[0], last[1]] = None
            out[line, said] = None
        last = (line, said)
    for i, ln in enumerate(raw, 1):
        head = ln.startswith("#")
        if not _HARD.search(ln) or not (head or ln.rstrip(" *_").endswith(":")):
            continue
        for k, row in enumerate(raw[i:], i + 1):
            if row.startswith("#") or (not head and row.strip()
                                       and not re.match(r"\s*(?:[-*+|]|\d+[.)])|\s{2,}", row)):
                break
            if row.strip() and not any(ln_ == k for ln_, _ in out):
                out[k, " ".join(row.split())] = None
    return sorted(out)


# ------------------------------------------------------------------ holes

_HOLES = re.compile(
    _N + r"(?P<m>M\d(?:\.\d)?\s+)?(?P<what>(?:[\w./-]+\s+){0,3}?holes?)\b",
    re.I)
_IS_MOUNT = re.compile(r"mount|corner|screw|\bM\d", re.I)
_FOR_SCREW = re.compile(r"\s+(?:for|to\s+take)\s+M\d", re.I)
# the board's corners: not "at the heatsink corners", not "not at the corners"
_CORNER = re.compile(
    r"^[^.;]*?\bcorner\s+(?:mounting\s+|screw\s+|M\d\s+)?holes?\b|"
    r"\bholes?\b(?:\s+HARD)?,?\s*\(?(?:one\s+)?(?:at|in|near|on)\s+"
    r"(?:(?:the|all|each|every|its|board|pcb|board's|four|4)\s+)*corners?\b",
    re.I)
# the holes' own distance: nothing but these words between them and the number
_FROM_EDGE = re.compile(
    r"(?:[\s,(:]|\b(?:HARD|at|in|the|all|each|its|four|4|corners?|board|pcb"
    r"|cent(?:er|re)s?|cent(?:er|re)d|plated|bare|with|and|are|sit)\b)*"
    r"(?P<mm>\d+(?:\.\d+)?)\s*mm\s+(?:in\s+)?from\s+"
    r"(?:(?:each|the|both|every|board)\s+)*edges?\b", re.I)


def hole_demands(said: str) -> list[dict]:
    out = []
    for m in _HOLES.finditer(said):
        rest = said[m.end():]
        if not (_IS_MOUNT.search(m[0]) or _FOR_SCREW.match(rest)
                or _CORNER.match(said, m.start())):
            corner = _CORNER.search(said[m.start():])
            if not corner or corner.start() > m.end() - m.start():
                continue
        edge = _FROM_EDGE.match(said, m.end())
        out.append({"n": number(m["n"]),
                    "corner": bool(_CORNER.search(said[m.start():])),
                    "edge_mm": float(edge["mm"]) if edge else None,
                    "plain": plain(said, m)})
    return out


def corner_misses(bg, holes: list[dict], edge_mm: float | None) -> list[dict]:
    """The corners of the outline's box with no hole in reach."""
    x0, y0, x1, y1 = bg.outline.bounds
    reach = [edge_mm + CORNER_TOL_MM if edge_mm
             else min(CORNER_MM, max(CORNER_MIN_MM, CORNER_FRAC * side))
             for side in (x1 - x0, y1 - y0)]
    out = []
    for name, cx, cy in (("top left", x0, y0), ("top right", x1, y0),
                         ("bottom left", x0, y1), ("bottom right", x1, y1)):
        if any(abs(h["at"][0] - cx) <= reach[0] + 1e-6
               and abs(h["at"][1] - cy) <= reach[1] + 1e-6 for h in holes):
            continue
        near = min(holes, key=lambda h: max(abs(h["at"][0] - cx),
                                            abs(h["at"][1] - cy)),
                   default=None)
        out.append({"corner": name, "at": (cx, cy), "reach": reach,
                    "near": near})
    return out


def judge_holes(bg, holes, want, line, said) -> tuple[list[dict], str | None]:
    """(findings, why the corners could not be judged)."""
    vios, why = [], None
    if len(holes) < want["n"]:
        vios.append(checklib.violation(
            SCRIPT, "error", None, None, None, [h["ref"] for h in holes if h["ref"]],
            f"requirements.md:{line} asks for {want['n']} mounting holes and "
            f"the board has {len(holes)}: \"{said[:120]}\"", SOURCE,
            kind="brief_hole_missing", line=line, wanted=want["n"],
            found=len(holes)))
    if want["corner"] and want["n"] >= 4:
        x0, y0, x1, y1 = bg.outline.bounds
        if bg.outline.area < RECT_FILL * (x1 - x0) * (y1 - y0):
            return vios, "the outline is no rectangle, so its corners aren't clear"
        gone = [c for c in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))
                if bg.outline.distance(Point(c)) > CORNER_GONE_MM]
        if gone:
            why = "a corner of the outline is cut away"
        for c in corner_misses(bg, holes, want["edge_mm"]):
            if c["at"] in gone:
                continue
            h = c["near"]
            at = "" if h is None else (
                f"; the nearest, {h['ref'] or 'a window'}, is "
                f"{abs(h['at'][0] - c['at'][0]):.1f} x "
                f"{abs(h['at'][1] - c['at'][1]):.1f} mm from it")
            vios.append(checklib.violation(
                SCRIPT, "error", c["at"], None, None,
                [h["ref"]] if h and h["ref"] else [],
                f"requirements.md:{line} wants a hole at each corner, and the "
                f"{c['corner']} corner has none within {c['reach'][0]:.1f} x "
                f"{c['reach'][1]:.1f} mm{at}. Move the hole, or ask whoever "
                "wrote the brief", SOURCE, kind="brief_hole_missing",
                line=line, corner=c["corner"]))
    return vios, why


# ----------------------------------------------------------------- counts

def board_parts(bg) -> dict[str, list[str]]:
    """refdes -> its value and footprint name."""
    return {ref: [str(fp.get("value") or ""),
                  str(fp.get("lib") or "").rpartition(":")[2]]
            for ref, fp in bg.footprints.items()
            if "dnp" not in (fp.get("attrs") or ())}


def rows(path: Path = COUNTS) -> list[dict]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [{"name": r["name"],
             # up to two plain words between the number and the thing
             "rx": re.compile(_N + r"(?:(?!(?:wires?|ways?|pins?|leads?)\b)"
                              r"[a-z][\w-]*\s+){0,2}?(?:" + r["words"]
                              + ")", re.I),
             "parts": [(re.compile(p, re.I), n) for p, n in r["parts"].items()]}
            for r in doc["counts"]]


def channels(row: dict, parts: dict) -> tuple[int, list[str], list[str]]:
    """(served, refs that serve, refs whose number isn't known)."""
    have, refs, open_ = 0, [], []
    for ref, names in sorted(parts.items()):
        n = next((n for rx, n in row["parts"]
                  if any(rx.search(s) for s in names)), None)
        if n == 0:
            open_.append(ref)
        elif n:
            have += n
            refs.append(ref)
    return have, refs, open_


_MPN = re.compile(_N + r"(?:[a-z]+\s+)?(?P<pn>[A-Z][A-Z0-9-]*\d[A-Z0-9-]*)"
                  r"(?![\w/]|\.\w|\s*(?:mm|V|A|pins?|ways?)\b)")


def judge_counts(parts: dict, table: list[dict], line: int, said: str
                 ) -> tuple[list[dict], list[dict], list[str]]:
    """(findings, what was counted, what could not be)."""
    vios, seen, left = [], [], []

    def short(name, want, have, refs, firm):
        seen.append({"line": line, "what": name, "wanted": want,
                     "found": have, "refs": refs})
        if have < want and not firm:
            left.append(f"requirements.md:{line}: {want} x {name} is no plain "
                        f"demand, and the board has {have}: \"{said[:160]}\"")
        elif have < want:
            vios.append(checklib.violation(
                SCRIPT, "error", None, None, None, refs,
                f"requirements.md:{line} asks for {want} x {name} and the "
                f"board has {have} ({', '.join(refs)}): \"{said[:120]}\"",
                SOURCE, kind="brief_part_count", line=line, what=name,
                wanted=want, found=have))

    for m in _MPN.finditer(said):
        if len(m["pn"]) < 5:
            continue
        refs = sorted(r for r, names in parts.items()
                      if names[0].upper().startswith(m["pn"].upper()))
        if refs:            # a part the design swapped for another is no count
            short(m["pn"], number(m["n"]), len(refs), refs, plain(said, m))
    for row in table:
        hits = list(row["rx"].finditer(said))
        if not hits:
            continue
        have, refs, open_ = channels(row, parts)
        wants = [(number(m["n"]), plain(said, m)) for m in hits]
        if open_ or not refs:
            left.append(f"requirements.md:{line}: {wants[0][0]} x {row['name']}: "
                        + (f"{', '.join(open_)} serves a number this check "
                           "can't read" if open_ else
                           "no part on the board that this check knows"))
            continue
        want, firm = max(wants)
        short(row["name"], want, have, refs, firm)
        total = sum(n for n, _ in wants)
        if len(wants) > 1 and want <= have < total:
            left.append(f"requirements.md:{line}: names {row['name']} "
                        f"{len(wants)} times, {total} in all, and the board "
                        f"has {have}: \"{said[:160]}\"")
    return vios, seen, left


# ------------------------------------------------------------ size, layers

_CAP = re.compile(r"\b(?:up\s+to|at\s+most|max(?:imum)?|within|no\s+(?:more|"
                  r"larger|bigger)\s+than|(?:not|never)\s+(?:to\s+)?exceed|cap"
                  r"|or\s+(?:smaller|less|fewer))\b|<=|\u2264|<", re.I)
_NAMES_BOARD = re.compile(r"\b(?:outline|board|pcb|size|dimensions)\b", re.I)
# a size of something the board goes into or carries
_THING = re.compile(r"\b(?:enclosure|case|box|housing|cut-?outs?|copper|area|"
                    r"shield|lid|fits?\s+in(?:side|to)?|display|oled|lcd)\b", re.I)
_THREE_D = re.compile(r"\d\s*(?:mm)?\s*[x\u00d7]\s*\d+(?:\.\d+)?\s*(?:mm)?\s*"
                      r"[x\u00d7]\s*\d", re.I)
_UNSURE = re.compile(r"\b(?:at\s+least|min(?:imum)?|between|not|no|never|if|either"
                     r"|could|might|may|than|per)\b", re.I)


def _stated(kind: str, piece: str) -> list[tuple[str, object]]:
    """(plain | cap | unclear, value) for each size or layer count here."""
    out = []
    for part in re.split(r"(?:[;()|]|,(?!\s*or\b))\s", piece):
        if kind == "layers":
            values = sorted(reqtrace._layers(part))
        else:
            values = reqtrace._sizes(part)
        rest = _CAP.sub(" ", part)
        for v in values:
            if _WISH.search(piece if kind == "outline" else part) \
                    or _UNSURE.search(rest) or (
                    kind == "outline" and (
                        _THING.search(part) or _THREE_D.search(part)
                        or not _NAMES_BOARD.search(piece[:piece.find(part)
                                                         + len(part)]))):
                out.append(("unclear", v))
            else:
                out.append(("cap" if _CAP.search(part) else "plain", v))
    return out


def judge_facts(bg, text: str) -> tuple[list[dict], dict, list[str]]:
    body, line = reqtrace.section(text, 5)
    x0, y0, x1, y1 = bg.outline.bounds
    ring = list(bg.outline.minimum_rotated_rectangle.exterior.coords)
    sides = sorted(Point(a).distance(Point(b)) for a, b in zip(ring[:2], ring[1:3]))
    shapes = [sorted((x1 - x0, y1 - y0)), sides]
    has = {"outline": (round(x1 - x0, 2), round(y1 - y0, 2)),
           "layers": len(bg.copper_layers)}
    tol = reqtrace.SIZE_TOL_MM

    def fits(kind, how, v):
        if kind == "layers":
            return has[kind] == v or how == "cap" and has[kind] <= v
        a, b = sorted(v)
        return any(w <= a + tol and h <= b + tol
                   and (how == "cap" or w >= a - tol and h >= b - tol)
                   for w, h in shapes)

    vios, seen, left = [], {}, []
    for kind, value in has.items():
        got = [g for _, piece in doctext.sentences(body)
               for g in _stated(kind, " ".join(piece.split()))]
        if not got:
            continue
        seen[kind] = value
        if any(fits(kind, how, v) for how, v in got):
            continue
        said = " or ".join(dict.fromkeys(
            ("at most " if how == "cap" else "") + reqtrace._say(kind, v)
            for how, v in got))
        if any(how == "unclear" for how, _ in got):
            left.append(f"requirements.md:{line}: section 5 mentions {said} and "
                        f"the board is {reqtrace._say(kind, value)}")
            continue
        vios.append(checklib.violation(
            SCRIPT, "error", None, None, None, [],
            f"the board is {reqtrace._say(kind, value)}, and requirements.md "
            f"section 5 (line {line}) says {said}", SOURCE,
            kind="brief_fact_off", fact=kind, line=line))
    return vios, seen, left


# ------------------------------------------------------------------ notes

_SIDE_COUNT = re.compile(
    _N + r"(?:parts|components|footprints)\s+(?P<now>(?:are|sit)\s+(?:now\s+)?)?"
    r"(?:placed\s+|mounted\s+)?(?:on|at)\s+the\s+"
    r"(?:bottom|back)\b(?!\s+(?:edge|left|right|row))"
    r"|" + _N.replace("?P<n>", "?P<n2>")
    + r"(?:bottom|back)(?:[\s-]side)?\s+(?:parts|components|footprints)\b",
    re.I)
_OPEN = re.compile(
    _N + r"(?P<what>connections?|nets?|airwires?)\s+"
    r"(?P<now>(?:(?:are|is|remain)\s+(?:still\s+)?|still\s+))?"
    r"(?:open(?![\s-]+(?:drain|collector|source|emitter|for|to))|unrouted"
    r"|unconnected|not\s+(?:yet\s+)?routed)\b", re.I)
# the state at another time, a rule, or something done on purpose
_NOT_NOW = re.compile(
    r"\b(?:rounds?\s*\d+|first|earlier|before|after|then|was|were|had|left|until"
    r"|stopped|moved|closed|fixed|draft|old|previous\w*|rev\w*\s*\w|at\s+most|max"
    r"|above|over|more\s+than|up\s+to|extra|on\s+purpose|by\s+design|intended"
    r"|if|when|once|would|could|not|no|panel|per)\b", re.I)
_TRIP = re.compile(
    r"\b(?P<what>trip(?:s|\s+(?:point|temperature|threshold|value))?"
    r"|cut-?(?:out|off)(?:\s+(?:point|temperature|threshold))?"
    r"|over-?temperature\s+(?:limit|threshold))\s*(?:[:=]|\bis\b|\bat\b|\bof\b"
    r"|\bset\s+(?:to|at)\b|\s)\s*(?:(?:is|at|to|set|about|the)\s+)*"
    r"(?P<t>\d{2,4}(?:\.\d+)?)\s*(?:\u00b0|deg\w*)?\s*C\b", re.I)
# a value the notes give for another case, and not as the trip point
_OTHER_CASE = re.compile(r"\b(?:late|early|example|e\.g|at\s+-?\d+\s*C\s+"
                         r"(?:ambient|at)|instead|other\s+limits?|values?\s+for"
                         r"|warn\w*)\b", re.I)


def stated_now(piece: str, m: re.Match) -> bool:
    """Whether the sentence gives the number as the board's present state."""
    rest = piece[:m.start()] + " " + clause_after(piece[m.end():])
    return not (_NOT_NOW.search(rest) or _NO_COUNT.search(piece[:m.start()])
                or doctext.supposed(piece[:m.start()]))


def bottom_parts(bg) -> list[str]:
    return sorted(p["ref"] for p in bg.placements if p["side"] == "back")


def open_nets(bg) -> list[str]:
    """Nets whose pads are not all on one piece of copper."""
    import route_finish
    out = []
    for net in sorted(n for n in bg.nets if n):
        if len(bg.pads_of(net=net)) > 1 and \
                len(route_finish.net_islands(bg, net)) > 1:
            out.append(net)
    return out


def judge_notes(bg, name: str, text: str) -> tuple[list[dict], list[dict], list[str]]:
    vios, seen, left = [], [], []
    trips: list[tuple[float, int, str]] = []
    open_: list[str] | None = None
    for line_at, piece in doctext.sentences(text):
        for m in _SIDE_COUNT.finditer(piece):
            have, line = len(bottom_parts(bg)), line_at(m.start())
            n = number(m["n"] or m["n2"])
            if n != have and not (m["now"] and stated_now(piece, m)):
                left.append(f"{name}:{line}: {n} bottom parts in passing, and "
                            f"the board has {have}")
                continue
            seen.append({"doc": name, "line": line, "bottom_parts": n,
                         "found": have})
            if n != have:
                vios.append(checklib.violation(
                    SCRIPT, "error", None, "B.Cu", None, [],
                    f"{name}:{line} says {n} parts are on the bottom, and the "
                    f"board has {have}", SOURCE, kind="notes_count_off",
                    doc=name, line=line, said=n, found=have))
        for m in _OPEN.finditer(piece):
            n, line = number(m["n"]), line_at(m.start())
            if not n:
                continue
            if not (m["now"] and stated_now(piece, m)):
                left.append(f"{name}:{line}: {n} {m['what']} open, in passing: "
                            f"\"{' '.join(piece.split())[:160]}\"")
                continue
            open_ = open_nets(bg) if open_ is None else open_
            seen.append({"doc": name, "line": line, "open": n,
                         "found": len(open_)})
            if open_:           # some are: how many is KiCad's count, not ours
                left.append(f"{name}:{line}: {n} open connections, and "
                            f"{len(open_)} nets are open")
                continue
            vios.append(checklib.violation(
                SCRIPT, "error", None, None, None, [],
                f"{name}:{line} says {n} connections are still open, and every "
                "net on the board is joined", SOURCE, kind="notes_count_off",
                doc=name, line=line, said=n, found=0))
        for m in _TRIP.finditer(piece):
            if not _OTHER_CASE.search(piece) and \
                    not doctext.supposed(piece[:m.start()]):
                trips.append((float(m["t"]), line_at(m.start()), m["what"]))
    if trips:
        seen.append({"doc": name, "trip_c": [[t, ln] for t, ln, _ in trips]})
        t0, l0, _ = trips[0]
        for t, line, _ in trips[1:]:
            if TEMP_TOL < abs(t - t0) / max(t, t0) <= TRIP_NEAR:
                vios.append(checklib.violation(
                    SCRIPT, "warning", None, None, None, [],
                    f"{name} gives the trip point as {t0:g} C (line {l0}) and "
                    f"as {t:g} C (line {line}): keep the one the board's parts "
                    "set", SOURCE, kind="notes_two_values", doc=name,
                    line=line, values=[t0, t]))
                break
    return vios, seen, left


# -------------------------------------------------------------------- files

def workspace(pcb: Path) -> Path:
    """The folder with requirements.md: beside the board, or above kicad/."""
    here = pcb.resolve().parent
    return next((d for d in (here, here.parent)
                 if (d / "requirements.md").is_file()), here.parent
                if here.name == "kicad" else here)


def notes_files(ws: Path) -> list[Path]:
    out = [p for d in (ws, ws / "docs") if d.is_dir()
           for p in sorted(d.glob("*.md")) if re.search(r"design|notes|hand-?(?:off|over)|readme",
                                           p.name, re.I)]
    up = ws.parent
    if (ws / "state.json").is_file() and \
            len(list(up.glob("*/state.json"))) == 1:
        # <deliverable>/boards/<board>: the notes sit with the deliverable
        for d in [up] + ([up.parent] if up.name == "boards" else []):
            out += [p for p in sorted(d.glob("*.md"))
                    if re.search(r"design[-_ ]?notes", p.name, re.I)]
    return out


def check(pcb: Path, req: Path | None, notes: list[Path]
          ) -> tuple[list[dict], dict, list[str]]:
    bg = geom.load_board(pcb)
    vios: list[dict] = []
    left: list[str] = []
    seen: dict = {"requirements": str(req.name) if req else None,
                  "notes": [p.name for p in notes], "counts": [], "said": []}
    if req:
        text = req.read_text(encoding="utf-8", errors="replace")
        parts, table = board_parts(bg), rows()
        lines, numbered = demands(text)
        holes, shape = [], bg.outline.area > 0
        if shape:
            holes = check_mounting.mounting_holes(bg)
            found, seen["facts"], open_ = judge_facts(bg, text)
            vios += found
            left += open_
        else:
            left.append("the board has no outline, so its size and holes aren't "
                        "judged")
        if not numbered:
            left.append("requirements.md has no numbered section 1, 2 or 5, so "
                        "its size isn't judged")
        seen["mounting_holes"] = [[h["ref"], *h["at"]] for h in holes]
        wants: list[dict] = []
        judged: dict = {}
        for line, said in lines:
            for h in hole_demands(said) if shape else ():
                judged.setdefault((line, said), []).append("mounting holes")
                if h["plain"]:
                    wants.append({**h, "line": line, "text": said})
                elif len(holes) < h["n"]:
                    left.append(f"requirements.md:{line}: {h['n']} mounting "
                                "holes is no plain demand, and the board has "
                                f"{len(holes)}: \"{said[:160]}\"")
            more, counted, open_ = judge_counts(parts, table, line, said)
            vios += [v for v in more if not any(
                v["what"] == o.get("what") and v["wanted"] <= o["wanted"]
                for o in vios if o["kind"] == "brief_part_count")]
            seen["counts"] += counted
            left += open_
            judged.setdefault((line, said), []).extend(
                c["what"] for c in counted)
        if wants:
            # said twice: the corner and the edge distance of either sentence
            want = max(wants, key=lambda h: (h["n"], h["corner"]))
            same = [h for h in wants if h["n"] == want["n"]]
            want["corner"] = any(h["corner"] for h in same)
            want["edge_mm"] = next((h["edge_mm"] for h in same
                                    if h["edge_mm"]), None)
            more, why = judge_holes(bg, holes, want, want["line"], want["text"])
            vios += more
            if why:
                left.append(f"requirements.md:{want['line']}: corner holes: {why}")
            seen["hole_demand"] = {k: want[k] for k in
                                   ("n", "corner", "edge_mm", "line")}
        for line, said in hard_lines(text):
            did = ", ".join(dict.fromkeys(judged.get((line, said), ())))
            left.append(f"requirements.md:{line}"
                        + (f" (only its {did} judged)" if did else "")
                        + f": {said[:240]}")
    for path in notes:
        more, said, open_ = judge_notes(
            bg, path.name, path.read_text(encoding="utf-8", errors="replace"))
        vios += more
        seen["said"] += said
        left += open_
    return vios, seen, left


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--requirements", help="default: the workspace's")
    ap.add_argument("--notes", action="append",
                    help="a notes file (repeat); default: the workspace's")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    ws = workspace(pcb)
    req = Path(args.requirements) if args.requirements else ws / "requirements.md"
    if args.requirements and not req.is_file():
        raise checklib.CheckError(f"requirements not found: {req}")
    notes = [Path(n) for n in args.notes] if args.notes else notes_files(ws)
    for p in notes:
        if not p.is_file():
            raise checklib.CheckError(f"notes not found: {p}")
    vios, seen, left = check(pcb, req if req.is_file() else None, notes)
    judged = vios or seen["counts"] or seen["said"] or seen.get("facts") \
        or seen.get("hole_demand")
    return checklib.report(
        SCRIPT, pcb, vios, checked=[seen], not_judged=left,
        nothing_to_judge=None if judged else
        "no requirements.md or notes with a number this check can hold to the "
        "board"), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

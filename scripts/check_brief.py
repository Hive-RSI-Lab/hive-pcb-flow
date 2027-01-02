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
"Outline 90 x 60 mm"): a sentence made of known words and nothing else, under
headings, lead-ins and table heads in known words too. The
same number in any other sentence goes to `not_judged` when the board doesn't
match it, and so does a line that names holes, size, layers or a counted part
beside a number in a form this script can't read. So does every HARD, must,
shall or required line of every section, with what was judged in it: a script
that read one number in a line has not read the line. The verify reviewer reads
those against the board.

Findings:

  brief_hole_missing (error, one per corner, or one for the count) "4 x M3
                     corner holes" or "mounting holes at the corners", and a
                     corner of the outline has no mounting hole in reach. In
                     reach is the edge distance the brief gives for the holes
                     plus CORNER_TOL_MM, else CORNER_FRAC of the side, held
                     between CORNER_MIN_MM and CORNER_MM, on both axes.
                     Four holes a distance from "each edge" are corner holes
                     too. Without "corner", or with a place given another way
                     (an inset, coordinates), only the number of holes is
                     judged.
  brief_hole_off     (error, one per hole, or one for the pattern) the hole is
                     there, and its centre is more than check_mounting's
                     HOLE_POS_TOL_MM off the edge distance the brief gives, or
                     no four holes stand the "92 x 22 mm apart" it gives.
  brief_part_side    (error) "Every part on the front", "all SMT parts on the
                     top side only", "no parts on the back" or "PCBA, top side
                     only", and a part is on the other side. SMT and PCBA hold
                     only the surface-mount parts. Bare copper (fiducials, test
                     points), mounting holes and parts marked DNP don't count.
                     When any other sentence of the brief puts something on
                     that other side, it is listed and not judged.
  brief_part_count   (error) fewer on the board than the brief asks for: a
                     named part ("four MAX31856"), or a channel or connector
                     of reference/brief_counts.yaml ("4 type-K inputs"). A
                     part marked DNP is not on the board.
  brief_fact_off     (error) the outline, the number of copper layers, the
                     board's thickness or the radius of its corners is none of
                     those section 5 allows, or is over its cap. Corners are
                     measured on the outline itself; one that is neither
                     square nor round (cut off, notched) is listed.
                     The same for the copper weight, surface finish and
                     laminate in the board file's stackup, which the order
                     follows (scripts/lib/brief_fab.py). A value the board file
                     doesn't give is listed, and so is a difference when any
                     other line of the brief names the board's own value,
                     and a plain "HASL" or "HAL SnPb": board_init writes HASL on
                     every board, so order_submit takes the finish from quote.json.
  brief_volts_label  (error, one per label) the silk prints an input voltage
                     past the input range in the brief: "15-30V IN" on a board
                     for 15 to 20 V (scripts/lib/brief_volts.py). Read in every
                     section.
  brief_ac_label     (error, one per label) the silk prints AC at an input that
                     a plain sentence gives as DC, in a brief that nowhere
                     speaks of AC (scripts/lib/print_values.py).
  brief_current_label (error, one per label) the silk prints more amps for an
                     output than any the brief gives for those volts.
  brief_header_unkeyed (error, one per header) "two 16-pin keyed ribbon headers
                     (J7, J8)", and one of them is a strip of bare pins that
                     takes its plug turned round too. Read from the drawing, the
                     part number and what the part says of itself
                     (scripts/lib/brief_keyed.py), in every section.
  notes_count_off    (error) the notes say, as the board's present state, how
                     many parts are on the bottom side, or that connections
                     are still open, and the board says otherwise. Connections
                     are judged only against a board with every net joined.
  notes_two_values   (warning) one notes file gives two temperatures under
                     TRIP_NEAR apart for a trip point, cutout or limit. Two
                     further apart are two different trips.

More than the brief asks for passes. Counts and holes are read in sections 1, 2
and 5, or in the whole file when it has none of them; the parts' side in every
section.

Requirements are <workspace>/requirements.md, or --requirements. Notes are the
markdown files named design, notes, handoff or readme in the workspace root and
docs/, and *design-notes*.md one or two folders above a workspace that is the
only one there. A log or LEARNINGS.md tells what was, so it is not read.

CLI: --pcb board.kicad_pcb [--requirements F] [--notes F ...]
     [--out report.json]   exit 0 pass / 1 violations / 2 error (SPEC 6).
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

import sexpdata
import yaml
from shapely.geometry import Point, Polygon, box

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import brief_fab  # noqa: E402
import brief_keyed  # noqa: E402
import brief_volts  # noqa: E402
import check_mate_pins  # noqa: E402
import check_mounting  # noqa: E402
import checklib  # noqa: E402
import doctext  # noqa: E402
import fabmaterial  # noqa: E402
import geom  # noqa: E402
import print_values  # noqa: E402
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
THICK_MM = 3.2          # "80 x 50 x 1.6 mm": a third number over this is a box
THIN_MM = 0.4           # and a lone number under this is no thickness
BOARD_TOL_MM = 0.1      # fabs hold 10 %, and their next thickness is 0.2 away
RADIUS_TOL_MM = 0.3     # 3 mm corners drawn as 2.8 are the same corners
TEMP_TOL = 0.003        # 1298 C is 1300 C
TRIP_NEAR = 0.10        # further apart, two temperatures are two trips

_NUMS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
         "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
         "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
         "sixteen": 16, "eighteen": 18, "twenty": 20}
_N = (r"(?<![\w.,/+-])(?P<n>\d{1,3}|(?i:" + "|".join(_NUMS) + r")(?![a-z]{2}))"
      r"\s*(?:[x\u00d7]\s*|(?:pcs|off)\s+)?")
_HARD = re.compile(r"\b(?:hard|must|shall|required?|mandatory)\b(?![\s-]*(?:"
                   r"wired|coded|to\b|drive|reset|fault))|\bnon-negotiable\b"
                   r"|\brequirement:|\b(?:has|have|needs?)\s+to\b|\bmay\s+not\b"
                   r"|\bnever\b", re.I)
LONG = 2000             # a sentence this long is listed, and not read

# A demand is a sentence made of known words only: what may stand before the
# number, after the thing it counts, and in every other clause. Any other word
# sends the line to the reviewer, so a new way to hedge can't become an error.
_LEAD = re.compile(
    r"(?:(?:the|this|an?|it|there|with|for|fit|use|board|pcb|controller|module"
    r"|device|unit|design|circuit|reads?|has|have|needs?|carries|uses|must"
    r"|shall|provides?|includes?|contains|are|is|be|requires?|hard|exactly"
    r"|(?=[\w-]*\d)[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)(?:\s+|$))*", re.I)
_LABEL = re.compile(
    r"(?:(?:thermocouples?|(?:TC|[UJH])\d+(?:\s?(?:-|\.\.|to)\s?(?:TC|[UJH])?\d+)?"
    r"|inputs?|sensors?|temperature|converters?|connectors?|mounting|holes?"
    r"|mechanical|outline|size|dimensions|board|pcb|layers?|stack-?up|binding|hard|firm"
    r"|requirements?|interfaces?|rails?|regulators?|LDOs?|RTDs?|USB(?:-C)?|network|ethernet|fixings?"
    r"|channels?|and|the|must|have)(?:[\s/&]+|$))*", re.I)
_SAID_FIRM = r"(?:(?:(?:are|is|must\s+be|shall\s+be)\s+)?(?:hard|required" \
             r"|mandatory|fitted|isolated)\b)"
# all that a clause beside the demand's own may say. A bare number is not here:
# "3 on this board" and "2 also works" change what is asked.
_KNOWN = (r"(?:(?:\d+(?:\.\d+)?\s*(?:mm|k?V|m?A|m?W|[kM]?Hz|oz|C)\b"
          r"|\d+(?:\.\d+)?\s*(?:mm\s*)?[x\u00d7]\s*\d+(?:\.\d+)?\s*mm\b"
          r"|(?:\d+|two|four|six)[\s-]*layers?\b|\d-wire\b"
          r"|one\s+(?:at|in|on)\s+(?:the\s+)?(?:each|every)\s+corner\b"
          r"|(?:(?:at|on)\s+)?all\s+(?:four|4)\s+corners\b"
          r"|(?:one\s+)?(?:near|per)\s+(?:(?:the\s+)?(?:each|every)\s+)?corner\b"
          r"|one\s+(?:for|per)\s+(?:(?:the|each|every)\s+)?(?:MCU|sensors?|rail"
          r"|input|output|channel)\b"
          r"|(?:on|along)\s+one\s+(?:long\s+|short\s+)?edge\b"
          r"|(?=[A-Z0-9+-]*\d)(?!REV|VER)[A-Z]{2,}[A-Z0-9+-]*(?:-class)?(?![\w-])"
          r"|H\d+(?:\s*(?:to|through|-|\u2013)\s*H?\d+)?\b"
          r"|(?:tied|connected)\s+to\s+(?:GND|ground)\b|mm\s+apart\b|apart\b"
          r"|type[\s-]?[KJTNESRB]\b|[KJTNESRB]-type\b|FR-?4\b"
          r"|(?:a|an|the|this|its|own|each|every|all|both|with|and|are|is|at"
          r"|from|for|in|on|over|via|as|of|board|pcb|brief|stated|constraint"
          r"|built|binding|hard|firm|required|mandatory|non-negotiable|count"
          r"|thread|size|edges?|corners?|cent(?:er|re)s?|drill|diameter|clearance"
          r"|plated|bare|isolated|differential|shielded|fitted|cold[\s-]junction"
          r"|on-chip|compensat(?:ed|ion)|open-(?:TC|circuit)|fault|detect(?:ion)?"
          r"|filter(?:s|ed|ing)?|ESD|protect(?:ed|ion)|soft-start|rail|SPI|I2C"
          r"|bus|chip|select|connectors?|screw|terminals?|holes?|mounting"
          r"|copper|finished|outline|thick(?:ness)?|standard|brief-stated"
          r"|rounded|radius(?:ed)?|radii"
          # how the fab finishes it says nothing of size or number
          r"|ENIG|ENEPIG|HASL|OSP|immersion|gold|silver|tin|lead-free|leaded"
          r"|(?:matte?\s+)?(?:green|black|white|blue|red|purple|yellow)"
          r"|solder-?\s?mask|silk-?\s?screen|silk)(?![\w-]))[\s/&]*)*")
_ASIDE = re.compile(_KNOWN, re.I)
_CAP_ASIDE = re.compile(r"(?:absolute\s+)?(?:max(?:imum)?|upper\s+(?:limit|bound))"
                        r"(?:\s+(?:size|stated|hard))?", re.I)
# "and 2 PT100 RTDs", "and all connectors on one long edge are HARD"
_AND = (r"and\s+(?:(?:\d{1,3}|" + "|".join(_NUMS) + r")\s+(?:x\s+)?"
        r"(?:(?!in\b|on\b|at\b|of\b|for\b|from\b|to\b|by\b)[\w-]+\s*){1,4}"
        r"|all\b.*\bhard\b)")
_COUNT_TAIL = re.compile(
    r"(?:\+[A-Z0-9]*)?\s*(?:(?:inputs?|channels?|converters?|chips?|ICs?|devices?"
    r"|amplifiers?|regulators?|LDOs?|connectors?|ports?|jacks?|sockets?|receptacles?)\b\s*)?"
    r"(?:" + _SAID_FIRM + r"|on\s+(?:the|this)\s+(?:board|pcb)\b"
    r"|(?:over|via)\s+(?:SPI|I2C)\b|with\s+" + _KNOWN + r"|" + _AND + r")?\s*", re.I)
_CORNERS = (r"(?:one\s+)?(?:at|in|near|on)\s+(?:(?:the|all|each|every|its|board"
            r"|pcb|board's|four|4)\s+)*corners?(?:\s+of\s+the\s+(?:board|pcb))?")
_HOLE_TAIL = re.compile(
    r"\s*(?:(?:hard\s+)?" + _CORNERS + r"\b\s*)?(?:(?:for|to\s+take)\s+M\d"
    r"(?:\.\d)?(?:\s+screws?)?\s*)?(?:,?\s*\d+(?:\.\d+)?\s*mm\s+(?:in\s+)?from\s+"
    r"(?:(?:each|the|both|every|board)\s+)*edges?\s*)?"
    r"(?:" + _SAID_FIRM + r"|with\s+" + _KNOWN + r"|" + _AND + r")?\s*", re.I)

# anywhere in the sentence: a wish, a condition, another board or another time
_DOUBT = re.compile(
    r"\b(?:ASSUMED|RELAXABLE|soft(?!-)|preferen\w+|prefer\w*|optional(?:ly)?"
    r"|ideal\w*|should|goal|acceptable|about|around|roughly|approx\w*|target\w*"
    r"|as\s+small\s+as|no\s+hard|nice\s+to\s+have|DNP|spares?|unpopulated"
    r"|not\s+fitted|in\s+parallel|future|later|next\s+rev\w*|rev[\s.-]*(?:\d+|[a-z])|phase"
    r"|out\s+of\s+scope|reduced|dropped|relaxed|expand\w*|room\s+for|if|unless"
    r"|could|might|may|instead|either|option\s+\w|alternative\w*|old|previous"
    r"|as\s+(?:on|in)|same\s+as|(?:on|for|from)\s+(?:the|an?)\s+[\w-]+\s+board\b"
    r"(?!\s+edge)|(?:each|every|both|per)\s+boards?\b(?!\s+(?:edge|corner))"
    r"|system-wide|other\s+board|second\s+board|sister)\b|~", re.I)
# the same, only when it stands before the number
_SOFT = re.compile(
    r"\b(?:not|no|never|without|don't|neither|nor|up\s+to|at\s+most|max(?:imum)?"
    r"|between|than|external|had|off-board|per|order|buy|stock|panels?|in\s+total"
    r"|boards)\b", re.I)
_CUT = re.compile(r"[,;:()|]|\s[-\u2013\u2014]\s")
# a full stop that ends no sentence
_ABBREV = re.compile(r"\b(max|min|approx|ca|typ|nom|incl|dia)\.(?=\s)", re.I)


def number(word: str) -> int:
    return _NUMS.get(word.lower()) or int(word)


def clauses(said: str) -> list[tuple[int, int, str]]:
    """(start, end, the mark that ends it) of each clause of a sentence."""
    out, at = [], 0
    for m in _CUT.finditer(said):
        out.append((at, m.start(), m[0].strip()))
        at = m.end()
    return [*out, (at, len(said), "")]


def bare(text: str) -> str:
    """A clause without its bullet, brackets and quotes."""
    return re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+|[\[\]\"'_=]", " ", text).strip(" .")


def rest_known(said: str, at: int, end: int, cap: bool = False) -> bool:
    """Whether every clause outside `at` to `end` is a label
    ("Mounting:", a table's first cell) or an aside of known words; with
    `cap`, it may also be the word that makes a size a limit."""
    return all(at <= a < end or a == at or _ASIDE.fullmatch(c) or a < at and _LABEL.fullmatch(c)
               or cap and _CAP_ASIDE.fullmatch(c)
               for a, b, _ in clauses(said) for c in [bare(said[a:b])])


def plain(said: str, m: re.Match, tail: re.Pattern) -> bool:
    """Whether the number match `m` of a sentence is a plain demand."""
    at = m.start()
    a, z = next((a, z) for a, z, _ in clauses(said) if a <= at <= z)
    lead = re.sub(r"^.*\b(?:\d{1,3}|" + "|".join(_NUMS) + r")\s+(?:x\s+)?"
                  r"(?:[\w-]+\s+){1,4}and\s*$", "", bare(said[a:at]) + " ",
                  flags=re.I)
    return bool(not _DOUBT.search(said) and not _SOFT.search(said[:at])
                and rest_known(said, a, z)
                and _LEAD.fullmatch(lead.strip())
                and tail.fullmatch(re.sub(r"[\[\]\".]", " ", said[m.end():z])
                                   if z > m.end() else ""))


# what may stand above a demand: its headings, the line that leads its list in,
# the items it is nested under and the head of its table. Any other word there
# ("Enclosure", "Nice to have:", "Max") sends the demand to the reviewer.
_OVER = (r"(?:(?:the|this|and|of|for|on|a|is|are|has|must|have|be|shall|following"
         r"|these|all|below|size|mounting|mechanical|mechanics|physical|geometry"
         r"|form\s+factor|outline|dimensions?|board|pcb|holes?|fixings?|layers?"
         r"|stack-?up|hard|firm|binding|stated|required|requirements?|mandatory"
         r"|constraints?|limits?|needs?|spec(?:ification)?s?|function(?:al)?|purpose"
         r"|overview|description|summary|scope|external|interfaces?|electrical"
         r"|signals?|connections?|items?|values?|qty|quantity|count|numbers?|parts?"
         r"|parameters?|property|what|why|notes?|source|status|id|unit|section|#|\d+"
         r"%s)(?:[\s,:;&/().|-]+|$))*")
# a size, a layer count or holes under one of the second list's words could be
# that part's own: "Sensor board", "Connectors"
_ABOVE_BOARD = re.compile(_OVER % "", re.I)
_ABOVE = re.compile(_OVER % (r"|inputs?|outputs?|i/?o|sensors?|sensing|thermocouples?"
                             r"|temperature|measurement|converters?|channels?"
                             r"|connectors?|power|rails?"), re.I)
_PART = re.compile(r"\b(?:connectors?|terminals?|chip)\b", re.I)
# a sentence about another thing: what it opens with, or what the board goes into
_OTHER = re.compile(
    r"(?!(?:(?:no|without)\s+(?:an?\s+)?(?:[\w-]+\s+)?[\w-]+|[\w-]+\s*:\s*none)[\s.]*$)"
    r"(?:(?:the|an?|its|this|our)\s+)?"
    r"(?:[\w.\"'\u2019-]+\s+){0,2}?(?:enclosure|module|plate|bracket|breakout|camera|motor|box|case|housing"
    r"|cabinet|lid|panel|LCD|OLED|TFT|display|screen|heat-?sink|PLC|backplane"
    r"|motherboard|carrier|relay|SSR|transformer|battery|adapter|power\s+supply|PSU"
    r"|fan|antenna|keypad|probe)\b(?!\s+(?:connector|header|terminal|input|output"
    r"|driver|drive|holder)s?\b)|.*\b(?:plugs?|slots?|clips?)\s+(?:in|on)to\b", re.I)
_OWN = re.compile(r"(?:(?:the|this)\s+)?(?:board|pcb)\b", re.I)
_OWN_ITEM = re.compile(_OWN.pattern + r"|outline\b.*\bhard\b", re.I)    # opens an item


def above(text: str) -> dict[int, tuple[list[str], list[str]]]:
    """line -> (the headings over it, the lead-in, parent items and table head
    over it). The file's first heading is its title, and left out."""
    out, titled = {}, False
    heads: list[tuple[int, str]] = []
    items: list[list] = []          # [indent, text] of each item we are in
    para, lead, used = "", "", False
    head, gap, opened = "", True, False     # opened: the last item ends in ":"
    lines = headed(text).splitlines()
    for i, ln in enumerate(lines, 1):
        row, indent = " ".join(ln.split()), len(ln) - len(ln.lstrip())
        if not row:
            gap, head = True, ""
            continue
        if (h := re.match(r"(#+)\s*(.*)", row)):
            heads = [x for x in heads if x[0] < len(h[1])]
            if titled or len(h[1]) > 1:
                heads.append((len(h[1]), h[2]))
            titled, items, para, lead = True, [], "", ""
            head, gap = "", True
            continue
        item = re.match(r"\s*(?:[-*+]|\d+[.)])\s", ln)
        if item or row.startswith("|"):
            if para and _DOUBT.search(para):
                lead = para
            para = ""
            if item:
                if opened and items and items[-1][0] >= indent:
                    lead = items[-1][1]
                items = [x for x in items if x[0] < indent]
        elif gap or not (items or para):            # a new paragraph
            items = [x for x in items if x[0] < indent]
            if used and not items:
                lead = ""
            para = ""
        if row.startswith("|") and not head and i < len(lines) and re.fullmatch(
                r"[\s|:-]*-[\s|:-]*", lines[i]):
            head = row
        # the item a line runs on from is above it only when it leads it in
        mine = items if item or not items or opened else items[:-1]
        out[i] = ([x for _, x in heads], [x for x in (
            lead, *(x[1] for x in mine), head if head != row else "") if x])
        used = bool(lead)
        if item:
            items.append([indent, row])
        elif items and not row.startswith("|"):
            items[-1][1] += " " + row
        elif not row.startswith("|"):
            para = (para + " " + row)[-LONG:]
            if para.rstrip(" *_").endswith(":"):
                lead, used = para, False
        opened = bool(items) and items[-1][1].rstrip(" *_").endswith(":")
        gap = False
    return out


def after_other(text: str) -> set[tuple[int, str]]:
    """Every (line, sentence) that follows a sentence about another thing, in
    its paragraph or item, or at the end of the paragraph that leads its list
    in: "The enclosure is a Hammond 1455. Size 120 x 80 mm."."""
    lines = headed(text).splitlines()
    block, blocks, para, gap = 0, {}, 0, True
    inside = None                       # the indent of the item we are in
    led: dict[int, int] = {}            # a list's or table's block -> its paragraph
    for i, ln in enumerate(lines, 1):
        row = ln.strip()
        if not row:
            gap = True
            continue
        listed = re.match(r"(?:[-*+]|\d+[.)])\s|\|", row)
        indent = len(ln) - len(ln.lstrip())
        if row.startswith("#"):
            block, para, inside = block + 1, 0, None
        elif listed:
            block += 1
            led[block] = para
            inside = None if row[0] == "|" else indent
        elif gap and (inside is None or indent <= inside):
            block += 1
            para, inside = block, None
        blocks[i], gap = block, row.startswith("#")
    out, about = set(), {}
    for line, said in _lines(text, 0):
        k, words = blocks.get(line, 0), " ".join(re.sub(
            r"^\s*(?:[-*+]|\d+[.)])\s+|[*_]", " ", said).split())
        was = about.get(k, about.get(led.get(k, 0), False))
        was = was and not (_OWN if k in about else _OWN_ITEM).match(words)
        if was:
            out.add((line, said))
        about[k] = bool(_OTHER.match(words)) or was
    return out


def in_place(over: dict, line: int, board: bool = False,
             drop: re.Pattern | None = None) -> bool:
    """Whether everything above a line is in known words; for what is said of
    the `board` itself, in words that name no part of it. The words of `drop`
    are known too."""
    heads, leads = over.get(line, ([], []))
    if drop:
        heads, leads = ([drop.sub(" ", x) for x in xs] for xs in (heads, leads))
    return all((_ABOVE_BOARD if board else _ABOVE).fullmatch(bare(x).replace("*", " ").strip(" |"))
               or _ASIDE.fullmatch(bare(x)) and not (board and _PART.search(x))
               for x in heads + leads)


def _lines(body: str, first: int):
    body = _ABBREV.sub(r"\1 ", body)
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


def headed(text: str) -> str:
    """The text with every heading written as "# ...": underlined ones, and a
    line all in bold. The line numbers stay."""
    out = text.splitlines()
    for i, ln in enumerate(out):
        under = i + 1 < len(out) and re.fullmatch(r"\s*(=+|-{2,})\s*", out[i + 1])
        if under and re.match(r"\s{0,3}[^\s#|>*+-]", ln) and \
                not (i and out[i - 1].strip()):
            out[i], out[i + 1] = ("# " if "=" in under[1] else "## ") + ln.strip(), ""
        elif (bold := re.fullmatch(r"\s{0,3}(\*\*|__)([^*_]+[^*_.:])\1\s*", ln)):
            out[i] = "####### " + bold[2]
    return "\n".join(out)


def hard_lines(text: str) -> list[tuple[int, str]]:
    """Every hard, must, shall or required sentence of the file. A bare "HARD."
    brings the sentence before it; "HARD limits:", a heading with the word, a
    table with a Hard column and a firm list item bring what is under them."""
    text = headed(text)
    out, last = {}, None
    for line, said in _lines(text, 0):
        if _HARD.search(said):
            if last and len(re.findall(r"\w+", said)) < 2:
                out[last[0], last[1]] = None
            out[line, re.sub(r"^#{7} ", "", said)] = None
        last = (line, said)
    have = {line for line, _ in out}
    depth, table, para = 0, False, ""     # under a heading, in a table
    listing = None                  # (indent, from an item, items only)
    for i, ln in enumerate(text.splitlines(), 1):
        row, firm = " ".join(ln.split()), bool(_HARD.search(ln))
        if row.startswith("#"):
            level, listing, table = len(row) - len(row.lstrip("#")), None, False
            para = ""
            if not depth or level <= depth:
                depth = level if firm else 0
            continue
        table = row.startswith("|") and (table or firm)
        indent = len(ln) - len(ln.lstrip())
        item = re.match(r"\s*(?:[-*+]|\d+[.)])\s", ln)
        if listing and row and (
                indent <= listing[0]
                and not ((item or row.startswith("|")) and not listing[1])):
            listing = None
        if (depth or table or listing and (item or not listing[2])) \
                and re.search(r"\w", row) and i not in have:
            out[i, row] = None
            have.add(i)
        # a paragraph may name its list on a later line than its firm word
        para = "" if not row else row if item else (para + " " + row)[-LONG:]
        if _HARD.search(para):
            if para.rstrip(" *_").endswith(":") or not item and re.search(
                    r"\b(?:following|below|these)\b", para, re.I):
                listing = (indent, bool(item), False)
            elif item:
                listing = (indent, True, True)
    return sorted(out)


# ------------------------------------------------------------------ holes

_HOLES = re.compile(
    _N + r"(?P<m>M\d(?:\.\d)?\s+)?(?P<what>(?:[\w./-]+\s+){0,3}?holes?)\b",
    re.I)
_HOLE_WORDS = re.compile(
    r"(?:(?:M\d(?:\.\d)?|mounting|corner|screw|clearance|fixing|(?:non-?)?plated"
    r"|NPTH|PTH|isolated|bare|round|\d+(?:\.\d+)?\s*mm)\s+)*holes?", re.I)
_IS_MOUNT = re.compile(r"mount|corner|screw|\bM\d", re.I)
_FOR_OTHER = re.compile(r"\bfor\s+(?!M\d|the\s+(?:board|pcb)\b)", re.I)
_FOR_SCREW = re.compile(r"\s+(?:for|to\s+take)\s+M\d", re.I)
# the board's corners: not "at the heatsink corners", not "not at the corners"
_CORNER = re.compile(
    r"^[^.;]*?\bcorner\s+(?:mounting\s+|screw\s+|M\d\s+)?holes?\b|"
    r"\bholes?\b(?:\s+HARD)?,?\s*\(?(?:one\s+)?(?:at|in|near|on|per)\s+"
    r"(?:(?:the|all|each|every|its|board|pcb|board's|four|4)\s+)*corners?\b",
    re.I)
# the holes' own distance: nothing but these words between them and the number
_FROM_EDGE = re.compile(
    r"(?:[\s,(:)]|\b(?:HARD|at|in|the|all|each|its|four|4|corners?|board|pcb"
    r"|cent(?:er|re)s?|cent(?:er|re)d|plated|bare|with|and|are|sit|near"
    r"|M?H\d+(?:\s*[-\u2013]\s*M?H?\d+)?|to|through|tied|connected|GND|ground)\b"
    r"|\(\s*\d+(?:\.\d+)?\s*mm(?:\s+(?:drill|diameter|dia|clearance))?\s*\))*"
    r"(?P<mm>\d+(?:\.\d+)?)\s*mm\s+(?:in\s+)?from\s+"
    r"(?P<which>(?:(?:each|the|both|every|board)\s+)*)edges?\b(?!\s+(?:to|of)\b)",
    re.I)
_ONE_EACH = re.compile(r"\bone\s+(?:at|in|near|on|per)\s+(?:(?:each|every)\s+)?"
                       r"corner\b", re.I)
# how far the four holes stand from each other
_APART = re.compile(
    r"(?P<w>\d+(?:\.\d+)?)\s*(?:mm\s*)?[x\u00d7]\s*(?P<h>\d+(?:\.\d+)?)\s*mm\s+"
    r"apart\b", re.I)
# any other length or coordinate that may say where the holes go
_PLACED = re.compile(
    r"\d\s*mm\b(?!\s*(?:drill|diameter|dia\b|keep-?\s?out|clearance|pads?\b"
    r"|heads?\b|copper|\)?\s*$))|\(\s*\d+(?:\.\d+)?\s*,\s*\d|\binset\b", re.I)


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
        more = said[edge.end() if edge else m.end():]
        apart = _APART.search(more)
        # so far from each edge is in a corner, whatever it is called
        cornered = edge and number(m["n"]) == 4 and (
            re.search(r"\b(?:each|every|both)\b", edge["which"], re.I)
            or _ONE_EACH.search(more))
        out.append({"n": number(m["n"]), "screw": re.search(
                        r"\bM(\d(?:\.\d)?)", m[0] + rest[:20], re.I),
                    "placed": bool(_PLACED.search(_APART.sub(" ", more))),
                    "corner": bool(cornered or _CORNER.search(said[m.start():])),
                    "apart": (float(apart["w"]), float(apart["h"]))
                    if apart else None,
                    "edge_mm": float(edge["mm"]) if edge else None,
                    "plain": bool(_HOLE_WORDS.fullmatch(
                        (m["m"] or "") + m["what"]))
                    and not _FOR_OTHER.search(rest)
                    and plain(said, m, _HOLE_TAIL)})
    return out


_REFS = re.compile(r"\b(?P<p>MH|H)(?P<a>\d+)(?:\s*(?:to|through|-|\u2013)\s*"
                   r"(?:MH|H)?(?P<b>\d+))?\b")


def hole_screws(text: str) -> list[dict]:
    """{size, refs, n, line} of every mounting hole the brief gives a screw:
    "Four M3 mounting holes (H1 to H4)". A hole for another thing (a heatsink,
    the enclosure) is left out."""
    out, astray = [], after_other(text)
    for line, said in demands(text)[0]:
        if len(said) > LONG or (line, said) in astray:
            continue
        found = list(_HOLES.finditer(said))
        for i, m in enumerate(found):
            rest = said[m.end():found[i + 1].start() if i + 1 < len(found)
                        else len(said)]
            size = re.search(r"\bM(\d(?:\.\d)?)\b", m[0], re.I) or (
                _FOR_SCREW.match(rest)
                and re.search(r"\bM(\d(?:\.\d)?)\b", rest, re.I))
            if not size or _FOR_OTHER.search(rest) or not _HOLE_WORDS.fullmatch(
                    (m["m"] or "") + m["what"]):
                continue
            refs = [f"{r['p']}{n}" for r in _REFS.finditer(rest)
                    for n in range(int(r["a"]), int(r["b"] or r["a"]) + 1)]
            out.append({"size": f"M{size[1]}", "refs": refs,
                        "n": number(m["n"]), "line": line})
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


def off_place(bg, holes: list[dict], edge_mm: float) -> list[tuple[dict, str, tuple]]:
    """(hole, corner, its distances from the two edges) of every corner hole
    in reach whose centre isn't `edge_mm` from both."""
    x0, y0, x1, y1 = bg.outline.bounds
    reach, tol = edge_mm + CORNER_TOL_MM + 1e-6, check_mounting.HOLE_POS_TOL_MM + 1e-6
    out = []
    for name, cx, cy in (("top left", x0, y0), ("top right", x1, y0),
                         ("bottom left", x0, y1), ("bottom right", x1, y1)):
        far = [(max(abs(dx - edge_mm), abs(dy - edge_mm)), i, (dx, dy))
               for i, h in enumerate(holes)
               for dx, dy in [(abs(h["at"][0] - cx), abs(h["at"][1] - cy))]
               if dx <= reach and dy <= reach]
        if far and min(far)[0] > tol:
            _, i, at = min(far)
            out.append((holes[i], name, at))
    return out


def stands_apart(holes: list[dict], w: float, h: float) -> bool:
    """Whether four holes stand on a `w` x `h` rectangle, either way round."""
    tol = check_mounting.HOLE_POS_TOL_MM + 1e-6
    at = [p["at"] for p in holes]

    def there(x, y):
        return any(abs(p[0] - x) <= tol and abs(p[1] - y) <= tol for p in at)

    return any(there(x + a, y) and there(x, y + b) and there(x + a, y + b)
               for a, b in ((w, h), (h, w)) for x, y in at)


def judge_places(bg, holes, want, line, said) -> list[dict]:
    """The holes that are there and not where the brief's numbers put them."""
    vios = []
    tol, edge = check_mounting.HOLE_POS_TOL_MM, want["edge_mm"]
    if want["corner"] and edge:
        for h, corner, (dx, dy) in off_place(bg, holes, edge):
            vios.append(checklib.violation(
                SCRIPT, "error", tuple(h["at"]), None, None,
                [h["ref"]] if h["ref"] else [],
                f"requirements.md:{line} puts the holes {edge:g} mm from each "
                f"edge, and the centre of {h['ref'] or 'the window'} in the "
                f"{corner} corner is {dx:.2f} mm from the side and {dy:.2f} mm "
                f"from the {corner.split()[0]} edge (allowed: {tol:g} mm off). "
                "Move the hole, or ask whoever wrote the brief", SOURCE,
                kind="brief_hole_off", line=line, corner=corner,
                wanted=edge, found=[checklib.rnd(dx), checklib.rnd(dy)]))
    if want["apart"] and want["n"] == 4 and len(holes) >= 4 and not vios \
            and not stands_apart(holes, *want["apart"]):
        w, h = want["apart"]
        vios.append(checklib.violation(
            SCRIPT, "error", None, None, None,
            [p["ref"] for p in holes if p["ref"]],
            f"requirements.md:{line} wants the holes {w:g} x {h:g} mm apart, and "
            f"no four holes on the board are (allowed: {tol:g} mm off): "
            f"\"{said[:120]}\"", SOURCE, kind="brief_hole_off", line=line,
            wanted=[w, h]))
    return vios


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
    if want["corner"] and want["n"] >= 4 and want["placed"]:
        return vios, ("the brief gives them a place this check can't read: "
                      f"\"{said[:160]}\"")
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
    if not vios:
        vios += judge_places(bg, holes, want, line, said)
    return vios, why


# ------------------------------------------------------------ the parts' side

_FACE = (r"(?P<face>front|top|bottom|back|rear)(?:[\s-]*(?:side|layer|face))?"
         r"(?:\s+of\s+the\s+(?:board|pcb))?")
_SMD = r"(?P<smd>SM[DT]|surface[\s-]mount(?:ed)?)"
_PARTS = r"(?:(?:electronic\s+)?(?:" + _SMD + r"\s+)?(?:parts?|components?))"
_SITS = (r"(?:(?:is|are|must|shall|be|goes|go|sits?|stays?|placed|mounted|fitted"
         r"|hard)\s+)*")
# all that the clause with the demand may say
_SIDED = [re.compile(p + r"\s*(?:" + _SAID_FIRM + r")?\s*", re.I) for p in (
    r"(?:every|each|all)\s+(?:the\s+)?" + _PARTS + r"\s+" + _SITS
    + r"(?:only\s+)?(?:on|at)\s+(?:the\s+)?" + _FACE + r"(?:\s+only)?",
    _PARTS + r"\s+" + _SITS + r"on\s+(?:the\s+)?" + _FACE + r"\s+only",
    _PARTS + r"\s+" + _SITS + r"only\s+on\s+(?:the\s+)?" + _FACE,
    r"(?P<no>no)\s+" + _PARTS + r"\s+" + _SITS + r"(?:on|at)\s+(?:the\s+)?" + _FACE)]
# "JLCPCB PCBA, top side only": what the fab's machine places
_PCBA_SIDE = re.compile(_FACE + r"\s+(?:" + _SMD + r"\s+)?only\s*", re.I)
_PCBA = re.compile(r"\b(?:PCBA|assembly)\b", re.I)
# known words around such a demand
_SIDE_WORDS = re.compile(
    r"\b(?:JLC(?:PCB)?|PCBA|assembly|SM[DT]|economy|standard|single[\s-]sided"
    r"|front|top|side|hand[\s-]solder(?:ed|ing)?|placement|layout)\b", re.I)
_SAYS_SIDE = re.compile(
    r"\b(?:front|top|bottom|back|rear)\b(?!-(?!(?:side|layer|face)\b))"
    r"|\b(?:single|one|double|two|both)[\s-]side[ds]?\b"
    r"|\bunderside\b|\bunderneath\s+the\s+(?:board|pcb)\b", re.I)
_SAYS_PARTS = re.compile(r"\b(?:parts?|components?|SM[DT]|PCBA|assembly|LEDs?"
                         r"|buttons?|display|screen)\b", re.I)
_FAR = {"back": re.compile(
            r"\b(?:bottom|back|rear)\b(?!\s*-?\s*(?:feed|drive|light|EMF|up|to|and"
            r"\s+forth)\b)|\b(?:double|two|both)[\s-]side[ds]?\b"
            r"|\bunderside\b|\bunderneath\s+the\s+(?:board|pcb)\b", re.I),
        "front": re.compile(r"\b(?:front|top)\b|\b(?:double|two|both)"
                            r"[\s-]side[ds]?\b", re.I)}
_EMPTY = re.compile(r"\b(?:no|nothing|never|not|without|clear|free|empty|bare)\b",
                    re.I)
_COPPER_ONLY = re.compile(r"fiducial|test_?(?:point|pad)|mounting_?hole|net_?tie"
                          r"|tooling|logo", re.I)
_NO_PART_REF = re.compile(r"(?:TP|FID|MH|H|REF|LOGO|NT)[\d*]*$", re.I)


def side_demand(said: str) -> dict | None:
    """{far: the side that must stay empty, smd, plain} of a sentence that puts
    the parts on one side."""
    parts = clauses(said)
    for i, (a, z, _) in enumerate(parts):
        clause = bare(said[a:z])
        m = next(filter(None, (rx.fullmatch(clause) for rx in _SIDED)), None)
        smd = m and m["smd"]
        if not m and any(_PCBA.search(said[b:c]) for b, c, _m in parts[:i]):
            m = smd = _PCBA_SIDE.fullmatch(clause)
        if not m:
            continue
        near = "front" if m["face"].lower() in ("front", "top") else "back"
        far = near if m.groupdict().get("no") else \
            {"front": "back", "back": "front"}[near]
        return {"far": far, "smd": bool(smd), "plain": not _DOUBT.search(said)
                and all(_ASIDE.fullmatch(_SIDE_WORDS.sub(" ", bare(said[b:c])).strip())
                        for j, (b, c, _m) in enumerate(parts) if j != i)}
    return None


def on_side(bg, side: str, smd: bool = False) -> list[str]:
    """The parts on this side: no bare copper, no holes, nothing left out."""
    drilled = {p.ref for p in bg.pads_of() if p.drill is not None}
    padded = {p.ref for p in bg.pads_of()}
    out = []
    for p in bg.placements:
        attrs = set((bg.footprints.get(p["ref"]) or {}).get("attrs") or ())
        if p["side"] != side or p["ref"] not in padded \
                or attrs & {"dnp", "board_only", "virtual"} \
                or {"exclude_from_bom", "exclude_from_pos_files"} <= attrs \
                or _NO_PART_REF.match(p["ref"]) \
                or _COPPER_ONLY.search(p["lib"].rpartition(":")[2]):
            continue
        if smd and ("through_hole" in attrs or "smd" not in attrs
                    and p["ref"] in drilled):
            continue
        out.append(p["ref"])
    return sorted(set(out))


def judge_sides(bg, text: str, over: dict, astray: set
                ) -> tuple[list[dict], list[dict], list[str]]:
    """(findings, the demands judged, what could not be), over every section."""
    vios, seen, left = [], [], []
    told: set = set()
    lines = [(at, said) for at, said in _lines(text, 0) if len(said) <= LONG
             and _SAYS_SIDE.search(said)]
    wants = [(at, said, side_demand(said)) for at, said in lines]
    # the widest demand first: it names every part a narrower one would
    for at, said, want in sorted(wants, key=lambda w: bool(w[2] and w[2]["smd"])):
        if not want:
            if on_side(bg, "back") and _SAYS_PARTS.search(said):
                left.append(f"requirements.md:{at}: names a side of the board in "
                            f"words this check can't read: \"{said[:160]}\"")
            continue
        refs = on_side(bg, want["far"], want["smd"])
        if not refs:
            seen.append({"line": at, "said": said, "empty": want["far"],
                         "smd": want["smd"]})
            continue
        why = None
        if not (want["plain"] and (at, said) not in astray
                and in_place(over, at, drop=_SIDE_WORDS)):
            why = "is no plain demand"
        elif other := next((n for n, s, w in wants if (n, s) != (at, said)
                            and _FAR[want["far"]].search(s)
                            and not _EMPTY.search(s)
                            and not (w and w["far"] == want["far"])), None):
            why = f"is not all: line {other} names the {want['far']} too"
        names = ", ".join(refs[:12]) + (f" and {len(refs) - 12} more"
                                        if len(refs) > 12 else "")
        if why:
            left.append(f"requirements.md:{at}: the parts' side {why}, and the "
                        f"{want['far']} has {names}: \"{said[:160]}\"")
            continue
        seen.append({"line": at, "said": said, "empty": want["far"],
                     "smd": want["smd"]})
        if set(refs) <= told:
            continue
        told |= set(refs)
        vios.append(checklib.violation(
            SCRIPT, "error", tuple(bg.footprints[refs[0]]["at"]),
            "B.Cu" if want["far"] == "back" else "F.Cu", None, refs,
            f"requirements.md:{at} says \"{said[:120]}\", and the {want['far']} of "
            f"the board has {names}. Move {'it' if len(refs) == 1 else 'them'}, or "
            "ask whoever wrote the brief", SOURCE, kind="brief_part_side",
            line=at, side=want["far"], found=len(refs)))
    return vios, seen, left


# ----------------------------------------------------------------- counts

def board_parts(bg) -> dict[str, list[str]]:
    """refdes -> its value and footprint name."""
    return {ref: [str(fp.get("value") or ""),
                  str(fp.get("lib") or "").rpartition(":")[2]]
            for ref, fp in bg.footprints.items()
            if "dnp" not in (fp.get("attrs") or ())}


def rows(path: Path = COUNTS) -> list[dict]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [{"name": r["name"], "named": re.compile(
                 r"\b(?:" + "|".join(filter(None, (r["words"], r.get("also"))))
                 + ")", re.I),
             # up to two plain words between the number and the thing
             "rx": re.compile(_N + r"(?P<adj>(?:(?!(?:wires?|ways?|pins?|leads?)"
                              r"\b)[a-z][\w-]*\s+){0,2}?)(?:" + r["words"]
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


_ADJ = re.compile(r"(?:(?:isolated|differential|separate|independent|individual"
                  r"|identical|universal|analog|sensor|shielded|\d-wire"
                  r"|[KJTNESRB]-type|vertical|horizontal)\s+)*", re.I)
_MPN = re.compile(_N + r"(?P<adj>(?:[a-z]+\s+)?)(?P<pn>[A-Z][A-Z0-9-]*\d[A-Z0-9-]*"
                  r"(?:(?<=-\d)\.\d+)?)"            # AMS1117-3.3
                  r"(?![\w/]|\.\w|\s*(?:mm|V|A|pins?|ways?)\b)")


def valued(parts: dict, pn: str) -> list[str]:
    """The parts whose value starts with this part number."""
    return sorted(r for r, names in parts.items()
                  if names[0].upper().startswith(pn.upper()))


def akin(parts: dict, pn: str) -> list[str]:
    """The parts that may be this one with its voltage written another way:
    AMS1117 at any voltage for AMS1117-3.3, -3V3 or -33; TPS7A02-3.3 or -3V3
    for TPS7A0233, whose last digits could also be no voltage."""
    base = re.sub(r"-(?:\d\.\d+|\dV\d+|\d\d)$", "", pn, flags=re.I)
    names = [base]
    if base == pn and (m := re.fullmatch(r"(.+)(\d)V?(\d)", pn, re.I)):
        names += [f"{m[1]}{sep}{m[2]}{dot}{m[3]}" for sep in ("-", " ", "")
                  for dot in (".", "V")]
    return sorted({r for name in names for r in valued(parts, name)})


def counted(said: str, m: re.Match) -> bool:
    return bool(_ADJ.fullmatch(m["adj"])) and plain(said, m, _COUNT_TAIL)


def judge_counts(parts: dict, table: list[dict], line: int, said: str,
                 there: bool = True) -> tuple[list[dict], list[dict], list[str]]:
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
        refs, kin = valued(parts, m["pn"]), akin(parts, m["pn"])
        if kin and not refs or len(refs) < number(m["n"]) <= len(kin):
            left.append(f"requirements.md:{line}: {number(m['n'])} x {m['pn']}: "
                        f"{', '.join(kin)} may be that part at this or another "
                        f"voltage: \"{said[:160]}\"")
        elif refs:          # a part the design swapped for another is no count
            short(m["pn"], number(m["n"]), len(refs), refs,
                  there and counted(said, m))
    for row in table:
        hits = list(row["rx"].finditer(said))
        if not hits:
            continue
        have, refs, open_ = channels(row, parts)
        wants = [(number(m["n"]), there and counted(said, m)) for m in hits]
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

_CAPPED = (r"(?:up\s+to|at\s+most|max(?:imum)?(?:\s+of)?|under|below|within"
           r"|<=?|\u2264|(?:no|not)\s+(?:more|larger|bigger|wider)\s+than"
           r"|smaller\s+than|fit(?:\s+with)?(?:in)?|(?:not|never)\s+(?:to\s+)?exceed)")
_NAMED = (r"(?:(?:the|finished|outline|board|pcb|size|dimensions?|is|are|has|be"
          r"|must|shall|hard|exactly|layers?|count|stackup|standard|total|overall)"
          r"(?:\s+|$))*")
_BEFORE = re.compile(_NAMED + r"(?P<cap>" + _CAPPED + r"(?:\s+|$))?" + _NAMED, re.I)
_AFTER = re.compile(
    r"\s*(?:(?:outline|board|pcb|size|stackup|FR-?4)\b\s*)*"
    r"(?P<cap>(?:max(?:imum)?|or\s+(?:less|smaller|fewer))\b)?\s*"
    r"(?:" + _SAID_FIRM + r")?\s*", re.I)
# the label or cell before a size or layer count, and any clause before that
_SIZE_LABEL = re.compile(
    r"(?:(?:the|finished|outline|board|pcb|size|dimensions?|mechanical|layers?"
    r"|count|stackup|hard|firm|binding|must|be|is|requirements?|copper|exactly"
    r"|\d+(?:\.\d+)?\s*(?:mm\s*)?[x\u00d7]\s*\d+(?:\.\d+)?\s*mm|\d{1,2}(?=[\s-]*layer)"
    r"|FR-?4)(?:[\s/&-]+|$))*", re.I)
# after it, this says whose size it was: "80 x 50 mm, mounting holes"
_NOT_BOARD = re.compile(r"(?!.*\d).*\b(?:holes?|mounting|connectors?|screws?"
                        r"|terminals?|chip|bus)\b", re.I)
_NAMES_BOARD = re.compile(r"\b(?:outline|board|pcb|size|dimensions|binding)\b", re.I)
_VALUE = {
    "outline": re.compile(
        r"(?<![\w.~x\u00d7-])(?P<a>\d+(?:\.\d+)?)\s*(?:mm)?\s*(?:[x\u00d7]|by)\s*"
        r"(?P<b>\d+(?:\.\d+)?)\s*(?:mm\s*)?(?:(?<=[\dm ])[x\u00d7]\s*"
        r"(?P<c>\d+(?:\.\d+)?)\s*)?(?<=[\dm ])(?:(?<=mm)|(?<=mm )|mm)\b", re.I),
    "layers": re.compile(
        r"(?<![\w.~/-])(?P<n>\d{1,2}|" + "|".join(_NUMS) + r")[\s-]*(?:copper\s+)?"
        r"layers?\b|\blayers?(?:\s+count)?\s*[:=|]?\s*(?:hard\s+)?"
        r"(?P<n2>\d{1,2})\b(?!\s*(?:[-/]|or\b|to\b))", re.I),
    # "1.6 mm FR-4", "1.6 mm thick", "thickness: 1.6 mm +/- 10 %", and a lone
    # "1.6 mm" between commas (read only in a line on layers or FR-4)
    "thickness": re.compile(
        r"(?<![\w.~/\u00d7-])(?<![x\u00d7]\s)(?<!\bby\s)(?P<t>\d+(?:\.\d+)?)\s*mm(?:\s*thick(?:ness)?\b"
        r"|(?=\s*\(?FR-?4\b)|(?<=mm)(?=\s*(?:[,;)|]|\.?\s*$)))"
        r"|\bthickness\s*(?:is|of|[:=|])?\s*(?:hard\s+)?(?P<t2>\d+(?:\.\d+)?)"
        r"\s*mm\b(?:\s*\(?(?:\u00b1|\+/-)\s*\d+(?:\.\d+)?\s*(?:%|mm\b)\)?)?", re.I),
    "corner radius": re.compile(
        r"(?<![\w.~/\u00d7-])(?P<r>\d+(?:\.\d+)?)\s*mm\s*(?:(?:corner|outline)\s+)?"
        r"(?:radius|radii|rounded\s+corners?)\b(?:\s+(?:(?:on|at|the|all|four|4|each"
        r"|every)\s+)*corners?\b)?"
        r"|\b(?:(?:board|outline)\s+)?corners?\s+(?:(?:are|is|must\s+be|shall\s+be"
        r"|have|with)\s+)?(?:an?\s+)?(?:rounded|radius(?:ed)?|radii)\s*(?:at|to|with|by"
        r"|is|of|[:=|])?\s*(?:an?\s+)?(?P<r2>\d+(?:\.\d+)?)\s*mm\b"
        r"(?:\s+(?:corner\s+)?radius\b)?", re.I)}
_ON_STACKUP = re.compile(r"\blayers?\b|\bFR-?4\b|\bstack-?up\b", re.I)
_ON_CORNERS = re.compile(r"\bcorners?\b", re.I)
_ROUND_LABEL = re.compile(r"(?:(?:rounded|corners?|radius|radii|board|outline|pcb|the"
                          r"|all|four)(?:\s+|$))*", re.I)


def _names_it(kind: str, cell: str) -> bool:
    """Whether a clause before a value can name it, or is another fact of the
    bare board ("2 layers, 1.6 mm FR4, 3 mm corner radius")."""
    return bool(_SIZE_LABEL.fullmatch(cell) or _CAP_ASIDE.fullmatch(cell)
                or kind == "corner radius" and _ROUND_LABEL.fullmatch(cell)
                or any(_VALUE[k].fullmatch(re.sub(r"\s*\(?FR-?4\)?$", "", cell))
                       for k in ("thickness", "corner radius"))
                or kind in ("thickness", "corner radius")
                and _FINISHED.fullmatch(cell))


_FINISHED = re.compile(r"(?:(?:\d+(?:\.\d+)?\s*oz|copper|ENIG|HASL|OSP|lead-free"
                       r"|green|black|white|blue|red|FR-?4|solder-?\s?mask)(?:\s+|$))*",
                       re.I)


def _on_the_board(piece: str, there: bool) -> bool:
    """Whether this line plainly gives the board's layers or corner radius. A
    size that opens it is the board's then, named or not: "100 x 30 mm, corners
    rounded at 4 mm radius, 2 layers"."""
    return any(how == "plain" for kind in ("layers", "corner radius")
               for how, _ in _stated(kind, piece, there))


def _stated(kind: str, piece: str, there: bool = True) -> list[tuple[str, object]]:
    """(plain | cap | unclear, value) for each size, layer count, thickness or
    corner radius here."""
    out, parts = [], clauses(piece)
    if kind == "thickness":             # "Outline 90 x 60 x 1.6 mm"
        thirds = [float(m["c"] or 0) for m in _VALUE["outline"].finditer(piece)]
        out += [(how, c) for (how, _), c in zip(_stated("outline", piece, there), thirds)
                if 0 < c <= THICK_MM]
        if not re.search(r"\bthick", piece, re.I) and not _ON_STACKUP.search(piece):
            return out
    if kind == "corner radius" and not _ON_CORNERS.search(piece):
        return out
    for m in _VALUE[kind].finditer(piece):
        v = (float(m["a"]), float(m["b"])) if kind == "outline" else \
            number(m["n"] or m["n2"]) if kind == "layers" else \
            float(next(g for g in m.groups() if g))
        # "0.15 mm, 2 layers" is a track, "0.11 mm thick" a flex board
        if kind == "thickness" and not (0 if re.search("thick", piece, re.I)
                                        else THIN_MM) <= v <= THICK_MM:
            continue
        i = next(i for i, (_, z, _m) in enumerate(parts) if m.start() <= z)
        a, z = parts[i][0], max(m.end(), next(
            z for _, z, _m in parts if m.end() <= z))
        before = _BEFORE.fullmatch(bare(piece[a:m.start()]))
        after = _AFTER.fullmatch(re.sub(r"[\[\].]", " ", piece[m.end():z]))
        # what names it: this clause, or the label or table cell before it
        first = i
        while first and parts[first - 1][2] in (":", "|"):
            first -= 1
        name = piece[parts[first][0]:z]
        solid = kind == "outline" and float(m["c"] or 0) > THICK_MM
        cells = [(b < a, bare(piece[b:c])) for b, c, _ in parts if not a <= b < z]
        ok = (there and before and after and not solid
              and all(_names_it(kind, c) if first_
                      else not _NOT_BOARD.match(c) for first_, c in cells)
              and not _DOUBT.search(piece)
              and rest_known(piece, a, z, cap=True)
              and (kind != "outline" or _NAMES_BOARD.search(name)
                   or i == 0 and _on_the_board(piece, there)))
        out.append(("unclear" if not ok else "cap" if before["cap"]
                    or after["cap"] or any(
                        _CAP_ASIDE.fullmatch(bare(piece[b:c]))
                        for b, c, _ in parts) else "plain", v))
    return out


def corner_radii(outline) -> list[tuple[tuple[float, float], float | None]]:
    """(corner, radius) of the four corners of a board that is about a
    rectangle: 0 for a square one, None for one that is neither square nor
    round. Empty for any other shape. Measured on the outline, so lines and
    arcs, a rounded rectangle and a polygon read the same."""
    boxed = box(*outline.bounds)
    if outline.area < RECT_FILL * boxed.area:
        boxed = outline.minimum_rotated_rectangle
        if outline.area < RECT_FILL * boxed.area:
            return []
    at = list(boxed.exterior.coords)[:4]
    out: list = []
    for i, corner in enumerate(at):
        r = outline.distance(Point(corner)) / (math.sqrt(2) - 1)
        if r < 0.05:
            out.append((corner, 0.0))
            continue
        # a round corner lacks (1 - pi/4) r^2 of its r x r square; a cut or a
        # notch as far from the corner lacks a fifth less
        ends = [[corner[k] + (p[k] - corner[k]) * r / math.dist(p, corner)
                 for k in (0, 1)] for p in (at[i - 1], at[(i + 1) % 4])]
        far = [ends[0][k] + ends[1][k] - corner[k] for k in (0, 1)]
        square = Polygon([corner, ends[0], far, ends[1]])
        gone = square.difference(outline).area / r ** 2
        out.append((corner, r if abs(gone / (1 - math.pi / 4) - 1) < 0.1 else None))
    return out


def _say(kind: str, value) -> str:
    if kind == "thickness":
        return f"{value:g} mm thick"
    if kind == "corner radius":
        return f"{value:g} mm corner radius" if value else "square corners"
    return reqtrace._say(kind, value)


def judge_facts(bg, text: str, over: dict, astray: set) -> tuple[list[dict], dict, list[str]]:
    body, line = reqtrace.section(text, 5)
    x0, y0, x1, y1 = bg.outline.bounds
    ring = list(bg.outline.minimum_rotated_rectangle.exterior.coords)
    sides = sorted(Point(a).distance(Point(b)) for a, b in zip(ring[:2], ring[1:3]))
    shapes = [sorted((x1 - x0, y1 - y0)), sides]
    has = {"outline": (round(x1 - x0, 2), round(y1 - y0, 2)),
           "layers": len(bg.copper_layers),
           "thickness": round(bg.thickness, 3), "corner radius": None}
    tol = reqtrace.SIZE_TOL_MM
    corners: list = []

    def fits(kind, how, v):
        if kind == "thickness":
            return abs(v - has[kind]) <= BOARD_TOL_MM or how == "cap" and has[kind] <= v
        if kind == "corner radius":
            return all(abs(r - v) <= RADIUS_TOL_MM or how == "cap" and r <= v
                       for _, r in corners)
        if kind == "layers":
            return has[kind] == v or how == "cap" and has[kind] <= v
        a, b = sorted(v)
        return any(w <= a + tol and h <= b + tol
                   and (how == "cap" or w >= a - tol and h >= b - tol)
                   for w, h in shapes)

    vios, seen, left = [], {}, []
    for kind, value in has.items():
        got = [g for at, piece in _lines(body, line) if len(piece) <= LONG
               for g in _stated(kind, piece, in_place(over, at, True)
                                and (at, piece) not in astray)]
        if not got:
            # a brief may give these under another heading ("7. Assembly"):
            # too loose to fail a board on, so a mismatch goes to the reviewer
            far = [(at, v) for at, piece in _lines(text, 0)
                   if kind in ("layers", "thickness") and len(piece) <= LONG
                   for _, v in _stated(kind, piece)]
            if far and not any(fits(kind, "plain", v) for _, v in far):
                left.append(f"requirements.md:{far[0][0]}: says {_say(kind, far[0][1])}, "
                            f"outside section 5, and the board is {_say(kind, value)}")
            continue
        if kind == "corner radius":
            corners = corner_radii(bg.outline)
            if not corners or any(r is None for _, r in corners):
                left.append(f"requirements.md:{line}: section 5 gives a corner radius, "
                            "and the board's corners are neither square nor round")
                seen[kind] = None
                continue
            # what to name when the brief is missed: the corner furthest off
            value = max((round(r, 2) for _, r in corners),
                        key=lambda r: min(abs(r - v) for _, v in got))
        seen[kind] = value
        firm = [g for g in got if g[0] != "unclear"]
        if any(fits(kind, how, v) for how, v in firm or got):
            continue
        said = " or ".join(dict.fromkeys(
            ("at most " if how == "cap" else "") + _say(kind, v)
            for how, v in firm or got))
        is_ = "has" if kind == "corner radius" else "is"
        if not firm or any(fits(kind, "plain", v) for how, v in got
                           if how == "unclear"):
            left.append(f"requirements.md:{line}: section 5 mentions {said} and "
                        f"the board {is_} {_say(kind, value)}")
            continue
        at = next(([round(x, 2) for x in c] for c, r in corners
                   if round(r, 2) == value), None) if kind == "corner radius" else None
        vios.append(checklib.violation(
            SCRIPT, "error", at, None, None, [],
            f"the board {is_} {_say(kind, value)}, and requirements.md "
            f"section 5 (line {line}) says {said}", SOURCE,
            kind="brief_fact_off", fact=kind, line=line))
    return vios, seen, left


def _fab_stated(piece: str, there: bool = True) -> list[tuple[bool, str, object]]:
    """(plain, kind, value) for each copper weight, finish and laminate here."""
    piece = brief_fab.trim(piece)
    parts = clauses(piece)
    cells = [bare(piece[a:z]) for a, z, _ in parts]
    sure = there and not _DOUBT.search(piece)
    out = []
    for i, cell in enumerate(cells):
        first = i
        while first and parts[first - 1][2] in (":", "|"):
            first -= 1
        got = brief_fab.values(cell, " ".join(cells[first:i]), piece)
        ok = got and sure and brief_fab.whole(cell) and all(
            brief_fab.whole(c) or (_names_it("thickness", c) if j < i else
                                   _ASIDE.fullmatch(c) and not _NOT_BOARD.match(c))
            for j, c in enumerate(cells) if j != i)
        out += [(bool(ok and clear), kind, v) for kind, v, clear in got]
    return out


def judge_fab(pcb: Path, text: str, over: dict, astray: set
              ) -> tuple[list[dict], dict, list[str]]:
    """The board file's copper weight, finish and laminate against the brief's."""
    body, first = reqtrace.section(text, 5)
    own = {(at, piece) for at, piece in _lines(body, first)}
    said: dict[str, list] = {k: [] for k in brief_fab.KINDS}   # (firm, in 5, line, value)
    vios, seen, left = [], {}, []
    for at, piece in _lines(text, 0):
        if len(piece) > LONG:
            continue
        mine = (at, piece) in own
        # outside section 5 it is only ever listed, whatever heading it is under
        got = _fab_stated(piece, (not mine or in_place(over, at, True))
                          and (at, piece) not in astray)
        for ok, kind, v in got:
            said[kind].append((ok, mine, at, v))
        if mine and not got and brief_fab.TOPIC.search(piece):
            left.append(f"requirements.md:{at}: names copper, finish or laminate in "
                        f"words this check can't read: \"{piece[:160]}\"")
    asked = {k: [g for g in got if g[0]] for k, got in said.items()}
    have = brief_fab.on_board(pcb)
    if have is None:
        if any(asked.values()):
            line = min(g[2] for got in asked.values() for g in got)
            left.append(f"requirements.md:{line}: the board file has no stackup, so the "
                        "copper, finish and material aren't judged")
        return vios, seen, left
    for kind, all_ in said.items():
        firm = [g for g in asked[kind] if g[1]] or asked[kind]
        if kind == "inner copper" and have["layers"] <= 2 or not all_:
            continue
        line, mine = (firm or all_)[0][2], (firm or all_)[0][1]
        want = [g[3] for g in firm]
        words = " or ".join(dict.fromkeys(
            brief_fab.say(kind, v) for v in want or [g[3] for g in all_]))
        if have[kind] is None:
            if firm:
                raw = have["raw"].get(kind)
                left.append(f"requirements.md:{line}: says {words}, and the board file "
                            + (f"gives its {kind} as \"{raw}\", which this check "
                               "doesn't know" if raw else f"gives no {kind}"))
            continue
        if firm and mine:
            seen[kind] = brief_fab.plain_value(kind, have[kind])
        if brief_fab.fits(kind, have[kind], want or [g[3] for g in all_]):
            if kind == "finish" and have[kind] == ("HASL", None) and \
                    not any(v == ("HASL", None) for v in want) and want:
                left.append(f"requirements.md:{line}: says {words}, and the board file "
                            f"says \"{have['raw'][kind]}\", without a word on lead: the "
                            "order has to say it")
            continue
        found = brief_fab.say_board(kind, have[kind], have["raw"])
        if not firm or brief_fab.fits(kind, have[kind], [g[3] for g in all_]):
            # no plain demand, or a later line may have changed it
            if firm or mine or any(g[1] for g in all_):
                left.append(f"requirements.md:{line}: says {words}, and the board file "
                            f"gives {found}: " + (
                                "the brief names that elsewhere too" if firm else
                                "no plain demand"))
            continue
        if not mine:
            left.append(f"requirements.md:{line}: says {words}, outside section 5, and "
                        f"the board file gives {found}")
            continue
        if kind == "finish" and not fabmaterial.finish_decided(have["raw"][kind]):
            left.append(f"requirements.md:{line}: says {words}, and the board file "
                        f"says \"{have['raw'][kind]}\", which counts as not chosen yet: "
                        "the order takes the finish from quote.json")
            continue
        off = have[kind][0][0] if kind.endswith("copper") and len(have[kind]) == 1 else None
        vios.append(checklib.violation(
            SCRIPT, "error", None, off, None, [],
            f"the board file gives {found}, and requirements.md section 5 (line "
            f"{line}) says {words}. The order follows the board file", SOURCE,
            kind="brief_fact_off", fact=kind, line=line))
    return vios, seen, left


# a line on one of these with a number must be judged or listed, never dropped
_TOPICS = {
    "mounting holes": re.compile(r"\bholes?\b|\bmounting\b|\bstand-?offs?\b"
                                 r"|\bfix(?:ings?|ation)\b|\bM\d\b.*\bcorners?\b"
                                 r"|\bcorners?\b.*\bM\d\b", re.I),
    "outline": re.compile(r"\b(?:outline|(?:board|pcb)\s+size|size|dimensions?|wide"
                          r"|width|height|length|tall|diameter|(?:round|square)\s+board)\b"
                          r"|\bmm\s*\([WHLD]\)|\b\d+(?:\.\d+)?"
                          r"\s*(?:mm\s*)?[x\u00d7*]\s*\d", re.I),
    "layers": re.compile(r"\blayers?\b|\bplanes\b|\bstack-?up\b|\b\d{1,2}L\b", re.I),
    "thickness": re.compile(r"\bthickness\b|\b(?:board|pcb)\b.*\bthick\b", re.I),
    "corner radius": re.compile(
        r"(?=.*(?<!-)\bcorners?\b).*\b(?:radius(?:ed)?|radii|rounded)\b", re.I)}
_ANY_NUMBER = re.compile(r"\d|\b(?:" + "|".join(_NUMS) + r"|quad|each|every)\b",
                         re.I)


_PN = re.compile(r"(?<![\w-])[A-Z][A-Z0-9-]{4,}(?:(?<=-\d)\.\d+)?(?![\w-])")
_SOME = re.compile(r"(?<![\w.,/+-])(?:(?!1\b)\d{1,2}|(?!one\b)(?:" + "|".join(_NUMS)
                   + r")|quad)(?:(?=[x\u00d7])|\b)(?![.,]\d|\s*(?:%|\u00b0"
                   r"|[mkun\u00b5]?[VAWFHs]\b|mm\b|C\b"
                   r"|[kM]?Hz\b|k?bps\b|bits?\b|pins?\b|ohms?\b|[kM]\b))", re.I)


def unread(said: str, table: list[dict], facts: dict, parts: dict) -> list[str]:
    """What a line names beside a number, in no form this script reads. The
    size and layers of section 5 are read there: `facts` holds what it found."""
    if not _ANY_NUMBER.search(said):
        return []
    out = []
    held = hole_demands(said)
    if _TOPICS["mounting holes"].search(said) and not held:
        out.append("mounting holes")
    size = _APART.sub(" ", said) if held else said
    out += [k for k in ("outline", "layers", "thickness", "corner radius") if _TOPICS[k].search(size)
            and k not in facts and not re.match(r"\s*#", said)]
    out += [row["name"] for row in table if row["named"].search(said)
            and not row["rx"].search(said)]
    read = {m["pn"].upper() for m in _MPN.finditer(said)}
    rest = bare(_PN.sub(" ", said))
    if _SOME.search(rest):
        out += [pn for pn in dict.fromkeys(_PN.findall(said))
                if pn not in read and re.search(r"\d", pn)
                and akin(parts, pn)]
    return out


def judge_volts(bg, pcb: Path, text: str) -> tuple[list[dict], list[dict], list[str]]:
    """The input volts on the silk against the brief's."""
    plain = _ABBREV.sub(r"\1 ", text)
    want = brief_volts.asked(plain, _DOUBT)
    raw = pcb.read_text(encoding="utf-8")
    # reading a board's ink takes as long as loading it: only for a print
    # with volts in it
    if not any(brief_volts.may_be_label(t) for t in re.findall(
            r'\((?:gr_text|fp_text\s+\w+|property\s+"[^"]*")\s+"((?:[^"\\]|\\.)*)"', raw)):
        return [], [], []
    import check_silk
    silks = check_silk.parse_silk(sexpdata.loads(raw))
    bad, seen, left = (brief_volts.judge(bg, want, silks)
                       if want["firm"] or want["loose"] or want["ones"] else ([], [], []))
    more, open_ = print_values.against_brief(
        plain, _DOUBT, silks, want, lambda s: brief_volts._nearest(bg, s))
    return [checklib.violation(
        SCRIPT, "error", b["pos"], None, None, [],
        f"\"{b['text']}\" is printed on the {b['side']}, and requirements.md (line "
        f"{b['line']}) gives the input as {b['brief'][0]:g} to {b['brief'][1]:g} V. Whoever "
        "wires the board goes by the print", SOURCE, kind="brief_volts_label",
        text=b["text"], printed=b["volts"], brief=b["brief"], line=b["line"])
        for b in bad] + [checklib.violation(
            SCRIPT, "error", m["pos"], None, None, [],
            f"\"{m['text']}\" is printed on the {m['side']}, and requirements.md (line "
            f"{m['line']}) {m['msg']}", SOURCE, kind=m["kind"], line=m["line"],
            text=m["text"], **{k: m[k] for k in ("printed", "brief") if k in m})
            for m in more], seen, left + open_


def judge_keyed(bg, pcb: Path, text: str) -> tuple[list[dict], list[dict], list[str]]:
    """The headers the brief wants keyed, each against the one on the board."""
    lines = [(n, s) for n, s in _lines(text, 1) if len(s) <= LONG]
    if not any(brief_keyed.asked(s, _DOUBT) for _, s in lines):
        return [], [], []
    bad, seen, left = brief_keyed.find(
        sexpdata.loads(pcb.read_text(encoding="utf-8")), lines, _DOUBT,
        lambda ref: [(p.number, p.net, p.center[0], p.center[1])
                     for p in bg.pads_of(ref=ref) if p.number],
        check_mate_pins.hazard, check_mate_pins.is_supply)
    return [checklib.violation(
        SCRIPT, "error", b["pos"], None, None, [b["ref"]], b["msg"], SOURCE,
        kind="brief_header_unkeyed", line=b["line"], asked=b["asked"],
        turned=b["turned"]) for b in bad], seen, left


# ------------------------------------------------------------------ notes

_SIDE_COUNT = re.compile(
    _N + r"(?:parts|components|footprints)\s+(?:(?:are|sit)\s+)?(?:now\s+)?"
    r"(?:placed\s+|mounted\s+)?(?:on|at)\s+the\s+(?:bottom|back)\b"
    r"(?:[\s-]+(?:side|layer))?"
    r"|\b(?:bottom|back)(?:[\s-]side)?(?:\s+(?:has|holds|carries))?\s*:?\s*"
    + _N.replace("?P<n>", "?P<n2>") + r"(?:parts|components|footprints)\b", re.I)
_OPEN = re.compile(
    _N + r"(?P<what>connections?|nets?|airwires?)\s+"
    r"(?:(?:(?:are|is)\s+)?(?:still\s+|yet\s+)?(?:open|unrouted|not\s+(?:yet\s+)?"
    r"routed(?:\s+yet)?)|(?:(?:are|is)\s+still|still|remain)\s+unconnected"
    r"|remain\s+(?:open|unrouted)|(?:have|has)\s+not\s+been\s+routed(?:\s+yet)?)\b"
    r"|" + _N.replace("?P<n>", "?P<n2>")
    + r"(?:open|unrouted)\s+(?P<what2>connections?|nets?|airwires?)\b", re.I)
# all that may stand before and after the number in a sentence on the present
_NOTE_LEAD = re.compile(
    r"(?:there\s+(?:are|is)|the\s+(?:board|pcb)(?:\s+(?:has|have))?|the|this\s+"
    r"board\s+has|still|now|all|status:|routing:|board:|\s)*", re.I)
_NOTE_TAIL = re.compile(
    r"\s*(?:on\s+(?:the|this)\s+board\s*)?(?:,?\s*so\s+(?:it|(?:the|this)\s+board)\s+"
    r"(?:is\s+not|isn't)\s+(?:yet\s+)?(?:ready|done|finished|complete)(?:\s+yet)?"
    r"(?:\s+for\s+(?:the\s+)?(?:fab|order|release|review))?)?"
    r"\s*[.;]?\s*", re.I)
# the next sentence tells what became of it
_UNDONE = re.compile(r"\b(?:then|later|since|afterwards?|moved|closed|fixed"
                     r"|joined|routed)\b", re.I)
# the headings a count of today may stand under. A date, "Problems met" or any
# other words may head a story, so the count is listed.
_NOW = re.compile(
    r"(?:(?:the|and|of|design|notes?|status|state|current(?:ly)?|present|now|today"
    r"|board|pcb|layout|routing|routed|placement|parts?|components?|bottom|back"
    r"|side|open|connections?|nets?|overview|summary|facts|as\s+built|what|is"
    r"|known|issues?|risks?|choices|still|remaining|to\s?do|left)[\s,&/-]*)*", re.I)
# a heading over the story of the work, not the state of the board
_STORY = re.compile(r"\b(?:round|log|history|draft|before|earlier|rev\w*|first"
                    r"|previous\w*|old|change\w*|pass|v\d+|attempts?|lessons?)\b",
                    re.I)
_TRIP = re.compile(
    r"\b(?P<what>trip(?:s|\s+(?:point|temperature|threshold|value))?"
    r"|cut-?(?:out|off)(?:\s+(?:point|temperature|threshold))?"
    r"|over-?temperature\s+(?:limit|threshold))\s*(?:[:=]|\bis\b|\bat\b|\bof\b"
    r"|\bset\s+(?:to|at)\b|\s)\s*(?:(?:is|at|to|set|about|the)\s+)*"
    r"(?P<t>\d{2,4}(?:\.\d+)?)\s*(?:\u00b0|deg\w*)?\s*C\b", re.I)
# a value the notes give for another case, and not as the trip point
_OTHER_CASE = re.compile(r"\b(?:late|early|example|e\.g|at\s+-?\d+\s*C\s+"
                         r"(?:ambient|at)|instead|other\s+limits?|values?\s+for"
                         r"|warn\w*|zones?|hysteresis|falling|rising|resets?"
                         r"|re-?arm\w*)\b", re.I)


def stated_now(piece: str, m: re.Match, heads: list[str], after: str,
               leads: list[str]) -> bool:
    """Whether the sentence gives the number as the board's present state, and
    says nothing else."""
    return bool(_NOTE_LEAD.fullmatch(bare(piece[:m.start()]))
                and _NOTE_TAIL.fullmatch(piece[m.end():])
                and not _UNDONE.search(after)
                and not any(_STORY.search(h) for h in heads)
                and all(_NOW.fullmatch(bare(h).replace("*", " ").strip(" :"))
                        for h in heads[1:] + leads))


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
    heads: list[str] = [""]         # the title, then each heading we are under
    text = re.sub(r"(?m)^(\s*#+)\s*\d+(?:\.\d+)*[.)]?\s", r"\1 ", headed(text))
    over = above(text)
    pieces = list(doctext.sentences(_ABBREV.sub(r"\1 ", text)))
    for (line_at, piece), after in zip(pieces, [p for _, p in pieces[1:]] + [""]):
        if (h := re.match(r"\s*(#+)\s*(.*)", piece)):
            level = len(h[1])
            heads = (heads + [""] * level)[:level] + [h[2].strip()] \
                if level > 1 else [h[2].strip()]
        if len(piece) > LONG:
            left.append(f"{name}:{line_at(0)}: too long to read: "
                        f"\"{' '.join(piece[:160].split())}\"")
            continue
        leads = over.get(line_at(len(piece) - len(piece.lstrip())), ([], []))[1]
        for m in _SIDE_COUNT.finditer(piece):
            have, line = len(bottom_parts(bg)), line_at(m.start())
            n = number(m["n"] or m["n2"])
            if n != have and not stated_now(piece, m, heads, after, leads):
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
            n, line = number(m["n"] or m["n2"]), line_at(m.start())
            if not n:
                continue
            if not stated_now(piece, m, heads, after, leads):
                left.append(f"{name}:{line}: {n} {m['what'] or m['what2']} open, in passing: "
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
        text = re.sub(r"(?<=\d)( ?)\*(?= ?\d)", "\\1\u00d7", text)     # 80*50 mm
        parts, table, over = board_parts(bg), rows(), above(text)
        astray = after_other(text)
        lines, numbered = demands(text)
        holes, shape = [], bg.outline.area > 0
        if shape:
            holes = check_mounting.mounting_holes(bg)
            found, seen["facts"], open_ = judge_facts(bg, text, over, astray)
            vios += found
            left += open_
        else:
            left.append("the board has no outline, so its size and holes aren't "
                        "judged")
        found, more_facts, open_ = judge_fab(pcb, text, over, astray)
        vios += found
        left += open_
        if more_facts:
            seen.setdefault("facts", {}).update(more_facts)
        if not numbered:
            left.append("requirements.md has no numbered section 1, 2 or 5, so "
                        "its size isn't judged")
        seen["mounting_holes"] = [[h["ref"], *h["at"]] for h in holes]
        found, sides, open_ = judge_sides(bg, text, over, astray)
        vios += found
        left += open_
        seen["part_sides"] = [{k: v for k, v in s.items() if k != "said"}
                              for s in sides]
        found, seen["input_labels"], open_ = judge_volts(bg, pcb, text)
        vios += found
        left += open_
        found, keyed, open_ = judge_keyed(bg, pcb, text)
        vios += found
        left += open_
        if keyed:
            seen["keyed_headers"] = keyed
        wants: list[dict] = []
        judged: dict = {(s["line"], s["said"]): ["parts' side"] for s in sides}
        for line, said in lines:
            if len(said) > LONG:
                left.append(f"requirements.md:{line}: too long to read: "
                            f"\"{said[:160]}\"")
                continue
            there = (line, said) not in astray
            for h in hole_demands(said) if shape else ():
                judged.setdefault((line, said), []).append("mounting holes")
                if h["plain"] and there and in_place(over, line, True):
                    wants.append({**h, "line": line, "text": said})
                elif len(holes) < h["n"]:
                    left.append(f"requirements.md:{line}: {h['n']} mounting "
                                "holes is no plain demand, and the board has "
                                f"{len(holes)}: \"{said[:160]}\"")
                elif h["corner"]:
                    left.append(f"requirements.md:{line}: corner holes in words "
                                "this check can't read, so their places aren't "
                                f"judged: \"{said[:160]}\"")
            more, counted, open_ = judge_counts(parts, table, line, said,
                                                there and in_place(over, line))
            for what in unread(said, table, seen.get("facts") or {},
                               parts):
                left.append(f"requirements.md:{line}: names {what} in words this "
                            f"check can't read: \"{said[:160]}\"")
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
            want["placed"] = any(h["placed"] for h in same)
            if any(h["screw"] and want["screw"] and h["screw"][1]
                   != want["screw"][1] for h in wants):
                total = sum({h["screw"][1]: h["n"] for h in wants
                             if h["screw"]}.values())
                if len(holes) < total:
                    left.append(f"requirements.md:{want['line']}: holes for "
                                f"different screws, {total} in all, and the "
                                f"board has {len(holes)}")
            tight = [h for h in holes if want["screw"]
                     and h["drill_mm"] < float(want["screw"][1])]
            if tight:
                left.append(f"requirements.md:{want['line']}: an M"
                            f"{want['screw'][1]} screw doesn't pass a "
                            f"{min(h['drill_mm'] for h in tight):g} mm hole ("
                            f"{len(tight)} of them)")
            for k in ("edge_mm", "apart"):
                want[k] = next((h[k] for h in same if h[k]), None)
            more, why = judge_holes(bg, holes, want, want["line"], want["text"])
            vios += more
            if why:
                left.append(f"requirements.md:{want['line']}: corner holes: {why}")
            seen["hole_demand"] = {k: want[k] for k in
                                   ("n", "corner", "edge_mm", "apart", "line")}
        for line, said in hard_lines(text):
            did = ", ".join(dict.fromkeys(judged.get((line, said), ())))
            left.append(f"requirements.md:{line}"
                        + (f" (only its {did} judged)" if did else "")
                        + f": {said[:LONG]}"
                        + (" [cut]" if len(said) > LONG else ""))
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
        or seen.get("hole_demand") or seen.get("part_sides") \
        or seen.get("input_labels")
    return checklib.report(
        SCRIPT, pcb, vios, checked=[seen], not_judged=left,
        nothing_to_judge=None if judged else
        "no requirements.md or notes with a number this check can hold to the "
        "board"), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

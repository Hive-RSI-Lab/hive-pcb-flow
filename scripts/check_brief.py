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

Findings:

  brief_hole_missing (error, one per corner, or one for the count) "4 x M3
                     corner holes" or "mounting holes at the corners", and a
                     corner of the outline has no mounting hole in reach. In
                     reach is the edge distance the brief gives plus
                     CORNER_TOL_MM, else CORNER_MM or a fifth of the side,
                     whichever is less, on both axes. Without "corner" only
                     the number of holes is judged.
  brief_part_count   (error) fewer on the board than the brief asks for: a
                     named part ("four MAX31856"), or a channel or connector
                     of reference/brief_counts.yaml ("4 type-K inputs").
  brief_fact_off     (error) the outline or the number of copper layers is
                     none of those section 5 allows. A size the brief calls a
                     target, soft, about or RELAXABLE is not judged.
  notes_count_off    (error) the notes say how many parts are on the bottom
                     side, or that connections are still open, and the board
                     says otherwise. Connections are judged only against a
                     board with every net joined.
  notes_two_values   (warning) one notes file gives two temperatures for the
                     same trip point, cutout or limit.

More than the brief asks for passes. A sentence that is optional, ASSUMED,
about a later version or only a target is not a demand. Every HARD line this check
could not hold to the board is in `not_judged`, with the board's own facts
beside it in `checked`, for the verify reviewer to read: it is never passed
in silence.

Requirements are <workspace>/requirements.md, or --requirements. Notes are the
markdown files in the workspace root and docs/, and *design-notes*.md one or
two folders above a workspace that is the only one there.

CLI: --pcb board.kicad_pcb [--requirements F] [--notes F ...]
     [--out report.json]   exit 0 pass / 1 violations / 2 error (SPEC 6).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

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

CORNER_MM = 10.0        # a "corner" hole's centre, from each edge
CORNER_FRAC = 0.2       # and at most this much of the side
CORNER_TOL_MM = 1.0     # over an edge distance the brief gives
RECT_FILL = 0.9         # an outline this full of its box has four corners
TEMP_TOL = 0.003        # 1298 C is 1300 C

_NUMS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
         "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12}
_N = (r"(?<![\w.,/+-])(?P<n>\d{1,3}|" + "|".join(_NUMS) + r")"
      r"\s*(?:[x\u00d7]\s*|(?:pcs|off)\s+)?")
_HARD = re.compile(r"\bHARD\b|\bmust\b|\bshall\b")
# a sentence that asks for nothing on this board
_SOFT = re.compile(
    r"\b(?:optional(?:ly)?|nice\s+to\s+have|DNP|not\s+fitted|unpopulated|future"
    r"|later\s+(?:rev\w*|version)|next\s+rev\w*|up\s+to|at\s+most|max(?:imum)?"
    r"|or\s+fewer|could|might|if|instead\s+of|rather\s+than|not\s+needed"
    r"|no\s+need|external|off-board|per\s+(?:channel|board|unit))\b", re.I)

# anywhere in the sentence: a wish or the agent's own guess, not a demand
_WISH = re.compile(r"\b(?:ASSUMED|RELAXABLE|SOFT|soft|preference|optional"
                   r"|acceptable|about|roughly|approx\w*|target(?:s|ed)?"
                   r"|as\s+small\s+as|no\s+HARD)\b")


def number(word: str) -> int:
    return _NUMS.get(word.lower()) or int(word)


def demands(text: str):
    """(line, sentence) of requirements sections 1, 2 and 5."""
    for n in (1, 2, 5):
        body, first = reqtrace.section(text, n)
        for line_at, piece in doctext.sentences(body):
            lead = len(piece) - len(piece.lstrip())
            yield first + line_at(lead), " ".join(piece.split())


# ------------------------------------------------------------------ holes

_HOLES = re.compile(
    _N + r"(?P<m>M\d(?:\.\d)?\s+)?(?P<what>(?:[\w./-]+\s+){0,3}?holes?)\b",
    re.I)
_IS_MOUNT = re.compile(r"mount|corner|screw|\bM\d", re.I)
_CORNER = re.compile(r"\bcorners?\b", re.I)
_FROM_EDGE = re.compile(r"(\d+(?:\.\d+)?)\s*mm\s+(?:in\s+)?from\s+"
                        r"(?:each|the|both|every|board)?\s*(?:board\s+)?edges?",
                        re.I)


def hole_demand(said: str) -> dict | None:
    for m in _HOLES.finditer(said):
        near = said[m.start():m.end() + 40]
        if not _IS_MOUNT.search(near) or _SOFT.search(said[:m.end()]):
            continue
        edge = _FROM_EDGE.search(said)
        return {"n": number(m["n"]), "corner": bool(_CORNER.search(near)),
                "edge_mm": float(edge[1]) if edge else None}
    return None


def corner_misses(bg, holes: list[dict], edge_mm: float | None) -> list[dict]:
    """The corners of the outline's box with no hole in reach."""
    x0, y0, x1, y1 = bg.outline.bounds
    reach = [edge_mm + CORNER_TOL_MM if edge_mm
             else min(CORNER_MM, CORNER_FRAC * side)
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
        for c in corner_misses(bg, holes, want["edge_mm"]):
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
            for ref, fp in bg.footprints.items()}


def rows(path: Path = COUNTS) -> list[dict]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [{"name": r["name"],
             # up to two plain words between the number and the thing
             "rx": re.compile(_N + r"(?:[a-z][\w-]*\s+){0,2}?(?:" + r["words"]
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
                  r"(?![\w./]|\s*(?:mm|V|A|pins?|ways?)\b)")


def judge_counts(parts: dict, table: list[dict], line: int, said: str
                 ) -> tuple[list[dict], list[dict], list[str]]:
    """(findings, what was counted, what could not be)."""
    vios, seen, left = [], [], []

    def short(name, want, have, refs):
        seen.append({"line": line, "what": name, "wanted": want,
                     "found": have, "refs": refs})
        if have < want:
            if _WISH.search(said):
                left.append(f"requirements.md:{line}: {want} x {name} is not "
                            f"firm, and the board has {have}")
                return
            vios.append(checklib.violation(
                SCRIPT, "error", None, None, None, refs,
                f"requirements.md:{line} asks for {want} x {name} and the "
                f"board has {have} ({', '.join(refs)}): \"{said[:120]}\"",
                SOURCE, kind="brief_part_count", line=line, what=name,
                wanted=want, found=have))

    for m in _MPN.finditer(said):
        if len(m["pn"]) < 5 or _SOFT.search(said[:m.end()]):
            continue
        refs = sorted(r for r, names in parts.items()
                      if names[0].upper().startswith(m["pn"].upper()))
        if refs:            # a part the design swapped for another is no count
            short(m["pn"], number(m["n"]), len(refs), refs)
    for row in table:
        m = row["rx"].search(said)
        if not m or _SOFT.search(said[:m.end()]):
            continue
        have, refs, open_ = channels(row, parts)
        want = number(m["n"])
        if open_ or not refs:
            left.append(f"requirements.md:{line}: {want} x {row['name']}: "
                        + (f"{', '.join(open_)} serves a number this check "
                           "can't read" if open_ else
                           "no part on the board that this check knows"))
            continue
        short(row["name"], want, have, refs)
    return vios, seen, left


# ------------------------------------------------------------ size, layers

def judge_facts(bg, text: str) -> tuple[list[dict], dict, list[str]]:
    body, line = reqtrace.section(text, 5)
    ok = reqtrace.allowed(body)
    # a size that is a target anywhere in section 5 is no cap: many briefs say
    # "about 80 x 60 mm" in one line and "the layout earns it" in the next
    wish = {kind for _, piece in doctext.pieces(body) if _WISH.search(piece)
            for kind in reqtrace.allowed(piece)}
    left = []
    x0, y0, x1, y1 = bg.outline.bounds
    has = {"outline": (round(x1 - x0, 2), round(y1 - y0, 2)),
           "layers": len(bg.copper_layers)}
    vios = []
    for kind, value in has.items():
        if kind not in ok or reqtrace._fits(kind, value, ok[kind]):
            continue
        said = " or ".join(dict.fromkeys(
            reqtrace._say(kind, v) for v in ok[kind]["values"]))
        if kind in wish:
            left.append(f"requirements.md:{line}: section 5 aims for {said} and "
                        f"the board is {reqtrace._say(kind, value)}")
            continue
        vios.append(checklib.violation(
            SCRIPT, "error", None, None, None, [],
            f"the board is {reqtrace._say(kind, value)}, and requirements.md "
            f"section 5 (line {line}) says {said}", SOURCE,
            kind="brief_fact_off", fact=kind, line=line))
    return vios, {k: v for k, v in has.items() if k in ok}, left


# ------------------------------------------------------------------ notes

_SIDE_COUNT = re.compile(
    _N + r"(?P<sub>(?:[a-z][\w-]*\s+){0,2}?)(?:parts|components|footprints)\s+"
    r"(?:(?:are|sit|is)\s+)?(?:placed\s+|mounted\s+)?(?:on|at)\s+the\s+"
    r"(?:bottom|back)\b(?!\s+(?:edge|left|right|row))"
    r"|" + _N.replace("?P<n>", "?P<n2>")
    + r"(?:bottom|back)(?:[\s-]side)?\s+(?:parts|components|footprints)\b",
    re.I)
_OPEN = re.compile(
    _N + r"(?:[a-z]+\s+)?(?:connections?|nets?|ratsnest\s+(?:lines|items)"
    r"|airwires?|items?)\s+(?:(?:are|is|remain|left)\s+)?(?:still\s+)?"
    r"(?:open|unrouted|unconnected|not\s+(?:yet\s+)?routed)\b", re.I)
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
            if (m["sub"] or "").strip() or doctext.supposed(piece[:m.start()]):
                continue        # "12 THT parts": some of them, not all
            have, line = len(bottom_parts(bg)), line_at(m.start())
            n = number(m["n"] or m["n2"])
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
            if not n or doctext.supposed(piece[:m.start()]):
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
            if abs(t - t0) > TEMP_TOL * max(t, t0):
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
           for p in sorted(d.glob("*.md")) if p.name != "requirements.md"]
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
    if req and not bg.outline.is_empty:
        text = req.read_text(encoding="utf-8", errors="replace")
        holes = check_mounting.mounting_holes(bg)
        parts, table = board_parts(bg), rows()
        found, seen["facts"], open_ = judge_facts(bg, text)
        vios += found
        left += open_
        seen["mounting_holes"] = [[h["ref"], *h["at"]] for h in holes]
        want = None
        for line, said in demands(text):
            h = hole_demand(said)
            if h and _WISH.search(said):
                left.append(f"requirements.md:{line}: {h['n']} mounting holes "
                            f"are not firm, and the board has {len(holes)}")
            elif h:
                # said twice: the corner and the edge distance of either count
                want = want or {**h, "line": line, "text": said}
                want["corner"] |= h["corner"]
                want["edge_mm"] = want["edge_mm"] or h["edge_mm"]
            more, counted, open_ = judge_counts(parts, table, line, said)
            vios += [v for v in more if not any(
                v["what"] == o.get("what") and v["wanted"] <= o["wanted"]
                for o in vios if o["kind"] == "brief_part_count")]
            seen["counts"] += counted
            left += open_
            judged = bool(counted)
            if _HARD.search(said) and not judged:
                rest = "" if not h else " (its holes are judged)"
                left.append(f"requirements.md:{line}{rest}: {said[:200]}")
        if want:
            more, why = judge_holes(bg, holes, want, want["line"], want["text"])
            vios += more
            if why:
                left.append(f"requirements.md:{want['line']}: corner holes: {why}")
            seen["hole_demand"] = {k: want[k] for k in
                                   ("n", "corner", "edge_mm", "line")}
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

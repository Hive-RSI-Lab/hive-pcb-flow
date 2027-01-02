"""check_iron_room.py - pads of neighbouring parts too close for a soldering
iron (dfm family `iron_room`), and pads an iron can't reach under their own part.

A machine places parts 0.3 mm apart without trouble. A person with an iron
can't: the tip and the solder reach the next part's pad. So this looks only
at parts soldered by hand, which is either

  the whole board, when its papers say it is built by hand ("Hand-assembled",
    "Method: hand-solder", or --hand-built here), or
  each part classed hand_install or select_on_test, against all the parts
    round it.

The papers are tht_solder.papers(): requirements.md and the fab notes. A line
about some parts ("the two terminals are hand-soldered after SMT"), a choice,
a question or a denial doesn't make the board hand-built.

What is measured: the gap between the copper of two parts' pads on the side
the iron comes from. That is an SMD pad's own side, and for a through-hole
pin the side opposite its part.

  dfm_iron_room   warning: the gap is under ROOM_MM. One finding per part,
                  naming each neighbour that close; a pair is named once,
                  under the part with the most of them. The nearest neighbour
                  comes first in the message and the items.

ROOM_MM is the low end of Sierra Circuits' advice for hand soldering:
"Typically, 50 to 100 mil pad-to-pad spacing should be maintained"
https://www.protoexpress.com/kb/manual-soldering/ (read 2026-12-26).
50 mil is 1.27 mm. It is advice and not a point where soldering fails: people
do solder closer than this, so it is a warning and the gap is in the message.
Two pads on one net count too: a bridge there does no harm, but the tip still
melts the neighbour's joint.

  iron_pad_hidden warning: a two-pad part on the surface, soldered by hand, has
                  a pad that shows less than SHOW_MM past the part's body at
                  its end and at its sides. One finding per footprint.

An iron has to touch the pad and the part's end at once. Footprints drawn for an
oven can end under the part, and the iron then reaches only the part: the joint
looks wetted and is cold. SHOW_MM is ours: the lands people solder by hand show
0.25 mm or more on the finished boards it was tried on. The body is the
footprint's Fab drawing; a part without one is listed in the facts.

A tall part standing in the iron's way is check_body_clash's body_blocks_iron.

Not judged: room for tweezers, pads under a part with more than two pads, and
two through-hole parts against each other (the pins of one 2.54 mm header sit
0.84 mm apart and are soldered by hand every day).

CLI:
  check_iron_room.py --pcb board.kicad_pcb [--parts parts.json]
                     [--fab-dir fab] [--hand-built] [--out r.json]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from shapely.strtree import STRtree

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import check_fp_geometry as fpg  # noqa: E402
import checklib  # noqa: E402
import geom  # noqa: E402
import ledgerlib  # noqa: E402
import placelib  # noqa: E402
import tht_solder  # noqa: E402

SCRIPT = "check_iron_room"
SOURCE = SCRIPT
KIND = "dfm_iron_room"
HIDDEN = "iron_pad_hidden"
KINDS = (KIND, HIDDEN)
ROOM_MM = 1.27
SHOW_MM = 0.2
ROOM_FROM = "https://www.protoexpress.com/kb/manual-soldering/"

_DONE = r"(?:hand|bench)[- ]?(?:soldered|assembled|built)|" \
        r"(?:soldered|assembled|built)\s+(?:entirely\s+|all\s+)?by\s+hand"
_WAY = r"(?:hand|bench|manual)[- ]?(?:solder(?:ing|ed)?|assembl(?:y|ed)|" \
       r"buil[dt])|by\s+hand"
# "Hand-assembled; ...": the sentence opens with it, so it is about the board
_OPENS = re.compile(rf"^(?:{_DONE})\b", re.I)
# "Bare boards from JLC, hand-assembled": the board is what is built by hand
_BOARD = re.compile(rf"\b(?:boards?|pcbs?|prototypes?|units?|everything|"
                    rf"all\s+(?:the\s+)?parts)\b[^.;]*?\b(?:{_DONE})\b", re.I)
# "| Method | hand-solder ...", "Assembly: by hand"
_LABEL = re.compile(rf"^(?:assembly|assembled|method|build|soldering)"
                    rf"(?:\s+(?:method|route))?\s*[:|]\s*(?:{_WAY})\b", re.I)
# what makes it a line about some parts, a step after the machine, or a choice
_PARTLY = re.compile(
    r"\b(?:connectors?|headers?|terminals?|sockets?|jacks?|tht|through-?holes?"
    r"|modules?|leds?|switch(?:es)?|after\w*|post|then|otherwise|optional\w*|"
    r"may|might|could|can|if|or|undecided|except|only\s+the|wave|notes?|"
    r"first\s+article|(?:one|two|three|four|five|six|some|these|both|\d+)\s+"
    r"(?:\w+\s+)?parts?)\b|\?|\b[A-Z]{1,3}\d+\b", re.I)
_ITEM = re.compile(r"^\s*(?:[-*+>]\s+|\d+[.)]\s+|#+\s+|\|)")


def _paragraphs(text: str) -> list[str]:
    """The text with wrapped lines joined, so a sentence is read whole. A list
    item, heading and table row each start a new one."""
    out: list[str] = []
    fresh = True
    for line in text.splitlines():
        if not line.strip():
            fresh = True
            continue
        starts = bool(_ITEM.match(line))
        body = re.sub(r"[*_`]", "", _ITEM.sub("", line)).strip().strip("|")
        if fresh or starts:
            out.append(body.strip())
        else:
            out[-1] += " " + body.strip()
        fresh = line.lstrip().startswith(("#", "|"))
    return out


def built_by_hand(docs: dict[str, str]) -> tuple[str, str] | None:
    """-> (file name, sentence) of the first paper that says the whole board is
    soldered by hand."""
    for name, text in docs.items():
        for para in _paragraphs(text):
            for s in re.split(r"[.;](?=\s|$)", para):
                s = s.strip()
                m = _OPENS.search(s) or _BOARD.search(s) or _LABEL.search(s)
                if m and not _PARTLY.search(s) \
                        and not tht_solder._NOT.search(s[:m.end()]):
                    return Path(name).name, s[:120]
    return None


def iron_pads(bg, refs) -> list[tuple[str, str, object]]:
    """(ref, side, pad) for each pad of `refs` an iron touches; side is
    F.Cu or B.Cu, the one it touches it from."""
    back = {p["ref"]: p["side"] == "back" for p in bg.placements}
    lead = {id(p) for ps in tht_solder.tht_pads(bg).values() for p in ps}
    out = []
    for p in bg.pads_of():
        if p.ref not in refs:
            continue
        if p.kind == "smd":
            out += [(p.ref, s, p) for s in ("F.Cu", "B.Cu") if s in p.layers]
        elif id(p) in lead:
            out.append((p.ref, "F.Cu" if back.get(p.ref) else "B.Cu", p))
    return out


def close_pairs(bg, refs, hand, room: float = ROOM_MM) -> dict[tuple, dict]:
    """{(ref, ref, side): {gap, pads, at}} of the parts nearer than `room`, by
    their nearest pads, where at least one of the two is in `hand`."""
    out: dict[tuple, dict] = {}
    for side in ("F.Cu", "B.Cu"):
        pads = [(r, p) for r, s, p in iron_pads(bg, refs) if s == side]
        if not pads:
            continue
        tree = STRtree([p.poly for _, p in pads])
        for i, (ra, a) in enumerate(pads):
            for j in tree.query(a.poly.buffer(room)):
                rb, b = pads[int(j)]
                if int(j) <= i or ra == rb or not (ra in hand or rb in hand) \
                        or (a.kind != "smd" and b.kind != "smd"):
                    continue
                gap = a.poly.distance(b.poly)
                # 1 um: a gap drawn at the limit is at the limit
                if gap >= room - 1e-3:
                    continue
                (r1, p1), (r2, p2) = sorted(((ra, a), (rb, b)),
                                            key=lambda t: t[0])
                old = out.get((r1, r2, side))
                if old is None or gap < old["gap"]:
                    out[(r1, r2, side)] = {
                        "gap": gap, "pads": {r1: str(p1.number),
                                             r2: str(p2.number)},
                        "at": [(p1.center[k] + p2.center[k]) / 2
                               for k in (0, 1)]}
    return out


def by_hand(bg, classes: dict[str, str], docs: dict[str, str],
            hand_built: bool = False) -> tuple[set, set, bool, tuple | None]:
    """-> (the parts soldered by hand, all the parts fitted, is that the whole
    board, (paper, sentence) that says so)."""
    fitted = {r for r, fp in bg.footprints.items()
              if classes.get(r) in tht_solder.FITTED
              and "dnp" not in fp.get("attrs", ())
              and not ledgerlib.NO_CODE_REF.match(r)}
    said = built_by_hand(docs)
    whole = hand_built or said is not None
    hand = fitted if whole else {r for r in fitted
                                 if classes[r] in tht_solder.BENCH}
    return hand, fitted, whole, said


def pad_shows(fp) -> tuple[float, str] | None:
    """(mm, pad) of the pad of a two-pad surface part that shows least past the
    body: the most it shows at its end or at either side. None for any other
    part, or with no closed body on the Fab layer."""
    if len(fp.pads) != 2 or any(p.drill for p in fp.pads):
        return None
    body, closed, _ = placelib._courtyard_read(
        fp.node, "B.Fab" if fp.side == "bottom" else "F.Fab")
    # lines that close nowhere are a frame round the pads, not the body
    if body is None or closed is None:
        return None
    x0, y0, x1, y1 = body.bounds
    a, b = fp.pads
    along = abs(a.x - b.x) >= abs(a.y - b.y)
    out = []
    for p, q in ((a, b), (b, a)):
        past = {"left": x0 - (p.x - p.w / 2), "right": p.x + p.w / 2 - x1,
                "up": y0 - (p.y - p.h / 2), "down": p.y + p.h / 2 - y1}
        # the end towards the other pad is under the part
        past.pop(("left" if p.x > q.x else "right") if along
                 else ("up" if p.y > q.y else "down"))
        out.append((max(past.values()), str(p.number)))
    return min(out)


def hidden_pads(bg, hand: set, why) -> tuple[list[dict], list[str]]:
    """(findings, the parts with no body drawn) over the two-pad surface parts
    soldered by hand. `why`: ref -> what says it is soldered by hand."""
    found: dict[str, list] = {}
    bare = []
    for fp in fpg.board_footprints(bg.path) if hand else ():
        if fp.ref not in hand or len(fp.pads) != 2 \
                or any(p.drill for p in fp.pads):
            continue
        got = pad_shows(fp)
        if got is None:
            bare.append(fp.ref)
        elif got[0] < SHOW_MM - 1e-3:
            found.setdefault(fp.fpid, []).append((*got, fp))
    vios = []
    for fpid, hits in sorted(found.items()):
        hits.sort(key=lambda h: (h[0], h[2].ref))
        mm, pad, fp = hits[0]
        refs = [h[2].ref for h in hits]
        shows = f"{mm:.2f} mm" if mm > 0.005 else "nothing"
        vios.append(checklib.violation(
            SCRIPT, "warning", list(fp.at), fp.layer, None, refs,
            f"{', '.join(refs[:6])}{' and more' if len(refs) > 6 else ''}: a pad "
            f"shows {shows} past the part's body (pad {pad} of {fp.ref}, "
            f"{fp.name}); {why(fp.ref)}. An iron has to touch the pad and the "
            f"part's end at once. Leave {SHOW_MM:g} mm or more, or take the "
            "footprint made for hand soldering",
            SOURCE, kind=HIDDEN, shows_mm=checklib.rnd(mm, 2),
            limit_mm=SHOW_MM, footprint=fpid))
    return vios, sorted(bare)


def check(bg, classes: dict[str, str], docs: dict[str, str],
          hand_built: bool = False, check: str = SCRIPT, source: str = SOURCE
          ) -> tuple[list[dict], dict]:
    """-> (violations, facts) for a geom.BoardGeom; dfm_check runs it as family
    `iron_room`. `classes`: ref -> assembly class (tht_solder.parts_of)."""
    hand, fitted, whole, said = by_hand(bg, classes, docs, hand_built)
    facts = {"iron_room": {
        "hand_built": whole, "said": said[1] if said else None,
        "hand_parts": len(hand), "room_mm": ROOM_MM, "room_from": ROOM_FROM}}
    pairs = close_pairs(bg, fitted, hand, ROOM_MM)
    facts["iron_room"]["pairs"] = len(pairs)
    vios: list[dict] = []
    left = dict(pairs)
    while left:
        # the part with the most close neighbours left takes them all
        near: dict[tuple, list] = {}
        for (a, b, side), hit in left.items():
            near.setdefault((a, side), []).append((hit["gap"], b, hit))
            near.setdefault((b, side), []).append((hit["gap"], a, hit))
        (ref, side), hits = min(near.items(), key=lambda kv: (
            -len(kv[1]), min(h[0] for h in kv[1]), kv[0]))
        hits.sort(key=lambda h: h[:2])
        for _, other, _hit in hits:
            del left[(*sorted((ref, other)), side)]
        why = ("the board is soldered by hand"
               + (f" ({said[0]}: \"{said[1]}\")" if said else "") if whole
               else "soldered by hand: " + ", ".join(
                   r for r in [ref, *(h[1] for h in hits)] if r in hand))
        v = checklib.violation(
            check, "warning", hits[0][2]["at"], side, None,
            [ref, *(h[1] for h in hits)],
            f"{ref} is close for a soldering iron to "
            + ", ".join(f"{o} ({g:.2f} mm)" for g, o, _ in hits)
            + f", pad to pad; {why}. Leave {ROOM_MM:g} mm (50 mil) or more: "
            "an iron's tip and solder reach the next pad below that",
            source, kind=KIND, gap_mm=checklib.rnd(hits[0][0], 2),
            limit_mm=ROOM_MM)
        v["items"] = [{"msg": f"{ref} pad {h['pads'][ref]} to {o} pad "
                              f"{h['pads'][o]}: {g:.2f} mm",
                       "pos": [checklib.rnd(c) for c in h["at"]]}
                      for g, o, h in hits]
        vios.append(v)
    vios.sort(key=lambda v: (v["gap_mm"], v["refs"]))
    more, bare = hidden_pads(bg, hand, lambda ref: (
        "the board is soldered by hand"
        + (f" ({said[0]}: \"{said[1]}\")" if said else "") if whole
        else f"{ref} is soldered by hand"))
    for v in more:
        v["check"], v["source"] = check, source
    if bare:
        facts["iron_room"]["no_body_drawn"] = bare
    return vios + more, facts


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--parts", help="parts.json, for the hand_install parts")
    ap.add_argument("--fab-dir", help="the fab folder, for its notes")
    ap.add_argument("--hand-built", action="store_true",
                    help="the whole board is soldered by hand, whatever its "
                         "papers say")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    bg = geom.load_board(pcb)
    classes, _ = tht_solder.parts_of(
        pcb, bg, Path(args.parts) if args.parts else None)
    vios, facts = check(bg, classes, tht_solder.papers(
        pcb, Path(args.fab_dir) if args.fab_dir else None), args.hand_built)
    if not facts["iron_room"]["hand_parts"]:
        facts["nothing_to_judge"] = (
            "no paper says the board is built by hand, and no part is classed "
            "hand_install or select_on_test")
    return checklib.report(SCRIPT, pcb, vios, **facts), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

"""brief_keyed.py - a header the brief wants keyed, against the one on the
board (check_brief.py, brief_header_unkeyed).

The hit: a planted fault. The brief of a synth supply asked for two 16-pin
keyed ribbon headers, J7 and J8. J8 was swapped for a plain two-row pin header:
same pads, same nets, no wall. Turned round, the ribbon plug puts +12 V on
ground. KiCad, the netlist and every check passed it.

The brief asks when a plain sentence names a keyed, shrouded, box or polarised
header or connector ("two 16-pin keyed ribbon headers (J7, J8)", "J3 is a
shrouded 10-pin header"). With the connectors named, each is judged. Without
names but with a number of pins, the board's two-row headers of that many pins
are, and plain ones are found only when too few are left.

Only two straight rows of pins with none missing are judged. A wall shows in
the drawing: it stands more than a pitch past the last pin at both ends (a
2.54 mm box header about 5 mm), where a strip of pins ends half a pitch past
it. What the part says of itself (footprint name, its description and tags, the
3D model, Value, the part number by reference/header_walls.yaml) is read too.
Found when:

  - the drawing has no wall and any of them says pin header, or
  - its part number is a family with no wall, whatever is drawn, or
  - nothing is drawn and all that speak say pin header.

A part number with a wall under a drawing without one is a wrong drawing, so the
reviewer gets it. Anything else that doesn't show a wall is listed for the reviewer. So is a
header with a pin left out, which can key a plug without a wall.
"""
from __future__ import annotations

import functools
import re
from pathlib import Path

import yaml

import geom
from geom import _kids, _nums, _strs

WALLS = Path(__file__).resolve().parents[2] / "reference" / "header_walls.yaml"
TOL_MM = 0.15           # pads of one row, and the steps along it

ROWS = 5                # pitches between the rows, a surface-mount 1 mm header's 3.5 or so

_KEY = r"(?:keyed|shrouded|boxed|polari[sz]ed|box)"
_ITEM = r"(?:headers?|connectors?|sockets?)\b"
_ASKS = re.compile(
    rf"(?<![\w-]){_KEY}[\s,-]+(?:[\w./-]+[\s,]+){{0,4}}?{_ITEM}", re.I)
_NOT = re.compile(
    rf"\b(?:un|non)-?{_KEY}\b|\b(?:not|no|never|nor|without|neither|isn't|aren't)\b"
    rf"[^.;]*?\b{_KEY}\b|\breverse[\s-]polari[sz]ed\b", re.I)
_REFS = r"[A-Z]{1,3}\d+(?:\s*(?:,|and|&|/|to|-|\u2013)\s*(?:and\s+)?[A-Z]{1,3}\d+)*"
_AFTER = re.compile(rf"\s*[:(]?\s*(?P<refs>{_REFS})")
_BEFORE = re.compile(
    rf"(?P<refs>{_REFS})\)?\s*(?::|=|,|-|\u2013|\u2014|\|)?\s*(?:(?:is|are|must\s+be|shall\s+be)"
    rf"\s+)?(?:(?:an?|the|both|two|2)\s+)?(?:[\w.-]+\s+){{0,4}}$")
_PINS = re.compile(r"\b(?:(?P<r>2)\s*[x\u00d7]\s*(?P<c>\d{1,2})|(?P<n>\d{1,2})[\s-]*(?:pins?|ways?|pos(?:itions?)?)\b)",
                   re.I)
_COUNT = re.compile(r"(?<![\w.-])(\d{1,2}|one|two|three|four|five|six|an?)\s+(?:x\s+)?(?:[\w./\u00d7-]+\s+){0,5}$", re.I)
_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}

_WALLED = re.compile(r"(?<![a-z])(?:IDC|box|boxed|shroud(?:ed)?|keyed|polari[sz]ed|latch\w*|lock(?:ing)?)(?![a-z])"
                     r"|box_?header", re.I)
_BARE = re.compile(r"pin[\s_-]*headers?|\bstraight\s+header|HDR-TH_\d+P.*-V-M|WR-PHD", re.I)
_UNWALLED = re.compile(r"\b(?:un|non)-?(?:shrouded|keyed|boxed|polari[sz]ed)\b", re.I)
_PART_NO = re.compile(r"(?:mpn|pn|p/n|(?:mfr|manufacturer)?[\s_.]*part[\s_.]*(?:number|no\.?|#))", re.I)


# ------------------------------------------------------------- the brief

def _refs(text: str) -> list[str]:
    out: list[str] = []
    for m in re.finditer(r"([A-Z]{1,3})(\d+)(?:\s*(?:to|-|\u2013)\s*\1(\d+))?", text):
        last = int(m[3] or m[2])
        out += [f"{m[1]}{k}" for k in range(int(m[2]), min(last, int(m[2]) + 20) + 1)]
    return out


def asked(said: str, doubt: re.Pattern) -> list[dict]:
    """The keyed headers a sentence asks for: {refs, pins, n, text}."""
    if doubt.search(said) or _NOT.search(said) or "?" in said:
        return []
    out = []
    for m in _ASKS.finditer(said):
        before, after = said[:m.start()], said[m.end():]
        near = re.split(r"[.;()]|,\s", before)[-1]
        refs = []
        if (a := _AFTER.match(after)):
            refs = _refs(a["refs"])
        elif (b := _BEFORE.search(before)):
            refs = _refs(b["refs"])
        pins = None
        for p in _PINS.finditer(near + m[0]):
            pins = 2 * int(p["c"]) if p["c"] else int(p["n"])
        count = _COUNT.search(near)
        n = _NUM.get(count[1].lower()) or int(count[1]) if count else 1
        out.append({"refs": refs, "pins": pins, "n": n,
                    "text": " ".join(m[0].split())})
    return out


# ------------------------------------------------------------- the header

def _points(node) -> list[tuple[float, float]]:
    """The points a footprint drawing is made of, in its own frame."""
    out = []
    for key in ("start", "mid", "end", "center"):
        for p in _kids(node, key):
            out.append(tuple(_nums(p)[:2]))
    for pts in _kids(node, "pts"):
        out += [tuple(_nums(p)[:2]) for p in _kids(pts, "xy")]
    return [p for p in out if len(p) == 2]


def _rows(vals: list[float]) -> list[float]:
    out: list[list[float]] = []
    for v in sorted(vals):
        if out and v - out[-1][-1] <= 2 * TOL_MM + 0.1:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


def shape(fp) -> dict | None:
    """A two-row header's {pins, pitch, past, full}: `past` is how far its
    drawing goes beyond the last pins at the nearer end, None without one.
    None when the pads aren't two straight rows of three or more."""
    pads: dict[str, tuple[float, float]] = {}
    for p in _kids(fp, "pad"):
        name, at = _strs(p)[:1], _kids(p, "at")
        if name and name[0] and at:
            pads.setdefault(name[0], tuple(_nums(at[0])[:2]))
    if len(pads) < 5:
        return None
    for along in (0, 1):
        rows = _rows([p[1 - along] for p in pads.values()])
        cols = _rows([p[along] for p in pads.values()])
        if len(rows) != 2 or len(cols) < 3:
            continue
        steps = [b - a for a, b in zip(cols, cols[1:])]
        if max(steps) - min(steps) > 2 * TOL_MM or rows[1] - rows[0] > ROWS * steps[0]:
            continue
        past = None
        for layers in (("F.Fab", "B.Fab"), ("F.SilkS", "B.SilkS"), ("F.CrtYd", "B.CrtYd")):
            got = [q[along] for kind in ("fp_line", "fp_rect", "fp_poly", "fp_arc")
                   for g in _kids(fp, kind)
                   if set(_strs((_kids(g, "layer") or [[]])[0])) & set(layers)
                   for q in _points(g)]
            if got and min(got) < cols[0] and max(got) > cols[-1]:
                past = min(cols[0] - min(got), max(got) - cols[-1])
                break
        return {"pins": len(pads), "pitch": sum(steps) / len(steps), "past": past,
                "full": len(pads) == 2 * len(cols)}
    return None


@functools.lru_cache(maxsize=1)
def _families(path: Path = WALLS) -> list[dict]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [{**f, "re": re.compile(f["match"], re.I)} for f in doc["families"]]


def words(fp) -> list[dict]:
    """What the part says of itself: {where, text, wall}, only where it speaks
    of a wall or of bare pins."""
    props = {s[0]: s[1] for p in _kids(fp, "property") if len(s := _strs(p)) >= 2}
    said = [("footprint name", (_strs(fp) or [""])[0].rpartition(":")[2])]
    said += [("description" if k == "descr" else "tags", s[0])
             for k in ("descr", "tags") for n in _kids(fp, k) if (s := _strs(n))]
    said += [("3D model", Path(s[0].replace("\\", "/")).stem)
             for n in _kids(fp, "model") if (s := _strs(n))]
    said += [(f"{k} field", v) for k, v in props.items()
             if k.lower() in ("value", "description")]
    out = []
    for where, text in said:
        text = re.sub(r"https?://\S+", " ", text)
        low = _UNWALLED.search(text)
        rest = _UNWALLED.sub(" ", text)
        if _WALLED.search(rest):
            out.append({"where": where, "text": text.strip(" ,"), "wall": True})
        elif low or _BARE.search(rest):
            out.append({"where": where, "text": text.strip(" ,"), "wall": False})
    for k, v in props.items():
        if _PART_NO.fullmatch(k.strip()):
            for f in _families():
                if f["re"].search(v.strip()):
                    out.append({"where": "part number", "text": v.strip(),
                                "wall": bool(f["wall"]), "family": f["name"]})
    return out


def judge(fp) -> dict:
    """{wall: True, False or None, why, past}: whether the header on the board
    keys its plug."""
    s = shape(fp)
    if s is None:
        return {"wall": None, "why": "it isn't two straight rows of pins", "pins": None}
    said = words(fp)
    bare, walled = ([w for w in said if w["wall"] is x] for x in (False, True))
    out = {"pins": s["pins"], "past": s["past"], "bare": bare, "walled": walled}
    if not s["full"]:
        return {**out, "wall": None, "why": "a pin is left out, which may be its key"}
    drawn = None if s["past"] is None else s["past"] > s["pitch"]
    number = next((w for w in said if w["where"] == "part number"), None)
    if number and number["wall"] and drawn is False:
        return {**out, "wall": None, "why": f"its part number, {number['text']}, has a "
                "wall and its drawing has none"}
    if number and not number["wall"] or drawn is False and bare \
            or drawn is None and bare and not walled:
        return {**out, "wall": False, "drawn": drawn}
    if drawn or drawn is None and walled:
        if bare:
            return {**out, "wall": None, "why": f"its {bare[0]['where']} says "
                    f"\"{bare[0]['text'][:60]}\" and its drawing has a wall" if drawn else
                    f"its {bare[0]['where']} and its {walled[0]['where']} differ"}
        return {**out, "wall": True, "drawn": drawn}
    return {**out, "wall": None, "why": "its drawing has no wall, and nothing else says "
            "it is a plain pin header" if drawn is False else "nothing says what it is"}


def turned(pads: list, hazard, is_supply) -> list[tuple]:
    """The pads whose nets meet badly when the plug goes in turned round:
    (number, net, number, net, why), shorts first. `pads` are (number, net, x,
    y); the plug turns about their middle."""
    if not pads:
        return []
    cx = (min(p[2] for p in pads) + max(p[2] for p in pads)) / 2
    cy = (min(p[3] for p in pads) + max(p[3] for p in pads)) / 2
    out, seen = [], set()
    for a in pads:
        b = min(pads, key=lambda q: (q[2] - 2 * cx + a[2]) ** 2 + (q[3] - 2 * cy + a[3]) ** 2)
        if a[0] == b[0] or frozenset((a[0], b[0])) in seen:
            continue
        seen.add(frozenset((a[0], b[0])))
        why = hazard(a[1], b[1], set())
        if why is None and a[1] and b[1] and a[1] != b[1] and \
                is_supply(a[1]) != is_supply(b[1]):
            why = "a supply on a signal"
        if why:
            out.append((a[0], a[1], b[0], b[1], why))
    return sorted(out, key=lambda r: r[4] == "a supply on a signal")


def describe(got: dict) -> str:
    """Why the header has no wall, for the finding."""
    out = []
    if got.get("drawn") is False:
        out.append(f"its drawing ends {got['past']:.1f} mm past the last pin, and a wall "
                   "needs more than one pitch")
    for w in got["bare"][:2]:
        out.append(f"its {w['where']} is {w['text']}, {w['family']}" if "family" in w else
                   f"its {w['where']} {'say' if w['where'] == 'tags' else 'says'} "
                   f"\"{w['text'][:70]}\"")
    text = "; ".join(out)
    if got["walled"]:
        w = got["walled"][0]
        text += f" (only its {w['where']}, \"{w['text'][:50]}\", still speaks of a wall)"
    return text


def find(root, text_lines, doubt: re.Pattern, pads_of, hazard, is_supply
         ) -> tuple[list[dict], list[dict], list[str]]:
    """(findings, what was judged, what couldn't be). `text_lines` are (line,
    sentence), `pads_of(ref)` the numbered pads of a part in board place."""
    bad, seen, left = [], [], []
    wants = [(line, said, w) for line, said in text_lines for w in asked(said, doubt)]
    if not wants:
        return bad, seen, left
    fps = {}
    for fp in _kids(root, "footprint"):
        attrs = {str(geom._tok(x)) for a in _kids(fp, "attr") for x in a[1:]}
        ref = next((s[1] for p in _kids(fp, "property")
                    if len(s := _strs(p)) >= 2 and s[0] == "Reference"), None)
        if ref and "dnp" not in attrs:
            fps[ref] = fp
    told = set()
    for line, said, w in wants:
        refs = w["refs"]
        got = {}
        if refs:
            for ref in refs:
                if ref not in fps:
                    left.append(f"requirements.md:{line}: asks for \"{w['text']}\" at {ref}, "
                                "which isn't on the board")
                else:
                    got[ref] = judge(fps[ref])
            plain = [r for r in got if got[r]["wall"] is False]
        elif w["pins"]:
            got = {r: j for r, fp in fps.items()
                   if re.match(r"(?:J|P|CN|CON|X)\d", r)
                   and (j := judge(fp))["pins"] == w["pins"]}
            plain = [r for r in got if got[r]["wall"] is False]
            if len(got) - len(plain) >= w["n"]:
                plain = []
        else:
            left.append(f"requirements.md:{line}: asks for \"{w['text']}\" and names no "
                        f"connector: \"{said[:160]}\"")
            continue
        if not got and not refs:
            left.append(f"requirements.md:{line}: asks for {w['n']} x {w['pins']}-pin "
                        f"\"{w['text']}\", and the board has no two-row header of that size")
        for ref, j in got.items():
            seen.append({"line": line, "ref": ref, "asked": w["text"], "wall": j["wall"],
                         "past_mm": None if j.get("past") is None else round(j["past"], 2)})
            if j["wall"] is None:
                left.append(f"requirements.md:{line}: asks for \"{w['text']}\" at {ref}, "
                            f"and whether that one keys its plug isn't known: {j['why']}")
        for ref in plain:
            if ref in told:
                continue
            told.add(ref)
            pads = pads_of(ref)
            meets = turned(pads, hazard, is_supply)
            harm = ("The plug goes in turned round as easily as the right way"
                    + ("" if not meets else ", and then " + "; ".join(
                        f"pin {a} ({an}) meets pin {b} ({bn}): {why}"
                        for a, an, b, bn, why in meets[:3])))
            bad.append({
                "ref": ref, "line": line, "asked": w["text"],
                "pos": (sum(p[2] for p in pads) / len(pads),
                        sum(p[3] for p in pads) / len(pads)) if pads else None,
                "turned": [[a, b] for a, _, b, _, _ in meets],
                "msg": f"requirements.md:{line} asks for \"{w['text']}\""
                       + (f" at {ref}" if w["refs"] else "")
                       + f", and {ref} is a plain pin header with nothing to key the "
                       f"plug: {describe(got[ref])}. {harm}"})
    return bad, seen, left

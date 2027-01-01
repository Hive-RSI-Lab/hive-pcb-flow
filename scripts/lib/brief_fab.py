"""brief_fab.py - the copper weight, surface finish and laminate a brief asks
for, against the board file's (stackup) block (check_brief.py, brief_fact_off).

The hit: three planted faults. A brief said "1.6 mm FR4, 1 oz copper, ENIG" and
the board file said 0.0175 mm copper, or "HAL lead-free", or "CEM-1". The order
follows the board file, and no check read both.

This module reads the words of one clause and the values of one board file;
check_brief decides whether the sentence around the clause is a plain demand.

  outer copper  F.Cu and B.Cu, each within OZ_TOL of the brief's weight. A bare
                "1 oz" is the outer weight: fabs put half an ounce inside unless
                told otherwise.
  inner copper  only when the brief says inner, or all layers
  finish        ENIG and immersion gold are one, so are HASL and HAL. Lead is
                compared when both sides say it.
  material      every dielectric. Names that are nobody's known family are not
                judged (fabmaterial folds them into FR-4, for its floors).
"""
from __future__ import annotations

import re
from pathlib import Path

import fabmaterial

KINDS = ("outer copper", "inner copper", "finish", "material")
# JLC writes its half ounce inside as 0.0152 mm, 13 % under 0.0175; the next
# weight is a quarter or more away
OZ_TOL = 0.15

_OZ = re.compile(r"(?<![\w./-])(?:(?P<n>\d+(?:\.\d+)?)|(?P<half>half(?:\s+an?)?|\u00bd|1/2))"
                 r"[\s-]*(?:oz|ounces?)\b", re.I)
_UM = re.compile(r"(?<![\w./-])(?P<n>\d+(?:\.\d+)?)\s*(?:um|\u00b5m|\u03bcm|microns?)\b", re.I)
_COPPER = re.compile(r"\b(?:copper|cu|foil)\b", re.I)
_INNER = re.compile(r"\b(?:inner|internal|inside)\b", re.I)
_OUTER = re.compile(r"\b(?:outer|external|outside)\b", re.I)
_ALL = re.compile(r"\b(?:all|every|each)\s+(?:copper\s+)?layers?\b", re.I)
_SAME_IN_UM = re.compile(r"\(\s*(?:=\s*)?\d+(?:\.\d+)?\s*(?:um|\u00b5m|\u03bcm)\s*\)")

_FINISHES = [(name, re.compile(rf"\b(?:{rx})\b", re.I)) for name, rx in (
    ("ENEPIG", r"ENEPIG"),
    ("ENIG", r"ENIG|(?:electroless\s+nickel\s+)?immersion[\s-]+gold"),
    ("HASL", r"(?:LF-?)?HASL|HAL|hot[\s-]+air(?:[\s-]+(?:solder[\s-]+)?level(?:l?ing|l?ed))?"),
    ("OSP", r"OSP"),
    ("immersion tin", r"immersion[\s-]+tin"),
    ("immersion silver", r"immersion[\s-]+silver"),
    ("immersion nickel", r"immersion[\s-]+nickel"),
    ("hard gold", r"(?:hard|electrolytic)[\s-]+gold"))]
_LEAD_FREE = re.compile(r"\b(?:lead|pb)[\s-]*free\b|\bLF-?HASL\b|\bRoHS\b", re.I)
_LEADED = re.compile(r"\bleaded\b|\bSn-?Pb\b|\b(?:tin[\s-]*lead)\b", re.I)

_FAMILIES = [(name, re.compile(rx, re.I)) for name, rx in (
    ("CEM-1", r"\bCEM-?1\b"), ("CEM-3", r"\bCEM-?3\b"),
    ("FR-1", r"\bFR-?1\b"), ("FR-2", r"\bFR-?2\b"), ("FR-3", r"\bFR-?3\b"),
    ("polyimide", r"\bpolyimide\b|\bkapton\b"),
    ("aluminium", r"\balumini?um\b|\bMCPCB\b|\bmetal[\s-]core\b|\bIMS\b"),
    ("ceramic", r"\balumina\b|\bceramic\b|\bAlN\b|\bAl2O3\b"))]
_FR4 = re.compile(r"\bFR-?4(?:08(?:-?HR)?)?(?![\d])|\b370\s*HR\b|\bIS-?4\d\d\b|\bS1000\b"
                  r"|\bS1141\b|\bKB-?6\d{3}\b", re.I)
# these name parts and cases too: a laminate only beside one of _LAMINATE
_ALSO_PARTS = {"aluminium", "ceramic", "polyimide"}
_LAMINATE = re.compile(r"\b(?:materials?|laminate|substrate|base|core|board|pcb|stack-?up"
                       r"|MCPCB|IMS)\b", re.I)

# all that a clause with one of these may say besides
_FILLER = re.compile(
    r"\b(?:(?:tg|high[\s-]*tg)\s*-?\s*\d{2,3}|high[\s-]*tg|\d+(?:\.\d+)?\s*mm"
    r"|\d{1,2}[\s-]*layers?|the|an?|and|or|with|on|of|in|all|both|each|every|only"
    r"|board|pcb|is|are|has|must|be|shall|hard|firm|required|exactly|standard"
    r"|finished|copper|cu|foil|weights?|thick(?:ness)?|outer|inner|external|internal"
    r"|outside|inside|layers?|sides?|surface|finish|immersion|gold|lead[\s-]*free"
    r"|leaded|pb[\s-]*free|rohs|materials?|laminate|substrate|base|core|stack-?up)\b",
    re.I)
# a line on one of these that gives no value here is listed
TOPIC = re.compile(r"\d\s*-?(?:oz|ounces?)\b|\b(?:surface|copper|board|pcb)\s+finish\b"
                   r"|\bcopper\s+(?:weight|thickness)\b|\blaminate\b", re.I)


def _other_families() -> list[tuple[str, re.Pattern]]:
    """The laminates jlc_capabilities.yaml knows by name."""
    rows = {**fabmaterial.materials(), **fabmaterial.not_offered_table()}
    return [(name, re.compile(pat, re.I)) for name, row in rows.items()
            if name != fabmaterial.FR4 for pat in (row or {}).get("match") or []]


def families(text: str) -> list[str]:
    """The laminates a text names, FR-4 as "FR4"."""
    got = [n for n, rx in _other_families() + _FAMILIES if rx.search(text)]
    return list(dict.fromkeys(got + (["FR4"] if _FR4.search(text) else [])))


def finish(text: str) -> list[tuple[str, bool | None]]:
    """(finish, whether it is lead-free, None when the text doesn't say)."""
    text = text.replace("_", " ")
    free = True if _LEAD_FREE.search(text) else False if _LEADED.search(text) else None
    return [(n, free if n == "HASL" else None) for n, rx in _FINISHES if rx.search(text)]


def trim(piece: str) -> str:
    """The sentence without "(35 um)" after its "1 oz"."""
    return _SAME_IN_UM.sub(" ", piece)


def whole(cell: str) -> bool:
    """Whether a clause holds these values, words known beside them, and
    nothing else."""
    rest = cell.replace("_", " ")
    for rx in (_OZ, _UM, *(rx for _, rx in _FINISHES + _other_families() + _FAMILIES),
               _FR4, _FILLER):
        rest = rx.sub(" ", rest)
    return not re.search(r"[^\s/&+.-]", rest)


def values(cell: str, label: str, piece: str) -> list[tuple[str, object, bool]]:
    """(kind, value, whether its layers are clear) of each value in a clause.
    `label` is what names it ("Inner copper:"), `piece` the whole sentence."""
    out: list = []
    parts = re.split(r"\s*(?:/|\+|&|\band\b)\s*", cell)
    parts = parts if sum(bool(_OZ.search(p)) for p in parts) > 1 else [cell]
    for part in parts:
        named = f"{label} {part}"
        got = [(0.5 if m["half"] else float(m["n"])) for m in _OZ.finditer(part)]
        if not got and _COPPER.search(named) and whole(part):
            got = [float(m["n"]) / 1000 / fabmaterial.MM_PER_OZ for m in _UM.finditer(part)]
        words = part if _INNER.search(part) or _OUTER.search(part) else named
        inner, outer = bool(_INNER.search(words)), bool(_OUTER.search(words))
        if _ALL.search(words):
            inner = outer = True
        clear = inner or outer or not _INNER.search(piece)
        for oz in got:
            out += [("outer copper", oz, clear)] if outer or not inner else []
            out += [("inner copper", oz, clear)] if inner else []
    # "HASL, lead-free"
    free = True if _LEAD_FREE.search(piece) else None
    out += [("finish", (n, free if n == "HASL" and lead is None else lead), True)
            for n, lead in finish(cell)]
    out += [("material", f, True) for f in families(cell)
            if f not in _ALSO_PARTS or _LAMINATE.search(f"{label} {cell}")]
    return out


def on_board(pcb: Path) -> dict | None:
    """kind -> the board file's own value, None for what it doesn't say in
    words known here; None for a file with no stackup."""
    copper = fabmaterial.board_copper_layers(pcb)
    if not copper:
        return None
    def oz(layers):
        return None if not layers or any(not t or t < 0 for _, t in layers) else \
            [(name, t / fabmaterial.MM_PER_OZ) for name, t in layers]
    raw = fabmaterial.board_stackup_facts(pcb)["copper_finish"] or ""
    names = [d["material"] for d in fabmaterial.board_dielectrics(pcb)]
    known = [families(n) for n in names]
    return {"outer copper": oz([c for c in copper if c[0] in ("F.Cu", "B.Cu")]),
            "inner copper": oz([c for c in copper if c[0] not in ("F.Cu", "B.Cu")]),
            "finish": next(iter(finish(raw)), None),
            "material": list(dict.fromkeys(f for k in known for f in k))
            if known and all(known) else None,
            "layers": len(copper), "raw": {
                "finish": raw, "material": ", ".join(dict.fromkeys(names))}}


def fits(kind: str, have, said: list) -> bool:
    """Whether the board's value is one the brief gives."""
    if kind == "finish":
        return any(have[0] == n and (None in (have[1], free) or have[1] == free)
                   for n, free in said)
    if kind == "material":
        return set(have) <= set(said)
    return any(all(abs(oz - v) <= OZ_TOL * v for _, oz in have) for v in said)


def say(kind: str, value) -> str:
    """A value of the brief, in words."""
    if kind == "finish":
        return {True: "lead-free ", False: "leaded "}.get(value[1], "") + value[0]
    if kind == "material":
        return "FR-4" if value == "FR4" else str(value)
    return f"{value:g} oz {kind}"


def say_board(kind: str, have, raw: dict) -> str:
    """What the board file says, in words."""
    if kind in raw:
        return f"\"{raw[kind]}\" as its {kind}"
    return " and ".join(f"{oz * fabmaterial.MM_PER_OZ:.4g} mm copper ({oz:.2g} oz) on {name}"
                        for name, oz in have)


def plain_value(kind: str, have):
    """The board's value for the report."""
    if kind == "finish":
        return say(kind, have)
    return have if kind == "material" else [round(oz, 2) for _, oz in have]

"""What a capacitor's words claim about its ESR and its ripple current, and
what its data says (#1595, check_ratings' cap_claim_unbacked).

A claim is an ESR figure beside the word ESR ("ESR 30mOhm@100kHz", "3 ohm ESR"),
a current beside the word ripple ("ripple 2.9A@100kHz", "1.51A RMS ripple"), or
"low ESR" with no figure. The words are the parts.json line's `value` and `role`
and the board's own value field. A window or a minimum ("ESR window 0.3-22 ohm",
"ESR at least 0.3 ohm") is what the circuit wants and is not read as a claim,
nor is another part's ripple ("447mA-class ripple", "12 A channel ripple").

The data is an attribute on the parts.json line, else an abs_max row of the
part's extraction. A figure at another frequency settles a claim only where the
way both move with frequency does: ESR falls and the ripple rating rises."""
from __future__ import annotations

import re

NAME = {"esr": "ESR", "ripple": "ripple current"}
ATTR_RE = {"esr": re.compile(r"Equivalent Series Res|\bESR\b", re.I),
           "ripple": re.compile(r"Ripple Current|Current\W*Ripple", re.I)}
ADD = {"esr": "Equivalent Series Resistance(ESR)", "ripple": "Ripple Current"}

_N = r"(?<![\d.])(?:\d+(?:\.\d+)?\s*(?:-|–|to|\.\.)\s*)?(\d+(?:\.\d+)?)\s*"
_OHM = _N + r"([um\u00b5\u03bck]?)(?:\u03a9|\u2126|ohms?\b|R\b)"
_AMP = _N + r"([um\u00b5\u03bc]?)A(?:\s*\(?rms\)?|\b)"
_HZ = r"(?:\s*(?:@|at)\s*(\d+(?:\.\d+)?)\s*([kM]?)Hz)?"
_IS = (r"(?:\s|:|=|<=?|\u2264|~|\bof\b|\bis\b|\bmax(?:imum)?\b|\btyp(?:ical)?\b|"
       r"\bup to\b|\babout\b)*")
# the figure after the word, and before it
CLAIM_RE = {
    "esr": (re.compile(r"\bESR\b" + _IS + _OHM + _HZ, re.I),
            re.compile(_OHM + _HZ + r"\s*(?:max\.?\s*|typ\.?\s*)?ESR\b", re.I)),
    "ripple": (re.compile(r"\bripple(?:[ -]current)?(?:\s+rat(?:ing|ed))?\b" + _IS
                          + _AMP + _HZ, re.I),
               re.compile(_AMP + _HZ + r"\s*(?:rms\s*)?(?:of\s+)?ripple\b" + _HZ,
                          re.I))}
LOW_ESR_RE = re.compile(r"\b(?:very |ultra[- ]?)?low[- ]ESR\b", re.I)
# "do not swap for a low-ESR part", "in parallel with low-ESR ceramics"
NOT_ITS_OWN_RE = re.compile(
    r"\b(?:not?|never|instead of|rather than|than|unlike|versus|vs|without|"
    r"beside|across|parallel)\b[^.;,()]*$", re.I)
CERAMIC_RE = re.compile(r"ceramic|MLCC|\bX[5-8][RST]\b|\bY5V\b|\bC0G\b|\bNP0\b",
                        re.I)
SCALE = {"": 1.0, "k": 1e3, "m": 1e-3, "u": 1e-6, "\u00b5": 1e-6, "\u03bc": 1e-6}
HZ = {"": 1.0, "k": 1e3, "m": 1e6}
SAME = 0.02             # 1.516 A read as "1.5 A" is the same figure


def _read(m: re.Match) -> tuple[float, float | None]:
    g = m.groups()
    hz = next((float(g[i]) * HZ[(g[i + 1] or "").lower()] for i in range(2, len(g), 2)
               if g[i]), None)
    unit = g[1] if g[1] in SCALE else g[1].lower()      # "MOHM" is no megohm
    return float(g[0]) * SCALE[unit], hz


def claims(text: str) -> list[dict]:
    """[{q, value, hz, words}] in the order written; value None is "low ESR"."""
    out, seen = [], []
    for q, rxs in CLAIM_RE.items():
        for rx in rxs:
            for m in rx.finditer(text):
                at = m.span(1)
                if at in seen:
                    continue        # "ESR 30 mohm ESR": one figure
                seen.append(at)
                v, hz = _read(m)
                if v > 0:
                    out.append({"q": q, "value": v, "hz": hz,
                                "words": " ".join(m.group(0).split())})
    for m in LOW_ESR_RE.finditer(text):
        if not NOT_ITS_OWN_RE.search(text[max(0, m.start() - 60):m.start()]):
            out.append({"q": "esr", "value": None, "hz": None,
                        "words": m.group(0)})
    return out


def is_ceramic(texts: list[str], footprint: str) -> bool:
    return bool(any(CERAMIC_RE.search(t) for t in texts)
                or re.search(r"(?:^|:)C_?\d{4}(?:_|$)", footprint))


def _figure(q: str, text: str) -> tuple[float, float | None] | None:
    m = re.search((_OHM if q == "esr" else _AMP) + _HZ, text, re.I)
    if not m:
        return None
    got = _read(m)
    return got if got[0] > 0 else None


def stated(q: str, row: dict, ext: dict | None) -> tuple[dict | None, str | None]:
    """({value, hz, src}, None), or (None, the text it could not read), or
    (None, None) when the data has no such row."""
    unread = None
    rows = [(a.get("name"), a.get("value"), "its parts.json attribute")
            for a in row.get("attributes") or [] if isinstance(a, dict)]
    rows += [(r.get("param"), f"{r.get('value')} {r.get('unit') or ''}",
              "its extraction") for r in (ext or {}).get("abs_max") or []]
    for name, value, src in rows:
        if not ATTR_RE[q].search(str(name or "")):
            continue
        got = _figure(q, str(value))
        if got:
            return {"value": got[0], "hz": got[1], "src": src}, None
        if str(value).strip(" -"):
            unread = unread or f"{name} = {value}"
    return None, unread


def judge(claim: dict, data: dict) -> bool | None:
    """Is the part at least as good as the claim? None: the two figures are at
    frequencies that can't be compared."""
    if claim["value"] is None:
        return True             # "low ESR" and a figure to read: no limit given
    esr = claim["q"] == "esr"
    ok = data["value"] <= claim["value"] * (1 + SAME) if esr else \
        data["value"] >= claim["value"] * (1 - SAME)
    f, at = claim["hz"], data["hz"]
    if f is None or at is None or abs(f - at) <= 0.01 * f:
        return ok
    # both get better as the frequency rises
    return ok if (at < f) == ok else None

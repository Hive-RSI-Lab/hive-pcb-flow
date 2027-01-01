"""brief_volts.py - the input volts printed on the board against the input
volts in the brief (check_brief.py, brief_volts_label).

The hit: a planted fault. A board made for 15 to 20 V had "15-30V IN" printed
by both of its inputs, and no check read the print. Whoever wires 30 V to it
did what the board told them.

A silk text is an input label when it has volts and an input word ("15-20V
IN", "VIN 7-18V"), or a range of volts and no output word and its nearest
connector is one the brief names as an input. A text that names an input and an
output is left alone.

It fails when its range goes past the input range of the brief by more than
TOL at either end. Everything else is quiet or listed:

  - any range the brief gives for an input, a supply or what the board accepts
    counts, in doubt or not, and so does the label's own range anywhere in it;
  - only a plain sentence on an input with a range of its own can fail a label.
    A brief with one number ("24 V input") gives no limit, so it is listed;
  - a label with no volt in common with that range could be a second input. It
    is listed, and so is one that holds another input voltage of the brief.
"""
from __future__ import annotations

import re

import doctext
from shapely.ops import unary_union

TOL = 0.05              # "4.5-5.5 V" for USB's 4.4 to 5.25 is the same input
NEAR_MM = 5.0           # a label this near a connector's pads is that one's

_NUM = r"\d+(?:\.\d+)?"
_V = r"V(?:\s?[DA]C)?(?![\w])"
_RANGE = re.compile(
    rf"(?<![\w.\u00b1\u2212-])\+?(?P<a>{_NUM})\s*(?:{_V})?\s*(?:-|\u2013|\u2014|~"
    rf"|\.\.+|\u2026|to)\s*\+?(?P<b>{_NUM})\s*{_V}", re.I)
_ONE = re.compile(rf"(?<![\w.\u00b1\u2212-])\+?(?P<a>{_NUM})\s*{_V}", re.I)
_CAP = re.compile(r"\b(?:max(?:imum)?|up\s+to)\b|<=?|\u2264", re.I)
# on the silk; AIN, IN1 and EN are signals
_IN = re.compile(r"(?<![A-Za-z0-9])(?:IN|INPUT|VIN|V_IN|DCIN|SUPPLY)(?![A-Za-z0-9])", re.I)
_OUT = re.compile(r"(?<![A-Za-z0-9])(?:(?:V_?)?OUT|OUTPUTS?)(?![A-Za-z0-9])", re.I)
# in the brief
_ASKS = re.compile(r"\b(?:inputs?|V_?IN|supply|supplied|powered|fed|barrel|jack"
                   r"|runs?\s+(?:from|off|on)|(?:comes?|goes)\s+in)\b", re.I)
_TAKES = re.compile(r"\b(?:accepts?|tolerates?|operat(?:es|ing)|withstands?"
                    r"|surviv\w+|works?\s+(?:from|at|on))\b", re.I)
_LEAVES = re.compile(r"\b(?:outputs?|V_?OUT|leaves?|makes?|delivers?)\b", re.I)
_SIGNAL = re.compile(r"\b(?:analog(?:ue)?|signals?|logic|digital|enable|trigger"
                     r"|sens(?:e|or|ors|ing)|ADC|gate|audio|CV|GPIO|differential"
                     r"|measur\w+)\b", re.I)
# all a sentence may hold that only adds the volts to the one before it
_MORE = re.compile(rf"(?:\s|[,;:().|-]|{_RANGE.pattern.replace('(?P<a>', '(?:').replace('(?P<b>', '(?:')}"
                   rf"|{_NUM}\s*{_V}|(?:DC|AC|only|range|nominal|from|is|it|and|the)\b)+", re.I)
_SENTENCE = re.compile(r".+?(?:[.;!?](?=\s)|$)", re.S)
_REF = re.compile(r"\b(?:J|CN|P|X)\d+\b")


def ranges(text: str) -> list[tuple[float, float, int]]:
    """(low, high, where) of each range of volts in a text."""
    return [(float(m["a"]), float(m["b"]), m.start())
            for m in _RANGE.finditer(text) if float(m["a"]) < float(m["b"])]


def _ours(said: str, at: int, about: bool = False) -> bool:
    """Whether the volts at `at` belong to what comes in: an input word stands
    nearer them than an output word does, or the sentence has neither and the
    one before it is on an input (`about`)."""
    def gap(rx):
        return min((min(abs(m.start() - at), abs(m.end() - at))
                    for m in rx.finditer(said)), default=10 ** 6)
    ins, outs = min(gap(_ASKS), gap(_TAKES)), gap(_LEAVES)
    return ins < outs or about and ins == outs


def asked(text: str, doubt: re.Pattern) -> dict:
    """What the brief says of the input: `firm` ranges (low, high, line) from
    plain sentences, `loose` ones from all others that speak of an input or of
    what the board accepts, `ones` the single volts, `refs` the connectors,
    `all` every range in the file. A sentence after one on an input, in the same
    paragraph or item, still speaks of it: plainly when it has no words of its own
    ("Power input (J1): screw terminal. DC only, 18-30 V.")."""
    out: dict = {"firm": [], "loose": [], "ones": [], "refs": set(), "all": []}
    for line_at, block in doctext.pieces(text):
        about = unsure = False
        refs: set = set()
        for m in _SENTENCE.finditer(block):
            said, line = m[0], line_at(m.start() + len(m[0]) - len(m[0].lstrip()))
            got = ranges(said)
            out["all"] += [(a, b) for a, b, _ in got]
            asks = bool(_ASKS.search(said))
            unsure = bool("?" in said or doubt.search(said) or _SIGNAL.search(said)
                          or unsure and not asks)
            if asks:
                about, refs = True, set(_REF.findall(said))
            elif not about and not _TAKES.search(said):
                continue
            plain = not unsure and (asks or about and bool(_MORE.fullmatch(said)))
            for a, b, at in got:
                if _ours(said, at, about):
                    out["firm" if plain else "loose"].append((a, b, line))
                    if plain:
                        out["refs"] |= refs
            rest = _RANGE.sub(" ", said)
            out["ones"] += [(float(x["a"]), line) for x in _ONE.finditer(rest)
                            if _ours(rest, x.start(), about)]
    return out


def promised(text: str) -> tuple[float | None, float] | None:
    """The volts a label says may go in: its range, its one number twice, or
    (None, number) for a "max"."""
    if (got := ranges(text)):
        return min(a for a, _, _ in got), max(b for _, b, _ in got)
    ones = [float(m["a"]) for m in _ONE.finditer(text)]
    if not ones:
        return None
    return (None if _CAP.search(text) else min(ones)), max(ones)


def _within(a: float | None, b: float, lo: float, hi: float) -> bool:
    return (a is None or a >= lo * (1 - TOL)) and b <= hi * (1 + TOL)


def _nearest(bg, silk) -> str | None:
    """The connector a label stands by."""
    best = None
    for ref in {p.ref for p in bg.pads_of() if p.ref and _REF.fullmatch(p.ref)}:
        away = unary_union([p.poly for p in bg.pads_of(ref=ref)]).distance(silk.geom)
        if away <= NEAR_MM and (best is None or (away, ref) < best):
            best = (away, ref)
    return best[1] if best else None


def may_be_label(text: str) -> bool:
    return bool(_ONE.search(text) or _RANGE.search(text))


def judge(bg, want: dict, silks) -> tuple[list[dict], list[dict], list[str]]:
    """(labels past the brief, every label read, what is the reviewer's call)."""
    bad, seen, left = [], [], []
    known = [(a, b) for a, b, _ in want["firm"] + want["loose"]]
    for s in silks:
        text = " ".join((s.text or "").split())
        volts = promised(text) if s.kind == "text" else None
        if not volts or _OUT.search(text):
            continue
        if not _IN.search(text) and not (
                ranges(text) and want["refs"] and _nearest(bg, s) in want["refs"]):
            continue
        a, b = volts
        if not known and not want["ones"]:
            continue
        seen.append({"text": text, "side": {"F": "front", "B": "back"}[s.side], "volts": [a, b],
                     "pos": [round(s.pos[0], 2), round(s.pos[1], 2)]})
        if any(_within(a, b, lo, hi) for lo, hi in known) or volts in want["all"] \
                or a == b and any(abs(a - v) <= v * TOL for v, _ in want["ones"]):
            continue
        low = a or 0.0
        meets = [r for r in want["firm"] if low <= r[1] and b >= r[0]]
        inside = [v for v, _ in want["ones"] if _within(v, v, low, b)
                  and not any(_within(v, v, lo, hi) for lo, hi, _ in meets)]
        if meets and not inside and not any(
                low <= hi and b >= lo for lo, hi, _ in want["loose"]):
            lo, hi, line = max(meets, key=lambda r: r[1] - r[0])
            bad.append({**seen[-1], "brief": [lo, hi], "line": line})
            continue
        said = ", ".join(dict.fromkeys(
            [f"{lo:g} to {hi:g} V" for lo, hi in known]
            + [f"{v:g} V" for v, _ in want["ones"]]))
        left.append(f"\"{text}\" is printed on the {seen[-1]['side']} at ({s.pos[0]:.1f}, "
                    f"{s.pos[1]:.1f}), and what requirements.md says of inputs is "
                    f"{said}: is the label right?")
    return bad, seen, left

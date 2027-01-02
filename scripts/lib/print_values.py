"""print_values.py - the ratings printed on the board against its parts, its nets,
its other print and the brief.

The hit: four planted faults no check read. A board for 15 to 20 V DC had "IN
15-20V AC/DC" on its back, or "IN 15-20V DC 0.5A" above outputs of 18 W, or "15-20V
CENTRE -" by a jack whose centre pin is the supply, or "F1: FUSE 5A" by a 1.5 A
fuse. Whoever wires, feeds or repairs the board goes by the print.

From the board alone (check_silk):

- `print_centre_sign` (error): a sign or word after CENTRE or CENTER (TIP, and
  SLEEVE the other way round) against the nets on a barrel jack's pins. Judged only
  where pad 1 is known to be the centre: KiCad's BarrelJack footprints, and pins
  named so. One of the two pins has to be on a ground net. With jacks that differ,
  the text belongs to the one it stands by.
- `print_fuse_size` (error when more amps are printed than the fuse's, else a
  warning): "F1 5A", "FUSE T2A" against the amps in the fuse's Value, or in its part
  data when the Value has none. A holder's own rating is only an upper limit. A
  number that is another of the fuse's own ratings (its trip current) passes.
- `print_input_current`: an input's printed volts and amps against the outputs
  printed on the same board ("+12V 1A"), with no loss counted. An error when one
  output alone takes more than the input's highest volts times its amps. A warning
  when all outputs together take more at its lowest volts. An output counts when its
  text has an output word, or its volts are a net's name. Volts inside the input's
  own range are a feed-through and don't count.

From the brief (check_brief):

- `brief_ac_label` (error): AC printed on an input where a plain sentence of the
  brief gives the input as DC, and the brief nowhere speaks of AC.
- `brief_current_label` (error): an output printed with more amps than any the
  brief gives for those volts, when a plain sentence gives some.

What can't be held to anything is in the facts, or listed for the reviewer. Not read:
drawn polarity symbols, a converter's own current limit, and less current printed
than the brief asks.
"""
from __future__ import annotations

import re

import brief_volts
import doctext
import silk_labels
from checklib import violation

SCRIPT = "check_silk"
TOL = 0.05
JACK_MM = 15.0         # a polarity text this near a jack can be that jack's
FUSE_MM = 5.0          # a fuse text with no name on it, this near a fuse

_NUM = r"\d+(?:\.\d+)?"
_AMPS = re.compile(rf"(?<![\w.])(?P<n>{_NUM})\s*(?P<m>m?)A(?:mps?)?(?![A-Za-z0-9])")
# a fuse's amps with its speed: T2A, F500mA, 2AT
_FUSE_AMPS = re.compile(rf"(?<![\w.])[TFM]?\s?(?P<n>{_NUM})\s*(?P<m>m?)A(?:mps?|[TFLH]{{1,2}})?"
                        r"(?![A-Za-z]|\d)", re.I)
_PAIR = re.compile(rf"(?<![\w.])(?P<s>[+-]?)(?P<v>{_NUM})\s*V(?:\s?DC)?(?:\s*(?:[@,/:=-]|MAX)?\s*)"
                   rf"(?P<n>{_NUM})\s*(?P<m>m?)A(?![A-Za-z0-9])", re.I)
_AC = re.compile(r"(?:(?<=\d)\s?V\s?|(?<![A-Za-z0-9_])V?)AC(?![A-Za-z0-9_])(?!\s*[- ]?COUPL)", re.I)
_FUSE = re.compile(r"(?<![A-Za-z])(?:(?:POLY|PTC)[ -]?)?FUSE[DS]?(?![A-Za-z])", re.I)
_FUSE_REF = re.compile(r"(?<![A-Za-z0-9])F\d+(?![\d.]*\s*m?A(?![A-Za-z]))(?![\d.])")
_HOLDER = re.compile(r"HOLDER|CLIP|SOCKET", re.I)
_TRIPS = re.compile(r"\bTRIPS?\b", re.I)
_MINUS = str.maketrans({"\u2212": "-", "\u2013": "-", "\u2014": "-"})

_SAYS = (r"(?:[\s:=-]*(?P<w>POS(?:ITIVE)?|NEG(?:ATIVE)?|PLUS|MINUS|GND|GROUND)(?![A-Z])"
         r"|[\s:=]*(?:PIN\s*)?(?:IS\s*)?\(?(?P<g>[+-])(?:VE)?(?!\s*[\dA-Z]*\d)"
         r"(?!\s+(?!SLEEVE|RING|OUTER|BARREL|TIP|PIN)[A-Z]))")
_CENTRE = re.compile(rf"(?<![A-Z])(?P<at>CENT(?:RE|ER)|CTR|TIP|SLEEVE)(?![A-Z])(?:\s*PIN)?{_SAYS}")
_BEFORE = re.compile(r"(?<![A-Z\d])(?P<g>[+-]|POSITIVE|NEGATIVE)\s*(?P<at>CENT(?:RE|ER)|TIP|SLEEVE)(?![A-Z])")
_JACK = re.compile(r"^BarrelJack", re.I)
_CENTRE_PIN = re.compile(r"^(?:TIP|CENT(?:RE|ER)(?:[ _-]?PIN)?)$", re.I)
_SLEEVE_PIN = re.compile(r"^(?:SLEEVE|BARREL|RING|SHELL)$", re.I)


def _amps(m) -> float:
    return float(m["n"]) * (0.001 if m["m"] else 1.0)


def lines(silks) -> list[tuple]:
    """(text item, one line of it in plain signs)."""
    return [(s, " ".join(ln.translate(_MINUS).split()))
            for s in silks if s.kind == "text" and s.text
            for ln in re.split(r"\\n|\n", s.text) if ln.strip()]


def _side(s) -> str:
    return {"F": "front", "B": "back"}[s.side]


def _find(s, line, severity, refs, msg, kind, net=None, **more):
    return violation(SCRIPT, severity, s.pos, f"{s.side}.SilkS", net, refs,
                     f"\"{line}\" is printed on the {_side(s)}, {msg}", SCRIPT, kind=kind,
                     text=line, **more)


# ------------------------------------------------------------ the centre pin

def centre_signs(b) -> dict[str, tuple[str, str]]:
    """{jack: (sign of its centre pin, the net there)}; the sign is "" when the
    nets don't tell."""
    out = {}
    for ref, part in b.parts.items():
        pads = [p for p in b.pads.get(ref, []) if p.number]
        mid = [p for p in pads if _CENTRE_PIN.match(p.pinfunction or "")]
        ring = [p for p in pads if _SLEEVE_PIN.match(p.pinfunction or "")]
        if not (mid and ring):
            if not _JACK.match(part.name):
                continue
            mid = [p for p in pads if p.number == "1"]
            ring = [p for p in pads if p.number == "2"]
        nets = [{p.net for p in side if b.h._named(p.net)} for side in (mid, ring)]
        ground = [any(silk_labels.GROUND.match(silk_labels._last(n)) for n in side) for side in nets]
        sign = "" if ground[0] == ground[1] or not mid or not ring else "-" if ground[0] else "+"
        out[ref] = (sign, next(iter(sorted(nets[0])), ""))
    return out


def _sign(m) -> str:
    said = m.groupdict()
    word = (said.get("w") or said["g"]).upper()
    sign = "+" if word[0] in "+P" else "-"
    return {"+": "-", "-": "+"}[sign] if m["at"] == "SLEEVE" else sign


def centre(b, said) -> tuple[list[dict], list[dict]]:
    jacks = centre_signs(b)
    bad, seen = [], []
    for s, line in said:
        up = line.upper()
        m = _CENTRE.search(up) or _BEFORE.search(up)
        if not m or m["at"] in ("TIP", "SLEEVE") and not jacks:
            continue
        near = sorted((b.copper[r].distance(s.geom), r) for r in jacks)
        mine = [r for d, r in near if d <= JACK_MM][:1]
        if len({jacks[r][0] for r in jacks}) == 1:
            mine = mine or [near[0][1]]
        ref = mine[0] if mine else None
        sign, net = jacks.get(ref, ("", ""))
        seen.append({"text": line, "says": _sign(m), "jack": ref, "centre": sign or None})
        if sign and sign != _sign(m):
            other = "ground" if sign == "-" else "the supply"
            bad.append(_find(
                s, line, "error", [ref], f"and the centre pin of {ref} is on {net}, {other}. A plug "
                "wired by the print puts the supply in backwards", "print_centre_sign", net,
                ref=ref, printed=_sign(m), centre=sign))
    return bad, seen


# ------------------------------------------------------------ fuses

def _rated(b, ref) -> tuple[list[float], list[float]]:
    """(the fuse's amps, every other amps its data names)."""
    part, row = b.parts[ref], b.rows.get(ref) or {}
    def read(text):
        return [_amps(m) for m in _FUSE_AMPS.finditer(str(text or "").translate(_MINUS))]
    first, more = read(part.value), []
    for a in row.get("attributes") or []:
        if isinstance(a, dict) and re.search(r"current|rat", str(a.get("name")), re.I):
            got = read(a.get("value"))
            if re.search(r"trip|break|interrupt", str(a.get("name")), re.I):
                more += got
            else:
                first = first or got
                more += got
    for key in ("description", "Description", "Rating"):
        more += read(row.get(key)) + read(part.props.get(key))
    return first[:1], first[1:] + more


def fuses(b, said) -> tuple[list[dict], list[dict]]:
    bad, seen = [], []
    all_ = [r for r in b.parts if re.fullmatch(r"F\d+", r) and r in b.copper]
    for s, line in said:
        names = _FUSE_REF.findall(line)
        if not names and not _FUSE.search(line):
            continue
        amps = [_amps(m) for m in _FUSE_AMPS.finditer(line)]
        if len(amps) != 1 or len(names) > 1:
            continue
        near = sorted((b.copper[r].distance(s.geom), r) for r in all_)
        ref = (names[0] if names else near[0][1] if len(near) == 1
               or near and near[0][0] <= FUSE_MM else None)
        rated, more = _rated(b, ref) if ref in all_ else ([], [])
        seen.append({"text": line, "says_a": amps[0], "fuse": ref, "rated_a": rated[0] if rated else None})
        if not rated:
            continue
        part = b.parts[ref]
        over = amps[0] > rated[0] * (1 + TOL)
        if any(abs(amps[0] - a) <= a * TOL for a in rated + more) \
                or _HOLDER.search(f"{part.name} {part.value}") and not over:
            continue
        bad.append(_find(
            s, line, "error" if over else "warning", [ref],
            f"and {ref} is a {rated[0]:g} A fuse. Whoever replaces it goes by the print"
            + (", and a bigger one lets a fault heat the board" if over else ""),
            "print_fuse_size", ref=ref, printed_a=amps[0], rated_a=rated[0]))
    return bad, seen


# ------------------------------------------------------------ amps in, amps out

def outputs(said, nets, inside=()) -> dict[float, tuple[float, str]]:
    """{volts: (amps, its line)} of the outputs the board prints."""
    rails = set()
    for n in nets:
        m = re.fullmatch(r"(-?\d+(?:\.\d+)?)V", n)
        if m:
            rails.add(float(m[1]))
    out: dict = {}
    for _s, line in said:
        if brief_volts._IN.search(line) or _AC.search(line) or _FUSE.search(line) \
                or _FUSE_REF.search(line):
            continue
        for m in _PAIR.finditer(brief_volts._RANGE.sub(" ", line)):
            v = float(m["v"]) * (-1 if m["s"] == "-" else 1)
            if v not in rails and not brief_volts._OUT.search(line) \
                    or any(lo * (1 - TOL) <= v <= hi * (1 + TOL) for lo, hi in inside):
                continue
            if _amps(m) > out.get(v, (0, ""))[0]:
                out[v] = (_amps(m), line)
    # "OUT 5V 3A / 9V 2A" with no such nets is one output at a time
    named = {v: got for v, got in out.items() if v in rails}
    if named or len(out) < 2:
        return named or out
    top = max(out, key=lambda v: abs(v) * out[v][0])
    return {top: out[top]}


def input_current(b, said) -> tuple[list[dict], list[dict]]:
    ins = []
    for s, line in said:
        volts, amps = brief_volts.promised(line), [_amps(m) for m in _AMPS.finditer(line)]
        if brief_volts._IN.search(line) and not brief_volts._OUT.search(line) \
                and not _AC.search(line) and not _FUSE.search(line) and volts and len(amps) == 1:
            ins.append((s, line, volts[0] or volts[1], volts[1], amps[0]))
    if not ins:
        return [], []
    nets = {b.h._norm(p.net) for ps in b.pads.values() for p in ps if p.net}
    out = outputs(said, nets, [(lo, hi) for _, _, lo, hi, _ in ins])
    need = {v: abs(v) * a for v, (a, _) in out.items()}
    total, top = sum(need.values()), max(need.values(), default=0.0)
    # two inputs may share the load, and two labels of one input say the same
    gives = max(lo * a for _, _, lo, _, a in ins)
    bad, seen = [], []
    for s, line, lo, hi, a in ins:
        seen.append({"text": line, "volts": [lo, hi], "amps": a,
                     "outputs_w": round(total, 2) if need else None})
        alone = top > max(h * x for _, _, _, h, x in ins) * (1 + TOL)
        if not need or not alone and total <= gives * (1 + TOL):
            continue
        what = " and ".join(f"{v:+g} V {out[v][0]:g} A" for v in sorted(out, reverse=True))
        bad.append(_find(
            s, line, "error" if alone else "warning", [],
            f"and the outputs it prints ({what}) take {total:.3g} W. That is {total / lo:.2g} A "
            f"at {lo:g} V before any loss, so a supply picked by the print is too small",
            "print_input_current", printed_a=a, needed_a=round(total / lo, 3), outputs_w=round(total, 2)))
    return bad, seen


def findings(b) -> tuple[list[dict], dict]:
    """(violations, the printed_ratings fact) of a silk_labels.Board."""
    said = lines(b.silks)
    out, fact = [], {}
    for name, rule in (("centre", centre), ("fuses", fuses), ("inputs", input_current)):
        bad, seen = rule(b, said)
        out += bad
        if seen:
            fact[name] = seen
    return out, fact


# ------------------------------------------------------------ against the brief

_NO_AC = re.compile(r"\b(?:no|not|never|nor|without)\s+(?:for\s+|an?\s+|accept\w*\s+)?(?:\d+\s*)?V?AC\b", re.I)
_DC = re.compile(r"(?:(?<=\d)\s?V\s?|(?<![A-Za-z0-9_/-])V?)DC(?![A-Za-z0-9_/]|-to-)(?!\s*[-/]?\s*(?:to\s+)?DC)", re.I)


def dc_input(text: str, doubt: re.Pattern) -> tuple[int | None, bool]:
    """(the line that plainly gives the input as DC, whether the brief speaks of
    AC anywhere)."""
    plain = _NO_AC.sub(" ", text)
    ac = bool(_AC.search(plain) or re.search(r"\bmains\b", plain, re.I))
    for line_at, block in doctext.pieces(text):
        for m in brief_volts._SENTENCE.finditer(block):
            said = _NO_AC.sub(" ", m[0])
            at = _DC.search(said)
            if at and brief_volts._ASKS.search(said) and "?" not in said \
                    and not doubt.search(said) and not brief_volts._SIGNAL.search(said) \
                    and brief_volts._ours(said, at.start()):
                return line_at(m.start() + len(m[0]) - len(m[0].lstrip())), ac
    return None, ac


def asked_amps(text: str, doubt: re.Pattern) -> dict[float, list[tuple[float, int, bool]]]:
    """{volts: [(amps, line, said plainly)]} that the brief gives: the amps after
    the volts, up to the next volts, and those right before ("3 A at 5 V")."""
    out: dict = {}
    volt = re.compile(rf"(?<![\w.])(?P<s>[+-]?)\s?(?P<v>{_NUM})\s*V(?:\s?DC)?(?![\w])", re.I)
    for line_at, block in doctext.pieces(text.translate(_MINUS)):
        for m in brief_volts._SENTENCE.finditer(block):
            said, line = m[0], line_at(m.start() + len(m[0]) - len(m[0].lstrip()))
            gone = [r.span() for r in brief_volts._RANGE.finditer(said)]
            vs = [v for v in volt.finditer(said) if not any(a <= v.start("v") < z for a, z in gone)]
            firm = "?" not in said and not doubt.search(said)
            starts = sorted([v.start() for v in vs] + [a for a, _ in gone] + [len(said)])
            for v in vs:
                value = float(v["v"]) * (-1 if v["s"] == "-" else 1)
                end = next(x for x in starts if x > v.start())
                got = [(_amps(a), line, firm) for a in _AMPS.finditer(said, v.end(), end)]
                before = re.search(rf"(?<![\w.])(?P<n>{_NUM})\s*(?P<m>m?)A\s*(?:max\s*)?"
                                   r"(?:at|on|from|@|/|x)?\s*(?:the\s+)?$", said[:v.start()])
                if before:
                    got.append((_amps(before), line, False))
                out.setdefault(value, []).extend(got)
    return out


def against_brief(text: str, doubt: re.Pattern, silks, want: dict, nearest
                  ) -> tuple[list[dict], list[str]]:
    """(what the print says against the brief, what is the reviewer's call).
    `want` is brief_volts.asked's, `nearest` gives the connector a text is by."""
    bad, left = [], []
    said = lines(silks)
    dc, ac = dc_input(text, doubt)
    for s, line in said:
        if not _AC.search(line) or brief_volts._OUT.search(line):
            continue
        if not (brief_volts._IN.search(line) or brief_volts.may_be_label(line)
                and want["refs"] and nearest(s) in want["refs"]):
            continue
        if dc and not ac and brief_volts.may_be_label(line):
            bad.append({"kind": "brief_ac_label", "pos": s.pos, "text": line, "side": _side(s), "line": dc,
                        "msg": "gives the input as DC. Whoever wires AC to it did what the print says"})
        elif not ac:
            left.append(f"\"{line}\" is printed on the {_side(s)}, and requirements.md nowhere speaks "
                        "of AC: is the label right?")
    asks = None
    for s, line in said:
        pairs = [] if brief_volts._IN.search(line) or _FUSE.search(line) or _AC.search(line) else \
            list(_PAIR.finditer(brief_volts._RANGE.sub(" ", line)))
        for m in pairs:
            asks = asked_amps(text, doubt) if asks is None else asks
            v, a = float(m["v"]) * (-1 if m["s"] == "-" else 1), _amps(m)
            got = asks.get(v, []) + (asks.get(-v, []) if not m["s"] else [])
            top = max(got, default=None)
            if top is None or a <= top[0] * (1 + TOL):
                continue
            if any(firm for _, _, firm in got):
                bad.append({"kind": "brief_current_label", "pos": s.pos, "text": line, "side": _side(s),
                            "line": top[1], "printed": a, "brief": top[0],
                            "msg": f"gives {top[0]:g} A at most for {v:g} V. Whoever loads the board "
                            "goes by the print"})
            else:
                left.append(f"\"{line}\" is printed on the {_side(s)}, and requirements.md (line {top[1]}) "
                            f"speaks of {top[0]:g} A for {v:g} V: is the label right?")
    return bad, left

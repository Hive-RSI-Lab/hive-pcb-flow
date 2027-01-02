"""builder_words.py - the words on the board that tell its builder what to do.

The hit: three planted faults no check read. The word CUT was gone from a closed
solder link that bridges the power switch, so OFF did nothing and nothing said why.
The front copper said BOT and the back copper TOP, which is how a film gets mounted
the wrong way round. And the back said "SPRAY BOTH SIDES WITH SILICONE COAT" on a
board whose fuse is a resettable one that must not be coated.

- `link_words_missing` (warning): a solder link that is closed as made, with no words
  by it: nothing says what it joins or that it is there to be cut. Any words count
  that stand by it and aren't another part's, and so does its reference in a text
  elsewhere ("CUT JP1 FOR 3V3").
- `side_word_wrong` (error): TOP, FRONT or COMPONENT SIDE in the back copper, BOT,
  BACK or SOLDER SIDE in the front copper, or layer numbers (L1, L2) in two or more
  copper layers that count wrong. On the silk only when both sides are turned round:
  one word there may speak of the case or the rack.
- `coat_over_part`: print that asks for a coat, spray or potting and excepts nothing.
  An error when the board has a sensor or microphone with an opening, or a resettable
  fuse: coats soak into it and change how it trips (Vishay 29264, which allows only
  solvent-free acrylic or epoxy, so print that names one of those is a warning). A
  warning too when the call is for the whole board and there are connectors, switches
  or trimmers on it.

Not read: drawn scissors, a coat asked for only in the notes, and words in copper that
run the wrong way (KiCad's DRC has a rule for that).
"""
from __future__ import annotations

import re

import silk_labels
from checklib import violation

SCRIPT = "check_silk"
LINK_MM = 4.0          # words this near a link can be the link's
TOUCH_MM = 1.0         # and this near they are, whatever stands by

_LINK = re.compile(r"(?:SOLDER|SMT|SMD)?[-_ ]?JUMPER|^JP\d|SOLDER[-_]?BRIDGE", re.I)
_CLOSED = re.compile(r"BRIDGED|(?:^|[-_])NC(?:[-_]|$)|(?:^|[-_])CLOSED(?:[-_]|$)", re.I)
_LINK_REF = re.compile(r"^(?:JP|SJ|SB|LK|R?JMP)\d+", re.I)
_LINK_WORD = re.compile(r"\b(?:CUT|OPEN|CLOSED?|BRIDGED?|JUMPER|BYPASS|LINK|SEVER|DEFAULT)\b", re.I)

_FRONT = re.compile(r"(?:(?:TOP|FRONT)(?:[ _-]?(?:LAYER|SIDE|COPPER|CU))?|F\.?CU|COMP(?:ONENT)?[ _-]SIDE)$", re.I)
_BACK = re.compile(r"(?:(?:BOT|BOTTOM|BACK)(?:[ _-]?(?:LAYER|SIDE|COPPER|CU))?|B\.?CU|SOLDER[ _-]SIDE)$", re.I)
_LAYER_NO = re.compile(r"(?:L|LAYER|LYR)[ _-]?(\d{1,2})$", re.I)

_COAT = re.compile(r"\b(?:CONFORMAL(?:LY)?|(?:SILICONE?|ACRYLIC|EPOXY|PARYLENE|URETHANE)\s+COAT(?:ING)?|LACQUER|VARNISH"
                   r"|POTTING|POT\s+(?:WITH|IN|THE|THIS|BOARD|ALL)|ENCAPSULATE|SPRAY|COAT\s+(?:WITH|THE|THIS|BOTH|ALL"
                   r"|BOARD|ENTIRE|WHOLE|TOP|BOTTOM|SIDES?|AFTER))\b", re.I)
_EXCEPT = re.compile(r"\b(?:NO|NOT|DON'?T|NEVER|WITHOUT|AVOID|EXCEPT|EXCL\w*|BUT|MASK(?:ED)?|KEEP|FREE|CLEAR"
                     r"|UNCOATED|ONLY)\b", re.I)
_WHOLE = re.compile(r"\b(?:BOTH\s+SIDES|ALL(?:\s+OVER)?|WHOLE|ENTIRE|COMPLETE(?:LY)?|EVERYTHING)\b", re.I)

_MILD = re.compile(r"\b(?:ACRYLIC|EPOXY|AR|ER)\b", re.I)

_RESETS = re.compile(r"(?<![A-Z])P?PTC(?![A-Z])|POLY-?(?:FUSE|SWITCH)|RESETT?ABLE|MULTIFUSE", re.I)
_FUSE = re.compile(r"^(?:F|PTC|RT|FU)\d", re.I)
_VENTED = re.compile(r"HUMIDITY|BAROMET|PRESSURE[ _-]SENSOR|MICROPHONE|\bMEMS[ _-]MIC|GAS[ _-]SENSOR|AIR[ _-]QUALITY"
                     r"|\b(?:SHT[1-4]\d|BME[2-7]\d\d|BMP[1-5]\d\d|HDC[1-3]\d{3}|SGP[34]\d|LPS\d\d|MS5\d{3}|SPH0\w+|ICS-?43\d+"
                     r"|INMP\d+)", re.I)
_CONTACT = re.compile(r"^(?:Connector|TerminalBlock|Button_Switch|Potentiometer|Relay)|BarrelJack|Pin(?:Header|Socket)"
                      r"|TerminalBlock|JST_|Molex_|Shrouded|Jack_|SW_|Potentiometer", re.I)


def _names(refs) -> str:
    refs = sorted(refs, key=lambda r: (re.sub(r"\d", "", r), int(re.sub(r"\D", "", r) or 0)))
    return ", ".join(refs[:6]) + (f" and {len(refs) - 6} more" if len(refs) > 6 else "")


# ------------------------------------------------------------ closed links

def closed_links(b) -> dict[str, list[str]]:
    """{link: the nets it joins} of the solder links that leave the fab closed."""
    out = {}
    for node in b.h._kids(b.root, "footprint"):
        part = silk_labels.Part(b.h, node)
        if part.ref not in b.pads or part.name.upper().startswith("NETTIE"):
            continue
        if not (_LINK.search(part.name) or _LINK_REF.match(part.ref)):
            continue
        tied = [s for n in b.h._kids(node, "net_tie_pad_groups") for s in b.h._strs(n) if "," in s]
        some = re.search(r"BRIDGED_?(\d{2,})(?![\dA-Z])", part.name, re.I)      # Bridged12: pads 1 and 2 of three
        nets = {p.net for p in b.pads[part.ref] if p.net and (not some or str(p.number) in some[1])}
        if (tied or _CLOSED.search(part.name)) and len(nets) > 1:
            out[part.ref] = sorted(nets)
    return out


def _speaks_of(b, ref, s, box) -> bool:
    """Is this text about the link, and not about the part next to it?"""
    if not re.search(r"[A-Za-z]{2}|\d\s?[VA]\b|\+\d", s.text) or silk_labels._about_another(b, ref, s.text):
        return False
    mine = box.distance(b.copper[ref])
    if mine <= TOUCH_MM or _LINK_WORD.search(s.text):
        return True
    return not any(r != ref and r in b.parts and b.parts[r].side == s.side and g.distance(box) < mine
                   for r, g in b.copper.items())


def check_links(b) -> tuple[list[dict], list[dict]]:
    bad, seen = [], []
    for ref, nets in closed_links(b).items():
        side = b.parts[ref].side
        near = [s.text for s, box in b.near(b.copper[ref], LINK_MM, side) if _speaks_of(b, ref, s, box)]
        named = [s.text for s, _ in b.texts if re.search(rf"(?<![A-Za-z0-9]){re.escape(ref)}(?![0-9])", s.text)]
        seen.append({"ref": ref, "words": (near or named)[:3]})
        if near or named:
            continue
        value = b.parts[ref].value or ""
        x0, y0, x1, y1 = b.copper[ref].bounds
        bad.append(violation(
            SCRIPT, "warning", ((x0 + x1) / 2, (y0 + y1) / 2), f"{side}.SilkS", nets[0], [ref],
            f"{ref} joins {' and '.join(nets)} as the board is made, and nothing printed by it says what it is "
            "for or that it has to be cut to part them"
            + (f". Its Value does: {value}" if re.search(r"\bcut\b", value, re.I) else ""), SCRIPT, kind="link_words_missing", ref=ref, nets=nets))
    return bad, seen


# ------------------------------------------------------------ which side is which

def copper_words(b) -> list[tuple[str, int, tuple[float, float]]]:
    """[(text, its copper layer counted from the front, place)]; the last layer
    is the back."""
    h = b.h
    order = [s for n in h._kids(b.root, "layers") for row in n[1:] if isinstance(row, list)
             for s in h._strs(row)[:1] if s.endswith(".Cu")]
    order.sort(key=lambda s: (s != "F.Cu", s == "B.Cu", int(re.sub(r"\D", "", s) or 0)))
    out = []
    for kind, owner in [("gr_text", b.root), *(("fp_text", f) for f in h._kids(b.root, "footprint"))]:
        for node in h._kids(owner, kind):
            ly = h._kid(node, "layer")
            words = h._strs(node)
            name = next(iter(h._strs(ly)), "") if ly is not None else ""
            if name not in order or not words or h._hidden(node):
                continue
            at = h._nums(h._kid(node, "at"))
            if owner is not b.root:
                x, y, a = (h._nums(h._kid(owner, "at")) + [0.0])[:3]
                dx, dy = h._rot(at[0], at[1], -a)
                at = [x + dx, y + dy]
            out += [(ln.strip(), order.index(name), (at[0], at[1]))
                    for ln in re.split(r"\\n|\n", words[-1] if kind == "gr_text" else words[1 if len(words) > 1 else 0])
                    if ln.strip()]
    return [(t, len(order) - 1 if i == len(order) - 1 else i, at) for t, i, at in out], len(order)


def check_sides(b) -> tuple[list[dict], list[dict]]:
    words, n = copper_words(b)
    bad, seen = [], []

    def wrong(text, pos, layer, msg):
        bad.append(violation(SCRIPT, "error", pos, layer, None, [], msg, SCRIPT, kind="side_word_wrong", text=text))

    numbered = [(t, int(_LAYER_NO.match(t)[1]), i, at) for t, i, at in words if _LAYER_NO.match(t)]
    for t, i, at in words:
        said = 0 if _FRONT.match(t) else n - 1 if _BACK.match(t) else None
        if said is None:
            continue
        seen.append({"text": t, "copper": i + 1})
        if said != i and i in (0, n - 1):
            here, there = ("front", "back") if i == 0 else ("back", "front")
            wrong(t, at, "F.Cu" if i == 0 else "B.Cu",
                  f"\"{t}\" stands in the copper of the {here}. A maker who goes by it takes this layer for the "
                  f"{there} and can build the board as its own mirror image")
    if len({i for _, _, i, _ in numbered}) > 1:
        for t, no, i, at in numbered:
            seen.append({"text": t, "copper": i + 1})
            if no != i + 1:
                wrong(t, at, "F.Cu" if i == 0 else "B.Cu" if i == n - 1 else f"In{i}.Cu",
                      f"\"{t}\" stands in copper layer {i + 1} of {n}, counted from the front. A maker who goes by "
                      "it stacks the layers in the wrong order")
    ink = {side: [s for s in b.silks if s.kind == "text" and s.side == side and rule.match((s.text or "").strip())]
           for side, rule in (("F", _BACK), ("B", _FRONT))}
    if ink["F"] and ink["B"]:
        for side, other in (("F", "front"), ("B", "back")):
            s = ink[side][0]
            wrong(s.text.strip(), s.pos, f"{side}.SilkS", f"\"{s.text.strip()}\" is printed on the {other}, and the "
                  "other side's word is turned round too. Whoever builds the board goes by them")
    return bad, seen


# ------------------------------------------------------------ a coat

def _about(b, ref) -> str:
    """What the board file and the part's data say a part is."""
    part, row = b.parts[ref], b.rows.get(ref) or {}
    return " ".join(str(x) for x in [part.fpid, *part.props.values(), b.words.get(ref, ""),
                                     row.get("description"), row.get("category"), row.get("mpn")] if x)


def check_coat(b) -> tuple[list[dict], list[dict]]:
    bad, seen = [], []
    for s in b.silks:
        text = " ".join(re.split(r"\\n|\s+", s.text or "")) if s.kind == "text" else ""
        if not _COAT.search(text):
            continue
        fitted = [r for r in b.parts if r in b.pads]
        fuses = [r for r in fitted if _FUSE.match(r) and _RESETS.search(_about(b, r))]
        vented = [r for r in fitted if r.startswith(("U", "MK", "MIC", "IC", "S", "M")) and _VENTED.search(_about(b, r))]
        contacts = [r for r in fitted if _CONTACT.search(b.parts[r].fpid) and not _LINK.search(b.parts[r].name)]
        free = bool(_EXCEPT.search(text))
        seen.append({"text": text, "excepts": free, "must_stay_free": sorted(fuses + vented), "contacts": len(contacts)})
        harmed = fuses + vented
        if free or not harmed and not (contacts and _WHOLE.search(text)):
            continue
        why = []
        if fuses:
            one = len(fuses) == 1
            why.append(f"{_names(fuses)} {'is a resettable fuse' if one else 'are resettable fuses'}, and a coat soaks "
                       f"into {'it' if one else 'them'} and changes when {'it trips' if one else 'they trip'}"
                       + (" unless it is free of solvent" if _MILD.search(text) else ""))
        if vented:
            why.append(f"{_names(vented)} measures through an opening that a coat closes")
        if contacts and _WHOLE.search(text):
            why.append(f"a coat in {_names(contacts)} keeps the contacts apart")
        bad.append(violation(
            SCRIPT, "error" if vented or fuses and not _MILD.search(text) else "warning", s.pos, f"{s.side}.SilkS", None, harmed or contacts[:6],
            f"\"{text}\" is printed on the {'front' if s.side == 'F' else 'back'}, and it excepts nothing: "
            + "; ".join(why), SCRIPT, kind="coat_over_part", text=text))
    return bad, seen


def findings(b) -> tuple[list[dict], dict]:
    """(violations, the builder_words fact) of a silk_labels.Board."""
    b.words = {}
    for node in b.h._kids(b.root, "footprint"):
        ref = silk_labels.Part(b.h, node).ref
        b.words[ref] = " ".join(t for k in ("descr", "tags") for n in b.h._kids(node, k) for t in b.h._strs(n))
    out, fact = [], {}
    for name, rule in (("links", check_links), ("sides", check_sides), ("coat", check_coat)):
        bad, seen = rule(b)
        out += bad
        if seen:
            fact[name] = seen
    return out, fact

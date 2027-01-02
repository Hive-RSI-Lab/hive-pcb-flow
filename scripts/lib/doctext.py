"""doctext.py - a board document (markdown, or report_gen's LaTeX) as plain
claims: its words without markup, cut into blocks and sentences, and whether a
sentence states something or only supposes, denies or remembers it.

Shared by check_requirements.py (which side a part is on) and docboard.py
(pins, poles and part numbers). Offsets always keep their line number.
"""
from __future__ import annotations

import re

# a paragraph, a list item, a table row or a heading
BLOCK_END = re.compile(r"\n\s*\n|\n(?=\s*(?:[-*|#]\s|\d+[.)]\s|\\item))"
                       r"|\\\\|\\item\b")
SENTENCE_END = re.compile(BLOCK_END.pattern + r"|(?<!\be\.g)(?<!\bi\.e)[.;!?](?=\s)")
# what makes a sentence a supposition, an older state or somebody else's words
NOT_A_CLAIM = re.compile(
    r"\b(?:if|unless|whether|could|would|might|may|was|were|had|previously"
    r"|originally|formerly|says?|said|claims?|claimed|instead\s+of"
    r"|rather\s+than|until|when|not|no\s+longer)\b", re.I)
# "like a TPA3116D2", "TPA3116D2's rating", "TPA3116D2 pin-compatible"
_COMPARED_BEFORE = re.compile(
    r"\b(?:like|than|vs\.?|versus|unlike|as|or|for|from|to|replac\w+|swap\w*"
    r"|alternat\w+|second[\s-]source|compatible\s+with|pairs?\s+with|drives?"
    r"|feeds?|via|per|and|with|sibling|family|named?)\s+(?:the\s+|an?\s+)?"
    r"[\"(]?$", re.I)
_COMPARED_AFTER = re.compile(
    r"['\u2019]s?\b|\s+(?:or\b|family\b|class\b|variant\b|footprint\b|was\b"
    r"|were\b|is\s+not\b|(?:could|did|does|would)\s+not\b|(?:pin[\s-])?"
    r"compatible\b|once\b|instead\b|datasheet\b|eval\w*\b)", re.I)


def plain(text: str, tex: bool) -> str:
    """The words without their markup. Line breaks stay, so an offset still
    gives the line number."""
    if tex:
        text = text.replace(r"\textbar{}", "|").replace(r"\&", "+")
        text = re.sub(r"\\text(?:asciitilde|greater|less)\{\}", " ", text)
        text = re.sub(r"\\(?:text\w\w|emph)\{", "", text)
        text = re.sub(r"``|\'\'", '"', text)
        text = re.sub(r"\\([_%#$])", r"\1", text)
        text = re.sub(r"\\(?:hline|(?:top|mid|bottom)rule)\b", "", text)
        text = re.sub(r"(?<!\\)[{}]", "", text)
    else:
        text = re.sub(r"(?m)^(\s*)>", r"\1 ", text)
    # a lone star inside a word is a times sign: 3*20n*500k isn't 320n500k
    return re.sub(r"\*{2,}|(?<![\w).])\*|\*(?![\w(.])|`", "", text)


def expand(refs: str) -> list[str]:
    """"C1-C4 and R2" -> [C1, C2, C3, C4, R2]."""
    out: list[str] = []
    for m in re.finditer(r"([A-Z]+)(\d+)(?:\s*-\s*([A-Z]*)(\d+))?", refs):
        a, b = int(m[2]), int(m[4] or m[2])
        if m[3] and m[3] != m[1] or not a <= b <= a + 200:
            b = a
        out += [f"{m[1]}{n}" for n in range(a, b + 1)]
    return out


def pieces(text: str, tex: bool = False, end: re.Pattern = BLOCK_END):
    """(line_at, piece) for each block of a document, without its markup; a
    drawn box's line break and LaTeX's & read as a cell border. `line_at(offset)` is the
    document's line at that offset in the piece."""
    text = re.sub(r"<br\s*/?>" + (r"|\bbr/|&" if tex else ""), " | ",
                  plain(text, tex))
    cuts = [0, *(m.end() for m in end.finditer(text)), len(text)]
    for a, b in zip(cuts, cuts[1:]):
        if text[a:b].strip():
            yield (lambda off, a=a: text.count("\n", 0, a + off) + 1), text[a:b]


def sentences(text: str, tex: bool = False):
    """pieces(), cut again where a sentence or clause ends."""
    return pieces(text, tex, SENTENCE_END)


def supposed(before: str) -> bool:
    """Whether what follows `before` in its block is quoted, denied, only
    supposed, or an older state."""
    drawn = re.sub(r'\d"|[\[({]"|"[\])}]', "", before)     # 2" and box labels
    clause = re.split(r"[.;:!?|](?=\s)", before)[-1]
    return bool(drawn.count('"') % 2 or NOT_A_CLAIM.search(clause))


def compared(block: str, start: int, end: int) -> bool:
    """Whether block[start:end] is what the part is compared with, or the
    owner of what is said, and not the part itself."""
    return bool(_COMPARED_BEFORE.search(block[:start])
                or _COMPARED_AFTER.match(block, end))

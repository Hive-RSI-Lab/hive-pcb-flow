"""docboard.py - do the board's documents and its layout still say the same?

Three checks, run by report_gen.py on every build of a design document. Each
one ties a sentence or a table row to a refdes that is on the board, and
leaves alone what it cannot tie:

  req_pin_table_mismatch (error)
      A pin-table row in requirements.md that names a connector, a pin number
      and a net, where that pad carries a different net.
  connector_pole_order_mismatch (error)
      A pole list beside a connector's refdes ("J2 R / GND / L" or "J2 ...
      poles (R, GND, L)") in requirements.md, architecture/*.md or the design
      doc's .tex, that is not pads 1..n in order. "R" is the short form of
      IN_R, "+" of SPK_L_P.
  doc_part_number_mismatch (warning)
      A part number beside a refdes in architecture/*.md or the .tex whose
      base part number is not the one parts.json gives that refdes.

The board is read as text (no shapely, sexpdata or KiCad), so report_gen
still runs where only Python is installed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

try:
    from lib import doctext
except ImportError:
    import doctext

_REF = r"[A-Z]{1,4}\d+"
# the refdes prefixes of a part with poles: J1, JP2, P3, CN4, CON5, X6, TB7
_CONNECTOR = re.compile(r"(?:J|JP|P|CN|CON|X|TB)\d+")


# ---------------------------------------------------------------- the board

_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|[()]')


def _nodes(text: str, start: int, end: int):
    """(head, start, end) of each child node of the node text[start:end]."""
    depth, at = 0, 0
    for m in _TOKEN.finditer(text, start, end):
        c = m[0]
        if c == "(":
            depth += 1
            if depth == 2:
                at = m.start()
        elif c == ")":
            if depth == 2:
                head = re.compile(r"\(\s*([\w.]+)").match(text, at)
                yield (head[1] if head else ""), at, m.end()
            depth -= 1


def read_board(pcb: Path) -> dict[str, dict]:
    """refdes -> {"pads": {number: {net, ...}}, "lcsc": "C..." | None,
    "names": [footprint, value]}. A pad on no net has an empty set. A refdes
    drawn twice is left out."""
    text = pcb.read_text(encoding="utf-8", errors="replace")
    out: dict[str, dict] = {}
    twice: set[str] = set()
    for head, s, e in _nodes(text, 0, len(text)):
        if head not in ("footprint", "module"):
            continue
        ref, lcsc, pads = None, None, {}
        lib = re.match(r'\(\w+\s+"?([^"()\s]+)', text[s:e])
        names = [lib[1].rsplit(":", 1)[-1]] if lib else []
        for sub, a, b in _nodes(text, s, e):
            node = text[a:b]
            if sub in ("property", "fp_text"):
                m = re.match(r'\((?:property\s+"([^"]*)"|fp_text\s+(\w+))'
                             r'\s+(?:"([^"]*)"|([^\s()]+))', node)
                if not m:
                    continue
                name = (m[1] or m[2]).lower()
                value = m[3] if m[3] is not None else m[4]
                if name == "reference":
                    ref = value
                elif name == "value":
                    names.append(value)
                elif name.startswith("lcsc") and re.fullmatch(r"C\d+", value):
                    lcsc = value
            elif sub == "pad":
                m = re.match(r'\(pad\s+(?:"([^"]*)"|([^\s()]+))', node)
                num = (m[1] if m[1] is not None else m[2]) if m else ""
                if not num:
                    continue
                net = re.search(r'\(net\s+(?:\d+\s+)?"?([^")]*)"?\s*\)', node)
                nets = pads.setdefault(num, set())
                if net and net[1]:
                    nets.add(net[1])
        if ref in out:
            twice.add(ref)
        elif ref:
            out[ref] = {"pads": pads, "lcsc": lcsc, "names": names}
    return {r: v for r, v in out.items() if r not in twice}


def _auto(net: str) -> bool:
    return net.startswith("unconnected-")


def fold(net: str) -> str:
    """A net name without its hierarchy path, case or overbar."""
    name = net.strip().rsplit("/", 1)[-1]
    name = re.sub(r"~\{([^}]*)\}|\{slash\}", lambda m: m[1] or "/", name)
    return name.upper()


def _parts(name: str) -> list[str]:
    """SPK_L+ -> [SPK, L, P]; the polarity sign and P/N, POS/NEG are one."""
    name = re.sub(r"\+$", "_P", re.sub(r"(?<=.)-$", "_N", fold(name)))
    name = {"+": "P", "-": "N"}.get(name, name.lstrip("+"))
    same = {"POS": "P", "PLUS": "P", "NEG": "N", "MINUS": "N"}
    out = [same.get(p, p) for p in re.split(r"[_\-.\s]+", name) if p]
    if out and out[-1] in ("DP", "DM", "DN"):
        out[-1:] = ["D", "P" if out[-1] == "DP" else "N"]
    if len(out) > 1 and out[-1] == "M" and out[-2] == "D":
        out[-1] = "N"
    return out


def pole_is(said: str, nets: set[str]) -> bool:
    """`said` names one of these nets, in full or by a whole part of it."""
    nets = {n for n in nets if not _auto(n)}
    if re.fullmatch(r"(?:N/?C|DNC)", said, re.I):
        return not nets
    want = _parts(said)
    for net in nets:
        have = _parts(net)
        if fold(said) == fold(net) or want and any(
                have[i:i + len(want)] == want for i in range(len(have))):
            return True
        if want == ["GND"] and any(p.endswith("GND") or p.startswith("GND")
                                   for p in have):
            return True
        if want == ["N"] and "GND" in have:     # a supply's "-"
            return True
    return False


def _carries(nets: set[str]) -> str:
    return " + ".join(sorted(nets)) if nets else "no net"


# ----------------------------------------------------- 1. the pin tables

_PIN_HEAD = re.compile(r"(?:pin|pad|pole|contact|way)s?"
                       r"(?:\s*(?:#|no\.?|num(?:ber)?))?|#", re.I)
_NET_HEAD = re.compile(r"(?:board\s+|kicad\s+)?net(?:\s*name)?", re.I)
_SIGNAL_HEAD = re.compile(r"signal(?:\s*name)?|function|name", re.I)
_REF_PIN = re.compile(rf"({_REF})(?:\s*[.:-]\s*|\s+(?:pin|pad)\s*)(\w+)")


def _cells(row: str) -> list[str]:
    row = row.strip()
    row = row[1:] if row.startswith("|") else row
    row = row[:-1] if row.endswith("|") else row
    return [" ".join(re.sub(r"\*+|`", "", c).split())
            for c in re.split(r"(?<!\\)\|", row)]


def _sole_connector(text: str, board: dict) -> str | None:
    refs = {r for r in re.findall(rf"(?<![\w./-]){_REF}\b", text)
            if r in board and _CONNECTOR.fullmatch(r)}
    return refs.pop() if len(refs) == 1 else None


def pin_rows(text: str, board: dict):
    """(line, refdes, pin, net) of each row of a markdown pin table. The
    connector is named in the row, else in the line above the table or its
    heading. A "signal" column counts where it holds a net of the board."""
    known = {fold(n) for part in board.values()
             for nets in part["pads"].values() for n in nets}
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if not (i and "|" in line and re.fullmatch(r"[\s|:-]*-[\s|:-]*", line)):
            continue
        head = _cells(lines[i - 1])
        pin = next((k for k, h in enumerate(head) if _PIN_HEAD.fullmatch(h)),
                   None)
        net = next((k for k, h in enumerate(head) if _NET_HEAD.fullmatch(h)),
                   None)
        named = net is not None
        if not named:
            net = next((k for k, h in enumerate(head)
                        if _SIGNAL_HEAD.fullmatch(h)), None)
        if net is None:
            continue
        lead = [ln for ln in lines[:i - 1] if ln.strip()][-1:]
        title = [ln for ln in lines[:i - 1] if ln.startswith("#")][-1:]
        above = next((r for r in (_sole_connector(t, board)
                                  for t in lead + title) if r), None)
        carried = None      # a merged cell: "| J1 | 1 |", then "| | 2 |"
        for j in range(i + 1, len(lines)):
            if "|" not in lines[j]:
                break
            row = _cells(lines[j])
            if len(row) <= net:
                continue
            ref, num = None, row[pin] if pin is not None else None
            for c in (c for k, c in enumerate(row) if k != net):
                m = _REF_PIN.fullmatch(c)
                if m and _CONNECTOR.fullmatch(m[1]):
                    ref, num = m[1], m[2]
                elif re.fullmatch(_REF, c) and _CONNECTOR.fullmatch(c):
                    ref = ref or c
            carried = ref or carried
            ref = carried or above
            said = re.sub(r"\s*\([^()]*\)$", "", row[net])
            if ref not in board or not num or not re.fullmatch(
                    r"[\w/+~{}.#-]*\w[\w/+~{}.#-]*", said) \
                    or re.fullmatch(r"N/?C|DNC|none|unused", said, re.I):
                continue
            if named or fold(said) in known:
                yield j + 1, ref, re.sub(r"(?i)^(?:pin|pad)\s*", "", num), said


# ------------------------------------------------------ 2. the pole lists

_POLE = r"(?:[A-Za-z0-9_/~{}.]*[A-Za-z0-9][\w/~{}.]*[+-]?|[+-][A-Za-z0-9][\w.]*|[+-])"
_SLASHED = re.compile(rf"(?<![\w+/-]){_POLE}(?:\s+/\s+{_POLE})+(?=[\s,;:|)\].]|$)")
_BRACKETED = re.compile(r"\b(pole|pin|pad|way|contact)s?\b[^()|;\d]{0,20}?"
                        r"\(([^()]+)\)", re.I)
_AT_REF = re.compile(rf"(?<![\w./-])({_REF})\b(?![.-]?\w)")


def _bracket_poles(inner: str) -> list[str] | None:
    said = [p.strip() for p in re.split(r"\s*,\s*|\s+/\s+", inner)]
    # "1 GND, 2 CS": numbered in order
    nums = [re.fullmatch(rf"(\d+)\s*[:=]?\s+({_POLE})", p) for p in said]
    if all(nums) and [int(m[1]) for m in nums] == list(range(1, len(said) + 1)):
        said = [m[2] for m in nums]
    if len(said) < 2 or not all(re.fullmatch(_POLE, p) for p in said) \
            or all(p.isdigit() for p in said):
        return None
    return said


def pole_lists(text: str, tex: bool = False):
    """(line, refdes, poles, explicit) for each pole list that follows a
    connector's refdes in the same clause or row with no other refdes
    between. `explicit` is the "poles (...)" form."""
    for line_at, block in doctext.pieces(text, tex):
        refs = list(_AT_REF.finditer(block))
        found = [(m.start(), m[0], re.split(r"\s+/\s+", m[0]), False)
                 for m in _SLASHED.finditer(block)]
        found += [(m.start(), m[0], _bracket_poles(m[2]),
                   m[1].lower() == "pole") for m in _BRACKETED.finditer(block)]
        for at, _, poles, explicit in found:
            before = [r for r in refs if r.end() <= at]
            if not poles or not before:
                continue
            ref = before[-1]
            gap = block[ref.end():at]
            # "J2/J3 L / R / GND" and "J1, J2: ..." name more than one part
            shared = re.search(rf"{_REF}\s*(?:[/,&-]|and)\s*$",
                               block[:ref.start()])
            if len(gap) > 80 or shared or re.search(r"[.;!?](?:\s|$)", gap) \
                    or not _CONNECTOR.fullmatch(ref[1]) \
                    or doctext.supposed(block[:at]):
                continue
            yield (line_at(ref.start()), ref[1], poles,
                   explicit)


def judge_poles(poles: list[str], pads: dict[str, set[str]], explicit: bool
                ) -> str | None:
    """What is wrong with the list, or None. A list is this connector's when
    at least half its names are on its pads and it is as long as the
    connector. One that says "poles" may also be longer, and needs one name."""
    nums = sorted(int(p) for p in pads if p.isdigit())
    while nums and not pads[str(nums[-1])]:
        nums.pop()              # mounting tabs numbered after the poles
    tied = sum(any(pole_is(p, nets) for nets in pads.values()) for p in poles)
    if nums != list(range(1, len(nums) + 1)) or not tied or \
            len(poles) < len(nums) or not explicit and (
                len(poles) > len(nums) or 2 * tied < len(poles)):
        return None
    wrong = [n for n, p in enumerate(poles, 1)
             if not pole_is(p, pads.get(str(n), set()))]
    if not wrong:
        return None
    return ", ".join(f"pad {n} carries {_carries(pads[str(n)])}"
                     if str(n) in pads else f"there is no pad {n}"
                     for n in wrong)


# ----------------------------------------------------- 3. the part numbers

_PN = re.compile(r"(?<![\w./+-])(?=[\w./+-]*[A-Za-z])(?=(?:[\w./+-]*\d){2})"
                 r"[A-Za-z0-9][\w./+-]*[\w+](?![\w/])")
_NOT_A_PN = re.compile(
    r"(?:IEC|ISO|EN|UL|IPC|JESD|JEDEC|RS|USB|GPIO|IO|HUB|AES|IEEE|FCC|CISPR|RFC"
    r"|SOT|SOD|SOIC|SOP|SSOP|TSSOP|MSOP|HTSSOP|DIP|QFN|VQFN|WQFN|DFN|WSON|LQFP"
    r"|TQFP|QFP|BGA|FBGA|TO|DO|SM[ABC]|LGA|WLCSP|DDR|LPDDR|PCIE?|PCB|RJ|CAT"
    r"|SHA|MD|UTF|RGB|BT|HDMI|IP|AWG|SDR|HS|P|M|V|S|D|T|Y|R|C|L|H|W)[-_.]?\d[\w.-]*"
    r"|\d+(?:\.\d+)?[xX]\d[\w.]*"                       # 1920x1080
    r"|\d[\d.]*[A-Za-z\u00b5%]{1,4}\d?"                 # 100nF, 3V3, 24AWG
    r"|\d[\w.]*-\d[\w.]*|0x\w+|.*\.\w{2,4}|.*/.*"      # ranges, files, paths
    r"|[XCNY]\d[A-Z]\w?", re.I)
_JEDEC = re.compile(r"[12]N\d{4}\w*", re.I)
# the words that may stand between a refdes and its own part number
_BESIDE = re.compile(r"[\s:=(\[|,\"]*(?:(?:is|=|the|an?|uses?|part|MPN|type)\s+)*"
                     r"[\s:=(\[|\"]*", re.I)


def is_part_number(tok: str) -> bool:
    letters = [c for c in tok if c.isalpha()]
    return bool(_JEDEC.fullmatch(tok) or (
        _PN.fullmatch(tok) and len(tok) >= 5 and len(letters) >= 2
        and sum(c.islower() for c in letters) <= 2
        and not _NOT_A_PN.fullmatch(tok)))


def _squash(pn: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", pn.upper())


def base_part(pn: str) -> str:
    """The part number up to its first long number, which is where the
    package, grade and reel letters start: TPA3118D2DAPR -> TPA3118. With no
    such number, the whole of it (BAT54C is not BAT54S)."""
    m = re.match(r"\d*[A-Z].*?\d{3,}", _squash(pn))
    return m[0] if m else _squash(pn)


def same_part(said: str, have: str) -> bool:
    a, b = _squash(said), _squash(have)
    return bool(a and b) and (a.startswith(b) or b.startswith(a)
                              or base_part(a) == base_part(b))


def read_parts(ws: Path, board: dict) -> dict[str, list[str]]:
    """refdes -> [MPN, then the row's value, package and alternates, and the
    board's footprint and value: a BOM row quotes them all]. A row with no
    refdes is given the board parts that carry its LCSC number."""
    path = next((p for p in (ws / "kicad" / "parts.json",
                             ws / "parts" / "parts.json") if p.is_file()), None)
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path else {}
    except ValueError:
        return {}
    rows = data.get("parts", data) if isinstance(data, dict) else data
    if isinstance(rows, dict):
        rows = [{"refdes": [r], **v} for r, v in rows.items()
                if isinstance(v, dict)]
    out: dict[str, list[str]] = {}
    for row in rows if isinstance(rows, list) else []:
        mpn = isinstance(row, dict) and (row.get("mpn") or row.get("mfr_part"))
        if not mpn:
            continue
        refs = row.get("refdes") or row.get("refs") or row.get("ref") or [
            r for r, p in board.items()
            if p["lcsc"] and p["lcsc"] == row.get("lcsc")]
        alts = [a.get("mpn") if isinstance(a, dict) else a
                for a in row.get("alternates") or []]
        names = [str(n) for n in (mpn, row.get("value"), row.get("package"),
                                   *alts) if n]
        for ref in [refs] if isinstance(refs, str) else refs:
            for one in [ref] if ref in board else doctext.expand(str(ref)):
                out.setdefault(one, []).extend(
                    names + board.get(one, {}).get("names", []))
    return out


def part_citations(text: str, tex: bool, known: dict[str, list[str]]):
    """(line, refdes, part number) for each part number that is said of one
    refdes: right beside it, or alone with it in the row or sentence. A chip
    may go by a short name that looks like a refdes: the C3 of ESP32-C3."""
    for line_at, block in doctext.sentences(text, tex):
        refs = [m for m in _AT_REF.finditer(block)]
        cited = [m for m in _PN.finditer(block) if is_part_number(m[0])
                 and not re.fullmatch(rf"{_REF}(?:[-/+]{_REF})*", m[0])]
        for m in cited:
            before = [r for r in refs if r.end() <= m.start()]
            ref = before[-1] if before else None
            beside = ref and _BESIDE.fullmatch(block[ref.end():m.start()])
            if not beside:
                if len({r[1] for r in refs}) != 1 or len(cited) != 1:
                    continue
                ref = refs[0]
                if re.search(rf"\b{ref[1]}\b", m[0]):
                    continue
            if ref[1] in known and not doctext.supposed(block[:m.start()]) \
                    and not doctext.compared(block, m.start(), m.end()):
                yield line_at(ref.start()), ref[1], m[0]


# ------------------------------------------------------------------- run

def _finding(severity, kind, doc, line, ref, msg, **extras) -> dict:
    return {"severity": severity, "kind": kind, "doc": doc, "line": line,
            "ref": ref, "msg": f"{doc}:{line}: {msg}", **extras}


def check(ws: Path, stem: str, tex: Path | None = None) -> dict:
    """{"board": path | None, "docs": [...], "findings": [...]}. The board is
    kicad/<stem>.kicad_pcb, else the only one there; with none (before P5)
    nothing is judged. `tex` is the design document just built."""
    ws = Path(ws)
    pcb = ws / "kicad" / f"{stem}.kicad_pcb"
    if not pcb.is_file():
        there = sorted((ws / "kicad").glob("*.kicad_pcb"))
        pcb = there[0] if len(there) == 1 else None
    if pcb is None:
        return {"board": None, "docs": [], "findings": []}
    board = read_board(pcb)
    # "FFC 20P" or "2.2uH" in the mpn field is nothing to hold a document to
    parts = {r: names for r, names in read_parts(ws, board).items()
             if r in board and is_part_number(names[0])}
    docs = [p for p in (ws / "requirements.md",
                        *sorted((ws / "architecture").glob("*.md")), tex)
            if p and p.is_file()]
    findings: list[dict] = []
    # the .tex quotes the .md files: what they say wrong is told once, there
    told: set[tuple] = set()
    for path in docs:
        doc = path.relative_to(ws).as_posix()
        tex = path.suffix == ".tex"
        text = path.read_text(encoding="utf-8", errors="replace")
        if doc == "requirements.md":
            for line, ref, pin, net in pin_rows(text, board):
                nets = board[ref]["pads"].get(pin)
                if nets is None or fold(net) in {fold(n) for n in nets}:
                    continue
                findings.append(_finding(
                    "error", "req_pin_table_mismatch", doc, line, ref,
                    f"the pin table puts {net} on {ref} pin {pin}, but that "
                    f"pad carries {_carries(nets)} on the board - correct "
                    "whichever is wrong before a cable is made from the table",
                    pin=pin, said=net, board_nets=sorted(nets)))
        for line, ref, poles, explicit in pole_lists(text, tex):
            key = ("poles", ref, tuple(p.upper() for p in poles))
            wrong = judge_poles(poles, board[ref]["pads"], explicit) \
                if ref in board and key not in told else None
            if wrong:
                told.add(key)
                findings.append(_finding(
                    "error", "connector_pole_order_mismatch", doc, line, ref,
                    f"the poles of {ref} are given as {' / '.join(poles)}, but "
                    f"on the board {wrong} - list them in pad order, 1 first",
                    said=poles))
        if doc == "requirements.md":
            continue
        for line, ref, pn in part_citations(text, tex, parts):
            key = ("part", ref, pn.upper())
            if key in told or any(
                    same_part(pn, n) or _squash(pn) in _squash(n)
                    for n in parts[ref]):
                continue
            told.add(key)
            findings.append(_finding(
                "warning", "doc_part_number_mismatch", doc, line, ref,
                f"{ref} is called {pn}, but parts.json has {parts[ref][0]} "
                "there - correct whichever is out of date",
                said=pn, mpn=parts[ref][0]))
    return {"board": pcb.relative_to(ws).as_posix(),
            "docs": [p.relative_to(ws).as_posix() for p in docs],
            "findings": findings}

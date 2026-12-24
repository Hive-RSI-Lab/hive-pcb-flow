"""reqtrace.py - does the design still answer to requirements.md?

Four legs for check_requirements.py, each a warning, each silent until the
files it compares exist:
  req_environment_unstated  section 4 names no operating temperature range, or
                            constraints.json judges the parts at another one
  req_fact_drift            an outline, layer count, thickness, hole pattern or
                            castellation pitch in architecture/*.md or an ICD
                            that section 5 does not allow
  req_block_missing         a function named in sections 1-2 with no part, pad
                            or net for it in the netlist
  req_untraced              numbers in sections 3-6 that no simulation bound,
                            constraint or report repeats

The function table is reference/requirement_functions.yaml.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import checklib
import doctext
import modeslib
import simlib
import yaml

FUNCTIONS = (Path(__file__).resolve().parents[2] / "reference"
             / "requirement_functions.yaml")
DEFAULT_AIR_C = 25.0        # check_ratings.DEFAULT_AMBIENT_C
AIR_TOL_C = 1.0
SIZE_TOL_MM = 0.5
THICK_TOL_MM = 0.05


# ---------------------------------------------------------------- the files

def constraints_file(ws: Path) -> Path | None:
    for p in (ws / "architecture" / "constraints.json",
              ws / "kicad" / "constraints.json", ws / "constraints.json"):
        if p.is_file():
            return p
    return None


def _json(path: Path | None):
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path else None
    except (OSError, ValueError):
        return None                 # constraints_lint owns a broken file


def netlist_file(ws: Path) -> Path | None:
    own = ws / "kicad" / f"{ws.name}.net"
    if own.is_file():
        return own
    return next(iter(sorted((ws / "kicad").glob("*.net"))), None)


def section(text: str, *numbers: int) -> tuple[str, int]:
    """The bodies of '## <n>' (each up to the next '## '), and the line
    before the first one."""
    out, first, on = [], None, False
    for i, ln in enumerate(text.splitlines(), 1):
        if ln.startswith("## "):
            m = re.match(r"##\s+(\d+)", ln)
            on = bool(m) and int(m[1]) in numbers
            if on and first is None:
                first = i
            continue
        if on:
            out.append(ln)
    return "\n".join(out), first or 0


# -------------------------------------------------------------- section 4

_N = r"(?<![\w.])(?P<%s>[-+−]?\s?\d{1,3}(?:\.\d+)?)"
_DEG = r"\s*(?:°|deg(?:rees)?\b\.?)?\s*(?:C\b|℃|Celsius\b)"
_RANGE = re.compile(_N % "a" + rf"(?:{_DEG})?\s*(?:-|–|—|\.\.+|…"
                    r"|to|through|and)\s*(?P<b>[-+−]?\s?\d{1,3}(?:\.\d+)?)"
                    + _DEG, re.I)
_HOT = re.compile(r"(?:\b(?:max\w*|up\s+to|hottest|highest|hot\s+end|ceiling)\b"
                  r"|<=|≤)(?:(?!\b(?:min|cold))[^;]){0,60}?"
                  + _N % "n" + _DEG, re.I)
_COLD = re.compile(r"(?:\b(?:min\w*|down\s+to|coldest|lowest|cold\s+end|floor)"
                   r"\b|>=|≥)(?:(?!\b(?:max|hot|up\s+to))[^;]){0,60}?"
                   + _N % "n" + _DEG, re.I)
_ONE = re.compile(_N % "n" + _DEG, re.I)
# somebody else's temperature: a store, a part's rating, a hot surface
_NOT_AIR = re.compile(
    r"\b(?:stor(?:age|ed)|transport|shipping|contacts?|connectors?|rat(?:ed|ing)"
    r"|charg\w+|heat\s?sinks?|junction|t_?j|die|case|surface|solder\w*|reflow"
    r"|rise|parts?|components?|cells?|touch|copper|derat\w+|Tg|flange)\b", re.I)
# the air inside a housing: what ambient_c should hold, and not the room
_BOXED = re.compile(r"\b(?:internal|inside|in-box|in\s+the\s+(?:box|housing|"
                    r"enclosure|case))\b", re.I)
_GRADE = re.compile(r"\b(commercial|industrial|automotive)[\s-]+(?:grade|temp"
                    r"\w*|range)", re.I)
_GRADES = {"commercial": (0.0, 70.0), "industrial": (-40.0, 85.0),
           "automotive": (-40.0, 125.0)}


def _num(s: str) -> float:
    return float(s.replace("−", "-").replace(" ", ""))


def _own(piece: str, start: int, end: int) -> bool:
    """Whether the temperature at piece[start:end] is the board's air."""
    before = re.split(r"[;.,(](?=\s)|\(", piece[:start])[-1]
    after = re.split(r"[;.,()|]", piece[end:end + 40])[0]
    return not (_NOT_AIR.search(before) or _NOT_AIR.search(after))


def operating_range(text: str) -> dict:
    """{lo, hi, seen, boxed}: the operating range section 4 states (None for
    an end it does not give), the air temperatures it mentions, and those it
    gives for the inside of a housing."""
    lo = hi = None
    seen, boxed = [], []
    for _, piece in doctext.sentences(text):
        if _BOXED.search(piece):
            boxed += [_num(m["n"]) for m in _ONE.finditer(piece)]
            boxed += [_num(m[k]) for m in _RANGE.finditer(piece) for k in "ab"]
        for m in _RANGE.finditer(piece):
            if _own(piece, *m.span()):
                a, b = _num(m["a"]), _num(m["b"])
                if a < b and a <= 45:       # "Tg 130-150 C" is no weather
                    lo = a if lo is None else min(lo, a)
                    hi = b if hi is None else max(hi, b)
        g = _GRADE.search(piece)
        if g and lo is None and hi is None and not doctext.supposed(
                piece[:g.start()]):
            lo, hi = _GRADES[g[1].lower()]
        seen += [m[0].strip() for m in _ONE.finditer(piece)
                 if _own(piece, *m.span())]
    # one end at a time: "Max ambient 50 C. Minimum not stated, ASSUMED 0 C"
    for _, piece in doctext.pieces(text):
        for m in _HOT.finditer(piece):
            if hi is None and _own(piece, m.start("n"), m.end()):
                hi = _num(m["n"])
        for m in _COLD.finditer(piece):
            if (lo is None and _own(piece, m.start("n"), m.end())
                    and _num(m["n"]) <= 45):
                lo = _num(m["n"])
    return {"lo": lo, "hi": hi, "seen": seen, "boxed": boxed}


def environment_leg(ws: Path, text: str, vio) -> tuple[list[dict], dict]:
    body, line = section(text, 4)
    if not body.strip():
        return [], {}               # req_sections has said so
    r = operating_range(body)
    lo, hi = r["lo"], r["hi"]
    out = []
    if lo is None or hi is None:
        gives = (f"only a hot end ({hi:g} C)" if hi is not None else
                 f"only a cold end ({lo:g} C)" if lo is not None else
                 f"one temperature ({r['seen'][0]})" if r["seen"] else
                 "no temperature")
        out.append(vio(
            "warning", "req_environment_unstated",
            f"section 4 gives {gives}, not an operating range. Fix: write "
            "the coldest and hottest air the board works in (\"operating "
            "ambient 0 to 40 C\"); if nobody said, write the default as "
            "ASSUMED and ask in section 9",
            section=4, line=line, why="unstated", low_c=lo, high_c=hi))
    cons = _json(constraints_file(ws))
    if isinstance(cons, dict) and hi is not None:
        c, cmin = cons.get("ambient_c"), cons.get("ambient_min_c")
        said = []
        if isinstance(c, (int, float)):
            if all(abs(c - t) > AIR_TOL_C for t in [hi, *r["boxed"]]):
                said.append(f"constraints ambient_c is {c:g} C and section 4 "
                            f"says the hottest air is {hi:g} C")
        elif "enclosure" not in cons and hi > DEFAULT_AIR_C + AIR_TOL_C:
            said.append(f"constraints give no ambient_c, so check_ratings "
                        f"judges the parts at {DEFAULT_AIR_C:g} C and not at "
                        f"section 4's {hi:g} C")
        if lo is not None:
            if isinstance(cmin, (int, float)):
                if abs(cmin - lo) > AIR_TOL_C:
                    said.append(f"constraints ambient_min_c is {cmin:g} C and "
                                f"section 4 says the coldest air is {lo:g} C")
            elif lo < 0:
                said.append(f"constraints give no ambient_min_c, so no part "
                            f"is checked at section 4's {lo:g} C")
        if said:
            out.append(vio(
                "warning", "req_environment_unstated",
                "; ".join(said) + ". Fix: make the two agree. Inside a box, "
                "section 4 states the air in the box as well as the room",
                section=4, line=line, why="differs", low_c=lo, high_c=hi,
                ambient_c=c, ambient_min_c=cmin))
    return out, {"operating_range_c": [lo, hi]}


# -------------------------------------------------------------- section 5

_WXH = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:mm)?\s*(?:x|×|by)\s*"
                  r"(\d+(?:\.\d+)?)\s*mm\b", re.I)
_LAYERS = re.compile(r"\b(\d{1,2}|two|four|six|eight)(?:\s*,?\s*or\s+(\d{1,2}|"
                     r"two|four|six|eight))?[\s-]*(?:layers?\b|L\b)"
                     r"(?:,?\s+or\s+(\d{1,2}|two|four|six|eight)\b"
                     r"(?!\s*(?:mm|x)))?", re.I)
_LAYERS_AFTER = re.compile(r"\blayers?(?:\s+count)?\s*[:=|]\s*(\d{1,2})\b"
                           r"(?!\s*(?:mm|x))(?:\s*,?\s*or\s+(\d{1,2})\b)?",
                           re.I)
_THICK = re.compile(r"(?<![\w.])([0-3]\.\d{1,2})\s*mm\b", re.I)
_PITCH = re.compile(r"(?<![\w.])(\d\.\d{1,2})\s*mm\b", re.I)
# the fab's stackup names: JLC04161H is 4 layers, JLC2313 its 2-layer board
_STACKUP = re.compile(r"\bJLC(?:(0[2-9]|[12]\d)\d{3}H|2313(?!\d))")
_WORDS = {"two": 2, "four": 4, "six": 6, "eight": 8}
_SOFT = re.compile(r"\b(?:soft|target|about|approx\w*|roughly|around|or\s+"
                   r"smaller|or\s+less|max\w*|up\s+to|within|cap|under|small"
                   r"|relaxable|at\s+most|no\s+larger)\b|<=|≤|~|<", re.I)
# what a W x H belongs to when it is not the board
_OTHER_SIZE = re.compile(
    r"\b(?:holes?|notch|relief|keep-?outs?|module|antenna|parts?|body|window"
    r"|slot|square|component|display|heat\s?sink|connector|alone|column|jack"
    r"|clearance|panel|dia\w*|caps|reference\s+design\w*)\b", re.I)
_HOLES = re.compile(r"\bhole\s+(?:rectangle|pattern|spacing|pitch|cent\w+)|"
                    r"\bmounting\s+holes?\b", re.I)
# the start of a line that decides, once the list, table and "D9 -" markers
# are gone: "Outline: 40 x 30 mm", "| Layers | 4 |", "Chosen: JLC... (2-layer)"
_LEAD = re.compile(r"^[\s#>|*-]*(?:\d+[.)]\s*)*(?:[A-Z]{1,5}-?\d+\b[\s.:|-]*)?"
                   r"(?:the\s+)?", re.I)
_LABEL = {
    "outline": re.compile(r"(?:final\s+|board\s+|pcb\s+)*(?:outline|size|"
                          r"dimensions)\b(?=[^:|=]{0,30}(?:[:|=]|\s-\s|\bis\b))"
                          r"|board\s+grows\b", re.I),
    "layers": re.compile(r"(?:chosen|(?:board\s+)?stack-?up|board\s+class|"
                         r"layers?(?:\s+count)?)\s*(?:[:|=(/]|\s-\s|\bis\b)",
                         re.I),
    "thickness": re.compile(r"(?:chosen|(?:board\s+)?stack-?up|board\s+class|"
                            r"layers?|(?:board\s+|pcb\s+)?thickness)\s*"
                            r"(?:[:|=(/]|\s-\s|\bis\b)", re.I),
    "hole pattern": re.compile(r"(?:mounting[\s-])?holes?\s+(?:rectangle|"
                               r"pattern|spacing|pitch)\b", re.I),
    "castellation pitch": re.compile(r"castellat\w+", re.I),
}


_NAMES = {"layers": "layer count"}


def _count(s: str) -> int:
    return _WORDS.get(s.lower()) or int(s)


def _layers(text: str) -> set[int]:
    out = set()
    for rx in (_LAYERS, _LAYERS_AFTER):
        for m in rx.finditer(text):
            out |= {_count(g) for g in m.groups() if g}
    out |= {int(m[1] or 2) for m in _STACKUP.finditer(text)}
    return {n for n in out if n == 1 or n % 2 == 0 and n <= 32}


def _sizes(text: str, holes: bool = False) -> list[tuple[float, float]]:
    """The board sizes in a text (holes: its mounting-hole rectangles)."""
    out = []
    for m in _WXH.finditer(text):
        near = re.split(r"[.;](?=\s)", text[:m.start()])[-1]
        if not re.search(r"\bholes?\b", near, re.I):
            near = near.split("(")[-1]
        near += re.split(r"[.;,()|]", text[m.end():m.end() + 40])[0]
        if bool((_HOLES if holes else _OTHER_SIZE).search(near)) == holes:
            out.append((float(m[1]), float(m[2])))
    return out


def _facts(kind: str, text: str) -> list:
    if kind == "outline":
        return _sizes(text)
    if kind == "hole pattern":
        return _sizes(text, holes=True)
    if kind == "layers":
        return sorted(_layers(text))
    rx = _THICK if kind == "thickness" else _PITCH
    lo = 0.3 if kind == "thickness" else 0.5
    return [float(m[1]) for m in rx.finditer(text) if float(m[1]) >= lo]


def allowed(body: str) -> dict:
    """What section 5 states: {kind: {values, soft}}. Every value it mentions
    counts as allowed ("2 layers, or 4 if the heat asks for it")."""
    out: dict = {}
    for _, piece in doctext.pieces(body):
        got = {k: _facts(k, piece) for k in ("layers", "outline",
                                             "hole pattern")}
        if re.search(r"castellat", piece, re.I):
            got["castellation pitch"] = _facts("castellation pitch", piece)
        if re.search(r"thick|FR-?4|layers?\b", piece, re.I):
            got["thickness"] = _facts("thickness", piece)
        for kind, values in got.items():
            if values:
                e = out.setdefault(kind, {"values": [], "soft": False})
                e["values"] += values
                e["soft"] |= bool(_SOFT.search(piece))
    return out


def _fits(kind: str, value, ok: dict) -> bool:
    if kind in ("outline", "hole pattern"):
        w, h = sorted(value)
        for a, b in map(sorted, ok["values"]):
            if abs(w - a) <= SIZE_TOL_MM and abs(h - b) <= SIZE_TOL_MM:
                return True
            if (kind == "outline" and ok["soft"] and w <= a + SIZE_TOL_MM
                    and h <= b + SIZE_TOL_MM):
                return True
        return False
    tol = 0 if kind == "layers" else THICK_TOL_MM
    return any(abs(value - v) <= tol for v in ok["values"])


def _say(kind: str, value) -> str:
    if isinstance(value, tuple):
        return f"{value[0]:g} x {value[1]:g} mm"
    return f"{value:g} layers" if kind == "layers" else f"{value:g} mm"


def fact_docs(ws: Path) -> list[Path]:
    docs = sorted((ws / "architecture").glob("*.md"))
    docs += [p for p in sorted((ws / "brief").rglob("*.md"))
             if re.search(r"(?<![a-z])icd(?![a-z])", p.name, re.I)]
    return [p for p in docs if p.name != "requirements.md"]


def drift_leg(ws: Path, text: str, vio) -> tuple[list[dict], dict]:
    body, line = section(text, 5)
    ok = allowed(body)
    hits: dict = {}
    judged = 0
    for doc in fact_docs(ws):
        raw = doc.read_text(encoding="utf-8", errors="replace")
        for line_at, piece in doctext.pieces(raw):
            lead = _LEAD.match(piece).end()
            # the deciding line only: what follows it argues
            first = re.split(r"[.;](?=\s)", piece[lead:])[0]
            for kind, rx in _LABEL.items():
                if kind not in ok or not rx.match(first):
                    continue
                # "grows 25 x 15 -> 25 x 21 mm": the new one holds
                values = _facts(kind, re.split(r"->|\u2192", first)[-1])
                if not values or doctext.NOT_A_CLAIM.search(first[:40]):
                    continue
                judged += 1
                # a row that shows the old and the new value agrees by either
                if not any(_fits(kind, v, ok[kind]) for v in values):
                    hits.setdefault((kind, values[-1]), []).append(
                        f"{doc.relative_to(ws).as_posix()}:{line_at(lead)}")
    out = []
    for (kind, value), at in hits.items():
        said = " or ".join(dict.fromkeys(_say(kind, v)
                                         for v in ok[kind]["values"]))
        out.append(vio(
            "warning", "req_fact_drift",
            f"{at[0]} gives the {_NAMES.get(kind, kind)} as "
            f"{_say(kind, value)}; requirements.md "
            f"section 5 says {said}. Fix: settle which one holds and write it "
            "in section 5, with the old value and why it changed",
            section=5, line=line, fact=kind, stated=said,
            found=_say(kind, value), at=at))
    return out, {"outline_facts_judged": judged}


# ----------------------------------------------------------- sections 1-2

def functions(path: Path = FUNCTIONS) -> list[dict]:
    rows = yaml.safe_load(path.read_text(encoding="utf-8"))["functions"]
    return [{**r, **{k: re.compile(r[k], re.I) for k in
                     ("words", "parts", "nets") if r.get(k)}} for r in rows]


_DENIED = re.compile(
    r"\b(?:no|not|non|without|never|neither|nor|none|omit\w*|exclud\w+|drop\w*"
    r"|remov\w+|instead\s+of|rather\s+than|external|off-?board|separate|bench"
    r"|lab|user'?s?|carrier'?s?|carrier|host|optional\w*|future|if|unless"
    r"|could|may|might|would|out\s+of\s+scope|sibling|other)\b", re.I)


def _wanted(text: str, words: re.Pattern) -> str | None:
    """The first sentence that says the board has it, else None. A list after
    "no" is denied to its end ("no USB, no RF, buttons or LEDs")."""
    for _, piece in doctext.sentences(text):
        for m in words.finditer(piece):
            clause = re.split(r"[.;:|()](?=\s)|[()]|\s-\s", piece[:m.start()])[-1]
            after = re.split(r"[.;,()|]", piece[m.end():m.end() + 40])[0]
            if not (_DENIED.search(clause) or re.search(
                    r"\b(?:(?:is|are|was)\s+(?:not|on|external|out)|instead)\b",
                    after,
                    re.I)):
                return " ".join(piece.split()).strip("-|# ")[:120]
    return None


def block_leg(ws: Path, text: str, vio,
              table: list[dict] | None = None) -> tuple[list[dict], dict]:
    net = netlist_file(ws)
    if net is None:
        return [], {}
    try:
        nl = simlib.parse_netlist(net, fields=True)
    except checklib.CheckError:
        return [], {}               # netlist_audit owns a broken export
    parts = [" ".join([ref, str(c["value"]), str(c["footprint"]), c["lib_id"],
                       *map(str, c["fields"].values())])
             for ref, c in nl["components"].items()]
    if not parts:
        return [], {}
    body, line = section(text, 1, 2)
    out, asked = [], []
    for row in table or functions():
        said = _wanted(body, row["words"])
        if not said:
            continue
        asked.append(row["name"])
        if (any(row["parts"].search(p) for p in parts) or "nets" in row
                and any(row["nets"].search(n) for n in nl["nets"])):
            continue
        out.append(vio(
            "warning", "req_block_missing",
            f"requirements.md asks for this function: {row['name']} "
            f"(\"{said}\"), and nothing in {net.name} looks like it (looked "
            f"for {row['looks_for']}). Fix: "
            "add it, or write in section 2 that the board leaves it out and "
            "why", section=2, line=line, function=row["name"], said=said))
    return out, {"functions_asked": asked}


# ----------------------------------------------------------- sections 3-6

# unit -> (dimension, factor)
UNITS = {"kv": ("V", 1e3), "v": ("V", 1), "mv": ("V", 1e-3), "uv": ("V", 1e-6),
         "a": ("A", 1), "ma": ("A", 1e-3), "ua": ("A", 1e-6),
         "na": ("A", 1e-9), "kw": ("W", 1e3), "w": ("W", 1), "mw": ("W", 1e-3),
         "ghz": ("Hz", 1e9), "mhz": ("Hz", 1e6), "khz": ("Hz", 1e3),
         "hz": ("Hz", 1), "ohm": ("ohm", 1), "ohms": ("ohm", 1),
         "mohm": ("ohm", 1e-3), "kohm": ("ohm", 1e3), "s": ("s", 1),
         "ms": ("s", 1e-3), "us": ("s", 1e-6), "ns": ("s", 1e-9),
         "c": ("C", 1), "wh": ("Wh", 1), "mah": ("Ah", 1e-3), "ah": ("Ah", 1),
         "j": ("J", 1), "mj": ("J", 1e-3)}
_QTY = re.compile(r"(?<![\w.])((?:(?<!/)[-+])?\d+(?:\.\d+)?)\s*(?:°\s*)?("
                  + "|".join(sorted(UNITS, key=len, reverse=True))
                  + r")(?:rms|pk|pp|dc|ac)?(?![\w/^])", re.I)
_RAIL = re.compile(r"(?<!\d)(\d{1,3})V(\d{0,2})(?![A-Za-z0-9])")   # +3V3, 12V
_UNSURE = re.compile(r"\b(?:guess\w*|assum\w+|derived|tbd|not\s+stated"
                     r"|unstated|open|default|Q\d+|recommend\w*|e\.g|example"
                     r"|provisional|estimat\w+)\b"
                     r"|(?<![\w.])\d+(?:\.\d+)?\s*[A-Za-z%]{0,4}\)?\s*=\s*~?\s*\d",
                     re.I)      # "3.3 V * 0.5 A = 1.65 W" is worked out here
_REQ_ID = re.compile(r"^[\s|*-]*([A-Z]{2,6}-\d{1,3})\b")


def quantities(text: str) -> list[tuple[str, str, float]]:
    """(as written, dimension, SI value) of every electrical, thermal and
    time quantity in a text."""
    out = []
    for m in _QTY.finditer(text.replace("Ω", "ohm").replace("µ", "u")
                           .replace("μ", "u")):
        dim, k = UNITS[m[2].lower()]
        if (m[2] in ("S", "a", "c") or m[2][0] == "M" and dim != "Hz"
                or not float(m[1])
                or re.search(r"(?:±|\+/-?|-/\+)\s*$", m.string[:m.start(1)])
                or re.fullmatch(r"[\d.]+C", m[0]) and float(m[1]) < 5):
            continue    # siemens, megawatts, zero, a tolerance, a 0.5C rate
        out.append((m[0].strip(), dim, float(m[1]) * k))
    return out


def _not_ours(rep):
    """A report without this check's own findings: its words prove nothing."""
    if isinstance(rep, dict):
        if (rep.get("script") == "check_requirements"
                or str(rep.get("kind", "")).startswith("req_")):
            return None
        return {k: _not_ours(v) for k, v in rep.items()}
    return [_not_ours(v) for v in rep] if isinstance(rep, list) else rep


def evidence(ws: Path, cons) -> dict:
    """{values: {dimension: [...]}, bounds: [(lo, hi)], text}: every number
    with a unit that the constraints, the bounds and the reports hold."""
    values: dict[str, list[float]] = {}
    text: list[str] = []
    bounds: list[tuple[float, float]] = []

    def walk(o, key=""):
        if isinstance(o, dict):
            for k, v in o.items():
                for a, b in _RAIL.findall(str(k)):
                    values.setdefault("V", []).append(float(f"{a}.{b or 0}"))
                walk(v, str(k))
        elif isinstance(o, list):
            for v in o:
                walk(v, key)
        elif isinstance(o, str):
            text.append(o)
            for _, dim, v in quantities(o):
                values.setdefault(dim, []).append(v)
        elif isinstance(o, (int, float)) and not isinstance(o, bool):
            unit = {"voltage": "v", "current": "a", "power": "w"}.get(
                key, re.split(r"_", key)[-1].lower())
            unit = next((p for p in key.lower().split("_")[::-1]
                         if p in UNITS), unit)
            if unit in UNITS:
                dim, k = UNITS[unit]
                values.setdefault(dim, []).append(o * k)

    walk(cons)
    for p in sorted((ws / "reports").glob("*.json")):
        walk(_not_ours(_json(p)))
    for p in sorted((ws / "sims").rglob("*.bounds.json")):
        try:
            for b in simlib.load_bounds(p):
                lo, hi = b.get("min"), b.get("max")
                bounds.append((lo if lo is not None else hi,
                               hi if hi is not None else lo))
                text.append(str(b.get("msg") or ""))
                walk(b.get("msg"))
        except checklib.CheckError:
            continue                # sim_run owns a broken sidecar
    return {"values": values, "bounds": bounds, "text": "\n".join(text)}


def cited(dim: str, v: float, ev: dict) -> bool:
    tol = max(abs(v) * 0.005, 1e-12)
    if any(abs(abs(v) - abs(x)) <= tol for x in ev["values"].get(dim, ())):
        return True
    return any(abs(v - lo) <= tol or abs(v - hi) <= tol
               or lo <= v <= hi and hi - lo <= abs(v) * 0.5
               for lo, hi in ev["bounds"])


def trace_leg(ws: Path, text: str, vio) -> tuple[list[dict], dict]:
    cons = _json(constraints_file(ws))
    if cons is None or netlist_file(ws) is None:
        return [], {}
    ev = evidence(ws, cons)
    out, asked = [], 0
    for n in (3, 4, 5, 6):
        body, line = section(text, n)
        loose: dict[str, int] = {}
        for line_at, piece in doctext.pieces(body):
            if _UNSURE.search(piece):
                continue
            rid = _REQ_ID.match(piece)
            for said, dim, v in quantities(piece):
                if n == 4 and dim == "C":
                    continue        # req_environment_unstated
                asked += 1
                if not (rid and rid[1] in ev["text"] or cited(dim, v, ev)):
                    loose.setdefault(said, line + line_at(piece.find(said)))
        if loose:
            out.append(vio(
                "warning", "req_untraced",
                f"section {n}: no simulation bound, constraint or report "
                f"holds {', '.join(loose)}. Fix: point a sims/*.bounds.json "
                "limit, a constraints field or a reports/ calculation at each "
                "one, or mark it ASSUMED if nobody asked for it",
                section=n, line=min(loose.values()), numbers=list(loose)))
    return out, {"numbers_traced": asked}


def legs(ws: Path, vio) -> tuple[list[dict], dict]:
    req = ws / "requirements.md"
    if not req.is_file():
        return [], {}
    text = req.read_text(encoding="utf-8", errors="replace")
    out: list[dict] = []
    facts: dict = {}
    for leg in (environment_leg, drift_leg, block_leg, trace_leg):
        v, f = leg(ws, text, vio)
        out += v
        facts.update(f)
    return out, facts

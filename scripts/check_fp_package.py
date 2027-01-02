"""check_fp_package.py - every part's footprint against the package of the
part it names (P8 verify suite).

The misses (docs/miss-taxonomy.md, class 1): a 1N5819 drawn on SOD-123F
when the part named is a DO-41 or a SOD-123 (flexgrid-v3-1), a capacitor
whose JLC number is an 0402 part on an 0603 footprint (flexgrid-v3-2), an
SOIC-8 150 mil flash on the 208 mil footprint (ice1usb-r01-1). Each part on
the board names a part (an LCSC/JLC number, an MPN, or a Value that is a
part number); that part's record has a package; the package name and the
footprint name each say a mount (surface or through hole), a family (SOIC,
SOD-123F, SOT-23, QFN, chip size...), a pin count, a pitch and a body.
lib/pkgname.py reads both and compares only what both state, so a name it
can't read is "not judged", never a hit.

Where the part's record comes from, first found wins:
  1. an LCSC field on the footprint (`LCSC`, `LCSC Part`, `LCSC Part #`) or
     a JLC one (`JLCPN`, `JLC`, `JLCPCB Part #`): the code's package from
     parts.json beside the board, then reference/lcsc_packages.json, then
     (--live) JLC's record;
  2. an MPN field (`MPN`, `Manufacturer_Part_Number`, `MFR PN`, ...), or for
     a D, Q or U whose Value is a part number (`1N5819`, `W25Q80DVSNIG`),
     that Value: first its ordering code, read from the maker's own table
     (reference/mpn_packages.yaml via lib/mpn_decode.py, offline too:
     SN74HC595PW is TSSOP-16, ATTINY85-20SU the 208 mil SOIC,
     STM32F103C8T6 LQFP-48 7x7, W25Q80DVSNIG the 150 mil SOIC-8), else
     (--live) JLC's search for rows whose model is that exact name. A name
     those rows give in several packages, or a generic JEDEC one (1N4007,
     1N5819: registered DO-41, sold in SMA and SOD-123FL too), is judged
     against each: it passes when the footprint fits exactly one, is a
     warning when it fits none of them (live; offline only the registered
     package is known, so a miss there is "not judged"), and is "not
     judged" when it fits two or more. A Manufacturer field naming another
     maker than the table's leaves the code undecoded, and a Value that
     ends at a code starting a longer one (TPS2552D: TI's D, but DBV too)
     is taken as cut short, not judged. A Value-named part is reported as
     a warning: the designer may mean a variant the Value does not spell
     (1N5819W).
  A code with no record, or a record whose package name is not read, falls
  back to the decoded MPN field, then to the record's own model.
  3. none of those (no LCSC field, and a maker mpn_packages.yaml does not
     know, offline): the part's own record in the parts dir
     (datasheet_extract's parts/<MPN>.json, the one check_fp_geometry
     reads; found by the part number, MPN field, Value or LCSC field). Its
     `body_mm` ({dia, height} or {length, width}, tol_mm), else the body
     its package text states ("can dia 8.0 +-0.5, L 6.2 +-0.3",
     "D8xL10.5mm", "L 1.0 +/-0.05 x W 0.5 +/-0.05", "body 1.6 x 0.8 mm"),
     is held to the body the footprint's name is drawn for: a KiCad round
     can (CP_Elec_6.3x7.7, CP_Radial_D8.0mm) or a chip case (0402 is
     1.0 x 0.5). A can's diameter or a chip's length or width off by more
     than the record's tolerance (else 0.5 mm, or 10 %) is an error; a can
     of the right diameter and another height is a warning (#1366,
     haos-voice C715: Panasonic's 8 mm E can on the 6.3 mm D8 land). The
     record's free text is not read as a package name: "QFN28 5 x 5" there
     reads as 285 pins.
  None read: "not judged", never a guess.
--live answers are cached in --cache (default ~/.cache/hwde/fp_package) so
a sweep asks JLC once per code or name.

The pin count on the footprint side is the one its name gives (SOT-23-5,
QFN-32-1EP is 32), else its numbered pads (one more than the part's is an
exposed pad). The mount on the footprint side is its pads': SMD pads only is
surface mount, plated pins only is through hole.

A passive (R, C, L) bought by LCSC/JLC number has its value checked too:
the record's description gives the capacitance, resistance or inductance,
and a Value more than 2 % off is a hit (flexgrid V3 C9: "100 uF" bought as
C12530, a 2.2 uF part). A maker's part number that spells its value in
full (reference/mpn_values.yaml: Taiyo Yuden, Coilcraft, Samsung, Murata,
Yageo, Uni-Royal, Bourns) is held to the Value the same way, without a
record: CBC3225T101KR is a 100 uH coil, so it can't go on a 10 uH place.

Every C and R on a chip-size footprint, part number or not, has its stated
value held to its case (reference/case_limits.yaml, the makers' lineup
charts): a 22 uF 0402 or a 1 W 0603 cannot be bought. Its `case_limits_judged`
counts them.

A C or R with no part number is judged against its case: a chip case its
Value names ("C_0.1u_0402_10V", "100nF 0603"; else a Package, Case or Size
field) must be the footprint's (a 0402 named on an 0603 or a through-hole
footprint is a hit), and one whose value was held to its case above counts
as judged too. A bare "1206" Value may be an ohm value and is not read.

Kinds:
  footprint_package_mismatch  the footprint and the named part's package
                              disagree on mount, family, pins, pitch or
                              body width; or a passive's Value names
                              another chip case than its footprint's
                              (a warning)
  lcsc_value_mismatch         the Value and the LCSC/JLC record's value
                              disagree
  mpn_value_mismatch          the Value and the value the maker's part number
                              spells disagree, or the number is another kind
                              of part (a resistor's on a capacitor)
  passive_case_limit          a C or R states more than its chip case holds:
                              a capacitance over 2.5x the largest the Yageo
                              and KEMET charts list for the case, voltage
                              and dielectric (X5R, X7R; C0G or unstated is
                              held to any dielectric's), or a power over 2x Yageo RC_L's
                              rating (lib/case_limits.py; a warning)
  dielectric_mismatch         a capacitor's dielectric (C0G/NP0, X5R,
                              X7R...) named in its Value, a Dielectric or
                              Temperature Coefficient field, its parts.json
                              value, an MPN field beside its LCSC code or
                              its architecture/sheets.md row is not the one
                              it is bought as: its record's Temperature
                              Coefficient or description, else the
                              dielectric code in its model or MPN (Murata,
                              Samsung, KEMET, AVX, Walsin, Fenghua, or a
                              name such as X7R in it; #1588, a warning)

The report's `judged` counts parts both sides could be read for; `not_judged`
says why each other part wasn't.

CLI: --pcb board.kicad_pcb [--parts parts.json] [--sheets sheets.md]
     [--live] [--cache DIR] [--land DIR] [--out report.json]
     exit 0 pass / 1 violations / 2 error, per SPEC section 6.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))
import bom_cpl  # noqa: E402  (is_lcsc_field)
import case_limits  # noqa: E402
import checklib  # noqa: E402
import engcalc  # noqa: E402
import fpfix  # noqa: E402
import landing  # noqa: E402
import lcsc_packages  # noqa: E402
import mpn_decode  # noqa: E402
import mpn_value  # noqa: E402
import pkgname  # noqa: E402
import stocklib  # noqa: E402

SCRIPT = "check_fp_package"
CACHE = Path.home() / ".cache" / "hwde" / "fp_package"

_JLC_FIELD = re.compile(r"^JLC(?:PCB)?(?:\s*PART)?\s*(?:PN|#|NO\.?|NUMBER)?$",
                        re.I)
_MPN_FIELD = re.compile(
    r"^(?:MPN#?|MFR\.?\s*(?:PART\s*)?(?:#|PN|NO\.?|NUMBER)?|MF?PN|"
    r"MANUFACTURER[_\s]*PART[_\s]*(?:NUMBER|#|NO\.?)?|PART\s*NUMBER|PN)$",
    re.I)
_MAKER_FIELD = re.compile(r"^(?:MANUFACTURER|MFR\.?|MFG|MAKER|VENDOR)"
                          r"(?:[_\s]*NAME)?$", re.I)
_CODE = re.compile(r"^C\d{3,9}$")
# a Value that is a part number: letters and digits, at least 5 long, with
# both a letter and two digits, and no value unit standing alone
_PARTNO = re.compile(r"^(?=.*[A-Z])(?=(?:.*\d){2})[A-Z0-9][A-Z0-9\-./+#]{4,}$")


def is_jlc_field(name: str) -> bool:
    return bool(_JLC_FIELD.match(name.strip()))


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", str(s or "")).upper()


# ------------------------------------------------------------------ board

def footprints(pcb: Path) -> list[dict]:
    """Every footprint: ref, fpid, value, props, pad count, pad mount,
    attrs, position and layer."""
    text = pcb.read_text(encoding="utf-8")
    out = []
    for head, s, e in fpfix.top_level_nodes(text):
        if head != "footprint":
            continue
        root = fpfix._parse(text[s:e])
        props: dict[str, str] = {}
        attrs: set[str] = set()
        numbers: set[str] = set()
        kinds: set[str] = set()
        for c in root[1:]:
            if not isinstance(c, list) or not c:
                continue
            h = str(fpfix._tok(c[0]))
            if h == "property" and len(c) >= 3:
                props[str(fpfix._tok(c[1]))] = str(fpfix._tok(c[2]))
            elif h == "attr":
                attrs |= {str(fpfix._tok(a)) for a in c[1:]}
            elif h == "pad" and len(c) >= 3:
                num, kind = str(fpfix._tok(c[1])), str(fpfix._tok(c[2]))
                if kind in ("smd", "thru_hole") and num:
                    numbers.add(num)
                    kinds.add(kind)
        at = fpfix._nums(fpfix._kid(root, "at"))
        layer = fpfix._kid(root, "layer")
        out.append({
            "ref": props.get("Reference", "?"),
            "fpid": str(fpfix._tok(root[1])),
            "value": props.get("Value", ""),
            "props": props, "attrs": attrs, "pads": len(numbers),
            "pad_mount": ({"smd"} == kinds and "smd")
            or ({"thru_hole"} == kinds and "tht") or None,
            "at": at[:2] if len(at) >= 2 else None,
            "layer": str(fpfix._tok(layer[1])) if layer is not None else None,
        })
    return out


def part_number(fp: dict) -> tuple[str | None, str | None, str]:
    """(LCSC code, MPN, where it was read). The code wins when both are
    there; a Value is read as an MPN only on a D, Q or U."""
    props = fp["props"]
    code = (bom_cpl.lcsc_ordered(props.items()) or "").upper()
    if _CODE.match(code):
        return code, None, "LCSC field"
    code = next((v.strip().upper() for k, v in props.items()
                 if is_jlc_field(k) and _CODE.match(v.strip().upper())), None)
    if code:
        return code, None, "JLC field"
    mpn = next((v.strip() for k, v in props.items()
                if _MPN_FIELD.match(k.strip()) and v.strip()
                and v.strip() not in ("~", "-")), None)
    if mpn:
        return None, mpn, "MPN field"
    val = fp["value"].strip()
    prefix = re.match(r"[A-Z]+", fp["ref"].upper())
    if prefix and prefix.group(0) in ("D", "Q", "U", "IC"):
        if _PARTNO.match(val.upper()) and engcalc.parse_value(val) is None:
            return None, val, "Value"
        # a type word, a comma, then the part number ("LDO, AP2112K-3.3")
        typed = landing.typed_value(val)
        if typed:
            return None, typed, "Value"
    return None, None, ""


# ------------------------------------------------------------------ dielectric

# a ceramic capacitor's dielectric class written out: EIA class-1 C0G (also
# written COG, NP0, NPO) and the class-2 codes (#1588)
_DIEL = re.compile(r"(?<![A-Z0-9])(C0G|COG|NP0|NPO|X5R|X5S|X6S|X6T|X7R|X7S|"
                   r"X7T|X8R|X8L|Y5V|Z5U)(?![A-Z0-9])", re.I)
_DIEL_IN_MPN = re.compile(r"(C0G|NP0|NPO|X5R|X5S|X6S|X6T|X7R|X7S|X7T|X8R|"
                          r"X8L|Y5V|Z5U)", re.I)
_TC_FIELD = re.compile(r"^(?:DIELECTRIC|TEMP(?:ERATURE)?[_\s]*(?:COEFF?"
                       r"(?:ICIENT)?|CHARACTERISTICS?)|TEMPCO|TC|TCC)$", re.I)
# the dielectric letter(s) in the makers' ordering codes, each from its
# catalogue's part-numbering page
_DIEL_CODES = (
    # Murata GRM/GCM/GRT/GCJ/GJM/GCQ: series, case (2 digits), height,
    # then the temperature characteristic (GRM18 8R7 1H104 KA01: R7 = X7R)
    (re.compile(r"^G(?:RM|CM|RT|CJ|JM|CQ)\d{2}[0-9A-Z]([0-9A-Z]{2})"),
     {"5C": "C0G", "R6": "X5R", "R7": "X7R", "C7": "X7S", "C8": "X6S",
      "D7": "X7T", "F5": "Y5V", "L8": "X8L", "C6": "X5S"}),
    # Samsung CL: case (2 digits), then the characteristic letter
    (re.compile(r"^CL\d{2}([ABCF])\d{3}"),
     {"A": "X5R", "B": "X7R", "C": "C0G", "F": "Y5V"}),
    # KEMET C0603C104K5RAC: case, C, capacitance, tolerance, voltage, then
    # the dielectric letter
    (re.compile(r"^C(?:0201|0402|0603|0805|1206|1210|1812|2220)C\d{3}[A-Z]"
                r"[0-9A-Z]([GRPUV])"),
     {"G": "C0G", "R": "X7R", "P": "X5R", "U": "Z5U", "V": "Y5V"}),
    # Walsin and Fenghua: case, dielectric, capacitance, tolerance
    (re.compile(r"^(?:0201|0402|0603|0805|1206|1210)(CG|N|B|X|F)\d{3}[A-Z]"),
     {"CG": "C0G", "N": "C0G", "B": "X7R", "X": "X5R", "F": "Y5V"}),
    # AVX/KYOCERA 0603YC104KAT2A: case, voltage, dielectric, capacitance,
    # tolerance, A
    (re.compile(r"^(?:0402|0603|0805|1206|1210)[1-9YZ]([ACDG])\d{3}[A-Z]A"),
     {"A": "C0G", "C": "X7R", "D": "X5R", "G": "Y5V"}),
)


def dielectric_of(text: str) -> set[str]:
    """The dielectric classes written in a piece of text, COG/NP0/NPO
    read as C0G."""
    out = set()
    for m in _DIEL.finditer(str(text or "")):
        d = m.group(1).upper()
        out.add("C0G" if d in ("COG", "NP0", "NPO") else d)
    return out


def dielectric_from_mpn(mpn: str) -> str | None:
    """The dielectric a ceramic capacitor's part number codes for, or None
    when no maker's numbering is read in full."""
    m_ = re.sub(r"[\s\-]", "", str(mpn or "")).upper()
    for pat, table in _DIEL_CODES:
        m = pat.match(m_)
        if m and m.group(1) in table:
            return table[m.group(1)]
    # Yageo CC0603KRX7R9BB104, TDK C1608X7R1H104K: the name itself
    found = {("C0G" if d in ("NP0", "NPO") else d)
             for d in (x.upper() for x in _DIEL_IN_MPN.findall(m_))}
    return found.pop() if len(found) == 1 else None


def bought_dielectric(rec: dict | None, mpn: str | None
                      ) -> tuple[str | None, str]:
    """(class, where read) for the part a capacitor is bought as: its
    record's Temperature Coefficient, else one class its description
    names, else the record's model decoded; with no record, the MPN
    decoded."""
    if rec:
        d = dielectric_of(rec.get("dielectric") or "")
        if len(d) == 1:
            return d.pop(), f"{rec['source']}'s Temperature Coefficient"
        d = dielectric_of(rec.get("description") or "")
        if len(d) == 1:
            return d.pop(), f"{rec['source']}'s description"
        if rec.get("model"):
            d1 = dielectric_from_mpn(rec["model"])
            if d1:
                return d1, f"its model {rec['model']} ({rec['source']})"
        return None, ""
    if mpn:
        d1 = dielectric_from_mpn(mpn)
        if d1:
            return d1, f"its MPN {mpn}"
    return None, ""


def find_sheets_md(pcb: Path) -> Path | None:
    for p in (pcb.parent / "architecture" / "sheets.md",
              pcb.parent.parent / "architecture" / "sheets.md"):
        if p.is_file():
            return p
    return None


_REF = re.compile(r"^([A-Z]+)(\d+)$")


def _refs_in_cell(cell: str) -> list[str] | None:
    """The refs a table cell lists ("C5", "C1-C4", "C7, C8"), or None when
    it is anything else."""
    out = []
    for tok in re.split(r"\s*[,/;]\s*|\s+", cell.strip()):
        if not tok:
            continue
        ends = [_REF.match(x.upper())
                for x in re.split("[-\u2013]", tok, maxsplit=1)]
        if not all(ends):
            return None
        if len(ends) == 1:
            out.append(tok.upper())
            continue
        (p, lo), (q, hi) = ends[0].groups(), ends[1].groups()
        if p != q or not 0 <= int(hi) - int(lo) < 200:
            return None
        out += [f"{p}{n}" for n in range(int(lo), int(hi) + 1)]
    return out or None


def sheet_dielectrics(path: Path | None) -> dict[str, tuple[str, str]]:
    """ref -> (class, the row) from architecture/sheets.md: table rows
    whose first cell lists only refs and that name exactly one dielectric
    class ("| C7, C8 | 1 nF | C0G/NP0 50 V 0603 |")."""
    out: dict[str, tuple[str, str]] = {}
    if not path or not path.is_file():
        return out
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return out
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        refs = _refs_in_cell(cells[0].strip("*` ")) if cells else None
        if not refs:
            continue
        d = dielectric_of(" ".join(cells[1:]))
        if len(d) != 1:
            continue
        cls = d.pop()
        for r in refs:
            out[r] = (cls, s if len(s) <= 120 else s[:117] + "...")
    return out


# ------------------------------------------------------------------ records

def parts_json_records(path: Path | None) -> tuple[dict, dict]:
    """(LCSC code -> record, ref -> (code, record)) from parts.json, a
    record being {package, description, model, source}. A row's `refdes`
    says which parts it buys, so a ref it lists is judged against it."""
    codes: dict[str, dict] = {}
    refs: dict[str, tuple[str, dict]] = {}
    if not path or not path.is_file():
        return codes, refs
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return codes, refs
    rows = data.get("parts") if isinstance(data, dict) else data
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and r.get("lcsc") and r.get("package"):
            code = str(r["lcsc"]).strip().upper()
            rec = {"package": str(r["package"]),
                   "description": str(r.get("description") or ""),
                   "model": r.get("mpn") or None, "source": "parts.json",
                   "value": str(r.get("value") or ""),
                   "dielectric": next(
                       (str(a.get("value") or "")
                        for a in r.get("attributes") or []
                        if isinstance(a, dict)
                        and _TC_FIELD.match(str(a.get("name") or ""))), "")}
            codes[code] = rec
            for ref in r.get("refdes") or []:
                refs[str(ref)] = (code, rec)
    return codes, refs


def find_parts_json(pcb: Path) -> Path | None:
    for p in (pcb.parent / "parts.json", pcb.parent / "parts" / "parts.json",
              pcb.parent.parent / "parts" / "parts.json"):
        if p.is_file():
            return p
    return None


class Records:
    """Where a part's package and value are looked up, with the --live
    answers cached on disk."""

    def __init__(self, local: dict, table: dict, live: bool,
                 cache: Path | None, fetch=None, refs: dict | None = None,
                 part_recs: dict | None = None,
                 land: landing.Landing | None = None,
                 sheets: dict | None = None):
        self.local, self.table, self.live = local, table, live
        self.sheets = sheets or {}  # sheet_dielectrics(): ref -> (class, row)
        self._codes: dict[str, dict | None] = {}
        self.land = land  # --land: what land_batch read for the board's parts
        self.refs = refs or {}
        self.part_recs = part_recs or {}  # part_records(): the parts dir
        self.cache, self.fetch = cache, fetch or stocklib.http_fetch
        self.errors: list[str] = []

    def _cached(self, key: str, ask):
        f = self.cache / f"{re.sub(r'[^A-Za-z0-9._-]', '_', key)}.json" \
            if self.cache else None
        if f and f.is_file():
            try:
                return json.loads(f.read_text(encoding="utf-8"))["rows"]
            except (OSError, ValueError, KeyError):
                pass
        rows = ask()
        if f:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"key": key, "read": time.strftime(
                "%Y-%m-%d"), "rows": rows}), encoding="utf-8")
        return rows

    def _search(self, keyword: str) -> list[dict]:
        body = self.fetch("POST", stocklib.JLC_SEARCH,
                          {"keyword": keyword, "currentPage": 1,
                           "pageSize": 50})
        try:
            rows = body["data"]["componentPageInfo"]["list"] or []
        except (KeyError, TypeError) as exc:
            if isinstance(body, dict) and body.get("code") not in (200, None):
                raise stocklib.SourceError(
                    f"JLC search answered code {body.get('code')}") from exc
            rows = []
        return [{"code": r.get("componentCode") or "",
                 "model": r.get("componentModelEn") or "",
                 "package": r.get("componentSpecificationEn") or "",
                 "description": r.get("describe") or ""} for r in rows]

    def by_code(self, code: str) -> dict | None:
        """{package, description, model, source} or None (with why in
        self.errors when JLC could not be asked). Asked once a run: the
        dielectric check asks again for the code the package check read."""
        if code not in self._codes:
            self._codes[code] = self._by_code(code)
        return self._codes[code]

    def _by_code(self, code: str) -> dict | None:
        if code in self.local:
            return self.local[code]
        live = None
        if self.live:
            try:
                rows = self._cached(code, lambda: self._search(code))
                live = next((r for r in rows if r["code"].upper() == code),
                            None)
            except stocklib.SourceError as exc:
                self.errors.append(f"{code}: {exc}")
        if live:
            return {**live, "source": "JLC's record"}
        ent = self.table.get(code)
        if isinstance(ent, dict) and ent.get("package"):
            return {"package": ent["package"], "description": "",
                    "model": ent.get("model"),
                    "source": "reference/lcsc_packages.json"}
        return None

    def by_mpn(self, mpn: str, maker: str | None = None
               ) -> tuple[dict | None, str]:
        """(record, why not) for an exact model name: its ordering code
        read from the maker's own table (lib/mpn_decode.py), else (--live)
        the JLC rows whose model is the name. Rows that disagree on the
        package, or a generic JEDEC name (an `open` table entry: 1N4007 is
        registered DO-41 but sold in SMA and SOD-123FL too), give a record
        with `candidates`, one per package, for check() to judge."""
        dec = decoded(mpn, maker)
        if dec and not dec.get("open"):
            return dec, ""
        if not self.live:
            return (dec, "") if dec else (
                None, "an MPN is looked up only with --live")
        try:
            rows = self._cached("mpn-" + _norm(mpn),
                                lambda: self._search(mpn))
        except stocklib.SourceError as exc:
            self.errors.append(f"{mpn}: {exc}")
            return (dec, "") if dec else (
                None, f"JLC could not be asked ({exc})")
        exact = [r for r in rows if _norm(r["model"]) == _norm(mpn)
                 and r["package"]]
        if not exact:
            return (dec, "") if dec else (
                None, "JLC lists no part of that exact name")
        seen = {}
        for r in exact:
            d = pkgname.describe(r["package"])
            key = (d["mount"], d["family"], d["chip"], d["pins"])
            seen.setdefault(key, []).append(r)
        if len(seen) == 1 and not dec:
            if next(iter(seen))[1] is None and next(iter(seen))[2] is None:
                return None, f"package {exact[0]['package']!r} not read"
            r = exact[0]
            codes = ", ".join(x["code"] for x in exact[:4])
            return {**r, "source": f"JLC's parts named {mpn} ({codes})",
                    "rows": len(exact)}, ""
        cands = [{"package": rs[0]["package"], "desc": None,
                  "source": "JLC's " + ", ".join(x["code"] for x in rs[:3])}
                 for rs in seen.values()]
        if dec:
            jd = dec["candidates"][0]["desc"]
            if (jd["mount"], jd["family"], jd["chip"], jd["pins"]) \
                    not in seen:
                cands = [dec["candidates"][0]] + cands
        pk = sorted({c["package"] for c in cands})
        return {"package": " or ".join(pk), "description": "", "model": None,
                "source": f"JLC's parts named {mpn}"
                          + (f" and {dec['maker']}" if dec else ""),
                "candidates": cands, "open": True, "rows": len(exact)}, ""


def dielectric_verdict(fp: dict, code: str | None, mpn: str | None,
                       recs: Records) -> dict | None:
    """#1588: the dielectric a capacitor is bought as (bought_dielectric)
    held to each place the design states one: its Value, a Dielectric or
    Temperature Coefficient field, its parts.json row's value, an MPN field
    beside the LCSC code it is bought by, and its row in
    architecture/sheets.md. None when the bought class or every stated one
    is unread; else {bought, from, stated: [(where, classes, text)], off:
    the stated ones that don't name it}."""
    rec = recs.by_code(code) if code else None
    bought, src = bought_dielectric(rec, None if code else mpn)
    if not bought:
        return None
    stated = []

    def say(where: str, text: str) -> None:
        d = dielectric_of(text)
        if d:
            stated.append((where, d, text))

    say("Value", fp["value"])
    for k, v in fp["props"].items():
        if _TC_FIELD.match(k.strip()):
            say(f"{k} field", v)
        elif code and _MPN_FIELD.match(k.strip()):
            d1 = dielectric_from_mpn(v)
            if d1:
                stated.append((f"{k} field ({v})", {d1}, v))
    if rec and rec.get("source") == "parts.json" and rec.get("value"):
        say("parts.json value", rec["value"])
    if fp["ref"] in recs.sheets:
        cls, row = recs.sheets[fp["ref"]]
        stated.append(("architecture/sheets.md row", {cls}, row))
    if not stated:
        return None
    # a second LCSC/JLC field naming another part: the last LCSC one is
    # bought (part_number), and a stale twin is the usual cause of a mismatch
    others = [(k, v.strip().upper()) for k, v in fp["props"].items()
              if (bom_cpl.is_lcsc_field(k) or is_jlc_field(k))
              and _CODE.match(v.strip().upper()) and v.strip().upper() != code]
    return {"bought": bought, "from": src, "stated": stated,
            "off": [s for s in stated if bought not in s[1]],
            "other_codes": others}


def _landed_reads(package: str) -> bool:
    """A landed package name that fixes a land: a family or chip size
    ("SMD,3x3mm" names only the mount, so it is looked up as before)."""
    d = pkgname.describe(package)
    return bool(d["family"] or d["chip"])


def misfit_verdict(landed: dict, fp: dict) -> tuple[str, list[str], list[str]]:
    """(verdict, why, cites) for a part land_batch refused because no maker
    listing's package fits its pads (landing.MISFIT_GATES), judged again
    against this footprint, one listing at a time: a listing read by its
    package name by lib/pkgname.compare, a listing read by its maker's
    drawing by what land_batch found off for this footprint. "hit" when
    every listing is firmly off (each cited with what is off), "ok" when
    one fits, else "skip": a listing whose name leaves the land open
    (MSOP-8, DFN-8), a name or footprint not read, or no listings written
    (a report land_batch wrote before it listed them)."""
    listings = landed.get("listings") or []
    if not listings:
        return "skip", ["landing wrote no listings for its misfit"], []
    foot = pkgname.describe(fp["fpid"])
    if fp["pad_mount"]:
        foot["mount"] = fp["pad_mount"]
    if not (foot["mount"] or foot["family"]):
        return "skip", ["the footprint's name is not read"], []
    why, cites = [], []
    for li in listings:
        cite = f"{li.get('mpn') or '?'} ({li.get('lcsc') or 'no LCSC code'}, " \
               f"{li.get('package') or 'no package'})"
        cites.append(cite)
        by = li.get("by")
        if by == "drawing":
            off = (li.get("off") or {}).get(fp["fpid"])
            if off is None:
                return "skip", [f"landing did not fit {cite} to this footprint"], []
            if not off:
                return "ok", [], cites
            why.append(f"{cite}: {off}")
        elif by == "name":
            part = pkgname.describe(li.get("package") or "")
            if not (part["family"] or part["chip"]):
                return "skip", [f"the package of {cite} is not read"], []
            bad = pkgname.compare(part, foot, fp["pads"])
            if not bad:
                return "ok", [], cites
            why.append(f"{cite}: {bad[0]}")
        else:  # vague, or a kind this reader does not know
            return "skip", [f"{cite}'s package name leaves the land open"], []
    return "hit", why, cites


def _candidates(rec: dict, foot: dict, pads) -> tuple[str, str]:
    """A name sold in several packages against one footprint: ("ok", "")
    when the footprint fits exactly one, ("hit", why) when it fits none
    and every package was read (and, for a generic name offline, never:
    other makers' bodies are not known), else ("skip", why)."""
    if not (foot["mount"] or foot["family"]):
        return "skip", "the footprint's name is not read"
    fits, unread, why = [], [], []
    for c in rec["candidates"]:
        part = c.get("desc") or pkgname.describe(c["package"])
        if not (part["family"] or part["chip"]):
            unread.append(c["package"])
            continue
        bad = pkgname.compare(part, foot, pads)
        if bad:
            why.append(f"{c['package']}: {bad[0]}")
        else:
            fits.append(c["package"])
    if len(fits) == 1 and not unread:
        return "ok", ""
    if len(fits) > 1:
        return "skip", "the name is sold in several packages and the " \
            "footprint fits more than one"
    if fits:
        return "skip", "the name is sold in several packages, some not read"
    if unread:
        return "skip", "the name is sold in several packages, some not read"
    if rec.get("offline"):
        return "skip", "a generic name sold in other packages too " \
            "(--live asks JLC which)"
    return "hit", "; ".join(why)


def maker_of(fp: dict) -> str | None:
    return next((v.strip() for k, v in fp["props"].items()
                 if _MAKER_FIELD.match(k.strip()) and v.strip()), None)


def decoded(mpn: str | None, maker: str | None = None) -> dict | None:
    """The record an MPN's ordering code gives (reference/
    mpn_packages.yaml), or None. A Manufacturer field naming another maker
    than the table's (a 74HC595D from Toshiba) is not decoded: the code
    letters are that maker's own."""
    if not mpn:
        return None
    dec = mpn_decode.decode(mpn)
    if not dec:
        return None
    if dec.get("open"):
        # a generic JEDEC name: any maker's, its registered package one
        # candidate (offline the only one known)
        cand = {"package": dec["package"], "desc": dec["desc"],
                "source": dec["source"]}
        return {"package": dec["package"], "description": "", "model": None,
                "source": dec["source"], "maker": dec["maker"],
                "candidates": [cand], "open": True, "offline": True,
                "rows": 2}
    if maker:
        words = {w for w in re.split(r"[^a-z]+", dec["maker"].split()[0]
                                     .lower()) if len(w) > 2}
        words |= {"atmel"} if "microchip" in words else set()
        words |= {"fairchild"} if "onsemi" in words else set()
        words |= {"siliconix"} if "vishay" in words else set()
        mk = maker.lower()
        if words and not any(w in mk for w in words) and not (
                "texas" in words and re.search(r"\bti\b", mk)) and not (
                "onsemi" in words and "on semi" in mk):
            return None
    return {"package": dec["package"], "desc": dec["desc"],
            "description": "", "model": None, "source": dec["source"],
            "maker": dec["maker"], "decoded": True, "cut": dec["cut"],
            "rows": 2}


def _mpn_field(fp: dict) -> str | None:
    return next((v.strip() for k, v in fp["props"].items()
                 if _MPN_FIELD.match(k.strip()) and v.strip()
                 and v.strip() not in ("~", "-")), None)


# ------------------------------------------------------------ part records

def part_records(parts: Path | None) -> dict[str, tuple[str, dict]]:
    """The workspace's part records (datasheet_extract's parts/<MPN>.json,
    the ones check_fp_geometry reads) that name an mpn and give a package
    or a `body_mm`, keyed by lower-cased mpn, lcsc and file stem: name ->
    ("dir/file", record). `parts` is the parts dir or a file in it such as parts.json;
    a key two records share goes to the first file by name (#1366)."""
    if parts is None:
        return {}
    d = Path(parts)
    d = d.parent if (d.is_file() or d.suffix == ".json") else d
    if not d.is_dir():
        return {}
    out: dict[str, tuple[str, dict]] = {}
    for f in sorted(d.glob("*.json")):
        if f.name.endswith(".grounding.json") or f.name == "parts.json":
            continue
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not (isinstance(rec, dict) and isinstance(rec.get("mpn"), str)
                and (isinstance(rec.get("package"), str) or rec.get("body_mm"))):
            continue
        for key in (rec.get("mpn"), rec.get("lcsc"), f.stem):
            if isinstance(key, str) and key.strip():
                out.setdefault(key.strip().lower(), (f"{d.name}/{f.name}",
                                                     rec))
    return out


def part_record_of(fp: dict, mpn: str | None, records: dict
                   ) -> tuple[str, dict] | None:
    """The record of the part on this footprint, found by the MPN read
    from it, its MPN field, Value or LCSC field, in that order."""
    keys = [mpn, _mpn_field(fp), fp["value"]] + [
        v for k, v in fp["props"].items()
        if bom_cpl.is_lcsc_field(k) or is_jlc_field(k)]
    for k in keys:
        k = (k or "").strip().lower()
        if k and k in records:
            return records[k]
    return None


_N = r"(\d+(?:\.\d+)?)"
_TOL = r"(?:\s*mm)?(?:\s*(?:\+/-|\+-|±)\s*" + _N + r")?"
# a round can: Panasonic's "can dia 8.0 +-0.5, L 6.2 +-0.3", "body
# diameter 6.3 x height 5.4", LCSC's "D8xL10.5mm", "dia 8.0 x 6.2 L"
_CAN = [
    re.compile(r"\b(?:can|case|body)\s+(?:dia(?:meter)?\.?|ø|φ|Φ|D)\s*"
               + _N + _TOL + r"(?:\s*mm)?\s*[,x×]?\s*(?:L|H|height|length)\.?\s*"
               + _N + _TOL, re.I),
    re.compile(r"\b(?:can|case|body)\s+(?:dia(?:meter)?\.?|ø|φ|Φ|D)\s*"
               + _N + _TOL, re.I),
    re.compile(r"(?<![A-Za-z])(?:D|ø|φ|Φ)\s*" + _N + r"()\s*(?:mm\s*)?[x×]\s*"
               r"L\s*" + _N + r"()(?:\s*mm)?\b", re.I),
    re.compile(r"\bdia\.?\s*" + _N + r"()\s*(?:mm\s*)?[x×]\s*" + _N
               + r"()\s*(?:mm\s*)?L\b", re.I),
]
# a chip body: "L 1.0 +/-0.05 x W 0.5 +/-0.05" (Murata, Samsung, Yageo),
# "1.0 +-0.05 long x 0.5 +-0.05 wide" (Murata BLM), "body 1.6 +-0.1 x 0.8
# +-0.1 mm" (Wurth LEDs; the larger is taken as the length)
_BOX = [
    re.compile(r"\bL\s*" + _N + _TOL + r"\s*(?:mm\s*)?[x×]\s*W\s*" + _N
               + _TOL),
    re.compile(r"(?<![\d.])" + _N + _TOL + r"\s*(?:mm\s*)?long,?\s*(?:[x×]|and)?"
               r"\s*" + _N + _TOL + r"\s*(?:mm\s*)?wide\b", re.I),
    re.compile(r"\bbody\s+" + _N + _TOL + r"\s*(?:mm\s*)?[x×]\s*" + _N + _TOL
               + r"(?![\d.]|\s*(?:mm\s*)?[x×])", re.I),
]
# a chip case's nominal body, length x width in mm (EIA-198 metric codes)
_CHIP_MM = {"01005": (0.4, 0.2), "0201": (0.6, 0.3), "0402": (1.0, 0.5),
            "0603": (1.6, 0.8), "0805": (2.0, 1.25), "1206": (3.2, 1.6),
            "1210": (3.2, 2.5), "2010": (5.0, 2.5), "2512": (6.4, 3.2)}
# KiCad's round-can footprints: CP_Elec_6.3x7.7 (dia x height), C_Elec_8x10.2,
# CP_Radial_D8.0mm_P3.50mm (dia)
_CAN_FP = re.compile(r"^C[P]?_(?:Elec_" + _N + r"x" + _N + r"|Radial_D" + _N
                     + r"mm)")


def _f(s) -> float | None:
    return float(s) if s not in (None, "") else None


def record_body(rec: dict) -> dict | None:
    """The body a part record gives: {shape: "can", dia, height, tol_dia,
    tol_height} or {shape: "box", length, width, tol_length, tol_width},
    with `text` the words it was read from. A `body_mm` field ({dia,
    height} or {length, width}, with tol_mm) wins over the package text;
    a text that says neither form is None, never a guess."""
    b = rec.get("body_mm")
    if isinstance(b, dict):
        tol = _f(b.get("tol_mm")) if isinstance(b.get("tol_mm"), (int, float)) \
            else None
        try:
            if b.get("dia") is not None:
                return {"shape": "can", "dia": float(b["dia"]),
                        "height": _f(b.get("height")), "tol_dia": tol,
                        "tol_height": tol, "text": f"body_mm {json.dumps(b)}"}
            if b.get("length") is not None and b.get("width") is not None:
                return {"shape": "box", "length": float(b["length"]),
                        "width": float(b["width"]), "tol_length": tol,
                        "tol_width": tol, "text": f"body_mm {json.dumps(b)}"}
        except (TypeError, ValueError):
            return None
    text = rec.get("package") if isinstance(rec.get("package"), str) else ""
    for rx in _CAN:
        m = rx.search(text)
        if m:
            g = list(m.groups()) + [None] * 4
            if len(m.groups()) == 2:      # dia and its tolerance only
                g = [g[0], g[1], None, None]
            return {"shape": "can", "dia": float(g[0]), "tol_dia": _f(g[1]),
                    "height": _f(g[2]), "tol_height": _f(g[3]),
                    "text": m.group(0).strip()}
    for rx in _BOX:
        m = rx.search(text)
        if m:
            (a, ta), (b, tb) = sorted(
                ((float(m.group(1)), _f(m.group(2))),
                 (float(m.group(3)), _f(m.group(4)))), reverse=True)
            return {"shape": "box", "length": a, "tol_length": ta,
                    "width": b, "tol_width": tb, "text": m.group(0).strip()}
    return None


def footprint_body(fpid: str) -> dict | None:
    """The body a footprint's name is drawn for, in record_body's shapes:
    a KiCad round can (CP_Elec_6.3x7.7, CP_Radial_D8.0mm) or a chip case
    (C_0402_1005Metric, its EIA nominal 1.0 x 0.5); else None."""
    name = fpid.split(":")[-1]
    m = _CAN_FP.match(name)
    if m:
        return {"shape": "can", "dia": float(m.group(1) or m.group(3)),
                "height": _f(m.group(2))}
    code = engcalc.package_code(fpid)
    if code in _CHIP_MM:
        return {"shape": "box", "length": _CHIP_MM[code][0],
                "width": _CHIP_MM[code][1], "chip": code}
    return None


def compare_body(part: dict, foot: dict) -> tuple[str, list[str]]:
    """("ok" | "error" | "warning" | "skip", reasons): each dimension both
    give, against the record's tolerance (else 0.5 mm on a can, 10 % on a
    chip). A can's diameter or a chip's length or width off is the wrong
    part (an error); a can of the right diameter but another height sits on
    the same land (a warning)."""
    if part["shape"] != foot["shape"]:
        return "skip", ["the part record's body and the footprint's are not "
                        "the same kind"]
    dims = (("dia", "diameter", True), ("height", "height", False)) \
        if part["shape"] == "can" else \
        (("length", "length", True), ("width", "width", True))
    errs, warns = [], []
    for key, word, hard in dims:
        a, b = part.get(key), foot.get(key)
        if a is None or b is None:
            continue
        tol = part.get(f"tol_{key}")
        if tol is None:
            tol = 0.5 if part["shape"] == "can" else 0.1 * a
        if abs(a - b) > tol + 1e-9:
            (errs if hard else warns).append(
                f"the part's {word} is {a:g} mm (+-{tol:g}), the "
                f"footprint's {b:g} mm")
    return ("error", errs + warns) if errs else (
        ("warning", warns) if warns else ("ok", []))


# ------------------------------------------------------------------ values

_DESC_VAL = {
    "C": re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*([pnuµμm]?)F(?![a-zA-Z])"),
    "R": re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*([mkKM]?)\s*(?:Ω|ohms?\b)",
                    re.I),
    "L": re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*([pnuµμm]?)H(?![a-zA-Z])"),
}
_MULT = {"": 1.0, "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6,
         "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6}


def record_value(kind: str, description: str) -> float | None:
    m = _DESC_VAL[kind].search(description or "")
    if not m:
        return None
    return float(m.group(1)) * _MULT[m.group(2)]


def mpn_value_verdict(fp: dict, kind: str, code: str | None, mpn: str | None,
                      recs) -> dict | None:
    """The Value of an R, C or L against the value its maker's part number
    spells: the MPN field's, else the number in the record it is bought by.
    None when either isn't read, when the record's own description already
    judges it (lcsc_value_mismatch), or for a 0 ohm link on a C or L place."""
    rec = (recs.by_code(code) if code else None) or {}
    model = rec.get("model")
    number, where = _mpn_field(fp) or mpn, "MPN field"
    if not number:
        number, where = model, f"record of {code}"
    got, want = mpn_value.decode(number), mpn_value.stated(kind, fp["value"])
    if not got or want is None or (
            record_value(kind, rec.get("description", ""))
            and _norm(model or number) == _norm(number)) or (
            got["kind"] != kind and not got["value"]):
        return None
    ok = got["kind"] == kind and \
        abs(want - got["value"]) <= 0.02 * max(want, got["value"])
    return {**got, "number": number, "where": where, "ok": ok}


# ------------------------------------------------------------------ check

# a chip case named in a passive's Value or a Package/Case/Size field
# ("C_0.1u_0402_10V", "100nF 0603"): one of the codes engcalc reads from a
# footprint, standing apart from the digits round it
_CASE_IN_TEXT = re.compile(
    r"(?:^|[\s_,;/(\-])(01005|0201|0402|0603|0805|1206|1210|2010|2512)"
    r"(?=$|[\s_,;/)\-])")
_CASE_FIELD = re.compile(r"^(?:package|case|size|case[\s_]*size)$", re.I)


def stated_case(fp: dict) -> tuple[str | None, str]:
    """(chip case, where) a C or R names apart from its footprint: its
    Value, when the Value holds more than the code alone (a bare "1206" may
    be an ohm value), else a Package, Case or Size field."""
    val = fp["value"].strip()
    m = _CASE_IN_TEXT.search(val)
    if m and val != m.group(1):
        return m.group(1), "Value"
    for k, v in fp["props"].items():
        m = _CASE_IN_TEXT.search(str(v).strip())
        if _CASE_FIELD.match(k.strip()) and m:
            return m.group(1), f"{k.strip()} field"
    return None, ""


def _reads(package: str) -> bool:
    d = pkgname.describe(package or "")
    return bool(d["family"] or d["chip"])


def check(pcb: Path, recs: Records) -> tuple[list[dict], dict]:
    viols: list[dict] = []
    judged: list[dict] = []
    not_judged: dict[str, int] = {}
    values = 0
    limits = 0
    diels = 0

    def skip(why: str) -> None:
        not_judged[why] = not_judged.get(why, 0) + 1

    for fp in footprints(pcb):
        ref = fp["ref"]
        if ref.startswith("#") or not fp["pads"] or {
                "dnp", "board_only", "exclude_from_bom", "virtual"} & fp["attrs"]:
            continue
        code, mpn, where = part_number(fp)
        landed = None
        if ref in recs.refs:  # parts.json says what this ref buys
            code, mpn, where = recs.refs[ref][0], None, "parts.json row"
        elif recs.land:
            landed = recs.land.of(ref, fp["props"], fp["value"])
            if landed and landed["kind"] == "shared":
                # a land every maker states, no part chosen: check_fp_geometry
                # judges pitch and pads by it; here the part is looked up as before
                landed = None
        if landed and landed["kind"] == "misfit":
            # land_batch found no maker listing of the part whose package
            # these pads fit: judged here against each listing it read
            verdict, why_not, cites = misfit_verdict(landed, fp)
            if verdict == "skip":
                landed = None  # not firm: the part is looked up as before
            else:
                named = landed["key"].removeprefix("mpn:")
                judged.append({"ref": ref, "named": named,
                               "from": f"{landed['field']}; landing's listings",
                               "package": "; ".join(cites),
                               "footprint": fp["fpid"], "ok": verdict == "ok"})
                if verdict != "ok":
                    viols.append(checklib.violation(
                        SCRIPT, "error", fp["at"], fp["layer"], None, [ref],
                        f"{ref} is {named} (the part number from its "
                        f"{landed['field']}), but its footprint {fp['fpid']} "
                        f"fits none of the maker's listings of it that "
                        f"land_batch read ({landed['gate']}): "
                        f"{'; '.join(why_not)}. Fix: the footprint of the "
                        "package bought, or the part number of a listing "
                        "whose package fits these pads",
                        SCRIPT, kind="footprint_package_mismatch",
                        footprint=fp["fpid"], package="; ".join(cites),
                        part=named, part_from=f"{landed['field']}; landing",
                        reasons=why_not, listings=cites))
                continue
        if landed and not _landed_reads(landed["package"]):
            landed = None  # a package name not read: looked up as before
        if landed:
            # landing read this part's datasheet: its package, not one
            # looked up again by name, is what the footprint is held to
            code, mpn, where = None, landed["mpn"], landed["field"]
        kind = (re.match(r"[A-Z]+", ref.upper()) or [""])[0]
        cl = None
        if kind in ("C", "R"):
            cl = case_limits.judge(kind, fp["value"], fp["fpid"], fp["props"])
            if cl:
                limits += 1
                if not cl["ok"]:
                    unit = cl["unit"]
                    viols.append(checklib.violation(
                        SCRIPT, "warning", fp["at"], fp["layer"], None, [ref],
                        f"{ref} is {cl['what']} ({fp['value']!r} on "
                        f"{fp['fpid']}), but the largest "
                        f"{'capacitor' if kind == 'C' else 'rated power'} "
                        f"the makers' charts give for that case is "
                        f"{case_limits._si(cl['limit'], unit)} "
                        f"({'; '.join(cl['cites'][:3])}; "
                        f"reference/case_limits.yaml). Fix: the case the "
                        f"part's datasheet gives, or a value that fits "
                        f"{cl['case']}",
                        SCRIPT, kind="passive_case_limit", case=cl["case"],
                        value=fp["value"], stated=cl["stated"],
                        limit=cl["limit"], unit=unit))
        mv = mpn_value_verdict(fp, kind, code, mpn, recs) \
            if kind in _DESC_VAL else None
        if mv:
            values += 1
            if not mv["ok"]:
                what = {"R": "resistor", "C": "capacitor", "L": "coil"}
                viols.append(checklib.violation(
                    SCRIPT, "error", fp["at"], fp["layer"], None, [ref],
                    f"{ref}'s Value is {fp['value']!r}, but the part number in "
                    f"its {mv['where']}, {mv['number']}, is a "
                    f"{_fmt(mv['value'], mv['kind'])} {what[mv['kind']]} "
                    f"({mv['series']}: {mv['code']} in the number; "
                    f"{mv['source']}). Whoever buys by the number gets the "
                    "wrong part. Fix the number or the Value",
                    SCRIPT, kind="mpn_value_mismatch", part=mv["number"],
                    value=fp["value"], part_value=mv["value"],
                    part_kind=mv["kind"]))
        dv = dielectric_verdict(fp, code, mpn, recs) if kind == "C" else None
        if dv:
            diels += 1
            if dv["off"]:
                said = "; ".join(f"its {w} says {'/'.join(sorted(d))} "
                                 f"({t!r})" for w, d, t in dv["off"])
                viols.append(checklib.violation(
                    SCRIPT, "warning", fp["at"], fp["layer"], None, [ref],
                    f"{ref} is bought as "
                    f"{'an' if dv['bought'][0] == 'X' else 'a'} "
                    f"{dv['bought']} part (from "
                    f"{dv['from']}), but {said}"
                    + "".join(f"; its {k} field names another part, {v}, "
                              f"so one of the two codes is stale"
                              for k, v in dv["other_codes"])
                    + ". A class-2 part loses "
                    "capacitance with bias and temperature that a C0G does "
                    "not, and one class-2 code is not another's. Fix: the "
                    "part number of the dielectric the design calls for, "
                    "or the Value, parts.json and sheets.md made to name "
                    "the one bought",
                    SCRIPT, kind="dielectric_mismatch", bought=dv["bought"],
                    bought_from=dv["from"],
                    other_codes=[v for _, v in dv["other_codes"]],
                    stated=[{"where": w, "dielectric": sorted(d), "text": t}
                            for w, d, t in dv["off"]]))
        if not landed and not code and not mpn and kind in ("C", "R"):
            # a passive with no part number is judged against its case:
            # the case its Value names, and the value the case can hold
            stated, src = stated_case(fp)
            case = engcalc.package_code(fp["fpid"])
            if stated and (case or fp["pad_mount"] == "tht"):
                ok = stated == case
                judged.append({"ref": ref, "named": fp["value"], "from": src,
                               "package": stated, "footprint": fp["fpid"],
                               "ok": ok})
                if not ok:
                    viols.append(checklib.violation(
                        SCRIPT, "warning", fp["at"], fp["layer"], None,
                        [ref],
                        f"{ref}'s {src} names a {stated} chip "
                        f"({fp['value']!r}), but its footprint is "
                        f"{fp['fpid']}, "
                        + (f"a {case} pad pattern" if case else
                           "a through-hole one")
                        + ". Fix: the footprint of the case bought, or a "
                          "Value that names it",
                        SCRIPT, kind="footprint_package_mismatch",
                        footprint=fp["fpid"], package=stated,
                        part=fp["value"], part_from=src,
                        reasons=[f"case {stated} named, footprint "
                                 f"{case or 'through hole'}"]))
                continue
            if cl:
                judged.append({"ref": ref, "named": fp["value"],
                               "from": "case limits", "package": cl["case"],
                               "footprint": fp["fpid"], "ok": cl["ok"]})
                continue
        if not code and not mpn:
            skip("no part number on the footprint")
            continue
        if landed:
            rec, why = {"package": landed["package"],
                        "model": landed["mpn"], "description": "",
                        "source": landed["source"]}, ""
        elif code:
            rec, why = recs.by_code(code), "no record of the code" + (
                "" if recs.live else " (--live asks JLC)")
        else:
            rec, why = recs.by_mpn(mpn, maker_of(fp))
            if rec and rec.get("cut") and where == "Value":
                # #1211: TPS2552D is TPS2552DBVR cut short, not TI's D SOIC
                skip("the Value may be an ordering code cut short")
                continue
        pkg = rec
        if code and (not rec or not _reads(rec["package"])):
            # no record of the code, or one whose package name is not
            # read: the MPN on the part, else the record's own model, may
            # still decode from its ordering code
            for alt, src in ((_mpn_field(fp), "MPN field"),
                             ((rec or {}).get("model"), "record's model")):
                dec = decoded(alt, maker_of(fp))
                if dec and not dec.get("open"):
                    pkg, mpn = dec, alt
                    where = f"{where}; package from the {src} {alt}"
                    break
        if not rec and not pkg:
            found = part_record_of(fp, mpn or code, recs.part_recs)
            if not found:
                skip(why)
                continue
            # #1366: a part no table or JLC row knows (no LCSC field, its
            # maker not in mpn_packages.yaml) is judged by the body its own
            # part record gives, against the body its footprint is drawn for
            src, prec = found
            body, fbody = record_body(prec), footprint_body(fp["fpid"])
            verdict, why_not = ("skip", [
                "the part record gives no body that is read" if not body
                else "the footprint's name gives no body"]) \
                if not (body and fbody) else compare_body(body, fbody)
            if verdict == "skip":
                skip(why_not[0])
                continue
            named = mpn or code
            judged.append({"ref": ref, "named": named,
                           "from": f"{where}; body from {src}",
                           "package": body["text"], "footprint": fp["fpid"],
                           "ok": verdict == "ok"})
            if verdict == "ok":
                continue
            sev = "warning" if where == "Value" else verdict
            viols.append(checklib.violation(
                SCRIPT, sev, fp["at"], fp["layer"], None, [ref],
                f"{ref} is {named} (the part number from its {where}), whose "
                f"part record {src} gives its body as {body['text']!r}, but "
                f"its footprint is {fp['fpid']}: {'; '.join(why_not)}. Fix: "
                "the footprint the part's datasheet gives, or the part that "
                "fits these pads",
                SCRIPT, kind="footprint_package_mismatch",
                footprint=fp["fpid"], package=body["text"], part=named,
                part_from=f"{where}; body from {src}", reasons=why_not))
            continue
        rec = rec or pkg
        foot = pkgname.describe(fp["fpid"])
        if fp["pad_mount"]:
            foot["mount"] = fp["pad_mount"]
        if pkg.get("candidates"):
            verdict = _candidates(pkg, foot, fp["pads"])
            if verdict[0] == "skip":
                skip(verdict[1])
                continue
            judged.append({"ref": ref, "named": mpn, "from": where,
                           "package": pkg["package"],
                           "footprint": fp["fpid"],
                           "ok": verdict[0] == "ok"})
            if verdict[0] == "ok":
                continue
            viols.append(checklib.violation(
                SCRIPT, "warning", fp["at"], fp["layer"], None, [ref],
                f"{ref} is {mpn}, a part sold as {pkg['package']} "
                f"({pkg['source']}; the part number from its {where}), but "
                f"its footprint is {fp['fpid']}, which fits none of them: "
                f"{verdict[1]}. Fix: the footprint of the package bought, "
                "or put the LCSC number or maker's order code of a part "
                "that fits these pads on it",
                SCRIPT, kind="footprint_package_mismatch",
                footprint=fp["fpid"], package=pkg["package"], part=mpn,
                part_from=where, reasons=[verdict[1]]))
            continue
        part = pkg.get("desc") or pkgname.describe(pkg["package"])
        named = f"{code or mpn} ({rec['model']})" if rec.get("model") \
            and _norm(rec["model"]) != _norm(code or mpn) else (code or mpn)
        warn = where == "Value"
        # the value of a passive bought by number
        if code and kind in _DESC_VAL:
            # "2.2 uF": engcalc reads the number alone without the unit
            # and the Greek mu (U+03BC) is read as the micro sign
            want = engcalc.parse_value(re.sub(
                r"(\d)\s+(?=[pnuµmkKMGR]|[Oo]hm|Ω)", r"\1",
                fp["value"].replace("\u03bc", "\u00b5")))
            got = record_value(kind, rec.get("description", ""))
            if want and got:
                values += 1
                if abs(want - got) > 0.02 * max(want, got):
                    viols.append(checklib.violation(
                        SCRIPT, "error", fp["at"], fp["layer"], None, [ref],
                        f"{ref}'s Value is {fp['value']!r} but it is bought "
                        f"as {named}, {_fmt(got, kind)} ({rec['source']}; "
                        f"its description: {rec['description'][:80]!r}). "
                        f"Fix the number or the Value",
                        SCRIPT, kind="lcsc_value_mismatch", lcsc=code,
                        value=fp["value"], record_value=got))
        if part.get("can"):
            # #1393: an aluminium can whose ordering code names its size
            # (Panasonic FK) is judged by that can against the one its
            # footprint is drawn for, as #1366 judges a part record's body
            dia, height = part["can"]
            body = {"shape": "can", "dia": dia, "height": height,
                    "tol_dia": None, "tol_height": None,
                    "text": pkg["package"]}
            fbody = footprint_body(fp["fpid"])
            verdict, why_not = ("skip", [
                "the footprint's name gives no can size"]) \
                if not fbody or fbody["shape"] != "can" \
                else compare_body(body, fbody)
            if verdict == "skip":
                skip(why_not[0])
                continue
            judged.append({"ref": ref, "named": code or mpn, "from": where,
                           "package": pkg["package"],
                           "footprint": fp["fpid"], "ok": verdict == "ok"})
            if verdict == "ok":
                continue
            viols.append(checklib.violation(
                SCRIPT, "warning" if warn else verdict, fp["at"],
                fp["layer"], None, [ref],
                f"{ref} is {named}, a {pkg['package']} part "
                f"({pkg['source']}; the part number from its {where}), but "
                f"its footprint is {fp['fpid']}: {'; '.join(why_not)}. Fix: "
                "the footprint the part's datasheet gives, or the part that "
                "fits these pads",
                SCRIPT, kind="footprint_package_mismatch",
                footprint=fp["fpid"], package=pkg["package"],
                part=code or mpn, part_from=where, reasons=why_not))
            continue
        if not (part["mount"] or part["family"]):
            skip("the part's package name is not read")
            continue
        if not (foot["mount"] or foot["family"]):
            skip("the footprint's name is not read")
            continue
        if not (part["family"] or part["chip"]) \
                and not (foot["family"] or foot["chip"]):
            # a mount alone, from an SMD or PLUGIN word in a connector's
            # name, is too weak a reading to fail a part on
            skip("the package names give only a mount")
            continue
        if warn and code is None and rec.get("rows", 2) < 2 \
                and part["mount"] and foot["mount"] \
                and part["mount"] != foot["mount"]:
            # a Value such as BAT85 names a part sold in more than one
            # body; one JLC row in SMD says nothing of a THT footprint
            skip("the Value names a part JLC has once, in another mount")
            continue
        same = not pkg.get("decoded") and \
            _norm(pkg["package"]) == _norm(fp["fpid"].split(":")[-1])
        why_not = [] if same else pkgname.compare(part, foot, fp["pads"])
        judged.append({"ref": ref, "named": code or mpn, "from": where,
                       "package": pkg["package"], "footprint": fp["fpid"],
                       "ok": not why_not})
        if not why_not:
            continue
        viols.append(checklib.violation(
            SCRIPT, "warning" if warn else "error", fp["at"], fp["layer"],
            None, [ref],
            f"{ref} is {named}, a {pkg['package']} part ({pkg['source']}; "
            f"the part number from its {where}), but its footprint is "
            f"{fp['fpid']}: {'; '.join(why_not)}"
            + (". The Value names that part; if a variant is meant, put its "
               "LCSC number or MPN on the part" if warn else "")
            + ". Fix: the footprint the part's datasheet gives, or the part "
              "that fits these pads",
            SCRIPT, kind="footprint_package_mismatch", footprint=fp["fpid"],
            package=pkg["package"], part=code or mpn, part_from=where,
            reasons=why_not))
    nothing = None if viols or judged else (
        "no part whose footprint and package could both be read"
        + (f" (most: {max(not_judged, key=not_judged.get)})"
           if not_judged else ": no footprint with pads"))
    return viols, {"judged": len(judged), "not_judged": not_judged,
                   "nothing_to_judge": nothing,
                   "values_judged": values, "case_limits_judged": limits,
                   "dielectrics_judged": diels,
                   "parts": judged,
                   "lookup_errors": recs.errors[:20]}


def _fmt(v: float, kind: str) -> str:
    unit = {"C": "F", "R": "ohm", "L": "H"}[kind]
    for m, p in ((1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "u"),
                 (1e-9, "n"), (1e-12, "p")):
        if v >= m * 0.999:
            return f"{v / m:g} {p}{unit}"
    return f"{v:g} {unit}"


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--parts", help="parts.json (default: found beside the "
                    "board)")
    ap.add_argument("--sheets", help="architecture/sheets.md whose rows "
                    "name a capacitor's dielectric (default: found beside "
                    "or above the board)")
    ap.add_argument("--live", action="store_true",
                    help="ask JLC for codes and MPNs the files don't give")
    ap.add_argument("--cache", default=str(CACHE),
                    help="where --live answers are kept ('' for none)")
    ap.add_argument("--land", help="a land_batch output dir (report.json "
                    "and ext/): a part it landed is held to the package it "
                    "read, and one it refused because no maker listing's "
                    "package fits the pads is a finding")
    ap.add_argument("--out", help="write the JSON report here")
    args = ap.parse_args(argv)
    pcb = Path(args.pcb)
    if not pcb.is_file():
        raise checklib.CheckError(f"board not found: {pcb}")
    parts = Path(args.parts) if args.parts else find_parts_json(pcb)
    if parts and parts.is_dir():
        parts = parts / "parts.json"
    codes, refs = parts_json_records(parts)
    recs = Records(codes, lcsc_packages.load(), args.live,
                   Path(args.cache) if args.cache else None, refs=refs,
                   part_recs=part_records(parts),
                   land=landing.Landing(args.land) if args.land else None,
                   sheets=sheet_dielectrics(Path(args.sheets) if args.sheets
                                            else find_sheets_md(pcb)))
    viols, facts = check(pcb, recs)
    return checklib.report(SCRIPT, pcb, viols, **facts), args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

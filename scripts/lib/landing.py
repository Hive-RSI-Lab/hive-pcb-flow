"""landing.py - what land_batch.py found for a board's part, for the checks
that judge its footprint (check_fp_package, check_fp_geometry).

land_batch keys each IC by its LCSC code, else its MPN field, else its Value
read as a part number (abs_max_batch.part_key), reads the land pattern from
the datasheet of the one listing it lands on, and writes ext/<stem>.json
(a kept part) and a line per part in report.json. A check that finds the
part by the same key judges the footprint against the package landing read,
not one it looks up again by name (a Value JLC lists in two packages, or
not at all, was "not judged" while landing had read it).

`Landing(dir).of(ref, props, value)` gives, for a footprint:
  {"kind": "kept", "package", "pad_count", "mpn", "lcsc", "key", "field",
   "source"} - a part landing kept (its ext record's land pattern);
  {"kind": "misfit", "gate", "why", "listings", "key", "field"} - a part
   landing refused because no maker listing's package fits its pads
   (other:suffix_footprint_misfit, other:package_footprint_misfit), with
   the listings it judged (land_batch writes them);
  {"kind": "shared", "package", "pitch", "pad_count", "mpn", "source",
   "key", "field"} - a part landing refused as sold by several makers
   (multi_maker) whose listings all state one pitch and pin count
   (land_batch.shared_land): no maker chosen, the land only;
  None - landing has nothing for it, or refused it for another reason.
"field" is where the key came from ("LCSC field", "MPN field", "Value").

`Landing(dir).discrete(props, value)` gives, for a transistor, diode or
LED footprint land_batch landed by package (report.json `discrete`,
status landed_discrete): {"kind": "discrete", "key", "field", "package",
"mpn", "land" (discrete_lands.land: pad_count, pitch_mm, tab, lead, lamp,
source), "source"}, else None. `.of()` never returns it: check_fp_package
judges a discrete's package name as before, check_fp_geometry its land.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE.parent):  # lib/ (engcalc) and scripts/ (check_ratings)
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

MISFIT_GATES = ("other:suffix_footprint_misfit", "other:package_footprint_misfit")

# a type word, a comma, then the part number: "LDO, AP2112K-3.3",
# "Op Amp, MCP6002-I/SN". The type word has no digit, so "100nF, 50V" and
# "3.3V, 500mA" are not read
_TYPED = re.compile(r"^[A-Za-z][A-Za-z /+&-]{0,24}?\s*,\s*(\S+)$")
_PARTNO = re.compile(r"^(?=.*[A-Z])(?=(?:.*\d){2})[A-Z0-9][A-Z0-9\-./+#]{4,}$")
_CODE = re.compile(r"^C\d{3,9}$")


def typed_value(value: str) -> str:
    """The part number after a type word and a comma in a Value
    ("LDO, AP2112K-3.3" -> "AP2112K-3.3"), else ''. The number must read
    as a part number (a letter, two digits, five characters) and not as a
    component value."""
    m = _TYPED.match((value or "").strip())
    if not m:
        return ""
    pn = m.group(1).rstrip(",;")
    if not _PARTNO.match(pn.upper()):
        return ""
    import engcalc
    return pn if engcalc.parse_value(pn) is None else ""


def ext_name(key: str) -> str:
    """The ext record's stem for a key (abs_max_batch.ext_name)."""
    if not key.startswith("mpn:"):
        return key
    return re.sub(r"[^A-Za-z0-9._-]", "-", key[4:])


def keys_of(props: dict, value: str) -> list[tuple[str, str]]:
    """[(key, field)] landing may have keyed the footprint by, in the order
    part_key tries them: an LCSC or JLC code, the MPN field, the Value read
    as a part number, the part number after a type word in the Value."""
    import check_ratings
    out: list[tuple[str, str]] = []
    for k, v in props.items():
        if re.search(r"lcsc|jlc", k, re.I) and _CODE.match((v or "").strip().upper()):
            out.append((v.strip().upper(), "LCSC field"))
            break
    mpn = next((props[k].strip() for k in check_ratings.MPN_PROPS
                if (props.get(k) or "").strip() not in ("", "~", "-")), "")
    if mpn:
        out.append((f"mpn:{mpn}", "MPN field"))
    v = check_ratings.value_mpn({"value": value})
    if v:
        out.append((f"mpn:{v}", "Value"))
    t = typed_value(value)
    if t:
        out.append((f"mpn:{t}", "Value"))
    return out


class Landing:
    """A land_batch output dir (the one holding report.json and ext/, or
    ext/ itself)."""

    def __init__(self, path: Path | str):
        d = Path(path)
        if d.name == "ext" and not (d / "ext").is_dir():
            d = d.parent
        self.dir = d
        self.parts: dict[str, dict] = {}
        self.discretes: dict[str, dict] = {}
        rep = d / "report.json"
        if rep.is_file():
            try:
                data = json.loads(rep.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            for p in data.get("parts") or [] if isinstance(data, dict) else []:
                if isinstance(p, dict) and p.get("key"):
                    self.parts[p["key"].upper()] = p
            for p in data.get("discrete") or [] if isinstance(data, dict) else []:
                if (isinstance(p, dict) and p.get("key")
                        and p.get("status") == "landed_discrete"
                        and isinstance(p.get("discrete_land"), dict)):
                    self.discretes[p["key"].upper()] = p
        self.ext: dict[str, tuple[str, dict]] = {}
        for f in sorted((d / "ext").glob("*.json")) if (d / "ext").is_dir() else []:
            try:
                rec = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(rec, dict):
                self.ext[f.stem.upper()] = (f.name, rec)

    def __bool__(self) -> bool:
        return bool(self.parts or self.ext or self.discretes)

    def discrete(self, props: dict, value: str) -> dict | None:
        for key, field in keys_of(props, value):
            p = self.discretes.get(key.upper())
            if p is not None:
                return {"kind": "discrete", "key": key, "field": field,
                        "package": p.get("package") or "",
                        "mpn": p.get("mpn") or key.removeprefix("mpn:"),
                        "land": p["discrete_land"],
                        "source": "landing: report.json discrete, "
                                  f"{p.get('package')} from the listing of "
                                  f"{key.removeprefix('mpn:')}"}
        return None

    def of(self, ref: str, props: dict, value: str) -> dict | None:
        for key, field in keys_of(props, value):
            got = (self._kept(key, field) or self._misfit(key, field)
                   or self._shared(key, field))
            if got:
                return got
        return None

    def _kept(self, key: str, field: str) -> dict | None:
        p = self.parts.get(key.upper())
        if p is not None and p.get("status") != "kept":
            return None
        hit = self.ext.get(ext_name(key).upper())
        if hit is None:
            return None
        name, rec = hit
        lp = rec.get("land_pattern") or {}
        pkg = lp.get("package") or rec.get("package")
        if not pkg:
            return None
        pdf = str(rec.get("source_pdf") or "").split(";")[0].strip()
        return {"kind": "kept", "key": key, "field": field, "package": pkg,
                "pad_count": lp.get("pad_count"), "mpn": rec.get("mpn") or key,
                "lcsc": rec.get("lcsc"),
                "source": f"landing: ext/{name}"
                          + (f", from the {pdf}" if pdf else "")}

    def _misfit(self, key: str, field: str) -> dict | None:
        p = self.parts.get(key.upper())
        if p is None or p.get("gate") not in MISFIT_GATES:
            return None
        return {"kind": "misfit", "key": key, "field": field,
                "gate": p["gate"], "why": p.get("why") or "",
                "listings": p.get("listings") or []}

    def _shared(self, key: str, field: str) -> dict | None:
        p = self.parts.get(key.upper())
        sl = (p or {}).get("shared_land")
        if not isinstance(sl, dict) or p.get("status") == "kept":
            return None
        if not sl.get("pitch") or not isinstance(sl.get("pad_count"), int):
            return None
        makers = sl.get("makers") or []
        n = len(sl.get("listings") or [])
        return {"kind": "shared", "key": key, "field": field,
                "package": sl.get("package") or "", "pitch": sl["pitch"],
                "pad_count": sl["pad_count"], "mpn": key.removeprefix("mpn:"),
                "source": f"landing: report.json, the land all {n} listings of "
                          f"{len(makers)} makers ({', '.join(makers)}) state, "
                          "no maker chosen"}

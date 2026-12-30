"""part_records.py - find a part's datasheet record in the workspace's parts
folder, by LCSC number or by the maker's part number.

A record is <parts>/<LCSC>.json (datasheet_extract.py). A part bought
elsewhere has no LCSC number, and its record is filed under its MPN: a check
that opens only <LCSC>.json then judges nothing on a board whose parts carry
makers' numbers. The names tried, in order:

  the footprint's LCSC number, the parts.json line's LCSC number,
  the footprint's MPN field, the parts.json line's MPN,
  the footprint's Value when it reads as a part number

each MPN under every file name check_ratings.record_stems gives it.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import checklib

_SCRIPTS = Path(__file__).resolve().parents[1]      # check_ratings
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

LCSC_PROPS = ("LCSC", "LCSC Part")
# field names, lower case with spaces and punctuation out
_MPN_FIELDS = ("mpn", "manufacturerpartnumber", "partnumber", "pn")


def props_mpn(props: dict) -> str:
    """The MPN field of a footprint, however its name is written."""
    flat = {}
    for k, v in props.items():
        flat.setdefault(re.sub(r"[^a-z]", "", str(k).lower()), str(v or "").strip())
    return next((flat[k] for k in _MPN_FIELDS if flat.get(k)), "")


def bom_lines(parts: Path | None) -> dict[str, dict]:
    """{ref: its line in <parts>/parts.json}; {} with no such file."""
    f = parts / "parts.json" if parts is not None else None
    if f is None or not f.is_file():
        return {}
    doc = checklib.load_json(f, "parts.json")
    rows = doc.get("parts") if isinstance(doc, dict) else doc
    out: dict[str, dict] = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        refs = row.get("refs") or row.get("refdes") or row.get("ref") or []
        for r in [refs] if isinstance(refs, str) else refs:
            out.setdefault(str(r), row)
    return out


def record_file(parts: Path | None, props: dict,
                line: dict | None = None) -> Path | None:
    """The record of the part whose footprint has these fields (`Value`
    among them) and this parts.json line, or None."""
    if parts is None:
        return None
    from check_ratings import record_stems, value_mpn  # noqa: PLC0415
    line = line or {}
    names = [next((str(props[k]).strip().upper() for k in LCSC_PROPS
                   if str(props.get(k) or "").strip()), ""),
             str(line.get("lcsc") or "").strip().upper()]
    for mpn in (props_mpn(props), str(line.get("mpn") or "").strip(),
                value_mpn({"value": props.get("Value")})):
        names += record_stems(mpn)
    for n in dict.fromkeys(names):
        if n and not re.search(r"[/\\]|^\.", n) and n != "parts" \
                and (f := parts / f"{n}.json").is_file():
            return f
    return None

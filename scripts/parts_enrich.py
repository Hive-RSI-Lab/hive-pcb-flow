#!/usr/bin/env python
"""parts_enrich.py - fill parts.json `attributes` from each part's LCSC listing.

sim_board, check_ratings and mlcc_dcbias judge a part by its parts.json
`attributes` (a resistor's Power(Watts), a cap's Voltage Rated and
dielectric, a FET's Vgs/Vgs(th)/RDS(on), an LED's Vf, a current-sense amp's
common-mode range). Nothing else in the pipeline fills them, so without this
step every resistor is judged at its package default and every cap's rating
is a known unknown (#467).

For every parts.json row with an `lcsc` code this asks JLC's parts search
(lib/partslib.py, the endpoint parts_search uses) for that exact code and
merges the listing's attributes into the row: an attribute the row already
names is kept as it is (a hand-set or generator value wins), a missing one is
added. An empty `description` or `datasheet` is filled the same way. Listings
are cached per code under ~/.cache/hwde/lcsc_listing (HWDE_LCSC_CACHE), so a
rerun is offline; --refresh asks again. After two failed searches in a row the
codes left are read from the cache alone.

A board from outside comes with no parts.json. `--pcb B --parts DIR` makes one
in DIR out of the part codes on B's footprints (partnum_backfill.parts_rows): a
row for each code JLC lists attributes for, with the listing's MPN where the
board gives none. A code it does not know, or lists bare, gets no row, and
neither does a part named only by its MPN. It is written afresh each time, and
a parts.json from anywhere else is never replaced.
intake.py runs it on the boards it imports, into <ws>/parts/listings, where
check_ratings looks when there is no parts/parts.json. It is not put there
because that file is the list a board is ordered from: the dfm gate then wants
a code on every placed part.

CLI:
  parts_enrich.py --workspace boards/<b>       # parts/parts.json in place
  parts_enrich.py --parts parts/ [--pcb B.kicad_pcb] [--dry-run] [--refresh]
                  [--out report.json]
Exit 0 every coded row has its listing / 1 a code JLC does not know (the
row is left as it was) / 2 error (no parts.json, endpoint unreachable with
rows still to fetch: what was fetched before that is written).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import checklib  # noqa: E402
import partslib  # noqa: E402

SCRIPT = "parts_enrich"
# in a parts.json made by --pcb, and in no other
MADE_FROM = "made_from_board"


def cache_dir() -> Path:
    return Path(os.environ.get("HWDE_LCSC_CACHE")
                or Path.home() / ".cache" / "hwde" / "lcsc_listing")


def listing(lcsc: str, cache: Path, refresh: bool = False) -> dict | None:
    """The normalized JLC row for exactly this code (cached), or None when
    JLC's search knows no such code. Raises partslib.PartsError when the
    endpoint can't be reached, or refuses, and nothing is cached."""
    f = cache / f"{lcsc}.json"
    if f.is_file() and not refresh:
        got = json.loads(f.read_text(encoding="utf-8"))
        return got or None
    try:
        # strict: a refused search (too many requests) must not be cached as
        # "no such code"
        rows, _ = partslib.live_search(lcsc, page_size=10, strict=True)
    except partslib.PartsError:
        raise
    except Exception as exc:                               # noqa: BLE001
        raise partslib.PartsError("JLC parts search unreachable: "
                                  f"{type(exc).__name__}: {exc}") from exc
    hit = next((partslib.normalize(r) for r in rows
                if str(r.get("lcsc", "")).upper() == lcsc.upper()), None)
    if hit is None and not rows and not partslib.endpoint_reachable():
        raise partslib.PartsError("JLC parts search unreachable")
    cache.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(hit or {}, ensure_ascii=False), encoding="utf-8")
    return hit


def merge(row: dict, hit: dict) -> list[str]:
    """Merge a listing into a parts.json row in place; the names added."""
    have = {str(a.get("name", "")) for a in row.get("attributes") or []}
    new = [a for a in hit.get("attributes") or []
           if a.get("name") and a["name"] not in have]
    if new:
        row["attributes"] = list(row.get("attributes") or []) + new
    added = [a["name"] for a in new]
    for k in ("description", "datasheet"):
        if not row.get(k) and hit.get(k):
            row[k] = hit[k]
            added.append(k)
    return added


def _indent(text: str) -> int:
    lines = text.splitlines()
    if len(lines) > 1:
        n = len(lines[1]) - len(lines[1].lstrip(" "))
        if n:
            return n
    return 2


def from_board(pcb: Path, pj: Path) -> dict:
    """The parts list of a board that came without one, by the part numbers
    its own footprints name; no attributes yet. Raises when pj holds a list
    --pcb did not make."""
    import partnum_backfill  # noqa: PLC0415  (loads shapely)
    if not pcb.is_file():
        raise checklib.CheckError(f"no such board: {pcb}")
    if pj.is_file() and MADE_FROM not in json.loads(
            pj.read_text(encoding="utf-8")):
        raise checklib.CheckError(
            f"{pj} was not made from a board, so --pcb does not replace it: "
            "run without --pcb to fill it in place")
    return {MADE_FROM: pcb.name, "parts": partnum_backfill.parts_rows(
        pcb.read_text(encoding="utf-8", errors="replace"))}


def run(a) -> dict:
    pdir = Path(a.parts) if a.parts else (Path(a.workspace) / "parts"
                                          if a.workspace else None)
    pj = pdir / "parts.json" if pdir else None
    pcb = Path(a.pcb) if a.pcb else None
    if pj is None or not (pcb or pj.is_file()):
        raise checklib.CheckError("give --workspace or --parts holding "
                                  "parts.json, or --pcb to make one there")
    text = "" if pcb else pj.read_text(encoding="utf-8")
    doc = from_board(pcb, pj) if pcb else json.loads(text)
    cache = cache_dir()
    rows, vios, unreachable = [], [], []
    failed = 0                       # searches in a row that failed
    for p in doc.get("parts") or []:
        code = str(p.get("lcsc") or "").strip()
        refs = list(p.get("refdes") or [])
        if not code:
            continue
        try:
            asks = a.refresh or not (cache / f"{code}.json").is_file()
            if asks and failed > 1:
                raise partslib.PartsError("not asked: the search had stopped "
                                          "answering")
            hit = listing(code, cache, a.refresh)
            failed = 0 if asks else failed
        except partslib.PartsError as exc:
            failed += 1
            unreachable.append(code)
            rows.append({"lcsc": code, "refdes": refs, "status": "error",
                         "why": str(exc)})
            continue
        if hit is None:
            rows.append({"lcsc": code, "refdes": refs, "status": "unknown"})
            vios.append(checklib.violation(
                SCRIPT, "warning", None, None, None, refs,
                f"{code} ({p.get('mpn') or '?'}) not found in JLC's parts "
                "search: its attributes stay as they are", SCRIPT,
                kind="lcsc_unknown"))
            continue
        added = merge(p, hit)
        if pcb and hit.get("mpn"):
            p.setdefault("mpn", hit["mpn"])
        rows.append({"lcsc": code, "refdes": refs, "status":
                     "filled" if added else "unchanged", "added": added})
    changed = any(r["status"] == "filled" for r in rows)
    if pcb:
        # a row with no attributes reads as one nobody filled, an error
        # (check_ratings rating_no_attributes); no row reads as not rated
        doc["parts"] = [p for p in doc["parts"] if p.get("attributes")]
        changed = bool(doc["parts"]) or pj.is_file()
    if changed and not a.dry_run:
        pj.parent.mkdir(parents=True, exist_ok=True)
        pj.write_text(json.dumps(doc, indent=_indent(text),
                                 ensure_ascii=False) + "\n", encoding="utf-8")
    if unreachable:
        first = next(r["why"] for r in rows if r["status"] == "error")
        raise checklib.CheckError(
            f"{first}; {len(unreachable)} of {len(rows)} codes not cached: "
            f"{', '.join(unreachable[:8])}"
            + (", ..." if len(unreachable) > 8 else ""))
    return checklib.report(
        SCRIPT, pj, vios, written=bool(changed and not a.dry_run),
        filled=sum(r["status"] == "filled" for r in rows),
        unchanged=sum(r["status"] == "unchanged" for r in rows),
        rows=rows)


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--workspace")
    ap.add_argument("--parts", help="parts dir holding parts.json")
    ap.add_argument("--pcb", help="make the parts.json in --parts from the "
                                  "part codes on this board's footprints")
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would be added; write nothing")
    ap.add_argument("--refresh", action="store_true",
                    help="ask JLC again even for cached codes")
    ap.add_argument("--out")
    return ap


def main(argv: list[str] | None = None) -> int:
    checklib.utf8_stdout()
    a = parser().parse_args(argv)
    return checklib.cli_wrap(SCRIPT, lambda: (run(a), a.out))


if __name__ == "__main__":
    sys.exit(main())

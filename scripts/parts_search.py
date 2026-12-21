#!/usr/bin/env python
"""parts_search.py - LCSC/JLCPCB parametric part search (SPEC.md P3, 6.1).

Returns a ranked JSON candidate list (Basic-first, then stock, then price) for a
keyword query, with parametric filters. Primary source is the anonymous JLCPCB
parts search (no credential); a cached jlcparts SQLite DB is an offline fallback
(--db); web search is the agent's last resort (signalled by exit 2 when the live
endpoint is unreachable and no --db is given).

A live row's `stock` is what JLC can still sell for assembly (0 when it marks
the part `not_for_sale`); `stock_listed` is JLC's raw count, which includes
units open orders claim. LCSC's page shows a different warehouse.

Contract (SPEC section 6): argparse, JSON to stdout or --out, exit 0/1/2.
  0 = query ran (results present OR a genuine no-match against a reachable API)
  2 = error (endpoint unreachable with no usable cache, bad db, internal error)
(There is no exit-1 "violations" notion for a search.)

A part known only by what it is (an RCA jack, a TOSLINK receiver, a 48 V
USB-C receptacle) goes through --kind: JLC's keyword search matches part
numbers, so those words find nothing; a kind (reference/part_kinds.yaml) names
the JLC category it sits in and how to pick it out there, and the search
browses that category, in stock only, instead. --category NAME browses any
JLC category the same way; --attr / --attr-min filter it by attribute.

Several searches go in one call with --batch: one search per line, each line
the options of a single search, run a few at a time (about four times as fast
as a shell loop). Options beside --batch apply to every line that
does not set them itself. The payload's
`searches` holds one payload per line, in order; a line whose search failed
has status "error" and the call exits 2, the other lines still answered.
--brief cuts each result row to one line of text; with --out the whole rows go
to the file and the brief ones to stdout.

Examples:
  parts_search.py --kind rca-jack
  parts_search.py --kind usb-c-48v --limit 5
  parts_search.py --kind banana-socket --query red
  parts_search.py --category "USB Connectors" --attr "Connector Type=Type-C" --attr-min "Current Rating-Power=5"
  parts_search.py --list-kinds
  parts_search.py --query "STM32F103C8T6"
  parts_search.py --query "100nF 0603 X7R" --basic-only --min-stock 5000 --limit 5
  parts_search.py --query "10k 0603" --filters package=0603 type=basic --db cache.sqlite3
  parts_search.py --batch - --min-stock 500 --limit 5 --brief --out rows.json <<'Q'
  --query "LDO 3.3V 1A" --package SOT-223
  --kind usb-c-receptacle
  --pick basic-passive --query "5.1k 1% 0402" --qty 10
  Q
"""
from __future__ import annotations

import argparse
import copy
import math
import random
import re
import shlex
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import partslib  # noqa: E402

KINDS_FILE = Path(__file__).resolve().parent.parent / "reference" / "part_kinds.yaml"
# The endpoint serves up to 1000 rows a page, but a page's time grows with its
# rows (a 1000-row page of a big category took 13-15 s, a 100-row one 1.7 s),
# so a browse asks for small pages, many at once: an 8000-row browse of
# "ESD and Surge Protection (TVS/ESD)" went from about 45 s to about 10 s, the
# same rows in the same order.
_BROWSE_PAGE = 250
_BROWSE_WORKERS = 16  # pages fetched at once after page 1
_BATCH_WORKERS = 4  # --batch searches run at once
_RETRY_S = 1.0  # wait before asking again after a failed request (--batch, browse)

_FILTER_KEYS = {"package", "type", "min_stock", "max_price", "brand", "contains"}

# JLC placeholder rows: generic ~$0.04 "JLCPCB Assembly" entries with no real
# brand/datasheet that masquerade as in-stock hits (S14 finding). Both
# conditions required, so a real-brand row with a missing datasheet URL
# survives (e.g. the Tokmas LM5069 row in the lumina-strobe sweep).
_PLACEHOLDER_BRANDS = {"", "jlcpcb", "jlcpcb assembly"}

_VAL_SUFFIX = re.compile(r"^(\d+(?:\.\d+)?)([kKmMrR])$")
_VAL_INFIX = re.compile(r"^(\d+)([kKmMrR])(\d+)$")
_UNIT_WORD = {"k": "kohm", "m": "Mohm", "r": "ohm"}

_EMPTY_HINT = ("zero rows for value tokens like 10K is a known JLC search "
               "quirk, not proof of a stock-out - retry with an exact MPN or "
               "a spelled-out value")


def _normalize_value_query(query: str) -> str | None:
    """Spell out resistor-style value tokens (10K -> '10 kohm', 4R7 ->
    '4.7 ohm'); None when nothing matched. The JLC search silently returns
    zero rows for the shorthand forms (LEARNINGS 2026-07-28 [parts])."""
    out, changed = [], False
    for tok in query.split():
        m = _VAL_SUFFIX.match(tok)
        if m:
            out.append(f"{m.group(1)} {_UNIT_WORD[m.group(2).lower()]}")
            changed = True
            continue
        m = _VAL_INFIX.match(tok)
        if m:
            out.append(f"{m.group(1)}.{m.group(3)} {_UNIT_WORD[m.group(2).lower()]}")
            changed = True
            continue
        out.append(tok)
    return " ".join(out) if changed else None


def _split_placeholders(parts: list[dict]) -> tuple[list[dict], int]:
    keep, dropped = [], 0
    for p in parts:
        if p["brand"].strip().lower() in _PLACEHOLDER_BRANDS and not p["datasheet"]:
            dropped += 1
        else:
            keep.append(p)
    return keep, dropped


_PICK_PACKAGES = {"0402", "0603", "0805"}


# A passive's value: number, SI prefix, unit (4.7 ohm, 4.7kΩ, 100nF, 2.2 uH).
# The prefix is case-sensitive so mohm/mΩ (milli) and Mohm/MΩ (mega) differ.
_PASSIVE_VAL = re.compile(
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*([pnuµμmkKMG]?)\s*([oO][hH][mM][sS]?|\u2126|\u03a9|F|H)"
    r"(?![A-Za-z])")
_PREFIX = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3,
           "": 1.0, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}
_VALUE_ATTRS = {"ohm": "resistance", "F": "capacitance", "H": "inductance"}


def _passive_values(text: str) -> list[tuple[float, str]]:
    """Every (value, unit) a text states: '4.7Ω ±1% 0603' -> [(4.7, 'ohm')]."""
    out = []
    for num, pre, unit in _PASSIVE_VAL.findall(text):
        u = unit if unit in ("F", "H") else "ohm"
        out.append((float(num) * _PREFIX[pre], u))
    return out


def _query_value(query: str) -> tuple[float, str] | None:
    """The one value a passive query asks for (shorthand 4R7/10K spelled out
    first); None when it names none, or several."""
    vals = set(_passive_values(_normalize_value_query(query) or query))
    return vals.pop() if len(vals) == 1 else None


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(abs(a), abs(b))


def _has_value(p: dict, want: tuple[float, str]) -> bool:
    """The row is of the wanted value: its value attribute when it has one,
    else its description. JLC's keyword search is fuzzy, so '4.7 ohm' also
    returns 47 Ω rows (issue #384)."""
    num, unit = want
    attr = [a for a in p.get("attributes") or []
            if str(a.get("name", "")).lower() == _VALUE_ATTRS[unit]]
    texts = [str(a.get("value", "")) for a in attr] or [p.get("description", "")]
    return any(u == unit and _same(v, num)
               for t in texts for v, u in _passive_values(t))


def _pick_basic_passive(parts: list[dict], qty: int,
                        want: tuple[float, str] | None = None) -> dict | None:
    """part-sourcer rules 1-2, deterministically: JLC Basic (no feeder fee),
    standard package, stock >= 5x build qty, of the value asked for; cheapest
    conforming row wins."""
    conforming = [p for p in parts
                  if p["basic"] and p["package"] in _PICK_PACKAGES
                  and p["stock"] >= 5 * qty
                  and (want is None or _has_value(p, want))]
    conforming.sort(key=lambda p: (p["price"] is None,
                                   p["price"] if p["price"] is not None else 0.0,
                                   -p["stock"]))
    return conforming[0] if conforming else None


def _parse_filters(pairs: list[str]) -> dict:
    """`--filters package=0603 type=basic` -> dict, validated against known keys."""
    out: dict = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise partslib.PartsError(f"bad --filters item '{pair}' (want key=value)")
        key, val = pair.split("=", 1)
        key = key.strip()
        if key not in _FILTER_KEYS:
            raise partslib.PartsError(
                f"unknown filter '{key}'; known: {sorted(_FILTER_KEYS)}")
        out[key] = val.strip()
    return out


def _merge_filter_args(args, extra: dict) -> dict:
    """Combine explicit flags with --filters items (flags win when both set)."""
    f = dict(extra)
    if args.package is not None:
        f["package"] = args.package
    if args.basic_only:
        f["type"] = "basic"
    if args.min_stock is not None:
        f["min_stock"] = str(args.min_stock)
    if args.max_price is not None:
        f["max_price"] = str(args.max_price)
    if args.brand is not None:
        f["brand"] = args.brand
    if args.contains is not None:
        f["contains"] = args.contains
    return f


def load_kinds(path: Path = KINDS_FILE) -> dict:
    try:
        kinds = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise partslib.PartsError(f"cannot read part kinds {path}: {exc}") from exc
    return kinds


def resolve_kind(name: str, kinds: dict) -> tuple[str, dict]:
    """A kind name or alias -> (kind, its spec)."""
    want = name.strip().lower().replace(" ", "-").replace("_", "-")
    for kind, spec in kinds.items():
        if want == kind or want in [a.lower() for a in spec.get("aliases") or []]:
            return kind, spec
    raise partslib.PartsError(
        f"unknown kind '{name}'; known: {sorted(kinds)} (aliases in "
        f"{KINDS_FILE.name}). For anything else browse its JLC category with "
        "--category NAME, or add a kind to the file.")


def _attr_args(items: list[str], numeric: bool) -> dict:
    """['Name=v1|v2'] -> {'Name': ['v1', 'v2']}; numeric: {'Name': float}."""
    out: dict = {}
    for item in items or []:
        name, sep, val = item.partition("=")
        if not sep or not name.strip() or not val.strip():
            raise partslib.PartsError(f"bad attribute filter '{item}' (want Name=value)")
        if numeric:
            try:
                out[name.strip()] = float(val)
            except ValueError as exc:
                raise partslib.PartsError(
                    f"bad --attr-min '{item}': want a plain number in the "
                    "attribute's base unit (48 for 48V, 0.5 for 500mA)") from exc
        else:
            out[name.strip()] = [v.strip() for v in val.split("|") if v.strip()]
    return out


def _attr_text(p: dict) -> str:
    return " ".join([p["mpn"], p["description"]] +
                    [str(a.get("value", "")) for a in p["attributes"]])


def _source_match(p: dict, src: dict, mins: dict, words: list[str]) -> bool:
    if src.get("mpn") and not re.match(src["mpn"], p["mpn"], re.I):
        return False
    text = _attr_text(p)
    if src.get("text") and not re.search(src["text"], text, re.I):
        return False
    if src.get("not_text") and re.search(src["not_text"], text, re.I):
        return False
    for name, lo in mins.items():
        v = partslib.attr_max(p, name)
        if v is None or v < float(lo):
            return False
    low = text.lower()
    return all(w in low for w in words)


def browse(sources: list[dict], *, words: list[str], attrs: dict, mins: dict,
           in_stock: bool, part_type: str | None, max_rows: int
           ) -> tuple[list[dict], list[dict]]:
    """Browse each source's JLC category and keep what matches it ->
    (normalized parts, one summary per source). Network errors propagate."""
    parts: list[dict] = []
    seen: set[str] = set()
    summary = []
    retry_on = (OSError, ValueError, partslib.PartsError,
                partslib.require_httpx().HTTPError)
    for src in sources:
        server = {**(src.get("attrs") or {}), **attrs}
        smins = {**(src.get("min") or {}), **mins}
        def page_rows(page: int, cat: str = src["category"], server=server
                      ) -> tuple[list[dict], int]:
            # Many pages at once (and other runs beside this one) can be
            # refused while the site still answers: ask a page once more
            # before the browse fails, each page after its own short wait so
            # the refused ones don't all come back at the same moment.
            for last in (False, True):
                try:
                    return partslib.category_search(
                        cat, attrs=server, in_stock=in_stock,
                        part_type=part_type, page=page, page_size=_BROWSE_PAGE)
                except retry_on:
                    if last:
                        raise
                    time.sleep(_RETRY_S * (1 + random.random()))
            raise AssertionError("unreachable")

        fetched, total = 0, 0
        pages: list[list[dict]] = []
        if max_rows > 0:
            first, total = page_rows(1)
            pages.append(first)
            # Page 1 gives the total; the rest go out together (a serial
            # 8-page browse was ~40 s of a P3 part-sourcer's wall time).
            last = min(math.ceil(total / _BROWSE_PAGE),
                       math.ceil(max_rows / _BROWSE_PAGE))
            if first and last > 1:
                pool = ThreadPoolExecutor(max_workers=_BROWSE_WORKERS)
                try:
                    pages += [r for r, _ in pool.map(page_rows, range(2, last + 1))]
                finally:
                    # A page that failed twice fails the browse: drop the
                    # pages still queued rather than ask for them too.
                    pool.shutdown(cancel_futures=True)
        for rows in pages:
            if not rows:
                break
            for row in rows:
                p = partslib.normalize(row)
                if p["lcsc"] not in seen and _source_match(p, src, smins, words):
                    seen.add(p["lcsc"])
                    parts.append(p)
            fetched += len(rows)
        summary.append({"category": src["category"], "total": total,
                        "fetched": fetched, "truncated": fetched < total})
    return parts, summary


def search(args, strict: bool = False) -> dict:
    filters = _merge_filter_args(args, _parse_filters(args.filters))
    ftype = (filters.get("type") or "").lower()
    basic_only = ftype == "basic"
    part_type = {"basic": "base", "extended": "expand"}.get(ftype)
    min_stock = int(filters["min_stock"]) if "min_stock" in filters else 0
    max_price = float(filters["max_price"]) if "max_price" in filters else None

    if args.kind or args.category:
        return _search_kind(args, filters, basic_only, part_type, min_stock, max_price)

    # Clear error before any network call. With --db the cache still works
    # without the live-search dependencies, so skip live search and say why.
    notes: list[str] = []
    net_errors: tuple = (OSError,)
    try:
        net_errors = (OSError, partslib.require_httpx().HTTPError)
    except partslib.PartsError as exc:
        if not args.db:
            raise
        notes.append(f"live search skipped, using --db: {exc}")

    # Fetch a generous window so filters + ranking have material to work on.
    window = max(args.limit * 4, 25)
    source = "live"
    total = 0
    raw: list[dict] = []

    def _live_strict(q: str) -> tuple[list[dict], int]:
        """Searches run side by side can be refused while the site still
        answers, so a failed request is asked again and then reported: it
        must not read as "no matches"."""
        for last in (False, True):
            try:
                return partslib.live_search(
                    q, page=args.page, page_size=window, part_type=part_type,
                    strict=True)
            except (partslib.PartsError, ValueError, *net_errors) as exc:
                if last:
                    if args.db:
                        notes.append(f"live search failed, using --db: {exc}")
                        return [], 0
                    raise partslib.PartsError(
                        f"JLC search failed ({type(exc).__name__}: {exc}); "
                        "not proof of no match - run this line again") from exc
                time.sleep(_RETRY_S)
        raise AssertionError("unreachable")

    def _live(q: str) -> tuple[list[dict], int]:
        if notes:  # a dependency is missing; the cache answers instead
            return [], 0
        if strict:
            return _live_strict(q)
        try:
            return partslib.live_search(
                q, page=args.page, page_size=window, part_type=part_type)
        except partslib.PartsError as exc:
            if not args.db:
                raise
            notes.append(f"live search skipped, using --db: {exc}")
            return [], 0
        except net_errors:  # network failure; anything else is a bug and surfaces
            return [], 0

    raw, total = _live(args.query)

    # Value tokens like 10K silently return zero rows; retry once spelled out
    # so a bad query is not mistaken for a stock-out (ladder row 100).
    query_retried = None
    if not raw:
        norm_q = _normalize_value_query(args.query)
        if norm_q:
            query_retried = norm_q
            raw, total = _live(norm_q)

    if not raw:
        # Empty live result: cached DB > web-search hint. Disambiguate offline.
        if args.db:
            source = "db"
            raw_norm = partslib.db_search(args.db, args.query, limit=window)
            parts = raw_norm  # already normalized
        elif not partslib.endpoint_reachable():
            raise partslib.PartsError(
                "JLCPCB search endpoint unreachable and no --db cache given. "
                "Fix: run with network, pass --db <jlcparts cache.sqlite3>, or "
                "fall back to web search for the MPN.")
        else:
            # Reachable but genuinely no matches - not an error.
            payload = {
                "script": "parts_search", "status": "empty", "source": source,
                "query": args.query, "total": 0, "count": 0, "results": [],
                "filters": filters, "placeholders_filtered": 0,
                "hint": _EMPTY_HINT,
            }
            if query_retried:
                payload["query_retried"] = query_retried
            return payload
    else:
        parts = [partslib.normalize(it) for it in raw]

    dropped = 0
    if not args.include_placeholders:
        parts, dropped = _split_placeholders(parts)
    parts = partslib.apply_filters(
        parts, basic_only=basic_only, package=filters.get("package"),
        min_stock=min_stock, max_price=max_price, brand=filters.get("brand"),
        contains=filters.get("contains"))
    parts.sort(key=partslib.rank_key)
    if args.pick == "basic-passive":
        sel = _pick_basic_passive(parts, args.qty, _query_value(args.query or ""))
        parts = [sel] if sel is not None else []
    if strict and notes and not parts:
        raise partslib.PartsError(
            f"{notes[0]}; the cache has no match for this line either, which is "
            "not proof of no match - run this line again")
    top = parts[: args.limit]
    for i, p in enumerate(top):
        p["rank"] = i
    payload = {
        "script": "parts_search",
        "status": ("pass" if top else
                   ("no_candidate" if args.pick else "empty")),
        "source": source,
        "query": args.query,
        "total": total,
        "count": len(top),
        "results": top,
        "filters": filters,
        "placeholders_filtered": dropped,
    }
    if args.pick:
        payload["pick"] = args.pick
        if not top:
            payload["hint"] = (
                "no conforming Basic passive (Basic + 0402/0603/0805 + stock "
                f">= 5x qty {args.qty} + the query's value): a stock-out of the standard form, "
                "not a bad query - pick by judgment")
    if query_retried:
        payload["query_retried"] = query_retried
    if notes:
        payload["note"] = notes[0]
    return payload


def _search_kind(args, filters: dict, basic_only: bool, part_type: str | None,
                 min_stock: int, max_price: float | None) -> dict:
    """--kind / --category: browse JLC categories instead of keyword search."""
    if args.pick:
        raise partslib.PartsError("--pick works on a keyword search, not --kind/--category")
    if args.kind:
        kind, spec = resolve_kind(args.kind, load_kinds())
        sources = [dict(s) for s in spec.get("sources") or []]
        if not sources:
            raise partslib.PartsError(f"kind '{kind}' has no sources in {KINDS_FILE.name}")
    else:
        kind, spec = None, {}
        sources = [{"category": args.category}]
    words = (args.query or "").lower().split()
    attrs, mins = _attr_args(args.attr, False), _attr_args(args.attr_min, True)
    httpx = partslib.require_httpx()
    try:
        parts, summary = browse(
            sources, words=words, attrs=attrs, mins=mins,
            in_stock=not args.any_stock, part_type=part_type,
            max_rows=args.max_rows)
    except (OSError, httpx.HTTPError, ValueError) as exc:
        # ValueError: a body that isn't JSON
        raise partslib.PartsError(
            f"JLC category browse failed ({type(exc).__name__}: {exc}). Fix: "
            "run with network, or web-search the kind for MPNs and look them "
            "up with --query.") from exc

    dropped = 0
    if not args.include_placeholders:
        parts, dropped = _split_placeholders(parts)
    parts = partslib.apply_filters(
        parts, basic_only=basic_only, package=filters.get("package"),
        # JLC's stockFlag passes a fully claimed or not-for-sale part
        min_stock=min_stock if args.any_stock else max(min_stock, 1),
        max_price=max_price, brand=filters.get("brand"),
        contains=filters.get("contains"))
    parts.sort(key=partslib.rank_key)
    top = parts[: args.limit]
    for i, p in enumerate(top):
        p["rank"] = i
    payload = {
        "script": "parts_search",
        "status": "pass" if top else "empty",
        "source": "live-category",
        "kind": kind,
        "query": args.query,
        "total": len(parts),
        "count": len(top),
        "results": top,
        "filters": filters,
        "attrs": args.attr or [],
        "attr_min": args.attr_min or [],
        "in_stock_only": not args.any_stock,
        "sources": summary,
        "placeholders_filtered": dropped,
    }
    if kind:
        payload["what"] = spec.get("what", "")
    if not top:
        payload["hint"] = (
            "nothing in stock matched in " +
            ", ".join(s["category"] for s in summary) +
            ": try --any-stock, loosen --attr/--attr-min/--query, or check "
            "the kind's sources in reference/part_kinds.yaml (a category "
            "name JLC doesn't know browses as empty)")
    if any(s["truncated"] for s in summary):
        payload["note"] = (f"stopped after --max-rows {args.max_rows} rows of a "
                           "category; narrow it with --attr or raise --max-rows")
    return payload


def _brief_row(p: dict) -> str:
    return " | ".join(str(p.get(k, "")) for k in (
        "lcsc", "mpn", "brand", "package", "type", "stock", "price", "description"))


def _brief(payload: dict) -> dict:
    """The payload with each result row as one line of text."""
    if "searches" in payload:
        return {**payload, "searches": [_brief(s) for s in payload["searches"]]}
    if "results" not in payload:
        return payload
    keep = ("script", "status", "source", "line", "kind", "query", "query_retried", "pick",
            "total", "count", "hint", "note")
    return {**{k: payload[k] for k in keep if payload.get(k) is not None},
            "row": "lcsc | mpn | brand | package | type | stock | price | description",
            "results": [_brief_row(p) for p in payload["results"]]}


def _emit(payload: dict, args) -> int:
    if args.brief and args.out:
        partslib.emit(payload, args.out)
        return partslib.emit(_brief(payload), None)
    return partslib.emit(_brief(payload) if args.brief else payload, args.out)


def _out_error(out: str | None) -> str | None:
    """Why --out cannot be written; asked before any search is made."""
    if not out:
        return None
    if Path(out).is_dir():
        return f"--out is a folder, want a file: {out}"
    if not Path(out).resolve().parent.is_dir():
        return f"--out folder does not exist: {Path(out).parent}"
    return None


def _run(args, strict: bool = False) -> dict:
    try:
        return search(args, strict)
    except partslib.PartsError as exc:
        return {"script": "parts_search", "status": "error", "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - contract: any error -> exit 2
        return {"script": "parts_search", "status": "error",
                "error": f"{type(exc).__name__}: {exc}"}


class _LineError(Exception):
    pass


class _LineParser(argparse.ArgumentParser):
    def error(self, message: str):
        raise _LineError(message)


def _batch_args(text: str, shared: argparse.Namespace) -> list[tuple[str, argparse.Namespace]]:
    """Each non-blank, non-# line -> (line, its args over the shared ones).
    A line that does not parse fails the whole batch before any search."""
    ap = _LineParser(prog="--batch line", add_help=False, allow_abbrev=False)
    _add_search_args(ap)
    # The shared filter flags become --filters items, so whichever way a line
    # spells a filter it adds to them or replaces the one of the same name.
    shared = copy.deepcopy(shared)
    common = [f"{k}={v}" for k, v in
              _merge_filter_args(shared, _parse_filters(shared.filters)).items()]
    shared.filters, shared.basic_only = [], False
    shared.package = shared.min_stock = shared.max_price = None
    shared.brand = shared.contains = None
    # a line's own --kind or --category replaces a shared one of either sort
    browse_shared = shared.kind, shared.category
    shared.kind = shared.category = None
    out = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            one = ap.parse_args(shlex.split(line), copy.deepcopy(shared))
            if not (one.kind or one.category):
                one.kind, one.category = browse_shared
            if not (one.query or one.kind or one.category):
                raise _LineError("one of --query, --kind or --category is required")
        except (_LineError, ValueError) as exc:  # ValueError: an open quote
            raise partslib.PartsError(f"--batch line {n} '{line}': {exc}") from exc
        one.filters = common + one.filters
        out.append((line, one))
    if not out:
        raise partslib.PartsError("--batch got no searches (want one per line)")
    return out


def _batch(args) -> dict:
    try:
        text = (sys.stdin.read() if args.batch == "-"
                else Path(args.batch).read_text(encoding="utf-8-sig"))
        jobs = _batch_args(text, args)
    except (OSError, UnicodeDecodeError, partslib.PartsError) as exc:
        return {"script": "parts_search", "status": "error", "error": str(exc)}
    with ThreadPoolExecutor(max_workers=_BATCH_WORKERS) as pool:
        done = list(pool.map(lambda job: _run(job[1], strict=True), jobs))
    searches = [{"line": line, **p} for (line, _), p in zip(jobs, done, strict=True)]
    failed = [s["line"] for s in searches if s["status"] == "error"]
    payload = {"script": "parts_search",
               "status": "error" if failed else "pass",
               "count": len(searches), "searches": searches}
    if failed:
        payload["error"] = f"{len(failed)} of {len(searches)} searches failed: " + "; ".join(failed)
    return payload


def _add_search_args(ap: argparse.ArgumentParser) -> None:
    """The options of one search: the command line's and a --batch line's."""
    ap.add_argument("--query", help="keyword search (MPN, value, package, ...); "
                    "with --kind/--category, words every result must contain")
    ap.add_argument("--kind", help="find by what the part is (rca-jack, "
                    "banana-socket, toslink-receiver, usb-c-48v, ...; "
                    "--list-kinds): browses its JLC category")
    ap.add_argument("--category", help="browse this JLC category (a result "
                    "row's 'category', e.g. 'RCA Connector')")
    ap.add_argument("--attr", action="append", default=[],
                    help="with --kind/--category: 'Name=v1|v2', exact "
                         "attribute values, filtered by JLC (repeatable)")
    ap.add_argument("--attr-min", action="append", default=[],
                    help="with --kind/--category: 'Name=N', the attribute's "
                         "largest stated quantity >= N in base units "
                         "('Voltage Rating=48', 'Current Rating=0.5')")
    ap.add_argument("--any-stock", action="store_true",
                    help="with --kind/--category: include out-of-stock parts")
    ap.add_argument("--max-rows", type=int, default=5000,
                    help="with --kind/--category: rows to read per category "
                         "(default 5000)")
    ap.add_argument("--limit", type=int, default=10, help="max ranked results (default 10)")
    ap.add_argument("--page", type=int, default=1, help="live-search page (default 1)")
    ap.add_argument("--basic-only", action="store_true", help="JLC Basic parts only")
    ap.add_argument("--package", help="require this package substring (e.g. 0603)")
    ap.add_argument("--min-stock", type=int, help="require stock >= N")
    ap.add_argument("--max-price", type=float, help="require unit price <= N")
    ap.add_argument("--brand", help="require this brand substring")
    ap.add_argument("--contains", help="require this substring in description/MPN")
    ap.add_argument("--filters", nargs="*", default=[],
                    help="key=value filters: " + " ".join(sorted(_FILTER_KEYS)))
    ap.add_argument("--pick", choices=["basic-passive"],
                    help="deterministic auto-pick: Basic + 0402/0603/0805 + "
                         "stock >= 5x --qty, cheapest conforming row")
    ap.add_argument("--qty", type=int, default=1,
                    help="build quantity for the --pick stock rule (default 1)")
    ap.add_argument("--include-placeholders", action="store_true",
                    help="keep JLC placeholder rows (no-brand/no-datasheet "
                         "~$0.04 entries) that are excluded by default")
    ap.add_argument("--db", help="jlcparts SQLite cache for offline fallback")


def main(argv: list[str] | None = None) -> int:
    partslib.utf8_stdout()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _add_search_args(ap)
    ap.add_argument("--batch", metavar="FILE", help="run many searches in one call: one per "
                    "line of FILE (- for stdin), each line the options of one "
                    "search; the options given here apply to every line "
                    "that does not set them itself")
    ap.add_argument("--brief", action="store_true",
                    help="each result row as one line of text; with --out, "
                         "whole rows to the file and brief ones to stdout")
    ap.add_argument("--list-kinds", action="store_true",
                    help="print the known kinds and exit")
    ap.add_argument("--out", help="write JSON here instead of stdout")
    args = ap.parse_args(argv)
    if error := _out_error(args.out):
        return partslib.emit({"script": "parts_search", "status": "error",
                              "error": error}, None)
    if args.list_kinds:
        try:
            kinds = load_kinds()
        except partslib.PartsError as exc:
            return partslib.emit({"script": "parts_search", "status": "error",
                                  "error": str(exc)}, args.out)
        return partslib.emit({
            "script": "parts_search", "status": "pass", "kinds": {
                k: {"what": v.get("what", ""), "aliases": v.get("aliases") or [],
                    "categories": [s["category"] for s in v.get("sources") or []]}
                for k, v in kinds.items()}}, args.out)
    if args.batch:
        return _emit(_batch(args), args)
    if not (args.query or args.kind or args.category):
        ap.error("one of --query, --kind, --category or --batch is required")
    return _emit(_run(args), args)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python
"""price_table.py - what the parts cost, part by part, from JLC's own list.

For the first price a person sees. Reads fab/BOM.csv, asks JLC's parts search
(lib/stocklib.py, no account) for each LCSC code's price steps, and prints a
Markdown table to paste in the chat: every part with its price, the line's
total and a link to the page the price was read from. A part JLC lists no
price for, or whose code is not the part the BOM means, is never given a
listed price: it takes parts.json's figure and says "estimate", or says "no
price yet" and is left out of the total, which the text under the table says.

The quantity bought is designators x --boards, plus JLC's attrition for that
part, at least its minimum for placing (`lossNumber`, `leastPatchNumber` in
JLC's record). JLC's cart is still the only real quote.

--extra adds the order's other lines (bare boards, putting the parts on,
shipping), in the table's currency: "Shipping=50" is an estimate, "Cable=14.99
=https://shop/page" a listed price with its page.

--top N shows the N dearest listed parts and adds the rest up in one line; a
part without a listed price always keeps its own line. --out has every part.

CLI:
  price_table.py --bom fab/BOM.csv --boards 5 [--parts parts/]
                 [--currency "CA$" --rate 1.43] [--extra "Shipping=50" ...]
                 [--top 10] [--jobs 6] [--out prices.json] [--json]
Prints the table (--json: the report). Exit 0 every part has a listed price /
1 some don't (named) / 2 error. HWDE_STOCK_OFFLINE=1 refuses: exit 2.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import stock_check  # noqa: E402
import stocklib  # noqa: E402

SCRIPT = "price_table"
# `unknown` with a JLC record is a BOM label ("BOOT") nothing can match: the
# code's price is still its price, and the table then names JLC's model.
NO_PRICE = ("not_for_sale", "not_found", "mismatch")


def merge(rows: list[dict]) -> list[dict]:
    """One row per LCSC code: JLC prices the order's total of a part."""
    out, by_code = [], {}
    for r in rows:
        code = r["LCSC"].upper()
        if code and code in by_code:
            by_code[code]["refs"] = by_code[code]["refs"] + r["refs"]
            continue
        r = {**r, "LCSC": code}
        out.append(r)
        if code:
            by_code[code] = r
    return out


def step_price(breaks: list[dict], qty: int) -> float | None:
    """The unit price at qty; under the first step, the first step's."""
    price = breaks[0]["price"] if breaks else None
    for b in breaks:
        if qty >= b["qty"]:
            price = b["price"]
    return price


def price_row(row: dict, boards: int, own: dict, fetch) -> dict:
    need = max(1, len(row["refs"])) * boards
    v = stocklib.check_row(row["LCSC"], need, mpn=own.get("mpn") or "",
                           value=row["Comment"], fetch=fetch, ambiguity=False,
                           footprint=row["Footprint"])
    jlc = v.get("jlc") or {}
    out = {"lcsc": row["LCSC"], "refs": row["refs"], "comment": row["Comment"],
           "type": jlc.get("type") or "",
           "model": jlc.get("model") or "", "need": need, "buy": need,
           "library": jlc.get("library"), "stock_status": v["status"]}
    breaks = jlc.get("price_breaks") or []
    if v["status"] not in NO_PRICE and breaks:
        buy = max(need + jlc["attrition"], jlc["least_placed"])
        unit = step_price(breaks, buy)
        return {**out, "source": "listed", "buy": buy, "unit_usd": unit,
                "total_usd": unit * buy, "url": jlc["url"],
                "why": v.get("why", "") if v["status"] != "ok" else ""}
    out["why"] = v.get("why") or "JLC lists the part without a price"
    own_breaks = sorted(own.get("price_breaks") or [], key=lambda b: b["qty"])
    unit = step_price(own_breaks, need) or own.get("price")
    if unit is None:
        return {**out, "source": "none"}
    return {**out, "source": "estimate", "unit_usd": float(unit),
            "total_usd": float(unit) * need}


def own_prices(parts: Path | None) -> dict[str, dict]:
    """parts.json's entries by LCSC code: the price noted at sourcing."""
    if parts is None:
        return {}
    f = parts / "parts.json" if parts.is_dir() else parts
    if not f.is_file():
        return {}
    data = json.loads(f.read_text(encoding="utf-8"))
    items = data.get("parts", data) if isinstance(data, dict) else data
    return {str(e["lcsc"]).upper(): e for e in items
            if isinstance(e, dict) and e.get("lcsc")}


def extra_row(text: str) -> dict:
    name, _, rest = text.partition("=")
    amount, _, url = rest.partition("=")
    try:
        value = float(amount)
    except ValueError:
        value = -1.0
    if not name.strip() or value < 0 or (url and not url.startswith("http")):
        raise ValueError(f"--extra {text!r}: want NAME=AMOUNT or "
                         "NAME=AMOUNT=https://page")
    return {"name": name.strip(), "total": value, "url": url,
            "source": "listed" if url else "estimate"}


def money(x: float) -> str:
    return "under 0.01" if 0 < x < 0.005 else f"{x:,.2f}"


def name_of(r: dict) -> str:
    kind = re.sub(r"\s*\(.*", "", r["type"].split(" - ")[0])
    name = r["comment"] or r["lcsc"]
    if r["stock_status"] == "unknown" and r["model"]:
        name += f", {r['model']}"
    return (name + (f" ({kind})" if kind else "")).replace("|", "/")


def table(rep: dict, top: int = 0) -> str:
    cur, rate = rep["currency"], rep["rate"]
    lines = [f"| Part | Bought | Each, {cur} | Line, {cur} | Price |",
             "|---|---|---|---|---|"]
    rows, rest = rep["rows"], []
    if top and len(rows) > top + 1:
        priced = sorted((r for r in rows if r["source"] == "listed"),
                        key=lambda r: -r["total_usd"])
        rest = priced[top:]
        rows = priced[:top] + [r for r in rows if r["source"] != "listed"]
    for r in rows:
        if r["source"] == "none":
            lines.append(f"| {name_of(r)} | {r['buy']} | | | no price yet |")
            continue
        src = (f"[listed]({r['url']})" if r["source"] == "listed"
               else "estimate")
        lines.append(f"| {name_of(r)} | {r['buy']} | "
                     f"{money(r['unit_usd'] * rate)} | "
                     f"{money(r['total_usd'] * rate)} | {src} |")
    if rest:
        lines.append(f"| {len(rest)} more parts, each cheaper | | | "
                     f"{money(sum(r['total_usd'] for r in rest) * rate)} | "
                     "listed |")
    if rep["extras"]:
        lines.append(f"| **All parts** | | | {money(rep['parts_total'])} | |")
    for e in rep["extras"]:
        src = f"[listed]({e['url']})" if e["url"] else "estimate"
        lines.append(f"| {e['name'].replace('|', '/')} | | | "
                     f"{money(e['total'])} | {src} |")
    lines.append(f"| **Total** | | | **{money(rep['total'])}** | |")
    n = len(rep["rows"])
    lines += ["", f"{rep['listed']} of {n} parts have the factory's listed "
              f"price, read {rep['checked_at'][:10]}, for {rep['boards']} "
              "boards."]
    est = [name_of(r) for r in rep["rows"] if r["source"] == "estimate"]
    est += [e["name"] for e in rep["extras"] if e["source"] == "estimate"]
    if est:
        lines.append(f"Still estimates: {', '.join(est)}.")
    none = [name_of(r) for r in rep["rows"] if r["source"] == "none"]
    if none:
        lines.append(f"Not in the total, no price yet: {', '.join(none)}.")
    if rate != 1:
        lines.append(f"US prices are converted at {rate:g}.")
    return "\n".join(lines)


def build(rows: list[dict], boards: int, own: dict | None = None,
          extras: list[dict] | None = None, currency: str = "US$",
          rate: float = 1.0, fetch=stocklib.http_fetch, jobs: int = 6,
          top: int = 0) -> dict:
    own, extras = own or {}, extras or []
    rows = merge(rows)
    with cf.ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        out = list(ex.map(lambda r: price_row(
            r, boards, own.get(r["LCSC"], {}), fetch), rows))
    parts_total = sum(r.get("total_usd", 0.0) for r in out) * rate
    rep = {"script": SCRIPT, "boards": boards, "currency": currency,
           "rate": rate, "checked_at": stocklib.now(), "rows": out,
           "extras": extras, "listed": sum(r["source"] == "listed"
                                           for r in out),
           "parts_total": round(parts_total, 2),
           "total": round(parts_total + sum(e["total"] for e in extras), 2)}
    rep["status"] = "pass" if rep["listed"] == len(out) else "partial"
    rep["markdown"] = table(rep, top)
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--bom", type=Path, required=True)
    ap.add_argument("--boards", type=int, required=True)
    ap.add_argument("--parts", type=Path)
    ap.add_argument("--currency", default="US$")
    ap.add_argument("--rate", type=float, default=1.0)
    ap.add_argument("--extra", action="append", default=[])
    ap.add_argument("--top", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        if stocklib.offline():
            raise ValueError("HWDE_STOCK_OFFLINE is set: prices are read "
                             "live or not at all")
        if args.boards < 1 or args.rate <= 0:
            raise ValueError("--boards and --rate must be above 0")
        if args.currency != "US$" and args.rate == 1:
            raise ValueError(f"--currency {args.currency} needs --rate, how "
                             "many of it one US dollar buys")
        rows = stock_check.read_bom(args.bom)
        if not rows:
            raise ValueError(f"{args.bom}: no rows")
        rep = build(rows, args.boards, own_prices(args.parts),
                    [extra_row(e) for e in args.extra], args.currency,
                    args.rate, fetch=stocklib.http_fetch, jobs=args.jobs,
                    top=args.top)
    except (OSError, ValueError) as exc:
        print(json.dumps({"script": SCRIPT, "status": "error",
                          "error": str(exc)}))
        return 2
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(rep, indent=1, ensure_ascii=False),
                            encoding="utf-8")
    print(json.dumps(rep, indent=1, ensure_ascii=False) if args.json
          else rep["markdown"])
    return 0 if rep["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())

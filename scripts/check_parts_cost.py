#!/usr/bin/env python3
"""check_parts_cost: landed cost of every pick in parts/parts.json, and the
cheaper-fit checks part-sourcer rule 7 asks for (D6f).

Why: in the d6-opus2 usbc_ldo bench run the architect named an "MCP1755
class, SOT-223, tab = GND" LDO. P3 then searched only that package and kept
a $2.06 part, while its own alternates list held a $0.48 TSOT-23-5 and a
$1.03 WDFN part that met the electrical numbers. Its `why_not_cheapest`
answered only the same-package candidates, and the run scored 0 on cost.
The model may still keep the dearer part; this check only makes sure the
cheaper parts it found get answered with a reason.

Landed cost = unit price at the build quantity (from price_breaks), plus,
for a JLC Extended part, the one-off loading fee divided by the build
quantity (reference/self-observation.md, about $3 per order).

Findings (kind), each an error (exit 1):
  no_cheaper_fit_check     a pick over 1.5x the landed cost of its cheapest
                           alternate with no `why_not_cheapest` key.
  cheaper_alternate_unanswered
                           a pick with `why_not_cheapest`, but an alternate
                           under pick/1.5 that its text does not name (by
                           MPN or package). The answer may be a number the
                           alternate misses, or that the gap was weighed; a
                           layout preference alone (same footprint, tab net)
                           is not a number.
  over_target              --target given and the per-board sum is over it.

Usage:
  scripts/check_parts_cost.py --parts parts/parts.json [--build-qty 5]
                        [--target USD] [--fee 3.0]
Output: JSON {status, build_qty, total_landed, picks: [...], findings: [...]}.
Exit 0 pass, 1 findings, 2 bad input.

Parent: total cost of ownership (unit price plus fixed per-order costs
spread over the build quantity), weighed against the cheapest part that
meets the same numbers.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RATIO = 1.5
DEFAULT_FEE = 3.0


def unit_price(row: dict, qty: int) -> float | None:
    """Unit price at `qty` from price_breaks (largest break <= qty), else
    the row's flat price."""
    breaks = [b for b in row.get("price_breaks") or []
              if isinstance(b, dict) and b.get("price") is not None]
    best = None
    for b in sorted(breaks, key=lambda b: b.get("qty") or 0):
        if (b.get("qty") or 0) <= qty:
            best = float(b["price"])
    if best is not None:
        return best
    if breaks:
        return float(sorted(breaks, key=lambda b: b.get("qty") or 0)[0]["price"])
    p = row.get("price")
    return float(p) if p is not None else None


def is_basic(row: dict) -> bool:
    if row.get("basic") is True:
        return True
    return str(row.get("type", "")).lower() == "basic"


def landed(row: dict, qty: int, fee: float) -> float | None:
    u = unit_price(row, qty)
    if u is None:
        return None
    return u + (0.0 if is_basic(row) else fee / max(qty, 1))


def per_board(row: dict) -> int:
    refs = row.get("refdes")
    if isinstance(refs, list) and refs:
        return len(refs)
    q = row.get("qty") or row.get("quantity")
    try:
        return max(int(q), 1)
    except (TypeError, ValueError):
        return 1


def named_in(alt: dict, text: str) -> bool:
    t = text.lower()
    for key in ("mpn", "lcsc", "package"):
        v = str(alt.get(key) or "").strip().lower()
        if v and v in t:
            return True
    return False


def check(parts: list[dict], qty: int, fee: float,
          target: float | None) -> dict:
    picks, findings, total = [], [], 0.0
    for row in parts:
        lc = landed(row, qty, fee)
        n = per_board(row)
        if lc is not None:
            total += lc * n
        entry = {"mpn": row.get("mpn"), "refdes": row.get("refdes"),
                 "package": row.get("package"), "landed": lc, "per_board": n}
        picks.append(entry)
        alts = [a for a in row.get("alternates") or [] if isinstance(a, dict)]
        priced = [(landed(a, qty, fee), a) for a in alts]
        priced = [(c, a) for c, a in priced if c is not None]
        if lc is None or not priced:
            continue
        cheaper = [(c, a) for c, a in priced if c * RATIO < lc]
        if not cheaper:
            continue
        why = str(row.get("why_not_cheapest") or "").strip()
        cheapest = min(cheaper, key=lambda ca: ca[0])
        if not why:
            findings.append({
                "kind": "no_cheaper_fit_check", "mpn": row.get("mpn"),
                "landed": round(lc, 4),
                "cheapest_alternate": cheapest[1].get("mpn"),
                "cheapest_landed": round(cheapest[0], 4),
                "message": (f"{row.get('mpn')} at ${lc:.4f} landed is over "
                            f"{RATIO}x its alternate {cheapest[1].get('mpn')} "
                            f"(${cheapest[0]:.4f}) with no why_not_cheapest")})
            continue
        for c, a in cheaper:
            if not named_in(a, why):
                findings.append({
                    "kind": "cheaper_alternate_unanswered",
                    "mpn": row.get("mpn"), "landed": round(lc, 4),
                    "alternate": a.get("mpn"), "package": a.get("package"),
                    "alternate_landed": round(c, 4),
                    "message": (f"why_not_cheapest for {row.get('mpn')} does "
                                f"not answer {a.get('mpn')} "
                                f"({a.get('package')}, ${c:.4f}): name the "
                                "number it misses, or pick it")})
    if target is not None and total > target:
        findings.append({"kind": "over_target", "total": round(total, 4),
                         "target": target,
                         "message": f"per-board landed ${total:.4f} > "
                                    f"target ${target:.4f}"})
    return {"status": "fail" if findings else "pass", "build_qty": qty,
            "total_landed": round(total, 4), "picks": picks,
            "findings": findings}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--parts", required=True, help="parts/parts.json")
    ap.add_argument("--build-qty", type=int, default=5)
    ap.add_argument("--target", type=float, default=None,
                    help="per-board landed cost target from the brief (USD)")
    ap.add_argument("--fee", type=float, default=DEFAULT_FEE,
                    help="JLC Extended loading fee per order (USD)")
    a = ap.parse_args(argv)
    try:
        data = json.loads(Path(a.parts).read_text(encoding="utf-8"))
        parts = data["parts"] if isinstance(data, dict) else data
        if not isinstance(parts, list):
            raise ValueError("parts is not a list")
    except (OSError, ValueError, KeyError) as e:
        print(json.dumps({"status": "error", "error": str(e)}))
        return 2
    out = check(parts, max(a.build_qty, 1), a.fee, a.target)
    print(json.dumps(out, indent=1))
    return 1 if out["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())

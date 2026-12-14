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

Candidates: each line's `cheaper_considered` (part-sourcer rule 7: the
cheapest fitting part from each other package) and any `alternates` entry
that carries a price. A candidate's type sets its fee: Basic, Preferred or
already on the BOM pay none; an unknown type pays as the pick does.

Findings (kind), each an error (exit 1):
  no_cheaper_fit_check     a pick over 1.5x (and $0.05 over) the landed cost
                           of its cheapest candidate with no `why_not_cheapest` key.
  cheaper_alternate_unanswered
                           a pick with `why_not_cheapest`, but a candidate
                           under pick/1.5 that its text does not name by MPN
                           or LCSC code (whole token). The answer may be a
                           number the candidate misses, or that the gap was
                           weighed; a layout preference alone (same
                           footprint, tab net) is not a number.
  unpriced_candidate       a `cheaper_considered` entry with no price.
  over_target              --target given and the per-board sum is over it.

A line with no count (P3 writes no refdes) counts once, and the output says
total_is_lower_bound. Unreadable input or --build-qty < 1 exits 2.

Usage:
  scripts/check_parts_cost.py --parts parts/parts.json [--build-qty 5]
                        [--target USD] [--fee 3.0]
Output: JSON {status, build_qty, total_landed, total_is_lower_bound, picks,
findings}.
Exit 0 pass, 1 findings, 2 bad input.

Parent: total cost of ownership (unit price plus fixed per-order costs
spread over the build quantity), weighed against the cheapest part that
meets the same numbers.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

RATIO = 1.5
# A candidate must also save this much per unit (USD): sub-cent passives
# at 1.5x are noise next to a $3 fee.
MIN_GAP = 0.05
DEFAULT_FEE = 3.0


def _num(v) -> float | None:
    """A price or count as a float: numbers, or strings like "$2.06"."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        f = float(v)
    elif isinstance(v, str):
        try:
            f = float(v.strip().lstrip("$").replace(",", ""))
        except ValueError:
            return None
    else:
        return None
    return f if math.isfinite(f) else None


def unit_price(row: dict, qty: int) -> float | None:
    """Unit price at `qty` from price_breaks (largest break <= qty; below the
    smallest break, the smallest break's price), else the row's flat price.
    Unreadable breaks are skipped."""
    breaks = []
    for b in row.get("price_breaks") or []:
        if isinstance(b, dict):
            p, q = _num(b.get("price")), _num(b.get("qty"))
            if p is not None:
                breaks.append((q or 0.0, p))
    if breaks:
        breaks.sort()
        fit = [p for q, p in breaks if q <= qty]
        return fit[-1] if fit else breaks[0][1]
    return _num(row.get("price"))


def pays_fee(row: dict, on_bom: set[str]) -> bool | None:
    """True for a JLC Extended part, False for Basic or Preferred (no
    loading fee) or a part already on the BOM, None when the row does not
    say (a candidate copied without its type)."""
    if str(row.get("lcsc") or "") in on_bom:
        return False
    t = str(row.get("type") or "").strip().lower()
    if row.get("basic") is True or t in ("basic", "preferred"):
        return False
    if t == "extended" or row.get("basic") is False:
        return True
    return None


def landed(row: dict, qty: int, fee: float,
           on_bom: set[str] = frozenset(), unknown_pays: bool = True
           ) -> float | None:
    """Unit price plus fee/qty for an Extended part. A candidate whose type
    is unknown is charged as the pick it is weighed against
    (`unknown_pays`), so the fee alone never makes or hides a finding."""
    u = unit_price(row, qty)
    if u is None:
        return None
    pays = pays_fee(row, on_bom)
    if pays is None:
        pays = unknown_pays
    return u + (fee / qty if pays else 0.0)


def per_board(row: dict) -> tuple[float, bool]:
    """(count per board, known). P3 lines carry no refdes yet; such a line
    counts once and the total is a lower bound."""
    for key in ("qty_per_board_populated", "qty_per_board", "quantity",
                "qty"):
        q = _num(row.get(key))
        if q is not None and q >= 0:
            return q, True
    refs = row.get("refdes")
    if isinstance(refs, list) and refs:
        return float(len(refs)), True
    return 1.0, False


def named_in(cand: dict, text: str) -> bool:
    """The why names the candidate by MPN or LCSC code as a whole token, so
    "SOT-23-5 parts" does not answer an "SOT-23" part and "NCP718" does not
    answer "NCP718ASN330T1G"."""
    t = text.lower()
    for key in ("mpn", "lcsc"):
        v = str(cand.get(key) or "").strip().lower()
        if len(v) >= 3 and re.search(
                r"(?<![a-z0-9])(?<![a-z0-9]-)" + re.escape(v)
                + r"(?![a-z0-9]|-[a-z0-9])", t):
            return True
    return False


def candidates(row: dict) -> tuple[list[dict], list[dict]]:
    """(priced candidates, unpriced cheaper_considered entries). Rule 4's
    `alternates` are drop-ins and need no price; one that has a price is
    weighed too (older parts.json files list other packages there)."""
    priced, unpriced = [], []
    for c in row.get("cheaper_considered") or []:
        if isinstance(c, dict):
            (priced if unit_price(c, 1) is not None else unpriced).append(c)
    for a in row.get("alternates") or []:
        if isinstance(a, dict) and unit_price(a, 1) is not None:
            priced.append(a)
    return priced, unpriced


def check(parts: list[dict], qty: int, fee: float,
          target: float | None) -> dict:
    picks, findings, total, all_known = [], [], 0.0, True
    on_bom = {str(r.get("lcsc")) for r in parts if r.get("lcsc")}
    for row in parts:
        lc = landed(row, qty, fee, set())
        n, known = per_board(row)
        all_known &= known
        if lc is not None:
            total += lc * n
        picks.append({"mpn": row.get("mpn"), "package": row.get("package"),
                      "landed": None if lc is None else round(lc, 4),
                      "per_board": n, "count_known": known})
        priced, unpriced = candidates(row)
        for c in unpriced:
            findings.append({
                "kind": "unpriced_candidate", "mpn": row.get("mpn"),
                "candidate": c.get("mpn"),
                "message": (f"cheaper_considered entry {c.get('mpn')} for "
                            f"{row.get('mpn')} has no price: copy its "
                            "parts_search price and price_breaks")})
        if lc is None:
            continue
        pick_pays = bool(pays_fee(row, set()))
        others = [(landed(c, qty, fee, on_bom, pick_pays), c)
                  for c in priced]
        cheaper = [(c, a) for c, a in others
                   if c * RATIO < lc and lc - c >= MIN_GAP]
        if not cheaper:
            continue
        why = str(row.get("why_not_cheapest") or "").strip()
        cheapest = min(cheaper, key=lambda ca: ca[0])
        if not why:
            findings.append({
                "kind": "no_cheaper_fit_check", "mpn": row.get("mpn"),
                "landed": round(lc, 4),
                "cheapest_candidate": cheapest[1].get("mpn"),
                "cheapest_landed": round(cheapest[0], 4),
                "message": (f"{row.get('mpn')} at ${lc:.4f} landed is over "
                            f"{RATIO}x {cheapest[1].get('mpn')} "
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
                                f"not name {a.get('mpn')} "
                                f"({a.get('package')}, ${c:.4f}): name the "
                                "number it misses, or pick it")})
    if target is not None and total > target:
        findings.append({"kind": "over_target", "total": round(total, 4),
                         "target": target,
                         "message": f"per-board landed ${total:.4f} > "
                                    f"target ${target:.4f}"})
    return {"status": "fail" if findings else "pass", "build_qty": qty,
            "total_landed": round(total, 4), "total_is_lower_bound":
            not all_known, "picks": picks, "findings": findings}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--parts", required=True, help="parts/parts.json")
    ap.add_argument("--build-qty", type=int, default=5)
    ap.add_argument("--target", type=float, default=None,
                    help="per-board landed cost target from the brief (USD)")
    ap.add_argument("--fee", type=float, default=DEFAULT_FEE,
                    help="JLC Extended loading fee per order (USD)")
    a = ap.parse_args(argv)
    if a.build_qty < 1:
        print(json.dumps({"status": "error", "error": "--build-qty < 1"}))
        return 2
    try:
        data = json.loads(Path(a.parts).read_text(encoding="utf-8"))
        parts = data["parts"] if isinstance(data, dict) else data
        if not isinstance(parts, list):
            raise ValueError("parts is not a list")
        if not all(isinstance(r, dict) for r in parts):
            raise ValueError("a parts line is not an object")
    except (OSError, ValueError, KeyError) as e:
        print(json.dumps({"status": "error", "error": str(e)}))
        return 2
    out = check(parts, a.build_qty, a.fee, a.target)
    print(json.dumps(out, indent=1))
    return 1 if out["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())

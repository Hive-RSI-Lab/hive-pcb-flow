"""discrete_lands.py - the land a discrete semiconductor's package states
(transistors, diodes, LEDs), from reference/discrete_lands.yaml.

row(package, category) -> the table row whose `match` the LCSC listing's
  package name fits (spaces removed, case aside), or None. A row with a
  `category` applies only to a listing whose category it matches (an 0603
  LED's row is not an 0603 TVS's). A package no row matches is not landed:
  nothing is judged by a guess.
land(row) -> the land_batch report's `discrete_land` dict: package row
  name, pad_count, pitch_mm, span_mm, polarity, tab, lead and lamp where the
  row states them, and the row's cite as one line.
lead_diag(lead) -> a lead's largest cross-section (a square lead's
  diagonal, a round one's diameter), or None when the lead is not stated.
"""
from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

import yaml

TABLE = Path(__file__).resolve().parents[2] / "reference" / "discrete_lands.yaml"


@lru_cache(maxsize=4)
def rows(table: Path = TABLE) -> list[dict]:
    doc = yaml.safe_load(Path(table).read_text(encoding="utf-8")) or {}
    out = []
    for r in doc.get("packages") or []:
        out.append({**r, "_re": re.compile(r["match"], re.I),
                    "_cat": re.compile(r["category"], re.I) if r.get("category") else None})
    return out


def _squash(package: str) -> str:
    return re.sub(r"\s+", "", package or "")


def row(package: str, category: str | None = None, table: Path = TABLE) -> dict | None:
    """The row the package name (and, for a row that states one, the
    listing's category) matches, or None (two rows matching is a table
    fault: the first wins, and test_discrete_lands guards it)."""
    p = _squash(package)
    if not p:
        return None
    return next((r for r in rows(table) if r["_re"].match(p)
                 and (r["_cat"] is None or r["_cat"].search(category or ""))), None)


def cite_line(r: dict) -> str:
    out = []
    for c in r.get("cite") or []:
        s = c.get("doc", "")
        if c.get("page"):
            s += f" p.{c['page']}"
        out.append(s)
    return "; ".join(out)


def land(r: dict) -> dict:
    d = {"package_row": r["name"]}
    for k in ("pad_count", "pitch_mm", "span_mm", "polarity", "tab", "lead", "lamp"):
        if r.get(k) is not None:
            d[k] = r[k]
    d["source"] = cite_line(r)
    return d


def lead_diag(lead: dict | None) -> float | None:
    if not isinstance(lead, dict):
        return None
    if lead.get("square_mm"):
        return float(lead["square_mm"]) * math.sqrt(2)
    if lead.get("dia_mm"):
        return float(lead["dia_mm"])
    return None

"""mpn_value.py - the value a resistor, capacitor or coil has by its maker's
part number, and the value its place on the board states.

decode(mpn) -> None, or {kind (R, C, L), value (ohm, farad, henry), code (the
letters it was read from), series, source}. The series are in
reference/mpn_values.yaml, each with the maker's page it was read from. A number
that no row matches in full is None: the caller doesn't judge it.

stated(kind, text) -> the value a Value field gives, or None. "10uH", "4u7" and
"1.2k 0603 1%" are read by engcalc; "C_100n_0402" and "IND_10UH_20%" by their one
part that is a figure with a unit of that kind. A C or L with no unit ("100") is
None: a bare figure says nothing of pF or uF.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml

import engcalc

TABLE = Path(__file__).resolve().parents[2] / "reference" / "mpn_values.yaml"
_SCALE = {"R": 1.0, "K": 1e3, "M": 1e6}
_POWER = {**{str(n): n for n in range(10)},
          "J": -1, "K": -2, "L": -3, "M": -4, "N": -5, "P": -6}
# one part of an underscored name: the figure, its unit, the figures after it
_PIECE = {"C": re.compile(r"(\d+(?:\.\d+)?)([PNU])(\d*)F?"),
          "L": re.compile(r"(\d+(?:\.\d+)?)([NU])(\d*)H?"),
          "R": re.compile(r"(\d+(?:\.\d+)?)([RKM])(\d*)")}
_PIECE_SCALE = {"C": {"P": 1e-12, "N": 1e-9, "U": 1e-6},
                "L": {"N": 1e-9, "U": 1e-6}, "R": _SCALE}


@lru_cache(maxsize=2)
def load(path: str | None = None) -> tuple[dict, ...]:
    data = yaml.safe_load(Path(path or TABLE).read_text(encoding="utf-8"))
    return tuple({**s, "re": re.compile(s["match"])} for s in data["series"])


def _read(code: str, how: str, unit: float) -> float:
    if how == "letter":
        letter = re.search(r"[RKM]", code).group(0)
        return float(code.replace(letter, ".")) * _SCALE[letter]
    if how == "jkl":
        return int(code[:3]) * 10.0 ** _POWER[code[3]]
    if "R" in code:
        return float(code.replace("R", ".")) * unit
    return int(code[:-1]) * 10.0 ** int(code[-1]) * unit


def decode(mpn: str | None) -> dict | None:
    name = re.sub(r"\s+", "", str(mpn or "")).upper()
    for row in load():
        m = row["re"].match(name)
        if m:
            code = m.group("v")
            return {"kind": row["kind"], "code": code, "series": row["name"],
                    "source": row["source"],
                    "value": _read(code, row["code"], row.get("unit", 1.0))}
    return None


def stated(kind: str, text: str | None) -> float | None:
    # the Greek mu (U+03BC) is the micro sign, and "2.2 uF" is "2.2uF"
    text = re.sub(r"(\d)\s+(?=[pnuµmkKMGR]|[Oo]hm|Ω)", r"\1",
                  str(text or "").strip().replace("\u03bc", "\u00b5"))
    got = engcalc.parse_value(text)
    if got is None:
        pieces = [m for p in text.upper().replace("\u00b5", "U").split("_")
                  if (m := _PIECE[kind].fullmatch(p))]
        if len(pieces) != 1:
            return None
        whole, unit, rest = pieces[0].groups()
        if rest and "." in whole:
            return None
        got = float(f"{whole}.{rest}" if rest else whole) \
            * _PIECE_SCALE[kind][unit]
    if kind != "R" and got >= 1:
        return None
    return got

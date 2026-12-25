"""Values in schematic notation as numbers in base units.

parse_value is the strict reader of a component value field; num is the
looser reader of a calc argument (it also takes "1%", "20V", "570kHz").

Parent: SI prefixes and the IEC 60063 E series (unit parsing).
"""
from __future__ import annotations

import math
import re

_SI = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6,
       "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "R": 1.0,
       "r": 1.0, "Ω": 1.0}
# The unit of a value written with a space before it ("100 nF", "10 k"). A
# lone "m" isn't one: "2 m" is as likely two metres.
SPACED_UNIT = re.compile(
    r"^(?:(?:meg|MEG|Meg|[pnuµμmkKMG])(?:[FHfh]|ohms?|Ohms?|Ω)"
    r"|meg|MEG|Meg|mR|[pnuµμkKMGRΩ]|[FH]|ohms?|Ohms?)$")
_VAL = re.compile(
    r"^(\d+(?:\.\d+)?)\s*(meg|MEG|Meg|[pnuµμmkKMGRrΩ])?(\d+)?"
    r"\s*(?:[FHfh]|ohms?|Ohms?|Ω)?$")


# A chip case code (imperial and metric) a BOM writes before the value:
# "0805,R4K7", "0603 100n", "R0402_10k". Alone it is a size, not a value.
CASE_CODES = ("01005", "0201", "0402", "0603", "0805", "1206", "1210",
              "1812", "2010", "2512", "1005", "1608", "2012", "3216",
              "3225", "4532", "5025", "6332")
_CASE = re.compile(r"^[CRL]?(?:" + "|".join(CASE_CODES) + r")$", re.I)
_CASE_LEAD = re.compile(r"^[CRL]?(?:" + "|".join(CASE_CODES)
                        + r")[\s,/_;]+(?=\S)", re.I)
# R-notation with R before the digits: "R47" = 0.47, "R100" = 0.1, and a
# kind letter before an SI-marked value: "R4K7" = 4.7k, "R10K" = 10k.
_R_LEAD = re.compile(r"^[Rr](\d+)$")
_R_KIND = re.compile(r"^[Rr](?=\d+(?:\.\d+)?\s*(?:meg|MEG|Meg|[kKMG]))")
_BARE = re.compile(r"^\d+(?:\.\d+)?$")


def parse_value(text) -> float | None:
    """A component value as a number in base units, or None.

    The first token is read: "10uH 8A" -> 1e-5, "470uF/50V" -> 4.7e-4. The SI letter may
    sit in the decimal point's place ("4k7" = 4.7k, "2R2" = 2.2, "1M0" =
    1M). "M" is mega and "m" milli, as on a schematic (SPICE's own "M" =
    milli trap is simlib's to handle). "0R" is zero ohms. A leading chip
    case code is skipped ("0805,R4K7" -> 4700) and a field that is only a
    case code ("0805") is None, a size and not a value. R-notation reads:
    "R47" -> 0.47, "R4K7" -> 4700. A unit after a space is the value's own
    ("100 nF" -> 1e-7, "10 k" -> 10000)."""
    if text is None:
        return None
    s = str(text).strip()
    s = _CASE_LEAD.sub("", s, count=1)
    tok = re.split(r"[\s/,;]+", s)
    if not tok or not tok[0] or _CASE.match(tok[0]):
        return None
    t = tok[0]
    if len(tok) > 1 and _BARE.match(t) and SPACED_UNIT.match(tok[1]):
        t += tok[1]
    m = _R_LEAD.match(t)
    if m:
        return float("0." + m.group(1))
    t = _R_KIND.sub("", t, count=1)
    m = _VAL.match(t)
    if not m:
        return None
    num_, unit, frac = m.group(1), m.group(2), m.group(3)
    if frac:
        if "." in num_ or not unit:
            return None
        num_ = f"{num_}.{frac}"
    mult = 1e6 if unit and unit.lower() == "meg" else _SI.get(unit or "", 1.0)
    return float(num_) * mult


_UNIT_TAIL = re.compile(r"(Hz|V|A|W|s|C|°C|dB|Ah|J|Pa|N|m)$")


def num(value) -> float:
    """A calc argument as a float: a number, "4k7", "2.2u", "1%" (0.01),
    "20V", "0.5A", "570kHz", "1e-6". Raises ValueError otherwise.

    Calcs take SI units, and a letter after the number is an SI prefix
    first: "100m" is 0.1 and "10mm" is 0.01 (metres), but "0.1m" is 1e-4,
    not 0.1 metre. Give lengths in metres as plain numbers."""
    if isinstance(value, bool):
        raise ValueError(f"not a value: {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace(" ", "")
    if s.endswith("%"):
        return float(s[:-1]) / 100.0
    try:
        return float(s)
    except ValueError:
        pass
    for cand in (s, _UNIT_TAIL.sub("", s)):
        if not cand:
            continue
        try:
            return float(cand)
        except ValueError:
            pass
        v = parse_value(cand)
        if v is not None:
            return v
    raise ValueError(f"not a value: {value!r}")


def close(a: float, b: float, tol: float) -> bool:
    """|a - b| within tol of the larger magnitude (both zero is close)."""
    if a == b:
        return True
    return abs(a - b) <= tol * max(abs(a), abs(b))


def finite(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) \
        and math.isfinite(x)


# E-series preferred numbers (IEC 60063). E3..E24 are the historic lists;
# E48..E192 follow 10^(i/n) to 3 figures, except E192's 9.20.
E24 = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6,
       3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]


def e_series(n: int) -> list[float]:
    n = int(str(n).upper().lstrip("E"))
    if n in (3, 6, 12, 24):
        return E24[::24 // n]
    if n in (48, 96, 192):
        vals = [round(10 ** (i / n), 2) for i in range(n)]
        return [9.20 if abs(v - 9.19) < 1e-9 else v for v in vals]
    raise ValueError(f"no E-series E{n} (E3, E6, E12, E24, E48, E96, E192)")


def e_nearest(v: float, n: int = 96) -> float:
    """The E-series value nearest v on a log scale."""
    if v <= 0:
        raise ValueError("e_nearest needs a positive value")
    dec = math.floor(math.log10(v))
    cands = [m * 10 ** d for d in (dec - 1, dec, dec + 1) for m in e_series(n)]
    return float(f"{min(cands, key=lambda x: abs(math.log(x / v))):.6g}")

"""tolerance.py - pcb-flow's tolerance source, over eng.tolerance's engine.

Where a part's tolerance comes from (`part_tolerance`, `parse_spec`):
  1. an explicit spec: a number (a fraction, 0.01), a string out of a BOM
     value field ("10k 1%", "100n X7R 16V", "+80/-20%", "±0.5%") or a dict
     {tol | lo + hi, dist, vdc, footprint, value};
  2. else the dielectric the value names (X7R/X5R/X6S/X7S ±10%, C0G/NP0
     ±5%, Y5V/Z5U +80/-20%), mlcc.classify's class for a cap with none;
  3. else the kind default (`DEFAULTS`, marked assumed).
A class-II cap given `vdc` is centred on mlcc.c_eff at that bias and its low
edge reaches c_eff_low (the generic curve's low case) times (1 - tol).

The analysis engine (sensitivities, EVA, RSS, corners, Monte Carlo; Param,
make_param, analyse) is eng/tolerance.py, the domain-neutral parent; it is
re-exported here so pcb-flow callers keep one import.
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

import numpy as np  # noqa: F401 - kept for callers that reach it here

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# The analysis engine lives in eng/ (domain-neutral); re-exported here so
# pcb-flow callers keep one import.
from eng.tolerance import (ANALYSES, DISTS, MAX_CORNER_PARAMS,  # noqa: E402,F401
                           SENS_STEP, Param, analyse, band_violations,
                           corner_points, eva_points, make_param, mc_points,
                           rss, sensitivities_from, sensitivity_points, stats,
                           top)

# Kind defaults when nothing names a tolerance (assumed): thick-film chip R
# as JLC stocks them (1%), inductors and ferrites 20%, an unread cap 20%.
DEFAULTS = {"R": 0.01, "C": 0.20, "L": 0.20, "V": 0.0, "I": 0.0}
# Cap class -> tolerance when only the class is known (common stock codes:
# K for class II, J for C0G, M for electrolytics).
CAP_CLASS_TOL = {"class2": 0.10, "class1": 0.05, "electrolytic": 0.20,
                 "tantalum": 0.10, "film": 0.05, "unknown": 0.20}
DIELECTRIC_TOL = {"X5R": (0.10, 0.10), "X6S": (0.10, 0.10),
                  "X7R": (0.10, 0.10), "X7S": (0.10, 0.10),
                  "X8R": (0.10, 0.10), "C0G": (0.05, 0.05),
                  "NP0": (0.05, 0.05), "Y5V": (0.20, 0.80),
                  "Z5U": (0.20, 0.80)}

_PCT_ASYM = re.compile(r"\+\s*(\d+(?:\.\d+)?)\s*%?\s*/\s*-\s*(\d+(?:\.\d+)?)"
                       r"\s*%")
_PCT = re.compile(r"(?:±|\+/?-|\+-)?\s*(\d+(?:\.\d+)?)\s*%")
_DIEL = re.compile(r"\b(X5R|X6S|X7R|X7S|X8R|C0G|COG|NP0|NPO|Y5V|Z5U)\b",
                   re.I)


def parse_spec(spec, bare: bool = True) -> tuple[float, float, str] | None:
    """A BOM-ish tolerance -> (lo_frac, hi_frac, how) or None.
    '1%' / '±1%' / '+-1%' / '10k 1% 0603' -> 0.01 both ways; '+80/-20%'
    -> (0.20, 0.80); a dielectric code -> its class tolerance; a bare number
    is a fraction (0.01) unless bare=False (a BOM value field, where '100'
    is the part's value)."""
    if spec is None or isinstance(spec, bool):
        return None
    if isinstance(spec, (int, float)):
        if not math.isfinite(spec) or spec < 0:
            raise ValueError(f"tolerance {spec!r} must be a finite fraction "
                             ">= 0")
        return float(spec), float(spec), "fraction"
    s = str(spec)
    m = _PCT_ASYM.search(s)
    if m:
        return float(m.group(2)) / 100, float(m.group(1)) / 100, "percent"
    m = _PCT.search(s)
    if m:
        t = float(m.group(1)) / 100
        return t, t, "percent"
    m = _DIEL.search(s)
    if m:
        code = m.group(1).upper().replace("COG", "C0G").replace("NPO", "NP0")
        lo, hi = DIELECTRIC_TOL[code]
        return lo, hi, f"dielectric {code}"
    if not bare:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return parse_spec(v)


def part_tolerance(kind: str, value_text: str = "", tol_text=None, *,
                   footprint: str = "", nom: float | None = None,
                   vdc: float | None = None, dist: str = "uniform",
                   name: str = "") -> Param | None:
    """The tolerance band of one part, from its BOM fields. kind R/C/L/V/I
    (FB counts as L); nom defaults to the value read from value_text.
    Returns None when no nominal can be read."""
    import engcalc
    kind = {"FB": "L"}.get(kind.upper(), kind.upper())
    if nom is None:
        nom = engcalc.parse_value(value_text)
    if nom is None:
        return None
    got = parse_spec(tol_text) if tol_text is not None else None
    source = f"tolerance field {tol_text!r}" if got else ""
    if got is None:
        got = parse_spec(value_text, bare=False) if value_text else None
        source = f"value field {value_text!r}" if got else ""
    assumed = False
    notes: list[str] = []
    if got is None and kind == "C":
        import mlcc
        cls = mlcc.classify(value_text, footprint)
        t = CAP_CLASS_TOL[cls["kind"]]
        got = (*DIELECTRIC_TOL.get(cls["dielectric"] or "", (t, t)), "")
        source = (f"{cls['kind']} {cls['dielectric'] or ''}".strip()
                  + (" (assumed)" if cls["assumed"] else ""))
        assumed = cls["assumed"]
    if got is None:
        t = DEFAULTS.get(kind, 0.0)
        got = (t, t, "")
        source = f"{kind} default {t:g} (assumed)"
        assumed = True
    lo_f, hi_f, _ = got
    p = make_param(name, nom, lo_f, hi_f, dist, source, assumed)
    if kind == "C" and vdc:
        import mlcc
        ce = mlcc.c_eff(nom, vdc, footprint=footprint, value=value_text)
        if ce["c_eff"] < nom:
            p.nom = ce["c_eff"]
            p.lo = ce["c_eff_low"] * (1 - lo_f)
            p.hi = ce["c_eff"] * (1 + hi_f)
            p.notes.append(f"DC bias {vdc:g} V: c_eff {ce['c_eff']:.4g} "
                           f"(low {ce['c_eff_low']:.4g}, {ce['curve']})")
    return p


def spec_param(name: str, kind: str, nom: float, spec, *,
               value_text: str = "", dist: str = "uniform") -> Param:
    """A Param from a sidecar/deck spec: number, string or dict
    {tol | lo + hi, dist, vdc, footprint, value}."""
    if isinstance(spec, dict):
        d = spec.get("dist", dist)
        if "lo" in spec or "hi" in spec:
            lo = float(spec.get("lo", spec.get("hi", 0)))
            hi = float(spec.get("hi", spec.get("lo", 0)))
            p = make_param(name, nom, lo, hi, d, "spec lo/hi")
        else:
            p = part_tolerance(kind, spec.get("value", value_text),
                               spec.get("tol"),
                               footprint=spec.get("footprint", ""), nom=nom,
                               vdc=spec.get("vdc"), dist=d, name=name)
        return p
    got = parse_spec(spec)
    if got is None:
        raise ValueError(f"{name}: tolerance {spec!r} does not read")
    return make_param(name, nom, got[0], got[1], dist, f"spec {spec!r}")



"""SPICE deck text: numbers, parameters, temperature, the measure check.

Parent: rendering a solver input from a template and a parameter point
Domains: analog, power, safety

In full: rendering a solver input from a template plus a parameter
point, and checking that every quantity asked for came back. Any solver
with text input and named outputs (an openEMS XML, an FEA script) needs the
same three steps; this module is the SPICE form.

    fmt(x)                    a float ngspice reads exactly (no 'M'/'meg' trap)
    render(body, params, temp, title)
                              .param lines + .temp ahead of the body; the
                              body uses {name} (ngspice's own expressions)
                              and {t_amb}, the temperature in deg C (an
                              instance parameter cannot read .temp; a
                              resistor that must stay at 27 C, a noise
                              stand-in, takes dtemp={27-t_amb})
    measure_names(text)       the .meas names a deck asks for (lower case)
    check_measures(text, result)
                              {"asked", "got", "missing"}: a measure that is
                              asked for and absent is an error, never a 0

Why .param and not text substitution: ngspice already evaluates {expr}, so a
parameter point stays one block of .param lines and the body never changes
between runs (a Monte Carlo deck differs only in its header).
"""
from __future__ import annotations

import math
import re

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# ngspice reserves these as functions or constants inside {expressions}
RESERVED = frozenset("""temp time hertz pi e boltz echarge kelvin planck
    abs sqrt sin cos tan exp ln log log10 min max limit pow pwr if
    int floor ceil nint sgn u uramp gauss agauss unif aunif""".split())


def fmt(x: float) -> str:
    """12 significant digits, digits or an exponent: 1e6 -> '1000000',
    1e-12 -> '1e-12', never '1M' (SPICE reads M as milli)."""
    x = float(x)
    if not math.isfinite(x):
        raise ValueError(f"not a finite number: {x!r}")
    if x == 0:
        return "0"
    s = f"{x:.12g}"
    return s


def check_param_name(name: str) -> str:
    if not _IDENT.match(name) or name.lower() in RESERVED:
        raise ValueError(f"bad SPICE parameter name {name!r}")
    return name


def render(body: str, params: dict | None = None, *, temp: float | None =
           None, title: str = "eng.sim bench") -> str:
    """A deck: title line, .param per parameter, .temp, then the body (with
    any title line of its own dropped) and a closing .end."""
    lines = [title.replace("\n", " ")]
    for k, v in (params or {}).items():
        lines.append(f".param {check_param_name(k)}={fmt(v)}")
    if temp is not None:
        if "t_amb" not in (params or {}):
            lines.append(f".param t_amb={fmt(temp)}")
        lines.append(f".temp {fmt(temp)}")
    b = body.strip("\n").splitlines()
    if b and b[0].startswith("*TITLE"):
        b = b[1:]
    b = [ln for ln in b if ln.strip().lower() != ".end"]
    return "\n".join(lines + b + [".end", ""])


_MEAS = re.compile(r"^\s*\.meas(?:ure)?\s+\w+\s+([A-Za-z_][\w.]*)", re.I | re.M)


def measure_names(text: str) -> list[str]:
    seen: list[str] = []
    for m in _MEAS.finditer(text):
        n = m.group(1).lower()
        if n not in seen:
            seen.append(n)
    return seen


def check_measures(text: str, result: dict) -> dict:
    asked = measure_names(text)
    got = result.get("measures") or {}
    return {"asked": len(asked), "got": sum(n in got for n in asked),
            "missing": [n for n in asked if n not in got]}

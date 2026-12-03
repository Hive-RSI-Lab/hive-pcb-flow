"""The calc registry: every calc is a pure function registered by name.

    @calc("buck", parent="energy balance of a switched inductor",
          source="TI SLVA477C eq 1-9; TPS54331 SLVS839H 8.2.2")
    def buck(vin_max, vout, iout, fsw, ...): -> dict of numbers

run(name, args) coerces string arguments through units.num (so "4k7" and
"1%" work), calls the function and checks every number it returns is
finite. describe() lists the calcs with their parameters, parent and
source, for a capability map or an agent choosing a calc.
"""
from __future__ import annotations

import inspect
import json
import math
from dataclasses import dataclass, field
from typing import Callable

from eng.units import num


@dataclass
class Calc:
    name: str
    fn: Callable
    parent: str
    source: str
    doc: str
    params: dict = field(default_factory=dict)   # name -> default or REQUIRED


REQUIRED = "<required>"
_CALCS: dict[str, Calc] = {}


def calc(name: str, *, parent: str, source: str):
    """Register a calc. parent names the general law it is a case of;
    source the worked example or document its test is pinned to."""
    def deco(fn):
        if name in _CALCS:
            raise ValueError(f"calc {name!r} registered twice")
        sig = inspect.signature(fn)
        params = {p.name: (REQUIRED if p.default is inspect._empty
                           else p.default) for p in sig.parameters.values()}
        _CALCS[name] = Calc(name, fn, parent, source,
                            inspect.cleandoc(fn.__doc__ or ""), params)
        return fn
    return deco


def _load() -> None:
    # importing the modules registers their calcs
    from eng.calcs import analog, digital, mech, power, protect  # noqa: F401


def names() -> list[str]:
    _load()
    return sorted(_CALCS)


def get(name: str) -> Calc:
    _load()
    if name not in _CALCS:
        raise KeyError(f"no calc {name!r}; known: {', '.join(sorted(_CALCS))}")
    return _CALCS[name]


def _coerce(v):
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, str):
        low = v.strip().lower()
        if low in ("true", "yes"):
            return True
        if low in ("false", "no"):
            return False
        try:
            return num(v)
        except ValueError:
            return v            # a word argument (kind: pptc)
    return v


def run(name: str, args: dict) -> dict:
    """Run a calc on a dict of arguments; the result is a dict of finite
    numbers (or booleans). Unknown or missing arguments raise TypeError,
    a bad value ValueError."""
    c = get(name)
    unknown = set(args) - set(c.params)
    if unknown:
        raise TypeError(f"{name}: unknown argument(s) {sorted(unknown)}; "
                        f"takes {list(c.params)}")
    missing = [p for p, d in c.params.items()
               if d is REQUIRED and p not in args]
    if missing:
        raise TypeError(f"{name}: missing argument(s) {missing}")
    out = c.fn(**{k: _coerce(v) for k, v in args.items()})
    if not isinstance(out, dict):
        out = {"value": out}
    for k, v in out.items():
        if isinstance(v, bool) or v is None or isinstance(v, str):
            continue
        if not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"{name}: result {k} = {v!r} is not finite")
    return out


def run_json(text: str) -> str:
    """{"calc": NAME, "args": {...}} in, {"calc", "args", "result"} or
    {"calc", "error"} out, both JSON."""
    req = json.loads(text)
    name = req.get("calc")
    try:
        res = run(name, req.get("args") or {})
        return json.dumps({"calc": name, "args": req.get("args") or {},
                           "result": res}, sort_keys=True)
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as e:
        return json.dumps({"calc": name, "error": str(e)})


def describe() -> list[dict]:
    """One dict per calc: name, params (default or "<required>"), parent,
    source, first line of the doc."""
    _load()
    return [{"name": c.name, "params": c.params, "parent": c.parent,
             "source": c.source, "doc": c.doc.split("\n")[0]}
            for c in sorted(_CALCS.values(), key=lambda c: c.name)]

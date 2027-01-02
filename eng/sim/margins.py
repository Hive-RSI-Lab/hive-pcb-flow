"""The room a limit needs over a predicted number, out of margins.yaml.

Parent: a safety factor on a model's output, set from its error on measurements

    room(kind)          1 + the kind's margin: a limit stands at least this
                        many times over the prediction
    degrees(kind)       the same for a phase margin, in degrees over its floor
    want(kind, limit)   the most the prediction may be under `limit` (a number,
                        or an expression of a block spec) for the pass to hold
    thin(kind, value, limit)  the same as a number, when `value` meets the
                        limit and lies past it, else None

margins.yaml says how each margin was found; MEASURED.md, "How much margin to
keep", shows the boards. A kind without a margin there has no room to give:
asking for one is a ValueError.
"""
from __future__ import annotations

import functools
from pathlib import Path

import yaml

MARGINS = Path(__file__).with_name("margins.yaml")


@functools.lru_cache(maxsize=None)
def _rule(kind: str, key: str) -> float:
    rule = yaml.safe_load(MARGINS.read_text("utf-8"))[kind]
    if rule.get(key) is None:
        raise ValueError(f"margins.yaml gives {kind} no {key}")
    return float(rule[key])


def room(kind: str) -> float:
    return 1 + _rule(kind, "margin")


def degrees(kind: str) -> float:
    return _rule(kind, "deg")


def want(kind: str, limit):
    k = room(kind)
    return f"({limit})/{k:g}" if isinstance(limit, str) else limit / k


def thin(kind: str, value: float, limit: float) -> float | None:
    most = want(kind, limit)
    return most if most < value <= limit else None

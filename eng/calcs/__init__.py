"""Deterministic engineering calcs, JSON-friendly: dict in, dict out.

  from eng.calcs import run, describe
  run("buck", {"vin_max": 28, "vout": 3.3, "iout": 3, "fsw": "570k"})

Modules by field: power, analog, protect, digital, mech. Each calc names
its general parent law and the worked example its test is pinned to.
"""
from eng.calcs._registry import (REQUIRED, calc, describe, get,  # noqa: F401
                                 names, run, run_json)

"""Block testbenches: a block's numbers in, a bench spec (eng.sim.bench) out.

Parent: a reduced-order model of a subsystem plus its stimulus

In full: a reduced-order model of a subsystem plus the stimulus that
exercises one property of it. Each module here is one block family; it
knows the physics and the usual pass bounds, nothing about the board the
numbers came from (the pcb-flow adapter is scripts/sim_blocks.py).

    regulator   buck / boost (averaged current mode) and LDO:
                start-up, load step, loop phase margin
    stage       op-amp stages and RC filters: response, noise, and the
                spread over tolerance and temperature
    protect     a clamp under IEC 61000-4-5 surge and 61000-4-2 ESD
    sequence    rails with enables and soft starts: order, gaps, PG

Every builder is `bench(p) -> spec`: p is a plain dict (keys in the
module's docstring), the spec runs with eng.sim.bench.run_bench. A value
the caller did not give and the model needs is filled with a stated
default and listed in spec["assumed"], so a result never hides a guess.

ledger_runner() runs a design ledger's "sim: <kind>" entries (eng.ledger
check and fill take it as sim_runner); flat_result() is its result shape.
"""
from __future__ import annotations

import importlib

KINDS = ("regulator", "stage", "protect", "sequence")


def bench(kind: str, p: dict) -> dict:
    if kind not in KINDS:
        raise ValueError(f"no block kind {kind!r}; have {sorted(KINDS)}")
    return importlib.import_module(f"eng.sim.blocks.{kind}").bench(p)



# ------------------------------------------------- the design ledger's runner

_NAME_KEYS = {"id", "input", "name", "ref", "topology", "kind", "mpn",
              "mode", "type"}


def flat_result(res: dict) -> dict:
    """A bench result as one flat dict a design ledger can hold and check:
    status, every nominal measure, and per bound <m>_min, <m>_max (worst
    case) and <m>_headroom (its margin, in the measure's units; a ledger
    checks every *_headroom against 0, so a broken bound is its finding).
    A bench that failed to run, or a bound whose measure did not come
    back, raises: the ledger reports that as a calc error."""
    if res.get("status") == "error":
        raise RuntimeError(res.get("error") or "the bench failed")
    out = {"status": res["status"]}
    out.update({k: v for k, v in (res.get("nominal") or {}).items()
                if isinstance(v, (int, float)) and not isinstance(v, bool)})
    lost = []
    for c in res.get("checks") or []:
        m = c["measure"]
        if c.get("min") is None or c.get("note"):
            lost.append(f"{m} ({c.get('note') or 'no value'})")
            continue
        out[f"{m}_min"], out[f"{m}_max"] = c["min"], c["max"]
        if c.get("margin") is not None:
            out[f"{m}_headroom"] = c["margin"]
    if lost:
        raise RuntimeError("no value for " + "; ".join(lost))
    if res.get("assumed"):
        out["assumed"] = list(res["assumed"])
    return out


def ledger_runner(*, solver=None, workers=None, timeout: float = 60.0,
                  num=None):
    """(name, args) -> flat result, for eng.ledger.check(sim_runner=...):
    a ledger entry "sim: regulator" with args p runs bench("regulator", p).
    num, when given (eng.units.num), reads top-level string values such as
    "22n"; strings under name keys (input, ref, ...) and those it cannot
    read stay strings."""
    from eng.sim.bench import run_bench

    def run(name: str, args: dict) -> dict:
        p = dict(args)
        if num is not None:
            for k, v in p.items():
                if isinstance(v, str) and k not in _NAME_KEYS:
                    try:
                        p[k] = num(v)
                    except ValueError:
                        pass
        return flat_result(run_bench(bench(name, p), solver=solver,
                                     workers=workers, timeout=timeout))
    return run

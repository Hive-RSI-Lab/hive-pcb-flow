"""eng.sim - the solver interface and the bench harness.

Parent: a numerical solver behind one interface (deck in, measures out)

In full: a numerical solver behind one interface (deck in, measures
and vectors out). ngspice is the circuit backend; field, FEA, thermal and
chip solvers register the same way later (Ladder D9).

    Solver protocol   name, kind, available() -> bool,
                      run(deck) -> {"status", "measures", "failed", ...},
                      run_many(decks) -> [result, ...] (one process, in order)
    register(solver)  add a backend; get(name) -> the solver
    run_parallel(solver, decks, workers) -> results in deck order, the decks
                      split over `workers` killable processes

The bench layer (bench.py) turns a bench spec into decks, runs them through
this interface and scores the results against bounds; blocks/ hold the
testbench generators (regulator, stage, protect, sequence). See
eng/sim/README.md.
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol, runtime_checkable


@runtime_checkable
class Solver(Protocol):
    name: str
    kind: str

    def available(self) -> bool: ...

    def run(self, deck, **kw) -> dict: ...

    def run_many(self, decks: list, **kw) -> list[dict]: ...


_SOLVERS: dict[str, Solver] = {}


def register(solver: Solver) -> Solver:
    _SOLVERS[solver.name] = solver
    return solver


def get(name: str = "ngspice") -> Solver:
    if name not in _SOLVERS and name == "ngspice":
        from eng.sim.ngspice import NgSpice
        register(NgSpice())
    if name not in _SOLVERS:
        raise KeyError(f"no solver {name!r}; registered: {sorted(_SOLVERS)}")
    return _SOLVERS[name]


def names() -> list[str]:
    get("ngspice")
    return sorted(_SOLVERS)


def default_workers() -> int:
    """$ENG_SIM_WORKERS, else half the CPUs (at least 1, at most 16)."""
    env = os.environ.get("ENG_SIM_WORKERS")
    if env and env.isdigit() and int(env) > 0:
        return int(env)
    return max(1, min(16, (os.cpu_count() or 2) // 2))


def run_parallel(solver: Solver, decks: list, *, workers: int | None = None,
                 min_chunk: int = 1, **kw) -> list[dict]:
    """Run decks over `workers` processes (contiguous chunks, so results come
    back in deck order). Each chunk is one solver.run_many call; a crash or a
    timeout in one chunk fails only that chunk's decks."""
    if not decks:
        return []
    workers = max(1, min(workers or default_workers(), len(decks)))
    size = max(min_chunk, -(-len(decks) // workers))
    chunks = [decks[i:i + size] for i in range(0, len(decks), size)]
    if len(chunks) == 1:
        return solver.run_many(chunks[0], **kw)
    with ThreadPoolExecutor(len(chunks)) as ex:
        parts = list(ex.map(lambda c: solver.run_many(c, **kw), chunks))
    return [r for part in parts for r in part]

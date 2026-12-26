"""Where each routing run of a board ended, so a run can say when another one
won't help (route_close, route_finish).

A run on its own can't tell: it starts from the last one's board, closes one or
two connections and stops, and that reads as progress. On one board the open
count went 65, 63, 61 and later 29, 29, 29 over a day of runs, each started
because the count had moved.

Each run adds a line to route_runs.jsonl beside the board: when, which board,
its placement and how many connections were open at the end. The lines beside
copies of the board in the folders next to it are read too, because a new run is
often given a new folder. A board is the same one while its file name and most of
its pads' nets are the same, so the count goes on when some parts moved between
two runs: moves that left as many open as before are worth saying too.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import geom

RUNS_FILE = "route_runs.jsonl"
STALL_SHARE = 0.10   # a run that ends this close to the one before moved nothing
STALL_RUNS = 2       # this many of those in a row, and the runs have stalled
SKETCH = 24          # pad hashes kept to tell a board by


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def board_id(pcb: Path) -> dict:
    """What tells this board and its placement from others: `pads`, the lowest
    SKETCH hashes of its pads with their nets (two boards share about as many
    of these as they share pads), and `placement`, a hash of where every pad
    is."""
    pads = geom.BoardGeom.from_file(pcb).pads_of()
    return {"board": pcb.name,
            "pads": sorted({_sha(f"{p.ref}.{p.number} {p.net}")
                            for p in pads})[:SKETCH],
            "placement": _sha("\n".join(sorted(
                f"{p.ref}.{p.number} {p.center[0]:.3f} {p.center[1]:.3f}"
                f" {sorted(p.layers)}" for p in pads)))}


def same_board(a: dict, b: dict) -> bool:
    shared = len(set(a["pads"]) & set(b["pads"]))
    return (a["board"] == b["board"]
            and 2 * shared >= max(len(a["pads"]), len(b["pads"])))


def stalled(counts: list[int]) -> bool:
    """The last STALL_RUNS runs each ended within STALL_SHARE of the run
    before them, with connections still open."""
    last = counts[-(STALL_RUNS + 1):]
    return (len(last) == STALL_RUNS + 1 and last[-1] > 0
            and all(abs(b - a) <= STALL_SHARE * a
                    for a, b in zip(last, last[1:])))


def past_runs(pcb: Path, board: dict) -> list[dict]:
    """The lines earlier runs of this board left, oldest first."""
    here = pcb.parent
    seen = {}   # a copied folder brings its lines along: count each once
    for path in {here / RUNS_FILE, *here.parent.glob(f"*/{RUNS_FILE}")}:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                run = json.loads(line)
                if same_board(run, board):
                    run["at"], run["open"] = float(run["at"]), int(run["open"])
                    seen[line] = run
            except (ValueError, KeyError, TypeError):
                continue   # a line cut short by a killed run
    return sorted(seen.values(), key=lambda run: run["at"])


def what_holds(left: int, shut_in: int) -> str:
    """Which review the open ones ask for (#1960): one shut in at its own pad
    by copper no run may move needs the parts or rules there changed; for the
    others it is what crosses their way, or a layer more."""
    shut_in = min(shut_in, left)
    far = left - shut_in
    out = ""
    if shut_in:
        out += (f" {shut_in} of the {left} can't leave their own pads: fixed"
                " copper right beside them shuts them in on every layer they"
                " have. Review the placement and the clearance rules there.")
    if far:
        out += ((f" The other {far} aren't" if shut_in else " None is")
                + " shut in at a pad by fixed copper: review what crosses"
                  " their way further out, and whether the board needs another"
                  " routing layer.")
    return out


def note_run(pcb: Path, board: dict, left: int, script: str,
             shut_in: int | None = None) -> dict:
    """Add a run that ended with `left` open, `shut_in` of them at their own
    pads (None when the run can't tell). Returns the facts to report:
    run_counts, what every run of this board ended with, and stalled, what to
    say when the runs have stalled (else None)."""
    run = {"at": round(time.time(), 3), "script": script, **board,
           "open": left}
    runs = past_runs(pcb, board) + [run]
    counts = [r["open"] for r in runs]
    facts = {"run_counts": counts, "stalled": None}
    try:
        with (pcb.parent / RUNS_FILE).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(run) + "\n")
    except OSError as exc:
        facts["run_counts_error"] = str(exc)[:200]
    if stalled(counts):
        last = runs[-(STALL_RUNS + 1):]
        ends = [str(r["open"]) for r in last]
        moved = len({r.get("placement") for r in last}) > 1
        facts["stalled"] = (
            f"Another run won't help: the last {len(ends)} runs of this board"
            f" ended with {', '.join(ends[:-1])} and {ends[-1]} open"
            + (", though parts moved between them. The next step is a bigger"
               " change to the placement," if moved else
               ". The next step is a change to the placement,")
            + " or to the nets and loops that cross where the open ones are."
              " Look at that part of the board first."
            + ("" if shut_in is None else what_holds(left, shut_in)))
    return facts

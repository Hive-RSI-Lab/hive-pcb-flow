#!/usr/bin/env python3
"""place_improve.py - make a finished placement better by itself, and keep only
what the judge scores better.

Every round moves the parts of the best board so far from several seeds at
once (place_anneal.py --refine-mm: small moves, turns and swaps that lower the
cost and land clear of everything), scores each result with place_judge.py,
and keeps the best one if it beats the board it started from. It stops when a
round finds nothing better, or after --rounds.

Better is: no judge's verdict is worse, and the total is lower. The total adds
every judge's value over its limit, and the wire length and the crossings each
over what the input board had. So a judge may give a little while it still
passes, if the rest gains more; `before` and `after` show each one.

The annealer's own cost never decides: it is a stand-in, the judge is the
check. Fixed parts (a BGA, a connector on the board edge) stay put, so on a
board built round them it can untangle wiring and little else.

CLI: place_improve.py BOARD.kicad_pcb [--constraints F] [--decoupling F]
       [--jobs 3] [--rounds 3] [--moves 14] [--seed 1] [--flips]
       [--best best.kicad_pcb] [--apply] [--out report.json]
The board file is only written with --apply; --best writes the winner beside it.
Exit: 0 (kept or nothing better found), 2 error.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "lib"))
import checklib  # noqa: E402

REACH_MM = (4.0, 2.0, 8.0)      # one per job in turn: near, nearer, far
RANK = {"pass": 0, "unjudged": 1, "fail": 2}
TIMEOUT_S = 1800
FAULT = 10.0


def total(rep: dict, start: dict) -> float:
    """Lower is better. Judges over their limits, wire and crossings over the
    start's. A judge whose limit is 0 counts faults: each one is worth more
    than all the wire a board could save."""
    s = sum(j["value"] / j["limit"] if j["limit"] else FAULT * j["value"]
            for j in rep["judges"].values()
            if j.get("value") is not None and j.get("limit") is not None)
    for k in ("wire_mm", "crossings_signal"):
        if start["facts"].get(k):
            s += rep["facts"][k] / start["facts"][k]
    return s


def worse(new: dict, old: dict) -> list[str]:
    """Judges whose verdict went down, or that still fail and by more."""
    out = []
    for name, o in old["judges"].items():
        n = new["judges"].get(name) or {"verdict": "unjudged"}
        if RANK[n["verdict"]] > RANK[o["verdict"]]:
            out.append(name)
        elif n["verdict"] == "fail" and (n.get("value") or 0) > (
                o.get("value") or 0):
            out.append(name)
    return out


def brief(rep: dict) -> dict:
    return {"verdict": rep["verdict"],
            **{k: rep["facts"].get(k) for k in ("wire_mm",
                                                "crossings_signal")},
            **{n: j.get("value") for n, j in rep["judges"].items()}}


def _call(script: str, *args) -> str:
    """Run a sibling script; -> its complaint, empty when it did its job."""
    r = subprocess.run([sys.executable, str(HERE / script), *map(str, args)],
                       capture_output=True, text=True, timeout=TIMEOUT_S)
    # 1 is "has findings": the caller reads the report for those
    return "" if r.returncode in (0, 1) else (r.stderr or r.stdout)[-400:]


def judge(pcb: Path, sidecars: list) -> dict:
    out = pcb.with_suffix(".judge.json")
    out.unlink(missing_ok=True)
    err = _call("place_judge.py", pcb, *sidecars, "--out", out)
    if err or not out.is_file():
        raise checklib.CheckError(f"place_judge on {pcb.name}: {err}")
    return json.loads(out.read_text(encoding="utf-8"))


def copy_board(src: Path, dst: Path) -> None:
    """The board and its .kicad_pro: without the project's net classes and
    drill floors place_judge leaves the escape score unjudged."""
    shutil.copy(src, dst)
    pro = src.with_suffix(".kicad_pro")
    if pro.is_file():
        shutil.copy(pro, dst.with_suffix(".kicad_pro"))


def attempt(board: Path, work: Path, sidecars: list, seed: int, reach: float,
            moves: int, flips: bool) -> dict:
    """One seed on its own copy -> {pcb, report} or {error}."""
    work.mkdir(parents=True)
    pcb = work / board.name
    copy_board(board, pcb)
    rep = work / "anneal.json"
    err = _call("place_anneal.py", "--pcb", pcb, *sidecars, "--out-dir",
                work / "ops", "--seed", seed, "--refine-mm", reach,
                "--moves-per-cluster", moves, "--candidates", 1,
                "--apply-best", "--allow-faults", "--out-report", rep,
                *([] if flips else ["--no-side-flips"]))
    row = {"seed": seed, "reach_mm": reach}
    if err or not rep.is_file():
        return row | {"error": err or "no report from place_anneal"}
    try:
        return row | {"pcb": pcb, "report": judge(pcb, sidecars)}
    except checklib.CheckError as exc:
        return row | {"error": str(exc)}


def improve(pcb: Path, sidecars: list, work: Path, *, jobs: int = 3,
            rounds: int = 3, moves: int = 14, seed: int = 1,
            flips: bool = False, tries=attempt, score=judge):
    """-> (best board, start report, best report, rows)."""
    first = work / pcb.name
    copy_board(pcb, first)
    start = cur = score(first, sidecars)
    best, rows = first, []
    for r in range(rounds):
        with ThreadPoolExecutor(jobs) as pool:
            got = list(pool.map(lambda k: tries(
                best, work / f"r{r + 1}-{k + 1}", sidecars,
                seed + r * jobs + k, REACH_MM[k % len(REACH_MM)], moves,
                flips), range(jobs)))
        ok = []
        for g in got:
            row = {"round": r + 1, "seed": g["seed"],
                   "reach_mm": g["reach_mm"], "kept": False}
            rows.append(row)
            if "error" in g:
                row["error"] = g["error"]
                continue
            row |= brief(g["report"])
            row["total"] = checklib.rnd(total(g["report"], start), 4)
            row["worse"] = worse(g["report"], cur)
            if not row["worse"]:
                ok.append((total(g["report"], start), len(ok), g, row))
        if all("error" in g for g in got):
            raise checklib.CheckError(f"every try failed: {got[0]['error']}")
        if not ok or min(ok)[0] >= total(cur, start) - 1e-6:
            break
        _t, _k, g, row = min(ok)
        row["kept"] = True
        best, cur = g["pcb"], g["report"]
    return best, start, cur, rows


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("pcb", type=Path)
    ap.add_argument("--constraints", type=Path)
    ap.add_argument("--decoupling", type=Path)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--moves", type=int, default=14,
                    help="moves tried per part, per seed")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--flips", action="store_true",
                    help="parts may change side")
    ap.add_argument("--best", type=Path, help="write the winner here")
    ap.add_argument("--apply", action="store_true",
                    help="write the winner over BOARD")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    if not a.pcb.is_file():
        raise checklib.CheckError(f"no board {a.pcb}")
    if min(a.jobs, a.rounds, a.moves) < 1:
        raise checklib.CheckError("--jobs, --rounds and --moves start at 1")
    sidecars = []
    for flag, given in (("constraints", a.constraints),
                        ("decoupling", a.decoupling)):
        p = given or a.pcb.parent / f"{flag}.json"
        if p.is_file():
            sidecars += [f"--{flag}", p.resolve()]
        elif given:
            raise checklib.CheckError(f"no {flag} file {p}")
    with tempfile.TemporaryDirectory(prefix="place-improve-") as tmp:
        best, start, end, rows = improve(
            a.pcb, sidecars, Path(tmp), jobs=a.jobs, rounds=a.rounds,
            moves=a.moves, seed=a.seed, flips=a.flips)
        kept = any(r["kept"] for r in rows)
        if kept:
            for dst in ([a.best] if a.best else []) + (
                    [a.pcb] if a.apply else []):
                shutil.copy(best, dst)
    return {"script": "place_improve", "status": "pass",
            "board": str(a.pcb), "improved": kept,
            "applied": bool(kept and a.apply),
            "total_before": checklib.rnd(total(start, start), 4),
            "total_after": checklib.rnd(total(end, start), 4),
            "before": brief(start), "after": brief(end), "tries": rows}, a.out


def main(argv=None) -> int:
    return checklib.cli_wrap("place_improve", lambda: run(argv))


if __name__ == "__main__":
    sys.exit(main())

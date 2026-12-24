#!/usr/bin/env python3
"""The usage estimate a board job posts before its first design step (goal-to-board G5a).

Step by step, the model each step plans to use and what past board jobs on
this Hive spent on that step. The steps are the full-run recipe's phases
(reference/recipes/full-run.md); each step's model is what the playbook's
spawn tiers give the roles that phase names (docs/playbook.md), so search and
lookups show a small model and design judgment a large one. The figures come
from past runs only, never a guess: a step no past job reached shows
"no data yet", and a Hive's first board job gets one sentence instead of a table.

Past runs are read from the Hive's run log (~/log.jsonl: each run's start
names its agent, thread and model; its end, the session's cost so far) and
from the boards' state.json, where `state.py set-phase` marks the agent,
thread and UTC time of each phase it sets. A run's cost is split over the
phases its agent set on that thread, by time. A run with no mark on its
thread, and a phase set before marks carried the agent, count toward no step.

    pcb-flow usage-estimate [--json]
        [--steps FILE]      the step list (default: the full-run recipe)
        [--usage FILE]      past usage as JSON lines {job, step, model, cost_usd}
                            instead of reading the run log and the boards
        [--log FILE]        the run log (default ~/log.jsonl)
        [--boards GLOB]...  the boards' state.json (default
                            ~/projects/*/boards/*/state.json and
                            $HWDE_BOARDS_ROOT/*/state.json)

stdlib only, no venv: it runs before `pcb-flow tools` has fetched anything.
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
RECIPE = HERE / "reference" / "recipes" / "full-run.md"
PLAYBOOK = HERE / "docs" / "playbook.md"
SMALL = ("haiku", "sonnet")


def read_steps(path: Path) -> list[dict]:
    """[{id, name, roles}] from a recipe's `- **P<n> Name**: ...` bullets (a
    bullet runs on to the next one), or from plain `P<n> Name` lines."""
    steps: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^- \*\*(P\d+) ([^*]+)\*\*", line) or re.match(r"^(P\d+)\s+(\S.*)$", line)
        if m:
            steps.append({"id": m.group(1), "name": m.group(2).strip(), "text": line})
        elif steps and line.startswith("  "):
            steps[-1]["text"] += " " + line.strip()
        elif line.startswith("## ") and steps:
            break
    for s in steps:
        s["roles"] = re.findall(r"`([a-z][a-z-]+)`", s.pop("text"))
    return steps


def read_tiers(path: Path) -> dict[str, str]:
    """role -> its first tier in the playbook's spawn table (`| opus/high | sim-analyst, fixer (...) |`)."""
    tiers: dict[str, str] = {}
    if not path.is_file():
        return tiers
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\| ([a-z]+/[a-z]+) \| (.+) \|$", line)
        if not m:
            continue
        body = re.sub(r"\([^)]*\)", "", m.group(2))
        for role in body.split(","):
            role = role.strip()
            if re.fullmatch(r"[a-z][a-z-]+", role):
                tiers.setdefault(role, m.group(1))
    return tiers


def plan_models(step: dict, tiers: dict[str, str]) -> str:
    models = []
    for r in step["roles"]:
        t = tiers.get(r)
        if t and t.split("/")[0] not in models:
            models.append(t.split("/")[0])
    if not models:
        return "the job's own run"
    return ", ".join(sorted(models, key=lambda m: (m in SMALL, m)))


def when(x) -> float | None:
    try:
        return dt.datetime.fromisoformat(str(x).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def read_runs(log: Path) -> list[dict]:
    """[{agent, thread, model, start, end, cost}] from the run log. A session's
    end carries its cost so far, so a run's own cost is how far that passed
    the session's highest earlier figure."""
    starts: dict[tuple, dict] = {}
    seen: dict[str, float] = {}
    runs: list[dict] = []
    if not log.is_file():
        return runs
    with log.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"event": "start"' not in line and '"event": "end"' not in line:
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            key = (e.get("name"), e.get("session") or e.get("pid"))
            if e.get("event") == "start":
                starts[key] = e
                continue
            s = starts.pop(key, None)
            cost = e.get("cost")
            if s is None or not isinstance(cost, (int, float)):
                continue
            sid = str(key[1])
            own = max(0.0, cost - seen.get(sid, 0.0)) if e.get("session") else float(cost)
            seen[sid] = max(seen.get(sid, 0.0), float(cost))
            a, b = when(s.get("at")), when(e.get("at"))
            if a is None or b is None or b < a:
                continue
            runs.append({"agent": e.get("name"), "thread": s.get("thread"), "model": s.get("model") or "?",
                         "start": a, "end": b, "cost": own})
    return runs


def read_marks(paths: list[Path]) -> dict[tuple, list[tuple]]:
    """(agent, thread) -> [(utc, phase, job)] from the boards' history: only
    phase marks that name their agent and thread (state.py set-phase)."""
    marks: dict[tuple, list[tuple]] = {}
    for p in paths:
        try:
            st = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        job = str(p.parent)
        for h in st.get("history") or []:
            if h.get("event") not in ("init", "phase") or not h.get("agent") or not h.get("thread"):
                continue
            t = when(h.get("utc"))
            if t is not None and h.get("phase"):
                marks.setdefault((h["agent"], h["thread"]), []).append((t, h["phase"], job))
    for v in marks.values():
        v.sort()
    return marks


def attribute(runs: list[dict], marks: dict[tuple, list[tuple]]) -> list[dict]:
    """Split each run's cost over the phases its agent was in on its thread,
    by time: [{job, step, model, cost_usd}]."""
    out: list[dict] = []
    for r in runs:
        ms = marks.get((r["agent"], r["thread"]))
        if not ms or r["end"] <= r["start"]:
            continue
        span = r["end"] - r["start"]
        cur = None
        for m in ms:
            if m[0] <= r["start"]:
                cur = m
        pieces = []
        t = r["start"]
        for m in ms:
            if r["start"] < m[0] < r["end"]:
                if cur:
                    pieces.append((cur, m[0] - t))
                cur, t = m, m[0]
        if cur:
            pieces.append((cur, r["end"] - t))
        for (_, phase, job), secs in pieces:
            if phase.startswith("P") and secs > 0:
                out.append({"job": job, "step": phase, "model": r["model"], "cost_usd": r["cost"] * secs / span})
    return out


def read_usage(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def estimate(steps: list[dict], tiers: dict[str, str], usage: list[dict]) -> dict:
    per: dict[str, dict[str, float]] = {}
    models: dict[str, set] = {}
    for u in usage:
        if not isinstance(u.get("cost_usd"), (int, float)):
            continue
        per.setdefault(u["step"], {}).setdefault(str(u.get("job")), 0.0)
        per[u["step"]][str(u.get("job"))] += float(u["cost_usd"])
        models.setdefault(u["step"], set()).add(str(u.get("model") or "?"))
    rows = []
    for s in steps:
        jobs = sorted(per.get(s["id"], {}).values())
        row = {"step": s["id"], "name": s["name"], "plan": plan_models(s, tiers), "jobs": len(jobs)}
        if jobs:
            row.update(typical=round(statistics.median(jobs), 2), low=round(jobs[0], 2), high=round(jobs[-1], 2),
                       past_models=sorted(models[s["id"]]))
        rows.append(row)
    known = [r for r in rows if r["jobs"]]
    return {"rows": rows, "total_typical": round(sum(r["typical"] for r in known), 2) if known else None,
            "steps_without_data": [r["step"] for r in rows if not r["jobs"]],
            "past_jobs": len({u.get("job") for u in usage})}


FIRST_JOB = ("This is the first circuit board job on this Hive, so there are no past jobs to work out its AI usage from. "
             "This job will be the first on record, and later ones will get figures from it.")


def table(est: dict) -> str:
    if est["total_typical"] is None:   # a new owner gets one sentence, not a page of empty rows
        return FIRST_JOB
    lines = ["Usage estimate for this board job, step by step (from this Hive's past board runs, "
             f"{est['past_jobs']} job{'s' if est['past_jobs'] != 1 else ''}):", "",
             "| Step | Model it plans | Past jobs | Typical | Range |", "|---|---|---|---|---|"]
    for r in est["rows"]:
        plan = r["plan"] + (f" (past runs: {', '.join(r['past_models'])})" if r["jobs"] else "")
        if r["jobs"]:
            lines.append(f"| {r['step']} {r['name']} | {plan} | {r['jobs']} | ${r['typical']:.2f} | ${r['low']:.2f} to ${r['high']:.2f} |")
        else:
            lines.append(f"| {r['step']} {r['name']} | {plan} | 0 | no data yet | |")
    lines.append("")
    nd = est["steps_without_data"]
    lines.append(f"Typical total ${est['total_typical']:.2f} over the steps with data"
                 + (f"; {len(nd)} step{'s' if len(nd) != 1 else ''} ({', '.join(nd)}) {'have' if len(nd) != 1 else 'has'} no data yet, so the whole job costs more."
                    if nd else "."))
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--steps", type=Path, default=RECIPE)
    ap.add_argument("--playbook", type=Path, default=PLAYBOOK)
    ap.add_argument("--usage", type=Path)
    ap.add_argument("--log", type=Path, default=Path.home() / "log.jsonl")
    ap.add_argument("--boards", action="append")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    steps = read_steps(a.steps)
    if not steps:
        print(f"usage-estimate: no steps in {a.steps}", file=sys.stderr)
        return 2
    if a.usage:
        usage = read_usage(a.usage)
    else:
        pats = a.boards or [str(Path.home() / "projects/*/boards/*/state.json")] + (
            [os.path.join(os.environ["HWDE_BOARDS_ROOT"], "*/state.json")] if os.environ.get("HWDE_BOARDS_ROOT") else [])
        paths = sorted({Path(p) for pat in pats for p in glob.glob(pat)})
        usage = attribute(read_runs(a.log), read_marks(paths))
    est = estimate(steps, read_tiers(a.playbook), usage)
    print(json.dumps(est, indent=1) if a.json else table(est))
    return 0


if __name__ == "__main__":
    sys.exit(main())

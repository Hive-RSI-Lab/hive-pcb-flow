#!/usr/bin/env python
"""design_bench.py - the design-stage bench: brief -> research -> architecture
-> parts -> schematic, timed and scored.

One command runs E2E briefs (tests/fixtures/stages/e2e/<brief>/brief.md)
through the full-run recipe's P0-P4 with a fresh agent, and prints per brief:

  wall_s          wall time from start to the agent's end (P0-P4)
  calc_share      share of R/L/C/F values a design-ledger calc backs (0 when
                  there is a netlist but no design ledger; null when the run
                  left no workspace or no netlist, so nothing was measured)
  sim_blocks      blocks simulated: distinct ids that ran (pass or finding)
                  in reports/sim_blocks.json, out of its coverage.blocks
                  (null with no such report)
  sim_benches     testbenches in kicad/sims with a bounds sidecar, and how
                  many pass when re-run here (sim_pass)
  seeded_catch    seeded-bug catch rate from pcb-flow-design-schem's bench
                  (scripts/seeded_bench.py in the benched checkout, run once;
                  null when the checkout has none; --seeded CMD overrides,
                  with {ws} and {flow} in it)

plus the quality guard (the E2E bench's electrical and cost categories, the
"no score loss" check) and where the time went (model vs tools, each
script of pcb-flow, subagents, web).

The agent never sees tests/ or holdout/: the run gets a copy of the checkout
without them, and HOME is a tmpfs (bwrap) with only the login, the tools,
pcb-flow's cache and the run folder bound in (so the original checkout is
hidden too when it lives under $HOME; --no-sandbox hides nothing). Scoring
uses the original checkout (the run's flow/ copy may have been edited by the
agent). No person answers: the agent
records its own choices with `state.py decision`, as an unattended run does.
The agent makes every design choice; the bench only times and scores.

CLI:
  design_bench.py run  BRIEF... [--model opus] [--out DIR] [--jobs N]
                       [--timeout S] [--flow CHECKOUT] [--no-sandbox]
  design_bench.py score RUN [--seeded CMD]   (re-score one finished run)
  design_bench.py table RUN... [--md]        (four numbers + guard per run)
  design_bench.py prompt BRIEF               (print the agent's prompt)

RUN is <out>/<brief>; it holds flow/ (the agent's copy of the checkout), boards/<board>/
(the workspace), events.jsonl (the agent's stream, each line stamped with the
time it arrived) and score.json. Exit 0 ok / 2 error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
E2E = ROOT / "tests/fixtures/stages/e2e"
HIDDEN = ("tests", "holdout", ".git", "__pycache__", ".pytest_cache")
# Values a calc must back (check_calcs.py's rule): resistors, inductors,
# capacitors and fuses; decoupling caps (kicad/decoupling.json) are exempt.
CALC_PREFIX = re.compile(r"^(R|RN|L|C|F)\d+$")

PROMPT = """You are running pcb-flow on a new board, unattended: no person will
answer, so make every choice yourself and record it (`pcb-flow state decision
...`), as the playbook says for unattended runs. Safety unknowns are recorded
PROVISIONAL.

The flow checkout is {flow} (`pcb-flow` is on PATH). Read {flow}/docs/playbook.md and
{flow}/reference/recipes/full-run.md, then run the full-run recipe for the
brief below from P0 Intake through P4 Schematic, with every P0-P4 step and
gate the recipe names (research, architecture with coverage, parts with the
library and datasheet screen, the schematic with its erc gate, netlist audit
and the fresh schematic reviewer, and the fix loop until P4's gates pass).
Spawn the role agents the recipe names (their prompts are in {flow}/agents/).
Create the workspace with `pcb-flow state init --workspace {boards}/{board}`
(board name `{board}`; $HWDE_BOARDS_ROOT is {boards}) and copy the brief into
its brief/. Stop when P4 is done: record `set-phase P5`
and end. Do not start placement or layout.

The brief:

{brief}
"""


def die(msg: str) -> None:
    print(json.dumps({"error": msg}))
    sys.exit(2)


def brief_path(name: str) -> Path:
    p = Path(name)
    if p.is_file():
        return p
    for cand in (E2E / name / "brief.md", E2E / name.removeprefix("e2e_") / "brief.md"):
        if cand.is_file():
            return cand
    die(f"no brief {name!r} (an E2E brief name or a brief.md path)")


def brief_name(name: str) -> str:
    p = Path(name)
    return p.parent.name if p.is_file() else name.removeprefix("e2e_")


def prompt_for(brief: Path, run: Path, board: str) -> str:
    return PROMPT.format(flow=run / "flow", board=board, boards=run / "boards",
                         brief=brief.read_text())


# ---------------------------------------------------------------- prepare

def prepare(run: Path, flow: Path, brief: Path) -> None:
    if run.exists():
        die(f"{run} exists: give a new --out")
    run.mkdir(parents=True)
    shutil.copytree(flow, run / "flow", symlinks=True,
                    ignore=shutil.ignore_patterns(*HIDDEN))
    for d in ("boards", "bin", "tmp", "login"):
        (run / d).mkdir()
    (run / "bin/pcb-flow").symlink_to(run / "flow/bin/pcb-flow")
    # The boards root is a repo, so a gate's --commit works as in a Hive.
    subprocess.run(["git", "init", "-q", str(run / "boards")], check=True)
    (run / "brief.md").write_text(brief.read_text())


def login_dir(run: Path, real: Path) -> Path:
    """A scratch login: the account's .claude.json, no CLAUDE.md, hooks or
    skills of the Hive's own (the agent runs pcb-flow, not the Hive)."""
    lg = run / "login"
    if (real / ".claude.json").is_file():
        shutil.copy2(real / ".claude.json", lg / ".claude.json")
    (lg / "settings.json").write_text(json.dumps(
        {"skipDangerousModePermissionPrompt": True}))
    (lg / ".credentials.json").touch()
    return lg


def sandbox(run: Path, real_login: Path) -> list[str]:
    home = Path.home()
    a = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
         "--tmpfs", str(home), "--tmpfs", "/tmp"]
    rw = [run, home / ".cache/hwde"]
    ro = [home / ".local/share/claude", home / ".local/bin/claude",
          home / ".local/bin/uv", home / ".local/share/uv"]
    tools = os.environ.get("HIVE_TOOLS")
    if tools and Path(tools).is_dir() and Path(tools).is_relative_to(home):
        ro.append(Path(tools))
    for p in rw:
        if p.exists():
            a += ["--bind", str(p), str(p)]
    for p in ro:
        if p.exists():
            a += ["--ro-bind", str(p), str(p)]
    # The real credentials bound rw, so a token refresh lands in the login.
    a += ["--bind", str(real_login / ".credentials.json"),
          str(run / "login/.credentials.json"),
          "--die-with-parent", "--chdir", str(run)]
    return a


def agent_env(run: Path) -> dict:
    home = Path.home()
    keep = ("LANG", "LC_ALL", "TERM", "USER", "LOGNAME", "HIVE_TOOLS",
            "HWDE_TOOLS_DIR")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update(
        HOME=str(home), TMPDIR=str(run / "tmp"),
        PATH=f"{run / 'bin'}:{home / '.local/bin'}:/usr/local/bin:/usr/bin:/bin",
        CLAUDE_CONFIG_DIR=str(run / "login"), HWDE_BOARDS_ROOT=str(run / "boards"),
        ENABLE_CLAUDEAI_MCP_SERVERS="false",
        # claude -p stops background subagents 10 min after the orchestrator's
        # last turn by default; a full run waits on long researchers and
        # reviewers, so wait for them (the bench timeout still bounds the run).
        CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS="0",
        GIT_AUTHOR_NAME="bench", GIT_AUTHOR_EMAIL="bench@localhost",
        GIT_COMMITTER_NAME="bench", GIT_COMMITTER_EMAIL="bench@localhost")
    return env


_live: set[int] = set()   # process groups of running agents (killed on exit)


def kill_group(p: subprocess.Popen) -> None:
    """Kill the agent and everything it started (its own process group)."""
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _on_signal(signum, _frame) -> None:
    for pg in list(_live):
        try:
            os.killpg(pg, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    os._exit(128 + signum)


def _pump(p: subprocess.Popen, ev, t0: float, state: dict) -> None:
    """Stamp each stream line with its arrival time; note a final success."""
    for line in p.stdout:
        ev.write(json.dumps({"t": round(time.monotonic() - t0, 3),
                             "line": line.rstrip("\n")}) + "\n")
        ev.flush()
        if '"type":"result"' in line.replace(" ", ""):
            try:
                res = json.loads(line)
                state["finished"] = (res.get("subtype") == "success"
                                     and not res.get("is_error"))
            except (ValueError, AttributeError):
                pass


def check_briefs(briefs: list[str], out: Path) -> None:
    """Fail before any agent starts: every brief exists, every run dir is new,
    and no two briefs share a run dir."""
    seen = set()
    for b in briefs:
        brief_path(b)
        name = brief_name(b)
        if name in seen or (out / name).exists():
            die(f"{out / name} exists or is named twice: give a new --out")
        seen.add(name)


def run_one(brief_arg: str, out: Path, flow: Path, model: str, timeout: int,
            use_sandbox: bool, seeded: str | None, claude: str = "claude") -> dict:
    brief = brief_path(brief_arg)
    name = brief_name(brief_arg)
    run = out / name
    board = re.sub(r"[^a-z0-9_]", "_", name.lower())
    prepare(run, flow, brief)
    real_login = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    login_dir(run, real_login)
    cmd = [claude, "-p", prompt_for(brief, run, board), "--model", model,
           "--output-format", "stream-json", "--verbose",
           "--permission-mode", "bypassPermissions",
           "--setting-sources", "user"]
    if use_sandbox:
        cmd = sandbox(run, real_login) + cmd
    meta = {"brief": name, "board": board, "model": model, "cmd": cmd[-9:],
            "sandbox": use_sandbox, "flow": str(flow), "flow_commit": git_head(flow),
            "start": time.time()}
    t0 = time.monotonic()
    status = "ok"
    state = {"finished": False}  # the last result line said success
    with open(run / "events.jsonl", "w") as ev, open(run / "agent.err", "w") as err:
        # Its own process group, so a timeout or the bench's own exit takes
        # the agent's tools and subagents with it.
        p = subprocess.Popen(cmd, cwd=run, env=agent_env(run), text=True,
                             stdout=subprocess.PIPE, stderr=err,
                             start_new_session=True)
        _live.add(p.pid)
        reader = threading.Thread(target=_pump, args=(p, ev, t0, state), daemon=True)
        reader.start()
        try:
            # The deadline holds even while the agent prints nothing (waiting
            # on a background subagent, say).
            p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            status = "timeout"
        wall = time.monotonic() - t0
        kill_group(p)  # leftovers of a finished run, or the timed-out agent
        p.wait()
        _live.discard(p.pid)
        reader.join(timeout=60)
    # With background subagents, claude -p sometimes ends on SIGTERM just
    # after its final success result; the run itself finished. In the
    # sandbox bwrap reports that as exit 143.
    sigterm = (-signal.SIGTERM, 128 + signal.SIGTERM)
    if status == "ok" and p.returncode != 0 and not (
            p.returncode in sigterm and state["finished"]):
        status = f"exit {p.returncode}"
    meta.update(wall_s=round(wall, 1), status=status, exit=p.returncode)
    (run / "run.json").write_text(json.dumps(meta, indent=1))
    try:
        return score(run, seeded, flow)
    except (Exception, SystemExit) as e:  # noqa: BLE001 - keep the other briefs' table
        out_ = {"brief": name, "status": status, "model": model,
                "flow_commit": meta["flow_commit"], "wall_s": meta["wall_s"],
                "score_error": f"{type(e).__name__}: {e}"[-400:]}
        (run / "score.json").write_text(json.dumps(out_, indent=1))
        return out_


def git_head(path: Path) -> str | None:
    """The checkout's commit; None when PATH is not a repo's top (a copy
    inside some other repo would report that repo's commit)."""
    top = subprocess.run(["git", "-C", str(path), "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True).stdout.strip()
    if not top or Path(top).resolve() != Path(path).resolve():
        return None
    r = subprocess.run(["git", "-C", str(path), "rev-parse", "--short", "HEAD"],
                       capture_output=True, text=True)
    return r.stdout.strip() or None


# ---------------------------------------------------------------- score

def workspace(run: Path) -> Path | None:
    boards = [d for d in (run / "boards").iterdir() if (d / "state.json").is_file()] \
        if (run / "boards").is_dir() else []
    meta = json.loads((run / "run.json").read_text()) if (run / "run.json").is_file() else {}
    for d in boards:
        if d.name == meta.get("board"):
            return d
    return boards[0] if len(boards) == 1 else None


def phase_times(ws: Path, start: float) -> dict:
    """Seconds from the run's start to each recorded phase, from state.json."""
    from datetime import datetime
    try:
        hist = json.loads((ws / "state.json").read_text()).get("history", [])
    except (OSError, ValueError):
        return {}
    out = {}
    for h in hist:
        if isinstance(h, dict) and h.get("event") in ("phase", "init") and h.get("phase"):
            try:
                ts = datetime.fromisoformat(str(h["ts"]).replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
            out.setdefault(h["phase"], round(ts - start, 1))
    return out


def netlist_refs(ws: Path) -> list[str]:
    nets = sorted((ws / "kicad").glob("*.net")) if (ws / "kicad").is_dir() else []
    own = ws / "kicad" / f"{ws.name}.net"
    path = own if own.is_file() else (nets[0] if len(nets) == 1 else None)
    if not path:
        return []
    return sorted(set(re.findall(r'\(comp\s+\(ref\s+"?([^")\s]+)', path.read_text())))


def netlist_path(ws: Path) -> Path | None:
    nets = sorted((ws / "kicad").glob("*.net")) if (ws / "kicad").is_dir() else []
    own = ws / "kicad" / f"{ws.name}.net"
    return own if own.is_file() else (nets[0] if len(nets) == 1 else None)


def calc_share_gate(ws: Path, flow: Path) -> dict | None:
    """calc_share from pcb-flow-design-calcs' own gate (scripts/check_calcs.py
    in the benched checkout), so the bench and the gate agree on which
    parts need a calc. None when that checkout has no such gate."""
    if not (flow / "scripts/check_calcs.py").is_file():
        return None
    net, led = netlist_path(ws), ws / "design"
    has = (led / "calcs.yaml").is_file() or any((led / "calcs.d").glob("*.yaml"))
    if not net:
        return {"required": None, "backed": 0, "share": None, "ledger": has,
                "error": "no netlist"}
    if not has:
        return {"required": None, "backed": 0, "share": 0.0, "ledger": False}
    dec = ws / "kicad/decoupling.json"
    out = ws / "reports/bench-calcs.json"
    out.parent.mkdir(exist_ok=True)
    out.unlink(missing_ok=True)  # never read a stale report as this run's
    # --ledger is the design/ folder: the gate joins calcs.yaml (architect)
    # and calcs.d/<sheet>.yaml (one per parallel schematic-block writer).
    cmd = [str(flow / "bin/pcb-flow"), "check_calcs", "--netlist", str(net),
           "--ledger", str(led), "--out", str(out)] + (["--decoupling", str(dec)] if dec.is_file() else [])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    try:
        rep = json.loads(out.read_text())
    except (OSError, ValueError):
        return {"required": None, "backed": 0, "share": None, "ledger": True,
                "error": (r.stderr or r.stdout)[-300:]}
    sm = rep.get("summary") or (rep.get("facts") or {}).get("summary") or {}
    req, n = sm.get("required"), sm.get("backed_by_calc") or 0
    return {"required": req, "backed": n, "by_sim": sm.get("backed_by_sim"),
            "share": round(n / req, 3) if req else None, "ledger": True, "via": "check_calcs"}


def calc_share(ws: Path, flow: Path | None = None) -> dict:
    gate = calc_share_gate(ws, flow) if flow else None
    if gate is not None:
        return gate
    refs = netlist_refs(ws)
    if not refs:
        return {"required": None, "backed": 0, "share": None,
                "ledger": (ws / "design/calcs.yaml").is_file(), "error": "no netlist"}
    dec = set()
    try:
        d = json.loads((ws / "kicad/decoupling.json").read_text())
        items = d if isinstance(d, list) else (d.get("associations") or d.get("caps")
                                                 or d.get("decoupling") or [])
        for it in items:
            r = (it.get("cap") or it.get("ref") or it.get("refdes")) if isinstance(it, dict) else it
            if isinstance(r, str):
                dec.add(r)
    except (OSError, ValueError, AttributeError):
        pass
    need = [r for r in refs if CALC_PREFIX.match(r) and r not in dec]
    backed: set[str] = set()
    ledger = ws / "design/calcs.yaml"
    files = ([ledger] if ledger.is_file() else []) + sorted((ws / "design/calcs.d").glob("*.yaml"))
    for f in files:
        try:
            import yaml
            doc = yaml.safe_load(f.read_text()) or {}
        except Exception:  # noqa: BLE001 - a broken ledger backs nothing
            doc = {}
        entries = doc.get("entries", []) if isinstance(doc, dict) else doc
        for e in entries if isinstance(entries, list) else []:
            if not isinstance(e, dict) or not (e.get("calc") or e.get("sim")):
                continue
            for target in (e.get("sets") or {}):
                backed.add(str(target).split(".")[0])
    hit = [r for r in need if r in backed]
    return {"required": len(need), "backed": len(hit),
            "share": round(len(hit) / len(need), 3) if need else None,
            "ledger": bool(files)}


def sim_blocks(ws: Path, flow: Path) -> dict:
    sims = ws / "kicad/sims"
    benches = sorted(p for p in sims.glob("*.cir")
                     if p.with_suffix(".bounds.json").is_file()) if sims.is_dir() else []
    out = {"blocks": None, "benches": len(benches), "pass": None}
    # eng/sim's per-workspace report (pcb-flow/sim-blocks/1): a block ran
    # when its status is pass or finding; coverage.blocks is the denominator.
    rep = ws / "reports/sim_blocks.json"
    if rep.is_file():
        try:
            doc = json.loads(rep.read_text())
            ran = {b.get("id") for b in doc.get("blocks") or []
                   if isinstance(b, dict) and b.get("status") in ("pass", "finding")}
            out.update(blocks=len(ran), of=(doc.get("coverage") or {}).get("blocks"))
        except (ValueError, AttributeError):
            out["error"] = "unreadable reports/sim_blocks.json"
    if benches:
        r = subprocess.run([str(flow / "bin/pcb-flow"), "sim_run", "--dir", str(sims)],
                           capture_output=True, text=True, timeout=1800)
        try:
            rep = json.loads(r.stdout)
            tbs = rep.get("testbenches") or []
            out["pass"] = sum(1 for t in tbs if isinstance(t, dict) and t.get("status") == "pass")
        except (ValueError, AttributeError):
            out["error"] = (r.stderr or r.stdout)[-300:]
    return out


def quality(ws: Path, brief: str) -> dict:
    """E2E electrical + cost (the guard: no score loss), scored from the full
    checkout this script lives in (it has the hidden bounds)."""
    if not (E2E / brief).is_dir():
        return {"skipped": "not an E2E brief"}
    r = subprocess.run([str(ROOT / "bin/pcb-flow"), "bench", "--stage", "E2E",
                        "--fixture", f"e2e_{brief}", "--artifact", str(ws)],
                       capture_output=True, text=True, timeout=1800)
    try:
        rep = json.loads(r.stdout)
    except ValueError:
        return {"error": (r.stderr or r.stdout)[-400:]}
    e2e = rep.get("e2e") or {}
    cats = e2e.get("categories") or {}
    return {"electrical": cats.get("electrical"), "cost": cats.get("cost"),
            "eebench_equiv": e2e.get("eebench_equiv")}


def time_breakdown(run: Path, wall: float) -> dict:
    """Where the time went, from the stamped stream: each tool call's span is
    from the assistant turn that asked for it to the result that answered,
    or, for a background call (a background subagent or shell), to its
    task_notification when that comes later. Top-level spans are merged
    (parallel calls overlap) into tool_s; the rest of the wall is the
    orchestrator's own model time."""
    started: dict[str, tuple[float, str, str | None]] = {}
    spans: list[list] = []          # [start, end, label, parent]
    done: dict[str, list] = {}      # tool_use_id -> its span
    notified: dict[str, float] = {}  # tool_use_id -> task_notification time
    result = {}
    path = run / "events.jsonl"
    if not path.is_file():
        return {}
    for raw in path.open():
        try:
            rec = json.loads(raw)
            msg = json.loads(rec["line"])
        except (ValueError, KeyError):
            continue
        if not isinstance(msg, dict):
            continue
        t = rec["t"]
        parent = msg.get("parent_tool_use_id")
        if msg.get("type") == "result":
            result = msg
        if msg.get("type") == "system" and msg.get("subtype") == "task_notification":
            tid = msg.get("tool_use_id")
            if tid in done:
                done[tid][1] = max(done[tid][1], t)
            elif tid:
                notified[tid] = t
            continue
        m = msg.get("message")
        content = m.get("content") if isinstance(m, dict) else None
        if not isinstance(content, list):
            continue
        for c in content:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "tool_use" and c.get("id"):
                started[c["id"]] = (t, label(c), parent)
            elif c.get("type") == "tool_result" and c.get("tool_use_id") in started:
                tid = c["tool_use_id"]
                s, lab, par = started.pop(tid)
                span = [s, max(t, notified.pop(tid, t)), lab, par]
                spans.append(span)
                done[tid] = span
    by: dict[str, float] = {}
    top = []
    for s, e, lab, par in spans:
        key = lab if par is None else "sub:" + lab
        by[key] = round(by.get(key, 0) + e - s, 1)
        if par is None:
            top.append((s, e))
    merged, cur = 0.0, None
    for s, e in sorted(top):
        if cur and s <= cur[1]:
            cur[1] = max(cur[1], e)
        else:
            if cur:
                merged += cur[1] - cur[0]
            cur = [s, e]
    if cur:
        merged += cur[1] - cur[0]
    usage = result.get("usage") or {}
    return {"tool_s": round(merged, 1), "model_s": round(max(wall - merged, 0), 1),
            "by_tool": dict(sorted(by.items(), key=lambda kv: -kv[1])[:40]),
            "turns": result.get("num_turns"), "cost_usd": result.get("total_cost_usd"),
            "tokens_out": usage.get("output_tokens"),
            "result": (result.get("result") or "")[-600:]}


def label(c: dict) -> str:
    name = c.get("name", "?")
    inp = c.get("input") or {}
    if name == "Bash":
        cmd = inp.get("command", "")
        m = re.search(r"pcb-flow\s+([\w-]+)", cmd) or re.search(r"scripts/([\w-]+)\.py", cmd)
        return f"Bash:{m.group(1)}" if m else "Bash"
    if name in ("Agent", "Task"):
        return f"{name}:{inp.get('subagent_type') or inp.get('description', '')[:30]}"
    return name


SEEDED_AUTO = "{flow}/bin/pcb-flow seeded_bench run --per-op 3 --workers 4 --brief"
_seeded_memo: dict = {}
_seeded_lock = threading.Lock()  # parallel briefs share one seeded run


def seeded_rate(ws: Path, flow: Path, cmd: str | None = "auto") -> dict | None:
    """The schematic bench's seeded-bug catch rate. CMD is a shell template
    with {ws} (the P4 workspace) and/or {flow} (the benched checkout); it
    prints JSON with `caught` and `seeded` (or `rate`), and `false`. "auto"
    runs pcb-flow-design-schem's seeded_bench when the checkout has it; that
    bench scores the review tooling on the errata corpus, so it is one number
    per checkout and runs once per process."""
    if cmd == "auto":
        cmd = SEEDED_AUTO if (flow / "scripts/seeded_bench.py").is_file() else None
    if not cmd:
        return None
    full = cmd.format(ws=ws, flow=flow)
    with _seeded_lock:
        if full not in _seeded_memo:
            _seeded_memo[full] = _seeded_run(full)
        return _seeded_memo[full]


def _seeded_run(full: str) -> dict:
    r = subprocess.run(full, shell=True, capture_output=True, text=True, timeout=7200)
    try:
        rep = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        rep = None
    if not isinstance(rep, dict):
        # seeded_bench exits 2 with no JSON when the errata corpus is missing
        return {"rate": None, "error": (r.stderr or r.stdout)[-300:]}
    rate = rep.get("rate")
    if rate is None and rep.get("seeded") and isinstance(rep.get("caught"), (int, float)):
        rate = round(rep["caught"] / rep["seeded"], 3)
    return {"rate": rate, **{k: rep.get(k) for k in ("caught", "seeded", "false")}}


def score(run: Path, seeded: str | None = "auto", flow: Path | None = None) -> dict:
    """Score a finished run with the checkout it was run from (run.json's
    flow; its copy in RUN/flow for runs that predate that field), so the
    agent's edits to its copy cannot change the score, and the seeded bench
    runs once per checkout."""
    meta = json.loads((run / "run.json").read_text())
    if flow is None:
        flow = Path(meta["flow"]) if meta.get("flow") and Path(meta["flow"]).is_dir() \
            else run / "flow"
    ws = workspace(run)
    out = {"brief": meta["brief"], "status": meta["status"], "model": meta["model"],
           "flow_commit": meta.get("flow_commit"), "wall_s": meta["wall_s"],
           "workspace": str(ws) if ws else None}
    if ws:
        st = json.loads((ws / "state.json").read_text())
        out["reached"] = st.get("phase")
        out["phases"] = phase_times(ws, meta["start"])
        out["calc"] = calc_share(ws, flow)
        out["sim"] = sim_blocks(ws, flow)
        out["seeded"] = seeded_rate(ws, flow, seeded)
        out["quality"] = quality(ws, meta["brief"])
    out["time"] = time_breakdown(run, meta["wall_s"])
    (run / "score.json").write_text(json.dumps(out, indent=1))
    return out


# ---------------------------------------------------------------- table

def row(s: dict) -> dict:
    calc = s.get("calc")
    sim = s.get("sim") or {}
    q = s.get("quality") or {}
    seed = s.get("seeded") or {}
    t = s.get("time") or {}
    return {"brief": s["brief"], "status": s["status"], "reached": s.get("reached"),
            "wall_min": round(s["wall_s"] / 60, 1) if s.get("wall_s") is not None else None,
            "calc_share": calc.get("share") if calc else None,
            "sim_blocks": sim.get("blocks"), "sim_of": sim.get("of"),
            "sim_benches": sim.get("benches"), "sim_pass": sim.get("pass"),
            "seeded_catch": seed.get("rate"),
            "electrical": q.get("electrical"), "cost": q.get("cost"),
            "model_min": round((t.get("model_s") or 0) / 60, 1),
            "tool_min": round((t.get("tool_s") or 0) / 60, 1),
            "usd": t.get("cost_usd")}


def table(runs: list[Path], md: bool) -> None:
    rows = []
    for r in runs:
        if not r.is_dir():
            continue  # a shell glob over the out dir also matches <brief>.log
        p = r / "score.json"
        if not p.is_file():
            die(f"{r}: no score.json (run `design_bench.py score {r}`)")
        rows.append(row(json.loads(p.read_text())))
    if not md:
        print(json.dumps(rows, indent=1))
        return
    cols = list(rows[0]) if rows else []
    print("| " + " | ".join(cols) + " |")
    print("|" + "---|" * len(cols))
    for r in rows:
        print("| " + " | ".join("—" if r[c] is None else str(r[c]) for c in cols) + " |")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("briefs", nargs="+")
    r.add_argument("--model", default="opus")
    r.add_argument("--out", default=None)
    r.add_argument("--jobs", type=int, default=1)
    r.add_argument("--timeout", type=int, default=4 * 3600)
    r.add_argument("--flow", default=str(ROOT))
    r.add_argument("--no-sandbox", action="store_true")
    r.add_argument("--seeded", default="auto")
    r.add_argument("--claude", default="claude", help="the agent CLI (tests)")
    s = sub.add_parser("score")
    s.add_argument("run")
    s.add_argument("--seeded", default="auto")
    t = sub.add_parser("table")
    t.add_argument("runs", nargs="+")
    t.add_argument("--md", action="store_true")
    p = sub.add_parser("prompt")
    p.add_argument("brief")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        out = Path(a.out or Path(os.environ.get("TMPDIR", "/tmp")) /
                   f"design-bench-{time.strftime('%m%d-%H%M%S')}").resolve()
        out.mkdir(parents=True, exist_ok=True)
        flow = Path(a.flow).resolve()
        check_briefs(a.briefs, out)
        # GNU timeout / heavy signal only the bench's own group: take the
        # agents (each in a group of its own) down with it.
        old = {sig: signal.signal(sig, _on_signal) for sig in (signal.SIGTERM, signal.SIGINT)}
        try:
            with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as ex:
                futs = [ex.submit(run_one, b, out, flow, a.model, a.timeout,
                                  not a.no_sandbox, a.seeded, a.claude) for b in a.briefs]
                scores = [f.result() for f in futs]
        finally:
            for sig, h in old.items():
                signal.signal(sig, h)
        table([out / s["brief"] for s in scores], md=True)
        print(f"\nruns in {out}")
    elif a.cmd == "score":
        print(json.dumps(score(Path(a.run), a.seeded), indent=1))
    elif a.cmd == "table":
        table([Path(x) for x in a.runs], a.md)
    elif a.cmd == "prompt":
        b = brief_path(a.brief)
        print(prompt_for(b, Path("$RUN"), brief_name(a.brief)))
    return 0


if __name__ == "__main__":
    sys.exit(main())

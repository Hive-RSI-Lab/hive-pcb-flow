#!/usr/bin/env python
"""design_bench.py - the design-stage bench: brief -> research -> architecture
-> parts -> schematic, timed and scored.

One command runs E2E briefs (tests/fixtures/stages/e2e/<brief>/brief.md)
through the full-run recipe's P0-P4 with a fresh agent, and prints per brief:

  wall_s          wall time from start to the agent's end (P0-P4)
  calc_share      share of R/L/C/F values a design-ledger calc backs (0 when
                  there is a netlist but no design ledger; null when the run
                  left no workspace or no netlist, so nothing was measured)
  sim_blocks      blocks simulated: distinct ids that ran and judged something
                  both in the agent's reports/sim_blocks.json and in a re-run
                  of the checkout's sim_blocks here (--no-fetch, sandboxed),
                  out of coverage.blocks; null with no such report or no
                  adapter to re-run (sim_claimed: the agent's own count)
  sim_benches     testbenches in kicad/sims with a bounds sidecar, and how
                  many pass when re-run here (sim_pass)
  sim_guard       ok / miss / n/a: a board with a regulator, an op-amp or
                  comparator, or an analog input (thermistor, ADC/AIN pin) is
                  due a simulation, so the run must have spawned sim-analyst
                  and left a testbench or a sim_blocks report (sim_due lists
                  the parts; null with no netlist). A miss is a coverage
                  loss, so a faster run with one is not a speed win.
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
agent), in the same sandbox with only the run writable, since it runs the
agent's own files (sim decks); score_commit records that checkout's HEAD.
No person answers: the agent
records its own choices with `state.py decision`, as an unattended run does.
The agent makes every design choice; the bench only times and scores.

CLI:
  design_bench.py run  BRIEF... [--model opus] [--out DIR] [--jobs N]
                       [--timeout S] [--flow CHECKOUT] [--no-sandbox] [--min-login S]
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
sys.path.insert(0, str(SCRIPTS))          # netlist_audit, read lazily
sys.path.insert(0, str(SCRIPTS / "lib"))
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


def _bwrap_base() -> list[str]:
    """/ read-only, HOME and /tmp empty, and a pid namespace of its own: when
    bwrap goes, the kernel kills everything in it, tool shells that left the
    agent's process group (Claude runs each in a session of its own) too."""
    return ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
            "--tmpfs", str(Path.home()), "--tmpfs", "/tmp", "--unshare-pid",
            "--die-with-parent"]


def check_hidden(*paths: Path) -> None:
    """The sandbox hides HOME and /tmp only: a checkout or out dir elsewhere
    would show the agent tests/, holdout/ and the other briefs' runs."""
    home = Path.home().resolve()
    for p in paths:
        p = p.resolve()
        if not (p.is_relative_to(home) or p.is_relative_to("/tmp")):
            die(f"{p} is outside $HOME and /tmp, which the sandbox hides: "
                "move it under $HOME, or pass --no-sandbox")


def sandbox(run: Path, real_login: Path) -> list[str]:
    home = Path.home()
    a = _bwrap_base()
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
          str(run / "login/.credentials.json"), "--chdir", str(run)]
    return a


def score_sandbox(run: Path, *checkouts: Path) -> list[str]:
    """Scoring runs the agent's own files (its .cir decks, which may carry a
    .control `shell` line): the run read-write, the checkouts and tools
    read-only, nothing else of HOME. Empty when bwrap is missing."""
    if not shutil.which("bwrap"):
        return []
    home = Path.home()
    a = _bwrap_base()
    ro = [*checkouts, home / ".local/bin/uv", home / ".local/share/uv",
          home / ".cache/uv", home / ".cache/hwde"]
    tools = os.environ.get("HIVE_TOOLS")
    if tools and Path(tools).is_dir():
        ro.append(Path(tools))
    for p in ro:
        if p.exists() and Path(p).is_relative_to(home):
            a += ["--ro-bind", str(p), str(p)]
    # Last, so no read-only parent above masks it.
    return a + ["--bind", str(run), str(run), "--chdir", str(run)]


def model_pins() -> dict:
    """The Hive's model-alias pins (ANTHROPIC_DEFAULT_<ALIAS>_MODEL, the
    pattern claude itself reads): the run's claude and the helpers it spawns
    resolve `opus`, `fable` and the rest as the Hive routes them (playbook
    "Spawn tiers"), not by the CLI's built-in aliases. run.json records them,
    since the same `--model opus` can mean a different model per Hive."""
    return {k: v for k, v in os.environ.items()
            if re.fullmatch(r"ANTHROPIC_DEFAULT_[A-Z]+_MODEL", k)}


def agent_env(run: Path) -> dict:
    home = Path.home()
    keep = ("LANG", "LC_ALL", "TERM", "USER", "LOGNAME", "HIVE_TOOLS",
            "HWDE_TOOLS_DIR")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update(model_pins())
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


# Running children (agents and scoring jobs), each the leader of a session
# of its own: pid -> the env marker its tools inherit (or None). Killed on a
# timeout and when the bench itself is stopped.
_live: dict[int, str | None] = {}
_live_lock = threading.Lock()


def _proc_table() -> dict[int, list[int]]:
    kids: dict[int, list[int]] = {}
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/stat", errors="replace") as f:
                ppid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        kids.setdefault(ppid, []).append(int(d))
    return kids


def _marked(marker: str) -> list[int]:
    """Our processes whose environment carries MARKER (KEY=VALUE): a tool
    shell that left the tree (setsid, a double fork) still inherits it."""
    out, me, want = [], os.getuid(), marker.encode()
    for d in os.listdir("/proc"):
        if not d.isdigit() or int(d) == os.getpid():
            continue
        try:
            if os.stat(f"/proc/{d}").st_uid != me:
                continue
            with open(f"/proc/{d}/environ", "rb") as f:
                if want in f.read().split(b"\0"):
                    out.append(int(d))
        except OSError:
            continue
    return out


def _signal(pid: int, sig: int) -> None:
    try:
        os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def kill_tree(pid: int, marker: str | None = None, alive: bool = True) -> None:
    """Kill PID, its process group, every descendant, and every process
    carrying MARKER in its environment. Members are stopped first, until no
    new one shows up, so none can fork its way out. ALIVE false: PID is
    already reaped (its number may be reused), so only the marker counts."""
    if alive:
        _signal(pid, signal.SIGSTOP)
    seen: set[int] = set()
    for _ in range(10):
        kids, todo, found = _proc_table(), [pid] if alive else [], []
        while todo:
            for c in kids.get(todo.pop(), []):
                found.append(c)
                todo.append(c)
        new = [c for c in found + (_marked(marker) if marker else [])
               if c not in seen and c != os.getpid()]
        if not new:
            break
        for c in new:
            _signal(c, signal.SIGSTOP)
        seen.update(new)
    if alive:
        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        seen.add(pid)
    for c in seen:
        _signal(c, signal.SIGKILL)


def _on_signal(signum, _frame) -> None:
    # A worker may be between Popen and registering it: wait for it a little
    # (the lock is never held across a blocking call).
    got = _live_lock.acquire(timeout=5)
    try:
        for pid, marker in list(_live.items()):
            kill_tree(pid, marker)
    finally:
        if got:
            _live_lock.release()
    os._exit(128 + signum)


def _install_handlers() -> dict:
    """GNU timeout and heavy signal only the bench's own group: take the
    agents and scoring jobs (each in a session of its own) down with it."""
    return {sig: signal.signal(sig, _on_signal) for sig in (signal.SIGTERM, signal.SIGINT)}


def run_cmd(cmd, timeout: float, shell: bool = False, sb: list[str] | None = None,
            run: Path | None = None) -> subprocess.CompletedProcess:
    """subprocess.run for scoring jobs: a session of its own, registered so a
    stopped bench kills it, and on a timeout the whole tree is killed (not
    only the wrapper) before TimeoutExpired is raised. SB: a score_sandbox
    prefix (TMPDIR then points into RUN, the one writable place)."""
    env = None
    if sb:
        cmd = sb + (["sh", "-c", cmd] if shell else list(cmd))
        shell = False
        (run / "tmp").mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, TMPDIR=str(run / "tmp"))
    with _live_lock:
        p = subprocess.Popen(cmd, shell=shell, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, errors="replace",
                             start_new_session=True, env=env)
        _live[p.pid] = None
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(p.pid)
        p.communicate()
        raise
    finally:
        with _live_lock:
            _live.pop(p.pid, None)
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def _pump(p: subprocess.Popen, ev, t0: float, state: dict) -> None:
    """Stamp each stream line with its arrival time; note a final success.
    Keeps draining stdout whatever goes wrong, so the agent never blocks on
    a full pipe."""
    for line in p.stdout:
        try:
            ev.write(json.dumps({"t": round(time.monotonic() - t0, 3),
                                 "line": line.rstrip("\n")}) + "\n")
            ev.flush()
        except (OSError, ValueError) as e:
            state.setdefault("write_error", str(e))
        if '"type":"result"' in line.replace(" ", ""):
            try:
                res = json.loads(line)
                if isinstance(res, dict) and res.get("type") == "result":
                    state["finished"] = (res.get("subtype") == "success"
                                         and not res.get("is_error"))
            except ValueError:
                pass


def check_login(real_login: Path, need_s: float) -> None:
    """Fail before any agent starts when the login's token ends inside the run:
    a sandboxed agent can't renew it ("this login reached its time limit and
    cannot be renewed"), so the run dies mid-flow with no timing. A login with
    no expiry (an API key) passes."""
    try:
        cred = json.loads((real_login / ".credentials.json").read_text())
        exp = float(cred["claudeAiOauth"]["expiresAt"]) / 1000
    except (OSError, ValueError, KeyError, TypeError):
        return
    left = exp - time.time()
    if left < need_s:
        die(f"the login's token ends in {left / 3600:.1f} h, under the {need_s / 3600:.1f} h"
            " these runs need: start a fresh session (it renews the token) or lower --min-login")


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
    """Run and score one brief. Never raises: a run that could not start or
    finish leaves run.json and score.json with the error as its status, so
    the other briefs' table still prints."""
    name = brief_name(brief_arg)
    run = out / name
    try:
        return _run_one(brief_arg, out, flow, model, timeout, use_sandbox,
                        seeded, claude)
    except Exception as e:  # noqa: BLE001 - keep the other briefs' table
        err = f"error: {type(e).__name__}: {e}"[-400:]
        run.mkdir(parents=True, exist_ok=True)
        meta_p = run / "run.json"
        meta = json.loads(meta_p.read_text()) if meta_p.is_file() else {}
        if not meta.get("status"):
            meta.update(brief=name, model=model, flow=str(flow), status=err,
                        wall_s=meta.get("wall_s"))
            meta_p.write_text(json.dumps(meta, indent=1))
        out_ = {"brief": name, "status": meta["status"], "model": model,
                "wall_s": meta.get("wall_s"), "score_error": err}
        (run / "score.json").write_text(json.dumps(out_, indent=1))
        return out_


def _run_one(brief_arg: str, out: Path, flow: Path, model: str, timeout: int,
             use_sandbox: bool, seeded: str | None, claude: str) -> dict:
    brief = brief_path(brief_arg)
    name = brief_name(brief_arg)
    run = out / name
    board = re.sub(r"[^a-z0-9_]", "_", name.lower())
    prepare(run, flow, brief)
    real_login = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    login_dir(run, real_login)
    try:
        cmd = [claude, "-p", prompt_for(brief, run, board), "--model", model,
               "--output-format", "stream-json", "--verbose",
               "--permission-mode", "bypassPermissions",
               "--setting-sources", "user"]
        if use_sandbox:
            cmd = sandbox(run, real_login) + cmd
        meta = {"brief": name, "board": board, "model": model, "model_pins": model_pins(),
                "cmd": cmd[-9:],
                "sandbox": use_sandbox, "flow": str(flow), "flow_commit": git_head(flow),
                "start": time.time()}
        t0 = time.monotonic()
        status = "ok"
        state = {"finished": False}  # the last result line said success
        env = agent_env(run)
        # Every tool the agent starts inherits this, also one in a session of its
        # own (Claude runs each Bash command so), which the process group misses.
        marker = f"HWDE_BOARDS_ROOT={env['HWDE_BOARDS_ROOT']}"
        with open(run / "events.jsonl", "w") as ev, open(run / "agent.err", "w") as err:
            # A session of its own, registered under the lock so a signal that
            # stops the bench between Popen and here cannot miss it.
            with _live_lock:
                p = subprocess.Popen(cmd, cwd=run, env=env, text=True, errors="replace",
                                     stdout=subprocess.PIPE, stderr=err,
                                     start_new_session=True)
                _live[p.pid] = marker
            reader = threading.Thread(target=_pump, args=(p, ev, t0, state), daemon=True)
            reader.start()
            try:
                # The deadline holds even while the agent prints nothing (waiting
                # on a background subagent, say).
                p.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                status = "timeout"
            wall = time.monotonic() - t0
            # Leftovers of a finished run, or the timed-out agent and its tools.
            # On a timeout the agent is still unreaped here, so its tree is whole;
            # the sandbox's pid namespace and the marker catch the rest.
            kill_tree(p.pid, marker, alive=p.returncode is None)
            p.wait()
            with _live_lock:
                _live.pop(p.pid, None)
            reader.join(timeout=60)
    finally:
        # the copy of the account's identity goes with the run's end;
        # the login's transcripts stay for reading the run
        (run / "login" / ".claude.json").unlink(missing_ok=True)
    if state.get("write_error"):
        meta["events_error"] = state["write_error"]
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
                "score_error": f"{type(e).__name__}: {e}"[-400:],
                "time": time_breakdown(run, meta["wall_s"])}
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


def calc_share_gate(ws: Path, flow: Path, sb: list[str] | None = None) -> dict | None:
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
    r = run_cmd(cmd, 600, sb=sb, run=ws)
    try:
        rep = json.loads(out.read_text())
    except (OSError, ValueError):
        return {"required": None, "backed": 0, "share": None, "ledger": True,
                "error": (r.stderr or r.stdout)[-300:]}
    sm = rep.get("summary") or (rep.get("facts") or {}).get("summary") or {}
    req, n = sm.get("required"), sm.get("backed_by_calc") or 0
    return {"required": req, "backed": n, "by_sim": sm.get("backed_by_sim"),
            "share": round(n / req, 3) if req else None, "ledger": True, "via": "check_calcs"}


def calc_share(ws: Path, flow: Path | None = None, sb: list[str] | None = None) -> dict:
    gate = calc_share_gate(ws, flow, sb) if flow else None
    if gate is not None:
        return gate
    refs = netlist_refs(ws)
    if not refs:
        return {"required": None, "backed": 0, "share": None,
                "ledger": (ws / "design/calcs.yaml").is_file()
                or any((ws / "design/calcs.d").glob("*.yaml")), "error": "no netlist"}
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


def _ran_blocks(path: Path) -> tuple[set, int | None]:
    """The ids of the blocks that ran and judged something in a
    pcb-flow/sim-blocks/1 report, and its coverage.blocks. A "reported"
    block counts when it has judged checks too: an LDO's load step is only
    ever reported or a finding, beside a voltage that is judged."""
    doc = json.loads(path.read_text())
    ran = {b.get("id") for b in doc.get("blocks") or []
           if isinstance(b, dict) and (
               b.get("status") in ("pass", "finding")
               or b.get("status") == "reported" and b.get("checks"))}
    return ran, (doc.get("coverage") or {}).get("blocks")


def sim_blocks(ws: Path, flow: Path, sb: list[str] | None = None) -> dict:
    sims = ws / "kicad/sims"
    benches = sorted(p for p in sims.glob("*.cir")
                     if p.with_suffix(".bounds.json").is_file()) if sims.is_dir() else []
    out = {"blocks": None, "benches": len(benches), "pass": None}
    # eng/sim's per-workspace report (pcb-flow/sim-blocks/1): a block ran
    # when it judged something (_ran_blocks); coverage.blocks is the denominator.
    # The agent's workspace wrote it, so the count is only what both it and
    # a re-run here from the same netlist say ran (`claimed` is its own).
    rep = ws / "reports/sim_blocks.json"
    if rep.is_file():
        try:
            ran, of = _ran_blocks(rep)
            out.update(claimed=len(ran), of=of)
        except (ValueError, AttributeError, OSError):
            out["error"] = "unreadable reports/sim_blocks.json"
            ran = None
        again = ws / "reports/bench-sim_blocks.json"
        again.unlink(missing_ok=True)
        if ran is not None and (flow / "scripts/sim_blocks.py").is_file():
            r = run_cmd([str(flow / "bin/pcb-flow"), "sim_blocks", "--workspace", str(ws),
                         "--no-fetch", "--out", str(again)], 1800, sb=sb, run=ws)
            try:
                ran2, of2 = _ran_blocks(again)
                out.update(blocks=len(ran & ran2), of=of2 if of2 is not None else of)
            except (ValueError, AttributeError, OSError):
                out["error"] = "sim_blocks re-run: " + (r.stderr or r.stdout)[-300:]
    if benches:
        r = run_cmd([str(flow / "bin/pcb-flow"), "sim_run", "--dir", str(sims)], 1800,
                    sb=sb, run=ws)
        try:
            rep = json.loads(r.stdout)
            tbs = rep.get("testbenches") or []
            out["pass"] = sum(1 for t in tbs if isinstance(t, dict) and t.get("status") == "pass")
        except (ValueError, AttributeError):
            out["error"] = (r.stderr or r.stdout)[-300:]
    return out


def quality(ws: Path, brief: str, sb: list[str] | None = None) -> dict:
    """E2E electrical + cost (the guard: no score loss), scored from the full
    checkout this script lives in (it has the hidden bounds)."""
    if not (E2E / brief).is_dir():
        return {"skipped": "not an E2E brief"}
    r = run_cmd([str(ROOT / "bin/pcb-flow"), "bench", "--stage", "E2E",
                 "--fixture", f"e2e_{brief}", "--artifact", str(ws)], 1800, sb=sb, run=ws)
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
    roles: set[str] = set()         # role agents (agents/*.md) spawned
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
                if c.get("name") in ("Agent", "Task"):
                    r = role(c.get("input") or {})
                    if r:
                        roles.add(r)
            elif c.get("type") == "tool_result" and c.get("tool_use_id") in started:
                tid = c["tool_use_id"]
                s, lab, par = started.pop(tid)
                span = [s, max(t, notified.pop(tid, t)), lab, par]
                spans.append(span)
                done[tid] = span
    # Calls still open when the stream ended (a timeout, a killed agent) ran
    # to the end of the run; counted as model time they would skew it.
    for s, lab, par in started.values():
        spans.append([s, max(s, wall), lab, par])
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
            "roles": sorted(roles),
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


_ROLE_RE = re.compile(r"`([a-z][\w-]*)` role agent|agents/([a-z][\w-]*)\.md")


def role(inp: dict) -> str | None:
    """The agents/*.md role a spawn runs: its subagent_type when that names one,
    else the role its prompt names ("the pcb-flow `sim-analyst` role agent",
    or the agents/<role>.md it is told to read)."""
    st = inp.get("subagent_type")
    if st and st not in ("general-purpose", "Explore", "Plan"):
        return st
    m = _ROLE_RE.search((inp.get("prompt") or "")[:600])
    return (m.group(1) or m.group(2)) if m else None


# A board with one of these is due a simulation (sim_guard). Pin names, as
# netlist_audit reads a regulator or an amplifier: a converter pin, or an
# input and an output supply pin (LDO VIN/VOUT); two amplifier inputs; an
# ADC/AIN pin or a thermistor. Passives, diodes and connectors never count.
_PASSIVE_REF = re.compile(r"^(R|RN|C|L|FB|F|D|LED|TP|JP|SJ|H|MH|J|P|CN|X|SW|K|Y|NT)\d")
_CONVERTER_PIN = re.compile(r"^(SW\d*|LX\d*|FB\d*|VFB|BOOT|BST)$")
_SUPPLY_IN_PIN = re.compile(r"^(P?VIN\d*|IN\d?)$")
_SUPPLY_OUT_PIN = re.compile(r"^(VOUT\d*|OUT\d?)$")
_ADC_PIN = re.compile(r"(^|[/_])(ADC\d*|AIN\d*)(_|\d|$)", re.I)
_THERMISTOR = re.compile(r"NTC|thermistor", re.I)
# an analog net by its name (a sensor off-board on a connector: the divider
# and filter on the board are the front end)
_ANALOG_NET = re.compile(r"(^|[/_])(NTC|PTC|THERM\w*|TEMP|ADC\d*|AIN\d*|"
                         r"[IV]?SENSE|[IV]?SNS|VMON|IMON)(\d|[_+-]|$)", re.I)


def analog_content(ws: Path) -> dict | None:
    """{regulator|amplifier|analog_input: [refs]} for the board's fitted
    parts; None when there is no netlist to read."""
    path = netlist_path(ws)
    if not path:
        return None
    import netlist_audit  # noqa: PLC0415 - sexpdata: only the venv has it
    from netlist_audit import _AMP_IN_RE  # noqa: PLC0415
    nl = netlist_audit.parse_netlist(path)
    pins: dict[str, set] = {}
    for members in nl["nets"].values():
        for m in members:
            if m.get("ref") and m.get("pinfunction"):
                pins.setdefault(m["ref"], set()).add(str(m["pinfunction"]).upper())
    due: dict[str, list] = {}
    for ref, comp in sorted(nl["components"].items()):
        if comp.get("dnp"):
            continue
        text = " ".join(str(x) for x in (comp.get("value"), comp.get("libdesc"),
                                         *(comp.get("libsource") or ())) if x)
        if re.match(r"^(TH|RT|NTC)\d", ref) or (ref[:1] == "R" and _THERMISTOR.search(text)):
            due.setdefault("analog_input", []).append(ref)
            continue
        if _PASSIVE_REF.match(ref):
            continue
        ps = pins.get(ref, set())
        if any(_CONVERTER_PIN.match(p) for p in ps) or (
                any(_SUPPLY_IN_PIN.match(p) for p in ps)
                and any(_SUPPLY_OUT_PIN.match(p) for p in ps)):
            due.setdefault("regulator", []).append(ref)
        if sum(1 for p in ps if _AMP_IN_RE.match(p)) >= 2:
            due.setdefault("amplifier", []).append(ref)
        if any(_ADC_PIN.search(p) for p in ps):
            due.setdefault("analog_input", []).append(ref)
    for net, members in sorted(nl["nets"].items()):
        rc = sorted({m["ref"] for m in members if re.match(r"^(R|C)\d", m.get("ref") or "")
                     and not nl["components"].get(m["ref"], {}).get("dnp")})
        if rc and _ANALOG_NET.search(net):
            due.setdefault("analog_input", []).append(f"{net.lstrip('/')}({','.join(rc)})")
    return due


def sim_guard(ws: Path, sim: dict, roles: list | None) -> dict:
    """ok when a board due a simulation got one (sim-analyst spawned, and a
    testbench or a sim_blocks report left), miss when it did not, n/a when
    nothing on it is due; status null with no netlist. roles None (no
    stream) judges on the artifacts alone."""
    due = analog_content(ws)
    if due is None:
        return {"status": None}
    spawned = None if roles is None else "sim-analyst" in roles
    simulated = bool(sim.get("benches")) or bool(sim.get("claimed"))
    status = "n/a" if not due else (
        "ok" if simulated and spawned is not False else "miss")
    return {"status": status, "due": due, "spawned": spawned, "simulated": simulated}


SEEDED_AUTO = "{flow}/bin/pcb-flow seeded_bench run --per-op 3 --workers 4 --brief"
_seeded_memo: dict = {}
_seeded_locks: dict[str, threading.Lock] = {}  # one per command: parallel
_seeded_guard = threading.Lock()               # briefs share one seeded run


def seeded_rate(ws: Path, flow: Path, cmd: str | None = "auto") -> dict | None:
    """The schematic bench's seeded-bug catch rate. CMD is a shell template
    with {ws} (the P4 workspace) and/or {flow} (the benched checkout); it
    prints JSON with `caught` and `seeded` (or `rate`), `false` and `info`
    (info notes on the clean boards, counted apart from false). "auto"
    runs pcb-flow-design-schem's seeded_bench when the checkout has it; that
    bench scores the review tooling on the errata corpus, so it is one number
    per checkout and runs once per process."""
    if cmd == "auto":
        cmd = SEEDED_AUTO if (flow / "scripts/seeded_bench.py").is_file() else None
    if not cmd:
        return None
    full = cmd.format(ws=ws, flow=flow)
    with _seeded_guard:
        lock = _seeded_locks.setdefault(full, threading.Lock())
    with lock:
        if full not in _seeded_memo:
            try:
                _seeded_memo[full] = _seeded_run(full)
            except Exception as e:  # noqa: BLE001 - one try per command, not per brief
                _seeded_memo[full] = {"rate": None, "error": f"{type(e).__name__}: {e}"[-300:]}
        return _seeded_memo[full]


def _seeded_run(full: str) -> dict:
    r = run_cmd(full, 7200, shell=True)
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
    return {"rate": rate, **{k: rep.get(k) for k in ("caught", "seeded", "false", "info")}}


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
    # The scoring checkout as it is now (a re-score may postdate flow_commit).
    out = {"brief": meta["brief"], "status": meta["status"], "model": meta["model"],
           "flow_commit": meta.get("flow_commit"), "score_commit": git_head(flow),
           "wall_s": meta["wall_s"], "workspace": str(ws) if ws else None}
    # The agent's files run in scoring too (sim decks): sandbox it as the run was.
    sb = score_sandbox(run, flow, ROOT) if meta.get("sandbox", True) else []
    if ws:
        st = _measure(lambda: json.loads((ws / "state.json").read_text()))
        out["reached"] = st.get("phase")
        out["phases"] = _measure(phase_times, ws, meta["start"])
        out["calc"] = _measure(calc_share, ws, flow, sb)
        out["sim"] = _measure(sim_blocks, ws, flow, sb)
        out["seeded"] = _measure(seeded_rate, ws, flow, seeded)
        out["quality"] = _measure(quality, ws, meta["brief"], sb)
    out["time"] = _measure(time_breakdown, run, meta["wall_s"] or 0)
    if ws:
        sim = out["sim"] if "error" not in out["sim"] else {}
        out["sim_guard"] = _measure(sim_guard, ws, sim, out["time"].get("roles"))
    (run / "score.json").write_text(json.dumps(out, indent=1))
    return out


def _measure(fn, *args) -> dict:
    """One measure's failure (a timeout, a crash) is its own error, not the
    loss of the brief's other numbers."""
    try:
        return fn(*args)
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"[-300:]}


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
            "sim_blocks": sim.get("blocks"), "sim_claimed": sim.get("claimed"),
            "sim_of": sim.get("of"),
            "sim_benches": sim.get("benches"), "sim_pass": sim.get("pass"),
            "sim_guard": (s.get("sim_guard") or {}).get("status"),
            "seeded_catch": seed.get("rate"),
            "electrical": q.get("electrical"), "cost": q.get("cost"),
            "model_min": None if t.get("model_s") is None else round(t["model_s"] / 60, 1),
            "tool_min": None if t.get("tool_s") is None else round(t["tool_s"] / 60, 1),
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
    r.add_argument("--min-login", type=float, default=5400,
                   help="seconds of token life each serial round of runs needs")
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
        if not a.no_sandbox:
            check_hidden(flow, ROOT, out)
            rounds = -(-len(a.briefs) // max(1, a.jobs))
            check_login(Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude")),
                        a.min_login * rounds)
        old = _install_handlers()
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
        old = _install_handlers()
        try:
            print(json.dumps(score(Path(a.run), a.seeded), indent=1))
        finally:
            for sig, h in old.items():
                signal.signal(sig, h)
    elif a.cmd == "table":
        table([Path(x) for x in a.runs], a.md)
    elif a.cmd == "prompt":
        b = brief_path(a.brief)
        print(prompt_for(b, Path("$RUN"), brief_name(a.brief)))
    return 0


if __name__ == "__main__":
    sys.exit(main())

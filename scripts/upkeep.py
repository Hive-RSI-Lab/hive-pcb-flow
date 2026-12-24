#!/usr/bin/env python
"""upkeep.py - the run's last step: leave the tools better than you found them.

Every run that designs a board also improves the tools it used. Before the
run closes, its orchestrator fixes or generalises a tool that was wrong, too
narrow or clumsy for this board, builds the tool it wished it had (or files
it as a gap issue), and files the lesson. reference/upkeep.md has the
step; this script drafts the record and checks it.

  draft   write <ws>/log/upkeep.json if there is none: tools_used filled in
          from the `script` of every report under <ws>/reports, the
          LEARNINGS.md headings as they stand (`learnings_at_draft`, so
          check can tell a new lesson from an old one), the rest empty for
          the run to fill. Never overwrites.
  check   exit 1 until the record is complete (the run-closing check).

The record, <ws>/log/upkeep.json:
  {"tools_used": ["check_irdrop", "eng.calcs:i2c_pullup", ...],
   "improved": [{"tool": "check_irdrop", "what": "one line: what changed",
                 "ref": "the PR: #N, owner/repo#N or its URL"}],
   "wished":   [{"tool": "the tool this board needed and had to do by hand",
                 "why": "what it would have caught or saved",
                 "status": "built | filed", "ref": "built: the PR; filed: the issue"}],
   "lessons":  ["the heading of a LEARNINGS.md entry this run wrote"],
   "learnings_at_draft": ["headings that were there before; draft writes it"],
   "improved_none": "why no tool needed fixing (only with improved empty)",
   "wished_none": "why nothing was missing (only with wished empty)"}

check fails when: the record is missing or not JSON; tools_used is empty;
improved and wished are BOTH empty (a board taught the tools nothing: say
which tool you fixed or which you wished for); an empty list has no
`*_none` reason of 20 characters or more; an entry lacks a field, has a
`what` or `why` under 20 characters, or a status other than built or
filed; an improved tool is neither in tools_used nor in the capability map
(you improve a tool you used); a ref is not a GitHub issue or PR (#N,
owner/repo#N or its github.com URL; a bare #N is in
Hive-RSI-Lab/hive-pcb-flow; a commit or any other URL is refused), does
not exist, is the wrong kind (improved and built take a PR, filed takes an
issue), or was opened more than 7 days before the draft; lessons is empty,
there is no `learnings_at_draft` (start the record with draft), or a lesson
is not exactly a `## ` heading of the workspace LEARNINGS.md that was not
there at draft time.

Warnings, which do not fail: a tools_used name the capability map
(eng/CAPABILITIES.md) does not know (a board may have used a script of its
own, which is exactly what the gap miner wants to see); a ref that could not
be looked up (gh missing, offline, or --offline); a record with no readable
`ts` (a ref's age is not checked).

Refs are looked up with `gh api` against GitHub. This is a check that the
step was done, not proof of its quality: the playbook's review of the run
is what judges the fix. Partial runs (single-stage verbs) have no upkeep
step and no check.

CLI: upkeep.py draft --workspace W [--out F]
     upkeep.py check --workspace W [--out F] [--offline]
JSON to stdout or --out. Exit 0 ok, 1 incomplete, 2 error.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
SCRIPT = "upkeep"
RECORD = Path("log") / "upkeep.json"
STATUSES = ("built", "filed")
GH_URL = re.compile(r"^https://github\.com/([\w.-]+)/([\w.-]+)/"
                    r"(issues|pull)/(\d+)(?:[/?#]\S*)?$")
SHORT_REF = re.compile(r"^(?:([\w.-]+/[\w.-]+))?#(\d+)$")
DEFAULT_REPO = "Hive-RSI-Lab/hive-pcb-flow"
RECENT_DAYS = 7     # a ref opened this long before the draft still counts
MIN_REASON = 20     # characters: a reason, not a shrug
NOT_TOOLS = {"gate", "verify_all"}   # wrappers; the checks they ran are listed


def used_from_reports(ws: Path) -> list[str]:
    seen = set()
    for p in sorted((ws / "reports").rglob("*.json")) if (ws / "reports").is_dir() else []:
        try:
            d = json.loads(p.read_text(errors="replace"))
        except (OSError, ValueError):
            continue
        s = d.get("script") if isinstance(d, dict) else None
        if isinstance(s, str) and s and s not in NOT_TOOLS:
            seen.add(s)
        for name in ((d.get("checks") or {}) if isinstance(d, dict) else {}):
            if isinstance(name, str):
                seen.add(name)
    return sorted(seen)


def known_tools() -> set[str] | None:
    """Tool ids in the committed map, or None when there is no map."""
    cap = ROOT / "eng" / "CAPABILITIES.md"
    try:
        text = cap.read_text(errors="replace")
    except OSError:
        return None
    return set(re.findall(r"^\| `([^`]+)` \|", text, re.M))


def headings(ws: Path) -> list[str]:
    p = ws / "LEARNINGS.md"
    try:
        text = p.read_text(errors="replace")
    except OSError:
        return []
    return [ln[3:].strip() for ln in text.splitlines() if ln.startswith("## ")]


def gh_path(ref: str) -> str | None:
    """The `gh api` path of a GitHub issue or PR ref, or None if it is not one.
    Issues and PRs share the issues endpoint, so a PR number resolves."""
    m = GH_URL.match(ref)
    if m:
        owner, repo, _kind, num = m.groups()
        return f"repos/{owner}/{repo}/issues/{num}"
    m = SHORT_REF.match(ref)
    if m:
        return f"repos/{m.group(1) or DEFAULT_REPO}/issues/{m.group(2)}"
    return None


def gh_lookup(path: str) -> tuple[str, dict | None]:
    """('found', {"created": ISO, "pr": bool}), ('missing', None) or
    ('unknown', None) when gh is absent, offline or rate-limited."""
    try:
        r = subprocess.run(["gh", "api", path, "--jq",
                            '{created: .created_at, pr: (.pull_request != null)}'],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown", None
    if r.returncode == 0:
        try:
            info = json.loads(r.stdout)
        except ValueError:
            return "unknown", None
        return ("found", info) if isinstance(info, dict) else ("unknown", None)
    err = r.stderr or ""
    if "HTTP 404" in err or "HTTP 410" in err or "Not Found" in err:
        return "missing", None
    return "unknown", None


def _when(text) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.astimezone()      # the draft writes local time


def check_ref(ref: str, where: str, want: str, since: datetime | None,
              probs: list[str], warns: list[str], offline: bool) -> None:
    """`want` is 'pr' or 'issue'; `since` is the draft's time."""
    path = gh_path(ref)
    if path is None:
        probs.append(f"{where}: ref {ref!r} is not a GitHub issue or PR (#N, "
                     "owner/repo#N or its github.com URL)")
        return
    if offline:
        warns.append(f"{where}: ref {ref!r} not looked up (--offline)")
        return
    got, info = gh_lookup(path)
    if got == "missing":
        probs.append(f"{where}: ref {ref!r} does not exist on GitHub ({path})")
        return
    if got != "found" or not info:
        warns.append(f"{where}: ref {ref!r} could not be looked up (gh missing "
                     "or offline)")
        return
    is_pr = bool(info.get("pr"))
    if want == "pr" and not is_pr:
        probs.append(f"{where}: ref {ref!r} is an issue; this entry needs the PR")
    elif want == "issue" and is_pr:
        probs.append(f"{where}: ref {ref!r} is a PR; a filed gap needs the issue "
                     "(status built takes the PR)")
    made = _when(info.get("created"))
    if since and made and (since - made).days > RECENT_DAYS:
        probs.append(f"{where}: ref {ref!r} was opened {made.date()}, long before "
                     f"this run's upkeep ({since.date()}): link the PR or issue "
                     "this run made")


def check_record(rec, ws: Path, offline: bool = False) -> tuple[list[str], list[str]]:
    probs: list[str] = []
    warns: list[str] = []
    if not isinstance(rec, dict):
        return ["the record is not a JSON object"], []
    used = rec.get("tools_used")
    if not (isinstance(used, list) and used and all(isinstance(t, str) and t.strip()
                                                     for t in used)):
        probs.append("tools_used: list the tools this run used (draft fills it "
                     "from the reports)")
        used = []
    since = _when(rec.get("ts")) if rec.get("ts") else None
    if since is None:
        warns.append("no readable `ts` (the record was not drafted by `upkeep.py "
                     "draft`): a ref's age is not checked")
    known = known_tools()
    if known is not None:
        unknown = sorted(t for t in used if t not in known)
        if unknown:
            warns.append(f"tools_used not in eng/CAPABILITIES.md: {', '.join(unknown)} "
                         "(a board's own script is a gap-miner lead; a typo is a typo)")
    need = {"improved": ("tool", "what", "ref"), "wished": ("tool", "why", "status", "ref")}
    lists = {}
    for key, fields in need.items():
        rows = rec.get(key)
        if rows is None:
            rows = []
        if not isinstance(rows, list):
            probs.append(f"{key}: must be a list")
            rows = []
        lists[key] = rows
        for i, row in enumerate(rows):
            if not isinstance(row, dict):
                probs.append(f"{key}[{i}]: must be an object with {', '.join(fields)}")
                continue
            miss = [f for f in fields if not str(row.get(f) or "").strip()]
            if miss:
                probs.append(f"{key}[{i}]: missing {', '.join(miss)}")
            for f in ("what", "why"):
                text = str(row.get(f) or "").strip()
                if f in fields and text and len(text) < MIN_REASON:
                    probs.append(f"{key}[{i}]: {f} is {len(text)} characters; say "
                                 f"what changed or what it would have caught "
                                 f"(at least {MIN_REASON})")
            tool = str(row.get("tool") or "").strip()
            if key == "improved" and tool and tool not in used and (
                    known is None or tool not in known):
                probs.append(f"improved[{i}]: {tool!r} is neither in tools_used nor "
                             "in eng/CAPABILITIES.md: improve a tool this run used")
            if key == "wished" and row.get("status") and row["status"] not in STATUSES:
                probs.append(f"wished[{i}]: status is built or filed, not {row['status']!r}")
            ref = str(row.get("ref") or "").strip()
            if ref:
                want = "issue" if (key == "wished" and row.get("status") == "filed") \
                    else "pr"
                check_ref(ref, f"{key}[{i}]", want, since, probs, warns, offline)
        reason = str(rec.get(f"{key}_none") or "").strip()
        if not rows and len(reason) < MIN_REASON:
            probs.append(f"{key}: empty with no `{key}_none` reason")
    if not lists["improved"] and not lists["wished"]:
        probs.append("improved and wished are both empty: a board always teaches the "
                     "tools something - fix or generalise one you used, or build or "
                     "file the one you wished you had")
    lessons = rec.get("lessons")
    if not (isinstance(lessons, list) and lessons):
        probs.append("lessons: name the LEARNINGS.md entry (its heading) this run wrote")
    else:
        heads = headings(ws)
        before = rec.get("learnings_at_draft")
        if not isinstance(before, list):
            probs.append("no learnings_at_draft: start the record with `upkeep.py "
                         "draft` (it lists the headings already there, so the "
                         "check can tell this run's lesson from an old one)")
            before = []
        before = {str(h).strip() for h in before}
        for les in lessons:
            les = str(les).strip()
            if les.startswith("## "):
                les = les[3:].strip()
            if not les or les not in heads:
                probs.append(f"lessons: {les!r} is not a `## ` heading of "
                             f"{ws / 'LEARNINGS.md'} (copy the heading exactly)")
            elif les in before:
                probs.append(f"lessons: {les!r} was already in LEARNINGS.md when the "
                             "record was drafted; name the entry this run wrote")
    return probs, warns


def do_draft(ws: Path) -> tuple[dict, int]:
    path = ws / RECORD
    if path.exists():
        return {"status": "exists", "path": str(path),
                "note": "draft never overwrites; edit the record"}, 0
    rec = {"ts": datetime.now().isoformat(timespec="seconds"),
           "tools_used": used_from_reports(ws),
           "improved": [], "wished": [], "lessons": [],
           "learnings_at_draft": headings(ws)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec, indent=2) + "\n")
    return {"status": "drafted", "path": str(path), "tools_used": rec["tools_used"]}, 0


def do_check(ws: Path, offline: bool = False) -> tuple[dict, int]:
    path = ws / RECORD
    if not path.exists():
        return {"status": "missing", "path": str(path),
                "problems": [f"no {RECORD}: run `upkeep.py draft --workspace {ws}`, "
                             "then do the upkeep step (reference/upkeep.md)"]}, 1
    try:
        rec = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        return {"status": "invalid", "path": str(path),
                "problems": [f"cannot read it as JSON: {e}"]}, 1
    probs, warns = check_record(rec, ws, offline)
    return {"status": "incomplete" if probs else "ok", "path": str(path),
            "problems": probs, "warnings": warns,
            "counts": {k: len(rec.get(k) or []) if isinstance(rec, dict) and
                       isinstance(rec.get(k) or [], list) else 0 for k in
                       ("tools_used", "improved", "wished", "lessons")}}, 1 if probs else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("draft", "check"):
        p = sub.add_parser(name)
        p.add_argument("--workspace", required=True, type=Path)
        p.add_argument("--out", type=Path)
        if name == "check":
            p.add_argument("--offline", action="store_true",
                           help="check refs by form only; do not look them up")
    args = ap.parse_args(argv)
    if not args.workspace.is_dir():
        print(f"{SCRIPT}: no workspace {args.workspace}", file=sys.stderr)
        return 2
    if args.cmd == "draft":
        res, rc = do_draft(args.workspace)
    else:
        res, rc = do_check(args.workspace, args.offline)
    res = {"script": SCRIPT, "cmd": args.cmd, **res}
    text = json.dumps(res, indent=2, ensure_ascii=True) + "\n"
    if args.out:
        args.out.write_text(text)
    else:
        sys.stdout.write(text)
    return rc


if __name__ == "__main__":
    sys.exit(main())

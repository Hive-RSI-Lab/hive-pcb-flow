#!/usr/bin/env python
"""gap_mine.py - gather the evidence of missing engineering tools.

The gathering half of the gap miner (agents/gap-miner.md). It ranks nothing:
it collects, from the boards you name and from this checkout, every sign that
a tool is missing, too narrow, broken or skipped, and writes it as one JSON
document. The gap-miner agent reads that, judges what is one gap, ranks the
gaps and writes the gaps file. Judgement stays with the model; this script
only makes sure it sees everything.

What it gathers:

  standins       scripts a board wrote for itself (*.py under a board dir that
                 is not pcb-flow): a calc, a part builder, a solver done by
                 hand because no tool did it. Each with its docstring line,
                 its functions and whether it calls the flow at all. A
                 schematic or layout generator (gen/, gen_*.py) draws the
                 board and is only counted, under `generators`.
  wanted         `tools_wanted` from first-spin reviews (any <domain>.json
                 with `domain` and `findings`), merged across copies.
  uncaught       blocker and major review findings no check caught
                 (no `caught_by`): a machine could have found them.
  failed_checks  checks that flagged violations, errored (the tool broke) or
                 could not run (skipped_error), from reports/checks/summary.json,
                 each marked `waived` if the summary's coverage waives it.
  state          per state.json: the board's own name (copies of one board
                 share it; `distinct_boards` counts them), open issues,
                 events degraded, failed, skipped or waived by name or status,
                 and gates not passing or passed only after retries.
                 Identical state and failed_checks rows from copies of one
                 workspace are folded into one, with `copies` and `seen_in`.
  upkeep         the tools wished for at run close (log/upkeep.json, the
                 upkeep step in reference/upkeep.md).
  board_lessons  each board's LEARNINGS.md headings.
  lessons        learnings.d lessons whose triage row is still open.
  issues         open GitHub issues labelled bug, lesson, enhancement or gap
                 (a wished-for tool is filed as enhancement, titled "gap: ...")
                 via gh, per label; skipped with --no-issues, an error per
                 label that fails.
  capmap         the tools scripts/capmap.py picks first: no declared general
                 parent, no test that names them.

CLI:
  gap_mine.py --boards DIR [DIR ...] [--repo OWNER/NAME] [--no-issues]
              [--pick N] [--out F]
A board dir is any directory: the walk finds state.json, reviews, check
summaries and scripts under it. Virtualenvs, checkouts of the flow,
node_modules, .git and KiCad backups are skipped, and symlinked directories
are not followed. A board is the nearest directory holding state.json or
log/ (else the first level under the dir), named from the dirs' common
parent (`lab-a/boards/motor`); its label is `board` (stand-ins) or
`workspace` (state, failed_checks). At most MAX_STANDINS scripts per
board are listed, the rest counted in `standins_dropped`. A file that cannot
be read or has an odd shape goes to `skipped` with its error. Exit 0
gathered (a source that failed is listed under `errors`), 2 bad arguments.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".cache",
             "site-packages", "dist", "build", ".pytest_cache", ".ruff_cache"}
MAX_PY = 400_000          # bytes; a bigger .py is generated, not written
MAX_JSON = 2_000_000
CALLS_FLOW = re.compile(r"pcb-flow|pcb_flow|hwde|scripts/(check_|sim_|lib/)"
                        r"|\bfrom (engcalc|analogcalc|impedance|tolerance) import"
                        r"|\bimport eng\b|\bfrom eng(\.\w+)* import")
STATE_EVENT = re.compile(r"degrad|fail|error|skip|waive|manual|override|blocked",
                         re.I)
SEVERE = {"blocker", "major"}
# verify_all statuses that mean a check found something or could not run;
# pass, skipped, not_applicable and nothing_to_judge are not gaps.
FAILED = {"violations", "error", "skipped_error", "fail"}
MAX_STANDINS = 40         # per board; the rest are counted under standins_dropped


def _is_tool_tree(d: Path) -> bool:
    """A checkout of the flow or a virtualenv: its scripts are tools, not stand-ins."""
    return (d / "bin" / "pcb-flow").is_file() or (d / "pyvenv.cfg").is_file()


def walk(top: Path):
    """Every file under top. Symlinked directories are not followed (os.walk's
    default), so a link to a shared checkout is not read twice; a symlinked
    file is read like any other."""
    for d, dirs, files in os.walk(top):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS
                         and not x.endswith("-backups")
                         and not _is_tool_tree(Path(d) / x))
        for f in sorted(files):
            yield Path(d) / f


def board_of(p: Path, top: Path, base: Path | None = None) -> str:
    """The board a file belongs to: the nearest directory from the file up to
    top (top included) that holds state.json or log/ (a workspace), else
    top's first level. Named relative to base (default top's parent; the
    gather passes the dirs' common parent, so two labs' `boards/x` differ)."""
    base = base if base is not None else top.parent
    for d in p.parents:
        if d != top and top not in d.parents:
            break
        if (d / "state.json").is_file() or (d / "log").is_dir():
            return str(d.relative_to(base))
        if d == top:
            break
    rel = p.relative_to(top)
    return str((top / rel.parts[0] if len(rel.parts) > 1 else top).relative_to(base))


def _fold(rows: list[dict], key_fields: tuple[str, ...]) -> list[dict]:
    """Copies of one workspace (lab clones, review rounds, backups) give the
    same row many times. Keep the first, with `copies` and up to ten of the
    workspaces it came from."""
    seen: dict[str, dict] = {}
    for r in rows:
        k = json.dumps([r.get(f) for f in key_fields], sort_keys=True, default=str)
        if k in seen:
            first = seen[k]
            first["copies"] += 1
            if len(first["seen_in"]) < 10 and r.get("workspace") not in first["seen_in"]:
                first["seen_in"].append(r.get("workspace"))
        else:
            seen[k] = {**r, "copies": 1, "seen_in": [r.get("workspace")]}
    return list(seen.values())


def _short(s, n: int = 300) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 3] + "..."


def is_generator(path: Path) -> bool:
    """A schematic or layout generator (under gen/, or gen_*.py): it draws this
    board, it is not an engineering tool, so it is only counted."""
    return "gen" in path.parts[:-1] or path.name.startswith("gen_")


def standin(path: Path, board: str) -> dict | None:
    try:
        if path.stat().st_size > MAX_PY:
            return None
        text = path.read_text(errors="replace")
    except OSError:
        return None
    try:
        tree = ast.parse(text)
        doc = ast.get_docstring(tree) or ""
        defs = [n.name for n in tree.body
                if isinstance(n, (ast.FunctionDef, ast.ClassDef))
                and not n.name.startswith("_")]
        imports = sorted({(a.name if isinstance(n, ast.Import) else n.module or "")
                          .split(".")[0]
                          for n in ast.walk(tree)
                          if isinstance(n, (ast.Import, ast.ImportFrom))
                          for a in (n.names if isinstance(n, ast.Import) else [n])}
                         - {""})
    except SyntaxError:
        doc, defs, imports = "", [], []
    return {"path": str(path), "board": board,
            "lines": text.count("\n") + 1,
            "doc": _short(doc.strip().split("\n\n")[0], 240),
            "defs": defs[:15], "imports": imports[:20],
            "calls_pcb_flow": bool(CALLS_FLOW.search(text))}


def _load_json(path: Path, strict: bool = False):
    """The parsed file, or None if too big or (unless strict) unreadable. A
    strict load raises, so a cut-off state, summary or upkeep record lands
    in `skipped`; any other .json may be anything, so it is not strict."""
    try:
        if path.stat().st_size > MAX_JSON:
            return None
        return json.loads(path.read_text(errors="replace"))
    except (OSError, ValueError):
        if strict:
            raise
        return None


def _merge(bucket: dict, key: str, row: dict, source: str) -> None:
    if key in bucket:
        if source not in bucket[key]["sources"]:
            bucket[key]["sources"].append(source)
    else:
        bucket[key] = {**row, "sources": [source]}


def _text(t) -> str:
    return t if isinstance(t, str) else ""


def _file(p: Path, board: str, out: dict, wanted: dict, uncaught: dict,
          per_board: dict) -> None:
    if p.suffix == ".py":
        if is_generator(p):
            out["generators"][board] = out["generators"].get(board, 0) + 1
            return
        if per_board.get(board, 0) >= MAX_STANDINS:
            out["standins_dropped"][board] = out["standins_dropped"].get(board, 0) + 1
            return
        row = standin(p, board)
        if row:
            per_board[board] = per_board.get(board, 0) + 1
            out["standins"].append(row)
    elif p.name == "state.json":
        d = _load_json(p, strict=True)
        if not isinstance(d, dict) or "phase" not in d:
            return
        hist = d.get("history") if isinstance(d.get("history"), list) else []
        issues = d.get("open_issues") if isinstance(d.get("open_issues"), list) else []
        decisions = d.get("decisions") if isinstance(d.get("decisions"), list) else []
        # an event counts by its name (a waiver, an override) or by its status
        # (a gate event whose status is fail); passes and phase moves do not
        events = [{"event": h.get("event"), "ts": h.get("ts"),
                   "data": _short(json.dumps({k: v for k, v in h.items()
                                              if k not in ("event", "ts")}), 200)}
                  for h in hist
                  if isinstance(h, dict) and (STATE_EVENT.search(str(h.get("event")))
                                              or STATE_EVENT.search(str(h.get("status"))))]
        gates = d.get("gates") if isinstance(d.get("gates"), dict) else {}
        # a gate that is not passing, or that took more than one attempt
        hard = {g: {"status": v.get("status"), "attempts": v.get("attempts")}
                for g, v in gates.items() if isinstance(v, dict)
                and (v.get("status") != "pass"
                     or (isinstance(v.get("attempts"), int) and v["attempts"] > 1))}
        # `board` is the board's own name, so copies of one workspace (review
        # trees, backups) can be counted once; `workspace` joins it to the
        # other sections' `board` field
        out["state"].append({"path": str(p), "board": _short(d.get("board"), 80) or board,
                             "workspace": board, "phase": d.get("phase"),
                             "open_issues": [_short(json.dumps(i), 240) for i in issues],
                             "events": events[-40:], "gates": hard,
                             "decisions": len(decisions)})
    elif p.name == "summary.json" and p.parent.name == "checks":
        d = _load_json(p, strict=True)
        checks = d.get("checks") if isinstance(d, dict) else None
        if isinstance(checks, list):
            checks = {str((c or {}).get("name", i)) if isinstance(c, dict) else str(i): c
                      for i, c in enumerate(checks)}
        cov = d.get("coverage") if isinstance(d, dict) else None
        waived = cov.get("waived") if isinstance(cov, dict) else None
        waived = {str(w.get("check") or w.get("name") or "") if isinstance(w, dict)
                  else str(w) for w in waived} if isinstance(waived, list) else set()
        for name, c in (checks or {}).items() if isinstance(checks, dict) else ():
            if not isinstance(c, dict) or not isinstance(c.get("status"), str) \
                    or c["status"] not in FAILED:
                continue
            counts = c.get("counts") if isinstance(c.get("counts"), dict) else {}
            out["failed_checks"].append({
                "check": name, "status": c["status"], "count": counts.get("total"),
                "waived": name in waived, "workspace": board,
                "error": _short(c.get("error") or c.get("reason")
                                or c.get("message") or "", 200),
                "path": str(p)})
    elif p.name == "upkeep.json":
        d = _load_json(p, strict=True)
        wished = d.get("wished") if isinstance(d, dict) else None
        for w in wished if isinstance(wished, list) else []:
            w = w if isinstance(w, dict) else {"tool": _short(w, 160)}
            out["upkeep"].append({**w, "path": str(p)})
    elif p.name == "LEARNINGS.md":
        heads = [ln[3:].strip() for ln in p.read_text(errors="replace").splitlines()
                 if ln.startswith("## ")]
        if heads:
            out["board_lessons"].append({"path": str(p), "headings": heads[:60]})
    elif p.suffix == ".json":
        d = _load_json(p)
        if not (isinstance(d, dict) and "domain" in d
                and isinstance(d.get("findings"), list)):
            return
        dom = d.get("domain")
        tw = d.get("tools_wanted")
        tw = [tw] if isinstance(tw, (str, dict)) else tw if isinstance(tw, list) else []
        for t in tw:
            t = t if isinstance(t, dict) else {"tool": str(t), "checks": str(t)}
            _merge(wanted, _short(t.get("tool"), 120).lower(),
                   {"tool": _short(t.get("tool"), 160),
                    "checks": _short(t.get("checks"), 240),
                    "why": _short(t.get("why"), 240), "domain": dom},
                   str(p))
        for f in d["findings"]:
            if not isinstance(f, dict) or f.get("caught_by"):
                continue
            if str(f.get("severity", "")).lower() not in SEVERE:
                continue
            _merge(uncaught, f"{dom}|{_short(f.get('finding'), 160)}",
                   {"id": f.get("id"), "domain": dom,
                    "severity": f.get("severity"),
                    "finding": _short(f.get("finding")),
                    "fault_class": f.get("fault_class"),
                    "class_mode": _short(f.get("class_mode"), 160)},
                   str(p))


def gather_boards(dirs: list[Path]) -> dict:
    """Walk each dir. A file that cannot be read or has an unexpected shape
    is listed under `skipped` with the error and the walk goes on."""
    out = {"standins": [], "failed_checks": [], "state": [], "upkeep": [],
           "board_lessons": [], "skipped": [], "standins_dropped": {},
           "generators": {}}
    wanted: dict = {}
    uncaught: dict = {}
    per_board: dict = {}
    base = Path(os.path.commonpath([d.resolve().parent for d in dirs])) if dirs else None
    for top in dirs:
        top = top.resolve()
        for p in walk(top):
            try:
                _file(p, board_of(p, top, base), out, wanted, uncaught, per_board)
            except (OSError, ValueError, TypeError, AttributeError, KeyError) as e:
                out["skipped"].append({"path": str(p),
                                       "error": _short(f"{type(e).__name__}: {e}", 200)})
    out["state"] = _fold(out["state"], ("board", "phase", "open_issues", "events",
                                        "gates", "decisions"))
    out["failed_checks"] = _fold(out["failed_checks"], ("check", "status", "count",
                                                        "waived", "error"))
    out["wanted"] = sorted(wanted.values(), key=lambda r: (-len(r["sources"]), r["tool"]))
    out["uncaught"] = sorted(uncaught.values(),
                             key=lambda r: (-len(r["sources"]), str(r["domain"])))
    return out


def gather_lessons(root: Path) -> list[dict]:
    import learnlib
    rows = []
    for p in learnlib.lesson_files(root / "learnings.d"):
        try:
            les, _problems = learnlib.parse_lesson(p)
        except Exception:  # noqa: BLE001 - a malformed lesson is triage's job
            continue
        tri = les.get("triage") or {}
        if str(tri.get("status", "")).lower() in ("closed", "done", "fixed"):
            continue
        rows.append({"file": f"learnings.d/{p.name}", "title": les.get("title"),
                     **{k: tri.get(k) for k in ("now", "target", "owner",
                                                "status", "note")}})
    return rows


def gather_issues(repo: str | None) -> tuple[list[dict], list[str]]:
    """Open issues per label; a label that fails is an error and the rest
    are still gathered."""
    rows: dict[int, dict] = {}
    errors: list[str] = []
    for label in ("bug", "lesson", "enhancement", "gap"):
        cmd = ["gh", "issue", "list", "--state", "open", "--label", label,
               "--limit", "200", "--json", "number,title,labels,body,createdAt"]
        if repo:
            cmd += ["--repo", repo]
        try:
            r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                               timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            errors.append(f"gh issues [{label}]: {e}")
            continue
        if r.returncode:
            errors.append(f"gh issues [{label}]: {_short(r.stderr, 200)}")
            continue
        try:
            got = json.loads(r.stdout or "[]")
            for i in got:
                rows[i["number"]] = {"number": i["number"], "title": i.get("title"),
                                     "labels": sorted(lb.get("name", "")
                                                      for lb in i.get("labels") or []),
                                     "created": str(i.get("createdAt") or "")[:10],
                                     "body": _short(i.get("body"), 400)}
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            errors.append(f"gh issues [{label}]: unreadable output: {e}")
    return sorted(rows.values(), key=lambda r: r["number"]), errors


def gather(boards: list[Path], repo: str | None, issues: bool, pick_n: int,
           root: Path = ROOT) -> dict:
    out = {"boards": [str(b) for b in boards], "errors": []}
    out.update(gather_boards(boards))
    try:
        out["lessons"] = gather_lessons(root)
    except Exception as e:  # noqa: BLE001 - one source failing must not stop the rest
        out["lessons"], _ = [], out["errors"].append(f"lessons: {e}")
    if issues:
        out["issues"], errs = gather_issues(repo)
        out["errors"] += errs
    else:
        out["issues"] = []
    try:
        import capmap
        out["capmap"] = capmap.pick(capmap.scan(root), pick_n)
    except Exception as e:  # noqa: BLE001
        out["capmap"] = []
        out["errors"].append(f"capmap: {e}")
    out["counts"] = {k: len(v) for k, v in out.items()
                     if isinstance(v, list) and k not in ("boards", "errors")}
    out["counts"]["standins_dropped"] = sum(out["standins_dropped"].values())
    out["counts"]["generators"] = sum(out["generators"].values())
    out["counts"]["distinct_boards"] = len({s["board"] for s in out["state"]})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--boards", nargs="+", required=True, type=Path,
                    help="board or project dirs to walk")
    ap.add_argument("--repo", help="GitHub repo for issues (default: this checkout's)")
    ap.add_argument("--no-issues", action="store_true", help="skip GitHub issues")
    ap.add_argument("--pick", type=int, default=15,
                    help="how many capmap picks to include (default 15)")
    ap.add_argument("--out", type=Path, help="write the JSON here (default stdout)")
    args = ap.parse_args(argv)
    missing = [str(b) for b in args.boards if not b.is_dir()]
    if missing:
        print(f"gap_mine: not a directory: {', '.join(missing)}", file=sys.stderr)
        return 2
    res = gather([b.resolve() for b in args.boards], args.repo,
                 not args.no_issues, args.pick)
    text = json.dumps(res, indent=1, sort_keys=True) + "\n"
    if args.out:
        args.out.write_text(text)
        print(f"gap_mine: {res['counts']} -> {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    for e in res["errors"]:
        print(f"gap_mine: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

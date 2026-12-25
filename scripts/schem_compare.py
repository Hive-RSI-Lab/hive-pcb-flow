#!/usr/bin/env python
"""schem_compare.py - did a layout change make any schematic sheet worse?

Parent: regression testing of a drawing program (same input, old code and new code, compared output)

    schem_compare.py                              this checkout against its merge base with origin/main
    schem_compare.py --base HEAD^1                against another commit
    schem_compare.py --sch ../board/top.kicad_sch  one board of your own instead of the list
    schem_compare.py --before old.kicad_sch --sch new.kicad_sch
                                                  two drawings you already have; nothing is redrawn

Run it when you change schem_layout.py or a file it imports. It draws each
board in reference/schem_compare.yaml with the layout from the base commit and
with the layout here, from the same source files, and runs this checkout's
schem_lint on both. A sheet whose count of any fault went up is a rise. Each
board is drawn twice over: `board` is schem_layout in place, what the board's
own schematic gets, and `site` is schem_layout --out-dir, the copy a reader
gets; a rise that is the same in the two is one rise, in `both`. A board the
change takes off the list is drawn all the same; when its file is gone too, it
is named in `gone` and not drawn.
When no file the layout imports changed, nothing is drawn (`skipped`
says so) unless you pass --force. A new version of a library or of KiCad is not
seen: both sides are drawn with what is installed.

`count` is one of schem_lint's, or: `refused`, the redraw gave the sheet back
as it was; `no_base`, the base's layout could not draw the board at all, so
there is nothing to compare with.

A rise you mean to keep goes in the yaml's `accept` list with its reason. It
holds up to the number it names, for the change that adds it only: an entry
the base commit already has is spent.

JSON to stdout (or --out FILE): {script, status, base, head, changed, boards,
gone, rises: [{board, drawing, sheet, count, was, now, examples}], accepted, totals:
{count: [was, now]} over the boards that came out different, unused_accept,
errors}. A line per rise goes to stderr.
Exit 0 = no sheet got worse, 1 = a rise nobody accepted, 2 = error, or a board
that could not be drawn or linted here.
"""
from __future__ import annotations

import argparse
import ast
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
from checklib import emit  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CONFIG = "reference/schem_compare.yaml"
LAYOUT = "scripts/schem_layout.py"
DRAWINGS = ("board", "site")
BOTH = "both"
ALL = "(all sheets)"
BOARD_FILES = (".kicad_sch", ".kicad_pro", ".kicad_sym", ".kicad_prl")
LIB_TABLES = ("sym-lib-table", "fp-lib-table")
_SHEETFILE = re.compile(r'\(property "Sheetfile" "([^"]+)"')
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class CompareError(RuntimeError):
    """The comparison could not be made."""


def git(root: Path, *args: str) -> bytes:
    p = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    if p.returncode:
        raise CompareError(f"git {' '.join(args)}: {p.stderr.decode(errors='replace').strip()}")
    return p.stdout


def commit(root: Path, ref: str | None) -> str:
    """The commit `ref` names; without one, where this branch left origin/main."""
    if ref is None:
        return git(root, "merge-base", "origin/main", "HEAD").decode().strip()
    return git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()


def unpack(root: Path, rev: str, dest: Path) -> Path:
    """The code of `rev`, without its boards."""
    have = [d for d in ("scripts", "reference", "eng")
            if git(root, "ls-tree", "--name-only", rev, "--", d).strip()]
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(git(root, "archive", "--format=tar", rev, "--", *have))) as tar:
        tar.extractall(dest, filter="data")
    if not (dest / LAYOUT).is_file():
        raise CompareError(f"{rev} has no {LAYOUT}")
    return dest


def imported(tree: Path) -> dict[str, bytes]:
    """{path: bytes} of the layout and every file under scripts/ it can import."""
    found: dict[str, bytes] = {}
    todo = [LAYOUT]
    while todo:
        rel = todo.pop()
        if rel in found:
            continue
        found[rel] = (tree / rel).read_bytes()
        for node in ast.walk(ast.parse(found[rel])):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""] + [f"{node.module or ''}.{a.name}".strip(".") for a in node.names]
            for name in names:
                rel_name = name.replace(".", "/")
                for d in ("scripts/lib", "scripts"):
                    for f in (f"{d}/{rel_name}.py", f"{d}/{rel_name}/__init__.py"):
                        if name and (tree / f).is_file():
                            todo.append(f)
    return found


def changed_files(old: Path, new: Path) -> list[str]:
    a, b = imported(old), imported(new)
    return sorted(f for f in a.keys() | b.keys() if a.get(f) != b.get(f))


def read_config(text: str) -> tuple[list[str], list[dict]]:
    data = yaml.safe_load(text) or {}
    boards, accept = data.get("boards") or [], data.get("accept") or []
    for i, e in enumerate(accept):
        if not isinstance(e, dict) or set(e) != {"board", "drawing", "sheet", "count", "to", "why"}:
            raise CompareError(f"accept[{i}]: needs board, drawing, sheet, count, to and why")
        if type(e["to"]) is not int or not str(e["why"] or "").strip():
            raise CompareError(f"accept[{i}] ({e['sheet']} {e['count']}): `to` is a count and `why` a reason")
    return boards, accept


def judge(rises: list[dict], accept: list[dict], spent: list[dict]) -> tuple[list, list, list]:
    """(rises nobody accepted, accepted ones, accept entries no rise used)"""
    live = [e for e in accept if e not in spent]
    bad, ok, used = [], [], []
    for r in rises:
        need = set(DRAWINGS) if r["drawing"] == BOTH else {r["drawing"]}
        fits = [e for e in live if all(e[k] == r[k] for k in ("board", "sheet", "count"))
                and r["now"] <= e["to"] and e["drawing"] in need | {BOTH}]
        named = {e["drawing"] for e in fits}
        if BOTH in named or need <= named:
            ok.append({**r, "why": "; ".join(dict.fromkeys(e["why"] for e in fits))})
            used += fits
        else:
            bad.append(r)
    return bad, ok, [e for e in live if e not in used]


def rows(board: str, drawing: str, was: dict, now: dict) -> list[dict]:
    """The rises from one lint report to the next, sheet by sheet."""
    out = []

    def add(sheet, count, a, b, examples):
        if b > a:
            out.append({"board": board, "drawing": drawing, "sheet": sheet, "count": count,
                        "was": a, "now": b, "examples": examples})
    for sheet, m in now["sheets"].items():
        old = was["sheets"].get(sheet, {})
        for count, n in m.items():
            if type(n) is not int or count == "words":
                continue
            seen = old.get("examples", {}).get(count, [])
            hits = m.get("examples", {}).get(count, [])
            add(sheet, count, old.get(count, 0), n, [h for h in hits if h not in seen][:4] or hits[:4])
    # a pair split over two sheets is on neither sheet's own count
    split = [len(r["pair_split"]) for r in (was, now)]
    alone = [sum(m.get("pair_split", 0) for m in r["sheets"].values()) for r in (was, now)]
    if split[1] - split[0] > alone[1] - alone[0]:
        add(ALL, "pair_split", *split, [p for p in now["pair_split"] if p not in was["pair_split"]][:4])
    gone = sorted(was["sheets"].keys() - now["sheets"].keys())
    if gone:
        raise CompareError(f"{board}: sheet {', '.join(gone)} is not in the new drawing")
    return out


def merged(rises: list[dict]) -> list[dict]:
    """A rise that is the same in the two drawings of a board said once."""
    out: list[dict] = []
    for r in rises:
        for o in out:
            if o["drawing"] != r["drawing"] and all(o[k] == r[k] for k in ("board", "sheet", "count", "was", "now")):
                o["drawing"] = BOTH
                break
        else:
            out.append(dict(r))
    return out


def whole(top: Path) -> None:
    """Every sheet under `top` is there and has a file name of its own (the lint reports by name)."""
    seen: dict[str, Path] = {}
    todo = [top.resolve()]
    while todo:
        p = todo.pop()
        if seen.get(p.name) == p:
            continue
        if p.name in seen:
            raise CompareError(f"{top.name}: two sheets are called {p.name}: {seen[p.name]} and {p}")
        if not p.is_file():
            raise CompareError(f"{top.name}: no sheet file {p}")
        seen[p.name] = p
        todo += [(p.parent / f).resolve() for f in _SHEETFILE.findall(p.read_text(encoding="utf-8"))]


def tool(args: list, limit: int) -> tuple[int, dict]:
    """A script's exit code and JSON; CompareError when it broke."""
    env = {**os.environ, "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1"}
    name = Path(args[0]).name
    try:
        p = subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=limit, env=env)
    except subprocess.TimeoutExpired as e:
        raise CompareError(f"{name}: not done after {limit} s") from e
    try:
        got = json.loads(p.stdout)
    except ValueError:
        got = {}
    if p.returncode not in (0, 1) or "sheets" not in got:
        why = got.get("error") or p.stderr.strip()[-600:] or "no report"
        raise CompareError(f"{name} (exit {p.returncode}): {why}")
    return p.returncode, got


def draw(tree: Path, top: Path, drawing: str, dest: Path, limit: int) -> tuple[Path, list[str]]:
    """Draw a copy of `top` in `dest` with `tree`'s layout: (its top, sheets it gave back)."""
    dest.mkdir(parents=True)
    if drawing == "site":
        args = ["--sch", top, "--out-dir", dest]
    else:
        for f in top.parent.iterdir():
            if f.is_file() and (f.suffix in BOARD_FILES or f.name in LIB_TABLES):
                shutil.copy2(f, dest / f.name)
        args = ["--sch", dest / top.name]
    _code, rep = tool([tree / LAYOUT, *args], limit)
    whole(dest / top.name)
    return dest / top.name, sorted(s for s, v in rep["sheets"].items() if v["status"] == "failed")


def totals(was: dict, now: dict) -> dict:
    return {k: [was["total"][k], n] for k, n in now["total"].items() if k != "words"}


def same(a: Path, b: Path) -> bool:
    """The same drawing in every sheet, whatever ids the run made up."""
    def text(d: Path) -> dict:
        return {f.name: _UUID.sub("", f.read_text(encoding="utf-8")) for f in d.glob("*.kicad_sch")}
    return text(a) == text(b)


def lint(top: Path, limit: int) -> dict:
    return tool([ROOT / "scripts" / "schem_lint.py", "--sch", top], limit)[1]


def pair(trees: tuple[Path, Path], name: str, top: Path, drawing: str, work: Path,
         limit: int, pool: ThreadPoolExecutor) -> tuple[list[dict], dict]:
    """(rises, {count: [was, now]}) of one board, drawn by the old layout and the new at once."""
    whole(top)
    old, new = (pool.submit(draw, tree, top, drawing, work / side, limit)
                for tree, side in zip(trees, ("old", "new")))
    top_new, back_new = new.result()
    try:
        top_old, back_old = old.result()
    except CompareError as e:
        return [{"board": name, "drawing": drawing, "sheet": ALL, "count": "no_base",
                 "was": 0, "now": 1, "examples": [str(e)]}], {}
    rises = [{"board": name, "drawing": drawing, "sheet": s, "count": "refused", "was": 0, "now": 1,
              "examples": []} for s in back_new if s not in back_old]
    if same(top_old.parent, top_new.parent):
        return rises, {}
    was, now = pool.map(lint, (top_old, top_new), (limit, limit))
    return rises + rows(name, drawing, was, now), totals(was, now)


def compare(trees: tuple[Path, Path], boards: dict[str, Path], work: Path, *,
            jobs: int, limit: int) -> tuple[list, dict, list]:
    """(rises, totals, errors) over every board, both drawings of each."""
    rises, sums, errors = [], {}, []
    # a pair only waits, so each has a thread; what draws or lints takes one of `jobs` places
    with ThreadPoolExecutor(jobs) as pool, ThreadPoolExecutor(len(boards) * len(DRAWINGS)) as pairs:
        waits = {(name, d): pairs.submit(pair, trees, name, top, d, work / f"{i}-{d}", limit, pool)
                 for i, (name, top) in enumerate(boards.items()) for d in DRAWINGS}
        for (name, drawing), w in waits.items():
            try:
                found, tot = w.result()
            except Exception as e:  # noqa: BLE001 - one board's trouble must not hide the others' rises
                errors.append(f"{name} ({drawing}): {type(e).__name__}: {e}")
                continue
            rises += found
            for k, (a, b) in tot.items():
                t = sums.setdefault(k, [0, 0])
                t[0] += a
                t[1] += b
    return merged(rises), sums, errors


def run(args) -> dict:
    report = {"script": "schem_compare", "status": "pass"}
    if args.before:
        if len(args.sch) != 1:
            raise CompareError("--before takes one --sch, the drawing now")
        tops = [Path(args.before).resolve(), Path(args.sch[0]).resolve()]
        for t in tops:
            if not t.is_file():
                raise CompareError(f"no such schematic: {t}")
            whole(t)
        was, now = (lint(t, args.limit) for t in tops)
        if tops[0].name in was["sheets"]:   # the two top sheets are one sheet, whatever the files are called
            was["sheets"][tops[1].name] = was["sheets"].pop(tops[0].name)
        report.update(base=str(tops[0]), head=str(tops[1]), boards=1, totals=totals(was, now),
                      rises=rows(tops[1].stem, "given", was, now))
        report["status"] = "violations" if report["rises"] else "pass"
        return report
    base = commit(ROOT, args.base)
    listed, accept = read_config((ROOT / CONFIG).read_text(encoding="utf-8"))
    boards = {str(b): (Path(b) if args.sch else ROOT / b).resolve() for b in args.sch or listed}
    lost = [n for n, p in boards.items() if not p.is_file()]
    if lost or not boards:
        raise CompareError(f"no such board: {', '.join(lost)}" if lost else f"no boards in {CONFIG}")
    with tempfile.TemporaryDirectory(prefix="schem_compare_") as td:
        old = unpack(ROOT, base, Path(td) / "base")
        new = ROOT if args.head is None else unpack(ROOT, commit(ROOT, args.head), Path(td) / "head")
        changed = changed_files(old, new)
        report.update(base=base, head=args.head or "this checkout", changed=changed, boards=len(boards),
                      gone=[], rises=[], accepted=[], totals={}, unused_accept=[], errors=[])
        if not changed and not args.force:
            report["skipped"] = "no file the layout imports changed; --force draws anyway"
            return report
        spent = []
        if (old / CONFIG).is_file():
            before, spent = read_config((old / CONFIG).read_text(encoding="utf-8"))
            if not args.sch:   # taking a board off the list does not hide what the change does to it
                boards |= {b: (ROOT / b).resolve() for b in before if b not in boards and (ROOT / b).is_file()}
                report.update(boards=len(boards), gone=[b for b in before if b not in boards])
        rises, sums, errors = compare((old, new), boards, Path(td) / "work", jobs=args.jobs, limit=args.limit)
    bad, ok, unused = judge(rises, accept, spent)
    report.update(rises=bad, accepted=ok, totals=sums, unused_accept=unused, errors=errors,
                  status="error" if errors else "violations" if bad else "pass")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", help="commit whose layout is the old one (default: merge base with origin/main)")
    ap.add_argument("--head", help="commit whose layout is the new one (default: this checkout as it is)")
    ap.add_argument("--sch", action="append", default=[],
                    help=f"top .kicad_sch to draw instead of the boards in {CONFIG}; repeatable")
    ap.add_argument("--before", help="an earlier drawing of --sch: lint the two as they are, draw nothing")
    ap.add_argument("--force", action="store_true", help="draw even when no layout file changed")
    ap.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1),
                    help="drawings at once (default: a core each, at most 4)")
    ap.add_argument("--limit", type=int, default=5400, help="seconds one drawing may take (default 5400)")
    ap.add_argument("--out", help="write JSON here instead of stdout")
    args = ap.parse_args(argv)
    try:
        report = run(args)
    except Exception as e:  # noqa: BLE001 - exit 1 is for a rise only
        report = {"script": "schem_compare", "status": "error", "error": f"{type(e).__name__}: {e}"}
    for r in report.get("rises", []):
        print(f"worse: {r['board']} ({r['drawing']}) {r['sheet']}: {r['count']} {r['was']} -> {r['now']} "
              f"{json.dumps(r['examples'], ensure_ascii=False)}", file=sys.stderr)
    for b in report.get("gone", []):
        print(f"not compared: {b} was on the list and its file is gone", file=sys.stderr)
    for e in report.get("errors", []):
        print(f"error: {e}", file=sys.stderr)
    return emit(report, args.out)


if __name__ == "__main__":
    sys.exit(main())

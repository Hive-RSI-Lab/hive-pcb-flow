#!/usr/bin/env python3
"""capmap.py - the capability map: every engineering tool in the flow.

Parent: inventory of a tool set (what exists, what it is a case of, what tests it)
Domains: requirements

Scans the eng/ core (one row per registered calc, one per module) and the
the checks, calcs, sims and engines in scripts/ that reference/capmap.yaml names,
and writes eng/CAPABILITIES.md: each item with its kind, domain(s), general
parent, the tests that exercise it and its one-line summary, then the same
items grouped by general parent (the families a narrow tool should be
rebuilt into) and the lists of items with no declared parent or no test.

    pcb-flow capmap                 print the map
    pcb-flow capmap --write         write eng/CAPABILITIES.md
    pcb-flow capmap --check         exit 1 if eng/CAPABILITIES.md is stale
    pcb-flow capmap --json          the items as JSON (gap_mine.py reads it)
    pcb-flow capmap --pick [N]      the N tools most worth requestioning
                                    (agents/requestion.md), with the reason

A tool declares its own parent and domains with `Parent:` and `Domains:`
lines in its module docstring; reference/capmap.yaml covers the ones that
do not. A `parents:` entry for a tool the scan does not find is a warning,
not an error, so a parent can land before its tool (a tool on another
branch); remove the entry when the tool goes.

--check compares only the stable fields of each row: kind, id, declared
domains and general parent. The tests column, the summaries and the domains
inferred from them are refreshed by --write but never fail CI, so a PR that
adds a test or rewords a docstring is not held up by a map it did not
change; a PR that adds, removes or reparents a tool is. The output is sorted and carries no date or count. Exit 0 ok,
1 stale (--check), 2 the scan itself failed.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = "reference/capmap.yaml"
OUT = "eng/CAPABILITIES.md"
UNDECLARED = "undeclared"
KIND_ORDER = ["eng-calc", "eng", "calc", "check", "sim", "engine"]
TEST_DIRS = ["tests", "eng/tests"]
# a test is about the eng calcs when it imports them (lib/engcalc is not)
ENG_TEST = re.compile(r"\beng\.calcs\b|\bfrom\s+eng\s+import\b[^\n]*\bcalcs\b")


class ScanError(Exception):
    pass


def load_config(root: Path) -> dict:
    path = root / CONFIG
    try:
        cfg = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as e:
        raise ScanError(f"{CONFIG}: {e}") from e
    if not isinstance(cfg, dict):
        raise ScanError(f"{CONFIG}: not a mapping (empty or malformed)")
    for key in ("scan", "domains", "parents"):
        if key not in cfg:
            raise ScanError(f"{CONFIG}: missing `{key}`")
    unknown = set(cfg) - {"version", "scan", "skip", "domains", "parents",
                          "domains_of"}
    if unknown:
        raise ScanError(f"{CONFIG}: unknown key(s) {sorted(unknown)}")
    return cfg


def item_id(rel: str) -> str:
    """scripts/check_si.py -> check_si; scripts/lib/soa.py -> lib/soa;
    eng/sim/bench.py -> eng/sim/bench."""
    p = rel[:-3] if rel.endswith(".py") else rel
    if p.startswith("scripts/"):
        p = p[len("scripts/"):]
    return p


def rel_of(item: str) -> str:
    if item.startswith("eng/"):
        return item + ".py"
    return f"scripts/{item}.py"


def docstring(path: Path) -> str:
    try:
        return ast.get_docstring(ast.parse(path.read_text())) or ""
    except (SyntaxError, ValueError, OSError) as e:
        raise ScanError(f"{path}: cannot read its docstring: {e}") from e


def summary_of(doc: str, name: str) -> str:
    """First sentence of the first paragraph, minus a leading `name.py - `."""
    para = doc.strip().split("\n\n")[0]
    text = " ".join(line.strip() for line in para.splitlines())
    text = re.sub(r"^[\w./-]+(\.py)?\s+(-|—|:)\s+", "", text)
    m = re.search(r"(?<=[.?!])\s", text)
    if m:
        text = text[:m.start()]
    if len(text) > 140:
        text = text[:137].rsplit(" ", 1)[0] + "..."
    return text.replace("|", "/")


def declared(doc: str, key: str) -> str | None:
    m = re.search(rf"^\s*{key}:\s*(.+)$", doc, re.MULTILINE)
    return m.group(1).strip() if m else None


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", str(text).lower().replace("_", " "))


def infer_domains(text: str, vocab: dict) -> list[str]:
    """Domains whose vocabulary appears in text as whole words, plus a plural
    ("si" is not "single", "via" not "viable"). A vocabulary entry of several
    words (via_stub, abs_max) is split the same way and matched as a run."""
    tokens = _words(text)
    found = []
    for dom, words in vocab.items():
        for w in words:
            ws = _words(w)
            if not ws:
                continue
            n = len(ws)
            if any(tokens[i:i + n - 1] == ws[:-1]
                   and tokens[i + n - 1] in (ws[-1], ws[-1] + "s", ws[-1] + "es")
                   for i in range(len(tokens) - n + 1)):
                found.append(dom)
                break
    return sorted(found)


def split_domains(s: str) -> list[str]:
    return sorted({d.strip() for d in s.split(",") if d.strip()})


def files_for(rule: dict, root: Path) -> list[str]:
    if "glob" in rule:
        return sorted(p.relative_to(root).as_posix()
                      for p in root.glob(rule["glob"]) if p.is_file())
    return [rel_of(n) for n in rule.get("names", [])]


def test_index(root: Path) -> dict[str, str]:
    out = {}
    for d in TEST_DIRS:
        for p in sorted((root / d).glob("test_*.py")):
            out[p.relative_to(root).as_posix()] = p.read_text(errors="replace")
    return out


def tests_for(item: str, kind: str, tests: dict[str, str],
              fn_name: str | None = None) -> list[str]:
    if kind == "eng-calc":
        # a calc is run or fetched by its registered name, written in a
        # ledger as `calc: name`, or called as its exact function, in a test
        # that imports eng.calcs (a bare quoted "i2c" is common elsewhere)
        name = re.escape(item.split(":", 1)[1])
        fn = re.escape(fn_name or item.split(":", 1)[1])
        pat = re.compile(rf"""\b(run|get)\(\s*["']{name}["']"""
                         rf"""|\bcalc:\s*["']?{name}["']?\s*$"""
                         rf"""|\bcalcs\.(\w+\.)?{fn}\("""
                         rf"""|\bimport\b[^\n]*\b{fn}\b""", re.MULTILINE)
        return [t for t, text in tests.items()
                if ENG_TEST.search(text) and pat.search(text)]
    elif item.startswith("lib/"):
        mod = item[4:]
        pat = re.compile(rf"(\bimport\s+[\w, ]*\b{mod}\b|\bfrom\s+(lib\.)?{mod}\s+import"
                         rf"|lib/{mod}\.py|\blib\.{mod}\b)")
    elif item.startswith("eng/"):
        mod = item.replace("/", ".")
        pat = re.compile(rf"\b{re.escape(mod)}\b|\b{re.escape(item)}\.py")
    else:
        pat = re.compile(rf"\b{re.escape(item)}\b")
    hits = [t for t, text in tests.items() if pat.search(text)]
    own = [t for t in hits if Path(t).stem.startswith(
        "test_" + item.split("/")[-1].split(":")[-1])]
    return own + [t for t in hits if t not in own]


def eng_calcs(root: Path) -> list[dict]:
    """The registered calcs, read through the registry's own describe()."""
    if not (root / "eng/calcs/_registry.py").exists():
        return []
    sys.path.insert(0, str(root))
    try:
        from eng.calcs import _registry as reg
        rows = reg.describe()
        mods = {r["name"]: reg.get(r["name"]).fn.__module__ for r in rows}
        fns = {r["name"]: reg.get(r["name"]).fn.__name__ for r in rows}
        docs = {r["name"]: reg.get(r["name"]).doc for r in rows}
    except Exception as e:  # noqa: BLE001 - any import failure is a scan failure
        raise ScanError(f"eng.calcs: cannot load the registry: {e}") from e
    finally:
        sys.path.remove(str(root))
    out = []
    for r in rows:
        out.append({
            "id": f"eng.calcs:{r['name']}", "kind": "eng-calc",
            "file": mods[r["name"]].replace(".", "/") + ".py",
            "summary": summary_of(docs[r["name"]], r["name"]),
            "parent": (r.get("parent") or "").strip() or UNDECLARED,
            "domains": [mods[r["name"]].rsplit(".", 1)[-1]],
            "domains_inferred": False,
            "source": r.get("source") or "",
            "params": sorted(r.get("params") or {}),
            "fn": fns[r["name"]],
        })
    return out


def scan(root: Path = ROOT, warn: bool = True) -> list[dict]:
    cfg = load_config(root)
    skip = cfg.get("skip") or []
    parents = cfg.get("parents") or {}
    doms_of = cfg.get("domains_of") or {}
    tests = test_index(root)
    seen: dict[str, dict] = {}
    calcs = eng_calcs(root)
    calc_modules = {c["file"] for c in calcs}
    for rule in cfg["scan"]:
        kind = rule["kind"]
        for rel in files_for(rule, root):
            if any(fnmatch.fnmatch(rel, s) for s in skip):
                continue
            if rel in calc_modules:
                continue        # listed one row per calc below
            iid = item_id(rel)
            if iid in seen:
                continue        # the first rule that names a file sets its kind
            path = root / rel
            if not path.exists():
                raise ScanError(f"{CONFIG} names {rel}, which does not exist")
            doc = docstring(path)
            summary = summary_of(doc, Path(rel).stem)
            parent = declared(doc, "Parent") or parents.get(iid) or UNDECLARED
            dom = declared(doc, "Domains")
            if dom:
                domains, inferred = split_domains(dom), False
            elif iid in doms_of:
                domains, inferred = sorted(doms_of[iid]), False
            else:
                domains = infer_domains(f"{Path(rel).stem} {summary}", cfg["domains"])
                inferred = True
            seen[iid] = {"id": iid, "kind": kind, "file": rel,
                         "summary": summary, "parent": parent,
                         "domains": domains, "domains_inferred": inferred}
    items = list(seen.values()) + calcs
    for it in items:
        it["tests"] = tests_for(it["id"], it["kind"], tests, it.pop("fn", None))
    # an entry for a tool the scan does not find: a tool still on another
    # branch, or one that is gone (then the entry should go too)
    unscanned = sorted(set(parents) - {it["id"] for it in items})
    if unscanned and warn:
        print(f"capmap: warning: {CONFIG} `parents` names tools not found: "
              f"{', '.join(unscanned)} (on another branch? if gone, remove "
              "the entry)", file=sys.stderr)
    return sorted(items, key=lambda it: (KIND_ORDER.index(it["kind"])
                                         if it["kind"] in KIND_ORDER else 99,
                                         it["id"]))


KIND_TITLE = {
    "eng-calc": "eng calcs (eng/calcs registry)",
    "eng": "eng core modules",
    "calc": "calcs (scripts)",
    "check": "checks (scripts)",
    "sim": "sims (scripts)",
    "engine": "engines (scripts/lib)",
}


def _doms(it: dict) -> str:
    s = ", ".join(it["domains"]) or "-"
    return s + " (inferred)" if it["domains_inferred"] else s


def _tests(it: dict) -> str:
    t = it["tests"]
    if not t:
        return "**none**"
    shown = ", ".join(Path(x).name for x in t[:2])
    return shown + (f" +{len(t) - 2}" if len(t) > 2 else "")


def render(items: list[dict]) -> str:
    lines = [
        "# Capability map",
        "",
        "Generated by `scripts/capmap.py` from `eng/`, the scripts in `scripts/` and",
        "`reference/capmap.yaml`. Do not edit by hand: run `bin/pcb-flow capmap --write`",
        "(tests/test_capmap.py and CI fail when a tool is added, removed or",
        "reparented without it; the tests column and summaries never fail CI).",
        "",
        "Each row is one tool: what it is, the domain(s) it serves, the general",
        "parent it is a case of (the law, method or engine to build on, and where",
        "a new tool in the same family belongs), and the tests that exercise it.",
        "A new tool names its parent (`Parent:` in its docstring, or `parent=` on",
        "an eng calc). Before you build one, look for its family under",
        "\"By general parent\"; after a run, the upkeep step (docs/playbook.md)",
        "fixes or generalises the tools the run used.",
        "",
    ]
    for kind in KIND_ORDER:
        rows = [it for it in items if it["kind"] == kind]
        if not rows:
            continue
        lines += [f"## {KIND_TITLE[kind]}", "",
                  "| tool | domains | general parent | tests | what it does |",
                  "|---|---|---|---|---|"]
        for it in rows:
            lines.append(f"| `{it['id']}` | {_doms(it)} | {it['parent'].replace('|', '/')} | "
                         f"{_tests(it)} | {it['summary'] or '-'} |")
        lines.append("")
    fams: dict[str, list[str]] = {}
    for it in items:
        if it["parent"] != UNDECLARED:
            fams.setdefault(it["parent"], []).append(it["id"])
    lines += ["## By general parent", "",
              "Families of two or more are where a narrow tool may fold into a",
              "shared engine; a family of one is a parent with a single case.", ""]
    for parent in sorted(fams, key=lambda p: (-len(fams[p]), p.lower())):
        members = ", ".join(f"`{m}`" for m in sorted(fams[parent]))
        lines.append(f"- **{parent}** ({len(fams[parent])}): {members}")
    lines.append("")
    undecl = [it["id"] for it in items if it["parent"] == UNDECLARED]
    lines += ["## No declared parent", ""]
    lines += [", ".join(f"`{u}`" for u in undecl) if undecl else "None.", ""]
    untested = [it["id"] for it in items if not it["tests"]]
    lines += ["## No test names them", ""]
    lines += [", ".join(f"`{u}`" for u in untested) if untested else "None.", ""]
    return "\n".join(lines)


ROW = re.compile(r"^\| `([^`]+)` \| ([^|]*) \| ([^|]*) \|")


def stable(text: str) -> list[tuple]:
    """The fields --check compares, read back from a rendered map: (kind
    section, id, domains, parent) per row. Tests and summaries are left out."""
    out, section = [], ""
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        m = ROW.match(line)
        if m:
            iid, doms, parent = (g.strip() for g in m.groups())
            # inferred domains follow the summary, so only "inferred" is compared
            if doms.endswith("(inferred)"):
                doms = "(inferred)"
            out.append((section, iid, doms, parent))
    return out


def is_current(text: str, items: list[dict]) -> bool:
    return stable(text) == stable(render(items))


def pick(items: list[dict], n: int) -> list[dict]:
    """Requestion candidates: no parent, no test, or a family with more than
    one member (a merge question). The model judges; this only orders."""
    fam: dict[str, int] = {}
    for it in items:
        fam[it["parent"]] = fam.get(it["parent"], 0) + 1
    out = []
    for it in items:
        why, score = [], 0
        if it["parent"] == UNDECLARED:
            why.append("no declared general parent")
            score += 3
        if not it["tests"]:
            why.append("no test names it")
            score += 2
        if it["parent"] != UNDECLARED and fam[it["parent"]] > 1:
            why.append(f"one of {fam[it['parent']]} tools under "
                       f"'{it['parent']}' (merge or generalise?)")
            score += 1
        if why:
            out.append({"id": it["id"], "file": it["file"], "score": score,
                        "why": why})
    out.sort(key=lambda r: (-r["score"], r["id"]))
    return out[:n]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--write", action="store_true", help=f"write {OUT}")
    g.add_argument("--check", action="store_true", help=f"exit 1 if {OUT} is stale")
    g.add_argument("--json", action="store_true", help="the items as JSON")
    g.add_argument("--pick", type=int, nargs="?", const=5, metavar="N",
                   help="the N tools most worth requestioning")
    ap.add_argument("--root", default=str(ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    try:
        items = scan(root)
    except ScanError as e:
        print(f"capmap: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(items, indent=1, sort_keys=True))
        return 0
    if a.pick is not None:
        print(json.dumps(pick(items, a.pick), indent=1))
        return 0
    text = render(items)
    out = root / OUT
    if a.write:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
        print(f"wrote {OUT}: {len(items)} tools")
        return 0
    if a.check:
        cur = out.read_text() if out.exists() else ""
        if not stable(cur) or not is_current(cur, items):
            print(f"capmap: {OUT} is stale; run `bin/pcb-flow capmap --write` "
                  "and commit it", file=sys.stderr)
            return 1
        print(f"{OUT} is current ({len(items)} tools)")
        return 0
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

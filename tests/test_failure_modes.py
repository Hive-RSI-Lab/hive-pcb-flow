"""Every rule docs/failure-modes.yaml names is in the code of the check it names.

A mode's coverage names a script and the finding kinds (rules) that catch it.
first_spin rates a mode by that entry and the scorecard maps findings to modes
by it, so a rule that is renamed, moved or never written leaves a stale level
behind (#1560). This test reads each `coverage.rule` the way
evalcard.load_failure_modes does ('kind', 'other_script:kind', split on ',' and
';', a parenthetical note dropped) and asks that the kind be a string literal
in the named script or in a scripts/lib module it imports, docstrings left out.
"""
from __future__ import annotations

import ast
import re
from functools import lru_cache
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
LIB = SCRIPTS / "lib"
MODES = REPO / "docs" / "failure-modes.yaml"


def _bare(s) -> str:
    return re.sub(r"\s*\(.*?\)", "", str(s or "")).strip()


def _docstrings(tree: ast.AST) -> set[int]:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)) and node.body:
            first = node.body[0]
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                out.add(id(first.value))
    return out


@lru_cache(maxsize=None)
def _literals(path: Path) -> tuple[frozenset, frozenset]:
    """(string literals outside docstrings, scripts/lib modules imported)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = _docstrings(tree)
    strings, imports = set(), set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and id(node) not in docs):
            strings.add(node.value)
        elif isinstance(node, ast.Import):
            imports.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[-1])
            imports.update(a.name for a in node.names)
    libs = frozenset(n for n in imports if (LIB / f"{n}.py").is_file())
    return frozenset(strings), libs


def kinds_in(script: str, scripts: Path = SCRIPTS) -> set[str] | None:
    """String literals of scripts/<script>.py and the scripts/lib modules it
    imports, followed transitively; None when the script isn't there."""
    path = scripts / (script if script.endswith(".py") else f"{script}.py")
    if not path.is_file():
        return None
    seen, todo, out = set(), [path], set()
    while todo:
        p = todo.pop()
        if p in seen:
            continue
        seen.add(p)
        strings, libs = _literals(p)
        out |= strings
        todo += [LIB / f"{n}.py" for n in libs]
    return out


def claims(doc: dict) -> list[tuple[str, str, str]]:
    """(mode id, check, kind) for every rule a coverage entry names."""
    out = []
    for m in doc.get("modes") or []:
        cov = m.get("coverage") if isinstance(m.get("coverage"), dict) else {}
        script = _bare(cov.get("script"))
        if not script or script == "-" or " " in script:
            continue                      # '-', or 'x (generator)' / 'a b'
        for item in re.split(r"[,;]", str(cov.get("rule") or "-")):
            item = _bare(item)
            if item in ("", "-"):
                continue
            chk, kind = item.split(":", 1) if ":" in item else (script, item)
            out.append((m["id"], chk.strip(), kind.strip()))
    return out


def test_every_coverage_rule_is_in_its_scripts_code():
    doc = yaml.safe_load(MODES.read_text(encoding="utf-8"))
    bad = []
    for mid, chk, kind in claims(doc):
        found = kinds_in(chk)
        if found is None:
            bad.append(f"{mid}: no scripts/{chk}.py")
        elif kind not in found:
            bad.append(f"{mid}: {chk} has no '{kind}' in its code")
    assert not bad, "\n".join(bad)


def test_a_renamed_rule_fails(tmp_path):
    (tmp_path / "check_x.py").write_text(
        '"""emits the_old_kind (named in the docstring only)."""\n'
        'KIND = "the_new_kind"\n', encoding="utf-8")
    found = kinds_in("check_x", tmp_path)
    assert "the_new_kind" in found and "the_old_kind" not in found
    assert kinds_in("check_missing", tmp_path) is None
    doc = {"modes": [
        {"id": "A-1", "coverage": {"script": "check_x", "rule": "k1, k2 (partial); other:k3"}},
        {"id": "A-2", "coverage": {"script": "planes_gen (generator)", "rule": "-"}},
        {"id": "A-3", "coverage": {"script": "-", "rule": "-"}}]}
    assert claims(doc) == [("A-1", "check_x", "k1"), ("A-1", "check_x", "k2"),
                           ("A-1", "other", "k3")]


def test_no_mode_rated_above_l0_without_a_script():
    """first_spin.has_check reads a mode with a script and a level above L0
    as checked; a level with no script behind it is the drift #1560 found
    the other way round."""
    doc = yaml.safe_load(MODES.read_text(encoding="utf-8"))
    bad = [m["id"] for m in doc["modes"]
           if (m.get("coverage") or {}).get("level", "L0") != "L0"
           and _bare((m.get("coverage") or {}).get("script")) in ("", "-")]
    assert not bad, bad


def twice(text: str) -> list[str]:
    """Keys written twice in one mapping, and ids used twice. YAML keeps the
    last of two keys without a word, so an entry that loses its `- id:` line
    overwrites the one above it and the list is one mode short."""
    out = []
    todo = [yaml.compose(text, Loader=yaml.SafeLoader)]
    while todo:
        node = todo.pop()
        if isinstance(node, yaml.MappingNode):
            seen = set()
            for k, v in node.value:
                if k.value in seen:
                    out.append(f"line {k.start_mark.line + 1}: '{k.value}' twice "
                               "in one entry")
                seen.add(k.value)
                todo.append(v)
        elif isinstance(node, yaml.SequenceNode):
            todo += node.value
    ids = [m["id"] for m in yaml.safe_load(text).get("modes") or []]
    return sorted(out) + sorted({f"id {i} twice" for i in ids if ids.count(i) > 1})


def test_no_entry_overwrites_another():
    text = MODES.read_text(encoding="utf-8")
    assert not twice(text)
    # the fault of #2562: DFA-01 lost its first line and became part of FAB-28
    assert text.count("- id: DFA-01\n") == 1
    assert any("'mode' twice" in t
               for t in twice(text.replace("- id: DFA-01\n", "", 1)))
    assert twice("modes:\n- id: A-1\n- id: A-1\n") == ["id A-1 twice"]

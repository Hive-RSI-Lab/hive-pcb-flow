"""bin/finding_kinds.py: the kinds a check can write, read from its source,
and which of them no planted fault answers for (#1621).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "bin"), str(REPO / "scripts"), str(REPO / "scripts" / "lib")]

import finding_kinds  # noqa: E402
import score_checks  # noqa: E402
import verify_all  # noqa: E402

# How many kinds had no planted fault when the rule came in. Lower it as they
# get one; never raise it: a new kind comes with a mutant.
NO_FAULT_MAX = 412


def _read(tmp_path, src):
    p = tmp_path / "check_x.py"
    p.write_text(src, encoding="utf-8")
    return finding_kinds.kinds([p])


@pytest.mark.parametrize("src, want", [
    ("violation(kind='a')\nlib.violation(kind='b')", {"a", "b"}),
    ("K = 'a'\nviolation(kind=K)", {"a"}),
    ("violation(kind='a' if x else 'b')", {"a", "b"}),
    ("for w in ('a', 'b'):\n    violation(kind=f'{w}_far' if x else 'c')",
     {"a_far", "b_far", "c"}),
    # as many rows as columns: rows, not one row
    ("for s, k in (('x', 'a'), ('y', 'b')):\n    violation(kind=k)", {"a", "b"}),
    ("for k in ('a', 'b'):\n    violation(kind=k)", {"a", "b"}),
    ("T = {1: 'a', 2: 'b'}\nviolation(kind=T[n])\nviolation(kind=T.get(n, 'c'))",
     {"a", "b", "c"}),
    # a helper's parameter, its default, and one passed on by keyword
    ("def add(k, sev='e'):\n    violation(sev, kind=k)\nadd('a')\nadd(k='b')", {"a", "b"}),
    ("def add(k='a'):\n    violation(kind=k)\nadd()", {"a"}),
    ("def add(**kw):\n    violation(**kw)\nadd(kind='a', ref=1)", {"a"}),
    ("violation(**{'kind': 'a', 'ref': 1})", {"a"}),
    # rows a function returns or yields, and rows appended to a list
    ("def f():\n    return [('a', 1), ('b', 2)]\nfor k, n in f():\n    violation(kind=k)",
     {"a", "b"}),
    ("def f():\n    yield 'a', 1\nfor k, n in f():\n    violation(kind=k)", {"a"}),
    ("def f():\n    out = []\n    out.append(('a', 1))\n    return out\n"
     "for k, n in f():\n    violation(kind=k)", {"a"}),
    # finding-shaped rows
    ("rows = [{'kind': 'a', 'severity': 'error'}]\nfor r in rows:\n"
     "    violation(kind=r['kind'])", {"a"}),
    # a name used again: each use sees its own
    ("def f():\n    for k in ('a',):\n        violation(kind=k)\n"
     "    for k in other():\n        print(k)", {"a"}),
])
def test_what_reaches_a_kind_is_read(tmp_path, src, want):
    assert _read(tmp_path, src) == (want, set())


@pytest.mark.parametrize("src, expr", [
    ("try:\n    pass\nexcept E as e:\n    violation(kind=e.kind)", "e.kind"),
    ("violation(kind=r['check'])", "r['check']"),
    ("for k in rows():\n    violation(kind=k)", "rows()"),
    ("def add(k):\n    violation(kind=k)\nadd(*row)", "add(*row)"),
])
def test_what_it_cannot_follow_is_said(tmp_path, src, expr):
    assert _read(tmp_path, src) == (set(), {expr})


def _gaps(tmp_path, src, kinds, row=None):
    p = tmp_path / "check_x.py"
    p.write_text(src, encoding="utf-8")
    manifest = {"mutants": {f"m{i}": {"check": "check_x", "expect": {"kind": k} if k else {}}
                            for i, k in enumerate(kinds)}}
    return finding_kinds.gaps([{"name": "check_x", "script": p}], manifest,
                              {"check_x": row} if row else {})


SRC = "violation(kind='a')\nviolation(kind='b')\n"


def test_a_kind_no_mutant_names_is_a_gap(tmp_path):
    assert _gaps(tmp_path, SRC, ["a", "b"]) == ([], [])
    assert _gaps(tmp_path, SRC, ["a"]) == ([("check_x", "no planted fault raises b")], [])
    # a mutant that names no kind answers for none
    assert _gaps(tmp_path, SRC, ["a", None])[0] == [("check_x", "no planted fault raises b")]
    assert _gaps(tmp_path, SRC, ["a"], {"no_fault": ["b"]}) == ([], [])
    # strength.py has its own line for a check with no mutant
    assert _gaps(tmp_path, SRC, []) == ([], [])


def test_an_expression_nobody_declared_is_a_gap(tmp_path):
    src = SRC + "violation(kind=e.kind)\n"
    assert _gaps(tmp_path, src, ["a", "b"]) == (
        [("check_x", "can't read the kind 'e.kind'")], [])
    row = {"reads": {"e.kind": ["b", "c"]}}
    assert _gaps(tmp_path, src, ["a", "b"], row) == (
        [("check_x", "no planted fault raises c")], [])


@pytest.mark.parametrize("kinds, row, line", [
    (["a", "b"], {"no_fault": ["b"]}, "check_x: no_fault b, which a mutant now names"),
    (["a", "b"], {"no_fault": ["z"]}, "check_x: no_fault z, which it no longer raises"),
    (["a", "b"], {"reads": {"e.kind": ["a"]}}, "check_x: reads 'e.kind', now followed"),
    (["a", "b", "q"], None, "check_x: a mutant names q, which isn't read from it"),
])
def test_a_line_that_no_longer_holds_is_stale_not_a_gap(tmp_path, kinds, row, line):
    """Only a stale line: the score lays a merge's table over its parent, and
    a kind the merge adds must not charge the parent."""
    assert _gaps(tmp_path, SRC, kinds, row) == ([], [line])


def test_the_table_holds_for_every_verify_check():
    open_, stale = finding_kinds.gaps(verify_all.load_checks(), score_checks.load_manifest())
    assert open_ == [] and stale == []
    listed = [k for r in finding_kinds.load_table().values() for k in r.get("no_fault") or []]
    assert len(listed) <= NO_FAULT_MAX, "a new kind comes with a mutant, not a no_fault line"


def test_a_row_for_a_check_that_left_the_suite_is_stale():
    assert finding_kinds.gaps([], {"mutants": {}}, {"check_gone": {}}) == (
        [], ["check_gone: not in the verify suite"])

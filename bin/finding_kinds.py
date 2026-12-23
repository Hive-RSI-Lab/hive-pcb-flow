"""The finding kinds a check can write, read from its source.

bin/strength.py asks for a planted fault behind each kind a verify check
emits (#1621), so it needs the whole list, not the kinds today's fixtures
happen to raise. kinds(paths) finds each finding a script builds (a call of
`violation`) and follows what reaches its `kind`: a literal, a constant,
either arm of an if-expression, the parts of an f-string, a local name (the
bindings that use can see), a loop over rows, a tuple a function returns or
yields, a `**{... "kind": "x"}`, a helper's parameter back to each call of
that helper, and `row["kind"]` back to the finding-shaped dicts (a "kind" and
a "severity") the same files write.

It reads only the files it is given: a check whose kinds come out of another
module lists that module under `modules` in tests/golden/finding_kinds.yaml.
An expression it can't follow (an exception's attribute, another tool's row)
comes back in `unread`, never left out in silence, and that file's `reads`
says what it can hold. The one blind spot is a loop over rows built several
ways: a way it can't place is dropped where another gave it rows.

gaps(checks, manifest) holds the two against tests/golden's mutants.
"""
from __future__ import annotations

import ast
import itertools
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "tests" / "golden" / "finding_kinds.yaml"
_DEPTH = 8      # helper -> caller -> caller ...: deeper than any script here
_FUNC = (ast.FunctionDef, ast.AsyncFunctionDef)


class _Reader:
    def __init__(self, trees: list[ast.Module]):
        self.parent: dict = {}
        self.calls: list[ast.Call] = []
        self.defs: dict[str, list] = {}
        self.binds: dict = {}       # scope -> its assignments and loops
        self.adds: dict = {}        # (how, name) -> (scope, what's added)
        self.rows: list | None = []        # "kind" values of finding-shaped dicts
        self.unread: set[str] = set()
        self.open: set = set()      # names being followed: `x = f(x)` ends
        nodes = [n for t in trees for n in ast.walk(t)]
        for n in nodes:
            for c in ast.iter_child_nodes(n):
                self.parent[c] = n
        for n in nodes:
            if isinstance(n, ast.Call):
                self.calls.append(n)
                how = getattr(n.func, "attr", "")
                if how in ("append", "setdefault") and n.args \
                        and isinstance(n.func.value, ast.Name):
                    self.adds.setdefault((how, n.func.value.id), []).append(
                        (self.scope(n), n.args[0] if how == "append"
                         else ast.Tuple(n.args)))
            elif isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name):
                self.adds.setdefault(("append", n.target.id), []).append(
                    (self.scope(n), n.value))
            elif isinstance(n, _FUNC):
                self.defs.setdefault(n.name, []).append(n)
            elif isinstance(n, (ast.Assign, ast.For, ast.comprehension)) or (
                    isinstance(n, ast.AnnAssign) and n.value is not None):
                self.binds.setdefault(self.scope(n), []).append(n)
            elif isinstance(n, ast.Dict):
                row = {k.value: v for k, v in zip(n.keys, n.values)
                       if isinstance(k, ast.Constant)}
                if {"kind", "severity"} <= set(row):
                    self.rows.append(row["kind"])

    def scope(self, node):
        """The function a node sits in, else its module."""
        p = self.parent[node]
        while not isinstance(p, (*_FUNC, ast.Module)):
            p = self.parent[p]
        return p

    def scopes(self, node):
        """The function a node sits in and each one around it, the module
        last."""
        while not isinstance(node, ast.Module):
            node = self.scope(node)
            yield node

    def calls_of(self, fn) -> list:
        """The calls that reach fn: the nearest def of that name around the
        call, else the one another of these files imports. `rows.add(x)` is
        not a script's own add()."""
        out = []
        for c in self.calls:
            if getattr(c.func, "id", None) != fn.name:
                continue
            near = [d for s in self.scopes(c) for d in self.defs[fn.name]
                    if self.scope(d) is s]
            if fn in (near[:1] or self.defs[fn.name]):
                out.append(c)
        return out

    def give_up(self, node) -> set:
        self.unread.add(" ".join(ast.unparse(node).split())[:80])
        return set()

    def values(self, node, depth=0) -> set:
        """What an expression can hold, None included."""
        if depth > _DEPTH:
            return self.give_up(node)
        if isinstance(node, ast.Constant):
            return {node.value}
        if isinstance(node, ast.IfExp):
            return self.values(node.body, depth) | self.values(node.orelse, depth)
        if isinstance(node, ast.BoolOp):
            return set().union(*(self.values(v, depth) for v in node.values))
        if isinstance(node, ast.JoinedStr):
            parts = [[p.value] if isinstance(p, ast.Constant)
                     else sorted(map(str, self.values(p.value, depth + 1)
                                     - {None}))
                     for p in node.values]
            return {"".join(c) for c in itertools.product(*parts)}
        if isinstance(node, ast.Name):
            return self.name(node, depth)
        if isinstance(node, ast.Subscript):
            return self.item(node, node.value, node.slice, depth)
        if isinstance(node, ast.Call) and node.args \
                and getattr(node.func, "attr", "") == "get":
            return self.item(node, node.func.value, node.args[0], depth).union(
                *(self.values(d, depth + 1) for d in node.args[1:]))
        return self.give_up(node)

    def item(self, node, base, key, depth) -> set:
        """TABLE[key] over a dict of constants, and row["kind"]."""
        tables = self.bound(base) if isinstance(base, ast.Name) else [base]
        for t in tables:
            if isinstance(t, ast.Dict) and t.values and all(
                    isinstance(x, ast.Constant) for x in t.values):
                return {v.value for k, v in zip(t.keys, t.values)
                        if not isinstance(key, ast.Constant)
                        or getattr(k, "value", None) == key.value}
        if getattr(key, "value", None) == "kind" and self.rows != []:
            if self.rows is None:       # a row copied from a row
                return set()
            rows, self.rows = self.rows, None
            try:
                return set().union(*(self.values(v, depth + 1) for v in rows))
            finally:
                self.rows = rows
        return self.give_up(node)

    def bound(self, name: ast.Name) -> list:
        """The expressions a name is given, in the nearest scope that gives
        it any: `x = E`, and the matching column of a loop over rows."""
        key = (self.scope(name), name.id)
        if key in self.open:
            return []
        self.open.add(key)
        try:
            for where in self.scopes(name):
                near = [(n, x) for n in self.binds.get(where, ())
                        if (x := self.binding(n, name.id))]
                if where is self.scope(name):
                    near = self.reaching(near, name)
                got = [v for _, x in near for v in x]
                if got or self.has_param(where, name.id):
                    return got
            return []
        finally:
            self.open.discard(key)

    def around(self, node) -> dict:
        """Each statement around a node, to the field of it the node is in"""
        out = {}
        while node in self.parent:
            p = self.parent[node]
            out[p] = next(f for f, v in ast.iter_fields(p)
                          if v is node or isinstance(v, list) and node in v)
            node = p
        return out

    def reaching(self, near: list, use) -> list:
        """The bindings of a name that one use of it can see. A long audit
        reuses `hit` and `kind` in loop after loop: the last one that always
        runs before the use hides those above it, and one below the use
        counts only when a loop holds both."""
        at = self.around(use)
        loops = {n for n in at if isinstance(n, (ast.For, ast.While))}
        line, start = use.lineno, 0
        for n, _ in near:
            if isinstance(n, ast.comprehension):
                if self.parent[n] in at:
                    return [(m, x) for m, x in near if m is n]
                continue
            p, field = next(iter(self.around(n).items()))
            hides = n in at and at[n] == "body" if isinstance(n, ast.For) \
                else at.get(p) == field and n.end_lineno < line
            if hides:
                start = max(start, n.lineno)
        return [(n, x) for n, x in near if not isinstance(n, ast.comprehension)
                and start <= n.lineno
                and (n.lineno <= line or loops & set(self.around(n)))]

    @staticmethod
    def has_param(fn, name: str) -> bool:
        if not isinstance(fn, _FUNC):
            return False
        a = fn.args
        return name in [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs]

    def binding(self, n, name: str) -> list:
        """What one assignment or loop puts in `name`: [] when it isn't a
        target of it."""
        targets = n.targets if isinstance(n, ast.Assign) else [n.target]
        if not any(isinstance(t, ast.Name) and t.id == name
                   for tt in targets for t in ast.walk(tt)):
            return []
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            return [x for t in targets for x in self.column(t, n.value, name)]
        rows, pairs = n.iter, False
        if isinstance(rows, ast.Call) and not rows.args \
                and getattr(rows.func, "attr", "") == "items":
            rows, pairs = rows.func.value, True
        if isinstance(rows, ast.Name):
            rows = next(iter(self.bound(rows)), rows)
        made = self.made(n.iter, len(n.target.elts)) \
            if isinstance(n.target, ast.Tuple) else []
        if made:
            each = made
        elif isinstance(rows, ast.Dict) and all(rows.keys):
            each = [ast.Tuple([k, v]) if pairs else k
                    for k, v in zip(rows.keys, rows.values)]
        elif isinstance(rows, (ast.Tuple, ast.List)) and not pairs:
            each = rows.elts
        else:
            each = [n.iter]
        return [x for r in each for x in self.column(n.target, r, name)]

    def column(self, target, value, name: str) -> list:
        """The part of `value` that lands on `name` in `target`."""
        if isinstance(target, ast.Name):
            return [value] if target.id == name else []
        if not isinstance(target, (ast.Tuple, ast.List)):
            return []       # x[i] = ..., x.a = ...
        if isinstance(value, (ast.Tuple, ast.List)) \
                and len(value.elts) == len(target.elts):
            return [x for t, v in zip(target.elts, value.elts)
                    for x in self.column(t, v, name)]
        if isinstance(value, ast.IfExp):
            return self.column(target, value.body, name) + \
                self.column(target, value.orelse, name)
        made = self.made(value, len(target.elts))
        return [x for r in made for x in self.column(target, r, name)] \
            or [value]

    def made(self, node, n: int, seen=()) -> list:
        """The literal n-tuples in what an expression makes: a list's own, a
        name's (what it is given, appended and `+=`d), and those a function
        of these files returns or yields. A tuple of another length is a
        note beside the rows, not one of them."""
        if node in seen:
            return []
        seen = (*seen, node)
        more: list = []
        if isinstance(node, ast.Tuple) and node.elts \
                and isinstance(node.elts[-1], ast.Starred):     # (x, *row)
            head = node.elts[:-1]
            return [ast.Tuple(head + t.elts) for t in self.made(
                node.elts[-1].value, n - len(head), seen)]
        if isinstance(node, ast.Tuple) and len(node.elts) == n and not all(
                isinstance(x, (ast.Tuple, ast.List)) and len(x.elts) == n
                for x in node.elts):    # n rows of n are rows, not a row
            return [node]
        if isinstance(node, (ast.Tuple, ast.List)):
            more = node.elts
        elif isinstance(node, ast.IfExp):
            more = [node.body, node.orelse]
        elif isinstance(node, (ast.ListComp, ast.GeneratorExp)):
            more = [node.elt]
        elif isinstance(node, ast.Name):
            more = self.bound(node) + self.added(node)
            fn = self.scope(node)
            if self.has_param(fn, node.id):
                more = more + self.passed(fn, node.id)[0]
        elif isinstance(node, ast.Call):
            called = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if called == "chain":
                more = node.args
            elif called == "items" and n == 2 \
                    and isinstance(node.func.value, ast.Name):
                return self.added(node.func.value, "setdefault")
            for fn in self.defs.get(called, ()):
                more = more + [x.value for x in ast.walk(fn) if x.__class__
                               in (ast.Return, ast.Yield, ast.YieldFrom)
                               and x.value is not None and self.scope(x) is fn]
        return [t for x in more for t in self.made(x, n, seen)]

    def added(self, name: ast.Name, how: str = "append") -> list:
        """What `name.append(x)` and `name += x` put in a list, or the
        (key, value) pairs `name.setdefault(k, v)` puts in a dict."""
        return [x for where, x in self.adds.get((how, name.id), ())
                if where is self.scope(name)]

    def name(self, node, depth) -> set:
        got = self.bound(node)
        out = set().union(*(self.values(v, depth + 1) for v in got))
        for fn in self.scopes(node):
            if self.has_param(fn, node.id):
                return out | self.param(fn, node, depth)
        return out if got else self.give_up(node)

    def param(self, fn, node, depth) -> set:
        """What each call of fn passes for the parameter `node` names."""
        given, bare = self.passed(fn, node.id)
        for c in bare:
            self.give_up(c)
        return set().union(*(self.values(x, depth + 1) for x in given))

    def passed(self, fn, name: str) -> tuple[list, list]:
        """-> (what the calls of fn pass for a parameter, its default where
        one passes nothing; the calls that can't be told)."""
        a = fn.args
        pos = [x.arg for x in a.posonlyargs + a.args]
        given = dict(zip(reversed(pos), reversed(a.defaults)))
        given.update({x.arg: d for x, d in zip(a.kwonlyargs, a.kw_defaults) if d})
        i = pos.index(name) if name in pos else len(pos)
        out: list = []
        bare: list = []
        for c in self.calls_of(fn):
            kw = [k.value for k in c.keywords if k.arg == name]
            if kw:
                out.append(kw[0])
            elif i < min(len(c.args), len(pos)) and not any(
                    isinstance(x, ast.Starred) for x in c.args[:i + 1]):
                out.append(c.args[i])
            elif name in given:
                out.append(given[name])
            else:
                bare.append(c)
        return out, bare

    def spread(self, node, depth) -> set | None:
        """The kinds a `**expr` carries: None when it holds no kind."""
        if depth > _DEPTH:
            return self.give_up(node)
        if isinstance(node, ast.Dict):
            got = None
            for k, v in zip(node.keys, node.values):    # the last one wins
                if k is None:
                    inner = self.spread(v, depth + 1)
                    got = inner if inner is not None else got
                elif getattr(k, "value", None) == "kind":
                    got = self.values(v, depth + 1)
            return got
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "dict":
            return self.of_call(node, depth + 1)
        if isinstance(node, ast.IfExp):
            return self.either([self.spread(x, depth + 1)
                                for x in (node.body, node.orelse)])
        if isinstance(node, ast.Name):
            fn = self.scope(node)
            va = fn.args.kwarg if isinstance(fn, _FUNC) else None
            if va is not None and va.arg == node.id:
                return self.either([self.of_call(c, depth + 1)
                                    for c in self.calls_of(fn)])
            return self.either([self.spread(v, depth + 1)
                                for v in self.bound(node)])
        return None

    @staticmethod
    def either(arms: list) -> set | None:
        arms = [a for a in arms if a is not None]
        return set().union(*arms) if arms else None

    def of_call(self, call, depth=0) -> set | None:
        """The kinds a call's own `kind=` or `**` gives it."""
        got = None
        for k in call.keywords:
            if k.arg == "kind":
                return self.values(k.value, depth)
            if k.arg is None:
                s = self.spread(k.value, depth)
                got = s if s is not None else got
        return got


def kinds(paths: list[Path]) -> tuple[set[str], set[str]]:
    """-> (the kinds the findings in these files carry, the expressions it
    couldn't follow)."""
    r = _Reader([ast.parse(Path(p).read_text(encoding="utf-8")) for p in paths])
    out: set = set()
    for c in r.calls:
        if getattr(c.func, "id", getattr(c.func, "attr", None)) == "violation":
            out |= r.of_call(c) or set()
    return {k for k in out if isinstance(k, str)}, r.unread


def load_table() -> dict:
    return yaml.safe_load(TABLE.read_text(encoding="utf-8")) or {}


def gaps(checks: list[dict], manifest: dict,
         table: dict | None = None) -> tuple[list[tuple[str, str]], list[str]]:
    """-> (each (check, what) no planted fault answers for, the lines of the
    table that no longer hold). A check with no mutant at all is left to
    strength.py's own line for it.

    A stale line isn't an uncaught fault: the score lays a merge's copy of
    tests/golden over its parent, where a line for a kind the merge adds is
    stale, and charging the parent for it would read as a gain. The tests
    fail on one instead."""
    import verify_all
    table = load_table() if table is None else table
    named: dict[str, set] = {}
    for m in manifest["mutants"].values():
        named.setdefault(m["check"], set()).add(
            (m.get("expect") or {}).get("kind"))
    open_, stale = [], []
    for c in checks:
        n = c["name"]
        if n not in named:
            continue
        row = table.get(n) or {}
        got, unread = kinds([verify_all.check_script(c)] + [
            ROOT / m for m in row.get("modules") or []])
        reads, listed = row.get("reads") or {}, set(row.get("no_fault") or [])
        for expr in sorted(unread - set(reads)):
            open_.append((n, f"can't read the kind {expr!r}"))
        got = got.union(*reads.values())
        for k in sorted(got - named[n] - listed):
            open_.append((n, f"no planted fault raises {k}"))
        stale += [f"{n}: reads {e!r}, now followed" for e in sorted(set(reads) - unread)]
        stale += [f"{n}: no_fault {k}, which it no longer raises"
                  for k in sorted(listed - got)]
        stale += [f"{n}: no_fault {k}, which a mutant now names"
                  for k in sorted(listed & named[n])]
        stale += [f"{n}: a mutant names {k}, which isn't read from it"
                  for k in sorted(named[n] - {None} - got)]
    stale += [f"{n}: not in the verify suite"
              for n in sorted(set(table) - {c["name"] for c in checks})]
    return open_, stale

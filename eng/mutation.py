"""Seeded-fault bench: how much of what a checker should find it finds, and
how much it finds that isn't there.

General parent: mutation testing (fault injection). Known faults are planted
into known-good artifacts, the checker runs on each mutant and on the clean
artifact, and a mutant counts as caught when the mutant run raises a finding
the clean run did not, at the place the fault was planted. The findings on
the clean artifacts are the false side: each is false unless a triage entry
judges it a real defect of that artifact, with a reason. A finding whose
`severity` is `info` is a note, not a claim of a defect: on a clean
artifact it is counted as info, apart from the false ones.

Parent: mutation testing of checks
Domains: requirements

Nothing here knows what an artifact is. A domain adapter supplies:

- `load(name) -> artifact`: one clean artifact (a netlist, a CAD model, an
  RTL module, a spreadsheet of loads);
- operators: objects with `name`, `cls` (the fault class it stands for),
  `sites(artifact) -> list` and `apply(artifact, site) -> Mutant | None`.
  `apply` must not change `artifact` in place;
- `check(artifact) -> list[dict]`: the checker. A finding is a dict; the
  default key and match read `kind`, `net`, `refs` and `at` (any names work
  if the adapter passes its own `key` and `match`).

`at` is the precise places a finding points at (a pin, a cell, a port), as
opposed to `refs`, the whole parts it names. When findings carry it, a
mutant finding that shares a kind and a place with a clean finding is the
clean finding again, not a new one (its refs may have grown or its
connection been renamed), and a mutant's `expect` can name the places the
fault touched so a finding elsewhere on the same big part is collateral.

Every callable passed to `run` with `workers > 1` must be importable by name
(module-level), since each artifact runs in its own process.

Report schema `eng-mutation/1`: per operator, per class and overall, the
mutants planted, caught and the catch rate; per artifact, the clean findings,
those triaged real, the false ones and the info ones. Reports written
before info had its own count hold their info findings in `false`;
`false_and_info` splits either kind, so `table` and `compare` read both
alike. `compare(before, after)` gives the
deltas a PR shows. Domain adapters: pcb-flow's is scripts/seeded_bench.py.
"""
from __future__ import annotations

import hashlib
import json
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Protocol

SCHEMA = "eng-mutation/1"


@dataclass
class Mutant:
    """One planted fault. `expect` says where a finding must land to count:
    any of `refs` (names of the parts involved), `nets` (names of the
    connections involved) or `at` (the precise places, matched against a
    finding's `at`); `kinds`, when given, narrows it to those finding
    kinds. Name a big part in `at` by its place, not in `refs`, when the
    fault touches one place on it. `by_kind` maps a finding kind to its
    own `refs`/`nets`/`at`, which replace the mutant-wide ones for that
    kind, and may add `role`: then only the part the finding names in its
    field of that name counts (a finding naming two parts says which is
    the driver in a `driver` field; a checker may sort its `refs`, so
    their order says nothing).

    `gone` names the parts the fault removed and `renamed` maps a
    connection the fault renamed (mutant name -> clean name). A clean
    finding that named a removed part, or sat on a renamed connection,
    would otherwise come back on the mutant with a new identity and count
    as caught though nothing new was found; the bench keys both runs
    without them."""
    op: str
    cls: str
    site: str
    artifact: Any
    expect: dict
    note: str = ""
    gone: list = field(default_factory=list)
    renamed: dict = field(default_factory=dict)


class Operator(Protocol):
    name: str
    cls: str

    def sites(self, artifact: Any) -> list: ...

    def apply(self, artifact: Any, site: Any) -> Mutant | None: ...


def default_key(f: dict) -> tuple:
    """A finding's identity across two runs: what it is and where, not how
    it is worded."""
    return (f.get("kind"), f.get("net"), tuple(sorted(f.get("refs") or ())))


def _without(f: dict, gone: Iterable[str]) -> dict:
    """F with the removed parts taken out of its `refs`."""
    gone = set(gone)
    if not gone or not f.get("refs"):
        return f
    return {**f, "refs": [r for r in f["refs"] if r not in gone]}


def _renamed(f: dict, renamed: dict) -> dict:
    """F with its `net` put back to the clean artifact's name."""
    if not renamed or f.get("net") not in renamed:
        return f
    return {**f, "net": renamed[f["net"]]}


def places(f: dict) -> set:
    """The (kind, place) pairs of a finding's `at`."""
    return {(f.get("kind"), a) for a in f.get("at") or ()}


def _seen_clean(at: set, clean_at: set) -> bool:
    """Every place a finding names was already found on the clean artifact.
    One shared place is not enough: a finding that also names a new pin
    is new there."""
    return bool(at) and at <= clean_at


def default_match(f: dict, expect: dict) -> bool:
    kinds = expect.get("kinds")
    if kinds and f.get("kind") not in kinds:
        return False
    own = (expect.get("by_kind") or {}).get(f.get("kind"))
    if own is not None:
        expect = own
    refs = set(expect.get("refs") or ())
    nets = set(expect.get("nets") or ())
    at = set(expect.get("at") or ())
    frefs = list(f.get("refs") or ())
    if expect.get("role"):
        who = f.get(expect["role"])
        frefs = [who] if isinstance(who, str) else list(who or ())
    return bool(refs & set(frefs)) or bool(
        at & set(f.get("at") or ())) or (
        f.get("net") is not None and f.get("net") in nets)


def triage_verdict(f: dict, artifact: str, triage: Iterable[dict]) -> dict | None:
    """The triage entry that judges finding `f` on `artifact`, if any. An
    entry names `artifact`, `kind` and any of `net`, `refs`; it matches a
    finding with that kind whose net is that net and whose refs include the
    entry's. `verdict` is `real` or `false`, `reason` says why."""
    for t in triage:
        if t.get("artifact") not in (None, artifact):
            continue
        if t.get("kind") != f.get("kind"):
            continue
        if "net" in t and t["net"] != f.get("net"):
            continue
        if t.get("refs") and not set(t["refs"]) <= set(f.get("refs") or ()):
            continue
        return t
    return None


@dataclass
class _Job:
    name: str
    load: Callable[[str], Any]
    operators: list
    check: Callable[[Any], list]
    key: Callable[[dict], tuple]
    match: Callable[[dict, dict], bool]
    per_op: int
    seed: int
    triage: list = field(default_factory=list)


def _run_one(job: _Job) -> dict:
    t0 = time.monotonic()
    art = job.load(job.name)
    try:
        clean = job.check(art)
    except Exception as e:  # one artifact's fault is reported, not fatal
        return {"artifact": job.name, "clean_findings": 0, "real": [],
                "false": [], "info": [],
                "seconds": round(time.monotonic() - t0, 2),
                "mutants": [{"op": "(clean)", "cls": "(clean)", "site": None,
                             "error": f"check: {e!r}"}]}
    clean_keys = {job.key(f) for f in clean}
    clean_at = set().union(*(places(f) for f in clean)) if clean else set()
    keys_without: dict[tuple, set] = {}
    real, false, info = [], [], []
    for f in clean:
        t = triage_verdict(f, job.name, job.triage)
        # a real verdict moves a finding off the false side only with its
        # reason written: an entry with none is no verdict
        if t and t.get("verdict") == "real" and str(t.get("reason") or "").strip():
            real.append({**_brief(f), "reason": t.get("reason", "")})
        elif is_info(f):
            info.append({**_brief(f), "triaged": bool(t)})
        else:
            false.append({**_brief(f), "triaged": bool(t)})
    mutants = []
    for op in job.operators:
        # one stream per operator: adding or changing an operator leaves
        # the sites every other operator picks as they were
        rng = random.Random(f"{job.seed}:{job.name}:{op.name}")
        try:
            sites = list(op.sites(art))
        except Exception as e:  # an operator's fault is reported, not fatal
            mutants.append({"op": op.name, "cls": op.cls, "site": None,
                            "error": f"sites: {e!r}"})
            continue
        rng.shuffle(sites)
        planted = 0
        for site in sites:
            if planted >= job.per_op:
                break
            try:
                m = op.apply(art, site)
            except Exception as e:
                mutants.append({"op": op.name, "cls": op.cls, "site": str(site),
                                "error": f"apply: {e!r}"})
                continue
            if m is None:
                continue
            planted += 1
            try:
                found = job.check(m.artifact)
            except Exception as e:
                mutants.append({"op": m.op, "cls": m.cls, "site": m.site,
                                "error": f"check: {e!r}"})
                continue
            gone = tuple(sorted(m.gone or ()))
            if gone and gone not in keys_without:
                keys_without[gone] = clean_keys | {
                    job.key(_without(f, gone)) for f in clean}
            ck = keys_without.get(gone, clean_keys)
            new = [f for f in found
                   if job.key(_without(_renamed(f, m.renamed or {}), gone))
                   not in ck and not _seen_clean(places(f), clean_at)]
            hits = [f for f in new if job.match(f, m.expect)]
            mutants.append({
                "op": m.op, "cls": m.cls, "site": m.site, "note": m.note,
                "expect": m.expect, "caught": bool(hits),
                "by": sorted({f.get("kind") or "?" for f in hits}),
                # an info note that names the fault counts as a catch; a
                # mutant caught by info notes alone is marked, and counted
                # in the summary, since info costs nothing on the false side
                "info_only": bool(hits) and all(is_info(f) for f in hits),
                "hits": [{k: f.get(k) for k in ("kind", "net", "at", "severity")
                          if f.get(k) is not None} for f in hits[:3]],
                "collateral": len(new) - len(hits)})
    return {"artifact": job.name, "clean_findings": len(clean),
            "real": real, "false": false, "info": info, "mutants": mutants,
            "seconds": round(time.monotonic() - t0, 2)}


def is_info(f: dict) -> bool:
    """A finding that is a note (severity info), not a claim of a defect."""
    return f.get("severity") == "info"


def false_and_info(rep: dict) -> tuple[int, int]:
    """(false, info) findings on a report's clean artifacts, read from its
    per-artifact lists, so a report written before info had its own count
    (its info findings among `false`) splits the same way. Such a report's
    stored `false_findings` and `false_per_artifact` still hold the two
    together: read the split from here, not from those fields."""
    false = info = 0
    for a in rep.get("per_artifact") or []:
        for f in a.get("false") or []:
            if is_info(f):
                info += 1
            else:
                false += 1
        info += len(a.get("info") or [])
    return false, info


def _brief(f: dict) -> dict:
    return {k: f.get(k) for k in ("kind", "net", "refs", "severity", "msg")
            if f.get(k) is not None}


def _rate(caught: int, n: int) -> float | None:
    return round(caught / n, 4) if n else None


def run(names: list[str], load: Callable[[str], Any], operators: list,
        check: Callable[[Any], list], *, key=default_key, match=default_match,
        per_op: int = 3, seed: int = 0, triage: list | None = None,
        workers: int = 1, weights: dict | None = None,
        label: str = "") -> dict:
    """Plant up to `per_op` faults per operator in each artifact (sites
    picked by `seed`, so two runs plant the same faults) and score `check`.
    `weights` (class -> weight, e.g. how often the class shows in a defect
    corpus) adds a class-weighted catch rate beside the plain one."""
    jobs = [_Job(n, load, operators, check, key, match, per_op, seed,
                 list(triage or ())) for n in names]
    th = _hash(list(triage or ()))
    oh = _hash(sorted((op.name, op.cls) for op in operators))
    ah = _hash(sorted(names))
    t0 = time.monotonic()
    if workers > 1 and len(jobs) > 1:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            per = list(ex.map(_run_one, jobs))
    else:
        per = [_run_one(j) for j in jobs]
    return summarize(per, weights=weights, label=label, seed=seed,
                     per_op=per_op, triage_hash=th, operators_hash=oh,
                     artifacts_hash=ah,
                     seconds=round(time.monotonic() - t0, 1))


def _hash(x) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, default=str)
                          .encode()).hexdigest()[:12]


def summarize(per: list[dict], *, weights: dict | None = None, **meta) -> dict:
    by_op: dict[str, list[int]] = {}
    by_cls: dict[str, list[int]] = {}
    errors = []
    for a in per:
        for m in a["mutants"]:
            if "error" in m:
                errors.append({"artifact": a["artifact"], **m})
                # a planted fault that crashed the check is a miss, not
                # a mutant that never was (apply/sites faults planted none)
                if not str(m["error"]).startswith("check:") or \
                        m["op"] == "(clean)":
                    continue
                m = {**m, "caught": False}
            for d, k in ((by_op, m["op"]), (by_cls, m["cls"])):
                c = d.setdefault(k, [0, 0])
                c[0] += 1
                c[1] += int(m["caught"])
    n = sum(v[0] for v in by_op.values())
    caught = sum(v[1] for v in by_op.values())
    by_info = sum(1 for a in per for m in a["mutants"]
                  if "error" not in m and m.get("info_only"))
    weighted = None
    if weights:
        w = {c: weights.get(c, 0) for c in by_cls if by_cls[c][0]}
        tot = sum(w.values())
        if tot:
            weighted = round(sum(w[c] * by_cls[c][1] / by_cls[c][0]
                                 for c in w) / tot, 4)
    clean = sum(a["clean_findings"] for a in per)
    real = sum(len(a["real"]) for a in per)
    false = sum(len(a["false"]) for a in per)
    info = sum(len(a.get("info") or []) for a in per)
    return {
        "schema": SCHEMA, **meta,
        "artifacts": len(per),
        "mutants": n, "caught": caught, "catch_rate": _rate(caught, n),
        "caught_info_only": by_info,
        # the rate an info note can't move: info-only catches left out
        "catch_rate_no_info": _rate(caught - by_info, n),
        "catch_rate_weighted": weighted,
        "clean_findings": clean, "triaged_real": real, "false_findings": false,
        "false_per_artifact": round(false / len(per), 3) if per else None,
        "info_findings": info,
        "by_class": {k: {"n": v[0], "caught": v[1], "rate": _rate(v[1], v[0])}
                     for k, v in sorted(by_cls.items())},
        "by_op": {k: {"n": v[0], "caught": v[1], "rate": _rate(v[1], v[0])}
                  for k, v in sorted(by_op.items())},
        "errors": errors,
        "per_artifact": per,
    }


class Mismatch(ValueError):
    """Two reports that are not of the same bench."""


def compare(before: dict, after: dict) -> dict:
    """What changed between two reports of the same bench: the rates and,
    per class, the counts. Raises Mismatch when the seed, per_op, triage,
    operators or artifacts differ (different faults, or the false side
    judged by other rules). The checker is what the two runs compare, so it
    may differ."""
    for k in ("seed", "per_op", "triage_hash", "operators_hash",
              "artifacts_hash"):
        if before.get(k) != after.get(k):
            raise Mismatch(f"{k} differs: {before.get(k)!r} vs "
                           f"{after.get(k)!r}; rerun both with the same "
                           "settings")
    fb, fa = false_and_info(before), false_and_info(after)
    # info notes cost nothing on the false side, so a checker that adds
    # them at every seeded site would raise catch_rate alone: compare
    # carries the info-only catches and the rate without them (a report
    # from before info_only has neither: 0 and None)
    out = {"catch_rate": [before.get("catch_rate"), after.get("catch_rate")],
           "catch_rate_no_info": [before.get("catch_rate_no_info"),
                                  after.get("catch_rate_no_info")],
           "caught_info_only": [before.get("caught_info_only", 0),
                                after.get("caught_info_only", 0)],
           "catch_rate_weighted": [before.get("catch_rate_weighted"),
                                   after.get("catch_rate_weighted")],
           "false_findings": [fb[0], fa[0]],
           "info_findings": [fb[1], fa[1]],
           "mutants": [before.get("mutants"), after.get("mutants")],
           "by_class": {}}
    for c in sorted(set(before.get("by_class", {})) | set(after.get("by_class", {}))):
        b = before.get("by_class", {}).get(c, {})
        a = after.get("by_class", {}).get(c, {})
        out["by_class"][c] = {"before": [b.get("caught"), b.get("n")],
                              "after": [a.get("caught"), a.get("n")]}
    newly = []
    bm = {(p["artifact"], m["op"], m["site"]): m["caught"]
          for p in before.get("per_artifact", []) for m in p["mutants"]
          if "error" not in m}
    for p in after.get("per_artifact", []):
        for m in p["mutants"]:
            k = (p["artifact"], m.get("op"), m.get("site"))
            if "error" not in m and k in bm and bm[k] != m["caught"]:
                newly.append({"artifact": k[0], "op": k[1], "site": k[2],
                              "now": "caught" if m["caught"] else "missed"})
    out["flipped"] = newly
    return out


def table(rep: dict) -> str:
    """The report as a short text table: one line per class, then totals."""
    lines = [f"{'class':28} {'caught':>7} {'n':>5} {'rate':>6}"]
    for c, v in rep["by_class"].items():
        lines.append(f"{c:28} {v['caught']:>7} {v['n']:>5} "
                     f"{(v['rate'] or 0) * 100:>5.0f}%")
    lines.append(f"{'all':28} {rep['caught']:>7} {rep['mutants']:>5} "
                 f"{(rep['catch_rate'] or 0) * 100:>5.0f}%")
    if rep.get("catch_rate_weighted") is not None:
        lines.append(f"class-weighted catch rate {rep['catch_rate_weighted'] * 100:.0f}%")
    if rep.get("caught_info_only"):
        lines.append(f"caught by info notes alone: {rep['caught_info_only']} "
                     f"(catch rate without them "
                     f"{(rep.get('catch_rate_no_info') or 0) * 100:.0f}%)")
    false, info = false_and_info(rep)
    lines.append(f"false findings on {rep['artifacts']} clean artifacts: "
                 f"{false} ({rep['triaged_real']} more judged real)")
    lines.append(f"info findings on them: {info} (false and info together: "
                 f"{false + info}, the false count before info had its own)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """`python -m eng.mutation table REPORT` or `compare BEFORE AFTER`."""
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) == 2 and a[0] == "table":
        print(table(json.load(open(a[1], encoding="utf-8"))))
        return 0
    if len(a) == 3 and a[0] == "compare":
        try:
            d = compare(json.load(open(a[1], encoding="utf-8")),
                        json.load(open(a[2], encoding="utf-8")))
        except Mismatch as e:
            print(f"compare: {e}", file=sys.stderr)
            return 1
        print(json.dumps(d, indent=1))
        return 0
    print(main.__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())

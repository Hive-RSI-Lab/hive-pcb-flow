"""The simulator against circuits somebody really measured.

Parent: validation of a numerical model against published measurements

One YAML per case in cases/ holds the circuit (a block spec, taken from the
published schematic), what was read off the published measurement, and the
number predicted before anyone had read it. This module runs the cases and
scores them.

    load_cases()              every case, sorted by id
    predict(case)             {row key: simulated value} with today's engine
    error(kind, sim, meas)    the error as cases/allowed.yaml counts that kind
    compare(cases)            one row per number: blind, now, measured, errors
    typical(rows, col)        median and worst |error| per kind of number
    markdown(rows)            the table in MEASURED.md

    python -m eng.sim.measured predict ID...     print predictions
    python -m eng.sim.measured freeze ID...      write them as `blind` (once)
    python -m eng.sim.measured accept ID...      write today's error as `err`
                                                 (--worse: even if larger)
    python -m eng.sim.measured table [--write]   rerun everything, make table

A case file:

    id, block, title, doc, url     what it is and where it was published;
                                   `calc` in place of `block` for a sum of
                                   eng.calcs, its inputs in `spec`
    schematic, plot                pages and figures
    qualifies                      why the plot is a measurement
    group                          "find" (fixes may be made from it) or
                                   "hold" (kept back to test a fix)
    spec                           the block's spec dict
    notes                          choices made reading the schematic
    rows: - key                    short name of the number
            kind                   a kind in allowed.yaml
            metric                 key in the bench's nominal results
            with                   optional spec keys that differ for this
                                   number (its own load, input or surge)
            scale                  optional factor on the metric (default 1)
            defn                   what exactly to read off the plot
            blind                  predicted before the plot was read
            seen                   true when the document's text gave the
                                   value away before a prediction: `blind`
                                   stays null and the blind score leaves the
                                   row out
            meas, read             the measured value and how well the plot
                                   can be read (+-)
            err                    the error the engine is held to (`accept`)
            cause                  why it missed, when it did
"""
from __future__ import annotations

import argparse
import math
import statistics
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
CASES = HERE / "cases"
TABLE = HERE / "MEASURED.md"


def _num(x):
    """YAML 1.1 reads 1e-6 as text; make every numeric string a number."""
    if isinstance(x, dict):
        return {k: _num(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_num(v) for v in x]
    if isinstance(x, str):
        try:
            return float(x)
        except ValueError:
            return x
    return x


def allowed() -> dict:
    return _num(yaml.safe_load((CASES / "allowed.yaml").read_text("utf-8")))


def case_path(cid: str) -> Path:
    return CASES / f"{cid}.yaml"


def load_case(cid: str) -> dict:
    case = yaml.safe_load(case_path(cid).read_text("utf-8"))
    case["spec"] = _num(case["spec"])
    for row in case["rows"]:
        for k in ("blind", "meas", "read", "err", "scale", "with"):
            if k in row:
                row[k] = _num(row[k])
    return case


def load_cases() -> list[dict]:
    return [load_case(p.stem) for p in sorted(CASES.glob("*.yaml"))
            if p.stem != "allowed"]


def predict(case: dict, solver=None, workers: int = 2) -> dict:
    """Nominal values, typical parts, at the temperature of the test."""
    if "calc" in case:
        from eng import calcs
        return {r["key"]: calcs.run(case["calc"], {
                    **case["spec"], **(r.get("with") or {})})[r["metric"]]
                * r.get("scale", 1) for r in case["rows"]}
    from eng import sim
    from eng.sim import blocks
    from eng.sim.bench import run_bench
    solver, runs, out = solver or sim.get("ngspice"), {}, {}
    for r in case["rows"]:
        over = r.get("with") or {}
        k = repr(sorted(over.items()))
        if k not in runs:
            p = {"temps": [25], **case["spec"], **over,
                 "tolerance": {"analysis": None}}
            res = run_bench(blocks.bench(case["block"], p), solver=solver,
                            workers=workers)
            if res["status"] == "error":
                raise RuntimeError(f"{case['id']}: {res.get('error')}")
            runs[k] = res["nominal"]
        v = runs[k].get(r["metric"])
        out[r["key"]] = None if v is None else v * r.get("scale", 1)
    return out


def error(kind: str, sim_v, meas, rules: dict | None = None):
    """Signed error: a fraction for `rel` kinds, the unit for `abs` kinds."""
    if sim_v is None or meas is None or not math.isfinite(sim_v):
        return None
    rule = (rules or allowed())[kind]
    d = sim_v - meas
    return d / abs(meas) if rule["how"] == "rel" else d


def compare(cases: list[dict], now: dict | None = None) -> list[dict]:
    """now = {case id: predict(case)}; without it only `blind` is scored."""
    rules, out = allowed(), []
    for c in cases:
        for r in c["rows"]:
            v = (now or {}).get(c["id"], {}).get(r["key"])
            row = {"case": c["id"], "block": c.get("block") or c["calc"],
                   "group": c.get("group", "find"), "max":
                   rules[r["kind"]]["max"], "how": rules[r["kind"]]["how"],
                   "now": v, **{k: r.get(k) for k in (
                       "key", "kind", "blind", "seen", "meas", "read", "cause")}}
            row["err_blind"] = error(r["kind"], r.get("blind"),
                                     r.get("meas"), rules)
            row["err_now"] = error(r["kind"], v, r.get("meas"), rules)
            out.append(row)
    return out


def typical(rows: list[dict], col: str = "err_now") -> dict:
    out: dict = {}
    for r in rows:
        if r.get(col) is not None:
            out.setdefault(r["kind"], []).append(r[col])
    return {k: {"n": len(v), "median": statistics.median(map(abs, v)),
                "worst": max(v, key=abs)} for k, v in sorted(out.items())}


def _e(x, how) -> str:
    if x is None:
        return "no value"
    return f"{100 * x:+.0f} %" if how == "rel" else f"{x:+.1f}"


def _v(x) -> str:
    return "" if x is None else f"{x:.4g}"


def markdown(rows: list[dict]) -> str:
    rules = allowed()
    L = ["| case | number | measured | blind | error | now | error | allowed |"
         " |", "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if r["meas"] is None:
            continue
        lim = _e(r["max"], r["how"]).replace("+", "±")
        e = r["err_now"]
        ok = e is not None and abs(e) <= r["max"]
        L.append(f"| {r['case']} | {r['key']} | {_v(r['meas'])} | "
                 f"{_v(r['blind'])} | {_e(r['err_blind'], r['how'])} | "
                 f"{_v(r['now'])} | {_e(e, r['how'])} | {lim} | "
                 f"{'ok' if ok else 'MISS'} |")
    L += ["", "| kind of number | cases | typical error blind | worst blind | "
          "typical now | worst now |", "|---|---|---|---|---|---|"]
    b, n = typical(rows, "err_blind"), typical(rows, "err_now")
    for k in sorted(set(b) | set(n)):
        how = rules[k]["how"]
        u = "" if how == "rel" else " " + str(rules[k].get("unit", ""))
        cell = [(_e(d[k][w], how) + u) if k in d else ""
                for d in (b, n) for w in ("median", "worst")]
        cell = [c.lstrip("+") if i in (0, 2) else c
                for i, c in enumerate(cell)]
        L.append(f"| {k} | {max(d[k]['n'] for d in (b, n) if k in d)} | "
                 + " | ".join(cell) + " |")
    def inside(col):
        return sum(r.get(col) is not None and abs(r[col]) <= r["max"]
                   for r in rows if r["meas"] is not None)
    n_rows = sum(r["meas"] is not None for r in rows)
    n_seen = sum(r["meas"] is not None and bool(r.get("seen")) for r in rows)
    L[:0] = [f"{inside('err_now')} of {n_rows} numbers are inside their "
             f"allowed error now; {inside('err_blind')} of the "
             f"{n_rows - n_seen} predicted blind were then.", ""]
    return "\n".join(L) + "\n"


def causes(cases: list[dict]) -> str:
    """Why each number that missed when predicted blind did so."""
    L = ["## Why the misses", ""]
    for c in cases:
        by: dict = {}
        for r in c["rows"]:
            if r.get("cause") and r.get("meas") is not None:
                by.setdefault(" ".join(r["cause"].split()), []).append(
                    r["key"])
        L += [f"- **{c['id']}** {', '.join(ks)}: {t}"
              for t, ks in by.items()]
    return "\n".join(L) + "\n"


def _write(cid: str, field: str, values: dict) -> None:
    """Set one field of each row, in place, leaving the file's comments."""
    out, key, cols = [], None, {}
    for line in case_path(cid).read_text("utf-8").splitlines():
        s = line.strip().lstrip("- ")
        if s.startswith("key:"):
            key = s.split(":", 1)[1].split("#")[0].strip()
        if key in values and s.startswith(f"{field}:"):
            continue
        out.append(line)
        if key in values and s.startswith("metric:"):
            cols[key] = len(out), " " * line.index("metric:")
    for key, (i, pad) in sorted(cols.items(), key=lambda kv: -kv[1][0]):
        v = values[key]
        out.insert(i, f"{pad}{field}: {'null' if v is None else f'{v:.5g}'}")
    case_path(cid).write_text("\n".join(out) + "\n", "utf-8")


def freeze(cid: str) -> dict:
    """Write the prediction into each new row of the case as `blind`. A row
    that already has a blind or a measured value is left alone, and a case
    with only such rows is refused: a prediction is made once."""
    case = load_case(cid)
    new = [r["key"] for r in case["rows"]
           if "blind" not in r and r.get("meas") is None
           and not r.get("seen")]
    if not new:
        raise SystemExit(f"{cid}: already predicted or read; not blind")
    now = predict(case)
    got = {k: now[k] for k in new}
    _write(cid, "blind", got)
    return got


def accept(cid: str, worse: bool = False) -> dict:
    """Record today's error of every measured row as `err`, the level
    eng/tests/test_sim_measured.py holds later changes to. Refuses to loosen
    that level (a larger error, or no value where there was one) unless
    `worse` says so."""
    case, rules = load_case(cid), allowed()
    now = predict(case)
    got = {r["key"]: error(r["kind"], now[r["key"]], r["meas"], rules)
           for r in case["rows"] if r.get("meas") is not None}
    lost = [f"{r['key']} {r['err']:.3g} -> {got[r['key']]}"
            for r in case["rows"] if r.get("err") is not None
            and r["key"] in got and (got[r["key"]] is None or
            abs(got[r["key"]]) > abs(r["err"]) * 1.001 + 1e-6)]
    if lost and not worse:
        raise SystemExit(f"{cid}: further from the measurement than recorded "
                         f"({'; '.join(lost)}). Fix the engine, or pass "
                         "--worse and say why in the case")
    _write(cid, "err", got)
    return got


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("predict", "freeze", "accept", "table"))
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--worse", action="store_true",
                    help="let accept record a larger error")
    a = ap.parse_args(argv)
    if a.cmd == "table":
        cases = load_cases()
        rows = compare(cases, {c["id"]: predict(c) for c in cases})
        text = markdown(rows) + "\n" + causes(cases)
        print(text)
        if a.write:
            old = TABLE.read_text("utf-8") if TABLE.exists() else ""
            head = old.split("<!-- table -->")[0]
            TABLE.write_text(head + "<!-- table -->\n" + text, "utf-8")
        return 0
    for cid in a.ids:
        got = (freeze(cid) if a.cmd == "freeze" else accept(cid, a.worse)
               if a.cmd == "accept" else predict(load_case(cid)))
        print(cid, {k: v if v is None else float(f"{v:.5g}")
                    for k, v in got.items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())

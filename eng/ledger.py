"""The design ledger: every chosen value with the calc that backs it.

One file per design (a board's design/calcs.yaml; a bracket's, a filter's).
The schema is eng-ledger/1:

    schema: eng-ledger/1
    subject: buck-5v
    entries:
      - id: l-main                        # unique
        req: "5 V 2 A from 12 V, ripple <= 40 %"
        calc: buck                        # a name from eng.calcs.names()
        args: {vin_max: 13.2, vout: 5, iout: 2, fsw: 500k, l: "@L1"}
        sets: {L1: 10u}                   # target -> chosen value
        limits:                           # result key against a bound
          - {key: ripple_frac, max: 0.4}
          - {key: il_peak_a, max: 3.0, why: "L1 Isat"}
        result: {...}                     # written by fill(); optional
        decision: accept                  # or override, with a reason
        reason: ""                        # (and override_keys: [KEY] for
                                          # each broken limit it covers)
      - id: loop
        sim: regulator                    # a solver bench instead of a calc
        args: {...}                       # (eng/sim; rerun when check() is
        sets: {C9: 22n}                   # given a sim runner; without one
        result: {...}                     # it is an error unless overridden)
        limits: [{key: pm_deg, min: 45}]
        decision: override                # covers not_rerun only; its
        reason: "..."                     # limits still judge the result
      - id: bulk
        fixed: {C3: 22u, C4: 22u}         # values set by rule, not by calc
        why: "22 uF in and out, per the regulator data sheet"

A target is any name the adapter can read a value for: a refdes, a
"beam.h". "@T" in args reads T's value: the actual one when the adapter
gave actuals, else the one the ledger sets. A sets value may be
{value: V, from: RESULT_KEY, tol: 0.05} to say it is the calc's own pick
rounded to a preferred value (tol at most 0.2). Every target an entry sets
must reach its calc: read by an "@T" arg whose value moves a checked
result, or tied to a result by from: (else the calc does not back it, and
the entry is invalid). A calc entry that sets targets needs something that
can fail: a limit, a headroom result or a from: tie.

fixed: is a mapping target: value, drift-checked like sets (a bare list
of targets names no value and is invalid). exempt: is a list of targets
whose values nothing checks.

A limit has min, max or both. Besides the limits, any result key named
headroom (headroom, tj_headroom_c, headroom_c...) is checked against 0
(a limit of your own on it replaces that only when it has a min).

check() reruns every entry and returns findings (dicts with kind,
severity, id, target, msg) and a summary. The calcs inform the designer's
judgement; an entry may override a failed limit or a value off its calc
with decision: override and a written reason, which turns the error into
an info finding. On a sim entry that nothing reran the override covers
not_rerun only (its recorded result still meets its limits); an entry's
overrides: [not_rerun, margin_negative, value_off_calc] names the kinds
it covers. A broken limit is covered only when override_keys names its
key (override_keys: [il_peak_a]), so a limit that breaks after the reason
was written fails again instead of riding on it.

Finding kinds (severity):
  value_missing (error)    a required target no entry sets, fixes or exempts
  value_drift (error)      the actual value differs from what the entry sets
  margin_negative (error)  a result breaks a limit (info when overridden
                           and override_keys names the key)
  value_off_calc (error)   a sets value is not the calc's pick (info when
                           overridden)
  not_rerun (error)        a sim entry checked without a sim runner (info
                           when overridden: its recorded result stands)
  calc_error (error)       the calc failed or is unknown
  override_without_reason (error)
  target_missing (warn)    the entry sets a target the design does not have
  result_stale (warn)      the recorded result differs from the rerun
  entry_invalid (error)    the entry is malformed

Parent: design verification by recomputation (a calc sheet rerun against
the built design, with margins to its limits).
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Callable

from eng import calcs
from eng.units import num

SCHEMA = "eng-ledger/1"
TOL = 0.005            # relative: drift and stale result
SETS_TOL = 0.05        # relative: a sets value against its calc's pick
MAX_TOL = 0.2          # the loosest tol a sets value may ask for
PERTURB = 1.1          # "@T" is scaled by this to see it moves a result
OVERRIDABLE = ("not_rerun", "margin_negative", "value_off_calc")
MIN_REASON = 12        # characters in an override reason or a fixed why
_HEADROOM = re.compile(r"(^|_)headroom($|_)")


def load(path) -> dict:
    """A ledger from a .yaml/.yml or .json file."""
    p = Path(path)
    text = p.read_text()
    if p.suffix in (".yaml", ".yml"):
        import yaml
        try:
            data = yaml.safe_load(text) or {}
        except yaml.YAMLError as exc:
            raise ValueError(f"{p}: not YAML: {exc}") from exc
    else:
        data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError(f"{p}: a ledger is a mapping with entries")
    return data


def load_all(paths) -> dict:
    """One ledger from several files (parallel writers each keep their own:
    design/calcs.yaml plus design/calcs.d/*.yaml). Entries are joined in
    order; a repeated id is still a finding of check()."""
    paths = list(paths)
    if not paths:
        raise ValueError("no ledger files")
    parts = [load(p) for p in paths]
    out = dict(parts[0])
    out["entries"] = [e for led in parts for e in (led.get("entries") or [])]
    out["files"] = [str(p) for p in paths]
    return out


def dump(ledger: dict, path) -> None:
    p = Path(path)
    if p.suffix in (".yaml", ".yml"):
        import yaml
        p.write_text(yaml.safe_dump(ledger, sort_keys=False,
                                    allow_unicode=True, width=78))
    else:
        p.write_text(json.dumps(ledger, indent=1) + "\n")


def _val(v):
    try:
        return num(v)
    except (TypeError, ValueError):
        return None


def _rel(a: float, b: float) -> float:
    if a == b:
        return 0.0
    return abs(a - b) / max(abs(a), abs(b))


def _sets(entry: dict) -> dict:
    """target -> (value, from_key or None, tol)."""
    out = {}
    for t, v in (entry.get("sets") or {}).items():
        if isinstance(v, dict):
            tol = float(v.get("tol", SETS_TOL))
            if not 0 <= tol <= MAX_TOL:
                raise ValueError(f"{t}: tol {tol:g} is outside 0..{MAX_TOL}")
            out[str(t)] = (_val(v.get("value")), v.get("from"), tol)
        else:
            out[str(t)] = (_val(v), None, SETS_TOL)
    return out


def _overridden(entry: dict) -> bool:
    return (entry.get("decision") == "override"
            and len(str(entry.get("reason") or "").strip()) >= MIN_REASON)


def _fixed(entry: dict) -> dict:
    """fixed: as target -> value (None: not a value)."""
    return {str(t): _val(v) for t, v in (entry.get("fixed") or {}).items()}


def _isnum(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def margin(value: float, limit: dict) -> float | None:
    """Relative margin to a limit's min and max bounds (the smaller one when
    it has both): >= 0 passes. Against a zero bound it is absolute."""
    ms = []
    if "max" in limit:
        b = num(limit["max"])
        ms.append((b - value) / abs(b) if b else -value)
    if "min" in limit:
        b = num(limit["min"])
        ms.append((value - b) / abs(b) if b else value)
    return min(ms) if ms else None


def _bound(value: float, limit: dict) -> str:
    """The bound a value breaks (or is nearest), "max 3.4"."""
    if "max" in limit and "min" in limit:
        side = "max" if margin(value, {"max": limit["max"]}) <= margin(
            value, {"min": limit["min"]}) else "min"
    else:
        side = "max" if "max" in limit else "min"
    return f"{side} {limit[side]}"


def _invalid_shape(e: dict) -> str | None:
    """Why an entry's fields have the wrong types, else None."""
    for k, t, what in (("fixed", dict, "a mapping target: value ({C1: 47u})"),
                       ("exempt", list, "a list of targets"),
                       ("sets", dict, "a mapping target: value"),
                       ("args", dict, "a mapping"),
                       ("limits", list, "a list of {key, min|max}"),
                       ("result", dict, "a mapping")):
        if k in e and e[k] is not None and not isinstance(e[k], t):
            return f"{k} must be {what}, not {type(e[k]).__name__}"
    for k in ("calc", "sim"):
        if k in e and not isinstance(e[k], str):
            return f"{k} must be a name"
    ov = e.get("overrides")
    if ov is not None and (not isinstance(ov, list) or not all(
            isinstance(k, str) and k in OVERRIDABLE for k in ov)):
        return f"overrides must be a list of {', '.join(OVERRIDABLE)}"
    ok = e.get("override_keys")
    if ok is not None and (not isinstance(ok, list) or not all(
            isinstance(k, str) for k in ok)):
        return "override_keys must be a list of limit keys"
    for t, v in (e.get("sets") or {}).items():
        if isinstance(v, dict) and "value" not in v:
            return f"sets {t}: a mapping needs value"
    return None


def _reads(entry: dict) -> set:
    """The targets the entry's args read with "@T"."""
    return {v[1:] for v in (entry.get("args") or {}).values()
            if isinstance(v, str) and v.startswith("@")}


def _kind(entry: dict) -> str | None:
    """"calc" or "sim": what backs the entry's values (None: fixed/exempt)."""
    return next((k for k in ("calc", "sim") if k in entry), None)


def rerun(entry: dict, actuals: dict | None = None,
          runner: Callable = calcs.run) -> dict:
    """The entry's calc (or sim) on its args, "@T" read from actuals (else
    from the entry's own sets). Raises on a missing target or a failure."""
    own = {t: v for t, (v, _, _) in _sets(entry).items()}
    args = {}
    for k, v in (entry.get("args") or {}).items():
        if isinstance(v, str) and v.startswith("@"):
            t = v[1:]
            got = (actuals or {}).get(t, own.get(t))
            if got is None:
                raise KeyError(f"arg {k} reads @{t}, which has no value")
            args[k] = got
        else:
            args[k] = v
    return runner(entry[_kind(entry)], args)


def _f(kind, sev, eid, msg, target=None, **extra) -> dict:
    d = {"kind": kind, "severity": sev, "id": eid, "msg": msg}
    if target is not None:
        d["target"] = target
    d.update(extra)
    return d


def _drift(eid, t, v, actuals: dict, tol: float) -> list:
    """value_drift / target_missing for a target the entry gives value v."""
    if t not in actuals:
        return [_f("target_missing", "warn", eid,
                   f"sets {t}, which the design does not have", target=t)]
    if actuals[t] is None or _rel(actuals[t], v) > tol:
        return [_f("value_drift", "error", eid,
                   f"{t} is {actuals[t]!r} in the design, the ledger "
                   f"sets {v:g}", target=t, actual=actuals[t], ledger=v)]
    return []


def _moves(e: dict, t: str, actuals, run, res: dict, keys: set) -> bool:
    """Does any checked result key move when "@T" is scaled by PERTURB?
    True when it cannot be told (no value, a zero, or the rerun fails)."""
    own = {k: v for k, (v, _, _) in _sets(e).items()}
    cur = (actuals or {}).get(t, own.get(t))
    if not _isnum(cur) or cur == 0:
        return True
    try:
        alt = rerun(e, dict(actuals or {}, **{t: cur * PERTURB}), run)
    except Exception:  # noqa: BLE001 - the plain rerun's findings stand
        return True
    return any(_isnum(res.get(k)) and _isnum(alt.get(k))
               and _rel(res[k], alt[k]) > 1e-9 for k in keys)


def check(ledger: dict, actuals: dict | None = None,
          required: list | None = None, runner: Callable = calcs.run,
          tol: float = TOL, sim_runner: Callable | None = None) -> dict:
    """Rerun the ledger against the design's actual values.

    actuals: target -> number (None: compare nothing, a pure rerun).
    required: the targets that need a calc, a fixed or an exempt entry.
    sim_runner: (name, args) -> result for sim entries (None: not rerun).
    Returns {"findings": [...], "summary": {...}, "entries": [...]}, the
    entries with their rerun result and margins."""
    findings: list[dict] = []
    rows: list[dict] = []
    covered: dict[str, str] = {}       # target -> "calc" | "fixed" | "exempt"
    seen_ids: set = set()
    if ledger.get("schema") not in (None, SCHEMA):
        findings.append(_f("entry_invalid", "error", None,
                           f"schema {ledger.get('schema')!r}, want {SCHEMA}"))
    for i, e in enumerate(ledger.get("entries") or []):
        eid = str(e.get("id") or f"#{i}") if isinstance(e, dict) else f"#{i}"
        if not isinstance(e, dict):
            findings.append(_f("entry_invalid", "error", eid,
                               "an entry is a mapping"))
            continue
        if eid in seen_ids:
            findings.append(_f("entry_invalid", "error", eid,
                               "duplicate entry id"))
        seen_ids.add(eid)
        bad = _invalid_shape(e)
        if bad:
            findings.append(_f("entry_invalid", "error", eid, bad))
            continue
        for kind in ("fixed", "exempt"):
            if kind in e:
                why = str(e.get("why") or "").strip()
                if len(why) < MIN_REASON:
                    findings.append(_f("entry_invalid", "error", eid,
                                       f"a {kind} entry needs a why"))
                for t in e.get(kind) or []:
                    covered.setdefault(str(t), kind)
        for t, v in _fixed(e).items():
            if v is None:
                findings.append(_f("entry_invalid", "error", eid,
                                   f"fixed {t}: not a value", target=t))
            elif v is not None and actuals is not None:
                findings.extend(_drift(eid, t, v, actuals, tol))
        kind = _kind(e)
        if kind is None:
            if not any(k in e for k in ("fixed", "exempt")):
                findings.append(_f("entry_invalid", "error", eid,
                                   "an entry has a calc, sim, fixed or "
                                   "exempt"))
            continue
        name = e[kind]
        row = {"id": eid, kind: name, "margins": {}}
        rows.append(row)
        over = _overridden(e)
        run = runner if kind == "calc" else sim_runner
        ov = e.get("overrides")
        scope = set(ov) if ov is not None else set(
            ("not_rerun",) if run is None else OVERRIDABLE)

        def sev(k, over=over, scope=scope):
            return "info" if over and k in scope else "error"

        def note(k, over=over, scope=scope, e=e):
            return f"; override: {e['reason']}" if over and k in scope \
                else ""
        if e.get("decision") == "override" and not over:
            findings.append(_f("override_without_reason", "error", eid,
                               "decision: override needs a reason of at "
                               f"least {MIN_REASON} characters"))
        elif e.get("decision") not in (None, "accept", "override"):
            findings.append(_f("entry_invalid", "error", eid,
                               f"decision {e.get('decision')!r}: accept or "
                               "override"))
        try:
            sets = _sets(e)
        except (TypeError, ValueError) as ex:
            findings.append(_f("entry_invalid", "error", eid,
                               f"sets: {ex}"))
            continue
        reads = _reads(e)
        for t, (v, key, _) in sets.items():
            covered[t] = kind
            if t not in reads and key is None:
                findings.append(_f(
                    "entry_invalid", "error", eid,
                    f"sets {t}, but {name} never sees it: read it with an "
                    f"arg \"@{t}\" or tie it to a result with from:",
                    target=t))
            if v is None:
                findings.append(_f("entry_invalid", "error", eid,
                                   f"sets {t}: not a value", target=t))
                continue
            if actuals is not None:
                findings.extend(_drift(eid, t, v, actuals, tol))
        if run is None:
            res = {k: v for k, v in (e.get("result") or {}).items()}
            findings.append(_f("not_rerun", sev("not_rerun"), eid,
                               f"sim {name}: no sim runner, so nothing "
                               "reran it" + (note("not_rerun") or (
                                   "; override with a reason to let "
                                   "its recorded result stand"))))
        else:
            try:
                res = rerun(e, actuals, run)
            except Exception as ex:  # noqa: BLE001 - any failure is a finding
                findings.append(_f("calc_error", "error", eid,
                                   f"{name}: {type(ex).__name__}: {ex}"))
                continue
        row["result"] = res
        for t, (v, key, stol) in sets.items():
            if key is None or v is None:
                continue
            if not _isnum(res.get(key)):
                findings.append(_f("entry_invalid", "error", eid,
                                   f"sets {t} from {key!r}, which "
                                   f"{name} does not return a number "
                                   "for", target=t))
            elif _rel(res[key], v) > stol:
                findings.append(_f(
                    "value_off_calc", sev("value_off_calc"), eid,
                    f"{t} = {v:g} is {_rel(res[key], v):.1%} off the "
                    f"calc's {key} {res[key]:.4g} (tol {stol:.0%})"
                    + note("value_off_calc"), target=t))
        lims = [lim for lim in e.get("limits") or []]
        named = {lim.get("key") for lim in lims
                 if isinstance(lim, dict) and "min" in lim}
        lims += [{"key": k, "min": 0, "auto": True} for k in res
                 if _HEADROOM.search(str(k)) and k not in named
                 and _isnum(res[k])]
        ties = {key for _, (_, key, _) in sets.items() if key}
        if sets and not lims and not ties:
            findings.append(_f(
                "entry_invalid", "error", eid,
                f"sets {', '.join(sets)} but nothing here can fail: add "
                "a limit on a result, or tie a value to a result with "
                "from:"))
        elif kind == "calc" and run is not None:
            checked = {lim.get("key") for lim in lims
                       if isinstance(lim, dict)} | ties
            for t in sorted(reads & {t for t, (_, k, _) in sets.items()
                                     if k is None}):
                if not _moves(e, t, actuals, run, res, checked):
                    findings.append(_f(
                        "entry_invalid", "error", eid,
                        f"reads @{t}, but no checked result of {name} "
                        f"moves with it ({', '.join(map(str, sorted(checked)))}): "
                        "limit a result that depends on it", target=t))
        for lim in lims:
            key = lim.get("key") if isinstance(lim, dict) else None
            if key not in res or not _isnum(res.get(key)):
                findings.append(_f("entry_invalid", "error", eid,
                                   f"limit on {key!r}, which {name} "
                                   "does not return a number for"))
                continue
            try:
                m = margin(res[key], lim)
            except (TypeError, ValueError):
                findings.append(_f(
                    "entry_invalid", "error", eid,
                    f"limit on {key}: a bound is not a number "
                    f"(min {lim.get('min')!r}, max {lim.get('max')!r})"))
                continue
            if m is None:
                findings.append(_f("entry_invalid", "error", eid,
                                   f"limit on {key}: give min or max"))
                continue
            row["margins"][key] = m
            if m < 0:
                bound = ("below 0, a headroom" if lim.get("auto") else
                         "breaks " + _bound(res[key], lim))
                # an override covers the limits its reason was written
                # for (override_keys), not one that breaks later
                keyed = key in (e.get("override_keys") or ())
                s_ = sev("margin_negative") if keyed else "error"
                n_ = note("margin_negative") if keyed else (
                    f"; the override names no {key} in override_keys, "
                    "so it does not cover this limit" if over
                    and "margin_negative" in scope else "")
                findings.append(_f(
                    "margin_negative", s_, eid,
                    f"{key} = {res[key]:.4g} {bound} (margin {m:.1%})"
                    + n_, key=key, margin=m))
        for k, v in (e.get("result") or {}).items():
            if k in res and _isnum(v) and _isnum(res[k]) \
                    and _rel(res[k], v) > tol:
                findings.append(_f("result_stale", "warn", eid,
                                   f"recorded {k} {v:.4g}, rerun gives "
                                   f"{res[k]:.4g}", key=k))
    req = [str(t) for t in (required or [])]
    for t in req:
        if t not in covered:
            findings.append(_f("value_missing", "error", None,
                               f"{t} has no calc, fixed or exempt entry",
                               target=t))
    n_calc = sum(1 for t in req if covered.get(t) in ("calc", "sim"))
    n_fixed = sum(1 for t in req if covered.get(t) in ("fixed", "exempt"))
    margins = [m for r in rows for m in r["margins"].values()]
    summary = {
        "entries": len(ledger.get("entries") or []),
        "calc_entries": len(rows),
        "required": len(req),
        "backed_by_calc": n_calc,         # calc or sim
        "backed_by_sim": sum(1 for t in req if covered.get(t) == "sim"),
        "fixed_or_exempt": n_fixed,
        # exempt targets carry no value check at all: counted on their own
        # so a ledger that waives many parts under one why shows it
        "exempt": sum(1 for t in req if covered.get(t) == "exempt"),
        "missing": len(req) - n_calc - n_fixed,
        "backed_frac": round(n_calc / len(req), 4) if req else None,
        "min_margin": round(min(margins), 4) if margins else None,
        "errors": sum(f["severity"] == "error" for f in findings),
        "warnings": sum(f["severity"] == "warn" for f in findings),
    }
    return {"findings": findings, "summary": summary, "entries": rows}


def fill(ledger: dict, actuals: dict | None = None,
         runner: Callable = calcs.run,
         sim_runner: Callable | None = None) -> dict:
    """A copy of the ledger with each calc entry's result and margins
    written in (failed entries are left as they were). The designer runs
    this after writing an entry; check() then flags any later drift. dump()
    rewrites the file, so YAML comments are lost: notes go in req, why and
    reason."""
    out = copy.deepcopy(ledger)
    out.setdefault("schema", SCHEMA)
    for e in out.get("entries") or []:
        kind = _kind(e) if isinstance(e, dict) else None
        run = runner if kind == "calc" else sim_runner
        if kind is None or run is None:
            continue
        try:
            res = rerun(e, actuals, run)
        except Exception:   # noqa: BLE001 - check() reports it
            continue
        e["result"] = {k: float(f"{v:.6g}") if isinstance(v, float) else v
                       for k, v in res.items()}
        ms = {}
        for lim in e.get("limits") or []:
            k = lim.get("key") if isinstance(lim, dict) else None
            if k in res and _isnum(res[k]):
                try:
                    m = margin(res[k], lim)
                except (TypeError, ValueError):
                    continue        # check() reports the bad bound
                if m is not None:
                    ms[k] = round(m, 4)
        if ms:
            e["margin"] = ms
        e.setdefault("decision", "accept")
    return out

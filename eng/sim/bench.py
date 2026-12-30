"""Bench: a spec (JSON) -> decks -> one result (JSON) with margins.

Parent: checking a parametrised model against bounds over its tolerances
Domains: analog, power, safety

In full: evaluating a parametrised model against bounds over its
tolerance and temperature range, where the model is a solver run. The
solver, the deck language and the domain sit behind the spec; this module
knows only parameters, decks, measures and bounds.

Spec (every key but id and analyses optional):
    id          "U3:regulator"; kind "regulator" | "stage" | ...
    analyses    [{"name", "deck": body text using {param},
                  "vectors": [names] (for post), "post": [post steps],
                  "timeout": s, "ngbehavior"?: "psa"}]
                                          one deck per analysis per point
    params      {name: nominal}           every {name} the decks use
    tol         {name: rel | [lo_rel, hi_rel] | {"tol", "dist", "source",
                  "assumed"} | {"lo", "hi"}}  varied parameters
    tc          {name: ppm/K}             value(T) = nom (1 + tc (T - 25))
    temps       [t_min, t_max] (deg C)    adds "temp" as a varied parameter;
                                          .temp follows it, so device models
                                          see it too. [85] runs at 85 C
    tolerance   {"analysis": "wca"|"corners"|"mc"|null, "n", "seed", "step",
                 "mc": n}  "mc" adds an n-draw Monte Carlo beside a wca or
                 corners run: its statistics and yield go in result["mc"],
                 the checks stay on the worst case
    fallback    {"edits": [[old, new], ...], "why",
                 "guard"?: [{"vector", "min", "max"}]}  text edits for a
                deck that still does not converge after the CONVERGE list;
                the edited deck goes down the list again. A run it solves
                counts only if, with "guard", an operating point of the same
                deck puts each vector inside [min, max]: a deck that only
                converges edited may converge to a false point. Result
                converge.fallback counts the runs it rescued,
                converge.false_point the ones the guard turned away
    op_guard    [{"vector", "minus"?, "min", "max", "why"?}]  checked on
                the operating point of every run that converged: vector
                (less minus) inside [min, max]; a vector "0" reads 0 V. An
                op-amp's input pair a few mV apart says it is in linear
                operation; a vendor model can converge, first try and
                with no error, to a point where they sit 0.1-0.5 V apart
                (a false DC point). A run that fails is run again with a
                .nodeset seeded from an operating point that passed, then
                with gmin stepping; one that still fails is a false point:
                its measures are dropped (the point reads "not judged",
                and Monte Carlo leaves it out of its statistics and
                counts it a failed draw in the yield: a stage the design
                itself saturates fails the guard too, and stays false).
                converge.op_retried / op_rescued / false_point count
                them. A run whose own .op fails or lacks a vector is not
                checked, and a warning counts those
    bounds      [{"measure", "min"?, "max"?, "why", "ends"?}]; min/max may
                be an expression over params ("0.97*vout"). "ends":
                {"measure", "what", "at": [this end, that end]} judges a
                quantity the design does not fix at the two ends of a
                range ("what": the range and its source, run as two
                measures): it passes only if both pass, is a finding only
                if both fail, and, when they straddle the bound, is
                reported, not judged (in result "reported_checks", with a
                note naming the end that failed). "report": "why" makes
                a bound that can pass but never be a finding: failed, it
                is reported, not judged, with that why and how far over
                its bound it is in its note (a measure lost at nominal
                is still a finding). "no_pass": "why" is the other way
                round, for a number the model is known to get wrong: the
                bound can be a finding but never a pass, and a value
                inside it is reported, not judged, with that why.
                "want": {"min"|"max": number or
                expression} is the tighter value that covers the model's
                own error against measured boards (MEASURED.md): a check
                that passes its bound but not this gets "thin": the value
    models      [{"ref", "mpn", "source": "vendor"|"generic", ...}]
    assumed     ["what was not read from the design", ...]
    missing     [{"input", "taken", "effects": {measure: "low"|"high"|
                "either"}, "say"?, "inverse"?}]: an input the design did
                not give whose default moves a measure. "effects" says how
                the measure reads against the real one with the default
                "taken"; "inverse" is the default's value when the measure
                goes as about one over it. Each one that touches a bound's
                measure is a warning, and lands in result
                "missing_inputs" with the checks it could turn over
    not_checked [{"what", "why"}]: what a reader would look for here and the
                model cannot say. Copied to the result, which is then never
                a "pass"

Post steps (Python on returned vectors, each adds one measure):
    {"loop": {"ret": "v(out)", "inj": "v(inj)"}, "name": "loop"}
        -> loop_fc_hz, loop_pm_deg, loop_gm_db, loop_t_lf_db
    {"settle": {"vector": "v(out)", "final": expr, "band": expr,
                "t0": expr, "t1"?: expr}, "name": "ts"}
    {"value": {"vector": "onoise_total"}, "name": "noise_rms"}
    {"band": {"vector": "v(out)", "f_ref": expr?, "drop_db": 3},
     "name": "ac"}  -> ac_gain_db, ac_f_lo_hz, ac_f_hi_hz, ac_peak_db
    {"ripple": "buck"|"boost", "name": "ripple"}  peak to peak over vout,
        from the params vin, vout, iout, l, fsw, cout, esr
    {"expr": "vmax/vout - 1", "name": "overshoot"}  over measures + params

Result:
    {"schema", "id", "kind",
     "status": "pass"|"finding"|"unjudged"|"reported"|"error",
     ("reported": it ran but the spec gave no bounds to judge, or a bound
     straddled its range (see "ends"), or it lists something
     "not_checked"; "unjudged":
     no bound failed, but a varied point did not run or a sensitivity is
     unknown, so a bound's check has ok None and a "not judged" note),
     "checks": [{"measure", "nom", "min", "max", "lo_bound", "hi_bound",
                 "margin", "margin_rel", "ok", "why", "note"?, "ends"?}],
     ("ends": the other end's "measure", the range's "what" and "at",
     "judged_at": the end whose nom, min, max and margin the check shows
     (the worse, the failed or the lost one), "each": both ends' "nom",
     "min", "max", "margin", "ok"; an end whose measure did not come back
     makes the check a finding, as a lost measure is),
     "missing_inputs"?: [{"input", "taken", "effects", "say"?, "flips":
     [{"measure", "ok", "margin", "holds_above"|"passes_above"?}]}] (spec "missing";
     "flips" are the checks whose verdict the real value could change: a
     pass the default flatters, a finding it makes worse. Status and
     checks are as computed with the default; "holds_above" and
     "passes_above": about the value of an "inverse" input at which the
     verdict changes),
     "reported_checks"?: [checks whose ends straddled their bound, or
     that failed a "report" bound or met a "no_pass" one ("reported":
     true); a result with
     one, and no finding or unjudged check, is "reported"],
     "not_checked"?: [{"what", "why"}] (the spec's),
     "nominal": {measure: value}, "spread": eng.tolerance rows,
     "top3", "models", "assumed", "warnings", "runs", "elapsed_s",
     "converge"?: {"retried", "rescued", "fallback"?, "false_point"?,
                   "op_retried"?, "op_rescued"?}
     (runs that did not converge and were run again with the CONVERGE
     options, then with the spec's fallback edits; runs that failed
     op_guard and were run again from a seeded .nodeset or with gmin
     stepping; the rest are run_errors),
     "decks": {analysis: nominal deck text}}
A failed bound is a finding: the result says by how much and at which
parameters, and the caller decides. Nothing here raises on a bad design;
a bad spec raises ValueError before any run.
"""
from __future__ import annotations

import ast
import math
import operator
import re
import time
from concurrent.futures import ThreadPoolExecutor

from eng import tolerance as tol_mod
from eng import sim as sim_mod
from eng.sim import deck as deck_mod
from eng.sim import post as post_mod

SCHEMA = "eng/sim-bench/1"
T_NOM = 25.0
DEFAULT_STEP = 1e-2  # SPICE measures carry solver noise; 1e-3 is too fine
# a run that did not converge is run again with each of these in turn: a
# vendor model's operating point can fail at one point and pass a hair away
# from it, and which setting rescues it varies point to point
CONVERGE = [".options method=gear",
            ".options method=gear reltol=1e-4",
            ".options method=gear\n.optran 1 1 1 1u 1m 1",
            ".options reltol=1e-4 gmin=1e-10"]
# a run whose operating point fails op_guard is run again from these, in
# turn ("seed" is a .nodeset of every node, op-amp internals too, from an
# operating point that passed; OPA1678 at -40/85 C converges first try to
# a false point that gear, srcsteps and the stage's own .nodeset keep, and
# that a seeded start or gmin stepping leaves)
OP_RETRY = ["seed", ".options gminsteps=100", "seed+gmin"]
# how _guard_why starts when the .op itself failed: nothing was checked
NO_OP = "operating point has no"

# ---------------------------------------------------------------- expressions

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"abs": abs, "min": min, "max": max, "sqrt": math.sqrt,
          "log10": math.log10, "exp": math.exp}


def expr(text, env: dict) -> float | None:
    """A number, or arithmetic over env names (+ - * / ** and abs min max
    sqrt log10 exp). A name missing from env gives None."""
    if text is None or isinstance(text, (int, float)):
        return text

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.Name):
            v = env.get(n.id, env.get(n.id.lower()))
            if v is None:
                raise KeyError(n.id)
            return float(v)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) \
                and n.func.id in _FUNCS and not n.keywords:
            return float(_FUNCS[n.func.id](*[ev(a) for a in n.args]))
        raise ValueError(f"not allowed in a bench expression: {text!r}")

    try:
        return ev(ast.parse(str(text), mode="eval"))
    except KeyError:
        return None
    except ZeroDivisionError:
        return None


# ---------------------------------------------------------------- spec

def _params(spec: dict) -> dict[str, tol_mod.Param]:
    out = {}
    nominal = spec.get("params", {})
    for name, t in (spec.get("tol") or {}).items():
        if name not in nominal:
            raise ValueError(f"{spec['id']}: tol on unknown param {name!r}")
        nom = float(nominal[name])
        if isinstance(t, (int, float)):
            p = tol_mod.make_param(name, nom, float(t))
        elif isinstance(t, (list, tuple)):
            p = tol_mod.make_param(name, nom, float(t[0]), float(t[1]))
        elif "lo" in t:
            p = tol_mod.Param(name, nom, float(t["lo"]), float(t["hi"]),
                              t.get("dist", "uniform"), t.get("source", ""),
                              bool(t.get("assumed")))
        else:
            tt = t["tol"]
            lo, hi = (tt, tt) if isinstance(tt, (int, float)) else tt
            p = tol_mod.make_param(name, nom, float(lo), float(hi),
                                   t.get("dist", "uniform"),
                                   t.get("source", ""), bool(t.get("assumed")))
        out[name] = p
    temps = spec.get("temps")
    if temps and len(temps) > 1 and max(temps) > min(temps):
        out["temp"] = tol_mod.Param("temp", _t_nom(spec), float(min(temps)),
                                    float(max(temps)), "uniform",
                                    "temperature range")
    return out


def _t_nom(spec: dict) -> float:
    """25 C, or the end of `temps` nearest it: [85] runs at 85 C."""
    temps = spec.get("temps") or [T_NOM]
    return min(max(T_NOM, float(min(temps))), float(max(temps)))


_POST_SUFFIX = {"loop": ("_fc_hz", "_pm_deg", "_gm_db", "_t_lf_db"),
                "band": ("_gain_db", "_f_lo_hz", "_f_hi_hz", "_peak_db")}


def validate(spec: dict) -> None:
    if not spec.get("id") or not spec.get("analyses"):
        raise ValueError("a bench spec needs an id and analyses")
    seen: dict[str, str] = {}
    for an in spec["analyses"]:
        names = deck_mod.measure_names(an["deck"])
        names += [p["name"] + s for p in an.get("post", [])
                  for s in _POST_SUFFIX.get(next(iter(
                      k for k in p if k != "name")), ("",))]
        for n in names:
            if n in seen:
                raise ValueError(f"{spec['id']}: measure {n!r} in both "
                                 f"{seen[n]} and {an['name']}")
            seen[n] = an["name"]
    for k in spec.get("params", {}):
        deck_mod.check_param_name(k)
    for b in spec.get("bounds", []):
        for m in (b["measure"], (b.get("ends") or {}).get("measure")):
            if m is not None and m.lower() not in seen:
                raise ValueError(f"{spec['id']}: bound on {m!r}, "
                                 "which no analysis measures")
        if b.get("min") is None and b.get("max") is None:
            raise ValueError(f"{spec['id']}: bound on {b['measure']!r} has "
                             "no min and no max")
        if b.get("ends") is not None and not b["ends"].get("measure"):
            raise ValueError(f"{spec['id']}: bound on {b['measure']!r} has "
                             "ends with no measure")
    for e in spec.get("missing") or []:
        for m, v in e["effects"].items():
            if m.lower() not in seen or v not in ("low", "high", "either"):
                raise ValueError(f"{spec['id']}: missing input "
                                 f"{e['input']!r}: bad effect {m!r}: {v!r}")
    for g in spec.get("op_guard") or []:
        lo, hi = g.get("min"), g.get("max")
        if not g.get("vector") or not all(
                isinstance(x, (int, float)) for x in (lo, hi)) or lo > hi:
            raise ValueError(f"{spec['id']}: op_guard {g!r} needs a vector "
                             "and numbers min <= max")


def _point_params(spec: dict, point: dict) -> tuple[dict, float]:
    vals = dict(spec.get("params", {}))
    vals.update({k: v for k, v in point.items() if k != "temp"})
    temp = float(point.get("temp", _t_nom(spec)))
    for k, ppm in (spec.get("tc") or {}).items():
        if k in vals:
            vals[k] = vals[k] * (1 + ppm * 1e-6 * (temp - T_NOM))
    return vals, temp


def decks_for(spec: dict, point: dict) -> list[str]:
    vals, temp = _point_params(spec, point)
    # "ngbehavior": "psa" runs the deck in ngspice's PSpice compatibility
    # mode (a vendor model in that dialect); the solver reads it off the
    # title line
    return [deck_mod.render(an["deck"], vals, temp=temp, title=(
        f"*ngbehavior {an['ngbehavior']} " if an.get("ngbehavior") else "")
        + f"{spec['id']} {an['name']}") for an in spec["analyses"]]


# ---------------------------------------------------------------- post

def _post(an: dict, res: dict, env: dict) -> dict:
    out = {}
    vec = res.get("vectors") or {}
    for p in an.get("post", []):
        name = p["name"]
        try:
            if "loop" in p:
                a = p["loop"]
                f = vec.get("frequency")
                r, i = vec.get(a["ret"].lower()), vec.get(a["inj"].lower())
                if f and r and i:
                    m = post_mod.loop_margins(f, r, i)
                    for k, mk in (("fc_hz", "crossover_hz"),
                                  ("pm_deg", "phase_margin_deg"),
                                  ("gm_db", "gain_margin_db"),
                                  ("t_lf_db", "t_lf_db")):
                        if m[mk] is not None:
                            out[f"{name}_{k}"] = m[mk]
            elif "settle" in p:
                a = p["settle"]
                t, y = vec.get("time"), vec.get(a["vector"].lower())
                final, band = expr(a["final"], env), expr(a["band"], env)
                t0 = expr(a.get("t0", 0), env)
                t1 = expr(a.get("t1"), env)
                if t and y and final is not None and band is not None:
                    v = post_mod.settle_time(t, y, final, band, t0 or 0.0, t1)
                    if v is not None:
                        out[name] = v
            elif "band" in p:
                a = p["band"]
                f, h = vec.get("frequency"), vec.get(a["vector"].lower())
                if f and h:
                    m = post_mod.band_edges(f, h, expr(a.get("f_ref"), env),
                                            float(a.get("drop_db", 3.0)))
                    for k in ("gain_db", "f_lo_hz", "f_hi_hz", "peak_db"):
                        if m[k] is not None:
                            out[f"{name}_{k}"] = m[k]
            elif "ripple" in p:
                v = post_mod.ripple_pp(p["ripple"], *[env[k] for k in (
                    "vin", "vout", "iout", "l", "fsw", "cout", "esr")],
                    env.get("cfast", 0.0), env.get("esr_fast", 0.0))
                if v is not None:
                    out[name] = v / env["vout"]
            elif "value" in p:
                v = vec.get(p["value"]["vector"].lower())
                if v:
                    x = v[-1]
                    out[name] = abs(complex(*x)) if isinstance(x, list) \
                        else float(x)
            elif "expr" in p:
                v = expr(p["expr"], {**env, **out})
                if v is not None and math.isfinite(v):
                    out[name] = v
        except (ValueError, ZeroDivisionError, OverflowError):
            continue
    return out


# ---------------------------------------------------------------- running

_ANALYSIS = re.compile(r"(?i)^\s*\.(ac|dc|tran|noise|op|tf|pz|sens|"
                       r"disto|four|meas\w*|print|plot|save|end)\b")


def _op_deck(deck: str) -> str:
    """The deck with its analyses and measures (and their + continuation
    lines, and any .control block) swapped for one .op."""
    keep, drop, ctl = [], False, False
    for ln in deck.rstrip().split("\n"):
        if re.match(r"(?i)^\s*\.control\b", ln):
            ctl = True
        if ctl:
            ctl = not re.match(r"(?i)^\s*\.endc\b", ln)
            continue
        if ln.lstrip().startswith("+"):
            if not drop:
                keep.append(ln)
            continue
        if not ln.strip() or ln.lstrip()[0] in "*$#":
            # ngspice joins a + line to the last real line, past comments
            # and blanks, so these leave `drop` as it is
            keep.append(ln)
            continue
        drop = bool(_ANALYSIS.match(ln))
        if not drop:
            keep.append(ln)
    return "\n".join(keep + [".op", ".end"]) + "\n"


def _op_key(op: str) -> str:
    """An .op deck as the solver sees it at DC: its title (all but an
    *ngbehavior mode) and the sources' AC values do not move the operating
    point, so the ac, noise and loop decks of one point share one."""
    head, _, body = op.partition("\n")
    mode = re.match(r"\*ngbehavior \S+", head)
    # on one line only, and only a number or {expr} after AC: a bare "ac
    # sin(...)" keeps its sine, whose t=0 value is the DC one
    body = re.sub(r"(?im)^([vi]\S*[ \t]+\S+[ \t]+\S+[^\n]*?)[ \t]+ac[ \t]+"
                  r"(\{[^}\n]*\}|[-+.\d][^\s(]*)", r"\1", body)
    return (mode.group(0) if mode else "") + "\n" + body


def _guard_why(r: dict, vec: dict, guard: list[dict]) -> str:
    """Why an operating-point result fails the guard, or ""."""
    def volts(name):
        if name == "0":
            return 0.0
        n = name.lower()
        bare = re.fullmatch(r"v\(([\w.]+)\)", n)
        v = vec.get(n, vec.get(bare.group(1)) if bare else None)
        v = v[0] if isinstance(v, list) and v else v
        return v if isinstance(v, (int, float)) else None
    for g in guard:
        v = volts(g["vector"])
        m = volts(g["minus"]) if g.get("minus") else 0.0
        label = g["vector"] + (f" - {g['minus']}" if g.get("minus") else "")
        if r.get("status") != "ok" or v is None or m is None:
            return f"{NO_OP} {label}"
        if not g["min"] <= v - m <= g["max"]:
            return (f"false point: {g.get('why') or label} = {v - m:.4g} V, "
                    f"outside [{g['min']:g}, {g['max']:g}]")
    return ""


def _node_volts(vec: dict) -> dict:
    """Node voltages of an operating point (no branch currents)."""
    out = {}
    for k, v in vec.items():
        v = v[0] if isinstance(v, list) and v else v
        if "#" not in k and re.fullmatch(r"[\w.]+", k) \
                and isinstance(v, (int, float)) and math.isfinite(v):
            out[k] = float(v)
    return out


def _retry_deck(deck: str, how: str, seed: dict | None) -> str:
    """The deck with one OP_RETRY step: "seed" swaps its .nodeset lines
    for one that starts every node at the seed's volts; an options line
    goes in before .end."""
    lines = deck.rstrip().split("\n")[:-1]  # drops .end
    extra = []
    if "seed" in how and seed:
        lines = [ln for ln in lines
                 if not re.match(r"(?i)^\s*\.nodeset\b", ln)]
        extra.append(".nodeset " + " ".join(
            f"v({k})={v:.9g}" for k, v in sorted(seed.items())))
    if "gmin" in how:
        extra.append(".options gminsteps=100")
    elif how.startswith("."):
        extra.append(how)
    return "\n".join(lines + extra + [".end"]) + "\n"


class _Runner:
    def __init__(self, spec, solver, workers, timeout):
        self.spec, self.solver = spec, solver
        self.workers, self.timeout = workers, timeout
        self.runs = 0
        self.warnings: list[str] = []
        self.errors: list[str] = []
        self.missing: dict[str, int] = {}
        self.points = 0
        self.retried = 0
        self.rescued = 0
        self.fallback = 0
        self.false_point = 0
        self.op_retried = 0
        self.op_rescued = 0
        self.op_unchecked = 0  # converged runs whose guard .op failed
        # per (analysis, fallback edits or not): node volts of an
        # operating point that passed
        self.seed: dict[tuple, dict] = {}
        self.edited: set[int] = set()
        self.last_false: list[bool] = []  # per point of the last batch

    def _converge(self, decks: list[str], res: list[dict], vectors,
                  tmo) -> list[str]:
        """Rerun the decks that did not converge, down the CONVERGE list,
        in place; return the deck text each result came from."""
        ran = list(decks)
        self.edited: set[int] = set()  # runs the fallback edits solved
        todo = [i for i, r in enumerate(res) if r.get("status") == "error"
                and str(r.get("error", "")).startswith("no convergence")]
        self.retried += len(todo)
        todo = self._cascade(decks, res, todo, CONVERGE, vectors, tmo,
                             ran=ran)
        fb = self.spec.get("fallback") or {}
        if todo and fb.get("edits"):
            edited = list(decks)
            for i in todo:
                for a, b in fb["edits"]:
                    edited[i] = edited[i].replace(a, b)
            n, was = len(todo), set(todo)
            todo = self._cascade(edited, res, todo, ["", *CONVERGE],
                                 vectors, tmo, fb.get("guard"), ran=ran)
            self.fallback += n - len(todo)
            self.edited = was - set(todo)
        return ran

    def _cascade(self, decks, res, todo, options, vectors, tmo,
                 guard=None, ran=None) -> list:
        """Run decks[todo] with each options line in turn until it
        converges; fill res in place and return the indices still
        failing. With guard, a converged run counts only if its deck's
        operating point holds each guard vector inside its range."""
        turned: set[int] = set()
        for opts in options:
            if not todo:
                break
            tried = [d.rstrip().rsplit("\n", 1)[0] + "\n" + opts + "\n.end\n"
                     for d in (decks[i] for i in todo)]
            again = sim_mod.run_parallel(self.solver, tried,
                                         workers=self.workers,
                                         vectors=vectors, timeout=tmo)
            self.runs += len(tried)
            ok = [k for k, r in enumerate(again) if r.get("status") == "ok"]
            if guard and ok:
                bad = self._false_points([tried[k] for k in ok], guard, tmo)
                for k, why in zip(ok, bad):
                    if why:
                        why = ("converged to a " + why) \
                            if why.startswith("false") else why
                        again[k] = {"status": "error", "error":
                                    f"no convergence: fallback {why}"}
                        res[todo[k]] = again[k]
                        turned.add(todo[k])
            left = []
            for i, r, d in zip(todo, again, tried):
                if r.get("status") == "ok":
                    res[i] = r
                    self.rescued += 1
                    if ran is not None:
                        ran[i] = d
                else:
                    left.append(i)
            todo = left
        # a run turned away under one option and solved under a later one
        # is not a false point
        self.false_point += len(turned & set(todo))
        return todo

    def _false_points(self, decks, guard, tmo, keep=False) -> list:
        """For each deck, why its operating point is false (a guard vector
        missing or out of range), or "" when it is not; with keep, pairs
        (why, node volts of the operating point)."""
        want = "all" if keep else sorted(
            {g[k] for g in guard for k in ("vector", "minus")
             if g.get(k) and g[k] != "0"})
        ops = [_op_deck(d) for d in decks]
        keys = [_op_key(o) for o in ops]
        uniq = {}
        for k, o in zip(keys, ops):
            uniq.setdefault(k, o)
        got = dict(zip(uniq, sim_mod.run_parallel(
            self.solver, list(uniq.values()), workers=self.workers,
            vectors=want, timeout=tmo)))
        self.runs += len(uniq)
        out = []
        for r in (got[k] for k in keys):
            vec = r.get("vectors") or {}
            why = _guard_why(r, vec, guard)
            out.append((why, _node_volts(vec)) if keep else why)
        return out

    def _linear(self, ran: list[str], res: list[dict], vectors, tmo,
                kind: list) -> set[int]:
        """Check the spec's op_guard on every converged run, in place: a
        run that fails it is run again down OP_RETRY, and one that still
        fails becomes an error. kind[i] names the analysis of run i and
        whether the fallback edits solved it: a seed reaches only decks
        of the kind it came from. Return the
        indices of the runs that stayed false."""
        guard = self.spec.get("op_guard")
        todo = [i for i, r in enumerate(res) if r.get("status") == "ok"]
        if not guard or not todo:
            return set()
        why: dict[int, str] = {}
        for i, (w, volts) in zip(todo, self._false_points(
                [ran[i] for i in todo], guard, tmo, keep=True)):
            if w.startswith(NO_OP):
                self.op_unchecked += 1  # no answer is no false point
            elif w:
                why[i] = w
            elif kind[i] not in self.seed and volts:
                self.seed[kind[i]] = volts
        todo = sorted(why)
        self.op_retried += len(todo)
        for how in OP_RETRY:
            now = [i for i in todo
                   if "seed" not in how or kind[i] in self.seed]
            if not now:
                continue
            tried = [_retry_deck(ran[i], how, self.seed.get(kind[i]))
                     for i in now]
            checked = self._false_points(tried, guard, tmo)
            go = [k for k, w in enumerate(checked) if not w]
            for k, w in enumerate(checked):
                if w and not w.startswith(NO_OP):
                    why[now[k]] = w
            again = sim_mod.run_parallel(
                self.solver, [tried[k] for k in go], workers=self.workers,
                vectors=vectors, timeout=tmo) if go else []
            self.runs += len(go)
            done = set()
            for k, r in zip(go, again):
                if r.get("status") == "ok":
                    res[now[k]] = r
                    ran[now[k]] = tried[k]
                    done.add(now[k])
                else:
                    why[now[k]] = (f"{how} retry passed the guard, then "
                                   f"its run failed: {r.get('error')}")
            self.op_rescued += len(done)
            todo = [i for i in todo if i not in done]
        for i in todo:
            # a stage the design clips on purpose fails the guard too:
            # say so where the designer reads the error
            tried = ("the seed and gminsteps retries"
                     if kind[i] in self.seed else "the gminsteps retries "
                     "(no point of this analysis passed the guard, so "
                     "there was no seed to retry with)")
            hint = (f"; still so after {tried}. A stage the design "
                    "drives into saturation on purpose reads the same, so "
                    "check that first"
                    if why[i].startswith("false point") else "")
            res[i] = {"status": "error",
                      "error": f"op_guard: {why[i]}{hint}"}
        self.false_point += len(todo)
        return set(todo)

    def batch(self, points: list[dict]) -> list[dict]:
        ans = self.spec["analyses"]
        decks = [d for p in points for d in decks_for(self.spec, p)]
        vectors = sorted({v for an in ans for v in an.get("vectors", [])})
        tmo = max([an.get("timeout", self.timeout) for an in ans])
        res = sim_mod.run_parallel(self.solver, decks, workers=self.workers,
                                   vectors=vectors or None, timeout=tmo)
        self.runs += len(decks)
        ran = self._converge(decks, res, vectors or None, tmo)
        false = self._linear(ran, res, vectors or None, tmo,
                             [(k % len(ans), k in self.edited)
                              for k in range(len(decks))])
        self.last_false = [any(i * len(ans) + j in false
                               for j in range(len(ans)))
                           for i in range(len(points))]
        out = []
        for i, p in enumerate(points):
            vals, temp = _point_params(self.spec, p)
            env = {**vals, "temp": temp}
            m: dict = {}
            for j, an in enumerate(ans):
                r = res[i * len(ans) + j]
                d = decks[i * len(ans) + j]
                if r.get("status") != "ok":
                    self.errors.append(f"{an['name']}: {r.get('error')}")
                    continue
                for w in r.get("engine_warning", []):
                    if w not in self.warnings:
                        self.warnings.append(w)
                chk = deck_mod.check_measures(d, r)
                for n in chk["missing"]:
                    self.missing[n] = self.missing.get(n, 0) + 1
                m.update(r.get("measures", {}))
                m.update(_post(an, r, {**env, **m}))
            for an in ans:  # expr posts may read other analyses' measures
                for p_ in an.get("post", []):
                    if "expr" in p_ and p_["name"] not in m:
                        m.update(_post({"post": [p_]}, {}, {**env, **m}))
            out.append({k: v for k, v in m.items()
                        if v is not None and math.isfinite(v)})
        self.points += len(points)
        return out


def _flip(c: dict, reads: str, inverse=None) -> dict | None:
    """The check c as a verdict that a missing input could change, or None.
    reads: how its measure reads against the real one, "low", "high" or
    "either". A pass turns over when the real value lies toward the bound,
    a finding when it lies back inside it."""
    lo, hi, ok = c.get("lo_bound"), c.get("hi_bound"), c.get("ok")
    if ok is None or c.get("nom") is None or c.get("margin") is None:
        return None
    over = hi is not None and (ok or c["max"] > hi)
    under = lo is not None and (ok or c["min"] < lo)
    # the real value is higher when the measure reads low
    up, down = reads in ("low", "either"), reads in ("high", "either")
    if not ((over and up) or (under and down) if ok else
            (over and down) or (under and up)):
        return None
    out = {"measure": c["measure"], "ok": ok, "margin": c["margin"]}
    if inverse and hi and c["max"] > 0 and lo is None:
        out["holds_above" if ok else "passes_above"] = \
            inverse * c["max"] / hi
    return out


def _missing_inputs(spec: dict, checks: list, others: list
                    ) -> tuple[list[dict], list[str]]:
    """The spec's "missing" entries that touch a bound's measure, each with
    the verdicts it could change, and one warning per entry."""
    out, warn = [], []
    seen = {c["measure"] for c in [*checks, *others]}
    for e in spec.get("missing") or []:
        eff = {m.lower(): v for m, v in e["effects"].items()
               if m.lower() in seen}
        if not eff:
            continue
        flips = [f for c in checks if c["measure"] in eff for f in
                 [_flip(c, eff[c["measure"]], e.get("inverse"))] if f]
        out.append({**{k: e[k] for k in ("input", "taken", "say")
                       if e.get(k)}, "effects": eff, "flips": flips})
        said = []
        for f in flips:
            lim = f.get("holds_above", f.get("passes_above"))
            said.append(
                f"{f['measure']} {'passes' if f['ok'] else 'fails'} by "
                f"{abs(f['margin']):.3g} and could "
                f"{'fail' if f['ok'] else 'pass'}"
                + (f" ({'holds' if f['ok'] else 'passes'} above about "
                   f"{lim:.2g})" if lim else ""))
        warn.append(
            f"{e['input']} not given, {e['taken']} taken"
            + (f": {e['say']}" if e.get("say") else "") + ". "
            + ("It decides: " + "; ".join(said) if said else
               "No verdict here turns on it, but "
               + ", ".join(eff) + " will differ"))
    return out, warn


def _check(b: dict, row: dict, env: dict, missing: int) -> dict:
    lo, hi = expr(b.get("min"), env), expr(b.get("max"), env)
    c = {"measure": b["measure"].lower(), "nom": row.get("nom"),
         "min": row.get("min", row.get("nom")),
         "max": row.get("max", row.get("nom")),
         "lo_bound": lo, "hi_bound": hi, "why": b.get("why", "")}
    if c["nom"] is None:
        c.update(ok=False, margin=None, margin_rel=None,
                 note="measure did not come back at nominal")
        return c
    bad = [k for k, v in (("min", lo), ("max", hi))
           if b.get(k) is not None and v is None]
    if bad:  # a bound that does not evaluate is not a bound that holds
        c.update(ok=False, margin=None, margin_rel=None,
                 note=f"bound {', '.join(f'{k} {b[k]!r}' for k in bad)} did "
                 "not evaluate (a name it reads is not a param or measure "
                 "here, or it divides by zero)")
        return c
    if None in (c["min"], c["max"]):  # the edge's run failed: see below
        c["min"] = c["min"] if c["min"] is not None else c["nom"]
        c["max"] = c["max"] if c["max"] is not None else c["nom"]
        row = {**row, "lost": row.get("lost") or 1}
    margins = []
    if lo is not None:
        margins.append((c["min"] - lo, abs(lo)))
    if hi is not None:
        margins.append((hi - c["max"], abs(hi)))
    if margins:
        m, scale = min(margins)
        c["margin"] = m
        c["margin_rel"] = m / scale if scale else None
        c["ok"] = m >= 0
    else:
        c.update(margin=None, margin_rel=None, ok=True)
    if missing:
        c["ok"] = False
        c["note"] = (f"missing at {missing} varied point(s): the event it "
                     "measures did not happen there")
    elif row.get("lost") or row.get("unknown"):
        # a point that did not run is not a point that passed: the band is
        # incomplete, so a bound it meets is not judged; one it already
        # breaks at points that did run stays a finding
        if c["ok"]:
            c["ok"] = None
        why = []
        if row.get("lost"):
            why.append(f"no value at {row['lost']} varied point(s) (run "
                       "error, no convergence or a false operating point)")
        if row.get("unknown"):
            why.append("sensitivity unknown for " + ", ".join(
                row["unknown"]))
        c["note"] = ("not judged: " if c["ok"] is None else
                     "incomplete band: ") + "; ".join(why)
    if row.get("min_at") and c["ok"] is False:
        c["worst_at"] = row["min_at"] if lo is not None and \
            c["min"] - lo == c["margin"] else row.get("max_at")
    want = b.get("want") or {}
    lo, hi = expr(want.get("min"), env), expr(want.get("max"), env)
    if c["ok"] and lo is not None and c["min"] < lo:
        c["thin"] = lo
    elif c["ok"] and hi is not None and c["max"] > hi:
        c["thin"] = hi
    return c


def _how_far(c: dict) -> str:
    """How far a failed check is past its bound, for a reported note: its
    worst over its bound (or its bound over its worst, under a min), when
    both are positive numbers."""
    hb, lb, hi, lo = (c.get(k) for k in ("hi_bound", "lo_bound", "max",
                                         "min"))
    num = (int, float)
    if isinstance(hb, num) and isinstance(hi, num) and hi > hb > 0:
        return f"; at worst {hi / hb:.3g}x its bound"
    if isinstance(lb, num) and isinstance(lo, num) and lb > lo > 0:
        return f"; at worst its bound is {lb / lo:.3g}x it"
    return ""


def _join_ends(c: dict, c2: dict, e: dict) -> dict:
    """One check from the same bound at the two ends of a range (c at the
    first, c2 at the second): a pass only if both pass, a finding only if
    both fail; a straddle is reported (ok None, "straddle"), naming the end
    that failed. Its numbers (nom, min, max, margin) are all one end's,
    "ends"."judged_at": the worse end, the failed one in a straddle, the
    lost one when an end did not come back (a finding, as a lost measure
    is); "ends"."each" holds both."""
    at = list(e.get("at") or [c["measure"], c2["measure"]])
    pair = (c, c2)
    a, b = c["ok"], c2["ok"]

    def worse():
        m = [x.get("margin") for x in pair]
        return 1 if m[1] is not None and (m[0] is None or m[1] < m[0]) \
            else 0
    if c.get("nom") is None or c2.get("nom") is None:
        i = 0 if c.get("nom") is None else 1
        note = f"{pair[i].get('note') or 'did not come back'} at {at[i]}"
    elif a is b and a is not None:
        i, note = worse(), None
    elif {a, b} == {True, False}:
        i = 0 if a is False else 1
        note = (f"reported, not judged: fails at {at[i]}, passes at "
                f"{at[1 - i]} ({e.get('what', '')})")
    else:  # an end's edge run failed: neither a pass nor a finding
        i = 0 if a is None else 1
        rest = ("neither end judged" if a is None and b is None else
                f"{at[1 - i]} {'passes' if pair[1 - i]['ok'] else 'fails'}")
        note = f"{pair[i].get('note') or 'not judged'} at {at[i]}; {rest}"
    out = {**pair[i], "measure": c["measure"],
           "ends": {"measure": c2["measure"], "what": e.get("what", ""),
                    "at": at, "judged_at": at[i],
                    "each": [{k: x.get(k) for k in ("nom", "min", "max",
                                                     "margin", "ok")}
                             for x in pair]}}
    out.pop("note", None)
    if c.get("nom") is None or c2.get("nom") is None:
        out.update(ok=False, note=note)
    elif a is b and a is not None:
        if pair[i].get("note"):
            out["note"] = pair[i]["note"]
    elif {a, b} == {True, False}:
        out.update(ok=None, straddle=True, note=note)
    else:
        out.update(ok=None, note=note)
    return out


def _monte_carlo(spec: dict, params: dict, run: "_Runner", n: int,
                 seed: int, nominal: dict) -> dict:
    """n draws on top of a worst-case run: per-measure statistics and the
    yield against the bounds evaluated at nominal parameters and nominal
    measures (a spread bound such as "ac_gain_db - 1" reads the latter,
    as _check does)."""
    nominal_pt = {k: p.nom for k, p in params.items()}
    vals, temp = _point_params(spec, nominal_pt)
    env = {**vals, "temp": temp, **nominal}
    pts = tol_mod.mc_points(params, n, seed)
    res = run.batch(pts)
    # a draw whose operating point stayed false has no measures from the
    # false analyses: the statistics leave them out (None), and the yield
    # counts the draw failed, since a design that saturates there reads
    # the same
    false = sum(run.last_false)
    bounds = [{"measure": b["measure"], "min": expr(b.get("min"), env),
               "max": expr(b.get("max"), env),
               "bad": any(b.get(k) is not None and expr(b[k], env) is None
                          for k in ("min", "max"))}
              for b in spec.get("bounds", [])]
    ms = sorted({m for r in res for m in r})
    out: dict = {"n": n, "seed": seed,
                 "measures": {m: tol_mod.stats([r.get(m) for r in res])
                              for m in ms}}
    ok_all = [True] * len(res)
    per = {}
    for b in bounds:
        hits = [not b["bad"] and tol_mod._within(
            b, r.get(b["measure"].lower())) for r in res]
        per[b["measure"]] = sum(hits) / len(hits) if hits else 0.0
        ok_all = [a and h for a, h in zip(ok_all, hits)]
    out["yield"] = {"all": sum(ok_all) / len(ok_all) if ok_all else 0.0,
                    "per_measure": per}
    if false:
        out["false_point"] = false
    return out


def run_bench(spec: dict, *, solver=None, workers: int | None = None,
              timeout: float = 60.0) -> dict:
    """Run one bench spec; see the module docstring for both shapes."""
    t0 = time.monotonic()
    validate(spec)
    solver = solver or sim_mod.get("ngspice")
    out = {"schema": SCHEMA, "id": spec["id"], "kind": spec.get("kind", ""),
           "models": spec.get("models", []),
           "assumed": spec.get("assumed", [])}
    if spec.get("not_checked"):
        out["not_checked"] = spec["not_checked"]
    if not solver.available():
        out.update(status="error", error=f"solver {solver.name} unavailable")
        return out
    run = _Runner(spec, solver, workers, timeout)
    nominal_pt = {k: p.nom for k, p in _params(spec).items()}
    out["decks"] = {an["name"]: d for an, d in
                    zip(spec["analyses"], decks_for(spec, nominal_pt))}
    params = _params(spec)
    tcfg = spec.get("tolerance") or {}
    analysis = tcfg.get("analysis", "wca" if params else None)
    if analysis and params:
        res = tol_mod.analyse(params, analysis=analysis,
                              n=int(tcfg.get("n", 200)),
                              seed=int(tcfg.get("seed", 1)),
                              batch=run.batch,
                              step=float(tcfg.get("step", DEFAULT_STEP)))
        res.pop("samples", None)
        nominal = res["nominal"]
        spread = res["measures"]
        out["tolerance"] = {"analysis": analysis, "params": res["params"],
                            **({"n": res["n"]} if "n" in res else {})}
        out["top3"] = {m: [{"param": t["param"], "norm": t["norm"]}
                           for t in v] for m, v in res["top3"].items() if v}
        if tcfg.get("mc") and analysis != "mc":
            out["mc"] = _monte_carlo(spec, params, run, int(tcfg["mc"]),
                                     int(tcfg.get("seed", 1)), nominal)
    else:
        nominal = run.batch([{}])[0]
        spread = {m: {"nom": v, "min": v, "max": v}
                  for m, v in nominal.items()}
    vals, temp = _point_params(spec, nominal_pt)
    env = {**vals, "temp": temp, **nominal}
    def check(b, m):
        m = m.lower()
        return _check({**b, "measure": m},
                      spread.get(m, {"nom": nominal.get(m)}), env,
                      run.missing.get(m, 0))

    checks, straddled = [], []
    for b in spec.get("bounds", []):
        c = check(b, b["measure"])
        if b.get("ends"):
            c = _join_ends(c, check(b, b["ends"]["measure"]), b["ends"])
        ends = c.get("ends") or {}
        if b.get("report") and c["ok"] is False and not any(
                x.get("nom") is None for x in [c, *ends.get("each", [])]
        ) and not any(run.missing.get(m) for m in (
                c["measure"], ends.get("measure"))):
            c.update(ok=None, reported=True, note=(
                f"reported, not judged: {b['report']}{_how_far(c)}"
                + (f" ({c['note']})" if c.get("note") else "")))
        if b.get("no_pass") and c["ok"]:
            c.update(ok=None, reported=True, note=(
                f"reported, not judged: {b['no_pass']}"))
            c.pop("thin", None)
        if c.get("straddle") or c.get("reported"):
            straddled.append(c)
            continue
        checks.append(c)
    if straddled:
        out["reported_checks"] = straddled
    out.update(nominal=nominal, spread=spread, checks=checks,
               runs=run.runs, warnings=run.warnings[:8],
               elapsed_s=round(time.monotonic() - t0, 3))
    if run.missing:
        out["missing_measures"] = run.missing
    if run.retried or run.op_retried or run.false_point:
        out["converge"] = {"retried": run.retried, "rescued": run.rescued,
                           **({"fallback": run.fallback}
                              if run.fallback else {}),
                           **({"false_point": run.false_point}
                              if run.false_point else {}),
                           **({"op_retried": run.op_retried,
                               "op_rescued": run.op_rescued}
                              if run.op_retried else {})}
        if run.fallback:
            out["warnings"] = [
                f"{run.fallback} run(s) solved only with the fallback edits "
                f"({spec['fallback'].get('why', 'no reason given')})",
                *out.get("warnings", [])][:8]
    if run.op_unchecked:
        out["warnings"] = [
            f"op_guard not checked at {run.op_unchecked} run(s) (its "
            "operating point run failed or had no such vector)",
            *out.get("warnings", [])][:8]
    gaps, warn = _missing_inputs(spec, checks, straddled)
    if gaps:
        out["missing_inputs"] = gaps
        out["warnings"] = [*warn, *out["warnings"]][:8]
    if run.errors and not nominal:
        out.update(status="error", error="; ".join(sorted(set(
            run.errors)))[:800])
    else:
        if run.errors:
            out["run_errors"] = sorted(set(run.errors))[:8]
        # nothing judged is not a pass: the measures are there to read
        # a straddled or "no_pass" bound is not a pass either: it is reported,
        # and so is a block with something its model cannot check
        out["status"] = ("finding" if any(c["ok"] is False for c in checks)
                         else "unjudged" if any(c["ok"] is None
                                                for c in checks)
                         else "reported" if straddled or not checks
                         or spec.get("not_checked")
                         else "pass")
    return out


def run_benches(specs: list[dict], *, solver=None, workers: int | None =
                None, timeout: float = 60.0) -> list[dict]:
    """Benches side by side: each gets a share of the worker budget, and a
    bad spec becomes an error result instead of stopping the rest."""
    if not specs:
        return []
    total = workers or sim_mod.default_workers()
    par = min(len(specs), total)
    share = max(1, total // par)

    def one(spec):
        try:
            return run_bench(spec, solver=solver, workers=share,
                             timeout=timeout)
        except (ValueError, KeyError, TypeError) as exc:
            return {"schema": SCHEMA, "id": spec.get("id", "?"),
                    "kind": spec.get("kind", ""), "status": "error",
                    "error": f"bad spec: {type(exc).__name__}: {exc}"}

    with ThreadPoolExecutor(par) as ex:
        return list(ex.map(one, specs))

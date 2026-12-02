"""eng.tolerance - tolerance analysis of any model over varied parameters.

Parent: propagation of bounded parameter variation through a model (WCCA)
Domains: analog, power, safety

In full: propagation of bounded parameter variation through a model
(WCCA practice: sensitivities, extreme value analysis, RSS, corners, Monte
Carlo). The model is any f({name: value}) -> {measure: value}: a closed-form
calc, a SPICE deck, a FEA run. Nothing here knows where a tolerance came
from; a domain adapter builds the Params (pcb-flow: scripts/lib/tolerance.py
reads part values, dielectrics and BOM strings).

  sensitivities  central difference at nominal: dM/dp and the normalised
                 (dM/M)/(dp/p); a measure's top-3 contributors by
                 |dM/dp| * half-width
  eva            extreme value analysis: each measure at the vertex where
                 every parameter sits at the edge that pushes it out (two
                 runs per measure; exact for a monotonic measure)
  rss            sigma_M = sqrt(sum (dM/dp * sigma_p)^2), the band nom +-3 sigma
  corners        every 2^k vertex (k <= MAX_CORNER_PARAMS), else EVA's
  monte_carlo    n draws (numpy default_rng(seed)): min/max/mean/sigma and
                 the yield against bounds
`batch` lets a solver caller run all the points of one analysis at once:
every analysis asks for its points first and evaluates them in one call.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

import numpy as np

DISTS = ("uniform", "gauss")
ANALYSES = ("mc", "corners", "wca")
MAX_CORNER_PARAMS = 10
SENS_STEP = 1e-3  # relative central-difference step


@dataclass
class Param:
    """One varied quantity: nominal, absolute edges lo <= nom <= hi, and a
    distribution over [lo, hi] (uniform, or gauss with 3 sigma at the edges,
    clipped to them)."""
    name: str
    nom: float
    lo: float
    hi: float
    dist: str = "uniform"
    source: str = ""
    assumed: bool = False
    notes: list = field(default_factory=list)

    @property
    def half(self) -> float:
        return (self.hi - self.lo) / 2

    @property
    def mid(self) -> float:
        return (self.hi + self.lo) / 2

    @property
    def sigma(self) -> float:
        if self.dist == "gauss":
            return self.half / 3
        return self.half / math.sqrt(3)

    def as_dict(self) -> dict:
        out = {"nom": self.nom, "lo": self.lo, "hi": self.hi,
               "dist": self.dist, "source": self.source}
        if self.assumed:
            out["assumed"] = True
        if self.notes:
            out["notes"] = list(self.notes)
        return out


def make_param(name: str, nom: float, tol_lo: float, tol_hi: float | None =
               None, dist: str = "uniform", source: str = "",
               assumed: bool = False) -> Param:
    tol_hi = tol_lo if tol_hi is None else tol_hi
    if dist not in DISTS:
        raise ValueError(f"{name}: dist must be one of {DISTS}")
    a, b = nom * (1 - tol_lo), nom * (1 + tol_hi)
    return Param(name, nom, min(a, b), max(a, b), dist, source, assumed)


# ---------------------------------------------------------------- engine

def _points_eval(f, points, batch):
    if batch is not None:
        return batch(points)
    return [f(p) for p in points]


def _nominal(params):
    return {k: p.nom for k, p in params.items()}


def sensitivity_points(params: dict[str, Param], step: float = SENS_STEP):
    pts = [_nominal(params)]
    for k, p in params.items():
        h = (abs(p.nom) or 1.0) * step
        for s in (+1, -1):
            q = _nominal(params)
            q[k] = p.nom + s * h
            pts.append(q)
    return pts


def sensitivities_from(params, results, step: float = SENS_STEP) -> dict:
    """{measure: {param: {d, norm, contrib}}} from sensitivity_points'
    results (nominal first, then +h/-h per parameter)."""
    nom = results[0]
    out: dict[str, dict] = {}
    for i, (k, p) in enumerate(params.items()):
        h = (abs(p.nom) or 1.0) * step
        up, dn = results[1 + 2 * i], results[2 + 2 * i]
        for m, m0 in nom.items():
            if not (_finite(up.get(m)) and _finite(dn.get(m))):
                continue  # unknown, not zero: see unknown_sens
            d = (up[m] - dn[m]) / (2 * h)
            norm = d * p.nom / m0 if m0 else None
            out.setdefault(m, {})[k] = {"d": d, "norm": norm,
                                        "contrib": abs(d) * p.half}
    return out


def unknown_sens(params, results) -> dict[str, list[str]]:
    """{measure: [param, ...]} for the parameters whose +h or -h point did
    not return a measure that nominal returned: that sensitivity is
    unknown, not zero, and nothing built on it can be trusted."""
    nom = results[0]
    out: dict[str, list[str]] = {}
    for i, k in enumerate(params):
        up, dn = results[1 + 2 * i], results[2 + 2 * i]
        for m in nom:
            if not (_finite(up.get(m)) and _finite(dn.get(m))):
                out.setdefault(m, []).append(k)
    return out


def _finite(v) -> bool:
    return v is not None and math.isfinite(v)


def top(sens_m: dict, n: int = 3) -> list[dict]:
    rows = sorted(sens_m.items(), key=lambda kv: -kv[1]["contrib"])
    return [{"param": k, **v} for k, v in rows[:n] if v["contrib"] > 0]


def eva_points(params, sens: dict) -> dict[str, tuple[dict, dict]]:
    """{measure: (min vertex, max vertex)} from the sensitivity signs."""
    out = {}
    for m, sm in sens.items():
        lo, hi = _nominal(params), _nominal(params)
        for k, p in params.items():
            d = sm.get(k, {"d": 0.0})["d"]
            if d > 0:
                lo[k], hi[k] = p.lo, p.hi
            elif d < 0:
                lo[k], hi[k] = p.hi, p.lo
        out[m] = (lo, hi)
    return out


def rss(params, sens: dict, nominal: dict) -> dict:
    out = {}
    for m, sm in sens.items():
        s = math.sqrt(sum((v["d"] * params[k].sigma) ** 2
                          for k, v in sm.items()))
        out[m] = {"sigma": s, "min": nominal[m] - 3 * s,
                  "max": nominal[m] + 3 * s}
    return out


def corner_points(params) -> list[dict]:
    keys = list(params)
    pts = []
    for edges in itertools.product((0, 1), repeat=len(keys)):
        pts.append({k: (params[k].lo, params[k].hi)[e]
                    for k, e in zip(keys, edges)})
    return pts


def mc_points(params, n: int, seed: int) -> list[dict]:
    rng = np.random.default_rng(seed)
    cols = {}
    for k, p in params.items():
        if p.dist == "gauss":
            x = rng.normal(p.mid, p.sigma, n)
            cols[k] = np.clip(x, p.lo, p.hi)
        else:
            cols[k] = rng.uniform(p.lo, p.hi, n)
    return [{k: float(cols[k][i]) for k in params} for i in range(n)]


def stats(values: list[float]) -> dict:
    a = np.asarray([v for v in values if v is not None and math.isfinite(v)])
    if not len(a):
        return {"n": 0}
    return {"n": int(len(a)), "min": float(a.min()), "max": float(a.max()),
            "mean": float(a.mean()),
            "sigma": float(a.std(ddof=1)) if len(a) > 1 else 0.0}


def _within(b: dict, v) -> bool:
    if v is None or not math.isfinite(v):
        return False
    return not ((b.get("min") is not None and v < b["min"])
                or (b.get("max") is not None and v > b["max"]))


def analyse(params: dict[str, Param], f=None, *, analysis: str = "wca",
            n: int = 500, seed: int = 1, bounds: list[dict] | None = None,
            batch=None, step: float = SENS_STEP) -> dict:
    """Run one tolerance analysis. f(point) -> {measure: value}; or give
    batch(points) -> [results] to evaluate a list at once (SPICE). Returns
    {analysis, params, nominal, sensitivity, top3, measures: {m: {min, max,
    ...}}, yield?, runs}. A measure that nominal returned but a varied
    point did not gets "lost": that count, and "unknown": the parameters
    whose sensitivity could not be taken; its band is then incomplete and
    a caller must not judge it a pass. Every analysis reports nominal + sensitivities;
    wca adds EVA and RSS, corners the full factorial (EVA's vertices when
    there are more than MAX_CORNER_PARAMS), mc the n-draw statistics."""
    if analysis not in ANALYSES:
        raise ValueError(f"analysis must be one of {ANALYSES}")
    params = {k: p for k, p in params.items() if p.hi > p.lo}
    spts = sensitivity_points(params, step)
    sres = _points_eval(f, spts, batch)
    runs = len(spts)
    nominal = sres[0]
    sens = sensitivities_from(params, sres, step)
    unknown = unknown_sens(params, sres)
    out: dict = {"analysis": analysis,
                 "params": {k: p.as_dict() for k, p in params.items()},
                 "nominal": nominal,
                 "sensitivity": {m: {k: {"d": v["d"], "norm": v["norm"]}
                                     for k, v in sm.items()}
                                 for m, sm in sens.items()},
                 "top3": {m: top(sm) for m, sm in sens.items()},
                 "measures": {}}
    lost: dict[str, int] = {}

    def count_lost(results):
        for r in results:
            for m in nominal:
                if not _finite(r.get(m)):
                    lost[m] = lost.get(m, 0) + 1
    count_lost(sres[1:])
    if analysis == "wca":
        ev = eva_points(params, sens)
        order = [(m, i) for m in ev for i in (0, 1)]
        res = _points_eval(f, [ev[m][i] for m, i in order], batch)
        runs += len(order)
        for (m, _i), rv in zip(order, res):  # only the measure it is for
            if not _finite(rv.get(m)):
                lost[m] = lost.get(m, 0) + 1
        r = rss(params, sens, nominal)
        for (m, i), rv in zip(order, res):
            row = out["measures"].setdefault(m, {"nom": nominal[m]})
            row["eva_" + ("min" if i == 0 else "max")] = rv.get(m)
            row["eva_" + ("min" if i == 0 else "max") + "_at"] = ev[m][i]
        for m, rr in r.items():
            row = out["measures"].setdefault(m, {"nom": nominal[m]})
            row.update(rss_sigma=rr["sigma"], rss_min=rr["min"],
                       rss_max=rr["max"])
            row["min"], row["max"] = row.get("eva_min"), row.get("eva_max")
            row["min_at"], row["max_at"] = (row.get("eva_min_at"),
                                            row.get("eva_max_at"))
            if row["min"] is not None and row["max"] is not None \
                    and row["min"] > row["max"]:
                row["min"], row["max"] = row["max"], row["min"]
                row["min_at"], row["max_at"] = row["max_at"], row["min_at"]
    elif analysis == "corners":
        if len(params) <= MAX_CORNER_PARAMS:
            pts = corner_points(params)
            out["corners"] = "full"
        else:
            ev = eva_points(params, sens)
            pts = [v for pair in ev.values() for v in pair]
            out["corners"] = "eva"
        res = _points_eval(f, pts, batch)
        runs += len(pts)
        count_lost(res)
        for m in nominal:
            vals = [r.get(m) for r in res]
            good = [v for v in vals if v is not None and math.isfinite(v)]
            row = {"nom": nominal[m], "n": len(good)}
            if good:
                row["min"], row["max"] = min(good), max(good)
                row["min_at"] = pts[vals.index(row["min"])]
                row["max_at"] = pts[vals.index(row["max"])]
            out["measures"][m] = row
        out["samples"] = res
    else:  # mc
        pts = mc_points(params, n, seed)
        res = _points_eval(f, pts, batch)
        runs += len(pts)
        count_lost(res)
        out.update(n=n, seed=seed)
        for m in nominal:
            out["measures"][m] = {"nom": nominal[m],
                                  **stats([r.get(m) for r in res])}
        out["samples"] = res
    for m in nominal:
        if lost.get(m) or unknown.get(m):
            row = out["measures"].setdefault(m, {"nom": nominal[m]})
            if lost.get(m):
                row["lost"] = lost[m]
            if unknown.get(m):
                row["unknown"] = unknown[m]
    if bounds and analysis in ("mc", "corners"):
        res = out["samples"]
        per = {}
        ok_all = [True] * len(res)
        for b in bounds:
            m = b["measure"].lower()
            hits = [_within(b, r.get(m)) for r in res]
            per[b["measure"]] = sum(hits) / len(hits) if hits else 0.0
            ok_all = [a and h for a, h in zip(ok_all, hits)]
        out["yield"] = {"all": sum(ok_all) / len(ok_all) if ok_all else 0.0,
                        "per_measure": per}
    out["runs"] = runs
    return out


def band_violations(bounds: list[dict], result: dict) -> list[tuple]:
    """(bound, edge, value) for every bound the analysed band crosses:
    the band's min below a bound's min or its max above a bound's max."""
    bad = []
    for b in bounds:
        row = result["measures"].get(b["measure"].lower())
        if not row or row.get("min") is None:
            continue
        if b.get("min") is not None and row["min"] < b["min"]:
            bad.append((b, "min", row["min"]))
        if b.get("max") is not None and row["max"] > b["max"]:
            bad.append((b, "max", row["max"]))
    return bad

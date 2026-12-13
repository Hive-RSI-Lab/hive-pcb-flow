"""Shared by the block builders: defaults that record themselves, node
names, and the R / C / L lines with their tolerances.

Parent: netlist assembly with defaults that record themselves

    Defaults(p)        .get(key, default, why) and .assumed
    tol_entry(rel, source, assumed)
    ident(s)           a SPICE-safe lower-case name
    Net(ac_ground, rails).node(n)
                       "0" (or .gnd when a block moves the board's
                       ground off SPICE's) for any ground name, r_<n> for
                       a rail, n_<n>
    passives(parts, nd, dd, params, tol, tc) -> deck lines
"""
from __future__ import annotations

import re

K_B = 1.380649e-23
T_27 = 300.15
GROUND = {"0", "gnd", "agnd", "gnda", "gnd_a", "dgnd", "pgnd", "sgnd",
          "earth", "chassis", "vss_0"}
_KINDS = {"R": (0.01, 100.0), "C": (0.10, 0.0), "L": (0.20, 0.0)}


def ident(s: str) -> str:
    s = re.sub(r"[^a-z0-9_]", "_", str(s).lower())
    return s if re.match(r"[a-z_]", s) else "_" + s


class Net:
    def __init__(self, ac_ground=None, rails=None):
        self.ground = GROUND | {ident(n) for n in ac_ground or []}
        self.rails = {ident(k): float(v) for k, v in (rails or {}).items()}
        self.gnd = "0"

    def node(self, n) -> str:
        i = ident(n)
        if i in self.ground or i.lstrip("_") == "0":
            return self.gnd
        if i in self.rails:
            return "r_" + i
        return "n_" + i


class Defaults:
    """get(key, default, why) returns p[key] when the caller gave it, else
    the default, and adds "key = default (why)" to self.assumed."""

    def __init__(self, p: dict):
        self.p = p
        self.assumed: list[str] = list(p.get("assumed", []))

    def get(self, key: str, default, why: str = ""):
        v = self.p.get(key)
        if v is not None:
            return v
        if default is not None:
            val = f"{default:g}" if isinstance(default, (int, float)) \
                else str(default)
            self.assumed.append(f"{key} = {val}" + (f" ({why})" if why
                                                    else ""))
        return default


def tol_entry(rel, source: str, assumed: bool = False) -> dict:
    lo, hi = (rel, rel) if isinstance(rel, (int, float)) else rel
    return {"tol": [lo, hi], "source": source, "assumed": assumed}


def passives(parts, nd, dd, params, tol, tc) -> list[str]:
    """R / C / L parts -> deck lines with p_<ref> params. Defaults (each
    listed in dd.assumed): tol R 1%, C 10%, L 20%; tc R 100 ppm/K, C0G
    30 ppm/K; X7R / X5R add 15% to the tolerance."""
    lines: list[str] = []
    seen: set = set()
    for part in parts:
        kind = str(part["kind"]).upper()[:1]
        if kind not in _KINDS:
            raise ValueError(f"{part.get('ref')}: part kind {kind!r}; "
                             "passives are R, C and L")
        ref = ident(part["ref"])
        if ref in seen:
            raise ValueError(f"part {part['ref']} twice")
        seen.add(ref)
        a, b = (nd(x) for x in part["nodes"])
        if a == b:
            continue
        name = f"p_{ref}"
        params[name] = float(part["value"])
        t_def, tc_def = _KINDS[kind]
        diel = str(part.get("dielectric", "")).upper()
        t = part.get("tol")
        src = "part tolerance"
        if t is None:
            t, src = t_def, f"{kind} default {t_def:.0%}"
            dd.assumed.append(f"{part['ref']} tol = {t_def:.0%} (none given)")
        if kind == "C" and diel in ("X7R", "X5R"):
            t = (t + 0.15) if isinstance(t, (int, float)) else \
                [t[0] + 0.15, t[1] + 0.15]
            src += f" + 15% {diel} over temperature"
        if t:
            tol[name] = tol_entry(t, src, part.get("tol") is None)
        ppm = part.get("tc_ppm")
        if ppm is None:
            ppm = 30.0 if diel == "C0G" else tc_def
            if ppm:
                dd.assumed.append(f"{part['ref']} tc = {ppm:g} ppm/K")
        if ppm:
            tc[name] = float(ppm)
        lines.append(f"{kind}{ref} {a} {b} {{{name}}}")
    return lines

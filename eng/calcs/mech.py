"""Mechanical calcs. Here so the ledger is not PCB-only: a beam's
deflection is as much a design value as a resistor's.

Worked example the test pins: Euler-Bernoulli cantilever, steel
E = 200 GPa, 10 x 10 mm section, L = 100 mm, tip load 100 N ->
deflection 0.2 mm, root bending stress 60 MPa (Gere & Goodno,
Mechanics of Materials, table of beam deflections).
"""
from __future__ import annotations

from eng.calcs._registry import calc


@calc("cantilever", parent="Euler-Bernoulli beam bending",
      source="Gere & Goodno, Mechanics of Materials, App. G case 4")
def cantilever(e, b, h, length, f, sigma_allow=None, defl_allow=None):
    """End-loaded rectangular cantilever: I = b h^3 / 12, tip deflection
    F L^3 / (3 E I), root stress M c / I = 6 F L / (b h^2). With the
    allowables, headroom = allow / actual - 1."""
    for k, v in dict(e=e, b=b, h=h, length=length).items():
        if v <= 0:
            raise ValueError(f"{k} must be positive")
    i = b * h ** 3 / 12
    out = {"i_m4": i, "deflection_m": f * length ** 3 / (3 * e * i),
           "stress_pa": f * length * (h / 2) / i,
           "stiffness_n_m": 3 * e * i / length ** 3}
    if sigma_allow:
        out["stress_headroom"] = sigma_allow / out["stress_pa"] - 1
    if defl_allow:
        out["deflection_headroom"] = defl_allow / out["deflection_m"] - 1
    return out


@calc("bolt_preload", parent="torque-tension relation with a nut factor",
      source="Shigley's Mechanical Engineering Design eq 8-27 (T = K F d)")
def bolt_preload(torque, d, k=0.2, f_need=None):
    """Preload from tightening torque, F = T / (K d), K about 0.2 for dry
    steel; with f_need, the headroom over the clamp force needed."""
    if d <= 0 or k <= 0:
        raise ValueError("d and k must be positive")
    out = {"preload_n": torque / (k * d)}
    if f_need:
        out["headroom"] = out["preload_n"] / f_need - 1
    return out

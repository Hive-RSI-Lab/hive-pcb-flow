"""Does the diode's own pulse curve set its voltage 30 ns into an ESD strike?

Parent: validation of a numerical model against measured plots
Domains: safety

    python -m eng.sim.esd_tlp     every measured ESD case with the block's
                                  two sheet numbers and with the rule,
                                  against the plot (seconds)

The rule, committed before it was computed for any new diode:

    under an ESD strike a clamp follows the straight line through its
    sheet's 100 ns pulse (TLP) curve at 8 A and at 16 A, the currents the
    standard gives an 8 kV strike 60 ns and 30 ns in. A part that snaps back
    is on its lower, conducting branch there, so its line starts under the
    breakdown voltage the table gives. The curve is read, not the table's
    clamp voltage, because the two differ on some sheets. A sheet with no
    curve but a TLP clamp voltage at 16 A and a dynamic resistance uses
    those. A sheet with neither keeps the block's line.

Five of the first seven diodes have a curve. Their strike plots were known
when this was written, so they can't test it.

It was to go into the block only if the 30 ns voltage of both new diodes came
within the allowed error (cases/allowed.yaml, v_clamp). Both did, so
blocks/protect.py uses it for the ESD runs. MEASURED.md has the numbers.
"""
from __future__ import annotations

import copy
import math
import sys

I_60, I_30 = 8.0, 16.0  # A, IEC 61000-4-2 at 8 kV, contact
_VT = 0.02569  # V, 25 C
_IS = 1e-12  # the block's clamp and steering diodes


def points(clamp: dict) -> tuple[float, float] | None:
    """The clamp's volts at I_60 and I_30 on its sheet's pulse curve: from
    "tlp" [V at 8 A, V at 16 A], or from "tlp_v16" and "r_dyn"."""
    if clamp.get("tlp") is not None:
        v8, v16 = (float(x) for x in clamp["tlp"])
    elif clamp.get("tlp_v16") is not None and clamp.get("r_dyn") is not None:
        v16 = float(clamp["tlp_v16"])
        v8 = v16 - float(clamp["r_dyn"]) * (I_30 - I_60)
    else:
        return None
    if not 0 < v8 < v16:
        raise ValueError(f"{clamp.get('ref')}: pulse curve {v8:g} V at 8 A, "
                         f"{v16:g} V at 16 A: needs 0 < V(8 A) < V(16 A)")
    return v8, v16


def on_curve(clamp: dict) -> dict:
    """The clamp with the block's own numbers set so that it passes through
    its curve's two points. Unchanged when the sheet gives no curve."""
    pt = points(clamp)
    if pt is None:
        return clamp
    c = dict(clamp)
    it = float(c.get("it") or 1e-3)
    array, bidir = c.get("kind") == "array", bool(c.get("bidir"))

    def knee(i):
        """What the block's junctions add at i, beyond vbr and resistance."""
        v = _VT * math.log(i / it)
        if array:
            v += _VT * math.log(i / _IS)
        elif bidir:
            v += _VT * math.log(i / _IS) - 0.54
        return v
    a, b = pt[0] - knee(I_60), pt[1] - knee(I_30)
    r = (b - a) / (I_30 - I_60)
    if r <= 0:
        raise ValueError(f"{c.get('ref')}: pulse curve too steep")
    vbr = a - r * I_60
    if array:
        rs = min(float(c.get("rs_steer") or 0.5), r / 2)
        c["rs_steer"] = rs
        # the block takes the steering diode's drop off vc itself
        vc = vbr + (r - rs) * I_30 + _VT * math.log(I_30 / _IS) + rs * I_30
    else:
        vc = vbr + r * I_30
    c.update(vbr=vbr, vbr_min=vbr, vbr_max=vbr, vc=vc, ipp=I_30,
             ipp_wave="8/20")
    return c


def without_curve(case: dict) -> dict:
    """The case with every clamp on its two table numbers, as the block took
    it before the rule."""
    c = copy.deepcopy(case)
    for x in c["spec"]["clamps"]:
        for k in ("tlp", "tlp_v16", "r_dyn"):
            x.pop(k, None)
    return c


def table(solver=None) -> list[dict]:
    """Per case and row: measured (None if not read yet), and [without,
    with] the rule for the prediction and its error."""
    from eng.sim import measured
    out = []
    for c in measured.load_cases():
        if not any(r["metric"] == "esd_vline_30" for r in c["rows"]):
            continue
        got = [measured.predict(x, solver) for x in (without_curve(c), c)]
        for r in c["rows"]:
            v = [g[r["key"]] for g in got]
            m = r.get("meas")
            out.append({"case": c["id"], "row": r["key"], "kind": r["kind"],
                        "points": points(c["spec"]["clamps"][0]),
                        "meas": m, "sim": v,
                        "err": [None if m is None else
                                measured.error(r["kind"], x, m) for x in v]})
    return out


def main() -> int:
    from eng.sim import measured
    rules = measured.allowed()
    print("| Diode | Curve, 8 A and 16 A | Row | Plot | Two sheet numbers | "
          "Pulse curve |\n|---|---|---|---|---|---|")
    hits: dict = {}
    for r in table():
        cell = []
        for k, (x, e) in enumerate(zip(r["sim"], r["err"])):
            hit = e is not None and abs(e) <= rules[r["kind"]]["max"]
            hits.setdefault(r["row"], [0, 0, 0])[k] += hit
            cell.append(f"{x:.1f} V" + ("" if e is None else
                        f", {100 * e:+.0f} %{'' if hit else ' MISS'}"))
        hits[r["row"]][2] += r["meas"] is not None
        p = "none" if r["points"] is None else \
            "{:.4g} V, {:.4g} V".format(*r["points"])
        m = "not read" if r["meas"] is None else f"{r['meas']:g} V"
        print(f"| {r['case']} | {p} | {r['row']} | {m} | {cell[0]} | "
              f"{cell[1]} |")
    for k, (a, b, n) in hits.items():
        print(f"\n{k} inside: {a} of {n} without, {b} of {n} with the rule")
    return 0


if __name__ == "__main__":
    sys.exit(main())

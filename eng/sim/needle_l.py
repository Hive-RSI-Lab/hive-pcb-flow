"""Does the output capacitors' inductance explain the needle on a fast load
step, which the regulator block misses?

Parent: validation of a numerical model against measured plots
Domains: power

    python -m eng.sim.needle_l     every case in needle_caps.yaml with the rule
                                   off and on, against the plot (a minute)

The rule, committed on 2027-01-01 before it was computed for any case and
before any of the plots was opened:

  1. Each output capacitor has its body's inductance by package plus 1 nH, one
     via to ground; the capacitors of a bank are in parallel. It is the rule
     of ripple_l.py, with the board checks' own figures. Nothing in it comes
     from a load-step plot.
  2. The result goes in series with the bank (the block's `esl`); a bulk bank
     and the ceramics beside it each have their own (`esl`, `esl_fast`).
  3. The package is the one the data sheet or its evaluation board's parts
     list gives. Where neither does, by value: up to 2.2 uF 0603, 4.7 to
     47 uF 0805, 100 uF and more 1210.
  4. The edge is the plot's caption. The capacitance is after DC bias
     (scripts/lib/mlcc.py), the loop's speed what a report would use: the
     sheet's own words if it gives one, else the block's 300 kHz; a buck whose
     loop is inside the chip gets the network the block designs.

The test, set at the same time. New parts only, every one whose sheet has a
load-step plot with the volts, the capacitors, both loads and an edge over
5 A/us in the caption, as far as a text search of about 290 sheets found them:
LT3070 (two capacitor banks), LT3073 (two), LT3078, TPS7A57, LTC3307A and
LTC3308A: 8 plots, a dip and an overshoot on each. Left out: the LT3071, whose
plots are the LT3070's; the TPS7A4501-SP, whose caption has no capacitors; the
LTC3311 and LTC3311S, whose caption prints the answer, so it was read before
the prediction. The rule goes into the block only if two thirds of the numbers
come within the 30 % allowed and more do than without it. The TPS7H1111, which
showed the needle, is in the list as a known case and does not count.

Seen in the predictions, still before any plot: the rule moves 2 of the 16
numbers, the LT3070's with 117 uF, by half. On the other 14 it moves them by
under 5 %, because there the block's loop dips deeper, later, than the edge.

The answer is no: 5 of 16 inside with the rule, 4 without, so no report or
block uses it. See MEASURED.md, "The needle on a fast load step".
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

from eng.sim.ripple_l import bank_l

CAPS = Path(__file__).with_name("needle_caps.yaml")


def esl(caps: dict) -> dict:
    """{"slow": {package: count}, "fast": ...} as the block's parameters."""
    return {k: bank_l(caps[b]) for k, b in (("esl", "slow"),
                                            ("esl_fast", "fast"))
            if caps.get(b)}


def with_rule(case: dict, caps: dict) -> dict:
    """The case with each row's inductance; caps is {bank name: banks}, and a
    row names its own with "bank" where the case has more than one."""
    rows = []
    for r in case["rows"]:
        b = caps[r.get("bank") or next(iter(caps))]
        rows.append({**r, "with": {**(r.get("with") or {}), **esl(b)}})
    return {**case, "rows": rows}


def table() -> list[dict]:
    from eng.sim import measured
    out = []
    for cid, c in yaml.safe_load(CAPS.read_text("utf-8"))["cases"].items():
        case = measured.load_case(cid)
        case["rows"] = [r for r in case["rows"] if r["kind"] == "step_dv"]
        on = with_rule(case, c["banks"])
        v = [measured.predict(x) for x in (case, on)]
        for r, ro in zip(case["rows"], on["rows"]):
            sim = [x[r["key"]] for x in v]
            out.append({
                "case": cid, "row": r["key"], "known": bool(c.get("known")),
                "nh": 1e9 * ro["with"]["esl"], "meas": r.get("meas"),
                "sim": sim, "err": [measured.error("step_dv", x, r.get("meas"))
                                    for x in sim]})
    return out


def main() -> int:
    from eng.sim import measured
    rows, lim = table(), measured.allowed()["step_dv"]["max"]
    print("| Case | Row | Inductance | Measured | Without | With the rule |")
    print("|---|---|---|---|---|---|")
    new = [r for r in rows if not r["known"]]
    for r in rows:
        v = [f"{1e3 * x:.3g} mV" + ("" if e is None else f" ({100 * e:+.0f} %)")
             for x, e in zip(r["sim"], r["err"])]
        m = "" if r["meas"] is None else f"{1e3 * r['meas']:.3g} mV"
        print(f"| {r['case']}{' (known)' if r['known'] else ''} | {r['row']} "
              f"| {r['nh']:.2f} nH | {m} | {v[0]} | {v[1]} |")
    read = [r for r in new if r["meas"] is not None]
    hits = [sum(abs(r["err"][i]) <= lim for r in read) for i in (0, 1)]
    print(f"\nnew numbers inside {100 * lim:.0f} %: {hits[0]} of {len(read)} "
          f"without, {hits[1]} with the rule")
    return 0


if __name__ == "__main__":
    sys.exit(main())

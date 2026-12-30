"""Does the inductance of the output capacitors explain the ripple the
regulator block misses?

Parent: validation of a numerical model against measured plots
Domains: power

    python -m eng.sim.ripple_l     every measured ripple case with the rule
                                   off and on, against the plot (seconds)

The rule, committed before it was computed for any case:

    each capacitor has its body's inductance by package plus 1 nH, one via
    to ground; capacitors of a bank are in parallel. Both figures are the
    ones the board checks already use (scripts/lib/pdnlib.py ESL_BODY_NH and
    ESL_BULK_NH, scripts/check_decoupling.py NH_PER_VIA).

Only package and count go in, because that is all a block knows before there
is a layout. ripple_caps.yaml holds them.

The answer is no. It failed its blind test on two new boards and takes the
plots inside 30 % from 10 of 19 to 5, so no report or block uses it. See
MEASURED.md, "The capacitors' inductance: tried, and not used".
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

from eng.sim import post
from eng.units import num

CAPS = Path(__file__).with_name("ripple_caps.yaml")
# nH; tests/test_ripple_l_figures.py holds these to the board checks' own
BODY_NH = {"0201": 0.25, "0402": 0.35, "0603": 0.5, "0805": 0.6, "1206": 0.8,
           "1210": 0.9, "1812": 1.0, "2220": 1.1, "can": 3.0}
VIA_NH = 1.0


def bank_l(caps: dict[str, int] | None) -> float:
    """Henries of {package: count} in parallel; 0 for no bank."""
    y = sum(n / (BODY_NH[k] + VIA_NH) for k, n in (caps or {}).items())
    return 1e-9 / y if y else 0.0


def ripple(spec: dict, caps: dict | None = None) -> float | None:
    """Volts peak to peak of a case's circuit, with the rule if `caps`."""
    s = {k: num(spec[k]) for k in ("vin", "vout", "iout", "l", "fsw", "cout",
                                   "esr")}
    caps = caps or {}
    return post.ripple_pp(
        spec["topology"], *s.values(), num(spec.get("cfast") or 0),
        num(spec.get("esr_fast") or 0), esl=bank_l(caps.get("slow")),
        esl_fast=bank_l(caps.get("fast")))


def table() -> list[dict]:
    from eng.sim import measured
    out = []
    for cid, caps in yaml.safe_load(CAPS.read_text())["cases"].items():
        c = measured.load_case(cid)
        for r in c["rows"]:
            if r["kind"] != "ripple" or r.get("meas") is None:
                continue
            s = {**c["spec"], **(r.get("with") or {})}
            v = [ripple(s), ripple(s, caps)]
            out.append({"case": cid, "row": r["key"], "meas": r["meas"],
                        "sim": v, "nh": 1e9 * bank_l(caps["slow"]),
                        "err": [measured.error("ripple", x, r["meas"])
                                for x in v]})
    return out


def main() -> int:
    from eng.sim import measured
    rows, lim = table(), measured.allowed()["ripple"]["max"]
    print("| Case | Row | Inductance | Measured | Without | With the rule |")
    print("|---|---|---|---|---|---|")
    hits = [0, 0]
    for r in rows:
        ok = [abs(e) <= lim for e in r["err"]]
        hits = [h + o for h, o in zip(hits, ok)]
        cell = [f"{1e3 * x:.1f} mV, {100 * e:+.0f} %{'' if o else ' MISS'}"
                for x, e, o in zip(r["sim"], r["err"], ok)]
        print(f"| {r['case']} | {r['row']} | {r['nh']:.2f} nH | "
              f"{1e3 * r['meas']:.1f} mV | {cell[0]} | {cell[1]} |")
    print(f"\ninside: {hits[0]} of {len(rows)} without, "
          f"{hits[1]} of {len(rows)} with the rule")
    return 0


if __name__ == "__main__":
    sys.exit(main())

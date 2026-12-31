"""Does the diode's package set the first peak of an ESD strike?

Parent: validation of a numerical model against measured plots
Domains: safety

    python -m eng.sim.esd_loop     every measured ESD case with the block's
                                   1 nH and with the rule, against the plot
                                   (seconds)

The rule, committed before it was computed for any new diode:

    the clamp's loop is its package plus its board. The package is the
    maker-published series inductance of that outline (PACKAGE_NH). On our
    own layout the board is 1 nH per mm of track the clamp's current shares
    with the line plus 1.2 nH per via to ground, the figures check_esd.py
    uses. On a data sheet's test board, which no sheet describes, it is
    TEST_BOARD_NH.

TEST_BOARD_NH is not derived. It is the middle of what the first four plots
leave once their package is taken off (0.36, 0.27, -0.32 and 2.4 nH), so
those four can't test it.

It goes into the block only if the first peak of both new diodes comes
within the allowed error (cases/allowed.yaml, v_esd_peak).
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import yaml

CASES = Path(__file__).with_name("esd_loop_cases.yaml")
# nH, typical series inductance of one junction in its package. All but the
# last are Infineon's own rows: ESD112-B1 data sheet table 2-3 (0201 TSSLP-2,
# 0402 TSLP-2) and BAR64 data sheet p1 (SC79, which is SOD-523, SOT323,
# SOD323, SOT23). SOT-23-6 is ST's USBLC6-2 PSpice model, Doc ID 11265 Rev 5
# p9: 0.75 nH in the line's lead and 0.55 nH in the ground lead.
PACKAGE_NH = {"0201": 0.2, "0402": 0.4, "SOD-523": 0.6, "SOT-323": 1.4,
              "SOD-323": 1.8, "SOT-23": 1.8, "SOT-23-6": 1.3}
TEST_BOARD_NH = 0.3
# tests/test_esd_loop_figures.py holds these two to check_esd.py's own
NH_PER_MM, NH_PER_VIA = 1.0, 1.2


def loop_l(package: str, mm: float | None = None, vias: int = 1) -> float:
    """Henries of a clamp's loop: on a data sheet's test board, or, with
    `mm` of shared track, on a layout with `vias` in parallel to ground (0:
    ground on the clamp's own layer)."""
    board = TEST_BOARD_NH if mm is None else \
        NH_PER_MM * mm + (NH_PER_VIA / vias if vias else 0.0)
    return 1e-9 * (PACKAGE_NH[package] + board)


def with_loop(case: dict, henries: float) -> dict:
    """The case with every clamp's loop set."""
    c = copy.deepcopy(case)
    for cl in c["spec"]["clamps"]:
        cl["l_pkg"] = henries
    return c


def table(solver=None) -> list[dict]:
    """Per case and row: measured (None if not read yet), and [without,
    with] the rule for the prediction and its error."""
    from eng.sim import measured
    out = []
    for cid, pkg in yaml.safe_load(CASES.read_text())["cases"].items():
        c, nh = measured.load_case(cid), loop_l(pkg)
        got = [measured.predict(with_loop(c, x), solver) for x in (1e-9, nh)]
        for r in c["rows"]:
            v = [g[r["key"]] for g in got]
            m = r.get("meas")
            out.append({"case": cid, "row": r["key"], "kind": r["kind"],
                        "package": pkg, "nh": 1e9 * nh, "meas": m, "sim": v,
                        "err": [None if m is None else
                                measured.error(r["kind"], x, m) for x in v]})
    return out


def main() -> int:
    from eng.sim import measured
    rules = measured.allowed()
    print("| Case | Package | Loop | Row | Measured | With 1 nH | "
          "With the rule |")
    print("|---|---|---|---|---|---|---|")
    hits: dict = {}
    for r in table():
        cell = []
        for i, (x, e) in enumerate(zip(r["sim"], r["err"])):
            ok = e is not None and abs(e) <= rules[r["kind"]]["max"]
            hits.setdefault(r["row"], [0, 0, 0])[i] += ok
            cell.append(f"{x:.1f} V" + ("" if e is None else
                        f", {100 * e:+.0f} %{'' if ok else ' MISS'}"))
        hits[r["row"]][2] += r["meas"] is not None
        m = "not read" if r["meas"] is None else f"{r['meas']:g} V"
        print(f"| {r['case']} | {r['package']} | {r['nh']:.1f} nH | "
              f"{r['row']} | {m} | {cell[0]} | {cell[1]} |")
    for k, (a, b, n) in hits.items():
        print(f"\n{k} inside: {a} of {n} with 1 nH, {b} of {n} with the rule")
    return 0


if __name__ == "__main__":
    sys.exit(main())
